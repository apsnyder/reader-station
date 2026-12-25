import json
from datetime import UTC, datetime
from tempfile import TemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from .agent_models import AgentCredential
from .auth import viewer_session
from .db import Bookmark, engine, get_db
from .document_storage import open_document
from .feed_images import attached_image_id, feed_image_ids
from .feed_jobs import enqueue_document_removal
from .feed_models import FeedDiscovery, FeedImage, FeedItem, FeedRead, FeedSource, PublisherArticle, RecentFeedView, Subscription
from .feeds import lock_subscriptions, timeline_items
from .interchange import export_section
from .library import remove_saved
from .library_models import DocumentBookmark, DocumentObject, LibraryItem, LibraryPosition, RecentLibraryView
from .organization import ITEMS, Kind, list_organization, lock_organization
from .reader_models import ReadingProgress

router = APIRouter(prefix="/api/account/data")


class AccountTotals(BaseModel):
    feed_subscriptions: int
    bookmarks: int
    read_later_items: int


@router.get("")
def account_totals(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> AccountTotals:
    account = viewer[0]
    subscriptions, bookmarks, saved = db.execute(select(*(
        select(func.count()).select_from(model).where(model.account == account).scalar_subquery()
        for model in (Subscription, Bookmark, LibraryItem)
    ))).one()
    return AccountTotals(feed_subscriptions=subscriptions, bookmarks=bookmarks, read_later_items=saved)


def remove_feed_data(db: Session, account: str):
    lock_subscriptions(db, account)
    subscriptions = select(Subscription).where(Subscription.account == account)
    # Match publishing's lock order before cascading deletion to restricted credentials.
    db.scalars(select(AgentCredential.id).where(AgentCredential.feed_id.in_(subscriptions.with_only_columns(Subscription.id)))
               .order_by(AgentCredential.id).with_for_update()).all()
    subscribed = subscriptions.with_only_columns(Subscription.source_id)
    sources = list(db.scalars(select(FeedSource.id).where(FeedSource.id.in_(subscribed))
                              .order_by(FeedSource.id).with_for_update()))
    db.execute(delete(Subscription).where(Subscription.account == account))
    for model in (FeedRead, ReadingProgress, RecentFeedView, FeedDiscovery):
        db.execute(delete(model).where(model.account == account))
    db.execute(delete(FeedItem).where(FeedItem.restore_account == account))
    unused = select(FeedSource.id).where(
        FeedSource.id.in_(sources), ~exists().where(Subscription.source_id == FeedSource.id),
    )
    for image_id in feed_image_ids(db, unused):
        enqueue_document_removal(db, image_id)
    db.execute(delete(FeedSource).where(FeedSource.id.in_(unused)))


def remove_account_section(db: Session, account: str, kind: Kind):
    lock_organization(db, account, kind)
    if kind == "feeds":
        remove_feed_data(db, account)
    elif kind == "bookmarks":
        db.execute(delete(Bookmark).where(Bookmark.account == account))
    else:
        items = db.scalars(select(LibraryItem).where(LibraryItem.account == account)
                           .order_by(LibraryItem.id).with_for_update()).all()
        for item in items:
            remove_saved(db, item)


@router.delete("/{kind}", status_code=204)
def delete_account_data(kind: Kind, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    remove_account_section(db, viewer[0], kind)
    db.commit()
    return Response(status_code=204)


def write_records(archive: ZipFile, name: str, db: Session, model, statement):
    columns = [column for column in model.__table__.columns
               if column.key not in {"account", "published_by", "restore_account", "read_batch_id"}]
    write_rows(archive, name, db, statement.with_only_columns(*columns))


def write_rows(archive: ZipFile, name: str, db: Session, statement):
    rows = db.execute(statement.execution_options(yield_per=100)).mappings()
    with archive.open(name, "w", force_zip64=True) as output:
        output.write(b"[")
        for index, row in enumerate(rows):
            if index:
                output.write(b",\n")
            output.write(json.dumps(jsonable_encoder(dict(row)), ensure_ascii=False).encode())
        output.write(b"]\n")


def write_object(archive: ZipFile, name: str, object_id, expected_size: int):
    with open_document(object_id) as original, archive.open(name, "w", force_zip64=True) as copy:
        size = 0
        while chunk := original.read(1024 * 1024):
            size += len(chunk)
            copy.write(chunk)
        if size != expected_size:
            raise OSError("Stored object size changed")


def write_feed_images(archive: ZipFile, db: Session, entries):
    exported = set()
    rows = entries.with_only_columns(FeedItem.id, FeedItem.source_id, FeedItem.images).execution_options(yield_per=100)
    for item_id, source_id, images in db.execute(rows):
        for image in images:
            image_id = attached_image_id(image["url"], item_id)
            if not image_id or image_id in exported:
                continue
            stored = db.get(FeedImage, image_id)
            if stored is None or stored.source_id != source_id:
                raise OSError("Stored article image is unavailable")
            write_object(archive, f"feed-images/{image_id}.png", image_id, stored.size)
            exported.add(image_id)


def write_section(archive: ZipFile, db: Session, account: str, kind: Kind):
    model, links = ITEMS[kind]
    owned = select(model).where(model.account == account)
    item_ids = owned.with_only_columns(model.id)
    organization = list_organization(db, account, kind)
    archive.writestr("organization.json", organization.model_dump_json())
    write_rows(archive, "item-tags.json", db, select(links).where(links.c.item_id.in_(item_ids)))

    if kind in ("feeds", "bookmarks"):
        body, filename, _ = export_section(db, account, kind)
        archive.writestr(filename, body)

    if kind == "bookmarks":
        write_records(archive, "bookmarks.json", db, Bookmark, owned)
    elif kind == "feeds":
        source_ids = owned.with_only_columns(Subscription.source_id)
        entries = select(FeedItem).where(FeedItem.source_id.in_(source_ids), timeline_items(account))
        entry_ids = entries.with_only_columns(FeedItem.id)
        write_records(archive, "subscriptions.json", db, Subscription, owned)
        write_records(archive, "sources.json", db, FeedSource, select(FeedSource).where(FeedSource.id.in_(source_ids)))
        write_records(archive, "entries.json", db, FeedItem, entries)
        write_feed_images(archive, db, entries)
        for name, record in (("read-status.json", FeedRead), ("reading-progress.json", ReadingProgress),
                             ("recent-views.json", RecentFeedView)):
            write_records(archive, name, db, record, select(record).where(record.account == account))
        write_records(archive, "publisher-text.json", db, PublisherArticle,
                      select(PublisherArticle).where(PublisherArticle.item_id.in_(entry_ids)))
    else:
        write_records(archive, "saved-items.json", db, LibraryItem, owned)
        for name, record in (("documents.json", DocumentObject), ("reading-progress.json", LibraryPosition),
                             ("page-bookmarks.json", DocumentBookmark), ("recent-views.json", RecentLibraryView)):
            write_records(archive, name, db, record, select(record).where(record.item_id.in_(item_ids)))
        for document in db.scalars(select(DocumentObject).where(DocumentObject.item_id.in_(item_ids)).execution_options(yield_per=100)):
            write_object(archive, f"documents/{document.item_id}.{document.kind}", document.item_id, document.size)


@router.get("/{kind}/backup", response_class=StreamingResponse)
def download_backup(kind: Kind, viewer=Depends(viewer_session)):
    output = TemporaryFile()
    filename = f"reader-station-{kind}-{datetime.now(UTC).date()}.zip"
    try:
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps({"version": 1, "section": kind}))
            with Session(engine().execution_options(isolation_level="REPEATABLE READ")) as db:
                write_section(archive, db, viewer[0], kind)
        size = output.tell()
        output.seek(0)
    except (BotoCoreError, ClientError, OSError):
        output.close()
        raise HTTPException(503, "Could not complete this backup. Try again before deleting your data.") from None
    except BaseException:
        output.close()
        raise
    return StreamingResponse(iter(lambda: output.read(1024 * 1024), b""), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                      "Content-Length": str(size)},
                             background=BackgroundTask(output.close))
