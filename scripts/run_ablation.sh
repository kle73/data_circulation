#!/bin/bash
# Paper: ablation runs (Table "Simulation runs": Ablation, Iridium, kappa 8, 60-340 s, 3 variants;
# Table "Ablation runs" and Section "Loss Mechanisms").
#   full       the design                                          340 s
#   baseline   --routingAlgorithm=equator-switch (no P1-P3)         60 s
#   no-levels  --storageLevels=false (no P2)                       340 s
# Usage: scripts/run_ablation.sh <ranksPerOrbit (0: no MPI)> [full baseline no-levels]
source "$(dirname "$0")/common.sh"
start_batch ablation "${1:-}" 6
shift
COMMON="--constellation=iridium --contentGeneration=fill-double --islRate=80000 --islQueue=4000 \
--maxQueueFillLevel=100 --ringQueueHeadroom=20000 --trafficShare=1 --trafficShareBroadcast=0 \
--objectSize=10 --ttl=10000 --scale=8 --switchInsertion=local"
for run in ${*:-full baseline no-levels}; do
    case "$run" in
        full) run_sim full 101 $COMMON --routingAlgorithm=ring-switch-walker-star --simDur=340 --switchMargin=0;;
        baseline)  run_sim baseline 102 $COMMON --routingAlgorithm=equator-switch --simDur=60;;
        no-levels) run_sim no-levels 105 $COMMON --routingAlgorithm=ring-switch-walker-star --storageLevels=false --simDur=340 --switchMargin=0;;
        *) echo "unknown run: $run (full baseline no-levels)"; exit 1 ;;
    esac
done
