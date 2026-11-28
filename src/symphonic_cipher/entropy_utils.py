"""Probability-mass and Shannon-entropy helpers for histogram observables.

``numpy.histogram(..., density=True)`` returns a probability *density*, not a
probability per bin. For unequal-width bins, each slot's probability mass is
``density[i] * (edge[i + 1] - edge[i])``. Entropy must operate on those masses.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def density_bin_probability_masses(
    density: Sequence[float] | np.ndarray,
    bin_edges: Sequence[float] | np.ndarray,
) -> np.ndarray:
    """Convert per-bin density to normalized probability mass.

    Every slot is multiplied by its own bin width before normalization. This is
    valid for both equal- and unequal-width histograms.
    """

    density_array = np.asarray(density, dtype=np.float64)
    edges = np.asarray(bin_edges, dtype=np.float64)
    if density_array.ndim != 1 or edges.ndim != 1:
        raise ValueError("density and bin_edges must be one-dimensional")
    if edges.size != density_array.size + 1:
        raise ValueError("bin_edges must contain exactly one more value than density")
    if not np.all(np.isfinite(density_array)) or not np.all(np.isfinite(edges)):
        raise ValueError("density and bin_edges must be finite")
    if np.any(density_array < 0.0):
        raise ValueError("density must be nonnegative")

    widths = np.diff(edges)
    if np.any(widths <= 0.0):
        raise ValueError("bin edges must be strictly increasing")
    masses = density_array * widths
    total_mass = float(np.sum(masses))
    if total_mass <= np.finfo(np.float64).tiny:
        return np.zeros_like(masses)
    return masses / total_mass


def shannon_entropy_from_probability_masses(
    probability_masses: Sequence[float] | np.ndarray,
) -> float:
    """Compute Shannon entropy in bits from nonnegative probability masses."""

    masses = np.asarray(probability_masses, dtype=np.float64)
    if masses.ndim != 1:
        raise ValueError("probability_masses must be one-dimensional")
    if not np.all(np.isfinite(masses)):
        raise ValueError("probability_masses must be finite")
    if np.any(masses < 0.0):
        raise ValueError("probability_masses must be nonnegative")
    total = float(np.sum(masses))
    if total <= np.finfo(np.float64).tiny:
        return 0.0
    probabilities = masses / total
    positive = probabilities[probabilities > 0.0]
    return -float(np.sum(positive * np.log2(positive)))


def histogram_probability_masses(
    samples: Sequence[float] | np.ndarray,
    bins: int | Sequence[float] | np.ndarray = 16,
    histogram_range: tuple[float, float] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Build a density histogram and return bin-width-corrected masses."""

    values = np.asarray(samples, dtype=np.float64).reshape(-1)
    if not np.all(np.isfinite(values)):
        raise ValueError("histogram samples must be finite")
    if values.size == 0:
        if isinstance(bins, int):
            if bins < 1:
                raise ValueError("bins must be >= 1")
            low, high = histogram_range if histogram_range is not None else (0.0, 1.0)
            edges = np.linspace(low, high, bins + 1, dtype=np.float64)
        else:
            edges = np.asarray(bins, dtype=np.float64)
        return np.zeros(edges.size - 1, dtype=np.float64), edges

    density, edges = np.histogram(
        values,
        bins=bins,
        range=histogram_range,
        density=True,
    )
    masses = density_bin_probability_masses(density, edges)
    return masses, edges


def histogram_shannon_entropy(
    samples: Sequence[float] | np.ndarray,
    bins: int | Sequence[float] | np.ndarray = 16,
    histogram_range: tuple[float, float] | None = None,
) -> float:
    """Compute bin-width-corrected histogram entropy in bits."""

    masses, _ = histogram_probability_masses(samples, bins, histogram_range)
    return shannon_entropy_from_probability_masses(masses)


__all__ = [
    "density_bin_probability_masses",
    "histogram_probability_masses",
    "histogram_shannon_entropy",
    "shannon_entropy_from_probability_masses",
]
