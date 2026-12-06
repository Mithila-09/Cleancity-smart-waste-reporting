"""Database models for the CleanCity role portal.

The six fictional reports that ship with the original frontend are seeded with
their original numeric IDs (101-106) so existing bookmarks and any imported
localStorage data keep working.
"""

from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import UniqueConstraint

from extensions import db


AREAS = ["Agrabad", "Chawkbazar", "GEC Circle", "Halishahar", "Khulshi", "Panchlaish"]
DAYS = ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
CATEGORIES = ["Household waste", "Plastic waste", "Construction waste", "Overflowing bin"]

LEGACY_STATUSES = ["Submitted", "Under Review", "In Progress", "Resolved"]
STATUSES = [
    "Submitted",
    "Under Review",
    "Awaiting Volunteer Assignment",
    "Assigned",
    "In Progress",
    "Resolved",
]
# A report in one of these stages can receive a volunteer cleanup request.
# "Under Review" is included for backward compatibility with the original demo
# records, which were created before the assignment stage existed.
REQUESTABLE_STATUSES = ["Under Review", "Awaiting Volunteer Assignment"]

VOLUNTEER_PENDING = "pending"
VOLUNTEER_APPROVED = "approved"
VOLUNTEER_REJECTED = "rejected"

REQUEST_PENDING = "pending"
REQUEST_APPROVED = "approved"
REQUEST_REJECTED = "rejected"
REQUEST_CANCELLED = "cancelled"
REQUEST_COMPLETED = "completed"

ASSIGNMENT_SCHEDULED = "scheduled"
ASSIGNMENT_ACTIVE = "active"
ASSIGNMENT_COMPLETED = "completed"
ASSIGNMENT_VERIFIED = "verified"
ASSIGNMENT_CANCELLED = "cancelled"

ACTIVE_ASSIGNMENT_STATUSES = (ASSIGNMENT_SCHEDULED, ASSIGNMENT_ACTIVE, ASSIGNMENT_COMPLETED)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def fmt(dt):
    return dt.isoformat() + "Z" if dt else None


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, index=True)  # admin | citizen | volunteer
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    reports = db.relationship("Report", back_populates="owner", cascade="all, delete-orphan")
    volunteer_profile = db.relationship(
        "VolunteerProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        foreign_keys="VolunteerProfile.user_id",
    )
    notifications = db.relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )
    reviewed_volunteers = db.relationship(
        "VolunteerProfile", foreign_keys="VolunteerProfile.reviewed_by_id", backref="reviewer"
    )
    decided_requests = db.relationship(
        "VolunteerRequest", foreign_keys="VolunteerRequest.decided_by_id", backref="decider"
    )
    created_teams = db.relationship(
        "CleanupTeam", foreign_keys="CleanupTeam.created_by_id", backref="creator"
    )
    assigned_by_me = db.relationship(
        "CleanupAssignment",
        foreign_keys="CleanupAssignment.assigned_by_id",
        back_populates="assigned_by",
    )
    verified_by_me = db.relationship(
        "CleanupAssignment",
        foreign_keys="CleanupAssignment.verified_by_id",
        back_populates="verified_by",
    )
    history_actions = db.relationship("ReportHistory", backref="actor")

    def set_password(self, password):
        from werkzeug.security import generate_password_hash

        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256:260000")

    def check_password(self, password):
        from werkzeug.security import check_password_hash

        return check_password_hash(self.password_hash, password)

    @property
    def display_name(self):
        return self.full_name or self.email.split("@")[0]

    @property
    def initials(self):
        parts = [p for p in self.display_name.replace("-", " ").split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or "CC"

    @property
    def volunteer_status(self):
        return self.volunteer_profile.approval_status if self.volunteer_profile else None

    def to_dict(self):
        data = {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "display_name": self.display_name,
            "initials": self.initials,
            "phone": self.phone,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": fmt(self.created_at),
        }
        if self.volunteer_profile:
            data["volunteer_status"] = self.volunteer_profile.approval_status
            data["volunteer_active"] = self.volunteer_profile.active
            data["areas"] = self.volunteer_profile.areas()
            data["days"] = self.volunteer_profile.days()
        return data


class VolunteerProfile(db.Model):
    __tablename__ = "volunteer_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    bio = db.Column(db.Text, default="", nullable=False)
    approval_status = db.Column(db.String(20), default=VOLUNTEER_PENDING, nullable=False, index=True)
    active = db.Column(db.Boolean, default=False, nullable=False)
    rejected_reason = db.Column(db.Text, default="", nullable=False)
    reviewed_at = db.Column(db.DateTime)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship(
        "User", back_populates="volunteer_profile", foreign_keys=[user_id]
    )
    availabilities = db.relationship(
        "VolunteerAvailability", back_populates="profile", cascade="all, delete-orphan"
    )
    requests = db.relationship(
        "VolunteerRequest", back_populates="profile", cascade="all, delete-orphan"
    )
    assignments = db.relationship(
        "CleanupAssignment", back_populates="profile", cascade="all, delete-orphan"
    )

    def areas(self):
        return sorted({a.area for a in self.availabilities}, key=AREAS.index)

    def days(self):
        return sorted({a.day for a in self.availabilities}, key=DAYS.index)

    def availability_pairs(self):
        return [{"day": a.day, "area": a.area} for a in self.availabilities]

    def assignment_status(self):
        active = [a for a in self.assignments if a.status in ACTIVE_ASSIGNMENT_STATUSES]
        if not active:
            return "Available"
        if any(a.status == ASSIGNMENT_COMPLETED for a in active):
            return "Completion submitted"
        return "Assigned"

    def workload(self):
        return len([a for a in self.assignments if a.status in (ASSIGNMENT_SCHEDULED, ASSIGNMENT_ACTIVE)])

    def to_dict(self, include_contact=True):
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "full_name": self.user.display_name if self.user else "",
            "bio": self.bio,
            "approval_status": self.approval_status,
            "active": self.active,
            "rejected_reason": self.rejected_reason,
            "reviewed_at": fmt(self.reviewed_at),
            "created_at": fmt(self.created_at),
            "areas": self.areas(),
            "days": self.days(),
            "availability": self.availability_pairs(),
            "assignment_status": self.assignment_status(),
            "workload": self.workload(),
        }
        if include_contact:
            data["email"] = self.user.email if self.user else ""
            data["phone"] = self.user.phone if self.user else ""
            data["initials"] = self.user.initials if self.user else "VO"
        return data


class VolunteerAvailability(db.Model):
    __tablename__ = "volunteer_availability"
    __table_args__ = (
        UniqueConstraint("profile_id", "day", "area", name="uq_volunteer_day_area"),
    )

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(
        db.Integer, db.ForeignKey("volunteer_profiles.id", ondelete="CASCADE"), nullable=False
    )
    day = db.Column(db.String(10), nullable=False)
    area = db.Column(db.String(40), nullable=False)

    profile = db.relationship("VolunteerProfile", back_populates="availabilities")


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    description = db.Column(db.String(240), default="", nullable=False)

    reports = db.relationship("Report", back_populates="category")


class Report(db.Model):
    __tablename__ = "reports"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    area = db.Column(db.String(40), nullable=False, index=True)
    address = db.Column(db.String(240), nullable=False)
    description = db.Column(db.Text, nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    photo_filename = db.Column(db.String(180))
    status = db.Column(db.String(40), default="Submitted", nullable=False, index=True)
    assigned_day = db.Column(db.String(10))
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    resolution_note = db.Column(db.Text, default="", nullable=False)
    legacy_mine = db.Column(db.Boolean, default=False, nullable=False)
    legacy_team = db.Column(db.String(80), default="Unassigned", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    resolved_at = db.Column(db.DateTime)

    category = db.relationship("Category", back_populates="reports")
    owner = db.relationship("User", back_populates="reports")
    team = db.relationship(
        "CleanupTeam", back_populates="report", uselist=False, foreign_keys="CleanupTeam.report_id"
    )  # noqa: E501
    history = db.relationship(
        "ReportHistory", back_populates="report", cascade="all, delete-orphan",
        order_by="ReportHistory.created_at"
    )
    requests = db.relationship("VolunteerRequest", back_populates="report", cascade="all, delete-orphan")
    assignments = db.relationship("CleanupAssignment", back_populates="report", cascade="all, delete-orphan")
    notifications = db.relationship("Notification", back_populates="report")

    @property
    def display_id(self):
        return f"CC-{self.id}"

    @property
    def has_photo(self):
        return bool(self.photo_filename)

    def active_assignments(self):
        return [a for a in self.assignments if a.status in ACTIVE_ASSIGNMENT_STATUSES]

    def to_dict(self, current_user=None, include_history=False):
        data = {
            "id": self.id,
            "display_id": self.display_id,
            "title": self.title,
            "category": self.category.name if self.category else "",
            "area": self.area,
            "address": self.address,
            "description": self.description,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "photo_url": f"/uploads/{self.photo_filename}" if self.photo_filename else None,
            "status": self.status,
            "assigned_day": self.assigned_day,
            "team": self.team.name if self.team else self.legacy_team,
            "team_id": self.team.id if self.team else None,
            "resolution_note": self.resolution_note,
            "created_at": fmt(self.created_at),
            "updated_at": fmt(self.updated_at),
            "resolved_at": fmt(self.resolved_at),
            "mine": bool(current_user and self.owner_id == current_user.id)
            or (not current_user and self.legacy_mine),
            "request_count": len(self.requests),
        }
        assignments = [a for a in self.assignments if a.status != ASSIGNMENT_CANCELLED]
        if assignments:
            data["assignments"] = [a.to_dict() for a in assignments]
        if include_history:
            data["history"] = [h.to_dict() for h in self.history]
        return data


class ReportHistory(db.Model):
    __tablename__ = "report_history"

    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.Integer, db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    from_status = db.Column(db.String(40))
    to_status = db.Column(db.String(40), nullable=False)
    note = db.Column(db.Text, default="", nullable=False)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    report = db.relationship("Report", back_populates="history")

    def to_dict(self):
        return {
            "id": self.id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "note": self.note,
            "actor": self.actor.display_name if self.actor else "System",
            "created_at": fmt(self.created_at),
        }


class VolunteerRequest(db.Model):
    __tablename__ = "volunteer_requests"
    __table_args__ = (
        UniqueConstraint("profile_id", "report_id", name="uq_volunteer_report_request"),
    )

    id = db.Column(db.Integer, primary_key=True)
    profile_id = db.Column(
        db.Integer, db.ForeignKey("volunteer_profiles.id", ondelete="CASCADE"), nullable=False
    )
    report_id = db.Column(db.Integer, db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    day = db.Column(db.String(10), nullable=False)
    message = db.Column(db.Text, default="", nullable=False)
    status = db.Column(db.String(20), default=REQUEST_PENDING, nullable=False, index=True)
    reason = db.Column(db.Text, default="", nullable=False)
    requested_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    decided_at = db.Column(db.DateTime)
    decided_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    profile = db.relationship("VolunteerProfile", back_populates="requests")
    report = db.relationship("Report", back_populates="requests")
    assignment = db.relationship(
        "CleanupAssignment", back_populates="request", uselist=False, cascade="all, delete-orphan"
    )

    def to_dict(self, view="volunteer"):
        data = {
            "id": self.id,
            "report_id": self.report_id,
            "report_display_id": self.report.display_id if self.report else "",
            "report_title": self.report.title if self.report else "",
            "report_area": self.report.area if self.report else "",
            "report_status": self.report.status if self.report else "",
            "day": self.day,
            "message": self.message,
            "status": self.status,
            "reason": self.reason,
            "requested_at": fmt(self.requested_at),
            "decided_at": fmt(self.decided_at),
        }
        if view == "admin":
            data.update(
                {
                    "profile_id": self.profile_id,
                    "volunteer_name": self.profile.user.display_name if self.profile and self.profile.user else "",
                    "volunteer_email": self.profile.user.email if self.profile and self.profile.user else "",
                    "volunteer_phone": self.profile.user.phone if self.profile and self.profile.user else "",
                    "approval_status": self.profile.approval_status if self.profile else "",
                    "areas": self.profile.areas() if self.profile else [],
                    "days": self.profile.days() if self.profile else [],
                    "assignment_status": self.profile.assignment_status() if self.profile else "",
                    "assigned_by": (
                        self.assignment.assigned_by.display_name
                        if self.assignment and self.assignment.assigned_by
                        else None
                    ),
                }
            )
        return data


class CleanupTeam(db.Model):
    __tablename__ = "cleanup_teams"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    report_id = db.Column(db.Integer, db.ForeignKey("reports.id"), nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    status = db.Column(db.String(20), default="active", nullable=False)

    report = db.relationship("Report", back_populates="team", foreign_keys="CleanupTeam.report_id")
    members = db.relationship("CleanupAssignment", back_populates="team", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "report_id": self.report_id,
            "created_at": fmt(self.created_at),
            "status": self.status,
            "members": [m.to_dict() for m in self.members if m.status != ASSIGNMENT_CANCELLED],
        }


class CleanupAssignment(db.Model):
    __tablename__ = "cleanup_assignments"

    id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(db.Integer, db.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False)
    team_id = db.Column(db.Integer, db.ForeignKey("cleanup_teams.id", ondelete="SET NULL"))
    request_id = db.Column(db.Integer, db.ForeignKey("volunteer_requests.id", ondelete="SET NULL"), unique=True)
    profile_id = db.Column(
        db.Integer, db.ForeignKey("volunteer_profiles.id", ondelete="CASCADE"), nullable=False
    )
    day = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(20), default=ASSIGNMENT_SCHEDULED, nullable=False, index=True)
    instructions = db.Column(db.Text, default="", nullable=False)
    assigned_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    assigned_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    started_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    verified_at = db.Column(db.DateTime)
    verified_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    report = db.relationship("Report", back_populates="assignments")
    team = db.relationship("CleanupTeam", back_populates="members")
    request = db.relationship("VolunteerRequest", back_populates="assignment")
    profile = db.relationship("VolunteerProfile", back_populates="assignments")
    assigned_by = db.relationship(
        "User", foreign_keys=[assigned_by_id], back_populates="assigned_by_me"
    )
    verified_by = db.relationship(
        "User", foreign_keys=[verified_by_id], back_populates="verified_by_me"
    )

    def to_dict(self, view="public"):
        data = {
            "id": self.id,
            "report_id": self.report_id,
            "report_display_id": self.report.display_id if self.report else "",
            "report_title": self.report.title if self.report else "",
            "report_area": self.report.area if self.report else "",
            "report_status": self.report.status if self.report else "",
            "day": self.day,
            "status": self.status,
            "instructions": self.instructions,
            "assigned_at": fmt(self.assigned_at),
            "started_at": fmt(self.started_at),
            "completed_at": fmt(self.completed_at),
            "verified_at": fmt(self.verified_at),
            "team_id": self.team_id,
            "team_name": self.team.name if self.team else None,
            "request_id": self.request_id,
        }
        if view in ("volunteer", "admin"):
            data["volunteer_name"] = self.profile.user.display_name if self.profile and self.profile.user else ""
        if view == "admin":
            data["volunteer_email"] = self.profile.user.email if self.profile and self.profile.user else ""
        return data


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    kind = db.Column(db.String(40), default="info", nullable=False)
    report_id = db.Column(db.Integer, db.ForeignKey("reports.id", ondelete="SET NULL"))
    request_id = db.Column(db.Integer, db.ForeignKey("volunteer_requests.id", ondelete="SET NULL"))
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    user = db.relationship("User", back_populates="notifications")
    report = db.relationship("Report", back_populates="notifications")

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "message": self.message,
            "kind": self.kind,
            "report_id": self.report_id,
            "report_display_id": self.report.display_id if self.report else None,
            "request_id": self.request_id,
            "is_read": self.is_read,
            "created_at": fmt(self.created_at),
        }
