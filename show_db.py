"""Show where CleanCity data is saved.

    python3 show_db.py                 # table counts + full latest report
    python3 show_db.py --full          # same, explicitly
    python3 show_db.py --report CC-107 # full details of one chosen report

Two different databases are used:

1. instance/cleancity.db              -> Flask role portal (login, users, roles, requests...)
2. instance/cleancity-demo.sqlite3    -> Standard-library demo state API (reports/notifications/revision)
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FLASK_DB = BASE_DIR / "instance" / "cleancity.db"
DEMO_DB = BASE_DIR / "instance" / "cleancity-demo.sqlite3"
UPLOADS = BASE_DIR / "static" / "uploads"


def header(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def table_counts(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    counts = []
    for table in tables:
        try:
            count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            counts.append((table, int(count)))
        except sqlite3.Error:
            counts.append((table, -1))
    return counts


def report_number(value: str | None) -> int | None:
    """Accept 'CC-107', '107' or None (meaning the newest report)."""
    if not value:
        return None
    text = value.strip().upper()
    if text.startswith("CC-"):
        text = text[3:]
    try:
        return int(text)
    except ValueError:
        return None


def show_full_report(report_id: int | None = None) -> None:
    """Print every value that came from the citizen form, read from SQLite."""
    header(f"3) FULL FORM DATA SAVED IN SQLITE: {FLASK_DB}")
    if not FLASK_DB.exists():
        print("Not created yet. Run: python3 app.py")
        return

    with sqlite3.connect(FLASK_DB) as conn:
        conn.row_factory = sqlite3.Row
        if report_id is None:
            newest = conn.execute("SELECT id FROM reports ORDER BY id DESC LIMIT 1").fetchone()
            if not newest:
                print("No reports saved yet.")
                return
            report_id = newest["id"]

        report = conn.execute(
            """
            SELECT r.*, c.name AS category,
                   u.full_name AS owner_name, u.email AS owner_email,
                   t.name AS team_name
            FROM reports r
            LEFT JOIN categories c ON c.id = r.category_id
            LEFT JOIN users u ON u.id = r.owner_id
            LEFT JOIN cleanup_teams t ON t.report_id = r.id
            WHERE r.id = ?
            """,
            (report_id,),
        ).fetchone()
        if not report:
            print(f"No report with id {report_id}.")
            return

        fields = [
            ("Report ID", f"CC-{report['id']}"),
            ("Form field: Report title", report["title"]),
            ("Form field: Waste category", report["category"]),
            ("Form field: Area", report["area"]),
            ("Form field: Street address / landmark", report["address"]),
            ("Form field: Description", report["description"]),
            ("Stored area center latitude", report["latitude"]),
            ("Stored area center longitude", report["longitude"]),
            ("Form field: Photo filename", report["photo_filename"] or "(no photo uploaded)"),
            (
                "Photo file path",
                str(UPLOADS / report["photo_filename"])
                if report["photo_filename"]
                else "(none)",
            ),
            ("Status", report["status"]),
            ("Assigned day", report["assigned_day"] or "(not assigned)"),
            ("Cleanup team", report["team_name"] or report["legacy_team"] or "Unassigned"),
            (
                "Submitted by",
                f"{report['owner_name']} <{report['owner_email']}>"
                if report["owner_email"]
                else "(legacy demo record)",
            ),
            ("Resolution note", report["resolution_note"] or "(none)"),
            ("Created at", report["created_at"]),
            ("Updated at", report["updated_at"]),
            ("Resolved at", report["resolved_at"] or "(not resolved)"),
        ]
        for label, value in fields:
            print(f"  {label:<38} {value}")

        print("\n  Progress history (report_history table):")
        for h in conn.execute(
            """
            SELECT h.from_status, h.to_status, h.note,
                   u.full_name AS actor, h.created_at
            FROM report_history h
            LEFT JOIN users u ON u.id = h.actor_id
            WHERE h.report_id = ?
            ORDER BY h.id
            """,
            (report_id,),
        ):
            actor = h["actor"] or "System"
            print(f"    {h['from_status'] or '-'} -> {h['to_status']} | {actor} | {h['created_at']}")
            if h["note"]:
                print(f"       note: {h['note']}")

        print("\n  Notifications saved for this report (notifications table):")
        for n in conn.execute(
            """
            SELECT n.title, n.message, n.kind, n.is_read, n.created_at,
                   u.full_name AS recipient, u.email AS recipient_email
            FROM notifications n
            LEFT JOIN users u ON u.id = n.user_id
            WHERE n.report_id = ?
            ORDER BY n.id
            """,
            (report_id,),
        ):
            print(
                f"    To: {n['recipient']} <{n['recipient_email']}> | "
                f"{n['title']} | kind={n['kind']} | read={bool(n['is_read'])}"
            )
            print(f"       {n['message']} | {n['created_at']}")

        print("\n  Same row with plain sqlite3 (if installed):")
        print(f'    sqlite3 "{FLASK_DB}" ".mode line" "SELECT * FROM reports WHERE id={report_id};"')


def inspect_flask() -> None:
    header(f"1) ROLE PORTAL DATABASE: {FLASK_DB}")
    if not FLASK_DB.exists():
        print("Not created yet. Run: python3 app.py")
        print("Demo logins are seeded on first run.")
        return

    with sqlite3.connect(FLASK_DB) as conn:
        for table, count in table_counts(conn):
            print(f"  {table:<30} {count if count >= 0 else '?'} rows")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if {"email", "role"}.issubset(columns):
            print("\n  Demo accounts:")
            for email, role in conn.execute("SELECT email, role FROM users ORDER BY role, email"):
                print(f"    {role:<10} {email}")
        if "photo_filename" in {row[1] for row in conn.execute("PRAGMA table_info(reports)")}:
            print("\n  Latest reports in SQLite:")
            for row in conn.execute(
                """
                SELECT r.id, r.title, r.status, r.area, c.name, r.created_at
                FROM reports r
                LEFT JOIN categories c ON c.id = r.category_id
                ORDER BY r.id DESC
                LIMIT 3
                """
            ):
                report_id, title, status, area, category, created = row
                print(f"    CC-{report_id} | {status:<20} | {area:<12} | {title}")
                print(f"       category={category}  created={created}")
            print("\n  Latest notifications in SQLite:")
            for row in conn.execute(
                "SELECT id, title, report_id, created_at FROM notifications ORDER BY id DESC LIMIT 3"
            ):
                notif_id, title, report_id, created = row
                print(f"    #{notif_id} | report=CC-{report_id} | {title} | {created}")
            print("\n  Uploaded report photos are stored in the database as filenames only.")
    print(f"  Photo files folder: {UPLOADS}")


def inspect_demo() -> None:
    header(f"2) STANDARD-LIBRARY DEMO DATABASE: {DEMO_DB}")
    if not DEMO_DB.exists():
        print("Not created yet. Run: python3 server.py")
        return

    with sqlite3.connect(DEMO_DB) as conn:
        for table, count in table_counts(conn):
            print(f"  {table:<30} {count if count >= 0 else '?'} rows")
        row = conn.execute(
            "SELECT revision, payload, updated_at FROM demo_state WHERE id = 1"
        ).fetchone()
        if row:
            revision, payload, updated_at = row
            state = json.loads(payload)
            reports = state.get("reports", [])
            print(f"\n  Current revision : {revision}")
            print(f"  Updated at       : {updated_at}")
            print(f"  Reports saved    : {len(reports)}")
            print(f"  Notifications    : {len(state.get('notifications', []))}")
            print(f"  Next report id   : {state.get('nextId')}")
            titles = [r.get("title") for r in reports[:3]]
            for title in titles:
                print(f"    - {title}")

            print("\n  LAST INPUT SAVED BY THE STDLIB BACKEND (PUT /api/state):")
            if not reports:
                print("    No reports saved yet.")
            else:
                latest = reports[-1]
                last_history = (latest.get("history") or [])[-1] if latest.get("history") else {}
                demo_fields = [
                    ("Report ID", f"CC-{latest.get('id')}"),
                    ("Form field: Report title", latest.get("title")),
                    ("Form field: Waste category", latest.get("category")),
                    ("Form field: Area", latest.get("area")),
                    ("Form field: Street address", latest.get("address")),
                    ("Form field: Description", latest.get("description")),
                    ("Area center latitude", latest.get("lat")),
                    ("Area center longitude", latest.get("lng")),
                    ("Photo attached", "yes" if latest.get("photo") else "no"),
                    ("Status", latest.get("status")),
                    ("Cleanup team", latest.get("team")),
                    ("Created", latest.get("created")),
                    ("Latest history step", last_history.get("status")),
                    ("Latest history note", last_history.get("note")),
                ]
                for label, value in demo_fields:
                    print(f"    {label:<30} {value}")

            print("\n  REVISION LOG (demo_state_revisions):")
            try:
                revisions = conn.execute(
                    """
                    SELECT revision, report_count, notification_count, updated_at, note
                    FROM demo_state_revisions
                    ORDER BY revision DESC
                    LIMIT 3
                    """
                ).fetchall()
                for rev, rc, nc, when, note in revisions:
                    print(f"    rev={rev} | reports={rc} | notifications={nc} | {when} | {note}")
            except sqlite3.OperationalError:
                print("    Revision log not created yet. Start the server once with: python3 server.py")


def show_backend_info() -> None:
    header("4) BACKEND INFO (what the servers actually do)")
    print("  Frontend link       : http://127.0.0.1:8000/")
    print("  Role portal         : http://127.0.0.1:8000/portal")
    print("  Flask backend       : app.py        -> instance/cleancity.db")
    print("  Stdlib backend      : server.py     -> instance/cleancity-demo.sqlite3")
    print("  Health checks       : GET /api/health on ports 8000 and 8001")
    print("  State API           : GET /api/state, PUT /api/state, GET /api/revisions")
    print("  Role APIs           : /api/auth/login, /api/reports, /api/admin/*, /api/volunteer/*")
    print("  New delete/cancel   : DELETE /api/reports/<id>  (owner citizen or admin)")
    print("  Volunteer withdraw  : POST /api/volunteer/assignments/<id>/cancel")
    print("  Validation          : required fields, valid category/area/day, description >= 15,")
    print("                        photo JPEG/PNG/WebP <= 2 MB, coordinate range (internal only)")
    print("  Transaction         : BEGIN IMMEDIATE; rollback on error or stale revision (409)")
    print("  Revision log        : every successful stdlib save writes demo_state_revisions")
    print("  Persistence         : SQLite files survive browser close and server restart")


def main() -> int:
    args = sys.argv[1:]
    report_id = None
    if "--report" in args:
        index = args.index("--report")
        raw = args[index + 1] if len(args) > index + 1 else ""
        report_id = report_number(raw)
        if report_id is None:
            print("Use: python3 show_db.py --report CC-107")
            return 1

    inspect_flask()
    inspect_demo()
    show_full_report(report_id)
    show_backend_info()

    header("QUICK COMMANDS")
    print("  python3 start.py                  # start both servers")
    print("  python3 app.py                    # role login only, port 8000")
    print("  python3 server.py                 # standard-library demo only, port 8000")
    print("  python3 show_db.py                  # ONE command: all backend info")
    print("  python3 show_db.py --report CC-107  # full details of one chosen report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
