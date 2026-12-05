"""Split NeuroGolf solver misses into missing and misranked, measured on held-out pairs.

The solver reads only a task's ``train`` pairs. The task files also carry ``test`` and
``arc-gen`` pairs with outputs. This script keeps those away from the solver and uses them
to grade it.

For each task:

    chosen     the program ``synthesize_program`` returns (the first candidate that fits train)
    pool       the candidates that fit train: the program of each bespoke solver, every
               move program of the move search (depth 1 and 2), and the first fit of
               each named family

    solved     the chosen program is right on every held-out pair
    misranked  the chosen program is wrong, and another program in the pool is right
    missing    no program in the pool is right on every held-out pair
               (either nothing fits train, or programs fit train and none generalizes)
    ungraded   the task file has no held-out pair, so there is nothing to grade

A misranked task is fixed by changing the order. A missing task needs a new program family.

Limit of the pool: a named family and a bespoke solver each return one program. A second
parameter choice inside one family that also fits train is not in the pool.

Control: ``--control`` grades each chosen program against the held-out pairs of the next
task. A grader that can fail must report almost nothing solved there.

    python scripts/benchmark/neurogolf_miss_split.py --tasks C:/dev/neurogolf/data --out report.json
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

from neurogolf import solver as solver_module  # noqa: E402
from neurogolf.arc_io import ARCExample, ARCTask, load_arc_task  # noqa: E402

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


def candidate_pool(task) -> list[tuple[str, str, int, object]]:
    """The solver's own list of candidates that fit train: (route, name, position in its route, program)."""

    return [
        (route, solution.family, position, solution.program)
        for route, position, solution in solver_module.train_fitting_candidates(task)
    ]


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
    pool = candidate_pool(task)
    row["pool_size"] = len(pool)
    if chosen is not None:
        row["chosen"] = chosen.family
    if not pairs:
        # An empty check would pass every program.
        row["class"] = "ungraded"
        row["seconds"] = round(time.perf_counter() - started, 3)
        return row, (chosen.program if chosen is not None else None)
    if chosen is not None:
        right = count_right(chosen.program, pairs, stop_at_first_wrong=False)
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

    Three results per task: the program without the gate, whether the gate refuses
    it, and the program the gate returns in its place (another train-fitting
    candidate that is right on every validation pair), if there is one.
    """

    rows: list[dict[str, object]] = []
    for path in paths:
        raw = json.loads(path.read_text(encoding="utf-8"))
        generated = [
            (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
            for example in raw.get("arc-gen", [])
            if "output" in example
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
        task = load_arc_task(path)
        try:
            chosen = solver_module.synthesize_program(task)
        except ValueError:
            chosen = None
        if chosen is not None:
            failed, _ = solver_module.failed_validation_pairs(chosen.program, validation)
            row["chosen"] = chosen.family
            # A task with no graded pair has no grade, and a task with no validation pair has
            # no gate. An empty check would pass every program.
            row["right_on_graded"] = (
                count_right(chosen.program, graded, stop_at_first_wrong=True) == len(graded) if graded else None
            )
            row["passes_gate"] = failed == 0 if validation else None
            if validation and failed:
                try:
                    replacement = solver_module.synthesize_program(task, validation_pairs=validation)
                except ValueError:
                    replacement = None
                if replacement is not None:
                    row["replacement"] = replacement.family
                    row["replacement_right_on_graded"] = (
                        count_right(replacement.program, graded, stop_at_first_wrong=True) == len(graded)
                        if graded
                        else None
                    )
        rows.append(row)
    return {**gate_tally(rows, gate_pairs), "rows": rows}


def split_extra_pairs(path: Path, count: int, offset: int = 0):
    """Split a task file's labelled pairs outside ``train`` into (extra, graded).

    ``extra`` is ``count`` arc-gen pairs starting at ``offset``. ``graded`` is the test
    pairs and the other arc-gen pairs, without any pair whose input repeats a train
    or extra input.
    """

    raw = json.loads(path.read_text(encoding="utf-8"))
    generated = [
        (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
        for example in raw.get("arc-gen", [])
        if "output" in example
    ]
    extra = generated[offset : offset + count]
    seen = {_grid_key(grid) for grid, _ in extra}
    seen |= {_grid_key(np.asarray(example["input"], dtype=np.int64)) for example in raw.get("train", [])}
    graded = [
        (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
        for example in raw.get("test", [])
        if "output" in example
    ]
    graded += generated[:offset] + generated[offset + count :]
    return extra, [pair for pair in graded if _grid_key(pair[0]) not in seen]


FIT_ARMS = ("train_only", "validate", "fit", "fit_then_validate")


def _with_more_train(task: ARCTask, pairs) -> ARCTask:
    return ARCTask(
        task_id=task.task_id,
        train=task.train + tuple(ARCExample(input=grid, output=expected) for grid, expected in pairs),
        test_inputs=task.test_inputs,
        source_path=task.source_path,
    )


def fit_effect(paths: list[Path], fit_pairs: int, offset: int = 0) -> dict[str, object]:
    """Compare four uses of the same extra labelled pairs, graded on the same other pairs.

    train_only         the solver reads ``train``; the extra pairs are not used
    validate           the solver reads ``train``; the extra pairs are its validation pairs
    fit                the solver reads ``train`` and the extra pairs as one fit set
    fit_then_validate  the solver reads ``train`` and the first half of the extra pairs;
                       the second half are its validation pairs

    A program is right when it is right on every graded pair of its task.
    """

    rows: list[dict[str, object]] = []
    started = time.perf_counter()
    for index, path in enumerate(paths):
        extra, graded = split_extra_pairs(path, fit_pairs, offset)
        task = load_arc_task(path)
        row: dict[str, object] = {"task": task.task_id, "extra_pairs": len(extra), "graded_pairs": len(graded)}
        solutions: dict[str, object] = {}
        try:
            solutions["train_only"] = solver_module.synthesize_program(task)
        except ValueError:
            solutions["train_only"] = None
        if extra:
            first = solutions["train_only"]
            if first is not None and solver_module.failed_validation_pairs(first.program, extra)[0] == 0:
                solutions["validate"] = first
            elif first is not None:
                try:
                    solutions["validate"] = solver_module.synthesize_program(task, validation_pairs=extra)
                except ValueError:
                    solutions["validate"] = None
            else:
                solutions["validate"] = None
            try:
                solutions["fit"] = solver_module.synthesize_program(_with_more_train(task, extra))
            except ValueError:
                solutions["fit"] = None
            half = len(extra) // 2
            if half:
                try:
                    solutions["fit_then_validate"] = solver_module.synthesize_program(
                        _with_more_train(task, extra[:half]), validation_pairs=extra[half:]
                    )
                except ValueError:
                    solutions["fit_then_validate"] = None
        for arm, solution in solutions.items():
            if solution is None:
                continue
            row[arm] = solution.family
            # A task with no graded pair has no grade. An empty check would pass every program.
            row[f"{arm}_right"] = (
                count_right(solution.program, graded, stop_at_first_wrong=True) == len(graded) if graded else None
            )
        rows.append(row)
        if (index + 1) % 25 == 0:
            print(
                f"  {index + 1}/{len(paths)} tasks, {time.perf_counter() - started:.0f}s", file=sys.stderr, flush=True
            )
    return {**fit_tally(rows, fit_pairs, offset), "rows": rows}


def fit_tally(rows: list[dict[str, object]], fit_pairs: int, offset: int) -> dict[str, object]:
    """Count returned and right programs per arm, over the tasks that have an extra pair and a graded pair."""

    usable = [row for row in rows if row["extra_pairs"] and row["graded_pairs"]]
    arms = {
        arm: {
            "returned": sum(1 for row in usable if arm in row),
            "right": sum(1 for row in usable if row.get(f"{arm}_right")),
        }
        for arm in FIT_ARMS
    }
    return {
        "schema": "scbe.neurogolf-fit-pairs.v1",
        "tasks": len(rows),
        "tasks_with_an_extra_pair_and_a_graded_pair": len(usable),
        "extra_pairs_per_task": fit_pairs,
        "extra_pairs_offset": offset,
        "graded_pairs": sum(int(row["graded_pairs"]) for row in usable),
        "arms": arms,
        "right_in_fit_only": sorted(
            str(row["task"]) for row in usable if row.get("fit_right") and not row.get("validate_right")
        ),
        "right_in_validate_only": sorted(
            str(row["task"]) for row in usable if row.get("validate_right") and not row.get("fit_right")
        ),
        "right_in_fit_and_lost_by_fit_then_validate": sorted(
            str(row["task"]) for row in usable if row.get("fit_right") and not row.get("fit_then_validate_right")
        ),
        "wrong_programs_of_fit_then_validate": sorted(
            str(row["task"]) for row in usable if "fit_then_validate" in row and not row.get("fit_then_validate_right")
        ),
    }


def gate_tally(rows: list[dict[str, object]], gate_pairs: int) -> dict[str, object]:
    """Count the gate's effect over the returned programs that have a validation pair and a graded pair."""

    returned = [row for row in rows if "chosen" in row]
    gated = [row for row in returned if row["passes_gate"] is not None]
    graded = [row for row in gated if row["graded_pairs"] and row["right_on_graded"] is not None]
    kept = [row for row in graded if row["passes_gate"]]
    refused = [row for row in graded if not row["passes_gate"]]
    replaced = [row for row in refused if "replacement" in row]
    replaced_right = sum(1 for row in replaced if row["replacement_right_on_graded"])
    kept_right = sum(1 for row in kept if row["right_on_graded"])
    return {
        "schema": "scbe.neurogolf-validation-gate.v1",
        "tasks": len(rows),
        "gate_pairs_per_task": gate_pairs,
        "graded_pairs": sum(int(row["graded_pairs"]) for row in rows),
        "returned_programs": len(returned),
        "returned_programs_without_a_validation_pair": len(returned) - len(gated),
        "returned_programs_without_a_graded_pair": len(gated) - len(graded),
        "without_gate": {"returned": len(graded), "right": sum(1 for row in graded if row["right_on_graded"])},
        # "gate_refuse_only": the gate keeps or refuses the first candidate. "with_gate": what
        # synthesize_program returns, which is the first candidate or its replacement.
        "gate_refuse_only": {"returned": len(kept), "right": kept_right},
        "with_gate": {"returned": len(kept) + len(replaced), "right": kept_right + replaced_right},
        # A refused program is wrong on a validation pair. "right_on_every_graded_pair" counts the
        # refused programs whose errors all fell on validation pairs.
        "refused": {
            "programs": len(refused),
            "right_on_every_graded_pair": sum(1 for row in refused if row["right_on_graded"]),
        },
        "replaced": {"programs": len(replaced), "right_on_every_graded_pair": replaced_right},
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
    parser.add_argument(
        "--fit-pairs",
        type=int,
        default=0,
        help="compare train only, validate and fit: N arc-gen pairs are the extra pairs of each task",
    )
    parser.add_argument(
        "--pair-offset", type=int, default=0, help="with --fit-pairs: start the extra pairs at this arc-gen index"
    )
    args = parser.parse_args()

    paths = sorted(args.tasks.glob("task*.json"))
    if args.first > 0:
        paths = paths[: args.first]
    if not paths:
        print("no task files found", file=sys.stderr)
        return 2

    if args.fit_pairs > 0:
        fit_report = fit_effect(paths, args.fit_pairs, max(0, args.pair_offset))
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(fit_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({key: value for key, value in fit_report.items() if key != "rows"}, indent=2, sort_keys=True))
        return 0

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
    misses = len(rows) - counts.get("solved", 0) - counts.get("ungraded", 0)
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
    if args.control and len(paths) < 2:
        # With one task the next task is the same task.
        report["control_next_task"] = None
        print("control skipped: it needs at least two tasks", file=sys.stderr)
    elif args.control:
        shifted = 0
        graded_programs = 0
        for index, program in enumerate(programs):
            other = held_out_pairs(paths[(index + 1) % len(paths)], args.max_held_out)
            if program is None or not other:
                continue
            graded_programs += 1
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
