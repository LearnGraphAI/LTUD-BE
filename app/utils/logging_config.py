import logging
import os
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from flask import g, request
from flask.logging import default_handler


request_id_var = ContextVar("request_id", default="-")


class RequestContextFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        record.module_name = record.name.rsplit(".", 1)[-1].upper()
        return True


class ConsoleFormatter(logging.Formatter):
    COLORS = {
        "DEBUG": "\033[36m", "INFO": "\033[32m", "WARNING": "\033[33m",
        "ERROR": "\033[31m", "CRITICAL": "\033[1;31m",
    }

    def __init__(self, color):
        super().__init__()
        self.color = color

    def format(self, record):
        timestamp = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        level = record.levelname
        if self.color:
            level = f"{self.COLORS.get(level, '')}{level}\033[0m"
        message = f"[{timestamp}] [{level}] [{record.module_name}] [{record.request_id}] {record.getMessage()}"
        if record.exc_info:
            message += "\n" + self.formatException(record.exc_info)
        return message


def configure_logging(app):
    development = app.testing or app.debug or os.getenv("FLASK_DEBUG") == "1"
    configured_level = app.config.get("LOG_LEVEL") or ("DEBUG" if development else "INFO")
    level = getattr(logging, str(configured_level).upper(), None)
    if not isinstance(level, int):
        level = logging.DEBUG if development else logging.INFO
        app.logger.warning("Invalid LOG_LEVEL; using environment default")

    handler = next((h for h in app.logger.handlers if getattr(h, "_shared_console_handler", False)), None)
    if handler is None:
        handler = logging.StreamHandler(sys.stderr)
        handler._shared_console_handler = True
        handler.addFilter(RequestContextFilter())
        handler.setFormatter(ConsoleFormatter(sys.stderr.isatty() and not os.getenv("NO_COLOR")))
        if default_handler in app.logger.handlers:
            app.logger.removeHandler(default_handler)
        app.logger.addHandler(handler)
    else:
        # Flask's logger is shared across app-factory instances; test runners may
        # replace and later close stderr between instances.
        handler.stream = sys.stderr
        handler.setFormatter(ConsoleFormatter(sys.stderr.isatty() and not os.getenv("NO_COLOR")))
    app.logger.setLevel(level)
    app.logger.propagate = False
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def register_request_logging(app):
    @app.before_request
    def set_request_id():
        supplied = request.headers.get("X-Request-ID", "")
        valid_id = supplied if supplied and len(supplied) <= 64 and all(
            c in "0123456789abcdefABCDEF-" for c in supplied
        ) else ""
        request_id = valid_id or str(uuid.uuid4())
        g.request_id = request_id
        g.request_id_token = request_id_var.set(request_id)

    @app.after_request
    def log_request(response):
        request_id = getattr(g, "request_id", "-")
        response.headers["X-Request-ID"] = request_id
        try:
            payload = response.get_json(silent=True) if response.is_json else None
            code = payload.get("code") if isinstance(payload, dict) else "-"
            duration = (time.perf_counter() - g.request_start) * 1000
            reason = f" reason={code}" if response.status_code >= 400 else ""
            logger = app.logger.warning if response.status_code >= 400 else app.logger.info
            logger("%s %s status=%s api_code=%s duration_ms=%.2f%s", request.method,
                   request.endpoint or request.path, response.status_code, code, duration, reason)
        finally:
            token = getattr(g, "request_id_token", None)
            if token is not None:
                request_id_var.reset(token)
        return response

    @app.before_request
    def start_request_timer():
        g.request_start = time.perf_counter()
