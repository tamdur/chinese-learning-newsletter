#!/usr/bin/env bash
# Daily 今日讀報 pipeline on agentbox: newsletter -> wisdom -> obsessions.
# Replaces the cloud routine, whose MCP push
# retypes files and has corrupted Chinese characters; here git pushes bytes.
#
# Cron fires hourly (agentbox runs UTC); the script proceeds only at RUN_HOUR in
# America/Detroit, once per day, under a lock. Usage:
#   run_daily.sh --scheduled     # from cron
#   run_daily.sh --now           # run immediately (manual)
#   run_daily.sh --dry-run       # show what would run
#   DUBAO_FORCE=newsletter run_daily.sh --now   # also re-run a page already dated today
set -uo pipefail
# cron's PATH lacks ~/.local/bin, where `claude` lives
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
# commits need an author; don't depend on the clone's git config
export GIT_AUTHOR_NAME=Claude GIT_AUTHOR_EMAIL=noreply@anthropic.com
export GIT_COMMITTER_NAME=Claude GIT_COMMITTER_EMAIL=noreply@anthropic.com
# The run pulls main, which may rewrite this very file mid-run. Wrapping the body
# in { ...; exit; } makes bash read the whole script before executing any of it.
{
REPO="${DUBAO_REPO:-$HOME/work/dubao}"
BRANCH="${DUBAO_BRANCH:-main}"
RUN_HOUR="${DUBAO_RUN_HOUR:-5}"
RETRY_HOURS="${DUBAO_RETRY_HOURS:-3}"   # failed runs retry hourly this many times
STATE="$HOME/.local/state/dubao"
LOG="$STATE/daily-$(TZ=America/Detroit date +%F).log"
mkdir -p "$STATE"
exec 8>"$STATE/daily.lock"
flock -n 8 || { echo "already running"; exit 0; }

today=$(TZ=America/Detroit date +%F)
hour=$(TZ=America/Detroit date +%-H)
mode="${1:---scheduled}"
if [[ "$mode" == "--scheduled" ]]; then
  (( hour >= RUN_HOUR && hour <= RUN_HOUR + RETRY_HOURS )) || exit 0
  [[ "$(cat "$STATE/last_run" 2>/dev/null)" == "$today" ]] && exit 0
fi

status() {  # status.json is shown by the server at /health
  python3 - "$STATE/status.json" "$@" <<'PY'
import json, sys, datetime
path, *kv = sys.argv[1:]
try: d = json.load(open(path))
except Exception: d = {}
for pair in kv:
    k, v = pair.split("=", 1); d[k] = v
d["updated"] = datetime.datetime.now().isoformat(timespec="seconds")
json.dump(d, open(path, "w"), indent=1)
PY
}

cd "$REPO"
if [[ "$mode" == "--dry-run" ]]; then
  echo "would run /go for $today in $REPO (branch $(git branch --show-current)), log $LOG"; exit 0
fi

status "last_start=$today" "state=running"
step() {  # run one step, log it, stop the run on failure
  echo "--- $1" >>"$LOG"
  shift
  "$@" >>"$LOG" 2>&1 || { echo "FAILED (rc=$?): $*" >>"$LOG"; return 1; }
}
page_date() { grep -o '<title>[^<]*' "$1" 2>/dev/null | grep -o '[0-9]\{4\}-[0-9]\{2\}-[0-9]\{2\}' | head -1; }

echo "=== $today $(date -Is) ===" >>"$LOG"
rc=0
step checkout git checkout -q "$BRANCH" &&
step pull git pull -q --rebase origin "$BRANCH" &&
step moe-index python3 scripts/build_moe_index.py || rc=1

# Network steps happen HERE, outside Claude: on agentbox, Claude's shell runs in
# a sandbox with no network. The pipelines detect data/prefetch/runner.json
# (runner mode), read the prefetched candidates, and commit without pushing.
mkdir -p data/prefetch
rm -f data/prefetch/*.json
step feeds python3 scripts/fetch_feeds.py --out data/prefetch/candidates_feeds.json || true
step hn python3 scripts/fetch_hn.py --out data/prefetch/candidates_hn.json || true
printf '{"date": "%s", "branch": "%s"}\n' "$today" "$BRANCH" >data/prefetch/runner.json
# Words Ted flagged as hard (server/study.py) -> the writer weaves them in.
step flags python3 server/study.py export data/prefetch/flags.json || true

push() {  # publish local commits; verify origin matches byte-for-byte
  # a pipeline that built pages but didn't commit them must fail, not "push nothing"
  [[ -z "$(git status --porcelain docs/)" ]] || { echo "uncommitted changes in docs/:"; git status --short docs/ | head; return 1; }
  git pull -q --rebase origin "$BRANCH" &&   # origin may have moved during the run
  git push -q origin "HEAD:$BRANCH" &&
  git fetch -q origin "$BRANCH" &&
  [[ -z "$(git diff "origin/$BRANCH"..HEAD --name-only)" ]]
}

# Run each pipeline whose page isn't dated today yet (same order as /go). On a
# retry this re-runs only what failed, so a good newsletter isn't re-issued.
TOOLS="Read,Write,Edit,Glob,Grep,Agent,Task,WebSearch,WebFetch,Bash(python3:*),Bash(git add:*),Bash(git commit:*),Bash(git status:*),Bash(git diff:*),Bash(git log:*),Bash(git rev-parse:*),Bash(ls:*),Bash(mkdir:*),Bash(rm -f data/pipeline/:*),Bash(date:*),Bash(cat:*),Bash(wc:*)"
if [[ $rc -eq 0 ]]; then
  for pair in "docs/index.html:/newsletter" "docs/wisdom.html:/wisdom" "docs/obsessions.html:/obsessions"; do
    page="${pair%%:*}"; cmd="${pair##*:}"
    [[ "$(page_date "$page")" == "$today" && ",${DUBAO_FORCE:-}," != *",${cmd#/},"* ]] && continue
    step "$cmd" claude -p "$cmd" --model opus --permission-mode acceptEdits --allowedTools "$TOOLS" || rc=1
    step "push after $cmd" push || rc=1        # publish each page as soon as it's done
    [[ "$cmd" == "/newsletter" && "$(page_date "$page")" == "$today" ]] &&
      step seen python3 server/study.py seen docs/index.html
  done
fi
rm -f data/prefetch/runner.json

# Success means all three pages carry today's date — not just an exit code.
missing=""
for f in docs/index.html docs/wisdom.html docs/obsessions.html; do
  [[ "$(page_date "$f")" == "$today" ]] || missing="$missing $(basename "$f")"
done
if [[ $rc -eq 0 && -z "$missing" ]]; then
  echo "$today" >"$STATE/last_run"
  status "state=ok" "last_ok=$today" "latest_issue=$today" "missing="
else
  status "state=failed" "last_failure=$today" "missing=${missing:-none (step failed)}" \
         "log=$LOG"
  rc=1
fi
exit $rc
}
