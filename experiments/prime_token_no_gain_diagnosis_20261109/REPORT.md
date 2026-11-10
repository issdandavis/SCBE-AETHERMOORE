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


