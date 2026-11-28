"""Stores crawled sites on disk and searches their chunks (BM25 + multilingual embeddings)."""

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import httpx
import numpy as np
from rank_bm25 import BM25Okapi

from . import db

DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")
log = logging.getLogger("uvicorn.error")
EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
TOKEN_RE = re.compile(r"\w+", re.UNICODE)
STOPWORDS = set(
    "der die das und oder ein eine einer eines ist sind zu im in am an auf für mit von wie was wer wo "
    "ich du sie wir ihr es nicht auch bei den dem des als aus the a an and or is are to of in on for "
    "with how what who where can do does i you we it this that be".split()
)


def site_id_for(url: str) -> str:
    host = urlparse(url if "://" in url else f"https://{url}").netloc.lower().removeprefix("www.")
    return re.sub(r"[^a-z0-9]+", "-", host).strip("-")


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


def embeddings_enabled() -> bool:
    """Semantic search needs the optional `fastembed` package (extra "semantic") and ~500 MB RAM."""
    if os.getenv("EMBEDDINGS", "").lower() in ("0", "off", "false"):
        return False
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache(maxsize=1)
def _embedder():
    # Imported lazily: loading the model takes a few seconds and ~240 MB on first use.
    from fastembed import TextEmbedding

    return TextEmbedding(EMBED_MODEL)


def embed(texts: list[str]) -> np.ndarray:
    vectors = np.array(list(_embedder().embed(texts)), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def site_dir(site_id: str) -> Path:
    return DATA_DIR / site_id


def save_site(site_id: str, meta: dict, chunks: list[dict] | None = None, pages: list[dict] | None = None) -> None:
    path = site_dir(site_id)
    path.mkdir(parents=True, exist_ok=True)
    (path / "site.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    if pages is not None:
        (path / "pages.json").write_text(json.dumps(pages, ensure_ascii=False))
        load_pages.cache_clear()
    if chunks is not None:
        (path / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False))
        (path / "embeddings.npy").unlink(missing_ok=True)
        if chunks and embeddings_enabled():
            np.save(path / "embeddings.npy", embed([c["title"] + "\n" + c["text"] for c in chunks]))
        _index.cache_clear()


@lru_cache(maxsize=32)
def load_pages(site_id: str) -> list[dict] | None:
    path = site_dir(site_id) / "pages.json"
    return json.loads(path.read_text()) if path.exists() else None


def load_site(site_id: str) -> dict | None:
    path = site_dir(site_id) / "site.json"
    return json.loads(path.read_text()) if path.exists() else None


@lru_cache(maxsize=32)
def _index(site_id: str) -> tuple[BM25Okapi, np.ndarray | None, list[dict]] | None:
    path = site_dir(site_id)
    if not (path / "chunks.json").exists():
        return None
    chunks = json.loads((path / "chunks.json").read_text())
    if not chunks:
        return None
    has_vectors = (path / "embeddings.npy").exists() and embeddings_enabled()
    vectors = np.load(path / "embeddings.npy") if has_vectors else None
    return BM25Okapi([tokenize(c["title"] + " " + c["text"]) for c in chunks]), vectors, chunks


def search(site_id: str, query: str, k: int = 8) -> list[dict]:
    """Hybrid search: merges keyword (BM25) and semantic rankings with reciprocal rank fusion."""
    index = _index(site_id)
    if index is None:
        return []
    bm25, vectors, chunks = index

    rankings = []
    bm25_scores = bm25.get_scores(tokenize(query))
    rankings.append([i for i in np.argsort(-bm25_scores) if bm25_scores[i] > 0])
    if vectors is not None:
        # Semantic search matches across languages, e.g. a German question to an English page.
        rankings.append(list(np.argsort(-(vectors @ embed([query])[0]))))

    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, i in enumerate(ranking[:50]):
            fused[int(i)] = fused.get(int(i), 0.0) + 1 / (60 + rank)
    best = sorted(fused, key=fused.get, reverse=True)[:k]
    return [chunks[i] for i in best]


_knowledge_cache: dict[str, list[dict]] = {}


CONTACT_PAGE_RE = re.compile(r"/(contact|contact-us|kontakt|impressum)/?$", re.I)


def contact_chunks(site_id: str, limit: int = 2) -> list[dict]:
    """The first excerpt of the site's contact pages. Address and phone are asked often but rarely share words with
    the question ("Where is your office?"), so search alone misses them."""
    index = _index(site_id)
    if index is None:
        return []
    found, seen = [], set()
    for chunk in index[2]:
        if CONTACT_PAGE_RE.search(chunk["url"]) and chunk["url"] not in seen:
            seen.add(chunk["url"])
            found.append(chunk)
    return found[:limit]


def load_knowledge(site_id: str) -> list[dict]:
    """Extra facts the business added in the dashboard, beyond what its website says.

    Kept in Supabase when configured (one row per site) and cached in memory, since every chat answer needs them.
    """
    if site_id in _knowledge_cache:
        return _knowledge_cache[site_id]
    path = site_dir(site_id) / "knowledge.json"
    entries = json.loads(path.read_text()) if path.exists() else []
    if db.enabled():
        try:
            rows = db.select("knowledge", {"select": "entries", "site_id": f"eq.{site_id}"})
            if rows:
                entries = rows[0]["entries"]
            _knowledge_cache[site_id] = entries
        except httpx.HTTPError:
            log.exception("Could not load knowledge from Supabase; using the local file")
    return entries


def save_knowledge(site_id: str, entries: list[dict]) -> None:
    # Supabase first: if it fails, the dashboard shows an error instead of a change that vanishes on restart.
    if db.enabled():
        db.upsert("knowledge", {"site_id": site_id, "entries": entries}, key="site_id")
    site_dir(site_id).mkdir(parents=True, exist_ok=True)
    (site_dir(site_id) / "knowledge.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2))
    _knowledge_cache[site_id] = entries
