#!/bin/bash
# Paper: broadcast run (Table "Simulation runs": Broadcast, Starlink 2, kappa 1, 60 s, no load;
# Section "What a Circulation Provides": delay-weighted tree vs flooding vs hop-count tree).
#   spt        delay-weighted shortest-path tree (98 ms to all 720 satellites)
#   flood      flooding
#   dim-order  hop-count (dimension-ordered) tree (145 ms)
# Delivery times: broadcast/experiment4/broadcast_statsS<run>.csv (a 1 % sample of the broadcasts).
# Usage: scripts/run_broadcast.sh <ranksPerOrbit (0: no MPI)> [spt flood dim-order]
source "$(dirname "$0")/common.sh"
start_batch broadcast "${1:-}" 36
shift
n=0
for alg in ${*:-spt flood dim-order}; do
    n=$((n + 1))
    run_sim "$alg" "$n" \
        --constellation=starlink --routingAlgorithm=ring-switch-walker-delta --contentGeneration=broadcast \
        --broadcastAlgorithm=$alg --islRate=80000 --islQueue=4000 --maxQueueFillLevel=100 \
        --trafficShare=1 --trafficShareBroadcast=1 --objectSize=1 --scale=1 --simDur=60
done
