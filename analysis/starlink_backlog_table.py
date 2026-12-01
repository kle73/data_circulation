#!/usr/bin/env python3
"""
Contraction backlog of the 36 entry queues of the Starlink shell 2 (Walker-Delta 720/36) rings per
relocation period, for table "Contraction of the up-ring ISLs" of the paper (Starlink rows, measured column: the up-ring in the full period [141, 430) s)
and section "Headroom". Counterpart of
ring_backlog_table.py (Iridium); reads only queue_statisticsS<run>.csv.

Usage (from ns-3.45/):
  python3 analysis/starlink_backlog_table.py <queue_statisticsS<run>.csv> --scale 10 \
      --switches-up 141,430 --switches-down 148,436 [--level 4000] [--skip 10]

Geometry (constellation-config.cc, routing-ring-switch-walker-delta.cc). Satellite id = 20*orbit + position.
Epoch e (after e relocations of that ring) has its exits at position x = -e (up) and 10 - e (down), mod 20.
  up ring    ring ISLs (o,x)->(o+1,x), kink (35,x)->(0,x+1); up copies cross o -> o+1.
             The backlog of an ISL sits in the up queue of the satellite that receives over it: (o+1,x),
             and (0,x+1) for the kink ISL.
  down ring  ring ISLs (o,x)-(o+1,x), kink (35,x-1)-(0,x); down copies cross o+1 -> o.
             The backlog sits in the down queue of (o,x), and of (35,x-1) for the kink ISL.
Value: maximum of the queue in [start + skip, end) minus the level (F = 4000 at full size, scaled down like
the simulator), in full-size packets. As a check the script also lists the 36 storage queues of that direction
with the largest maxima; they should be the entry queues.
Periods: [0, s1), [s1, s2), [s2, end of data). The first is partial (the store fills until about 27 s), the
last ends with the run, so only [s1, s2) is a full relocation period.
"""
import argparse

import numpy as np
import pandas as pd

O, NO = 36, 20
COLUMNS = ["node", "time", "up", "down", "left", "right"]


def entry_queues(ring, epoch):
    """Satellite ids of the 36 entry queues, in ISL order 0-1, 1-2, ..., 34-35, kink."""
    if ring == "up":
        x = (-epoch) % NO
        sats = [(o + 1) * NO + x for o in range(O - 1)] + [0 * NO + (x + 1) % NO]
    else:
        x = (10 - epoch) % NO
        sats = [o * NO + x for o in range(O - 1)] + [(O - 1) * NO + (x - 1) % NO]
    return sats


def scale_down(count, scale):
    return max(1, (count + scale // 2) // scale)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("queue_file")
    ap.add_argument("--switches-up", required=True, help="up-ring relocation times [s], e.g. 141,430")
    ap.add_argument("--switches-down", required=True, help="down-ring relocation times [s], e.g. 148,436")
    ap.add_argument("--scale", type=int, default=1)
    ap.add_argument("--level", type=int, default=4000)
    ap.add_argument("--skip", type=float, default=10.0)
    ap.add_argument("--chunksize", type=int, default=5_000_000)
    a = ap.parse_args()

    sw = {"up": [float(s) for s in a.switches_up.split(",")],
          "down": [float(s) for s in a.switches_down.split(",")]}
    # running per-node maxima per (ring, period); also the time of the maximum and the run end
    windows = {}
    for ring, s in sw.items():
        edges = [0.0] + s + [np.inf]
        windows[ring] = [(edges[k] + a.skip, edges[k + 1], k) for k in range(len(edges) - 1)]
    best = {(r, k): np.full(O * NO, -np.inf) for r in sw for _, _, k in windows[r]}
    when = {(r, k): np.zeros(O * NO) for r in sw for _, _, k in windows[r]}
    tmax = 0.0
    for ch in pd.read_csv(a.queue_file, usecols=COLUMNS, chunksize=a.chunksize):
        tmax = max(tmax, float(ch.time.max()))
        for ring in sw:
            for lo, hi, k in windows[ring]:
                c = ch[(ch.time >= lo) & (ch.time < hi)]
                if c.empty:
                    continue
                idx = c.groupby("node")[ring].idxmax()
                rows = c.loc[idx.values]
                n = rows.node.to_numpy(int); v = rows[ring].to_numpy(float); t = rows.time.to_numpy(float)
                better = v > best[(ring, k)][n]
                best[(ring, k)][n[better]] = v[better]; when[(ring, k)][n[better]] = t[better]

    level = scale_down(a.level, a.scale)
    print(f"Starlink shell 2, level {level} packets (scale {a.scale}); counts in full-size packets; run ends at {tmax:.1f} s")
    for ring in sw:
        for lo, hi, k in windows[ring]:
            hi_s = min(hi, tmax)
            b = (best[(ring, k)] - level) * a.scale
            ent = entry_queues(ring, k)
            eb = b[ent]
            kind = "partial first period (fill)" if k == 0 else ("full period" if hi < np.inf else "partial, ends with the run")
            print(f"\n{ring} ring, epoch {k}, maximum in [{lo:.1f}, {hi_s:.1f}) s ({kind})")
            if not np.isfinite(eb).all():
                print("  no data for some entry queues")
                continue
            j = int(np.argmax(eb))
            print(f"  fullest entry queue: {eb[j]:,.0f} packets ({ring} {ent[j]}, ISL {'kink' if j == O - 1 else f'{j}-{j + 1}'},"
                  f" at {when[(ring, k)][ent[j]]:.2f} s)")
            print(f"  ring total (36 entry queues): {eb.sum():,.0f} packets; median entry queue {np.median(eb):,.0f}")
            print("  per ISL 0-1 .. 34-35, kink: " + " ".join(f"{v:.0f}" for v in eb))
            top = np.argsort(b)[::-1][:O]
            missing = sorted(set(ent) - set(top.tolist()))
            print(f"  check: the 36 largest {ring} queues are the entry queues"
                  + ("" if not missing else f" EXCEPT {len(missing)} (e.g. {missing[:5]}); largest other: "
                     + ", ".join(f"{n}: {b[n]:,.0f}" for n in top if n not in ent)[:200]))
            others = np.delete(b, ent)
            print(f"  other {ring} queues: max {others.max():,.0f}, median {np.median(others):,.0f} above the level")


if __name__ == "__main__":
    main()
