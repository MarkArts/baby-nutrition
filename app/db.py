"""Database setup and models."""
import os
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON, Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        host = os.environ.get("POSTGRES_HOST", "localhost")
        port = os.environ.get("POSTGRES_PORT", "5432")
        user = os.environ.get("POSTGRES_USER", "postgres")
        password = os.environ.get("POSTGRES_PASSWORD", "postgres")
        name = os.environ.get("POSTGRES_DB", "babynutrition")
        url = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


engine = create_engine(_database_url(), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    children: Mapped[list["Child"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", order_by="Child.birth_date"
    )


class Child(Base):
    __tablename__ = "children"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    birth_date: Mapped[date] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")  # allergies, diet (e.g. vegetarian)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    user: Mapped[User] = relationship(back_populates="children")
    analyses: Mapped[list["Analysis"]] = relationship(
        back_populates="child", cascade="all, delete-orphan",
        order_by="Analysis.day.desc(), Analysis.id.desc()",
    )


class Analysis(Base):
    __tablename__ = "analyses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    age_months: Mapped[int] = mapped_column(Integer)
    milk: Mapped[dict] = mapped_column(JSON, default=dict)   # what the parent entered about milk
    parent_note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | error
    error: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    share_token: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    child: Mapped[Child] = relationship(back_populates="analyses")
    photos: Mapped[list["Photo"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan", order_by="Photo.id"
    )


class Photo(Base):
    __tablename__ = "photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    content_type: Mapped[str] = mapped_column(String(50), default="image/jpeg")
    data: Mapped[bytes] = mapped_column(LargeBinary)
    analysis: Mapped[Analysis] = relationship(back_populates="photos")


def init_db(attempts: int = 30) -> None:
    """Create tables, waiting for the database to come up (it may start after the web service)."""
    import time
    for i in range(attempts):
        try:
            Base.metadata.create_all(engine)
            return
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(2)
