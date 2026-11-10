"""Verify and deterministically replay a completed topology-v4 bundle."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
import json
from pathlib import Path
from typing import Any

from python.scbe.prime_token_prospective import SOURCE_CHAIN_BUNDLE_FILES, canonical_sha256
from python.scbe.prime_token_prospective_verify import (
    _canonical_sha256,
    _load,
    _load_source_chain,
    _sha256_file,
    _verify_source_chain,
)

from experiments.prime_token_no_gain_diagnosis_20261109.prospective_v4_contract import (
    ALGORITHM_REVISION,
    DEFAULT_CONTROL_SEEDS,
    SCHEMA as RESULT_SCHEMA,
    evaluate_v4_prospective_catalog,
)
from experiments.prime_token_no_gain_diagnosis_20261109.independent_v4_rank_replay import (
    independent_replay_rank_ledger,
)
from experiments.prime_token_no_gain_diagnosis_20261109.prospective_v4_run import (
    MODULE_ROOT,
    REPO_ROOT,
    RUN_SCHEMA,
    RUN_STATUS,
    _validate_contract_supplement,
    _validate_runner_supplement,
)
from experiments.prime_token_no_gain_diagnosis_20261109.verify_prospective_v4_result import (
    verify_result,
)


VERIFICATION_SCHEMA = "scbe.prime-token-topology-v4-verification.v2"


def verify_v4_bundle(
    output_dir: str | Path,
    *,
    expected_control_seeds: Sequence[int] = DEFAULT_CONTROL_SEEDS,
) -> dict[str, Any]:
    root = Path(output_dir).resolve(strict=True)
    benchmark_path = root / "BENCHMARK.json"
    result_path = root / "RESULT.json"
    receipt_path = root / "RUN_RECEIPT.json"
    benchmark = _load(benchmark_path)
    result = _load(result_path)
    receipt = _load(receipt_path)
    errors: list[str] = []
    expected_seeds = [int(seed) for seed in expected_control_seeds]
    if len(expected_seeds) < 3 or len(set(expected_seeds)) != len(expected_seeds):
        raise ValueError("expected control seeds must contain three distinct integers")

    if result.get("schema") != RESULT_SCHEMA:
        errors.append("result schema mismatch")
    if receipt.get("schema") != RUN_SCHEMA or receipt.get("status") != RUN_STATUS:
        errors.append("run receipt schema or status mismatch")
    receipt_core = dict(receipt)
    claimed_receipt_hash = str(receipt_core.pop("receipt_sha256", ""))
    if claimed_receipt_hash != _canonical_sha256(receipt_core):
        errors.append("run receipt content hash mismatch")
    benchmark_hash = _sha256_file(benchmark_path)
    result_hash = _sha256_file(result_path)
    if receipt.get("benchmark_sha256") != benchmark_hash:
        errors.append("benchmark file hash mismatch")
    if receipt.get("result_sha256") != result_hash:
        errors.append("result file hash mismatch")
    if result.get("benchmark_sha256") != benchmark_hash:
        errors.append("result benchmark binding mismatch")
    if result.get("algorithm_revision") != ALGORITHM_REVISION:
        errors.append("algorithm revision mismatch")
    if result.get("candidate_arm") != "full":
        errors.append("candidate arm mismatch")
    if receipt.get("control_seeds") != expected_seeds or result.get("control_seeds") != expected_seeds:
        errors.append("control seeds differ from the independent expectation")
    if result.get("result_limit") != receipt.get("result_limit"):
        errors.append("result limit differs from the run receipt")
    if any(
        receipt.get(field) != "NOT_AUTHORIZED"
        for field in ("training_intake", "serving", "merge", "promotion", "partial_unfreeze")
    ):
        errors.append("run receipt weakens a no-promotion boundary")

    catalog = Path(str(receipt.get("catalog") or ""))
    if not catalog.is_file() or _sha256_file(catalog) != receipt.get("catalog_sha256"):
        errors.append("catalog file hash mismatch")
    supplement = Path(str(receipt.get("contract_supplement") or ""))
    if not supplement.is_file() or _sha256_file(supplement) != receipt.get("contract_supplement_sha256"):
        errors.append("contract supplement file hash mismatch")
    else:
        try:
            declaration = _validate_contract_supplement(supplement)
            if declaration["contract"]["git_commit"] != receipt.get("contract_git_commit"):
                errors.append("contract Git commit binding mismatch")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            errors.append(f"contract supplement invalid: {exc}")
    runner_supplement = Path(str(receipt.get("runner_supplement") or ""))
    if (
        not runner_supplement.is_file()
        or _sha256_file(runner_supplement)
        != receipt.get("runner_supplement_sha256")
    ):
        errors.append("runner supplement file hash mismatch")
    elif supplement.is_file():
        try:
            runner_declaration = _validate_runner_supplement(
                runner_supplement,
                contract_supplement_path=supplement,
            )
            if runner_declaration["runner"]["git_commit"] != receipt.get(
                "runner_git_commit"
            ):
                errors.append("runner Git commit binding mismatch")
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            errors.append(f"runner supplement invalid: {exc}")

    source_chain = _load_source_chain(root, receipt, errors)
    _verify_source_chain(source_chain, benchmark=benchmark, receipt=receipt, errors=errors)
    if set(source_chain) != set(SOURCE_CHAIN_BUNDLE_FILES):
        errors.append("source chain is incomplete")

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
        "prospective_v4_run.py": MODULE_ROOT / "prospective_v4_run.py",
        "independent_v4_rank_replay.py": MODULE_ROOT
        / "independent_v4_rank_replay.py",
        "verify_prospective_v4_result.py": MODULE_ROOT / "verify_prospective_v4_result.py",
    }
    expected_hashes = {name: _sha256_file(path) for name, path in implementation_paths.items()}
    if receipt.get("implementation_hashes") != expected_hashes:
        errors.append("implementation source hash mismatch")

    aggregate_errors = verify_result(result)
    errors.extend(f"aggregate: {error}" for error in aggregate_errors)

    independent_rank_replay_hash = None
    replay_hash = None
    if not errors:
        independent_arms = independent_replay_rank_ledger(
            catalog,
            benchmark,
            catalog_sha256=str(receipt["catalog_sha256"]),
            control_seeds=expected_seeds,
            limit=int(receipt["result_limit"]),
        )
        independent_rank_replay_hash = canonical_sha256(independent_arms)
        if independent_rank_replay_hash != canonical_sha256(result.get("arms")):
            errors.append(
                "independent SQL/ranking/topology replay differs from the sealed arm ledger"
            )
    if not errors:
        replay = evaluate_v4_prospective_catalog(
            str(catalog),
            benchmark,
            benchmark_sha256=benchmark_hash,
            control_seeds=expected_seeds,
            limit=int(receipt["result_limit"]),
        )
        replay_hash = canonical_sha256(replay)
        if replay_hash != canonical_sha256(result):
            errors.append("deterministic evaluator replay differs from the sealed result")
    if receipt.get("result_status") != result.get("status"):
        errors.append("receipt terminal status differs from the result")

    core = {
        "schema": VERIFICATION_SCHEMA,
        "status": "VERIFIED_TOPOLOGY_V4_NO_AUTOMATIC_PROMOTION" if not errors else "INVALID_TOPOLOGY_V4_BUNDLE",
        "bundle": str(root),
        "benchmark_sha256": benchmark_hash,
        "result_sha256": result_hash,
        "run_receipt_sha256": _sha256_file(receipt_path),
        "independent_rank_replay_sha256": independent_rank_replay_hash,
        "deterministic_replay_sha256": replay_hash,
        "query_count": len(benchmark.get("queries", [])),
        "error_count": len(errors),
        "errors": errors,
        "training_intake": "NOT_AUTHORIZED",
        "serving": "NOT_AUTHORIZED",
        "merge": "NOT_AUTHORIZED",
        "promotion": "NOT_AUTHORIZED",
        "partial_unfreeze": "NOT_AUTHORIZED",
        "claim_boundary": (
            "The verifier reconstructs the source chain, independently recomputes aggregates, "
            "rebuilds SQL scoring, topology propagation, ranks, control offsets, and search IDs "
            "without the production retrieval/evaluator functions, then replays the pinned "
            "deterministic evaluator. The lower-level atomic classifier, function-lexicon "
            "registry, and prime sieve remain shared authorities and a named common-mode "
            "limitation; no model authority is granted."
        ),
    }
    return {**core, "verification_sha256": _canonical_sha256(core)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--control-seed", type=int, action="append", default=[])
    args = parser.parse_args()
    output = Path(args.output).resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite verification: {output}")
    verification = verify_v4_bundle(
        args.bundle,
        expected_control_seeds=args.control_seed or DEFAULT_CONTROL_SEEDS,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(verification, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(json.dumps({
        key: verification[key]
        for key in ("status", "query_count", "error_count", "promotion")
    }, indent=2, sort_keys=True))
    return 0 if verification["error_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
