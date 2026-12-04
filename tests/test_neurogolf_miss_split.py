import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf.ir import make_flip_x_program, make_identity_program  # noqa: E402
from neurogolf.solver import SynthesizedSolution, execute_program  # noqa: E402

_SPEC = importlib.util.spec_from_file_location(
    "neurogolf_miss_split", ROOT / "scripts" / "benchmark" / "neurogolf_miss_split.py"
)
miss_split = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(miss_split)


def _pair(grid, output):
    return {"input": grid, "output": output}


def _flip_x(grid):
    return execute_program(np.asarray(grid, dtype=np.int64), make_flip_x_program()).tolist()


ASYMMETRIC = [
    [[1, 2, 0], [0, 3, 4], [5, 0, 0]],
    [[0, 0, 7], [1, 0, 0], [0, 2, 2]],
    [[4, 0, 0], [4, 5, 0], [0, 0, 6]],
]
# Grids that either flip leaves unchanged, so identity and the flip both fit them.
FLIP_INVARIANT = [
    [[1, 2, 1], [3, 4, 3], [1, 2, 1]],
    [[5, 0, 5], [0, 6, 0], [5, 0, 5]],
    [[7, 7, 7], [2, 0, 2], [7, 7, 7]],
]


def _write(tmp_path: Path, name: str, train, held_out) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({"train": train, "test": held_out[:1], "arc-gen": held_out[1:]}), encoding="utf-8")
    return path


def test_held_out_pairs_never_include_train(tmp_path: Path) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    held = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC[::-1]]
    path = _write(tmp_path, "task901", train, held)

    pairs = miss_split.held_out_pairs(path, 0)

    assert len(pairs) == 3
    assert len(miss_split.held_out_pairs(path, 2)) == 2


def test_a_task_the_solver_gets_right_is_solved(tmp_path: Path) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    held = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC[::-1]]
    path = _write(tmp_path, "task902", train, held)

    row, program = miss_split.grade_task(path, 0)

    assert row["class"] == "solved"
    assert row["chosen_right"] == row["held_out_pairs"] == 3
    assert program is not None


def test_wrong_choice_with_a_right_candidate_in_the_pool_is_misranked(tmp_path: Path, monkeypatch) -> None:
    # Train cannot tell identity from the flip. Held-out pairs can.
    train = [_pair(grid, grid) for grid in FLIP_INVARIANT]
    held = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    path = _write(tmp_path, "task903", train, held)
    monkeypatch.setattr(
        miss_split.solver_module,
        "synthesize_program",
        lambda task: SynthesizedSolution(program=make_identity_program(), family="identity"),
    )

    row, _ = miss_split.grade_task(path, 0)

    assert row["chosen"] == "identity"
    assert row["chosen_right"] == 0
    assert row["class"] == "misranked"
    assert any(candidate["name"] in {"flip_x", "flip_y"} for candidate in row["right_candidates"])


def test_wrong_choice_with_no_right_candidate_is_missing(tmp_path: Path) -> None:
    train = [_pair(grid, grid) for grid in ASYMMETRIC]
    scrambled = [_pair(grid, [[9 - value for value in row] for row in grid[::-1]]) for grid in ASYMMETRIC]
    path = _write(tmp_path, "task904", train, scrambled)

    row, _ = miss_split.grade_task(path, 0)

    assert row["class"] == "missing_fits_train_only"
    assert "right_candidates" not in row


def test_control_grades_a_right_program_as_wrong_on_another_task(tmp_path: Path) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    path = _write(tmp_path, "task905", train, train)
    other = _write(tmp_path, "task906", train, [_pair(grid, grid) for grid in ASYMMETRIC])
    _, program = miss_split.grade_task(path, 0)

    own = miss_split.held_out_pairs(path, 0)
    foreign = miss_split.held_out_pairs(other, 0)

    assert miss_split.count_right(program, own, stop_at_first_wrong=False) == len(own)
    assert miss_split.count_right(program, foreign, stop_at_first_wrong=False) == 0


def test_main_refuses_an_empty_task_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["neurogolf_miss_split.py", "--tasks", str(tmp_path)])

    assert miss_split.main() == 2
    with pytest.raises(SystemExit):
        monkeypatch.setattr(sys, "argv", ["neurogolf_miss_split.py"])
        miss_split.main()
