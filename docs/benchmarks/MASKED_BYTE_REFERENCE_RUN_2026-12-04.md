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
  No test record is in any train set.
- Budget: at most 10 candidate evaluations per case for every arm.
- Arms: A and B use the fixed left-to-right order. C commits the unresolved
  byte with the highest top-candidate probability and pays for every byte it
  looks at. D runs the fixed order and then commits each byte again while a
  pass still changes something.
- Control for C: a fixed outside-in order (first, last, second, ...) at one
  evaluation per byte.

The six views are bijective relabels of one byte. A count table is the same
table under each relabel, so arm B equals arm A here on every seed. The
representation gain `B - A` is zero by construction and is not a result.

## Result

Exact recovery of the full masked region, mean of 5 train seeds, in percent.

| | Test seed 2026 | Test seed 7 | Test seed 99 | Evaluations per case |
|---|---:|---:|---:|---:|
| A = B: fixed left-to-right | 69.11 | 67.62 | 68.87 | 3.00 |
| Control: fixed outside-in | 68.46 | 67.01 | 68.45 | 3.00 |
| C: adaptive order | 71.13 | 70.22 | 71.53 | 7.00 |
| D: resample | 69.71 | 68.35 | 69.63 | 5.97 to 5.99 |
| Model with every context right | 72.45 | 71.43 | 72.75 | not an arm |
| Cases that mask template bytes only | 72.73 | 71.70 | 73.17 | not an arm |

Gains in points. Every gain below clears twice the pooled standard deviation
and is positive on 5 of 5 train seeds, in all three runs.

| Gain | Test seed 2026 | Test seed 7 | Test seed 99 |
|---|---:|---:|---:|
| Routing `C - B` | +2.02 | +2.60 | +2.65 |
| Revision `D - B` | +0.60 | +0.73 | +0.76 |
| `C - D` | +1.42 | +1.87 | +1.89 |
| C minus the outside-in control | +2.67 | +3.21 | +3.07 |

The outside-in control is 0.4 to 0.7 points below left-to-right (0 of 5 seeds
positive, not above twice the pooled standard deviation). The gain of C is not
an effect of leaving the left-to-right order.

## Where the wrong bytes are

Wrong bytes, summed over 5 train seeds, test seed 2026. The other two runs
have the same shape.

| Arm | Wrong bytes | Schedule miss | Model miss |
|---|---:|---:|---:|
| B: fixed | 10,571 | 2,498 | 8,073 |
| C: adaptive | 8,975 | 894 | 8,081 |
| D: resample | 10,595 | 2,497 | 8,098 |

- A schedule miss is a byte the model gets right once its context is right.
  C removes 64% of them. D removes none: it repairs 287 bytes and breaks 311.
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
- C spends 7 evaluations per case and B spends 3. D is the arm that spends a
  similar amount to C.
