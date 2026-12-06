"""CleanCity Flask backend and REST API.

Run with:  python app.py
Then open http://127.0.0.1:8000/ for the original demo and
http://127.0.0.1:8000/portal for the role-based panels.

The original frontend files (index.html, styles.css, app.js) are served
byte-for-byte from the project root; this module only adds new routes.
"""

import io
import json
import mimetypes
import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    g,
    jsonify,
    render_template,
    request,
    send_from_directory,
    session,
)
from flask_login import current_user, login_required, login_user, logout_user
from PIL import Image, UnidentifiedImageError
from sqlalchemy import event, or_
from sqlalchemy.engine import Engine
from werkzeug.exceptions import RequestEntityTooLarge

from extensions import db, login_manager
from models import (
    ACTIVE_ASSIGNMENT_STATUSES,
    AREAS,
    ASSIGNMENT_ACTIVE,
    ASSIGNMENT_CANCELLED,
    ASSIGNMENT_COMPLETED,
    ASSIGNMENT_SCHEDULED,
    ASSIGNMENT_VERIFIED,
    CATEGORIES,
    DAYS,
    REQUESTABLE_STATUSES,
    REQUEST_APPROVED,
    REQUEST_CANCELLED,
    REQUEST_COMPLETED,
    REQUEST_PENDING,
    REQUEST_REJECTED,
    STATUSES,
    VOLUNTEER_APPROVED,
    VOLUNTEER_PENDING,
    VOLUNTEER_REJECTED,
    CleanupAssignment,
    CleanupTeam,
    Category,
    Notification,
    Report,
    ReportHistory,
    User,
    VolunteerAvailability,
    VolunteerProfile,
    VolunteerRequest,
    utcnow,
)
from seed import AREA_COORDS, seed_database

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_SIDE = 5000
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
STATIC_FILES = {
    "styles.css",
    "app.js",
    "portal.css",
    "portal.js",
    "portal-bridge.js",
    "favicon.ico",
}

CSRF_COOKIE = "cc_csrf"


@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    """SQLite ignores foreign keys unless the PRAGMA is enabled per connection."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------
def create_app(config=None):
    app = Flask(__name__, template_folder="templates", static_folder=None)
    app.config.update(
        SECRET_KEY=os.environ.get("CLEANCITY_SECRET_KEY", "dev-only-change-me-before-production"),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "CLEANCITY_DATABASE_URL", f"sqlite:///{BASE_DIR / 'instance' / 'cleancity.db'}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CLEANCITY_COOKIE_SECURE") == "1",
        CSRF_COOKIE_SECURE=os.environ.get("CLEANCITY_COOKIE_SECURE") == "1",
        JSON_SORT_KEYS=False,
    )
    if config:
        app.config.update(config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        return user if user and user.is_active else None

    @login_manager.unauthorized_handler
    def unauthorized():
        return api_error("Authentication required.", 401)

    @app.before_request
    def csrf_protection():
        g.csrf_token = request.cookies.get(CSRF_COOKIE) or secrets.token_urlsafe(32)
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        if not request.path.startswith("/api/"):
            return None
        supplied = request.headers.get("X-CSRF-Token", "")
        cookie = request.cookies.get(CSRF_COOKIE, "")
        if not supplied or not cookie or not secrets.compare_digest(supplied, cookie):
            return api_error("Invalid or missing CSRF token. Reload the page and try again.", 403)

    @app.after_request
    def ensure_csrf_cookie(response):
        if not request.cookies.get(CSRF_COOKIE):
            response.set_cookie(
                CSRF_COOKIE,
                g.csrf_token,
                httponly=False,
                samesite="Lax",
                secure=app.config["CSRF_COOKIE_SECURE"],
                path="/",
            )
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return api_error("Uploaded file is too large (2 MB photograph limit).", 413)

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return api_error("Not found.", 404)
        return "Not found", 404

    register_routes(app)

    with app.app_context():
        db.create_all()
        seed_database()

    return app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def api_error(message, status=400):
    return jsonify({"ok": False, "error": message}), status


def api_ok(**payload):
    return jsonify({"ok": True, **payload})


def body():
    return request.get_json(silent=True) or {}


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles:
                return api_error("You do not have permission for this action.", 403)
            return fn(*args, **kwargs)

        return wrapped

    return decorator


def text(value, limit=2000, required=False):
    value = str(value or "").strip()
    if required and not value:
        raise ValueError("This field is required.")
    return value[:limit]


def valid_email(value):
    return bool(EMAIL_RE.match(str(value or "").strip().lower()) and len(value) <= 160)


def valid_password(value):
    value = str(value or "")
    return len(value) >= 8 and any(c.isalpha() for c in value) and any(c.isdigit() for c in value)


def valid_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    return 7 <= len(digits) <= 15


def checked_list(values, allowed):
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError("Expected a list of values.")
    cleaned = [v for v in values if v in allowed]
    return list(dict.fromkeys(cleaned))


def notify(user_id, title, message, kind="info", report_id=None, request_id=None):
    if not user_id:
        return
    db.session.add(
        Notification(
            user_id=user_id,
            title=title[:160],
            message=message,
            kind=kind,
            report_id=report_id,
            request_id=request_id,
        )
    )


def notify_admins(title, message, kind="info", report_id=None, request_id=None):
    admins = User.query.filter_by(role="admin", is_active=True).all()
    for admin in admins:
        notify(admin.id, title, message, kind, report_id, request_id)


def admin_users():
    return User.query.filter_by(role="admin", is_active=True).all()


def volunteer_or_error(require_approved=True):
    profile = current_user.volunteer_profile
    if not profile:
        return None, api_error("Volunteer profile not found.", 404)
    if require_approved and (
        profile.approval_status != VOLUNTEER_APPROVED or not profile.active or not current_user.is_active
    ):
        return None, api_error(
            "Your volunteer account is not approved and active yet.", 403
        )
    return profile, None


def eligible_days(profile, report):
    """Days the volunteer may still work on this report."""
    if not profile or profile.approval_status != VOLUNTEER_APPROVED or not profile.active:
        return []
    if report.status not in REQUESTABLE_STATUSES or report.active_assignments():
        return []
    busy = {
        a.day
        for a in profile.assignments
        if a.status in ACTIVE_ASSIGNMENT_STATUSES and a.report_id != report.id
    }
    free = [d for d in profile.days() if d not in busy]
    # If an already-approved assignment exists for this report, keep that day visible.
    for a in profile.assignments:
        if a.report_id == report.id and a.status in ACTIVE_ASSIGNMENT_STATUSES:
            if a.day not in free:
                free.append(a.day)
    return [d for d in DAYS if d in set(free)]


def add_history(report, to_status, note, actor_id=None, from_status=None):
    db.session.add(
        ReportHistory(
            report_id=report.id,
            from_status=from_status or report.status,
            to_status=to_status,
            note=note or "Status updated.",
            actor_id=actor_id or (current_user.id if current_user.is_authenticated else None),
        )
    )


def save_photo(file_storage):
    """Validate, decode and re-encode an uploaded photo with a random name."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        return None, None
    mimetype = (file_storage.mimetype or "").lower()
    supplied_ext = Path(file_storage.filename).suffix.lower()
    if mimetype not in ALLOWED_IMAGE_TYPES or supplied_ext not in (".jpg", ".jpeg", ".png", ".webp"):
        return None, "Choose a JPEG, PNG, or WebP image."
    if mimetypes.guess_type(file_storage.filename)[0] not in (
        "image/jpeg",
        "image/png",
        "image/webp",
    ):
        return None, "The file extension does not match an allowed image type."
    raw = file_storage.stream.read(MAX_IMAGE_BYTES + 1)
    if len(raw) > MAX_IMAGE_BYTES:
        return None, "Photographs must be no larger than 2 MB."
    try:
        image = Image.open(io.BytesIO(raw))
        image.verify()
        image = Image.open(io.BytesIO(raw))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError):
        return None, "This file could not be read as a valid image."
    if max(image.size) > MAX_IMAGE_SIDE:
        return None, "Image dimensions are too large (maximum 5000 pixels per side)."
    ext = ALLOWED_IMAGE_TYPES[mimetype]
    output_format = "JPEG" if ext == ".jpg" else "PNG" if ext == ".png" else "WEBP"
    if output_format == "JPEG" and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    elif output_format != "JPEG" and image.mode not in ("RGB", "RGBA", "L"):
        image = image.convert("RGBA")
    filename = secrets.token_hex(16) + ext
    target = UPLOAD_DIR / filename
    image.save(target, format=output_format, quality=86, optimize=True)
    # Strip any metadata by re-reading and rewriting without exif/icc payloads.
    clean = Image.open(io.BytesIO(target.read_bytes()))
    clean.save(target, format=output_format, quality=86, optimize=True)
    return filename, None


def save_data_url_photo(data_url):
    """Used by the legacy importer for data: URLs from localStorage."""
    if not data_url or not str(data_url).startswith("data:image/"):
        return None, "Photo is not a data URL."
    try:
        header, encoded = str(data_url).split(",", 1)
        mimetype = header.split(":")[1].split(";")[0].lower()
        import base64

        raw = base64.b64decode(encoded)
    except (ValueError, IndexError, Exception):
        return None, "Photo data could not be decoded."
    if mimetype not in ALLOWED_IMAGE_TYPES or len(raw) > MAX_IMAGE_BYTES:
        return None, "Photo type or size is not allowed."
    from werkzeug.datastructures import FileStorage

    return save_photo(FileStorage(stream=io.BytesIO(raw), filename="legacy" + ALLOWED_IMAGE_TYPES[mimetype], content_type=mimetype))


def categories_map():
    return {c.name: c for c in Category.query.all()}


def suggestion_rows(report):
    """Rank approved volunteers for a particular report."""
    rows = []
    profiles = (
        VolunteerProfile.query.join(User, VolunteerProfile.user_id == User.id)
        .filter(
            VolunteerProfile.approval_status == VOLUNTEER_APPROVED,
            VolunteerProfile.active.is_(True),
            User.is_active.is_(True),
        )
        .all()
    )
    for profile in profiles:
        reasons = []
        score = 0
        if report.area in profile.areas():
            score += 60
            reasons.append("Preferred area")
        days = eligible_days(profile, report)
        if days:
            score += 25
            reasons.append("Available on " + ", ".join(days[:3]))
        if profile.workload() == 0:
            score += 15
            reasons.append("No current assignments")
        elif profile.workload() < 3:
            score += 6
            reasons.append("Light current workload")
        else:
            score -= 10
            reasons.append("Heavy current workload")
        rows.append(
            {
                "profile": profile.to_dict(),
                "score": score,
                "reasons": reasons,
                "eligible_days": days,
                "area_match": report.area in profile.areas(),
                "available": bool(days),
                "conflict": not bool(days),
            }
        )
    rows.sort(key=lambda r: (-r["score"], r["profile"]["full_name"]))
    return rows


def assign_volunteers(report, profiles, day, instructions, admin_id, request_row=None):
    """Create/link a cleanup team and assignments. Caller commits/rolls back."""
    if day not in DAYS:
        raise ValueError("Choose a valid cleanup day.")
    if not profiles:
        raise ValueError("Select at least one volunteer.")
    unique = {}
    for profile in profiles:
        if profile.approval_status != VOLUNTEER_APPROVED or not profile.active or not profile.user.is_active:
            raise ValueError(f"{profile.user.display_name} is not an approved, active volunteer.")
        if day not in profile.days():
            raise ValueError(f"{profile.user.display_name} is not available on {day}.")
        for existing in profile.assignments:
            if (
                existing.status in ACTIVE_ASSIGNMENT_STATUSES
                and existing.day == day
                and existing.report_id != report.id
            ):
                raise ValueError(
                    f"{profile.user.display_name} already has an assignment on {day}. "
                    "Choose another volunteer or day."
                )
        unique[profile.id] = profile

    team = report.team
    if not team:
        team = CleanupTeam(
            name=f"Cleanup Team {report.id:03d}", report_id=report.id, created_by_id=admin_id
        )
        db.session.add(team)
        db.session.flush()

    created = []
    for profile in unique.values():
        linked_request = request_row
        if linked_request is None:
            linked_request = VolunteerRequest.query.filter_by(
                profile_id=profile.id, report_id=report.id, status=REQUEST_PENDING
            ).first()
        if linked_request and linked_request.assignment:
            linked_request = None
        assignment = CleanupAssignment(
            report_id=report.id,
            team_id=team.id,
            request_id=linked_request.id if linked_request else None,
            profile_id=profile.id,
            day=day,
            instructions=text(instructions, 1000),
            assigned_by_id=admin_id,
        )
        db.session.add(assignment)
        db.session.flush()
        if linked_request:
            linked_request.status = REQUEST_APPROVED
            linked_request.decided_at = utcnow()
            linked_request.decided_by_id = admin_id
        notify(
            profile.user_id,
            f"Assignment confirmed: {report.display_id}",
            f"You have been assigned to {report.title} on {day}. Check My Assignments for details.",
            "assignment",
            report.id,
            linked_request.id if linked_request else None,
        )
        notify(
            profile.user_id,
            f"Cleanup reminder: {report.display_id}",
            f"Your cleanup of {report.area} is scheduled for {day}. Bring the instructions listed in My Assignments.",
            "reminder",
            report.id,
            linked_request.id if linked_request else None,
        )
        created.append(assignment)

    if report.status != "Assigned":
        add_history(report, "Assigned", f"Cleanup team assigned for {day}.", admin_id)
        report.status = "Assigned"
    report.assigned_day = day
    report.updated_at = utcnow()
    notify(
        report.owner_id,
        f"Cleanup team assigned: {report.display_id}",
        f"A volunteer team has been assigned to your report for {day}.",
        "assignment",
        report.id,
    )
    notify_admins(
        "Volunteer assignment update",
        f"{len(created)} volunteer(s) assigned to {report.display_id} for {day}.",
        "assignment",
        report.id,
    )
    return created


# ---------------------------------------------------------------------------
# Routes: static shell and metadata
# ---------------------------------------------------------------------------
def register_routes(app):
    @app.route("/")
    @app.route("/index.html")
    def original_demo():
        return send_from_directory(BASE_DIR, "index.html")

    @app.route("/portal")
    def portal():
        return render_template("portal.html")

    @app.route("/health")
    @app.route("/api/health")
    def health():
        return api_ok(service="CleanCity", database="sqlite")

    @app.route("/static/<path:filename>")
    def static_uploads(filename):
        return send_from_directory(UPLOAD_DIR, filename)

    @app.route("/uploads/<path:filename>")
    def uploaded_photo(filename):
        if not Report.query.filter_by(photo_filename=filename).first():
            abort(404)
        return send_from_directory(UPLOAD_DIR, filename)

    @app.route("/styles.css")
    def original_styles():
        return send_from_directory(BASE_DIR, "styles.css")

    @app.route("/app.js")
    def original_script():
        return send_from_directory(BASE_DIR, "app.js")

    @app.route("/favicon.ico")
    def favicon():
        return "", 204

    @app.route("/assets/<path:filename>")
    def assets(filename):
        if filename not in STATIC_FILES:
            abort(404)
        return send_from_directory(BASE_DIR, filename)

    @app.route("/api/meta")
    def meta():
        return api_ok(
            areas=AREAS,
            days=DAYS,
            categories=CATEGORIES,
            statuses=STATUSES,
            requestable_statuses=REQUESTABLE_STATUSES,
            area_coords=AREA_COORDS,
        )

    @app.route("/api/session")
    def api_session():
        user = current_user.to_dict() if current_user.is_authenticated else None
        return api_ok(user=user, csrf_token=g.csrf_token or request.cookies.get(CSRF_COOKIE, ""))

    # -----------------------------------------------------------------------
    # Authentication
    # -----------------------------------------------------------------------
    @app.route("/api/auth/register", methods=["POST"])
    def register():
        data = body()
        try:
            role = data.get("role")
            if role not in ("citizen", "volunteer"):
                return api_error("Choose citizen or volunteer registration.", 400)
            full_name = text(data.get("full_name"), 120, True)
            email = text(data.get("email"), 160, True).lower()
            phone = text(data.get("phone"), 40, True)
            password = str(data.get("password") or "")
            if len(full_name) < 2:
                return api_error("Enter your full name.", 400)
            if not valid_email(email):
                return api_error("Enter a valid email address.", 400)
            if not valid_phone(phone):
                return api_error("Enter a valid phone number.", 400)
            if not valid_password(password):
                return api_error("Password must be at least 8 characters with letters and numbers.", 400)
            if User.query.filter_by(email=email).first():
                return api_error("An account with this email already exists.", 409)

            user = User(
                email=email, full_name=full_name, phone=phone, role=role, is_active=True, created_at=utcnow()
            )
            user.set_password(password)
            db.session.add(user)
            db.session.flush()

            if role == "volunteer":
                try:
                    areas = checked_list(data.get("areas"), AREAS)
                    days = checked_list(data.get("days"), DAYS)
                except ValueError as exc:
                    return api_error(str(exc), 400)
                if not areas or not days:
                    return api_error("Select at least one working area and one available day.", 400)
                profile = VolunteerProfile(
                    user_id=user.id,
                    bio=text(data.get("bio"), 1500),
                    approval_status=VOLUNTEER_PENDING,
                    active=False,
                )
                db.session.add(profile)
                db.session.flush()
                for day in days:
                    for area in areas:
                        db.session.add(VolunteerAvailability(profile_id=profile.id, day=day, area=area))
                notify_admins(
                    "New volunteer registration",
                    f"{full_name} registered and is waiting for approval.",
                    "volunteer",
                    request_id=None,
                )
            else:
                notify_admins("New citizen registration", f"{full_name} joined CleanCity.", "user")

            db.session.commit()
            login_user(user)
            return api_ok(user=user.to_dict(), message="Registration successful.")
        except ValueError as exc:
            db.session.rollback()
            return api_error(str(exc), 400)
        except Exception:
            db.session.rollback()
            return api_error("Registration could not be completed.", 500)

    @app.route("/api/auth/login", methods=["POST"])
    def login():
        data = body()
        email = text(data.get("email"), 160).lower()
        password = str(data.get("password") or "")
        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            return api_error("Incorrect email or password.", 401)
        if not user.is_active:
            return api_error("This account has been deactivated. Contact the administrator.", 403)
        login_user(user, remember=True)
        return api_ok(user=user.to_dict(), message="Signed in.")

    @app.route("/api/auth/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        return api_ok(message="Signed out.")

    # -----------------------------------------------------------------------
    # Reports (citizen + shared directory)
    # -----------------------------------------------------------------------
    @app.route("/api/reports", methods=["POST"])
    @role_required("citizen", "admin")
    def create_report():
        try:
            title = text(request.form.get("title"), 160, True)
            category = text(request.form.get("category"), 80, True)
            area = text(request.form.get("area"), 40, True)
            address = text(request.form.get("address"), 240, True)
            description = text(request.form.get("description"), 2000, True)
        except ValueError as exc:
            return api_error(str(exc), 400)
        if category not in CATEGORIES:
            return api_error("Choose a valid waste category.", 400)
        if area not in AREAS:
            return api_error("Choose a valid area.", 400)
        if len(description) < 15:
            return api_error("Description must be at least 15 characters.", 400)
        lat_raw, lng_raw = request.form.get("latitude", ""), request.form.get("longitude", "")
        if bool(lat_raw) != bool(lng_raw):
            return api_error("Enter both latitude and longitude, or leave both blank.", 400)
        try:
            lat = float(lat_raw) if lat_raw else AREA_COORDS[area][0]
            lng = float(lng_raw) if lng_raw else AREA_COORDS[area][1]
        except ValueError:
            return api_error("Enter valid coordinates.", 400)
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return api_error("Coordinates are outside the valid range.", 400)

        filename, photo_error = save_photo(request.files.get("photo"))
        if photo_error:
            return api_error(photo_error, 400)
        try:
            report = Report(
                title=title,
                category_id=categories_map()[category].id,
                area=area,
                address=address,
                description=description,
                latitude=lat,
                longitude=lng,
                photo_filename=filename,
                status="Submitted",
                owner_id=current_user.id,
                legacy_mine=False,
                legacy_team="Unassigned",
                created_at=utcnow(),
            )
            db.session.add(report)
            db.session.flush()
            add_history(report, "Submitted", "Submitted by the citizen.")
            notify(
                current_user.id,
                f"Report {report.display_id} submitted",
                "Your report was saved and is awaiting review.",
                "report",
                report.id,
            )
            notify_admins(
                "New citizen report",
                f"{report.display_id}: {report.title} in {report.area}.",
                "report",
                report.id,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            return api_error("The report could not be saved.", 500)
        return api_ok(report=report.to_dict(current_user, True), message=f"Report {report.display_id} submitted.")

    @app.route("/api/reports/<int:report_id>", methods=["DELETE"])
    @role_required("citizen", "admin")
    def delete_report(report_id):
        """Citizens delete their own reports; administrators cancel any report."""
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        if current_user.role == "citizen" and report.owner_id != current_user.id:
            return api_error("You can delete only your own reports.", 403)

        display_id = report.display_id
        title = report.title
        owner_id = report.owner_id
        reason = text(
            request.args.get("reason")
            or (request.get_json(silent=True) or {}).get("reason", ""),
            500,
        )
        note_suffix = f" Reason: {reason}" if reason else ""
        actor = current_user.display_name

        notify(
            owner_id,
            f"Report {display_id} removed",
            f"{display_id}: {title} was removed by {actor}.{note_suffix}",
            "report",
        )
        notify_admins(
            "Report removed",
            f"{display_id}: {title} was removed by {actor}.{note_suffix}",
            "report",
        )

        # Remove dependent records first so SQLite never sees an orphaned team,
        # assignment, request or history row.
        CleanupAssignment.query.filter_by(report_id=report_id).delete(synchronize_session=False)
        CleanupTeam.query.filter_by(report_id=report_id).delete(synchronize_session=False)
        db.session.delete(report)
        db.session.commit()
        return api_ok(message=f"Report {display_id} removed.", report_id=report_id)

    @app.route("/api/reports", methods=["GET"])
    @login_required
    def list_reports():
        query = Report.query
        search = (request.args.get("search") or "").strip().lower()
        category = request.args.get("category") or ""
        status = request.args.get("status") or ""
        area = request.args.get("area") or ""
        if request.args.get("mine") in ("1", "true", "True"):
            query = query.filter(Report.owner_id == current_user.id)
        if category:
            query = query.join(Category).filter(Category.name == category)
        if status:
            query = query.filter(Report.status == status)
        if area:
            query = query.filter(Report.area == area)
        reports = query.order_by(Report.created_at.desc()).all()
        if search:
            needle = search.replace("cc-", "")
            reports = [
                r
                for r in reports
                if needle in str(r.id)
                or needle in r.title.lower()
                or needle in r.address.lower()
                or needle in r.description.lower()
                or needle in r.area.lower()
            ]
        return api_ok(reports=[r.to_dict(current_user) for r in reports])

    @app.route("/api/reports/<int:report_id>", methods=["GET"])
    @login_required
    def report_detail(report_id):
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        data = report.to_dict(current_user, True)
        data["suggestions"] = suggestion_rows(report) if current_user.role == "admin" else None
        data["eligible_days"] = (
            eligible_days(current_user.volunteer_profile, report)
            if current_user.role == "volunteer" and current_user.volunteer_profile
            else []
        )
        data["my_assignment"] = None
        if current_user.role == "volunteer" and current_user.volunteer_profile:
            own = next(
                (
                    a
                    for a in report.assignments
                    if a.profile_id == current_user.volunteer_profile.id
                    and a.status != ASSIGNMENT_CANCELLED
                ),
                None,
            )
            data["my_assignment"] = own.to_dict("volunteer") if own else None
        return api_ok(report=data)

    @app.route("/api/categories")
    @login_required
    def categories():
        return api_ok(categories=[{"id": c.id, "name": c.name} for c in Category.query.order_by(Category.id)])

    # -----------------------------------------------------------------------
    # Volunteer: discovery, requests and assignments
    # -----------------------------------------------------------------------
    @app.route("/api/volunteer/profile")
    @role_required("volunteer")
    def volunteer_profile():
        profile, error = volunteer_or_error(require_approved=False)
        return error or api_ok(profile=profile.to_dict())

    @app.route("/api/volunteer/opportunities")
    @role_required("volunteer")
    def opportunities():
        profile, error = volunteer_or_error()
        if error:
            return error
        area = request.args.get("area") or ""
        day = request.args.get("day") or ""
        category = request.args.get("category") or ""
        status = request.args.get("status") or ""
        search = (request.args.get("search") or "").strip().lower()
        query = Report.query.join(Category)
        if area:
            query = query.filter(Report.area == area)
        if category:
            query = query.filter(Category.name == category)
        if status:
            query = query.filter(Report.status == status)
        else:
            query = query.filter(Report.status.in_(REQUESTABLE_STATUSES))
        if search:
            query = query.filter(
                or_(
                    Report.title.ilike(f"%{search}%"),
                    Report.area.ilike(f"%{search}%"),
                    Category.name.ilike(f"%{search}%"),
                )
            )
        reports = query.order_by(Report.created_at.desc()).all()
        results = []
        for report in reports:
            days = eligible_days(profile, report)
            if day and day not in days:
                continue
            results.append(report.to_dict(current_user))
            results[-1]["eligible_days"] = days
            results[-1]["can_request"] = bool(days)
        if search and (search.isdigit() or "cc-" in search):
            needle = search.replace("cc-", "")
            results = [r for r in results if needle in str(r["id"])]
        return api_ok(reports=results, total_available=len(results))

    @app.route("/api/volunteer/opportunities/<int:report_id>")
    @role_required("volunteer")
    def opportunity_detail(report_id):
        profile, error = volunteer_or_error()
        if error:
            return error
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        data = report.to_dict(current_user, True)
        data["eligible_days"] = eligible_days(profile, report)
        data["can_request"] = bool(data["eligible_days"])
        existing = VolunteerRequest.query.filter_by(profile_id=profile.id, report_id=report_id).first()
        data["my_request"] = existing.to_dict() if existing else None
        own_assignment = next(
            (
                a
                for a in report.assignments
                if a.profile_id == profile.id and a.status != ASSIGNMENT_CANCELLED
            ),
            None,
        )
        data["my_assignment"] = own_assignment.to_dict("volunteer") if own_assignment else None
        return api_ok(report=data)

    @app.route("/api/volunteer/requests", methods=["POST"])
    @role_required("volunteer")
    def create_volunteer_request():
        profile, error = volunteer_or_error()
        if error:
            return error
        data = body()
        try:
            report_id = int(data.get("report_id"))
        except (TypeError, ValueError):
            return api_error("Choose a valid report.", 400)
        day = str(data.get("day") or "")
        if day not in DAYS:
            return api_error("Choose a valid cleanup day.", 400)
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        if report.status not in REQUESTABLE_STATUSES or report.active_assignments():
            return api_error("This report is no longer eligible for cleanup requests.", 409)
        if day not in eligible_days(profile, report):
            return api_error(
                "You are not available on that day, or you already have an assignment then.", 400
            )
        if VolunteerRequest.query.filter_by(profile_id=profile.id, report_id=report_id).first():
            return api_error("You have already submitted a request for this report.", 409)
        try:
            row = VolunteerRequest(
                profile_id=profile.id,
                report_id=report_id,
                day=day,
                message=text(data.get("message"), 800),
                status=REQUEST_PENDING,
            )
            db.session.add(row)
            db.session.flush()
            notify_admins(
                "New volunteer cleanup request",
                f"{current_user.display_name} requested {report.display_id} for {day}.",
                "request",
                report.id,
                row.id,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            return api_error("The request could not be submitted.", 500)
        return api_ok(request=row.to_dict(), message="Request sent to the administrator for approval.")

    @app.route("/api/volunteer/requests")
    @role_required("volunteer")
    def my_requests():
        profile, error = volunteer_or_error(require_approved=False)
        if error:
            return error
        rows = (
            VolunteerRequest.query.filter_by(profile_id=profile.id)
            .order_by(VolunteerRequest.requested_at.desc())
            .all()
        )
        return api_ok(requests=[r.to_dict() for r in rows])

    @app.route("/api/volunteer/requests/<int:request_id>", methods=["DELETE"])
    @role_required("volunteer")
    def cancel_request(request_id):
        profile, error = volunteer_or_error(require_approved=False)
        if error:
            return error
        row = db.session.get(VolunteerRequest, request_id)
        if not row or row.profile_id != profile.id:
            return api_error("Request not found.", 404)
        if row.status != REQUEST_PENDING:
            return api_error("Only pending requests can be cancelled.", 409)
        row.status = REQUEST_CANCELLED
        row.decided_at = utcnow()
        notify_admins(
            "Volunteer request cancelled",
            f"{current_user.display_name} cancelled the request for {row.report.display_id}.",
            "request",
            row.report_id,
            row.id,
        )
        db.session.commit()
        return api_ok(message="Request cancelled.")

    @app.route("/api/volunteer/assignments")
    @role_required("volunteer")
    def my_assignments():
        profile, error = volunteer_or_error(require_approved=False)
        if error:
            return error
        rows = (
            CleanupAssignment.query.filter_by(profile_id=profile.id)
            .order_by(CleanupAssignment.assigned_at.desc())
            .all()
        )
        return api_ok(assignments=[a.to_dict("volunteer") for a in rows])

    @app.route("/api/volunteer/assignments/<int:assignment_id>/start", methods=["POST"])
    @role_required("volunteer")
    def start_assignment(assignment_id):
        profile, error = volunteer_or_error()
        if error:
            return error
        assignment = db.session.get(CleanupAssignment, assignment_id)
        if not assignment or assignment.profile_id != profile.id:
            return api_error("Assignment not found.", 404)
        if assignment.status != ASSIGNMENT_SCHEDULED:
            return api_error("This assignment cannot be started.", 409)
        assignment.status = ASSIGNMENT_ACTIVE
        assignment.started_at = utcnow()
        report = assignment.report
        if report.status == "Assigned":
            add_history(report, "In Progress", "Volunteer started the cleanup.", current_user.id)
            report.status = "In Progress"
        notify_admins(
            "Cleanup started",
            f"{current_user.display_name} started work on {report.display_id}.",
            "assignment",
            report.id,
        )
        db.session.commit()
        return api_ok(assignment=assignment.to_dict("volunteer"), message="Cleanup marked as active.")

    @app.route("/api/volunteer/assignments/<int:assignment_id>/complete", methods=["POST"])
    @role_required("volunteer")
    def complete_assignment(assignment_id):
        profile, error = volunteer_or_error()
        if error:
            return error
        assignment = db.session.get(CleanupAssignment, assignment_id)
        if not assignment or assignment.profile_id != profile.id:
            return api_error("Assignment not found.", 404)
        if assignment.status not in (ASSIGNMENT_ACTIVE, ASSIGNMENT_SCHEDULED):
            return api_error("This cleanup cannot be marked complete.", 409)
        assignment.status = ASSIGNMENT_COMPLETED
        assignment.completed_at = utcnow()
        notify_admins(
            "Cleanup completion submitted for verification",
            f"{current_user.display_name} marked {assignment.report.display_id} complete. "
            "Administrator verification is required.",
            "verification",
            assignment.report_id,
        )
        db.session.commit()
        return api_ok(
            assignment=assignment.to_dict("volunteer"),
            message="Completion submitted. An administrator must verify it before the report is resolved.",
        )

    @app.route("/api/volunteer/assignments/<int:assignment_id>/cancel", methods=["POST"])
    @role_required("volunteer")
    def withdraw_assignment(assignment_id):
        """Let a volunteer withdraw from a cleanup before it starts."""
        profile, error = volunteer_or_error()
        if error:
            return error
        assignment = db.session.get(CleanupAssignment, assignment_id)
        if not assignment or assignment.profile_id != profile.id:
            return api_error("Assignment not found.", 404)
        if assignment.status != ASSIGNMENT_SCHEDULED:
            return api_error("Only a scheduled cleanup can be withdrawn.", 409)

        report = assignment.report
        assignment.status = ASSIGNMENT_CANCELLED
        add_history(
            report,
            report.status,
            f"{current_user.display_name} withdrew from the scheduled cleanup on {assignment.day}.",
            current_user.id,
            from_status=report.status,
        )
        notify_admins(
            "Volunteer withdrew",
            f"{current_user.display_name} withdrew from {report.display_id} on {assignment.day}.",
            "assignment",
            report.id,
        )
        db.session.commit()
        return api_ok(
            assignment=assignment.to_dict("volunteer"),
            message="Withdrawn from the scheduled cleanup.",
        )

    # -----------------------------------------------------------------------
    # Admin: volunteers, availability, requests, assignments, reports, users
    # -----------------------------------------------------------------------
    @app.route("/api/admin/stats")
    @role_required("admin")
    def admin_stats():
        return api_ok(
            stats={
                "reports": Report.query.count(),
                "open_reports": Report.query.filter(Report.status != "Resolved").count(),
                "volunteers": VolunteerProfile.query.count(),
                "pending_volunteers": VolunteerProfile.query.filter_by(approval_status=VOLUNTEER_PENDING).count(),
                "pending_requests": VolunteerRequest.query.filter_by(status=REQUEST_PENDING).count(),
                "active_assignments": CleanupAssignment.query.filter(
                    CleanupAssignment.status.in_(ACTIVE_ASSIGNMENT_STATUSES)
                ).count(),
                "unread_notifications": Notification.query.filter_by(
                    user_id=current_user.id, is_read=False
                ).count(),
            }
        )

    @app.route("/api/admin/volunteers")
    @role_required("admin")
    def admin_volunteers():
        profiles = (
            VolunteerProfile.query.join(User, VolunteerProfile.user_id == User.id)
            .order_by(User.full_name)
            .all()
        )
        return api_ok(volunteers=[p.to_dict() for p in profiles])

    @app.route("/api/admin/volunteers/<int:profile_id>")
    @role_required("admin")
    def admin_volunteer_detail(profile_id):
        profile = db.session.get(VolunteerProfile, profile_id)
        if not profile:
            return api_error("Volunteer not found.", 404)
        data = profile.to_dict()
        data["assignments"] = [a.to_dict("admin") for a in profile.assignments]
        data["requests"] = [r.to_dict("admin") for r in profile.requests]
        return api_ok(volunteer=data)

    @app.route("/api/admin/volunteers/<int:profile_id>/review", methods=["POST"])
    @role_required("admin")
    def admin_volunteer_review(profile_id):
        profile = db.session.get(VolunteerProfile, profile_id)
        if not profile:
            return api_error("Volunteer not found.", 404)
        if profile.approval_status != VOLUNTEER_PENDING:
            return api_error("This registration has already been reviewed.", 409)
        data = body()
        action = data.get("action")
        if action not in ("approve", "reject"):
            return api_error("Choose approve or reject.", 400)
        reason = text(data.get("reason"), 500)
        if action == "reject" and len(reason) < 3:
            return api_error("Give a short reason for rejecting this volunteer.", 400)
        profile.approval_status = VOLUNTEER_APPROVED if action == "approve" else VOLUNTEER_REJECTED
        profile.active = action == "approve"
        profile.rejected_reason = reason if action == "reject" else ""
        profile.reviewed_at = utcnow()
        profile.reviewed_by_id = current_user.id
        notify(
            profile.user_id,
            "Volunteer registration approved" if action == "approve" else "Volunteer registration rejected",
            "You can now discover and request cleanup work." if action == "approve" else reason,
            "volunteer",
        )
        db.session.commit()
        return api_ok(volunteer=profile.to_dict(), message="Volunteer registration updated.")

    @app.route("/api/admin/volunteers/<int:profile_id>/active", methods=["POST"])
    @role_required("admin")
    def admin_volunteer_active(profile_id):
        profile = db.session.get(VolunteerProfile, profile_id)
        if not profile:
            return api_error("Volunteer not found.", 404)
        active = bool(body().get("active"))
        if active and profile.approval_status != VOLUNTEER_APPROVED:
            return api_error("Approve this volunteer before activating the account.", 409)
        profile.active = active
        profile.user.is_active = active
        notify(
            profile.user_id,
            "Volunteer account activated" if active else "Volunteer account deactivated",
            "Your volunteer account status was changed by the administrator.",
            "volunteer",
        )
        db.session.commit()
        return api_ok(volunteer=profile.to_dict(), message="Volunteer account status updated.")

    @app.route("/api/admin/availability")
    @role_required("admin")
    def admin_availability():
        area = request.args.get("area") or ""
        day = request.args.get("day") or ""
        approval = request.args.get("approval") or ""
        assignment = request.args.get("assignment") or ""
        profiles = VolunteerProfile.query.join(User, VolunteerProfile.user_id == User.id).all()
        rows = []
        for profile in profiles:
            areas = profile.areas()
            days = profile.days()
            if area and area not in areas:
                continue
            if day and day not in days:
                continue
            if approval and profile.approval_status != approval:
                continue
            status = profile.assignment_status()
            if assignment == "assigned" and status == "Available":
                continue
            if assignment == "available" and status != "Available":
                continue
            rows.append(profile.to_dict())
        return api_ok(volunteers=rows)

    @app.route("/api/admin/reports/<int:report_id>/suggestions")
    @role_required("admin")
    def admin_suggestions(report_id):
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        return api_ok(report=report.to_dict(current_user, True), suggestions=suggestion_rows(report))

    @app.route("/api/admin/reports/<int:report_id>/assign", methods=["POST"])
    @role_required("admin")
    def admin_assign(report_id):
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        if report.status == "Resolved":
            return api_error("A resolved report cannot be reassigned.", 409)
        data = body()
        ids = data.get("volunteer_ids") or []
        if not isinstance(ids, list):
            return api_error("Select one or more volunteers.", 400)
        profiles = []
        for value in ids:
            profile = db.session.get(VolunteerProfile, int(value))
            if profile:
                profiles.append(profile)
        try:
            assignments = assign_volunteers(
                report, profiles, str(data.get("day") or ""), data.get("instructions") or "", current_user.id
            )
            db.session.commit()
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            return api_error(str(exc), 400)
        except Exception:
            db.session.rollback()
            return api_error("The assignment could not be saved.", 500)
        return api_ok(assignments=[a.to_dict("admin") for a in assignments], message="Cleanup team assigned.")

    @app.route("/api/admin/requests")
    @role_required("admin")
    def admin_requests():
        status = request.args.get("status") or ""
        area = request.args.get("area") or ""
        query = (
            VolunteerRequest.query.join(VolunteerProfile)
            .join(User, VolunteerProfile.user_id == User.id)
            .join(Report, VolunteerRequest.report_id == Report.id)
        )
        if status:
            query = query.filter(VolunteerRequest.status == status)
        if area:
            query = query.filter(Report.area == area)
        rows = query.order_by(VolunteerRequest.requested_at.desc()).all()
        return api_ok(requests=[r.to_dict("admin") for r in rows])

    @app.route("/api/admin/requests/<int:request_id>/review", methods=["POST"])
    @role_required("admin")
    def admin_request_review(request_id):
        row = db.session.get(VolunteerRequest, request_id)
        if not row:
            return api_error("Request not found.", 404)
        if row.status != REQUEST_PENDING:
            return api_error("This request has already been decided.", 409)
        data = body()
        action = data.get("action")
        if action not in ("approve", "reject"):
            return api_error("Choose approve or reject.", 400)
        report = row.report
        if action == "reject":
            reason = text(data.get("reason"), 500)
            if len(reason) < 3:
                return api_error("Give a short reason for rejecting this request.", 400)
            row.status = REQUEST_REJECTED
            row.reason = reason
            row.decided_at = utcnow()
            row.decided_by_id = current_user.id
            notify(
                row.profile.user_id,
                f"Cleanup request rejected: {report.display_id}",
                reason,
                "request",
                report.id,
                row.id,
            )
            db.session.commit()
            return api_ok(message="Request rejected and the volunteer was notified.")

        day = str(data.get("day") or row.day)
        try:
            assignments = assign_volunteers(
                report,
                [row.profile],
                day,
                data.get("instructions") or row.message,
                current_user.id,
                request_row=row,
            )
            db.session.commit()
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            return api_error(str(exc), 400)
        except Exception:
            db.session.rollback()
            return api_error("The request could not be approved.", 500)
        return api_ok(
            assignments=[a.to_dict("admin") for a in assignments],
            message="Request approved and assignment created.",
        )

    @app.route("/api/admin/assignments")
    @role_required("admin")
    def admin_assignments():
        status = request.args.get("status") or ""
        query = (
            CleanupAssignment.query.join(VolunteerProfile)
            .join(User, VolunteerProfile.user_id == User.id)
            .join(Report, CleanupAssignment.report_id == Report.id)
        )
        if status:
            query = query.filter(CleanupAssignment.status == status)
        rows = query.order_by(CleanupAssignment.assigned_at.desc()).all()
        return api_ok(assignments=[a.to_dict("admin") for a in rows])

    @app.route("/api/admin/assignments/<int:assignment_id>/cancel", methods=["POST"])
    @role_required("admin")
    def admin_cancel_assignment(assignment_id):
        assignment = db.session.get(CleanupAssignment, assignment_id)
        if not assignment:
            return api_error("Assignment not found.", 404)
        if assignment.status in (ASSIGNMENT_CANCELLED, ASSIGNMENT_VERIFIED):
            return api_error("This assignment cannot be cancelled.", 409)
        assignment.status = ASSIGNMENT_CANCELLED
        report = assignment.report
        remaining = [a for a in report.active_assignments() if a.status != ASSIGNMENT_CANCELLED]
        if not remaining and report.status in ("Assigned", "In Progress"):
            add_history(report, "Awaiting Volunteer Assignment", "Assignment cancelled by administrator.")
            report.status = "Awaiting Volunteer Assignment"
            report.assigned_day = None
        notify(
            assignment.profile.user_id,
            f"Assignment cancelled: {report.display_id}",
            "The administrator cancelled your assignment. You can request other eligible reports.",
            "assignment",
            report.id,
        )
        db.session.commit()
        return api_ok(message="Assignment cancelled.")

    @app.route("/api/admin/assignments/<int:assignment_id>/verify", methods=["POST"])
    @role_required("admin")
    def admin_verify_assignment(assignment_id):
        assignment = db.session.get(CleanupAssignment, assignment_id)
        if not assignment:
            return api_error("Assignment not found.", 404)
        if assignment.status != ASSIGNMENT_COMPLETED:
            return api_error("Only a submitted completion can be verified.", 409)
        note = text(body().get("note"), 1000)
        if len(note) < 10:
            return api_error("Add a verification note of at least 10 characters.", 400)
        report = assignment.report
        assignment.status = ASSIGNMENT_VERIFIED
        assignment.verified_at = utcnow()
        assignment.verified_by_id = current_user.id
        if report.status != "Resolved":
            add_history(report, "Resolved", note, current_user.id)
            report.status = "Resolved"
            report.resolved_at = utcnow()
            report.resolution_note = note
        for other in report.assignments:
            if other.status == ASSIGNMENT_COMPLETED:
                other.status = ASSIGNMENT_VERIFIED
                other.verified_at = utcnow()
                other.verified_by_id = current_user.id
        for request_row in report.requests:
            if request_row.status == REQUEST_APPROVED and request_row.assignment:
                request_row.status = REQUEST_COMPLETED
        notify(
            assignment.profile.user_id,
            f"Cleanup verified: {report.display_id}",
            "Your completed cleanup was verified and the report is now resolved.",
            "verification",
            report.id,
        )
        notify(
            report.owner_id,
            f"Report resolved: {report.display_id}",
            "The cleanup team's work was verified and your report is resolved.",
            "report",
            report.id,
        )
        db.session.commit()
        return api_ok(message="Cleanup verified and report resolved.")

    @app.route("/api/admin/reports/<int:report_id>/status", methods=["POST"])
    @role_required("admin")
    def admin_report_status(report_id):
        report = db.session.get(Report, report_id)
        if not report:
            return api_error("Report not found.", 404)
        data = body()
        next_status = str(data.get("status") or "")
        note = text(data.get("note"), 1000)
        allowed = {
            "Submitted": ["Under Review"],
            "Under Review": ["Awaiting Volunteer Assignment", "In Progress"],
            "Awaiting Volunteer Assignment": ["Assigned", "In Progress"],
            "Assigned": ["In Progress", "Awaiting Volunteer Assignment"],
            "In Progress": ["Resolved"],
            "Resolved": [],
        }
        if next_status not in allowed.get(report.status, []):
            return api_error(
                f"Cannot move from {report.status} to {next_status}.", 409
            )
        if next_status in ("In Progress", "Resolved") and not report.active_assignments() and report.legacy_team == "Unassigned":
            return api_error("Assign a cleanup team before starting work or resolving.", 409)
        if next_status == "Resolved" and len(note) < 10:
            return api_error("Add a resolution note of at least 10 characters.", 400)
        previous = report.status
        report.status = next_status
        if next_status == "Resolved":
            report.resolved_at = utcnow()
            report.resolution_note = note
        if next_status == "Awaiting Volunteer Assignment":
            report.assigned_day = None
        add_history(report, next_status, note or f"Status updated to {next_status}.", current_user.id)
        report.updated_at = utcnow()
        notify(
            report.owner_id,
            f"Report {report.display_id} updated",
            f"Your report is now {next_status.lower()}.",
            "report",
            report.id,
        )
        db.session.commit()
        return api_ok(report=report.to_dict(current_user, True), message="Report status updated.")

    @app.route("/api/admin/users")
    @role_required("admin")
    def admin_users_list():
        users = User.query.order_by(User.role, User.full_name).all()
        return api_ok(users=[u.to_dict() for u in users])

    @app.route("/api/admin/users/<int:user_id>/active", methods=["POST"])
    @role_required("admin")
    def admin_user_active(user_id):
        user = db.session.get(User, user_id)
        if not user:
            return api_error("User not found.", 404)
        if user.id == current_user.id:
            return api_error("You cannot deactivate your own account.", 400)
        user.is_active = bool(body().get("active"))
        if user.volunteer_profile and not user.is_active:
            user.volunteer_profile.active = False
        db.session.commit()
        return api_ok(user=user.to_dict(), message="User status updated.")

    @app.route("/api/admin/import-legacy", methods=["POST"])
    @role_required("admin")
    def import_legacy():
        """Import the original localStorage export (same shape as app.js state)."""
        data = body()
        records = data.get("reports")
        if not isinstance(records, list):
            return api_error("Provide a JSON object with a reports array.", 400)
        cats = categories_map()
        imported = 0
        errors = []
        for item in records:
            try:
                rid = int(item.get("id"))
            except (TypeError, ValueError):
                errors.append("A report had no numeric ID.")
                continue
            existing = db.session.get(Report, rid)
            category = item.get("category")
            area = item.get("area")
            if category not in cats or area not in AREAS:
                errors.append(f"CC-{rid} has an unknown category or area.")
                continue
            coords = AREA_COORDS[area]
            created = item.get("created") or utcnow().isoformat()
            try:
                created_at = datetime_fromiso(created)
            except ValueError:
                created_at = utcnow()
            resolved_at = datetime_fromiso(item.get("resolved")) if item.get("resolved") else None
            status = item.get("status", "Submitted")
            if status not in STATUSES:
                status = "Submitted"
            if existing:
                # Preserve the imported values; do not duplicate the record.
                existing.title = text(item.get("title"), 160) or existing.title
                existing.address = text(item.get("address"), 240) or existing.address
                existing.description = text(item.get("description"), 2000) or existing.description
                existing.status = status
                existing.legacy_mine = bool(item.get("mine"))
                existing.legacy_team = text(item.get("team"), 80) or "Unassigned"
                existing.resolved_at = resolved_at
            else:
                report = Report(
                    id=rid,
                    title=text(item.get("title"), 160, True),
                    category_id=cats[category].id,
                    area=area,
                    address=text(item.get("address"), 240, True),
                    description=text(item.get("description"), 2000, True),
                    latitude=float(item.get("lat") or coords[0]),
                    longitude=float(item.get("lng") or coords[1]),
                    status=status,
                    legacy_mine=bool(item.get("mine")),
                    legacy_team=text(item.get("team"), 80) or "Unassigned",
                    created_at=created_at,
                    resolved_at=resolved_at,
                    resolution_note=text(item.get("resolution"), 1000),
                )
                db.session.add(report)
                db.session.flush()
                for entry in item.get("history") or []:
                    db.session.add(
                        ReportHistory(
                            report_id=rid,
                            from_status=entry.get("from_status"),
                            to_status=entry.get("to_status") or entry.get("status") or status,
                            note=text(entry.get("note"), 1000),
                            created_at=datetime_fromiso(entry.get("date")) if entry.get("date") else created_at,
                        )
                    )
            if item.get("photo") and str(item["photo"]).startswith("data:image/"):
                filename, photo_error = save_data_url_photo(item["photo"])
                if not photo_error and filename:
                    (existing or report).photo_filename = filename
                else:
                    errors.append(f"CC-{rid} photo: {photo_error}")
            imported += 1
        db.session.commit()
        return api_ok(imported=imported, errors=errors, message=f"Imported {imported} report(s).")

    # -----------------------------------------------------------------------
    # Notifications
    # -----------------------------------------------------------------------
    @app.route("/api/notifications")
    @login_required
    def notifications():
        rows = (
            Notification.query.filter_by(user_id=current_user.id)
            .order_by(Notification.created_at.desc())
            .all()
        )
        return api_ok(
            notifications=[n.to_dict() for n in rows],
            unread=sum(1 for n in rows if not n.is_read),
        )

    @app.route("/api/notifications/read", methods=["POST"])
    @login_required
    def notifications_read():
        data = body()
        query = Notification.query.filter_by(user_id=current_user.id)
        if data.get("all") or not data.get("ids"):
            rows = query.all()
        else:
            ids = [int(i) for i in data["ids"] if str(i).isdigit()]
            rows = query.filter(Notification.id.in_(ids)).all()
        for row in rows:
            row.is_read = True
        db.session.commit()
        return api_ok(updated=len(rows))


def datetime_fromiso(value):
    from datetime import datetime

    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)


if __name__ == "__main__":
    application = create_app()
    debug = os.environ.get("CLEANCITY_DEBUG", "1") == "1"
    application.run(host="127.0.0.1", port=8000, debug=debug, use_reloader=debug)
