# CleanCity — START HERE

This is the only guide you need for the demo. Open this file first; everything else in the folder is source code.

## 1. One-time setup in Kali Linux

```bash
cp -r /media/sf_CleanCity/. ~/CleanCity/
cd ~/CleanCity
python3 -m pip install -r requirements.txt
```

If Kali says `externally-managed-environment`, use a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

If the shared folder gives a permission error, run this once and reboot:

```bash
sudo usermod -aG vboxsf $USER
sudo reboot
```

## 2. Start everything with one command

```bash
python3 start.py
```

Keep this terminal open.

## 3. Open the frontend

Use the browser **inside the Kali VM**:

- **Frontend — one link:** <http://127.0.0.1:8000/>
- Role portal / login: <http://127.0.0.1:8000/portal>
- Optional criteria demo: <http://127.0.0.1:8001/>

`127.0.0.1` means “this Kali machine”. It will not work from the Windows browser.

## 4. Show the backend with one command

Open a second terminal:

```bash
cd ~/CleanCity
python3 show_db.py
```

This prints everything in one place:

- both SQLite databases and their table counts
- demo accounts
- the **last submitted report field by field**
- notifications and cleanup history
- revision log and backend API/validation/transaction details

For one selected report:

```bash
python3 show_db.py --report CC-107
```

## 5. What to show

Show only these four things:

1. This `README.md` file.
2. The browser at <http://127.0.0.1:8000/>.
3. The role login at <http://127.0.0.1:8000/portal>.
4. The terminal output of `python3 show_db.py`.

You do **not** need to show the other files. They are the application source.

## 6. Quick demo flow

### Citizen

1. Go to <http://127.0.0.1:8000/portal>.
2. Sign in as citizen.
3. Choose **Report waste**.
4. Fill title, category, area, address and description. Add a photo if needed.
5. Submit. Latitude/Longitude are intentionally not shown.
6. Run `python3 show_db.py` in the second terminal. The new report appears field by field.
7. Open your report detail to see **Delete my report**. Only your own report can be deleted.

### Admin

1. Sign in as admin.
2. Open any report.
3. Use **Cancel report** to remove it with its history and requests.

### Volunteer

1. Sign in as volunteer.
2. Use **Cancel** in My Requests for a pending request.
3. Use **Withdraw** in My Assignments for a scheduled cleanup.

## 7. Demo accounts for your own login

These are hidden on the sign-in page on purpose. Use them only for setup/demo.

| Role | Email | Password |
|---|---|---|
| Admin | `admin@cleancity.local` | `Admin@12345` |
| Citizen | `citizen@cleancity.local` | `Citizen@12345` |
| Volunteer | `volunteer@cleancity.local` | `Volunteer@12345` |

## 8. Stop the app

In the terminal running `start.py`, press:

```text
Ctrl+C
```

## 9. Folder map

| Item | Purpose |
|---|---|
| `start.py` | Starts both backends and prints the links |
| `show_db.py` | One-command backend proof |
| `index.html`, `styles.css`, `app.js` | Original frontend design and demo |
| `portal.html`, `portal.js`, `portal.css`, `portal-bridge.js` | Role login and role panels |
| `app.py`, `server.py`, `models.py`, `extensions.py`, `seed.py` | Backends, database models and sample data |
| `instance/` | SQLite database files |
| `templates/`, `static/` | Portal page and uploaded photos |
| `tests/` | Automated tests |
| `docs/TECHNICAL_BACKEND.md` | Detailed technical notes only |

## 10. Optional checks

```bash
python3 -m pytest -q tests/test_workflow.py
python3 -m unittest discover -s tests -p "test_stdlib_server.py" -q
```

Expected: `7 passed` and `Ran 9 tests ... OK`.
