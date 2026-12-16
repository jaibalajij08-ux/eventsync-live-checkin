from datetime import datetime, timezone
from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Index, UniqueConstraint
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


def utcnow() -> datetime:
    """Return current UTC time as a naive datetime for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    """Application user supporting Organizer, Participant, and Volunteer roles."""

    __tablename__ = "users"

    ROLE_ORGANIZER = "organizer"
    ROLE_PARTICIPANT = "participant"
    ROLE_VOLUNTEER = "volunteer"
    VALID_ROLES = (ROLE_ORGANIZER, ROLE_PARTICIPANT, ROLE_VOLUNTEER)

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(32), nullable=False, default=ROLE_PARTICIPANT, index=True)
    organization = db.Column(db.String(120), nullable=True)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    organized_events = db.relationship(
        "Event", back_populates="organizer", lazy="dynamic"
    )
    participant_registrations = db.relationship(
        "Participant", back_populates="user", lazy="dynamic"
    )
    performed_checkins = db.relationship(
        "Checkin", back_populates="checker", lazy="dynamic"
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_active(self) -> bool:
        return self.is_active_account

    @property
    def is_organizer(self) -> bool:
        return self.role == self.ROLE_ORGANIZER

    @property
    def is_volunteer(self) -> bool:
        return self.role == self.ROLE_VOLUNTEER

    @property
    def is_participant(self) -> bool:
        return self.role == self.ROLE_PARTICIPANT

    def __repr__(self) -> str:
        return f"<User {self.email} ({self.role})>"


class Event(db.Model):
    """Workshop event managed by an organizer."""

    __tablename__ = "events"

    VALID_STATUSES = ("upcoming", "active", "completed", "cancelled")

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False, index=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    category = db.Column(db.String(80), nullable=False, default="Technical Workshop")
    description = db.Column(db.Text, nullable=False)
    venue = db.Column(db.String(160), nullable=False)
    event_date = db.Column(db.Date, nullable=False, index=True)
    status = db.Column(db.String(32), nullable=False, default="active", index=True)
    organizer_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    organizer = db.relationship("User", back_populates="organized_events")
    sessions = db.relationship(
        "WorkshopSession",
        back_populates="event",
        cascade="all, delete-orphan",
        order_by="WorkshopSession.start_time",
    )
    participants = db.relationship(
        "Participant",
        back_populates="event",
        cascade="all, delete-orphan",
        order_by="Participant.registered_at.desc()",
    )
    checkins = db.relationship(
        "Checkin", back_populates="event", cascade="all, delete-orphan"
    )

    @property
    def total_capacity(self) -> int:
        return sum(s.capacity for s in self.sessions)

    @property
    def active_registrations_count(self) -> int:
        return sum(1 for p in self.participants if p.status == "registered")

    @property
    def total_checkins_count(self) -> int:
        return sum(1 for c in self.checkins if c.status == "accepted")

    def __repr__(self) -> str:
        return f"<Event {self.code}: {self.title}>"


class WorkshopSession(db.Model):
    """Individual workshop session belonging to an event."""

    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("event_id", "title", name="uq_session_event_title"),
        CheckConstraint("capacity > 0", name="ck_session_positive_capacity"),
        CheckConstraint("end_time > start_time", name="ck_session_valid_time_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(
        db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = db.Column(db.String(160), nullable=False)
    speaker = db.Column(db.String(120), nullable=True)
    room = db.Column(db.String(80), nullable=True)
    start_time = db.Column(db.DateTime, nullable=False, index=True)
    end_time = db.Column(db.DateTime, nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    is_checkin_open = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    event = db.relationship("Event", back_populates="sessions")
    checkins = db.relationship(
        "Checkin", back_populates="session", cascade="all, delete-orphan"
    )
    tokens = db.relationship(
        "CheckinToken", back_populates="session", cascade="all, delete-orphan"
    )

    @property
    def accepted_count(self) -> int:
        return sum(1 for c in self.checkins if c.status == "accepted")

    @property
    def available_seats(self) -> int:
        return max(self.capacity - self.accepted_count, 0)

    @property
    def occupancy_percent(self) -> float:
        if self.capacity <= 0:
            return 0.0
        return round((self.accepted_count / self.capacity) * 100, 1)

    def __repr__(self) -> str:
        return f"<WorkshopSession {self.title} (cap={self.capacity})>"


class Participant(db.Model):
    """Participant registration record for an event with unique participant code."""

    __tablename__ = "participants"
    __table_args__ = (
        UniqueConstraint("event_id", "email", name="uq_participant_event_email"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event_id = db.Column(
        db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    participant_code = db.Column(db.String(24), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), nullable=False, index=True)
    department = db.Column(db.String(100), nullable=True)
    status = db.Column(db.String(32), nullable=False, default="registered", index=True)
    registered_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="participant_registrations")
    event = db.relationship("Event", back_populates="participants")
    checkins = db.relationship(
        "Checkin", back_populates="participant", cascade="all, delete-orphan"
    )
    tokens = db.relationship(
        "CheckinToken", back_populates="participant", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Participant {self.participant_code}: {self.email}>"


class CheckinToken(db.Model):
    """Short-lived, single-use check-in token stored securely as SHA-256 hash."""

    __tablename__ = "checkin_tokens"
    __table_args__ = (
        Index("ix_token_participant_session", "participant_id", "session_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    participant_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_id = db.Column(
        db.Integer,
        db.ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    token_hint = db.Column(db.String(16), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    used_at = db.Column(db.DateTime, nullable=True)
    revoked_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    participant = db.relationship("Participant", back_populates="tokens")
    session = db.relationship("WorkshopSession", back_populates="tokens")

    @property
    def is_expired(self) -> bool:
        return utcnow() >= self.expires_at

    @property
    def is_usable(self) -> bool:
        return self.used_at is None and self.revoked_at is None and not self.is_expired

    def __repr__(self) -> str:
        return f"<CheckinToken {self.token_hint}***>"


class Checkin(db.Model):
    """Accepted session attendance record with DB-level duplicate protection."""

    __tablename__ = "checkins"
    __table_args__ = (
        UniqueConstraint(
            "participant_id", "session_id", name="uq_checkin_participant_session"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(
        db.Integer, db.ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id = db.Column(
        db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    participant_id = db.Column(
        db.Integer,
        db.ForeignKey("participants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    checked_in_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    token_id = db.Column(
        db.Integer, db.ForeignKey("checkin_tokens.id", ondelete="SET NULL"), nullable=True
    )
    status = db.Column(db.String(32), nullable=False, default="accepted", index=True)
    notes = db.Column(db.String(255), nullable=True)
    checked_in_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    event = db.relationship("Event", back_populates="checkins")
    session = db.relationship("WorkshopSession", back_populates="checkins")
    participant = db.relationship("Participant", back_populates="checkins")
    checker = db.relationship("User", back_populates="performed_checkins")
    token = db.relationship("CheckinToken")

    def __repr__(self) -> str:
        return f"<Checkin p={self.participant_id} s={self.session_id} {self.status}>"


class AuditEntry(db.Model):
    """Immutable audit trail for state-changing actions and check-in decisions."""

    __tablename__ = "audit_entries"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_email = db.Column(db.String(150), nullable=False)
    actor_role = db.Column(db.String(32), nullable=False)
    action_type = db.Column(db.String(64), nullable=False, index=True)
    entity_type = db.Column(db.String(64), nullable=False)
    entity_id = db.Column(db.Integer, nullable=True)
    previous_state = db.Column(db.Text, nullable=True)
    new_state = db.Column(db.Text, nullable=True)
    result = db.Column(db.String(32), nullable=False, index=True)
    reason = db.Column(db.String(255), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    actor = db.relationship("User")

    def __repr__(self) -> str:
        return f"<AuditEntry {self.action_type} {self.result}>"
