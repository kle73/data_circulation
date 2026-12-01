#!/usr/bin/env python3
"""table "Down-ring relocations started early" of the paper (down-ring relocations started early), measured column: the change of all ISL queues
from 1 s before to 2 s after the first down-ring relocation, at 80 Gbit/s (x scale). Also prints the
backlog the queues hold before the relocation, which limits the predicted change.

Usage (from ns-3.45/):
  python3 analysis/early_start_table.py <batch folder of scripts/run_early_relocation.sh>
         [--sum-dl early_60=+1499 early_140=+629 early_220=-246]

The relocation time is read from std_out.txt (first 't=...s FIRE ring-DOWN'), or give --at. The ring length
change Sum dL comes from orbit_model/orbit_contraction.py; with --sum-dl the script prints the prediction
-2 R Sum dL / c (both streams, 21.6 packets per km at 80 Gbit/s), limited to the backlog held.
Backlog held: all ISL queues 1 s before the relocation minus the same total shortly after the fill
(the storage queues at their level and the inter-plane queues of the delay matching).
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_files import queue_file, scale, switch_times  # noqa: E402

PKT_PER_KM = 80e9 / (8 * 1544) / 299792.458
COLUMNS = ["node", "time", "up", "down", "left", "right"]


def totals(path, times, chunksize, width=0.05):
    """Sum of all ISL queues of all satellites at the given times: per sample time (every satellite writes
    one line per 10-ms sample) the sum over the satellites, averaged over the samples within +-width."""
    per_time = {}
    for ch in pd.read_csv(path, header=None, names=COLUMNS, usecols=range(6), comment="n",
                          chunksize=chunksize, dtype=np.float64):
        ch = ch.dropna()
        near = np.zeros(len(ch), bool)
        for t in times:
            near |= ((ch.time >= t - width) & (ch.time <= t + width)).to_numpy()
        if not near.any():
            continue
        c = ch[near]
        tot = c[["up", "down", "left", "right"]].sum(axis=1).groupby(c.time.round(3)).sum()
        for t, v in tot.items():
            per_time[t] = per_time.get(t, 0.0) + v
    s = pd.Series(per_time).sort_index()
    return {t: float(s[(s.index >= t - width) & (s.index <= t + width)].mean()) for t in times}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--at", type=float, help="relocation time [s] (default: from std_out.txt)")
    ap.add_argument("--sum-dl", nargs="*", default=[], help="run=km pairs, e.g. early_220=-246")
    ap.add_argument("--fill", type=float, default=15.0, help="time after the fill for the baseline [s] (default 15)")
    ap.add_argument("--chunksize", type=int, default=5_000_000)
    a = ap.parse_args()
    sum_dl = {kv.split("=")[0]: float(kv.split("=")[1]) for kv in a.sum_dl}
    runs = []
    for f in a.folders:
        if os.path.isdir(os.path.join(f, "queue_stats")):
            runs.append(f)
        else:
            runs += sorted(os.path.join(f, d) for d in os.listdir(f) if os.path.isdir(os.path.join(f, d, "queue_stats")))
    print("table 'Down-ring relocations started early': change of all ISL queues from 1 s before to 2 s after the first down-ring relocation (80 Gbit/s)")
    print(f"{'run':10s} {'reloc. [s]':>10s} {'before':>12s} {'after':>12s} {'change':>10s} {'backlog held':>13s} "
          f"{'predicted':>10s}")
    for r in runs:
        name = os.path.basename(os.path.normpath(r))
        k = scale(r)
        t0 = a.at if a.at is not None else (switch_times(r)["DOWN"] or [float("nan")])[0]
        if t0 != t0:
            print(f"{name}: no down-ring relocation in std_out.txt (give --at)")
            continue
        v = totals(queue_file(r), [a.fill, t0 - 1, t0 + 2], a.chunksize)
        base, before, after = v[a.fill] * k, v[t0 - 1] * k, v[t0 + 2] * k
        held = before - base
        pred = ""
        if name in sum_dl:
            p = -2 * PKT_PER_KM * sum_dl[name]
            pred = f"{max(p, -held):+,.0f}"
        print(f"{name:10s} {t0:10.2f} {before:12,.0f} {after:12,.0f} {after - before:+10,.0f} {held:13,.0f} {pred:>10s}")


if __name__ == "__main__":
    main()
