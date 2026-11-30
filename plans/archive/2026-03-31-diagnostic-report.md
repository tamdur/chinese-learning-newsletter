# 今日讀報 — Diagnostic Report

**Date:** 2026-03-31
**Scope:** Repetition, staleness, and token cost — root causes and proposed interventions

---

## 1. Diagnosis

### 1A. Repetition — Root Causes

**Newsletter:** The story-selector reads 3–5 recent archives and avoids exact headline repeats. But it has no concept of *topic fatigue*. Michigan basketball appeared in 14 of 15 issues because the selector's only constraint is "no repeats unless substantive update" — and every game day counts as a substantive update. Iran/oil appeared in 10 issues for the same reason. The dedup mechanism blocks identical stories but actively permits — even encourages — incremental updates to running stories.

This is a *structural* problem: the selector sees each day's candidates in isolation, with only a headline-level blocklist from recent archives. It has no summary of *what themes have been covered this week* or *how many column-inches a topic has already consumed*.

**Obsessions:** The dedup log (`obsessions_headline_log.json`) only stores headlines. "Kakslauttanen smoke saunas" and "Finnish public saunas" are different headlines about overlapping subjects. The scout is told to "avoid repeats" but has no semantic understanding of what it already covered — it sees strings, not concepts. The Finland obsession guidance ("Finnish spa culture is a particular source of excitement") actively steers the scout toward sauna content repeatedly.

**Structural gap:** Neither pipeline has a *topic ledger* — a running log of themes/angles covered, not just headlines.

### 1B. Staleness — Root Causes

The web scouts have no explicit freshness enforcement. They rely on an assumption that `WebSearch` defaults to recent results. In practice:

- The scouts' search queries are *thematic* ("Transformative AI model releases"), not *temporal* ("AI news today March 31 2026"). WebSearch may return high-relevance results from a week ago alongside today's news.
- The story-researcher then fetches the full article, but has no instruction to verify or surface the publication date.
- The article-writer receives English briefings with no date metadata — it has no way to know whether a story is 4 hours or 4 days old.
- The selector's "strong preference for stories from the past 36 hours" is advisory language to an LLM, not a hard filter. With no dates in the candidate metadata, it can't enforce this even if it wanted to.

**Missing data:** Candidates lack a `published_date` field. Without it, freshness is unverifiable at every downstream step.

### 1C. Token Cost — Root Causes

Estimated **35–45 LLM calls per daily `/go` run** across three pipelines. Breaking down the newsletter alone (the most expensive):

| Step | Agents | Model | Est. tokens (in+out) |
|------|--------|-------|---------------------|
| 5 scouts | 5 | 2 Haiku, 3 Sonnet | ~15K in, ~5K out |
| story-selector | 1 | **Opus** | ~8K in, ~2K out |
| 6 researchers | 6 | Sonnet | ~30K in, ~12K out |
| article-writer | 1 | **Opus** | ~12K in, ~4K out |
| 6 translators | 6 | Haiku | ~6K in, ~3K out |
| glossary-chars | 0–2 | Sonnet | ~4K in, ~2K out |
| glossary-words | 2 | Sonnet | ~6K in, ~3K out |
| assembler | 1 | Sonnet | ~8K in, ~2K out |
| **Newsletter total** | **~24** | | **~90K in, ~33K out** |

Add obsessions (~12 calls) and wisdom (~5 calls) and you're at ~40 calls, ~150K+ tokens per day.

The three costliest design choices:

1. **6 parallel story-researchers (Sonnet):** Each fetches a full article via WebFetch, then writes a 200–400 word briefing. This is the single biggest token consumer — ~42K tokens for material that gets compressed into ~900 characters of Chinese.

2. **Opus for article-writing:** The article-writer receives ~12K tokens of research briefings and outputs ~6 articles of ~150 characters each. The input:output ratio is roughly 13:1. Most of the Opus budget is spent *reading* research, not *writing*.

3. **Glossary pipeline is heavy but justified:** The CEDICT pre-match handles 85–95% of characters, keeping agent calls low. This is already well-optimized.

**The core inefficiency:** The pipeline treats research and writing as separate stages with different models, requiring large context transfers. The 6 researchers produce ~2,400 words of English briefings → the Opus writer reads all of it → produces ~900 characters of Chinese. The research step is doing work that the writer largely discards.

---

## 2. Proposed Interventions

### Intervention A: Topic Ledger (addresses repetition)

**What:** Maintain a `data/topic_ledger.json` that logs, for each issue, not just headlines but a short semantic summary of each story's *topic* and *angle*. Example:

```json
{
  "entries": [
    {
      "date": "2026-03-28",
      "article_id": 5,
      "topic": "Michigan basketball",
      "angle": "Elite Eight victory over Alabama",
      "headline": "密西根大勝阿拉巴馬，挺進精英八強"
    }
  ]
}
```

**How it changes the pipeline:** The story-selector receives the last 7 days of ledger entries as context (not raw HTML archives). Its prompt changes from "no repeats unless substantive update" to:

> *"Here is the topic ledger from the past 7 days. Avoid covering any topic that has appeared 3+ times this week unless today's story represents a genuinely different angle. For running stories (e.g., a tournament bracket, an evolving geopolitical crisis), consolidate into a single weekly update rather than incremental daily coverage. The paper should feel like opening The Economist — each issue covers different ground."*

For obsessions, the same principle applies: the obsessions ledger stores topic + angle, and the scout prompt says "do not return a story on an angle already covered in the past 10 entries."

**Cost:** Near-zero. It's a JSON file and a prompt change.

**Impact:** Directly breaks the Michigan-14-of-15 and Kakslauttanen-twice patterns by giving the selector *semantic* dedup, not just string dedup.

### Intervention B: Publish Dates in the Candidate Pipeline (addresses staleness)

**What:** Require every scout to include a `published_date` (or `published_approx`) field in their candidate output. Modify search queries to include today's date for temporal grounding. Modify scouts' instructions:

> *"For each candidate, include a `published_date` field (ISO format). If the exact date isn't clear, estimate based on context ('2026-03-31', '2026-03-30', 'unknown'). Prefer stories from the past 24 hours. Stories older than 48 hours should only be included if they are genuinely significant and unlikely to have been covered already."*

Then add a **hard filter in the story-selector**: stories with `published_date` older than 48 hours require an explicit rationale in the selection output. Stories with `published_date: "unknown"` are deprioritized.

**Cost:** Near-zero. Prompt changes only.

**Impact:** Creates an auditable freshness trail. The selector can now *see* dates, not just guess. The article-writer can reference "today" or "yesterday" with confidence.

### Intervention C: Merge Research + Writing into a Single Opus Call (addresses token cost)

**What:** Eliminate the 6 story-researcher agents entirely. Instead, give the article-writer agent direct access to `WebFetch` and `WebSearch`. The new flow:

```
Scouts (5 parallel) → Selector (1 Opus) → Writer-Researcher (1 Opus, with web tools) → Translators → Glossary → Assemble
```

The writer-researcher receives the 6 selected stories (title, URL, summary) and for each one:
1. Fetches the source (or searches for alternatives if blocked)
2. Reads the material
3. Writes the Chinese article directly

This eliminates:
- 6 Sonnet researcher calls (~42K tokens)
- The massive context transfer from researchers → writer (~12K tokens of input to Opus)

**Tradeoff:** The Opus call gets longer (it now does web fetching itself), but a single Opus call that reads 6 articles and writes 6 short pieces is cheaper than 6 Sonnet calls + 1 Opus call that re-reads all their output. Opus processes the source material once instead of Sonnet summarizing and Opus re-reading.

**Estimated savings:** ~40% of newsletter token cost. Removes ~42K tokens of Sonnet I/O and ~8K tokens of redundant Opus input.

**Risk:** Opus doing web fetching is slower (sequential, not parallel). Mitigation: the articles are only 150 characters each — the writer doesn't need a 400-word briefing, it needs the key facts. A direct read of the source is more efficient than a summarize-then-read-summary chain.

### Intervention D: Reduce Translator Calls (addresses token cost)

**What:** Batch all 6 translations into a single Haiku call instead of 6 parallel calls. The total Chinese text is ~900 characters — trivially small for one call. The parallelism saves maybe 2 seconds of wall time but costs 6x the per-call overhead.

Similarly for obsessions: batch 3 translations into 1 call.

**Estimated savings:** ~15% of translator token cost (mostly from reduced per-call overhead and prompt repetition).

### Intervention E: Obsessions Guidance Rewrite (addresses obsession repetition specifically)

**What:** The Finland obsession guidance currently says "Finnish spa culture is a particular source of excitement." This is a magnet for sauna content. Rewrite to emphasize variety:

> *"Planning a March 2027 honeymoon in Finland. Interested in the full range of Finnish culture: design, food, nature, architecture, seasonal activities, regional character, cultural norms, hidden gems. Spa/sauna culture is one interest among many — do not default to it."*

The Chicago obsession guidance is already well-scoped. The Taiwanese music one is also fine (each album is naturally different).

**Cost:** A config edit.

### Intervention F: Tighten Search Queries with Temporal Anchoring (addresses staleness)

**What:** Change scout prompts to include explicit temporal queries. Instead of:

> *"Run 4-6 web searches"* (current)

Use:

> *"Run 4-6 web searches. Include today's date ({date}) or 'today' / 'this week' in at least half your queries to bias toward breaking news. Example: 'AI model release March 31 2026' rather than 'transformative AI model releases'."*

This is a small prompt change that meaningfully shifts WebSearch results toward fresh content.

---

## 3. Priority Ranking

| # | Intervention | Effort | Impact on Repetition | Impact on Staleness | Impact on Cost |
|---|-------------|--------|---------------------|--------------------|--------------:|
| 1 | A: Topic Ledger | Low | **High** | — | — |
| 2 | B: Publish Dates | Low | Medium | **High** | — |
| 3 | C: Merge Research+Writing | Medium | — | — | **High (~40%)** |
| 4 | F: Temporal Search Queries | Low | — | **Medium** | — |
| 5 | E: Obsessions Guidance | Trivial | **Medium** | — | — |
| 6 | D: Batch Translators | Low | — | — | Medium (~15%) |

**Recommended implementation order:** A → B → E → F → C → D

A, B, E, and F are prompt/config changes that can be done in an hour. C is a structural pipeline change that requires rewriting the article-writer agent and the newsletter command. D is a minor optimization.

---

## 4. What I Would NOT Do

- **Add a "do not mention Kakslauttanen" blocklist.** This is whack-a-mole. The topic ledger (Intervention A) solves the class of problem, not the instance.
- **Switch models to save cost.** The model assignments are already sensible (Haiku for cheap tasks, Sonnet for research, Opus for editorial judgment). The cost problem is architectural, not model-choice.
- **Add more scouts.** The candidate pool is already rich enough. The problem isn't insufficient sourcing — it's insufficient *filtering* for freshness and variety.
- **Make articles longer to "get more value" from Opus.** The 150-character target is well-calibrated for grade 4 reading. Inflating it would hurt the reading experience.
