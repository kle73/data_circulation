#!/usr/bin/env python3
"""
Loss and decay runs: decay of the stored copies, objects that can still be
reassembled, time to repair, reach of the circulation.

Usage:
  python3 analysis/loss_decay.py <run folder | batch folder> ... [--from T] [--window W] [--out DIR]

A run folder is the --outDir of one run (it holds std_out.txt, repair/ and
packet_stats/); a batch folder holds several run folders (run_loss_decay.sh).

Reads per run
  std_out.txt                          satellites, scale, loss rate, repair mode, generation stop
  repair/copy_statsS<run>.csv          copies per satellite and second (CopyMonitor)
  repair/copy_eventsS<run>.csv         events of the traced objects (--traceEvery, --traceSeen)
  packet_stats/experiment4/packet_statisticsS<run>.txt   mean round trip of the copies (lap)
  packet_stats/experiment4/link_lossS<run>.csv            measured loss rate

Writes into --out (default: the batch folder, or the run folder)
  loss_decay_summary.csv   one line per run (see COLUMNS)
  ld_copies.png/.pdf       stored copies over time, relative to --from, with the model
  ld_objects.png/.pdf      traced objects that can be reassembled over time
  ld_ttr.csv               one line per repaired traced copy: lost, detected, reinserted

Model: a copy makes H hops per lap of T seconds and survives each hop with
1 - p, so the stored copies decay at rate -ln(1 - p) H / T (T: lap). A lap
passes every satellite once and crosses the planes on the ring:
H = N + O - 1 on a Walker-Delta shell (--walker delta, default) and
H = N + 2 (O - 1) on a Walker-Star shell with its return stream (--walker star);
--hops sets H directly. An object of m fragments stored as r copies can be
reassembled with probability [1 - (1 - s)^r]^m, s = exp(-rate t).
"""

import argparse
import glob
import math
import os
import re
import sys

import numpy as np
import pandas as pd

COLUMNS = [
    "run", "loss_rate", "repair", "scale", "sats", "hops", "from_s", "end_s", "lap_s",
    "copies_from", "copies_end", "decay_rate_measured", "decay_rate_model",
    "loss_rate_measured", "objects_traced", "objects_ok_end", "objects_ok_model_end",
    "detected", "false_detected", "reinserted", "false_reinserted", "reinserted_per_s_full_size",
    "ttr_median_s", "ttr_p90_s", "detect_median_s", "reach_mean",
]


def one(folder, pattern):
    files = sorted(glob.glob(os.path.join(folder, pattern)))
    return files[0] if files else None


def parse_std_out(folder):
    info = {"sats": None, "orbits": None, "scale": 1, "loss_rate": 0.0, "repair": "none", "generation_stop": None}
    path = os.path.join(folder, "std_out.txt")
    if not os.path.exists(path):
        return info
    text = open(path, errors="replace").read()
    m = re.search(r"total=(\d+)", text)
    if m:
        info["sats"] = int(m.group(1))
    m = re.search(r"orbits=(\d+)", text)
    if m:
        info["orbits"] = int(m.group(1))
    m = re.search(r"scaled down by (\d+)", text)
    if m:
        info["scale"] = int(m.group(1))
    m = re.search(r"link loss rate ([0-9.eE+-]+)", text)
    if m:
        info["loss_rate"] = float(m.group(1))
    m = re.search(r"copy repair: (\w+)", text)
    if m:
        info["repair"] = m.group(1)
    m = re.search(r"generation stop: no new objects after ([0-9.eE+-]+) s", text)
    if m:
        info["generation_stop"] = float(m.group(1))
    return info


def stored_copies(stats):
    """Stored copies over time (sum over the satellites of the cumulative counters)."""
    s = stats.copy()
    s["second_t"] = s["time"].round().astype(int)
    total = s.groupby("second_t")[["inserted", "second", "reinserted", "lost", "dropped", "deleted"]].sum()
    copies = total.inserted + total.second + total.reinserted - total.lost - total.dropped - total.deleted
    return copies, total


def lap_estimate(folder, stats):
    """Lap [s]: the repair's estimate if there is one, else the mean round trip of the copies."""
    if stats is not None and (stats.lap_up > 0).any():
        return float(np.median(pd.concat([stats.lap_up[stats.lap_up > 0], stats.lap_down[stats.lap_down > 0]])))
    path = one(folder, "packet_stats/experiment4/packet_statisticsS*.txt")
    if path:
        p = pd.read_csv(path, header=None, names=["node", "time", "in_system", "ids", "rtt", "dropped",
                                                  "missing", "stale"])
        p = p[p.rtt < 10.0]  # 10.0: not measured yet
        if len(p):
            return float(p.rtt.median())
    return float("nan")


def measured_loss(folder):
    path = one(folder, "packet_stats/experiment4/link_lossS*.csv")
    if not path:
        return float("nan")
    d = pd.read_csv(path)
    last = d.sort_values("time").groupby("node").last()
    total = last.lost.sum() + last.arrived.sum()
    return last.lost.sum() / total if total else float("nan")


def traced_objects(events, start, end, step=1.0):
    """Fraction of the traced objects (inserted before `start`) that can be reassembled, on a grid."""
    ev = events.sort_values("time", kind="stable")
    inserted = ev[ev.event.isin(["insert"])]
    objects = inserted[inserted.time < start].groupby(["origin", "object"]).fragment.max() + 1
    if objects.empty:
        return None, 0
    keys = set(objects.index)
    ev = ev[[k in keys for k in zip(ev.origin, ev.object)]]
    alive = {}  # (origin, object, id) -> set of (direction, generation)
    grid = np.arange(start, end + step / 2, step)
    out = []
    gi = 0
    births = {"insert", "second", "reinsert"}
    deaths = {"lost", "dropped", "outdated"}

    def ok_fraction():
        good = 0
        for (origin, obj), m in objects.items():
            if all(alive.get((origin, obj, fid)) for fid in frag_ids[(origin, obj)]):
                good += 1
        return good / len(objects)

    frag_ids = {}
    for row in ev[ev.event == "insert"].itertuples():
        frag_ids.setdefault((row.origin, row.object), set()).add(row.id)
    for row in ev.itertuples():
        while gi < len(grid) and row.time > grid[gi]:
            out.append((grid[gi], ok_fraction()))
            gi += 1
        key = (row.origin, row.object, row.id)
        copy = (row.direction, row.generation)
        if row.event in births:
            alive.setdefault(key, set()).add(copy)
        elif row.event == "expired":
            # an expired copy is deleted whatever its generation
            alive[key] = {c for c in alive.get(key, set()) if c[0] != row.direction}
        elif row.event in deaths:
            alive.get(key, set()).discard(copy)
    while gi < len(grid):
        out.append((grid[gi], ok_fraction()))
        gi += 1
    return pd.DataFrame(out, columns=["time", "ok"]), len(objects)


def repair_times(events):
    """Lost traced copies and when their loss was detected and the copy written again."""
    ev = events.sort_values("time", kind="stable")
    rows = []
    pending = {}
    for row in ev.itertuples():
        key = (row.origin, row.id, row.direction)
        if row.event == "lost":
            pending.setdefault(key, []).append([row.time, None])
        elif row.event == "detect" and key in pending:
            for p in pending[key]:
                if p[1] is None:
                    p[1] = row.time
        elif row.event == "reinsert" and key in pending:
            for lost, detect in pending.pop(key):
                rows.append((row.origin, row.id, row.direction, lost, detect, row.time))
    return pd.DataFrame(rows, columns=["origin", "id", "direction", "lost", "detected", "reinserted"])


def reach(events, sats):
    """Mean fraction of the satellites that saw every fragment of a traced object (seen events)."""
    seen = events[events.event == "seen"]
    if seen.empty or not sats:
        return float("nan")
    frags = events[events.event == "insert"].groupby(["origin", "object"]).id.nunique()
    per = seen.groupby(["origin", "object", "node"]).id.nunique().reset_index()
    per = per.merge(frags.rename("n").reset_index(), on=["origin", "object"])
    full = per[per.id == per.n].groupby(["origin", "object"]).node.nunique()
    full = full.reindex(frags.index, fill_value=0)
    return float(((full + 1) / sats).clip(upper=1.0).mean())  # + 1: the origin has its object


def analyse(folder, args):
    info = parse_std_out(folder)
    stats_path = one(folder, "repair/copy_statsS*.csv")
    if not stats_path:
        print(f"{folder}: no repair/copy_statsS*.csv (run with --copyStats)")
        return None, None, None
    stats = pd.read_csv(stats_path)
    copies, total = stored_copies(stats)
    start = args.start if args.start is not None else (info["generation_stop"] or copies.index.min())
    start = int(math.ceil(start))
    end = int(copies.index.max())
    lap = lap_estimate(folder, stats)
    sats = info["sats"] or stats.node.nunique()
    orbits = info["orbits"] or 1
    hops = args.hops or (sats + 2 * (orbits - 1) if args.walker == "star" else sats + orbits - 1)
    p = info["loss_rate"]
    model_rate = -math.log(1 - p) * hops / lap if p > 0 and lap == lap else 0.0
    window = copies[(copies.index >= start) & (copies.index <= end)]
    measured_rate = float("nan")
    if len(window) > 2 and (window > 0).all():
        slope = np.polyfit(window.index.values, np.log(window.values.astype(float)), 1)[0]
        measured_rate = -slope
    last = total.iloc[-1]
    row = dict(run=os.path.basename(os.path.normpath(folder)), loss_rate=p, repair=info["repair"],
               scale=info["scale"], sats=sats, hops=hops, from_s=start, end_s=end, lap_s=lap,
               copies_from=int(copies.get(start, np.nan)) if start in copies.index else None,
               copies_end=int(copies.iloc[-1]), decay_rate_measured=measured_rate, decay_rate_model=model_rate,
               loss_rate_measured=measured_loss(folder))
    last_stats = stats.sort_values("time").groupby("node").last()
    for c in ["detected", "false_detected", "reinserted", "false_reinserted"]:
        row[c] = int(last_stats[c].sum())
    duration = max(end - start, 1)
    reinserted_window = total.reinserted.get(end, 0) - total.reinserted.get(start, 0)
    row["reinserted_per_s_full_size"] = reinserted_window * info["scale"] / duration

    objects = None
    events_path = one(folder, "repair/copy_eventsS*.csv")
    ttr = None
    if events_path:
        events = pd.read_csv(events_path)
        objects, n = traced_objects(events, start, end)
        row["objects_traced"] = n
        if objects is not None:
            row["objects_ok_end"] = float(objects.ok.iloc[-1])
            m = int(events[events.event == "insert"].groupby(["origin", "object"]).fragment.max().median()) + 1
            s = math.exp(-model_rate * (end - start))
            row["objects_ok_model_end"] = (1 - (1 - s) ** 2) ** m
        ttr = repair_times(events)
        if len(ttr):
            t = ttr.reinserted - ttr.lost
            row["ttr_median_s"] = float(t.median())
            row["ttr_p90_s"] = float(t.quantile(0.9))
            row["detect_median_s"] = float((ttr.detected - ttr.lost).median())
            ttr.insert(0, "run", row["run"])
        row["reach_mean"] = reach(events, sats)
    return row, (copies, start, model_rate), objects, ttr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--from", dest="start", type=float, help="start of the decay [s] (default: generation stop)")
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--walker", choices=["delta", "star"], default="delta",
                    help="constellation type for the hops per lap (Starlink: delta, Iridium: star)")
    ap.add_argument("--hops", type=int, help="hops per lap H (default: from --walker)")
    args = ap.parse_args()

    runs = []
    for f in args.folders:
        if os.path.exists(os.path.join(f, "std_out.txt")):
            runs.append(f)
        else:
            runs += sorted(d for d in glob.glob(os.path.join(f, "*")) if os.path.exists(os.path.join(d, "std_out.txt")))
    if not runs:
        sys.exit("no run folders found")
    out = args.out or (args.folders[0] if len(args.folders) == 1 else ".")
    os.makedirs(out, exist_ok=True)

    rows, curves, objects, ttrs = [], {}, {}, []
    for folder in runs:
        row, curve, obj, ttr = analyse(folder, args)
        if row is None:
            continue
        rows.append(row)
        curves[row["run"]] = (row, curve)
        if obj is not None:
            objects[row["run"]] = (row, obj)
        if ttr is not None and len(ttr):
            ttrs.append(ttr)
    summary = pd.DataFrame(rows).reindex(columns=COLUMNS)
    summary.to_csv(os.path.join(out, "loss_decay_summary.csv"), index=False)
    if ttrs:
        pd.concat(ttrs).to_csv(os.path.join(out, "ld_ttr.csv"), index=False)
    with pd.option_context("display.width", 200, "display.max_columns", 30):
        print(summary.to_string(index=False))

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib missing: no plots")
        return
    fig, ax = plt.subplots(figsize=(5, 3.2))
    for name, (row, (copies, start, rate)) in sorted(curves.items()):
        c = copies[copies.index >= start]
        if c.empty or c.iloc[0] <= 0:
            continue
        line, = ax.plot(c.index - start, c.values / c.iloc[0], label=f"p={row['loss_rate']:g}, {row['repair']}")
        if rate > 0 and row["repair"] == "none":
            t = np.linspace(0, c.index.max() - start, 50)
            ax.plot(t, np.exp(-rate * t), ":", color=line.get_color())
    ax.set_xlabel("time after the generation stop [s]")
    ax.set_ylabel("stored copies (relative)")
    ax.legend(fontsize=7)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, f"ld_copies.{ext}"), dpi=150)
    if objects:
        fig, ax = plt.subplots(figsize=(5, 3.2))
        for name, (row, obj) in sorted(objects.items()):
            ax.plot(obj.time, obj.ok, label=f"p={row['loss_rate']:g}, {row['repair']}")
        ax.set_xlabel("time [s]")
        ax.set_ylabel("traced objects reassemblable")
        ax.set_ylim(0, 1.02)
        ax.legend(fontsize=7)
        fig.tight_layout()
        for ext in ("png", "pdf"):
            fig.savefig(os.path.join(out, f"ld_objects.{ext}"), dpi=150)
    print(f"written: {out}/loss_decay_summary.csv and ld_*.png/pdf")


if __name__ == "__main__":
    main()
