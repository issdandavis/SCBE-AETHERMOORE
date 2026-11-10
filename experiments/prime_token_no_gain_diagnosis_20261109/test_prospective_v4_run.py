from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from python.scbe.prime_token_catalog import sha256_file
from python.scbe.prime_token_prospective import canonical_sha256, json_bytes
from python.scbe.prime_token_query_harvest import review_queue_sha256
from tests.tokenizer.test_prime_token_prospective import _fixture

from experiments.prime_token_no_gain_diagnosis_20261109.prospective_v4_run import (
    MODULE_ROOT,
    REPO_ROOT,
    _git_blob_sha1,
    build_v4_prospective_run,
    write_bundle_exclusive,
)
from experiments.prime_token_no_gain_diagnosis_20261109.verify_prospective_v4_bundle import (
    verify_v4_bundle,
)


SUPPLEMENT = MODULE_ROOT / "PROSPECTIVE_V4_CONTRACT_SUPPLEMENT.json"


def _runner_supplement(path: Path) -> Path:
    inventory = MODULE_ROOT / "RUNNER_SYSTEM_INVENTORY.json"
    payload = {
        "schema": "scbe.prime-token-prospective-runner-supplement.v1",
        "status": "FROZEN_BEFORE_ADMISSION_NO_SCORING",
        "contract_supplement_sha256": sha256_file(SUPPLEMENT),
        "runner": {
            "git_commit": "synthetic-current-tree",
            "algorithm_revision": "six-view-topology-v4",
            "source_git_blob": _git_blob_sha1(MODULE_ROOT / "prospective_v4_run.py"),
            "replay_verifier_git_blob": _git_blob_sha1(
                MODULE_ROOT / "verify_prospective_v4_bundle.py"
            ),
            "independent_rank_replay_git_blob": _git_blob_sha1(
                MODULE_ROOT / "independent_v4_rank_replay.py"
            ),
            "atomic_tokenization_git_blob": _git_blob_sha1(
                REPO_ROOT / "python/scbe/atomic_tokenization.py"
            ),
            "function_lexicon_git_blob": _git_blob_sha1(
                REPO_ROOT / "python/scbe/function_lexicon.py"
            ),
            "prime_sieve_git_blob": _git_blob_sha1(
                REPO_ROOT / "python/scbe/chemistry_sieve_spectrum.py"
            ),
            "function_lexicon_registry_git_blob": _git_blob_sha1(
                REPO_ROOT / "lexicons/function_primitives.json"
            ),
            "function_lexicon_registry_sha256": sha256_file(
                REPO_ROOT / "lexicons/function_primitives.json"
            ),
            "system_inventory_git_blob": _git_blob_sha1(inventory),
            "system_inventory_sha256": sha256_file(inventory),
        },
        "labels_open_before_admission": False,
        "deterministic_replay_required": True,
        "independent_rank_replay_required": True,
        "exclusive_non_overwriting_output": True,
        "training_intake": "NOT_AUTHORIZED",
        "promotion": "NONE",
        "partial_unfreeze": "NONE",
    }
    path.write_bytes(json_bytes(payload))
    return path


def _run(paths: dict[str, Path], runner_supplement: Path) -> dict:
    return build_v4_prospective_run(
        queue_path=paths["queue"],
        labels_path=paths["labels"],
        preparation_receipt_path=paths["preparation"],
        source_inventory_path=paths["source_inventory"],
        catalog_database=paths["catalog"],
        contract_supplement_path=SUPPLEMENT,
        runner_supplement_path=runner_supplement,
        control_seeds=(11, 29, 47),
        limit=5,
    )


def test_v4_one_shot_run_reuses_source_chain_and_replays_exactly(tmp_path: Path) -> None:
    runner_supplement = _runner_supplement(tmp_path / "RUNNER_SUPPLEMENT.json")
    bundle = _run(_fixture(tmp_path), runner_supplement)
    output = write_bundle_exclusive(tmp_path / "v4-bundle", bundle)

    assert bundle["result"]["candidate_arm"] == "full"
    assert "no_topology" in bundle["result"]["gates"]
    assert bundle["receipt"]["training_intake"] == "NOT_AUTHORIZED"
    assert bundle["receipt"]["partial_unfreeze"] == "NOT_AUTHORIZED"

    verification = verify_v4_bundle(output)
    assert verification["status"] == "VERIFIED_TOPOLOGY_V4_NO_AUTOMATIC_PROMOTION"
    assert verification["error_count"] == 0
    assert verification["independent_rank_replay_sha256"]
    assert verification["deterministic_replay_sha256"]

    # A forged raw search identity can preserve every aggregate. The replay must
    # still reject it after the receipt is resealed around the forged result.
    result_path = output / "RESULT.json"
    receipt_path = output / "RUN_RECEIPT.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    result["arms"]["full"][0]["outcomes"][0]["search_id"] = "forged-search"
    result_path.write_bytes(json_bytes(result))
    receipt["result_sha256"] = sha256_file(result_path)
    receipt_core = dict(receipt)
    receipt_core.pop("receipt_sha256")
    receipt["receipt_sha256"] = canonical_sha256(receipt_core)
    receipt_path.write_bytes(json_bytes(receipt))

    forged = verify_v4_bundle(output)
    assert forged["status"] == "INVALID_TOPOLOGY_V4_BUNDLE"
    assert "independent SQL/ranking/topology replay differs" in " ".join(
        forged["errors"]
    )
    assert forged["deterministic_replay_sha256"] is None


def test_v4_runner_rejects_subfloor_queue_before_reading_labels(tmp_path: Path) -> None:
    paths = _fixture(tmp_path)
    runner_supplement = _runner_supplement(tmp_path / "RUNNER_SUPPLEMENT.json")
    queue = json.loads(paths["queue"].read_text(encoding="utf-8"))
    queue["candidates"] = deepcopy(queue["candidates"][:29])
    queue["candidate_count"] = 29
    queue["session_ids"] = [row["session_id"] for row in queue["candidates"]]
    queue["queue_sha256"] = review_queue_sha256(queue)
    paths["queue"].write_bytes(json_bytes(queue))
    paths["labels"].unlink()

    with pytest.raises(ValueError, match="at least 30 candidates"):
        _run(paths, runner_supplement)


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("atomic_tokenization_git_blob", "atomic_tokenization.py differs"),
        ("function_lexicon_registry_sha256", "function lexicon registry hash"),
    ],
)
def test_v4_runner_rejects_shared_authority_tamper_before_reading_labels(
    tmp_path: Path,
    field: str,
    message: str,
) -> None:
    paths = _fixture(tmp_path)
    runner_supplement = _runner_supplement(tmp_path / "RUNNER_SUPPLEMENT.json")
    declaration = json.loads(runner_supplement.read_text(encoding="utf-8"))
    declaration["runner"][field] = "0" * (40 if field.endswith("git_blob") else 64)
    runner_supplement.write_bytes(json_bytes(declaration))
    paths["labels"].unlink()

    with pytest.raises(ValueError, match=message):
        _run(paths, runner_supplement)
