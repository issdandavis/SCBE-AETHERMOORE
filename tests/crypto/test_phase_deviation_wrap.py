"""phase_deviation must stay in [0, 1] for any pair of phases.

np.angle returns phases in (-π, π]; the tongue table runs up to DR = 5π/3. Two such phases can differ
by more than 2π, and the old single reflection returned -0.5667 for (-0.9π, 5π/3).
"""

import math

import numpy as np
import pytest

from src.crypto.geo_seal import TONGUE_PHASES as GEO_PHASES
from src.crypto.geo_seal import phase_deviation as geo_phase_deviation
from src.geoseal import phase_deviation as plain_phase_deviation

FUNCS = [geo_phase_deviation, plain_phase_deviation]


@pytest.mark.parametrize("dev", FUNCS)
def test_far_apart_phases_stay_in_unit_interval(dev):
    # 5π/3 is -π/3 on the circle, so the gap is 0.9π - π/3 = 0.5667π.
    assert dev(-0.9 * math.pi, 5 * math.pi / 3) == pytest.approx(0.5666666667, rel=1e-9)


@pytest.mark.parametrize("dev", FUNCS)
def test_random_phases_match_circular_distance(dev):
    rng = np.random.default_rng(7)
    for a, b in rng.uniform(-3 * math.pi, 3 * math.pi, size=(2000, 2)):
        expected = abs((a - b + math.pi) % (2 * math.pi) - math.pi) / math.pi
        got = dev(float(a), float(b))
        assert 0.0 <= got <= 1.0
        assert got == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize("dev", FUNCS)
def test_tongue_table_values_unchanged(dev):
    phases = list(GEO_PHASES.values())
    for a in phases:
        for b in phases:
            diff = abs(a - b)
            old = (2 * math.pi - diff if diff > math.pi else diff) / math.pi
            assert dev(a, b) == pytest.approx(old, abs=1e-12)
    assert dev(None, 0.0) == 1.0
