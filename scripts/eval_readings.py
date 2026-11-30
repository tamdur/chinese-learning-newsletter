#!/usr/bin/env python3
"""Score pronunciation against the gold set (Taiwan MOE readings in context).

Gold: JSONL with page, sentence, index, char, zhuyin, alt[], category
(built independently from real issues; see plans/pronunciation-webapp.md).

Modes:
  --baseline         what readers see today: the page's legacy glossary JSON,
                     longest-match lookup within the block (as _shared.js did)
  --pred FILE        annotator output: JSONL {"sentence": ..., "tokens": [{"w","z"}]}

Prints accuracy overall and by category, and lists misses.
"""

import argparse
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pron  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def norm(z: str) -> str:
    return pron.normalize(z.replace("　", ""))


def acceptable(item) -> set:
    return {norm(item["zhuyin"])} | {norm(a) for a in item.get("alt", []) or []}


def glossary_for(page: str):
    m = re.search(r"(?:archive/)?(?:(wisdom|obsessions)/)?(\d{4}-\d{2}-\d{2})", page)
    ptype = m.group(1) or "newsletter"
    g = REPO / "docs" / "glossary" / f"{ptype}-{m.group(2)}.json"
    return json.loads(g.read_text(encoding="utf-8")) if g.exists() else None


def baseline_reading(item, gl, cache={}):
    """Longest match (≤6 chars) around the target, within the sentence, using
    only CJK characters (punctuation/digits were not spans in the old lookup)."""
    s, i = item["sentence"], item["index"]
    chars = [(k, ch) for k, ch in enumerate(s) if re.match(r"[㐀-鿿]", ch)]
    pos = next((n for n, (k, _) in enumerate(chars) if k == i), None)
    if pos is None or gl is None:
        return None
    text = [ch for _, ch in chars]
    for L in range(min(6, len(text)), 0, -1):
        for st in range(max(0, pos - L + 1), min(pos, len(text) - L) + 1):
            w = "".join(text[st:st + L])
            if w in gl:
                sy = str(gl[w].get("zhuyin", "")).split()
                return sy[pos - st] if len(sy) == L else None
    return None


def pred_reading(item, preds):
    toks = preds.get(item["sentence"])
    if not toks:
        return None
    k = 0
    for t in toks:
        w, z = t["w"], t.get("z") or []
        for j, ch in enumerate(w):
            if k == item["index"]:
                return z[j] if j < len(z) else None
            k += 1
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--baseline", action="store_true")
    g.add_argument("--pred")
    ap.add_argument("--show", type=int, default=25, help="misses to print")
    args = ap.parse_args()

    gold = [json.loads(l) for l in open(args.gold, encoding="utf-8") if l.strip()]
    preds = {}
    if args.pred:
        for l in open(args.pred, encoding="utf-8"):
            if l.strip():
                d = json.loads(l)
                preds[d["sentence"]] = d["tokens"]

    by = collections.defaultdict(lambda: [0, 0])
    misses = []
    for it in gold:
        got = baseline_reading(it, glossary_for(it["page"])) if args.baseline else pred_reading(it, preds)
        ok = got is not None and norm(got) in acceptable(it)
        for key in ("ALL", it["category"]):
            by[key][0] += ok
            by[key][1] += 1
        if not ok:
            misses.append((it["category"], it["char"], it["word"], it["zhuyin"], got, it["sentence"][:40]))

    for k in ["ALL"] + sorted(x for x in by if x != "ALL"):
        c, n = by[k]
        print(f"{k:22} {c:4}/{n:<4} {c / n:6.1%}")
    print(f"\nmisses ({len(misses)}), first {args.show}:")
    for m in misses[: args.show]:
        print("  ", *m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
