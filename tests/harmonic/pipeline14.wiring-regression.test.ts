/**
 * @file pipeline14.wiring-regression.test.ts
 * @module harmonic/pipeline14
 * @layer Layer 7, Layer 8, Layer 12
 * @component Regression tests for the defects found by the 2026-12-03 layer check
 *
 * Each test here failed before the fix it names:
 *   - Layer 7: mobiusAdd was not Möbius addition and did not preserve distance.
 *   - Layer 7: the pipeline could not be given a phase shift or a rotation.
 *   - Layer 8: realm centres were compared without the Layer 6 / Layer 7 map.
 *   - Layer 12: NaN and negative distances were accepted.
 */

import { describe, it, expect } from 'vitest';
import {
  layer5HyperbolicDistance,
  layer7PhaseTransform,
  layer12HarmonicScaling,
  mobiusAdd,
  scbe14LayerPipeline,
} from '../../src/harmonic/pipeline14.js';
import { mobiusAdd as mobiusAddReference } from '../../src/harmonic/hyperbolic.js';

const N = 12;

/** Small seeded generator so the random points are the same on every run. */
function lcg(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

function gauss(r: () => number): number {
  return Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(2 * Math.PI * r());
}

/** A point with the given norm in a random direction. */
function pointWithNorm(r: () => number, radius: number): number[] {
  const v = Array.from({ length: N }, () => gauss(r));
  const norm = Math.sqrt(v.reduce((s, x) => s + x * x, 0));
  return v.map((x) => (x / norm) * radius);
}

function identity(n: number): number[][] {
  return Array.from({ length: n }, (_, i) =>
    Array.from({ length: n }, (_, j) => (i === j ? 1 : 0))
  );
}

/** Rotation by `angle` in the plane of coordinates 0 and 1; identity elsewhere. */
function planeRotation(n: number, angle: number): number[][] {
  const Q = identity(n);
  Q[0][0] = Math.cos(angle);
  Q[0][1] = -Math.sin(angle);
  Q[1][0] = Math.sin(angle);
  Q[1][1] = Math.cos(angle);
  return Q;
}

describe('Layer 7: Möbius addition is an isometry (A7)', () => {
  it.each([0.01, 0.17, 0.3, 0.5, 0.7, 0.9])(
    'preserves hyperbolic distance for a shift of norm %s',
    (shiftNorm) => {
      const r = lcg(7);
      let worst = 0;
      for (let i = 0; i < 500; i++) {
        const u = pointWithNorm(r, r() * 0.9);
        const v = pointWithNorm(r, r() * 0.9);
        const a = pointWithNorm(r, shiftNorm);
        const before = layer5HyperbolicDistance(u, v, 1e-12);
        const after = layer5HyperbolicDistance(
          layer7PhaseTransform(u, a, identity(N)),
          layer7PhaseTransform(v, a, identity(N)),
          1e-12
        );
        worst = Math.max(worst, Math.abs(after - before) / Math.max(before, 1e-9));
      }
      // Before the fix the worst relative error was 0.048 at 0.17 and 6.5 at 0.5.
      expect(worst).toBeLessThan(1e-8);
    }
  );

  it('agrees with the reference Möbius addition in harmonic/hyperbolic', () => {
    const r = lcg(11);
    for (let i = 0; i < 200; i++) {
      const a = pointWithNorm(r, r() * 0.9);
      const u = pointWithNorm(r, r() * 0.9);
      const got = mobiusAdd(a, u);
      const want = mobiusAddReference(a, u);
      for (let k = 0; k < N; k++) expect(got[k]).toBeCloseTo(want[k], 12);
    }
  });

  it('has the origin as identity and (-a) as left inverse', () => {
    const r = lcg(13);
    const zero = new Array(N).fill(0);
    for (let i = 0; i < 100; i++) {
      const a = pointWithNorm(r, r() * 0.8);
      const u = pointWithNorm(r, r() * 0.8);
      const same = mobiusAdd(zero, u);
      const back = mobiusAdd(
        a.map((x) => -x),
        mobiusAdd(a, u)
      );
      for (let k = 0; k < N; k++) {
        expect(same[k]).toBeCloseTo(u[k], 14);
        expect(back[k]).toBeCloseTo(u[k], 10);
      }
    }
  });
});

describe('Layer 12: refuses a distance that is not a valid number (A12)', () => {
  it.each([NaN, Infinity, -Infinity, -5, -1e-9])('throws for d = %s', (bad) => {
    expect(() => layer12HarmonicScaling(bad)).toThrow(RangeError);
  });

  it.each([NaN, Infinity, -0.1])('throws for phase deviation = %s', (bad) => {
    expect(() => layer12HarmonicScaling(1, bad)).toThrow(RangeError);
  });

  it('still accepts zero and positive distances', () => {
    expect(layer12HarmonicScaling(0)).toBe(1);
    expect(layer12HarmonicScaling(1)).toBeCloseTo(0.5, 12);
    expect(layer12HarmonicScaling(1, 0.5)).toBeCloseTo(1 / 3, 12);
  });
});

describe('Pipeline: Layer 7 is reachable and frame-consistent with Layer 8', () => {
  const t = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6];

  it('default config equals an explicit zero shift and identity rotation', () => {
    const base = scbe14LayerPipeline(t);
    const explicit = scbe14LayerPipeline(t, {
      phaseShift: new Array(N).fill(0),
      rotation: identity(N),
    });
    expect(explicit.decision).toBe(base.decision);
    expect(explicit.riskPrime).toBeCloseTo(base.riskPrime, 12);
  });

  it('a shift and a rotation move the state but not its distance to the realms', () => {
    const r = lcg(17);
    const base = scbe14LayerPipeline(t);
    const moved = scbe14LayerPipeline(t, {
      phaseShift: pointWithNorm(r, 0.4),
      rotation: planeRotation(N, 0.7),
    });
    const stateShift = Math.sqrt(
      moved.layers.l7_transformed.reduce(
        (s, x, i) => s + (x - base.layers.l7_transformed[i]) ** 2,
        0
      )
    );
    expect(stateShift).toBeGreaterThan(0.05); // Layer 7 did something
    expect(moved.layers.l8_realmDist).toBeCloseTo(base.layers.l8_realmDist, 6);
    expect(moved.decision).toBe(base.decision);
  });

  it('with breathing, the state at a realm centre stays at that centre', () => {
    // The all-zero input lands on the origin realm. Breathing and the phase
    // transform must not push it away from its own realm.
    const zeros = new Array(N).fill(0);
    const r = lcg(19);
    for (const breathingFactor of [0.5, 1, 1.5, 2]) {
      const out = scbe14LayerPipeline(zeros, {
        breathingFactor,
        phaseShift: pointWithNorm(r, 0.3),
        rotation: planeRotation(N, 1.1),
      });
      expect(out.layers.l8_realmDist).toBeLessThan(1e-6);
    }
  });

  it('refuses a phase shift outside the ball or of the wrong length', () => {
    const outside = new Array(N).fill(0);
    outside[0] = 1.0;
    expect(() => scbe14LayerPipeline(t, { phaseShift: outside })).toThrow(RangeError);
    expect(() => scbe14LayerPipeline(t, { phaseShift: [0, 0, 0] })).toThrow(RangeError);
    expect(() => scbe14LayerPipeline(t, { rotation: identity(3) })).toThrow(RangeError);
  });
});
