# Chinese Reading Newsletter — 今日讀報

## Purpose
A daily Chinese reading site for a single user. A Claude Code pipeline generates multiple page types — news, classical wisdom, and culture desk articles — in Traditional Chinese at a calibrated reading level, served as static HTML. The user reads on desktop and iPhone; tapping (mobile) or hovering (desktop) a character shows its word with the Taiwan-standard reading *as used in that sentence* (shown as Hanyu Pinyin with tone marks; stored as zhuyin), an English gloss, and audio.

## User Background
- Heritage Mandarin speaker (rusty), actively re-learning
- Lives in Ann Arbor, Michigan (moved from Chicago, July 2026)
- PhD climate scientist; works in climate risk / catastrophe modeling; follows AI safety closely. Technically proficient but no web development experience
- Reads: HN, FT/Unhedged-style markets, Marginal Revolution, AI/AGI (esp. Earth & climate AI), climate science, local Ann Arbor news; sports remit: Michigan football + men's/women's basketball, Cubs, Bears, Bulls, Arsenal
- Reads on desktop (Zhongwen) and mobile (site's tap-for-glossary popup)

## Technical Constraints
- **Traditional Chinese only** (繁體中文) — never output simplified characters
- **Readable text in the DOM** — all Chinese text in standard elements (p, span, h2, li); every character is a `<span class="c" data-w=…>` pointing at its word in `docs/readings/<page>.json`. Zhongwen is no longer a constraint (the site has its own popup)
- **Taiwan-standard readings** — zhuyin per MOE 國語辭典簡編本 (school standard), 重編 as fallback; never CEDICT readings (mainland). See `plans/pronunciation-webapp.md`
- **Delivery** — site in `docs/`, served by a private web app on agentbox (`server/dubao_server.py`, tailnet only, `https://agentbox.tail946ee6.ts.net/`); GitHub Pages stays as fallback until Ted retires it
- **Dark theme** — night-mode color scheme (dark navy background `#1a1a2e`, warm light text `#e0dcd4`). All generated HTML uses the dark palette from `templates/_shared.css`
- **Model tiers** — agents name a tier alias (`opus`/`sonnet`/`haiku`), which always resolves to the latest model of that tier. Editorial judgment and writing use Opus
- **No frameworks** — vanilla HTML/CSS/JS only in generated output

## Site Structure
```
docs/
  index.html              ← Newsletter (latest issue)
  wisdom.html             ← Daily Wisdom (latest, idempotent per day)
  obsessions.html         ← Obsessions culture desk (latest)
  archive/
    YYYY-MM-DD.html       ← Newsletter archives
    wisdom/
      YYYY-MM-DD.html     ← Wisdom archives
    obsessions/
      YYYY-MM-DD.html     ← Obsessions archives
```

## File Structure
- `config/settings.json` — reading level, article count, timezone, global prefs
- `config/interests.json` — newsletter topic labels, source hints, selection guidance
- `config/wisdom.json` — wisdom source configs (Heart Sutra, Mengzi, Zen)
- `config/obsessions.json` — obsession definitions + editorial voice
- `data/obsessions_headline_log.json` — running headline log with `topic` field for semantic dedup
- `config/editorial_standards.md` — **the house taste**: who the reader is, what earns a slot, what never runs, sports remit, slow-news-day guidance. Read by the editor every run; edit in plain language
- `data/newsletter_topic_ledger.json` — index of printed stories' `topic`+`angle`+`story_type` (read by the editor, appended by `ledger_update.py`)
- `data/newsroom_log.json` — per-issue audit: candidate pool size, picks, printed count, the editor's rationale
- `data/polyphonic_chars.json` — committed list of polyphonic (多音字) single characters; routes them to the context-aware glossary agent instead of a context-blind dictionary reading
- `data/wisdom_progress.json` — Mengzi + Zen passage tracking
- `data/sources/` — cached source texts (Heart Sutra, Mengzi, Zen passages)
- `templates/_shared.css` — shared CSS for all page types
- `templates/_shared.js` — shared JS (translation toggle, mobile glossary popup)
- `templates/newsletter.html` — newsletter reference template
- `templates/wisdom.html` — wisdom reference template
- `templates/obsessions.html` — obsessions reference template
- `scripts/assemble.py` — page-type-aware HTML assembly (`--page-type newsletter|wisdom|obsessions`)
- `scripts/validate.py` — page-type-aware validation (`--page-type newsletter|wisdom|obsessions`)
- `scripts/build_moe_index.py` — Taiwan MOE reading index (簡編本 primary, 重編 fallback) → `data/moe_index.json` (gitignored)
- `scripts/annotate.py` + `reading-annotator` agent — per-character readings in context: dictionary candidates → Opus choice → MOE validation/repair → `data/pipeline/readings.json`
- `scripts/readings_html.py` — rebuilds content from validated tokens (data-w spans, data-pa paragraphs) for `assemble.py`
- `scripts/eval_readings.py` + `data/eval/gold_readings.jsonl` — 390-item gold set (MOE readings in context); 2026-11-30: annotator 99.2% (held-out 98.8%) vs old glossary 85.4%
- Word audio — human recordings from the MOE 國語辭典簡編本 (one per character per reading, CC BY-ND 3.0 TW). `scripts/build_syllables.py` cuts each to its first utterance on agentbox (`~/dubao-syllables`, ~6.4K clips); `scripts/syllable_audio.py` plays a word in the exact reading the popup shows (`/audio/<id>.wav`, `/say?t=&z=`): a natural whole-word recording when the dictionary has one (`scripts/build_word_audio.py`, ~27K words in `~/dubao-words`, real neutral tones and sandhi), otherwise stitched from syllables. No paragraph audio. `scripts/listen_page.py` builds Ted's by-ear check. (Azure was dropped 2026-11-30: account sign-up failed.)
- `server/` — agentbox web app (`dubao_server.py`: site, audio, study API, ideas API), study state (`study.py`), ideas log (`ideas.py`), flashcards page (`static/review.html`), ideas page (`static/ideas.html`), the app shell (`static/app/shell.{js,css}`), cron watchdog, daily runner (`run_daily.sh`); `test_app.py` checks the shell and ideas end to end
- Study features (agentbox only): ⚑ in the popup flags a hard word → flashcards at `/review.html` (spaced repetition) and woven into upcoming articles plus a 複習 block (`data/prefetch/flags.json`); 1–2 comprehension questions per article, answered in characters, feedback from Claude (Sonnet) on agentbox
- `scripts/glossary_lookup.py` — LEGACY (old pages only): CEDICT glossary pre-match
- `scripts/build_dictionary.py` — build CEDICT dictionary (gitignored) + emit committed `data/polyphonic_chars.json`
- `scripts/ledger_update.py` — append a published issue's PRINTED stories to the ledger (joins on the `rank` the writer echoes) + newsroom log
- `scripts/reader_memory.py` — build `data/pipeline/reader_memory.md`: English text of every article printed in the last 14 days (the editor's memory of what the reader knows)
- `scripts/fetch_feeds.py` — deterministic RSS fetch with real publisher timestamps (City of Ann Arbor, MLive, Michigan Daily, Bridge Michigan, Michigan Advance, FT, Marginal Revolution, Cubs, BBC Sport Arsenal, ESPN CFB)
- `scripts/newsroom_check.py` — checks the editor's output shape (6 stories or a stated reason, exactly 2 sports in remit, no Chicago local, reader-memory fields); `scripts/test_newsroom.py` tests it and the ledger
- `scripts/build_wisdom_sources.py` — fetch and cache Heart Sutra + Mengzi texts

## One App, and the Ideas Log
Everything is one app on agentbox: the server injects `server/static/app/shell.{js,css}` into every HTML page it serves (today's pages, archives, flashcards, ideas), giving one set of tabs (今日讀報 · 每日智慧 · 深度專題 · 複習 · 想法; top bar on desktop, bottom tab bar on phones) and a ＋想法 button. Change navigation and app-wide behavior there, not in `assemble.py` (generated pages keep their old `.site-nav` only for the GitHub Pages fallback; the shell hides it).

**Read the ideas log before working on the app.** Ted writes ideas for improving it from any page; each is saved with the context that prompted it (page, issue date, the article and paragraph in view, any selected text). Start an improvement session with:
`ssh -o BatchMode=yes claude@agentbox 'cd ~/work/dubao && python3 server/ideas.py list'`
When you act on one, close it with a note saying what changed (and the commit): `python3 server/ideas.py set ID done "…"`; use `doing` while in progress and `declined` with a reason rather than leaving it open. Ted sees these notes on /ideas.html. The log lives in `~/.local/state/dubao/ideas.json` on agentbox, never in git.

## Commands
- `/go` — daily orchestrator: runs `/newsletter` → `/wisdom` → `/obsessions` sequentially
- `/newsletter` — full news pipeline: scout → select → write (with integrated research) → translate → readings → assemble → validate → commit/push (real `git push` first; MCP retyping only as cloud fallback)
- `/wisdom` — wisdom pipeline: select passages → wrap chars → translate (cached or agent) → glossary → assemble → commit/push. Idempotent per day.
- `/obsessions` — obsessions pipeline: scout → write → translate → glossary → assemble → commit/push
- `/se <topic> [char_count]` — on-demand Special Edition: research → write → translate → glossary → insert into current newsletter → commit/push. Ephemeral (wiped on next `/newsletter` run).

## Reading Level Approach
Reading level is natural language guidance to Claude Opus, NOT a character whitelist. Current setting: grade 3 (Taiwanese elementary school equivalent; lowered from 4 on 2026-11-30 at the reader's request). The description in settings.json tells Claude what vocabulary, grammar, and character complexity to target. Adjust by editing the description conversationally.

## Tone Guidelines
- **Newsletter:** Knowledgeable friend explaining the news over coffee. Casual but informed.
- **Wisdom:** Faithful rendering of classical texts with clear modern translations.
- **Obsessions:** Museum curator voice — real knowledge shared vividly and succinctly.

## Editorial Identity
A one-reader morning briefing from Ann Arbor: The Economist's analytical, globally-minded sensibility, run like a Punchbowl-style rundown the reader can study in ~15 minutes. Transformative AI is the lead beat. The full house taste — including what never runs (crime cases, celebrity trials, water-cooler stories) — lives in `config/editorial_standards.md`, written from the reader's 2026-11-30 voice memo. Change editorial direction by editing that memo, not by adding rules here.

## How the Newsroom Works (since 2026-11-30)
The editor (story-selector, Opus) uses judgment rather than hard gates:
- **Newness is judged against what the reader already read, not the clock.** `scripts/reader_memory.py` gives the editor the English text of every article printed in the last 14 days. A running story earns another installment when enough has changed since the reader last saw it; a few-days-old story the paper never ran can still run, with its date stated honestly. Scout `published` timestamps are information, not a gate. (The old 24-hour hard rule left issues averaging 3.2 of 6 stories over 2026-10-30..11-28.)
- **The editor fills the paper.** Six stories: four desk (AI, economy & markets, US national, world, Ann Arbor & Michigan local, climate risk) and two sports chosen on merit from Michigan football / men's & women's basketball, Cubs, Bears, Bulls, Arsenal (no team guaranteed; Arsenal stories open with 兵工廠線). When the pool is thin it searches itself, or runs a follow-up / explainer / feature / local-service / preview piece. Fewer than six only with a stated `short_paper_reason`.
- **Checks, not gates.** `scripts/newsroom_check.py` verifies the paper's shape after the editor runs; on failure the editor is sent back once. `data/newsroom_log.json` keeps each day's rationale so the editor's judgment is auditable.
- No Chicago/Illinois local news; Chicago appears only via the Cubs, Bears and Bulls.

## Daily Wisdom
Three sections served daily:
- **Heart Sutra** — 7 segments, one per weekday (Monday=0), cycles weekly
- **Mengzi (Mencius)** — sequential passages, advances one per day
- **Zen Buddhism** — sequential passages from curated source, advances one per day

Cached translations are used when available (Heart Sutra, Mengzi from ctext.org). Agent translation only when no cached version exists.

## Obsessions
User-configured topics in `config/obsessions.json`. Each active obsession gets a web-searched, specifically-sourced article daily. Museum curator editorial voice. User adds/removes/edits obsessions by editing the config file directly.

## Special Edition
On-demand deep-dive articles via `/se`. Inserts into the current newsletter page below main articles. Multiple SEs per day supported. Ephemeral — wiped when newsletter regenerates.

## Deferred
- Mobile-optimized layout
- Reading level auto-progression
- SE preservation across regeneration (`--preserve-se` flag)

## Conventions
- `USER:` prefix for inline annotations in plan/research docs
- Dates in YYYY-MM-DD format, America/Detroit timezone (was America/Chicago until 2026-11-30)
- Multiple issues per day allowed; current issue always at index file; previous same-day issues archived with `-2`, `-3` suffixes

## Local vs. Remote
Since 2026-11-30 the daily pipeline runs on **agentbox** (Hetzner, tailnet): cron fires `server/run_daily.sh` hourly; it proceeds once a day from 05:00 America/Detroit (retrying hourly until 08:00), fetches feeds/HN outside Claude's sandbox, runs `/newsletter` → `/wisdom` → `/obsessions` headless with Opus, and `git push`es each page to `origin/main` as it finishes (bytes, never MCP retyping). Status: `https://agentbox.tail946ee6.ts.net/health` and `~/.local/state/dubao/daily-YYYY-MM-DD.log` on agentbox. Manual run: `server/run_daily.sh --now` (add `DUBAO_FORCE=newsletter` to re-issue a page already dated today). The old cloud routine ("Generate chinese newsletter") is retired — see `plans/archive/cloud-routine.md`.

The user does **not** run the pipeline from this local clone. Expect **`origin/main` to be ahead of local** (daily content commits). Before committing local changes, `git fetch origin main` and `git pull --rebase origin main`; daily commits only touch generated content (`docs/`, `data/` logs), so the rebase is typically clean. agentbox pulls `main` at the start of every run, so merged pipeline changes go live the next morning.

Study state (flagged words, flashcard schedule, comprehension answers) lives only on agentbox in `~/.local/state/dubao/study.json` (`server/study.py`); it is never committed.
