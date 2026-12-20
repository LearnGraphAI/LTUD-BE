from flask import Flask
from datetime import timedelta

from config import Config
from app.extensions import db, migrate, jwt, swagger, redis_client
from app.utils.response import error_response
from app.utils.logging_config import configure_logging, register_request_logging


def create_app(config_override=None, log_startup=True):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_override:
        app.config.update(config_override)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql"):
        options = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
        connect_args = dict(options.get("connect_args") or {})
        connect_args["options"] = f"{connect_args.get('options', '')} -c timezone=UTC".strip()
        options["connect_args"] = connect_args
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = options
    else:
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {}
    configure_logging(app)
    register_request_logging(app)
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(seconds=app.config["JWT_ACCESS_TOKEN_EXPIRES_SECONDS"])
    app.config["JWT_REFRESH_TOKEN_EXPIRES"] = timedelta(seconds=app.config["JWT_REFRESH_TOKEN_EXPIRES_SECONDS"])

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    redis_client.init_app(app)
    swagger.init_app(app)

    from app import models
    from app.routes.health_routes import health_bp
    from app.routes.user_routes import user_bp
    from app.routes.auth_routes import auth_bp
    from app.routes.ai_routes import ai_bp
    from app.routes.subject_routes import subject_bp
    from app.routes.graph_routes import graph_bp
    from app.routes.diagnostic_routes import diagnostic_bp
    from app.routes.study_routes import study_bp
    from app.routes.tutor_routes import tutor_bp
    from app.routes.flashcard_routes import flashcard_bp
    from app.routes.analytics_routes import analytics_bp
    from app.routes.home_routes import home_bp
    from app.models.auth import AuthSession
    from app.models.user import User
    from flask_jwt_extended import get_jwt_identity
    from werkzeug.exceptions import HTTPException
    from sqlalchemy.exc import SQLAlchemyError

    @jwt.token_in_blocklist_loader
    def session_revoked(_header, claims):
        sid = claims.get("sid")
        session = db.session.get(AuthSession, sid) if sid else None
        user = db.session.get(User, claims.get("sub")) if session else None
        from app.utils.datetime_utils import utc_now
        return not session or not user or user.auth_provider != "EMAIL" or not user.email_verified_at or session.revoked_at is not None or session.expires_at <= utc_now() or session.user_id != user.id or session.auth_version != user.auth_version or claims.get("av") != user.auth_version

    @jwt.unauthorized_loader
    def missing_token(_reason):
        return error_response("Authorization required", "UNAUTHORIZED", 401)

    @jwt.invalid_token_loader
    def invalid_token(_reason):
        return error_response("Invalid token", "UNAUTHORIZED", 401)

    @jwt.expired_token_loader
    def expired_token(_header, _claims):
        return error_response("Token expired", "TOKEN_EXPIRED", 401)

    @jwt.revoked_token_loader
    def revoked_token(_header, _claims):
        return error_response("Token revoked", "TOKEN_REVOKED", 401)

    @jwt.needs_fresh_token_loader
    def fresh_token(_header, _claims):
        return error_response("Authorization required", "UNAUTHORIZED", 401)

    @app.errorhandler(HTTPException)
    def http_error(exc):
        response, status = error_response(exc.description if exc.code < 500 else "Request failed", "INVALID_REQUEST" if exc.code < 500 else "INTERNAL_ERROR", exc.code)
        for header in ("Allow", "Retry-After", "WWW-Authenticate"):
            if header in exc.get_response().headers:
                response.headers[header] = exc.get_response().headers[header]
        return response, status

    @app.errorhandler(SQLAlchemyError)
    def db_error(_exc):
        db.session.rollback()
        return error_response("Database unavailable", "DATABASE_UNAVAILABLE", 503)

    @app.errorhandler(Exception)
    def internal_error(exc):
        app.logger.exception("Unhandled request error")
        db.session.rollback()
        return error_response("Internal server error", "INTERNAL_ERROR", 500)

    app.register_blueprint(health_bp, url_prefix="/api/v1")
    app.register_blueprint(user_bp, url_prefix="/api/v1")
    app.register_blueprint(auth_bp, url_prefix="/api/v1")
    app.register_blueprint(ai_bp, url_prefix="/api/v1")
    app.register_blueprint(subject_bp, url_prefix="/api/v1")
    app.register_blueprint(graph_bp, url_prefix="/api/v1")
    app.register_blueprint(diagnostic_bp, url_prefix="/api/v1")
    app.register_blueprint(study_bp, url_prefix="/api/v1")
    app.register_blueprint(tutor_bp, url_prefix="/api/v1")
    app.register_blueprint(flashcard_bp, url_prefix="/api/v1")
    app.register_blueprint(analytics_bp, url_prefix="/api/v1")
    app.register_blueprint(home_bp, url_prefix="/api/v1")

    from app.utils.startup_logging import log_startup_status
    host = app.config.get("HOST", "127.0.0.1")
    port = app.config.get("PORT", 5000)
    swagger_path = app.config.get("SWAGGER", {}).get("specs_route", "/apidocs/")
    if log_startup:
        log_startup_status(app, f"http://{host}:{port}", f"http://{host}:{port}{swagger_path}")

    @app.cli.command("auth-cleanup")
    def auth_cleanup():
        """Remove expired authentication records and pending credentials."""
        from app.models.auth import OtpChallenge, PasswordResetGrant, AuthRateLimit
        from app.utils.datetime_utils import utc_now
        from sqlalchemy import delete, select
        cutoff = utc_now()
        db.session.execute(delete(PasswordResetGrant).where(PasswordResetGrant.expires_at < cutoff))
        db.session.execute(delete(OtpChallenge).where(OtpChallenge.expires_at < cutoff,
            ~OtpChallenge.challenge_id.in_(select(PasswordResetGrant.challenge_id))))
        db.session.execute(delete(AuthSession).where(AuthSession.expires_at < cutoff))
        db.session.execute(delete(AuthRateLimit).where(AuthRateLimit.expires_at < cutoff))
        db.session.commit()

    @app.cli.command("flashcards-worker")
    def flashcards_worker():
        """Process committed graph nodes and recover expired generation leases."""
        from app.services.flashcard_worker import run_worker
        run_worker(app)

    @app.cli.command("scans-cleanup")
    def scans_cleanup():
        """Remove expired drafts and retry pending storage deletions."""
        from app.services.scan_cleanup import cleanup_scans
        cleanup_scans(app.config)

    @app.cli.command("scans-cleanup-worker")
    def scans_cleanup_worker():
        """Clean up expired scans daily at 00:00 Vietnam time (UTC+7)."""
        from app.services.scan_cleanup import cleanup_worker
        cleanup_worker(app)

    return app
