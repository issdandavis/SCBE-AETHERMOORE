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
| 8 | Innovation 3: "converges to a stable energy minimum if the request is authentic. Convergence failure ... signals an anomaly" | `converges`: with a strict energy (Hopfield, asynchronous updates, symmetric weights, zero self-weights) every input settles, authentic or forged | A check that never fires | Keep the residual energy (how far the settled state is from the stored trusted patterns) as the signal. Drop convergence failure |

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

## Fidelity review

Pending at the time of the first commit. Its verdicts are added in a follow-up commit.
