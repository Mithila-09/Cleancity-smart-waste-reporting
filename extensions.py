"""Shared Flask extensions for the CleanCity role portal.

These are intentionally separate from the original frontend files so the
existing browser demo keeps working exactly as before.
"""

from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.session_protection = "strong"
