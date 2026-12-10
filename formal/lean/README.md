# SCBE mathematical contracts in Lean

This project formalizes selected SCBE formulas and the contracts between encoding,
geometric scoring, directed routing, decisions and reference-state admission.
It extends the repository's existing system map; it does not replace the runtime.

The proof project contains **326 Lean theorems** (320 before the side channel, 294 before the quines and the 25-claim set, 231 before the per-claim coverage of 9 December 2026, 208 before that day's patent audit, 60 before the 3 December 2026
extension, see below). The build and axiom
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
| `SCBE/Mobius.lean` | Layer 7 in any real inner product space: positive Möbius denominator and closure in the ball; conformal-factor and separation identities; Möbius translation preserves the Poincaré distance argument (isometry); left cancellation `(-a) ⊕ (a ⊕ u) = u`; linear isometries commute with `⊕` (`Q (a ⊕ u) = (Q a) ⊕ (Q u)`, the composition-order conversion) and preserve distance, so the whole phase transform `u ↦ Q (a ⊕ u)` is an isometry; whole mirror preserves distance; a nonzero translation is not mirror-equivariant; the edge mirror `a ⊕ -((-a) ⊕ u)` fixes `a`, is an involution and is an isometry | Exact real arithmetic; points strictly inside the unit ball where stated; `Q` a linear isometry; the formula is the provisional's `⊕` |
| `SCBE/Breathing.lean` | Layer 6 in polar form `tanh s • e`: distance argument from the origin is `cosh (2 s)`; breathing by `b` multiplies that distance by exactly `b`; fixes the origin, commutes with the mirror, composes multiplicatively, is undone by `b⁻¹`; not an isometry for any `b ≠ 1`; Python's L12 term `pd = abs(‖T_b u‖ - ‖u‖)` is positive for every `b ≠ 1`, so it lowers the bounded safety score for contraction as well as expansion | Unit direction `e`; `b > 0`; no claim about the Python `t ↦ b` schedule or floating-point clamping |
| `SCBE/PhiLadder.lean` | `phi` is the golden ratio; counter-weight `w (1 - 1/phi)` demotes a tongue by two steps and not one; `Lambda / phi^k = 3/2 phi^(2-k)`; boundary tension `phi^(i + 1/2)` with dampening falling outward; integer multiples of adjacent tongue periods never coincide (irrationality); the points at radii `1/phi`, `1/phi²`, `1/phi³` lie at distances exactly `3 log phi`, `log √5`, `log phi`, and `1/phi` to `1/phi²` is `log (phi³/√5)` | Exact real arithmetic; weights `phi^k` and `Lambda = 3/2 phi²` as defined in the 2026-03-24 vault note; "most irrational" (Hurwitz) is not formalized |
| `SCBE/Geodesic.lean` | `poincare_geodesic` (`src/crypto/hyperbolic_viz.py`) is an exact constant-speed geodesic: endpoints `u` and `v`, distance `2ts` from `u` and `2(1-t)s` to `v`, and the code's direction `-u ⊕ v` is `tanh s • e`; two points on one ray are `2|a-b|` apart; negation keeps the radius, so a negative sign does not move a point toward the boundary; the old `≥ 1` clamp in `project_to_poincare_with_realm` capped the radius at `ln 39 ≈ 3.664` and was not monotone (norm 0.99 lands farther out than norm 2); `tanhProject`, which the code uses since 2026-12-03, puts `v` at radius exactly `2‖v‖` and is strictly monotone | Unit direction `e`; `‖u‖ < 1`; clamp `ε ≥ 0` as in the code's `1e-6`; distances stated as `ballArgument = cosh (distance)` |
| `SCBE/Langues.lean` | Langues metric `Σ w e^{β(d+s)}`: positive; strictly increasing in each deviation; unique minimum at the ideal state at every phase; each term inside the breathing band `[w e^{β(d-1)}, w e^{β(d+1)}]`; a phase and its antiphase average to `w e^{βd} cosh(β sin θ) ≥ w e^{βd}`. Flux: `ν_min L ≤ L_f ≤ L`, `L_f` increasing in every `ν`, `n ν_min ≤ D_f ≤ n`, the clip stays in `[ν_min, 1]`; the closed form `ν̄ + σ/(κ²+Ω²)(κ sin Ωt − Ω cos Ωt) + C e^{−κt}` solves the flux ODE and swings at most `σ/√(κ²+Ω²)` around `ν̄`. Lyapunov: the spec's `V = L(x,t) − L(μ,t)` rises with the phase while `x` stands still; a clamped descent on the deviation never rises and reaches the ideal after at most `d₀ e^{β}/c` steps under any breathing schedule | Weights and growth rates nonnegative (positive for strictness); breathing value `s ∈ [-1, 1]`; `κ² + Ω² > 0`; discrete descent `d ← max 0 (d − c e^{β(d+s)})`. This is the Layer 3 metric only, not the enforcement-state stability of innovation 4 |
| `SCBE/SpecAudit.lean` | Notion Core Theorems 2 and 4 and "Chapter 4: Formal Security Proofs". Realification keeps the norm and is real-linear; `R^(d²)` is strictly increasing for `R > 1`, and `R^(d²) = (R^d)^d`; `H(3, φ) = φ⁹ = 34φ + 21 < 89` and `φ⁶ = 8φ + 5 < 21` (the page's 45,000 and 518,400 do not follow); `10^(1/4) < 10^(1/2)` and `10^0.81 < 10` (the chapter's 3.16 and 631 do not follow); two quorums of 2 out of 3 centres can share one centre; `μ ⊕ tanh s · e` sits at distance `2|s|` from any centre `μ`, and equal-norm offsets give equal distances | Statements about the formulas as written. They say nothing about ML-DSA or ML-KEM security, which the chapter's reductions rest on |
| `SCBE/PlanetKey.lean` | Code-offset snapping for `src/crypto/planet_key.py`: with `k = round (x/g)` and offset `x − k g`, any `x'` within `g/2` of `x` snaps back to `k`, and a drift of one full step lands on `k + 1`; radius steps split uniquely as `shell · m + depth` with `0 ≤ depth < m`, and shells are monotone in the radius | Step `g > 0`; round half up (`⌊x + 1/2⌋`), as the Python `snap` computes it. Key secrecy is ML-KEM's, not a consequence of these theorems |
| `SCBE/CoreTheorems.lean` | Notion formula sheet and Core Theorems 1 and 3. Contexts in `[0, 1]⁶` with weights `diag(1, 1, 1, 1.5, 2.25, 3.375)` have squared distance `≤ 81/8`, so `d_level = min(6, ⌊d⌋) ≤ 3` and `H` never exceeds `1.5⁹ ≈ 38.44`; under constant disagreement trust is `0.9ⁿ` and ten consecutive rounds below `0.3` first end at round 21; the gate `E < μ − kσ` admits at most `1/k²` of the valid patterns for any distribution (`≤ 1/9` at `k = 3`); polar form is unique on `(0, ∞) × (−π, π]` and not injective at `A = 0`; `arg` never reaches the UM or DR sectors, and reaches CA only on the negative reals; `tanhProject` stays inside the ball at radius `2α‖x‖`; `d_H(0, x) ≤ ln (2/(1 − ‖x‖))`, so distance grows logarithmically toward the boundary | Components normalised to `[0, 1]` as the sheet states; `σ` only needs `Σ (E − μ)² ≤ N σ²`; real arithmetic (float64 `tanh` is exactly 1 past `|r| ≈ 19`, which is outside these statements) |
| `SCBE/PatentAudit.lean` | Adversarial audit of provisional 63/961,403 (report: [PATENT_AUDIT_20261209.md](PATENT_AUDIT_20261209.md)). Breathing plus the `base · exp b` threshold loosens the gate for `b ≥ 1`, while a fixed threshold tightens it; Dirac's degree condition holds on a directed graph that has no directed Hamiltonian path, and straight-line code fails Dirac and Ore but has one; a Hamiltonian path of a lifted graph uses a transition the program does not have; a state-only deviation alarm cannot tell a reordered trace from the legal one, while the edge check can; a short-circuit pipeline's work names the failing stage, and a run-all pipeline's work is constant; a strict discrete Lyapunov function rules out cycles, and on a finite space every run settles | Breathing scales the distance from the trusted centre (as in `Breathing.lean`); graphs of four blocks for the counterexamples; unit cost per check; strict energy decrease on every move |
| `SCBE/PatentClaims.lean` | The naive core of each of the 28 claims of the recovered `[1403].docx` (best candidate for 19/691,526) and two points of the 12-claim text of 63/961,403: the clamped embedding is inside the ball; `R^(d²)` is not linear; the decision gate is monotone for any thresholds; the runtime merge is commutative and associative, never lowers severity outside REROUTE, and lets REROUTE absorb DENY; the incremental centroid is the exact mean and stays in the ball; deny-first and safe-first memories disagree on an overlap; hash-chain noise has exactly the target length and the same bytes whichever predicate failed; restart is transparent when load inverts save; quarantine never widens; coverage and confusable scores lie in `[0, 1]`; a signed receipt is executed only if verified; a bijective round trip never raises the tamper signal; ASCII survives the NFC + UTF-8 stub; a request on the centroid has the lowest cost and the highest null-space anomaly; arcs rise with risk and inertia; a separator splits tokens uniquely, axes are recoverable and vocabularies disjoint; phase offsets are 60° apart; plain translation `a + u` changes `d_H` and can leave the ball | Hash functions, signature schemes, NFC and canonicalisation are parameters; SHA-256, ML-DSA and ML-KEM security are hypotheses, never conclusions |
| `SCBE/PatentSecond.lean` | Second provisional, claims 13-24: with `n = 3f + 1` and quorums of `2f + 1` two quorums share an honest agent; `φ^(n+1) = F(n+1) φ + F(n)` (Fibonacci and φ-ratio weights agree) and the listed 1.62 … 11.09 are `φ^1 … φ^5` within 0.01; critical implies strict but standard and strict are not nested; `a + bφ` is injective on integer pairs (the quasicrystal projection does not collide) | Claim 24 (π^φ transcendence) is an open problem, recorded in `PATENT_COVERAGE.json`, not proved |
| `SCBE/PatentN25.lean` | The 25-claim `[1229].docx` set (best candidate for the 2026-05-28 filing): `R^(d²)` overtakes every `B^d`; the deny noise takes no key, so anyone holding the request recognises it; smoothed swarm trust stays in `[0, 1]` and one invalid vote from a fully trusted agent is not excluded when the threshold is at most `α`; flipping every sign changes the Hopfield energy only through the bias, so with zero bias the inverse of a legitimate pattern looks legitimate | Hash functions are parameters; a keyed derivation's security would be a PRF hypothesis |
| `SCBE/PatentQuines.lean` | Quines across layers: identity rung; for an idempotent operation the fixed sources are exactly its outputs; a layer stack fixes what every layer fixes; bijective round trips fix every input; full-period rotation and order-6 tongue rotation; quine-cube charts (bit permutation + XOR) are bijections and compose, and the phase `(g mod 6, g mod 64)` returns exactly at 192; the state quine keeps its constructor, a refusal changes nothing, a neighbour-only goal check launders a goal in two steps and a whole-history check never does; crossover only inherits, elitism never lets the best fitness fall | Charts over six bits; goals modelled with natural-number values and roots |
| `SCBE/PatentSideChannel.lean` | Side-channel approval, the alternative to fail-to-noise: points at one radius are one hyperbolic distance from the centre, so a refused path around the side never enters; the answer does not depend on the path; a side handle never executes; burning the Sacred Egg commitment locks out the owner, while the side channel keeps the owner verified | Trusted centre at the origin; commitments and handles abstract |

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
   *Partly done 2026-12-03:* `Mobius.lean` proves the phase transform is an
   isometry and the composition-order conversion; `Breathing.lean` proves the
   exact radial deformation. Still open: the Python schedule `t ↦ b(t)`, the
   `tanh`/`artanh` clamping near the boundary, and a bridge from these
   inner-product statements to the `Fin n → ℝ` definitions in `Geometry.lean`.
4. Prove numeric refinement with explicit tolerances, finite-value handling and
   dimension checks, then connect each named TS/Python profile independently.
5. Prove concrete table decoding from the exported vocabulary, eliminating the
   current tested correspondence boundary for the six codec equivalences.
6. Model reference averaging, cache invalidation, state recovery and concurrency;
   the current admission theorem covers only the final decision gate.

Training gains, attack detection rates, latency, Lyapunov stability of the
enforcement state and cryptographic indistinguishability require their own
evidence and are not consequences of these theorems. (`Langues.lean` proves a
descent statement for the Layer 3 metric only.)

## 3 December 2026 extension

Receipt: [evidence/proof-hyperbolic-phi-langues-core-planet-audit-20261203-r6.json](evidence/proof-hyperbolic-phi-langues-core-planet-audit-20261203-r6.json)
(208 theorems), checked on Windows with the pinned Lean 4.19.0 and Mathlib
`c44e0c8`. Before the extension the same checker passed the original 60 theorems
on this machine. The earlier receipts of the same day are kept as history:
`proof-hyperbolic-phi-20261203.json` (126 theorems), `-r2.json` (127, after
`mobiusAdd_not_mirror_equivariant` was added) and
`proof-hyperbolic-phi-langues-20261203-r3.json` (165, before `CoreTheorems.lean`),
`proof-hyperbolic-phi-langues-core-20261203-r4.json` (187, before `PlanetKey.lean`) and
`proof-hyperbolic-phi-langues-core-planet-20261203-r5.json` (192, before `SpecAudit.lean`).

What the new files settle, and what they correct:

- **Layer 7.** The kernel's `pipeline14.ts` carried its own `mobiusAdd`, which
  did not match the provisional's formula until commit `a7a77eec4` (3 December
  2026). `hyperbolic.ts` always had the correct one. `Mobius.lean` proves the
  provisional's formula is an isometry, in every dimension, so the claim chart's
  L7 "true isometry" row is now a theorem about the formula the pipeline uses.
- **Composition order.** `isometry_mobiusAdd` proves `Q (a ⊕ u) = (Q a) ⊕ (Q u)`.
  The text writes translate-then-rotate; the kernel's default rotates first. The
  shift conversion `a' = Q a` (`adaptLayer7Shift`) is therefore exact.
- **Layer 6.** `breathing_penalty_both_directions` proves the Python L12 phase
  term penalises contraction `b < 1` as well as expansion. The provisional and
  the draft say `b < 1` relaxes. See `PATENT_VS_CODE_20261203.md`, note C, in the
  owner's patent evidence folder.
- **Vault notes.** `notes/theory/math-discoveries-2026-03-24.md`: Discovery 1 is
  off by one step (the counter-weight demotes by two), Discovery 6's "no clean
  phi relation" is false (exact logs above), Discoveries 2–4 hold.
  `notes/round-table/2026-03-19-mirror-differential-math-verification.md`: the
  isometry, breathing-scaling and mirror claims hold, except that a nonzero
  Möbius translation is not mirror-equivariant. Summary:
  `notes/theory/2026-12-03-lean-checked-vault-math.md`.
- **Langues Weighting System (Notion spec).** Monotonicity, the breathing band,
  the unique minimum and the flux bounds hold. The spec's Lyapunov step is wrong:
  `V̇ = ∇ₓL·ẋ` drops `∂V/∂t`, and `specV_strictMono_phase` shows `V` moves with
  the phase alone. The deviation itself is a Lyapunov function, with finite-time
  convergence (`descentRun_reaches_ideal`). The spec's energy test compares the
  time mean with `L(t=0)`; the right floor is the static cost, and breathing only
  raises the mean (`lwsTerm_antiphase_ge_static`).
- **Dual Lattice Cross-Stitch (Notion note).** The Möbius geodesic is exact
  (`geodesic_from_start`, `geodesic_to_end`). The realm sign moves nothing
  radially (`negation_keeps_radius`), and the projection clamp caps every
  vector of norm `≥ 1` at radius `ln 39` (`clampProject_radius_le`); the note's
  "d = 3.664 light-realm boundary" is that clamp. The code now projects with
  `tanhProject` (radius `2‖v‖`, monotone), and
  `tests/crypto/test_dual_lattice_integration.py` checks the order and the radius. Separately, `src/crypto/hyperpath_finder.py`'s bidirectional A*
  stop rule returned paths up to 17% longer than A*; it now uses the standard
  rule and `tests/crypto/test_hyperpath_finder.py` checks it against A*.
