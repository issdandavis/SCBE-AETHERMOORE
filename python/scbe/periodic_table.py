"""Canonical physical element identities and deterministic six-lane views.

This module keeps two things deliberately separate:

* ``PeriodicElement`` is an identity/measurement row for a physical element.
* ``six_lane_embedding`` is a derived SCBE routing view of that row.

The routing view does not create chemical information and is not a claim about
orbitals, bonding, reactivity, or a material sample.  It only gives the token
system a stable way to place the 118 identities into KO/AV/RU/CA/UM/DR lanes.

Identity and display-weight values follow the NIST SP 966 June 2024 periodic
table.  Parenthesized NIST values are represented as ``reference_mass_number``
with ``standard_atomic_weight=None``.  NIST describes those parenthesized
values as the mass number of the longest-lived isotope.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, Mapping

try:
    from .periodic_identity import PERIODIC_IDENTITIES as _CANONICAL_IDENTITIES
except ImportError:  # older worktrees predate the identity-only module
    _CANONICAL_IDENTITIES = None

Tongue = Literal["KO", "AV", "RU", "CA", "UM", "DR"]
TONGUES: tuple[Tongue, ...] = ("KO", "AV", "RU", "CA", "UM", "DR")

NIST_PERIODIC_TABLE_URL = (
    "https://www.nist.gov/system/files/documents/2024/06/25/"
    "NIST_periodictable_June24_iupac.pdf"
)
IUPAC_PERIODIC_TABLE_URL = "https://iupac.org/what-we-do/periodic-table-of-elements/"


@dataclass(frozen=True, slots=True)
class PeriodicElement:
    """One physical element identity plus explicitly derived routing helpers."""

    atomic_number: int
    symbol: str
    name: str
    period: int
    physical_group: int | None
    block: Literal["s", "p", "d", "f"]
    standard_atomic_weight: float | None
    reference_mass_number: int

    @property
    def Z(self) -> int:
        """Compatibility alias used by older chemistry surfaces."""

        return self.atomic_number

    @property
    def group(self) -> int:
        """Routing group; f-block rows use lane 3 without claiming group 3."""

        return self.physical_group if self.physical_group is not None else 3

    @property
    def routing_valence(self) -> int:
        """A coarse routing coordinate, not a physical oxidation-state claim."""

        if self.physical_group in (1, 2):
            return int(self.physical_group)
        if self.physical_group is not None and 13 <= self.physical_group <= 18:
            return min(self.physical_group - 10, 18 - self.physical_group)
        return 2

    @property
    def valence(self) -> int:
        """Compatibility alias for the explicitly nonphysical routing valence."""

        return self.routing_valence

    @property
    def electronegativity(self) -> float | None:
        """Pauling value where the previous audited table supplied one."""

        return _PAULING_ELECTRONEGATIVITY.get(self.symbol)

    @property
    def witness_stable(self) -> bool:
        """Legacy routing flag for group-18 identities, not nuclear stability."""

        return self.physical_group == 18

    def identity_dict(self) -> dict[str, Any]:
        return {
            "atomic_number": self.atomic_number,
            "symbol": self.symbol,
            "name": self.name,
            "period": self.period,
            "physical_group": self.physical_group,
            "block": self.block,
            "standard_atomic_weight": self.standard_atomic_weight,
            "reference_mass_number": self.reference_mass_number,
            "source": "NIST SP 966 (June 2024)",
        }


# (atomic number, symbol, name, abridged standard atomic weight or None,
#  reference/common isotope mass number).  The isotope number is a deterministic
# accounting coordinate.  It is not an isotope-resolved sample measurement.
_ELEMENT_ROWS: tuple[tuple[int, str, str, float | None, int], ...] = (
    (1, "H", "Hydrogen", 1.008, 1),
    (2, "He", "Helium", 4.0026, 4),
    (3, "Li", "Lithium", 6.94, 7),
    (4, "Be", "Beryllium", 9.0122, 9),
    (5, "B", "Boron", 10.81, 11),
    (6, "C", "Carbon", 12.011, 12),
    (7, "N", "Nitrogen", 14.007, 14),
    (8, "O", "Oxygen", 15.999, 16),
    (9, "F", "Fluorine", 18.998, 19),
    (10, "Ne", "Neon", 20.180, 20),
    (11, "Na", "Sodium", 22.990, 23),
    (12, "Mg", "Magnesium", 24.305, 24),
    (13, "Al", "Aluminum", 26.982, 27),
    (14, "Si", "Silicon", 28.085, 28),
    (15, "P", "Phosphorus", 30.974, 31),
    (16, "S", "Sulfur", 32.06, 32),
    (17, "Cl", "Chlorine", 35.45, 35),
    (18, "Ar", "Argon", 39.95, 40),
    (19, "K", "Potassium", 39.098, 39),
    (20, "Ca", "Calcium", 40.078, 40),
    (21, "Sc", "Scandium", 44.956, 45),
    (22, "Ti", "Titanium", 47.867, 48),
    (23, "V", "Vanadium", 50.942, 51),
    (24, "Cr", "Chromium", 51.996, 52),
    (25, "Mn", "Manganese", 54.938, 55),
    (26, "Fe", "Iron", 55.845, 56),
    (27, "Co", "Cobalt", 58.933, 59),
    (28, "Ni", "Nickel", 58.693, 58),
    (29, "Cu", "Copper", 63.546, 63),
    (30, "Zn", "Zinc", 65.38, 64),
    (31, "Ga", "Gallium", 69.723, 69),
    (32, "Ge", "Germanium", 72.630, 74),
    (33, "As", "Arsenic", 74.922, 75),
    (34, "Se", "Selenium", 78.971, 80),
    (35, "Br", "Bromine", 79.904, 79),
    (36, "Kr", "Krypton", 83.798, 84),
    (37, "Rb", "Rubidium", 85.468, 85),
    (38, "Sr", "Strontium", 87.62, 88),
    (39, "Y", "Yttrium", 88.906, 89),
    (40, "Zr", "Zirconium", 91.224, 90),
    (41, "Nb", "Niobium", 92.906, 93),
    (42, "Mo", "Molybdenum", 95.95, 98),
    (43, "Tc", "Technetium", None, 97),
    (44, "Ru", "Ruthenium", 101.07, 102),
    (45, "Rh", "Rhodium", 102.91, 103),
    (46, "Pd", "Palladium", 106.42, 106),
    (47, "Ag", "Silver", 107.87, 107),
    (48, "Cd", "Cadmium", 112.41, 114),
    (49, "In", "Indium", 114.82, 115),
    (50, "Sn", "Tin", 118.71, 120),
    (51, "Sb", "Antimony", 121.76, 121),
    (52, "Te", "Tellurium", 127.60, 130),
    (53, "I", "Iodine", 126.90, 127),
    (54, "Xe", "Xenon", 131.29, 132),
    (55, "Cs", "Cesium", 132.91, 133),
    (56, "Ba", "Barium", 137.33, 138),
    (57, "La", "Lanthanum", 138.91, 139),
    (58, "Ce", "Cerium", 140.12, 140),
    (59, "Pr", "Praseodymium", 140.91, 141),
    (60, "Nd", "Neodymium", 144.24, 142),
    (61, "Pm", "Promethium", None, 145),
    (62, "Sm", "Samarium", 150.36, 152),
    (63, "Eu", "Europium", 151.96, 153),
    (64, "Gd", "Gadolinium", 157.25, 158),
    (65, "Tb", "Terbium", 158.93, 159),
    (66, "Dy", "Dysprosium", 162.50, 164),
    (67, "Ho", "Holmium", 164.93, 165),
    (68, "Er", "Erbium", 167.26, 166),
    (69, "Tm", "Thulium", 168.93, 169),
    (70, "Yb", "Ytterbium", 173.05, 174),
    (71, "Lu", "Lutetium", 174.97, 175),
    (72, "Hf", "Hafnium", 178.49, 180),
    (73, "Ta", "Tantalum", 180.95, 181),
    (74, "W", "Tungsten", 183.84, 184),
    (75, "Re", "Rhenium", 186.21, 187),
    (76, "Os", "Osmium", 190.23, 192),
    (77, "Ir", "Iridium", 192.22, 193),
    (78, "Pt", "Platinum", 195.08, 195),
    (79, "Au", "Gold", 196.97, 197),
    (80, "Hg", "Mercury", 200.59, 202),
    (81, "Tl", "Thallium", 204.38, 205),
    (82, "Pb", "Lead", 207.2, 208),
    (83, "Bi", "Bismuth", 208.98, 209),
    (84, "Po", "Polonium", None, 209),
    (85, "At", "Astatine", None, 210),
    (86, "Rn", "Radon", None, 222),
    (87, "Fr", "Francium", None, 223),
    (88, "Ra", "Radium", None, 226),
    (89, "Ac", "Actinium", None, 227),
    (90, "Th", "Thorium", 232.04, 232),
    (91, "Pa", "Protactinium", 231.04, 231),
    (92, "U", "Uranium", 238.03, 238),
    (93, "Np", "Neptunium", None, 237),
    (94, "Pu", "Plutonium", None, 244),
    (95, "Am", "Americium", None, 243),
    (96, "Cm", "Curium", None, 247),
    (97, "Bk", "Berkelium", None, 247),
    (98, "Cf", "Californium", None, 251),
    (99, "Es", "Einsteinium", None, 252),
    (100, "Fm", "Fermium", None, 257),
    (101, "Md", "Mendelevium", None, 258),
    (102, "No", "Nobelium", None, 259),
    (103, "Lr", "Lawrencium", None, 262),
    (104, "Rf", "Rutherfordium", None, 267),
    (105, "Db", "Dubnium", None, 268),
    (106, "Sg", "Seaborgium", None, 269),
    (107, "Bh", "Bohrium", None, 270),
    (108, "Hs", "Hassium", None, 269),
    (109, "Mt", "Meitnerium", None, 277),
    (110, "Ds", "Darmstadtium", None, 281),
    (111, "Rg", "Roentgenium", None, 282),
    (112, "Cn", "Copernicium", None, 285),
    (113, "Nh", "Nihonium", None, 286),
    (114, "Fl", "Flerovium", None, 290),
    (115, "Mc", "Moscovium", None, 290),
    (116, "Lv", "Livermorium", None, 293),
    (117, "Ts", "Tennessine", None, 294),
    (118, "Og", "Oganesson", None, 294),
)


_PAULING_ELECTRONEGATIVITY: Mapping[str, float] = MappingProxyType(
    {
        "H": 2.20,
        "He": 0.0,
        "Li": 0.98,
        "Be": 1.57,
        "B": 2.04,
        "C": 2.55,
        "N": 3.04,
        "O": 3.44,
        "F": 3.98,
        "Ne": 0.0,
        "Na": 0.93,
        "Mg": 1.31,
        "Al": 1.61,
        "Si": 1.90,
        "P": 2.19,
        "S": 2.58,
        "Cl": 3.16,
        "Ar": 0.0,
        "K": 0.82,
        "Ca": 1.00,
        "Fe": 1.83,
        "Cu": 1.90,
        "Zn": 1.65,
        "Br": 2.96,
        "Ag": 1.93,
        "I": 2.66,
        "Au": 2.54,
        "Pb": 2.33,
    }
)


def _period_group_block(
    atomic_number: int,
) -> tuple[int, int | None, Literal["s", "p", "d", "f"]]:
    if atomic_number <= 2:
        period = 1
        group = 1 if atomic_number == 1 else 18
    elif atomic_number <= 10:
        period = 2
        offset = atomic_number - 3
        group = offset + 1 if offset < 2 else offset + 11
    elif atomic_number <= 18:
        period = 3
        offset = atomic_number - 11
        group = offset + 1 if offset < 2 else offset + 11
    elif atomic_number <= 36:
        period = 4
        group = atomic_number - 18
    elif atomic_number <= 54:
        period = 5
        group = atomic_number - 36
    elif atomic_number <= 86:
        period = 6
        if atomic_number <= 56:
            group = atomic_number - 54
        elif atomic_number == 57:
            group = 3
        elif atomic_number <= 71:
            group = None
        else:
            group = atomic_number - 68
    else:
        period = 7
        if atomic_number <= 88:
            group = atomic_number - 86
        elif atomic_number == 89:
            group = 3
        elif atomic_number <= 103:
            group = None
        else:
            group = atomic_number - 100

    if 58 <= atomic_number <= 71 or 90 <= atomic_number <= 103:
        block: Literal["s", "p", "d", "f"] = "f"
    elif group in (1, 2) or atomic_number == 2:
        block = "s"
    elif group is not None and 13 <= group <= 18:
        block = "p"
    else:
        block = "d"
    return period, group, block


def _build_table() -> dict[str, PeriodicElement]:
    if [row[0] for row in _ELEMENT_ROWS] != list(range(1, 119)):
        raise RuntimeError(
            "periodic table must contain contiguous atomic numbers 1..118"
        )
    table: dict[str, PeriodicElement] = {}
    for atomic_number, symbol, name, weight, reference_mass in _ELEMENT_ROWS:
        fallback_period, fallback_group, fallback_block = _period_group_block(
            atomic_number
        )
        identity = (
            _CANONICAL_IDENTITIES.get(symbol)
            if _CANONICAL_IDENTITIES is not None
            else None
        )
        if _CANONICAL_IDENTITIES is not None and identity is None:
            raise RuntimeError(f"canonical periodic identity is missing {symbol}")
        if identity is None:
            period, group, block = fallback_period, fallback_group, fallback_block
        else:
            if identity.atomic_number != atomic_number:
                raise RuntimeError(
                    f"periodic identity mismatch for {symbol}: "
                    f"{identity.atomic_number} != {atomic_number}"
                )
            period = identity.period
            block = identity.block
            # The identity-only table uses group 3 as an f-block address
            # convention.  The physical property row keeps that distinction
            # explicit with None while retaining group 3 as its routing alias.
            group = None if block == "f" else identity.group
            if (period, group, block) != (
                fallback_period,
                fallback_group,
                fallback_block,
            ):
                raise RuntimeError(f"period/group/block mismatch for {symbol}")
        table[symbol] = PeriodicElement(
            atomic_number=atomic_number,
            symbol=symbol,
            name=name,
            period=period,
            physical_group=group,
            block=block,
            standard_atomic_weight=weight,
            reference_mass_number=reference_mass,
        )
    return table


PERIODIC_TABLE: Mapping[str, PeriodicElement] = MappingProxyType(_build_table())
PERIODIC_BY_ATOMIC_NUMBER: Mapping[int, PeriodicElement] = MappingProxyType(
    {row.atomic_number: row for row in PERIODIC_TABLE.values()}
)
_PERIODIC_BY_NAME: Mapping[str, PeriodicElement] = MappingProxyType(
    {row.name.casefold(): row for row in PERIODIC_TABLE.values()}
)
_SYMBOL_BY_CASEFOLD: Mapping[str, str] = MappingProxyType(
    {symbol.casefold(): symbol for symbol in PERIODIC_TABLE}
)


def periodic_element(value: str | int) -> PeriodicElement | None:
    """Resolve an atomic number, symbol, or full element name."""

    if isinstance(value, int):
        return PERIODIC_BY_ATOMIC_NUMBER.get(value)
    key = value.strip().casefold()
    symbol = _SYMBOL_BY_CASEFOLD.get(key)
    if symbol is not None:
        return PERIODIC_TABLE[symbol]
    return _PERIODIC_BY_NAME.get(key)


_PERIOD_BOUNDS = {
    1: (1, 2),
    2: (3, 10),
    3: (11, 18),
    4: (19, 36),
    5: (37, 54),
    6: (55, 86),
    7: (87, 118),
}
_BLOCK_COORDINATE = {"s": -1.0, "f": -1.0 / 3.0, "d": 1.0 / 3.0, "p": 1.0}
_TRIT_THRESHOLDS: Mapping[Tongue, float] = MappingProxyType(
    {"KO": 0.20, "AV": 0.20, "RU": 0.20, "CA": 0.20, "UM": 0.045, "DR": 0.20}
)


def _trit(value: float, threshold: float) -> int:
    if value > threshold:
        return 1
    if value < -threshold:
        return -1
    return 0


def six_lane_embedding(element: PeriodicElement) -> dict[str, Any]:
    """Derive a bounded six-lane routing view from one physical identity.

    KO is group position, AV is period depth, RU is global atomic-number
    progression, CA is the s/f/d/p block sector, UM is reference neutron excess,
    and DR is position inside the element's period.  These are deterministic
    coordinates for routing and comparison only.
    """

    start, end = _PERIOD_BOUNDS[element.period]
    local_fraction = (element.atomic_number - start) / max(1, end - start)
    values: dict[Tongue, float] = {
        "KO": (element.group - 9.5) / 8.5,
        "AV": (element.period - 4.0) / 3.0,
        "RU": (element.atomic_number - 59.5) / 58.5,
        "CA": _BLOCK_COORDINATE[element.block],
        "UM": (element.reference_mass_number - (2.0 * element.atomic_number))
        / max(1.0, float(element.reference_mass_number)),
        "DR": (2.0 * local_fraction) - 1.0,
    }
    bounded = {
        lane: round(max(-1.0, min(1.0, value)), 9) for lane, value in values.items()
    }
    trits = {lane: _trit(bounded[lane], _TRIT_THRESHOLDS[lane]) for lane in TONGUES}
    return {
        "schema_version": "scbe_periodic_six_lane_embedding_v1",
        "lane_order": list(TONGUES),
        "values": bounded,
        "trits": trits,
        "derived_from": {
            "atomic_number": element.atomic_number,
            "period": element.period,
            "physical_group": element.physical_group,
            "routing_group": element.group,
            "block": element.block,
            "reference_mass_number": element.reference_mass_number,
        },
        "claim_boundary": "deterministic token-routing view; not additional Shannon information or a chemical-property model",
    }


_ELEMENT_FRAGMENT = re.compile(r"[A-Z][a-z]?")


def resolve_periodic_token(token: str) -> dict[str, Any]:
    """Resolve chemistry or return an information-bearing review disposition."""

    raw = token.strip()
    exact = periodic_element(raw)
    if exact is not None:
        return {
            "schema_version": "scbe_periodic_resolution_v1",
            "status": "RESOLVED",
            "kind": "element",
            "input": token,
            "element": exact.identity_dict(),
            "six_lane_embedding": six_lane_embedding(exact),
            "reason": "exact element symbol or name",
        }
    if not raw:
        return {
            "schema_version": "scbe_periodic_resolution_v1",
            "status": "NOT_APPLICABLE",
            "kind": None,
            "input": token,
            "reason": "empty token",
        }

    # Current IUPAC symbols contain one or two letters.  A longer plain
    # title-case word (Run, Can, Map, ...) belongs to the language lane unless
    # some other formula marker is present.  This keeps the atomic side from
    # claiming ordinary action words while preserving REVIEW for unknown
    # symbol-sized inputs such as Xx and chemistry-shaped inputs such as NaXx2.
    if re.fullmatch(r"[A-Z][a-z]{2,}", raw):
        return {
            "schema_version": "scbe_periodic_resolution_v1",
            "status": "NOT_APPLICABLE",
            "kind": None,
            "input": token,
            "reason": "plain title-case word is outside the one-or-two-letter element symbol space",
        }

    parse_error: str | None = None
    counts: Mapping[str, int] = {}
    charge = 0
    try:
        from .reaction_balance import parse_formula

        parsed, charge = parse_formula(raw)
        counts = dict(parsed)
    except (IndexError, TypeError, ValueError) as exc:
        parse_error = str(exc)

    unknown = sorted(symbol for symbol in counts if symbol not in PERIODIC_TABLE)
    if counts and not unknown:
        # ``parse_formula`` preserves first-seen symbol order.  Keep that order
        # in the routing packet so FeCl does not silently become Cl/Fe even
        # though dimensional totals are commutative.
        ordered_symbols = list(counts)
        return {
            "schema_version": "scbe_periodic_resolution_v1",
            "status": "RESOLVED",
            "kind": "formula",
            "input": token,
            "composition": dict(counts),
            "charge": int(charge),
            "elements": [
                PERIODIC_TABLE[symbol].identity_dict() for symbol in ordered_symbols
            ],
            "six_lane_embeddings": {
                symbol: six_lane_embedding(PERIODIC_TABLE[symbol])
                for symbol in ordered_symbols
            },
            "reason": "formula parsed and every element identity resolved",
        }

    fragments = _ELEMENT_FRAGMENT.findall(raw)
    known_fragments = sorted({part for part in fragments if part in PERIODIC_TABLE})
    unknown_fragments = sorted(
        {part for part in fragments if part not in PERIODIC_TABLE} | set(unknown)
    )
    has_chemistry_marker = bool(re.search(r"\d|[()[\]{}.^+\-·]", raw))
    has_multiple_symbol_starts = len(re.findall(r"[A-Z]", raw)) >= 2
    looks_like_single_symbol = bool(re.fullmatch(r"[A-Z][a-z]?", raw))
    if (
        has_chemistry_marker
        or has_multiple_symbol_starts
        or looks_like_single_symbol
        or counts
    ):
        return {
            "schema_version": "scbe_periodic_resolution_v1",
            "status": "REVIEW",
            "kind": "chemistry_candidate",
            "input": token,
            "reason": "chemistry-shaped token could not be fully resolved",
            "known_fragments": known_fragments,
            "unknown_fragments": unknown_fragments,
            "parse_error": parse_error,
            "next_action": "review capitalization, formula grammar, and unknown element symbols",
        }
    return {
        "schema_version": "scbe_periodic_resolution_v1",
        "status": "NOT_APPLICABLE",
        "kind": None,
        "input": token,
        "reason": "token is not shaped like an element identity or chemical formula",
    }
