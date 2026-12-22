from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .feed_models import RecentFeedView
from .library_models import RecentLibraryView

RECENT_VIEW_LIMIT = 10
ViewModel = type[RecentFeedView] | type[RecentLibraryView]


def trim_recent_views(db: Session, model: ViewModel, account: str):
    older = select(model.item_id).where(model.account == account).order_by(
        model.viewed_at.desc(), model.item_id.desc(),
    ).offset(RECENT_VIEW_LIMIT)
    db.execute(delete(model).where(model.account == account, model.item_id.in_(older)))


def record_recent_view(db: Session, model: ViewModel, account: str, item_id: UUID):
    """Call with the section lock held and item access verified."""
    statement = insert(model).values(account=account, item_id=item_id, viewed_at=func.clock_timestamp())
    db.execute(statement.on_conflict_do_update(
        index_elements=["account", "item_id"], set_={"viewed_at": statement.excluded.viewed_at},
    ))
    trim_recent_views(db, model, account)
