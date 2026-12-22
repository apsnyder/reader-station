import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest

from reader_station import feed_fetch
from reader_station.publisher import extract_page, fetch_page


TEXT = "The observatory opened after its six year restoration. Local astronomers led the evening program and described how they track variable stars. The team will publish its measurements after each clear night."
HTML = f"""<html><body><nav>Account settings</nav><main><article>
<p>{TEXT}</p><p>The first group viewed the eastern horizon. Their notes describe the seeing conditions and record the temperature as the dome opened.</p>
<script>unsafe()</script></article></main></body></html>""".encode()


def test_extracts_article_text_and_respects_declared_access():
    page = extract_page(HTML)
    assert page is not None
    body = page.body
    assert TEXT in body
    assert "\n\n" in body
    assert "Account settings" not in body and "unsafe()" not in body
    gated = HTML.replace(b"<article>", b'<article><script type="application/ld+json">{"isAccessibleForFree": false}</script>')
    assert extract_page(gated) is None


def test_publisher_fetch_reuses_redirect_address_guards(monkeypatch):
    real_request = feed_fetch.request

    async def request(url, headers):
        if url.host == "example.org":
            return feed_fetch.Download(url, 302, httpx.Headers({"Location": "https://127.0.0.1/article"}), b"")
        return await real_request(url, headers)

    @asynccontextmanager
    async def lock(_host):
        yield

    monkeypatch.setattr(feed_fetch, "request", request)
    with pytest.raises(feed_fetch.FeedError, match="public addresses"):
        asyncio.run(fetch_page("https://example.org/article", lock))


def test_extracts_nested_structure_and_only_public_web_links():
    rich = HTML.replace(b"<script>unsafe()</script>", b"""
        <h2>Observation plan</h2>
        <ol><li>Find <strong>dark</strong> skies<ul><li>Bring a red lamp.</li></ul></li>
            <li>Look <a href="/maps">at the map</a>.</li></ol>
        <p>Check the weather forecast before you leave home and bring warm clothing with you.
            Follow the <a href="javascript:alert(1)">posted directions</a> as you approach the observatory.</p>
        <blockquote><p>First quoted paragraph.</p><p>Second quoted paragraph.</p></blockquote>
        <pre><code>a = 1
b = 2</code></pre>
        <script>unsafe()</script>
    """)
    page = extract_page(rich, httpx.URL("https://example.org/article"))
    assert page is not None
    nodes = [node for node in page.content if not isinstance(node, str)]
    assert [node.tag for node in nodes] == ["p", "p", "h2", "ol", "p", "blockquote", "pre"]
    ordered = nodes[3]
    assert ordered.children[0].children[1].tag == "strong"
    assert ordered.children[0].children[-1].tag == "ul"
    assert ordered.children[1].children[1].href == "https://example.org/maps"
    assert "Look at the map" in page.body and "https://example.org/maps" not in page.body
    assert len(nodes[5].children) == 2
    assert nodes[6].children == ["a = 1\nb = 2"]
    payload = page.model_dump_json()
    assert "javascript:" not in payload and "unsafe()" not in payload
