#!/usr/bin/env python3
"""Append today's selected stories to the newsletter topic ledger.

The ledger gives the story-selector semantic memory of which TOPICS and ANGLES
the paper has already covered, so it can avoid reprinting the same running story
with no new angle (the obsessions pipeline has an equivalent headline log).

Run this at the END of a successful newsletter run — after the push, before
checkpoint cleanup — so only published issues are logged.

Reads:
    data/pipeline/selected.json   — editor output: {date, selected: [...], rationale}
    data/pipeline/articles.json   — what was actually written; each article echoes
                                    the `rank` of the selected story it covers
    data/pipeline/candidates.json — (optional) scout pool, for the newsroom log

Writes:
    data/newsletter_topic_ledger.json  — {"entries": [...]}, trimmed to recent days
    data/newsroom_log.json             — per-issue audit: pool size, picks, what
                                         printed, the editor's rationale

Only PRINTED stories are logged. A selected story the writer could not write is
recorded in the newsroom log as dropped, never in the ledger — the ledger is the
editor's memory of what the reader saw, so it must not claim unprinted stories.

Idempotent: if the ledger already has entries for selected.json's date, it does
nothing, so re-running a same-day issue won't double-log.
"""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SELECTED_PATH = REPO / "data" / "pipeline" / "selected.json"
ARTICLES_PATH = REPO / "data" / "pipeline" / "articles.json"
CANDIDATES_PATH = REPO / "data" / "pipeline" / "candidates.json"
LEDGER_PATH = REPO / "data" / "newsletter_topic_ledger.json"
LOG_PATH = REPO / "data" / "newsroom_log.json"
RETENTION_DAYS = 30
LOG_RETENTION_DAYS = 90


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def parse_date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def printed_headlines_by_rank(articles) -> tuple[dict, bool]:
    """Map selected-story rank -> printed Chinese headline.

    Joins on the `rank` each article echoes from selected.json. Never joins on
    article_id: the writer numbers articles 1..N, so when it skips a story the
    ids shift and every later headline lands on the wrong topic (this corrupted
    e.g. the 2026-11-15 entries). Returns (mapping, echoed) where echoed is False
    for legacy articles.json files that carry no rank field.
    """
    out = {}
    if not isinstance(articles, list):
        return out, False
    echoed = any(isinstance(a, dict) and "rank" in a for a in articles)
    for a in articles:
        if not isinstance(a, dict):
            continue
        key = a.get("rank") if echoed else a.get("article_id")
        if key is not None:
            out[key] = a.get("headline_plain") or a.get("headline") or ""
    return out, echoed


def candidate_count(doc) -> int | None:
    if isinstance(doc, list):
        return len(doc)
    if isinstance(doc, dict):
        for k in ("candidates", "stories"):
            if isinstance(doc.get(k), list):
                return len(doc[k])
    return None


def append_newsroom_log(issue_date, stories, printed_ranks, dropped, selected_doc):
    log = load_json(LOG_PATH)
    issues = log.get("issues", []) if isinstance(log, dict) else []
    issues = [i for i in issues if i.get("date") != issue_date]
    sports = sum(1 for s in stories if str(s.get("topic_id", "")).startswith("sports"))
    issues.append({
        "date": issue_date,
        "candidates": candidate_count(load_json(CANDIDATES_PATH)),
        "selected": len(stories),
        "printed": len(printed_ranks),
        "sports_selected": sports,
        "story_types": [s.get("story_type", "") for s in stories],
        "dropped_by_writer": dropped,
        "rationale": selected_doc.get("rationale", ""),
    })
    cutoff = parse_date(issue_date)
    if cutoff:
        cutoff -= timedelta(days=LOG_RETENTION_DAYS)
        issues = [i for i in issues if (parse_date(i.get("date")) or cutoff) >= cutoff]
    LOG_PATH.write_text(json.dumps({"issues": issues}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")


def main() -> int:
    selected_doc = load_json(SELECTED_PATH)
    if not isinstance(selected_doc, dict):
        print(f"ledger_update: {SELECTED_PATH.name} missing or unreadable; nothing to do")
        return 0

    issue_date = selected_doc.get("date", "")
    stories = selected_doc.get("selected", []) or []
    if not issue_date or not stories:
        print("ledger_update: selected.json has no date or no stories; nothing to do")
        return 0

    ledger = load_json(LEDGER_PATH)
    entries = ledger.get("entries", []) if isinstance(ledger, dict) else []

    # Idempotent: a same-day re-run doesn't re-log ledger entries, but it still
    # writes the newsroom log (the assembler stages that file; a missing path
    # would abort `git add` and the whole issue commit).
    already_logged = any(isinstance(e, dict) and e.get("date") == issue_date for e in entries)

    articles = load_json(ARTICLES_PATH)
    cn_headlines, echoed = printed_headlines_by_rank(articles)
    if isinstance(articles, list) and not echoed:
        print("ledger_update: WARNING articles.json has no `rank` echo; "
              "falling back to article_id (may misalign if the writer skipped a story)")

    stories = [s for s in stories if isinstance(s, dict)]
    if already_logged:
        printed = [s.get("rank") for s in stories
                   if not isinstance(articles, list) or s.get("rank") in cn_headlines]
        dropped = [{"rank": s.get("rank"), "title": s.get("title", "")} for s in stories
                   if s.get("rank") not in printed]
        append_newsroom_log(issue_date, stories, printed, dropped, selected_doc)
        print(f"ledger_update: {issue_date} already in ledger; newsroom log updated, ledger unchanged")
        return 0
    added = 0
    dropped = []
    printed_ranks = []
    for story in stories:
        rank = story.get("rank")
        if isinstance(articles, list) and rank not in cn_headlines:
            dropped.append({"rank": rank, "title": story.get("title", "")})
            continue
        printed_ranks.append(rank)
        entries.append({
            "date": issue_date,
            "rank": rank,
            "topic_id": story.get("topic_id", ""),
            "topic": story.get("topic", ""),
            "story_type": story.get("story_type", ""),
            "angle": story.get("angle") or story.get("new_development", ""),
            "headline": cn_headlines.get(rank) or story.get("title", ""),
        })
        added += 1

    append_newsroom_log(issue_date, stories, printed_ranks, dropped, selected_doc)

    # Trim to the retention window (keep entries within RETENTION_DAYS of this issue).
    cutoff = parse_date(issue_date)
    if cutoff:
        cutoff -= timedelta(days=RETENTION_DAYS)
        entries = [
            e for e in entries
            if not isinstance(e, dict)
            or (parse_date(e.get("date")) is None or parse_date(e.get("date")) >= cutoff)
        ]

    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    LEDGER_PATH.write_text(
        json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"ledger_update: added {added} entries for {issue_date}; "
          f"ledger now holds {len(entries)} entries"
          + (f"; {len(dropped)} selected but unprinted (see newsroom_log)" if dropped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
