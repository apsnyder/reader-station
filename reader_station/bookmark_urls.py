from typing import Annotated

from fastapi import HTTPException
from pydantic import AfterValidator, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Bookmark


def validate_bookmark_url(value: str) -> str:
    value = value.strip()
    if any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value:
        raise ValueError("Enter an HTTP or HTTPS URL without spaces or control characters")
    if len(value.encode()) > 2048:
        raise ValueError("URL exceeds 2048 bytes")
    if value.partition("://")[0].lower() not in {"http", "https"}:
        raise ValueError("Enter an HTTP or HTTPS URL")
    parsed = HttpUrl(value)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Remove the credentials from the URL")
    return value


BookmarkURL = Annotated[str, Field(min_length=1, max_length=2048), AfterValidator(validate_bookmark_url)]


def set_bookmark_url(db: Session, row: Bookmark, url: str):
    # Preserve legacy duplicates when the URL itself is unchanged.
    if row.url == url:
        return
    if db.scalar(select(Bookmark.id).where(Bookmark.account == row.account, Bookmark.url == url).limit(1)):
        raise HTTPException(409, "This URL is already bookmarked.")
    row.url = url
