#!/usr/bin/env bash
# Every measurement the paper's "Before submission" TODOs need, into results/paper/.
#
#   ./run_paper_experiments.sh                           # serial
#   RUNS=1 STEPS=30 JOBS=8 ./run_paper_experiments.sh    # ~minutes: every stage runs
#   JOBS=24 ./run_paper_experiments.sh                   # the real one, 28-core box
#
# Every pipeline below is independent: a stage that feeds a correctness check
# chains it with && in the same task, and each density radius generates then
# measures in one task. There is no barrier, so wall time is the longest single
# pipeline rather than the sum of any group.
#
# Keep JOBS at or below the physical core count. Each stage is a single process
# and BLAS is held to one thread below, so the scheduler spreads them out and
# latencies stay comparable to a serial run.
#
# Set PYTHON to override the interpreter, e.g. PYTHON="uv run python".
# Assumes the JDK group is present (uv sync --group jdk) for the MoonLight stages.
set -uo pipefail

RUNS=${RUNS:-1-100}        # main table: the caption's 500 traces/row = 100 runs x 5 egos
EGOS=${EGOS:-5}
BUDGET=${BUDGET:-200000}   # per transition; a refusal is a result, not a failure
TIMEOUT=${TIMEOUT:-300}    # MoonLight liveness guard, seconds
STEPS=${STEPS:-}           # truncate every trace for a fast pass; empty = whole trace
JOBS=${JOBS:-1}            # concurrent pipelines; keep <= physical cores
OUT=${OUT:-results/paper}
LOG="$OUT/REPORT.txt"

mkdir -p "$OUT"

# A threaded BLAS would put several threads behind each stage, so concurrent
# stages would oversubscribe and the timings would be meaningless.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
       NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

# Pick an interpreter that can actually import the benchmark. A bare "python" is
# absent on many systems, and a uv project keeps its venv off PATH entirely.
if [ -n "${PYTHON:-}" ]; then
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

if ! "${PY[@]}" -c 'import bench.run, bench.compare, bench.dataset_stats' 2>/dev/null; then
  echo "error: ${PY[*]} cannot import the benchmark. Run from the repo root, or set" >&2
  echo "       PYTHON, for example: PYTHON='uv run python' $0" >&2
  exit 1
fi
echo "interpreter: ${PY[*]}, JOBS=$JOBS, cores $(nproc --all)"

CAP=(); [ -n "$STEPS" ] && CAP=(--max-steps "$STEPS")
NAMES=(); DIRS=()
TASKS="$OUT/.tasks"; : >"$TASKS"

# phi1 costs about a thousand times the other five, so it always gets its own
# pipeline: one process runs its specifications in turn, and splitting is what
# makes the wall time max(spec) rather than sum(spec).
CHEAP=phi2_reach_avoid,reachable_from_goal,mutual_reach,escape_cluster,surround
PHI1=phi1_establish_communication

cmd() {  # echo one bench command
  local mod=$1; shift
  printf '%s -m bench.%s %s %s' "${PY[*]}" "$mod" "$*" "${CAP[*]}"
}

queue() {  # queue <name> <dir> <shell command>
  local name=$1 dir=$2; shift 2
  NAMES+=("$name"); DIRS+=("$dir")
  mkdir -p "$OUT/$dir"
  printf 'cmd: %s\n\n' "$*" >"$OUT/$dir/stage.log"
  printf '{ %s ; } >>%s 2>&1\n' "$*" "$OUT/$dir/stage.log" >>"$TASKS"
}

# --------------------------------------------------------- automaton, Boolean
queue "main / cheap specs" main \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$CHEAP" \
       --path-budget "$BUDGET" --out "$OUT/main") \
   && $(cmd compare --runs "$RUNS" --specs "$CHEAP" --spatial --spatial-steps 12 \
       --out "$OUT/main")"
queue "main / phi1" main-phi1 \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$PHI1" \
       --path-budget "$BUDGET" --out "$OUT/main-phi1")"

# ---------------------------------------------------- automaton, quantitative
# The only setting that exercises path enumeration: under Boolean, escape settles
# on its first path. Expect surround to refuse.
queue "main / lattice, cheap specs" lattice \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$CHEAP" --algebra lattice \
       --path-budget "$BUDGET" --out "$OUT/lattice") \
   && $(cmd compare --runs "$RUNS" --specs "$CHEAP" --algebra lattice --spatial \
       --spatial-steps 12 --out "$OUT/lattice")"
queue "main / lattice, phi1" lattice-phi1 \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$PHI1" --algebra lattice \
       --path-budget "$BUDGET" --out "$OUT/lattice-phi1")"

# ------------------------------------------------------------------ swarmlab
queue "swarmlab / boolean" swarmlab \
  "$(cmd run --suite swarmlab --runs 1-5 --all-egos --path-budget "$BUDGET" \
       --out "$OUT/swarmlab")"
queue "swarmlab / lattice" swarmlab-lattice \
  "$(cmd run --suite swarmlab --runs 1-5 --all-egos --algebra lattice \
       --path-budget "$BUDGET" --out "$OUT/swarmlab-lattice")"

# --------------------------------------------------------------- scalability
queue "sweeps" sweep \
  "$(cmd run --suite sweep --runs 1 --egos "$EGOS" --path-budget "$BUDGET" \
       --out "$OUT/sweep")"

# Each radius generates then measures in one pipeline, so the six are independent
# of each other and of everything else. Generated into .cache/, leaving the
# committed dataset untouched.
for r in 5 10 15 20 25 30; do
  root=".cache/density/r$r"
  gen=":"
  [ -f "$root/2D/traj_1.npz" ] || gen="$(cmd generate --dim 2D --runs 5 \
      --sensing-threshold "$r" --communication-threshold "$((r + 8))" --out "$root")"
  queue "density / radius $r" "density-r$r" \
    "$gen \
     && $(cmd run --runs 1-5 --egos "$EGOS" --path-budget "$BUDGET" \
         --trajectory-root "$root" --out "$OUT/density-r$r") \
     && $(cmd run --runs 1-5 --egos "$EGOS" --path-budget "$BUDGET" \
         --algebra lattice --trajectory-root "$root" \
         --out "$OUT/density-r$r-lattice")"
done

# ------------------------------------------ monitor state over a long trace
# SwarmLab map 3 is the longest trace at 801 steps; 2D run 1 is 501.
queue "per-step / swarmlab map 3" steps-swarmlab \
  "$(cmd run --suite swarmlab --runs 3 --all-egos --emit-steps \
       --path-budget "$BUDGET" --out "$OUT/steps-swarmlab")"
queue "per-step / 2D run 1" steps-2d \
  "$(cmd run --runs 1 --egos "$EGOS" --emit-steps --path-budget "$BUDGET" \
       --out "$OUT/steps-2d")"

# ----------------------------------------------------------------- moonlight
# MoonLight monitors every specification, unbounded included, so these are the
# whole comparison rather than a subset of it.
queue "moonlight / cheap specs" moonlight \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$CHEAP" --backend both \
       --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
       --out "$OUT/moonlight") \
   && $(cmd compare --runs "$RUNS" --specs "$CHEAP" --spatial --spatial-steps 12 \
       --out "$OUT/moonlight")"
queue "moonlight / phi1" moonlight-phi1 \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$PHI1" --backend both \
       --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
       --out "$OUT/moonlight-phi1") \
   && $(cmd compare --runs "$RUNS" --specs "$PHI1" --out "$OUT/moonlight-phi1")"
queue "moonlight / lattice" moonlight-lattice \
  "$(cmd run --runs "$RUNS" --egos "$EGOS" --specs "$CHEAP" --backend both \
       --algebra lattice --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
       --out "$OUT/moonlight-lattice") \
   && $(cmd compare --runs "$RUNS" --specs "$CHEAP" --algebra lattice \
       --out "$OUT/moonlight-lattice")"
queue "moonlight / swarmlab" moonlight-swarmlab \
  "$(cmd run --suite swarmlab --runs 1-5 --all-egos --backend both \
       --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
       --out "$OUT/moonlight-swarmlab") \
   && $(cmd compare --runs 1-5 --out "$OUT/moonlight-swarmlab")"

# ----------------------------------------------------------- dataset and host
queue "dataset statistics" dataset \
  "${PY[*]} -m bench.dataset_stats && cat trajectory_data/STATISTICS.rst"
queue "environment" env \
  "${PY[*]} -c 'import platform,sys; print(platform.platform()); print(sys.version)' \
   ; ${PY[*]} -c 'import numpy, networkx; print(\"numpy\", numpy.__version__)' \
   ; git rev-parse --short HEAD | sed 's/^/commit /' \
   ; echo \"cores \$(nproc --all), JOBS=$JOBS, RUNS=$RUNS, EGOS=$EGOS\" \
   ; echo \"BUDGET=$BUDGET, STEPS=${STEPS:-full}\""

# ---------------------------------------------------------------------- go
echo ">>> $(wc -l <"$TASKS") pipelines, $JOBS at a time"
xargs -r -d '\n' -P "$JOBS" -n1 bash -c 'eval "$0"' <"$TASKS"

# Stitch the per-stage logs in declaration order, so REPORT.txt reads the same
# whatever order the pipelines finished in.
: >"$LOG"
for i in "${!NAMES[@]}"; do
  printf '\n\n===== %s =====\n' "${NAMES[$i]}" >>"$LOG"
  cat "$OUT/${DIRS[$i]}/stage.log" >>"$LOG" 2>/dev/null
done
rm -f "$TASKS"

printf '\nDone. Report: %s\n' "$LOG"
printf 'tracebacks in report: %s\n' "$(grep -c Traceback "$LOG")"
