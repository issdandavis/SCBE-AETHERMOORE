"""Worm stamp: the output is the input plus one learned stamp at every anchor.

A sight tree decides each cell from what that cell sees. A stamp works the other way round:
some cells are anchors, and every anchor paints the same small picture around itself. A picture
that is not on the anchor's row, column or diagonals is out of a sight tree's reach, and it is
one short list of offsets here.

The stamp is learned the way image morphology learns a structuring element:

    learn   keep the offsets that are painted beside EVERY anchor that could show them (erosion)
    verify  paint the stamp at every anchor of every train pair; the caller keeps the stamp only
            if that gives the train outputs (dilation)

An anchor rule says which cells are anchors:

    any          every cell that is not background
    color<k>     every cell of color k
    lone         a cell that is not background and has no neighbour (8) that is not background
    obj_tl, obj_tr, obj_bl, obj_br
                 one corner of the bounding box of every one-color object (8-connected)
    obj_center   the middle of that box, when its height and width are odd

The rules are tried in that order, the rule with no condition first. A stamp offset paints the
anchor's color (``COPY``) or one fixed color, and it paints background cells only. An offset is
kept only if at least ``MIN_SUPPORT`` anchors could show it: one anchor alone cannot tell its own
stamp from a neighbour's. Then the offsets that the train pairs do not need are dropped, the
farthest first (``needed_offsets``): the stamp that is kept is the most local one that still
gives the train outputs.

Only tasks whose train pairs add cells on the background and change nothing else are fitted.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .worm_moves import background, seed_cells

COPY = -1
MIN_SUPPORT = 2
REACH = 29  # the largest offset on a 30 x 30 grid
MAX_PRUNED = 400  # a larger stamp is not searched for offsets it does not need
ANCHOR_RULES: tuple[str, ...] = (
    ("any",) + tuple(f"color{k}" for k in range(10)) + ("lone", "obj_tl", "obj_tr", "obj_bl", "obj_br", "obj_center")
)
_EIGHT = np.ones((3, 3), dtype=bool)
_UNSET = -1


def anchors(grid: np.ndarray, bg: int, rule: str) -> list[tuple[int, int, int]]:
    """(row, column, color) of every anchor of a grid under one anchor rule."""

    if rule == "any":
        return [(int(r), int(c), int(grid[r, c])) for r, c in np.argwhere(grid != bg)]
    if rule == "lone":
        return [(r, c, int(grid[r, c])) for r, c in seed_cells(grid, bg, True)]
    if rule.startswith("color"):
        color = int(rule[5:])
        return [] if color == bg else [(int(r), int(c), color) for r, c in np.argwhere(grid == color)]
    if rule not in ANCHOR_RULES:
        raise ValueError(f"unknown anchor rule: {rule}")
    found = []
    objects, _ = ndimage.label(grid != bg, structure=_EIGHT)
    for index, where in enumerate(ndimage.find_objects(objects), start=1):
        if where is None:
            continue
        colors = np.unique(grid[where][objects[where] == index])
        if len(colors) != 1:
            continue
        top, bottom, left, right = where[0].start, where[0].stop - 1, where[1].start, where[1].stop - 1
        if rule == "obj_center":
            if (bottom - top) % 2 or (right - left) % 2:
                continue
            found.append(((top + bottom) // 2, (left + right) // 2, int(colors[0])))
        else:
            found.append((top if rule[4] == "t" else bottom, left if rule[5] == "l" else right, int(colors[0])))
    return found


def adds_only(pairs: list[tuple[np.ndarray, np.ndarray]]) -> bool:
    """True if every output is its input with some background cells painted, and at least one cell is painted."""

    painted = False
    for grid, out in pairs:
        if grid.shape != out.shape:
            return False
        differs = grid != out
        if (differs & (grid != background(grid))).any():
            return False
        painted = painted or bool(differs.any())
    return painted


def learn_stamp(pairs: list[tuple[np.ndarray, np.ndarray]], rule: str) -> tuple[tuple[int, int, int], ...] | None:
    """The offsets painted beside every anchor, as (d_row, d_col, color or ``COPY``). None if there are none.

    The result is not checked against the pairs: ``fit_worm_stamp`` does that.
    """

    side = 2 * REACH + 1
    could_show = np.zeros((side, side), dtype=np.int64)
    shows = np.zeros((side, side), dtype=np.int64)
    fixed = np.full((side, side), _UNSET, dtype=np.int64)
    fixed_ok = np.ones((side, side), dtype=bool)
    copy_ok = np.ones((side, side), dtype=bool)
    count = 0
    for grid, out in pairs:
        h, w = grid.shape
        bg = background(grid)
        free = grid == bg
        painted = free & (out != grid)
        for r, c, color in anchors(grid, bg, rule):
            count += 1
            window = (slice(REACH - r, REACH - r + h), slice(REACH - c, REACH - c + w))
            could_show[window] += free
            shows[window] += painted
            seen = fixed[window]
            fixed_ok[window] &= ~(painted & (seen != _UNSET) & (seen != out))
            first = painted & (seen == _UNSET)
            seen[first] = out[first]
            copy_ok[window] &= ~(painted & (out != color))
    if count < MIN_SUPPORT:
        return None
    keep = (could_show >= MIN_SUPPORT) & (shows == could_show) & (copy_ok | fixed_ok)
    stamp = tuple(
        (int(i) - REACH, int(j) - REACH, COPY if copy_ok[i, j] else int(fixed[i, j])) for i, j in np.argwhere(keep)
    )
    return stamp or None


def _shifted(counts: np.ndarray, dr: int, dc: int) -> np.ndarray:
    """``counts`` moved by (dr, dc). What moves in from outside the grid is 0."""

    h, w = counts.shape
    out = np.zeros_like(counts)
    if abs(dr) >= h or abs(dc) >= w:
        return out
    rows_from, rows_to = slice(max(0, -dr), h - max(0, dr)), slice(max(0, dr), h - max(0, -dr))
    cols_from, cols_to = slice(max(0, -dc), w - max(0, dc)), slice(max(0, dc), w - max(0, -dc))
    out[rows_to, cols_to] = counts[rows_from, cols_from]
    return out


def needed_offsets(
    pairs: list[tuple[np.ndarray, np.ndarray]], rule: str, offsets: tuple[tuple[int, int, int], ...]
) -> tuple[tuple[int, int, int], ...]:
    """``offsets`` without the ones the pairs do not need, the farthest dropped first.

    An offset is not needed if every cell it paints in the pairs is painted by another offset too.
    Anchors that stand in a row or on a lattice show each other's stamps at far offsets; those
    offsets are not needed, and on a grid where the anchors stand differently they are wrong.
    """

    views = []
    for grid, _out in pairs:
        bg = background(grid)
        counts = np.zeros(grid.shape, dtype=np.int64)
        for r, c, _color in anchors(grid, bg, rule):
            counts[r, c] += 1
        views.append((counts, grid == bg))
    paints = {offset: [_shifted(counts, offset[0], offset[1]) * free for counts, free in views] for offset in offsets}
    cover = [sum(paints[offset][index] for offset in offsets) for index in range(len(views))]
    kept = list(offsets)
    for offset in sorted(offsets, key=lambda o: (-max(abs(o[0]), abs(o[1])), -abs(o[0]) - abs(o[1]), o)):
        own = paints[offset]
        if all((cover[index][own[index] > 0] > own[index][own[index] > 0]).all() for index in range(len(views))):
            for index in range(len(views)):
                cover[index] -= own[index]
            kept.remove(offset)
    return tuple(kept)


@dataclass(frozen=True)
class WormStamp:
    """An anchor rule and the offsets every anchor paints."""

    anchor: str
    offsets: tuple[tuple[int, int, int], ...]

    def apply(self, grid: np.ndarray) -> np.ndarray:
        grid = np.asarray(grid, dtype=np.int64)
        h, w = grid.shape
        bg = background(grid)
        out = grid.copy()
        if not self.offsets:
            return out
        table = np.asarray(self.offsets, dtype=np.int64)
        for r, c, color in anchors(grid, bg, self.anchor):
            rows, cols, paint = table[:, 0] + r, table[:, 1] + c, table[:, 2]
            inside = (rows >= 0) & (rows < h) & (cols >= 0) & (cols < w)
            rows, cols, paint = rows[inside], cols[inside], paint[inside]
            free = grid[rows, cols] == bg
            out[rows[free], cols[free]] = np.where(paint[free] == COPY, color, paint[free])
        return out

    def describe(self) -> str:
        parts = [f"({dr:+d},{dc:+d})={'anchor' if value == COPY else value}" for dr, dc, value in self.offsets]
        return f"at {self.anchor}: " + " ".join(parts)


def fit_worm_stamp(pairs: list[tuple[np.ndarray, np.ndarray]], max_offsets: int = 4000) -> WormStamp | None:
    """The first anchor rule whose stamp gives every output, or None.

    Returns None for pairs that do more than add cells on the background, and for a stamp of
    more than ``max_offsets`` offsets.
    """

    pairs = [(np.asarray(grid, dtype=np.int64), np.asarray(out, dtype=np.int64)) for grid, out in pairs]
    if not adds_only(pairs):
        return None
    for rule in ANCHOR_RULES:
        offsets = learn_stamp(pairs, rule)
        if offsets is None:
            continue
        stamp = WormStamp(anchor=rule, offsets=offsets)
        if not all(np.array_equal(stamp.apply(grid), out) for grid, out in pairs):
            continue
        if len(offsets) <= MAX_PRUNED:
            short = WormStamp(anchor=rule, offsets=needed_offsets(pairs, rule, offsets))
            if len(short.offsets) < len(offsets) and all(np.array_equal(short.apply(grid), out) for grid, out in pairs):
                stamp = short
        if len(stamp.offsets) <= max_offsets:
            return stamp
    return None
