"""figure "Contraction backlog per relocation period": contraction backlog per relocation period, per-link vs ring-level timing."""
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, numpy as np, itertools
from matplotlib.ticker import FuncFormatter, FixedLocator, NullLocator

BLUE, ORANGE, INK, INK2, GRID = "#2a78d6", "#eb6834", "#000000", "#1a1a1a", "#dcdbd5"
plt.rcParams.update({"font.family": "serif", "font.size": 7.5, "axes.edgecolor": "#5a5955",
  "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK,
  "text.color": INK, "legend.frameon": False})
kfmt = FuncFormatter(lambda v, _: f"{v/1000:g}k" if v >= 1000 else f"{v:g}")

# Model values from headroom.py (headroom_model.csv). Iridium is shown with measured values (Walker-Star results
# depend strongly on the phasing): fullest entry queue and ring total (forward + return stream) of the up-ring,
# per-link from the main run, ring-level from the ring-level run (ring_backlog_table.py, table "Contraction of the up-ring ISLs" of the paper);
# contraction backlog only, without the merge transient.
import csv
def load(path="headroom_model.csv"):
    m = {}
    for r in csv.DictReader(open(path)):
        m[(r["shell"], r["rule"])] = (float(r["largest_pkts"]), float(r["ring_pkts"]))
    return m
M = load()
row = lambda name, No: (name, No, M[(name, "per-link")][0], M[(name, "ring-level")][0],
                        M[(name, "per-link")][1], M[(name, "ring-level")][1], False)
S = [("Iridium", 11, 15960, 7624, 100312, 38248, False),
     row("Starlink 70°", 20), row("Starlink 53°", 22), row("Kuiper", 34)]
for s_ in S: print(f"{s_[0]:14s} largest {s_[2]:8,.0f} -> {s_[3]:8,.0f}   ring {s_[4]:9,.0f} -> {s_[5]:9,.0f}")
METRICS = [("largest ISL backlog", 2, 3, 0), ("ring total", 4, 5, 1)]

def style(ax, grid="x"):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(True, axis=grid, color=GRID, lw=0.5); ax.set_axisbelow(True)
    ax.tick_params(length=2, which="both")

def check_overlap(fig, name):
    fig.canvas.draw(); r = fig.canvas.get_renderer()
    texts = [t for t in fig.findobj(matplotlib.text.Text) if t.get_visible() and t.get_text().strip()
             and not (t.axes is not None and not t.axes.axison and 'mathdefault' in t.get_text())]
    boxes = [(t.get_text(), t.get_window_extent(r).expanded(1.02, 1.05)) for t in texts]
    bad = [(a[0], b[0]) for a, b in itertools.combinations(boxes, 2) if a[1].overlaps(b[1])]
    W, H = fig.bbox.width, fig.bbox.height
    out = [b[0] for b in boxes if b[1].x0 < 0 or b[1].y0 < 0 or b[1].x1 > W or b[1].y1 > H]
    print(f"{name}: overlaps={bad} clipped={out}")

def legend(fig, y=1.0):
    h = [plt.Line2D([], [], marker="o", ls="", color=ORANGE, ms=4.5, label="per-link timing"),
         plt.Line2D([], [], marker="o", ls="", color=BLUE, ms=4.5, label="ring-level timing")]
    fig.legend(handles=h, loc="upper center", ncol=2, fontsize=6.8, bbox_to_anchor=(0.5, y))

rows = [f"{s[0]}  ({s[1]})" for s in S]

# ---------------- A: horizontal dumbbell (Cleveland dot plot)
def opt_a():
    fig, axes = plt.subplots(1, 2, figsize=(3.5, 1.42), sharey=True, layout="constrained")
    for ax, (title, ip, ir, k) in zip(axes, METRICS):
        for i, s in enumerate(S):
            y = len(S) - 1 - i; a, b = s[ip], s[ir]
            ax.plot([b, a], [y, y], color="#77766f", lw=0.9)
            ax.scatter([b], [y], s=24, color=BLUE, edgecolor="white", lw=0.6, zorder=3)
            ax.scatter([a], [y], s=24, color=ORANGE, edgecolor="white", lw=0.6, zorder=5)
        ax.set_xscale("log"); ax.xaxis.set_major_formatter(kfmt); ax.xaxis.set_minor_locator(NullLocator())
        ax.set_title(title, fontsize=7.2, pad=1.5); style(ax, "x")
        ax.set_yticks(range(len(S))); ax.set_yticklabels(rows[::-1]); ax.set_ylim(-0.45, len(S) - 0.55)
    axes[0].xaxis.set_major_locator(FixedLocator([300, 1000, 3000, 10000, 30000])); axes[0].set_xlim(180, 30000)
    axes[1].xaxis.set_major_locator(FixedLocator([3000, 10000, 30000, 100000])); axes[1].set_xlim(2000, 200000)
    fig.supxlabel("packets at 80 Gbit/s (log)", fontsize=6.8)
    fig.get_layout_engine().set(h_pad=0.01, hspace=0.0)
    legend(fig, 1.17)
    check_overlap(fig, "A"); fig.savefig("headroom_sweep.png", dpi=300, bbox_inches="tight", pad_inches=0.02); fig.savefig("headroom_sweep.pdf", bbox_inches="tight", pad_inches=0.02)

# ---------------- B: arrow plot with reduction factor

if __name__ == "__main__":
    opt_a()
