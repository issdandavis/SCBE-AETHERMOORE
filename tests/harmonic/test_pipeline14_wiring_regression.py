"""
test_pipeline14_wiring_regression.py
Regression tests for the two Python wiring defects found by the 2026-12-03 layer check.

Both made the pipeline refuse its own calibrated safe input:

  1. Layer 11 compared the state after Layer 6 / Layer 7 with a reference from
     before Layer 6. An unchanged safe input read as d_tri ~ 5.3 whenever the
     breathing factor was not 1 or the phase angle was not 0, and was denied.
  2. Layer 13 read the Layer 9 / Layer 10 coherence of the input's own numbers.
     Only 6.9% of 12,000 self-calibrated safe profiles reached ALLOW.

Every test in the first three sections failed before the fixes. The last
section checks that the fixes did not loosen the gate.
"""

import math
from collections import Counter

import numpy as np
import pytest

from src.symphonic_cipher.scbe_aethermoore.layers.fourteen_layer_pipeline import (
    B_BREATH_MAX,
    B_BREATH_MIN,
    COHERENCE_MODE_ABSOLUTE,
    COHERENCE_MODE_CALIBRATED,
    OMEGA_BREATH,
    REALM_FRAME_POST_L7,
    FourteenLayerPipeline,
    breathing_factor,
)

# The safe profile used by test_pipeline14_governance.py (own coherence 0.752).
_SAFE_PROFILE = dict(
    identity=0.5,
    intent=0.1 + 0.05j,
    trajectory=0.15,
    timing=0.5,
    commitment=0.8,
    signature=0.5,
)

# A safe profile whose own L9/L10 coherence is 0.58, below the 0.667 that the
# absolute rule needs for ALLOW.
_LOW_COHERENCE_SAFE_PROFILE = dict(
    identity=4.8629,
    intent=-0.0856 + 0.502j,
    trajectory=0.6974,
    timing=941.8,
    commitment=6.13,
    signature=0.7611,
)

# Temporal inputs equal to the reference defaults, so nothing but the context differs.
_AT_REFERENCE = dict(tau=0.0, eta=4.0, q=1 + 0j)


def _calibrated(profile, **kwargs):
    pipe = FourteenLayerPipeline(**kwargs)
    pipe.calibrate([profile])
    return pipe


def _layers(states):
    return {s.layer: s for s in states}


def _random_profile(rng):
    return dict(
        identity=float(rng.uniform(0, 2 * math.pi)),
        intent=complex(rng.uniform(-0.7, 0.7), rng.uniform(-0.7, 0.7)),
        trajectory=float(rng.uniform(0, 1)),
        timing=float(rng.uniform(0, 1e4)),
        commitment=float(rng.uniform(0, 2 * math.pi)),
        signature=float(rng.uniform(0, 1)),
    )


# ---------------------------------------------------------------------------
# 1. Layer 11 compares the state and the reference in one frame
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("profile", [_SAFE_PROFILE, _LOW_COHERENCE_SAFE_PROFILE])
def test_unchanged_safe_input_is_allowed_through_the_whole_breathing_cycle(profile):
    """One breathing period is 60 s; the breathing factor runs from 0.5 to 2."""
    pipe = _calibrated(profile)
    decisions = Counter()
    for second in range(60):
        risk, _ = pipe.process(**profile, t=float(second), **_AT_REFERENCE)
        decisions[risk.decision] += 1
    assert decisions == Counter({"ALLOW": 60}), dict(decisions)


@pytest.mark.parametrize("phase_angle", [0.0, 0.5, math.pi / 2, math.pi])
@pytest.mark.parametrize("t", [0.0, 15.0, 45.0])  # breathing factor 1.25, 2.0, 0.5
def test_unchanged_safe_input_has_zero_triadic_distance_in_every_frame(phase_angle, t):
    pipe = _calibrated(_SAFE_PROFILE)
    risk, states = pipe.process(
        **_SAFE_PROFILE,
        t=t,
        phase_angle=phase_angle,
        translation=np.full(12, 0.05),
        **_AT_REFERENCE,
    )
    layer = _layers(states)
    assert layer[11].metrics["d_tri"] == pytest.approx(0.0, abs=1e-6)
    assert layer[8].metrics["d_star"] == pytest.approx(0.0, abs=1e-6)
    assert layer[11].metrics["reference_frame"] == REALM_FRAME_POST_L7
    assert layer[11].metrics["state_frame"] == REALM_FRAME_POST_L7
    assert risk.decision == "ALLOW"


def test_caller_supplied_reference_is_carried_through_the_same_map():
    """A ref_u passed by the caller gets the same L6/L7 map as the state."""
    pipe = _calibrated(_SAFE_PROFILE)
    ref_u = pipe.realm_centers[0].copy()
    _, states = pipe.process(**_SAFE_PROFILE, t=15.0, phase_angle=1.0, ref_u=ref_u, **_AT_REFERENCE)
    assert _layers(states)[11].metrics["d_tri"] == pytest.approx(0.0, abs=1e-6)


def test_a_different_input_still_reads_as_far_under_breathing():
    """The frame fix removes a false distance; it does not remove a real one."""
    pipe = _calibrated(_SAFE_PROFILE)
    other = dict(_SAFE_PROFILE, identity=2.5, commitment=4.0)
    for t in (0.0, 15.0, 45.0):
        risk, states = pipe.process(**other, t=t, **_AT_REFERENCE)
        assert _layers(states)[11].metrics["d_tri"] > 1.0
        assert risk.decision != "ALLOW"


# ---------------------------------------------------------------------------
# 2. Coherence is read against the calibrated safe profile
# ---------------------------------------------------------------------------


def test_calibrated_mode_allows_a_safe_profile_with_low_own_coherence():
    pipe = _calibrated(_LOW_COHERENCE_SAFE_PROFILE)
    risk, states = pipe.process(**_LOW_COHERENCE_SAFE_PROFILE, t=0.0, **_AT_REFERENCE)
    metrics = _layers(states)[13].metrics
    assert risk.decision == "ALLOW"
    assert metrics["coherence_mode"] == COHERENCE_MODE_CALIBRATED
    assert metrics["coherence_absolute"] < 2 / 3  # the absolute rule would not allow it
    assert metrics["coherence_baseline"] == pytest.approx(metrics["coherence_absolute"])
    assert metrics["coherence_used"] == pytest.approx(1.0)


def test_absolute_mode_is_still_available_and_keeps_the_original_rule():
    pipe = _calibrated(_LOW_COHERENCE_SAFE_PROFILE, coherence_mode=COHERENCE_MODE_ABSOLUTE)
    risk, states = pipe.process(**_LOW_COHERENCE_SAFE_PROFILE, t=0.0, **_AT_REFERENCE)
    metrics = _layers(states)[13].metrics
    assert metrics["coherence_mode"] == COHERENCE_MODE_ABSOLUTE
    assert metrics["coherence_used"] == pytest.approx(metrics["coherence_absolute"])
    assert risk.coherence == pytest.approx(metrics["coherence_absolute"])
    assert risk.decision == "REVIEW"


def test_uncalibrated_pipeline_always_uses_the_absolute_rule():
    pipe = FourteenLayerPipeline()
    _, states = pipe.process(**_SAFE_PROFILE, t=0.0, **_AT_REFERENCE)
    metrics = _layers(states)[13].metrics
    assert metrics["coherence_mode"] == COHERENCE_MODE_ABSOLUTE
    assert metrics["coherence_baseline"] == 1.0


def test_hand_set_realm_centres_fall_back_to_the_absolute_rule():
    """Baselines belong to calibrate(); centres set another way have none."""
    pipe = _calibrated(_SAFE_PROFILE)
    pipe.realm_centers = [pipe.realm_centers[0], pipe.realm_centers[0] * 0.5]
    _, states = pipe.process(**_SAFE_PROFILE, t=0.0, **_AT_REFERENCE)
    assert _layers(states)[13].metrics["coherence_mode"] == COHERENCE_MODE_ABSOLUTE


def test_unknown_coherence_mode_is_refused():
    with pytest.raises(ValueError):
        FourteenLayerPipeline(coherence_mode="relative")


def test_relative_coherence_is_monotone_capped_and_zero_stays_zero():
    pipe = _calibrated(_SAFE_PROFILE)
    baseline = pipe._coherence_baselines[0]
    used = [pipe._coherence_for_decision(c, 0)[0] for c in np.linspace(0.0, 1.0, 101)]
    assert used[0] == 0.0
    assert all(b >= a for a, b in zip(used, used[1:]))
    assert max(used) == 1.0
    assert pipe._coherence_for_decision(baseline, 0)[0] == pytest.approx(1.0)
    assert pipe._coherence_for_decision(baseline / 2, 0)[0] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 3. Many safe profiles, each calibrated on itself
# ---------------------------------------------------------------------------


def test_every_self_calibrated_safe_profile_is_allowed_at_neutral_breathing():
    """Breathing factor 1: no layer moves the state, so every safe profile is ALLOW."""
    t_neutral = (math.asin((1.0 - B_BREATH_MIN) * 2 / (B_BREATH_MAX - B_BREATH_MIN) - 1.0) / OMEGA_BREATH) % 60
    assert breathing_factor(t_neutral) == pytest.approx(1.0)
    rng = np.random.default_rng(20261203)
    decisions = Counter()
    for _ in range(300):
        profile = _random_profile(rng)
        risk, _ = _calibrated(profile).process(**profile, t=t_neutral, **_AT_REFERENCE)
        decisions[risk.decision] += 1
    assert decisions == Counter({"ALLOW": 300}), dict(decisions)


def test_unchanged_safe_profiles_are_never_denied_at_any_breathing_phase():
    """At a random time the only thing that can raise risk is the breathing term.

    pd (the state's own radial shift under breathing) feeds Layer 12 by design.
    Near the deepest contraction (factor ~0.5) it can lift a safe profile whose
    embedding is well inside the ball to REVIEW. It never reaches DENY, and the
    distance and coherence terms stay at zero and one.
    """
    rng = np.random.default_rng(20261203)
    decisions = Counter()
    for _ in range(300):
        profile = _random_profile(rng)
        t = float(rng.uniform(0, 60))
        risk, states = _calibrated(profile).process(**profile, t=t, **_AT_REFERENCE)
        layer = _layers(states)
        decisions[risk.decision] += 1
        assert layer[11].metrics["d_tri"] == pytest.approx(0.0, abs=1e-6)
        assert layer[13].metrics["coherence_used"] == pytest.approx(1.0)
        if risk.decision != "ALLOW":
            assert risk.decision == "REVIEW"
            assert breathing_factor(t) < 0.6
            assert layer[12].metrics["pd"] > 0.25
    assert decisions["ALLOW"] >= 285, dict(decisions)


# ---------------------------------------------------------------------------
# 4. The fixes did not loosen the gate
# ---------------------------------------------------------------------------


def test_unrelated_inputs_are_never_allowed_by_a_calibrated_pipeline():
    rng = np.random.default_rng(7)
    pipe = _calibrated(_SAFE_PROFILE)
    decisions = Counter()
    for _ in range(300):
        risk, _ = pipe.process(**_random_profile(rng), t=float(rng.uniform(0, 60)), **_AT_REFERENCE)
        decisions[risk.decision] += 1
    assert decisions["ALLOW"] == 0, dict(decisions)
    assert decisions["DENY"] + decisions["SNAP"] >= 290, dict(decisions)


def test_uncalibrated_random_inputs_are_never_allowed():
    rng = np.random.default_rng(11)
    pipe = FourteenLayerPipeline()
    decisions = Counter()
    for _ in range(300):
        risk, _ = pipe.process(**_random_profile(rng), t=float(rng.uniform(0, 60)), **_AT_REFERENCE)
        decisions[risk.decision] += 1
    assert decisions["ALLOW"] == 0, dict(decisions)


def test_time_and_entropy_drift_still_block_a_safe_context():
    """Layer 11's other terms are unchanged: a large tau or eta gap is not ALLOW."""
    pipe = _calibrated(_SAFE_PROFILE)
    late, _ = pipe.process(**_SAFE_PROFILE, t=0.0, tau=5.0, eta=4.0, q=1 + 0j)
    noisy, _ = pipe.process(**_SAFE_PROFILE, t=0.0, tau=0.0, eta=0.5, q=1 + 0j)
    assert late.decision == "DENY"
    assert noisy.decision == "DENY"
