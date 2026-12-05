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


def _identity_first(monkeypatch) -> None:
    """Make identity the first candidate of the synthesis, as a wrong first choice."""

    monkeypatch.setattr(
        miss_split.solver_module,
        "_synthesize_from_train",
        lambda task: SynthesizedSolution(program=make_identity_program(), family="identity"),
    )


def test_validation_gate_returns_another_candidate_that_passes(tmp_path: Path, monkeypatch) -> None:
    from neurogolf.arc_io import load_arc_task
    from neurogolf.solver import synthesize_program

    # Train cannot tell identity from a flip. The validation pairs can.
    train = [_pair(grid, grid) for grid in FLIP_INVARIANT]
    flipped = [(np.asarray(grid), np.asarray(_flip_x(grid))) for grid in ASYMMETRIC]
    task = load_arc_task(_write(tmp_path, "task907", train, []))
    _identity_first(monkeypatch)

    assert synthesize_program(task).family == "identity"  # without validation pairs nothing changes
    agreeing = [(np.asarray(grid), np.asarray(grid)) for grid in FLIP_INVARIANT]
    assert synthesize_program(task, validation_pairs=agreeing).family == "identity"

    gated = synthesize_program(task, validation_pairs=flipped)

    assert gated.family != "identity"
    assert all(np.array_equal(execute_program(grid, gated.program), out) for grid, out in flipped)


def test_validation_gate_refuses_when_no_candidate_passes(tmp_path: Path) -> None:
    from neurogolf.arc_io import load_arc_task
    from neurogolf.solver import synthesize_program

    train = [_pair(grid, grid) for grid in ASYMMETRIC]
    scrambled = [
        (np.asarray(grid), np.asarray([[9 - value for value in row] for row in grid[::-1]])) for grid in ASYMMETRIC
    ]
    task = load_arc_task(_write(tmp_path, "task915", train, []))

    assert synthesize_program(task) is not None
    with pytest.raises(ValueError, match="fails 3 of 3 validation pairs"):
        synthesize_program(task, validation_pairs=scrambled)


def test_gate_effect_counts_a_replaced_program(tmp_path: Path, monkeypatch) -> None:
    more = [[[0, 1, 1], [2, 0, 0], [0, 0, 3]], [[6, 0, 0], [0, 0, 5], [4, 4, 0]]]
    train = [_pair(grid, grid) for grid in FLIP_INVARIANT]
    held = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC + more]
    path = _write(tmp_path, "task916", train, held)
    _identity_first(monkeypatch)

    report = miss_split.gate_effect([path], 2)

    assert report["without_gate"] == {"returned": 1, "right": 0}
    assert report["gate_refuse_only"] == {"returned": 0, "right": 0}
    assert report["with_gate"] == {"returned": 1, "right": 1}
    assert report["replaced"] == {"programs": 1, "right_on_every_graded_pair": 1}
    assert report["rows"][0]["graded_pairs"] == 3


def test_split_extra_pairs_grades_no_pair_the_solver_has_read(tmp_path: Path) -> None:
    more = [[[0, 1, 1], [2, 0, 0], [0, 0, 3]], [[6, 0, 0], [0, 0, 5], [4, 4, 0]]]
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC[:1]]
    # test: 1 pair. arc-gen: 4 pairs, of which the first repeats the train input.
    held = [_pair(grid, _flip_x(grid)) for grid in [ASYMMETRIC[1], ASYMMETRIC[0], ASYMMETRIC[2]] + more]
    path = _write(tmp_path, "task917", train, held)

    extra, graded = miss_split.split_extra_pairs(path, 2, offset=1)

    assert [grid.tolist() for grid, _ in extra] == [ASYMMETRIC[2], more[0]]
    # The test pair and the last arc-gen pair. Not the extra pairs, and not the repeat of the train input.
    assert [grid.tolist() for grid, _ in graded] == [ASYMMETRIC[1], more[1]]

    nothing, every = miss_split.split_extra_pairs(path, 0)
    assert nothing == [] and len(every) == 4


def test_fit_effect_grades_four_uses_of_the_same_extra_pairs(tmp_path: Path) -> None:
    more = [[[0, 1, 1], [2, 0, 0], [0, 0, 3]], [[6, 0, 0], [0, 0, 5], [4, 4, 0]]]
    # Train cannot tell identity from a flip. The extra pairs can.
    ambiguous = _write(
        tmp_path,
        "task918",
        [_pair(grid, grid) for grid in FLIP_INVARIANT],
        [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC + more],
    )
    # No extra pair: the task takes no part in the comparison.
    bare = _write(tmp_path, "task919", [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC], [])

    report = miss_split.fit_effect([ambiguous, bare], 2)

    assert report["tasks"] == 2 and report["tasks_with_an_extra_pair_and_a_graded_pair"] == 1
    row = report["rows"][0]
    assert (row["extra_pairs"], row["graded_pairs"]) == (2, 3)
    # With the extra pairs, as validation pairs or as fit pairs, the program holds on the graded pairs.
    assert report["arms"]["validate"] == {"returned": 1, "right": 1}
    assert report["arms"]["fit"] == {"returned": 1, "right": 1}
    # Fit on the first extra pair, validate on the second: one pair of each is enough here.
    assert report["arms"]["fit_then_validate"] == {"returned": 1, "right": 1}
    assert set(report["arms"]) == set(miss_split.FIT_ARMS)
    assert report["wrong_programs_of_fit_then_validate"] == []
    # Without them the returned program fits train and is graded like the others.
    assert report["arms"]["train_only"]["returned"] == 1
    assert row["train_only_right"] in (True, False)
    assert "validate" not in report["rows"][1] and "fit" not in report["rows"][1]


def test_gate_effect_counts_kept_and_refused_programs(tmp_path: Path) -> None:
    flip_train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    more = [[[0, 1, 1], [2, 0, 0], [0, 0, 3]], [[6, 0, 0], [0, 0, 5], [4, 4, 0]]]
    right = _write(tmp_path, "task908", flip_train, [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC[:1] + more])
    wrong = _write(
        tmp_path,
        "task909",
        [_pair(grid, grid) for grid in ASYMMETRIC],
        [_pair(grid, [[9 - value for value in row] for row in grid[::-1]]) for grid in ASYMMETRIC[:1] + more],
    )

    report = miss_split.gate_effect([right, wrong], 1)

    assert report["without_gate"] == {"returned": 2, "right": 1}
    assert report["gate_refuse_only"] == {"returned": 1, "right": 1}
    assert report["with_gate"] == {"returned": 1, "right": 1}
    assert report["refused"] == {"programs": 1, "right_on_every_graded_pair": 0}
    assert report["replaced"] == {"programs": 0, "right_on_every_graded_pair": 0}
    assert report["returned_programs_without_a_graded_pair"] == 0

    # With every extra pair used for validation nothing is left to grade. That is not a pass.
    ungraded = miss_split.gate_effect([right, wrong], 5)
    assert ungraded["returned_programs"] == 2
    assert ungraded["returned_programs_without_a_graded_pair"] == 2
    assert ungraded["without_gate"] == {"returned": 0, "right": 0}
    assert [row["right_on_graded"] for row in ungraded["rows"]] == [None, None]
    # The validation pair and any pair that repeats a train input are not graded.
    assert [row["graded_pairs"] for row in report["rows"]] == [1, 1]


def test_a_task_without_held_out_pairs_is_ungraded(tmp_path: Path) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    path = _write(tmp_path, "task910", train, [])

    row, program = miss_split.grade_task(path, 0)

    assert program is not None  # the solver fits train
    assert row["held_out_pairs"] == 0
    assert row["class"] == "ungraded"  # not "solved": an empty check passes every program
    assert "chosen_right" not in row


def test_pool_holds_every_move_program_that_fits_train(tmp_path: Path) -> None:
    from neurogolf.arc_io import load_arc_task
    from neurogolf.family_lattice import task_topology
    from neurogolf.move_family import move_programs_fitting_train, solve_by_move_algebra

    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    task = load_arc_task(_write(tmp_path, "task911", train, []))
    topology = task_topology(task)

    every = move_programs_fitting_train(task, topology, top_k=12, max_depth=2)
    first = solve_by_move_algebra(task, topology, top_k=12, max_depth=2)

    assert first is not None
    assert every[0].name == first.name  # the search returns the first program of the enumeration
    assert len(every) > 1  # a second composition gives the same flip
    in_pool = [name for route, name, _, _ in miss_split.candidate_pool(task) if route == "move"]
    assert in_pool == [program.name for program in every]


def test_validation_gate_refuses_an_empty_validation_set(tmp_path: Path) -> None:
    from neurogolf.arc_io import load_arc_task
    from neurogolf.solver import synthesize_program

    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    task = load_arc_task(_write(tmp_path, "task912", train, []))
    extra = [[0, 1, 1], [2, 0, 0], [0, 0, 3]]

    with pytest.raises(ValueError, match="holds no pair"):
        synthesize_program(task, validation_pairs=[])
    spent = iter([(np.asarray(extra), np.asarray(_flip_x(extra)))])
    assert synthesize_program(task, validation_pairs=spent) is not None
    with pytest.raises(ValueError, match="holds no pair"):
        synthesize_program(task, validation_pairs=spent)  # the iterator is used up


def test_gate_effect_without_a_validation_pair_reports_no_gate(tmp_path: Path) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    extra = [[0, 1, 1], [2, 0, 0], [0, 0, 3]]
    path = tmp_path / "task913.json"
    # One test pair with an output, and one arc-gen entry that has no output.
    content = {"train": train, "test": [_pair(extra, _flip_x(extra))], "arc-gen": [{"input": extra}]}
    path.write_text(json.dumps(content), encoding="utf-8")

    report = miss_split.gate_effect([path], 3)

    assert report["rows"][0]["validation_pairs"] == 0
    assert report["rows"][0]["passes_gate"] is None  # no validation pair, so no gate
    assert report["returned_programs_without_a_validation_pair"] == 1
    assert report["with_gate"] == {"returned": 0, "right": 0}


def test_control_is_skipped_with_one_task(tmp_path: Path, monkeypatch) -> None:
    train = [_pair(grid, _flip_x(grid)) for grid in ASYMMETRIC]
    _write(tmp_path, "task914", train, train)
    out = tmp_path / "report.json"
    monkeypatch.setattr(
        sys, "argv", ["neurogolf_miss_split.py", "--tasks", str(tmp_path), "--control", "--out", str(out)]
    )

    assert miss_split.main() == 0
    # The next task of the only task is the task itself. Its right program would count as a grader failure.
    assert json.loads(out.read_text(encoding="utf-8"))["control_next_task"] is None


def test_main_refuses_an_empty_task_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["neurogolf_miss_split.py", "--tasks", str(tmp_path)])

    assert miss_split.main() == 2
    with pytest.raises(SystemExit):
        monkeypatch.setattr(sys, "argv", ["neurogolf_miss_split.py"])
        miss_split.main()
