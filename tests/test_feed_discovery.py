import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from reader_station import feed_discovery, feed_jobs
from reader_station.db import engine
from reader_station.feed_fetch import Download, DownloadTooLarge, FeedError, PublisherHTTPError
from reader_station.feed_models import FeedDiscovery, FeedSource

RSS = b'<rss version="2.0"><channel><title>Example RSS</title></channel></rss>'
ATOM = b'<feed xmlns="http://www.w3.org/2005/Atom"><title>Example Atom</title></feed>'


@asynccontextmanager
async def origin_lock(_host):
    yield


def test_website_discovery_checks_each_candidate_and_deduplicates_redirects(monkeypatch):
    async def download(url, *args):
        if url.path == "/topics":
            markup = b"""<!doctype html><link rel="alternate" type="application/rss+xml" href="/feed"/>
                <link rel="alternate" type="application/atom+xml" href="https://feeds.example.org/atom"/>
                <link rel="alternate" type="application/rss+xml" href="/feed-copy"/>
                <link rel="alternate" type="application/rss+xml" href="/broken"/>
                <link rel="alternate" type="application/rss+xml" href="http://example.org/insecure"/>"""
            return Download(url, 200, httpx.Headers({"content-type": "text/html"}), markup)
        if url.path in {"/feed", "/feed-copy"}:
            return Download(httpx.URL("https://example.org/feed"), 200, httpx.Headers(), RSS)
        if url.host == "feeds.example.org" and url.path == "/atom":
            return Download(url, 200, httpx.Headers(), ATOM)
        if url.path == "/atom.xml":
            return Download(url, 200, httpx.Headers(), ATOM)
        if url.path in {"/broken", *feed_discovery.COMMON_FEED_PATHS}:
            raise FeedError("HTTP 404")
        raise AssertionError(f"Unexpected candidate {url}")

    monkeypatch.setattr(feed_discovery, "download", download)
    assert asyncio.run(feed_discovery.discover_feed_urls("https://example.org/topics", origin_lock)) == [
        {"url": "https://example.org/feed", "title": "Example RSS", "kind": "rss"},
        {"url": "https://feeds.example.org/atom", "title": "Example Atom", "kind": "atom"},
        {"url": "https://example.org/atom.xml", "title": "Example Atom", "kind": "atom"},
    ]
    assert asyncio.run(feed_discovery.discover_feed_urls("https://feeds.example.org/atom", origin_lock)) == [
        {"url": "https://feeds.example.org/atom", "title": "Example Atom", "kind": "atom"},
    ]


@pytest.mark.parametrize(("homepage", "feed"), [
    ("https://bloomberg.com/", "https://www.bloomberg.com/feeds/news.rss"),
    ("https://www.wsj.com/", "https://feeds.content.dowjones.io/public/rss/RSSWorldNews"),
])
def test_catalog_publishers_discover_public_feeds_without_loading_homepage(monkeypatch, homepage, feed):
    async def download(url, *args):
        assert str(url) != homepage
        if str(url) == feed:
            return Download(url, 200, httpx.Headers(), RSS)
        raise PublisherHTTPError(404)

    monkeypatch.setattr(feed_discovery, "download", download)
    assert asyncio.run(feed_discovery.discover_feed_urls(homepage, origin_lock, [feed])) == [
        {"url": feed, "title": "Example RSS", "kind": "rss"},
    ]


@pytest.mark.parametrize("error", [PublisherHTTPError(401), DownloadTooLarge()])
def test_homepage_failure_does_not_prevent_discovering_a_public_feed(monkeypatch, error):
    async def download(url, *args):
        if url.path == "/":
            raise error
        if url.path == "/rss.xml":
            return Download(url, 200, httpx.Headers(), RSS)
        raise PublisherHTTPError(404)

    monkeypatch.setattr(feed_discovery, "download", download)
    assert asyncio.run(feed_discovery.discover_feed_urls("https://example.org/", origin_lock)) == [
        {"url": "https://example.org/rss.xml", "title": "Example RSS", "kind": "rss"},
    ]


def test_discovery_queues_one_worker_and_reports_existing_subscription(account_client, monkeypatch):
    client = account_client
    account = client.headers["x-test-account"]
    query = {"url": f"https://example.invalid/{uuid4()}"}
    url = query["url"] + "/feed"
    calls = []

    async def discover(value, _lock, _candidates):
        calls.append(value)
        return [{"url": url, "title": "Example RSS", "kind": "rss"}]

    monkeypatch.setattr(feed_jobs, "discover_feed_urls", discover)
    path = "/api/subscriptions/discover"
    assert client.post(path, json={"url": "http://127.0.0.1/feed"}).status_code == 422
    assert client.post(path, json=query).raise_for_status().json()["pending"]
    assert client.post(path, json=query).raise_for_status().json()["pending"]
    with Session(engine()) as db:
        row = db.scalar(select(FeedDiscovery).where(FeedDiscovery.account == account))
        assert db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE args->>'discovery_id' = :id"),
                         {"id": str(row.id)}) == 1
    feed_jobs.discover_feeds.func(str(row.id))
    feed_jobs.discover_feeds.func(str(row.id))
    result = client.post(path, json=query).raise_for_status().json()
    assert result == {"pending": False, "feeds": [{"url": url, "title": "Example RSS", "kind": "rss",
                                                   "subscription_id": None}], "error": None}
    assert calls == [query["url"]]
    assert client.post(path, headers={"x-test-account": uuid4().hex}, json=query).json()["pending"]

    subscription = client.post("/api/subscriptions", json=query).raise_for_status().json()
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == query["url"]))
        source.feed_url = url
    assert client.post(path, json=query).json()["feeds"][0]["subscription_id"] == subscription["id"]
    assert client.post("/api/subscriptions", json={"url": url}).status_code == 200


def test_favicon_discovery_uses_only_origin_and_prefers_small_https_icons(monkeypatch):
    async def homepage(url, cached, validators, lock, **kwargs):
        assert str(url) == "https://example.com/"
        assert not cached and not validators
        markup = b"""<link rel="apple-touch-icon" href="/large.png">
          <link rel="icon" href="https://127.0.0.1/private" sizes="32x32">
          <link rel="icon" href="http://example.com/insecure.png" sizes="32x32">
          <link rel="icon" href="/alternate.png" sizes="192x192">
          <link rel="shortcut icon" href="/small.png" sizes="32x32">"""
        return Download(httpx.URL("https://www.example.com/"), 200, httpx.Headers({"content-type": "text/html"}), markup)

    monkeypatch.setattr(feed_discovery, "download", homepage)
    url = httpx.URL("https://example.com/subscription/feed.xml?key=sample")
    assert asyncio.run(feed_discovery.discover_favicon(url, origin_lock)) == "https://www.example.com/small.png"


def test_missing_favicon_is_optional(monkeypatch):
    async def unavailable(*args, **kwargs):
        raise PublisherHTTPError(403)

    monkeypatch.setattr(feed_discovery, "download", unavailable)
    url = httpx.URL("https://example.com/feed.xml")
    assert asyncio.run(feed_discovery.discover_favicon(url, origin_lock)) == "https://example.com/favicon.ico"
    assert asyncio.run(feed_discovery.discover_favicon(httpx.URL("http://example.com/feed"), origin_lock)) is None
