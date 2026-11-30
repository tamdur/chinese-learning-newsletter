# Retired: cloud routine "Generate chinese newsletter" (2026-03-26 → 2026-11-30)

Replaced by the agentbox runner (`server/run_daily.sh`) on 2026-11-30. Ted
disables the routine himself on claude.ai (scheduled tasks).

- Trigger id: `trig_011BAkNpykDtCTNtvEHeewNa`
- Schedule: `CRON_TZ=America/Detroit 0 3 * * *` (03:00 Detroit); model `claude-sonnet-5`
- Repo: tamdur/chinese-learning-newsletter, session branch `claude/*`
- Prompt (verbatim):

> Run the "/go" command operation fully such that a newsletter is generated exactly as would occur if I was in the cli myself and typed "/go".
>
> CRITICAL PUBLISH REQUIREMENT: The live site is served by GitHub Pages from the `main` branch. This run is ONLY successful once today's three commits (newsletter, wisdom, obsessions) are on `origin/main`. If this cloud session is checked out on any working branch other than main (e.g. `claude/vibrant-archimedes-*`), do NOT leave the commits stranded there — after `/go` finishes, publish them with `git push origin HEAD:main`, then verify with `git log --oneline -1 origin/main` that origin/main shows today's date. Push directly to main; do not open a PR and stop. If the push to main is rejected, report the exact error rather than declaring success.

Why retired: the cloud sandbox published through MCP `push_files`, which
retypes file contents and corrupted Chinese characters; content got stranded on
`claude/*` branches (6 missed days); runs could not reach the study state or
audio library. agentbox pushes bytes with git and serves the web app.

To restore temporarily (e.g. agentbox down for days): re-enable the routine.
The pipelines still work outside runner mode (web-search scouts, MCP push only
as a last resort). Don't run both: whichever pushes first wins the day, and the
other skips or re-issues as `-2`.
