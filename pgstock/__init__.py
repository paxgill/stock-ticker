"""PG Stock Analysis. create_app() builds the Flask app."""
import logging
import os

from flask import Flask

from . import config


def create_app(settings: dict | None = None, start_alerts: bool = False) -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    from . import ai, database, web
    from .models import db
    from .routes import blueprints

    app = Flask("pgstock", static_folder=os.path.join(config.ROOT, "static"), static_url_path="")
    app.config.update(config.load())
    app.config.update(settings or {})
    if "SQLALCHEMY_DATABASE_URI" not in app.config:
        app.config["SQLALCHEMY_DATABASE_URI"] = config.database_url()
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        # Wait for the other worker instead of failing with "database is locked"
        app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"timeout": 20}})
    else:
        app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"pool_pre_ping": True})
    app.logger.setLevel(logging.INFO)

    db.init_app(app)
    web.register(app)
    ai.set_cache_backend(database.cache_get, database.cache_set)
    for bp in blueprints:
        app.register_blueprint(bp)
    with app.app_context():
        database.init_schema()
    if start_alerts:
        from .alerts import start_engine
        start_engine(app)
    return app
