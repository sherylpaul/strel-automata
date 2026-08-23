#!/usr/bin/env bash
# Rerun the shards of the last run_paper_experiments.sh pass that produced no
# usable output.
#
# A shard records its command on the first line of its stage.log and appends the
# run's output below it, so the log identifies both what went wrong and the
# command that reproduces it. A shard needs rerunning when its log holds a
# traceback (it ran and crashed) or holds nothing but the command (it was queued
# and never ran, or died without a Python-level error -- an argparse exit, an
# OOM kill, an interrupted pass). Nothing is hardcoded: whatever is broken now is
# what runs.
#
#   ./rerun_crashed.sh          rerun the broken shards
#   ./rerun_crashed.sh -n       list them and exit
#   JOBS=4 ./rerun_crashed.sh   rerun with 4 in parallel
#
# Merged outputs are not rebuilt; run ./run_paper_postprocess.sh afterwards.
set -euo pipefail

OUT=${OUT:-results/paper}
RAW="$OUT/raw"
JOBS=${JOBS:-$(($(nproc) / 2))}

export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

# Re-executed for each shard by the xargs below.
if [ "${1:-}" = "--one" ]; then
  log=$2
  cmd=$(sed -n '1s/^cmd: //p' "$log")
  printf 'cmd: %s\n\n' "$cmd" >"$log"
  if bash -c "$cmd" >>"$log" 2>&1; then
    echo "ok   ${log%/stage.log}"
  else
    echo "FAIL ${log%/stage.log}"
  fi
  exit 0
fi

[ -d "$RAW" ] || { echo "error: no such shard directory: $RAW" >&2; exit 1; }

# Only shard logs, so the merged families' own stage.logs are never touched.
broken=()
while IFS= read -r log; do
  [ -n "$(sed -n '1s/^cmd: //p' "$log")" ] || continue
  if grep -q Traceback "$log" || [ "$(wc -l <"$log")" -le 2 ]; then
    broken+=("$log")
  fi
done < <(find "$RAW" -name stage.log | sort)

if [ "${#broken[@]}" -eq 0 ]; then
  echo "no broken shards under $RAW"
  exit 0
fi

echo "broken shards: ${#broken[@]}"
for log in "${broken[@]}"; do
  if grep -q Traceback "$log"; then
    printf '  crashed   %s\n' "${log%/stage.log}"
  else
    printf '  no output %s\n' "${log%/stage.log}"
  fi
done

[ "${1:-}" = "-n" ] && exit 0

echo "rerunning with JOBS=$JOBS"
printf '%s\0' "${broken[@]}" |
  xargs -0 -P "$JOBS" -I{} bash "$0" --one {}

remaining=0
for log in "${broken[@]}"; do
  if grep -q Traceback "$log" || [ "$(wc -l <"$log")" -le 2 ]; then
    remaining=$((remaining + 1))
  fi
done
echo
echo "still broken: $remaining"
if [ "$remaining" -eq 0 ]; then
  echo "next: ./run_paper_postprocess.sh to rebuild the merged families"
else
  exit 1
fi
