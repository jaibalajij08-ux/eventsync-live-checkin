from urllib.parse import urlparse

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import text

from app.extensions import db
from app.models import Checkin, Event, Participant, User, WorkshopSession, utcnow
from app.utils import log_audit

auth_bp = Blueprint("auth", __name__)


def _safe_next_url(next_url: str | None) -> str | None:
    """Allow only local relative redirect targets to prevent open redirects."""
    if not next_url:
        return None
    parsed = urlparse(next_url)
    if parsed.scheme or parsed.netloc:
        return None
    if not next_url.startswith("/") or next_url.startswith("//"):
        return None
    return next_url


def role_home_url(user: User) -> str:
    """Return the primary workspace URL for the authenticated user's role."""
    if user.is_organizer:
        return url_for("dashboard.organizer_dashboard")
    if user.is_volunteer:
        return url_for("checkins.volunteer_checkin")
    return url_for("participants.participant_dashboard")


@auth_bp.route("/")
def index():
    """Public landing page with live summary counters and upcoming workshops."""
    total_events = Event.query.filter(Event.status != "cancelled").count()
    total_sessions = WorkshopSession.query.count()
    total_participants = Participant.query.filter_by(status="registered").count()
    total_checkins = Checkin.query.filter_by(status="accepted").count()
    featured_events = (
        Event.query.filter(Event.status.in_(["active", "upcoming"]))
        .order_by(Event.event_date.asc())
        .limit(4)
        .all()
    )
    return render_template(
        "index.html",
        total_events=total_events,
        total_sessions=total_sessions,
        total_participants=total_participants,
        total_checkins=total_checkins,
        featured_events=featured_events,
    )


@auth_bp.route("/health")
def health():
    """Production health check endpoint verifying database connectivity."""
    try:
        db.session.execute(text("SELECT 1"))
        return (
            jsonify(
                {
                    "status": "ok",
                    "database": "connected",
                    "timestamp": utcnow().isoformat() + "Z",
                }
            ),
            200,
        )
    except Exception as exc:
        return (
            jsonify(
                {
                    "status": "error",
                    "database": "disconnected",
                    "detail": str(exc),
                }
            ),
            503,
        )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate user with email and password."""
    if current_user.is_authenticated:
        return redirect(role_home_url(current_user))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            log_audit(
                action_type="USER_LOGIN",
                entity_type="user",
                entity_id=user.id if user else None,
                new_state={"email": email},
                result="rejected",
                reason="Invalid email or password",
                actor=user,
                commit=True,
            )
            flash("Invalid email or password. Please try again.", "danger")
            return render_template("login.html", prefill_email=email), 401

        if not user.is_active_account:
            log_audit(
                action_type="USER_LOGIN",
                entity_type="user",
                entity_id=user.id,
                new_state={"email": email},
                result="rejected",
                reason="Account disabled",
                actor=user,
                commit=True,
            )
            flash("This account is disabled. Contact an organizer.", "danger")
            return render_template("login.html", prefill_email=email), 403

        login_user(user, remember=remember)
        log_audit(
            action_type="USER_LOGIN",
            entity_type="user",
            entity_id=user.id,
            new_state={"email": user.email, "role": user.role},
            result="accepted",
            reason="User logged in successfully",
            actor=user,
            commit=True,
        )
        flash(f"Welcome back, {user.full_name}!", "success")
        next_target = _safe_next_url(request.args.get("next") or request.form.get("next"))
        return redirect(next_target or role_home_url(user))

    return render_template("login.html", prefill_email="")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Public registration creating a participant account."""
    if current_user.is_authenticated:
        return redirect(role_home_url(current_user))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        organization = (request.form.get("organization") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        errors = []
        if len(full_name) < 2 or len(full_name) > 120:
            errors.append("Full name must be between 2 and 120 characters.")
        if "@" not in email or "." not in email.split("@")[-1] or len(email) > 150:
            errors.append("Please enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors and User.query.filter_by(email=email).first():
            errors.append("An account with this email already exists.")

        if errors:
            for msg in errors:
                flash(msg, "danger")
            return (
                render_template(
                    "register.html",
                    form_data={
                        "full_name": full_name,
                        "email": email,
                        "organization": organization,
                    },
                ),
                400,
            )

        user = User(
            full_name=full_name,
            email=email,
            role=User.ROLE_PARTICIPANT,
            organization=organization or "Workshop Attendee",
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        log_audit(
            action_type="USER_REGISTERED",
            entity_type="user",
            entity_id=user.id,
            new_state={"email": user.email, "role": user.role},
            result="accepted",
            reason="Self-registration completed",
            actor=user,
        )
        db.session.commit()

        login_user(user)
        flash("Account created successfully! Browse workshops to register.", "success")
        return redirect(url_for("participants.participant_dashboard"))

    return render_template("register.html", form_data={})


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Sign out the current user."""
    user = current_user._get_current_object()
    log_audit(
        action_type="USER_LOGOUT",
        entity_type="user",
        entity_id=user.id,
        new_state={"email": user.email},
        result="accepted",
        reason="User signed out",
        actor=user,
        commit=True,
    )
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """View and update authenticated user profile and password."""
    if request.method == "POST":
        action = request.form.get("action") or "update_profile"

        if action == "update_profile":
            full_name = (request.form.get("full_name") or "").strip()
            organization = (request.form.get("organization") or "").strip()
            if len(full_name) < 2 or len(full_name) > 120:
                flash("Full name must be between 2 and 120 characters.", "danger")
                return redirect(url_for("auth.profile"))

            prev = {
                "full_name": current_user.full_name,
                "organization": current_user.organization,
            }
            current_user.full_name = full_name
            current_user.organization = organization or None

            # Sync name on linked participant records for consistency
            for reg in current_user.participant_registrations.all():
                reg.full_name = full_name

            log_audit(
                action_type="PROFILE_UPDATED",
                entity_type="user",
                entity_id=current_user.id,
                previous_state=prev,
                new_state={
                    "full_name": current_user.full_name,
                    "organization": current_user.organization,
                },
                result="accepted",
                reason="Profile details updated",
            )
            db.session.commit()
            flash("Profile updated successfully.", "success")
            return redirect(url_for("auth.profile"))

        if action == "change_password":
            current_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            confirm_pw = request.form.get("confirm_password") or ""

            if not current_user.check_password(current_pw):
                flash("Current password is incorrect.", "danger")
                return redirect(url_for("auth.profile"))
            if len(new_pw) < 8:
                flash("New password must be at least 8 characters.", "danger")
                return redirect(url_for("auth.profile"))
            if new_pw != confirm_pw:
                flash("New passwords do not match.", "danger")
                return redirect(url_for("auth.profile"))

            current_user.set_password(new_pw)
            log_audit(
                action_type="PASSWORD_CHANGED",
                entity_type="user",
                entity_id=current_user.id,
                result="accepted",
                reason="User updated account password",
            )
            db.session.commit()
            flash("Password updated successfully.", "success")
            return redirect(url_for("auth.profile"))

    return render_template("profile.html")
