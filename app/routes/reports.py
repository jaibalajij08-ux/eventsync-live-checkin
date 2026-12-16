import csv
import io

from flask import Blueprint, Response, render_template, request
from sqlalchemy import or_

from app.models import AuditEntry, Checkin, Event, Participant, WorkshopSession
from app.utils import roles_required

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/reports")
@roles_required("organizer")
def attendance_reports():
    """Organizer attendance reports with event/session filtering and CSV export."""
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)

    events = Event.query.order_by(Event.event_date.asc()).all()
    sessions = WorkshopSession.query.order_by(WorkshopSession.start_time.asc()).all()

    checkins_query = Checkin.query.join(Participant).join(WorkshopSession).join(Event)
    if event_id:
        checkins_query = checkins_query.filter(Checkin.event_id == event_id)
    if session_id:
        checkins_query = checkins_query.filter(Checkin.session_id == session_id)

    checkins = checkins_query.order_by(Checkin.checked_in_at.desc()).all()

    summary_sessions = WorkshopSession.query
    if event_id:
        summary_sessions = summary_sessions.filter(WorkshopSession.event_id == event_id)
    if session_id:
        summary_sessions = summary_sessions.filter(WorkshopSession.id == session_id)
    summary_sessions = summary_sessions.order_by(WorkshopSession.start_time.asc()).all()

    return render_template(
        "reports.html",
        events=events,
        sessions=sessions,
        summary_sessions=summary_sessions,
        checkins=checkins,
        selected_event_id=event_id,
        selected_session_id=session_id,
    )


@reports_bp.route("/reports/export.csv")
@roles_required("organizer")
def export_attendance_csv():
    """Export filtered attendance records as downloadable CSV."""
    event_id = request.args.get("event_id", type=int)
    session_id = request.args.get("session_id", type=int)

    query = Checkin.query.join(Participant).join(WorkshopSession).join(Event)
    if event_id:
        query = query.filter(Checkin.event_id == event_id)
    if session_id:
        query = query.filter(Checkin.session_id == session_id)
    rows = query.order_by(Checkin.checked_in_at.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Check-In ID",
            "Event Code",
            "Event Title",
            "Session Title",
            "Participant Code",
            "Participant Name",
            "Participant Email",
            "Department",
            "Checked In By",
            "Status",
            "Checked In At (UTC)",
        ]
    )
    for c in rows:
        writer.writerow(
            [
                c.id,
                c.event.code,
                c.event.title,
                c.session.title,
                c.participant.participant_code,
                c.participant.full_name,
                c.participant.email,
                c.participant.department or "",
                c.checker.full_name if c.checker else "",
                c.status,
                c.checked_in_at.strftime("%Y-%m-%d %H:%M:%S"),
            ]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=eventsync_attendance_report.csv"},
    )


@reports_bp.route("/audit")
@roles_required("organizer")
def audit_history():
    """View immutable audit log history with action/result filters."""
    result_filter = (request.args.get("result") or "").strip().lower()
    action_filter = (request.args.get("action") or "").strip().upper()
    q = (request.args.get("q") or "").strip()

    query = AuditEntry.query
    if result_filter in ("accepted", "rejected"):
        query = query.filter(AuditEntry.result == result_filter)
    if action_filter:
        query = query.filter(AuditEntry.action_type == action_filter)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                AuditEntry.actor_email.ilike(like),
                AuditEntry.action_type.ilike(like),
                AuditEntry.reason.ilike(like),
                AuditEntry.new_state.ilike(like),
            )
        )

    entries = query.order_by(AuditEntry.created_at.desc(), AuditEntry.id.desc()).limit(200).all()
    action_types = [
        row[0]
        for row in AuditEntry.query.with_entities(AuditEntry.action_type)
        .distinct()
        .order_by(AuditEntry.action_type.asc())
        .all()
    ]
    return render_template(
        "audit.html",
        entries=entries,
        action_types=action_types,
        result_filter=result_filter,
        action_filter=action_filter,
        q=q,
    )
