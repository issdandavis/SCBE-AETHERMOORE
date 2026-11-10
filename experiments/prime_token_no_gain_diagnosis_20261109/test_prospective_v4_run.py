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
    build_v4_prospective_run,
    write_bundle_exclusive,
)
from experiments.prime_token_no_gain_diagnosis_20261109.verify_prospective_v4_bundle import (
    verify_v4_bundle,
)


SUPPLEMENT = MODULE_ROOT / "PROSPECTIVE_V4_CONTRACT_SUPPLEMENT.json"


def _run(paths: dict[str, Path]) -> dict:
    return build_v4_prospective_run(
        queue_path=paths["queue"],
        labels_path=paths["labels"],
        preparation_receipt_path=paths["preparation"],
        source_inventory_path=paths["source_inventory"],
        catalog_database=paths["catalog"],
        contract_supplement_path=SUPPLEMENT,
        control_seeds=(11, 29, 47),
        limit=5,
    )


def test_v4_one_shot_run_reuses_source_chain_and_replays_exactly(tmp_path: Path) -> None:
    bundle = _run(_fixture(tmp_path))
    output = write_bundle_exclusive(tmp_path / "v4-bundle", bundle)

    assert bundle["result"]["candidate_arm"] == "full"
    assert "no_topology" in bundle["result"]["gates"]
    assert bundle["receipt"]["training_intake"] == "NOT_AUTHORIZED"
    assert bundle["receipt"]["partial_unfreeze"] == "NOT_AUTHORIZED"

    verification = verify_v4_bundle(output)
    assert verification["status"] == "VERIFIED_TOPOLOGY_V4_NO_AUTOMATIC_PROMOTION"
    assert verification["error_count"] == 0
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
    assert "deterministic evaluator replay differs" in " ".join(forged["errors"])


def test_v4_runner_rejects_subfloor_queue_before_reading_labels(tmp_path: Path) -> None:
    paths = _fixture(tmp_path)
    queue = json.loads(paths["queue"].read_text(encoding="utf-8"))
    queue["candidates"] = deepcopy(queue["candidates"][:29])
    queue["candidate_count"] = 29
    queue["session_ids"] = [row["session_id"] for row in queue["candidates"]]
    queue["queue_sha256"] = review_queue_sha256(queue)
    paths["queue"].write_bytes(json_bytes(queue))
    paths["labels"].unlink()

    with pytest.raises(ValueError, match="at least 30 candidates"):
        _run(paths)
