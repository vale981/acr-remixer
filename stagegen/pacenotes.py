# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-FileCopyrightText: 2026 iceone88
# SPDX-License-Identifier: GPL-3.0-or-later AND MIT

"""Pacenote generation from centreline geometry.

Used for connectors, reversed segments, and to fake 'original' notes for test
stages. The scale is a common 1-6 (6 = fastest) system keyed on minimum radius.
Real ACR notes should be carried over wherever a segment is used forwards;
see Segment.pacenotes().
"""

from __future__ import annotations

import numpy as np

from .geometry import arclength, curvature, grade, smooth
from .model import Pacenote

# (max radius in m, call)
SCALE = [(15, "hairpin"), (25, "1"), (40, "2"), (60, "3"), (90, "4"), (140, "5"), (250, "6")]
CORNER_K = 1 / 250  # anything tighter than R250 is a corner
CUE_LEAD = 40.0  # trigger the call this far before the corner starts
# a crest: the grade dropping faster than this per metre (1/vertical radius;
# 0.0018 calls about as many as the game's own notes on Hafren South, North,
# Elatia and Bollene: 46 of 58; 0.0025 called 19)
CREST_VC = 0.0018
# a jump: a crest sharper than this (Vargasen and Fredriksberg call 11 jumps
# where 0.005 finds 13; the other stages, without jumps, none)
JUMP_VC = 0.005
# distance calls the co-driver has (tokens Dist40 ... Dist350 in the game's tables)
DISTS = (40, 50, 60, 70, 80, 90, 100, 130, 150, 170, 200, 250, 300, 350)


def _call(radius: float) -> str:
    for r, name in SCALE:
        if radius <= r:
            return name
    return "6"


def _beside(points, station, section, half, s0, s1):
    """(inside ditch, outside ditch) of a corner from the cross-section:
    section(s (R,), lat (R, C)) -> height above the route line (lat > 0:
    left of the direction of travel), half(s) -> the road's half width."""
    ss = np.arange(s0, s1 + 1e-6, 5.0)
    if len(ss) < 2:
        ss = np.array([s0, s1])
    P = np.c_[[np.interp(ss, station, points[:, k]) for k in range(2)]].T
    d = np.gradient(P, axis=0)
    dd = np.gradient(d, axis=0)
    turn = float(np.sum(d[:, 0] * dd[:, 1] - d[:, 1] * dd[:, 0]))  # > 0: turning left
    inner = 1.0 if turn > 0 else -1.0
    h = np.asarray(half(ss), float)[:, None]
    off = np.array([0.0, 1.5, 3.0, 4.5])[None, :]
    out = []
    for side in (inner, -inner):
        D = np.asarray(section(ss, side * (h + off)), float)
        X = D[:, 1:] - D[:, :1]
        drop = np.full(len(ss), np.nan)  # (unknown where nothing beside the road is known)
        known = np.isfinite(X).any(axis=1)
        if known.any():
            drop[known] = np.nanmin(X[known], axis=1)
        out.append(drop)
    din, dout = out
    ok_in, ok_out = np.isfinite(din), np.isfinite(dout)
    ditch_in = ok_in.sum() >= 2 and np.mean(din[ok_in] < -0.6) >= 0.4
    ditch_out = ok_out.sum() >= 2 and np.mean(dout[ok_out] < -1.0) >= 0.4
    return bool(ditch_in), bool(ditch_out)


def generate(points: np.ndarray, step: float | None = None, section=None, half=None) -> list[Pacenote]:
    """Generate calls against the polyline's measured XY arclength.

    ``step`` remains accepted for compatibility, but is deliberately not used
    to reconstruct stations: resampled endpoints and exact tile cuts can have
    fractional intervals.

    section(s, lat) -> height beside the road above its centre line (NaN
    unknown; lat > 0 left of the direction of travel) and half(s) -> the
    road's half width, both along the polyline: ditches beside corners
    (DontCut for one inside, DitchOutside) and Narrows/Widens.
    """
    points = np.asarray(points, np.float64)
    station = arclength(points)
    k = curvature(points, station, window=9)
    n = len(k)

    def runs(mask):
        i = 0
        while i < n:
            if not mask[i]:
                i += 1
                continue
            j = i
            while j + 1 < n and mask[j + 1]:
                j += 1
            yield i, j
            i = j + 1

    # crests (grade dropping fast) and dips (rising fast): vertical curvature
    g = smooth(grade(points, station, 9), 9)
    vc = np.gradient(g, station) if len(g) > 1 else np.zeros_like(g)
    crests = [(float(station[i]), float(station[j])) for i, j in runs(vc < -CREST_VC)]
    # a sharp crest is a jump (OverJumpSmall, the game's most common jump call)
    crest_word = ["OverJumpSmall" if vc[i : j + 1].min() < -JUMP_VC else "OverCrest" for i, j in runs(vc < -CREST_VC)]
    dips = [(float(station[i]), float(station[j])) for i, j in runs(vc > 0.004)]

    corners: list[tuple[float, float, list[str]]] = []  # (start_s, end_s, tokens)
    corner = np.abs(k) > CORNER_K
    i = 0
    while i < n:
        if not corner[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and corner[j + 1] and np.sign(k[j + 1]) == np.sign(k[i]):
            j += 1
        s0, s1 = float(station[i]), float(station[j])
        L = s1 - s0
        if L >= 8.0:
            ak = np.abs(k[i : j + 1])
            side = "Right" if k[i] > 0 else "Left"
            call = _call(1 / ak.max())
            toks = [f"{side}HP" if call == "hairpin" else f"{side}{call}"]
            if L > 160:
                toks.append("VeryLong")
            elif L > 80:
                toks.append("Long")
            elif L < 25:
                toks.append("Short")
            # (within 10 m, as the straights' calls leave them to the corner)
            hit_ = [w for (c0, c1), w in zip(crests, crest_word) if c0 <= s1 + 10 and c1 >= s0 - 10]
            if hit_:
                toks.append("OverJumpSmall" if "OverJumpSmall" in hit_ else "OverCrest")
            if len(ak) >= 6 and L >= 40:  # radius changing through the corner
                third = len(ak) // 3
                a_, b_ = ak[:third].max(), ak[-third:].max()
                if b_ > 1.6 * a_:
                    toks.append("Tightens")
                elif a_ > 1.6 * b_:
                    toks.append("Opens")
            if section is not None and half is not None:
                ditch_in, ditch_out = _beside(points, station, section, half, s0, s1)
                if ditch_in:
                    toks.append("DontCut")
                if ditch_out:
                    toks.append("DitchOutside")
            corners.append((s0, s1, toks))
        i = j + 1

    out: list[Pacenote] = []
    prev_end = None
    for s0, s1, toks in corners:
        gap = None if prev_end is None else s0 - prev_end
        slow = toks[0].endswith(("HP", "1", "2"))
        if gap is not None and gap < 15:
            toks = ["And"] + toks
        elif gap is not None and gap < 40:
            toks = ["Into"] + toks
        elif slow and prev_end is not None and gap >= 150:
            toks = ["Caution"] + toks  # a slow corner after a fast run
        out.append(Pacenote(max(0.0, s0 - CUE_LEAD), " ".join(toks), "generated"))
        prev_end = s1
    # the distance to the next corner, called after a corner (the game's own
    # notes: a row of its own, Dist40 ... Dist350)
    for (_, s1, _t), (s0n, _e, _t2) in zip(corners, corners[1:]):
        gap = s0n - s1
        if gap >= 40:
            d = max(x for x in DISTS if x <= gap)
            out.append(Pacenote(max(0.0, s1 - CUE_LEAD + 5.0), f"Dist{d}", "generated"))
    # crests and dips on the straights (in a corner they're part of its call)
    for spans, words in ((crests, crest_word), (dips, ["Dip"] * len(dips))):
        for (a, b), word in zip(spans, words):
            if any(s0 - 10 <= b and s1 + 10 >= a for s0, s1, _ in corners):
                continue
            out.append(Pacenote(max(0.0, (a + b) / 2 - CUE_LEAD), word, "generated"))
    # the road narrowing for good: its mean width over the next 100 m a
    # third and 1.2 m below the last 100 m's (a real road's width readings
    # vary a lot: anything looser called it every few hundred metres), at
    # most every 500 m. (Widens: rare in the game's own notes, not called.)
    if half is not None and station[-1] > 220.0:
        grid = np.arange(0.0, station[-1], 5.0)
        w = 2 * np.asarray(half(grid), float)
        c = np.r_[0.0, np.cumsum(w)]
        last = -np.inf
        for i in range(20, len(grid) - 20):
            b_ = (c[i] - c[i - 20]) / 20
            a_ = (c[i + 20] - c[i]) / 20
            if a_ < 0.7 * b_ and b_ - a_ >= 1.2 and grid[i] - last >= 500.0:
                out.append(Pacenote(max(0.0, float(grid[i]) - CUE_LEAD), "Narrows", "generated"))
                last = float(grid[i])
    return sorted(out, key=lambda p: p.s)
