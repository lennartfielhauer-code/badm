"""HTTP API: register sites, serve the widget and stream chat answers."""

from __future__ import annotations

from pathlib import Path

import anthropic
import httpx
from bs4 import BeautifulSoup
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import store
from .chat import answer_stream
from .crawler import USER_AGENT
from .ingest import ingest

STATIC = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Site Chatbot")
# The widget is embedded on foreign websites, so the chat API must accept cross-origin calls.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class SiteRequest(BaseModel):
    url: str
    max_pages: int = Field(default=50, ge=1, le=500)


class Message(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=30)


@app.post("/api/sites")
def create_site(req: SiteRequest, background: BackgroundTasks) -> dict:
    site_id = store.site_id_for(req.url)
    background.add_task(ingest, req.url, req.max_pages)
    return {"id": site_id, "status": "crawling"}


@app.get("/api/sites/{site_id}")
def get_site(site_id: str) -> dict:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    return site


@app.post("/api/chat/{site_id}")
def chat(site_id: str, req: ChatRequest) -> StreamingResponse:
    site = store.load_site(site_id)
    if not site or site.get("status") != "ready":
        raise HTTPException(404, "Site not ready")
    if req.messages[-1].role != "user":
        raise HTTPException(400, "Last message must be from the user")

    def generate():
        try:
            yield from answer_stream(site_id, [m.model_dump() for m in req.messages])
        except anthropic.APIError as exc:
            print(f"Claude API error: {exc}")
            yield "⚠️ Der Assistent ist gerade nicht erreichbar. / The assistant is currently unavailable."

    return StreamingResponse(generate(), media_type="text/plain; charset=utf-8")


@app.get("/widget.js")
def widget() -> FileResponse:
    return FileResponse(STATIC / "widget.js", media_type="application/javascript")


@app.get("/", response_class=HTMLResponse)
def admin() -> FileResponse:
    return FileResponse(STATIC / "admin.html")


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
    body.append(soup.new_tag("script", src=f"{request.base_url}widget.js", attrs={"data-site": site_id, "defer": ""}))
    return HTMLResponse(str(soup))


@app.get("/demo/{site_id}", response_class=HTMLResponse)
def demo(site_id: str) -> HTMLResponse:
    site = store.load_site(site_id)
    if not site:
        raise HTTPException(404, "Unknown site")
    html = (STATIC / "demo.html").read_text()
    return HTMLResponse(html.replace("{{SITE_ID}}", site_id).replace("{{SITE_URL}}", site["url"]))
