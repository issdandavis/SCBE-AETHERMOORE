import random

import pytest

from tongue_blocks import tongues as T
from tongue_blocks.schema import Block, Grid, PlainBlockTokenizer, SacredTongueBlockTokenizer


def test_each_tongue_is_bijective():
    for c in T.TONGUE_ORDER:
        toks = [T.byte_to_token(b, c) for b in range(256)]
        assert len(set(toks)) == 256
        assert all(T.token_to_byte(t, c) == b for b, t in enumerate(toks))


def test_known_ss1_tokens():
    # byte 0 and 255 per the SS1 tables (prefix[hi]'suffix[lo])
    assert T.byte_to_token(0x00, "ko") == "sil'a"
    assert T.byte_to_token(0xFF, "ko") == "vara'esh"
    assert T.byte_to_token(0x12, "dr") == "tharn'i"


def test_cross_tongue_collisions_exist_and_need_positional_tongues():
    col = T.cross_tongue_collisions()
    assert "oath'ar" in col and set(col["oath'ar"]) == {"ru", "dr"}
    assert len(col) > 0


def _rand_blocks(rng, n, grid):
    lim = grid.field_limits()
    return [Block.from_fields([rng.randrange(l) for l in lim]) for _ in range(n)]


@pytest.mark.parametrize("cls", [SacredTongueBlockTokenizer, PlainBlockTokenizer])
def test_round_trip_ids_and_text(cls):
    rng = random.Random(1)
    tok = cls(Grid())
    for _ in range(200):
        blocks = _rand_blocks(rng, rng.randint(1, 8), tok.grid)
        assert tok.decode_ids(tok.encode_ids(blocks)) == blocks
        assert tok.from_text(tok.to_text(blocks)) == blocks


def test_wrong_slot_id_rejected():
    tok = SacredTongueBlockTokenizer()
    ids = tok.encode_ids([Block(0, 1, 0, 1)])
    ids[1], ids[2] = ids[2], ids[1]
    with pytest.raises(ValueError):
        tok.decode_ids(ids)


def test_token_from_wrong_tongue_rejected():
    tok = SacredTongueBlockTokenizer()
    text = tok.to_text([Block(0, 1, 0, 1)]).split()
    text[0] = T.byte_to_token(0, "av")  # TYPE slot is ko
    with pytest.raises(ValueError):
        tok.from_text(" ".join(text))


def test_legal_mask_matches_grid():
    tok = SacredTongueBlockTokenizer(Grid(4, 5, 3))
    lim = tok.grid.field_limits()
    for s in range(6):
        assert sum(tok.legal_mask(s)) == lim[s]
