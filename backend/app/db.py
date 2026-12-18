"""SQLAlchemy session and SQLite configuration."""
import os
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{DATA_DIR / 'claimshield.db'}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 30})


def ensure_claim_title_column(database_engine: Engine) -> None:
    with database_engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("claims")}
        if "claim_title" not in columns:
            connection.execute(
                text("ALTER TABLE claims ADD COLUMN claim_title VARCHAR(120) NOT NULL DEFAULT ''")
            )


def phone_digits(value):
    return "".join(c for c in (value or "") if c.isdigit())


def normalized_text(value):
    return " ".join((value or "").casefold().split())


@event.listens_for(Engine, "connect")
def configure_sqlite(connection, _record):
    connection.create_function("phone_digits", 1, phone_digits, deterministic=True)
    connection.create_function("normalized_text", 1, normalized_text, deterministic=True)
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
