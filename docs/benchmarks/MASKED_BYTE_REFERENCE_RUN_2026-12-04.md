# Masked-byte benchmark: reference run with a count model

**Status:** MEASURED, 2026-12-04. Schedules only. No neural model, no
representation result.
**Spec:** `docs/specs/SIX_VIEW_MASKED_BYTE_ROUTING_BENCHMARK.md`
**Tool:** `scripts/benchmark/masked_byte_reference_run.py`
**Reports:** `docs/benchmarks/data/masked_byte_reference_run_test{2026,7,99}_2026-12-04.json`

## What ran

- Model: byte counts given up to three known bytes on each side, with back-off.
  Fitted on 2,000 train records per seed. 5 train seeds.
- Cases: 3,000 held-out test cases per run. 3 runs with different test seeds.
  No test record is in any train set. The tool stops if one is.
- Budget: at most 10 candidate evaluations per case for every arm. The budget
  is a ceiling. The arms spend different work under it.
- Arms: A and B use the fixed left-to-right order. C commits the unresolved
  byte with the highest top-candidate probability and pays for every byte it
  looks at. D runs the fixed order and then commits each byte again while a
  pass still changes something.
- Two controls for C:
  - fixed outside-in order (first, last, second, ...), one evaluation per byte.
    It spends the work of B.
  - random pick: it looks at every unresolved byte, as C does, and commits one
    at random. It spends the work of C.

The six views are bijective relabels of one byte. A count table is the same
table under each relabel, so the tool runs one schedule for arm A and arm B.
The representation gain `B - A` is zero by construction and is not a result.

## Result

Exact recovery of the full masked region, mean of 5 train seeds, in percent.

| | Test seed 2026 | Test seed 7 | Test seed 99 | Evaluations per case |
|---|---:|---:|---:|---:|
| A = B: fixed left-to-right | 69.11 | 67.62 | 68.87 | 3.00 |
| Control: fixed outside-in | 68.46 | 67.01 | 68.45 | 3.00 |
| Control: random pick | 59.74 | 59.65 | 59.97 | 7.00 |
| C: adaptive order | 71.13 | 70.22 | 71.53 | 7.00 |
| D: resample | 69.71 | 68.35 | 69.63 | 5.97 to 5.99 |
| Model with every context right | 72.45 | 71.43 | 72.75 | not an arm |
| Cases that mask template bytes only | 72.73 | 71.70 | 73.17 | not an arm |

Gains in points. Every gain below clears twice the pooled standard deviation
and is positive on 5 of 5 train seeds, in all three runs. The last column is
the work of the two sides in evaluations per case.

| Gain | Test seed 2026 | Test seed 7 | Test seed 99 | Work |
|---|---:|---:|---:|---|
| Routing `C - B` | +2.02 | +2.60 | +2.65 | 7.00 against 3.00 |
| C minus the random-pick control | +11.39 | +10.57 | +11.56 | 7.00 against 7.00 |
| C minus the outside-in control | +2.67 | +3.21 | +3.07 | 7.00 against 3.00 |
| Revision `D - B` | +0.60 | +0.73 | +0.76 | 5.97 against 3.00 |
| `C - D` | +1.42 | +1.87 | +1.89 | 7.00 against 5.97 |

How to read the work column:

- C beats the control that spends the same work by 10.6 to 11.6 points. Extra
  evaluations with a random choice score 8.0 to 9.4 points below B. The gain of
  C comes from its choice of the next byte, not from the extra evaluations.
- C beats B, the arm with no intervention, by 2.0 to 2.7 points.
- The outside-in control is 0.4 to 0.7 points below B (0 of 5 seeds positive).
  Left to right is a good order for this model: each byte gets three known
  bytes on its left.
- `D - B` has no control at the same work. D spends twice the work of B. The
  count model is deterministic, so B gives the same bytes at any work. The
  closest comparison is `C - D`, with C at 1.17 times the work of D.

## Where the wrong bytes are

Wrong bytes, summed over 5 train seeds, test seed 2026. The other two runs
have the same shape.

| Schedule | Wrong bytes | Schedule miss | Model miss |
|---|---:|---:|---:|
| B: fixed | 10,571 | 2,498 | 8,073 |
| C: adaptive | 8,975 | 894 | 8,081 |
| D: resample | 10,595 | 2,497 | 8,098 |
| Control: random pick | 14,765 | 6,713 | 8,052 |

- A schedule miss is a byte the model gets right once its context is right.
  C removes 64% of them. D removes none: it repairs 287 bytes and breaks 311.
  The random pick makes 2.7 times as many as B.
- A model miss is a byte the model gets wrong with the right context. These
  are the random bytes of the record: id digits, payload letters and checksum
  digits. No schedule changes them.
- The rank split calls 4,130 of the 10,571 wrong bytes of B misranked (target
  at rank 8 or better). Most of those are random digits and letters. The
  schedule split is the one to read.

## What this means for the benchmark

- 27% to 28% of the generated cases mask at least one byte that no learned
  model can know. Exact recovery on the full set cannot go far above 72%.
- On this generator a schedule has 3.3 to 3.9 points to recover (arm B to the
  model with every context right). C recovers 61% to 68% of that. A routing
  result on this generator must be read against that distance, not against
  100%.
- Revision, as a second pass with the same model, is worth 0.6 to 0.8 points
  at 6 evaluations per case. The adaptive order is worth 2.0 to 2.7 points at
  7 evaluations per case.

## Limits

- One model family, and it is a count model. A neural model can rank the arms
  differently.
- The train seeds change the fitted counts only. The three test seeds cover the
  sampling of cases.
- D gets one revision pass on a four-byte mask. A second pass does not fit in
  the budget of 10.
- `D - B` has no control at the same work.

## Review, same day

A review of the first version of this run changed three things. The numbers of
arms A to D did not change: the re-run gives the same exact recovery on every
train seed.

- Each gain now reports the work of both sides (`work_ratio`, `work_matched`).
  The first version flagged `C - B` and `D - B` as positive results without it.
- The random-pick control was added. Before it, no control spent the work of C.
- A masked byte that a run did not commit no longer counts as recovered.
