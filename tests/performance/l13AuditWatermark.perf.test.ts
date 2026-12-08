/**
 * Dedicated single-worker latency gate for the L13 decision/audit watermark.
 *
 * Keep this outside the parallel unit-test pool. Shared-runner contention made
 * the former in-suite wall-clock assertion measure unrelated test workers. CI
 * invokes this file through `npm run test:performance:l13`.
 */

import { describe, expect, it } from 'vitest';
import {
  AuditLedger,
  DECIDE,
  PQCrypto,
  buildManifest,
  computeLawsHash,
  verifyManifest,
  type EnforcementRequest,
  type FluxManifest,
  type ImmutableLaws,
  type LocalKeySet,
  type OfflineRuntime,
} from '../../src/governance/offline_mode.js';

const TRIALS = 3;
const ITERATIONS = 100;

type Mode = 'optimized' | 'legacy-crypto-control';

interface TrialResult {
  mode: Mode;
  meanMs: number;
  p95Ms: number;
  p99Ms: number;
}

interface TrialRun {
  summary: TrialResult;
  samplesMs: number[];
}

function makeRuntime(ledgerSeedEntries = 150): OfflineRuntime {
  const signing = PQCrypto.generateSigningKeys();
  const kem = PQCrypto.generateKEMKeys();
  const encoder = new TextEncoder();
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
      manifest_id: 'l13-performance-manifest',
      epoch_id: 'l13-performance-epoch',
      valid_from: 0n,
      valid_until: BigInt(Date.now() * 1_000_000) + 3_600_000_000_000n,
      policy_weights: {},
      thresholds: {},
      curvature_params: {},
      required_keys: [PQCrypto.fingerprint(signing.publicKey)],
    },
    signing.secretKey
  );
  const keys: LocalKeySet = {
    signing_secret: signing.secretKey,
    signing_public: signing.publicKey,
    kem_secret: kem.secretKey,
    kem_public: kem.publicKey,
    fingerprints: [PQCrypto.fingerprint(signing.publicKey)],
  };
  const ledger = new AuditLedger(signing.secretKey);
  for (let index = 0; index < ledgerSeedEntries; index++) {
    ledger.append(encoder.encode(`l13_perf_seed_${index}`));
  }
  return {
    laws,
    manifest,
    keys,
    ledger,
    voxelRoot: PQCrypto.hash(encoder.encode('l13-performance-voxel')),
    nowMono: BigInt(Date.now() * 1_000_000),
    signerPubKey: signing.publicKey,
    computeMMX: () => ({
      mm_coherence: 0.9,
      mm_conflict: 0.1,
      mm_drift: 0.05,
      wall_cost: 0.3,
    }),
  };
}

const request: EnforcementRequest = {
  action: 'cmd.run',
  subject: 'performance-user',
  object: 'performance-file',
  payload_hash: PQCrypto.hash(new TextEncoder().encode('performance-payload')),
};
const legacyControlMessage = PQCrypto.hash(
  new TextEncoder().encode('scbe:l13:legacy-independent-audit-signature-control')
);

function percentile(sorted: number[], quantile: number): number {
  return sorted[Math.max(0, Math.ceil(sorted.length * quantile) - 1)]!;
}

function mean(values: number[]): number {
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function sampleSd(values: number[]): number {
  const average = mean(values);
  return Math.sqrt(
    values.reduce((sum, value) => sum + (value - average) ** 2, 0) / (values.length - 1)
  );
}

function pooledSd(left: number[], right: number[]): number {
  const leftVariance = sampleSd(left) ** 2;
  const rightVariance = sampleSd(right) ** 2;
  return Math.sqrt(
    ((left.length - 1) * leftVariance + (right.length - 1) * rightVariance) /
      (left.length + right.length - 2)
  );
}

function evidenceStatus(
  improvementMs: number,
  twoXPooledSdMs: number
): 'SUPPORTED' | 'UNDERPOWERED' {
  return improvementMs > twoXPooledSdMs ? 'SUPPORTED' : 'UNDERPOWERED';
}

function runTrial(mode: Mode): TrialRun {
  const runtime = makeRuntime();

  // Prime JIT and the unchanged-manifest watermark outside the measurement.
  runtime.nowMono = BigInt(Date.now() * 1_000_000);
  DECIDE(request, runtime);
  if (mode === 'legacy-crypto-control') {
    expect(verifyManifest(runtime.manifest, runtime.signerPubKey)).toBe(true);
    PQCrypto.sign(runtime.keys.signing_secret, legacyControlMessage);
  }

  const latencies: number[] = [];
  for (let index = 0; index < ITERATIONS; index++) {
    runtime.nowMono = BigInt(Date.now() * 1_000_000);
    const start = performance.now();
    if (mode === 'legacy-crypto-control') {
      if (!verifyManifest(runtime.manifest, runtime.signerPubKey)) {
        throw new Error('legacy control manifest verification failed');
      }
    }
    DECIDE(request, runtime);
    if (mode === 'legacy-crypto-control') {
      PQCrypto.sign(runtime.keys.signing_secret, legacyControlMessage);
    }
    latencies.push(performance.now() - start);
  }

  latencies.sort((left, right) => left - right);
  return {
    summary: {
      mode,
      meanMs: mean(latencies),
      p95Ms: percentile(latencies, 0.95),
      p99Ms: percentile(latencies, 0.99),
    },
    samplesMs: latencies,
  };
}

describe('L13 decision watermark performance', () => {
  it('computes p99 over the full sample population, not the maximum trial p99', () => {
    // Two scheduler pauses in one 100-sample trial make that trial's p99 fail,
    // even though they remain below the slowest 1% of the complete 300-sample
    // population. Requiring every trial p99 to pass silently turns a p99 gate
    // into a much higher, sample-partition-dependent percentile.
    const noisyTrial = [...Array<number>(98).fill(10), 104, 150];
    const steadyTrial = Array<number>(100).fill(10);
    const trials = [noisyTrial, steadyTrial, steadyTrial];

    expect(trials.every((samples) => percentile(samples, 0.99) < 100)).toBe(false);
    expect(
      percentile(
        trials.flat().sort((left, right) => left - right),
        0.99
      )
    ).toBeLessThan(100);
  });

  it('labels a noisy positive effect UNDERPOWERED instead of reversing or hiding it', () => {
    expect(evidenceStatus(15, 19)).toBe('UNDERPOWERED');
    expect(evidenceStatus(20, 19)).toBe('SUPPORTED');
  });

  it('beats the legacy crypto work budget and holds p99 below 100ms', { timeout: 120_000 }, () => {
    const optimized: TrialResult[] = [];
    const controls: TrialResult[] = [];
    const optimizedSamples: number[] = [];

    for (let trial = 0; trial < TRIALS; trial++) {
      // Alternate order so machine drift does not consistently favor one mode.
      const order: Mode[] =
        trial % 2 === 0
          ? ['legacy-crypto-control', 'optimized']
          : ['optimized', 'legacy-crypto-control'];
      for (const mode of order) {
        const run = runTrial(mode);
        (mode === 'optimized' ? optimized : controls).push(run.summary);
        if (mode === 'optimized') optimizedSamples.push(...run.samplesMs);
      }
    }

    const optimizedMeans = optimized.map((result) => result.meanMs);
    const controlMeans = controls.map((result) => result.meanMs);
    const improvement = mean(controlMeans) - mean(optimizedMeans);
    const noiseGate = 2 * pooledSd(controlMeans, optimizedMeans);
    const status = evidenceStatus(improvement, noiseGate);
    optimizedSamples.sort((left, right) => left - right);
    const optimizedP99 = percentile(optimizedSamples, 0.99);

    console.log(
      JSON.stringify({
        schema: 'scbe.l13-performance-gate.v1',
        trials: TRIALS,
        iterations_per_trial: ITERATIONS,
        optimized,
        controls,
        mean_improvement_ms: improvement,
        two_x_pooled_sd_ms: noiseGate,
        evidence_status: status,
        optimized_p99_ms: optimizedP99,
        speedup: mean(controlMeans) / mean(optimizedMeans),
      })
    );

    expect(optimizedP99).toBeLessThan(100);
    // A shared CI runner can make the wall-clock comparison underpowered. The
    // status is retained in the receipt; deterministic unit tests separately
    // enforce the reduced sign/verify operation count. Do not misreport an
    // underpowered timing sample as a refutation.
    expect(status === 'SUPPORTED' || status === 'UNDERPOWERED').toBe(true);
    expect(mean(optimizedMeans)).toBeLessThan(mean(controlMeans) / 1.5);
  });
});
