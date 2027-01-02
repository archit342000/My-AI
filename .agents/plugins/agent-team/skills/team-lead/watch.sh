#!/usr/bin/env bash
# Waits for a hand-over in a branch or its pull request, then ends. Observe the exit explicitly unless the host provides a verified wake.
#
#   watch.sh mark CHECKOUT BRANCH                  prints how things stand now; run it BEFORE the message goes out
#   watch.sh wait CHECKOUT BRANCH MARK [MINUTES]   ends with one line (maximum 10 minutes):
#     CHANGED ...  something new, immediately by default     (exit 0)
#     QUIET ...    nothing pushed or written in that time: ask, it may have unpushed work (exit 3)
#     BLIND ...    GitHub could not be read five times running        (exit 4)
#   Every line ends with the mark for the next wait. Reads only, changes nothing.
set -uo pipefail
every=${WATCH_EVERY:-30} settle=${WATCH_SETTLE:-0}
usage() { sed -n '2,11p' "$0" >&2; exit 2; }
[ $# -ge 3 ] || usage
what=$1 dir=$2 branch=$3
git -C "$dir" rev-parse --git-dir >/dev/null || exit 2
# owner/repo from the address itself: behind a cloud session's proxy gh does not recognise the remote
slug=$(git -C "$dir" remote get-url origin 2>/dev/null | sed -E 's#/+$##; s#\.git$##; s#^.*[/:]([^/:]+/[^/:]+)$#\1#')

# head of the branch + a sum over the pull request (text, state, comments, reviews); fails when either cannot be read
mark() {
  local head pr=none budget=60
  if [[ $what == wait ]]; then
    (( end > SECONDS )) || return 1
    (( end - SECONDS < budget )) && budget=$((end - SECONDS))
  fi
  head=$(GIT_TERMINAL_PROMPT=0 timeout "$budget" git -C "$dir" ls-remote origin "refs/heads/$branch" 2>/dev/null) || return 1
  head=${head%%[[:space:]]*}
  if [ -z "${WATCH_NO_PR:-}" ] && command -v gh >/dev/null; then
    if [[ $what == wait ]]; then
      (( end > SECONDS )) || return 1
      (( end - SECONDS < budget )) && budget=$((end - SECONDS))
    fi
    # REST, not `gh pr list`: cloud sessions may not use GraphQL. updated_at moves with every comment and review.
    pr=$(timeout "$budget" gh api --method GET "repos/$slug/pulls" -f state=all -f per_page=5 -f head="${slug%%/*}:$branch" \
      --jq '.[] | [.number, .title, .body, .state, .draft, .merged_at, .updated_at]' 2>/dev/null) || return 1
    pr=$(printf %s "$pr" | cksum | cut -d' ' -f1)
  fi
  echo "${head:-none}/$pr"
}

case $what in
mark) mark || { echo "cannot read GitHub" >&2; exit 4; } ;;
wait)
  [ $# -ge 4 ] || usage
  [[ $4 == */* ]] || usage
  old=$4 last=$4 since=$SECONDS failed=0
  duration=${WATCH_SECONDS:-$((${5:-10} * 60))}
  (( duration > 600 )) && duration=600
  end=$((SECONDS + duration))
  while :; do
    if now=$(mark); then
      failed=0
      [ "$now" = "$last" ] || { last=$now since=$SECONDS; }
      if [ "$last" != "$old" ] && [ $((SECONDS - since)) -ge "$settle" ]; then
        echo "CHANGED $branch, next mark: $last"; exit 0
      fi
    else
      failed=$((failed + 1))
      [ $failed -lt 5 ] || { echo "BLIND $branch, GitHub cannot be read, next mark: $old"; exit 4; }
    fi
    if [ $SECONDS -ge $end ]; then
      # still being pushed to at the end of the time: that is news too
      [ "$last" = "$old" ] || { echo "CHANGED $branch, still moving, next mark: $last"; exit 0; }
      echo "QUIET $branch, nothing pushed or written: ask its owner, do not assume it stopped, next mark: $old"; exit 3
    fi
    sleep "$(awk -v s="$every" -v remaining="$((end - SECONDS))" 'BEGIN {print s < remaining ? s : remaining}')"
  done ;;
*) usage ;;
esac
