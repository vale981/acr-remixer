# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Baked collision shapes (the trees' capsules) follow their instances."""

from __future__ import annotations

import struct

import numpy as np

from stagegen.build.writers import move_shapes, shape_centers


def _hdr(first: int, n: int) -> bytes:
    """Unversioned header: n values from schema index `first`, last fragment."""
    return struct.pack("<H", first | (1 << 8) | (n << 9))


def _entry(actor: str, centres_m) -> bytes:
    """A shape entry: capsules (centre, rotation), material, source actor."""
    b = _hdr(2, 3) + struct.pack("<I", len(centres_m))
    for c in centres_m:
        b += _hdr(0, 2) + struct.pack("<3d", *(np.asarray(c, float) * 100)) + struct.pack("<3d", 0.0, 0.0, 90.0)
    path = f"/Game/Levels/X.X:PersistentLevel.{actor}\0".encode()
    return b + struct.pack("<i", -10) + bytes(16) + struct.pack("<i", len(path)) + path


def _mid(*entries) -> bytes:
    return struct.pack("<I", len(entries)) + b"".join(entries)


def _centres(mid):
    return [np.array([struct.unpack_from("<3d", mid, o) for o in offs]) / 100 for _, offs in shape_centers(mid)]


def test_capsules_follow_their_trees():
    mid = _mid(
        _entry("PCGPartitionActor_A", [(10.0, 20.3, 11.0), (50.0, 50.0, 8.0)]),
        _entry("StaticMeshActor_B", [(10.0, 20.0, 1.0)]),
    )
    assert [a for a, _ in shape_centers(mid)] == ["PCGPartitionActor_A", "StaticMeshActor_B"]
    moves = {
        "PCGPartitionActor_A": (
            np.array([[10.0, 20.0, 5.0], [50.0, 50.2, 2.0]]),  # old spots
            np.array([[110.0, 20.0, 7.0], [0.0, 0.0, 0.0]]),  # new spots
            np.array([np.pi / 2, 0.0]),  # turned a quarter
            np.array([True, False]),  # the second hidden
        )
    }
    new, st = move_shapes(mid, moves)
    assert len(new) == len(mid) and st == {"moved": 1, "parked": 1, "unmatched": 0}
    a, b = _centres(new)
    # the trunk 0.3 m north of its tree's base, turned a quarter: 0.3 m west
    assert np.allclose(a[0], (109.7, 20.0, 13.0))
    assert np.allclose(a[1], (50.0, 50.0, 8.0 - 2000.0))  # under the ground
    assert np.allclose(b[0], (10.0, 20.0, 1.0))  # another actor's: unchanged


def test_shapes_without_an_instance_stay():
    mid = _mid(_entry("PCGPartitionActor_A", [(30.0, 0.0, 0.0)]))
    moves = {"PCGPartitionActor_A": (np.zeros((1, 3)), np.ones((1, 3)), np.zeros(1), np.ones(1, bool))}
    new, st = move_shapes(mid, moves)
    assert new == mid and st["unmatched"] == 1
