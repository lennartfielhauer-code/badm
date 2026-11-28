"""Reused answers to a site's suggestion chips, so the most common first questions cost no Gemini request.

Only exact suggestion texts asked as the first message are cached. The cache is tied to the site's crawl time and
its knowledge entries, so a recrawl or a dashboard edit makes the bot answer fresh. Stored in
DATA_DIR/<site>/answer_cache.json; on Render that file is lost on restart and simply refills.
"""

from __future__ import annotations

import json
import threading

from . import store

_lock = threading.Lock()


def _version(site: dict) -> str:
    knowledge = store.load_knowledge(site["id"])
    return f"{site.get('updated')}:{','.join(e['id'] for e in knowledge)}"


def _is_suggestion(site: dict, question: str) -> bool:
    return any(question == q for qs in (site.get("suggestions") or {}).values() for q in qs)


def _read(site_id: str) -> dict:
    path = store.site_dir(site_id) / "answer_cache.json"
    return json.loads(path.read_text()) if path.exists() else {}


def get(site: dict, question: str) -> str | None:
    if not _is_suggestion(site, question):
        return None
    cache = _read(site["id"])
    return cache.get("answers", {}).get(question) if cache.get("version") == _version(site) else None


def put(site: dict, question: str, answer: str) -> None:
    if not _is_suggestion(site, question) or not answer.strip():
        return
    version = _version(site)
    with _lock:
        cache = _read(site["id"])
        if cache.get("version") != version:
            cache = {"version": version, "answers": {}}
        cache["answers"][question] = answer
        (store.site_dir(site["id"]) / "answer_cache.json").write_text(json.dumps(cache, ensure_ascii=False, indent=2))
