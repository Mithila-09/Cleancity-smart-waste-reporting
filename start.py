"""Start both CleanCity backends with one command.

    python3 start.py

- Frontend (one link): http://127.0.0.1:8000/
- Flask role portal (admin / citizen / volunteer login): http://127.0.0.1:8000/portal
- Standard-library demo state API: http://127.0.0.1:8001/
- One-command backend inspection: python3 show_db.py

Set CLEANCITY_DEMO_PORT to change the second port.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEMO_PORT = os.environ.get("CLEANCITY_DEMO_PORT", "8001")


def main() -> int:
    if importlib.util.find_spec("flask") is None:
        print("Flask is not installed. Install it first:")
        print("  python3 -m pip install -r requirements.txt")
        return 1

    env = dict(os.environ, CLEANCITY_DEBUG="0")
    processes: list[subprocess.Popen] = []

    try:
        portal = subprocess.Popen([sys.executable, "app.py"], cwd=BASE_DIR, env=env)
        processes.append(portal)
        time.sleep(1)
        if portal.poll() is not None:
            print("app.py could not start. Is port 8000 already in use?")
            return 1

        demo = subprocess.Popen(
            [sys.executable, "server.py", "--port", DEMO_PORT, "--quiet"],
            cwd=BASE_DIR,
            env=env,
        )
        processes.append(demo)
        time.sleep(1)
        if demo.poll() is not None:
            print(f"server.py could not start. Is port {DEMO_PORT} already in use?")
            return 1

        print("CleanCity is ready:")
        print("  FRONTEND (one link) : http://127.0.0.1:8000/")
        print("  Role portal + login : http://127.0.0.1:8000/portal")
        print(f"  Original demo + API : http://127.0.0.1:{DEMO_PORT}/")
        print("  Backend info        : python3 show_db.py   # one command, everything")
        print("  Press Ctrl+C to stop both servers.")
        portal.wait()
    except KeyboardInterrupt:
        print("\nStopping CleanCity servers...")
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
