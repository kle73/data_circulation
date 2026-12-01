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
  ld_objects.csv           traced objects reassemblable over time (measured and model), per run

Model: a copy makes H hops per lap of T seconds and survives each hop with
1 - p, so the stored copies decay at rate -ln(1 - p) H / T (T: lap). A lap
passes every satellite once and crosses the planes on the ring:
H = N + O - 1 on a Walker-Delta shell (--walker delta, default) and
H = N + 2 (O - 1) on a Walker-Star shell with its return stream (--walker star);
--hops sets H directly. An object of m fragments stored as r copies can be
reassembled with probability [1 - (1 - s)^r]^m, s = exp(-rate t). The model for
the traced objects uses each object's own age (objects are inserted during the
fill, so they are older than the time since the generation stop). With repair,
a copy is alive for 1/rate on average and missing for the mean time to repair
D, so a copy is present with probability A = 1 / (1 + rate D) and an object can
be reassembled with probability [1 - (1 - A)^r]^m.

Speed: the event file is read with pyarrow if installed (multi-threaded), with compact
dtypes, and sorted once. The traced objects and the repair times are independent per
object, so the objects are split into --jobs groups that are processed in parallel
(fork); every group walks its own events in time order with O(1) work per event.
Results are identical to the sequential version.

The lap is estimated from the run (repair estimate or round trip of the copies);
in short or very lossy runs the estimate can be off, so give --lap if known
(Starlink shell 2: 5.81 s, Iridium: 1.06 s).
"""

import argparse
import glob
import math
import multiprocessing as mp
import os
import re
import sys
import time as _time

import numpy as np
import pandas as pd

COLUMNS = [
    "run", "loss_rate", "repair", "scale", "sats", "hops", "from_s", "end_s", "lap_s",
    "copies_from", "copies_end", "decay_rate_measured", "decay_rate_model",
    "loss_rate_measured", "objects_traced", "objects_ok_end", "objects_ok_model_end", "objects_ok_model_repair",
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


EVENT_DTYPES = {"event": "category", "origin": "int64", "object": "int64", "fragment": "int32",
                "id": "int64", "direction": "int16", "generation": "int64", "node": "int32", "time": "float64"}
BIRTHS = ("insert", "second", "reinsert")
DEATHS = ("lost", "dropped", "outdated")


def read_csv_fast(path, dtypes=None):
    """pyarrow (multi-threaded) if available, else the C parser; compact dtypes for known columns."""
    header = pd.read_csv(path, nrows=0).columns
    dt = {k: v for k, v in (dtypes or {}).items() if k in header}
    try:
        import pyarrow  # noqa: F401
        return pd.read_csv(path, engine="pyarrow", dtype=dt)
    except ImportError:
        return pd.read_csv(path, dtype=dt)


# arrays shared with the forked workers (set before the pool starts)
_G = {}


def _slice(g):
    a, b = _G["bounds"][g], _G["bounds"][g + 1]
    return a, b


def _traced_worker(g):
    """Reassemblable traced objects of group g on the grid (counts), same semantics as the sequential walk."""
    a, b = _slice(g)
    if a == b:
        return np.zeros(len(_G["grid"]), dtype=np.int64)
    T = _G["time"][a:b]; E = _G["ev"][a:b]; K = _G["key"][a:b]; F = _G["fkey"][a:b]
    D = _G["direction"][a:b]; GEN = _G["generation"][a:b]
    traced = _G["traced"]
    ins = (E == _G["code"]["insert"]) & np.isin(K, traced)
    pairs = np.unique(np.stack([K[ins], F[ins]], 1), axis=0) if ins.any() else np.empty((0, 2), np.int64)
    fid_obj = dict(zip(pairs[:, 1].tolist(), pairs[:, 0].tolist()))
    keys, nfr = np.unique(pairs[:, 0], return_counts=True)
    nfrag = dict(zip(keys.tolist(), nfr.tolist()))
    good = dict.fromkeys(nfrag, 0)
    births = {_G["code"][x] for x in BIRTHS if x in _G["code"]}
    deaths = {_G["code"][x] for x in DEATHS if x in _G["code"]}
    expired = _G["code"].get("expired", -1)
    rel = np.isin(F, pairs[:, 1]) if len(pairs) else np.zeros(len(F), bool)
    T, E, F, D, GEN = T[rel].tolist(), E[rel].tolist(), F[rel].tolist(), D[rel].tolist(), GEN[rel].tolist()
    grid = _G["grid"]; ng = len(grid)
    out = np.zeros(ng, dtype=np.int64)
    alive = {}
    ok = 0
    gi = 0
    for i in range(len(T)):
        t = T[i]
        while gi < ng and t > grid[gi]:
            out[gi] = ok
            gi += 1
        e = E[i]
        f = F[i]
        s = alive.get(f)
        before = bool(s)
        if e in births:
            if s is None:
                s = alive[f] = set()
            s.add((D[i], GEN[i]))
        elif e == expired:
            if s:
                d = D[i]
                for c in [c for c in s if c[0] == d]:
                    s.discard(c)
        elif e in deaths:
            if s:
                s.discard((D[i], GEN[i]))
        else:
            continue
        after = bool(s)
        if before != after:
            o = fid_obj[f]
            if after:
                good[o] += 1
                if good[o] == nfrag[o]:
                    ok += 1
            else:
                if good[o] == nfrag[o]:
                    ok -= 1
                good[o] -= 1
    out[gi:] = ok
    return out


def _repair_worker(g):
    """Lost copies of group g and when they were detected and written again."""
    a, b = _slice(g)
    E = _G["ev"][a:b]
    c = _G["code"]
    lost, det, rei = c.get("lost", -1), c.get("detect", -1), c.get("reinsert", -1)
    m = (E == lost) | (E == det) | (E == rei)
    if not m.any():
        return []
    T = _G["time"][a:b][m].tolist(); E = E[m].tolist()
    O = _G["origin"][a:b][m].tolist(); F = _G["id"][a:b][m].tolist(); D = _G["direction"][a:b][m].tolist()
    rows, pending = [], {}
    for i in range(len(T)):
        key = (O[i], F[i], D[i])
        e = E[i]
        if e == lost:
            pending.setdefault(key, []).append([T[i], None])
        elif e == det:
            p = pending.get(key)
            if p:
                for x in p:
                    if x[1] is None:
                        x[1] = T[i]
        elif e == rei:
            p = pending.pop(key, None)
            if p:
                for l, dt in p:
                    rows.append((O[i], F[i], D[i], l, dt, T[i]))
    return rows


def prepare_events(events, jobs):
    """Sort once by time (stable), then group by object so that every group is a contiguous,
    time-ordered slice. Fills the shared arrays for the workers."""
    ev = events
    order = np.argsort(ev["time"].to_numpy(), kind="stable")
    key = (ev["origin"].to_numpy(np.int64) << 32) | ev["object"].to_numpy(np.int64)
    part = (key * 2654435761 % (2 ** 31)) % jobs
    order = order[np.argsort(part[order], kind="stable")]
    cats = ev["event"].astype("category")
    _G.clear()
    _G["code"] = {name: i for i, name in enumerate(cats.cat.categories)}
    _G["ev"] = cats.cat.codes.to_numpy()[order]
    _G["time"] = ev["time"].to_numpy(np.float64)[order]
    _G["key"] = key[order]
    _G["origin"] = ev["origin"].to_numpy(np.int64)[order]
    _G["id"] = ev["id"].to_numpy(np.int64)[order]
    # fragment key: ids may only be unique per origin
    _G["fkey"] = (_G["origin"] << 40) | _G["id"]
    _G["direction"] = ev["direction"].to_numpy(np.int64)[order]
    _G["generation"] = ev["generation"].to_numpy(np.int64)[order]
    _G["bounds"] = np.searchsorted(part[order], np.arange(jobs + 1), side="left")


def _pool(jobs):
    return mp.get_context("fork").Pool(jobs)


def traced_objects(events, start, end, step=1.0, jobs=1):
    """Fraction of the traced objects (inserted before `start`) that can be reassembled, on a grid."""
    ins = events[events.event == "insert"]
    before = ins[ins.time < start]
    objects = before.groupby(["origin", "object"], observed=True).fragment.max() + 1
    if objects.empty:
        return None, 0, None
    first = before.groupby(["origin", "object"], observed=True).time.min()
    idx = objects.index
    _G["traced"] = (idx.get_level_values(0).to_numpy(np.int64) << 32) | idx.get_level_values(1).to_numpy(np.int64)
    _G["grid"] = np.arange(start, end + step / 2, step).tolist()
    jobs_n = len(_G["bounds"]) - 1
    if jobs > 1:
        with _pool(jobs) as p:
            parts = p.map(_traced_worker, range(jobs_n))
    else:
        parts = [_traced_worker(g) for g in range(jobs_n)]
    counts = np.sum(parts, axis=0)
    out = pd.DataFrame({"time": _G["grid"], "ok": counts / len(objects)})
    return out, len(objects), pd.DataFrame({"t_insert": first.values, "m": objects.values})


def model_objects(ages, rate, times, r=2, bin_s=0.1):
    """Model fraction of the traced objects that can be reassembled at each time: every object decays
    from its own insertion time; objects are grouped by insertion time (bins of bin_s) and fragment count."""
    if ages is None or rate <= 0:
        return np.ones(len(times))
    g = ages.assign(t=(ages.t_insert / bin_s).round() * bin_s).groupby(["t", "m"]).size()
    out = np.zeros(len(times))
    for (t0, m), count in g.items():
        age = np.clip(np.asarray(times) - t0, 0, None)
        out += count * (1 - (1 - np.exp(-rate * age)) ** r) ** m
    return out / g.sum()


def repair_times(events, jobs=1):
    """Lost traced copies and when their loss was detected and the copy written again."""
    jobs_n = len(_G["bounds"]) - 1
    if jobs > 1:
        with _pool(jobs) as p:
            parts = p.map(_repair_worker, range(jobs_n))
    else:
        parts = [_repair_worker(g) for g in range(jobs_n)]
    rows = [r for part in parts for r in part]
    d = pd.DataFrame(rows, columns=["origin", "id", "direction", "lost", "detected", "reinserted"])
    return d.sort_values(["reinserted", "lost"], kind="stable").reset_index(drop=True)


def reach(events, sats):
    """Mean fraction of the satellites that saw every fragment of a traced object (seen events)."""
    seen = events[events.event == "seen"]
    if seen.empty or not sats:
        return float("nan")
    frags = events[events.event == "insert"].groupby(["origin", "object"], observed=True).id.nunique()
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
        return None, None, None, None
    t0 = _time.time()
    stats = read_csv_fast(stats_path)
    copies, total = stored_copies(stats)
    start = args.start if args.start is not None else (info["generation_stop"] or copies.index.min())
    start = int(math.ceil(start))
    end = int(copies.index.max())
    lap = args.lap if args.lap else lap_estimate(folder, stats)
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
        events = read_csv_fast(events_path, EVENT_DTYPES)
        print(f"  {os.path.basename(folder)}: {len(events):,} events read in {_time.time() - t0:.0f} s", flush=True)
        prepare_events(events, args.jobs)
        objects, n, ages = traced_objects(events, start, end, jobs=args.jobs)
        row["objects_traced"] = n
        if objects is not None:
            row["objects_ok_end"] = float(objects.ok.iloc[-1])
            curve = model_objects(ages, model_rate, objects.time.values, args.copies)
            objects["model"] = curve
            row["objects_ok_model_end"] = float(curve[-1])
        ttr = repair_times(events, jobs=args.jobs)
        if len(ttr):
            t = ttr.reinserted - ttr.lost
            row["ttr_median_s"] = float(t.median())
            row["ttr_p90_s"] = float(t.quantile(0.9))
            row["detect_median_s"] = float((ttr.detected - ttr.lost).median())
            if objects is not None and model_rate > 0:
                a = 1.0 / (1.0 + model_rate * float(t.mean()))
                row["objects_ok_model_repair"] = float(np.mean((1 - (1 - a) ** args.copies) ** ages.m.values))
            ttr.insert(0, "run", row["run"])
        row["reach_mean"] = reach(events, sats)
        print(f"  {os.path.basename(folder)}: done in {_time.time() - t0:.0f} s", flush=True)
    return row, (copies, start, model_rate), objects, ttr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--from", dest="start", type=float, help="start of the decay [s] (default: generation stop)")
    ap.add_argument("--out", help="output folder")
    ap.add_argument("--walker", choices=["delta", "star"], default="delta",
                    help="constellation type for the hops per lap (Starlink: delta, Iridium: star)")
    ap.add_argument("--hops", type=int, help="hops per lap H (default: from --walker)")
    ap.add_argument("--lap", type=float, help="lap [s] for the model (default: estimated from the run)")
    ap.add_argument("--copies", type=int, default=2, help="copies per object r (default 2)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="parallel workers (default: all cores)")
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
    if objects:
        pd.concat([obj.assign(run=name, loss_rate=row["loss_rate"], repair=row["repair"])
                   for name, (row, obj) in sorted(objects.items())]).to_csv(
            os.path.join(out, "ld_objects.csv"), index=False)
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
            line, = ax.plot(obj.time, obj.ok, label=f"p={row['loss_rate']:g}, {row['repair']}")
            if row["repair"] == "none" and "model" in obj:
                ax.plot(obj.time, obj.model, ":", color=line.get_color())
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