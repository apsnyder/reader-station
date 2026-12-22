from uuid import uuid4

from pydantic import SecretStr

from reader_station.config import settings

CATALOG = "/api/feed-catalog"
WSJ_WORLD = "https://feeds.content.dowjones.io/public/rss/RSSWorldNews"
WSJ_MARKETS = "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"


def test_seed_search_and_personal_recommendations(account_client):
    client = account_client
    assert len(client.get(CATALOG, params={"limit": 100, "offset": 100}).raise_for_status().json()["feeds"]) == 100
    assert client.get(CATALOG, params={"q": "financial times"}).raise_for_status().json()["feeds"][0]["name"] == "Financial Times"
    domain = client.get(CATALOG, params={"q": "https://www.wsj.com/world"}).raise_for_status().json()
    assert WSJ_WORLD in {feed["url"] for feed in domain["feeds"]}

    client.post("/api/bookmarks", json={"url": "https://wsj.com/some-article"}).raise_for_status()
    client.post("/api/subscriptions", json={"url": WSJ_WORLD}).raise_for_status()
    recommendations = client.get(CATALOG + "/recommendations").raise_for_status().json()
    assert recommendations["bookmark_sites"][0]["domain"] == "wsj.com"
    assert recommendations["publisher_sites"][0]["domain"] == "wsj.com"
    for group in ["bookmarks", "publishers"]:
        assert WSJ_MARKETS in {feed["url"] for feed in recommendations[group]}
        assert WSJ_WORLD not in {feed["url"] for feed in recommendations[group]}

    other = {"x-test-account": uuid4().hex}
    other_results = client.get(CATALOG + "/recommendations", headers=other).raise_for_status().json()
    assert all(not entries for group, entries in other_results.items() if group != "for_you")
    assert len(other_results["for_you"]) == 10
    assert len(recommendations["for_you"]) == 10
    assert all(feed["url"] != WSJ_WORLD for feed in recommendations["for_you"])
    assert all(set(feed["keywords"]) & {"wall street journal", "wsj", "news", "world", "politics"}
               for feed in recommendations["for_you"])
    assert recommendations["for_you"] != other_results["for_you"]
    account_results = client.get(CATALOG, params={"q": "wsj.com"}).raise_for_status().json()
    other_results = client.get(CATALOG, params={"q": "wsj.com"}, headers=other).raise_for_status().json()
    assert [row["url"] for row in account_results["feeds"]] == [row["url"] for row in other_results["feeds"]]
    assert any(row["subscription_id"] for row in account_results["feeds"])
    assert all(row["subscription_id"] is None for row in other_results["feeds"])


def test_catalog_maintenance_is_global_and_requires_its_own_token(account_client, monkeypatch):
    client = account_client
    token = uuid4().hex
    monkeypatch.setattr(settings(), "feed_catalog_token", SecretStr(token))
    feed = {
        "url": "https://catalog.example.org/atom.xml", "website": "https://catalog.example.org/",
        "name": "Example Catalog Feed", "description": "Independent testing articles.", "kind": "atom",
        "keywords": ["sample catalog keyword"],
    }
    assert client.put(CATALOG, json={"upsert": [feed]}).status_code == 401
    assert client.put(CATALOG, json={"upsert": [feed]}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    authorized = {"Authorization": f"Bearer {token}"}
    assert client.put(CATALOG, json={"upsert": [feed]}, headers={**authorized, "Origin": "https://other.example"}).status_code == 403
    assert client.put(CATALOG, json={"upsert": [{**feed, "url": "http://127.0.0.1/rss"}]}, headers=authorized).status_code == 422

    assert client.put(CATALOG, json={"upsert": [feed]}, headers=authorized).raise_for_status().json() == {
        "upserted": 1, "removed": 0,
    }
    updated = {**feed, "name": "Updated Example Catalog Feed"}
    client.put(CATALOG, json={"upsert": [updated]}, headers=authorized).raise_for_status()
    another_account = {"x-test-account": uuid4().hex}
    search = client.get(CATALOG, params={"q": "sample catalog keyword"}, headers=another_account).raise_for_status().json()
    assert [entry["name"] for entry in search["feeds"]] == [updated["name"]]
    assert client.put(CATALOG, json={"remove": [feed["url"]]}, headers=authorized).raise_for_status().json()["removed"] == 1
    assert client.get(CATALOG, params={"q": "sample catalog keyword"}).raise_for_status().json()["feeds"] == []


def test_add_with_folder_and_tags_preserves_existing_organization(account_client):
    client = account_client
    for kind, endpoint in [("feeds", "/api/subscriptions"), ("bookmarks", "/api/bookmarks")]:
        folder = client.post(f"/api/organization/{kind}/folders", json={"name": "Business"}).raise_for_status().json()["id"]
        tags = [client.post(f"/api/organization/{kind}/tags", json={"name": label}).raise_for_status().json()["id"]
                for label in ("Markets", "News")]
        url = f"https://catalog.example.org/{kind}.xml"
        rejected = client.post(endpoint, json={"url": url, "organization": {"folder_id": str(uuid4())}})
        assert rejected.status_code == 404
        first = client.post(endpoint, json={"url": url, "organization": {"folder_id": folder, "tag_ids": tags[:1]}})
        assert first.status_code == 201
        repeated = client.post(endpoint, json={"url": url, "organization": {"tag_ids": tags[1:]}})
        assert repeated.status_code == 200
        result = repeated.json() if kind == "feeds" else repeated.json()["bookmark"]
        assert result["folder_id"] == folder
        assert set(result["tag_ids"]) == set(tags)


def test_patch_organization_adds_tags_without_resubscribing(account_client):
    client = account_client
    folder = client.post("/api/organization/feeds/folders", json={"name": "Research"}).raise_for_status().json()["id"]
    tags = [client.post("/api/organization/feeds/tags", json={"name": name}).raise_for_status().json()["id"]
            for name in ("First", "Second")]
    subscription = client.post("/api/subscriptions", json={
        "url": WSJ_WORLD, "organization": {"folder_id": folder, "tag_ids": tags[:1]},
    }).raise_for_status().json()
    path = f"/api/organization/feeds/items/{subscription['id']}"
    assert client.patch(path, json={"tag_ids": tags[1:]}, headers={
        "x-test-account": uuid4().hex,
    }).status_code == 404
    result = client.patch(path, json={"tag_ids": tags[1:]}).raise_for_status().json()
    assert result["folder_id"] == folder
    assert set(result["tag_ids"]) == set(tags)
    client.delete(f"/api/subscriptions/{subscription['id']}").raise_for_status()
    assert client.patch(path, json={"tag_ids": tags}).status_code == 404
