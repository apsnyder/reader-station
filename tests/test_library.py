from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session

from reader_station import library
from reader_station.db import engine
from reader_station.document_storage import document_kind
from reader_station.feed_models import FeedItem
from reader_station.publisher import ExtractedPage, ReaderNode
from tests.test_reader import make_feed


@pytest.mark.parametrize("title", ["Article 0", "Article 3"])
def test_article_saves_and_bookmark_read_later(account_client, title):
    client = account_client
    subscription, articles = make_feed(client)
    article = articles[title]
    path = f"/api/library/feed/{article['id']}/saves"
    other = {"x-test-account": uuid4().hex}
    assert client.get(path, headers=other).status_code == 404
    state = client.get(path).raise_for_status().json()
    assert state["bookmark_id"] is state["library_id"] is None
    url = article["original_url"] or library.article_link(UUID(article["id"]))
    assert state["bookmark_url"] == article["original_url"]
    # Old Reader Station links still open in Read Later, but aren't publisher bookmarks.
    bookmark = client.post("/api/bookmarks", json={"url": url, "title": title}).raise_for_status().json()["bookmark"]
    assert client.get(path).json()["bookmark_id"] == (bookmark["id"] if article["original_url"] else None)
    endpoint = f"/api/library/bookmark/{bookmark['id']}"
    assert client.post(endpoint, headers=other).status_code == 404
    created = client.post(endpoint).raise_for_status()
    assert created.headers["X-Reader-Created"] == "true"
    saved = created.json()
    assert saved["title"] == title
    duplicate = client.post(endpoint).raise_for_status()
    assert duplicate.headers["X-Reader-Created"] == "false"
    assert duplicate.json()["id"] == saved["id"]
    assert client.get(path).json()["library_id"] == saved["id"]
    assert client.get("/api/feed-items").json()["library_ids"] == {article["id"]: saved["id"]}
    assert client.get("/api/bookmarks").json()[0]["library_id"] == saved["id"]
    same_article = client.post("/api/library/feed", json={"item_id": article["id"]}).raise_for_status()
    assert same_article.headers["X-Reader-Created"] == "false"
    assert same_article.json()["id"] == saved["id"]
    assert len(client.get("/api/library").json()) == 1
    if not article["original_url"]:
        detail = client.get(f"/api/library/{saved['id']}").raise_for_status().json()
        assert detail["body"] == article["summary"]
        assert detail["bookmark_id"] is None
    client.post("/api/subscriptions", headers=other, json={"url": subscription["url"]}).raise_for_status()
    assert client.get(path, headers=other).json() == state
    assert client.get("/api/feed-items", headers=other).json()["library_ids"] == {}
    client.delete(f"/api/bookmarks/{bookmark['id']}").raise_for_status()
    assert client.get(path).json() == {**state, "library_id": saved["id"]}
    client.delete(f"/api/library/{saved['id']}").raise_for_status()
    assert client.get(path).json() == state
    assert client.get("/api/feed-items").json()["library_ids"] == {}


def test_read_later_bookmarks_match_the_original_url_per_account(account_client):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    url = "https://example.test/guide?edition=2#notes"
    item = client.post("/api/library/url", json={"url": url}).raise_for_status().json()
    client.put(f"/api/library/{item['id']}/viewed").raise_for_status()
    client.post("/api/bookmarks", json={"url": url}, headers=other).raise_for_status()
    client.post("/api/bookmarks", json={"url": url.split("#")[0]}).raise_for_status()
    assert client.get("/api/library").json()[0]["bookmark_id"] is None
    detail = f"/api/library/{item['id']}"
    assert client.get(detail).raise_for_status().json()["bookmark_id"] is None
    assert client.get(detail, headers=other).status_code == 404
    data = {"url": url, "title": item["title"]}
    bookmark = client.post("/api/bookmarks", json=data).raise_for_status().json()["bookmark"]
    assert client.post("/api/bookmarks", json=data).json()["bookmark"]["id"] == bookmark["id"]
    assert client.get(detail).raise_for_status().json()["bookmark_id"] == bookmark["id"]
    for path in ("/api/library", "/api/library?recent=true"):
        assert client.get(path).raise_for_status().json()[0]["bookmark_id"] == bookmark["id"]
    path = f"/api/bookmarks/{bookmark['id']}"
    assert client.get(path, headers=other).status_code == 404
    assert client.get(path).raise_for_status().json() == {**bookmark, "notes": "", "library_id": item["id"]}
    changed = {"url": "https://example.test/edited"}
    assert client.put(f"/api/organization/read-later/items/{item['id']}", json=changed).status_code == 422
    edit = f"/api/organization/bookmarks/items/{bookmark['id']}"
    client.put(edit, json=changed).raise_for_status()
    assert client.get(path).json()["library_id"] is None
    assert client.get(detail).json()["original_url"] == url
    assert client.get(detail).json()["bookmark_id"] is None
    client.put(edit, json={"url": url}).raise_for_status()
    assert client.get(detail).json()["bookmark_id"] == bookmark["id"]
    assert client.delete(path, headers=other).status_code == 404
    client.delete(path).raise_for_status()
    assert client.get(detail).raise_for_status().json()["bookmark_id"] is None
    assert client.get("/api/library").json() == [{**item, "bookmark_id": None, "reading_state": "in_progress"}]
    assert client.get("/api/bookmarks").json()[0]["url"] == url.split("#")[0]


def test_bookmark_matches_existing_read_later_by_normalized_url(account_client):
    client = account_client
    url = "https://example.test/doc?edition=2"
    for suffix in ("#page=1", "?different"):
        client.post("/api/bookmarks", json={"url": url + suffix}).raise_for_status()
    saved = client.post("/api/library/url", json={"url": url + "#page=4"}).raise_for_status().json()
    different, same = client.get("/api/bookmarks").raise_for_status().json()
    assert not different.get("library_id")
    assert same["library_id"] == saved["id"]
    client.delete(f"/api/library/{saved['id']}").raise_for_status()
    assert not client.get("/api/bookmarks").json()[1].get("library_id")


def test_custom_port_bookmark_saves_only_the_link(account_client, monkeypatch):
    client = account_client
    monkeypatch.setattr(library, "enqueue_library", lambda *_: pytest.fail("Unexpected fetch"))
    url = "https://example.test:8443/article"
    bookmark = client.post("/api/bookmarks", json={"url": url, "title": "Notes"}).json()["bookmark"]
    assert client.post("/api/library/url", json={"url": url}).status_code == 422
    saved = client.post(f"/api/library/bookmark/{bookmark['id']}").raise_for_status().json()
    assert saved["status"] == "unavailable" and saved["original_url"] == url
    assert client.get("/api/bookmarks").json()[0]["library_id"] == saved["id"]
    assert client.post(f"/api/library/{saved['id']}/refresh").status_code == 422
    data = client.get("/api/account/data/read-later/backup").raise_for_status().content
    client.delete("/api/account/data/read-later").raise_for_status()
    client.post("/api/account/data/read-later/restore", content=data).raise_for_status()
    assert client.get("/api/library").json()[0]["original_url"] == url


def test_library_progress_archive_and_restore(account_client):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    _, articles = make_feed(client)
    item = client.post("/api/library/feed", json={"item_id": articles["Article 3"]["id"]}).raise_for_status().json()
    path = f"/api/library/{item['id']}"
    org = "/api/organization/read-later"
    folder = client.post(org + "/folders", json={"name": "Essays"}).json()["id"]
    tag = client.post(org + "/tags", json={"name": "Reading"}).json()["id"]
    assignment = {"folder_id": folder, "tag_ids": [tag]}
    client.put(f"{org}/items/{item['id']}", json=assignment).raise_for_status()

    def listed(**params):
        return [row["id"] for row in client.get("/api/library", params=params).raise_for_status().json()]

    def change(action):
        return client.put(path + "/state", json={"action": action}).raise_for_status().json()

    assert listed(in_progress=True) == []
    assert listed(collection="websites") == [item["id"]]
    assert client.put(path + "/state", headers=other, json={"action": "archive"}).status_code == 404
    assert change("start")["reading_state"] == "in_progress"
    assert change("reset")["reading_state"] == "unopened"
    assert change("archive")["archived"]
    client.put(path + "/viewed").raise_for_status()
    assert listed(recent=True, tag_id=tag) == []
    assert change("restore")["reading_state"] == "unopened"
    client.put(path + "/viewed").raise_for_status()
    assert listed(in_progress=True, tag_id=tag) == [item["id"]]
    assert change("remove")["reading_state"] == "removed"
    client.put(path + "/viewed").raise_for_status()
    assert listed(in_progress=True) == []
    assert change("start") == change("start")
    end = {"revision": 0, "location": {"kind": "article", "fraction": 1}}
    client.put(path + "/position", json=end).raise_for_status()
    client.put(path + "/viewed").raise_for_status()
    assert listed(in_progress=True) == []
    assert client.get(path).json()["reading_state"] == "completed"
    change("start")
    assert client.put(path + "/position", json=end).status_code == 409
    assert listed(in_progress=True) == [item["id"]]
    assert change("archive") == change("archive")
    client.put(path + "/viewed").raise_for_status()
    assert listed() == listed(folder_id=folder) == listed(in_progress=True) == []
    assert listed(recent=True) == [item["id"]]
    assert listed(archived=True, tag_id=tag) == []
    assert listed(archived=True) == [item["id"]]
    assert client.get("/api/library?archived=true", headers=other).json() == []
    assert client.put(path + "/state", json={"action": "start"}).status_code == 409
    assert change("restore")["folder_id"] == folder
    assert listed(in_progress=True, folder_id=folder) == [item["id"]]
    assert client.get(path).json()["position"]["location"]["fraction"] == 1
    assert change("complete")["reading_state"] == "completed"
    assert listed(in_progress=True) == []


def test_archive_independent_of_folder_and_tags(account_client):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    item = client.post("/api/library/url", json={"url": "https://example.test/essay"}).json()
    path = "/api/library/" + item["id"]
    org = "/api/organization/read-later"
    write = org + "/items/" + item["id"]
    first, second = [client.post(org + "/folders", json={"name": name}).json()["id"] for name in ("A", "B")]
    tag = client.post(org + "/tags", json={"name": "Idea"}).json()["id"]
    client.put(write, json={"folder_id": first}).raise_for_status()
    client.put(path + "/viewed").raise_for_status()
    data = {"archived": True, "folder_id": first, "title": "Essay", "notes": "Revisit", "tag_ids": [tag]}
    assert client.put(write, headers=other, json=data).status_code == 404
    assert client.put(write, json={**data, "tag_ids": [str(uuid4())]}).status_code == 404
    assert not client.get(path).json()["archived"]
    for _ in range(2):
        assert client.put(write, json=data).raise_for_status().json()["folder_id"] == first
    for filters in ({}, {"in_progress": True}, {"folder_id": first}, {"tag_id": tag},
                    {"recent": True, "tag_id": tag}, {"archived": True, "tag_id": tag}):
        assert client.get("/api/library", params=filters).raise_for_status().json() == []
    assert client.get("/api/library?recent=true").json()[0]["archived"]
    archived, = client.get("/api/library?archived=true").json()
    assert archived["title"] == "Essay" and archived["folder_id"] == first and archived["tag_ids"] == [tag]
    assert client.get(path + "/edit").json()["notes"] == "Revisit"
    # A normal info save does not change archive membership.
    client.put(write, json={"folder_id": first, "tag_ids": [tag], "notes": "Edited"}).raise_for_status()
    assert client.get(path).json()["archived"]
    saved = client.put(path + "/state", json={"action": "restore"}).json()
    assert saved["folder_id"] == first and saved["tag_ids"] == [tag]
    assert client.get("/api/library", params={"tag_id": tag}).json()[0]["folder_id"] == first
    client.patch(write, json={"folder_id": second}).raise_for_status()
    client.put(path + "/state", json={"action": "archive"}).raise_for_status()
    client.put(write, json={"folder_id": second, "tag_ids": [tag], "archived": False}).raise_for_status()
    restored = client.get("/api/library?in_progress=true").json()[0]
    assert restored["folder_id"] == second and restored["tag_ids"] == [tag]
    assert client.get(path + "/edit").json()["notes"] == "Edited"


def test_undo_feed_removal_restores_only_new_saves(account_client):
    client = account_client
    _, articles = make_feed(client)
    data = {"item_id": articles["Article 3"]["id"]}
    original = client.post("/api/library/feed", json=data).raise_for_status().json()
    client.delete("/api/library/" + original["id"]).raise_for_status()
    org = "/api/organization/read-later"
    folder = client.post(org + "/folders", json={"name": "Essays"}).json()["id"]
    tag = client.post(org + "/tags", json={"name": "Weekend"}).json()["id"]
    state = {"archived": True, "reading_state": "in_progress", "folder_id": folder, "tag_ids": [tag],
             "notes": "Check the source.", "custom_title": "Weekend reading",
             "location": {"kind": "article", "fraction": 0.6}}
    data["restore"] = {**state, "folder_id": str(uuid4())}
    assert client.post("/api/library/feed", json=data).status_code == 404
    assert client.get("/api/library").json() == []
    data["restore"] = state
    restored = client.post("/api/library/feed", json=data).raise_for_status()
    assert restored.headers["X-Reader-Created"] == "true"
    for key in ("archived", "reading_state", "folder_id", "tag_ids"):
        assert restored.json()[key] == state[key]
    detail = client.get("/api/library/" + restored.json()["id"]).raise_for_status().json()
    assert detail["position"]["location"]["fraction"] == 0.6
    edit = client.get("/api/library/" + restored.json()["id"] + "/edit").raise_for_status().json()
    assert edit["notes"] == state["notes"] and edit["title"] == state["custom_title"]
    data["restore"] = {**state, "folder_id": None, "archived": False}
    duplicate = client.post("/api/library/feed", json=data).raise_for_status()
    assert duplicate.headers["X-Reader-Created"] == "false"
    assert duplicate.json() == restored.json()


def test_recent_library_views_are_distinct_bounded_and_private(account_client):
    client = account_client
    ids = [client.post("/api/library/url", json={"url": f"https://example.test/{i}"}).raise_for_status().json()["id"]
           for i in range(12)]
    other = {"x-test-account": uuid4().hex}

    def recent(**params):
        rows = client.get("/api/library", params={"recent": True, **params}).raise_for_status().json()
        return [row["id"] for row in rows]

    path = f"/api/library/{ids[2]}"
    client.get(path).raise_for_status()
    assert recent() == []
    assert client.put(path + "/viewed", headers=other).status_code == 404
    for item_id in ids:
        client.put(f"/api/library/{item_id}/viewed").raise_for_status()
    assert recent() == ids[::-1][:10]
    assert recent(limit=2, offset=1) == [ids[-2], ids[-3]]
    client.put(path + "/state", json={"action": "archive"}).raise_for_status()
    assert recent() == ids[::-1][:10]
    for _ in range(2):
        client.put(path + "/viewed").raise_for_status()
    assert recent() == [ids[2], *ids[::-1][:9]]
    assert recent(archived=True) == [ids[2]]
    client.put(path + "/state", json={"action": "restore"}).raise_for_status()
    assert client.get(path).json()["position"] is None
    assert client.get("/api/library?recent=true", headers=other).json() == []
    assert client.get("/api/feed-items?recent=true").json()["items"] == []
    assert [row["id"] for row in client.get("/api/library").json()] == ids[::-1]
    client.delete(path).raise_for_status()
    assert recent() == ids[::-1][:9]
    assert client.put(path + "/viewed").status_code == 404


def test_feed_snapshot_survives_source_deletion(account_client, monkeypatch):
    client = account_client
    subscription, items = make_feed(client)
    article_id = items["Article 0"]["id"]
    data = {"item_id": article_id, "subscription_id": subscription["id"]}
    other = {"x-test-account": uuid4().hex}
    assert client.post("/api/library/feed", headers=other, json=data).status_code == 404

    created = client.post("/api/library/feed", json=data).raise_for_status()
    assert created.headers["X-Reader-Created"] == "true"
    saved = created.json()
    assert client.post("/api/library/feed", json=data).raise_for_status().json()["id"] == saved["id"]
    client.delete(f"/api/subscriptions/{subscription['id']}").raise_for_status()
    with Session(engine()) as db, db.begin():
        db.execute(delete(FeedItem).where(FeedItem.id == UUID(article_id)))

    async def unavailable(_url):
        return None, None

    monkeypatch.setattr(library, "fetch_saved", unavailable)
    library.capture_saved(UUID(saved["id"]))
    path = f"/api/library/{saved['id']}"
    snapshot = client.get(path).raise_for_status().json()
    assert snapshot["body"] == "A readable paragraph.\n\nAnother paragraph."
    assert snapshot["status"] == "ready"
    assert client.get(path, headers=other).status_code == 404


def test_read_later_editor_private_notes_and_pending_title(account_client, monkeypatch):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    url = "https://example.test/reading"
    saved = client.post("/api/library/url", json={"url": url}).raise_for_status().json()
    path = "/api/library/" + saved["id"]
    write = "/api/organization/read-later/items/" + saved["id"]
    before = client.get(path + "/edit").raise_for_status().json()
    assert before["notes"] == "" and before["size_bytes"] is None and not before["title_edited"]
    assert client.get(path + "/edit", headers=other).status_code == 404
    notes = "First line\nRésumé <b>plain text</b>"
    data = {"title": "My article", "notes": notes}
    assert client.put(write, json=data, headers=other).status_code == 404
    for bad in ({"title": "   "}, {"notes": "x\x00y"}, {"notes": "x" * 20001}):
        assert client.put(write, json=bad).status_code == 422
    for _ in range(2):
        client.put(write, json=data).raise_for_status()
    client.put(write, json={}).raise_for_status()

    async def page(_url):
        return ExtractedPage(body="Café", title="Publisher title", content=[]), None

    monkeypatch.setattr(library, "fetch_saved", page)
    library.capture_saved(UUID(saved["id"]))
    edit = client.get(path + "/edit").raise_for_status().json()
    assert edit["title"] == data["title"] and edit["title_edited"]
    assert edit["notes"] == notes and edit["size_bytes"] == len("Café".encode())
    assert edit["original_url"] == url and edit["reading_state"] == "unopened"
    assert client.get("/api/library?recent=true").json() == []
    assert "notes" not in client.get("/api/library").json()[0]
    assert "notes" not in client.get(path).json()
    client.put(write, json={"notes": ""}).raise_for_status()
    assert client.get(path + "/edit").json()["notes"] == ""


def test_url_save_preserves_original_and_worker_recovers_document(account_client, monkeypatch, tmp_path):
    client = account_client
    assert client.post("/api/library/url", json={"url": "file:///tmp/book.pdf"}).status_code == 422
    original = "https://example.test/book.pdf?edition=2#page=4"
    item = client.post("/api/library/url", json={"url": original}).raise_for_status().json()
    duplicate = client.post("/api/library/url", json={"url": original.replace("#page=4", "#page=1")}).raise_for_status().json()
    assert duplicate["id"] == item["id"]
    assert item["original_url"] == original
    assert item["status"] == "pending"

    raw = b"%PDF-1.7\nfixture"
    monkeypatch.setattr(library, "store_document",
                        lambda item_id, file, _size: (tmp_path / str(item_id)).write_bytes(file.read()))
    monkeypatch.setattr(library, "open_document", lambda item_id: (tmp_path / str(item_id)).open("rb"))

    async def document(url):
        assert url == original
        return None, (BytesIO(raw), "pdf", "book.pdf", len(raw))

    monkeypatch.setattr(library, "fetch_saved", document)
    client.put("/api/organization/read-later/items/" + item["id"], json={"title": "Reading copy"}).raise_for_status()
    library.capture_saved(UUID(item["id"]))
    path = f"/api/library/{item['id']}"
    assert client.get(path).raise_for_status().json()["kind"] == "pdf"
    edit = client.get(path + "/edit").raise_for_status().json()
    assert edit["title"] == "Reading copy" and edit["size_bytes"] == len(raw)
    assert client.get(path + "/file").raise_for_status().content == raw
    other = {"x-test-account": uuid4().hex}
    assert client.get(path + "/file", headers=other).status_code == 404
    assert client.post(path + "/refresh").status_code == 422


def test_refresh_saved_article_replaces_only_readable_content(account_client, monkeypatch):
    client = account_client
    original = "https://example.test/legacy"
    saved = client.post("/api/library/url", json={"url": original}).raise_for_status().json()
    item_id = UUID(saved["id"])
    path = f"/api/library/{item_id}"
    old_body = "A previously saved paragraph."

    async def legacy(_url):
        return ExtractedPage(body=old_body, title="Legacy copy", content=[]), None

    monkeypatch.setattr(library, "fetch_saved", legacy)
    assert client.post(path + "/refresh").status_code == 409
    library.capture_saved(item_id)
    position = client.put(path + "/position", json={
        "revision": 0, "location": {"kind": "article", "fraction": 0.61, "anchor": "p-ab-0", "character_offset": 8},
    }).raise_for_status().json()
    assert client.post(path + "/refresh", headers={"x-test-account": uuid4().hex}).status_code == 404
    assert client.post(path + "/refresh").status_code == 202
    assert client.post(path + "/refresh").status_code == 202
    snapshot = client.get(path).raise_for_status().json()
    assert snapshot["body"] == old_body and snapshot["refresh_status"] == "pending"

    async def refreshed(url, _origin_lock):
        assert url == original
        return ExtractedPage(body="A refreshed paragraph.", content=[ReaderNode(tag="h2", children=["Section"])])

    monkeypatch.setattr(library, "fetch_page", refreshed)
    library.refresh_saved(item_id)
    updated = client.get(path).raise_for_status().json()
    assert updated["body"] == "A refreshed paragraph." and updated["content"][0]["tag"] == "h2"
    assert updated["refresh_status"] == "succeeded"
    assert updated["position"] == position and updated["title"] == "Legacy copy"

    async def unavailable(_url, _origin_lock):
        return None

    # Directly invoking the worker leaves its test job in the queue. Remove that job to simulate completion.
    from sqlalchemy import text
    with Session(engine()) as db, db.begin():
        db.execute(text("DELETE FROM procrastinate_jobs WHERE queueing_lock = :lock"), {"lock": f"refresh-saved:{item_id}"})
    assert client.post(path + "/refresh").status_code == 202
    monkeypatch.setattr(library, "fetch_page", unavailable)
    library.refresh_saved(item_id)
    assert client.get(path).raise_for_status().json() == {**updated, "refresh_status": "failed"}


def test_upload_position_and_bookmarks_are_idempotent_and_account_scoped(account_client, monkeypatch, tmp_path):
    client = account_client
    raw = b"%PDF-1.7\nsynthetic"
    monkeypatch.setattr(library, "store_document",
                        lambda item_id, file, _size: (tmp_path / str(item_id)).write_bytes(file.read()))
    assert client.post("/api/library/upload", content=b"<html>oops</html>").status_code == 415
    item = client.post("/api/library/upload", content=raw, headers={
        "X-Reader-Filename": "Trail%20notes.pdf",
    }).raise_for_status().json()
    assert item["kind"] == "pdf" and item["title"] == "Trail notes.pdf"
    duplicate = client.post("/api/library/upload", content=raw).raise_for_status()
    assert duplicate.headers["X-Reader-Created"] == "false"
    assert duplicate.json()["id"] == item["id"]
    path = f"/api/library/{item['id']}"
    location = {"kind": "pdf", "page": 4, "offset": 0.5}
    position = {"revision": 0, "location": location}
    other = {"x-test-account": uuid4().hex}
    assert client.put(path + "/position", headers=other, json=position).status_code == 404
    assert client.put(path + "/position", json=position).raise_for_status().json() == {**position, "revision": 1}
    assert client.put(path + "/position", json=position).status_code == 409
    assert client.put(path + "/position", json={
        "revision": 1, "location": {"kind": "article", "fraction": 0.4},
    }).status_code == 422
    bookmark = {"location": location, "label": "Page iv"}
    result = client.post(path + "/bookmarks", json=bookmark).raise_for_status().json()
    assert client.post(path + "/bookmarks", json=bookmark).raise_for_status().json() == result
    assert client.get(path + "/bookmarks").raise_for_status().json() == [result]
    assert client.get(path + "/bookmarks", headers=other).status_code == 404
    assert client.delete(path, headers=other).status_code == 404
    client.delete(path).raise_for_status()
    assert client.get(path).status_code == 404


def epub(*entries):
    file = BytesIO()
    with ZipFile(file, "w", ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="book/package.opf"/></rootfiles></container>')
        archive.writestr("book/package.opf", "<package><spine><itemref/></spine></package>")
        for name, contents in entries:
            archive.writestr(name, contents)
    file.seek(0)
    return file


def test_epub_validation_bounds_expansion_and_rejects_wrong_zip_members(monkeypatch):
    assert document_kind(epub(("book/chapter.xhtml", "Chapter"))) == "epub"
    with pytest.raises(ValueError):
        document_kind(epub(("../chapter.xhtml", "Chapter")))
    monkeypatch.setattr("reader_station.document_storage.MAX_EPUB_EXPANDED", 200)
    with pytest.raises(ValueError):
        document_kind(epub(("book/chapter.xhtml", "X" * 200)))


def test_library_organization_and_collections(account_client, monkeypatch, tmp_path):
    client = account_client
    path = "/api/organization/read-later"
    website = client.post("/api/library/url", json={"url": "https://example.test/read"}).raise_for_status().json()
    monkeypatch.setattr(library, "store_document",
                        lambda item_id, file, _size: (tmp_path / str(item_id)).write_bytes(file.read()))
    pdf = client.post("/api/library/upload", content=b"%PDF-1.7\norganized PDF").raise_for_status().json()
    book = client.post("/api/library/upload", content=epub(("book/chapter.xhtml", "Chapter")).read()) \
        .raise_for_status().json()
    parent = client.post(f"{path}/folders", json={"name": "Reference"}).raise_for_status().json()["id"]
    child = client.post(f"{path}/folders", json={"name": "Guides", "parent_id": parent}).raise_for_status().json()["id"]
    tags = [
        client.post(f"{path}/tags", json={"name": name}).raise_for_status().json()["id"]
        for name in ("Design", "Reading")
    ]

    def listing(**params):
        return {row["id"]: row for row in client.get("/api/library", params=params).raise_for_status().json()}

    assert set(listing(collection="websites")) == {website["id"]}
    assert set(listing(collection="books")) == {pdf["id"], book["id"]}
    for item, location in ((pdf, {"kind": "pdf", "page": 3, "offset": 0}),
                           (book, {"kind": "epub", "cfi": "epubcfi(/6/4!/4/2/1:0)"})):
        entry = f"/api/library/{item['id']}"
        client.put(entry + "/viewed").raise_for_status()
        assert list(listing(in_progress=True, collection="books")) == [item["id"]]
        client.put(entry + "/position", json={"location": location, "revision": 0, "at_end": True}).raise_for_status()
        assert not listing(in_progress=True)
        assert client.get(entry).json()["reading_state"] == "completed"
        edit = client.get(entry + "/edit").raise_for_status().json()
        assert edit["location"] == location and edit["size_bytes"] > 0

    target = f"{path}/items/{pdf['id']}"
    assignment = {"folder_id": child, "tag_ids": tags}
    client.put(target, json=assignment).raise_for_status()
    client.put(f"{path}/items/{book['id']}", json={"folder_id": child, "tag_ids": tags[:1]}).raise_for_status()
    assert listing(folder_id=parent, tag_id=tags[0], collection="books")[pdf["id"]]["tag_ids"] == tags
    assert set(listing(folder_id=parent, tag_id=tags, collection="books")) == {pdf["id"]}
    assert not listing(folder_id=parent, tag_id=tags[1], collection="websites")
    assert client.get(f"/api/library/{pdf['id']}").json()["folder_id"] == child
    assert client.delete(f"{path}/folders/{child}").status_code == 409

    other = {"x-test-account": uuid4().hex}
    foreign_folder = client.post(f"{path}/folders", json={"name": "Foreign"}, headers=other) \
        .raise_for_status().json()["id"]
    feeds_tag = client.post("/api/organization/feeds/tags", json={"name": "Feeds-tag"}) \
        .raise_for_status().json()["id"]
    assert client.put(target, headers=other, json=assignment).status_code == 404
    assert client.put(target, json={**assignment, "folder_id": foreign_folder}).status_code == 404
    assert client.put(target, json={**assignment, "tag_ids": [feeds_tag]}).status_code == 404
    assert client.get("/api/library", headers=other, params={"folder_id": parent}).json() == []

    client.put(target, json={"folder_id": parent, "tag_ids": []}).raise_for_status()
    client.put(f"{path}/items/{book['id']}", json={}).raise_for_status()
    assert not listing(folder_id=child)
    assert not listing(tag_id=tags[0])
    assert list(listing(folder_id=parent)) == [pdf["id"]]
    assert len(listing()) == 3
    client.delete(f"{path}/folders/{child}").raise_for_status()


def test_saved_web_snapshot_preserves_reader_content(account_client, monkeypatch):
    from reader_station.publisher import ExtractedPage, ReaderNode

    article = ExtractedPage(body="Publisher copy.", title="Observing guide",
                            content=[ReaderNode(tag="h2", children=["Setup"])])
    item = account_client.post("/api/library/url", json={"url": "https://example.test/guide"}).raise_for_status().json()

    async def fetch(_url):
        return article, None

    monkeypatch.setattr(library, "fetch_saved", fetch)
    library.capture_saved(UUID(item["id"]))
    snapshot = account_client.get(f"/api/library/{item['id']}").raise_for_status().json()
    assert snapshot["title"] == article.title
    assert snapshot["body"] == article.body
    assert snapshot["content"] == article.model_dump()["content"]
