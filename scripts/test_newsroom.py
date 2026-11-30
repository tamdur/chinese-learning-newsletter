#!/usr/bin/env python3
"""Tests for the newsroom scripts. Run: python3 scripts/test_newsroom.py

Uses temp directories; never touches the real ledger or pipeline files.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_ledger(mod, tmp: Path, selected, articles):
    pipe = tmp / "pipeline"
    pipe.mkdir(parents=True, exist_ok=True)
    (pipe / "selected.json").write_text(json.dumps(selected, ensure_ascii=False))
    (pipe / "articles.json").write_text(json.dumps(articles, ensure_ascii=False))
    mod.SELECTED_PATH = pipe / "selected.json"
    mod.ARTICLES_PATH = pipe / "articles.json"
    mod.LEDGER_PATH = tmp / "ledger.json"
    if hasattr(mod, "LOG_PATH"):
        mod.LOG_PATH = tmp / "log.json"
        mod.CANDIDATES_PATH = pipe / "candidates.json"
    mod.main()
    return json.loads((tmp / "ledger.json").read_text())["entries"]


# The 2026-11-15 failure: the editor picked 5 stories, the writer could not
# write rank 2, so it numbered the remaining four articles 1..4. Joining on
# article_id shifted every later headline onto the wrong topic.
SELECTED = {"date": "2026-11-15", "rationale": "test", "selected": [
    {"rank": 1, "topic": "Chicago city budget", "title": "budget"},
    {"rank": 2, "topic": "AI and scholarship", "title": "ai"},
    {"rank": 3, "topic": "US–China tech trade", "title": "chips"},
    {"rank": 4, "topic": "Culture / year-end lists", "title": "films"},
    {"rank": 5, "topic": "Michigan basketball", "title": "hoops", "topic_id": "sports-michigan"},
]}
ARTICLES = [
    {"article_id": 1, "rank": 1, "headline_plain": "芝加哥預算卡關"},
    {"article_id": 2, "rank": 3, "headline_plain": "六十萬顆輝達晶片卡在香港"},
    {"article_id": 3, "rank": 4, "headline_plain": "經濟學家選出年度好電影"},
    {"article_id": 4, "rank": 5, "headline_plain": "密西根籃球回主場"},
]
EXPECT = {"Chicago city budget": "芝加哥預算卡關",
          "US–China tech trade": "六十萬顆輝達晶片卡在香港",
          "Culture / year-end lists": "經濟學家選出年度好電影",
          "Michigan basketball": "密西根籃球回主場"}


def test_ledger(mod) -> list[str]:
    fails = []
    with tempfile.TemporaryDirectory() as d:
        entries = run_ledger(mod, Path(d), SELECTED, ARTICLES)
        got = {e["topic"]: e["headline"] for e in entries}
        for topic, head in EXPECT.items():
            if got.get(topic) != head:
                fails.append(f"ledger: {topic!r} -> {got.get(topic)!r}, want {head!r}")
        if "AI and scholarship" in got:
            fails.append("ledger: logged unprinted story 'AI and scholarship'")
    return fails


def test_rerun_log(mod) -> list[str]:
    fails = []
    if not hasattr(mod, "LOG_PATH"):
        return fails
    with tempfile.TemporaryDirectory() as d:
        run_ledger(mod, Path(d), SELECTED, ARTICLES)
        (Path(d) / "log.json").unlink()
        run_ledger(mod, Path(d), SELECTED, ARTICLES)  # same date again
        if not (Path(d) / "log.json").exists():
            fails.append("ledger: same-day re-run did not write newsroom_log.json")
    return fails


def test_check() -> list[str]:
    chk = load("newsroom_check", REPO / "scripts/newsroom_check.py")
    fails = []
    good = {"selected": [
        {"rank": i, "title": f"t{i}", "url": "u", "source": "s", "topic": f"topic {i}",
         "topic_id": "ai", "story_type": "news", "reader_already_knows": "nothing",
         "new_to_reader": "x", "when": "today"} for i in range(1, 5)] + [
        {"rank": 5, "title": "Michigan beats X", "url": "u", "source": "s", "topic": "Michigan football",
         "topic_id": "sports-michigan", "story_type": "news", "reader_already_knows": "-",
         "new_to_reader": "x", "when": "today"},
        {"rank": 6, "title": "Arsenal preview", "url": "u", "source": "s", "topic": "Arsenal FC",
         "topic_id": "sports-arsenal", "story_type": "preview", "reader_already_knows": "-",
         "new_to_reader": "x", "when": "today"}]}
    e, _ = chk.check(good, None)
    if e:
        fails.append(f"check: good paper flagged: {e}")
    # The 2026-11-28 production issue shape: 2 stories, no reason given.
    thin = {"selected": good["selected"][4:]}
    e, _ = chk.check(thin, None)
    if not any("stories selected" in x for x in e):
        fails.append("check: thin paper not flagged")
    chi = json.loads(json.dumps(good))
    chi["selected"][0].update(topic="Chicago city budget", topic_id="chicago")
    e, _ = chk.check(chi, None)
    if not any("Chicago" in x for x in e):
        fails.append("check: Chicago local story not flagged")
    three = json.loads(json.dumps(good))
    three["selected"][0].update(topic="Bears", topic_id="sports-chicago", title="Bears win")
    e, _ = chk.check(three, None)
    if not any("sports stories" in x for x in e):
        fails.append("check: 3 sports stories not flagged")
    off = json.loads(json.dumps(good))
    off["selected"][4].update(title="Lions win", topic="Detroit Lions")
    e, _ = chk.check(off, None)
    if not any("outside the remit" in x for x in e):
        fails.append("check: off-remit sports not flagged")
    hockey = json.loads(json.dumps(good))
    hockey["selected"][4].update(topic="Michigan hockey", title="No. 2 Michigan defeats Ferris State, 8-3")
    e, _ = chk.check(hockey, None)
    if not any("outside the remit" in x for x in e):
        fails.append("check: Michigan hockey not flagged as off-remit")
    excused = {"selected": good["selected"][:4] + good["selected"][4:5], "short_paper_reason": "slow day"}
    e, _ = chk.check(excused, None)
    if not any("sports stories" in x for x in e):
        fails.append("check: short_paper_reason wrongly excused a missing sports story")
    il = json.loads(json.dumps(good))
    il["selected"][1].update(topic="Bears stadium", topic_id="policy",
                             title="Illinois lawmakers move to keep the Bears from leaving")
    e, _ = chk.check(il, None)
    if not any("Chicago" in x for x in e):
        fails.append("check: Illinois policy story not flagged")
    arts = [{"rank": 6, "body_html": "<p>阿森納今天</p>"}]
    e, _ = chk.check(good, arts)
    if not any("兵工廠線" in x for x in e):
        fails.append("check: Arsenal slug not enforced")
    return fails


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else "scripts/ledger_update.py"
    mod = load("ledger_update", REPO / which)
    fails = test_ledger(mod) + test_rerun_log(mod) + test_check()
    for f in fails:
        print("FAIL", f)
    print("test_newsroom:", "FAIL" if fails else "PASS", f"({which})")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
