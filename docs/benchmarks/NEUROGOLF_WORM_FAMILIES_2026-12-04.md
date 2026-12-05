# NeuroGolf solver: worm moves and worm sight

**Status:** MEASURED, 2026-12-04.
**Code:** `src/neurogolf/worm_moves.py`, `src/neurogolf/worm_sight.py`, five
solver families in `src/neurogolf/solver.py`.
**Tools:** `scripts/benchmark/neurogolf_miss_split.py`,
`scripts/benchmark/neurogolf_wide_move_probe.py`,
`scripts/benchmark/neurogolf_worm_sight_probe.py`,
`scripts/benchmark/neurogolf_fresh_task_check.py`
**Tests:** `tests/test_neurogolf_worm.py`, `tests/test_neurogolf_worm_benchmarks.py`,
`tests/test_neurogolf_wide_move_probe.py`
**Baseline:** `docs/benchmarks/NEUROGOLF_MISS_SPLIT_2026-12-04.md` (the solver
before these families: 55 of 400 tasks solved).

## Result

| | Before | Worm families | Wider sight | Other sizes |
|---|---:|---:|---:|---:|
| Commit | | `36e4772d2` | `f1f56c24e` | `63265f186` |
| NeuroGolf tasks solved on every held-out pair (of 400) | 55 | 87 | 96 | 108 |
| NeuroGolf tasks right with the validation gate (20 pairs) | 56 | 88 | 96 | 108 |
| Fresh ARC tasks right on every test pair (of 600) | 48 | 63 | 65 | 81 |

- NeuroGolf, last column against the first: 55 tasks gained, 2 lost
  (`task120`, `task294`).
- Fresh tasks, last column against the first: 33 gained, 0 lost. From the
  second column to the third, 2 were lost (`37ce87bb`, `e7dd8335`).
- The fresh tasks are 600 ARC-AGI-2 training tasks that share no train input
  with a NeuroGolf task. They were used once to reject a rule (step 4). No
  feature, limit or order was chosen on them.
- On the 120 public ARC-AGI-2 evaluation tasks the solver at `63265f186`
  returns 10 programs. 0 are right. These families do not reach that set.

The sections up to "Fresh tasks" describe `36e4772d2`. Steps 4 and 5 describe
the two later commits.

## Question

The baseline found that 344 of 345 misses were missing programs, not a wrong
order, and that nothing fits `train` in 265 tasks. The idea tested here: build
new moves from turn angles. A worm is a line one cell wide. It grows from a seed
cell along headings given by the cosine and the sine of an angle.

## How many ways a worm can turn

A heading is an angle of k x 45 degrees. Its grid step is
(row, column) = (-round(sin), round(cos)). That gives 8 headings: E, NE, N, NW,
W, SW, S, SE.

| Worm | Count |
|---|---:|
| One arm (a ray) | 8 |
| Two arms, turn of 45 degrees | 8 |
| Two arms, turn of 90 degrees | 8 |
| Two arms, turn of 135 degrees | 8 |
| Two arms, turn of 180 degrees (the flat bar) | 4 |
| All sets of headings a seed can grow along | 255 |

The flat bar is 4 of the 28 two-armed worms. The other 24 are bent.

The move vocabulary holds 39 shapes: the 8 rays, the 28 two-armed worms, the
plus, the cross and the star. Each shape has 2 seed rules (every cell that is
not background, or only a cell with no neighbour) and 2 reach rules (stop at the
first cell that is not background, or pass it). A diagonal ray can also turn at
the wall and go on (4 headings, 2 seed rules). 39 x 4 + 8 = 164 moves. A worm
paints the seed's color on background cells only.

## Step 1: is the search the limit, or the vocabulary?

Tool: `neurogolf_wide_move_probe.py`. Breadth-first search over all 35 registry
moves to depth 3, on the 345 tasks the baseline did not solve. Every path that
gives the train outputs is graded on the held-out pairs.

| | Tasks |
|---|---:|
| A move path fits `train` | 3 |
| Of those, the solver's pruned search (12 moves, depth 2) also fits | 3 |
| A move path is right on every held-out pair | 1 |

The pruning costs nothing. The 35 moves are the limit. The 1 right path is
`task036`, the misranked task of the baseline.
Report: `docs/benchmarks/data/neurogolf_wide_move_probe_2026-12-04.json`.

## Step 2: worm moves

The same probe with the 164 worm moves added (199 moves, depth 2), on the same
345 tasks.

| | 35 moves | 199 moves |
|---|---:|---:|
| A move path fits `train` | 3 | 8 |
| A move path is right on every held-out pair | 1 | 5 |

The 4 new right tasks all need a worm move:

- `task141` and `task375`: the cross (4 diagonal arms).
- `task322`: one ray, heading S.
- `task373`: a bent worm with a turn of 90 degrees (NE and SE), then a NE ray
  that turns at the wall.

1 new path fits `train` and is wrong (`task129`).
Report: `docs/benchmarks/data/neurogolf_worm_vocabulary_probe_2026-12-04.json`.

## Step 3: worm sight

A fixed list of moves covers few tasks. So the same 8 headings were turned into
what a cell can see. For every cell, `worm_sight.cell_features` computes 55
values from the input grid:

- its own color and the next cell along each heading (the 3x3 neighbourhood);
- the first color that is not background along each heading, and how far it is;
- per axis, whether the worm sees the same color both ways;
- the cell's region: enclosed hole or not, hole size, the color of the wall
  around the hole, object size, whether the object is the largest or smallest;
- the cell mirrored left-right, top-bottom, through the center and across the
  diagonals;
- counts of neighbours, of the row and of the column; the rank of the color.

A decision tree over these values gives the output color of each cell. A leaf
is an action: paint one fixed color, keep the cell's color, or copy a color the
worm sees (a heading, a mirror cell, the wall, the most or least common color).
The tree is fitted until it gives every train output exactly. It refuses when
two cells with the same values need different colors. It is for tasks whose
output has the size of the input (262 of the 400).

Tool: `neurogolf_worm_sight_probe.py`. Control: the same tree with the 3x3
neighbourhood only and fixed-color leaves (`near`). Trees of at most 25 nodes.
The labelled pairs outside `train` were cut in three: 20 the fit may read,
100 graded while the design was open (`dev`, 24,882 pairs), and the rest graded
but not shown until the design was closed (`final`, 34,943 pairs).

| Fit on | Tree | Returned | Right on `dev` | Right on `final` |
|---|---|---:|---:|---:|
| `train` | 3x3 control | 30 | 13 | 13 |
| `train` | worm sight | 121 | 51 | 49 |
| `train` + 20 pairs | 3x3 control | 18 | 18 | 18 |
| `train` + 20 pairs | worm sight | 78 | 67 | 63 |
| `train` + 10 pairs, checked on 10 more | 3x3 control | 18 | 18 | 18 |
| `train` + 10 pairs, checked on 10 more | worm sight | 63 | 62 | 59 |

Report: `docs/benchmarks/data/neurogolf_worm_sight_probe_2026-12-04.json`.

### Small trees are right, large trees are not

Trees fitted on `train`, with no limit on size, graded on `dev`:

| Nodes | Returned | Right |
|---|---:|---:|
| 1 to 5 | 48 | 36 |
| 6 to 11 | 26 | 12 |
| 12 to 25 | 47 | 3 |
| 26 to 60 | 47 | 0 |
| 61 to 150 | 14 | 0 |
| More than 150 | 2 | 0 |

So the solver does not return a tree of more than 25 nodes
(`SIGHT_MAX_NODES`). The limit removes 63 wrong programs and no right one.
Report: `docs/benchmarks/data/neurogolf_worm_sight_probe_uncapped_2026-12-04.json`.

## The solver with the three families

Order: every exact family first, then `worm_moves` (one or two worm moves), then
`worm_sight`, then the two lookup fallbacks, then a registry move followed by a
sight tree (`<move>+worm_sight`). The solver sees `train` only. The `test` and
`arc-gen` pairs (100,416) grade it.

| Class | Before | After |
|---|---:|---:|
| Solved on every held-out pair | 55 | 87 |
| Misranked (a right program is in the pool, another is returned) | 1 | 4 |
| A program fits `train` and fails held-out | 79 | 100 |
| Nothing fits `train` | 265 | 209 |
| Programs returned | 135 | 191 |

- 34 tasks gained: `worm_sight` 29, `worm_moves` 3 (`task141`, `task322`,
  `task375`), a move then a sight tree 1 (`task068`), and the `task188` fix
  below 1. In 19 of them the solver returned a wrong program before. In 15 it
  returned nothing.
- 2 tasks lost: `task120` and `task294`. A sight tree of 3 nodes fits `train`
  and is wrong; the lookup rule `local_rule_3x3`, which is now tried later, is
  right. Both are counted as misranked.
- Control: each returned program was graded on the held-out pairs of the next
  task. 0 of 191 passed.
- Right programs by new family: `worm_sight` 30 of 101 returned, `worm_moves`
  3 of 3, a move then a sight tree 1 of 11.
- 104 returned programs are wrong: `worm_sight` 71, `local_rule_crossdist` 14,
  a move then a sight tree 10, `local_rule_3x3` 5, others 4. A returned program
  is right in 87 of 191 cases (45.5%; before: 55 of 135, 40.7%).

Report: `docs/benchmarks/data/neurogolf_miss_split_worm_2026-12-04.json`.

## With the validation gate

`synthesize_program(task, validation_pairs=...)`, the first 20 `arc-gen` pairs
as validation pairs, the other pairs (92,375) as the grader.

| | Returned before | Right before | Returned after | Right after |
|---|---:|---:|---:|---:|
| Without the gate | 131 | 55 | 187 | 85 |
| Gate that only refuses | 56 | 55 | 89 | 84 |
| Gate as built (refuse or replace) | 57 | 56 | 93 | 88 |

- 98 programs fail a validation pair. For 4 of them the gate returns another
  program, and each of those is right on every graded pair: `task036`,
  `task267`, and the 2 lost tasks `task120` and `task294`.
- 1 of the 98 is right on every graded pair (`task063`, 262 of 263 held-out
  pairs). Its 1 wrong pair is a validation pair, so the refusal is correct.
  That is why the gate that only refuses shows 84 right, not 85.
- 5 programs pass the 20 validation pairs and fail a later pair: 3 sight trees
  (`task160`, `task193`, `task287`), 1 move then a sight tree (`task084`) and
  1 lookup rule (`task204`). Before there was 1.
- 4 returned programs belong to tasks with fewer than 20 `arc-gen` pairs. No
  pair is left to grade them, so they are not in the table.

Report: `docs/benchmarks/data/neurogolf_validation_gate_worm_2026-12-04.json`.

## Fit on the extra pairs, or validate with them?

Tool: `neurogolf_miss_split.py --fit-pairs 20`. Four uses of the same first 20
`arc-gen` pairs of each task, graded on the same other pairs (92,375). 392 tasks
have an extra pair and a pair to grade.

| Use of the 20 pairs | Returned | Right | Wrong |
|---|---:|---:|---:|
| None: the solver reads `train` only | 187 | 85 | 102 |
| 20 validation pairs | 93 | 88 | 5 |
| 10 fit pairs, then 10 validation pairs | 106 | 98 | 8 |
| 20 fit pairs | 135 | 102 | 33 |

- Fit pairs give more right programs, and more wrong ones.
- 14 tasks are right with 20 fit pairs and not with 20 validation pairs. No
  task is right the other way round.
- `geoseal arc` has both options: `--fit-pairs N` and `--validation-pairs N`.

Report: `docs/benchmarks/data/neurogolf_fit_pairs_worm_2026-12-04.json`.

## Fresh tasks

Tool: `neurogolf_fresh_task_check.py`. The ARC-AGI-2 training file holds 1,000
tasks. 400 share a train input with a NeuroGolf task and were dropped. The other
600 were never looked at while the features, the node limit and the order were
chosen. The solver reads `train` and is graded on the test pairs.

| | Programs returned | Right on every test pair |
|---|---:|---:|
| Solver without the three families | 121 | 48 |
| Solver as built | 187 | 63 |

- 15 tasks gained, 0 lost. In 11 of the 15 the solver returned nothing before.
  In 4 it returned a wrong lookup rule.
- The new families returned 102 programs here. 16 are right.
- This check was run twice. The first run, before the last family (a move then
  a sight tree) was added, gave 62. The second gave 63.

Report: `docs/benchmarks/data/neurogolf_fresh_task_check_2026-12-04.json`.

## Step 4: a wider sight

The sections above describe commit `36e4772d2`. This step is commit `f1f56c24e`.

At `36e4772d2`, 206 of the 313 unsolved tasks have outputs of the input's size.
In 72 of them the tree is returned and wrong. In 72 no tree exists: two cells
with the same 55 values need different colors. In 62 the tree has more than 25
nodes. So more values were added, one group at a time. Each group was graded on
`dev` against the 55 values alone.

| Group | What a cell learns | Gained | Lost |
|---|---|---:|---:|
| `period` | the color of its class when the grid repeats by row, column, diagonal or tile | 3 | 0 |
| `box` | where it is in the bounding box of its object | 2 | 0 |
| `shift` | the cells 2 and 3 steps away | 1 | 0 |
| `line` | the one color of its row or column | 1 | 0 |
| `nearer` | which of two colors in sight is nearer | 2 | 2 |
| `mods` | row and column modulo 3, their sum and difference | 2 | 1 |
| `run` | the length of its one-color run | 2 | 1 |
| `beyond` | the second color along each heading | 0 | 0 |

The four groups that lose nothing make the `wide` set (80 values). The `all` set
adds `nearer`, `mods` and `run` (93 values). `beyond` was dropped. The census and
this table come from probes that are not in the repository.

### The sets on the probe

Tool: `neurogolf_worm_sight_probe.py` with the sets `full`, `wide`, and two
chains. A chain fits its second set only when the first gives no tree.

| Fit on | Set | Returned | Right on `dev` | Right on `final` |
|---|---|---:|---:|---:|
| `train` | `full` | 121 | 51 | 49 |
| `train` | `wide` | 139 | 57 | 54 |
| `train` | `wide`, then `all` | 154 | 58 | 55 |
| `train` | `wide`, then `all` with at most 11 nodes | 142 | 58 | 55 |
| `train` + 20 pairs | `full` | 78 | 67 | 63 |
| `train` + 20 pairs | `wide`, then `all` with at most 11 nodes | 88 | 73 | 69 |
| `train` + 10 pairs, checked on 10 more | `full` | 63 | 62 | 59 |
| `train` + 10 pairs, checked on 10 more | `wide`, then `all` with at most 11 nodes | 71 | 67 | 64 |

- `wide` against `full`, fitted on `train`: 6 tasks gained on `dev`, 0 lost.
- The `all` set after `wide` returns 15 more trees. 1 is right (7 nodes). The 14
  wrong ones have 9 to 25 nodes. With a limit of 11 nodes it returns 3 trees and
  keeps the right one. 11 is the edge of the size class "6 to 11" above.

Report: `docs/benchmarks/data/neurogolf_worm_sight_probe_wide_2026-12-04.json`.

### The first rule, and why it was replaced

The first rule: fit `wide` with at most 25 nodes. If that gives no tree, fit
`all` with at most 11 nodes.

| | `36e4772d2` | First rule |
|---|---:|---:|
| NeuroGolf tasks solved on every held-out pair (of 400) | 87 | 95 |
| Programs returned | 191 | 202 |
| Fresh ARC tasks right on every test pair (of 600) | 63 | 63 |

- NeuroGolf: 8 tasks gained, 0 lost.
- Fresh tasks: 4 gained and 4 lost (`37ce87bb`, `72a961c9`, `bae5c565`,
  `e7dd8335`). The rule was chosen on the NeuroGolf `dev` pairs. On tasks it
  was not chosen on it gains nothing.
- This state was measured and not committed.

Reports: `docs/benchmarks/data/neurogolf_miss_split_wide_first_2026-12-04.json`,
`docs/benchmarks/data/neurogolf_fresh_task_check_wide_first_2026-12-04.json`.

### The rule in the solver

`solver.choose_sight_tree`:

1. A `full` tree of at most 11 nodes is kept.
2. A larger `full` tree is replaced by a `wide` tree only if that has fewer
   nodes.
3. With no `full` tree, a `wide` tree counts only up to 11 nodes. Then an `all`
   tree, also only up to 11 nodes.

The reasons, from the trees fitted on `train` in the probe report above:

- `full` trees of at most 11 nodes: 48 of 74 are right on `dev`. `full` trees of
  12 to 25 nodes: 3 of 47.
- In 27 tasks the `full` tree has more than 11 nodes and the `wide` tree is
  smaller. The swap turns 4 wrong trees right and 0 right trees wrong.
- In 19 tasks only `wide` gives a tree. The 2 right ones have 1 and 5 nodes.
  The 17 wrong ones have 13 to 25 nodes.

The rule on the probe (set `solver`; the `final` pairs were not shown):

| Fit on | `full` returned | `full` right on `dev` | Rule returned | Rule right on `dev` |
|---|---:|---:|---:|---:|
| `train` | 121 | 51 | 128 | 59 |
| `train` + 20 pairs | 78 | 67 | 87 | 74 |
| `train` + 10 pairs, checked on 10 more | 63 | 62 | 73 | 69 |

No task is lost in any row.
Report: `docs/benchmarks/data/neurogolf_worm_sight_probe_rule_2026-12-04.json`.

### The solver with the rule

| Class | `36e4772d2` | `f1f56c24e` |
|---|---:|---:|
| Solved on every held-out pair | 87 | 96 |
| Misranked (a right program is in the pool, another is returned) | 4 | 4 |
| A program fits `train` and fails held-out | 100 | 94 |
| Nothing fits `train` | 209 | 206 |
| Programs returned | 191 | 194 |

- 9 tasks gained: `task007`, `task047`, `task060`, `task139`, `task166`,
  `task220`, `task228`, `task262`, `task292`. 0 lost.
- Control: 0 of 194 programs pass on the held-out pairs of the next task.
- `worm_sight` is right in 39 of 109 returned programs (before: 30 of 101).

With the validation gate (20 pairs, 92,375 graded pairs):

| | Returned at `36e4772d2` | Right at `36e4772d2` | Returned at `f1f56c24e` | Right at `f1f56c24e` |
|---|---:|---:|---:|---:|
| Without the gate | 187 | 85 | 190 | 93 |
| Gate that only refuses | 89 | 84 | 98 | 92 |
| Gate as built (refuse or replace) | 93 | 88 | 102 | 96 |

6 programs pass the 20 validation pairs and fail a later pair (before: 5).

Fresh tasks:

| Solver | Programs returned | Right on every test pair |
|---|---:|---:|
| Without the worm families | 121 | 48 |
| `36e4772d2` | 187 | 63 |
| First rule | 204 | 63 |
| `f1f56c24e` | 191 | 65 |

- Against `36e4772d2`: 4 tasks gained, 2 lost (`37ce87bb`, `e7dd8335`). In both
  a right `full` tree (17 and 23 nodes) was replaced by a smaller `wide` tree
  (15 and 7 nodes) that is wrong. That is step 2 of the rule.
- The fresh tasks were used once to reject the first rule. So the 65 is a
  second try on those tasks, not a first look. The rule itself was chosen on
  the NeuroGolf `dev` pairs.

Reports: `docs/benchmarks/data/neurogolf_miss_split_wide_2026-12-04.json`,
`docs/benchmarks/data/neurogolf_validation_gate_wide_2026-12-04.json`,
`docs/benchmarks/data/neurogolf_fresh_task_check_wide_2026-12-04.json`.

## Step 5: outputs of another size

This step is commit `63265f186`. Steps 3 and 4 are for the 262 tasks whose
output has the input's size. 138 tasks are left. Two trees were added for two
kinds of them. Both use the fit of the sight tree. Both were first measured with
probes that are not in the repository, fitted on `train` and graded on `dev`.

### Larger outputs: `worm_sight_scaled`

In 23 tasks every train output is the input times one whole factor. The tree
gives each output cell. Two views say which input cell an output cell reads:

- `zoom`: every input cell becomes a block. The output cell reads the cell of
  its block. Its place is where it is in the block.
- `tile`: the output is tiles of the input's size. The output cell reads the
  same cell of the input. Its place is which tile it is in.

The cell that is read gives the 55 values. The place gives 5 more: its row and
column, whether each is odd, and the color of the input cell at the place. The
view with the smaller tree is used.

| | Trees that fit `train` | Right on `dev` |
|---|---:|---:|
| With the place values | 17 | 13 |
| Control: without the place values | 5 | 4 |

- The 13 right trees have 1 to 11 nodes. The 4 wrong trees have 15 to 23. So
  the solver returns a scaled tree of at most 11 nodes.
- 9 of the 13 tasks were solved before. 4 are new: `task116`, `task304`,
  `task315`, `task388`.

### Smaller outputs: `worm_sight_fold`

In 26 tasks the input is 2 to 12 equal parts, each of the output's size, with
no line or 1 separator line between two parts. Every output cell reads the same
cell of every part. Its values: the color in each part, how many parts are
colored there, how many different colors, and whether its row and its column
are odd. A leaf paints a fixed color or copies the color of one part.

| | Tasks |
|---|---:|
| The input folds | 26 |
| A tree fits `train` | 21 |
| The tree is right on `dev` | 17 |
| Right, and not solved at `f1f56c24e` | 8 |

- The 8: `task056`, `task180`, `task227`, `task257`, `task321`, `task347`,
  `task372`, `task395`. At `f1f56c24e` nothing fits `train` in any of them.
- The other 9 right trees are for tasks that exact families solve first
  (`panel_boolean_op`, `extract_panel`).
- 4 trees are wrong (`task065`, `task103`, `task146`, `task207`). They have 3
  to 9 nodes. The right trees have 1 to 7. Size does not tell them apart. The
  solver uses the limit of 11 nodes here too. It removes none of the 21.

### The solver with both

Order: `worm_sight`, then `worm_sight_scaled`, then `worm_sight_fold`, then the
lookup rules.

| Class | `f1f56c24e` | `63265f186` |
|---|---:|---:|
| Solved on every held-out pair | 96 | 108 |
| Misranked (a right program is in the pool, another is returned) | 4 | 4 |
| A program fits `train` and fails held-out | 94 | 98 |
| Nothing fits `train` | 206 | 190 |
| Programs returned | 194 | 210 |

- 12 tasks gained: the 8 fold tasks and the 4 scaled tasks above. 0 lost. No
  other task changes its program.
- `worm_sight_fold` is right in 8 of 12 returned programs. `worm_sight_scaled`
  is right in 4 of 4.
- Control: 0 of 210 programs pass on the held-out pairs of the next task.

With the validation gate (20 pairs, 92,375 graded pairs):

| | Returned at `f1f56c24e` | Right at `f1f56c24e` | Returned at `63265f186` | Right at `63265f186` |
|---|---:|---:|---:|---:|
| Without the gate | 190 | 93 | 206 | 105 |
| Gate that only refuses | 98 | 92 | 110 | 104 |
| Gate as built (refuse or replace) | 102 | 96 | 114 | 108 |

- The 4 wrong fold trees fail a validation pair and are refused. The 12 new
  right programs pass.
- 6 programs pass the 20 validation pairs and fail a later pair. They are the
  same 6 as at `f1f56c24e`.

Fresh tasks:

| Solver | Programs returned | Right on every test pair |
|---|---:|---:|
| Without the worm families | 121 | 48 |
| `f1f56c24e` | 191 | 65 |
| `63265f186` | 209 | 81 |

- 16 tasks gained, 0 lost. `worm_sight_fold`: 10 returned, 10 right.
  `worm_sight_scaled`: 8 returned, 6 right.
- The two trees and their limit were chosen on NeuroGolf pairs. This is their
  first run on the fresh tasks.

Reports: `docs/benchmarks/data/neurogolf_miss_split_shapes_2026-12-04.json`,
`docs/benchmarks/data/neurogolf_validation_gate_shapes_2026-12-04.json`,
`docs/benchmarks/data/neurogolf_fresh_task_check_shapes_2026-12-04.json`.

### The ARC-AGI-2 evaluation tasks

The same check on the 120 public evaluation tasks of ARC-AGI-2 (172 test
outputs). None shares a train input with a NeuroGolf task.

| Solver | Programs returned | Right on every test pair |
|---|---:|---:|
| Without the worm families | 8 | 0 |
| `63265f186` | 10 | 0 |

The solver was run on this set once. Nothing was chosen on it.
Report: `docs/benchmarks/data/neurogolf_fresh_task_check_arc_eval_2026-12-04.json`.

## What was tried and did not help

- **A worm rule read off the examples.** For each seed color, which headings it
  grows along and in which color. It fitted `train` in 4 of the 345 unsolved
  tasks and was right in 1, a task the fixed moves also solve. The code was
  removed.
- **Rotated and mirrored copies of the train pairs.** Fitting the tree on the 8
  images of each pair should teach a rule for every direction. On `dev`: 52
  tasks right without the copies, 51 with them (3 gained, 4 lost). Not added.
- **A registry move, then a sight tree.** From `train` alone it adds 1 task
  (`task068`) and 10 wrong programs. It is kept as the last family, where it
  replaces no program.

- **Copy leaves first.** The fit labels each cell with one action. With keep
  and copy actions taken before fixed colors (`wide` set): 56 trees right on
  `dev`, against 58 (1 task gained, 3 lost). The smaller tree of the two: 58,
  the same tasks. Not added.
- **Block values for smaller outputs.** In 13 tasks the output is the input
  divided by a whole factor. An output cell read the block of input cells it
  stands for. 11 trees fitted `train`. 0 were right on `dev`. The fold tree of
  step 5 reads such an input as parts.
- **An object crop with a learned selector.** In 100 tasks the output is
  smaller than the input. In 11 of them the output is the crop of one object in
  every train pair. A selector (largest, one of a kind, symmetric, and so on)
  fits `train` in 7 and is right on `dev` in 3. 1 of the 3 is new. 3 new
  programs would be wrong. Not added.
- **Leaving one train pair out.** Fit the tree without one train pair and test
  it on that pair. Of the trees the rule of step 4 returns in this probe: with
  every left-out pair right, 39 of 46 are right on `dev`; with some, 19 of 41;
  with none, 3 of 44. As a way to choose the feature set it adds 1 task. As a
  refusal it returns 87 trees with 58 right, in place of 131 with 61. It is a
  sign of trust. It does not add solved tasks. Not added.

All of these were measured with probes that are not in the repository.

## How the choices were made

- The 55 features and the copy leaves were fixed after a run on the first 40
  tasks.
- The limit of 25 nodes and the place of the families before the lookup rules
  were chosen on the `dev` pairs of all 400 tasks.
- The `final` pairs were shown once, after those choices. The counts there are
  2 to 4 tasks lower than on `dev`.
- Step 4: the groups, the two sets and the rule were chosen on `dev`. The
  `final` pairs were shown a second time, for the sets. The run of the rule did
  not show them.
- Step 5: the two trees and their limit were chosen on `dev`.
- The fresh tasks were run 5 times (62, 63, 63, 65 and 81 right). One choice
  was made on them: the first rule of step 4 was rejected.
- The solver table grades on all held-out pairs, so it includes the `dev`
  pairs. The fresh-task check does not have this weakness.
- All procedures are deterministic. There is one run for each state of the
  code.

## Limits

- From `train` alone a returned sight tree is right in 39 of 109 cases (30 of
  101 before step 4). When labelled pairs exist, use the validation gate.
- The solver is right on 0 of the 120 public ARC-AGI-2 evaluation tasks.
- The five families run in the Python solver. They have no ONNX form in
  `onnx_emit.py`.
- This is one solver. It is not ranked against other solvers. The NeuroGolf
  competition is closed.

## The `task188` fix

`extract_half_longer` cut a square grid along the wrong side. It now cuts along
the side on which the grid is two equal halves. `task188` is right on 263 of 263
held-out pairs. The fix was written after looking at the 15 pairs it failed, so
this 1 task is not a held-out gain.
