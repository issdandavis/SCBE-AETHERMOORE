import random

from tongue_blocks.schema import Block, Grid
from tongue_blocks.stability import (check, check_sequence, greedy_accept,
                                     naive_recursive_com_check, contacts)

CUBE, BEAM, SLAB, PILLAR = 0, 1, 2, 3
WOOD, STONE, IRON = 0, 1, 2


def S(*blocks, margin=0.02):
    return check(list(blocks), Grid(), margin).stable


def test_basic_cases():
    assert S(Block(CUBE, 0, 0, 0))
    assert not S(Block(CUBE, 0, 1, 0))                      # floating
    assert S(Block(CUBE, 0, 0, 0), Block(CUBE, 0, 1, 0))    # stacked
    assert S(Block(PILLAR, 2, 0, 2), Block(CUBE, 2, 2, 2))  # pillar height is 2


def test_cantilever_and_counterweight():
    base = Block(CUBE, 0, 0, 0)
    beam_end = Block(BEAM, 0, 1, 0, mat=WOOD)       # beam spans x 0..3, supported only on x 0..1
    assert not S(base, beam_end)
    assert S(base, Block(BEAM, 0, 1, 0), Block(CUBE, 0, 2, 0, mat=IRON))       # heavy counterweight holds it
    assert not S(base, Block(BEAM, 0, 1, 0), Block(CUBE, 0, 2, 0, mat=WOOD))   # light one does not
    assert S(Block(CUBE, 1, 0, 0), Block(BEAM, 0, 1, 0))                       # centred beam


def test_bridge_is_stable_but_naive_rule_says_no():
    blocks = [Block(CUBE, 0, 0, 0), Block(CUBE, 2, 0, 0), Block(BEAM, 0, 1, 0)]
    assert check(blocks).stable
    assert naive_recursive_com_check(blocks) is False


def test_edge_balance_needs_margin_to_fail():
    blocks = [Block(CUBE, 0, 0, 0), Block(SLAB, 0, 1, 0)]  # slab COM exactly on the cube's corner
    assert check(blocks, margin=0.0).stable
    assert not check(blocks, margin=0.02).stable


def test_invalid_structures():
    r = check([Block(CUBE, 0, 0, 0), Block(CUBE, 0, 0, 0)])
    assert not r.valid and "overlap" in r.reason
    assert not check([Block(BEAM, 5, 0, 0)]).valid          # runs past x = 6
    assert not check([Block(PILLAR, 0, 7, 0)]).valid        # runs past y = 8


def test_construction_order_matters():
    cubes = [Block(CUBE, 0, 0, 0), Block(CUBE, 2, 0, 0)]
    beam = Block(BEAM, 0, 1, 0)
    assert check_sequence(cubes + [beam]).stable
    assert not check_sequence([beam] + cubes).stable


def test_greedy_accept_drops_only_bad_blocks():
    seq = [Block(CUBE, 0, 0, 0), Block(CUBE, 4, 3, 4), Block(CUBE, 0, 1, 0)]
    assert greedy_accept(seq) == [seq[0], seq[2]]


def test_lp_matches_naive_rule_when_every_block_has_one_support():
    """On single-support structures the naive rule is exact, so both must agree."""
    rng = random.Random(7)
    grid = Grid()
    agree = n = 0
    for _ in range(4000):
        blocks = []
        for _ in range(rng.randint(1, 5)):
            t = rng.choice([CUBE, BEAM, SLAB, PILLAR])
            blocks.append(Block(t, rng.randrange(4), rng.randrange(4), rng.randrange(4), rng.randrange(4), rng.randrange(3)))
        r = check(blocks, grid, margin=0.0)
        if not r.valid:
            continue
        per = {}
        for i, j, _ in contacts(blocks):
            per[i] = per.get(i, 0) + 1
        if any(per.get(i, 0) != 1 for i in range(len(blocks))):
            continue
        n += 1
        agree += r.stable == naive_recursive_com_check(blocks)
    assert n > 200
    assert agree == n
