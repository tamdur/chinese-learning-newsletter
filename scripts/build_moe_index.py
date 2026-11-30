#!/usr/bin/env python3
"""Build the Taiwan-standard reading index from the MOE dictionaries.

Authority order (see plans/pronunciation-webapp.md):
  1. 國語辭典簡編本 (concised) — follows the 國語一字多音審訂表, the school
     standard; ranks a character's readings (多音排序); gives 一/不 sandhi and
     optional neutral tones as 變體注音.
  2. 重編國語辭典修訂本 (revised, via g0v) — fallback for classical/Buddhist
     vocabulary and place names; keeps more Beijing-style neutral tones, so
     never preferred when the concised dictionary has the word.
CEDICT is NOT a reading source (mainland standard); English glosses only.

Data: MOE open data, CC BY-ND 3.0 TW (format conversion permitted); g0v
conversion CC0. Downloaded once into data/moe/ (gitignored).

Output: data/moe_index.json (gitignored), {word: {"c": [...], "r": [...], "v": [...]}}
  c = concised readings (primary first), r = revised readings,
  v = concised variant/sandhi readings. Each reading is space-separated
  syllables with neutral tone as a leading ˙.

Usage: python3 scripts/build_moe_index.py [--force]
"""

import argparse
import html
import json
import lzma
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DL = REPO / "data" / "moe"
OUT = REPO / "data" / "moe_index.json"
CONCISED_URL = ("https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/"
                "download/dict_concised_2014_20260929.zip")
REVISED_URL = "https://raw.githubusercontent.com/g0v/moedict-data/master/dict-revised.json.xz"

# Lookup normalisation: MOE headwords use these forms.
VARIANTS = {"台": "臺", "勳": "勛"}


def norm_word(w: str) -> str:
    return "".join(VARIANTS.get(ch, ch) for ch in w)


def norm_reading(r: str) -> str:
    r = (r or "").replace("　", " ").replace("　", " ").strip()
    r = re.sub(r"（[^）]*）|\([^)]*\)", "", r)        # drop annotations like （又音）
    sylls = []
    for s in r.split():
        if s.endswith("˙") and not s.startswith("˙"):
            s = "˙" + s[:-1]
        sylls.append(s)
    return " ".join(sylls)


def fetch(url: str, dest: Path) -> Path:
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "dubao-moe-index"})
        with urllib.request.urlopen(req, timeout=120) as r:
            dest.write_bytes(r.read())
    return dest


def xlsx_rows(path: Path):
    """Minimal stdlib xlsx reader (sharedStrings + sheet1)."""
    with zipfile.ZipFile(path) as outer:
        names = outer.namelist()
        inner = next((n for n in names if n.endswith(".xlsx")), None)
        z = zipfile.ZipFile(outer.open(inner)) if inner else outer
        ss = z.read("xl/sharedStrings.xml").decode("utf-8")
        strs = [html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>",
                re.sub(r"<rPh.*?</rPh>", "", si, flags=re.S), flags=re.S)))
                for si in re.findall(r"<si>(.*?)</si>", ss, flags=re.S)]
        sh = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    for r in re.finditer(r"<row [^>]*>(.*?)</row>", sh, flags=re.S):
        d = {}
        for c in re.finditer(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r.group(1), flags=re.S):
            col, attrs, body = c.groups()
            if body is None:
                continue
            v = re.search(r"<v>(.*?)</v>", body, flags=re.S)
            if 't="s"' in attrs and v:
                d[col] = strs[int(v.group(1))]
            elif v:
                d[col] = html.unescape(v.group(1))
            else:
                t = re.findall(r"<t[^>]*>(.*?)</t>", body, flags=re.S)
                if t:
                    d[col] = html.unescape("".join(t))
        yield d


def build() -> dict:
    idx: dict[str, dict] = {}

    # Concised: A=headword, F=多音排序, G=注音, H=變體類型, I=變體注音
    rows = list(xlsx_rows(fetch(CONCISED_URL, DL / "dict_concised.zip")))[1:]
    ranked: dict[str, list] = {}
    for r in rows:
        w = (r.get("A") or "").strip()
        g = norm_reading(r.get("G", ""))
        if not w or not g:
            continue
        try:
            rank = int((r.get("F") or "0").strip() or 0)
        except ValueError:
            rank = 0
        ranked.setdefault(w, []).append((rank if rank > 0 else 99, g))
        v = norm_reading(r.get("I", ""))
        if v:
            e = idx.setdefault(w, {})
            if v not in e.setdefault("v", []):
                e["v"].append(v)
    for w, lst in ranked.items():
        e = idx.setdefault(w, {})
        e["c"] = [g for _, g in sorted(lst, key=lambda t: t[0])]
        e["c"] = list(dict.fromkeys(e["c"]))

    # Revised (g0v JSON): [{title, heteronyms: [{bopomofo}]}]
    raw = lzma.decompress(fetch(REVISED_URL, DL / "dict-revised.json.xz").read_bytes())
    for ent in json.loads(raw):
        w = ent.get("title", "")
        if not w or "{" in w:          # skip entries with unencoded-character placeholders
            continue
        for h in ent.get("heteronyms", []):
            b = norm_reading(h.get("bopomofo", ""))
            if b and len(b.split()) == len(w):
                e = idx.setdefault(w, {})
                if b not in e.setdefault("r", []):
                    e["r"].append(b)
    return idx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if OUT.exists() and not args.force:
        print(f"moe_index: {OUT.name} exists ({OUT.stat().st_size // 1_000_000} MB); --force to rebuild")
        return 0
    idx = build()
    OUT.write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_c = sum(1 for e in idx.values() if "c" in e)
    print(f"moe_index: {len(idx)} headwords ({n_c} in concised) -> {OUT.relative_to(REPO)} "
          f"({OUT.stat().st_size // 1_000_000} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
