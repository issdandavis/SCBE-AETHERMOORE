/**
 * @file l13AuditWatermark.test.ts
 * @module harmonic/l13-audit-watermark
 * @layer Layer 13
 *
 * Regression tests for the AuditLedger O(1) integrity watermark and fused
 * decision/audit proof. The original hot path called ledger.verify() (O(n)
 * ML-DSA-65 verifies) on every decision. A later version still produced two
 * ML-DSA signatures and reverified an unchanged manifest on every call.
 *
 * Design: events appended by DECIDE() are integrity-guaranteed by construction
 * (we hold the signing key). The watermark starts true and stays true across
 * normal appends. verifyAndSetWatermark() is for the restore-from-storage path.
 * DECIDE() now uses one signature bound to the prior audit root for both the
 * capsule and event, and exact-content watermarks cache stable manifests.
 */

import { describe, it, expect, vi } from 'vitest';
import {
  PQCrypto,
  AuditLedger,
  DECIDE,
  computeLawsHash,
  buildManifest,
  verifyDecisionCapsule,
  type ImmutableLaws,
  type FluxManifest,
  type LocalKeySet,
  type OfflineRuntime,
  type EnforcementRequest,
} from '../../src/governance/offline_mode.js';

// ─── helpers ─────────────────────────────────────────────────────────────────

function makeRuntime(ledgerSeedEntries = 0): OfflineRuntime {
  const sk = PQCrypto.generateSigningKeys();
  const kem = PQCrypto.generateKEMKeys();
  const enc = new TextEncoder();

  const lawsBase = {
    metric_signature: 'H14',
    tongues_set: ['KO', 'AV', 'RU', 'CA', 'UM', 'DR'],
    geometry_model: 'poincare_ball',
    layer_behaviors: {},
  } as const;
  const laws: ImmutableLaws = {
    ...lawsBase,
    laws_hash: computeLawsHash(lawsBase),
  };

  const manifest: FluxManifest = buildManifest(
    {
      manifest_id: 'm1',
      epoch_id: 'e1',
      valid_from: 0n,
      valid_until: BigInt(Date.now() * 1_000_000) + 3_600_000_000_000n,
      policy_weights: {},
      thresholds: {},
      curvature_params: {},
      required_keys: [PQCrypto.fingerprint(sk.publicKey)],
    },
    sk.secretKey
  );

  const keys: LocalKeySet = {
    signing_secret: sk.secretKey,
    signing_public: sk.publicKey,
    kem_secret: kem.secretKey,
    kem_public: kem.publicKey,
    fingerprints: [PQCrypto.fingerprint(sk.publicKey)],
  };

  const ledger = new AuditLedger(sk.secretKey);
  for (let i = 0; i < ledgerSeedEntries; i++) {
    ledger.append(enc.encode(`seed_event_${i}`));
  }

  return {
    laws,
    manifest,
    keys,
    ledger,
    voxelRoot: PQCrypto.hash(enc.encode('voxel')),
    nowMono: BigInt(Date.now() * 1_000_000),
    signerPubKey: sk.publicKey,
    computeMMX: () => ({ mm_coherence: 0.9, mm_conflict: 0.1, mm_drift: 0.05, wall_cost: 0.3 }),
  };
}

const TEST_REQUEST: EnforcementRequest = {
  action: 'cmd.run',
  subject: 'user',
  object: 'file',
  payload_hash: PQCrypto.hash(new TextEncoder().encode('payload')),
};

// ─── watermark unit tests ─────────────────────────────────────────────────────

describe('AuditLedger.isIntact watermark', () => {
  it('starts true on empty ledger', () => {
    const sk = PQCrypto.generateSigningKeys();
    const ledger = new AuditLedger(sk.secretKey);
    expect(ledger.isIntact).toBe(true);
  });

  it('stays true after multiple appends (we hold the key)', () => {
    const sk = PQCrypto.generateSigningKeys();
    const ledger = new AuditLedger(sk.secretKey);
    const enc = new TextEncoder();
    for (let i = 0; i < 50; i++) {
      ledger.append(enc.encode(`event_${i}`));
      expect(ledger.isIntact).toBe(true);
    }
  });

  it('verify() still does full O(n) chain verification', () => {
    const sk = PQCrypto.generateSigningKeys();
    const ledger = new AuditLedger(sk.secretKey);
    const enc = new TextEncoder();
    for (let i = 0; i < 10; i++) ledger.append(enc.encode(`event_${i}`));
    expect(ledger.verify(sk.publicKey)).toBe(true);
  });

  it('verifyAndSetWatermark() sets watermark based on full verification', () => {
    const sk = PQCrypto.generateSigningKeys();
    const sk2 = PQCrypto.generateSigningKeys();
    const ledger = new AuditLedger(sk.secretKey);
    const enc = new TextEncoder();
    for (let i = 0; i < 5; i++) ledger.append(enc.encode(`event_${i}`));

    // Verifying with correct key → true
    expect(ledger.verifyAndSetWatermark(sk.publicKey)).toBe(true);
    expect(ledger.isIntact).toBe(true);

    // Verifying with wrong key → false, watermark updates
    expect(ledger.verifyAndSetWatermark(sk2.publicKey)).toBe(false);
    expect(ledger.isIntact).toBe(false);
  });

  it('does not expose mutable audit events that can bypass the watermark', () => {
    const sk = PQCrypto.generateSigningKeys();
    const ledger = new AuditLedger(sk.secretKey);
    const returned = ledger.append(new TextEncoder().encode('immutable-event'));
    returned.event_data[0] ^= 0xff;
    returned.signature[0] ^= 0xff;

    const [exported] = ledger.getEvents();
    exported!.event_hash[0] ^= 0xff;
    exported!.prev_hash[0] ^= 0xff;

    expect(ledger.verify(sk.publicKey)).toBe(true);
    expect(ledger.isIntact).toBe(true);
  });
});

// ─── DECIDE() cryptographic work-budget regressions ──────────────────────────

describe('DECIDE() cryptographic work budget', () => {
  it('uses one ML-DSA signature for both the capsule and audit event', () => {
    const rt = makeRuntime(0);
    const signSpy = vi.spyOn(PQCrypto, 'sign');
    try {
      const result = DECIDE(TEST_REQUEST, rt);
      const [event] = rt.ledger.getEvents();

      expect(signSpy).toHaveBeenCalledTimes(1);
      expect(event!.signature).toEqual(result.proof.signature);
      expect(verifyDecisionCapsule(result.proof, rt.keys.signing_public)).toBe(true);
    } finally {
      signSpy.mockRestore();
    }
  });

  it('verifies an unchanged manifest once and invalidates on in-place mutation', () => {
    const rt = makeRuntime(0);
    const verifySpy = vi.spyOn(PQCrypto, 'verify');
    try {
      expect(DECIDE(TEST_REQUEST, rt).decision).toBe('ALLOW');
      expect(DECIDE(TEST_REQUEST, rt).decision).toBe('ALLOW');
      expect(verifySpy).toHaveBeenCalledTimes(1);

      rt.manifest.policy_weights.changed = 1;
      const mutated = DECIDE(TEST_REQUEST, rt);
      expect(mutated.decision).toBe('DENY');
      expect(mutated.reason_codes).toContain('MANIFEST_INVALID');
      expect(verifySpy).toHaveBeenCalledTimes(2);
    } finally {
      verifySpy.mockRestore();
    }
  });

  it('rejects a tampered decision capsule', () => {
    const rt = makeRuntime(0);
    const result = DECIDE(TEST_REQUEST, rt);
    const tampered = {
      ...result.proof,
      reason_codes: ['TAMPERED'],
    };
    expect(verifyDecisionCapsule(tampered, rt.keys.signing_public)).toBe(false);
  });

  it('DECIDE() returns ALLOW for clean request', () => {
    const rt = makeRuntime(0);
    rt.nowMono = BigInt(Date.now() * 1_000_000);
    const result = DECIDE(TEST_REQUEST, rt);
    expect(result.decision).toBe('ALLOW');
    expect(result.reason_codes).toHaveLength(0);
  });

  it('ledger grows correctly — each DECIDE appends one event', () => {
    const rt = makeRuntime(0);
    for (let i = 0; i < 10; i++) {
      rt.nowMono = BigInt(Date.now() * 1_000_000);
      DECIDE(TEST_REQUEST, rt);
    }
    expect(rt.ledger.length).toBe(10);
    expect(rt.ledger.isIntact).toBe(true);
  });

  it('audit chain passes full verify after 100 DECIDE calls', () => {
    const rt = makeRuntime(0);
    for (let i = 0; i < 100; i++) {
      rt.nowMono = BigInt(Date.now() * 1_000_000);
      DECIDE(TEST_REQUEST, rt);
    }
    // The full O(n) verify should still pass — chain is correct by construction
    expect(rt.ledger.verify(rt.keys.signing_public)).toBe(true);
  });
});
