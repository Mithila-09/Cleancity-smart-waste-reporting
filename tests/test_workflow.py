"""End-to-end tests for the CleanCity role portal workflow."""

import io

import pytest
from PIL import Image

import app as app_module
from app import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(app_module, "UPLOAD_DIR", uploads)
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'cleancity.db'}",
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.test_client() as test_client:
        yield test_client


def csrf(client):
    response = client.get("/api/session")
    assert response.status_code == 200
    return response.get_json()["csrf_token"]


def send(client, method, path, token, json=None, data=None):
    headers = {"X-CSRF-Token": token}
    kwargs = {"headers": headers}
    if json is not None:
        kwargs["json"] = json
    if data is not None:
        kwargs["data"] = data
        kwargs["content_type"] = "multipart/form-data"
    return getattr(client, method)(path, **kwargs)


def login(client, token, email, password):
    return send(client, "post", "/api/auth/login", token, {"email": email, "password": password})


def logout(client, token):
    return send(client, "post", "/api/auth/logout", token, {})


def small_png():
    buffer = io.BytesIO()
    Image.new("RGB", (12, 12), "#17634a").save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def test_boot_preserves_sample_reports_and_meta(client):
    meta = client.get("/api/meta").get_json()
    assert meta["areas"] == ["Agrabad", "Chawkbazar", "GEC Circle", "Halishahar", "Khulshi", "Panchlaish"]
    assert len(meta["days"]) == 7
    assert "Awaiting Volunteer Assignment" in meta["statuses"]
    token = csrf(client)
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    reports = client.get("/api/reports").get_json()["reports"]
    ids = [r["id"] for r in reports]
    assert {101, 102, 103, 104, 105, 106}.issubset(set(ids))
    sample = next(r for r in reports if r["id"] == 101)
    assert sample["title"] == "Overflowing bin near CDA Avenue"
    assert sample["status"] == "In Progress"


def test_csrf_and_role_protection(client):
    token = csrf(client)
    response = client.post("/api/auth/login", json={"email": "admin@cleancity.local", "password": "Admin@12345"})
    assert response.status_code == 403  # missing CSRF header
    assert client.get("/api/reports").status_code == 401

    assert login(client, token, "citizen@cleancity.local", "Citizen@12345").status_code == 200
    forbidden = send(client, "post", "/api/admin/volunteers/1/review", token, {"action": "approve"})
    assert forbidden.status_code == 403
    logout(client, token)

    assert login(client, token, "volunteer@cleancity.local", "Volunteer@12345").status_code == 200
    assert client.get("/api/admin/stats").status_code == 403


def test_full_workflow(client):
    token = csrf(client)

    # 1. Citizen registers and submits a report with a validated photograph.
    registration = send(
        client,
        "post",
        "/api/auth/register",
        token,
        {
            "role": "citizen",
            "full_name": "Workflow Citizen",
            "email": "workflow.citizen@example.com",
            "phone": "+880 1711 000111",
            "password": "Citizen@12345",
        },
    )
    assert registration.status_code == 200
    assert registration.get_json()["user"]["role"] == "citizen"

    photo = small_png()
    submitted = send(
        client,
        "post",
        "/api/reports",
        token,
        data={
            "title": "Broken bags near the park gate",
            "category": "Household waste",
            "area": "Agrabad",
            "address": "Park gate, Agrabad",
            "description": "Several waste bags have split open beside the park entrance.",
            "latitude": "",
            "longitude": "",
            "photo": (photo, "evidence.png", "image/png"),
        },
    )
    assert submitted.status_code == 200, submitted.get_json()
    report_id = submitted.get_json()["report"]["id"]
    assert submitted.get_json()["report"]["status"] == "Submitted"
    assert submitted.get_json()["report"]["photo_url"]
    logout(client, token)

    # 2. Admin reviews the report (citizen workflow: report becomes available).
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    reviewed = send(
        client, "post", f"/api/admin/reports/{report_id}/status", token, {"status": "Under Review", "note": "Reviewed."}
    )
    assert reviewed.status_code == 200, reviewed.get_json()

    # 3. Volunteer registers with multiple areas/days; account stays pending.
    volunteer_reg = send(
        client,
        "post",
        "/api/auth/register",
        token,
        {
            "role": "volunteer",
            "full_name": "Workflow Volunteer",
            "email": "workflow.volunteer@example.com",
            "phone": "+880 1711 000222",
            "password": "Volunteer@12345",
            "bio": "Weekend cleanup volunteer.",
            "areas": ["Agrabad", "Khulshi"],
            "days": ["Saturday", "Sunday"],
        },
    )
    assert volunteer_reg.status_code == 200
    assert volunteer_reg.get_json()["user"]["volunteer_status"] == "pending"
    volunteer_id = volunteer_reg.get_json()["user"]["id"]
    logout(client, token)

    # A pending volunteer cannot request cleanup work.
    assert login(client, token, "workflow.volunteer@example.com", "Volunteer@12345").status_code == 200
    assert client.get("/api/volunteer/opportunities").status_code == 403
    logout(client, token)

    # 4. Admin approves the volunteer and sees the new registration notification.
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    volunteers = client.get("/api/admin/volunteers").get_json()["volunteers"]
    pending = next(v for v in volunteers if v["user_id"] == volunteer_id)
    assert pending["approval_status"] == "pending"
    approval = send(
        client, "post", f"/api/admin/volunteers/{pending['id']}/review", token, {"action": "approve"}
    )
    assert approval.status_code == 200
    assert approval.get_json()["volunteer"]["approval_status"] == "approved"
    notifications = client.get("/api/notifications").get_json()["notifications"]
    assert any("registration" in n["title"].lower() for n in notifications)
    logout(client, token)

    # 5. Volunteer discovers the report with area + day filters and requests it.
    assert login(client, token, "workflow.volunteer@example.com", "Volunteer@12345").status_code == 200
    opps = client.get("/api/volunteer/opportunities?area=Agrabad&day=Saturday").get_json()["reports"]
    assert any(r["id"] == report_id and r["can_request"] for r in opps)
    detail = client.get(f"/api/volunteer/opportunities/{report_id}").get_json()["report"]
    assert detail["eligible_days"] == ["Saturday", "Sunday"]

    request_response = send(
        client, "post", "/api/volunteer/requests", token, {"report_id": report_id, "day": "Saturday"}
    )
    assert request_response.status_code == 200, request_response.get_json()
    request_id = request_response.get_json()["request"]["id"]
    duplicate = send(
        client, "post", "/api/volunteer/requests", token, {"report_id": report_id, "day": "Sunday"}
    )
    assert duplicate.status_code == 409
    logout(client, token)

    # 6. Admin approves the request, which creates a cleanup assignment.
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    admin_requests = client.get("/api/admin/requests?status=pending").get_json()["requests"]
    assert any(r["id"] == request_id for r in admin_requests)
    approved = send(
        client,
        "post",
        f"/api/admin/requests/{request_id}/review",
        token,
        {"action": "approve", "day": "Saturday", "instructions": "Bring gloves and bags."},
    )
    assert approved.status_code == 200, approved.get_json()
    assert client.get(f"/api/reports/{report_id}").get_json()["report"]["status"] == "Assigned"
    logout(client, token)

    # 7. Volunteer starts and completes the work; only submitted for verification.
    assert login(client, token, "workflow.volunteer@example.com", "Volunteer@12345").status_code == 200
    assignments = client.get("/api/volunteer/assignments").get_json()["assignments"]
    assignment = next(a for a in assignments if a["report_id"] == report_id)
    assert assignment["status"] == "scheduled"
    assert assignment["instructions"] == "Bring gloves and bags."
    assert send(client, "post", f"/api/volunteer/assignments/{assignment['id']}/start", token, {}).status_code == 200
    completed = send(
        client, "post", f"/api/volunteer/assignments/{assignment['id']}/complete", token, {}
    )
    assert completed.status_code == 200
    assert completed.get_json()["assignment"]["status"] == "completed"
    logout(client, token)

    # 8. Admin verifies completion; report becomes Resolved.
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    verified = send(
        client,
        "post",
        f"/api/admin/assignments/{assignment['id']}/verify",
        token,
        {"note": "Verified the area was cleaned and bags were removed."},
    )
    assert verified.status_code == 200, verified.get_json()
    final = client.get(f"/api/reports/{report_id}").get_json()["report"]
    assert final["status"] == "Resolved"
    assert final["resolution_note"].startswith("Verified")
    logout(client, token)

    # 9. Citizen sees the resolved report and its notification.
    assert login(client, token, "workflow.citizen@example.com", "Citizen@12345").status_code == 200
    mine = client.get("/api/reports?mine=true").get_json()["reports"]
    assert any(r["id"] == report_id and r["status"] == "Resolved" and r["mine"] for r in mine)
    notes = client.get("/api/notifications").get_json()["notifications"]
    assert any(n["report_id"] == report_id and "resolved" in n["title"].lower() for n in notes)


def test_conflicting_assignment_is_blocked(client):
    token = csrf(client)
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    profile = next(
        v for v in client.get("/api/admin/volunteers").get_json()["volunteers"] if v["full_name"] == "Demo Volunteer"
    )
    # Demo Volunteer already has no assignment; assign them to report 102 on Saturday,
    # then try to double-book the same day on report 104.
    first = send(
        client,
        "post",
        "/api/admin/reports/102/assign",
        token,
        {"volunteer_ids": [profile["id"]], "day": "Saturday", "instructions": ""},
    )
    assert first.status_code == 200, first.get_json()
    second = send(
        client,
        "post",
        "/api/admin/reports/104/assign",
        token,
        {"volunteer_ids": [profile["id"]], "day": "Saturday", "instructions": ""},
    )
    assert second.status_code == 400
    assert "already has an assignment" in second.get_json()["error"]


def test_volunteer_can_withdraw_scheduled_assignment(client):
    token = csrf(client)
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    profile = next(
        v for v in client.get("/api/admin/volunteers").get_json()["volunteers"]
        if v["full_name"] == "Demo Volunteer"
    )
    assigned = send(
        client,
        "post",
        "/api/admin/reports/102/assign",
        token,
        {"volunteer_ids": [profile["id"]], "day": "Saturday", "instructions": ""},
    )
    assert assigned.status_code == 200, assigned.get_json()
    logout(client, token)

    assert login(client, token, "volunteer@cleancity.local", "Volunteer@12345").status_code == 200
    detail = client.get("/api/volunteer/opportunities/102").get_json()["report"]
    assert detail["my_assignment"] and detail["my_assignment"]["status"] == "scheduled"

    assignment_id = detail["my_assignment"]["id"]
    withdrawn = send(
        client, "post", f"/api/volunteer/assignments/{assignment_id}/cancel", token, {}
    )
    assert withdrawn.status_code == 200, withdrawn.get_json()
    assert withdrawn.get_json()["assignment"]["status"] == "cancelled"

    again = send(client, "post", f"/api/volunteer/assignments/{assignment_id}/cancel", token, {})
    assert again.status_code == 409


def test_image_validation_and_pending_approval_rules(client):
    token = csrf(client)
    assert login(client, token, "citizen@cleancity.local", "Citizen@12345").status_code == 200
    bad = send(
        client,
        "post",
        "/api/reports",
        token,
        data={
            "title": "Invalid photo test",
            "category": "Plastic waste",
            "area": "Khulshi",
            "address": "Test road",
            "description": "This description is long enough to pass validation.",
            "photo": (io.BytesIO(b"not an image"), "bad.png", "image/png"),
        },
    )
    assert bad.status_code == 400
    assert "valid image" in bad.get_json()["error"].lower()


def test_citizen_delete_and_admin_cancel_report(client):
    token = csrf(client)
    assert login(client, token, "citizen@cleancity.local", "Citizen@12345").status_code == 200

    submitted = send(
        client,
        "post",
        "/api/reports",
        token,
        data={
            "title": "Report to remove",
            "category": "Plastic waste",
            "area": "Khulshi",
            "address": "Test lane, Khulshi",
            "description": "This report is created only to verify the delete permission rules.",
        },
    )
    assert submitted.status_code == 200, submitted.get_json()
    report_id = submitted.get_json()["report"]["id"]

    logout(client, token)
    registered = send(
        client,
        "post",
        "/api/auth/register",
        token,
        {
            "role": "citizen",
            "full_name": "Other Citizen",
            "email": "other.citizen@example.com",
            "phone": "+880 1711 000222",
            "password": "Citizen@12345",
        },
    )
    assert registered.status_code == 200, registered.get_json()
    denied = send(client, "delete", f"/api/reports/{report_id}", token)
    assert denied.status_code == 403
    assert "only your own" in denied.get_json()["error"].lower()

    logout(client, token)
    assert login(client, token, "citizen@cleancity.local", "Citizen@12345").status_code == 200
    deleted = send(client, "delete", f"/api/reports/{report_id}", token)
    assert deleted.status_code == 200, deleted.get_json()
    assert client.get(f"/api/reports/{report_id}").status_code == 404

    logout(client, token)
    assert login(client, token, "admin@cleancity.local", "Admin@12345").status_code == 200
    cancelled = send(client, "delete", "/api/reports/102", token)
    assert cancelled.status_code == 200, cancelled.get_json()
    assert client.get("/api/reports/102").status_code == 404
