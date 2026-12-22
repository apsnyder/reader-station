from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, exists, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base


class ReaderAccount(Base):
    __tablename__ = "reader_accounts"
    __table_args__ = (
        CheckConstraint("feed_limit BETWEEN 0 AND 100000", name="ck_reader_feed_limit"),
        CheckConstraint("storage_limit_mib BETWEEN 0 AND 1048576", name="ck_reader_storage_limit"),
    )

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str | None] = mapped_column(String(300))
    last_signed_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL inherits server defaults; 0 opts out of this account quota.
    feed_limit: Mapped[int | None]
    storage_limit_mib: Mapped[int | None]


class ReaderAdminAudit(Base):
    __tablename__ = "reader_admin_audit"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    actor: Mapped[str | None] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def active_account(account):
    return ~exists(select(1).select_from(ReaderAccount).where(
        ReaderAccount.key == account, ReaderAccount.disabled_at.is_not(None),
    ).correlate_except(ReaderAccount))


def account_disabled(db: Session, account: str) -> bool:
    return not db.scalar(select(active_account(account)))
