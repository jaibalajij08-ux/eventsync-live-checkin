from datetime import timedelta

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user
from sqlalchemy import or_

from app.extensions import db
from app.models import (
    Checkin,
    CheckinToken,
    Event,
    Participant,
    User,
    WorkshopSession,
    utcnow,
)
from app.utils import (
    generate_participant_code,
    generate_raw_checkin_token,
    hash_token,
    log_audit,
    roles_required,
)

participants_bp = Blueprint("participants", __name__)


@participants_bp.route("/participants")
@roles_required("organizer", "volunteer")
def list_participants():
    """Search and filter participant registrations across events."""
    event_id = request.args.get("event_id", type=int)
    q = (request.args.get("q") or "").strip()

    query = Participant.query.join(Event)
    if event_id:
        query = query.filter(Participant.event_id == event_id)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Participant.full_name.ilike(like),
                Participant.email.ilike(like),
                Participant.participant_code.ilike(like),
                Participant.department.ilike(like),
            )
        )

    participants = query.order_by(Participant.registered_at.desc()).all()
    events = Event.query.order_by(Event.event_date.asc()).all()
    return render_template(
        "participants.html",
        participants=participants,
        events=events,
        selected_event_id=event_id,
        q=q,
    )


@participants_bp.route("/participants/register", methods=["POST"])
@roles_required("organizer")
def organizer_register_participant():
    """Allow an organizer to register a participant for an event."""
    event_id = request.form.get("event_id", type=int)
    full_name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    department = (request.form.get("department") or "").strip()

    ev = db.session.get(Event, event_id) if event_id else None
    if not ev or ev.status == "cancelled":
        flash("Please select an active or upcoming event.", "danger")
        return redirect(url_for("participants.list_participants"))

    if len(full_name) < 2 or "@" not in email:
        flash("Valid full name and email are required.", "danger")
        return redirect(url_for("participants.list_participants", event_id=ev.id))

    existing = Participant.query.filter_by(event_id=ev.id, email=email).first()
    if existing:
        log_audit(
            action_type="PARTICIPANT_REGISTERED",
            entity_type="participant",
            entity_id=existing.id,
            new_state={"event_id": ev.id, "email": email},
            result="rejected",
            reason="Duplicate event registration prevented",
            commit=True,
        )
        flash(
            f"'{email}' is already registered for '{ev.title}' ({existing.participant_code}).",
            "warning",
        )
        return redirect(url_for("participants.list_participants", event_id=ev.id))

    linked_user = User.query.filter_by(email=email).first()
    p = Participant(
        user_id=linked_user.id if linked_user else None,
        event_id=ev.id,
        participant_code=generate_participant_code(),
        full_name=full_name,
        email=email,
        department=department or "General",
        status="registered",
    )
    db.session.add(p)
    db.session.flush()

    log_audit(
        action_type="PARTICIPANT_REGISTERED",
        entity_type="participant",
        entity_id=p.id,
        new_state={
            "event_id": ev.id,
            "participant_code": p.participant_code,
            "email": p.email,
        },
        result="accepted",
        reason="Organizer registered participant",
    )
    db.session.commit()
    flash(
        f"Registered {p.full_name} with code {p.participant_code}.",
        "success",
    )
    return redirect(url_for("participants.list_participants", event_id=ev.id))


@participants_bp.route("/events/<int:event_id>/register", methods=["POST"])
@roles_required("participant")
def self_register_event(event_id: int):
    """Allow a logged-in participant to register for an active or upcoming workshop."""
    ev = db.get_or_404(Event, event_id)
    if ev.status in ("cancelled", "completed"):
        log_audit(
            action_type="PARTICIPANT_REGISTERED",
            entity_type="participant",
            new_state={"event_id": ev.id, "status": ev.status},
            result="rejected",
            reason=f"Registration closed for {ev.status} event",
            commit=True,
        )
        flash(f"Registration is closed because '{ev.title}' is {ev.status}.", "warning")
        return redirect(url_for("events.event_detail", event_id=ev.id))

    department = (request.form.get("department") or current_user.organization or "").strip()

    existing = Participant.query.filter_by(
        event_id=ev.id, email=current_user.email
    ).first()
    if existing:
        log_audit(
            action_type="PARTICIPANT_REGISTERED",
            entity_type="participant",
            entity_id=existing.id,
            new_state={"event_id": ev.id, "email": current_user.email},
            result="rejected",
            reason="Duplicate registration attempted",
            commit=True,
        )
        flash(
            f"You are already registered for '{ev.title}'. Your code is {existing.participant_code}.",
            "info",
        )
        return redirect(url_for("participants.participant_dashboard"))

    reg = Participant(
        user_id=current_user.id,
        event_id=ev.id,
        participant_code=generate_participant_code(),
        full_name=current_user.full_name,
        email=current_user.email,
        department=department or "General",
        status="registered",
    )
    db.session.add(reg)
    db.session.flush()

    log_audit(
        action_type="PARTICIPANT_REGISTERED",
        entity_type="participant",
        entity_id=reg.id,
        new_state={
            "event_id": ev.id,
            "participant_code": reg.participant_code,
            "email": reg.email,
        },
        result="accepted",
        reason="Participant registered for workshop",
    )
    db.session.commit()
    flash(
        f"Registered for '{ev.title}'! Your unique participant code is {reg.participant_code}.",
        "success",
    )
    return redirect(url_for("participants.participant_dashboard"))


@participants_bp.route("/my-dashboard")
@roles_required("participant")
def participant_dashboard():
    """Participant workspace: registrations, codes, check-in status, and token generation."""
    registrations = (
        Participant.query.filter(
            or_(
                Participant.user_id == current_user.id,
                Participant.email == current_user.email,
            ),
            Participant.status == "registered",
        )
        .order_by(Participant.registered_at.desc())
        .all()
    )

    registered_event_ids = {r.event_id for r in registrations}
    available_events = (
        Event.query.filter(Event.status.in_(["active", "upcoming"]))
        .order_by(Event.event_date.asc())
        .all()
    )

    # Map (participant_id, session_id) -> accepted Checkin
    checkin_map = {}
    if registrations:
        reg_ids = [r.id for r in registrations]
        accepted_checkins = Checkin.query.filter(
            Checkin.participant_id.in_(reg_ids), Checkin.status == "accepted"
        ).all()
        checkin_map = {(c.participant_id, c.session_id): c for c in accepted_checkins}

    return render_template(
        "participant_dashboard.html",
        registrations=registrations,
        registered_event_ids=registered_event_ids,
        available_events=available_events,
        checkin_map=checkin_map,
        token_ttl=current_app.config.get("CHECKIN_TOKEN_TTL_SECONDS", 300),
    )


@participants_bp.route("/tokens/generate", methods=["POST"])
@roles_required("participant")
def generate_token():
    """Generate a short-lived single-use check-in token for a registered session."""
    payload = request.get_json(silent=True) or request.form
    participant_id = payload.get("participant_id")
    session_id = payload.get("session_id")

    try:
        participant_id = int(participant_id)
        session_id = int(session_id)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid participant or session ID."}), 400

    participant = db.session.get(Participant, participant_id)
    ws = db.session.get(WorkshopSession, session_id)

    if not participant or not ws:
        return jsonify({"ok": False, "error": "Registration or session not found."}), 404

    # Enforce strict token ownership
    if participant.user_id != current_user.id and participant.email != current_user.email:
        log_audit(
            action_type="TOKEN_GENERATED",
            entity_type="token",
            new_state={"participant_id": participant_id, "session_id": session_id},
            result="rejected",
            reason="Participant attempted to generate token for another user",
            commit=True,
        )
        return jsonify({"ok": False, "error": "Unauthorized token request."}), 403

    if participant.status != "registered" or ws.event_id != participant.event_id:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "You are not registered for the event owning this session.",
                }
            ),
            400,
        )

    if not ws.is_checkin_open or ws.event.status == "cancelled":
        return (
            jsonify({"ok": False, "error": "Check-in is currently closed for this session."}),
            400,
        )

    already_checked_in = Checkin.query.filter_by(
        participant_id=participant.id, session_id=ws.id, status="accepted"
    ).first()
    if already_checked_in:
        return (
            jsonify({"ok": False, "error": "You have already checked in to this session."}),
            409,
        )

    now = utcnow()
    # Revoke prior active unused tokens for the same participant and session
    active_prior = CheckinToken.query.filter(
        CheckinToken.participant_id == participant.id,
        CheckinToken.session_id == ws.id,
        CheckinToken.used_at.is_(None),
        CheckinToken.revoked_at.is_(None),
    ).all()
    for old_tok in active_prior:
        old_tok.revoked_at = now

    ttl_seconds = int(current_app.config.get("CHECKIN_TOKEN_TTL_SECONDS", 300))
    raw_token = generate_raw_checkin_token()
    token_record = CheckinToken(
        participant_id=participant.id,
        session_id=ws.id,
        token_hash=hash_token(raw_token),
        token_hint=raw_token[-4:],
        expires_at=now + timedelta(seconds=ttl_seconds),
    )
    db.session.add(token_record)
    db.session.flush()

    log_audit(
        action_type="TOKEN_GENERATED",
        entity_type="token",
        entity_id=token_record.id,
        new_state={
            "participant_code": participant.participant_code,
            "session_id": ws.id,
            "token_hint": f"***-{token_record.token_hint}",
            "expires_at": token_record.expires_at.isoformat() + "Z",
        },
        result="accepted",
        reason="Short-lived check-in token issued",
    )
    db.session.commit()

    return (
        jsonify(
            {
                "ok": True,
                "token": raw_token,
                "participant_code": participant.participant_code,
                "session_id": ws.id,
                "session_title": ws.title,
                "expires_at": token_record.expires_at.isoformat() + "Z",
                "ttl_seconds": ttl_seconds,
            }
        ),
        201,
    )
