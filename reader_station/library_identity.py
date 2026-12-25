import hashlib
from uuid import UUID

from .feed_fetch import FeedError, feed_url


def identity(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def feed_save_key(item_id: UUID, original_url: str | None, virtual: bool) -> tuple[str, bool]:
    if original_url and not virtual:
        try:
            return identity(str(feed_url(original_url))), True
        except FeedError:
            pass
    return identity(f"feed:{item_id}"), False
