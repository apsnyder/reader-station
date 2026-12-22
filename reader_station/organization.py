from collections import defaultdict
from typing import Annotated, Literal
from unicodedata import category, normalize
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.orm import Session, load_only

from .auth import viewer_session
from .bookmark_urls import BookmarkURL, set_bookmark_url
from .db import Bookmark, get_db
from .feed_models import FeedSource, OpeningMode, Subscription
from .library_models import LibraryItem
from .organization_models import Folder, Tag, bookmark_tags, library_tags, subscription_tags

router = APIRouter(prefix="/api/organization/{kind}")
Kind = Literal["bookmarks", "feeds", "read-later"]
ITEMS = {
    "bookmarks": (Bookmark, bookmark_tags),
    "feeds": (Subscription, subscription_tags),
    "read-later": (LibraryItem, library_tags),
}


class NameInput(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=80)]

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, value):
        if isinstance(value, str):
            value = normalize("NFC", value.strip())
            if any(category(character) == "Cc" for character in value):
                raise ValueError("Names cannot contain control characters.")
        return value


class FolderInput(NameInput):
    parent_id: UUID | None = None


class FolderMove(BaseModel):
    parent_id: UUID | None


class FolderView(FolderInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class TagInput(NameInput):
    @field_validator("name")
    @classmethod
    def require_no_spaces(cls, value: str) -> str:
        if any(character.isspace() for character in value):
            raise ValueError("Tag names cannot contain spaces.")
        return value


class TagView(NameInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class OrganizationView(BaseModel):
    folders: list[FolderView]
    tags: list[TagView]


class Assignment(BaseModel):
    folder_id: UUID | None = None
    tag_ids: list[UUID] = Field(default_factory=list)


ItemNotes = Annotated[str, Field(max_length=20000, pattern=r"^[^\x00]*$")]


class ItemUpdate(Assignment):
    url: BookmarkURL | None = None
    archived: bool | None = None
    title: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    notes: ItemNotes | None = None
    opening_mode: OpeningMode | None = None

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if any(category(character) == "Cc" for character in value):
                raise ValueError("Titles cannot contain control characters.")
        return value


def scope(model, account: str, kind: Kind):
    return model.account == account, model.kind == kind


def subtree(account: str, kind: Kind, folder_id: UUID):
    tree = select(Folder.id).where(Folder.id == folder_id, *scope(Folder, account, kind)).cte(recursive=True)
    return tree.union_all(select(Folder.id).join(tree, Folder.parent_id == tree.c.id).where(
        *scope(Folder, account, kind),
    ))


def organization_filters(account: str, kind: Kind, folder_id: UUID | None, tag_ids: list[UUID] | None,
                         *, include_descendants: bool = True):
    item, links = ITEMS[kind]
    filters = []
    if folder_id and include_descendants:
        tree = subtree(account, kind, folder_id)
        filters.append(item.folder_id.in_(select(tree.c.id)))
    elif folder_id:
        filters.append(item.folder_id.in_(select(Folder.id).where(Folder.id == folder_id, *scope(Folder, account, kind))))
    if tag_ids:
        wanted = set(tag_ids)
        matching = select(links.c.item_id).join(Tag, Tag.id == links.c.tag_id).where(
            Tag.id.in_(wanted), *scope(Tag, account, kind),
        ).group_by(links.c.item_id).having(func.count() == len(wanted))
        filters.append(item.id.in_(matching))
    return filters


def item_tags(db: Session, account: str, kind: Kind, item_ids: list[UUID]) -> dict[UUID, list[UUID]]:
    if not item_ids:
        return {}
    _, links = ITEMS[kind]
    rows = db.execute(select(links.c.item_id, Tag.id).join(Tag, Tag.id == links.c.tag_id).where(
        links.c.item_id.in_(item_ids), *scope(Tag, account, kind),
    ).order_by(Tag.name_key, Tag.id))
    by_item = defaultdict(list)
    for item_id, tag_id in rows:
        by_item[item_id].append(tag_id)
    return dict(by_item)


def lock_organization(db: Session, account: str, kind: Kind):
    # Serialize moves, deletes and assignments within this section. In particular, two
    # simultaneous folder moves must see each other's changes before checking for cycles.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:section, 2044))"),
               {"section": f"{account}:{kind}"})


def require_owned(db: Session, model, account: str, kind: Kind, identity: UUID):
    row = db.scalar(select(model).where(model.id == identity, *scope(model, account, kind)))
    if row is None:
        raise HTTPException(404, "Folder not found." if model is Folder else "Tag not found.")
    return row


def list_organization(db: Session, account: str, kind: Kind) -> OrganizationView:
    folders = db.scalars(select(Folder).where(*scope(Folder, account, kind)).order_by(Folder.name_key, Folder.id))
    tags = db.scalars(select(Tag).where(*scope(Tag, account, kind)).order_by(Tag.name_key, Tag.id))
    return OrganizationView(folders=[FolderView.model_validate(row) for row in folders],
                            tags=[TagView.model_validate(row) for row in tags])


@router.get("")
def organization(kind: Kind, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> OrganizationView:
    return list_organization(db, viewer[0], kind)


def store_folder(db: Session, account: str, kind: Kind, data: FolderInput, folder_id: UUID | None = None):
    lock_organization(db, account, kind)
    folder = require_owned(db, Folder, account, kind, folder_id) if folder_id else Folder(account=account, kind=kind)
    if data.parent_id:
        require_owned(db, Folder, account, kind, data.parent_id)
        if folder_id:
            tree = subtree(account, kind, folder_id)
            if db.scalar(select(tree.c.id).where(tree.c.id == data.parent_id)):
                raise HTTPException(409, "A folder cannot be moved into itself or one of its subfolders.")
    name_key = data.name.casefold()
    duplicate = db.scalar(select(Folder.id).where(*scope(Folder, account, kind), Folder.name_key == name_key,
                                                 Folder.parent_id == data.parent_id, Folder.id != folder_id))
    if duplicate:
        raise HTTPException(409, "A folder with this name already exists in this location.")
    folder.name, folder.name_key, folder.parent_id = data.name, name_key, data.parent_id
    db.add(folder)
    db.flush()
    return FolderView.model_validate(folder)


@router.post("/folders", status_code=201)
def create_folder(kind: Kind, data: FolderInput, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> FolderView:
    result = store_folder(db, viewer[0], kind, data)
    db.commit()
    return result


@router.put("/folders/{folder_id}")
def update_folder(kind: Kind, folder_id: UUID, data: FolderInput, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> FolderView:
    result = store_folder(db, viewer[0], kind, data, folder_id)
    db.commit()
    return result


@router.patch("/folders/{folder_id}")
def move_folder(kind: Kind, folder_id: UUID, data: FolderMove, viewer=Depends(viewer_session),
                db: Session = Depends(get_db)) -> FolderView:
    account = viewer[0]
    lock_organization(db, account, kind)
    folder = require_owned(db, Folder, account, kind, folder_id)
    result = store_folder(db, account, kind, FolderInput(name=folder.name, parent_id=data.parent_id), folder_id)
    db.commit()
    return result


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(kind: Kind, folder_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    lock_organization(db, account, kind)
    folder = require_owned(db, Folder, account, kind, folder_id)
    item, _ = ITEMS[kind]
    if (db.scalar(select(Folder.id).where(Folder.parent_id == folder_id).limit(1))
        or db.scalar(select(item.id).where(item.folder_id == folder_id).limit(1))):
        raise HTTPException(409, "Move the contents out of this folder before deleting it.")
    db.delete(folder)
    db.commit()
    return Response(status_code=204)


def store_tag(db: Session, account: str, kind: Kind, data: TagInput, tag_id: UUID | None = None):
    lock_organization(db, account, kind)
    tag = require_owned(db, Tag, account, kind, tag_id) if tag_id else Tag(account=account, kind=kind)
    name_key = data.name.casefold()
    duplicate = db.scalar(select(Tag.id).where(*scope(Tag, account, kind), Tag.name_key == name_key, Tag.id != tag_id))
    if duplicate:
        raise HTTPException(409, "A tag with this name already exists.")
    tag.name, tag.name_key = data.name, name_key
    db.add(tag)
    db.flush()
    return TagView.model_validate(tag)


@router.post("/tags", status_code=201)
def create_tag(kind: Kind, data: TagInput, viewer=Depends(viewer_session),
               db: Session = Depends(get_db)) -> TagView:
    result = store_tag(db, viewer[0], kind, data)
    db.commit()
    return result


@router.put("/tags/{tag_id}")
def update_tag(kind: Kind, tag_id: UUID, data: TagInput, viewer=Depends(viewer_session),
               db: Session = Depends(get_db)) -> TagView:
    result = store_tag(db, viewer[0], kind, data, tag_id)
    db.commit()
    return result


@router.delete("/tags/{tag_id}", status_code=204)
def delete_tag(kind: Kind, tag_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    lock_organization(db, account, kind)
    tag = require_owned(db, Tag, account, kind, tag_id)
    db.delete(tag)
    db.commit()
    return Response(status_code=204)


def folder_order(model: type[Bookmark] | type[LibraryItem], custom: bool):
    newest = (model.created_at.desc(), model.id.desc())
    # Newly filed items appear above the existing custom order until the next move.
    return (model.folder_position.asc().nulls_first(), *newest) if custom else newest


class ItemMove(BaseModel):
    folder_id: UUID
    target_id: UUID
    after: bool


def reorder_item(db: Session, account: str, kind: Literal["bookmarks", "read-later"], item_id: UUID, move: ItemMove):
    lock_organization(db, account, kind)
    require_owned(db, Folder, account, kind, move.folder_id)
    model = Bookmark if kind == "bookmarks" else LibraryItem
    columns = [model.id, model.folder_position]
    if model is LibraryItem:
        columns.append(LibraryItem.archived)
    rows = list(db.scalars(select(model).options(load_only(*columns))
                           .where(model.account == account, model.folder_id == move.folder_id)
                           .order_by(*folder_order(model, True)).with_for_update()))
    # Keep archived items in the sequence for restoration, but never move or target them.
    positions = {row.id: index for index, row in enumerate(rows)
                 if not isinstance(row, LibraryItem) or not row.archived}
    if item_id not in positions or move.target_id not in positions:
        raise HTTPException(404, "Item not found in this folder.")
    if item_id == move.target_id:
        return
    # Anchor the move to a sibling so filtered views never replace the full folder order.
    source = positions[item_id]
    target = positions[move.target_id]
    row = rows.pop(source)
    rows.insert(target - int(source < target) + int(move.after), row)
    for index, row in enumerate(rows):
        row.folder_position = index


def assign_item(db: Session, account: str, kind: Kind, item_id: UUID, data: Assignment, *,
                bookmark_url: str | None = None) -> Assignment:
    lock_organization(db, account, kind)
    model, links = ITEMS[kind]
    item = db.scalar(select(model).where(model.id == item_id, model.account == account).with_for_update())
    if item is None:
        raise HTTPException(404, "Item not found.")
    if data.folder_id:
        require_owned(db, Folder, account, kind, data.folder_id)
    if bookmark_url is not None:
        if kind != "bookmarks":
            raise HTTPException(422, "Only bookmarks can change their URL.")
        set_bookmark_url(db, item, bookmark_url)
    # Existing duplicate records can be moved as long as their destinations do not collide.
    if kind != "read-later" and item.folder_id != data.folder_id:
        identity = model.url == item.url if kind == "bookmarks" else model.source_id == item.source_id
        if db.scalar(select(model.id).where(
            model.account == account, identity, model.folder_id == data.folder_id,
        )):
            raise HTTPException(409, "This item already exists in that location.")
    wanted = set(data.tag_ids)
    if wanted and wanted != set(db.scalars(select(Tag.id).where(Tag.id.in_(wanted), *scope(Tag, account, kind)))):
        raise HTTPException(404, "One or more tags were not found.")
    if kind in ("bookmarks", "read-later") and item.folder_id != data.folder_id:
        item.folder_position = None
    item.folder_id = data.folder_id
    db.execute(delete(links).where(links.c.item_id == item_id))
    if wanted:
        db.execute(insert(links), [{"item_id": item_id, "tag_id": tag_id} for tag_id in wanted])
    tags = item_tags(db, account, kind, [item_id]).get(item_id, [])
    return Assignment(folder_id=item.folder_id, tag_ids=tags)


def add_organization(db: Session, account: str, kind: Kind, item_id: UUID,
                     data: Assignment) -> Assignment:
    lock_organization(db, account, kind)
    model, _ = ITEMS[kind]
    current_folder = db.scalar(select(model.folder_id).where(model.id == item_id, model.account == account))
    current_tags = item_tags(db, account, kind, [item_id]).get(item_id, [])
    return assign_item(db, account, kind, item_id, data.model_copy(update={
        "folder_id": data.folder_id if "folder_id" in data.model_fields_set else current_folder,
        "tag_ids": [*current_tags, *data.tag_ids],
    }))


def set_subscription_opening(subscription: Subscription, source: FeedSource, opening_mode: OpeningMode):
    if source.is_virtual:
        raise HTTPException(409, "Virtual feeds always open in Reader.")
    subscription.open_original = opening_mode == "original"
    subscription.use_reader_view = opening_mode == "reader"
    subscription.use_browser_session = opening_mode == "browser"


@router.put("/items/{item_id}")
def assign(kind: Kind, item_id: UUID, data: ItemUpdate, viewer=Depends(viewer_session),
           db: Session = Depends(get_db)) -> Assignment:
    if data.opening_mode is not None and kind != "feeds":
        raise HTTPException(422, "Only feeds have a default opening mode.")
    if data.archived is not None and kind != "read-later":
        raise HTTPException(422, "Archive is only available in Read Later.")
    if data.notes is not None and kind == "feeds":
        raise HTTPException(422, "Notes are only available for bookmarks and Read Later items.")
    result = assign_item(db, viewer[0], kind, item_id, data, bookmark_url=data.url)
    if data.opening_mode is not None:
        subscription = db.get(Subscription, item_id)
        set_subscription_opening(subscription, db.get(FeedSource, subscription.source_id), data.opening_mode)
    if data.archived is not None:
        db.get(LibraryItem, item_id).archived = data.archived
    if data.title is not None or data.notes is not None:
        item = db.get(ITEMS[kind][0], item_id)
        if data.notes is not None:
            item.notes = data.notes
        if data.title is not None:
            if kind == "feeds":
                item.title_override = data.title
            else:
                item.title = data.title
                if kind == "read-later":
                    item.title_edited = True
    db.commit()
    return result


@router.patch("/items/{item_id}")
def add_assignment(kind: Kind, item_id: UUID, data: Assignment, viewer=Depends(viewer_session),
                   db: Session = Depends(get_db)) -> Assignment:
    result = add_organization(db, viewer[0], kind, item_id, data)
    db.commit()
    return result
