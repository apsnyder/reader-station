"""Admission limits shared by web handlers and MCP domain operations."""
from contextlib import asynccontextmanager, contextmanager
from tempfile import SpooledTemporaryFile
from threading import BoundedSemaphore

import anyio
from fastapi import HTTPException, Request
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .config import settings
from .db import engine
from .feed_models import FeedImage, FeedItem, FeedSource, Subscription
from .library_models import DocumentObject, LibraryItem
from .reader_accounts import ReaderAccount

MIB = 1024**2
# Keep unfinished raw uploads and image normalization bounded in each web process.
_uploads = BoundedSemaphore(value=2)
_mcp_requests = BoundedSemaphore(value=4)

OPERATION_LIMITS = {
    "manual_refresh": (15 * 60, None),
    "subscribe": (3600, 100),
    "publisher_view": (3600, 30),
    "library_fetch": (3600, 60),
    "document_upload": (3600, 12),
    "image_upload": (3600, 24),
    "restore": (3600, 4),
    "publish": (3600, 48),
    "revise": (3600, 48),
}


def spend_budget(db: Session, account: str, operation: str, units: int = 1):
    if units < 1:
        return
    window_seconds, limit = OPERATION_LIMITS[operation]
    if limit is None:
        limit = settings().manual_refresh_sources_per_15_minutes
    # One row per (account, kind), atomic across web processes and retries.
    consumed = db.scalar(text("""
        INSERT INTO reader_operation_budgets (account, operation, bucket, used)
        VALUES (:account, :operation, floor(extract(epoch FROM statement_timestamp()) / :seconds)::bigint, :units)
        ON CONFLICT (account, operation) DO UPDATE SET
            used = CASE WHEN reader_operation_budgets.bucket = excluded.bucket
                        THEN reader_operation_budgets.used + excluded.used ELSE excluded.used END,
            bucket = excluded.bucket
        WHERE reader_operation_budgets.bucket < excluded.bucket
           OR (reader_operation_budgets.bucket = excluded.bucket
               AND reader_operation_budgets.used + excluded.used <= :limit)
        RETURNING used
    """), {"account": account, "operation": operation, "seconds": window_seconds, "units": units, "limit": limit}) \
        if units <= limit else None
    if consumed is None:
        now = db.scalar(select(func.extract("epoch", func.statement_timestamp())))
        retry_after = window_seconds - int(now) % window_seconds
        raise HTTPException(429, "This account has reached its request limit. Try again later.",
                            headers={"Retry-After": str(retry_after)})


def admit_upload(account: str, operation: str):
    # Count attempts, including malformed or abandoned uploads. Do not hold a DB
    # transaction or an app connection-pool slot while receiving the request body.
    with Session(engine()) as db, db.begin():
        spend_budget(db, account, operation)


def account_lock(db: Session, account: str, salt: int):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:account, :salt))"),
               {"account": account, "salt": salt})


def blob_usage(db: Session, account: str) -> int:
    documents = select(func.coalesce(func.sum(DocumentObject.size), 0)).join(
        LibraryItem, LibraryItem.id == DocumentObject.item_id,
    ).where(LibraryItem.account == account).scalar_subquery()
    owned_sources = select(Subscription.source_id).where(Subscription.account == account)
    images = select(func.coalesce(func.sum(FeedImage.size), 0)).where(
        FeedImage.source_id.in_(owned_sources),
    ).scalar_subquery()
    db.flush()
    return int(db.scalar(select(documents + images)))


def effective_feed_limit(db: Session, account: str) -> int:
    limit = db.scalar(select(ReaderAccount.feed_limit).where(ReaderAccount.key == account))
    return settings().feed_subscription_limit if limit is None else limit


def lock_blob_storage(db: Session, account: str):
    account_lock(db, account, 2044)


def require_blob_capacity(db: Session, account: str, size: int):
    lock_blob_storage(db, account)
    override = db.scalar(select(ReaderAccount.storage_limit_mib).where(ReaderAccount.key == account))
    limit = settings().account_storage_mib if override is None else override
    if limit and blob_usage(db, account) + size > limit * MIB:
        raise HTTPException(409, f"This account has reached its {limit} MiB document and image storage limit.")


def require_library_capacity(db: Session, account: str):
    # Check only after a new row was inserted; duplicates should still work.
    account_lock(db, account, 2045)
    count = db.scalar(select(func.count()).select_from(LibraryItem).where(LibraryItem.account == account))
    limit = settings().library_items_limit
    if count > limit:
        raise HTTPException(409, f"This account has reached its {limit}-item library limit.")


def require_private_entry_capacity(db: Session, account: str):
    account_lock(db, account, 2046)
    sources = select(Subscription.source_id).join(FeedSource).where(
        Subscription.account == account, FeedSource.is_virtual,
    )
    db.flush()
    count = db.scalar(select(func.count()).select_from(FeedItem).where(
        or_(FeedItem.restore_account == account, FeedItem.source_id.in_(sources)),
    ))
    limit = settings().private_feed_entries_limit
    if count >= limit:
        raise HTTPException(409, f"This account has reached its {limit}-entry private feed limit.")


@contextmanager
def bounded_slot(pool: BoundedSemaphore, detail: str):
    if not pool.acquire(blocking=False):
        raise HTTPException(429, detail, headers={"Retry-After": "15"})
    try:
        yield
    finally:
        pool.release()


def upload_slot():
    return bounded_slot(_uploads, "The server is busy receiving uploads. Try again shortly.")


def mcp_request_slot():
    return bounded_slot(_mcp_requests, "The server is busy processing MCP requests. Try again shortly.")


@asynccontextmanager
async def spool_upload(request: Request, account: str, operation: str, max_bytes: int, *, digest=None):
    length = request.headers.get("content-length", "")
    detail = f"This upload can be up to {max_bytes // MIB} MiB."
    if length.isascii() and length.isdecimal() and (len(length) > 19 or int(length) > max_bytes):
        raise HTTPException(413, detail)
    with upload_slot(), SpooledTemporaryFile(max_size=MIB) as file:
        await run_in_threadpool(admit_upload, account, operation)
        size = 0
        try:
            with anyio.fail_after(settings().upload_timeout_seconds):
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > max_bytes:
                        raise HTTPException(413, detail)
                    if digest is not None:
                        digest.update(chunk)
                    await run_in_threadpool(file.write, chunk)
        except TimeoutError:
            raise HTTPException(408, "The upload took too long. Try again.") from None
        file.seek(0)
        yield file, size
