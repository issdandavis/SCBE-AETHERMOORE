import SCBE.Geometry
import SCBE.Mobius
import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv

/-!
# Layer 6: breathing, in polar form

A point of the open ball at hyperbolic distance `2 s` from the origin in unit direction `e` is
`tanh s • e`. The kernel's breathing map `T_b(u) = tanh(b · artanh ‖u‖) · u / ‖u‖` sends it to
`tanh (b s) • e`; `breathePolar b s e` is that image. Working in this parameter avoids `artanh`
entirely and keeps every statement exact.

Results: breathing multiplies the distance from the origin by exactly `b` (the 2026-03-19 note,
section 3.8, proved for every `b`, `s` and dimension); it fixes the origin, commutes with the whole
mirror, composes multiplicatively and is undone by `b⁻¹`; for every `b ≠ 1` it is **not** an
isometry; and Python's Layer 12 term `pd = |‖T_b u‖ - ‖u‖|` is strictly positive for every
`b ≠ 1`, so it lowers the bounded safety score for contraction (`b < 1`) as well as expansion.
That last theorem is the formal form of note C in `PATENT_VS_CODE_20261203.md`.
-/

namespace SCBE

noncomputable section

open InnerProductSpace

variable {E : Type*} [NormedAddCommGroup E] [InnerProductSpace ℝ E]

/-- Breathing by `b` applied to the point `tanh s • e`. -/
def breathePolar (b s : ℝ) (e : E) : E := Real.tanh (b * s) • e

/-- Python's Layer 12 phase term for breathing: `|‖T_b u‖ - ‖u‖|` with `u = tanh s • e`. -/
def breathingPhaseDeviation (b s : ℝ) (e : E) : ℝ := |‖breathePolar b s e‖ - ‖Real.tanh s • e‖|

theorem tanh_sq_eq (s : ℝ) : Real.tanh s ^ 2 = Real.sinh s ^ 2 / Real.cosh s ^ 2 := by
  rw [Real.tanh_eq_sinh_div_cosh, div_pow]

theorem tanh_sq_lt_one (s : ℝ) : Real.tanh s ^ 2 < 1 := by
  rw [tanh_sq_eq, div_lt_one (pow_pos (Real.cosh_pos s) 2), Real.cosh_sq]
  linarith

/-- The polar point lies in the open unit ball whenever the direction is a unit vector. -/
theorem norm_polar_lt_one (s : ℝ) {e : E} (he : ‖e‖ = 1) : ‖Real.tanh s • e‖ < 1 := by
  have h := tanh_sq_lt_one s
  rw [norm_smul, he, mul_one, Real.norm_eq_abs]
  nlinarith [abs_nonneg (Real.tanh s), sq_abs (Real.tanh s)]

omit [InnerProductSpace ℝ E] in
theorem ballArgument_origin (x : E) : ballArgument x 0 = 1 + 2 * ‖x‖ ^ 2 / (1 - ‖x‖ ^ 2) := by
  simp [ballArgument]

/-- `tanh s • e` sits at hyperbolic distance `2 |s|`: its distance argument is `cosh (2 s)`. -/
theorem ballArgument_polar_origin (s : ℝ) {e : E} (he : ‖e‖ = 1) :
    ballArgument (Real.tanh s • e) 0 = Real.cosh (2 * s) := by
  have hn : ‖Real.tanh s • e‖ ^ 2 = Real.sinh s ^ 2 / Real.cosh s ^ 2 := by
    rw [norm_smul, he, mul_one, Real.norm_eq_abs, sq_abs, tanh_sq_eq]
  have hc : Real.cosh s ^ 2 = Real.sinh s ^ 2 + 1 := Real.cosh_sq s
  have hS : Real.sinh s ^ 2 + 1 ≠ 0 := by positivity
  rw [ballArgument_origin, hn, Real.cosh_two_mul, hc]
  field_simp
  ring

/-- **Breathing scales distance from the origin by exactly `b`.** -/
theorem breathing_scales_distance (b s : ℝ) {e : E} (he : ‖e‖ = 1) :
    ballArgument (breathePolar b s e) 0 = Real.cosh (b * (2 * s)) := by
  rw [breathePolar, ballArgument_polar_origin _ he]
  congr 1
  ring

theorem breathePolar_origin (b : ℝ) (e : E) : breathePolar b 0 e = 0 := by
  simp [breathePolar]

theorem breathePolar_one (s : ℝ) (e : E) : breathePolar 1 s e = Real.tanh s • e := by
  simp [breathePolar]

/-- Breathing commutes with the whole mirror: `T_b(-u) = -T_b(u)`. -/
theorem breathePolar_neg (b s : ℝ) (e : E) : breathePolar b s (-e) = -breathePolar b s e := by
  simp [breathePolar, smul_neg]

/-- Breathing factors compose by multiplication: `T_b ∘ T_c = T_(b c)`. -/
theorem breathePolar_comp (b c s : ℝ) (e : E) : breathePolar b (c * s) e = breathePolar (b * c) s e := by
  rw [breathePolar, breathePolar, mul_assoc]

/-- Breathing by `b⁻¹` undoes breathing by `b`. -/
theorem breathePolar_inverse {b : ℝ} (hb : b ≠ 0) (s : ℝ) (e : E) :
    breathePolar b⁻¹ (b * s) e = Real.tanh s • e := by
  rw [breathePolar, ← mul_assoc, inv_mul_cancel₀ hb, one_mul]

/-- **Breathing is not an isometry** for any `b ≠ 1`: the distance from the image of the origin
to the image of a nonzero point changes. -/
theorem breathing_not_isometry {b s : ℝ} (hb0 : 0 < b) (hb : b ≠ 1) (hs : 0 < s) {e : E}
    (he : ‖e‖ = 1) :
    ballArgument (breathePolar b s e) (breathePolar b 0 e) ≠ ballArgument (Real.tanh s • e) 0 := by
  rw [breathePolar_origin, breathing_scales_distance b s he, ballArgument_polar_origin s he]
  have h1 : 0 < b * (2 * s) := by positivity
  have h2 : 0 < 2 * s := by positivity
  rcases lt_or_gt_of_ne hb with h | h
  · apply ne_of_lt
    rw [Real.cosh_lt_cosh, abs_of_pos h1, abs_of_pos h2]
    nlinarith
  · apply ne_of_gt
    rw [Real.cosh_lt_cosh, abs_of_pos h1, abs_of_pos h2]
    nlinarith

/-- The phase term `pd = |‖T_b u‖ - ‖u‖|` is strictly positive for every `b ≠ 1`. -/
theorem breathingPhaseDeviation_pos {b s : ℝ} (hb0 : 0 < b) (hb : b ≠ 1) (hs : 0 < s) {e : E}
    (he : ‖e‖ = 1) : 0 < breathingPhaseDeviation b s e := by
  unfold breathingPhaseDeviation
  refine abs_pos.2 (fun h => breathing_not_isometry hb0 hb hs he ?_)
  rw [breathePolar_origin, ballArgument_origin, ballArgument_origin, sub_eq_zero.1 h]

theorem safetyScore_strict_phase {d p₁ p₂ : ℝ} (hd : 0 ≤ d) (hp : 0 ≤ p₁) (hpp : p₁ < p₂) :
    safetyScore d p₂ < safetyScore d p₁ := by
  unfold safetyScore
  apply (div_lt_div_iff₀ (score_denominator_positive hd (hp.trans hpp.le))
    (score_denominator_positive hd hp)).2
  nlinarith

/-- **Direction-blind breathing penalty.** With Python's Layer 12 phase term, breathing by any
`b ≠ 1` (contraction `b < 1` included) strictly lowers the bounded safety score of a nonzero point
relative to `b = 1` at the same distance. The texts say `b < 1` relaxes; this term does not. -/
theorem breathing_penalty_both_directions {b s d : ℝ} (hb0 : 0 < b) (hb : b ≠ 1) (hs : 0 < s)
    (hd : 0 ≤ d) {e : E} (he : ‖e‖ = 1) :
    safetyScore d (breathingPhaseDeviation b s e) < safetyScore d 0 :=
  safetyScore_strict_phase hd le_rfl (breathingPhaseDeviation_pos hb0 hb hs he)

end
end SCBE
