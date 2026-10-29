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


def ingest(url: str, max_pages: int = 50, verbose: bool = False) -> str:
    if "://" not in url:
        url = f"https://{url}"
    site_id = store.site_id_for(url)
    meta = {"id": site_id, "url": url, "status": "crawling", "pages": 0, "updated": time.time()}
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
