/**
 * SCBE 14-Layer Pipeline - Complete TypeScript Implementation
 * ============================================================
 *
 * Direct mapping to mathematical specifications from proof document.
 * Each function matches the LaTeX specification exactly.
 *
 * Reference: scbe_proofs_complete.tex, scbe_14layer_reference.py
 *
 * @module harmonic/pipeline14
 * @version 3.0.0
 * @since 2026-01-20
 */

// =============================================================================
// LAYER 1: Complex State
// =============================================================================

/**
 * Layer 1: Complex State Construction
 *
 * Input: Time-dependent features t, dimension D
 * Output: c ∈ ℂ^D
 *
 * Constructs complex-valued state from amplitudes and phases.
 * A1: Map to complex space c = amplitudes × exp(i × phases)
 */
export function layer1ComplexState(t: number[], D: number): { real: number[]; imag: number[] } {
  const amplitudes: number[] = [];
  const phases: number[] = [];

  if (t.length >= 2 * D) {
    for (let i = 0; i < D; i++) {
      amplitudes.push(t[i]);
      phases.push(t[D + i]);
    }
  } else {
    // Handle shorter inputs with defaults
    for (let i = 0; i < D; i++) {
      amplitudes.push(i < t.length / 2 ? t[i] : 1.0);
      phases.push(i < t.length / 2 ? t[Math.floor(t.length / 2) + i] : 0.0);
    }
  }

  // c = amplitude * exp(i * phase) = amplitude * (cos(phase) + i*sin(phase))
  const real: number[] = [];
  const imag: number[] = [];

  for (let i = 0; i < D; i++) {
    real.push(amplitudes[i] * Math.cos(phases[i]));
    imag.push(amplitudes[i] * Math.sin(phases[i]));
  }

  return { real, imag };
}

// =============================================================================
// LAYER 2: Realification
// =============================================================================

/**
 * Layer 2: Realification (Complex → Real)
 *
 * Input: c ∈ ℂ^D
 * Output: x ∈ ℝ^{2D}
 *
 * Isometric embedding Φ_1: ℂ^D → ℝ^{2D}
 * A2: x = [Re(c), Im(c)]
 */
export type RealificationOrder = 'BLOCK_REAL_THEN_IMAG' | 'INTERLEAVED_REAL_IMAG';
export const L02_CANONICAL_ORDER: RealificationOrder = 'BLOCK_REAL_THEN_IMAG';

export function convertLayer2Realification(
  values: number[],
  source: RealificationOrder,
  target: RealificationOrder
): number[] {
  if (
    !Array.isArray(values) ||
    values.length === 0 ||
    values.length % 2 !== 0 ||
    !values.every(Number.isFinite)
  ) {
    throw new Error('L02 vector must be finite, non-empty, and even-length');
  }
  if (source === target) return values.slice();
  const width = values.length / 2;
  if (source === 'BLOCK_REAL_THEN_IMAG') {
    return values.slice(0, width).flatMap((real, index) => [real, values[width + index]]);
  }
  return [
    ...values.filter((_, index) => index % 2 === 0),
    ...values.filter((_, index) => index % 2 === 1),
  ];
}

export function layer2Realification(
  complex: { real: number[]; imag: number[] },
  order: RealificationOrder = L02_CANONICAL_ORDER
): number[] {
  if (complex.real.length !== complex.imag.length || complex.real.length === 0) {
    throw new Error('L02 real and imaginary coordinates must have equal non-zero width');
  }
  return convertLayer2Realification(
    [...complex.real, ...complex.imag],
    'BLOCK_REAL_THEN_IMAG',
    order
  );
}

// =============================================================================
// LAYER 3: Weighted Transform
// =============================================================================

/**
 * Layer 3: SPD Weighted Transform
 *
 * Input: x ∈ ℝ^n, G SPD matrix (optional)
 * Output: x_G = G^{1/2} · x
 *
 * A3: Applies symmetric positive-definite weighting using golden ratio.
 */
function symmetricMatrixSquareRoot(G: number[][], n: number): number[][] {
  if (!Array.isArray(G) || G.length !== n || n === 0) {
    throw new Error('G must be a non-empty square matrix matching x');
  }
  if (
    G.some(
      (row) =>
        !Array.isArray(row) || row.length !== n || row.some((value) => !Number.isFinite(value))
    )
  ) {
    throw new Error('G must be square and finite');
  }

  const scale = Math.max(...G.flat().map((value) => Math.abs(value)));
  const tolerance = 1e-12 * Math.max(scale, Number.MIN_VALUE);
  const A = G.map((row) => row.slice());
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (Math.abs(A[i][j] - A[j][i]) > tolerance) {
        throw new Error('G must be symmetric positive-definite');
      }
      const symmetric = 0.5 * (A[i][j] + A[j][i]);
      A[i][j] = symmetric;
      A[j][i] = symmetric;
    }
  }

  const eigenvectors: number[][] = Array.from({ length: n }, (_, i) =>
    Array.from({ length: n }, (_, j) => (i === j ? 1 : 0))
  );
  let converged = n === 1;
  const maxIterations = Math.max(32, 100 * n * n);
  for (let iteration = 0; iteration < maxIterations && !converged; iteration++) {
    let p = 0;
    let q = 1;
    let largest = 0;
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const magnitude = Math.abs(A[i][j]);
        if (magnitude > largest) {
          largest = magnitude;
          p = i;
          q = j;
        }
      }
    }
    if (largest <= tolerance) {
      converged = true;
      break;
    }

    const app = A[p][p];
    const aqq = A[q][q];
    const apq = A[p][q];
    const angle = 0.5 * Math.atan2(2 * apq, aqq - app);
    const c = Math.cos(angle);
    const s = Math.sin(angle);

    for (let i = 0; i < n; i++) {
      if (i === p || i === q) continue;
      const aip = A[i][p];
      const aiq = A[i][q];
      A[i][p] = A[p][i] = c * aip - s * aiq;
      A[i][q] = A[q][i] = s * aip + c * aiq;
    }
    A[p][p] = c * c * app - 2 * s * c * apq + s * s * aqq;
    A[q][q] = s * s * app + 2 * s * c * apq + c * c * aqq;
    A[p][q] = A[q][p] = 0;

    for (let i = 0; i < n; i++) {
      const vip = eigenvectors[i][p];
      const viq = eigenvectors[i][q];
      eigenvectors[i][p] = c * vip - s * viq;
      eigenvectors[i][q] = s * vip + c * viq;
    }
  }
  if (!converged) throw new Error('G eigendecomposition did not converge');

  const eigenvalues = A.map((row, index) => row[index]);
  if (eigenvalues.some((value) => !Number.isFinite(value) || value <= tolerance)) {
    throw new Error('G must be symmetric positive-definite');
  }
  const squareRoot = Array.from({ length: n }, () => new Array(n).fill(0));
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      for (let k = 0; k < n; k++) {
        squareRoot[i][j] += eigenvectors[i][k] * Math.sqrt(eigenvalues[k]) * eigenvectors[j][k];
      }
    }
  }
  return squareRoot;
}

export function layer3WeightedTransform(x: number[], G?: number[][]): number[] {
  const n = x.length;
  const D = Math.floor(n / 2);
  const PHI = 1.618033988749895;

  if (!G) {
    // Default: Golden ratio weighting
    const weights: number[] = [];
    let sumWeights = 0;

    for (let k = 0; k < D; k++) {
      const w = Math.pow(PHI, k);
      weights.push(w);
      sumWeights += w;
    }

    // Normalize weights
    for (let k = 0; k < D; k++) {
      weights[k] /= sumWeights;
    }

    // Apply sqrt(weights) as diagonal transform
    const result: number[] = [];
    for (let i = 0; i < n; i++) {
      const weightIdx = i % D;
      result.push(x[i] * Math.sqrt(weights[weightIdx]));
    }
    return result;
  }

  // A supplied metric uses its true symmetric matrix square root.
  // This preserves ||G^(1/2)x||^2 = x^T G x for every validated SPD G.
  const squareRoot = symmetricMatrixSquareRoot(G, n);
  return squareRoot.map((row) => row.reduce((sum, value, j) => sum + value * x[j], 0));
}

// =============================================================================
// LAYER 4: Poincaré Embedding
// =============================================================================

/**
 * Layer 4: Poincaré Ball Embedding with Clamping
 *
 * Input: x_G ∈ ℝ^n
 * Output: u ∈ 𝔹^n (Poincaré ball)
 *
 * A4: Ψ_α(x) = tanh(α||x||) · x/||x|| with clamping to 𝔹^n_{1-ε}
 */
export function layer4PoincareEmbedding(
  xG: number[],
  alpha: number = 1.0,
  epsBall: number = 0.01
): number[] {
  const norm = Math.sqrt(xG.reduce((sum, val) => sum + val * val, 0));

  if (norm < 1e-12) {
    return new Array(xG.length).fill(0);
  }

  // Poincaré embedding: u = tanh(α||x||) · x/||x||
  const scaledNorm = Math.tanh(alpha * norm);
  const u = xG.map((val) => (scaledNorm * val) / norm);

  // A4: Clamping Π_ε: ensure ||u|| ≤ 1-ε
  const uNorm = Math.sqrt(u.reduce((sum, val) => sum + val * val, 0));
  const maxNorm = 1.0 - epsBall;

  if (uNorm > maxNorm) {
    return u.map((val) => (maxNorm * val) / uNorm);
  }

  return u;
}

// =============================================================================
// LAYER 5: Hyperbolic Distance
// =============================================================================

/**
 * Layer 5: Poincaré Ball Metric
 *
 * Input: u, v ∈ 𝔹^n
 * Output: d_ℍ(u, v) ∈ ℝ₊
 *
 * A5: d_ℍ(u,v) = arcosh(1 + 2||u-v||²/[(1-||u||²)(1-||v||²)])
 */
export function layer5HyperbolicDistance(u: number[], v: number[], eps: number = 1e-5): number {
  let diffNormSq = 0;
  let uNormSq = 0;
  let vNormSq = 0;

  for (let i = 0; i < u.length; i++) {
    const diff = u[i] - v[i];
    diffNormSq += diff * diff;
    uNormSq += u[i] * u[i];
    vNormSq += v[i] * v[i];
  }

  const uFactor = 1.0 - uNormSq;
  const vFactor = 1.0 - vNormSq;

  // Denominator bounded below by eps² due to clamping
  const denom = Math.max(uFactor * vFactor, eps * eps);
  const arg = 1.0 + (2.0 * diffNormSq) / denom;

  return Math.acosh(Math.max(arg, 1.0));
}

// =============================================================================
// LAYER 6: Breathing Transform
// =============================================================================

/**
 * Layer 6: Breathing Map (Diffeomorphism, NOT Isometry)
 *
 * Input: u ∈ 𝔹^n, breathing factor b ∈ [b_min, b_max]
 * Output: u_breathed ∈ 𝔹^n
 *
 * A6: T_breath(u) with radial rescaling (changes distances!)
 */
export function layer6BreathingTransform(
  u: number[],
  b: number,
  bMin: number = 0.5,
  bMax: number = 2.0
): number[] {
  // Clamp breathing factor
  b = Math.max(bMin, Math.min(bMax, b));

  const norm = Math.sqrt(u.reduce((sum, val) => sum + val * val, 0));

  if (norm < 1e-12) {
    return new Array(u.length).fill(0);
  }

  // Breathing: r ↦ tanh(b · arctanh(r))
  const clampedNorm = Math.min(norm, 0.9999);
  const artanhNorm = Math.atanh(clampedNorm);
  const newNorm = Math.tanh(b * artanhNorm);

  return u.map((val) => (newNorm * val) / norm);
}

/**
 * Layer 6 breathing schedule: the breathing factor at time t.
 *
 * b(t) = bMin + (bMax - bMin) · (1 + sin(ω·t)) / 2, always in [bMin, bMax].
 * Same schedule and defaults as breathing_factor in the Python pipeline
 * (bMin 0.5, bMax 2.0, one cycle per 60 time units).
 */
export function breathingFactorAt(
  t: number,
  bMax: number = 2.0,
  omega: number = (2 * Math.PI) / 60,
  bMin: number = 0.5
): number {
  if (![t, bMin, bMax, omega].every((value) => Number.isFinite(value))) {
    throw new RangeError('L06 breathing parameters must be finite');
  }
  if (bMin <= 0 || bMax < bMin) {
    throw new RangeError('L06 breathing bounds must satisfy 0 < bMin <= bMax');
  }
  return bMin + ((bMax - bMin) * (1 + Math.sin(omega * t))) / 2;
}

// =============================================================================
// MÖBIUS TRANSFORMATIONS (Gyrovector Operations)
// =============================================================================

/**
 * Möbius (gyrovector) addition in the Poincaré ball model.
 * True hyperbolic isometry: d(a ⊕ u, a ⊕ w) = d(u, w)
 *
 * Standard formula (Ungar), the same one as mobius_add in
 * src/scbe_14layer_reference.py and mobiusAdd in src/harmonic/hyperbolic.ts:
 *
 *   u ⊕ v = [(1 + 2<u,v> + ‖v‖²)u + (1 - ‖u‖²)v] / [1 + 2<u,v> + ‖u‖²‖v‖²]
 *
 * Fixed 2026-12-03. The earlier body put Lorentz factors γ_u into these
 * coefficients. That is not Möbius addition and it did not preserve distance:
 * measured relative error 4.8% at ‖shift‖ = 0.17, 13% at 0.3, 655% at 0.5.
 * The name, the signature and the stated semantics are unchanged.
 */
export function mobiusAdd(u: number[], v: number[], eps: number = 1e-10): number[] {
  const u2 = u.reduce((sum, val) => sum + val * val, 0);
  const v2 = v.reduce((sum, val) => sum + val * val, 0);
  const uv = u.reduce((sum, val, i) => sum + val * v[i], 0);

  // Coefficients
  const coeffU = 1.0 + 2.0 * uv + v2;
  const coeffV = 1.0 - u2;

  let denom = 1.0 + 2.0 * uv + u2 * v2;
  denom = Math.max(denom, eps);

  const result = u.map((uVal, i) => (coeffU * uVal + coeffV * v[i]) / denom);

  // Numerical safety: clamp if floating-point pushed it to boundary
  const resultNorm = Math.sqrt(result.reduce((sum, val) => sum + val * val, 0));
  if (resultNorm >= 1.0 - 1e-8) {
    const scale = 0.99999999 / resultNorm;
    return result.map((val) => val * scale);
  }

  return result;
}

/**
 * Apply orthogonal rotation Q in the Poincaré ball.
 */
export function mobiusRotate(u: number[], Q: number[][]): number[] {
  const n = u.length;
  const result: number[] = new Array(n).fill(0);

  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      result[i] += Q[i][j] * u[j];
    }
  }

  // Safety clamp
  const norm = Math.sqrt(result.reduce((sum, val) => sum + val * val, 0));
  if (norm >= 1.0 - 1e-8) {
    const scale = 0.99999999 / norm;
    return result.map((val) => val * scale);
  }

  return result;
}

// =============================================================================
// LAYER 7: Phase Transform
// =============================================================================

/**
 * Layer 7: Phase Transform (True Isometry)
 *
 * Input: u ∈ 𝔹^n, shift a ∈ 𝔹^n, rotation Q ∈ O(n)
 * Output: ũ = t_a ∘ R_Q(u) using Möbius operations
 *
 * A7: Uses correct Möbius addition (gyrovector) for distance preservation.
 */
export type PhaseCompositionOrder = 'ROTATE_THEN_TRANSLATE' | 'TRANSLATE_THEN_ROTATE';
export const L07_CANONICAL_ORDER: PhaseCompositionOrder = 'ROTATE_THEN_TRANSLATE';

export function adaptLayer7Shift(
  shift: number[],
  Q: number[][],
  source: PhaseCompositionOrder,
  target: PhaseCompositionOrder
): number[] {
  const n = shift.length;
  if (n === 0 || Q.length !== n || Q.some((row) => row.length !== n)) {
    throw new Error('L07 shift and rotation dimensions differ');
  }
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      let dot = 0;
      for (let k = 0; k < n; k++) dot += Q[k][i] * Q[k][j];
      if (Math.abs(dot - (i === j ? 1 : 0)) > 1e-9)
        throw new Error('L07 rotation must be orthogonal');
    }
  }
  if (source === target) return shift.slice();
  if (source === 'TRANSLATE_THEN_ROTATE') {
    return Q.map((row) => row.reduce((sum, value, index) => sum + value * shift[index], 0));
  }
  return Q.map((_, column) => Q.reduce((sum, row, index) => sum + row[column] * shift[index], 0));
}

export function layer7PhaseTransform(
  u: number[],
  a: number[],
  Q: number[][],
  compositionOrder: PhaseCompositionOrder = L07_CANONICAL_ORDER
): number[] {
  const canonicalShift =
    compositionOrder === L07_CANONICAL_ORDER
      ? a
      : adaptLayer7Shift(a, Q, compositionOrder, L07_CANONICAL_ORDER);
  // Step 1: Apply rotation Q (rotation about origin preserves distance)
  const uRotated = mobiusRotate(u, Q);

  // Step 2: Translate by a using Möbius addition
  return mobiusAdd(canonicalShift, uRotated);
}

// =============================================================================
// LAYER 8: Realm Distance
// =============================================================================

/**
 * Layer 8: Minimum Distance to Realm Centers
 *
 * Input: u ∈ 𝔹^n, realm centers {μ_k} ⊂ 𝔹^n_{1-ε}
 * Output: d* = min_k d_ℍ(u, μ_k)
 *
 * A8: Computes proximity to known safe regions.
 */
export function layer8RealmDistance(
  u: number[],
  realms: number[][],
  eps: number = 1e-5
): { dStar: number; distances: number[] } {
  const distances = realms.map((mu) => layer5HyperbolicDistance(u, mu, eps));
  const dStar = Math.min(...distances);
  return { dStar, distances };
}

// =============================================================================
// LAYER 9: Spectral Coherence
// =============================================================================

/**
 * Layer 9: Spectral Coherence via FFT
 *
 * Input: Time-domain signal
 * Output: S_spec ∈ [0,1]
 *
 * A9: Power at |frequency| < cutoff / total power (cycles/sample).
 * Default cutoff 0.25 is half Nyquist. Count both conjugate bins.
 * Missing input returns 0.5; supplied silence returns 0.0. eps is applied
 * after amplitude normalization, in normalized power units.
 */
export function layer9SpectralCoherence(
  signal: number[] | null,
  eps: number = 1e-5,
  lowFrequencyCutoff: number = 0.25
): number {
  if (!Number.isFinite(eps) || eps < 0) {
    throw new Error('eps must be finite and nonnegative');
  }
  if (!Number.isFinite(lowFrequencyCutoff) || lowFrequencyCutoff <= 0 || lowFrequencyCutoff > 0.5) {
    throw new Error('lowFrequencyCutoff must be in (0, 0.5]');
  }
  if (!signal || signal.length === 0) {
    return 0.5;
  }

  if (!signal.every(Number.isFinite)) {
    throw new Error('signal must contain finite numbers');
  }
  const amplitude = signal.reduce((largest, value) => Math.max(largest, Math.abs(value)), 0);
  if (amplitude === 0) return 0;
  const normalized = signal.map((value) => value / amplitude);
  // Simple DFT power spectrum (no external FFT library needed).
  const N = signal.length;
  let lowEnergy = 0;
  let totalEnergy = 0;

  for (let k = 0; k < N; k++) {
    let realSum = 0;
    let imagSum = 0;
    for (let n = 0; n < N; n++) {
      const angle = (-2 * Math.PI * k * n) / N;
      realSum += normalized[n] * Math.cos(angle);
      imagSum += normalized[n] * Math.sin(angle);
    }
    const power = realSum * realSum + imagSum * imagSum;
    totalEnergy += power;
    if (Math.min(k, N - k) / N < lowFrequencyCutoff) lowEnergy += power;
  }

  const sSpec = lowEnergy / (totalEnergy + eps);

  return Math.max(0, Math.min(1, sSpec));
}

export type ObservationStatus = 'OBSERVED' | 'MISSING' | 'SILENT' | 'TOO_SHORT';
export interface SpectralObservation {
  status: ObservationStatus;
  score: number | null;
  decisionValue: number;
  sampleRateHz: number;
  cutoffHz: number;
}

export function layer9SpectralObservation(
  signal: number[] | null,
  eps: number = 1e-5,
  sampleRateHz: number = 1.0,
  lowFrequencyCutoff: number = 0.25
): SpectralObservation {
  const cutoffHz = sampleRateHz * lowFrequencyCutoff;
  if (
    !Number.isFinite(sampleRateHz) ||
    sampleRateHz <= 0 ||
    !(cutoffHz > 0 && cutoffHz < sampleRateHz / 2)
  ) {
    throw new Error('L09 requires positive sample rate and a cutoff below Nyquist');
  }
  if (!signal || signal.length === 0) {
    return { status: 'MISSING', score: null, decisionValue: 0.5, sampleRateHz, cutoffHz };
  }
  if (!signal.every(Number.isFinite)) throw new Error('L09 signal must be finite');
  if (signal.every((value) => value === 0)) {
    return { status: 'SILENT', score: 0, decisionValue: 0, sampleRateHz, cutoffHz };
  }
  if (signal.length < 4) {
    return { status: 'TOO_SHORT', score: null, decisionValue: 0.5, sampleRateHz, cutoffHz };
  }
  const score = layer9SpectralCoherence(signal, eps, lowFrequencyCutoff);
  return { status: 'OBSERVED', score, decisionValue: score, sampleRateHz, cutoffHz };
}

// =============================================================================
// LAYER 10: Spin Coherence
// =============================================================================

/**
 * Layer 10: Spin Coherence
 *
 * Input: Phase array (or complex phasors as {real, imag})
 * Output: C_spin ∈ [0,1]
 *
 * A10: Mean resultant length of unit phasors.
 */
export function layer10SpinCoherence(phases: number[]): number {
  if (phases.length === 0) {
    return 0.5;
  }

  // Convert phases to unit phasors and compute mean
  let realSum = 0;
  let imagSum = 0;

  for (const phase of phases) {
    realSum += Math.cos(phase);
    imagSum += Math.sin(phase);
  }

  realSum /= phases.length;
  imagSum /= phases.length;

  // Mean phasor magnitude
  const cSpin = Math.sqrt(realSum * realSum + imagSum * imagSum);
  return Math.max(0, Math.min(1, cSpin));
}

// =============================================================================
// LAYER 11: Triadic Temporal Aggregation
// =============================================================================

/**
 * Layer 11: Triadic Temporal Distance
 *
 * Input: Recent (d1), mid-term (d2), global (dG) distances
 * Output: d_tri ∈ [0,1]
 *
 * A11: d_tri = √(λ₁d₁² + λ₂d₂² + λ₃d_G²) / d_scale
 */
export function layer11TriadicTemporal(
  d1: number,
  d2: number,
  dG: number,
  lambda1: number = 0.33,
  lambda2: number = 0.34,
  lambda3: number = 0.33,
  dScale: number = 1.0
): number {
  // Verify weights sum to 1
  const sum = lambda1 + lambda2 + lambda3;
  if (Math.abs(sum - 1.0) > 1e-6) {
    throw new Error(`Lambdas must sum to 1, got ${sum}`);
  }

  const dTri = Math.sqrt(lambda1 * d1 * d1 + lambda2 * d2 * d2 + lambda3 * dG * dG);

  // Normalize to [0,1]
  return Math.min(1.0, dTri / dScale);
}

// =============================================================================
// LAYER 12: Harmonic Scaling
// =============================================================================

/**
 * Layer 12: Harmonic Scaling (Bounded)
 *
 * Input: Distance d_H, phase deviation
 * Output: score = 1 / (1 + d_H + 2 * phaseDeviation)
 *
 * A12: Bounded risk scoring. Returns safety score in (0, 1].
 * Replaces R^(d²) which caused numerical collapse on subtle attacks.
 *
 * Zero is a valid distance. A missing or invalid number is not zero: a
 * distance or phase deviation that is NaN, infinite or negative is refused,
 * the same as layer_12_harmonic_scaling in the Python pipeline. (Before
 * 2026-12-03 this returned NaN for NaN and -0.25 for d = -5.)
 */
export function layer12HarmonicScaling(d: number, phaseDeviation: number = 0): number {
  if (
    typeof d !== 'number' ||
    typeof phaseDeviation !== 'number' ||
    !Number.isFinite(d) ||
    !Number.isFinite(phaseDeviation) ||
    d < 0 ||
    phaseDeviation < 0
  ) {
    throw new RangeError('L12 distance and phase deviation must be finite and nonnegative');
  }
  return 1 / (1 + d + 2 * phaseDeviation);
}

// =============================================================================
// LAYER 13: Risk Decision
// =============================================================================

export type Decision = 'ALLOW' | 'QUARANTINE' | 'DENY';

/** The four canonical Layer 13 tiers (docs/LAYER_INDEX.md, src/index.ts). */
export type CanonicalDecision = 'ALLOW' | 'QUARANTINE' | 'ESCALATE' | 'DENY';

export const CANONICAL_DECISIONS: readonly CanonicalDecision[] = [
  'ALLOW',
  'QUARANTINE',
  'ESCALATE',
  'DENY',
];

/**
 * Every label a 14-layer pipeline emits, mapped to its canonical tier.
 *
 *   TypeScript pipeline:  ALLOW, QUARANTINE, DENY
 *   Python full pipeline: ALLOW, REVIEW, DENY, SNAP
 *   Browser gate:         ALLOW, QUARANTINE, ESCALATE, DENY
 *
 * Native labels are not renamed. REVIEW is the QUARANTINE tier. SNAP is the
 * DENY tier answered with noise; it stays a distinct native label and is
 * reported by decisionIsFailToNoise. The same table is DECISION_CANONICAL_TIER
 * in src/symphonic_cipher/scbe_aethermoore/layer_contracts.py;
 * tests/cross-language/fixtures/decision_labels.json holds both to one copy.
 */
export const DECISION_CANONICAL_TIER: Readonly<Record<string, CanonicalDecision>> = {
  ALLOW: 'ALLOW',
  QUARANTINE: 'QUARANTINE',
  REVIEW: 'QUARANTINE',
  ESCALATE: 'ESCALATE',
  DENY: 'DENY',
  SNAP: 'DENY',
};

/**
 * The canonical tier for a native Layer 13 label. A label that is not in the
 * table is not guessed at: it maps to DENY (fail closed).
 */
export function canonicalDecision(label: unknown): CanonicalDecision {
  if (typeof label !== 'string') return 'DENY';
  const key = label.trim().toUpperCase();
  return Object.prototype.hasOwnProperty.call(DECISION_CANONICAL_TIER, key)
    ? DECISION_CANONICAL_TIER[key]
    : 'DENY';
}

/** True for the native label whose response is noise, not a reason (SNAP). */
export function decisionIsFailToNoise(label: unknown): boolean {
  return typeof label === 'string' && label.trim().toUpperCase() === 'SNAP';
}

/**
 * Layer 13: Three-Way Risk Decision
 *
 * Input: Base risk, harmonic score H ∈ (0, 1]
 * Output: Decision ∈ {ALLOW, QUARANTINE, DENY}
 *
 * A13: Risk' = Risk_base / H (amplified by inverse of safety score).
 * H close to 1 = safe (minimal amplification), H close to 0 = dangerous.
 */
export function layer13RiskDecision(
  riskBase: number,
  H: number,
  theta1: number = 0.33,
  theta2: number = 0.67
): { decision: Decision; riskPrime: number } {
  const riskPrime = riskBase / Math.max(H, 1e-10);

  let decision: Decision;
  if (riskPrime < theta1) {
    decision = 'ALLOW';
  } else if (riskPrime < theta2) {
    decision = 'QUARANTINE';
  } else {
    decision = 'DENY';
  }

  return { decision, riskPrime };
}

// =============================================================================
// LAYER 14: Audio Axis
// =============================================================================

export type TelemetryEnvelope =
  | { kind: 'L14A_AUDIO_COHERENCE_INPUT'; scalar: number; samples: null; executionOrder: 'PRE_L13' }
  | {
      kind: 'L14B_VERDICT_SONIFICATION_OUTPUT';
      scalar: null;
      samples: number[];
      executionOrder: 'POST_L13';
    };

export function audioCoherenceTelemetry(score: number): TelemetryEnvelope {
  if (!Number.isFinite(score) || score < 0 || score > 1)
    throw new Error('L14A requires a bounded scalar');
  return {
    kind: 'L14A_AUDIO_COHERENCE_INPUT',
    scalar: score,
    samples: null,
    executionOrder: 'PRE_L13',
  };
}

export function verdictSonificationTelemetry(samples: number[]): TelemetryEnvelope {
  if (
    !samples.length ||
    !samples.every((value) => Number.isFinite(value) && Math.abs(value) <= 1 + 1e-12)
  ) {
    throw new Error('L14B requires a finite, non-empty, unit-amplitude waveform');
  }
  return {
    kind: 'L14B_VERDICT_SONIFICATION_OUTPUT',
    scalar: null,
    samples: samples.slice(),
    executionOrder: 'POST_L13',
  };
}

/**
 * Layer 14: Audio Telemetry Coherence
 *
 * Input: Audio frame (time-domain waveform)
 * Output: S_audio ∈ [0,1]
 *
 * A14: Instantaneous phase stability via Hilbert transform approximation.
 */
export function layer14AudioAxis(audio: number[] | null, eps: number = 1e-5): number {
  if (!audio || audio.length === 0) {
    return 0.5;
  }

  // Simplified Hilbert transform approximation using DFT
  const N = audio.length;
  const phases: number[] = [];

  // Compute analytic signal phase approximation
  for (let i = 1; i < N; i++) {
    // Simple phase difference approximation
    const phaseDiff = Math.atan2(audio[i] - audio[i - 1], 1);
    phases.push(phaseDiff);
  }

  if (phases.length === 0) {
    return 0.5;
  }

  // Phase derivative stability
  let sumDiff = 0;
  let sumDiffSq = 0;
  for (const p of phases) {
    sumDiff += p;
    sumDiffSq += p * p;
  }

  const mean = sumDiff / phases.length;
  const variance = sumDiffSq / phases.length - mean * mean;
  const stdDev = Math.sqrt(Math.max(0, variance));

  const stability = 1.0 / (1.0 + stdDev + eps);
  return Math.max(0, Math.min(1, stability));
}

// =============================================================================
// FULL 14-LAYER PIPELINE
// =============================================================================

export interface Pipeline14Config {
  D?: number;
  alpha?: number;
  epsBall?: number;
  breathingFactor?: number;
  R?: number;
  theta1?: number;
  theta2?: number;
  // Risk weights (must sum to 1)
  wD?: number; // Distance weight
  wC?: number; // Coherence weight
  wS?: number; // Spin weight
  wTau?: number; // Temporal weight
  wA?: number; // Audio weight
  // Historical data for Layer 11
  dMidTerm?: number;
  dLongTerm?: number;
  // Layer 7 phase transform (added 2026-12-03; before this the pipeline always
  // used a zero shift and the identity rotation, so Layer 7 could not be reached).
  // phaseShift: a point inside the unit ball, length 2*D. Default: zero.
  // rotation: an orthogonal 2*D x 2*D matrix. Default: identity.
  phaseShift?: number[];
  rotation?: number[][];
  // Layer 6 breathing from time (added 2026-12-03). When breathingFactor is not
  // given and time is, the factor is breathingFactorAt(time). With neither, the
  // factor is 1 and Layer 6 changes nothing.
  time?: number;
  // How Layer 13 reads distance while Layer 6 breathing is active (added 2026-12-03).
  //   'breathing_only'  (primary and default, the rule the specification
  //                     states): only the realm distance measured after the
  //                     Layer 6 / Layer 7 map. A factor above 1 is stricter and
  //                     a factor below 1 is looser.
  //   'invariant_floor' (labelled alternative): the realm distance measured
  //                     before breathing is a floor under it. Breathing can
  //                     raise the bar; it cannot lower it. With this rule a
  //                     factor below 1 no longer loosens anything.
  // At breathing factor 1 the two rules give the same numbers. Every result
  // carries what the alternative would have decided (gate.alternatives).
  l5GateMode?: L5GateMode;
  // Which phase deviation Layer 12 reads in H = 1 / (1 + d + 2 * pd) (added 2026-12-03).
  //   'outward'  (default, direction-aware): max(0, norm after L6 - norm before).
  //              Expansion adds risk; contraction adds none, so a factor below
  //              1 relaxes, as the specification states.
  //   'absolute' (the Python pipeline's original form): |norm after - norm
  //              before|. It adds risk when breathing moves points in or out.
  //   'none'     (this kernel's original rule): Layer 12 reads distance only.
  // At breathing factor 1 all three are 0.
  pdMode?: PdMode;
}

export type L5GateMode = 'breathing_only' | 'invariant_floor';
export type PdMode = 'outward' | 'absolute' | 'none';

/** A labelled decision from a rule that did not have to fire. */
export interface GateAlternative {
  rule: 'invariant_floor';
  /** True when this rule produced the returned decision. */
  fired: boolean;
  distance: number;
  decision: Decision;
  riskPrime: number;
}

export interface Pipeline14Result {
  decision: Decision;
  /** The canonical tier for `decision` (see DECISION_CANONICAL_TIER). */
  canonicalDecision: CanonicalDecision;
  riskPrime: number;
  /** Which rules fired, what the primary rule says, and what each alternative says. */
  gate: {
    mode: L5GateMode;
    pdMode: PdMode;
    /** The realm distance Layers 11 to 13 used. */
    distance: number;
    /** The primary rule: realm distance after Layer 6 / Layer 7, with this call's pdMode. */
    decisionPrimary: Decision;
    riskPrimePrimary: number;
    /** Labelled alternatives, computed on every call whether or not they fired. */
    alternatives: GateAlternative[];
  };
  layers: {
    l1_complex: { real: number[]; imag: number[] };
    l2_real: number[];
    l2_coordinateOrder: RealificationOrder;
    l3_weighted: number[];
    l4_poincare: number[];
    l5_distance: number;
    /** Layer 5 distance to the nearest realm centre, before breathing (the invariant). */
    l5_realmDistance: number;
    l6_breathed: number[];
    /** The breathing factor Layer 6 applied (after clamping to [0.5, 2]). */
    l6_breathingFactor: number;
    /** The phase deviation Layer 12 read (see pdMode). */
    l6_phaseDeviation: number;
    /** ‖u after L6‖ − ‖u before L6‖, signed: negative when breathing contracts. */
    l6_normChange: number;
    l7_transformed: number[];
    l7_compositionOrder: PhaseCompositionOrder;
    l8_realmDist: number;
    l9_spectral: number;
    l9_observation: SpectralObservation;
    l10_spin: number;
    l11_triadic: number;
    /** False: no history was given, so Layer 11 could only repeat the current distance. */
    l11_historySupplied: boolean;
    l12_harmonic: number;
    l13_decision: Decision;
    l14_audio: number;
    l14_telemetry: TelemetryEnvelope;
  };
  riskComponents: {
    riskBase: number;
    H: number;
  };
}

/**
 * Execute full 14-layer SCBE pipeline.
 *
 * @param t - Input features (time-dependent context)
 * @param config - Pipeline configuration
 * @returns Comprehensive metrics dictionary
 */
export function scbe14LayerPipeline(t: number[], config: Pipeline14Config = {}): Pipeline14Result {
  const {
    D = 6,
    alpha = 1.0,
    epsBall = 0.01,
    R = Math.E,
    theta1 = 0.33,
    theta2 = 0.67,
    wD = 0.2,
    wC = 0.2,
    wS = 0.2,
    wTau = 0.2,
    wA = 0.2,
    dMidTerm,
    dLongTerm,
    l5GateMode = 'breathing_only',
    pdMode = 'outward',
  } = config;
  if (l5GateMode !== 'invariant_floor' && l5GateMode !== 'breathing_only') {
    throw new RangeError("l5GateMode must be 'breathing_only' or 'invariant_floor'");
  }
  if (pdMode !== 'outward' && pdMode !== 'absolute' && pdMode !== 'none') {
    throw new RangeError("pdMode must be 'outward', 'absolute' or 'none'");
  }

  // Layer 6 breathing factor: given, else from time, else 1 (no breathing).
  const requestedBreathing =
    config.breathingFactor ?? (config.time !== undefined ? breathingFactorAt(config.time) : 1.0);
  if (!Number.isFinite(requestedBreathing)) {
    throw new RangeError('L06 breathingFactor must be finite');
  }
  // The factor layer6BreathingTransform applies after its own clamp.
  const breathingFactor = Math.max(0.5, Math.min(2.0, requestedBreathing));

  const n = 2 * D;

  // Initialize default realms
  const scaling = 0.8 / Math.sqrt(n);
  const realms: number[][] = [
    new Array(n).fill(0),
    new Array(n).fill(scaling * 0.2),
    new Array(n).fill(scaling * 0.3),
    new Array(n).fill(scaling * 0.1),
  ];

  // Phase shift and rotation: caller-supplied, else zero shift and identity
  const phaseShift = config.phaseShift ?? new Array(n).fill(0);
  let rotation: number[][];
  if (config.rotation) {
    rotation = config.rotation;
  } else {
    rotation = [];
    for (let i = 0; i < n; i++) {
      rotation.push(new Array(n).fill(0));
      rotation[i][i] = 1; // Identity matrix
    }
  }
  const shiftNormSq = phaseShift.reduce((sum, val) => sum + val * val, 0);
  if (
    phaseShift.length !== n ||
    !phaseShift.every((val) => Number.isFinite(val)) ||
    !(shiftNormSq < 1)
  ) {
    throw new RangeError('L07 phaseShift must be a finite point inside the unit ball, length 2*D');
  }
  if (
    rotation.length !== n ||
    !rotation.every(
      (row) => Array.isArray(row) && row.length === n && row.every((val) => Number.isFinite(val))
    )
  ) {
    throw new RangeError('L07 rotation must be a finite 2*D x 2*D matrix');
  }

  // === LAYER 1: Complex State ===
  const l1_complex = layer1ComplexState(t, D);

  // === LAYER 2: Realification ===
  const l2_real = layer2Realification(l1_complex, L02_CANONICAL_ORDER);

  // === LAYER 3: Weighted Transform ===
  const l3_weighted = layer3WeightedTransform(l2_real);

  // === LAYER 4: Poincaré Embedding ===
  const l4_poincare = layer4PoincareEmbedding(l3_weighted, alpha, epsBall);

  // === LAYER 5: Hyperbolic Distance (to origin) ===
  const origin = new Array(n).fill(0);
  const l5_distance = layer5HyperbolicDistance(l4_poincare, origin);

  // The invariant realm distance: this state against the realm centres, both
  // before breathing. Layer 8 measures the same thing after the Layer 6 /
  // Layer 7 map.
  const { dStar: l5_realmDistance } = layer8RealmDistance(l4_poincare, realms);

  // === LAYER 6: Breathing Transform ===
  const l6_breathed = layer6BreathingTransform(l4_poincare, breathingFactor);
  // Phase deviation: the norm shift breathing caused. It feeds Layer 12.
  // Exactly 0 when Layer 6 changes nothing.
  const vectorNorm = (v: number[]) => Math.sqrt(v.reduce((sum, val) => sum + val * val, 0));
  const rawNormChange = vectorNorm(l6_breathed) - vectorNorm(l4_poincare);
  const l6_normChange = Math.abs(rawNormChange) < 1e-12 ? 0 : rawNormChange;
  const l6_phaseDeviation =
    pdMode === 'none'
      ? 0
      : pdMode === 'absolute'
        ? Math.abs(l6_normChange)
        : Math.max(l6_normChange, 0);

  // === LAYER 7: Phase Transform ===
  const l7_transformed = layer7PhaseTransform(
    l6_breathed,
    phaseShift,
    rotation,
    L07_CANONICAL_ORDER
  );

  // === LAYER 8: Realm Distance ===
  // The realm centres are stored in the Layer 4 (pre-breathing) frame. Carry
  // copies through this request's Layer 6 / Layer 7 map before comparing, so
  // the state and the centres are in one frame (the Python pipeline does the
  // same in transform_realm_centers). With the default breathing factor 1,
  // zero shift and identity rotation this map is the identity.
  const realmsPostL7 = realms.map((mu) =>
    layer7PhaseTransform(
      layer6BreathingTransform(mu, breathingFactor),
      phaseShift,
      rotation,
      L07_CANONICAL_ORDER
    )
  );
  const { dStar: l8_realmDist } = layer8RealmDistance(l7_transformed, realmsPostL7);

  // === LAYER 9: Spectral Coherence ===
  const l9_observation = layer9SpectralObservation(t);
  const l9_spectral = l9_observation.decisionValue;

  // === LAYER 10: Spin Coherence ===
  // Use phases from L1 for spin coherence
  const phases = t.length >= D ? t.slice(D, 2 * D) : t;
  const l10_spin = layer10SpinCoherence(phases);

  // === LAYER 14: Audio Axis ===
  const l14_audio = layer14AudioAxis(t);
  const l14_telemetry = audioCoherenceTelemetry(l14_audio);

  // Verify weights sum to 1.0 (approx)
  const weightSum = wD + wC + wS + wTau + wA;
  const scale = Math.abs(weightSum - 1.0) < 1e-6 ? 1.0 : 1.0 / weightSum;
  const l11_historySupplied = dMidTerm !== undefined || dLongTerm !== undefined;

  // Layers 11 to 13 for one realm distance.
  const decideAt = (distance: number) => {
    // === LAYER 11: Triadic Temporal ===
    // Use provided historical distances or fallback to current
    const triadic = layer11TriadicTemporal(distance, dMidTerm ?? distance, dLongTerm ?? distance);

    // === LAYER 12: Harmonic Scaling ===
    const harmonic = layer12HarmonicScaling(distance, l6_phaseDeviation);

    // === Compute Base Risk ===
    const base =
      scale *
      (wD * distance +
        wC * (1 - l9_spectral) +
        wS * (1 - l10_spin) +
        wTau * triadic +
        wA * (1 - l14_audio));

    // === LAYER 13: Risk Decision ===
    const verdict = layer13RiskDecision(base, harmonic, theta1, theta2);
    return { triadic, harmonic, base, decision: verdict.decision, riskPrime: verdict.riskPrime };
  };

  // Primary rule (the one the specification states): the realm distance after
  // Layer 6 / Layer 7. Breathing above 1 is stricter, below 1 is looser.
  const primary = decideAt(l8_realmDist);
  // Labelled alternative, computed on every call: the Layer 5 distance from
  // before breathing is a floor. When Layer 6 contracts the ball the distance
  // after it shrinks; under this rule the decision keeps the invariant reading.
  // At breathing factor 1 the two are the same number.
  const floorApplies = l5_realmDistance > l8_realmDist + 1e-12;
  const floor = floorApplies ? decideAt(l5_realmDistance) : primary;
  const floorDistance = floorApplies ? l5_realmDistance : l8_realmDist;
  const useFloor = l5GateMode === 'invariant_floor';
  const fired = useFloor ? floor : primary;
  const gateDistance = useFloor ? floorDistance : l8_realmDist;

  const l11_triadic = fired.triadic;
  const l12_harmonic = fired.harmonic;
  const riskBase = fired.base;
  const l13_decision = fired.decision;
  const riskPrime = fired.riskPrime;

  return {
    decision: l13_decision,
    canonicalDecision: canonicalDecision(l13_decision),
    riskPrime,
    gate: {
      mode: l5GateMode,
      pdMode,
      distance: gateDistance,
      decisionPrimary: primary.decision,
      riskPrimePrimary: primary.riskPrime,
      alternatives: [
        {
          rule: 'invariant_floor',
          fired: useFloor,
          distance: floorDistance,
          decision: floor.decision,
          riskPrime: floor.riskPrime,
        },
      ],
    },
    layers: {
      l1_complex,
      l2_real,
      l2_coordinateOrder: L02_CANONICAL_ORDER,
      l3_weighted,
      l4_poincare,
      l5_distance,
      l5_realmDistance,
      l6_breathed,
      l6_breathingFactor: breathingFactor,
      l6_phaseDeviation,
      l6_normChange,
      l7_transformed,
      l7_compositionOrder: L07_CANONICAL_ORDER,
      l8_realmDist,
      l9_spectral,
      l9_observation,
      l10_spin,
      l11_triadic,
      l11_historySupplied,
      l12_harmonic,
      l13_decision,
      l14_audio,
      l14_telemetry,
    },
    riskComponents: {
      riskBase,
      H: l12_harmonic,
    },
  };
}

/**
 * A pipeline that remembers: it gives Layer 11 its history.
 *
 * scbe14LayerPipeline is one stateless call, so on its own Layer 11 has no
 * mid-term or long-term distance and can only repeat the current one. A session
 * keeps the realm distance of each evaluation and supplies:
 *
 *   dMidTerm  = mean of the last `midWindow` evaluations (default 8)
 *   dLongTerm = mean of every evaluation kept (up to `maxHistory`, default 256)
 *
 * The first evaluation has no history and behaves like the stateless call. A
 * caller can still pass dMidTerm or dLongTerm; a value given by the caller wins.
 */
export class Pipeline14Session {
  private readonly distances: number[] = [];
  private readonly config: Pipeline14Config;
  private readonly midWindow: number;
  private readonly maxHistory: number;

  constructor(
    config: Pipeline14Config = {},
    options: { midWindow?: number; maxHistory?: number } = {}
  ) {
    const midWindow = options.midWindow ?? 8;
    const maxHistory = options.maxHistory ?? 256;
    if (!Number.isInteger(midWindow) || midWindow < 1) {
      throw new RangeError('midWindow must be a positive integer');
    }
    if (!Number.isInteger(maxHistory) || maxHistory < midWindow) {
      throw new RangeError('maxHistory must be an integer no smaller than midWindow');
    }
    this.config = { ...config };
    this.midWindow = midWindow;
    this.maxHistory = maxHistory;
  }

  /** How many evaluations this session remembers. */
  get length(): number {
    return this.distances.length;
  }

  /** The history Layer 11 will be given next, or undefined before the first evaluation. */
  history(): { dMidTerm: number; dLongTerm: number } | undefined {
    if (this.distances.length === 0) return undefined;
    const mean = (values: number[]) => values.reduce((sum, val) => sum + val, 0) / values.length;
    return {
      dMidTerm: mean(this.distances.slice(-this.midWindow)),
      dLongTerm: mean(this.distances),
    };
  }

  /** Run the pipeline with this session's history, then remember the result. */
  evaluate(t: number[], overrides: Pipeline14Config = {}): Pipeline14Result {
    const result = scbe14LayerPipeline(t, {
      ...(this.history() ?? {}),
      ...this.config,
      ...overrides,
    });
    this.distances.push(result.gate.distance);
    if (this.distances.length > this.maxHistory) this.distances.shift();
    return result;
  }

  /** Forget everything. */
  reset(): void {
    this.distances.length = 0;
  }
}

// =============================================================================
// EXPORTS SUMMARY
// =============================================================================

export {
  layer1ComplexState as complexState,
  layer2Realification as realification,
  layer3WeightedTransform as weightedTransform,
  layer4PoincareEmbedding as poincareEmbedding,
  layer5HyperbolicDistance as hyperbolicDistance,
  layer6BreathingTransform as breathingTransform,
  layer7PhaseTransform as phaseTransform,
  layer8RealmDistance as realmDistance,
  layer9SpectralCoherence as spectralCoherence,
  layer10SpinCoherence as spinCoherence,
  layer11TriadicTemporal as triadicTemporal,
  layer12HarmonicScaling as harmonicScaling,
  layer13RiskDecision as riskDecision,
  layer14AudioAxis as audioAxis,
};
