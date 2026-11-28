"""Equal-effort ablation of stellar-derived and ordinary control references.

This experiment freezes each oscillator bank independently of the stellar
octave mapping. It then compares a stellar-derived carrier with exact ordinary
tuning, a seeded random reference, an online probe-and-lock controller, and no
drive. The stellar origin changes only the drive frequency; it never changes
the plant, target mode, damping, coupling, initial state, or effort budget.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import log, pi, sqrt
from typing import Iterable, Literal

import numpy as np

from .stellar_modal_regulator import (
    ENTROPY_METRIC_NAME,
    StellarModalRegulator,
)
from .stellar_octave_mapping import StellarOctaveMapping

ReferenceArm = Literal[
    "stellar_derived",
    "ordinary_tuned",
    "random_reference",
    "adaptive_reference",
    "no_drive",
]

REFERENCE_ARMS: tuple[ReferenceArm, ...] = (
    "stellar_derived",
    "ordinary_tuned",
    "random_reference",
    "adaptive_reference",
    "no_drive",
)
PRIMARY_METRIC = "target_mode_energy_fraction"


@dataclass(frozen=True)
class FixedModalFixture:
    """A modal plant specified without using a stellar frequency."""

    name: str
    mode_frequencies_hz: tuple[float, ...]
    target_mode_index: int
    coupling_weights: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("fixture name must not be empty")
        if len(self.mode_frequencies_hz) < 2:
            raise ValueError("a fixture requires at least two modes")
        if any(frequency <= 0.0 for frequency in self.mode_frequencies_hz):
            raise ValueError("fixture frequencies must be > 0")
        if len(set(self.mode_frequencies_hz)) != len(self.mode_frequencies_hz):
            raise ValueError("fixture frequencies must be distinct")
        if not 0 <= self.target_mode_index < len(self.mode_frequencies_hz):
            raise ValueError("target_mode_index is outside the fixture")
        if self.coupling_weights is not None:
            if len(self.coupling_weights) != len(self.mode_frequencies_hz):
                raise ValueError("coupling_weights must match fixture modes")
            if any(weight < 0.0 for weight in self.coupling_weights):
                raise ValueError("coupling weights must be >= 0")
            if self.coupling_weights[self.target_mode_index] == 0.0:
                raise ValueError("target mode coupling must be nonzero")

    @property
    def resolved_coupling_weights(self) -> tuple[float, ...]:
        if self.coupling_weights is not None:
            return self.coupling_weights
        return (1.0,) * len(self.mode_frequencies_hz)


DEFAULT_FIXED_FIXTURES: tuple[FixedModalFixture, ...] = (
    FixedModalFixture(
        name="independent_bank_181",
        mode_frequencies_hz=(137.0, 159.0, 181.0, 211.0, 247.0, 289.0),
        target_mode_index=2,
    ),
    FixedModalFixture(
        name="independent_bank_199",
        mode_frequencies_hz=(149.0, 173.0, 199.0, 229.0, 263.0, 307.0),
        target_mode_index=2,
    ),
    FixedModalFixture(
        name="independent_bank_223",
        mode_frequencies_hz=(167.0, 193.0, 223.0, 257.0, 293.0, 337.0),
        target_mode_index=2,
    ),
    FixedModalFixture(
        name="independent_bank_257",
        mode_frequencies_hz=(191.0, 223.0, 257.0, 293.0, 337.0, 383.0),
        target_mode_index=2,
    ),
)


@dataclass(frozen=True)
class ReferenceAblationConfig:
    """Registered experiment configuration."""

    fixtures: tuple[FixedModalFixture, ...] = DEFAULT_FIXED_FIXTURES
    stellar_frequency_hz: float = 0.003
    octave_target_hz: float = 256.0
    damping_ratio: float = 0.025
    duration_s: float = 0.35
    analysis_start_fraction: float = 0.5
    samples_per_fast_cycle: int = 48
    drive_rms: float = 1.0
    initial_mode_energy: float = 1.0e-6
    adaptive_probe_fraction: float = 0.45
    adaptive_candidate_count: int = 9

    def __post_init__(self) -> None:
        if len(self.fixtures) < 1:
            raise ValueError("at least one fixed fixture is required")
        if len({fixture.name for fixture in self.fixtures}) != len(self.fixtures):
            raise ValueError("fixture names must be distinct")
        if self.stellar_frequency_hz <= 0.0 or self.octave_target_hz <= 0.0:
            raise ValueError("stellar and octave target frequencies must be > 0")
        if not 0.0 < self.damping_ratio < 1.0:
            raise ValueError("damping_ratio must be between 0 and 1")
        if self.duration_s <= 0.0:
            raise ValueError("duration_s must be > 0")
        if not 0.0 <= self.analysis_start_fraction < 1.0:
            raise ValueError("analysis_start_fraction must be in [0, 1)")
        if self.samples_per_fast_cycle < 32:
            raise ValueError("samples_per_fast_cycle must be >= 32")
        if self.drive_rms <= 0.0 or self.initial_mode_energy <= 0.0:
            raise ValueError("drive_rms and initial_mode_energy must be > 0")
        if not 0.0 < self.adaptive_probe_fraction < self.analysis_start_fraction:
            raise ValueError(
                "adaptive_probe_fraction must be > 0 and end before analysis starts"
            )
        if self.adaptive_candidate_count < 3:
            raise ValueError("adaptive_candidate_count must be >= 3")


@dataclass(frozen=True)
class ReferenceRunResult:
    """One arm on one fixed fixture and seed."""

    arm: ReferenceArm
    fixture_name: str
    seed: int
    mode_frequencies_hz: tuple[float, ...]
    target_mode_index: int
    target_mode_frequency_hz: float
    stellar_carrier_hz: float
    reference_frequency_hz: float | None
    drive_schedule_hz: tuple[float, ...]
    adaptive_probe_scores: tuple[float, ...]
    modal_mean_energies: tuple[float, ...]
    target_mode_energy: float
    target_mode_energy_fraction: float
    target_energy_per_command_effort: float | None
    normalized_modal_energy_entropy: float
    command_effort: float
    actuator_work: float
    damping_dissipation: float
    initial_energy: float
    final_energy: float
    relative_energy_balance_residual: float
    integration_steps: int
    max_omega_dt: float
    metric_name: str = ENTROPY_METRIC_NAME
    fixed_bank_independent_of_stellar_reference: bool = True
    thermodynamic_entropy_claim: bool = False
    stellar_source_supplies_energy: bool = False


@dataclass(frozen=True)
class ReferenceArmSummary:
    """Aggregate measurements across fixtures and seeds."""

    arm: ReferenceArm
    run_count: int
    mean_target_mode_energy_fraction: float
    sd_target_mode_energy_fraction: float
    mean_target_mode_energy: float
    mean_target_energy_per_command_effort: float | None
    sd_target_energy_per_command_effort: float | None
    mean_modal_energy_entropy: float
    mean_command_effort: float
    max_relative_energy_balance_residual: float


@dataclass(frozen=True)
class StellarAdvantageGate:
    """Predeclared two-pooled-SD comparison with ordinary exact tuning."""

    status: Literal[
        "STELLAR_ADVANTAGE",
        "ORDINARY_TUNING_ADVANTAGE",
        "NO_CLEAR_ADVANTAGE",
        "UNDERPOWERED",
    ]
    primary_metric: str
    stellar_mean: float
    ordinary_tuned_mean: float
    stellar_minus_ordinary: float
    pooled_sd: float
    required_abs_difference: float
    pair_count: int
    ordinary_wins: int
    mean_stellar_to_tuned_efficiency_ratio: float | None
    rule: str

    @property
    def demonstrates_stellar_advantage(self) -> bool:
        return self.status == "STELLAR_ADVANTAGE"


@dataclass(frozen=True)
class StellarReferenceAblationResult:
    """Raw paired runs, arm summaries, and the registered conclusion gate."""

    seeds: tuple[int, ...]
    fixture_names: tuple[str, ...]
    stellar_carrier_hz: float
    runs: tuple[ReferenceRunResult, ...]
    summaries: tuple[ReferenceArmSummary, ...]
    gate: StellarAdvantageGate

    def summary_for(self, arm: ReferenceArm) -> ReferenceArmSummary:
        for summary in self.summaries:
            if summary.arm == arm:
                return summary
        raise KeyError(arm)

    def to_dict(self) -> dict:
        """Return a JSON-serializable evidence payload."""

        return asdict(self)


class StellarReferenceAblation:
    """Execute the fixed-bank reference-frequency ablation."""

    def __init__(self, config: ReferenceAblationConfig | None = None) -> None:
        self.config = config or ReferenceAblationConfig()
        transposition = StellarOctaveMapping().transpose(
            self.config.stellar_frequency_hz,
            self.config.octave_target_hz,
        )
        self.stellar_carrier_hz = transposition.human_freq

    def run_arm(
        self,
        fixture: FixedModalFixture,
        arm: ReferenceArm,
        seed: int,
        fixture_index: int = 0,
    ) -> ReferenceRunResult:
        """Run one matched arm without changing the fixed plant."""

        if arm not in REFERENCE_ARMS:
            raise ValueError(f"unknown reference arm {arm!r}")
        if not isinstance(seed, (int, np.integer)):
            raise TypeError("seed must be an integer")
        if seed < 0:
            raise ValueError("seed must be >= 0")

        frequencies = np.asarray(fixture.mode_frequencies_hz, dtype=np.float64)
        coupling = np.asarray(fixture.resolved_coupling_weights, dtype=np.float64)
        omega = 2.0 * pi * frequencies
        damping = 2.0 * self.config.damping_ratio * omega
        step_count = max(
            2,
            int(
                np.ceil(
                    self.config.duration_s
                    * float(np.max(frequencies))
                    * self.config.samples_per_fast_cycle
                )
            ),
        )
        dt = self.config.duration_s / step_count
        position, velocity = self._initial_state(omega, seed, fixture_index)
        drive, reference_frequency, schedule, probe_scores = self._build_drive(
            fixture,
            arm,
            seed,
            fixture_index,
            step_count,
            dt,
            omega,
            damping,
            coupling,
        )

        initial_energy = float(
            np.sum(StellarModalRegulator._modal_energy(position, velocity, omega))
        )
        actuator_work = 0.0
        damping_dissipation = 0.0
        modal_energy_sum = np.zeros_like(frequencies)
        analysis_start = int(self.config.analysis_start_fraction * step_count)
        analysis_samples = 0

        for step, command in enumerate(drive):
            force = coupling * command
            previous_velocity = velocity.copy()
            position, velocity = StellarModalRegulator._rk4_step(
                position,
                velocity,
                force,
                damping,
                omega,
                dt,
            )
            actuator_work += (
                0.5 * float(np.sum(force * (previous_velocity + velocity))) * dt
            )
            damping_dissipation += (
                0.5
                * float(
                    np.sum(
                        damping
                        * (previous_velocity * previous_velocity + velocity * velocity)
                    )
                )
                * dt
            )
            if step >= analysis_start:
                modal_energy_sum += StellarModalRegulator._modal_energy(
                    position, velocity, omega
                )
                analysis_samples += 1

        final_modal_energy = StellarModalRegulator._modal_energy(
            position, velocity, omega
        )
        final_energy = float(np.sum(final_modal_energy))
        mean_modal_energy = modal_energy_sum / analysis_samples
        total_mean_energy = float(np.sum(mean_modal_energy))
        if total_mean_energy <= np.finfo(np.float64).tiny:
            probabilities = np.zeros_like(mean_modal_energy)
            target_fraction = 0.0
            modal_entropy = 0.0
        else:
            probabilities = mean_modal_energy / total_mean_energy
            target_fraction = float(probabilities[fixture.target_mode_index])
            modal_entropy = StellarModalRegulator._normalized_shannon_entropy(
                probabilities
            )

        effort = float(np.sum(drive * drive) * dt)
        target_energy = float(mean_modal_energy[fixture.target_mode_index])
        target_per_effort = target_energy / effort if effort > 0.0 else None
        balance_residual = (
            final_energy - initial_energy + damping_dissipation - actuator_work
        )
        balance_scale = max(
            initial_energy,
            final_energy,
            abs(actuator_work),
            damping_dissipation,
            np.finfo(np.float64).tiny,
        )
        relative_balance_residual = abs(balance_residual) / balance_scale

        measured = np.asarray(
            [
                target_energy,
                target_fraction,
                modal_entropy,
                effort,
                actuator_work,
                damping_dissipation,
                relative_balance_residual,
            ]
        )
        if not np.all(np.isfinite(measured)):
            raise FloatingPointError("reference ablation produced a non-finite result")

        return ReferenceRunResult(
            arm=arm,
            fixture_name=fixture.name,
            seed=int(seed),
            mode_frequencies_hz=fixture.mode_frequencies_hz,
            target_mode_index=fixture.target_mode_index,
            target_mode_frequency_hz=fixture.mode_frequencies_hz[
                fixture.target_mode_index
            ],
            stellar_carrier_hz=self.stellar_carrier_hz,
            reference_frequency_hz=reference_frequency,
            drive_schedule_hz=schedule,
            adaptive_probe_scores=probe_scores,
            modal_mean_energies=tuple(float(value) for value in mean_modal_energy),
            target_mode_energy=target_energy,
            target_mode_energy_fraction=target_fraction,
            target_energy_per_command_effort=target_per_effort,
            normalized_modal_energy_entropy=modal_entropy,
            command_effort=effort,
            actuator_work=actuator_work,
            damping_dissipation=damping_dissipation,
            initial_energy=initial_energy,
            final_energy=final_energy,
            relative_energy_balance_residual=relative_balance_residual,
            integration_steps=step_count,
            max_omega_dt=float(np.max(omega) * dt),
        )

    def run(
        self,
        seeds: Iterable[int] = (3, 11, 29, 47, 71),
    ) -> StellarReferenceAblationResult:
        """Run all fixtures and arms and evaluate the preregistered gate."""

        provided = tuple(seeds)
        if not provided:
            raise ValueError("at least one seed is required")
        if not all(isinstance(seed, (int, np.integer)) for seed in provided):
            raise TypeError("every seed must be an integer")
        normalized = tuple(int(seed) for seed in provided)
        if any(seed < 0 for seed in normalized):
            raise ValueError("seeds must be >= 0")
        if len(set(normalized)) != len(normalized):
            raise ValueError("seeds must be distinct")

        runs = tuple(
            self.run_arm(fixture, arm, seed, fixture_index)
            for fixture_index, fixture in enumerate(self.config.fixtures)
            for seed in normalized
            for arm in REFERENCE_ARMS
        )
        summaries = tuple(self._summarize(arm, runs) for arm in REFERENCE_ARMS)
        gate = self._build_gate(runs, summaries, len(normalized))
        return StellarReferenceAblationResult(
            seeds=normalized,
            fixture_names=tuple(fixture.name for fixture in self.config.fixtures),
            stellar_carrier_hz=self.stellar_carrier_hz,
            runs=runs,
            summaries=summaries,
            gate=gate,
        )

    def _build_drive(
        self,
        fixture: FixedModalFixture,
        arm: ReferenceArm,
        seed: int,
        fixture_index: int,
        step_count: int,
        dt: float,
        omega: np.ndarray,
        damping: np.ndarray,
        coupling: np.ndarray,
    ) -> tuple[np.ndarray, float | None, tuple[float, ...], tuple[float, ...]]:
        if arm == "no_drive":
            return np.zeros(step_count), None, (), ()

        target_frequency = fixture.mode_frequencies_hz[fixture.target_mode_index]
        if arm == "stellar_derived":
            frequency = self.stellar_carrier_hz
        elif arm == "ordinary_tuned":
            frequency = target_frequency
        elif arm == "random_reference":
            rng = np.random.default_rng(
                np.random.SeedSequence([seed, fixture_index, 0x52414E44])
            )
            low = min(fixture.mode_frequencies_hz)
            high = max(fixture.mode_frequencies_hz)
            frequency = float(np.exp(rng.uniform(log(low), log(high))))
        else:
            return self._build_adaptive_drive(
                fixture,
                seed,
                fixture_index,
                step_count,
                dt,
                omega,
                damping,
                coupling,
            )

        drive = self._normalized_sine(frequency, step_count, dt)
        return drive, frequency, (frequency,), ()

    def _build_adaptive_drive(
        self,
        fixture: FixedModalFixture,
        seed: int,
        fixture_index: int,
        step_count: int,
        dt: float,
        omega: np.ndarray,
        damping: np.ndarray,
        coupling: np.ndarray,
    ) -> tuple[np.ndarray, float, tuple[float, ...], tuple[float, ...]]:
        probe_steps = int(self.config.adaptive_probe_fraction * step_count)
        if probe_steps < self.config.adaptive_candidate_count:
            raise ValueError("adaptive probe has fewer steps than candidates")

        candidates = np.geomspace(
            min(fixture.mode_frequencies_hz),
            max(fixture.mode_frequencies_hz),
            self.config.adaptive_candidate_count,
        )
        order_rng = np.random.default_rng(
            np.random.SeedSequence([seed, fixture_index, 0x41445054])
        )
        ordered_candidates = candidates[order_rng.permutation(candidates.size)]
        boundaries = np.linspace(
            0,
            probe_steps,
            self.config.adaptive_candidate_count + 1,
            dtype=int,
        )
        drive = np.zeros(step_count, dtype=np.float64)
        position, velocity = self._initial_state(omega, seed, fixture_index)
        scores = []

        for candidate_index, frequency in enumerate(ordered_candidates):
            start = int(boundaries[candidate_index])
            stop = int(boundaries[candidate_index + 1])
            segment = self._normalized_sine(float(frequency), stop - start, dt)
            drive[start:stop] = segment
            target_work = 0.0
            for command in segment:
                force = coupling * command
                previous_velocity = velocity.copy()
                position, velocity = StellarModalRegulator._rk4_step(
                    position,
                    velocity,
                    force,
                    damping,
                    omega,
                    dt,
                )
                target = fixture.target_mode_index
                target_work += (
                    0.5
                    * force[target]
                    * (previous_velocity[target] + velocity[target])
                    * dt
                )
            scores.append(float(target_work))

        best_index = int(np.argmax(np.asarray(scores)))
        locked_frequency = float(ordered_candidates[best_index])
        remaining_steps = step_count - probe_steps
        drive[probe_steps:] = self._normalized_sine(
            locked_frequency, remaining_steps, dt
        )
        schedule = tuple(float(value) for value in ordered_candidates) + (
            locked_frequency,
        )
        return drive, locked_frequency, schedule, tuple(scores)

    def _initial_state(
        self,
        omega: np.ndarray,
        seed: int,
        fixture_index: int,
    ) -> tuple[np.ndarray, np.ndarray]:
        rng = np.random.default_rng(
            np.random.SeedSequence([seed, fixture_index, 0x46495844])
        )
        phases = rng.uniform(0.0, 2.0 * pi, size=omega.size)
        amplitude = sqrt(2.0 * self.config.initial_mode_energy)
        position = amplitude * np.cos(phases) / omega
        velocity = amplitude * np.sin(phases)
        return position, velocity

    def _normalized_sine(
        self,
        frequency_hz: float,
        step_count: int,
        dt: float,
    ) -> np.ndarray:
        if step_count <= 0:
            return np.zeros(0, dtype=np.float64)
        time_midpoints = (np.arange(step_count, dtype=np.float64) + 0.5) * dt
        raw = np.sin(2.0 * pi * frequency_hz * time_midpoints)
        raw_effort = float(np.sum(raw * raw) * dt)
        target_effort = self.config.drive_rms**2 * step_count * dt
        if raw_effort <= np.finfo(np.float64).tiny:
            raise FloatingPointError("sine segment has zero command effort")
        return raw * sqrt(target_effort / raw_effort)

    @staticmethod
    def _summarize(
        arm: ReferenceArm,
        runs: tuple[ReferenceRunResult, ...],
    ) -> ReferenceArmSummary:
        arm_runs = tuple(run for run in runs if run.arm == arm)
        fractions = np.asarray(
            [run.target_mode_energy_fraction for run in arm_runs], dtype=np.float64
        )
        energies = np.asarray(
            [run.target_mode_energy for run in arm_runs], dtype=np.float64
        )
        entropies = np.asarray(
            [run.normalized_modal_energy_entropy for run in arm_runs],
            dtype=np.float64,
        )
        efficiencies = np.asarray(
            [
                run.target_energy_per_command_effort
                for run in arm_runs
                if run.target_energy_per_command_effort is not None
            ],
            dtype=np.float64,
        )
        ddof = 1 if len(arm_runs) > 1 else 0
        efficiency_ddof = 1 if efficiencies.size > 1 else 0
        return ReferenceArmSummary(
            arm=arm,
            run_count=len(arm_runs),
            mean_target_mode_energy_fraction=float(np.mean(fractions)),
            sd_target_mode_energy_fraction=float(np.std(fractions, ddof=ddof)),
            mean_target_mode_energy=float(np.mean(energies)),
            mean_target_energy_per_command_effort=(
                float(np.mean(efficiencies)) if efficiencies.size else None
            ),
            sd_target_energy_per_command_effort=(
                float(np.std(efficiencies, ddof=efficiency_ddof))
                if efficiencies.size
                else None
            ),
            mean_modal_energy_entropy=float(np.mean(entropies)),
            mean_command_effort=float(
                np.mean([run.command_effort for run in arm_runs])
            ),
            max_relative_energy_balance_residual=max(
                run.relative_energy_balance_residual for run in arm_runs
            ),
        )

    @staticmethod
    def _build_gate(
        runs: tuple[ReferenceRunResult, ...],
        summaries: tuple[ReferenceArmSummary, ...],
        seed_count: int,
    ) -> StellarAdvantageGate:
        rule = (
            "stellar target-mode energy fraction must exceed exact ordinary tuning "
            "by more than 2x pooled sample SD over at least 3 seeds and 2 fixed fixtures"
        )
        by_arm = {summary.arm: summary for summary in summaries}
        stellar = by_arm["stellar_derived"]
        ordinary = by_arm["ordinary_tuned"]
        stellar_runs = {
            (run.fixture_name, run.seed): run
            for run in runs
            if run.arm == "stellar_derived"
        }
        ordinary_runs = {
            (run.fixture_name, run.seed): run
            for run in runs
            if run.arm == "ordinary_tuned"
        }
        if stellar_runs.keys() != ordinary_runs.keys():
            raise RuntimeError("stellar and ordinary arms are not paired")

        pair_keys = sorted(stellar_runs)
        pair_count = len(pair_keys)
        ordinary_wins = sum(
            ordinary_runs[key].target_mode_energy_fraction
            > stellar_runs[key].target_mode_energy_fraction
            for key in pair_keys
        )
        efficiency_ratios = [
            stellar_runs[key].target_energy_per_command_effort
            / ordinary_runs[key].target_energy_per_command_effort
            for key in pair_keys
            if stellar_runs[key].target_energy_per_command_effort is not None
            and ordinary_runs[key].target_energy_per_command_effort is not None
            and ordinary_runs[key].target_energy_per_command_effort > 0.0
        ]
        pooled_sd = (
            sqrt(
                (
                    (pair_count - 1) * stellar.sd_target_mode_energy_fraction**2
                    + (pair_count - 1) * ordinary.sd_target_mode_energy_fraction**2
                )
                / (2 * pair_count - 2)
            )
            if pair_count > 1
            else 0.0
        )
        difference = (
            stellar.mean_target_mode_energy_fraction
            - ordinary.mean_target_mode_energy_fraction
        )
        required = 2.0 * pooled_sd

        fixture_count = len({key[0] for key in pair_keys})
        if seed_count < 3 or fixture_count < 2:
            status = "UNDERPOWERED"
        elif difference > required:
            status = "STELLAR_ADVANTAGE"
        elif -difference > required:
            status = "ORDINARY_TUNING_ADVANTAGE"
        else:
            status = "NO_CLEAR_ADVANTAGE"

        return StellarAdvantageGate(
            status=status,
            primary_metric=PRIMARY_METRIC,
            stellar_mean=stellar.mean_target_mode_energy_fraction,
            ordinary_tuned_mean=ordinary.mean_target_mode_energy_fraction,
            stellar_minus_ordinary=difference,
            pooled_sd=pooled_sd,
            required_abs_difference=required,
            pair_count=pair_count,
            ordinary_wins=ordinary_wins,
            mean_stellar_to_tuned_efficiency_ratio=(
                float(np.mean(efficiency_ratios)) if efficiency_ratios else None
            ),
            rule=rule,
        )


__all__ = [
    "DEFAULT_FIXED_FIXTURES",
    "FixedModalFixture",
    "PRIMARY_METRIC",
    "REFERENCE_ARMS",
    "ReferenceAblationConfig",
    "ReferenceArm",
    "ReferenceArmSummary",
    "ReferenceRunResult",
    "StellarAdvantageGate",
    "StellarReferenceAblation",
    "StellarReferenceAblationResult",
]
