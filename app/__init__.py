import os

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError

load_dotenv()

from config import CONFIG_MAP
from app.extensions import csrf, db, login_manager
from app.models import User
from app.seed import seed_database_if_empty


@login_manager.user_loader
def load_user(user_id: str):
    """Load authenticated user by primary key for Flask-Login."""
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


def create_app(
    config_name: str | None = None, config_overrides: dict | None = None
) -> Flask:
    """Application factory creating and configuring the EventSync Flask app."""
    env_name = config_name or os.environ.get("FLASK_ENV", "development").lower()
    cfg_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(cfg_cls())
    if config_overrides:
        app.config.update(config_overrides)

    if env_name == "production" and hasattr(cfg_cls, "validate"):
        cfg_cls.validate()

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from app.routes.auth import auth_bp
    from app.routes.checkins import checkins_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.events import events_bp
    from app.routes.participants import participants_bp
    from app.routes.reports import reports_bp
    from app.routes.sessions import sessions_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(sessions_bp)
    app.register_blueprint(participants_bp)
    app.register_blueprint(checkins_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(reports_bp)

    _register_error_handlers(app)
    _register_security_headers(app)

    with app.app_context():
        db.create_all()
        if app.config.get("AUTO_SEED", True):
            seed_database_if_empty()

    return app


def _register_error_handlers(app: Flask) -> None:
    """Register clean HTML/JSON error pages for 400, 403, 404, 500, and CSRF."""

    @app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "CSRF validation failed."}), 400
        return (
            render_template(
                "errors/error.html",
                code=400,
                title="Security Token Expired",
                message="Your form session expired or lacked a valid CSRF token. Please refresh and try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(_err):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        return (
            render_template(
                "errors/error.html",
                code=403,
                title="Access Denied",
                message="Your current account role does not have permission to view this page.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_err):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Not found"}), 404
        return (
            render_template(
                "errors/error.html",
                code=404,
                title="Page Not Found",
                message="The requested workshop page or record could not be located.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(_err):
        db.session.rollback()
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Internal server error"}), 500
        return (
            render_template(
                "errors/error.html",
                code=500,
                title="Unexpected Server Error",
                message="Something went wrong while processing your request. Please try again.",
            ),
            500,
        )


def _register_security_headers(app: Flask) -> None:
    """Attach baseline HTTP security headers to responses."""

    @app.after_request
    def add_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response


_lazy_app: Flask | None = None


def __getattr__(name: str):
    """Support `gunicorn app:app` alongside `gunicorn run:app` without eager init during tests."""
    global _lazy_app
    if name == "app":
        if _lazy_app is None:
            _lazy_app = create_app()
        return _lazy_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
