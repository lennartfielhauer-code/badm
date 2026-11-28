"""HTTP API: register sites, serve the widget and stream chat answers."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import re
import secrets
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import unquote, urlparse

import anthropic
import httpx
from bs4 import BeautifulSoup
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import analytics, answer_cache, documents, leads, ratelimit, store
from .chat import PROVIDER_LABEL, RESET, answer_stream
from .crawler import USER_AGENT
from .ingest import ingest

STATIC = Path(__file__).resolve().parent / "static"
log = logging.getLogger("uvicorn.error")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
# Behind a reverse proxy (e.g. on Render/Railway) the real visitor IP is in X-Forwarded-For.
TRUST_PROXY = os.getenv("TRUST_PROXY", "").lower() in ("1", "true", "yes")

app = FastAPI(title="Athenika")
# The widget is embedded on foreign websites, so the chat API must accept cross-origin calls.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class SiteRequest(BaseModel):
    url: str
    max_pages: int = Field(default=50, ge=1, le=500)


class Message(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=2000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=20)


class LeadRequest(BaseModel):
    email: str = Field(max_length=254)
    consent: bool
    page: str = Field(default="", max_length=500)
    messages: list[Message] = Field(default=[], max_length=20)
    # Optional answers from the energy lead form (site.json "lead_form": "energy"): zip, phone, owner, bill.
    details: dict[str, str] = Field(default={}, max_length=5)


LEAD_DETAILS = ("zip", "phone", "owner", "bill")


class FeedbackRequest(BaseModel):
    question: str = Field(max_length=2000)
    answer: str = Field(default="", max_length=4000)
    helpful: bool


class KnowledgeRequest(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def client_ip(request: Request) -> str:
    if TRUST_PROXY and (forwarded := request.headers.get("x-forwarded-for")):
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def require_admin(token: str) -> None:
    if ADMIN_TOKEN and not secrets.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(401, "Invalid admin token")


def require_admin_set(token: str) -> None:
    """For data about visitors and for changing what the bot says: never open, even without a password configured."""
    if not ADMIN_TOKEN:
        raise HTTPException(403, "Set ADMIN_TOKEN to use the dashboard")
    require_admin(token)


def require_site_access(site: dict, token: str) -> None:
    """Dashboard and knowledge of one site: the site's own dashboard password (only its SHA-256 is in site.json,
    see `athenika dashboard-password`) or the admin token."""
    expected = site.get("dashboard_password_sha256")
    if expected and token and secrets.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected):
        return
    if expected and not ADMIN_TOKEN:
        raise HTTPException(401, "Invalid password")
    require_admin_set(token)


def enforce(*buckets: tuple[str, str]) -> None:
    if (retry_after := ratelimit.check(*buckets)) is not None:
        raise HTTPException(429, "Too many requests", headers={"Retry-After": str(retry_after)})


@app.post("/api/sites")
def create_site(
    req: SiteRequest, request: Request, background: BackgroundTasks, x_admin_token: str = Header(default="")
) -> dict:
    require_admin(x_admin_token)
    enforce(("crawl_ip_hour", client_ip(request)))
    site_id = store.site_id_for(req.url)
    background.add_task(ingest, req.url, req.max_pages)
    return {"id": site_id, "status": "crawling"}


class DemoRequest(BaseModel):
    url: str = Field(min_length=4, max_length=300)


DEMO_MAX_PAGES = 20
_demo_crawl = threading.Semaphore(1)  # one self-service crawl at a time on the 512 MB instance


def public_http_url(raw: str) -> str | None:
    """Normalizes a visitor-entered website and rejects anything that isn't a public web host (no SSRF)."""
    url = raw.strip()
    if "://" not in url:
        url = f"https://{url}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.port not in (None, 80, 443):
        return None
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except OSError:
        return None
    if not addresses or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        return None
    return f"{parsed.scheme}://{parsed.hostname}"


def framable(url: str) -> bool:
    """Whether the site may be shown in our /demo iframe (no X-Frame-Options or frame-ancestors restriction)."""
    try:
        resp = httpx.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=10)
    except httpx.HTTPError:
        return False
    csp = resp.headers.get("content-security-policy", "").lower()
    return "x-frame-options" not in resp.headers and "frame-ancestors" not in csp and resp.status_code < 400


def _build_demo(url: str) -> None:
    try:
        site_id = ingest(url, DEMO_MAX_PAGES, extra={"instant_demo": True, "lead_form": "energy"})
        meta = store.load_site(site_id)
        meta["framable"] = framable(url)
        if not meta.get("chunks"):
            meta.update(status="error", error="No readable text found on this website.")
        store.save_site(site_id, meta)
    except Exception:
        log.exception("Instant demo failed for %s", url)
    finally:
        _demo_crawl.release()


@app.post("/api/demo")
def create_demo(req: DemoRequest, request: Request, background: BackgroundTasks) -> dict:
    """Self-service demo from the landing page: crawls a few pages of the visitor's website."""
    url = public_http_url(req.url)
    if not url:
        raise HTTPException(422, "Please enter a valid public website address.")
    site_id = store.site_id_for(url)
    existing = store.load_site(site_id)
    if existing and existing.get("status") in ("ready", "crawling"):
        return {"id": site_id, "status": existing["status"]}
    if not _demo_crawl.acquire(blocking=False):
        raise HTTPException(503, "Another demo is being built right now. Please try again in a minute.")
    retry = ratelimit.check(("demo_ip_day", client_ip(request)), ("demo_all_day", "all"))
    if retry is not None:
        _demo_crawl.release()
        raise HTTPException(429, "Today's free demos are used up. Leave your details below and we'll build yours.")
    background.add_task(_build_demo, url)
    return {"id": site_id, "status": "crawling"}


@app.get("/api/sites/{site_id}")
def get_site(site_id: str) -> dict:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    return {**site, "llm_provider": PROVIDER_LABEL}


@app.post("/api/chat/{site_id}")
def chat(site_id: str, req: ChatRequest, request: Request) -> StreamingResponse:
    site = store.load_site(site_id)
    if not site or site.get("status") != "ready":
        raise HTTPException(404, "Site not ready")
    if req.messages[-1].role != "user":
        raise HTTPException(400, "Last message must be from the user")
    ip = client_ip(request)
    question = req.messages[-1].content
    # A suggestion chip as the first question: its answer is reused and costs no Gemini request.
    cached = answer_cache.get(site, question) if len(req.messages) == 1 else None
    limits = [("chat_ip_minute", ip)]
    if cached is None:
        limits += [("chat_ip_day", ip), ("chat_site_day", site_id)]
        if site.get("instant_demo"):
            limits.append(("chat_demo_day", site_id))
    enforce(*limits)

    unavailable = RESET + "⚠️ Der Assistent ist gerade nicht erreichbar. / The assistant is currently unavailable."

    def generate():
        started, parts, failed = time.time(), [], False
        # Errors may happen mid-answer; RESET makes the widget replace the partial text with the notice.
        try:
            stream = [cached] if cached is not None else answer_stream(site_id, [m.model_dump() for m in req.messages])
            for part in stream:
                parts.append(part)
                yield part
        except anthropic.APIError as exc:
            log.error("Claude API error: %s", exc)
            failed = True
            yield unavailable
        except Exception:
            # E.g. provider overloaded or missing API key; never break the stream with a traceback.
            log.exception("Chat failed")
            failed = True
            yield unavailable
        answer = "".join(parts).rsplit(RESET, 1)[-1]
        first_turn = not any(m.role == "assistant" for m in req.messages)
        if cached is None and not failed and len(req.messages) == 1:
            answer_cache.put(site, question, answer)
        try:
            analytics.log_chat(site_id, question, answer, first_turn, time.time() - started, failed)
        except OSError:
            log.exception("Could not log chat")

    return StreamingResponse(generate(), media_type="text/plain; charset=utf-8")


@app.post("/api/leads/{site_id}")
def create_lead(site_id: str, req: LeadRequest, request: Request, background: BackgroundTasks) -> dict:
    """A visitor leaves their e-mail address in the chat so the site's team can contact them."""
    if not store.load_site(site_id):
        raise HTTPException(404, "Unknown site")
    email = req.email.strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Invalid e-mail address")
    if not req.consent:
        raise HTTPException(422, "Consent required")
    enforce(("lead_ip_hour", client_ip(request)))
    details = {k: v.strip()[:40] for k, v in req.details.items() if k in LEAD_DETAILS and v.strip()}
    lead = leads.save_lead(site_id, email, req.page, [m.model_dump() for m in req.messages], details)
    background.add_task(leads.notify, lead)
    return {"ok": True}


@app.post("/api/feedback/{site_id}")
def create_feedback(site_id: str, req: FeedbackRequest, request: Request) -> dict:
    """Thumbs up/down under an answer in the widget."""
    if not store.load_site(site_id):
        raise HTTPException(404, "Unknown site")
    enforce(("feedback_ip_hour", client_ip(request)))
    analytics.log_feedback(site_id, req.question, req.answer, req.helpful)
    return {"ok": True}


@app.get("/api/leads")
def get_leads(x_admin_token: str = Header(default="")) -> list[dict]:
    # Without a password anybody could read visitors' e-mail addresses.
    require_admin_set(x_admin_token)
    try:
        return leads.list_leads()
    except httpx.HTTPStatusError as exc:
        # Shown to the admin only: makes Supabase setup mistakes (wrong key, missing table) visible.
        raise HTTPException(502, f"Supabase {exc.response.status_code}: {exc.response.text[:300]}") from exc


@app.get("/api/dashboard/{site_id}")
def get_dashboard(site_id: str, x_admin_token: str = Header(default="")) -> dict:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    require_site_access(site, x_admin_token)
    return {
        "site": {"name": site["theme"].get("name"), "url": site["url"], "theme": site["theme"], "pages": site.get("pages")},
        "stats": analytics.dashboard(site_id),
        # File texts can be long; the dashboard only lists them.
        "knowledge": [{**e, "text": e["text"][:300]} if e.get("type") == "file" else e for e in store.load_knowledge(site_id)],
    }


@app.post("/api/sites/{site_id}/knowledge")
def add_knowledge(site_id: str, req: KnowledgeRequest, x_admin_token: str = Header(default="")) -> dict:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    require_site_access(site, x_admin_token)
    entry = {
        "id": uuid.uuid4().hex[:12],
        "text": req.text.strip(),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    store.save_knowledge(site_id, [*store.load_knowledge(site_id), entry])
    return entry


MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@app.post("/api/sites/{site_id}/knowledge/files")
async def upload_knowledge_file(
    site_id: str, request: Request, x_filename: str = Header(default=""), x_admin_token: str = Header(default="")
) -> dict:
    """The raw file is the request body and its name is in X-Filename (no multipart dependency needed)."""
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    require_site_access(site, x_admin_token)
    data = await request.body()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max. 10 MB)")
    name = re.sub(r'[<>"]', "", Path(unquote(x_filename)).name)[:200] or "upload"
    try:
        text = documents.extract_text(name, data)
    except documents.UnsupportedFile as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        log.exception("Could not read uploaded file %s", name)
        raise HTTPException(422, "Could not read this file") from exc
    entry = {
        "id": uuid.uuid4().hex[:12],
        "type": "file",
        "name": name,
        "text": text,
        "size": len(data),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    store.save_knowledge(site_id, [*store.load_knowledge(site_id), entry])
    return {**entry, "text": text[:300]}


@app.delete("/api/sites/{site_id}/knowledge/{entry_id}")
def delete_knowledge(site_id: str, entry_id: str, x_admin_token: str = Header(default="")) -> dict:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    require_site_access(site, x_admin_token)
    store.save_knowledge(site_id, [e for e in store.load_knowledge(site_id) if e["id"] != entry_id])
    return {"ok": True}


@app.get("/dashboard/{site_id}", response_class=HTMLResponse)
def dashboard_page(site_id: str) -> FileResponse:
    if not store.load_site(site_id):
        raise HTTPException(404, "Unknown site")
    return FileResponse(STATIC / "dashboard.html")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/widget.js")
def widget() -> FileResponse:
    # Revalidate on every load so widget updates reach visitors immediately (ETag keeps it cheap).
    return FileResponse(
        STATIC / "widget.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"}
    )


@app.get("/", response_class=HTMLResponse)
def admin() -> FileResponse:
    return FileResponse(STATIC / "admin.html")


@app.get("/{name}.svg")
def brand_asset(name: str) -> FileResponse:
    if name not in ("athenika-logo", "athenika-icon"):
        raise HTTPException(404)
    return FileResponse(STATIC / f"{name}.svg", media_type="image/svg+xml")


@app.get("/preview/{site_id}", response_class=HTMLResponse)
def preview(site_id: str, request: Request) -> HTMLResponse:
    """Serves the site's homepage with the widget injected, for demos of sites that forbid framing."""
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    resp = httpx.get(site["url"], headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15)
    soup = BeautifulSoup(resp.text, "html.parser")
    # The site's own CSP would block our widget script.
    for meta in soup.find_all("meta", attrs={"http-equiv": lambda v: v and v.lower() == "content-security-policy"}):
        meta.decompose()
    head = soup.head or soup
    head.insert(0, soup.new_tag("base", href=str(resp.url)))
    body = soup.body or soup
    # Widget options can be tried out via the URL, e.g. /preview/<id>?bottom=80&position=left
    options = {f"data-{k}": v for k, v in request.query_params.items() if k in ("primary", "lang", "position", "bottom")}
    attrs = {"data-site": site_id, "defer": "", **options}
    body.append(soup.new_tag("script", src=f"{request.base_url}widget.js", attrs=attrs))
    return HTMLResponse(str(soup))


@app.get("/demo/{site_id}", response_class=HTMLResponse)
def demo(site_id: str, request: Request) -> HTMLResponse:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    lang = "de" if site.get("theme", {}).get("lang") == "de" else "en"
    # Widget options as in /preview, e.g. ?position=left when the site has its own chat button bottom right.
    options = {k: v for k, v in request.query_params.items() if k in ("primary", "lang", "position", "bottom")}
    side = {"de": "links", "en": "left"} if options.get("position") == "left" else {"de": "rechts", "en": "right"}
    link = f'<a href="{escape(site["url"])}" target="_blank">{escape(site["url"])}</a>'
    bar = (f"Demo-Vorschau für {link} · Chat-Button unten {side['de']}" if lang == "de"
           else f"Demo for {link} · chat button bottom {side['en']}")
    html = (STATIC / "demo.html").read_text()
    return HTMLResponse(
        html.replace("{{LANG}}", lang)
        .replace("{{BAR}}", bar)
        .replace("{{OPTIONS}}", "".join(f' data-{k}="{escape(v)}"' for k, v in options.items()))
        .replace("{{SITE_ID}}", site_id)
        .replace("{{SITE_URL}}", site["url"])
    )
