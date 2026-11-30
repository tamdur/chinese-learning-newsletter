#!/usr/bin/env python3
"""Build the syllable library from the MOE 國語辭典簡編本 recordings (on agentbox).

Each recording (one per character per reading, ~8.5 s) says: the character,
its radical and stroke count, then the character again and its zhuyin spelling.
The FIRST utterance (~0.2-0.6 s) is the character in that entry's reading, so
we keep exactly that segment.

Readings come from the dictionary itself: the audio zip's index gives
字詞號 -> character; the concised dictionary gives 字詞號 -> 注音.

Output (default ~/dubao-syllables/): wav/<id>.wav (trimmed, mono 16-bit) and
index.json {by_char: {"字|ㄓㄨˋ": file}, by_syllable: {"ㄓㄨˋ": file}, stats}.

Usage: python3 scripts/build_syllables.py --zip ~/dubao-moe/word_audio.zip
"""

import argparse
import audioop
import io
import json
import re
import sys
import wave
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_moe_index import xlsx_rows, norm_reading, fetch, CONCISED_URL, DL  # noqa: E402

WIN_S = 0.02        # analysis window
MERGE_GAP_S = 0.12  # gaps shorter than this are inside one utterance
PAD_S = 0.03


FADE_IN_S, FADE_OUT_S = 0.015, 0.03


def smooth(seg: bytes, rate: int) -> bytes:
    """Remove DC offset and fade the edges. A cut that starts or ends mid-wave
    jumps from silence to a non-zero sample, which is heard as a sharp click."""
    import array
    a = array.array("h", seg)
    if not a:
        return seg
    dc = sum(a) // len(a)
    n_in, n_out = min(len(a), int(rate * FADE_IN_S)), min(len(a), int(rate * FADE_OUT_S))
    for i in range(len(a)):
        v = a[i] - dc
        if i < n_in:
            v = v * i / n_in
        k = len(a) - 1 - i
        if k < n_out:
            v = v * k / n_out
        a[i] = max(-32768, min(32767, int(v)))
    return a.tobytes()


def first_utterance(frames: bytes, rate: int, merge_gap: float = MERGE_GAP_S) -> tuple[bytes, float]:
    """First real utterance: found with a 6%-of-peak threshold (ignoring blips
    under 80 ms), then widened while energy stays above 1% of peak, so quiet
    fricative onsets (ㄈ f, ㄙ s, ㄒ x, ㄏ h) and soft endings are kept."""
    win = int(rate * WIN_S) * 2
    rms = [audioop.rms(frames[i:i + win], 2) for i in range(0, len(frames), win)]
    if not rms:
        return b"", 0.0
    peak = max(rms)
    hi, lo = peak * 0.06, peak * 0.015
    segs, on = [], None
    for k, v in enumerate(rms + [0]):
        if v > hi and on is None:
            on = k
        elif v <= hi and on is not None:
            segs.append([on, k])
            on = None
    merged = []
    for a, b in segs:
        if merged and (a - merged[-1][1]) * WIN_S < merge_gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    merged = [m for m in merged if (m[1] - m[0]) * WIN_S >= 0.08]
    if not merged:
        return b"", 0.0
    a, b = merged[0]
    ext = int(0.15 / WIN_S)          # a consonant onset/offset lasts < ~150 ms
    a0, b0 = a, b
    while a > 0 and a0 - a < ext and rms[a - 1] > lo:
        a -= 1
    while b < len(rms) and b - b0 < ext and rms[b] > lo and (len(merged) < 2 or b < merged[1][0] - 2):
        b += 1
    pad = int(PAD_S / WIN_S)
    a, b = max(0, a - pad), min(len(rms), b + pad)
    return frames[a * win:b * win], (b - a) * WIN_S


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--out", default=str(Path.home() / "dubao-syllables"))
    args = ap.parse_args()
    out = Path(args.out)
    (out / "wav").mkdir(parents=True, exist_ok=True)

    # 字詞號 -> (char, reading, rank) from the concised dictionary
    readings = {}
    for r in list(xlsx_rows(fetch(CONCISED_URL, DL / "dict_concised.zip")))[1:]:
        w, num, g = (r.get("A") or "").strip(), (r.get("B") or "").strip(), norm_reading(r.get("G", ""))
        if len(w) == 1 and num and g:
            try:
                rank = int((r.get("F") or "0").strip() or 0)
            except ValueError:
                rank = 0
            readings[num] = (w, g, rank or 1)

    z = zipfile.ZipFile(args.zip)
    by_char, by_syl, durs, missing, odd = {}, {}, [], [], []
    for name in sorted(n for n in z.namelist() if n.endswith(".wav")):
        num = Path(name).stem                      # e.g. 1147, 6616A
        info = readings.get(num) or readings.get(re.sub(r"[A-Z]$", "", num))
        if not info:
            missing.append(num)
            continue
        ch, g, rank = info
        with wave.open(io.BytesIO(z.read(name))) as w:
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
        seg, dur = first_utterance(frames, rate)
        if not (0.08 <= dur <= 1.2):
            odd.append((num, ch, g, round(dur, 2)))
            continue
        fname = f"{num}.wav"
        buf = io.BytesIO()
        with wave.open(buf, "wb") as o:
            o.setnchannels(1)
            o.setsampwidth(2)
            o.setframerate(rate)
            o.writeframes(smooth(seg, rate))
        (out / "wav" / fname).write_bytes(buf.getvalue())
        durs.append(dur)
        by_char[f"{ch}|{g}"] = fname
        if g not in by_syl or rank == 1:           # prefer a character's primary reading
            by_syl[g] = fname
    stats = {"clips": len(by_char), "syllables": len(by_syl), "rate": rate,
             "median_s": sorted(durs)[len(durs) // 2] if durs else 0,
             "no_reading": len(missing), "rejected_duration": len(odd)}
    (out / "index.json").write_text(json.dumps({"by_char": by_char, "by_syllable": by_syl, "stats": stats,
                                                "rejected": odd[:200]}, ensure_ascii=False), encoding="utf-8")
    print(f"build_syllables: {stats}")
    if odd:
        print("  rejected (duration outside 0.08-1.2 s), first 10:", odd[:10])
    return 0


if __name__ == "__main__":
    sys.exit(main())
