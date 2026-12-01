#!/usr/bin/env python3
"""Figure "Lossy-link runs" of the paper: traced objects that can be reassembled over time, without and with
repair, per loss rate; also prints the values of section "Decay and Repair".

Usage: python3 analysis/fig_repair.py --dir <folder written by analysis/loss_decay.py (the batch folder)>

Inputs (outputs of loss_decay.py):
  loss_decay_summary.csv   end values per run (always used)
  ld_objects.csv           measured curves per run (used if present; otherwise only the end values)
  ld_ttr.csv               times to repair (mean used for the repair model; else --ttr)
Model: each object decays from its own insertion time (insertion uniform over [0, from_s]);
with repair, a copy is present with probability 1 / (1 + rate * mean time to repair).
"""
import argparse, os
import numpy as np
import pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLORS = {1e-5: "#2a78d6", 1e-4: "#eb6834", 1e-3: "#1baa7d", 1e-2: "#8a5cd1"}   # fixed per loss rate
INK, INK2, GRID = "#000000", "#1a1a1a", "#dcdbd5"
plt.rcParams.update({"font.family": "serif", "font.size": 7, "axes.edgecolor": "#5a5955",
                     "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2,
                     "axes.labelcolor": INK, "text.color": INK, "mathtext.fontset": "cm"})


def model(t, rate, ins_end, m=10, r=2):
    ins = np.linspace(0, ins_end, 301)
    age = np.clip(t[:, None] - ins[None, :], 0, None)
    return ((1 - (1 - np.exp(-rate * age)) ** r) ** m).mean(axis=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--lap", type=float, default=5.81)
    ap.add_argument("--hops", type=int, default=755)
    ap.add_argument("--m", type=int, default=10)
    ap.add_argument("--ttr", type=float, help="mean time to repair [s] if ld_ttr.csv is missing")
    ap.add_argument("--tmax", type=float, default=280)
    ap.add_argument("--model", action="store_true", help="also draw the model curves")
    ap.add_argument("--min-end", type=float, default=0.005,
                    help="leave out runs without repair that end below this fraction (decayed within seconds)")
    args = ap.parse_args()

    summ = pd.read_csv(os.path.join(args.dir, "loss_decay_summary.csv"))
    curves = os.path.join(args.dir, "ld_objects.csv")
    curves = pd.read_csv(curves) if os.path.exists(curves) else None
    ttr_path = os.path.join(args.dir, "ld_ttr.csv")
    ttr = args.ttr
    if ttr is None and os.path.exists(ttr_path):
        d = pd.read_csv(ttr_path, usecols=["lost", "reinserted"])
        ttr = float((d.reinserted - d.lost).mean())

    fig, ax = plt.subplots(figsize=(3.5, 1.4), layout="constrained")
    ins_end = float(summ.from_s.min())
    MODEL = "#6b6a66"
    for p in sorted(summ.loss_rate.unique()):
        col = COLORS.get(p, "grey")
        rate = -np.log(1 - p) * args.hops / args.lap
        for _, row in summ[summ.loss_rate == p].iterrows():
            rep = row.repair != "none"
            end_ok = (float(curves[curves.run == row.run].ok.iloc[-1])
                      if curves is not None and (curves.run == row.run).any() else row.objects_ok_end)
            if not rep and end_ok < args.min_end and p >= 1e-3:
                continue                                   # gone within seconds: stated in the caption
            # model: decay without repair, steady level with repair (thin, neutral)
            if not args.model:
                pass
            elif rep:
                level = row.get("objects_ok_model_repair")
                if level != level and ttr:
                    a = 1 / (1 + rate * ttr)
                    level = (1 - (1 - a) ** 2) ** args.m
                if level == level:
                    ax.plot([ins_end, row.end_s], [level] * 2, ":", color=MODEL, lw=0.8, zorder=2)
            else:
                tt = np.linspace(ins_end, row.end_s, 300)
                ax.plot(tt, model(tt, rate, ins_end, args.m), ":", color=MODEL, lw=0.8, zorder=2)
            # measured
            if curves is not None and (curves.run == row.run).any():
                c = curves[curves.run == row.run]
                x, y = c.time.values, c.ok.values
            else:
                x, y = np.array([row.end_s]), np.array([row.objects_ok_end])
            ax.plot(x, y, ls="-" if rep else (0, (3, 1.5)), color=col, lw=1.3 if rep else 1.0, zorder=3)
            # direct label at the end of the curves that stay above zero
            # end value from the curve itself (the summary may be from an older analysis)
            v = (float(y[-1]) if curves is not None and len(y) > 1 else row.objects_ok_end) * 100
            if v >= 1:
                txt = f"{v:.2f}%" if v > 99 else f"{v:.1f}%"
                below = rep and 50 < v < 99        # keep clear of the full-store line
                low = v < 10                       # above the curves near zero
                off = (3, -5) if below else (3, 0)
                if low:
                    mid = len(x) // 2                  # above the middle of the curve, clear of the others
                    ax.annotate(txt, (x[mid], y[mid]), xytext=(0, 3), textcoords="offset points", ha="center",
                                va="bottom", fontsize=6, color=INK2)
                    continue
                ax.annotate(txt, (x[-1], y[-1]), xytext=off, textcoords="offset points", ha="left",
                            va="top" if below else ("bottom" if low else "center"), fontsize=6, color=INK2,
                            arrowprops=dict(arrowstyle="-", lw=0.5, color=INK2, shrinkA=1, shrinkB=1.5)
                            if low else None)
    ax.set_xlim(ins_end - 2, args.tmax + 30); ax.set_ylim(-0.02, 1.04)
    ax.set_xlabel("time [s]", labelpad=1); ax.set_ylabel("reassemblable")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v*100:.0f}%"))
    ax.set_yticks([0, 0.5, 1]); ax.set_xticks([30, 100, 150, 200, 250])
    ax.grid(axis="y", color=GRID, lw=0.5); ax.set_axisbelow(True)
    for s_ in ("top", "right"): ax.spines[s_].set_visible(False)
    h = [plt.Line2D([], [], alpha=0, label="$p$:")]
    h += [plt.Line2D([], [], color=COLORS[p], lw=1.3, label=f"$10^{{{int(np.log10(p))}}}$")
          for p in sorted(summ.loss_rate.unique()) if p in COLORS]
    h += [plt.Line2D([], [], color=INK2, lw=1.3, label="repair"),
          plt.Line2D([], [], color=INK2, lw=1.0, ls=(0, (3, 1.5)), label="no repair")]
    if args.model:
        h.append(plt.Line2D([], [], color=MODEL, lw=0.8, ls=":", label="model"))
    fig.legend(handles=h, loc="outside upper center", ncol=len(h), fontsize=5.6, frameon=False,
               handlelength=1.5, handletextpad=0.3, columnspacing=0.7)
    fig.savefig(os.path.join(args.dir, "repair.pdf")); fig.savefig(os.path.join(args.dir, "repair.png"), dpi=300)
    print("written repair.pdf/png")
    report(summ, curves)


def report(summ, curves):
    """Values of section "Decay and Repair" (decay and repair), one line per run."""
    print("\nsection 'Decay and Repair': per run (objects: m-packet objects that can be reassembled at the end of the run)")
    print(f"{'run':6s} {'p':>7s} {'repair':8s} {'decay rate meas./model':>24s} {'objects end':>12s} "
          f"{'model':>7s} {'TTR median':>11s} {'reach':>6s}")
    for _, r in summ.sort_values(["repair", "loss_rate"]).iterrows():
        end = r.objects_ok_end
        if curves is not None and (curves.run == r.run).any():
            end = float(curves[curves.run == r.run].ok.iloc[-1])
        rep = r.repair != "none"
        model = r.get("objects_ok_model_repair") if rep else r.get("objects_ok_model_end")
        dev = (r.decay_rate_measured / r.decay_rate_model - 1) * 100 if r.decay_rate_model else float("nan")
        dec = f"{r.decay_rate_measured:.4g}/{r.decay_rate_model:.4g} ({dev:+.2f}%)" if not rep else "-"
        ttr = f"{r.ttr_median_s:.2f} s" if rep and r.get("ttr_median_s") == r.get("ttr_median_s") else "-"
        print(f"{r.run:6s} {r.loss_rate:7.0e} {r.repair:8s} {dec:>24s} {100 * end:11.2f}% "
              f"{100 * model if model == model else float('nan'):6.2f}% {ttr:>11s} {r.get('reach_mean', float('nan')):6.3f}")
    print("copies stored at the end relative to the start: "
          + ", ".join(f"{r.run} {r.copies_end / r.copies_from:.3f}" for _, r in summ.iterrows()
                      if r.copies_from == r.copies_from and r.copies_from))


if __name__ == "__main__":
    main()
