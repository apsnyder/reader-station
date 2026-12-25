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
<image><url>https://example.com/site.png</url><width>32</width><height>32</height></image>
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
    info_url = f"/api/subscriptions/{subscription_id}/info"
    pending = client.get(info_url).raise_for_status().json()
    assert pending["created_at"] and pending["last_success_at"] is None and pending["last_article_at"] is None
    assert client.post("/api/subscriptions", json={"url": url + "#duplicate"}).status_code == 200

    with Session(engine()) as db:
        source_id = db.scalar(select(FeedSource.id).where(FeedSource.requested_url == url))
        arguments = db.execute(text("SELECT args FROM procrastinate_jobs WHERE args->>'source_id' = :id"),
                               {"id": str(source_id)}).scalars().all()
        assert len(arguments) == 1

    def due():
        with Session(engine()) as db, db.begin():
            db.get(FeedSource, source_id).next_poll_at = datetime.now(UTC) - timedelta(seconds=1)

    # The worker and PostgreSQL may run on hosts with slightly different clocks.
    due()
    feed_jobs.poll_feed.func(**arguments[0])
    first = client.get("/api/feed-items").json()
    snapshot = first["snapshot"]
    article = first["items"][0]
    info = client.get(info_url).raise_for_status().json()
    assert info["created_at"] == pending["created_at"]
    assert info["last_success_at"] == info["last_article_at"] == article["received_at"]
    item_id = article["id"]
    assert article["original_url"] == "https://example.test/?key=1&key=2"
    assert article["thumbnail_url"] == "https://example.com/article.jpg"
    assert client.get(f"/api/feed-items/{item_id}").json()["images"] == [
        {"url": article["thumbnail_url"], "alt": "", "after_paragraph": 0},
    ]
    assert client.put(f"/api/feed-items/{item_id}/read", json={"read": True}).status_code == 204
    assert client.post(f"/api/subscriptions/{subscription_id}/refresh").status_code == 429

    outsider = {"x-test-account": uuid4().hex}
    assert client.get(info_url, headers=outsider).status_code == 404
    assert client.get(f"/api/feed-items/{item_id}", headers=outsider).status_code == 404
    assert client.put(f"/api/feed-items/{item_id}/read", headers=outsider, json={"read": True}).status_code == 404
    assert client.post(f"/api/subscriptions/{subscription_id}/refresh", headers=outsider).status_code == 404

    for phase in ("failure", "update", "unchanged"):
        due()
        feed_jobs.poll_feed.func(str(source_id))
        row = client.get("/api/subscriptions").json()[0]
        current = client.get(info_url).raise_for_status().json()
        assert current["last_success_at"] == row["last_success_at"]
        assert current["error"] == row["error"]
        if phase == "failure":
            assert current["last_success_at"] == info["last_success_at"]
        elif phase == "update":
            last_article_at = current["last_article_at"]
            assert last_article_at != info["last_article_at"]
        else:
            assert current["last_article_at"] == last_article_at
        assert bool(row["error"]) is (phase == "failure")
        assert row["favicon_url"] == "https://example.com/site.png"
    assert seen[1:] == [(url, {"If-None-Match": '"initial"'}),
                        (url, {"If-None-Match": '"initial"'}),
                        (url, {"If-None-Match": '"update"'})]
    assert client.get("/api/feed-items/new-count", params={"after": snapshot}).json() == {"count": 1}
    old = client.get("/api/feed-items", params={"snapshot": snapshot}).json()
    assert old["unread_count"] == 0
    old_page = old["items"]
    assert [entry["id"] for entry in old_page] == [item_id]
    assert old_page[0]["read"]
    newest = client.get("/api/feed-items", params={"unread": True}).json()["items"]
    assert [entry["title"] for entry in newest] == ["Second article"]
    assert client.delete(f"/api/subscriptions/{subscription_id}").status_code == 204
    assert client.get(info_url).status_code == 404
    assert client.get(f"/api/feed-items/{item_id}").status_code == 404
    with Session(engine()) as db:
        assert db.scalar(select(func.count()).select_from(FeedItem).where(FeedItem.source_id == source_id)) == 2


def test_subscription_info_uses_visible_article_dates(account_client):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    url = f"https://example.test/{uuid4()}.rss"
    first = client.post("/api/subscriptions", json={"url": url}).raise_for_status().json()["id"]
    second = client.post("/api/subscriptions", headers=other, json={"url": url}).raise_for_status().json()["id"]
    now = datetime.now(UTC)
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        for owner, age in [("", 1), (client.headers["x-test-account"], 3)]:
            date = now - timedelta(days=age)
            db.add(FeedItem(source_id=source.id, external_id="article", restore_account=owner, author="",
                            title="Article", body="", published_at=date, sort_at=date, received_at=now))

    for subscription_id, headers, age in [(first, {}, 3), (second, other, 1)]:
        info = client.get(f"/api/subscriptions/{subscription_id}/info", headers=headers).raise_for_status().json()
        assert datetime.fromisoformat(info["last_article_at"]) == now - timedelta(days=age)


def test_sidebar_unread_counts_match_nested_timelines_and_private_restores(account_client):
    client = account_client
    account = client.headers["x-test-account"]
    other = {"x-test-account": uuid4().hex}
    path = "/api/subscriptions/unread-counts"

    def folder(name, parent=None):
        return client.post("/api/organization/feeds/folders",
                           json={"name": name, "parent_id": parent}).raise_for_status().json()["id"]

    root = folder("Science")
    branch = folder("Astronomy", root)
    leaf = folder("Planets", branch)
    empty = folder("Empty")
    url = f"https://example.test/{uuid4()}.rss"
    shared = client.post("/api/subscriptions", headers=other, json={"url": url}).raise_for_status().json()["id"]
    now = datetime.now(UTC)
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        source.title = "Shared feed"
        second = FeedSource(requested_url=f"https://example.test/{uuid4()}.rss", title="Nested feed")
        db.add(second)
        db.flush()
        # Legacy copies of the same subscription can appear in two branches of a timeline.
        placements = [Subscription(account=account, source_id=feed.id, folder_id=parent)
                      for feed, parent in [(source, root), (source, leaf), (second, branch)]]
        db.add_all(placements)
        db.flush()
        first, duplicate, nested = [str(row.id) for row in placements]
        for feed, external, owner in [(source, "a", ""), (source, "a", account), (source, "b", account),
                                      (second, "c", "")]:
            db.add(FeedItem(source_id=feed.id, external_id=external, restore_account=owner,
                            title=external, author="", body="", sort_at=now))

    def check(remaining):
        counts = client.get(path).raise_for_status().json()
        assert counts["subscriptions"] == {first: remaining, duplicate: remaining, nested: 1}
        assert counts["folders"] == {root: remaining + 1, branch: remaining + 1, leaf: remaining, empty: 0}
        for folder_id, expected in counts["folders"].items():
            page = client.get("/api/feed-items", params={"folder_id": folder_id, "unread": True}).json()
            assert page["unread_count"] == len(page["items"]) == expected
        assert client.get(path, headers=other).json() == {"subscriptions": {shared: 1}, "folders": {}}

    check(2)
    page = client.get("/api/feed-items", params={"subscription_id": first, "limit": 1}).json()
    assert page["unread_count"] == 2
    read_path = f"/api/feed-items/{page['items'][0]['id']}/read"
    for _ in range(2):
        client.put(read_path, json={"read": True}).raise_for_status()
    check(1)
    client.put(read_path, json={"read": False}).raise_for_status()
    check(2)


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
    assert oldest["unread_count"] == 4 and rest["unread_count"] is None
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
    assert first["unread_count"] == 2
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
