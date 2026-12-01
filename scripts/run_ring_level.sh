#!/bin/bash
# Paper: ring-level run (Table "Simulation runs": Ring-level, Iridium, kappa 8, 1300 s; relocations as soon
# as the new ring is longer in total: down 53, 601, 1149 s, up 329, 877 s).
# Usage: scripts/run_ring_level.sh <ranksPerOrbit (0: no MPI)>
source "$(dirname "$0")/common.sh"
start_batch ring_level "${1:-}" 6
run_sim ring_level 1 \
    --constellation=iridium --routingAlgorithm=ring-switch-walker-star --contentGeneration=fill-double \
    --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 --ringQueueHeadroom=20000 \
    --trafficShare=1 --trafficShareBroadcast=0 --objectSize=10 --ttl=10000 \
    --accessInterval=0.025 --accessStart=15 \
    --switchRule=ring --switchMargin=0 --scale=8 --simDur=1300 --switchInsertion=local
