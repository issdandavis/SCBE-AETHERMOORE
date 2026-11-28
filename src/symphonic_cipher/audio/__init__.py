"""
Symphonic Cipher - Audio Module
Stellar octave mapping and audio processing
"""

from .stellar_octave_mapping import StellarOctaveMapping, OctaveTranspositionResult
from .stellar_modal_regulator import (
    ArmSummary,
    ControlComparison,
    ControlledRegulationExperiment,
    ModalRegulationResult,
    RegulationGate,
    StellarModalRegulator,
    StellarModalRegulatorConfig,
)
from .stellar_reference_ablation import (
    DEFAULT_FIXED_FIXTURES,
    FixedModalFixture,
    ReferenceAblationConfig,
    ReferenceArmSummary,
    ReferenceRunResult,
    StellarAdvantageGate,
    StellarReferenceAblation,
    StellarReferenceAblationResult,
)

__all__ = [
    "ArmSummary",
    "ControlComparison",
    "ControlledRegulationExperiment",
    "DEFAULT_FIXED_FIXTURES",
    "FixedModalFixture",
    "ModalRegulationResult",
    "OctaveTranspositionResult",
    "RegulationGate",
    "ReferenceAblationConfig",
    "ReferenceArmSummary",
    "ReferenceRunResult",
    "StellarAdvantageGate",
    "StellarModalRegulator",
    "StellarModalRegulatorConfig",
    "StellarOctaveMapping",
    "StellarReferenceAblation",
    "StellarReferenceAblationResult",
]
