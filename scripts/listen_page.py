#!/usr/bin/env python3
"""Write docs/listen.html: Ted's by-ear check of the word audio (on agentbox).

Part 1 — blind: 20 characters with two readings; each plays ONE of them (random)
and Ted picks the zhuyin he hears. Scores whether the recording chosen for a
reading really is that reading.
Part 2 — stitched words from the paper; Ted marks each sounds-right / off.

Audio comes from the server's /say endpoint (syllable library). The page is not
committed (gitignored); regenerate any time.

Usage: python3 scripts/listen_page.py [--out docs/listen.html]
"""

import argparse
import html
import json
import random
from pathlib import Path
from urllib.parse import quote

PAIRS = [
    ("長", "ㄔㄤˊ", "ㄓㄤˇ"), ("行", "ㄒㄧㄥˊ", "ㄏㄤˊ"), ("地", "ㄉㄧˋ", "˙ㄉㄜ"), ("重", "ㄓㄨㄥˋ", "ㄔㄨㄥˊ"),
    ("還", "ㄏㄞˊ", "ㄏㄨㄢˊ"), ("種", "ㄓㄨㄥˇ", "ㄓㄨㄥˋ"), ("調", "ㄊㄧㄠˊ", "ㄉㄧㄠˋ"), ("得", "ㄉㄜˊ", "˙ㄉㄜ"),
    ("好", "ㄏㄠˇ", "ㄏㄠˋ"), ("為", "ㄨㄟˊ", "ㄨㄟˋ"), ("惡", "ㄜˋ", "ㄨˋ"), ("了", "˙ㄌㄜ", "ㄌㄧㄠˇ"),
    ("著", "˙ㄓㄜ", "ㄓㄨㄛˊ"), ("說", "ㄕㄨㄛ", "ㄩㄝˋ"), ("便", "ㄅㄧㄢˋ", "ㄆㄧㄢˊ"), ("的", "˙ㄉㄜ", "ㄉㄧˋ"),
    ("差", "ㄔㄚ", "ㄔㄞ"), ("數", "ㄕㄨˋ", "ㄕㄨˇ"), ("樂", "ㄌㄜˋ", "ㄩㄝˋ"), ("覺", "ㄐㄩㄝˊ", "ㄐㄧㄠˋ"),
]
WORDS = [("我們", "ㄨㄛˇ ˙ㄇㄣ"), ("孩子", "ㄏㄞˊ ˙ㄗ"), ("東西", "ㄉㄨㄥ ˙ㄒㄧ"), ("知道", "ㄓ ㄉㄠˋ"),
         ("星期天", "ㄒㄧㄥ ㄑㄧˊ ㄊㄧㄢ"), ("臺灣", "ㄊㄞˊ ㄨㄢ"), ("銀行", "ㄧㄣˊ ㄏㄤˊ"), ("執行長", "ㄓˊ ㄒㄧㄥˊ ㄓㄤˇ"),
         ("什麼", "ㄕㄣˊ ˙ㄇㄜ"), ("這個", "ㄓㄜˋ ˙ㄍㄜ"), ("看著", "ㄎㄢˋ ˙ㄓㄜ"), ("黃仁勳", "ㄏㄨㄤˊ ㄖㄣˊ ㄒㄩㄣ"),
         ("密西根", "ㄇㄧˋ ㄒㄧ ㄍㄣ"), ("慢慢地", "ㄇㄢˋ ㄇㄢˋ ˙ㄉㄜ")]


def say(t, z):
    return f"say?t={quote(t)}&z={quote(z)}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/listen.html")
    args = ap.parse_args()
    rng = random.Random(20261130)
    rows, answers = [], []
    for i, (w, a, b) in enumerate(PAIRS):
        z = rng.choice([a, b])
        answers.append(z)
        opts = "".join(f'<label><input type="radio" name="q{i}" value="{html.escape(o)}"> {html.escape(o)}</label>'
                       for o in rng.sample([a, b], 2))
        rows.append(f'<li><span class="w">{w}</span><button data-src="{html.escape(say(w, z))}">▶</button>{opts}</li>')
    words = "".join(
        f'<li><span class="w">{w}</span> <span class="z">{html.escape(z)}</span>'
        f'<button data-src="{html.escape(say(w, z))}">▶</button>'
        f'<label><input type="checkbox" name="off{i}"> sounds off</label></li>'
        for i, (w, z) in enumerate(WORDS))
    Path(args.out).write_text(f"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Listening check</title>
<style>body{{font:17px system-ui;background:#1a1a2e;color:#e0dcd4;max-width:640px;margin:20px auto;padding:0 16px}}
li{{margin:12px 0;display:flex;flex-wrap:wrap;align-items:center;gap:8px}} .w{{font-size:28px;min-width:2.5em}}
.z{{color:#c9b98f}} button{{font-size:16px;padding:6px 14px;border-radius:999px;border:1px solid #4a4a64;background:#34344c;color:#e0dcd4}}
label{{white-space:nowrap}} h2{{margin-top:28px}}</style>
<h1>Listening check</h1>
<h2>1 · Which reading do you hear?</h2><p>Each plays one of its two readings. Pick what you hear.</p>
<ol>{''.join(rows)}</ol>
<h2>2 · Words</h2><p>Dictionary words play a natural recording of the whole word; others (names, 看著, 慢慢地…) are stitched from syllables. Tick any that sound wrong — including clicks.</p>
<ol>{words}</ol>
<p><button id="score">Score</button> <span id="r"></span></p>
<p style="color:#8f8a84;font-size:13px">Recordings: 教育部《國語辭典簡編本》, CC BY-ND 3.0 TW.</p>
<script>
var player=new Audio();
document.querySelectorAll('button[data-src]').forEach(function(b){{b.onclick=function(){{player.src=b.dataset.src;player.play();}};}});
var A={json.dumps(answers, ensure_ascii=False)};
document.getElementById('score').onclick=function(){{var ok=0,bad=[];A.forEach(function(a,i){{var s=document.querySelector('input[name=q'+i+']:checked');if(s&&s.value===a)ok++;else bad.push(i+1);}});
var off=[].slice.call(document.querySelectorAll('input[type=checkbox]:checked')).length;
document.getElementById('r').textContent='Part 1: '+ok+'/'+A.length+(bad.length?' (mismatched: '+bad.join(', ')+')':'')+' · Part 2: '+off+' marked off';}};
</script></html>""", encoding="utf-8")
    print(f"listen_page: {len(PAIRS)} blind items + {len(WORDS)} words -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
