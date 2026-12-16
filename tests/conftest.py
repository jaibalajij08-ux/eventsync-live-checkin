import os
from datetime import date, datetime, timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import Event, Participant, User, WorkshopSession


@pytest.fixture
def app(tmp_path):
    """Create an isolated Flask app backed by a temporary file-based SQLite DB."""
    db_file = tmp_path / "test_eventsync.db"
    application = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "AUTO_SEED": False,
        },
    )

    with application.app_context():
        db.drop_all()
        db.create_all()
        _seed_test_users_and_event()

    yield application

    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def _seed_test_users_and_event():
    organizer = User(
        full_name="Test Organizer",
        email="org@test.local",
        role=User.ROLE_ORGANIZER,
        organization="CS Dept",
    )
    organizer.set_password("OrganizerPass123")

    volunteer = User(
        full_name="Test Volunteer",
        email="vol@test.local",
        role=User.ROLE_VOLUNTEER,
        organization="Tech Club",
    )
    volunteer.set_password("VolunteerPass123")

    participant = User(
        full_name="Test Participant",
        email="part@test.local",
        role=User.ROLE_PARTICIPANT,
        organization="B.Tech CSE",
    )
    participant.set_password("ParticipantPass123")

    participant_two = User(
        full_name="Second Participant",
        email="part2@test.local",
        role=User.ROLE_PARTICIPANT,
        organization="B.Tech ECE",
    )
    participant_two.set_password("ParticipantPass123")

    db.session.add_all([organizer, volunteer, participant, participant_two])
    db.session.flush()

    ev = Event(
        title="Flask Security Workshop",
        code="TEST-WS-01",
        category="Security",
        description="Comprehensive workshop on Flask security and atomic transactions.",
        venue="Room 101",
        event_date=date.today(),
        status="active",
        organizer_id=organizer.id,
    )
    db.session.add(ev)
    db.session.flush()

    start = datetime(2026, 12, 20, 10, 0)
    ws = WorkshopSession(
        event_id=ev.id,
        title="Session A: Atomic Check-In",
        speaker="Dr. Test",
        room="Lab 1",
        start_time=start,
        end_time=start + timedelta(hours=2),
        capacity=2,
        is_checkin_open=True,
    )
    db.session.add(ws)
    db.session.commit()


@pytest.fixture
def client(app):
    return app.test_client()


def login_as(client, email: str, password: str):
    return client.post(
        "/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )
