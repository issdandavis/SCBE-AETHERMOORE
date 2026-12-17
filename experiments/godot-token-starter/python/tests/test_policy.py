import torch

from tongue_blocks.policy import BlockPolicy
from tongue_blocks.schema import Grid, SacredTongueBlockTokenizer
from tongue_blocks.stability import check


def test_samples_are_always_grammatical():
    torch.manual_seed(0)
    tok = SacredTongueBlockTokenizer(Grid())
    pol = BlockPolicy(tok)
    ids, logp, ent = pol.sample(64, 4)
    assert ids.shape == (64, 24) and logp.shape == (64,)
    assert torch.isfinite(logp).all() and (ent > 0).all()
    for row in ids.tolist():
        blocks = tok.decode_ids(row)          # raises if any id is in the wrong slot
        assert len(blocks) == 4
        tok.from_text(tok.to_text(blocks))
        check(blocks)                         # never crashes on a sample


def test_gradient_flows():
    tok = SacredTongueBlockTokenizer()
    pol = BlockPolicy(tok)
    _, logp, _ = pol.sample(8, 2)
    (-logp.mean()).backward()
    assert pol.head.weight.grad is not None and pol.head.weight.grad.abs().sum() > 0
