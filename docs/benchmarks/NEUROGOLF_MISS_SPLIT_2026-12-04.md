# NeuroGolf solver: missing or misranked?

**Status:** MEASURED, 2026-12-04. Corrected the same day after review: the
first version reported 0 misranked tasks. The correct count is 1.
**Tool:** `scripts/benchmark/neurogolf_miss_split.py`
**Tests:** `tests/test_neurogolf_miss_split.py`
**Report:** `docs/benchmarks/data/neurogolf_miss_split_2026-12-04.json`
**Follow-up:** `docs/benchmarks/NEUROGOLF_WORM_FAMILIES_2026-12-04.md`. This
note is the baseline (55 of 400 solved). The follow-up adds five solver
families and measures 108 of 400.

## Question

`synthesize_program` returns the first candidate program that fits a task's
`train` pairs. `rank_families_by_lattice` sets the order of the named families.
When the solver is wrong, is that because the order picked the wrong candidate
(misranked), or because no candidate was right (missing)?

## Method

- 400 NeuroGolf task files. Each file has `train`, `test` and `arc-gen` pairs.
- The solver sees `train` only (1,302 pairs). The `test` and `arc-gen` pairs
  (100,416 pairs) grade it.
- Pool: the candidates that fit `train`, from `train_fitting_candidates` in the
  solver. That is the program of each bespoke solver, every move program of
  the move search (depth 1 and 2), and the first fit of each named family.
  311 candidates over 135 tasks.
- Solved: the returned program is right on every held-out pair of the task.
- Misranked: the returned program is wrong and another program in the pool is
  right on every held-out pair.
- Missing: no program in the pool is right on every held-out pair.

## Result

| Class | Tasks | Share of 400 |
|---|---:|---:|
| Solved on held-out pairs | 55 | 13.75% |
| Misranked | 1 | 0.25% |
| Missing: a program fits `train` and fails held-out | 79 | 19.75% |
| Missing: nothing fits `train` | 265 | 66.25% |

344 of the 345 misses are missing. 1 is misranked: `task036`. The solver
returns `cc_unique_size_crop` (right on 159 of 263 held-out pairs). The move
program `select_largest_cc+crop` also fits `train` and is right on all 263.
It is the second program of the move search, and the move search returns only
its first.

## Checks that could have failed

- Control: each returned program was graded on the held-out pairs of the next
  task. 0 of 135 passed. The grader does not pass programs by default.
- In 27 of the 79 "fits `train`" misses the pool held a second candidate. It
  was wrong too.
- In 34 of the 55 solved tasks the pool held more than one candidate, and the
  order returned a right one.
- 148 of the 100,416 held-out pairs (0.15%) repeat a `train` input. A task is
  solved only if every pair is right, so these cannot create a solved task.
- Two full runs gave the same class, program and score for every task.

## What the misses are

- The solver returns a program for 135 tasks (33.75%). 80 of those programs
  fail held-out pairs.
- 75 of the 80 are one of the two local-rule fallbacks (`local_rule_3x3` 39,
  `local_rule_crossdist` 36). These rules are lookup tables learned from 3 to
  5 pairs. Median share of held-out pairs they get right: 0.8%. 32 get none
  right. They are the last programs the solver tries, so in those 75 tasks no
  move program and no named family fits `train`.

## What this means

- A better order can recover 1 task of 345. Work on
  `rank_families_by_lattice` cannot raise the solved count much on this set.
- The lever is coverage: new program families for the 265 tasks that nothing
  fits.
- This is one solver version. It does not rank the solver against other
  solvers.

## Limit of the pool

A named family and a bespoke solver each give one program. A second parameter
choice inside one family that also fits `train` is not in the pool. So the
count of misranked tasks is a lower bound.

- It cannot be higher in the 265 tasks where nothing fits `train`.
- In the 75 local-rule tasks no move program and no named family fits `train`.
  Only another variant of the same lookup rule could be right there.
- That leaves 4 tasks where a second parameter choice of a named family or a
  bespoke solver could be a right program that the pool does not hold:
  `task188`, `task263`, `task267` and `task346`.

## Fix made from this result: a validation gate

`synthesize_program(task, validation_pairs=...)` checks the returned program
on labelled pairs that the synthesis did not read. The argument is optional.
Without it the solver behaves as before.

- If the first candidate is right on every validation pair, it is returned.
- If it fails one, the first candidate of the pool that is right on every
  validation pair is returned in its place.
- If no candidate passes, the solver raises `ValueError`. It does not return a
  wrong program.
- An empty set of validation pairs raises `ValueError` too.

Measured with the first 20 `arc-gen` pairs of each task as validation pairs and
the other pairs (92,375, after pairs that repeat a `train` or validation input
are dropped) as the grader. Report:
`docs/benchmarks/data/neurogolf_validation_gate_2026-12-04.json`.

| | Programs returned | Right on every graded pair | Share right |
|---|---:|---:|---:|
| Without the gate | 131 | 55 | 42.0% |
| Gate that only refuses | 56 | 55 | 98.2% |
| Gate as built (refuse or replace) | 57 | 56 | 98.2% |

- The solver returns 135 programs. 4 of them belong to tasks with fewer than
  20 `arc-gen` pairs, so no pair is left to grade them. They are not in the
  table. The gate refuses all 4.
- 75 graded programs fail a validation pair. All 75 are wrong on graded pairs
  too. No program that is right on every graded pair is refused.
- 1 of the 75 is replaced: `task036`, by `select_largest_cc+crop`. The
  replacement is right on all 243 graded pairs. No wrong program is returned
  as a replacement.
- 1 program (`task204`, `local_rule_crossdist`) passes the 20 validation pairs
  and fails a later pair.
- Never pass the pairs a result is graded on as validation pairs.

## Review, same day

A review of the first version changed four things.

- The pool held only the first program of the move search. It now holds all of
  them. That found the misranked task.
- The first gate refused and did not try another candidate, on the strength of
  the count of 0. It now replaces.
- A task file with no held-out pair was graded as solved, and an empty set of
  validation pairs passed every program. Neither case occurs in the 400 files.
  Both now give no grade.
- The first gate tally counted 4 programs with no graded pair as right. That
  was corrected before the first commit of the gate.
