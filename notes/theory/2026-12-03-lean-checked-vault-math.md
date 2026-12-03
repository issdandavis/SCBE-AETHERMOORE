# Lean-checked vault math — 2026-12-03

Which claims in the vault notes and eight Notion pages hold, which do not, and what replaced them.
Every PROVED line is a theorem in `formal/lean/SCBE/`, run against the pinned Lean 4.19.0 and
Mathlib `c44e0c8`, using only the standard axioms. Receipt:
`formal/lean/evidence/proof-hyperbolic-phi-langues-core-planet-audit-20261203-r6.json` (208 theorems). MEASURED lines come from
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
| Fix for the projection | FIXED: `project_to_poincare_with_realm` now computes `tanhProject v = tanh‖v‖ · v/‖v‖` (radius exactly `2‖v‖`, strictly monotone), with the float64 radius capped at `1 − 10⁻⁹`. On the old code the new tests fail: norms 0.9999 → 2.0 → 1000 gave radii 0.9999, 0.95, 0.95, and `v` of norm 0.742 sat at hyperbolic radius 1.908 instead of 1.483 | `tanhProject_radius`, `tanhProject_strictMono`; `tests/crypto/test_dual_lattice_integration.py` |
| Bidirectional A* "2–5× faster", "≤ 1.02× optimal (voxel quantization)" | REFUTED: the stop rule `min f_F + min f_B ≥ μ` stopped early. On 299 random pairs it returned a longer path than A* in 142 cases, worst ratio 1.173. The cause was the stop rule, not quantization. With the standard rule `max(min f_F, min f_B) ≥ μ` it is optimal in 299/299, but expands about 1.7× more nodes than A* (median) | MEASURED; fixed in `src/crypto/hyperpath_finder.py`, test `tests/crypto/test_hyperpath_finder.py` |
| Combined metric `d_H + phase angle` is a metric | Holds: a sum of metrics on a product space is a metric. Not formalized here (Mathlib has no Poincaré-ball triangle inequality at this pin) | — |

## Notion: SCBE Mathematical Reference — Complete Formula Sheet

| Claim | Status | Evidence |
|---|---|---|
| `H(d, 1.5) = 1.5^(d²)` table for `d = 0…6` | Holds (all seven values) | MEASURED |
| `d_level = min(6, ⌊d⌋)` with components in `[0, 1]`, `H` up to 2,184,164 | REFUTED: `d ≤ √(81/8) = 3.182`, so `d_level ≤ 3` and `H ≤ 1.5⁹ = 38.44`. Rows `d = 4, 5, 6` are unreachable. Uniform random contexts: 25% level 0, 73% level 1, 1.9% level 2, 0 at level 3 or more (200,000 pairs) | `dLevel_of_contexts`, `harmonic_at_level_three`, MEASURED |
| Lyapunov exponent at `r = 3.99` ≈ 0.69 | CORRECTED: 0.6405 (0.6931 = ln 2 is the `r = 4` value). `[3.97, 3.99]` holds periodic windows: 4 of 2,001 grid points have `λ < 0` (near `r = 3.9778` and `3.9814`, minimum −0.243) | MEASURED |
| Raw chaos stream entropy ~7.95 bits/byte | Raw logistic bytes at `r = 3.99` measure 7.77 bits/byte (the invariant density is not uniform). The sheet's figure may refer to the cipher output; not reproduced | MEASURED |
| Swarm exclusion at `τ₁₂ ≈ 0.282` | CORRECTED: `0.9¹² = 0.2824` is the first round below 0.3, but the rule needs 10 consecutive rounds below, so exclusion happens at round 21 | `exclusion_not_before_21`, `excluded_at_21`, MEASURED |
| Dwell examples 208 ms and 1144 ms | 208.3 holds; the second is 1152.3 ms (`200 · 1.5^0.9 · 4`) | MEASURED |
| Hopfield gate `E < μ − 3σ` allows ~99.87% of valid patterns | REFUTED: the rule admits at most 1/9 of the valid patterns for any distribution, and 0.135% if energies are Gaussian. A Hopfield net with 6 stored patterns, `n = 128`, 5% bit noise admitted 0.000% of 20,000 valid patterns; `E < μ + 3σ` admitted 99.745%. The inequality is backwards. No code in the repo implements this rule | `lower_tail_fraction`, `three_sigma_gate_admits_at_most_one_ninth`, MEASURED |
| Gate weights sum to 1; HAL scale `1/H(6) = 4.58e-7` | Hold | MEASURED |
| `1024 × H(3) = 39,362`; `768 × H(3) ≈ 29,522` | Off by rounding (39,366 and 29,524.5). ML-KEM has no parameter that scales by `H`; its sizes are fixed by FIPS 203 | MEASURED |

## Notion: Theorem 1 (polar decomposition) and Theorem 3 (Poincaré containment)

| Claim | Status | Evidence |
|---|---|---|
| Unique `A > 0`, `θ ∈ (−π, π]` with `z = A e^{iθ}` | PROVED | `polar_unique` |
| Proof step: `(ρ, φ) ↦ ρ e^{iφ}` injective on `[0, ∞) × (−π, π]` | REFUTED at `ρ = 0`; injective on `(0, ∞) × (−π, π]` | `polar_not_injective_at_zero` |
| `np.angle` returns `θ ∈ (−π, π]` (the page's test) | REFUTED in float64: a signed zero gives `np.angle(-1-0j) = −π`, outside the interval. `np.conj(-1+0j)` produces it | MEASURED |
| Six-tongue phase sectors `[0, π/3) … [5π/3, 2π)` | The sectors need `θ mod 2π`. Raw `np.angle` reaches UM and DR never and CA only on the negative reals: 100,000 random `z` put 0 in CA/UM/DR and 49.9% in no sector. Code compares against fixed tongue phases, not these sectors | `arg_lt_UM_sector`, `arg_in_CA_sector_iff`, MEASURED |
| `phase_deviation` returns `[0, 1]` | FIXED latent bug: phases more than `2π` apart returned a negative value (−0.5667 for `(−0.9π, 5π/3)`). No current caller passed such a pair; both `src/crypto/geo_seal.py` and `src/geoseal.py` now reduce mod `2π` first | `tests/crypto/test_phase_deviation_wrap.py` |
| `‖Ψ_α(x)‖ < 1` for all `x` | PROVED over the reals. In float64 `tanh(r) = 1.0` from `r ≈ 19`, and the page's own test vector `[100, 200, 300]` trips its "Theorem 3 violation!" assert. Its `stable_tanh` also returns 1.0. All six repo `poincare_embed` variants clamp and stay inside (norms 0.99 to 0.9999999999) | `tanhProject_norm_lt_one`, `psi_radius`, MEASURED |
| `d_H ∝ 1/(1 − ‖u‖)` near the boundary | REFUTED: `d_H(0, u) ≤ ln (2/(1 − ‖u‖))`, logarithmic. At `‖u‖ = 0.9999`, `d_H = 9.90` against `1/(1 − ‖u‖) = 10,000`. In float64 the largest radius below 1 caps `d_H(0, u)` at 37.43 | `ballArgument_origin_le`, `dist_origin_exp_le`, MEASURED |

## Notion: Theorem 2 (realification) and Theorem 4 (harmonic wall)

MEASURED numbers come from `scripts/notion_security_chapter_check.py`. Its output is saved as
`notes/theory/2026-12-03-notion-security-chapter-check.txt`. Seeded results repeat exactly. Timings
are given as the range of two runs on this laptop; the saved run overlapped a Lean build, so it is the slower one.

| Claim | Status | Evidence |
|---|---|---|
| `‖Φ₁(c)‖ = ‖c‖` and `Φ₁` is ℝ-linear | PROVED. 1,000 random vectors: largest error 3.3e-16 | `realify_norm_sq`, `realify_real_linear`, MEASURED |
| "Zero additional allocation (just pointer arithmetic)", 200 ns at `D = 64` | REFUTED: `np.concatenate` returns a new array that shares no memory with the input (1,440 bytes peak at `D = 64`). Measured 1.9–3.3 µs at `D = 64` and 2.4–3.2 µs at `D = 256` | MEASURED |
| `H(d, R) = R^(d²)` is strictly increasing for `R > 1` | PROVED on `d ≥ 0` | `harmonic_strictMonoOn` |
| Table with `R = 2`, `d = 0.5 … 5` | Holds, except that `d = 0.5` gives 0.84×, not 0.9× | MEASURED |
| "d = 3 → R⁹, 9× exponent vs exponential" (and 16× at `d = 4`) | CORRECTED: `R^(d²) = (R^d)^d`, so the exponent is 3× at `d = 3` and 4× at `d = 4` | `harmonic_eq_pow_pow` |
| Defender `H(0.2, φ) ≈ 1.07×` | CORRECTED: 1.0194 | MEASURED |
| Attacker `H(3, φ) ≈ 45,000×` | CORRECTED: `φ⁹ = 34φ + 21 ≈ 76.01` | `harmonic_three_gold` |
| Tier multipliers at `d = 1` with `R = φ`: 2.6×, 17.6×, 518,400× | CORRECTED: the page's own formulas give `φ = 1.618`, `φ³ = 4.236` and `φ⁶ = 8φ + 5 ≈ 17.94`. 518,400 would need `R ≈ 8.96`. The repo already marks 518,400 as a weight product (`docs/REPO_REPORT.md`) | `six_tongue_tier_gold`, MEASURED |
| "d² arises naturally from Area(d) ∝ d² (2D hyperbolic disk)" | REFUTED: the area of a hyperbolic disk is `2π(cosh d − 1)`. That is about `πd²` only for small `d`: the ratio is 2.0 at `d = 3` and 220 at `d = 10` | MEASURED |
| "Gradient explodes … cannot converge from d > 2" | REFUTED: gradient descent with backtracking on `H` itself, started at `d_H = 5` in `𝔹¹²` with `R = φ`, reached `d_H < 0.001` in 50 of 50 runs (median 8 steps, worst 197) | MEASURED |
| Large-`d` branch `exp(d² ln R)` avoids overflow | It overflows at the same `d` as `R ** (d²)`: `d = 38.4` for `φ`, 32 for 2, 27.8 for 2.5 and 17.6 for 10. With `R = φ` it never overflows on float64 inputs, because `d_H` cannot exceed 37.43 there | MEASURED |

## Notion: Chapter 4 — Formal Security Proofs

These rows check the chapter's arithmetic and reductions. ML-DSA and ML-KEM are taken as given, as
the chapter itself does; nothing here weakens or replaces them.

| Claim | Status | Evidence |
|---|---|---|
| `H(d*, R) = R^{(d*)²} ≈ 3.16` at `d* = 0.5`, `R = 10` | CORRECTED: `10^0.25 = 1.778`; 3.16 is `10^0.5 = R^{d*}` | `ch4_quarter_lt_half` |
| Total cost `10⁴ × 3.16 × 2¹²⁸ ≈ 10⁴²` | CORRECTED: `1.08 × 10⁴³` | MEASURED |
| "At 1 operation per Planck time: success probability ≈ 10⁻¹⁸" | REFUTED by the chapter's own numbers: the universe's age is `8.07 × 10⁶⁰` Planck times, about `7.5 × 10¹⁷` times the `1.08 × 10⁴³` operations it says are needed. By that arithmetic the attacker finishes, so the 10⁻¹⁸ is upside down | MEASURED |
| "Hyperbolic sphere at `d* = 0.5`, `n = 12`: ≈ 10⁴ points" | The continuous surface area is `ω₁₁ sinh¹¹(0.5) = 0.0123`. The chapter does not give the discretization behind 10⁴, so that figure cannot be checked | MEASURED |
| `R^{(d*)²}` at `d* = 0.9`, `R = 10`: ≈ 631 (§4.5.2, §4.8, §4.10), Grover ≈ 25 | CORRECTED: `10^0.81 = 6.457`, which is also the repo's golden vector (`tests/golden_vectors/pipeline14_golden.json`). Grover's square root of it is 2.54. The "asymmetry ≥ 631:1" in the summary is 6.46:1 | `ch4_H_09_10_lt_ten`, MEASURED |
| Theorem 4.4.1: geometric security "reduces to hyperbolic discrete log" | REFUTED: the problem has a closed form. `u = μ ⊕ tanh(d*/2)·e` sits at exactly `d*` from any centre `μ`. Over 10,000 random `μ ∈ 𝔹¹²` and `d* ∈ [0.01, 8]` the largest relative error was 1.8e-12, at 9–14 µs per point. The chapter's own step 3 computes `t = d_H(μ, u)/‖V‖` directly | `point_at_distance`, MEASURED |
| Theorem 4.4.2: "collision in `d_H`" has probability `< 2⁻²⁵⁶` | REFUTED: every offset of the same norm gives the same distance, a whole sphere of collisions. 10,000 random pairs agreed to 4.3e-13 | `distance_collision`, MEASURED |
| Theorem 4.3.3 / §4.8: `K = 3` centres, `κ = ⌈2K/3⌉ = 2`, "Byzantine tolerance (< 1/3)" | REFUTED for `K = 3`: two quorums `{A, B}` and `{B, C}` share only `B`, so one faulty centre can sign two conflicting approvals. Enumerating all quorums, `⌈2K/3⌉` tolerates 0 faulty centres at `K = 3`, 1 at `K = 4, 5, 6` and 2 at `K = 7` | `three_centres_overlap_one`, `quorum_overlap`, MEASURED |
| ML-DSA-65 "128-bit post-quantum security", ML-KEM-768 "192-bit" | CORRECTED: liboqs 0.15.0 reports NIST level 3 for both (FIPS 204 / FIPS 203 category 3) | MEASURED |
| §4.6 liveness: signature verify ≈ 10 µs, ≈ 100,000 authorizations/s/core | Not reproduced on this laptop's liboqs 0.15.0 build: ML-DSA-65 verify median 762–998 µs (sign 2.6–2.9 ms), about 1,000–1,300 verifies/s/core. Other builds and CPUs will differ | MEASURED |

## What this is not

## New: planet key (drift-checked ML-KEM key from a context vector)

`src/crypto/planet_key.py` combines an ML-KEM-768 shared secret with a context vector to make a
key (HKDF-Extract), then splits it into subkeys (HKDF-Expand, RFC 5869). It also decodes the
vector back from the key's coordinates. The vector is written in planet coordinates:

- octave: the float64 power-of-two range |v| falls in, the outer region;
- radius steps, split as shell, depth;
- direction, in cells that shrink as the shell grows.

Each coordinate is snapped with a code-offset helper: enrollment records where the true value sits
inside its grid cell. The helper is public and signed with ML-DSA-65. Lean:
`snap_tolerates_drift` (drift below half a step snaps back), `snap_detects_step` (a full step does
not), `planet_split`, `planet_split_unique`, `shell_mono`.

Sweep `scripts/planet_key_drift_sweep.py`, receipt `2026-12-03-planet-key-drift-sweep.json`:
2,000 vectors, |v| log-uniform in [0.05, 5], real liboqs ML-KEM-768 and ML-DSA-65. All 2,000
shared secrets were equal, all 2,000 helpers verified, and all 2,000 tampered helpers were rejected.
Each cell is the fraction of vectors whose key matched after the drift.

| Binding | 1 ulp | 1e-12 | 1e-9 | 1e-8 | 3e-8 | 1e-7 | 1e-6 | 1e-5 |
|---|---|---|---|---|---|---|---|---|
| raw float64 bytes of the ball point | 0.0005 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| ball point snapped to the grid, no helper | 1 | 1 | 0.9955 | 0.975 | 0.933 | 0.7855 | 0.1025 | 0 |
| planet coordinates with helper | 1 | 1 | 1 | 1 | 1 | 1 | 0.0145 | 0 |

The grid step is `2⁻²⁰ ≈ 9.5e-7`, so drift of 1e-6 is a real change of context and the planet
key rejects it.

Past the float64 ball edge, 11 vectors in one direction with |v| from 11 to 1e300 gave:

- planet coordinates: 11 distinct keys (octaves 3 to 997);
- the grid-snapped ball point: 2 distinct keys, because they collapse;
- raw bytes: 10, distinct only through rounding noise, and that binding fails every drift test.

A 1-ulp drift kept the planet key in 200 of 200 cases at each scale 1e3, 1e6, 1e9, 1e12, 1e15,
1e100 and 1e300.

Two earlier versions fell short; the receipt is from the third:

- The first used fixed-size direction cells. It lost to the plain grid at 1e-7 drift (0.724 against
  0.7855): a drift of a short vector is a larger drift of its direction.
- The second used a fixed radial step. It failed every 1-ulp drift at |v| = 1e12: one float64 ulp
  there (1.2e-4) is wider than the grid step. The octave layer fixed this.

Secrecy comes from ML-KEM. The helper reveals each coordinate's position inside its cell, not the
cell.

These are statements about the formulas as written. They are not a security claim. Coverage of
any patent claim is an attorney's call. The Langues descent result concerns the Layer 3 metric
only. It is not the enforcement-state stability of innovation 4, which stays a sketch.
