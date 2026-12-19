import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.models import Base
from app.main import app


def _migration_config(url: str, monkeypatch) -> Config:
    monkeypatch.setenv("DATABASE_URL", url)
    return Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def _upgrade(url: str, monkeypatch) -> Config:
    config = _migration_config(url, monkeypatch)
    command.upgrade(config, "head")
    return config


def test_fresh_database_is_created_by_migration(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    config = _upgrade(url, monkeypatch)
    command.check(config)

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        assert set(Base.metadata.tables).issubset(inspector.get_table_names())
        assert "alembic_version" in inspector.get_table_names()
        with engine.connect() as migrated:
            assert migrated.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert {column["name"] for column in inspector.get_columns("payments")} >= {
            "reason",
            "source",
        }
        with TestClient(app) as client:
            assert client.get("/api/health").json() == {"status": "ok"}
    finally:
        engine.dispose()


def test_legacy_database_upgrade_preserves_existing_payment(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE payments (id INTEGER PRIMARY KEY, public_id VARCHAR(32) UNIQUE, "
        "phone_masked VARCHAR(20), amount INTEGER, status VARCHAR(12), "
        "gateway_ref VARCHAR(100), receipt VARCHAR(40), created_at DATETIME, "
        "completed_at DATETIME)"
    )
    connection.execute(
        "INSERT INTO payments (public_id, phone_masked, amount, status, created_at) "
        "VALUES ('legacy-payment', '2547****000', 100, 'completed', '2026-01-01')"
    )
    connection.commit()
    connection.close()

    url = f"sqlite:///{path.as_posix()}"
    config = _upgrade(url, monkeypatch)
    command.upgrade(config, "head")

    engine = create_engine(url)
    try:
        with engine.connect() as migrated:
            row = migrated.execute(
                text("SELECT public_id, source, reason FROM payments WHERE id = 1")
            ).one()
            assert tuple(row) == ("legacy-payment", "site", None)
            assert set(Base.metadata.tables).issubset(inspect(engine).get_table_names())
    finally:
        engine.dispose()
