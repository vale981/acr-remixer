# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Generated ground along a route (synthetic stages, first step)."""

import numpy as np

from stagegen.build.synth import MAX_GRADE, road_strip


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


def test_cut_plan_partial_when_the_templates_run_short():
    from stagegen.build.synth import cut_plan

    st = road_strip(s_curves(), extend=0)
    nv, nt = len(st.road_v) + len(st.terrain_v), len(st.road_t) + len(st.terrain_t)
    small = [((nv // 4, nt // 4), (nv // 4, nt // 4))]  # a template for about a quarter
    try:
        cut_plan(st, small)
        raise AssertionError("expected the templates to run short")
    except ValueError:
        pass
    plan = cut_plan(st, small, partial=True)
    assert len(plan) == 1 and plan[0][0] == 0 and 0 < plan[0][1]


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


def test_quick_tight_corners_do_not_fold_the_terrain():
    """Right-handers of ~30 m radius one after the other (as on the generated
    Hafren South road at 460-520 m): the terrain on their inside, out to the
    build's 150 m, must not fold (folded triangles are left out of the
    collision: holes the car fell through)."""
    ds = 2.0
    k = np.zeros(400)
    for a in (60, 115):  # two corners: 10 m ramps in, 30 m at R 30, 10 m out
        k[a : a + 5] = np.linspace(0, -1 / 30, 5)
        k[a + 5 : a + 20] = -1 / 30
        k[a + 20 : a + 25] = np.linspace(-1 / 30, 0, 5)
    k[85:95] = np.linspace(0, 1 / 60, 10)  # and a left kink between them
    h = np.r_[0.0, np.cumsum(k[:-1] * ds)]
    xy = np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * ds, axis=0)]
    cl = np.c_[xy, np.full(len(xy), 100.0)]
    st = road_strip(cl, half_road=4.0, reach=150.0, blend_to=70.0)
    assert flipped(st.road_v, st.road_t) == 0
    assert flipped(st.terrain_v, st.terrain_t) == 0


def test_corner_limits_ease_in_without_walls():
    """Where a tight corner begins, the terrain on its inside is held in; row
    by row that limit jumped from ~45 m to the full reach between two rows 2 m
    apart, and the triangles between them stood up as walls 10-15 m high
    (Hafren South, 220-240 m). Same corners as above, gentle banks: nothing
    of note steeper than 45 degrees."""
    ds = 2.0
    k = np.zeros(400)
    for a in (60, 115):
        k[a : a + 5] = np.linspace(0, -1 / 30, 5)
        k[a + 5 : a + 20] = -1 / 30
        k[a + 20 : a + 25] = np.linspace(-1 / 30, 0, 5)
    k[85:95] = np.linspace(0, 1 / 60, 10)
    h = np.r_[0.0, np.cumsum(k[:-1] * ds)]
    xy = np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * ds, axis=0)]
    cl = np.c_[xy, np.full(len(xy), 100.0)]
    st = road_strip(cl, half_road=4.0, reach=150.0, blend_to=70.0)
    A = st.terrain_v[st.terrain_t]
    n = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    area = np.linalg.norm(n, axis=1) / 2
    slope = np.degrees(np.arccos(np.abs(n[:, 2]) / np.maximum(2 * area, 1e-12)))
    assert area[slope > 45].sum() < 20.0  # m2 (it was ~490)


def test_ground_grid_sinks_only_inside_the_strip():
    from stagegen.build.synth import ground_tiles, strip_inside

    s = np.linspace(0, 1000, 501)
    cl = np.c_[s, np.zeros_like(s), np.full_like(s, 100.0)]
    st = road_strip(cl, reach=60.0, extend=0)
    inside = strip_inside(st)
    m = inside(np.array([[500.0, 10.0], [500.0, -50.0], [500.0, 90.0]]))
    assert 45 < m[0] < 55 and 5 < m[1] < 15 and m[2] < 0
    flat = lambda xy: np.full(len(xy), 100.0)  # noqa: E731
    for V, _T, _uv in ground_tiles(cl, flat, margin=200.0, inside=inside):
        d = np.abs(V[:, 1])
        mid = (V[:, 0] > 50) & (V[:, 0] < 950)
        assert np.allclose(V[mid & (d >= 60), 2], 100.0)  # outside the strip: not sunk
        assert (V[mid & (d < 10), 2] < 99.0).all()  # well inside: sunk


def test_tight_corner_does_not_fold_the_road():
    th = np.linspace(0, np.pi, 80)
    hair = np.c_[15 * np.cos(th), 15 * np.sin(th), np.zeros(80)]  # R = 15 m
    lead = np.c_[np.full(40, 15.0), np.linspace(-60, 0, 40), np.zeros(40)]
    out = np.c_[np.full(40, -15.0), np.linspace(0, -60, 40), np.zeros(40)]
    cl = np.vstack([lead[:-1], hair, out[1:]])
    st = road_strip(cl)
    assert flipped(st.road_v, st.road_t) == 0


def test_terrain_vertices_carry_their_offset():
    from scipy.spatial import cKDTree

    s = np.linspace(0, 600, 301)
    cl = np.c_[s, np.zeros_like(s), 100 + 0 * s]  # straight: offsets are |y|
    st = road_strip(cl, half_road=3.0, extend=0)
    assert len(st.terrain_vlat) == len(st.terrain_v)
    d, _ = cKDTree(cl[:, :2]).query(st.terrain_v[:, :2])
    assert np.abs(st.terrain_vlat - d).max() < 0.05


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
    assert np.abs(np.diff(P[:, 2]) / seg).max() <= MAX_GRADE + 0.001  # grade limit
    w = road_widths(P, 7.0, 0.15, 5.0, 6.0, seed=1)
    assert abs(w[0] - 5.0) < 1e-6 and abs(w[-1] - 6.0) < 1e-6 and 5.9 < w[len(w) // 2] / 1.0 < 8.1


def test_pacenotes_in_stage_out():
    """A road written as pacenotes reads back as the same calls (directions in the game's frame)."""
    from stagegen.build.synth import generate_middle
    from stagegen.pacenotes import generate

    txt = "L4 long into R2 100 crest R5 50 L3 R6 long 150 L2"
    P = generate_middle(np.array([0, 0, 300.0]), 0.0, 0.0, 0, seed=1, notes=txt)
    calls = [n.text for n in generate(P, 2.0)]
    corner = lambda t: next((w for w in t.split() if w.startswith(("Left", "Right"))), None)  # noqa: E731
    want = ["Left4", "Right2", "Right5", "Left3", "Right6", "Left2"]
    got = [corner(t) for t in calls if corner(t)]
    assert got == want, calls
    assert any("OverCrest" in t.split() for t in calls), calls
    # the gaps written in the notes come back as the co-driver's distance calls
    assert any(t.startswith("Dist") for t in calls), calls


def test_character_shapes_the_road_and_stats_show_it():
    """Shorter straights give more corners per km, hills 0 a flat road;
    the statistics read it back."""
    import pytest

    from stagegen.build.synth import Character, generate_middle, road_stats, stats_line

    p0 = np.array([0, 0, 300.0])
    base = road_stats(generate_middle(p0, 0.0, 0.0, 3000, seed=1))
    twisty = road_stats(generate_middle(p0, 0.0, 0.0, 3000, seed=1, character=Character.parse("10-60")))
    flat = road_stats(generate_middle(p0, 0.0, 0.0, 3000, seed=1, character=Character.parse(hills=0.0, crests=0.0)))

    def crests(per_km):
        ch = Character.parse(crests=per_km)
        return sum(road_stats(generate_middle(p0, 0.0, 0.0, 3000, seed=s, character=ch))["crests"] for s in (1, 2, 3))

    assert crests(2.0) > crests(0.0)

    def jumps(per_km):
        ch = Character.parse(jumps=per_km)
        return sum(road_stats(generate_middle(p0, 0.0, 0.0, 3000, seed=s, character=ch))["jumps"] for s in (1, 2, 3))

    assert jumps(0.0) == 0 and jumps(2.0) > 0
    assert twisty["corners_per_km"] > base["corners_per_km"]
    assert twisty["straight_mean_m"] < base["straight_mean_m"]
    assert flat["climb_m"] < 1 and flat["max_grade_pct"] < 0.5
    assert sum(base["by_severity"].values()) == base["corners"] and "corners" in stats_line(base)
    with pytest.raises(ValueError):
        Character.parse("160-25")
    with pytest.raises(ValueError):
        Character.parse(alternate=1.5)


def test_generated_road_turns_where_the_real_road_does():
    from stagegen.build.synth import FOLLOW_K, generate_middle
    from stagegen.geometry import curvature

    # the real road: straight, a left corner (radius 60 m) at 400-500 m, straight
    follow = np.zeros(1000)
    follow[200:250] = 1 / 60.0
    p0 = np.array([0.0, 0.0, 300.0])
    for seed in (1, 2, 3):
        P = generate_middle(p0, 0.0, 0.0, 2000, seed=seed, follow=follow)
        k = curvature(P)
        assert (k[205:245] > FOLLOW_K).all()  # a left corner there
        assert (np.abs(k[300:]) > FOLLOW_K).any()  # elsewhere corners of its own


def test_free_curves_ignore_the_real_road():
    from stagegen.build.synth import Character, generate_middle

    follow = np.zeros(1000)
    follow[200:250] = 1 / 60.0
    p0 = np.array([0.0, 0.0, 300.0])
    free = Character.parse(follow=0.0)
    assert np.allclose(
        generate_middle(p0, 0.0, 0.0, 2000, seed=1, follow=follow, character=free),
        generate_middle(p0, 0.0, 0.0, 2000, seed=1),
    )


def test_character_tag_in_the_stage_name():
    """Only a non-default character changes a generated stage's name and
    folder; the GUI's test pins the same tag (XFE3115C1)."""
    from types import SimpleNamespace as N

    from stagegen.cli import _char_tag

    assert _char_tag(N(straights="", alternate=None, hills=None, crests=None)) == ""
    assert _char_tag(N(straights="25-160", alternate=0.7, hills=1.0, crests=1.0)) == ""
    assert _char_tag(N(straights="10-60", alternate=0.8, hills=1.0, crests=None)) == "XFE3115C1"
    assert _char_tag(N(straights="", alternate=None, hills=None, crests=None, jumps=1.0)) == "X1B99877C"
    assert _char_tag(N(straights="", alternate=None, hills=None, crests=None, follow=0.0)) == "XF0F1A52D"
    # the road model is the default: no tag; the simple generator has one (the GUI pins the same)
    assert _char_tag(N(straights="", alternate=None, hills=None, crests=None, road_model="real")) == ""
    assert _char_tag(N(straights="", alternate=None, hills=None, crests=None, road_model="simple")) == "XF4808EB4"
    # a blend: normalised before the tag (the GUI pins the same, X2A9DCF10)
    for spec in ("wales:0.7,montecarlo:0.3", "MonteCarlo:3, wales:7, sweden:0"):
        assert _char_tag(N(straights="", alternate=None, hills=None, crests=None, road_model=spec)) == "X2A9DCF10"


def test_pacenotes_in_the_games_words():
    """Notes as the game writes them (Left4, Dist100, OverCrest, RightHP,
    Caution, DontCut ...) shape the same road as the short form."""
    import pytest

    from stagegen.build.synth import generate_middle
    from stagegen.pacenotes import generate

    txt = "Left4 Long Dist100 Right2 OverCrest Dist150 Caution LeftHP DontCut Dist200 Right3 And RightFlat"
    P = generate_middle(np.array([0, 0, 300.0]), 0.0, 0.0, 0, seed=1, notes=txt)
    calls = [n.text for n in generate(P, 2.0)]
    corner = lambda t: next((w for w in t.split() if w.startswith(("Left", "Right"))), None)  # noqa: E731
    assert [corner(t) for t in calls if corner(t)] == ["Left4", "Right2", "LeftHP", "Right3", "Right6"], calls
    with pytest.raises(ValueError):
        generate_middle(np.array([0, 0, 300.0]), 0.0, 0.0, 0, seed=1, notes="Lft4 100 R2")


def test_pacenotes_see_ditches_and_narrows():
    """A ditch on a corner's inside is called DontCut, on its outside
    DitchOutside; a road losing a fifth of its width Narrows."""
    from stagegen.pacenotes import generate

    th = np.linspace(-np.pi / 2, 0, 60)  # a left turn (math frame), R 50 m
    arc = np.c_[50 * np.cos(th), 50 + 50 * np.sin(th)]
    lead = np.c_[np.linspace(-300, 0, 150), np.zeros(150)]
    tail = np.c_[np.full(150, 50.0), np.linspace(50, 350, 150)]
    xy = np.vstack([lead[:-1], arc, tail[1:]])
    P = np.c_[xy, np.full(len(xy), 100.0)]

    def ditch(side):  # lat > 0: left of travel; 1 m down from 1.5 m past the edge
        return lambda s, lat: np.where(np.sign(lat) * side > 0, np.where(np.abs(lat) > 4.4, -1.5, 0.0), 0.0)

    half = lambda s: np.full(np.shape(s), 3.0)  # noqa: E731
    left_in = [n.text for n in generate(P, section=ditch(+1), half=half)]
    left_out = [n.text for n in generate(P, section=ditch(-1), half=half)]
    assert any("DontCut" in t for t in left_in) and not any("DitchOutside" in t for t in left_in), left_in
    assert any("DitchOutside" in t for t in left_out) and not any("DontCut" in t for t in left_out), left_out
    narrow = lambda s: np.where(np.asarray(s) < 500, 4.0, 2.6)  # noqa: E731
    assert any(n.text == "Narrows" for n in generate(P, section=ditch(0), half=narrow))


def test_pacenote_calls_are_the_games_words():
    """Every generated word is one the co-driver has (the game's tables)."""
    from stagegen.pacenotes import generate

    words = {"And", "Into", "Caution", "Long", "VeryLong", "Short", "OverCrest", "Tightens", "Opens", "Dip"}
    words |= {f"{s}{c}" for s in ("Left", "Right") for c in ("1", "2", "3", "4", "5", "6", "HP")}
    words |= {f"Dist{d}" for d in (40, 50, 60, 70, 80, 90, 100, 130, 150, 170, 200, 250, 300, 350)}
    s = np.linspace(0, 3000, 1501)
    P = np.c_[s, 120 * np.sin(s / 150) + 30 * np.sin(s / 37), 300 + 20 * np.sin(s / 200)]
    used = {w for n in generate(P, 2.0) for w in n.text.split()}
    assert used and used <= words, used - words


def test_bend_maps_road_onto_the_generated_route():
    from stagegen.build.synth import Bend

    s = np.arange(0, 501, 1.0)
    src = np.c_[s, np.zeros_like(s), 100 + 0.02 * s]  # straight source road, rising
    new = np.c_[200 * np.sin(s / 200), 200 - 200 * np.cos(s / 200), 50 + 0 * s]  # an arc
    b = Bend(src, s, 100.0, 300.0, new, 50.0, lim=6.0)
    P, inside = b(np.array([[150.0, 2.0, 100 + 3 + 0.1], [400.0, 0.0, 108.0], [150.0, 9.0, 103.0]]))
    assert inside.tolist() == [True, False, False]  # outside the stretch / too far out
    # s=150 on the source -> 100 m along the new arc, 2 m to the left, 0.1 m above the road
    sn = 50.0 + 50.0
    c = np.array([200 * np.sin(sn / 200), 200 - 200 * np.cos(sn / 200)])
    assert abs(np.linalg.norm(P[0, :2] - c) - 2.0) < 0.05
    assert abs(P[0, 2] - 50.1) < 0.05


def test_bend_keeps_a_graded_road_smooth():
    from stagegen.build.synth import Bend

    # a road rising 10 %: points on it, between the 1 m samples too, land on
    # the flat new road at one height (rounding to the nearest sample's height
    # made ridges every metre, 5 cm high)
    s = np.arange(0, 501, 2.0)
    src = np.c_[s, np.zeros_like(s), 0.1 * s]
    new = np.c_[s, np.full_like(s, 1000.0), np.full_like(s, 50.0)]
    b = Bend(src, s, 100.0, 300.0, new, 50.0, lim=10.0)
    x = np.arange(150.0, 160.0, 0.1)
    P, inside = b(np.c_[x, np.full_like(x, 1.5), 0.1 * x])
    assert inside.all() and np.ptp(P[:, 2]) < 1e-6


def test_bend_leaves_out_another_leg_of_the_source_road():
    from stagegen.build.synth import Bend

    # out along y=0 to x=500, a hairpin, back along y=10: the way back passes
    # the bent stretch (s 100-300) 10 m away, within the lateral limit
    out_ = np.c_[np.arange(0, 501, 1.0), np.zeros(501)]
    back = np.c_[np.arange(500, -1, -1.0), np.full(501, 10.0)]
    xy = np.vstack([out_, back])
    src = np.c_[xy, np.zeros(len(xy))]
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    b = Bend(src, s, 100.0, 300.0, src[:600], 100.0, lim=22.5)
    _, inside = b(np.array([[200.0, 3.0, 0.0], [200.0, 10.0, 0.0], [200.0, 11.0, 0.0]]))
    assert inside.tolist() == [True, False, False]  # its own verge yes, the other leg no


def test_bend_widen_scales_the_road_and_shifts_the_rest():
    from stagegen.build.synth import Bend

    src = np.c_[np.linspace(0, 500, 251), np.zeros(251), np.zeros(251)]
    s = np.linspace(0, 500, 251)
    b = Bend(src, s, 100.0, 400.0, src, 100.0, lim=22.5)
    b.widen(1.5, lambda s_: np.full(np.shape(s_), 3.0))
    lat = np.array([-10.0, -3.0, 0.0, 2.0, 3.0, 8.0])
    out = b.lat_out(lat, np.full(len(lat), 200.0))
    assert np.allclose(out, [-11.5, -4.5, 0.0, 3.0, 4.5, 9.5])
    assert np.allclose(b.lat_in(out, np.full(len(lat), 200.0)), lat)
    P, inside = b(np.c_[np.full(3, 200.0), [2.0, 0.0, 8.0], np.zeros(3)])
    assert inside.all() and np.allclose(P[:, 1], [3.0, 0.0, 9.5])


def test_relief_scales_the_land_around_the_road():
    from stagegen.build.synth import ground_field

    s = np.linspace(0, 2000, 201)
    cl = np.c_[s, np.zeros_like(s), np.full_like(s, 300.0)]
    xy = np.c_[np.tile(np.linspace(100, 1900, 40), 10), np.repeat(np.linspace(-600, 600, 10), 40)]
    spread = {r: float(np.std(ground_field(cl, relief=r)(xy))) for r in (0.0, 1.0, 2.0)}
    assert np.allclose(ground_field(cl, relief=0.0)(xy), 300.0)  # a flat valley floor
    assert spread[2.0] > 1.8 * spread[1.0] > 0


def test_long_generated_road_keeps_clear_of_itself():
    # 23.5 km: no whole drawn plan kept clear of itself (seen in the GUI);
    # built a step at a time, each step kept only if the road stays clear
    from stagegen.build.synth import _chain_road, _curvature_stepper, _first_crossing, generate_middle

    P = generate_middle(np.zeros(3), 0.0, 0.0, 23500.0, seed=280676)
    assert len(P) == 11750
    assert _first_crossing(P[:, :2], 2.0, 70.0, None) is None
    # the chain alone, also clear of a start piece pointing the other way
    avoid = np.c_[np.linspace(-300.0, 0.0, 151), np.zeros(151)]
    step = _curvature_stepper({1: 1.0, 3: 1.0, 5: 1.0}, 2.0)
    kap = _chain_road(step, 15000, np.zeros(2), 0.0, 2.0, 70.0, avoid, np.random.default_rng(3))
    assert kap is not None and len(kap) == 15000
    h = np.r_[0.0, np.cumsum(kap[:-1] * 2.0)]
    xy = np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * 2.0, axis=0)]
    assert _first_crossing(xy, 2.0, 70.0, avoid) is None


def test_road_uvs_follow_the_game_layout():
    """UV3 runs across only, like the game's road meshes."""
    from stagegen.build.synth import road_uvs

    cl = np.c_[np.arange(0.0, 400.0, 2.0), np.zeros(200), np.zeros(200)]
    V = np.array([[100.0, 0.0, 0.0], [100.0, 3.0, 0.0], [300.0, 3.0, 0.0], [300.0, -2.0, 0.0]])
    uv0, uv1, uv2, uv3 = road_uvs(V, cl, 3.5)
    assert np.allclose(uv0[:, 1], V[:, 0] / 3.6)
    assert np.allclose(uv2[:, 1], V[:, 0] / 100.0)
    assert np.allclose(uv3[0], 0.0)
    assert np.allclose(uv3[1], uv3[2])  # nothing along
    assert np.allclose(uv3[1], [-0.61 * 3.0, 0.61 * 3.0])
    assert np.allclose(uv3[3], [0.61 * 2.0, -0.61 * 2.0])


def test_ground_between_two_stretches_has_no_cliff():
    """Two stretches 500 m apart and 70 m apart in height: the ground between
    them rises gently (it took the nearest stretch's height and jumped 70 m
    halfway, a cliff ~250 m from the road)."""
    from stagegen.build.synth import ground_field

    a = np.c_[np.linspace(0, 3000, 301), np.zeros(301), np.full(301, 100.0)]
    b = np.c_[np.linspace(3000, 0, 301), np.full(301, 500.0), np.full(301, 170.0)]
    H = ground_field(np.vstack([a, b]), relief=0.0)
    y = np.arange(-100.0, 601.0, 5.0)
    z = H(np.c_[np.full_like(y, 1500.0), y])
    assert abs(z[0] - 100.0) < 0.5 and abs(z[-1] - 170.0) < 0.5
    assert np.abs(np.diff(z)).max() / 5.0 < 0.6  # (was a 70 m step)


def test_switchback_strips_meet_halfway():
    """A switchback (legs 24 m apart, 7% grade): each leg's strip reaches
    close to halfway to the other (it stopped 1 m past the verge, dropping
    metres in that metre, with bare ground between the legs)."""
    r = 12.0
    lead = np.c_[np.linspace(-200, 0, 101), np.full(101, r)]
    th = np.linspace(np.pi / 2, -np.pi / 2, 40)
    back = np.c_[np.linspace(0, -200, 101), np.full(101, -r)]
    xy = np.vstack([lead[:-1], np.c_[r * np.cos(th), r * np.sin(th)], back[1:]])
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    cl = np.c_[xy, 100 - 0.07 * s]
    st = road_strip(cl, half_road=3.5, reach=150.0, blend_to=70.0)
    V = st.terrain_v
    mid = (np.abs(V[:, 0] + 100) < 1.0) & (np.abs(V[:, 1]) < r)
    assert np.abs(V[mid, 1]).min() < 3.0  # within 3 m of the midline (was 5.3 m)
