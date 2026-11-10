"""Receipt-bound one-shot runner for the frozen topology-v4 prospective gate."""

from __future__ import annotations

import argparse
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import shutil
from typing import Any, Mapping, Sequence

from python.scbe.prime_token_catalog import sha256_file
from python.scbe.prime_token_prospective import (
    SOURCE_CHAIN_BUNDLE_FILES,
    _load_object,
    _source_suffixes,
    _strict_labels,
    _validate_queue,
    _verify_preparation_receipt,
    canonical_sha256,
    json_bytes,
)
from python.scbe.prime_token_query_harvest import build_reviewed_benchmark

from experiments.prime_token_no_gain_diagnosis_20261109.prospective_v4_contract import (
    ALGORITHM_REVISION,
    DEFAULT_CONTROL_SEEDS,
    evaluate_v4_prospective_catalog,
)


RUN_SCHEMA = "scbe.prime-token-topology-v4-run.v1"
SUPPLEMENT_SCHEMA = "scbe.prime-token-prospective-contract-supplement.v1"
RUNNER_SUPPLEMENT_SCHEMA = "scbe.prime-token-prospective-runner-supplement.v1"
RUN_STATUS = "TOPOLOGY_V4_PROSPECTIVE_COMPLETE_NO_AUTOMATIC_PROMOTION"
MODULE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[2]


def _git_blob_sha1(path: Path) -> str:
    payload = path.read_bytes()
    return sha1(f"blob {len(payload)}\0".encode("ascii") + payload).hexdigest()


def _validate_contract_supplement(path: Path) -> dict[str, Any]:
    supplement = _load_object(path, label="contract supplement")
    if supplement.get("schema") != SUPPLEMENT_SCHEMA:
        raise ValueError("unknown contract supplement schema")
    if supplement.get("status") != "FROZEN_BEFORE_ADMISSION_NO_SCORING":
        raise ValueError("contract supplement is not frozen before admission")
    contract = supplement.get("contract")
    if not isinstance(contract, Mapping):
        raise ValueError("contract supplement has no contract declaration")
    if contract.get("algorithm_revision") != ALGORITHM_REVISION:
        raise ValueError("contract supplement targets another algorithm revision")
    contract_path = MODULE_ROOT / "prospective_v4_contract.py"
    verifier_path = MODULE_ROOT / "verify_prospective_v4_result.py"
    if _git_blob_sha1(contract_path) != contract.get("source_git_blob"):
        raise ValueError("local topology-v4 contract differs from the frozen Git blob")
    if _git_blob_sha1(verifier_path) != contract.get("independent_verifier_git_blob"):
        raise ValueError("local aggregate verifier differs from the frozen Git blob")
    if supplement.get("training_intake") != "NOT_AUTHORIZED":
        raise ValueError("contract supplement unexpectedly authorizes training")
    if supplement.get("promotion") != "NONE" or supplement.get("partial_unfreeze") != "NONE":
        raise ValueError("contract supplement weakens the no-promotion boundary")
    return supplement


def _validate_runner_supplement(
    path: Path, *, contract_supplement_path: Path
) -> dict[str, Any]:
    supplement = _load_object(path, label="runner supplement")
    if supplement.get("schema") != RUNNER_SUPPLEMENT_SCHEMA:
        raise ValueError("unknown runner supplement schema")
    if supplement.get("status") != "FROZEN_BEFORE_ADMISSION_NO_SCORING":
        raise ValueError("runner supplement is not frozen before admission")
    if supplement.get("contract_supplement_sha256") != sha256_file(
        contract_supplement_path
    ):
        raise ValueError("runner supplement targets another evaluator contract")
    runner = supplement.get("runner")
    if not isinstance(runner, Mapping):
        raise ValueError("runner supplement has no runner declaration")
    if runner.get("algorithm_revision") != ALGORITHM_REVISION:
        raise ValueError("runner supplement targets another algorithm revision")
    paths = {
        "source_git_blob": Path(__file__).resolve(),
        "replay_verifier_git_blob": MODULE_ROOT / "verify_prospective_v4_bundle.py",
        "independent_rank_replay_git_blob": MODULE_ROOT
        / "independent_v4_rank_replay.py",
        "atomic_tokenization_git_blob": REPO_ROOT
        / "python/scbe/atomic_tokenization.py",
        "function_lexicon_git_blob": REPO_ROOT / "python/scbe/function_lexicon.py",
        "prime_sieve_git_blob": REPO_ROOT
        / "python/scbe/chemistry_sieve_spectrum.py",
        "function_lexicon_registry_git_blob": REPO_ROOT
        / "lexicons/function_primitives.json",
        "system_inventory_git_blob": MODULE_ROOT / "RUNNER_SYSTEM_INVENTORY.json",
    }
    for field, source in paths.items():
        if _git_blob_sha1(source) != runner.get(field):
            raise ValueError(f"local {source.name} differs from the frozen Git blob")
    if sha256_file(MODULE_ROOT / "RUNNER_SYSTEM_INVENTORY.json") != runner.get(
        "system_inventory_sha256"
    ):
        raise ValueError("runner system inventory hash mismatch")
    if sha256_file(REPO_ROOT / "lexicons/function_primitives.json") != runner.get(
        "function_lexicon_registry_sha256"
    ):
        raise ValueError("function lexicon registry hash mismatch")
    if bool(supplement.get("labels_open_before_admission")):
        raise ValueError("runner supplement permits labels before admission")
    if not bool(supplement.get("deterministic_replay_required")):
        raise ValueError("runner supplement does not require deterministic replay")
    if not bool(supplement.get("independent_rank_replay_required")):
        raise ValueError("runner supplement does not require independent rank replay")
    if not bool(supplement.get("exclusive_non_overwriting_output")):
        raise ValueError("runner supplement does not require exclusive output")
    if supplement.get("training_intake") != "NOT_AUTHORIZED":
        raise ValueError("runner supplement unexpectedly authorizes training")
    if supplement.get("promotion") != "NONE" or supplement.get("partial_unfreeze") != "NONE":
        raise ValueError("runner supplement weakens the no-promotion boundary")
    return supplement


def build_v4_prospective_run(
    *,
    queue_path: str | Path,
    labels_path: str | Path,
    preparation_receipt_path: str | Path,
    source_inventory_path: str | Path,
    catalog_database: str | Path,
    contract_supplement_path: str | Path,
    runner_supplement_path: str | Path,
    control_seeds: Sequence[int] = DEFAULT_CONTROL_SEEDS,
    limit: int = 20,
) -> dict[str, Any]:
    """Validate admission before opening labels, then execute topology-v4 once."""
    queue_file = Path(queue_path).resolve(strict=True)
    preparation_file = Path(preparation_receipt_path).resolve(strict=True)
    source_file = Path(source_inventory_path).resolve(strict=True)
    catalog_file = Path(catalog_database).resolve(strict=True)
    supplement_file = Path(contract_supplement_path).resolve(strict=True)
    runner_supplement_file = Path(runner_supplement_path).resolve(strict=True)

    queue = _load_object(queue_file, label="review queue")
    preparation = _load_object(preparation_file, label="preparation receipt")
    source_inventory = _load_object(source_file, label="source inventory")
    catalog_hash = sha256_file(catalog_file)
    candidates = _validate_queue(queue, catalog_sha256=catalog_hash)
    suffixes = _source_suffixes(source_inventory, catalog_sha256=catalog_hash)
    _verify_preparation_receipt(
        preparation,
        receipt_path=preparation_file,
        queue_path=queue_file,
        queue=queue,
        catalog_database=catalog_file,
        source_inventory=source_inventory,
    )
    supplement = _validate_contract_supplement(supplement_file)
    runner_supplement = _validate_runner_supplement(
        runner_supplement_file,
        contract_supplement_path=supplement_file,
    )

    # Deliberately resolve and read labels only after every admission check above.
    labels_file = Path(labels_path).resolve(strict=True)
    labels = _load_object(labels_file, label="review labels")
    review_summary = _strict_labels(
        labels,
        queue_sha256=str(queue["queue_sha256"]),
        candidates=candidates,
        source_suffixes=suffixes,
    )
    benchmark = build_reviewed_benchmark(queue, labels, minimum_queries=30)
    benchmark_hash = sha256(json_bytes(benchmark)).hexdigest()
    result = evaluate_v4_prospective_catalog(
        str(catalog_file),
        benchmark,
        benchmark_sha256=benchmark_hash,
        control_seeds=control_seeds,
        limit=limit,
    )

    source_chain = {
        "queue": queue,
        "labels": labels,
        "preparation_receipt": preparation,
        "source_inventory": source_inventory,
    }
    source_files = {
        "queue": queue_file,
        "labels": labels_file,
        "preparation_receipt": preparation_file,
        "source_inventory": source_file,
    }
    source_file_hashes = {role: sha256_file(path) for role, path in source_files.items()}
    source_chain_bundle = {
        role: {
            "file": SOURCE_CHAIN_BUNDLE_FILES[role],
            "sha256": sha256(json_bytes(payload)).hexdigest(),
            "source_file_sha256": source_file_hashes[role],
        }
        for role, payload in source_chain.items()
    }
    implementation_paths = {
        "atomic_tokenization.py": REPO_ROOT / "python/scbe/atomic_tokenization.py",
        "function_lexicon.py": REPO_ROOT / "python/scbe/function_lexicon.py",
        "chemistry_sieve_spectrum.py": REPO_ROOT
        / "python/scbe/chemistry_sieve_spectrum.py",
        "function_primitives.json": REPO_ROOT / "lexicons/function_primitives.json",
        "prime_token_catalog.py": REPO_ROOT / "python/scbe/prime_token_catalog.py",
        "prime_token_benchmark.py": REPO_ROOT / "python/scbe/prime_token_benchmark.py",
        "prime_token_query_harvest.py": REPO_ROOT / "python/scbe/prime_token_query_harvest.py",
        "prime_token_prospective.py": REPO_ROOT / "python/scbe/prime_token_prospective.py",
        "prospective_v4_contract.py": MODULE_ROOT / "prospective_v4_contract.py",
        "prospective_v4_run.py": Path(__file__).resolve(),
        "independent_v4_rank_replay.py": MODULE_ROOT
        / "independent_v4_rank_replay.py",
        "verify_prospective_v4_result.py": MODULE_ROOT / "verify_prospective_v4_result.py",
    }
    receipt_core = {
        "schema": RUN_SCHEMA,
        "status": RUN_STATUS,
        "algorithm_revision": ALGORITHM_REVISION,
        "result_status": result["status"],
        "catalog": str(catalog_file),
        "catalog_sha256": catalog_hash,
        "queue": str(queue_file),
        "queue_file_sha256": source_file_hashes["queue"],
        "queue_content_sha256": queue["queue_sha256"],
        "labels_file_sha256": source_file_hashes["labels"],
        "preparation_receipt_file_sha256": source_file_hashes["preparation_receipt"],
        "source_inventory_file_sha256": source_file_hashes["source_inventory"],
        "source_chain_bundle": source_chain_bundle,
        "benchmark_sha256": benchmark_hash,
        "result_sha256": sha256(json_bytes(result)).hexdigest(),
        "contract_supplement": str(supplement_file),
        "contract_supplement_sha256": sha256_file(supplement_file),
        "contract_git_commit": supplement["contract"]["git_commit"],
        "runner_supplement": str(runner_supplement_file),
        "runner_supplement_sha256": sha256_file(runner_supplement_file),
        "runner_git_commit": runner_supplement["runner"]["git_commit"],
        "implementation_hashes": {
            name: sha256_file(path) for name, path in implementation_paths.items()
        },
        "review_summary": review_summary,
        "control_seeds": [int(seed) for seed in control_seeds],
        "result_limit": limit,
        "training_intake": "NOT_AUTHORIZED",
        "serving": "NOT_AUTHORIZED",
        "merge": "NOT_AUTHORIZED",
        "promotion": "NOT_AUTHORIZED",
        "partial_unfreeze": "NOT_AUTHORIZED",
        "claim_boundary": (
            "This one-shot source-disjoint retrieval evaluation cannot promote model weights, "
            "tokenizers, package defaults, serving, merge, or partial unfreeze."
        ),
    }
    receipt = {**receipt_core, "receipt_sha256": canonical_sha256(receipt_core)}
    return {
        "benchmark": benchmark,
        "result": result,
        "receipt": receipt,
        "source_chain": source_chain,
    }


def write_bundle_exclusive(output_dir: str | Path, bundle: Mapping[str, Any]) -> Path:
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite output directory: {output}")
    pending = output.with_name(output.name + ".pending")
    if pending.exists():
        raise FileExistsError(f"pending output requires audit before retry: {pending}")
    pending.parent.mkdir(parents=True, exist_ok=True)
    try:
        pending.mkdir()
        files = {
            "BENCHMARK.json": bundle["benchmark"],
            "RESULT.json": bundle["result"],
            "RUN_RECEIPT.json": bundle["receipt"],
        }
        for role, filename in SOURCE_CHAIN_BUNDLE_FILES.items():
            files[filename] = bundle["source_chain"][role]
        for filename, payload in files.items():
            with (pending / filename).open("xb") as handle:
                handle.write(json_bytes(payload))
        os.replace(pending, output)
    except BaseException:
        if pending.exists() and not any(pending.iterdir()):
            shutil.rmtree(pending)
        raise
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", required=True)
    parser.add_argument("--labels", required=True)
    parser.add_argument("--preparation-receipt", required=True)
    parser.add_argument("--source-inventory", required=True)
    parser.add_argument("--catalog-database", required=True)
    parser.add_argument("--contract-supplement", required=True)
    parser.add_argument("--runner-supplement", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--control-seed", type=int, action="append", default=[])
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    bundle = build_v4_prospective_run(
        queue_path=args.queue,
        labels_path=args.labels,
        preparation_receipt_path=args.preparation_receipt,
        source_inventory_path=args.source_inventory,
        catalog_database=args.catalog_database,
        contract_supplement_path=args.contract_supplement,
        runner_supplement_path=args.runner_supplement,
        control_seeds=args.control_seed or DEFAULT_CONTROL_SEEDS,
        limit=args.limit,
    )
    write_bundle_exclusive(args.output_dir, bundle)
    print(json.dumps({
        "status": bundle["receipt"]["status"],
        "result_status": bundle["result"]["status"],
        "query_count": bundle["result"]["query_count"],
        "promotion": bundle["receipt"]["promotion"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
