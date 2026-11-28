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

__all__ = [
    "ArmSummary",
    "ControlComparison",
    "ControlledRegulationExperiment",
    "ModalRegulationResult",
    "OctaveTranspositionResult",
    "RegulationGate",
    "StellarModalRegulator",
    "StellarModalRegulatorConfig",
    "StellarOctaveMapping",
]
