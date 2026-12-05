"""Worm moves: lines grown from seed cells along headings set by an angle.

A heading is an angle of k * 45 degrees. Its grid step is

    (row step, column step) = (-round(sin(angle)), round(cos(angle)))

so the 8 headings are E, NE, N, NW, W, SW, S, SE. A worm is the set of headings
that every seed cell grows along. A straight worm is a bar: two headings 180
degrees apart. Turning the worm at the seed gives the other shapes.

    1 heading     a ray                               8 worms
    2 headings    a bar (the turn is 180 degrees)     4 worms
                  a bent worm: a turn of 45 degrees   8 worms
                               a turn of 90 degrees   8 worms
                               a turn of 135 degrees  8 worms
    4 headings    the plus (E N W S), the cross (NE NW SW SE)
    8 headings    the star

That is 39 shapes of the 255 sets of headings. Each shape has four variants:

    seeds   ``all``: every cell that is not background
            ``lone``: only a cell with no other non-background cell around it
    reach   ``stop``: the line stops at the first cell that is not background
            ``through``: the line passes it and goes on to the edge

A fifth kind turns at the wall in place of the seed: a diagonal ray that bounces
off the grid edge (``bounce``), 4 headings, 2 seed variants. 39 * 4 + 8 = 164 moves.

A worm paints the seed's own color, and only on background cells. It never changes
a cell that is not background and never changes the grid size.

Measured on the NeuroGolf tasks: docs/benchmarks/NEUROGOLF_MISS_SPLIT_2026-12-04.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np

HEADING_NAMES = ("E", "NE", "N", "NW", "W", "SW", "S", "SE")
HEADINGS: tuple[tuple[int, int], ...] = tuple(
    (-round(math.sin(math.radians(45 * k))), round(math.cos(math.radians(45 * k)))) for k in range(8)
)
PLUS = (0, 2, 4, 6)
CROSS = (1, 3, 5, 7)
STAR = tuple(range(8))
MAX_SEEDS = 120
MAX_FIRST_STATES = 24


def background(grid: np.ndarray) -> int:
    """The most common color of a grid. A tie goes to the lower color."""

    return int(np.bincount(np.asarray(grid, dtype=np.int64).ravel(), minlength=10).argmax())


def seed_cells(grid: np.ndarray, bg: int, lone: bool) -> list[tuple[int, int]]:
    """The cells a worm grows from, in row order."""

    h, w = grid.shape
    cells = [(int(r), int(c)) for r, c in zip(*np.nonzero(grid != bg))]
    if not lone:
        return cells
    padded = np.full((h + 2, w + 2), bg, dtype=grid.dtype)
    padded[1:-1, 1:-1] = grid
    return [(r, c) for r, c in cells if int((padded[r : r + 3, c : c + 3] != bg).sum()) == 1]


def grow(grid: np.ndarray, headings: tuple[int, ...], *, lone: bool, stop: bool, bounce: bool = False) -> np.ndarray:
    """Grow a line of the seed's color from every seed cell along each heading.

    The seeds and the cells that block a line are read from the input grid, so the
    result does not depend on the order the lines are drawn in, except where two
    lines of different colors cross: there the later seed in row order wins.
    A grid with more than ``MAX_SEEDS`` seeds is returned unchanged.
    """

    grid = np.asarray(grid, dtype=np.int64)
    h, w = grid.shape
    bg = background(grid)
    seeds = seed_cells(grid, bg, lone)
    if not seeds or len(seeds) > MAX_SEEDS:
        return grid.copy()
    out = grid.copy()
    for r, c in seeds:
        color = int(grid[r, c])
        for index in headings:
            dr, dc = HEADINGS[index]
            rr, cc = r, c
            for _ in range(2 * (h + w) if bounce else h + w):
                nr, nc = rr + dr, cc + dc
                if bounce:
                    if not 0 <= nr < h:
                        dr = -dr
                        nr = rr + dr
                    if not 0 <= nc < w:
                        dc = -dc
                        nc = cc + dc
                if not (0 <= nr < h and 0 <= nc < w):
                    break
                rr, cc = nr, nc
                if grid[rr, cc] != bg:
                    if stop or bounce:
                        break
                    continue
                out[rr, cc] = color
    return out


@dataclass(frozen=True)
class WormMove:
    """One worm move. ``monotone`` says it only paints background cells and keeps the grid size."""

    name: str
    headings: tuple[int, ...]
    lone: bool
    stop: bool
    bounce: bool = False
    monotone: bool = True

    def apply(self, grid: np.ndarray) -> np.ndarray:
        return grow(grid, self.headings, lone=self.lone, stop=self.stop, bounce=self.bounce)

    def as_args(self) -> dict[str, object]:
        """The move as the arguments of a ``worm_grow`` program step."""

        return {"headings": list(self.headings), "lone": self.lone, "stop": self.stop, "bounce": self.bounce}


def worm_shapes() -> list[tuple[str, tuple[int, ...]]]:
    """The 39 worm shapes: 8 rays, 4 bars, 24 bent worms, the plus, the cross and the star."""

    shapes: list[tuple[str, tuple[int, ...]]] = [(HEADING_NAMES[k], (k,)) for k in range(8)]
    shapes += [(f"{HEADING_NAMES[a]}.{HEADING_NAMES[b]}", (a, b)) for a, b in combinations(range(8), 2)]
    shapes += [("plus", PLUS), ("cross", CROSS), ("star", STAR)]
    return shapes


def turn_degrees(headings: tuple[int, ...]) -> int | None:
    """The turn of a two-armed worm in degrees: 45, 90, 135, or 180 for the straight bar. None for other shapes."""

    if len(headings) != 2:
        return None
    apart = (headings[1] - headings[0]) % 8
    return 45 * min(apart, 8 - apart)


def is_bar(headings: tuple[int, ...]) -> bool:
    """True for two headings 180 degrees apart: the straight worm."""

    return turn_degrees(headings) == 180


def worm_moves() -> list[WormMove]:
    """Every worm move: 39 shapes x 2 seed rules x 2 reach rules, and 8 bouncing diagonal rays."""

    moves = [
        WormMove(
            name=f"worm_{shape}_{'lone' if lone else 'all'}_{'stop' if stop else 'through'}",
            headings=headings,
            lone=lone,
            stop=stop,
        )
        for shape, headings in worm_shapes()
        for lone in (False, True)
        for stop in (True, False)
    ]
    moves += [
        WormMove(
            name=f"worm_{HEADING_NAMES[k]}_{'lone' if lone else 'all'}_bounce",
            headings=(k,),
            lone=lone,
            stop=True,
            bounce=True,
        )
        for k in CROSS
        for lone in (False, True)
    ]
    return moves


WORM_MOVES: tuple[WormMove, ...] = tuple(worm_moves())
WORM_BY_NAME: dict[str, WormMove] = {move.name: move for move in WORM_MOVES}


def paint_can_reach(grids: list[np.ndarray], targets: list[np.ndarray]) -> bool:
    """True if painting background cells could turn every grid into its target.

    That needs the same grid size and a target that keeps every cell that is not
    background. A move that only paints background cells cannot reach the target
    from any other state.
    """

    for grid, target in zip(grids, targets):
        if grid.shape != target.shape:
            return False
        kept = grid != background(grid)
        if not np.array_equal(grid[kept], target[kept]):
            return False
    return True


def worm_path_fitting(inputs: list[np.ndarray], outputs: list[np.ndarray]) -> tuple[WormMove, ...] | None:
    """The first path of one or two worm moves that turns every input into its output. None if there is none.

    One move is tried before two. The first move of a two-move path must paint only
    cells that the output also has (``paint_can_reach``), and at most
    ``MAX_FIRST_STATES`` distinct results of a first move are extended.
    """

    inputs = [np.asarray(grid, dtype=np.int64) for grid in inputs]
    outputs = [np.asarray(grid, dtype=np.int64) for grid in outputs]
    if not inputs or not paint_can_reach(inputs, outputs):
        return None
    if all(np.array_equal(grid, target) for grid, target in zip(inputs, outputs)):
        return None
    start = tuple(grid.tobytes() for grid in inputs)
    seen = {start}
    firsts: list[tuple[WormMove, list[np.ndarray]]] = []
    for move in WORM_MOVES:
        grids = [move.apply(grid) for grid in inputs]
        if all(np.array_equal(grid, target) for grid, target in zip(grids, outputs)):
            return (move,)
        state = tuple(grid.tobytes() for grid in grids)
        if state not in seen and paint_can_reach(grids, outputs):
            seen.add(state)
            firsts.append((move, grids))
    for first, grids in firsts[:MAX_FIRST_STATES]:
        for second in WORM_MOVES:
            if all(np.array_equal(second.apply(grid), target) for grid, target in zip(grids, outputs)):
                return (first, second)
    return None
