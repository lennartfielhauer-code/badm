"""Contact requests ("leads") that visitors leave in the chat: storage and e-mail notification.

Storage: Supabase (table `leads`, see deploy/supabase.sql) when SUPABASE_URL and SUPABASE_SERVICE_KEY are set,
otherwise DATA_DIR/leads.jsonl. On Render the file is lost on every restart, so production needs Supabase.
Notification: one e-mail per lead via Resend when RESEND_API_KEY and LEAD_NOTIFY_EMAIL are set.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone

import httpx

from . import store

log = logging.getLogger("uvicorn.error")
LEADS_FILE = store.DATA_DIR / "leads.jsonl"
_file_lock = threading.Lock()


def _supabase() -> tuple[str, dict] | None:
    url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_KEY")
    if not (url and key):
        return None
    headers = {"apikey": key}
    # Legacy service_role keys are JWTs and also go into Authorization; new "sb_secret_…" keys must not.
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    # Supabase's settings page shows the URL both with and without /rest/v1; accept either.
    base = url.strip().rstrip("/").removesuffix("/rest/v1")
    return f"{base}/rest/v1/leads", headers


DETAIL_LABELS = {"zip": "PLZ", "owner": "Eigentum", "bill": "Stromkosten/Monat"}


def save_lead(site_id: str, email: str, page: str, conversation: list[dict], details: dict | None = None) -> dict:
    site = store.load_site(site_id) or {}
    lead = {
        "id": str(uuid.uuid4()),
        "site_id": site_id,
        "site_name": site.get("theme", {}).get("name", site_id),
        "email": email,
        "page": page,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "conversation": conversation,
        "details": details or {},
    }
    if supabase := _supabase():
        endpoint, headers = supabase
        httpx.post(endpoint, headers=headers, json=lead, timeout=15).raise_for_status()
    else:
        with _file_lock:
            LEADS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LEADS_FILE.open("a") as f:
                f.write(json.dumps(lead, ensure_ascii=False) + "\n")
    return lead


def list_leads(limit: int = 200) -> list[dict]:
    """Newest first."""
    if supabase := _supabase():
        endpoint, headers = supabase
        resp = httpx.get(endpoint, headers=headers, params={"order": "created.desc", "limit": limit}, timeout=15)
        resp.raise_for_status()
        return resp.json()
    if not LEADS_FILE.exists():
        return []
    lines = LEADS_FILE.read_text().splitlines()
    return [json.loads(line) for line in reversed(lines[-limit:])]


def notify(lead: dict) -> None:
    """Sends the lead to the team. Failures are logged only: the lead is already stored."""
    key, to = os.getenv("RESEND_API_KEY"), os.getenv("LEAD_NOTIFY_EMAIL")
    if not (key and to):
        return
    transcript = "\n\n".join(
        f"{'Besucher' if m['role'] == 'user' else 'Assistent'}: {m['content'].replace('[[LEAD]]', '').replace('[[GAP]]', '').strip()}"
        for m in lead["conversation"]
    )
    text = (
        f"Neue Kontaktanfrage über den Chat auf {lead['site_name']}\n\n"
        f"E-Mail: {lead['email']}\n"
        + "".join(f"{DETAIL_LABELS.get(k, k)}: {v}\n" for k, v in (lead.get("details") or {}).items())
        + f"Seite: {lead['page']}\nZeit: {lead['created']}\n\n"
        f"Chatverlauf:\n\n{transcript}\n"
    )
    try:
        httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}"},
            json={
                # Resend's test sender works without an own domain (only to the account's own address).
                "from": os.getenv("LEAD_FROM_EMAIL", "Athenika <onboarding@resend.dev>"),
                "to": [a.strip() for a in to.split(",")],
                "reply_to": lead["email"],
                "subject": f"Neue Anfrage: {lead['email']} ({lead['site_name']})",
                "text": text,
            },
            timeout=15,
        ).raise_for_status()
    except httpx.HTTPError:
        log.exception("Could not send lead notification for %s", lead["id"])
