"""Shared setup. Yahoo is always the fake one and every test gets its own empty database."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

# Before anything imports the app, so nothing can open data/terminal.db
_tmp = tempfile.mkdtemp(prefix="pgstock-tests-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "import.db")
os.environ["DISABLE_ALERT_ENGINE"] = "1"
for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "FMP_API_KEY", "FINNHUB_API_KEY", "SEC_USER_AGENT",
             "APP_PASSWORD", "ALLOWED_HOSTS", "HOST", "PGSTOCK_DATA_DIR"):
    os.environ.pop(name, None)

import fake_yahoo  # noqa: E402
import pytest  # noqa: E402

fake_yahoo.install()

from pgstock import create_app, market  # noqa: E402
from pgstock.models import db  # noqa: E402

REAL_DB = os.path.join(os.path.dirname(HERE), "data", "terminal.db")


@pytest.fixture(autouse=True)
def fresh_yahoo():
    fake_yahoo.set_mode("ok")
    fake_yahoo.state["requests"].clear()
    market.reset()


@pytest.fixture(autouse=True, scope="session")
def real_database_untouched():
    before = os.stat(REAL_DB) if os.path.exists(REAL_DB) else None
    yield
    after = os.stat(REAL_DB) if os.path.exists(REAL_DB) else None
    assert (before is None) == (after is None), "a test created data/terminal.db"
    if before:
        assert (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size), "a test wrote to data/terminal.db"


@pytest.fixture
def make_app(tmp_path):
    made = []

    def make(**settings):
        app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}", **settings})
        made.append(app)
        return app
    yield make
    for app in made:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


@pytest.fixture
def app(make_app):
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def ctx(app):
    with app.app_context():
        yield app
