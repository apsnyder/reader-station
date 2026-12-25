import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator
from sqlalchemy import and_, delete, func, literal, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import viewer_session
from .config import settings
from .db import Bookmark, engine, get_db
from .feed_catalog import CatalogPage, CatalogRecommendations, CatalogResult, CatalogSite, catalog_domain, catalog_search, for_you_feeds
from .feed_fetch import FeedError, feed_url, public_ip
from .feed_images import article_image_path, feed_image_ids, open_feed_image
from .feed_jobs import FEED_SNAPSHOT_LOCK, enqueue, enqueue_discovery, enqueue_document_removal, enqueue_extraction
from .feed_models import BodyFormat, CatalogFeed, FeedDiscovery, FeedImage, FeedItem, FeedRead, FeedSource, OpeningMode, PublisherArticle, RecentFeedView, Subscription
from .library_identity import feed_save_key
from .library_models import LibraryItem
from .publisher import ReaderNode
from .guardrails import account_lock, effective_feed_limit, spend_budget
from .organization import Assignment, add_organization, item_tags, lock_organization, organization_filters, set_subscription_opening
from .organization_models import Folder
from .recent_views import record_recent_view

router = APIRouter(prefix="/api")
SUBSCRIPTION_TITLE = func.coalesce(Subscription.title_override, FeedSource.title)


class SubscriptionInput(BaseModel):
    url: Annotated[str, Field(min_length=1, max_length=2048)]

    @field_validator("url")
    @classmethod
    def normalize(cls, value: str) -> str:
        try:
            url = feed_url(value)
        except FeedError as error:
            raise ValueError(str(error)) from None
        try:
            is_public = public_ip(url.host)
        except ValueError:
            return str(url)  # Hostnames are resolved and checked at connection time.
        if not is_public:
            raise ValueError("The feed must use a public address.")
        return str(url)


class OrganizedSubscriptionInput(SubscriptionInput):
    organization: Assignment | None = None


class SubscriptionView(BaseModel):
    id: UUID
    favicon_url: str | None = None
    url: str | None
    title: str
    kind: Literal["rss", "atom", "virtual"] | None
    error: str | None
    last_success_at: datetime | None
    next_poll_at: datetime
    folder_id: UUID | None
    tag_ids: list[UUID] = Field(default_factory=list)
    open_original: bool
    opening_mode: OpeningMode


class FeedItemView(BaseModel):
    id: UUID
    subscription_id: UUID
    source_title: str
    title: str
    author: str
    original_url: str | None
    thumbnail_url: str | None = Field(description="Public HTTPS URL or authorized Reader Station path for the optional feed-list thumbnail.")
    summary: str
    published_at: datetime | None
    received_at: datetime
    read: bool
    opens_original: bool
    opening_mode: OpeningMode
    ai_generated: bool


class SourceReference(BaseModel):
    title: Annotated[str, Field(max_length=300)] = ""
    url: Annotated[str, Field(min_length=1, max_length=2048)]


class ArticleImage(BaseModel):
    url: str
    alt: str = ""
    after_paragraph: int = 0


class FeedArticle(FeedItemView):
    body: str
    body_format: BodyFormat
    images: list[ArticleImage] = Field(default_factory=list, description="Inline images with alt text and paragraph placement.")
    source_references: list[SourceReference] = Field(default_factory=list)
    agent_id: UUID | None = None


class FeedPage(BaseModel):
    items: list[FeedItemView]
    snapshot: datetime
    next_cursor: UUID | None
    unread_count: int | None


class TimelinePage(FeedPage):
    library_ids: dict[UUID, UUID]


class SidebarUnreadCounts(BaseModel):
    subscriptions: dict[UUID, int]
    folders: dict[UUID, int]


class SubscriptionInfo(BaseModel):
    created_at: datetime
    last_success_at: datetime | None
    last_article_at: datetime | None
    error: str | None


class ReadInput(BaseModel):
    read: bool


class ReadBatch(BaseModel):
    batch_id: UUID
    count: int


class OpeningInput(BaseModel):
    opening_mode: OpeningMode | None = None
    open_original: bool | None = None

    @model_validator(mode="after")
    def require_preference(self):
        if self.opening_mode is None and self.open_original is None:
            raise ValueError("Choose a default opening mode.")
        return self

    def mode(self) -> OpeningMode:
        return self.opening_mode or ("original" if self.open_original else "rss")


class PublisherView(BaseModel):
    status: Literal["pending", "ready", "unavailable"]
    body: str | None = None
    content: list[str | ReaderNode] | None = None


def default_opening(open_original: bool, use_reader_view: bool, use_browser_session: bool) -> OpeningMode:
    if use_browser_session:
        return "browser"
    if use_reader_view:
        return "reader"
    return "original" if open_original else "rss"


class NewItemCount(BaseModel):
    count: int


class RefreshResult(BaseModel):
    queued: int


class DiscoveredFeed(BaseModel):
    url: str
    title: str
    kind: Literal["rss", "atom"]
    subscription_id: UUID | None = None


class DiscoveryView(BaseModel):
    pending: bool
    feeds: list[DiscoveredFeed] = Field(default_factory=list)
    error: str | None = None


@router.post("/subscriptions/refresh", status_code=202)
def refresh_subscriptions(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> RefreshResult:
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=60)
    account = viewer[0]
    account_lock(db, account, 2047)
    account_sources = select(Subscription.source_id).where(Subscription.account == account)
    sources = db.scalars(select(FeedSource).where(
        FeedSource.id.in_(account_sources), ~FeedSource.is_virtual,
        or_(FeedSource.last_attempt_at.is_(None), FeedSource.last_attempt_at <= cutoff),
    ).order_by(FeedSource.id).limit(min(20, settings().manual_refresh_sources_per_15_minutes))
      .with_for_update(of=FeedSource)).all()
    queued = 0
    for source in sources:
        if enqueue(db, source.id):
            source.next_poll_at = now
            queued += 1
    spend_budget(db, account, "manual_refresh", queued)
    db.commit()
    return RefreshResult(queued=queued)


def subscription_view(subscription: Subscription, source: FeedSource, tags: list[UUID]) -> SubscriptionView:
    return SubscriptionView(
        id=subscription.id, url=None if source.is_virtual else source.requested_url, favicon_url=source.favicon_url,
        title=subscription.title_override or source.title or feed_url(source.requested_url).host,
        kind=source.kind, error=source.error, last_success_at=source.last_success_at, next_poll_at=source.next_poll_at,
        folder_id=subscription.folder_id, tag_ids=tags, open_original=subscription.open_original,
        opening_mode=default_opening(subscription.open_original, subscription.use_reader_view, subscription.use_browser_session),
    )


def account_items(account: str, subscription_id: UUID | None = None):
    conditions = [Subscription.account == account, Subscription.source_id == FeedItem.source_id,
                  FeedItem.restore_account.in_(("", account))]
    if subscription_id:
        conditions.append(Subscription.id == subscription_id)
    return and_(*conditions)


def timeline_items(account: str):
    restored = FeedItem.__table__.alias("restored")
    return and_(FeedItem.restore_account.in_(("", account)), or_(
        FeedItem.restore_account == account,
        ~select(restored.c.id).where(restored.c.source_id == FeedItem.source_id,
                                    restored.c.external_id == FeedItem.external_id,
                                    restored.c.restore_account == account).exists(),
    ))


def matching_placements(account: str, subscription_id: UUID | None = None,
                        folder_id: UUID | None = None, tag_ids: list[UUID] | None = None):
    filters = organization_filters(account, "feeds", folder_id, tag_ids)
    if subscription_id:
        return select(Subscription.id).where(Subscription.account == account, Subscription.id == subscription_id, *filters)
    # Filter placements before choosing one per source. Prefer the unfiled
    # placement when it matches, then the oldest matching placement.
    rank = func.row_number().over(
        partition_by=Subscription.source_id,
        order_by=(Subscription.folder_id.is_not(None), Subscription.created_at, Subscription.id),
    ).label("rank")
    placements = select(Subscription.id, rank).where(Subscription.account == account, *filters).subquery()
    return select(placements.c.id).where(placements.c.rank == 1)


def item_view(item, subscription_id, title, read_at, open_original, use_reader_view, use_browser_session, is_virtual):
    return FeedItemView(
        id=item.id, subscription_id=subscription_id, source_title=title, title=item.title,
        author=item.author, original_url=item.original_url, thumbnail_url=item.thumbnail_url, summary=item.body[:1000],
        published_at=item.published_at, received_at=item.received_at, read=read_at is not None,
        opening_mode=default_opening(open_original, use_reader_view, use_browser_session),
        opens_original=bool(item.original_url and (open_original or
                            (not (use_reader_view or use_browser_session or item.body.strip() or item.thumbnail_url)))),
        ai_generated=is_virtual,
    )


def visible_article(account: str, item_id: UUID, subscription_id: UUID | None = None):
    return select(FeedItem, Subscription.id, SUBSCRIPTION_TITLE, FeedRead.read_at, Subscription.open_original, Subscription.use_reader_view, Subscription.use_browser_session, FeedSource.is_virtual).join(
        Subscription, account_items(account),
    ).join(FeedSource, FeedSource.id == FeedItem.source_id).outerjoin(
        FeedRead, and_(FeedRead.item_id == FeedItem.id, FeedRead.account == account),
    ).where(FeedItem.id == item_id, Subscription.id.in_(matching_placements(account, subscription_id)))


def list_subscriptions(db: Session, account: str, folder_id: UUID | None = None,
                       tag_ids: list[UUID] | None = None, subscription_id: UUID | None = None) -> list[SubscriptionView]:
    filters = organization_filters(account, "feeds", folder_id, tag_ids)
    if subscription_id:
        filters.append(Subscription.id == subscription_id)
    rows = db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.account == account, *filters,
    ).order_by(func.lower(func.coalesce(SUBSCRIPTION_TITLE, FeedSource.requested_url)), Subscription.id)).all()
    tags = item_tags(db, account, "feeds", [subscription.id for subscription, _ in rows])
    return [subscription_view(subscription, source, tags.get(subscription.id, [])) for subscription, source in rows]


@router.get("/subscriptions")
def subscriptions(folder_id: UUID | None = None, tag_id: list[UUID] | None = Query(None),
                  viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> list[SubscriptionView]:
    return list_subscriptions(db, viewer[0], folder_id, tag_id)


@router.get("/subscriptions/unread-counts")
def sidebar_unread_counts(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> SidebarUnreadCounts:
    account = viewer[0]
    placements = db.execute(select(Subscription.id, Subscription.source_id, Subscription.folder_id)
                            .where(Subscription.account == account)).all()
    parents = dict(db.execute(select(Folder.id, Folder.parent_id)
                              .where(Folder.account == account, Folder.kind == "feeds")).all())
    unread = dict(db.execute(
        select(FeedItem.source_id, func.count()).where(
            FeedItem.source_id.in_({row.source_id for row in placements}),
            timeline_items(account),
            ~select(FeedRead.item_id).where(FeedRead.item_id == FeedItem.id, FeedRead.account == account).exists(),
        ).group_by(FeedItem.source_id)
    ).all())

    # As in matching_placements, count a source just once in each combined timeline.
    sources: dict[UUID, set[UUID]] = {folder: set() for folder in parents}
    for _, source, folder in placements:
        while folder in parents and source not in sources[folder]:
            sources[folder].add(source)
            folder = parents[folder]
    return SidebarUnreadCounts(
        subscriptions={row.id: unread.get(row.source_id, 0) for row in placements},
        folders={folder: sum(unread.get(source, 0) for source in group) for folder, group in sources.items()},
    )


def lock_subscriptions(db: Session, account: str):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:account, 2043))"), {"account": account})


@router.post("/subscriptions/discover")
def discover_subscriptions(data: SubscriptionInput, viewer=Depends(viewer_session),
                           db: Session = Depends(get_db)) -> DiscoveryView:
    now = datetime.now(UTC)
    account = viewer[0]
    lock_subscriptions(db, account)
    row = db.scalar(select(FeedDiscovery).where(FeedDiscovery.account == account, FeedDiscovery.url == data.url))
    if row and row.finished_at:
        max_age = timedelta(seconds=30) if row.error or not row.feeds else timedelta(minutes=10)
        if now - row.finished_at < max_age:
            matches = subscription_matches(db, account, [feed["url"] for feed in row.feeds or []])
            return DiscoveryView(pending=False, error=row.error, feeds=[
                DiscoveredFeed(**feed, subscription_id=matches[feed["url"]][0].id if feed["url"] in matches else None)
                for feed in row.feeds or []
            ])
    if row and row.finished_at is None:
        elapsed = now - row.requested_at
        if elapsed < timedelta(seconds=30):
            return DiscoveryView(pending=True)
        if elapsed < timedelta(minutes=1):
            return DiscoveryView(pending=False, error="The website took too long to respond. Try again shortly.")
    recent = db.scalar(select(func.count()).select_from(FeedDiscovery).where(
        FeedDiscovery.account == account, FeedDiscovery.requested_at > now - timedelta(minutes=1),
    ))
    if recent >= 10:
        raise HTTPException(429, "Too many lookups. Try again in a minute.")
    if row is None:
        row = FeedDiscovery(account=account, url=data.url, requested_at=now)
        db.add(row)
        db.flush()
    if enqueue_discovery(db, row.id):
        row.requested_at = now
        row.finished_at = row.feeds = row.error = None
        db.commit()
    return DiscoveryView(pending=True)


def subscription_matches(db: Session, account: str, urls: list[str]):
    if not urls:
        return {}
    rows = db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.account == account, or_(
            FeedSource.requested_url.in_(urls), FeedSource.poll_url.in_(urls), FeedSource.feed_url.in_(urls),
        ),
    ).order_by(Subscription.created_at, Subscription.id))
    matches = {}
    for subscription, source in rows:
        for url in (source.requested_url, source.poll_url, source.feed_url):
            if url in urls:
                matches.setdefault(url, (subscription, source))
    return matches


@router.get("/feed-catalog")
def read_catalog(q: str = Query("", max_length=200), limit: int = Query(25, ge=1, le=100),
                 offset: int = Query(0, ge=0, le=100000), viewer=Depends(viewer_session),
                 db: Session = Depends(get_db)) -> CatalogPage:
    rows = catalog_search(db, q.strip(), limit + 1, offset)
    page = rows[:limit]
    matches = subscription_matches(db, viewer[0], [feed.url for feed in page])
    return CatalogPage(has_more=len(rows) > limit, feeds=[
        CatalogResult.model_validate(feed).model_copy(update={
            "subscription_id": matches[feed.url][0].id if feed.url in matches else None,
        }) for feed in page
    ])


@router.get("/feed-catalog/recommendations")
def catalog_recommendations(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> CatalogRecommendations:
    account = viewer[0]
    bookmark_urls = db.scalars(select(Bookmark.url).where(Bookmark.account == account)
                               .order_by(Bookmark.created_at.desc(), Bookmark.id).limit(500))
    subscriptions = db.scalars(select(FeedSource).join(Subscription).where(
        Subscription.account == account, ~FeedSource.is_virtual,
    ).order_by(Subscription.created_at.desc(), Subscription.id)).unique().all()
    source_urls = {url for source in subscriptions for url in
                   (source.requested_url, source.poll_url, source.feed_url) if url}
    catalog = db.scalars(select(CatalogFeed).order_by(CatalogFeed.priority, CatalogFeed.name, CatalogFeed.url)).all()
    catalog_sites = {feed.url: feed.website for feed in catalog if feed.url in source_urls}

    def sites(urls):
        result = {}
        for value in urls:
            try:
                url = feed_url(value)
                domain = catalog_domain(url)
            except FeedError:
                continue
            if "." in domain:
                result.setdefault(domain, CatalogSite(domain=domain, website=str(url.copy_with(path="/", query=None))))
        return result

    bookmark_sites = sites(bookmark_urls)
    publisher_sites = sites(
        next((catalog_sites[url] for url in (source.feed_url, source.poll_url, source.requested_url)
              if url in catalog_sites), source.requested_url)
        for source in subscriptions
    )
    related_domains = bookmark_sites.keys() | publisher_sites.keys()
    rows = [row for row in catalog if row.domain in related_domains and row.url not in source_urls]
    return CatalogRecommendations(
        for_you=for_you_feeds(catalog, subscriptions),
        bookmarks=[CatalogResult.model_validate(row) for row in rows if row.domain in bookmark_sites][:24],
        publishers=[CatalogResult.model_validate(row) for row in rows if row.domain in publisher_sites][:24],
        bookmark_sites=list(bookmark_sites.values())[:30],
        publisher_sites=list(publisher_sites.values())[:30],
    )


def add_subscription(db: Session, account: str, url: str,
                     folder_id: UUID | None = None, title: str | None = None):
    # Removing a subscription does not reset the account's creation budget.
    spend_budget(db, account, "subscribe")
    # Acquire the source row atomically, including when a concurrent account deletion removes it.
    statement = insert(FeedSource).values(requested_url=url)
    source = db.scalars(statement.on_conflict_do_update(
        index_elements=["requested_url"], set_={"requested_url": statement.excluded.requested_url},
    ).returning(FeedSource)).one()
    subscription = Subscription(account=account, source_id=source.id, folder_id=folder_id, title_override=title)
    db.add(subscription)
    db.flush()
    if source.next_poll_at <= db.scalar(select(func.clock_timestamp())):
        enqueue(db, source.id)
    return subscription, source


def subscribe_url(db: Session, account: str, url: str):
    lock_subscriptions(db, account)
    match = subscription_matches(db, account, [url]).get(url)
    if match:
        existing, source = match
        tags = item_tags(db, account, "feeds", [existing.id])
        return subscription_view(existing, source, tags.get(existing.id, [])), False
    require_subscription_capacity(db, account)
    subscription, source = add_subscription(db, account, url)
    return subscription_view(subscription, source, []), True


def require_subscription_capacity(db: Session, account: str):
    limit = effective_feed_limit(db, account)
    if limit and db.scalar(select(func.count()).select_from(Subscription).where(Subscription.account == account)) >= limit:
        raise HTTPException(409, f"This account has reached its {limit}-subscription limit.")


@router.post("/subscriptions", status_code=201, responses={200: {"model": SubscriptionView}})
def subscribe(data: OrganizedSubscriptionInput, response: Response, viewer=Depends(viewer_session),
              db: Session = Depends(get_db)) -> SubscriptionView:
    if data.organization is not None:
        lock_organization(db, viewer[0], "feeds")
    result, created = subscribe_url(db, viewer[0], data.url)
    if data.organization is not None:
        assignment = add_organization(db, viewer[0], "feeds", result.id, data.organization)
        result = result.model_copy(update=assignment.model_dump())
    if not created:
        response.status_code = 200
    db.commit()
    return result


@router.get("/subscriptions/{subscription_id}/info")
def subscription_info(subscription_id: UUID, viewer=Depends(viewer_session),
                      db: Session = Depends(get_db)) -> SubscriptionInfo:
    account = viewer[0]
    # Use the same ordering and private restore visibility as the subscription timeline.
    latest = select(FeedItem.sort_at).where(
        FeedItem.source_id == Subscription.source_id, timeline_items(account),
    ).order_by(FeedItem.sort_at.desc()).limit(1).scalar_subquery()
    info = db.execute(select(
        Subscription.created_at, FeedSource.last_success_at, latest.label("last_article_at"), FeedSource.error,
    ).join_from(Subscription, FeedSource).where(
        Subscription.id == subscription_id, Subscription.account == account,
    )).mappings().one_or_none()
    if info is None:
        raise HTTPException(404, "Subscription not found.")
    return SubscriptionInfo.model_validate(info)


@router.delete("/subscriptions/{subscription_id}", status_code=204)
def unsubscribe(subscription_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    lock_organization(db, account, "feeds")
    lock_subscriptions(db, account)
    source_id = db.scalar(select(Subscription.source_id).where(
        Subscription.id == subscription_id, Subscription.account == account,
    ))
    if source_id is None:
        raise HTTPException(404, "Subscription not found.")
    db.execute(delete(RecentFeedView).where(
        RecentFeedView.account == account,
        RecentFeedView.item_id.in_(select(FeedItem.id).where(FeedItem.source_id == source_id)),
    ))
    db.execute(delete(Subscription).where(Subscription.account == account, Subscription.source_id == source_id))
    if db.scalar(select(FeedSource.id).where(FeedSource.id == source_id, FeedSource.is_virtual).with_for_update()):
        for image_id in feed_image_ids(db, [source_id]):
            enqueue_document_removal(db, image_id)
        db.execute(delete(FeedSource).where(FeedSource.id == source_id))
    db.commit()
    return Response(status_code=204)


def change_opening(db: Session, account: str, subscription_id: UUID, opening_mode: OpeningMode) -> SubscriptionView:
    row = db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.id == subscription_id, Subscription.account == account,
    ).with_for_update(of=Subscription)).one_or_none()
    if row is None:
        raise HTTPException(404, "Subscription not found.")
    subscription, source = row
    set_subscription_opening(subscription, source, opening_mode)
    return subscription_view(subscription, source, item_tags(db, account, "feeds", [subscription.id]).get(subscription.id, []))


@router.put("/subscriptions/{subscription_id}/opening")
def set_opening(subscription_id: UUID, data: OpeningInput, viewer=Depends(viewer_session),
                db: Session = Depends(get_db)) -> SubscriptionView:
    result = change_opening(db, viewer[0], subscription_id, data.mode())
    db.commit()
    return result


@router.post("/subscriptions/{subscription_id}/refresh", status_code=202)
def refresh(subscription_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account_lock(db, viewer[0], 2047)
    source = db.scalar(select(FeedSource).join(Subscription).where(
        Subscription.id == subscription_id, Subscription.account == viewer[0],
    ).with_for_update(of=FeedSource))
    if source is None:
        raise HTTPException(404, "Subscription not found.")
    if source.is_virtual:
        raise HTTPException(409, "Virtual feeds update when an agent publishes.")
    now = datetime.now(UTC)
    if source.last_attempt_at and now < source.last_attempt_at + timedelta(seconds=60):
        raise HTTPException(429, "This feed was checked recently. Try again in a minute.")
    if enqueue(db, source.id):
        spend_budget(db, viewer[0], "manual_refresh")
        source.next_poll_at = now
    db.commit()
    return Response(status_code=202)


def publication_window(published_on: date | None = None,
                       time_zone: Annotated[str, Query(max_length=128)] = "UTC") -> tuple[datetime, datetime] | None:
    if published_on is None:
        return None
    try:
        zone = ZoneInfo(time_zone)
        start = datetime.combine(published_on, datetime.min.time(), zone)
        # Use consecutive local midnights, including on days when the UTC offset changes.
        return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)
    except (ValueError, ZoneInfoNotFoundError, OverflowError):
        raise HTTPException(422, "Invalid publication date or time zone.") from None


ArticleSearch = Annotated[str, Query(max_length=200, pattern=r"^[^\x00]*$")]


def timeline_query(account: str, subscription_id: UUID | None, folder_id: UUID | None, tag_ids: list[UUID] | None,
                   published: tuple[datetime, datetime] | None, recent: bool, q: str):
    placements = matching_placements(account, subscription_id, folder_id, tag_ids)
    query = select(FeedItem, Subscription.id, SUBSCRIPTION_TITLE, FeedRead.read_at, Subscription.open_original, Subscription.use_reader_view, Subscription.use_browser_session, FeedSource.is_virtual).join_from(FeedItem,
        Subscription, account_items(account, subscription_id),
    ).join(FeedSource, FeedSource.id == FeedItem.source_id).outerjoin(
        FeedRead, and_(FeedRead.item_id == FeedItem.id, FeedRead.account == account),
    ).where(Subscription.id.in_(placements), timeline_items(account))
    if term := q.strip():
        query = query.where(or_(*(field.icontains(term, autoescape=True) for field in (
            FeedItem.title, FeedItem.author, SUBSCRIPTION_TITLE, FeedItem.body,
        ))))
    if recent:
        query = query.join(RecentFeedView, and_(RecentFeedView.account == account, RecentFeedView.item_id == FeedItem.id))
    if published:
        query = query.where(FeedItem.published_at >= published[0], FeedItem.published_at < published[1])
    return query


def read_feed_page(db: Session, account: str, subscription_id: UUID | None = None,
                   unread: bool = False, folder_id: UUID | None = None, tag_ids: list[UUID] | None = None,
                   snapshot: datetime | None = None, cursor: UUID | None = None, limit: int = 30,
                   since: datetime | None = None, until: datetime | None = None,
                   sort: Literal["newest", "oldest"] = "newest",
                   published: tuple[datetime, datetime] | None = None, recent: bool = False, q: str = "") -> FeedPage:
    if snapshot is None:
        # Take the cutoff between committed ingestion batches so a new item cannot
        # fall behind the cutoff while still invisible to the first page.
        db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": FEED_SNAPSHOT_LOCK})
        snapshot = db.scalar(select(func.clock_timestamp()))
    query = timeline_query(account, subscription_id, folder_id, tag_ids, published, recent, q)
    query = query.where(FeedItem.received_at <= snapshot)
    order_time = RecentFeedView.viewed_at if recent else FeedItem.sort_at
    if cursor:
        # Resolve the cursor before applying unread status, which may have changed since the last page.
        position = db.execute(query.with_only_columns(order_time, FeedItem.id).where(FeedItem.id == cursor)).one_or_none()
        if position is None:
            raise HTTPException(404, "Feed position is no longer available.")
        key = tuple_(order_time, FeedItem.id)
        query = query.where(key > tuple_(*position) if sort == "oldest" else key < tuple_(*position))
    if since:
        query = query.where(FeedItem.sort_at >= since)
    if until:
        query = query.where(FeedItem.sort_at < until)
    # Only the first page has the full view, before any cursor or page limit.
    unread_items = query.where(FeedRead.read_at.is_(None))
    unread_count = None if cursor else db.scalar(unread_items.with_only_columns(func.count(FeedItem.id)))
    if unread:
        query = unread_items
    ordering = (order_time, FeedItem.id) if sort == "oldest" else (order_time.desc(), FeedItem.id.desc())
    rows = db.execute(query.order_by(*ordering).limit(limit + 1)).all()
    items = [item_view(*row) for row in rows[:limit]]
    return FeedPage(items=items, snapshot=snapshot, unread_count=unread_count,
                    next_cursor=items[-1].id if len(rows) > limit else None)


@router.get("/feed-items")
def feed_items(subscription_id: UUID | None = None, unread: bool = False,
               folder_id: UUID | None = None, tag_id: list[UUID] | None = Query(None),
               snapshot: datetime | None = None, cursor: UUID | None = None,
               limit: int = Query(30, ge=1, le=100), sort: Literal["newest", "oldest"] = "newest",
               recent: bool = False, q: ArticleSearch = "", published=Depends(publication_window),
               viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> TimelinePage:
    account = viewer[0]
    page = read_feed_page(db, account, subscription_id, unread, folder_id, tag_id, snapshot, cursor, limit,
                          sort=sort, published=published, recent=recent, q=q)
    # Resolve all visible saves together, using the same identities as the Reader toggle.
    keys = {item.id: feed_save_key(item.id, item.original_url, item.ai_generated)[0] for item in page.items}
    saved = dict(db.execute(select(LibraryItem.identity, LibraryItem.id).where(
        LibraryItem.account == account, LibraryItem.identity.in_(keys.values()),
    )).all()) if keys else {}
    return TimelinePage(**dict(page), library_ids={item: saved[key] for item, key in keys.items() if key in saved})


@router.put("/feed-items/mark-all-read")
def mark_all_read(snapshot: AwareDatetime, confirmed_count: Annotated[int, Query(ge=1)],
                  subscription_id: UUID | None = None, folder_id: UUID | None = None,
                  tag_id: list[UUID] | None = Query(None), recent: bool = False, q: ArticleSearch = "",
                  older_than: Literal["today", "week", "30-days"] | None = None,
                  published_on: date | None = None, time_zone: Annotated[str, Query(max_length=128)] = "UTC",
                  viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> ReadBatch:
    account = viewer[0]
    published = publication_window(published_on, time_zone)
    query = timeline_query(account, subscription_id, folder_id, tag_id, published, recent, q)
    query = query.where(FeedItem.received_at <= snapshot)
    if older_than:
        # Use the timeline date (receipt for undated articles), independent of the snapshot's age.
        now = datetime.now(UTC)
        if older_than == "today":
            try:
                zone = ZoneInfo(time_zone)
            except (ValueError, ZoneInfoNotFoundError):
                raise HTTPException(422, "Invalid time zone.") from None
            cutoff = datetime.combine(now.astimezone(zone).date(), datetime.min.time(), zone).astimezone(UTC)
        else:
            cutoff = now - timedelta(days=7 if older_than == "week" else 30)
        query = query.where(FeedItem.sort_at < cutoff)
    lock_organization(db, account, "feeds")
    lock_subscriptions(db, account)
    if recent:
        query = query.where(RecentFeedView.viewed_at <= snapshot)
    batch_id = uuid4()
    # Insert only new statuses. Undo must preserve previously read articles and later manual changes.
    unread = query.where(FeedRead.read_at.is_(None)).with_only_columns(
        literal(account), FeedItem.id, literal(batch_id),
    )
    inserted = insert(FeedRead).from_select(
        ["account", "item_id", "read_batch_id"], unread,
    ).on_conflict_do_nothing().returning(FeedRead.item_id).cte()
    count = db.scalar(select(func.count()).select_from(inserted))
    if count > confirmed_count:
        db.rollback()
        raise HTTPException(409, "The unread count changed. Review the updated count and try again.")
    db.commit()
    return ReadBatch(batch_id=batch_id, count=count)


@router.delete("/feed-items/read-batches/{batch_id}", status_code=204)
def undo_mark_all_read(batch_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    db.execute(delete(FeedRead).where(FeedRead.account == viewer[0], FeedRead.read_batch_id == batch_id))
    db.commit()
    return Response(status_code=204)


@router.get("/feed-items/new-count")
def new_items(after: datetime, subscription_id: UUID | None = None,
              folder_id: UUID | None = None, tag_id: list[UUID] | None = Query(None), unread: bool = False,
              q: ArticleSearch = "", published=Depends(publication_window),
              viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> NewItemCount:
    query = timeline_query(viewer[0], subscription_id, folder_id, tag_id, published, False, q)
    query = query.where(FeedItem.received_at > after)
    if unread:
        query = query.where(FeedRead.read_at.is_(None))
    return NewItemCount(count=db.scalar(query.with_only_columns(func.count(FeedItem.id))))


def read_feed_article(db: Session, account: str, item_id: UUID, subscription_id: UUID | None = None) -> FeedArticle:
    row = db.execute(visible_article(account, item_id, subscription_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Article not found.")
    item = row[0]
    return FeedArticle(**item_view(*row).model_dump(), body=item.body, body_format=item.body_format, images=item.images,
                       source_references=item.source_references, agent_id=item.published_by)


@router.get("/feed-items/{item_id}")
def article(item_id: UUID, subscription_id: UUID | None = None,
            viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> FeedArticle:
    return read_feed_article(db, viewer[0], item_id, subscription_id)


def read_article_image(db: Session, account: str, item_id: UUID, image_id: UUID) -> StreamingResponse:
    item = db.scalar(visible_article(account, item_id))
    path = article_image_path(item_id, image_id)
    if item and any(image.get("url") == path for image in item.images):
        image = db.get(FeedImage, image_id)
        if image and image.source_id == item.source_id:
            return open_feed_image(image)
    raise HTTPException(404, "Article image not found.")


@router.get("/feed-items/{item_id}/images/{image_id}", response_class=StreamingResponse,
            responses={200: {"content": {"image/png": {}}}})
def article_image(item_id: UUID, image_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    return read_article_image(db, viewer[0], item_id, image_id)


@router.post("/feed-items/{item_id}/publisher-view")
def publisher_view(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> PublisherView:
    visible = db.execute(select(FeedItem.original_url, FeedSource.is_virtual).select_from(FeedItem)
                         .join(FeedSource, FeedSource.id == FeedItem.source_id)
                         .where(FeedItem.id == item_id, select(Subscription.id).where(account_items(viewer[0])).exists())
                         .with_for_update(of=FeedItem)).one_or_none()
    if visible is None:
        raise HTTPException(404, "Article not found.")
    url, is_virtual = visible
    if not url or is_virtual:
        return PublisherView(status="unavailable")

    now = datetime.now(UTC)
    cached = db.get(PublisherArticle, item_id)
    if cached and cached.original_url == url:
        if cached.body and cached.content is not None:
            return PublisherView(status="ready", body=cached.body, content=cached.content)
        if not cached.body and cached.finished_at and now - cached.finished_at < timedelta(minutes=15):
            return PublisherView(status="unavailable")
        if not cached.finished_at and now - cached.requested_at < timedelta(minutes=2):
            return PublisherView(status="pending")

    if enqueue_extraction(db, item_id):
        spend_budget(db, viewer[0], "publisher_view")
        if cached is None:
            db.add(PublisherArticle(item_id=item_id, original_url=url, requested_at=now))
        else:
            if cached.original_url != url:
                cached.body = cached.content = None
            cached.original_url, cached.requested_at = url, now
            cached.finished_at = None
        db.commit()
    return PublisherView(status="pending")


def require_visible_item(db: Session, account: str, item_id: UUID):
    visible = db.scalar(select(FeedItem.id).join(Subscription, account_items(account)).where(
        FeedItem.id == item_id,
    ).with_for_update(of=Subscription, read=True))
    if not visible:
        raise HTTPException(404, "Article not found.")


@router.put("/feed-items/{item_id}/viewed", status_code=204)
def record_view(item_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    # Serialize the upsert and eviction with other opens and subscription removals.
    lock_subscriptions(db, account)
    require_visible_item(db, account, item_id)
    record_recent_view(db, RecentFeedView, account, item_id)
    db.commit()
    return Response(status_code=204)


@router.put("/feed-items/{item_id}/read", status_code=204)
def mark_read(item_id: UUID, data: ReadInput, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    account = viewer[0]
    require_visible_item(db, account, item_id)
    if data.read:
        db.execute(insert(FeedRead).values(account=account, item_id=item_id).on_conflict_do_nothing())
    else:
        db.execute(delete(FeedRead).where(FeedRead.account == account, FeedRead.item_id == item_id))
    db.commit()
    return Response(status_code=204)


def feed_revision(account: str):
    with engine().connect() as connection:
        return connection.scalar(text("""
            SELECT md5(coalesce(string_agg(
                s.id::text || ':' || coalesce(f.last_attempt_at::text, '') || ':' ||
                coalesce(f.last_success_at::text, '') || ':' || f.next_poll_at::text,
                ',' ORDER BY s.id
            ), ''))
            FROM subscriptions s JOIN feed_sources f ON f.id = s.source_id
            WHERE s.account = :account
        """), {"account": account})


@router.get("/feed-events", include_in_schema=False)
async def feed_events(request: Request, viewer=Depends(viewer_session)):
    # Use short connections for each check and periodically reconnect to reauthorize the session.
    async def events():
        previous = None
        for _ in range(12):
            if await request.is_disconnected():
                return
            revision = await run_in_threadpool(feed_revision, viewer[0])
            if revision != previous:
                yield "event: feeds\ndata: changed\n\n"
                previous = revision
            else:
                yield ": keepalive\n\n"
            await asyncio.sleep(5)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
