# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import struct

import pytest

from stagegen.build.matinst import set_scalar


def test_set_scalar_changes_the_parameter_and_its_cached_copies():
    names = ["EnableMaterial2", "MasksA (T2d)", "TileSize(meters) (S)", "Other (S)"]
    param = struct.pack("<ii", 2, 0) + b"\x02" + b"\xff\xff\xff\xff" + struct.pack("<f", 350.0)
    other = struct.pack("<ii", 3, 0) + b"\x02" + b"\xff\xff\xff\xff" + struct.pack("<f", 10.0)
    cache = struct.pack("<4f", 1.0, 350.0, 10.0, 2.0)
    b = b"\x00" * 7 + param + other + cache
    nb, old, n = set_scalar(b, names, "TileSize(meters)", 1e6)
    assert old == 350.0 and n == 2
    assert len(nb) == len(b)
    assert struct.unpack_from("<f", nb, 7 + 13)[0] == 1e6
    assert struct.unpack_from("<4f", nb, len(b) - 16) == (1.0, 1e6, 10.0, 2.0)
    with pytest.raises(KeyError):
        set_scalar(b, names, "Missing", 1.0)
