# NeuroGolf solver: missing or misranked?

**Status:** MEASURED, 2026-12-04, solver at commit `f098c8122`.
**Tool:** `scripts/benchmark/neurogolf_miss_split.py`
**Tests:** `tests/test_neurogolf_miss_split.py`
**Report:** `docs/benchmarks/data/neurogolf_miss_split_2026-12-04.json`

## Question

`synthesize_program` returns the first candidate program that fits a task's
`train` pairs. `rank_families_by_lattice` sets the order. When the solver is
wrong, is that because the order picked the wrong candidate (misranked), or
because no candidate was right (missing)?

## Method

- 400 NeuroGolf task files. Each file has `train`, `test` and `arc-gen` pairs.
- The solver sees `train` only (1,302 pairs). The `test` and `arc-gen` pairs
  (100,416 pairs) grade it.
- Pool: every candidate that fits `train`. That is each named family, each
  bespoke solver and the move-algebra search, at the solver's own settings.
- Solved: the returned program is right on every held-out pair of the task.
- Misranked: the returned program is wrong and another program in the pool is
  right on every held-out pair.
- Missing: no program in the pool is right on every held-out pair.

## Result

| Class | Tasks | Share of 400 |
|---|---:|---:|
| Solved on held-out pairs | 55 | 13.75% |
| Misranked | 0 | 0.00% |
| Missing: a program fits `train` and fails held-out | 80 | 20.00% |
| Missing: nothing fits `train` | 265 | 66.25% |

All 345 misses are missing. None is misranked.

## Checks that could have failed

- Control: each returned program was graded on the held-out pairs of the next
  task. 0 of 135 passed. The grader does not pass programs by default.
- The zero is not empty by construction. In 28 of the 80 "fits `train`" misses
  the pool held a second candidate. It was wrong too.
- In 34 of the 55 solved tasks the pool held more than one candidate, and the
  order returned a right one.
- 148 of the 100,416 held-out pairs (0.15%) repeat a `train` input. A task is
  solved only if every pair is right, so these cannot create a solved task.

## What the misses are

- 75 of the 80 "fits `train`" misses return one of the two local-rule fallbacks
  (`local_rule_3x3` 39, `local_rule_crossdist` 36). These rules are lookup
  tables learned from 3 to 5 pairs. Median share of held-out pairs they get
  right: 0.8%. 32 get none right.
- The solver's own success signal is "a program was returned". That is true for
  135 tasks (33.75%). Only 55 of them (13.75%) hold on held-out pairs.

## What this means

- A better family order has nothing to recover on this task set. Work on
  `rank_families_by_lattice` cannot raise the solved count here.
- The lever is coverage: new program families for the 265 tasks that nothing
  fits.
- This is one deterministic run of one solver version. It does not rank the
  solver against other solvers.

## Fix made from this result: a validation gate

`synthesize_program(task, validation_pairs=...)` now refuses a program that
fits `train` and fails a labelled pair it did not read. The argument is
optional. Without it the solver behaves as before.

The gate refuses. It does not try the next candidate, because the measurement
above found no task where the next candidate is right.

Measured with the first 20 `arc-gen` pairs of each task as validation pairs and
the other pairs (92,375, after pairs that repeat a `train` or validation input
are dropped) as the grader. Report:
`docs/benchmarks/data/neurogolf_validation_gate_2026-12-04.json`.

| | Programs returned | Right on every graded pair | Share right |
|---|---:|---:|---:|
| Without the gate | 131 | 55 | 42.0% |
| With the gate | 56 | 55 | 98.2% |

- The solver returns 135 programs. 4 of them belong to tasks with fewer than
  21 distinct `arc-gen` pairs, so no pair is left to grade them. They are not
  in the table. The gate refuses all 4.
- 75 graded programs are refused. All 75 are wrong on graded pairs too.
- No program that is right on every graded pair is refused.
- 1 program (`task204`, `local_rule_crossdist`) passes the 20 validation pairs
  and fails a later pair.
- Never pass the pairs a result is graded on as validation pairs.
