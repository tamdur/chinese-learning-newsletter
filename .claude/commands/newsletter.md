# /newsletter — Newsletter Pipeline

You are running the newsletter pipeline. This generates today's issue of 今日讀報.

All intermediate results are checkpointed to `data/pipeline/`. If a previous run was interrupted, check for existing checkpoint files and resume from where it left off (see Step 0).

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
- **Step 2:** do not run `scripts/fetch_feeds.py` and do not dispatch
  `news-scout-hn`. Use the runner's files instead:
  `data/prefetch/candidates_feeds.json` and `data/prefetch/candidates_hn.json`
  (same JSON shape as the feed fetch and the HN scout). Still dispatch the three
  web-search scouts.

Everything else (agents, WebSearch/WebFetch, local scripts) works normally.

## Generation

This phase uses the subagent architecture. Execute these steps in order. After each step, **checkpoint results to `data/pipeline/`** using the Write tool.

### Step 0: Sync working tree with origin/main

The cloud Routine's VM may retain working-tree state across runs. If
the previous run's MCP push completed but the volume kept stale local
files (or the previous push left a partial state), the next run will
build against that stale state and the resulting archive will skip
days. Always start from a clean origin/main.

Run as **separate Bash calls** (not chained with `&&`):

```bash
git checkout main
```
```bash
git fetch origin main
```
```bash
git pull --rebase origin main
```

If `git pull` reports merge conflicts, stop the pipeline and surface
the error.

### Step 0a: Determine today's date in Eastern time (Ann Arbor)

**Do not trust the injected `# currentDate` for `{today}`.** Cloud schedulers may run in UTC, which can put the orchestrator on a different calendar day than Ann Arbor (America/Detroit). Compute the authoritative date once, here, and reuse it for every downstream `{today}` substitution (scout prompts, selected.json date field, assemble.py --date, commit messages, archive filenames):

```bash
python3 -c "from datetime import datetime; from zoneinfo import ZoneInfo; print(datetime.now(ZoneInfo('America/Detroit')).strftime('%Y-%m-%d'))"
```

Use the stdout of this command — and only this command — as the value of `{today}` for the rest of the pipeline. Same for `{current_hour}` if needed:

```bash
python3 -c "from datetime import datetime; from zoneinfo import ZoneInfo; print(datetime.now(ZoneInfo('America/Detroit')).strftime('%H'))"
```

### Step 0b: Check for existing checkpoints (resume support)

Check if `data/pipeline/` exists and contains checkpoint files. If it does:

1. Read `data/pipeline/selected.json` (if it exists) and check its date field
2. If the date matches today: resume from the latest checkpoint
   - If `readings.json` exists → skip to Step 5.7
   - If `translations.json` exists but not `readings.json` → skip to Step 5.5
   - If `articles.json` exists but not `translations.json` → skip to Step 5
   - If `selected.json` exists but not `articles.json` → skip to Step 4
   - If `candidates.json` exists but not `selected.json` → skip to Step 2.5
3. If the date does NOT match today: delete all files in `data/pipeline/` and start fresh

If `data/pipeline/` doesn't exist, create it and start from Step 1.

### Step 1: Read config files

Read these files directly in this session:
- `config/settings.json` — reading level, article count, title
- `config/interests.json` — topics, source hints, selection guidance

### Step 2: Gather candidates — feeds + four scout agents in parallel

Run the RSS fetch (deterministic, real publisher timestamps) and launch the four scout agents simultaneously:

```bash
python3 scripts/fetch_feeds.py
```
Writes `data/pipeline/candidates_feeds.json` (City of Ann Arbor, MLive, Michigan Daily, Bridge Michigan, Michigan Advance, FT Unhedged/Markets, Marginal Revolution, Cubs, BBC Sport Arsenal, ESPN college football). A failed feed is skipped, never fatal.

1. **news-scout-hn** (Haiku): Fetch HN front page via Algolia API.
   - Agent prompt: "Fetch the Hacker News front page stories via the Algolia API. Follow the instructions in your agent definition."

2. **news-scout-web** (Sonnet): The desk — AI (incl. Earth/climate AI), economics & markets, world, business, climate risk, ideas.
   - Agent prompt: "Today's date is {today}. Run 4-6 targeted web searches as the desk scout. Lead beat: transformative AI, with one search on AI for Earth and climate. Also cover economics & markets, international affairs, business, climate risk, and science/ideas. Sports and Ann Arbor/Michigan local are covered by other desks. Return results as a JSON array. Follow the instructions in your agent definition."

3. **news-scout-national** (Sonnet): US national + Ann Arbor / Michigan local.
   - Agent prompt: "Today's date is {today}. Run 4-6 web searches for consequential US national news and Ann Arbor / Washtenaw / Michigan local news. Sports are covered by the sports desk. Return results as a JSON array. Follow the instructions in your agent definition."

4. **news-scout-sports** (Sonnet): The sports remit — Michigan football, Michigan men's & women's basketball, Cubs, Bears, Bulls, Arsenal.
   - Agent prompt: "Today's date is {today}. Run 4-5 web searches across the sports remit (Michigan football, Michigan men's and women's basketball, Cubs, Bears, Bulls, Arsenal), focusing on teams in season or with real news. Return results as a JSON array. Follow the instructions in your agent definition."

Wait for all to return.

**Checkpoint:** Write the combined list (feeds + the four scouts) to `data/pipeline/candidates.json`. Write the agents' JSON with a small Python merge if it is large, rather than retyping it.

### Step 2.5: Build the reader memory

```bash
python3 scripts/reader_memory.py --today {today}
```

Writes `data/pipeline/reader_memory.md`: the English text of every article printed in the last 14 days — what the reader already knows. The editor judges newness against this, not against the clock.

### Step 3: Dispatch the editor (story-selector)

Launch the **story-selector** agent (Opus). It reads `config/editorial_standards.md`, `data/pipeline/reader_memory.md`, the topic ledger, and the candidates; it may run its own web searches when the pool is thin.
- Agent prompt: "Today is {today}, approximately {current_hour}:00 Eastern time. The candidate pool is in `data/pipeline/candidates.json` ({n} candidates). Put out today's six-story paper. Follow the instructions in your agent definition and return only the JSON."

**Checkpoint:** Write `data/pipeline/selected.json` — the editor's full output, with `"date": "{today}"` at the top level.

**Check, then send back once if needed:**
```bash
python3 scripts/newsroom_check.py --articles none
```
If it prints FAIL, re-dispatch the editor once with: "Your paper failed these checks:\n{errors}\nYour previous output is in data/pipeline/selected.json. Fix it — find replacement stories if needed — and return the full corrected JSON." Overwrite `selected.json` and re-run the check. If it still fails, continue anyway and list the errors in the run summary (a thin paper is better than no paper).

### Step 4: Dispatch article-writer

Dispatch the **article-writer** agent (Opus). The agent reads `data/pipeline/selected.json` itself, fetches sources via WebFetch/WebSearch, and writes its output directly to `data/pipeline/articles.json`. It returns only a short manifest as text — do not expect the article HTML in the agent response.

- Agent prompt: "Write today's articles. Selected stories are in `data/pipeline/selected.json`. Follow the instructions in your agent definition."

**Verify checkpoint:** confirm `data/pipeline/articles.json` exists and holds one entry per selected story, each with `rank`, `headline_html`, `body_html`, `headline_plain`, `source_label`. Then run `python3 scripts/newsroom_check.py`; if it reports an article error (missing rank echo, missing 兵工廠線 slug), re-dispatch the writer once with the errors. If articles.json is missing or malformed, re-dispatch once.

**Why this pattern:** Large structured artifacts are written by the producing agent and read back by the orchestrator. This avoids streaming a large tool result and a large follow-up `Write` call in the same orchestrator turn — both of which can trip stream idle timeouts on the cloud harness. Apply the same pattern to any future agent whose output exceeds a few KB.

### Step 5: Dispatch translators in parallel (one per article)

Launch all agents simultaneously:

**Translators** (Haiku): For each article in `articles.json`, launch a **translator** agent with the plain Chinese text (headline_plain + body text with span tags stripped):
- Agent prompt: "Translate this Traditional Chinese news article to natural English. Maintain paragraph structure. Output HTML <p> tags only.\n\nHeadline: {headline_plain}\n\n{body_text_plain}"

All run concurrently. Wait for all to return.

**Checkpoint:** Write `data/pipeline/translations.json` — array of HTML translation strings, in `articles.json` order.

### Step 5.5: Context-correct readings (Taiwan MOE zhuyin per character)

Replaces the old glossary. Every character gets the reading it has *in its
sentence*, checked against the Taiwan Ministry of Education dictionaries; the
page popup (desktop hover, mobile tap) and the audio use exactly these.

**5.5a. Prepare** (dictionary pass; builds the MOE index on first run):
```bash
python3 scripts/build_moe_index.py
python3 scripts/annotate.py prepare --articles data/pipeline/articles.json
```

**5.5b. Dispatch the reading-annotator agent** (Opus). It reads `data/pipeline/annotate_in.json` and writes `data/pipeline/annotate_out.json` itself:
- Agent prompt: "Annotate today's text. Input: data/pipeline/annotate_in.json. Output: data/pipeline/annotate_out.json. Follow the instructions in your agent definition."

If the page is long (more than ~1,500 characters across blocks), split `annotate_in.json` into two halves by block and dispatch two agents in parallel writing `annotate_out_1.json` / `annotate_out_2.json`, then merge their `blocks` lists into `annotate_out.json` with a short Python one-liner.

**5.5c. Validate** — checks every reading against the Taiwan MOE dictionaries, repairs any it doesn't allow (logged), and writes `data/pipeline/readings.json`:
```bash
python3 scripts/annotate.py validate
```
If it exits with code 3, some blocks were missed or garbled by the agent (they now carry dictionary readings flagged "not checked in context"). Re-annotate exactly those, once:
```bash
python3 scripts/annotate.py prepare --articles data/pipeline/articles.json --only data/pipeline/annotate_retry.json --out data/pipeline/annotate_in_retry.json
```
Dispatch the reading-annotator with input `data/pipeline/annotate_in_retry.json` and output `data/pipeline/annotate_out_retry.json`, then run `python3 scripts/annotate.py validate` again (it merges the retry output over the first). If it still exits 3, continue — those blocks ship with flagged dictionary readings; list them in the run summary. If the agent produced nothing at all, continue anyway: the assembler gives every block dictionary readings flagged as unchecked.

### Step 5.7: Update the topic ledger

Append today's stories to the topic ledger so tomorrow's selector remembers what
angles ran today:

```bash
python3 scripts/ledger_update.py
```

This reads `data/pipeline/selected.json` (topic/angle per story) and
`data/pipeline/articles.json` (Chinese headlines, joined on the `rank` each
article echoes) and appends the PRINTED stories to the committed
`data/newsletter_topic_ledger.json`. It also appends the day's audit (pool size,
picks, printed count, the editor's rationale) to `data/newsroom_log.json`. It is idempotent per date (safe on re-runs)
and trims to the last ~30 days. The assembler stages this file in Step 6's
commit, so it lands on origin atomically with the issue in Step 6.5 — if the
push fails, the ledger isn't published either, keeping ledger and site in sync.

### Step 6: Dispatch validator

Launch the **assembler** agent (Sonnet) — this is now a validation agent, not a content generator:
- Agent prompt: "Today's date is {today}. Run assembly and validation per your agent definition. All checkpoint files are in data/pipeline/."
- The agent runs `python3 scripts/assemble.py --page-type newsletter --date {today}` and `python3 scripts/validate.py --page-type newsletter`
- It handles any validation failures by re-dispatching sub-agents as needed
- It commits (but does NOT push — the orchestrator handles that)

### Step 6.5: Push via MCP (chunked + verified)

**First, try a real git push** — byte-exact, and what agentbox uses (deploy key):
```bash
git push origin HEAD:main
```
If it succeeds, run `git fetch origin main && git diff origin/main..HEAD --name-only` (must print nothing), skip the MCP procedure below, and go to the next step. Only if it fails (the cloud routine's git proxy returns HTTP 403) use the MCP procedure, which has the model retype each file — it has corrupted Chinese characters before, so it is the fallback, not the default.

The cloud Routine uses `mcp__github__push_files` because the git proxy
returns HTTP 403 on push. A single push call has been observed to
silently drop the largest files when the commit includes many or
large files (the orchestrator exceeds its per-turn budget while
reading file contents). The fix: push in small groups with explicit
verification.

1. **Plan the push.** Run:
   ```bash
   python3 scripts/push_planner.py
   ```
   The script reads `git diff --name-only HEAD~1`, sizes each file,
   and prints a JSON plan with one or more `groups`, each ≤25 KB.
   Read the plan output.

2. **Push each group as a SEPARATE `mcp__github__push_files` call.**
   Do NOT try to push everything in one call. For each group in order:
   - Read every file in the group via the Read tool
   - Call `mcp__github__push_files` with just that group's files
   - Use commit message "Newsletter {today}" for every group (a single
     run will produce one commit per group on origin/main; that is
     expected and acceptable — better than dropped files)
   - Wait for the call to return successfully before starting the
     next group

3. **Verify.** After the last group, run the plan's `verify_cmd`:
   ```bash
   git fetch origin main && git diff origin/main..HEAD --name-only
   ```
   Output MUST be empty. Any line is a file that did not land on
   origin/main. Re-push each missing file in its own MCP call, then
   re-verify.

4. **Sync local.** Once verification is clean:
   ```bash
   git fetch origin main
   git checkout main
   git pull --rebase origin main
   ```

5. If MCP push fails repeatedly, fall back to `git push origin HEAD:main`
   — this publishes the current commits straight to the Pages branch.
   Do NOT use plain `git push`: in an unattended cloud session the
   checkout may be on a `claude/*` working branch, and plain `git push`
   would strand the day's commits off `main`, where GitHub Pages can't
   see them (this is exactly what happened on 2026-07-03). After the
   fallback, verify with `git log --oneline -1 origin/main` that
   origin/main shows today's date. Report any error so the user can
   investigate; do NOT generate top-up commits (that's what produced the
   broken 2026-05-10 state).

### Step 7: Cleanup checkpoints

After successful push, delete checkpoint files:
```bash
rm -f data/pipeline/*.json data/pipeline/*.txt data/pipeline/*.tsv
```

---

## Summary

Print a summary:

- The printed headlines (in Chinese with English titles), each with its `story_type`
- The editor's `rationale` (and `short_paper_reason` if under 6) and the `newsroom_check.py` result
- Any warnings from assembly or validation
- **Link:** https://tamdur.github.io/chinese-learning-newsletter/
