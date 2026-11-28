"""SCBE control-plane guard for one-shot Shirudo deployments.

This module closes control-plane gaps that Shirudo deliberately leaves to an
operator: per-target authorization, short-lived intent, independent approval,
replay/rollback resistance, fail-closed workload admission, and exact
attestation expectations.

It does not replace Shirudo's kernel verifier or TPM verifier.  A production
``AttestationVerifier`` must obtain its result from those mechanisms.  Tongues,
GeoSeal context, lore, and a Sacred Egg shell are signed bindings; none of them
is treated as secret entropy or as authority by itself.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
import subprocess
import time
import unicodedata
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


DOMAIN = b"SCBE-SHIRUDO-DEPLOYMENT\0v1\0"
RECEIPT_DOMAIN = b"SCBE-SHIRUDO-RECEIPT\0v1\0"
MAX_SAFE_INTEGER = (1 << 53) - 1
TONGUES = frozenset({"KO", "AV", "RU", "CA", "UM", "DR"})
RUNTIMES = frozenset({"kernel_bpf", "java_agent"})
ACTIONS = frozenset({"LOAD", "UNLOAD"})
SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SHELL_RE = re.compile(r"^[0-9a-f]{64}$")
BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]*$")

ENVELOPE_FIELDS = frozenset({"schema", "packet_id", "packet", "signatures"})
SIGNATURE_FIELDS = frozenset({"key_id", "alg", "sig"})
PACKET_FIELDS = frozenset(
    {
        "version",
        "issuer",
        "audience",
        "target_id",
        "action",
        "sequence",
        "artifact",
        "expected_state",
        "context",
        "issued_at",
        "expires_at",
        "nonce",
        "policy_hash",
        "policy_version",
    }
)
ARTIFACT_FIELDS = frozenset(
    {
        "name",
        "sha256",
        "file_sha256",
        "oci_manifest_digest",
        "generation",
        "runtime",
        "attach_kinds",
        "capabilities",
        "jvm_targets",
    }
)
EXPECTED_STATE_FIELDS = frozenset(
    {
        "ak_name",
        "ek_name",
        "pcr9",
        "pcr11",
        "prior_chain_hash",
        "result_chain_hash",
        "config_root",
        "config_pcr",
    }
)
CONTEXT_FIELDS = frozenset({"owner_shell", "geoseal_context", "tongues", "lore_ref"})
POLICY_FIELDS = frozenset(
    {
        "schema",
        "audience",
        "target_id",
        "owner_shell",
        "geoseal_context",
        "trust_store_hash",
        "policy_version",
        "min_principals",
        "required_roles",
        "max_ttl_seconds",
        "clock_skew_seconds",
        "allowed_actions",
        "allowed_attach_kinds",
        "allowed_capabilities",
        "allowed_runtimes",
        "required_ak_name",
        "required_ek_name",
        "required_shirudo_version_id",
        "required_pcr9",
        "required_pcr11",
        "required_config_pcr",
        "allowed_config_roots",
        "genesis_chain_hash",
        "postcondition",
    }
)
TRUST_FIELDS = frozenset({"schema", "keys"})
TRUST_KEY_FIELDS = frozenset(
    {
        "key_id",
        "principal",
        "roles",
        "public_key",
        "revoked",
        "not_before",
        "not_after",
    }
)


class GuardDecision(str, Enum):
    """The only externally meaningful deployment decisions."""

    ALLOW = "ALLOW"
    DENY = "DENY"
    QUARANTINE = "QUARANTINE"


@dataclass(frozen=True)
class GuardResult:
    decision: GuardDecision
    phase: str
    reason_code: str
    packet_id: str = ""
    operation_id: str = ""
    assurance_scope: str = "NONE"
    verified_principals: tuple[str, ...] = ()
    verified_roles: tuple[str, ...] = ()


class GuardValidationError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


class UnsafeConfiguration(GuardValidationError):
    """Receiver-owned policy or trust configuration is unsafe."""


class StateViolation(GuardValidationError):
    def __init__(self, code: str, detail: str, *, hold: bool = False):
        super().__init__(code, detail)
        self.hold = hold


def _expect_exact(value: Any, fields: frozenset[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GuardValidationError("SCHEMA_ERROR", f"{label} must be an object")
    actual = set(value)
    if actual != fields:
        raise GuardValidationError(
            "SCHEMA_ERROR",
            f"{label} fields differ: missing={sorted(fields - actual)} extra={sorted(actual - fields)}",
        )
    return value


def _validate_canonical_value(value: Any, *, key: bool = False) -> None:
    if key and not isinstance(value, str):
        raise GuardValidationError("NON_CANONICAL_PACKET", "object keys must be strings")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise GuardValidationError("NON_CANONICAL_PACKET", "integer exceeds 53-bit interoperability")
        return
    if isinstance(value, float):
        raise GuardValidationError("NON_CANONICAL_PACKET", "floats are forbidden")
    if isinstance(value, str):
        if unicodedata.normalize("NFC", value) != value:
            raise GuardValidationError("NON_CANONICAL_PACKET", "string is not NFC")
        if key and not value.isascii():
            raise GuardValidationError("NON_CANONICAL_PACKET", "object keys must be ASCII")
        return
    if isinstance(value, list):
        for item in value:
            _validate_canonical_value(item)
        return
    if isinstance(value, dict):
        for item_key, item_value in value.items():
            _validate_canonical_value(item_key, key=True)
            _validate_canonical_value(item_value)
        return
    raise GuardValidationError("NON_CANONICAL_PACKET", "unsupported JSON value")


def canonical_json(value: Any) -> bytes:
    """Strict, deterministic JSON used for policy hashes and signatures."""

    _validate_canonical_value(value)
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise GuardValidationError("NON_CANONICAL_PACKET", f"duplicate key: {key}")
        result[key] = value
    return result


def loads_json_strict(text: str) -> Any:
    """Parse JSON without silently accepting duplicates, floats, or NaN."""

    try:
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_float=lambda _: (_ for _ in ()).throw(
                GuardValidationError("NON_CANONICAL_PACKET", "floats are forbidden")
            ),
            parse_constant=lambda constant: (_ for _ in ()).throw(
                GuardValidationError("NON_CANONICAL_PACKET", f"{constant} is forbidden")
            ),
        )
    except json.JSONDecodeError as exc:
        raise GuardValidationError("MALFORMED_JSON", str(exc)) from exc
    _validate_canonical_value(value)
    return value


def load_json_strict(path: str | Path) -> Any:
    try:
        return loads_json_strict(Path(path).read_text(encoding="utf-8-sig"))
    except UnicodeError as exc:
        raise GuardValidationError("NON_CANONICAL_PACKET", "invalid UTF-8") from exc


def b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or "=" in value or BASE64URL_RE.fullmatch(value) is None:
        raise GuardValidationError("BAD_BASE64URL", "invalid or padded base64url")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, base64.binascii.Error) as exc:
        raise GuardValidationError("BAD_BASE64URL", "invalid base64url") from exc


def signing_input(packet: Mapping[str, Any]) -> bytes:
    return DOMAIN + canonical_json(dict(packet))


def packet_id(packet: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(signing_input(packet)).hexdigest()


def policy_id(policy: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(dict(policy))).hexdigest()


def trust_store_id(trust_store: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(dict(trust_store))).hexdigest()


def _is_nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _validate_unique_strings(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or any(not _is_nonempty_string(x) for x in value):
        raise GuardValidationError("SCHEMA_ERROR", f"{label} must be a string list")
    if not allow_empty and not value:
        raise GuardValidationError("SCHEMA_ERROR", f"{label} cannot be empty")
    if len(set(value)) != len(value):
        raise GuardValidationError("SCHEMA_ERROR", f"{label} contains duplicates")
    return value


def _require_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or SHA256_RE.fullmatch(value) is None:
        raise GuardValidationError("SCHEMA_ERROR", f"{label} must be sha256:<hex>")
    return value


def validate_policy(policy: Any) -> dict[str, Any]:
    policy = _expect_exact(policy, POLICY_FIELDS, "policy")
    if policy["schema"] != "scbe.shirudo-deployment-policy.v1":
        raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", "wrong policy schema")
    for field in (
        "audience",
        "target_id",
        "geoseal_context",
        "required_ak_name",
        "required_ek_name",
        "required_shirudo_version_id",
        "postcondition",
    ):
        if not _is_nonempty_string(policy[field]):
            raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", f"policy.{field} must be nonempty")
    if policy["postcondition"] != "exact_shirudo_attested_state_v1":
        raise UnsafeConfiguration(
            "UNSAFE_POSTCONDITION",
            "the deployment postcondition must require exact attested state",
        )
    if not isinstance(policy["owner_shell"], str) or SHELL_RE.fullmatch(policy["owner_shell"]) is None:
        raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", "owner_shell must be a Sacred Egg shell hex")
    for field in (
        "trust_store_hash",
        "required_pcr9",
        "required_pcr11",
        "required_config_pcr",
        "genesis_chain_hash",
    ):
        _require_hash(policy[field], f"policy.{field}")
    config_roots = _validate_unique_strings(policy["allowed_config_roots"], "policy.allowed_config_roots")
    if len(config_roots) != 1:
        raise UnsafeConfiguration("AMBIGUOUS_CONFIG_ROOT", "exactly one active config root is required")
    for root in config_roots:
        _require_hash(root, "policy.allowed_config_roots[]")
    if type(policy["policy_version"]) is not int or policy["policy_version"] < 1:
        raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", "policy_version must be a positive integer")
    if type(policy["min_principals"]) is not int or policy["min_principals"] < 2:
        raise UnsafeConfiguration("UNSAFE_QUORUM", "at least two independent principals are required")
    required_roles = set(_validate_unique_strings(policy["required_roles"], "policy.required_roles"))
    if not {"owner", "operator"}.issubset(required_roles):
        raise UnsafeConfiguration("UNSAFE_QUORUM", "owner and operator roles are mandatory")
    for field in ("max_ttl_seconds", "clock_skew_seconds"):
        if type(policy[field]) is not int or policy[field] < 0:
            raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", f"policy.{field} must be a nonnegative integer")
    if not 1 <= policy["max_ttl_seconds"] <= 3600:
        raise UnsafeConfiguration("UNSAFE_TTL", "max_ttl_seconds must be between 1 and 3600")
    allowed_actions = set(_validate_unique_strings(policy["allowed_actions"], "policy.allowed_actions"))
    if not allowed_actions.issubset(ACTIONS):
        raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", "unknown action")
    allowed_runtimes = set(_validate_unique_strings(policy["allowed_runtimes"], "policy.allowed_runtimes"))
    if not allowed_runtimes.issubset(RUNTIMES):
        raise UnsafeConfiguration("POLICY_SCHEMA_ERROR", "unknown runtime")
    _validate_unique_strings(policy["allowed_attach_kinds"], "policy.allowed_attach_kinds")
    _validate_unique_strings(policy["allowed_capabilities"], "policy.allowed_capabilities", allow_empty=True)
    canonical_json(policy)
    return policy


def validate_trust_store(trust: Any) -> dict[str, dict[str, Any]]:
    trust = _expect_exact(trust, TRUST_FIELDS, "trust store")
    if trust["schema"] != "scbe.shirudo-trust-store.v1":
        raise UnsafeConfiguration("TRUST_STORE_ERROR", "wrong trust-store schema")
    if not isinstance(trust["keys"], list) or not trust["keys"]:
        raise UnsafeConfiguration("TRUST_STORE_ERROR", "trust store has no keys")
    records: dict[str, dict[str, Any]] = {}
    principals: set[str] = set()
    roles: set[str] = set()
    public_keys: set[bytes] = set()
    for raw_record in trust["keys"]:
        record = _expect_exact(raw_record, TRUST_KEY_FIELDS, "trust key")
        if not _is_nonempty_string(record["key_id"]) or not _is_nonempty_string(record["principal"]):
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "key_id and principal are required")
        if record["key_id"] in records:
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "duplicate key_id")
        key_roles = _validate_unique_strings(record["roles"], "trust key roles", allow_empty=True)
        if type(record["revoked"]) is not bool:
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "revoked must be boolean")
        if any(type(record[field]) is not int for field in ("not_before", "not_after")):
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "key validity bounds must be integers")
        if record["not_after"] <= record["not_before"]:
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "invalid key validity range")
        public_key = b64url_decode(record["public_key"])
        if len(public_key) != 32:
            raise UnsafeConfiguration("TRUST_STORE_ERROR", "Ed25519 public key must be 32 bytes")
        if public_key in public_keys:
            raise UnsafeConfiguration(
                "DUPLICATE_KEY_MATERIAL",
                "one public key cannot impersonate multiple approval records",
            )
        public_keys.add(public_key)
        records[record["key_id"]] = record
        if not record["revoked"]:
            principals.add(record["principal"])
            roles.update(key_roles)
    if len(principals) < 2 or not {"owner", "operator"}.issubset(roles):
        raise UnsafeConfiguration("UNSAFE_QUORUM", "trust store cannot satisfy the mandatory quorum")
    canonical_json(trust)
    return records


def validate_packet_schema(packet: Any) -> dict[str, Any]:
    packet = _expect_exact(packet, PACKET_FIELDS, "packet")
    if packet["version"] != 1:
        raise GuardValidationError("SCHEMA_ERROR", "packet version must be 1")
    for field in ("issuer", "audience", "target_id", "action", "nonce"):
        if not _is_nonempty_string(packet[field]):
            raise GuardValidationError("SCHEMA_ERROR", f"{field} must be nonempty")
    if packet["action"] not in ACTIONS:
        raise GuardValidationError("UNKNOWN_ACTION", "unsupported action")
    for field in ("sequence", "issued_at", "expires_at", "policy_version"):
        if type(packet[field]) is not int:
            raise GuardValidationError("SCHEMA_ERROR", f"{field} must be an integer")
    if packet["sequence"] < 1 or packet["policy_version"] < 1:
        raise GuardValidationError("SCHEMA_ERROR", "sequence and policy_version must be positive")
    _require_hash(packet["policy_hash"], "policy_hash")
    nonce = b64url_decode(packet["nonce"])
    if len(nonce) != 32:
        raise GuardValidationError("BAD_NONCE", "nonce must decode to exactly 32 bytes")

    artifact = _expect_exact(packet["artifact"], ARTIFACT_FIELDS, "artifact")
    if not _is_nonempty_string(artifact["name"]):
        raise GuardValidationError("SCHEMA_ERROR", "artifact.name is required")
    _require_hash(artifact["sha256"], "artifact.sha256")
    _require_hash(artifact["file_sha256"], "artifact.file_sha256")
    if (
        not isinstance(artifact["oci_manifest_digest"], str)
        or SHA256_RE.fullmatch(artifact["oci_manifest_digest"]) is None
    ):
        raise GuardValidationError(
            "OCI_INDEX_DIGEST_REQUIRED",
            "a signed-index-pinned OCI manifest digest is required; tags are rejected",
        )
    if type(artifact["generation"]) is not int or artifact["generation"] < 1:
        raise GuardValidationError("SCHEMA_ERROR", "artifact.generation must be positive")
    if artifact["runtime"] not in RUNTIMES:
        raise GuardValidationError("SCHEMA_ERROR", "unsupported artifact runtime")
    _validate_unique_strings(artifact["attach_kinds"], "artifact.attach_kinds")
    _validate_unique_strings(artifact["capabilities"], "artifact.capabilities", allow_empty=True)
    jvm_targets = _validate_unique_strings(artifact["jvm_targets"], "artifact.jvm_targets", allow_empty=True)
    if artifact["runtime"] == "java_agent" and not jvm_targets:
        raise GuardValidationError("JAVA_TARGETS_REQUIRED", "Java agents require explicit JVM targets")
    if artifact["runtime"] == "kernel_bpf" and jvm_targets:
        raise GuardValidationError("SCHEMA_ERROR", "kernel BPF artifacts cannot declare JVM targets")

    expected = _expect_exact(packet["expected_state"], EXPECTED_STATE_FIELDS, "expected_state")
    if not _is_nonempty_string(expected["ak_name"]) or not _is_nonempty_string(expected["ek_name"]):
        raise GuardValidationError("SCHEMA_ERROR", "expected_state AK and EK names are required")
    for field in EXPECTED_STATE_FIELDS - {"ak_name", "ek_name"}:
        _require_hash(expected[field], f"expected_state.{field}")
    if expected["prior_chain_hash"] == expected["result_chain_hash"]:
        raise GuardValidationError("CHAIN_DID_NOT_ADVANCE", "result chain must differ from prior chain")

    context = _expect_exact(packet["context"], CONTEXT_FIELDS, "context")
    if not isinstance(context["owner_shell"], str) or SHELL_RE.fullmatch(context["owner_shell"]) is None:
        raise GuardValidationError("SCHEMA_ERROR", "invalid Sacred Egg shell")
    if not _is_nonempty_string(context["geoseal_context"]):
        raise GuardValidationError("SCHEMA_ERROR", "GeoSeal context is required")
    tongues = _validate_unique_strings(context["tongues"], "context.tongues")
    if not set(tongues).issubset(TONGUES):
        raise GuardValidationError("SCHEMA_ERROR", "unknown Tongue")
    if not isinstance(context["lore_ref"], str):
        raise GuardValidationError("SCHEMA_ERROR", "lore_ref must be a string")
    canonical_json(packet)
    return packet


@dataclass(frozen=True)
class VerifiedDeploymentEvidence:
    """Output of a trusted Shirudo/TPM verification adapter."""

    target_id: str
    operation_id: str
    packet_id: str
    action: str
    sequence: int
    artifact_name: str
    artifact_sha256: str
    oci_manifest_digest: str
    generation: int
    ak_name: str
    ek_name: str
    pcr9: str
    pcr11: str
    prior_chain_hash: str
    result_chain_hash: str
    config_root: str
    config_pcr: str
    init_enforced: bool
    observed_jvms: tuple[str, ...] = ()

    def to_json_value(self) -> dict[str, Any]:
        value = asdict(self)
        value["observed_jvms"] = list(self.observed_jvms)
        return value


@dataclass(frozen=True)
class VerifiedBootEvidence:
    """Pinned boot evidence returned by a trusted verifier adapter."""

    target_id: str
    ak_name: str
    ek_name: str
    pcr9: str
    pcr11: str
    chain_hash: str
    config_root: str
    config_pcr: str
    init_enforced: bool


class AttestationVerifier(Protocol):
    """Adapter boundary; implementations must verify, not copy caller claims."""

    required_target_id: str
    required_ak_name: str
    required_ek_name: str
    required_pcr9: str
    required_pcr11: str
    required_config_root: str
    required_config_pcr: str
    require_initrd: bool
    strict_anchor: bool

    def verify_deployment(
        self,
        evidence: Mapping[str, Any],
        packet: Mapping[str, Any],
        operation_id: str,
    ) -> VerifiedDeploymentEvidence | None: ...

    def verify_boot(
        self,
        evidence: Mapping[str, Any],
        challenge_nonce: bytes,
        expected_chain: str,
    ) -> VerifiedBootEvidence | None: ...


class ShirudoAttestationCommandVerifier:
    """Offline ``shirudo attest verify`` adapter with every identity/state pin.

    The evidence filename is restricted to a receiver-owned directory. A
    deployment uses the signed one-shot packet nonce as the TPM challenge; boot
    admission requires a fresh 32-byte challenge from its caller.
    """

    _INPUT_FIELDS = frozenset({"schema", "evidence_file"})

    def __init__(
        self,
        binary: str | Path,
        evidence_root: str | Path,
        *,
        target_id: str,
        ak_name: str,
        ek_name: str,
        pcr9: str,
        pcr11: str,
        config_root: str,
        config_pcr: str,
        timeout_seconds: int = 60,
    ):
        self.binary = Path(binary).resolve()
        self.evidence_root = Path(evidence_root).resolve()
        if not self.binary.is_file() or not self.evidence_root.is_dir():
            raise UnsafeConfiguration(
                "ATTESTATION_CONFIG_ERROR",
                "attestation binary and evidence directory must exist",
            )
        for value, label in (
            (target_id, "target_id"),
            (ak_name, "ak_name"),
            (ek_name, "ek_name"),
        ):
            if not _is_nonempty_string(value):
                raise UnsafeConfiguration("ATTESTATION_CONFIG_ERROR", f"{label} is required")
        for value, label in (
            (pcr9, "pcr9"),
            (pcr11, "pcr11"),
            (config_root, "config_root"),
            (config_pcr, "config_pcr"),
        ):
            _require_hash(value, label)
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 300:
            raise UnsafeConfiguration("ATTESTATION_CONFIG_ERROR", "verifier timeout must be 1..300 seconds")
        self.required_target_id = target_id
        self.required_ak_name = ak_name
        self.required_ek_name = ek_name
        self.required_pcr9 = pcr9
        self.required_pcr11 = pcr11
        self.required_config_root = config_root
        self.required_config_pcr = config_pcr
        self.require_initrd = True
        self.strict_anchor = True
        self.timeout_seconds = timeout_seconds

    def _evidence_path(self, raw: Mapping[str, Any]) -> Path | None:
        try:
            value = _expect_exact(dict(raw), self._INPUT_FIELDS, "attestation input")
        except (GuardValidationError, TypeError, ValueError):
            return None
        if value["schema"] != "scbe.shirudo-attestation-input.v1":
            return None
        filename = value["evidence_file"]
        if not _is_nonempty_string(filename) or Path(filename).is_absolute():
            return None
        path = (self.evidence_root / filename).resolve()
        try:
            path.relative_to(self.evidence_root)
        except ValueError:
            return None
        return path if path.is_file() else None

    def _verify_command(
        self,
        evidence_path: Path,
        challenge_nonce: bytes,
        expected_chain: str,
    ) -> bool:
        if len(challenge_nonce) != 32 or SHA256_RE.fullmatch(expected_chain) is None:
            return False
        command = [
            str(self.binary),
            "attest",
            "verify",
            f"--evidence={evidence_path}",
            f"--nonce={challenge_nonce.hex()}",
            f"--ak-name={self.required_ak_name}",
            f"--ek-name={self.required_ek_name}",
            f"--expect-bind-pcr=9={self.required_pcr9.removeprefix('sha256:')}",
            f"--expect-bind-pcr=11={self.required_pcr11.removeprefix('sha256:')}",
            "--require-initrd",
            f"--expect-chain={expected_chain.removeprefix('sha256:')}",
            f"--expect-config-root={self.required_config_root.removeprefix('sha256:')}",
            f"--expect-config-pcr={self.required_config_pcr.removeprefix('sha256:')}",
            "--strict-anchor",
        ]
        try:
            process = subprocess.run(
                command,
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return False
        lines = [line.strip() for line in process.stdout.splitlines() if line.strip()]
        return (
            process.returncode == 0
            and bool(lines)
            and lines[-1].lower() == "verdict: ok"
            and not any(line.startswith("FAIL") for line in lines)
        )

    def verify_deployment(
        self,
        evidence: Mapping[str, Any],
        packet: Mapping[str, Any],
        operation_id: str,
    ) -> VerifiedDeploymentEvidence | None:
        path = self._evidence_path(evidence)
        if path is None:
            return None
        artifact = packet["artifact"]
        expected = packet["expected_state"]
        try:
            challenge = b64url_decode(packet["nonce"])
        except GuardValidationError:
            return None
        if not self._verify_command(path, challenge, expected["result_chain_hash"]):
            return None
        return VerifiedDeploymentEvidence(
            target_id=self.required_target_id,
            operation_id=operation_id,
            packet_id=packet_id(packet),
            action=packet["action"],
            sequence=packet["sequence"],
            artifact_name=artifact["name"],
            artifact_sha256=artifact["sha256"],
            oci_manifest_digest=artifact["oci_manifest_digest"],
            generation=artifact["generation"],
            ak_name=self.required_ak_name,
            ek_name=self.required_ek_name,
            pcr9=self.required_pcr9,
            pcr11=self.required_pcr11,
            prior_chain_hash=expected["prior_chain_hash"],
            result_chain_hash=expected["result_chain_hash"],
            config_root=self.required_config_root,
            config_pcr=self.required_config_pcr,
            init_enforced=True,
            # TPM evidence does not prove which JVMs consumed environment.d.
            observed_jvms=(),
        )

    def verify_boot(
        self,
        evidence: Mapping[str, Any],
        challenge_nonce: bytes,
        expected_chain: str,
    ) -> VerifiedBootEvidence | None:
        path = self._evidence_path(evidence)
        if path is None or not self._verify_command(path, challenge_nonce, expected_chain):
            return None
        return VerifiedBootEvidence(
            target_id=self.required_target_id,
            ak_name=self.required_ak_name,
            ek_name=self.required_ek_name,
            pcr9=self.required_pcr9,
            pcr11=self.required_pcr11,
            chain_hash=expected_chain,
            config_root=self.required_config_root,
            config_pcr=self.required_config_pcr,
            init_enforced=True,
        )


class DeploymentExecutor(Protocol):
    """Receiver-owned catalog entry that performs one Shirudo operation."""

    expected_version_id: str

    def execute(self, packet: Mapping[str, Any], operation_id: str) -> Mapping[str, Any]: ...


class EvidenceCollector(Protocol):
    """Collect fresh post-operation evidence for the attestation verifier."""

    def collect(self, packet: Mapping[str, Any], operation_id: str) -> Mapping[str, Any]: ...


class DeploymentExecutionError(RuntimeError):
    """A cataloged Shirudo operation refused, failed, or returned bad evidence."""


class LocalShirudoEvidenceCollector:
    """Collect TPM evidence on a local Shirudo target with the packet nonce."""

    def __init__(
        self,
        binary: str | Path,
        evidence_root: str | Path,
        *,
        timeout_seconds: int = 60,
    ):
        self.binary = Path(binary).resolve()
        self.evidence_root = Path(evidence_root).resolve()
        if not self.binary.is_file() or not self.evidence_root.is_dir():
            raise UnsafeConfiguration(
                "COLLECTOR_CONFIG_ERROR",
                "collector binary and evidence directory must exist",
            )
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 300:
            raise UnsafeConfiguration("COLLECTOR_CONFIG_ERROR", "collector timeout must be 1..300 seconds")
        self.timeout_seconds = timeout_seconds

    def collect(self, packet: Mapping[str, Any], operation_id: str) -> Mapping[str, Any]:
        if SHA256_RE.fullmatch(operation_id) is None:
            raise DeploymentExecutionError("operation ID is not canonical")
        try:
            nonce = b64url_decode(packet["nonce"])
        except (GuardValidationError, KeyError, TypeError) as exc:
            raise DeploymentExecutionError("packet nonce is invalid") from exc
        if len(nonce) != 32:
            raise DeploymentExecutionError("packet nonce must be 32 bytes")
        filename = operation_id.removeprefix("sha256:") + ".json"
        output_path = self.evidence_root / filename
        if output_path.exists():
            raise DeploymentExecutionError("attestation evidence already exists")
        command = [
            str(self.binary),
            "attest",
            f"--nonce={nonce.hex()}",
            f"--output={output_path}",
        ]
        try:
            process = subprocess.run(
                command,
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise DeploymentExecutionError("attestation collection failed") from exc
        if process.returncode != 0 or not output_path.is_file():
            raise DeploymentExecutionError("attestation evidence was not produced")
        return {
            "schema": "scbe.shirudo-attestation-input.v1",
            "evidence_file": filename,
        }


class ShirudoSubprocessExecutor:
    """Fixed-argument adapter for ``shirudo upatch load|unload``.

    Artifact paths come from a receiver-owned digest catalog, never from the
    signed request. ``upatch info`` is checked before mutation, and the mutating
    command always pins the prior chain and Shirudo version.
    """

    def __init__(
        self,
        binary: str | Path,
        artifact_catalog: Mapping[str, str | Path],
        expected_version_id: str,
        *,
        evidence_collector: EvidenceCollector | None = None,
        timeout_seconds: int = 120,
    ):
        self.binary = Path(binary).resolve()
        if not self.binary.is_file():
            raise UnsafeConfiguration("EXECUTOR_CONFIG_ERROR", "Shirudo binary must be an existing file")
        if not _is_nonempty_string(expected_version_id):
            raise UnsafeConfiguration("EXECUTOR_CONFIG_ERROR", "expected Shirudo version is required")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 600:
            raise UnsafeConfiguration("EXECUTOR_CONFIG_ERROR", "executor timeout must be 1..600 seconds")
        catalog: dict[str, Path] = {}
        for digest, raw_path in artifact_catalog.items():
            _require_hash(digest, "artifact catalog digest")
            path = Path(raw_path).resolve()
            if not path.is_file():
                raise UnsafeConfiguration("EXECUTOR_CONFIG_ERROR", "catalog artifact must be an existing file")
            catalog[digest] = path
        if not catalog:
            raise UnsafeConfiguration("EXECUTOR_CONFIG_ERROR", "artifact catalog cannot be empty")
        self.artifact_catalog = catalog
        self.expected_version_id = expected_version_id
        self.evidence_collector = evidence_collector
        self.timeout_seconds = timeout_seconds

    def _run(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                arguments,
                shell=False,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise DeploymentExecutionError("Shirudo process failed") from exc

    @staticmethod
    def _json_report(process: subprocess.CompletedProcess[str]) -> dict[str, Any]:
        try:
            report = loads_json_strict(process.stdout)
        except GuardValidationError as exc:
            raise DeploymentExecutionError("Shirudo returned invalid JSON") from exc
        if not isinstance(report, dict):
            raise DeploymentExecutionError("Shirudo report must be an object")
        return report

    @staticmethod
    def _file_digest(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return "sha256:" + digest.hexdigest()

    def execute(self, packet: Mapping[str, Any], operation_id: str) -> Mapping[str, Any]:
        artifact = packet["artifact"]
        expected = packet["expected_state"]
        path = self.artifact_catalog.get(artifact["file_sha256"])
        if path is None:
            raise DeploymentExecutionError("artifact file digest is not in receiver catalog")
        if self._file_digest(path) != artifact["file_sha256"]:
            raise DeploymentExecutionError("catalog artifact file hash changed")

        info_process = self._run([str(self.binary), "upatch", "info", "--json", str(path)])
        info = self._json_report(info_process)
        expected_type = "load" if packet["action"] == "LOAD" else "unload-directive"
        info_matches = (
            info_process.returncode == 0
            and info.get("name") == artifact["name"]
            and info.get("type") == expected_type
            and info.get("payload_sha256") == artifact["sha256"].removeprefix("sha256:")
        )
        if not info_matches:
            raise DeploymentExecutionError("artifact metadata does not match signed intent")
        if self._file_digest(path) != artifact["file_sha256"]:
            raise DeploymentExecutionError("catalog artifact changed after inspection")

        command = [
            str(self.binary),
            "upatch",
            packet["action"].lower(),
            f"--expect-chain={expected['prior_chain_hash'].removeprefix('sha256:')}",
            f"--expect-version-id={self.expected_version_id}",
            "--report=-",
            str(path),
        ]
        process = self._run(command)
        report = self._json_report(process)
        upatch = report.get("upatch")
        tpm = report.get("tpm")
        report_matches = (
            process.returncode == 0
            and report.get("schema") == 1
            and report.get("result") == "ok"
            and report.get("category") == "ok"
            and report.get("phase") == "done"
            and report.get("op") == f"upatch_{packet['action'].lower()}"
            and isinstance(upatch, dict)
            and upatch.get("name") == artifact["name"]
            and upatch.get("payload_sha256") == artifact["sha256"].removeprefix("sha256:")
            and isinstance(tpm, dict)
            and tpm.get("chain_after") == expected["result_chain_hash"].removeprefix("sha256:")
        )
        if not report_matches:
            raise DeploymentExecutionError("Shirudo did not report the exact measured transition")
        if self.evidence_collector is not None:
            return self.evidence_collector.collect(packet, operation_id)
        return {
            "source": "shirudo-subprocess-v1",
            "operation_id": operation_id,
            "report": report,
        }


@dataclass(frozen=True)
class StateSnapshot:
    sequence: int
    chain_hash: str
    policy_version: int
    artifact_generation: int
    artifact_sha256: str
    manifest_digest: str
    artifact_loaded: bool
    unsettled: bool


def _operation_id(identifier: str) -> str:
    return "sha256:" + hashlib.sha256(b"operation\0" + identifier.encode()).hexdigest()


def _check_state(packet: Mapping[str, Any], snapshot: StateSnapshot) -> None:
    expected = packet["expected_state"]
    artifact = packet["artifact"]
    sequence = packet["sequence"]
    if snapshot.unsettled:
        raise StateViolation(
            "TARGET_STATE_UNCERTAIN",
            "a prior operation still requires attestation reconciliation",
            hold=True,
        )
    if packet["policy_version"] < snapshot.policy_version:
        raise StateViolation("POLICY_ROLLBACK", "policy version is below stored floor")
    if sequence <= snapshot.sequence:
        raise StateViolation("SEQUENCE_REPLAY_OR_ROLLBACK", "operation sequence was already consumed")
    if sequence != snapshot.sequence + 1:
        raise StateViolation("SEQUENCE_GAP", "operation sequence must advance by one")
    if expected["prior_chain_hash"] != snapshot.chain_hash:
        raise StateViolation(
            "CHAIN_HEAD_MISMATCH",
            "signed prior chain does not match persistent target state",
            hold=True,
        )
    if packet["action"] == "LOAD":
        if artifact["generation"] <= snapshot.artifact_generation:
            raise StateViolation(
                "ARTIFACT_ROLLBACK_OR_REPLAY",
                "artifact generation is not above the stored floor",
            )
    else:
        if not snapshot.artifact_loaded:
            raise StateViolation("ARTIFACT_NOT_LOADED", "artifact is not loaded")
        exact = (
            artifact["generation"] == snapshot.artifact_generation
            and artifact["sha256"] == snapshot.artifact_sha256
            and artifact["oci_manifest_digest"] == snapshot.manifest_digest
        )
        if not exact:
            raise StateViolation("ARTIFACT_STATE_MISMATCH", "unload does not name the loaded artifact")


class DeploymentStateStore:
    """SQLite-backed, restart-stable replay and deployment ratchet."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA synchronous=FULL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS claimed_nonce (
                    audience TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    packet_id TEXT NOT NULL,
                    claimed_at INTEGER NOT NULL,
                    PRIMARY KEY (audience, nonce)
                );
                CREATE TABLE IF NOT EXISTS target_state (
                    target_id TEXT PRIMARY KEY,
                    sequence INTEGER NOT NULL,
                    chain_hash TEXT NOT NULL,
                    policy_version INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS policy_state (
                    target_id TEXT PRIMARY KEY,
                    policy_version INTEGER NOT NULL,
                    policy_hash TEXT NOT NULL,
                    activated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifact_state (
                    target_id TEXT NOT NULL,
                    artifact_name TEXT NOT NULL,
                    generation INTEGER NOT NULL,
                    artifact_sha256 TEXT NOT NULL,
                    manifest_digest TEXT NOT NULL,
                    loaded INTEGER NOT NULL CHECK (loaded IN (0, 1)),
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (target_id, artifact_name)
                );
                CREATE TABLE IF NOT EXISTS operation (
                    operation_id TEXT PRIMARY KEY,
                    packet_id TEXT NOT NULL UNIQUE,
                    audience TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    artifact_name TEXT NOT NULL,
                    packet_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    opened_at INTEGER NOT NULL,
                    closed_at INTEGER,
                    reason_code TEXT NOT NULL,
                    receipt_hash TEXT
                );
                CREATE INDEX IF NOT EXISTS operation_target_status
                    ON operation(target_id, status);
                CREATE TABLE IF NOT EXISTS receipt (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    target_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL UNIQUE,
                    previous_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    receipt_hash TEXT NOT NULL UNIQUE,
                    created_at INTEGER NOT NULL
                );
                """
            )

    @staticmethod
    def _snapshot_with_connection(
        connection: sqlite3.Connection,
        target_id: str,
        artifact_name: str,
        genesis_chain_hash: str,
    ) -> StateSnapshot:
        target = connection.execute(
            "SELECT sequence, chain_hash, policy_version FROM target_state WHERE target_id=?",
            (target_id,),
        ).fetchone()
        policy = connection.execute(
            "SELECT policy_version FROM policy_state WHERE target_id=?",
            (target_id,),
        ).fetchone()
        artifact = connection.execute(
            "SELECT generation, artifact_sha256, manifest_digest, loaded "
            "FROM artifact_state WHERE target_id=? AND artifact_name=?",
            (target_id, artifact_name),
        ).fetchone()
        unsettled = (
            connection.execute(
                "SELECT 1 FROM operation WHERE target_id=? AND status IN ('PENDING', 'QUARANTINED') LIMIT 1",
                (target_id,),
            ).fetchone()
            is not None
        )
        return StateSnapshot(
            sequence=int(target["sequence"]) if target else 0,
            chain_hash=str(target["chain_hash"]) if target else genesis_chain_hash,
            policy_version=max(
                int(target["policy_version"]) if target else 0,
                int(policy["policy_version"]) if policy else 0,
            ),
            artifact_generation=int(artifact["generation"]) if artifact else 0,
            artifact_sha256=str(artifact["artifact_sha256"]) if artifact else "",
            manifest_digest=str(artifact["manifest_digest"]) if artifact else "",
            artifact_loaded=bool(artifact["loaded"]) if artifact else False,
            unsettled=unsettled,
        )

    def activate_policy(
        self,
        target_id: str,
        version: int,
        policy_hash: str,
        now: int,
    ) -> None:
        """Persist the newest receiver policy before accepting any packet."""

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                current = connection.execute(
                    "SELECT policy_version, policy_hash FROM policy_state WHERE target_id=?",
                    (target_id,),
                ).fetchone()
                if current is not None:
                    current_version = int(current["policy_version"])
                    if version < current_version:
                        raise UnsafeConfiguration(
                            "POLICY_ROLLBACK",
                            "receiver policy is below the restart-stable version floor",
                        )
                    if version == current_version and policy_hash != current["policy_hash"]:
                        raise UnsafeConfiguration(
                            "POLICY_EQUIVOCATION",
                            "same policy version has different canonical contents",
                        )
                connection.execute(
                    "INSERT INTO policy_state(target_id, policy_version, policy_hash, activated_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(target_id) DO UPDATE SET "
                    "policy_version=excluded.policy_version, policy_hash=excluded.policy_hash, "
                    "activated_at=excluded.activated_at "
                    "WHERE excluded.policy_version > policy_state.policy_version",
                    (target_id, version, policy_hash, now),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def snapshot(self, target_id: str, artifact_name: str, genesis_chain_hash: str) -> StateSnapshot:
        with self._connect() as connection:
            return self._snapshot_with_connection(connection, target_id, artifact_name, genesis_chain_hash)

    def nonce_seen(self, audience: str, nonce: str) -> bool:
        with self._connect() as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM claimed_nonce WHERE audience=? AND nonce=?",
                    (audience, nonce),
                ).fetchone()
                is not None
            )

    def claim_operation(self, packet: Mapping[str, Any], identifier: str, genesis_chain_hash: str, now: int) -> str:
        operation_identifier = _operation_id(identifier)
        artifact_name = packet["artifact"]["name"]
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if connection.execute(
                    "SELECT 1 FROM claimed_nonce WHERE audience=? AND nonce=?",
                    (packet["audience"], packet["nonce"]),
                ).fetchone():
                    raise StateViolation("REPLAY", "nonce has already been claimed")
                snapshot = self._snapshot_with_connection(
                    connection,
                    packet["target_id"],
                    artifact_name,
                    genesis_chain_hash,
                )
                _check_state(packet, snapshot)
                connection.execute(
                    "INSERT INTO claimed_nonce(audience, nonce, packet_id, claimed_at) VALUES (?, ?, ?, ?)",
                    (packet["audience"], packet["nonce"], identifier, now),
                )
                connection.execute(
                    "INSERT INTO operation(operation_id, packet_id, audience, nonce, "
                    "target_id, artifact_name, packet_json, status, opened_at, reason_code) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, 'EXECUTION_PENDING')",
                    (
                        operation_identifier,
                        identifier,
                        packet["audience"],
                        packet["nonce"],
                        packet["target_id"],
                        artifact_name,
                        canonical_json(dict(packet)).decode("utf-8"),
                        now,
                    ),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return operation_identifier

    def get_operation_packet(self, operation_identifier: str) -> tuple[dict[str, Any], str]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT packet_json, packet_id FROM operation WHERE operation_id=?",
                (operation_identifier,),
            ).fetchone()
        if row is None:
            raise StateViolation("UNKNOWN_OPERATION", "operation does not exist")
        return json.loads(row["packet_json"]), str(row["packet_id"])

    def quarantine_operation(self, operation_identifier: str, reason: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE operation SET status='QUARANTINED', reason_code=? "
                "WHERE operation_id=? AND status IN ('PENDING', 'QUARANTINED')",
                (reason, operation_identifier),
            )

    def complete_operation(
        self,
        operation_identifier: str,
        evidence: VerifiedDeploymentEvidence,
        genesis_chain_hash: str,
        now: int,
    ) -> str:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                operation = connection.execute(
                    "SELECT packet_json, packet_id, status FROM operation WHERE operation_id=?",
                    (operation_identifier,),
                ).fetchone()
                if operation is None:
                    raise StateViolation("UNKNOWN_OPERATION", "operation does not exist")
                if operation["status"] not in {"PENDING", "QUARANTINED"}:
                    raise StateViolation("OPERATION_ALREADY_FINALIZED", "operation is already final")
                packet = json.loads(operation["packet_json"])
                artifact = packet["artifact"]
                expected = packet["expected_state"]
                snapshot = self._snapshot_with_connection(
                    connection,
                    packet["target_id"],
                    artifact["name"],
                    genesis_chain_hash,
                )
                # Ignore this operation itself when checking the unsettled flag.
                other_unsettled = connection.execute(
                    "SELECT 1 FROM operation WHERE target_id=? AND operation_id<>? "
                    "AND status IN ('PENDING', 'QUARANTINED') LIMIT 1",
                    (packet["target_id"], operation_identifier),
                ).fetchone()
                snapshot = StateSnapshot(
                    sequence=snapshot.sequence,
                    chain_hash=snapshot.chain_hash,
                    policy_version=snapshot.policy_version,
                    artifact_generation=snapshot.artifact_generation,
                    artifact_sha256=snapshot.artifact_sha256,
                    manifest_digest=snapshot.manifest_digest,
                    artifact_loaded=snapshot.artifact_loaded,
                    unsettled=other_unsettled is not None,
                )
                _check_state(packet, snapshot)
                connection.execute(
                    "INSERT INTO target_state(target_id, sequence, chain_hash, policy_version, updated_at) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(target_id) DO UPDATE SET "
                    "sequence=excluded.sequence, chain_hash=excluded.chain_hash, "
                    "policy_version=MAX(target_state.policy_version, excluded.policy_version), "
                    "updated_at=excluded.updated_at",
                    (
                        packet["target_id"],
                        packet["sequence"],
                        expected["result_chain_hash"],
                        packet["policy_version"],
                        now,
                    ),
                )
                loaded = 1 if packet["action"] == "LOAD" else 0
                connection.execute(
                    "INSERT INTO artifact_state(target_id, artifact_name, generation, "
                    "artifact_sha256, manifest_digest, loaded, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(target_id, artifact_name) "
                    "DO UPDATE SET generation=excluded.generation, "
                    "artifact_sha256=excluded.artifact_sha256, "
                    "manifest_digest=excluded.manifest_digest, loaded=excluded.loaded, "
                    "updated_at=excluded.updated_at",
                    (
                        packet["target_id"],
                        artifact["name"],
                        artifact["generation"],
                        artifact["sha256"],
                        artifact["oci_manifest_digest"],
                        loaded,
                        now,
                    ),
                )
                previous = connection.execute(
                    "SELECT receipt_hash FROM receipt WHERE target_id=? ORDER BY seq DESC LIMIT 1",
                    (packet["target_id"],),
                ).fetchone()
                previous_hash = str(previous["receipt_hash"]) if previous else "GENESIS"
                payload = {
                    "schema": "scbe.shirudo-deployment-receipt.v1",
                    "operation_id": operation_identifier,
                    "packet_id": str(operation["packet_id"]),
                    "decision": "ALLOW",
                    "attestation": evidence.to_json_value(),
                    "completed_at": now,
                }
                payload_json = canonical_json(payload).decode("utf-8")
                receipt_hash = (
                    "sha256:"
                    + hashlib.sha256(
                        RECEIPT_DOMAIN + previous_hash.encode("ascii") + payload_json.encode("utf-8")
                    ).hexdigest()
                )
                connection.execute(
                    "INSERT INTO receipt(target_id, operation_id, previous_hash, payload_json, "
                    "receipt_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        packet["target_id"],
                        operation_identifier,
                        previous_hash,
                        payload_json,
                        receipt_hash,
                        now,
                    ),
                )
                connection.execute(
                    "UPDATE operation SET status='ALLOWED', closed_at=?, "
                    "reason_code='ATTESTED_STATE_MATCH', receipt_hash=? WHERE operation_id=?",
                    (now, receipt_hash, operation_identifier),
                )
                connection.execute("COMMIT")
                return receipt_hash
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def verify_receipt_chain(self) -> bool:
        heads: dict[str, str] = {}
        with self._connect() as connection:
            quick_check = connection.execute("PRAGMA quick_check").fetchone()
            if quick_check is None or quick_check[0] != "ok":
                return False
            rows = connection.execute(
                "SELECT target_id, previous_hash, payload_json, receipt_hash FROM receipt ORDER BY seq"
            ).fetchall()
        for row in rows:
            previous = heads.get(row["target_id"], "GENESIS")
            if row["previous_hash"] != previous:
                return False
            expected = (
                "sha256:"
                + hashlib.sha256(
                    RECEIPT_DOMAIN + previous.encode("ascii") + row["payload_json"].encode("utf-8")
                ).hexdigest()
            )
            if expected != row["receipt_hash"]:
                return False
            heads[row["target_id"]] = expected
        return True


@dataclass(frozen=True)
class _PreflightContext:
    result: GuardResult
    packet: dict[str, Any] | None = None
    packet_identifier: str = ""


class ShirudoDeploymentGuard:
    """Deny-by-default deployment state machine around Shirudo."""

    def __init__(
        self,
        policy: Mapping[str, Any],
        trust_store: Mapping[str, Any],
        state_db: str | Path,
        attestation_verifier: AttestationVerifier | None = None,
        deployment_executor: DeploymentExecutor | None = None,
    ):
        self.policy = validate_policy(dict(policy))
        trust_value = dict(trust_store)
        self.trust_records = validate_trust_store(trust_value)
        self.trust_store_hash = trust_store_id(trust_value)
        if self.policy["trust_store_hash"] != self.trust_store_hash:
            raise UnsafeConfiguration(
                "TRUST_STORE_MISMATCH",
                "trust store is not the version bound by receiver policy",
            )
        if (
            deployment_executor is not None
            and deployment_executor.expected_version_id != self.policy["required_shirudo_version_id"]
        ):
            raise UnsafeConfiguration(
                "EXECUTOR_VERSION_MISMATCH",
                "executor Shirudo version is not the receiver-pinned version",
            )
        if attestation_verifier is not None:
            verifier_pins_match = (
                attestation_verifier.required_target_id == self.policy["target_id"]
                and attestation_verifier.required_ak_name == self.policy["required_ak_name"]
                and attestation_verifier.required_ek_name == self.policy["required_ek_name"]
                and attestation_verifier.required_pcr9 == self.policy["required_pcr9"]
                and attestation_verifier.required_pcr11 == self.policy["required_pcr11"]
                and attestation_verifier.required_config_root == self.policy["allowed_config_roots"][0]
                and attestation_verifier.required_config_pcr == self.policy["required_config_pcr"]
                and attestation_verifier.require_initrd is True
                and attestation_verifier.strict_anchor is True
            )
            if not verifier_pins_match:
                raise UnsafeConfiguration(
                    "ATTESTATION_VERIFIER_UNPINNED",
                    "attestation verifier does not carry every receiver pin",
                )
        self.policy_hash = policy_id(self.policy)
        self.state = DeploymentStateStore(state_db)
        if not self.state.verify_receipt_chain():
            raise UnsafeConfiguration(
                "STATE_INTEGRITY_ERROR",
                "persistent deployment receipt chain is corrupt",
            )
        self.state.activate_policy(
            self.policy["target_id"],
            self.policy["policy_version"],
            self.policy_hash,
            int(time.time()),
        )
        self.attestation_verifier = attestation_verifier
        self.deployment_executor = deployment_executor

    @classmethod
    def from_json_files(
        cls,
        policy_path: str | Path,
        trust_store_path: str | Path,
        state_db: str | Path,
        attestation_verifier: AttestationVerifier | None = None,
        deployment_executor: DeploymentExecutor | None = None,
    ) -> "ShirudoDeploymentGuard":
        """Construct from strict JSON files without duplicate-key collapse."""

        return cls(
            load_json_strict(policy_path),
            load_json_strict(trust_store_path),
            state_db,
            attestation_verifier,
            deployment_executor,
        )

    @staticmethod
    def _result(
        decision: GuardDecision,
        phase: str,
        reason: str,
        *,
        packet_identifier: str = "",
        operation_identifier: str = "",
        scope: str = "NONE",
        principals: set[str] | None = None,
        roles: set[str] | None = None,
    ) -> GuardResult:
        return GuardResult(
            decision=decision,
            phase=phase,
            reason_code=reason,
            packet_id=packet_identifier,
            operation_id=operation_identifier,
            assurance_scope=scope,
            verified_principals=tuple(sorted(principals or set())),
            verified_roles=tuple(sorted(roles or set())),
        )

    def _verify_signatures(
        self,
        envelope: Mapping[str, Any],
        packet: Mapping[str, Any],
        now: int,
    ) -> tuple[set[str], set[str]]:
        signatures = envelope["signatures"]
        if not isinstance(signatures, list) or not signatures:
            raise GuardValidationError("BAD_SIGNATURE", "signatures are required")
        principals: set[str] = set()
        roles: set[str] = set()
        seen_keys: set[str] = set()
        signed = signing_input(packet)
        for raw_signature in signatures:
            signature = _expect_exact(raw_signature, SIGNATURE_FIELDS, "signature")
            if signature["alg"] != "Ed25519":
                raise GuardValidationError("BAD_ALGORITHM", "only Ed25519 approval signatures are accepted")
            key_id = signature["key_id"]
            if key_id in seen_keys:
                continue
            seen_keys.add(key_id)
            record = self.trust_records.get(key_id)
            if record is None:
                raise GuardValidationError("UNKNOWN_SIGNER", "unknown approval key")
            if record["revoked"]:
                raise GuardValidationError("REVOKED_SIGNER", "approval key is revoked")
            if now < record["not_before"]:
                raise GuardValidationError("SIGNER_NOT_YET_VALID", "approval key is not active")
            if now >= record["not_after"]:
                raise GuardValidationError("SIGNER_EXPIRED", "approval key is expired")
            try:
                Ed25519PublicKey.from_public_bytes(b64url_decode(record["public_key"])).verify(
                    b64url_decode(signature["sig"]), signed
                )
            except (InvalidSignature, TypeError, ValueError) as exc:
                raise GuardValidationError("BAD_SIGNATURE", "invalid approval signature") from exc
            principals.add(record["principal"])
            roles.update(record["roles"])
        return principals, roles

    def _evaluate_preflight(self, envelope: Mapping[str, Any], now: int) -> _PreflightContext:
        try:
            envelope_value = _expect_exact(dict(envelope), ENVELOPE_FIELDS, "envelope")
            if envelope_value["schema"] != "scbe.shirudo-deployment-envelope.v1":
                raise GuardValidationError("SCHEMA_ERROR", "wrong envelope schema")
            packet = validate_packet_schema(envelope_value["packet"])
            identifier = packet_id(packet)
            if envelope_value["packet_id"] != identifier:
                raise GuardValidationError("BAD_PACKET_ID", "packet ID mismatch")
            principals, roles = self._verify_signatures(envelope_value, packet, now)

            if packet["issuer"] not in principals:
                raise GuardValidationError("ISSUER_NOT_SIGNER", "issuer must be a verified principal")
            if packet["audience"] != self.policy["audience"]:
                raise GuardValidationError("WRONG_AUDIENCE", "wrong receiver audience")
            if packet["target_id"] != self.policy["target_id"]:
                raise GuardValidationError("WRONG_TARGET", "wrong deployment target")
            context = packet["context"]
            if context["owner_shell"] != self.policy["owner_shell"]:
                raise GuardValidationError("WRONG_OWNER_SHELL", "owner binding mismatch")
            if context["geoseal_context"] != self.policy["geoseal_context"]:
                raise GuardValidationError("WRONG_GEOSEAL_CONTEXT", "context mismatch")

            issued = packet["issued_at"]
            expires = packet["expires_at"]
            skew = self.policy["clock_skew_seconds"]
            if now >= expires:
                raise GuardValidationError("EXPIRED", "deployment intent is expired")
            if issued > now + skew:
                raise GuardValidationError("NOT_YET_VALID", "deployment intent is from the future")
            if expires <= issued or expires - issued > self.policy["max_ttl_seconds"]:
                raise GuardValidationError("TTL_EXCEEDED", "deployment TTL is unsafe")
            if self.state.nonce_seen(packet["audience"], packet["nonce"]):
                raise GuardValidationError("REPLAY", "nonce has already been claimed")

            artifact = packet["artifact"]
            expected = packet["expected_state"]
            snapshot = self.state.snapshot(
                packet["target_id"],
                artifact["name"],
                self.policy["genesis_chain_hash"],
            )
            _check_state(packet, snapshot)
            if packet["policy_version"] < snapshot.policy_version:
                raise GuardValidationError("POLICY_ROLLBACK", "policy version is below stored floor")
            if packet["policy_hash"] != self.policy_hash:
                return _PreflightContext(
                    self._result(
                        GuardDecision.QUARANTINE,
                        "PREFLIGHT",
                        "POLICY_MISMATCH",
                        packet_identifier=identifier,
                        principals=principals,
                        roles=roles,
                    )
                )
            if packet["policy_version"] != self.policy["policy_version"]:
                return _PreflightContext(
                    self._result(
                        GuardDecision.QUARANTINE,
                        "PREFLIGHT",
                        "POLICY_VERSION_MISMATCH",
                        packet_identifier=identifier,
                        principals=principals,
                        roles=roles,
                    )
                )
            if len(principals) < self.policy["min_principals"]:
                return _PreflightContext(
                    self._result(
                        GuardDecision.QUARANTINE,
                        "PREFLIGHT",
                        "INSUFFICIENT_QUORUM",
                        packet_identifier=identifier,
                        principals=principals,
                        roles=roles,
                    )
                )
            if not set(self.policy["required_roles"]).issubset(roles):
                return _PreflightContext(
                    self._result(
                        GuardDecision.QUARANTINE,
                        "PREFLIGHT",
                        "REQUIRED_ROLE_MISSING",
                        packet_identifier=identifier,
                        principals=principals,
                        roles=roles,
                    )
                )
            if packet["action"] not in self.policy["allowed_actions"]:
                raise GuardValidationError("ACTION_PROHIBITED", "action is not allowed")
            if artifact["runtime"] not in self.policy["allowed_runtimes"]:
                raise GuardValidationError("RUNTIME_PROHIBITED", "runtime is not allowed")
            if not set(artifact["attach_kinds"]).issubset(self.policy["allowed_attach_kinds"]):
                raise GuardValidationError("ATTACH_KIND_PROHIBITED", "attach kind exceeds receiver policy")
            if not set(artifact["capabilities"]).issubset(self.policy["allowed_capabilities"]):
                raise GuardValidationError("CAPABILITY_PROHIBITED", "capability exceeds receiver policy")
            pins_match = (
                expected["ak_name"] == self.policy["required_ak_name"]
                and expected["ek_name"] == self.policy["required_ek_name"]
                and expected["pcr9"] == self.policy["required_pcr9"]
                and expected["pcr11"] == self.policy["required_pcr11"]
                and expected["config_root"] in self.policy["allowed_config_roots"]
                and expected["config_pcr"] == self.policy["required_config_pcr"]
            )
            if not pins_match:
                raise GuardValidationError(
                    "ATTESTATION_EXPECTATION_PROHIBITED",
                    "signed expectations do not match receiver pins",
                )
            scope = "MITIGATION_ONLY" if artifact["runtime"] == "java_agent" else "KERNEL_ENFORCEMENT"
            return _PreflightContext(
                self._result(
                    GuardDecision.QUARANTINE,
                    "PREFLIGHT",
                    "READY_FOR_SINGLE_EXECUTION",
                    packet_identifier=identifier,
                    scope=scope,
                    principals=principals,
                    roles=roles,
                ),
                packet,
                identifier,
            )
        except StateViolation as exc:
            decision = GuardDecision.QUARANTINE if exc.hold else GuardDecision.DENY
            return _PreflightContext(self._result(decision, "PREFLIGHT", exc.code))
        except GuardValidationError as exc:
            return _PreflightContext(self._result(GuardDecision.DENY, "PREFLIGHT", exc.code))

    def preflight(self, envelope: Mapping[str, Any], *, now: int | None = None) -> GuardResult:
        current = int(time.time()) if now is None else now
        return self._evaluate_preflight(envelope, current).result

    def preflight_json(self, envelope_json: str, *, now: int | None = None) -> GuardResult:
        """Strict JSON ingress for API/CLI adapters."""

        try:
            envelope = loads_json_strict(envelope_json)
            if not isinstance(envelope, dict):
                raise GuardValidationError("SCHEMA_ERROR", "envelope must be an object")
        except GuardValidationError as exc:
            return self._result(GuardDecision.DENY, "PREFLIGHT", exc.code)
        return self.preflight(envelope, now=now)

    def begin(self, envelope: Mapping[str, Any], *, now: int | None = None) -> GuardResult:
        """Atomically consume the nonce immediately before one external execution."""

        current = int(time.time()) if now is None else now
        context = self._evaluate_preflight(envelope, current)
        if context.packet is None:
            return context.result
        try:
            operation_identifier = self.state.claim_operation(
                context.packet,
                context.packet_identifier,
                self.policy["genesis_chain_hash"],
                current,
            )
        except StateViolation as exc:
            decision = GuardDecision.QUARANTINE if exc.hold else GuardDecision.DENY
            return self._result(decision, "BEGIN", exc.code)
        return self._result(
            GuardDecision.QUARANTINE,
            "BEGIN",
            "EXECUTION_PENDING_ATTESTATION",
            packet_identifier=context.packet_identifier,
            operation_identifier=operation_identifier,
            scope=context.result.assurance_scope,
            principals=set(context.result.verified_principals),
            roles=set(context.result.verified_roles),
        )

    def execute_once(self, envelope: Mapping[str, Any], *, now: int | None = None) -> GuardResult:
        """Run the receiver-owned executor once, then require exact attestation.

        This is the preferred synchronous integration surface.  It prevents a
        controller bug from calling the deployment action twice between nonce
        claim and completion.  Root-level bypass outside this process must still
        be removed by making this guard the only authorized deployment route.
        """

        current = int(time.time()) if now is None else now
        preflight = self._evaluate_preflight(envelope, current)
        if preflight.packet is None:
            return preflight.result
        if self.deployment_executor is None:
            return self._result(
                GuardDecision.QUARANTINE,
                "EXECUTE",
                "DEPLOYMENT_EXECUTOR_UNAVAILABLE",
                packet_identifier=preflight.packet_identifier,
                scope=preflight.result.assurance_scope,
                principals=set(preflight.result.verified_principals),
                roles=set(preflight.result.verified_roles),
            )
        begun = self.begin(envelope, now=current)
        if begun.reason_code != "EXECUTION_PENDING_ATTESTATION":
            return begun
        try:
            packet, _ = self.state.get_operation_packet(begun.operation_id)
            raw_evidence = self.deployment_executor.execute(packet, begun.operation_id)
        except Exception:
            return self.execution_failed(begun.operation_id)
        return self.complete(begun.operation_id, raw_evidence, now=current)

    def execute_once_json(self, envelope_json: str, *, now: int | None = None) -> GuardResult:
        """Strict JSON ingress for the preferred single-call workflow."""

        try:
            envelope = loads_json_strict(envelope_json)
            if not isinstance(envelope, dict):
                raise GuardValidationError("SCHEMA_ERROR", "envelope must be an object")
        except GuardValidationError as exc:
            return self._result(GuardDecision.DENY, "PREFLIGHT", exc.code)
        return self.execute_once(envelope, now=now)

    def execution_failed(self, operation_identifier: str) -> GuardResult:
        """Record uncertainty without releasing the nonce or target lock."""

        try:
            packet, identifier = self.state.get_operation_packet(operation_identifier)
        except StateViolation as exc:
            return self._result(GuardDecision.DENY, "EXECUTE", exc.code)
        self.state.quarantine_operation(operation_identifier, "EXECUTION_FAILED_OR_UNCERTAIN")
        scope = "MITIGATION_ONLY" if packet["artifact"]["runtime"] == "java_agent" else "KERNEL_ENFORCEMENT"
        return self._result(
            GuardDecision.QUARANTINE,
            "EXECUTE",
            "EXECUTION_FAILED_OR_UNCERTAIN",
            packet_identifier=identifier,
            operation_identifier=operation_identifier,
            scope=scope,
        )

    @staticmethod
    def _evidence_matches(
        evidence: VerifiedDeploymentEvidence,
        packet: Mapping[str, Any],
        identifier: str,
        operation_identifier: str,
    ) -> bool:
        artifact = packet["artifact"]
        expected = packet["expected_state"]
        base_matches = (
            evidence.target_id == packet["target_id"]
            and evidence.operation_id == operation_identifier
            and evidence.packet_id == identifier
            and evidence.action == packet["action"]
            and evidence.sequence == packet["sequence"]
            and evidence.artifact_name == artifact["name"]
            and evidence.artifact_sha256 == artifact["sha256"]
            and evidence.oci_manifest_digest == artifact["oci_manifest_digest"]
            and evidence.generation == artifact["generation"]
            and evidence.ak_name == expected["ak_name"]
            and evidence.ek_name == expected["ek_name"]
            and evidence.pcr9 == expected["pcr9"]
            and evidence.pcr11 == expected["pcr11"]
            and evidence.prior_chain_hash == expected["prior_chain_hash"]
            and evidence.result_chain_hash == expected["result_chain_hash"]
            and evidence.config_root == expected["config_root"]
            and evidence.config_pcr == expected["config_pcr"]
            and evidence.init_enforced is True
        )
        if not base_matches:
            return False
        if artifact["runtime"] == "java_agent":
            return set(evidence.observed_jvms) == set(artifact["jvm_targets"])
        return not evidence.observed_jvms

    def complete(
        self,
        operation_identifier: str,
        raw_evidence: Mapping[str, Any],
        *,
        now: int | None = None,
    ) -> GuardResult:
        """Emit ALLOW only after a trusted verifier reports the exact new state."""

        current = int(time.time()) if now is None else now
        try:
            packet, identifier = self.state.get_operation_packet(operation_identifier)
        except StateViolation as exc:
            return self._result(GuardDecision.DENY, "COMPLETE", exc.code)
        scope = "MITIGATION_ONLY" if packet["artifact"]["runtime"] == "java_agent" else "KERNEL_ENFORCEMENT"
        if self.attestation_verifier is None:
            self.state.quarantine_operation(operation_identifier, "ATTESTATION_VERIFIER_UNAVAILABLE")
            return self._result(
                GuardDecision.QUARANTINE,
                "COMPLETE",
                "ATTESTATION_VERIFIER_UNAVAILABLE",
                packet_identifier=identifier,
                operation_identifier=operation_identifier,
                scope=scope,
            )
        try:
            evidence = self.attestation_verifier.verify_deployment(raw_evidence, packet, operation_identifier)
        except Exception:
            evidence = None
        if not isinstance(evidence, VerifiedDeploymentEvidence):
            self.state.quarantine_operation(operation_identifier, "ATTESTATION_VERIFICATION_FAILED")
            return self._result(
                GuardDecision.QUARANTINE,
                "COMPLETE",
                "ATTESTATION_VERIFICATION_FAILED",
                packet_identifier=identifier,
                operation_identifier=operation_identifier,
                scope=scope,
            )
        if not self._evidence_matches(evidence, packet, identifier, operation_identifier):
            self.state.quarantine_operation(operation_identifier, "ATTESTED_STATE_MISMATCH")
            return self._result(
                GuardDecision.QUARANTINE,
                "COMPLETE",
                "ATTESTED_STATE_MISMATCH",
                packet_identifier=identifier,
                operation_identifier=operation_identifier,
                scope=scope,
            )
        try:
            self.state.complete_operation(
                operation_identifier,
                evidence,
                self.policy["genesis_chain_hash"],
                current,
            )
        except StateViolation as exc:
            self.state.quarantine_operation(operation_identifier, exc.code)
            decision = GuardDecision.QUARANTINE if exc.hold else GuardDecision.DENY
            return self._result(
                decision,
                "COMPLETE",
                exc.code,
                packet_identifier=identifier,
                operation_identifier=operation_identifier,
                scope=scope,
            )
        return self._result(
            GuardDecision.ALLOW,
            "COMPLETE",
            "ATTESTED_STATE_MATCH",
            packet_identifier=identifier,
            operation_identifier=operation_identifier,
            scope=scope,
        )

    def boot_gate(
        self,
        raw_evidence: Mapping[str, Any],
        *,
        artifact_name: str,
        challenge_nonce: bytes,
    ) -> GuardResult:
        """Fail closed for workloads when Shirudo init cannot be proven active."""

        if not isinstance(challenge_nonce, bytes) or len(challenge_nonce) != 32:
            return self._result(GuardDecision.DENY, "BOOT", "BAD_BOOT_CHALLENGE")
        if self.attestation_verifier is None:
            return self._result(
                GuardDecision.QUARANTINE,
                "BOOT",
                "BOOT_ATTESTATION_VERIFIER_UNAVAILABLE",
            )
        try:
            snapshot = self.state.snapshot(
                self.policy["target_id"],
                artifact_name,
                self.policy["genesis_chain_hash"],
            )
            evidence = self.attestation_verifier.verify_boot(raw_evidence, challenge_nonce, snapshot.chain_hash)
        except Exception:
            evidence = None
        if not isinstance(evidence, VerifiedBootEvidence):
            return self._result(GuardDecision.QUARANTINE, "BOOT", "BOOT_ATTESTATION_FAILED")
        if evidence.init_enforced is not True:
            return self._result(GuardDecision.DENY, "BOOT", "INIT_NOT_ENFORCED")
        snapshot = self.state.snapshot(
            self.policy["target_id"],
            artifact_name,
            self.policy["genesis_chain_hash"],
        )
        exact = (
            evidence.target_id == self.policy["target_id"]
            and evidence.ak_name == self.policy["required_ak_name"]
            and evidence.ek_name == self.policy["required_ek_name"]
            and evidence.pcr9 == self.policy["required_pcr9"]
            and evidence.pcr11 == self.policy["required_pcr11"]
            and evidence.chain_hash == snapshot.chain_hash
            and evidence.config_root in self.policy["allowed_config_roots"]
            and evidence.config_pcr == self.policy["required_config_pcr"]
        )
        if not exact or snapshot.unsettled:
            return self._result(GuardDecision.QUARANTINE, "BOOT", "BOOT_STATE_MISMATCH_OR_UNCERTAIN")
        return self._result(
            GuardDecision.ALLOW,
            "BOOT",
            "PINNED_INIT_AND_STATE_MATCH",
            scope="WORKLOAD_ADMISSION",
        )


__all__ = [
    "AttestationVerifier",
    "DeploymentExecutionError",
    "DeploymentExecutor",
    "DeploymentStateStore",
    "EvidenceCollector",
    "GuardDecision",
    "GuardResult",
    "GuardValidationError",
    "LocalShirudoEvidenceCollector",
    "ShirudoDeploymentGuard",
    "ShirudoAttestationCommandVerifier",
    "ShirudoSubprocessExecutor",
    "StateSnapshot",
    "UnsafeConfiguration",
    "VerifiedBootEvidence",
    "VerifiedDeploymentEvidence",
    "b64url_decode",
    "b64url_encode",
    "canonical_json",
    "load_json_strict",
    "loads_json_strict",
    "packet_id",
    "policy_id",
    "signing_input",
    "trust_store_id",
]
