"""Static stability of a block structure, solved as a linear program.

Model (all assumptions stated so "exact" means something precise):
  * rigid blocks of uniform density, gravity along -y;
  * blocks sit on an integer grid, so every load-bearing contact is a
    horizontal face (a block's bottom on another block's top, or on y = 0);
  * contacts push only (compression), no glue or tension;
  * no friction on vertical side faces (side contacts carry no load).

With only horizontal contact planes and vertical gravity, every contact
force is vertical, so friction on horizontal faces never matters. The
structure can stand still iff there are non-negative vertical forces at the
corners of every contact rectangle (any pressure over a convex patch equals
non-negative forces at its corners) such that, for every block, vertical
force and the two horizontal-axis moments balance. That is a feasibility
LP, solved here with SciPy's HiGHS. Under the model above the answer is
exact up to LP tolerance; relative to real Coulomb friction it is
conservative (it can reject a block wedged between two walls by friction).

Why not "center of mass of each block plus everything resting on it lies in
its support polygon"? That rule is exact only when every block has a single
supporter. When a block rests on two supports the load splits, and the rule
double counts: a beam bridging two cubes is stable but fails the rule.
naive_recursive_com_check() is kept so the tests can show this.

`margin` shrinks every contact rectangle by that much on each side, so
structures balanced exactly on an edge (unstable equilibrium) are rejected.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linprog

from .schema import BLOCK_TYPES, MATERIALS, Block, Grid

GROUND = -1


@dataclass
class Report:
    valid: bool            # in bounds, known type/material, no overlap
    stable: bool           # valid and static equilibrium exists
    reason: str
    height: int            # top of the highest block (0 if empty)
    n_blocks: int


def _rect_overlap(a, b) -> Optional[Tuple[float, float, float, float]]:
    x0, x1 = max(a[0], b[0]), min(a[1], b[1])
    z0, z1 = max(a[2], b[2]), min(a[3], b[3])
    if x1 - x0 <= 0 or z1 - z0 <= 0:
        return None
    return (x0, x1, z0, z1)


def validate(blocks: Sequence[Block], grid: Grid = Grid()) -> Tuple[bool, str]:
    occupied = set()
    for i, b in enumerate(blocks):
        if b.type not in BLOCK_TYPES:
            return False, f"block {i}: unknown type {b.type}"
        if b.mat not in MATERIALS:
            return False, f"block {i}: unknown material {b.mat}"
        if not 0 <= b.rot < 4:
            return False, f"block {i}: bad rotation {b.rot}"
        (x0, y0, z0), (x1, y1, z1) = b.box()
        if x0 < 0 or y0 < 0 or z0 < 0 or x1 > grid.gx or y1 > grid.gy or z1 > grid.gz:
            return False, f"block {i}: out of bounds"
        for c in b.cells():
            if c in occupied:
                return False, f"block {i}: overlaps at {c}"
            occupied.add(c)
    return True, "ok"


def contacts(blocks: Sequence[Block]) -> List[Tuple[int, int, Tuple[float, float, float, float]]]:
    """(upper, lower, rect) for every load-bearing contact; lower may be GROUND."""
    out = []
    feet = []
    for b in blocks:
        (x0, y0, z0), (x1, y1, z1) = b.box()
        feet.append(((x0, x1, z0, z1), y0, y1))
    for i, (ri, yb, _) in enumerate(feet):
        if yb == 0:
            out.append((i, GROUND, tuple(float(v) for v in ri)))
            continue
        for j, (rj, _, yt) in enumerate(feet):
            if j != i and yt == yb:
                r = _rect_overlap(ri, rj)
                if r:
                    out.append((i, j, r))
    return out


def equilibrium_exists(blocks: Sequence[Block], margin: float = 0.02) -> Tuple[bool, str]:
    n = len(blocks)
    if n == 0:
        return True, "empty"
    cons = []
    for (i, j, (x0, x1, z0, z1)) in contacts(blocks):
        x0, x1, z0, z1 = x0 + margin, x1 - margin, z0 + margin, z1 - margin
        if x1 < x0 or z1 < z0:
            continue
        cons.append((i, j, ((x0, z0), (x0, z1), (x1, z0), (x1, z1))))
    supported = {i for i, _, _ in cons}
    floating = [i for i in range(n) if i not in supported]
    if floating:
        return False, f"block {floating[0]} has no support"
    nvar = 4 * len(cons)
    A = np.zeros((3 * n, nvar))
    rhs = np.zeros(3 * n)
    for k, (i, j, corners) in enumerate(cons):
        for c, (px, pz) in enumerate(corners):
            v = 4 * k + c
            for blk, sign in ((i, 1.0), (j, -1.0)):
                if blk == GROUND:
                    continue
                A[3 * blk + 0, v] += sign
                A[3 * blk + 1, v] += sign * px
                A[3 * blk + 2, v] += sign * pz
    for b, blk in enumerate(blocks):
        w = blk.mass()
        cx, _, cz = blk.com()
        rhs[3 * b: 3 * b + 3] = (w, w * cx, w * cz)
    res = linprog(np.zeros(nvar), A_eq=A, b_eq=rhs, bounds=[(0, None)] * nvar, method="highs")
    if res.status == 0:
        return True, "equilibrium found"
    if res.status == 2:
        return False, "no compressive equilibrium (tips or slides off)"
    return False, f"LP status {res.status}: {res.message}"


@lru_cache(maxsize=200_000)
def _check_cached(key: Tuple[Tuple[int, ...], ...], grid: Grid, margin: float) -> Tuple[bool, bool, str]:
    blocks = [Block(*k) for k in key]
    ok, why = validate(blocks, grid)
    if not ok:
        return False, False, why
    st, why = equilibrium_exists(blocks, margin)
    return True, st, why


def check(blocks: Sequence[Block], grid: Grid = Grid(), margin: float = 0.02) -> Report:
    key = tuple((b.type, b.x, b.y, b.z, b.rot, b.mat) for b in blocks)
    valid, stable, why = _check_cached(key, grid, margin)
    height = max((b.box()[1][1] for b in blocks), default=0)
    return Report(valid, stable, why, height, len(blocks))


def check_sequence(blocks: Sequence[Block], grid: Grid = Grid(), margin: float = 0.02) -> Report:
    """Stable after every placement, in order (construction feasibility)."""
    for k in range(1, len(blocks) + 1):
        r = check(blocks[:k], grid, margin)
        if not r.stable:
            r.reason = f"after placing block {k - 1}: {r.reason}"
            return r
    return check(blocks, grid, margin)


def greedy_accept(blocks: Sequence[Block], grid: Grid = Grid(), margin: float = 0.02) -> List[Block]:
    """Rejection filter: keep each block only if the kept structure stays stable."""
    kept: List[Block] = []
    for b in blocks:
        if check(kept + [b], grid, margin).stable:
            kept.append(b)
    return kept


def naive_recursive_com_check(blocks: Sequence[Block]) -> bool:
    """The rule this module replaces. Kept only to show where it is wrong."""
    cons = contacts(blocks)
    above: Dict[int, List[int]] = {i: [] for i in range(len(blocks))}
    below: Dict[int, List[Tuple[int, Tuple]]] = {i: [] for i in range(len(blocks))}
    for i, j, r in cons:
        below[i].append((j, r))
        if j != GROUND:
            above[j].append(i)

    def load_set(i, seen):
        for u in above[i]:
            if u not in seen:
                seen.add(u)
                load_set(u, seen)
        return seen

    for i in range(len(blocks)):
        group = load_set(i, {i})
        m = sum(blocks[g].mass() for g in group)
        cx = sum(blocks[g].mass() * blocks[g].com()[0] for g in group) / m
        cz = sum(blocks[g].mass() * blocks[g].com()[2] for g in group) / m
        rects = [r for _, r in below[i]]
        if not rects:
            return False
        hx0, hx1 = min(r[0] for r in rects), max(r[1] for r in rects)
        hz0, hz1 = min(r[2] for r in rects), max(r[3] for r in rects)
        if not (hx0 <= cx <= hx1 and hz0 <= cz <= hz1):
            return False
    return True
