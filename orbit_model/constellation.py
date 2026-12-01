"""Idealized Walker geometry (circular orbits, no J2) and +Grid ISL lengths."""
import numpy as np

RE = 6371.0            # km
MU = 398600.4418       # km^3/s^2
C = 299792.458         # km/s


class Const:
    """Walker shell gamma: N/O/f with O planes of K satellites.

    star=True: Walker-Star (planes over 180 deg, no cross-seam ISLs), else Walker-Delta (360 deg).
    latmax: inter-plane ISLs are off if either end is above this latitude [deg].
    """

    def __init__(self, name, alt, inc, O, K, f, star, latmax=60.0):
        self.name, self.alt, self.inc = name, alt, np.radians(inc)
        self.O, self.K, self.f, self.star, self.latmax = O, K, f, star, latmax
        self.r = RE + alt
        self.n = np.sqrt(MU / self.r ** 3)
        self.T = 2 * np.pi / self.n          # orbital period [s]
        self.Tp = self.T / K                 # relocation period [s]

    def pos(self, t):
        O, K = self.O, self.K
        span = np.pi if self.star else 2 * np.pi
        raan = np.arange(O)[:, None] * span / O
        u = self.n * t + 2 * np.pi * np.arange(K)[None, :] / K + 2 * np.pi * self.f * np.arange(O)[:, None] / (O * K)
        ci, si = np.cos(self.inc), np.sin(self.inc)
        x = self.r * (np.cos(raan) * np.cos(u) - np.sin(raan) * np.sin(u) * ci)
        y = self.r * (np.sin(raan) * np.cos(u) + np.cos(raan) * np.sin(u) * ci)
        z = self.r * np.sin(u) * si
        P = np.stack([x, y, z], -1)
        return P, np.degrees(np.arcsin(z / self.r))

    def interplane(self, t):
        """Length [km] of ISL (p,k)-(p+1,k) and whether it is usable (latitude limit, seam)."""
        P, lat = self.pos(t)
        Pn = np.roll(P, -1, 0)
        latn = np.roll(lat, -1, 0)
        if not self.star:                     # Walker-Delta: last plane connects shifted by f
            Pn[-1] = np.roll(P[0], -self.f, 0)
            latn[-1] = np.roll(lat[0], -self.f, 0)
        L = np.linalg.norm(P - Pn, axis=-1)
        ok = (np.abs(lat) < self.latmax) & (np.abs(latn) < self.latmax)
        if self.star:
            ok[-1] = False                    # no cross-seam ISLs
        return L, ok, lat


# shells used in the paper (figure "Contraction backlog per relocation period"); Iridium phasing f=2 as in the runs' TLE set is an assumption
IRIDIUM = Const("Iridium", 780, 86.4, 6, 11, 2, True)
STARLINK70 = Const("Starlink 70°", 570, 70, 36, 20, 1, False)
STARLINK53 = Const("Starlink 53°", 550, 53, 72, 22, 1, False)
KUIPER = Const("Kuiper", 630, 51.9, 34, 34, 1, False)
