"""In-memory sliding-window rate limits. Resets on server restart, which is fine for a single-process prototype."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

MINUTE = 60
DAY = 24 * 60 * 60


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


# (limit, window in seconds) per bucket kind; 0 disables a limit.
LIMITS = {
    "chat_ip_minute": (_env_int("RATE_CHAT_PER_MINUTE", 10), MINUTE),
    "chat_ip_day": (_env_int("RATE_CHAT_PER_DAY", 100), DAY),
    "chat_site_day": (_env_int("RATE_SITE_PER_DAY", 1000), DAY),
    "crawl_ip_hour": (_env_int("RATE_CRAWL_PER_HOUR", 5), 60 * MINUTE),
    "lead_ip_hour": (_env_int("RATE_LEADS_PER_HOUR", 5), 60 * MINUTE),
    "feedback_ip_hour": (_env_int("RATE_FEEDBACK_PER_HOUR", 30), 60 * MINUTE),
    # Self-service demos from the landing page share the Gemini free tier (~20 requests per model and day).
    "demo_ip_day": (_env_int("RATE_DEMOS_PER_IP_DAY", 3), DAY),
    "demo_all_day": (_env_int("RATE_DEMOS_PER_DAY", 10), DAY),
    "chat_demo_day": (_env_int("RATE_CHATS_PER_DEMO_DAY", 12), DAY),
}

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def check(*buckets: tuple[str, str]) -> int | None:
    """Records one hit in every (kind, key) bucket if all have room.

    Returns None when allowed, otherwise the seconds until the fullest bucket frees up.
    Nothing is recorded when any bucket is full, so rejected requests don't count.
    """
    now = time.monotonic()
    with _lock:
        for kind, key in buckets:
            limit, window = LIMITS[kind]
            if not limit:
                continue
            hits = _hits[(kind, key)]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return int(hits[0] + window - now) + 1
        for kind, key in buckets:
            if LIMITS[kind][0]:
                _hits[(kind, key)].append(now)
    return None
