#!/bin/bash
# Paper: main run, Iridium (Table "Simulation runs": Main, Iridium, kappa 8, 1300 s, per-link).
# Used in: lossless operation and constant storage (Fig. main), headroom (Table backlog), access time.
# Usage: scripts/run_iridium_main.sh <ranksPerOrbit (0: no MPI)>      DRY_RUN=1 prints the command
source "$(dirname "$0")/common.sh"
start_batch iridium_main "${1:-}" 6
run_sim iridium 1 \
    --constellation=iridium --routingAlgorithm=ring-switch-walker-star --contentGeneration=fill-double \
    --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 --ringQueueHeadroom=20000 \
    --trafficShare=1 --trafficShareBroadcast=0 --objectSize=10 --ttl=10000 \
    --accessInterval=0.025 --accessStart=15 \
    --scale=8 --simDur=1300 --switchMargin=0 --switchInsertion=local
