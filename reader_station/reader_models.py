from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class ReaderSettings(Base):
    __tablename__ = "reader_settings"
    __table_args__ = (
        CheckConstraint("device IN ('desktop', 'mobile')", name="reader_settings_device"),
        CheckConstraint("theme IN ('light', 'dark', 'sepia')"),
        CheckConstraint("font_size BETWEEN 14 AND 32"),
    )

    account: Mapped[str] = mapped_column(String(64), primary_key=True)
    device: Mapped[str] = mapped_column(String(7), primary_key=True, server_default="desktop")
    display: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    theme: Mapped[str | None] = mapped_column(String(8))
    font_size: Mapped[int] = mapped_column(server_default="18")


class ReadingProgress(Base):
    __tablename__ = "reading_progress"
    __table_args__ = (
        CheckConstraint("fraction BETWEEN 0 AND 1"),
        CheckConstraint("character_offset BETWEEN 0 AND 200000"),
        CheckConstraint("revision >= 1"),
    )

    account: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[UUID] = mapped_column(ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True)
    anchor: Mapped[str | None] = mapped_column(String(32))
    character_offset: Mapped[int]
    fraction: Mapped[float]
    revision: Mapped[int]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
