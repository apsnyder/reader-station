import asyncio
import socket
from contextlib import asynccontextmanager

import httpx
import pytest

from reader_station import feed_fetch


@asynccontextmanager
async def allow_origin(_host):
    yield


def test_atom_preserves_identity_links_and_text():
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.com/">
      <title>Test Atom</title><icon>/app-icon.png</icon>
      <entry><id>urn:test:one</id><title>First</title><link href="article?part=1&amp;part=2"/>
      <updated>2026-01-02T01:02:03Z</updated><summary>Short</summary>
      <content type="html">&lt;p&gt;Full article.&lt;/p&gt;&lt;script&gt;hidden()&lt;/script&gt;</content>
      </entry>
      <entry><id>urn:test:one</id><title>Duplicate</title></entry>
      <entry><id>urn:test:other</id><title>First</title><link href="javascript:bad()"/></entry>
    </feed>"""
    downloaded = feed_fetch.Download(httpx.URL("https://example.com/feed"), 200, httpx.Headers(), xml)
    feed = feed_fetch.parse(downloaded)
    assert (feed.kind, feed.title) == ("atom", "Test Atom")
    assert feed.icon == "https://example.com/app-icon.png"
    entries = feed.entries
    assert len(entries) == 2
    assert entries[0].url == "https://example.com/article?part=1&part=2"
    assert entries[0].body == "Full article."
    assert entries[0].published_at.isoformat() == "2026-01-02T01:02:03+00:00"
    assert entries[1].url is None
    assert entries[0].external_id != entries[1].external_id


def test_rss_rejects_xml_with_a_dtd():
    xml = b'<!DOCTYPE rss [<!ENTITY external SYSTEM "file:///not-a-feed">]><rss version="2.0"/>'
    downloaded = feed_fetch.Download(httpx.URL("https://example.com/feed"), 200, httpx.Headers(), xml)
    with pytest.raises(feed_fetch.FeedError, match="well-formed"):
        feed_fetch.parse(downloaded)


@pytest.mark.parametrize(("entry", "expected"), [
    ('<media:thumbnail url="/preview.jpg"/>', "https://example.com/preview.jpg"),
    ('<enclosure url="https://cdn.example.com/image.png" type="image/png" length="500"/>',
     "https://cdn.example.com/image.png"),
    ('<enclosure url="https://example.com/episode.mp3" type="audio/mpeg" length="100"/>', None),
    ('<media:thumbnail url="http://example.com/insecure.png"/>', None),
])
def test_image_metadata_is_normalized_without_fetching(entry, expected):
    xml = f"""<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
        <channel><title>Example</title><item><guid>sample</guid><title>Article</title>{entry}</item></channel>
        </rss>""".encode()
    downloaded = feed_fetch.Download(httpx.URL("https://example.com/feed"), 200, httpx.Headers(), xml)
    parsed = feed_fetch.parse(downloaded).entries[0]
    assert parsed.thumbnail_url == expected
    assert parsed.images == ([{"url": expected, "alt": "", "after_paragraph": 0}] if expected else [])


def test_inline_rss_images_keep_their_order_and_supply_the_thumbnail():
    xml = b"""<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Example</title>
      <item><guid>sample</guid><title>Article</title>
      <media:thumbnail url="https://example.com/small.jpg"/>
      <content:encoded><![CDATA[
        <p>Before the first image.</p>
        <img src="https://example.com/pixel.gif" width="1" height="1"/>
        <img src="https://127.0.0.1/private.png"/>
        <img src="/images/first.jpg" alt="First &amp; only"/>
        <p>Between the images.</p>
        <img src="https://cdn.example.com/second.jpg" alt="Second"/>
        <img src="/images/first.jpg#duplicate"/>
        <p>After the images.</p>
      ]]></content:encoded>
      </item></channel></rss>"""
    downloaded = feed_fetch.Download(httpx.URL("https://example.com/feed"), 200, httpx.Headers(), xml)
    entry = feed_fetch.parse(downloaded).entries[0]
    assert entry.thumbnail_url == "https://example.com/images/first.jpg"
    assert entry.images == [
        {"url": entry.thumbnail_url, "alt": "First & only", "after_paragraph": 1},
        {"url": "https://cdn.example.com/second.jpg", "alt": "Second", "after_paragraph": 2},
    ]
    assert [part.strip() for part in entry.body.split("\n\n") if part.strip()] == [
        "Before the first image.", "Between the images.", "After the images.",
    ]


@pytest.mark.parametrize("address", ["127.0.0.1", "10.20.0.1", "169.254.169.254", "192.0.2.1",
                                    "224.0.0.1", "::1", "::ffff:8.8.8.8", "64:ff9b::a00:1"])
def test_only_public_addresses_can_be_contacted(address):
    assert not feed_fetch.public_ip(address)


def test_mixed_dns_answers_are_rejected_before_connect(monkeypatch):
    async def check():
        async def answer(*args, **kwargs):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443)),
            ]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", answer)
        with pytest.raises(feed_fetch.FeedError, match="public addresses"):
            await feed_fetch.resolve(httpx.URL("https://example.com"))
    asyncio.run(check())


def test_validators_are_only_sent_to_the_validated_feed(monkeypatch):
    visited = []

    async def request(url, headers):
        visited.append((str(url), headers))
        if url.host == "example.com":
            return feed_fetch.Download(url, 302, httpx.Headers({"Location": "https://example.org/feed"}), b"")
        return feed_fetch.Download(url, 304, httpx.Headers(), b"")

    monkeypatch.setattr(feed_fetch, "request", request)
    downloaded, data, discovery = asyncio.run(feed_fetch.fetch(
        "https://example.com/rss", None, "https://example.org/feed", {"If-None-Match": '"1"'}, allow_origin,
    ))
    assert downloaded.status == 304
    assert data is discovery is None
    assert visited == [("https://example.com/rss", {}), ("https://example.org/feed", {"If-None-Match": '"1"'})]


def test_redirect_target_is_validated_before_network_access(monkeypatch):
    original = feed_fetch.request

    async def redirect(url, headers):
        if url.host == "example.com":
            return feed_fetch.Download(url, 302, httpx.Headers({"Location": "https://127.0.0.1/feed"}), b"")
        return await original(url, headers)

    monkeypatch.setattr(feed_fetch, "request", redirect)
    with pytest.raises(feed_fetch.FeedError, match="public addresses"):
        asyncio.run(feed_fetch.fetch("https://example.com/rss", None, None, {}, allow_origin))


@pytest.mark.parametrize("size_mib", [3, 9])
def test_streamed_feed_download_is_bounded_at_eight_mib(monkeypatch, size_mib):
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            chunk = b"x" * (1024 * 1024)
            for _ in range(size_mib):
                yield chunk

    async def resolve(_url):
        return ["1.1.1.1"]

    client = httpx.AsyncClient
    monkeypatch.setattr(feed_fetch, "resolve", resolve)
    monkeypatch.setattr(feed_fetch.httpx, "AsyncClient", lambda **options: client(
        **options, transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Stream())),
    ))
    fetch = feed_fetch.request(httpx.URL("https://example.org/feed"), {})
    if size_mib <= 8:
        assert len(asyncio.run(fetch).body) == size_mib * 1024 * 1024
    else:
        with pytest.raises(feed_fetch.DownloadTooLarge, match="8 MiB"):
            asyncio.run(fetch)


def test_configured_domains_are_excluded_before_dns(monkeypatch):
    from reader_station.config import settings

    async def check():
        async def dns_should_not_run(*_args, **_kwargs):
            pytest.fail("Protected hostname should be rejected before DNS")

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns_should_not_run)
        monkeypatch.setattr(settings(), "feed_fetch_blocked_domains", "trusted.example, Other.Example.")
        for host in ("trusted.example", "service.trusted.example", "OTHER.example."):
            with pytest.raises(feed_fetch.FeedError, match="not available"):
                await feed_fetch.resolve(httpx.URL("https://" + host))

    asyncio.run(check())


def test_large_declared_response_does_not_read_the_body(monkeypatch):
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            pytest.fail("The headers are sufficient to reject the download")
            yield b""

    async def resolve(_url):
        return ["1.1.1.1"]

    client = httpx.AsyncClient
    monkeypatch.setattr(feed_fetch, "resolve", resolve)
    monkeypatch.setattr(feed_fetch.httpx, "AsyncClient", lambda **options: client(
        **options, transport=httpx.MockTransport(lambda request: httpx.Response(
            200, headers={"Content-Length": str(feed_fetch.MAX_BODY + 1)}, stream=Stream()
        )),
    ))
    with pytest.raises(feed_fetch.DownloadTooLarge):
        asyncio.run(feed_fetch.request(httpx.URL("https://example.org/feed"), {}))
