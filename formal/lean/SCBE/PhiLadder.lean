import SCBE.Geometry
import SCBE.Mobius
import Mathlib.Data.Real.GoldenRatio
import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv
import Mathlib.Tactic.LinearCombination

/-!
# The phi ladder: tongue weights, counter-weights, tension and phi points in the ball

Checks the claims of the vault note `notes/theory/math-discoveries-2026-03-24.md`, which ends
"Observations, not proofs. Test before claiming." Tongue `k` has weight `phi ^ k`.

* Discovery 1 says the counter-weight `w (1 - 1/phi)` demotes each tongue by one step. It demotes
  by **two**: `phi ^ k (1 - 1/phi) = phi ^ (k - 2)`, and the one-step reading is false.
* Discovery 2 (adjacent periods never lock) holds: `phi` is irrational, so no integer multiples of
  adjacent periods coincide. Only that consequence is formalized, not "most irrational".
* Discovery 3 (`Lambda / phi² = 3/2`, `Lambda / phi^k = 3/2 phi^(2-k)`) holds by definition.
* Discovery 4 (tension `sqrt(w_i w_(i+1)) = phi^(i + 1/2)`, dampening falls outward) holds.
* Discovery 6 says there is no clean phi relation in the Poincaré metric at the phi points. There
  is: the point at radius `1/phi` sits at distance exactly `3 log phi`, the point at `1/phi³` at
  exactly `log phi`, the point at `1/phi²` at `log √5`, and the note's `0.639` between `1/phi` and
  `1/phi²` is exactly `log (phi³ / √5)`.

Distances are stated through `cosh`, which is injective on `[0, ∞)`, so `ballArgument x y = cosh t`
with `t ≥ 0` pins `d_H(x, y) = t`.
-/

namespace SCBE

noncomputable section

open InnerProductSpace

theorem phi_eq_goldenRatio : phi = goldenRatio := rfl

theorem phi_ne_zero : phi ≠ 0 := phi_positive.ne'

theorem phi_sq : phi ^ 2 = phi + 1 := gold_sq

theorem phi_inv : phi⁻¹ = phi - 1 :=
  inv_eq_of_mul_eq_one_right (by linear_combination phi_sq)

theorem phi_lt_two : phi < 2 := by nlinarith [phi_sq, phi_positive]

theorem sqrt_five_eq : Real.sqrt 5 = 2 * phi - 1 := by
  unfold phi
  ring

/-- `1 - 1/phi = 1/phi²`. -/
theorem one_sub_inv_phi : 1 - phi⁻¹ = (phi ^ 2)⁻¹ := by
  rw [← inv_pow, phi_inv]
  linear_combination (-1 : ℝ) * phi_sq

/-- **Discovery 1, corrected.** The counter-weight demotes a tongue by two steps. -/
theorem counterweight_two_steps (k : ℤ) : phi ^ k * (1 - phi⁻¹) = phi ^ (k - 2) := by
  rw [one_sub_inv_phi, zpow_sub₀ phi_ne_zero, div_eq_mul_inv]
  norm_cast

/-- **Discovery 1 as written is false.** The counter-weight is not a one-step demotion. -/
theorem counterweight_not_one_step (k : ℤ) : phi ^ k * (1 - phi⁻¹) ≠ phi ^ (k - 1) := by
  intro h
  rw [zpow_sub_one₀ phi_ne_zero] at h
  have h1 : 1 - phi⁻¹ = phi⁻¹ := mul_left_cancel₀ (zpow_ne_zero k phi_ne_zero) h
  rw [phi_inv] at h1
  have h2 : phi = 3 / 2 := by linarith
  have h3 := phi_sq
  rw [h2] at h3
  norm_num at h3

/-- The tongue constant `Lambda = 3/2 · phi²` from the note. -/
def lambdaIssac : ℝ := 3 / 2 * phi ^ 2

/-- **Discovery 3.** `Lambda / RU = 3/2` (a perfect fifth), RU having weight `phi²`. -/
theorem lambda_div_ru : lambdaIssac / phi ^ 2 = 3 / 2 := by
  have : phi ^ 2 ≠ 0 := pow_ne_zero 2 phi_ne_zero
  field_simp [lambdaIssac]
  ring

/-- **Discovery 3.** `Lambda / phi^k = 3/2 · phi^(2-k)` for every integer step `k`. -/
theorem lambda_div_weight (k : ℤ) : lambdaIssac / phi ^ k = 3 / 2 * phi ^ (2 - k) := by
  rw [lambdaIssac, zpow_sub₀ phi_ne_zero, mul_div_assoc]
  norm_cast

/-- Boundary tension between tongues `i` and `i+1`: the geometric mean of their weights. -/
def tongueTension (i : ℕ) : ℝ := Real.sqrt (phi ^ i * phi ^ (i + 1))

theorem tongueTension_eq (i : ℕ) : tongueTension i = phi ^ i * Real.sqrt phi := by
  have h : phi ^ i * phi ^ (i + 1) = (phi ^ i) ^ 2 * phi := by ring
  rw [tongueTension, h, Real.sqrt_mul (sq_nonneg _), Real.sqrt_sq (pow_pos phi_positive i).le]

/-- **Discovery 4.** The tension between tongues `i` and `i+1` is `phi ^ (i + 1/2)`. -/
theorem tongueTension_rpow (i : ℕ) : tongueTension i = phi ^ ((i : ℝ) + 1 / 2) := by
  rw [tongueTension_eq, Real.rpow_add phi_positive, Real.rpow_natCast, Real.sqrt_eq_rpow]

theorem tongueTension_pos (i : ℕ) : 0 < tongueTension i := by
  rw [tongueTension_eq]
  exact mul_pos (pow_pos phi_positive i) (Real.sqrt_pos.2 phi_positive)

theorem tongueTension_succ (i : ℕ) : tongueTension (i + 1) = phi * tongueTension i := by
  rw [tongueTension_eq, tongueTension_eq]
  ring

/-- **Discovery 4.** Boundary dampening `1 / tension` strictly decreases outward. -/
theorem dampening_decreases (i : ℕ) : (tongueTension (i + 1))⁻¹ < (tongueTension i)⁻¹ := by
  have hp := tongueTension_pos i
  rw [tongueTension_succ]
  apply inv_strictAnti₀ hp
  nlinarith [phi_greater_than_one]

/-- **Discovery 2.** Adjacent tongue periods `c phi^k` and `c phi^(k+1)` never lock: an integer
relation `m · T_(k+1) = n · T_k` forces `m = n = 0`, because `phi` is irrational. -/
theorem adjacent_periods_never_lock {c : ℝ} (hc : c ≠ 0) (k : ℕ) (m n : ℤ)
    (h : (m : ℝ) * (c * phi ^ (k + 1)) = n * (c * phi ^ k)) : m = 0 ∧ n = 0 := by
  have hck : c * phi ^ k ≠ 0 := mul_ne_zero hc (pow_ne_zero _ phi_ne_zero)
  have h' : (m : ℝ) * phi = n := by
    have e : (m : ℝ) * (c * phi ^ (k + 1)) = ((m : ℝ) * phi) * (c * phi ^ k) := by ring
    rw [e] at h
    exact mul_right_cancel₀ hck h
  by_cases hm : m = 0
  · subst hm
    have hn : (n : ℝ) = 0 := by rw [← h']; simp
    exact ⟨rfl, by exact_mod_cast hn⟩
  · exfalso
    apply (irrational_iff_ne_rational phi).1 gold_irrational n m
    rw [eq_div_iff (Int.cast_ne_zero.2 hm), mul_comm]
    exact h'

/-- `exp (d_H(0, r))` for a point at signed radius `r` on a line through the origin. -/
def ballExp (r : ℝ) : ℝ := (1 + r) / (1 - r)

theorem ballExp_pos {r : ℝ} (h0 : -1 < r) (h1 : r < 1) : 0 < ballExp r := by
  unfold ballExp
  apply div_pos <;> linarith

theorem cosh_log_eq {t : ℝ} (ht : 0 < t) : Real.cosh (Real.log t) = (t + t⁻¹) / 2 := by
  rw [Real.cosh_eq, Real.exp_neg, Real.exp_log ht]

/-- On a line through the origin (`ℝ` as a one-dimensional ball) the distance argument of two
points is `cosh (log E₁ - log E₂)`: hyperbolic distance is the difference of `log ballExp`. -/
theorem ballArgument_line {r₁ r₂ : ℝ} (h₁ : |r₁| < 1) (h₂ : |r₂| < 1) :
    ballArgument r₁ r₂ = Real.cosh (Real.log (ballExp r₁ / ballExp r₂)) := by
  obtain ⟨a0, a1⟩ := abs_lt.1 h₁
  obtain ⟨b0, b1⟩ := abs_lt.1 h₂
  have hE := div_pos (ballExp_pos a0 a1) (ballExp_pos b0 b1)
  rw [cosh_log_eq hE]
  have n1 : 1 - r₁ ≠ 0 := by linarith
  have n2 : 1 - r₂ ≠ 0 := by linarith
  have n3 : 1 + r₁ ≠ 0 := by linarith
  have n4 : 1 + r₂ ≠ 0 := by linarith
  have n5 : 1 - r₁ ^ 2 ≠ 0 := by nlinarith
  have n6 : 1 - r₂ ^ 2 ≠ 0 := by nlinarith
  simp only [ballArgument, ballExp, Real.norm_eq_abs, sq_abs]
  field_simp
  ring

theorem ballExp_inv_phi : ballExp phi⁻¹ = phi ^ 3 := by
  have h : 1 - (phi - 1) ≠ 0 := by linarith [phi_lt_two]
  rw [ballExp, phi_inv, div_eq_iff h]
  linear_combination (phi * (phi - 1)) * phi_sq

theorem ballExp_inv_phi_cube : ballExp (phi ^ 3)⁻¹ = phi := by
  have hc : (phi - 1) ^ 3 = 2 * phi - 3 := by linear_combination (phi - 2) * phi_sq
  have h : 1 - (phi - 1) ^ 3 ≠ 0 := by rw [hc]; linarith [phi_lt_two]
  rw [ballExp, ← inv_pow, phi_inv, div_eq_iff h]
  linear_combination (phi * (phi - 1)) * phi_sq

theorem ballExp_inv_phi_sq : ballExp (phi ^ 2)⁻¹ = Real.sqrt 5 := by
  have hs : (phi - 1) ^ 2 = 2 - phi := by linear_combination phi_sq
  have h : 1 - (phi - 1) ^ 2 ≠ 0 := by rw [hs]; linarith [phi_greater_than_one]
  rw [ballExp, ← inv_pow, phi_inv, div_eq_iff h, hs, sqrt_five_eq]
  linear_combination (-2 : ℝ) * phi_sq

theorem abs_inv_phi_pow_lt_one (n : ℕ) (hn : 0 < n) : |(phi ^ n)⁻¹| < 1 := by
  have h1 : 1 < phi ^ n := one_lt_pow₀ phi_greater_than_one hn.ne'
  rw [abs_of_pos (inv_pos.2 (by positivity))]
  exact inv_lt_one_of_one_lt₀ h1

/-- **Discovery 6, corrected.** The point at radius `1/phi` is at distance exactly `3 log phi`. -/
theorem distance_inv_phi : ballArgument (phi⁻¹ : ℝ) 0 = Real.cosh (3 * Real.log phi) := by
  have h := ballArgument_line (r₁ := phi⁻¹) (r₂ := 0) (by simpa using abs_inv_phi_pow_lt_one 1 one_pos)
    (by simp)
  rw [h, ballExp_inv_phi, show ballExp 0 = 1 by simp [ballExp], div_one, Real.log_pow]
  norm_num

/-- The point at radius `1/phi³` is at distance exactly `log phi`, a third of the previous one. -/
theorem distance_inv_phi_cube :
    ballArgument ((phi ^ 3)⁻¹ : ℝ) 0 = Real.cosh (Real.log phi) := by
  have h := ballArgument_line (r₁ := (phi ^ 3)⁻¹) (r₂ := 0) (abs_inv_phi_pow_lt_one 3 (by norm_num))
    (by simp)
  rw [h, ballExp_inv_phi_cube, show ballExp 0 = 1 by simp [ballExp], div_one]

/-- The point at radius `1/phi²` is at distance exactly `log √5`. -/
theorem distance_inv_phi_sq :
    ballArgument ((phi ^ 2)⁻¹ : ℝ) 0 = Real.cosh (Real.log (Real.sqrt 5)) := by
  have h := ballArgument_line (r₁ := (phi ^ 2)⁻¹) (r₂ := 0) (abs_inv_phi_pow_lt_one 2 (by norm_num))
    (by simp)
  rw [h, ballExp_inv_phi_sq, show ballExp 0 = 1 by simp [ballExp], div_one]

/-- The note's measured `0.639` between radii `1/phi` and `1/phi²` is exactly `log (phi³ / √5)`. -/
theorem distance_inv_phi_to_inv_phi_sq :
    ballArgument (phi⁻¹ : ℝ) (phi ^ 2)⁻¹ = Real.cosh (Real.log (phi ^ 3 / Real.sqrt 5)) := by
  have h := ballArgument_line (r₁ := phi⁻¹) (r₂ := (phi ^ 2)⁻¹)
    (by simpa using abs_inv_phi_pow_lt_one 1 one_pos) (abs_inv_phi_pow_lt_one 2 (by norm_num))
  rw [h, ballExp_inv_phi, ballExp_inv_phi_sq]

end
end SCBE
