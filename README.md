# Site Chatbot

White-label chatbot prototype for any website. It crawls the site, adopts the site's design (color, font, logo, name) and answers visitor questions in German or English using Gemini or Claude, based only on what's on the website.

## How it works

```
URL ──► crawler.py ──► chunks ──► store.py (BM25 search)
    └─► design.py  ──► theme (color, font, logo, name, language)

Visitor ──► widget.js (Shadow DOM, site design) ──► /api/chat ──► search + Claude ──► streamed answer
```

| File | Purpose |
|---|---|
| `src/site_chatbot/crawler.py` | Follows sitemap and internal links (same domain), respects `robots.txt` (Disallow, Crawl-delay up to 5 s, Sitemap), extracts page text |
| `src/site_chatbot/design.py` | Reads `theme-color`, CSS variables, button/link colors, body font, logo |
| `src/site_chatbot/store.py` | Saves sites to `data/<site-id>/`, keyword search (BM25) |
| `src/site_chatbot/chat.py` | Prompt + LLM call (Gemini or Claude, streaming). Small sites are sent in full, large ones via search |
| `src/site_chatbot/server.py` | FastAPI: admin page, API, widget, preview/demo pages |
| `src/site_chatbot/static/widget.js` | The embeddable chat widget |

## Setup

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 automatically).

```bash
uv sync --extra semantic   # without the extra: no embedding model (keyword search only, ~100 MB RAM)
cp .env.example .env   # then add your Anthropic API key
```

## Usage

```bash
# 1. Crawl a website (or use the admin page at http://localhost:8000)
uv run site-chatbot crawl https://example.com --max-pages 50

# 2. Start the server
uv run site-chatbot serve

# 3. Open the preview: http://localhost:8000/preview/example-com
#    (the real homepage with the widget injected; /demo/<id> shows the site in an iframe,
#    which many sites block)
```

Embed on any website:

```html
<script src="http://localhost:8000/widget.js" data-site="example-com" defer></script>
```

Optional attributes: `data-primary="#ff0066"` (override color), `data-lang="en"`, `data-position="left"`, `data-bottom="80"` (distance from the bottom edge in px, e.g. to clear other badges). Try them on the preview page: `/preview/<id>?bottom=80&position=left`.

## Configuration (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `gemini` or `anthropic` |
| `GEMINI_API_KEY` | – | required for Gemini |
| `GEMINI_MODELS` | `gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite` | tried in order on rate limits (free tier: ~5 requests/min per model) |
| `ANTHROPIC_API_KEY` | – | required for Claude |
| `ANTHROPIC_WORKSPACE_ID` | – | only needed for keys not scoped to a workspace |
| `CLAUDE_MODEL` | `claude-opus-5-5` | e.g. `claude-haiku-5-5` for cheaper/faster answers |
| `CLAUDE_EFFORT` | `low` | `low` / `medium` / `high` |
| `ADMIN_TOKEN` | – | if set, starting a crawl requires this password (header `X-Admin-Token`) |
| `RATE_CHAT_PER_MINUTE` / `RATE_CHAT_PER_DAY` | `10` / `100` | questions per visitor IP |
| `RATE_SITE_PER_DAY` | `1000` | questions per site per day – the hard cost cap |
| `RATE_CRAWL_PER_HOUR` | `5` | crawls per IP |
| `TRUST_PROXY` | `false` | set `true` behind a reverse proxy so limits use the real visitor IP |

## Known limitations / next steps

- Hosting: `render.yaml` deploys to Render's free plan (New → Blueprint). Free instances sleep after 15 min idle.
- No JavaScript rendering: sites that render content only client-side (pure SPAs) yield little text. Next step: Playwright.
- Rate limits live in memory: they reset on restart and don't work across multiple server processes. No persistence of chat logs.
