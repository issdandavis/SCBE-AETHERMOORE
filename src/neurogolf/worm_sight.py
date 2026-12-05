"""Worm sight: a per-cell rule learned from what a worm sees along the 8 headings.

The headings are the 8 angles of ``worm_moves`` (k * 45 degrees). For every cell of
a grid a row of features is computed from the input grid alone. A decision tree
over the features gives the output color of the cell. The tree is fitted until it
reproduces every fit pair exactly, and it refuses (``None``) when two cells with
the same features need different colors.

Feature groups (every value is 0..10; 10 = "off the grid" or "none"):

    near      own color, and the color of the next cell along each heading (3x3)
    sight     the first color that is not background along each heading, how far
              it is (0 none, 1 next cell, 2 two cells, 3 farther), the parity of
              the row and of the column, the border flag, the background flag
    between   per axis (E-W, N-S, NE-SW, NW-SE): 1 when the worm sees the same
              color both ways
    region    for a background cell: enclosed or not, the size of its hole, the
              color of the wall around an enclosed hole. For any other cell: the
              size of its object, the size of its one-color part, whether the
              object touches the border, is the largest, is the smallest, and how
              many colors it has
    mirror    the color of the cell mirrored left-right, top-bottom, through the
              center, and across the two diagonals (square grids)
    count     how many of the 8 and of the 4 next cells are not background, how
              many have the cell's own color, how many cells of the row and of
              the column are not background
    rank      the rank of the cell's color by count in the grid, the most common
              and the least common color that is not background
    period    the color of the cell's class when the colored cells repeat: by
              row, by column, along each diagonal, and as a tile. The period is
              the smallest one (at most 6) that gives every class one color
    box       the bounding box of the cell's object: height, width; whether the
              cell is on the edge or a corner of a box, how many boxes it is in,
              and the color of the one-color object whose box it is in
    shift     the color two cells away along each heading, and three cells away
              along E, N, W, S
    line      the one color of the row, and of the column, when it has only one
    nearer    per axis: which of the two colors in sight is nearer (1, 2), or 3
              when they are equally far; the color of the nearest cell in sight
              along E, N, W, S, and along all 8 headings
    mods      row and column modulo 3, row + column modulo 2 and 3, row - column
              modulo 3
    run       the length of the cell's one-color run along E-W and along N-S

Feature sets: ``near``; ``sight`` (near, sight); ``full`` (near to rank); ``wide``
(full, period, box, shift, line); ``all`` (wide, nearer, mods, run).

A leaf of the tree is an action. With ``copy`` leaves the actions are: paint one
fixed color, keep the cell's own color, or copy a color feature (what the worm sees
along a heading, a mirror cell, the wall color, the most or least common color, a
period, box, shift, line or nearest color). Without, a leaf is a fixed color.

``SightTree`` is for tasks whose output has the size of the input.

``ScaledSightTree`` is for tasks whose output is the input times a whole factor
(kh high, kw wide). Every output cell takes the features of one input cell, and
five place columns follow them. There are two views:

    zoom      output (R, C) reads input (R // kh, C // kw): each input cell becomes
              a block. Its place is where it is in the block: (R % kh, C % kw)
    tile      output (R, C) reads input (R % h, C % w): the input is repeated. Its
              place is which copy it is in: (R // h, C // w)

The place columns: the place row and column (at most 9), whether each is odd, and
``pointed``, the color of the input cell at the place (10 outside the grid).

``FoldSightTree`` is for tasks whose input is kh x kw parts, each the size of the
output, with no line or one separator line between two parts. Every output cell
reads the same cell of each part. Its columns: the color in every part, how many
parts are colored there, how many different colors, and the two parities.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .worm_moves import HEADINGS, background

OFF = 10  # "off the grid" and "none"
VALUES = 11  # feature values are 0..10
KEEP = 10  # leaf action: keep the cell's own color
COPY = 11  # leaf action COPY + f: copy feature column f

FULL_GROUPS = ("near", "sight", "between", "region", "mirror", "count", "rank")
WIDE_GROUPS = FULL_GROUPS + ("period", "box", "shift", "line")
GROUPS = WIDE_GROUPS + ("nearer", "mods", "run")
FEATURE_SETS: dict[str, tuple[str, ...]] = {
    "near": ("near",),
    "sight": ("near", "sight"),
    "full": FULL_GROUPS,
    "wide": WIDE_GROUPS,
    "all": GROUPS,
}
EIGHT = np.ones((3, 3), dtype=np.int64)
MAX_HOLES = 80
MAX_PERIOD = 6
ORTHOGONAL = (0, 2, 4, 6)  # E, N, W, S in HEADINGS


def _shifted(padded: np.ndarray, reach: int, h: int, w: int, dr: int, dc: int) -> np.ndarray:
    return padded[reach + dr : reach + dr + h, reach + dc : reach + dc + w]


def _region_columns(grid: np.ndarray, bg: int) -> list[np.ndarray]:
    h, w = grid.shape
    is_bg = grid == bg
    border = np.zeros((h, w), dtype=bool)
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = True

    enclosed = np.zeros((h, w), dtype=np.int64)
    hole_size = np.zeros((h, w), dtype=np.int64)
    wall = np.full((h, w), OFF, dtype=np.int64)
    holes, hole_count = ndimage.label(is_bg)
    if hole_count:
        sizes = np.bincount(holes.ravel(), minlength=hole_count + 1)
        open_holes = np.unique(holes[border & is_bg])
        closed = np.ones(hole_count + 1, dtype=bool)
        closed[0] = False
        closed[open_holes] = False
        enclosed = closed[holes].astype(np.int64)
        hole_size = np.where(is_bg, np.minimum(sizes[holes], 10), 0)
        closed_ids = np.nonzero(closed)[0]
        if len(closed_ids) <= MAX_HOLES:
            for hole in closed_ids:
                inside = holes == hole
                ring = ndimage.binary_dilation(inside, structure=EIGHT) & ~inside
                colors = np.unique(grid[ring])
                if len(colors) == 1:
                    wall[inside] = colors[0]

    obj_size = np.zeros((h, w), dtype=np.int64)
    touches = np.zeros((h, w), dtype=np.int64)
    largest = np.zeros((h, w), dtype=np.int64)
    smallest = np.zeros((h, w), dtype=np.int64)
    obj_colors = np.zeros((h, w), dtype=np.int64)
    objects, object_count = ndimage.label(~is_bg, structure=EIGHT)
    if object_count:
        sizes = np.bincount(objects.ravel(), minlength=object_count + 1)
        sizes[0] = 0
        obj_size = np.minimum(sizes[objects], 10)
        on_border = np.zeros(object_count + 1, dtype=np.int64)
        on_border[np.unique(objects[border & ~is_bg])] = 1
        touches = on_border[objects]
        real = sizes[1:]
        if object_count > 1:
            top, low = real.max(), real.min()
            if (real == top).sum() == 1:
                largest = (objects == 1 + int(real.argmax())).astype(np.int64)
            if (real == low).sum() == 1:
                smallest = (objects == 1 + int(real.argmin())).astype(np.int64)
        pairs = np.unique(np.stack([objects[~is_bg], grid[~is_bg]], axis=1), axis=0)
        color_count = np.bincount(pairs[:, 0], minlength=object_count + 1)
        obj_colors = np.where(is_bg, 0, np.minimum(color_count[objects], 10))

    part_size = np.zeros((h, w), dtype=np.int64)
    for color in np.unique(grid[~is_bg]):
        parts, part_count = ndimage.label(grid == color)
        if part_count:
            sizes = np.bincount(parts.ravel(), minlength=part_count + 1)
            sizes[0] = 0
            part_size = np.maximum(part_size, np.minimum(sizes[parts], 10))

    return [enclosed, hole_size, wall, obj_size, part_size, touches, largest, smallest, obj_colors]


def _class_colors(keys: np.ndarray, classes: int, colors: np.ndarray) -> np.ndarray | None:
    """The one color of each class, OFF for a class with no colored cell. None if a class has two colors."""

    low = np.full(classes, OFF, dtype=np.int64)
    high = np.full(classes, -1, dtype=np.int64)
    np.minimum.at(low, keys, colors)
    np.maximum.at(high, keys, colors)
    used = high >= 0
    if not (low[used] == high[used]).all():
        return None
    return np.where(used, low, OFF)


def _period_columns(grid: np.ndarray, is_bg: np.ndarray) -> list[np.ndarray]:
    """The color of each cell's class under the smallest period that gives every class one color."""

    h, w = grid.shape
    rows, cols = np.indices((h, w))
    none = np.full((h, w), OFF, dtype=np.int64)
    if is_bg.all():
        return [none] * 5
    colored = grid[~is_bg]
    columns = []
    for keys in (rows, cols, rows + cols, rows - cols + w):
        column = none
        for period in range(1, MAX_PERIOD + 1):
            table = _class_colors(keys[~is_bg] % period, period, colored)
            if table is not None:
                column = table[keys % period]
                break
        columns.append(column)
    tile = none
    sizes = sorted(
        ((p, q) for p in range(1, MAX_PERIOD + 1) for q in range(1, MAX_PERIOD + 1)),
        key=lambda size: (size[0] * size[1], size),
    )
    for p, q in sizes:
        keys = (rows % p) * q + cols % q
        table = _class_colors(keys[~is_bg], p * q, colored)
        if table is not None:
            tile = table[keys]
            break
    return columns + [tile]


def _box_columns(grid: np.ndarray, is_bg: np.ndarray) -> list[np.ndarray]:
    """Bounding boxes of the 8-connected objects, as seen from each cell."""

    h, w = grid.shape
    box_h = np.zeros((h, w), dtype=np.int64)
    box_w = np.zeros((h, w), dtype=np.int64)
    edge = np.zeros((h, w), dtype=np.int64)
    corner = np.zeros((h, w), dtype=np.int64)
    in_box = np.zeros((h, w), dtype=np.int64)
    box_color = np.full((h, w), OFF, dtype=np.int64)
    objects, _ = ndimage.label(~is_bg, structure=EIGHT)
    for index, where in enumerate(ndimage.find_objects(objects), start=1):
        if where is None:
            continue
        member = objects[where] == index
        height, width = member.shape
        box_h[where] = np.where(member, min(height, 10), box_h[where])
        box_w[where] = np.where(member, min(width, 10), box_w[where])
        rows, cols = np.indices((height, width))
        on_rows = (rows == 0) | (rows == height - 1)
        on_cols = (cols == 0) | (cols == width - 1)
        edge[where] = np.maximum(edge[where], (on_rows | on_cols).astype(np.int64))
        corner[where] = np.maximum(corner[where], (on_rows & on_cols).astype(np.int64))
        colors = np.unique(grid[where][member])
        color = int(colors[0]) if len(colors) == 1 else OFF
        first = in_box[where] == 0
        box_color[where] = np.where(first | (box_color[where] == color), color, OFF)
        in_box[where] = np.minimum(in_box[where] + 1, 2)
    return [box_h, box_w, edge, corner, in_box, box_color]


def _line_columns(grid: np.ndarray, is_bg: np.ndarray) -> list[np.ndarray]:
    """The one color of each row and of each column. OFF when it has none or several."""

    h, w = grid.shape
    low = np.where(is_bg, OFF, grid)
    high = np.where(is_bg, -1, grid)
    row_color = np.where(low.min(axis=1) == high.max(axis=1), low.min(axis=1), OFF)
    col_color = np.where(low.min(axis=0) == high.max(axis=0), low.min(axis=0), OFF)
    return [np.broadcast_to(row_color[:, None], (h, w)), np.broadcast_to(col_color[None, :], (h, w))]


def _nearest_color(sees: list[np.ndarray], distance: list[np.ndarray], headings: tuple[int, ...]) -> np.ndarray:
    """The color of the nearest cell in sight along the headings. OFF if none, or if the nearest ones differ."""

    never = 10**6
    reach = np.stack([np.where(distance[k] > 0, distance[k], never) for k in headings])
    best = reach.min(axis=0)
    color = np.full(best.shape, OFF, dtype=np.int64)
    clash = np.zeros(best.shape, dtype=bool)
    for position, k in enumerate(headings):
        nearest = (reach[position] == best) & (best < never)
        clash |= nearest & (color != OFF) & (color != sees[k])
        color = np.where(nearest & (color == OFF), sees[k], color)
    return np.where(clash, OFF, color)


def _nearer_columns(sees: list[np.ndarray], distance: list[np.ndarray]) -> list[np.ndarray]:
    columns = []
    for k in range(4):
        one, other = distance[k], distance[k + 4]
        value = np.zeros(one.shape, dtype=np.int64)
        value = np.where((one > 0) & ((other == 0) | (one < other)), 1, value)
        value = np.where((other > 0) & ((one == 0) | (other < one)), 2, value)
        value = np.where((one > 0) & (one == other), 3, value)
        columns.append(value)
    return columns + [_nearest_color(sees, distance, ORTHOGONAL), _nearest_color(sees, distance, tuple(range(8)))]


def _run_columns(grid: np.ndarray, padded: np.ndarray, reach: int) -> list[np.ndarray]:
    """The length of the cell's one-color run along E-W and along N-S, at most 10."""

    h, w = grid.shape
    columns = []
    for axis in (0, 2):
        total = np.ones((h, w), dtype=np.int64)
        for k in (axis, axis + 4):
            dr, dc = HEADINGS[k]
            alive = np.ones((h, w), dtype=bool)
            for step in range(1, reach + 1):
                alive &= _shifted(padded, reach, h, w, dr * step, dc * step) == grid
                if not alive.any():
                    break
                total += alive
        columns.append(np.minimum(total, 10))
    return columns


def feature_columns(feature_set: str) -> tuple[list[str], list[int]]:
    """The column names of a feature set, and the indices of the columns that hold a color."""

    names: list[str] = []
    colors: list[int] = []
    for group in FEATURE_SETS[feature_set]:
        if group == "near":
            colors += list(range(len(names), len(names) + 9))
            names += ["own"] + [f"near{k}" for k in range(8)]
        elif group == "sight":
            colors += list(range(len(names), len(names) + 8))
            names += [f"sees{k}" for k in range(8)] + [f"far{k}" for k in range(8)]
            names += ["row2", "col2", "edge", "is_bg"]
        elif group == "between":
            names += ["between_EW", "between_NS", "between_NESW", "between_NWSE"]
        elif group == "region":
            colors.append(len(names) + 2)
            names += ["enclosed", "hole_size", "wall", "obj_size", "part_size", "touches", "largest", "smallest"]
            names += ["obj_colors"]
        elif group == "mirror":
            colors += list(range(len(names), len(names) + 5))
            names += ["mirror_lr", "mirror_tb", "mirror_180", "mirror_diag", "mirror_anti"]
        elif group == "count":
            names += ["n8", "n4", "same8", "row_count", "col_count"]
        elif group == "rank":
            colors += [len(names) + 1, len(names) + 2]
            names += ["own_rank", "top_color", "least_color"]
        elif group == "period":
            colors += list(range(len(names), len(names) + 5))
            names += ["period_row", "period_col", "period_diag", "period_anti", "period_tile"]
        elif group == "box":
            colors.append(len(names) + 5)
            names += ["box_h", "box_w", "box_edge", "box_corner", "in_box", "box_color"]
        elif group == "shift":
            colors += list(range(len(names), len(names) + 12))
            names += [f"two{k}" for k in range(8)] + [f"three{k}" for k in ORTHOGONAL]
        elif group == "line":
            colors += [len(names), len(names) + 1]
            names += ["row_color", "col_color"]
        elif group == "nearer":
            colors += [len(names) + 4, len(names) + 5]
            names += ["nearer_EW", "nearer_NS", "nearer_NESW", "nearer_NWSE", "nearest4", "nearest8"]
        elif group == "mods":
            names += ["row3", "col3", "sum2", "sum3", "diff3"]
        elif group == "run":
            names += ["run_EW", "run_NS"]
    return names, colors


def cell_features(grid: np.ndarray, feature_set: str = "full") -> np.ndarray:
    """Feature rows for every cell of a grid, in row order. Shape (cells, features)."""

    grid = np.asarray(grid, dtype=np.int64)
    h, w = grid.shape
    bg = background(grid)
    is_bg = grid == bg
    groups = FEATURE_SETS[feature_set]
    reach = max(h, w, 3)  # the shift group looks 3 cells away, also on a grid smaller than that
    padded = np.full((h + 2 * reach, w + 2 * reach), OFF, dtype=np.int64)
    padded[reach : reach + h, reach : reach + w] = grid
    columns: list[np.ndarray] = []
    sees: list[np.ndarray] = []
    distance: list[np.ndarray] = []
    rows, cols = np.indices((h, w))

    if "near" in groups:
        columns.append(grid)
        columns += [_shifted(padded, reach, h, w, dr, dc) for dr, dc in HEADINGS]
    if "sight" in groups or "between" in groups or "nearer" in groups:
        for dr, dc in HEADINGS:
            seen = np.full((h, w), OFF, dtype=np.int64)
            steps = np.zeros((h, w), dtype=np.int64)
            for step in range(1, reach + 1):
                ahead = _shifted(padded, reach, h, w, dr * step, dc * step)
                found = (seen == OFF) & (ahead != OFF) & (ahead != bg)
                if found.any():
                    seen = np.where(found, ahead, seen)
                    steps = np.where(found, step, steps)
            sees.append(seen)
            distance.append(steps)
        if "sight" in groups:
            edge = ((rows == 0) | (rows == h - 1) | (cols == 0) | (cols == w - 1)).astype(np.int64)
            far = [np.minimum(steps, 3) for steps in distance]
            columns += sees + far + [rows % 2, cols % 2, edge, is_bg.astype(np.int64)]
    if "between" in groups:
        columns += [((sees[k] == sees[k + 4]) & (sees[k] != OFF)).astype(np.int64) for k in range(4)]
    if "region" in groups:
        columns += _region_columns(grid, bg)
    if "mirror" in groups:
        columns += [grid[:, ::-1], grid[::-1, :], grid[::-1, ::-1]]
        if h == w:
            columns += [grid.T, grid[::-1, ::-1].T]
        else:
            columns += [np.full((h, w), OFF, dtype=np.int64)] * 2
    if "count" in groups:
        other = (padded != OFF) & (padded != bg)
        n8 = sum(_shifted(other, reach, h, w, dr, dc).astype(np.int64) for dr, dc in HEADINGS)
        n4 = sum(_shifted(other, reach, h, w, *HEADINGS[k]).astype(np.int64) for k in (0, 2, 4, 6))
        same8 = sum((_shifted(padded, reach, h, w, dr, dc) == grid).astype(np.int64) for dr, dc in HEADINGS)
        row_count = np.broadcast_to(np.minimum((~is_bg).sum(axis=1), 10)[:, None], (h, w))
        col_count = np.broadcast_to(np.minimum((~is_bg).sum(axis=0), 10)[None, :], (h, w))
        columns += [n8, n4, same8, row_count, col_count]
    if "rank" in groups:
        counts = np.bincount(grid.ravel(), minlength=10).astype(np.int64)
        counts[bg] = 0
        order = [int(color) for color in np.argsort(-counts, kind="stable") if counts[color] > 0]
        rank_of = np.zeros(VALUES, dtype=np.int64)
        for position, color in enumerate(order):
            rank_of[color] = min(position + 1, 9)
        top = order[0] if order else OFF
        least = order[-1] if order else OFF
        columns += [rank_of[grid], np.full((h, w), top, dtype=np.int64), np.full((h, w), least, dtype=np.int64)]
    if "period" in groups:
        columns += _period_columns(grid, is_bg)
    if "box" in groups:
        columns += _box_columns(grid, is_bg)
    if "shift" in groups:
        columns += [_shifted(padded, reach, h, w, 2 * dr, 2 * dc) for dr, dc in HEADINGS]
        columns += [_shifted(padded, reach, h, w, 3 * HEADINGS[k][0], 3 * HEADINGS[k][1]) for k in ORTHOGONAL]
    if "line" in groups:
        columns += _line_columns(grid, is_bg)
    if "nearer" in groups:
        columns += _nearer_columns(sees, distance)
    if "mods" in groups:
        columns += [rows % 3, cols % 3, (rows + cols) % 2, (rows + cols) % 3, (rows - cols) % 3]
    if "run" in groups:
        columns += _run_columns(grid, padded, reach)
    return np.stack([np.asarray(column).ravel() for column in columns], axis=1).astype(np.int64)


@dataclass(frozen=True)
class SightTree:
    """A decision tree over cell features.

    ``nodes`` holds (feature, value, yes, no) for a test ``feature == value`` and
    (-1, action, -1, -1) for a leaf. An action below 10 is a fixed color, ``KEEP``
    keeps the cell's own color, ``COPY + f`` copies feature column ``f``.
    """

    feature_set: str
    copy: bool
    nodes: tuple[tuple[int, int, int, int], ...]

    @property
    def name(self) -> str:
        return f"worm_sight_{self.feature_set}{'_copy' if self.copy else ''}"

    @property
    def leaves(self) -> int:
        return sum(1 for node in self.nodes if node[0] < 0)

    def apply(self, grid: np.ndarray) -> np.ndarray:
        grid = np.asarray(grid, dtype=np.int64)
        return _run_tree(self.nodes, cell_features(grid, self.feature_set), grid.ravel()).reshape(grid.shape)

    def describe(self) -> str:
        """The tree as text, one node per line."""

        return _describe(self.nodes, feature_columns(self.feature_set)[0])


def _run_tree(nodes: tuple[tuple[int, int, int, int], ...], features: np.ndarray, own: np.ndarray) -> np.ndarray:
    """The output color of every feature row. ``own`` is the color that a KEEP leaf gives."""

    out = own.copy()
    stack = [(0, np.arange(len(features)))]
    while stack:
        index, cells = stack.pop()
        feature, value, yes, no = nodes[index]
        if feature < 0:
            if value < KEEP:
                out[cells] = value
            elif value >= COPY:
                copied = features[cells, value - COPY]
                out[cells] = np.where(copied == OFF, own[cells], copied)
            continue
        match = features[cells, feature] == value
        if match.any():
            stack.append((yes, cells[match]))
        if not match.all():
            stack.append((no, cells[~match]))
    return out


def _describe(nodes: tuple[tuple[int, int, int, int], ...], names: list[str]) -> str:
    lines: list[str] = []
    stack = [(0, 0)]
    while stack:
        index, depth = stack.pop()
        feature, value, yes, no = nodes[index]
        if feature < 0:
            action = f"paint {value}" if value < KEEP else "keep" if value == KEEP else f"copy {names[value - COPY]}"
            lines.append("  " * depth + action)
            continue
        lines.append("  " * depth + f"{names[feature]} == {value}?")
        stack.append((no, depth + 1))
        stack.append((yes, depth + 1))
    return "\n".join(lines)


def _best_split(features: np.ndarray, labels: np.ndarray, weights: np.ndarray, classes: int) -> tuple[int, int]:
    """The (feature, value) test with the lowest weighted Gini impurity after the split. (-1, -1) if none splits."""

    total = float(weights.sum())
    all_counts = np.bincount(labels, weights=weights, minlength=classes)
    best = (float("inf"), -1, -1)
    for feature in range(features.shape[1]):
        table = np.bincount(features[:, feature] * classes + labels, weights=weights, minlength=VALUES * classes)
        table = table.reshape(VALUES, classes)
        inside = table.sum(axis=1)
        for value in np.nonzero(inside)[0]:
            if inside[value] == total:
                continue
            yes = table[value]
            no = all_counts - yes
            n_yes, n_no = float(inside[value]), total - float(inside[value])
            impurity = (n_yes - float((yes**2).sum()) / n_yes) + (n_no - float((no**2).sum()) / n_no)
            if impurity < best[0] - 1e-9:
                best = (impurity, feature, int(value))
    return best[1], best[2]


def _accepted_actions(features: np.ndarray, targets: np.ndarray, color_columns: list[int], copy: bool) -> np.ndarray:
    """Boolean table (rows, actions): the actions that give each row its target color."""

    accepted = np.zeros((len(targets), COPY + features.shape[1]), dtype=bool)
    accepted[np.arange(len(targets)), targets] = True
    if copy:
        accepted[:, KEEP] = features[:, 0] == targets
        for column in color_columns:
            if column:
                accepted[:, COPY + column] = features[:, column] == targets
    return accepted


def _cover_order(accepted: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, list[int]]:
    """Greedy set cover of the rows by actions. Returns (the action of each row, the actions in pick order).

    Each pick is the action that gives the most weight of rows not covered yet. On a
    tie the lower action wins except that KEEP comes first: keep, fixed colors, copies.
    """

    tie_order = np.array([KEEP] + [a for a in range(accepted.shape[1]) if a != KEEP])
    primary = np.full(len(weights), -1, dtype=np.int64)
    order: list[int] = []
    left = np.ones(len(weights), dtype=bool)
    while left.any():
        gain = (accepted[left] * weights[left, None]).sum(axis=0)[tie_order]
        action = int(tie_order[int(gain.argmax())])
        covered = left & accepted[:, action]
        primary[covered] = action
        left &= ~covered
        order.append(action)
    return primary, order


def fit_sight_tree(pairs, feature_set: str = "full", copy: bool = True, max_nodes: int = 4000) -> SightTree | None:
    """Fit a tree that gives every output cell of every pair. None if it cannot.

    It cannot when a pair changes the grid size, when two cells with the same
    features need different colors, or when the tree would pass ``max_nodes``.
    """

    blocks, targets = [], []
    for grid, target in pairs:
        grid = np.asarray(grid, dtype=np.int64)
        target = np.asarray(target, dtype=np.int64)
        if grid.shape != target.shape:
            return None
        blocks.append(cell_features(grid, feature_set))
        targets.append(target.ravel())
    if not blocks:
        return None
    nodes = _fit_nodes(blocks, targets, feature_columns(feature_set)[1], copy, max_nodes)
    return None if nodes is None else SightTree(feature_set=feature_set, copy=copy, nodes=nodes)


def _fit_nodes(
    blocks: list[np.ndarray], targets: list[np.ndarray], color_columns: list[int], copy: bool, max_nodes: int
) -> tuple[tuple[int, int, int, int], ...] | None:
    """Fit the nodes of a tree that gives every target color from its feature row. None if it cannot."""

    rows = np.concatenate([np.concatenate(blocks), np.concatenate(targets)[:, None]], axis=1)
    rows, weights = np.unique(rows, axis=0, return_counts=True)
    features, labels = rows[:, :-1], rows[:, -1]
    if len(np.unique(features, axis=0)) != len(features):
        return None  # the same features with two different colors
    weights = weights.astype(np.float64)

    accepted = _accepted_actions(features, labels, color_columns, copy)
    primary, order = _cover_order(accepted, weights)
    rank = np.full(accepted.shape[1], len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))
    codes = rank[primary]  # compact class labels for the split criterion
    classes = len(order)

    nodes: list[tuple[int, int, int, int]] = []
    stack = [(np.arange(len(features)), -1, 0)]  # (rows of the node, parent index, 1 = yes branch / 2 = no branch)
    while stack:
        members, parent, branch = stack.pop()
        index = len(nodes)
        if index >= max_nodes:
            return None
        if parent >= 0:
            feature, value, yes, no = nodes[parent]
            nodes[parent] = (feature, value, index, no) if branch == 1 else (feature, value, yes, index)
        shared = np.nonzero(accepted[members].all(axis=0))[0]
        if len(shared):
            nodes.append((-1, int(shared[int(rank[shared].argmin())]), -1, -1))
            continue
        feature, value = _best_split(features[members], codes[members], weights[members], classes)
        if feature < 0:
            return None
        match = features[members, feature] == value
        nodes.append((feature, value, -1, -1))
        stack.append((members[~match], index, 2))
        stack.append((members[match], index, 1))
    return tuple(nodes)


# --- outputs that are the input times a whole factor ----------------------------------------------

SCALE_VIEWS = ("zoom", "tile")
PLACE_NAMES = ("place_row", "place_col", "place_row_odd", "place_col_odd", "pointed")


def whole_ratio(pairs) -> tuple[int, int] | None:
    """(kh, kw) when every output is kh times as high and kw times as wide as its input.

    None when a pair has no whole ratio, when the pairs do not share one, and for (1, 1).
    """

    found: set[tuple[int, int]] = set()
    for grid, target in pairs:
        shape, out_shape = np.shape(grid), np.shape(target)
        if len(shape) != 2 or len(out_shape) != 2 or not shape[0] or not shape[1]:
            return None
        if out_shape[0] % shape[0] or out_shape[1] % shape[1] or not out_shape[0] or not out_shape[1]:
            return None
        found.add((out_shape[0] // shape[0], out_shape[1] // shape[1]))
    if len(found) != 1 or (1, 1) in found:
        return None
    return found.pop()


def scaled_feature_columns(feature_set: str, place: bool = True) -> tuple[list[str], list[int]]:
    """The column names of a scaled table, and the indices of the columns that hold a color."""

    names, colors = feature_columns(feature_set)
    if place:
        colors = colors + [len(names) + PLACE_NAMES.index("pointed")]
        names = names + list(PLACE_NAMES)
    return names, colors


def scaled_features(grid: np.ndarray, feature_set: str, view: str, kh: int, kw: int, place: bool = True) -> np.ndarray:
    """Feature rows for every cell of an output kh times as high and kw times as wide as ``grid``, in row order.

    ``place=False`` leaves the five place columns out (the control).
    """

    grid = np.asarray(grid, dtype=np.int64)
    h, w = grid.shape
    width = len(feature_columns(feature_set)[0])
    base = cell_features(grid, feature_set).reshape(h, w, width)
    rows, cols = np.meshgrid(np.arange(h * kh), np.arange(w * kw), indexing="ij")
    if view == "zoom":
        source_r, source_c, place_r, place_c = rows // kh, cols // kw, rows % kh, cols % kw
    elif view == "tile":
        source_r, source_c, place_r, place_c = rows % h, cols % w, rows // h, cols // w
    else:
        raise ValueError(f"unknown view {view!r}")
    features = base[source_r, source_c].reshape(-1, width)
    if not place:
        return features
    inside = (place_r < h) & (place_c < w)
    pointed = np.where(inside, grid[np.minimum(place_r, h - 1), np.minimum(place_c, w - 1)], OFF)
    columns = [np.minimum(place_r, 9), np.minimum(place_c, 9), place_r % 2, place_c % 2, pointed]
    return np.concatenate([features, np.stack([column.ravel() for column in columns], axis=1)], axis=1)


@dataclass(frozen=True)
class ScaledSightTree:
    """A sight tree for an output that is the input times (kh, kw). Leaves are those of ``SightTree`` with copy.

    KEEP gives the color of the input cell that the output cell reads.
    """

    feature_set: str
    view: str
    kh: int
    kw: int
    place: bool
    nodes: tuple[tuple[int, int, int, int], ...]

    @property
    def name(self) -> str:
        return f"worm_sight_{self.feature_set}_{self.view}_{self.kh}x{self.kw}"

    def apply(self, grid: np.ndarray) -> np.ndarray:
        grid = np.asarray(grid, dtype=np.int64)
        h, w = grid.shape
        features = scaled_features(grid, self.feature_set, self.view, self.kh, self.kw, self.place)
        return _run_tree(self.nodes, features, features[:, 0].copy()).reshape(h * self.kh, w * self.kw)

    def describe(self) -> str:
        """The tree as text, one node per line."""

        return _describe(self.nodes, scaled_feature_columns(self.feature_set, self.place)[0])


def fit_scaled_sight_tree(
    pairs, feature_set: str = "full", max_nodes: int = 4000, place: bool = True
) -> ScaledSightTree | None:
    """Fit a tree that gives every output cell of every pair, for outputs that are the input times a whole factor.

    Both views are fitted. The tree with fewer nodes is returned, ``zoom`` on a tie. None if the pairs have no
    shared whole ratio, or no view gives a tree of at most ``max_nodes`` nodes.
    """

    pairs = [(np.asarray(grid, dtype=np.int64), np.asarray(target, dtype=np.int64)) for grid, target in pairs]
    ratio = whole_ratio(pairs)
    if ratio is None:
        return None
    kh, kw = ratio
    color_columns = scaled_feature_columns(feature_set, place)[1]
    targets = [target.ravel() for _, target in pairs]
    best: ScaledSightTree | None = None
    for view in SCALE_VIEWS:
        blocks = [scaled_features(grid, feature_set, view, kh, kw, place) for grid, _ in pairs]
        limit = max_nodes if best is None else len(best.nodes) - 1
        nodes = _fit_nodes(blocks, targets, color_columns, True, limit)
        if nodes is not None:
            best = ScaledSightTree(feature_set=feature_set, view=view, kh=kh, kw=kw, place=place, nodes=nodes)
    return best


# --- outputs that combine the parts of the input, cell by cell ------------------------------------

MAX_PARTS = 12
FOLD_NAMES = ("colored_parts", "part_colors", "row2", "col2")


def shared_folds(pairs) -> list[tuple[int, int, int]]:
    """Every (kh, kw, gap) that cuts each input into kh x kw parts of its output's size.

    ``gap`` is the number of lines between two parts: 0, or 1 for a separator line. A fold
    has 2 to ``MAX_PARTS`` parts. The list is sorted. It is empty when the pairs share no fold.
    """

    found: set[tuple[int, int, int]] | None = None
    for grid, target in pairs:
        shape, out_shape = np.shape(grid), np.shape(target)
        if len(shape) != 2 or len(out_shape) != 2 or 0 in shape or 0 in out_shape:
            return []
        here: set[tuple[int, int, int]] = set()
        for gap in (0, 1):
            if (shape[0] + gap) % (out_shape[0] + gap) or (shape[1] + gap) % (out_shape[1] + gap):
                continue
            kh, kw = (shape[0] + gap) // (out_shape[0] + gap), (shape[1] + gap) // (out_shape[1] + gap)
            if 2 <= kh * kw <= MAX_PARTS:
                here.add((kh, kw, gap))
        found = here if found is None else found & here
        if not found:
            return []
    return sorted(found or ())


def fold_feature_columns(kh: int, kw: int) -> tuple[list[str], list[int]]:
    """The column names of a fold table, and the indices of the columns that hold a color."""

    parts = kh * kw
    return [f"part{k}" for k in range(parts)] + list(FOLD_NAMES), list(range(parts))


def fold_features(grid: np.ndarray, kh: int, kw: int, gap: int) -> tuple[np.ndarray, tuple[int, int]] | None:
    """Feature rows for every output cell, in row order, and the output shape. None if the grid does not fold.

    Columns: the color of the cell in every part (parts in row order), how many parts are colored
    there (not 0; at most 9), how many different colors they have, the parity of the row and of the column.
    """

    grid = np.asarray(grid, dtype=np.int64)
    h, w = grid.shape
    if (h + gap) % kh or (w + gap) % kw:
        return None
    oh, ow = (h + gap) // kh - gap, (w + gap) // kw - gap
    if oh <= 0 or ow <= 0:
        return None
    parts = [
        grid[i * (oh + gap) : i * (oh + gap) + oh, j * (ow + gap) : j * (ow + gap) + ow]
        for i in range(kh)
        for j in range(kw)
    ]
    stack = np.stack(parts, axis=2)
    colored = (stack != 0).sum(axis=2)
    colors = np.stack([(stack == color).any(axis=2) for color in range(1, 10)], axis=2).sum(axis=2)
    rows, cols = np.meshgrid(np.arange(oh), np.arange(ow), indexing="ij")
    columns = [np.minimum(colored, 9), colors, rows % 2, cols % 2]
    table = np.concatenate([stack.reshape(oh * ow, -1), np.stack([c.ravel() for c in columns], axis=1)], axis=1)
    return table, (oh, ow)


@dataclass(frozen=True)
class FoldSightTree:
    """A tree for an output that combines kh x kw parts of the input, cell by cell.

    A leaf paints a fixed color, keeps the color of the first part, or copies the color of one part.
    """

    kh: int
    kw: int
    gap: int
    nodes: tuple[tuple[int, int, int, int], ...]

    @property
    def name(self) -> str:
        return f"worm_sight_fold_{self.kh}x{self.kw}_gap{self.gap}"

    def apply(self, grid: np.ndarray) -> np.ndarray:
        grid = np.asarray(grid, dtype=np.int64)
        made = fold_features(grid, self.kh, self.kw, self.gap)
        if made is None:
            return grid  # the grid does not fold: there are no parts to combine
        features, shape = made
        return _run_tree(self.nodes, features, features[:, 0].copy()).reshape(shape)

    def describe(self) -> str:
        """The tree as text, one node per line."""

        return _describe(self.nodes, fold_feature_columns(self.kh, self.kw)[0])


def fit_fold_sight_tree(pairs, max_nodes: int = 4000) -> FoldSightTree | None:
    """Fit a tree that gives every output cell of every pair from the parts of the input.

    Every shared fold is fitted. The tree with the fewest nodes is returned, the first fold in sorted
    order on a tie. None if the pairs share no fold, or no fold gives a tree of at most ``max_nodes`` nodes.
    """

    pairs = [(np.asarray(grid, dtype=np.int64), np.asarray(target, dtype=np.int64)) for grid, target in pairs]
    targets = [target.ravel() for _, target in pairs]
    best: FoldSightTree | None = None
    for kh, kw, gap in shared_folds(pairs):
        tables = [fold_features(grid, kh, kw, gap) for grid, _ in pairs]
        if any(made is None or made[1] != target.shape for made, (_, target) in zip(tables, pairs)):
            continue
        limit = max_nodes if best is None else len(best.nodes) - 1
        nodes = _fit_nodes([made[0] for made in tables], targets, list(range(kh * kw)), True, limit)
        if nodes is not None:
            best = FoldSightTree(kh=kh, kw=kw, gap=gap, nodes=nodes)
    return best
