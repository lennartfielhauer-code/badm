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

from . import db, store

log = logging.getLogger("uvicorn.error")
LEADS_FILE = store.DATA_DIR / "leads.jsonl"
_file_lock = threading.Lock()


DETAIL_LABELS = {"zip": "PLZ", "phone": "Telefon", "owner": "Eigentum", "bill": "Stromkosten/Monat"}
# Option texts of the widget's energy lead form (widget.js, leadOwner / leadBill) that mark a likely buyer.
OWNER_YES = ("Yes, I own it", "Ja, Eigentum")
HIGH_BILLS = ("$200–300", "Over $300", "150–250 €", "Über 250 €")


def is_hot(lead: dict, site: dict) -> bool:
    """Owns the home, has a high electric bill and, if the site sets "service_zip_prefixes", lives in the service area."""
    details = lead.get("details") or {}
    prefixes = site.get("service_zip_prefixes")
    in_area = not prefixes or not details.get("zip") or details["zip"].startswith(tuple(prefixes))
    return details.get("owner") in OWNER_YES and details.get("bill") in HIGH_BILLS and in_area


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
    if db.enabled():
        db.insert("leads", lead)
    else:
        with _file_lock:
            LEADS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LEADS_FILE.open("a") as f:
                f.write(json.dumps(lead, ensure_ascii=False) + "\n")
    return lead


def list_leads(limit: int = 200) -> list[dict]:
    """Newest first."""
    if db.enabled():
        return db.select("leads", {"order": "created.desc", "limit": limit})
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
    hot = is_hot(lead, store.load_site(lead["site_id"]) or {})
    text = (
        ("🔥 Heißer Lead: Eigentümer mit hohen Stromkosten im Einsatzgebiet. Am besten zuerst anrufen.\n\n" if hot else "")
        + f"Neue Kontaktanfrage über den Chat auf {lead['site_name']}\n\n"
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
                "subject": f"{'🔥 Hot lead' if hot else 'Neue Anfrage'}: {lead['email']} ({lead['site_name']})",
                "text": text,
            },
            timeout=15,
        ).raise_for_status()
    except httpx.HTTPError:
        log.exception("Could not send lead notification for %s", lead["id"])
