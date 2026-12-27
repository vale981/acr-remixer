# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A statistical model of rally roads, learnt from real stages.

The game's stages follow real rally roads. Their centrelines give what a
generated road should be like: each corner's curvature profile (its entry,
apex and exit, with the real road's irregularity), the stretches between
corners (with their gentle bends) and how often the next corner turns the
other way. A generated road is drawn from these: a real straight, then a
real corner of the severity the corner mix asks for, mirrored to the side
the direction statistics pick, its radius varied a little (its turn angle
kept). Learnt on the player's install at build time, from the stages of
the host's own location (Wales' forest roads differ from Sweden's): no
game data goes into the repository.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

K_ON = 1.0 / 300.0  # 1/m: a corner from here (radius 300 m)
GRADE_CHUNK_M = 300.0  # the real height profiles are drawn in stretches of this length
K_OFF = 1.0 / 1000.0  # 1/m: its ramps run out to here
MIN_TURN = np.radians(12.0)  # less is a kink in a straight


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) of the True runs."""
    d = np.diff(np.r_[0, mask.astype(np.int8), 0])
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


@dataclass
class RoadModel:
    corners: list  # curvature profiles (1/m every ds m), each turning left
    severity: np.ndarray  # per corner, 1 (hairpin-ish) to 6 (fast), from its tightest radius
    straights: list  # curvature between corners (1/m every ds m), as found
    alternate: float  # share of corners turning the other way than the one before
    ds: float = 2.0
    source: str = ""
    grades: list = None  # the real roads' grade (rise per metre every ds m) in GRADE_CHUNK_M stretches

    @classmethod
    def from_routes(cls, routes, ds: float = 2.0, source: str = "") -> RoadModel:
        from scipy.ndimage import gaussian_filter1d

        from ..geometry import curvature, resample
        from .synth import SEVERITY_RADIUS

        corners, sev, straights, signs_all, grades = [], [], [], [], []
        edges = [r[1] for r in sorted(SEVERITY_RADIUS.items())]  # (lo, hi) per severity
        n_chunk = int(GRADE_CHUNK_M / ds)
        for route in routes:
            P = resample(np.asarray(route, np.float64), ds)
            if len(P) < 20:
                continue
            # the height profile: its grade (smoothed over ~10 m: the routes'
            # heights are surveyed every few metres), in stretches
            g = np.gradient(gaussian_filter1d(P[:, 2], 5.0 / ds), ds)
            for a in range(0, len(g) - n_chunk + 1, n_chunk // 2):  # (half overlapping)
                grades.append(g[a : a + n_chunk].copy())
            k = gaussian_filter1d(curvature(P), 2.0)
            runs = _runs(np.abs(k) > K_ON)
            # same-side runs a few metres apart are one corner (a tightening one)
            merged = []
            for a, b in runs:
                if merged and a - merged[-1][1] <= 3 and np.sign(k[a]) == np.sign(k[merged[-1][0]]):
                    merged[-1] = (merged[-1][0], b)
                else:
                    merged.append((a, b))
            found = []
            for a, b in merged:
                sgn = np.sign(k[a:b].sum())
                prev_end = found[-1][1] if found else 0
                while a > prev_end and k[a - 1] * sgn > K_OFF:
                    a -= 1
                while b < len(k) and k[b] * sgn > K_OFF:
                    b += 1
                if abs(k[a:b].sum() * ds) < MIN_TURN:
                    continue
                found.append((a, b))
            for j, (a, b) in enumerate(found):
                prof = k[a:b] * np.sign(k[a:b].sum())
                corners.append(prof)
                r_min = 1.0 / max(float(prof.max()), 1e-6)
                s_ = next((i + 1 for i, (_lo, hi) in enumerate(edges) if r_min < hi), len(edges))
                sev.append(s_)
                signs_all.append(np.sign(k[a:b].sum()))
                if j + 1 < len(found):
                    straights.append(k[b : found[j + 1][0]].copy())
            signs_all.append(0.0)  # no pair across routes
        pairs = [(x, y) for x, y in zip(signs_all, signs_all[1:]) if x and y]
        alt = float(np.mean([x != y for x, y in pairs])) if pairs else 0.7
        if not corners:
            raise ValueError("no corners found in the routes")
        return cls(corners, np.asarray(sev), straights or [np.zeros(20)], alt, ds, source, grades)

    def grade_plan(self, n: int, rng) -> np.ndarray | None:
        """A grade profile (rise per metre, n values ds m apart) of real
        stretches one after another, each as it was or run backwards
        (uphill turned downhill), the joins smoothed. None without any."""
        if not self.grades:
            return None
        from scipy.ndimage import gaussian_filter1d

        out = []
        while sum(len(x) for x in out) < n:
            g = self.grades[rng.integers(len(self.grades))]
            out.append(-g[::-1] if rng.random() < 0.5 else g)
        return gaussian_filter1d(np.concatenate(out)[:n], 10.0 / self.ds)

    def stats(self) -> str:
        n = len(self.corners)
        st = np.array([len(s) * self.ds for s in self.straights])
        by = np.bincount(self.severity, minlength=7)[1:]
        gr = ""
        if self.grades:
            ga = np.abs(np.concatenate(self.grades))
            gr = f", grades {np.median(ga):.1%} median ({np.percentile(ga, 90):.1%} 90th)"
        return (
            f"{n} corners (severity 1-6: {'/'.join(str(int(x)) for x in by)}), straights {np.median(st):.0f} m "
            f"median ({np.percentile(st, 90):.0f} m 90th), {self.alternate:.0%} turn the other way"
            + gr
            + (f"; from {self.source}" if self.source else "")
        )

    def plan(self, length: float, rng, mix: dict | None = None, vary: float = 0.1) -> np.ndarray:
        """Curvature (1/m, + = left) every ds m over `length` m: real
        straights and real corners in turn, the corners' severities drawn
        from `mix` ({severity: weight}; the model's own shares if None)."""
        n = int(length / self.ds)
        sevs = np.arange(1, 7)
        have = np.array([(self.severity == s).any() for s in sevs])
        w = (
            np.array([float((mix or {}).get(int(s), 0.0)) for s in sevs])
            if mix
            else np.bincount(self.severity, minlength=7)[1:].astype(float)
        )
        w = np.where(have, w, 0.0)
        if w.sum() <= 0:
            w = have.astype(float)
        w /= w.sum()
        out, last = [], 1.0
        while sum(len(x) for x in out) < n:
            st = self.straights[rng.integers(len(self.straights))]
            out.append(st * (1.0 if rng.random() < 0.5 else -1.0))
            s_ = rng.choice(sevs, p=w)
            pool = np.flatnonzero(self.severity == s_)
            prof = self.corners[pool[rng.integers(len(pool))]]
            d = -last if rng.random() < self.alternate else last
            last = d
            f = rng.uniform(1.0 - vary, 1.0 + vary)  # radius x f, length x f: the same turn
            m = max(int(round(len(prof) * f)), 2)
            out.append(d * np.interp(np.linspace(0, len(prof) - 1, m), np.arange(len(prof)), prof) / f)
        return np.concatenate(out)[:n]


def location_of(level: str) -> str:
    """'WalesS4HafrenSouth' -> 'Wales' (the rally the stage belongs to)."""
    import re

    m = re.match(r"([A-Za-z]+?)S\d", level)
    return m.group(1) if m else level


def model_for(fs, level: str, ds: float = 2.0) -> RoadModel:
    """The model of the stages of `level`'s location (all of them, both
    directions are the same road: forward routes only)."""
    from ..extract.real import find_levels, load_wp_source

    loc = location_of(level)
    names = sorted({p.rsplit("/", 1)[-1][:-5] for p in find_levels(fs)})
    stages = [n for n in names if location_of(n) == loc and "ServicePark" not in n and n != loc]
    routes = []
    for n in stages or [level]:
        try:
            routes.append(np.asarray(load_wp_source(fs, n).stage.points, np.float64))
        except Exception:  # noqa: BLE001 (a level whose route isn't found: skip it)
            continue
    return RoadModel.from_routes(routes, ds, source=", ".join(stages or [level]))
