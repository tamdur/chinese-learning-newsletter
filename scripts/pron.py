"""Shared pronunciation helpers: zhuyin validation, audio ids, SSML.

Used by the pipeline (to stamp audio ids into pages) and by the audio
generator on agentbox (to synthesize the clip for each id). Both sides compute
the id the same way, so a page knows its audio file names before the audio
exists, and a word heard once is never synthesized again.
"""

import hashlib
import re
from xml.sax.saxutils import escape

VOICE = "zh-TW-HsiaoChenNeural"

# One bopomofo syllable: optional neutral-tone dot, 1-4 bopomofo letters
# (initial, medial, final), optional tone mark (ˊˇˋ; tone 1 unmarked).
# Neutral tone may be written before (˙ㄉㄜ, Taiwan convention) or after.
_BOPO = "ㄅ-ㄩㆠ-ㆺ"
SYLLABLE_RE = re.compile(rf"^˙?[{_BOPO}]{{1,4}}[ˊˇˋ˙]?$")


def valid_syllable(z: str) -> bool:
    return bool(SYLLABLE_RE.match(z or "")) and z.count("˙") <= 1


def normalize(z: str) -> str:
    """Canonical form: neutral tone dot first (˙ㄉㄜ), no spaces."""
    z = (z or "").strip().replace(" ", "")
    if z.endswith("˙"):
        z = "˙" + z[:-1]
    return z


def audio_id(text: str, zhuyin: list[str], voice: str = VOICE) -> str:
    key = f"{voice}|{text}|{' '.join(normalize(z) for z in zhuyin)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def to_sapi(z: str) -> str:
    """One syllable in Azure's zh-TW `sapi` form: bopomofo with tone marks,
    tone 1 unmarked, neutral tone as a SUFFIX dot (呢 → ㄋㄜ˙), per the Azure
    phonetic-sets doc. We store the Taiwan dictionary convention (prefix ˙)."""
    z = normalize(z)
    return z[1:] + "˙" if z.startswith("˙") else z


def sapi_ph(zhuyin: list[str]) -> str:
    """Space-separated syllables, e.g. 你好 → 'ㄋㄧˇ ㄏㄠˇ'. Verified against the
    live service by scripts/verify_audio.py before relying on it."""
    return " ".join(to_sapi(z) for z in zhuyin)


def ssml_word(text: str, zhuyin: list[str], voice: str = VOICE) -> str:
    return (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='zh-TW'>"
            f"<voice name='{voice}'><prosody rate='-10%'>"
            f"<phoneme alphabet='sapi' ph='{escape(sapi_ph(zhuyin))}'>{escape(text)}</phoneme>"
            f"</prosody></voice></speak>")


def ssml_paragraph(tokens: list[dict], voice: str = VOICE) -> str:
    """tokens: [{"w": text, "z": [zhuyin...], "pin": bool}] in order. Words with
    pin=True (context-dependent readings) get phoneme tags; the rest are left to
    the voice so prosody stays natural."""
    parts = []
    for t in tokens:
        w = escape(t["w"])
        if t.get("pin") and t.get("z"):
            parts.append(f"<phoneme alphabet='sapi' ph='{escape(sapi_ph(t['z']))}'>{w}</phoneme>")
        else:
            parts.append(w)
    return (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='zh-TW'>"
            f"<voice name='{voice}'>{''.join(parts)}</voice></speak>")


# --- Zhuyin -> Hanyu Pinyin with tone marks (display only; data stays zhuyin) ---

_INITIALS = {"ㄅ": "b", "ㄆ": "p", "ㄇ": "m", "ㄈ": "f", "ㄉ": "d", "ㄊ": "t", "ㄋ": "n", "ㄌ": "l",
             "ㄍ": "g", "ㄎ": "k", "ㄏ": "h", "ㄐ": "j", "ㄑ": "q", "ㄒ": "x", "ㄓ": "zh", "ㄔ": "ch",
             "ㄕ": "sh", "ㄖ": "r", "ㄗ": "z", "ㄘ": "c", "ㄙ": "s"}
# rhyme (medial+final) -> (spelling after an initial, spelling with no initial)
_RHYMES = {
    "": ("i", None), "ㄚ": ("a", "a"), "ㄛ": ("o", "o"), "ㄜ": ("e", "e"), "ㄝ": ("ê", "ê"),
    "ㄞ": ("ai", "ai"), "ㄟ": ("ei", "ei"), "ㄠ": ("ao", "ao"), "ㄡ": ("ou", "ou"), "ㄢ": ("an", "an"),
    "ㄣ": ("en", "en"), "ㄤ": ("ang", "ang"), "ㄥ": ("eng", "eng"), "ㄦ": ("er", "er"),
    "ㄧ": ("i", "yi"), "ㄧㄚ": ("ia", "ya"), "ㄧㄛ": ("io", "yo"), "ㄧㄝ": ("ie", "ye"), "ㄧㄞ": ("iai", "yai"),
    "ㄧㄠ": ("iao", "yao"), "ㄧㄡ": ("iu", "you"), "ㄧㄢ": ("ian", "yan"), "ㄧㄣ": ("in", "yin"),
    "ㄧㄤ": ("iang", "yang"), "ㄧㄥ": ("ing", "ying"),
    "ㄨ": ("u", "wu"), "ㄨㄚ": ("ua", "wa"), "ㄨㄛ": ("uo", "wo"), "ㄨㄞ": ("uai", "wai"), "ㄨㄟ": ("ui", "wei"),
    "ㄨㄢ": ("uan", "wan"), "ㄨㄣ": ("un", "wen"), "ㄨㄤ": ("uang", "wang"), "ㄨㄥ": ("ong", "weng"),
    "ㄩ": ("ü", "yu"), "ㄩㄝ": ("üe", "yue"), "ㄩㄢ": ("üan", "yuan"), "ㄩㄣ": ("ün", "yun"), "ㄩㄥ": ("iong", "yong"),
}
_TONE = {"ˊ": 2, "ˇ": 3, "ˋ": 4, "˙": 5}
_MARKS = {"a": "āáǎà", "e": "ēéěè", "i": "īíǐì", "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ", "ê": "ê̄ếê̌ề"}


def _mark(s: str, tone: int) -> str:
    """Put the tone mark on a, else e/ê, else the o of ou, else the last vowel
    (so iu -> iù, ui -> uì). Neutral tone (5) is unmarked."""
    if tone == 5:
        return s
    idx = s.find("a")
    if idx < 0:
        idx = s.find("e")
    if idx < 0:
        idx = s.find("ê")
    if idx < 0 and "ou" in s:
        idx = s.find("o")
    if idx < 0:
        idx = max(s.rfind(v) for v in "iouü")
    if idx < 0:
        return s
    return s[:idx] + _MARKS[s[idx]][tone - 1] + s[idx + 1:]


def zhuyin_to_pinyin(z: str) -> str:
    """One zhuyin syllable -> Hanyu Pinyin with tone mark (˙ㄉㄜ -> de, ㄑㄧˊ -> qí)."""
    z = normalize(z)
    tone = 1
    if z.startswith("˙"):
        tone, z = 5, z[1:]
    if z and z[-1] in _TONE:
        tone, z = _TONE[z[-1]], z[:-1]
    ini = _INITIALS.get(z[:1], "")
    rhyme = z[1:] if ini else z
    if rhyme not in _RHYMES:
        return z                       # unknown: show as-is rather than guess
    after, alone = _RHYMES[rhyme]
    if not ini:
        s = alone or ""
    else:
        s = after
        if rhyme == "ㄛ" and ini not in ("b", "p", "m", "f"):
            s = "o"
        if ini in ("j", "q", "x") and s.startswith("ü"):
            s = "u" + s[1:]
    return ini + _mark(s, tone)


def pinyin_word(zhuyin: list[str]) -> list[str]:
    return [zhuyin_to_pinyin(z) for z in zhuyin]
