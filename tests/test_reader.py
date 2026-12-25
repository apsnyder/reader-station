from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from reader_station.db import engine
from reader_station.feed_models import FeedItem, FeedSource


def make_feed(client):
    url = f"https://example.test/feed/{uuid4()}"
    subscription = client.post("/api/subscriptions", json={"url": url}).raise_for_status().json()
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        source.title = "Reader test feed"
        now = datetime.now(UTC)
        for index, (body, original) in enumerate((
            ("A readable paragraph.\n\nAnother paragraph.", "https://example.test/article"),
            ("Short excerpt.", "https://example.test/headline"),
            ("", "https://example.test/publisher"),
            ("An excerpt without a publisher URL.", None),
        )):
            db.add(FeedItem(source_id=source.id, title=f"Article {index}", body=body,
                            external_id=str(index), original_url=original, author="", sort_at=now))
    items = client.get("/api/feed-items").raise_for_status().json()["items"]
    return subscription, {item["title"]: item for item in items}


def test_recent_views_are_bounded_distinct_and_independent_of_read_state(account_client):
    client = account_client
    subscription, _ = make_feed(client)
    make_feed(client)
    make_feed(client)
    items = client.get("/api/feed-items").raise_for_status().json()["items"]
    ids = [item["id"] for item in items]
    assert len(ids) == 12
    other = {"x-test-account": uuid4().hex}

    def recent(**params):
        page = client.get("/api/feed-items", params={"recent": True, **params}).raise_for_status().json()
        return [item["id"] for item in page["items"]]

    path = f"/api/feed-items/{ids[0]}"
    client.get(path).raise_for_status()
    client.put(path + "/read", json={"read": True}).raise_for_status()
    assert recent() == []
    assert client.put(path + "/viewed", headers=other).status_code == 404
    for item_id in ids:
        client.put(f"/api/feed-items/{item_id}/viewed").raise_for_status()
    assert recent() == ids[::-1][:10]
    assert recent(sort="oldest") == ids[2:]
    assert recent(limit=2, cursor=ids[-2]) == [ids[-3], ids[-4]]
    for _ in range(2):
        client.put(path + "/viewed").raise_for_status()
    assert recent() == [ids[0], *ids[::-1][:9]]
    assert recent(unread=True) == ids[::-1][:9]
    assert client.get("/api/feed-items?recent=true").json()["unread_count"] == 9
    client.put(path + "/read", json={"read": False}).raise_for_status()
    assert recent(unread=True) == recent()
    client.post("/api/subscriptions", headers=other, json={"url": subscription["url"]}).raise_for_status()
    assert client.get("/api/feed-items?recent=true", headers=other).json()["items"] == []
    client.delete(f"/api/subscriptions/{subscription['id']}").raise_for_status()
    client.post("/api/subscriptions", json={"url": subscription["url"]}).raise_for_status()
    assert not set(recent()).intersection(item["id"] for item in items if item["subscription_id"] == subscription["id"])


def test_reader_preferences_are_account_scoped(account_client):
    client = account_client
    path = "/api/reader/preferences"
    assert client.get(path).json() == {"theme": None, "font_size": 18}
    assert client.patch(path, json={"theme": "sepia"}).raise_for_status().json() == {"theme": "sepia", "font_size": 18}
    assert client.patch(path, json={"font_size": 26}).raise_for_status().json() == {"theme": "sepia", "font_size": 26}
    assert client.patch(path, json={"theme": "dark"}).raise_for_status().json() == {"theme": "dark", "font_size": 26}
    assert client.patch(path, json={"theme": "light"}).raise_for_status().json() == {"theme": "light", "font_size": 26}
    assert client.patch(path, json={"theme": "custom"}).status_code == 422
    assert client.patch(path, json={"font_size": 33}).status_code == 422
    other = {"x-test-account": uuid4().hex}
    assert client.get(path, headers=other).json() == {"theme": None, "font_size": 18}


def test_progress_updates_keep_read_state_and_reject_stale_writes(account_client):
    client = account_client
    subscription, items = make_feed(client)
    item_id = items["Article 0"]["id"]
    path = f"/api/feed-items/{item_id}"
    assert client.get(path + "/progress").json() is None
    first = {"anchor": "p-aac12e-0", "character_offset": 100, "fraction": 0.75, "revision": 0}
    assert client.put(path + "/progress", json=first).raise_for_status().json() == {**first, "revision": 1}
    assert client.get(path).json()["read"] is False
    assert client.put(path + "/progress", json={**first, "character_offset": 0}).status_code == 409
    assert client.get(path + "/progress").json()["character_offset"] == 100
    client.put(path + "/read", json={"read": True}).raise_for_status()
    assert client.get(path + "/progress").json()["fraction"] == 0.75
    backwards = {**first, "revision": 1, "character_offset": 20, "fraction": 0.2}
    assert client.put(path + "/progress", json=backwards).raise_for_status().json()["revision"] == 2
    assert client.get(path).json()["read"] is True
    other = {"x-test-account": uuid4().hex}
    assert client.get(path + "/progress", headers=other).status_code == 404
    assert client.put(path + "/progress", headers=other, json=first).status_code == 404
    client.post("/api/subscriptions", headers=other, json={"url": subscription["url"]}).raise_for_status()
    assert client.get(path + "/progress", headers=other).json() is None
    assert client.put(path + "/progress", headers=other, json=first).raise_for_status().json()["revision"] == 1
    assert client.get(path + "/progress").json()["revision"] == 2


def test_opening_preference_preserves_reader_access_and_reimport_settings(account_client):
    client = account_client
    subscription, initial = make_feed(client)
    path = f"/api/subscriptions/{subscription['id']}/opening"
    assert initial["Article 0"]["opens_original"] is False
    assert initial["Article 1"]["opens_original"] is False
    assert initial["Article 2"]["opens_original"] is True
    other = {"x-test-account": uuid4().hex}
    assert client.put(path, json={"open_original": True}, headers=other).status_code == 404
    assert client.put(path, json={"open_original": True}).raise_for_status().json()["open_original"] is True
    items = {item["title"]: item for item in client.get("/api/feed-items").json()["items"]}
    assert items["Article 1"]["opens_original"] is True
    assert items["Article 3"]["opens_original"] is False
    article = client.get(f"/api/feed-items/{items['Article 1']['id']}").raise_for_status().json()
    assert article["body"] == "Short excerpt."
    imported = client.post("/api/interchange/feeds/import", json={
        "folders": [], "entries": [{"url": subscription["url"], "title": "Reimported"}],
    }).raise_for_status().json()
    assert imported["duplicates"] == 1
    assert client.get("/api/subscriptions").json()[0]["open_original"] is True


def test_edit_feed_saves_opening_mode_and_organization_together(account_client):
    client = account_client
    subscription, _ = make_feed(client)
    folder = client.post("/api/organization/feeds/folders", json={"name": "Reading"}).raise_for_status().json()
    path = f"/api/organization/feeds/items/{subscription['id']}"
    update = {"folder_id": folder["id"], "title": "Edited feed", "opening_mode": "reader"}
    outsider = {"x-test-account": uuid4().hex}

    assert client.put(path, json=update, headers=outsider).status_code == 404
    assert client.put(path, json={**update, "folder_id": str(uuid4())}).status_code == 404
    before, = client.get("/api/subscriptions").raise_for_status().json()
    assert before["opening_mode"] == subscription["opening_mode"]
    client.put(path, json=update).raise_for_status()
    after, = client.get("/api/subscriptions").raise_for_status().json()
    assert (after["title"], after["folder_id"], after["opening_mode"]) == ("Edited feed", folder["id"], "reader")


def test_publisher_view_is_account_scoped_and_preserves_rss_content(account_client, monkeypatch):
    from reader_station import feed_jobs
    from reader_station.publisher import ExtractedPage, ReaderNode

    client = account_client
    subscription, items = make_feed(client)
    opening = f"/api/subscriptions/{subscription['id']}/opening"
    assert client.put(opening, json={"opening_mode": "reader"}).raise_for_status().json()["opening_mode"] == "reader"
    headline = client.get(f"/api/feed-items/{items['Article 2']['id']}").raise_for_status().json()
    assert headline["opening_mode"] == "reader" and not headline["opens_original"]
    article_id = items["Article 1"]["id"]
    path = f"/api/feed-items/{article_id}"
    publisher = path + "/publisher-view"
    assert client.post(publisher, headers={"x-test-account": uuid4().hex}).status_code == 404
    assert client.post(publisher).raise_for_status().json()["status"] == "pending"
    assert client.post(publisher).raise_for_status().json()["status"] == "pending"
    calls = []

    async def fetch(url, lock):
        calls.append(url)
        return ExtractedPage(body="Publisher text.", content=[ReaderNode(tag="h2", children=["Publisher text."])])

    monkeypatch.setattr(feed_jobs, "fetch_page", fetch)
    feed_jobs.extract_article.func(article_id)
    feed_jobs.extract_article.func(article_id)
    assert calls == ["https://example.test/headline"]
    result = client.post(publisher).raise_for_status().json()
    assert result["status"] == "ready" and result["body"] == "Publisher text."
    assert result["content"][0]["tag"] == "h2"
    assert client.get(path).raise_for_status().json()["body"] == "Short excerpt."
    assert client.get(path).raise_for_status().json()["read"] is False
    assert client.post(f"/api/feed-items/{items['Article 3']['id']}/publisher-view").json()["status"] == "unavailable"

    async def gated(url, lock):
        return None

    monkeypatch.setattr(feed_jobs, "fetch_page", gated)
    gated_id = items["Article 2"]["id"]
    gated_path = f"/api/feed-items/{gated_id}/publisher-view"
    assert client.post(gated_path).json()["status"] == "pending"
    feed_jobs.extract_article.func(gated_id)
    assert client.post(gated_path).json() == {"status": "unavailable", "body": None, "content": None}


def test_browser_session_mode_is_per_feed_and_keeps_previous_choices(account_client):
    client = account_client
    subscription, items = make_feed(client)
    path = f"/api/subscriptions/{subscription['id']}/opening"
    other = {"x-test-account": uuid4().hex}
    assert client.put(path, json={"opening_mode": "browser"}, headers=other).status_code == 404
    for mode in ("original", "browser", "rss", "reader", "browser"):
        result = client.put(path, json={"opening_mode": mode}).raise_for_status().json()
        assert result["opening_mode"] == mode
        assert result["open_original"] is (mode == "original")
    item = client.get(f"/api/feed-items/{items['Article 2']['id']}").raise_for_status().json()
    assert item["opening_mode"] == "browser"
    assert not item["opens_original"]
    imported = client.post("/api/interchange/feeds/import", json={
        "folders": [], "entries": [{"url": subscription["url"], "title": "Reimported"}],
    }).raise_for_status().json()
    assert imported["duplicates"] == 1
    assert client.get("/api/subscriptions").json()[0]["opening_mode"] == "browser"


def test_display_profiles_sync_by_account_and_device(account_client):
    client = account_client
    desktop = "/api/reader/display/desktop"
    mobile = "/api/reader/display/mobile"
    other = {"x-test-account": uuid4().hex}
    initial = {"theme": "dark", "density": "compact", "start_page": "feeds", "reader_layout": "column",
               "feed_list_percent": 42, "preview_lines": 0, "show_images": True, "show_unread_counts": False,
               "time_zone": "America/New_York",
               "hour_format": "24", "mark_as_read": "scroll"}
    assert client.get("/api/viewer").raise_for_status().json()["display"] == {}
    assert client.patch(desktop + "?initialize=true", json=initial).raise_for_status().json() == initial
    # A second browser upgrading with old local choices cannot replace the saved profile.
    assert client.patch(desktop + "?initialize=true", json={"theme": "light"}).json() == initial
    updated = {**initial, "show_images": False}
    for _ in range(2):
        assert client.patch(desktop, json={"show_images": False}).raise_for_status().json() == updated
    phone = {"theme": "light", "start_page": "read-later", "time_zone": "auto", "show_unread_counts": True,
             "reader_layout": "popup", "feed_list_percent": 32}
    assert client.patch(mobile, json=phone).raise_for_status().json() == phone
    assert client.get("/api/viewer", headers=other).json()["display"] == {}
    client.patch(mobile, headers=other, json={"theme": "dark"}).raise_for_status()
    assert client.get("/api/viewer").json()["display"] == {"desktop": updated, "mobile": phone}
    assert client.patch("/api/reader/display/tablet", json={}).status_code == 422
    for change in ({"theme": "sepia"}, {"density": None}, {"preview_lines": 6}, {"show_images": "yes"},
                   {"feed_list_percent": 31}, {"feed_list_percent": 53}, {"feed_list_percent": 43.5},
                   {"show_unread_counts": "no"}, {"time_zone": "Unknown/City"}, {"start_page": "/other"},
                   {"account": other["x-test-account"]}):
        assert client.patch(desktop, json=change).status_code == 422


def test_sidebar_widths_are_independent_and_resettable(account_client):
    client = account_client
    desktop = "/api/reader/display/desktop"
    widths = {"feeds_sidebar_width": 200, "bookmarks_sidebar_width": 310, "read_later_sidebar_width": 400}
    for key, width in widths.items():
        client.patch(desktop, json={key: width}).raise_for_status()
        for invalid in (199, 401, 250.5, "300"):
            assert client.patch(desktop, json={key: invalid}).status_code == 422
    mobile = {"feeds_sidebar_width": 275}
    client.patch("/api/reader/display/mobile", json=mobile).raise_for_status()
    assert client.get("/api/viewer").json()["display"] == {"desktop": widths, "mobile": mobile}
    assert client.get("/api/viewer", headers={"x-test-account": uuid4().hex}).json()["display"] == {}
    reset = {"bookmarks_sidebar_width": None}
    assert client.patch(desktop, json=reset).raise_for_status().json() == {**widths, **reset}


@pytest.mark.parametrize(("kind", "key"), [
    ("feeds", "expanded_feed_folders"),
    ("bookmarks", "collapsed_bookmark_folders"),
    ("read-later", "collapsed_read_later_folders"),
])
def test_sidebar_folders_are_scoped_to_account_section_and_profile(account_client, kind, key):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    folders = f"/api/organization/{kind}/folders"
    parent = client.post(folders, json={"name": "Science"}).raise_for_status().json()["id"]
    child = client.post(folders, json={"name": "Space", "parent_id": parent}).raise_for_status().json()["id"]
    foreign = client.post(folders, headers=other, json={"name": "News"}).raise_for_status().json()["id"]
    other_kind = "bookmarks" if kind == "feeds" else "feeds"
    wrong_section = client.post(f"/api/organization/{other_kind}/folders", json={"name": "Work"}).raise_for_status().json()["id"]
    desktop = "/api/reader/display/desktop"
    client.patch(desktop, json={"theme": "dark"}).raise_for_status()
    changes = {key: [parent, child, parent, foreign, wrong_section, str(uuid4())]}
    expected = {"theme": "dark", key: [parent, child]}
    for _ in range(2):
        assert client.patch(desktop, json=changes).raise_for_status().json() == expected
    mobile = {key: [parent]}
    client.patch("/api/reader/display/mobile", json=mobile).raise_for_status()
    assert client.get("/api/viewer").json()["display"] == {"desktop": expected, "mobile": mobile}
    assert client.get("/api/viewer", headers=other).json()["display"] == {}
    assert client.patch(desktop, json={key: ["invalid"]}).status_code == 422
    client.patch(desktop, json={key: []}).raise_for_status()
    assert client.get("/api/viewer").json()["display"]["desktop"] == {"theme": "dark", key: []}


def test_reader_appearance_is_independent_of_display_and_device(account_client):
    client = account_client
    path = "/api/reader/preferences"
    client.patch(path, json={"font_size": 26}).raise_for_status()
    client.patch("/api/reader/display/mobile", json={"theme": "dark"}).raise_for_status()
    mobile = path + "?device=mobile"
    client.patch(mobile, json={"theme": "sepia"}).raise_for_status()
    assert client.get(mobile).json() == {"theme": "sepia", "font_size": 18}
    assert client.get(path + "?device=desktop").json() == {"theme": None, "font_size": 26}
    assert client.get("/api/viewer").json()["display"]["mobile"] == {"theme": "dark"}
