#!/usr/bin/env python3
"""Fetch the newsroom's RSS feeds into candidate stories with real timestamps.

Deterministic replacement for the old news-scout-rss agent: no model retypes the
feeds, and every candidate carries the publisher's own pubDate, which the editor
uses to say *when* honestly.

Usage:
    python3 scripts/fetch_feeds.py [--hours 72] [--out data/pipeline/candidates_feeds.json]

A feed that fails is reported and skipped; the run never fails because one
publisher is down.
"""

import argparse
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (compatible; jinri-dubao-newsroom/1.0)"

# (source, url, topic_hint, max_items, filter regex over title+categories+url or None,
#  max age in hours or None for the --hours default)
# City news moves slowly (a council notice is relevant for a week), so it gets a
# longer window; the editor still judges whether the reader has seen it.
FEEDS = [
    ("City of Ann Arbor", "https://www.a2gov.org/news/rss", "local", 6, None, 24 * 7),
    ("MLive", "https://www.mlive.com/arc/outboundfeeds/rss/?outputType=xml", "local", 10,
     r"ann.arbor|washtenaw|ypsilanti|university.of.michigan|\bu-m\b|/politics/|lansing|legislat", None),
    ("The Michigan Daily", "https://www.michigandaily.com/feed/", "local", 8, None, None),
    ("Bridge Michigan", "https://www.bridgemi.com/rss.xml", "local", 8, None, None),
    ("Michigan Advance", "https://michiganadvance.com/feed/", "local", 8, None, None),
    ("WEMU", "https://www.wemu.org/news.rss", "local", 6, None, None),
    ("NPR News", "https://feeds.npr.org/1001/rss.xml", "world", 8, None, None),
    ("NPR Politics", "https://feeds.npr.org/1014/rss.xml", "policy", 8, None, None),
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "world", 10, None, None),
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "economics", 8, None, None),
    ("Semafor", "https://www.semafor.com/rss.xml", "world", 10, None, None),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "ai", 8, None, None),
    ("Import AI", "https://importai.substack.com/feed", "ai", 2, None, 24 * 7),
    ("Artemis", "https://www.artemis.bm/feed/", "climate", 5, None, None),
    ("Insurance Journal", "https://www.insurancejournal.com/rss/news/", "climate", 5,
     r"catastroph|hurricane|wildfire|flood|climate|storm|reinsur|cat bond|model", None),
    ("FT Unhedged", "https://www.ft.com/unhedged?format=rss", "economics", 4, None, None),
    ("FT Markets", "https://www.ft.com/markets?format=rss", "economics", 8, None, None),
    ("Marginal Revolution", "https://marginalrevolution.com/feed", "economics", 6, None, None),
    ("MLB.com Cubs", "https://www.mlb.com/cubs/feeds/news/rss.xml", "sports-chicago", 4, None, None),
    # arsenal.com/news.rss returns 404 as of 2026-11-30; BBC Sport's team feed replaces it.
    ("BBC Sport Arsenal", "https://feeds.bbci.co.uk/sport/football/teams/arsenal/rss.xml",
     "sports-arsenal", 6, None, None),
    ("ESPN Men's College Basketball", "https://www.espn.com/espn/rss/ncb/news", "sports-michigan", 3,
     r"michigan|wolverines", None),
    ("ESPN Women's College Basketball", "https://www.espn.com/espn/rss/ncw/news", "sports-michigan", 3,
     r"michigan|wolverines", None),
    ("ESPN NFL", "https://www.espn.com/espn/rss/nfl/news", "sports-chicago", 3, r"bears|chicago", None),
    ("ESPN NBA", "https://www.espn.com/espn/rss/nba/news", "sports-chicago", 3, r"bulls|chicago", None),
    ("ESPN College Football", "https://www.espn.com/espn/rss/ncf/news", "sports-michigan", 4,
     r"michigan|wolverines", None),
]


def parse_when(s: str):
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        for fmt in ("%a, %d %B %Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)  # undated-zone feeds: treat as UTC
    return dt.astimezone(timezone.utc)


def clean(text: str, limit: int = 300) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def items_regex(raw: bytes):
    """Fallback for feeds whose XML is slightly malformed (e.g. undeclared namespace prefixes)."""
    text = raw.decode("utf-8", "replace")
    for block in re.findall(r"<item\b.*?</item>", text, re.S):
        def tag(name):
            m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", block, re.S)
            v = m.group(1) if m else ""
            return re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", v.strip(), flags=re.S)
        yield {"title": clean(tag("title"), 200), "url": tag("link").strip(),
               "published_raw": tag("pubDate"), "summary": clean(tag("description")),
               "categories": re.findall(r"<category\b[^>]*>(.*?)</category>", block, re.S)}


def items_of(raw: bytes):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        yield from items_regex(raw)
        return
    for it in root.iter():
        tag = it.tag.rsplit("}", 1)[-1]
        if tag not in ("item", "entry"):
            continue
        def child(*names):
            for c in it:
                if c.tag.rsplit("}", 1)[-1] in names:
                    return c
            return None
        title = child("title")
        link = child("link")
        date = child("pubDate", "published", "updated", "date")
        desc = child("description", "summary")
        cats = [c.text or "" for c in it if c.tag.rsplit("}", 1)[-1] == "category"]
        href = (link.text or link.get("href", "")) if link is not None else ""
        yield {
            "title": clean(title.text if title is not None else "", 200),
            "url": href.strip(),
            "published_raw": date.text if date is not None else "",
            "summary": clean(desc.text if desc is not None else ""),
            "categories": cats,
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=72,
                    help="keep items newer than this (the editor judges newness; this only bounds the pool)")
    ap.add_argument("--out", default=str(REPO / "data/pipeline/candidates_feeds.json"))
    args = ap.parse_args()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=args.hours)

    out, report = [], []
    for source, url, hint, cap, filt, max_age in FEEDS:
        feed_cutoff = now - timedelta(hours=max_age) if max_age else cutoff
        try:
            items = list(items_of(fetch(url)))
        except Exception as e:  # network, HTTP, XML — skip this feed only
            report.append(f"  {source}: FAILED ({type(e).__name__}: {str(e)[:80]})")
            continue
        kept = []
        for it in items:
            when = parse_when(it["published_raw"])
            if when is None or when < feed_cutoff or not it["title"] or not it["url"]:
                continue
            if filt and not re.search(filt, it["title"] + " " + " ".join(it["categories"]) + " " + it["url"], re.I):
                continue
            kept.append({
                "title": it["title"],
                "url": it["url"],
                "source": source,
                "summary": it["summary"],
                "topic_hint": hint,
                "published": when.strftime("%Y-%m-%dT%H:%MZ"),
                "age_hours": round((now - when).total_seconds() / 3600, 1),
                "via": "rss",
            })
        kept.sort(key=lambda c: c["published"], reverse=True)
        out.extend(kept[:cap])
        report.append(f"  {source}: {len(items)} items, {min(len(kept), cap)} kept")

    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"fetch_feeds: {len(out)} candidates from {len(FEEDS)} feeds -> {path.name}")
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
