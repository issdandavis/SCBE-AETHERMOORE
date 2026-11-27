from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scripts.patent_claim_tournament import (
    ManifestError,
    SCHEMA,
    score_claim,
    subprocess_environment,
    summarize_claims,
    validate_manifest,
)


def _manifest() -> dict:
    return {
        "schema": SCHEMA,
        "proofs": [
            {
                "id": "positive-proof",
                "runner": "pytest",
                "targets": ["tests/test_sample.py"],
            }
        ],
        "claims": [
            {
                "id": "NP28-C1",
                "claim_number": 1,
                "title": "sample",
                "source_state": "recovered_candidate",
                "code_paths": ["src/sample.py"],
                "proof_roles": {"positive": ["positive-proof"]},
                "limitations": ["fixture only"],
            }
        ],
    }


def test_validate_manifest_accepts_bounded_repo_paths(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text(
        "def test_ok(): assert True\n", encoding="utf-8"
    )
    (tmp_path / "src" / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")

    validate_manifest(_manifest(), tmp_path.resolve())


def test_validate_manifest_rejects_path_escape(tmp_path: Path) -> None:
    manifest = _manifest()
    manifest["proofs"][0]["targets"] = ["../outside.py"]

    with pytest.raises(ManifestError, match="escapes repository root"):
        validate_manifest(manifest, tmp_path.resolve())


def test_validate_manifest_rejects_unknown_proof_reference(tmp_path: Path) -> None:
    manifest = _manifest()
    manifest["claims"][0]["proof_roles"]["negative"] = ["missing-proof"]

    with pytest.raises(ManifestError, match="unknown proofs"):
        validate_manifest(manifest, tmp_path.resolve())


def test_validate_manifest_requires_distinct_replay_evidence(tmp_path: Path) -> None:
    manifest = _manifest()
    manifest["claims"][0]["proof_roles"]["replay"] = ["positive-proof"]

    with pytest.raises(ManifestError, match="reuses primary proofs as replay evidence"):
        validate_manifest(manifest, tmp_path.resolve())


def test_score_claim_keeps_failed_control_visible(tmp_path: Path) -> None:
    (tmp_path / "implementation.py").write_text("VALUE = 1\n", encoding="utf-8")
    claim = {
        "id": "NP28-C1",
        "claim_number": 1,
        "title": "governance gate",
        "independent": True,
        "source_state": "recovered_candidate",
        "code_paths": ["implementation.py"],
        "proof_roles": {
            "positive": ["positive"],
            "negative": ["negative"],
            "replay": ["replay"],
        },
        "limitations": ["internal fixture"],
    }
    proof_results = {
        "positive": {"status": "passed"},
        "negative": {"status": "failed"},
        "replay": {"status": "passed"},
    }

    result = score_claim(claim, tmp_path.resolve(), proof_results)

    assert result["verification_state"] == "partial"
    assert result["score"] == 6.5
    assert result["role_scores"]["negative"]["earned"] == 0.0
    assert result["code_evidence"][0]["sha256"]


def test_score_claim_requires_positive_and_negative_for_tested(tmp_path: Path) -> None:
    (tmp_path / "implementation.py").write_text("VALUE = 1\n", encoding="utf-8")
    claim = {
        "id": "NP28-C15",
        "claim_number": 15,
        "title": "AST tamper gate",
        "source_state": "recovered_candidate",
        "code_paths": ["implementation.py"],
        "proof_roles": {"positive": ["positive"], "negative": ["negative"]},
        "limitations": ["curated confusable set"],
    }
    proof_results = {"positive": {"status": "passed"}, "negative": {"status": "passed"}}

    result = score_claim(claim, tmp_path.resolve(), proof_results)

    assert result["verification_state"] == "tested"
    assert result["score"] == 7.5


def test_summary_reports_independent_floor_and_weakest_piece() -> None:
    claims = [
        {
            "id": "C1",
            "title": "one",
            "score": 8.0,
            "importance_weight": 2.0,
            "independent": True,
            "verification_state": "tested",
        },
        {
            "id": "C2",
            "title": "two",
            "score": 3.0,
            "importance_weight": 1.0,
            "independent": False,
            "verification_state": "partial",
        },
        {
            "id": "C9",
            "title": "nine",
            "score": 5.0,
            "importance_weight": 2.0,
            "independent": True,
            "verification_state": "partial",
        },
    ]

    summary = summarize_claims(claims)

    assert summary["all_around_total"] == 16.0
    assert summary["independent_claim_floor"] == 5.0
    assert summary["weakest_apparatus"][0]["id"] == "C2"
    assert "patentability" in summary["claim_boundary"]


def test_manifest_remains_plain_json() -> None:
    encoded = json.dumps(_manifest())
    assert json.loads(encoded)["schema"] == SCHEMA


def test_external_node_modules_are_exposed_without_losing_existing_path(
    tmp_path: Path,
) -> None:
    env = subprocess_environment(tmp_path)

    assert env["NODE_PATH"].split(os.pathsep)[0] == str(tmp_path / "node_modules")
    assert str(tmp_path / "node_modules" / ".bin") in env["PATH"]
