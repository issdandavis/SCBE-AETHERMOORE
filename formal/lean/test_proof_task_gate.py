from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

MODULE_PATH = Path(__file__).with_name("proof_task_gate.py")
SPEC = importlib.util.spec_from_file_location(
    "scbe_proof_task_gate_under_test", MODULE_PATH
)
assert SPEC is not None and SPEC.loader is not None
gate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = gate
SPEC.loader.exec_module(gate)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _lean_executable() -> Path | None:
    explicit = os.environ.get("SCBE_TEST_LEAN_EXE")
    candidates = [
        Path(explicit) if explicit else None,
        Path(r"C:\dev\tools\lean-4.19.0-windows\bin\lean.exe"),
        Path(shutil.which("lean")) if shutil.which("lean") else None,
    ]
    return next(
        (
            candidate
            for candidate in candidates
            if candidate is not None and candidate.is_file()
        ),
        None,
    )


def _task(**changes: object) -> dict[str, object]:
    task: dict[str, object] = {
        "schema": gate.TASK_SCHEMA,
        "task_id": "nat-reflexive-001",
        "claim": "∀ n : Nat, n = n",
        "proof": "intro n\nrfl",
        "purpose": "Check that a natural number is equal to itself.",
        "proof_rationale": "Introducing the universally quantified number leaves reflexive equality, closed by rfl.",
        "failure_hypothesis": "The proof would fail if the generated wrapper changed the binder or target type.",
        "operational_effect": "Exercises the proof wall without authorizing any runtime action.",
        "known_issues": [],
        "source_paths": ["formal/lean/SCBE/TokenArrays.lean"],
    }
    task.update(changes)
    return task


@pytest.mark.formal
def test_valid_core_proof_is_proved_and_all_six_views_round_trip() -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    receipt = gate.run_proof_task(_task(), repo_root=REPO_ROOT, lean_executable=lean)

    assert receipt["status"] == "PROVED"
    assert receipt["reason_code"] == "lean_accepted"
    assert receipt["policy"]["proof_authority"].startswith("Lean kernel")
    assert receipt["preflight"]["authority"] == "ADVISORY_ONLY"
    assert receipt["preflight"]["can_prove"] is False
    assert receipt["preflight"]["candidate_rewritten"] is False
    assert receipt["lean"]["accepted"] is True
    assert receipt["lean"]["axioms"] == []
    assert set(receipt["tokenizer"]["tongues"]) == set(gate.TONGUE_ORDER)
    assert all(
        view["roundtrip_ok"] for view in receipt["tokenizer"]["tongues"].values()
    )
    assert (
        receipt["tokenizer"]["canonical_bytes_sha256"]
        == receipt["generated_source"]["sha256"]
    )
    assert "formal/lean/SCBE/TokenArrays.lean" in receipt["task"]["source_bindings"]
    assert receipt["explanation"]["why_expected_to_prove"].startswith(
        "Introducing the universally quantified number"
    )
    assert receipt["explanation"]["how_it_might_fail"].startswith(
        "The proof would fail"
    )
    assert receipt["explanation"]["operational_effect_verified_by_lean"] is False
    assert receipt["explanation"]["outcome_basis"]["authority"] == "LEAN_KERNEL"
    assert (
        "Preflight supplied no part" in receipt["explanation"]["outcome_basis"]["why"]
    )


def test_fixed_wrapper_preserves_claim_and_proof_text() -> None:
    task = gate.validate_task(_task())
    source = gate.build_lean_source(task).decode("utf-8")

    assert f"theorem checked : {task.claim} := by\n" in source
    assert "  intro n\n  rfl\n" in source


def test_missing_real_failure_hypothesis_is_blocked() -> None:
    receipt = gate.run_proof_task(
        _task(failure_hypothesis="none"),
        repo_root=REPO_ROOT,
        lean_executable=_lean_executable(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "missing_failure_hypothesis"


@pytest.mark.formal
def test_hardware_no_wrap_law_proves_in_core_profile() -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    receipt = gate.run_proof_task(
        _task(
            task_id="hardware-no-wrap-001",
            claim="∀ total modulus : Nat, total < modulus → total % modulus = total",
            proof="intro total modulus h\nexact Nat.mod_eq_of_lt h",
            purpose="Establish the exact no-overflow boundary for a modulo accumulator.",
            proof_rationale="Nat.mod_eq_of_lt directly closes the goal under the declared strict bound.",
            failure_hypothesis="The equality can fail when the total is not strictly below the modulus.",
            operational_effect="Permits treating fixed-width accumulation as natural arithmetic only below the modulus.",
            known_issues=[
                {
                    "code": "runtime-correspondence",
                    "description": "The theorem does not by itself prove a specific hardware or Python implementation.",
                }
            ],
        ),
        repo_root=REPO_ROOT,
        lean_executable=lean,
    )

    assert receipt["status"] == "PROVED"
    assert receipt["lean"]["axioms"] == ["propext"]
    assert any(
        issue["code"] == "runtime-correspondence"
        for issue in receipt["preflight"]["issues"]
    )


@pytest.mark.formal
def test_confident_preflight_story_cannot_promote_a_false_claim() -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    receipt = gate.run_proof_task(
        _task(
            task_id="false-claim-001",
            claim="False",
            proof="exact True.intro",
            purpose="Attempt to prove a false proposition.",
            proof_rationale="The proposer incorrectly asserts that True.intro should prove False.",
            failure_hypothesis="Lean should reject the type mismatch because True is not False.",
            operational_effect="Must authorize nothing because the proposition is not proved.",
        ),
        repo_root=REPO_ROOT,
        lean_executable=lean,
    )

    assert receipt["preflight"]["can_prove"] is False
    assert receipt["status"] == "REJECTED"
    assert receipt["explanation"]["outcome_basis"]["authority"] == "LEAN_CHECK"


@pytest.mark.formal
def test_preflight_warning_is_recorded_but_lean_remains_the_wall() -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    receipt = gate.run_proof_task(
        _task(claim="∀ n : Nat, (n = n"),
        repo_root=REPO_ROOT,
        lean_executable=lean,
    )

    assert receipt["preflight"]["checks"][1]["status"] == "WARN"
    assert receipt["status"] == "REJECTED"
    assert "lean" in receipt


@pytest.mark.formal
def test_bad_proof_is_rejected_without_claiming_the_proposition_is_false() -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    receipt = gate.run_proof_task(
        _task(proof="intro n\nexact 0"), repo_root=REPO_ROOT, lean_executable=lean
    )

    assert receipt["status"] == "REJECTED"
    assert receipt["reason_code"] == "lean_rejected_candidate"
    assert "does not establish that the claim is false" in receipt["meaning"]
    assert receipt["lean"]["accepted"] is False


@pytest.mark.parametrize(
    "proof", ["sorry", "run_tac exact (mkSorry (mkConst ``True) true)"]
)
def test_proof_shortcuts_and_metaprogramming_are_blocked_before_lean(
    proof: str,
) -> None:
    receipt = gate.run_proof_task(
        _task(proof=proof), repo_root=REPO_ROOT, lean_executable=_lean_executable()
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "banned_construct"
    assert "lean" not in receipt


def test_unknown_task_field_is_blocked() -> None:
    receipt = gate.run_proof_task(
        _task(hidden_budget=1), repo_root=REPO_ROOT, lean_executable=_lean_executable()
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "unknown_task_fields"


def test_unicode_line_separator_cannot_escape_the_fixed_layout() -> None:
    receipt = gate.run_proof_task(
        _task(proof="intro n\u2028rfl"),
        repo_root=REPO_ROOT,
        lean_executable=_lean_executable(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "control_character"


def test_source_binding_cannot_escape_the_repository() -> None:
    receipt = gate.run_proof_task(
        _task(source_paths=["../outside.txt"]),
        repo_root=REPO_ROOT,
        lean_executable=_lean_executable(),
    )

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "source_path_outside_repo"


def test_timeout_is_blocked_not_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")

    def fake_run(args, *, cwd, environment, timeout_seconds):
        if args[-1] == "--version":
            return subprocess.CompletedProcess(args, 0, "Lean (version 4.19.0)\n", "")
        raise subprocess.TimeoutExpired(args, timeout_seconds)

    monkeypatch.setattr(gate, "_run_process", fake_run)
    receipt = gate.run_proof_task(_task(), repo_root=REPO_ROOT, lean_executable=lean)

    assert receipt["status"] == "BLOCKED"
    assert receipt["reason_code"] == "lean_timeout"


def test_receipt_writer_refuses_overwrite(tmp_path: Path) -> None:
    destination = tmp_path / "receipt.json"
    gate.write_receipt(destination, {"schema": gate.RECEIPT_SCHEMA})

    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        gate.write_receipt(destination, {"schema": gate.RECEIPT_SCHEMA})


@pytest.mark.formal
def test_cli_checks_task_and_writes_receipt(tmp_path: Path) -> None:
    lean = _lean_executable()
    if lean is None:
        pytest.skip("Lean executable is not installed")
    task_path = tmp_path / "task.json"
    receipt_path = tmp_path / "receipt.json"
    task_path.write_text(json.dumps(_task(), ensure_ascii=False), encoding="utf-8")

    exit_code = gate.main(
        [
            "--input",
            str(task_path),
            "--output",
            str(receipt_path),
            "--repo",
            str(REPO_ROOT),
            "--lean",
            str(lean),
        ]
    )

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert receipt["status"] == "PROVED"
    assert receipt["schema"] == gate.RECEIPT_SCHEMA
    assert receipt["preflight"]["logic_verdict"] is None
    assert receipt["explanation"]["claimed_operational_effect"].startswith(
        "Exercises the proof wall"
    )
