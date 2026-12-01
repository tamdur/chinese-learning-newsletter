# Study-app features on agentbox (Ted, 2026-11-30)

Decisions (Ted): pinyin with tone marks in the popup; flagged words come back
BOTH in articles + a daily review block AND on a flashcards page with spaced
repetition; comprehension questions in Chinese, answered in characters (pinyin
keyboard), feedback from Claude on agentbox. Paragraph audio dropped.

## Tasks
- [x] Pinyin display (pron.zhuyin_to_pinyin; readings words carry "p")
- [x] Word audio: MOE syllable recordings + click fix
- [x] Word audio: natural word recordings (build_word_audio.py) + neutral harvest; listening re-check (Ted: 20/20, 0 words off)
- [x] Study store + API on the server (flags, reviews, answers; JSON file, atomic writes, same-origin check)
- [x] ⚑ Flag button in the popup
- [x] Flashcards page /review.html (spaced repetition: again/hard/good/easy)
- [x] Comprehension: writer emits 1–2 questions per article; questions annotated like text;
      answer box; POST /api/answer -> `claude -p` (Sonnet, no tools) -> feedback shown + stored
- [x] Pipeline: runner exports flags to data/prefetch/flags.json; writer weaves flagged
      words in; newsletter ends with a 複習 block (3–5 flagged words in new sentences)
- [x] Switchover 2026-11-30: merged (squashed), agentbox on main + cron, supervised first run
      (newsletter + obsessions second issues pushed; wisdom tested in a throwaway clone)
- [x] Ted disabled cloud routine "Generate chinese newsletter" (trig_011BAkNpykDtCTNtvEHeewNa), 2026-11-30; agentbox is the only publisher (5am ET)
- [ ] Sports feeds: ESPN/CBS/Tribune block the Hetzner IP — editor relies on web search + BBC/MLive/Cubs
- [ ] Lifelist brief: read newsletter + obsessions.json locally (Ted's OK) before repo goes private

## Notes
- State lives on agentbox only: ~/.local/state/dubao/study.json (not in git).
- Server is tailnet-only; POSTs also require Origin == the app's own host (CSRF guard).
