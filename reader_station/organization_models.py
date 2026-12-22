from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, String, Table, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Folder(Base):
    __tablename__ = "folders"
    __table_args__ = (
        CheckConstraint("kind IN ('bookmarks', 'feeds', 'read-later')"),
        UniqueConstraint("account", "kind", "parent_id", "name_key", name="uq_folders_sibling",
                         postgresql_nulls_not_distinct=True),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(10))
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("folders.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    name_key: Mapped[str] = mapped_column(String(240))


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (
        CheckConstraint("kind IN ('bookmarks', 'feeds', 'read-later')"),
        UniqueConstraint("account", "kind", "name_key", name="uq_tags_name"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(80))
    name_key: Mapped[str] = mapped_column(String(240))


bookmark_tags = Table(
    "bookmark_tags", Base.metadata,
    Column("item_id", Uuid, ForeignKey("bookmarks.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Uuid, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Index("ix_bookmark_tags_tag_id", "tag_id"),
)

subscription_tags = Table(
    "subscription_tags", Base.metadata,
    Column("item_id", Uuid, ForeignKey("subscriptions.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Uuid, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Index("ix_subscription_tags_tag_id", "tag_id"),
)


library_tags = Table(
    "library_tags", Base.metadata,
    Column("item_id", Uuid, ForeignKey("library_items.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Uuid, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Index("ix_library_tags_tag_id", "tag_id"),
)
