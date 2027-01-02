#!/usr/bin/env bash
# The laptop's lane: one heavy job at a time, short ones only, and nothing that the cloud can do.
#
#   lane.sh --needs WHY [--chain | --small] [--minutes N] [--lead REASON] -- COMMAND...
#     WHY       emulator | kernel | data | install | hardware | signing. Without it the job belongs to a check machine: refused.
#     --chain   the longest chain: before every other job that waits, never into one that runs
#     --small   under 4 cores and 4 GB: does not wait for the heavy job, two at once, and only while the laptop has room
#     --minutes how long at most (15 unless given; more than 15 needs --lead with the lead's reason). Then it is stopped;
#               an install is never stopped half way, it is only reported
#   lane.sh show    who has the lane, who waits
# Ends with the command's own code; 5 = refused, 124 = stopped after its time.
set -uo pipefail
dir=${LANE_DIR:-/tmp/agent-team-lane}
usage() { sed -n '2,12p' "$0" >&2; exit 2; }
refuse() { echo "lane: refused. $*" >&2; exit 5; }
mkdir -p "$dir" || exit 2
if [ "${1:-}" = show ]; then
  for f in "$dir"/job.*; do
    [ -e "$f" ] && kill -0 "${f##*.}" 2>/dev/null && cat "$f"
  done
  exit 0
fi
why='' chain='' small='' minutes=15 lead=''
while [ $# -gt 0 ]; do
  case $1 in
    --needs) why=${2:-}; shift 2 || usage ;;
    --minutes) minutes=${2:-}; shift 2 || usage ;;
    --lead) lead=${2:-}; shift 2 || usage ;;
    --chain) chain=1; shift ;;
    --small) small=1; shift ;;
    --) shift; break ;;
    *) usage ;;
  esac
done
[ $# -gt 0 ] || usage
[ -z "$chain" ] || [ -z "$small" ] || usage
[[ $minutes =~ ^[1-9][0-9]*$ ]] || usage
case $why in
  emulator|kernel|data|install|hardware|signing) ;;
  *) refuse "A build or a test that needs nothing of the laptop runs on a check machine in the cloud (machines.md). If it does need the laptop: --needs WHY" ;;
esac
[ "$minutes" -le 15 ] || [ -n "${lead// /}" ] || refuse "$minutes minutes: split it, or --lead with the lead's reason"

job="$dir/job.$$"
trap 'rm -f "$job"' EXIT
say() { # state, command...
  local state=$1; shift
  echo "$state since $(date +%H:%M) pid $$ ($why, at most $minutes min${chain:+, chain}${small:+, small}): $*" | head -1 | cut -c1-240 > "$job"
}
room() { # load below $1 and at least $2 GB free
  local load free
  load=${LANE_LOAD:-$(cut -d. -f1 /proc/loadavg)}
  free=${LANE_FREE:-$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)}
  [ "$load" -lt "$1" ] && [ "$free" -ge "$2" ]
}
pause=${LANE_EVERY:-3}
say waits "$@"
if [ -n "$small" ]; then
  exec 7>"$dir/small1" 6>"$dir/small2"
  until flock -n 7 || flock -n 6; do sleep "$pause"; done
  until room "${LANE_CORES:-$(nproc)}" 10; do sleep "$pause"; done
else
  exec 9>"$dir/heavy"
  if [ -n "$chain" ]; then
    exec 8>"$dir/chain"
    flock -s 8; flock 9; exec 8>&-
  else
    # a waiting job of the chain holds `chain` shared; then this one gives the lane back and steps behind it
    while :; do
      flock 9
      flock -n -x "$dir/chain" true && break
      flock -u 9; sleep "$pause"
    done
  fi
  until room "${LANE_HEAVY:-12}" 12; do sleep "$pause"; done
fi
say runs "$@"
# The locks stay with this shell: a daemon the command leaves behind must not keep the lane.
began=$SECONDS
if [ "$why" = install ]; then
  nice -n 5 "$@" 6>&- 7>&- 8>&- 9>&-; rc=$?
  [ $((SECONDS - began)) -le $((minutes * 60)) ] || echo "lane: took longer than $minutes minutes" >&2
else
  timeout --kill-after=20 "${LANE_SECONDS:-$((minutes * 60))}" nice -n 5 "$@" 6>&- 7>&- 8>&- 9>&-; rc=$?
  [ "$rc" != 124 ] || echo "lane: stopped after its $minutes minutes; split it or run it in the cloud" >&2
fi
exit "$rc"
