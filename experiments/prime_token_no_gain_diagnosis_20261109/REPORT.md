# Six-view prime-token no-gain diagnosis

Result: `DIAGNOSIS_COMPLETE_NO_TUNING`. The frozen 31-request result remains
`NO_GAIN`; this analysis does not change that verdict and authorizes no training,
promotion, merge, serving change, or partial unfreeze.

## What the exact replay established

- The result-limit replay reproduced all stored full and lexical ranks with
  **0 mismatches**.
- Full six-view retrieval improved 5 requests, tied 22, and harmed 4 versus
  lexical-only. Mean reciprocal-rank delta was **-0.00511**.
- Removing the source view changed **0/31** ranks. The query path supplied no
  source feature on all 31 requests, so that lane was structurally inactive.
- Speech matched 99.96% of sections; atomic and prime each matched 100%.
  Those lanes were present but did not sieve the catalog. Five-W was the only
  moderately selective auxiliary lane, matching 45.64% of sections on average.
- The full route changed the top-20 ordering on all 31 requests but left the
  relevant-source rank exactly unchanged on 22. It added an average of 155.29
  non-lexical candidate sections without producing net retrieval gain.
- Topology never improved a request against the no-topology arm, tied 27, and
  harmed 4.

## Reproducibility defect found by the diagnostic

The current topology frontier is `max(100, limit * 10)`. Expanding the requested
result limit for instrumentation therefore changes the algorithm itself. Full
rankings changed on 28/31 requests when the limit expanded from 20 to the whole
catalog; lexical rankings changed on 5/31. The first `DIAGNOSIS.json` preserves
the failed mixed-limit attempt. `DIAGNOSIS_V2.json` separates exact top-20 replay
from full-catalog coverage telemetry and closes with zero replay mismatches.

## Evidence boundary

The 31 requests cover four relevant sources, with 14/31 pointing to
`clay_sieve.py`. They are valid development evidence for the negative result but
must not be reused as a fresh holdout for a route derived from this diagnosis.

## Next bounded candidate

Before any more weight training:

1. Make topology membership independent of the output `limit`.
2. Add a deterministic selectivity sieve that suppresses auxiliary lanes whose
   query features reach nearly the whole catalog; retain typed raw evidence in
   the receipt instead of treating a dense match as routing evidence.
3. Freeze the exact route and hashes before the prospective post-freeze review
   reaches its evaluation boundary.
4. Compare against lexical/no-intervention, shuffled binding, a matched random
   route, and the unchanged parent. Do not authorize partial unfreeze unless the
   candidate beats every required control beyond the declared uncertainty gate.

## Verification

- `python -X utf8 -m pytest tests/tokenizer/test_prime_token_benchmark.py -q`
  -> **17 passed**.
- `python -X utf8 -m py_compile diagnose_no_gain.py` -> passed.
- Independent rerun produced byte-identical `DIAGNOSIS_V2.json` and
  `DIAGNOSIS_REPLAY.json`, SHA-256
  `b169c771a4d6f20aa08d6383b624018a9ae8a9186cce9baf7f73028d46badc4f`.

## V4 deterministic routing repair

Candidate revision `six-view-topology-v4` replaces the output-dependent
`max(100, limit * 10)` frontier with a fixed, bounded 200-section topology
frontier. The requested result limit is now applied only after final scores are
complete. A 220-section regression fixture proves that top-5 is the prefix of
top-20 while both calls use the same internal frontier.

The first controlled replay (`RESULT_V4_REPAIR.json`) caught a second confound:
the shuffled-control offset was salted with the candidate algorithm revision,
so changing v3 to v4 silently changed all three controls. The control salt is
now frozen independently of candidate revisions. A monkeypatch regression test
proves that a future algorithm revision changes the search identity but not the
shuffled binding or resulting ranks.

`RESULT_V4_REPAIR_V2.json` re-ran the frozen 31-request development benchmark.
All aligned, lexical, no-intervention, ablation, no-topology, and three shuffled
control rank ledgers are exactly identical to v3. The candidate remains
`NO_GAIN`: full MRR is 0.509194 versus 0.514308 for lexical-only, and no evidence
gate passes. This repair therefore authorizes no route promotion, training, or
partial unfreezing. Because these requests were already inspected during the
diagnosis, the replay is post-hoc repair evidence, not a prospective holdout.

## Auxiliary-density sieve: refuted

An optional deterministic sieve suppresses non-lexical query features that
match more than 95% of catalog sections. Suppressed features are removed from
both scalar scoring and topology groups, but remain visible in a separate raw
evidence path. An audit-only forced-suppression control can remove an exact
feature set and rejects attempts to suppress lexical evidence.

`RESULT_SELECTIVE_SIEVE.json` compared the density candidate with unsieved full,
lexical-only, no-intervention, three shuffled bindings, and three matched-random
feature suppressions. Each random arm removed exactly the same number of
matched features per view. The sieve suppressed 13 features on every request
and scored MRR 0.507427, below unsieved full at 0.509194 and lexical-only at
0.514308. It improved 0, tied 29, and harmed 2 requests versus unsieved full.
All nine uncertainty gates failed. The threshold must not be tuned on these same
requests, and this route must not be sent to the prospective holdout. Status:
`POST_HOC_NO_GAIN`; promotion and partial unfreeze remain `NONE`.

## Prospective protocol frozen before admission

`PROSPECTIVE_V4_PREREGISTRATION.json` pins the clean v4 candidate at commit
`3b6dabdf31609760948a8eccfdd929b3c6efd970`, including exact Git blobs for the
catalog search, evaluator, regression test, and canonical replay result. It also
pins the catalog database and manifest hashes, watcher configuration, 30-request
admission floor, source/session-disjoint requirement, result limit, shuffled
seeds, uncertainty rule, independent replay requirement, and default `NONE`
promotion/unfreeze decisions. The refuted density sieve is explicitly excluded.

`PROSPECTIVE_V4_VERIFICATION.json` passed every frozen-state check at 1/30
candidates with scoring and training intake still closed. The verifier performs
no retrieval scoring and changes no weights. Future evaluation must execute the
pinned candidate commit from a clean bounded worktree after admission, not the
later experimental branch state.


