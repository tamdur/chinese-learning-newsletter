#!/usr/bin/env python3
"""今日讀報 web app server (runs on agentbox, reached over the tailnet).

Serves the generated site (docs/) and word audio:
  GET /...                    static pages from docs/
  GET /audio/<id>.wav         a word's pronunciation, stitched on demand from the
                              Ministry of Education's human syllable recordings,
                              choosing each by the character AND the reading the
                              page shows (scripts/syllable_audio.py). Nothing is
                              stored per word.
  GET /health                 JSON status: last pipeline run, latest issue,
                              recordings available, recent audio failures
  /review.html, /ideas.html   flashcards and the ideas log (server/static/)
  /app/shell.{js,css}         the app shell, injected into every HTML page served,
                              so all pages (archives too) share one set of tabs
                              and the ＋想法 idea box (server/static/app/)

Binds 127.0.0.1 only; `tailscale serve` exposes it to the tailnet over HTTPS.
Stdlib only (no pip). Usage:
    python3 server/dubao_server.py [--port 8765] [--audio-dir ~/dubao-audio]
"""

import argparse
import json
import re
import sys
import threading
import time
from collections import deque
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import pron  # noqa: E402
import syllable_audio  # noqa: E402
sys.path.insert(0, str(REPO / "server"))
import study  # noqa: E402
import ideas  # noqa: E402

DOCS = REPO / "docs"
READINGS = DOCS / "readings"
STATUS = Path.home() / ".local" / "state" / "dubao" / "status.json"
STATIC = REPO / "server" / "static"
ALLOWED_ORIGINS = {"https://agentbox.tail946ee6.ts.net", "http://127.0.0.1:8765", "http://localhost:8765"}
MAX_BODY = 32_000
AUDIO_RE = re.compile(r"^/audio/([0-9a-f]{16})\.wav$")
SYLLABLES = Path.home() / "dubao-syllables"
STATIC_PAGES = {"/review": "review.html", "/review.html": "review.html",
                "/ideas": "ideas.html", "/ideas.html": "ideas.html"}
APP_RE = re.compile(r"^/app/([\w-]+\.(js|css))$")
SHELL_TAGS = (b'<link rel="stylesheet" href="/app/shell.css">'
              b'<script src="/app/shell.js" defer></script>')


def inject_shell(html: bytes) -> bytes:
    """Put the app shell into a page: before </head>, else at the end."""
    i = html.lower().find(b"</head>")
    return html[:i] + SHELL_TAGS + html[i:] if i >= 0 else html + SHELL_TAGS


class AudioStore:
    """audio id -> (word, zhuyin) from the published readings files, refreshed
    when they change; clips stitched from syllable recordings on request."""

    def __init__(self, root: Path):
        self.root = root
        self.syl = syllable_audio.Syllables(root) if (root / "index.json").exists() else None
        self.index: dict[str, tuple] = {}
        self.stamp = None
        self.lock = threading.Lock()
        self.failures = deque(maxlen=50)

    def _refresh(self):
        stamp = max((f.stat().st_mtime for f in READINGS.glob("*.json")), default=0) if READINGS.is_dir() else 0
        if stamp == self.stamp:
            return
        idx = {}
        for f in READINGS.glob("*.json"):
            try:
                for w in json.loads(f.read_text(encoding="utf-8")).get("words", []):
                    if w.get("a") and w.get("z"):
                        idx[w["a"]] = (w["t"], w["z"])
            except (OSError, json.JSONDecodeError):
                continue
        self.index, self.stamp = idx, stamp

    def get(self, aid: str) -> bytes | None:
        if self.syl is None:
            self.failures.append({"t": time.time(), "id": aid, "err": "no syllable recordings installed"})
            return None
        with self.lock:
            self._refresh()
            word = self.index.get(aid)
        if word is None:
            return None
        clip = self.syl.word_wav(*word)
        if clip is None:
            self.failures.append({"t": time.time(), "id": aid, "err": f"no recording for a syllable of {word[0]} {' '.join(word[1])}"})
        return clip


class Handler(SimpleHTTPRequestHandler):
    store: AudioStore = None
    study: "study.Store" = None
    ideas: "ideas.Store" = None

    # --- JSON API (study state; tailnet-only server, plus a same-origin check) ---
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if self.headers.get("Origin") not in ALLOWED_ORIGINS:
            self._json({"error": "forbidden origin"}, 403)
            return
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            self._json({"error": "bad length"}, 400)
            return
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json({"error": "bad json"}, 400)
            return
        try:
            if path == "/api/flag":
                w = {k: body.get(k) for k in ("t", "z", "p", "g", "a", "sentence", "page")}
                if not w["t"] or not isinstance(w.get("z"), list):
                    raise ValueError("t and z required")
                self._json({"ok": True, "card": self.study.flag(w)})
            elif path == "/api/unflag":
                self._json({"ok": self.study.unflag(body["t"], body.get("z", []))})
            elif path == "/api/review":
                if body.get("grade") not in ("again", "hard", "good", "easy"):
                    raise ValueError("grade")
                c = self.study.review(body["t"], body.get("z", []), body["grade"])
                self._json({"ok": c is not None, "card": c})
            elif path == "/api/answer":
                q, a, art = (body.get(k, "") for k in ("question", "answer", "article"))
                if not (q and a and art):
                    raise ValueError("question, answer, article required")
                fb = study.tutor_feedback(art, q, a)
                self.study.add_answer({"t": time.time(), "page": body.get("page"), "qid": body.get("qid"),
                                       "question": q, "answer": a, "feedback": fb})
                self._json(fb)
            elif path == "/api/ideas":
                self._json({"ok": True, "idea": self.ideas.add(body.get("text", ""), body.get("context"))})
            elif path == "/api/ideas/status":
                if body.get("status") not in ("withdrawn", "open"):   # done/declined are Claude's, with a note
                    raise ValueError("status")
                i = self.ideas.set_status(str(body.get("id", "")), body["status"])
                self._json({"ok": i is not None})
            else:
                self._json({"error": "not found"}, 404)
        except (KeyError, ValueError) as e:
            self._json({"error": f"bad request: {e}"}, 400)

    def log_message(self, fmt, *args):  # quieter logs: errors only
        if args and str(args[1]).startswith(("4", "5")) and not str(args[1]).startswith("404"):
            super().log_message(fmt, *args)

    def end_headers(self):
        if self.path.split("?", 1)[0].endswith((".html", "/")) or self.path.startswith(("/health", "/app/", "/review", "/ideas")):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        m = AUDIO_RE.match(path)
        if m:
            data = self.store.get(m.group(1))
            if data is None:
                self.send_error(404, "audio unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/say":
            self._say()
            return
        if path == "/api/cards":
            self._json({"cards": self.study.cards()})
            return
        if path == "/api/answers":
            from urllib.parse import parse_qs, urlsplit
            page = (parse_qs(urlsplit(self.path).query).get("page") or [""])[0]
            self._json({"answers": study.answers_for(page, self.study)})
            return
        if path == "/api/due":
            self._json({"cards": self.study.due()})
            return
        if path == "/api/ideas":
            out = self.ideas.all()
            for i in out:
                i["link"] = ideas.permalink(i.get("context", {}), DOCS)
            self._json({"ideas": out})
            return
        m = APP_RE.match(path)
        if m and (STATIC / "app" / m.group(1)).is_file():
            ctype = "text/javascript" if m.group(2) == "js" else "text/css"
            self._bytes((STATIC / "app" / m.group(1)).read_bytes(), f"{ctype}; charset=utf-8")
            return
        page = STATIC / STATIC_PAGES[path] if path in STATIC_PAGES else Path(self.translate_path(self.path))
        if path.endswith("/") and page.is_dir():
            page = page / "index.html"
        if page.suffix == ".html" and page.is_file():
            self._bytes(inject_shell(page.read_bytes()), "text/html; charset=utf-8")
            return
        if path == "/health":
            self._health()
            return
        super().do_GET()

    def _bytes(self, data: bytes, ctype: str):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _say(self):
        """GET /say?t=長&z=ㄓㄤˇ — any word in any reading, from the syllable
        library (used by the listening check; inputs validated, nothing stored)."""
        from urllib.parse import parse_qs, urlsplit
        q = parse_qs(urlsplit(self.path).query)
        t = (q.get("t") or [""])[0]
        z = (q.get("z") or [""])[0].split()
        ok = 0 < len(t) <= 8 and len(z) == len(t) and all(pron.valid_syllable(pron.normalize(x)) for x in z)
        data = self.store.syl.word_wav(t, z) if (ok and self.store.syl) else None
        if data is None:
            self.send_error(404, "no recording")
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _health(self):
        status = {}
        try:
            status = json.loads(STATUS.read_text())
        except (OSError, json.JSONDecodeError):
            pass
        latest = None
        idx = DOCS / "index.html"
        if idx.exists():
            mt = re.search(r"<title>[^<]*?(\d{4}-\d{2}-\d{2})", idx.read_text(encoding="utf-8"))
            latest = mt.group(1) if mt else None
        body = json.dumps({
            "latest_issue": latest,
            "pipeline": status,
            "syllable_recordings": len(self.store.syl.by_char) if self.store.syl else 0,
            "recent_audio_failures": list(self.store.failures)[-10:],
        }, ensure_ascii=False, indent=1).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--syllables", default=str(SYLLABLES))
    args = ap.parse_args()
    Handler.store = AudioStore(Path(args.syllables).expanduser())
    Handler.study = study.Store()
    Handler.ideas = ideas.Store()
    ALLOWED_ORIGINS.update({f"http://127.0.0.1:{args.port}", f"http://localhost:{args.port}"})
    Handler.extensions_map.update({".json": "application/json", ".wav": "audio/wav"})
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(DOCS)))
    print(f"dubao: serving {DOCS} on 127.0.0.1:{args.port}", flush=True)
    httpd.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
