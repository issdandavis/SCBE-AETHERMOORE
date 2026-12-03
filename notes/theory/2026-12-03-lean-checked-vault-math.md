# Lean-checked vault math — 2026-12-03

Which claims in the vault notes and two Notion specs hold, which do not, and what replaced them.
Every PROVED line is a theorem in `formal/lean/SCBE/`, run against the pinned Lean 4.19.0 and
Mathlib `c44e0c8`, using only the standard axioms. Receipt:
`formal/lean/evidence/proof-hyperbolic-phi-langues-20261203-r3.json`. MEASURED lines come from
running the repo code or the spec's own formulas and parameters, and give the numbers.

Status words: **PROVED** (Lean, every input), **CORRECTED** (the claim was off and the theorem
gives the right version), **REFUTED** (false as stated), **MEASURED** (numbers from a run).

## math-discoveries-2026-03-24.md

| Discovery | Status | Theorem |
|---|---|---|
| 1. Counter-weight `w(1 − 1/φ)` shifts each tongue down one step | CORRECTED: it shifts down **two** steps, `φ^k (1 − 1/φ) = φ^(k−2)` | `counterweight_two_steps`, `counterweight_not_one_step` |
| 2. Adjacent tongue periods never lock | PROVED: no integer multiples of `T` and `φT` coincide | `adjacent_periods_never_lock` |
| 3. `Λ / φ^k = 3/2 · φ^(2−k)` | PROVED | `lambda_div_weight` |
| 4. Boundary tension `φ^(i+1/2)`, dampening falls outward | PROVED | `tongueTension_*`, `dampening_decreases` |
| 6. "No clean φ relation" in the radii `1/φ, 1/φ², 1/φ³` | REFUTED: the distances are exactly `3 ln φ`, `ln √5`, `ln φ`, and `1/φ ↔ 1/φ²` is `ln(φ³/√5) ≈ 0.639` | `distance_inv_phi*` |

## 2026-03-19 mirror-differential note

| Claim | Status | Theorem |
|---|---|---|
| Möbius translation is an isometry | PROVED in every real inner product space | `ballArgument_mobiusAdd` |
| Breathing by `b` scales distance by `b` | PROVED | `breathing_scales_distance` |
| Whole mirror and edge mirror preserve distance | PROVED | `ballArgument_neg`, `ballArgument_edgeMirror` |
| Mirror commutes with translation | REFUTED for every nonzero translation | `mobiusAdd_not_mirror_equivariant` |

## Notion: Langues Weighting System (LWS) specification

| Claim | Status | Evidence |
|---|---|---|
| Positivity, strict monotonicity, bounded breathing | PROVED | `lwsMetric_pos`, `lwsMetric_strictMono`, `lwsTerm_breathing_band` |
| Unique minimum at `d = 0` "because convex" | PROVED, but it follows from monotonicity; convexity is not needed | `lwsMetric_min_at_ideal` |
| Weights `w_l ≈ φ^(l−1)` | REFUTED: the table's `1, 9/8, 5/4, 4/3, 3/2, 5/3` are just-intonation intervals, all under 2; `φ^5 ≈ 11.09`. The kernel (`packages/kernel/src/languesMetric.ts`) uses `φ^l` | MEASURED |
| Worked example: `L ≈ 13.1`, `L_max ≈ 20.4` | REFUTED: 4 of 6 sine values in the table are wrong; recomputed `L = 12.648`, `L_max = 28.538` | MEASURED |
| Monte Carlo: mean `7.2 ± 2.5`, corr(L, Σd) `0.97` | REFUTED: recomputed `12.22 ± 0.83`, corr `0.877` (10⁴ samples, the spec's parameters) | MEASURED |
| Energy test: time mean of `L` equals `L(t = 0)` | REFUTED: the time mean is `Σ w e^{βd} I₀(β)` = 18.405, `L(t=0)` = 14.439 (−21.5%). Breathing never lowers the mean below the static cost `Σ w e^{βd}` | `lwsTerm_antiphase_ge_static`, MEASURED |
| Lyapunov: `V = L(x,t) − L(μ,t)`, `V̇ = ∇ₓL·ẋ ≤ 0` | REFUTED: `V` depends on `t` directly, so `V̇` has a `∂V/∂t` term. In a 1-D descent run `V` rose in 9,574 of 20,000 steps while `|x − μ|` never rose | `specV_strictMono_phase`, MEASURED |
| Convergence to the ideal | CORRECTED and strengthened: the deviation `d` is the Lyapunov function. A clamped descent step never raises it, and under any breathing it reaches 0 after at most `d₀ e^{β}/c` steps | `descend_le`, `descentRun_reaches_ideal` |
| Flux: `L_f` bounded, `D_f = Σν` fractional | PROVED: `ν_min L ≤ L_f ≤ L`, `L_f` rises with every `ν`, `n ν_min ≤ D_f ≤ n` | `lwsFlux_bounds`, `lwsFlux_mono`, `effDim_bounds` |
| Flux ODE `ν̇ = κ(ν̄ − ν) + σ sin Ωt` | PROVED closed form `ν̄ + σ/(κ²+Ω²)(κ sin Ωt − Ω cos Ωt) + C e^{−κt}`; steady swing at most `σ/√(κ²+Ω²)` | `fluxPath_solves`, `fluxPath_swing` |
| Simulation: final `L ≈ 8.5`, `D_f ≈ 4.2` | REFUTED at the stated run length: recomputed `L = 14.656`, `D_f = 4.675` after 10 s. `4.2 = 6·ν̄` is the long-run mean, and the `e^{−κt}` transient has not decayed by `t = 10` with `κ = 0.1`. The clip was active in 128 of the 1,000 steps (dimension 1 during the transient) | MEASURED |

With the kernel's default flux (`ν̄ = 0.8`, `σ = 0.05`, `κ = 0.1`, `Ω = 0.5(i+1)`) the steady swing is
at most `0.05/√0.26 ≈ 0.098`. Each dimension's `ν` breathes inside about `[0.70, 0.90]`. It never
reaches "Demi", and the clip at 0 or 1 is never active in the steady state.

## Notion: Dual Lattice Cross-Stitch (hyperbolic multi-agent coordination)

| Claim | Status | Evidence |
|---|---|---|
| Möbius geodesic `γ(t) = u ⊕ tanh(t d/2)·dir` is exact | PROVED: endpoints `u`, `v`; distance `t d` from `u` and `(1−t) d` to `v`. The code matches to 1.1e-6 (the `eps` in its denominators) | `geodesic_from_start`, `geodesic_to_end`, `geodesic_direction`, MEASURED |
| Negative intent pushes a point to the boundary | REFUTED: negation is an isometry. Across 2,000 random contexts, flipping the intent sign changed the radius by exactly 0. The realm is a label, not a position | `negation_keeps_radius`, MEASURED |
| Shadow points sit at "infinite" hyperbolic distance; `d = 3.664` light-realm boundary | REFUTED: `project_to_poincare_with_realm` rescales every vector of norm `≥ 1` to norm ≤ 0.95, radius `ln 39 = 3.6636`. A norm-1000 vector sits at 3.66. A norm-0.9999 vector keeps radius 9.90. The projection is not monotone | `clampProject_radius_le`, `clampProject_not_monotone`, MEASURED |
| Fix for the projection | `tanhProject v = tanh‖v‖ · v/‖v‖` puts `v` at radius exactly `2‖v‖` and is strictly monotone. It is not wired in: this is the proposal | `tanhProject_radius`, `tanhProject_strictMono` |
| Bidirectional A* "2–5× faster", "≤ 1.02× optimal (voxel quantization)" | REFUTED: the stop rule `min f_F + min f_B ≥ μ` stopped early. On 299 random pairs it returned a longer path than A* in 142 cases, worst ratio 1.173. The cause was the stop rule, not quantization. With the standard rule `max(min f_F, min f_B) ≥ μ` it is optimal in 299/299, but expands about 1.7× more nodes than A* (median) | MEASURED; fixed in `src/crypto/hyperpath_finder.py`, test `tests/crypto/test_hyperpath_finder.py` |
| Combined metric `d_H + phase angle` is a metric | Holds: a sum of metrics on a product space is a metric. Not formalized here (Mathlib has no Poincaré-ball triangle inequality at this pin) | — |

## What this is not

These are statements about the formulas as written. They are not a security claim. Coverage of
any patent claim is an attorney's call. The Langues descent result concerns the Layer 3 metric
only. It is not the enforcement-state stability of innovation 4, which stays a sketch.
