"""Chat log and the numbers behind the customer dashboard.

Every answered question goes to the Supabase table `chats` (see db.py); without Supabase, or if a write fails, it is
appended to DATA_DIR/<site>/chats.jsonl, which is lost when Render restarts the service.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from . import db, leads, store
from .chat import GAP_MARKER, LEAD_MARKER

_lock = threading.Lock()
log = logging.getLogger("uvicorn.error")
GERMAN_RE = re.compile(r"\b(und|nicht|ich|wir|ist|der|die|das|kann|für)\b", re.IGNORECASE)
# Assumption shown in the dashboard: an answered question saves the team one short call or e-mail.
MINUTES_PER_ANSWER = 3
OPENING_HOURS = range(8, 18)  # Mon–Fri, in the site's time zone


def _timezone(site: dict) -> ZoneInfo:
    """site.json may set "timezone"; otherwise a guess from the site language."""
    default = "Europe/Berlin" if site.get("theme", {}).get("lang") == "de" else "America/New_York"
    return ZoneInfo(site.get("timezone") or default)


def _after_hours(ts: float, tz: ZoneInfo) -> bool:
    local = datetime.fromtimestamp(ts, tz)
    return local.weekday() >= 5 or local.hour not in OPENING_HOURS


def log_chat(site_id: str, question: str, answer: str, first_turn: bool, seconds: float, failed: bool) -> None:
    entry = {
        "ts": time.time(),
        "question": question[:500],
        "answer": answer.replace(LEAD_MARKER, "").replace(GAP_MARKER, "").strip()[:1000],
        "first_turn": first_turn,
        "lead_offered": LEAD_MARKER in answer,
        "unanswered": GAP_MARKER in answer,
        "lang": "de" if len(GERMAN_RE.findall(question)) >= 1 else "en",
        "seconds": round(seconds, 1),
        "failed": failed,
    }
    if db.enabled():
        try:
            db.insert("chats", {"site_id": site_id, "ts": entry["ts"], "data": entry})
            return
        except httpx.HTTPError:
            log.exception("Could not store chat in Supabase; writing it to the local file")
    path = store.site_dir(site_id) / "chats.jsonl"
    with _lock, path.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def log_feedback(site_id: str, question: str, answer: str, helpful: bool) -> None:
    """Stored next to the chats (same table and file), told apart by "kind"."""
    entry = {"ts": time.time(), "kind": "feedback", "question": question[:500], "answer": answer[:1000], "helpful": helpful}
    if db.enabled():
        try:
            db.insert("chats", {"site_id": site_id, "ts": entry["ts"], "data": entry})
            return
        except httpx.HTTPError:
            log.exception("Could not store feedback in Supabase; writing it to the local file")
    path = store.site_dir(site_id) / "chats.jsonl"
    with _lock, path.open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _load(site_id: str) -> list[dict]:
    """Chat entries and feedback entries, oldest first."""
    path = store.site_dir(site_id) / "chats.jsonl"
    chats = [json.loads(line) for line in path.read_text().splitlines() if line] if path.exists() else []
    if db.enabled():
        try:
            rows = db.select("chats", {"select": "data", "site_id": f"eq.{site_id}", "order": "ts.asc", "limit": 10000})
            chats += [row["data"] for row in rows]
        except httpx.HTTPError:
            log.exception("Could not load chats from Supabase")
    return sorted(chats, key=lambda c: c["ts"])


def dashboard(site_id: str) -> dict:
    entries = _load(site_id)
    chats = [e for e in entries if e.get("kind") != "feedback"]
    feedback = [e for e in entries if e.get("kind") == "feedback"]
    site = store.load_site(site_id) or {}
    ok = [c for c in chats if not c["failed"]]
    site_leads = [lead for lead in leads.list_leads() if lead["site_id"] == site_id]
    conversations = sum(c["first_turn"] for c in chats)
    now = time.time()
    # Questions per hour over the last 24 hours, oldest first.
    hourly = [0] * 24
    for c in chats:
        age = int((now - c["ts"]) // 3600)
        if age < 24:
            hourly[23 - age] += 1
    # Group spelling variants, but show the question the way a visitor first typed it.
    key = lambda q: q.strip().rstrip("?!. ").lower()
    phrasing = {}
    for c in chats:
        phrasing.setdefault(key(c["question"]), c["question"].strip())
    top = Counter(key(c["question"]) for c in chats).most_common(6)
    answered = [c for c in ok if not c["unanswered"]]
    tz = _timezone(site)
    # A visitor may change their rating; the last click per answer counts.
    ratings = {(f["question"], f["answer"]): f["helpful"] for f in feedback}
    return {
        "answered": len(answered),
        "after_hours": sum(_after_hours(c["ts"], tz) for c in answered),
        "minutes_saved": len(answered) * MINUTES_PER_ANSWER,
        "minutes_per_answer": MINUTES_PER_ANSWER,
        "timezone": str(tz),
        "conversations": conversations,
        "questions": len(chats),
        "leads": len(site_leads),
        "lead_rate": round(len(site_leads) / conversations, 3) if conversations else 0,
        "unanswered": sum(c["unanswered"] for c in ok),
        "ratings": len(ratings),
        "helpful": sum(ratings.values()),
        "not_helpful_questions": list(dict.fromkeys(q for (q, _), good in reversed(ratings.items()) if not good))[:10],
        "avg_seconds": round(sum(c["seconds"] for c in ok) / len(ok), 1) if ok else 0,
        "languages": dict(Counter(c["lang"] for c in chats)),
        "hourly": hourly,
        "top_questions": [{"question": phrasing[q], "count": n} for q, n in top],
        "recent": list(reversed(chats[-25:])),
        # Asked twice is still one gap.
        "unanswered_questions": list(dict.fromkeys(c["question"].strip() for c in reversed(ok) if c["unanswered"]))[:10],
        "recent_leads": [
            {"email": lead["email"], "created": lead["created"], "conversation": lead.get("conversation", []),
             "details": lead.get("details") or {}, "hot": leads.is_hot(lead, site)}
            for lead in site_leads[:10]
        ],
    }
