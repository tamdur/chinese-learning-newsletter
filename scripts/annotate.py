#!/usr/bin/env python3
"""Context-correct Taiwan readings: prepare -> (reading-annotator agent) -> validate.

prepare:  split each content block into a candidate segmentation by longest
          match against the MOE index, listing every MOE reading per token.
          Writes data/pipeline/annotate_in.json for the agent.
validate: check the agent's tokens (data/pipeline/annotate_out.json) and write
          data/pipeline/readings.json. Hard rules:
            - tokens reproduce each block's text exactly, in order
            - each CJK character has exactly one well-formed zhuyin syllable
            - a word MOE knows must use one of MOE's readings for that word;
              otherwise each character must use one of MOE's readings for
              that character, unless the token is flagged as a name/loan
          A violation is replaced by the MOE primary reading and logged, so a
          page is never published with an out-of-dictionary reading.

Usage:
    python3 scripts/annotate.py prepare --blocks FILE      # [{"id","text"}]
    python3 scripts/annotate.py validate
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pron  # noqa: E402
from build_moe_index import norm_word, OUT as MOE_PATH  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
PIPE = REPO / "data" / "pipeline"
IN_PATH = PIPE / "annotate_in.json"
OUT_PATH = PIPE / "annotate_out.json"
READINGS_PATH = PIPE / "readings.json"
CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
MAXLEN = 8

_moe = None


def moe() -> dict:
    global _moe
    if _moe is None:
        _moe = json.loads(MOE_PATH.read_text(encoding="utf-8"))
    return _moe


def options(word: str) -> list[str]:
    """All MOE readings for a word: concised (primary first), variants, revised."""
    e = moe().get(norm_word(word)) or {}
    return list(dict.fromkeys(e.get("c", []) + e.get("v", []) + e.get("r", [])))


def segment(text: str) -> list[list]:
    """[[token, [readings...]], ...]; non-CJK runs are their own tokens with []."""
    out, i = [], 0
    while i < len(text):
        if not CJK.match(text[i]):
            j = i
            while j < len(text) and not CJK.match(text[j]):
                j += 1
            out.append([text[i:j], []])
            i = j
            continue
        for L in range(min(MAXLEN, len(text) - i), 0, -1):
            w = text[i:i + L]
            if not all(CJK.match(c) for c in w):
                continue
            if L == 1 or norm_word(w) in moe():
                out.append([w, options(w)])
                i += L
                break
    return out


def prepare(blocks: list[dict]) -> dict:
    return {"blocks": [{"id": b["id"], "text": b["text"], "cands": segment(b["text"])} for b in blocks]}


def check_block(text: str, tokens: list[dict]) -> tuple[list[dict], list[str]]:
    """Return (fixed tokens, problems). Tokens: {"w","z":[...],"g","name"?}."""
    probs = []
    if "".join(t.get("w", "") for t in tokens) != text:
        probs.append("tokens do not reproduce the text; re-segmented from dictionary")
        tokens = [{"w": w, "z": (opts[0].split() if opts else []), "g": "", "u": True}
                  for w, opts in segment(text)]
    fixed = []
    for t in tokens:
        w = t.get("w", "")
        cjk = [c for c in w if CJK.match(c)]
        if not cjk:
            fixed.append({"w": w, "z": [], "g": t.get("g", "")})
            continue
        z = [pron.normalize(s) for s in (t.get("z") or [])]
        bad_shape = len(z) != len(w) or not all(pron.valid_syllable(s) for s in z) or len(cjk) != len(w)
        if len(cjk) != len(w):          # mixed token (e.g. CJK+digit): split it
            for ch in w:
                o = options(ch) if CJK.match(ch) else []
                fixed.append({"w": ch, "z": (o[0].split() if o else []), "g": ""})
            probs.append(f"{w}: mixed token split")
            continue
        word_opts = options(w)
        if not bad_shape and word_opts and " ".join(z) in word_opts:
            fixed.append({**t, "z": z})
            continue
        if not bad_shape and not word_opts:
            ok = all((not options(ch)) or s in options(ch) for ch, s in zip(w, z))
            if ok or t.get("name"):
                fixed.append({**t, "z": z})
                continue
        # Repair: word's primary MOE reading, else per-character primaries
        if word_opts:
            nz = word_opts[0].split()
        else:
            nz = [(options(ch)[0] if options(ch) else (z[k] if k < len(z) and pron.valid_syllable(z[k]) else ""))
                  for k, ch in enumerate(w)]
            nz = [x.split()[0] if x else "" for x in nz]
        probs.append(f"{w}: {' '.join(z) or '∅'} not allowed by MOE -> {' '.join(nz)}")
        fixed.append({**t, "z": nz})
    return fixed, probs


def validate() -> int:
    src = json.loads(IN_PATH.read_text(encoding="utf-8"))
    got = {}
    # annotate_out.json, then any retry output (annotate_out_retry.json) on top
    for path in (OUT_PATH, PIPE / "annotate_out_retry.json"):
        if path.exists():
            try:
                for b in json.loads(path.read_text(encoding="utf-8")).get("blocks", []):
                    if b.get("tokens"):
                        got[b["id"]] = b["tokens"]
            except json.JSONDecodeError:
                print(f"annotate: {path.name} unreadable; ignoring")
    blocks, n_probs, retry = [], 0, []
    for b in src["blocks"]:
        toks, probs = check_block(b["text"], got.get(b["id"], []))
        if any(t.get("u") for t in toks):
            retry.append(b["id"])
        for p in probs:
            print(f"  {b['id']}: {p}")
        n_probs += len(probs)
        blocks.append({"id": b["id"], "tokens": toks})
    READINGS_PATH.write_text(json.dumps({"blocks": blocks}, ensure_ascii=False), encoding="utf-8")
    n_tok = sum(len(b["tokens"]) for b in blocks)
    print(f"annotate: {len(blocks)} blocks, {n_tok} tokens, {n_probs} repaired -> {READINGS_PATH.name}")
    retry_path = PIPE / "annotate_retry.json"
    if retry:
        # Blocks the agent missed or garbled carry dictionary readings flagged
        # unchecked. The orchestrator re-dispatches the annotator for exactly
        # these once (prepare --only), then validates again.
        retry_path.write_text(json.dumps(retry), encoding="utf-8")
        print(f"annotate: {len(retry)} blocks need re-annotation: {retry} -> {retry_path.name}")
        return 3
    retry_path.unlink(missing_ok=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--blocks", help="JSON list of {id, text}")
    src.add_argument("--articles", help="content units (articles.json): blocks are derived")
    p.add_argument("--out", default=str(IN_PATH))
    p.add_argument("--only", help="JSON list of block ids (e.g. data/pipeline/annotate_retry.json)")
    sub.add_parser("validate")
    args = ap.parse_args()
    if args.cmd == "prepare":
        if args.articles:
            import readings_html
            blocks = readings_html.blocks_from_units(
                json.loads(Path(args.articles).read_text(encoding="utf-8")))
        else:
            blocks = json.loads(Path(args.blocks).read_text(encoding="utf-8"))
        if args.only:
            keep = set(json.loads(Path(args.only).read_text(encoding="utf-8")))
            blocks = [b for b in blocks if b["id"] in keep]
        Path(args.out).write_text(json.dumps(prepare(blocks), ensure_ascii=False, indent=0), encoding="utf-8")
        print(f"annotate: prepared {len(blocks)} blocks -> {args.out}")
        return 0
    return validate()


if __name__ == "__main__":
    sys.exit(main())
