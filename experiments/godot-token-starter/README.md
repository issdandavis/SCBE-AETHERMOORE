# Godot physics-checked token training starter

A model writes structures as Six Sacred Tongues token streams, an exact
stability check scores them, and REINFORCE trains on that score. Godot is
used to sanity-check results with real rigid-body physics and to pack
accepted structures into fast-drawing chunks.

## What is tested and what is not

| Part | Status |
|---|---|
| `python/tongue_blocks/tongues.py` SS1 codec | tested (bijective per tongue, known tokens) |
| `schema.py` block grammar + two tokenizers | tested (round trips, wrong-slot and wrong-tongue rejection) |
| `stability.py` LP equilibrium check | tested (cantilever, counterweight, bridge, edge balance, overlap, bounds, build order, 4,000 random single-support structures agree with the COM rule) |
| `bridge.py` JSON-lines client | tested against a fake server, **not against Godot** |
| `policy.py` + `train_reinforce.py` | run here on CPU, 3 seeds (see Results) |
| `godot/*.gd` | **unrun**: no Godot install here. Check in Godot 4.4+ before relying on it |

Run the tests: `cd python && python -m pytest -q tests` (needs numpy, scipy, torch, pytest).

## Tokens

A block is six bytes `[TYPE, X, Y, Z, ROT, MAT]`, (X, Y, Z) = minimum corner
cell. Field *i* is written in tongue *i* of `ko av ru ca um dr`, with the
SS1 codec from SCBE-AETHERMOORE `packages/sixtongues/sixtongues.py`:
`byte -> prefix[hi nibble]'suffix[lo nibble]`. The field-to-tongue order is
a choice made for this starter, not part of SCBE.

Finding from your tables: tokens are unique inside each tongue, but 10
strings exist in both Runethic and Draumric (e.g. `oath'ar`, `tharn'on`),
because those two tongues share the prefixes `tharn` and `oath` and five
suffixes. A
mixed stream only decodes if each position's tongue is known. This starter
fixes the tongue by position (the same rule as `blend`/`unblend` in
six-tongues-geoseal), so decoding is exact.

Model ids are `slot * 256 + byte`. At each step the policy's logits are
masked to the legal values for that slot, so every sample is grammatical.
To plug in another tokenizer, implement `BlockTokenizer` in `schema.py`.

Block types: cube 1×1×1, beam 3×1×1 (rot 1/3 turns it to z), slab 2×1×2,
pillar 1×2×1. Materials: wood 0.6, stone 2.4, iron 7.8 (relative density).

## The five fixes to the original pipeline

1. **Physics is not a loss.** It is non-differentiable. Here it is a reward
   (REINFORCE) and a rejection filter (`greedy_accept`), which can also
   build a fine-tuning set from accepted samples.
2. **No stress data from rigid bodies, so check statics exactly.** Every
   load-bearing contact on this grid is a horizontal face, so all contact
   forces are vertical. The structure can stand iff non-negative corner
   forces balance force and both tipping moments on every block: a linear
   program (SciPy HiGHS). Assumptions: rigid, compression-only contacts, no
   friction on side faces (so it is conservative against friction-wedged
   blocks). The rule "COM of each block plus everything on it inside its
   support polygon" is exact only when each block has one supporter. It
   rejects a stable beam bridging two cubes; `test_bridge_is_stable_but_naive_rule_says_no` shows it.
3. **Godot/Jolt are not a reproducible anchor.** `project.godot` keeps physics
   on the main thread so runs repeat on one machine. The Python check is the
   training signal; the Godot settle test only cross-checks it.
4. **`--headless` renders nothing.** The settle server only reads physics
   state. Depth or normal passes for a vision model need a real display or
   Xvfb, without `--headless`.
5. **ONNX in Godot RL Agents needs the C# (.NET) build.** Nothing here
   depends on it; the policy runs in Python.

## Results (CPU here, batch 128, 5 blocks, 6×8×6 grid)

Reward = blocks kept by the filter + height of the kept structure.

| seed | iter 0 reward | iter 299 reward | blocks kept | all 5 kept |
|---|---|---|---|---|
| 0 | 1.00 | 7.00 | 5.00/5 | 100% |
| 1 | 1.28 | 7.00 | 5.00/5 | 100% |
| 2 | 1.05 | 7.00 | 5.00/5 | 100% |

On the 6×8×6 grid the policy learns to emit only valid, stable blocks
(from about 0.5 of 5 kept to 5 of 5) but does **not** learn to stack: height
stays at 2 (a pillar on the floor). Putting everything on the floor is a
local optimum, and a stacking move needs X, Z and Y to all match an
existing top face, which random exploration rarely hits. Height weight 3
plus an entropy bonus of 0.01 did not change that in 300 iterations.

Smaller grid, 3×8×3, height weight 3, entropy 0.01, 400 iterations:

| seed | iter 0 reward | final reward | final height | greedy sample |
|---|---|---|---|---|
| 0 | 1.93 | 11.00 | 2 | five pillars on the floor |
| 1 | 2.16 | 23.00 | 6 | two pillar stacks (3 high and 2 high), stable |
| 2 | 2.10 | 29.00 | 8 | four pillars stacked to the ceiling plus one on the floor (the best possible score) |
| 3 | 1.90 | 11.00 | 2 | everything on the floor |

Two of four seeds learned to stack; seed 2 found the best possible score
(29). The other two stayed in the floor optimum. So this is a working loop
with a known exploration problem, not a solved task.
Logs: `runs/*/log.csv`, console output in `runs/stdout/`.

Likely fixes, untested: make Y a "drop" field (the block falls to the
lowest resting height in its column), or a curriculum that starts from
partial towers.

## Godot side (unrun)

```
# settle server (physics sanity check)
godot --headless --path godot --fixed-fps 60 --script res://validator_server.gd -- --port 5055
python -m tongue_blocks.train_reinforce --godot-port 5055

# compile an accepted structure to a chunk scene
godot --headless --path godot --script res://compile_chunk.gd -- runs/seed0/greedy_sample.json res://chunks/chunk_0.tscn
```

`chunk_compiler.gd` makes one MultiMeshInstance3D per (type, rotation, material)
group and one StaticBody3D with a box shape per block. It does no checking
itself; only feed it blocks that passed `check()`.

## Sources

- Tongue tables: github.com/issdandavis/SCBE-AETHERMOORE, `packages/sixtongues/sixtongues.py` (MIT), read Nov 24, 2026.
- Positional tongue rule: github.com/issdandavis/six-tongues-geoseal, `aethermoore.py` `blend`/`unblend`.
- Godot docs (via Context7, Nov 24, 2026): `--script` needs a SceneTree/MainLoop script; `--fixed-fps`; `physics/3d/physics_engine` ("Jolt Physics" is the default for new projects from 4.6); `physics/3d/run_on_separate_thread`; MultiMesh `instance_count` must be set after format and mesh.
