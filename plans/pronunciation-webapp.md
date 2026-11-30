# Context-correct Taiwan pronunciation + audio, served from agentbox

Status: design, 2026-11-30. Decisions (Ted, 2026-11-30): move the site to a
private web app on agentbox (tailnet only); Azure Speech for audio; our own
popup on desktop and mobile (Zhongwen compatibility no longer a constraint).

## Problem (measured)
- The glossary is one reading per string per page (`docs/glossary/*.json`,
  longest-match lookup in `templates/_shared.js`). A character with two
  readings on one page can only show one. ~9% of taps land on a polyphone that
  falls back to a single-character entry. Real errors found: 地 ㄉㄧˋ in
  「仔細地聽」, 長 ㄓㄤˇ in「很長的路」, 老闆 ㄅㄢˋ, 面子 ㄗˋ, 球迷 ㄇㄧˇ.
- Readings mix standards: in a 241-instance sample of Taiwan≠mainland
  characters, 67% showed the mainland reading (星期 ㄑㄧ 42× vs ㄑㄧˊ 48×).
  Cause: CEDICT is mainland-standard and `build_dictionary.py` keeps only the
  first reading of each key (重點 → ㄔㄨㄥˊ).
- Desktop never sees the site's readings (popup gated to coarse pointers).

## Design

### 1. Readings are per character occurrence, not per string
A new pipeline step, **reading annotator**, runs after the writer (and on
wisdom/obsessions content). For each content block it returns the block's
characters segmented into words, each character with its zhuyin *in context*:

```json
{"block": "a1-body-0", "tokens": [
  {"w": "仔細", "z": ["ㄗˇ", "ㄒㄧˋ"], "g": "carefully"},
  {"w": "地",   "z": ["˙ㄉㄜ"],        "g": "(adverb marker)"},
  {"w": "聽",   "z": ["ㄊㄧㄥ"],        "g": "to listen"}]}
```

- **Authority:** the MOE 國語辭典 (Taiwan standard), not CEDICT. A local
  index built from the open MOE data gives, for each word and character, the
  set of standard readings. Dictionary-unique readings are filled in
  deterministically; the model only chooses where MOE allows more than one,
  or for words MOE lacks (names, new terms).
- **Validator (deterministic, hard-fails):** tokens must reproduce the block's
  characters exactly, in order; every character's zhuyin must be well-formed
  bopomofo; every reading must be one MOE allows for that character (or the
  word's MOE entry), unless the token is flagged `name`/`loan` (e.g. Vox,
  transliterations), which are checked only for well-formedness. Failures go
  back to the annotator once, then fall back to the MOE primary reading and are
  logged.
- **Citation tones** are stored (一 ㄧ, 不 ㄅㄨˋ); sandhi is a display/audio
  concern, not data. Neutral tone written ˙ prefix.

### 2. Pages carry the readings
`assemble.py` writes per-page `readings/<page>.json` (words table: text,
zhuyin, gloss, audio id) and stamps each `<span class="c">` with
`data-w="<word index>"`. Pages without readings (old archives) keep the legacy
glossary lookup, so nothing breaks.

### 3. Our own popup, desktop and mobile
Hover (desktop, short delay) or tap (mobile) on a character highlights its
whole word and shows: the word, zhuyin per character, the gloss, and ▶ (word
audio). A ▶ per paragraph plays the sentence/paragraph. No Zhongwen needed.

### 4. Audio (Azure Speech, zh-TW neural voice) — generated on agentbox
- For every word in a page: SSML with `<phoneme alphabet="sapi" ph="...">`
  carrying our zhuyin, so the voice says exactly the reading the popup shows.
- For every paragraph: SSML of the paragraph with phoneme tags only on
  polyphones, so prosody stays natural.
- Content-addressed cache: `audio/<sha1(voice|text|zhuyin)>.mp3`. A word heard
  once is never synthesized again (most daily words repeat).
- Budget: ~6K characters/day ≈ 180K/month vs a 500K/month free tier (to be
  verified: whether SSML markup counts toward billed characters).
- First task once the key exists: verify the zh-TW `sapi` phoneme format
  (neutral tone ˙ placement, tone marks) against ~20 gold items by ear and by
  re-recognition (Azure speech-to-text on the clip).

### 5. Hosting on agentbox
- The repo stays the source of truth; the daily cloud routine keeps generating
  and pushing (unchanged). agentbox pulls `origin/main` every 15 minutes
  (cron), runs the audio generator for new pages, and serves `docs/` + `audio/`
  with a small Python server on 127.0.0.1, exposed by `tailscale serve` at
  `https://agentbox.tail946ee6.ts.net/dubao/` (path-mounted so other web apps
  can share the box). Server started by `@reboot` cron (no root needed).
- The Azure key lives only on agentbox (`~/.config/dubao/azure.env`, mode 600),
  never in the repo.
- GitHub Pages is retired only after the agentbox site has worked for a week
  (Ted's call); the repo can then go private.

## Done-check
1. **Gold set** (built independently by the Fable collaborator from real
   issues, Taiwan MOE readings, oversampling polyphones/neutral tones/
   Taiwan-vs-mainland): annotator accuracy per character ≥ 98% overall and
   ≥ 95% on the polyphone subset, vs today's glossary measured on the same set.
2. **Validator** rejects a planted wrong reading (地 ㄉㄧˋ in 仔細地) and a
   mainland reading (星期 ㄑㄧ).
3. **Audio:** for 20 gold items, Azure speech-to-text on the generated clip
   returns the target word; spot-check by ear by Ted.
4. **Served:** the page loads on Ted's iPhone over the tailnet; hover/tap
   popups show context readings; ▶ plays.
