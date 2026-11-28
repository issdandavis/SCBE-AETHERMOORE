"""Fixed-bank ablation of stellar and non-stellar references."""

import pytest

from src.symphonic_cipher.audio import (
    DEFAULT_FIXED_FIXTURES,
    FixedModalFixture,
    ReferenceAblationConfig,
    StellarReferenceAblation,
)


@pytest.fixture(scope="module")
def ablation_result():
    config = ReferenceAblationConfig(
        fixtures=DEFAULT_FIXED_FIXTURES[:2],
        duration_s=0.16,
        samples_per_fast_cycle=32,
        adaptive_candidate_count=5,
    )
    return StellarReferenceAblation(config).run((3, 11, 29))


def test_fixed_banks_are_not_generated_from_stellar_carrier():
    experiment = StellarReferenceAblation()

    assert experiment.stellar_carrier_hz == pytest.approx(196.608)
    assert tuple(
        fixture.mode_frequencies_hz for fixture in experiment.config.fixtures
    ) == tuple(fixture.mode_frequencies_hz for fixture in DEFAULT_FIXED_FIXTURES)
    assert any(
        fixture.mode_frequencies_hz[fixture.target_mode_index]
        != experiment.stellar_carrier_hz
        for fixture in experiment.config.fixtures
    )


def test_all_driven_arms_receive_equal_effort_on_same_bank(ablation_result):
    same_pair = [
        run
        for run in ablation_result.runs
        if run.fixture_name == DEFAULT_FIXED_FIXTURES[0].name and run.seed == 3
    ]
    driven = [run for run in same_pair if run.arm != "no_drive"]

    assert len({run.mode_frequencies_hz for run in same_pair}) == 1
    assert len({run.integration_steps for run in same_pair}) == 1
    assert max(run.command_effort for run in driven) == pytest.approx(
        min(run.command_effort for run in driven), rel=1.0e-12
    )
    assert next(run for run in same_pair if run.arm == "no_drive").command_effort == 0.0
    assert all(run.fixed_bank_independent_of_stellar_reference for run in same_pair)


def test_ordinary_tuning_uses_target_and_stellar_arm_does_not_redefine_it(
    ablation_result,
):
    tuned = next(run for run in ablation_result.runs if run.arm == "ordinary_tuned")
    stellar = next(run for run in ablation_result.runs if run.arm == "stellar_derived")

    assert tuned.reference_frequency_hz == tuned.target_mode_frequency_hz
    assert stellar.reference_frequency_hz == stellar.stellar_carrier_hz
    assert tuned.mode_frequencies_hz == stellar.mode_frequencies_hz
    assert tuned.target_mode_index == stellar.target_mode_index


def test_adaptive_arm_probes_then_locks_deterministically():
    config = ReferenceAblationConfig(
        fixtures=DEFAULT_FIXED_FIXTURES[:1],
        duration_s=0.12,
        samples_per_fast_cycle=32,
        adaptive_candidate_count=5,
    )
    experiment = StellarReferenceAblation(config)
    first = experiment.run_arm(DEFAULT_FIXED_FIXTURES[0], "adaptive_reference", 47)
    second = experiment.run_arm(DEFAULT_FIXED_FIXTURES[0], "adaptive_reference", 47)

    assert first == second
    assert len(first.adaptive_probe_scores) == 5
    assert len(first.drive_schedule_hz) == 6
    assert first.reference_frequency_hz == first.drive_schedule_hz[-1]


def test_result_is_energy_accounted_and_explicitly_non_thermodynamic(
    ablation_result,
):
    assert all(
        run.relative_energy_balance_residual < 0.01 for run in ablation_result.runs
    )
    assert all(run.thermodynamic_entropy_claim is False for run in ablation_result.runs)
    assert all(
        run.stellar_source_supplies_energy is False for run in ablation_result.runs
    )


def test_gate_is_underpowered_with_one_fixture_and_one_seed():
    config = ReferenceAblationConfig(
        fixtures=DEFAULT_FIXED_FIXTURES[:1],
        duration_s=0.08,
        samples_per_fast_cycle=32,
        adaptive_candidate_count=3,
    )
    result = StellarReferenceAblation(config).run((3,))

    assert result.gate.status == "UNDERPOWERED"
    assert result.gate.demonstrates_stellar_advantage is False


def test_public_result_serializes_without_numpy_objects(ablation_result):
    payload = ablation_result.to_dict()

    assert payload["gate"]["primary_metric"] == "target_mode_energy_fraction"
    assert payload["runs"][0]["fixture_name"]
    assert isinstance(payload["runs"][0]["target_mode_energy_fraction"], float)


@pytest.mark.parametrize(
    "factory",
    [
        lambda: FixedModalFixture("", (100.0, 200.0), 0),
        lambda: FixedModalFixture("duplicate", (100.0, 100.0), 0),
        lambda: FixedModalFixture("index", (100.0, 200.0), 2),
        lambda: ReferenceAblationConfig(fixtures=()),
        lambda: ReferenceAblationConfig(adaptive_probe_fraction=0.6),
        lambda: ReferenceAblationConfig(adaptive_candidate_count=2),
    ],
)
def test_invalid_experiment_inputs_fail_closed(factory):
    with pytest.raises(ValueError):
        factory()
