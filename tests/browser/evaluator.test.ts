import { describe, expect, it } from 'vitest';
import { BrowserActionEvaluator } from '../../src/browser/evaluator.js';
import type { BrowserAction, BrowserObservation } from '../../src/browser/types.js';

function makeObservation(overrides: Partial<BrowserObservation> = {}): BrowserObservation {
  const base: BrowserObservation = {
    sessionId: 'sess-test',
    sequence: 1,
    timestamp: Date.now(),
    page: {
      url: 'https://example.com',
      title: 'Example',
      readyState: 'complete',
      viewport: { width: 1280, height: 720 },
      scroll: { x: 0, y: 0 },
      interactiveElements: [],
      forms: [],
      dialogs: [],
      loadTime: 120,
      timestamp: Date.now(),
    },
  };
  return { ...base, ...overrides, page: { ...base.page, ...(overrides.page ?? {}) } };
}

describe('BrowserActionEvaluator', () => {
  it('applies custom thresholds during decisioning', () => {
    const observation = makeObservation({
      page: {
        url: 'https://www.google.com/search?q=scbe',
      },
    });

    const action: BrowserAction = { type: 'scroll', delta: { x: 0, y: 300 } };
    const sessionState = { sessionRisk: 0, actionCount: 0, errorCount: 0 };

    const defaultEvaluator = new BrowserActionEvaluator();
    const tightenedEvaluator = new BrowserActionEvaluator({
      thresholds: { allow: 0.01, quarantine: 0.2, escalate: 0.8, deny: 0.8 },
    });

    const defaultDecision = defaultEvaluator.evaluate(action, observation, sessionState).decision;
    const tightenedDecision = tightenedEvaluator.evaluate(
      action,
      observation,
      sessionState
    ).decision;

    expect(defaultDecision).toBe('ALLOW');
    expect(tightenedDecision).not.toBe(defaultDecision);
  });

  it('builds deterministic sidepanel brief with cautions and ranked recommendations', () => {
    const interactiveElements = Array.from({ length: 10 }, (_, idx) => ({
      tagName: idx === 2 ? 'button' : 'a',
      id: idx === 2 ? 'continue' : `el-${idx}`,
      classList: ['interactive'],
      textContent: idx === 2 ? 'Continue' : `Element ${idx}`,
      bounds: { x: 10 + idx, y: 20 + idx, width: 100, height: 24 },
      visible: true,
      interactive: true,
      dataAttributes: {},
    }));

    const observation = makeObservation({
      page: {
        url: 'https://bank.example.com/login',
        title: 'Secure Login',
        interactiveElements,
        forms: [
          {
            identifier: 'login',
            action: '/login',
            method: 'POST',
            fields: [
              {
                name: 'password',
                type: 'password',
                value: '',
                required: true,
                sensitivity: 'password',
              },
            ],
            hasSensitiveFields: true,
            sensitiveFieldTypes: ['password'],
          },
        ],
      },
    });

    const evaluator = new BrowserActionEvaluator();
    const brief = evaluator.buildSidepanelBrief(observation, {
      sessionRisk: 0.2,
      actionCount: 5,
      errorCount: 0,
    });

    expect(brief.url).toBe(observation.page.url);
    expect(brief.title).toBe('Secure Login');
    expect(brief.pageSummary).toContain('Secure Login');
    expect(brief.cautionFlags).toContain('sensitive_form_detected');
    expect(brief.recommendations.length).toBeGreaterThan(0);
    expect(
      brief.recommendations.some(
        (rec) => rec.action.type === 'click' && rec.action.selector === '#continue'
      )
    ).toBe(true);

    for (let i = 1; i < brief.recommendations.length; i++) {
      expect(brief.recommendations[i].riskScore).toBeGreaterThanOrEqual(
        brief.recommendations[i - 1].riskScore
      );
    }
  });
});

// Regression for 2026-12-03: risk was MULTIPLIED by the L12 safety score, so it fell as a session got worse
// (risk 0.9, 400 actions, 40 errors scored 0.060 against 0.062 for a brand-new session; everything was ALLOW).
describe('BrowserActionEvaluator risk direction', () => {
  const evaluator = new BrowserActionEvaluator();
  const scroll: BrowserAction = { type: 'scroll', delta: { x: 0, y: 300 } };
  const click: BrowserAction = { type: 'click', selector: '#a' };
  const script: BrowserAction = { type: 'execute_script', script: '1' };
  const unknownSite = makeObservation();
  const state = (sessionRisk: number, actionCount: number, errorCount: number) => ({
    sessionRisk,
    actionCount,
    errorCount,
  });

  it('scores a bad session above a clean one for the same action, and denies it', () => {
    const clean = evaluator.evaluate(scroll, unknownSite, state(0, 0, 0));
    const bad = evaluator.evaluate(scroll, unknownSite, state(0.9, 400, 40));
    expect(bad.riskScore).toBeGreaterThan(clean.riskScore);
    expect(bad.decision).toBe('DENY');
  });

  it('never lowers risk when session risk or errors rise', () => {
    const sites = ['https://example.com', 'https://www.google.com', 'https://chase.com'];
    for (const action of [scroll, click, script])
      for (const url of sites)
        for (const actionCount of [0, 10, 50, 200, 1000])
          for (const errorCount of [0, 1, 5, 20])
            for (let i = 0; i < 10; i++) {
              const o = makeObservation({ page: { url } as BrowserObservation['page'] });
              const sr = i / 10;
              const base = evaluator.evaluate(action, o, state(sr, actionCount, errorCount));
              const moreRisk = evaluator.evaluate(
                action,
                o,
                state(sr + 0.1, actionCount, errorCount)
              );
              const moreErrors = evaluator.evaluate(
                action,
                o,
                state(sr, actionCount, errorCount + 1)
              );
              expect(moreRisk.riskScore).toBeGreaterThanOrEqual(base.riskScore - 1e-12);
              expect(moreErrors.riskScore).toBeGreaterThanOrEqual(base.riskScore - 1e-12);
            }
  });

  it('does not escalate a clean session for its length alone', () => {
    for (let actionCount = 0; actionCount <= 5000; actionCount += 50)
      for (const action of [scroll, click]) {
        const { decision } = evaluator.evaluate(action, unknownSite, state(0, actionCount, 0));
        expect(['ALLOW', 'QUARANTINE']).toContain(decision);
      }
  });

  it('reads errors as a rate: rare failures in a long session stay below ESCALATE, a run of them does not', () => {
    const rare = evaluator.evaluate(click, unknownSite, state(0, 2000, 40));
    const run = evaluator.evaluate(click, unknownSite, state(0, 15, 15));
    expect(['ALLOW', 'QUARANTINE']).toContain(rare.decision);
    expect(['ESCALATE', 'DENY']).toContain(run.decision);
    expect(run.riskScore).toBeGreaterThan(rare.riskScore);
  });
});
