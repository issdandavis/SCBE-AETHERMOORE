"""Independently recompute v4 prospective aggregates from raw request rows."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Mapping, Sequence
import json
import math
from pathlib import Path
from statistics import mean, stdev
from typing import Any


SCHEMA = "scbe.prime-token-topology-v4-prospective.v1"
EXPECTED_REVISION = "six-view-topology-v4"
EXPECTED_SEEDS = (11, 29, 47)
SINGLE_CONTROLS = ("lexical_only", "no_intervention", "no_topology")


def _close(left: Any, right: Any) -> bool:
    return (
        isinstance(left, (int, float))
        and isinstance(right, (int, float))
        and math.isclose(float(left), float(right), rel_tol=1e-12, abs_tol=1e-12)
    )


def _gate(candidate: Sequence[float], control: Sequence[float]) -> dict[str, Any]:
    differences = [left - right for left, right in zip(candidate, control, strict=True)]
    pooled = math.sqrt(
        ((stdev(candidate) ** 2 if len(candidate) > 1 else 0.0)
         + (stdev(control) ** 2 if len(control) > 1 else 0.0)) / 2.0
    )
    paired_se = (
        stdev(differences) / math.sqrt(len(differences))
        if len(differences) > 1 else 0.0
    )
    finite = 2.0 * paired_se
    required = max(2.0 * pooled, finite)
    difference_mean = mean(differences)
    return {
        "sample_count": len(differences),
        "mean_difference": difference_mean,
        "pooled_sd": pooled,
        "two_pooled_sd": 2.0 * pooled,
        "paired_standard_error": paired_se,
        "finite_evaluation_uncertainty": finite,
        "required_effect": required,
        "passes": difference_mean > required,
    }


def _same_mapping(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    if set(actual) != set(expected):
        return False
    return all(
        _close(actual[key], value) if isinstance(value, float) else actual[key] == value
        for key, value in expected.items()
    )


def verify_result(result: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if result.get("schema") != SCHEMA:
        errors.append("schema mismatch")
    if result.get("algorithm_revision") != EXPECTED_REVISION:
        errors.append("algorithm revision mismatch")
    if result.get("control_seeds") != list(EXPECTED_SEEDS):
        errors.append("control seed mismatch")
    arms = result.get("arms")
    required = {"full", *SINGLE_CONTROLS, "shuffled_binding"}
    if not isinstance(arms, Mapping) or not required.issubset(arms):
        return [*errors, "required arm ledger is missing"]

    candidate_rows = arms["full"][0]["outcomes"]
    query_ids = [row["query_id"] for row in candidate_rows]
    candidate_rr = [float(row["reciprocal_rank"]) for row in candidate_rows]
    expected_gates: dict[str, Any] = {}
    for name in SINGLE_CONTROLS:
        rows = arms[name][0]["outcomes"]
        if [row["query_id"] for row in rows] != query_ids:
            errors.append(f"{name} query order mismatch")
            continue
        expected_gates[name] = _gate(
            candidate_rr, [float(row["reciprocal_rank"]) for row in rows]
        )
    shuffled = arms["shuffled_binding"]
    if [run.get("control_seed") for run in shuffled] != list(EXPECTED_SEEDS):
        errors.append("shuffled-binding run seeds mismatch")
    for run in shuffled:
        seed = int(run["control_seed"])
        rows = run["outcomes"]
        if [row["query_id"] for row in rows] != query_ids:
            errors.append(f"shuffled seed {seed} query order mismatch")
            continue
        expected_gates[f"shuffled_binding_seed_{seed}"] = _gate(
            candidate_rr, [float(row["reciprocal_rank"]) for row in rows]
        )
    actual_gates = result.get("gates")
    if not isinstance(actual_gates, Mapping) or set(actual_gates) != set(expected_gates):
        errors.append("gate set mismatch")
    else:
        for name, expected in expected_gates.items():
            if not _same_mapping(actual_gates[name], expected):
                errors.append(f"{name} aggregate mismatch")

    lexical_rows = arms["lexical_only"][0]["outcomes"]
    candidate_by_source: dict[str, list[float]] = {}
    lexical_by_source: dict[str, list[float]] = {}
    for candidate, lexical in zip(candidate_rows, lexical_rows, strict=True):
        source = str(candidate["relevant_source_uri"])
        candidate_by_source.setdefault(source, []).append(float(candidate["reciprocal_rank"]))
        lexical_by_source.setdefault(source, []).append(float(lexical["reciprocal_rank"]))
    deltas = {
        source: mean(candidate_by_source[source]) - mean(lexical_by_source[source])
        for source in sorted(candidate_by_source)
    }
    source_gate = {
        "improved_sources": sum(value > 0 for value in deltas.values()),
        "harmed_sources": sum(value < 0 for value in deltas.values()),
        "worst_source_delta": min(deltas.values(), default=0.0),
        "maximum_allowed_regression": 0.05,
        "per_source_delta": deltas,
    }
    source_gate["passes"] = (
        source_gate["improved_sources"] >= 3
        and source_gate["worst_source_delta"] >= -0.05
    )
    if result.get("source_change_gate") != source_gate:
        errors.append("source-change aggregate mismatch")

    source_counts = Counter(str(row["relevant_source_uri"]) for row in candidate_rows)
    strata = sorted(
        {str(row["review_stratum"]) for row in candidate_rows if row.get("review_stratum")}
    )
    diversity = {
        "topic_strata": strata,
        "topic_strata_count": len(strata),
        "relevant_source_count": len(source_counts),
        "max_relevant_source_share": max(source_counts.values(), default=0) / len(candidate_rows),
        "relevant_source_query_counts": dict(sorted(source_counts.items())),
    }
    if result.get("diversity") != diversity:
        errors.append("diversity aggregate mismatch")
    underpowered = []
    if len(query_ids) < 30:
        underpowered.append(
            f"{len(query_ids)} queries is below the preregistered 30-query capability floor"
        )
    if result.get("query_provenance") != "independent_external":
        underpowered.append("queries are not independently authored external requests")
    if len(strata) < 3:
        underpowered.append("fewer than three reviewed topic strata")
    if len(source_counts) < 6:
        underpowered.append("fewer than six distinct relevant catalog sources")
    if diversity["max_relevant_source_share"] > 0.4:
        underpowered.append("one relevant source exceeds the 40-percent cap")
    if result.get("underpowered_reasons") != underpowered:
        errors.append("underpowered reason mismatch")
    all_gates_pass = bool(expected_gates) and all(
        bool(gate["passes"]) for gate in expected_gates.values()
    )
    expected_status = (
        "UNDERPOWERED" if underpowered else
        "CANDIDATE_PASS" if all_gates_pass and bool(source_gate["passes"]) else
        "NO_GAIN"
    )
    if result.get("status") != expected_status:
        errors.append("terminal status mismatch")
    if result.get("promotion") != "NONE" or result.get("partial_unfreeze") != "NONE":
        errors.append("result weakens the no-promotion boundary")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    args = parser.parse_args()
    result = json.loads(args.result.read_text(encoding="utf-8"))
    errors = verify_result(result)
    payload = {
        "status": "VERIFIED_NO_PROMOTION" if not errors else "INVALID",
        "errors": errors,
    }
    print(json.dumps(payload, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
