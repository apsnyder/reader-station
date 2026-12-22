from collections import defaultdict
from dataclasses import dataclass
from html import escape
from io import StringIO
from itertools import batched
from typing import Annotated, Literal
from uuid import UUID, uuid4
from xml.sax.saxutils import XMLGenerator

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import viewer_session
from .bookmarks import BookmarkInput, bookmark_values
from .db import Bookmark, get_db
from .feed_models import FeedSource, Subscription
from .feeds import SubscriptionInput, add_subscription, lock_subscriptions
from .guardrails import effective_feed_limit
from .organization import Kind, NameInput, lock_organization
from .organization_models import Folder

router = APIRouter(prefix="/api/interchange/{kind}")
BODY_LIMIT = 24 * 1024 * 1024
REPORT_LIMIT = 100
MAX_DEPTH = 64

FolderIndex = Annotated[int, Field(ge=0, lt=2000)]


class FolderRecord(BaseModel):
    name: Annotated[str, Field(max_length=1024)]
    parent: FolderIndex | None = None


class EntryRecord(BaseModel):
    url: Annotated[str, Field(max_length=4096)]
    title: Annotated[str, Field(max_length=1024)] = ""
    folder: FolderIndex | None = None


class ImportRecords(BaseModel):
    folders: Annotated[list[FolderRecord], Field(max_length=2000)]
    entries: Annotated[list[EntryRecord], Field(max_length=10000)]

    @model_validator(mode="after")
    def validate_references(self):
        for index, folder in enumerate(self.folders):
            if folder.parent is not None and folder.parent >= index:
                raise ValueError("A parent folder must precede its children.")
        if any(row.folder is not None and row.folder >= len(self.folders) for row in self.entries):
            raise ValueError("An entry refers to a missing folder.")
        return self


class ImportIssue(BaseModel):
    kind: Literal["duplicate", "invalid"]
    label: str
    message: str


class ImportReport(BaseModel):
    added: int = 0
    folders_created: int = 0
    duplicates: int = 0
    invalid: int = 0
    issues: list[ImportIssue] = Field(default_factory=list)
    sample: list[str] = Field(default_factory=list)

    def issue(self, kind: Literal["duplicate", "invalid"], label: str, message: str):
        if kind == "duplicate":
            self.duplicates += 1
        else:
            self.invalid += 1
        if len(self.issues) < REPORT_LIMIT:
            self.issues.append(ImportIssue(kind=kind, label=label[:300], message=message))


@dataclass
class PlannedEntry:
    url: str
    title: str
    folder_id: UUID | None

    @property
    def label(self):
        return self.title or self.url


def account_folders(db: Session, account: str, kind: Kind):
    return list(db.scalars(select(Folder).where(Folder.account == account, Folder.kind == kind)
                           .order_by(Folder.name_key, Folder.id)))


def account_subscriptions(db: Session, account: str):
    return db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.account == account,
    ).order_by(FeedSource.requested_url)).all()


def plan_folders(existing: list[Folder], data: ImportRecords, report: ImportReport):
    known = {(folder.parent_id, folder.name_key): folder.id for folder in existing}
    placements = []
    depths = []
    created = []
    for record in data.folders:
        parent = placements[record.parent] if record.parent is not None else None
        depth = depths[record.parent] + 1 if record.parent is not None else 1
        if depth > MAX_DEPTH:
            raise HTTPException(422, f"Imports support up to {MAX_DEPTH} nested folder levels.")
        depths.append(depth)
        try:
            name = NameInput(name=record.name).name
        except ValidationError:
            report.issue("invalid", record.name or "Unnamed folder", "Invalid folder name. Valid contents use its parent folder.")
            placements.append(parent)
            continue
        key = (parent, name.casefold())
        if key not in known:
            known[key] = uuid4()
            created.append({"id": known[key], "parent_id": parent, "name": name, "name_key": key[1]})
        placements.append(known[key])
    report.folders_created = len(created)
    return placements, created


def plan_entries(db: Session, account: str, kind: Kind, data: ImportRecords, placements, report: ImportReport):
    aliases = {}
    subscription_limit = 0
    if kind == "bookmarks":
        rows = db.scalars(select(Bookmark.url).where(
            Bookmark.account == account, Bookmark.url.in_(
                {entry.url.strip() for entry in data.entries if "\x00" not in entry.url},
            ),
        ))
        existing = set(rows)
        remaining = len(data.entries)
    else:
        subscriptions = account_subscriptions(db, account)
        existing = {source.requested_url for _, source in subscriptions}
        for _, source in subscriptions:
            aliases[source.requested_url] = source.requested_url
        for _, source in subscriptions:
            for alias in (source.poll_url, source.feed_url):
                if alias:
                    aliases.setdefault(alias, source.requested_url)
        subscription_limit = effective_feed_limit(db, account)
        remaining = max(0, subscription_limit - len(subscriptions)) if subscription_limit else len(data.entries)
    seen = set()
    planned = []
    for entry in data.entries:
        label = entry.title or entry.url or "Unnamed item"
        title = entry.title.replace("\x00", "").strip()[:300]
        try:
            url = (BookmarkInput(url=entry.url, title=title) if kind == "bookmarks"
                   else SubscriptionInput(url=entry.url)).url
        except ValidationError:
            report.issue("invalid", label, "Missing or unsupported bookmark URL." if kind == "bookmarks"
                         else "Missing or unsupported public feed URL.")
            continue
        folder_id = placements[entry.folder] if entry.folder is not None else None
        url = aliases.get(url, url)
        if url in existing or url in seen:
            report.issue("duplicate", label, "Already in this account." if url in existing
                         else "Repeated URL in this file.")
            continue
        seen.add(url)
        if len(planned) >= remaining:
            report.issue("invalid", label, f"The account limit of {subscription_limit} feed subscriptions would be exceeded.")
            continue
        planned.append(PlannedEntry(url, title, folder_id))
    return planned


def process_import(db: Session, account: str, kind: Kind, data: ImportRecords, commit: bool) -> ImportReport:
    if commit:
        lock_organization(db, account, kind)
        if kind == "feeds":
            lock_subscriptions(db, account)
    report = ImportReport()
    placements, folders = plan_folders(account_folders(db, account, kind), data, report)
    planned = plan_entries(db, account, kind, data, placements, report)
    if commit:
        if folders:
            db.execute(insert(Folder), [dict(folder, account=account, kind=kind) for folder in folders])
        if kind == "bookmarks":
            saved = set()
            for batch in batched(planned, 500):
                rows = [dict(bookmark_values(account, BookmarkInput(url=row.url, title=row.title)),
                             folder_id=row.folder_id) for row in batch]
                saved.update(db.execute(insert(Bookmark).values(rows).on_conflict_do_nothing(
                    constraint="uq_bookmarks_account_url_folder",
                ).returning(Bookmark.url, Bookmark.folder_id)))
            for row in planned:
                if (row.url, row.folder_id) not in saved:
                    report.issue("duplicate", row.label, "Already in this account.")
            planned = [row for row in planned if (row.url, row.folder_id) in saved]
        else:
            # Different accounts can import overlapping global sources concurrently.
            for row in sorted(planned, key=lambda entry: entry.url):
                add_subscription(db, account, row.url, row.folder_id, row.title or None)
        db.commit()
    report.added = len(planned)
    report.sample = [entry.label[:300] for entry in planned[:15]]
    return report


@router.post("/preview", max_body_size=BODY_LIMIT)
def preview(kind: Kind, data: ImportRecords, viewer=Depends(viewer_session),
            db: Session = Depends(get_db)) -> ImportReport:
    return process_import(db, viewer[0], kind, data, commit=False)


@router.post("/import", max_body_size=BODY_LIMIT)
def apply_import(kind: Kind, data: ImportRecords, viewer=Depends(viewer_session),
                 db: Session = Depends(get_db)) -> ImportReport:
    return process_import(db, viewer[0], kind, data, commit=True)


def bookmark_html(folders, bookmarks):
    lines = ['<!DOCTYPE NETSCAPE-Bookmark-file-1>',
             '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
             '<TITLE>Bookmarks</TITLE>', '<H1>Bookmarks</H1>', '<DL><p>']
    pending = [(None, 1)]
    while pending:
        item, level = pending.pop()
        indent = "    " * min(level, MAX_DEPTH)
        if item == "end":
            lines.append(f"{indent}</DL><p>")
            continue
        if isinstance(item, Bookmark):
            lines.append(f'{indent}<DT><A HREF="{escape(item.url)}">{escape(item.title)}</A>')
            continue
        parent = None
        if isinstance(item, Folder):
            parent = item.id
            lines.extend((f"{indent}<DT><H3>{escape(item.name)}</H3>", f"{indent}<DL><p>"))
            pending.append(("end", level))
        child_level = level + 1 if parent else level
        pending.extend((child, child_level) for child in reversed(folders[parent] + bookmarks[parent]))
    lines.append("</DL><p>")
    return "\n".join(lines) + "\n"


def xml_text(value: str) -> str:
    # XML 1.0 excludes certain characters even when escaped.
    return "".join(char for char in value if char in "\t\r\n" or
                   32 <= ord(char) <= 0xD7FF or 0xE000 <= ord(char) <= 0xFFFD or ord(char) >= 0x10000)


def feed_opml(folders, subscriptions):
    output = StringIO()
    xml = XMLGenerator(output, encoding="UTF-8", short_empty_elements=True)
    xml.startDocument()
    xml.startElement("opml", {"version": "2.0"})
    xml.startElement("head", {})
    xml.startElement("title", {})
    xml.characters("Reader Station Feeds")
    xml.endElement("title")
    xml.endElement("head")
    xml.startElement("body", {})
    pending = [iter(folders[None] + subscriptions[None])]
    while pending:
        item = next(pending[-1], None)
        if item is None:
            pending.pop()
            if pending:
                xml.endElement("outline")
        elif isinstance(item, Folder):
            label = xml_text(item.name)
            xml.startElement("outline", {"text": label, "title": label})
            pending.append(iter(folders[item.id] + subscriptions[item.id]))
        else:
            subscription, source = item
            url = xml_text(source.feed_url or source.requested_url)
            title = xml_text(subscription.title_override or source.title or url)
            attrs = {"text": title, "title": title, "type": "rss", "xmlUrl": url}
            if source.poll_url:
                attrs["htmlUrl"] = xml_text(source.requested_url)
            xml.startElement("outline", attrs)
            xml.endElement("outline")
    xml.endElement("body")
    xml.endElement("opml")
    xml.endDocument()
    return output.getvalue() + "\n"


@router.get("/export")
def export(kind: Literal["feeds", "bookmarks"], viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    body, filename, media_type = export_section(db, viewer[0], kind)
    return Response(body, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def export_section(db: Session, account: str, kind: Literal["feeds", "bookmarks"]):
    folders = defaultdict(list)
    for folder in account_folders(db, account, kind):
        folders[folder.parent_id].append(folder)
    items = defaultdict(list)
    if kind == "bookmarks":
        for row in db.scalars(select(Bookmark).where(Bookmark.account == account).order_by(Bookmark.title, Bookmark.id)):
            items[row.folder_id].append(row)
        return bookmark_html(folders, items), "reader-station-bookmarks.html", "text/html"
    for subscription, source in account_subscriptions(db, account):
        if source.is_virtual:
            continue
        items[subscription.folder_id].append((subscription, source))
    return feed_opml(folders, items), "reader-station-feeds.opml", "text/x-opml; charset=utf-8"
