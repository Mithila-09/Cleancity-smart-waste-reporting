"""CleanCity local demo server.

This backend intentionally uses only the Python standard library:

    python3 server.py

It serves the original frontend and exposes a tiny SQLite-backed state API:

    GET  /api/health
    GET  /api/state
    PUT  /api/state
    GET  /api/revisions

The server binds to 127.0.0.1 only. No third-party package is required.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "instance" / "cleancity-demo.sqlite3"

MAX_BODY_BYTES = 12 * 1024 * 1024
MAX_PHOTO_BYTES = 2 * 1024 * 1024
MAX_REPORTS = 2000
MAX_NOTIFICATIONS = 2000

CATEGORIES = (
    "Household waste",
    "Plastic waste",
    "Construction waste",
    "Overflowing bin",
)
AREAS = (
    "Agrabad",
    "Chawkbazar",
    "GEC Circle",
    "Halishahar",
    "Khulshi",
    "Panchlaish",
)
STATUSES = ("Submitted", "Under Review", "In Progress", "Resolved")
TEAMS = ("Unassigned", "Demo Team North", "Demo Team Central", "Demo Team South")
AREA_COORDS = {
    "Agrabad": (22.3248, 91.8111),
    "Chawkbazar": (22.3526, 91.8425),
    "GEC Circle": (22.3597, 91.8211),
    "Halishahar": (22.3357, 91.7799),
    "Khulshi": (22.3668, 91.8126),
    "Panchlaish": (22.3667, 91.8326),
}

STATIC_ROUTES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/styles.css": "styles.css",
    "/app.js": "app.js",
    "/portal-bridge.js": "portal-bridge.js",
    "/portal.css": "portal.css",
    "/portal.js": "portal.js",
    "/assets/styles.css": "styles.css",
    "/assets/portal.css": "portal.css",
    "/assets/portal.js": "portal.js",
    "/assets/portal-bridge.js": "portal-bridge.js",
}

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}

DATA_URL_RE = re.compile(
    r"^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})$"
)


class ValidationError(ValueError):
    """Raised when a submitted state does not satisfy the demo rules."""


# ---------------------------------------------------------------------------
# Seed data (matches the original browser demo)
# ---------------------------------------------------------------------------
def _utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def seed_state() -> dict:
    rows = [
        (
            101,
            "Overflowing bin near CDA Avenue",
            "Overflowing bin",
            "GEC Circle",
            "CDA Avenue, near the public footpath",
            "The public bin is overflowing onto the footpath. Pedestrians have to walk around it.",
            "In Progress",
            "Demo Team Central",
            "2026-10-16T08:30:00Z",
            None,
        ),
        (
            102,
            "Household waste beside the market",
            "Household waste",
            "Chawkbazar",
            "Market access road, Chawkbazar",
            "Several bags of household waste have accumulated beside the market entrance.",
            "Under Review",
            "Unassigned",
            "2026-10-17T04:00:00Z",
            None,
        ),
        (
            103,
            "Plastic litter near the bus stop",
            "Plastic waste",
            "Agrabad",
            "Agrabad Access Road, bus stop",
            "Plastic bottles and packaging are scattered along the waiting area.",
            "Resolved",
            "Demo Team South",
            "2026-10-13T06:00:00Z",
            "2026-10-15T06:00:00Z",
        ),
        (
            104,
            "Debris blocking part of the walkway",
            "Construction waste",
            "Khulshi",
            "Zakir Hossain Road, pedestrian walkway",
            "Broken bricks and sand are obstructing part of the walkway.",
            "Submitted",
            "Unassigned",
            "2026-10-18T05:15:00Z",
            None,
        ),
        (
            105,
            "Uncollected waste beside the lane",
            "Household waste",
            "Halishahar",
            "Residential lane, Block B",
            "Waste bags remain beside the lane and need collection.",
            "Resolved",
            "Demo Team South",
            "2026-10-12T09:00:00Z",
            "2026-10-15T09:00:00Z",
        ),
        (
            106,
            "Overflowing collection point",
            "Overflowing bin",
            "Panchlaish",
            "Local collection point, Panchlaish",
            "The collection point is full and waste has spread onto the adjacent pavement.",
            "Under Review",
            "Unassigned",
            "2026-10-17T11:00:00Z",
            None,
        ),
    ]

    reports = []
    for (
        report_id,
        title,
        category,
        area,
        address,
        description,
        status,
        team,
        created,
        resolved,
    ) in rows:
        status_index = STATUSES.index(status)
        history = []
        for index, step in enumerate(STATUSES[: status_index + 1]):
            if index == 0:
                date = created
            elif step == "Resolved":
                date = resolved
            else:
                date = _iso(_utc(created) + timedelta(hours=index * 6))
            note = (
                "Cleanup marked complete in fictional sample record."
                if step == "Resolved"
                else "Fictional sample workflow update."
            )
            history.append({"status": step, "date": date, "note": note})
        lat, lng = AREA_COORDS[area]
        reports.append(
            {
                "id": report_id,
                "title": title,
                "category": category,
                "area": area,
                "address": address,
                "description": description,
                "status": status,
                "team": team,
                "created": created,
                "resolved": resolved,
                "lat": lat,
                "lng": lng,
                "approx": True,
                "photo": None,
                "mine": report_id in (101, 104),
                "history": history,
            }
        )

    return {"reports": reports, "notifications": [], "nextId": 107}


# ---------------------------------------------------------------------------
# SQLite storage
# ---------------------------------------------------------------------------
def init_db(db_path: Path = DB_PATH) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    seed = seed_state()
    payload = json.dumps(seed, ensure_ascii=False, separators=(",", ":"))
    now = _iso(datetime.now(timezone.utc))
    with closing(sqlite3.connect(db_path, timeout=10)) as conn:
        with conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    revision INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS demo_state_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    revision INTEGER NOT NULL,
                    report_count INTEGER NOT NULL,
                    notification_count INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    note TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO demo_state (id, revision, payload, updated_at)
                VALUES (1, 0, ?, ?)
                """,
                (payload, now),
            )
            if not conn.execute(
                "SELECT 1 FROM demo_state_revisions WHERE revision = 0 LIMIT 1"
            ).fetchone():
                conn.execute(
                    """
                    INSERT INTO demo_state_revisions
                        (revision, report_count, notification_count, updated_at, note)
                    VALUES (0, ?, ?, ?, ?)
                    """,
                    (
                        len(seed.get("reports", [])),
                        len(seed.get("notifications", [])),
                        now,
                        "Initial seed",
                    ),
                )


def read_state(db_path: Path = DB_PATH) -> dict:
    with closing(sqlite3.connect(db_path, timeout=10)) as conn:
        with conn:
            row = conn.execute(
                "SELECT revision, payload, updated_at FROM demo_state WHERE id = 1"
            ).fetchone()
    if row is None:
        init_db(db_path)
        return read_state(db_path)
    return {
        "ok": True,
        "revision": int(row[0]),
        "state": json.loads(row[1]),
        "updated_at": row[2],
    }


def read_revisions(db_path: Path = DB_PATH, limit: int = 10) -> list[dict]:
    """Return the newest saved revisions, for backend inspection."""
    with closing(sqlite3.connect(db_path, timeout=10)) as conn:
        try:
            rows = conn.execute(
                """
                SELECT revision, report_count, notification_count, updated_at, note
                FROM demo_state_revisions
                ORDER BY revision DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [
        {
            "revision": int(row[0]),
            "report_count": int(row[1]),
            "notification_count": int(row[2]),
            "updated_at": row[3],
            "note": row[4],
        }
        for row in rows
    ]


def save_state(db_path: Path, revision: int, state: dict) -> tuple[int | None, str, dict]:
    """Save in one transaction. Returns (new_revision, updated_at, current)."""
    payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    with closing(sqlite3.connect(db_path, timeout=10, isolation_level=None)) as conn:
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT revision, payload, updated_at FROM demo_state WHERE id = 1"
            ).fetchone()
            current_revision = int(row[0]) if row else 0
            current = {
                "ok": True,
                "revision": current_revision,
                "state": json.loads(row[1]) if row else seed_state(),
                "updated_at": row[2] if row else _iso(datetime.now(timezone.utc)),
            }
            if revision != current_revision:
                conn.execute("ROLLBACK")
                return None, current["updated_at"], current
            updated_at = _iso(datetime.now(timezone.utc))
            conn.execute(
                "UPDATE demo_state SET revision = ?, payload = ?, updated_at = ? WHERE id = 1",
                (current_revision + 1, payload, updated_at),
            )
            conn.execute(
                """
                INSERT INTO demo_state_revisions
                    (revision, report_count, notification_count, updated_at, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    current_revision + 1,
                    len(state.get("reports", [])),
                    len(state.get("notifications", [])),
                    updated_at,
                    "Saved through PUT /api/state",
                ),
            )
            conn.execute("COMMIT")
            return current_revision + 1, updated_at, current
        except Exception:
            conn.execute("ROLLBACK")
            raise


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _text(value, field: str, minimum: int, maximum: int, required: bool = True):
    if value is None and not required:
        return ""
    _require(isinstance(value, str), f"{field} must be text.")
    cleaned = value.strip()
    if not required and not cleaned:
        return ""
    _require(
        minimum <= len(cleaned) <= maximum,
        f"{field} must be between {minimum} and {maximum} characters.",
    )
    return cleaned


def _iso_date(value, field: str, allow_null: bool = False):
    if value is None and allow_null:
        return None
    _require(isinstance(value, str), f"{field} must be an ISO date/time.")
    try:
        parsed = _utc(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be an ISO date/time.") from None
    return _iso(parsed)


def _photo(value):
    if value is None or value == "":
        return None
    _require(isinstance(value, str), "photo must be a data URL or null.")
    match = DATA_URL_RE.match(value.strip())
    _require(
        match is not None,
        "photo must be a base64 data URL for a JPEG, PNG or WebP image.",
    )
    mime, encoded = match.groups()
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError("photo contains invalid base64 data.") from None
    _require(0 < len(raw) <= MAX_PHOTO_BYTES, "photo must be 2 MB or smaller.")

    if mime == "image/png":
        valid_signature = raw.startswith(b"\x89PNG\r\n\x1a\n")
    elif mime == "image/jpeg":
        valid_signature = raw.startswith(b"\xff\xd8\xff")
    else:
        valid_signature = (
            len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
        )
    _require(valid_signature, "photo file signature does not match its type.")

    canonical = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{canonical}"


def _report(raw, seen_ids: set[int]) -> dict:
    _require(isinstance(raw, dict), "Each report must be an object.")
    report_id = raw.get("id")
    _require(
        _is_int(report_id) and report_id > 0, "Report id must be a positive integer."
    )
    _require(report_id not in seen_ids, "Report ids must be unique.")
    seen_ids.add(report_id)

    category = raw.get("category")
    area = raw.get("area")
    status = raw.get("status")
    team = raw.get("team")
    _require(category in CATEGORIES, "Unknown report category.")
    _require(area in AREAS, "Unknown report area.")
    _require(status in STATUSES, "Unknown report status.")
    _require(team in TEAMS, "Unknown cleanup team.")

    lat = raw.get("lat")
    lng = raw.get("lng")
    _require(_is_number(lat) and -90 <= lat <= 90, "Latitude must be between -90 and 90.")
    _require(
        _is_number(lng) and -180 <= lng <= 180,
        "Longitude must be between -180 and 180.",
    )

    created = _iso_date(raw.get("created"), "created")
    resolved = _iso_date(raw.get("resolved"), "resolved", allow_null=True)
    _require(
        status != "Resolved" or resolved is not None,
        "A resolved report needs a resolved date.",
    )
    _require(
        status == "Resolved" or resolved is None,
        "Only resolved reports may have a resolved date.",
    )

    history = raw.get("history")
    _require(isinstance(history, list) and 1 <= len(history) <= 100, "history must be a non-empty list.")
    clean_history = []
    for entry in history:
        _require(isinstance(entry, dict), "Each history entry must be an object.")
        _require(entry.get("status") in STATUSES, "Unknown status in report history.")
        clean_history.append(
            {
                "status": entry["status"],
                "date": _iso_date(entry.get("date"), "history date"),
                "note": _text(entry.get("note"), "history note", 0, 2000, required=False),
            }
        )
    _require(clean_history[-1]["status"] == status, "Latest history status must match report status.")

    return {
        "id": report_id,
        "title": _text(raw.get("title"), "title", 1, 100),
        "category": category,
        "area": area,
        "address": _text(raw.get("address"), "address", 1, 180),
        "description": _text(raw.get("description"), "description", 15, 2000),
        "status": status,
        "team": team,
        "created": created,
        "resolved": resolved,
        "lat": float(lat),
        "lng": float(lng),
        "approx": bool(raw.get("approx", False)),
        "photo": _photo(raw.get("photo")),
        "mine": bool(raw.get("mine", False)),
        "history": clean_history,
        "resolution": _text(raw.get("resolution"), "resolution", 0, 2000, required=False),
    }


def _notification(raw, report_ids: set[int], seen_ids: set[str]) -> dict:
    _require(isinstance(raw, dict), "Each notification must be an object.")
    notification_id = _text(raw.get("id"), "notification id", 1, 80)
    _require(notification_id not in seen_ids, "Notification ids must be unique.")
    seen_ids.add(notification_id)

    report_id = raw.get("reportId")
    _require(_is_int(report_id), "Notification reportId must be an integer.")
    return {
        "id": notification_id,
        "reportId": report_id,
        "title": _text(raw.get("title"), "notification title", 1, 200),
        "message": _text(raw.get("message"), "notification message", 1, 2000),
        "date": _iso_date(raw.get("date"), "notification date"),
        "read": bool(raw.get("read", False)),
    }


def validate_state(raw_state, revision) -> dict:
    _require(_is_int(revision) and revision >= 0, "revision must be a non-negative integer.")
    _require(isinstance(raw_state, dict), "state must be an object.")

    raw_reports = raw_state.get("reports")
    raw_notifications = raw_state.get("notifications", [])
    next_id = raw_state.get("nextId")
    _require(isinstance(raw_reports, list), "reports must be a list.")
    _require(len(raw_reports) <= MAX_REPORTS, "Too many reports in the demo state.")
    _require(isinstance(raw_notifications, list), "notifications must be a list.")
    _require(
        len(raw_notifications) <= MAX_NOTIFICATIONS,
        "Too many notifications in the demo state.",
    )
    _require(_is_int(next_id) and next_id > 0, "nextId must be a positive integer.")

    report_ids: set[int] = set()
    reports = [_report(item, report_ids) for item in raw_reports]
    _require(next_id > max(report_ids, default=0), "nextId must be greater than every report id.")

    notification_ids: set[str] = set()
    notifications = [
        _notification(item, report_ids, notification_ids) for item in raw_notifications
    ]
    return {"reports": reports, "notifications": notifications, "nextId": next_id}


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------
def make_handler(db_path: Path):
    class CleanCityHandler(BaseHTTPRequestHandler):
        server_version = "CleanCityStdlib/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:
            print(f"[cleancity] {self.address_string()} - {fmt % args}")

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, status: int, message: str, **extra) -> None:
            self._json(status, {"ok": False, "error": message, **extra})

        def _serve_static(self, path: str) -> bool:
            if path == "/favicon.ico":
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True

            relative = STATIC_ROUTES.get(path)
            if not relative:
                return False
            target = (BASE_DIR / relative).resolve()
            try:
                target.relative_to(BASE_DIR)
            except ValueError:
                return False
            if not target.is_file():
                return False
            body = target.read_bytes()
            suffix = target.suffix.lower()
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES.get(suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return True

        def _portal_notice(self) -> None:
            """Explain that role login belongs to the Flask backend (app.py)."""
            body = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CleanCity — Role login uses app.py</title>
<link rel="stylesheet" href="/styles.css"></head>
<body>
<div class="layout"><main><header class="topbar"><div class="breadcrumb">Role portal &nbsp;/&nbsp; <strong>Use the Flask server</strong></div></header>
<div class="page"><div class="heading"><div><div class="eyebrow">DIFFERENT BACKENDS</div>
<h1>Role login runs on <code>app.py</code></h1>
<p>This standard-library server powers the original demo state API. Admin,
citizen and volunteer accounts are served by the Flask backend instead.</p></div></div>
<section class="panel"><div class="panel-body">
<p><strong>Run this for role login:</strong></p>
<pre>python3 app.py</pre>
<p>Then open <a href="http://127.0.0.1:8000/portal">http://127.0.0.1:8000/portal</a></p>
<p><strong>Or run both together:</strong></p>
<pre>python3 start.py</pre>
<ul>
<li>Role portal + login → <a href="http://127.0.0.1:8000/portal">http://127.0.0.1:8000/portal</a></li>
<li>Original demo + state API → <a href="http://127.0.0.1:8001/">http://127.0.0.1:8001/</a></li>
</ul>
<p><a href="/">← Back to the original demo</a></p>
</div></section></div></main></div>
</body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPES[".html"])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/portal":
                self._portal_notice()
                return
            if path == "/api/health":
                self._json(
                    200,
                    {
                        "ok": True,
                        "service": "CleanCity",
                        "database": "sqlite3",
                        "time": _iso(datetime.now(timezone.utc)),
                    },
                )
                return
            if path == "/api/session":
                # The Flask portal uses a CSRF token; this local no-auth demo does not.
                self._json(200, {"ok": True, "csrf_token": ""})
                return
            if path == "/api/revisions":
                self._json(200, {"ok": True, "revisions": read_revisions(self.server.demo_db)})
                return
            if path == "/api/state":
                self._json(200, read_state(self.server.demo_db))
                return
            if self._serve_static(path):
                return
            if path.startswith("/api/"):
                self._error(404, "Not found.")
                return
            self._error(404, "Not found.")

        def do_PUT(self) -> None:
            path = urlsplit(self.path).path
            if path != "/api/state":
                self._error(404, "Not found.")
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._error(411, "Content-Length is required.")
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._error(413, "Request body is empty or too large.")
                return

            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._error(400, "Request body must be valid JSON.")
                return
            if not isinstance(payload, dict):
                self._error(400, "Request body must be a JSON object.")
                return

            revision = payload.get("revision")
            if revision is None:
                try:
                    revision = int(self.headers.get("X-Revision", ""))
                except ValueError:
                    revision = None

            try:
                state = validate_state(payload.get("state"), revision)
            except ValidationError as exc:
                self._error(400, str(exc))
                return

            new_revision, updated_at, _current = save_state(
                self.server.demo_db, int(revision), state
            )
            if new_revision is None:
                current = read_state(self.server.demo_db)
                self._error(
                    409,
                    "Stale revision. Another tab saved newer data.",
                    revision=current["revision"],
                    state=current["state"],
                    updated_at=current["updated_at"],
                )
                return

            self._json(
                200,
                {
                    "ok": True,
                    "revision": new_revision,
                    "updated_at": updated_at,
                    "state": state,
                },
            )

        def do_POST(self) -> None:
            self._error(405, "Method not allowed.")

        def do_DELETE(self) -> None:
            self._error(405, "Method not allowed.")

    return CleanCityHandler


def create_server(port: int = 8000, db_path: Path = DB_PATH):
    """Build a server. Port 0 is useful for tests."""
    db_path = Path(db_path)
    init_db(db_path)
    handler = make_handler(db_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    httpd.demo_db = db_path
    httpd.daemon_threads = True
    return httpd


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CleanCity local demo server.")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("CLEANCITY_STDLIB_PORT", "8000")),
        help="Local port (default: 8000).",
    )
    parser.add_argument(
        "--db",
        default=str(DB_PATH),
        help=f"SQLite database path (default: {DB_PATH}).",
    )
    parser.add_argument("--quiet", action="store_true", help="Hide request logs.")
    args = parser.parse_args()

    httpd = create_server(port=args.port, db_path=Path(args.db))
    if args.quiet:
        httpd.RequestHandlerClass.log_message = lambda *_args, **_kwargs: None

    print(f"CleanCity demo server: http://127.0.0.1:{httpd.server_address[1]}/")
    print(f"SQLite database: {Path(args.db).resolve()}")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
