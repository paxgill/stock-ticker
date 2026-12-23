"""Schema upkeep, upserts, leases, preferences and the JSON cache table"""
import json
import os
import secrets
from datetime import timedelta

from sqlalchemy import or_, update
from sqlalchemy.dialects import postgresql, sqlite

from .models import FMPCache, Lease, Preference, db, utcnow

# Columns added after the first deploy: (table, column, type). They get added at
# startup if missing. New ones have to be nullable so old rows still work.
SCHEMA_MIGRATIONS = [
    ("analysis_profiles", "preset_key", "VARCHAR(40)"),
    ("watchlist", "tags", "VARCHAR(255)"),
]


def init_schema():
    """Creates what's missing. Two workers can start at once, so losing the race is fine."""
    try:
        db.create_all()
    except Exception:
        db.session.rollback()
        db.create_all()
    for table, column, ddl in SCHEMA_MIGRATIONS:
        if column in {c["name"] for c in db.inspect(db.engine).get_columns(table)}:
            continue
        try:
            db.session.execute(db.text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            db.session.commit()
        except Exception:
            db.session.rollback()
    FMPCache.query.filter(FMPCache.cached_at < utcnow() - timedelta(days=30)).delete()
    db.session.commit()


def upsert(model, rows: list, keys: list):
    """INSERT ... ON CONFLICT UPDATE, so two workers can write the same row"""
    if not rows:
        return
    dialect = postgresql if db.engine.dialect.name == "postgresql" else sqlite
    changed = [c for c in rows[0] if c not in keys]
    size = 900 // len(rows[0])           # SQLite allows a limited number of values per statement
    for i in range(0, len(rows), size):
        stmt = dialect.insert(model).values(rows[i:i + size])
        db.session.execute(stmt.on_conflict_do_update(
            index_elements=keys, set_={c: stmt.excluded[c] for c in changed}))
    db.session.commit()


# Preferences
def get_pref(key, default=None):
    row = Preference.query.filter_by(key=key).first()
    return row.value if row else default


def set_prefs(values: dict):
    upsert(Preference, [{"key": k, "value": str(v)} for k, v in values.items()], ["key"])


def refresh_interval() -> int:
    """Seconds between refreshes, from the settings page"""
    try:
        return max(30, int(float(get_pref("interval", "300"))))
    except (TypeError, ValueError, OverflowError):
        return 300


# JSON cache, used for fundamentals, news, earnings dates and AI text
def cache_get(symbol: str, endpoint: str, ttl_hours: float = 24):
    row = FMPCache.query.filter_by(symbol=symbol, endpoint=endpoint).first()
    if row is None or not row.data or not row.cached_at:
        return None
    if utcnow() - row.cached_at > timedelta(hours=ttl_hours):
        return None
    try:
        return json.loads(row.data)
    except ValueError:
        return None


def cache_set(symbol: str, endpoint: str, data):
    upsert(FMPCache, [{"symbol": symbol, "endpoint": endpoint, "data": json.dumps(data),
                       "cached_at": utcnow()}], ["symbol", "endpoint"])


# Leases
_TOKEN = secrets.token_hex(6)


def process_id() -> str:
    """Different in every worker, including after a fork"""
    return f"{os.getpid()}-{_TOKEN}"


def take_lease(name: str, seconds: float, renew: bool = True) -> bool:
    """True if this process now holds the lease.

    With renew=False a live lease blocks its own holder too, which makes it a
    once-per-period guard.
    """
    now, me = utcnow(), process_id()
    until = now + timedelta(seconds=seconds)
    free = Lease.expires_at <= now
    if renew:
        free = or_(free, Lease.owner == me)
    got = db.session.execute(update(Lease).where(Lease.name == name, free)
                             .values(owner=me, expires_at=until)
                             .execution_options(synchronize_session=False)).rowcount
    if not got:
        dialect = postgresql if db.engine.dialect.name == "postgresql" else sqlite
        got = db.session.execute(dialect.insert(Lease).values(
            name=name, owner=me, expires_at=until).on_conflict_do_nothing()).rowcount
    db.session.commit()
    return bool(got and got > 0)


def drop_expired_leases():
    Lease.query.filter(Lease.expires_at < utcnow() - timedelta(days=1)).delete()
    db.session.commit()
