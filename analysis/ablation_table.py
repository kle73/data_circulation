#!/usr/bin/env python3
"""table "Ablation runs" of the paper (ablation runs) and the numbers of section "Loss Mechanisms under Orbital Motion": per run the dropped packets, the
packets with no remaining copy (lost), the largest ISL queue and the stored data, all at 80 Gbit/s
(counts of a run at --scale k multiplied by k).

Usage (from ns-3.45/):
  python3 analysis/ablation_table.py <batch folder of scripts/run_ablation.sh>
  python3 analysis/ablation_table.py <run folder> [<run folder> ...]

Reads per run folder packet_stats/experiment4/packet_statisticsS<run>.txt (node, time, packets stored,
ids, mean RTT, dropped (cumulative), missing (packets with no remaining copy), stale) and
queue_stats/experiment4/queue_statisticsS<run>.csv (node, time, up, down, left, right); the scale comes
from command.txt. Columns of the table: Dropped = sum over the satellites of their last 'dropped' value,
Lost = sum of their last 'missing' value. Section "Loss Mechanisms under Orbital Motion" also uses the largest queue (full design vs. no
levels) and the stored data after the fill (the room that the store without levels takes).
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_files import packet_file, queue_file, scale  # noqa: E402

PACKET_COLUMNS = ["node", "time", "stored", "ids", "rtt", "dropped", "missing", "stale"]
QUEUE_COLUMNS = ["node", "time", "up", "down", "left", "right"]


def packets(path, chunksize):
    last = {}
    stored = {}
    for ch in pd.read_csv(path, header=None, names=PACKET_COLUMNS, usecols=range(8), comment="n",
                          chunksize=chunksize, dtype=np.float64):
        ch = ch.dropna()
        for n, row in ch.sort_values("time").groupby("node").last().iterrows():
            last[n] = (row.time, row.dropped, row.missing)
        tot = ch.groupby(ch.time.round(2)).stored.sum()
        for t, v in tot.items():
            stored[t] = stored.get(t, 0.0) + v
    dropped = sum(v[1] for v in last.values())
    missing = sum(v[2] for v in last.values())
    end = max(v[0] for v in last.values())
    s = pd.Series(stored).sort_index()
    plateau = float(s[s.index > end / 2].median()) if len(s) else float("nan")
    return dropped, missing, end, plateau


def largest_queue(path, chunksize):
    best = (-1.0, None, None, None)
    for ch in pd.read_csv(path, header=None, names=QUEUE_COLUMNS, usecols=range(6), comment="n",
                          chunksize=chunksize, dtype=np.float64):
        ch = ch.dropna()
        for col in ("up", "down", "left", "right"):
            i = ch[col].idxmax()
            if ch.at[i, col] > best[0]:
                best = (ch.at[i, col], int(ch.at[i, "node"]), col, ch.at[i, "time"])
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--chunksize", type=int, default=5_000_000)
    a = ap.parse_args()
    runs = []
    for f in a.folders:
        if os.path.isdir(os.path.join(f, "packet_stats")):
            runs.append(f)
        else:
            runs += sorted(os.path.join(f, d) for d in os.listdir(f) if os.path.isdir(os.path.join(f, d, "packet_stats")))
    print("table 'Ablation runs' (counts at 80 Gbit/s, i.e. x scale) and section 'Loss Mechanisms under Orbital Motion'")
    print(f"{'run':12s} {'scale':>5s} {'time [s]':>8s} {'dropped':>12s} {'lost':>12s} {'largest queue':>26s} "
          f"{'stored after the fill':>22s}")
    for r in runs:
        k = scale(r)
        dropped, missing, end, plateau = packets(packet_file(r), a.chunksize)
        q, node, col, t = largest_queue(queue_file(r), a.chunksize)
        print(f"{os.path.basename(os.path.normpath(r)):12s} {k:5g} {end:8.0f} {dropped * k:12,.0f} {missing * k:12,.0f} "
              f"{q * k:10,.0f} ({col} {node}, {t:.0f} s) {plateau * k:15,.0f} pkts")
    print("Lost = packets with no remaining copy. The difference of the stored data between two runs is the room "
          "the store takes without levels (section 'Loss Mechanisms under Orbital Motion').")


if __name__ == "__main__":
    main()
