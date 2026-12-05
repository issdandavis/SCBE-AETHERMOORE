"""The wide move probe finds a move path the pruned search does not try, and grades it on held-out pairs."""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf.move_family import MOVE_REGISTRY  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "neurogolf_wide_move_probe", ROOT / "scripts" / "benchmark" / "neurogolf_wide_move_probe.py"
)
probe = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe)

GRIDS = [
    [[1, 2, 0], [0, 3, 4], [5, 0, 0]],
    [[0, 0, 7], [1, 0, 0], [0, 2, 2]],
    [[4, 0, 0], [4, 5, 0], [0, 0, 6]],
    [[0, 1, 1], [2, 0, 0], [0, 0, 3]],
    [[6, 0, 0], [0, 0, 5], [4, 4, 0]],
    [[9, 0, 0], [0, 8, 0], [7, 0, 1]],
]
PATH = ("gravity_down", "flip_x", "transpose")


def _run(path, grid):
    out = np.asarray(grid, dtype=np.int64)
    for name in path:
        out = np.asarray(MOVE_REGISTRY[name].apply(out))
    return out.tolist()


def _write(tmp_path: Path, name: str, rule, *, held_rule=None) -> Path:
    held_rule = held_rule or rule
    task = {
        "train": [{"input": grid, "output": rule(grid)} for grid in GRIDS[:3]],
        "test": [{"input": GRIDS[3], "output": held_rule(GRIDS[3])}],
        "arc-gen": [{"input": grid, "output": held_rule(grid)} for grid in GRIDS[4:]],
    }
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(task), encoding="utf-8")
    return path


def test_probe_finds_a_three_move_path_and_grades_it(tmp_path: Path) -> None:
    path = _write(tmp_path, "task951", lambda grid: _run(PATH, grid))

    row = probe.probe_task(path, max_depth=3, seconds=30.0)

    assert row["held_out_pairs"] == 3
    assert row["fits_train_depth"] <= 3
    assert row["right"] is True
    # Every reported path gives the same outputs as the rule on the held-out grids.
    for found in row["right_paths"]:
        assert all(_run(tuple(found.split("+")), grid) == _run(PATH, grid) for grid in GRIDS[3:])


def test_a_path_that_fits_train_and_fails_held_out_is_not_right(tmp_path: Path) -> None:
    # Train follows the rule. The held-out outputs do not.
    path = _write(
        tmp_path,
        "task952",
        lambda grid: _run(PATH, grid),
        held_rule=lambda grid: [[9 - v for v in row] for row in grid],
    )

    row = probe.probe_task(path, max_depth=3, seconds=30.0)

    assert row["paths_fitting_train"] >= 1
    assert row["right"] is False and row["right_paths"] == []


def test_a_depth_limit_below_the_path_finds_nothing_and_no_fit_is_no_row(tmp_path: Path) -> None:
    scrambled = _write(tmp_path, "task953", lambda grid: [[(3 * v + 1) % 10 for v in row] for row in grid[::-1]])

    row = probe.probe_task(scrambled, max_depth=2, seconds=30.0)

    assert "fits_train_depth" not in row and "right" not in row
    summary = probe.summarize([row], 2)
    assert summary["tasks_where_a_move_path_fits_train"] == 0
    assert summary["tasks_where_a_move_path_is_right_on_every_held_out_pair"] == []


def test_no_held_out_pair_is_not_a_pass(tmp_path: Path) -> None:
    task = {"train": [{"input": grid, "output": _run(PATH, grid)} for grid in GRIDS[:3]], "test": [{"input": GRIDS[3]}]}
    path = tmp_path / "task954.json"
    path.write_text(json.dumps(task), encoding="utf-8")

    row = probe.probe_task(path, max_depth=3, seconds=30.0)

    assert row["held_out_pairs"] == 0
    assert row["paths_fitting_train"] >= 1
    assert row["right"] is None
    assert probe.summarize([row], 3)["tasks_where_a_move_path_is_right_on_every_held_out_pair"] == []
