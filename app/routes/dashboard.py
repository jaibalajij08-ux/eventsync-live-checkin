from flask import Blueprint, jsonify, render_template, request
from sqlalchemy import func

from app.extensions import db
from app.models import Checkin, Event, Participant, WorkshopSession, utcnow
from app.utils import roles_required

dashboard_bp = Blueprint("dashboard", __name__)


def build_live_stats(event_id: int | None = None) -> dict:
    """Compute real-time workshop attendance statistics."""
    events_query = Event.query.filter(Event.status != "cancelled")
    sessions_query = WorkshopSession.query.join(Event).filter(Event.status != "cancelled")
    participants_query = Participant.query.join(Event).filter(
        Event.status != "cancelled", Participant.status == "registered"
    )
    checkins_query = Checkin.query.join(Event).filter(
        Event.status != "cancelled", Checkin.status == "accepted"
    )

    if event_id:
        events_query = events_query.filter(Event.id == event_id)
        sessions_query = sessions_query.filter(WorkshopSession.event_id == event_id)
        participants_query = participants_query.filter(Participant.event_id == event_id)
        checkins_query = checkins_query.filter(Checkin.event_id == event_id)

    total_events = events_query.count()
    registered_participants = participants_query.count()
    attendance_count = checkins_query.count()

    sessions = sessions_query.order_by(WorkshopSession.start_time.asc()).all()
    total_capacity = sum(s.capacity for s in sessions)
    available_seats = max(total_capacity - attendance_count, 0)
    attendance_percentage = (
        round((attendance_count / total_capacity) * 100, 1) if total_capacity > 0 else 0.0
    )

    # Query accepted counts per session cleanly
    counts_by_session = dict(
        db.session.query(Checkin.session_id, func.count(Checkin.id))
        .filter(Checkin.status == "accepted")
        .group_by(Checkin.session_id)
        .all()
    )

    session_stats = []
    for s in sessions:
        accepted = counts_by_session.get(s.id, 0)
        avail = max(s.capacity - accepted, 0)
        pct = round((accepted / s.capacity) * 100, 1) if s.capacity > 0 else 0.0
        session_stats.append(
            {
                "id": s.id,
                "event_id": s.event_id,
                "event_title": s.event.title,
                "title": s.title,
                "room": s.room,
                "speaker": s.speaker,
                "start_time": s.start_time.strftime("%b %d, %H:%M"),
                "capacity": s.capacity,
                "accepted": accepted,
                "available_seats": avail,
                "percentage": pct,
                "is_checkin_open": s.is_checkin_open,
            }
        )

    recent_checkins_rows = (
        checkins_query.order_by(Checkin.checked_in_at.desc()).limit(10).all()
    )
    recent_checkins = [
        {
            "id": c.id,
            "participant_name": c.participant.full_name,
            "participant_code": c.participant.participant_code,
            "event_title": c.event.title,
            "session_title": c.session.title,
            "checker_name": c.checker.full_name if c.checker else "Volunteer",
            "checked_in_at": c.checked_in_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
            "status": c.status,
        }
        for c in recent_checkins_rows
    ]

    return {
        "total_events": total_events,
        "registered_participants": registered_participants,
        "attendance_count": attendance_count,
        "total_capacity": total_capacity,
        "available_seats": available_seats,
        "attendance_percentage": attendance_percentage,
        "session_stats": session_stats,
        "recent_checkins": recent_checkins,
        "last_updated": utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
    }


@dashboard_bp.route("/dashboard")
@roles_required("organizer")
def organizer_dashboard():
    """Live organizer dashboard with real-time polling widgets."""
    selected_event_id = request.args.get("event_id", type=int)
    events = Event.query.order_by(Event.event_date.asc()).all()
    stats = build_live_stats(event_id=selected_event_id)
    return render_template(
        "dashboard.html",
        stats=stats,
        events=events,
        selected_event_id=selected_event_id,
    )


@dashboard_bp.route("/api/dashboard/stats")
@roles_required("organizer", "volunteer")
def api_dashboard_stats():
    """JSON polling endpoint for live attendance counters and recent check-ins."""
    event_id = request.args.get("event_id", type=int)
    return jsonify(build_live_stats(event_id=event_id)), 200
