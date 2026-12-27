# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Procedural mesh component sections written and read back."""

from __future__ import annotations

import struct

import numpy as np

from stagegen.build.procmesh import Section, build_component, parse_component, write_header
from stagegen.extract.unversioned import Reader


def test_header_round_trip():
    for slots in (
        [(0, False), (1, True), (2, False), (3, True), (4, False)],
        [(2, False), (3, False), (5, False), (124, False), (133, False), (142, True)],
        [(0, False)],
        [(300, False)],
    ):
        present, zeros = Reader(write_header(slots), 0).header_full()
        assert present == [k for k, z in slots if not z]
        assert zeros == [k for k, z in slots if z]


def _component():
    """Like the start trigger's: body setup, no sections, attach parent, a tail."""
    hdr = write_header([(2, False), (3, False), (124, False)])
    return hdr + struct.pack("<i", -5) + struct.pack("<i", 0) + struct.pack("<i", 7) + b"TAIL"


def test_component_with_a_quad():
    quad = Section(
        pos=np.array([[0, 0, 100], [1000, 0, 100], [1000, 1000, 100], [0, 1000, 100]], float),
        idx=np.array([0, 1, 2, 0, 2, 3]),
        uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float),
    )
    out = build_component(_component(), [quad], materials=[-3])
    slots, end = parse_component(out)
    assert out[end:] == b"TAIL"
    assert sorted(slots) == [2, 3, 5, 7, 124, 133, 134, 135, 136, 142]
    assert slots[142][2] and not slots[136][2]  # visible in game, hidden flag zero
    assert struct.unpack_from("<i", out, slots[2][0])[0] == -5  # body setup kept
    assert struct.unpack_from("<i", out, slots[124][0])[0] == 7  # attach parent kept
    assert struct.unpack_from("<ii", out, slots[7][0]) == (1, -3)
    # bounds: origin and extent of the quad
    r = Reader(out, slots[5][0])
    assert r.header() == [0, 1, 2]
    o = struct.unpack_from("<3d", out, r.p)
    e = struct.unpack_from("<3d", out, r.p + 24)
    assert np.allclose(o, (500, 500, 100)) and np.allclose(e, (500, 500, 0))
    # the first vertex's position and its upward normal
    r = Reader(out, slots[3][0] + 4)
    assert 0 in r.header()
    assert struct.unpack_from("<i", out, r.p)[0] == 4
    r.p += 4
    assert r.header()[:4] == [0, 1, 2, 3]
    assert struct.unpack_from("<3d", out, r.p) == (0.0, 0.0, 100.0)
    assert np.allclose(struct.unpack_from("<3d", out, r.p + 24), (0, 0, 1))
