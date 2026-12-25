"""Bounded HTTP fetching and RSS/Atom normalization for the worker."""

import asyncio
import hashlib
import ipaddress
import re
import socket
from bisect import bisect_left
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from itertools import accumulate, pairwise

import feedparser
import httpx
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

from .config import settings

MAX_BODY_MIB = 8
MAX_BODY = MAX_BODY_MIB * 1024 * 1024
REDIRECTS = {301, 302, 303, 307, 308}
FEED_TYPES = {"application/rss+xml", "application/atom+xml"}
# Transition mechanisms can encode a second, potentially local, destination.
TRANSITION_NETWORKS = tuple(map(ipaddress.ip_network, ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")))


class FeedError(Exception):
    pass


class DownloadTooLarge(FeedError):
    def __init__(self):
        super().__init__(f"The response exceeds the {MAX_BODY_MIB} MiB download limit.")


class PublisherHTTPError(FeedError):
    def __init__(self, status: int):
        self.status = status
        super().__init__(f"The publisher returned HTTP {status}.")


class OriginBusy(Exception):
    pass


def feed_url(value: str) -> httpx.URL:
    value = value.strip()
    if len(value.encode()) > 2048 or "\\" in value or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise FeedError("Enter a valid HTTP or HTTPS URL.")
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        raise FeedError("Enter a valid HTTP or HTTPS URL.") from None
    if (url.scheme not in {"http", "https"} or not url.host or url.userinfo
        or url.port not in {None, 443 if url.scheme == "https" else 80} or "%" in url.host):
        raise FeedError("Use a public HTTP or HTTPS URL with the default port and no credentials.")
    return url.copy_with(fragment=None)


def public_ip(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return False
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and not getattr(address, "is_site_local", False)
            and not any(address in network for network in TRANSITION_NETWORKS))


async def resolve(url: httpx.URL) -> list[str]:
    # A public CDN address can still route to our own app or identity service.
    # Apply the same suffix rule to every redirect before resolving or dialing.
    hostname = url.raw_host.decode("ascii").lower().rstrip(".")
    domains = (value.strip().lower().strip(".") for value in settings().feed_fetch_blocked_domains.split(","))
    if any(domain and (hostname == domain or hostname.endswith("." + domain)) for domain in domains):
        raise FeedError("This domain is not available for server-side fetching.")
    try:
        answers = await asyncio.get_running_loop().getaddrinfo(
            url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except OSError:
        raise FeedError("The feed host could not be resolved.") from None
    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses or not all(map(public_ip, addresses)):
        raise FeedError("The feed host must resolve only to public addresses.")
    return sorted(addresses, key=lambda address: ":" in address)[:4]


@dataclass
class Download:
    url: httpx.URL
    status: int
    headers: httpx.Headers
    body: bytes


async def request(url: httpx.URL, headers: dict[str, str]) -> Download:
    addresses = await resolve(url)
    host = url.netloc.decode("ascii")
    request_headers = {
        "Host": host, "User-Agent": "Reader Station/0.2 (RSS and Atom reader)",
        "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml, text/html, */*;q=0.5",
        "Accept-Encoding": "identity", **headers,
    }
    for address in addresses:
        # Dial the checked IP directly while retaining the publisher's HTTP host and TLS identity.
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5, connect=2), trust_env=False) as client:
                async with client.stream(
                    "GET", url.copy_with(host=address), headers=request_headers,
                    extensions={"sni_hostname": url.raw_host.decode("ascii")},
                ) as response:
                    body = bytearray()
                    if response.status_code == 200:
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise FeedError("The server returned an unsupported content encoding.")
                        declared = response.headers.get("content-length", "")
                        if declared.isascii() and declared.isdecimal():
                            digits = declared.lstrip("0")
                            if len(digits) > len(str(MAX_BODY)) or int(digits or "0") > MAX_BODY:
                                raise DownloadTooLarge()
                        async for chunk in response.aiter_raw():
                            if len(body) + len(chunk) > MAX_BODY:
                                raise DownloadTooLarge()
                            body.extend(chunk)
                    return Download(url, response.status_code, response.headers, bytes(body))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    raise FeedError("The feed server could not be reached securely.")


async def download(url: httpx.URL, cached_url: str | None, validators: dict[str, str], origin_lock,
                   *, accept: str | None = None) -> Download:
    for _ in range(6):
        headers = dict(validators) if str(url) == cached_url else {}
        if accept:
            headers["Accept"] = accept
        async with origin_lock(url.raw_host.decode("ascii")):
            result = await request(url, headers)
        if result.status not in REDIRECTS:
            if result.status not in {200, 304}:
                raise PublisherHTTPError(result.status)
            return result
        location = result.headers.get("location")
        if not location:
            raise FeedError("The publisher returned a redirect without a destination.")
        destination = feed_url(str(url.join(location)))
        if url.scheme == "https" and destination.scheme != "https":
            raise FeedError("The publisher redirected from HTTPS to HTTP.")
        url = destination
    raise FeedError("The feed redirected too many times.")


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden += 1
        if tag in {"br", "p", "div", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.hidden:
            self.hidden -= 1
        if tag in {"p", "div", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value: str, limit: int, html: bool = True) -> str:
    if html:
        parser = Text()
        parser.feed(value)
        parser.close()
        value = "".join(parser.parts)
    return re.sub(r"\n{3,}", "\n\n", value.replace("\x00", "")).strip()[:limit]


class Discovery(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if (tag == "link" and "alternate" in (fields.get("rel") or "").lower().split()
            and (fields.get("type") or "").split(";")[0].strip().lower() in FEED_TYPES and fields.get("href")):
            if len(self.links) < 10:
                self.links.append(fields["href"])


def article_url(base: httpx.URL, value: str | None) -> str | None:
    if not value or "\\" in value or any(ord(c) <= 32 or ord(c) == 127 for c in value.strip()):
        return None
    try:
        url = base.join(value.strip())
    except (httpx.InvalidURL, ValueError):
        return None
    if url.scheme in {"http", "https"} and url.host and not url.userinfo and len(str(url).encode()) <= 2048:
        return str(url)
    return None


def image_url(base: httpx.URL, value: str | None) -> str | None:
    candidate = article_url(base, value)
    if not candidate:
        return None
    url = httpx.URL(candidate)
    host = url.host.rstrip(".").lower()
    if (url.scheme != "https" or url.port not in {None, 443}
        or not re.search(r"\.[a-z][a-z0-9-]*$", host)
        or host.rsplit(".", 1)[-1] in {"localhost", "local", "internal", "test", "invalid", "onion", "lan", "home", "corp"}):
        return None
    return str(url.copy_with(fragment=None))


class ArticleMarkup(Text):
    def __init__(self, base: httpx.URL):
        super().__init__()
        self.base = base
        self.images = {}

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag != "img" or self.hidden or len(self.images) >= 12:
            return
        fields = dict(attrs)
        if "hidden" in fields or any((fields.get(name) or "").strip() in {"0", "1", "1px"} for name in ("width", "height")):
            return
        url = image_url(self.base, fields.get("src"))
        if url:
            self.images.setdefault(url, (len(self.parts), plain(fields.get("alt") or "", 300, html=False)))


def article_content(base: httpx.URL, content: dict) -> tuple[str, list[dict]]:
    value = content.get("value", "")
    if content.get("type") == "text/plain":
        return plain(value, 100_000, html=False), []
    markup = ArticleMarkup(base)
    markup.feed(value)
    markup.close()
    raw = "".join(markup.parts)
    body = plain(raw, 100_000, html=False)
    if not markup.images:
        return body, []

    # Place images after nearby text without changing the paragraphs used for reading progress.
    parts = list(accumulate(map(len, markup.parts), initial=0))
    boundaries = [0, *(match.end() for match in re.finditer(r"\n[\t ]*\n+", raw)), len(raw)]
    starts = [start + len(raw[start:end]) - len(raw[start:end].lstrip())
              for start, end in pairwise(boundaries) if raw[start:end].strip()]
    visible = len(re.split(r"\n[\t ]*\n+", body)) if body else 0
    images = []
    for url, (part, alt) in markup.images.items():
        after = bisect_left(starts, parts[part])
        if after <= visible:
            images.append({"url": url, "alt": alt, "after_paragraph": after})
    return body, images


@dataclass
class Entry:
    external_id: str
    title: str
    author: str
    url: str | None
    body: str
    published_at: datetime | None
    thumbnail_url: str | None
    images: list[dict]


def attached_image(base: httpx.URL, item: feedparser.FeedParserDict) -> str | None:
    candidates = []
    for media in (*item.get("media_content", []), *item.get("enclosures", [])):
        if media.get("medium") == "image" or media.get("type", "").lower().startswith("image/"):
            candidates.append(media.get("url") or media.get("href"))
    candidates.extend(media.get("url") for media in item.get("media_thumbnail", []))
    return next((url for value in candidates if (url := image_url(base, value))), None)


@dataclass
class ParsedFeed:
    kind: str
    title: str
    entries: list[Entry]
    icon: str | None


def parse(downloaded: Download) -> ParsedFeed:
    try:
        root = fromstring(downloaded.body, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ParseError, DefusedXmlException, ValueError):
        raise FeedError("The response is not well-formed RSS or Atom XML.") from None
    if root.tag not in {"rss", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF", "{http://www.w3.org/2005/Atom}feed"}:
        raise FeedError("The response is not an RSS or Atom feed.")
    headers = {"content-location": str(downloaded.url)}
    # The XML was already parsed with DTDs disabled. Passing bytes keeps all requests in this module.
    parsed = feedparser.parse(downloaded.body, response_headers=headers)
    if parsed.version.startswith("atom"):
        kind = "atom"
    elif parsed.version.startswith("rss"):
        kind = "rss"
    else:
        raise FeedError("The response is not a recognized RSS or Atom feed.")
    entries = {}
    for item in parsed.entries[:500]:
        url = article_url(downloaded.url, item.get("link"))
        title = plain(item.get("title", ""), 500, item.get("title_detail", {}).get("type") != "text/plain")
        content = next((part for part in item.get("content", []) if part.get("value") and
                        part.get("type") in {"text/plain", "text/html", "application/xhtml+xml"}), None)
        summary = item.get("summary_detail") or {}
        body, images = article_content(downloaded.url, content or summary)
        if not images and content and summary.get("value") != content.get("value"):
            _, summary_images = article_content(downloaded.url, summary)
            if summary_images:
                images = [{**summary_images[0], "after_paragraph": 0}]
        if not images and (attachment := attached_image(downloaded.url, item)):
            images = [{"url": attachment, "alt": "", "after_paragraph": 0}]
        stamp = item.get("published_parsed") or item.get("updated_parsed")
        try:
            published_at = datetime(*stamp[:6], tzinfo=UTC) if stamp else None
        except ValueError:
            published_at = None
        identity = item.get("id") or url or "\0".join((item.get("published", ""), title, body))
        if not (title or body or url or images):
            continue
        key = hashlib.sha256(identity.encode()).hexdigest()
        entries.setdefault(key, Entry(key, title or "Untitled article", plain(item.get("author", ""), 300),
                                      url, body, published_at, images[0]["url"] if images else None, images))
    title = plain(parsed.feed.get("title", ""), 300, parsed.feed.get("title_detail", {}).get("type") != "text/plain")
    icon = parsed.feed.get("icon")
    image = parsed.feed.get("image")
    if not icon and isinstance(image, dict) and image.get("width") and image["width"] == image.get("height"):
        icon = image.get("href")
    icon = image_url(downloaded.url, icon) if isinstance(icon, str) else None
    return ParsedFeed(kind, title or downloaded.url.host, list(entries.values()), icon)


async def fetch(requested_url: str, poll_url: str | None, cached_url: str | None, validators: dict[str, str], origin_lock):
    try:
        async with asyncio.timeout(25):
            start = feed_url(poll_url or requested_url)
            result = await download(start, cached_url, validators, origin_lock)
            if result.status == 304:
                if str(result.url) != cached_url or not validators:
                    raise FeedError("The publisher returned an unexpected empty response.")
                return result, None, None
            media_type = result.headers.get("content-type", "").lower()
            if not poll_url and ("text/html" in media_type or result.body.lstrip()[:20].lower().startswith(b"<!doctype html")):
                markup = Discovery()
                markup.feed(result.body.decode("utf-8", errors="replace"))
                for link in markup.links[:3]:
                    try:
                        candidate = feed_url(str(result.url.join(link)))
                        if result.url.scheme == "https" and candidate.scheme != "https":
                            continue
                        candidate_result = await download(candidate, None, {}, origin_lock)
                        return candidate_result, parse(candidate_result), str(candidate)
                    except FeedError:
                        continue
                raise FeedError("No usable RSS or Atom feed was advertised. Try its direct feed URL.")
            return result, parse(result), poll_url
    except (TimeoutError, httpx.HTTPError, httpx.InvalidURL):
        raise FeedError("The feed download did not complete. Reader Station will retry.") from None
