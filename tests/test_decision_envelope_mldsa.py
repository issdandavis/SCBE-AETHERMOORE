"""Real ML-DSA-65 authority signatures for decision envelopes — green must mean working.

Asserts the asymmetric properties HMAC cannot give: verification with the PUBLIC key
only, a forged signature rejected, a tampered payload rejected, and a wrong key rejected.
Public-key round trips require the standardized native or pure-Python provider.
"""

from __future__ import annotations

import pytest

try:
    import google.protobuf

    assert hasattr(google.protobuf, "__version__")
except ImportError:
    pytest.skip("google.protobuf not installed", allow_module_level=True)

from src.crypto import pqc_liboqs as pqc
from src.crypto.pqc_liboqs import MLDSA65, MLDSAKeyPair
from src.governance.decision_envelope_v1 import (
    AUTO_ALLOW,
    HIGH,
    make_envelope_v1,
    sign_envelope_mldsa,
    verify_envelope_mldsa,
)

NOW_MS = 1_700_000_000_000


def _mk_env():
    return make_envelope_v1(
        envelope_id="env-mldsa-001",
        mission_id="mars-sol-48",
        swarm_id="swarm-a",
        issuer="ground-control",
        key_id="k-mldsa-01",
        valid_from_ms=NOW_MS - 1_000,
        valid_until_ms=NOW_MS + 60_000,
        agent_allowlist=["agent-1"],
        capability_allowlist=["nav.move"],
        target_allowlist=["site-A"],
        mission_phase_allowlist=["SURFACE_OPS"],
        max_risk_tier=HIGH,
        power_min=40.0,
        bandwidth_min=10.0,
        thermal_max=85.0,
        rules=[{"capability": "nav.move", "target": "site-A", "boundary": AUTO_ALLOW}],
    )


def _keypair():
    if not pqc.is_mldsa65_available():
        pytest.skip("ML-DSA-65 provider unavailable")
    dsa = MLDSA65()
    return MLDSAKeyPair(public_key=dsa.public_key, secret_key=dsa.secret_key)


def test_mldsa_envelope_roundtrips_with_public_key_only():
    kp = _keypair()
    signed = sign_envelope_mldsa(_mk_env(), kp)
    # real ML-DSA-65 signature, not a 32-byte HMAC tag
    assert len(bytes(signed.authority.signature)) > 1000
    ok, reason = verify_envelope_mldsa(signed, lambda i, k: kp.public_key, now_ms=NOW_MS)
    assert ok, reason


def test_mldsa_envelope_rejects_forged_signature():
    kp = _keypair()
    signed = sign_envelope_mldsa(_mk_env(), kp)
    signed.authority.signature = b"\x00" * len(bytes(signed.authority.signature))
    ok, reason = verify_envelope_mldsa(signed, lambda i, k: kp.public_key, now_ms=NOW_MS)
    assert not ok


def test_mldsa_envelope_rejects_tampered_payload():
    kp = _keypair()
    signed = sign_envelope_mldsa(_mk_env(), kp)
    # mutate a signed field after signing -> signed_payload_hash no longer matches
    signed.identity.mission_id = "tampered-mission"
    ok, reason = verify_envelope_mldsa(signed, lambda i, k: kp.public_key, now_ms=NOW_MS)
    assert not ok


def test_mldsa_envelope_rejects_wrong_public_key():
    kp = _keypair()
    other = _keypair()
    signed = sign_envelope_mldsa(_mk_env(), kp)
    ok, reason = verify_envelope_mldsa(signed, lambda i, k: other.public_key, now_ms=NOW_MS)
    assert not ok


@pytest.mark.parametrize("signature_provider", [(3, "HMAC-SHA512 simulation"), (1, "Dilithium3")])
def test_requires_standardized_signature_provider(monkeypatch, signature_provider):
    monkeypatch.setenv("SCBE_ALLOW_INSECURE_PQC", "1")
    monkeypatch.setattr(pqc, "_sig_provider", lambda: signature_provider)
    env = _mk_env()
    with pytest.raises(RuntimeError, match="requires a real ML-DSA-65 provider"):
        sign_envelope_mldsa(env, MLDSAKeyPair(public_key=b"", secret_key=b""))
    valid, reason = verify_envelope_mldsa(env, lambda i, k: b"", now_ms=NOW_MS)
    assert not valid
    assert "requires a real ML-DSA-65 provider" in reason


def test_pure_signature_provider_works_without_kem(monkeypatch):
    pure = pytest.importorskip("dilithium_py.ml_dsa").ML_DSA_65
    monkeypatch.setattr(pqc, "LIBOQS_AVAILABLE", False)
    monkeypatch.setattr(pqc, "PURE_PQC_AVAILABLE", False)
    monkeypatch.setattr(pqc, "_KyberPure", None)
    monkeypatch.setattr(pqc, "_DilithiumPure", pure)
    kp = _keypair()
    signed = sign_envelope_mldsa(_mk_env(), kp)
    assert verify_envelope_mldsa(signed, lambda i, k: kp.public_key, now_ms=NOW_MS) == (True, "ok")
