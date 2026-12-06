"""Idempotent seed data for the Flask role portal.

The six reports are the exact fictional records from the original frontend,
including their numeric IDs, timestamp strings, status, team and ownership.
"""

import os
from datetime import datetime, timedelta

from extensions import db
from models import (
    AREAS,
    CATEGORIES,
    DAYS,
    Category,
    Report,
    ReportHistory,
    User,
    VolunteerAvailability,
    VolunteerProfile,
    utcnow,
)


AREA_COORDS = {
    "Agrabad": (22.3248, 91.8111),
    "Chawkbazar": (22.3526, 91.8425),
    "GEC Circle": (22.3597, 91.8211),
    "Halishahar": (22.3357, 91.7799),
    "Khulshi": (22.3668, 91.8126),
    "Panchlaish": (22.3667, 91.8326),
}

# id, title, category, area, address, description, status, team, created, resolved
SAMPLE_REPORTS = [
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


def _parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None) if value else None


def _statuses_up_to(status):
    order = ["Submitted", "Under Review", "In Progress", "Resolved"]
    return order[: order.index(status) + 1]


def _make_user(email, name, password, role, phone):
    user = User(email=email, full_name=name, phone=phone, role=role, is_active=True, created_at=utcnow())
    user.set_password(password)
    db.session.add(user)
    return user


def _make_volunteer(user, bio, approval, active, areas, days, reviewed_by=None, reason=""):
    profile = VolunteerProfile(
        user=user,
        bio=bio,
        approval_status=approval,
        active=active,
        rejected_reason=reason,
        reviewed_at=utcnow() if approval != "pending" else None,
        reviewed_by_id=reviewed_by.id if reviewed_by else None,
        created_at=utcnow(),
    )
    db.session.add(profile)
    db.session.flush()
    for day in days:
        for area in areas:
            db.session.add(VolunteerAvailability(profile_id=profile.id, day=day, area=area))
    return profile


def seed_database():
    """Create categories, demo accounts and the six original reports if empty."""
    if Category.query.count() == 0:
        for name in CATEGORIES:
            db.session.add(Category(name=name, description=""))

    if User.query.count() == 0:
        admin = _make_user(
            os.environ.get("CLEANCITY_ADMIN_EMAIL", "admin@cleancity.local"),
            "City Administrator",
            os.environ.get("CLEANCITY_ADMIN_PASSWORD", "Admin@12345"),
            "admin",
            "+880 1000 000001",
        )
        citizen_user = _make_user(
            os.environ.get("CLEANCITY_CITIZEN_EMAIL", "citizen@cleancity.local"),
            "Demo Citizen",
            os.environ.get("CLEANCITY_CITIZEN_PASSWORD", "Citizen@12345"),
            "citizen",
            "+880 1000 000002",
        )
        volunteer_user = _make_user(
            os.environ.get("CLEANCITY_VOLUNTEER_EMAIL", "volunteer@cleancity.local"),
            "Demo Volunteer",
            os.environ.get("CLEANCITY_VOLUNTEER_PASSWORD", "Volunteer@12345"),
            "volunteer",
            "+880 1000 000003",
        )
        pending_user = _make_user(
            "newvolunteer@cleancity.local",
            "Waiting Volunteer",
            "Pending@12345",
            "volunteer",
            "+880 1000 000004",
        )
        db.session.flush()

        _make_volunteer(
            volunteer_user,
            "Available for neighborhood cleanups after office hours. Local resident since 2019.",
            "approved",
            True,
            AREAS,
            DAYS[:-1],  # every day except Friday
            reviewed_by=admin,
        )
        _make_volunteer(
            pending_user,
            "Keen to help keep Khulshi and Panchlaish clean on weekends.",
            "pending",
            False,
            ["Khulshi", "Panchlaish"],
            ["Saturday", "Sunday", "Monday"],
        )

    if Report.query.count() == 0:
        categories = {c.name: c for c in Category.query.all()}
        for (
            rid,
            title,
            category,
            area,
            address,
            description,
            status,
            team,
            created,
            resolved,
        ) in SAMPLE_REPORTS:
            created_at = _parse(created)
            resolved_at = _parse(resolved)
            report = Report(
                id=rid,
                title=title,
                category_id=categories[category].id,
                area=area,
                address=address,
                description=description,
                latitude=AREA_COORDS[area][0],
                longitude=AREA_COORDS[area][1],
                status=status,
                owner_id=citizen_user.id if rid in (101, 104) else None,
                legacy_mine=rid in (101, 104),
                legacy_team=team,
                created_at=created_at,
                updated_at=resolved_at or created_at,
                resolved_at=resolved_at,
                resolution_note=(
                    "Cleanup marked complete in fictional sample record." if resolved_at else ""
                ),
            )
            db.session.add(report)
            db.session.flush()
            stages = _statuses_up_to(status)
            for index, stage in enumerate(stages):
                date = (
                    created_at
                    if index == 0
                    else resolved_at
                    if stage == "Resolved" and resolved_at
                    else created_at + timedelta(hours=index * 6)
                )
                db.session.add(
                    ReportHistory(
                        report_id=rid,
                        from_status=stages[index - 1] if index else None,
                        to_status=stage,
                        note=(
                            "Cleanup marked complete in fictional sample record."
                            if stage == "Resolved"
                            else "Fictional sample workflow update."
                        ),
                        created_at=date,
                    )
                )

    db.session.commit()
