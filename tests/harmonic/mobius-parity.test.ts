/**
 * Möbius parity test for the pipeline14 mobiusAdd.
 *
 * The expected values were computed from the Python reference
 * mobius_add in src/scbe_14layer_reference.py (the standard Ungar
 * formula). The previous TypeScript version in
 * packages/kernel/src/pipeline14.ts included a Lorentz gamma factor
 * that does not belong in that formula, so it failed u ⊕ 0 = u
 * (returning gamma·u) and u ⊕ (-u) = 0 (landing on the boundary),
 * with errors growing to ~1.18 near the ball boundary. The
 * mobiusAdd in packages/kernel/src/hyperbolic.ts already used the
 * correct Ungar coefficients; this test pins pipeline14 to the
 * same values so the implementations cannot drift apart again.
 */

import { describe, it, expect } from 'vitest';
import { mobiusAdd } from '../../src/harmonic/pipeline14';

const TOL = 1e-12;

const cases: Array<{ name: string; u: number[]; v: number[]; expected: number[] }> = [
  { name: 'identity-u-plus-zero', u: [0.3, 0.4], v: [0, 0], expected: [0.3, 0.4] },
  { name: 'identity-zero-plus-v', u: [0, 0], v: [0.3, 0.4], expected: [0.3, 0.4] },
  { name: 'inverse-cancels', u: [0.6, 0], v: [-0.6, 0], expected: [0, 0] },
  {
    name: 'mid-vectors',
    u: [0.5, 0.3],
    v: [-0.2, 0.6],
    expected: [0.5000000000000001, 0.6666666666666667],
  },
  {
    name: 'near-boundary',
    u: [0.7, 0.7],
    v: [-0.5, 0.69],
    expected: [0.7000836376618267, 0.7121185611894955],
  },
  {
    name: 'collinear-near-boundary',
    u: [0.9, 0],
    v: [0.5, 0],
    expected: [0.9655172413793104, 0],
  },
  {
    name: 'collinear-same-direction',
    u: [0, 0.9],
    v: [0, 0.9],
    expected: [0, 0.9944751381215468],
  },
  {
    name: 'mixed-signs',
    u: [0.2, -0.7],
    v: [0.4, 0.1],
    expected: [0.3837492117827223, -0.7080443203315016],
  },
];

function expectClose(actual: number[], expected: number[]) {
  expect(actual.length).toBe(expected.length);
  for (let i = 0; i < expected.length; i++) {
    expect(Math.abs(actual[i] - expected[i])).toBeLessThanOrEqual(TOL);
  }
}

describe('pipeline14 mobiusAdd parity with Python mobius_add', () => {
  it('u ⊕ 0 = u', () => {
    expectClose(mobiusAdd([0.3, 0.4], [0, 0]), [0.3, 0.4]);
  });

  it('0 ⊕ v = v', () => {
    expectClose(mobiusAdd([0, 0], [0.3, 0.4]), [0.3, 0.4]);
  });

  it('u ⊕ (-u) = 0', () => {
    expectClose(mobiusAdd([0.6, 0], [-0.6, 0]), [0, 0]);
  });

  it('matches the Python reference on every shared fixture', () => {
    for (const c of cases) {
      expectClose(mobiusAdd(c.u, c.v), c.expected);
    }
  });

  it('stays inside the Poincaré ball', () => {
    for (const c of cases) {
      const r = mobiusAdd(c.u, c.v);
      const norm = Math.sqrt(r.reduce((s, x) => s + x * x, 0));
      expect(norm).toBeLessThan(1);
    }
  });
});
