from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.crypto.sacred_eggs import SacredEgg
from src.governance.shirudo_deployment_guard import (
    DeploymentExecutionError,
    GuardDecision,
    GuardValidationError,
    LocalShirudoEvidenceCollector,
    ShirudoAttestationCommandVerifier,
    ShirudoDeploymentGuard,
    ShirudoSubprocessExecutor,
    UnsafeConfiguration,
    VerifiedBootEvidence,
    VerifiedDeploymentEvidence,
    b64url_decode,
    b64url_encode,
    canonical_json,
    loads_json_strict,
    packet_id,
    policy_id,
    signing_input,
    trust_store_id,
)


NOW = 1_800_000_000
FAR_FUTURE = 9_000_000_000_000_000


def _digest(label: str) -> str:
    return "sha256:" + hashlib.sha256(label.encode("utf-8")).hexdigest()


def _public_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _key_record(
    key_id: str,
    principal: str,
    roles: list[str],
    key: Ed25519PrivateKey,
) -> dict:
    return {
        "key_id": key_id,
        "principal": principal,
        "roles": roles,
        "public_key": b64url_encode(_public_bytes(key)),
        "revoked": False,
        "not_before": 0,
        "not_after": FAR_FUTURE,
    }


@pytest.fixture
def keys() -> dict[str, Ed25519PrivateKey]:
    return {
        "owner": Ed25519PrivateKey.generate(),
        "operator": Ed25519PrivateKey.generate(),
        "owner_alt": Ed25519PrivateKey.generate(),
    }


@pytest.fixture
def trust_store(keys: dict[str, Ed25519PrivateKey]) -> dict:
    return {
        "schema": "scbe.shirudo-trust-store.v1",
        "keys": [
            _key_record("owner-key", "alice", ["owner"], keys["owner"]),
            _key_record("operator-key", "bob", ["operator"], keys["operator"]),
            _key_record("owner-alt-key", "alice", ["operator"], keys["owner_alt"]),
        ],
    }


@pytest.fixture
def owner_egg() -> SacredEgg:
    # The shell is public context. The yolk never enters a deployment packet.
    return SacredEgg.create(context="shirudo-owner", yolk=b"\x17" * 32)


def _policy(owner_egg: SacredEgg, trust_store: dict, *, version: int = 1) -> dict:
    return {
        "schema": "scbe.shirudo-deployment-policy.v1",
        "audience": "shirudo-controller",
        "target_id": "node-a",
        "owner_shell": owner_egg.shell_hash.hex(),
        "geoseal_context": "geo:node-a:deployments",
        "trust_store_hash": trust_store_id(trust_store),
        "policy_version": version,
        "min_principals": 2,
        "required_roles": ["owner", "operator"],
        "max_ttl_seconds": 300,
        "clock_skew_seconds": 15,
        "allowed_actions": ["LOAD", "UNLOAD"],
        "allowed_attach_kinds": ["fentry", "javaagent"],
        "allowed_capabilities": ["observe_exec", "instrument_jvm"],
        "allowed_runtimes": ["kernel_bpf", "java_agent"],
        "required_ak_name": "ak:node-a",
        "required_ek_name": "ek:node-a",
        "required_shirudo_version_id": "shirudo-version-pinned",
        "required_pcr9": _digest("pcr9"),
        "required_pcr11": _digest("pcr11"),
        "required_config_pcr": _digest("config-pcr"),
        "allowed_config_roots": [_digest("config-root")],
        "genesis_chain_hash": _digest("chain-genesis"),
        "postcondition": "exact_shirudo_attested_state_v1",
    }


def _packet(
    policy: dict,
    *,
    nonce_byte: int = 1,
    sequence: int = 1,
    generation: int = 1,
    action: str = "LOAD",
    prior_chain: str | None = None,
    result_chain: str | None = None,
    runtime: str = "kernel_bpf",
) -> dict:
    java = runtime == "java_agent"
    return {
        "version": 1,
        "issuer": "alice",
        "audience": policy["audience"],
        "target_id": policy["target_id"],
        "action": action,
        "sequence": sequence,
        "artifact": {
            "name": "exec-guard" if not java else "jvm-guard",
            "sha256": _digest(f"artifact-{runtime}-{generation}"),
            "file_sha256": _digest(f"artifact-file-{runtime}-{generation}"),
            "oci_manifest_digest": _digest(f"manifest-{runtime}-{generation}"),
            "generation": generation,
            "runtime": runtime,
            "attach_kinds": ["javaagent"] if java else ["fentry"],
            "capabilities": ["instrument_jvm"] if java else ["observe_exec"],
            "jvm_targets": ["payments.service.Main"] if java else [],
        },
        "expected_state": {
            "ak_name": policy["required_ak_name"],
            "ek_name": policy["required_ek_name"],
            "pcr9": policy["required_pcr9"],
            "pcr11": policy["required_pcr11"],
            "prior_chain_hash": prior_chain or policy["genesis_chain_hash"],
            "result_chain_hash": result_chain or _digest(f"chain-{sequence}"),
            "config_root": policy["allowed_config_roots"][0],
            "config_pcr": policy["required_config_pcr"],
        },
        "context": {
            "owner_shell": policy["owner_shell"],
            "geoseal_context": policy["geoseal_context"],
            "tongues": ["KO", "AV", "RU", "CA", "UM", "DR"],
            "lore_ref": "Trits, Bits and Bobs/AI Ethics/Disposable Gloves",
        },
        "issued_at": NOW - 1,
        "expires_at": NOW + 120,
        "nonce": b64url_encode(bytes([nonce_byte]) * 32),
        "policy_hash": policy_id(policy),
        "policy_version": policy["policy_version"],
    }


def _envelope(
    packet: dict,
    keys: dict[str, Ed25519PrivateKey],
    signers: tuple[tuple[str, str], ...] = (
        ("owner-key", "owner"),
        ("operator-key", "operator"),
    ),
) -> dict:
    signatures = [
        {
            "key_id": key_id,
            "alg": "Ed25519",
            "sig": b64url_encode(keys[key_name].sign(signing_input(packet))),
        }
        for key_id, key_name in signers
    ]
    return {
        "schema": "scbe.shirudo-deployment-envelope.v1",
        "packet_id": packet_id(packet),
        "packet": packet,
        "signatures": signatures,
    }


def _deployment_evidence(packet: dict, operation_id: str) -> VerifiedDeploymentEvidence:
    artifact = packet["artifact"]
    expected = packet["expected_state"]
    return VerifiedDeploymentEvidence(
        target_id=packet["target_id"],
        operation_id=operation_id,
        packet_id=packet_id(packet),
        action=packet["action"],
        sequence=packet["sequence"],
        artifact_name=artifact["name"],
        artifact_sha256=artifact["sha256"],
        oci_manifest_digest=artifact["oci_manifest_digest"],
        generation=artifact["generation"],
        ak_name=expected["ak_name"],
        ek_name=expected["ek_name"],
        pcr9=expected["pcr9"],
        pcr11=expected["pcr11"],
        prior_chain_hash=expected["prior_chain_hash"],
        result_chain_hash=expected["result_chain_hash"],
        config_root=expected["config_root"],
        config_pcr=expected["config_pcr"],
        init_enforced=True,
        observed_jvms=tuple(artifact["jvm_targets"]),
    )


class RecordingVerifier:
    def __init__(self) -> None:
        self.deployment: VerifiedDeploymentEvidence | None = None
        self.boot: VerifiedBootEvidence | None = None

    def bind(self, policy: dict) -> None:
        self.required_target_id = policy["target_id"]
        self.required_ak_name = policy["required_ak_name"]
        self.required_ek_name = policy["required_ek_name"]
        self.required_pcr9 = policy["required_pcr9"]
        self.required_pcr11 = policy["required_pcr11"]
        self.required_config_root = policy["allowed_config_roots"][0]
        self.required_config_pcr = policy["required_config_pcr"]
        self.require_initrd = True
        self.strict_anchor = True

    def verify_deployment(self, evidence: dict, packet: dict, operation_id: str) -> VerifiedDeploymentEvidence | None:
        assert evidence == {"source": "trusted-adapter"}
        return self.deployment

    def verify_boot(self, evidence: dict, challenge_nonce: bytes, expected_chain: str) -> VerifiedBootEvidence | None:
        assert evidence == {"source": "trusted-adapter"}
        return self.boot


def _guard(tmp_path, policy, trust_store, verifier=None, executor=None) -> ShirudoDeploymentGuard:
    if isinstance(verifier, RecordingVerifier):
        verifier.bind(policy)
    return ShirudoDeploymentGuard(
        policy,
        trust_store,
        tmp_path / "deployment-state.sqlite3",
        verifier,
        executor,
    )


def _begin_and_complete(
    guard: ShirudoDeploymentGuard,
    verifier: RecordingVerifier,
    packet: dict,
    envelope: dict,
):
    begun = guard.begin(envelope, now=NOW)
    assert begun.decision is GuardDecision.QUARANTINE
    assert begun.reason_code == "EXECUTION_PENDING_ATTESTATION"
    verifier.deployment = _deployment_evidence(packet, begun.operation_id)
    completed = guard.complete(begun.operation_id, {"source": "trusted-adapter"}, now=NOW + 1)
    assert completed.decision is GuardDecision.ALLOW
    return begun, completed


def test_exact_attested_load_advances_persistent_ratchet_and_receipt_chain(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()
    guard = _guard(tmp_path, policy, trust_store, verifier)
    packet = _packet(policy)
    envelope = _envelope(packet, keys)

    ready = guard.preflight(envelope, now=NOW)
    assert ready.decision is GuardDecision.QUARANTINE
    assert ready.reason_code == "READY_FOR_SINGLE_EXECUTION"
    assert ready.assurance_scope == "KERNEL_ENFORCEMENT"

    _, completed = _begin_and_complete(guard, verifier, packet, envelope)
    assert completed.reason_code == "ATTESTED_STATE_MATCH"
    snapshot = guard.state.snapshot(policy["target_id"], packet["artifact"]["name"], policy["genesis_chain_hash"])
    assert snapshot.sequence == 1
    assert snapshot.artifact_generation == 1
    assert snapshot.artifact_loaded is True
    assert snapshot.chain_hash == packet["expected_state"]["result_chain_hash"]
    assert guard.state.verify_receipt_chain() is True

    restarted = _guard(tmp_path, policy, trust_store, verifier)
    replay = restarted.preflight(envelope, now=NOW)
    assert replay.decision is GuardDecision.DENY
    assert replay.reason_code == "REPLAY"


def test_corrupt_persistent_receipt_fails_closed_on_restart(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()
    guard = _guard(tmp_path, policy, trust_store, verifier)
    packet = _packet(policy)
    _begin_and_complete(guard, verifier, packet, _envelope(packet, keys))

    database = tmp_path / "deployment-state.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE receipt SET payload_json='{}'")
    with pytest.raises(UnsafeConfiguration, match="receipt chain is corrupt"):
        _guard(tmp_path, policy, trust_store, verifier)


def test_one_principal_with_two_keys_does_not_satisfy_quorum(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    guard = _guard(tmp_path, policy, trust_store)
    packet = _packet(policy)
    envelope = _envelope(
        packet,
        keys,
        signers=(("owner-key", "owner"), ("owner-alt-key", "owner_alt")),
    )
    result = guard.preflight(envelope, now=NOW)
    assert result.decision is GuardDecision.QUARANTINE
    assert result.reason_code == "INSUFFICIENT_QUORUM"
    assert result.verified_principals == ("alice",)


def test_tongue_or_lore_tamper_invalidates_signature(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    guard = _guard(tmp_path, policy, trust_store)
    packet = _packet(policy)
    envelope = _envelope(packet, keys)
    envelope["packet"]["context"]["lore_ref"] = "attacker rewrote context"
    envelope["packet_id"] = packet_id(envelope["packet"])

    result = guard.preflight(envelope, now=NOW)
    assert result.decision is GuardDecision.DENY
    assert result.reason_code == "BAD_SIGNATURE"


def test_direct_oci_tag_is_rejected_even_when_signed(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    guard = _guard(tmp_path, policy, trust_store)
    packet = _packet(policy)
    packet["artifact"]["oci_manifest_digest"] = "latest"
    result = guard.preflight(_envelope(packet, keys), now=NOW)
    assert result.decision is GuardDecision.DENY
    assert result.reason_code == "OCI_INDEX_DIGEST_REQUIRED"


def test_strict_json_rejects_duplicates_floats_and_non_string_keys():
    with pytest.raises(GuardValidationError, match="duplicate key"):
        loads_json_strict('{"action":"LOAD","action":"UNLOAD"}')
    with pytest.raises(GuardValidationError, match="floats are forbidden"):
        loads_json_strict('{"ttl":1.5}')
    with pytest.raises(GuardValidationError, match="object keys must be strings"):
        canonical_json({1: "not canonical"})
    with pytest.raises(GuardValidationError, match="invalid or padded"):
        b64url_decode("not$base64url")


def test_strict_json_ingress_denies_duplicate_envelope_keys(tmp_path, owner_egg, trust_store):
    guard = _guard(tmp_path, _policy(owner_egg, trust_store), trust_store)
    duplicate = '{"schema":"one","schema":"two"}'
    result = guard.preflight_json(duplicate, now=NOW)
    assert result.decision is GuardDecision.DENY
    assert result.reason_code == "NON_CANONICAL_PACKET"


def test_failed_attestation_keeps_nonce_consumed_and_target_quarantined(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()
    guard = _guard(tmp_path, policy, trust_store, verifier)
    packet = _packet(policy)
    envelope = _envelope(packet, keys)
    begun = guard.begin(envelope, now=NOW)
    verifier.deployment = replace(_deployment_evidence(packet, begun.operation_id), init_enforced=False)

    failed = guard.complete(begun.operation_id, {"source": "trusted-adapter"}, now=NOW + 1)
    assert failed.decision is GuardDecision.QUARANTINE
    assert failed.reason_code == "ATTESTED_STATE_MISMATCH"
    assert guard.state.nonce_seen(policy["audience"], packet["nonce"]) is True

    next_packet = _packet(policy, nonce_byte=2)
    blocked = guard.preflight(_envelope(next_packet, keys), now=NOW)
    assert blocked.decision is GuardDecision.QUARANTINE
    assert blocked.reason_code == "TARGET_STATE_UNCERTAIN"

    # A later exact receipt reconciles the same operation; it never executes twice.
    verifier.deployment = _deployment_evidence(packet, begun.operation_id)
    reconciled = guard.complete(begun.operation_id, {"source": "trusted-adapter"}, now=NOW + 2)
    assert reconciled.decision is GuardDecision.ALLOW


def test_policy_version_floor_survives_restart(tmp_path, owner_egg, trust_store, keys):
    policy_v2 = _policy(owner_egg, trust_store, version=2)
    verifier = RecordingVerifier()
    guard_v2 = _guard(tmp_path, policy_v2, trust_store, verifier)
    first = _packet(policy_v2)
    _begin_and_complete(guard_v2, verifier, first, _envelope(first, keys))

    policy_v1 = _policy(owner_egg, trust_store, version=1)
    with pytest.raises(UnsafeConfiguration, match="restart-stable version floor"):
        _guard(tmp_path, policy_v1, trust_store, verifier)


def test_same_policy_version_cannot_change_contents_after_restart(tmp_path, owner_egg, trust_store):
    policy = _policy(owner_egg, trust_store)
    _guard(tmp_path, policy, trust_store)
    equivocation = copy.deepcopy(policy)
    equivocation["max_ttl_seconds"] = 299
    with pytest.raises(UnsafeConfiguration, match="different canonical contents"):
        _guard(tmp_path, equivocation, trust_store)


def test_authentic_policy_hash_drift_is_quarantined(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    guard = _guard(tmp_path, policy, trust_store)
    drifted_policy = copy.deepcopy(policy)
    drifted_policy["max_ttl_seconds"] = 299
    packet = _packet(drifted_policy)
    result = guard.preflight(_envelope(packet, keys), now=NOW)
    assert result.decision is GuardDecision.QUARANTINE
    assert result.reason_code == "POLICY_MISMATCH"


def test_load_then_unload_cannot_reuse_unload_directive(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()
    guard = _guard(tmp_path, policy, trust_store, verifier)
    load = _packet(policy)
    _begin_and_complete(guard, verifier, load, _envelope(load, keys))

    unload = _packet(
        policy,
        nonce_byte=2,
        sequence=2,
        generation=1,
        action="UNLOAD",
        prior_chain=load["expected_state"]["result_chain_hash"],
    )
    # Unload must identify the exact artifact currently loaded.
    unload["artifact"] = copy.deepcopy(load["artifact"])
    _begin_and_complete(guard, verifier, unload, _envelope(unload, keys))
    snapshot = guard.state.snapshot(policy["target_id"], unload["artifact"]["name"], policy["genesis_chain_hash"])
    assert snapshot.artifact_loaded is False

    replay = guard.preflight(_envelope(unload, keys), now=NOW)
    assert replay.reason_code == "REPLAY"

    second_unload = copy.deepcopy(unload)
    second_unload["sequence"] = 3
    second_unload["nonce"] = b64url_encode(b"\x03" * 32)
    second_unload["expected_state"]["prior_chain_hash"] = unload["expected_state"]["result_chain_hash"]
    second_unload["expected_state"]["result_chain_hash"] = _digest("chain-3")
    not_loaded = guard.preflight(_envelope(second_unload, keys), now=NOW)
    assert not_loaded.decision is GuardDecision.DENY
    assert not_loaded.reason_code == "ARTIFACT_NOT_LOADED"


def test_java_agent_is_never_reported_as_root_resistant_boundary(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()
    guard = _guard(tmp_path, policy, trust_store, verifier)
    packet = _packet(policy, runtime="java_agent")
    envelope = _envelope(packet, keys)
    ready = guard.preflight(envelope, now=NOW)
    assert ready.assurance_scope == "MITIGATION_ONLY"

    begun = guard.begin(envelope, now=NOW)
    missing_jvm = replace(_deployment_evidence(packet, begun.operation_id), observed_jvms=())
    verifier.deployment = missing_jvm
    held = guard.complete(begun.operation_id, {"source": "trusted-adapter"}, now=NOW + 1)
    assert held.decision is GuardDecision.QUARANTINE
    assert held.assurance_scope == "MITIGATION_ONLY"

    verifier.deployment = _deployment_evidence(packet, begun.operation_id)
    completed = guard.complete(begun.operation_id, {"source": "trusted-adapter"}, now=NOW + 2)
    assert completed.decision is GuardDecision.ALLOW
    assert completed.assurance_scope == "MITIGATION_ONLY"


def test_boot_gate_blocks_missing_or_failed_init(tmp_path, owner_egg, trust_store):
    policy = _policy(owner_egg, trust_store)
    no_verifier = _guard(tmp_path / "none", policy, trust_store)
    absent = no_verifier.boot_gate({}, artifact_name="exec-guard", challenge_nonce=b"\x99" * 32)
    assert absent.decision is GuardDecision.QUARANTINE

    verifier = RecordingVerifier()
    guard = _guard(tmp_path / "verified", policy, trust_store, verifier)
    verifier.boot = VerifiedBootEvidence(
        target_id=policy["target_id"],
        ak_name=policy["required_ak_name"],
        ek_name=policy["required_ek_name"],
        pcr9=policy["required_pcr9"],
        pcr11=policy["required_pcr11"],
        chain_hash=policy["genesis_chain_hash"],
        config_root=policy["allowed_config_roots"][0],
        config_pcr=policy["required_config_pcr"],
        init_enforced=False,
    )
    failed = guard.boot_gate(
        {"source": "trusted-adapter"},
        artifact_name="exec-guard",
        challenge_nonce=b"\x99" * 32,
    )
    assert failed.decision is GuardDecision.DENY
    assert failed.reason_code == "INIT_NOT_ENFORCED"

    verifier.boot = replace(verifier.boot, init_enforced=True)
    admitted = guard.boot_gate(
        {"source": "trusted-adapter"},
        artifact_name="exec-guard",
        challenge_nonce=b"\x98" * 32,
    )
    assert admitted.decision is GuardDecision.ALLOW
    assert admitted.reason_code == "PINNED_INIT_AND_STATE_MATCH"


def test_unsafe_single_principal_policy_is_refused(tmp_path, owner_egg, trust_store):
    policy = _policy(owner_egg, trust_store)
    policy["min_principals"] = 1
    with pytest.raises(UnsafeConfiguration, match="two independent principals"):
        _guard(tmp_path, policy, trust_store)


def test_trust_store_is_policy_bound_and_rejects_duplicate_key_material(tmp_path, owner_egg, trust_store):
    duplicate = copy.deepcopy(trust_store)
    duplicate["keys"][1]["public_key"] = duplicate["keys"][0]["public_key"]
    duplicate_policy = _policy(owner_egg, duplicate)
    with pytest.raises(UnsafeConfiguration, match="cannot impersonate"):
        _guard(tmp_path / "duplicate", duplicate_policy, duplicate)

    policy = _policy(owner_egg, trust_store)
    rotated = copy.deepcopy(trust_store)
    fresh = Ed25519PrivateKey.generate()
    rotated["keys"][1]["public_key"] = b64url_encode(_public_bytes(fresh))
    with pytest.raises(UnsafeConfiguration, match="not the version bound"):
        _guard(tmp_path / "mismatch", policy, rotated)


def test_execute_once_owns_the_single_mutating_call(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()

    class Executor:
        calls = 0

        def __init__(self):
            self.expected_version_id = policy["required_shirudo_version_id"]

        def execute(self, packet, operation_id):
            self.calls += 1
            verifier.deployment = _deployment_evidence(packet, operation_id)
            return {"source": "trusted-adapter"}

    executor = Executor()
    guard = _guard(tmp_path, policy, trust_store, verifier, executor)
    packet = _packet(policy)
    result = guard.execute_once(_envelope(packet, keys), now=NOW)
    assert result.decision is GuardDecision.ALLOW
    assert executor.calls == 1

    replay = guard.execute_once(_envelope(packet, keys), now=NOW)
    assert replay.decision is GuardDecision.DENY
    assert replay.reason_code == "REPLAY"
    assert executor.calls == 1


def test_executor_failure_never_retries_or_releases_nonce(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    verifier = RecordingVerifier()

    class FailingExecutor:
        calls = 0

        def __init__(self):
            self.expected_version_id = policy["required_shirudo_version_id"]

        def execute(self, packet, operation_id):
            self.calls += 1
            raise RuntimeError("simulated uncertain failure")

    executor = FailingExecutor()
    guard = _guard(tmp_path, policy, trust_store, verifier, executor)
    packet = _packet(policy)
    envelope = _envelope(packet, keys)
    failed = guard.execute_once(envelope, now=NOW)
    assert failed.decision is GuardDecision.QUARANTINE
    assert failed.reason_code == "EXECUTION_FAILED_OR_UNCERTAIN"
    assert executor.calls == 1

    replay = guard.execute_once(envelope, now=NOW)
    assert replay.reason_code == "REPLAY"
    assert executor.calls == 1


def test_concurrent_begin_claims_nonce_exactly_once(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    first = _guard(tmp_path, policy, trust_store)
    second = _guard(tmp_path, policy, trust_store)
    envelope = _envelope(_packet(policy), keys)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda guard: guard.begin(envelope, now=NOW), [first, second]))
    reasons = sorted(result.reason_code for result in results)
    assert reasons.count("EXECUTION_PENDING_ATTESTATION") == 1
    assert reasons.count("REPLAY") == 1


def test_missing_executor_does_not_consume_nonce(tmp_path, owner_egg, trust_store, keys):
    policy = _policy(owner_egg, trust_store)
    guard = _guard(tmp_path, policy, trust_store, RecordingVerifier())
    packet = _packet(policy)
    result = guard.execute_once(_envelope(packet, keys), now=NOW)
    assert result.decision is GuardDecision.QUARANTINE
    assert result.reason_code == "DEPLOYMENT_EXECUTOR_UNAVAILABLE"
    assert guard.state.nonce_seen(policy["audience"], packet["nonce"]) is False


def test_subprocess_executor_uses_catalog_and_pins_chain_and_version(tmp_path, owner_egg, trust_store, monkeypatch):
    policy = _policy(owner_egg, trust_store)
    packet = _packet(policy)
    binary = tmp_path / "shirudo"
    artifact_path = tmp_path / "exec-guard.upatch"
    binary.write_bytes(b"test executable placeholder")
    artifact_path.write_bytes(b"signed artifact placeholder")
    artifact = packet["artifact"]
    artifact["file_sha256"] = "sha256:" + hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    expected = packet["expected_state"]
    info = {
        "schema": 1,
        "name": artifact["name"],
        "type": "load",
        "payload_sha256": artifact["sha256"].removeprefix("sha256:"),
    }
    report = {
        "schema": 1,
        "result": "ok",
        "op": "upatch_load",
        "phase": "done",
        "category": "ok",
        "upatch": {
            "name": artifact["name"],
            "payload_sha256": artifact["sha256"].removeprefix("sha256:"),
        },
        "tpm": {"chain_after": expected["result_chain_hash"].removeprefix("sha256:")},
    }
    calls: list[list[str]] = []

    def fake_run(arguments, **kwargs):
        assert kwargs["shell"] is False
        assert kwargs["check"] is False
        calls.append(arguments)
        payload = info if len(calls) % 2 == 1 else report
        return subprocess.CompletedProcess(arguments, 0, json.dumps(payload), "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    executor = ShirudoSubprocessExecutor(
        binary,
        {artifact["file_sha256"]: artifact_path},
        policy["required_shirudo_version_id"],
    )
    result = executor.execute(packet, "operation-1")
    assert result["source"] == "shirudo-subprocess-v1"
    assert len(calls) == 2
    mutation = calls[1]
    assert f"--expect-chain={expected['prior_chain_hash'][7:]}" in mutation
    assert f"--expect-version-id={policy['required_shirudo_version_id']}" in mutation
    assert "--no-precheck" not in mutation
    assert "--no-version-check" not in mutation

    calls.clear()
    report["tpm"]["chain_after"] = "0" * 64
    with pytest.raises(DeploymentExecutionError, match="exact measured transition"):
        executor.execute(packet, "operation-2")


def test_attestation_command_verifier_pins_identity_boot_and_state(tmp_path, owner_egg, trust_store, monkeypatch):
    policy = _policy(owner_egg, trust_store)
    packet = _packet(policy)
    binary = tmp_path / "shirudo"
    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    binary.write_bytes(b"test executable placeholder")
    (evidence_root / "after-load.json").write_text("{}", encoding="utf-8")
    calls: list[list[str]] = []
    output = {"text": "OK    all pinned checks\nverdict: ok\n"}

    def fake_run(arguments, **kwargs):
        assert kwargs["shell"] is False
        assert kwargs["check"] is False
        calls.append(arguments)
        return subprocess.CompletedProcess(arguments, 0, output["text"], "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    verifier = ShirudoAttestationCommandVerifier(
        binary,
        evidence_root,
        target_id=policy["target_id"],
        ak_name=policy["required_ak_name"],
        ek_name=policy["required_ek_name"],
        pcr9=policy["required_pcr9"],
        pcr11=policy["required_pcr11"],
        config_root=policy["allowed_config_roots"][0],
        config_pcr=policy["required_config_pcr"],
    )
    evidence = verifier.verify_deployment(
        {
            "schema": "scbe.shirudo-attestation-input.v1",
            "evidence_file": "after-load.json",
        },
        packet,
        "operation-1",
    )
    assert evidence is not None
    assert evidence.init_enforced is True
    assert evidence.observed_jvms == ()
    command = calls[0]
    assert f"--nonce={b64url_decode(packet['nonce']).hex()}" in command
    assert f"--ak-name={policy['required_ak_name']}" in command
    assert f"--ek-name={policy['required_ek_name']}" in command
    assert "--require-initrd" in command
    assert "--strict-anchor" in command
    assert f"--expect-chain={packet['expected_state']['result_chain_hash'][7:]}" in command
    assert f"--expect-config-pcr={policy['required_config_pcr'][7:]}" in command

    output["text"] = "FAIL  state differs\nverdict: ok\n"
    rejected = verifier.verify_deployment(
        {
            "schema": "scbe.shirudo-attestation-input.v1",
            "evidence_file": "after-load.json",
        },
        packet,
        "operation-2",
    )
    assert rejected is None
    traversal = verifier.verify_deployment(
        {
            "schema": "scbe.shirudo-attestation-input.v1",
            "evidence_file": "../outside.json",
        },
        packet,
        "operation-3",
    )
    assert traversal is None


def test_local_evidence_collector_uses_packet_nonce_and_never_overwrites(tmp_path, owner_egg, trust_store, monkeypatch):
    policy = _policy(owner_egg, trust_store)
    packet = _packet(policy)
    binary = tmp_path / "shirudo"
    evidence_root = tmp_path / "evidence"
    evidence_root.mkdir()
    binary.write_bytes(b"test executable placeholder")
    calls: list[list[str]] = []

    def fake_run(arguments, **kwargs):
        assert kwargs["shell"] is False
        calls.append(arguments)
        output_arg = next(arg for arg in arguments if arg.startswith("--output="))
        output_path = output_arg.removeprefix("--output=")
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write("{}")
        return subprocess.CompletedProcess(arguments, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    collector = LocalShirudoEvidenceCollector(binary, evidence_root)
    operation_id = _digest("operation-id")
    result = collector.collect(packet, operation_id)
    assert result["schema"] == "scbe.shirudo-attestation-input.v1"
    assert result["evidence_file"] == operation_id[7:] + ".json"
    assert f"--nonce={b64url_decode(packet['nonce']).hex()}" in calls[0]

    with pytest.raises(DeploymentExecutionError, match="already exists"):
        collector.collect(packet, operation_id)
