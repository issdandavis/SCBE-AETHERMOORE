/**
 * @file pipeline14.open-items.test.ts
 * @module harmonic/pipeline14
 * @layer Layer 3, Layer 5, Layer 6, Layer 11, Layer 12, Layer 13
 * @component Regression tests for the five items left open by the 2026-12-03 layer check
 *
 *   1. Layer 6 and Layer 11 did nothing at their defaults, and the pipeline
 *      gave a caller no way to drive either from time or from history.
 *   2. Decision labels differed between implementations with no stated mapping.
 *   3. The Layer 5 distance was recorded and never read by the decision. It is
 *      now a labelled alternative (the invariant floor), computed on every
 *      call. The default stays the rule the specification states: a breathing
 *      factor above 1 is stricter and one below 1 is looser.
 *   4. (Python) Layer 3 did not use the six tongue weights. The parity half of
 *      that is checked here: both languages reproduce one fixture.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  CANONICAL_DECISIONS,
  DECISION_CANONICAL_TIER,
  Pipeline14Session,
  breathingFactorAt,
  canonicalDecision,
  decisionIsFailToNoise,
  layer3WeightedTransform,
  scbe14LayerPipeline,
} from '../../src/harmonic/pipeline14.js';

const FIXTURES = join(__dirname, '..', 'cross-language', 'fixtures');
const fixture = (name: string) => JSON.parse(readFileSync(join(FIXTURES, name), 'utf8'));

/** Deterministic pseudo-random numbers in [0, 1). */
function lcg(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

/** An input of 12 numbers (6 amplitudes, 6 phases) at a chosen scale. */
function input(rand: () => number, scale: number): number[] {
  return Array.from({ length: 12 }, () => (rand() * 2 - 1) * scale);
}

const STRICTNESS = { ALLOW: 0, QUARANTINE: 1, DENY: 2 } as const;

describe('Layer 6: breathing can be driven from time', () => {
  it('breathingFactorAt follows the 60-unit schedule and stays in [0.5, 2]', () => {
    expect(breathingFactorAt(0)).toBeCloseTo(1.25, 12);
    expect(breathingFactorAt(15)).toBeCloseTo(2.0, 12);
    expect(breathingFactorAt(45)).toBeCloseTo(0.5, 12);
    expect(breathingFactorAt(60)).toBeCloseTo(breathingFactorAt(0), 12);
    for (let t = 0; t <= 120; t += 0.5) {
      const b = breathingFactorAt(t);
      expect(b).toBeGreaterThanOrEqual(0.5 - 1e-12);
      expect(b).toBeLessThanOrEqual(2 + 1e-12);
    }
    expect(() => breathingFactorAt(NaN)).toThrow(RangeError);
    expect(() => breathingFactorAt(0, 2, 1, 0)).toThrow(RangeError);
  });

  it('with no time and no factor Layer 6 changes nothing (default unchanged)', () => {
    const t = input(lcg(1), 1);
    const result = scbe14LayerPipeline(t);
    expect(result.layers.l6_breathingFactor).toBe(1);
    expect(result.layers.l6_phaseDeviation).toBe(0);
    expect(result.layers.l5_realmDistance).toBeCloseTo(result.layers.l8_realmDist, 12);
    expect(result.gate.distance).toBe(result.layers.l8_realmDist);
    expect(result.gate.decisionPrimary).toBe(result.decision);
    expect(result.gate.riskPrimePrimary).toBe(result.riskPrime);
  });

  it('time selects the breathing factor; an explicit factor wins over time', () => {
    const t = input(lcg(2), 1);
    expect(scbe14LayerPipeline(t, { time: 15 }).layers.l6_breathingFactor).toBeCloseTo(2, 12);
    expect(scbe14LayerPipeline(t, { time: 45 }).layers.l6_breathingFactor).toBeCloseTo(0.5, 12);
    const both = scbe14LayerPipeline(t, { time: 15, breathingFactor: 0.75 });
    expect(both.layers.l6_breathingFactor).toBe(0.75);
    expect(() => scbe14LayerPipeline(t, { breathingFactor: NaN })).toThrow(RangeError);
  });

  it('breathing reaches Layer 12 as phase deviation, in the direction it moved', () => {
    const t = input(lcg(3), 2);
    const still = scbe14LayerPipeline(t);
    const expanded = scbe14LayerPipeline(t, { time: 15 });
    expect(expanded.layers.l6_normChange).toBeGreaterThan(0);
    expect(expanded.layers.l6_phaseDeviation).toBe(expanded.layers.l6_normChange);
    // Expansion: the safety score falls.
    expect(expanded.layers.l12_harmonic).toBeLessThan(still.layers.l12_harmonic);
    // Contraction: the default, direction-aware form adds nothing.
    const contracted = scbe14LayerPipeline(t, { time: 45 });
    expect(contracted.layers.l6_normChange).toBeLessThan(0);
    expect(contracted.layers.l6_phaseDeviation).toBe(0);
    // The other two forms stay in the tree and can be selected.
    const absolute = scbe14LayerPipeline(t, { time: 45, pdMode: 'absolute' });
    expect(absolute.gate.pdMode).toBe('absolute');
    expect(absolute.layers.l6_phaseDeviation).toBeCloseTo(-contracted.layers.l6_normChange, 12);
    expect(absolute.layers.l12_harmonic).toBeLessThan(contracted.layers.l12_harmonic);
    const none = scbe14LayerPipeline(t, { time: 15, pdMode: 'none' });
    expect(none.layers.l6_phaseDeviation).toBe(0);
    expect(none.layers.l12_harmonic).toBeGreaterThan(expanded.layers.l12_harmonic);
    expect(() => scbe14LayerPipeline(t, { pdMode: 'nope' as unknown as 'none' })).toThrow(
      RangeError
    );
  });
});

describe('Layers 5, 6 and 12: breathing direction, and the invariant floor as an alternative', () => {
  it('by default a factor below 1 is looser and a factor above 1 is stricter', () => {
    // What the specification states. 600 inputs, both directions.
    const rand = lcg(20261203);
    const count = { lower: 0, higher: 0, contractions: 0, expansions: 0 };
    for (let i = 0; i < 600; i++) {
      const t = input(rand, 0.2 + 3 * rand());
      const neutral = scbe14LayerPipeline(t);
      for (const breathingFactor of [0.5, 0.7]) {
        const loose = scbe14LayerPipeline(t, { breathingFactor });
        expect(loose.gate.mode).toBe('breathing_only');
        expect(loose.gate.pdMode).toBe('outward');
        expect(loose.riskPrime).toBeLessThanOrEqual(neutral.riskPrime + 1e-12);
        expect(STRICTNESS[loose.decision]).toBeLessThanOrEqual(STRICTNESS[neutral.decision]);
        // Under contraction the default equals this kernel's original rule exactly.
        const original = scbe14LayerPipeline(t, { breathingFactor, pdMode: 'none' });
        expect(loose.riskPrime).toBe(original.riskPrime);
        count.contractions++;
        if (loose.riskPrime < neutral.riskPrime - 1e-12) count.lower++;
      }
      for (const breathingFactor of [1.4, 2.0]) {
        const strict = scbe14LayerPipeline(t, { breathingFactor });
        expect(strict.riskPrime).toBeGreaterThanOrEqual(neutral.riskPrime - 1e-12);
        expect(STRICTNESS[strict.decision]).toBeGreaterThanOrEqual(STRICTNESS[neutral.decision]);
        count.expansions++;
        if (strict.riskPrime > neutral.riskPrime + 1e-12) count.higher++;
      }
    }
    expect(count).toEqual({ lower: 1200, higher: 1200, contractions: 1200, expansions: 1200 });
  });

  it('the invariant floor is computed on every call and fires only when asked', () => {
    const rand = lcg(20261203);
    let loosenedWithoutFloor = 0;
    for (let i = 0; i < 400; i++) {
      const t = input(rand, 0.2 + 3 * rand());
      const neutral = scbe14LayerPipeline(t);
      for (const breathingFactor of [0.5, 0.7, 1.4, 2.0]) {
        const stated = scbe14LayerPipeline(t, { breathingFactor });
        const floor = scbe14LayerPipeline(t, { breathingFactor, l5GateMode: 'invariant_floor' });
        // Under the floor no breathing factor judges an input less strictly than no breathing.
        expect(STRICTNESS[floor.decision]).toBeGreaterThanOrEqual(STRICTNESS[neutral.decision]);
        expect(floor.gate.distance).toBeGreaterThanOrEqual(neutral.gate.distance - 1e-9);
        expect(STRICTNESS[floor.decision]).toBeGreaterThanOrEqual(STRICTNESS[stated.decision]);
        // Each result names the primary rule's decision and the alternative's.
        expect(floor.gate.mode).toBe('invariant_floor');
        expect(floor.gate.decisionPrimary).toBe(stated.decision);
        expect(floor.gate.riskPrimePrimary).toBeCloseTo(stated.riskPrime, 12);
        expect(stated.gate.alternatives).toHaveLength(1);
        const [alternative] = stated.gate.alternatives;
        expect(alternative.rule).toBe('invariant_floor');
        expect(alternative.fired).toBe(false);
        expect(alternative.decision).toBe(floor.decision);
        expect(alternative.riskPrime).toBeCloseTo(floor.riskPrime, 12);
        expect(alternative.distance).toBe(floor.gate.distance);
        expect(floor.gate.alternatives[0].fired).toBe(true);
        if (STRICTNESS[stated.decision] < STRICTNESS[neutral.decision]) loosenedWithoutFloor++;
      }
    }
    // Without the floor contraction loosens decisions. That is the stated
    // behaviour, and it is what the floor turns off.
    expect(loosenedWithoutFloor).toBeGreaterThan(0);
  });

  it('the default rule is the primary one, and unknown names are refused', () => {
    const t = input(lcg(5), 2.5);
    const result = scbe14LayerPipeline(t, { breathingFactor: 0.5 });
    expect(result.gate.mode).toBe('breathing_only');
    expect(result.gate.distance).toBe(result.layers.l8_realmDist);
    expect(result.gate.decisionPrimary).toBe(result.decision);
    expect(result.gate.riskPrimePrimary).toBe(result.riskPrime);
    expect(() =>
      scbe14LayerPipeline(t, { l5GateMode: 'nope' as unknown as 'breathing_only' })
    ).toThrow(RangeError);
  });

  it('expansion raises the distance the decision reads under either rule', () => {
    const t = input(lcg(6), 1.5);
    for (const l5GateMode of ['breathing_only', 'invariant_floor'] as const) {
      const expanded = scbe14LayerPipeline(t, { breathingFactor: 2, l5GateMode });
      expect(expanded.layers.l8_realmDist).toBeGreaterThan(expanded.layers.l5_realmDistance);
      expect(expanded.gate.distance).toBe(expanded.layers.l8_realmDist);
    }
  });
});

describe('Layer 11: a session gives it history', () => {
  it('the stateless call says it had no history; a caller value says it had', () => {
    const t = input(lcg(7), 1);
    expect(scbe14LayerPipeline(t).layers.l11_historySupplied).toBe(false);
    expect(scbe14LayerPipeline(t, { dMidTerm: 0.2 }).layers.l11_historySupplied).toBe(true);
  });

  it('the first evaluation equals the stateless call; later ones use the history', () => {
    const near = input(lcg(8), 0.05);
    const far = input(lcg(9), 3);
    const session = new Pipeline14Session();
    expect(session.history()).toBeUndefined();
    const first = session.evaluate(near);
    expect(first).toEqual(scbe14LayerPipeline(near));
    expect(session.length).toBe(1);

    for (let i = 0; i < 7; i++) session.evaluate(far);
    const history = session.history()!;
    const farDistance = scbe14LayerPipeline(far).gate.distance;
    const nearDistance = first.gate.distance;
    expect(history.dMidTerm).toBeCloseTo((nearDistance + 7 * farDistance) / 8, 10);
    expect(history.dLongTerm).toBeCloseTo((nearDistance + 7 * farDistance) / 8, 10);

    // A near input after a far history carries more Layer 11 distance, and
    // more base risk, than the same input with no history.
    const afterFar = session.evaluate(near);
    const stateless = scbe14LayerPipeline(near);
    expect(afterFar.layers.l11_historySupplied).toBe(true);
    expect(afterFar.layers.l11_triadic).toBeGreaterThan(stateless.layers.l11_triadic);
    expect(afterFar.riskComponents.riskBase).toBeGreaterThan(stateless.riskComponents.riskBase);
    expect(afterFar.riskPrime).toBeGreaterThan(stateless.riskPrime);
  });

  it('a far input after a near history is not excused by it', () => {
    const near = input(lcg(10), 0.05);
    const far = input(lcg(11), 3);
    const session = new Pipeline14Session();
    for (let i = 0; i < 20; i++) session.evaluate(near);
    const result = session.evaluate(far);
    // The distance and harmonic terms read the current input in full.
    expect(result.gate.distance).toBe(scbe14LayerPipeline(far).gate.distance);
    expect(result.layers.l12_harmonic).toBe(scbe14LayerPipeline(far).layers.l12_harmonic);
    expect(result.decision).toBe('DENY');
  });

  it('windows, caller overrides, reset and bad options', () => {
    const session = new Pipeline14Session({}, { midWindow: 2, maxHistory: 3 });
    const inputs = [0.1, 0.5, 1, 2, 3].map((scale, i) => input(lcg(30 + i), scale));
    const distances = inputs.map((t) => session.evaluate(t).gate.distance);
    expect(session.length).toBe(3);
    const history = session.history()!;
    expect(history.dMidTerm).toBeCloseTo((distances[3] + distances[4]) / 2, 10);
    expect(history.dLongTerm).toBeCloseTo((distances[2] + distances[3] + distances[4]) / 3, 10);

    const overridden = session.evaluate(inputs[0], { dMidTerm: 0, dLongTerm: 0 });
    const expected = scbe14LayerPipeline(inputs[0], { dMidTerm: 0, dLongTerm: 0 });
    expect(overridden.layers.l11_triadic).toBe(expected.layers.l11_triadic);

    session.reset();
    expect(session.length).toBe(0);
    expect(session.history()).toBeUndefined();
    expect(() => new Pipeline14Session({}, { midWindow: 0 })).toThrow(RangeError);
    expect(() => new Pipeline14Session({}, { midWindow: 4, maxHistory: 2 })).toThrow(RangeError);
  });
});

describe('Layer 13: one label table for every implementation', () => {
  const labels = fixture('decision_labels.json');

  it('the TypeScript table is the shared fixture', () => {
    expect({ ...DECISION_CANONICAL_TIER }).toEqual(labels.tier);
    expect([...CANONICAL_DECISIONS]).toEqual(labels.canonical);
  });

  it('every native label maps to a canonical tier; unknown labels fail closed', () => {
    for (const [label, tier] of Object.entries(labels.tier)) {
      expect(canonicalDecision(label)).toBe(tier);
      expect(canonicalDecision(` ${label.toLowerCase()} `)).toBe(tier);
      expect(labels.canonical).toContain(tier);
      expect(decisionIsFailToNoise(label)).toBe(labels.fail_to_noise.includes(label));
    }
    for (const bad of ['', 'MAYBE', 'constructor', '__proto__', 'toString', null, undefined, 3]) {
      expect(canonicalDecision(bad)).toBe(labels.unknown_label_tier);
      expect(decisionIsFailToNoise(bad)).toBe(false);
    }
  });

  it('the pipeline result carries the canonical tier beside its native label', () => {
    const rand = lcg(12);
    for (let i = 0; i < 50; i++) {
      const result = scbe14LayerPipeline(input(rand, 3 * rand()));
      expect(result.canonicalDecision).toBe(canonicalDecision(result.decision));
      expect(result.layers.l13_decision).toBe(result.decision);
    }
  });
});

describe('Layer 3: the tongue weights, one fixture for both languages', () => {
  const l3 = fixture('l3_tongue_weights.json');

  it('the six weights are powers of the golden ratio', () => {
    const phi = (1 + Math.sqrt(5)) / 2;
    expect(l3.tongue_names).toEqual(['KO', 'AV', 'RU', 'CA', 'UM', 'DR']);
    l3.tongue_weights.forEach((weight: number, k: number) => {
      expect(weight).toBeCloseTo(Math.pow(phi, k), 9);
    });
  });

  it('layer3WeightedTransform reproduces the fixture', () => {
    for (const { x, expected } of l3.cases as { x: number[]; expected: number[] }[]) {
      const actual = layer3WeightedTransform(x);
      expect(actual).toHaveLength(expected.length);
      actual.forEach((value, i) => expect(value).toBeCloseTo(expected[i], 12));
    }
  });
});
