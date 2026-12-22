from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .feed_models import BodyFormat

ReadingState = Literal["unopened", "in_progress", "completed", "removed"]


class LibraryItem(Base):
    __tablename__ = "library_items"
    __table_args__ = (
        UniqueConstraint("account", "identity", name="uq_library_identity"),
        Index("ix_library_recent", "account", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64))
    identity: Mapped[str] = mapped_column(String(64))
    feed_item_id: Mapped[UUID | None] = mapped_column(ForeignKey("feed_items.id", ondelete="SET NULL"))
    original_url: Mapped[str | None] = mapped_column(String(2048))
    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("folders.id", ondelete="SET NULL"), index=True)
    folder_position: Mapped[int | None]
    title: Mapped[str] = mapped_column(String(300))
    title_edited: Mapped[bool] = mapped_column(server_default="false")
    notes: Mapped[str] = mapped_column(Text, server_default="", deferred=True)
    author: Mapped[str | None] = mapped_column(String(300))
    source_title: Mapped[str | None] = mapped_column(String(300))
    excerpt: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    body_format: Mapped[BodyFormat] = mapped_column(String(8), server_default="plain")
    content: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str] = mapped_column(String(12))
    refresh_status: Mapped[str | None] = mapped_column(String(12))
    reading_state: Mapped[ReadingState] = mapped_column(String(12), server_default="unopened")
    archived: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentObject(Base):
    __tablename__ = "document_objects"

    item_id: Mapped[UUID] = mapped_column(ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(4))
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int]


class RecentLibraryView(Base):
    __tablename__ = "recent_library_views"

    account: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[UUID] = mapped_column(ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True, index=True)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LibraryPosition(Base):
    __tablename__ = "library_positions"

    item_id: Mapped[UUID] = mapped_column(ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True)
    location: Mapped[dict] = mapped_column(JSONB)
    revision: Mapped[int]


class DocumentBookmark(Base):
    __tablename__ = "document_bookmarks"

    item_id: Mapped[UUID] = mapped_column(ForeignKey("document_objects.item_id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    location: Mapped[dict] = mapped_column(JSONB)
    label: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
