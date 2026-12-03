"""Focused tests for PQC governance status reporting."""

import builtins
from types import SimpleNamespace

import pytest

from src.crypto import pqc_liboqs
from src.crypto.pqc_liboqs import MLDSA65, MLDSAKeyPair


def test_load_oqs_module_handles_system_exit(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "oqs":
            raise SystemExit("liboqs bootstrap failed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert pqc_liboqs._load_oqs_module() is None


def test_get_pqc_proof_tier_native(monkeypatch):
    set_native_mechanisms(monkeypatch, ["ML-KEM-768"], ["ML-DSA-65"])
    assert pqc_liboqs.get_pqc_proof_tier() == 1
    assert "liboqs" in pqc_liboqs.get_pqc_backend()


def test_get_pqc_proof_tier_pure_python(monkeypatch):
    monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(pqc_liboqs, "_KyberPure", object())
    monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", object())
    assert pqc_liboqs.get_pqc_proof_tier() == 2
    assert pqc_liboqs.get_pqc_backend() == "pure-python (kyber-py/dilithium-py)"


def test_get_pqc_proof_tier_stub(monkeypatch):
    monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(pqc_liboqs, "_KyberPure", None)
    monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", None)
    monkeypatch.setenv("SCBE_ALLOW_INSECURE_PQC", "1")
    assert pqc_liboqs.get_pqc_proof_tier() == 3
    assert pqc_liboqs.get_pqc_backend() == "stub (SHA-256/HMAC simulation)"


def test_get_pqc_governance_status_exposes_quantum_resistance(monkeypatch):
    monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(pqc_liboqs, "_KyberPure", object())
    monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", object())

    status = pqc_liboqs.get_pqc_governance_status()

    assert status["tier"] == 2
    assert status["proof"] == "pure_python_quantum_resistant"
    assert status["quantum_resistant"] is True
    assert status["backend"] == "pure-python (kyber-py/dilithium-py)"


def test_mldsa65_from_keypair_loaded_key_signs_and_verifies():
    """Regression: a key loaded via from_keypair must bind into the signing
    object so sign() uses THAT key.

    The old from_keypair built ``oqs.Signature(alg)`` without ``secret_key=``,
    so the liboqs object signed with no/throwaway key and the signature failed
    to verify against the loaded public key — silently breaking persisted /
    cross-process identities. This is the exact failure that broke reaction-state
    receipt signing after a process restart.
    """
    if pqc_liboqs.get_pqc_proof_tier() == 3:
        pytest.skip("simulation tier has no real keypair to round-trip")

    # Generate an identity and capture its key material (as if persisted to disk).
    original = MLDSA65()
    pk, sk = original.public_key, original.secret_key
    message = b"reaction-state packet payload"

    # Rehydrate from the captured key pair (the persisted-identity load path).
    loaded = MLDSA65.from_keypair(MLDSAKeyPair(public_key=pk, secret_key=sk))
    signature = loaded.sign(message)

    # The loaded key must self-verify...
    assert loaded.verify(message, signature) is True
    # ...and verify under a fresh verifier holding only the public key.
    verifier = MLDSA65.from_keypair(MLDSAKeyPair(public_key=pk, secret_key=sk))
    assert verifier.verify(message, signature) is True
    # Tamper is still caught.
    assert loaded.verify(message + b"x", signature) is False


def test_oqs_import_keeps_stdout_clean():
    """Regression: liboqs-python prints an informational banner to STDOUT on
    import ("liboqs-python faulthandler is disabled"). Consumers sign lazily
    from CLIs whose stdout is a machine-readable JSON contract (e.g.
    ``scbe react balance --json``), so the loader must route the banner to
    stderr. A fresh interpreter is required because oqs may already be in
    sys.modules here."""
    import subprocess
    import sys

    probe = (
        "import sys; sys.path.insert(0, '.'); " "from src.crypto.pqc_liboqs import _load_oqs_module; _load_oqs_module()"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "", f"oqs import leaked onto stdout: {result.stdout!r}"


def set_native_mechanisms(monkeypatch, kem_names, sig_names):
    monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", True)
    monkeypatch.setattr(
        pqc_liboqs,
        "oqs",
        SimpleNamespace(
            get_enabled_kem_mechanisms=lambda: kem_names,
            get_enabled_sig_mechanisms=lambda: sig_names,
        ),
    )


def test_signature_fallback_and_status(monkeypatch):
    pytest.importorskip("dilithium_py.ml_dsa")
    set_native_mechanisms(monkeypatch, ["ML-KEM-768"], [])
    status = pqc_liboqs.get_pqc_governance_status()
    assert (status["kem_tier"], status["sig_tier"], status["tier"]) == (1, 2, 2)
    assert status["quantum_resistant"]
    key = MLDSA65()
    msg = b"provider check"
    signature = key.sign(msg)
    assert MLDSA65.verify_with_public_key(key.public_key, msg, signature)
    assert not MLDSA65.verify_with_public_key(key.public_key, b"different message", signature)


def test_partial_stub_and_unavailable_are_never_reported_as_native(monkeypatch):
    set_native_mechanisms(monkeypatch, ["ML-KEM-768"], [])
    monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", None)
    monkeypatch.setenv("SCBE_ALLOW_INSECURE_PQC", "1")
    status = pqc_liboqs.get_pqc_governance_status()
    assert (status["kem_tier"], status["sig_tier"], status["tier"]) == (1, 3, 3)
    assert status["sig_algorithm"] == "HMAC-SHA512 simulation"
    assert not status["quantum_resistant"]
    assert MLDSA65()._tier == 3

    monkeypatch.delenv("SCBE_ALLOW_INSECURE_PQC")
    assert pqc_liboqs.get_pqc_governance_status()["sig_algorithm"] == "unavailable"
    with pytest.raises(RuntimeError, match="no real post-quantum backend"):
        MLDSA65()
    with pytest.raises(RuntimeError, match="no real post-quantum backend"):
        MLDSA65.from_keypair(MLDSAKeyPair(b"", b""))


@pytest.mark.parametrize("backend", ["native", "pure", "stub"])
def test_seed_recovery_and_restored_kem(monkeypatch, backend):
    if backend == "native":
        if not pqc_liboqs.LIBOQS_AVAILABLE or pqc_liboqs.get_pqc_proof_tier() != 1:
            pytest.skip("native ML-KEM and ML-DSA required")
    else:
        monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", False)
    if backend == "pure":
        pytest.importorskip("kyber_py.ml_kem")
        pytest.importorskip("dilithium_py.ml_dsa")
    if backend == "stub":
        monkeypatch.setattr(pqc_liboqs, "_KyberPure", None)
        monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", None)
        monkeypatch.setenv("SCBE_ALLOW_INSECURE_PQC", "1")

    for algorithm in (pqc_liboqs.MLKEM768, MLDSA65):
        key = algorithm(b"a" * 32)
        recovered = algorithm(b"a" * 32)
        other = algorithm(b"b" * 32)
        assert key.public_key == recovered.public_key != other.public_key
        assert key.secret_key == recovered.secret_key != other.secret_key

    sender, recipient = pqc_liboqs.MLKEM768(), pqc_liboqs.MLKEM768()
    ct, shared = sender.encapsulate(recipient.public_key)
    loaded = pqc_liboqs.MLKEM768.from_keypair(pqc_liboqs.MLKEMKeyPair(recipient.public_key, recipient.secret_key))
    assert loaded.decapsulate(ct) == shared
    assert sender.decapsulate(ct) != shared
    for cls, container in ((pqc_liboqs.MLKEM768, pqc_liboqs.MLKEMKeyPair), (MLDSA65, MLDSAKeyPair)):
        original = cls()
        with pytest.raises(ValueError, match="public key"):
            cls.from_keypair(container(original.public_key[:-1], original.secret_key))
        with pytest.raises(ValueError, match="secret key"):
            cls.from_keypair(container(original.public_key, original.secret_key[:-1]))


def test_native_only_random_keys_do_not_require_a_seeded_provider(monkeypatch):
    if not pqc_liboqs.LIBOQS_AVAILABLE or pqc_liboqs.get_pqc_proof_tier() != 1:
        pytest.skip("native ML-KEM and ML-DSA required")
    monkeypatch.setattr(pqc_liboqs, "_KyberPure", None)
    monkeypatch.setattr(pqc_liboqs, "_DilithiumPure", None)
    kem, signer = pqc_liboqs.create_dual_lattice_keys()
    ct, ss = kem.encapsulate()
    assert kem.decapsulate(ct) == ss
    assert signer.verify(b"native-only", signer.sign(b"native-only"))
    if not hasattr(pqc_liboqs.oqs.Signature, "generate_keypair_seed"):
        with pytest.raises(RuntimeError, match="deterministic key generation is unavailable"):
            MLDSA65(seed=b"a" * 32)


def test_pure_diagnostics_report_key_agreement(monkeypatch, capsys):
    pytest.importorskip("kyber_py.ml_kem")
    pytest.importorskip("dilithium_py.ml_dsa")
    monkeypatch.setattr(pqc_liboqs, "LIBOQS_AVAILABLE", False)
    pqc_liboqs.run_pqc_diagnostics()
    output = capsys.readouterr().out
    assert "Signature: ML-DSA-65 (tier 2)" in output
    assert "Decapsulation matches: True" in output
    assert "Real post-quantum key exchange and signatures verified" in output
