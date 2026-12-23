"""Settings, all read from environment variables. None are required."""
import os

VERSION = "3.0.0"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url:
        # Hosts give postgres:// or postgresql://. Name the driver, because SQLAlchemy 2.1
        # looks for a different one by default.
        for start in ("postgres://", "postgresql://"):
            if url.startswith(start):
                return "postgresql+psycopg2://" + url[len(start):]
        return url
    data_dir = os.environ.get("PGSTOCK_DATA_DIR") or os.path.join(ROOT, "data")
    os.makedirs(data_dir, exist_ok=True)
    return "sqlite:///" + os.path.join(data_dir, "terminal.db")


def load() -> dict:
    env = os.environ.get
    hosts = [h.strip() for h in env("ALLOWED_HOSTS", "").split(",") if h.strip()]
    return {
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "MAX_CONTENT_LENGTH": 20 * 1024 * 1024,
        "APP_PASSWORD": env("APP_PASSWORD", ""),
        "ALLOWED_HOSTS": hosts,
        "FMP_API_KEY": env("FMP_API_KEY", ""),
        "FINNHUB_API_KEY": env("FINNHUB_API_KEY", ""),
        "SEC_USER_AGENT": env("SEC_USER_AGENT", ""),
        "DISABLE_ALERT_ENGINE": bool(env("DISABLE_ALERT_ENGINE")),
    }
