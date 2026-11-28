"""Command line entry point: `athenika crawl <url>`, `athenika recrawl [site-id …]`, `athenika serve`,
`athenika dashboard-password <site-id>`,
`athenika suggest <site-id>` and `athenika test <site-id>`."""

from __future__ import annotations

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="athenika")
    sub = parser.add_subparsers(dest="command", required=True)

    crawl_cmd = sub.add_parser("crawl", help="Crawl a website and build its chatbot")
    crawl_cmd.add_argument("url")
    crawl_cmd.add_argument("--max-pages", type=int, default=50)

    recrawl_cmd = sub.add_parser("recrawl", help="Refresh crawled sites, keeping theme and settings (weekly job)")
    recrawl_cmd.add_argument("site_ids", nargs="*", help="default: every site in DATA_DIR")

    password_cmd = sub.add_parser("dashboard-password", help="Create a new dashboard password for one customer site")
    password_cmd.add_argument("site_id")

    serve_cmd = sub.add_parser("serve", help="Start the API and widget server")
    serve_cmd.add_argument("--port", type=int, default=8000)

    suggest_cmd = sub.add_parser("suggest", help="Generate new suggested questions for a crawled site")
    suggest_cmd.add_argument("site_id")

    test_cmd = sub.add_parser("test", help="Ask the test questions in tests/cases/<site-id>.json and check the answers")
    test_cmd.add_argument("site_id")
    test_cmd.add_argument("--server", default="http://localhost:8000")
    test_cmd.add_argument("--pause", type=float, default=8, help="seconds between questions (Gemini rate limit)")
    test_cmd.add_argument("--only", help="run only cases whose name contains this text")

    args = parser.parse_args()
    if args.command == "crawl":
        from .ingest import ingest
        from .store import load_site

        print(f"Crawling {args.url} ...")
        site_id = ingest(args.url, args.max_pages, verbose=True)
        site = load_site(site_id)
        print(f"\nDone: {site['pages']} pages, {site['chunks']} chunks")
        if site["blocked_by_robots"]:
            print(f"Skipped {site['blocked_by_robots']} URLs disallowed by robots.txt")
        print(f"Theme: {site['theme']}")
        print(f'\nEmbed snippet:\n<script src="http://localhost:8000/widget.js" data-site="{site_id}" defer></script>')
        print(f"Preview: http://localhost:8000/preview/{site_id}")
    elif args.command == "recrawl":
        from .ingest import recrawl
        from .store import DATA_DIR

        site_ids = args.site_ids or sorted(p.parent.name for p in DATA_DIR.glob("*/site.json"))
        for site_id in site_ids:
            print(f"{site_id}: {recrawl(site_id, verbose=True)}", flush=True)
    elif args.command == "dashboard-password":
        import hashlib
        import secrets

        from .store import load_site, save_site

        site = load_site(args.site_id)
        if not site:
            raise SystemExit(f"Unknown site: {args.site_id}")
        password = secrets.token_urlsafe(12)
        # Only the hash goes into site.json (which is committed); the password is shown once.
        site["dashboard_password_sha256"] = hashlib.sha256(password.encode()).hexdigest()
        save_site(args.site_id, site)
        print(password)
    elif args.command == "suggest":
        from .ingest import refresh_suggestions

        for lang, questions in refresh_suggestions(args.site_id).items():
            print(f"{lang}: " + " | ".join(questions))
    elif args.command == "test":
        from .evaluate import run

        raise SystemExit(0 if run(args.server, args.site_id, args.pause, args.only) else 1)
    else:
        import uvicorn

        uvicorn.run("athenika.server:app", host="127.0.0.1", port=args.port, reload=False)
