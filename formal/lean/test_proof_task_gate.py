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
        ),
        repo_root=REPO_ROOT,
        lean_executable=lean,
    )

    assert receipt["status"] == "PROVED"
    assert receipt["lean"]["axioms"] == ["propext"]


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
