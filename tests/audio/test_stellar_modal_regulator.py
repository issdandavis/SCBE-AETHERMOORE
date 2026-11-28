"""Controlled measurements for the stellar-derived modal regulator."""

import math

import pytest

from src.symphonic_cipher.audio import (
    StellarModalRegulator,
    StellarModalRegulatorConfig,
    StellarOctaveMapping,
)

TEST_SEEDS = (3, 11, 29)


@pytest.fixture(scope="module")
def experiment():
    regulator = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.35, samples_per_fast_cycle=48)
    )
    return regulator.run_controlled_experiment(TEST_SEEDS)


def test_public_api_derives_target_mode_from_octave_reference():
    regulator = StellarModalRegulator()
    target = regulator.mode_frequencies_hz[regulator.config.target_mode_index]

    assert target == pytest.approx(regulator.carrier_hz)
    assert regulator.carrier_hz == pytest.approx(0.003 * 2**16)


def test_metric_scope_is_explicit_and_not_thermodynamic():
    result = StellarModalRegulator().run_arm("resonant", seed=3)

    assert result.metric_name == "normalized_modal_energy_shannon_entropy"
    assert result.claim_scope == "simulated_damped_modal_energy_distribution"
    assert result.thermodynamic_entropy_claim is False
    assert result.stellar_source_supplies_energy is False
    assert 0.0 <= result.normalized_modal_energy_entropy <= 1.0

    legacy_protocol = StellarOctaveMapping().stellar_pulse_protocol("sun_p_mode")
    assert legacy_protocol["measurement_scope"] == "pulse_schedule_only"
    assert legacy_protocol["thermodynamic_entropy_claim"] is False
    assert legacy_protocol["stellar_source_supplies_energy"] is False


def test_driven_controls_match_command_effort(experiment):
    driven = [
        run
        for run in experiment.runs
        if run.seed == TEST_SEEDS[0] and run.arm != "no_drive"
    ]
    efforts = [run.command_effort for run in driven]

    assert max(efforts) == pytest.approx(min(efforts), rel=1.0e-12)
    assert efforts[0] > 0.0
    no_drive = next(
        run
        for run in experiment.runs
        if run.seed == TEST_SEEDS[0] and run.arm == "no_drive"
    )
    assert no_drive.command_effort == 0.0

    same_seed = [run for run in experiment.runs if run.seed == TEST_SEEDS[0]]
    assert len({run.integration_steps for run in same_seed}) == 1
    assert len({run.mode_frequencies_hz for run in same_seed}) == 1
    assert all(run.relative_energy_balance_residual < 0.01 for run in same_seed)


def test_entropy_is_recomputed_from_normalized_modal_energies(experiment):
    result = next(run for run in experiment.runs if run.arm == "resonant")
    total = sum(result.modal_mean_energies)
    probabilities = [energy / total for energy in result.modal_mean_energies]
    expected = -sum(p * math.log2(p) for p in probabilities if p > 0.0) / math.log2(
        len(probabilities)
    )

    assert result.normalized_modal_energy_entropy == pytest.approx(expected)


def test_runs_are_deterministic_and_energy_accounted():
    regulator = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.25, samples_per_fast_cycle=48)
    )
    first = regulator.run_arm("broadband", seed=47)
    second = regulator.run_arm("broadband", seed=47)

    assert first == second
    assert first.max_omega_dt <= 2.0 * math.pi / 48.0
    assert first.relative_energy_balance_residual < 0.01
    assert all(value >= 0.0 for value in first.modal_mean_energies)


def test_target_fraction_converges_as_time_step_shrinks():
    coarse = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.2, samples_per_fast_cycle=32)
    ).run_arm("resonant", seed=3)
    fine = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.2, samples_per_fast_cycle=96)
    ).run_arm("resonant", seed=3)

    assert coarse.target_energy_fraction == pytest.approx(
        fine.target_energy_fraction, abs=1.0e-4
    )
    assert (
        fine.relative_energy_balance_residual < coarse.relative_energy_balance_residual
    )


def test_resonant_arm_beats_each_registered_control(experiment):
    resonant = experiment.summary_for("resonant")

    for arm in ("detuned", "broadband", "no_drive"):
        assert (
            resonant.mean_target_energy_fraction
            > experiment.summary_for(arm).mean_target_energy_fraction
        )
    assert experiment.gate.status == "PASS"
    assert all(comparison.passed for comparison in experiment.gate.comparisons)


def test_fewer_than_three_seeds_is_reported_underpowered():
    regulator = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.1, samples_per_fast_cycle=32)
    )

    result = regulator.run_controlled_experiment((3, 11))

    assert result.gate.status == "UNDERPOWERED"
    assert result.gate.passed is False


@pytest.mark.parametrize(
    "override",
    [
        {"stellar_frequency_hz": 0.0},
        {"damping_ratio": 0.0},
        {"target_mode_index": 10},
        {"samples_per_fast_cycle": 16},
        {"coupling_weights": (1.0, 1.0)},
        {"mode_frequency_ratios": (0.72, 1.0, 1.0, 1.14, 1.32, 1.55)},
    ],
)
def test_invalid_configurations_fail_closed(override):
    with pytest.raises(ValueError):
        StellarModalRegulatorConfig(**override)


def test_unknown_arm_is_rejected():
    with pytest.raises(ValueError, match="unknown arm"):
        StellarModalRegulator().run_arm("wishful_thinking")  # type: ignore[arg-type]


def test_invalid_seeds_are_rejected_without_coercion():
    regulator = StellarModalRegulator(
        StellarModalRegulatorConfig(duration_s=0.05, samples_per_fast_cycle=32)
    )

    with pytest.raises(ValueError, match="seed must be >= 0"):
        regulator.run_arm("resonant", seed=-1)
    with pytest.raises(TypeError, match="every seed must be an integer"):
        regulator.run_controlled_experiment((1, 2.5, 3))  # type: ignore[arg-type]
