#!/bin/bash
# Loss and decay runs (paper: "Durability on Lossy Links").
#
# Every run fills the store (fill-double, TTL beyond the run), then stops the
# generation and ends the fill period at FILL seconds, so that from then on
# the store only changes by link losses and, with --copyRepair=reinsert, by
# repairs. Each run is one loss rate and one repair mode.
#
# Usage:  ./run_loss_decay.sh <ranksPerOrbit> [run ...]
#         ranksPerOrbit 0: one process without MPI.
# Runs (default: all):
#   L5 / L5R    p = 1e-5, no repair / reinsert     (DUR_L5 s after the fill)
#   L4 / L4R    p = 1e-4                           (DUR_L4)
#   L3 / L3R    p = 1e-3                           (DUR_L3)
#   L2 / L2R    p = 1e-2                           (DUR_L2)
# Settings (environment, defaults in brackets):
#   CONSTELLATION  starlink | iridium                                   [starlink]
#   SCALE          similarity scaling of the 80 Gbit/s run (--scale)    [20]
#   OBJECT_SIZE    packets per object                                   [10]
#   FILL           generation stop and end of the fill period [s]      [30]
#                  The store fills at a fixed object rate (content-fill-double.cc: one object per
#                  satellite every N x 7 us), i.e. at objectSize x 2 copies x 198 objects/s per Starlink
#                  satellite; measured: full after about 26 s with OBJECT_SIZE=10 (about 130 s with 2: then FILL=140).
#   DUR_L5 DUR_L4 DUR_L3 DUR_L2   seconds after the fill                [250 200 60 30]
#   TRACE_EVERY    trace every n-th object of every satellite           [5]
#   TRACE_SEEN     1: log the first pass of traced fragments everywhere [1 for L2/L2R, else 0]
#   REPAIR_TIMEOUT laps without a pass until a copy counts as lost      [1.25]
#   SWITCH_INSERTION pause | local: storing, deleting and repairing around a relocation
#                  (--switchInsertion; local: no pause once the levels hold)        [local]
#   OUT_DIR        output folder                                        [mysim_results]
#   TLE_DIR        folder with tle-<constellation>.txt                  [scratch/satellite-simulation-data]
#   MPI_FLAGS      extra flags for mpiexec                              []
#   DRY_RUN=1      print the commands only
# The analysis runs at the end: python3 analysis/loss_decay.py <batch folder> --walker delta|star

set -u
RANKS_PER_ORBIT="${1:?usage: $0 <ranksPerOrbit> [runs]}"
shift
ALL_RUNS="L5 L5R L4 L4R L3 L3R L2 L2R"
RUNS="${*:-$ALL_RUNS}"

CONSTELLATION="${CONSTELLATION:-starlink}"
SCALE="${SCALE:-20}"
OBJECT_SIZE="${OBJECT_SIZE:-10}"
FILL="${FILL:-30}"
DUR_L5="${DUR_L5:-250}"
DUR_L4="${DUR_L4:-200}"
DUR_L3="${DUR_L3:-60}"
DUR_L2="${DUR_L2:-30}"
TRACE_EVERY="${TRACE_EVERY:-5}"
REPAIR_TIMEOUT="${REPAIR_TIMEOUT:-1.25}"
SWITCH_INSERTION="${SWITCH_INSERTION:-local}"
MPI_FLAGS="${MPI_FLAGS:-}"
NS3_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${OUT_DIR:-$NS3_DIR/mysim_results}"
TLE_DIR="${TLE_DIR:-$NS3_DIR/scratch/satellite-simulation-data}"

case "$CONSTELLATION" in
    starlink) ROUTING=ring-switch-walker-delta; ORBITS=36; WALKER=delta ;;
    iridium) ROUTING=ring-switch-walker-star; ORBITS=6; WALKER=star ;;
    *) echo "unknown CONSTELLATION=$CONSTELLATION"; exit 1 ;;
esac

declare -A LOSS=([L5]=1e-5 [L5R]=1e-5 [L4]=1e-4 [L4R]=1e-4 [L3]=1e-3 [L3R]=1e-3 [L2]=1e-2 [L2R]=1e-2)
declare -A DUR=([L5]=$DUR_L5 [L5R]=$DUR_L5 [L4]=$DUR_L4 [L4R]=$DUR_L4 [L3]=$DUR_L3 [L3R]=$DUR_L3 [L2]=$DUR_L2 [L2R]=$DUR_L2)
for run in $RUNS; do
    [ -n "${LOSS[$run]:-}" ] || { echo "unknown run '$run' (runs: $ALL_RUNS)"; exit 1; }
done

BATCH_DIR="$OUT_DIR/loss_decay_$(date +%Y%m%d_%H%M%S)"
COMMON="--tleDir=$TLE_DIR --constellation=$CONSTELLATION --routingAlgorithm=$ROUTING \
--contentGeneration=fill-double --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 --ringQueueHeadroom=20000\
--trafficShare=1 --trafficShareBroadcast=0 --objectSize=$OBJECT_SIZE --ttl=100000 --scale=$SCALE \
--generationStop=$FILL --fillPeriodEnd=$FILL --copyStats=true --traceEvery=$TRACE_EVERY \
--repairTimeout=$REPAIR_TIMEOUT --switchInsertion=$SWITCH_INSERTION --numRanksPerOrbit=$RANKS_PER_ORBIT \
--switchMargin=0"

cd "$NS3_DIR" || exit 1
[ "${DRY_RUN:-0}" = "1" ] || mkdir -p "$BATCH_DIR"
echo "runs: $RUNS ($CONSTELLATION, scale $SCALE, fill $FILL s, switch insertion $SWITCH_INSERTION) -> $BATCH_DIR"
number=0
for run in $RUNS; do
    number=$((number + 1))
    repair=none
    [[ "$run" == *R ]] && repair=reinsert
    seen="${TRACE_SEEN:-}"
    if [ -z "$seen" ]; then
        seen=false
        [[ "$run" == L2* ]] && seen=true
    elif [ "$seen" = "1" ]; then
        seen=true
    else
        seen=false
    fi
    ARGS="$COMMON --linkLossRate=${LOSS[$run]} --copyRepair=$repair --traceSeen=$seen \
--simDur=$((FILL + DUR[$run])) --outDir=$BATCH_DIR/$run --runNumber=$((600 + number))"
    ARGS=$(echo $ARGS)
    if [ "$RANKS_PER_ORBIT" = "0" ]; then
        CMD="./ns3 run scratch/storage_in_space -- ${ARGS/--numRanksPerOrbit=0/--numRanksPerOrbit=1}"
    else
        CMD="./ns3 run scratch/storage_in_space --command-template=\"mpiexec $MPI_FLAGS -np $((ORBITS * RANKS_PER_ORBIT)) %s $ARGS\""
    fi
    echo
    echo "=== $run: p=${LOSS[$run]}, repair $repair, $((FILL + DUR[$run])) s"
    if [ "${DRY_RUN:-0}" = "1" ]; then
        echo "$CMD"
        continue
    fi
    mkdir -p "$BATCH_DIR/$run"
    start=$(date +%s)
    eval "$CMD" > "$BATCH_DIR/$run/std_out.txt" 2>&1
    echo "exit $?, wall $(( $(date +%s) - start )) s"
done

if [ "${DRY_RUN:-0}" != "1" ] && command -v python3 > /dev/null; then
    python3 analysis/loss_decay.py "$BATCH_DIR" --walker "$WALKER" || echo "analysis failed (run it by hand)"
fi
