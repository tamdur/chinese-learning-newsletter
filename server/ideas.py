"""Ted's ideas for improving 今日讀報 — the log Claude reads before working on the app.

Ted writes an idea from any page (the ＋想法 button) or from /ideas.html. Each
idea keeps the context that prompted it: the page and issue date, the article
in view, any text he had selected, and an excerpt of that article. The excerpt
is a snapshot, so the motivating example survives after today's page has moved
to the archive (or been regenerated).

Lifecycle: open -> doing -> done | declined (Claude, with a note saying what was
done or why not), or withdrawn (Ted, from the page).

Storage: ~/.local/state/dubao/ideas.json on agentbox (DUBAO_IDEAS overrides).
Never in git — the repo is public.

CLI, for Claude over ssh (ssh claude@agentbox 'cd ~/work/dubao && python3 server/ideas.py list'):
  ideas.py list [--all]                 open ideas as markdown; --all adds closed ones
  ideas.py set ID doing|done|declined|open "note"
  ideas.py add "text"                   log an idea raised in a session (no page context)
"""

import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

PATH = Path(os.environ.get("DUBAO_IDEAS") or Path.home() / ".local" / "state" / "dubao" / "ideas.json")
STATUSES = ("open", "doing", "done", "declined", "withdrawn")
CTX_KEYS = {"url": 300, "page_type": 20, "issue_date": 10, "article_id": 60, "headline": 200,
            "selection": 600, "excerpt": 600, "title": 200}
TOP = {"newsletter": "index.html", "wisdom": "wisdom.html", "obsessions": "obsessions.html"}
ARCHIVE = {"newsletter": "archive", "wisdom": "archive/wisdom", "obsessions": "archive/obsessions"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_context(ctx) -> dict:
    """Keep only known string fields, each capped — the page sends this, so trust nothing."""
    if not isinstance(ctx, dict):
        return {}
    out = {}
    for k, cap in CTX_KEYS.items():
        v = ctx.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            out[k] = str(v).strip()[:cap]
    if out.get("issue_date") and not DATE_RE.match(out["issue_date"]):
        out.pop("issue_date")
    return out


class Store:
    def __init__(self, path: Path = PATH):
        self.path = path
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> list:
        try:
            return json.loads(self.path.read_text(encoding="utf-8")).get("ideas", [])
        except (OSError, json.JSONDecodeError, AttributeError):
            return []

    def _save(self, ideas: list):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ideas": ideas}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def all(self) -> list:
        with self.lock:
            return self._load()

    def add(self, text: str, context=None, by: str = "ted") -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("text required")
        idea = {"id": secrets.token_hex(3), "at": _now(), "by": by, "text": text[:4000],
                "context": clean_context(context), "status": "open", "history": []}
        with self.lock:
            ideas = self._load()
            ideas.append(idea)
            self._save(ideas)
        return idea

    def set_status(self, iid: str, status: str, note: str = "", by: str = "ted") -> dict | None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        with self.lock:
            ideas = self._load()
            for i in ideas:
                if i["id"] == iid:
                    i["status"] = status
                    i.setdefault("history", []).append({"at": _now(), "by": by, "status": status,
                                                        "note": (note or "").strip()[:2000]})
                    self._save(ideas)
                    return i
        return None


def _plain(html: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", html))


def permalink(ctx: dict, docs: Path) -> str:
    """Where the page the idea was written on lives now. An idea written on
    today's index.html points at the archive once a newer issue replaces it;
    same-day re-issues (-2, -3) are told apart by the headline."""
    url = ctx.get("url") or ""
    kind, d, head = ctx.get("page_type"), ctx.get("issue_date", ""), _plain(ctx.get("headline", ""))
    if kind not in TOP or not d or "/archive/" in url:
        return url

    def has(f: Path) -> bool:
        try:
            t = f.read_text(encoding="utf-8")
        except OSError:
            return False
        return d in t[:2000] and (not head or head in _plain(t))

    if has(docs / TOP[kind]):
        return "/" + TOP[kind]
    cands = sorted((docs / ARCHIVE[kind]).glob(f"{d}*.html"))
    for f in cands:
        if has(f):
            return f"/{ARCHIVE[kind]}/{f.name}"
    return f"/{ARCHIVE[kind]}/{cands[-1].name}" if cands else url


def as_markdown(ideas: list, include_closed: bool = False) -> str:
    keep = [i for i in ideas if include_closed or i["status"] in ("open", "doing")]
    if not keep:
        return "No open ideas."
    lines = []
    for i in sorted(keep, key=lambda i: i["at"]):
        c = i.get("context", {})
        where = " · ".join(x for x in (c.get("page_type"), c.get("issue_date"),
                                       f"article {c['article_id']}" if c.get("article_id") else "",
                                       f"「{c['headline']}」" if c.get("headline") else "") if x)
        lines.append(f"### [{i['id']}] {i['status'].upper()} — {i['at'][:10]}")
        lines.append(i["text"])
        if where:
            lines.append(f"- on: {where} ({c.get('url', '')})")
        if c.get("selection"):
            lines.append(f"- selected: {c['selection']}")
        if c.get("excerpt"):
            lines.append(f"- excerpt: {c['excerpt']}")
        for h in i.get("history", []):
            lines.append(f"- {h['at'][:10]} {h['by']}: {h['status']}" + (f" — {h['note']}" if h.get("note") else ""))
        lines.append("")
    return "\n".join(lines)


def _main(argv: list) -> int:
    s = Store()
    if argv[:1] == ["list"]:
        print(as_markdown(s.all(), include_closed="--all" in argv))
        return 0
    if argv[:1] == ["set"] and len(argv) in (3, 4):
        i = s.set_status(argv[1], argv[2], argv[3] if len(argv) == 4 else "", by="claude")
        print(f"ideas: {argv[1]} -> {argv[2]}" if i else f"ideas: no idea {argv[1]}")
        return 0 if i else 1
    if argv[:1] == ["add"] and len(argv) == 2:
        print(f"ideas: added {s.add(argv[1], by='claude-session')['id']}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
