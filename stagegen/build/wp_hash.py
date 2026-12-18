# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""World Partition runtime spatial hash (UE 5.6, cooked, unversioned).

    WorldPartitionRuntimeSpatialHash
      ...                   (2 small values)
      TArray<FSpatialHashStreamingGrid> StreamingGrids     (count at payload offset 4)
        [0] GridName FName  [1] Origin FVector  [2] CellSize i32  [3] LoadingRange f32
        [4] bBlockOnSlowStreaming  [5] DebugColor FLinearColor
        [6] GridLevels TArray<FSpatialHashStreamingGridLevel>
              [0] LayerCells TArray<{[0] GridCells TArray<cell ref>}>
              [1] LayerCellsMapping TMap<int64 coord, int32 layer cell index>
        [7..] GridBounds etc. (copied verbatim)

Cells are found at runtime by grid coordinate around the streaming source,
i.e. by where their actors *used* to be.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from ..extract.unversioned import Reader
from .writers import _hdr_for

GRID_FIELD_SIZES = {0: 8, 1: 24, 2: 4, 3: 4, 4: 1, 5: 16}


@dataclass
class Level:
    layer_cells: list  # [[ref, ...], ...]
    mapping: list  # [(coord, index), ...]


def _parse_levels(r: Reader):
    levels = []
    for _ in range(r.i32()):
        h = r.header()
        cells, mapping = [], []
        for f in h:
            if f == 0:
                for _ in range(r.i32()):
                    hh = r.header()
                    refs = []
                    for g in hh:
                        if g != 0:
                            raise ValueError(f"unknown layer cell field {g}")
                        refs = [r.i32() for _ in range(r.i32())]
                    cells.append(refs)
            elif f == 1:
                if r.i32() != 0:
                    raise ValueError("TMap with removed keys")
                for _ in range(r.i32()):
                    (k,) = struct.unpack_from("<q", r.d, r.p)
                    r.p += 8
                    mapping.append((k, r.i32()))
            else:
                raise ValueError(f"unknown grid level field {f}")
        levels.append(Level(cells, mapping))
    return levels


def _write_levels(levels) -> bytes:
    out = bytearray(struct.pack("<i", len(levels)))
    for lv in levels:
        out += _hdr_for([0, 1])
        out += struct.pack("<i", len(lv.layer_cells))
        for refs in lv.layer_cells:
            out += _hdr_for([0]) + struct.pack("<i", len(refs)) + b"".join(struct.pack("<i", x) for x in refs)
        out += struct.pack("<ii", 0, len(lv.mapping))
        for k, v in lv.mapping:
            out += struct.pack("<qi", k, v)
    return bytes(out)


def read_grid(payload: bytes):
    """-> (levels, start of GridLevels, end of GridLevels, loading range offset).

    The spatial hash starts with a property header [1, 2]: property 1 is a
    small struct that only ever holds zero/default values (its own header:
    2 bytes in Wales/Alsace, 3 with a zero mask in Greece/Sweden/Monte
    Carlo), property 2 is StreamingGrids, whose count follows."""
    r = Reader(payload, 0)
    h = r.header()
    if 1 in h and r.header():
        raise ValueError("spatial hash: unexpected values before the streaming grids")
    if 2 not in h:
        raise ValueError("spatial hash: no streaming grids")
    if r.i32() != 1:
        raise ValueError("expected exactly one streaming grid")
    h = r.header()
    lr_off = None
    for f in h:
        if f == 6:
            start = r.p
            levels = _parse_levels(r)
            return levels, start, r.p, lr_off
        if f not in GRID_FIELD_SIZES:
            raise ValueError(f"unknown grid field {f} before GridLevels")
        if f == 3:
            lr_off = r.p
        r.p += GRID_FIELD_SIZES[f]
    raise ValueError("grid has no GridLevels")
