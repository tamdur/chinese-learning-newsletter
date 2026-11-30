#!/usr/bin/env python3
"""Insert a Special Edition article into docs/index.html.

Reads checkpoint files from data/pipeline/, builds the SE HTML block,
inserts it into the page, and merges the glossary.

Usage:
    python3 scripts/insert_se.py
"""

import json
import re
import sys
from pathlib import Path

PIPELINE = Path("data/pipeline")
INDEX = Path("docs/index.html")

# CJK Unified Ideographs + CJK punctuation
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def wrap_cjk_chars(text: str) -> str:
    """Wrap each CJK character in <span class="c"> for Zhongwen extension compatibility.

    Preserves existing HTML tags and only wraps characters in text nodes.
    """
    # Split on HTML tags to avoid wrapping inside tags
    parts = re.split(r"(<[^>]+>)", text)
    result = []
    for part in parts:
        if part.startswith("<"):
            result.append(part)
        else:
            wrapped = []
            for ch in part:
                if CJK_RE.match(ch):
                    wrapped.append(f'<span class="c">{ch}</span>')
                else:
                    wrapped.append(ch)
            result.append("".join(wrapped))
    return "".join(result)


def normalize_article(art: dict) -> dict:
    """Normalize agent output variants to the expected schema.

    Handles common mismatches when the article-writer agent doesn't follow
    the full spec (e.g., 'headline' instead of 'headline_html').
    """
    # Map shorthand keys to expected keys
    if "headline" in art and "headline_html" not in art:
        art["headline_html"] = art["headline"]
    if "body" in art and "body_html" not in art:
        art["body_html"] = art["body"]

    # Ensure headline_plain exists
    if "headline_plain" not in art:
        art["headline_plain"] = re.sub(r"<[^>]+>", "", art.get("headline_html", ""))

    # Ensure source_label exists
    if "source_label" not in art:
        art["source_label"] = "來源：Special Edition"

    # Ensure CJK wrapping in HTML fields
    for field in ("headline_html", "body_html", "source_label"):
        if field in art:
            # Check for bare CJK chars (not already wrapped in spans)
            stripped = re.sub(r'<span class="c">[^<]*</span>', "", art[field])
            stripped = re.sub(r"<[^>]+>", "", stripped)
            if CJK_RE.search(stripped):
                art[field] = wrap_cjk_chars(art[field])

    return art


def load_json(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_se_html(article: dict, translation: str, se_id: int) -> str:
    headline = wrap_cjk_chars(article['headline_html'])
    body = wrap_cjk_chars(article['body_html'])
    source = wrap_cjk_chars(article['source_label'])
    return f"""<article class="article se-article" data-se-id="{se_id}">
  <h2 class="article-headline">{headline}</h2>
  <p class="article-source">{source}</p>
  <div class="article-body-zh">{body}</div>
  <button class="translation-toggle" type="button">顯示翻譯 Show Translation</button>
  <div class="article-body-en" hidden>{translation}</div>
</article>"""


def find_glossary_json(html: str):
    """Find the GLOSSARY object in the HTML by brace-matching."""
    marker = "const GLOSSARY = "
    start = html.index(marker)
    json_start = start + len(marker)

    depth = 0
    for i in range(json_start, len(html)):
        if html[i] == "{":
            depth += 1
        elif html[i] == "}":
            depth -= 1
            if depth == 0:
                return json_start, i + 1
    raise ValueError("Could not find closing brace for GLOSSARY")


def merge_readings(html: str, art: dict) -> tuple[str, dict, str]:
    """Annotated SE: rebuild its blocks from data/pipeline/readings.json (or
    dictionary readings, flagged unchecked), append its words to the page's word
    table under a new content-hashed file, and return (html, art, note)."""
    import hashlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import readings_html
    from annotate import options, segment
    m = re.search(r'READINGS_URL\s*=\s*"([^"]+)"', html)
    page_doc = json.loads((Path("docs") / m.group(1)).read_text(encoding="utf-8"))
    rpath = PIPELINE / "readings.json"
    rdata = load_json(rpath) if rpath.exists() else {"blocks": []}
    units, doc, stats = readings_html.apply([art], rdata, options, segment)
    se = dict(units[0])
    off = len(page_doc["words"])
    for k in ("headline_html", "body_html"):
        se[k] = re.sub(r'data-w="(\d+)"', lambda mm: f'data-w="{int(mm.group(1)) + off}"', se[k])
    page_doc["words"].extend(doc["words"])
    page_doc.setdefault("paras", {}).update({f"se-{hashlib.sha1(k.encode()).hexdigest()[:6]}-{k}": v
                                             for k, v in doc["paras"].items()})
    body = json.dumps(page_doc, ensure_ascii=False, separators=(",", ":"))
    new_name = re.sub(r"(-[0-9a-f]{8})?\.json$", f"-{hashlib.sha1(body.encode()).hexdigest()[:8]}.json", m.group(1))
    (Path("docs") / new_name).write_text(body, encoding="utf-8")
    html = html.replace(f'READINGS_URL = "{m.group(1)}"', f'READINGS_URL = "{new_name}"')
    note = f"readings: +{len(doc['words'])} words" + (f" (unchecked blocks: {stats['fallback']})" if stats["fallback"] else "")
    return html, se, note


def main():
    articles = load_json(PIPELINE / "articles.json")
    translations = load_json(PIPELINE / "translations.json")

    art = normalize_article(articles[0])
    trans = translations[0]
    # Support both string and dict translations
    if isinstance(trans, dict):
        trans = trans.get("body_en", "")

    html = INDEX.read_text(encoding="utf-8")
    has_readings = bool(re.search(r'READINGS_URL\s*=\s*"[^"]+"', html))
    note = ""
    if has_readings:
        # Readings pages: spans come from validated tokens, not wrap_cjk_chars.
        html, art, note = merge_readings(html, art)

    # Determine SE id
    existing_ids = [int(x) for x in re.findall(r'data-se-id="(\d+)"', html)]
    next_id = max(existing_ids, default=0) + 1

    se_article = (build_se_html_prewrapped(art, trans, next_id) if has_readings
                  else build_se_html(art, trans, next_id))

    # Insert into page: append to the SE container, or create it right after </main>
    if '<div id="special-editions">' in html:
        start = html.index('<div id="special-editions">')
        end = html.find("<!-- /special-editions -->", start)
        if end == -1:   # container from an older run: insert after its header
            hdr = html.index("</h2>", start) + len("</h2>")
            end = hdr
        html = html[:end] + "\n" + se_article + "\n" + html[end:]
    else:
        se_block = f"""<div id="special-editions">
  <h2 class="se-header">特別報導 Special Edition</h2>
{se_article}
<!-- /special-editions --></div>"""
        if "</main>" not in html:
            sys.exit("insert_se: no </main> in docs/index.html; not inserting")
        html = html.replace("</main>", f"</main>\n\n{se_block}", 1)

    if not has_readings and "const GLOSSARY = " in html:   # legacy pages only
        new_glossary = load_json(PIPELINE / "glossary.json")
        json_start, json_end = find_glossary_json(html)
        existing = json.loads(html[json_start:json_end])
        merged = {**existing, **new_glossary}
        html = html[:json_start] + json.dumps(merged, ensure_ascii=False, separators=(",", ":")) + html[json_end:]
        note = f"glossary: {len(merged)} entries"

    INDEX.write_text(html, encoding="utf-8")
    print(f"SE #{next_id} inserted: {art.get('headline_plain', '')}  [{note}]")


def build_se_html_prewrapped(article: dict, translation: str, se_id: int) -> str:
    source = re.sub(r"<[^>]+>", "", article.get("source_label", ""))   # plain text, like main articles
    return f"""<article class="article se-article" data-se-id="{se_id}">
  <h2 class="article-headline">{article['headline_html']}</h2>
  <p class="article-source">{source}</p>
  <div class="article-body-zh">{article['body_html']}</div>
  <button class="translation-toggle" type="button">顯示翻譯 Show Translation</button>
  <div class="article-body-en" hidden>{translation}</div>
</article>"""


if __name__ == "__main__":
    main()
