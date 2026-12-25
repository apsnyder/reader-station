from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from reader_station.db import engine
from reader_station.feed_models import FeedItem, FeedSource
from tests.test_reader import make_feed

MARK = "/api/feed-items/mark-all-read"


def test_article_search_scopes_pages_counts_and_mark_all(account_client):
    client = account_client
    subscription, items = make_feed(client)
    url = "/api/feed-items"
    filters = {"subscription_id": subscription["id"], "q": " ExCerpT "}
    first = client.get(url, params={**filters, "limit": 1}).raise_for_status().json()
    assert first["unread_count"] == 2
    second = client.get(url, params={**filters, "snapshot": first["snapshot"],
                                     "cursor": first["next_cursor"]}).raise_for_status().json()
    assert {row["title"] for row in first["items"] + second["items"]} == {"Article 1", "Article 3"}
    assert client.get(url, params={"q": "article 0"}).json()["unread_count"] == 1
    assert client.get(url, params={"q": "reader test"}).json()["unread_count"] == 4
    assert client.get(url, params={"q": "%"}).json()["items"] == []
    assert client.get(url, params={"q": "excerpt"}, headers={"x-test-account": uuid4().hex}).json()["items"] == []
    assert client.get(url, params={"q": "a" * 201}).status_code == 422

    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedItem.source_id).where(FeedItem.id == items["Article 0"]["id"]))
        for i, author in enumerate(("Excerpt editor", "Someone else")):
            db.add(FeedItem(source_id=source, external_id=f"new-{i}", title="New", author=author,
                            body="", sort_at=datetime.now(UTC)))
    incoming = client.get(f"{url}/new-count", params={**filters, "after": first["snapshot"]})
    assert incoming.raise_for_status().json()["count"] == 1
    batch = client.put(MARK, params={**filters, "snapshot": first["snapshot"], "confirmed_count": 2})
    assert batch.raise_for_status().json()["count"] == 2
    assert client.get(url, params=filters).json()["unread_count"] == 1
    assert client.get(url).json()["unread_count"] == 4
    client.delete(f"{url}/read-batches/{batch.json()['batch_id']}").raise_for_status()
    assert client.get(url, params=filters).json()["unread_count"] == 3


def test_mark_all_matches_filtered_snapshot_across_pages(account_client):
    client = account_client
    org = "/api/organization/feeds"
    root = client.post(f"{org}/folders", json={"name": "Science"}).json()["id"]
    child = client.post(f"{org}/folders", json={"name": "Space", "parent_id": root}).json()["id"]
    tags = [client.post(f"{org}/tags", json={"name": name}).json()["id"] for name in ("Daily", "News")]
    start = datetime(2025, 3, 9, 5, tzinfo=UTC)
    for folder, labels in [(child, tags), (child, tags[:1]), (None, tags)]:
        url = f"https://example.test/{uuid4()}.rss"
        client.post("/api/subscriptions", json={
            "url": url, "organization": {"folder_id": folder, "tag_ids": labels},
        }).raise_for_status()
        with Session(engine()) as db, db.begin():
            source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
            source.title = "Science news"
            # The local publication day ends at 04:00 UTC after the spring clock change.
            for i in range(24):
                date = start + timedelta(hours=i)
                db.add(FeedItem(source_id=source.id, external_id=str(i), title=str(i), author="", body="",
                                sort_at=date, published_at=date))

    filters = {"folder_id": root, "tag_id": tags, "published_on": "2025-03-09", "time_zone": "America/New_York"}
    page = client.get("/api/feed-items", params={**filters, "limit": 2, "unread": True}).raise_for_status().json()
    assert page["unread_count"] == 23 and len(page["items"]) == 2
    with Session(engine()) as db, db.begin():
        source_id = db.scalar(select(FeedItem.source_id).where(FeedItem.id == page["items"][0]["id"]))
        db.add(FeedItem(source_id=source_id, external_id="later", title="Later", author="", body="",
                        sort_at=start, published_at=start))

    params = {**filters, "snapshot": page["snapshot"], "confirmed_count": 23}
    assert client.put(MARK, params={**params, "confirmed_count": 22}).status_code == 409
    assert client.get("/api/feed-items", params=filters).json()["unread_count"] == 24
    assert client.put(MARK, params=params).raise_for_status().json()["count"] == 23
    assert client.put(MARK, params=params).raise_for_status().json()["count"] == 0
    assert client.get("/api/feed-items").json()["unread_count"] == 50
    remaining = client.get("/api/feed-items", params={**filters, "unread": True}).json()
    assert [row["title"] for row in remaining["items"]] == ["Later"]


def test_mark_all_respects_history_accounts_and_undo(account_client):
    client = account_client
    subscription, items = make_feed(client)
    other = {"x-test-account": uuid4().hex}
    client.post("/api/subscriptions", headers=other, json={"url": subscription["url"]}).raise_for_status()
    paths = [f"/api/feed-items/{item['id']}" for item in items.values()]
    for path in paths[:3]:
        client.put(path + "/viewed").raise_for_status()
    client.put(paths[0] + "/read", json={"read": True}).raise_for_status()
    page = client.get("/api/feed-items?recent=true").json()
    params = {"snapshot": page["snapshot"], "confirmed_count": 2, "recent": True}
    assert client.put(MARK, params={"confirmed_count": 2}).status_code == 422
    assert client.put(MARK, params={**params, "snapshot": "invalid"}).status_code == 422
    assert client.put(MARK, params={**params, "recent": False, "subscription_id": subscription["id"]},
                      headers=other).raise_for_status().json()["count"] == 0
    batch = client.put(MARK, params=params).raise_for_status().json()
    assert batch["count"] == 2
    undo = f"/api/feed-items/read-batches/{batch['batch_id']}"
    client.delete(undo, headers=other).raise_for_status()
    assert client.get("/api/feed-items", headers=other).json()["unread_count"] == 4
    assert client.get("/api/feed-items").json()["unread_count"] == 1
    assert client.get("/api/feed-items?recent=true").json()["unread_count"] == 0

    # An explicit later change must survive Undo, as must the original read.
    for status in [False, True]:
        client.put(paths[1] + "/read", json={"read": status}).raise_for_status()
    for _ in range(2):
        client.delete(undo).raise_for_status()
    assert [client.get(path).json()["read"] for path in paths] == [True, True, False, False]


def test_age_menu_uses_display_midnight_and_strict_rolling_cutoffs(account_client, monkeypatch):
    from reader_station import feeds

    client = account_client
    # New York's spring clock change falls between local midnight and this instant.
    now = datetime(2025, 3, 10, 1, 30, tzinfo=UTC)
    midnight = datetime(2025, 3, 9, 5, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(feeds, "datetime", Clock)
    url = f"https://example.test/{uuid4()}.rss"
    subscription = client.post("/api/subscriptions", json={"url": url}).raise_for_status().json()
    times = [midnight, now - timedelta(days=7), now - timedelta(days=30)]
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        source.title = "Cutoffs"
        for i, cutoff in enumerate(times):
            for offset in (0, 1):
                timestamp = cutoff - timedelta(microseconds=offset)
                key = f"{i}-{offset}"
                db.add(FeedItem(source_id=source.id, external_id=key, title=key, body="", author="",
                                sort_at=timestamp, received_at=timestamp, published_at=timestamp if i != 2 else None))

    page = client.get("/api/feed-items").raise_for_status().json()
    params = {"snapshot": page["snapshot"], "confirmed_count": 6, "time_zone": "America/New_York",
              "subscription_id": subscription["id"]}
    assert client.put(MARK, params={**params, "older_than": "yesterday"}).status_code == 422
    assert client.put(MARK, params={**params, "older_than": "today", "time_zone": "Invalid/Zone"}).status_code == 422
    for age, expected in [("today", 5), ("week", 3), ("30-days", 1)]:
        batch = client.put(MARK, params={**params, "older_than": age}).raise_for_status().json()
        assert batch["count"] == expected
        assert client.get("/api/feed-items").json()["unread_count"] == 6 - expected
        client.delete(f"/api/feed-items/read-batches/{batch['batch_id']}").raise_for_status()
    # Combine the age cutoff with a publication day instead of replacing that filter.
    result = client.put(MARK, params={**params, "older_than": "today", "published_on": "2025-03-09"})
    assert result.raise_for_status().json()["count"] == 0
    assert client.get("/api/feed-items").json()["unread_count"] == 6
