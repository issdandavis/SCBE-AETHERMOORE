from __future__ import annotations

import numpy as np

from src.governance.runtime_gate import RuntimeGate


def test_close_per_axis_deviations_raise_null_space_anomaly() -> None:
    gate = RuntimeGate(coords_backend="stats")
    gate._centroid = np.array([0.4, 0.2, 0.5, 0.1, 0.2, 0.3])
    near_centroid = [0.401, 0.199, 0.502, 0.101, 0.198, 0.301]

    assert gate._null_space_anomaly(near_centroid) > 0.9


def test_lumpy_coordinates_are_not_null_space_hiding() -> None:
    gate = RuntimeGate(coords_backend="stats")
    gate._centroid = np.array([0.4, 0.2, 0.5, 0.1, 0.2, 0.3])

    assert gate._null_space_anomaly([0.9, 0.1, 0.7, 0.0, 0.4, 0.2]) == 0.0


def test_uniform_coordinates_receive_secondary_anomaly_signal() -> None:
    gate = RuntimeGate(coords_backend="stats")
    gate._centroid = np.zeros(6)

    assert gate._null_space_anomaly([0.5] * 6) == 0.5
