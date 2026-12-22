from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import viewer_session
from .db import get_db
from .feed_models import FeedItem, Subscription
from .feeds import account_items
from .reader_models import ReaderSettings, ReadingProgress

router = APIRouter(prefix="/api")
Theme = Literal["light", "dark", "sepia"]
FontSize = Annotated[int, Field(ge=14, le=32)]
Anchor = Annotated[str, Field(pattern=r"^p-[0-9a-f]{1,8}-[0-9]{1,6}$")]


class ReaderPreferences(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    theme: Theme | None = None
    font_size: FontSize = 18


class ReaderPreferencesPatch(BaseModel):
    theme: Theme | None = None
    font_size: FontSize | None = None

    @field_validator("font_size")
    @classmethod
    def require_size(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("Type size must be between 14 and 32.")
        return value


class ReaderPosition(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    anchor: Anchor | None = None
    character_offset: Annotated[int, Field(ge=0, le=200000)]
    fraction: Annotated[float, Field(ge=0, le=1)]
    revision: Annotated[int, Field(ge=0, lt=2147483647)]


@router.get("/reader/preferences")
def preferences(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> ReaderPreferences:
    row = db.get(ReaderSettings, viewer[0])
    return ReaderPreferences.model_validate(row) if row else ReaderPreferences()


@router.patch("/reader/preferences")
def update_preferences(data: ReaderPreferencesPatch, viewer=Depends(viewer_session),
                       db: Session = Depends(get_db)) -> ReaderPreferences:
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return preferences(viewer, db)
    row = db.scalars(
        insert(ReaderSettings).values(account=viewer[0], **changes)
        .on_conflict_do_update(index_elements=["account"], set_=changes)
        .returning(ReaderSettings),
    ).one()
    response = ReaderPreferences.model_validate(row)
    db.commit()
    return response


def require_item(db: Session, account: str, item_id: UUID, writing: bool = False):
    query = select(FeedItem.id).join(Subscription, account_items(account)).where(FeedItem.id == item_id)
    if writing:
        query = query.with_for_update(of=Subscription, read=True)
    if not db.scalar(query):
        raise HTTPException(404, "Article not found.")


@router.get("/feed-items/{item_id}/progress")
def progress(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> ReaderPosition | None:
    account = viewer[0]
    require_item(db, account, item_id)
    row = db.get(ReadingProgress, (account, item_id))
    return ReaderPosition.model_validate(row) if row else None


@router.put("/feed-items/{item_id}/progress")
def save_progress(item_id: UUID, data: ReaderPosition, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> ReaderPosition:
    account = viewer[0]
    require_item(db, account, item_id, writing=True)
    fields = data.model_dump(exclude={"revision"})
    if data.revision == 0:
        statement = insert(ReadingProgress).values(account=account, item_id=item_id, revision=1,
                                                    **fields).on_conflict_do_nothing()
    else:
        statement = update(ReadingProgress).where(
            ReadingProgress.account == account, ReadingProgress.item_id == item_id,
            ReadingProgress.revision == data.revision,
        ).values(**fields, revision=data.revision + 1, updated_at=func.now())
    row = db.scalar(statement.returning(ReadingProgress))
    if row is None:
        raise HTTPException(409, "Reading position was updated in another window or device.")
    result = ReaderPosition.model_validate(row)
    db.commit()
    return result
