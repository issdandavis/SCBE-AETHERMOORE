"""Verify both shipped copies of the PQC manager, independent of local provider availability."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(params=[".", "src"], ids=["root-package", "src-package"])
def pqc_module(request, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    path = root / request.param / "symphonic_cipher/scbe_aethermoore/pqc_module.py"
    spec = importlib.util.spec_from_file_location("scbe_pqc_manager_under_test", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("kem_simulated", [False, True])
@pytest.mark.parametrize("signature_simulated", [False, True])
def test_report_selected_providers(pqc_module, monkeypatch, kem_simulated, signature_simulated):
    def unavailable(algorithm):
        raise RuntimeError(f"{algorithm} unavailable")

    # Exercise the manager's own independent provider selection with inert native handles.
    oqs = SimpleNamespace(
        KeyEncapsulation=unavailable if kem_simulated else lambda algorithm: object(),
        Signature=unavailable if signature_simulated else lambda algorithm: object(),
    )
    monkeypatch.setitem(sys.modules, "oqs", oqs)
    monkeypatch.setattr(pqc_module, "_FORCE_SKIP_LIBOQS", False)

    algorithms = pqc_module.PQCManager().algorithms
    assert algorithms["kem"] == ("ML-KEM-768-SIMULATED" if kem_simulated else "ML-KEM-768")
    assert algorithms["signature"] == ("ML-DSA-65-SIMULATED" if signature_simulated else "ML-DSA-65")
    assert algorithms["kem_is_simulated"] is kem_simulated
    assert algorithms["signature_is_simulated"] is signature_simulated
    assert algorithms["is_simulated"] is (kem_simulated or signature_simulated)


def test_self_test_requires_same_shared_secret(pqc_module, monkeypatch):
    monkeypatch.setattr(pqc_module, "_FORCE_SKIP_LIBOQS", True)
    baseline = pqc_module.self_test()
    assert baseline["passed"] == baseline["total"]

    decaps = pqc_module.SimulatedKEM.decaps

    def different_secret(self, secret_key, ciphertext):
        original = decaps(self, secret_key, ciphertext)
        return bytes([original[0] ^ 1]) + original[1:]

    monkeypatch.setattr(pqc_module.SimulatedKEM, "decaps", different_secret)
    result = pqc_module.self_test()
    assert result["results"]["kem_roundtrip"].startswith("✗ FAIL")
    assert result["passed"] == sum(status.startswith("✓ PASS") for status in result["results"].values())
    assert result["passed"] < baseline["passed"]
