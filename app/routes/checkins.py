import time
from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError

from app.extensions import db
from app.models import (
    Checkin,
    CheckinToken,
    Event,
    Participant,
    WorkshopSession,
    utcnow,
)
from app.utils import hash_token, log_audit, normalize_token, roles_required

checkins_bp = Blueprint("checkins", __name__)


def _record_rejection(
    *,
    actor,
    session_obj: WorkshopSession | None,
    participant: Participant | None,
    token_hint: str | None,
    reason: str,
) -> None:
    """Safely persist a rejected check-in audit entry after rolling back."""
    db.session.rollback()
    log_audit(
        action_type="CHECKIN_ATTEMPT",
        entity_type="checkin",
        entity_id=session_obj.id if session_obj else None,
        previous_state={
            "session_id": session_obj.id if session_obj else None,
            "participant_code": participant.participant_code if participant else None,
            "token_hint": token_hint,
        },
        new_state={"status": "rejected"},
        result="rejected",
        reason=reason,
        actor=actor,
        commit=True,
    )


def perform_checkin(
    *,
    session_id: int,
    raw_token: str,
    actor,
    event_id: int | None = None,
) -> tuple[dict, int]:
    """Execute an atomic, concurrency-safe workshop session check-in."""
    cleaned_token = normalize_token(raw_token)
    if not cleaned_token:
        _record_rejection(
            actor=actor,
            session_obj=None,
            participant=None,
            token_hint=None,
            reason="Empty check-in token submitted",
        )
        return {"ok": False, "status": "rejected", "message": "Please enter a check-in token."}, 400

    token_hint = f"***-{cleaned_token[-4:]}" if len(cleaned_token) >= 4 else "***"
    token_digest = hash_token(cleaned_token)

    max_attempts = 6
    for attempt in range(max_attempts):
        try:
            db.session.rollback()
            now = utcnow()

            ws = db.session.get(WorkshopSession, session_id)
            if not ws:
                _record_rejection(
                    actor=actor,
                    session_obj=None,
                    participant=None,
                    token_hint=token_hint,
                    reason="Selected session does not exist",
                )
                return {"ok": False, "status": "rejected", "message": "Selected session not found."}, 404

            if event_id is not None and ws.event_id != event_id:
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=None,
                    token_hint=token_hint,
                    reason="Session does not belong to selected event",
                )
                return {
                    "ok": False,
                    "status": "rejected",
                    "message": "Selected session does not belong to the selected event.",
                }, 400

            if ws.event.status == "cancelled" or not ws.is_checkin_open:
                reason = "Check-in is currently closed for this session."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=None,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            # Acquire a row/write lock on the session BEFORE counting accepted check-ins
            # so simultaneous check-in requests serialize cleanly in SQLite and PostgreSQL.
            db.session.execute(
                update(WorkshopSession)
                .where(WorkshopSession.id == ws.id)
                .values(updated_at=now)
            )
            db.session.expire_all()
            ws = db.session.get(WorkshopSession, session_id)

            token_obj = CheckinToken.query.filter_by(token_hash=token_digest).first()
            if not token_obj:
                reason = "Invalid check-in token."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=None,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            participant = db.session.get(Participant, token_obj.participant_id)
            if not participant or participant.status != "registered":
                reason = "Participant registration is inactive or missing."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            if token_obj.session_id != ws.id:
                reason = "Token was issued for a different workshop session."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            if token_obj.revoked_at is not None:
                reason = "Token has been revoked. Ask participant to use their latest token."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            if token_obj.used_at is not None:
                reason = "Token has already been used."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 409

            if now >= token_obj.expires_at:
                reason = "Check-in token has expired. Ask participant to generate a new token."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 400

            existing_checkin = Checkin.query.filter_by(
                participant_id=participant.id, session_id=ws.id, status="accepted"
            ).first()
            if existing_checkin:
                reason = "Duplicate check-in prevented: participant is already checked in."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 409

            current_accepted = Checkin.query.filter_by(
                session_id=ws.id, status="accepted"
            ).count()
            if current_accepted >= ws.capacity:
                reason = f"Session capacity full ({current_accepted}/{ws.capacity} seats occupied)."
                _record_rejection(
                    actor=actor,
                    session_obj=ws,
                    participant=participant,
                    token_hint=token_hint,
                    reason=reason,
                )
                return {"ok": False, "status": "rejected", "message": reason}, 409

            token_obj.used_at = now
            checkin = Checkin(
                event_id=ws.event_id,
                session_id=ws.id,
                participant_id=participant.id,
                checked_in_by=actor.id,
                token_id=token_obj.id,
                status="accepted",
                notes="Token verified and accepted",
                checked_in_at=now,
            )
            db.session.add(checkin)
            db.session.flush()

            log_audit(
                action_type="CHECKIN_ATTEMPT",
                entity_type="checkin",
                entity_id=checkin.id,
                previous_state={
                    "session_id": ws.id,
                    "accepted_before": current_accepted,
                    "participant_code": participant.participant_code,
                },
                new_state={
                    "status": "accepted",
                    "accepted_after": current_accepted + 1,
                    "capacity": ws.capacity,
                },
                result="accepted",
                reason="Valid token accepted and attendance recorded",
                actor=actor,
            )
            db.session.commit()

            return (
                {
                    "ok": True,
                    "status": "accepted",
                    "message": f"Check-in accepted for {participant.full_name} ({participant.participant_code}).",
                    "checkin": {
                        "id": checkin.id,
                        "participant_name": participant.full_name,
                        "participant_code": participant.participant_code,
                        "department": participant.department,
                        "session_title": ws.title,
                        "event_title": ws.event.title,
                        "accepted_count": current_accepted + 1,
                        "capacity": ws.capacity,
                        "available_seats": max(ws.capacity - (current_accepted + 1), 0),
                        "checked_in_at": checkin.checked_in_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
                    },
                },
                201,
            )

        except IntegrityError:
            reason = "Duplicate check-in prevented by database constraint."
            _record_rejection(
                actor=actor,
                session_obj=db.session.get(WorkshopSession, session_id),
                participant=None,
                token_hint=token_hint,
                reason=reason,
            )
            return {"ok": False, "status": "rejected", "message": reason}, 409

        except OperationalError as exc:
            db.session.rollback()
            if "locked" in str(exc).lower() and attempt < max_attempts - 1:
                time.sleep(0.05 * (attempt + 1))
                continue
            return {
                "ok": False,
                "status": "rejected",
                "message": "Database busy during concurrent check-in. Please retry.",
            }, 503

    return {
        "ok": False,
        "status": "rejected",
        "message": "Could not complete check-in due to concurrent contention.",
    }, 503


@checkins_bp.route("/checkin")
@roles_required("volunteer", "organizer")
def volunteer_checkin():
    """Volunteer check-in console with event/session selectors and recent results."""
    events = (
        Event.query.filter(Event.status != "cancelled")
        .order_by(Event.event_date.asc())
        .all()
    )
    selected_event_id = request.args.get("event_id", type=int)
    selected_session_id = request.args.get("session_id", type=int)

    if not selected_event_id and events:
        selected_event_id = events[0].id

    sessions = []
    if selected_event_id:
        sessions = (
            WorkshopSession.query.filter_by(event_id=selected_event_id)
            .order_by(WorkshopSession.start_time.asc())
            .all()
        )
    if not selected_session_id and sessions:
        selected_session_id = sessions[0].id

    recent_checkins = (
        Checkin.query.order_by(Checkin.checked_in_at.desc()).limit(15).all()
    )

    sessions_payload = [
        {
            "id": s.id,
            "event_id": s.event_id,
            "title": s.title,
            "room": s.room,
            "capacity": s.capacity,
            "accepted": s.accepted_count,
            "available": s.available_seats,
            "is_open": s.is_checkin_open,
        }
        for s in WorkshopSession.query.order_by(WorkshopSession.start_time.asc()).all()
    ]

    return render_template(
        "checkin.html",
        events=events,
        sessions=sessions,
        all_sessions_json=sessions_payload,
        selected_event_id=selected_event_id,
        selected_session_id=selected_session_id,
        recent_checkins=recent_checkins,
    )


@checkins_bp.route("/checkin/submit", methods=["POST"])
@roles_required("volunteer", "organizer")
def submit_checkin():
    """Handle check-in submissions from both AJAX and standard HTML forms."""
    is_json = request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    payload = request.get_json(silent=True) if request.is_json else request.form

    event_id = None
    try:
        raw_ev = payload.get("event_id")
        if raw_ev not in (None, ""):
            event_id = int(raw_ev)
    except (TypeError, ValueError):
        event_id = None

    try:
        session_id = int(payload.get("session_id"))
    except (TypeError, ValueError):
        msg = "Please select a valid workshop session."
        if is_json:
            return jsonify({"ok": False, "status": "rejected", "message": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("checkins.volunteer_checkin"))

    raw_token = payload.get("token") or ""
    result, status_code = perform_checkin(
        session_id=session_id,
        raw_token=raw_token,
        actor=current_user._get_current_object(),
        event_id=event_id,
    )

    if is_json:
        return jsonify(result), status_code

    flash(result["message"], "success" if result["ok"] else "danger")
    return redirect(
        url_for(
            "checkins.volunteer_checkin",
            event_id=event_id or "",
            session_id=session_id,
        )
    )
