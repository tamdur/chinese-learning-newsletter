"""Ted's study state for the 今日讀報 web app (agentbox only, never in git).

- Flagged words: a word Ted found hard (word + the reading he saw + gloss + the
  sentence it was in). Flagging again bumps it.
- Flashcards: each flagged word is a card with a spaced-repetition schedule
  (again / hard / good / easy -> next due time).
- Seen-in-context: the daily pipeline weaves flagged words into new articles;
  after a word has appeared in context a few times without being re-flagged,
  it stops being prioritised for articles (it stays on the flashcards).
- Comprehension answers and Claude's feedback, kept as a history.

Storage: one JSON file, rewritten atomically under a lock.
"""

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE = Path(os.environ.get("DUBAO_STATE") or Path.home() / ".local" / "state" / "dubao" / "study.json")
CONTEXT_RETIRE = 3          # appearances in articles before a word stops being woven in


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _key(t: str, z: list) -> str:
    return f"{t}|{' '.join(z or [])}"


class Store:
    def __init__(self, path: Path = STATE):
        self.path = path
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"cards": {}, "answers": []}

    def _save(self, d: dict):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # --- flags / cards ---
    def flag(self, w: dict) -> dict:
        with self.lock:
            d = self._load()
            k = _key(w["t"], w.get("z"))
            c = d["cards"].get(k)
            now = _now().isoformat()
            if c is None:
                c = {"t": w["t"], "z": w.get("z", []), "p": w.get("p", []), "g": w.get("g", ""),
                     "a": w.get("a"), "examples": [], "flags": 0, "first_flagged": now,
                     "interval_days": 0.0, "ease": 2.5, "reps": 0, "lapses": 0, "due": now,
                     "seen_in_context": 0}
                d["cards"][k] = c
            c["flags"] += 1
            c["last_flagged"] = now
            c["seen_in_context"] = 0          # re-flagging puts it back in the articles
            c["due"] = min(c["due"], now)
            ex = (w.get("sentence") or "").strip()
            if ex and ex not in c["examples"]:
                c["examples"] = (c["examples"] + [ex])[-5:]
            if w.get("page"):
                c["page"] = w["page"]
            self._save(d)
            return c

    def unflag(self, t: str, z: list) -> bool:
        with self.lock:
            d = self._load()
            gone = d["cards"].pop(_key(t, z), None) is not None
            self._save(d)
            return gone

    def cards(self) -> list:
        with self.lock:
            return list(self._load()["cards"].values())

    def due(self, limit: int = 30) -> list:
        now = _now().isoformat()
        cs = [c for c in self.cards() if c["due"] <= now]
        return sorted(cs, key=lambda c: c["due"])[:limit]

    def review(self, t: str, z: list, grade: str) -> dict | None:
        """SM-2-style scheduling. again: back in 10 min; hard: x1.2; good: 1d, 3d,
        then x ease; easy: x ease x 1.3."""
        with self.lock:
            d = self._load()
            c = d["cards"].get(_key(t, z))
            if c is None:
                return None
            iv, ease = c["interval_days"], c["ease"]
            if grade == "again":
                c["lapses"] += 1
                ease = max(1.3, ease - 0.2)
                iv = 0.0
                nxt = _now() + timedelta(minutes=10)
            else:
                if grade == "hard":
                    ease = max(1.3, ease - 0.15)
                    iv = max(1.0, iv * 1.2)
                elif grade == "easy":
                    iv = max(4.0, iv * ease * 1.3)
                    ease += 0.15
                else:  # good
                    iv = 1.0 if c["reps"] == 0 else 3.0 if c["reps"] == 1 else iv * ease
                c["reps"] += 1
                nxt = _now() + timedelta(days=iv)
            c.update(interval_days=round(iv, 2), ease=round(ease, 2), due=nxt.isoformat(),
                     last_review=_now().isoformat(), last_grade=grade)
            self._save(d)
            return c

    # --- for the daily pipeline ---
    def words_for_articles(self, n: int = 8) -> list:
        """Most-recently-struggled words not yet retired from article weaving."""
        cs = [c for c in self.cards() if c.get("seen_in_context", 0) < CONTEXT_RETIRE]
        cs.sort(key=lambda c: (c.get("lapses", 0) + c["flags"], c.get("last_flagged", "")), reverse=True)
        return cs[:n]

    def mark_seen(self, keys: list):
        with self.lock:
            d = self._load()
            for k in keys:
                if k in d["cards"]:
                    d["cards"][k]["seen_in_context"] = d["cards"][k].get("seen_in_context", 0) + 1
            self._save(d)

    # --- comprehension answers ---
    def add_answer(self, rec: dict):
        with self.lock:
            d = self._load()
            d.setdefault("answers", []).append(rec)
            d["answers"] = d["answers"][-500:]
            self._save(d)


TUTOR_PROMPT = """You are a warm, precise Mandarin tutor for one adult learner: a heritage
speaker relearning to read, currently at about a Taiwanese 3rd-grade reading
level, who studied Mandarin with Hanyu Pinyin. He read the short news article
below and answered a comprehension question in Traditional Chinese characters.

ARTICLE:
{article}

QUESTION:
{question}

HIS ANSWER:
{answer}

Reply with ONLY a JSON object, no other text:
{{"verdict": "correct" | "partly" | "incorrect",
  "comprehension": "1-2 sentences in English: did he understand? what's missing or wrong?",
  "language": "1-3 sentences in English on his Chinese: wrong or simplified characters, grammar, word choice, more natural phrasing. Encouraging but specific. Say so if it's already natural.",
  "corrected": "his answer rewritten as natural, correct Traditional Chinese (keep his meaning; fix comprehension errors only if needed)",
  "model_answer": "a short model answer in Traditional Chinese at his reading level"}}
Use Traditional characters only (never simplified)."""


def tutor_feedback(article: str, question: str, answer: str, timeout: int = 120) -> dict:
    """One headless Claude call, no tools. Returns the parsed JSON (or an error)."""
    claude = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
    prompt = TUTOR_PROMPT.format(article=article[:6000], question=question[:500], answer=answer[:1500])
    t0 = time.time()
    try:
        r = subprocess.run(
            [claude, "-p", prompt, "--model", "sonnet", "--output-format", "text",
             "--disallowedTools", "Bash,Edit,Write,Read,Glob,Grep,WebFetch,WebSearch,Agent,Task,NotebookEdit"],
            capture_output=True, text=True, timeout=timeout, cwd=str(Path.home()))
    except subprocess.TimeoutExpired:
        return {"error": "The tutor took too long; try again."}
    text = (r.stdout or "").strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        out = json.loads(text[start:end + 1])
    except (ValueError, json.JSONDecodeError):
        return {"error": "The tutor's reply couldn't be read.", "raw": text[:800]}
    out["seconds"] = round(time.time() - t0, 1)
    return out


def answers_for(page: str, store: "Store | None" = None) -> list:
    """Latest answer + feedback per question on one page (so a reload keeps them)."""
    d = (store or Store())._load()
    latest = {}
    for a in d.get("answers", []):
        if a.get("page") == page and a.get("qid"):
            latest[a["qid"]] = {k: a.get(k) for k in ("qid", "answer", "feedback")}
    return list(latest.values())


def _main(argv: list) -> int:
    """Daily-runner hooks (run outside Claude's sandbox):
      study.py export OUT.json   flagged words for the writer to weave in
      study.py seen PAGE.html    count flagged words that made it into the page"""
    import re
    s = Store()
    if len(argv) == 2 and argv[0] == "export":
        words = [{k: c.get(k) for k in ("t", "z", "p", "g", "examples")} for c in s.words_for_articles()]
        Path(argv[1]).write_text(json.dumps({"words": words}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"study: exported {len(words)} flagged words")
        return 0
    if len(argv) == 2 and argv[0] == "seen":
        html = Path(argv[1]).read_text(encoding="utf-8")
        text = re.sub(r"<[^>]+>", "", html)
        keys = [_key(c["t"], c["z"]) for c in s.words_for_articles(n=100) if c["t"] in text]
        s.mark_seen(keys)
        print(f"study: {len(keys)} flagged words appeared in {argv[1]}")
        return 0
    print(_main.__doc__)
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
