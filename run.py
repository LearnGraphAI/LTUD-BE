import os

from flask import cli

from app import create_app
from app.utils.server_banner import show_server_banner
from app.utils.startup_logging import log_startup_status


app = create_app(log_startup=False)

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "5000"))
DEBUG = os.getenv("FLASK_DEBUG") == "1"

# Disable the default Flask banner
cli.show_server_banner = lambda *args, **kwargs: None

if os.getenv("WERKZEUG_RUN_MAIN") != "true":
    show_server_banner(app, HOST, PORT, DEBUG)
    local_url = f"http://127.0.0.1:{PORT}"
    swagger_path = app.config.get("SWAGGER", {}).get("specs_route", "/apidocs/")
    log_startup_status(app, local_url, f"{local_url}{swagger_path}")


if __name__ == "__main__":

    if not DEBUG or os.getenv("WERKZEUG_RUN_MAIN") == "true":
        from threading import Thread
        from app.services.scan_cleanup import cleanup_worker
        from app.services.flashcard_worker import run_worker
        Thread(target=run_worker, args=(app,), name="flashcards-worker", daemon=True).start()
        Thread(target=cleanup_worker, args=(app,), name="scan-cleanup", daemon=True).start()

    app.run(
        host=HOST,
        port=PORT,
        debug=DEBUG
    )
