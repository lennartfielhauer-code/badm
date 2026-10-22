"""Stores crawled sites on disk and searches their chunks with BM25."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from rank_bm25 import BM25Okapi

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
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


def site_dir(site_id: str) -> Path:
    return DATA_DIR / site_id


def save_site(site_id: str, meta: dict, chunks: list[dict] | None = None) -> None:
    path = site_dir(site_id)
    path.mkdir(parents=True, exist_ok=True)
    (path / "site.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    if chunks is not None:
        (path / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False))
        _index.cache_clear()


def load_site(site_id: str) -> dict | None:
    path = site_dir(site_id) / "site.json"
    return json.loads(path.read_text()) if path.exists() else None


@lru_cache(maxsize=32)
def _index(site_id: str) -> tuple[BM25Okapi, list[dict]] | None:
    path = site_dir(site_id) / "chunks.json"
    if not path.exists():
        return None
    chunks = json.loads(path.read_text())
    if not chunks:
        return None
    return BM25Okapi([tokenize(c["title"] + " " + c["text"]) for c in chunks]), chunks


def search(site_id: str, query: str, k: int = 6) -> list[dict]:
    index = _index(site_id)
    if index is None:
        return []
    bm25, chunks = index
    scores = bm25.get_scores(tokenize(query))
    ranked = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)
    return [chunks[i] for i in ranked[:k] if scores[i] > 0]
