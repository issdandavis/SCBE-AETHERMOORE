"""Post-hoc controlled development evaluation for the auxiliary-density sieve.

The inspected 31-request benchmark is reused only to reject or refine this
candidate. It cannot authorize promotion. Matched-random controls suppress the
same number of matched non-lexical query features in each view as the density
sieve, with deterministic hash ordering for three seeds.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from python.scbe.prime_token_benchmark import (
    _macro_source_metrics,
    _metrics,
    _paired_gate,
    _rank,
    _validate_queries,
    load_benchmark,
)
from python.scbe.prime_token_catalog import (
    AUXILIARY_DENSITY_LIMIT,
    VIEW_NAMES,
    search_goal,
    sha256_file,
)


SCHEMA = "scbe.prime-token-selective-sieve-development.v1"
CONTROL_SEEDS = (11, 29, 47)


def _hash_order(seed: int, view_name: str, feature_key: str) -> str:
    return sha256(f"{seed}|{view_name}|{feature_key}".encode("utf-8")).hexdigest()


def _matched_random_suppressions(
    receipt: Mapping[str, Any], seed: int
) -> dict[str, list[str]]:
    sieve = receipt["selectivity_sieve"]
    inventory = sieve["matched_query_auxiliary_features"]
    counts = {
        view_name: len(features)
        for view_name, features in sieve["suppressed_query_features"].items()
    }
    selected = {}
    for view_name, features in inventory.items():
        count = counts.get(view_name, 0)
        ordered = sorted(
            features,
            key=lambda feature_key: (_hash_order(seed, view_name, feature_key), feature_key),
        )
        selected[view_name] = ordered[:count]
    return selected


def _outcome(query: Mapping[str, Any], receipt: Mapping[str, Any]) -> dict[str, Any]:
    rank = _rank(receipt["results"], query["relevant_source_uri"])
    return {
        "query_id": query["id"],
        "relevant_source_uri": query["relevant_source_uri"],
        "rank": rank,
        "reciprocal_rank": 0.0 if rank is None else 1.0 / rank,
        "search_id": receipt["search_id"],
        "suppressed_feature_count": receipt["selectivity_sieve"][
            "suppressed_feature_count"
        ],
    }


def _run(
    queries: Sequence[Mapping[str, Any]],
    catalog: Path,
    *,
    mode: str,
    seed: int = 0,
) -> dict[str, Any]:
    outcomes = []
    matched_counts = []
    for query in queries:
        kwargs: dict[str, Any] = {"limit": 20}
        if mode in {"selective", "shuffled", "matched_random"}:
            candidate = search_goal(
                catalog,
                query["query"],
                limit=20,
                max_auxiliary_section_coverage=AUXILIARY_DENSITY_LIMIT,
            )
            if mode == "selective":
                receipt = candidate
            elif mode == "shuffled":
                receipt = search_goal(
                    catalog,
                    query["query"],
                    limit=20,
                    control="shuffled",
                    control_seed=seed,
                    max_auxiliary_section_coverage=AUXILIARY_DENSITY_LIMIT,
                )
            else:
                forced = _matched_random_suppressions(candidate, seed)
                receipt = search_goal(
                    catalog,
                    query["query"],
                    limit=20,
                    forced_auxiliary_suppressions=forced,
                )
                matched_counts.append(
                    sum(len(features) for features in forced.values())
                    == candidate["selectivity_sieve"]["suppressed_feature_count"]
                )
        elif mode == "lexical_only":
            receipt = search_goal(
                catalog,
                query["query"],
                ablate_views=[view for view in VIEW_NAMES if view != "lexical"],
                **kwargs,
            )
        elif mode == "no_intervention":
            receipt = search_goal(
                catalog,
                query["query"],
                ablate_views=["five_w", "prime", "source"],
                **kwargs,
            )
        elif mode == "unsieved_full":
            receipt = search_goal(catalog, query["query"], **kwargs)
        else:
            raise ValueError(f"unknown mode: {mode}")
        outcomes.append(_outcome(query, receipt))
    return {
        "mode": mode,
        "seed": seed,
        "metrics": _metrics(outcomes),
        "macro_source_metrics": _macro_source_metrics(outcomes),
        "matched_suppression_counts": all(matched_counts) if matched_counts else None,
        "outcomes": outcomes,
    }


def _reciprocal(run: Mapping[str, Any]) -> list[float]:
    return [float(row["reciprocal_rank"]) for row in run["outcomes"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v3-result", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        raise FileExistsError(f"refusing to overwrite evaluation: {args.output}")
    frozen = json.loads(args.v3_result.read_text(encoding="utf-8-sig"))
    benchmark, benchmark_hash = load_benchmark(args.benchmark)
    catalog = Path(frozen["catalog"]).resolve()
    if sha256_file(catalog) != frozen["catalog_sha256"]:
        raise RuntimeError("catalog hash differs from frozen result")
    if benchmark_hash != frozen["benchmark_sha256"]:
        raise RuntimeError("benchmark hash differs from frozen result")
    queries = _validate_queries(catalog, benchmark)

    arms: dict[str, list[dict[str, Any]]] = {
        "selective": [_run(queries, catalog, mode="selective")],
        "unsieved_full": [_run(queries, catalog, mode="unsieved_full")],
        "lexical_only": [_run(queries, catalog, mode="lexical_only")],
        "no_intervention": [_run(queries, catalog, mode="no_intervention")],
        "shuffled_binding": [
            _run(queries, catalog, mode="shuffled", seed=seed)
            for seed in CONTROL_SEEDS
        ],
        "matched_random_suppression": [
            _run(queries, catalog, mode="matched_random", seed=seed)
            for seed in CONTROL_SEEDS
        ],
    }
    candidate = _reciprocal(arms["selective"][0])
    gates = {}
    for arm_name in ("unsieved_full", "lexical_only", "no_intervention"):
        gates[arm_name] = _paired_gate(candidate, _reciprocal(arms[arm_name][0]))
    for arm_name in ("shuffled_binding", "matched_random_suppression"):
        for run in arms[arm_name]:
            gates[f"{arm_name}_seed_{run['seed']}"] = _paired_gate(
                candidate, _reciprocal(run)
            )

    all_counts_matched = all(
        bool(run["matched_suppression_counts"])
        for run in arms["matched_random_suppression"]
    )
    all_gates_pass = all(
        bool(gate["passes_two_pooled_sd"]) for gate in gates.values()
    )
    payload = {
        "schema": SCHEMA,
        "status": (
            "POST_HOC_ALL_GATES_PASS_NO_PROMOTION"
            if all_gates_pass and all_counts_matched
            else "POST_HOC_NO_GAIN"
        ),
        "catalog": str(catalog),
        "catalog_sha256": frozen["catalog_sha256"],
        "benchmark": str(args.benchmark.resolve()),
        "benchmark_sha256": benchmark_hash,
        "query_count": len(queries),
        "density_limit": AUXILIARY_DENSITY_LIMIT,
        "control_seeds": list(CONTROL_SEEDS),
        "all_matched_random_suppression_counts_equal": all_counts_matched,
        "arms": arms,
        "gates": gates,
        "promotion": "NONE",
        "partial_unfreeze": "NONE",
        "claim_boundary": (
            "The requests were already inspected while deriving this sieve. This is "
            "development evidence that may reject or freeze a candidate, but cannot "
            "establish prospective capability, change weights, or authorize promotion."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "status": payload["status"],
                "candidate_metrics": arms["selective"][0]["metrics"],
                "all_matched_random_suppression_counts_equal": all_counts_matched,
                "gates": gates,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
