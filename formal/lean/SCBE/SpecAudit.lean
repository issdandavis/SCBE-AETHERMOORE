import SCBE.Breathing
import Mathlib.Data.Real.GoldenRatio
import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Tactic.LinearCombination
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Ring

/-!
# Notion Core Theorems 2 and 4, and "Chapter 4: Formal Security Proofs"

* Theorem 2 (realification) holds: `realify_norm_sq`, `realify_real_linear`.
* Theorem 4's monotonicity holds (`harmonic_strictMonoOn`), but several of its numbers do not:
  the super-exponential exponent is `d` times the exponential one (`harmonic_eq_pow_pow`), so `d = 3`
  gives 3×, not 9×; `H(3, φ) = φ⁹ = 34φ + 21 ≈ 76` (`harmonic_three_gold`), not ≈ 45,000; and six
  tongues at `d = 1` give `φ⁶ = 8φ + 5 ≈ 18` (`six_tongue_tier_gold`), not 518,400.
* Chapter 4: `R^(d²)` at `d = 1/2`, `R = 10` is `10^(1/4) < 10^(1/2)` (`ch4_quarter_lt_half`), and
  `H(0.9, 10) < 10` (`ch4_H_09_10_lt_ten`), not 631. Two quorums of size `⌈2K/3⌉` out of `K = 3` can
  share one centre (`three_centres_overlap_one`), so `K = 3` tolerates no Byzantine centre. A point
  at any prescribed hyperbolic distance from any centre has a closed form (`point_at_distance`), and
  every offset of the same norm gives the same distance (`distance_collision`), so neither "hyperbolic
  discrete logarithm" nor "collision in `d_H`" is a hard problem.
-/

namespace SCBE.SpecAudit

noncomputable section

open InnerProductSpace Real

variable {E : Type*} [NormedAddCommGroup E] [InnerProductSpace ℝ E]

/-! ## Theorem 2: realification -/

/-- **Theorem 2 holds:** splitting into real and imaginary parts keeps the squared norm. -/
theorem realify_norm_sq {D : ℕ} (c : Fin D → ℂ) :
    ∑ j, (c j).re ^ 2 + ∑ j, (c j).im ^ 2 = ∑ j, Complex.normSq (c j) := by
  rw [← Finset.sum_add_distrib]
  refine Finset.sum_congr rfl fun j _ => ?_
  rw [Complex.normSq_apply]
  ring

/-- Realification is real-linear in each coordinate. -/
theorem realify_real_linear (a b : ℝ) (z w : ℂ) :
    ((a : ℂ) * z + (b : ℂ) * w).re = a * z.re + b * w.re ∧
      ((a : ℂ) * z + (b : ℂ) * w).im = a * z.im + b * w.im := by
  constructor <;> simp

/-! ## Theorem 4: the harmonic wall -/

/-- **Theorem 4's monotonicity holds:** for `R > 1`, `H(d) = R^(d²)` is strictly increasing on `d ≥ 0`. -/
theorem harmonic_strictMonoOn {R : ℝ} (hR : 1 < R) :
    StrictMonoOn (fun d : ℝ => R ^ (d ^ 2)) (Set.Ici 0) := by
  intro d hd e he hde
  simp only [Set.mem_Ici] at hd he
  exact Real.rpow_lt_rpow_of_exponent_lt hR (by nlinarith)

/-- `R^(d²) = (R^d)^d`: the exponent is `d` times the exponential one (3× at `d = 3`, not 9×). -/
theorem harmonic_eq_pow_pow {R : ℝ} (hR : 0 ≤ R) (d : ℝ) : R ^ (d ^ 2) = (R ^ d) ^ d := by
  rw [← Real.rpow_mul hR, sq]

theorem gold_pow_six : goldenRatio ^ 6 = 8 * goldenRatio + 5 := by
  linear_combination (goldenRatio ^ 4 + goldenRatio ^ 3 + 2 * goldenRatio ^ 2 + 3 * goldenRatio + 5) * gold_sq

theorem gold_pow_nine : goldenRatio ^ 9 = 34 * goldenRatio + 21 := by
  linear_combination (goldenRatio ^ 7 + goldenRatio ^ 6 + 2 * goldenRatio ^ 5 + 3 * goldenRatio ^ 4 +
    5 * goldenRatio ^ 3 + 8 * goldenRatio ^ 2 + 13 * goldenRatio + 21) * gold_sq

/-- **`H(3, φ) = φ⁹ = 34φ + 21 < 89`** (≈ 76.01), not ≈ 45,000. -/
theorem harmonic_three_gold :
    goldenRatio ^ ((3 : ℝ) ^ 2) = 34 * goldenRatio + 21 ∧ goldenRatio ^ ((3 : ℝ) ^ 2) < 89 := by
  have h9 : goldenRatio ^ ((3 : ℝ) ^ 2) = goldenRatio ^ 9 := by
    rw [show ((3 : ℝ) ^ 2) = ((9 : ℕ) : ℝ) by norm_num, Real.rpow_natCast]
  rw [h9, gold_pow_nine]
  exact ⟨rfl, by linarith [gold_lt_two]⟩

/-- **All six tongues at `d = 1`: `(φ^(d²))⁶ = φ⁶ = 8φ + 5 < 21`** (≈ 17.94), not 518,400. -/
theorem six_tongue_tier_gold :
    (goldenRatio ^ ((1 : ℝ) ^ 2)) ^ 6 = 8 * goldenRatio + 5 ∧ (goldenRatio ^ ((1 : ℝ) ^ 2)) ^ 6 < 21 := by
  rw [one_pow, Real.rpow_one, gold_pow_six]
  exact ⟨rfl, by linarith [gold_lt_two]⟩

/-! ## Chapter 4: Formal Security Proofs -/

/-- **`R^(d²)` at `d = 1/2`, `R = 10` is `10^(1/4)`, below `10^(1/2) ≈ 3.16`**, the chapter's value. -/
theorem ch4_quarter_lt_half : (10 : ℝ) ^ ((1 / 2 : ℝ) ^ 2) < (10 : ℝ) ^ (1 / 2 : ℝ) :=
  Real.rpow_lt_rpow_of_exponent_lt (by norm_num) (by norm_num)

/-- **`H(0.9, 10) = 10^0.81 < 10`** (≈ 6.457, the repo's golden vector), not ≈ 631. -/
theorem ch4_H_09_10_lt_ten : (10 : ℝ) ^ ((9 / 10 : ℝ) ^ 2) < 10 := by
  calc (10 : ℝ) ^ ((9 / 10 : ℝ) ^ 2) < (10 : ℝ) ^ (1 : ℝ) :=
        Real.rpow_lt_rpow_of_exponent_lt (by norm_num) (by norm_num)
    _ = 10 := Real.rpow_one 10

/-- Two quorums inside `K` centres share at least `|A| + |B| − K` of them. -/
theorem quorum_overlap {α : Type*} [DecidableEq α] (U A B : Finset α) (hA : A ⊆ U) (hB : B ⊆ U) :
    A.card + B.card ≤ U.card + (A ∩ B).card := by
  have h := Finset.card_union_add_card_inter A B
  have hU : (A ∪ B).card ≤ U.card := Finset.card_le_card (Finset.union_subset hA hB)
  omega

/-- **With `K = 3` centres and `κ = ⌈2K/3⌉ = 2`, two quorums can share a single centre**, which can then
sign two conflicting approvals: `K = 3` tolerates no Byzantine centre. -/
theorem three_centres_overlap_one :
    ∃ A B : Finset (Fin 3), A.card = 2 ∧ B.card = 2 ∧ (A ∩ B).card = 1 :=
  ⟨{0, 1}, {1, 2}, by decide, by decide, by decide⟩

omit [InnerProductSpace ℝ E] in
theorem ballArgument_comm (u v : E) : ballArgument u v = ballArgument v u := by
  simp only [ballArgument, norm_sub_rev u v]
  ring

/-- Möbius-translating by `μ` moves `0` to `μ` and keeps the distance argument. -/
theorem ballArgument_center {μ x : E} (hμ : ‖μ‖ < 1) (hx : ‖x‖ < 1) :
    ballArgument μ (mobiusAdd μ x) = ballArgument 0 x := by
  have h := ballArgument_mobiusAdd hμ (by simp : ‖(0 : E)‖ < 1) hx
  rwa [mobiusAdd_zero_right] at h

/-- **A point at any prescribed distance from any centre has a closed form:** `μ ⊕ tanh s · e` sits
at hyperbolic distance `2|s|` from `μ`. -/
theorem point_at_distance {μ e : E} (hμ : ‖μ‖ < 1) (he : ‖e‖ = 1) (s : ℝ) :
    ballArgument μ (mobiusAdd μ (Real.tanh s • e)) = Real.cosh (2 * s) := by
  have hx : ‖Real.tanh s • e‖ < 1 := by
    rw [norm_smul, he, mul_one, Real.norm_eq_abs]
    exact (sq_lt_one_iff_abs_lt_one _).1 (tanh_sq_lt_one s)
  rw [ballArgument_center hμ hx, ballArgument_comm, ballArgument_polar_origin s he]

/-- **Distances from a centre collide for every pair of offsets with equal norm.** -/
theorem distance_collision {μ x y : E} (hμ : ‖μ‖ < 1) (hx : ‖x‖ < 1) (hy : ‖y‖ < 1)
    (hxy : ‖x‖ = ‖y‖) : ballArgument μ (mobiusAdd μ x) = ballArgument μ (mobiusAdd μ y) := by
  rw [ballArgument_center hμ hx, ballArgument_center hμ hy, ballArgument_comm, ballArgument_origin,
    ballArgument_comm 0 y, ballArgument_origin, hxy]

end

end SCBE.SpecAudit
