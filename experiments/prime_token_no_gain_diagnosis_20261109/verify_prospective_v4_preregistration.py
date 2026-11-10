"""Verify the frozen v4 prospective protocol without opening or scoring it."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]


def sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def git_blob(commit: str, path: str) -> str:
    return subprocess.check_output(
        ["git", "rev-parse", f"{commit}:{path}"],
        cwd=REPO_ROOT,
        text=True,
    ).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preregistration", type=Path, required=True)
    parser.add_argument("--contract-supplement", type=Path)
    parser.add_argument("--active-state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f"refusing to overwrite verification: {args.output}")

    prereg = json.loads(args.preregistration.read_text(encoding="utf-8"))
    active = json.loads(args.active_state.read_text(encoding="utf-8"))
    candidate = prereg["candidate"]
    evaluator = prereg["evaluator"]
    catalog = prereg["catalog_boundary"]
    intake = prereg["prospective_intake"]
    watcher = json.loads(Path(intake["watcher_status"]).read_text(encoding="utf-8"))

    checks: dict[str, bool] = {
        "candidate_source_blob": git_blob(
            candidate["git_commit"], "python/scbe/prime_token_catalog.py"
        )
        == candidate["source_git_blob"],
        "evaluator_source_blob": git_blob(
            candidate["git_commit"], "python/scbe/prime_token_benchmark.py"
        )
        == evaluator["source_git_blob"],
        "catalog_test_blob": git_blob(
            candidate["git_commit"], "tests/tokenizer/test_prime_token_catalog.py"
        )
        == evaluator["catalog_test_git_blob"],
        "repair_result_blob": git_blob(
            candidate["git_commit"],
            "experiments/prime_token_no_gain_diagnosis_20261109/RESULT_V4_REPAIR_V2.json",
        )
        == evaluator["repair_result_git_blob"],
        "catalog_database_hash": sha256_file(Path(catalog["database"]))
        == catalog["database_sha256"],
        "catalog_manifest_hash": sha256_file(Path(catalog["manifest"]))
        == catalog["manifest_sha256"],
        "watcher_config_hash": sha256_file(Path(intake["watcher_config"]))
        == intake["watcher_config_sha256"],
        "below_admission_floor": int(watcher["candidate_count"])
        < int(intake["minimum_candidates"]),
        "watcher_scoring_closed": watcher["scoring"] == "NOT_AUTHORIZED",
        "watcher_training_closed": watcher["training_intake"] == "NOT_AUTHORIZED",
        "source_session_disjoint": bool(watcher["source_session_disjoint"]),
        "promotion_closed": watcher["promotion"] == "NOT_AUTHORIZED"
        and not bool(active["auto_promoted"]),
        "partial_unfreeze_closed": not bool(active["partial_unfreeze_authorized"]),
        "excluded_sieve_not_authorized": not bool(
            active["prime_token_no_gain_diagnosis"][
                "selective_sieve_prospective_evaluation_authorized"
            ]
        ),
    }
    supplement_payload: dict[str, Any] | None = None
    if args.contract_supplement is not None:
        supplement = json.loads(
            args.contract_supplement.read_text(encoding="utf-8")
        )
        contract = supplement["contract"]
        commit = contract["git_commit"]
        supplement_checks = {
            "contract_supplement_schema": supplement.get("schema")
            == "scbe.prime-token-prospective-contract-supplement.v1",
            "contract_supplement_frozen": supplement.get("status")
            == "FROZEN_BEFORE_ADMISSION_NO_SCORING",
            "contract_base_preregistration_hash": supplement.get(
                "base_preregistration_sha256"
            )
            == sha256_file(args.preregistration),
            "contract_algorithm_revision": contract.get("algorithm_revision")
            == candidate["algorithm_revision"],
            "contract_source_blob": git_blob(
                commit,
                "experiments/prime_token_no_gain_diagnosis_20261109/prospective_v4_contract.py",
            )
            == contract["source_git_blob"],
            "contract_independent_verifier_blob": git_blob(
                commit,
                "experiments/prime_token_no_gain_diagnosis_20261109/verify_prospective_v4_result.py",
            )
            == contract["independent_verifier_git_blob"],
            "contract_synthetic_test_blob": git_blob(
                commit,
                "experiments/prime_token_no_gain_diagnosis_20261109/test_prospective_v4_contract.py",
            )
            == contract["synthetic_test_git_blob"],
            "contract_no_training": supplement.get("training_intake")
            == "NOT_AUTHORIZED",
            "contract_no_promotion": supplement.get("promotion") == "NONE",
            "contract_no_partial_unfreeze": supplement.get("partial_unfreeze")
            == "NONE",
        }
        checks.update(supplement_checks)
        supplement_payload = {
            "path": str(args.contract_supplement.resolve()),
            "sha256": sha256_file(args.contract_supplement),
        }
    payload: dict[str, Any] = {
        "schema": "scbe.prime-token-prospective-preregistration-verification.v1",
        "status": "PASS_FROZEN_NO_SCORING" if all(checks.values()) else "FAIL",
        "preregistration": str(args.preregistration.resolve()),
        "preregistration_sha256": sha256_file(args.preregistration),
        "candidate_count": watcher["candidate_count"],
        "minimum_candidates": intake["minimum_candidates"],
        "checks": checks,
        "contract_supplement": supplement_payload,
        "scoring_performed": False,
        "weights_changed": False,
        "promotion": "NONE",
        "partial_unfreeze": "NONE",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
