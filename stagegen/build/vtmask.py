# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Terrain blend masks and normal maps as constant streaming virtual textures.

The terrain materials read their masks (MasksA/MasksB, DXT5) and normal map
(BC5) as streaming virtual textures. A plain texture in such a slot reads
zero (UE binds black page tables), so a constant mask must stay a virtual
texture: a copy of the original with every 4x4 block set to one value.

Layout of the .ubulk (all terrain masks seen: 2048x2048, 128 px tiles with
a 4 px border): a 4 byte header, the tiles of every mip (136x136 px,
16 byte blocks, uncompressed), an 8 byte trailer.
"""

from __future__ import annotations

import numpy as np

VT_TILE_PX = 136
VT_TILE_BYTES = (VT_TILE_PX // 4) ** 2 * 16
VT_HEAD, VT_TAIL = 4, 8


def vt_tiles(bulk: bytes) -> int:
    """Number of tiles in a terrain mask's bulk data (ValueError if the
    layout is not the known one)."""
    n, rem = divmod(len(bulk) - VT_HEAD - VT_TAIL, VT_TILE_BYTES)
    if n < 1 or rem:
        raise ValueError(f"unknown virtual texture layout ({len(bulk)} bytes)")
    return n


def decode_dxt5(data: bytes, w: int, h: int) -> np.ndarray:
    """(h, w, 4) uint8 RGBA from DXT5 (BC3) blocks, rows of blocks first."""
    bw, bh = w // 4, h // 4
    B = np.frombuffer(data, np.uint8, bw * bh * 16).reshape(bh * bw, 16)
    a0 = B[:, 0].astype(np.int32)
    a1 = B[:, 1].astype(np.int32)
    bits = np.zeros(len(B), np.uint64)
    for k in range(6):
        bits |= B[:, 2 + k].astype(np.uint64) << np.uint64(8 * k)
    ai = np.stack([(bits >> np.uint64(3 * i)) & np.uint64(7) for i in range(16)], 1).astype(np.int64)
    pal = np.zeros((len(B), 8), np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    big = a0 > a1
    for i in range(1, 7):
        pal[big, i + 1] = ((7 - i) * a0[big] + i * a1[big]) // 7
    for i in range(1, 5):
        pal[~big, i + 1] = ((5 - i) * a0[~big] + i * a1[~big]) // 5
    pal[~big, 6], pal[~big, 7] = 0, 255
    A = np.take_along_axis(pal, ai, 1)
    c0 = B[:, 8].astype(np.int32) | (B[:, 9].astype(np.int32) << 8)
    c1 = B[:, 10].astype(np.int32) | (B[:, 11].astype(np.int32) << 8)

    def rgb(c):
        return np.stack([((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31], 1)

    p0, p1 = rgb(c0), rgb(c1)
    P = np.stack([p0, p1, (2 * p0 + p1) // 3, (p0 + 2 * p1) // 3], 1)
    ci = (
        B[:, 12].astype(np.uint32)
        | (B[:, 13].astype(np.uint32) << 8)
        | (B[:, 14].astype(np.uint32) << 16)
        | (B[:, 15].astype(np.uint32) << 24)
    )
    idx = np.stack([(ci >> (2 * i)) & 3 for i in range(16)], 1).astype(np.int64)
    C = np.take_along_axis(P, idx[:, :, None].repeat(3, 2), 1)
    out = np.concatenate([C, A[:, :, None]], 2).astype(np.uint8)
    return out.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(h, w, 4)


def mask_mean(bulk: bytes) -> np.ndarray:
    """Mean RGBA (0..255) of a DXT5 terrain mask over all its tiles."""
    n = vt_tiles(bulk)
    img = decode_dxt5(bulk[VT_HEAD : VT_HEAD + n * VT_TILE_BYTES], VT_TILE_PX, VT_TILE_PX * n)
    return img.reshape(-1, 4).mean(0)


def dxt5_block(rgba) -> bytes:
    """One DXT5 block of a single colour (565 colour, 8 bit alpha)."""
    r, g, b, a = (int(round(min(max(float(v), 0.0), 255.0))) for v in rgba)
    c = ((r * 31 + 127) // 255) << 11 | ((g * 63 + 127) // 255) << 5 | ((b * 31 + 127) // 255)
    return bytes([a, a, 0, 0, 0, 0, 0, 0]) + c.to_bytes(2, "little") * 2 + bytes(4)


def bc5_flat_block() -> bytes:
    """One BC5 block of a flat normal (x = y = 0.5, i.e. straight up)."""
    return bytes([128, 128, 0, 0, 0, 0, 0, 0]) * 2


def constant_vt_bulk(bulk: bytes, block: bytes) -> bytes:
    """The bulk data with every block of every tile replaced by `block`."""
    n = vt_tiles(bulk)
    assert len(block) == 16
    return bulk[:VT_HEAD] + block * (n * VT_TILE_BYTES // 16) + bulk[len(bulk) - VT_TAIL :]
