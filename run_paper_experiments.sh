#!/usr/bin/env bash
# Every measurement the paper's "Before submission" TODOs need, into results/paper/.
#
#   ./run_paper_experiments.sh                          # serial
#   RUNS=1 STEPS=30 JOBS=8 ./run_paper_experiments.sh   # ~minutes: every stage runs
#   JOBS=24 ./run_paper_experiments.sh                  # the real one, 28-core box
#
# Stages are independent and each writes its own directory, so they run through
# xargs -P. Keep JOBS at or below the physical core count: each stage is a single
# process and BLAS is held to one thread below, so the scheduler spreads them out
# and latencies stay comparable to a serial run.
#
# Set PYTHON to override the interpreter, e.g. PYTHON="uv run python".
# Assumes the JDK group is present (uv sync --group jdk) for the MoonLight stages.
set -uo pipefail

RUNS=${RUNS:-1-100}        # main table: the caption's 500 traces/row = 100 runs x 5 egos
EGOS=${EGOS:-5}
BUDGET=${BUDGET:-200000}   # per transition; a refusal is a result, not a failure
TIMEOUT=${TIMEOUT:-300}    # MoonLight liveness guard, seconds
STEPS=${STEPS:-}           # truncate every trace for a fast pass; empty = whole trace
JOBS=${JOBS:-1}            # concurrent stages; keep <= physical cores
STAGES=${STAGES:-all}      # all | timing  (timing = just the two latency tables)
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

add() {  # add <name> <dir> <module> <args...>
  local name=$1 dir=$2 mod=$3; shift 3
  NAMES+=("$name"); DIRS+=("$dir")
  mkdir -p "$OUT/$dir"
  printf 'cmd: %s -m bench.%s %s\n\n' "${PY[*]}" "$mod" "$*" >"$OUT/$dir/stage.log"
  printf '%s -m bench.%s %s %s >>%s 2>&1\n' \
    "${PY[*]}" "$mod" "$*" "${CAP[*]}" "$OUT/$dir/stage.log" >>"$TASKS"
}

drain() {  # run everything queued, JOBS at a time, then clear the queue
  [ -s "$TASKS" ] || return 0
  echo ">>> $(wc -l <"$TASKS") stages"
  xargs -r -d '\n' -P "$JOBS" -n1 bash -c 'eval "$0"' <"$TASKS"
  : >"$TASKS"
}

# ---------------------------------------------------------------- timing tables
add "main / boolean" main run --runs "$RUNS" --egos "$EGOS" \
  --path-budget "$BUDGET" --out "$OUT/main"
add "moonlight / boolean" moonlight run --runs 1-10 --egos "$EGOS" --backend both \
  --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" --out "$OUT/moonlight"

if [ "$STAGES" = all ]; then
  # The quantitative pass is the only setting that exercises path enumeration:
  # under Boolean, escape settles on its first path. Expect refusals.
  add "main / lattice" lattice run --runs "$RUNS" --egos "$EGOS" \
    --path-budget "$BUDGET" --algebra lattice --out "$OUT/lattice"
  add "swarmlab / boolean" swarmlab run --suite swarmlab --runs 1-5 --all-egos \
    --path-budget "$BUDGET" --out "$OUT/swarmlab"
  add "swarmlab / lattice" swarmlab-lattice run --suite swarmlab --runs 1-5 \
    --all-egos --path-budget "$BUDGET" --algebra lattice --out "$OUT/swarmlab-lattice"

  # ------------------------------------------------------------------ scalability
  add "sweeps" sweep run --suite sweep --runs 1 --egos "$EGOS" \
    --path-budget "$BUDGET" --out "$OUT/sweep"

  # Density block, generated into .cache/ so the committed dataset is untouched.
  # Generation must finish before the stages that read it, so it drains first.
  for r in 5 10 15 20 25 30; do
    [ -f ".cache/density/r$r/2D/traj_1.npz" ] || add "generate / radius $r" \
      "gen-r$r" generate --dim 2D --runs 5 --sensing-threshold "$r" \
      --communication-threshold "$((r + 8))" --out ".cache/density/r$r"
  done
  drain

  for r in 5 10 15 20 25 30; do
    add "density / radius $r" "density-r$r" run --runs 1-5 --egos "$EGOS" \
      --path-budget "$BUDGET" --trajectory-root ".cache/density/r$r" \
      --out "$OUT/density-r$r"
    add "density / radius $r, lattice" "density-r$r-lattice" run --runs 1-5 \
      --egos "$EGOS" --path-budget "$BUDGET" --trajectory-root ".cache/density/r$r" \
      --algebra lattice --out "$OUT/density-r$r-lattice"
  done

  # ------------------------------------------- monitor state over a long trace
  # SwarmLab map 3 is the longest trace at 801 steps; 2D run 1 is 501.
  add "per-step / swarmlab map 3" steps-swarmlab run --suite swarmlab --runs 3 \
    --all-egos --emit-steps --path-budget "$BUDGET" --out "$OUT/steps-swarmlab"
  add "per-step / 2D run 1" steps-2d run --runs 1 --egos "$EGOS" --emit-steps \
    --path-budget "$BUDGET" --out "$OUT/steps-2d"

  # ------------------------------------------------------------------ moonlight
  add "moonlight / lattice" moonlight-lattice run --runs 1-10 --egos "$EGOS" \
    --backend both --path-budget "$BUDGET" --moonlight-timeout "$TIMEOUT" \
    --algebra lattice --out "$OUT/moonlight-lattice"
  add "moonlight / swarmlab" moonlight-swarmlab run --suite swarmlab --runs 1-5 \
    --all-egos --backend both --path-budget "$BUDGET" \
    --moonlight-timeout "$TIMEOUT" --out "$OUT/moonlight-swarmlab"
fi

drain   # correctness reads each stage's runs.csv, so everything above must finish

# ------------------------------------------------------------------ correctness
add "compare / main" cmp-main compare --runs "$RUNS" --spatial --spatial-steps 12 \
  --out "$OUT/main"
if [ "$STAGES" = all ]; then
  add "compare / lattice" cmp-lattice compare --runs "$RUNS" --spatial \
    --spatial-steps 12 --algebra lattice --out "$OUT/lattice"
  add "compare / moonlight" cmp-moonlight compare --runs 1-10 --spatial \
    --spatial-steps 12 --out "$OUT/moonlight"
  add "compare / moonlight-lattice" cmp-moonlight-lattice compare --runs 1-10 \
    --spatial --spatial-steps 12 --algebra lattice --out "$OUT/moonlight-lattice"
fi
drain

# ------------------------------------------------------------ dataset and host
mkdir -p "$OUT/dataset" "$OUT/env"
NAMES+=("dataset statistics"); DIRS+=("dataset")
"${PY[@]}" -m bench.dataset_stats >"$OUT/dataset/stage.log" 2>&1
cat trajectory_data/STATISTICS.rst >>"$OUT/dataset/stage.log"

NAMES+=("environment"); DIRS+=("env")
{
  "${PY[@]}" -c 'import platform,sys; print(platform.platform()); print(sys.version)'
  "${PY[@]}" -c 'import numpy, networkx; print("numpy", numpy.__version__, "networkx", networkx.__version__)'
  git rev-parse --short HEAD 2>/dev/null | sed 's/^/commit /'
  echo "cores $(nproc --all), JOBS=$JOBS"
  echo "RUNS=$RUNS EGOS=$EGOS BUDGET=$BUDGET STEPS=${STEPS:-full}"
} >"$OUT/env/stage.log" 2>&1

# Stitch the per-stage logs in declaration order, so REPORT.txt reads the same
# whatever order the stages finished in.
: >"$LOG"
for i in "${!NAMES[@]}"; do
  printf '\n\n===== %s =====\n' "${NAMES[$i]}" >>"$LOG"
  cat "$OUT/${DIRS[$i]}/stage.log" >>"$LOG" 2>/dev/null
done
rm -f "$TASKS"

printf '\nDone. Report: %s\n' "$LOG"
printf 'tracebacks in report: %s\n' "$(grep -c Traceback "$LOG")"
