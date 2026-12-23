"""Database connection. SQLite locally; set DATABASE_URL to use PostgreSQL in deployment."""
import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

_engine = None
_SessionLocal = None


def default_url() -> str:
    return os.getenv("DATABASE_URL") or f"sqlite:///{Path(__file__).parent.parent / 'data' / 'site.db'}"


def normalize_database_url(url: str) -> str:
    """Use psycopg 3 for PostgreSQL URLs, including Neon-provided URLs."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def configure(url: str | None = None) -> Engine:
    """Configure the database connection; run Alembic migrations separately."""
    global _engine, _SessionLocal
    url = normalize_database_url(url or default_url())
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool  # one shared in-memory database (used by tests)
        else:
            Path(url.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)
    elif url.startswith("postgresql+pg8000://"):
        kwargs["poolclass"] = NullPool
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(url, pool_pre_ping=True, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _pragmas(dbapi_connection, _record):
            cur = dbapi_connection.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

    _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def session():
    if _SessionLocal is None:
        configure()
    return _SessionLocal()
