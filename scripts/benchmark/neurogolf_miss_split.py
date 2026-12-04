"""Split NeuroGolf solver misses into missing and misranked, measured on held-out pairs.

The solver reads only a task's ``train`` pairs. The task files also carry ``test`` and
``arc-gen`` pairs with outputs. This script keeps those away from the solver and uses them
to grade it.

For each task:

    chosen     the program ``synthesize_program`` returns (the first candidate that fits train)
    pool       every candidate that fits train: each named family, each bespoke solver,
               and the move-algebra search

    solved     the chosen program is right on every held-out pair
    misranked  the chosen program is wrong, and another program in the pool is right
    missing    no program in the pool is right on every held-out pair
               (either nothing fits train, or programs fit train and none generalizes)

A misranked task is fixed by changing the order. A missing task needs a new program family.

Control: ``--control`` grades each chosen program against the held-out pairs of the next
task. A grader that can fail must report almost nothing solved there.

    python scripts/benchmark/neurogolf_miss_split.py --tasks C:/dev/neurogolf/data --out report.json
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from neurogolf import solver as solver_module  # noqa: E402
from neurogolf.arc_io import load_arc_task  # noqa: E402
from neurogolf.family_lattice import FLAT_FAMILY_ORDER, rank_families_by_lattice, task_topology  # noqa: E402
from neurogolf.move_family import solve_by_move_algebra  # noqa: E402
from neurogolf.pressure_classifier import classify_pressure_axis, reorder_families_by_pressure  # noqa: E402

HELD_OUT_KEYS = ("test", "arc-gen")


def held_out_pairs(path: Path, limit: int) -> list[tuple[np.ndarray, np.ndarray]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    pairs: list[tuple[np.ndarray, np.ndarray]] = []
    for key in HELD_OUT_KEYS:
        for example in raw.get(key, []):
            if "output" not in example:
                continue
            pairs.append((np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64)))
    return pairs[:limit] if limit > 0 else pairs


def count_right(program, pairs, *, stop_at_first_wrong: bool) -> int:
    right = 0
    for grid, expected in pairs:
        try:
            predicted = solver_module.execute_program(grid, program)
            ok = predicted.shape == expected.shape and bool(np.array_equal(predicted, expected))
        except Exception:  # noqa: BLE001 - a program that raises on a held-out grid is wrong on it
            ok = False
        if ok:
            right += 1
        elif stop_at_first_wrong:
            break
    return right


def family_order(task) -> list[str]:
    """The order ``synthesize_program`` tries the named families in."""

    ordered = rank_families_by_lattice(task)
    remaining = [family for family in FLAT_FAMILY_ORDER if family not in ordered]
    order = solver_module._apply_family_precedence(ordered + remaining)
    return reorder_families_by_pressure(order, classify_pressure_axis(task))


def bespoke_solvers() -> list[tuple[str, object]]:
    found = []
    for name, value in vars(solver_module).items():
        if not name.startswith("_solve_bespoke_") or not callable(value):
            continue
        if len(inspect.signature(value).parameters) == 1:
            found.append((name.removeprefix("_solve_"), value))
    return found


def candidate_pool(task, order: list[str]) -> list[tuple[str, str, int, object]]:
    """Every program that fits train: (route, name, position in its route, program)."""

    pool: list[tuple[str, str, int, object]] = []
    for position, (name, function) in enumerate(bespoke_solvers()):
        try:
            solution = function(task)
        except Exception:  # noqa: BLE001
            solution = None
        if solution is not None:
            pool.append(("bespoke", name, position, solution.program))
    try:
        move_program = solve_by_move_algebra(task, task_topology(task), top_k=12, max_depth=2)
    except Exception:  # noqa: BLE001
        move_program = None
    if move_program is not None:
        pool.append(("move", move_program.name, 0, move_program))
    cache: dict[str, object] = {}
    for position, family in enumerate(order):
        try:
            solution = solver_module._solve_family(task, family, cache)
        except Exception:  # noqa: BLE001
            solution = None
        if solution is not None:
            pool.append(("family", family, position, solution.program))
    return pool


def grade_task(path: Path, limit: int) -> tuple[dict[str, object], object]:
    """Grade one task. Returns its report row and the chosen program (None if there is none)."""

    task = load_arc_task(path)
    pairs = held_out_pairs(path, limit)
    row: dict[str, object] = {"task": task.task_id, "held_out_pairs": len(pairs), "train_pairs": len(task.train)}
    started = time.perf_counter()
    try:
        chosen = solver_module.synthesize_program(task)
    except ValueError:
        chosen = None
    order = family_order(task)
    pool = candidate_pool(task, order)
    row["pool_size"] = len(pool)
    if chosen is not None:
        right = count_right(chosen.program, pairs, stop_at_first_wrong=False)
        row["chosen"] = chosen.family
        row["chosen_right"] = right
        if right == len(pairs):
            row["class"] = "solved"
            row["seconds"] = round(time.perf_counter() - started, 3)
            return row, chosen.program
    winners = [
        {"route": route, "name": name, "position": position}
        for route, name, position, program in pool
        if count_right(program, pairs, stop_at_first_wrong=True) == len(pairs)
    ]
    if winners:
        row["class"] = "misranked"
        row["right_candidates"] = winners
    elif pool or chosen is not None:
        row["class"] = "missing_fits_train_only"
    else:
        row["class"] = "missing_nothing_fits_train"
    row["seconds"] = round(time.perf_counter() - started, 3)
    return row, (chosen.program if chosen is not None else None)


def _grid_key(grid: np.ndarray) -> tuple[tuple[int, ...], bytes]:
    return grid.shape, grid.tobytes()


def gate_effect(paths: list[Path], gate_pairs: int) -> dict[str, object]:
    """Measure the validation gate of ``synthesize_program``.

    The first ``gate_pairs`` arc-gen pairs of a task are the validation pairs. The
    test pairs and the remaining arc-gen pairs grade the result. A graded pair whose
    input repeats a train or validation input is dropped.
    """

    rows: list[dict[str, object]] = []
    for path in paths:
        raw = json.loads(path.read_text(encoding="utf-8"))
        generated = [
            (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
            for example in raw.get("arc-gen", [])
        ]
        validation = generated[:gate_pairs]
        seen = {_grid_key(grid) for grid, _ in validation}
        seen |= {_grid_key(np.asarray(example["input"], dtype=np.int64)) for example in raw.get("train", [])}
        graded = [
            (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
            for example in raw.get("test", [])
            if "output" in example
        ] + generated[gate_pairs:]
        graded = [pair for pair in graded if _grid_key(pair[0]) not in seen]
        row: dict[str, object] = {"task": path.stem, "validation_pairs": len(validation), "graded_pairs": len(graded)}
        try:
            chosen = solver_module.synthesize_program(load_arc_task(path))
        except ValueError:
            chosen = None
        if chosen is not None:
            failed, _ = solver_module.failed_validation_pairs(chosen.program, validation)
            row["chosen"] = chosen.family
            # A task with no graded pair has no grade. An empty check would pass every program.
            row["right_on_graded"] = (
                count_right(chosen.program, graded, stop_at_first_wrong=True) == len(graded) if graded else None
            )
            row["passes_gate"] = failed == 0
        rows.append(row)
    return {**gate_tally(rows, gate_pairs), "rows": rows}


def gate_tally(rows: list[dict[str, object]], gate_pairs: int) -> dict[str, object]:
    """Count the gate's effect over the returned programs that have at least one graded pair."""

    returned = [row for row in rows if "chosen" in row]
    graded = [row for row in returned if row["graded_pairs"] and row["right_on_graded"] is not None]
    kept = [row for row in graded if row["passes_gate"]]
    refused = [row for row in graded if not row["passes_gate"]]
    return {
        "schema": "scbe.neurogolf-validation-gate.v1",
        "tasks": len(rows),
        "gate_pairs_per_task": gate_pairs,
        "graded_pairs": sum(int(row["graded_pairs"]) for row in rows),
        "returned_programs": len(returned),
        "returned_programs_without_a_graded_pair": len(returned) - len(graded),
        "without_gate": {"returned": len(graded), "right": sum(1 for row in graded if row["right_on_graded"])},
        "with_gate": {"returned": len(kept), "right": sum(1 for row in kept if row["right_on_graded"])},
        # A refused program is wrong on a validation pair. "right_on_every_graded_pair" counts the
        # refused programs whose errors all fell on validation pairs.
        "refused": {
            "programs": len(refused),
            "right_on_every_graded_pair": sum(1 for row in refused if row["right_on_graded"]),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=Path, required=True, help="folder of task*.json files")
    parser.add_argument("--out", type=Path, default=None, help="write the full JSON report here")
    parser.add_argument("--first", type=int, default=0, help="grade only the first N tasks (0 = all)")
    parser.add_argument("--max-held-out", type=int, default=0, help="use at most N held-out pairs per task (0 = all)")
    parser.add_argument(
        "--control", action="store_true", help="also grade each chosen program on the next task's pairs"
    )
    parser.add_argument(
        "--gate-pairs",
        type=int,
        default=0,
        help="measure the validation gate instead: use the first N arc-gen pairs as validation pairs",
    )
    args = parser.parse_args()

    paths = sorted(args.tasks.glob("task*.json"))
    if args.first > 0:
        paths = paths[: args.first]
    if not paths:
        print("no task files found", file=sys.stderr)
        return 2

    if args.gate_pairs > 0:
        gate_report = gate_effect(paths, args.gate_pairs)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(gate_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({key: value for key, value in gate_report.items() if key != "rows"}, indent=2, sort_keys=True))
        return 0

    rows: list[dict[str, object]] = []
    programs: list[object] = []
    started = time.perf_counter()
    for index, path in enumerate(paths):
        row, program = grade_task(path, args.max_held_out)
        rows.append(row)
        programs.append(program)
        if (index + 1) % 25 == 0:
            print(
                f"  {index + 1}/{len(paths)} tasks, {time.perf_counter() - started:.0f}s", file=sys.stderr, flush=True
            )

    counts: dict[str, int] = {}
    for row in rows:
        counts[str(row["class"])] = counts.get(str(row["class"]), 0) + 1
    misses = len(rows) - counts.get("solved", 0)
    report: dict[str, object] = {
        "schema": "scbe.neurogolf-miss-split.v1",
        "tasks": len(rows),
        "held_out_keys": list(HELD_OUT_KEYS),
        "held_out_pairs": sum(int(row["held_out_pairs"]) for row in rows),
        "counts": counts,
        "misses": misses,
        "misranked_share_of_misses": (counts.get("misranked", 0) / misses) if misses else None,
        "seconds": round(time.perf_counter() - started, 1),
    }
    if args.control:
        shifted = 0
        graded_programs = 0
        for index, program in enumerate(programs):
            if program is None:
                continue
            graded_programs += 1
            other = held_out_pairs(paths[(index + 1) % len(paths)], args.max_held_out)
            if count_right(program, other, stop_at_first_wrong=True) == len(other):
                shifted += 1
        report["control_next_task"] = {"programs": graded_programs, "solved_on_wrong_task": shifted}
    report["rows"] = rows
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {key: value for key, value in report.items() if key != "rows"}
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
