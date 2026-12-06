# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Generated ground along a route (synthetic stages, first step)."""

import numpy as np

from stagegen.build.synth import road_strip


def flipped(V, T):
    A = V[T]
    cr = (A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1]) - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0])
    return int((cr <= 0).sum())


def s_curves():
    s = np.linspace(0, 600, 301)
    return np.c_[s, 25 * np.sin(s / 40), 100 + 5 * np.sin(s / 90)]


def test_no_folds_on_smooth_corners():
    st = road_strip(s_curves())
    assert flipped(st.road_v, st.road_t) == 0
    assert flipped(st.terrain_v, st.terrain_t) == 0


def test_road_follows_the_route_and_has_its_width():
    cl = s_curves()
    st = road_strip(cl, half_road=3.5, extend=0)
    # every road vertex within the half width of the centreline, at its height (crown 2 %)
    from scipy.spatial import cKDTree

    d, i = cKDTree(cl[:, :2]).query(st.road_v[:, :2])
    assert d.max() < 3.5 + 0.3
    assert np.abs(st.road_v[:, 2] - cl[i, 2]).max() < 0.15


def test_strip_runs_past_both_ends():
    cl = s_curves()
    st = road_strip(cl, extend=40.0)
    x = st.road_v[:, 0]
    assert x.min() < cl[0, 0] - 35 and x.max() > cl[-1, 0] + 30


def test_tight_corner_does_not_fold_the_road():
    th = np.linspace(0, np.pi, 80)
    hair = np.c_[15 * np.cos(th), 15 * np.sin(th), np.zeros(80)]  # R = 15 m
    lead = np.c_[np.full(40, 15.0), np.linspace(-60, 0, 40), np.zeros(40)]
    out = np.c_[np.full(40, -15.0), np.linspace(0, -60, 40), np.zeros(40)]
    cl = np.vstack([lead[:-1], hair, out[1:]])
    st = road_strip(cl)
    assert flipped(st.road_v, st.road_t) == 0


def test_variable_road_width():
    from scipy.spatial import cKDTree

    s = np.linspace(0, 600, 301)
    cl = np.c_[s, np.zeros_like(s), 100 + 0 * s]  # straight: distances are exact
    hw = 3.0 + 1.0 * (s > 300)  # 6 m wide, then 8 m
    st = road_strip(cl, half_road=hw, extend=0)
    d, i = cKDTree(cl[:, :2]).query(st.road_v[:, :2])
    assert abs(d[cl[i, 0] < 280].max() - 3.0) < 0.05
    assert abs(d[cl[i, 0] > 320].max() - 4.0) < 0.05


def test_corner_mix_and_generated_road():
    from stagegen.build.synth import corner_mix, generate_middle, road_widths

    assert corner_mix("fast:100") == {1: 0, 2: 0, 3: 0, 4: 0, 5: 50.0, 6: 50.0}
    P = generate_middle(np.array([0, 0, 300.0]), 0.0, 0.0, 2000, seed=4, mix=corner_mix("medium:1"))
    seg = np.linalg.norm(np.diff(P[:, :2], axis=0), axis=1)
    assert abs(seg.sum() - 2000) < 10
    assert np.abs(np.diff(P[:, 2]) / seg).max() <= 0.091  # grade limit
    w = road_widths(P, 7.0, 0.15, 5.0, 6.0, seed=1)
    assert abs(w[0] - 5.0) < 1e-6 and abs(w[-1] - 6.0) < 1e-6 and 5.9 < w[len(w) // 2] / 1.0 < 8.1


def test_pacenotes_in_stage_out():
    """A road written as pacenotes reads back as the same calls (directions in the game's frame)."""
    from stagegen.build.synth import generate_middle
    from stagegen.pacenotes import generate

    txt = "L4 long into R2 100 crest R5 50 L3 R6 long 150 L2"
    P = generate_middle(np.array([0, 0, 300.0]), 0.0, 0.0, 0, seed=1, notes=txt)
    calls = [n.text for n in generate(P, 2.0)]
    turns = [c for c in calls if c.startswith(("Left", "Right", "Into"))]
    want = ["Left4", "Right2", "Right5", "Left3", "Right6", "Left2"]
    got = [t.replace("Into ", "").split()[0] for t in turns]
    assert got == want, calls
    assert "Crest" in calls
