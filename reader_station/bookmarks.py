from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from .bookmark_urls import BookmarkURL, set_bookmark_url
from .db import Bookmark
from .organization import folder_order, item_tags, lock_organization, organization_filters


class BookmarkInput(BaseModel):
    url: BookmarkURL
    title: Annotated[str, Field(max_length=300)] = ""

    @field_validator("title")
    @classmethod
    def valid_title(cls, value: str) -> str:
        if chr(0) in value:
            raise ValueError("Title contains an invalid character")
        return value


class BookmarkView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    url: str
    title: str
    created_at: datetime
    folder_id: UUID | None = None
    tag_ids: list[UUID] = Field(default_factory=list)


class BookmarkDetail(BookmarkView):
    notes: str


class SavedBookmark(BaseModel):
    bookmark: BookmarkView
    created: bool


def bookmark_views(db: Session, account: str, rows: list[Bookmark]) -> list[BookmarkView]:
    tags = item_tags(db, account, "bookmarks", [row.id for row in rows])
    return [BookmarkView.model_validate(row).model_copy(update={"tag_ids": tags.get(row.id, [])}) for row in rows]


def bookmark_ids_by_url(db: Session, account: str, urls: set[str]) -> dict[str, UUID]:
    if not urls:
        return {}
    rows = db.execute(select(Bookmark.url, Bookmark.id).where(
        Bookmark.account == account, Bookmark.url.in_(urls),
    ).order_by(Bookmark.created_at, Bookmark.id))
    # Match save_bookmark's oldest record when a legacy import has duplicates.
    matches = {}
    for url, bookmark_id in rows:
        matches.setdefault(url, bookmark_id)
    return matches


def list_bookmarks(db: Session, account: str, limit: int = 100, offset: int = 0,
                   folder_id: UUID | None = None, tag_ids: list[UUID] | None = None, *,
                   include_descendants: bool = True, unfiled: bool = False) -> list[BookmarkView]:
    filters = organization_filters(account, "bookmarks", folder_id, tag_ids, include_descendants=include_descendants)
    if unfiled:
        filters.append(Bookmark.folder_id.is_(None))
    rows = db.scalars(
        select(Bookmark).where(Bookmark.account == account, *filters)
        .order_by(*folder_order(Bookmark, folder_id is not None and not include_descendants)).limit(limit).offset(offset)
    ).all()
    return bookmark_views(db, account, list(rows))


def get_bookmark(db: Session, account: str, bookmark_id: UUID) -> BookmarkDetail:
    row = db.scalar(select(Bookmark).options(undefer(Bookmark.notes)).where(
        Bookmark.id == bookmark_id, Bookmark.account == account))
    if row is None:
        raise HTTPException(404, "Bookmark not found.")
    return BookmarkDetail(**bookmark_views(db, account, [row])[0].model_dump(), notes=row.notes)


def bookmark_values(account: str, data: BookmarkInput):
    return {"account": account, "url": data.url, "title": data.title.strip() or data.url[:300]}


def save_bookmark(db: Session, account: str, data: BookmarkInput) -> SavedBookmark:
    lock_organization(db, account, "bookmarks")
    row = db.scalar(select(Bookmark).where(
        Bookmark.account == account, Bookmark.url == data.url,
    ).order_by(Bookmark.created_at, Bookmark.id).limit(1))
    created = row is None
    if created:
        row = Bookmark(**bookmark_values(account, data))
        db.add(row)
        db.flush()
    return SavedBookmark(bookmark=bookmark_views(db, account, [row])[0], created=created)


def update_bookmark(db: Session, account: str, bookmark_id: UUID, data: BookmarkInput) -> BookmarkView:
    lock_organization(db, account, "bookmarks")
    row = db.scalar(select(Bookmark).where(Bookmark.id == bookmark_id, Bookmark.account == account).with_for_update())
    if row is None:
        raise HTTPException(404, "Bookmark not found.")
    try:
        with db.begin_nested():
            values = bookmark_values(account, data)
            set_bookmark_url(db, row, values["url"])
            row.title = values["title"]
            db.flush()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != "uq_bookmarks_account_url_folder":
            raise
        raise HTTPException(409, "This URL is already bookmarked in that location.") from None
    return bookmark_views(db, account, [row])[0]


def remove_bookmark(db: Session, account: str, bookmark_id: UUID) -> bool:
    removed = db.execute(
        delete(Bookmark).where(Bookmark.account == account, Bookmark.id == bookmark_id)
        .returning(Bookmark.id)
    ).scalar_one_or_none()
    db.commit()
    return removed is not None
