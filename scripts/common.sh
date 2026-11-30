# Shared by the run scripts in scripts/ (sourced, not run).
#
# Every run script takes the number of MPI ranks per orbit as its first argument (0: one process
# without MPI) and writes each run into its own new folder $OUT_DIR/<batch>_<date>_<time>/<run>/
# (std_out.txt, wall_time.txt and the simulation output). Nothing existing is overwritten.
# Environment: OUT_DIR (default <ns-3>/mysim_results), TLE_DIR (default <ns-3>/scratch/satellite-simulation-data),
#              MPI_FLAGS (extra mpiexec flags), DRY_RUN=1 (print the commands only).

NS3_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$NS3_DIR/mysim_results}"
TLE_DIR="${TLE_DIR:-$NS3_DIR/scratch/satellite-simulation-data}"
MPI_FLAGS="${MPI_FLAGS:-}"
DRY_RUN="${DRY_RUN:-0}"

# start_batch <name> <ranksPerOrbit> <orbits>: checks the arguments and creates the batch folder
start_batch() {
    BATCH_NAME="$1"
    RANKS_PER_ORBIT="$2"
    ORBITS="$3"
    [[ "$RANKS_PER_ORBIT" =~ ^[0-9]+$ ]] || { echo "usage: $0 <ranksPerOrbit (0: no MPI)> [runs ...]"; exit 1; }
    [ -x "$NS3_DIR/ns3" ] || { echo "Error: no ns3 script in $NS3_DIR"; exit 1; }
    [ -d "$TLE_DIR" ] || { echo "Error: TLE folder not found: $TLE_DIR"; exit 1; }
    BATCH_DIR="$OUT_DIR/${BATCH_NAME}_$(date +%Y%m%d_%H%M%S)"
    while [ -e "$BATCH_DIR" ]; do sleep 1; BATCH_DIR="$OUT_DIR/${BATCH_NAME}_$(date +%Y%m%d_%H%M%S)"; done
    [ "$DRY_RUN" = 1 ] || mkdir -p "$BATCH_DIR" || exit 1
    echo "$BATCH_NAME: $([ "$RANKS_PER_ORBIT" = 0 ] && echo "1 process" || echo "$((ORBITS * RANKS_PER_ORBIT)) MPI processes") -> $BATCH_DIR"
}

# run_sim <run name> <run number> <options ...>: one simulation run
run_sim() {
    local name="$1" number="$2"
    shift 2
    local dir="$BATCH_DIR/$name"
    local args="--tleDir=$TLE_DIR --outDir=$dir --runNumber=$number $*"
    local cmd
    if [ "$RANKS_PER_ORBIT" = 0 ]; then
        cmd="./ns3 run \"scratch/storage_in_space $args --numRanksPerOrbit=1\""
    else
        cmd="./ns3 run scratch/storage_in_space --command-template=\"mpiexec $MPI_FLAGS -np $((ORBITS * RANKS_PER_ORBIT)) %s $args --numRanksPerOrbit=$RANKS_PER_ORBIT\""
    fi
    echo
    echo "=== $name"
    if [ "$DRY_RUN" = 1 ]; then
        echo "$cmd"
        return 0
    fi
    mkdir -p "$dir"
    echo "$cmd" > "$dir/command.txt"
    local start=$(date +%s)
    (cd "$NS3_DIR" && eval "$cmd") > "$dir/std_out.txt" 2>&1
    local rc=$?
    echo "wall $(( $(date +%s) - start )) s, exit $rc" | tee "$dir/wall_time.txt"
    grep -q "\[StorageInSpace\] Done\." "$dir/std_out.txt" || echo "WARNING: $name did not finish (see $dir/std_out.txt)"
}
