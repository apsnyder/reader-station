from hashlib import sha256
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .agent_credentials import audit
from .agent_models import AgentCredential
from .bookmarks import BookmarkInput
from .feed_fetch import image_url, plain
from .feed_images import article_image_path, decode_image, save_feed_image
from .feed_jobs import FEED_SNAPSHOT_LOCK
from .feed_models import BodyFormat, FeedImage, FeedItem, FeedSource, Subscription
from .feeds import ArticleImage, FeedArticle, SourceReference, lock_subscriptions, read_feed_article, require_subscription_capacity, subscription_view
from .guardrails import admit_upload, require_private_entry_capacity, spend_budget, upload_slot
from .organization import NameInput, item_tags


class PublishedImageInput(BaseModel):
    url: Annotated[str, Field(min_length=1, max_length=2048, description="Absolute public HTTPS image URL.")] | None = None
    image_id: UUID | None = Field(default=None, description="Private image ID returned by upload_feed_image.")
    alt: Annotated[str, Field(max_length=300, description="Plain-text description for screen readers.")] = ""
    after_paragraph: Annotated[int, Field(
        ge=0, description="Use 0 before the article text, or 1 after the first blank-line-delimited paragraph.",
    )] = 0

    @model_validator(mode="after")
    def require_image_source(self):
        if (self.url is None) == (self.image_id is None):
            raise ValueError("Provide exactly one of url or image_id.")
        return self

    @field_validator("url")
    @classmethod
    def normalize_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value.strip())
        url = image_url(httpx.URL(""), value) if parts.netloc and parts.username is None else None
        if not url:
            raise ValueError("Use an absolute public HTTPS image URL on the default port without credentials.")
        return url

    @field_validator("alt")
    @classmethod
    def normalize_alt(cls, value: str) -> str:
        return plain(value, 300, html=False)


class ArticleInput(BaseModel):
    title: Annotated[str, Field(min_length=1, max_length=500)]
    body_format: BodyFormat = Field(default="plain", description=(
        "Use markdown for Reader formatting, including tables and KaTeX equations. Defaults to plain text."
    ))
    body: Annotated[str, Field(min_length=1, max_length=100000, description=(
        "With body_format=markdown, write inline math as $$x^2$$ and display math with opening and closing $$ "
        "on separate lines around the LaTeX source. A single dollar sign is literal. "
        "Put static charts in article.images, not in HTML, scripts, or interactive widgets."
    ))]
    original_url: Annotated[str, Field(max_length=2048)] | None = None
    references: list[SourceReference] = Field(default_factory=list, max_length=50)
    images: list[PublishedImageInput] = Field(default_factory=list, max_length=12, description=(
        "Inline images in the article. The first image supplies the list thumbnail. "
        "On revision, omit images to keep them or send an empty list to remove them."
    ))

    @field_validator("title", "body")
    @classmethod
    def validate_text(cls, value: str, info: ValidationInfo) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("Enter non-empty text without NUL characters.")
        return value if info.field_name == "body" and info.data.get("body_format") == "markdown" else value.strip()

    @field_validator("original_url")
    @classmethod
    def normalize_original(cls, value):
        return BookmarkInput(url=value).url if value is not None else None

    @field_validator("references")
    @classmethod
    def normalize_references(cls, entries: list[SourceReference]):
        return [SourceReference(url=BookmarkInput(url=entry.url).url, title=entry.title.replace("\x00", "").strip())
                for entry in entries]


class PublishedArticle(BaseModel):
    article: FeedArticle
    created: bool


class UploadedFeedImage(BaseModel):
    image_id: UUID
    created: bool


def find_named_feed(db: Session, account: str, title: str):
    return db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.account == account, FeedSource.is_virtual, func.lower(FeedSource.title) == title.lower(),
    )).first()


def create_virtual(db: Session, account: str, title: str):
    lock_subscriptions(db, account)
    existing = find_named_feed(db, account, title)
    if existing:
        subscription, source = existing
        return subscription_view(subscription, source, item_tags(db, account, "feeds", [subscription.id]).get(subscription.id, [])), False
    require_subscription_capacity(db, account)
    source = FeedSource(requested_url=f"urn:reader-station:virtual:{uuid4()}", is_virtual=True, title=title, kind="virtual")
    db.add(source)
    db.flush()
    subscription = Subscription(account=account, source_id=source.id)
    db.add(subscription)
    db.flush()
    return subscription_view(subscription, source, []), True


def virtual_source(db: Session, account: str, subscription_id: UUID):
    row = db.execute(select(Subscription, FeedSource).join(FeedSource).where(
        Subscription.id == subscription_id, Subscription.account == account, FeedSource.is_virtual,
    ).with_for_update(of=FeedSource)).one_or_none()
    if row is None:
        raise HTTPException(404, "Virtual feed not found.")
    return row


def rename_virtual(db: Session, account: str, subscription_id: UUID, title: str):
    lock_subscriptions(db, account)
    subscription, source = virtual_source(db, account, subscription_id)
    existing = find_named_feed(db, account, title)
    if existing and existing[0].id != subscription_id:
        raise HTTPException(409, "A virtual feed already uses this name.")
    source.title = title
    source.last_success_at = db.scalar(select(func.clock_timestamp()))
    return subscription_view(subscription, source, item_tags(db, account, "feeds", [subscription.id]).get(subscription.id, []))


def article_values(data: ArticleInput):
    return {"title": data.title, "body": data.body, "body_format": data.body_format, "original_url": data.original_url,
            "source_references": [entry.model_dump() for entry in data.references]}


def upload_image(db: Session, credential: AgentCredential, subscription_id: UUID, data_base64: str) -> UploadedFeedImage:
    _, source = virtual_source(db, credential.account, subscription_id)
    try:
        with upload_slot():
            admit_upload(credential.account, "image_upload")
            image, created = save_feed_image(db, credential.account, source.id, decode_image(data_base64))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except (BotoCoreError, ClientError, OSError):
        raise HTTPException(503, "Could not upload the image to private storage. Try again.") from None
    if created:
        audit(db, credential, "virtual.upload_image", image.id)
    return UploadedFeedImage(image_id=image.id, created=created)


def image_values(db: Session, source_id: UUID, item_id: UUID, data: ArticleInput):
    requested = {image.image_id for image in data.images if image.image_id is not None}
    if requested:
        available = set(db.scalars(select(FeedImage.id).where(FeedImage.id.in_(requested), FeedImage.source_id == source_id)))
        if available != requested:
            raise HTTPException(404, "An uploaded image was not found in this virtual feed.")
    images = {}
    for image in data.images:
        url = article_image_path(item_id, image.image_id) if image.image_id else image.url
        images.setdefault(url, ArticleImage(url=url, alt=image.alt, after_paragraph=image.after_paragraph).model_dump())
    return {"images": list(images.values()), "thumbnail_url": next(iter(images), None)}


def publish(db: Session, credential: AgentCredential, subscription_id: UUID,
            idempotency_key: str, data: ArticleInput) -> PublishedArticle:
    _, source = virtual_source(db, credential.account, subscription_id)
    external_id = sha256(idempotency_key.encode()).hexdigest()
    item = db.scalar(select(FeedItem).where(FeedItem.source_id == source.id, FeedItem.external_id == external_id))
    if item:
        return PublishedArticle(article=read_feed_article(db, credential.account, item.id, subscription_id), created=False)

    spend_budget(db, credential.account, "publish")
    require_private_entry_capacity(db, credential.account)
    # Match the regular worker's timeline snapshot lock so a publish cannot fall behind
    # a browser's snapshot while its transaction is still uncommitted.
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": FEED_SNAPSHOT_LOCK})
    received_at = db.scalar(select(func.clock_timestamp()))
    item_id = uuid4()
    item = FeedItem(id=item_id, source_id=source.id, external_id=external_id, idempotency_key=idempotency_key,
                    author=credential.name, published_by=credential.id, sort_at=received_at, received_at=received_at,
                    published_at=received_at, **article_values(data), **image_values(db, source.id, item_id, data))
    source.last_success_at = received_at
    db.add(item)
    db.flush()
    audit(db, credential, "virtual.publish", item.id)
    return PublishedArticle(article=read_feed_article(db, credential.account, item.id, subscription_id), created=True)


def revise(db: Session, credential: AgentCredential, subscription_id: UUID, item_id: UUID, data: ArticleInput):
    _, source = virtual_source(db, credential.account, subscription_id)
    item = db.scalar(select(FeedItem).where(FeedItem.id == item_id, FeedItem.source_id == source.id))
    if item is None:
        raise HTTPException(404, "Virtual article not found.")
    values = article_values(data)
    if "images" in data.model_fields_set:
        values.update(image_values(db, source.id, item.id, data))
    if any(getattr(item, name) != value for name, value in values.items()):
        spend_budget(db, credential.account, "revise")
        for name, value in values.items():
            setattr(item, name, value)
        source.last_success_at = db.scalar(select(func.clock_timestamp()))
        audit(db, credential, "virtual.revise", item.id)
    return read_feed_article(db, credential.account, item.id, subscription_id)
