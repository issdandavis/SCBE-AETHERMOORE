"""Worm moves and the worm-sight tree: what they paint, what they refuse, and how the solver uses them."""

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf import worm_moves as worms  # noqa: E402
from neurogolf import worm_sight as sight  # noqa: E402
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


@pytest.mark.parametrize("feature_set", sorted(sight.FEATURE_SETS))
def test_describe_names_every_node(feature_set: str) -> None:
    rng = np.random.default_rng(6)
    grid = rng.integers(0, 3, size=(6, 6))
    tree = sight.fit_sight_tree([(grid, np.where(grid == 1, 2, grid))], feature_set, copy=True)

    assert tree is not None
    assert len(tree.describe().splitlines()) == len(tree.nodes)
