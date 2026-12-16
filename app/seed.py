from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import (
    AuditEntry,
    Checkin,
    Event,
    Participant,
    User,
    WorkshopSession,
    utcnow,
)


def seed_database_if_empty() -> bool:
    """Populate synthetic demo data only when the users table is completely empty."""
    if User.query.first() is not None:
        return False

    organizer = User(
        full_name="Aarav Mehta",
        email="organizer@eventsync.demo",
        role=User.ROLE_ORGANIZER,
        organization="Department of Computer Science",
    )
    organizer.set_password("Organizer@123")

    volunteer = User(
        full_name="Diya Nair",
        email="volunteer@eventsync.demo",
        role=User.ROLE_VOLUNTEER,
        organization="Campus Tech Volunteers",
    )
    volunteer.set_password("Volunteer@123")

    p_user_1 = User(
        full_name="Rohan Kulkarni",
        email="participant@eventsync.demo",
        role=User.ROLE_PARTICIPANT,
        organization="B.Tech CSE - Semester 6",
    )
    p_user_1.set_password("Participant@123")

    p_user_2 = User(
        full_name="Sneha Verma",
        email="sneha.verma@eventsync.demo",
        role=User.ROLE_PARTICIPANT,
        organization="B.Tech AI & DS - Semester 4",
    )
    p_user_2.set_password("Participant@123")

    p_user_3 = User(
        full_name="Kabir Sharma",
        email="kabir.sharma@eventsync.demo",
        role=User.ROLE_PARTICIPANT,
        organization="MCA - Semester 2",
    )
    p_user_3.set_password("Participant@123")

    db.session.add_all([organizer, volunteer, p_user_1, p_user_2, p_user_3])
    db.session.flush()

    today = date.today()
    now = utcnow()
    base_day = datetime(today.year, today.month, today.day, 9, 30)

    event1 = Event(
        title="Full-Stack Cloud & Flask Bootcamp",
        code="WORKSHOP-2026-FS",
        category="Web Engineering",
        description=(
            "Hands-on college technical workshop covering Python Flask, SQLite transactions, "
            "REST APIs, security hardening, and cloud deployment on Render."
        ),
        venue="Innovation Auditorium, Block C",
        event_date=today,
        status="active",
        organizer_id=organizer.id,
    )

    event2 = Event(
        title="Applied AI & Prompt Engineering Lab",
        code="WORKSHOP-2026-AI",
        category="Artificial Intelligence",
        description=(
            "Interactive lab exploring structured prompting, evaluation workflows, "
            "and building practical AI-assisted developer utilities."
        ),
        venue="Seminar Hall 2, Tech Center",
        event_date=today + timedelta(days=3),
        status="upcoming",
        organizer_id=organizer.id,
    )

    db.session.add_all([event1, event2])
    db.session.flush()

    s1 = WorkshopSession(
        event_id=event1.id,
        title="Session 1: Flask Architecture & SQLAlchemy",
        speaker="Prof. Ananya Rao",
        room="Lab C-101",
        start_time=base_day,
        end_time=base_day + timedelta(hours=2),
        capacity=40,
        is_checkin_open=True,
    )
    s2 = WorkshopSession(
        event_id=event1.id,
        title="Session 2: Auth, CSRF & Atomic Check-Ins",
        speaker="Aarav Mehta",
        room="Lab C-102",
        start_time=base_day + timedelta(hours=2, minutes=30),
        end_time=base_day + timedelta(hours=4, minutes=30),
        capacity=30,
        is_checkin_open=True,
    )
    s3 = WorkshopSession(
        event_id=event2.id,
        title="Session 1: Structured Evaluation Pipelines",
        speaker="Dr. Vikram Joshi",
        room="Seminar Hall 2",
        start_time=base_day + timedelta(days=3),
        end_time=base_day + timedelta(days=3, hours=2),
        capacity=50,
        is_checkin_open=True,
    )

    db.session.add_all([s1, s2, s3])
    db.session.flush()

    reg1 = Participant(
        user_id=p_user_1.id,
        event_id=event1.id,
        participant_code="EVT-ROH-101",
        full_name=p_user_1.full_name,
        email=p_user_1.email,
        department="Computer Science",
        status="registered",
    )
    reg2 = Participant(
        user_id=p_user_2.id,
        event_id=event1.id,
        participant_code="EVT-SNE-102",
        full_name=p_user_2.full_name,
        email=p_user_2.email,
        department="AI & Data Science",
        status="registered",
    )
    reg3 = Participant(
        user_id=p_user_3.id,
        event_id=event1.id,
        participant_code="EVT-KAB-103",
        full_name=p_user_3.full_name,
        email=p_user_3.email,
        department="Computer Applications",
        status="registered",
    )
    reg4 = Participant(
        user_id=p_user_1.id,
        event_id=event2.id,
        participant_code="EVT-ROH-201",
        full_name=p_user_1.full_name,
        email=p_user_1.email,
        department="Computer Science",
        status="registered",
    )

    db.session.add_all([reg1, reg2, reg3, reg4])
    db.session.flush()

    # Record initial accepted check-ins for realistic dashboard metrics
    c1 = Checkin(
        event_id=event1.id,
        session_id=s1.id,
        participant_id=reg2.id,
        checked_in_by=volunteer.id,
        status="accepted",
        notes="Seeded initial workshop attendance",
        checked_in_at=now - timedelta(minutes=18),
    )
    c2 = Checkin(
        event_id=event1.id,
        session_id=s1.id,
        participant_id=reg3.id,
        checked_in_by=volunteer.id,
        status="accepted",
        notes="Seeded initial workshop attendance",
        checked_in_at=now - timedelta(minutes=7),
    )
    db.session.add_all([c1, c2])

    audit_items = [
        AuditEntry(
            actor_id=organizer.id,
            actor_email=organizer.email,
            actor_role=organizer.role,
            action_type="EVENT_CREATED",
            entity_type="event",
            entity_id=event1.id,
            previous_state=None,
            new_state='{"code": "WORKSHOP-2026-FS", "status": "active"}',
            result="accepted",
            reason="Initial workshop setup",
            ip_address="127.0.0.1",
            created_at=now - timedelta(hours=2),
        ),
        AuditEntry(
            actor_id=volunteer.id,
            actor_email=volunteer.email,
            actor_role=volunteer.role,
            action_type="CHECKIN_ATTEMPT",
            entity_type="checkin",
            entity_id=None,
            previous_state='{"session_id": 1, "participant": "EVT-SNE-102"}',
            new_state='{"status": "accepted"}',
            result="accepted",
            reason="Verified check-in at desk A",
            ip_address="127.0.0.1",
            created_at=now - timedelta(minutes=18),
        ),
    ]
    db.session.add_all(audit_items)
    db.session.commit()
    return True
