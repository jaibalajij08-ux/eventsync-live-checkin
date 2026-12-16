import hashlib
import json
import secrets
from functools import wraps

from flask import abort, request
from flask_login import current_user, login_required

from app.extensions import db
from app.models import AuditEntry, Participant

TOKEN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def roles_required(*allowed_roles: str):
    """Restrict route access to authenticated users with one of the allowed roles."""

    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role not in allowed_roles:
                log_audit(
                    action_type="UNAUTHORIZED_ACCESS",
                    entity_type="route",
                    entity_id=None,
                    previous_state=None,
                    new_state={"path": request.path, "required_roles": list(allowed_roles)},
                    result="rejected",
                    reason=f"Role '{current_user.role}' lacks permission for {request.path}",
                )
                db.session.commit()
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def generate_participant_code() -> str:
    """Generate a unique human-readable participant registration code."""
    while True:
        suffix = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(6))
        code = f"EVT-{suffix[:3]}-{suffix[3:]}"
        if not Participant.query.filter_by(participant_code=code).first():
            return code


def generate_raw_checkin_token() -> str:
    """Generate a cryptographically random short-lived check-in token."""
    chars = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(12))
    return f"EVS-{chars[:4]}-{chars[4:8]}-{chars[8:]}"


def normalize_token(raw_token: str) -> str:
    """Normalize user-entered token by stripping whitespace and uppercasing."""
    return (raw_token or "").strip().upper()


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a normalized check-in token."""
    normalized = normalize_token(raw_token)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def serialize_state(state_obj) -> str | None:
    """Convert a dict/list state snapshot into compact JSON for audit storage."""
    if state_obj is None:
        return None
    return json.dumps(state_obj, default=str, ensure_ascii=False)


def log_audit(
    *,
    action_type: str,
    entity_type: str,
    entity_id: int | None = None,
    previous_state=None,
    new_state=None,
    result: str = "accepted",
    reason: str | None = None,
    actor=None,
    commit: bool = False,
) -> AuditEntry:
    """Create an AuditEntry record in the current database session."""
    if actor is None and getattr(current_user, "is_authenticated", False):
        actor = current_user

    actor_id = actor.id if actor is not None else None
    actor_email = actor.email if actor is not None else "system@eventsync.local"
    actor_role = actor.role if actor is not None else "system"
    ip_addr = request.remote_addr if request else None

    entry = AuditEntry(
        actor_id=actor_id,
        actor_email=actor_email,
        actor_role=actor_role,
        action_type=action_type,
        entity_type=entity_type,
        entity_id=entity_id,
        previous_state=serialize_state(previous_state),
        new_state=serialize_state(new_state),
        result=result,
        reason=reason,
        ip_address=ip_addr,
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry
