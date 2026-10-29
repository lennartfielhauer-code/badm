"""Command line entry point: `athenika crawl <url>`, `athenika serve`, `athenika suggest <site-id>` and `athenika test <site-id>`."""

from __future__ import annotations

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="athenika")
    sub = parser.add_subparsers(dest="command", required=True)

    crawl_cmd = sub.add_parser("crawl", help="Crawl a website and build its chatbot")
    crawl_cmd.add_argument("url")
    crawl_cmd.add_argument("--max-pages", type=int, default=50)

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
