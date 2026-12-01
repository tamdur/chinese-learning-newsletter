#!/usr/bin/env python3
"""End-to-end check of the web app shell and ideas log.

Starts dubao_server.py on a spare port with throwaway state, then checks:
every page type (today's, archives, flashcards, ideas) carries the shell; the
shell assets serve; ideas save with their context, need a same-origin POST, and
link back to the archived page once today's issue has moved on; the page can't
mark an idea done (that's Claude's, with a note); the CLI lists it.

Usage: python3 server/test_app.py
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "server"))
import ideas  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dubao-test-"))
    env = dict(os.environ, DUBAO_STATE=str(tmp / "study.json"), DUBAO_IDEAS=str(tmp / "ideas.json"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen([sys.executable, str(REPO / "server" / "dubao_server.py"), "--port", str(port),
                             "--syllables", str(tmp / "none")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(origin + "/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)

        def get(path):
            with urllib.request.urlopen(origin + path, timeout=5) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")

        def post(path, body, with_origin=True):
            req = urllib.request.Request(origin + path, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **({"Origin": origin} if with_origin else {})})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        archives = sorted((REPO / "docs" / "archive").glob("20*.html"))
        pages = ["/", "/index.html", "/wisdom.html", "/obsessions.html", "/review.html", "/ideas.html",
                 "/archive/" + archives[0].name, "/archive/" + archives[-1].name]
        for p in pages:
            try:
                code, ctype, body = get(p)
            except urllib.error.HTTPError as e:
                check(f"shell on {p}", False, f"HTTP {e.code}")
                continue
            check(f"shell on {p}", code == 200 and "/app/shell.js" in body and body.count("/app/shell.css") == 1)
        code, ctype, js = get("/app/shell.js")
        check("shell.js served as JS", code == 200 and "javascript" in ctype and "＋想法" in js)
        code, ctype, _ = get("/app/shell.css")
        check("shell.css served as CSS", code == 200 and "css" in ctype)
        try:
            get("/app/../dubao_server.py")
            check("no path escape via /app/", False)
        except urllib.error.HTTPError:
            check("no path escape via /app/", True)

        # An idea written on today's front page about an older issue's article:
        old = archives[-2]
        old_date = old.stem[:10]
        import re
        html = old.read_text(encoding="utf-8")
        m = re.search(r'class="article-headline">(.*?)</h2>', html, re.S)
        head = re.sub(r"<[^>]+>", "", m.group(1)) if m else ""
        ctx = {"url": "/", "page_type": "newsletter", "issue_date": old_date, "article_id": "1",
               "headline": head, "selection": "速限", "excerpt": "今天，兩家最大的AI公司", "junk": "x" * 50}
        code, _ = post("/api/ideas", {"text": "no origin", "context": ctx}, with_origin=False)
        check("POST without Origin refused", code == 403)
        code, r = post("/api/ideas", {"text": "Gloss English names in the article too", "context": ctx})
        check("idea saved", code == 200 and r.get("ok"), str(r))
        iid = r.get("idea", {}).get("id")
        check("unknown context keys dropped", bool(iid) and "junk" not in r["idea"]["context"])
        code, r = post("/api/ideas", {"text": "  ", "context": {}})
        check("empty idea refused", code == 400)
        code, r = post("/api/ideas/status", {"id": iid, "status": "done"})
        check("page can't mark done", code == 400)
        code, _, body = get("/api/ideas")
        got = [i for i in json.loads(body)["ideas"] if i["id"] == iid]
        check("idea listed with context", bool(got) and got[0]["context"].get("selection") == "速限")
        link = got[0]["link"] if got else ""
        check("link follows the issue into the archive", link.startswith("/archive/" + old_date), link)
        code, r = post("/api/ideas/status", {"id": iid, "status": "withdrawn"})
        check("page can withdraw", code == 200 and r.get("ok"))
        out = subprocess.run([sys.executable, str(REPO / "server" / "ideas.py"), "list", "--all"],
                             env=env, capture_output=True, text=True).stdout
        check("CLI lists idea with context", bool(iid) and iid in out and "速限" in out and "withdrawn" in out.lower(), out[:300])
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
