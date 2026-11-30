"""Bridge between content units (headline_html/body_html) and per-token readings.

- blocks_from_units(): the text blocks the annotator reads (one per headline
  and per body paragraph), with stable ids shared by every step.
- apply(): rebuild each block's HTML from its validated tokens, so every
  <span class="c"> carries data-w (its word's index in the page's word table)
  and each body paragraph carries data-pa (its audio id). Rebuilding from the
  tokens — rather than stamping the writer's spans — guarantees alignment; a
  block whose tokens don't reproduce its text is left untouched (legacy lookup).

Used by scripts/blocks.py (before annotation) and scripts/assemble.py (after).
"""

import html as htmllib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pron  # noqa: E402

CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
# Characters the writer wraps in spans (CJK + full-width punctuation).
WRAPPED = re.compile(r"[　-〿㐀-䶿一-鿿豈-﫿＀-￯—…·‧「」『』]")
P_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S)


def text_of(fragment: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", "", fragment or ""))


def _paragraphs(body_html: str) -> list[str]:
    ps = P_RE.findall(body_html or "")
    return ps if ps else [body_html or ""]


def blocks_from_units(units: list[dict]) -> list[dict]:
    blocks = []
    for i, u in enumerate(units):
        blocks.append({"id": f"u{i}-h", "text": text_of(u.get("headline_html", ""))})
        for k, p in enumerate(_paragraphs(u.get("body_html", ""))):
            t = text_of(p)
            if t.strip():
                blocks.append({"id": f"u{i}-p{k}", "text": t})
        for k, q in enumerate(u.get("questions") or []):
            if str(q).strip():
                blocks.append({"id": f"u{i}-q{k}", "text": str(q).strip()})
    return blocks


class _Words:
    def __init__(self):
        self.table, self.index = [], {}

    def add(self, t: dict) -> int:
        key = (t["w"], " ".join(t["z"]), t.get("g", ""), bool(t.get("u")))
        if key not in self.index:
            self.index[key] = len(self.table)
            row = {"t": t["w"], "z": t["z"], "p": pron.pinyin_word(t["z"]), "g": t.get("g", ""),
                   "a": pron.audio_id(t["w"], t["z"])}
            if t.get("u"):
                row["u"] = 1            # dictionary reading, not checked in context
            self.table.append(row)
        return self.index[key]


def _render(tokens: list[dict], words: _Words) -> str:
    out = []
    for t in tokens:
        wi = words.add(t) if t.get("z") else None
        for ch in t["w"]:
            esc = htmllib.escape(ch, quote=False)
            if WRAPPED.match(ch):
                attr = f' data-w="{wi}"' if (wi is not None and CJK.match(ch)) else ""
                out.append(f'<span class="c"{attr}>{esc}</span>')
            else:
                out.append(esc)
    return "".join(out)


def _pinned(tokens: list[dict], options) -> list[dict]:
    """Paragraph-audio tokens; pin only words whose reading is context-dependent
    (MOE allows more than one), so the voice keeps natural prosody elsewhere."""
    return [{"w": t["w"], "z": t["z"], "pin": bool(t.get("z")) and len(options(t["w"]) or [None]) > 1}
            for t in tokens]


def apply(units: list[dict], readings: dict, options, segment=None) -> tuple[list[dict], dict, dict]:
    """Returns (new_units, readings_doc, stats). `options(word)` -> MOE readings.
    `segment(text)` -> [[word, readings]]: if given, a block with no usable
    annotation gets dictionary readings flagged "u" (shown as unchecked) rather
    than no readings at all."""
    by_id = {b["id"]: b["tokens"] for b in readings.get("blocks", [])}
    words, paras = _Words(), {}
    stats = {"blocks": 0, "rebuilt": 0, "skipped": [], "fallback": []}

    def usable(bid, text):
        toks = by_id.get(bid)
        if toks and "".join(t["w"] for t in toks) == text:
            return toks
        if segment is None:
            return None
        stats["fallback"].append(bid)
        return [{"w": w, "z": (o[0].split() if o else []), "g": "", "u": True} for w, o in segment(text)]
    new_units = []
    for i, u in enumerate(units):
        u = dict(u)
        bid = f"u{i}-h"
        stats["blocks"] += 1
        toks = usable(bid, text_of(u.get("headline_html", "")))
        if toks:
            u["headline_html"] = _render(toks, words)
            stats["rebuilt"] += 1
        else:
            stats["skipped"].append(bid)
        body = u.get("body_html", "")
        ps = _paragraphs(body)
        new_ps = []
        for k, p in enumerate(ps):
            bid = f"u{i}-p{k}"
            t = text_of(p)
            if not t.strip():
                continue
            stats["blocks"] += 1
            toks = usable(bid, t)
            if toks:
                ptoks = _pinned(toks, options)
                aid = pron.audio_id(t, [" ".join(x["z"]) for x in toks if x.get("z")])
                paras[bid] = {"a": aid, "tokens": ptoks}
                new_ps.append(f'<p data-pa="{aid}">{_render(toks, words)}</p>')
                stats["rebuilt"] += 1
            else:
                new_ps.append(f"<p>{p}</p>" if P_RE.search(body) else p)
                stats["skipped"].append(bid)
        u["body_html"] = "".join(new_ps)
        qhtml = []
        for k, q in enumerate(u.get("questions") or []):
            q = str(q).strip()
            if not q:
                continue
            stats["blocks"] += 1
            toks = usable(f"u{i}-q{k}", q)
            qhtml.append(_render(toks, words) if toks else htmllib.escape(q))
            if toks:
                stats["rebuilt"] += 1
        u["questions_html"] = qhtml
        new_units.append(u)
    return new_units, {"v": 1, "words": words.table, "paras": paras}, stats
