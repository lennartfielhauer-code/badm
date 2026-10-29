"""Runs the test questions in tests/cases/<site-id>.json against a running server and checks the answers.

Each case has a "question", regexes in "must" (all have to match) and optionally "must_not" (none may match).
Matching ignores case. The server's own error notice counts as an error, not a wrong answer.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx

from .chat import RESET

CASES_DIR = Path(__file__).resolve().parents[2] / "tests" / "cases"
ERROR_NOTICE = "Der Assistent ist gerade nicht erreichbar"


def ask(server: str, site_id: str, question: str) -> str:
    resp = httpx.post(
        f"{server}/api/chat/{site_id}",
        json={"messages": [{"role": "user", "content": question}]},
        timeout=120,
    )
    resp.raise_for_status()
    return resp.text.rsplit(RESET, 1)[-1].strip()


def check(answer: str, case: dict) -> list[str]:
    problems = [f"fehlt: {p}" for p in case.get("must", []) if not re.search(p, answer, re.I)]
    problems += [f"verboten: {p}" for p in case.get("must_not", []) if re.search(p, answer, re.I)]
    return problems


def run(server: str, site_id: str, pause: float, only: str | None = None) -> bool:
    cases = json.loads((CASES_DIR / f"{site_id}.json").read_text())
    if only:
        cases = [c for c in cases if only.lower() in c["name"].lower()]
    server = server.rstrip("/")
    passed = 0
    for i, case in enumerate(cases):
        if i:
            # Gemini's free tier allows only a few requests per minute.
            time.sleep(pause)
        answer = ask(server, site_id, case["question"])
        if ERROR_NOTICE in answer:
            # Usually a rate limit: wait a minute and try once more.
            time.sleep(60)
            answer = ask(server, site_id, case["question"])
        if ERROR_NOTICE in answer:
            status, problems = "FEHLER", ["Server-Fehler (Rate-Limit?)"]
        else:
            problems = check(answer, case)
            status = "OK" if not problems else "FALSCH"
            passed += not problems
        print(f"[{status:6}] {case['name']}")
        if problems:
            print("         Frage:   " + case["question"])
            print("         Antwort: " + answer.replace("\n", " ")[:400])
            for p in problems:
                print("         → " + p)
    print(f"\n{passed}/{len(cases)} bestanden")
    return passed == len(cases)
