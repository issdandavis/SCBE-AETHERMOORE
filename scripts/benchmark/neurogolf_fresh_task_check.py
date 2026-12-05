#!/usr/bin/env python3
"""The solver with and without some of its families, on ARC tasks it was not tuned on.

    python scripts/benchmark/neurogolf_fresh_task_check.py \
        --challenges arc-agi_training_challenges.json --solutions arc-agi_training_solutions.json \
        --known-tasks C:/dev/neurogolf/data --out report.json

The challenge file is in the ARC Prize format: ``{task id: {"train": [...], "test": [...]}}``
with the test outputs in a second file. A task that shares a train input with a
task file under ``--known-tasks`` is dropped: those are the tasks the solver's
families were chosen on.

The solver reads the train pairs only and is graded on the test pairs. A task is
right when every test output is exact.

``after`` is the solver as built. ``before`` is the solver with the solvers named
by ``--without`` switched off (default: the worm families). ``before`` is run only
when ``after`` returns a program of a switched-off family. In every other case
the two return the same program, because a family that returns nothing changes
nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf import solver  # noqa: E402
from neurogolf.arc_io import ARCExample, ARCTask  # noqa: E402

DEFAULT_WITHOUT = (
    "_solve_bespoke_worm_moves,_solve_bespoke_worm_stamp,_solve_bespoke_worm_sight,"
    "_solve_bespoke_worm_sight_scaled,_solve_bespoke_worm_sight_fold,_solve_bespoke_move_then_worm_sight"
)


def _grid(rows) -> np.ndarray:
    return np.asarray(rows, dtype=np.int64)


def _grid_key(rows) -> tuple[tuple[int, ...], bytes]:
    grid = _grid(rows)
    return (grid.shape, grid.tobytes())


def known_inputs(folder: Path) -> set:
    """The train inputs of every task file in a folder."""

    known: set = set()
    for path in sorted(folder.glob("task*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        known |= {_grid_key(example["input"]) for example in raw.get("train", [])}
    return known


def run_solver(task: ARCTask):
    """(family, program) of the solver's answer, or (None, None) when it has none."""

    try:
        solution = solver.synthesize_program(task)
    except Exception:  # noqa: BLE001 - no program
        return None, None
    return solution.family, solution.program


def is_right(program, tests: list[tuple[np.ndarray, np.ndarray]]) -> bool:
    """True when the program gives every test output. With no test pair there is nothing to grade: False."""

    if program is None or not tests:
        return False
    for test_input, expected in tests:
        try:
            out = solver.execute_program(test_input, program)
        except Exception:  # noqa: BLE001 - a program that raises on a grid is wrong on it
            return False
        if out.shape != expected.shape or not np.array_equal(out, expected):
            return False
    return True


def run_without(task: ARCTask, names: tuple[str, ...]):
    """The solver's answer with the named solver functions switched off."""

    saved = {name: getattr(solver, name) for name in names}
    try:
        for name in names:
            setattr(solver, name, lambda _task: None)
        return run_solver(task)
    finally:
        for name, function in saved.items():
            setattr(solver, name, function)


def check(challenges: dict, solutions: dict, known: set, without: tuple[str, ...], first: int = 0) -> dict[str, object]:
    names = sorted(challenges)
    fresh = [name for name in names if not any(_grid_key(e["input"]) in known for e in challenges[name]["train"])]
    dropped = len(names) - len(fresh)
    if first > 0:
        fresh = fresh[:first]
    switched_off = {function[len("_solve_bespoke_") :] for function in without}

    rows = []
    began = time.perf_counter()
    for index, name in enumerate(fresh):
        raw = challenges[name]
        task = ARCTask(
            task_id=name,
            train=tuple(ARCExample(input=_grid(e["input"]), output=_grid(e["output"])) for e in raw["train"]),
            test_inputs=tuple(_grid(e["input"]) for e in raw["test"]),
            source_path=Path(name),
        )
        tests = [(_grid(e["input"]), _grid(answer)) for e, answer in zip(raw["test"], solutions.get(name, []))]
        family, program = run_solver(task)
        row = {"task": name, "after": family, "after_right": is_right(program, tests)}
        row["before"], row["before_right"] = row["after"], row["after_right"]
        if family is not None and any(family == off or family.endswith("+" + off) for off in switched_off):
            before_family, before_program = run_without(task, without)
            row["before"], row["before_right"] = before_family, is_right(before_program, tests)
        rows.append(row)
        if (index + 1) % 50 == 0:
            print(f"  {index + 1}/{len(fresh)} tasks, {time.perf_counter() - began:.0f}s", file=sys.stderr, flush=True)

    def tally(side: str) -> dict[str, int]:
        returned = [row for row in rows if row[side] is not None]
        return {"returned": len(returned), "right": sum(1 for row in returned if row[f"{side}_right"])}

    by_family: dict[str, dict[str, int]] = {}
    for row in rows:
        family = row["after"]
        if family is not None and any(family == off or family.endswith("+" + off) for off in switched_off):
            entry = by_family.setdefault(family.split("+")[-1], {"returned": 0, "right": 0})
            entry["returned"] += 1
            entry["right"] += int(row["after_right"])
    return {
        "schema": "scbe.neurogolf-fresh-task-check.v1",
        "tasks_in_file": len(names),
        "dropped_as_shared_with_known_tasks": dropped,
        "fresh_tasks_run": len(rows),
        "switched_off_for_before": sorted(switched_off),
        "before": tally("before"),
        "after": tally("after"),
        "programs_of_switched_off_families": by_family,
        "gained": sorted(row["task"] for row in rows if row["after_right"] and not row["before_right"]),
        "lost": sorted(row["task"] for row in rows if row["before_right"] and not row["after_right"]),
        "seconds": round(time.perf_counter() - began, 1),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--challenges", type=Path, required=True, help="ARC Prize challenges JSON")
    parser.add_argument("--solutions", type=Path, required=True, help="ARC Prize solutions JSON (the test outputs)")
    parser.add_argument(
        "--known-tasks", type=Path, required=True, help="folder of task*.json files to drop from the check"
    )
    parser.add_argument("--without", default=DEFAULT_WITHOUT, help="solver functions switched off for 'before'")
    parser.add_argument("--out", type=Path, default=None, help="write the full JSON report here")
    parser.add_argument("--first", type=int, default=0, help="run only the first N fresh tasks (0 = all)")
    args = parser.parse_args(argv)

    without = tuple(name for name in args.without.split(",") if name)
    missing = [name for name in without if not callable(getattr(solver, name, None))]
    if missing:
        parser.error(f"not a solver function: {', '.join(missing)}")
    challenges = json.loads(args.challenges.read_text(encoding="utf-8"))
    solutions = json.loads(args.solutions.read_text(encoding="utf-8"))
    report = check(challenges, solutions, known_inputs(args.known_tasks), without, args.first)
    if not report["fresh_tasks_run"]:
        print("no fresh task to run", file=sys.stderr)
        return 2
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "rows"}, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
