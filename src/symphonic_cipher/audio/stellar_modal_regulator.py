"""Measured stellar-derived control for a damped modal bank.

The stellar frequency is a reference used to construct an octave-related
actuator command. It is not an energy source. The actuator is represented by
an explicit forcing term, and every run reports its command effort, mechanical
work, damping loss, and numerical energy-balance residual.

The entropy reported here is the normalized Shannon entropy of the
time-averaged modal-energy distribution. It is not thermodynamic entropy.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import log2, pi, sqrt
from typing import Iterable, Literal

import numpy as np

from .stellar_octave_mapping import StellarOctaveMapping

ArmName = Literal["resonant", "detuned", "broadband", "no_drive"]

CONTROL_ARMS: tuple[ArmName, ...] = (
    "resonant",
    "detuned",
    "broadband",
    "no_drive",
)
ENTROPY_METRIC_NAME = "normalized_modal_energy_shannon_entropy"
CLAIM_SCOPE = "simulated_damped_modal_energy_distribution"


@dataclass(frozen=True)
class StellarModalRegulatorConfig:
    """Configuration for one fixed, size-matched oscillator bank.

    Frequencies are in hertz and time values are in seconds. The mode bank is
    driven according to

        x_i'' + 2*zeta*omega_i*x_i' + omega_i^2*x_i = coupling_i*u(t).

    All driven controls receive the same integral of ``u(t)^2``. This matches
    command effort, while delivered mechanical work is measured separately.
    """

    stellar_frequency_hz: float = 0.003
    octave_target_hz: float = 256.0
    mode_frequency_ratios: tuple[float, ...] = (0.72, 0.86, 1.0, 1.14, 1.32, 1.55)
    coupling_weights: tuple[float, ...] = (1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    target_mode_index: int = 2
    damping_ratio: float = 0.025
    duration_s: float = 0.6
    analysis_start_fraction: float = 0.5
    samples_per_fast_cycle: int = 64
    drive_rms: float = 1.0
    initial_mode_energy: float = 1.0e-6

    def __post_init__(self) -> None:
        mode_count = len(self.mode_frequency_ratios)
        if self.stellar_frequency_hz <= 0.0:
            raise ValueError("stellar_frequency_hz must be > 0")
        if self.octave_target_hz <= 0.0:
            raise ValueError("octave_target_hz must be > 0")
        if mode_count < 2:
            raise ValueError("at least two modes are required")
        if len(self.coupling_weights) != mode_count:
            raise ValueError("coupling_weights must match mode_frequency_ratios")
        if not 0 <= self.target_mode_index < mode_count:
            raise ValueError("target_mode_index is outside the mode bank")
        if any(ratio <= 0.0 for ratio in self.mode_frequency_ratios):
            raise ValueError("all mode frequency ratios must be > 0")
        if len(set(self.mode_frequency_ratios)) != mode_count:
            raise ValueError("mode frequency ratios must be distinct")
        if any(weight < 0.0 for weight in self.coupling_weights):
            raise ValueError("coupling weights must be >= 0")
        if self.coupling_weights[self.target_mode_index] == 0.0:
            raise ValueError("the target mode must have nonzero coupling")
        if not np.isclose(
            self.mode_frequency_ratios[self.target_mode_index],
            1.0,
            rtol=0.0,
            atol=1.0e-12,
        ):
            raise ValueError("the target mode frequency ratio must equal 1.0")
        if not 0.0 < self.damping_ratio < 1.0:
            raise ValueError("damping_ratio must be between 0 and 1")
        if self.duration_s <= 0.0:
            raise ValueError("duration_s must be > 0")
        if not 0.0 <= self.analysis_start_fraction < 1.0:
            raise ValueError("analysis_start_fraction must be in [0, 1)")
        if self.samples_per_fast_cycle < 32:
            raise ValueError("samples_per_fast_cycle must be >= 32")
        if self.drive_rms <= 0.0:
            raise ValueError("drive_rms must be > 0")
        if self.initial_mode_energy <= 0.0:
            raise ValueError("initial_mode_energy must be > 0")


@dataclass(frozen=True)
class ModalRegulationResult:
    """Measurements from one arm and one seed."""

    arm: ArmName
    seed: int
    stellar_reference_hz: float
    octave_count: int
    carrier_hz: float
    drive_frequency_hz: float | None
    mode_frequencies_hz: tuple[float, ...]
    modal_mean_energies: tuple[float, ...]
    target_mode_index: int
    target_energy_fraction: float
    normalized_modal_energy_entropy: float
    command_effort: float
    actuator_work: float
    damping_dissipation: float
    initial_energy: float
    final_energy: float
    energy_balance_residual: float
    relative_energy_balance_residual: float
    peak_abs_displacement: float
    integration_steps: int
    max_omega_dt: float
    metric_name: str = ENTROPY_METRIC_NAME
    claim_scope: str = CLAIM_SCOPE
    thermodynamic_entropy_claim: bool = False
    stellar_source_supplies_energy: bool = False


@dataclass(frozen=True)
class ArmSummary:
    """Multi-seed aggregate for one experiment arm."""

    arm: ArmName
    run_count: int
    mean_target_energy_fraction: float
    sd_target_energy_fraction: float
    mean_modal_energy_entropy: float
    sd_modal_energy_entropy: float
    mean_command_effort: float
    max_relative_energy_balance_residual: float


@dataclass(frozen=True)
class ControlComparison:
    """Two-standard-deviation comparison against one control."""

    control_arm: ArmName
    mean_difference: float
    pooled_sd: float
    required_difference: float
    passed: bool


@dataclass(frozen=True)
class RegulationGate:
    """Registered target-mode selectivity gate."""

    status: Literal["PASS", "FAIL", "UNDERPOWERED"]
    comparisons: tuple[ControlComparison, ...]
    rule: str

    @property
    def passed(self) -> bool:
        return self.status == "PASS"


@dataclass(frozen=True)
class ControlledRegulationExperiment:
    """All raw runs, aggregates, and the predeclared control gate."""

    runs: tuple[ModalRegulationResult, ...]
    summaries: tuple[ArmSummary, ...]
    gate: RegulationGate

    def summary_for(self, arm: ArmName) -> ArmSummary:
        """Return the aggregate for ``arm``."""

        for summary in self.summaries:
            if summary.arm == arm:
                return summary
        raise KeyError(arm)


class StellarModalRegulator:
    """Run a stellar-derived reference against a controlled modal simulation."""

    def __init__(self, config: StellarModalRegulatorConfig | None = None) -> None:
        self.config = config or StellarModalRegulatorConfig()
        self._octave_mapping = StellarOctaveMapping()
        self._transposition = self._octave_mapping.transpose(
            self.config.stellar_frequency_hz,
            self.config.octave_target_hz,
        )
        self._carrier_hz = self._transposition.human_freq

    @property
    def carrier_hz(self) -> float:
        """Octave-transposed reference frequency used by the target mode."""

        return self._carrier_hz

    @property
    def mode_frequencies_hz(self) -> tuple[float, ...]:
        """Natural frequencies of the fixed mode bank."""

        return tuple(
            self._carrier_hz * ratio for ratio in self.config.mode_frequency_ratios
        )

    def run_arm(self, arm: ArmName, seed: int = 0) -> ModalRegulationResult:
        """Run one registered arm with deterministic seeded initial conditions."""

        if arm not in CONTROL_ARMS:
            raise ValueError(f"unknown arm {arm!r}; expected one of {CONTROL_ARMS}")
        if not isinstance(seed, (int, np.integer)):
            raise TypeError("seed must be an integer")
        if seed < 0:
            raise ValueError("seed must be >= 0")

        frequencies = np.asarray(self.mode_frequencies_hz, dtype=np.float64)
        omega = 2.0 * pi * frequencies
        damping = 2.0 * self.config.damping_ratio * omega
        coupling = np.asarray(self.config.coupling_weights, dtype=np.float64)

        max_frequency = float(np.max(frequencies))
        step_count = max(
            2,
            int(
                np.ceil(
                    self.config.duration_s
                    * max_frequency
                    * self.config.samples_per_fast_cycle
                )
            ),
        )
        dt = self.config.duration_s / step_count
        time_midpoints = (np.arange(step_count, dtype=np.float64) + 0.5) * dt
        drive, drive_frequency = self._build_drive(arm, int(seed), time_midpoints, dt)

        phase_rng = np.random.default_rng(
            np.random.SeedSequence([int(seed), 0x5354424C])
        )
        phases = phase_rng.uniform(0.0, 2.0 * pi, size=frequencies.size)
        energy_per_mode = self.config.initial_mode_energy
        position = np.sqrt(2.0 * energy_per_mode) * np.cos(phases) / omega
        velocity = np.sqrt(2.0 * energy_per_mode) * np.sin(phases)

        initial_modal_energy = self._modal_energy(position, velocity, omega)
        initial_energy = float(np.sum(initial_modal_energy))
        actuator_work = 0.0
        damping_dissipation = 0.0
        peak_abs_displacement = float(np.max(np.abs(position)))
        analysis_start = int(self.config.analysis_start_fraction * step_count)
        modal_energy_sum = np.zeros_like(frequencies)
        analysis_samples = 0

        for step, command in enumerate(drive):
            force = coupling * command
            previous_velocity = velocity.copy()
            position, velocity = self._rk4_step(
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
            peak_abs_displacement = max(
                peak_abs_displacement, float(np.max(np.abs(position)))
            )

            if step >= analysis_start:
                modal_energy_sum += self._modal_energy(position, velocity, omega)
                analysis_samples += 1

        final_modal_energy = self._modal_energy(position, velocity, omega)
        final_energy = float(np.sum(final_modal_energy))
        mean_modal_energy = modal_energy_sum / analysis_samples
        mean_energy_total = float(np.sum(mean_modal_energy))
        if mean_energy_total <= np.finfo(np.float64).tiny:
            target_fraction = 0.0
            modal_entropy = 0.0
        else:
            energy_probabilities = mean_modal_energy / mean_energy_total
            target_fraction = float(energy_probabilities[self.config.target_mode_index])
            modal_entropy = self._normalized_shannon_entropy(energy_probabilities)

        energy_balance_residual = (
            final_energy - initial_energy + damping_dissipation - actuator_work
        )
        balance_scale = max(
            initial_energy,
            final_energy,
            abs(actuator_work),
            damping_dissipation,
            np.finfo(np.float64).tiny,
        )
        relative_balance_residual = abs(energy_balance_residual) / balance_scale

        measured = np.asarray(
            [
                target_fraction,
                modal_entropy,
                actuator_work,
                damping_dissipation,
                final_energy,
                relative_balance_residual,
                peak_abs_displacement,
            ]
        )
        if not np.all(np.isfinite(measured)):
            raise FloatingPointError(
                "modal simulation produced a non-finite measurement"
            )

        return ModalRegulationResult(
            arm=arm,
            seed=int(seed),
            stellar_reference_hz=self.config.stellar_frequency_hz,
            octave_count=self._transposition.octaves,
            carrier_hz=self._carrier_hz,
            drive_frequency_hz=drive_frequency,
            mode_frequencies_hz=tuple(float(value) for value in frequencies),
            modal_mean_energies=tuple(float(value) for value in mean_modal_energy),
            target_mode_index=self.config.target_mode_index,
            target_energy_fraction=target_fraction,
            normalized_modal_energy_entropy=modal_entropy,
            command_effort=float(np.sum(drive * drive) * dt),
            actuator_work=actuator_work,
            damping_dissipation=damping_dissipation,
            initial_energy=initial_energy,
            final_energy=final_energy,
            energy_balance_residual=energy_balance_residual,
            relative_energy_balance_residual=relative_balance_residual,
            peak_abs_displacement=peak_abs_displacement,
            integration_steps=step_count,
            max_omega_dt=float(np.max(omega) * dt),
        )

    def run_controlled_experiment(
        self,
        seeds: Iterable[int] = (3, 11, 29, 47, 71),
    ) -> ControlledRegulationExperiment:
        """Run all matched arms and apply the registered multi-seed gate.

        A PASS requires resonant target-mode energy fraction to beat every
        control by more than twice the pooled sample standard deviation. With
        fewer than three distinct seeds, the result is explicitly
        UNDERPOWERED rather than pass or fail.
        """

        provided_seeds = tuple(seeds)
        if not provided_seeds:
            raise ValueError("at least one seed is required")
        if not all(isinstance(seed, (int, np.integer)) for seed in provided_seeds):
            raise TypeError("every seed must be an integer")
        normalized_seeds = tuple(int(seed) for seed in provided_seeds)
        if any(seed < 0 for seed in normalized_seeds):
            raise ValueError("seeds must be >= 0")
        if len(set(normalized_seeds)) != len(normalized_seeds):
            raise ValueError("seeds must be distinct")

        runs = tuple(
            self.run_arm(arm, seed) for seed in normalized_seeds for arm in CONTROL_ARMS
        )
        summaries = tuple(self._summarize(arm, runs) for arm in CONTROL_ARMS)
        gate = self._build_gate(summaries, len(normalized_seeds))
        return ControlledRegulationExperiment(runs=runs, summaries=summaries, gate=gate)

    def _build_drive(
        self,
        arm: ArmName,
        seed: int,
        time_midpoints: np.ndarray,
        dt: float,
    ) -> tuple[np.ndarray, float | None]:
        if arm == "no_drive":
            return np.zeros_like(time_midpoints), None

        target_frequency = self.mode_frequencies_hz[self.config.target_mode_index]
        if arm == "resonant":
            drive_frequency: float | None = target_frequency
            raw = np.sin(2.0 * pi * target_frequency * time_midpoints)
        elif arm == "detuned":
            other_frequencies = [
                frequency
                for index, frequency in enumerate(self.mode_frequencies_hz)
                if index != self.config.target_mode_index
            ]
            nearest = min(
                other_frequencies, key=lambda value: abs(log2(value / target_frequency))
            )
            drive_frequency = sqrt(target_frequency * nearest)
            raw = np.sin(2.0 * pi * drive_frequency * time_midpoints)
        else:
            drive_frequency = None
            noise_rng = np.random.default_rng(
                np.random.SeedSequence([seed, 0x42524F44])
            )
            raw = noise_rng.standard_normal(time_midpoints.size)
            raw -= np.mean(raw)

        raw_effort = float(np.sum(raw * raw) * dt)
        target_effort = self.config.drive_rms**2 * self.config.duration_s
        if raw_effort <= np.finfo(np.float64).tiny:
            raise FloatingPointError("drive waveform has zero effort")
        return raw * sqrt(target_effort / raw_effort), drive_frequency

    @staticmethod
    def _rk4_step(
        position: np.ndarray,
        velocity: np.ndarray,
        force: np.ndarray,
        damping: np.ndarray,
        omega: np.ndarray,
        dt: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        omega_squared = omega * omega

        def acceleration(x: np.ndarray, v: np.ndarray) -> np.ndarray:
            return force - damping * v - omega_squared * x

        k1_x = velocity
        k1_v = acceleration(position, velocity)
        k2_x = velocity + 0.5 * dt * k1_v
        k2_v = acceleration(position + 0.5 * dt * k1_x, velocity + 0.5 * dt * k1_v)
        k3_x = velocity + 0.5 * dt * k2_v
        k3_v = acceleration(position + 0.5 * dt * k2_x, velocity + 0.5 * dt * k2_v)
        k4_x = velocity + dt * k3_v
        k4_v = acceleration(position + dt * k3_x, velocity + dt * k3_v)

        next_position = position + (dt / 6.0) * (k1_x + 2.0 * k2_x + 2.0 * k3_x + k4_x)
        next_velocity = velocity + (dt / 6.0) * (k1_v + 2.0 * k2_v + 2.0 * k3_v + k4_v)
        return next_position, next_velocity

    @staticmethod
    def _modal_energy(
        position: np.ndarray,
        velocity: np.ndarray,
        omega: np.ndarray,
    ) -> np.ndarray:
        return 0.5 * (velocity * velocity + (omega * position) ** 2)

    @staticmethod
    def _normalized_shannon_entropy(probabilities: np.ndarray) -> float:
        positive = probabilities[probabilities > 0.0]
        if positive.size <= 1:
            return 0.0
        entropy = -float(np.sum(positive * np.log2(positive)))
        return entropy / log2(probabilities.size)

    @staticmethod
    def _summarize(
        arm: ArmName,
        runs: tuple[ModalRegulationResult, ...],
    ) -> ArmSummary:
        arm_runs = tuple(run for run in runs if run.arm == arm)
        fractions = np.asarray([run.target_energy_fraction for run in arm_runs])
        entropies = np.asarray(
            [run.normalized_modal_energy_entropy for run in arm_runs]
        )
        ddof = 1 if len(arm_runs) > 1 else 0
        return ArmSummary(
            arm=arm,
            run_count=len(arm_runs),
            mean_target_energy_fraction=float(np.mean(fractions)),
            sd_target_energy_fraction=float(np.std(fractions, ddof=ddof)),
            mean_modal_energy_entropy=float(np.mean(entropies)),
            sd_modal_energy_entropy=float(np.std(entropies, ddof=ddof)),
            mean_command_effort=float(
                np.mean([run.command_effort for run in arm_runs])
            ),
            max_relative_energy_balance_residual=max(
                run.relative_energy_balance_residual for run in arm_runs
            ),
        )

    @staticmethod
    def _build_gate(
        summaries: tuple[ArmSummary, ...],
        seed_count: int,
    ) -> RegulationGate:
        rule = (
            "resonant mean target-energy fraction must exceed every control "
            "by more than 2x pooled sample SD; at least 3 distinct seeds"
        )
        if seed_count < 3:
            return RegulationGate(status="UNDERPOWERED", comparisons=(), rule=rule)

        by_arm = {summary.arm: summary for summary in summaries}
        resonant = by_arm["resonant"]
        comparisons = []
        for control_arm in ("detuned", "broadband", "no_drive"):
            control = by_arm[control_arm]
            pooled_sd = sqrt(
                (
                    (seed_count - 1) * resonant.sd_target_energy_fraction**2
                    + (seed_count - 1) * control.sd_target_energy_fraction**2
                )
                / (2 * seed_count - 2)
            )
            difference = (
                resonant.mean_target_energy_fraction
                - control.mean_target_energy_fraction
            )
            required = 2.0 * pooled_sd
            comparisons.append(
                ControlComparison(
                    control_arm=control_arm,
                    mean_difference=difference,
                    pooled_sd=pooled_sd,
                    required_difference=required,
                    passed=difference > required,
                )
            )

        status: Literal["PASS", "FAIL"] = (
            "PASS" if all(comparison.passed for comparison in comparisons) else "FAIL"
        )
        return RegulationGate(status=status, comparisons=tuple(comparisons), rule=rule)


__all__ = [
    "ArmName",
    "ArmSummary",
    "CLAIM_SCOPE",
    "CONTROL_ARMS",
    "ControlComparison",
    "ControlledRegulationExperiment",
    "ENTROPY_METRIC_NAME",
    "ModalRegulationResult",
    "RegulationGate",
    "StellarModalRegulator",
    "StellarModalRegulatorConfig",
]
