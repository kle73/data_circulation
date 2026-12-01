#!/usr/bin/env python3
"""
Contraction backlog of the ring ISLs of an Iridium (Walker-Star) run per relocation period: Table "Contraction of the up-ring ISLs" of the
paper (Iridium rows, measured columns). Reads only queue_statisticsS<run>.csv; no console output is needed.

Usage (from ns-3.45/):
  python3 analysis/ring_backlog_table.py <queue_statisticsS<run>.csv> [--ring up|down]
         [--switches 527,1075] [--level 4000] [--scale 8] [--skip 10]

Paper (table "Contraction of the up-ring ISLs", up-ring, the full period between the two up-ring relocations):
  main run (per-link):      --ring up --switches 527,1075 --scale 8   -> period [527, 1075) s, columns "per-link"
  ring-level run:           --ring up --switches 329,877  --scale 8   -> period [329, 877) s, columns "ring-level"
The first period of every ring is partial (it starts with the run) and is printed as well.

Where the backlog sits. A shortening ISL delivers the stream slightly faster than it was sent, and the
surplus piles up in the queue the receiving satellite forwards it into: the queue BEHIND the ISL, not the
one that feeds it. Planes p = 0..5 count from the seam-left orbit (plane 0 = satellites 55-65, plane
p >= 1 = satellites 11(p-1) .. 11(p-1)+10); ring(p) is the ring satellite of plane p during the period.
For the ISL between planes p and p+1:

  up ring (the forward stream runs right, plane 0 -> 5; the return runs left, 5 -> 0)
    forward  up queue of ring(p+1) above the level       the copies enter orbit p+1 there
    return   left queue of ring(p), p >= 1                the return passes on to the left
             up queue of ring(0) above the level, p = 0   the return ends and enters orbit 0
  down ring (the forward stream runs left, plane 5 -> 0; the return runs right, 0 -> 5)
    forward  down queue of ring(p) above the level
    return   right queue of ring(p+1), p+1 <= 4
             down queue of ring(5) above the level, p+1 = 5

The right queues of the up-ring satellites and the left queues of the down-ring satellites are fed by an
in-orbit ISL, whose length does not change: they hold the delay-matching placeholders of the last switch,
never Doppler backlog.

Ring satellites: the row of epoch 0 (constellation-config.cc, Iridium: up 62 8 19 30 41 52, down 57 3 14
25 36 47, planes 0..5) moves one position down its orbit at every switch of that ring. The period that
ends at the k-th switch of --switches belongs to epoch k-1 and starts at the switch before it (the first
period at the start of the run). Default switch times: those of the main run (per-link condition, no
margin: up 527 and 1075 s, down 250 and 798 s; orbit_model/orbit_contraction.py computes them); give
--switches if a run differs.

Value: the maximum of the queue in [start + skip, end), skipping the switch that starts the period (or the
fill at the start of the run). The backlog grows during the whole period, so this is its size right before
the switch; the time of the maximum is printed to check it. The level is
subtracted from the storage queues (up, down): F = 4000 packets at full size (--level, scaled down with
--scale like the simulator does); as a check, the median storage queue of all satellites in the last
second of the period is printed, it should be the level (+1). A maximum of at least 100 packets that the
queue holds for 0.5 s or longer is marked "flat": the queue may have hit its limit, and the value is then a
lower bound. Counts are given in full-size packets (multiplied by --scale).
"""

import argparse

import pandas as pd

SATS_PER_ORBIT = 11
ORBITS = 6
ROW0 = {"up": [62, 8, 19, 30, 41, 52], "down": [57, 3, 14, 25, 36, 47]}  # epoch 0, planes 0..5
SWITCHES = {"up": "527,1075", "down": "250,798"}
COLUMNS = ["node", "time", "up", "down", "left", "right"]
FLAT_SAMPLES = 50  # 0.5 s of 10-ms samples at the maximum: possibly at the queue limit
FLAT_MIN = 100  # ... unless the maximum is this small [packets in the file]: small counts repeat anyway


def ring_sat(ring, plane, epoch):
    """Ring satellite of `plane` in `epoch`: the row moves one position down its orbit per switch."""
    orbit, position = divmod(ROW0[ring][plane], SATS_PER_ORBIT)
    return orbit * SATS_PER_ORBIT + (position - epoch) % SATS_PER_ORBIT


def isl_queues(ring, p, epoch):
    """(forward, return) queues of the ISL p-(p+1): (satellite, column, storage queue)."""
    last = ORBITS - 1
    if ring == "up":
        forward = (ring_sat(ring, p + 1, epoch), "up", True)
        back = (ring_sat(ring, p, epoch), "left", False) if p >= 1 else (ring_sat(ring, 0, epoch), "up", True)
    else:
        forward = (ring_sat(ring, p, epoch), "down", True)
        back = ((ring_sat(ring, p + 1, epoch), "right", False) if p + 1 < last
                else (ring_sat(ring, last, epoch), "down", True))
    return forward, back


def scale_down(count, scale):
    """SatelliteForwardingApp::ScaleDown: a count of the full-size run in a run scaled down by `scale`."""
    return max(1, (count + scale // 2) // scale)


def read(path, windows, needed):
    """The samples of the needed satellites in the windows, and of all satellites in the last second of each
    window (level check)."""
    parts = []
    for chunk in pd.read_csv(path, usecols=COLUMNS, chunksize=2_000_000):
        keep = pd.Series(False, index=chunk.index)
        for start, end, _ in windows:
            in_window = (chunk.time >= start) & (chunk.time < end)
            keep |= in_window & chunk.node.isin(needed)
            keep |= (chunk.time >= end - 1.0) & (chunk.time < end)
        parts.append(chunk[keep])
    data = pd.concat(parts) if parts else pd.DataFrame(columns=COLUMNS)
    return data.sort_values(["node", "time"], kind="stable")


def peak(data, sat, column, start, end):
    """(maximum, time of the maximum, samples at the maximum) of a queue in [start, end)."""
    q = data[(data.node == sat) & (data.time >= start) & (data.time < end)]
    if q.empty:
        return None
    values = q[column]
    top = values.max()
    return top, float(q.time[values.idxmax()]), int((values == top).sum())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("queue_file", help="queue_statisticsS<run>.csv")
    ap.add_argument("--ring", choices=["up", "down"], default="up")
    ap.add_argument("--switches", help="switch times of the ring [s], comma-separated "
                    "(default: main run, up 527,1075, down 250,798)")
    ap.add_argument("--level", type=int, default=4000, help="level F of the storage queues, full size [packets]")
    ap.add_argument("--scale", type=int, default=1, help="--scale of the run")
    ap.add_argument("--skip", type=float, default=10.0,
                    help="leave out the first seconds of a period (the switch that starts it, the fill at the "
                         "start of the run) [s]")
    args = ap.parse_args()

    switches = [float(s) for s in (args.switches or SWITCHES[args.ring]).split(",")]
    # period k ends at switch k and belongs to epoch k; the first starts with the run
    periods = [(0.0 if k == 0 else switches[k - 1], switches[k], k) for k in range(len(switches))]
    windows = [(start + args.skip, end, k) for start, end, k in periods]
    level = scale_down(args.level, args.scale)
    needed = {sat for _, _, epoch in periods for p in range(ORBITS - 1)
              for sat, _, _ in isl_queues(args.ring, p, epoch)}
    data = read(args.queue_file, windows, needed)
    if data.empty:
        raise SystemExit("no samples in the periods: check --switches")
    storage = "up" if args.ring == "up" else "down"

    for (start, end, epoch), (first, _, _) in zip(periods, windows):
        sats = " ".join(str(ring_sat(args.ring, p, epoch)) for p in range(ORBITS))
        print(f"{args.ring} ring, period [{start:.1f}, {end:.1f}) s, epoch {epoch}, ring satellites of planes 0-5: "
              f"{sats}; level {level} packets{f' (scale {args.scale})' if args.scale > 1 else ''}")
        print(f"backlog = maximum in [{first:.1f}, {end:.1f}) s minus the level for storage queues, full-size "
              f"packets; the queue and the time of the maximum in brackets")
        print(f"{'ISL':5s} {'forward':>9s}  {'(queue, time)':24s} {'return':>9s}  (queue, time)")
        rows = []
        for p in range(ORBITS - 2, -1, -1):  # 4-5 ... 0-1
            cells = []
            for sat, column, is_storage in isl_queues(args.ring, p, epoch):
                found = peak(data, sat, column, first, end)
                if found is None:
                    cells.append((None, f"no data for {column} {sat}", False))
                    continue
                top, at, flat = found
                backlog = (top - level if is_storage else top) * args.scale
                flat = flat >= FLAT_SAMPLES and backlog / args.scale >= FLAT_MIN
                cells.append((backlog, f"{column} {sat}, {at:.2f} s", flat))
            text = []
            for value, where, flat in cells:
                number = "n/a" if value is None else f"{value:,.0f}"
                text.append(f"{number:>9s}  ({where}){' flat' if flat else ''}")
            print(f"{p}-{p + 1:<3d} {text[0]:35s} {text[1]}")
            rows.append((p, cells))

        last = data[(data.time >= end - 1.0) & (data.time < end)]
        median = last.groupby("node")[storage].mean().median() if not last.empty else float("nan")
        print(f"check: median {storage} queue of all satellites in [{end - 1:.1f}, {end:.1f}) s: {median:,.1f} "
              f"(level {level})")

        def tex(cell):
            value, _, flat = cell
            if value is None:
                return ""
            number = f"{int(value / 100 + 0.5) * 100:,}"  # half up
            return f"$>${number}" if flat else number

        print("LaTeX rows (rounded to 100; fill in the shortening):")
        for p, (forward, back) in rows:
            columns = f"{tex(forward)} & {tex(back)} & &" if args.ring == "up" else f"& & {tex(forward)} & {tex(back)}"
            print(f"    {p}--{p + 1} & & {columns} \\\\")
        print()


if __name__ == "__main__":
    main()
