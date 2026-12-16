from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from app import create_app
from app.extensions import db
from app.models import (
    AuditEntry,
    Checkin,
    CheckinToken,
    Event,
    Participant,
    User,
    WorkshopSession,
    utcnow,
)
from app.routes.checkins import perform_checkin
from app.utils import generate_raw_checkin_token, hash_token
from tests.conftest import login_as


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["database"] == "connected"


def test_registration_login_and_logout(client, app):
    # Register new participant
    resp = client.post(
        "/register",
        data={
            "full_name": "New Student",
            "email": "student@test.local",
            "organization": "CSE",
            "password": "StrongPassword123",
            "confirm_password": "StrongPassword123",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Account created successfully" in resp.data

    with app.app_context():
        user = User.query.filter_by(email="student@test.local").first()
        assert user is not None
        assert user.role == User.ROLE_PARTICIPANT
        assert user.password_hash != "StrongPassword123"

    # Logout
    resp_logout = client.post("/logout", follow_redirects=True)
    assert resp_logout.status_code == 200
    assert b"signed out" in resp_logout.data

    # Invalid login
    bad_login = login_as(client, "student@test.local", "WrongPass")
    assert bad_login.status_code == 401

    # Valid login
    good_login = login_as(client, "student@test.local", "StrongPassword123")
    assert good_login.status_code == 302
    assert "/my-dashboard" in good_login.headers["Location"]


def test_role_based_access_control(client):
    # Unauthenticated access redirects to login
    assert client.get("/dashboard").status_code == 302
    assert client.get("/checkin").status_code == 302

    # Participant cannot access organizer dashboard, event creation, or volunteer checkin
    login_as(client, "part@test.local", "ParticipantPass123")
    assert client.get("/dashboard").status_code == 403
    assert client.get("/events/new").status_code == 403
    assert client.get("/checkin").status_code == 403
    assert client.get("/audit").status_code == 403
    client.post("/logout")

    # Volunteer can access /checkin but not /dashboard or /events/new
    login_as(client, "vol@test.local", "VolunteerPass123")
    assert client.get("/checkin").status_code == 200
    assert client.get("/dashboard").status_code == 403
    assert client.get("/events/new").status_code == 403


def test_event_and_session_creation_validation(client, app):
    login_as(client, "org@test.local", "OrganizerPass123")

    resp = client.post(
        "/events/new",
        data={
            "title": "Cloud Architecture Lab",
            "code": "CLOUD-2026",
            "category": "Cloud",
            "venue": "Auditorium A",
            "event_date": "2026-12-25",
            "status": "active",
            "description": "Hands-on cloud engineering and deployment lab.",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Cloud Architecture Lab" in resp.data

    with app.app_context():
        ev = Event.query.filter_by(code="CLOUD-2026").first()
        assert ev is not None
        ev_id = ev.id

    # Invalid session (end_time <= start_time) rejected
    bad_session = client.post(
        "/sessions/create",
        data={
            "event_id": ev_id,
            "title": "Invalid Time Session",
            "speaker": "Speaker",
            "room": "R1",
            "start_time": "2026-12-25T14:00",
            "end_time": "2026-12-25T13:00",
            "capacity": "25",
            "is_checkin_open": "on",
        },
        follow_redirects=True,
    )
    assert b"End time must be strictly after start time" in bad_session.data

    # Valid session creation
    good_session = client.post(
        "/sessions/create",
        data={
            "event_id": ev_id,
            "title": "Session 1: Containers",
            "speaker": "Instructor X",
            "room": "Lab 301",
            "start_time": "2026-12-25T10:00",
            "end_time": "2026-12-25T12:00",
            "capacity": "25",
            "is_checkin_open": "on",
        },
        follow_redirects=True,
    )
    assert b"Session &#39;Session 1: Containers&#39; added" in good_session.data


def test_participant_registration_and_duplicate_prevention(client, app):
    with app.app_context():
        ev = Event.query.filter_by(code="TEST-WS-01").first()
        ev_id = ev.id

    login_as(client, "part@test.local", "ParticipantPass123")
    resp1 = client.post(f"/events/{ev_id}/register", follow_redirects=True)
    assert resp1.status_code == 200
    assert b"unique participant code is" in resp1.data

    # Attempt duplicate registration
    resp2 = client.post(f"/events/{ev_id}/register", follow_redirects=True)
    assert resp2.status_code == 200
    assert b"already registered" in resp2.data

    with app.app_context():
        regs = Participant.query.filter_by(event_id=ev_id, email="part@test.local").all()
        assert len(regs) == 1
        rejected_audit = AuditEntry.query.filter_by(
            action_type="PARTICIPANT_REGISTERED", result="rejected"
        ).first()
        assert rejected_audit is not None


def test_token_generation_and_checkin_lifecycle(client, app):
    with app.app_context():
        ev = Event.query.filter_by(code="TEST-WS-01").first()
        ws = WorkshopSession.query.filter_by(event_id=ev.id).first()
        ev_id, ws_id = ev.id, ws.id

    # Participant registers and generates token
    login_as(client, "part@test.local", "ParticipantPass123")
    client.post(f"/events/{ev_id}/register")

    with app.app_context():
        reg = Participant.query.filter_by(event_id=ev_id, email="part@test.local").first()
        reg_id = reg.id

    tok_resp = client.post(
        "/tokens/generate",
        json={"participant_id": reg_id, "session_id": ws_id},
    )
    assert tok_resp.status_code == 201
    raw_token = tok_resp.get_json()["token"]
    client.post("/logout")

    # Volunteer rejects invalid token
    login_as(client, "vol@test.local", "VolunteerPass123")
    invalid_resp = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": "EVS-FAKE-0000-0000"},
    )
    assert invalid_resp.status_code == 400
    assert invalid_resp.get_json()["ok"] is False

    # Volunteer accepts valid token
    valid_resp = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": raw_token},
    )
    assert valid_resp.status_code == 201
    assert valid_resp.get_json()["ok"] is True

    # Re-submitting used token is rejected
    reuse_resp = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": raw_token},
    )
    assert reuse_resp.status_code == 409
    assert reuse_resp.get_json()["ok"] is False

    # Even if another token row existed, duplicate check-in is prevented
    with app.app_context():
        fresh_raw = generate_raw_checkin_token()
        fresh_tok = CheckinToken(
            participant_id=reg_id,
            session_id=ws_id,
            token_hash=hash_token(fresh_raw),
            token_hint=fresh_raw[-4:],
            expires_at=utcnow() + timedelta(minutes=5),
        )
        db.session.add(fresh_tok)
        db.session.commit()

    dup_resp = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": fresh_raw},
    )
    assert dup_resp.status_code == 409
    assert "Duplicate" in dup_resp.get_json()["message"]


def test_expired_token_rejection(client, app):
    with app.app_context():
        ev = Event.query.filter_by(code="TEST-WS-01").first()
        ws = WorkshopSession.query.filter_by(event_id=ev.id).first()
        user = User.query.filter_by(email="part@test.local").first()

        reg = Participant(
            user_id=user.id,
            event_id=ev.id,
            participant_code="EVT-EXP-001",
            full_name=user.full_name,
            email=user.email,
            status="registered",
        )
        db.session.add(reg)
        db.session.flush()

        expired_raw = generate_raw_checkin_token()
        tok = CheckinToken(
            participant_id=reg.id,
            session_id=ws.id,
            token_hash=hash_token(expired_raw),
            token_hint=expired_raw[-4:],
            expires_at=utcnow() - timedelta(minutes=1),
        )
        db.session.add(tok)
        db.session.commit()
        ev_id, ws_id = ev.id, ws.id

    login_as(client, "vol@test.local", "VolunteerPass123")
    resp = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": expired_raw},
    )
    assert resp.status_code == 400
    assert "expired" in resp.get_json()["message"].lower()


def test_capacity_restriction_and_dashboard_stats(client, app):
    with app.app_context():
        ev = Event.query.filter_by(code="TEST-WS-01").first()
        ws = WorkshopSession.query.filter_by(event_id=ev.id).first()
        ws.capacity = 1
        u1 = User.query.filter_by(email="part@test.local").first()
        u2 = User.query.filter_by(email="part2@test.local").first()

        p1 = Participant(
            user_id=u1.id,
            event_id=ev.id,
            participant_code="EVT-CAP-001",
            full_name=u1.full_name,
            email=u1.email,
            status="registered",
        )
        p2 = Participant(
            user_id=u2.id,
            event_id=ev.id,
            participant_code="EVT-CAP-002",
            full_name=u2.full_name,
            email=u2.email,
            status="registered",
        )
        db.session.add_all([p1, p2])
        db.session.flush()

        t1_raw = generate_raw_checkin_token()
        t2_raw = generate_raw_checkin_token()
        db.session.add_all(
            [
                CheckinToken(
                    participant_id=p1.id,
                    session_id=ws.id,
                    token_hash=hash_token(t1_raw),
                    token_hint=t1_raw[-4:],
                    expires_at=utcnow() + timedelta(minutes=5),
                ),
                CheckinToken(
                    participant_id=p2.id,
                    session_id=ws.id,
                    token_hash=hash_token(t2_raw),
                    token_hint=t2_raw[-4:],
                    expires_at=utcnow() + timedelta(minutes=5),
                ),
            ]
        )
        db.session.commit()
        ev_id, ws_id = ev.id, ws.id

    login_as(client, "vol@test.local", "VolunteerPass123")
    r1 = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": t1_raw},
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/checkin/submit",
        json={"event_id": ev_id, "session_id": ws_id, "token": t2_raw},
    )
    assert r2.status_code == 409
    assert "capacity full" in r2.get_json()["message"].lower()
    client.post("/logout")

    # Verify Organizer Dashboard API & Audit Log
    login_as(client, "org@test.local", "OrganizerPass123")
    stats_resp = client.get("/api/dashboard/stats")
    assert stats_resp.status_code == 200
    stats = stats_resp.get_json()
    assert stats["total_events"] == 1
    assert stats["registered_participants"] == 2
    assert stats["attendance_count"] == 1
    assert stats["available_seats"] == 0
    assert stats["attendance_percentage"] == 100.0

    audit_resp = client.get("/audit")
    assert audit_resp.status_code == 200
    assert b"CHECKIN_ATTEMPT" in audit_resp.data


def test_concurrent_checkin_requests_enforces_capacity_and_uniqueness(app):
    """Simulate simultaneous check-ins competing for 1 remaining seat and duplicate attempts."""
    with app.app_context():
        ev = Event.query.filter_by(code="TEST-WS-01").first()
        ws = WorkshopSession.query.filter_by(event_id=ev.id).first()
        ws.capacity = 1

        u1 = User.query.filter_by(email="part@test.local").first()
        u2 = User.query.filter_by(email="part2@test.local").first()
        vol = User.query.filter_by(email="vol@test.local").first()

        p1 = Participant(
            user_id=u1.id,
            event_id=ev.id,
            participant_code="EVT-CON-001",
            full_name=u1.full_name,
            email=u1.email,
            status="registered",
        )
        p2 = Participant(
            user_id=u2.id,
            event_id=ev.id,
            participant_code="EVT-CON-002",
            full_name=u2.full_name,
            email=u2.email,
            status="registered",
        )
        db.session.add_all([p1, p2])
        db.session.flush()

        tok1 = generate_raw_checkin_token()
        tok2 = generate_raw_checkin_token()
        db.session.add_all(
            [
                CheckinToken(
                    participant_id=p1.id,
                    session_id=ws.id,
                    token_hash=hash_token(tok1),
                    token_hint=tok1[-4:],
                    expires_at=utcnow() + timedelta(minutes=5),
                ),
                CheckinToken(
                    participant_id=p2.id,
                    session_id=ws.id,
                    token_hash=hash_token(tok2),
                    token_hint=tok2[-4:],
                    expires_at=utcnow() + timedelta(minutes=5),
                ),
            ]
        )
        db.session.commit()
        ws_id, ev_id, vol_id = ws.id, ev.id, vol.id

    def worker(raw_tok: str):
        with app.app_context():
            actor = db.session.get(User, vol_id)
            res, code = perform_checkin(
                session_id=ws_id,
                raw_token=raw_tok,
                actor=actor,
                event_id=ev_id,
            )
            return res["ok"], code

    # Fire 4 simultaneous requests (2 tokens x 2 threads each)
    tokens_to_race = [tok1, tok2, tok1, tok2]
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(worker, tokens_to_race))

    accepted_count = sum(1 for ok, _ in outcomes if ok)
    assert accepted_count == 1

    with app.app_context():
        assert Checkin.query.filter_by(session_id=ws_id, status="accepted").count() == 1
        rejected_logs = AuditEntry.query.filter_by(
            action_type="CHECKIN_ATTEMPT", result="rejected"
        ).count()
        assert rejected_logs >= 3


def test_csrf_protection_blocks_unprotected_post(tmp_path):
    db_file = tmp_path / "csrf_test.db"
    csrf_app = create_app(
        "testing",
        config_overrides={
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "WTF_CSRF_ENABLED": True,
            "AUTO_SEED": True,
        },
    )
    csrf_client = csrf_app.test_client()
    resp = csrf_client.post(
        "/login",
        data={"email": "organizer@eventsync.demo", "password": "Organizer@123"},
    )
    assert resp.status_code == 400
    with csrf_app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_event_edit_safe_delete_and_reports_csv(client, app):
    login_as(client, "org@test.local", "OrganizerPass123")
    # Create an empty event and delete it safely
    client.post(
        "/events/new",
        data={
            "title": "Temp Workshop",
            "code": "TEMP-DEL-01",
            "category": "Demo",
            "venue": "Room 9",
            "event_date": "2026-12-28",
            "status": "upcoming",
            "description": "Temporary workshop for safe delete testing.",
        },
    )
    with app.app_context():
        temp_ev = Event.query.filter_by(code="TEMP-DEL-01").first()
        assert temp_ev is not None
        temp_id = temp_ev.id

    edit_resp = client.post(
        f"/events/{temp_id}/edit",
        data={
            "title": "Temp Workshop Edited",
            "code": "TEMP-DEL-01",
            "category": "Demo",
            "venue": "Room 10",
            "event_date": "2026-12-28",
            "status": "active",
            "description": "Updated temporary workshop description.",
        },
        follow_redirects=True,
    )
    assert b"Temp Workshop Edited" in edit_resp.data

    del_resp = client.post(f"/events/{temp_id}/delete", follow_redirects=True)
    assert b"deleted successfully" in del_resp.data

    csv_resp = client.get("/reports/export.csv")
    assert csv_resp.status_code == 200
    assert csv_resp.mimetype == "text/csv"
    assert b"Participant Code" in csv_resp.data

