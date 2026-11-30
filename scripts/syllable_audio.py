"""Word audio from the MOE 國語辭典簡編本 human recordings (runs on agentbox).

The dictionary ships one recording per character per reading (CC BY-ND 3.0 TW,
教育部《國語辭典簡編本》). `build` trims silence from each and writes a compact
copy plus an index; `word_wav` stitches a word's syllables into one clip on
demand, choosing each recording by the character AND the reading the page shows
— so the audio always matches the popup. Nothing is stored per word.

Lookup order for each character:
  1. that character's own recording of that reading (e.g. 地 ˙ㄉㄜ)
  2. any recording of the same syllable (same sound; covers names and rare
     characters whose exact entry isn't recorded)
Dictionary (citation) tones throughout — the same tones the popup shows.

Stdlib only (wave, audioop: available on agentbox's Python 3.12).
"""

import array
import io
import json
import re
import wave
from pathlib import Path

try:
    import audioop  # deprecated in 3.11, present in 3.12 (agentbox)
except ImportError:  # pragma: no cover
    audioop = None

GAP_MS = 70          # silence between syllables in a stitched word
PAD_MS = 25          # kept around each trimmed syllable
RATE = 22000         # MOE recordings are 22 kHz mono 16-bit


def _norm(z: str) -> str:
    z = (z or "").strip().replace("　", "").replace(" ", "")
    return "˙" + z[:-1] if z.endswith("˙") else z


def trim(frames: bytes, width: int, rate: int) -> bytes:
    """Cut leading/trailing silence (10 ms windows below 4% of peak RMS)."""
    win = max(1, rate // 100) * width
    rms = [audioop.rms(frames[i:i + win], width) for i in range(0, len(frames), win)]
    if not rms:
        return frames
    thr = max(rms) * 0.04
    loud = [k for k, r in enumerate(rms) if r > thr]
    if not loud:
        return frames
    pad = max(0, PAD_MS // 10)
    a, b = max(0, loud[0] - pad), min(len(rms), loud[-1] + 1 + pad)
    return frames[a * win:b * win]


def load_wav(data: bytes) -> bytes:
    """Any WAV -> mono 16-bit RATE Hz raw frames, silence-trimmed."""
    with wave.open(io.BytesIO(data)) as w:
        ch, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())
    if ch == 2:
        frames = audioop.tomono(frames, width, 0.5, 0.5)
    if width != 2:
        frames = audioop.lin2lin(frames, width, 2)
    if rate != RATE:
        frames, _ = audioop.ratecv(frames, 2, 1, rate, RATE, None)
    return trim(frames, 2, RATE)


def to_wav(frames: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return buf.getvalue()


class Syllables:
    """Index of trimmed recordings: by (char, reading) and by reading alone."""

    def __init__(self, root: Path, words_root: Path | None = None):
        self.root = Path(root)
        idx = json.loads((self.root / "index.json").read_text(encoding="utf-8"))
        self.by_char = {tuple(k.split("|", 1)): v for k, v in idx["by_char"].items()}
        self.by_syl = idx["by_syllable"]
        # Natural word recordings (scripts/build_word_audio.py), if built.
        self.words_root = Path(words_root) if words_root else self.root.parent / "dubao-words"
        wi = self.words_root / "index.json"
        self.by_word = json.loads(wi.read_text(encoding="utf-8"))["by_word"] if wi.exists() else {}

    def find(self, ch: str, z: str):
        z = _norm(z)
        f = self.by_char.get((ch, z)) or self.by_char.get(({"台": "臺", "勳": "勛"}.get(ch, ch), z))
        f = f or self.by_syl.get(z)
        if f or not z.startswith("˙"):
            return f
        # A neutral-tone syllable nobody recorded (e.g. ˙ㄍㄜ in 這個): use the same
        # syllable in a full tone — commonly how Taiwanese speakers say it anyway.
        base = z[1:]
        for alt in (base + "ˋ", base, base + "ˊ", base + "ˇ"):
            f = self.by_char.get((ch, alt)) or self.by_syl.get(alt)
            if f:
                return f
        return None

    def word_wav(self, text: str, zhuyin: list[str]) -> bytes | None:
        chars = [c for c in text]
        if len(chars) != len(zhuyin):
            return None
        # 1. A natural recording of this exact word in this exact reading:
        #    real neutral tones and sandhi, no stitching.
        if len(chars) > 1 and self.by_word:
            key = "".join({"台": "臺", "勳": "勛"}.get(c, c) for c in chars) + "|" + " ".join(_norm(z) for z in zhuyin)
            f = self.by_word.get(key)
            if f:
                return (self.words_root / "wav" / f).read_bytes()
        # 2. Stitch single-syllable recordings.
        gap = b"\x00\x00" * int(RATE * GAP_MS / 1000)
        parts = []
        for ch, z in zip(chars, zhuyin):
            f = self.find(ch, z)
            if not f:
                return None          # never guess a sound we don't have
            parts.append((self.root / "wav" / f).read_bytes())
        frames = gap.join(p[44:] if p[:4] == b"RIFF" else p for p in parts)
        return to_wav(frames)
