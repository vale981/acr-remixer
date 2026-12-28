# SPDX-FileCopyrightText: 2026 hiro98 (vale981) and the ACR Remixer contributors
# SPDX-FileCopyrightText: 2026 icq4ever (ACRMapGenerator)
# SPDX-License-Identifier: GPL-3.0-or-later AND MIT

"""Visible geometry as data: UProceduralMeshComponent sections.

A procedural mesh component keeps its geometry in a plain property
(ProcMeshSections), so a cooked level can carry any mesh without a new
StaticMesh asset or a template mesh's room. The game ships the class and
uses it (start and finish trigger rings, some Alsace and Monte Carlo
cells). Layout (UE 5.6, unversioned), after ACRMapGenerator's ProcMesh.cs
(icq4ever, MIT OR Apache-2.0):

    component  0 bUseComplexAsSimpleCollision, 2 ProcMeshBodySetup (ref),
               3 ProcMeshSections, 5 LocalBounds {0 Origin, 1 BoxExtent,
               2 SphereRadius}, 7 OverrideMaterials (refs), 124
               AttachParent, 133-135 bAbsolute{Location,Rotation,Scale},
               136 bVisible, 142 bHiddenInGame
    section    0 ProcVertexBuffer, 1 ProcIndexBuffer (u32), 2
               SectionLocalBox (FBox: 2 x 3 doubles, IsValid byte), 3
               bEnableCollision, 4 bSectionVisible
    vertex     0 Position, 1 Normal (3 doubles), 2 Tangent {0 TangentX,
               1 bFlipTangentY}, 3 Color (BGRA), 4-7 UV0-UV3 (2 doubles)

Unversioned bools: true is a byte 1, false a zero-mask bit. Positions are
world UE cm (the component is made absolute). The car does not collide
with these (its physics reads the baked data): collision stays off.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

from ..extract.unversioned import Reader


def write_header(slots: list[tuple[int, bool]]) -> bytes:
    """An unversioned property header: (schema index, zero) sorted by index;
    zero marks a value that is not serialised (false, empty)."""
    frags, prev_end, i = [], 0, 0
    while i < len(slots):
        skip = slots[i][0] - prev_end
        if skip < 0:
            raise ValueError("slots must be sorted and unique")
        while skip > 127:
            frags.append((127, i, 0, False))
            skip -= 127
        j = i
        while j + 1 < len(slots) and slots[j + 1][0] == slots[j][0] + 1 and j + 1 - i < 127:
            j += 1
        frags.append((skip, i, j - i + 1, any(z for _, z in slots[i : j + 1])))
        prev_end, i = slots[j][0] + 1, j + 1
    if not frags:
        frags.append((0, 0, 0, False))
    out, bits = bytearray(), []
    for f, (skip, start, num, hz) in enumerate(frags):
        out += struct.pack("<H", skip | (0x80 if hz else 0) | (0x100 if f == len(frags) - 1 else 0) | (num << 9))
        if hz:
            bits += [z for _, z in slots[start : start + num]]
    if bits:
        n = 1 if len(bits) <= 8 else 2 if len(bits) <= 16 else (len(bits) + 31) // 32 * 4
        mask = bytearray(n)
        for b, z in enumerate(bits):
            if z:
                mask[b // 8] |= 1 << (b % 8)
        out += mask
    return bytes(out)


@dataclass
class Section:
    pos: np.ndarray  # (N, 3) world UE cm
    idx: np.ndarray  # (M,) vertex indices, counter-clockwise seen from the normal's side
    nrm: np.ndarray | None = None  # (N, 3); from the triangles if None
    uv: np.ndarray | None = None  # (N, 2)
    color: int = 0xFFFFFFFF  # BGRA, all vertices
    extra_uv: list = field(default_factory=list)  # up to 3 more (N, 2) UV sets
    tan: np.ndarray | None = None  # (N, 3) along U; across the normal if None


def uv_tangents(pos: np.ndarray, idx: np.ndarray, uv: np.ndarray, nrm: np.ndarray) -> np.ndarray:
    """Per-vertex tangents along the UV's U direction, orthogonal to the
    normals (normal maps go by these: a tangent in a fixed world direction
    turned them on one side of the road, near-black verges, Munster)."""
    T = np.asarray(idx, np.int64).reshape(-1, 3)
    P = np.asarray(pos, np.float64)
    U = np.asarray(uv, np.float64)
    N = np.asarray(nrm, np.float64)
    e1, e2 = P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
    d1, d2 = U[T[:, 1]] - U[T[:, 0]], U[T[:, 2]] - U[T[:, 0]]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    ok = np.abs(det) > 1e-12
    r = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)[:, None]
    ft = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * r
    t = np.zeros_like(P)
    for k in range(3):
        np.add.at(t, T[:, k], ft)
    t -= N * (t * N).sum(1, keepdims=True)
    ln = np.linalg.norm(t, axis=1, keepdims=True)
    ref = np.where(np.abs(N[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    fb = np.cross(ref, N)
    fb /= np.maximum(np.linalg.norm(fb, axis=1, keepdims=True), 1e-12)
    return np.where(ln > 1e-9, t / np.maximum(ln, 1e-12), fb)


def vertex_normals(pos: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals of a triangle list."""
    T = np.asarray(idx, np.int64).reshape(-1, 3)
    P = np.asarray(pos, np.float64)
    fn = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    n = np.zeros_like(P)
    for k in range(3):
        np.add.at(n, T[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(ln > 1e-12, n / np.maximum(ln, 1e-12), np.array([0.0, 0.0, 1.0]))


def write_section(s: Section) -> bytes:
    P = np.asarray(s.pos, np.float64)
    I = np.asarray(s.idx, np.uint32).ravel()
    N = vertex_normals(P, I) if s.nrm is None else np.asarray(s.nrm, np.float64)
    UV = np.zeros((len(P), 2)) if s.uv is None else np.asarray(s.uv, np.float64)
    extra = [np.asarray(u, np.float64) for u in s.extra_uv[:3]]
    out = bytearray(write_header([(0, len(P) == 0), (1, len(I) == 0), (2, False), (3, True), (4, False)]))
    if len(P):
        out += struct.pack("<i", len(P))
        # tangents across the normal (no texture-space tangents needed for these materials)
        if s.tan is not None:
            tan = np.asarray(s.tan, np.float64)
        else:
            ref = np.where(np.abs(N[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
            tan = np.cross(ref, N)
            tan /= np.maximum(np.linalg.norm(tan, axis=1, keepdims=True), 1e-12)
        tan_hdr = write_header([(0, False), (1, True)])
        for v in range(len(P)):
            uvs = [UV[v]] + [u[v] for u in extra] + [np.zeros(2)] * (3 - len(extra))
            zeros = [not np.any(u) for u in uvs]
            out += write_header(
                [(0, False), (1, False), (2, False), (3, False)] + [(4 + k, z) for k, z in enumerate(zeros)]
            )
            out += struct.pack("<3d", *P[v]) + struct.pack("<3d", *N[v])
            out += tan_hdr + struct.pack("<3d", *tan[v])
            out += struct.pack("<I", s.color)
            for u, z in zip(uvs, zeros):
                if not z:
                    out += struct.pack("<2d", *u)
    if len(I):
        out += struct.pack("<i", len(I)) + I.astype("<u4").tobytes()
    lo, hi = (P.min(0), P.max(0)) if len(P) else (np.zeros(3), np.zeros(3))
    out += struct.pack("<3d", *lo) + struct.pack("<3d", *hi) + b"\x01"  # SectionLocalBox, IsValid
    out += b"\x01"  # bSectionVisible
    return bytes(out)


def _skip_sections(d: bytes, p: int) -> int:
    (n,) = struct.unpack_from("<i", d, p)
    p += 4
    for _ in range(n):
        r = Reader(d, p)
        for f in r.header():
            if f == 0:
                (nv,) = struct.unpack_from("<i", d, r.p)
                r.p += 4
                for _v in range(nv):
                    for g in r.header():
                        if g in (0, 1):
                            r.p += 24
                        elif g == 2:
                            for t in r.header():
                                r.p += 24 if t == 0 else 1
                        elif g == 3:
                            r.p += 4
                        elif 4 <= g <= 7:
                            r.p += 16
                        else:
                            raise ValueError(f"procedural mesh vertex field {g}")
            elif f == 1:
                (ni,) = struct.unpack_from("<i", d, r.p)
                r.p += 4 + 4 * ni
            elif f == 2:
                r.p += 49
            elif f in (3, 4):
                r.p += 1
            else:
                raise ValueError(f"procedural mesh section field {f}")
        p = r.p
    return p


_BOOLS = (0, 1, 133, 134, 135, 136, 142, 144)
# RuntimeVirtualTextures (UPrimitiveComponent): slot 134 on the backdrop's
# and track tiles' StaticMeshComponents (its reference lies after the
# override materials and the bool in 97: byte 36 with one material, 52
# with five), whose slots run 35 above this class's (relative location
# 163 / 128, override materials 42 / 7). (62, a bool there, crashed.)
RVT_SLOT = 99


def parse_component(d: bytes, start: int = 0) -> tuple[dict, int]:
    """A ProceduralMeshComponent export's property slots: ({index: (start,
    end, zero)}, end of the properties); offsets into d."""
    r = Reader(d, start)
    present, zeros = r.header_full()
    slots = {}
    for k in sorted(set(present) | set(zeros)):
        if k in zeros:
            slots[k] = (r.p, r.p, True)
            continue
        a = r.p
        if k in _BOOLS:
            r.p += 1
        elif k in (2, 8, 124):
            r.p += 4
        elif k == 125:  # AttachSocketName (an FName; the baked cables)
            r.p += 8
        elif k == 3:
            r.p = _skip_sections(d, r.p)
        elif k == 5:
            for f in r.header():
                r.p += 8 if f == 2 else 24
        elif k in (7, RVT_SLOT):
            (n,) = struct.unpack_from("<i", d, r.p)
            r.p += 4 + 4 * n
        elif k in (128, 129, 130):
            r.p += 24
        else:
            raise ValueError(f"procedural mesh component slot {k} not handled")
        slots[k] = (a, r.p, False)
    return slots, r.p


def build_component(
    d: bytes, sections: list[Section], materials: list[int] | None = None, rvts: list[int] | None = None
) -> bytes:
    """The component export `d` with these sections: its body setup and
    attach parent kept, bounds from the sections, made absolute (vertices
    in world cm), visible in game; materials: per-section package indices
    (imports, negative) for OverrideMaterials; rvts: runtime virtual
    textures it writes (the ground colours grass and road materials read)."""
    slots, end = parse_component(d)
    for k in slots:
        if k not in (2, 3, 5, 7, RVT_SLOT, 124, 128, 129, 130, 133, 134, 135, 136, 142, 144):
            raise ValueError(f"procedural mesh component slot {k}: not handled by the rebuild")
    hdr, body = [], []

    def keep(k):
        if k in slots:
            a, b, z = slots[k]
            hdr.append((k, z))
            if not z:
                body.append(d[a:b])

    keep(2)
    hdr.append((3, False))
    body.append(struct.pack("<i", len(sections)) + b"".join(write_section(s) for s in sections))
    allp = np.vstack([np.asarray(s.pos, np.float64) for s in sections if len(s.pos)]) if sections else np.zeros((1, 3))
    lo, hi = allp.min(0), allp.max(0)
    o, e = (lo + hi) / 2, (hi - lo) / 2
    hdr.append((5, False))
    body.append(
        write_header([(0, False), (1, False), (2, False)]) + struct.pack("<7d", *o, *e, float(np.linalg.norm(e)))
    )
    if materials:
        hdr.append((7, False))
        body.append(struct.pack("<i", len(materials)) + b"".join(struct.pack("<i", m) for m in materials))
    if rvts:
        hdr.append((RVT_SLOT, False))
        body.append(struct.pack("<i", len(rvts)) + b"".join(struct.pack("<i", m) for m in rvts))
    keep(124)
    for k in (133, 134, 135, 136):
        hdr.append((k, False))
        body.append(b"\x01")
    hdr.append((142, True))  # bHiddenInGame false
    keep(144)
    order = sorted(range(len(hdr)), key=lambda i: hdr[i][0])
    hdr_sorted = [hdr[i] for i in order]
    # bodies in header order (only non-zero slots carry one)
    it = iter(body)
    by_slot = {}
    for k, z in hdr:
        if not z:
            by_slot[k] = next(it)
    return write_header(hdr_sorted) + b"".join(by_slot[k] for k, z in hdr_sorted if not z) + d[end:]
