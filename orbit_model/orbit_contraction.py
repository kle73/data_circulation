#!/usr/bin/env python3
"""Ring ISL geometry of the simulated constellations, from the same TLE files as the simulator (SGP4).

Computes, for the Iridium and the Starlink shell 2 run, without any simulation output:
  * the relocation times of the per-link condition (eq. 4: every old ring ISL no longer than the new one),
    rounded up to whole seconds as in the simulator (section "Setup": Iridium down 250/798 s, up 527/1075 s;
    Starlink up 141/430 s, down 148/436 s);
  * the ring-level trigger (condition (i): new ring no shorter than the old one) and how much earlier it
    holds (section "Relocation Timing": about 197 s), and the rate at which the ring length difference changes at the
    per-link trigger (section "P3: Relocation Timed by the Orbits": about 11 km/s, i.e. about 0.1 s per km of position error);
  * the contraction of every ring ISL within a relocation period and the predicted backlog R*dL/c
    (table "Contraction of the up-ring ISLs", columns dL and R dL/c; section "Headroom");
  * the change of ring length for the early-start runs (table "Down-ring relocations started early": Sum dL for 60, 140, 220 s early);
  * the length changes of in-plane ISLs (section "Setup": in-plane ISLs keep the total length of a plane).

Usage:  python3 model/orbit_contraction.py [--tle-dir scratch/satellite-simulation-data]
Requires numpy and sgp4 (pip install sgp4).
"""
import argparse
import os

import numpy as np
from sgp4.api import Satrec

from numbers_common import PKT_PER_KM


def load(path):
    """SGP4 records in file order (= simulator node ids); also returns the header line if any."""
    lines = [l.rstrip() for l in open(path) if l.strip()]
    sats, i = [], 0
    while i < len(lines):
        if lines[i].startswith("1 ") and i + 1 < len(lines) and lines[i + 1].startswith("2 "):
            sats.append(Satrec.twoline2rv(lines[i], lines[i + 1])); i += 2
        else:
            i += 1
    return sats


def propagate(sats, t):
    jd, fr = sats[0].jdsatepoch, sats[0].jdsatepochF
    X = np.zeros((len(t), len(sats), 3))
    for k, s in enumerate(sats):
        _, r, _ = s.sgp4_array(np.full(len(t), jd), np.full(len(t), fr) + t / 86400)
        X[:, k] = r
    return X


def lengths(X, links):
    return np.stack([np.linalg.norm(X[:, a] - X[:, b], axis=1) for a, b in links], 1)


# ---- ring definitions (constellation-config.cc); ring links in ISL order 0-1, 1-2, ...
def iridium_ring(ring, e):
    row0 = {"up": [62, 8, 19, 30, 41, 52], "down": [57, 3, 14, 25, 36, 47]}[ring]
    row = [(s // 11) * 11 + (s % 11 - e) % 11 for s in row0]
    return list(zip(row[:-1], row[1:]))


def starlink_ring(ring, e, O=36, NO=20):
    x = (-e) % NO if ring == "up" else (10 - e) % NO
    links = [(o * NO + x, (o + 1) * NO + x) for o in range(O - 1)]
    links += [((O - 1) * NO + x, (x + 1) % NO)] if ring == "up" else [((O - 1) * NO + (x - 1) % NO, x)]
    return links


def first_true(t, cond, after):
    idx = np.where(cond & (t > after))[0]
    return t[idx[0]] if len(idx) else np.nan


def analyse(name, X, t, ringfn, star):
    print(f"\n=== {name}")
    for ring in ("up", "down"):
        L = [lengths(X, ringfn(ring, e)) for e in range(3)]
        # per-link trigger e -> e+1: every old ring ISL no longer than the new one; at least 10 s after the last one
        sw, last = [], 5.0
        for e in range(2):
            ts = first_true(t, np.all(L[e] <= L[e + 1], axis=1), last + 10)
            sw.append(ts); last = ts
        swr = [float(np.ceil(s)) for s in sw]
        d = L[1].sum(1) - L[0].sum(1)
        i = np.searchsorted(t, sw[0])
        rate = (d[i + 4] - d[i - 4]) / (t[i + 4] - t[i - 4])
        print(f"{ring}-ring per-link triggers: {sw[0]:.2f}, {sw[1]:.2f} s -> relocations at {swr[0]:.0f}, {swr[1]:.0f} s")
        if star:   # the ring-level run is Iridium only
            rl = first_true(t, d >= 0, 5.0)
            print(f"  ring-level trigger (condition (i)) of the first relocation: {rl:.2f} s, {sw[0] - rl:.0f} s earlier")
        print(f"  d/dt(new - old ring length) at the per-link trigger: {rate:.1f} km/s "
              f"({1 / abs(rate):.2f} s per km of position error)")
        # contraction per ISL within the full period [swr0, swr1): peak length minus length at the end
        m = (t >= swr[0]) & (t < swr[1])
        Lm = L[1][m]
        dl = Lm.max(0) - Lm[-1]
        streams = 2 if star else 1
        tag = "planes" if star else "orbits"
        print(f"  full period [{swr[0]:.0f}, {swr[1]:.0f}) s, contraction per ring ISL ({tag} 0-1, 1-2, ...) [km]: "
              + " ".join(f"{v:.0f}" for v in dl))
        print(f"    largest: {dl.max():.0f} km -> {dl.max() * PKT_PER_KM:,.0f} packets; "
              f"ring: {dl.sum():,.0f} km -> {dl.sum() * PKT_PER_KM:,.0f} packets per stream"
              + (f" ({streams} streams on Walker-Star)" if star else ""))
        if star and ring == "down":
            for early in (60, 140, 220):
                j = np.searchsorted(t, swr[0] - early)
                print(f"  early start {early} s (at {t[j]:.0f} s): Sum dL = {d[j]:+,.0f} km, "
                      f"predicted change of the queues -2R SumdL/c = {-2 * d[j] * PKT_PER_KM:+,.0f} packets "
                      f"(limited to the backlog held); violated ISLs: {int((L[0][j] > L[1][j]).sum())}")


def inplane(name, X, O, NO):
    rng, worst, plane_sum = 0.0, 0.0, 0.0
    for o in range(O):
        L = lengths(X, [(o * NO + k, o * NO + (k + 1) % NO) for k in range(NO)])
        rng = max(rng, np.ptp(L, 0).max())
        worst = max(worst, (np.maximum.accumulate(L, 0) - L).max())
        plane_sum = max(plane_sum, np.ptp(L.sum(1)))
    print(f"\n{name} in-plane ISLs: length varies by up to {rng:.1f} km, a link shortens by up to {worst:.1f} km "
          f"({worst * PKT_PER_KM:.0f} packets); the total length of a plane varies by {plane_sum * 1000:.0f} m")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tle-dir", default=os.path.join(here, "..", "scratch", "satellite-simulation-data"))
    a = ap.parse_args()
    print(f"packets per km at 80 Gbit/s: {PKT_PER_KM:.2f}")

    t = np.arange(0, 1300, 0.25)
    Xi = propagate(load(os.path.join(a.tle_dir, "tle-iridium.txt")), t)
    analyse("Iridium (Walker-Star 66/6)", Xi, t, iridium_ring, star=True)
    inplane("Iridium", Xi, 6, 11)

    t = np.arange(0, 600, 0.25)
    Xs = propagate(load(os.path.join(a.tle_dir, "tle-starlink.txt")), t)
    analyse("Starlink shell 2 (Walker-Delta 720/36)", Xs, t, starlink_ring, star=False)


if __name__ == "__main__":
    main()
