import { describe, expect, it } from 'vitest';
import { BrowserSession } from '../../src/browser/session.js';
import type {
  ActionResult,
  BrowserAction,
  BrowserObservation,
  BrowserSessionConfig,
} from '../../src/browser/types.js';

function observe(url: string): BrowserObservation {
  return {
    sessionId: 'sess-test',
    sequence: 1,
    timestamp: Date.now(),
    page: {
      url,
      title: 'Page',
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
}

const config = {
  sessionId: 'sess-test',
  agentId: 'agent-test',
  tongue: 'KO',
  browserType: 'chromium',
  headless: true,
  viewport: { width: 1280, height: 720 },
  timeout: 30000,
} as BrowserSessionConfig;

/** Play `steps` actions through the real session loop; failing actions are recorded as errors. */
async function replay(
  url: string,
  action: BrowserAction,
  steps: number,
  succeeds: (i: number) => boolean
) {
  const session = new BrowserSession(config);
  const seen = new Set<string>();
  for (let i = 0; i < steps; i++) {
    const { governance, canExecute } = await session.evaluateAction(action, observe(url));
    seen.add(governance.decision);
    if (canExecute) {
      session.recordResult('entry', { success: succeeds(i), duration: 1 } as ActionResult);
    }
  }
  return { seen, stats: session.getStatistics() };
}

// Regression for 2026-12-03: once the evaluator divided by the L12 safety score, each QUARANTINE (+0.03 session
// risk) raised the next score, so honest sessions on sensitive sites ratcheted themselves to DENY.
describe('BrowserSession risk loop', () => {
  const click: BrowserAction = { type: 'click', selector: '#continue' };

  it('does not ratchet an honest session on a bank site to ESCALATE or DENY', async () => {
    const { seen, stats } = await replay('https://chase.com/accounts', click, 300, () => true);
    expect(seen.has('ESCALATE')).toBe(false);
    expect(seen.has('DENY')).toBe(false);
    expect(stats.sessionRisk).toBe(0);
  });

  it('tolerates rare failures over a long session', async () => {
    const { seen } = await replay('https://example.com', click, 2000, (i) => i % 50 !== 49);
    expect(seen.has('ESCALATE')).toBe(false);
    expect(seen.has('DENY')).toBe(false);
  });

  it('still stops a session whose actions keep failing', async () => {
    const { seen, stats } = await replay('https://example.com', click, 100, () => false);
    expect(seen.has('DENY')).toBe(true);
    expect(stats.sessionRisk).toBeGreaterThan(0.5);
  });
});
