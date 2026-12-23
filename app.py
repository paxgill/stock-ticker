"""Entry point: `python app.py` for local use, `gunicorn app:app` for hosting.

The code is in pgstock/.
"""
import os
import sys
import threading

from pgstock import create_app

app = create_app(start_alerts=True)


def _exit_with_parent():
    """The desktop app keeps our stdin open, so when it closes, that app is gone"""
    sys.stdin.buffer.read()
    os._exit(0)


def main():
    # Only this computer can reach it unless HOST says otherwise
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", 5000))
    if host in ("127.0.0.1", "localhost", "::1"):
        app.config["ALLOWED_HOSTS"] = app.config["ALLOWED_HOSTS"] or ["127.0.0.1", "localhost", "[::1]"]
    elif not app.config["APP_PASSWORD"]:
        app.logger.warning("HOST=%s lets other machines on the network in and no APP_PASSWORD is set", host)
    if os.environ.get("PGSTOCK_EXIT_ON_EOF"):
        threading.Thread(target=_exit_with_parent, daemon=True).start()
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
