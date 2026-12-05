"""Probe: does the NeuroGolf move search miss programs because it is pruned?

The solver's move search starts from its top 12 moves (plus a few forced ones) and
composes a move only with the partners on its ``compose_with`` list, to depth 2.
This probe searches every move with every move, to depth 3, and grades the move
paths that fit ``train`` on the held-out pairs of the task file.

It answers one question about the tasks the solver does not solve: is a right move
program inside the move vocabulary and cut off by the pruning, or is it outside
the vocabulary?

Two move paths that give the same outputs on every train input are one state. The
search expands each state once. Every path that reaches the train outputs is then
graded on the held-out pairs.

    python scripts/benchmark/neurogolf_wide_move_probe.py --tasks C:/dev/neurogolf/data \
        --report docs/benchmarks/data/neurogolf_miss_split_2026-12-04.json --out probe.json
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

from neurogolf.arc_io import load_arc_task  # noqa: E402
from neurogolf.family_lattice import task_topology  # noqa: E402
from neurogolf.move_family import MOVE_REGISTRY, move_programs_fitting_train  # noqa: E402
from neurogolf.worm_moves import WORM_MOVES, paint_can_reach  # noqa: E402

HELD_OUT_KEYS = ("test", "arc-gen")
MAX_GRID_SIDE = 30
MAX_PATHS = 200

State = tuple[tuple[tuple[int, ...], bytes], ...]


def state_of(grids: list[np.ndarray]) -> State:
    return tuple((grid.shape, grid.tobytes()) for grid in grids)


def apply_to_all(move, grids: list[np.ndarray]) -> list[np.ndarray] | None:
    """Apply one move to every grid. None if the move raises or leaves the ARC grid size."""

    out = []
    for grid in grids:
        try:
            result = np.asarray(move.apply(grid))
        except Exception:  # noqa: BLE001 - a move that raises on a grid has no state
            return None
        if result.ndim != 2 or result.size == 0 or max(result.shape) > MAX_GRID_SIDE:
            return None
        out.append(result)
    return out


def search(
    inputs: list[np.ndarray], moves: list, max_depth: int, seconds: float, targets: list[np.ndarray] | None = None
):
    """Breadth-first search over states. Returns (depth of each state, parent edges, timed out).

    With ``targets``, a move marked ``monotone`` is skipped as the last move of a path
    from a state it cannot reach the targets from. No path to the targets is lost.
    """

    start = state_of(inputs)
    depth_of: dict[State, int] = {start: 0}
    parents: dict[State, list[tuple[State, str]]] = {}
    frontier = {start: inputs}
    began = time.perf_counter()
    for depth in range(1, max_depth + 1):
        following: dict[State, list[np.ndarray]] = {}
        last = depth == max_depth and targets is not None
        for state, grids in frontier.items():
            if time.perf_counter() - began > seconds:
                return depth_of, parents, True
            paint_reaches = paint_can_reach(grids, targets) if last else True
            for move in moves:
                if not paint_reaches and getattr(move, "monotone", False):
                    continue
                result = apply_to_all(move, grids)
                if result is None:
                    continue
                reached = state_of(result)
                if reached == state:
                    continue
                parents.setdefault(reached, []).append((state, move.name))
                if reached not in depth_of:
                    depth_of[reached] = depth
                    following[reached] = result
        frontier = following
        if not frontier:
            break
    return depth_of, parents, False


def paths_to(target: State, start: State, parents: dict, max_depth: int) -> list[tuple[str, ...]]:
    """Move paths from the start state to the target state, shortest first, at most MAX_PATHS."""

    found: set[tuple[str, ...]] = set()
    stack: list[tuple[State, tuple[str, ...]]] = [(target, ())]
    while stack and len(found) < MAX_PATHS:
        state, suffix = stack.pop()
        if state == start and suffix:
            found.add(suffix)
        if len(suffix) >= max_depth:
            continue
        for parent, move_name in parents.get(state, ()):
            stack.append((parent, (move_name,) + suffix))
    return sorted(found, key=lambda path: (len(path), path))


def vocabulary(worms: bool) -> dict[str, object]:
    """The moves of the search by name: the solver's move registry, and the worm moves if asked."""

    moves: dict[str, object] = dict(MOVE_REGISTRY)
    if worms:
        moves.update({move.name: move for move in WORM_MOVES})
    return moves


def path_is_right(
    path: tuple[str, ...], pairs: list[tuple[np.ndarray, np.ndarray]], moves: dict[str, object] | None = None
) -> bool:
    moves = MOVE_REGISTRY if moves is None else moves
    for grid, expected in pairs:
        out = grid
        try:
            for name in path:
                out = np.asarray(moves[name].apply(out))
        except Exception:  # noqa: BLE001 - a path that raises on a grid is wrong on it
            return False
        if out.shape != expected.shape or not np.array_equal(out, expected):
            return False
    return True


def held_out_pairs(path: Path) -> list[tuple[np.ndarray, np.ndarray]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
        for key in HELD_OUT_KEYS
        for example in raw.get(key, [])
        if "output" in example
    ]


def probe_task(path: Path, max_depth: int, seconds: float, worms: bool = False) -> dict[str, object]:
    task = load_arc_task(path)
    held = held_out_pairs(path)
    inputs = [example.input for example in task.train]
    outputs = [example.output for example in task.train]
    start = state_of(inputs)
    target = state_of(outputs)
    moves = vocabulary(worms)
    began = time.perf_counter()
    depth_of, parents, timed_out = search(inputs, list(moves.values()), max_depth, seconds, outputs)
    row: dict[str, object] = {
        "task": task.task_id,
        "states": len(depth_of),
        "timed_out": timed_out,
        "held_out_pairs": len(held),
    }
    if target in depth_of and target != start:
        paths = paths_to(target, start, parents, max_depth)
        # With no held-out pair there is nothing to grade. An empty check would pass every path.
        right = [candidate for candidate in paths if held and path_is_right(candidate, held, moves)]
        row["fits_train_depth"] = depth_of[target]
        row["paths_fitting_train"] = len(paths)
        row["right"] = bool(right) if held else None
        row["right_paths"] = ["+".join(candidate) for candidate in right[:5]]
        # True when every right path holds a worm move: the registry alone does not reach it.
        row["right_needs_a_worm"] = bool(right) and all(
            any(name not in MOVE_REGISTRY for name in candidate) for candidate in right
        )
        try:
            pruned = move_programs_fitting_train(task, task_topology(task), top_k=12, max_depth=2)
        except Exception:  # noqa: BLE001
            pruned = []
        row["pruned_search_fits_train"] = bool(pruned)
    row["seconds"] = round(time.perf_counter() - began, 2)
    return row


def summarize(rows: list[dict[str, object]], max_depth: int, worms: bool = False) -> dict[str, object]:
    fits = [row for row in rows if "fits_train_depth" in row]
    return {
        "schema": "scbe.neurogolf-wide-move-probe.v2",
        "tasks_probed": len(rows),
        "moves": len(vocabulary(worms)),
        "worm_moves": len(WORM_MOVES) if worms else 0,
        "max_depth": max_depth,
        "tasks_right_only_with_a_worm_move": sorted(
            str(row["task"]) for row in fits if row["right"] and row["right_needs_a_worm"]
        ),
        "first_right_path": {str(row["task"]): row["right_paths"][0] for row in fits if row["right"]},
        "timed_out": sum(1 for row in rows if row["timed_out"]),
        "tasks_where_a_move_path_fits_train": len(fits),
        "of_those_the_pruned_search_also_fits_train": sum(1 for row in fits if row["pruned_search_fits_train"]),
        "tasks_where_a_move_path_is_right_on_every_held_out_pair": sorted(
            str(row["task"]) for row in fits if row["right"]
        ),
        "fits_by_depth": {
            str(depth): sum(1 for row in fits if row["fits_train_depth"] == depth) for depth in range(1, max_depth + 1)
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=Path, required=True, help="folder of task*.json files")
    parser.add_argument(
        "--report", type=Path, default=None, help="a miss-split report: probe only the tasks it does not list as solved"
    )
    parser.add_argument("--out", type=Path, default=None, help="write the full JSON report here")
    parser.add_argument("--first", type=int, default=0, help="probe only the first N tasks (0 = all)")
    parser.add_argument("--max-depth", type=int, default=3, help="longest move path to search")
    parser.add_argument("--seconds-per-task", type=float, default=30.0, help="stop expanding a task after this long")
    parser.add_argument(
        "--worms", action="store_true", help="add the worm moves (neurogolf.worm_moves) to the vocabulary"
    )
    args = parser.parse_args(argv)
    if args.max_depth < 1:
        parser.error("--max-depth must be at least 1")

    paths = sorted(args.tasks.glob("task*.json"))
    if args.report is not None:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        unsolved = {row["task"] for row in report["rows"] if row["class"] != "solved"}
        paths = [path for path in paths if path.stem in unsolved]
    if args.first > 0:
        paths = paths[: args.first]
    if not paths:
        print("no task files to probe", file=sys.stderr)
        return 2

    rows = []
    began = time.perf_counter()
    for index, path in enumerate(paths):
        rows.append(probe_task(path, args.max_depth, args.seconds_per_task, args.worms))
        if (index + 1) % 25 == 0:
            print(f"  {index + 1}/{len(paths)} tasks, {time.perf_counter() - began:.0f}s", file=sys.stderr, flush=True)
    summary = summarize(rows, args.max_depth, args.worms)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({**summary, "rows": rows}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
