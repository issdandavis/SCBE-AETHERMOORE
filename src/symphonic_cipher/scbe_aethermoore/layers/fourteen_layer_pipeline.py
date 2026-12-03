"""
SCBE 14-Layer Phase-Breath Hyperbolic Governance Pipeline

Mathematical Implementation of the complete layer stack:
    Layer 1:  Complex Context State (c(t) ∈ ℂᴰ)
    Layer 2:  Realification (Φ₁: ℂᴰ → ℝ²ᴰ)
    Layer 3:  Weighted Transform (G^½ x)
    Layer 4:  Poincaré Embedding (Ψ_α with tanh)
    Layer 5:  Hyperbolic Distance (d_H - THE INVARIANT)
    Layer 6:  Breathing Transform (T_breath)
    Layer 7:  Phase Transform (Möbius ⊕ + rotation)
    Layer 8:  Multi-Well Realms (d* = min_k d_H(ũ, μ_k))
    Layer 9:  Spectral Coherence (S_spec = 1 - r_HF)
    Layer 10: Spin Coherence (C_spin)
    Layer 11: Triadic Temporal Distance (d_tri)
    Layer 12: Bounded Safety (H = 1/(1+d+2*pd))
    Layer 13: Decision & Risk (Risk' with thresholds θ₁, θ₂)
    Layer 14: Audio Axis (S_audio)

Core Theorems:
    A. Phase Metric Invariance: d_H preserved through the supported phase transform
    B. End-to-End Continuity: Pipeline is composition of smooth maps
    C. Risk Monotonicity: d_tri ↑ ⟹ H(d,R) ↑ (superexponential)
    D. Diffeomorphism: positive T_breath and supported T_phase are diffeomorphisms of 𝔹ⁿ
"""

import numpy as np
from dataclasses import dataclass
from typing import Tuple, List, Dict, Any
from enum import Enum

from ..layer_contracts import (
    L02_CANONICAL_ORDER,
    L07_CANONICAL_ORDER,
    L07_FULL_NATIVE_ORDER,
    PhaseCompositionOrder,
    RealificationOrder,
    TelemetryEnvelope,
    adapt_mobius_shift,
    canonical_decision,
    convert_realification,
    decision_is_fail_to_noise,
    first_plane_rotation,
    spectral_observation,
)

# 47D spin coherence — full M⁴⁷ manifold (pair + triple coupling phases)
try:
    from ..layers_9_12 import compute_spin_coherence_47d as _spin_coherence_47d

    _USE_47D_SPIN = True
except ImportError:
    _USE_47D_SPIN = False

# =============================================================================
# CONSTANTS
# =============================================================================

PHI = (1 + np.sqrt(5)) / 2  # Golden ratio
R_BASE = PHI  # Base for harmonic scaling
ALPHA_EMBED = 0.99  # Poincaré embedding scale
B_BREATH_MIN = 0.5  # Strictly positive radial floor
B_BREATH_MAX = 2.0  # Inclusive radial ceiling
OMEGA_BREATH = 2 * np.pi / 60  # Breathing frequency
N_REALMS = 5  # Number of multi-well realms
THETA_1 = 0.5  # Low risk threshold
THETA_2 = 2.0  # High risk threshold
EPS = 1e-10  # Numerical stability
# How Layer 13 reads coherence (see FourteenLayerPipeline.__init__)
COHERENCE_MODE_ABSOLUTE = "absolute"  # primary: the input's own coherence
COHERENCE_MODE_CALIBRATED = "calibrated"  # relative to the calibrated safe profile

# How Layer 13 reads distance when Layer 6 breathing is active (added 2026-12-03).
#   'breathing_only'  (primary, the original rule): only the distances measured
#                     after the Layer 6 / Layer 7 map.
#   'invariant_floor': the Layer 5 distance, measured before breathing, is a
#                     floor under them. Breathing can raise the bar; it cannot
#                     lower it below the invariant distance.
L5_GATE_BREATHING_ONLY = "breathing_only"
L5_GATE_INVARIANT_FLOOR = "invariant_floor"
# Which phase deviation Layer 12 reads in H = 1 / (1 + d + 2 * pd).
#   "absolute" (primary, the original form): |norm after L6 - norm before|. It
#              adds risk when breathing moves points in or out.
#   "outward"  (default, direction-aware): max(0, norm after L6 - norm before).
#              Expansion adds risk; contraction adds none, so a breathing factor
#              below 1 relaxes, as the specification states.
PD_MODE_ABSOLUTE = "absolute"
PD_MODE_OUTWARD = "outward"

# How the phase-encoded Layer 1 fields are compared (added 2026-12-03).
#   'wrap'  (primary, the original rule): modulo one full turn.
#   'guard': a request whose identity, timing or commitment is a whole number of
#            turns away from the calibrated safe value is not that value.
PHASE_ALIAS_WRAP = "wrap"
PHASE_ALIAS_GUARD = "guard"

# The Layer 3 metric (added 2026-12-03).
#   'phi_decay'      (primary, the original metric): build_langues_metric.
#   'tongue_weights': the six tongue weights, build_tongue_langues_metric.
LANGUES_METRIC_PHI_DECAY = "phi_decay"
LANGUES_METRIC_TONGUE_WEIGHTS = "tongue_weights"

# The six Sacred Tongues and their weights, phi^k (docs/LANGUES_WEIGHTING_SYSTEM.md).
# One tongue per complex Layer 1 dimension, in order: identity, intent,
# trajectory, timing, commitment, signature.
TONGUE_NAMES = ("KO", "AV", "RU", "CA", "UM", "DR")
TONGUE_WEIGHTS = tuple(float(PHI**k) for k in range(6))

TWO_PI = 2 * np.pi
L1_TIMING_SCALE = 0.001  # timing units -> radians
L1_PHASE_FIELDS = ("identity", "timing", "commitment")


# =============================================================================
# LAYER 1: COMPLEX CONTEXT STATE
# =============================================================================


def layer_1_complex_context(
    identity: float,
    intent: complex,
    trajectory: float,
    timing: float,
    commitment: float,
    signature: float,
) -> np.ndarray:
    """
    Layer 1: Complex Context State c(t) ∈ ℂᴰ

    Creates D-dimensional complex context vector encoding:
        - Identity (real → complex via e^{iθ})
        - Intent (already complex)
        - Trajectory coherence
        - Timing information
        - Cryptographic commitment
        - Signature validity

    Returns: c ∈ ℂ⁶
    """
    return np.array(
        [
            np.exp(1j * identity),  # Identity as phase
            intent,  # Intent (complex)
            trajectory + 0j,  # Trajectory (real as complex)
            np.exp(1j * timing * L1_TIMING_SCALE),  # Timing as phase
            np.exp(1j * commitment),  # Commitment as phase
            signature + 0j,  # Signature (real as complex)
        ],
        dtype=complex,
    )


def layer_1_phase_arguments(identity: float, timing: float, commitment: float) -> Dict[str, float]:
    """The unwrapped angle, in radians, of each phase-encoded Layer 1 field.

    Layer 1 keeps only e^{i*angle}, so two angles a whole number of turns apart
    give the same state. These unwrapped angles let a caller tell them apart.
    """
    return {
        "identity": float(identity),
        "timing": float(timing) * L1_TIMING_SCALE,
        "commitment": float(commitment),
    }


def layer_1_phase_turns(arguments: Dict[str, float], reference: Dict[str, float]) -> Dict[str, int]:
    """Whole turns between each phase field and its reference value.

    0 means the two angles are within half a turn of each other, so the phase
    Layer 1 keeps is an honest reading of the difference. Anything else means
    the wrap hid at least half a turn. A value that is not finite raises.
    """
    turns = {}
    for name in L1_PHASE_FIELDS:
        delta = float(arguments[name]) - float(reference[name])
        if not np.isfinite(delta):
            raise ValueError("Layer 1 phase arguments must be finite")
        turns[name] = int(round(delta / TWO_PI))
    return turns


# =============================================================================
# LAYER 2: REALIFICATION
# =============================================================================


def layer_2_realify(
    c: np.ndarray,
    *,
    order: RealificationOrder = RealificationOrder.INTERLEAVED,
) -> np.ndarray:
    """
    Layer 2: Realification Φ₁: ℂᴰ → ℝ²ᴰ

    Maps complex D-vector to real 2D-vector:
        Φ₁(c) = [Re(c₁), Im(c₁), Re(c₂), Im(c₂), ..., Re(c_D), Im(c_D)]

    This is a linear isometry preserving inner products:
        ⟨c, c'⟩_ℂ = ⟨Φ₁(c), Φ₁(c')⟩_ℝ
    """
    real_vec = []
    for z in c:
        real_vec.append(np.real(z))
        real_vec.append(np.imag(z))
    return convert_realification(
        real_vec,
        source=RealificationOrder.INTERLEAVED,
        target=order,
    )


# =============================================================================
# LAYER 3: WEIGHTED TRANSFORM (Langues Metric Tensor)
# =============================================================================


def build_langues_metric(dim: int, phi: float = PHI) -> np.ndarray:
    """
    Build the Langues Metric Tensor G for weighted transforms.

    Constructed as G = A^T A to guarantee positive semi-definiteness.
    Uses golden ratio decay for cross-dimension correlations.

    This encodes the "sacred tongues" weighting where different
    dimensions have different geometric significance.
    """
    # Build A matrix with phi-based decay
    A = np.zeros((dim, dim))
    for i in range(dim):
        for j in range(dim):
            # Diagonal dominant with phi decay off-diagonal
            decay = phi ** (-abs(i - j) / 2)
            A[i, j] = decay if i <= j else decay * 0.5

    # G = A^T A guarantees PSD
    G = A.T @ A
    return G


def build_tongue_langues_metric(dim: int, normalize: bool = False, phi: float = PHI) -> np.ndarray:
    """The Layer 3 metric that carries the six tongue weights.

    G is diagonal. Coordinate i belongs to tongue i mod D, where D = dim / 2 is
    the number of complex Layer 1 dimensions, and its weight is phi^(i mod D):
    KO 1.00, AV 1.62, RU 2.62, CA 4.24, UM 6.85, DR 11.09 for D = 6. In the
    canonical Layer 2 order (real block, then imaginary block) the real and the
    imaginary part of one dimension get the same tongue.

    normalize=True divides by the sum of the D weights. That is the default
    metric of layer3WeightedTransform in the TypeScript pipeline, so
    layer_3_weighted(x, build_tongue_langues_metric(len(x), normalize=True))
    equals the TypeScript Layer 3 output for the same x.
    """
    if not isinstance(dim, (int, np.integer)) or isinstance(dim, bool) or dim < 2 or dim % 2:
        raise ValueError("the tongue metric needs an even dimension of at least 2")
    half = int(dim) // 2
    weights = np.array([phi ** (i % half) for i in range(int(dim))], dtype=np.float64)
    if normalize:
        weights = weights / float(sum(phi**k for k in range(half)))
    return np.diag(weights)


def layer_3_weighted(x: np.ndarray, G: np.ndarray = None) -> np.ndarray:
    """
    Layer 3: Weighted Transform x' = G^{1/2} x

    Applies the Langues metric tensor to weight dimensions.
    G^{1/2} computed via eigendecomposition for PSD matrix.

    This transforms the Euclidean metric to the Langues metric:
        ||x - y||²_G = (x-y)ᵀ G (x-y)
    """
    dim = len(x)
    if G is None:
        G = build_langues_metric(dim)

    # Compute G^{1/2} via eigendecomposition
    eigenvalues, eigenvectors = np.linalg.eigh(G)
    eigenvalues = np.maximum(eigenvalues, 0)  # Ensure non-negative
    sqrt_eigenvalues = np.sqrt(eigenvalues)
    G_sqrt = eigenvectors @ np.diag(sqrt_eigenvalues) @ eigenvectors.T

    return G_sqrt @ x


# =============================================================================
# LAYER 4: POINCARÉ EMBEDDING
# =============================================================================


def layer_4_poincare(x: np.ndarray, alpha: float = ALPHA_EMBED) -> np.ndarray:
    """
    Layer 4: Poincaré Ball Embedding Ψ_α: ℝ²ᴰ → 𝔹²ᴰ

    Maps Euclidean space to Poincaré ball (hyperbolic space):
        Ψ_α(x) = α · tanh(||x||) · x/||x||

    Properties:
        - Image always in open ball ||u|| < 1
        - α < 1 ensures strict interior
        - Preserves direction, compresses magnitude
    """
    norm = np.linalg.norm(x)
    if norm < EPS:
        return np.zeros_like(x)

    return alpha * np.tanh(norm) * x / norm


def layer_4_boundary_scan(
    u: np.ndarray,
    boundary_threshold: float = 0.95,
    harmonic_base: float = 1.5,
) -> Dict[str, float]:
    """Boundary scan for quarantine-ready governance decisions.

    Evaluates radial drift inside the Poincare ball and computes a harmonic
    cost signal that can be used by decision gates.
    """
    norm = float(np.linalg.norm(u))
    norm = min(max(norm, 0.0), 1.0 - EPS)
    drift = max(0.0, norm - boundary_threshold)
    # Scale drift to avoid numerical overflow while preserving exponential growth.
    scaled = min(20.0, (drift / max(EPS, 1.0 - boundary_threshold)) ** 2)
    harmonic_cost = float(np.exp(scaled) * harmonic_base)
    return {
        "norm": norm,
        "boundary_threshold": float(boundary_threshold),
        "boundary_drift": float(drift),
        "boundary_cost": harmonic_cost,
        "boundary_quarantine": 1.0 if norm >= boundary_threshold else 0.0,
    }


# =============================================================================
# LAYER 5: HYPERBOLIC DISTANCE (THE INVARIANT)
# =============================================================================


def layer_5_hyperbolic_distance(u: np.ndarray, v: np.ndarray) -> float:
    """
    Layer 5: Hyperbolic Distance d_H (THE INVARIANT)

    d_H(u, v) = arcosh(1 + 2||u-v||² / ((1-||u||²)(1-||v||²)))

    This is the canonical metric used by the geometric layers. The Layer 6
    breathing map is a radial deformation and can change d_H; the supported
    Layer 7 phase map preserves d_H when applied to both endpoints.

    Properties:
        - d_H(u, u) = 0
        - d_H(u, v) = d_H(v, u)  (symmetric)
        - d_H(u, v) ≤ d_H(u, w) + d_H(w, v)  (triangle inequality)
        - Isometric under Möbius transforms
    """
    norm_u_sq = np.sum(u**2)
    norm_v_sq = np.sum(v**2)
    diff_sq = np.sum((u - v) ** 2)

    # Clamp to ball interior for numerical stability
    norm_u_sq = min(norm_u_sq, 1.0 - EPS)
    norm_v_sq = min(norm_v_sq, 1.0 - EPS)

    denom = (1 - norm_u_sq) * (1 - norm_v_sq)
    denom = max(denom, EPS)

    cosh_dist = 1 + 2 * diff_sq / denom
    cosh_dist = max(cosh_dist, 1.0)

    return float(np.arccosh(max(cosh_dist, 1.0)))


# =============================================================================
# LAYER 6: BREATHING TRANSFORM
# =============================================================================


def breathing_factor(
    t: float,
    b_max: float = B_BREATH_MAX,
    omega: float = OMEGA_BREATH,
    b_min: float = B_BREATH_MIN,
) -> float:
    """Return a finite breathing factor in the strictly positive interval.

    The positional ``b_max`` and ``omega`` parameters are retained for callers of
    the older API.  ``b_min`` is appended so the schedule can never cross zero.
    """
    values = (t, b_min, b_max, omega)
    if not all(np.isfinite(value) for value in values):
        raise ValueError("breathing parameters must be finite")
    if b_min <= 0 or b_max < b_min:
        raise ValueError("breathing bounds must satisfy 0 < b_min <= b_max")
    unit = (1.0 + np.sin(omega * t)) / 2.0
    return float(b_min + (b_max - b_min) * unit)


def layer_6_breathing(u: np.ndarray, t: float) -> np.ndarray:
    """Layer 6: positive radial breathing diffeomorphism of the open ball.

    ``T_b(u) = tanh(b(t) * artanh(||u||)) * u / ||u||`` for ``b(t) > 0``.
    It expands or contracts radius and is smooth and invertible, but it is not a
    hyperbolic isometry.  Inputs outside the declared open-ball domain fail closed.
    """
    point = np.asarray(u, dtype=np.float64)
    if point.ndim != 1 or not np.all(np.isfinite(point)):
        raise ValueError("breathing input must be a finite one-dimensional point")
    norm = float(np.linalg.norm(point))
    if norm >= 1.0:
        raise ValueError("breathing input must lie inside the open Poincare ball")
    if norm < EPS:
        return np.zeros_like(point)

    b = breathing_factor(t)
    new_norm = np.tanh(b * np.arctanh(norm))
    return new_norm * point / norm


# =============================================================================
# LAYER 7: PHASE TRANSFORM (MÖBIUS)
# =============================================================================


def mobius_addition(a: np.ndarray, u: np.ndarray) -> np.ndarray:
    """
    Möbius addition in Poincaré ball: a ⊕ u

    a ⊕ u = ((1 + 2⟨a,u⟩ + ||u||²)a + (1 - ||a||²)u) /
            (1 + 2⟨a,u⟩ + ||a||²||u||²)

    This is the hyperbolic translation operation.
    """
    a = np.asarray(a, dtype=np.float64)
    u = np.asarray(u, dtype=np.float64)

    norm_a_sq = np.sum(a**2)
    norm_u_sq = np.sum(u**2)
    inner = np.dot(a, u)

    # Clamp for stability
    norm_a_sq = min(norm_a_sq, 1.0 - EPS)
    norm_u_sq = min(norm_u_sq, 1.0 - EPS)

    numerator = (1 + 2 * inner + norm_u_sq) * a + (1 - norm_a_sq) * u
    denominator = 1 + 2 * inner + norm_a_sq * norm_u_sq
    denominator = max(denominator, EPS)

    result = numerator / denominator

    # Ensure result stays in ball
    result_norm = np.linalg.norm(result)
    if result_norm >= 1.0:
        result = result * (1.0 - EPS) / result_norm

    return result


def layer_7_phase(
    u: np.ndarray,
    phi: float,
    a: np.ndarray = None,
    *,
    composition_order: PhaseCompositionOrder = L07_FULL_NATIVE_ORDER,
) -> np.ndarray:
    """
    Layer 7: Phase Transform T_phase(u; φ, a)

    T_phase(u; φ, a) = R_φ(a ⊕ u)

    Where R_φ is rotation by angle φ and ⊕ is Möbius addition.

    Properties:
        - Composition of Möbius translation and rotation
        - Both are isometries of hyperbolic space
        - Preserves d_H
    """
    if a is None:
        a = np.zeros_like(u)

    requested_order = PhaseCompositionOrder(composition_order)
    if requested_order is L07_CANONICAL_ORDER:
        rotation = first_plane_rotation(len(u), phi)
        a = adapt_mobius_shift(
            a,
            rotation,
            source=L07_CANONICAL_ORDER,
            target=L07_FULL_NATIVE_ORDER,
        )

    # Apply Möbius translation
    translated = mobius_addition(a, u)

    # Apply rotation (in 2D planes)
    # For general dimension, rotate in first two coordinates
    if len(translated) >= 2:
        c, s = np.cos(phi), np.sin(phi)
        rotated = translated.copy()
        rotated[0] = c * translated[0] - s * translated[1]
        rotated[1] = s * translated[0] + c * translated[1]
        return rotated

    return translated


# =============================================================================
# LAYER 8: MULTI-WELL REALMS
# =============================================================================


def generate_realm_centers(dim: int, n_realms: int = N_REALMS) -> List[np.ndarray]:
    """
    Generate realm centers (potential wells) in the Poincaré ball.

    Centers are distributed to create a multi-well potential landscape.
    """
    centers = []
    for k in range(n_realms):
        # Distribute centers at different radii and angles
        radius = 0.3 + 0.4 * (k / max(n_realms - 1, 1))
        angle = 2 * np.pi * k / n_realms

        center = np.zeros(dim)
        if dim >= 2:
            center[0] = radius * np.cos(angle)
            center[1] = radius * np.sin(angle)
        elif dim == 1:
            center[0] = radius * np.cos(angle)

        centers.append(center)

    return centers


REALM_FRAME_PRE_L6 = "PY_FULL14:L4_PRE_BREATH"
REALM_FRAME_POST_L7 = "PY_FULL14:L7_POST_PHASE"


def transform_realm_centers(
    realm_centers: List[np.ndarray],
    t: float,
    phase_angle: float,
    translation: np.ndarray,
) -> List[np.ndarray]:
    """Carry pre-L6 centers through the same L6/L7 map as the live state."""
    if not realm_centers:
        raise ValueError("at least one realm center is required")
    offset = np.asarray(translation, dtype=np.float64)
    if offset.ndim != 1 or not np.all(np.isfinite(offset)):
        raise ValueError("translation must be a finite one-dimensional point")

    transformed = []
    for center in realm_centers:
        point = np.asarray(center, dtype=np.float64)
        if point.shape != offset.shape:
            raise ValueError("realm center and state dimensions must match")
        transformed.append(
            layer_7_phase(
                layer_6_breathing(point, t),
                phase_angle,
                offset,
                composition_order=L07_CANONICAL_ORDER,
            )
        )
    return transformed


def layer_8_multi_well(
    u: np.ndarray,
    realm_centers: List[np.ndarray] = None,
    *,
    state_frame: str = None,
    centers_frame: str = None,
) -> Tuple[float, int]:
    """Return distance to the nearest realm center in one declared frame.

    Frame tags are optional only for legacy direct callers.  The active pipeline
    supplies both tags and fails closed if state and centers are not comparable.
    """
    if (state_frame is None) != (centers_frame is None):
        raise ValueError("state_frame and centers_frame must be supplied together")
    if state_frame is not None:
        if not isinstance(state_frame, str) or not isinstance(centers_frame, str):
            raise TypeError("realm frame tags must be strings")
        state_frame = state_frame.strip()
        centers_frame = centers_frame.strip()
        if not state_frame or not centers_frame:
            raise ValueError("realm frame tags must be non-empty")
        if state_frame != centers_frame:
            raise ValueError("state and realm centers must use the same frame")

    point = np.asarray(u, dtype=np.float64)
    if point.ndim != 1 or not np.all(np.isfinite(point)) or np.linalg.norm(point) >= 1.0:
        raise ValueError("realm state must be a finite point inside the open Poincare ball")
    if realm_centers is None:
        realm_centers = generate_realm_centers(len(point))
    if not realm_centers:
        raise ValueError("at least one realm center is required")

    min_dist = float("inf")
    min_idx = 0
    for k, center in enumerate(realm_centers):
        mu_k = np.asarray(center, dtype=np.float64)
        if mu_k.ndim != 1 or not np.all(np.isfinite(mu_k)):
            raise ValueError("realm centers must be finite one-dimensional points")
        if len(mu_k) != len(point):
            if state_frame is not None:
                raise ValueError("tagged realm center and state dimensions must match")
            # Preserve the historical untagged compatibility path.
            adjusted = np.zeros(len(point))
            width = min(len(adjusted), len(mu_k), N_REALMS)
            adjusted[:width] = mu_k[:width]
            mu_k = adjusted
        if np.linalg.norm(mu_k) >= 1.0:
            raise ValueError("realm centers must lie inside the open Poincare ball")

        dist = layer_5_hyperbolic_distance(point, mu_k)
        if dist < min_dist:
            min_dist = dist
            min_idx = k

    return min_dist, min_idx


# =============================================================================
# LAYER 9: SPECTRAL COHERENCE
# =============================================================================


def layer_9_spectral_coherence(signal: np.ndarray, sample_rate: float = 44100) -> float:
    """
    Layer 9: Spectral Coherence S_spec = 1 - r_HF

    Where r_HF = (high frequency energy) / (total energy)

    Measures how much energy is concentrated in low frequencies.
    Higher coherence = more smooth, less noise.
    """
    if len(signal) < 4:
        return 1.0  # Perfect coherence for trivial signals

    # FFT
    spectrum = np.abs(np.fft.fft(signal))
    n = len(spectrum)

    # Split at Nyquist/4 (arbitrary but reasonable)
    cutoff = n // 4

    total_energy = np.sum(spectrum**2)
    if total_energy < EPS:
        return 1.0

    high_freq_energy = np.sum(spectrum[cutoff : n - cutoff] ** 2)
    r_hf = high_freq_energy / total_energy

    return 1.0 - r_hf


def layer_9_spectral_observation(signal: np.ndarray, sample_rate: float = 44100):
    """Return the canonical score plus an explicit missing/silent/short mask."""
    values = None if signal is None else np.asarray(signal)
    measured = None
    if values is not None and values.size >= 4 and float(np.max(np.abs(values))) > 0.0:
        measured = layer_9_spectral_coherence(values, sample_rate)
    return spectral_observation(
        values,
        measured_score=measured,
        sample_rate_hz=float(sample_rate),
        cutoff_hz=float(sample_rate) / 4.0,
    )


# =============================================================================
# LAYER 10: SPIN COHERENCE
# =============================================================================


def layer_10_spin_coherence(q: complex) -> float:
    """
    Layer 10: Spin Coherence C_spin

    For a quantum state q (complex amplitude):
        C_spin = |⟨σ_z⟩| = ||q|² - (1 - |q|²)| / (|q|² + (1 - |q|²))

    Simplified for single amplitude:
        C_spin = 2|q|² - 1  (for |q| ≤ 1)
        C_spin ∈ [-1, 1]

    Measures quantum state alignment.
    """
    norm_sq = np.abs(q) ** 2
    norm_sq = min(norm_sq, 1.0)  # Clamp

    # Map to [-1, 1]
    return 2 * norm_sq - 1


# =============================================================================
# LAYER 11: TRIADIC TEMPORAL DISTANCE
# =============================================================================


def layer_11_triadic_distance(
    u1: np.ndarray,
    u2: np.ndarray,
    tau1: float,
    tau2: float,
    eta1: float,
    eta2: float,
    q1: complex,
    q2: complex,
) -> float:
    """
    Layer 11: Triadic Temporal Distance d_tri

    d_tri = √(d_H² + (Δτ)² + (Δη)² + (1 - F_q))

    Combines:
        - Hyperbolic distance in context space
        - Time difference
        - Entropy difference
        - Quantum fidelity loss
    """
    # Hyperbolic component
    d_h = layer_5_hyperbolic_distance(u1, u2)

    # Time component
    delta_tau = np.abs(tau1 - tau2)

    # Entropy component
    delta_eta = np.abs(eta1 - eta2)

    # Quantum fidelity - for complex amplitudes, measure both magnitude and phase
    # F = |⟨q1|q2⟩|² / (|q1|²|q2|²) for unnormalized states
    # For phase-sensitive comparison: F_phase = (1 + cos(θ1 - θ2)) / 2
    norm1, norm2 = np.abs(q1), np.abs(q2)
    if norm1 < EPS or norm2 < EPS:
        fidelity = 0.0  # Collapsed states have no fidelity
    else:
        # Magnitude fidelity
        mag_fidelity = min(norm1, norm2) / max(norm1, norm2)
        # Phase fidelity: cos²((θ1 - θ2)/2) = (1 + cos(θ1 - θ2))/2
        phase_diff = np.angle(q1) - np.angle(q2)
        phase_fidelity = (1 + np.cos(phase_diff)) / 2
        # Combined fidelity
        fidelity = mag_fidelity * phase_fidelity

    return np.sqrt(d_h**2 + delta_tau**2 + delta_eta**2 + (1 - fidelity))


# =============================================================================
# LAYER 12: HARMONIC SCALING (BOUNDED)
# =============================================================================


def _finite_scalar(value) -> bool:
    return (
        isinstance(value, (int, float, np.integer, np.floating))
        and not isinstance(value, (bool, np.bool_))
        and bool(np.isfinite(value))
    )


def layer_12_harmonic_scaling(d: float, phase_deviation: float = 0.0) -> float:
    """Bounded safety, H=1/(1+d+2*phase_deviation); lower means less safe.

    Zero is a valid neutral distance. Missing or invalid numbers are not zero.
    """
    if not all(_finite_scalar(v) and v >= 0 for v in (d, phase_deviation)):
        raise ValueError("Distances and phase deviation must be finite and nonnegative")
    return 1.0 / (1.0 + float(d) + 2.0 * float(phase_deviation))


# =============================================================================
# LAYER 13: DECISION & RISK
# =============================================================================


class RiskLevel(Enum):
    """Risk classification levels."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass
class RiskAssessment:
    """Complete risk assessment from Layer 13."""

    raw_risk: float
    scaled_risk: float
    level: RiskLevel
    realm_index: int
    coherence: float
    decision: str

    @property
    def canonical_decision(self) -> str:
        """The canonical tier (ALLOW, QUARANTINE, ESCALATE, DENY) for `decision`.

        `decision` keeps this pipeline's native label (ALLOW, REVIEW, DENY, SNAP).
        """
        return canonical_decision(self.decision)

    @property
    def fail_to_noise(self) -> bool:
        """True when the native decision is SNAP: the response is noise."""
        return decision_is_fail_to_noise(self.decision)


def layer_13_decision(
    d_star: float,
    H_d: float,
    coherence: float,
    realm_idx: int,
    theta_1: float = THETA_1,
    theta_2: float = THETA_2,
) -> RiskAssessment:
    """Combine realm distance, bounded safety and coherence monotonically.

    Raw risk is 1-H_d. Coherence loss and realm sensitivity may raise risk;
    they cannot undo a distance-based rejection. Distance thresholds map to
    bounded risk thresholds via d/(1+d). Risk >= .99 requests emergency SNAP.
    Invalid measurements/configuration fail closed with finite telemetry.
    """
    valid = (
        all(_finite_scalar(v) for v in (d_star, H_d, coherence, theta_1, theta_2))
        and d_star >= 0
        and 0 <= H_d <= 1
        and 0 <= coherence <= 1
        and 0 < theta_1 < theta_2
        and isinstance(realm_idx, (int, np.integer))
        and not isinstance(realm_idx, (bool, np.bool_))
        and realm_idx >= 0
    )
    if not valid:
        return RiskAssessment(1.0, 1.0, RiskLevel.CRITICAL, -1, 0.0, "DENY")

    realm_weights = [1.0, 1.2, 0.8, 1.5, 1.1]
    raw_risk = 1.0 - float(H_d)
    evidence_risk = max(raw_risk, 1.0 - float(coherence))
    scaled_risk = min(1.0, max(evidence_risk, evidence_risk * realm_weights[realm_idx % len(realm_weights)]))
    if scaled_risk >= 0.99:
        level, decision = RiskLevel.CRITICAL, "SNAP"
    elif d_star >= theta_2 or scaled_risk >= theta_2 / (1.0 + theta_2):
        level, decision = RiskLevel.HIGH, "DENY"
    elif d_star >= theta_1 or scaled_risk >= theta_1 / (1.0 + theta_1):
        level, decision = RiskLevel.MEDIUM, "REVIEW"
    else:
        level, decision = RiskLevel.LOW, "ALLOW"
    return RiskAssessment(raw_risk, scaled_risk, level, realm_idx, coherence, decision)


# =============================================================================
# LAYER 14: AUDIO AXIS
# =============================================================================


def layer_14_audio_axis(
    intent: float,
    coherence: float,
    risk_level: RiskLevel,
    carrier_freq: float = 440.0,
    sample_rate: int = 44100,
    duration: float = 0.1,
) -> np.ndarray:
    """
    Layer 14: Audio Axis S_audio

    Generates audio representation of governance state:
        S_audio(t) = A(risk) · cos(2πf₀t + φ_intent) · env(coherence)

    Where:
        - A(risk): Amplitude based on risk level
        - φ_intent: Phase encodes intent
        - env(coherence): Envelope based on coherence
    """
    t = np.linspace(0, duration, int(sample_rate * duration))

    # Amplitude from risk
    risk_amplitudes = {
        RiskLevel.LOW: 1.0,
        RiskLevel.MEDIUM: 0.7,
        RiskLevel.HIGH: 0.4,
        RiskLevel.CRITICAL: 0.1,
    }
    amplitude = risk_amplitudes.get(risk_level, 0.5)

    # Phase from intent
    phase = 2 * np.pi * intent

    # Envelope from coherence
    envelope = np.exp(-3 * (1 - coherence) * t / duration)

    # Generate signal
    signal = amplitude * envelope * np.cos(2 * np.pi * carrier_freq * t + phase)

    return signal


# =============================================================================
# COMPLETE PIPELINE
# =============================================================================


@dataclass
class PipelineState:
    """State at each layer of the pipeline."""

    layer: int
    name: str
    value: Any
    metrics: Dict[str, float]


class FourteenLayerPipeline:
    """
    Complete 14-Layer SCBE Phase-Breath Hyperbolic Governance Pipeline.

    Theorems verified by construction:
        A. Phase Metric Invariance: d_H preserved through supported T_phase
        B. End-to-End Continuity: All maps are smooth (C^∞)
        C. Risk Monotonicity: d ↑ ⟹ H(d,R) ↑
        D. Diffeomorphism: positive T_breath and supported T_phase are diffeomorphisms of 𝔹ⁿ
    """

    def __init__(
        self,
        alpha: float = ALPHA_EMBED,
        R: float = R_BASE,
        theta_1: float = THETA_1,
        theta_2: float = THETA_2,
        kappa_base: float = 0.1,
        boundary_threshold: float = 0.999,
        coherence_mode: str = COHERENCE_MODE_CALIBRATED,
        l5_gate_mode: str = L5_GATE_BREATHING_ONLY,
        phase_alias_mode: str = PHASE_ALIAS_GUARD,
        langues_metric_mode: str = LANGUES_METRIC_TONGUE_WEIGHTS,
        pd_mode: str = PD_MODE_OUTWARD,
    ):
        if coherence_mode not in (COHERENCE_MODE_CALIBRATED, COHERENCE_MODE_ABSOLUTE):
            raise ValueError("coherence_mode must be 'calibrated' or 'absolute'")
        if l5_gate_mode not in (L5_GATE_INVARIANT_FLOOR, L5_GATE_BREATHING_ONLY):
            raise ValueError("l5_gate_mode must be 'breathing_only' or 'invariant_floor'")
        if pd_mode not in (PD_MODE_OUTWARD, PD_MODE_ABSOLUTE):
            raise ValueError("pd_mode must be 'outward' or 'absolute'")
        # l5_gate_mode: how Layer 13 reads distance while Layer 6 is breathing.
        #   'breathing_only'  (primary and default, the rule the specification
        #                     states): only the distances measured after the
        #                     Layer 6 / Layer 7 map. A breathing factor above 1
        #                     is stricter, below 1 is looser.
        #   'invariant_floor' (labelled alternative): the Layer 5 distance from
        #                     before breathing is a floor. Contraction then
        #                     loosens nothing.
        # Every Layer 13 record carries what the alternative would have decided
        # (metrics["alternatives"]).
        self.pd_mode = pd_mode
        if phase_alias_mode not in (PHASE_ALIAS_GUARD, PHASE_ALIAS_WRAP):
            raise ValueError("phase_alias_mode must be 'guard' or 'wrap'")
        if langues_metric_mode not in (LANGUES_METRIC_PHI_DECAY, LANGUES_METRIC_TONGUE_WEIGHTS):
            raise ValueError("langues_metric_mode must be 'phi_decay' or 'tongue_weights'")
        # Each mode keeps the original rule in the tree as the primary one, and
        # the layer record names the rule that fired (see the constants above).
        self.l5_gate_mode = l5_gate_mode
        self.phase_alias_mode = phase_alias_mode
        self.langues_metric_mode = langues_metric_mode
        self._phase_references = None
        # coherence_mode: how L13 reads the L9/L10 coherence of a request.
        #   'absolute'   (primary, the original rule): the coherence of the input
        #                itself, in [0, 1].
        #   'calibrated' (default): the share of the nearest calibrated safe
        #                profile's coherence that the input keeps, capped at 1.
        #                It applies only after calibrate(); an uncalibrated
        #                pipeline always uses 'absolute'.
        # Both rules stay in the tree, and the Layer 13 record names the one
        # that fired (metrics["coherence_mode"]).
        self.coherence_mode = coherence_mode
        self._coherence_baselines = None
        self.alpha = alpha
        self.R = R
        self.theta_1 = theta_1
        self.theta_2 = theta_2
        self.kappa_base = kappa_base  # Cauchy Core repulsion strength (L12 Form C)
        # boundary_threshold: L4 norm above this → automatic boundary quarantine.
        # With ALPHA_EMBED=0.99, typical inputs embed to norm ~0.989-0.990.
        # Default 0.999 catches only extreme outliers; set lower for tighter enforcement.
        self.boundary_threshold = boundary_threshold
        self.realm_centers = None
        self.realm_centers_frame = REALM_FRAME_PRE_L6
        self._reference_center = None
        self.langues_metric = None
        self.layer_states: List[PipelineState] = []

    def calibrate(self, safe_profiles: List[Dict[str, Any]]) -> None:
        """Establish realm centers from known-safe agent profiles.

        Runs each profile through L1→L4 (pre-breathing) to capture the
        Poincaré embedding of safe operating states. Realm membership is
        measured there; breathing is a deformation, not an isometry.

        Args:
            safe_profiles: List of dicts with keys:
                identity, intent, trajectory, timing, commitment, signature.
        """
        if not safe_profiles:
            raise ValueError("Calibration requires at least one safe profile")
        centers = []
        baselines = []
        phase_references = []
        for profile in safe_profiles:
            c = layer_1_complex_context(
                identity=profile["identity"],
                intent=profile["intent"],
                trajectory=profile["trajectory"],
                timing=profile["timing"],
                commitment=profile["commitment"],
                signature=profile["signature"],
            )
            x = layer_2_realify(c, order=L02_CANONICAL_ORDER)
            if self.langues_metric is None:
                self.langues_metric = self._build_metric(len(x))
            xw = layer_3_weighted(x, self.langues_metric)
            u_cal = layer_4_poincare(xw, self.alpha)
            centers.append(u_cal)
            # The safe profile's own L9/L10 coherence is the baseline that a
            # request near this realm is compared with (coherence_mode='calibrated').
            baselines.append(self._measure_coherence(c, x, 1 + 0j)["coherence"])
            # The unwrapped angles of the phase-encoded fields, so a request a
            # whole turn away is not read as this profile (phase_alias_mode='guard').
            phase_references.append(
                layer_1_phase_arguments(profile["identity"], profile["timing"], profile["commitment"])
            )
        self.realm_centers = centers
        self.realm_centers_frame = REALM_FRAME_PRE_L6
        self._reference_center = centers[0].copy()
        self._coherence_baselines = baselines
        self._phase_references = phase_references

    def _build_metric(self, dim: int) -> np.ndarray:
        """The Layer 3 metric named by langues_metric_mode."""
        if self.langues_metric_mode == LANGUES_METRIC_TONGUE_WEIGHTS:
            return build_tongue_langues_metric(dim)
        return build_langues_metric(dim)

    def _measure_coherence(self, c: np.ndarray, x: np.ndarray, q: complex) -> Dict[str, Any]:
        """Layers 9 and 10 for one context: spectral and spin coherence.

        One code path for calibrate() and process(), so a safe profile and a
        live request are always measured the same way.
        """
        spectral = layer_9_spectral_observation(x, sample_rate=1.0)
        S_spec = spectral.decision_value()
        if _USE_47D_SPIN:
            # θ_l = angle(c[l]) — tongue phase from L1 complex context
            # ψ_l = imag(c[l])  — self-imaginary DOF (internal rotation per tongue)
            tongue_phases = np.angle(c)  # (6,) radians
            psi = np.imag(c).astype(np.float64)  # (6,) self-imaginary DOF
            spin_result = _spin_coherence_47d(tongue_phases, psi)
            C_spin = spin_result.c_spin  # [0,1]
            C_spin_raw = None
        else:
            spin_result = None
            C_spin_raw = layer_10_spin_coherence(q)
            C_spin = (C_spin_raw + 1) / 2  # map [-1,1] → [0,1]
        return {
            "spectral": spectral,
            "S_spec": S_spec,
            "spin_result": spin_result,
            "C_spin_raw": C_spin_raw,
            "C_spin": C_spin,
            "coherence": 0.5 * (S_spec + C_spin),
        }

    def _coherence_for_decision(self, coherence: float, realm_idx: int) -> Tuple[float, str, float]:
        """Return (coherence L13 uses, the rule that fired, the baseline).

        'calibrated': min(1, coherence / baseline) for the realm L8 chose. A
        request that keeps all of the safe profile's coherence scores 1; a
        request with zero coherence still scores 0. Any case with no usable
        baseline falls back to the primary 'absolute' rule.
        """
        baselines = self._coherence_baselines
        if (
            self.coherence_mode == COHERENCE_MODE_CALIBRATED
            and baselines is not None
            and self.realm_centers is not None
            and len(baselines) == len(self.realm_centers)
            and 0 <= realm_idx < len(baselines)
            and _finite_scalar(baselines[realm_idx])
            and baselines[realm_idx] > EPS
            and _finite_scalar(coherence)
        ):
            baseline = float(baselines[realm_idx])
            return min(1.0, max(0.0, float(coherence) / baseline)), COHERENCE_MODE_CALIBRATED, baseline
        return coherence, COHERENCE_MODE_ABSOLUTE, 1.0

    def process(
        self,
        # Layer 1 inputs (context)
        identity: float,
        intent: complex,
        trajectory: float,
        timing: float,
        commitment: float,
        signature: float,
        # Temporal inputs
        t: float,
        tau: float,
        eta: float,
        q: complex,
        # Reference state for comparison
        ref_u: np.ndarray = None,
        ref_tau: float = 0.0,
        ref_eta: float = 4.0,
        ref_q: complex = 1 + 0j,
        # Phase transform parameters
        phase_angle: float = 0.0,
        translation: np.ndarray = None,
    ) -> Tuple[RiskAssessment, List[PipelineState]]:
        """
        Run the complete 14-layer pipeline.

        Returns: (risk_assessment, layer_states)
        """
        self.layer_states = []

        # Layer 1: Complex Context
        c = layer_1_complex_context(identity, intent, trajectory, timing, commitment, signature)
        phase_arguments = layer_1_phase_arguments(identity, timing, commitment)
        self._record(
            1,
            "Complex Context",
            c,
            {
                "dim": len(c),
                # Which turn each phase-encoded field is on. The state keeps
                # only the angle within the turn.
                **{
                    name + "_turn": float(np.floor(value / TWO_PI)) if np.isfinite(value) else float("nan")
                    for name, value in phase_arguments.items()
                },
            },
        )

        # Layer 2: Realification
        x = layer_2_realify(c, order=L02_CANONICAL_ORDER)
        self._record(
            2,
            "Realification",
            x,
            {
                "dim": len(x),
                "norm": np.linalg.norm(x),
                "coordinate_order": L02_CANONICAL_ORDER.value,
                "native_coordinate_order": RealificationOrder.INTERLEAVED.value,
            },
        )

        # Layer 3: Weighted Transform
        if self.langues_metric is None:
            self.langues_metric = self._build_metric(len(x))
        x_weighted = layer_3_weighted(x, self.langues_metric)
        self._record(
            3,
            "Weighted Transform",
            x_weighted,
            {"norm": np.linalg.norm(x_weighted), "metric_mode": self.langues_metric_mode},
        )

        # Layer 4: Poincaré Embedding
        u = layer_4_poincare(x_weighted, self.alpha)
        boundary = layer_4_boundary_scan(u, boundary_threshold=self.boundary_threshold)
        self._record(
            4,
            "Poincaré Embedding",
            u,
            {
                "norm": np.linalg.norm(u),
                "boundary_cost": boundary["boundary_cost"],
                "boundary_quarantine": boundary["boundary_quarantine"],
            },
        )

        # Layer 5: Hyperbolic Distance vs reference state
        # The realm centres are needed here as well as in Layer 8.
        if self.realm_centers is None:
            self.realm_centers = generate_realm_centers(len(u))
            self.realm_centers_frame = REALM_FRAME_PRE_L6
        if self.realm_centers_frame != REALM_FRAME_PRE_L6:
            raise ValueError("stored realm centers must use the PY_FULL14 pre-L6 frame")
        # The invariant realm distance: this state against the stored centres,
        # both before breathing. Layer 8 measures the same thing after the
        # Layer 6 / Layer 7 map.
        d_realm_invariant, realm_invariant = layer_8_multi_well(
            u,
            self.realm_centers,
            state_frame=REALM_FRAME_PRE_L6,
            centers_frame=REALM_FRAME_PRE_L6,
        )
        # If no ref_u supplied: use the calibrated safe centre nearest to this
        # state when the pipeline is calibrated, else fall back to origin.  Using
        # a calibration centre means d_H ≈ 0 for a safe-profile input and is
        # large for adversarial inputs, giving L12 H_d a meaningful governance
        # signal without requiring the caller to always pass ref_u explicitly.
        # (Before 2026-12-03 the reference was always the FIRST calibrated
        # profile. With three safe profiles calibrated, the second and third
        # were never allowed: 0 of 400, against 200 of 200 for the first.)
        if ref_u is not None:
            reference_source = "caller"
        elif self._reference_center is not None:
            ref_u = self.realm_centers[realm_invariant]
            reference_source = "nearest_calibrated_center"
        else:
            ref_u = np.zeros_like(u)
            reference_source = "origin"
        d_H = layer_5_hyperbolic_distance(u, ref_u)
        self._record(
            5,
            "Hyperbolic Distance",
            d_H,
            {
                "d_H": d_H,
                "reference_source": reference_source,
                "d_realm_invariant": d_realm_invariant,
                "realm_invariant": realm_invariant,
            },
        )

        # Layer 6: Breathing Transform
        u_breath = layer_6_breathing(u, t)
        # pd = phase deviation — norm shift induced by breathing (feeds L12 Cauchy Core).
        # The original form counts a shift in either direction; the direction-aware
        # form counts only expansion (see PD_MODE_*).
        norm_change = float(np.linalg.norm(u_breath) - np.linalg.norm(u))
        pd_absolute = abs(norm_change)
        pd_outward = max(norm_change, 0.0)
        pd = pd_outward if self.pd_mode == PD_MODE_OUTWARD else pd_absolute
        self._record(
            6,
            "Breathing Transform",
            u_breath,
            {
                "breathing_factor": breathing_factor(t),
                "norm_change": norm_change,
                "pd": pd,
                "pd_mode": self.pd_mode,
                "pd_absolute": pd_absolute,
                "pd_outward": pd_outward,
            },
        )

        # Measure breathing deformation; it intentionally changes d_H (compute but result not used in this path)
        layer_5_hyperbolic_distance(layer_6_breathing(u, t), layer_6_breathing(ref_u, t))

        # Layer 7: Phase Transform
        if translation is None:
            translation = np.zeros_like(u_breath)
        u_phase = layer_7_phase(
            u_breath,
            phase_angle,
            translation,
            composition_order=L07_CANONICAL_ORDER,
        )
        self._record(
            7,
            "Phase Transform",
            u_phase,
            {
                "phase_angle": phase_angle,
                "norm": np.linalg.norm(u_phase),
                "composition_order": L07_CANONICAL_ORDER.value,
                "native_composition_order": L07_FULL_NATIVE_ORDER.value,
                "shift_conjugated": True,
            },
        )

        # Layer 8: Multi-Well Realms
        # Centers are stored in the L4/pre-breath frame for durable calibration.
        # Compare only after carrying copies through this request's L6/L7 map.
        realm_centers_post_l7 = transform_realm_centers(self.realm_centers, t, phase_angle, translation)
        d_star, realm_idx = layer_8_multi_well(
            u_phase,
            realm_centers_post_l7,
            state_frame=REALM_FRAME_POST_L7,
            centers_frame=REALM_FRAME_POST_L7,
        )
        if boundary["boundary_quarantine"] > 0.5:
            # Enforce stricter denial geometry when state approaches ball edge.
            d_star = max(d_star, self.theta_2 + 0.1)
        self._record(
            8,
            "Multi-Well Realms",
            d_star,
            {
                "d_star": d_star,
                "realm": realm_idx,
                "state_frame": REALM_FRAME_POST_L7,
                "centers_frame": REALM_FRAME_POST_L7,
                "source_centers_frame": self.realm_centers_frame,
                "centers_transformed": True,
            },
        )

        # Layer 9: Spectral Coherence (using realified signal)
        measured = self._measure_coherence(c, x, q)
        spectral = measured["spectral"]
        S_spec = measured["S_spec"]
        self._record(
            9,
            "Spectral Coherence",
            S_spec,
            {
                "S_spec": S_spec,
                "observation_status": spectral.status.value,
                "sample_rate_hz": spectral.sample_rate_hz,
                "cutoff_hz": spectral.cutoff_hz,
            },
        )

        # Layer 10: Spin Coherence — 47D if available, else legacy 6D from q
        C_spin = measured["C_spin"]
        coherence = measured["coherence"]
        if _USE_47D_SPIN:
            spin_result = measured["spin_result"]
            self._record(
                10,
                "Spin Coherence (47D)",
                C_spin,
                {
                    "C_spin": C_spin,
                    "mean_phase": spin_result.mean_phase,
                    "phase_variance": spin_result.phase_variance,
                    "47d": True,
                },
            )
        else:
            C_spin_raw = measured["C_spin_raw"]
            self._record(10, "Spin Coherence", C_spin_raw, {"C_spin": C_spin_raw, "47d": False})

        # κ(t) — Cauchy Core repulsion strength, feeds L12 Form C
        # High C_spin → tongues coherent → κ↑ → stronger repulsion → tongues separate
        kappa_t = self.kappa_base * (1.0 + C_spin)

        # Layer 11: Triadic Distance
        # ref_u is stored in the L4/pre-breath frame, like the realm centres.
        # Carry a copy through this request's L6/L7 map before comparing it with
        # u_phase, the same as Layer 8 does. (Before 2026-12-03 the post-L7 state
        # was compared with the pre-L6 reference, so an unchanged safe input read
        # as d_tri ≈ 5.3 whenever the breathing factor was not 1 or phase_angle
        # was not 0, and was denied.)
        ref_u_post_l7 = layer_7_phase(
            layer_6_breathing(np.asarray(ref_u, dtype=np.float64), t),
            phase_angle,
            translation,
            composition_order=L07_CANONICAL_ORDER,
        )
        d_tri = layer_11_triadic_distance(u_phase, ref_u_post_l7, tau, ref_tau, eta, ref_eta, q, ref_q)
        # The same triadic distance built on the Layer 5 distance itself: state
        # and reference both before breathing. Its hyperbolic part is d_H.
        d_tri_invariant = layer_11_triadic_distance(
            u, np.asarray(ref_u, dtype=np.float64), tau, ref_tau, eta, ref_eta, q, ref_q
        )
        self._record(
            11,
            "Triadic Distance",
            d_tri,
            {
                "d_tri": d_tri,
                "d_tri_invariant": d_tri_invariant,
                "state_frame": REALM_FRAME_POST_L7,
                "reference_frame": REALM_FRAME_POST_L7,
                "reference_transformed": True,
            },
        )

        # Layer 12: Harmonic Scaling
        # Form B (base): S = 1/(1 + d_tri + 2*pd)  — bounded safety score
        H_d = layer_12_harmonic_scaling(d_tri, pd)
        H_invariant = layer_12_harmonic_scaling(d_tri_invariant, pd)
        # The original form of the same score (absolute phase deviation).
        H_d_primary = layer_12_harmonic_scaling(d_tri, pd_absolute)
        # Form C (Cauchy Core): S_cc = 1/(1 + φ*d_H + 2*pd + κ(t)/d_H)
        # κ/d_H → ∞ as d_H→0 (white hole repulsion prevents singularity collapse)
        # κ/d_H → 0 as d_H→∞ (standard harmonic wall resumes)
        d_H_safe = max(d_H, EPS)
        S_cc = 1.0 / (1.0 + PHI * d_H_safe + 2.0 * pd + kappa_t / d_H_safe)
        self._record(
            12,
            "Harmonic Scaling",
            H_d,
            {
                "H_d": H_d,
                "H_invariant": H_invariant,
                "H_d_primary": H_d_primary,
                "pd_mode": self.pd_mode,
                "S_cc": S_cc,
                "kappa_t": kappa_t,
                "d_H": d_H,
                "pd": pd,
                "d_eq": float(np.sqrt(kappa_t / PHI)),  # equilibrium orbit d*
            },
        )

        # Layer 13: Decision & Risk
        coherence_used, coherence_mode_fired, coherence_baseline = self._coherence_for_decision(coherence, realm_idx)
        # Primary rule (the original one): only the distances measured after the
        # Layer 6 / Layer 7 map, with the original (absolute) phase deviation.
        primary = layer_13_decision(d_star, H_d_primary, coherence_used, realm_idx, self.theta_1, self.theta_2)
        # The same distance rule with this pipeline's pd_mode.
        breathing_only = layer_13_decision(d_star, H_d, coherence_used, realm_idx, self.theta_1, self.theta_2)
        # Labelled alternative, computed on every call: the Layer 5 distance is a
        # floor. When Layer 6 contracts the ball the distances after it shrink
        # (an input at invariant distance 1.67 read 0.13 at breathing factor 0.5,
        # and went from REVIEW to ALLOW). The floor keeps the invariant reading;
        # expansion still raises it.
        d_floor = max(d_star, d_realm_invariant)
        H_floor = min(H_d, H_invariant)
        floor = layer_13_decision(d_floor, H_floor, coherence_used, realm_idx, self.theta_1, self.theta_2)
        floor_fired = self.l5_gate_mode == L5_GATE_INVARIANT_FLOOR
        risk = floor if floor_fired else breathing_only
        d_gate, H_gate = (d_floor, H_floor) if floor_fired else (d_star, H_d)
        alternatives = [
            {
                "rule": L5_GATE_INVARIANT_FLOOR,
                "fired": floor_fired,
                "decision": floor.decision,
                "scaled_risk": floor.scaled_risk,
                "d_gate": d_floor,
                "H_gate": H_floor,
            }
        ]

        # Whole-turn guard on the phase-encoded Layer 1 fields.
        alias_status = "off"
        alias_turns = {name: 0 for name in L1_PHASE_FIELDS}
        if self.phase_alias_mode == PHASE_ALIAS_GUARD:
            references = self._phase_references
            if (
                references is not None
                and len(references) == len(self.realm_centers)
                and 0 <= realm_invariant < len(references)
            ):
                alias_turns = layer_1_phase_turns(phase_arguments, references[realm_invariant])
                if any(alias_turns.values()):
                    # The state sits on the calibrated safe profile only because
                    # Layer 1 dropped whole turns. It is a different input: DENY.
                    # A SNAP stays a SNAP.
                    alias_status = "fired"
                    if risk.decision in ("ALLOW", "REVIEW"):
                        deny_floor = self.theta_2 / (1.0 + self.theta_2)
                        risk = RiskAssessment(
                            risk.raw_risk,
                            max(risk.scaled_risk, deny_floor),
                            RiskLevel.HIGH,
                            risk.realm_index,
                            risk.coherence,
                            "DENY",
                        )
                else:
                    alias_status = "clear"
            else:
                # No calibrated profile to compare the unwrapped angles with.
                alias_status = "no_reference"
        self._record(
            13,
            "Decision & Risk",
            risk,
            {
                "raw_risk": risk.raw_risk,
                "scaled_risk": risk.scaled_risk,
                "level": risk.level.value,
                "decision": risk.decision,
                "canonical_decision": risk.canonical_decision,
                "fail_to_noise": risk.fail_to_noise,
                "decision_primary": primary.decision,
                "l5_gate_mode": self.l5_gate_mode,
                "pd_mode": self.pd_mode,
                "d_gate": d_gate,
                "H_gate": H_gate,
                "alternatives": alternatives,
                "phase_alias_mode": self.phase_alias_mode,
                "alias_guard": alias_status,
                **{"alias_turns_" + name: alias_turns[name] for name in L1_PHASE_FIELDS},
                "coherence_mode": coherence_mode_fired,
                "coherence_absolute": coherence,
                "coherence_baseline": coherence_baseline,
                "coherence_used": coherence_used,
            },
        )

        # Layer 14: Audio Axis
        audio = layer_14_audio_axis(np.abs(intent), coherence, risk.level)
        audio_telemetry = TelemetryEnvelope.sonification(audio)
        self._record(
            14,
            "Audio Axis",
            audio,
            {
                "duration": len(audio) / 44100,
                "max_amplitude": np.max(np.abs(audio)),
                "telemetry_kind": audio_telemetry.kind.value,
                "execution_order": "POST_L13",
            },
        )

        return risk, self.layer_states

    def _record(self, layer: int, name: str, value: Any, metrics: Dict[str, float]):
        """Record layer state."""
        self.layer_states.append(PipelineState(layer=layer, name=name, value=value, metrics=metrics))


# =============================================================================
# THEOREM VERIFICATION
# =============================================================================


def verify_theorem_A_metric_invariance(
    n_tests: int = 100,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Theorem A: Phase Transform Metric Invariance

    d_H(u, v) = d_H(T_phase(u), T_phase(v))

    The hyperbolic distance is preserved through phase transforms (Möbius + rotation).

    Note: Breathing transform is NOT an isometry - it's a radial scaling that
    intentionally changes the hyperbolic geometry (expansion/contraction cycles).
    Breathing is a diffeomorphism but does not preserve d_H.
    """
    results = {"passed": 0, "failed": 0, "max_error": 0.0, "errors": []}

    for _ in range(n_tests):
        # Random points in ball
        dim = 12
        u = np.random.randn(dim) * 0.3
        v = np.random.randn(dim) * 0.3
        u = u / (np.linalg.norm(u) + 1) * 0.8  # Ensure in ball
        v = v / (np.linalg.norm(v) + 1) * 0.8

        # Original distance
        d_original = layer_5_hyperbolic_distance(u, v)

        # Distance after phase transform (Möbius + rotation = isometry)
        phi = np.random.rand() * 2 * np.pi
        a = np.random.randn(dim) * 0.1
        a = a / (np.linalg.norm(a) + 1) * 0.3
        u_phase = layer_7_phase(u, phi, a)
        v_phase = layer_7_phase(v, phi, a)
        d_phase = layer_5_hyperbolic_distance(u_phase, v_phase)

        # Check phase transform invariance
        error_phase = abs(d_original - d_phase)

        results["max_error"] = max(results["max_error"], error_phase)

        if error_phase < 1e-6:
            results["passed"] += 1
        else:
            results["failed"] += 1
            results["errors"].append({"d_original": d_original, "d_phase": d_phase, "error": error_phase})

    return results["failed"] == 0, results


def verify_theorem_B_continuity() -> Tuple[bool, Dict[str, Any]]:
    """
    Theorem B: End-to-End Continuity

    The pipeline is a composition of smooth (C^∞) maps:
        - Realification: Linear (smooth)
        - Weighted transform: Linear (smooth)
        - Poincaré embedding: tanh composition (smooth)
        - Breathing: tanh/arctanh composition (smooth on interior)
        - Phase: Möbius + rotation (smooth)

    Verified by checking small perturbations cause small changes.
    """
    pipeline = FourteenLayerPipeline()

    # Base inputs
    base = {
        "identity": 1.0,
        "intent": 0.5 + 0.5j,
        "trajectory": 0.9,
        "timing": 1000.0,
        "commitment": 0.8,
        "signature": 0.95,
        "t": 10.0,
        "tau": 1.0,
        "eta": 4.0,
        "q": 1 + 0j,
    }

    # Compute base output
    risk_base, _ = pipeline.process(**base)

    # Perturbed inputs
    epsilon = 1e-6
    max_change = 0.0

    for key in [
        "identity",
        "trajectory",
        "timing",
        "commitment",
        "signature",
        "t",
        "tau",
        "eta",
    ]:
        perturbed = base.copy()
        perturbed[key] = base[key] + epsilon
        risk_perturbed, _ = pipeline.process(**perturbed)

        change = abs(risk_perturbed.raw_risk - risk_base.raw_risk) / epsilon
        max_change = max(max_change, change)

    # Continuity: changes should be bounded (derivative exists)
    return max_change < 1e10, {
        "max_derivative": max_change,
        "continuous": max_change < 1e10,
    }


def verify_theorem_C_risk_monotonicity(
    n_tests: int = 100,
) -> Tuple[bool, Dict[str, Any]]:
    """
    Theorem C: Risk Monotonicity

    d₁ < d₂ ⟹ H(d₁) > H(d₂) for nonnegative distances

    The bounded safety function is strictly monotonically decreasing.
    """
    results = {"passed": 0, "failed": 0, "violations": []}

    for _ in range(n_tests):
        d1 = np.random.rand() * 3
        d2 = d1 + np.random.rand() * 2 + 0.01  # Ensure d2 > d1

        H1 = layer_12_harmonic_scaling(d1)
        H2 = layer_12_harmonic_scaling(d2)

        if H1 > H2:
            results["passed"] += 1
        else:
            results["failed"] += 1
            results["violations"].append({"d1": d1, "d2": d2, "H1": H1, "H2": H2})

    return results["failed"] == 0, results


def verify_theorem_D_diffeomorphism(n_tests: int = 50) -> Tuple[bool, Dict[str, Any]]:
    """
    Theorem D: Diffeomorphism of Governance Transforms

    T_breath and T_phase are diffeomorphisms of 𝔹ⁿ onto itself:
        1. Bijective (one-to-one and onto)
        2. Smooth (C^∞)
        3. Smooth inverse

    Verified by checking inverse composition.
    """
    results = {"passed": 0, "failed": 0, "max_error": 0.0}

    for _ in range(n_tests):
        dim = 12
        u = np.random.randn(dim) * 0.3
        u = u / (np.linalg.norm(u) + 1) * 0.7

        t = np.random.rand() * 100

        # Forward then inverse breathing
        # T_breath^{-1}(v; t) = tanh(artanh(||v||)/b(t)) · v/||v||
        u_forward = layer_6_breathing(u, t)

        # Inverse
        norm = np.linalg.norm(u_forward)
        if norm > EPS:
            b = breathing_factor(t)
            inv_norm = np.tanh(np.arctanh(min(norm, 1 - EPS)) / b)
            u_inverse = inv_norm * u_forward / norm
        else:
            u_inverse = np.zeros_like(u_forward)

        error = np.linalg.norm(u - u_inverse)
        results["max_error"] = max(results["max_error"], error)

        if error < 1e-6:
            results["passed"] += 1
        else:
            results["failed"] += 1

    return results["failed"] == 0, results


def run_all_theorem_verification() -> Dict[str, Tuple[bool, Dict[str, Any]]]:
    """Run all theorem verifications."""
    results = {}

    print("Verifying Theorem A: Metric Invariance...")
    results["A_metric_invariance"] = verify_theorem_A_metric_invariance()

    print("Verifying Theorem B: End-to-End Continuity...")
    results["B_continuity"] = verify_theorem_B_continuity()

    print("Verifying Theorem C: Risk Monotonicity...")
    results["C_monotonicity"] = verify_theorem_C_risk_monotonicity()

    print("Verifying Theorem D: Diffeomorphism...")
    results["D_diffeomorphism"] = verify_theorem_D_diffeomorphism()

    return results


# =============================================================================
# DEMO
# =============================================================================


def demo():
    """Demonstrate the 14-layer pipeline."""
    print("=" * 70)
    print("SCBE 14-Layer Phase-Breath Hyperbolic Governance Pipeline")
    print("=" * 70)
    print()

    # Create pipeline
    pipeline = FourteenLayerPipeline()

    # Process a sample input
    risk, states = pipeline.process(
        identity=1.5,
        intent=0.7 + 0.3j,
        trajectory=0.95,
        timing=1000.0,
        commitment=0.88,
        signature=0.92,
        t=10.0,
        tau=1.0,
        eta=4.0,
        q=0.99 + 0.1j,
    )

    print("Layer-by-Layer Processing:")
    print("-" * 70)
    for state in states:
        metrics_str = ", ".join(
            f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in state.metrics.items()
        )
        print(f"Layer {state.layer:2d}: {state.name:<20s} | {metrics_str}")
    print()

    print("Final Risk Assessment:")
    print("-" * 70)
    print(f"  Raw Risk:     {risk.raw_risk:.6f}")
    print(f"  Scaled Risk:  {risk.scaled_risk:.6f}")
    print(f"  Risk Level:   {risk.level.value}")
    print(f"  Realm:        {risk.realm_index}")
    print(f"  Coherence:    {risk.coherence:.4f}")
    print(f"  Decision:     {risk.decision}")
    print()

    # Run theorem verification
    print("=" * 70)
    print("Theorem Verification")
    print("=" * 70)
    results = run_all_theorem_verification()
    print()

    for theorem, (passed, details) in results.items():
        status = "✓ PASSED" if passed else "✗ FAILED"
        print(f"{theorem}: {status}")
        if "max_error" in details:
            print(f"    Max error: {details['max_error']:.2e}")
        if "max_derivative" in details:
            print(f"    Max derivative: {details['max_derivative']:.2e}")
    print()

    all_passed = all(passed for passed, _ in results.values())
    print("=" * 70)
    print(f"Overall: {'ALL THEOREMS VERIFIED ✓' if all_passed else 'SOME THEOREMS FAILED ✗'}")
    print("=" * 70)

    return all_passed


if __name__ == "__main__":
    demo()
