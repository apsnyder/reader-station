import asyncio
import random
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import UUID

from procrastinate import App, Blueprint, PsycopgConnector, RetryStrategy
import httpx
from lxml import etree
from sqlalchemy import delete, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .config import settings
from .db import engine
from .feed_catalog import catalog_candidates
from .feed_discovery import discover_favicon, discover_feed_urls
from .feed_fetch import FeedError, OriginBusy, fetch
from .feed_models import FeedDiscovery, FeedItem, FeedSource, PublisherArticle, Subscription
from .library_models import LibraryItem
from .publisher import fetch_page
from .reader_accounts import account_disabled, active_account

tasks = Blueprint()
POLL_TASK = "reader_station.poll_feed"
EXTRACT_TASK = "reader_station.extract_article"
DISCOVERY_TASK = "reader_station.discover_feeds"
LIBRARY_TASK = "reader_station.capture_saved"
LIBRARY_REFRESH_TASK = "reader_station.refresh_saved"
DELETE_DOCUMENT_TASK = "reader_station.delete_document"
QUEUE = "feeds"
FEED_SNAPSHOT_LOCK = 1381184590


def enqueue(db: Session, source_id: UUID):
    return enqueue_job(db, POLL_TASK, f"feed:{source_id}", "source_id", source_id, 0)


def enqueue_extraction(db: Session, item_id: UUID):
    return enqueue_job(db, EXTRACT_TASK, f"article:{item_id}", "item_id", item_id, -10)


def enqueue_discovery(db: Session, discovery_id: UUID):
    return enqueue_job(db, DISCOVERY_TASK, f"discovery:{discovery_id}", "discovery_id", discovery_id, 5)


def enqueue_library(db: Session, item_id: UUID):
    return enqueue_job(db, LIBRARY_TASK, f"saved:{item_id}", "item_id", item_id, -5)


def enqueue_library_refresh(db: Session, item_id: UUID):
    return enqueue_job(db, LIBRARY_REFRESH_TASK, f"refresh-saved:{item_id}", "item_id", item_id, -5)


def enqueue_document_removal(db: Session, item_id: UUID):
    return enqueue_job(db, DELETE_DOCUMENT_TASK, f"delete-document:{item_id}", "item_id", item_id, -20)


def enqueue_job(db: Session, task: str, lock: str, argument: str, identifier: UUID, priority: int):
    # Use the function installed by the job schema migration so writes and wakeups commit together.
    return db.execute(text("""
        SELECT procrastinate_defer_jobs_v2(ARRAY[
            ROW(:queue, :task, :priority, :lock, :lock,
                jsonb_build_object(CAST(:argument AS text), CAST(:identifier AS text)), NULL, 'mutex')::procrastinate_job_to_defer_v2
        ])
        WHERE NOT EXISTS (
            SELECT 1 FROM procrastinate_jobs WHERE queueing_lock = :lock AND status IN ('todo', 'doing')
        )
    """), {"queue": QUEUE, "task": task, "lock": lock, "argument": argument,
           "identifier": str(identifier), "priority": priority}).first() is not None


@lru_cache
def worker_app():
    connection = PsycopgConnector(conninfo=settings().database_url.get_secret_value(), min_size=1)
    app = App(connector=connection)
    app.add_tasks_from(tasks, namespace="")
    return app


def active_source():
    return (~FeedSource.is_virtual) & exists().where(
        Subscription.source_id == FeedSource.id, active_account(Subscription.account),
    )


@tasks.periodic(cron="* * * * *")
@tasks.task(name="reader_station.schedule_feeds", queue="feeds", queueing_lock="schedule-feeds", pass_context=True)
async def schedule_feeds(context, timestamp: int):
    manager = context.app.job_manager
    for task in (POLL_TASK, EXTRACT_TASK, DISCOVERY_TASK, LIBRARY_TASK, DELETE_DOCUMENT_TASK):
        for job in await manager.get_stalled_jobs(queue=QUEUE, task_name=task, seconds_since_heartbeat=60):
            await manager.retry_job(job)
    await asyncio.to_thread(enqueue_due)



@tasks.periodic(cron="0 3 * * *")
@tasks.task(name="reader_station.prune_feed_jobs", queue="feeds", queueing_lock="prune-feed-jobs", pass_context=True)
async def prune_feed_jobs(context, timestamp: int):
    await context.app.job_manager.delete_old_jobs(
        nb_hours=168, queue=QUEUE, include_failed=True, include_cancelled=True, include_aborted=True,
    )
    await asyncio.to_thread(prune_discoveries)


def prune_discoveries():
    with Session(engine()) as db, db.begin():
        db.execute(delete(FeedDiscovery).where(FeedDiscovery.requested_at < datetime.now(UTC) - timedelta(days=1)))


@tasks.task(name=DISCOVERY_TASK, queue=QUEUE)
def discover_feeds(discovery_id: str):
    key = UUID(discovery_id)
    with Session(engine()) as db:
        row = db.get(FeedDiscovery, key)
        if row is None or row.finished_at is not None:
            return
        if account_disabled(db, row.account):
            row.finished_at = datetime.now(UTC)
            row.error = "This Reader account is suspended."
            db.commit()
            return
        url, requested = row.url, row.requested_at
        candidates = catalog_candidates(db, url)
    error = None
    found = []
    try:
        found = asyncio.run(discover_feed_urls(url, origin_lock, candidates))
    except FeedError as problem:
        error = str(problem)
    except OriginBusy:
        error = "The website is already being checked. Try again shortly."
    except (httpx.HTTPError, ValueError):
        error = "The website could not be checked."
    with Session(engine()) as db, db.begin():
        db.execute(update(FeedDiscovery).where(
            FeedDiscovery.id == key, FeedDiscovery.requested_at == requested,
        ).values(feeds=found, error=error, finished_at=datetime.now(UTC)))


@tasks.task(name=EXTRACT_TASK, queue=QUEUE)
def extract_article(item_id: str):
    key = UUID(item_id)
    with Session(engine()) as db:
        claim = db.execute(select(PublisherArticle.original_url, PublisherArticle.requested_at).join(
            FeedItem, FeedItem.id == PublisherArticle.item_id,
        ).where(
            PublisherArticle.item_id == key, PublisherArticle.finished_at.is_(None),
            PublisherArticle.original_url == FeedItem.original_url,
            exists().where(Subscription.source_id == FeedItem.source_id, active_account(Subscription.account),
                           or_(FeedItem.restore_account == "", FeedItem.restore_account == Subscription.account)),
        )).one_or_none()
    if claim is None:
        # A suspended account may have queued extraction before suspension.
        # Clear the pending job only if no active subscriber still needs it.
        with Session(engine()) as db, db.begin():
            db.execute(update(PublisherArticle).where(
                PublisherArticle.item_id == key, PublisherArticle.finished_at.is_(None),
                ~exists(select(1).select_from(Subscription).join(FeedItem, FeedItem.source_id == Subscription.source_id)
                        .where(FeedItem.id == key, active_account(Subscription.account),
                               or_(FeedItem.restore_account == "", FeedItem.restore_account == Subscription.account))),
            ).values(finished_at=datetime.now(UTC)))
        return
    url, requested_at = claim
    try:
        page = asyncio.run(fetch_page(url, origin_lock))
    except (FeedError, OriginBusy, TimeoutError, httpx.HTTPError, etree.LxmlError, ValueError):
        page = None
    with Session(engine()) as db, db.begin():
        db.execute(update(PublisherArticle).where(
            PublisherArticle.item_id == key, PublisherArticle.requested_at == requested_at,
        ).values(
            body=page.body if page else PublisherArticle.body,
            content=page.model_dump(exclude_none=True)["content"] if page else [],
            finished_at=datetime.now(UTC),
        ))


LIBRARY_RETRIES = 3


def library_job_allowed(item_id: UUID, *, refresh: bool = False) -> bool:
    with Session(engine()) as db, db.begin():
        item = db.get(LibraryItem, item_id, with_for_update=True)
        if item is None:
            return False
        if not account_disabled(db, item.account):
            return True
        if refresh and item.refresh_status == "pending":
            item.refresh_status = "failed"
        elif not refresh and item.status == "pending":
            item.status = "ready" if item.body or item.excerpt else "unavailable"
        return False


@tasks.task(name=LIBRARY_TASK, queue=QUEUE, pass_context=True,
            retry=RetryStrategy(max_attempts=LIBRARY_RETRIES, exponential_wait=5))
def capture_library_item(context, item_id: str):
    from .library import capture_saved
    key = UUID(item_id)
    if library_job_allowed(key):
        capture_saved(key, final_attempt=context.job.attempts >= LIBRARY_RETRIES)


@tasks.task(name=LIBRARY_REFRESH_TASK, queue=QUEUE, pass_context=True,
            retry=RetryStrategy(max_attempts=LIBRARY_RETRIES, exponential_wait=5))
def refresh_library_item(context, item_id: str):
    from .library import refresh_saved
    key = UUID(item_id)
    if library_job_allowed(key, refresh=True):
        refresh_saved(key, final_attempt=context.job.attempts >= LIBRARY_RETRIES)


@tasks.task(name=DELETE_DOCUMENT_TASK, queue=QUEUE, retry=RetryStrategy(max_attempts=4, exponential_wait=5))
def delete_document_object(item_id: str):
    from .document_storage import remove_document
    remove_document(UUID(item_id))


def enqueue_due():
    with Session(engine()) as db, db.begin():
        ids = db.scalars(select(FeedSource.id).where(
            FeedSource.next_poll_at <= datetime.now(UTC), active_source(),
        ).order_by(FeedSource.next_poll_at).limit(100).with_for_update(skip_locked=True)).all()
        for source_id in ids:
            enqueue(db, source_id)


@asynccontextmanager
async def origin_lock(host: str):
    # The transaction-scoped lock releases if the worker or connection dies.
    with engine().begin() as connection:
        allowed = connection.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:host, 2042))"),
                                    {"host": host})
        if not allowed:
            raise OriginBusy
        yield


@tasks.task(name=POLL_TASK, queue=QUEUE)
def poll_feed(source_id: str):
    key = UUID(source_id)
    now = datetime.now(UTC)
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(
            FeedSource.id == key, FeedSource.next_poll_at <= now, active_source(),
        ).with_for_update())
        if source is None:
            return
        source.last_attempt_at = now
        requested_url = source.requested_url
        poll_url = source.poll_url
        cached_url = source.feed_url
        favicon = source.favicon_url
        validators = {header: value for header, value in (
            ("If-None-Match", source.etag), ("If-Modified-Since", source.last_modified),
        ) if value}

    try:
        downloaded, parsed, discovered_url = asyncio.run(fetch(requested_url, poll_url, cached_url, validators, origin_lock))
    except OriginBusy:
        with Session(engine()) as db, db.begin():
            source = db.get(FeedSource, key, with_for_update=True)
            if source:
                source.next_poll_at = datetime.now(UTC) + timedelta(seconds=random.randint(15, 45))
        return
    except FeedError as error:
        with Session(engine()) as db, db.begin():
            source = db.get(FeedSource, key, with_for_update=True)
            if source:
                source.failures = min(source.failures + 1, 10)
                source.error = str(error)
                delay = min(3600, 60 * 2 ** (source.failures - 1))
                source.next_poll_at = datetime.now(UTC) + timedelta(seconds=delay + random.randint(0, 15))
        return

    if parsed and parsed.icon:
        favicon = parsed.icon
    elif not favicon:
        favicon = asyncio.run(discover_favicon(downloaded.url, origin_lock))

    with Session(engine()) as db, db.begin():
        if parsed and parsed.entries:
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": FEED_SNAPSHOT_LOCK})
        received_at = db.scalar(select(func.clock_timestamp()))
        source = db.get(FeedSource, key, with_for_update=True)
        if source is None:
            return
        source.favicon_url = favicon
        if parsed:
            source.feed_url = str(downloaded.url)
            source.poll_url = discovered_url
            source.kind, source.title, entries = parsed.kind, parsed.title, parsed.entries
            if entries:
                statement = insert(FeedItem).values([{
                    "source_id": key, "external_id": entry.external_id, "title": entry.title,
                    "author": entry.author, "original_url": entry.url, "body": entry.body,
                    "thumbnail_url": entry.thumbnail_url, "images": entry.images,
                    "published_at": entry.published_at, "sort_at": min(entry.published_at or received_at, received_at),
                    "received_at": received_at,
                } for entry in entries])
                # Preserve first receipt, sort position and item identity on retries and edits.
                db.execute(statement.on_conflict_do_update(
                    index_elements=["source_id", "external_id", "restore_account"],
                    set_={name: getattr(statement.excluded, name)
                          for name in ("title", "author", "original_url", "body", "published_at", "thumbnail_url", "images")},
                ))
        for attribute, header, limit in (("etag", "etag", 1024), ("last_modified", "last-modified", 128)):
            value = downloaded.headers.get(header)
            if value is not None or downloaded.status == 200:
                setattr(source, attribute, value if value and value.isascii() and len(value) <= limit else None)
        source.error = None
        source.failures = 0
        source.last_success_at = received_at
        interval = settings().feed_poll_minutes * 60
        source.next_poll_at = received_at + timedelta(seconds=min(900, max(300, interval + random.randint(-30, 30))))
