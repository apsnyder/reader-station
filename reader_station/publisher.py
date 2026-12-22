import asyncio
import re
from typing import Literal

import httpx
from lxml import etree, html
from pydantic import BaseModel, Field
from trafilatura import bare_extraction
from trafilatura.xml import xmltotxt

from .feed_fetch import article_url, download, feed_url

PAYWALL = re.compile(r'"isAccessibleForFree"\s*:\s*(?:false|"false")\s*[,}]', re.I)
MAX_TEXT = 100_000
ReaderTag = Literal[
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote",
    "pre", "code", "strong", "em", "u", "del", "sub", "sup", "a", "br",
]


class ReaderNode(BaseModel):
    tag: ReaderTag
    children: list[str | ReaderNode] = Field(default_factory=list)
    href: str | None = None


class ExtractedPage(BaseModel):
    body: str
    content: list[str | ReaderNode]
    title: str | None = None


async def fetch_page(url: str, origin_lock):
    # Reuse the feed transport's limits and public-address checks for every redirect.
    async with asyncio.timeout(20):
        result = await download(feed_url(url), None, {}, origin_lock, accept="text/html, application/xhtml+xml")
    content_type = result.headers.get("content-type", "").partition(";")[0].strip().lower()
    if content_type not in {"text/html", "application/xhtml+xml"}:
        return None
    return extract_page(result.body, result.url)


def extract_page(raw: bytes, url: httpx.URL | None = None) -> ExtractedPage | None:
    try:
        tree = html.document_fromstring(raw, parser=html.HTMLParser(no_network=True, huge_tree=False))
    except etree.ParserError:
        return None
    if any(PAYWALL.search(script) for script in tree.xpath('//script[@type="application/ld+json"]/text()')):
        return None
    title = " ".join(tree.xpath("string(//title)").split())[:300] or None
    article = bare_extraction(
        tree, url=str(url) if url else None, output_format="xml",
        include_comments=False, include_tables=False, include_formatting=True, include_links=True,
    )
    if article is None or article.body is None:
        return None
    refs = list(article.body.iter("ref"))
    for ref in refs:
        href = article_url(url, ref.get("target")) if url is not None else None
        if href:
            ref.set("target", href)
        else:
            ref.attrib.pop("target", None)
    content = reader_nodes(article.body)
    for ref in refs:
        # The plain-text serializer emits Markdown for links even with formatting off.
        ref.tag = "hi"
    body = "\n\n".join(line.strip() for line in xmltotxt(article.body, include_formatting=False).splitlines() if line.strip())
    if len(body) < 200:
        return None
    return ExtractedPage(body=body[:MAX_TEXT], content=content, title=title)


def reader_nodes(root: etree._Element) -> list[str | ReaderNode]:
    remaining = MAX_TEXT
    nodes_left = 5000
    blocks = {"p": "p", "quote": "blockquote", "code": "pre", "item": "li", "lb": "br"}
    inline = {"#b": "strong", "#i": "em", "#t": "code", "#u": "u", "#sub": "sub", "#sup": "sup"}

    def text(value: str | None):
        nonlocal remaining
        if not value or not remaining:
            return []
        clipped = value.replace("\x00", "")[:remaining]
        remaining -= len(clipped)
        return [clipped] if clipped else []

    def walk(element: etree._Element, depth: int) -> list[str | ReaderNode]:
        nonlocal nodes_left
        if depth >= 24 or not remaining or not nodes_left:
            return []
        nodes_left -= 1
        tag = blocks.get(element.tag)
        rendition = element.get("rend", "")
        href = None
        if element.tag == "head":
            tag = rendition if rendition in {"h1", "h2", "h3", "h4", "h5", "h6"} else "h2"
        elif element.tag == "quote" and rendition == "pre":
            tag = "pre"
        elif element.tag == "code" and element.getparent().tag in {"p", "head", "item", "hi", "ref"}:
            tag = "code"
        elif element.tag == "list":
            tag = "ol" if rendition == "ol" else "ul"
        elif element.tag == "hi":
            tag = inline.get(rendition)
        elif element.tag == "ref":
            href = element.get("target")
            tag = "a" if href else None
        elif tag is None and element.tag not in {"body", "div", "hi", "ref"}:
            return []
        if tag == "pre":
            return [ReaderNode(tag="pre", children=text("".join(element.itertext())))]
        children: list[str | ReaderNode] = text(element.text)
        for child in element:
            if not remaining or not nodes_left:
                break
            children.extend(walk(child, depth + 1))
            children.extend(text(child.tail))
        return [ReaderNode(tag=tag, children=children, href=href)] if tag else children

    return walk(root, 0)
