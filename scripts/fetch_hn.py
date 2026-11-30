#!/usr/bin/env python3
"""Fetch the Hacker News front page (Algolia API) into candidate stories.

Deterministic replacement for the news-scout-hn agent's curl step, so the
agentbox runner can fetch it outside Claude's network sandbox.

Usage: python3 scripts/fetch_hn.py [--out data/prefetch/candidates_hn.json]
"""

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
URL = "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "data/prefetch/candidates_hn.json"))
    args = ap.parse_args()
    req = urllib.request.Request(URL, headers={"User-Agent": "dubao-newsroom"})
    with urllib.request.urlopen(req, timeout=20) as r:
        hits = json.load(r).get("hits", [])
    now = datetime.now(timezone.utc)
    out = []
    for h in hits:
        created = h.get("created_at")
        try:
            age = round((now - datetime.fromisoformat(created.replace("Z", "+00:00"))).total_seconds() / 3600, 1)
        except (AttributeError, ValueError):
            age = None
        out.append({
            "title": h.get("title", ""),
            "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "hn_url": f"https://news.ycombinator.com/item?id={h.get('objectID')}",
            "source": "Hacker News",
            "points": h.get("points"),
            "comments": h.get("num_comments"),
            "published": created,
            "age_hours": age,
            "topic_hint": "ai",
            "via": "hn",
        })
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"fetch_hn: {len(out)} front-page stories -> {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
