import asyncio
import hashlib
import logging
from datetime import datetime
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID

import httpx
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from lxml import etree
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer, undefer
from starlette.concurrency import run_in_threadpool

from .auth import viewer_session
from .bookmarks import BookmarkView, bookmark_ids_by_url
from .config import settings
from .db import Bookmark, engine, get_db
from .document_storage import MAX_DOCUMENT, document_kind, document_storage_enabled, open_document, store_document
from .feed_fetch import FeedError, OriginBusy, download, feed_url
from .feed_jobs import enqueue_document_removal, enqueue_library, enqueue_library_refresh, origin_lock
from .feed_models import BodyFormat, FeedItem, FeedSource, PublisherArticle
from .feeds import read_feed_article, visible_article
from .guardrails import MIB, require_blob_capacity, require_library_capacity, spend_budget, spool_upload
from .library_models import DocumentBookmark, DocumentObject, LibraryItem, LibraryPosition, ReadingState, RecentLibraryView
from .organization import (Assignment, ItemMove, ItemNotes, assign_item, folder_order, item_tags, lock_organization,
                           organization_filters, reorder_item)
from .publisher import ReaderNode, extract_page, fetch_page
from .reader_models import ReadingProgress
from .recent_views import record_recent_view

router = APIRouter(prefix="/api/library")
logger = logging.getLogger(__name__)


class LibraryInput(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class ArticleSaves(BaseModel):
    bookmark_url: str | None
    bookmark_id: UUID | None
    library_id: UUID | None


class BookmarkRow(BookmarkView):
    library_id: UUID | None = None


class LibrarySummary(Assignment):
    model_config = ConfigDict(from_attributes=True)

    folder_position: int | None = None

    id: UUID
    created_at: datetime
    reading_state: ReadingState
    archived: bool
    title: str
    original_url: str | None
    source_title: str | None
    kind: Literal["article", "pdf", "epub"]
    status: Literal["pending", "ready", "unavailable"]


class LibraryRow(LibrarySummary):
    bookmark_id: UUID | None = None


class LibraryAction(BaseModel):
    action: Literal["start", "remove", "complete", "reset", "archive", "restore"]


class ArticleLocator(BaseModel):
    kind: Literal["article"] = "article"
    fraction: float = Field(ge=0, le=1)
    anchor: str | None = Field(default=None, max_length=32, pattern=r"^p-[a-f0-9]+-[0-9]+$")
    character_offset: int = Field(default=0, ge=0, le=200000)


class SavedArticleState(Assignment):
    reading_state: ReadingState
    archived: bool
    location: ArticleLocator | None = None
    notes: ItemNotes = ""
    custom_title: str | None = Field(default=None, min_length=1, max_length=300, pattern=r"^[^\p{Cc}]+$")


class FeedSave(BaseModel):
    item_id: UUID
    subscription_id: UUID | None = None
    restore: SavedArticleState | None = None


class PdfLocator(BaseModel):
    kind: Literal["pdf"] = "pdf"
    page: int = Field(ge=1, le=1_000_000)
    offset: float = Field(ge=0, le=1)


class EpubLocator(BaseModel):
    kind: Literal["epub"] = "epub"
    cfi: str = Field(min_length=10, max_length=2048, pattern=r"^epubcfi\(.+\)$")
    section: int | None = Field(default=None, ge=1, le=1_000_000, exclude_if=lambda value: value is None)


Locator = Annotated[ArticleLocator | PdfLocator | EpubLocator, Field(discriminator="kind")]


class PositionInput(BaseModel):
    location: Locator
    revision: int = Field(ge=0, lt=2_147_483_647)


class PositionUpdate(PositionInput):
    at_end: bool = False


class LibraryDetail(LibrarySummary):
    author: str | None
    body: str | None
    body_format: BodyFormat
    content: list[str | ReaderNode] | None = None
    position: PositionInput | None
    can_refresh: bool
    refresh_status: Literal["pending", "succeeded", "failed"] | None


class LibraryDetailView(LibraryDetail):
    bookmark_id: UUID | None = None


class LibraryEditView(LibrarySummary):
    notes: str
    title_edited: bool
    size_bytes: int | None
    location: Locator | None


class PageBookmark(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    location: Locator


class SavedPageBookmark(PageBookmark):
    key: str


def identity(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def article_link(item_id: UUID) -> str:
    return f"{settings().public_url.rstrip('/')}/feeds?article={item_id}"


def linked_article(url: str) -> UUID | None:
    if "/feeds?article=" not in url:
        return None
    try:
        item_id = UUID(url.rsplit("=", 1)[-1])
    except ValueError:
        return None
    return item_id if url == article_link(item_id) else None


def feed_save_key(item_id: UUID, original_url: str | None, virtual: bool) -> tuple[str, bool]:
    if original_url and not virtual:
        try:
            return identity(str(feed_url(original_url))), True
        except FeedError:
            pass
    return identity(f"feed:{item_id}"), False


def bookmark_rows(db: Session, account: str, bookmarks: list[BookmarkView]) -> list[BookmarkRow]:
    if not bookmarks:
        return []
    # Virtual articles can share a publisher URL but have individual feed identities.
    # Prefer the normal URL save, then the newest exact link match.
    keys = {}
    for bookmark in bookmarks:
        linked = linked_article(bookmark.url)
        try:
            keys[bookmark.id] = identity(f"feed:{linked}" if linked else str(feed_url(bookmark.url)))
        except FeedError:
            continue
    matches = {}
    by_url = {}
    for key, url, item_id in db.execute(select(LibraryItem.identity, LibraryItem.original_url, LibraryItem.id).where(
        LibraryItem.account == account, or_(LibraryItem.identity.in_(keys.values()),
                                           LibraryItem.original_url.in_([row.url for row in bookmarks])),
    ).order_by(LibraryItem.created_at, LibraryItem.id)):
        matches[key] = item_id
        by_url[url] = item_id
    rows = []
    for bookmark in bookmarks:
        row = BookmarkRow(**bookmark.model_dump())
        if library_id := matches.get(keys.get(bookmark.id)) or by_url.get(bookmark.url):
            row.library_id = library_id
        rows.append(row)
    return rows


@router.get("/feed/{item_id}/saves")
def article_saves(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> ArticleSaves:
    account = viewer[0]
    row = db.execute(visible_article(account, item_id).with_only_columns(
        FeedItem.original_url, FeedSource.is_virtual,
    )).one_or_none()
    if not row:
        raise HTTPException(404, "Article not found.")
    url = row.original_url
    bookmark_id = bookmark_ids_by_url(db, account, {url}).get(url) if url else None
    key, _ = feed_save_key(item_id, row.original_url, row.is_virtual)
    library_id = db.scalar(select(LibraryItem.id).where(LibraryItem.account == account, LibraryItem.identity == key))
    return ArticleSaves(bookmark_url=url, bookmark_id=bookmark_id, library_id=library_id)


def owned(db: Session, account: str, item_id: UUID, *, lock=False) -> LibraryItem:
    query = select(LibraryItem).where(LibraryItem.account == account, LibraryItem.id == item_id)
    item = db.scalar(query.with_for_update() if lock else query)
    if item is None:
        raise HTTPException(404, "Saved item not found.")
    return item


def summary(item: LibraryItem, document: DocumentObject | None, tags: list[UUID]):
    return LibrarySummary(
        created_at=item.created_at, reading_state=item.reading_state, archived=item.archived,
        folder_position=item.folder_position,
        id=item.id, title=item.title, original_url=item.original_url, source_title=item.source_title,
        kind=document.kind if document else "article", status=item.status, folder_id=item.folder_id, tag_ids=tags,
    )


def insert_item(db: Session, account: str, key: str, **values) -> tuple[LibraryItem, bool]:
    inserted = db.scalar(insert(LibraryItem).values(account=account, identity=key, **values)
                         .on_conflict_do_nothing(constraint="uq_library_identity").returning(LibraryItem))
    if inserted:
        require_library_capacity(db, account)
        return inserted, True
    return db.scalars(select(LibraryItem).where(
        LibraryItem.account == account, LibraryItem.identity == key,
    ).with_for_update()).one(), False


def saved_summary(db: Session, item: LibraryItem, document: DocumentObject | None) -> LibrarySummary:
    tags = item_tags(db, item.account, "read-later", [item.id])
    return summary(item, document, tags.get(item.id, []))


@router.get("")
def list_library(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                 folder_id: UUID | None = None, tag_id: list[UUID] | None = Query(None),
                 collection: Literal["websites", "books"] | None = None,
                 include_descendants: bool = True, recent: bool = False,
                 in_progress: bool = False, archived: bool = False,
                 viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> list[LibraryRow]:
    account = viewer[0]
    items = read_library(db, account, limit, offset, folder_id, tag_id, collection,
                         include_descendants=include_descendants, recent=recent, in_progress=in_progress, archived=archived)
    bookmarks = bookmark_ids_by_url(db, account, {item.original_url for item in items if item.original_url})
    return [LibraryRow(**item.model_dump(), bookmark_id=bookmarks.get(item.original_url) if item.original_url else None)
            for item in items]


def read_library(db: Session, account: str, limit: int, offset: int, folder_id: UUID | None,
                 tag_id: list[UUID] | None, collection: Literal["websites", "books"] | None, *,
                 include_descendants: bool = True, recent: bool = False,
                 in_progress: bool = False, archived: bool = False) -> list[LibrarySummary]:
    query = select(LibraryItem, DocumentObject).outerjoin(DocumentObject).where(
        LibraryItem.account == account,
        *organization_filters(account, "read-later", folder_id, tag_id, include_descendants=include_descendants),
    )
    if not recent or archived:
        query = query.where(LibraryItem.archived == archived)
    if tag_id or folder_id or in_progress:
        query = query.where(LibraryItem.archived.is_(False))
    if in_progress:
        query = query.where(LibraryItem.reading_state == "in_progress")
    if collection == "websites":
        query = query.where(DocumentObject.item_id.is_(None))
    elif collection == "books":
        query = query.where(DocumentObject.kind.in_(("pdf", "epub")))
    order = folder_order(LibraryItem, folder_id is not None and not include_descendants and not in_progress)
    if recent:
        query = query.join(RecentLibraryView, RecentLibraryView.item_id == LibraryItem.id).where(
            RecentLibraryView.account == account,
        )
        order = (RecentLibraryView.viewed_at.desc(), LibraryItem.id.desc())
    rows = db.execute(query.order_by(*order).limit(limit).offset(offset)).all()
    tags = item_tags(db, account, "read-later", [item.id for item, _ in rows])
    return [summary(item, document, tags.get(item.id, [])) for item, document in rows]


def save_result(response: Response, saved: tuple[LibrarySummary, bool]) -> LibrarySummary:
    # Only a newly inserted item can safely offer Undo. A concurrent save may have won.
    item, created = saved
    response.headers["X-Reader-Created"] = "true" if created else "false"
    return item


@router.post("/url")
def save_url(data: LibraryInput, response: Response, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> LibrarySummary:
    return save_result(response, save_page(db, viewer[0], data.url.strip()))


@router.post("/bookmark/{bookmark_id}")
def save_from_bookmark(bookmark_id: UUID, response: Response, viewer=Depends(viewer_session),
                       db: Session = Depends(get_db)) -> LibrarySummary:
    account = viewer[0]
    bookmark = db.scalar(select(Bookmark).where(Bookmark.account == account, Bookmark.id == bookmark_id))
    if not bookmark:
        raise HTTPException(404, "Bookmark not found.")
    if item_id := linked_article(bookmark.url):
        return save_result(response, save_article(db, account, FeedSave(item_id=item_id)))
    return save_result(response, save_page(db, account, bookmark.url, bookmark.title))


def save_page(db: Session, account: str, original: str, bookmark_title: str | None = None) -> tuple[LibrarySummary, bool]:
    try:
        parsed = str(feed_url(original))
    except FeedError as error:
        if bookmark_title is None:
            raise HTTPException(422, str(error)) from None
        # A validated bookmark can point to a port the worker cannot fetch.
        parsed = None
    item, created = insert_item(db, account, identity(parsed or original), original_url=original,
                                title=bookmark_title or (parsed or original)[:300], status="pending" if parsed else "unavailable")
    if created and parsed:
        spend_budget(db, account, "library_fetch")
        enqueue_library(db, item.id)
    result = saved_summary(db, item, db.get(DocumentObject, item.id))
    db.commit()
    return result, created


@router.post("/feed")
def save_feed(data: FeedSave, response: Response, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> LibrarySummary:
    return save_result(response, save_article(db, viewer[0], data))


def save_article(db: Session, account: str, data: FeedSave) -> tuple[LibrarySummary, bool]:
    if data.restore:
        lock_organization(db, account, "read-later")
    article = read_feed_article(db, account, data.item_id, data.subscription_id)
    key, can_fetch = feed_save_key(article.id, article.original_url, article.ai_generated)
    cached = db.get(PublisherArticle, data.item_id) if can_fetch else None
    if cached and cached.original_url != article.original_url:
        cached = None
    body = cached.body if cached else None
    content = cached.content if cached else None
    excerpt = article.body[:100_000] or None
    item, created = insert_item(
        db, account, key, feed_item_id=data.item_id, original_url=article.original_url,
        title=article.title[:300], author=article.author, source_title=article.source_title,
        excerpt=excerpt, body=body, body_format=article.body_format, content=content,
        status="pending" if can_fetch and (not body or content is None) else "ready" if body or excerpt else "unavailable",
    )
    document = db.get(DocumentObject, item.id)
    if created:
        if data.restore:
            assign_item(db, account, "read-later", item.id, data.restore)
            item.reading_state = data.restore.reading_state
            item.archived = data.restore.archived
            item.notes = data.restore.notes
            if data.restore.custom_title:
                item.title = data.restore.custom_title
                item.title_edited = True
            location = data.restore.location
        else:
            previous = db.get(ReadingProgress, (account, data.item_id))
            location = ArticleLocator(fraction=previous.fraction, anchor=previous.anchor,
                                      character_offset=previous.character_offset) if previous and not body else None
        if location:
            db.add(LibraryPosition(item_id=item.id, revision=1, location=location.model_dump()))
        if item.status == "pending":
            spend_budget(db, account, "library_fetch")
            enqueue_library(db, item.id)
    elif not data.restore and not document and not item.feed_item_id:
        item.feed_item_id, item.source_title, item.author, item.excerpt = data.item_id, article.source_title, article.author, excerpt
        if not item.title_edited:
            item.title = article.title[:300]
        if item.status == "unavailable" and excerpt:
            item.status = "ready"
    result = saved_summary(db, item, document)
    db.commit()
    return result, created


def filename(value: str, kind: str) -> str:
    cleaned = "".join(char for char in value.replace("\\", "/").rsplit("/", 1)[-1] if char.isprintable()).strip()
    return cleaned[-255:] if cleaned else f"Document.{kind}"


def finish_upload(file, size: int, key: str, name: str, account: str) -> tuple[LibrarySummary, bool]:
    try:
        kind = document_kind(file)
    except ValueError as error:
        raise HTTPException(415, str(error)) from None
    name = filename(name, kind)
    with Session(engine()) as db, db.begin():
        item, created = insert_item(db, account, key, title=name, status="ready")
        if created:
            require_blob_capacity(db, account, size)
            store_document(item.id, file, size)
            db.add(DocumentObject(item_id=item.id, filename=name, size=size, kind=kind))
        return saved_summary(db, item, db.get(DocumentObject, item.id)), created


@router.post("/upload", max_body_size=MAX_DOCUMENT)
async def upload_document(request: Request, response: Response, viewer=Depends(viewer_session)) -> LibrarySummary:
    if not document_storage_enabled():
        raise HTTPException(503, "Document storage is unavailable on this server.")
    digest = hashlib.sha256(b"upload:")
    limit = min(MAX_DOCUMENT, settings().max_upload_mib * MIB)
    async with spool_upload(request, viewer[0], "document_upload", limit, digest=digest) as (file, size):
        saved = await run_in_threadpool(
            finish_upload, file, size, digest.hexdigest(), unquote(request.headers.get("x-reader-filename", "")), viewer[0],
        )
        return save_result(response, saved)


def can_refresh_reader(item: LibraryItem, document: DocumentObject | None) -> bool:
    if document or not item.original_url:
        return False
    try:
        feed_url(item.original_url)
    except FeedError:
        return False
    return True


@router.get("/{item_id}/edit")
def edit_details(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> LibraryEditView:
    # The editor needs the size of the Reader text without loading the article or document.
    size = func.octet_length(func.coalesce(LibraryItem.body, LibraryItem.excerpt))
    row = db.execute(select(LibraryItem, DocumentObject, LibraryPosition.location, size)
                     .options(undefer(LibraryItem.notes), defer(LibraryItem.body),
                              defer(LibraryItem.excerpt), defer(LibraryItem.content))
                     .outerjoin(DocumentObject, DocumentObject.item_id == LibraryItem.id)
                     .outerjoin(LibraryPosition, LibraryPosition.item_id == LibraryItem.id)
                     .where(LibraryItem.account == viewer[0], LibraryItem.id == item_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Saved item not found.")
    item, document, location, text_size = row
    return LibraryEditView(**saved_summary(db, item, document).model_dump(), notes=item.notes,
                           title_edited=item.title_edited, location=location,
                           size_bytes=document.size if document else text_size)


@router.get("/{item_id}")
def library_detail(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> LibraryDetailView:
    account = viewer[0]
    item = read_library_item(db, account, item_id)
    url = item.original_url
    bookmark_id = bookmark_ids_by_url(db, account, {url}).get(url) if url else None
    return LibraryDetailView(**item.model_dump(), bookmark_id=bookmark_id)


def read_library_item(db: Session, account: str, item_id: UUID) -> LibraryDetail:
    item = owned(db, account, item_id)
    position = db.get(LibraryPosition, item.id)
    document = db.get(DocumentObject, item.id)
    return LibraryDetail(
        **saved_summary(db, item, document).model_dump(), author=item.author, body=item.body or item.excerpt,
        body_format=item.body_format, content=item.content,
        position=PositionInput.model_validate(position, from_attributes=True) if position else None,
        can_refresh=can_refresh_reader(item, document), refresh_status=item.refresh_status,
    )


@router.put("/{item_id}/folder-position", status_code=204)
def move_saved_item(item_id: UUID, data: ItemMove, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    reorder_item(db, viewer[0], "read-later", item_id, data)
    db.commit()
    return Response(status_code=204)


@router.put("/{item_id}/viewed", status_code=204)
def record_library_view(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    lock_organization(db, account, "read-later")
    item = owned(db, account, item_id, lock=True)
    if not item.archived and item.reading_state == "unopened":
        item.reading_state = "in_progress"
    record_recent_view(db, RecentLibraryView, account, item_id)
    db.commit()


@router.put("/{item_id}/state")
def change_library_state(item_id: UUID, data: LibraryAction, viewer=Depends(viewer_session),
                         db: Session = Depends(get_db)) -> LibrarySummary:
    item = owned(db, viewer[0], item_id, lock=True)
    if data.action in ("archive", "restore"):
        item.archived = data.action == "archive"
    elif item.archived:
        raise HTTPException(409, "Restore the item before changing its reading status.")
    elif data.action == "start":
        item.reading_state = "in_progress"
    elif data.action == "complete":
        item.reading_state = "completed"
    elif data.action == "reset":
        item.reading_state = "unopened"
    else:
        item.reading_state = "removed"
    result = saved_summary(db, item, db.get(DocumentObject, item.id))
    db.commit()
    return result


@router.post("/{item_id}/refresh", status_code=202)
def request_reader_refresh(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> None:
    item = owned(db, viewer[0], item_id, lock=True)
    if not can_refresh_reader(item, db.get(DocumentObject, item.id)):
        raise HTTPException(422, "Reader content can only be refreshed for a saved website.")
    if item.status == "pending":
        raise HTTPException(409, "The first Reader copy is still being fetched.")
    if item.refresh_status != "pending":
        spend_budget(db, viewer[0], "library_fetch")
        if not enqueue_library_refresh(db, item.id):
            raise HTTPException(409, "A refresh just finished. Try again in a moment.")
        item.refresh_status = "pending"
        db.commit()


@router.get("/{item_id}/file")
def document_file(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    item = owned(db, viewer[0], item_id)
    document = db.get(DocumentObject, item.id)
    if document is None:
        raise HTTPException(404, "Document not found.")
    try:
        stream = open_document(item.id)
    except FileNotFoundError:
        raise HTTPException(404, "Document file not found.") from None
    except (BotoCoreError, ClientError, OSError):
        raise HTTPException(503, "Could not read the document from private storage.") from None

    def chunks():
        with stream:
            while chunk := stream.read(1024 * 1024):
                yield chunk

    return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(document.filename, safe='')}",
        "Content-Length": str(document.size), "Content-Security-Policy": "sandbox; default-src 'none'",
    })


@router.delete("/{item_id}", status_code=204)
def delete_saved(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    item = owned(db, viewer[0], item_id, lock=True)
    remove_saved(db, item)
    db.commit()


def remove_saved(db: Session, item: LibraryItem):
    if db.get(DocumentObject, item.id):
        enqueue_document_removal(db, item.id)
    db.delete(item)


def verify_locator(db: Session, item_id: UUID, location: Locator):
    document = db.get(DocumentObject, item_id)
    if location.kind != (document.kind if document else "article"):
        raise HTTPException(422, "Position does not match the saved item format.")


@router.put("/{item_id}/position")
def update_position(item_id: UUID, data: PositionUpdate, viewer=Depends(viewer_session),
                    db: Session = Depends(get_db)) -> PositionInput:
    item = owned(db, viewer[0], item_id, lock=True)
    verify_locator(db, item.id, data.location)
    position = db.get(LibraryPosition, item.id)
    revision = position.revision if position else 0
    if data.revision != revision:
        raise HTTPException(409, "Reading position changed in another session.")
    if position is None:
        position = LibraryPosition(item_id=item.id)
        db.add(position)
    position.revision, position.location = revision + 1, data.location.model_dump()
    if not item.archived and item.reading_state in ("unopened", "in_progress"):
        at_end = data.location.fraction >= 0.999 if isinstance(data.location, ArticleLocator) else data.at_end
        item.reading_state = "completed" if at_end else "in_progress"
    db.commit()
    return PositionInput(location=data.location, revision=revision + 1)


@router.get("/{item_id}/bookmarks")
def page_bookmarks(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> list[SavedPageBookmark]:
    owned(db, viewer[0], item_id)
    return [SavedPageBookmark.model_validate(row, from_attributes=True) for row in db.scalars(
        select(DocumentBookmark).where(DocumentBookmark.item_id == item_id).order_by(DocumentBookmark.created_at),
    )]


@router.post("/{item_id}/bookmarks")
def bookmark_page(item_id: UUID, data: PageBookmark, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> SavedPageBookmark:
    owned(db, viewer[0], item_id, lock=True)
    verify_locator(db, item_id, data.location)
    if data.location.kind == "article":
        raise HTTPException(422, "Page bookmarks are for documents.")
    key = identity(str(data.location.page) if isinstance(data.location, PdfLocator) else data.location.cfi)
    existing = db.get(DocumentBookmark, (item_id, key))
    if existing:
        return SavedPageBookmark.model_validate(existing, from_attributes=True)
    count = db.scalar(select(func.count()).select_from(DocumentBookmark).where(DocumentBookmark.item_id == item_id))
    if count >= 500:
        raise HTTPException(409, "This document has 500 page bookmarks.")
    db.add(DocumentBookmark(item_id=item_id, key=key, label=data.label, location=data.location.model_dump()))
    db.commit()
    return SavedPageBookmark(key=key, **data.model_dump())


@router.delete("/{item_id}/bookmarks/{key}", status_code=204)
def delete_page_bookmark(item_id: UUID, key: str, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    owned(db, viewer[0], item_id, lock=True)
    row = db.get(DocumentBookmark, (item_id, key))
    if row:
        db.delete(row)
        db.commit()


async def fetch_saved(url: str):
    async with asyncio.timeout(25):
        result = await download(feed_url(url), None, {}, origin_lock,
                                accept="text/html, application/xhtml+xml, application/pdf, application/epub+zip, */*;q=0.1")
    content_type = result.headers.get("content-type", "").partition(";")[0].strip().lower()
    if document_storage_enabled() and result.body.startswith((b"%PDF-", b"PK\x03\x04")):
        file = BytesIO(result.body)
        kind = document_kind(file)
        return None, (file, kind, filename(unquote(result.url.path), kind), len(result.body))
    if content_type not in {"text/html", "application/xhtml+xml"}:
        return None, None
    return extract_page(result.body, result.url), None


def capture_saved(item_id: UUID, *, final_attempt: bool = False):
    with Session(engine()) as db:
        item = db.get(LibraryItem, item_id)
        if item is None or item.status != "pending" or not item.original_url:
            return
        url = item.original_url
    try:
        page, document = asyncio.run(fetch_saved(url))
    except OriginBusy:
        if not final_attempt:
            raise
        page, document = None, None
    except (FeedError, TimeoutError, httpx.HTTPError, etree.LxmlError, ValueError):
        page, document = None, None
    with Session(engine()) as db, db.begin():
        item = db.scalar(select(LibraryItem).where(LibraryItem.id == item_id).with_for_update())
        if item is None or item.status != "pending":
            return
        if document:
            file, kind, name, size = document
            try:
                if size > settings().max_upload_mib * MIB:
                    raise HTTPException(413, "The imported document exceeds the upload limit.")
                require_blob_capacity(db, item.account, size)
                store_document(item.id, file, size)
            except HTTPException:
                document = None
            except (BotoCoreError, ClientError, OSError) as error:
                logger.warning("Could not store imported document (%s)", type(error).__name__)
                if not final_attempt:
                    raise
                document = None
            if document:
                db.add(DocumentObject(item_id=item.id, filename=name, size=size, kind=kind))
                position = db.get(LibraryPosition, item.id)
                if position:
                    db.delete(position)
                if not item.title_edited:
                    item.title = name
        if page:
            if page.title and not item.feed_item_id and not item.title_edited:
                item.title = page.title
            item.body = page.body
            item.content = page.model_dump(exclude_none=True)["content"]
        item.status = "ready" if item.body or item.excerpt or document else "unavailable"


def refresh_saved(item_id: UUID, *, final_attempt: bool = False):
    with Session(engine()) as db:
        item = db.get(LibraryItem, item_id)
        if item is None or item.refresh_status != "pending" or not item.original_url:
            return
        url = item.original_url
    try:
        page = asyncio.run(fetch_page(url, origin_lock))
    except OriginBusy:
        if not final_attempt:
            raise
        page = None
    except (FeedError, TimeoutError, httpx.HTTPError, etree.LxmlError, ValueError):
        page = None
    with Session(engine()) as db, db.begin():
        item = db.scalar(select(LibraryItem).where(LibraryItem.id == item_id).with_for_update())
        if item is None or item.refresh_status != "pending" or item.original_url != url:
            return
        if page and page.content:
            item.body = page.body
            item.body_format = "plain"
            item.content = page.model_dump(exclude_none=True)["content"]
            item.status = "ready"
            item.refresh_status = "succeeded"
        else:
            item.refresh_status = "failed"
