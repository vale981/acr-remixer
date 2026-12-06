# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Change a scalar parameter of a cooked material instance.

A cooked MaterialInstanceConstant keeps its scalar parameters as
(FName index, FName number, association byte, index int32 = -1, value
float32), and the same values again in its cached uniform expression data
(what the renderer uses). Both are changed: the parameter by its name, the
cached copies by the old value's exact bits.
"""

from __future__ import annotations

import struct


def set_scalar(b: bytes, names: list[str], param: str, value: float) -> tuple[bytes, float, int]:
    """(new export bytes, old value, copies changed). Raises KeyError if the
    instance has no such parameter."""
    full = next((n for n in names if n == param or n.startswith(param + " (")), None)
    if full is None:
        raise KeyError(param)
    idx = names.index(full)
    head = struct.pack("<ii", idx, 0)
    i = b.find(head)
    while i >= 0:
        # association (1 byte), index -1, then the value
        if b[i + 9 : i + 13] == b"\xff\xff\xff\xff":
            break
        i = b.find(head, i + 1)
    if i < 0:
        raise KeyError(param)
    old_bits = b[i + 13 : i + 17]
    (old,) = struct.unpack("<f", old_bits)
    new_bits = struct.pack("<f", value)
    out = bytearray(b)
    n = 0
    j = out.find(old_bits)
    while j >= 0:
        out[j : j + 4] = new_bits
        n += 1
        j = out.find(old_bits, j + 4)
    return bytes(out), old, n
