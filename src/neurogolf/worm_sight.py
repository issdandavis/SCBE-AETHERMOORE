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

A leaf of the tree is an action. With ``copy`` leaves the actions are: paint one
fixed color, keep the cell's own color, or copy a color feature (what the worm sees
along a heading, a mirror cell, the wall color, the most or least common color).
Without, a leaf is a fixed color.

The tree is for tasks whose output has the size of the input.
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

GROUPS = ("near", "sight", "between", "region", "mirror", "count", "rank")
FEATURE_SETS: dict[str, tuple[str, ...]] = {
    "near": ("near",),
    "sight": ("near", "sight"),
    "full": GROUPS,
}
EIGHT = np.ones((3, 3), dtype=np.int64)
MAX_HOLES = 80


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
    return names, colors


def cell_features(grid: np.ndarray, feature_set: str = "full") -> np.ndarray:
    """Feature rows for every cell of a grid, in row order. Shape (cells, features)."""

    grid = np.asarray(grid, dtype=np.int64)
    h, w = grid.shape
    bg = background(grid)
    is_bg = grid == bg
    groups = FEATURE_SETS[feature_set]
    reach = max(h, w)
    padded = np.full((h + 2 * reach, w + 2 * reach), OFF, dtype=np.int64)
    padded[reach : reach + h, reach : reach + w] = grid
    columns: list[np.ndarray] = []
    sees: list[np.ndarray] = []

    if "near" in groups:
        columns.append(grid)
        columns += [_shifted(padded, reach, h, w, dr, dc) for dr, dc in HEADINGS]
    if "sight" in groups or "between" in groups:
        far = []
        for dr, dc in HEADINGS:
            seen = np.full((h, w), OFF, dtype=np.int64)
            distance = np.zeros((h, w), dtype=np.int64)
            for step in range(1, reach + 1):
                ahead = _shifted(padded, reach, h, w, dr * step, dc * step)
                found = (seen == OFF) & (ahead != OFF) & (ahead != bg)
                if found.any():
                    seen = np.where(found, ahead, seen)
                    distance = np.where(found, min(step, 3), distance)
            sees.append(seen)
            far.append(distance)
        if "sight" in groups:
            rows, cols = np.indices((h, w))
            edge = ((rows == 0) | (rows == h - 1) | (cols == 0) | (cols == w - 1)).astype(np.int64)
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
        features = cell_features(grid, self.feature_set)
        own = grid.ravel()
        out = own.copy()
        stack = [(0, np.arange(len(features)))]
        while stack:
            index, cells = stack.pop()
            feature, value, yes, no = self.nodes[index]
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
        return out.reshape(grid.shape)

    def describe(self) -> str:
        """The tree as text, one node per line."""

        names, _ = feature_columns(self.feature_set)
        lines: list[str] = []
        stack = [(0, 0)]
        while stack:
            index, depth = stack.pop()
            feature, value, yes, no = self.nodes[index]
            if feature < 0:
                action = (
                    f"paint {value}" if value < KEEP else "keep" if value == KEEP else f"copy {names[value - COPY]}"
                )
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
    rows = np.concatenate([np.concatenate(blocks), np.concatenate(targets)[:, None]], axis=1)
    rows, weights = np.unique(rows, axis=0, return_counts=True)
    features, labels = rows[:, :-1], rows[:, -1]
    if len(np.unique(features, axis=0)) != len(features):
        return None  # the same features with two different colors
    weights = weights.astype(np.float64)

    _, color_columns = feature_columns(feature_set)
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
    return SightTree(feature_set=feature_set, copy=copy, nodes=tuple(nodes))
