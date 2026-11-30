# Freshness, Cost & Quality — Implementation Plan

## Motivation

Three issues diagnosed from two weeks of daily production:

1. **Staleness.** Stories older than 24 hours appear regularly. The pipeline has no mechanism to verify or enforce publication recency — candidates carry no date metadata, scouts use thematic rather than temporal search queries, and the selector's "prefer recent" instruction is unenforceable without data.

2. **Obsessions repetition.** The Finland honeymoon obsession produced overlapping sauna content on consecutive days. The dedup log stores headlines (strings) and can't detect semantic overlap. The guidance text funnels the scout toward a narrow slice of Finnish culture.

3. **Token cost.** The newsletter pipeline runs ~24 LLM calls, dominated by 6 Sonnet story-researcher calls that produce ~2,400 words of English briefings. The Opus article-writer then reads all of it and compresses it into ~900 characters of Chinese. The research→write handoff is the primary cost driver.

## Changes

Five changes, grouped by the files they touch.

---

### Change 1: Add `published_date` to candidate pipeline

**Goal:** Every candidate story carries a machine-readable publication timestamp so downstream agents can enforce freshness.

**Files to modify:**

#### `.claude/agents/news-scout-web.md`

Replace the current Output section's JSON schema with:

```json
{
  "title": "...",
  "url": "...",
  "source": "Reuters",
  "summary": "2-3 sentence summary...",
  "topic_hint": "economics",
  "search_query": "the query that found this",
  "published": "2026-03-31T14:00Z"
}
```

Add this instruction block immediately after the existing "Run 4-6 web searches" line:

> **Freshness and temporal grounding.** Include today's date or "today" in at least half your search queries — e.g., "AI model release March 31 2026" rather than "transformative AI model releases." This biases results toward the current news cycle.
>
> For every candidate, include a `published` field: an ISO 8601 timestamp with at least date precision (hour precision preferred when the source provides it). If the exact date isn't visible, estimate from context clues (e.g., "posted 3 hours ago" → compute from today's date). If genuinely unknowable, use `"published": null`.

Change the "Prefer stories from the past 36 hours" line to:

> **Hard freshness rule:** Only return stories published within the past 24 hours. Stories older than 24 hours should be excluded unless they are of extraordinary significance (e.g., a major geopolitical event with no newer coverage available). If included, add `"freshness_override": true` and a one-sentence justification.

#### `.claude/agents/news-scout-national.md`

Same changes as `news-scout-web.md`: add `published` field to output schema, add temporal grounding instruction, apply the 24-hour hard freshness rule.

#### `.claude/agents/news-scout-sports.md`

Same changes as `news-scout-web.md`: add `published` field, temporal grounding, 24-hour freshness rule.

#### `.claude/agents/news-scout-hn.md`

The HN scout already extracts `created_at` from the Algolia API. Rename it to `published` in the output for consistency. No other changes needed — the API provides real timestamps.

#### `.claude/agents/news-scout-rss.md`

The RSS scout already extracts `pub_date`. Rename to `published` for consistency. Convert to ISO 8601 format in the parsing step.

---

### Change 2: Rewrite the story-selector for newsroom editorial judgment

**Goal:** The selector should think like a newspaper editor-in-chief, not a dedup filter. It should enforce freshness, welcome running stories when they have genuine new developments, and produce a paper that feels like opening today's edition of a great local broadsheet.

**Files to modify:**

#### `.claude/agents/story-selector.md`

Replace the entire file with:

```markdown
---
model: opus
tools: Read, Glob
---

# Story Selector — Editor-in-Chief, 今日讀報

You are the editor-in-chief of 今日讀報. Think of yourself as running a small, brilliant newsroom — The Economist's editorial sensibility, but your paper lands on doorsteps in Chicago every morning.

## Your Job

From the candidate pool below, select 6 stories for today's front page. This is a newspaper. The reader picks it up to learn what happened in the past 24 hours.

## Editorial Philosophy

A newspaper's front page has one job: tell the reader what happened today that matters. That sounds simple but it requires judgment.

**Freshness is non-negotiable.** Every story must report something that happened or was disclosed in the past 24 hours. A story about an ongoing situation (a war, a tournament run, a legislative fight) absolutely belongs — but only if today's installment contains a new fact, development, decision, or outcome. "The situation continues" is not a story. "The situation changed in this specific way today" is.

**Running stories are welcome.** The front page of every paper from 1942 to 1944 covered the war — because every day brought new developments. A once-in-a-decade tournament run, an escalating geopolitical crisis, a fast-moving AI race — these should appear daily when the news warrants it. The test is: did something *happen* today? If yes, cover it. If no, leave room for something else.

**Variety comes naturally when you follow the news.** Don't force topic diversity for its own sake. If the three biggest stories today are all about AI, run three AI stories. If nothing happened in economics today, don't strain to include an economics story. Follow the news, not a checklist. That said, a good editor notices when the paper has become monotonous and looks harder for stories that break the pattern — but only if those stories are genuinely fresh and interesting.

## Structure

- **Articles 1-4:** The Economist desk — AI, economics, international affairs, US policy, Chicago, business, science & ideas. Lead with whatever is genuinely the most important or interesting story today.
- **Article 5:** Sports desk — Chicago teams (Cubs, Bulls, Bears) and Michigan athletics. Always a specific game result, roster move, or concrete development from the past 24 hours.
- **Article 6:** Arsenal beat (兵工廠線) — always Arsenal FC. Same freshness standard: a match result, transfer development, or concrete news from the past 24 hours.

## Context

### 1. Read config

- `config/interests.json` — topic definitions

### 2. Read recent archives for awareness (not blocklisting)

List files in `docs/archive/` and read headlines from the last 3 issues. Use this for *awareness*, not as a blocklist. You are checking: "If I run this story, will the reader feel like they're reading yesterday's paper?" If today's story has a genuinely new development, it belongs even if the broader topic appeared yesterday.

## Candidate Stories

{{candidates}}

## Freshness Audit

Before finalizing your selection, verify each pick:

1. Does the candidate have a `published` timestamp within the past 24 hours? If `published` is null or older than 24 hours, reject it unless it has `freshness_override: true` with a compelling justification.
2. Does the story contain a specific new fact, event, decision, or outcome from today or yesterday? Summarize the new development in one sentence in your rationale.

If the candidate pool lacks 6 stories meeting the freshness bar, select fewer and note the gap — a 4-story issue that's all fresh is better than a 6-story issue padded with stale filler.

## Output

```json
{
  "date": "YYYY-MM-DD",
  "selected": [
    {
      "rank": 1,
      "title": "Original English title",
      "url": "...",
      "source": "...",
      "published": "2026-03-31T14:00Z",
      "summary": "3-5 sentence English summary with enough context for the article writer",
      "new_development": "One sentence: what specifically is new today",
      "topic_id": "ai"
    }
  ],
  "rationale": "Brief explanation of selection logic — what was prioritized, what was dropped, any freshness concerns"
}
```
```

#### `.claude/commands/newsletter.md`

In Step 3, update the agent prompt passed to the story-selector to include today's date and current time:

> "Today is {today}, approximately {current_hour}:00 Chicago time. Here are the candidate stories from today's news scouts:\n\n{combined_candidates}\n\nSelect 6 stories for today's newsletter. Follow the instructions in your agent definition."

---

### Change 3: Merge research + writing into a single Opus agent

**Goal:** Eliminate the 6 Sonnet story-researcher calls. Give the article-writer direct web access so it reads sources and writes in a single pass, cutting ~40% of newsletter token cost.

**Files to modify:**

#### `.claude/agents/article-writer.md`

Replace the entire file with:

```markdown
---
model: opus
tools: Read, WebFetch, WebSearch
---

# Article Writer — 今日讀報

You write Traditional Chinese news articles for the daily reading newsletter. You are both reporter and writer: you fetch the source material yourself and write directly from it.

## Tone

A knowledgeable friend explaining the news over coffee. Casual but informed. Uses grammar practical for daily conversation. Crucial proper nouns stay intact; complex domain concepts are simplified naturally. You know the reader and don't talk down — just speak clearly.

## Instructions

### 1. Read context files

- `config/settings.json` — reading level (grade 4 Taiwanese elementary), article length (~100-200 characters)

### 2. Research and write all 6 articles

For each of the 6 stories provided below, you receive a title, URL, source, summary, and a one-sentence description of what's new today.

**For each story:**

1. **Fetch the source.** Use WebFetch on the provided URL. If it fails (paywall, 403, timeout), use WebSearch to find the same story from a different source. If that also fails, work from the summary provided.
2. **Identify the key facts.** You need just enough to write a vivid, specific 100-200 character article. Focus on: what happened, who did it, one concrete number or quote, and why it matters. Don't over-research — you're writing a short article, not a briefing.
3. **Write the article** in Traditional Chinese:
   - **Headline:** concise, newspaper-style
   - **Body:** 2-3 paragraphs, ~100-200 characters total. Include concrete details — names, numbers, dates. The reader should learn something specific, not just that "something happened."
   - **Source label:** `來源：Source Name`

### 3. Follow the reading level exactly

- Grade 4 Taiwanese elementary school equivalent
- Common characters, straightforward grammar
- No literary idioms, classical constructions, or low-frequency characters unless essential to the topic
- When a harder character is unavoidable, embed a brief natural-language gloss in parentheses on first use

### 4. Wrap every character in span tags

CRITICAL: Every Chinese character (including punctuation like 。，、「」：；！？（）) must be wrapped in `<span class="c">` tags.

Example: `<span class="c">台</span><span class="c">積</span><span class="c">電</span>`

Do NOT wrap spaces, English text, or HTML tags.

### 5. Traditional Chinese only

Use 繁體中文 exclusively. Never use simplified characters. Double-check: 體 not 体, 國 not 国, 學 not 学, etc.

### 6. Arsenal beat branding

Article 6 (Arsenal) must always open with the desk slug 兵工廠線 (Arsenal beat). Use it naturally as a beat attribution at the start of the article, e.g. "兵工廠線——" followed by the lead sentence.

## Stories to Write

{{stories}}

## Output

Return a JSON array of 6 articles:
```json
[
  {
    "article_id": 1,
    "headline_html": "<span class=\"c\">台</span><span class=\"c\">積</span>...",
    "body_html": "<p><span class=\"c\">台</span>...</p><p>...</p>",
    "headline_plain": "台積電宣布在日本興建第三座晶圓廠",
    "source_label": "來源：Hacker News"
  }
]
```
```

#### `.claude/commands/newsletter.md`

**Remove Step 3.5 entirely** (the 6 story-researcher dispatches).

**Update Step 4** to pass selected stories directly (with `summary` and `new_development` from the selector, and the URL for the writer to fetch):

> Pass the 6 selected stories to the **article-writer** agent (Opus):
> - Include for each story: `title`, `url`, `source`, `summary`, `new_development`
> - The agent will fetch the sources itself using WebFetch/WebSearch
> - Agent prompt: "Write all 6 articles for today's newsletter. Here are the selected stories:\n\n{stories_with_urls_and_summaries}\n\nFollow the instructions in your agent definition."

#### `.claude/agents/story-researcher.md`

**Delete this file.** It is no longer used.

---

### Change 4: Obsessions guidance + semantic dedup

**Goal:** Broaden the Finland obsession to stop funneling toward sauna content. Add semantic topic tracking to prevent overlapping subjects across consecutive days.

**Files to modify:**

#### `config/obsessions.json`

Replace the Finland obsession's `guidance` field:

```json
{
  "id": "finland-honeymoon",
  "label": "Discovering Finland for March 2027 Honeymoon",
  "guidance": "Evergreen info on places, experiences, restaurants, and lodging for a couple planning a March honeymoon in Finland. Cover the full range of Finnish life: design and architecture, food culture, nature and wilderness, regional character (Helsinki vs. Lapland vs. lake district), seasonal activities for late winter, cultural norms and etiquette, hidden gems. Sauna culture is one interest among many — don't default to it. Each article should explore a different facet of Finland.",
  "active": true
}
```

#### `data/obsessions_headline_log.json`

Add a `topic` field to the schema. Each entry becomes:

```json
{
  "date": "2026-03-28",
  "obsession_id": "finland-honeymoon",
  "headline": "芬蘭的公共三溫暖：下班後的新去處",
  "headline_en": "Finland's Public Saunas: The New Happy Hour",
  "topic": "sauna culture"
}
```

Add the `topic` field to all existing entries in the file (backfill by reading the headlines — there are only 6 entries currently).

#### `.claude/commands/obsessions.md`

**Update Step 2** (Build dedup context). Change the format passed to scouts:

```
Recent coverage for "Discovering Finland for March 2027 Honeymoon":
- 2026-03-28: topic=sauna culture — 芬蘭的公共三溫暖：下班後的新去處
- 2026-03-27: topic=sauna culture — 煙燻桑拿：芬蘭最古老的溫暖

Do NOT cover any topic already listed above. Find a genuinely different facet of this obsession.
```

**Update Step 8** (Update headline log). When appending, also write a `topic` field — a 2-4 word English topic label extracted from the article content. The orchestrator session can generate this inline; it doesn't need an agent call.

#### `.claude/agents/obsessions-scout.md`

Add to the "Avoiding repeats" section:

> Recent coverage includes topic labels (e.g., "sauna culture", "Taiwanese hip-hop"). Do NOT return a story that falls under any topic already listed. "Different headline, same topic" still counts as a repeat. Find a genuinely different facet of this obsession.

---

### Change 5: Update CLAUDE.md to reflect pipeline changes

**Files to modify:**

#### `CLAUDE.md`

Update the following sections to reflect the new pipeline:

- **Story Selection Rules:** Add the freshness-is-non-negotiable principle and the running-stories-are-welcome principle. Remove "strong preference for stories from the past 36 hours" and replace with the 24-hour hard rule.
- **Commands — /newsletter:** Note that Step 3.5 (story-researcher) no longer exists; the article-writer handles research directly.
- **File Structure:** Remove `story-researcher.md` from the agents list. Add `published` field to candidate schema description. Add `topic` field to obsessions headline log description.

---

## Files Summary

### Modified

| File | Change |
|------|--------|
| `.claude/agents/news-scout-web.md` | Add `published` field, temporal search grounding, 24h freshness rule |
| `.claude/agents/news-scout-national.md` | Same as above |
| `.claude/agents/news-scout-sports.md` | Same as above |
| `.claude/agents/news-scout-hn.md` | Rename `created_at` → `published` |
| `.claude/agents/news-scout-rss.md` | Rename `pub_date` → `published`, ISO 8601 format |
| `.claude/agents/story-selector.md` | Full rewrite — newsroom editor philosophy, freshness audit, `new_development` field |
| `.claude/agents/article-writer.md` | Full rewrite — add WebFetch/WebSearch tools, self-research workflow |
| `.claude/agents/obsessions-scout.md` | Add semantic topic dedup instruction |
| `.claude/commands/newsletter.md` | Remove Step 3.5, update Step 3 prompt (include time), update Step 4 (pass URLs not briefings) |
| `.claude/commands/obsessions.md` | Update Step 2 dedup format, update Step 8 to write `topic` field |
| `config/obsessions.json` | Broaden Finland guidance |
| `data/obsessions_headline_log.json` | Add `topic` field to all entries |
| `CLAUDE.md` | Reflect pipeline changes |

### Deleted

| File | Reason |
|------|--------|
| `.claude/agents/story-researcher.md` | Merged into article-writer |

### Not modified

| File | Reason |
|------|--------|
| `.claude/agents/glossary-chars.md` | No changes needed |
| `.claude/agents/glossary-words.md` | No changes needed |
| `.claude/agents/translator.md` | Keeping 6 parallel calls (batching causes Haiku instruction-following failures) |
| `.claude/agents/translator-classical.md` | No changes needed |
| `.claude/agents/obsessions-writer.md` | No changes needed |
| `.claude/agents/assembler.md` | No changes needed |
| `.claude/commands/wisdom.md` | No changes needed |
| `.claude/commands/obsessions.md` | Updated (see above) |
| `config/settings.json` | No changes needed |
| `config/interests.json` | No changes needed |
| `config/wisdom.json` | No changes needed |
| `scripts/*.py` | No changes needed |

## Implementation Order

1. **All scout agents** (Changes 1) — add `published` field and temporal grounding. These are independent edits, do them all at once.
2. **story-selector.md** (Change 2) — full rewrite.
3. **article-writer.md + newsletter.md + delete story-researcher.md** (Change 3) — the pipeline restructure. These three must be done together since they're coupled.
4. **Obsessions files** (Change 4) — config, headline log, scout, command.
5. **CLAUDE.md** (Change 5) — update documentation last.

After all changes, run `/newsletter` once to validate the new pipeline end-to-end.

## Breakage Prevention — Required Companion Changes

These are not new features — they are fixes to existing code that will break if the changes above are deployed without them. **All items in this section are mandatory for a working pipeline.**

---

### Breakage Fix 1: Newsletter resume logic (Step 0)

**File:** `.claude/commands/newsletter.md`

**Problem:** Step 0 references `briefings.json` as a checkpoint marker and tries to resume to Step 3.5, which no longer exists after Change 3.

**Fix:** Replace the resume chain (lines 19-23) with:

```
2. If the date matches today: resume from the latest checkpoint
   - If `glossary.json` exists → skip to Step 6
   - If `translations.json` exists but not `glossary.json` → skip to Step 5.5
   - If `articles.json` exists but not `translations.json` → skip to Step 5
   - If `selected.json` exists but not `articles.json` → skip to Step 4
   - If `candidates.json` exists but not `selected.json` → skip to Step 3
```

All references to `briefings.json` and Step 3.5 are removed.

Also: after deploying, delete any stale `data/pipeline/briefings.json` file if it exists from a previous interrupted run, to prevent the old resume logic from activating in a partially-updated state.

---

### Breakage Fix 2: Special Edition command references deleted agent

**File:** `.claude/commands/se.md`

**Problem:** Step 2 dispatches a `story-researcher` agent (line 28) and Step 3 passes its briefing to the `article-writer` (line 33). After Change 3, `story-researcher.md` no longer exists and the article-writer's interface has changed.

**Fix:** Rewrite Steps 2 and 3 of `se.md` to match the new article-writer pattern:

Replace Steps 2 and 3 with a single combined step:

```markdown
## Step 2: Research and write

Dispatch the **article-writer** agent (Opus) with the topic. The article-writer now has WebFetch and WebSearch tools and handles its own research.

- Include only this one story
- Specify the character count target
- Agent prompt: "Write 1 article for a Special Edition insert. Target length: {char_count} characters.\n\nTopic: {topic}\nInstructions: Search the web for the latest developments on this topic (past 24 hours if possible). Fetch the best source you find. Then write the article directly from what you learn.\n\nFollow the instructions in your agent definition. Output a JSON array with 1 article."

**Checkpoint:** Write `data/pipeline/articles.json`.
```

Step numbering shifts: old Step 4 (Translate) becomes Step 3, old Step 5 (Glossary) becomes Step 4, etc.

---

### Breakage Fix 3: Obsessions headline log backfill must be explicit

**File:** `data/obsessions_headline_log.json`

**Problem:** Change 4 adds a `topic` field to the schema. The obsessions command's Step 2 will format dedup context including `topic=...` for each entry. If existing entries lack the field, the output will read `topic=None` or error out, confusing the scout agent.

**Fix:** Backfill all 6 existing entries with `topic` fields. Here are the exact values to write:

```json
{
  "headlines": [
    {
      "date": "2026-03-27",
      "obsession_id": "taiwanese-crate-digging",
      "headline": "林強的聲音世界：用台灣的聲音畫一幅畫",
      "headline_en": "Lim Giong's Insects Awaken: Taiwan's Field-Recording Auteur",
      "topic": "field recording and sound art"
    },
    {
      "date": "2026-03-27",
      "obsession_id": "finland-honeymoon",
      "headline": "煙燻桑拿：芬蘭最古老的溫暖",
      "headline_en": "Inside Kakslauttanen's Smoke Sauna Village",
      "topic": "sauna culture"
    },
    {
      "date": "2026-03-27",
      "obsession_id": "do-312",
      "headline": "David Byrne的「心靈劇場」：你的感官在說謊",
      "headline_en": "David Byrne's Theater of the Mind in Chicago",
      "topic": "immersive theater"
    },
    {
      "date": "2026-03-28",
      "obsession_id": "taiwanese-crate-digging",
      "headline": "鬼島之聲：台灣電子音樂的黑暗面",
      "headline_en": "Ghost Island: Meuko! Meuko!'s Dark Electronic Debut",
      "topic": "dark electronic music"
    },
    {
      "date": "2026-03-28",
      "obsession_id": "finland-honeymoon",
      "headline": "芬蘭的公共三溫暖：下班後的新去處",
      "headline_en": "Finland's Public Saunas: The New Happy Hour",
      "topic": "sauna culture"
    },
    {
      "date": "2026-03-28",
      "obsession_id": "do-312",
      "headline": "花的雨：芝加哥春天花展免費看",
      "headline_en": "Showers of Flowers at Garfield Park Conservatory",
      "topic": "botanical gardens"
    }
  ]
}
```

This must be done as part of Change 4, before the first obsessions pipeline run.

---

### Breakage Fix 4: Obsessions dedup must handle missing `topic` gracefully

**File:** `.claude/commands/obsessions.md`

**Problem:** Even after backfill, future code should be defensive. If a new entry is written without a `topic` field (e.g., due to an interrupted run), Step 2 should not crash.

**Fix:** In the Step 2 dedup formatting instructions, add:

> When formatting recent headlines, use the `topic` field if present. If an entry has no `topic` field, format it as `topic=untagged` and include the headline as usual.

---

## Updated Implementation Order

1. **All scout agents** (Change 1) — ✅ Already deployed.
2. **story-selector.md** (Change 2) — ✅ Already deployed.
3. **article-writer.md** (Change 3, part 1) — ✅ Already deployed.
4. **newsletter.md** (Change 3, part 2 + Breakage Fix 1) — Update Step 0 resume logic, remove Step 3.5, update Step 4 input. **These must be done together in one edit.**
5. **se.md** (Breakage Fix 2) — Rewrite Steps 2-3 to remove story-researcher dependency.
6. **Delete story-researcher.md** (Change 3, part 3) — Only after steps 4 and 5 are complete, since both commands previously referenced it.
7. **Obsessions files** (Change 4 + Breakage Fixes 3-4) — Backfill headline log first, then update config, scout, and command together.
8. **CLAUDE.md** (Change 5) — Update documentation last.

After all changes, run `/newsletter` once to validate the new pipeline end-to-end. Then run `/obsessions` to validate semantic dedup. If both pass, run `/se test topic` to validate the SE path.

---

## Implementation Log (2026-03-31)

### Completed
All 5 changes + all 4 breakage fixes implemented in a single session.

**Change 1 — Scout agents:**
- `news-scout-web.md`: Added `published` field to output schema, temporal grounding instruction, 24h hard freshness rule (replacing "prefer 36 hours").
- `news-scout-national.md`: Same changes as web scout.
- `news-scout-sports.md`: Same changes as web scout.
- `news-scout-hn.md`: Renamed `created_at` → `published` in output schema and extraction instructions. Updated filter from 36h to 24h.
- `news-scout-rss.md`: Renamed `pub_date` → `published` in output schema with ISO 8601 format. Updated filter from 36h to 24h. Added conversion note to extraction instructions.

**Change 2 — Story selector:** Full rewrite with editorial philosophy, freshness audit, `new_development` field, flexible story count (can be <6 if pool is stale).

**Change 3 — Pipeline restructure:**
- `article-writer.md`: Full rewrite — now has WebFetch + WebSearch tools, self-researches from URLs.
- `newsletter.md`: Removed Step 3.5 (story-researcher dispatch). Updated Step 3 to include today's date and time in selector prompt. Updated Step 4 to pass URLs/summaries/new_development directly. Fixed Step 0 resume logic (removed `briefings.json` checkpoint).
- `story-researcher.md`: Deleted.

**Change 4 — Obsessions semantic dedup:**
- `config/obsessions.json`: Broadened Finland guidance to cover full range of Finnish life, not just sauna culture.
- `data/obsessions_headline_log.json`: Backfilled all 6 entries with `topic` fields.
- `obsessions.md`: Updated Step 2 dedup format to include `topic=` labels. Updated Step 8 to write `topic` field. Added graceful fallback for missing `topic` (`topic=untagged`).
- `obsessions-scout.md`: Added semantic topic dedup instruction — "different headline, same topic" still counts as repeat.

**Change 5 — CLAUDE.md:** Updated Story Selection Rules (24h hard rule, running stories welcome). Updated `/newsletter` command description (integrated research). Added `obsessions_headline_log.json` to File Structure with topic field note.

**Breakage fixes:**
- Fix 1 (newsletter resume): ✅ Removed `briefings.json` from checkpoint chain.
- Fix 2 (se.md): ✅ Merged Steps 2-3 into single step using article-writer with WebFetch/WebSearch. Renumbered remaining steps.
- Fix 3 (headline log backfill): ✅ All 6 entries have `topic` fields.
- Fix 4 (missing topic graceful): ✅ Added `topic=untagged` fallback in obsessions.md Step 2.

### Design Decisions / Notes
- None diverged from the plan. Implementation was straightforward.

USER:

---

## Updated Files Summary

### Modified

| File | Change |
|------|--------|
| `.claude/agents/news-scout-web.md` | ✅ Deployed — `published` field, temporal grounding, 24h rule |
| `.claude/agents/news-scout-national.md` | ✅ Deployed — same as above |
| `.claude/agents/news-scout-sports.md` | ✅ Deployed — same as above |
| `.claude/agents/news-scout-hn.md` | ✅ Deployed — `created_at` → `published` |
| `.claude/agents/news-scout-rss.md` | ✅ Deployed — `pub_date` → `published` |
| `.claude/agents/story-selector.md` | ✅ Deployed — full rewrite |
| `.claude/agents/article-writer.md` | ✅ Deployed — full rewrite with WebFetch/WebSearch |
| `.claude/agents/obsessions-scout.md` | Add semantic topic dedup instruction |
| `.claude/commands/newsletter.md` | Remove Step 3.5 + briefings.json refs, update Step 0 resume, update Step 4 |
| `.claude/commands/se.md` | Rewrite Steps 2-3 to use article-writer directly (no story-researcher) |
| `.claude/commands/obsessions.md` | Update Step 2 dedup format with topic, update Step 8 to write topic, add graceful fallback for missing topic |
| `config/obsessions.json` | Broaden Finland guidance |
| `data/obsessions_headline_log.json` | Backfill `topic` field on all 6 entries |
| `CLAUDE.md` | Reflect all pipeline changes |

### Deleted

| File | Reason | Prerequisite |
|------|--------|-------------|
| `.claude/agents/story-researcher.md` | Merged into article-writer | Only after newsletter.md AND se.md are updated |

## Expected Outcomes

- **Staleness:** Eliminated for routine stories. Every candidate carries a verifiable timestamp. The selector performs a freshness audit and will reject undated or stale candidates. Scouts use temporal search queries that bias toward today's news cycle.
- **Repetition:** Running stories (wars, tournaments) are welcome when they have genuine new developments — the selector explicitly checks for this. Obsessions won't repeat topics thanks to semantic dedup.
- **Token cost:** ~40% reduction in newsletter pipeline by eliminating 6 Sonnet researcher calls and the large context transfer to Opus. Total daily calls drop from ~40 to ~28-30.
