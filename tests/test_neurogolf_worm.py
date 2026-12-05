"""Worm moves and the worm-sight tree: what they paint, what they refuse, and how the solver uses them."""

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf import worm_moves as worms  # noqa: E402
from neurogolf import worm_sight as sight  # noqa: E402
from neurogolf import worm_stamp as stamps  # noqa: E402
from neurogolf.arc_io import ARCExample, ARCTask  # noqa: E402
from neurogolf.solver import execute_program, synthesize_program  # noqa: E402


def _grid(rows) -> np.ndarray:
    return np.asarray(rows, dtype=np.int64)


def _task(pairs) -> ARCTask:
    return ARCTask(
        task_id="worm",
        train=tuple(ARCExample(input=grid, output=target) for grid, target in pairs),
        test_inputs=(),
        source_path=Path("worm.json"),
    )


# --- headings and the count of shapes ------------------------------------------------------------


def test_the_eight_headings_come_from_cosine_and_sine() -> None:
    assert dict(zip(worms.HEADING_NAMES, worms.HEADINGS)) == {
        "E": (0, 1),
        "NE": (-1, 1),
        "N": (-1, 0),
        "NW": (-1, -1),
        "W": (0, -1),
        "SW": (1, -1),
        "S": (1, 0),
        "SE": (1, 1),
    }


def test_a_two_armed_worm_turns_four_ways_and_only_four_shapes_are_the_flat_bar() -> None:
    two_armed = [headings for _, headings in worms.worm_shapes() if len(headings) == 2]
    by_turn: dict[int, int] = {}
    for headings in two_armed:
        by_turn[worms.turn_degrees(headings)] = by_turn.get(worms.turn_degrees(headings), 0) + 1

    assert len(two_armed) == 28
    assert by_turn == {45: 8, 90: 8, 135: 8, 180: 4}
    assert sum(worms.is_bar(headings) for headings in two_armed) == 4
    assert len(worms.worm_shapes()) == 39
    assert len(worms.WORM_MOVES) == 164 == len(worms.WORM_BY_NAME)


# --- what a worm paints ---------------------------------------------------------------------------


def test_a_bar_stops_at_a_cell_or_passes_it() -> None:
    grid = np.zeros((3, 7), dtype=np.int64)
    grid[1, 3], grid[1, 5] = 4, 2

    stop = worms.WORM_BY_NAME["worm_E.W_all_stop"].apply(grid)
    through = worms.WORM_BY_NAME["worm_E.W_all_through"].apply(grid)

    assert stop[1].tolist() == [4, 4, 4, 4, 2, 2, 2]  # 4 grows west and east up to the 2; 2 grows both ways
    assert through[1].tolist() == [2, 2, 2, 4, 2, 2, 2]  # the later seed in row order wins where lines cross
    assert not stop[0].any() and not stop[2].any()


def test_a_worm_never_changes_a_cell_that_is_not_background_or_the_grid_size() -> None:
    rng = np.random.default_rng(3)
    for _ in range(20):
        grid = rng.integers(0, 4, size=tuple(rng.integers(3, 9, size=2))) * (rng.random() < 0.9)
        grid = np.asarray(grid, dtype=np.int64).reshape(-1, grid.shape[-1]) if grid.ndim == 2 else np.zeros((3, 3), int)
        kept = grid != worms.background(grid)
        for move in worms.WORM_MOVES[::7]:
            out = move.apply(grid)
            assert out.shape == grid.shape
            assert np.array_equal(out[kept], grid[kept])


def test_lone_seeds_leave_out_a_cell_with_a_neighbour() -> None:
    grid = np.zeros((5, 5), dtype=np.int64)
    grid[0, 0] = 3  # lone
    grid[3, 2] = grid[3, 3] = 5  # a pair: not lone

    out = worms.WORM_BY_NAME["worm_S_lone_stop"].apply(grid)

    assert out[:, 0].tolist() == [3, 3, 3, 3, 3]
    assert out[4, 2] == 0 and out[4, 3] == 0


def test_a_diagonal_ray_bounces_off_the_wall() -> None:
    grid = np.zeros((3, 6), dtype=np.int64)
    grid[2, 0] = 7

    out = worms.WORM_BY_NAME["worm_NE_all_bounce"].apply(grid)
    one_way = worms.WORM_BY_NAME["worm_NE_all_stop"].apply(grid)

    # Without the bounce the line ends at the top wall.
    assert one_way.tolist() == [
        [0, 0, 7, 0, 0, 0],
        [0, 7, 0, 0, 0, 0],
        [7, 0, 0, 0, 0, 0],
    ]
    # With it the line turns at every wall it meets and goes on: up, down, up, then back from the right wall.
    assert out.tolist() == [
        [7, 0, 7, 0, 7, 0],
        [0, 7, 0, 7, 0, 7],
        [7, 0, 7, 0, 7, 0],
    ]


def test_a_grid_with_too_many_seeds_is_returned_unchanged() -> None:
    grid = np.zeros((30, 30), dtype=np.int64)
    grid[::2, ::3] = 1  # 150 seeds

    assert np.array_equal(worms.WORM_BY_NAME["worm_star_all_stop"].apply(grid), grid)


# --- the path search ------------------------------------------------------------------------------


def test_paint_can_reach_refuses_a_target_that_changes_a_kept_cell_or_the_size() -> None:
    grid = _grid([[0, 0, 0], [0, 5, 0], [0, 0, 0]])

    assert worms.paint_can_reach([grid], [_grid([[0, 5, 0], [0, 5, 0], [0, 5, 0]])])
    assert not worms.paint_can_reach([grid], [_grid([[0, 0, 0], [0, 6, 0], [0, 0, 0]])])
    assert not worms.paint_can_reach([grid], [np.zeros((2, 3), dtype=np.int64)])


def _seeded(rng, shape=(8, 8), seeds=2) -> np.ndarray:
    grid = np.zeros(shape, dtype=np.int64)
    cells = rng.choice(shape[0] * shape[1], size=seeds, replace=False)
    for cell in cells:
        grid[cell // shape[1], cell % shape[1]] = rng.integers(1, 10)
    return grid


def test_the_search_finds_a_bent_worm_and_the_program_holds_on_grids_it_has_not_read() -> None:
    rng = np.random.default_rng(11)
    bent = worms.WORM_BY_NAME["worm_NE.SE_all_stop"]  # a 90 degree turn
    train = [_seeded(rng) for _ in range(3)]

    solution = synthesize_program(_task([(grid, bent.apply(grid)) for grid in train]))

    assert solution.family == "worm_moves"
    for _ in range(25):
        grid = _seeded(rng, shape=tuple(rng.integers(5, 12, size=2)), seeds=3)
        assert np.array_equal(execute_program(grid, solution.program), bent.apply(grid))


def test_the_search_finds_a_two_move_path() -> None:
    # A bar across the seed's row, then every cell of the bar grows north: a filled block. No one move makes it.
    first, second = worms.WORM_BY_NAME["worm_E.W_all_stop"], worms.WORM_BY_NAME["worm_N_all_stop"]
    train = []
    for row, column, color in ((5, 2, 3), (4, 1, 6), (6, 5, 2)):
        grid = np.zeros((8, 8), dtype=np.int64)
        grid[row, column] = color
        train.append(grid)
    targets = [second.apply(first.apply(grid)) for grid in train]
    assert all(int((target != 0).sum()) == 8 * (row + 1) for target, row in zip(targets, (5, 4, 6)))

    path = worms.worm_path_fitting(train, targets)

    assert path is not None and len(path) == 2
    for grid, target in zip(train, targets):
        assert np.array_equal(path[1].apply(path[0].apply(grid)), target)


def test_the_search_refuses_an_identity_and_a_rule_no_worm_makes() -> None:
    rng = np.random.default_rng(9)
    train = [_seeded(rng) for _ in range(3)]

    assert worms.worm_path_fitting(train, train) is None
    assert worms.worm_path_fitting(train, [np.where(grid > 0, 0, 3) for grid in train]) is None
    # One wrong cell in one output: no path may fit.
    targets = [worms.WORM_BY_NAME["worm_plus_all_stop"].apply(grid) for grid in train]
    spoiled = targets[0].copy()
    r, c = np.argwhere(spoiled == 0)[0]
    spoiled[r, c] = 9
    assert worms.worm_path_fitting(train, [spoiled] + targets[1:]) is None


# --- worm sight -----------------------------------------------------------------------------------


def test_every_feature_value_is_between_0_and_10_and_the_columns_are_named() -> None:
    rng = np.random.default_rng(1)
    for feature_set in sight.FEATURE_SETS:
        names, colors = sight.feature_columns(feature_set)
        for shape in ((1, 1), (1, 6), (5, 5), (7, 4)):
            features = sight.cell_features(rng.integers(0, 5, size=shape), feature_set)
            assert features.shape == (shape[0] * shape[1], len(names))
            assert features.min() >= 0 and features.max() <= 10
        assert colors[0] == 0 and names[0] == "own"


def _between(rng) -> tuple[np.ndarray, np.ndarray]:
    """A background cell between two cells of one color on its row takes that color. The color differs per row."""
    h, w = rng.integers(6, 12, size=2)
    grid = np.zeros((h, w), dtype=np.int64)
    for r in rng.choice(h, size=3, replace=False):
        a, b = sorted(rng.choice(w, size=2, replace=False))
        if b - a >= 2:
            grid[r, a] = grid[r, b] = rng.integers(1, 10)
    target = grid.copy()
    for r in range(h):
        cols = np.nonzero(grid[r])[0]
        if len(cols) == 2:
            target[r, cols[0] + 1 : cols[1]] = grid[r, cols[0]]
    return grid, target


def test_a_copy_leaf_learns_a_rule_for_colors_it_has_not_seen() -> None:
    rng = np.random.default_rng(0)
    fit = [_between(rng) for _ in range(4)]
    held_out = [_between(rng) for _ in range(100)]

    with_copy = sight.fit_sight_tree(fit, "full", copy=True)
    fixed_colors = sight.fit_sight_tree(fit, "full", copy=False)
    near_only = sight.fit_sight_tree(fit, "near", copy=True)

    assert with_copy is not None and len(with_copy.nodes) <= 5
    assert all(np.array_equal(with_copy.apply(grid), target) for grid, target in held_out)
    # The controls: fixed-color leaves fit train and miss held-out grids; 3x3 features cannot fit at all.
    assert fixed_colors is not None
    assert all(np.array_equal(fixed_colors.apply(grid), target) for grid, target in fit)
    assert not all(np.array_equal(fixed_colors.apply(grid), target) for grid, target in held_out)
    assert near_only is None


def test_a_tree_always_reproduces_its_fit_pairs_or_refuses() -> None:
    rng = np.random.default_rng(4)
    for _ in range(10):
        pairs = [(rng.integers(0, 3, size=(5, 5)), rng.integers(0, 3, size=(5, 5))) for _ in range(2)]
        tree = sight.fit_sight_tree(pairs, "full", copy=True)
        if tree is not None:
            assert all(np.array_equal(tree.apply(grid), target) for grid, target in pairs)


def test_a_tree_refuses_a_size_change_and_two_colors_for_one_cell() -> None:
    grid = _grid([[1, 0], [0, 1]])

    assert sight.fit_sight_tree([(grid, np.zeros((3, 3), dtype=np.int64))]) is None
    # The same grid with two different outputs: the same features need two colors.
    assert sight.fit_sight_tree([(grid, _grid([[1, 2], [2, 1]])), (grid, _grid([[1, 3], [3, 1]]))]) is None
    assert sight.fit_sight_tree([]) is None


def test_the_solver_returns_a_sight_program_that_runs_from_its_steps_alone() -> None:
    rng = np.random.default_rng(2)
    train = [_between(rng) for _ in range(4)]

    solution = synthesize_program(_task(train))

    assert solution.family == "worm_sight"
    step = solution.program.steps[0]
    assert step.op == "worm_sight_tree" and isinstance(step.args["nodes"], list)
    for _ in range(50):
        grid, target = _between(rng)
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_the_solver_does_not_return_a_sight_tree_above_the_node_cap() -> None:
    from neurogolf.solver import SIGHT_MAX_NODES

    rng = np.random.default_rng(8)
    # Random outputs: only a large tree can fit them.
    pairs = [(rng.integers(0, 4, size=(6, 6)), rng.integers(0, 4, size=(6, 6))) for _ in range(2)]
    unlimited = sight.fit_sight_tree(pairs, "full", copy=True)
    assert unlimited is not None and len(unlimited.nodes) > SIGHT_MAX_NODES
    assert sight.fit_sight_tree(pairs, "full", copy=True, max_nodes=SIGHT_MAX_NODES) is None

    try:
        family = synthesize_program(_task(pairs)).family
    except ValueError:
        family = None
    assert family is None or "worm_sight" not in family


def _hollow_box(rng) -> tuple[np.ndarray, np.ndarray]:
    """One hollow box somewhere on the grid. The output is the box alone, with its inside painted 4."""
    h, w = rng.integers(9, 14, size=2)
    box_h, box_w = rng.integers(3, 6, size=2)
    top, left = rng.integers(0, h - box_h + 1), rng.integers(0, w - box_w + 1)
    grid = np.zeros((h, w), dtype=np.int64)
    grid[top : top + box_h, left : left + box_w] = rng.integers(1, 4)
    grid[top + 1 : top + box_h - 1, left + 1 : left + box_w - 1] = 0
    target = grid[top : top + box_h, left : left + box_w].copy()
    target[1:-1, 1:-1] = 4
    return grid, target


def test_a_move_then_a_sight_tree_solves_a_task_that_changes_the_grid_size() -> None:
    rng = np.random.default_rng(12)
    train = [_hollow_box(rng) for _ in range(4)]

    solution = synthesize_program(_task(train))

    assert solution.family == "crop+worm_sight"
    assert [step.op for step in solution.program.steps][-1] == "worm_sight_tree"
    for _ in range(50):
        grid, target = _hollow_box(rng)
        assert np.array_equal(execute_program(grid, solution.program), target)


# --- the wide and the all feature sets ------------------------------------------------------------


def _held_out_right(tree, pairs) -> bool:
    return all(np.array_equal(tree.apply(grid), target) for grid, target in pairs)


def _column(grid: np.ndarray, name: str) -> list[list[int]]:
    names, _ = sight.feature_columns("all")
    return sight.cell_features(grid, "all")[:, names.index(name)].reshape(grid.shape).tolist()


def test_the_new_columns_hold_what_their_names_say() -> None:
    grid = _grid(
        [
            [0, 0, 0, 0, 0, 0, 0],
            [1, 0, 0, 0, 0, 0, 2],
            [0, 0, 0, 0, 0, 0, 0],
            [0, 3, 3, 0, 0, 0, 0],
            [0, 3, 0, 0, 0, 0, 0],
        ]
    )

    # Row 1 holds a 1 at the left end and a 2 at the right end. 1 = the E one is nearer, 2 = the W one, 3 = a tie.
    assert _column(grid, "nearer_EW")[1] == [1, 2, 2, 3, 1, 1, 2]
    # Column 2 of row 1 sees the 1 two cells W and a 3 two cells S: two nearest colors, so none.
    assert _column(grid, "nearest4")[1] == [2, 1, 10, 10, 2, 2, 1]
    assert [row[0] for row in _column(grid, "row_color")] == [10, 10, 10, 3, 3]  # row 1 has two colors
    assert _column(grid, "col_color")[0] == [1, 3, 3, 10, 10, 10, 2]
    # The 3-object fills a 2x2 box but for one background cell, which is in the box and on its corner.
    assert _column(grid, "box_h")[3] == [0, 2, 2, 0, 0, 0, 0]
    assert _column(grid, "in_box")[4] == [0, 1, 1, 0, 0, 0, 0]
    assert _column(grid, "box_color")[4] == [10, 3, 3, 10, 10, 10, 10]
    assert _column(grid, "box_corner")[4] == [0, 1, 1, 0, 0, 0, 0]
    assert _column(grid, "two0")[1] == [0, 0, 0, 0, 2, 10, 10]  # two cells to the E; 10 = off the grid
    assert _column(grid, "three4")[1] == [10, 10, 10, 1, 0, 0, 0]  # three cells to the W
    assert _column(grid, "run_EW")[3] == [1, 2, 2, 4, 4, 4, 4]
    assert _column(grid, "sum3")[0] == [0, 1, 2, 0, 1, 2, 0]


def test_the_period_columns_continue_a_repeating_pattern() -> None:
    grid = np.zeros((6, 6), dtype=np.int64)
    grid[0, :3] = [2, 8, 3]
    grid[1, :2] = [8, 3]
    grid[2, 0] = 3
    rows, cols = np.indices((6, 6))

    assert _column(grid, "period_diag") == np.array([2, 8, 3])[(rows + cols) % 3].tolist()
    # By row the three colors of row 0 never fit one class, at any period up to 6: no color.
    assert set(sum(_column(grid, "period_row"), [])) == {10}
    # An empty grid has no pattern.
    assert set(sum(_column(np.zeros((4, 4), dtype=np.int64), "period_tile"), [])) == {10}
    # A 2x3 tile, given whole once.
    tiled = np.zeros((6, 6), dtype=np.int64)
    tiled[:2, :3] = [[1, 2, 3], [4, 5, 6]]
    assert _column(tiled, "period_tile") == np.tile(tiled[:2, :3], (3, 2)).tolist()


def _diagonal_pattern(rng) -> tuple[np.ndarray, np.ndarray]:
    """Three colors in the corner; the output repeats them along the diagonals over the whole grid."""
    size = int(rng.integers(6, 11))
    colors = rng.choice(np.arange(1, 10), size=3, replace=False)
    rows, cols = np.indices((size, size))
    target = colors[(rows + cols) % 3]
    grid = np.where(rows + cols <= 2, target, 0)
    return grid, target


def _box_corners(rng) -> tuple[np.ndarray, np.ndarray]:
    """A plus somewhere on the grid; the output also paints the 4 corners of its bounding box."""
    arm = int(rng.integers(4, 6))
    size = int(rng.integers(2 * arm + 2, 2 * arm + 6))
    r, c = rng.integers(arm, size - arm, size=2)
    color = int(rng.integers(1, 10))
    grid = np.zeros((size, size), dtype=np.int64)
    grid[r, c - arm : c + arm + 1] = color
    grid[r - arm : r + arm + 1, c] = color
    target = grid.copy()
    for dr in (-arm, arm):
        for dc in (-arm, arm):
            target[r + dr, c + dc] = color
    return grid, target


def _two_to_the_right(rng) -> tuple[np.ndarray, np.ndarray]:
    """Every colored cell is also copied onto the cell two columns to its right."""
    h, w = rng.integers(6, 10, size=2)
    grid = np.where(rng.random((h, w)) < 0.3, rng.integers(1, 10, size=(h, w)), 0)
    target = grid.copy()
    target[:, 2:] = np.where(grid[:, :-2] != 0, grid[:, :-2], grid[:, 2:])
    return grid, target


def _one_color_rows(rng) -> tuple[np.ndarray, np.ndarray]:
    """A row whose cells have one color is painted whole. A row with two colors stays."""
    h, w = rng.integers(7, 11, size=2)
    grid = np.zeros((h, w), dtype=np.int64)
    target = grid.copy()
    for r in range(h):
        kind = rng.integers(0, 3)
        if kind == 1:
            color = int(rng.integers(1, 10))
            grid[r, rng.choice(w, size=int(rng.integers(1, 3)), replace=False)] = color
            target[r] = color
        elif kind == 2:
            a, b = rng.choice(w, size=2, replace=False)
            grid[r, a], grid[r, b] = rng.choice(np.arange(1, 10), size=2, replace=False)
            target[r] = grid[r]
    return grid, target


@pytest.mark.parametrize(
    ("make", "seed", "pairs", "max_nodes"),
    [
        (_diagonal_pattern, 21, 4, 3),
        (_box_corners, 22, 4, 5),
        # With 4 pairs the tree learns the copy for the colors it has seen only. With 12 it learns the rule.
        (_two_to_the_right, 23, 12, 9),
        (_one_color_rows, 24, 4, 5),
    ],
)
def test_the_wide_set_learns_rules_the_full_set_cannot(make, seed: int, pairs: int, max_nodes: int) -> None:
    rng = np.random.default_rng(seed)
    fit = [make(rng) for _ in range(pairs)]
    held_out = [make(rng) for _ in range(60)]

    wide = sight.fit_sight_tree(fit, "wide", copy=True, max_nodes=25)
    full = sight.fit_sight_tree(fit, "full", copy=True, max_nodes=25)

    assert wide is not None and len(wide.nodes) <= max_nodes
    assert _held_out_right(wide, held_out)
    # The control: the same fit without the four new groups gives no tree, or a tree that is wrong.
    assert full is None or not _held_out_right(full, held_out)


def _nearer_seed(rng) -> tuple[np.ndarray, np.ndarray]:
    """Two seeds far apart on one row. Each cell between them takes the color of the seed nearer to it."""
    h, w = int(rng.integers(3, 6)), int(rng.integers(16, 21))
    gap = 2 * int(rng.integers(5, 7))  # an even count of cells between the seeds: no cell is equally far
    left = int(rng.integers(0, w - gap - 1))
    row = int(rng.integers(0, h))
    a, b = rng.choice(np.arange(1, 10), size=2, replace=False)
    grid = np.zeros((h, w), dtype=np.int64)
    grid[row, left], grid[row, left + gap + 1] = a, b
    target = grid.copy()
    target[row, left + 1 : left + 1 + gap // 2] = a
    target[row, left + 1 + gap // 2 : left + gap + 1] = b
    return grid, target


def _fits(make, seed: int, count: int):
    rng = np.random.default_rng(seed)
    return [make(rng) for _ in range(count)], [make(rng) for _ in range(60)]


def test_the_solver_keeps_a_small_tree_of_the_full_set() -> None:
    from neurogolf.solver import SMALL_SIGHT_MAX_NODES, choose_sight_tree

    fit, held_out = _fits(_between, 2, 4)
    tree = choose_sight_tree(fit)
    assert tree is not None and tree.feature_set == "full" and _held_out_right(tree, held_out)

    # Also when the wide set has a smaller tree: a small full tree is not replaced.
    fit, _ = _fits(_one_color_rows, 49, 2)
    full = sight.fit_sight_tree(fit, "full", copy=True, max_nodes=25)
    wide = sight.fit_sight_tree(fit, "wide", copy=True, max_nodes=25)
    assert full is not None and wide is not None
    assert len(wide.nodes) < len(full.nodes) <= SMALL_SIGHT_MAX_NODES
    assert choose_sight_tree(fit) == full


def test_the_solver_replaces_a_large_full_tree_by_a_smaller_wide_tree() -> None:
    from neurogolf.solver import SMALL_SIGHT_MAX_NODES, choose_sight_tree

    fit, held_out = _fits(_one_color_rows, 40, 2)
    full = sight.fit_sight_tree(fit, "full", copy=True, max_nodes=25)
    assert full is not None and len(full.nodes) > SMALL_SIGHT_MAX_NODES
    assert not _held_out_right(full, held_out)  # the control: the tree that is replaced is wrong

    tree = choose_sight_tree(fit)
    assert tree is not None and tree.feature_set == "wide" and len(tree.nodes) < len(full.nodes)
    assert _held_out_right(tree, held_out)

    solution = synthesize_program(_task(fit))
    assert solution.family == "worm_sight" and solution.program.steps[0].args["feature_set"] == "wide"
    for grid, target in held_out:
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_without_a_full_tree_the_solver_takes_a_wide_tree_then_an_all_tree() -> None:
    from neurogolf.solver import SIGHT_MAX_NODES, SMALL_SIGHT_MAX_NODES, choose_sight_tree

    # The wide set has a tree where the full set has none.
    fit, held_out = _fits(_diagonal_pattern, 21, 4)
    assert sight.fit_sight_tree(fit, "full", copy=True, max_nodes=SIGHT_MAX_NODES) is None
    tree = choose_sight_tree(fit)
    assert tree is not None and tree.feature_set == "wide" and _held_out_right(tree, held_out)

    # Far from both seeds the wide set cannot tell which one is nearer: only the all set has a tree.
    fit, held_out = _fits(_nearer_seed, 31, 4)
    assert sight.fit_sight_tree(fit, "wide", copy=True, max_nodes=SIGHT_MAX_NODES) is None
    solution = synthesize_program(_task(fit))
    assert solution.family == "worm_sight"
    step = solution.program.steps[0]
    assert step.args["feature_set"] == "all" and len(step.args["nodes"]) <= SMALL_SIGHT_MAX_NODES
    for grid, target in held_out:
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_a_tree_beyond_the_full_set_has_to_be_small() -> None:
    from neurogolf.solver import SIGHT_MAX_NODES, SMALL_SIGHT_MAX_NODES, choose_sight_tree

    # Three pairs are too few here: the wide set fits them with a large tree that is wrong on other pairs.
    fit, held_out = _fits(_two_to_the_right, 41, 3)
    assert sight.fit_sight_tree(fit, "full", copy=True, max_nodes=SIGHT_MAX_NODES) is None
    wide = sight.fit_sight_tree(fit, "wide", copy=True, max_nodes=SIGHT_MAX_NODES)
    assert wide is not None and len(wide.nodes) > SMALL_SIGHT_MAX_NODES
    assert not _held_out_right(wide, held_out)
    assert choose_sight_tree(fit) is None

    # Random outputs: only a large tree can fit them, with any feature set.
    rng = np.random.default_rng(8)
    pairs = [(rng.integers(0, 4, size=(6, 6)), rng.integers(0, 4, size=(6, 6))) for _ in range(2)]
    assert sight.fit_sight_tree(pairs, "all", copy=True) is not None
    assert choose_sight_tree(pairs) is None
    assert SMALL_SIGHT_MAX_NODES < SIGHT_MAX_NODES


@pytest.mark.parametrize("feature_set", sorted(sight.FEATURE_SETS))
def test_describe_names_every_node(feature_set: str) -> None:
    rng = np.random.default_rng(6)
    grid = rng.integers(0, 3, size=(6, 6))
    tree = sight.fit_sight_tree([(grid, np.where(grid == 1, 2, grid))], feature_set, copy=True)

    assert tree is not None
    assert len(tree.describe().splitlines()) == len(tree.nodes)


# --- outputs that are the input times a whole factor ----------------------------------------------


def _mirror_beside(rng) -> tuple[np.ndarray, np.ndarray]:
    """The input, and its left-right mirror image to the right of it."""
    grid = rng.integers(0, 4, size=(int(rng.integers(3, 6)), int(rng.integers(3, 6))))
    return grid, np.concatenate([grid, grid[:, ::-1]], axis=1)


def _top_row_blocks(rng) -> tuple[np.ndarray, np.ndarray]:
    """Every cell becomes a block 2 high and 3 wide. Only the top row of the block has the cell's color."""
    grid = rng.integers(0, 5, size=(int(rng.integers(2, 5)), int(rng.integers(2, 5))))
    target = np.zeros((grid.shape[0] * 2, grid.shape[1] * 3), dtype=np.int64)
    target[0::2, :] = np.repeat(grid, 3, axis=1)
    return grid, target


def _copies_of_itself(rng) -> tuple[np.ndarray, np.ndarray]:
    """A 3x3 grid of one color. A colored cell becomes a copy of the whole grid, any other cell an empty block."""
    color = int(rng.integers(1, 10))
    mask = rng.random((3, 3)) < 0.5
    mask[int(rng.integers(0, 3)), int(rng.integers(0, 3))] = True
    grid = mask * color
    return grid, np.kron(mask, grid)


def test_whole_ratio_is_the_shared_factor_or_nothing() -> None:
    rng = np.random.default_rng(1)
    blocks = [_top_row_blocks(rng) for _ in range(3)]
    beside = [_mirror_beside(rng) for _ in range(3)]
    grid = rng.integers(0, 3, size=(3, 3))

    assert sight.whole_ratio(blocks) == (2, 3)
    assert sight.whole_ratio(beside) == (1, 2)
    assert sight.whole_ratio(blocks + beside) is None  # two ratios
    assert sight.whole_ratio([(grid, grid)]) is None  # the same size is for SightTree
    assert sight.whole_ratio([(grid, np.zeros((4, 4), dtype=np.int64))]) is None  # 3 does not divide 4
    assert sight.whole_ratio([(np.zeros((6, 6), dtype=np.int64), grid)]) is None  # smaller, not larger


def test_the_place_columns_say_where_an_output_cell_is() -> None:
    grid = _grid([[1, 2], [3, 0]])
    names, colors = sight.scaled_feature_columns("near")
    at = {name: names.index(name) for name in sight.PLACE_NAMES}

    zoom = sight.scaled_features(grid, "near", "zoom", 2, 3).reshape(4, 6, len(names))
    assert zoom[:, :, 0].tolist() == np.repeat(np.repeat(grid, 2, axis=0), 3, axis=1).tolist()  # the cell it reads
    assert zoom[:, :, at["place_row"]].tolist() == [[0] * 6, [1] * 6, [0] * 6, [1] * 6]
    assert zoom[:, :, at["place_col"]].tolist() == [[0, 1, 2, 0, 1, 2]] * 4
    assert zoom[:, :, at["place_col_odd"]].tolist() == [[0, 1, 0, 0, 1, 0]] * 4
    # pointed is the input cell at the place. Column 2 is outside a grid 2 wide.
    assert zoom[:, :, at["pointed"]].tolist() == [[1, 2, 10, 1, 2, 10], [3, 0, 10, 3, 0, 10]] * 2

    tile = sight.scaled_features(grid, "near", "tile", 2, 3).reshape(4, 6, len(names))
    assert tile[:, :, 0].tolist() == np.tile(grid, (2, 3)).tolist()
    assert tile[:, :, at["place_row"]].tolist() == [[0] * 6, [0] * 6, [1] * 6, [1] * 6]
    assert tile[:, :, at["place_col"]].tolist() == [[0, 0, 1, 1, 2, 2]] * 4
    assert tile[:, :, at["pointed"]].tolist() == [[1, 1, 2, 2, 10, 10]] * 2 + [[3, 3, 0, 0, 10, 10]] * 2

    assert at["pointed"] in colors and at["place_row"] not in colors
    assert sight.scaled_features(grid, "near", "zoom", 2, 3, place=False).shape == (24, len(names) - 5)
    with pytest.raises(ValueError):
        sight.scaled_features(grid, "near", "shear", 2, 3)


@pytest.mark.parametrize(
    ("make", "seed", "view"),
    [(_mirror_beside, 51, "tile"), (_top_row_blocks, 52, "zoom"), (_copies_of_itself, 53, "zoom")],
)
def test_a_scaled_tree_learns_a_rule_for_a_larger_output(make, seed: int, view: str) -> None:
    fit, held_out = _fits(make, seed, 4)

    tree = sight.fit_scaled_sight_tree(fit, "full", max_nodes=11)

    assert tree is not None and tree.view == view
    assert _held_out_right(tree, held_out)
    assert len(tree.describe().splitlines()) == len(tree.nodes)
    # The control: without the place columns two output cells that read one input cell look the same.
    control = sight.fit_scaled_sight_tree(fit, "full", max_nodes=25, place=False)
    assert control is None or not _held_out_right(control, held_out)
    # A tree for one rule is wrong on another rule: the grading can fail.
    other, _ = _fits(_top_row_blocks if make is not _top_row_blocks else _mirror_beside, seed, 4)
    assert not _held_out_right(tree, other)


def test_a_scaled_tree_refuses_what_it_is_not_for() -> None:
    rng = np.random.default_rng(54)
    grid = rng.integers(0, 3, size=(4, 4))

    assert sight.fit_scaled_sight_tree([(grid, np.where(grid == 1, 2, grid))]) is None  # the same size
    assert sight.fit_scaled_sight_tree([_top_row_blocks(rng), _mirror_beside(rng)]) is None  # two ratios
    # The same input with two outputs: no tree can give both.
    assert sight.fit_scaled_sight_tree([(grid, np.zeros((8, 8), dtype=np.int64)), (grid, np.ones((8, 8)))]) is None


def test_the_solver_returns_a_scaled_tree_and_runs_it() -> None:
    fit, held_out = _fits(_top_row_blocks, 52, 4)

    solution = synthesize_program(_task(fit))

    assert solution.family == "worm_sight_scaled"
    step = solution.program.steps[0]
    assert step.op == "worm_sight_scaled" and (step.args["view"], step.args["kh"], step.args["kw"]) == ("zoom", 2, 3)
    for grid, target in held_out:
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_the_solver_does_not_return_a_large_scaled_tree() -> None:
    from neurogolf.solver import SMALL_SIGHT_MAX_NODES, _solve_bespoke_worm_sight_scaled

    rng = np.random.default_rng(55)
    # Random outputs: only a large tree can fit them.
    pairs = [(rng.integers(0, 4, size=(4, 4)), rng.integers(0, 4, size=(8, 8))) for _ in range(2)]
    tree = sight.fit_scaled_sight_tree(pairs, "full")
    assert tree is not None and len(tree.nodes) > SMALL_SIGHT_MAX_NODES
    assert _solve_bespoke_worm_sight_scaled(_task(pairs)) is None


# --- outputs that combine the parts of the input, cell by cell ------------------------------------


def _left_over_right(rng) -> tuple[np.ndarray, np.ndarray]:
    """Two parts side by side with a separator column. The left part lies on the right part."""
    h, w = int(rng.integers(3, 6)), int(rng.integers(3, 6))
    left = rng.integers(1, 5, size=(h, w)) * (rng.random((h, w)) < 0.4)
    right = rng.integers(5, 9, size=(h, w)) * (rng.random((h, w)) < 0.6)
    grid = np.concatenate([left, np.full((h, 1), 9), right], axis=1)
    return grid, np.where(left != 0, left, right)


def _two_of_three(rng) -> tuple[np.ndarray, np.ndarray]:
    """Three parts on top of each other, no separator. A cell is 5 where exactly two parts are colored."""
    h, w = int(rng.integers(3, 6)), int(rng.integers(3, 6))
    parts = [rng.integers(1, 4, size=(h, w)) * (rng.random((h, w)) < 0.5) for _ in range(3)]
    colored = sum((part != 0).astype(np.int64) for part in parts)
    return np.concatenate(parts, axis=0), np.where(colored == 2, 5, 0)


def test_shared_folds_lists_the_cuts_that_every_pair_allows() -> None:
    rng = np.random.default_rng(61)
    beside = [_left_over_right(rng) for _ in range(3)]
    stacked = [_two_of_three(rng) for _ in range(3)]
    grid = rng.integers(0, 3, size=(3, 3))
    one = np.zeros((1, 1), dtype=np.int64)

    assert sight.shared_folds(beside) == [(1, 2, 1)]
    assert sight.shared_folds(stacked) == [(3, 1, 0)]
    assert sight.shared_folds(beside + stacked) == []  # no fold fits both
    assert sight.shared_folds([(grid, grid)]) == []  # one part is not a fold
    # A 3x3 grid gives a 1x1 output two ways: 9 parts, or the 4 corners around a separator cross.
    assert sight.shared_folds([(grid, one)]) == [(2, 2, 1), (3, 3, 0)]
    assert sight.shared_folds([(np.zeros((20, 20), dtype=np.int64), one)]) == []  # more than 12 parts


def test_the_fold_columns_hold_what_their_names_say() -> None:
    grid = _grid([[1, 0, 9, 0, 0], [2, 3, 9, 2, 0]])
    names, colors = sight.fold_feature_columns(1, 2)
    table, shape = sight.fold_features(grid, 1, 2, 1)
    column = {name: table[:, names.index(name)].tolist() for name in names}

    assert shape == (2, 2) and colors == [0, 1]
    assert column["part0"] == [1, 0, 2, 3] and column["part1"] == [0, 0, 2, 0]
    assert column["colored_parts"] == [1, 0, 2, 1]
    assert column["part_colors"] == [1, 0, 1, 1]  # the cell with 2 and 2 has one color
    assert column["row2"] == [0, 0, 1, 1] and column["col2"] == [0, 1, 0, 1]
    assert sight.fold_features(grid, 1, 2, 0) is None  # 5 columns are not two parts without a separator
    assert sight.fold_features(grid, 3, 1, 0) is None


@pytest.mark.parametrize(
    ("make", "other", "seed"), [(_left_over_right, _two_of_three, 62), (_two_of_three, _left_over_right, 63)]
)
def test_a_fold_tree_learns_how_the_parts_combine(make, other, seed: int) -> None:
    fit, held_out = _fits(make, seed, 4)

    tree = sight.fit_fold_sight_tree(fit, max_nodes=11)

    assert tree is not None
    assert _held_out_right(tree, held_out)
    assert len(tree.describe().splitlines()) == len(tree.nodes)
    # A tree for one rule is wrong on another rule: the grading can fail.
    assert not _held_out_right(tree, _fits(other, seed, 4)[1])
    # A grid that does not fold comes back as it is: 4 is not 2 parts and a separator, and not 3 parts.
    odd = np.arange(16).reshape(4, 4) % 3
    assert sight.fold_features(odd, tree.kh, tree.kw, tree.gap) is None
    assert np.array_equal(tree.apply(odd), odd)


def test_a_fold_tree_refuses_what_it_is_not_for() -> None:
    rng = np.random.default_rng(64)
    grid = rng.integers(0, 3, size=(4, 4))
    wide = rng.integers(0, 3, size=(3, 6))

    assert sight.fit_fold_sight_tree([(grid, np.where(grid == 1, 2, grid))]) is None  # the same size
    assert sight.fit_fold_sight_tree([_left_over_right(rng), _two_of_three(rng)]) is None  # no shared fold
    # The same input with two outputs: no tree can give both.
    assert sight.fit_fold_sight_tree([(wide, np.zeros((3, 3), dtype=np.int64)), (wide, np.ones((3, 3)))]) is None


def test_the_solver_returns_a_fold_tree_and_runs_it() -> None:
    fit, held_out = _fits(_two_of_three, 63, 4)

    solution = synthesize_program(_task(fit))

    assert solution.family == "worm_sight_fold"
    step = solution.program.steps[0]
    assert step.op == "worm_sight_fold" and (step.args["kh"], step.args["kw"], step.args["gap"]) == (3, 1, 0)
    for grid, target in held_out:
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_the_solver_does_not_return_a_large_fold_tree() -> None:
    from neurogolf.solver import SMALL_SIGHT_MAX_NODES, _solve_bespoke_worm_sight_fold

    rng = np.random.default_rng(65)
    # Random outputs over 6 parts with many colors: only a large tree can fit them.
    pairs = [(rng.integers(0, 6, size=(6, 9)), rng.integers(0, 6, size=(3, 3))) for _ in range(3)]
    tree = sight.fit_fold_sight_tree(pairs)
    assert tree is not None and len(tree.nodes) > SMALL_SIGHT_MAX_NODES
    assert _solve_bespoke_worm_sight_fold(_task(pairs)) is None


# --- worm stamp: one learned stamp at every anchor --------------------------------------------------

KNIGHT = [(-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)]
PLUS = [(-2, 0), (0, -2), (0, 2), (2, 0)]
HALO = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0)]
BLOCK = [(dr, dc) for dr in range(-3, 4) for dc in range(-3, 4) if (dr, dc) != (0, 0)]


def _stamped(rng, offsets, color=None, size: int = 12, seeds: int = 3, apart: int = 4):
    """Seeds more than ``apart`` cells from each other; each paints the offsets in its own color, or in one color."""
    grid = np.zeros((size, size), dtype=np.int64)
    cells: list[tuple[int, int]] = []
    while len(cells) < seeds:
        r, c = (int(value) for value in rng.integers(0, size, size=2))
        if all(max(abs(r - pr), abs(c - pc)) > apart for pr, pc in cells):
            cells.append((r, c))
    for r, c in cells:
        grid[r, c] = rng.integers(1, 4)
    out = grid.copy()
    for r, c in sorted(cells):
        for dr, dc in offsets:
            rr, cc = r + dr, c + dc
            if 0 <= rr < size and 0 <= cc < size and grid[rr, cc] == 0:
                out[rr, cc] = grid[r, c] if color is None else color
    return grid, out


def _knight(rng):
    return _stamped(rng, KNIGHT)


def _plus(rng):
    return _stamped(rng, PLUS, color=7)


def test_an_anchor_rule_names_its_cells() -> None:
    grid = _grid(
        [
            [0, 0, 0, 0, 0, 0],
            [0, 3, 3, 0, 0, 5],
            [0, 3, 0, 0, 0, 0],
            [0, 0, 0, 0, 2, 0],
        ]
    )

    assert stamps.anchors(grid, 0, "any") == [(1, 1, 3), (1, 2, 3), (1, 5, 5), (2, 1, 3), (3, 4, 2)]
    assert stamps.anchors(grid, 0, "color3") == [(1, 1, 3), (1, 2, 3), (2, 1, 3)]
    assert stamps.anchors(grid, 0, "color0") == []  # the background is never an anchor
    assert stamps.anchors(grid, 0, "lone") == [(1, 5, 5), (3, 4, 2)]
    assert stamps.anchors(grid, 0, "obj_tl") == [(1, 1, 3), (1, 5, 5), (3, 4, 2)]
    assert stamps.anchors(grid, 0, "obj_br") == [(2, 2, 3), (1, 5, 5), (3, 4, 2)]  # a corner can be a background cell
    assert stamps.anchors(grid, 0, "obj_center") == [(1, 5, 5), (3, 4, 2)]  # a 2 x 2 box has no middle cell
    with pytest.raises(ValueError):
        stamps.anchors(grid, 0, "nowhere")


def test_a_stamp_is_learned_from_what_every_anchor_shows() -> None:
    fit, held_out = _fits(_knight, 71, 3)

    stamp = stamps.fit_worm_stamp(fit)

    assert stamp is not None and stamp.anchor == "any"
    assert sorted(stamp.offsets) == sorted((dr, dc, stamps.COPY) for dr, dc in KNIGHT)
    assert _held_out_right(stamp, held_out)
    assert stamp.describe().startswith("at any: ") and stamp.describe().count("=anchor") == 8
    # A stamp for one rule is wrong on another rule: the grading can fail.
    assert not _held_out_right(stamp, _fits(_plus, 71, 3)[1])
    # One fixed color is learned as that color.
    fixed = stamps.fit_worm_stamp(_fits(_plus, 72, 3)[0])
    assert fixed is not None and sorted(fixed.offsets) == sorted((dr, dc, 7) for dr, dc in PLUS)


def test_a_stamp_keeps_only_what_two_anchors_could_show() -> None:
    grid = np.zeros((5, 9), dtype=np.int64)
    grid[2, 1] = grid[2, 7] = 3
    out = grid.copy()
    out[2, 2] = out[2, 8] = 3  # one step east of each anchor
    out[0, 4] = 3  # one more cell: each anchor is the only one that could show its offset to it

    assert stamps.learn_stamp([(grid, out)], "any") == ((0, 1, stamps.COPY),)
    assert stamps.fit_worm_stamp([(grid, out)]) is None  # the stamp does not give the extra cell


def test_an_offset_is_dropped_when_the_pairs_do_not_need_it() -> None:
    # Four anchors on a lattice; each paints the cell east of it. Seen from another anchor, the
    # same cells stand at far offsets: two cells west, or four rows up or down and one east.
    grid = np.zeros((7, 9), dtype=np.int64)
    for r, c in ((1, 1), (1, 4), (5, 1), (5, 4)):
        grid[r, c] = 3
    out = grid.copy()
    for r, c in ((1, 2), (1, 5), (5, 2), (5, 5)):
        out[r, c] = 3
    pairs = [(grid, out)]

    east, west2 = (0, 1, stamps.COPY), (0, -2, stamps.COPY)
    offsets = stamps.learn_stamp(pairs, "any")
    assert set(offsets) == {east, west2, (-4, 1, stamps.COPY), (4, 1, stamps.COPY)}
    assert stamps.needed_offsets(pairs, "any", offsets) == (east,)
    assert stamps.fit_worm_stamp(pairs).offsets == (east,)
    # An offset that the pairs need is kept: without the east offset, two cells west is the only one for its cells.
    assert stamps.needed_offsets(pairs, "any", (west2,)) == (west2,)
    # A shift by more than the grid moves everything out.
    assert not stamps._shifted(np.ones((3, 4), dtype=np.int64), 0, 9).any()
    assert stamps._shifted(np.arange(12).reshape(3, 4), 1, -1).tolist() == [[0, 0, 0, 0], [1, 2, 3, 0], [5, 6, 7, 0]]


def test_a_stamp_refuses_what_it_is_not_for() -> None:
    rng = np.random.default_rng(73)
    grid, out = _knight(rng)

    assert stamps.fit_worm_stamp([(grid, np.where(grid == 1, 2, grid))]) is None  # a recolor adds no cell
    assert stamps.fit_worm_stamp([(grid, grid)]) is None  # nothing is painted
    assert not stamps.adds_only([(grid, out[:6])])  # another size
    assert stamps.fit_worm_stamp([_stamped(rng, KNIGHT, seeds=1)]) is None  # one anchor is not enough
    assert stamps.fit_worm_stamp([_knight(rng), _plus(rng)]) is None  # two rules share no offset


def test_the_solver_returns_a_stamp_and_runs_it() -> None:
    fit, held_out = _fits(_knight, 74, 3)

    solution = synthesize_program(_task(fit))

    assert solution.family == "worm_stamp"
    step = solution.program.steps[0]
    assert step.op == "worm_stamp" and step.args["anchor"] == "any" and len(step.args["offsets"]) == 8
    for grid, target in held_out:
        assert np.array_equal(execute_program(grid, solution.program), target)


def test_the_solver_returns_the_stamp_only_when_it_is_the_shorter_description() -> None:
    from neurogolf.solver import SIGHT_MAX_NODES, _solve_bespoke_worm_stamp, choose_sight_tree

    # A halo is 8 offsets, and a sight tree says it in fewer nodes: the tree is kept.
    halo, _ = _fits(lambda rng: _stamped(rng, HALO, color=4), 75, 3)
    stamp, tree = stamps.fit_worm_stamp(halo), choose_sight_tree(halo)
    assert stamp is not None and len(stamp.offsets) == 8
    assert tree is not None and len(tree.nodes) <= 8
    assert _solve_bespoke_worm_stamp(_task(halo)) is None

    # A stamp of more offsets than the largest tree has nodes is not returned.
    block, _ = _fits(lambda rng: _stamped(rng, BLOCK, color=4, size=16, seeds=2, apart=1), 76, 3)
    large = stamps.fit_worm_stamp(block)
    assert large is not None and len(large.offsets) == 48 > SIGHT_MAX_NODES
    assert _solve_bespoke_worm_stamp(_task(block)) is None
