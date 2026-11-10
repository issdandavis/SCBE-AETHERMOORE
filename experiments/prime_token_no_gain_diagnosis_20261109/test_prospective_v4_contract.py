from __future__ import annotations

from copy import deepcopy

import pytest

from experiments.prime_token_no_gain_diagnosis_20261109.prospective_v4_contract import apply_v4_contract
from experiments.prime_token_no_gain_diagnosis_20261109.verify_prospective_v4_result import verify_result


def _fixtures() -> tuple[dict, dict]:
    benchmark = {
        "query_provenance": "independent_external",
        "queries": [
            {"id": f"q-{index:02d}", "review_stratum": f"stratum-{index % 3}"}
            for index in range(30)
        ],
    }

    def outcomes(reciprocal_rank: float) -> list[dict]:
        rank = None if reciprocal_rank == 0.0 else round(1.0 / reciprocal_rank)
        return [
            {
                "query_id": f"q-{index:02d}",
                "query_source_uri": f"session://{index}",
                "relevant_source_uri": f"source://{index % 6}",
                "rank": rank,
                "reciprocal_rank": reciprocal_rank,
                "search_id": f"search-{index}",
            }
            for index in range(30)
        ]

    def run(value: float, seed: int = 0) -> dict:
        return {"control_seed": seed, "outcomes": outcomes(value)}

    arms = {
        "full": [run(1.0)],
        "lexical_only": [run(0.0)],
        "no_intervention": [run(0.0)],
        "no_topology": [run(0.0)],
        "shuffled_binding": [run(0.0, seed) for seed in (11, 29, 47)],
        "no_prime": [run(0.0)],
    }
    base = {
        "schema": "scbe.prime-token-benchmark-result.v1",
        "status": "CANDIDATE_PASS",
        "algorithm_revision": "six-view-topology-v4",
        "arms": arms,
        "control_seeds": [11, 29, 47],
    }
    return base, benchmark


def test_contract_adds_all_frozen_controls_and_verifies_from_raw_rows() -> None:
    base, benchmark = _fixtures()
    result = apply_v4_contract(base, benchmark)

    assert result["status"] == "CANDIDATE_PASS"
    assert set(result["gates"]) == {
        "lexical_only",
        "no_intervention",
        "no_topology",
        "shuffled_binding_seed_11",
        "shuffled_binding_seed_29",
        "shuffled_binding_seed_47",
    }
    assert all(gate["passes"] for gate in result["gates"].values())
    assert result["source_change_gate"]["passes"] is True
    assert result["promotion"] == "NONE"
    assert result["partial_unfreeze"] == "NONE"
    assert verify_result(result) == []


def test_contract_rejects_missing_no_topology_arm() -> None:
    base, benchmark = _fixtures()
    del base["arms"]["no_topology"]

    with pytest.raises(ValueError, match="no_topology"):
        apply_v4_contract(base, benchmark)


def test_independent_verifier_rejects_mutated_aggregate() -> None:
    base, benchmark = _fixtures()
    result = apply_v4_contract(base, benchmark)
    mutated = deepcopy(result)
    mutated["gates"]["lexical_only"]["mean_difference"] = 0.125

    assert "lexical_only aggregate mismatch" in verify_result(mutated)


def test_independent_verifier_rejects_forged_terminal_status() -> None:
    base, benchmark = _fixtures()
    result = apply_v4_contract(base, benchmark)
    result["status"] = "NO_GAIN"

    assert "terminal status mismatch" in verify_result(result)


def test_contract_does_not_claim_gain_when_finite_threshold_is_not_beaten() -> None:
    base, benchmark = _fixtures()
    base["arms"]["lexical_only"][0]["outcomes"] = deepcopy(
        base["arms"]["full"][0]["outcomes"]
    )
    result = apply_v4_contract(base, benchmark)

    assert result["gates"]["lexical_only"]["passes"] is False
    assert result["status"] == "NO_GAIN"
    assert verify_result(result) == []
