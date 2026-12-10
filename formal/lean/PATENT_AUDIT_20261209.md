# Adversarial Lean audit of provisional 63/961,403 (2026-12-09)

**Verdict:** sound for what it states. `SCBE/PatentAudit.lean` holds 23 theorems. All of them are proved, the
axiom audit (run from a separate file) shows only `propext`, `Classical.choice` and `Quot.sound`, and
`autoImplicit` is off. An independent kernel replay was not run: lean4checker, nanoda and lean4lean are not
installed here.

**Scope.** This audit reads the **specification text** of the provisional, as it is in
`PATENT_CONSOLIDATED\02_provisional_source\SCBE-AETHERMOORE-provisional-patent.md`. It does not read the claims as
filed: which claim text was filed is still unconfirmed (see `PATENT_CONSOLIDATED\INDEX.md`).

**Two rulers.** A finding here asks whether a mechanism does what the text says it does (the patent ruler). It does
not ask whether the mechanism is the best one (the benchmark ruler). Whether a change falls inside issued or
pending claims is a question for an attorney, not for this file.

**Change rule.** Nothing below removes or renames a claim-bearing mechanism. Each proposal is an **alternative**
to keep next to the primary mechanism, with the decision record naming which one fired.

## Results by mechanism

| # | Text (provisional) | Proved | Kind of finding | Additive alternative |
|---|---|---|---|---|
| 1 | III.2.2: threshold `base · exp(b(t))`. II.2: a rising `b > 1` expands the vectors, "tightening trust criteria" | `accepts_mono_of_one_le`, `loosens_strictly`. Breathing multiplies the distance from the centre by exactly `b` (`Breathing.breathing_scales_distance`). Together with the exp threshold, raising `b` above 1 **loosens** the gate: everything accepted stays accepted, and some request that was refused gets accepted | Contradiction between two formulas in the text | Keep the threshold fixed and let breathing move only the points. That is what the TypeScript kernel does. `fixed_threshold_tightens(_strictly)`: with a fixed threshold, raising `b` tightens, as the text intends |
| 2 | III.3.2: "If every vertex has degree ≥ n/2, the graph is Hamiltonian" (Dirac), applied to the directed graph G of III.3.1 | `dirac_holds_but_no_directed_path`: a 4-block directed graph meets Dirac's degree condition and has no directed Hamiltonian path | Undirected theorem applied to a directed graph | For directed graphs, use a directed criterion (Ghouila-Houri). Better: a linear order that always exists, such as the reverse postorder of a depth-first search, which needs no Hamiltonian path |
| 3 | III.3.2: "If both fail, the graph is likely not Hamiltonian" | `straight_line_fails_dirac_has_path`: straight-line code fails Dirac and Ore, and has a Hamiltonian path | Sufficient condition read as necessary (also noted 2026-07-22) | Same as row 2 |
| 4 | III.3.3: lifting makes "the lifted graph" Hamiltonian, bypassing obstacles "e.g., graph bipartiteness" | `lifted_path_not_legal`: when the program's graph has no Hamiltonian path, any Hamiltonian path of a lifted or augmented graph contains a transition the program does not have. `switch_has_no_ham_path`: a 3-way switch (bipartite) is such a graph | The canonical path certifies an illegal transition as legal | Mark the waypoints added by lifting as not executable, and reject at runtime every step that is not an edge of the program |
| 5 | III.3.5: alert when `‖runtime_state(t) − C(s_current)‖ > δ` (deviation of the instruction pointer from the curve) | `stateOnly_blind`, `hijack_same_alarm`: an alarm computed from the current state alone gives the same verdict to any two traces through the same blocks. A reordered (return-oriented) trace through legal blocks raises no alarm when the legal run raises none. The edge check tells the two apart | Detector cannot see the transition, which is what a ROP/JOP chain corrupts | Keep the curve deviation as an anomaly score. Add the edge check, which `Routing.lean` already proves for the guarded step ("every executed edge is legal") |
| 6 | Innovation 3: fail-to-noise prevents telling apart "wrong intent, wrong phase, wrong signature, DoS" | `shortCircuitWork_names_stage`, `shortCircuit_distinguishes`: a pipeline that stops at the first failing check does work equal to that check's position. `src/api/orderedRejection.ts` does this (6 stages, cheapest first, "First failure short-circuits"), so the time to the noise names the stage | Side channel against the property claimed. The noise payload itself is not at fault | Run every stage, then combine (`Composition.lean`: the aggregate allows only when every check allows), then emit noise. `fullWork_constant`: the work is then the same for every request. Pad the response length too |
| 7 | Innovation 4: "dV/dt < 0 along all system trajectories", "mean-square stability", "no limit cycles" | Positive: `no_cycle`, a strict discrete Lyapunov function rules out oscillation; `converges`, on a finite state space every run settles. Against: `Langues.specV_strictMono_phase` (already proved) shows the text's `V = L(x,t) − L(μ,t)` **rises** with the phase while the state stands still, so `dV/dt < 0` along all trajectories fails for it. "Mean-square" is a property of stochastic systems; the text gives no noise model | The proof is a sketch (as already recorded); one sub-claim is false for the stated V | State Innovation 4 for the discrete enforcement map, with V defined on the deviation only. `no_cycle` and `converges` then give "no oscillation" and "settles". `Langues.lean`'s clamped descent reaches the ideal in finite steps under any breathing schedule. Say "asymptotic", or add a noise model to claim mean-square |
| 8 | Innovation 3: "converges to a stable energy minimum if the request is authentic. Convergence failure ... signals an anomaly" | `converges`: IF updates are asynchronous with symmetric weights and zero self-weights (not stated in the text), every input settles, authentic or forged. Narrowed after the fidelity review | Under those dynamics, half the signal never fires. Under synchronous updates it fires for a reason unrelated to authenticity | Keep the residual energy (how far the settled state is from the stored trusted patterns) as the signal. Drop convergence failure |

Not new, already proved elsewhere, and relevant to the same text:

- **II.2 / III.2.4, phase transform preserves `d_H`:** true. `Mobius.lean` proves `u ↦ Q(a ⊕ u)` is an isometry.
- **III.2.1, "d_H grows exponentially as vectors approach the boundary":** false as worded.
  `CoreTheorems.dist_origin_exp_le` gives `d_H(0,x) ≤ ln(2/(1−‖x‖))`, so the distance diverges like a logarithm.
  The quantity that grows exponentially in `d_H` is the size of the boundary (the circumference at a given
  hyperbolic radius). Suggested wording for a continuation: "d_H diverges as ‖x‖ → 1".
- **Numbers that the text gives without data:** "90%+ detection", "< 0.5% overhead" and "single O(1) distance
  check" are outside Lean. They need measurements. Finding the closest point on a curve is not O(1) in general.

## Checks

| Check | Result | Evidence |
|---|---|---|
| Compile | proved, 23/23 | `review_loop.py lean --name patent-audit-20261209 SCBE/PatentAudit.lean` (ledger `.review-loop/ledger.jsonl`) |
| Axioms, from an outside file | 23 reports, only the 3 standard axioms | wrapper file: `PatentAudit.lean` + `#print axioms` per theorem, run with `lake env lean` |
| Trust scan | 0 critical | `lean_trust_scan.py`. The warnings were Unicode subscripts, plus `autoImplicit`, which is now off |
| Independent replay | **not run** | lean4checker / nanoda / lean4lean are not installed |
| Shortcut regex used by `verify.py` | clean | no `sorry`, `admit`, `native_decide`, `axiom` |
| Fidelity (strawman) review | see the section below | fresh reviewer agent, given the patent text, the Lean file and `orderedRejection.ts` |

## Fidelity review (fresh reviewer, 2026-12-09)

A separate agent read the provisional, this Lean file and `orderedRejection.ts` and argued the owner's side: where
does a fair reading of the text escape each theorem? It ran its own checks (in the session scratchpad:
`pbhg_check.py`, `timing.cjs`, `hopfield_check.py`). It found the math correct everywhere. Its verdicts on fidelity:

| Row | Verdict | Caveat |
|---|---|---|
| 1 PBHG | stands with caveat | "Never tightens" is proved with the trusted centre at the origin only. Off the origin (centre at `d_H` 1.5) the reviewer measured a mixed picture. With only `u` breathing, some requests tighten. With `u` and the centre both breathing, a step from `b = 1` to `b = 1.1` tightened 768 requests and loosened 94 (base 0.5). At `b = 3` nothing tightened in any setting. Some request loosened in every case tried. Five of the six realm centres in the code are off the origin |
| 2 Dirac / 3 Ore | stands with caveat | With a directed criterion (Ghouila-Houri, Woodall) the text's sentence is true, and the 4-block graph does not meet it. The finding is that the undirected test is the wrong test for a directed G. The straight-line example has a Hamiltonian *path* but no *cycle*. A stronger point: every CFG whose entry block has in-degree 0 fails the directed tests, and every CFG with 5 or more blocks and a block with at most 2 neighbours fails the undirected ones. So "both fail" carries no information on real CFGs |
| 4 Lifting | stands with caveat | Proved for the same block set. With added waypoint vertices, the same holds for the order in which the path visits the original blocks, but that step is not formalised. The finding bites because III.3.4 calls the curve "the canonical execution path" |
| 5 State-only | stands with caveat | Faithful to III.3.5's nearest-point projection. A reading that escapes: III.3.4's supervised option maps pairs `(v_i, v_{i+1})`, which is transition-aware. The example is block reuse, not gadget-level ROP. Data-only attacks follow legal paths and are invisible under every reading |
| 6 Fail-to-noise | stands with caveat | The noise itself is good: a constant 88-character random payload, measured. The unit-cost model overstates the leak. Measured locally, the stages fall into three timing groups ({S0}, {S2}, {S3..S5}), microseconds apart. The module is imported only by a unit test, not deployed. Its result object also carries `rejectedAt` and the rationale text, which must never reach a caller |
| 7 Lyapunov | stands with caveat | The Lean proves the discrete implication (a strict V means no cycles) and needs a finite space to settle. The text claims continuous time on a 9-D manifold with outside threat input, and mean-square stability. Neither is covered. The real gap is that V is never constructed |
| 8 Hopfield | **strawman as first stated; narrowed** | "Never fires" holds only for one-unit-at-a-time updates, symmetric weights, zero self-weights and no step budget. The text states none of these, and the energy decrease is assumed in Lean, not proved. With synchronous updates, 2,464 of 3,000 random symmetric 12-unit nets ended in 2-cycles. What survives: under asynchronous dynamics the convergence-failure half of the signal is dead weight. The residual-energy half is untouched |

Corrections made after the review: the Lean docstrings now carry each scope limit above. Row 8 in the first table
should be read with this narrowing.

## Naive coverage of every claim set (later the same day)

`PATENT_COVERAGE.json` maps every claim of four claim sets to the theorems that decide its naive core.
`patent_coverage.py` checks the map against an axiom receipt. CI runs it after `verify.py`, so a renamed, missing
or non-standard theorem fails the build. The four claim sets:

- **P:** the provisional specification.
- **D12:** the 12 claims of 63/961,403, from the clean PDF on Google Drive.
- **N28:** the 28 claims of `[1403].docx`, the best candidate for 19/691,526.
- **S12:** claims 13-24 of the second provisional, for which no filing receipt was found.

| Set | Claims | Decided in Lean | Not mathematical / empirical | Open problem |
|---|---:|---:|---:|---:|
| P | 11 | 10 | 1 | 0 |
| D12 | 12 | 6 | 6 | 0 |
| N28 | 28 | 27 | 1 | 0 |
| S12 | 12 | 7 | 4 | 1 |

"Decided" counts five statuses:

- proved;
- proved with a finding next to it;
- refuted as written, with a corrected form proved;
- proved relative to a stated cryptographic or Unicode hypothesis;
- structural.

New findings from this pass:

1. **N28-1 / N28-23.** The runtime merge (`_escalate_decision`) never lowers severity among ALLOW to DENY. REROUTE
   absorbs everything, including DENY, so one check proposing REROUTE turns another check's DENY into REROUTE and
   then into an allowed replacement (`c1_reroute_absorbs_deny`). Claim 23 intends this, but the claims should say it.
2. **N28-6.** The claim gives no order for the adversarial and safe memories. On a hash in both sets, deny-first and
   safe-first disagree (`c6_orders_disagree_on_overlap`). Recommend: deny-first, stated in the claim.
3. **N28-8.** The persisted list (centroid, cost, count, trust history, adversarial memory) leaves out claim 6's safe
   memory. After a restart those requests are checked again. This fails safe, but "continues from the restored
   trajectory" is then not exact.
4. **N28-11 against N28-22.** Claim 11 claims cheapest-reject-first short-circuiting. Claim 22 claims not disclosing
   which predicate failed. The bytes satisfy 22 (`c22_payload_hides_reason`). Short-circuit timing names the stage
   (`shortCircuitWork_names_stage`). Keep the short-circuit for the pre-filter and evaluate the container's predicates
   all at once.
5. **N28-24 against N28-1.** A request exactly on the session centroid has the lowest governance cost and the highest
   null-space anomaly (`c24_centroid_tension`). The composite risk must say how the two are weighed.
6. **D12-3.** The clean PDF's claim 3 states `T_phase = Q(t)(a(t) + u)` with "a translation vector". Plain translation
   changes `d_H` and can leave the ball (`d3_plain_translation_breaks_invariance`). The provisional specification's
   Möbius `⊕` keeps it (`ballArgument_phaseTransform`).
7. **D12-4.** Embedding the same graph in a higher-dimensional manifold keeps its edges, so it cannot change whether a
   Hamiltonian path exists (`d4_embedding_keeps_edges`). Lifting must add transitions or blocks
   (`lifted_path_not_legal`).
8. **S12-19.** "Fibonacci-weighted" and "φ-ratio weighted" are the same weights (`s19_phi_pow_fib`), and the listed
   values are `φ^1 … φ^5` (`s19_listed_weights`). But the levels are not nested as written: a holder of RU alone
   passes strict and fails standard (`s19_levels_not_nested`).
9. **S12-24.** "Mathematically proven transcendental security" for π^φ asserts a fact nobody has proved:
   - Gelfond-Schneider needs an algebraic base, and π is not algebraic.
   - It would follow from Schanuel's conjecture, which is unproved.
   - Transcendence of a public constant adds no secrecy to a key.

   Recommend: drop "proven", and rest key secrecy on the KDF's secret input.

Positive results worth keeping:

- The decision gate is monotone for any thresholds, ordered or not.
- The incremental centroid is the exact running mean and never leaves the ball.
- The noise has exactly the target length.
- `n = 3f + 1` quorums always share an honest agent.
- `a + bφ` never collides on integer pairs, which is the quasicrystal projection's injectivity.
- The tongue separator makes tokens uniquely decodable, the axis recoverable, and vocabularies disjoint.

## The filed set, the quines, and what matters to the goals

**Which text was filed.** All five recovered nonprovisional DOCX files were written by a script: python-docx is the
author, the date is the template's, and the revision is 1. The script is `scripts/legal/assemble_patent_spec_docx.py`,
added on 2026-05-27 in a commit co-authored with Claude Sonnet 4.6. It reads `docs/legal/PATENT_CLAIMS_EXPANDED_v2.md`.
Who wrote the claim text does not affect inventorship. At 00:04 on 2026-05-28, the filing day, that claims file opens
17 of `[1229]`'s 25 claims word for word, and it has none of the 28-claim set's claims 26-28. Those first appear on
2026-05-30. So `[1229]` (N25) is the better candidate for 19/691,526, as Issac said. Claims 26-28 of N28 were written
after the filing.

**What N25 words differently, and what that changes:**

- **Claim 1:** "super-exponentially as the point approaches the boundary". This holds in `d_H`
  (`n25_1_beats_every_exponential`). It does not hold in Euclidean closeness, where `d_H` grows like a logarithm.
- **Claims 7, 21, 22:** the noise is "indistinguishable from a valid output to an observer not holding the keys".
  The code's derivation takes no key (`SHA-256("fail-to-noise:" + content hash)`), so anyone holding the request
  recomputes it and recognises a denial (`n25_7_unkeyed_noise_recognizable`). This is the most important open gap.
  Fix: key the derivation (HMAC under a server secret) and evaluate the container's predicates all at once.
- **Claim 23:** smoothed swarm trust "thereby" gives Byzantine fault tolerance. One invalid vote from a fully trusted
  agent is not excluded when the threshold is at most α (`n25_23_one_bad_vote_not_excluded`). The safety comes from
  quorum overlap (`s15_bft_honest_witness`).
- **Claim 24:** with zero bias, the exact inverse of a legitimate pattern has the same Hopfield energy as the
  pattern (`n25_24_zero_bias_inverse_looks_legitimate`).

**Quines across layers** (`PatentQuines.lean`, candidate continuation material):

- **Semantic quines:** fixed points. For an idempotent operation the fixed sources are exactly its outputs. A layer
  stack keeps every common fixed point. Bijective round trips fix every input, and the claim-15 tamper signal fires
  exactly where that fails.
- **Rotation:** a full-period rotation returns the source, and the six tongues rotate with order 6.
- **Quine cube:** every generation's chart is a bijection, charts compose, and the phase cycle is exactly 192.
- **State quine:** checked against the actual code, gate 4 compared only neighbouring goals. A goal went
  114 to 97 under its original roots in two accepted steps. Fixed the same day: gate 4 now checks the whole goal
  history (`C:\dev` commit `4a292aece`, new self-test case 7). Proved: with the history check no sequence of steps
  launders a goal (`q_history_consistent`). Still open: made-up roots alone pass, so the roots must be verified
  against the real context.
- **Breeding:** crossover only inherits, and elitism never lets the best fitness fall. Opcode meanings and tongue
  charts are outside the genome.

**What matters to the goals.** `PATENT_COVERAGE.json` now has a `goals` map. It lists the system's nine goals, the
theorems that carry each one and the ones that threaten it, and the gate checks every listed theorem. In short:

- **Hold:**
  - drift costs more;
  - decisions never weaken among ALLOW to DENY;
  - only legal control flow executes, through the edge check;
  - tampering shows through bijective layers;
  - the agent cannot rewrite its goal (after the fix);
  - consensus is safe with `3f+1` quorums;
  - enforcement is stable in discrete form;
  - the geometry stays in the ball with Möbius addition.
- **Open gap:** "a rejection reveals nothing". The bytes hide the reason, but unkeyed noise and short-circuit timing
  give it away.
- **Weak spots to state in the claims:** REROUTE can replace a DENY; the memory order is unstated; and curve
  deviation alone cannot see reordered transitions.

**Next cases.** Not yet covered:

- the Spiralverse Protocol Master Patent Document v2.2 (January 2025, before the rename);
- the 21-claim drift draft;
- the 29/32-claim V5;
- the attorney-review specification;
- the 47-claim CIP inventory.

## Side-channel approval (Issac's design, same day)

Issac: "give approved then but approve down a side channel and keep it as a confirmed deny if they enter it, like
sending something around the side of the ball to the other side without entering it."

It is built as an alternative to fail-to-noise, which stays the primary mechanism (`src/governance/side_channel.py`,
`tests/test_side_channel.py`, 10 tests, black and flake8 clean):

- **The same answer for every ALLOW and DENY.** Both get an `APPROVED` receipt whose handle is `HMAC(secret, fresh
  nonce)`, made before the branch. The handle cannot be recomputed and never repeats; across 4,000 receipts per path,
  handle digits do not separate the paths.
- **Only the server knows the path.** A side-channel handle executes nothing. Presenting it is a CONFIRMED deny,
  logged with lineage, and works once. Every record names `primary: fail_to_noise, alternatives: [side_channel]` and
  which one fired.
- **In Lean:** a path at one radius keeps one hyperbolic distance from the centre, so a refused path goes around
  the side and never enters (`sc_sphere_never_enters`); the answer does not depend on the path; a side handle never
  executes.

**Sacred Eggs** (Issac pointed to them for what "noise" means): `SacredRituals.fail_to_noise` replaces the egg's
shell with fresh random bytes. That noise is random and cannot be recomputed, unlike the gate's. But the shell is also
the commitment `SHA-256(yolk || context)` that the owner is checked against. Measured: one wrong ring-descent guess by
anyone, and the rightful owner's correct secret fails from then on (`sc_burn_locks_owner`). `EggSideChannel` is the
alternative. A wrong secret gets a decoy receipt and the egg is untouched, so the owner keeps access
(`sc_side_channel_keeps_owner`); presenting the decoy later is a confirmed deny. The primary ritual is unchanged.
Whether the burn should stay as it is, or be rate-limited, is Issac's decision.

## Independent re-check of the whole proof project

`PatentAudit.lean` and the 17 existing `SCBE/*.lean` modules were compiled one by one, in dependency order, against
the local Mathlib build at the pinned revision. A separate file then audited the axioms of every theorem.

Result after the side channel: 22/22 modules compile; 326/326 theorems reported, standard axioms only; gate 81/82 decided, S12-24 open, ten goals carried. Before it: 21/21 modules compile; 320/320 theorems reported, standard axioms only; the gate passes with 79/80 mathematical claims decided across six sets, S12-24 open, and all nine goals carried. Earlier the same day: 19/19 modules compile; 294/294 theorems reported; the coverage gate passes (50/51 mathematical claims decided, S12-24 open, 100 cited theorems all present with standard axioms); with a `sorryAx` planted on one theorem in a copy of the receipt the gate fails on that claim. First pass that day: 18/18 modules, 231/231 theorems reported; none missing; every one depends only on `propext`,
`Classical.choice` and `Quot.sound` (some on fewer); no errors. This is outside the project's own CI, on this
machine, with the pinned toolchain (Lean 4.19.0, Mathlib c44e0c8). It is a second compile, not an independent
kernel replay. `PatentAudit.lean` was compiled before its docstrings got the scope notes above. Those edits
touch comments only, and the edited file was compiled again afterwards (23/23 proved).
