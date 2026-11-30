#!/bin/bash
# Paper: early-start runs (Table "Simulation runs": Early start, Iridium, kappa 8, 340 s, 3 start times;
# Table "Down-ring relocations started early", Section "Relocation Timing").
# The first down-ring relocation starts 60, 140 and 220 s before the per-link condition holds (normally
# 250 s + 50 s margin); --simDur must exceed the time the relocation is due.
# Usage: scripts/run_early_relocation.sh <ranksPerOrbit (0: no MPI)> [60 140 220]
source "$(dirname "$0")/common.sh"
start_batch early_relocation "${1:-}" 6
shift
for early in ${*:-60 140 220}; do
    run_sim "early_$early" "$early" \
        --constellation=iridium --routingAlgorithm=ring-switch-walker-star --contentGeneration=fill-double \
        --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 --ringQueueHeadroom=20000 \
        --trafficShare=1 --trafficShareBroadcast=0 --objectSize=10 --ttl=10000 \
        --accessInterval=0.025 --accessStart=15 \
        --switchMargin=-$early --scale=8 --simDur=340
done
