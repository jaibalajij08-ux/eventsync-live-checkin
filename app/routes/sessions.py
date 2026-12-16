from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.models import Event, WorkshopSession
from app.utils import log_audit, roles_required

sessions_bp = Blueprint("sessions", __name__, url_prefix="/sessions")


def _parse_datetime(dt_str: str) -> datetime | None:
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime((dt_str or "").strip(), fmt)
        except ValueError:
            continue
    return None


def _validate_session_form(form, existing_session: WorkshopSession | None = None):
    event_id_raw = form.get("event_id")
    title = (form.get("title") or "").strip()
    speaker = (form.get("speaker") or "").strip()
    room = (form.get("room") or "").strip()
    start_str = form.get("start_time") or ""
    end_str = form.get("end_time") or ""
    capacity_raw = form.get("capacity") or ""
    is_checkin_open = form.get("is_checkin_open") in ("on", "true", "1", "yes")

    errors = []
    event_obj = None
    try:
        event_id = int(event_id_raw)
        event_obj = db.session.get(Event, event_id)
        if not event_obj:
            errors.append("Selected workshop event does not exist.")
    except (TypeError, ValueError):
        errors.append("Please select a valid workshop event.")

    if len(title) < 3 or len(title) > 160:
        errors.append("Session title must be between 3 and 160 characters.")

    start_dt = _parse_datetime(start_str)
    end_dt = _parse_datetime(end_str)
    if not start_dt or not end_dt:
        errors.append("Please enter valid start and end date/times.")
    elif end_dt <= start_dt:
        errors.append("End time must be strictly after start time.")

    capacity = None
    try:
        capacity = int(capacity_raw)
        if capacity < 1 or capacity > 5000:
            errors.append("Capacity must be between 1 and 5000.")
        elif existing_session and capacity < existing_session.accepted_count:
            errors.append(
                f"Capacity cannot be less than current accepted check-ins ({existing_session.accepted_count})."
            )
    except (TypeError, ValueError):
        errors.append("Capacity must be a valid positive integer.")

    if event_obj and not errors:
        dup_query = WorkshopSession.query.filter_by(event_id=event_obj.id, title=title)
        if existing_session:
            dup_query = dup_query.filter(WorkshopSession.id != existing_session.id)
        if dup_query.first():
            errors.append(f"Session '{title}' already exists for event '{event_obj.title}'.")

    return (
        {
            "event": event_obj,
            "title": title,
            "speaker": speaker or "Workshop Mentor",
            "room": room or "Main Lab",
            "start_time": start_dt,
            "end_time": end_dt,
            "capacity": capacity,
            "is_checkin_open": is_checkin_open,
        },
        errors,
    )


@sessions_bp.route("/")
@login_required
def list_sessions():
    """List and filter workshop sessions, with organizer management controls."""
    event_id = request.args.get("event_id", type=int)
    q = (request.args.get("q") or "").strip()

    query = WorkshopSession.query.join(Event)
    if event_id:
        query = query.filter(WorkshopSession.event_id == event_id)
    if q:
        like = f"%{q}%"
        query = query.filter(
            WorkshopSession.title.ilike(like)
            | WorkshopSession.speaker.ilike(like)
            | WorkshopSession.room.ilike(like)
            | Event.title.ilike(like)
        )

    sessions = query.order_by(WorkshopSession.start_time.asc()).all()
    events = Event.query.order_by(Event.event_date.asc()).all()
    return render_template(
        "sessions.html",
        sessions=sessions,
        events=events,
        selected_event_id=event_id,
        q=q,
        edit_session=None,
    )


@sessions_bp.route("/create", methods=["POST"])
@roles_required("organizer")
def create_session():
    """Create a new session under a selected workshop event."""
    data, errors = _validate_session_form(request.form)
    if errors:
        log_audit(
            action_type="SESSION_CREATED",
            entity_type="session",
            new_state={"title": data["title"], "errors": errors},
            result="rejected",
            reason="; ".join(errors),
            commit=True,
        )
        for msg in errors:
            flash(msg, "danger")
        return redirect(url_for("sessions.list_sessions", event_id=request.form.get("event_id")))

    ws = WorkshopSession(
        event_id=data["event"].id,
        title=data["title"],
        speaker=data["speaker"],
        room=data["room"],
        start_time=data["start_time"],
        end_time=data["end_time"],
        capacity=data["capacity"],
        is_checkin_open=data["is_checkin_open"],
    )
    db.session.add(ws)
    db.session.flush()

    log_audit(
        action_type="SESSION_CREATED",
        entity_type="session",
        entity_id=ws.id,
        new_state={
            "event_id": ws.event_id,
            "title": ws.title,
            "capacity": ws.capacity,
            "is_checkin_open": ws.is_checkin_open,
        },
        result="accepted",
        reason="Organizer created workshop session",
    )
    db.session.commit()
    flash(f"Session '{ws.title}' added to '{data['event'].title}'.", "success")
    return redirect(url_for("sessions.list_sessions", event_id=ws.event_id))


@sessions_bp.route("/<int:session_id>/edit", methods=["GET", "POST"])
@roles_required("organizer")
def edit_session(session_id: int):
    """Edit an existing session."""
    ws = db.get_or_404(WorkshopSession, session_id)

    if request.method == "POST":
        data, errors = _validate_session_form(request.form, existing_session=ws)
        if errors:
            for msg in errors:
                flash(msg, "danger")
            events = Event.query.order_by(Event.event_date.asc()).all()
            sessions = WorkshopSession.query.order_by(WorkshopSession.start_time.asc()).all()
            return (
                render_template(
                    "sessions.html",
                    sessions=sessions,
                    events=events,
                    selected_event_id=ws.event_id,
                    q="",
                    edit_session=ws,
                ),
                400,
            )

        prev_state = {
            "event_id": ws.event_id,
            "title": ws.title,
            "capacity": ws.capacity,
            "is_checkin_open": ws.is_checkin_open,
        }
        ws.event_id = data["event"].id
        ws.title = data["title"]
        ws.speaker = data["speaker"]
        ws.room = data["room"]
        ws.start_time = data["start_time"]
        ws.end_time = data["end_time"]
        ws.capacity = data["capacity"]
        ws.is_checkin_open = data["is_checkin_open"]

        log_audit(
            action_type="SESSION_UPDATED",
            entity_type="session",
            entity_id=ws.id,
            previous_state=prev_state,
            new_state={
                "event_id": ws.event_id,
                "title": ws.title,
                "capacity": ws.capacity,
                "is_checkin_open": ws.is_checkin_open,
            },
            result="accepted",
            reason="Organizer updated workshop session",
        )
        db.session.commit()
        flash(f"Session '{ws.title}' updated.", "success")
        return redirect(url_for("sessions.list_sessions", event_id=ws.event_id))

    events = Event.query.order_by(Event.event_date.asc()).all()
    sessions = WorkshopSession.query.order_by(WorkshopSession.start_time.asc()).all()
    return render_template(
        "sessions.html",
        sessions=sessions,
        events=events,
        selected_event_id=ws.event_id,
        q="",
        edit_session=ws,
    )


@sessions_bp.route("/<int:session_id>/toggle", methods=["POST"])
@roles_required("organizer")
def toggle_checkin(session_id: int):
    """Toggle whether check-in is currently open for a session."""
    ws = db.get_or_404(WorkshopSession, session_id)
    prev = {"is_checkin_open": ws.is_checkin_open}
    ws.is_checkin_open = not ws.is_checkin_open
    log_audit(
        action_type="SESSION_CHECKIN_TOGGLED",
        entity_type="session",
        entity_id=ws.id,
        previous_state=prev,
        new_state={"is_checkin_open": ws.is_checkin_open},
        result="accepted",
        reason="Check-in gate toggled by organizer",
    )
    db.session.commit()
    state_label = "opened" if ws.is_checkin_open else "closed"
    flash(f"Check-in {state_label} for '{ws.title}'.", "info")
    return redirect(url_for("sessions.list_sessions", event_id=ws.event_id))


@sessions_bp.route("/<int:session_id>/delete", methods=["POST"])
@roles_required("organizer")
def delete_session(session_id: int):
    """Safely delete a session only when no accepted check-ins exist."""
    ws = db.get_or_404(WorkshopSession, session_id)
    if ws.accepted_count > 0:
        log_audit(
            action_type="SESSION_DELETED",
            entity_type="session",
            entity_id=ws.id,
            previous_state={"title": ws.title, "accepted_count": ws.accepted_count},
            result="rejected",
            reason="Cannot delete session with recorded check-ins",
            commit=True,
        )
        flash(
            f"Cannot delete '{ws.title}' because {ws.accepted_count} check-in(s) exist. "
            "Close check-in instead.",
            "warning",
        )
        return redirect(url_for("sessions.list_sessions", event_id=ws.event_id))

    event_id = ws.event_id
    title = ws.title
    db.session.delete(ws)
    log_audit(
        action_type="SESSION_DELETED",
        entity_type="session",
        entity_id=session_id,
        previous_state={"title": title, "event_id": event_id},
        result="accepted",
        reason="Organizer deleted empty session",
    )
    db.session.commit()
    flash(f"Session '{title}' deleted.", "success")
    return redirect(url_for("sessions.list_sessions", event_id=event_id))
