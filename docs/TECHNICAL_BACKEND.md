# CleanCity — technical backend notes

This is the detailed technical reference for the role portal, SQLite databases,
APIs and validation rules. For the short run/demo guide, use `../README.md`.

It describes the role-based system added on top of the original frontend demo.

## What was preserved

- `index.html`, `styles.css` and `app.js` keep their original layout,
  green/ivory palette, six sample reports, search, filters, maps, CSV export,
  statistics, notifications and demo admin controls.
- `app.js` only gained small API hooks: when `/api/state` exists it loads and
  saves through the local SQLite server; otherwise it falls back to the original
  `localStorage` behavior.
- `index.html` has one extra `<script>` tag that loads `portal-bridge.js`. It
  adds a single "ROLE PORTAL ↗" link to the existing top bar and changes nothing
  else.
- Portal pages load the **same** `styles.css` and add only `portal.css` for new
  components (checkbox grids, extra badges, modals, matching cards).

## Quick start (Kali / Linux)

```bash
cd ~/CleanCity
python3 -m pip install -r requirements.txt
python3 start.py
```

Then open **one link for the frontend**: <http://127.0.0.1:8000/>  
Role portal + login: <http://127.0.0.1:8000/portal>  
Criteria demo/API: <http://127.0.0.1:8001/>

For **one command that shows all backend information**:

```bash
python3 show_db.py
```

It prints both databases, the full last form input from both backends, the
revision log, API endpoints, validation rules and transaction details. Demo
credentials are intentionally **not** printed on the sign-in page any more; use
the accounts table below during setup.

The SQLite database is created at `instance/cleancity.db` on first run. Uploaded
photographs are stored outside the database in `static/uploads/` with random
names and are only served when referenced by a report.

## Standard-library local server

For the dependency-free backend in the design criteria, run `server.py` instead
of `app.py`:

```bash
python3 server.py
```

It binds only to `127.0.0.1:8000`, needs no `pip install`, and serves the same
original demo at <http://127.0.0.1:8000/>. Use `--port 8001` if the Flask app is
also running.

Endpoints:

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Confirm that the local server is responding. |
| `GET /api/state` | Return saved reports, notifications and the current revision. |
| `PUT /api/state` | Validate and save the shared demo state and increment its revision. |
| `GET /api/revisions` | Return the newest revision log rows (report count, time, note). |

`PUT /api/state` expects:

```json
{"revision": 0, "state": {"reports": [], "notifications": [], "nextId": 107}}
```

The backend validates field types, allowed categories/statuses/teams/areas,
coordinate ranges, identifiers, history consistency, and photo data URL type,
size and file signature. Writes use one SQLite `BEGIN IMMEDIATE` transaction; a
stale `revision` receives `409` with the current state so a second browser tab
cannot overwrite newer data. State is stored in
`instance/cleancity-demo.sqlite3`.

Run its tests with:

```bash
python3 -m unittest discover -s tests -p "test_stdlib_server.py"
```

## Two backends, two databases

Use the right command for the thing you want to show:

| Want | Command | URL | Database |
| --- | --- | --- | --- |
| Admin / citizen / volunteer login | `python3 app.py` | <http://127.0.0.1:8000/portal> | `instance/cleancity.db` |
| Standard-library state API from the criteria | `python3 server.py` | <http://127.0.0.1:8000/> | `instance/cleancity-demo.sqlite3` |
| Both at once | `python3 start.py` | portal on 8000, demo on 8001 | both files above |

`server.py` shows a clear notice at `/portal` instead of a broken login form,
because role authentication lives in the Flask backend.

To inspect both files and see where records are saved:

```bash
python3 show_db.py
```

It prints table counts, demo accounts, revision, report count and photo folder.
It also prints the **full latest form input** from the Flask database and from
the standard-library demo state, so a newly submitted report can be traced
field by field. The Flask portal stores users, hashes, volunteer profiles,
requests, assignments, notifications and report photos as validated filenames.
The standard-library demo stores the whole shared state JSON in one `demo_state`
row, with every successful save recorded in `demo_state_revisions`.

### Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@cleancity.local` | `Admin@12345` |
| Citizen | `citizen@cleancity.local` | `Citizen@12345` |
| Volunteer (approved) | `volunteer@cleancity.local` | `Volunteer@12345` |
| Volunteer (pending) | `newvolunteer@cleancity.local` | `Pending@12345` |

These accounts belong to `app.py`. The `server.py` demo deliberately has no
authentication, as specified in the prototype criteria.

Override the first three with `CLEANCITY_ADMIN_EMAIL`,
`CLEANCITY_ADMIN_PASSWORD`, `CLEANCITY_CITIZEN_EMAIL`,
`CLEANCITY_CITIZEN_PASSWORD`, `CLEANCITY_VOLUNTEER_EMAIL` and
`CLEANCITY_VOLUNTEER_PASSWORD` before the first run. Set
`CLEANCITY_SECRET_KEY` to a strong random value in any shared deployment.

## Role panels

### Admin

- Dashboard counters, report directory and status management.
- **Volunteers**: profiles, preferred areas, available days, approval/rejection,
  activation/deactivation and assignment history.
- **Availability**: filter by area, day, approval status and assignment status.
- **Smart team assignment**: report detail ranks approved volunteers by area
  match, day availability and current workload; the admin selects one or more,
  chooses a day and saves a cleanup team.
- **Volunteer Requests**: pending/approved/rejected requests, rejection reasons,
  report links and conflict-safe approval that creates assignments.
- **Cleanup teams**: cancel assignments and verify submitted completions. Only
  verification resolves a report.
- Report detail includes **Cancel report**: an admin can remove any report and
  its dependent history, requests and assignments in one transaction.
- **Manage users**: activate/deactivate accounts.

### Citizen

- Own dashboard, report submission with validated photo upload, full report
  directory, search/filter, personal report history (`Only my reports`),
  report details, progress history, team details and notifications.
- The report form asks only for title, category, area, address, description and
  photo. Latitude/longitude inputs were removed; the area center is stored
  internally by the backend.
- Report detail includes **Delete my report**, allowed only for the owner.
- No admin or volunteer navigation is rendered, and the backend rejects those
  API calls even if a citizen calls them directly.

### Volunteer

- Registration with multiple areas and multiple days; account starts **pending**.
- Dashboard with available reports, pending requests, assignments and
  completed activities.
- **Find Cleanup Opportunities**: all eligible reports with optional area and
  day filters, plus title/category/area/ID search and category/status filters.
  Reports without a valid request slot show no request button.
- Report details show ID, category, area, address, description, photo,
  submission date, status, assignment information, eligible days and
  "Request to Volunteer".
- **My Requests** (pending/approved/rejected/cancelled/completed, rejection
  reasons) with cancel for pending requests, **My Assignments** (start, mark
  complete, withdraw from a scheduled cleanup, instructions) and notifications.
  Volunteers never confirm their own assignment.

## Workflow

```
Citizen:  register -> submit report -> admin review -> report available
Volunteer: register -> admin approve -> discover reports -> select day
           -> request -> wait for admin decision
Admin:    review report -> review availability -> approve request / create team
           -> monitor work -> verify completion -> mark report Resolved
```

Report statuses:

```
Submitted -> Under Review -> Awaiting Volunteer Assignment -> Assigned
          -> In Progress -> Resolved
```

`Submitted`, `Under Review`, `In Progress` and `Resolved` are the original
statuses and remain valid. For backward compatibility, legacy "Under Review"
sample reports are requestable, and the admin can still move a report directly
to `In Progress` with an assigned team.

Cleanup work: `scheduled` -> volunteer starts -> `active` -> volunteer submits
`completed` -> admin verifies -> `verified`, report becomes `Resolved`.

## Database models

`User`, `VolunteerProfile`, `VolunteerAvailability`, `Category`, `Report`,
`ReportHistory`, `VolunteerRequest`, `CleanupTeam`, `CleanupAssignment` and
`Notification`, all linked with foreign keys in `models.py`.

- A volunteer has many availability `(day, area)` pairs and many requests.
- `(volunteer_profile_id, report_id)` is unique, so duplicate requests are
  rejected by both the UI and the database.
- Assignment approval runs in one SQLAlchemy transaction with rollback on
  validation failure. It checks approval, activation, availability and existing
  assignments for the same day before creating a team/assignment.
- Old localStorage data can be imported from **Admin → Data & export** by
  selecting the JSON value stored under `cleancity-frontend-v1`. IDs 101-106
  are preserved and never duplicated.

## Security

- Flask-Login sessions, Werkzeug PBKDF2 password hashes, strong session
  protection and `SameSite=Lax` cookies.
- Double-submit CSRF cookie (`cc_csrf`) plus `X-CSRF-Token` header on every
  mutating API call.
- Server-side role decorators on every admin/volunteer endpoint.
- Server-side validation of fields, days, areas, categories, statuses and
  workflow transitions.
- Photographs are MIME/extension/content checked, decoded with Pillow, size
  and dimension limited, re-encoded to strip metadata and stored under random
  names. Serving checks that the file belongs to a report.
- Foreign keys are created by SQLAlchemy; SQLite foreign-key enforcement is
  enabled for each connection.

## Tests

```powershell
python -m pytest -q tests/test_workflow.py
```

The suite covers CSRF rejection, role protection, preserved sample data,
citizen registration and report submission with an image, admin review,
volunteer registration/pending approval, area/day discovery, duplicate request
prevention, request approval, assignment creation, conflicting assignment
prevention, volunteer start/completion, admin verification, report resolution
and citizen notifications.

## Note on real deployments

This is a demonstration system. Replace the development secret key, use HTTPS
and secure cookies, add rate limiting, configure a production database and
obtain permission from a responsible authority before representing cleanup
assignments as real municipal work.
