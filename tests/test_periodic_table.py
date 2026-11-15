"""Canonical periodic identities and information-bearing review behavior."""

from __future__ import annotations

from python.scbe.chemistry_dimensions import analyze_formula
from python.scbe.periodic_table import (
    PERIODIC_BY_ATOMIC_NUMBER,
    PERIODIC_TABLE,
    TONGUES,
    periodic_element,
    resolve_periodic_token,
    six_lane_embedding,
)
from python.scbe.token_lookup import lookup_token


def test_periodic_table_has_every_identity_exactly_once() -> None:
    assert len(PERIODIC_TABLE) == 118
    assert list(PERIODIC_BY_ATOMIC_NUMBER) == list(range(1, 119))
    assert len({row.symbol for row in PERIODIC_TABLE.values()}) == 118
    assert len({row.name for row in PERIODIC_TABLE.values()}) == 118


def test_anchor_elements_match_physical_identity_rows() -> None:
    assert periodic_element("H").name == "Hydrogen"
    assert periodic_element("oxygen").atomic_number == 8
    assert periodic_element(26).symbol == "Fe"
    og = periodic_element("Og")
    assert og.name == "Oganesson"
    assert og.atomic_number == 118
    assert og.reference_mass_number == 294
    assert og.standard_atomic_weight is None


def test_f_block_keeps_physical_group_uncertainty_separate_from_routing() -> None:
    cerium = periodic_element("Ce")
    assert cerium.block == "f"
    assert cerium.physical_group is None
    assert cerium.group == 3

    lanthanum = periodic_element("La")
    assert lanthanum.block == "d"
    assert lanthanum.physical_group == 3


def test_six_lane_embedding_is_total_bounded_and_trinary() -> None:
    for element in PERIODIC_TABLE.values():
        view = six_lane_embedding(element)
        assert tuple(view["lane_order"]) == TONGUES
        assert set(view["values"]) == set(TONGUES)
        assert set(view["trits"]) == set(TONGUES)
        assert all(-1.0 <= value <= 1.0 for value in view["values"].values())
        assert set(view["trits"].values()) <= {-1, 0, 1}


def test_full_table_drives_formula_dimensional_accounting() -> None:
    row = analyze_formula("XeF2")
    assert row["atoms"]["Xe"]["atomic_number"] == 54
    assert row["totals"]["atoms"] == 3
    assert row["totals"]["protons"] == 72


def test_resolution_distinguishes_resolved_review_and_not_applicable() -> None:
    resolved = resolve_periodic_token("Ca(OH)2")
    review = resolve_periodic_token("NaXx2")
    ordinary = resolve_periodic_token("compiler")

    assert resolved["status"] == "RESOLVED"
    assert resolved["composition"] == {"Ca": 1, "H": 2, "O": 2}
    assert review["status"] == "REVIEW"
    assert review["known_fragments"] == ["Na"]
    assert review["unknown_fragments"] == ["Xx"]
    assert ordinary["status"] == "NOT_APPLICABLE"


def test_plain_action_words_do_not_leak_into_atomic_review() -> None:
    for token in ("Run", "Can", "Map", "Use"):
        row = resolve_periodic_token(token)
        assert row["status"] == "NOT_APPLICABLE"

    # Unknown symbol-sized and formula-shaped inputs remain information-bearing
    # review packets rather than being silently discarded.
    assert resolve_periodic_token("Xx")["status"] == "REVIEW"
    assert resolve_periodic_token("NaXx2")["status"] == "REVIEW"


def test_lookup_review_outputs_information_instead_of_closing() -> None:
    row = lookup_token("NaXx2")

    assert row["material_resolution"]["status"] == "REVIEW"
    assert row["material"]["status"] == "REVIEW"
    assert row["material"]["review"]["unknown_fragments"] == ["Xx"]
    assert row["material"]["review"]["next_action"]
