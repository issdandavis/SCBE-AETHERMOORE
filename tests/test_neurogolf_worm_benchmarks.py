"""The two worm benchmarks grade only pairs the fit did not read, and count what they say they count."""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "benchmark" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sight_probe = _load("neurogolf_worm_sight_probe")
fresh_check = _load("neurogolf_fresh_task_check")


def _between(rng) -> dict[str, list]:
    """A background cell between two cells of one color on its row takes that color."""
    h, w = rng.integers(6, 11, size=2)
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
    return {"input": grid.tolist(), "output": target.tolist()}


def _scramble(rng) -> dict[str, list]:
    """An output that no per-cell rule gives: random colors."""
    grid = rng.integers(0, 4, size=(5, 5))
    return {"input": grid.tolist(), "output": rng.integers(0, 4, size=(5, 5)).tolist()}


def _write(tmp_path: Path, name: str, make, rng, train: int = 4, generated: int = 12) -> Path:
    task = {
        "train": [make(rng) for _ in range(train)],
        "test": [make(rng)],
        "arc-gen": [make(rng) for _ in range(generated)],
    }
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(task), encoding="utf-8")
    return path


# --- the sight probe ------------------------------------------------------------------------------


def test_split_pairs_grades_no_input_the_fit_may_read(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    path = _write(tmp_path, "task901", _between, rng)
    raw = json.loads(path.read_text(encoding="utf-8"))
    # A generated pair that repeats a train input, and one that repeats an extra input.
    raw["arc-gen"].append(raw["train"][0])
    raw["arc-gen"].append(raw["arc-gen"][0])
    path.write_text(json.dumps(raw), encoding="utf-8")

    train, extra, dev, final = sight_probe.split_pairs(path, 4, 5)

    assert (len(train), len(extra), len(dev)) == (4, 4, 5)
    assert len(final) == 1 + 3  # the test pair and arc-gen pairs 9..11; the two repeats are dropped
    readable = {(g.shape, g.tobytes()) for g, _ in train + extra}
    assert all((g.shape, g.tobytes()) not in readable for g, _ in dev + final)


def test_the_probe_counts_a_rule_the_tree_learns_and_refuses_one_it_cannot(tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    paths = [
        _write(tmp_path, "task902", _between, rng),
        _write(tmp_path, "task903", _scramble, rng),
    ]
    sets = ("near", "full+copy")

    rows = [sight_probe.probe_task(path, sets, 4, 5, 25) for path in paths]
    summary = sight_probe.summarize(rows, sets, show_final=True)

    assert summary["tasks"] == 2 and summary["tasks_with_same_size_train"] == 2
    full = summary["arms"]["full+copy_train"]
    assert full["right_dev_tasks"] == ["task902"] and full["right_final"] == 1 and full["right_dev_and_final"] == 1
    # The control cannot fit the rule, and no arm returns a tree for the random task under the node limit.
    assert summary["arms"]["near_train"]["returned"] == 0
    assert all(arm["returned"] <= 1 for arm in summary["arms"].values())
    assert summary["arms"]["full+copy_fit_val"]["right_dev_tasks"] == ["task902"]


def test_the_final_counts_are_hidden_until_asked_for(tmp_path: Path, capsys) -> None:
    rng = np.random.default_rng(2)
    _write(tmp_path, "task904", _between, rng)
    out = tmp_path / "report.json"

    assert sight_probe.main(["--tasks", str(tmp_path), "--out", str(out), "--extra", "4", "--dev", "5"]) == 0
    hidden = json.loads(out.read_text(encoding="utf-8"))
    printed = capsys.readouterr().out
    assert "right_final" not in printed and "final_right" not in out.read_text(encoding="utf-8")
    assert hidden["final_shown"] is False and "right_final" not in hidden["arms"]["full+copy_train"]

    assert (
        sight_probe.main(["--tasks", str(tmp_path), "--out", str(out), "--extra", "4", "--dev", "5", "--show-final"])
        == 0
    )
    shown = json.loads(out.read_text(encoding="utf-8"))
    assert shown["arms"]["full+copy_train"]["right_final"] == 1


def test_a_chain_fits_its_second_set_only_when_the_first_gives_no_tree() -> None:
    rng = np.random.default_rng(3)
    grid = rng.integers(0, 3, size=(6, 6))
    recolor = [(grid, np.where(grid == 1, 2, grid))]
    between = [(np.array(pair["input"]), np.array(pair["output"])) for pair in (_between(rng) for _ in range(4))]

    # The 3x3 neighbourhood holds the recolor, so the chain stops at its first link.
    assert sight_probe.fit_set(recolor, "near>full+copy", 25).feature_set == "near"
    # It cannot hold the fill between two cells, so the second link is fitted.
    assert sight_probe.fit_set(between, "near+copy", 25) is None
    assert sight_probe.fit_set(between, "near>full+copy", 25).feature_set == "full"
    # A link's own node limit wins over the general one: one node cannot hold the rule.
    assert sight_probe.fit_set(between, "near>full:1+copy", 25) is None


def test_the_solver_set_is_the_rule_of_the_solver() -> None:
    from neurogolf.solver import choose_sight_tree

    rng = np.random.default_rng(3)
    between = [(np.array(pair["input"]), np.array(pair["output"])) for pair in (_between(rng) for _ in range(4))]

    tree = sight_probe.fit_set(between, "solver", 25)
    assert tree is not None and tree == choose_sight_tree(between)
    # The solver has its own node limits: the limit of the probe does not reach it.
    assert sight_probe.fit_set(between, "full+copy", 1) is None
    assert sight_probe.fit_set(between, "solver", 1) == tree


def test_a_task_with_no_pair_to_grade_gets_no_grade(tmp_path: Path) -> None:
    rng = np.random.default_rng(3)
    path = _write(tmp_path, "task905", _between, rng, generated=3)

    row = sight_probe.probe_task(path, ("full+copy",), 4, 5, 25)

    assert row["dev_pairs"] == 0 and "full+copy_train" not in row
    assert sight_probe.summarize([row], ("full+copy",), True)["arms"]["full+copy_train"]["returned"] == 0


# --- the fresh-task check -------------------------------------------------------------------------


def _challenge(make, rng, train: int = 4) -> tuple[dict, list]:
    examples = [make(rng) for _ in range(train + 1)]
    test = examples[-1]
    return {"train": examples[:-1], "test": [{"input": test["input"]}]}, [test["output"]]


def test_fresh_check_drops_known_tasks_and_counts_a_gain_from_the_worm_families(tmp_path: Path) -> None:
    rng = np.random.default_rng(4)
    challenges, solutions = {}, {}
    for name in ("aaa", "bbb"):
        challenges[name], solutions[name] = _challenge(_between, rng)
    # "bbb" shares a train input with a known task file: it is dropped.
    known_dir = tmp_path / "known"
    known_dir.mkdir()
    (known_dir / "task001.json").write_text(json.dumps({"train": challenges["bbb"]["train"][:1]}), encoding="utf-8")

    without = tuple(fresh_check.DEFAULT_WITHOUT.split(","))
    report = fresh_check.check(challenges, solutions, fresh_check.known_inputs(known_dir), without)

    assert report["tasks_in_file"] == 2 and report["dropped_as_shared_with_known_tasks"] == 1
    assert report["fresh_tasks_run"] == 1
    row = report["rows"][0]
    assert row["task"] == "aaa" and row["after"] == "worm_sight" and row["after_right"] is True
    assert row["before"] != "worm_sight" and row["before_right"] is False
    assert report["gained"] == ["aaa"] and report["lost"] == []
    assert report["programs_of_switched_off_families"] == {"worm_sight": {"returned": 1, "right": 1}}
    # The switched-off solvers are put back after the run.
    assert all(getattr(fresh_check.solver, name).__name__ == name for name in without)


def test_fresh_check_does_not_pass_a_task_with_no_test_output(tmp_path: Path) -> None:
    rng = np.random.default_rng(5)
    challenge, _ = _challenge(_between, rng)

    report = fresh_check.check({"ccc": challenge}, {}, set(), tuple(fresh_check.DEFAULT_WITHOUT.split(",")))

    assert report["after"]["returned"] == 1 and report["after"]["right"] == 0
    assert report["gained"] == []
