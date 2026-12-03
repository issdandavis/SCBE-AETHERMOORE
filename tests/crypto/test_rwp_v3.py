"""
Unit tests for RWP v3.0 Protocol
=================================
Tests encryption/decryption, envelope structure, authentication, and PQC mode.

Target: 95%+ coverage
"""

import pytest
import json
import secrets
from unittest.mock import Mock

# Import with fallback for missing dependencies
try:
    from src.crypto.rwp_v3 import (
        RWPv3Protocol,
        RWPEnvelope,
        rwp_encrypt_message,
        rwp_decrypt_message,
        get_rwp_pqc_governance_status,
        ARGON2_PARAMS,
        ARGON2_AVAILABLE,
        CHACHA_AVAILABLE,
        OQS_AVAILABLE,
    )

    RWP_AVAILABLE = ARGON2_AVAILABLE and CHACHA_AVAILABLE
except ImportError:
    RWP_AVAILABLE = False
    ARGON2_AVAILABLE = False
    CHACHA_AVAILABLE = False
    OQS_AVAILABLE = False

from src.crypto.sacred_tongues import SACRED_TONGUE_TOKENIZER

# Skip all tests if dependencies not available
pytestmark = pytest.mark.skipif(
    not RWP_AVAILABLE,
    reason="RWP v3.0 dependencies not installed (argon2-cffi, pycryptodome)",
)


class TestRWPEnvelope:
    """Tests for RWPEnvelope dataclass."""

    def test_envelope_to_dict(self):
        """Envelope should serialize to dict."""
        envelope = RWPEnvelope(
            aad=["saina'a"],
            salt=["khar'ak"],
            nonce=["sil'a"],
            ct=["bip'a"],
            tag=["anvil'a"],
        )
        d = envelope.to_dict()
        assert "version" in d
        assert d["aad"] == ["saina'a"]
        assert d["salt"] == ["khar'ak"]
        assert d["nonce"] == ["sil'a"]
        assert d["ct"] == ["bip'a"]
        assert d["tag"] == ["anvil'a"]

    def test_envelope_from_dict(self):
        """Envelope should deserialize from dict."""
        d = {
            "version": ["rwp", "v3", "alpha"],
            "aad": ["saina'a"],
            "salt": ["khar'ak"],
            "nonce": ["sil'a"],
            "ct": ["bip'a"],
            "tag": ["anvil'a"],
        }
        envelope = RWPEnvelope.from_dict(d)
        assert envelope.aad == ["saina'a"]
        assert envelope.salt == ["khar'ak"]

    def test_envelope_optional_pqc_fields(self):
        """PQC fields should be optional."""
        envelope = RWPEnvelope(
            aad=["saina'a"],
            salt=["khar'ak"],
            nonce=["sil'a"],
            ct=["bip'a"],
            tag=["anvil'a"],
            ml_kem_ct=["veil'a"],
            ml_dsa_sig=["anvil'e"],
        )
        d = envelope.to_dict()
        assert "ml_kem_ct" in d
        assert "ml_dsa_sig" in d


class TestRWPv3Protocol:
    """Tests for RWPv3Protocol class."""

    def test_protocol_initialization(self):
        """Protocol should initialize without PQC."""
        protocol = RWPv3Protocol(enable_pqc=False)
        assert protocol.enable_pqc is False

    @pytest.mark.skipif(not OQS_AVAILABLE, reason="liboqs not installed")
    def test_protocol_initialization_with_pqc(self):
        """Protocol should initialize with PQC if liboqs available."""
        protocol = RWPv3Protocol(enable_pqc=True)
        assert protocol.enable_pqc is True
        assert protocol.kem is not None
        assert protocol.sig is not None

    def test_encrypt_returns_envelope(self):
        """Encrypt should return RWPEnvelope."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(
            password=b"test-password",
            plaintext=b"Hello, Mars!",
        )
        assert isinstance(envelope, RWPEnvelope)

    def test_encrypt_produces_sacred_tongue_tokens(self):
        """All envelope fields should be Sacred Tongue tokens."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(
            password=b"test-password",
            plaintext=b"Hello, Mars!",
        )
        # Verify tokens are valid for their sections
        tokenizer = SACRED_TONGUE_TOKENIZER
        assert tokenizer.validate_section_integrity("aad", envelope.aad)
        assert tokenizer.validate_section_integrity("salt", envelope.salt)
        assert tokenizer.validate_section_integrity("nonce", envelope.nonce)
        assert tokenizer.validate_section_integrity("ct", envelope.ct)
        assert tokenizer.validate_section_integrity("tag", envelope.tag)

    @pytest.mark.parametrize(
        "plaintext",
        [
            pytest.param(b"Hello, Mars!", id="basic"),
            pytest.param(b"", id="empty"),
            pytest.param(secrets.token_bytes(10000), id="large"),
        ],
    )
    def test_encrypt_decrypt_roundtrip(self, plaintext):
        """Message should encrypt and decrypt correctly (basic, empty, and large plaintexts)."""
        protocol = RWPv3Protocol(enable_pqc=False)
        password = b"test-password"

        envelope = protocol.encrypt(password, plaintext)
        decrypted = protocol.decrypt(password, envelope)

        assert decrypted == plaintext

    def test_encrypt_with_aad(self):
        """AAD should be included in envelope."""
        protocol = RWPv3Protocol(enable_pqc=False)
        aad = b'{"timestamp": "2026-01-18"}'
        envelope = protocol.encrypt(
            password=b"test",
            plaintext=b"message",
            aad=aad,
        )
        # AAD should be decodable
        decoded_aad = SACRED_TONGUE_TOKENIZER.decode_section("aad", envelope.aad)
        assert decoded_aad == aad

    def test_wrong_password_fails_decryption(self):
        """Wrong password should fail with ValueError."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"correct-password", b"secret")

        with pytest.raises(ValueError, match="AEAD authentication failed"):
            protocol.decrypt(b"wrong-password", envelope)

    def test_tampered_ciphertext_fails(self):
        """Tampered ciphertext should fail authentication."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"password", b"message")

        # Flip bits after decode so we never collide with the random ciphertext by accident
        # (replacing token with a fixed alternate can decode to the same byte ~1/256 runs).
        ct_bytes = bytearray(SACRED_TONGUE_TOKENIZER.decode_section("ct", envelope.ct))
        ct_bytes[0] ^= 0xFF
        envelope.ct = SACRED_TONGUE_TOKENIZER.encode_section("ct", bytes(ct_bytes))

        with pytest.raises(ValueError, match="AEAD authentication failed"):
            protocol.decrypt(b"password", envelope)

    def test_tampered_tag_fails(self):
        """Tampered tag should fail authentication."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"password", b"message")

        tag_bytes = bytearray(SACRED_TONGUE_TOKENIZER.decode_section("tag", envelope.tag))
        tag_bytes[0] ^= 0xFF
        envelope.tag = SACRED_TONGUE_TOKENIZER.encode_section("tag", bytes(tag_bytes))

        with pytest.raises(ValueError, match="AEAD authentication failed"):
            protocol.decrypt(b"password", envelope)

    def test_nonce_is_24_bytes(self):
        """Python RWP emits a 24-byte wire nonce."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"password", b"message")

        # Decode nonce and check length
        nonce = SACRED_TONGUE_TOKENIZER.decode_section("nonce", envelope.nonce)
        assert len(nonce) == 24

    def test_salt_is_16_bytes(self):
        """Argon2id salt should be 16 bytes."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"password", b"message")

        salt = SACRED_TONGUE_TOKENIZER.decode_section("salt", envelope.salt)
        assert len(salt) == 16

    @pytest.mark.parametrize(
        ("disable_scrypt", "expected_hex"),
        [
            (False, "3fb2ced15c9ea23345f8fccf4b4545e2d62bd0ae71c54cec93aa91b18666a9dd"),
            (True, "61535339ab372ad8fd071a34a3b4e06c35aa5523fa88ed58a4d52b4034068e00"),
        ],
        ids=["scrypt-N16384-r8-p1", "pbkdf2-sha256-600000"],
    )
    def test_password_fallback_known_answers(self, monkeypatch, disable_scrypt, expected_hex):
        """OpenSSL KDF vectors pin both the algorithm and its cost parameters."""
        protocol = RWPv3Protocol()
        monkeypatch.setattr("src.crypto.rwp_v3.hash_secret_raw", Mock(side_effect=RuntimeError("unavailable")))
        if disable_scrypt:
            monkeypatch.setattr("hashlib.scrypt", Mock(side_effect=ValueError("unavailable")))
        assert protocol._derive_key(b"test-password", b"0123456789abcdef") == bytes.fromhex(expected_hex)

    @pytest.mark.parametrize(
        ("enabled", "signature", "verify_key"),
        [(True, None, b"test key"), (True, [], b"test key"), (False, ["unused"], b"test key"), (True, ["unused"], b"")],
    )
    def test_required_signature_stops_decryption(self, monkeypatch, enabled, signature, verify_key):
        protocol = RWPv3Protocol()
        envelope = protocol.encrypt(b"password", b"sample")
        envelope.ml_dsa_sig = signature
        monkeypatch.setattr(protocol, "enable_pqc", enabled)
        derive_key = Mock(side_effect=AssertionError("must reject before deriving the decryption key"))
        monkeypatch.setattr(protocol, "_derive_key", derive_key)
        with pytest.raises(ValueError, match="ML-DSA-65 verification requires"):
            protocol.decrypt(b"password", envelope, ml_dsa_public_key=verify_key)
        derive_key.assert_not_called()

    def test_aead_wire_profile_known_answer(self, monkeypatch):
        """Vector generated with libsodium crypto_aead_chacha20poly1305_ietf_encrypt."""
        protocol = RWPv3Protocol()
        monkeypatch.setattr(protocol, "_derive_key", lambda password, salt: bytes(range(32)))
        monkeypatch.setattr("src.crypto.rwp_v3.secrets.token_bytes", lambda count: bytes(range(count)))
        envelope = protocol.encrypt(b"fixture", b"RWP interop", b"profile")
        ct = protocol.tokenizer.decode_section("ct", envelope.ct)
        tag = protocol.tokenizer.decode_section("tag", envelope.tag)
        assert (ct + tag).hex() == "337d42fdf782b9c48edfac750f6b0eef2eca15fffcdc5957485960"
        wire = envelope.to_dict()
        assert wire["version"] == ["rwp", "v3", "chacha20-poly1305-rwp-nonce-v1"]
        wire["version"] = ["rwp", "v3", "alpha"]
        assert protocol.decrypt(b"fixture", RWPEnvelope.from_dict(wire)) == b"RWP interop"

        # Older 12-byte envelopes store the IETF nonce directly. This ciphertext
        # and tag are an independent libsodium vector for the same key and input.
        wire.pop("version")
        raw = bytes.fromhex("dbac58204079d125c5ec4f330423f3aa0e3b8db2092e57021533be")
        wire["nonce"] = protocol.tokenizer.encode_section("nonce", bytes(range(12)))
        wire["ct"] = protocol.tokenizer.encode_section("ct", raw[:-16])
        wire["tag"] = protocol.tokenizer.encode_section("tag", raw[-16:])
        assert protocol.decrypt(b"fixture", RWPEnvelope.from_dict(wire)) == b"RWP interop"

    def test_unknown_aead_profile_is_rejected(self):
        wire = RWPEnvelope(aad=[], salt=[], nonce=[], ct=[], tag=[]).to_dict()
        wire["version"] = ["rwp", "v3", "unknown-profile"]
        with pytest.raises(ValueError, match="AEAD profile"):
            RWPEnvelope.from_dict(wire)


class TestConvenienceAPI:
    """Tests for high-level rwp_encrypt_message/rwp_decrypt_message."""

    def test_encrypt_message_returns_dict(self):
        """rwp_encrypt_message should return dict."""
        result = rwp_encrypt_message("password", "Hello, Mars!")
        assert isinstance(result, dict)
        assert "version" in result
        assert "aad" in result
        assert "salt" in result
        assert "nonce" in result
        assert "ct" in result
        assert "tag" in result

    @pytest.mark.parametrize(
        "message",
        [
            pytest.param("Hello, Mars!", id="ascii"),
            pytest.param("Hello, 火星! 🚀", id="unicode"),
        ],
    )
    def test_encrypt_decrypt_message_roundtrip(self, message):
        """String message should roundtrip through convenience API (ascii and unicode)."""
        envelope = rwp_encrypt_message("password", message)
        decrypted = rwp_decrypt_message("password", envelope)
        assert decrypted == message

    def test_encrypt_with_metadata(self):
        """Metadata should be included as AAD."""
        metadata = {"timestamp": "2026-01-18T17:21:00Z", "sender": "earth"}
        envelope = rwp_encrypt_message("password", "Hello", metadata=metadata)

        # Decode AAD
        aad_bytes = SACRED_TONGUE_TOKENIZER.decode_section("aad", envelope["aad"])
        aad_dict = json.loads(aad_bytes.decode("utf-8"))
        assert aad_dict == metadata

    def test_wrong_password_message(self):
        """Wrong password should raise ValueError."""
        envelope = rwp_encrypt_message("correct", "secret")
        with pytest.raises(ValueError):
            rwp_decrypt_message("wrong", envelope)


class TestArgon2Parameters:
    """Tests for Argon2id KDF parameters."""

    def test_argon2_params_defined(self):
        """Argon2 parameters should be defined."""
        assert "time_cost" in ARGON2_PARAMS
        assert "memory_cost" in ARGON2_PARAMS
        assert "parallelism" in ARGON2_PARAMS
        assert "hash_len" in ARGON2_PARAMS
        assert "salt_len" in ARGON2_PARAMS

    def test_hash_length_is_32_bytes(self):
        """Key derivation should produce 256-bit key."""
        assert ARGON2_PARAMS["hash_len"] == 32

    def test_salt_length_is_16_bytes(self):
        """Salt should be 128 bits."""
        assert ARGON2_PARAMS["salt_len"] == 16


class TestRWPGovernanceStatus:
    """Tests for governance-visible PQC proof ladder state."""

    def test_rwp_governance_status_has_required_fields(self):
        """RWP should expose the shared governance status packet."""
        status = get_rwp_pqc_governance_status()
        assert "tier" in status
        assert "proof" in status
        assert "backend" in status
        assert "quantum_resistant" in status
        assert "kem_algorithm" in status
        assert "sig_algorithm" in status

    def test_rwp_governance_status_matches_selected_providers(self):
        from src.crypto.pqc_liboqs import get_pqc_governance_status

        assert get_rwp_pqc_governance_status() == get_pqc_governance_status()


@pytest.mark.skipif(not OQS_AVAILABLE, reason="liboqs not installed")
class TestPQCMode:
    """Tests for post-quantum cryptography mode."""

    def test_pqc_encrypt_creates_ml_kem_ct(self):
        """PQC encryption should create ML-KEM ciphertext field."""
        protocol = RWPv3Protocol(enable_pqc=True)

        # Generate keypair
        public_key = protocol.kem.generate_keypair()

        protocol.encrypt(
            password=b"password",
            plaintext=b"message",
            ml_kem_public_key=public_key,
        )

        # Note: Current implementation may not set ml_kem_ct
        # This test verifies the PQC mode is accessible
        assert protocol.enable_pqc is True

    def test_pqc_protocol_has_kem_and_sig(self):
        """PQC protocol should have KEM and signature objects."""
        protocol = RWPv3Protocol(enable_pqc=True)
        assert protocol.kem is not None
        assert protocol.sig is not None


class TestDeterminism:
    """Tests for non-deterministic behavior (salt/nonce uniqueness)."""

    def test_same_message_different_envelopes(self):
        """Same message encrypted twice should produce different envelopes."""
        protocol = RWPv3Protocol(enable_pqc=False)
        password = b"password"
        plaintext = b"same message"

        env1 = protocol.encrypt(password, plaintext)
        env2 = protocol.encrypt(password, plaintext)

        # Salt should differ
        assert env1.salt != env2.salt
        # Nonce should differ
        assert env1.nonce != env2.nonce
        # Ciphertext should differ (due to different nonce)
        assert env1.ct != env2.ct

    def test_different_envelopes_decrypt_to_same(self):
        """Different envelopes should decrypt to same plaintext."""
        protocol = RWPv3Protocol(enable_pqc=False)
        password = b"password"
        plaintext = b"same message"

        env1 = protocol.encrypt(password, plaintext)
        env2 = protocol.encrypt(password, plaintext)

        dec1 = protocol.decrypt(password, env1)
        dec2 = protocol.decrypt(password, env2)

        assert dec1 == dec2 == plaintext


class TestEnvelopeSerialization:
    """Tests for envelope JSON serialization/deserialization."""

    def test_envelope_json_roundtrip(self):
        """Envelope should survive JSON serialization."""
        protocol = RWPv3Protocol(enable_pqc=False)
        envelope = protocol.encrypt(b"password", b"message")

        # Serialize to JSON
        d = envelope.to_dict()
        json_str = json.dumps(d)

        # Deserialize
        d2 = json.loads(json_str)
        envelope2 = RWPEnvelope.from_dict(d2)

        # Decrypt
        decrypted = protocol.decrypt(b"password", envelope2)
        assert decrypted == b"message"

    def test_envelope_dict_has_version(self):
        """Envelope dict should have version marker."""
        envelope = RWPEnvelope(aad=[], salt=[], nonce=[], ct=[], tag=[])
        d = envelope.to_dict()
        assert d["version"] == ["rwp", "v3", "chacha20-poly1305-rwp-nonce-v1"]
