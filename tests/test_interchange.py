from datetime import UTC, datetime, timedelta
from uuid import uuid4
from xml.etree import ElementTree

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from reader_station.db import engine
from reader_station.feed_models import FeedItem, FeedSource


@pytest.mark.parametrize("kind", ["bookmarks", "feeds"])
def test_import_preview_preserves_existing_items_and_folders(account_client, kind):
    client = account_client
    base = f"/api/interchange/{kind}"
    listing = "/api/bookmarks" if kind == "bookmarks" else "/api/subscriptions"
    url = f"https://example.org/{uuid4()}?a=1&b=2"
    data = {
        "folders": [{"name": "Café"}, {"name": "A & B", "parent": 0}, {"name": "Empty", "parent": 0}],
        "entries": [{"title": 'One & "two"', "url": url, "folder": 1},
                    {"title": "Alternate placement", "url": url, "folder": 0},
                    {"title": "Invalid", "url": "javascript:void(0)"}],
    }
    result = client.post(f"{base}/preview", json=data).raise_for_status().json()
    expected = (1, 3, 1, 1)
    assert (result["added"], result["folders_created"], result["duplicates"], result["invalid"]) == expected
    assert client.get(listing).json() == []
    assert client.get(f"/api/organization/{kind}").json()["folders"] == []

    commit = client.post(f"{base}/import", json=data).raise_for_status().json()
    assert commit == result
    folders = {folder["name"]: folder for folder in client.get(f"/api/organization/{kind}").json()["folders"]}
    assert folders["Empty"]["parent_id"] == folders["Café"]["id"]
    rows = client.get(listing).json()
    assert len(rows) == expected[0]
    original = next(row for row in rows if row["folder_id"] == folders["A & B"]["id"])
    assert original["title"] == 'One & "two"'
    tag = client.post(f"/api/organization/{kind}/tags", json={"name": "Keep"}).raise_for_status().json()["id"]
    client.put(f"/api/organization/{kind}/items/{original['id']}", json={
        "folder_id": folders["A & B"]["id"], "tag_ids": [tag],
    }).raise_for_status()
    if kind == "feeds":
        with Session(engine()) as db, db.begin():
            source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
            discovered = url + "&format=atom"
            source.poll_url = discovered
            source.feed_url = discovered
            source.title = "Publisher title"
            jobs = db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE args->>'source_id' = :id"),
                             {"id": str(source.id)})
            assert jobs == 1
        data["entries"][0]["url"] = discovered
    data["entries"][0]["title"] = "Do not replace"
    data["entries"][0]["folder"] = 0
    retry = client.post(f"{base}/import", json=data).raise_for_status().json()
    assert (retry["added"], retry["folders_created"], retry["duplicates"]) == (0, 0, 2)
    saved = next(row for row in client.get(listing).json() if row["id"] == original["id"])
    assert saved["tag_ids"] == [tag]
    assert saved["title"] == 'One & "two"'
    assert saved["folder_id"] == folders["A & B"]["id"]

    archive = client.get(f"{base}/export").raise_for_status()
    assert archive.headers["content-disposition"].startswith("attachment;")
    assert archive.headers["cache-control"] == "no-store"
    if kind == "feeds":
        root = ElementTree.fromstring(archive.content)
        assert len(root.findall(".//outline[@xmlUrl]")) == 1
        entry = root.find('.//outline[@text="A & B"]/outline[@xmlUrl]')
        assert entry.attrib["xmlUrl"] == discovered and entry.attrib["title"] == 'One & "two"'
        assert entry.attrib["htmlUrl"] == url
        assert root.find('.//outline[@text="Empty"]') is not None
    else:
        assert '<H3>Empty</H3>' in archive.text
        assert 'One &amp; &quot;two&quot;' in archive.text
        assert 'a=1&amp;b=2' in archive.text
    other = client.get(f"{base}/export", headers={"x-test-account": uuid4().hex}).raise_for_status()
    assert "Café" not in other.text
    assert "Publisher title" not in archive.text


def test_invalid_folder_keeps_valid_child_bookmarks(account_client):
    base = "/api/interchange/bookmarks"
    data = {
        "folders": [{"name": "Valid"}, {"name": "", "parent": 0}],
        "entries": [{"title": "Still valid", "url": "https://example.org/nested", "folder": 1}],
    }
    report = account_client.post(f"{base}/import", json=data).raise_for_status().json()
    assert (report["added"], report["folders_created"], report["invalid"]) == (1, 1, 1)
    folder = account_client.get("/api/organization/bookmarks").json()["folders"][0]
    assert account_client.get("/api/bookmarks").json()[0]["folder_id"] == folder["id"]


def test_preview_rechecks_bookmark_duplicates_during_import(account_client):
    url = "https://example.org/between-preview-and-import"
    data = {"folders": [], "entries": [{"url": url, "title": "Imported title"}]}
    assert account_client.post("/api/interchange/bookmarks/preview", json=data).json()["added"] == 1
    account_client.post("/api/bookmarks", json={"url": url, "title": "Saved after preview"}).raise_for_status()
    report = account_client.post("/api/interchange/bookmarks/import", json=data).raise_for_status().json()
    assert (report["added"], report["duplicates"]) == (0, 1)
    assert account_client.get("/api/bookmarks").json()[0]["title"] == "Saved after preview"


def test_bookmark_import_keeps_one_location_even_with_legacy_option(account_client):
    client = account_client
    url = "https://example.test/bookmark"
    data = {
        "folders": [{"name": "Work"}, {"name": "Research", "parent": 0}],
        "entries": [{"url": url, "folder": 1}, {"url": url, "folder": 0}, {"url": url}],
        "allow_duplicates": True,
    }
    base = "/api/interchange/bookmarks"
    preview = client.post(f"{base}/preview", json=data).raise_for_status().json()
    assert (preview["added"], preview["duplicates"]) == (1, 2)
    assert client.post(f"{base}/import", json=data).raise_for_status().json() == preview
    repeat = client.post(f"{base}/import", json=data).raise_for_status().json()
    assert (repeat["added"], repeat["duplicates"]) == (0, 3)
    bookmark, = client.get("/api/bookmarks").raise_for_status().json()
    assert bookmark["folder_id"] is not None
    assert client.get(f"{base}/export").text.count(f'HREF="{url}"') == 1
    result = client.post("/api/bookmarks", json={"url": url})
    assert result.status_code == 200
    assert result.json()["bookmark"] == bookmark
    other_url = "https://example.test/other"
    other = client.post("/api/bookmarks", json={"url": other_url}).raise_for_status().json()["bookmark"]
    assert client.put(f"/api/bookmarks/{other['id']}", json={"url": url}).status_code == 409


def test_moving_a_feed_preserves_subscription_and_read_state(account_client):
    client = account_client
    base = "/api/organization/feeds"
    parent = client.post(f"{base}/folders", json={"name": "Tech"}).raise_for_status().json()["id"]
    child = client.post(f"{base}/folders", json={"name": "News", "parent_id": parent}).raise_for_status().json()["id"]
    tag = client.post(f"{base}/tags", json={"name": "Daily"}).raise_for_status().json()["id"]
    url = f"https://example.test/{uuid4()}.rss"
    root = client.post("/api/subscriptions", json={"url": url}).raise_for_status().json()
    path = f"{base}/items/{root['id']}"
    assert client.put(path, json={"folder_id": child, "title": "Other account"},
                      headers={"x-test-account": uuid4().hex}).status_code == 404
    assert client.patch(path, json={"folder_id": str(uuid4())}).status_code == 404
    client.put(path, json={"folder_id": child, "tag_ids": [tag], "title": "Local title"}).raise_for_status()
    moved, = client.get("/api/subscriptions", params={"folder_id": parent}).raise_for_status().json()
    assert (moved["id"], moved["title"], moved["tag_ids"]) == (root["id"], "Local title", [tag])
    assert client.post("/api/subscriptions", json={"url": url}).raise_for_status().json() == moved

    now = datetime.now(UTC) - timedelta(minutes=1)
    with Session(engine()) as db, db.begin():
        source = db.scalar(select(FeedSource).where(FeedSource.requested_url == url))
        source.title = "Folder placement fixture"
        for index in range(2):
            db.add(FeedItem(source_id=source.id, external_id=str(index), title=f"Article {index}", body="Content",
                            author="", sort_at=now + timedelta(seconds=index), received_at=now))

    first = client.get("/api/feed-items", params={"limit": 1}).raise_for_status().json()
    second = client.get("/api/feed-items", params={
        "cursor": first["next_cursor"], "snapshot": first["snapshot"],
    }).raise_for_status().json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    article = first["items"][0]
    assert article["subscription_id"] == root["id"]
    assert article["id"] != second["items"][0]["id"]
    after = (now - timedelta(seconds=1)).isoformat()
    assert client.get("/api/feed-items/new-count", params={"after": after}).json() == {"count": 2}
    assert client.put(f"/api/feed-items/{article['id']}/read", json={"read": True}).status_code == 204
    assert client.patch(path, json={"folder_id": None}).raise_for_status().json()["tag_ids"] == [tag]
    client.patch(path, json={"folder_id": child}).raise_for_status()
    scoped = client.get("/api/feed-items", params={"folder_id": parent, "tag_id": tag}).raise_for_status().json()
    assert [row["subscription_id"] for row in scoped["items"]] == [root["id"], root["id"]]
    assert scoped["items"][0]["id"] == article["id"] and scoped["items"][0]["read"]
    item_path = f"/api/feed-items/{article['id']}"
    assert client.get(item_path, params={"subscription_id": root["id"]}).json()["subscription_id"] == root["id"]
    assert client.post(f"{item_path}/publisher-view").json() == {"status": "unavailable", "body": None, "content": None}
    assert client.delete(f"/api/subscriptions/{root['id']}").status_code == 204
    assert client.get("/api/subscriptions").json() == []
