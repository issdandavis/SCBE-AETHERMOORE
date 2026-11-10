"""Frozen aggregate contract for a future six-view topology-v4 evaluation.

This module does not open prospective labels. It upgrades the existing v4
catalog evaluator's per-request ledger with the controls and uncertainty gates
declared by ``PROSPECTIVE_V4_PREREGISTRATION.json``. The source-disjoint review
chain remains the admission authority; this module is only the post-admission
scoring contract.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
import math
from statistics import mean, stdev
from typing import Any

from python.scbe.prime_token_benchmark import MIN_CAPABILITY_QUERIES, evaluate_catalog


SCHEMA = "scbe.prime-token-topology-v4-prospective.v1"
ALGORITHM_REVISION = "six-view-topology-v4"
CANDIDATE_ARM = "full"
REQUIRED_SINGLE_RUN_CONTROLS = ("lexical_only", "no_intervention", "no_topology")
SHUFFLED_ARM = "shuffled_binding"
DEFAULT_CONTROL_SEEDS = (11, 29, 47)
UNCERTAINTY_MULTIPLIER = 2.0
MAX_SOURCE_REGRESSION = 0.05


def _paired_gate(candidate: Sequence[float], control: Sequence[float]) -> dict[str, Any]:
    """Return the frozen effect gate for paired reciprocal ranks."""
    if len(candidate) != len(control) or not candidate:
        raise ValueError("paired gate requires nonempty equal-length samples")
    differences = [left - right for left, right in zip(candidate, control, strict=True)]
    difference_mean = mean(differences)
    pooled_sd = math.sqrt(
        ((stdev(candidate) ** 2 if len(candidate) > 1 else 0.0)
         + (stdev(control) ** 2 if len(control) > 1 else 0.0)) / 2.0
    )
    paired_standard_error = (
        stdev(differences) / math.sqrt(len(differences))
        if len(differences) > 1 else 0.0
    )
    two_pooled_sd = 2.0 * pooled_sd
    finite_uncertainty = UNCERTAINTY_MULTIPLIER * paired_standard_error
    threshold = max(two_pooled_sd, finite_uncertainty)
    return {
        "sample_count": len(differences),
        "mean_difference": difference_mean,
        "pooled_sd": pooled_sd,
        "two_pooled_sd": two_pooled_sd,
        "paired_standard_error": paired_standard_error,
        "finite_evaluation_uncertainty": finite_uncertainty,
        "required_effect": threshold,
        "passes": difference_mean > threshold,
    }


def _validate_ledger(
    base_result: Mapping[str, Any], benchmark: Mapping[str, Any]
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    if base_result.get("algorithm_revision") != ALGORITHM_REVISION:
        raise ValueError("base result is not the frozen topology-v4 candidate")
    arms = base_result.get("arms")
    if not isinstance(arms, Mapping):
        raise ValueError("base result has no arm ledger")
    required = {CANDIDATE_ARM, *REQUIRED_SINGLE_RUN_CONTROLS, SHUFFLED_ARM}
    missing = sorted(required - set(arms))
    if missing:
        raise ValueError(f"base result is missing required arms: {missing}")

    benchmark_rows = benchmark.get("queries")
    if not isinstance(benchmark_rows, list) or not benchmark_rows:
        raise ValueError("benchmark has no queries")
    query_ids = [str(row["id"]) for row in benchmark_rows]
    strata_by_id = {
        str(row["id"]): str(row.get("review_stratum") or "")
        for row in benchmark_rows
    }
    normalized: dict[str, list[dict[str, Any]]] = {}
    for arm_name in required:
        runs = arms[arm_name]
        expected_runs = 3 if arm_name == SHUFFLED_ARM else 1
        if not isinstance(runs, list) or len(runs) != expected_runs:
            raise ValueError(f"{arm_name} must contain {expected_runs} run(s)")
        copied_runs = []
        for run in runs:
            outcomes = run.get("outcomes") if isinstance(run, Mapping) else None
            if not isinstance(outcomes, list):
                raise ValueError(f"{arm_name} run has no outcome ledger")
            if [str(row.get("query_id")) for row in outcomes] != query_ids:
                raise ValueError(f"{arm_name} query order differs from the benchmark")
            copied = dict(run)
            copied["outcomes"] = [
                {**dict(row), "review_stratum": strata_by_id[str(row["query_id"])]}
                for row in outcomes
            ]
            copied_runs.append(copied)
        normalized[arm_name] = copied_runs
    return normalized, query_ids


def apply_v4_contract(
    base_result: Mapping[str, Any],
    benchmark: Mapping[str, Any],
    *,
    control_seeds: Sequence[int] = DEFAULT_CONTROL_SEEDS,
) -> dict[str, Any]:
    """Apply the frozen v4 prospective gates to an untrusted raw arm ledger."""
    expected_seeds = [int(seed) for seed in control_seeds]
    if len(expected_seeds) < 3 or len(set(expected_seeds)) != len(expected_seeds):
        raise ValueError("at least three distinct control seeds are required")
    arms, query_ids = _validate_ledger(base_result, benchmark)
    actual_seeds = [int(run["control_seed"]) for run in arms[SHUFFLED_ARM]]
    if actual_seeds != expected_seeds:
        raise ValueError("shuffled-binding seeds differ from the frozen contract")

    candidate_rows = arms[CANDIDATE_ARM][0]["outcomes"]
    candidate_rr = [float(row["reciprocal_rank"]) for row in candidate_rows]
    gates: dict[str, Any] = {}
    for control_name in REQUIRED_SINGLE_RUN_CONTROLS:
        control_rr = [float(row["reciprocal_rank"]) for row in arms[control_name][0]["outcomes"]]
        gates[control_name] = _paired_gate(candidate_rr, control_rr)
    for run in arms[SHUFFLED_ARM]:
        seed = int(run["control_seed"])
        control_rr = [float(row["reciprocal_rank"]) for row in run["outcomes"]]
        gates[f"shuffled_binding_seed_{seed}"] = _paired_gate(candidate_rr, control_rr)

    lexical_rows = arms["lexical_only"][0]["outcomes"]
    candidate_by_source: dict[str, list[float]] = {}
    lexical_by_source: dict[str, list[float]] = {}
    for candidate, lexical in zip(candidate_rows, lexical_rows, strict=True):
        source = str(candidate["relevant_source_uri"])
        if str(lexical["relevant_source_uri"]) != source:
            raise ValueError("candidate and lexical ledgers disagree on source identity")
        candidate_by_source.setdefault(source, []).append(float(candidate["reciprocal_rank"]))
        lexical_by_source.setdefault(source, []).append(float(lexical["reciprocal_rank"]))
    source_deltas = {
        source: mean(candidate_by_source[source]) - mean(lexical_by_source[source])
        for source in sorted(candidate_by_source)
    }
    source_gate = {
        "improved_sources": sum(delta > 0 for delta in source_deltas.values()),
        "harmed_sources": sum(delta < 0 for delta in source_deltas.values()),
        "worst_source_delta": min(source_deltas.values(), default=0.0),
        "maximum_allowed_regression": MAX_SOURCE_REGRESSION,
        "per_source_delta": source_deltas,
    }
    source_gate["passes"] = (
        source_gate["improved_sources"] >= 3
        and source_gate["worst_source_delta"] >= -MAX_SOURCE_REGRESSION
    )

    source_counts = Counter(str(row["relevant_source_uri"]) for row in candidate_rows)
    strata = sorted({str(row["review_stratum"]) for row in candidate_rows if row.get("review_stratum")})
    max_source_share = max(source_counts.values(), default=0) / len(candidate_rows)
    diversity = {
        "topic_strata": strata,
        "topic_strata_count": len(strata),
        "relevant_source_count": len(source_counts),
        "max_relevant_source_share": max_source_share,
        "relevant_source_query_counts": dict(sorted(source_counts.items())),
    }
    underpowered = []
    if len(query_ids) < MIN_CAPABILITY_QUERIES:
        underpowered.append(
            f"{len(query_ids)} queries is below the preregistered "
            f"{MIN_CAPABILITY_QUERIES}-query capability floor"
        )
    if benchmark.get("query_provenance") != "independent_external":
        underpowered.append("queries are not independently authored external requests")
    if len(strata) < 3:
        underpowered.append("fewer than three reviewed topic strata")
    if len(source_counts) < 6:
        underpowered.append("fewer than six distinct relevant catalog sources")
    if max_source_share > 0.4:
        underpowered.append("one relevant source exceeds the 40-percent cap")

    all_gates_pass = all(bool(gate["passes"]) for gate in gates.values())
    status = (
        "UNDERPOWERED" if underpowered else
        "CANDIDATE_PASS" if all_gates_pass and bool(source_gate["passes"]) else
        "NO_GAIN"
    )
    return {
        **dict(base_result),
        "schema": SCHEMA,
        "status": status,
        "candidate_arm": CANDIDATE_ARM,
        "algorithm_revision": ALGORITHM_REVISION,
        "query_count": len(query_ids),
        "query_provenance": benchmark.get("query_provenance", "UNKNOWN"),
        "control_seeds": expected_seeds,
        "arms": {**dict(base_result["arms"]), **arms},
        "gates": gates,
        "source_change_gate": source_gate,
        "diversity": diversity,
        "underpowered_reasons": underpowered,
        "training_intake": "NOT_AUTHORIZED",
        "promotion": "NONE",
        "partial_unfreeze": "NONE",
        "claim_boundary": (
            "This is a deterministic source-disjoint retrieval evaluation. A pass cannot "
            "promote weights, tokenizers, package defaults, serving, or partial unfreeze."
        ),
    }


def evaluate_v4_prospective_catalog(
    database: str,
    benchmark: Mapping[str, Any],
    *,
    benchmark_sha256: str,
    control_seeds: Sequence[int] = DEFAULT_CONTROL_SEEDS,
    limit: int = 20,
) -> dict[str, Any]:
    """Run the existing frozen v4 search, then apply the prospective contract."""
    base_result = evaluate_catalog(
        database,
        benchmark,
        benchmark_sha256=benchmark_sha256,
        control_seeds=control_seeds,
        limit=limit,
    )
    return apply_v4_contract(base_result, benchmark, control_seeds=control_seeds)
