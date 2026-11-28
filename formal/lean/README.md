# SCBE mathematical contracts in Lean

This project formalizes selected SCBE formulas and the contracts between encoding,
geometric scoring, directed routing, decisions and reference-state admission.
It extends the repository's existing system map; it does not replace the runtime.

The proof project contains **60 Lean theorems**. The build and axiom
audit are reproducible with `verify.py`. Formal results apply to the definitions
and hypotheses written in these files. Python correspondence is a separate,
bounded executable audit. No theorem establishes complete system security,
post-quantum hardness, patent scope, or correctness of every runtime profile.

The latest saved check is
[evidence/proof-token-arrays-20261127.json](evidence/proof-token-arrays-20261127.json),
with its CI/artifact envelope in
[evidence/proof-token-arrays-20261127.metadata.json](evidence/proof-token-arrays-20261127.metadata.json).
The September receipts preserve the earlier proof before the token-array
extension and cross-platform vocabulary-hash normalization.

## What is proved

| File | Checked properties | Required assumptions |
|---|---|---|
| `SCBE/Geometry.lean` | Positive phi weights; positive weighted quadratic energy away from zero; bounded positive safety score; decreasing safety with increasing distance/phase; increasing evidence risk; positive Poincare denominator and acosh argument at least one; symmetry and diagonal argument | Exact real arithmetic; nonnegative distance/phase; positive weights; coordinates strictly inside the unit ball where required |
| `SCBE/Harmonic.lean` | `R^(d^2) >= 1`; monotonicity and strict monotonicity in nonnegative distance; cost and safety have opposite orders | `R >= 1`, or `R > 1` for strictness |
| `SCBE/Routing.lean` | Accepted transitions use directed policy edges and known endpoints; every executed edge is legal; executed transition count is bounded by fuel; a symmetric gate cannot distinguish a one-way edge from its reverse | A supplied, immutable policy; the policy's accuracy is outside this proof |
| `SCBE/Composition.lean` | Decision composition preserves both restrictions; associativity and commutativity; an aggregate allows only when every check allows; a fourteen-result specialization; rejected candidates do not update the reference; an authorized step requires a legal edge and all checks allowing | All mandatory checks reach the aggregator and all execution uses the guarded step |
| `SCBE/Codecs.lean` | Byte-sequence round trip; cross-tongue translation composition and reversal; symbol-count preservation | Each valid tongue vocabulary is equivalent to `Fin 256` |
| `SCBE/Vocabulary.lean` | The exported fixture has six tables, each with 256 entries | Fixture matches the named Python source; checked separately by the exporter |
| `SCBE/ProofLab.lean` | Readable examples showing that DENY blocks ALLOW, a two-check ALLOW exposes both obligations, and the safety score is one at the origin | Reuses the production definitions and theorems above; adds no independent runtime claim |
| `SCBE/TokenArrays.lean` | Exact weighted-token sums compose across chunks; fixed-width hardware is modulo `2^width`; no-overflow refinement; an explicit eight-bit overflow witness; common nested growth preserves adjacent layer ratios | Non-negative integer quantization for hardware sums; exact real arithmetic for layer sides; no tokenizer-quality or throughput claim |

For an annotated first session, start with [PROOF_LAB.md](PROOF_LAB.md). A
dedicated Codespaces configuration installs Lean, opens the Lean 4 extension,
fetches the selective Mathlib cache, and runs the same verifier as CI.
The engineering-only patent and implementation boundaries are summarized in
[PATENT_HARDWARE_CROSSWALK.md](PATENT_HARDWARE_CROSSWALK.md).

`Codecs.lean` supports a different token type for each tongue. Its equivalences
apply to valid vocabulary members, not arbitrary text. The concrete Python table
uniqueness and decoder agreement are checked exhaustively for all 256 bytes in
each tongue by `audit_implementation.py`; they are not smuggled into Lean as axioms.
The general sequence proof is in Lean, while the Python-table connection is tested.

The Poincare theorems cover the algebraic argument passed to `acosh`. They do not
prove the full metric's triangle inequality, boundary clamping, or floating-point
error bounds. Likewise, the fourteen-result theorem is a composition law: the
actual fourteen layers do not each emit a `Decision`. Adapters must turn required
evidence into check results before that theorem can apply.

## Bounded runtime proof-task gate

`proof_task_gate.py` is the first executable boundary between a neural or
tokenizer-produced candidate and Lean. It accepts one core-Lean claim and proof,
records the candidate's reasoning and counterargument, performs a non-authoritative
structural preflight, wraps the unchanged candidate in a fixed declaration, asks
Lean 4.19 to check it, audits the named theorem's axiom dependencies, verifies
that the generated source round-trips through all six Sacred Tongues, and writes
an immutable hash-bound receipt.

```json
{
  "schema": "scbe.lean-proof-task.v2",
  "task_id": "hardware-no-wrap-001",
  "claim": "∀ total modulus : Nat, total < modulus → total % modulus = total",
  "proof": "intro total modulus h\nexact Nat.mod_eq_of_lt h",
  "purpose": "Establish the exact no-overflow boundary for a modulo accumulator.",
  "proof_rationale": "Nat.mod_eq_of_lt closes the goal under the strict bound.",
  "failure_hypothesis": "The equality can fail when total is not below modulus.",
  "operational_effect": "Treat fixed-width accumulation as exact only below modulus.",
  "known_issues": [
    {
      "code": "runtime-correspondence",
      "description": "The theorem does not prove a particular hardware implementation."
    }
  ],
  "source_paths": ["formal/lean/SCBE/TokenArrays.lean"]
}
```

```powershell
python -X utf8 proof_task_gate.py `
  --input task.json `
  --output receipt.json `
  --lean C:\dev\tools\lean-4.19.0-windows\bin\lean.exe
```

On Lean 4.19 this no-wrap example is accepted with the recorded standard axiom
dependency `[propext]`, which is inside the same explicit allowlist used by the
project verifier. The receipt preserves that dependency rather than presenting
the proof as axiom-free.

The result is deliberately three-valued:

- `PROVED`: Lean accepted that exact declaration under the recorded executable,
  axiom policy, source hashes and tokenizer hashes.
- `REJECTED`: Lean did not accept the supplied proof. This does **not** prove the
  proposition false; another proof may work.
- `BLOCKED`: schema, policy, tokenizer, timeout or tool execution prevented a
  proof decision.

Lean is the hard wall. The preflight has no proof or falsehood verdict, cannot
rewrite the claim or proof, and cannot produce `PROVED`. It currently catches
bounded structural issues such as unmatched delimiters and records them as
warnings before the unchanged candidate reaches Lean. Admission policy may still
block unsafe execution surfaces; that is a security decision, not a logical one.

Every v2 task binds four distinct statements into its hash: what is being tested,
why the candidate was expected to prove, how it might fail, and what runtime
effect it claims. Known issues and generated preflight warnings remain in the
receipt. The claimed operational effect is explicitly not Lean-verified; source
hashes establish identity, not implementation correspondence.

The v2 profile is core-only and trusted-offline. Tasks cannot select imports,
introduce declarations, use unfinished/native proof shortcuts or enter obvious
metaprogramming surfaces. Those restrictions reduce exposure but are not an OS
sandbox. Do not expose this runner to arbitrary public tasks until it is placed
inside a separately constrained process or container. The six Tongue encodings
are reversible views of the same declaration bytes; they add provenance and
interoperability evidence, not entropy or proof strength.

## Reproduce

Install the pinned Lean toolchain using the [official Lean installation guide](https://lean-lang.org/install/manual/).
From `formal/lean`, with `lean` and `lake` available:

```sh
lake update
lake exe cache get Mathlib.Data.Real.Sqrt Mathlib.Algebra.BigOperators.Group.Finset.Basic Mathlib.Tactic.Linarith Mathlib.Tactic.Positivity Mathlib.Tactic.Ring Mathlib.Data.List.Basic Mathlib.Data.Nat.Basic Mathlib.Logic.Equiv.List Mathlib.Analysis.SpecialFunctions.Pow.Real
python -X utf8 verify.py --output validation.json
```

The toolchain is Lean 4.19.0. `lake-manifest.json` pins Issac's Mathlib fork to
`c44e0c8ee63ca166450922a373c7409c5d26b00b` and pins its transitive dependencies.
No runtime Python/TypeScript dependency is added by this project. For a first
setup that should avoid fetching the entire Mathlib cache, set
`MATHLIB_NO_CACHE_ON_UPDATE=1` before `lake update`, then use the selective command
above. Limit `LEAN_NUM_THREADS=2` on a machine running training.

`verify.py` performs a build, enumerates every named theorem in this project,
audits its transitive axiom dependencies, hashes the sources and dependency pins,
and requires three false fixtures to be rejected. The fixtures try to authorize
a reversed edge, weaken DENY to ALLOW, and exclude the valid score at the origin.
It refuses unfinished proofs, native decision shortcuts and custom axioms. Only
the standard `propext`, `Classical.choice` and `Quot.sound` dependencies are allowed.
This trust boundary follows [Lean's axiom documentation](https://lean-lang.org/doc/reference/latest/Axioms/).

Receipts are immutable: choose a new output filename for another validation.
The included GitHub workflow runs the formal check only. It does not claim that
Python correspondence passes merely because Lean builds.

For the implementation audit, use the repository's existing Python environment
with NumPy:

```sh
python -X utf8 export_vocabulary.py --check
python -X utf8 audit_implementation.py --repo ../.. --output /path/to/new-audit.json
```

The audit imports exact files from the supplied repository and records their
SHA-256 hashes. It exits nonzero on a failed contract or claim probe. Geometry
samples remain away from clamping, so they do not conceal the exact-real versus
floating-point boundary. The CFI audit enumerates all 64 loop-free directed graphs
on three vertices and checks 25 endpoint pairs in each, plus four state/type/path
checks. The full-system audit uses explicit L13 fixtures to isolate the wrapper;
it is not an end-to-end detector-accuracy experiment.

The vocabulary export uses a normalized-LF source hash so Windows and Linux
checkouts produce the same Lean fixture. The implementation receipts retain raw
file hashes for the deployed files. Scoped Git attributes keep proof sources and
their dependency pins at LF line endings.

## September 18 source review (before repair)

GitHub `main` was inspected at `91987c938c566bd6ced718a07c70fa7a62da6663`.
Its newest main-branch maintenance runs passed; dependency PR #2855 was mergeable
with passing checks. Clay had no open PRs. The recent repository-health and
Hugging Face sync issues were automated reports, not reproduced runtime failures.

A separate local SCBE worktree had uncommitted September repairs. Its HEAD alone
does not identify those repairs; the audit receipt's file hashes do. Results:

| Audit group | Published main | Local repaired sources |
|---|---|---|
| Six vocabularies: 10,758 byte/translation/empty-sequence cases | PASS | PASS |
| L12 formula: 35 finite samples | PASS | PASS |
| L12 invalid-domain rejection | FAIL: accepts NaN | PASS: 5 cases |
| L5 interior geometry: 192 checks | PASS | PASS |
| Frozen directed CFI | FAIL: accepts a nonedge even in an edgeless graph | PASS: 1,604 checks |
| Full-system refusal precedence | FAIL: REVIEW becomes ALLOW | PASS: 32 checks |
| L6 header's general isometry claim | FALSE | FALSE |

The L6 counterexample uses `u=(0,0)`, `v=(0.25,0)` and `t=15` with default
parameters. Distance changes from `0.510825623766` to `1.27706405941`.
The same implementation later acknowledges that breathing is a deformation.
The isometry statement in its header therefore must not be used as a theorem.
The initial oscillation could cross zero and lose invertibility. That was an
observed defect, not a valid theorem. The subsequent repair in this branch uses
positive bounded breathing, an inverse and explicit derivative/domain tests;
the historical counterexample above is retained for traceability.

The reviewed CFI, decision and reference-admission fixes are now included in this
branch. `audit_implementation.py` now tests the declared positive-deformation
contract, rather than demanding the false general-isometry claim. See
[the security assessment](../../docs/security/NIST_READINESS.md) for runtime tests,
crypto boundaries and unresolved deployment obligations. The current audit
receipt is separate from the pre-repair source review.

## Patent connection and next proof obligations

The local patent work package and its September 15 Lean plan distinguish exact
directed-edge enforcement from geometric approximations. This formalization
follows that boundary. The public draft's quadratic-exponential cost and the
current formula registry's bounded safety score are proved separately. They have
opposite monotonic directions and incompatible ranges; the bounded score cannot
ever exceed the legacy `100` threshold.

No authenticated submitted Claims document was available in the inspected
sources. This is an engineering-property map, not a numbered-claim coverage
analysis. The owner's private patent records and review receipts remain outside
this repository. See [SYSTEM_MAP.md](SYSTEM_MAP.md) for every layer and its boundary.

Next obligations, in dependency order:

1. Establish the directed-policy extraction and deployment chain; enforce the
   actual edge gate on every action and instrumented control-flow transition.
2. Bind capabilities to principal, resource, action, context, expiry and replay
   state. A legal CFG edge alone does not establish authorization for a tool.
3. Formalize the radial embedding and permitted phase transformations. Specify
   how breathing deforms distances and restrict its singular parameter cases.
4. Prove numeric refinement with explicit tolerances, finite-value handling and
   dimension checks, then connect each named TS/Python profile independently.
5. Prove concrete table decoding from the exported vocabulary, eliminating the
   current tested correspondence boundary for the six codec equivalences.
6. Model reference averaging, cache invalidation, state recovery and concurrency;
   the current admission theorem covers only the final decision gate.

Training gains, attack detection rates, latency, Lyapunov stability and
cryptographic indistinguishability require their own evidence and are not
consequences of these 50 theorems.
