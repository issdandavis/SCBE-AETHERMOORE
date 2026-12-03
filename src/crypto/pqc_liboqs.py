#!/usr/bin/env python3
"""
Post-Quantum Cryptography Wrapper (liboqs Integration)
=======================================================
Provides ML-KEM-768 and ML-DSA-65 using liboqs or the pure Python implementations.
Simulation requires an explicit test/development opt-in.

NIST Standards:
- FIPS 203: ML-KEM (Module-Lattice Key Encapsulation Mechanism)
- FIPS 204: ML-DSA (Module-Lattice Digital Signature Algorithm)

Author: Issac Davis / SpiralVerse OS
Date: January 21, 2026
Patent: USPTO #63/961,403
"""

import hashlib
import hmac
import os
from typing import Tuple, Optional
from dataclasses import dataclass


def _load_oqs_module():
    """Load liboqs-python without letting optional backend bootstrap kill import."""
    import contextlib
    import sys

    try:
        # liboqs-python prints an informational banner to STDOUT on import
        # ("liboqs-python faulthandler is disabled"). Consumers of this module
        # sign lazily from CLIs whose stdout is a machine-readable JSON
        # contract, so route the banner to stderr where diagnostics belong.
        with contextlib.redirect_stdout(sys.stderr):
            import oqs as oqs_module

        return oqs_module
    except (Exception, SystemExit):
        # liboqs-python can raise SystemExit while trying to bootstrap missing
        # shared libraries. PQC is optional here, so fall back instead.
        return None


# Constants matching NIST specifications
MLKEM768_PK_LEN = 1184  # ML-KEM-768 public key size
MLKEM768_SK_LEN = 2400  # ML-KEM-768 secret key size
MLKEM768_CT_LEN = 1088  # ML-KEM-768 ciphertext size
MLKEM768_SS_LEN = 32  # Shared secret size

MLDSA65_PK_LEN = 1952  # ML-DSA-65 public key size
MLDSA65_SK_LEN = 4032  # ML-DSA-65 secret key size
MLDSA65_SIG_LEN = 3309  # ML-DSA-65 signature size

# Attempt to import liboqs
_FORCE_SKIP_LIBOQS = os.getenv("SCBE_FORCE_SKIP_LIBOQS", "").strip().lower() in {
    "1",
    "true",
    "yes",
}

if not _FORCE_SKIP_LIBOQS:
    oqs = _load_oqs_module()
    if oqs is not None:
        LIBOQS_AVAILABLE = True
        _LIBOQS_VERSION = getattr(oqs, "__version__", "unknown")
    else:
        # oqs may be installed without shared libs; treat as unavailable and fall back.
        LIBOQS_AVAILABLE = False
        _LIBOQS_VERSION = None
else:
    oqs = None
    LIBOQS_AVAILABLE = False
    _LIBOQS_VERSION = None

# Tier 2: Pure Python PQC (kyber-py + dilithium-py)
# No C compiler needed — just pip install kyber-py dilithium-py
try:
    from kyber_py.ml_kem import ML_KEM_768 as _KyberPure
except ImportError:
    _KyberPure = None

try:
    from dilithium_py.ml_dsa import ML_DSA_65 as _DilithiumPure
except ImportError:
    _DilithiumPure = None

PURE_PQC_AVAILABLE = _KyberPure is not None and _DilithiumPure is not None


def _kem_provider() -> tuple[int, str]:
    if LIBOQS_AVAILABLE:
        enabled = oqs.get_enabled_kem_mechanisms()
        for algorithm in ("ML-KEM-768", "Kyber768"):
            if algorithm in enabled:
                return 1, algorithm
    if _KyberPure is not None:
        return 2, "ML-KEM-768"
    return 3, "SHA-256 simulation"


def _sig_provider() -> tuple[int, str]:
    if LIBOQS_AVAILABLE:
        enabled = oqs.get_enabled_sig_mechanisms()
        for algorithm in ("ML-DSA-65", "Dilithium3"):
            if algorithm in enabled:
                return 1, algorithm
    if _DilithiumPure is not None:
        return 2, "ML-DSA-65"
    return 3, "HMAC-SHA512 simulation"


def _select_hash_sig_algorithm() -> Optional[str]:
    """Select the best available hash-based signature algorithm (FIPS 205 / SLH-DSA).

    Hash-based signatures are the 3rd NIST PQC type alongside lattice-based
    KEM (FIPS 203 ML-KEM-768) and lattice-based DSA (FIPS 204 ML-DSA-65).
    Security assumptions are orthogonal — breaking one does not break the others.
    Fallback chain: SLH-DSA-SHAKE-128S → SPHINCS+-SHAKE-128s-simple → None.
    """
    if not LIBOQS_AVAILABLE:
        return None
    enabled = oqs.get_enabled_sig_mechanisms()
    # FIPS 205 pure (no prehash) SHAKE-128 small parameter set — fastest verify
    for candidate in (
        "SLH_DSA_PURE_SHAKE_128S",
        "SLH-DSA-SHAKE-128s",
        "SPHINCS+-SHAKE-128s-simple",
        "SPHINCS+-shake-128s-simple",
    ):
        if candidate in enabled:
            return candidate
    return None


_KEM_ALG = _kem_provider()[1]
_SIG_ALG = _sig_provider()[1]
_HASH_SIG_ALG = _select_hash_sig_algorithm()  # FIPS 205 hash-based sig


def is_liboqs_available() -> bool:
    """Check if real liboqs is available."""
    return LIBOQS_AVAILABLE


def get_pqc_proof_tier() -> int:
    """Return the weakest tier of the selected KEM and signature providers."""
    return max(_kem_provider()[0], _sig_provider()[0])


def get_pqc_backend() -> str:
    """Describe the selected KEM and signature providers."""
    return get_pqc_governance_status()["backend"]


def get_pqc_governance_status() -> dict[str, object]:
    """Report per-primitive providers and whether both operations use real PQC."""
    kem_tier, kem_algorithm = _kem_provider()
    sig_tier, sig_algorithm = _sig_provider()
    tier = max(kem_tier, sig_tier)
    stub_enabled = _stub_enabled()
    names = {
        1: f"liboqs ({_LIBOQS_VERSION})",
        2: "pure-python (kyber-py/dilithium-py)",
        3: "stub (SHA-256/HMAC simulation)" if stub_enabled else "unavailable",
    }
    proof = {
        1: "native_quantum_resistant",
        2: "pure_python_quantum_resistant",
        3: "deterministic_classical_fallback" if stub_enabled else "unavailable",
    }[tier]
    backend = names[tier]
    if kem_tier != sig_tier:
        backend = f"KEM: {names[kem_tier]}, signature: {names[sig_tier]}"
        if tier == 2:
            proof = "mixed_quantum_resistant"

    return {
        "tier": tier,
        "proof": proof,
        "backend": backend,
        "quantum_resistant": tier < 3,
        "liboqs_available": LIBOQS_AVAILABLE,
        "pure_pqc_available": _KyberPure is not None and _DilithiumPure is not None,
        "force_skip_liboqs": _FORCE_SKIP_LIBOQS,
        "kem_tier": kem_tier,
        "sig_tier": sig_tier,
        "kem_algorithm": "unavailable" if kem_tier == 3 and not stub_enabled else kem_algorithm,
        "sig_algorithm": "unavailable" if sig_tier == 3 and not stub_enabled else sig_algorithm,
        "hash_sig_algorithm": _select_hash_sig_algorithm(),
    }


def is_mldsa65_available() -> bool:
    """Whether the selected signature provider implements standardized ML-DSA-65."""
    status = get_pqc_governance_status()
    return status["sig_tier"] in (1, 2) and status["sig_algorithm"] == "ML-DSA-65"


@dataclass
class MLKEMKeyPair:
    """ML-KEM-768 key pair container."""

    public_key: bytes
    secret_key: bytes


@dataclass
class MLDSAKeyPair:
    """ML-DSA-65 key pair container."""

    public_key: bytes
    secret_key: bytes


# =============================================================================
# ML-KEM-768 (Kyber) Implementation
# =============================================================================


def _stub_enabled() -> bool:
    return os.environ.get("SCBE_ALLOW_INSECURE_PQC", "").strip().lower() in {"1", "true", "yes"}


def _require_real_pqc_or_optin(primitive: str) -> None:
    """Fail closed: refuse the insecure SHA-256/HMAC simulation unless explicitly opted in.

    The Tier-3 simulation is NOT quantum-resistant (it is SHA-256/HMAC, not ML-KEM/ML-DSA).
    Returning it silently would let a deployment believe it has PQC when it does not.
    Set SCBE_ALLOW_INSECURE_PQC=1 to permit it for local testing only.
    """
    if _stub_enabled():
        return
    raise RuntimeError(
        f"{primitive}: no real post-quantum backend available. Refusing the SHA-256/HMAC simulation, "
        "which is NOT quantum-resistant. "
        "Install liboqs-python, or set SCBE_ALLOW_INSECURE_PQC=1 to allow the insecure "
        "simulation for local testing ONLY (never in production)."
    )


def _check_seed(seed: Optional[bytes]) -> None:
    if seed is not None and (not isinstance(seed, bytes) or len(seed) != 32):
        raise ValueError("Expected a 32-byte key generation seed")


def _native_keys(factory, algorithm: str, standard: str, seed: Optional[bytes], pure) -> tuple[bytes, bytes]:
    with factory(algorithm) as native:
        if seed is None:
            public = native.generate_keypair()
        elif getattr(native, "length_keypair_seed", 0) == len(seed) and hasattr(native, "generate_keypair_seed"):
            public = native.generate_keypair_seed(seed)
        elif algorithm == standard and pure is not None:
            # Some liboqs-python versions expose only random keygen (notably ML-DSA).
            # The pure FIPS implementation emits standard raw keys accepted by liboqs.
            return pure.key_derive(seed)
        else:
            raise RuntimeError(f"{algorithm}: deterministic key generation is unavailable on this installation")
        return public, native.export_secret_key()


def _check_restored_keys(keypair, public_length: int, secret_length: int) -> None:
    if not isinstance(keypair.public_key, bytes) or len(keypair.public_key) != public_length:
        raise ValueError(f"Expected a {public_length}-byte public key")
    if not isinstance(keypair.secret_key, bytes) or len(keypair.secret_key) != secret_length:
        raise ValueError(f"Expected a {secret_length}-byte secret key")


def _stub_kem_public(secret_key: bytes) -> bytes:
    return hashlib.shake_256(b"SCBE/stub/ML-KEM/pk" + secret_key).digest(MLKEM768_PK_LEN)


class MLKEM768:
    """
    ML-KEM-768 Key Encapsulation Mechanism (NIST FIPS 203).

    Uses liboqs or the Python ML-KEM implementation when available.
    The opt-in simulation is only for functional tests and provides no secrecy.

    Real ML-KEM-768 security level: NIST Level 3 (~AES-192 equivalent)
    """

    def __init__(self, seed: Optional[bytes] = None):
        """
        Initialize ML-KEM-768 with optional seed for deterministic key generation.

        Args:
            seed: 32-byte seed for deterministic key generation (optional)
        """
        _check_seed(seed)
        self._tier, self._algorithm = _kem_provider()
        # The wrapper accepts a 32-byte seed. FIPS 203 key derivation takes (d, z), 64 bytes.
        seed64 = None if seed is None else hashlib.shake_256(b"SCBE/ML-KEM-768/keygen/v1" + seed).digest(64)
        if self._tier == 1:
            self._public_key, self._secret_key = _native_keys(
                oqs.KeyEncapsulation, self._algorithm, "ML-KEM-768", seed64, _KyberPure
            )
        elif self._tier == 2:
            self._public_key, self._secret_key = (
                _KyberPure.keygen() if seed64 is None else _KyberPure.key_derive(seed64)
            )
        else:
            _require_real_pqc_or_optin("ML-KEM-768")
            entropy = os.urandom(32) if seed is None else seed
            self._secret_key = hashlib.shake_256(b"SCBE/stub/ML-KEM/sk" + entropy).digest(MLKEM768_SK_LEN)
            self._public_key = _stub_kem_public(self._secret_key)

    @property
    def public_key(self) -> bytes:
        """Get the public key."""
        return self._public_key

    @property
    def secret_key(self) -> bytes:
        """Get the secret key."""
        return self._secret_key

    def encapsulate(self, public_key: Optional[bytes] = None) -> Tuple[bytes, bytes]:
        """
        Generate ciphertext and shared secret.

        Args:
            public_key: Recipient's public key (defaults to own key for testing)

        Returns:
            Tuple of (ciphertext, shared_secret)
        """
        pk = self._public_key if public_key is None else public_key

        if self._tier == 1:
            with oqs.KeyEncapsulation(self._algorithm) as kem:
                return kem.encap_secret(pk)
        if self._tier == 2:
            ss, ct = _KyberPure.encaps(pk)
            return ct, ss
        if len(pk) != MLKEM768_PK_LEN:
            raise ValueError("Invalid ML-KEM simulation public key length")
        ct = os.urandom(MLKEM768_CT_LEN)
        return ct, hashlib.sha256(pk + ct).digest()

    def decapsulate(self, ciphertext: bytes) -> bytes:
        """
        Recover shared secret from ciphertext.

        Args:
            ciphertext: The encapsulated ciphertext

        Returns:
            The shared secret (32 bytes)
        """
        if self._tier == 1:
            with oqs.KeyEncapsulation(self._algorithm, secret_key=self._secret_key) as kem:
                return kem.decap_secret(ciphertext)
        if self._tier == 2:
            return _KyberPure.decaps(self._secret_key, ciphertext)
        if len(ciphertext) != MLKEM768_CT_LEN:
            raise ValueError("Invalid ML-KEM simulation ciphertext length")
        return hashlib.sha256(_stub_kem_public(self._secret_key) + ciphertext).digest()

    @classmethod
    def from_keypair(cls, keypair: MLKEMKeyPair) -> "MLKEM768":
        """Create instance from existing key pair."""
        instance = cls.__new__(cls)
        instance._tier, instance._algorithm = _kem_provider()
        if instance._tier == 1:
            with oqs.KeyEncapsulation(instance._algorithm) as native:
                _check_restored_keys(keypair, native.length_public_key, native.length_secret_key)
        else:
            if instance._tier == 3:
                _require_real_pqc_or_optin("ML-KEM-768")
            _check_restored_keys(keypair, MLKEM768_PK_LEN, MLKEM768_SK_LEN)
        if instance._tier == 3 and not hmac.compare_digest(keypair.public_key, _stub_kem_public(keypair.secret_key)):
            raise ValueError("Incompatible simulation key pair; regenerate the test keys")
        instance._public_key = keypair.public_key
        instance._secret_key = keypair.secret_key
        return instance


# =============================================================================
# ML-DSA-65 (Dilithium) Implementation
# =============================================================================


class MLDSA65:
    """
    ML-DSA-65 Digital Signature Algorithm (NIST FIPS 204).

    Uses liboqs or the Python ML-DSA implementation when available.
    The simulation is NOT quantum-resistant but provides equivalent API for testing.

    Real ML-DSA-65 security level: NIST Level 3 (~AES-192 equivalent)
    """

    def __init__(self, seed: Optional[bytes] = None):
        """
        Initialize ML-DSA-65 with optional seed for deterministic key generation.

        Args:
            seed: 32-byte seed for deterministic key generation (optional)
        """
        _check_seed(seed)
        self._tier, self._algorithm = _sig_provider()
        if self._tier == 1:
            self._public_key, self._secret_key = _native_keys(
                oqs.Signature, self._algorithm, "ML-DSA-65", seed, _DilithiumPure
            )
        elif self._tier == 2:
            self._public_key, self._secret_key = (
                _DilithiumPure.keygen() if seed is None else _DilithiumPure.key_derive(seed)
            )
        else:
            _require_real_pqc_or_optin("ML-DSA-65")
            entropy = os.urandom(32) if seed is None else seed
            self._public_key = hashlib.shake_256(b"SCBE/stub/ML-DSA/pk" + entropy).digest(MLDSA65_PK_LEN)
            self._secret_key = hashlib.shake_256(b"SCBE/stub/ML-DSA/sk" + entropy).digest(MLDSA65_SK_LEN)

    @property
    def public_key(self) -> bytes:
        """Get the public key."""
        return self._public_key

    @property
    def secret_key(self) -> bytes:
        """Get the secret key."""
        return self._secret_key

    def sign(self, message: bytes) -> bytes:
        """
        Sign a message.

        Args:
            message: The message to sign

        Returns:
            The signature bytes
        """
        if self._tier == 1:
            with oqs.Signature(self._algorithm, secret_key=self._secret_key) as signer:
                return signer.sign(message)
        if self._tier == 2:
            # Tier 2: Pure Python ML-DSA-65
            return _DilithiumPure.sign(self._secret_key, message)

        # Tier 3: HMAC-SHA512 simulation (NOT quantum-resistant)
        sig_core = hmac.new(self._secret_key[:32], message, hashlib.sha512).digest()
        return sig_core + os.urandom(MLDSA65_SIG_LEN - 64)

    def verify(self, message: bytes, signature: bytes) -> bool:
        """
        Verify a signature.

        Args:
            message: The original message
            signature: The signature to verify

        Returns:
            True if valid, False otherwise
        """
        if self._tier == 1:
            with oqs.Signature(self._algorithm) as verifier:
                return bool(verifier.verify(message, signature, self._public_key))
        if self._tier == 2:
            # Tier 2: Pure Python ML-DSA-65
            return _DilithiumPure.verify(self._public_key, message, signature)

        # Tier 3: HMAC-SHA512 simulation
        expected_core = hmac.new(self._secret_key[:32], message, hashlib.sha512).digest()
        return hmac.compare_digest(expected_core, signature[:64])

    @classmethod
    def from_keypair(cls, keypair: MLDSAKeyPair) -> "MLDSA65":
        """Create instance from an existing key pair (e.g. loaded from disk).

        Critically, the loaded secret key is bound into the liboqs ``Signature``
        object via ``secret_key=`` so that ``sign()`` uses *this* key. Constructing
        ``oqs.Signature(alg)`` without it leaves the object with no usable signing
        key, and signatures it produces will not verify against ``public_key`` —
        which silently breaks cross-process / persisted-identity signing.
        """
        instance = cls.__new__(cls)
        instance._tier, instance._algorithm = _sig_provider()
        if instance._tier == 1:
            with oqs.Signature(instance._algorithm) as native:
                _check_restored_keys(keypair, native.length_public_key, native.length_secret_key)
        else:
            if instance._tier == 3:
                _require_real_pqc_or_optin("ML-DSA-65")
            _check_restored_keys(keypair, MLDSA65_PK_LEN, MLDSA65_SK_LEN)
        instance._public_key = keypair.public_key
        instance._secret_key = keypair.secret_key
        return instance

    @staticmethod
    def verify_with_public_key(public_key: bytes, message: bytes, signature: bytes) -> bool:
        """Verify an ML-DSA-65 signature against a public key only (no secret key).

        For verifiers that hold the signer's public key but not its secret — e.g.
        governance-authority verification, where the secret never leaves the signer.
        Fail-closed: refuses (raises) rather than invent a result if no real backend.
        """
        tier, algorithm = _sig_provider()
        if tier == 1:
            with oqs.Signature(algorithm) as verifier:
                return bool(verifier.verify(message, signature, public_key))
        if tier == 2:
            return bool(_DilithiumPure.verify(public_key, message, signature))
        raise RuntimeError(
            "ML-DSA-65 verify_with_public_key requires a real PQC backend (liboqs or "
            "pure-PQC); refusing to synthesize a verification result."
        )


# =============================================================================
# DUAL LATTICE CONSENSUS HELPERS
# =============================================================================


def create_dual_lattice_keys(seed: Optional[bytes] = None) -> Tuple[MLKEM768, MLDSA65]:
    """
    Create a paired set of ML-KEM and ML-DSA keys for dual lattice consensus.

    The dual lattice requires BOTH algorithms to agree for authorization.
    This provides defense-in-depth against cryptanalytic breakthroughs.

    Args:
        seed: Optional shared seed for deterministic key generation

    Returns:
        Tuple of (MLKEM768 instance, MLDSA65 instance)
    """
    if seed is None:
        return MLKEM768(), MLDSA65()
    _check_seed(seed)
    # Derive distinct seeds for each algorithm (domain separation)
    kem_seed = hashlib.sha256(seed + b"dual_kem").digest()
    dsa_seed = hashlib.sha256(seed + b"dual_dsa").digest()

    return MLKEM768(kem_seed), MLDSA65(dsa_seed)


def compute_consensus_hash(kem_shared_secret: bytes, dsa_signature: bytes, context: bytes = b"") -> bytes:
    """
    Compute dual lattice consensus hash.

    Both ML-KEM shared secret and ML-DSA signature must be valid
    for the consensus to be meaningful.

    Args:
        kem_shared_secret: The ML-KEM shared secret
        dsa_signature: The ML-DSA signature
        context: Optional context binding

    Returns:
        32-byte consensus hash
    """
    # Domain-separated hashes
    kem_hash = hashlib.sha256(kem_shared_secret + b"kem_domain").digest()
    dsa_hash = hashlib.sha256(dsa_signature[:64] + b"dsa_domain").digest()

    # Final consensus binding
    return hashlib.sha256(kem_hash + dsa_hash + context).digest()


# =============================================================================
# TESTING AND DIAGNOSTICS
# =============================================================================


def run_pqc_diagnostics():
    """Run diagnostics to verify PQC implementation."""
    print("=" * 60)
    print("POST-QUANTUM CRYPTOGRAPHY DIAGNOSTICS")
    print("=" * 60)
    status = get_pqc_governance_status()
    print(f"\nBackend: {status['backend']}")
    print(f"KEM: {status['kem_algorithm']} (tier {status['kem_tier']})")
    print(f"Signature: {status['sig_algorithm']} (tier {status['sig_tier']})")
    print(f"liboqs available: {is_liboqs_available()}")

    print("\n--- ML-KEM-768 Test ---")
    kem = MLKEM768()
    print(f"Public key size: {len(kem.public_key)} bytes")
    print(f"Secret key size: {len(kem.secret_key)} bytes")
    ct, ss = kem.encapsulate()
    print(f"Ciphertext size: {len(ct)} bytes")
    print(f"Shared secret size: {len(ss)} bytes")
    ss2 = kem.decapsulate(ct)
    print(f"Decapsulation matches: {ss == ss2}")

    print("\n--- ML-DSA-65 Test ---")
    dsa = MLDSA65()
    print(f"Public key size: {len(dsa.public_key)} bytes")
    print(f"Secret key size: {len(dsa.secret_key)} bytes")
    message = b"Test message for signature"
    sig = dsa.sign(message)
    print(f"Signature size: {len(sig)} bytes")
    valid = dsa.verify(message, sig)
    print(f"Signature valid: {valid}")

    print("\n--- Dual Lattice Consensus ---")
    kem, dsa = create_dual_lattice_keys()
    _, consensus_secret = kem.encapsulate()
    sig = dsa.sign(b"authorization_request")
    consensus = compute_consensus_hash(consensus_secret, sig)
    print(f"Consensus hash: {consensus.hex()[:32]}...")

    print("\n" + "=" * 60)
    if not (ss2 == ss and valid):
        print("PQC self-test failed")
    elif status["quantum_resistant"]:
        print("Real post-quantum key exchange and signatures verified")
    else:
        print("DEVELOPMENT MODE: simulation enabled for at least one operation")
    print("=" * 60)


if __name__ == "__main__":
    run_pqc_diagnostics()
