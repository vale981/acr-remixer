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

import re
from dataclasses import dataclass

import numpy as np

from ..geometry import resample


@dataclass
class Strip:
    road_v: np.ndarray  # (N, 3)
    road_t: np.ndarray  # (M, 3) indices into road_v
    terrain_v: np.ndarray
    terrain_t: np.ndarray
    road_uv: np.ndarray | None = None  # (N, 2): across the road 0..1, along it 1 per 7 m
    terrain_uv: np.ndarray | None = None  # (N, 2): world x, y / 20 m
    road_row: np.ndarray | None = None  # (M,) cross-section row of each triangle (for cutting into pieces)
    terrain_row: np.ndarray | None = None
    terrain_lat: np.ndarray | None = None  # (M,) farthest lateral offset of each terrain triangle's columns (m)
    terrain_vlat: np.ndarray | None = None  # (N,) each terrain vertex's lateral offset (m, unsigned)


TERRAIN_UV_M = 2048.0  # terrain and ground UVs: 0..1 over this many metres, like a game terrain tile
MAX_GRADE = 0.12  # steepest generated grade (rally roads reach 10-15 %)
# wheel ruts in the generated road: depth (m) at the groove's bottom, its
# distance either side of the route line (half a car's track) and its width
RUT_DEPTH, RUT_OFFSET, RUT_WIDTH = 0.04, 0.8, 0.3
# the road material's roadside band (UV1 U 0-0.25 and 0.75-1, gravel
# thinning into grass) is drawn over the first this many metres of verge
VERGE_M = 2.0

# pacenote severity -> corner radius range (m): 1 slowest (plus hairpins), 6 fastest
SEVERITY_RADIUS = {
    1: (14.0, 25.0),
    2: (25.0, 40.0),
    3: (40.0, 60.0),
    4: (60.0, 100.0),
    5: (100.0, 160.0),
    6: (160.0, 280.0),
}
DEFAULT_MIX = {1: 0.08, 2: 0.14, 3: 0.22, 4: 0.24, 5: 0.18, 6: 0.14}


def corner_mix(spec: str) -> dict:
    """'slow:20,medium:50,fast:30' (slow = severity 1-2, medium 3-4, fast 5-6)
    or per severity '1:10,4:40,...' -> {severity: weight}; empty: the default."""
    if not spec.strip():
        return dict(DEFAULT_MIX)
    groups = {"slow": (1, 2), "medium": (3, 4), "fast": (5, 6)}
    out = {k: 0.0 for k in SEVERITY_RADIUS}
    for part in spec.replace(" ", "").split(","):
        name, _, val = part.partition(":")
        sevs = groups.get(name.lower()) or ((int(name),) if name.isdigit() and int(name) in out else None)
        if sevs is None or not val:
            raise ValueError(f"corner mix: {part!r} (use slow/medium/fast or 1-6, e.g. slow:20,medium:50,fast:30)")
        for s_ in sevs:
            out[s_] += float(val) / len(sevs)
    if sum(out.values()) <= 0:
        raise ValueError("corner mix: all shares are zero")
    return out


def road_widths(P: np.ndarray, mean: float, var: float, w_start: float, w_end: float, seed: int = 0) -> np.ndarray:
    """Width (m) at each point of a generated road: around `mean`, varying
    smoothly by about +-var, running from w_start at the start and into w_end
    at the end (over 60 m each)."""
    from scipy.ndimage import gaussian_filter1d

    n = len(P)
    rng = np.random.default_rng(seed + 11)
    v = gaussian_filter1d(rng.normal(0.0, 1.0, n), 75.0)  # ~150 m waves (points 2 m apart)
    v /= max(np.abs(v).max(), 1e-9)
    w = mean * (1.0 + var * v)
    a = np.clip(np.arange(n) * 2.0 / 60.0, 0.0, 1.0)
    b = np.clip((n - 1 - np.arange(n)) * 2.0 / 60.0, 0.0, 1.0)
    w = w * a + w_start * (1 - a)
    return w * b + w_end * (1 - b)


def pacenote_plan(text: str, ds: float = 2.0):
    """A road written as pacenotes -> (curvature every ds m (1/m, + = right in the game),
    height offsets every ds m). Notes: L1..L6 / R1..R6 (the severity sets the
    radius), modifiers long / short (how far it turns), tightens / opens (the
    radius changes through it), into (no straight to the next note), a number
    (a straight of that many metres), crest / dip (a rise / drop of 2.5 m over
    90 m), jump (5 m over 40 m). Without into or a number, notes are 40 m apart.

    The game's own words work too: Left3 / Right4, LeftHP / LHP (hairpins),
    Dist100, And (10 m to the next corner), VeryLong, OverCrest, IntoDip,
    Jump / OverJumpSmall / OverJump (a sharper rise: 5 m over 40 m); calls
    that don't shape the road (Caution, DontCut, KeepIn, Brake, Narrows,
    pauses, ...) are accepted and left out."""
    toks = [w for t in text.replace(",", " ").split() for w in _note_words(t)]
    kap: list = []
    dz: list = []
    gap = 40.0
    i = 0

    def straight(m):
        n = int(m / ds)
        kap.extend([0.0] * n)
        dz.extend([0.0] * n)

    pending = None  # crest / dip for the next stretch
    while i < len(toks):
        t = toks[i].lower()
        i += 1
        if t.replace(".", "", 1).isdigit():
            straight(float(t))
            gap = 0.0
            continue
        if t == "into":
            gap = 0.0
            continue
        if t == "and":
            gap = 10.0
            continue
        if t in ("crest", "dip", "jump"):
            pending = {"crest": (2.5, 90.0), "dip": (-2.5, 90.0), "jump": (5.0, 40.0)}[t]  # (a jump: sharper)
            continue
        m = re.fullmatch(r"([lr])([1-6h])", t)
        if not m:
            raise ValueError(f"pacenote {toks[i - 1]!r} not understood (e.g. L4 long into R2 tightens 100 crest R5)")
        if gap:
            straight(gap)
        gap = 40.0
        # the game's world is left-handed (y mirrored against these numbers):
        # positive curvature here is a right-hander there
        d = -1.0 if m.group(1) == "l" else 1.0
        hairpin = m.group(2) == "h"
        sev = 1 if hairpin else int(m.group(2))
        mods = set()
        while i < len(toks) and toks[i] in ("long", "verylong", "short", "tightens", "opens"):
            mods.add(toks[i])
            i += 1
        r_lo, r_hi = SEVERITY_RADIUS[sev]
        r = 12.0 if hairpin else (r_lo + r_hi) / 2
        # a hairpin turns 135°: a full 170° put its legs too close together
        # for the ground beside them (the road may not come back near itself)
        ang = np.radians(135.0 if hairpin else (110.0 if sev <= 2 else 60.0))
        ang *= {"verylong": 2.2, "long": 1.6, "short": 0.5}.get(
            next((x for x in ("verylong", "long", "short") if x in mods), ""), 1.0
        )
        arc = r * ang
        ramp = min(max(0.25 * arc, 10.0), 60.0)
        n_r, n_c = max(int(ramp / ds), 1), max(int((arc - ramp) / ds), 1)
        f = np.linspace(1.0, 0.7 if "tightens" in mods else (1.4 if "opens" in mods else 1.0), n_c)
        seg = list(np.linspace(0.0, d / r, n_r)) + list(d / (r * f)) + list(np.linspace(d / (r * f[-1]), 0.0, n_r))
        kap.extend(seg)
        dz.extend([0.0] * len(seg))
        if pending is not None:  # the rise / drop right after the corner
            h_, L_ = pending
            n = int(L_ / ds)
            kap.extend([0.0] * n)
            dz.extend(list(h_ * np.sin(np.linspace(0.0, np.pi, n))))
            pending = None
    straight(40.0)
    return np.array(kap), np.array(dz)


# the game's pacenote words -> pacenote_plan's (None: no effect on the road)
_NOTE_SAME = {"into", "and", "long", "verylong", "short", "tightens", "opens", "crest", "dip"}
_NOTE_ALIAS = {
    "overcrest": "crest",
    "intodip": "dip",
    "jump": "jump",
    "jumpsmall": "jump",
    "overjump": "jump",
    "overjumpsmall": "jump",
    "jumpbig": "jump",
    "overbigjump": "jump",
    "tightenslate": "tightens",
    "openslate": "opens",
}


# the game's calls that don't shape the road (lowercase, from its tables)
_NOTE_IGNORED = set(
    """caution dontcut keepin keepout keepleft keepright keepmiddle brake heavybrake slowdown late sudden
    narrows narrowsoutside widens overbumps overbump bumps ditchinside ditchoutside cut smallcut bigcut
    overbridge badcamber inside over logsinside logsoutside ongravel onasphalt slippery uphill downhill
    throughgate throughtunnel atjunction atthejunction junction afterjunction gostraight goleft goright
    stopatmarshals finish afterfinish afterend atthehouse kinks jumpmaybe""".split()
)
# corners the game names in words: -> (direction letter, severity, modifier)
_NOTE_CORNERS = {"flat": ("6", None), "kink": ("6", "short"), "square": ("2", "short"), "acutehp": ("h", None)}


def _note_words(tok: str) -> list[str]:
    """One written word -> pacenote_plan's words (empty: no effect on the road)."""
    t = tok.lower()
    if t.replace(".", "", 1).isdigit() or t in _NOTE_SAME:
        return [t]
    if t in _NOTE_ALIAS:
        return [_NOTE_ALIAS[t]]
    if t in _NOTE_IGNORED or re.fullmatch(r"pause[0-9.]+s(_reset)?|tighten[1-6]|kinksstarting(left|right)", t):
        return []
    m = re.fullmatch(r"dist(\d+)", t)
    if m:
        return [m.group(1)]
    m = re.fullmatch(r"(l|r|left|right)(hp|openhp|[1-6])", t)
    if m:
        return [m.group(1)[0] + ("h" if m.group(2).endswith("hp") else m.group(2))]
    m = re.fullmatch(r"(left|right)(flat|kink|square|acutehp)", t)
    if m:
        sev, mod = _NOTE_CORNERS[m.group(2)]
        return [m.group(1)[0] + sev] + ([mod] if mod else [])
    raise ValueError(f"pacenote {tok!r} not understood (e.g. L4 long into R2 tightens 100 crest R5)")


@dataclass
class Character:
    """How a generated road is laid out, beyond its corner mix: straights
    between corners (m, drawn evenly from min to max), the share of corners
    turning the other way than the one before, and how hilly it is (1: the
    default climbs, crests and dips; 0: flat, 2: twice as steep, within
    MAX_GRADE), crests per km (a rise of 2-2.5 m over 70-90 m on the road: the
    smooth profile alone gave none the co-driver calls, where the game's own
    stages have about one per km) and jumps per km (sharper, called as
    jumps; the game's Swedish stages have them)."""

    straight_min: float = 25.0
    straight_max: float = 160.0
    alternate: float = 0.7
    hills: float = 1.0
    crests: float = 1.0
    jumps: float = 0.0
    follow: float = 1.0  # how closely corners follow the bent real road's (0: free curves)

    @classmethod
    def parse(
        cls,
        straights: str = "",
        alternate: float | None = None,
        hills: float | None = None,
        crests: float | None = None,
        jumps: float | None = None,
        follow: float | None = None,
    ) -> Character:
        """straights '25-160' (m); the others as given (None: the default)."""
        ch = cls()
        if follow is not None:
            if not 0 <= follow <= 1:
                raise ValueError("follow: a share from 0 (free curves) to 1")
            ch.follow = float(follow)
        if jumps is not None:
            if jumps < 0:
                raise ValueError("jumps: per km, 0 or more")
            ch.jumps = float(jumps)
        if crests is not None:
            if crests < 0:
                raise ValueError("crests: per km, 0 or more")
            ch.crests = float(crests)
        if straights.strip():
            lo, _, hi = straights.replace(" ", "").partition("-")
            ch.straight_min, ch.straight_max = float(lo), float(hi or lo)
            if not 0 <= ch.straight_min <= ch.straight_max:
                raise ValueError(f"straights: {straights!r} (use MIN-MAX in metres, e.g. 25-160)")
        if alternate is not None:
            if not 0 <= alternate <= 1:
                raise ValueError("alternate: a share from 0 to 1")
            ch.alternate = float(alternate)
        if hills is not None:
            if hills < 0:
                raise ValueError("hills: 0 (flat) or more")
            ch.hills = float(hills)
        return ch


def _curvature_plan(length: float, rng, mix: dict, ds: float, ch: Character | None = None):
    """Curvature along the road (1/m, + = left) every ds m: straights and
    corners in turn, each corner with linear entry and exit ramps (clothoids)
    and a constant middle; the severity from `mix` sets its radius, `ch` the
    straights and how often corners alternate."""
    step = _curvature_stepper(mix, ds, ch)
    k_out = []
    last_dir = 1
    while len(k_out) * ds < length:
        piece, last_dir = step(rng, last_dir)
        k_out += list(piece)
    return np.array(k_out[: int(length / ds)])


def _curvature_stepper(mix: dict, ds: float, ch: Character | None = None):
    """step(rng, last) -> (curvature of a straight and the corner after it,
    that corner's direction): one step of _curvature_plan."""
    ch = ch or Character()
    sev = np.array(sorted(mix))
    p = np.array([mix[k] for k in sev], float)
    p /= p.sum()

    def step(rng, last_dir):
        k_out = [0.0] * int(rng.uniform(ch.straight_min, ch.straight_max) / ds)  # straight
        s_ = int(rng.choice(sev, p=p))
        r = rng.uniform(*SEVERITY_RADIUS[s_])
        ang = np.radians(rng.uniform(25.0, 100.0) if s_ > 2 else rng.uniform(60.0, 170.0))
        d = -last_dir if rng.random() < ch.alternate else last_dir  # mostly alternating
        arc = r * ang
        ramp = min(max(0.25 * arc, 10.0), 60.0)
        n_r, n_c = max(int(ramp / ds), 1), max(int((arc - ramp) / ds), 1)  # ramps turn half as much each
        k_out += list(np.linspace(0.0, d / r, n_r)) + [d / r] * n_c + list(np.linspace(d / r, 0.0, n_r))
        return np.array(k_out), d

    return step


# generated roads: whole plans drawn first this many times, then built a step
# at a time (_chain_road)
CHAIN_AFTER = 20
FOLLOW_K = 1.0 / 250.0  # 1/m: a real road's curvature from which on it is a corner (radius 250 m)


def _follow_corners(kap: np.ndarray, follow: np.ndarray, rng, ds: float, strength: float = 1.0) -> np.ndarray:
    """kap with the corners of `follow` in it (see generate_middle, _follow_blend)."""
    w, target = _follow_blend(len(kap), follow, rng, ds, strength)
    return (1.0 - w) * kap + w * target


def _follow_blend(n: int, follow: np.ndarray, rng, ds: float, strength: float = 1.0):
    """(w, target) over n points: a road's curvature kap with the corners of
    `follow` in it is (1 - w) * kap + w * target. Within a
    real corner (|curvature| over FOLLOW_K, 15 m either side) the real
    curvature times a factor drawn per corner, blended in over those 15 m;
    `strength` (0-1) scales that blend (0: kap unchanged)."""
    from scipy.ndimage import binary_dilation, gaussian_filter1d

    f = np.zeros(n)
    m = min(n, len(follow))
    f[:m] = gaussian_filter1d(follow[:m], 3.0)  # (~6 m: its kinks smoothed)
    corner = binary_dilation(np.abs(f) > FOLLOW_K, iterations=max(int(15.0 / ds), 1))
    w = gaussian_filter1d(corner.astype(float), 15.0 / ds / 2)
    w[corner] = np.maximum(w[corner], 0.999)  # fully the real corner within it
    w *= strength
    scale = np.ones(n)
    idx = np.flatnonzero(corner)
    if len(idx):
        for run in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            scale[run[0] : run[-1] + 1] = 1.0 / rng.uniform(0.75, 1.3)  # radius x0.75-1.3
    scale = gaussian_filter1d(scale, 15.0 / ds / 2)
    return w, f * scale


def _first_crossing(xy: np.ndarray, ds: float, clearance: float, avoid: np.ndarray | None) -> int | None:
    """Index of the first point of a road (every ds m) that comes within
    `clearance` m of an earlier part of it (more than 3 clearances back
    along it) or of `avoid` (as generate_middle checks); None if clear."""
    from scipy.spatial import cKDTree

    first = None
    pairs = cKDTree(xy).query_pairs(clearance, output_type="ndarray")
    if len(pairs):
        far = np.abs(pairs[:, 0] - pairs[:, 1]) * ds > 3 * clearance
        if far.any():
            first = int(pairs[far].max(axis=1).min())
    if avoid is not None and len(avoid):
        n_skip = int(3 * clearance / ds)
        av = np.asarray(avoid)[: max(len(avoid) - n_skip, 1), :2]
        if len(xy) > n_skip:
            d_, _ = cKDTree(av).query(xy[n_skip:])
            hit = np.flatnonzero(d_ < clearance)
            if len(hit):
                first = min(first if first is not None else len(xy), int(hit[0]) + n_skip)
    return first


def _chain_road(
    step,
    n: int,
    p0: np.ndarray,
    heading0: float,
    ds: float,
    clearance: float,
    avoid: np.ndarray | None,
    rng,
    blend: tuple | None = None,
    stuck: int = 6,
    max_back: int = 16,
    budget: int | None = None,
) -> np.ndarray | None:
    """A road's curvature over n points (every ds m), built a step at a time
    (step(rng, last) -> (curvature of a straight and a corner, the corner's
    direction): the road model's chain of real straights and corners). A
    step is kept only if the road stays `clearance` m clear of itself (more
    than 3 clearances back along it) and of `avoid`; after `stuck` draws in
    a row that don't, the last steps are taken back (1, then 2, 4, ... up
    to 16). blend: (w, target) from _follow_blend, mixed in at each point
    (corners following the real road's ruts). None if no road was found."""
    from scipy.spatial import cKDTree

    lag = int(3 * clearance / ds)
    av_tree = None
    if avoid is not None and len(avoid):
        av = np.asarray(avoid)[: max(len(avoid) - lag, 1), :2]
        av_tree = cKDTree(av)
    w, target = blend if blend is not None else (None, None)
    steps: list = []  # (curvature as blended, direction after it)
    budget = budget or 40 * max(n // 100, 10)
    fails, back, furthest = 0, 1, 0

    def xy_of(kap_):
        h = heading0 + np.r_[0.0, np.cumsum(kap_[:-1] * ds)]
        return p0 + np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * ds, axis=0)]

    kap = np.zeros(0)
    for _ in range(budget):
        if len(kap) >= n:
            return kap[:n]
        last = steps[-1][1] if steps else 1.0
        raw, d = step(rng, last)
        i0, i1 = len(kap), min(len(kap) + len(raw), n)
        piece = np.asarray(raw[: i1 - i0], np.float64)
        if w is not None:
            piece = (1.0 - w[i0:i1]) * piece + w[i0:i1] * target[i0:i1]
        kap_ = np.r_[kap, piece]
        xy = xy_of(kap_)
        new = np.arange(i0, i1)
        ok = True
        if i1 > lag:  # near an earlier part of the road?
            for i, nb in zip(new, cKDTree(xy[: max(i1 - lag, 1)]).query_ball_point(xy[new], clearance)):
                if nb and min(nb) < i - lag:
                    ok = False
                    break
        if ok and av_tree is not None:  # near the start piece?
            far = new[new >= lag]
            if len(far) and av_tree.query(xy[far])[0].min() < clearance:
                ok = False
        if ok:
            steps.append((piece, d))
            kap, fails = kap_, 0
            if len(kap) > furthest:  # past the dead end: small steps back again
                furthest, back = len(kap), 1
            continue
        fails += 1
        if fails >= stuck and steps:  # a dead end: take back the last steps
            del steps[-min(back, len(steps)) :]
            kap = np.concatenate([p_ for p_, _ in steps]) if steps else np.zeros(0)
            fails, back = 0, min(back * 2, max_back)
    return None


def generate_middle(
    p0: np.ndarray,
    heading0: float,
    grade0: float,
    length: float,
    seed: int = 0,
    mix: dict | None = None,
    avoid: np.ndarray | None = None,
    end_grade: float = 0.0,
    clearance: float = 70.0,
    tries: int = 200,
    notes: str | None = None,
    character: Character | None = None,
    follow: np.ndarray | None = None,
    model=None,
) -> np.ndarray:
    """A generated road from p0 (3,) heading heading0 (rad, x axis = 0) and
    grade grade0: about `length` m of straights and corners (see
    _curvature_plan; with `model`, a roadmodel.RoadModel, real stages'
    straights and corners, the mix choosing their severities, or the
    model's own shares without one), its height a smooth, grade-limited profile ending at
    end_grade. Layouts that come within `clearance` m of themselves (or of
    the points `avoid`) are rejected and drawn again. Returns (N, 3) every 2 m.

    follow: the curvature (1/m, every 2 m from the start) of the real road
    that will be bent onto this one (its surface: ruts, verges, puddles).
    Where it has a corner, the generated road turns the same way there, its
    radius drawn 0.75-1.3 times the real one's: a real corner's ruts (they
    cut across it) bent onto a generated straight crossed the road at an
    angle, seen in a drive as waves. How closely: the character's follow
    (0: free curves, the ruts may cut across them)."""
    from scipy.ndimage import gaussian_filter1d

    ds = 2.0
    mix_asked = mix
    mix = mix or DEFAULT_MIX
    ch = character or Character()
    planned = pacenote_plan(notes, ds) if notes else None  # a road written as pacenotes
    # the plan drawn as a whole first (the first plain draws, as before);
    # then built a step at a time, each kept only if the road stays clear of
    # itself (_chain_road): long roads (23.5 km) found no clear whole draw
    n_plain = 1 if planned is not None else min(tries, CHAIN_AFTER)
    n_draws = n_plain if planned is not None else tries
    for k in range(n_draws):
        rng = np.random.default_rng(seed * 1000 + k)
        follow_ = planned is None and follow is not None and len(follow) and ch.follow > 0
        if planned is not None:
            kap = planned[0]
        elif k >= n_plain:
            step = model.stepper(mix_asked) if model is not None else _curvature_stepper(mix, ds, ch)
            n_ = int(length / ds)
            blend = _follow_blend(n_, np.asarray(follow, np.float64), rng, ds, ch.follow) if follow_ else None
            kap = _chain_road(step, n_, p0[:2], heading0, ds, clearance, avoid, rng, blend)
            if kap is None:
                continue
        else:
            kap = model.plan(length, rng, mix_asked) if model is not None else _curvature_plan(length, rng, mix, ds, ch)
            if follow_:
                kap = _follow_corners(kap, np.asarray(follow, np.float64), rng, ds, ch.follow)
        h = heading0 + np.r_[0.0, np.cumsum(kap[:-1] * ds)]
        xy = p0[:2] + np.r_[[np.zeros(2)], np.cumsum(np.c_[np.cos(h), np.sin(h)][:-1] * ds, axis=0)]
        # long climbs and descents (~120 m smoothing) with crests and dips on
        # them (~40 m smoothing); the long ones alone felt flat. The short ones
        # keep the vertical radius around 1 km (no jumps out of nowhere)
        g_long = gaussian_filter1d(rng.normal(0.0, 1.0, len(kap)), 60.0)
        g_short = gaussian_filter1d(rng.normal(0.0, 1.0, len(kap)), 20.0)
        g = g_long / max(float(g_long.std()), 1e-9) * 0.055 + g_short / max(float(g_short.std()), 1e-9) * 0.025
        g_real = model.grade_plan(len(kap), rng) if model is not None and planned is None else None
        if g_real is not None:  # the real roads' height profiles instead
            g = g_real
        g = g * ch.hills
        if planned is None and ch.crests > 0:
            # crests the co-driver calls, about ch.crests per km: a rise of
            # 2-2.5 m over 70-90 m (sharper ones read as jumps), added to the
            # grade (the limit below holds)
            s_c = 100.0 + rng.exponential(1000.0 / ch.crests)
            while s_c < len(g) * ds - 150.0:
                L_c, h_c = rng.uniform(70.0, 90.0), rng.uniform(2.0, 2.5)
                i0, i1 = int(s_c / ds), int((s_c + L_c) / ds)
                g[i0:i1] += h_c * np.pi / L_c * np.cos(np.linspace(0.0, np.pi, i1 - i0))
                s_c += L_c + 100.0 + rng.exponential(1000.0 / ch.crests)
        if planned is None and ch.jumps > 0:
            # jumps, about ch.jumps per km: a sharper rise of 1.6-2.2 m over
            # 26-34 m (its own random draws: no jumps, the same road as before)
            rng_j = np.random.default_rng(seed * 7919 + k)
            s_c = 150.0 + rng_j.exponential(1000.0 / ch.jumps)
            while s_c < len(g) * ds - 150.0:
                L_c, h_c = rng_j.uniform(26.0, 34.0), rng_j.uniform(1.6, 2.2)
                i0, i1 = int(s_c / ds), int((s_c + L_c) / ds)
                g[i0:i1] += h_c * np.pi / L_c * np.cos(np.linspace(0.0, np.pi, i1 - i0))
                s_c += L_c + 150.0 + rng_j.exponential(1000.0 / ch.jumps)
        g = np.clip(g, -MAX_GRADE, MAX_GRADE)
        n = len(g)
        w0 = np.clip(1.0 - np.arange(n) * ds / 80.0, 0.0, 1.0)  # starts with the incoming grade
        w1 = np.clip(1.0 - (n - 1 - np.arange(n)) * ds / 80.0, 0.0, 1.0)  # ends with the outgoing one
        g = g * (1 - w0) * (1 - w1) + grade0 * w0 + end_grade * w1
        z = p0[2] + np.r_[0.0, np.cumsum(g[:-1] * ds)]
        if planned is not None:
            z = z + planned[1][: len(z)]  # crests and dips
        P = np.c_[xy, z]
        # clearance from itself (points more than 3 clearances apart along
        # the road) and from the start piece
        if _first_crossing(P[:, :2], ds, clearance, avoid) is not None:
            continue
        return P
    if planned is not None:
        raise ValueError(
            "the pacenotes make a road that comes back near itself (within "
            f"{clearance:.0f} m): add straights (numbers) or turn the other way somewhere"
        )
    raise ValueError(f"no generated road of {length:.0f} m kept clear of itself in {tries} tries")


def road_stats(P: np.ndarray) -> dict:
    """What a road is like, read from its own pacenotes (as the co-driver
    calls it) and its heights: length, corners per km and by severity,
    hairpins, straights (the distance calls), crests and dips, climb and
    descent, steepest grade, height range."""
    from ..geometry import arclength
    from ..pacenotes import generate

    P = np.asarray(P, np.float64)
    s = arclength(P)
    notes = [n.text.split() for n in generate(P, 2.0)]
    sev = {k: 0 for k in ("HP", "1", "2", "3", "4", "5", "6")}
    dists, crests, jumps, dips = [], 0, 0, 0
    for toks in notes:
        for t in toks:
            m = re.fullmatch(r"(?:Left|Right)(HP|[1-6])", t)
            if m:
                sev[m.group(1)] += 1
            elif t.startswith("Dist") and t[4:].isdigit():
                dists.append(int(t[4:]))
            elif t == "OverJumpSmall":
                jumps += 1
            elif t == "OverCrest":
                crests += 1
            elif t == "Dip":
                dips += 1
    dz = np.diff(P[:, 2])
    ds = np.maximum(np.diff(s), 1e-9)
    km = max(float(s[-1]) / 1000.0, 1e-9)
    n_c = sum(sev.values())
    return {
        "length_km": round(km, 2),
        "corners": n_c,
        "corners_per_km": round(n_c / km, 1),
        "by_severity": sev,
        "slow_medium_fast": (sev["HP"] + sev["1"] + sev["2"], sev["3"] + sev["4"], sev["5"] + sev["6"]),
        "straights_called": len(dists),
        "straight_mean_m": round(float(np.mean(dists)), 0) if dists else 0,
        "straight_longest_m": max(dists) if dists else 0,
        "crests": crests,
        "jumps": jumps,
        "dips": dips,
        "climb_m": round(float(dz[dz > 0].sum()), 0),
        "descent_m": round(float(-dz[dz < 0].sum()), 0),
        "max_grade_pct": round(float(np.abs(dz / ds).max()) * 100, 1) if len(dz) else 0.0,
        "height_range_m": round(float(P[:, 2].max() - P[:, 2].min()), 0),
    }


def stats_line(st: dict) -> str:
    """road_stats as one line for reports."""
    sv = st["by_severity"]
    smf = st["slow_medium_fast"]
    return (
        f"{st['length_km']} km, {st['corners']} corners ({st['corners_per_km']}/km; slow/medium/fast "
        f"{smf[0]}/{smf[1]}/{smf[2]}; hairpins {sv['HP']}, "
        + " ".join(f"{k}:{sv[k]}" for k in ("1", "2", "3", "4", "5", "6"))
        + f"), straights {st['straight_mean_m']:.0f} m on average (longest {st['straight_longest_m']} m), "
        f"{st['crests']} crests, {st['jumps']} jumps, {st['dips']} dips, climb {st['climb_m']:.0f} m / descent "
        f"{st['descent_m']:.0f} m, max grade {st['max_grade_pct']} %, heights within {st['height_range_m']:.0f} m"
    )


def ground_field(cl: np.ndarray, seed: int = 0, hill_amp: float = 60.0, near_amp: float = 15.0, relief: float = 1.0):
    """Height of the surrounding ground, H(xy (N, 2)) -> z (N,) in metres: at
    the road's height along the route (smoothly averaged), with relief from
    20 m out, full by 80 m (near_amp: typical height of hillsides and hollows beside the
    road, ~150 m across) and gentle hills further out (low-frequency value
    noise, growing with distance). relief scales both (0: a flat valley
    floor at the road's height, 2: twice as hilly)."""
    scale = float(relief)
    hill_amp, near_amp = hill_amp * scale, near_amp * scale
    from scipy.ndimage import gaussian_filter
    from scipy.interpolate import RegularGridInterpolator
    from scipy.spatial import cKDTree

    R = resample(np.asarray(cl, np.float64), 10.0)
    tree = cKDTree(R[:, :2])
    Rc = resample(np.asarray(cl, np.float64), 25.0)  # (for the road's height around: 64 points, 1.6 km)
    tree_c = cKDTree(Rc[:, :2])
    rng = np.random.default_rng(seed + 7)
    lo, hi = R[:, :2].min(0) - 8000.0, R[:, :2].max(0) + 8000.0
    cell = 250.0
    gx, gy = np.arange(lo[0], hi[0] + cell, cell), np.arange(lo[1], hi[1] + cell, cell)
    noise = gaussian_filter(rng.normal(0.0, 1.0, (len(gx), len(gy))), 3.0)
    noise /= max(np.abs(noise).max(), 1e-9)
    hills = RegularGridInterpolator((gx, gy), noise, bounds_error=False, fill_value=0.0)
    # relief near the road (hillsides rising on one side, falling on the
    # other): at road height out to 200 m, the land around felt flat
    lo2, hi2 = R[:, :2].min(0) - 600.0, R[:, :2].max(0) + 600.0
    cell2 = 40.0
    gx2, gy2 = np.arange(lo2[0], hi2[0] + cell2, cell2), np.arange(lo2[1], hi2[1] + cell2, cell2)
    near_noise = gaussian_filter(rng.normal(0.0, 1.0, (len(gx2), len(gy2))), 2.5)
    near_noise /= max(float(near_noise.std()), 1e-9)
    relief = RegularGridInterpolator((gx2, gy2), near_noise, bounds_error=False, fill_value=0.0)

    def H(xy):
        xy = np.atleast_2d(xy)[:, :2]
        d, _ = tree.query(xy, k=1)
        d = d[:, None]
        # The road's height around: weighted by how much farther than the
        # nearest point (a kernel that widens with the distance), over 1.6 km
        # of road: with inverse distances over the 8 nearest points (~80 m of
        # one stretch) the ground jumped by the height between two stretches
        # where the nearer one changed, up to 70 m cliffs ~250 m out on a
        # 24 km Hafren South
        dc, idx = tree_c.query(xy, k=min(64, len(Rc)))
        dc = np.atleast_2d(dc.T).T
        idx = np.atleast_2d(idx.T).T
        sig = 0.6 * dc[:, :1] + 20.0
        w = np.exp(-(((dc - dc[:, :1]) / sig) ** 2)) * np.clip(1.0 - dc / np.maximum(dc[:, -1:], 1e-9), 0.0, 1.0)
        z_near = (Rc[idx, 2] * w).sum(1) / np.maximum(w.sum(1), 1e-12)
        near = np.clip((d[:, 0] - 20.0) / 60.0, 0.0, 1.0)
        # hills rising to a ridge ~900 m out, then the land falls away: rising
        # all the way, the generated ground's edge (its tiles reach ~2 km) was
        # its highest point, a flat-topped wall on the horizon
        ridge = np.clip((d[:, 0] - 200.0) / 700.0, 0.0, 1.0)
        fade = np.clip(1.0 - (d[:, 0] - 900.0) / 800.0, 0.0, 1.0)
        return (
            z_near
            + near_amp * near * relief(xy)
            + hill_amp * ridge * fade * (0.6 + hills(xy))
            + scale * 0.02 * np.clip(d[:, 0] - 200.0, 0.0, 700.0) * ridge
            - scale * 0.1 * np.maximum(d[:, 0] - 900.0, 0.0)
        )

    return H


def strip_inside(strip: Strip, cell: float = 5.0):
    """How far points lie inside a road strip (road and terrain; m, <= 0
    outside): xy (N, 2) -> (N,), from its triangles rasterised every `cell` m (its
    outline is ragged: on the inside of tight corners and where the route
    comes back near itself it reaches out only ~20-60 m, elsewhere 150 m,
    changing within a few metres along the road)."""
    from scipy.ndimage import distance_transform_edt

    from .drivecheck import Collision, probe

    A = np.concatenate(
        [
            np.asarray(V, np.float64)[np.asarray(T, np.int64)]
            for V, T in ((strip.road_v, strip.road_t), (strip.terrain_v, strip.terrain_t))
        ]
    )
    V = A.reshape(-1, 3)
    col = Collision(A, np.zeros(len(A), int), np.ones(len(A)), [""], [""])
    lo = V[:, :2].min(0) - 2 * cell
    shape = np.ceil((V[:, :2].max(0) + 2 * cell - lo) / cell).astype(int) + 1
    gx, gy = np.meshgrid(*(lo[k] + np.arange(shape[k]) * cell for k in range(2)), indexing="ij")
    Q = np.c_[gx.ravel(), gy.ravel()]
    z, _ = probe(col, Q, np.full(len(Q), 1e6), above=0.0)
    mask = np.isfinite(z).reshape(shape)
    depth = distance_transform_edt(mask) * cell - 0.5 * cell  # cell centres: half a cell to the edge
    # the strip's road's lowest surface within ~25 m: a ground grid vertex
    # there stays under it (the grid's triangles reach ~20 m from a vertex;
    # where the strip is narrow, a road in a cutting, the grid came up
    # through the road). Only the road's: kept under all of the strip, the
    # grid's triangles dipped metres under the strip's edges.
    from scipy.ndimage import minimum_filter

    road_col = Collision(
        A[: len(strip.road_t)], np.zeros(len(strip.road_t), int), np.ones(len(strip.road_t)), [""], [""]
    )
    z_road, _ = probe(road_col, Q, np.full(len(Q), 1e6), above=0.0)
    z_road = z_road.reshape(shape)
    low = minimum_filter(np.where(np.isfinite(z_road), z_road, np.inf), size=11, mode="nearest")

    def cells(xy, grid, fill):
        xy = np.atleast_2d(np.asarray(xy, np.float64))[:, :2]
        ij = np.round((xy - lo) / cell).astype(int)
        ok = (ij >= 0).all(1) & (ij[:, 0] < shape[0]) & (ij[:, 1] < shape[1])
        out = np.full(len(xy), fill)
        out[ok] = grid[ij[ok, 0], ij[ok, 1]]
        return out

    def inside(xy):
        return cells(xy, depth, -cell)

    def lowest(xy):
        """The strip's road's lowest surface within ~25 m of xy (inf where none)."""
        return cells(xy, low, np.inf)

    inside.lowest = lowest
    return inside


def grid_surface(cl: np.ndarray, H, margin: float = 2500.0, spacing: float = 30.0):
    """H as the ground tiles show it (ground_tiles with the same cl, margin
    and spacing, before the sink): sampled on their grid and linear on their
    triangles. The road strip's edge blends into this, so it meets the tiles
    exactly (into H itself it missed them by up to metres: the relief
    changes within one 30 m grid cell)."""
    R = resample(np.asarray(cl, np.float64), 10.0)
    lo = R[:, :2].min(0) - margin

    def surface(xy):
        xy = np.atleast_2d(np.asarray(xy, np.float64))[:, :2]
        g = (xy - lo) / spacing
        a = np.floor(g)
        u, v = (g - a).T
        p00 = lo + a * spacing
        z00, z10, z01, z11 = (H(p00 + np.array(o) * spacing) for o in ((0, 0), (1, 0), (0, 1), (1, 1)))
        # the tiles' triangles: (a, b), (a+1, b), (a, b+1) and the other half
        low = u + v <= 1.0
        return np.where(
            low,
            z00 + u * (z10 - z00) + v * (z01 - z00),
            z11 + (1 - u) * (z01 - z11) + (1 - v) * (z10 - z11),
        )

    return surface


def ground_tiles(
    cl: np.ndarray,
    H,
    margin: float = 2500.0,
    spacing: float = 30.0,
    n_side: int = 70,
    sink_m: float = 150.0,
    inside=None,
):
    """The surrounding ground as square grid tiles (n_side x n_side vertices,
    `spacing` apart) over the route's surroundings: [(V (N, 3), T (M, 3), uv)].
    Under the road's own strip (within sink_m of the route) the grid sinks
    by up to 3 m, so it never shows through the strip's terrain. inside(xy)
    -> m inside the strip (strip_inside): the grid sinks only that far
    inside it, fully 1.5 grid spacings in (a grid triangle reaching out of
    the strip must not dip under its edge: steps of up to 3 m that looked
    like holes beside the road)."""
    from scipy.spatial import cKDTree

    R = resample(np.asarray(cl, np.float64), 10.0)
    tree = cKDTree(R[:, :2])
    lo, hi = R[:, :2].min(0) - margin, R[:, :2].max(0) + margin
    size = spacing * (n_side - 1)
    tiles = []
    i = np.arange(n_side)
    gi, gj = np.meshgrid(i, i, indexing="ij")
    T = []
    for a in range(n_side - 1):
        for b in range(n_side - 1):
            v0 = a * n_side + b
            T.append([v0, v0 + n_side, v0 + 1])
            T.append([v0 + 1, v0 + n_side, v0 + n_side + 1])
    T = np.array(T)
    for x0 in np.arange(lo[0], hi[0], size):
        for y0 in np.arange(lo[1], hi[1], size):
            XY = np.c_[x0 + gi.ravel() * spacing, y0 + gj.ravel() * spacing]
            Z = H(XY)
            d, _ = tree.query(XY)
            s = np.clip(1.0 - d / sink_m, 0.0, 1.0)
            if inside is not None:
                m_in = inside(XY)
                s = np.minimum(s, np.clip(m_in / (1.5 * spacing), 0.0, 1.0))
            Z = Z - 3.0 * s * s * (3 - 2 * s)
            if inside is not None and hasattr(inside, "lowest"):
                # inside a narrow strip (a road in a cutting, squeezed on the
                # inside of corners) the grid sank too little and came up
                # through the road: as far down as needed there, no further
                in_ = m_in > 0
                Z[in_] = np.minimum(Z[in_], inside.lowest(XY[in_]) - 0.3)
            tiles.append((np.c_[XY, Z], T.copy(), XY / TERRAIN_UV_M))
    return tiles


def road_uvs(V: np.ndarray, cl: np.ndarray, half) -> list[np.ndarray]:
    """UV0-UV3 (each (N, 2)) for road vertices V (N, 3) along route cl, in
    the layout of the game's own road meshes (measured on Hafren South's by
    ACRMapGenerator, icq4ever): UV0 a tiling 2.0 m across x 3.6 m along per
    repeat; UV1 U across the road 0.25-0.75 edge to edge (the roadsides the
    rest), V 7.2 m along; UV2 the driven line's coordinates, U 0.5 -
    across / 5.5 m, V 100 m along (the materials' wheel lines and loose
    gravel go by these); UV3 (-0.61, +0.61) x across in m, nothing along
    (the same on the road meshes of every rally; their UV4, the mirror of
    UV2, has no channel left here; as UV2's mirror, 100 m along, UV3 drew
    faint wheel lines). half: the road's half width, one value or one per
    point of cl."""
    from scipy.spatial import cKDTree

    C = resample(np.asarray(cl, np.float64), 1.0)
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(C[:, :2], axis=0), axis=1))]
    t = np.gradient(C[:, :2], axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    n = np.c_[-t[:, 1], t[:, 0]]
    hw = np.atleast_1d(np.asarray(half, np.float64))
    if hw.size > 1:
        s_in = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(np.asarray(cl)[:, :2], axis=0), axis=1))]
        hw = np.interp(s, s_in, np.resize(hw, len(s_in)))
    else:
        hw = np.full(len(s), float(hw[0]))
    _, i = cKDTree(C[:, :2]).query(np.asarray(V)[:, :2])
    d = np.asarray(V)[:, :2] - C[i, :2]
    along = s[i] + (d * t[i]).sum(1)
    across = (d * n[i]).sum(1)
    hw_i = np.maximum(hw[i], 0.5)
    # UV1 U: the road 0.25-0.75 edge to edge, then the roadside band out to
    # 0 / 1 over VERGE_M m of verge (the material frays the gravel into the
    # grass there: a road ending at its edge looked cut out)
    a_ = np.abs(across)
    u1 = np.where(a_ <= hw_i, 0.25 * a_ / hw_i, 0.25 + 0.25 * np.clip((a_ - hw_i) / VERGE_M, 0.0, 1.0))
    return [
        np.c_[across / 2.0, along / 3.6],
        np.c_[0.5 + np.sign(across) * u1, along / 7.2],
        np.c_[0.5 - across / 5.5, along / 100.0],
        np.c_[-0.61 * across, 0.61 * across],
    ]


def keep_under(tiles, pts: np.ndarray, margin: float = 0.3, rounds: int = 4) -> int:
    """Lower ground tile triangles that come within `margin` m of points
    (N, 3) above them (a road's vertices): all three corners of such a
    triangle by what it lacks. The grid's triangles are 30 m wide: over a
    road in a cutting, where the strip is narrow, one rested its corners on
    both banks and covered the road. Changes the tiles in place; returns
    the corners lowered."""
    from .drivecheck import Collision, probe

    P = np.asarray(pts, np.float64)
    n_low = 0
    for _ in range(rounds):
        moved = 0
        for V, T, _uv in tiles:
            col = Collision(V[T], np.zeros(len(T), int), np.ones(len(T)), [""], [""])
            lo, hi = V[:, :2].min(0), V[:, :2].max(0)
            sel = np.all((P[:, :2] >= lo) & (P[:, :2] <= hi), axis=1)
            if not sel.any():
                continue
            z, tri = probe(col, P[sel, :2], np.full(int(sel.sum()), 1e6), above=0.0)
            need = z - (P[sel, 2] - margin)
            bad = np.isfinite(need) & (need > 0)
            if not bad.any():
                continue
            drop = np.zeros(len(V))
            for t_, d_ in zip(tri[bad], need[bad]):
                drop[T[t_]] = np.maximum(drop[T[t_]], d_ + 0.05)
            V[:, 2] -= drop
            moved += int((drop > 0).sum())
        n_low += moved
        if not moved:
            break
    return n_low


def coarse(V: np.ndarray, uv: np.ndarray, n_side: int, k: int):
    """A ground tile at every k-th grid point (for the template's lower LODs)."""
    idx = np.arange(0, n_side, k)
    if idx[-1] != n_side - 1:
        idx = np.r_[idx, n_side - 1]
    m = len(idx)
    sel = (idx[:, None] * n_side + idx[None, :]).ravel()
    T = []
    for a in range(m - 1):
        for b in range(m - 1):
            v0 = a * m + b
            T.append([v0, v0 + m, v0 + 1])
            T.append([v0 + 1, v0 + m, v0 + m + 1])
    return V[sel], np.array(T), uv[sel]


class Bend:
    """Bends real road onto a generated one: a point of the source road given
    as (distance along the source route s, lateral offset l, height above it)
    goes to the same values on the generated road. Source distances
    [s_a, s_b] land on the new route from new_a on."""

    def __init__(self, src_pts, src_s, s_a, s_b, new_cl, new_a, lim):
        from scipy.spatial import cKDTree

        s = np.arange(max(s_a - 20.0, src_s[0]), min(s_b + 20.0, src_s[-1]), 1.0)
        self.C = np.c_[[np.interp(s, src_s, src_pts[:, k]) for k in range(3)]].T
        self.s = s
        t = np.gradient(self.C[:, :2], axis=0)
        self.t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        self.tree = cKDTree(self.C[:, :2])
        # the whole source road: a point belongs to the bent stretch only if
        # that is its nearest road (where the road passes itself, e.g. after a
        # hairpin, the other leg was bent along: a second road beside the new
        # one, with its stones)
        self.full, self.full_s = cKDTree(np.asarray(src_pts)[:, :2]), np.asarray(src_s, np.float64)
        self.s_a, self.s_b, self.lim = s_a, s_b, lim
        self.new = np.asarray(new_cl, np.float64)
        self.new_s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(self.new[:, :2], axis=0), axis=1))]
        tn = np.gradient(self.new[:, :2], axis=0)
        self.new_t = tn / np.maximum(np.linalg.norm(tn, axis=1, keepdims=True), 1e-9)
        self.new_a = new_a
        self.k, self.hw = 1.0, None  # see widen()

    def widen(self, k: float, hw):
        """Road k times as wide: lateral offsets within the road's half width
        hw(s) (s: source distance) scaled by k, those beyond moved out by
        (k - 1) hw."""
        self.k, self.hw = float(k), hw

    def lat_out(self, lat, s):
        """A source lateral offset -> the new road's (with the widening)."""
        if self.k == 1.0 or self.hw is None:
            return lat
        hw = self.hw(s)
        return np.where(np.abs(lat) <= hw, lat * self.k, lat + np.sign(lat) * (self.k - 1.0) * hw)

    def lat_in(self, lat, s):
        """The inverse of lat_out: a new road's lateral offset -> the source's."""
        if self.k == 1.0 or self.hw is None:
            return lat
        hw = self.hw(s)
        return np.where(np.abs(lat) <= self.k * hw, lat / self.k, lat - np.sign(lat) * (self.k - 1.0) * hw)

    def source(self, P):
        """World points (N, 3) m -> (distance along the source road, lateral
        offset from it (m, + = left))."""
        P = np.atleast_2d(np.asarray(P, np.float64))
        _, i = self.tree.query(P[:, :2])
        d = P[:, :2] - self.C[i, :2]
        n = np.c_[-self.t[i, 1], self.t[i, 0]]
        return self.s[i] + (d * self.t[i]).sum(1), (d * n).sum(1)

    def __call__(self, P, lim=None):
        """World points (N, 3) m -> (new points (N, 3), inside (N,) bool);
        lim: lateral limit for `inside` (default: the one given)."""
        lim = self.lim if lim is None else lim
        P = np.atleast_2d(np.asarray(P, np.float64))
        s, lat = self.source(P)
        # (the route's height at s, not at its nearest 1 m sample: that stepped
        # every metre on a grade, up to 5 cm at 10 %: ridges across the bent
        # road a metre apart, seen in a drive as waves)
        dz = P[:, 2] - np.interp(s, self.s, self.C[:, 2])
        inside = (s >= self.s_a) & (s <= self.s_b) & (np.abs(lat) <= lim)
        if inside.any():
            _, j = self.full.query(P[inside, :2])
            s_own = self.full_s[j]
            inside[np.flatnonzero(inside)] = (s_own >= self.s_a - 20.0) & (s_own <= self.s_b + 20.0)
        sn = np.clip(self.new_a + (s - self.s_a), 0.0, self.new_s[-1])
        cx = np.interp(sn, self.new_s, self.new[:, 0])
        cy = np.interp(sn, self.new_s, self.new[:, 1])
        cz = np.interp(sn, self.new_s, self.new[:, 2])
        tx = np.interp(sn, self.new_s, self.new_t[:, 0])
        ty = np.interp(sn, self.new_s, self.new_t[:, 1])
        nrm = np.hypot(tx, ty)
        tx, ty = tx / nrm, ty / nrm
        lat = self.lat_out(lat, s)
        return np.c_[cx - ty * lat, cy + tx * lat, cz + dz], inside


class RealSection:
    """The source stage's real cross-section along its route, from its
    collision triangles (metres, world, z up): the ground's height above the
    route line at (distance along the route s, lateral offset lat, + = left),
    and the road's half width (where its surface material runs out)."""

    def __init__(self, tris, road_tri, src_pts, src_s):
        from .drivecheck import Collision

        self.col = Collision(
            tris=np.asarray(tris, np.float64),
            mesh=np.asarray(road_tri, np.int64),
            up=np.ones(len(tris)),
            materials=[],
            actors=[],
        )
        self.road_tri = np.asarray(road_tri, bool)
        self.pts, self.src_s = np.asarray(src_pts, np.float64), np.asarray(src_s, np.float64)
        t = np.gradient(self.pts[:, :2], axis=0)
        self.t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)

    def _frame(self, s):
        c = np.c_[[np.interp(s, self.src_s, self.pts[:, k]) for k in range(3)]].T
        tx, ty = np.interp(s, self.src_s, self.t[:, 0]), np.interp(s, self.src_s, self.t[:, 1])
        nrm = np.maximum(np.hypot(tx, ty), 1e-9)
        return c, np.c_[-ty / nrm, tx / nrm]

    def _probe(self, s, lat):
        from .drivecheck import probe

        s, lat = np.broadcast_arrays(np.asarray(s, np.float64), np.asarray(lat, np.float64))
        c, n = self._frame(s.ravel())
        Q = c[:, :2] + n * lat.ravel()[:, None]
        # the highest surface up to 15 m over the route line (embankments),
        # nothing higher (bridges, other roads above)
        z, ti = probe(self.col, Q, c[:, 2], above=15.0)
        return (z - c[:, 2]).reshape(s.shape), ti.reshape(s.shape)

    def dz(self, s, lat):
        """Ground height above the route line (NaN where there is none)."""
        return self._probe(s, lat)[0]

    def half_width(self, s, step: float = 0.25, reach: float = 10.0):
        """The road's half width at each s: the farther edge of the run of road
        surface around the route line (median over ~25 m)."""
        s = np.asarray(s, np.float64)
        lat = np.arange(-reach, reach + step / 2, step)
        _, ti = self._probe(s[:, None], lat[None, :])
        road = (ti >= 0) & self.road_tri[np.maximum(ti, 0)]
        mid = len(lat) // 2
        hw = np.full(len(s), np.nan)
        for k in range(len(s)):
            r = road[k]
            if not r[mid - 2 : mid + 3].any():
                continue
            lo = mid
            while lo > 0 and r[lo - 1]:
                lo -= 1
            hi = mid
            while hi < len(lat) - 1 and r[hi + 1]:
                hi += 1
            hw[k] = max(-lat[lo], lat[hi]) + step / 2
        ok = np.isfinite(hw)
        if not ok.any():
            return hw
        hw = np.interp(s, s[ok], hw[ok])
        k = max(1, int(round(25.0 / max(np.median(np.diff(s)) if len(s) > 1 else 25.0, 1e-6))))
        from scipy.ndimage import median_filter

        return median_filter(hw, size=k, mode="nearest")


def sub_mesh(V, T, uv, rows, r0: int, r1: int):
    """The triangles of cross-section rows [r0, r1), with their own vertices."""
    sel = (rows >= r0) & (rows < r1)
    used, inv = np.unique(T[sel], return_inverse=True)
    return V[used], inv.reshape(-1, 3), uv[used]


def cut_plan(strip, caps: list, partial: bool = False) -> list[tuple[int, int]]:
    """Cut a strip along the route into consecutive row ranges, one per
    template. strip: one Strip, or one per LOD (each LOD's rows twice as far
    apart as the one before); caps[k] = (road caps, terrain caps) of the k-th
    template, each (vertices, triangles) or a list of them per LOD. Every
    LOD must fit (with only LOD0 checked, a template's coarse LODs stayed
    empty and the coarse filler showed through at a distance). Raises
    ValueError if the templates can't hold the whole strip, unless partial
    (the rows that fit, from the start)."""
    strips = strip if isinstance(strip, (list, tuple)) else [strip]
    s0_ = strips[0]
    n_rows = int(max(s0_.road_row.max(), s0_.terrain_row.max())) + 1
    out, r0 = [], 0
    for road_c, terr_c in caps:
        if r0 >= n_rows:
            break
        road_c = road_c if isinstance(road_c, list) else [road_c]
        terr_c = terr_c if isinstance(terr_c, list) else [terr_c]

        def fits(r1):
            for k, st in enumerate(strips[: min(len(road_c), len(terr_c))]):
                f = 2**k  # LOD k's rows are f times as far apart
                a_, b_ = r0 // f, -(-r1 // f)
                a = sub_mesh(st.road_v, st.road_t, st.road_uv, st.road_row, a_, b_)
                b = sub_mesh(st.terrain_v, st.terrain_t, st.terrain_uv, st.terrain_row, a_, b_)
                (rv, rt), (tv, tt) = road_c[k], terr_c[k]
                if not (len(a[0]) <= rv and len(a[1]) <= rt and len(b[0]) <= tv and len(b[1]) <= tt):
                    return False
            return True

        lo, hi = r0, n_rows  # largest r1 that fits (binary search)
        if not fits(r0 + 1):
            continue
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fits(mid):
                lo = mid
            else:
                hi = mid - 1
        out.append((r0, lo))
        r0 = lo
    if r0 < n_rows and not partial:
        raise ValueError(f"templates hold {r0} of {n_rows} cross-section rows")
    return out


def profile(half_road: float, reach: float):
    """Lateral offsets (m, + = left) and heights relative to the route line:
    2 % crown on the road, a verge falling to a 0.6 m ditch, then a bank rising
    gently out to `reach`."""
    out = np.array([5.5, 7.0, 10.0, 15.0, 22.0, 32.0, 45.0, 60.0, 80.0, 100.0])
    out = out[(out > half_road + 2.0 + 1e-6) & (out < reach - 1e-6)]
    side = np.r_[half_road + 1.0, half_road + 2.0, out, reach]
    # columns about every 0.5 m across the road: room for the wheel ruts
    # (RUT_*; 7 columns, 1.3 m apart, had none)
    n_road = max(7, int(np.ceil(2 * half_road / 0.5)) + 1)
    road = np.linspace(-half_road, half_road, n_road + (n_road % 2 == 0))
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


def _fold_radii(C: np.ndarray, n: np.ndarray, window: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Per cross-section row, how far its offsets may reach on the left and
    on the right (m) before they cross a neighbouring row's: two rows' offset
    lines meet at ds / dtheta on the inside of the turn between them. Read
    from the rows' own normals, the tightest within `window` rows either side
    (a smoothed curvature ran larger where corners tighten quickly: 30 m
    corners one after the other folded the terrain on their inside into
    holes, which the collision left out)."""
    from scipy.ndimage import maximum_filter1d

    th = np.unwrap(np.arctan2(n[:, 1], n[:, 0]))
    ds = np.maximum(np.linalg.norm(np.diff(C[:, :2], axis=0), axis=1), 1e-9)
    k = np.diff(th) / ds  # per pair of rows (1/m, + = turning left)
    if not len(k):
        return np.full(len(C), 1e5), np.full(len(C), 1e5)
    k = np.r_[k, k[-1]]  # row i: pairs i (and, by the window, i - 1)
    size = 2 * window + 1
    k_left = maximum_filter1d(np.maximum(k, 0.0), size, mode="nearest")
    k_right = maximum_filter1d(np.maximum(-k, 0.0), size, mode="nearest")
    return 1.0 / np.maximum(k_left, 1e-5), 1.0 / np.maximum(k_right, 1e-5)


def _ease_limit(r: np.ndarray, step: float, rate: float = 1.0 / 0.7) -> np.ndarray:
    """r eased along the rows (`step` m apart): never above its own value,
    changing by at most `rate` per metre (the lowest of r[j] + rate * |i - j|
    * step, two passes)."""
    out = np.asarray(r, np.float64).copy()
    k = rate * step
    for i in range(1, len(out)):
        out[i] = min(out[i], out[i - 1] + k)
    for i in range(len(out) - 2, -1, -1):
        out[i] = min(out[i], out[i + 1] + k)
    return out


def _keep_to_own_stretch(C, n, L, half_road, reach, step):
    """Where the route comes back near itself (switchbacks, loops), a cross-
    section's terrain would lie over the other stretch's road: on each side it
    reaches out only while its points are nearer to their own stretch than to
    any other (the offsets beyond the verge are compressed to that, so the
    vertex counts stay the same)."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    from scipy.spatial import cKDTree

    edge = half_road + 2.0
    P = C[:, None, :2] + n[:, None, :] * L[:, :, None]
    _, own = cKDTree(C[:, :2]).query(P.reshape(-1, 2))
    own = own.reshape(L.shape)
    rows = np.arange(len(C))[:, None]
    foreign = np.abs(own - rows) * step > np.abs(L) * 1.5 + 10.0
    out = L.copy()
    for side in (-1, 1):
        cols = np.flatnonzero(np.sign(L[0]) == side)
        cols = cols[np.argsort(np.abs(L[0, cols]))]  # outward
        allowed = np.full(len(C), reach)
        for c in cols:
            hit = foreign[:, c] & (allowed == reach)
            # just short of halfway to the other stretch's road (the column
            # first nearer to it lies about halfway: 0.45 of its offset left a
            # band of bare ground between switchbacks, the strips' banks
            # dropping metres within a metre of the verges)
            gap = np.linalg.norm(C[own[hit, c], :2] - C[hit, :2], axis=1)
            allowed[hit] = np.maximum(
                np.minimum(0.47 * gap, np.abs(L[hit, c])), edge + 0.5
            )  # stop well short of the other road
        allowed = uniform_filter1d(minimum_filter1d(allowed, 15), 9)
        for c in cols:
            a = np.abs(L[:, c])
            beyond = a > edge
            scaled = edge + (a - edge) * (allowed - edge) / max(reach - edge, 1e-6)
            out[:, c] = np.where(beyond, side * np.minimum(a, scaled), L[:, c])
    return out


def road_strip(
    cl: np.ndarray,
    half_road: float = 3.5,
    reach: float = 40.0,
    step: float = 2.0,
    seed: int = 0,
    extend: float = 40.0,
    ground=None,
    blend_from: float = 25.0,
    blend_to: float | None = None,
    section=None,
    section_lat: tuple[float, float] = (22.0, 32.0),
    section_beyond_road: bool = False,
) -> Strip:
    """Road and terrain along centreline `cl` (N, 3) in metres, running on
    `extend` m straight past both ends (the start and finish areas reach beyond
    the route's ends). section(s (R,), lat (R, C)) -> height above the route
    line (NaN where it has none): a real cross-section (camber, verges,
    ditches) out to section_lat[0], fading into the generated one by
    section_lat[1]; s is the distance along `cl`. section_beyond_road: those
    offsets count from the road's edge (each row's half width), not the
    route line."""
    cl = np.asarray(cl, np.float64)
    cl_in = cl  # before the extension: the per-point widths refer to it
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
    # road half width: one value, or one per point of the given centreline
    # (variable width): the cross-section is laid out for the median and each
    # row's road scaled to its own width at the end (the vertex counts stay)
    hw = np.atleast_1d(np.asarray(half_road, np.float64))
    half_road = float(np.median(hw))
    s_rows = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(C[:, :2], axis=0), axis=1))] - (extend if extend > 0 else 0)
    if hw.size > 1:
        s_in = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(np.asarray(cl_in)[:, :2], axis=0), axis=1))]
        hw_rows = np.interp(s_rows, s_in, hw[: len(s_in)] if len(hw) >= len(s_in) else np.resize(hw, len(s_in)))
    else:
        hw_rows = np.full(len(C), half_road)
    lat, dz = profile(half_road, reach)
    r_left, r_right = _fold_radii(C, n)
    # eased in and out along the road (never above a row's own radius): taken
    # row by row, the limit switched from ~45 m to 150 m between two rows where
    # a tight corner began or ended, and the triangles between them stood up
    # as walls 10-15 m high, out in the ground beside the road (Hafren South,
    # 220-240 m: a dark wall above a pale flat band)
    # The limit grows by at most ~1 m per metre along the road (a mean over a
    # few rows still let it grow ~13 m per row: 28 m walls up a hillside at
    # Hafren South 2.2 km); clamped first (on straights the radius runs to
    # 1e5 m)
    r_left, r_right = (_ease_limit(np.minimum(r_, reach / 0.7), step) for r_ in (r_left, r_right))
    # inside of a corner: offsets beyond the road shrink to <= 0.7 of where
    # neighbouring rows' offsets would cross (no folding)
    L = np.repeat(lat[None, :], len(C), axis=0)
    r_side = np.where(L > 0, r_left[:, None], r_right[:, None])
    lim = np.maximum(0.7 * r_side, half_road + 2.5)
    over = np.abs(L) > half_road + 2.0  # (on the outside lim lies beyond reach: unchanged)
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
    L = _keep_to_own_stretch(C, n, L, half_road, reach, step)
    from scipy.ndimage import gaussian_filter

    rng = np.random.default_rng(seed)
    # gentle undulation beside the road, smooth along it (~30 m) and across
    # the columns (smoothed along the road only, neighbouring columns moved
    # independently by up to ~1.5 m: a jagged ground)
    noise = gaussian_filter(rng.normal(0.0, 1.0, L.shape), (15.0 / step, 2.0), mode="nearest")
    noise *= 0.6 / max(float(noise.std()), 1e-9)
    noise *= np.clip((np.abs(lat) - (half_road + 3.0)) / 25.0, 0.0, 1.0)[None, :]
    # each row's own road width: the road columns scaled, everything outside
    # them shifted by the difference (heights and UVs keep the median layout)
    scale_ = (hw_rows / half_road)[:, None]
    Lw = np.where(np.abs(L) <= half_road + 1e-6, L * scale_, L + np.sign(L) * (hw_rows - half_road)[:, None])
    P = C[:, None, :2] + n[:, None, :] * Lw[:, :, None]
    # heights from the actual distance to the road (compressed offsets near
    # another stretch must not squeeze the bank's rise into a wall)
    lat_s = np.sort(lat)
    Z = C[:, None, 2] + np.interp(L, lat_s, dz[np.argsort(lat)]) + noise
    squeeze = np.zeros(L.shape)  # how much of the ground blend a squeezed row adds (0: none)
    if ground is not None:  # beyond blend_from the terrain runs into the surrounding ground (by blend_to)
        b_to = reach if blend_to is None else blend_to

        def blend(x):
            w_ = np.clip((np.abs(x) - blend_from) / max(b_to - blend_from, 1e-6), 0.0, 1.0)
            return w_ * w_ * (3 - 2 * w_)

        # squeezed rows (on the inside of tight corners the offsets end ~20 m
        # out): blended by their offsets the strip's edge kept the real bank's
        # height, metres above the ground beside it (steps of 1-11 m, seen as
        # holes; the car drove under them). Their outermost 8 m now run into
        # the ground as far as the column's own offset says; nearer the road
        # they keep the real cross-section, which the bent road shows there
        # (blending all of a squeezed row tore the bent road's verges open)
        w_act = blend(L)
        edge = np.where(
            L > 0,
            np.max(np.where(L > 0, L, 0.0), axis=1, keepdims=True),
            np.max(np.where(L < 0, -L, 0.0), axis=1, keepdims=True),
        )
        # Rows squeezed hard (switchbacks: the road back 15-40 m away, 6-8 m
        # higher or lower) have less than 8 m beside the verge: the run into
        # the ground spreads over what there is, the cross-section kept only
        # to the verge (by its offsets the columns of the first 25 m kept the
        # road's height and the rest dropped to the ground within ~10 cm:
        # vertical lips 2-8 m high at the verge)
        verge = half_road + 2.0
        ramp = np.clip(edge - verge, 0.5, 8.0)
        r = np.clip((np.abs(L) - (edge - ramp)) / ramp, 0.0, 1.0)
        hard = np.clip((b_to - edge) / max(b_to - blend_from, 1e-6), 0.0, 1.0)
        hard = hard * hard * (3 - 2 * hard)
        by_lat = np.maximum(blend(np.broadcast_to(lat[None, :], L.shape)), hard)
        w = np.maximum(w_act, r * r * (3 - 2 * r) * by_lat)
        squeeze = w - w_act
        G = np.asarray(ground(P.reshape(-1, 2)), np.float64).reshape(Z.shape)
        Z = (1 - w) * Z + w * G
    if section is not None:  # the real cross-section near the road
        D = np.asarray(section(s_rows, Lw), np.float64)
        # smoothed along the road (~4 m), and faded out where readings are
        # missing: switching between real and generated heights row by row
        # built terraces beside the road, and rows 2 m apart sampled the
        # real road's ruts into ripples
        # Beside the road a median over ~25 m first: readings on the inside
        # of the source road's tight corners land elsewhere in its terrain
        # (dips of ~3 m, 15-100 m long, that are no real feature there), and
        # smoothing grows with the distance (~10 m from the verge out)
        from scipy.ndimage import median_filter

        ok = np.isfinite(D)
        far_c = np.abs(lat) > half_road + 2.0
        if far_c.any() and ok.any():
            Df = np.where(ok, D, np.nanmedian(D) if np.isfinite(D).any() else 0.0)
            Df[:, far_c] = median_filter(Df[:, far_c], size=(max(int(round(25.0 / step)) | 1, 3), 1), mode="nearest")
            D = np.where(ok, Df, np.nan)
        den = np.empty_like(D)
        Ds = np.empty_like(D)
        for cols_, sig_m in ((~far_c, 4.0), (far_c, 10.0)):
            if not cols_.any():
                continue
            sig = (max(sig_m / step, 0.5), 0.0)
            den[:, cols_] = gaussian_filter(ok[:, cols_].astype(np.float64), sig, mode="nearest")
            Ds[:, cols_] = gaussian_filter(np.where(ok, D, 0.0)[:, cols_], sig, mode="nearest") / np.maximum(
                den[:, cols_], 1e-9
            )
        cover = np.clip((den - 0.5) / 0.4, 0.0, 1.0)
        edge_ = hw_rows[:, None] if section_beyond_road else 0.0
        w = np.clip((section_lat[1] + edge_ - np.abs(Lw)) / max(section_lat[1] - section_lat[0], 1e-6), 0.0, 1.0)
        w = w * w * (3 - 2 * w) * cover * cover * (3 - 2 * cover)
        w = w * (1.0 - squeeze)  # squeezed rows: the real section gives way to the ground at the edge too
        Z = (1 - w) * Z + w * (C[:, None, 2] + Ds)
    # wheel ruts: two shallow grooves where the wheels run, last (the real
    # cross-section above replaces the road's own shape)
    on_road = np.abs(L) <= half_road + 1e-6
    Z = Z - on_road * RUT_DEPTH * np.exp(-(((np.abs(Lw) - RUT_OFFSET) / RUT_WIDTH) ** 2))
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
    rows = np.broadcast_to(i, a.shape)
    row_road, row_terr = np.r_[rows[quads_road], rows[quads_road]], np.r_[rows[~quads_road], rows[~quads_road]]
    lat_q = np.broadcast_to(np.maximum(np.abs(lat[:-1]), np.abs(lat[1:]))[None, :], a.shape)
    lat_terr = np.r_[lat_q[~quads_road], lat_q[~quads_road]]
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(C[:, :2], axis=0), axis=1))]
    uv_road = np.c_[((L + half_road) / (2 * half_road)).reshape(-1), np.repeat(s / 7.0, cols)]
    # like the game's terrain tiles: UV 0..1 over 2048 m (their materials read
    # blend masks by UV; at 1 per 20 m the masks repeated every 20 m and drew
    # triangles and patches)
    uv_terr = V[:, :2] / TERRAIN_UV_M

    def compact(T, uv):
        used, inv = np.unique(T, return_inverse=True)
        return V[used], inv.reshape(-1, 3), uv[used], used

    rv, rt, ruv, _ = compact(T_road, uv_road)
    tv, tt, tuv, t_used = compact(T_terr, uv_terr)
    return Strip(
        rv,
        rt,
        tv,
        tt,
        ruv,
        tuv,
        row_road,
        row_terr,
        lat_terr,
        np.abs(Lw).reshape(-1)[t_used],
    )
