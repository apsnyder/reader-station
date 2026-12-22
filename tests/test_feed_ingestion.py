from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from reader_station import feed_jobs
from reader_station.db import engine
from reader_station.feed_fetch import Download, FeedError, parse
from reader_station.feed_models import FeedItem, FeedSource, Subscription

RSS = """<rss version="2.0"><channel><title>Test RSS</title><link>https://example.test</link>
<description>Test feed</description>
<item><guid isPermaLink="false">test:1</guid><link>https://example.test/?key=1&amp;key=2</link>
<title>First article</title><description>First excerpt</description>
<enclosure url="https://example.com/article.jpg" type="image/jpeg" length="100"/></item>
{additional}
</channel></rss>"""


def test_subscription_updates_deduplicate_and_keep_account_state(account_client, monkeypatch):
    client = account_client
    url = f"https://example.test/{uuid4()}.rss"
    phase = "initial"
    seen = []

    async def fake_fetch(requested, poll_url, cached_url, validators, origin_lock):
        seen.append((cached_url, validators))
        if phase == "failure":
            raise FeedError("Temporary publisher failure.")
        if phase == "unchanged":
            return Download(httpx.URL(url), 304, httpx.Headers(), b""), None, None
        extra = ""
        if phase == "update":
            extra = "<item><guid isPermaLink='false'>test:2</guid><title>Second article</title></item>"
        downloaded = Download(httpx.URL(requested), 200, httpx.Headers({"etag": f'"{phase}"'}),
                              RSS.format(additional=extra).encode())
        return downloaded, parse(downloaded), None

    monkeypatch.setattr(feed_jobs, "fetch", fake_fetch)
    initial = client.post("/api/subscriptions", json={"url": url})
    assert initial.status_code == 201
    subscription_id = initial.json()["id"]
    assert client.post("/api/subscriptions", json={"url": url + "#duplicate"}).status_code == 200

    with Session(engine()) as db:
        source_id = db.scalar(select(FeedSource.id).where(FeedSource.requested_url == url))
        arguments = db.execute(text("SELECT args FROM procrastinate_jobs WHERE args->>'source_id' = :id"),
                               {"id": str(source_id)}).scalars().all()
        assert len(arguments) == 1
    feed_jobs.poll_feed.func(**arguments[0])
    first = client.get("/api/feed-items").json()
    snapshot = first["snapshot"]
    article = first["items"][0]
    item_id = article["id"]
    assert article["original_url"] == "https://example.test/?key=1&key=2"
    assert article["thumbnail_url"] == "https://example.com/article.jpg"
    assert client.get(f"/api/feed-items/{item_id}").json()["images"] == [
        {"url": article["thumbnail_url"], "alt": "", "after_paragraph": 0},
    ]
    assert client.put(f"/api/feed-items/{item_id}/read", json={"read": True}).status_code == 204
    assert client.post(f"/api/subscriptions/{subscription_id}/refresh").status_code == 429

    outsider = {"x-test-account": uuid4().hex}
    assert client.get(f"/api/feed-items/{item_id}", headers=outsider).status_code == 404
    assert client.put(f"/api/feed-items/{item_id}/read", headers=outsider, json={"read": True}).status_code == 404
    assert client.post(f"/api/subscriptions/{subscription_id}/refresh", headers=outsider).status_code == 404

    def due():
        with Session(engine()) as db, db.begin():
            db.get(FeedSource, source_id).next_poll_at = datetime.now(UTC) - timedelta(seconds=1)

    for phase in ("failure", "update", "unchanged"):
        due()
        feed_jobs.poll_feed.func(str(source_id))
        row = client.get("/api/subscriptions").json()[0]
        assert bool(row["error"]) is (phase == "failure")
    assert seen[1:] == [(url, {"If-None-Match": '"initial"'}),
                        (url, {"If-None-Match": '"initial"'}),
                        (url, {"If-None-Match": '"update"'})]
    assert client.get("/api/feed-items/new-count", params={"after": snapshot}).json() == {"count": 1}
    old_page = client.get("/api/feed-items", params={"snapshot": snapshot}).json()["items"]
    assert [entry["id"] for entry in old_page] == [item_id]
    assert old_page[0]["read"]
    newest = client.get("/api/feed-items", params={"unread": True}).json()["items"]
    assert [entry["title"] for entry in newest] == ["Second article"]
    assert client.delete(f"/api/subscriptions/{subscription_id}").status_code == 204
    assert client.get(f"/api/feed-items/{item_id}").status_code == 404
    with Session(engine()) as db:
        assert db.scalar(select(func.count()).select_from(FeedItem).where(FeedItem.source_id == source_id)) == 2


def test_feed_sort_and_unread_with_a_stable_cursor(account_client):
    client = account_client
    subscription = client.post("/api/subscriptions", json={"url": f"https://example.test/{uuid4()}.rss"}).json()
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == subscription["url"]))
        source.title = "Sort fixture"
        now = datetime.now(UTC) - timedelta(minutes=1)
        # Equal timestamps exercise the ID tie breaker in both directions.
        for index in range(4):
            db.add(FeedItem(source_id=source.id, external_id=str(index), title=f"Article {index}", body="", author="",
                            sort_at=now + timedelta(seconds=index // 2), received_at=now))
    newest = client.get("/api/feed-items").json()
    assert [item["title"] for item in newest["items"]][:2] in [
        ["Article 2", "Article 3"], ["Article 3", "Article 2"],
    ]
    options = {"limit": 2, "sort": "oldest"}
    oldest = client.get("/api/feed-items", params=options).json()
    rest = client.get("/api/feed-items", params={
        **options, "snapshot": oldest["snapshot"], "cursor": oldest["next_cursor"],
    }).json()
    assert rest["next_cursor"] is None
    ascending = oldest["items"] + rest["items"]
    assert [item["id"] for item in ascending] == [item["id"] for item in reversed(newest["items"])]
    read_id = ascending[0]["id"]
    assert client.put(f"/api/feed-items/{read_id}/read", json={"read": True}).status_code == 204
    unread = client.get("/api/feed-items", params={"sort": "oldest", "unread": True}).json()["items"]
    assert [item["id"] for item in unread] == [item["id"] for item in ascending[1:]]
    after = (now - timedelta(seconds=1)).isoformat()
    assert client.get("/api/feed-items/new-count", params={"after": after}).json()["count"] == 4
    assert client.get("/api/feed-items/new-count", params={"after": after, "unread": True}).json()["count"] == 3


def test_publication_day_filters_pages_and_new_counts_in_display_zone(account_client):
    client = account_client
    # A 23-hour day in New York. All entries were received together, including the undated one.
    start = datetime(2025, 3, 9, 5, tzinfo=UTC)
    end = start + timedelta(hours=23)
    tick = timedelta(microseconds=1)
    received = datetime.now(UTC) - timedelta(minutes=1)
    tags = [client.post("/api/organization/feeds/tags", json={"name": name}).json()["id"]
            for name in ("Science", "News")]
    url = f"https://example.test/{uuid4()}.rss"
    client.post("/api/subscriptions", json={"url": url, "organization": {"tag_ids": tags}}).raise_for_status()
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        source.title = "Publication fixture"
        for index, published in enumerate([start - tick, start, end - tick, end, None]):
            db.add(FeedItem(source_id=source.id, external_id=str(index), title=f"Article {index}", body="", author="",
                            sort_at=received, received_at=received, published_at=published))

    options = {"published_on": "2025-03-09", "time_zone": "America/New_York", "tag_id": tags, "limit": 1}
    first = client.get("/api/feed-items", params=options).raise_for_status().json()
    second = client.get("/api/feed-items", params={
        **options, "cursor": first["next_cursor"], "snapshot": first["snapshot"],
    }).raise_for_status().json()
    assert second["next_cursor"] is None
    assert {item["title"] for item in first["items"] + second["items"]} == {"Article 1", "Article 2"}
    count = {**options, "after": (received - tick).isoformat()}
    assert client.get("/api/feed-items/new-count", params=count).json() == {"count": 2}
    assert client.get("/api/feed-items/new-count", params=count, headers={"x-test-account": uuid4().hex}).json() == {"count": 0}
    assert client.get("/api/feed-items", params={**options, "time_zone": "Unknown/Zone"}).status_code == 422


def test_refresh_all_queues_only_eligible_account_feeds(account_client):
    client = account_client
    account = client.headers["x-test-account"]
    now = datetime.now(UTC)
    later = now + timedelta(hours=1)
    source_ids = {}
    with Session(engine()) as db, db.begin():
        for label, owner, kind, last_checked in [
            ("rss", account, "rss", None),
            ("atom", account, "atom", now - timedelta(minutes=5)),
            ("recent", account, "rss", now),
            ("virtual", account, "virtual", None),
            ("other", uuid4().hex, "rss", None),
        ]:
            source = FeedSource(requested_url=f"https://example.test/{uuid4()}", kind=kind,
                                is_virtual=kind == "virtual", next_poll_at=later, last_attempt_at=last_checked)
            db.add(source)
            db.flush()
            source_ids[label] = source.id
            db.add(Subscription(account=owner, source_id=source.id))
    response = client.post("/api/subscriptions/refresh")
    assert response.status_code == 202
    assert response.json() == {"queued": 2}
    assert client.post("/api/subscriptions/refresh").json() == {"queued": 0}
    with Session(engine()) as db:
        for label, source_id in source_ids.items():
            count = db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE args->>'source_id' = :id"),
                              {"id": str(source_id)})
            should_queue = label in {"rss", "atom"}
            assert count == int(should_queue)
            assert (db.get(FeedSource, source_id).next_poll_at < later) == should_queue
