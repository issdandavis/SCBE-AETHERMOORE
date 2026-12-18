"""REINFORCE on the exact stability check.

Physics is not differentiable, so it is never a loss here. Each sampled
structure goes through the rejection filter (greedy_accept): blocks that
would make the structure unstable or invalid are dropped. The reward is
    R = (#blocks kept) + height_weight * (height of the kept structure)
and the policy gradient is  -(R - baseline) * log pi(sequence).

Usage:
    python -m tongue_blocks.train_reinforce --iters 150 --batch 128 --blocks 5
    python -m tongue_blocks.train_reinforce --godot-port 5055   # also settle-test the best sample in Godot
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import time
from pathlib import Path

import numpy as np
import torch

from .policy import BlockPolicy
from .schema import Grid, PlainBlockTokenizer, SacredTongueBlockTokenizer
from .stability import check, greedy_accept


def reward_of(blocks, grid, height_weight):
    kept = greedy_accept(blocks, grid)
    h = max((b.box()[1][1] for b in kept), default=0)
    return len(kept) + height_weight * h, len(kept), h


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--iters", type=int, default=150)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--blocks", type=int, default=5)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--entropy", type=float, default=0.0)
    ap.add_argument("--height-weight", type=float, default=1.0)
    ap.add_argument("--tokenizer", choices=["tongues", "plain"], default="tongues")
    ap.add_argument("--grid", type=int, nargs=3, default=[6, 8, 6], metavar=("GX", "GY", "GZ"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=str, default="runs/reinforce")
    ap.add_argument("--godot-port", type=int, default=0, help="if set, settle-test the final greedy sample")
    a = ap.parse_args(argv)

    torch.manual_seed(a.seed); random.seed(a.seed); np.random.seed(a.seed)
    torch.set_num_threads(1)
    grid = Grid(*a.grid)
    tok = SacredTongueBlockTokenizer(grid) if a.tokenizer == "tongues" else PlainBlockTokenizer(grid)
    pol = BlockPolicy(tok)
    opt = torch.optim.Adam(pol.parameters(), lr=a.lr)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    log = open(out / "log.csv", "w", newline="")
    w = csv.writer(log, lineterminator="\n")
    w.writerow(["iter", "mean_reward", "mean_kept", "mean_height", "frac_all_kept", "seconds"])
    t0 = time.time()
    for it in range(a.iters):
        ids, logp, ent = pol.sample(a.batch, a.blocks)
        stats = [reward_of(tok.decode_ids(row), grid, a.height_weight) for row in ids.tolist()]
        R = torch.tensor([s[0] for s in stats], dtype=torch.float32)
        adv = (R - R.mean()) / (R.std() + 1e-6)
        loss = -(adv * logp).mean() - a.entropy * ent.mean()
        opt.zero_grad(); loss.backward(); opt.step()
        kept = np.array([s[1] for s in stats]); hts = np.array([s[2] for s in stats])
        row = [it, R.mean().item(), kept.mean(), hts.mean(), float((kept == a.blocks).mean()), time.time() - t0]
        w.writerow(row); log.flush()
        if it % 10 == 0 or it == a.iters - 1:
            print(f"iter {it:4d}  R {row[1]:6.2f}  kept {row[2]:4.2f}/{a.blocks}  height {row[3]:4.2f}  all-kept {row[4]:.2f}  {row[5]:6.1f}s", flush=True)
    log.close()

    with torch.no_grad():
        ids, _, _ = pol.sample(1, a.blocks, greedy=True)
    blocks = tok.decode_ids(ids[0].tolist())
    rep = check(blocks, grid)
    sample = {"text": tok.to_text(blocks), "blocks": [b.to_dict() for b in blocks],
              "stable": rep.stable, "reason": rep.reason, "height": rep.height}
    print("greedy sample:", json.dumps(sample, indent=1))
    if a.godot_port:
        from .bridge import GodotBridge, settled
        with GodotBridge(port=a.godot_port) as g:
            r = g.settle(blocks)
            sample["godot"] = r
            sample["godot_settled"] = settled(r)
            print("godot settle:", r)
    (out / "greedy_sample.json").write_text(json.dumps(sample, indent=1))
    torch.save(pol.state_dict(), out / "policy.pt")


if __name__ == "__main__":
    main()
