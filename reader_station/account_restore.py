import hashlib
import logging
import re
import zlib
from collections import defaultdict
from tempfile import SpooledTemporaryFile
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import viewer_session
from .bookmarks import BookmarkInput
from .config import settings
from .db import Bookmark, engine
from .document_storage import MAX_DOCUMENT, document_kind, document_storage_enabled, remove_document, store_document
from .feed_fetch import FeedError, feed_url
from .feed_images import MAX_STORED_IMAGE, article_image_path, attached_image_id, save_feed_image
from .feed_jobs import enqueue_library
from .feed_models import FeedItem, FeedRead, FeedSource, PublisherArticle, RecentFeedView, Subscription
from .feeds import (ArticleImage, SourceReference, SubscriptionInput, add_subscription,
                    lock_subscriptions, require_subscription_capacity)
from .guardrails import MIB, require_blob_capacity, require_private_entry_capacity, spend_budget, spool_upload
from .library import PageBookmark, PositionInput, filename, identity, insert_item
from .library_models import DocumentBookmark, DocumentObject, LibraryItem, LibraryPosition, ReadingState, RecentLibraryView
from .organization import ITEMS, FolderInput, Kind, ItemNotes, OrganizationView, TagInput, lock_organization, store_folder, store_tag
from .organization_models import Folder, Tag
from .publisher import ReaderNode
from .reader import ReaderPosition
from .reader_models import ReadingProgress
from .recent_views import RECENT_VIEW_LIMIT, trim_recent_views
from .virtual_feeds import create_virtual

router = APIRouter(prefix="/api/account/data")
logger = logging.getLogger(__name__)
MAX_UPLOAD = 4 * 1024**3
MAX_EXPANDED = 8 * 1024**3
MAX_METADATA = 64 * 1024**2
CHUNK = 1024**2
DOCUMENT_PATH = re.compile(r"documents/[0-9a-f-]{36}\.(pdf|epub)")
FEED_IMAGE_PATH = re.compile(r"feed-images/[0-9a-f-]{36}\.png")
ShortTitle = Annotated[str, Field(max_length=300)]
Text = Annotated[str, Field(max_length=2_000_000)]
URL = Annotated[str, Field(max_length=2048)]
ReaderContent = list[str | ReaderNode]
Format = Literal["plain", "markdown"]


class Manifest(BaseModel):
    version: Literal[1]
    section: Kind


class RestoreResult(BaseModel):
    restored: int = 0
    skipped: int = 0


class Placed(BaseModel):
    id: UUID
    folder_id: UUID | None = None
    created_at: AwareDatetime


class ArchivedBookmark(Placed, BookmarkInput):
    notes: ItemNotes = ""
    folder_position: int | None = Field(default=None, ge=0, le=2_147_483_647)


class ItemTag(BaseModel):
    item_id: UUID
    tag_id: UUID


class ArchivedSource(BaseModel):
    id: UUID
    is_virtual: bool
    requested_url: URL
    title: ShortTitle | None = None


class ArchivedSubscription(Placed):
    source_id: UUID
    title_override: ShortTitle | None = None
    open_original: bool
    use_reader_view: bool
    use_browser_session: bool


class ArchivedEntry(BaseModel):
    id: UUID
    source_id: UUID
    external_id: Annotated[str, Field(min_length=1, max_length=64)]
    title: Annotated[str, Field(max_length=500)]
    author: ShortTitle
    original_url: URL | None = None
    thumbnail_url: URL | None = None
    images: Annotated[list[ArticleImage], Field(max_length=100)] = Field(default_factory=list)
    body: Text
    body_format: Format = "plain"
    source_references: Annotated[list[SourceReference], Field(max_length=100)] = Field(default_factory=list)
    idempotency_key: Annotated[str, Field(max_length=128)] | None = None
    published_at: AwareDatetime | None = None
    sort_at: AwareDatetime
    received_at: AwareDatetime


class ArchivedRead(BaseModel):
    item_id: UUID
    read_at: AwareDatetime


class ArchivedView(BaseModel):
    item_id: UUID
    viewed_at: AwareDatetime


class ArchivedFeedPosition(ReaderPosition):
    item_id: UUID


class ArchivedPublisherText(BaseModel):
    item_id: UUID
    original_url: URL
    body: Text | None
    content: ReaderContent | None
    requested_at: AwareDatetime
    finished_at: AwareDatetime | None


class ArchivedSave(Placed):
    folder_position: int | None = Field(default=None, ge=0, le=2_147_483_647)
    notes: ItemNotes = ""
    title_edited: bool = False
    reading_state: ReadingState = "unopened"
    archived: bool = False
    feed_item_id: UUID | None = None
    identity: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")] | None = None
    original_url: URL | None = None
    title: ShortTitle
    author: ShortTitle | None = None
    source_title: ShortTitle | None = None
    excerpt: Text | None = None
    body: Text | None = None
    body_format: Format = "plain"
    content: ReaderContent | None = None
    status: Literal["pending", "ready", "unavailable"]
    refresh_status: Literal["pending", "succeeded", "failed"] | None = None


class ArchivedDocument(BaseModel):
    item_id: UUID
    kind: Literal["pdf", "epub"]
    filename: Annotated[str, Field(max_length=255)]
    size: Annotated[int, Field(gt=0, le=MAX_DOCUMENT)]


class ArchivedLibraryPosition(PositionInput):
    item_id: UUID


class ArchivedPageBookmark(PageBookmark):
    item_id: UUID
    key: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    created_at: AwareDatetime


def read_metadata(archive: ZipFile, name: str, model, *, many: bool = False):
    with archive.open(name) as entry:
        raw = entry.read(MAX_METADATA + 1)
    if len(raw) > MAX_METADATA or b"\\u0000" in raw:
        raise ValueError("Invalid metadata")
    return TypeAdapter(list[model] if many else model).validate_json(raw)


def records(archive: ZipFile, name: str, model):
    rows = read_metadata(archive, name, model, many=True)
    if "id" in model.model_fields and len({row.id for row in rows}) != len(rows):
        raise ValueError("Duplicate record ID")
    return rows


def checked_url(value: str | None):
    return BookmarkInput(url=value).url if value is not None else None


def restore_organization(db: Session, account: str, kind: Kind, backup: OrganizationView):
    folders = {}
    tags = {}
    by_parent = defaultdict(list)
    for folder in backup.folders:
        by_parent[folder.parent_id].append(folder)
    existing = {(row.parent_id, row.name_key): row.id for row in db.scalars(
        select(Folder).where(Folder.account == account, Folder.kind == kind))}
    pending = [(folder, None) for folder in by_parent[None]]
    while pending:
        row, parent = pending.pop()
        if row.id in folders:
            raise ValueError("Duplicate folder ID")
        data = FolderInput(name=row.name, parent_id=parent)
        key = (parent, data.name.casefold())
        folder = existing.get(key)
        if folder is None:
            folder = store_folder(db, account, kind, data).id
            existing[key] = folder
        folders[row.id] = folder
        pending.extend((child, folder) for child in by_parent[row.id])
    if len(folders) != len(backup.folders):
        raise ValueError("Invalid folder tree")
    existing_tags = {row.name_key: row.id for row in db.scalars(
        select(Tag).where(Tag.account == account, Tag.kind == kind))}
    for row in backup.tags:
        data = TagInput(name=row.name)
        key = data.name.casefold()
        if key not in existing_tags:
            existing_tags[key] = store_tag(db, account, kind, data).id
        tags[row.id] = existing_tags[key]
    return folders, tags


def restore_bookmarks(archive, db, account, folders):
    added = {}
    rows = records(archive, "bookmarks.json", ArchivedBookmark)
    for row in rows:
        folder = folders[row.folder_id] if row.folder_id else None
        item = db.scalar(insert(Bookmark).values(
            account=account, url=row.url, title=row.title, notes=row.notes, folder_id=folder, created_at=row.created_at,
            folder_position=row.folder_position,
        ).on_conflict_do_nothing(constraint="uq_bookmarks_account_url_folder").returning(Bookmark.id))
        if item:
            added[row.id] = item
    return added, len(rows)


def restore_subscriptions(archive, db, account, folders):
    lock_subscriptions(db, account)
    sources = {row.id: row for row in records(archive, "sources.json", ArchivedSource)}
    mapped = {}
    added = {}
    rows = records(archive, "subscriptions.json", ArchivedSubscription)
    for row in rows:
        source = sources[row.source_id]
        folder = folders[row.folder_id] if row.folder_id else None
        values = row.model_dump(exclude={"id", "source_id", "folder_id"})
        if source.is_virtual:
            view, created = create_virtual(db, account, source.title or "Virtual feed")
            subscription = db.get(Subscription, view.id)
            target_source = subscription.source_id
            if created:
                subscription.folder_id = folder
                for key, value in values.items():
                    setattr(subscription, key, value)
                db.flush()
                added[row.id] = subscription.id
            elif subscription.folder_id != folder and not db.scalar(select(Subscription.id).where(
                Subscription.account == account, Subscription.source_id == target_source, Subscription.folder_id == folder,
            )):
                require_subscription_capacity(db, account)
                placement = Subscription(account=account, source_id=target_source, folder_id=folder, **values)
                db.add(placement)
                db.flush()
                added[row.id] = placement.id
        else:
            url = SubscriptionInput(url=source.requested_url).url
            target_source = db.scalar(select(FeedSource.id).where(FeedSource.requested_url == url))
            existing = target_source and db.scalar(select(Subscription.id).where(
                Subscription.account == account, Subscription.source_id == target_source, Subscription.folder_id == folder,
            ))
            if not existing:
                require_subscription_capacity(db, account)
                subscription, target = add_subscription(db, account, url, folder_id=folder)
                values["title_override"] = row.title_override or source.title or feed_url(url).host
                for key, value in values.items():
                    setattr(subscription, key, value)
                added[row.id] = subscription.id
                target_source = target.id
        mapped[source.id] = (target_source, source.is_virtual)
    return mapped, added, len(rows)


def restore_entry_images(archive, db, account, row, source, virtual, item_id, restored, stored):
    images, urls = [], {}
    for image in row.images:
        original = image.url
        image_id = attached_image_id(original, row.id) if virtual else None
        if image_id:
            key = (source, image_id)
            if key not in restored:
                data = archive.read(f"feed-images/{image_id}.png")
                restored[key] = save_feed_image(db, account, source, data, stored=stored)[0].id
            url = article_image_path(item_id, restored[key])
        else:
            url = checked_url(original)
        urls[original] = url
        images.append(image.model_dump(mode="json") | {"url": url})
    thumbnail = urls.get(row.thumbnail_url) or checked_url(row.thumbnail_url)
    return images, thumbnail


def restore_recent_views(archive, db, account, model, items):
    if "recent-views.json" not in archive.namelist():
        return
    views = records(archive, "recent-views.json", ArchivedView)
    if len(views) > RECENT_VIEW_LIMIT:
        raise ValueError("Too many recent views")
    for view in views:
        if view.item_id in items:
            db.execute(insert(model).values(
                account=account, item_id=items[view.item_id], viewed_at=view.viewed_at,
            ).on_conflict_do_nothing())
    trim_recent_views(db, model, account)


def restore_feeds(archive, db, account, folders, stored):
    sources, added, total = restore_subscriptions(archive, db, account, folders)
    virtual_sources = {source for source, virtual in sources.values() if virtual}
    db.scalars(select(FeedSource.id).where(FeedSource.id.in_(virtual_sources))
               .order_by(FeedSource.id).with_for_update()).all()
    items = {}
    private = set()
    restored_images = {}
    for row in records(archive, "entries.json", ArchivedEntry):
        source, virtual = sources[row.source_id]
        existing = db.scalar(select(FeedItem.id).where(
            FeedItem.source_id == source, FeedItem.external_id == row.external_id,
            FeedItem.restore_account.in_(("", account)),
        ).order_by(FeedItem.restore_account.desc()).limit(1))
        if existing:
            items[row.id] = existing
            continue
        require_private_entry_capacity(db, account)
        item_id = uuid4()
        images, thumbnail = restore_entry_images(archive, db, account, row, source, virtual, item_id, restored_images, stored)
        values = row.model_dump(mode="json", include={"source_references"})
        for ref in row.source_references:
            checked_url(ref.url)
        entry = FeedItem(
            **row.model_dump(exclude={"id", "source_id", "original_url", "thumbnail_url", "images", "source_references"}),
            **values, original_url=checked_url(row.original_url), thumbnail_url=thumbnail, images=images,
            id=item_id, source_id=source, restore_account="" if virtual else account,
        )
        db.add(entry)
        db.flush()
        items[row.id] = entry.id
        private.add(row.id)
    for name, schema, model in (
        ("read-status.json", ArchivedRead, FeedRead), ("reading-progress.json", ArchivedFeedPosition, ReadingProgress),
    ):
        for row in records(archive, name, schema):
            if row.item_id in items:
                db.execute(insert(model).values(
                    **row.model_dump(exclude={"item_id"}), account=account, item_id=items[row.item_id],
                ).on_conflict_do_nothing())
    restore_recent_views(archive, db, account, RecentFeedView, items)
    for row in records(archive, "publisher-text.json", ArchivedPublisherText):
        if row.item_id in private and row.finished_at:
            db.add(PublisherArticle(
                **row.model_dump(exclude={"item_id", "original_url"}),
                original_url=checked_url(row.original_url), item_id=items[row.item_id],
            ))
    return added, total


def copy_document(archive: ZipFile, document: ArchivedDocument, file):
    key = f"documents/{document.item_id}.{document.kind}"
    if archive.getinfo(key).file_size != document.size:
        raise ValueError("Document size mismatch")
    digest = hashlib.sha256(b"upload:")
    with archive.open(key) as original:
        while chunk := original.read(CHUNK):
            digest.update(chunk)
            file.write(chunk)
    file.seek(0)
    if document_kind(file) != document.kind:
        raise ValueError("Document format mismatch")
    return digest.hexdigest()


def restore_save(db, archive, account, row: ArchivedSave, folder, document, stored):
    original = checked_url(row.original_url)
    values = row.model_dump(exclude={"id", "original_url", "feed_item_id", "folder_id", "identity"})
    if values["refresh_status"] == "pending":
        values["refresh_status"] = None
    with SpooledTemporaryFile(max_size=CHUNK) as file:
        if document:
            if not document_storage_enabled():
                raise HTTPException(503, "Document storage is unavailable on this server.")
            upload_key = copy_document(archive, document, file)
        if original:
            try:
                key = identity(str(feed_url(original)))
            except FeedError:
                if row.feed_item_id:
                    key = identity(f"feed:{row.feed_item_id}")
                elif row.status == "unavailable" and not document:
                    key = identity(original)
                else:
                    raise
        elif row.feed_item_id:
            key = identity(f"feed:{row.feed_item_id}")
        else:
            key = upload_key if document else row.identity or identity(f"restore:{row.id}")
        if row.status == "pending" and not original:
            values["status"] = "ready" if row.body or row.excerpt or document else "unavailable"
        item, created = insert_item(db, account, key, **values, folder_id=folder, original_url=original)
        if not created:
            return None
        if document:
            if document.size > settings().max_upload_mib * MIB:
                raise HTTPException(413, "A document in this backup exceeds the document upload limit.")
            require_blob_capacity(db, account, document.size)
            stored.append(item.id)
            store_document(item.id, file, document.size)
            db.add(DocumentObject(item_id=item.id, kind=document.kind,
                                  filename=filename(document.filename, document.kind), size=document.size))
        elif item.status == "pending":
            spend_budget(db, account, "library_fetch")
            enqueue_library(db, item.id)
        return item.id


def restore_library(archive, db, account, folders, stored):
    added = {}
    rows = records(archive, "saved-items.json", ArchivedSave)
    documents = {row.item_id: row for row in records(archive, "documents.json", ArchivedDocument)}
    for row in rows:
        folder = folders[row.folder_id] if row.folder_id else None
        item_id = restore_save(db, archive, account, row, folder, documents.get(row.id), stored)
        if item_id:
            added[row.id] = item_id
    db.flush()
    restore_recent_views(archive, db, account, RecentLibraryView, added)
    for row in records(archive, "reading-progress.json", ArchivedLibraryPosition):
        if row.item_id in added:
            kind = documents[row.item_id].kind if row.item_id in documents else "article"
            if row.location.kind != kind:
                raise ValueError("Reading position format mismatch")
            db.add(LibraryPosition(**row.model_dump(exclude={"item_id"}), item_id=added[row.item_id]))
    for row in records(archive, "page-bookmarks.json", ArchivedPageBookmark):
        if row.item_id in added:
            if row.item_id not in documents or row.location.kind != documents[row.item_id].kind:
                raise ValueError("Page bookmark format mismatch")
            db.add(DocumentBookmark(**row.model_dump(exclude={"item_id"}), item_id=added[row.item_id]))
    return added, len(rows)


def validate_archive(archive: ZipFile, kind: Kind):
    names = set()
    expanded = 0
    expanded_limit = min(MAX_EXPANDED, settings().max_restore_mib * MIB * 2)
    for entry in archive.infolist():
        name = entry.filename
        expanded += entry.file_size
        document = kind == "read-later" and DOCUMENT_PATH.fullmatch(name)
        feed_image = kind == "feeds" and FEED_IMAGE_PATH.fullmatch(name)
        limit = MAX_DOCUMENT if document else MAX_STORED_IMAGE if feed_image else MAX_METADATA
        if (name in names or len(names) >= 25_000 or expanded > expanded_limit or entry.file_size > limit
            or entry.flag_bits & 1 or ("/" in name and not (document or feed_image)) or "\\" in name):
            raise ValueError("Invalid archive entry")
        names.add(name)
    manifest = read_metadata(archive, "manifest.json", Manifest)
    if manifest.section != kind:
        raise HTTPException(422, f"Choose a Reader Station backup for {kind.replace('-', ' ')}.")


def restore_archive(file, account: str, kind: Kind) -> RestoreResult:
    stored = []
    try:
        with ZipFile(file) as archive, Session(engine()) as db:
            validate_archive(archive, kind)
            lock_organization(db, account, kind)
            try:
                org = read_metadata(archive, "organization.json", OrganizationView)
                folders, tags = restore_organization(db, account, kind, org)
                if kind == "feeds":
                    added, total = restore_feeds(archive, db, account, folders, stored)
                elif kind == "bookmarks":
                    added, total = restore_bookmarks(archive, db, account, folders)
                else:
                    added, total = restore_library(archive, db, account, folders, stored)
                _, links = ITEMS[kind]
                for row in records(archive, "item-tags.json", ItemTag):
                    if row.item_id in added:
                        db.execute(insert(links).values(item_id=added[row.item_id], tag_id=tags[row.tag_id])
                                   .on_conflict_do_nothing())
                db.flush()
            except Exception:
                db.rollback()
                for document_id in stored:
                    try:
                        remove_document(document_id)
                    except (BotoCoreError, ClientError, OSError) as error:
                        logger.warning("Could not clean up a failed restore object (%s)", type(error).__name__)
                raise
            db.commit()
            return RestoreResult(restored=len(added), skipped=total - len(added))
    except (BadZipFile, EOFError, zlib.error, FeedError, KeyError, ValueError, ValidationError,
            DataError, IntegrityError, NotImplementedError):
        raise HTTPException(422, "This backup is invalid or exceeds the restore limits.") from None
    except (BotoCoreError, ClientError, OSError):
        raise HTTPException(503, "Could not restore the backup from storage. Try again.") from None


@router.post("/{kind}/restore", max_body_size=MAX_UPLOAD)
async def restore_backup(kind: Kind, request: Request, viewer=Depends(viewer_session)) -> RestoreResult:
    limit = min(MAX_UPLOAD, settings().max_restore_mib * MIB)
    async with spool_upload(request, viewer[0], "restore", limit) as (file, _):
        return await run_in_threadpool(restore_archive, file, viewer[0], kind)
