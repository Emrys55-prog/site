"""Database connection. SQLite by default; set DATABASE_URL to use MySQL later.

On Azure App Service (Linux) only the /home folder survives restarts, so set
DATABASE_URL=sqlite:////home/data/site.db there.
"""
import os
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base

_engine = None
_SessionLocal = None

# Columns added after the first release. An existing database gets them automatically.
# (Before you go live, switch to proper Alembic migrations for bigger changes.)
UPGRADES = [
    ("payments", "reason", "VARCHAR(80)"),
    ("payments", "source", "VARCHAR(10) DEFAULT 'site'"),
]


def _upgrade(engine) -> None:
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    with engine.begin() as conn:
        for table, column, ddl in UPGRADES:
            if table in tables and column not in {c["name"] for c in inspector.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def default_url() -> str:
    return os.getenv("DATABASE_URL") or f"sqlite:///{Path(__file__).parent.parent / 'data' / 'site.db'}"


def configure(url: str | None = None) -> None:
    """(Re)create the engine and make sure the tables exist."""
    global _engine, _SessionLocal
    url = url or default_url()
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool  # one shared in-memory database (used by tests)
        else:
            Path(url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _pragmas(dbapi_connection, _record):
            cur = dbapi_connection.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    Base.metadata.create_all(_engine)
    _upgrade(_engine)


def session():
    if _SessionLocal is None:
        configure()
    return _SessionLocal()
