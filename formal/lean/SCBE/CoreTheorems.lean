import SCBE.Geodesic
import Mathlib.Analysis.SpecialFunctions.Complex.Arg
import Mathlib.Data.Real.Sqrt

/-!
# Notion "Core Theorems" pages and the "SCBE Mathematical Reference — Complete Formula Sheet"

What holds and what does not in three old Notion pages, stated for every input.

Formula sheet:

* Context distance. With the sheet's weights `g = diag(1, 1, 1, R, R², R³)`, `R = 3/2`, and every
  component normalised to `[0, 1]`, the squared distance is at most `Σ g = 81/8`, so `d ≤ 3.182` and
  `d_level = min(6, ⌊d⌋) ≤ 3` (`dLevel_of_contexts`). The `H` rows for `d = 4, 5, 6` (656.8 up to
  2,184,164) are unreachable; the largest reachable factor is `1.5⁹ = 38.44`.
* Swarm trust. Under constant disagreement `τ_n = 0.9ⁿ` (`trustDisagree_eq`), first below `0.3` at
  round 12. The exclusion rule needs ten consecutive rounds below `0.3`, so exclusion happens at round
  21, not 12 (`exclusion_not_before_21`, `excluded_at_21`).
* Hopfield gate. The rule "authorize when `E < μ − kσ`", with `μ, σ` the mean and deviation of the
  valid patterns' energies, admits at most `1/k²` of the valid patterns for any distribution
  (`lower_tail_fraction`). At `k = 3` that is at most `1/9 ≈ 11.1 %`, not the sheet's 99.87 %.

Theorem 1 (polar decomposition):

* Uniqueness holds on `(0, ∞) × (−π, π]` (`polar_unique`). On the page's domain `[0, ∞) × (−π, π]`
  the map is not injective: every angle gives `0` (`polar_not_injective_at_zero`).
* `arg` never exceeds `π`, so the UM `[4π/3, 5π/3)` and DR `[5π/3, 2π)` sectors of the page's tongue
  table are never reached by a raw `arg` (`arg_lt_UM_sector`), and CA `[π, 4π/3)` is reached only by
  the negative reals (`arg_in_CA_sector_iff`).

Theorem 3 (Poincaré containment):

* `Ψ₁ = tanhProject` always lands inside the ball (`tanhProject_norm_lt_one`), at hyperbolic radius
  `2α‖x‖` for `Ψ_α(x) = tanhProject (α • x)` (`psi_radius`). These are real-number statements; in
  float64 `tanh` is exactly `1.0` past `|r| ≈ 19`, which the page's own test vector reaches.
* The page's "`d_H ∝ 1/(1 − ‖u‖)`" is false: the distance argument from the origin is at most
  `1/(1 − ‖u‖)` (`ballArgument_origin_le`), so `d_H(0, u) ≤ ln (2/(1 − ‖u‖))` (`dist_origin_exp_le`).
  The distance grows like a logarithm.
-/

namespace SCBE.CoreTheorems

open Real

/-! ## Formula sheet: the context distance and the harmonic ladder -/

/-- The sheet's metric weights `g = diag(1, 1, 1, R, R², R³)` with `R = 3/2`. -/
noncomputable def sheetWeight : Fin 6 → ℝ := ![1, 1, 1, 3 / 2, 9 / 4, 27 / 8]

theorem sheetWeight_sum : ∑ i, sheetWeight i = 81 / 8 := by
  simp [sheetWeight, Fin.sum_univ_six]
  norm_num

theorem sheetWeight_nonneg (i : Fin 6) : 0 ≤ sheetWeight i := by
  fin_cases i <;> simp [sheetWeight] <;> norm_num

/-- With every context component in `[0, 1]`, the squared context distance is at most `81/8`. -/
theorem contextDistSq_le (a b : Fin 6 → ℝ) (ha : ∀ i, a i ∈ Set.Icc (0 : ℝ) 1)
    (hb : ∀ i, b i ∈ Set.Icc (0 : ℝ) 1) :
    ∑ i, sheetWeight i * (a i - b i) ^ 2 ≤ 81 / 8 := by
  rw [← sheetWeight_sum]
  apply Finset.sum_le_sum
  intro i _
  obtain ⟨a0, a1⟩ := ha i
  obtain ⟨b0, b1⟩ := hb i
  have h1 : (a i - b i) ^ 2 ≤ 1 := by nlinarith
  have hw := sheetWeight_nonneg i
  nlinarith

/-- A distance whose square is at most `81/8` is below 4, so its floor is at most 3. -/
theorem dLevel_le_three {d : ℝ} (hd : 0 ≤ d) (h : d ^ 2 ≤ 81 / 8) : ⌊d⌋ ≤ 3 := by
  have h4 : d < 4 := by nlinarith
  have : ⌊d⌋ < 4 := Int.floor_lt.2 (by exact_mod_cast h4)
  omega

/-- **`d_level = min(6, ⌊d⌋)` never exceeds 3 for contexts in `[0, 1]⁶`.** -/
theorem dLevel_of_contexts (a b : Fin 6 → ℝ) (ha : ∀ i, a i ∈ Set.Icc (0 : ℝ) 1)
    (hb : ∀ i, b i ∈ Set.Icc (0 : ℝ) 1) :
    ⌊Real.sqrt (∑ i, sheetWeight i * (a i - b i) ^ 2)⌋ ≤ 3 := by
  have hs : 0 ≤ ∑ i, sheetWeight i * (a i - b i) ^ 2 :=
    Finset.sum_nonneg fun i _ => mul_nonneg (sheetWeight_nonneg i) (sq_nonneg _)
  apply dLevel_le_three (Real.sqrt_nonneg _)
  rw [Real.sq_sqrt hs]
  exact contextDistSq_le a b ha hb

/-- The largest harmonic factor the quantised distance reaches: `H(3, 3/2) = 1.5⁹ ≈ 38.44`. -/
theorem harmonic_at_level_three : ((3 : ℝ) / 2) ^ (3 ^ 2) = 19683 / 512 := by norm_num

/-! ## Formula sheet: swarm trust and the exclusion round -/

/-- Trust after `n` rounds of `τ ← α τ + (1 − α)·agreement` with agreement always `0`, from `τ₀ = 1`. -/
noncomputable def trustDisagree (α : ℝ) : ℕ → ℝ
  | 0 => 1
  | n + 1 => α * trustDisagree α n + (1 - α) * 0

theorem trustDisagree_eq (α : ℝ) (n : ℕ) : trustDisagree α n = α ^ n := by
  induction n with
  | zero => simp [trustDisagree]
  | succ n ih => rw [trustDisagree, ih, pow_succ]; ring

theorem trust_round_11_above : (3 : ℝ) / 10 < (9 / 10) ^ 11 := by norm_num

theorem trust_round_12_below : ((9 : ℝ) / 10) ^ 12 < 3 / 10 := by norm_num

/-- **Ten consecutive rounds below 0.3 cannot end before round 21.** -/
theorem exclusion_not_before_21 (n : ℕ) (h : ∀ k < 10, trustDisagree (9 / 10) (n - k) < 3 / 10) :
    21 ≤ n := by
  by_contra hlt
  push_neg at hlt
  have h9 := h 9 (by norm_num)
  rw [trustDisagree_eq] at h9
  have hm : n - 9 ≤ 11 := by omega
  have := pow_le_pow_of_le_one (by norm_num : (0 : ℝ) ≤ 9 / 10) (by norm_num) hm
  linarith [trust_round_11_above]

/-- **Rounds 12 through 21 are all below 0.3, so exclusion happens at round 21.** -/
theorem excluded_at_21 : ∀ k < 10, trustDisagree (9 / 10) (21 - k) < 3 / 10 := by
  intro k hk
  rw [trustDisagree_eq]
  have hm : 12 ≤ 21 - k := by omega
  have := pow_le_pow_of_le_one (by norm_num : (0 : ℝ) ≤ 9 / 10) (by norm_num) hm
  linarith [trust_round_12_below]

/-! ## Formula sheet: the Hopfield `μ − kσ` gate -/

/-- Finite Chebyshev step: each sample at least `c` below the mean carries at least `c²` of the
squared deviation. -/
theorem lower_tail_card {ι : Type*} (s : Finset ι) (E : ι → ℝ) (μ c : ℝ) (hc : 0 ≤ c) :
    ((s.filter (fun i => E i < μ - c)).card : ℝ) * c ^ 2 ≤ ∑ i ∈ s, (E i - μ) ^ 2 := by
  calc ((s.filter (fun i => E i < μ - c)).card : ℝ) * c ^ 2
      = ∑ i ∈ s.filter (fun i => E i < μ - c), c ^ 2 := by
        rw [Finset.sum_const, nsmul_eq_mul]
    _ ≤ ∑ i ∈ s.filter (fun i => E i < μ - c), (E i - μ) ^ 2 := by
        apply Finset.sum_le_sum
        intro i hi
        rw [Finset.mem_filter] at hi
        have h' : c ≤ μ - E i := by linarith [hi.2]
        nlinarith [mul_self_le_mul_self hc h']
    _ ≤ ∑ i ∈ s, (E i - μ) ^ 2 :=
        Finset.sum_le_sum_of_subset_of_nonneg (Finset.filter_subset _ _)
          (fun _ _ _ => sq_nonneg _)

/-- **The rule `E < μ − kσ` admits at most `1/k²` of the valid patterns, for any distribution.**
`σ` may be the population or the sample deviation: only `Σ (E − μ)² ≤ N σ²` is used. -/
theorem lower_tail_fraction {ι : Type*} (s : Finset ι) (E : ι → ℝ) (μ σ k : ℝ)
    (hN : 0 < s.card) (hσ : 0 < σ) (hk : 0 < k)
    (hvar : ∑ i ∈ s, (E i - μ) ^ 2 ≤ s.card * σ ^ 2) :
    ((s.filter (fun i => E i < μ - k * σ)).card : ℝ) / s.card ≤ 1 / k ^ 2 := by
  have h := lower_tail_card s E μ (k * σ) (by positivity)
  have hN' : (0 : ℝ) < s.card := by exact_mod_cast hN
  have hσ2 : 0 < σ ^ 2 := by positivity
  have key : ((s.filter (fun i => E i < μ - k * σ)).card : ℝ) * k ^ 2 ≤ s.card := by
    have : ((s.filter (fun i => E i < μ - k * σ)).card : ℝ) * k ^ 2 * σ ^ 2 ≤ s.card * σ ^ 2 := by
      nlinarith [h, hvar]
    exact le_of_mul_le_mul_right this hσ2
  rw [div_le_div_iff₀ hN' (by positivity)]
  linarith

/-- **At `k = 3` the sheet's gate admits at most one ninth of the valid patterns (≈ 11.1 %).** -/
theorem three_sigma_gate_admits_at_most_one_ninth {ι : Type*} (s : Finset ι) (E : ι → ℝ) (μ σ : ℝ)
    (hN : 0 < s.card) (hσ : 0 < σ) (hvar : ∑ i ∈ s, (E i - μ) ^ 2 ≤ s.card * σ ^ 2) :
    ((s.filter (fun i => E i < μ - 3 * σ)).card : ℝ) / s.card ≤ 1 / 9 := by
  calc ((s.filter (fun i => E i < μ - 3 * σ)).card : ℝ) / s.card ≤ 1 / (3 : ℝ) ^ 2 :=
        lower_tail_fraction s E μ σ 3 hN hσ (by norm_num) hvar
    _ = 1 / 9 := by norm_num

/-! ## Theorem 1: polar decomposition and the tongue phase sectors -/

/-- **Uniqueness on `(0, ∞) × (−π, π]`.** If `z = A e^{iθ}` with `A > 0` and `θ ∈ (−π, π]`, then
`A = ‖z‖` and `θ = arg z`. -/
theorem polar_unique {z : ℂ} {A θ : ℝ} (hA : 0 < A) (hθ : θ ∈ Set.Ioc (-π) π)
    (h : z = A * Complex.exp (θ * Complex.I)) : A = ‖z‖ ∧ θ = Complex.arg z := by
  subst h
  constructor
  · rw [norm_mul, Complex.norm_exp_ofReal_mul_I, mul_one, Complex.norm_real, Real.norm_eq_abs,
      abs_of_pos hA]
  · rw [Complex.arg_real_mul _ hA, Complex.exp_mul_I, Complex.arg_cos_add_sin_mul_I hθ]

/-- On the page's domain `[0, ∞) × (−π, π]` the map is not injective: `A = 0` sends every angle
to the same point. -/
theorem polar_not_injective_at_zero :
    ((0 : ℝ) : ℂ) * Complex.exp ((0 : ℝ) * Complex.I) =
      ((0 : ℝ) : ℂ) * Complex.exp ((π : ℝ) * Complex.I) := by
  simp

/-- `arg z ≤ π < 4π/3`: the UM `[4π/3, 5π/3)` and DR `[5π/3, 2π)` sectors are never reached by a raw
`arg` (`np.angle`) value. -/
theorem arg_lt_UM_sector (z : ℂ) : Complex.arg z < 4 * π / 3 := by
  have := Complex.arg_le_pi z
  linarith [Real.pi_pos]

/-- The CA sector `[π, 4π/3)` is reached only by the negative reals. -/
theorem arg_in_CA_sector_iff (z : ℂ) :
    (π ≤ Complex.arg z ∧ Complex.arg z < 4 * π / 3) ↔ (z.re < 0 ∧ z.im = 0) := by
  rw [← Complex.arg_eq_pi_iff]
  constructor
  · rintro ⟨h1, -⟩
    exact le_antisymm (Complex.arg_le_pi z) h1
  · intro h
    exact ⟨le_of_eq h.symm, by rw [h]; linarith [Real.pi_pos]⟩

/-! ## Theorem 3: containment, radius, and how fast distance grows -/

variable {E : Type*} [NormedAddCommGroup E] [InnerProductSpace ℝ E]

/-- **Theorem 3 over the reals:** `tanhProject` (the page's `Ψ₁`) always lands inside the ball. -/
theorem tanhProject_norm_lt_one (v : E) : ‖tanhProject v‖ < 1 := by
  by_cases hv : v = 0
  · simp [tanhProject, hv]
  · have he : ‖‖v‖⁻¹ • v‖ = 1 := by
      rw [norm_smul, Real.norm_eq_abs, abs_inv, abs_norm, inv_mul_cancel₀ (norm_ne_zero_iff.2 hv)]
    rw [tanhProject, norm_smul, he, mul_one, Real.norm_eq_abs, ← sq_lt_one_iff_abs_lt_one]
    exact tanh_sq_lt_one _

/-- `Ψ_α(x) = tanhProject (α • x)` sits at hyperbolic radius exactly `2 α ‖x‖`. -/
theorem psi_radius {α : ℝ} (hα : 0 ≤ α) (x : E) :
    ballArgument (tanhProject (α • x)) 0 = Real.cosh (2 * α * ‖x‖) := by
  rw [tanhProject_radius, norm_smul, Real.norm_eq_abs, abs_of_nonneg hα]
  congr 1
  ring

omit [InnerProductSpace ℝ E] in
/-- The distance argument from the origin is at most `1/(1 − ‖x‖)`. -/
theorem ballArgument_origin_le {x : E} (hx : ‖x‖ < 1) : ballArgument x 0 ≤ 1 / (1 - ‖x‖) := by
  rw [ballArgument_origin]
  have h0 : 0 ≤ ‖x‖ := norm_nonneg x
  have h1 : 0 < 1 - ‖x‖ := by linarith
  have h2 : 0 < 1 - ‖x‖ ^ 2 := by nlinarith
  have key : 2 * ‖x‖ ^ 2 / (1 - ‖x‖ ^ 2) ≤ ‖x‖ / (1 - ‖x‖) := by
    rw [div_le_div_iff₀ h2 h1]
    nlinarith [mul_nonneg h0 (sq_nonneg (1 - ‖x‖))]
  have h1' : 1 - ‖x‖ ≠ 0 := ne_of_gt h1
  have e : 1 / (1 - ‖x‖) = 1 + ‖x‖ / (1 - ‖x‖) := by
    field_simp
  rw [e]
  linarith

/-- **`d_H(0, x) ≤ ln (2/(1 − ‖x‖))`: distance grows like a logarithm, not like `1/(1 − ‖x‖)`.** -/
theorem dist_origin_exp_le {x : E} (hx : ‖x‖ < 1) {d : ℝ} (hd : Real.cosh d = ballArgument x 0) :
    Real.exp d ≤ 2 / (1 - ‖x‖) := by
  have h := ballArgument_origin_le hx
  rw [Real.cosh_eq] at hd
  have hneg := Real.exp_pos (-d)
  calc Real.exp d ≤ Real.exp d + Real.exp (-d) := by linarith
    _ = 2 * ballArgument x 0 := by rw [← hd]; ring
    _ ≤ 2 * (1 / (1 - ‖x‖)) := by linarith
    _ = 2 / (1 - ‖x‖) := by ring

end SCBE.CoreTheorems
