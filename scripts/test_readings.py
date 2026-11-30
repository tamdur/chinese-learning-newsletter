#!/usr/bin/env python3
"""Tests for the reading validator and HTML rebuild. Run: python3 scripts/test_readings.py
Needs data/moe_index.json (python3 scripts/build_moe_index.py)."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import annotate  # noqa: E402
import pron  # noqa: E402
import readings_html  # noqa: E402

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


# 1. A mainland reading of a word MOE knows is repaired to the Taiwan standard.
toks, probs = annotate.check_block("星期天", [{"w": "星期天", "z": ["ㄒㄧㄥ", "ㄑㄧ", "ㄊㄧㄢ"], "g": "Sunday"}])
check(toks[0]["z"] == ["ㄒㄧㄥ", "ㄑㄧˊ", "ㄊㄧㄢ"], f"星期天 not repaired: {toks[0]['z']}")
check(probs, "星期天 repair not logged")

# 2. Concised (school standard) beats revised for neutral tones: 知道 ㄉㄠˋ.
toks, _ = annotate.check_block("知道", [{"w": "知道", "z": ["ㄓ", "ㄉㄠˋ"], "g": "know"}])
check(toks[0]["z"] == ["ㄓ", "ㄉㄠˋ"], "知道 ㄓ ㄉㄠˋ wrongly rejected")

# 3. Malformed zhuyin (pinyin) is replaced.
toks, probs = annotate.check_block("新", [{"w": "新", "z": ["xin1"], "g": "new"}])
check(toks[0]["z"] == ["ㄒㄧㄣ"] and probs, f"pinyin not repaired: {toks}")

# 4. A context-legal reading is kept (validator cannot judge context; gold set does).
toks, probs = annotate.check_block("慢慢地", [{"w": "慢慢", "z": ["ㄇㄢˋ", "ㄇㄢˋ"], "g": "slowly"},
                                             {"w": "地", "z": ["˙ㄉㄜ"], "g": "(adv.)"}])
check(toks[1]["z"] == ["˙ㄉㄜ"] and not probs, f"legal 地 ˙ㄉㄜ changed: {toks} {probs}")

# 5. Tokens that don't reproduce the text are re-segmented, not trusted.
toks, probs = annotate.check_block("臺灣很好", [{"w": "台灣", "z": ["ㄊㄞˊ", "ㄨㄢ"], "g": ""}])
check("".join(t["w"] for t in toks) == "臺灣很好" and probs, "mismatched tokens accepted")

# 6. 台 is looked up as 臺 (MOE headword), so 台灣 gets ㄊㄞˊ, not 台's ㄧˊ.
toks, _ = annotate.check_block("台灣", [{"w": "台灣", "z": ["ㄧˊ", "ㄨㄢ"], "g": "Taiwan"}])
check(toks[0]["z"] == ["ㄊㄞˊ", "ㄨㄢ"], f"台灣 not normalised: {toks[0]['z']}")

# 7. Names keep the model's per-character readings if well-formed.
toks, probs = annotate.check_block("川普", [{"w": "川普", "z": ["ㄔㄨㄢ", "ㄆㄨˇ"], "g": "Trump", "name": True}])
check(toks[0]["z"] == ["ㄔㄨㄢ", "ㄆㄨˇ"] and not probs, f"name changed: {toks} {probs}")

# 8. Azure sapi form: neutral tone as suffix.
check(pron.sapi_ph(["ㄗˋ", "˙ㄗㄞ"]) == "ㄗˋ ㄗㄞ˙", "sapi neutral-tone suffix wrong")

# 9. HTML rebuild: spans carry data-w, digits/Latin stay bare, round-trip text equal.
unit = {"headline_html": "<span class=\"c\">新</span>", "body_html": "<p>Arteta<span class=\"c\">說</span>2<span class=\"c\">次</span>。</p>"}
blocks = readings_html.blocks_from_units([unit])
check([b["text"] for b in blocks] == ["新", "Arteta說2次。"], f"blocks wrong: {blocks}")
rd = {"blocks": [{"id": "u0-h", "tokens": [{"w": "新", "z": ["ㄒㄧㄣ"], "g": "new"}]},
                 {"id": "u0-p0", "tokens": [{"w": "Arteta", "z": [], "g": ""}, {"w": "說", "z": ["ㄕㄨㄛ"], "g": "say"},
                                            {"w": "2", "z": [], "g": ""}, {"w": "次", "z": ["ㄘˋ"], "g": "times"},
                                            {"w": "。", "z": [], "g": ""}]}]}
units, doc, st = readings_html.apply([unit], rd, annotate.options)
body = units[0]["body_html"]
check(st["rebuilt"] == 2, f"not all blocks rebuilt: {st}")
check(readings_html.text_of(body) == "Arteta說2次。", "rebuilt text differs")
check(len(re.findall(r'data-w="\d+"', body)) == 2 and 'data-pa="' in body, f"attributes missing: {body}")
check('<span class="c">。</span>' in body, "punctuation span lost")
check(doc["words"][0]["a"] == pron.audio_id("新", ["ㄒㄧㄣ"]), "audio id mismatch")

# 10. A block whose tokens don't match is left as-is (legacy lookup), not corrupted.
units, doc, st = readings_html.apply([unit], {"blocks": [{"id": "u0-p0", "tokens": [{"w": "X", "z": []}]}]}, annotate.options)
check(units[0]["body_html"] == unit["body_html"] and "u0-p0" in st["skipped"], "mismatched block was rewritten")

# 11. With a segmenter, an unannotated block gets dictionary readings flagged unchecked.
units, doc, st = readings_html.apply([unit], {"blocks": []}, annotate.options, annotate.segment)
check(st["fallback"] and all(w.get("u") for w in doc["words"]), f"fallback not flagged: {st} {doc['words'][:2]}")
check('data-w="' in units[0]["body_html"], "fallback block has no data-w")

# 12. Garbled agent tokens are re-segmented and flagged for retry.
toks, _ = annotate.check_block("臺灣很好", [{"w": "台灣", "z": ["ㄊㄞˊ", "ㄨㄢ"]}])
check(all(t.get("u") for t in toks if t["z"]), "re-segmented tokens not flagged unchecked")

# 13. Zhuyin -> pinyin display (tone marks, ü rules, standalone y/w spellings, neutral tone).
PY = {"ㄒㄧㄥ": "xīng", "ㄑㄧˊ": "qí", "ㄌㄩˋ": "lǜ", "ㄋㄩㄝˋ": "nüè", "ㄑㄩˋ": "qù", "ㄒㄩㄥˊ": "xióng",
      "ㄩㄥˋ": "yòng", "ㄨㄥ": "wēng", "ㄉㄨㄥ": "dōng", "ㄌㄧㄡˋ": "liù", "ㄉㄨㄟˋ": "duì", "˙ㄇㄣ": "men",
      "ㄦˊ": "ér", "ㄅㄛ": "bō", "ㄓㄨㄛˊ": "zhuó", "ㄕˋ": "shì", "ㄐㄩㄢˇ": "juǎn", "ㄧㄡˇ": "yǒu"}
for z, want in PY.items():
    check(pron.zhuyin_to_pinyin(z) == want, f"pinyin {z}: {pron.zhuyin_to_pinyin(z)} != {want}")
check(doc["words"] and "p" in doc["words"][0], "readings words lack pinyin")

for f in fails:
    print("FAIL", f)
print("test_readings:", "FAIL" if fails else "PASS", "(13 groups)")
sys.exit(1 if fails else 0)
