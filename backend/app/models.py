from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def identifier() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Record:
    id: Mapped[str] = mapped_column(String(128), primary_key=True, default=identifier)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class User(Record, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(30), default="customer")
    password_hash: Mapped[str] = mapped_column(String(300))
    demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Claim(Record, Base):
    __tablename__ = "claims"
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    claim_title: Mapped[str] = mapped_column(String(120), default="")
    claimant: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(40), default="", index=True)
    address: Mapped[str] = mapped_column(String(250), default="", index=True)
    vehicle: Mapped[str] = mapped_column(String(150), default="", index=True)
    repair_shop: Mapped[str] = mapped_column(String(150), default="", index=True)
    incident_type: Mapped[str] = mapped_column(String(80))
    location: Mapped[str] = mapped_column(String(250))
    amount: Mapped[float] = mapped_column(Float)
    description: Mapped[str] = mapped_column(Text)
    injury: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), default="submitted", index=True)
    assigned_to: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    demo: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    analysis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Evidence(Record, Base):
    __tablename__ = "evidence"
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)


class Note(Record, Base):
    __tablename__ = "notes"
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    author: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)


class Event(Record, Base):
    __tablename__ = "events"
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(80))
    detail: Mapped[str] = mapped_column(Text, default="")


class AnalysisSnapshot(Record, Base):
    """Immutable analysis linked to its timeline event by the same identifier."""
    __tablename__ = "analysis_snapshots"
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"), index=True)
    result: Mapped[dict] = mapped_column(JSON)
