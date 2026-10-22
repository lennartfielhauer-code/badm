"""Crawls a website (same domain only) and extracts readable text per page."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, asdict
from urllib.parse import urljoin, urldefrag, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "SiteChatbotCrawler/0.1 (+uni project)"
SKIP_EXT = re.compile(
    r"\.(jpg|jpeg|png|gif|svg|webp|ico|pdf|zip|mp4|mp3|webm|css|js|json|xml|woff2?|ttf)$", re.I
)
NOISE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "header", "aside"]


@dataclass
class Page:
    url: str
    title: str
    lang: str
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


def _same_site(url: str, root_host: str) -> bool:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return host == root_host


def _normalize(url: str) -> str:
    url, _ = urldefrag(url)
    return url.rstrip("/") or url


def _extract(html: str, url: str) -> tuple[Page, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    links = [urljoin(url, a["href"]) for a in soup.find_all("a", href=True)]

    title = (soup.title.string or "").strip() if soup.title else ""
    html_tag = soup.find("html")
    lang = (html_tag.get("lang", "") if html_tag else "")[:2].lower()

    for tag in soup(NOISE_TAGS):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    lines = [ln.strip() for ln in main.get_text("\n").splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return Page(url=url, title=title, lang=lang, text=text), links


def _sitemap_urls(client: httpx.Client, base: str) -> list[str]:
    try:
        resp = client.get(urljoin(base, "/sitemap.xml"))
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
    except (httpx.HTTPError, ET.ParseError):
        return []
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = [loc.text.strip() for loc in root.findall(".//sm:loc", ns) if loc.text]
    # A sitemap index points to further sitemaps; follow one level.
    if root.tag.endswith("sitemapindex"):
        nested = []
        for sm_url in urls[:10]:
            try:
                sub = ET.fromstring(client.get(sm_url).content)
                nested += [loc.text.strip() for loc in sub.findall(".//sm:loc", ns) if loc.text]
            except (httpx.HTTPError, ET.ParseError):
                continue
        urls = nested
    return urls


def crawl(start_url: str, max_pages: int = 50, on_progress=None) -> list[Page]:
    root_host = urlparse(start_url).netloc.lower().removeprefix("www.")
    pages: list[Page] = []
    seen: set[str] = set()

    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15) as client:
        queue = deque([_normalize(start_url)])
        queue.extend(_normalize(u) for u in _sitemap_urls(client, start_url) if _same_site(u, root_host))

        while queue and len(pages) < max_pages:
            url = queue.popleft()
            if url in seen or SKIP_EXT.search(urlparse(url).path):
                continue
            seen.add(url)
            try:
                resp = client.get(url)
            except httpx.HTTPError:
                continue
            if resp.status_code != 200 or "text/html" not in resp.headers.get("content-type", ""):
                continue

            page, links = _extract(resp.text, str(resp.url))
            if len(page.text) > 100:
                pages.append(page)
                if on_progress:
                    on_progress(len(pages), page.url)
            for link in links:
                link = _normalize(link)
                if link.startswith("http") and _same_site(link, root_host) and link not in seen:
                    queue.append(link)

    return pages


def chunk_pages(pages: list[Page], size: int = 1200, overlap: int = 200) -> list[dict]:
    """Splits page texts into overlapping chunks, keeping paragraph boundaries where possible."""
    chunks = []
    for page in pages:
        paragraphs = page.text.split("\n")
        current = ""
        for para in paragraphs:
            if len(current) + len(para) > size and current:
                chunks.append({"url": page.url, "title": page.title, "text": current.strip()})
                current = current[-overlap:]
            current += para + "\n"
        if current.strip():
            chunks.append({"url": page.url, "title": page.title, "text": current.strip()})
    return chunks
