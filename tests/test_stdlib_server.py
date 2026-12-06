"""Tests for the dependency-free CleanCity demo server.

Run with:
    python -m unittest discover -s tests -p "test_stdlib_server.py"
"""

from __future__ import annotations

import base64
import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import server


class StdlibServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "cleancity-demo.sqlite3"
        self._start()

    def tearDown(self) -> None:
        self._stop()
        self.tmp.cleanup()

    def _start(self) -> None:
        self.httpd = server.create_server(port=0, db_path=self.db_path)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def _stop(self) -> None:
        if getattr(self, "httpd", None) is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.thread.join(timeout=3)
            self.httpd = None

    def _restart(self) -> None:
        self._stop()
        self._start()

    def request(self, method: str, path: str, payload=None, headers=None):
        data = None
        request_headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        req = urllib.request.Request(
            self.base + path, data=data, headers=request_headers, method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                body = response.read()
                parsed = json.loads(body) if body and path.startswith("/api/") else body
                return response.status, parsed, dict(response.headers)
        except urllib.error.HTTPError as error:
            with error:
                body = error.read()
                headers = dict(error.headers)
                status = error.code
            parsed = json.loads(body) if body else None
            return status, parsed, headers

    def state(self):
        status, data, _ = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        return data

    def put(self, state, revision=None):
        payload = {"state": state}
        if revision is not None:
            payload["revision"] = revision
        return self.request("PUT", "/api/state", payload)

    def test_health_and_seeded_state(self):
        status, health, headers = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])
        self.assertEqual(health["database"], "sqlite3")
        self.assertIn("no-store", headers.get("Cache-Control", ""))

        data = self.state()
        self.assertEqual(data["revision"], 0)
        self.assertEqual(len(data["state"]["reports"]), 6)
        self.assertEqual(data["state"]["nextId"], 107)
        self.assertEqual(
            [r["id"] for r in data["state"]["reports"]], [101, 102, 103, 104, 105, 106]
        )
        self.assertEqual(data["state"]["reports"][0]["status"], "In Progress")

    def test_valid_state_is_saved_and_survives_server_restart(self):
        current = self.state()
        state = copy.deepcopy(current["state"])
        state["reports"][1]["title"] = "Updated market waste report"

        status, saved, _ = self.put(state, current["revision"])
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["revision"], 1)

        self.assertEqual(self.state()["state"]["reports"][1]["title"], "Updated market waste report")
        self._restart()
        self.assertEqual(self.state()["revision"], 1)
        self.assertEqual(self.state()["state"]["reports"][1]["title"], "Updated market waste report")

    def test_revision_log_records_each_successful_save(self):
        status, log, _ = self.request("GET", "/api/revisions")
        self.assertEqual(status, 200)
        self.assertEqual([row["revision"] for row in log["revisions"]], [0])

        current = self.state()
        state = copy.deepcopy(current["state"])
        state["reports"][0]["title"] = "Logged update"
        status, saved, _ = self.put(state, current["revision"])
        self.assertEqual(status, 200, saved)

        status, log, _ = self.request("GET", "/api/revisions")
        self.assertEqual(status, 200)
        self.assertEqual([row["revision"] for row in log["revisions"]], [1, 0])
        self.assertEqual(log["revisions"][0]["note"], "Saved through PUT /api/state")

    def test_team_assignment_and_status_change_are_persisted(self):
        current = self.state()
        state = copy.deepcopy(current["state"])
        report = next(r for r in state["reports"] if r["id"] == 102)
        report["status"] = "In Progress"
        report["team"] = "Demo Team North"
        report["history"].append(
            {"status": "In Progress", "date": "2026-11-26T08:00:00Z", "note": "Assigned to Demo Team North."}
        )

        status, saved, _ = self.put(state, current["revision"])
        self.assertEqual(status, 200, saved)

        stored = next(r for r in self.state()["state"]["reports"] if r["id"] == 102)
        self.assertEqual(stored["status"], "In Progress")
        self.assertEqual(stored["team"], "Demo Team North")
        self.assertEqual(stored["history"][-1]["note"], "Assigned to Demo Team North.")

    def test_invalid_input_is_rejected_without_changing_revision(self):
        base = self.state()["state"]
        bad_png = base64.b64encode(b"this is not a png").decode("ascii")

        mutations = {
            "category": lambda s: s["reports"][0].update(category="Unknown waste"),
            "status": lambda s: s["reports"][0].update(status="Done"),
            "latitude": lambda s: s["reports"][0].update(lat=999),
            "identifier": lambda s: s["reports"][0].update(id="101"),
            "photo signature": lambda s: s["reports"][0].update(
                photo=f"data:image/png;base64,{bad_png}"
            ),
            "oversized photo": lambda s: s["reports"][0].update(
                photo="data:image/png;base64,"
                + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * (server.MAX_PHOTO_BYTES + 1)).decode("ascii")
            ),
            "history/status mismatch": lambda s: s["reports"][0].update(status="Resolved"),
        }

        for label, mutate in mutations.items():
            with self.subTest(label=label):
                candidate = copy.deepcopy(base)
                mutate(candidate)
                status, error, _ = self.put(candidate, 0)
                self.assertEqual(status, 400, f"{label}: {error}")
                self.assertIn("error", error)
                self.assertEqual(self.state()["revision"], 0)

    def test_valid_photo_signatures_are_accepted(self):
        signatures = {
            "image/png": b"\x89PNG\r\n\x1a\n" + b"valid-ish-payload",
            "image/jpeg": b"\xff\xd8\xff\xe0" + b"valid-ish-payload",
            "image/webp": b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"valid-ish-payload",
        }
        for mime, raw in signatures.items():
            with self.subTest(mime=mime):
                current = self.state()
                state = copy.deepcopy(current["state"])
                state["reports"][0]["photo"] = (
                    f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
                )
                status, saved, _ = self.put(state, current["revision"])
                self.assertEqual(status, 200, saved)

    def test_stale_revision_is_rejected_and_returns_current_state(self):
        first = self.state()
        state = copy.deepcopy(first["state"])
        state["reports"][0]["title"] = "First tab update"
        status, saved, _ = self.put(state, first["revision"])
        self.assertEqual(status, 200, saved)

        stale_state = copy.deepcopy(first["state"])
        stale_state["reports"][0]["title"] = "Stale tab update"
        status, conflict, _ = self.put(stale_state, first["revision"])
        self.assertEqual(status, 409)
        self.assertIn("Stale revision", conflict["error"])
        self.assertEqual(conflict["revision"], 1)
        self.assertEqual(conflict["state"]["reports"][0]["title"], "First tab update")
        self.assertEqual(self.state()["revision"], 1)

    def test_state_fields_support_search_filters_and_csv_export(self):
        state = self.state()["state"]
        query = "market"
        matches = [
            r
            for r in state["reports"]
            if query in " ".join(str(r[field]) for field in ("title", "address", "id")).lower()
        ]
        self.assertEqual([r["id"] for r in matches], [102])

        filtered = [
            r
            for r in state["reports"]
            if r["category"] == "Household waste" and r["status"] != "Resolved"
        ]
        self.assertEqual([r["id"] for r in filtered], [102])

        csv_fields = (
            "id",
            "title",
            "category",
            "area",
            "address",
            "status",
            "team",
            "created",
            "resolved",
            "lat",
            "lng",
        )
        for report in state["reports"]:
            for field in csv_fields:
                self.assertIn(field, report)

    def test_static_frontend_and_api_404(self):
        status, body, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"CleanCity", body)

        status, body, _ = self.request("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"cleancity-frontend-v1", body)

        status, body, _ = self.request("GET", "/assets/portal-bridge.js")
        self.assertEqual(status, 200)

        status, error, _ = self.request("GET", "/api/does-not-exist")
        self.assertEqual(status, 404)
        self.assertFalse(error["ok"])

        status, session, _ = self.request("GET", "/api/session")
        self.assertEqual(status, 200)
        self.assertEqual(session["csrf_token"], "")

        status, portal_notice, _ = self.request("GET", "/portal")
        self.assertEqual(status, 200)
        self.assertIn(b"Role login runs on", portal_notice)
        self.assertIn(b"start.py", portal_notice)

        status, _, _ = self.request("GET", "/favicon.ico")
        self.assertEqual(status, 204)


if __name__ == "__main__":
    unittest.main()
