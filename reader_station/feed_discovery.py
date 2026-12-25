import asyncio
from html.parser import HTMLParser

import httpx

from .feed_fetch import (Discovery, DownloadTooLarge, FeedError, OriginBusy, PublisherHTTPError,
                         download, feed_url, image_url, parse)

COMMON_FEED_PATHS = ("/feed/", "/rss", "/atom", "/feed.xml", "/rss.xml", "/atom.xml", "/index.xml", "/index.atom")


def is_html(page):
    return ("text/html" in page.headers.get("content-type", "").lower()
            or page.body.lstrip().lower().startswith((b"<!doctype html", b"<html")))


class IconLinks(HTMLParser):
    def __init__(self, base: httpx.URL):
        super().__init__()
        self.base = base
        self.icon = None
        self.priority = 0

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        fields = dict(attrs)
        rel = (fields.get("rel") or "").lower().split()
        if "icon" in rel:
            priority = 3 if "32x32" in (fields.get("sizes") or "").lower().split() else 2
        elif "apple-touch-icon" in rel:
            priority = 1
        else:
            return
        if priority > self.priority and (icon := image_url(self.base, fields.get("href"))):
            self.icon, self.priority = icon, priority


async def discover_favicon(url: httpx.URL, origin_lock) -> str | None:
    # Check just the origin, never a subscription's private path or query string.
    fallback = image_url(url, "/favicon.ico")
    if not fallback:
        return None
    try:
        async with asyncio.timeout(4):
            page = await download(url.join("/"), None, {}, origin_lock, accept="text/html")
        if is_html(page):
            markup = IconLinks(page.url)
            markup.feed(page.body[:128 * 1024].decode("utf-8", errors="replace"))
            return markup.icon or fallback
    except (FeedError, OriginBusy, httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError):
        pass
    return fallback


def advertised_urls(page):
    markup = Discovery()
    markup.feed(page.body.decode("utf-8", errors="replace"))
    for link in markup.links[:8]:
        try:
            candidate = feed_url(str(page.url.join(link)))
            if page.url.scheme != "https" or candidate.scheme == "https":
                yield candidate
        except (FeedError, httpx.InvalidURL):
            continue


def is_feed_path(url: httpx.URL):
    path = url.path.lower().rstrip("/")
    return path.endswith((".rss", ".atom", ".xml", "/feed", "/rss", "/atom"))


async def discover_feed_urls(url: str, origin_lock, catalog_urls=()):
    start = feed_url(url)
    found = {}
    checked = set()

    async def add_result(result):
        if result.url not in found:
            feed = await asyncio.to_thread(parse, result)
            found[result.url] = {"url": str(result.url), "title": feed.title, "kind": feed.kind}

    async def check_candidates(candidates, *, timeout=6):
        for candidate in candidates:
            if candidate in checked:
                continue
            checked.add(candidate)
            try:
                async with asyncio.timeout(timeout):
                    await add_result(await download(candidate, None, {}, origin_lock))
            except (FeedError, OriginBusy, httpx.HTTPError, TimeoutError):
                continue

    async def check_catalog_feeds():
        await check_candidates(feed_url(candidate) for candidate in catalog_urls)

    async def check_common_paths(base):
        await check_candidates((base.join(path) for path in COMMON_FEED_PATHS), timeout=3)

    try:
        async with asyncio.timeout(22):
            # Check catalog matches first for a publisher homepage.
            if start.path in {"", "/"} and catalog_urls:
                await check_catalog_feeds()
                if found:
                    await check_common_paths(start)
                    return list(found.values())
            try:
                page = await download(start, None, {}, origin_lock)
            except (DownloadTooLarge, PublisherHTTPError) as error:
                if (is_feed_path(start) or
                    (isinstance(error, PublisherHTTPError) and error.status not in {401, 403, 404, 410})):
                    raise
                await check_catalog_feeds()
                await check_common_paths(start)
                if not found:
                    raise
                return list(found.values())

            checked.add(page.url)
            if not is_html(page):
                await add_result(page)
                return list(found.values())

            await check_candidates(advertised_urls(page))
            if not found:
                await check_catalog_feeds()
            if not found and page.url.path not in {"", "/"}:
                try:
                    homepage = await download(page.url.join("/"), None, {}, origin_lock)
                    if is_html(homepage):
                        await check_candidates(advertised_urls(homepage))
                except (FeedError, OriginBusy, httpx.HTTPError):
                    pass
            await check_common_paths(page.url)
    except TimeoutError:
        if not found:
            raise FeedError("The website took too long to respond.") from None
    return list(found.values())
