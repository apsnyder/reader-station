from typing import Annotated, Literal, TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, with_config
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import viewer_session
from .db import get_db
from .feed_models import FeedItem, Subscription
from .feeds import account_items
from .organization_models import Folder
from .reader_models import ReaderSettings, ReadingProgress

router = APIRouter(prefix="/api")
Device = Literal["desktop", "mobile"]
FolderIDs = list[Annotated[UUID, Field(strict=False)]]
SidebarWidth = Annotated[int, Field(ge=200, le=400)] | None
Theme = Literal["light", "dark", "sepia"]
FontSize = Annotated[int, Field(ge=14, le=32)]
Anchor = Annotated[str, Field(pattern=r"^p-[0-9a-f]{1,8}-[0-9]{1,6}$")]


def valid_time_zone(value: str) -> str:
    if value != "auto":
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Unknown time zone.") from None
    return value


@with_config(ConfigDict(extra="forbid", strict=True))
class DisplayPreferences(TypedDict, total=False):
    theme: Literal["system", "light", "dark"]
    density: Literal["compact", "comfortable", "spacious"]
    start_page: Literal["feeds", "bookmarks", "read-later"]
    reader_layout: Literal["popup", "column"]
    feed_list_percent: Annotated[int, Field(ge=32, le=52)]
    feeds_sidebar_width: SidebarWidth
    bookmarks_sidebar_width: SidebarWidth
    read_later_sidebar_width: SidebarWidth
    preview_lines: Annotated[int, Field(ge=0, le=5)]
    show_images: bool
    show_unread_counts: bool
    expanded_feed_folders: FolderIDs
    collapsed_bookmark_folders: FolderIDs
    collapsed_read_later_folders: FolderIDs
    time_zone: Annotated[str, Field(max_length=128), AfterValidator(valid_time_zone)]
    hour_format: Literal["12", "24"]
    mark_as_read: Literal["manual", "open", "scroll"]


@router.patch("/reader/display/{device}")
def update_display(device: Device, data: DisplayPreferences, initialize: bool = False,
                   viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> DisplayPreferences:
    display = dict(data)
    for key, kind in (("expanded_feed_folders", "feeds"), ("collapsed_bookmark_folders", "bookmarks"),
                      ("collapsed_read_later_folders", "read-later")):
        if not (ids := data.get(key)):
            continue
        # A stale browser can still have a folder that was deleted on another device.
        owned = set(db.scalars(select(Folder.id).where(Folder.account == viewer[0], Folder.kind == kind)))
        display[key] = [str(folder_id) for folder_id in dict.fromkeys(ids) if folder_id in owned]
    # Merge just the changed keys so concurrent browsers don't overwrite unrelated choices.
    statement = insert(ReaderSettings).values(account=viewer[0], device=device, display=display)
    result = db.scalar(statement.on_conflict_do_update(
        index_elements=["account", "device"],
        set_={"display": ReaderSettings.display.concat(statement.excluded.display)},
        where=ReaderSettings.display == {} if initialize else None,
    ).returning(ReaderSettings.display))
    if result is None:
        result = db.get(ReaderSettings, (viewer[0], device)).display
    db.commit()
    return result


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
def preferences(device: Device = "desktop", viewer=Depends(viewer_session),
                db: Session = Depends(get_db)) -> ReaderPreferences:
    row = db.get(ReaderSettings, (viewer[0], device))
    return ReaderPreferences.model_validate(row) if row else ReaderPreferences()


@router.patch("/reader/preferences")
def update_preferences(data: ReaderPreferencesPatch, device: Device = "desktop", viewer=Depends(viewer_session),
                       db: Session = Depends(get_db)) -> ReaderPreferences:
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return preferences(device, viewer, db)
    row = db.scalars(
        insert(ReaderSettings).values(account=viewer[0], device=device, **changes)
        .on_conflict_do_update(index_elements=["account", "device"], set_=changes)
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
