#!/usr/bin/env python3
"""How many NeuroGolf tasks does a worm-sight tree get right on pairs it has not read?

    python scripts/benchmark/neurogolf_worm_sight_probe.py --tasks C:/dev/neurogolf/data --out report.json

The tree is ``neurogolf.worm_sight``: a per-cell decision tree over what a worm
sees along the 8 headings. It is for tasks whose output has the size of the input.

For every task file the labelled pairs outside ``train`` are cut in three:

    extra   the first ``--extra`` arc-gen pairs: the fit may read these
    dev     the next ``--dev`` arc-gen pairs: graded, and shown on every run
    final   the test pairs and every other arc-gen pair: graded on every run,
            shown only with ``--show-final``

A graded pair whose input repeats a train or extra input is dropped. Choose
features and limits on ``dev``. Look at ``final`` once, at the end.

A set is a feature set of ``neurogolf.worm_sight``; ``+copy`` turns the copy
leaves on. ``near`` (the 3x3 neighbourhood, fixed-color leaves) is the control.
``a>b`` is a chain: fit ``a``, and fit ``b`` only when ``a`` gives no tree. ``b:11``
gives that link its own node limit. ``solver`` is the rule the solver uses
(``neurogolf.solver.choose_sight_tree``, with its own node limits, not ``--max-nodes``).
Arms for each set:

    train       fit on train
    fit         fit on train + extra
    fit_val     fit on train + the first half of extra; returned only if it is
                right on every pair of the second half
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

from neurogolf.worm_sight import SightTree, fit_sight_tree  # noqa: E402

ARMS = ("train", "fit", "fit_val")
DEFAULT_SETS = "near,full+copy"
Pair = tuple[np.ndarray, np.ndarray]


def pairs_of(raw: dict, key: str) -> list[Pair]:
    return [
        (np.asarray(example["input"], dtype=np.int64), np.asarray(example["output"], dtype=np.int64))
        for example in raw.get(key, [])
        if "output" in example
    ]


def _grid_key(grid: np.ndarray) -> tuple[tuple[int, ...], bytes]:
    return (grid.shape, grid.tobytes())


def split_pairs(path: Path, extra_count: int, dev_count: int) -> tuple[list[Pair], list[Pair], list[Pair], list[Pair]]:
    """(train, extra, dev, final) of a task file. ``dev`` and ``final`` hold no input the fit may read."""

    raw = json.loads(path.read_text(encoding="utf-8"))
    train, test, generated = pairs_of(raw, "train"), pairs_of(raw, "test"), pairs_of(raw, "arc-gen")
    extra = generated[:extra_count]
    seen = {_grid_key(grid) for grid, _ in train} | {_grid_key(grid) for grid, _ in extra}
    dev = [pair for pair in generated[extra_count : extra_count + dev_count] if _grid_key(pair[0]) not in seen]
    final = [pair for pair in test + generated[extra_count + dev_count :] if _grid_key(pair[0]) not in seen]
    return train, extra, dev, final


def right_on(tree: SightTree, pairs: list[Pair]) -> int:
    """Count of pairs the tree gets exactly right."""

    right = 0
    for grid, expected in pairs:
        try:
            out = tree.apply(grid)
        except Exception:  # noqa: BLE001 - a tree that raises on a grid is wrong on it
            continue
        right += bool(out.shape == expected.shape and np.array_equal(out, expected))
    return right


def fit_set(pairs: list[Pair], name: str, max_nodes: int) -> SightTree | None:
    """Fit a set such as ``near``, ``full+copy``, the chain ``wide>all:11+copy`` or ``solver``."""

    if name == "solver":
        from neurogolf.solver import choose_sight_tree  # the solver module is large: load it only for this set

        return choose_sight_tree(pairs)
    chain, _, flag = name.partition("+")
    for link in chain.split(">"):
        feature_set, _, limit = link.partition(":")
        tree = fit_sight_tree(pairs, feature_set, copy=flag == "copy", max_nodes=int(limit) if limit else max_nodes)
        if tree is not None:
            return tree
    return None


def probe_task(
    path: Path, sets: tuple[str, ...], extra_count: int, dev_count: int, max_nodes: int
) -> dict[str, object]:
    train, extra, dev, final = split_pairs(path, extra_count, dev_count)
    same_size = all(grid.shape == target.shape for grid, target in train)
    row: dict[str, object] = {
        "task": path.stem,
        "same_size": same_size,
        "extra_pairs": len(extra),
        "dev_pairs": len(dev),
        "final_pairs": len(final),
    }
    # With no dev pair or no final pair there is nothing to grade. An empty check would pass every tree.
    if not same_size or not dev or not final:
        return row
    half = len(extra) // 2
    for name in sets:
        for arm in ARMS:
            if arm != "train" and len(extra) < 2:
                continue
            if arm == "train":
                tree = fit_set(train, name, max_nodes)
            elif arm == "fit":
                tree = fit_set(train + extra, name, max_nodes)
            else:
                tree = fit_set(train + extra[:half], name, max_nodes)
                if tree is not None and right_on(tree, extra[half:]) != len(extra) - half:
                    tree = None
            if tree is None:
                continue
            dev_right, final_right = right_on(tree, dev), right_on(tree, final)
            row[f"{name}_{arm}"] = {
                "feature_set": tree.feature_set,
                "nodes": len(tree.nodes),
                "dev_right": dev_right,
                "final_right": final_right,
                "dev_all": dev_right == len(dev),
                "final_all": final_right == len(final),
            }
    return row


def summarize(rows: list[dict[str, object]], sets: tuple[str, ...], show_final: bool) -> dict[str, object]:
    arms: dict[str, dict[str, object]] = {}
    for name in sets:
        for arm in ARMS:
            key = f"{name}_{arm}"
            got = [row for row in rows if key in row]
            entry: dict[str, object] = {
                "returned": len(got),
                "right_dev": sum(1 for row in got if row[key]["dev_all"]),
                "right_dev_tasks": sorted(str(row["task"]) for row in got if row[key]["dev_all"]),
            }
            if show_final:
                entry["right_final"] = sum(1 for row in got if row[key]["final_all"])
                entry["right_dev_and_final"] = sum(1 for row in got if row[key]["dev_all"] and row[key]["final_all"])
            arms[key] = entry
    return {
        "schema": "scbe.neurogolf-worm-sight-probe.v1",
        "tasks": len(rows),
        "tasks_with_same_size_train": sum(1 for row in rows if row["same_size"]),
        "dev_pairs": sum(int(row["dev_pairs"]) for row in rows if row["same_size"]),
        "final_pairs": sum(int(row["final_pairs"]) for row in rows if row["same_size"]),
        "final_shown": show_final,
        "arms": arms,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=Path, required=True, help="folder of task*.json files")
    parser.add_argument("--out", type=Path, default=None, help="write the full JSON report here")
    parser.add_argument("--first", type=int, default=0, help="probe only the first N tasks (0 = all)")
    parser.add_argument("--extra", type=int, default=20, help="arc-gen pairs the fit may read")
    parser.add_argument("--dev", type=int, default=100, help="arc-gen pairs graded on every run")
    parser.add_argument("--sets", default=DEFAULT_SETS, help="feature sets, comma separated; +copy for copy leaves")
    parser.add_argument("--max-nodes", type=int, default=4000, help="a tree with more nodes is not returned")
    parser.add_argument("--show-final", action="store_true", help="show the counts on the final pairs")
    args = parser.parse_args(argv)
    if args.extra < 0 or args.dev < 1 or args.max_nodes < 1:
        parser.error("--extra must be 0 or more, --dev and --max-nodes at least 1")

    paths = sorted(args.tasks.glob("task*.json"))
    if args.first > 0:
        paths = paths[: args.first]
    if not paths:
        print("no task files to probe", file=sys.stderr)
        return 2
    sets = tuple(name for name in args.sets.split(",") if name)

    rows = []
    began = time.perf_counter()
    for index, path in enumerate(paths):
        rows.append(probe_task(path, sets, args.extra, args.dev, args.max_nodes))
        if (index + 1) % 50 == 0:
            print(f"  {index + 1}/{len(paths)} tasks, {time.perf_counter() - began:.0f}s", file=sys.stderr, flush=True)
    summary = summarize(rows, sets, args.show_final)
    summary.update({"extra": args.extra, "dev": args.dev, "max_nodes": args.max_nodes})
    summary["seconds"] = round(time.perf_counter() - began, 1)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if not args.show_final:
            # The report on disk must not show what the screen hides.
            rows = [
                {
                    key: (
                        {k: v for k, v in value.items() if not k.startswith("final_")}
                        if isinstance(value, dict)
                        else value
                    )
                    for key, value in row.items()
                }
                for row in rows
            ]
        args.out.write_text(json.dumps({**summary, "rows": rows}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "rows"}, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
