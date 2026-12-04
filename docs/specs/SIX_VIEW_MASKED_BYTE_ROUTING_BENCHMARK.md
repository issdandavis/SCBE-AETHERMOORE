# Six-view masked-byte routing benchmark

**Status:** dataset/evaluator contract implemented; no model-quality result is claimed yet.
**Question:** do six reversible byte views improve reconstruction, and does
adaptive candidate routing add a gain beyond the representation alone?

**Runtime:** `src/tokenizer/masked_byte_benchmark.py`
**Tests:** `tests/tokenizer/test_masked_byte_benchmark.py`

The runtime generates split-bound deterministic structured cases, validates
per-step work receipts, rejects hidden budget or parameter mismatches, computes
exact recovery and target NLL from normalized 256-byte candidate distributions,
checks that committed bytes are distribution argmaxes, and reports `B - A`
separately from `C - B`.
It also splits every wrong byte into unresolved, misranked and missing, and
accepts an optional fourth arm that may commit a byte again (`D - B`, reported
on its own).
Model training and the first three-seed run with a neural model remain open
work.

A reference run with a count model exists:
`docs/benchmarks/MASKED_BYTE_REFERENCE_RUN_2026-12-04.md`. It measures the
schedules (fixed, adaptive, resample) and the recovery limit of the generator.
It does not measure the six-view representation: a count table is the same
under a bijective relabel, so `B - A` is zero by construction there.

## Three arms

| Arm | State representation | Refinement schedule |
|---|---|---|
| A: byte baseline | One ordinary 0-255 byte ID | Fixed schedule |
| B: six-view control | The same byte exposed through all six Sacred Tongue bijections | The same fixed schedule and candidate budget as C |
| C: adaptive route | The same six views as B | Select the next unresolved position from the model's candidate distributions using the declared routing score |

The six views are reversible labels of one byte. They add no source entropy and
must not be counted as six independent observations.

## Optional fourth arm: resample

| Arm | State representation | Refinement schedule |
|---|---|---|
| D: resample | The same six views as B | The same fixed order as B, and any masked position may be committed again while budget remains |

A, B and C commit each masked byte at most once, so a wrong early byte stays
wrong. D removes only that restriction. `compare_four_arms` reports
`revision_gain = D - B` and `routing_minus_revision = C - D`. `compare_three_arms`
is unchanged and refuses a run set that contains D.

Rules for D:

- Every commit is one trace step with its own `candidate_evaluations`. A second
  commit at a position is billed like the first.
- D has the same maximum candidate evaluations as B. A larger budget is refused.
- The last commit at a position must equal the submitted reconstruction and the
  argmax of that position's final candidate distribution. Earlier commits are
  billed and counted. They cannot be checked against the final distribution.
- The run report counts `recommits`, `changed_recommits`, `repaired_positions`
  (first commit wrong, last commit right) and `broken_positions` (the reverse).

D answers a different question from C. C asks whether choosing the order helps.
D asks whether the freedom to take a byte back helps under the same budget
ceiling. D spends more work than B under that ceiling, so read `work_ratio`
(item 11 below) with `D - B`. Do not add `D - B` to `C - B`.

## Dataset

Use deterministic structured byte sequences with disjoint train, validation and
test generators. Start with bounded records such as length-prefixed fields,
small JSON objects, checksummed packets and repeated nested delimiters. Reserve
entire generator seeds and templates for the held-out test set so exact recovery
cannot be achieved by memorizing records.

Mask the same positions for all three arms. Report separate buckets for random
single-byte masks, contiguous spans and structure-bearing bytes such as lengths,
delimiters and checksums.

## Matched controls

- Same train/validation/test examples and mask schedule.
- Same trainable parameter count, within one percent.
- Same optimizer, update count and random seeds.
- Same maximum candidate evaluations and refinement steps for B and C.
- A size-matched byte-only control in addition to the ordinary baseline.
- At least three seeds. Report the pooled standard deviation and call a result
  **UNDERPOWERED** unless the gain exceeds twice that value.
- A claimed win must beat both the size-matched control and the no-intervention
  byte baseline.

Wall-clock time is diagnostic because kernels differ. Candidate evaluations,
model forward passes and estimated multiply-accumulates are the primary compute
budget.

## Required measurements

1. Exact byte recovery over the full masked region. A masked byte counts as
   recovered only when the run committed it. A byte that the reconstruction
   holds without a commit was not paid for and is `unresolved`.
2. Per-byte negative log likelihood or calibrated candidate loss.
3. Work-to-recovery: candidate evaluations and forward passes required to reach
   exact recovery.
4. Unresolved positions after each refinement step.
5. Failure buckets by mask type and sequence structure.
6. Model parameters, peak memory, training updates and inference compute.
7. Miss split of every wrong masked byte, per run:
   - `unresolved`: the position was never committed.
   - `misranked`: the position was committed, and the target byte was at rank
     2 to 8 of its candidate distribution. A better ranking or a second pass
     can repair it.
   - `missing`: the position was committed, and the target byte was below rank
     8. Reordering cannot repair it. The model needs to change.

   The rank cutoff (8 of 256) is fixed before any run and printed in every
   report. `inexact_cases_misranked_only` counts the failed cases that a
   ranking fix alone could recover.
8. Per-seed differences for every gain, and the number of seeds with a positive
   difference. These are diagnostic. The decision rule is still the pooled one
   under "Matched controls".
9. Schedule split, when a run attaches oracle-context distributions. An
   oracle-context distribution is the same model's prediction for one masked
   byte when every other masked byte is set to its true value. It is computed
   after the run. It reads the hidden target, so it is never billed and never
   used for routing. With it, a wrong byte is one of two things:
   - `schedule_miss`: the model is right once its context is right. A better
     order or a second pass can repair it.
   - `model_miss`: the model is wrong even with the right context.

   `oracle_context_exact_recovery` is the exact recovery that the model
   reaches when every context is right. Routing and revision compete only for
   the distance between arm B and this number.
10. Template-only cases. In the generated records the id digits and the payload
    letters are random, and the checksum digits are SHA-256 of the record body.
    A learned model cannot do better than a guess on those bytes. Each run
    reports how many cases mask only template bytes and the exact recovery on
    those cases. In every other case the model must guess at least one byte,
    so full-set exact recovery above the template-only share is luck.
11. Work spent, for every gain. The candidate budget is a ceiling, and arms can
    spend different work under it. Each gain reports the mean candidate
    evaluations of both arms, `work_ratio`, and `work_matched` (the two means
    differ by at most 5%). `powered_positive_result` is a statement about seeds
    only. A gain with `work_matched: false` is not a size-matched result. To
    claim it, also beat a control that spends the work of the better arm
    without its mechanism. For arm C that control looks at every unresolved
    byte, as C does, and commits one at random.

The rank split of item 7 cannot tell a ranking error from a byte that is random
over a small alphabet: a random hex digit has rank 8 or better half of the time.
Use the schedule split of item 9 to decide whether routing has anything to
recover.

Report representation gain as `B - A` and routing gain as `C - B`. Do not
attribute `C - A` entirely to routing.

Read the miss split before a routing result. If the misses of B are mostly
`missing`, routing has little to recover, and a flat `C - B` says nothing
against the routing rule.

## Routing contract

An unresolved token is a candidate distribution over bytes, not a seventh
alphabet. A routing decision must record:

```json
{
  "step": 0,
  "position": 12,
  "score": 0.73,
  "candidate_evaluations": 1,
  "reason": "highest declared uncertainty reduction"
}
```

The router may use entropy, expected uncertainty reduction or a pre-registered
weighted score. It may not inspect the hidden target, spend an unreported extra
forward pass, or bill several candidate evaluations as one. The evaluator must
recompute the work count from the trace.

## Interpretation boundary

- A B-over-A result supports the representation under the tested model and
  compute budget.
- A C-over-B result supports the routing rule under the tested budget.
- A D-over-B result supports revision under the tested budget. It says nothing
  about the routing rule.
- A tie is useful: it shows that reversible relabeling alone did not add signal.
- None of the arms establishes a cryptographic, patent-scope or general language
  modeling claim.

Related comparison points are D3PM structured transition matrices
(`arXiv:2107.03006`) and latent predictions over undecoded positions
(`arXiv:2602.03769`). ClassDiffusion (`arXiv:2405.17532`) concerns
image-personalization semantic preservation and is not the direct routing
baseline for this byte experiment.
