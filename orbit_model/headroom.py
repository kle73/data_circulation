"""Contraction backlog per relocation period from the orbits alone (figure "Contraction backlog per relocation period", section "Headroom").

A ring sits at position k (one satellite per plane). During a relocation period every ring ISL
that shortens pushes R*dL/c packets into the queue behind it (eq. 2). The backlog of an ISL at
the end of a period is its peak length minus its current length. The ring moves to k-1 when
  per-link:    every ring ISL is shorter than the corresponding ISL one position lower (eq. 4)
  ring-level:  the ring as a whole is no longer than the ring one position lower (condition (i))
with at least 0.3 relocation periods between relocations. The first (partial) period is dropped.
Walker-Star ring totals count the return stream, which crosses the same ISLs.
"""
import argparse
import numpy as np
from constellation import IRIDIUM, STARLINK70, STARLINK53, KUIPER, Const
from numbers_common import PKT_PER_KM


def run(c, rule, periods=6, dt=0.5):
    npair = c.O - 1 if c.star else c.O
    L, ok, lat = c.interplane(0.0)
    k = int(np.argmin(np.where(lat[0] >= 0, lat[0], 99)))   # ring just past the equator in plane 0
    t, t0, switches, rec = 0.0, 0.0, [], []
    peak = L[:npair, k % c.K].copy()
    while t < periods * c.Tp * 1.6 and len(switches) < periods:
        L, ok, lat = c.interplane(t)
        cur, new = L[:npair, k % c.K], L[:npair, (k - 1) % c.K]
        peak = np.maximum(peak, cur)
        fire = np.all(cur < new) if rule == "per-link" else cur.sum() <= new.sum()
        if t - t0 > 0.3 * c.Tp and fire:
            rec.append(peak - cur)
            switches.append(t)
            k -= 1
            t0 = t
            peak = L[:npair, k % c.K].copy()
        t += dt
    rec = np.array(rec[1:])
    per_isl = rec.max(axis=0)
    mult = 2 if c.star else 1
    return dict(dL=per_isl, gap=np.diff(switches).mean(),
                B_max=per_isl.max() * PKT_PER_KM,
                B_ring=rec.sum(axis=1).max() * mult * PKT_PER_KM)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="headroom_model.csv")
    args = ap.parse_args()
    rows = []
    print(f"{'shell':14s} {'rule':10s} {'T_rel':>6s} {'gap':>6s} {'dL per ISL [km]':>16s} {'largest':>8s} {'ring':>8s}")
    shells = [IRIDIUM, Const("Iridium f=1", 780, 86.4, 6, 11, 1, True), STARLINK70, STARLINK53, KUIPER]
    for c in shells:
        for rule in ("per-link", "ring-level"):
            r = run(c, rule)
            print(f"{c.name:14s} {rule:10s} {c.Tp:6.0f} {r['gap']:6.0f} {r['dL'].min():7.0f}-{r['dL'].max():<7.0f}"
                  f" {r['B_max']:8,.0f} {r['B_ring']:8,.0f}")
            rows.append((c.name, rule, c.Tp, r['dL'].min(), r['dL'].max(), r['B_max'], r['B_ring']))
    with open(args.csv, "w") as f:
        f.write("shell,rule,T_rel_s,dL_min_km,dL_max_km,largest_pkts,ring_pkts\n")
        for row in rows:
            f.write(",".join(str(round(v, 1)) if isinstance(v, float) else str(v) for v in row) + "\n")
