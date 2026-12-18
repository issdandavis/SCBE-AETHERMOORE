"""Tiny autoregressive policy over block-token ids.

A GRU reads the id stream (BOS first) and predicts the next id. At each step
the logits are masked to the ids legal for that slot (slot = step % 6), so
the model can only emit grammatical blocks: every sample decodes, and the
only thing left to learn is *which* grammatical blocks stand up.
"""
from __future__ import annotations

from typing import List, Tuple

import torch
import torch.nn as nn

from .schema import N_FIELDS, BlockTokenizer


class BlockPolicy(nn.Module):
    def __init__(self, tok: BlockTokenizer, d_model: int = 64, hidden: int = 128):
        super().__init__()
        self.tok = tok
        self.emb = nn.Embedding(tok.vocab_size, d_model)
        self.gru = nn.GRU(d_model, hidden, batch_first=True)
        self.head = nn.Linear(hidden, tok.vocab_size)
        masks = torch.tensor([tok.legal_mask(s) for s in range(N_FIELDS)], dtype=torch.bool)
        self.register_buffer("masks", masks)

    def sample(self, batch: int, n_blocks: int, greedy: bool = False
               ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Returns ids [batch, n_blocks*6], summed log-probs [batch], summed entropy [batch]."""
        dev = self.masks.device
        x = torch.full((batch, 1), self.tok.bos_id, dtype=torch.long, device=dev)
        h = None
        ids: List[torch.Tensor] = []
        logp = torch.zeros(batch, device=dev)
        ent = torch.zeros(batch, device=dev)
        for t in range(n_blocks * N_FIELDS):
            out, h = self.gru(self.emb(x), h)
            logits = self.head(out[:, -1])
            logits = logits.masked_fill(~self.masks[t % N_FIELDS], float("-inf"))
            dist = torch.distributions.Categorical(logits=logits)
            a = logits.argmax(-1) if greedy else dist.sample()
            logp = logp + dist.log_prob(a)
            ent = ent + dist.entropy()
            ids.append(a)
            x = a.unsqueeze(1)
        return torch.stack(ids, 1), logp, ent
