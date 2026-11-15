"""First-class chemistry dimensional analysis.

This is the cheap, honest chemistry action: parse a formula, count atoms, and
derive the subatomic ledger (protons, neutrons, electrons, charge, mass number).
It is useful for formula checks, reaction accounting, and AI tool use because the
result is deterministic and easy to verify. It is not a molecular dynamics,
toxicity, synthesis, thermodynamics, or bioactivity engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Dict, Mapping

from .periodic_table import PERIODIC_TABLE
from .reaction_balance import parse_formula


class ChemistryDimensionError(ValueError):
    """Raised when dimensional chemistry cannot account for a formula."""


@dataclass(frozen=True)
class ElementDimension:
    symbol: str
    atomic_number: int
    mass_number: int
    atomic_weight: float

    @property
    def common_neutrons(self) -> int:
        return self.mass_number - self.atomic_number


# Full identity coverage comes from the canonical 118-row NIST-aligned table.
# ``atomic_weight`` falls back to the NIST parenthesized reference mass number
# when an element has no standard atomic weight. The output identifies that
# distinction through the claim boundary and the periodic identity layer.
ELEMENTS: Mapping[str, ElementDimension] = MappingProxyType(
    {
        symbol: ElementDimension(
            symbol=symbol,
            atomic_number=element.atomic_number,
            mass_number=element.reference_mass_number,
            atomic_weight=(
                element.standard_atomic_weight
                if element.standard_atomic_weight is not None
                else float(element.reference_mass_number)
            ),
        )
        for symbol, element in PERIODIC_TABLE.items()
    }
)

CLAIM_BOUNDARY = [
    "formula-level dimensional accounting only",
    "all 118 identities come from the NIST SP 966 June 2024 table",
    "neutron counts use a reference/common isotope mass number, not an isotope-resolved sample",
    "molar mass uses standard atomic weight when present and the parenthesized reference mass otherwise",
    "not a thermodynamics, kinetics, synthesis, toxicity, or bioactivity claim",
]


def element_dimension(symbol: str) -> ElementDimension:
    """Return the dimensional row for an element symbol."""

    try:
        return ELEMENTS[symbol]
    except KeyError as exc:
        raise ChemistryDimensionError(
            f"element {symbol!r} is not in the local chemistry dimension table"
        ) from exc


def analyze_formula(formula: str) -> dict:
    """Analyze a chemical formula into atom/subatomic dimensional totals."""

    counts, charge = parse_formula(formula)
    atoms: Dict[str, dict] = {}
    totals = {
        "atoms": 0,
        "protons": 0,
        "neutrons_common_isotope": 0,
        "electrons": 0,
        "mass_number_common_isotope": 0,
        "molar_mass_g_mol": 0.0,
        "charge": int(charge),
    }
    for symbol in sorted(counts):
        count = int(counts[symbol])
        dim = element_dimension(symbol)
        protons = dim.atomic_number * count
        neutrons = dim.common_neutrons * count
        mass_number = dim.mass_number * count
        molar_mass = dim.atomic_weight * count
        atoms[symbol] = {
            "count": count,
            "atomic_number": dim.atomic_number,
            "mass_number_common_isotope": dim.mass_number,
            "protons": protons,
            "neutrons_common_isotope": neutrons,
            "electrons_neutral": protons,
            "molar_mass_g_mol": round(molar_mass, 6),
        }
        totals["atoms"] += count
        totals["protons"] += protons
        totals["neutrons_common_isotope"] += neutrons
        totals["mass_number_common_isotope"] += mass_number
        totals["molar_mass_g_mol"] += molar_mass
    totals["electrons"] = totals["protons"] - charge
    totals["molar_mass_g_mol"] = round(totals["molar_mass_g_mol"], 6)
    return {
        "schema_version": "scbe_chemistry_dimensions_v1",
        "formula": formula,
        "atoms": atoms,
        "totals": totals,
        "claim_boundary": list(CLAIM_BOUNDARY),
    }


def analyze_many(formulas: list[str]) -> dict:
    """Analyze several formulas and return a combined ledger."""

    rows = [analyze_formula(formula) for formula in formulas]
    combined = {
        "atoms": 0,
        "protons": 0,
        "neutrons_common_isotope": 0,
        "electrons": 0,
        "mass_number_common_isotope": 0,
        "molar_mass_g_mol": 0.0,
        "charge": 0,
    }
    for row in rows:
        for key in combined:
            combined[key] += row["totals"][key]
    combined["molar_mass_g_mol"] = round(combined["molar_mass_g_mol"], 6)
    return {
        "schema_version": "scbe_chemistry_dimensions_batch_v1",
        "formulas": formulas,
        "rows": rows,
        "combined_totals": combined,
        "claim_boundary": list(CLAIM_BOUNDARY),
    }
