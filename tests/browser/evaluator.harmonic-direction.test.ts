/**
 * @file evaluator.harmonic-direction.test.ts
 * @module browser/evaluator
 * @layer Layer 5, Layer 12, Layer 13
 * @component Regression tests for the browser risk gate (2026-12-03)
 *
 * Before the fixes these tests guard:
 *   - computeRiskScore multiplied risk by the Layer 12 safety score (0..1], so
 *     risk FELL as a session moved away from safe and every action was ALLOW.
 *   - "Safe" was the centre of the ball, where no clean session ever sits, and
 *     session length counted as distance from safe.
 *   - Every QUARANTINE added session risk that nothing took away, so a session
 *     with no errors at all ran away to sessionRisk = 1.
 *   - The agent recorded results under a made-up ID, so no result ever reached
 *     the session history.
 */

import { describe, expect, it } from 'vitest';
import { BrowserActionEvaluator, computeRiskScore } from '../../src/browser/evaluator.js';
import { BrowserSession } from '../../src/browser/session.js';
import type { BrowserAction, BrowserObservation } from '../../src/browser/types.js';

function makeObservation(url: string): BrowserObservation {
  return {
    sessionId: 'sess-test',
    sequence: 1,
    timestamp: 0,
    page: {
      url,
      title: 'Test',
      readyState: 'complete',
      viewport: { width: 1280, height: 720 },
      scroll: { x: 0, y: 0 },
      interactiveElements: [],
      forms: [],
      dialogs: [],
      loadTime: 1,
      timestamp: 0,
    },
  } as BrowserObservation;
}

const UNKNOWN = 'https://example.com';
const SEARCH = 'https://www.google.com/search?q=scbe';
const SHOPPING = 'https://shop.example.com';
const BANK = 'https://mybank.example.com';

const SCROLL = { type: 'scroll', delta: { x: 0, y: 300 } } as BrowserAction;
const CLICK = { type: 'click', selector: '#a' } as unknown as BrowserAction;
const TYPE = { type: 'type', selector: '#q', text: 'hello' } as unknown as BrowserAction;
const NAVIGATE = { type: 'navigate', url: 'https://example.com/a' } as unknown as BrowserAction;

/** An ordinary browsing mix. */
const ORDINARY: BrowserAction[] = [NAVIGATE, SCROLL, CLICK, SCROLL, TYPE, CLICK];

/** Actions with the highest sensitivity. */
const HOSTILE = [
  { type: 'execute_script', script: 'x()' },
  { type: 'download', url: 'https://bank.example/x' },
  { type: 'upload', selector: '#f', files: ['a'] },
  { type: 'set_cookie', name: 'a', value: 'b' },
] as unknown as BrowserAction[];

function outputs(
  action: BrowserAction,
  url: string,
  state: { sessionRisk: number; actionCount: number; errorCount: number }
) {
  const out = computeRiskScore(action, makeObservation(url), state);
  return {
    score: out.score,
    baseRisk: out.pipelineOutputs.baseRisk as number,
    distance: out.pipelineOutputs.hyperbolicDistance as number,
    harmonicFactor: out.pipelineOutputs.harmonicFactor as number,
  };
}

function newSession(id: string): BrowserSession {
  return new BrowserSession({
    sessionId: id,
    agentId: 'agent-test',
    tongue: 'DR',
    browserType: 'chromium',
    headless: true,
    viewport: { width: 1280, height: 720 },
  });
}

/** Run a session; `fails(i)` says whether executed action i fails. */
async function runSession(
  url: string,
  actions: BrowserAction[],
  steps: number,
  fails: (i: number) => boolean = () => false
) {
  const session = newSession(`sim-${url}-${steps}`);
  const decisions: Record<string, number> = { ALLOW: 0, QUARANTINE: 0, ESCALATE: 0, DENY: 0 };
  let executed = 0;
  let firstBlocked = -1;
  for (let i = 0; i < steps; i++) {
    const { governance, canExecute, entryId } = await session.evaluateAction(
      actions[i % actions.length],
      makeObservation(url)
    );
    decisions[governance.decision]++;
    if (canExecute) {
      executed++;
      session.recordResult(entryId, { success: !fails(i), duration: 1 });
    } else if (firstBlocked < 0) {
      firstBlocked = i;
    }
  }
  const state = (session as unknown as { state: { sessionRisk: number; errorCount: number } })
    .state;
  return { decisions, executed, firstBlocked, sessionRisk: state.sessionRisk };
}

describe('computeRiskScore: risk rises with drift from the safe state', () => {
  it('a clean new session sits at the safe reference: distance 0, score = base risk', () => {
    for (const action of [SCROLL, CLICK, TYPE, NAVIGATE]) {
      const out = outputs(action, UNKNOWN, { sessionRisk: 0, actionCount: 0, errorCount: 0 });
      expect(out.distance).toBeCloseTo(0, 9);
      expect(out.harmonicFactor).toBeCloseTo(1, 9);
      expect(out.score).toBeCloseTo(out.baseRisk, 9);
    }
  });

  it('session length alone is not distance from safe', () => {
    for (const actionCount of [1, 50, 100, 400, 5000]) {
      const out = outputs(CLICK, UNKNOWN, { sessionRisk: 0, actionCount, errorCount: 0 });
      expect(out.distance).toBeCloseTo(0, 9);
      expect(out.score).toBeCloseTo(out.baseRisk, 9);
    }
  });

  it('the score never falls as accumulated session risk grows', () => {
    let previous = -1;
    for (let k = 0; k <= 20; k++) {
      const { score } = outputs(CLICK, UNKNOWN, {
        sessionRisk: k / 20,
        actionCount: 50,
        errorCount: 0,
      });
      expect(score).toBeGreaterThanOrEqual(previous);
      previous = score;
    }
  });

  it('the score never falls as errors accumulate', () => {
    let previous = -1;
    for (let errorCount = 0; errorCount <= 40; errorCount++) {
      const { score } = outputs(CLICK, UNKNOWN, { sessionRisk: 0.1, actionCount: 50, errorCount });
      expect(score).toBeGreaterThanOrEqual(previous);
      previous = score;
    }
  });

  it('the harmonic factor never lowers risk below the base risk', () => {
    for (const sessionRisk of [0, 0.3, 0.6, 0.9]) {
      for (const errorCount of [0, 3, 10, 40]) {
        const out = outputs(SCROLL, UNKNOWN, { sessionRisk, actionCount: 100, errorCount });
        expect(out.harmonicFactor).toBeGreaterThan(0);
        expect(out.harmonicFactor).toBeLessThanOrEqual(1);
        expect(out.score).toBeGreaterThanOrEqual(Math.min(out.baseRisk, 1) - 1e-12);
      }
    }
  });

  it('a degraded session scores higher than a clean one (was 0.060 against 0.062)', () => {
    const clean = outputs(SCROLL, UNKNOWN, { sessionRisk: 0, actionCount: 0, errorCount: 0 });
    const degraded = outputs(SCROLL, UNKNOWN, {
      sessionRisk: 0.9,
      actionCount: 400,
      errorCount: 40,
    });
    expect(degraded.score).toBeGreaterThan(clean.score);
    expect(degraded.score).toBeGreaterThanOrEqual(0.85); // DENY band
  });

  it('the same drift costs more on a sensitive domain', () => {
    const state = { sessionRisk: 0.3, actionCount: 50, errorCount: 3 };
    expect(outputs(SCROLL, BANK, state).score).toBeGreaterThan(
      outputs(SCROLL, SEARCH, state).score
    );
  });

  it('a session state that is not a number fails closed', () => {
    const evaluator = new BrowserActionEvaluator();
    for (const bad of [NaN, Infinity]) {
      const state = { sessionRisk: bad, actionCount: 0, errorCount: 0 };
      expect(outputs(SCROLL, UNKNOWN, state).score).toBe(1);
      expect(evaluator.evaluate(SCROLL, makeObservation(UNKNOWN), state).decision).toBe('DENY');
    }
    const badErrors = { sessionRisk: 0, actionCount: 0, errorCount: NaN };
    expect(outputs(SCROLL, UNKNOWN, badErrors).score).toBe(1);
  });
});

describe('BrowserSession: the enforcement state settles for a clean session', () => {
  it.each([
    ['unknown', UNKNOWN],
    ['search', SEARCH],
    ['shopping', SHOPPING],
    ['banking', BANK],
  ])('300 ordinary actions that all succeed on a %s domain are never blocked', async (_n, url) => {
    const run = await runSession(url, ORDINARY, 300);
    expect(run.executed).toBe(300);
    expect(run.decisions.ESCALATE).toBe(0);
    expect(run.decisions.DENY).toBe(0);
    expect(run.sessionRisk).toBeLessThan(0.05);
  });

  it('a session whose actions all fail is stopped early', async () => {
    const run = await runSession(UNKNOWN, ORDINARY, 100, () => true);
    expect(run.firstBlocked).toBeGreaterThanOrEqual(0);
    expect(run.firstBlocked).toBeLessThan(20);
    expect(run.decisions.DENY).toBeGreaterThan(50);
    expect(run.sessionRisk).toBeGreaterThan(0.8);
  });

  it('a session where one action in three fails is stopped', async () => {
    const run = await runSession(UNKNOWN, ORDINARY, 300, (i) => (i + 1) % 3 === 0);
    expect(run.firstBlocked).toBeGreaterThanOrEqual(0);
    expect(run.executed).toBeLessThan(60);
  });

  it.each([
    ['banking', BANK],
    ['unknown', UNKNOWN],
  ])('high-sensitivity actions on a %s domain are stopped at once', async (_n, url) => {
    const run = await runSession(url, HOSTILE, 60);
    expect(run.decisions.ALLOW).toBe(0);
    expect(run.firstBlocked).toBe(0);
    expect(run.executed).toBeLessThanOrEqual(5);
    expect(run.decisions.DENY).toBeGreaterThan(40);
  });
});

describe('BrowserSession: results reach the history entry they belong to', () => {
  type Internals = {
    state: { sessionRisk: number; errorCount: number };
    history: { id: string; result?: { success: boolean } }[];
  };

  it('evaluateAction returns the ID of its history entry', async () => {
    const session = newSession('ids');
    const { entryId } = await session.evaluateAction(SCROLL, makeObservation(SEARCH));
    session.recordResult(entryId, { success: true, duration: 1 });
    const internals = session as unknown as Internals;
    const entry = internals.history.find((h) => h.id === entryId);
    expect(entry).toBeDefined();
    expect(entry!.result!.success).toBe(true);
  });

  it('a monitored action that succeeds returns its risk charge, once', async () => {
    const session = newSession('refund');
    const internals = session as unknown as Internals;
    // A click on a banking domain is in the QUARANTINE band for a clean session.
    const { governance, canExecute, entryId } = await session.evaluateAction(
      CLICK,
      makeObservation(BANK)
    );
    expect(governance.decision).toBe('QUARANTINE');
    expect(canExecute).toBe(true);
    expect(internals.state.sessionRisk).toBeCloseTo(0.03, 12);
    session.recordResult(entryId, { success: true, duration: 1 });
    expect(internals.state.sessionRisk).toBe(0);
    session.recordResult(entryId, { success: true, duration: 1 }); // a repeat changes nothing
    expect(internals.state.sessionRisk).toBe(0);
  });

  it('a monitored action that fails keeps its risk charge', async () => {
    const session = newSession('charge');
    const internals = session as unknown as Internals;
    const { entryId } = await session.evaluateAction(CLICK, makeObservation(BANK));
    session.recordResult(entryId, { success: false, duration: 1 });
    expect(internals.state.sessionRisk).toBeCloseTo(0.03, 12);
    expect(internals.state.errorCount).toBe(1);
  });

  it('a result recorded under an unknown ID returns nothing', async () => {
    const session = newSession('unknown-id');
    const internals = session as unknown as Internals;
    await session.evaluateAction(CLICK, makeObservation(BANK));
    session.recordResult('not-a-real-entry', { success: true, duration: 1 });
    expect(internals.state.sessionRisk).toBeCloseTo(0.03, 12);
  });
});
