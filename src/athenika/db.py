"""Optional Supabase storage via its REST API (PostgREST). On when SUPABASE_URL and SUPABASE_SERVICE_KEY are set.

Tables: deploy/supabase.sql. Render's disk is wiped on every restart, so leads, the chat log and knowledge entries
live here in production; callers fall back to files in DATA_DIR when Supabase is off.
"""

from __future__ import annotations

import os

import httpx


def enabled() -> bool:
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_KEY"))


def _endpoint(table: str) -> tuple[str, dict]:
    url, key = os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"]
    headers = {"apikey": key}
    # Legacy service_role keys are JWTs and also go into Authorization; new "sb_secret_…" keys must not.
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    # Supabase's settings page shows the URL both with and without /rest/v1; accept either.
    base = url.strip().rstrip("/").removesuffix("/rest/v1")
    return f"{base}/rest/v1/{table}", headers


def select(table: str, params: dict) -> list[dict]:
    endpoint, headers = _endpoint(table)
    resp = httpx.get(endpoint, headers=headers, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def insert(table: str, row: dict) -> None:
    endpoint, headers = _endpoint(table)
    httpx.post(endpoint, headers=headers, json=row, timeout=15).raise_for_status()


def upsert(table: str, row: dict, key: str) -> None:
    """Inserts the row or replaces the one with the same primary key column `key`."""
    endpoint, headers = _endpoint(table)
    headers = {**headers, "Prefer": "resolution=merge-duplicates"}
    httpx.post(endpoint, headers=headers, params={"on_conflict": key}, json=row, timeout=15).raise_for_status()
