"""Bin-width-aware histogram entropy tests."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from src.symphonic_cipher.entropy_utils import (
    density_bin_probability_masses,
    histogram_probability_masses,
    histogram_shannon_entropy,
    shannon_entropy_from_probability_masses,
)
from src.symphonic_cipher.scbe_aethermoore.governance.grand_unified import (
    compute_entropy as governance_entropy,
)
from src.symphonic_cipher.scbe_aethermoore.mass_system_grok import (
    compute_entropy as mass_system_entropy,
)
from src.symphonic_cipher.scbe_aethermoore.unified import (
    ETA_MAX,
    ETA_MIN,
    compute_entropy as unified_entropy,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_density_is_multiplied_by_each_unequal_bin_width():
    samples = np.asarray([0.1, 0.2, 1.1, 5.1])
    edges = np.asarray([0.0, 1.0, 3.0, 10.0])
    density, returned_edges = np.histogram(samples, bins=edges, density=True)

    masses = density_bin_probability_masses(density, returned_edges)

    np.testing.assert_allclose(masses, [0.5, 0.25, 0.25])
    assert shannon_entropy_from_probability_masses(masses) == pytest.approx(1.5)


def test_public_histogram_path_returns_probability_mass_per_slot():
    masses, edges = histogram_probability_masses(
        [0.1, 0.2, 1.1, 5.1], bins=[0.0, 1.0, 3.0, 10.0]
    )

    np.testing.assert_allclose(masses, [0.5, 0.25, 0.25])
    np.testing.assert_allclose(edges, [0.0, 1.0, 3.0, 10.0])
    assert sum(masses) == pytest.approx(1.0)


def test_entropy_is_invariant_to_rescaling_samples_and_bin_edges():
    values = np.asarray([0.1, 0.2, 1.1, 5.1])
    edges = np.asarray([0.0, 1.0, 3.0, 10.0])

    original = histogram_shannon_entropy(values, bins=edges)
    rescaled = histogram_shannon_entropy(values * 10.0, bins=edges * 10.0)

    assert original == pytest.approx(rescaled)


def test_empty_histogram_has_zero_mass_and_entropy():
    masses, edges = histogram_probability_masses([], bins=[0.0, 1.0, 4.0])

    np.testing.assert_array_equal(masses, [0.0, 0.0])
    np.testing.assert_array_equal(edges, [0.0, 1.0, 4.0])
    assert histogram_shannon_entropy([], bins=[0.0, 1.0, 4.0]) == 0.0


def test_packaged_9d_entropy_call_sites_use_probability_mass():
    values = [0.1, 0.2, 1.1, 5.1]
    expected_four_bin_entropy = histogram_shannon_entropy(values, bins=4)

    assert mass_system_entropy(values) == pytest.approx(expected_four_bin_entropy)
    assert governance_entropy(np.asarray(values)) == pytest.approx(
        histogram_shannon_entropy(values, bins=16)
    )
    assert unified_entropy(values) == pytest.approx(
        max(ETA_MIN, min(ETA_MAX, expected_four_bin_entropy + ETA_MIN))
    )


@pytest.mark.parametrize(
    ("module_name", "filename", "bins"),
    [
        (
            "src.symphonic_cipher._legacy_production_entropy_test",
            "scbe_aethermoore_v2.1_production.py",
            16,
        ),
        (
            "src.symphonic_cipher._legacy_kyber_entropy_test",
            "scbe_aethermoore_kyber_v2.1.py",
            4,
        ),
    ],
)
def test_legacy_9d_entropy_call_sites_use_probability_mass(module_name, filename, bins):
    path = REPOSITORY_ROOT / "src" / "symphonic_cipher" / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    values = [0.1, 0.2, 1.1, 5.1]

    assert module.compute_entropy(values) == pytest.approx(
        histogram_shannon_entropy(values, bins=bins)
    )


@pytest.mark.parametrize(
    ("density", "edges"),
    [
        ([0.5, 0.5], [0.0, 1.0]),
        ([0.5, 0.5], [0.0, 1.0, 1.0]),
        ([-0.1, 1.1], [0.0, 1.0, 2.0]),
        ([float("nan")], [0.0, 1.0]),
    ],
)
def test_invalid_density_or_edges_fail_closed(density, edges):
    with pytest.raises(ValueError):
        density_bin_probability_masses(density, edges)
