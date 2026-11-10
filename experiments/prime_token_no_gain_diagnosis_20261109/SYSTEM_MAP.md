# Prime-token no-gain diagnosis map

Status: bounded post-hoc diagnosis only. No tokenizer, catalog, model weight,
serving pointer, promotion state, or prospective holdout is modified.

```text
independent external requests (31)
  -> frozen benchmark labels
  -> pinned local-pilot-v3 catalog.sqlite3
  -> six-view-topology-v3 search
       lexical | five_w | speech | atomic | prime | source
  -> per-arm stored ranks and controls
  -> read-only score-coverage replay
  -> DIAGNOSIS.json
```

## Nodes

| Node | Exact path | Role | Status |
|---|---|---|---|
| Catalog | `C:\dev\clay-training-runs\prime-token-catalog-20261106\local-pilot-v3\catalog.sqlite3` | Frozen retrieval data and typed view memberships | SHA-256 pinned by result |
| Benchmark | `C:\dev\clay-training-runs\prime-token-catalog-20261106\independent-requests-20261107\BENCHMARK.json` | 31 externally authored requests and reviewed relevant-source suffixes | Development evidence; source-concentrated |
| Result | `C:\dev\clay-training-runs\prime-token-catalog-20261106\independent-requests-20261107\RESULT_FULL_FIELD.json` | Existing full/ablation/shuffled rank ledger | Terminal `NO_GAIN` |
| Search | `python\scbe\prime_token_catalog.py` | Deterministic six-view scoring and topology | Reused unchanged |
| Diagnosis | `diagnose_no_gain.py` | Replays scores read-only and measures coverage, rank movement, ablation identity, and output-limit sensitivity | Complete, no training |
| Prospective holdout | `C:\dev\clay-training-runs\prime-token-catalog-20261106\prospective-watcher-20261107` | Future post-freeze independent review | Sealed from this diagnosis; 1/30 at start |

## Gate

- This run may explain the observed negative result but may not turn the same 31
  requests into a capability claim.
- Any new route derived from this diagnosis must be frozen before evaluation on
  new source-disjoint requests.
- A candidate must beat lexical/no-intervention, shuffled binding, and a matched
  control beyond the declared uncertainty gate before promotion or unfreezing.

## Measured update

- `DIAGNOSIS_V2.json` exactly replayed 31 full and lexical outcomes with zero
  mismatches.
- Atomic and prime matched every catalog section; speech matched 99.96%; source
  was absent from every query; Five-W averaged 45.64% coverage.
- The current output-limit-dependent topology frontier changed 28/31 full
  rankings when instrumentation expanded the limit. This is now a required fix
  for the next frozen candidate, not evidence for current capability.
- Targeted benchmark tests pass 17/17. Two independent diagnostic writes are
  byte-identical at SHA-256
  `b169c771a4d6f20aa08d6383b624018a9ae8a9186cce9baf7f73028d46badc4f`.

## V4 candidate boundary

The follow-up candidate changes only deterministic catalog routing:

`query -> six view scores -> fixed 200-section topology frontier -> final scores -> output limit`

The shuffled-control binding uses a separately frozen hash salt, so candidate
revision changes cannot move the control. The v4 repair is confined to this
worktree and remains unpromoted pending genuinely prospective evidence.

The subsequent auxiliary-density branch is terminal `POST_HOC_NO_GAIN`. It
retains suppressed evidence for audit and includes equal-count random feature
controls, but it is not the active route and is excluded from prospective
scoring. The unmodified v4 route remains the only candidate boundary.

The prospective boundary is now a hash-pinned preregistration rather than a
mutable branch tip. Its verifier checks the pinned v4 Git blobs, frozen catalog,
watcher configuration, admission state, and closed authority gates without
opening the prospective scoring path.

### Prospective v4 evaluator contract

The preregistration originally pinned the topology-v4 catalog implementation,
but the reusable one-shot prospective runner still identified the older
`six-view-late-output-fusion-v1` experiment. The v4 result contract now lives
in `prospective_v4_contract.py`, with an independent raw-ledger aggregate check
in `verify_prospective_v4_result.py`. It closes three previously unimplemented
parts of the frozen protocol: `no_topology` is a required effect gate, finite
evaluation uncertainty is reported as two paired standard errors and combined
with the existing two-pooled-SD threshold, and source-level regressions are
checked before a pass can be reported. These files do not open labels or
authorize scoring before the 30-request admission boundary.

`PROSPECTIVE_V4_CONTRACT_SUPPLEMENT.json` freezes those mechanics to commit
`d11c14c21d66e5a729f0afe2c7345eca640c1d36` and pins the contract, independent
verifier, and synthetic contract tests by Git blob. The preregistration verifier
accepts the supplement explicitly and checks those pins while authority remains
closed.

### Source-disjoint one-shot runner

`prospective_v4_run.py` reuses the existing E92 queue, preparation-receipt,
source-inventory, independent-label, and reviewed-benchmark schemas. It changes
only the post-admission evaluator:

```text
closed source snapshots [measured]
  -> hash-bound queue [measured]
  -> admission >=30 + catalog/source/preparation checks [measured]
  -> independent labels (opened only after admission) [measured]
  -> reviewed benchmark [measured]
  -> topology-v4 contract + controls [measured]
  -> exclusive bundle directory [measured]
  -> source-chain reconstruction + aggregate verification [measured]
  -> independent read-only SQL/rank/topology reconstruction [measured]
  -> deterministic production-evaluator replay [measured]
```

Inputs are the four existing source-chain JSON objects, the immutable catalog,
the frozen contract supplement, three distinct control seeds, and a result
limit. Outputs are `BENCHMARK.json`, `RESULT.json`, four bundled source-chain
objects, and `RUN_RECEIPT.json`. The output directory and its `.pending` sibling
are non-overwriting; a partial directory stops retry until audited. Queue size,
catalog hashes, source suffixes, preparation receipt, review completeness,
source/stratum balance, contract blobs, controls, uncertainty, or replay
mismatch all fail closed. No training, merge, serving, promotion, or partial
unfreeze edge exists. Rollback is removal of the additive experiment branch;
no weight or live catalog file is modified.

`verify_prospective_v4_bundle.py` independently reconstructs aggregate gates,
calls `independent_v4_rank_replay.py` to rebuild SQL scores, shuffled offsets,
topology propagation, result ranks, and search IDs without the production
retrieval/evaluator functions, and finally replays the pinned production
evaluator against the sealed catalog. The independent path opens SQLite
read-only and compares the complete arm ledger. Token splitting, normalization,
atomic/speech feature assembly, Five-W routing, and prime-route assembly are now
separately implemented. The lower-level atomic classifier, function-lexicon
registry, and prime sieve remain shared authorities and the narrower named
common-mode limitation; this remains evaluator integrity evidence, not learned
capability.

The successor runner declaration also pins the exact Git blobs for
`atomic_tokenization.py`, `function_lexicon.py`,
`chemistry_sieve_spectrum.py`, and `lexicons/function_primitives.json`, plus the
registry JSON's SHA-256. The one-shot receipt and independent bundle verifier
include those four authorities in their implementation-hash ledger. This does
not make the replay implementation-independent at that lower layer; it makes
the remaining common mode exact, immutable, and auditable instead of merely
named.

`PROSPECTIVE_V4_RUNNER_SUPPLEMENT.json` freezes the runner, replay verifier,
integration test, and pre-build system inventory to commit
`da30f43aa1396fa64a3b5693842002e9bd936ca6`. It is chained to both the base
preregistration and the evaluator-contract supplement, so neither admission nor
scoring mechanics can be substituted independently after labels exist.

The executable runner additionally requires a runner supplement at invocation
and checks its own Git blob, the replay-verifier blob, inventory blob/hash,
contract-supplement hash, authority fields, and admission ordering before labels
are read. This closes the gap between an externally audited runner declaration
and the code that actually performs the one-shot run.

`PROSPECTIVE_V4_RUNNER_SUPPLEMENT_V5.json` is the active declaration. It
supersedes V4, preserves the independently assembled query-feature and rank
replay, and pins the four remaining shared lower-level authorities at code
commit `8828be7e693ac9730cd8555eb32092358c0aff12`. Its declaration SHA-256 is
`b28726beed2b90251ed930c898c2a404d0477b582a8911302d2d892c1e914f92`.
Verification V5 passes all 47 source, contract, runner, inventory,
independent-replay, shared-authority, and no-promotion checks while the queue
remains 1/30. The verification SHA-256 is
`c31ca9b42f9f51ac10e3d2c9f953e727b460dad81c6df408910b1ffa0cd9d3b5`.
No labels were opened and no scoring or weight change occurred during the
transition.


