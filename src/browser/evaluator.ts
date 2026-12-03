/**
 * SCBE Browser Action Evaluator
 * ==============================
 *
 * Evaluates browser actions through the SCBE 14-layer governance pipeline.
 *
 * Pipeline flow:
 * 1. Action → Semantic encoding (Polyglot L1-2)
 * 2. Position encoding (Aethercode L4 Poincaré)
 * 3. Hyperbolic distance metrics (L5)
 * 4. Harmonic scaling (L12)
 * 5. Risk decision (L13 with Hive Memory)
 * 6. 4-tier decision: ALLOW / QUARANTINE / ESCALATE / DENY
 *
 * @module browser/evaluator
 * @layer Layers 1-14 (full pipeline)
 * @version 3.0.0
 */

import { randomUUID } from 'crypto';
import { TongueCode, TONGUE_CODES } from '../tokenizer/ss1.js';
import {
  BrowserAction,
  BrowserObservation,
  BrowserDecision,
  GovernanceResult,
  SidepanelBrief,
  SidepanelActionRecommendation,
  ACTION_SENSITIVITY,
  DOMAIN_RISK,
  DomainRiskCategory,
  describeAction,
  isNavigateAction,
  isTypeAction,
  isExecuteScriptAction,
} from './types.js';
import {
  layer1ComplexState,
  layer2Realification,
  layer3WeightedTransform,
  layer4PoincareEmbedding,
  layer5HyperbolicDistance,
  layer12HarmonicScaling,
} from '../harmonic/pipeline14.js';

// =============================================================================
// CONSTANTS
// =============================================================================

const PHI = 1.618033988749895;

/** Governance thresholds */
const THRESHOLDS = {
  /** Below this: ALLOW */
  allow: 0.3,
  /** Below this: QUARANTINE (with monitoring) */
  quarantine: 0.6,
  /** Below this: ESCALATE (needs human/AI review) */
  escalate: 0.85,
  /** Above this: DENY */
  deny: 0.85,
};

/** Fewest actions an error rate is taken over, so one early error is not read as a 100% failure rate. */
const ERROR_RATE_FLOOR = 10;

/** Tier requirements for actions */
const TIER_REQUIREMENTS: Record<string, TongueCode> = {
  navigate: 'KO',
  scroll: 'KO',
  hover: 'KO',
  wait: 'KO',
  screenshot: 'KO',
  go_back: 'KO',
  go_forward: 'KO',
  click: 'AV',
  select: 'AV',
  press: 'AV',
  dialog_dismiss: 'AV',
  refresh: 'AV',
  type: 'RU',
  dialog_accept: 'RU',
  download: 'CA',
  clear_cookies: 'CA',
  set_cookie: 'UM',
  upload: 'UM',
  execute_script: 'DR',
};

/** Domain patterns for risk classification */
const DOMAIN_PATTERNS: [RegExp, DomainRiskCategory][] = [
  [/bank|chase|wellsfargo|citi|bofa|capital.*one/i, 'banking'],
  [/paypal|stripe|venmo|finance|invest|trading|stock/i, 'financial'],
  [/health|medical|doctor|hospital|pharmacy|epic.*care/i, 'healthcare'],
  [/\.gov$|government|irs|ssa\.gov/i, 'government'],
  [/amazon|ebay|walmart|target|shop|store|cart|checkout/i, 'shopping'],
  [/facebook|twitter|instagram|tiktok|linkedin|social/i, 'social_media'],
  [/news|cnn|bbc|nytimes|reuters|wsj/i, 'news'],
  [/google|bing|duckduckgo|search/i, 'search'],
];

// =============================================================================
// ACTION ENCODER (Layers 1-2)
// =============================================================================

/**
 * Encode a browser action into the semantic space using Polyglot encoding.
 *
 * This implements Layers 1-2:
 * - Layer 1: Complex state (amplitude = sensitivity, phase = action type)
 * - Layer 2: Realification to ℝ^{2D}
 */
function encodeActionSemantic(
  action: BrowserAction,
  observation: BrowserObservation
): { complex: { real: number[]; imag: number[] }; realified: number[] } {
  // Map action type to 6D tongue space
  // Each action type activates certain tongues
  const tongueActivation = getTongueActivation(action);

  // Get base sensitivity
  const sensitivity = ACTION_SENSITIVITY[action.type];

  // Compute amplitudes (how much each tongue is activated)
  const amplitudes = TONGUE_CODES.map((tongue) => {
    const baseActivation = tongueActivation[tongue] ?? 0;
    return baseActivation * sensitivity;
  });

  // Compute phases based on action characteristics
  const phases = computeActionPhases(action, observation);

  // Layer 1: Complex state
  const t = [...amplitudes, ...phases];
  const complex = layer1ComplexState(t, 6);

  // Layer 2: Realification
  const realified = layer2Realification(complex);

  return { complex, realified };
}

/**
 * Map action type to tongue activation levels.
 */
function getTongueActivation(action: BrowserAction): Record<TongueCode, number> {
  // Base activations per action type
  const activations: Record<string, Record<TongueCode, number>> = {
    navigate: { KO: 0.8, AV: 0.4, RU: 0.2, CA: 0.3, UM: 0.1, DR: 0.1 },
    click: { KO: 0.6, AV: 0.8, RU: 0.3, CA: 0.2, UM: 0.2, DR: 0.1 },
    type: { KO: 0.4, AV: 0.3, RU: 0.8, CA: 0.2, UM: 0.4, DR: 0.2 },
    scroll: { KO: 0.3, AV: 0.6, RU: 0.1, CA: 0.1, UM: 0.1, DR: 0.0 },
    select: { KO: 0.4, AV: 0.7, RU: 0.5, CA: 0.2, UM: 0.2, DR: 0.1 },
    hover: { KO: 0.2, AV: 0.5, RU: 0.1, CA: 0.1, UM: 0.1, DR: 0.0 },
    press: { KO: 0.5, AV: 0.6, RU: 0.4, CA: 0.2, UM: 0.2, DR: 0.1 },
    screenshot: { KO: 0.3, AV: 0.2, RU: 0.2, CA: 0.1, UM: 0.3, DR: 0.1 },
    wait: { KO: 0.1, AV: 0.2, RU: 0.1, CA: 0.5, UM: 0.1, DR: 0.0 },
    execute_script: { KO: 0.7, AV: 0.5, RU: 0.8, CA: 0.6, UM: 0.8, DR: 0.9 },
    download: { KO: 0.5, AV: 0.3, RU: 0.4, CA: 0.6, UM: 0.5, DR: 0.4 },
    upload: { KO: 0.5, AV: 0.4, RU: 0.5, CA: 0.6, UM: 0.7, DR: 0.5 },
    set_cookie: { KO: 0.4, AV: 0.3, RU: 0.5, CA: 0.4, UM: 0.7, DR: 0.3 },
    clear_cookies: { KO: 0.3, AV: 0.3, RU: 0.4, CA: 0.4, UM: 0.5, DR: 0.3 },
    dialog_accept: { KO: 0.6, AV: 0.5, RU: 0.4, CA: 0.3, UM: 0.4, DR: 0.2 },
    dialog_dismiss: { KO: 0.4, AV: 0.5, RU: 0.3, CA: 0.2, UM: 0.2, DR: 0.1 },
    go_back: { KO: 0.5, AV: 0.4, RU: 0.1, CA: 0.2, UM: 0.1, DR: 0.1 },
    go_forward: { KO: 0.5, AV: 0.4, RU: 0.1, CA: 0.2, UM: 0.1, DR: 0.1 },
    refresh: { KO: 0.4, AV: 0.3, RU: 0.2, CA: 0.3, UM: 0.2, DR: 0.1 },
  };

  return activations[action.type] ?? { KO: 0.5, AV: 0.5, RU: 0.5, CA: 0.5, UM: 0.5, DR: 0.5 };
}

/**
 * Compute phase angles based on action characteristics.
 */
function computeActionPhases(action: BrowserAction, observation: BrowserObservation): number[] {
  const phases: number[] = [];

  // Base phases evenly distributed
  for (let i = 0; i < 6; i++) {
    const base = (i * Math.PI) / 3; // 60° apart

    // Modulate based on context
    let modulation = 0;

    // Action-specific modulation
    if (isNavigateAction(action)) {
      modulation = (action.url.length % 360) * (Math.PI / 180);
    } else if (isTypeAction(action)) {
      modulation = action.sensitive ? Math.PI / 4 : 0;
    } else if (isExecuteScriptAction(action)) {
      modulation = Math.PI / 2; // High phase shift for scripts
    }

    // URL context modulation
    if (observation.page.url) {
      const urlHash = hashString(observation.page.url);
      modulation += (urlHash % 60) * (Math.PI / 180);
    }

    phases.push((base + modulation) % (2 * Math.PI));
  }

  return phases;
}

// =============================================================================
// POSITION ENCODING (Layer 4)
// =============================================================================

/**
 * Encode session state into Poincaré ball position.
 *
 * This represents the agent's "location" in governance space.
 */
function encodeSessionPosition(
  sessionRisk: number,
  actionCount: number,
  errorCount: number,
  domainRisk: number
): number[] {
  // Create 6D position from session state
  const position = [
    sessionRisk, // AXIOM: accumulated risk
    actionCount / 100, // FLOW: normalized action count
    errorCount / 10, // GLYPH: normalized error count
    domainRisk, // ORACLE: current domain risk
    1 - sessionRisk, // CHARM: inverted risk (harmony)
    Math.min(actionCount / 50, 1), // LEDGER: session maturity
  ];

  // Apply Layer 3 weighting
  const weighted = layer3WeightedTransform(position);

  // Apply Layer 4 Poincaré embedding
  return layer4PoincareEmbedding(weighted, 1.0, 0.01);
}

// =============================================================================
// RISK COMPUTATION
// =============================================================================

/**
 * Classify domain from URL.
 */
function classifyDomain(url: string): DomainRiskCategory {
  for (const [pattern, category] of DOMAIN_PATTERNS) {
    if (pattern.test(url)) {
      return category;
    }
  }
  return 'unknown';
}

/**
 * Compute combined risk score using 14-layer pipeline.
 */
function computeRiskScore(
  action: BrowserAction,
  observation: BrowserObservation,
  sessionState: { sessionRisk: number; actionCount: number; errorCount: number }
): {
  score: number;
  factors: GovernanceResult['riskFactors'];
  pipelineOutputs: Record<string, unknown>;
} {
  // Get base action risk
  const actionRisk = ACTION_SENSITIVITY[action.type];

  // Get domain risk
  const domainCategory = classifyDomain(observation.page.url);
  const domainRisk = DOMAIN_RISK[domainCategory];

  // Encode action semantically (L1-L2)
  const { realified } = encodeActionSemantic(action, observation);

  // Encode session position (L3-L4)
  const sessionPosition = encodeSessionPosition(
    sessionState.sessionRisk,
    sessionState.actionCount,
    sessionState.errorCount,
    domainRisk
  );

  // Safe reference (L3-L4): this same session if nothing had gone wrong, that
  // is, no accumulated risk and no errors, on the same domain.
  //
  // Session length is left out of both points. It is already counted once, as
  // temporalRisk below, and counted here it made an ordinary long session read
  // as far from safe. (Before 2026-12-03 the reference was the centre of the
  // ball. A clean new session sits at distance 1.17 from the centre, because
  // its CHARM coordinate is 1 - sessionRisk = 1, and a session with MORE
  // accumulated risk could sit closer to the centre than a clean one.)
  //
  // Errors enter the drift as a RATE, errorCount / max(actionCount, ERROR_RATE_FLOOR), for the same reason
  // as session length: a raw count only grows, so an honest session failing 1 action in 50 was stopped for
  // good at action 255 on an ordinary site and 104 on a bank (measured 2026-12-03). Up to 10 actions the rate
  // equals the old errorCount / 10 coordinate exactly; the * 10 undoes the / 10 in encodeSessionPosition.
  const errorRate = sessionState.errorCount / Math.max(sessionState.actionCount, ERROR_RATE_FLOOR);
  const driftPosition = encodeSessionPosition(
    sessionState.sessionRisk,
    0,
    errorRate * 10,
    domainRisk
  );
  const safeReference = encodeSessionPosition(0, 0, 0, domainRisk);

  // Compute hyperbolic distance from the safe state (L5): the session's drift
  const hyperbolicDist = layer5HyperbolicDistance(driftPosition, safeReference);

  // Apply harmonic scaling (L12): bounded safety score H = 1/(1 + d) in (0, 1],
  // equal to 1 at the safe reference. A distance that is not a valid number
  // gives no safety at all (fail closed).
  const distanceValid = Number.isFinite(hyperbolicDist) && hyperbolicDist >= 0;
  const harmonicFactor = distanceValid ? layer12HarmonicScaling(hyperbolicDist) : 0;

  // Compute temporal risk (based on action frequency)
  const temporalRisk = Math.min(sessionState.actionCount / 100, 1) * 0.3;

  // Compute historical risk (session accumulator)
  const historicalRisk = sessionState.sessionRisk;

  // Combined risk with L12 harmonic amplification
  const baseRisk =
    actionRisk * 0.35 + domainRisk * 0.25 + temporalRisk * 0.2 + historicalRisk * 0.2;

  // Apply harmonic scaling: risk' = risk / H, the same rule as Layer 13
  // (layer13RiskDecision). Risk grows as the session drifts from safe.
  //
  // Fixed 2026-12-03. This line multiplied by H. It was written on 2026-02-03,
  // when Layer 12 returned R^(d²) >= 1. On 2026-02-07 Layer 12 became a bounded
  // safety score in (0, 1], and from then on the multiply LOWERED risk as the
  // session moved away from safe: every score stayed under the ALLOW threshold.
  const amplifiedRisk =
    distanceValid && Number.isFinite(baseRisk) && harmonicFactor > 0
      ? Math.min(Math.max(baseRisk, 0) / harmonicFactor, 1.0)
      : 1.0;

  return {
    score: amplifiedRisk,
    factors: {
      actionRisk,
      domainRisk,
      sessionRisk: sessionState.sessionRisk,
      temporalRisk,
      historicalRisk,
    },
    pipelineOutputs: {
      semanticEncoding: realified,
      sessionPosition,
      driftPosition,
      safeReference,
      hyperbolicDistance: hyperbolicDist,
      harmonicFactor,
      baseRisk,
      amplifiedRisk,
    },
  };
}

// =============================================================================
// DECISION LOGIC
// =============================================================================

/**
 * Make governance decision based on risk score.
 */
function makeDecision(
  riskScore: number,
  action: BrowserAction,
  thresholds: typeof THRESHOLDS = THRESHOLDS
): {
  decision: BrowserDecision;
  confidence: number;
  requiresRoundtable: boolean;
} {
  // Check if action inherently requires Roundtable
  const isHighRiskAction =
    action.type === 'execute_script' || action.type === 'upload' || action.type === 'set_cookie';

  // Determine decision
  let decision: BrowserDecision;
  let confidence: number;

  if (riskScore < thresholds.allow) {
    decision = 'ALLOW';
    confidence = 1 - riskScore / thresholds.allow;
  } else if (riskScore < thresholds.quarantine) {
    decision = 'QUARANTINE';
    confidence = (riskScore - thresholds.allow) / (thresholds.quarantine - thresholds.allow);
  } else if (riskScore < thresholds.escalate) {
    decision = 'ESCALATE';
    confidence =
      (riskScore - thresholds.quarantine) / (thresholds.escalate - thresholds.quarantine);
  } else {
    decision = 'DENY';
    confidence = Math.min((riskScore - thresholds.deny) / (1 - thresholds.deny), 1);
  }

  // High-risk actions require Roundtable for non-ALLOW, non-DENY paths.
  const requiresRoundtable = isHighRiskAction && decision !== 'ALLOW' && decision !== 'DENY';

  return { decision, confidence, requiresRoundtable };
}

/**
 * Generate human-readable explanation.
 */
function generateExplanation(
  action: BrowserAction,
  observation: BrowserObservation,
  riskFactors: GovernanceResult['riskFactors'],
  decision: BrowserDecision
): string {
  const actionDesc = describeAction(action);
  const domain = classifyDomain(observation.page.url);
  const domainDesc = domain === 'unknown' ? 'unknown domain' : `${domain} domain`;

  const factors: string[] = [];

  if (riskFactors.actionRisk >= 0.7) {
    factors.push(`high-risk action type (${riskFactors.actionRisk.toFixed(2)})`);
  }
  if (riskFactors.domainRisk >= 0.7) {
    factors.push(`sensitive ${domainDesc} (${riskFactors.domainRisk.toFixed(2)})`);
  }
  if (riskFactors.sessionRisk >= 0.5) {
    factors.push(`elevated session risk (${riskFactors.sessionRisk.toFixed(2)})`);
  }
  if (riskFactors.temporalRisk >= 0.3) {
    factors.push(`rapid action sequence (${riskFactors.temporalRisk.toFixed(2)})`);
  }

  let explanation = `${decision}: "${actionDesc}" on ${domainDesc}`;

  if (factors.length > 0) {
    explanation += `. Risk factors: ${factors.join(', ')}`;
  }

  return explanation;
}

// =============================================================================
// MAIN EVALUATOR
// =============================================================================

export interface EvaluatorOptions {
  /** Override thresholds */
  thresholds?: Partial<typeof THRESHOLDS>;
  /** Enable debug pipeline outputs */
  debug?: boolean;
}

/**
 * SCBE Browser Action Evaluator.
 *
 * Processes browser actions through the 14-layer governance pipeline.
 */
export class BrowserActionEvaluator {
  private thresholds: typeof THRESHOLDS;
  private debug: boolean;

  constructor(options: EvaluatorOptions = {}) {
    this.thresholds = { ...THRESHOLDS, ...options.thresholds };
    this.debug = options.debug ?? false;
  }

  /**
   * Evaluate a browser action through the SCBE pipeline.
   *
   * @param action - The action to evaluate
   * @param observation - Current browser observation
   * @param sessionState - Current session state
   * @returns Governance result with decision
   */
  evaluate(
    action: BrowserAction,
    observation: BrowserObservation,
    sessionState: {
      sessionRisk: number;
      actionCount: number;
      errorCount: number;
    }
  ): GovernanceResult {
    const decisionId = randomUUID();

    // Compute risk through pipeline
    const {
      score: riskScore,
      factors: riskFactors,
      pipelineOutputs,
    } = computeRiskScore(action, observation, sessionState);

    // Make decision
    const { decision, confidence, requiresRoundtable } = makeDecision(
      riskScore,
      action,
      this.thresholds
    );

    // Get required tier
    const requiredTier = TIER_REQUIREMENTS[action.type] ?? 'RU';

    // Generate explanation
    const explanation = generateExplanation(action, observation, riskFactors, decision);

    // Generate token for allowed/quarantined actions
    let token: string | undefined;
    let expiresAt: number | undefined;

    if (decision === 'ALLOW' || decision === 'QUARANTINE') {
      token = this.generateToken(decisionId, action);
      expiresAt = Date.now() + 5 * 60 * 1000; // 5 minute expiry
    }

    return {
      decision,
      decisionId,
      riskScore,
      confidence,
      riskFactors,
      explanation,
      requiredTier,
      requiresRoundtable,
      token,
      expiresAt,
      pipelineOutputs: this.debug ? pipelineOutputs : undefined,
    };
  }

  /**
   * Batch evaluate multiple actions.
   */
  evaluateBatch(
    actions: BrowserAction[],
    observation: BrowserObservation,
    sessionState: { sessionRisk: number; actionCount: number; errorCount: number }
  ): GovernanceResult[] {
    return actions.map((action) => this.evaluate(action, observation, sessionState));
  }

  /**
   * Build a sidepanel brief with governed candidate next actions.
   *
   * This is a deterministic helper for local browser UIs:
   * - summarizes current page state,
   * - proposes low-risk next actions first,
   * - surfaces caution flags for sensitive contexts.
   */
  buildSidepanelBrief(
    observation: BrowserObservation,
    sessionState: { sessionRisk: number; actionCount: number; errorCount: number },
    options: { maxRecommendations?: number } = {}
  ): SidepanelBrief {
    const maxRecommendations = Math.max(1, options.maxRecommendations ?? 4);
    const domainCategory = classifyDomain(observation.page.url);

    const recommendations: SidepanelActionRecommendation[] = [];
    const candidates = this.buildCandidateActions(observation);
    const evaluated = this.evaluateBatch(candidates, observation, sessionState);

    for (let i = 0; i < candidates.length; i++) {
      const gov = evaluated[i];
      recommendations.push({
        action: candidates[i],
        decision: gov.decision,
        riskScore: gov.riskScore,
        requiresRoundtable: gov.requiresRoundtable,
        reason: gov.explanation,
      });
    }

    recommendations.sort((a, b) => {
      if (a.riskScore !== b.riskScore) {
        return a.riskScore - b.riskScore;
      }
      return a.action.type.localeCompare(b.action.type);
    });

    const cautionFlags = this.buildCautionFlags(observation, domainCategory);
    const pageSummary = this.buildPageSummary(observation, domainCategory, cautionFlags);

    return {
      url: observation.page.url,
      title: observation.page.title,
      domainCategory,
      pageSummary,
      recommendations: recommendations.slice(0, maxRecommendations),
      cautionFlags,
    };
  }

  /**
   * Check if a token is valid.
   */
  validateToken(token: string, decisionId: string, action: BrowserAction): boolean {
    const expected = this.generateToken(decisionId, action);
    return token === expected;
  }

  /**
   * Generate execution token for allowed actions.
   */
  private generateToken(decisionId: string, action: BrowserAction): string {
    const content = `${decisionId}:${action.type}:${JSON.stringify(action)}`;
    return hashString(content).toString(16).padStart(16, '0');
  }

  private buildCandidateActions(observation: BrowserObservation): BrowserAction[] {
    const candidates: BrowserAction[] = [{ type: 'screenshot', fullPage: false }];

    if (observation.page.interactiveElements.length > 8) {
      candidates.push({ type: 'scroll', delta: { x: 0, y: 420 } });
    }

    const keywordElement = observation.page.interactiveElements.find((element) => {
      if (!element.visible || !element.interactive) {
        return false;
      }
      const text = element.textContent.toLowerCase();
      return /next|continue|submit|search|login|sign in/.test(text);
    });

    if (keywordElement) {
      const selector = keywordElement.id
        ? `#${keywordElement.id}`
        : keywordElement.tagName.toLowerCase();
      candidates.push({ type: 'click', selector });
    } else if (observation.page.interactiveElements[0]) {
      const first = observation.page.interactiveElements[0];
      const selector = first.id ? `#${first.id}` : first.tagName.toLowerCase();
      candidates.push({ type: 'click', selector });
    }

    return candidates;
  }

  private buildCautionFlags(
    observation: BrowserObservation,
    domainCategory: DomainRiskCategory
  ): string[] {
    const cautions: string[] = [];
    if (DOMAIN_RISK[domainCategory] >= 0.8) {
      cautions.push(`high_domain_risk:${domainCategory}`);
    }

    const sensitiveForms = observation.page.forms.filter((form) => form.hasSensitiveFields);
    if (sensitiveForms.length > 0) {
      cautions.push('sensitive_form_detected');
    }

    if (observation.page.dialogs.length > 0) {
      cautions.push('modal_dialog_present');
    }
    return cautions;
  }

  private buildPageSummary(
    observation: BrowserObservation,
    domainCategory: DomainRiskCategory,
    cautionFlags: string[]
  ): string {
    const interactiveCount = observation.page.interactiveElements.length;
    const formCount = observation.page.forms.length;
    const cautionSuffix = cautionFlags.length > 0 ? ` Cautions: ${cautionFlags.join(', ')}.` : '';
    return `${observation.page.title} on ${domainCategory} domain with ${interactiveCount} interactive element(s) and ${formCount} form(s).${cautionSuffix}`;
  }
}

// =============================================================================
// UTILITIES
// =============================================================================

/**
 * Simple string hash function.
 */
function hashString(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    const char = str.charCodeAt(i);
    hash = (hash << 5) - hash + char;
    hash = hash & hash; // Convert to 32-bit integer
  }
  return Math.abs(hash);
}

// =============================================================================
// EXPORTS
// =============================================================================

export { computeRiskScore, classifyDomain, encodeActionSemantic, encodeSessionPosition };
