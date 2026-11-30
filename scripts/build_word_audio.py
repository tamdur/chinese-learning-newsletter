#!/usr/bin/env python3
"""Build natural word recordings from the MOE 國語辭典簡編本 full-entry audio.

Each full-entry recording (詞目全文聲音檔, 5-part zip, ~15 GB) reads one
dictionary entry; it OPENS with the headword spoken naturally — with real
neutral tones and tone sandhi — followed by a ~1 s pause. We keep that first
utterance (pauses under 0.5 s are inside the word; measured: syllable gaps
<= 0.14 s, pause after the headword ~1.0 s).

Entries are keyed by 字詞號, which the concised dictionary maps to (word,
reading), so a clip is used only when the page shows exactly that reading.

Output (default ~/dubao-words/): wav/<id>.wav + index.json {"詞|ㄓ ㄉㄠˋ": file}.
Reads the 5 parts as one archive without concatenating them on disk.

Usage: python3 scripts/build_word_audio.py --parts ~/dubao-moe/www/part.00*
"""

import argparse
import io
import json
import os
import sys
import wave
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_moe_index import xlsx_rows, norm_reading, fetch, CONCISED_URL, DL  # noqa: E402
from build_syllables import first_utterance, smooth  # noqa: E402

WORD_GAP_S = 0.5


class Chained(io.RawIOBase):
    """Read-only seekable view over several files laid end to end."""

    def __init__(self, paths):
        self.files = [open(p, "rb") for p in paths]
        self.sizes = [os.path.getsize(p) for p in paths]
        self.starts = [sum(self.sizes[:i]) for i in range(len(paths))]
        self.total, self.pos = sum(self.sizes), 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.total + off}[whence]
        return self.pos

    def readinto(self, b):
        n, got = len(b), 0
        while got < n and self.pos < self.total:
            i = max(k for k, s in enumerate(self.starts) if s <= self.pos)
            f = self.files[i]
            f.seek(self.pos - self.starts[i])
            chunk = f.read(min(n - got, self.sizes[i] - (self.pos - self.starts[i])))
            if not chunk:
                break
            b[got:got + len(chunk)] = chunk
            got += len(chunk)
            self.pos += len(chunk)
        return got


def split_syllables(frames: bytes, rate: int, n: int):
    """Split a word clip into n syllable segments, or None if it doesn't
    separate cleanly into exactly n (then we don't guess)."""
    import audioop
    win = int(rate * 0.01) * 2
    rms = [audioop.rms(frames[i:i + win], 2) for i in range(0, len(frames), win)]
    if not rms:
        return None
    for frac in (0.10, 0.14, 0.07, 0.18):
        thr = max(rms) * frac
        segs, on = [], None
        for k, v in enumerate(rms + [0]):
            if v > thr and on is None:
                on = k
            elif v <= thr and on is not None:
                if k - on >= 5:                       # >= 50 ms
                    segs.append((on, k))
                on = None
        if len(segs) == n:
            return [frames[max(0, a - 3) * win:min(len(rms), b + 3) * win] for a, b in segs]
    return None


def harvest_neutral(index: dict, words_out: Path, syl_root: Path) -> list:
    """Neutral-tone syllables (˙ㄗ 子, ˙ㄇㄣ 們, ˙ㄍㄜ 個, ˙ㄓㄜ 著 …) are mostly
    not recorded on their own. Cut them from natural word recordings that
    contain them (桌子, 我們, 這個 …) where the word splits cleanly."""
    si = syl_root / "index.json"
    if not si.exists():
        return []
    sidx = json.loads(si.read_text(encoding="utf-8"))
    have = set(sidx["by_syllable"])
    found = []
    for key, fname in sorted(index.items(), key=lambda kv: len(kv[0])):
        word, g = key.split("|", 1)
        sylls = g.split()
        want = [(k, s) for k, s in enumerate(sylls) if s.startswith("˙") and s not in have]
        if not want:
            continue
        with wave.open(str(words_out / "wav" / fname)) as w:
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
        parts = split_syllables(frames, rate, len(sylls))
        if not parts:
            continue
        for k, s in want:
            if s in have:
                continue
            out = f"neutral_{s.lstrip('˙')}.wav"
            buf = io.BytesIO()
            with wave.open(buf, "wb") as o:
                o.setnchannels(1)
                o.setsampwidth(2)
                o.setframerate(rate)
                o.writeframes(smooth(parts[k], rate))
            (syl_root / "wav" / out).write_bytes(buf.getvalue())
            sidx["by_syllable"][s] = out
            sidx["by_char"][f"{word[k]}|{s}"] = out
            have.add(s)
            found.append(f"{s} from {word}")
    si.write_text(json.dumps(sidx, ensure_ascii=False), encoding="utf-8")
    return found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", nargs="+", required=True)
    ap.add_argument("--out", default=str(Path.home() / "dubao-words"))
    ap.add_argument("--limit", type=int, default=0, help="process only N entries (testing)")
    ap.add_argument("--syllables", default=str(Path.home() / "dubao-syllables"),
                    help="syllable library to add harvested neutral-tone syllables to")
    args = ap.parse_args()
    out = Path(args.out)
    (out / "wav").mkdir(parents=True, exist_ok=True)

    entries = {}   # 字詞號 -> (word, reading)
    for r in list(xlsx_rows(fetch(CONCISED_URL, DL / "dict_concised.zip")))[1:]:
        w, num, g = (r.get("A") or "").strip(), (r.get("B") or "").strip(), norm_reading(r.get("G", ""))
        if len(w) >= 2 and num and g and len(g.split()) == len(w):
            entries[num] = (w, g)

    z = zipfile.ZipFile(io.BufferedReader(Chained(sorted(args.parts)), buffer_size=1 << 20))
    names = [n for n in z.namelist() if n.endswith(".wav")]
    index, odd, unknown, done = {}, [], 0, 0
    for name in names:
        num = Path(name).stem
        if num not in entries:
            unknown += 1
            continue
        word, g = entries[num]
        fname = f"{num}.wav"
        dest = out / "wav" / fname
        if not dest.exists():
            try:
                with wave.open(io.BytesIO(z.read(name))) as w:
                    rate, frames = w.getframerate(), w.readframes(min(w.getnframes(), w.getframerate() * 12))
            except (EOFError, wave.Error, zipfile.BadZipFile, zlib.error) as e:   # a few files are empty/corrupt
                odd.append((num, word, g, f"unreadable: {type(e).__name__}"))
                continue
            seg, dur = first_utterance(frames, rate, merge_gap=WORD_GAP_S)
            # sanity: a word takes ~0.15-0.7 s per syllable
            n = len(word)
            if not (0.15 * n <= dur <= 0.8 * n + 0.4):
                odd.append((num, word, g, round(dur, 2)))
                continue
            buf = io.BytesIO()
            with wave.open(buf, "wb") as o:
                o.setnchannels(1)
                o.setsampwidth(2)
                o.setframerate(rate)
                o.writeframes(smooth(seg, rate))
            dest.write_bytes(buf.getvalue())
        index[f"{word}|{g}"] = fname
        done += 1
        if args.limit and done >= args.limit:
            break
        if done % 5000 == 0:
            print(f"  {done} words...", flush=True)
    harvested = harvest_neutral(index, out, Path(args.syllables))
    stats = {"words": len(index), "rejected_duration": len(odd), "not_in_concised": unknown,
             "neutral_syllables_harvested": harvested}
    (out / "index.json").write_text(json.dumps({"by_word": index, "stats": stats, "rejected": odd[:300]},
                                               ensure_ascii=False), encoding="utf-8")
    print(f"build_word_audio: {stats}")
    if odd:
        print("  rejected, first 10:", odd[:10])
    return 0


if __name__ == "__main__":
    sys.exit(main())
