"""Crawl a site, extract its theme and build the search index."""

from __future__ import annotations

import logging
import time

from . import store
from .chat import suggest_questions
from .crawler import chunk_pages, crawl
from .design import extract_theme


def refresh_suggestions(site_id: str) -> dict[str, list[str]]:
    meta = store.load_site(site_id)
    meta["suggestions"] = suggest_questions(site_id)
    store.save_site(site_id, meta)
    return meta["suggestions"]


def recrawl(site_id: str, verbose: bool = False) -> str:
    """Re-reads a site's pages for the weekly refresh and keeps everything set by hand (theme, suggestions,
    lead form, time zone). Returns "updated", "unchanged" or why the old data was kept."""
    old = store.load_site(site_id)
    if not old or old.get("status") != "ready":
        return "skipped: not a ready site"
    max_pages = old.get("max_pages") or max(50, old.get("pages", 0))
    try:
        pages, stats = crawl(old["url"], max_pages=max_pages)
    except Exception as exc:
        return f"kept old data: crawl failed ({exc})"
    # A bot wall (e.g. Cloudflare) or an outage returns only a few pages; never replace good data with that.
    if len(pages) < max(1, old.get("pages", 0) // 2):
        return f"kept old data: only {len(pages)} of {old.get('pages')} pages reachable"
    page_dicts = [page.to_dict() for page in pages]
    if page_dicts == store.load_pages(site_id):
        return "unchanged"
    chunks = chunk_pages(pages)
    meta = {**old, "pages": len(pages), "chunks": len(chunks), "updated": time.time(), "max_pages": max_pages, **stats}
    store.save_site(site_id, meta, chunks, page_dicts)
    if verbose:
        print(f"  {site_id}: {old.get('pages')} → {len(pages)} pages")
    return "updated"


def ingest(url: str, max_pages: int = 50, verbose: bool = False, extra: dict | None = None) -> str:
    """extra: fields stored in site.json from the start, e.g. {"instant_demo": True} for self-service demos."""
    if "://" not in url:
        url = f"https://{url}"
    site_id = store.site_id_for(url)
    meta = {"id": site_id, "url": url, "status": "crawling", "pages": 0, "updated": time.time(), "max_pages": max_pages}
    meta.update(extra or {})
    store.save_site(site_id, meta)

    def progress(count: int, page_url: str) -> None:
        meta["pages"] = count
        store.save_site(site_id, meta)
        if verbose:
            print(f"  [{count}] {page_url}")

    try:
        pages, stats = crawl(url, max_pages=max_pages, on_progress=progress)
        chunks = chunk_pages(pages)
        meta["theme"] = extract_theme(url)
        meta.update(status="ready", pages=len(pages), chunks=len(chunks), updated=time.time(), **stats)
        store.save_site(site_id, meta, chunks, [page.to_dict() for page in pages])
        try:
            meta["suggestions"] = suggest_questions(site_id)
            store.save_site(site_id, meta)
        except Exception:
            # Suggestions are optional; the chatbot works without them.
            logging.getLogger("uvicorn.error").exception("Could not generate suggested questions for %s", site_id)
    except Exception as exc:
        meta.update(status="error", error=str(exc))
        store.save_site(site_id, meta)
        raise
    return site_id
