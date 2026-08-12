#!/usr/bin/env bash
# Every measurement the paper's "Before submission" TODOs need, into results/paper/.
#
#   ./run_paper_experiments.sh                      # full run, serial; hours
#   RUNS=1 STEPS=30 ./run_paper_experiments.sh      # ~minutes: checks every stage runs
#   JOBS=20 ./run_paper_experiments.sh              # parallel, pinned; ~one stage's wall time
#
# JOBS > 1 runs stages concurrently, each pinned to its own physical core with
# taskset and with BLAS forced single-threaded, so latencies stay comparable to a
# serial run. Keep JOBS at or below the PHYSICAL core count, not the thread count:
# hyperthread siblings share execution units and would contend.
#
# On a 28-core machine, JOBS=20 runs the whole suite in roughly the wall time of
# its slowest stage. Set PIN=0 if taskset is unavailable.
#
# Assumes the JDK group is present (uv sync --group jdk) for the MoonLight stages.
# Set PYTHON to override the interpreter, e.g. PYTHON="uv run python".
set -uo pipefail

RUNS=${RUNS:-1-100}        # main table: the caption's 500 traces/row = 100 runs x 5 egos
EGOS=${EGOS:-5}
BUDGET=${BUDGET:-200000}   # per transition; a refusal is a result, not a failure
TIMEOUT=${TIMEOUT:-300}    # MoonLight liveness guard, seconds
STEPS=${STEPS:-}           # truncate every trace for a fast pass; empty = whole trace
JOBS=${JOBS:-1}            # concurrent stages; keep <= physical cores
PIN=${PIN:-1}              # pin each stage to its own core, so parallel timings stay clean
POOL=${POOL:-}             # cores to pin across; default = physical core count
STAGES=${STAGES:-all}      # all | timing  (timing = just the two latency tables)
OUT=${OUT:-results/paper}
LOG="$OUT/REPORT.txt"

mkdir -p "$OUT"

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
echo "interpreter: ${PY[*]}"
CAP=(); [ -n "$STEPS" ] && CAP=(--max-steps "$STEPS")
NAMES=(); DIRS=()

# A threaded BLAS would put several threads on one pinned core, making the
# timings worse than useless.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
       NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

if [ -z "$POOL" ]; then
  POOL=$(lscpu -p=CORE 2>/dev/null | grep -v '^#' | sort -u | wc -l)
  [ "${POOL:-0}" -gt 0 ] 2>/dev/null || POOL=$(nproc)
fi
command -v taskset >/dev/null || PIN=0
if [ "$(nproc)" -lt "$JOBS" ]; then
  echo "warning: only $(nproc) cpus visible to this shell but JOBS=$JOBS;" >&2
  echo "         check for a cgroup or srun allocation limiting affinity." >&2
fi
SLOT=0
pin() {  # taskset prefix for the next stage, when pinning
  if [ "$PIN" = 1 ] && [ "$JOBS" -gt 1 ]; then
    printf 'taskset -c %s' "$((SLOT % POOL))"
  fi
  SLOT=$((SLOT + 1))
}

throttle() { while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done; }

run() {  # run <name> <subdir> <bench.run args...>
  local name=$1 dir=$2; shift 2
  NAMES+=("$name"); DIRS+=("$dir")
  mkdir -p "$OUT/$dir"
  printf 'cmd: %s -m bench.run %s\n\n' "${PY[*]}" "$*" >"$OUT/$dir/stage.log"
  echo ">>> $name"
  # shellcheck disable=SC2068,SC2046
  { $(pin) "${PY[@]}" -m bench.run $@ "${CAP[@]}" --out "$OUT/$dir" \
      >>"$OUT/$dir/stage.log" 2>&1; } &
  throttle
}

cmp_stage() {  # cmp_stage <dir> [extra args...]
  local dir=$1; shift
  [ -d "$OUT/$dir" ] || return 0
  NAMES+=("compare / $dir"); DIRS+=("cmp-$dir")
  mkdir -p "$OUT/cmp-$dir"
  echo ">>> compare / $dir"
  # shellcheck disable=SC2068,SC2046
  { $(pin) "${PY[@]}" -m bench.compare --runs "$RUNS" --spatial --spatial-steps 12 \
      "${CAP[@]}" $@ --out "$OUT/$dir" >"$OUT/cmp-$dir/stage.log" 2>&1; } &
  throttle
}

# ---------------------------------------------------------------- timing tables
# These two are what JOBS=1 protects.

run "main / boolean" main --runs "$RUNS" --egos "$EGOS" --path-budget "$BUDGET"
run "moonlight / boolean" moonlight --runs 1-10 --egos "$EGOS" --backend both \
  --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT"

if [ "$STAGES" = all ]; then

  # ------------------------------------------------------------------ main results
  # The quantitative pass is the only setting that exercises path enumeration:
  # under Boolean, escape settles on its first path. Expect refusals.
  run "main / lattice" lattice --runs "$RUNS" --egos "$EGOS" --path-budget "$BUDGET" \
    --algebra lattice
  run "swarmlab / boolean" swarmlab --suite swarmlab --runs 1-5 --all-egos \
    --path-budget "$BUDGET"
  run "swarmlab / lattice" swarmlab-lattice --suite swarmlab --runs 1-5 --all-egos \
    --path-budget "$BUDGET" --algebra lattice

  # -------------------------------------------------------------------- scalability
  run "sweeps" sweep --suite sweep --runs 1 --egos "$EGOS" --path-budget "$BUDGET"

  # Density block, generated into .cache/ so the committed dataset is untouched.
  # Generation is serial and must finish before its stage runs.
  for r in 5 10 15 20 25 30; do
    root=".cache/density/r$r"
    [ -f "$root/2D/traj_1.npz" ] || "${PY[@]}" -m bench.generate --dim 2D --runs 5 \
      --sensing-threshold "$r" --communication-threshold "$((r + 8))" --out "$root" \
      >>"$OUT/generate.log" 2>&1
  done
  for r in 5 10 15 20 25 30; do
    run "density / radius $r" "density-r$r" --runs 1-5 --egos "$EGOS" \
      --path-budget "$BUDGET" --trajectory-root ".cache/density/r$r"
    run "density / radius $r, lattice" "density-r$r-lattice" --runs 1-5 \
      --egos "$EGOS" --path-budget "$BUDGET" --trajectory-root ".cache/density/r$r" \
      --algebra lattice
  done

  # ------------------------------------------------- monitor state over a long trace
  # SwarmLab map 3 is the longest trace at 801 steps; 2D run 1 is 501.
  run "per-step / swarmlab map 3" steps-swarmlab --suite swarmlab --runs 3 \
    --all-egos --emit-steps --path-budget "$BUDGET"
  run "per-step / 2D run 1" steps-2d --runs 1 --egos "$EGOS" --emit-steps \
    --path-budget "$BUDGET"

  # ---------------------------------------------------------------------- moonlight
  run "moonlight / lattice" moonlight-lattice --runs 1-10 --egos "$EGOS" \
    --backend both --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
    --algebra lattice
  run "moonlight / swarmlab" moonlight-swarmlab --suite swarmlab --runs 1-5 \
    --all-egos --backend both --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT"
fi

wait   # correctness reads each stage's runs.csv, so everything above must be done

cmp_stage main
if [ "$STAGES" = all ]; then
  cmp_stage lattice --algebra lattice
  cmp_stage moonlight
  cmp_stage moonlight-lattice --algebra lattice
fi
wait

# ------------------------------------------------------------- dataset description
mkdir -p "$OUT/dataset"
NAMES+=("dataset statistics"); DIRS+=("dataset")
"${PY[@]}" -m bench.dataset_stats >"$OUT/dataset/stage.log" 2>&1
cat trajectory_data/STATISTICS.rst >>"$OUT/dataset/stage.log"

mkdir -p "$OUT/env"
NAMES+=("environment"); DIRS+=("env")
{
  "${PY[@]}" -c 'import platform,sys; print(platform.platform()); print(sys.version)'
  "${PY[@]}" -c 'import numpy, networkx; print("numpy", numpy.__version__, "networkx", networkx.__version__)'
  git rev-parse --short HEAD 2>/dev/null | sed 's/^/commit /'
  echo "interpreter ${PY[*]}"
  echo "usable cpus $(nproc), physical cores $POOL, JOBS=$JOBS, PIN=$PIN"
  echo "RUNS=$RUNS EGOS=$EGOS BUDGET=$BUDGET STEPS=${STEPS:-full}"
} >"$OUT/env/stage.log" 2>&1

# Stitch the per-stage logs in declaration order, so REPORT.txt is deterministic
# whatever order they finished in.
: >"$LOG"
for i in "${!NAMES[@]}"; do
  printf '\n\n===== %s =====\n' "${NAMES[$i]}" >>"$LOG"
  cat "$OUT/${DIRS[$i]}/stage.log" >>"$LOG" 2>/dev/null
done

printf '\nDone. Report: %s\n' "$LOG"
if [ "$JOBS" -gt "$POOL" ]; then
  printf 'WARNING: JOBS=%s exceeds %s physical cores; latencies are contended.\n' \
    "$JOBS" "$POOL"
fi
