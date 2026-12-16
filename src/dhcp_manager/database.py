"""SQLAlchemy database setup. Only application users live in this database."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(database_path: Path) -> Engine:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{database_path}",
        connect_args={"check_same_thread": False},
        echo=False,
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def make_session_factory(engine: Engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def ensure_schema_upgrades(engine: Engine) -> None:
    """Add columns introduced after the first database schema.

    The project intentionally has no device/config database; only the users
    table needs small in-place upgrades. SQLite supports ADD COLUMN, so this
    is enough to keep existing installations working.
    """
    inspector = inspect(engine)
    if "users" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("users")}
    additions: list[str] = []
    if "language" not in columns:
        additions.append(
            "ALTER TABLE users ADD COLUMN language VARCHAR(10) NOT NULL DEFAULT 'auto'"
        )
    if "theme" not in columns:
        additions.append(
            "ALTER TABLE users ADD COLUMN theme VARCHAR(10) NOT NULL DEFAULT 'system'"
        )
    if additions:
        with engine.begin() as connection:
            for statement in additions:
                connection.execute(text(statement))
