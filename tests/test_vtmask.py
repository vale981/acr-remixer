# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Constant terrain masks: DXT5 blocks and the virtual texture bulk layout."""

from __future__ import annotations

import numpy as np
import pytest

from stagegen.build.vtmask import (
    VT_TILE_BYTES,
    bc5_flat_block,
    constant_vt_bulk,
    decode_dxt5,
    dxt5_block,
    mask_mean,
    vt_tiles,
)


def _bulk(n_tiles: int, block: bytes) -> bytes:
    return b"HEAD" + block * (n_tiles * VT_TILE_BYTES // 16) + b"TAIL0000"


@pytest.mark.parametrize("rgba", [(0, 0, 0, 0), (255, 255, 255, 255), (127, 52, 52, 204), (109, 3, 83, 26)])
def test_dxt5_block_round_trip(rgba):
    img = decode_dxt5(dxt5_block(rgba), 4, 4)
    assert (img == img[0, 0]).all()
    # 565 colour: within one step of 5 or 6 bits, alpha exact
    assert np.allclose(img[0, 0, :3], rgba[:3], atol=5)
    assert img[0, 0, 3] == rgba[3]


def test_constant_bulk_keeps_layout():
    src = _bulk(3, bytes(range(16)))
    out = constant_vt_bulk(src, dxt5_block((10, 200, 30, 40)))
    assert len(out) == len(src)
    assert out[:4] == b"HEAD" and out[-8:] == b"TAIL0000"
    assert vt_tiles(out) == 3
    assert np.allclose(mask_mean(out), (10, 200, 30, 40), atol=5)


def test_flat_normal_block():
    assert bc5_flat_block() == bytes([128, 128, 0, 0, 0, 0, 0, 0]) * 2


def test_unknown_layout_raises():
    with pytest.raises(ValueError):
        vt_tiles(b"x" * 1000)
