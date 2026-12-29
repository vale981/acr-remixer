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
    # per sample weights (None: all alike): a blend of rallies (blend()) gives
    # each rally its share whatever its number of corners
    corner_w: np.ndarray = None
    straight_w: np.ndarray = None
    grade_w: np.ndarray = None

    @classmethod
    def blend(cls, parts: list) -> RoadModel:
        """One model of several: parts = [(RoadModel, weight)]. Each part's
        straights, corners and height stretches together carry its weight;
        the direction changes are its weighted mean."""
        parts = [(m, float(w)) for m, w in parts if w > 0]
        if not parts:
            raise ValueError("road model blend: no part with a weight above 0")
        tot = sum(w for _m, w in parts)

        def each(items, w):
            return np.full(len(items), w / tot / max(len(items), 1))

        return cls(
            corners=[c for m, _w in parts for c in m.corners],
            severity=np.concatenate([m.severity for m, _w in parts]),
            straights=[s for m, _w in parts for s in m.straights],
            alternate=sum(m.alternate * w for m, w in parts) / tot,
            ds=parts[0][0].ds,
            source=", ".join(f"{m.source} x{w / tot:.2f}" for m, w in parts),
            grades=[g for m, _w in parts for g in (m.grades or [])],
            corner_w=np.concatenate([each(m.corners, w) for m, w in parts]),
            straight_w=np.concatenate([each(m.straights, w) for m, w in parts]),
            grade_w=np.concatenate([each(m.grades or [], w) for m, w in parts]),
        )

    @staticmethod
    def _pick(rng, idx: np.ndarray, w: np.ndarray | None) -> int:
        """One of idx, by the weights w (over all samples; None: alike)."""
        if w is None:
            return int(idx[rng.integers(len(idx))])
        p = w[idx]
        return int(rng.choice(idx, p=p / p.sum()))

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
            g = self.grades[self._pick(rng, np.arange(len(self.grades)), self.grade_w)]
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
        step = self.stepper(mix, vary)
        out, last = [], 1.0
        while sum(len(x) for x in out) < n:
            piece, last = step(rng, last)
            out.append(piece)
        return np.concatenate(out)[:n]

    def stepper(self, mix: dict | None = None, vary: float = 0.1):
        """step(rng, last) -> (curvature of a real straight and the real
        corner after it, that corner's direction): one step of plan(), the
        corner turning the other way than `last` (+1/-1) with the stages'
        own probability. Generated roads are built of these steps."""
        sevs = np.arange(1, 7)
        have = np.array([(self.severity == s).any() for s in sevs])
        w = (
            np.array([float((mix or {}).get(int(s), 0.0)) for s in sevs])
            if mix
            else np.bincount(self.severity, weights=self.corner_w, minlength=7)[1:].astype(float)
        )
        w = np.where(have, w, 0.0)
        if w.sum() <= 0:
            w = have.astype(float)
        w /= w.sum()

        def step(rng, last):
            st = self.straights[self._pick(rng, np.arange(len(self.straights)), self.straight_w)]
            st = st * (1.0 if rng.random() < 0.5 else -1.0)
            s_ = rng.choice(sevs, p=w)
            pool = np.flatnonzero(self.severity == s_)
            prof = self.corners[self._pick(rng, pool, self.corner_w)]
            d = -last if rng.random() < self.alternate else last
            f = rng.uniform(1.0 - vary, 1.0 + vary)  # radius x f, length x f: the same turn
            m = max(int(round(len(prof) * f)), 2)
            corner = d * np.interp(np.linspace(0, len(prof) - 1, m), np.arange(len(prof)), prof) / f
            return np.concatenate([st, corner]), d

        return step


def location_of(level: str) -> str:
    """'WalesS4HafrenSouth' -> 'Wales' (the rally the stage belongs to)."""
    import re

    m = re.match(r"([A-Za-z]+?)S\d", level)
    return m.group(1) if m else level


def parse_weights(spec: str) -> dict:
    """'wales:0.7,montecarlo:0.3' -> {'wales': 0.7, 'montecarlo': 0.3}
    (location names in lower case; a name alone weighs 1)."""
    out = {}
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        name, _, w = part.partition(":")
        try:
            out[name.lower()] = float(w) if w else 1.0
        except ValueError:
            raise ValueError(f"road model: {part!r} (use location:weight, e.g. wales:0.7)") from None
        if out[name.lower()] < 0:
            raise ValueError(f"road model: {part!r}: weights are 0 or more")
    return out


def rally_locations(fs) -> list[str]:
    """The rallies with stages: Alsace, Greece, MonteCarlo, Sweden, Wales."""
    from ..extract.real import find_levels

    names = {p.rsplit("/", 1)[-1][:-5] for p in find_levels(fs)}
    return sorted({location_of(n) for n in names if location_of(n) != n})


def model_for(fs, level: str, ds: float = 2.0, weights: dict | None = None) -> RoadModel:
    """The model of the stages of `level`'s location (all of them, both
    directions are the same road: forward routes only); with weights
    ({location: weight}, parse_weights), a blend of those locations'."""
    if weights:
        known = {loc.lower(): loc for loc in rally_locations(fs)}
        bad = sorted(set(weights) - set(known))
        if bad:
            raise ValueError(f"road model: unknown location {', '.join(bad)} (known: {', '.join(sorted(known))})")
        return RoadModel.blend([(model_for(fs, known[k] + "S0", ds), w) for k, w in sorted(weights.items()) if w > 0])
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
