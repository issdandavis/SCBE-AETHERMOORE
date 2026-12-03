"""Bidirectional A* must return the same optimum as A* on the same voxel graph.

Both searches use hyperbolic distance as edge cost and heuristic, so A* is optimal. The bidirectional
search used to stop when min f(forward) + min f(backward) >= best meeting cost. That rule stops early
and returned a longer path than A* on about half of random pairs (up to 17% longer). The standard rule
for consistent heuristics stops when either frontier's min f reaches the best meeting cost.
"""

import numpy as np
import pytest

from src.crypto.hyperpath_finder import HyperpathFinder
from src.crypto.octree import HyperbolicOctree


def _random_finder(seed: int, points: int = 2500) -> HyperpathFinder:
    rng = np.random.default_rng(seed)
    octree = HyperbolicOctree(grid_size=16, max_depth=4)
    for _ in range(points):
        p = rng.normal(size=3)
        p *= rng.uniform(0, 0.93) / np.linalg.norm(p)
        octree.insert(p, "light_realm")
    return HyperpathFinder(octree, grid_size=16)


@pytest.mark.parametrize("seed", range(6))
def test_bidirectional_matches_a_star_optimum(seed):
    finder = _random_finder(seed)
    cells = sorted(finder.occupied)
    assert len(cells) > 50
    rng = np.random.default_rng(1000 + seed)
    compared = 0
    for _ in range(25):
        start = finder.idx_to_coord(cells[rng.integers(len(cells))])
        goal = finder.idx_to_coord(cells[rng.integers(len(cells))])
        one = finder.a_star(start, goal)
        two = finder.bidirectional_a_star(start, goal)
        assert one.success == two.success
        if one.success:
            compared += 1
            assert two.cost == pytest.approx(one.cost, rel=1e-9, abs=1e-12)
            assert np.allclose(two.path[0], one.path[0]) and np.allclose(two.path[-1], one.path[-1])
    assert compared > 10
