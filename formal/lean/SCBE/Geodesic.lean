import SCBE.Breathing
import Mathlib.Analysis.SpecialFunctions.Log.Basic

/-!
# Dual Lattice geodesics, sign, and the ball projection

Statements behind the "Dual Lattice Cross-Stitch" design note and `src/crypto`:

* `poincare_geodesic(u, v, t) = u ⊕ tanh(t·d/2)·dir` (`src/crypto/hyperbolic_viz.py`) is an exact
  constant-speed geodesic. With `v = u ⊕ (tanh s • e)`, the distance from `u` to the point at `t`
  is `2ts` and from that point to `v` it is `2(1 - t)s`, so the two parts add up to `d(u, v) = 2s`.
  The code's direction `(-u ⊕ v)/‖-u ⊕ v‖` is `e` (`geodesic_direction`).
* Sign: negation is an isometry of the ball, so a negative intent does not move a point toward the
  boundary. `project_to_poincare_with_realm` labels the realm by sign, but the radius is unchanged.
* Projection: `src/crypto/dual_lattice_integration.py` used to rescale every vector of norm `≥ 1` to
  norm `0.95/(‖v‖ + ε)·‖v‖ ≤ 0.95`. That caps its hyperbolic radius at `ln 39 ≈ 3.664`, the note's "light
  realm boundary", while a vector of norm `0.99` keeps radius `ln 199 ≈ 5.29`. The map is not monotone
  (`clampProject_*`). `tanhProject v = tanh ‖v‖ • (v/‖v‖)` gives radius `2‖v‖` exactly and is strictly
  monotone; since 2026-12-03 the code uses it, with the float64 radius capped at `1 − 10⁻⁹`.

Distances are stated as `ballArgument = cosh (distance)`, which fixes the distance because `cosh` is
injective on `[0, ∞)`.
-/

namespace SCBE

open InnerProductSpace

variable {E : Type*} [NormedAddCommGroup E] [InnerProductSpace ℝ E]

/-- Two points on one ray through the origin, at signed hyperbolic positions `2a` and `2b`, are
`2|a - b|` apart. -/
theorem ballArgument_polar_polar (a b : ℝ) {e : E} (he : ‖e‖ = 1) :
    ballArgument (Real.tanh a • e) (Real.tanh b • e) = Real.cosh (2 * (a - b)) := by
  have hca := Real.cosh_pos a
  have hcb := Real.cosh_pos b
  have hsa := Real.cosh_sq a
  have hsb := Real.cosh_sq b
  have hn : ∀ x : ℝ, ‖Real.tanh x • e‖ ^ 2 = Real.tanh x ^ 2 := fun x => by
    rw [norm_smul, he, mul_one, Real.norm_eq_abs, sq_abs]
  have hd : ‖Real.tanh a • e - Real.tanh b • e‖ ^ 2 = (Real.tanh a - Real.tanh b) ^ 2 := by
    rw [← sub_smul, norm_smul, he, mul_one, Real.norm_eq_abs, sq_abs]
  have h1 : ∀ x : ℝ, 1 - Real.tanh x ^ 2 = (Real.cosh x ^ 2)⁻¹ := fun x => by
    have hc := Real.cosh_pos x
    rw [Real.tanh_eq_sinh_div_cosh, div_pow, Real.cosh_sq x]
    field_simp
  have lhs : ballArgument (Real.tanh a • e) (Real.tanh b • e) =
      1 + 2 * (Real.sinh a * Real.cosh b - Real.sinh b * Real.cosh a) ^ 2 := by
    unfold ballArgument
    rw [hn, hn, hd, h1, h1, Real.tanh_eq_sinh_div_cosh, Real.tanh_eq_sinh_div_cosh,
      div_sub_div _ _ hca.ne' hcb.ne']
    field_simp
    ring
  rw [lhs, Real.cosh_two_mul, Real.cosh_sub, Real.sinh_sub]
  linear_combination (-(Real.cosh b ^ 2 - Real.sinh b ^ 2)) * hsa + (-1 : ℝ) * hsb

/-- The geodesic `t ↦ u ⊕ tanh (t s) • e`, which is `poincare_geodesic(u, v, t)` for
`v = u ⊕ tanh s • e` (there `d(u, v) = 2 s`, so `tanh (t d / 2) = tanh (t s)`). -/
noncomputable def geodesic (u e : E) (s t : ℝ) : E := mobiusAdd u (Real.tanh (t * s) • e)

theorem geodesic_zero (u e : E) (s : ℝ) : geodesic u e s 0 = u := by
  simp [geodesic, mobiusAdd_zero_right]

theorem geodesic_one (u e : E) (s : ℝ) : geodesic u e s 1 = mobiusAdd u (Real.tanh s • e) := by
  simp [geodesic]

/-- The code's direction `-u ⊕ v`, before normalising, is `tanh s • e`. -/
theorem geodesic_direction {u e : E} (hu : ‖u‖ < 1) (he : ‖e‖ = 1) (s : ℝ) :
    mobiusAdd (-u) (geodesic u e s 1) = Real.tanh s • e := by
  rw [geodesic_one]
  exact mobiusAdd_left_cancel hu (norm_polar_lt_one s he)

/-- **Constant speed from the start.** The point at `t` is `2 t s` from `u`. -/
theorem geodesic_from_start {u e : E} (hu : ‖u‖ < 1) (he : ‖e‖ = 1) (s t : ℝ) :
    ballArgument u (geodesic u e s t) = Real.cosh (2 * (t * s)) := by
  have key := ballArgument_mobiusAdd hu (norm_polar_lt_one 0 he) (norm_polar_lt_one (t * s) he)
  rw [ballArgument_polar_polar _ _ he, Real.tanh_zero, zero_smul, mobiusAdd_zero_right] at key
  rw [geodesic, key, ← Real.cosh_neg]
  ring_nf

/-- **Constant speed to the end.** The point at `t` is `2 (1 - t) s` from `v`. -/
theorem geodesic_to_end {u e : E} (hu : ‖u‖ < 1) (he : ‖e‖ = 1) (s t : ℝ) :
    ballArgument (geodesic u e s t) (geodesic u e s 1) = Real.cosh (2 * ((1 - t) * s)) := by
  rw [geodesic, geodesic, ballArgument_mobiusAdd hu (norm_polar_lt_one _ he)
    (norm_polar_lt_one _ he), ballArgument_polar_polar _ _ he, ← Real.cosh_neg]
  ring_nf

/-- The whole segment: `d(u, v) = 2 s`. -/
theorem geodesic_length {u e : E} (hu : ‖u‖ < 1) (he : ‖e‖ = 1) (s : ℝ) :
    ballArgument u (geodesic u e s 1) = Real.cosh (2 * s) := by
  rw [geodesic_from_start hu he, one_mul]

omit [InnerProductSpace ℝ E] in
/-- **Sign carries no radius.** A point and its negation are equally far from the origin. -/
theorem negation_keeps_radius (x : E) : ballArgument (-x) 0 = ballArgument x 0 := by
  simpa using ballArgument_neg x 0

/-- `project_to_poincare_with_realm`: vectors of norm `≥ 1` are rescaled to norm
`0.95 ‖v‖ / (‖v‖ + ε)`. -/
noncomputable def clampProject (ε : ℝ) (v : E) : E :=
  if ‖v‖ < 1 then v else (0.95 / (‖v‖ + ε)) • v

theorem clampProject_norm_le {ε : ℝ} (hε : 0 ≤ ε) {v : E} (hv : 1 ≤ ‖v‖) :
    ‖clampProject ε v‖ ≤ 0.95 := by
  have hpos : 0 < ‖v‖ + ε := by linarith
  rw [clampProject, if_neg (not_lt.2 hv), norm_smul, Real.norm_eq_abs,
    abs_of_pos (div_pos (by norm_num) hpos), div_mul_eq_mul_div, div_le_iff₀ hpos]
  nlinarith

/-- **The clamp caps the radius at `ln 39`:** every vector of norm `≥ 1` lands within
`cosh⁻¹ (761/39) = ln 39 ≈ 3.664` of the origin. -/
theorem clampProject_radius_le {ε : ℝ} (hε : 0 ≤ ε) {v : E} (hv : 1 ≤ ‖v‖) :
    ballArgument (clampProject ε v) 0 ≤ 761 / 39 := by
  have h := clampProject_norm_le hε hv
  have h2 : ‖clampProject ε v‖ ^ 2 ≤ 0.9025 := by nlinarith [norm_nonneg (clampProject ε v)]
  have hpos : 0 < 1 - ‖clampProject ε v‖ ^ 2 := by linarith
  rw [ballArgument_origin]
  have : 2 * ‖clampProject ε v‖ ^ 2 / (1 - ‖clampProject ε v‖ ^ 2) ≤ 722 / 39 := by
    rw [div_le_iff₀ hpos]
    nlinarith
  linarith

/-- `761/39` is `cosh (ln 39)`. -/
theorem cosh_log_39 : Real.cosh (Real.log 39) = 761 / 39 := by
  rw [Real.cosh_eq, Real.exp_neg, Real.exp_log (by norm_num)]
  norm_num

/-- **Not monotone.** A vector of norm `0.99` ends up farther out than one of norm `2` on the same
ray, because the first is kept and the second is clamped. -/
theorem clampProject_not_monotone {ε : ℝ} (hε : 0 ≤ ε) {e : E} (he : ‖e‖ = 1) :
    ballArgument (clampProject ε ((2 : ℝ) • e)) 0 < ballArgument (clampProject ε ((0.99 : ℝ) • e)) 0 := by
  have hn2 : ‖(2 : ℝ) • e‖ = 2 := by rw [norm_smul, he]; norm_num
  have hn : ‖(0.99 : ℝ) • e‖ = 0.99 := by rw [norm_smul, he]; norm_num
  have hin : clampProject ε ((0.99 : ℝ) • e) = (0.99 : ℝ) • e := by
    rw [clampProject, if_pos (by rw [hn]; norm_num)]
  have hcap := clampProject_radius_le hε (by rw [hn2]; norm_num : (1 : ℝ) ≤ ‖(2 : ℝ) • e‖)
  rw [hin, ballArgument_origin ((0.99 : ℝ) • e), hn]
  norm_num at hcap ⊢
  linarith

/-- The monotone projection: send `v` to `tanh ‖v‖` along its own direction. This is what
`project_to_poincare_with_realm` computes since 2026-12-03. -/
noncomputable def tanhProject (v : E) : E := Real.tanh ‖v‖ • (‖v‖⁻¹ • v)

/-- **`tanhProject` puts `v` at hyperbolic radius exactly `2 ‖v‖`.** -/
theorem tanhProject_radius (v : E) : ballArgument (tanhProject v) 0 = Real.cosh (2 * ‖v‖) := by
  by_cases hv : v = 0
  · simp [tanhProject, hv, ballArgument]
  · have he : ‖‖v‖⁻¹ • v‖ = 1 := by
      rw [norm_smul, Real.norm_eq_abs, abs_inv, abs_norm, inv_mul_cancel₀ (norm_ne_zero_iff.2 hv)]
    exact ballArgument_polar_origin _ he

/-- **Strictly monotone:** a larger input norm always means a larger radius. -/
theorem tanhProject_strictMono {v w : E} (h : ‖v‖ < ‖w‖) :
    ballArgument (tanhProject v) 0 < ballArgument (tanhProject w) 0 := by
  rw [tanhProject_radius, tanhProject_radius, Real.cosh_lt_cosh,
    abs_of_nonneg (by positivity), abs_of_nonneg (by positivity)]
  linarith

end SCBE
