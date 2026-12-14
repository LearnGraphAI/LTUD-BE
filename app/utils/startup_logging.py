from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from redis.exceptions import RedisError

from app.extensions import db, redis_client


AUTH_SECRET_KEYS = ("SECRET_KEY", "JWT_SECRET_KEY", "OTP_HMAC_KEY")


def invalid_auth_settings(config):
    invalid = []
    for key in AUTH_SECRET_KEYS:
        value = str(config.get(key) or "")
        if len(value) < 32 or value.startswith(("REPLACE", "learngraph-")):
            invalid.append(key)
    return invalid


def log_startup_status(app, backend_url, swagger_url):
    logger = app.logger
    logger.info("Backend URL: %s", backend_url)
    logger.info("Swagger URL: %s", swagger_url)

    with app.app_context():
        try:
            db.session.execute(text("SELECT 1"))
            logger.info("Database connection: connected")
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("Database connection: unavailable")

        if not app.config.get("TESTING"):
            try:
                redis_client.client.ping()
                logger.info("Redis connection: connected")
            except (RedisError, RuntimeError):
                logger.warning("Redis connection: unavailable")

    invalid = invalid_auth_settings(app.config)
    logger.info("JWT configuration: %s", "invalid" if invalid else "configured")
    logger.info("Authentication configuration: %s", "invalid" if invalid else "configured")
    if invalid:
        logger.error("Authentication configuration missing or invalid: %s", ", ".join(invalid))

    smtp_required = ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_APP_PASSWORD", "SMTP_FROM_EMAIL")
    smtp_invalid = [key for key in smtp_required if not str(app.config.get(key) or "").strip()]
    if app.config.get("SMTP_PORT") and not (1 <= int(app.config["SMTP_PORT"]) <= 65535):
        smtp_invalid.append("SMTP_PORT")
    logger.info("SMTP configuration: %s", "invalid" if smtp_invalid else "configured")
    if smtp_invalid:
        logger.warning("SMTP configuration missing or invalid: %s", ", ".join(dict.fromkeys(smtp_invalid)))

    r2_required = ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET_NAME", "R2_ENDPOINT_URL")
    r2_missing = [key for key in r2_required if not str(app.config.get(key) or "").strip()]
    logger.info("R2 storage configuration: %s", "missing" if r2_missing else "configured")
    if r2_missing:
        logger.warning("R2 storage configuration missing: %s", ", ".join(r2_missing))
