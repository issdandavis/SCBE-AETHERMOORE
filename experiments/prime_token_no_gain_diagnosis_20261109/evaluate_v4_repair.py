"""Evaluate the output-limit repair without treating reused requests as a holdout.

The frozen v3 result used the canonical result limit of 20, whose topology
frontier happened to contain 200 sections.  V4 fixes that budget at 200 so the
same graph is used for every output limit.  This script verifies that the repair
retains the canonical v3 ranks while re-running lexical, no-intervention, and
three shuffled-binding controls.  It never writes model weights or promotion
pointers.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from python.scbe.prime_token_benchmark import evaluate_catalog, load_benchmark
from python.scbe.prime_token_catalog import ALGORITHM_REVISION


SCHEMA = "scbe.prime-token-v4-repair-evaluation.v1"


def sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ranks(run: Mapping[str, Any]) -> list[int | None]:
    return [row["rank"] for row in run["outcomes"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v3-result", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        raise FileExistsError(f"refusing to overwrite evaluation: {args.output}")
    v3 = json.loads(args.v3_result.read_text(encoding="utf-8-sig"))
    benchmark, benchmark_hash = load_benchmark(args.benchmark)
    catalog = Path(v3["catalog"]).resolve()
    if sha256_file(catalog) != v3["catalog_sha256"]:
        raise RuntimeError("catalog hash differs from frozen v3 result")
    if benchmark_hash != v3["benchmark_sha256"]:
        raise RuntimeError("benchmark hash differs from frozen v3 result")
    if int(v3["result_limit"]) != 20:
        raise RuntimeError("v3 canonical comparison requires result_limit=20")
    if ALGORITHM_REVISION != "six-view-topology-v4":
        raise RuntimeError(f"unexpected candidate revision: {ALGORITHM_REVISION}")

    v4 = evaluate_catalog(
        catalog,
        benchmark,
        benchmark_sha256=benchmark_hash,
        control_seeds=tuple(int(seed) for seed in v3["control_seeds"]),
        limit=20,
    )
    comparisons: dict[str, list[dict[str, Any]]] = {}
    all_ranks_identical = True
    for arm_name, v4_runs in v4["arms"].items():
        v3_runs = v3["arms"][arm_name]
        arm_rows = []
        for v3_run, v4_run in zip(v3_runs, v4_runs, strict=True):
            identical = ranks(v3_run) == ranks(v4_run)
            all_ranks_identical &= identical
            arm_rows.append(
                {
                    "control_seed": v4_run["control_seed"],
                    "ranks_identical": identical,
                    "v3_metrics": v3_run["metrics"],
                    "v4_metrics": v4_run["metrics"],
                }
            )
        comparisons[arm_name] = arm_rows

    payload = {
        "schema": SCHEMA,
        "status": "REPAIR_PASS" if all_ranks_identical else "REPAIR_REGRESSION",
        "v3_result": str(args.v3_result.resolve()),
        "v3_result_sha256": sha256_file(args.v3_result),
        "benchmark": str(args.benchmark.resolve()),
        "benchmark_sha256": benchmark_hash,
        "catalog": str(catalog),
        "catalog_sha256": v3["catalog_sha256"],
        "v3_algorithm_revision": v3["algorithm_revision"],
        "v4_algorithm_revision": v4["algorithm_revision"],
        "canonical_limit": 20,
        "all_arm_ranks_identical": all_ranks_identical,
        "arm_comparisons": comparisons,
        "v4_status": v4["status"],
        "v4_gates": v4["gates"],
        "promotion": "NONE",
        "partial_unfreeze": "NONE",
        "claim_boundary": (
            "Post-hoc repair replay on requests already inspected during diagnosis. "
            "It proves canonical rank preservation and control execution only; it "
            "cannot establish prospective capability or authorize route promotion."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0 if all_ranks_identical else 1


if __name__ == "__main__":
    raise SystemExit(main())
