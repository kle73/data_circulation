# Storage in Space: saturated circulation over LEO inter-satellite links

ns-3 (3.45) module and main program for the paper *When Links Shrink: Lossless
Data Circulation in LEO Constellations*.

Objects circulate as an UP and a DOWN copy through all satellites of a
constellation on the laser ISLs, which they fill at a fixed rate. The module
implements the ring routing with relocations for Walker-Star (Iridium) and
Walker-Delta (Starlink shell 2) constellations, the storage levels with
reserved slots, the baseline without rings, a broadcast for comparison, and
the loss and repair experiments.

## Layout

```
setup.sh                            fetches ns-3.45, installs everything below into it and builds
patches/ns-3.45-mpi-moving-nodes.patch   change to ns-3's MPI module (see below)
src/satellite/                      SGP4 satellite mobility (third party, see Acknowledgements)
contrib/satellite_network/          the ns-3 module of this project
  model/satellite-forwarding-app.*  application on every satellite: queues, storage levels, records
  model/routing/
    routing-ring-switch-walker-star.*   rings with relocations, Walker-Star (P1, P3)
    routing-ring-switch-walker-delta.*  rings with relocations, Walker-Delta, broadcast algorithms
    routing-equator-switch.*            baseline: plane change near the equator, no rings
  model/content/content-fill-double.*   object generation and insertion (P2), broadcast mode
  model/ring-switch-scheduler.*         relocation times from the orbits (per-link or ring-level rule)
  model/constellation-config.*          initial rings and margins of the constellations
  model/access-monitor.*                access time measurement
  model/repair/copy-monitor.*           accounting and tracing of the stored copies (loss runs)
  model/repair/copy-repair.*            repair of lost copies by their origin (loss runs)
  model/point-to-point-laser-*          laser ISL with propagation delay from the orbits, TDMA shaper, MPI
scratch/storage_in_space.cc         main program (all options: --PrintHelp)
scratch/satellite-simulation-data/  TLE files of Iridium and Starlink shell 2
run_loss_decay.sh                   the loss and decay runs
scripts/                            one script per run of the paper
analysis/                           analysis of the runs: the figures and tables of the paper, see below
  loss_decay.py                     loss and decay runs: decay, reassemblable objects, repair times
  fig_repair.py                     figure "Lossy-link runs" and the values of section "Decay and Repair"
  plot_storage.py                   figure "Iridium main run" (stored data, queues, round trip), section "Lossless Operation and Constant Storage"
  ring_backlog_table.py             table "Contraction of the up-ring ISLs", Iridium: contraction backlog per ring ISL
  starlink_backlog_table.py         table "Contraction of the up-ring ISLs", Starlink shell 2: contraction backlog of the 36 entry queues
  early_start_table.py              table "Down-ring relocations started early": change of the queues at an early relocation
  ablation_table.py                 table "Ablation runs": drops, lost packets, largest queue, stored data
  run_files.py                      helpers (files, scale and relocation times of a run folder)
orbit_model/                        model computations from the orbits alone (no simulation), see below
```

The folders mirror an ns-3 tree: the code is installed into a stock ns-3.45
by copying, plus one patch to ns-3's MPI module.

## Build

Requirements (Linux): git, patch, a C++20 compiler (GCC >= 10 or Clang), CMake,
Ninja or Make, Python 3 and MPI (e.g. OpenMPI). On Ubuntu:

```
sudo apt install git patch g++ cmake ninja-build python3 openmpi-bin libopenmpi-dev
```

Then

```
./setup.sh                  # fetches ns-3.45 into ./ns-3.45, installs the code, builds
./setup.sh /path/to/ns-3.45 # or uses an existing ns-3.45 tree
```

`setup.sh` copies `src/satellite`, `contrib/satellite_network`, `scratch/`,
`scripts/`, `analysis/` and `run_loss_decay.sh` into the ns-3.45 tree, applies
`patches/ns-3.45-mpi-moving-nodes.patch` (once) and builds with the
configuration the results were produced with:

```
./ns3 configure --build-profile=optimized --enable-mpi --enable-modules=satellite_network
./ns3 build storage_in_space
```

All runs are started from the ns-3.45 folder. The optimized profile compiles
for the build machine (`-march=native`), so results can differ in the last
digits between machines; on one machine they are deterministic, also with MPI.

### Changes to ns-3

- `src/satellite/` is added (SGP4 satellite mobility, see Acknowledgements).
- `src/mpi/` (patch): the null-message synchronisation uses the link delay
  minus 150 us as lookahead and recomputes it every 100 us from the current
  distances of the satellites, because the initial link delay is no valid
  lookahead once satellites approach each other
  (`null-message-simulator-impl.*`, `remote-channel-bundle.*`); packets that
  would arrive in the past are reported as `[MPI-CAUSAL-VIOLATION]`
  (`null-message-mpi-interface.cc`); the module links `mobility`
  (`CMakeLists.txt`). Runs without MPI do not use these changes.

Everything else is unmodified ns-3.45.

## Options

| option | meaning |
|---|---|
| `--constellation` | `iridium` or `starlink` (reads `tle-<constellation>.txt` from `--tleDir`) |
| `--routingAlgorithm` | `ring-switch-walker-star` (Iridium), `ring-switch-walker-delta` (Starlink), `equator-switch` (baseline) |
| `--contentGeneration` | `fill-double` (the store), `broadcast` (every object broadcast instead of stored) |
| `--broadcastAlgorithm` | Walker-Delta broadcast: `prune`, `flood`, `dim-order`, `spt` |
| `--islRate`, `--islQueue`, `--maxQueueFillLevel` | ISL rate [Mbit/s], queue size F [packets], fill level [% of F] |
| `--trafficShare`, `--trafficShareBroadcast` | TDMA slots for the circulation and the broadcast (`1`, `0`: the whole link) |
| `--objectSize`, `--ttl` | packets per object, time to live [s] |
| `--scale` | similarity scaling: rate, queues and object rate divided, all times unchanged |
| `--queueHeadroom`, `--ringQueueHeadroom` | queue space above F [packets, full size] |
| `--switchRule` | relocation condition: `link` (every new ring ISL longer) or `ring` (new ring longer in total) |
| `--switchMargin` | relocations start this long after the condition holds [s] (negative: early start) |
| `--orbitOffset` | orbits start this long after the TLE epoch [s] |
| `--switchInsertion` | storing and deleting copies around a relocation: `pause` (default: every satellite pauses during the switch guard), `local` (a satellite pauses a direction only while its own storage queue of that direction is still filling; once its level holds it keeps storing, deleting and repairing through relocations), `free` (no pause; ablation, unsafe while queues are filling) |
| `--storageLevels` | `false`: ablation without levels (P2) |
| `--delayMatching` | `false`: no reserved slots on new ring paths |
| `--accessInterval`, `--accessStart`, `--accessTimeout` | access time measurement |
| `--numRanksPerOrbit`, `--nullmsg` | MPI: processes per orbit (run with orbits x ranks processes) |
| `--simDur`, `--outDir`, `--runNumber` | duration [s], output folder, number in the file names |

Loss and decay runs:

| option | meaning |
|---|---|
| `--linkLossRate` | loss probability per packet and ISL hop (own random stream; 0: no losses) |
| `--generationStop` | no new objects from this time on; waiting objects are discarded |
| `--fillPeriodEnd` | the storage levels hold from this time on |
| `--copyRepair` | `none`, `monitor` (lost copies counted), `reinsert` (origin writes them again) |
| `--repairTimeout`, `--repairSwitchLaps` | laps without a pass until a copy counts as lost, extra laps across a relocation |
| `--copyStats` | per-satellite counts of the stored copies (`repair/copy_statsS<run>.csv`) |
| `--traceEvery`, `--traceSeen` | events of every n-th object (`repair/copy_eventsS<run>.csv`), with first passes |

The loss and decay options change nothing while they are off: the runs
without them produce the same output as before.

## Outputs (in `--outDir`)

| file | content |
|---|---|
| `queue_stats/experiment4/queue_statisticsS<run>.csv` | every 10 ms and satellite: data and broadcast queues of the four ISLs |
| `packet_stats/experiment4/packet_statisticsS<run>.txt` | every 10 ms: copies in the system, ids, mean round trip, drops, missing |
| `packet_stats/packet_monitoring_dataFix.csv` | packets without routing rule |
| `object_duplication/experiment4/obj_injectS<run>.csv`, `obj_dupS<run>.csv` | insertions, second copies |
| `broadcast/experiment4/broadcast_statsS<run>.csv` | sampled broadcasts at every satellite |
| `access/access_requestsS<run>.csv` | access requests |
| `positions/isl_connections.csv` | the ISLs |
| `packet_stats/experiment4/link_lossS<run>.csv` | packets lost on the ISLs (with `--linkLossRate`) |
| `repair/copy_statsS<run>.csv`, `repair/copy_eventsS<run>.csv` | loss and decay runs |

## Runs of the paper

One script per run of the paper (in `scripts/`, run from the ns-3 folder). Each takes the number of MPI
ranks per orbit (0: one process without MPI) and writes into a new folder
`mysim_results/<run>_<date>_<time>/` (with `command.txt`, `std_out.txt`, `wall_time.txt`); `DRY_RUN=1` only
prints the commands, `OUT_DIR`, `TLE_DIR` and `MPI_FLAGS` can be set.

| script | run (Table "Simulation runs") |
|---|---|
| `scripts/run_iridium_main.sh` | Main, Iridium, scale 8, 1300 s |
| `scripts/run_starlink_main.sh` | Main, Starlink shell 2, scale 10, 480 s |
| `scripts/run_ablation.sh` | Ablation: full design, baseline (equator-switch), no levels; scale 8 |
| `scripts/run_early_relocation.sh` | Early start: down-ring relocation 60, 140, 220 s early; scale 8 |
| `scripts/run_ring_level.sh` | Ring-level relocation condition; scale 8, 1300 s |
| `scripts/run_broadcast.sh` | Broadcast: delay-weighted tree, flooding, hop-count tree; Starlink, 60 s |
| `scripts/run_loss_decay.sh` | Lossy links (forwards to `run_loss_decay.sh`), analysis `analysis/loss_decay.py` |

Example: `scripts/run_early_relocation.sh 2` (12 processes) or `scripts/run_early_relocation.sh 2 140`.

## Figures and tables of the paper

The analysis scripts read the output folder of a run (`<batch>/<run>/` with `command.txt`, `std_out.txt`,
`queue_stats/`, `packet_stats/`, `repair/`); they need Python 3 with numpy, pandas and matplotlib
(pyarrow optional, for speed). Counts of scaled runs (`--scale k`) are multiplied by k, so that all numbers
are given at 80 Gbit/s as in the paper; times are not scaled. The scripts print the values the paper uses
(they do not write LaTeX). Run them from the ns-3 folder:

| paper | run | command |
|---|---|---|
| Figure "Iridium main run", section "Lossless Operation and Constant Storage" | Iridium main | `python3 analysis/plot_storage.py <run>/packet_stats/experiment4/packet_statisticsS1.txt <run>/queue_stats/experiment4/queue_statisticsS1.csv --log <run>/std_out.txt --scale 8` |
| Table "Ablation runs", section "Loss Mechanisms under Orbital Motion" | ablation | `python3 analysis/ablation_table.py <ablation batch folder>` |
| Table "Down-ring relocations started early", measured column | early start | `python3 analysis/early_start_table.py <early_relocation batch folder> --sum-dl early_60=1499 early_140=629 early_220=-246` (Sum dL and the predicted column from `orbit_model/orbit_contraction.py`) |
| Table "Contraction of the up-ring ISLs", Iridium, per-link | Iridium main | `python3 analysis/ring_backlog_table.py <run>/queue_stats/experiment4/queue_statisticsS1.csv --ring up --switches 527,1075 --scale 8` |
| Table "Contraction of the up-ring ISLs", Iridium, ring-level | ring-level | `python3 analysis/ring_backlog_table.py <run>/queue_stats/experiment4/queue_statisticsS1.csv --ring up --switches 329,877 --scale 8` |
| Table "Contraction of the up-ring ISLs", Starlink | Starlink main | `python3 analysis/starlink_backlog_table.py <run>/queue_stats/experiment4/queue_statisticsS1.csv --scale 10 --switches-up 141,430 --switches-down 148,436` |
| Table "Contraction of the up-ring ISLs", predicted columns; figure "Contraction backlog per relocation period" | -- | `orbit_model/` (see below) |
| Figure "Lossy-link runs", section "Decay and Repair" | lossy links | `run_loss_decay.sh` runs `analysis/loss_decay.py` on its batch folder at the end (or by hand: `python3 analysis/loss_decay.py <batch folder> --lap 5.81`); then `python3 analysis/fig_repair.py --dir <batch folder>` |

Table "Contraction of the up-ring ISLs" uses the full relocation period of the up-ring (the period between its two relocations); the scripts
also print the partial first period and the down-ring. The tables "Tree carousel vs. circulation" and "Simulation runs" and the figures of the constellation,
the ring, the levels, the relocation and the timing condition contain no simulation data. Figures are named
by their caption, since their numbers depend on the version of the paper.

## Model computations

The numbers and figures of the paper that are computed from the orbits alone, without the simulator, come
from the Python scripts in `orbit_model/` (relocation times and contraction per ring ISL from the TLE files,
table "Down-ring relocations started early" ring length changes, table "Contraction of the up-ring ISLs" predictions, the headroom sweep). They run without ns-3;
`orbit_model/README.md` lists which script is used for which part of the paper.

## Acknowledgements

The satellite mobility (`src/satellite`, SGP4) and the laser inter-satellite
links (`point-to-point-laser-*` in `contrib/satellite_network/model/`) are
taken from the ns-3 satellite network simulator of Hypatia
([snkas/hypatia](https://github.com/snkas/hypatia), `ns3-sat-sim`, GPL-2.0).
The laser net device is a modified version: it has two transmit queues (data
and broadcast) served by a fixed TDMA slot grid (`TrafficShare`,
`TrafficShareBroadcast`, see `point-to-point-laser-net-device.h`).
If you use this code, please also cite the Hypatia paper:

> S. Kassing, D. Bhattacherjee, A. B. Águas, J. E. Saethre, A. Singla.
> Exploring the "Internet from space" with Hypatia. ACM Internet Measurement
> Conference (IMC), 2020.

## License

The code of this project (`contrib/satellite_network/`, `scratch/storage_in_space.cc`,
the scripts, `analysis/` and the patch in `patches/`) is licensed under the
GNU General Public License version 2 only (GPL-2.0-only), the license of ns-3;
see [`LICENSE`](LICENSE).

Third-party code in this repository:

- `src/satellite`: INESC TEC (Pedro Silva), GPL-2.0, SGP4 implementation by
  D. Vallado; taken from Hypatia, see the file headers.
- `contrib/satellite_network/model/point-to-point-laser-*`: from Hypatia
  (André Baptista Águas, 2020), based on ns-3's point-to-point module;
  GPL-2.0, see the file headers. The net device was modified for this
  project (two transmit queues, TDMA traffic shaping).
