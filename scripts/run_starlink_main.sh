#!/bin/bash
# Paper: main run, Starlink shell 2 (Table "Simulation runs": Main, Starlink 2, kappa 10, 480 s, per-link).
# Used in: lossless operation, headroom (Table backlog), access time (3e4 requests).
# Usage: scripts/run_starlink_main.sh <ranksPerOrbit (0: no MPI)>
source "$(dirname "$0")/common.sh"
start_batch starlink_main "${1:-}" 36
run_sim starlink 1 \
    --constellation=starlink --routingAlgorithm=ring-switch-walker-delta --contentGeneration=fill-double \
    --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 --ringQueueHeadroom=20000\
    --trafficShare=1 --trafficShareBroadcast=0 --objectSize=10 --ttl=10000 \
    --accessInterval=0.015 --accessStart=30 --accessTimeout=10 \
    --scale=10 --simDur=480 --switchMargin=0 --switchInsertion=local
