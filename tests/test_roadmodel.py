# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The road model learnt from routes and the roads drawn from it."""

from __future__ import annotations

import numpy as np

from stagegen.build.roadmodel import RoadModel, location_of


def _route(parts, ds=1.0):
    """A route from (length m, curvature 1/m) parts, eased between them."""
    k = np.concatenate([np.full(int(L / ds), c) for L, c in parts])
    k = np.convolve(k, np.ones(9) / 9, mode="same")
    h = np.r_[0.0, np.cumsum(k[:-1] * ds)]
    xy = np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * ds, axis=0)]
    return np.c_[xy, np.zeros(len(xy))]


# straights of 80 m and corners alternating left and right: radius 50 m
# (severity 3) turning 90 degrees, radius 20 m (severity 1) turning 120
PARTS = []
for i in range(12):
    d = 1 if i % 2 == 0 else -1
    r, ang = (50.0, np.pi / 2) if i % 3 else (20.0, 2 * np.pi / 3)
    PARTS += [(80.0, 0.0), (r * ang, d / r)]
PARTS += [(80.0, 0.0)]


def test_corners_straights_and_turns_are_learnt():
    m = RoadModel.from_routes([_route(PARTS)])
    assert len(m.corners) == 12
    assert sorted(set(m.severity.tolist())) == [1, 3]
    assert (m.severity == 1).sum() == 4
    assert m.alternate == 1.0  # every corner turns the other way
    st = np.array([len(s) * m.ds for s in m.straights])
    assert len(st) == 11 and np.all(np.abs(st - 80) < 25)  # (the corners' ramps eat into them)
    turns = [np.degrees(c.sum() * m.ds) for c in m.corners]
    assert all(80 < t < 100 or 110 < t < 130 for t in turns)  # left turning, as profiled


def test_drawn_road_keeps_the_learnt_shapes():
    m = RoadModel.from_routes([_route(PARTS)])
    k = m.plan(3000.0, np.random.default_rng(1), {1: 1.0})  # hairpin-ish corners only
    assert len(k) == 1500
    assert np.abs(k).max() > 1 / 25  # the tight ones (radius ~20 m, varied 10 %)
    assert np.abs(k).max() < 1 / 15
    # direction changes: corners alternate as learnt
    signs = np.sign(k[np.abs(k) > 1 / 40])
    flips = np.count_nonzero(np.diff(signs))
    assert flips >= 5


def test_height_profiles_are_learnt_and_drawn():
    # a road rolling up and down: 6 % at most, a wave of 400 m
    R = _route(PARTS)
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(R[:, :2], axis=0), axis=1))]
    R[:, 2] = 0.06 * 400 / (2 * np.pi) * np.sin(2 * np.pi * s / 400)
    m = RoadModel.from_routes([R])
    assert m.grades and len(m.grades[0]) == 150  # 300 m stretches, 2 m apart
    g = m.grade_plan(1500, np.random.default_rng(3))
    assert len(g) == 1500
    assert 0.03 < np.abs(g).max() < 0.065  # the real grades, smoothed a little
    assert abs(g.mean()) < 0.02  # up and down alike


def test_blend_gives_each_part_its_share():
    from stagegen.build.roadmodel import parse_weights

    wide = RoadModel.from_routes([_route(PARTS)])  # radius 50 and 20 corners
    tight = RoadModel.from_routes([_route([(80.0, 0.0), (15 * np.pi / 2, 1 / 15.0), (80.0, 0.0)] * 6)])
    m = RoadModel.blend([(wide, 0.25), (tight, 0.75)])
    assert len(m.corners) == len(wide.corners) + len(tight.corners)
    assert np.isclose(m.corner_w[: len(wide.corners)].sum(), 0.25)
    # drawn: about three in four corners from the tight part (radius 15 m)
    rng = np.random.default_rng(5)
    picks = [m._pick(rng, np.arange(len(m.corners)), m.corner_w) for _ in range(2000)]
    share = np.mean(np.array(picks) >= len(wide.corners))
    assert 0.7 < share < 0.8
    assert parse_weights("Wales:0.7, montecarlo:0.3") == {"wales": 0.7, "montecarlo": 0.3}


def test_location_of():
    assert location_of("WalesS4HafrenSouth") == "Wales"
    assert location_of("MonteCarloS2Sisteron") == "MonteCarlo"
    assert location_of("SwedenS1Vargasen") == "Sweden"
