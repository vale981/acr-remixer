# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Generated ground along a route: a road cross-section (crowned surface, verge,
ditch) and a strip of terrain either side, as triangle meshes in metres (world
x, y, z up). The first building block of synthetic stages: the road the car
drives on comes from this, not from a level's track tiles.

On the inside of tight corners the lateral offsets are limited to a fraction
of the corner radius, so the strip never folds over itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..geometry import resample


@dataclass
class Strip:
    road_v: np.ndarray  # (N, 3)
    road_t: np.ndarray  # (M, 3) indices into road_v
    terrain_v: np.ndarray
    terrain_t: np.ndarray


def profile(half_road: float, reach: float):
    """Lateral offsets (m, + = left) and heights relative to the route line:
    2 % crown on the road, a verge falling to a 0.6 m ditch, then a bank rising
    gently out to `reach`."""
    out = np.array([5.5, 7.0, 10.0, 15.0, 22.0, 32.0, 45.0, 60.0, 80.0, 100.0])
    out = out[(out > half_road + 2.0 + 1e-6) & (out < reach - 1e-6)]
    side = np.r_[half_road + 1.0, half_road + 2.0, out, reach]
    road = np.linspace(-half_road, half_road, 7)
    lat = np.r_[-side[::-1], road, side]
    a = np.abs(lat)
    dz = np.where(
        a <= half_road,
        -0.02 * a,
        np.where(
            a <= half_road + 1.0,
            -0.02 * half_road - 0.5 * (a - half_road),
            np.where(
                a <= half_road + 2.0, -0.6, -0.6 + 0.04 * (a - half_road - 2.0) + 0.0008 * (a - half_road - 2.0) ** 2
            ),
        ),
    )
    return lat, dz


def _turn_radius(P: np.ndarray) -> np.ndarray:
    """Signed radius (m, + = turning left) along a polyline (large where straight)."""
    t = np.gradient(P[:, :2], axis=0)
    ds = np.maximum(np.linalg.norm(t, axis=1), 1e-9)
    h = np.unwrap(np.arctan2(t[:, 1], t[:, 0]))
    k = np.gradient(h) / ds
    k = np.convolve(k, np.ones(5) / 5, mode="same")
    return 1.0 / np.where(np.abs(k) < 1e-5, 1e-5 * np.sign(k + 1e-12), k)


def road_strip(
    cl: np.ndarray, half_road: float = 3.5, reach: float = 40.0, step: float = 2.0, seed: int = 0, extend: float = 40.0
) -> Strip:
    """Road and terrain along centreline `cl` (N, 3) in metres, running on
    `extend` m straight past both ends (the start and finish areas reach beyond
    the route's ends)."""
    cl = np.asarray(cl, np.float64)
    if extend > 0:
        a = cl[0] - cl[min(5, len(cl) - 1)]
        b = cl[-1] - cl[max(-6, -len(cl))]
        a[2] = b[2] = 0.0
        a /= max(np.linalg.norm(a), 1e-9)
        b /= max(np.linalg.norm(b), 1e-9)
        cl = np.vstack([cl[0] + a * extend, cl, cl[-1] + b * extend])
    C = resample(cl, step)
    t = np.gradient(C[:, :2], axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    n = np.c_[-t[:, 1], t[:, 0]]  # left
    lat, dz = profile(half_road, reach)
    R = _turn_radius(C)
    # inside of a corner: offsets beyond the road shrink to <= 0.7 R (no folding)
    L = np.repeat(lat[None, :], len(C), axis=0)
    inside = np.sign(L) == np.sign(R)[:, None]
    lim = np.maximum(0.7 * np.abs(R)[:, None], half_road + 2.5)
    over = inside & (np.abs(L) > half_road + 2.0)
    L = np.where(
        over,
        np.sign(L)
        * np.minimum(
            np.abs(L),
            half_road
            + 2.0
            + (lim - half_road - 2.0) * (np.abs(L) - half_road - 2.0) / max(reach - half_road - 2.0, 1e-6),
        ),
        L,
    )
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 1.0, L.shape)
    k = np.ones(9) / 9
    noise = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 0, noise) * 1.5
    noise *= np.clip((np.abs(lat) - (half_road + 3.0)) / 25.0, 0.0, 1.0)[None, :]
    P = C[:, None, :2] + n[:, None, :] * L[:, :, None]
    Z = C[:, None, 2] + dz[None, :] + noise
    V = np.c_[P.reshape(-1, 2), Z.reshape(-1)]
    cols = len(lat)
    road_cols = np.flatnonzero(np.abs(lat) <= half_road + 1e-6)
    i = np.arange(len(C) - 1)[:, None]
    j = np.arange(cols - 1)[None, :]
    a, b = i * cols + j, i * cols + j + 1
    c, d = a + cols, b + cols
    quads_road = np.isin(j, road_cols) & np.isin(j + 1, road_cols)
    quads_road = np.broadcast_to(quads_road, a.shape)

    def tris(mask):  # counter-clockwise seen from above
        return np.r_[np.c_[a[mask], c[mask], b[mask]], np.c_[b[mask], c[mask], d[mask]]]

    T_road, T_terr = tris(quads_road), tris(~quads_road)

    def compact(T):
        used, inv = np.unique(T, return_inverse=True)
        return V[used], inv.reshape(-1, 3)

    rv, rt = compact(T_road)
    tv, tt = compact(T_terr)
    return Strip(rv, rt, tv, tt)
