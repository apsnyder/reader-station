from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from .account_data import download_backup, remove_account_section
from .auth import Viewer, admin_accounts, viewer_session
from .config import settings
from .db import Bookmark, BrowserSession, get_db
from .feed_models import Subscription
from .feeds import lock_subscriptions
from .guardrails import blob_usage, lock_blob_storage
from .library_models import LibraryItem
from .organization import Kind
from .reader_accounts import ReaderAccount, ReaderAdminAudit

router = APIRouter(prefix="/api/admin/reader-accounts")


def require_admin(viewer: Annotated[tuple[str, Viewer], Depends(viewer_session)]) -> str:
    account, person = viewer
    if person.mode != "oidc" or account not in admin_accounts():
        raise HTTPException(403, "Reader administrator access is required.")
    return account


Admin = Annotated[str, Depends(require_admin)]
Database = Annotated[Session, Depends(get_db)]


class AccountSummary(BaseModel):
    account: str
    name: str | None
    disabled_at: datetime | None
    last_signed_in_at: datetime | None
    is_admin: bool
    subscriptions: int
    bookmarks: int
    saved_items: int
    stored_bytes: int
    feed_limit: int | None
    storage_limit_mib: int | None
    default_feed_limit: int
    default_storage_limit_mib: int


class Suspension(BaseModel):
    disabled: bool


class AccountQuotas(BaseModel):
    feed_limit: Annotated[int, Field(strict=True, ge=0, le=100000)] | None
    storage_limit_mib: Annotated[int, Field(strict=True, ge=0, le=1048576)] | None


class RemovalConfirmation(BaseModel):
    confirmation: str = Field(min_length=1, max_length=40)


def summarize(db: Session, record: ReaderAccount, admins: set[str]) -> AccountSummary:
    subscriptions, bookmarks, saved = db.execute(select(*(
        select(func.count()).select_from(model).where(model.account == record.key).scalar_subquery()
        for model in (Subscription, Bookmark, LibraryItem)
    ))).one()
    return AccountSummary(
        account=record.key, name=record.name, disabled_at=record.disabled_at,
        last_signed_in_at=record.last_signed_in_at, is_admin=record.key in admins,
        subscriptions=subscriptions, bookmarks=bookmarks, saved_items=saved,
        stored_bytes=blob_usage(db, record.key),
        feed_limit=record.feed_limit, storage_limit_mib=record.storage_limit_mib,
        default_feed_limit=settings().feed_subscription_limit,
        default_storage_limit_mib=settings().account_storage_mib,
    )


@router.get("")
def list_accounts(_admin: Admin, db: Database, offset: Annotated[int, Query(ge=0)] = 0,
                  limit: Annotated[int, Query(ge=1, le=50)] = 25) -> list[AccountSummary]:
    admins = admin_accounts()
    records = db.scalars(select(ReaderAccount).order_by(ReaderAccount.name.asc().nulls_last(), ReaderAccount.key)
                         .offset(offset).limit(limit)).all()
    return [summarize(db, record, admins) for record in records]


class AuditEvent(BaseModel):
    id: int
    action: str
    actor: str | None
    actor_name: str | None
    target: str | None
    target_name: str | None
    reason: str | None
    created_at: datetime


class AuditPage(BaseModel):
    events: list[AuditEvent]
    next_before_id: int | None


SIGN_IN_ACTIONS = ("sign_in", "sign_in_failed", "sign_out")


@router.get("/audit-log")
def audit_log(_admin: Admin, db: Database,
              category: Literal["sign_in", "account_change"] | None = None,
              before_id: Annotated[int | None, Query(gt=0, le=2147483647)] = None,
              limit: Annotated[int, Query(ge=1, le=100)] = 30) -> AuditPage:
    actor = aliased(ReaderAccount)
    target = aliased(ReaderAccount)
    stmt = (select(ReaderAdminAudit, actor.name, target.name)
            .outerjoin(actor, ReaderAdminAudit.actor == actor.key)
            .outerjoin(target, ReaderAdminAudit.target == target.key)
            .order_by(ReaderAdminAudit.id.desc()).limit(limit + 1))
    if category == "sign_in":
        stmt = stmt.where(ReaderAdminAudit.action.in_(SIGN_IN_ACTIONS))
    elif category == "account_change":
        stmt = stmt.where(ReaderAdminAudit.action.not_in(SIGN_IN_ACTIONS))
    if before_id is not None:
        stmt = stmt.where(ReaderAdminAudit.id < before_id)
    rows = db.execute(stmt).all()
    events = [AuditEvent(id=event.id, action=event.action, actor=event.actor, actor_name=actor_name,
                         target=event.target, target_name=target_name, reason=event.reason,
                         created_at=event.created_at) for event, actor_name, target_name in rows[:limit]]
    return AuditPage(events=events, next_before_id=events[-1].id if len(rows) > limit else None)


@router.put("/{account}/quotas")
def set_account_quotas(account: str, quotas: AccountQuotas, admin: Admin, db: Database) -> AccountSummary:
    record = db.get(ReaderAccount, account, with_for_update=True)
    if record is None:
        raise HTTPException(404, "Reader account not found.")
    # Match restore's feed-before-blob lock order so quota changes and
    # admitted writes serialize. Lowering a quota never deletes data.
    lock_subscriptions(db, account)
    lock_blob_storage(db, account)
    if (record.feed_limit, record.storage_limit_mib) != (quotas.feed_limit, quotas.storage_limit_mib):
        record.feed_limit = quotas.feed_limit
        record.storage_limit_mib = quotas.storage_limit_mib
        db.add(ReaderAdminAudit(actor=admin, target=account, action="quotas_changed"))
    result = summarize(db, record, admin_accounts())
    db.commit()
    return result


@router.put("/{account}/suspension")
def set_suspension(account: str, state: Suspension, admin: Admin, db: Database) -> AccountSummary:
    admins = admin_accounts()
    if account in admins:
        raise HTTPException(409, "A configured Reader administrator cannot be suspended here.")
    record = db.get(ReaderAccount, account, with_for_update=True)
    if record is None:
        raise HTTPException(404, "Reader account not found.")
    if state.disabled != (record.disabled_at is not None):
        record.disabled_at = datetime.now(UTC) if state.disabled else None
        if state.disabled:
            db.execute(delete(BrowserSession).where(BrowserSession.account == account))
        db.add(ReaderAdminAudit(actor=admin, target=account,
                                action="suspend" if state.disabled else "reactivate"))
    result = summarize(db, record, admins)
    db.commit()
    return result


@router.get("/{account}/data/{section}/backup", include_in_schema=False)
def backup_account(account: str, section: Kind, admin: Admin, db: Database):
    if db.get(ReaderAccount, account) is None:
        raise HTTPException(404, "Reader account not found.")
    # Keep the existing account-filtered export path; this does not expose auth credentials.
    db.add(ReaderAdminAudit(actor=admin, target=account, action=f"export:{section}"))
    db.commit()
    return download_backup(section, (account, Viewer(name="Reader", mode="oidc")))


@router.delete("/{account}/data/{section}", status_code=204)
def delete_account_section(account: str, section: Kind, data: RemovalConfirmation, admin: Admin, db: Database):
    if data.confirmation != f"DELETE {section}":
        raise HTTPException(400, "The typed deletion confirmation did not match.")
    record = db.get(ReaderAccount, account, with_for_update=True)
    if record is None:
        raise HTTPException(404, "Reader account not found.")
    if account in admin_accounts() or record.disabled_at is None:
        raise HTTPException(409, "Suspend the target non-admin account before deleting its data.")
    remove_account_section(db, account, section)
    db.add(ReaderAdminAudit(actor=admin, target=account, action=f"delete:{section}"))
    db.commit()
    return Response(status_code=204)
