from datetime import datetime

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from app.extensions import db
from app.models import Event, Participant
from app.utils import log_audit, roles_required

events_bp = Blueprint("events", __name__, url_prefix="/events")


def _parse_event_form(form):
    title = (form.get("title") or "").strip()
    code = (form.get("code") or "").strip().upper().replace(" ", "-")
    category = (form.get("category") or "Technical Workshop").strip()
    venue = (form.get("venue") or "").strip()
    event_date_str = (form.get("event_date") or "").strip()
    status = (form.get("status") or "active").strip().lower()
    description = (form.get("description") or "").strip()

    errors = []
    if len(title) < 3 or len(title) > 160:
        errors.append("Event title must be between 3 and 160 characters.")
    if len(code) < 3 or len(code) > 32:
        errors.append("Event code must be between 3 and 32 characters.")
    if len(venue) < 2 or len(venue) > 160:
        errors.append("Venue must be between 2 and 160 characters.")
    if len(description) < 10:
        errors.append("Description must be at least 10 characters.")
    if status not in Event.VALID_STATUSES:
        errors.append("Invalid event status selected.")

    parsed_date = None
    try:
        parsed_date = datetime.strptime(event_date_str, "%Y-%m-%d").date()
    except ValueError:
        errors.append("Please provide a valid event date (YYYY-MM-DD).")

    return (
        {
            "title": title,
            "code": code,
            "category": category or "Technical Workshop",
            "venue": venue,
            "event_date": parsed_date,
            "event_date_str": event_date_str,
            "status": status,
            "description": description,
        },
        errors,
    )


@events_bp.route("/")
@login_required
def list_events():
    """List events with search and status filtering."""
    q = (request.args.get("q") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()

    query = Event.query
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Event.title.ilike(like),
                Event.code.ilike(like),
                Event.venue.ilike(like),
                Event.category.ilike(like),
            )
        )
    if status_filter and status_filter in Event.VALID_STATUSES:
        query = query.filter(Event.status == status_filter)

    events = query.order_by(Event.event_date.asc(), Event.id.desc()).all()

    registered_event_ids = set()
    if current_user.is_participant:
        regs = Participant.query.filter_by(
            user_id=current_user.id, status="registered"
        ).all()
        registered_event_ids = {r.event_id for r in regs}

    return render_template(
        "events.html",
        events=events,
        q=q,
        status_filter=status_filter,
        registered_event_ids=registered_event_ids,
        valid_statuses=Event.VALID_STATUSES,
    )


@events_bp.route("/new", methods=["GET", "POST"])
@roles_required("organizer")
def create_event():
    """Create a new workshop event."""
    if request.method == "POST":
        data, errors = _parse_event_form(request.form)
        if not errors and Event.query.filter_by(code=data["code"]).first():
            errors.append(f"An event with code '{data['code']}' already exists.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
            return render_template("event_form.html", event=None, form_data=data), 400

        ev = Event(
            title=data["title"],
            code=data["code"],
            category=data["category"],
            venue=data["venue"],
            event_date=data["event_date"],
            status=data["status"],
            description=data["description"],
            organizer_id=current_user.id,
        )
        db.session.add(ev)
        db.session.flush()

        log_audit(
            action_type="EVENT_CREATED",
            entity_type="event",
            entity_id=ev.id,
            new_state={
                "title": ev.title,
                "code": ev.code,
                "status": ev.status,
                "event_date": str(ev.event_date),
            },
            result="accepted",
            reason="Organizer created workshop event",
        )
        db.session.commit()
        flash(f"Event '{ev.title}' created successfully.", "success")
        return redirect(url_for("events.event_detail", event_id=ev.id))

    return render_template("event_form.html", event=None, form_data={})


@events_bp.route("/<int:event_id>")
@login_required
def event_detail(event_id: int):
    """Display detailed workshop overview, sessions, and participant status."""
    ev = db.get_or_404(Event, event_id)
    my_registration = None
    if current_user.is_participant:
        my_registration = Participant.query.filter_by(
            event_id=ev.id, email=current_user.email, status="registered"
        ).first()

    return render_template(
        "event_detail.html",
        event=ev,
        my_registration=my_registration,
    )


@events_bp.route("/<int:event_id>/edit", methods=["GET", "POST"])
@roles_required("organizer")
def edit_event(event_id: int):
    """Edit an existing workshop event."""
    ev = db.get_or_404(Event, event_id)

    if request.method == "POST":
        data, errors = _parse_event_form(request.form)
        duplicate = Event.query.filter(
            Event.code == data["code"], Event.id != ev.id
        ).first()
        if not errors and duplicate:
            errors.append(f"Another event already uses code '{data['code']}'.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
            return render_template("event_form.html", event=ev, form_data=data), 400

        prev_state = {
            "title": ev.title,
            "code": ev.code,
            "venue": ev.venue,
            "event_date": str(ev.event_date),
            "status": ev.status,
        }
        ev.title = data["title"]
        ev.code = data["code"]
        ev.category = data["category"]
        ev.venue = data["venue"]
        ev.event_date = data["event_date"]
        ev.status = data["status"]
        ev.description = data["description"]

        log_audit(
            action_type="EVENT_UPDATED",
            entity_type="event",
            entity_id=ev.id,
            previous_state=prev_state,
            new_state={
                "title": ev.title,
                "code": ev.code,
                "venue": ev.venue,
                "event_date": str(ev.event_date),
                "status": ev.status,
            },
            result="accepted",
            reason="Organizer updated workshop event",
        )
        db.session.commit()
        flash(f"Event '{ev.title}' updated successfully.", "success")
        return redirect(url_for("events.event_detail", event_id=ev.id))

    form_data = {
        "title": ev.title,
        "code": ev.code,
        "category": ev.category,
        "venue": ev.venue,
        "event_date_str": ev.event_date.strftime("%Y-%m-%d"),
        "status": ev.status,
        "description": ev.description,
    }
    return render_template("event_form.html", event=ev, form_data=form_data)


@events_bp.route("/<int:event_id>/delete", methods=["POST"])
@roles_required("organizer")
def delete_event(event_id: int):
    """Safely delete an event if it has no accepted check-ins."""
    ev = db.get_or_404(Event, event_id)
    accepted_count = sum(1 for c in ev.checkins if c.status == "accepted")
    if accepted_count > 0:
        log_audit(
            action_type="EVENT_DELETE",
            entity_type="event",
            entity_id=ev.id,
            previous_state={"code": ev.code, "accepted_checkins": accepted_count},
            result="rejected",
            reason="Cannot delete event with recorded attendance; cancel it instead",
            commit=True,
        )
        flash(
            f"Cannot delete '{ev.title}' because {accepted_count} accepted check-in(s) exist. "
            "Mark the event status as 'cancelled' instead.",
            "warning",
        )
        return redirect(url_for("events.event_detail", event_id=ev.id))

    prev_state = {"id": ev.id, "title": ev.title, "code": ev.code}
    title = ev.title
    db.session.delete(ev)
    log_audit(
        action_type="EVENT_DELETED",
        entity_type="event",
        entity_id=event_id,
        previous_state=prev_state,
        result="accepted",
        reason="Organizer deleted event with zero check-ins",
    )
    db.session.commit()
    flash(f"Event '{title}' deleted successfully.", "success")
    return redirect(url_for("events.list_events"))
