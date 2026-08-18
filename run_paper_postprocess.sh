#!/usr/bin/env bash
# Rebuild merged family outputs and REPORT.txt from an existing paper run.
#
# Expects:
#   - raw shard outputs under results/paper/raw/
#   - family manifests under results/paper/.families/
#
# Does not rerun any benchmark shard.
#
#   ./run_paper_postprocess.sh
#   OUT=results/paper ./run_paper_postprocess.sh
#
# Set PYTHON to override the interpreter, e.g. PYTHON="uv run python".
set -euo pipefail

OUT=${OUT:-results/paper}
LOG="$OUT/REPORT.txt"
FAMILY_ROOT="$OUT/.families"

if [ "${PYTHON:-}" != "" ]; then
  read -r -a PY <<<"$PYTHON"
elif [ -x .venv/bin/python ]; then
  PY=(.venv/bin/python)
elif command -v uv >/dev/null && [ -f pyproject.toml ]; then
  PY=(uv run python)
elif command -v python3 >/dev/null; then
  PY=(python3)
else
  PY=(python)
fi

if ! "${PY[@]}" -c 'import bench.compare, bench.merge' 2>/dev/null; then
  echo "error: ${PY[*]} cannot import bench.compare and bench.merge" >&2
  echo "       Run from the repo root, or set PYTHON explicitly." >&2
  exit 1
fi

if [ ! -d "$FAMILY_ROOT" ]; then
  echo "error: missing family manifests at $FAMILY_ROOT" >&2
  echo "       Run run_paper_experiments.sh first, or point OUT at an existing run." >&2
  exit 1
fi

REPORT_NAMES=(
  "dataset statistics"
  "environment"
)
REPORT_DIRS=(
  "meta/dataset"
  "meta/env"
)

TOTAL_FAMILIES=$(find "$FAMILY_ROOT" -name '*.inputs' | wc -l)
if [ "$TOTAL_FAMILIES" -eq 0 ]; then
  echo "error: no family manifests found under $FAMILY_ROOT" >&2
  exit 1
fi

found=0
MERGED=0
while IFS= read -r path; do
  found=1
  rel=${path#"$FAMILY_ROOT/"}
  rel=${rel%.inputs}
  family_dir="$OUT/$rel"
  mkdir -p "$family_dir"
  mapfile -t inputs <"$path"
  label=$(<"$FAMILY_ROOT/$rel.label")
  compare_flag=$(<"$FAMILY_ROOT/$rel.compare")
  printf '[merge] running=1 done=%s remaining=%s total=%s :: %s\n' \
    "$MERGED" "$((TOTAL_FAMILIES - MERGED))" "$TOTAL_FAMILIES" "$label"
  printf 'merge: %s\n\n' "$label" >"$family_dir/stage.log"
  "${PY[@]}" -m bench.merge --out "$family_dir" --label "$label" --inputs "${inputs[@]}" \
    >>"$family_dir/stage.log" 2>&1
  if [ "$compare_flag" = 1 ]; then
    "${PY[@]}" -m bench.compare --out "$family_dir" >>"$family_dir/stage.log" 2>&1
  fi
  REPORT_NAMES+=("$label")
  REPORT_DIRS+=("$rel")
  MERGED=$((MERGED + 1))
  printf '[merge] running=0 done=%s remaining=%s total=%s\n' \
    "$MERGED" "$((TOTAL_FAMILIES - MERGED))" "$TOTAL_FAMILIES"
done < <(find "$FAMILY_ROOT" -name '*.inputs' | sort)

if [ "$found" -eq 0 ]; then
  echo "error: no family manifests found under $FAMILY_ROOT" >&2
  exit 1
fi

: >"$LOG"
for i in "${!REPORT_NAMES[@]}"; do
  printf '\n\n===== %s =====\n' "${REPORT_NAMES[$i]}" >>"$LOG"
  cat "$OUT/${REPORT_DIRS[$i]}/stage.log" >>"$LOG" 2>/dev/null
done

printf '\nDone. Report: %s\n' "$LOG"
printf 'tracebacks in report: %s\n' "$(grep -c Traceback "$LOG")"
