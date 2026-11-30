# /wisdom — Daily Wisdom Pipeline

You are running the Daily Wisdom pipeline. This generates today's 每日智慧 page with Heart Sutra, Mengzi, and Zen passages.

All intermediate results are checkpointed to `data/pipeline/`.

---

## Runner mode (agentbox)

First check for `data/prefetch/runner.json`. If it exists and its `"date"` is
today (Eastern), you are running under `server/run_daily.sh` on agentbox, where
shell commands have **no network access** (sandbox). The runner has already done
every network step for you, so:

- **Skip the git sync step** (checkout/fetch/pull) — the runner pulled the
  correct branch just before starting you. Do not change branches.
- **Never run `git push`, `git fetch` or `git pull`, and never use
  `mcp__github__push_files`.** At the commit/push step, make the local commit
  only; the runner pushes after you finish and verifies the push.

Everything else (agents, WebSearch/WebFetch, local scripts) works normally.

## Step 0a: Sync working tree with origin/main

The cloud Routine's VM may retain working-tree state across runs.
Without `git pull`, an older `docs/wisdom.html` will be archived
under a stale date and the chain will skip days. Run as **separate
Bash calls** (not chained with `&&`):

```bash
git checkout main
```
```bash
git fetch origin main
```
```bash
git pull --rebase origin main
```

If `git pull` reports conflicts, stop and surface the error.

## Step 0b: Determine today's date in Eastern time (Ann Arbor)

**Do not trust the injected `# currentDate` for `{today}`.** Cloud schedulers may run in UTC, which can put the orchestrator on a different calendar day than Ann Arbor (America/Detroit) — and Heart Sutra segment selection depends on day-of-week. Compute the authoritative date and weekday once, here, and reuse for every downstream substitution:

```bash
python3 -c "from datetime import datetime; from zoneinfo import ZoneInfo; n=datetime.now(ZoneInfo('America/Detroit')); print(n.strftime('%Y-%m-%d')); print(n.weekday())"
```

First line is `{today}`. Second line is the day-of-week index (Monday=0, Sunday=6) for Heart Sutra segment selection.

## Step 1: Read config and check idempotency

Read these files:
- `config/settings.json` — reading level, timezone
- `config/wisdom.json` — source configurations for each section
- `data/wisdom_progress.json` — Mengzi and Zen progress tracking

**Idempotency check:** If `wisdom_progress.json` shows `last_served_date` matches today for BOTH Mengzi and Zen, AND `docs/wisdom.html` exists, skip generation entirely. Print "Wisdom page already generated for today." and stop.

## Step 2: Select today's content

Determine today's date in America/Detroit timezone.

For each enabled section in `config/wisdom.json`:

1. **Heart Sutra:** Read `data/sources/heart_sutra.json`. Select the segment matching today's day-of-week (Monday=0, Tuesday=1, ..., Sunday=6).

2. **Mengzi:** Read `data/sources/mengzi_passages.json`. Select the passage at `next_passage_index` from `wisdom_progress.json`. If the index exceeds the total passages, wrap around to 0.

3. **Zen:** Read `data/sources/zen_passages.json`. Select the passage at `next_passage_index` from `wisdom_progress.json`. If the index exceeds the total passages, wrap around to 0.

## Step 3: Wrap Chinese text in character spans

For each content unit's Chinese text, wrap every CJK character in `<span class="c">` tags. This can be done with a simple Python script or inline:

```python
import re
def wrap_chars(text):
    """Wrap each CJK character in <span class="c"> tags."""
    return re.sub(r'([一-鿿㐀-䶿豈-﫿，。、「」：；！？（）—])',
                  r'<span class="c">\1</span>', text)
```

Build content units in the same schema as newsletter articles:
```json
[
  {
    "headline_html": "<span class=\"c\">般</span><span class=\"c\">若</span>...",
    "body_html": "<p><span class=\"c\">觀</span>...</p>",
    "headline_plain": "般若波羅蜜多心經 — Heart Sutra — Monday",
    "source_label": ""
  }
]
```

Write to `data/pipeline/articles.json` (same filename the glossary pipeline expects).

## Step 4: Translations

For each content unit, check if a cached English translation exists in the source file (the `translation` or `translation_en` field). If it does, use it directly.

If no cached translation exists, dispatch a **translator-classical** agent:
- Agent prompt: "Translate this classical Chinese text to clear, modern English.\n\nText:\n{chinese_text}\n\nContext: {context_string}"

Write all translations to `data/pipeline/translations.json`.

## Step 5: Context-correct readings

Same as the newsletter's Step 5.5 (replaces the old glossary):

**5a. Prepare** (dictionary pass; builds the MOE index on first run):
```bash
python3 scripts/build_moe_index.py
python3 scripts/annotate.py prepare --articles data/pipeline/articles.json
```

**5b. Dispatch the reading-annotator agent** (Opus). It reads `data/pipeline/annotate_in.json` and writes `data/pipeline/annotate_out.json` itself:
- Agent prompt: "Annotate today's text. Input: data/pipeline/annotate_in.json. Output: data/pipeline/annotate_out.json. Follow the instructions in your agent definition."

If the page is long (more than ~1,500 characters across blocks), split `annotate_in.json` into two halves by block and dispatch two agents in parallel writing `annotate_out_1.json` / `annotate_out_2.json`, then merge their `blocks` lists into `annotate_out.json` with a short Python one-liner.

**5c. Validate** — checks every reading against the Taiwan MOE dictionaries, repairs any it doesn't allow (logged), and writes `data/pipeline/readings.json`:
```bash
python3 scripts/annotate.py validate
```
If it exits with code 3, some blocks were missed or garbled by the agent (they now carry dictionary readings flagged "not checked in context"). Re-annotate exactly those, once:
```bash
python3 scripts/annotate.py prepare --articles data/pipeline/articles.json --only data/pipeline/annotate_retry.json --out data/pipeline/annotate_in_retry.json
```
Dispatch the reading-annotator with input `data/pipeline/annotate_in_retry.json` and output `data/pipeline/annotate_out_retry.json`, then run `python3 scripts/annotate.py validate` again (it merges the retry output over the first). If it still exits 3, continue — those blocks ship with flagged dictionary readings; list them in the run summary. If the agent produced nothing at all, continue anyway: the assembler gives every block dictionary readings flagged as unchecked.

## Step 6: Assemble and validate

```bash
python3 scripts/assemble.py --page-type wisdom --date {today}
python3 scripts/validate.py --page-type wisdom
```

Handle any validation failures.

## Step 7: Update progress

Update `data/wisdom_progress.json`:
- Increment `mengzi.next_passage_index` by 1 (wrap to 0 if past end)
- Increment `zen.next_passage_index` by 1 (wrap to 0 if past end)
- Set `mengzi.last_served_date` and `zen.last_served_date` to today's date

## Step 8: Commit and push (chunked + verified)

```bash
git add -A docs/ data/wisdom_progress.json
git commit -m "Daily Wisdom {today}"
```

**First, try a real git push** — byte-exact, and what agentbox uses (deploy key):
```bash
git push origin HEAD:main
```
If it succeeds, run `git fetch origin main && git diff origin/main..HEAD --name-only` (must print nothing), skip the MCP procedure below, and go to the next step. Only if it fails (the cloud routine's git proxy returns HTTP 403) use the MCP procedure, which has the model retype each file — it has corrupted Chinese characters before, so it is the fallback, not the default.

The cloud Routine uses `mcp__github__push_files` (the git proxy
returns HTTP 403 on push). A single push call has been observed to
silently drop the largest files. Push in small groups with explicit
verification.

1. **Plan.**
   ```bash
   python3 scripts/push_planner.py
   ```
   Read the JSON plan. Each `group` is ≤25 KB and corresponds to one
   MCP call.

2. **Push each group SEPARATELY** via `mcp__github__push_files`.
   - Use commit message "Daily Wisdom {today}" for every group.
   - Wait for each call to succeed before starting the next.

3. **Verify.**
   ```bash
   git fetch origin main && git diff origin/main..HEAD --name-only
   ```
   Output MUST be empty. Re-push any leftover files individually and
   re-verify.

4. **Sync local.** Once verification is clean:
   ```bash
   git fetch origin main
   git checkout main
   git pull --rebase origin main
   ```

Fall back to `git push origin HEAD:main` only if MCP fails repeatedly —
this publishes the commits straight to the Pages branch. Do NOT use plain
`git push`: an unattended cloud session may be checked out on a `claude/*`
working branch, and plain `git push` would strand the commits off `main`
where GitHub Pages can't see them. Afterward verify `origin/main` advanced
(`git log --oneline -1 origin/main`). Do NOT generate top-up commits.

## Step 9: Cleanup checkpoints

```bash
rm -f data/pipeline/*.json data/pipeline/*.txt data/pipeline/*.tsv
```

## Summary

Print:
- Heart Sutra: which day-of-week segment was served
- Mengzi: which passage index and chapter
- Zen: which passage index
- Link: https://tamdur.github.io/chinese-learning-newsletter/wisdom.html
