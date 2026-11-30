# Model computations (no simulation)

Scripts for the numbers and figures of the paper that are computed from the orbits alone, without the
simulator, and that need more than a single application of a formula from the paper. Simple evaluations of
the paper's equations (relocation periods, packets per km, decay half-lives, T_lap/(r+1), etc.) are not
scripted here.

Requirements: Python 3 with numpy, matplotlib and sgp4 (`pip install numpy matplotlib sgp4`).
Run from this folder:

```
python3 orbit_contraction.py      # TLE geometry of the simulated runs (reads ../scratch/satellite-simulation-data)
python3 headroom.py               # idealized Walker shells, writes headroom_model.csv
python3 fig_headroom.py           # Fig. 7 from headroom_model.csv: headroom_sweep.pdf / .png
```

| script | computes | used in the paper |
|---|---|---|
| `orbit_contraction.py` | Propagates the TLE files of the simulator (SGP4) and evaluates the rings of the Iridium and Starlink shell 2 runs: relocation times of the per-link condition (eq. 4); the ring-level trigger (condition (i)) and how much earlier it holds; the rate at which the ring length difference changes at the trigger; the contraction dL of every ring ISL within a full relocation period and the predicted backlog R dL/c; the ring length change Sum dL of the early-start runs; the length changes of in-plane ISLs. | Section IV-C (about 11 km/s, 0.1 s per km); Section VII-A (relocation times 250/798, 527/1075, 141/430, 148/436 s; in-plane ISLs keep the total length of a plane); Section VII-D (about 197 s earlier); Table IV (Sum dL, violated ISLs; the predicted change is -2R Sum dL/c limited to the backlog the queues hold, which is measured); Table V (dL and R dL/c, Iridium and Starlink) |
| `headroom.py` | Contraction backlog per relocation period from idealized Walker geometry (circular orbits, phasing f = 1, latitude limit 60 deg) for several shells, with the per-link and the ring-level relocation rule; writes `headroom_model.csv` | Fig. 7; Section VII-E (trends with the number of satellites per plane, model factors 2-2.5x and about 3x) |
| `fig_headroom.py` | Fig. 7 from `headroom_model.csv`; the Iridium points are the measured values of the main and ring-level runs (constants in the script) | Fig. 7 |
| `constellation.py` | idealized Walker geometry (used by `headroom.py`) | -- |
| `numbers_common.py` | R = 80 Gbit/s and 1544 B per packet on the wire (1500 B payload, 44 B headers), i.e. 21.6 packets per km (used by the others) | eq. (2) |

Notes

- `orbit_contraction.py` uses the same TLE files and satellite numbering as the simulator
  (`model/constellation-config.cc`), so its relocation times are those of the runs. The idealized geometry of
  `headroom.py` reproduces the Starlink shell 2 values closely; for Walker-Star the result depends strongly on
  the (unpublished) phasing, which is why Fig. 7 shows Iridium with measured values.
- Measured values (queue backlogs, stored data, access times, decay and repair) come from the simulator
  outputs and their analysis, not from these scripts.
