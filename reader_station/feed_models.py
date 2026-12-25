from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

OpeningMode = Literal["rss", "reader", "browser", "original"]
BodyFormat = Literal["plain", "markdown"]


class FeedSource(Base):
    __tablename__ = "feed_sources"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    is_virtual: Mapped[bool] = mapped_column(server_default="false")
    requested_url: Mapped[str] = mapped_column(String(2048), unique=True)
    poll_url: Mapped[str | None] = mapped_column(String(2048))
    feed_url: Mapped[str | None] = mapped_column(String(2048))
    favicon_url: Mapped[str | None] = mapped_column(String(2048))
    title: Mapped[str | None] = mapped_column(String(300))
    kind: Mapped[str | None] = mapped_column(String(8))
    etag: Mapped[str | None] = mapped_column(String(1024))
    last_modified: Mapped[str | None] = mapped_column(String(128))
    error: Mapped[str | None] = mapped_column(String(300))
    failures: Mapped[int] = mapped_column(default=0, server_default="0")
    next_poll_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint(
        "account", "source_id", "folder_id", name="uq_subscriptions_account_source_folder",
        postgresql_nulls_not_distinct=True,
    ),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[UUID] = mapped_column(ForeignKey("feed_sources.id", ondelete="CASCADE"), index=True)
    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("folders.id", ondelete="SET NULL"), index=True)
    title_override: Mapped[str | None] = mapped_column(String(300))
    open_original: Mapped[bool] = mapped_column(server_default="false")
    use_reader_view: Mapped[bool] = mapped_column(server_default="false")
    use_browser_session: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeedItem(Base):
    __tablename__ = "feed_items"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", "restore_account", name="uq_feed_item_origin"),
        Index("ix_feed_items_order", "source_id", "sort_at", "id"),
        Index("ix_feed_items_received", "source_id", "received_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("feed_sources.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(64))
    restore_account: Mapped[str] = mapped_column(String(64), server_default="")
    title: Mapped[str] = mapped_column(String(500))
    author: Mapped[str] = mapped_column(String(300))
    original_url: Mapped[str | None] = mapped_column(String(2048))
    thumbnail_url: Mapped[str | None] = mapped_column(String(2048))
    images: Mapped[list[dict]] = mapped_column(JSONB, server_default="[]")
    body: Mapped[str] = mapped_column(Text)
    body_format: Mapped[BodyFormat] = mapped_column(String(8), server_default="plain")
    source_references: Mapped[list[dict]] = mapped_column(JSONB, server_default="[]")
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    published_by: Mapped[UUID | None]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sort_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FeedImage(Base):
    __tablename__ = "feed_images"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("feed_sources.id", ondelete="CASCADE"), index=True)
    size: Mapped[int]


class PublisherArticle(Base):
    __tablename__ = "publisher_articles"

    item_id: Mapped[UUID] = mapped_column(ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True)
    original_url: Mapped[str] = mapped_column(String(2048))
    body: Mapped[str | None] = mapped_column(Text)
    content: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FeedDiscovery(Base):
    __tablename__ = "feed_discoveries"
    __table_args__ = (UniqueConstraint("account", "url"), Index("ix_feed_discovery_age", "requested_at"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(String(2048))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feeds: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(String(200))


class RecentFeedView(Base):
    __tablename__ = "recent_feed_views"

    account: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[UUID] = mapped_column(ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True, index=True)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FeedRead(Base):
    __tablename__ = "feed_reads"

    account: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[UUID] = mapped_column(ForeignKey("feed_items.id", ondelete="CASCADE"), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_batch_id: Mapped[UUID | None]


class CatalogFeed(Base):
    __tablename__ = "feed_catalog"

    url: Mapped[str] = mapped_column(String(2048), primary_key=True)
    website: Mapped[str] = mapped_column(String(2048))
    domain: Mapped[str] = mapped_column(String(253), index=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(String(500))
    keywords: Mapped[list[str]] = mapped_column(JSONB)
    kind: Mapped[str] = mapped_column(String(8))
    priority: Mapped[int]
