from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from .agent_credentials import api_read_account
from .bookmarks import BookmarkView, list_bookmarks
from .db import get_db
from .feed_images import IMAGE_PATH
from .feeds import FeedArticle, FeedPage, SubscriptionView, list_subscriptions, read_article_image, read_feed_article, read_feed_page
from .library import LibraryDetail, LibrarySummary, read_library, read_library_item
from .organization import Kind, OrganizationView, list_organization

router = APIRouter(prefix="/api/v1", tags=["Token API"])
Account = Annotated[str, Depends(api_read_account)]
Database = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]
Tags = Annotated[list[UUID] | None, Query()]


def token_image_url(url: str) -> str:
    return f"/api/v1{url[4:]}" if IMAGE_PATH.fullmatch(url) else url


@router.get("/bookmarks")
def bookmarks(account: Account, db: Database, limit: Limit = 25, offset: Offset = 0,
              folder_id: UUID | None = None, tag_id: Tags = None) -> list[BookmarkView]:
    return list_bookmarks(db, account, limit, offset, folder_id, tag_id)


@router.get("/subscriptions")
def subscriptions(account: Account, db: Database, folder_id: UUID | None = None,
                  tag_id: Tags = None) -> list[SubscriptionView]:
    return list_subscriptions(db, account, folder_id, tag_id)


@router.get("/feed-items")
def feed_items(account: Account, db: Database, subscription_id: UUID | None = None, unread: bool = False,
               folder_id: UUID | None = None, tag_id: Tags = None, snapshot: datetime | None = None,
               cursor: UUID | None = None, limit: Limit = 30, sort: Literal["newest", "oldest"] = "newest") -> FeedPage:
    page = read_feed_page(db, account, subscription_id, unread, folder_id, tag_id, snapshot, cursor, limit, sort=sort)
    for item in page.items:
        if item.thumbnail_url:
            item.thumbnail_url = token_image_url(item.thumbnail_url)
    return page


@router.get("/feed-items/{item_id}")
def article(item_id: UUID, account: Account, db: Database, subscription_id: UUID | None = None) -> FeedArticle:
    item = read_feed_article(db, account, item_id, subscription_id)
    if item.thumbnail_url:
        item.thumbnail_url = token_image_url(item.thumbnail_url)
    for image in item.images:
        image.url = token_image_url(image.url)
    return item


@router.get("/feed-items/{item_id}/images/{image_id}", response_class=StreamingResponse,
            responses={200: {"content": {"image/png": {}}}})
def article_image(item_id: UUID, image_id: UUID, account: Account, db: Database):
    return read_article_image(db, account, item_id, image_id)


@router.get("/library")
def library(account: Account, db: Database, limit: Limit = 50, offset: Offset = 0,
            folder_id: UUID | None = None, tag_id: Tags = None,
            collection: Literal["websites", "books"] | None = None,
            archived: bool = False, in_progress: bool = False) -> list[LibrarySummary]:
    return read_library(db, account, limit, offset, folder_id, tag_id, collection, archived=archived, in_progress=in_progress)


@router.get("/library/{item_id}")
def saved_item(item_id: UUID, account: Account, db: Database) -> LibraryDetail:
    return read_library_item(db, account, item_id)


@router.get("/organization/{kind}")
def organization(kind: Kind, account: Account, db: Database) -> OrganizationView:
    return list_organization(db, account, kind)
