from collections import Counter
import re
from hmac import compare_digest
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import String, case, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .feed_fetch import FeedError, feed_url, public_ip
from .feed_models import CatalogFeed, FeedSource

router = APIRouter(prefix="/api/feed-catalog")
CatalogURL = Annotated[str, Field(min_length=1, max_length=2048)]
Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


def public_catalog_url(value: str):
    try:
        url = feed_url(value)
        try:
            allowed = public_ip(url.host)
        except ValueError:
            allowed = "." in url.host
        if not allowed or len(url.raw_host) > 253:
            raise ValueError("Catalog URLs must use a public address.")
        return str(url)
    except FeedError as error:
        raise ValueError(str(error)) from None


def catalog_domain(url: httpx.URL):
    return url.host.lower().rstrip(".").removeprefix("www.")


class CatalogEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)

    url: CatalogURL
    website: CatalogURL
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=500)
    keywords: list[Keyword] = Field(min_length=1, max_length=20)
    kind: Literal["rss", "atom"]
    priority: int = Field(default=100, ge=0, le=10000)

    _normalize_urls = field_validator("url", "website")(public_catalog_url)

    @field_validator("name", "description", "keywords")
    @classmethod
    def validate_text(cls, value):
        if any(ord(char) < 32 for part in (value if isinstance(value, list) else [value]) for char in part):
            raise ValueError("Remove control characters from catalog text.")
        if isinstance(value, list):
            return list(dict.fromkeys(value))
        return value


class CatalogResult(CatalogEntry):
    subscription_id: UUID | None = None


class CatalogPage(BaseModel):
    feeds: list[CatalogResult]
    has_more: bool


class CatalogSite(BaseModel):
    domain: str
    website: str


class CatalogRecommendations(BaseModel):
    for_you: list[CatalogResult]
    bookmarks: list[CatalogResult]
    publishers: list[CatalogResult]
    bookmark_sites: list[CatalogSite]
    publisher_sites: list[CatalogSite]


class CatalogUpdate(BaseModel):
    upsert: list[CatalogEntry] = Field(default_factory=list, max_length=100)
    remove: list[CatalogURL] = Field(default_factory=list, max_length=100)

    @field_validator("remove")
    @classmethod
    def normalize_remove(cls, urls):
        return [public_catalog_url(url) for url in urls]

    @model_validator(mode="after")
    def unique_urls(self):
        urls = self.remove + [feed.url for feed in self.upsert]
        if len(urls) != len(set(urls)):
            raise ValueError("Each feed URL may occur only once per update.")
        return self


def catalog_search(db: Session, query: str, limit: int, offset: int):
    statement = select(CatalogFeed)
    order = [CatalogFeed.priority, CatalogFeed.name, CatalogFeed.url]
    if query:
        try:
            url = feed_url(query if "://" in query else "https://" + query)
            domain = catalog_domain(url)
        except FeedError:
            domain = ""
        if "." in domain:
            matching_domain = or_(CatalogFeed.domain == domain, CatalogFeed.url == str(url))
            if "://" in query or "/" in query or db.scalar(select(exists().where(matching_domain))):
                return list(db.scalars(statement.where(matching_domain).order_by(*order).limit(limit).offset(offset)))

        terms = re.findall(r"[\w+]+", query.casefold())[:12]
        if not terms:
            return []
        searchable = func.lower(func.concat_ws(" ", CatalogFeed.name, CatalogFeed.description,
                                               CatalogFeed.domain, CatalogFeed.keywords.cast(String)))
        patterns = [r"\m" + re.escape(term) + (r"\M" if len(term) == 2 else "") for term in terms]
        statement = statement.where(*(searchable.regexp_match(pattern) for pattern in patterns))
        order.insert(0, case(
            (func.lower(CatalogFeed.name) == query.casefold(), 0),
            (func.lower(CatalogFeed.name).startswith(query.casefold(), autoescape=True), 1),
            else_=2,
        ))
    return list(db.scalars(statement.order_by(*order).limit(limit).offset(offset)))


def for_you_feeds(catalog: list[CatalogFeed], subscriptions: list[FeedSource]) -> list[CatalogResult]:
    by_url = {feed.url: feed for feed in catalog}
    all_keywords = {keyword for feed in catalog for keyword in feed.keywords}
    publisher_keywords: dict[str, set[str]] = {}
    for feed in catalog:
        publisher_keywords.setdefault(feed.domain, set()).update(feed.keywords)
    followed = set()
    interests = Counter()
    for source in subscriptions:
        urls = (source.feed_url, source.poll_url, source.requested_url)
        followed.update(url for url in urls if url)
        match = next((by_url[url] for url in urls if url in by_url), None)
        if match:
            interests.update(match.keywords)
        else:
            publisher = catalog_domain(httpx.URL(source.feed_url or source.requested_url))
            keywords = publisher_keywords.get(publisher)
            if keywords:
                interests.update(keywords)
            elif source.title:
                title = " " + " ".join(re.findall(r"\w+", source.title.casefold())) + " "
                interests.update(keyword for keyword in all_keywords if f" {keyword} " in title)

    ranked = []
    for feed in catalog:
        if feed.url in followed:
            continue
        relevance = sum(interests[keyword] for keyword in feed.keywords)
        if relevance or not interests:
            ranked.append((-relevance, feed.priority, feed.name, feed.url, feed))

    results = []
    publishers = set()
    for _, _, _, _, feed in sorted(ranked):
        if feed.domain not in publishers:
            results.append(CatalogResult.model_validate(feed))
            publishers.add(feed.domain)
        if len(results) == 10:
            break
    return results


def catalog_candidates(db: Session, url: str):
    domain = catalog_domain(feed_url(url))
    return list(db.scalars(select(CatalogFeed.url).where(CatalogFeed.domain == domain)
                           .order_by(CatalogFeed.priority, CatalogFeed.url).limit(12)))


def require_catalog_token(request: Request):
    token = settings().feed_catalog_token.get_secret_value()
    scheme, _, provided = request.headers.get("Authorization", "").partition(" ")
    if not token or scheme.lower() != "bearer" or not compare_digest(provided.encode(), token.encode()):
        raise HTTPException(401, "A catalog maintenance token is required.", headers={"WWW-Authenticate": "Bearer"})


@router.put("", dependencies=[Depends(require_catalog_token)])
def update_catalog(data: CatalogUpdate, db: Session = Depends(get_db)) -> dict[str, int]:
    if data.upsert:
        statement = insert(CatalogFeed).values([
            {**feed.model_dump(), "domain": catalog_domain(httpx.URL(feed.website))}
            for feed in sorted(data.upsert, key=lambda feed: feed.url)
        ])
        db.execute(statement.on_conflict_do_update(index_elements=[CatalogFeed.url], set_={
            key: statement.excluded[key] for key in ("website", "domain", "name", "description", "keywords", "kind", "priority")
        }))
    removed = 0
    if data.remove:
        removed = db.execute(delete(CatalogFeed).where(CatalogFeed.url.in_(data.remove))).rowcount
    db.commit()
    return {"upserted": len(data.upsert), "removed": removed}
