#!/usr/bin/env python3
"""Build the editor's "reader memory": what the reader actually read recently.

A real editor judges newness against the back issues, not the clock. This
script gives the story editor that memory by extracting, from the published
newsletter pages themselves, every printed article of the last N days: its
Chinese headline, its source, and the English translation of what was printed
(which is exactly the set of facts the reader now knows).

The published pages are the single source of truth, so this needs no extra
state and covers every issue ever printed, including same-day re-runs.

Usage:
    python3 scripts/reader_memory.py [--today YYYY-MM-DD] [--days 14]

Reads:
    docs/archive/YYYY-MM-DD[-N].html  — archived newsletter issues
    docs/index.html                   — current issue (if not yet archived)

Writes:
    data/pipeline/reader_memory.md    — compact digest, newest issue first
"""

import argparse
import html as htmllib
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
ARCHIVE_DIR = REPO / "docs" / "archive"
INDEX_PATH = REPO / "docs" / "index.html"
OUT_PATH = REPO / "data" / "pipeline" / "reader_memory.md"
TZ = ZoneInfo("America/Detroit")

ISSUE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.html$")
ARTICLE_RE = re.compile(r'<article class="article" data-article-id="(\d+)">(.*?)</article>', re.S)


def text_of(fragment: str) -> str:
    """Strip tags (incl. the per-character spans) and unescape entities."""
    return htmllib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse_issue(page: str) -> list[dict]:
    """Extract printed articles from one newsletter page.

    Special Edition inserts use a different block and are deliberately
    excluded: they are ephemeral deep-dives, not part of the daily paper.
    """
    out = []
    for art_id, body in ARTICLE_RE.findall(page):
        head = re.search(r'<h2 class="article-headline">(.*?)</h2>', body, re.S)
        src = re.search(r'<p class="article-source">(.*?)</p>', body, re.S)
        en = re.search(r'<div class="article-body-en"[^>]*>(.*?)</div>', body, re.S)
        out.append({
            "id": int(art_id),
            "headline": text_of(head.group(1)) if head else "",
            "source": text_of(src.group(1)).replace("來源：", "") if src else "",
            "english": " ".join(text_of(p) for p in re.findall(r"<p>(.*?)</p>", en.group(1), re.S)) if en else "",
        })
    return out


def collect(today: date, days: int) -> list[tuple[str, list[dict]]]:
    """Return [(issue_label, articles)] newest first, for issues in [today-days, today]."""
    start = today - timedelta(days=days)
    issues = []
    seen_dates = set()
    if ARCHIVE_DIR.is_dir():
        for p in ARCHIVE_DIR.iterdir():
            m = ISSUE_RE.match(p.name)
            if not m:
                continue
            d = date.fromisoformat(m.group(1))
            if start <= d <= today:
                suffix = int(m.group(2) or 1)
                issues.append((d, suffix, p))
                seen_dates.add(d)
    # The current issue lives at docs/index.html; include it only if its date
    # isn't already covered by an archive copy (avoids double-counting).
    if INDEX_PATH.exists():
        page = INDEX_PATH.read_text(encoding="utf-8")
        m = re.search(r"<title>[^<]*?(\d{4}-\d{2}-\d{2})", page)
        if m:
            d = date.fromisoformat(m.group(1))
            if start <= d <= today and d not in seen_dates:
                issues.append((d, 99, INDEX_PATH))
    issues.sort(key=lambda t: (t[0], t[1]), reverse=True)
    result = []
    for d, suffix, p in issues:
        label = d.isoformat() + (f" (edition {suffix})" if suffix not in (1, 99) else "")
        result.append((label, parse_issue(p.read_text(encoding="utf-8"))))
    return result


def render(issues, today: date, days: int) -> str:
    n_articles = sum(len(a) for _, a in issues)
    lines = [
        f"# Reader memory — what the reader has read, {today - timedelta(days=days)} to {today}",
        "",
        f"{len(issues)} issues, {n_articles} articles. Newest first. Each entry is the",
        "English translation of exactly what was printed, so it is the set of facts",
        "the reader already knows. Use it to judge what is new *to him*.",
        "",
    ]
    for label, arts in issues:
        lines.append(f"## {label}")
        if not arts:
            lines.append("(no articles parsed)")
        for a in arts:
            lines.append(f"- **{a['headline']}** — {a['source']}")
            if a["english"]:
                lines.append(f"  {a['english']}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--today", help="YYYY-MM-DD (default: today, America/Detroit)")
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--out", default=str(OUT_PATH))
    args = ap.parse_args()
    today = date.fromisoformat(args.today) if args.today else datetime.now(TZ).date()
    issues = collect(today, args.days)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(issues, today, args.days), encoding="utf-8")
    n = sum(len(a) for _, a in issues)
    print(f"reader_memory: {len(issues)} issues, {n} articles -> {out.relative_to(REPO) if out.is_relative_to(REPO) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
