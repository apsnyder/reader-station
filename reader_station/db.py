from datetime import datetime
from functools import lru_cache
from uuid import UUID, uuid4

from psycopg import connect
from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, create_engine, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .config import settings


class Base(DeclarativeBase):
    pass


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (UniqueConstraint(
        "account", "url", "folder_id", name="uq_bookmarks_account_url_folder", postgresql_nulls_not_distinct=True,
    ),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64), index=True)
    url: Mapped[str] = mapped_column(String(2048))
    title: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str] = mapped_column(Text, server_default="", deferred=True)
    folder_position: Mapped[int | None]
    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("folders.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BrowserSession(Base):
    __tablename__ = "browser_sessions"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    account: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


@lru_cache
def engine():
    return create_engine(
        "postgresql+psycopg://",
        creator=lambda: connect(settings().database_url.get_secret_value(), connect_timeout=5),
        pool_pre_ping=True,
        hide_parameters=True,
    )


def get_db():
    with Session(engine()) as session:
        yield session
