# Shirudo + SCBE deployment guard

Status: executable control-plane reference, 2026-11-27. It does not patch
Shirudo's kernel code, TPM verifier, initrd, or Java launcher.

## Flow

```mermaid
flowchart LR
    P[Receiver policy + persistent version floor] --> V[Strict signed-intent preflight]
    K[Independent owner/operator keys] --> V
    C[Sacred Egg shell + GeoSeal/Tongue/lore context] -. signed binding only .-> V
    V -->|invalid, stale, replay| D[DENY]
    V -->|authentic but incomplete or drifted| Q[QUARANTINE]
    V -->|ready| N[Atomically claim nonce + lock target]
    N --> X[One receiver-owned Shirudo execution]
    X --> A[Trusted attestation adapter]
    A -->|exact AK/PCR/init/target/digest/chain/config match| R[Advance sequence, policy and artifact floors]
    A -->|missing, failed or mismatched| Q
    R --> L[ALLOW + hash-chained receipt]
```

`ALLOW` exists only after the exact postcondition. Preflight and execution are
never reported as `ALLOW`.

## Source map

| Surface | Job | Evidence boundary |
|---|---|---|
| `src/governance/shirudo_deployment_guard.py` | Canonical packet checks, Ed25519 M-of-N approvals, persistent SQLite ratchets, fixed-argument Shirudo load/unload, evidence collection and attestation adapters, boot/workload gate, exact comparison, audit chain | Python control-plane implementation; remote targets need a transport-specific collector with the same contract |
| `tests/test_shirudo_deployment_guard.py` | Replay, rollback, tag, tamper, quorum, strict JSON, init, Java, load/unload, restart, concurrency, fixed load/collection/verification arguments, state corruption, failure and exact-success probes | 23 finite executable cases |
| `formal/lean/SCBE/DeploymentGuard.lean` | Abstract nonce, target-lock, exact-attestation and monotonic-floor invariants | Lean model; no theorem claims Python/TPM correspondence |
| `formal/lean/SCBE.lean` | Adds the contract to the aggregate proof library | Full aggregate build still needs a valid Mathlib checkout |

## Audit finding to control

| Shirudo gap | Added control |
|---|---|
| Failed/skipped init leaves enforcement off | `boot_gate` blocks workload admission unless the trusted adapter proves init, target, AK, PCRs, config and current chain |
| Any old signed load/unload can replay | Short TTL, one-shot nonce, exact target, step-by-step sequence, artifact generation floor, loaded-state check and chain-head binding persist in SQLite |
| Signed policy can roll back after restart | Policy version/hash are activated in persistent state; a lower version or same-version different hash makes construction fail closed |
| One artifact-signing key has broad power | Deployment approval is a separate receiver-owned two-principal owner/operator quorum with capability, action, runtime and target limits |
| Direct OCI tags lack signed-index pinning | Schema accepts only `sha256:<64 lowercase hex>` manifest digests |
| Java agent is bypassable | It is always labeled `MITIGATION_ONLY` and must attest the exact JVM target set |
| Weak attestation caller can accept internally consistent evidence | Completion compares every expected field and refuses to work without a trusted verifier adapter |
| Exit zero can masquerade as success | Executor success is not a postcondition; only verified state can produce `ALLOW` |

## SCBE boundaries

- The Sacred Egg yolk never enters a packet. Its public shell binds the owner
  context without using fail-to-noise or mutating the egg.
- Tongues, GeoSeal context, and the Trits, Bits and Bobs lore reference are
  signature-covered provenance. They grant no cryptographic authority and add
  no entropy.
- Approval keys are purpose-separated from Shirudo's artifact signatures and
  from TPM attestation keys.
- Geometry/risk scoring may add stricter quarantine signals later; it cannot
  override a failed cryptographic or state check.

## Integration obligations

1. Use `ShirudoSubprocessExecutor` with a receiver-owned full-file-digest-to-path catalog.
   It runs with `shell=False`, rejects free-form commands, checks `upatch info`,
   and always passes `--expect-chain`, `--expect-version-id`, and `--report=-`.
2. For a local target, `LocalShirudoEvidenceCollector` collects a new evidence
   document after execution using the signed packet's 32-byte nonce and refuses
   to overwrite one. A remote target needs a transport-specific collector that
   returns the same two-field evidence reference. Put evidence only in the
   receiver-owned evidence directory.
   `ShirudoAttestationCommandVerifier` pins AK, EK, PCR 9/11, config root/PCR,
   chain, initrd and strict anchor before constructing verified evidence.
3. Java still needs a separate process inventory adapter proving the exact JVM
   target set; TPM evidence alone deliberately returns no observed JVMs.
4. Make `execute_once` the only authorized deployment route. A root user that
   can bypass this process can still bypass this control-plane fix.
5. Put `boot_gate` in the workload-start dependency chain and supply a fresh
   32-byte challenge on every check. It contains failed
   init; only an upstream initrd/systemd change can literally refuse boot.

The adapter arguments follow Shirudo's primary
[`upatch load`](https://docs.shirudo.dev/reference/cli/upatch-load.html) contract;
the verifier obligation follows its
[`attest verify`](https://docs.shirudo.dev/operate/run/attest.html#verify-evidence)
pinning checklist.

## Verification and open spill

- `python -m pytest tests\test_shirudo_deployment_guard.py -q` — 23 passed.
- `python -m ruff check ...` — passed.
- `C:\dev\tools\lean-4.19.0-windows\bin\lean.exe SCBE\DeploymentGuard.lean`
  from `formal\lean` — passed with no output.
- Full `lake env lean SCBE\DeploymentGuard.lean` is **CONTAINED/BLOCKED** before
  compilation: `.lake\packages\mathlib\.git\HEAD` points to
  `refs/heads/.invalid`, the working tree is empty, and the pinned commit object
  exists. It was not checked out because C: is under emergency storage pressure.
  Resume only after measured headroom is restored:
  `git -C formal\lean\.lake\packages\mathlib checkout --detach c44e0c8ee63ca166450922a373c7409c5d26b00b`,
  then run the repository's `formal\lean\verify.py` gate.

Rollback is one reviewed commit reverting the new module, tests, proof import,
and this map. Preserve state databases and receipts for audit; do not silently
reuse their consumed nonces.
