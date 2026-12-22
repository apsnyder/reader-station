from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session

from reader_station.db import engine
from reader_station.feed_models import FeedItem, FeedSource, Subscription


def create(client, path, **data):
    response = client.post(path, json=data)
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.mark.parametrize("kind", ["bookmarks", "read-later"])
def test_custom_folder_order_is_scoped_and_retryable(account_client, kind):
    client = account_client
    org = f"/api/organization/{kind}"
    items = "/api/bookmarks" if kind == "bookmarks" else "/api/library"
    position = "position" if kind == "bookmarks" else "folder-position"
    folder = create(client, org + "/folders", name="Reading")
    child = create(client, org + "/folders", name="Child", parent_id=folder)
    tag = create(client, org + "/tags", name="Reading")
    other = {"x-test-account": uuid4().hex}

    def add(name, parent, tagged=True):
        placement = {"folder_id": parent, "tag_ids": [tag] if tagged else []}
        link = {"url": f"https://example.test/{name}"}
        if kind == "bookmarks":
            result = client.post(items, json={**link, "organization": placement}).raise_for_status()
            return result.json()["bookmark"]["id"]
        item_id = client.post(items + "/url", json=link).raise_for_status().json()["id"]
        client.put(f"{org}/items/{item_id}", json=placement).raise_for_status()
        return item_id

    def listing(**params):
        return [row["id"] for row in client.get(items, params={
            "folder_id": folder, "include_descendants": False, **params,
        }).raise_for_status().json()]

    a, b, c = add("a", folder), add("b", folder, False), add("c", folder)
    outside = add("other", child)
    endpoint = f"{items}/{a}/{position}"
    move = {"folder_id": folder, "target_id": c, "after": False}
    assert listing() == [c, b, a]
    assert client.put(endpoint, json=move, headers=other).status_code == 404
    assert client.put(endpoint, json={**move, "target_id": outside}).status_code == 404
    assert client.put(f"{items}/{outside}/{position}", json=move).status_code == 404
    for _ in range(2):
        assert client.put(endpoint, json=move).status_code == 204
        assert listing() == [a, c, b]
    assert listing(offset=1, limit=1) == [c]
    assert listing(tag_id=tag) == [a, c]
    assert [row["id"] for row in client.get(items).json()] == [outside, c, b, a]
    client.put(endpoint, json={**move, "after": True}).raise_for_status()
    assert listing() == [c, a, b]
    if kind == "read-later":
        state = f"{items}/{a}/state"
        client.put(state, json={"action": "archive"}).raise_for_status()
        assert listing() == [c, b]
        assert client.put(endpoint, json=move).status_code == 404
        other_move = f"{items}/{b}/{position}"
        assert client.put(other_move, json={**move, "target_id": a}).status_code == 404
        client.put(other_move, json=move).raise_for_status()
        assert listing() == [b, c]
        client.put(state, json={"action": "restore"}).raise_for_status()
        assert listing() == [b, c, a]
        client.put(other_move, json={**move, "target_id": a, "after": True}).raise_for_status()
        assert listing() == [c, a, b]
    for destination in (child, folder):
        client.patch(f"{org}/items/{b}", json={"folder_id": destination}).raise_for_status()
    assert listing() == [b, c, a]


def test_bookmark_info_edits_url_and_metadata_together(account_client):
    client = account_client
    org = "/api/organization/bookmarks"
    other = {"x-test-account": uuid4().hex}
    folder = create(client, org + "/folders", name="Reading")
    tag = create(client, org + "/tags", name="Essays")
    original = {"url": "https://example.test/old", "title": "Original"}
    bookmark = client.post("/api/bookmarks", json=original).raise_for_status().json()["bookmark"]
    duplicate = "https://example.test/duplicate"
    client.post("/api/bookmarks", json={"url": duplicate}).raise_for_status()
    url = "https://example.test/new?edition=1&lang=en#chapter-2"
    client.post("/api/bookmarks", json={"url": url}, headers=other).raise_for_status()
    info = f"/api/bookmarks/{bookmark['id']}"
    path = f"{org}/items/{bookmark['id']}"
    changes = {"url": url, "title": "Updated", "notes": "Chapter two", "folder_id": folder, "tag_ids": [tag]}
    before = client.get(info).raise_for_status().json()
    assert client.put(path, json=changes, headers=other).status_code == 404
    for invalid in ("", "ftp://example.test", "https://user@example.test/", "https://example.test/a b"):
        assert client.put(path, json={**changes, "url": invalid}).status_code == 422
    assert client.put(path, json={**changes, "url": duplicate}).status_code == 409
    assert client.put(path, json={**changes, "tag_ids": [str(uuid4())]}).status_code == 404
    assert client.get(info).json() == before
    for _ in range(2):
        client.put(path, json=changes).raise_for_status()
        assert client.get(info).json() == {**before, **changes}
    assert client.post("/api/bookmarks", json={"url": url}).json()["bookmark"]["id"] == bookmark["id"]
    assert client.post("/api/bookmarks", json=original).json()["created"]


def test_unfiled_bookmarks_follow_assignments_and_keep_tags(account_client):
    client = account_client
    root = "/api/organization/bookmarks"
    folder = create(client, f"{root}/folders", name="Research")
    tag = create(client, f"{root}/tags", name="Design")
    url = "https://example.test/save"
    original = client.post("/api/bookmarks", json={"url": url}).raise_for_status().json()
    bookmark_id = original["bookmark"]["id"]
    path = f"{root}/items/{bookmark_id}"
    other = {"x-test-account": uuid4().hex}
    client.post("/api/bookmarks", json={"url": url}, headers=other).raise_for_status()

    def unfiled(**params):
        rows = client.get("/api/bookmarks", params={"unfiled": True, **params}).raise_for_status().json()
        return [row["id"] for row in rows]

    assert unfiled() == [bookmark_id]
    assert unfiled(tag_id=tag) == []
    client.patch(path, json={"tag_ids": [tag]}).raise_for_status()
    assert unfiled(tag_id=tag) == [bookmark_id]
    client.patch(path, json={"folder_id": folder}).raise_for_status()
    assert unfiled() == []
    assert not client.post("/api/bookmarks", json={"url": url}).json()["created"]
    assert client.get("/api/bookmarks").json()[0]["folder_id"] == folder
    assert client.patch(path, json={"folder_id": None}, headers=other).status_code == 404
    client.patch(path, json={"folder_id": None}).raise_for_status()
    assert unfiled(tag_id=tag) == [bookmark_id]
    client.delete(f"/api/bookmarks/{bookmark_id}").raise_for_status()
    assert unfiled() == []
    assert len(client.get("/api/bookmarks?unfiled=true", headers=other).json()) == 1


@pytest.mark.parametrize("kind", ["bookmarks", "feeds", "read-later"])
def test_tag_names_reject_whitespace_on_create_and_rename(account_client, kind):
    base = f"/api/organization/{kind}"
    tag = create(account_client, f"{base}/tags", name="Long-reads")
    for invalid in ("Long reads", "Long\u00a0reads"):
        assert account_client.post(f"{base}/tags", json={"name": invalid}).status_code == 422
        assert account_client.put(f"{base}/tags/{tag}", json={"name": invalid}).status_code == 422
    organization = account_client.get(base).raise_for_status().json()
    assert organization["tags"] == [{"id": tag, "name": "Long-reads"}]


@pytest.mark.parametrize(("kind", "collection", "create_path"), [
    ("bookmarks", "/api/bookmarks", "/api/bookmarks"),
    ("read-later", "/api/library", "/api/library/url"),
])
def test_direct_folder_views_exclude_descendants_and_still_filter_tags(account_client, kind, collection, create_path):
    client = account_client
    base = f"/api/organization/{kind}"
    parent = create(client, f"{base}/folders", name="Parent")
    child = create(client, f"{base}/folders", name="Child", parent_id=parent)
    tag = create(client, f"{base}/tags", name="Tag")
    ids = []
    for folder in (parent, child):
        row = client.post(create_path, json={"url": f"https://example.test/{folder}"}).raise_for_status().json()
        item_id = row["bookmark"]["id"] if kind == "bookmarks" else row["id"]
        client.put(f"{base}/items/{item_id}", json={"folder_id": folder, "tag_ids": [tag]}).raise_for_status()
        ids.append(item_id)

    def listed(**params):
        return {row["id"] for row in client.get(collection, params=params).raise_for_status().json()}

    assert listed() == set(ids)
    assert listed(folder_id=parent, tag_id=tag) == set(ids)
    assert listed(folder_id=parent, tag_id=tag, include_descendants=False) == {ids[0]}
    assert listed(folder_id=child, tag_id=tag, include_descendants=False) == {ids[1]}
    assert listed(folder_id=parent, tag_id=str(uuid4()), include_descendants=False) == set()
    assert client.get(collection, headers={"x-test-account": uuid4().hex},
                      params={"folder_id": parent, "include_descendants": False}).json() == []


@pytest.mark.parametrize("kind", ["bookmarks", "feeds"])
def test_nested_folders_and_tags_are_scoped_and_filter_items(account_client, kind):
    client = account_client
    base = f"/api/organization/{kind}"
    other_kind = "feeds" if kind == "bookmarks" else "bookmarks"
    outsider = {"x-test-account": uuid4().hex}

    top = create(client, f"{base}/folders", name="Projects")
    child = create(client, f"{base}/folders", name="Reference", parent_id=top)
    leaf = create(client, f"{base}/folders", name="Archive", parent_id=child)
    another = create(client, f"{base}/folders", name="Elsewhere")
    first_tag = create(client, f"{base}/tags", name="Useful")
    second_tag = create(client, f"{base}/tags", name="Weekend")
    foreign_folder = create(client, f"/api/organization/{other_kind}/folders", name="Projects")
    foreign_tag = create(client, f"/api/organization/{other_kind}/tags", name="Useful")
    response = client.post(f"{base}/folders", json={"name": "  projects "})
    assert response.status_code == 409
    assert client.post(f"{base}/tags", json={"name": "useful"}).status_code == 409
    assert client.put(f"{base}/folders/{top}", json={"name": "Projects", "parent_id": leaf}).status_code == 409
    assert client.put(f"{base}/folders/{leaf}", headers=outsider, json={"name": "Unauthorized"}).status_code == 404
    assert client.get(base, headers=outsider).json() == {"folders": [], "tags": []}

    url = f"https://example.test/{uuid4()}"
    if kind == "bookmarks":
        saved = client.post("/api/bookmarks", json={"url": url, "title": "Organization test"})
        assert saved.status_code == 201, saved.text
        item_id = saved.json()["bookmark"]["id"]
        list_url = "/api/bookmarks"
    else:
        item_id = create(client, "/api/subscriptions", url=url)
        list_url = "/api/subscriptions"
        with Session(engine()) as db, db.begin():
            source_id = db.get(Subscription, UUID(item_id)).source_id
            db.get(FeedSource, source_id).title = "Organization test feed"
            db.add(FeedItem(source_id=source_id, external_id="organization-test", title="Organization test",
                            author="", body="Test article", sort_at=datetime.now(UTC)))
    path = f"{base}/items/{item_id}"
    assert client.put(path, headers=outsider, json={"folder_id": leaf}).status_code == 404
    assert client.put(path, json={"folder_id": foreign_folder}).status_code == 404
    assigned = client.put(path, json={"folder_id": leaf, "tag_ids": [first_tag, second_tag, first_tag]})
    assert assigned.status_code == 200, assigned.text
    assert set(assigned.json()["tag_ids"]) == {first_tag, second_tag}
    assert client.put(path, json={"tag_ids": [foreign_tag]}).status_code == 404
    assert client.delete(f"{base}/folders/{leaf}").status_code == 409

    def listed(**filters):
        return client.get(list_url, params=filters).raise_for_status().json()

    assert [row["id"] for row in listed(folder_id=top, tag_id=first_tag)] == [item_id]
    assert [row["id"] for row in listed(folder_id=top, tag_id=[first_tag, second_tag, first_tag])] == [item_id]
    assert listed(folder_id=top, tag_id=[first_tag, foreign_tag]) == []
    assert listed(folder_id=another) == []
    assert listed(folder_id=foreign_folder) == []
    assert listed(tag_id=foreign_tag) == []
    assert client.get(list_url, headers=outsider, params={"folder_id": top}).json() == []
    if kind == "feeds":
        query = {"folder_id": top, "tag_id": [first_tag, second_tag], "subscription_id": item_id}
        items = client.get("/api/feed-items", params=query).raise_for_status().json()["items"]
        assert [row["title"] for row in items] == ["Organization test"]
        assert client.get("/api/feed-items/new-count", params={"after": "2020-01-01T00:00:00Z", **query}).json() == {"count": 1}
        assert client.get("/api/feed-items/new-count", params={
            "after": "2020-01-01T00:00:00Z", **query, "tag_id": [first_tag, foreign_tag],
        }).json() == {"count": 0}
        assert client.get("/api/feed-items", params={**query, "tag_id": foreign_tag}).json()["items"] == []

    response = client.put(f"{base}/folders/{child}", json={"name": "Moved", "parent_id": another})
    assert response.status_code == 200
    assert listed(folder_id=top) == []
    assert [row["id"] for row in listed(folder_id=another)] == [item_id]
    assert client.put(f"{base}/tags/{first_tag}", json={"name": "Research"}).status_code == 200
    assert client.delete(f"{base}/tags/{second_tag}").status_code == 204
    assert listed(tag_id=first_tag)[0]["tag_ids"] == [first_tag]
    assert listed(tag_id=[first_tag, second_tag]) == []

    assert client.put(path, json={"folder_id": None, "tag_ids": []}).status_code == 200
    assert listed(folder_id=leaf) == []
    assert client.delete(f"{base}/folders/{leaf}").status_code == 204
    if kind == "bookmarks":
        assert client.delete(f"/api/bookmarks/{item_id}").status_code == 204
    else:
        assert client.delete(f"/api/subscriptions/{item_id}").status_code == 204
