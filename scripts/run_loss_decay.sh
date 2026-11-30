#!/bin/bash
# Paper: lossy-link runs (Table "Simulation runs": Lossy links, Starlink 2, 4 loss rates; Section
# "Decay and Repair"). The runs and their settings are in ../run_loss_decay.sh; this only forwards to it.
exec "$(dirname "$0")/../run_loss_decay.sh" "$@"
