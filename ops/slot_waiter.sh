#!/usr/bin/env bash
# The slot waiter's loop (run by .github/workflows/slot-waiter.yml; rewritten 3 Dec 2026).
#
# One waiter is alive at a time. Every TICK_S seconds it refreshes queue/schedule.json and
# state/published.json from main, asks ops/slot_waiter.py what is due, and starts the house
# workflow about 20 seconds after each slot. After WATCH_S seconds it starts a fresh run of this
# workflow and exits, so the chain does not depend on GitHub's schedule, which fires this workflow
# only two or three times a day.
#
# It never posts, never edits the queue and never pushes. The house run decides what is published.
#
# Everything is inside main() so bash has read the whole file before anything runs.
main() {
  set -u
  local repo="${GITHUB_REPOSITORY:?}" me="${GITHUB_RUN_ID:?}" parent="${HANDOVER_FROM:-}"
  local watch_s="${WATCH_S:-19200}"    # 5 h 20 min; the job's timeout is 350 min
  local tick_s="${TICK_S:-120}"        # how often the queue is re-read
  local retry_s="${RETRY_S:-600}"      # an entry that stays overdue is retried this often, not every tick
  local settle_s="${SETTLE_S:-150}"    # least time between two publisher starts
  local recheck_s="${RECHECK_S:-30}"
  local reply_s="${REPLY_S:-1800}"     # while queue/auto_reply.json is on, also start the publisher this often (1 Jan 2027)
  case "$parent" in ''|*[!0-9]*) parent=0 ;; esac

  # Yield to an older waiter that is still running (but not to the one that handed over to us,
  # which is finishing). Checked twice so a run that is just exiting does not count.
  older_alive() {
    gh run list -R "$repo" -w slot-waiter.yml -s in_progress -L 30 --json databaseId \
      -q "[.[].databaseId | select(. < $me and . != $parent)] | length" 2>/dev/null || echo 0
  }
  if [ "$(older_alive)" != "0" ]; then
    sleep "$recheck_s"
    if [ "$(older_alive)" != "0" ]; then
      echo "waiter $me: an older waiter is alive; nothing to do"
      return 0
    fi
  fi
  echo "waiter $me: on watch for $watch_s s (handover from: ${parent})"

  local start=$SECONDS last_at=-100000 last_id="" action a b since last_reply=-100000
  while [ $((SECONDS - start)) -lt "$watch_s" ]; do
    if [ $((SECONDS - last_reply)) -ge "$reply_s" ] && [ $((SECONDS - last_at)) -ge "$settle_s" ] \
       && python ops/auto_reply_on.py 2>/dev/null; then
      if gh workflow run house.yml -R "$repo" --ref main; then echo "waiter: started a run for message replies"; fi
      last_reply=$SECONDS
    fi
    # Only the two data files are refreshed, so the code this run started with stays in place.
    if git fetch -q --depth 1 origin main 2>/dev/null; then
      git checkout -q FETCH_HEAD -- queue/schedule.json state/published.json queue/auto_reply.json 2>/dev/null \
        || echo "waiter: could not refresh the queue files; using the last copy"
    else
      echo "waiter: fetch failed; using the last copy of the queue"
    fi
    action=none; a=""; b=""
    read -r action a b < <(python ops/slot_waiter.py 2>/dev/null) || true
    case "${action:-none}" in
      dispatch-now)
        since=$((SECONDS - last_at))
        if { [ "$a" != "$last_id" ] && [ "$since" -ge "$settle_s" ]; } || [ "$since" -ge "$retry_s" ]; then
          if gh workflow run house.yml -R "$repo" --ref main; then
            echo "waiter: $(date -u +%FT%TZ) started the publisher for $a"
            last_at=$SECONDS; last_id="$a"
          else
            echo "waiter: could not start the publisher for $a; will try again"
          fi
        fi
        sleep 45 ;;
      wait)
        # a = seconds until the slot plus 20
        case "$a" in ''|*[!0-9]*) a=$tick_s ;; esac
        if [ "$a" -lt "$tick_s" ]; then sleep "$a"; else sleep "$tick_s"; fi ;;
      *)
        sleep "$tick_s" ;;
    esac
  done

  if gh workflow run slot-waiter.yml -R "$repo" --ref main -f handover_from="$me"; then
    echo "waiter $me: handed over to a fresh run"
  else
    echo "waiter $me: HANDOVER FAILED; the next scheduled run or nudge push starts a new waiter"
    return 1
  fi
}
main "$@"
