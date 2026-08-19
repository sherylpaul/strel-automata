#!/usr/bin/env bash
# Paper experiments into results/paper/, split into:
#   1. backend-comparison families over suite x algebra x spec
#   2. automaton-only complexity families
#
# Raw shard outputs live under results/paper/raw/.
# Merged family outputs live under results/paper/{compare,complexity}/.
#
#   ./run_paper_experiments.sh
#   RUNS=1 STEPS=30 JOBS=8 ./run_paper_experiments.sh
#   JOBS=24 ./run_paper_experiments.sh
#
# Set PYTHON to override the interpreter, e.g. PYTHON="uv run python".
# Assumes the JDK group is present (uv sync --group jdk) for MoonLight shards.
set -euo pipefail

RUNS=${RUNS:-1-100}
EGOS=${EGOS:-5}
BUDGET=${BUDGET:-200000}
TIMEOUT=${TIMEOUT:-300}
STEPS=${STEPS:-} # truncate bench.run traces for a fast pass; long-horizon
# MoonLight shards may still become unmonitorable
JOBS=${JOBS:-$(($(nproc) / 2))}
OUT=${OUT:-results/paper}
LOG="$OUT/REPORT.txt"
RAW="$OUT/raw"
FAMILY_ROOT="$OUT/.families"
TASKS="$OUT/.tasks"
PROGRESS_ROOT="$OUT/.progress"
RUNNING_DIR="$PROGRESS_ROOT/running"
DONE_DIR="$PROGRESS_ROOT/done"

mkdir -p "$OUT" "$RAW" "$FAMILY_ROOT" "$RUNNING_DIR" "$DONE_DIR"
: >"$TASKS"
rm -f "$RUNNING_DIR"/* "$DONE_DIR"/* 2>/dev/null || true
# register_family appends, so a stale manifest would list every shard twice.
find "$FAMILY_ROOT" -name '*.inputs' -delete

export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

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

if ! "${PY[@]}" -c 'import bench.run, bench.compare, bench.merge, bench.dataset_stats' 2>/dev/null; then
  echo "error: ${PY[*]} cannot import the benchmark. Run from the repo root, or set" >&2
  echo "       PYTHON, for example: PYTHON='uv run python' $0" >&2
  exit 1
fi
echo "interpreter: ${PY[*]}, JOBS=$JOBS, cores $(nproc --all)"

CAP=()
[ "$STEPS" != "" ] && CAP=(--max-steps "$STEPS")
REPORT_NAMES=()
REPORT_DIRS=()
TASK_SEQ=0
PROGRESS_PID=

COMPARE_SPECS=(
  phi1_establish_communication
  phi2_reach_avoid
  reachable_from_goal
  mutual_reach
  escape_cluster
  surround
)
SWARMLAB_SPECS=(
  phi1_establish_communication
  phi2_reach_avoid
)

bench_cmd() {
  local mod=$1
  shift
  printf '%s -m bench.%s %s' "${PY[*]}" "$mod" "$*"
}

run_cmd() {
  printf '%s %s' "$(bench_cmd run "$@")" "${CAP[*]}"
}

queue_shard() {
  local name=$1 dir=$2
  shift 2
  local id
  TASK_SEQ=$((TASK_SEQ + 1))
  id=$(printf '%04d' "$TASK_SEQ")
  mkdir -p "$OUT/$dir"
  printf 'cmd: %s\n\n' "$*" >"$OUT/$dir/stage.log"
  printf 'touch %q && { %s ; } >>%q 2>&1 ; status=$?; rm -f %q; touch %q; exit "$status"\n' \
    "$RUNNING_DIR/$id" "$*" "$OUT/$dir/stage.log" "$RUNNING_DIR/$id" "$DONE_DIR/$id" >>"$TASKS"
}

register_family() {
  local label=$1 dir=$2 compare_flag=$3 input=$4
  local stem="$FAMILY_ROOT/$dir"
  mkdir -p "$(dirname "$stem")"
  printf '%s\n' "$OUT/$input" >>"$stem.inputs"
  printf '%s\n' "$label" >"$stem.label"
  printf '%s\n' "$compare_flag" >"$stem.compare"
}

add_report() {
  REPORT_NAMES+=("$1")
  REPORT_DIRS+=("$2")
}

count_markers() {
  local dir=$1
  find "$dir" -maxdepth 1 -type f | wc -l
}

print_progress() {
  local phase=$1 total=$2
  local running done remaining
  running=$(count_markers "$RUNNING_DIR")
  done=$(count_markers "$DONE_DIR")
  remaining=$((total - done - running))
  if [ "$remaining" -lt 0 ]; then
    remaining=0
  fi
  printf '[%s] running=%s done=%s remaining=%s total=%s\n' \
    "$phase" "$running" "$done" "$remaining" "$total"
}

start_progress_reporter() {
  local phase=$1 total=$2
  (
    local last=
    while true; do
      local running done remaining line
      running=$(count_markers "$RUNNING_DIR")
      done=$(count_markers "$DONE_DIR")
      remaining=$((total - done - running))
      if [ "$remaining" -lt 0 ]; then
        remaining=0
      fi
      line="[$phase] running=$running done=$done remaining=$remaining total=$total"
      if [ "$line" != "$last" ]; then
        printf '%s\n' "$line"
        last=$line
      fi
      [ "$done" -ge "$total" ] && break
      sleep 2
    done
  ) &
  PROGRESS_PID=$!
}

stop_progress_reporter() {
  if [ "${PROGRESS_PID:-}" != "" ]; then
    kill "$PROGRESS_PID" 2>/dev/null || true
    wait "$PROGRESS_PID" 2>/dev/null || true
    PROGRESS_PID=
  fi
}

trap 'stop_progress_reporter' EXIT

# -------------------------------------------------------------- comparison
for suite in 2D 3D; do
  for algebra in boolean lattice; do
    alg_args=()
    [ "$algebra" = lattice ] && alg_args=(--algebra lattice)
    for spec in "${COMPARE_SPECS[@]}"; do
      family="compare/$suite/$algebra/$spec"
      label="compare / $suite / $algebra / $spec"
      for tool in automaton moonlight; do
        shard="raw/$family/$tool"
        tool_args=(--backend "$tool")
        if [ "$tool" = moonlight ]; then
          tool_args+=(--moonlight-timeout "$TIMEOUT")
        fi
        queue_shard "$label / $tool" "$shard" \
          "$(run_cmd --suite "$suite" --runs "$RUNS" --egos "$EGOS" \
            --specs "$spec" --path-budget "$BUDGET" \
            "${alg_args[*]}" "${tool_args[*]}" --out "$OUT/$shard")"
        register_family "$label" "$family" 1 "$shard"
      done
    done
  done
done

for algebra in boolean lattice; do
  alg_args=()
  [ "$algebra" = lattice ] && alg_args=(--algebra lattice)
  for spec in "${SWARMLAB_SPECS[@]}"; do
    family="compare/swarmlab/$algebra/$spec"
    label="compare / swarmlab / $algebra / $spec"
    for tool in automaton moonlight; do
      shard="raw/$family/$tool"
      tool_args=(--backend "$tool")
      if [ "$tool" = moonlight ]; then
        tool_args+=(--moonlight-timeout "$TIMEOUT")
      fi
      queue_shard "$label / $tool" "$shard" \
        "$(run_cmd --suite swarmlab --runs 1-5 --all-egos \
          --specs "$spec" --path-budget "$BUDGET" \
          "${alg_args[*]}" "${tool_args[*]}" --out "$OUT/$shard")"
      register_family "$label" "$family" 1 "$shard"
    done
  done
done

# -------------------------------------------------------------- complexity
for algebra in boolean lattice; do
  alg_args=()
  [ "$algebra" = lattice ] && alg_args=(--algebra lattice)

  family="complexity/horizon/$algebra"
  queue_shard "complexity / horizon / $algebra" "raw/$family" \
    "$(run_cmd --suite horizon --runs 1 --egos "$EGOS" \
      --path-budget "$BUDGET" "${alg_args[*]}" --out "$OUT/raw/$family")"
  register_family "complexity / horizon / $algebra" "$family" 0 "raw/$family"

  family="complexity/hop-location/$algebra"
  queue_shard "complexity / hop-location / $algebra" "raw/$family" \
    "$(run_cmd --suite hop-location --runs 1 --egos "$EGOS" \
      --path-budget "$BUDGET" "${alg_args[*]}" --out "$OUT/raw/$family")"
  register_family "complexity / hop-location / $algebra" "$family" 0 "raw/$family"
done

for r in 5 10 15 20 25 30; do
  root=".cache/density/r$r"
  bool_shard="raw/complexity/density/boolean/r$r"
  latt_shard="raw/complexity/density/lattice/r$r"
  gen=":"
  [ -f "$root/2D/traj_1.npz" ] || gen="$(bench_cmd generate --dim 2D --runs 5 \
    --sensing-threshold "$r" --communication-threshold "$((r + 8))" --out "$root")"
  queue_shard "complexity / density / r$r" "raw/complexity/density/r$r" \
    "$gen \
     && $(run_cmd --suite 2D --runs 1-5 --egos "$EGOS" --path-budget "$BUDGET" \
      --scenario-tag "r$r" --trajectory-root "$root" --out "$OUT/$bool_shard") \
     && $(run_cmd --suite 2D --runs 1-5 --egos "$EGOS" --path-budget "$BUDGET" \
        --scenario-tag "r$r" --algebra lattice --trajectory-root "$root" \
        --out "$OUT/$latt_shard")"
  register_family "complexity / density / boolean" "complexity/density/boolean" 0 "$bool_shard"
  register_family "complexity / density / lattice" "complexity/density/lattice" 0 "$latt_shard"
done

for algebra in boolean lattice; do
  alg_args=()
  [ "$algebra" = lattice ] && alg_args=(--algebra lattice)

  family="complexity/per-step/2D/$algebra"
  queue_shard "complexity / per-step / 2D / $algebra" "raw/$family" \
    "$(run_cmd --suite 2D --runs 1 --egos "$EGOS" --emit-steps \
      --path-budget "$BUDGET" "${alg_args[*]}" --out "$OUT/raw/$family")"
  register_family "complexity / per-step / 2D / $algebra" "$family" 0 "raw/$family"

  family="complexity/per-step/swarmlab/$algebra"
  queue_shard "complexity / per-step / swarmlab / $algebra" "raw/$family" \
    "$(run_cmd --suite swarmlab --runs 3 --all-egos --emit-steps \
      --path-budget "$BUDGET" "${alg_args[*]}" --out "$OUT/raw/$family")"
  register_family "complexity / per-step / swarmlab / $algebra" "$family" 0 "raw/$family"
done

# --------------------------------------------------------------- meta tasks
queue_shard "dataset statistics" "meta/dataset" \
  "${PY[*]} -m bench.dataset_stats && cat trajectory_data/STATISTICS.rst"
queue_shard "environment" "meta/env" \
  "${PY[*]} -c 'import platform,sys; print(platform.platform()); print(sys.version)' \
   ; ${PY[*]} -c 'import numpy, networkx; print(\"numpy\", numpy.__version__)' \
   ; git rev-parse --short HEAD | sed 's/^/commit /' \
   ; echo \"cores \$(nproc --all), JOBS=$JOBS, RUNS=$RUNS, EGOS=$EGOS\" \
   ; echo \"BUDGET=$BUDGET, STEPS=${STEPS:-full}\""
add_report "dataset statistics" "meta/dataset"
add_report "environment" "meta/env"

# ---------------------------------------------------------------- run shards
TOTAL_SHARDS=$TASK_SEQ
echo ">>> $TOTAL_SHARDS shard pipelines, $JOBS at a time"
print_progress "shards" "$TOTAL_SHARDS"
start_progress_reporter "shards" "$TOTAL_SHARDS"
xargs -r -d '\n' -P "$JOBS" -n1 bash -c 'eval "$0"' <"$TASKS"
stop_progress_reporter
print_progress "shards" "$TOTAL_SHARDS"

# -------------------------------------------------------------- merge families
TOTAL_FAMILIES=$(find "$FAMILY_ROOT" -name '*.inputs' | wc -l)
MERGED=0
while IFS= read -r path; do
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
  add_report "$label" "$rel"
  MERGED=$((MERGED + 1))
  printf '[merge] running=0 done=%s remaining=%s total=%s\n' \
    "$MERGED" "$((TOTAL_FAMILIES - MERGED))" "$TOTAL_FAMILIES"
done < <(find "$FAMILY_ROOT" -name '*.inputs' | sort)

# -------------------------------------------------------------------- report
: >"$LOG"
for i in "${!REPORT_NAMES[@]}"; do
  printf '\n\n===== %s =====\n' "${REPORT_NAMES[$i]}" >>"$LOG"
  cat "$OUT/${REPORT_DIRS[$i]}/stage.log" >>"$LOG" 2>/dev/null
done
rm -f "$TASKS"

printf '\nDone. Report: %s\n' "$LOG"
printf 'tracebacks in report: %s\n' "$(grep -c Traceback "$LOG")"
