"""
test_pipeline14_open_items.py
Regression tests for the items left open by the 2026-12-03 layer check, in the
Python pipeline, and for one defect found while closing them.

  - Multi-profile calibration: Layer 5 and Layer 11 always compared a request
    with the FIRST calibrated safe profile. With three profiles calibrated the
    second and third were never allowed (0 of 400; the first, 200 of 200).
  - Layer 5: its distance was recorded and never read by the decision. It is now
    a labelled alternative (the invariant floor), computed on every call. The
    default stays the rule the specification states: a breathing factor above 1
    is stricter and one below 1 is looser.
  - Layer 12: the phase deviation counted a norm shift in either direction, so
    deep contraction added risk (the safe input itself read REVIEW at breathing
    factor 0.5 in 22 of 150 cases). The direction-aware form is the default; the
    original form is selectable and its decision is recorded.
  - Layer 1: identity, timing and commitment are kept as angles. A request a
    whole number of turns away from the safe value was read as the safe value
    (1,200 of 1,200 allowed; identity 44, 333 and 710 passed as identity 0).
  - Layer 3: the metric did not use the six tongue weights.
  - Layer 13: labels differed between implementations with no stated mapping.

Each mode keeps the original rule selectable, and the layer record names the
rule that fired.
"""

import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from src.symphonic_cipher.scbe_aethermoore.layer_contracts import (
    CANONICAL_DECISIONS,
    DECISION_CANONICAL_TIER,
    canonical_decision,
    decision_is_fail_to_noise,
)
from src.symphonic_cipher.scbe_aethermoore.layers.fourteen_layer_pipeline import (
    L5_GATE_BREATHING_ONLY,
    L5_GATE_INVARIANT_FLOOR,
    LANGUES_METRIC_PHI_DECAY,
    LANGUES_METRIC_TONGUE_WEIGHTS,
    PD_MODE_ABSOLUTE,
    PD_MODE_OUTWARD,
    PHASE_ALIAS_GUARD,
    PHASE_ALIAS_WRAP,
    PHI,
    TONGUE_NAMES,
    TONGUE_WEIGHTS,
    FourteenLayerPipeline,
    RiskAssessment,
    RiskLevel,
    build_langues_metric,
    build_tongue_langues_metric,
    layer_1_phase_arguments,
    layer_1_phase_turns,
    layer_3_weighted,
)

FIXTURES = Path(__file__).resolve().parents[1] / "cross-language" / "fixtures"
AT_REFERENCE = dict(tau=0.0, eta=4.0, q=1 + 0j)
# The time at which the breathing factor is exactly 1.
T_NEUTRAL = (math.asin(-1 / 3) % (2 * math.pi)) / (2 * math.pi / 60)
T_CONTRACTED = 45.0  # breathing factor 0.5
T_EXPANDED = 15.0  # breathing factor 2.0
STRICTNESS = {"ALLOW": 0, "REVIEW": 1, "DENY": 2, "SNAP": 3}
ONE_TURN = {"identity": 2 * math.pi, "commitment": 2 * math.pi, "timing": 2 * math.pi / 0.001}
T_HALF_CONTRACTED = (math.asin(-2 / 3) % (2 * math.pi)) / (2 * math.pi / 60)  # breathing factor 0.75
FLOOR = dict(l5_gate_mode=L5_GATE_INVARIANT_FLOOR)
ORIGINAL = dict(
    l5_gate_mode=L5_GATE_BREATHING_ONLY,
    pd_mode=PD_MODE_ABSOLUTE,
    phase_alias_mode=PHASE_ALIAS_WRAP,
    langues_metric_mode=LANGUES_METRIC_PHI_DECAY,
)


def _random_profile(rng):
    return dict(
        identity=float(rng.uniform(0, 2 * math.pi)),
        intent=complex(rng.uniform(-0.7, 0.7), rng.uniform(-0.7, 0.7)),
        trajectory=float(rng.uniform(0, 1)),
        timing=float(rng.uniform(0, 6000)),
        commitment=float(rng.uniform(0, 2 * math.pi)),
        signature=float(rng.uniform(0, 1)),
    )


def _run(pipe, profile, t=T_NEUTRAL):
    risk, states = pipe.process(t=t, **profile, **AT_REFERENCE)
    return risk, {s.layer: s for s in states}


def _calibrated(profiles, **kwargs):
    pipe = FourteenLayerPipeline(**kwargs)
    pipe.calibrate(profiles)
    return pipe


# =============================================================================
# Multi-profile calibration
# =============================================================================


@pytest.mark.parametrize("metric", [LANGUES_METRIC_TONGUE_WEIGHTS, LANGUES_METRIC_PHI_DECAY])
def test_every_calibrated_safe_profile_is_allowed_not_only_the_first(metric):
    rng = np.random.default_rng(31)
    for _ in range(60):
        profiles = [_random_profile(rng) for _ in range(3)]
        pipe = _calibrated(profiles, langues_metric_mode=metric)
        for index, profile in enumerate(profiles):
            risk, layers = _run(pipe, profile)
            assert risk.decision == "ALLOW", (index, risk)
            assert layers[5].metrics["reference_source"] == "nearest_calibrated_center"
            assert layers[5].metrics["realm_invariant"] == index
            assert layers[5].metrics["d_H"] == pytest.approx(0.0, abs=1e-9)


def test_the_reference_is_named_in_the_layer_5_record():
    profile = _random_profile(np.random.default_rng(32))
    uncalibrated = FourteenLayerPipeline()
    _, layers = _run(uncalibrated, profile)
    assert layers[5].metrics["reference_source"] == "origin"

    pipe = _calibrated([profile])
    _, layers = _run(pipe, profile)
    assert layers[5].metrics["reference_source"] == "nearest_calibrated_center"

    risk, states = pipe.process(t=T_NEUTRAL, ref_u=pipe.realm_centers[0], **profile, **AT_REFERENCE)
    assert {s.layer: s for s in states}[5].metrics["reference_source"] == "caller"
    assert risk.decision == "ALLOW"


# =============================================================================
# Layers 5, 6 and 12: breathing, phase deviation, and the invariant floor
# =============================================================================


def _changed(rng, profile):
    changed = dict(profile)
    changed["identity"] += float(rng.normal(0, 0.15))
    changed["trajectory"] += float(rng.normal(0, 0.05))
    return changed


@pytest.mark.parametrize("metric", [LANGUES_METRIC_TONGUE_WEIGHTS, LANGUES_METRIC_PHI_DECAY])
def test_by_default_breathing_below_one_relaxes_and_above_one_tightens(metric):
    # What the specification states. The default rules are the breathing-only
    # gate and the direction-aware phase deviation.
    rng = np.random.default_rng(33)
    lower = 0
    for _ in range(100):
        profile = _random_profile(rng)
        pipe = _calibrated([profile], langues_metric_mode=metric)
        assert pipe.l5_gate_mode == L5_GATE_BREATHING_ONLY
        assert pipe.pd_mode == PD_MODE_OUTWARD
        # The safe profile itself is allowed at every breathing factor.
        for t in (T_CONTRACTED, T_HALF_CONTRACTED, T_NEUTRAL, T_EXPANDED, 0.0, 30.0):
            assert _run(pipe, profile, t)[0].decision == "ALLOW", t
        changed = _changed(rng, profile)
        neutral, _ = _run(pipe, changed, T_NEUTRAL)
        for t in (T_CONTRACTED, T_HALF_CONTRACTED):
            risk, layers = _run(pipe, changed, t)
            assert risk.scaled_risk <= neutral.scaled_risk + 1e-12, (t, neutral, risk)
            assert STRICTNESS[risk.decision] <= STRICTNESS[neutral.decision]
            # Contraction adds no phase deviation in the direction-aware form.
            assert layers[6].metrics["norm_change"] < 0
            assert layers[6].metrics["pd"] == 0.0
            assert layers[6].metrics["pd_absolute"] > 0
            lower += risk.scaled_risk < neutral.scaled_risk - 1e-12
        risk, layers = _run(pipe, changed, T_EXPANDED)
        assert risk.scaled_risk >= neutral.scaled_risk - 1e-12
        assert STRICTNESS[risk.decision] >= STRICTNESS[neutral.decision]
        assert layers[6].metrics["pd"] == layers[6].metrics["pd_absolute"] > 0
    # Contraction lowers the risk of a changed input, not merely leaves it.
    assert lower >= 190


def test_the_original_phase_deviation_adds_risk_under_deep_contraction():
    # The original (absolute) form stays in the tree. With the original metric
    # it reads the safe profile itself as REVIEW at breathing factor 0.5 for
    # some profiles; the direction-aware form reads every one as ALLOW.
    rng = np.random.default_rng(20261203)
    review_original = 0
    for _ in range(150):
        profile = _random_profile(rng)
        original = _calibrated([profile], **ORIGINAL)
        risk, layers = _run(original, profile, T_CONTRACTED)
        assert layers[6].metrics["pd_mode"] == PD_MODE_ABSOLUTE
        assert layers[6].metrics["pd"] == layers[6].metrics["pd_absolute"] > 0
        review_original += risk.decision == "REVIEW"
        aware = _calibrated([profile], **dict(ORIGINAL, pd_mode=PD_MODE_OUTWARD))
        assert _run(aware, profile, T_CONTRACTED)[0].decision == "ALLOW"
    assert review_original > 0


def test_the_record_names_the_rules_that_fired_and_what_the_original_rules_say():
    rng = np.random.default_rng(36)
    for _ in range(60):
        profile = _random_profile(rng)
        changed = _changed(rng, profile)
        default = _calibrated([profile])
        original = _calibrated([profile], l5_gate_mode=L5_GATE_BREATHING_ONLY, pd_mode=PD_MODE_ABSOLUTE)
        floor = _calibrated([profile], **FLOOR)
        for t in (T_CONTRACTED, T_HALF_CONTRACTED, T_NEUTRAL, T_EXPANDED):
            risk, layers = _run(default, changed, t)
            metrics = layers[13].metrics
            assert metrics["l5_gate_mode"] == L5_GATE_BREATHING_ONLY
            assert metrics["pd_mode"] == PD_MODE_OUTWARD
            # decision_primary: breathing-only gate with the original phase deviation.
            assert metrics["decision_primary"] == _run(original, changed, t)[0].decision
            # alternatives[]: the invariant floor, computed though it did not fire.
            (alternative,) = metrics["alternatives"]
            floor_risk, floor_layers = _run(floor, changed, t)
            assert alternative["rule"] == L5_GATE_INVARIANT_FLOOR
            assert alternative["fired"] is False
            assert alternative["decision"] == floor_risk.decision
            assert alternative["scaled_risk"] == pytest.approx(floor_risk.scaled_risk, rel=1e-12)
            (fired,) = floor_layers[13].metrics["alternatives"]
            assert fired["fired"] is True
            assert floor_layers[13].metrics["l5_gate_mode"] == L5_GATE_INVARIANT_FLOOR


def test_under_the_floor_breathing_cannot_make_a_changed_input_pass():
    rng = np.random.default_rng(33)
    loosened_without_floor = 0
    checked = 0
    for _ in range(150):
        profile = _random_profile(rng)
        changed = _changed(rng, profile)
        floor = _calibrated([profile], **FLOOR)
        without = _calibrated([profile])
        neutral, _ = _run(floor, changed, T_NEUTRAL)
        for t in (T_CONTRACTED, 40.0, 50.0, T_EXPANDED):
            risk, layers = _run(floor, changed, t)
            assert STRICTNESS[risk.decision] >= STRICTNESS[neutral.decision], (t, neutral, risk)
            metrics = layers[13].metrics
            assert metrics["d_gate"] >= layers[5].metrics["d_realm_invariant"] - 1e-12
            alone, _ = _run(without, changed, t)
            assert STRICTNESS[risk.decision] >= STRICTNESS[alone.decision]
            checked += 1
            if STRICTNESS[alone.decision] < STRICTNESS[neutral.decision]:
                loosened_without_floor += 1
    # Without the floor, contraction does loosen: that is the stated behaviour,
    # and it is what the floor turns off.
    assert loosened_without_floor > 0
    assert checked == 600


def test_an_unchanged_safe_profile_is_not_made_stricter_by_the_floor():
    rng = np.random.default_rng(34)
    for _ in range(80):
        profile = _random_profile(rng)
        floor = _calibrated([profile], **FLOOR)
        without = _calibrated([profile])
        for t in (0.0, T_EXPANDED, 30.0, T_CONTRACTED, T_NEUTRAL):
            assert _run(floor, profile, t)[0].decision == _run(without, profile, t)[0].decision == "ALLOW"


def test_layer_5_distance_reaches_layers_11_and_12():
    profile = _random_profile(np.random.default_rng(35))
    changed = dict(profile, identity=profile["identity"] + 0.05)
    _, layers = _run(_calibrated([profile], **FLOOR), changed, T_EXPANDED)
    d_h = layers[5].metrics["d_H"]
    assert d_h > 0
    # No temporal difference here, so the invariant triadic distance is d_H itself.
    assert layers[11].metrics["d_tri_invariant"] == pytest.approx(d_h, rel=1e-9)
    pd = layers[6].metrics["pd"]
    assert pd > 0
    assert layers[12].metrics["H_invariant"] == pytest.approx(1.0 / (1.0 + d_h + 2.0 * pd), rel=1e-12)
    assert layers[13].metrics["H_gate"] == pytest.approx(
        min(layers[12].metrics["H_d"], layers[12].metrics["H_invariant"]), rel=1e-12
    )


# =============================================================================
# Layer 1: whole-turn guard
# =============================================================================


@pytest.mark.parametrize("field", ["identity", "commitment", "timing"])
@pytest.mark.parametrize("turns", [1, -1, 7])
def test_a_request_whole_turns_away_from_the_safe_value_is_denied(field, turns):
    rng = np.random.default_rng(36)
    for _ in range(25):
        profile = _random_profile(rng)
        alias = dict(profile)
        alias[field] = profile[field] + turns * ONE_TURN[field]

        guarded = _calibrated([profile])
        assert _run(guarded, profile)[0].decision == "ALLOW"
        risk, layers = _run(guarded, alias)
        assert risk.decision == "DENY"
        assert risk.level is RiskLevel.HIGH
        assert risk.scaled_risk >= guarded.theta_2 / (1 + guarded.theta_2)
        metrics = layers[13].metrics
        assert metrics["alias_guard"] == "fired"
        assert metrics["alias_turns_" + field] == turns
        # The geometry cannot see it: the state sits on the safe profile.
        assert layers[5].metrics["d_H"] < 1e-3

        # The original rule stays selectable, and it lets the alias through.
        wrapped = _calibrated([profile], phase_alias_mode=PHASE_ALIAS_WRAP)
        risk, layers = _run(wrapped, alias)
        assert risk.decision == "ALLOW"
        assert layers[13].metrics["alias_guard"] == "off"


def test_integer_identities_that_nearly_alias_are_denied():
    profile = dict(identity=0.0, intent=0.1 + 0.05j, trajectory=0.15, timing=0.5, commitment=0.8, signature=0.5)
    # 44 = 7 turns + 0.018 rad; 333 = 53 turns - 0.009; 710 = 113 turns + 0.00006.
    pipe = _calibrated([profile])
    original = _calibrated([profile], **ORIGINAL)
    assert _run(pipe, profile)[0].decision == "ALLOW"
    for identity in (44.0, 333.0, 710.0):
        request = dict(profile, identity=identity)
        assert _run(original, request)[0].decision == "ALLOW"
        assert _run(pipe, request)[0].decision == "DENY"


def test_the_guard_leaves_requests_within_half_a_turn_alone():
    rng = np.random.default_rng(37)
    for _ in range(100):
        profile = _random_profile(rng)
        near = dict(profile, identity=profile["identity"] + float(rng.uniform(-0.01, 0.01)))
        guarded, layers = _run(_calibrated([profile]), near)
        wrapped, _ = _run(_calibrated([profile], phase_alias_mode=PHASE_ALIAS_WRAP), near)
        assert layers[13].metrics["alias_guard"] == "clear"
        assert guarded.decision == wrapped.decision


def test_the_guard_reports_when_it_has_nothing_to_compare_with():
    profile = _random_profile(np.random.default_rng(38))
    _, layers = _run(FourteenLayerPipeline(), profile)
    assert layers[13].metrics["alias_guard"] == "no_reference"
    assert layers[1].metrics["identity_turn"] == math.floor(profile["identity"] / (2 * math.pi))
    assert layers[1].metrics["timing_turn"] == math.floor(profile["timing"] * 0.001 / (2 * math.pi))


def test_phase_turn_helpers():
    reference = layer_1_phase_arguments(1.0, 2000.0, 3.0)
    assert reference == {"identity": 1.0, "timing": 2.0, "commitment": 3.0}
    assert layer_1_phase_turns(reference, reference) == {"identity": 0, "timing": 0, "commitment": 0}
    moved = layer_1_phase_arguments(1.0 + 4 * math.pi, 2000.0 - 2 * math.pi / 0.001, 3.0 + 3.0)
    assert layer_1_phase_turns(moved, reference) == {"identity": 2, "timing": -1, "commitment": 0}
    with pytest.raises(ValueError):
        layer_1_phase_turns(layer_1_phase_arguments(float("inf"), 0.0, 0.0), reference)


# =============================================================================
# Layer 3: the six tongue weights
# =============================================================================


def test_the_tongue_metric_carries_the_six_weights():
    assert TONGUE_NAMES == ("KO", "AV", "RU", "CA", "UM", "DR")
    assert TONGUE_WEIGHTS == pytest.approx([PHI**k for k in range(6)])
    assert [round(w, 2) for w in TONGUE_WEIGHTS] == [1.0, 1.62, 2.62, 4.24, 6.85, 11.09]
    G = build_tongue_langues_metric(12)
    assert np.allclose(G, np.diag(np.diag(G)))
    assert np.diag(G) == pytest.approx(list(TONGUE_WEIGHTS) * 2)
    assert np.trace(build_tongue_langues_metric(12, normalize=True)) == pytest.approx(2.0)
    for bad in (0, 1, 7, True):
        with pytest.raises(ValueError):
            build_tongue_langues_metric(bad)
    # The original metric does not carry them: this is the defect.
    assert not np.allclose(np.diag(build_langues_metric(12)), list(TONGUE_WEIGHTS) * 2)


def test_layer_3_matches_the_typescript_fixture():
    fixture = json.loads((FIXTURES / "l3_tongue_weights.json").read_text(encoding="utf-8"))
    assert fixture["tongue_names"] == list(TONGUE_NAMES)
    assert fixture["tongue_weights"] == pytest.approx(list(TONGUE_WEIGHTS))
    for case in fixture["cases"]:
        x = np.array(case["x"], dtype=np.float64)
        actual = layer_3_weighted(x, build_tongue_langues_metric(len(x), normalize=True))
        assert actual == pytest.approx(case["expected"], abs=1e-12)


def test_the_pipeline_uses_the_tongue_weights_by_default_and_names_the_metric():
    profile = _random_profile(np.random.default_rng(39))
    pipe = _calibrated([profile])
    _, layers = _run(pipe, profile)
    assert pipe.langues_metric_mode == LANGUES_METRIC_TONGUE_WEIGHTS
    assert layers[3].metrics["metric_mode"] == LANGUES_METRIC_TONGUE_WEIGHTS
    assert np.diag(pipe.langues_metric) == pytest.approx(list(TONGUE_WEIGHTS) * 2)

    original = _calibrated([profile], langues_metric_mode=LANGUES_METRIC_PHI_DECAY)
    _, layers = _run(original, profile)
    assert layers[3].metrics["metric_mode"] == LANGUES_METRIC_PHI_DECAY
    assert np.allclose(original.langues_metric, build_langues_metric(12))


def test_the_tongue_metric_never_allows_what_the_original_metric_refuses():
    # Measured 2026-12-03 over 16,200 single-field changes (3 seeds): no input
    # the original metric refused was allowed; 5,579 were judged more strictly;
    # 65, all identity changes (KO, the lowest weight), went from DENY to REVIEW.
    # So the claim is about ALLOW, not about the REVIEW / DENY split.
    rng = np.random.default_rng(40)
    deltas = {
        "identity": (0.01, 0.03, 0.1, 0.3, 1.0),
        "trajectory": (0.01, 0.03, 0.1, 0.3),
        "timing": (10.0, 30.0, 100.0, 300.0, 1000.0),
        "commitment": (0.01, 0.03, 0.1, 0.3, 1.0),
        "signature": (0.01, 0.03, 0.1, 0.3),
    }
    allowed = Counter()
    for _ in range(60):
        profile = _random_profile(rng)
        tongue = _calibrated([profile])
        original = _calibrated([profile], langues_metric_mode=LANGUES_METRIC_PHI_DECAY)
        assert _run(tongue, profile)[0].decision == "ALLOW"
        for field, steps in deltas.items():
            for step in steps:
                changed = dict(profile)
                changed[field] = profile[field] + step
                new, old = _run(tongue, changed)[0].decision, _run(original, changed)[0].decision
                allowed[("tongue", new == "ALLOW")] += 1
                allowed[("original", old == "ALLOW")] += 1
                if new == "ALLOW":
                    assert old == "ALLOW", (field, step, old, new)
        # An unrelated input is refused under both.
        assert _run(tongue, _random_profile(rng))[0].decision in ("DENY", "SNAP")
    assert allowed[("tongue", True)] <= allowed[("original", True)]


# =============================================================================
# Layer 13: one label table
# =============================================================================


def test_the_python_label_table_is_the_shared_fixture():
    fixture = json.loads((FIXTURES / "decision_labels.json").read_text(encoding="utf-8"))
    assert dict(DECISION_CANONICAL_TIER) == fixture["tier"]
    assert list(CANONICAL_DECISIONS) == fixture["canonical"]
    for label, tier in fixture["tier"].items():
        assert canonical_decision(label) == tier
        assert canonical_decision(f" {label.lower()} ") == tier
        assert tier in fixture["canonical"]
        assert decision_is_fail_to_noise(label) == (label in fixture["fail_to_noise"])
    for bad in ("", "MAYBE", None, 3):
        assert canonical_decision(bad) == fixture["unknown_label_tier"]
        assert decision_is_fail_to_noise(bad) is False


def test_the_assessment_carries_the_canonical_tier_beside_the_native_label():
    for native, tier, noise in (
        ("ALLOW", "ALLOW", False),
        ("REVIEW", "QUARANTINE", False),
        ("DENY", "DENY", False),
        ("SNAP", "DENY", True),
    ):
        assessment = RiskAssessment(0.0, 0.0, RiskLevel.LOW, 0, 1.0, native)
        assert assessment.decision == native  # the native label is not renamed
        assert assessment.canonical_decision == tier
        assert assessment.fail_to_noise is noise

    profile = _random_profile(np.random.default_rng(41))
    risk, layers = _run(_calibrated([profile]), profile)
    assert layers[13].metrics["canonical_decision"] == risk.canonical_decision == "ALLOW"
    assert layers[13].metrics["fail_to_noise"] is False


# =============================================================================
# The modes
# =============================================================================


def test_each_mode_refuses_an_unknown_name():
    for argument in ("l5_gate_mode", "phase_alias_mode", "langues_metric_mode", "pd_mode"):
        with pytest.raises(ValueError):
            FourteenLayerPipeline(**{argument: "nope"})


def test_the_original_rules_together_reproduce_the_original_behaviour():
    # First-profile-only reference aside, the three original rules are still
    # reachable: one calibrated profile, original modes, alias and contraction
    # both pass as they did.
    rng = np.random.default_rng(42)
    profile = _random_profile(rng)
    pipe = _calibrated([profile], **ORIGINAL)
    alias = dict(profile, identity=profile["identity"] + 2 * math.pi)
    risk, layers = _run(pipe, alias, T_NEUTRAL)
    assert risk.decision == "ALLOW"
    assert layers[13].metrics["l5_gate_mode"] == L5_GATE_BREATHING_ONLY
    assert layers[13].metrics["pd_mode"] == PD_MODE_ABSOLUTE
    assert layers[13].metrics["phase_alias_mode"] == PHASE_ALIAS_WRAP
    assert layers[13].metrics["decision_primary"] == risk.decision
    assert pipe.phase_alias_mode != PHASE_ALIAS_GUARD
