#!/usr/bin/env python3
"""Check that the editor produced a complete, on-remit paper.

These are checks on the editor's OUTPUT, not gates on stories: the editor uses
judgment to fill the paper, and this script verifies the result has the shape
the reader asked for (config/editorial_standards.md). It exits non-zero on
errors so the orchestrator re-dispatches the editor with the error list.

Usage:
    python3 scripts/newsroom_check.py [--selected PATH] [--articles PATH]

Errors (exit 1):
  - fewer than 6 stories without a `short_paper_reason`
  - sports count != 2 (unless a short-paper reason is given)
  - a sports story outside the remit
  - a non-sports Chicago/Illinois local story (the local desk is Ann Arbor)
  - missing reader-memory fields (`reader_already_knows`, `new_to_reader`)
  - unknown `story_type`
  - articles.json (if present) not echoing a selected `rank`, or Arsenal
    story missing the 兵工廠線 slug
Warnings: water-cooler keywords (crime / celebrity trials), duplicate topics.
"""

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TARGET = 6
SPORTS_TARGET = 2
STORY_TYPES = {"news", "follow-up", "explainer", "feature", "local-service", "preview"}
# Matched against the story's stable `topic` label only (not summary text, which
# can mention any team). Michigan means football and men's/women's basketball —
# not hockey, soccer, or Michigan State — plus athletic-department stories
# (AD, coaching hires) that govern those programs.
SPORTS_REMIT = re.compile(
    r"^(michigan( wolverines)? (football|(men'?s |women'?s )?basketball|athletics?\b|athletic department)|"
    r"(chicago )?(cubs|bears|bulls)|arsenal( fc)?)\b", re.I)
CHICAGO_LOCAL = re.compile(r"chicago|illinois|芝加哥|伊利諾", re.I)
WATER_COOLER = re.compile(
    r"murder|homicide|celebrity|defamation|sexual assault|rape trial|tabloid|"
    r"influencer|kardashian|謀殺|名人|誹謗", re.I)
SPORTS_SLUG = "兵工廠線"


def is_sports(story: dict) -> bool:
    return str(story.get("topic_id", "")).startswith("sports")


def check(selected_doc: dict, articles) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    stories = [s for s in selected_doc.get("selected", []) if isinstance(s, dict)]
    reason = str(selected_doc.get("short_paper_reason") or "").strip()

    if len(stories) < TARGET and not reason:
        errors.append(f"{len(stories)} stories selected (target {TARGET}) with no short_paper_reason")
    if len(stories) > TARGET:
        errors.append(f"{len(stories)} stories selected (max {TARGET})")

    # Exactly two sports stories, always: a short_paper_reason excuses a short
    # desk, never a missing or extra sports story.
    sports = [s for s in stories if is_sports(s)]
    if len(sports) != SPORTS_TARGET:
        errors.append(f"{len(sports)} sports stories (want exactly {SPORTS_TARGET})")

    topics = {}
    for s in stories:
        tag = f"rank {s.get('rank')} ({s.get('topic', '?')})"
        blob = " ".join(str(s.get(k, "")) for k in ("topic", "title", "summary"))
        for field in ("rank", "title", "url", "source", "topic", "topic_id",
                      "story_type", "reader_already_knows", "new_to_reader", "when"):
            if not str(s.get(field, "")).strip():
                errors.append(f"{tag}: missing `{field}`")
        st = s.get("story_type")
        if st and st not in STORY_TYPES:
            errors.append(f"{tag}: story_type '{st}' not in {sorted(STORY_TYPES)}")
        if is_sports(s):
            if not SPORTS_REMIT.search(str(s.get("topic", "")).strip()):
                errors.append(f"{tag}: sports topic outside the remit (topic must name Michigan "
                              "football/basketball, Cubs, Bears, Bulls or Arsenal)")
        elif (CHICAGO_LOCAL.search(str(s.get("topic", "")) + " " + str(s.get("title", "")))
              or s.get("topic_id") == "chicago"):
            errors.append(f"{tag}: Chicago/Illinois local story — local desk is Ann Arbor/Michigan")
        if WATER_COOLER.search(blob):
            warnings.append(f"{tag}: looks water-cooler (crime/celebrity) — confirm it's impactful")
        topics.setdefault(str(s.get("topic", "")).lower(), []).append(s.get("rank"))

    for t, ranks in topics.items():
        if t and len(ranks) > 1:
            warnings.append(f"topic '{t}' appears {len(ranks)} times (ranks {ranks})")

    if isinstance(articles, list):
        ranks = {s.get("rank") for s in stories}
        echoed = [a.get("rank") for a in articles if isinstance(a, dict)]
        missing = [r for r in echoed if r not in ranks]
        if any(r is None for r in echoed):
            errors.append("articles.json: some articles do not echo `rank`")
        elif missing:
            errors.append(f"articles.json: ranks {missing} not in selected.json")
        unprinted = sorted(r for r in ranks if r not in set(echoed))
        if unprinted:
            warnings.append(f"articles.json: selected ranks {unprinted} were not written")
        by_rank = {s.get("rank"): s for s in stories}
        for a in articles:
            s = by_rank.get(a.get("rank"), {})
            blob = " ".join(str(s.get(k, "")) for k in ("topic", "title"))
            if re.search(r"arsenal", blob, re.I):
                body = re.sub(r"<[^>]+>", "", a.get("body_html", ""))
                if not body.startswith(SPORTS_SLUG):
                    errors.append(f"rank {a.get('rank')}: Arsenal story must open with {SPORTS_SLUG}")
    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selected", default=str(REPO / "data/pipeline/selected.json"))
    ap.add_argument("--articles", default=str(REPO / "data/pipeline/articles.json"))
    args = ap.parse_args()
    try:
        selected_doc = json.loads(Path(args.selected).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"newsroom_check: cannot read {args.selected}: {e}")
        return 1
    # `--articles none` checks the editor's picks alone (before the writer runs).
    art_path = Path(args.articles)
    articles = None
    if args.articles.lower() != "none" and art_path.is_file():
        articles = json.loads(art_path.read_text(encoding="utf-8"))

    errors, warnings = check(selected_doc, articles)
    stories = selected_doc.get("selected", [])
    print(f"newsroom_check: {len(stories)} stories, "
          f"{sum(1 for s in stories if is_sports(s))} sports, "
          f"types={[s.get('story_type') for s in stories]}")
    for w in warnings:
        print(f"  WARN  {w}")
    for e in errors:
        print(f"  ERROR {e}")
    print("newsroom_check: " + ("FAIL" if errors else "PASS"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
