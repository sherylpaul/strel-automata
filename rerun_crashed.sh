#!/usr/bin/env bash
# Rerun only the shards that crashed in the last run_paper_experiments.sh pass.
#
# A shard records its command on the first line of its stage.log and appends the
# run's output below it, so a stage.log containing a traceback identifies both a
# failure and the command that reproduces it. Nothing is hardcoded: whatever
# crashed last time is what runs.
#
#   ./rerun_crashed.sh          rerun the crashed shards
#   ./rerun_crashed.sh -n       list them and exit
#   JOBS=4 ./rerun_crashed.sh   rerun with 4 in parallel
#
# Merged outputs are not rebuilt; run ./run_paper_postprocess.sh afterwards.
set -euo pipefail

OUT=${OUT:-results/paper}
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

[ -d "$OUT" ] || { echo "error: no such run directory: $OUT" >&2; exit 1; }

mapfile -t failed < <(grep -rl Traceback "$OUT" --include=stage.log | sort)

if [ "${#failed[@]}" -eq 0 ]; then
  echo "no crashed shards under $OUT"
  exit 0
fi

echo "crashed shards: ${#failed[@]}"
for log in "${failed[@]}"; do
  printf '  %s\n' "${log%/stage.log}"
done

[ "${1:-}" = "-n" ] && exit 0

# A shard with no recoverable cmd: line cannot be replayed, so stop rather than
# silently truncate its log.
for log in "${failed[@]}"; do
  if [ -z "$(sed -n '1s/^cmd: //p' "$log")" ]; then
    echo "error: no 'cmd:' line to replay in $log" >&2
    exit 1
  fi
done

echo "rerunning with JOBS=$JOBS"
printf '%s\0' "${failed[@]}" |
  xargs -0 -P "$JOBS" -I{} bash "$0" --one {}

remaining=$(grep -rl Traceback "$OUT" --include=stage.log | wc -l)
echo
echo "still crashing: $remaining"
if [ "$remaining" -eq 0 ]; then
  echo "next: ./run_paper_postprocess.sh to rebuild the merged families"
else
  exit 1
fi
