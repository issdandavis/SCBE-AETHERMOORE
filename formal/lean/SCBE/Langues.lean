import Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv
import Mathlib.Analysis.SpecialFunctions.ExpDeriv
import Mathlib.Data.Real.Sqrt
import Mathlib.Algebra.Order.BigOperators.Group.Finset
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Positivity
import Mathlib.Tactic.Ring
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Push
import Mathlib.Tactic.Set

/-!
# The Langues Weighting System and its fluxing-dimension extension

`L(x, t) = Σ_l w_l · exp(β_l (d_l + sin(ω_l t + φ_l)))`, with `d_l = |x_l - μ_l|`, and the fluxing form
`L_f = Σ_l ν_l(t) · w_l · exp(…)`, `ν̇_l = κ_l(ν̄_l - ν_l) + σ_l sin(Ω_l t)`, `D_f = Σ_l ν_l`
(`packages/kernel/src/languesMetric.ts`; Notion "Langues Weighting System (LWS) - Complete
Mathematical Specification"). Here `s_l` stands for the breathing value `sin(ω_l t + φ_l)`.

Proved for every input:
* positivity, strict monotonicity in each deviation, the breathing band `[e^{β(d-1)}, e^{β(d+1)}]`,
  and the unique minimum at the ideal state;
* **breathing never lowers the average cost**: averaging a phase with its antiphase gives
  `w e^{βd} cosh(β sin θ) ≥ w e^{βd}`;
* flux: `ν_min·L ≤ L_f ≤ L`, `L_f` grows with every `ν_l`, `n ν_min ≤ D_f ≤ n`, and the clip keeps
  `ν` in `[ν_min, 1]`;
* **closed-form flux**: `ν(t) = ν̄ + σ/(κ²+Ω²)·(κ sin Ωt − Ω cos Ωt) + C e^{−κt}` solves the ODE, and
  its steady swing around `ν̄` is at most `σ/√(κ²+Ω²)`;
* **Lyapunov, corrected**: the spec's `V = L(x,t) − L(μ,t)` rises with the phase while `x` stands
  still, so `V̇ = ∇ₓL·ẋ` drops a `∂V/∂t` term and `V` is not a Lyapunov function for the breathing
  metric. The deviation `d` itself is one: a clamped descent step never raises it, and under any
  breathing schedule it reaches the ideal after at most `d₀ e^{β} / c` steps.
-/

namespace SCBE.Langues

open Real Finset

/-- One tongue's term `w · exp(β (d + s))`. -/
noncomputable def lwsTerm (w β d s : ℝ) : ℝ := w * exp (β * (d + s))

/-- The Langues metric over `n` tongues. -/
noncomputable def lwsMetric {n : ℕ} (w β d s : Fin n → ℝ) : ℝ := ∑ l, lwsTerm (w l) (β l) (d l) (s l)

/-- The fluxing metric `L_f`. -/
noncomputable def lwsFlux {n : ℕ} (ν w β d s : Fin n → ℝ) : ℝ :=
  ∑ l, ν l * lwsTerm (w l) (β l) (d l) (s l)

/-- The effective dimension `D_f = Σ ν_l`. -/
def effDim {n : ℕ} (ν : Fin n → ℝ) : ℝ := ∑ l, ν l

/-! ## The metric -/

theorem lwsTerm_pos {w : ℝ} (hw : 0 < w) (β d s : ℝ) : 0 < lwsTerm w β d s :=
  mul_pos hw (exp_pos _)

theorem lwsTerm_nonneg {w : ℝ} (hw : 0 ≤ w) (β d s : ℝ) : 0 ≤ lwsTerm w β d s :=
  mul_nonneg hw (exp_pos _).le

theorem lwsMetric_pos {n : ℕ} [NeZero n] {w : Fin n → ℝ} (hw : ∀ l, 0 < w l) (β d s : Fin n → ℝ) :
    0 < lwsMetric w β d s :=
  Finset.sum_pos (fun l _ => lwsTerm_pos (hw l) _ _ _) Finset.univ_nonempty

theorem lwsTerm_mono {w β : ℝ} (hw : 0 ≤ w) (hβ : 0 ≤ β) {d d' : ℝ} (s : ℝ) (h : d ≤ d') :
    lwsTerm w β d s ≤ lwsTerm w β d' s :=
  mul_le_mul_of_nonneg_left (exp_le_exp.2 (mul_le_mul_of_nonneg_left (by linarith) hβ)) hw

theorem lwsTerm_strictMono {w β : ℝ} (hw : 0 < w) (hβ : 0 < β) {d d' : ℝ} (s : ℝ) (h : d < d') :
    lwsTerm w β d s < lwsTerm w β d' s :=
  mul_lt_mul_of_pos_left (exp_lt_exp.2 (mul_lt_mul_of_pos_left (by linarith) hβ)) hw

/-- **Any deviation raises the cost.** -/
theorem lwsMetric_strictMono {n : ℕ} {w β : Fin n → ℝ} (hw : ∀ l, 0 < w l) (hβ : ∀ l, 0 < β l)
    {d d' : Fin n → ℝ} (s : Fin n → ℝ) (hle : ∀ l, d l ≤ d' l) (hlt : ∃ l, d l < d' l) :
    lwsMetric w β d s < lwsMetric w β d' s := by
  obtain ⟨l, hl⟩ := hlt
  exact Finset.sum_lt_sum (fun i _ => lwsTerm_mono (hw i).le (hβ i).le _ (hle i))
    ⟨l, Finset.mem_univ _, lwsTerm_strictMono (hw l) (hβ l) _ hl⟩

/-- **Unique minimum at the ideal state**, at every instant of the breathing. -/
theorem lwsMetric_min_at_ideal {n : ℕ} {w β : Fin n → ℝ} (hw : ∀ l, 0 < w l) (hβ : ∀ l, 0 < β l)
    (s : Fin n → ℝ) {d : Fin n → ℝ} (hd : ∀ l, 0 ≤ d l) (hne : d ≠ 0) :
    lwsMetric w β 0 s < lwsMetric w β d s := by
  apply lwsMetric_strictMono hw hβ s (fun l => by simpa using hd l)
  by_contra h
  push_neg at h
  exact hne (funext fun l => le_antisymm (by simpa using h l) (hd l))

/-- **The breathing band.** Whatever the phase, a term stays within `[w e^{β(d-1)}, w e^{β(d+1)}]`. -/
theorem lwsTerm_breathing_band {w β : ℝ} (hw : 0 ≤ w) (hβ : 0 ≤ β) (d θ : ℝ) :
    w * exp (β * (d - 1)) ≤ lwsTerm w β d (sin θ) ∧ lwsTerm w β d (sin θ) ≤ w * exp (β * (d + 1)) := by
  have h1 := neg_one_le_sin θ
  have h2 := sin_le_one θ
  exact ⟨mul_le_mul_of_nonneg_left (exp_le_exp.2 (mul_le_mul_of_nonneg_left (by linarith) hβ)) hw,
    mul_le_mul_of_nonneg_left (exp_le_exp.2 (mul_le_mul_of_nonneg_left (by linarith) hβ)) hw⟩

/-- **Phase and antiphase average to `w e^{βd} cosh(β sin θ)`.** -/
theorem lwsTerm_antiphase_mean (w β d θ : ℝ) :
    (lwsTerm w β d (sin θ) + lwsTerm w β d (sin (θ + π))) / 2 = w * exp (β * d) * cosh (β * sin θ) := by
  have e1 : exp (β * (d + sin θ)) = exp (β * d) * exp (β * sin θ) := by
    rw [← exp_add]; congr 1; ring
  have e2 : exp (β * (d + -sin θ)) = exp (β * d) * exp (-(β * sin θ)) := by
    rw [← exp_add]; congr 1; ring
  rw [sin_add_pi, cosh_eq, lwsTerm, lwsTerm, e1, e2]
  ring

/-- **Breathing never lowers the average cost.** The mean over a phase and its antiphase is at
least the static cost `w e^{βd}`. (The spec's energy test compares the time mean against `L(t=0)`,
which is not this baseline.) -/
theorem lwsTerm_antiphase_ge_static {w : ℝ} (hw : 0 ≤ w) (β d θ : ℝ) :
    w * exp (β * d) ≤ (lwsTerm w β d (sin θ) + lwsTerm w β d (sin (θ + π))) / 2 := by
  rw [lwsTerm_antiphase_mean]
  exact le_mul_of_one_le_right (mul_nonneg hw (exp_pos _).le) (one_le_cosh _)

/-- …and strictly above it whenever the breathing is not at a zero crossing. -/
theorem lwsTerm_antiphase_gt_static {w : ℝ} (hw : 0 < w) {β : ℝ} (d θ : ℝ) (h : β * sin θ ≠ 0) :
    w * exp (β * d) < (lwsTerm w β d (sin θ) + lwsTerm w β d (sin (θ + π))) / 2 := by
  rw [lwsTerm_antiphase_mean]
  exact lt_mul_of_one_lt_right (mul_pos hw (exp_pos _)) (one_lt_cosh.2 h)

/-! ## Fluxing dimensions -/

/-- **`ν_min · L ≤ L_f ≤ L`.** -/
theorem lwsFlux_bounds {n : ℕ} {ν w β d s : Fin n → ℝ} {νmin : ℝ} (hw : ∀ l, 0 ≤ w l)
    (hν : ∀ l, νmin ≤ ν l ∧ ν l ≤ 1) :
    νmin * lwsMetric w β d s ≤ lwsFlux ν w β d s ∧ lwsFlux ν w β d s ≤ lwsMetric w β d s := by
  unfold lwsFlux lwsMetric
  refine ⟨?_, Finset.sum_le_sum fun l _ => ?_⟩
  · rw [Finset.mul_sum]
    exact Finset.sum_le_sum fun l _ =>
      mul_le_mul_of_nonneg_right (hν l).1 (lwsTerm_nonneg (hw l) _ _ _)
  · have := mul_le_mul_of_nonneg_right (hν l).2 (lwsTerm_nonneg (hw l) (β l) (d l) (s l))
    linarith

/-- **Opening a dimension never lowers the cost:** `L_f` grows with every `ν_l`. -/
theorem lwsFlux_mono {n : ℕ} {ν ν' w β d s : Fin n → ℝ} (hw : ∀ l, 0 ≤ w l) (h : ∀ l, ν l ≤ ν' l) :
    lwsFlux ν w β d s ≤ lwsFlux ν' w β d s :=
  Finset.sum_le_sum fun l _ => mul_le_mul_of_nonneg_right (h l) (lwsTerm_nonneg (hw l) _ _ _)

/-- Full participation recovers the plain metric. -/
theorem lwsFlux_one {n : ℕ} (w β d s : Fin n → ℝ) : lwsFlux (fun _ => 1) w β d s = lwsMetric w β d s := by
  simp [lwsFlux, lwsMetric]

/-- **`n ν_min ≤ D_f ≤ n`.** -/
theorem effDim_bounds {n : ℕ} {ν : Fin n → ℝ} {νmin : ℝ} (hν : ∀ l, νmin ≤ ν l ∧ ν l ≤ 1) :
    n * νmin ≤ effDim ν ∧ effDim ν ≤ n := by
  unfold effDim
  constructor
  · calc (n : ℝ) * νmin = ∑ _l : Fin n, νmin := by simp
      _ ≤ ∑ l, ν l := Finset.sum_le_sum fun l _ => (hν l).1
  · calc ∑ l, ν l ≤ ∑ _l : Fin n, (1 : ℝ) := Finset.sum_le_sum fun l _ => (hν l).2
      _ = n := by simp

/-- The clip `ν ← max ν_min (min 1 ν)`. -/
def clipFlux (νmin x : ℝ) : ℝ := max νmin (min 1 x)

theorem clipFlux_mem {νmin : ℝ} (h : νmin ≤ 1) (x : ℝ) : νmin ≤ clipFlux νmin x ∧ clipFlux νmin x ≤ 1 :=
  ⟨le_max_left _ _, max_le h (min_le_left _ _)⟩

/-- The exact flux path with initial offset `C`. -/
noncomputable def fluxPath (κ νbar σ Ω C t : ℝ) : ℝ :=
  νbar + σ / (κ ^ 2 + Ω ^ 2) * (κ * sin (Ω * t) - Ω * cos (Ω * t)) + C * exp (-(κ * t))

/-- **`fluxPath` solves `ν̇ = κ(ν̄ − ν) + σ sin(Ωt)`.** -/
theorem fluxPath_solves {κ νbar σ Ω C : ℝ} (hK : κ ^ 2 + Ω ^ 2 ≠ 0) (t : ℝ) :
    HasDerivAt (fluxPath κ νbar σ Ω C) (κ * (νbar - fluxPath κ νbar σ Ω C t) + σ * sin (Ω * t)) t := by
  have hl : HasDerivAt (fun y : ℝ => Ω * y) Ω t := by
    simpa using (hasDerivAt_id t).const_mul Ω
  have hk : HasDerivAt (fun y : ℝ => -(κ * y)) (-κ) t := by
    simpa using ((hasDerivAt_id t).const_mul κ).neg
  have h := (((hl.sin.const_mul κ).sub (hl.cos.const_mul Ω)).const_mul (σ / (κ ^ 2 + Ω ^ 2))).const_add
    νbar |>.add (hk.exp.const_mul C)
  convert h using 1
  unfold fluxPath
  field_simp
  ring

/-- **The steady swing is at most `σ/√(κ²+Ω²)`**: once `C e^{−κt}` has decayed, `ν` stays within that
distance of `ν̄`. -/
theorem fluxPath_swing {κ νbar σ Ω C : ℝ} (hK : 0 < κ ^ 2 + Ω ^ 2) (hσ : 0 ≤ σ) (t : ℝ) :
    |fluxPath κ νbar σ Ω C t - νbar - C * exp (-(κ * t))| ≤ σ / sqrt (κ ^ 2 + Ω ^ 2) := by
  set K := κ ^ 2 + Ω ^ 2 with hKdef
  have hcs : (κ * sin (Ω * t) - Ω * cos (Ω * t)) ^ 2 ≤ K := by
    nlinarith [sin_sq_add_cos_sq (Ω * t), sq_nonneg (κ * cos (Ω * t) + Ω * sin (Ω * t))]
  have habs := Real.abs_le_sqrt hcs
  have hr : sqrt K * sqrt K = K := Real.mul_self_sqrt hK.le
  have hpos : 0 < sqrt K := Real.sqrt_pos.2 hK
  have hc : 0 ≤ σ / K := div_nonneg hσ hK.le
  have hsplit : fluxPath κ νbar σ Ω C t - νbar - C * exp (-(κ * t)) =
      σ / K * (κ * sin (Ω * t) - Ω * cos (Ω * t)) := by
    unfold fluxPath; ring
  rw [hsplit, abs_mul, abs_of_nonneg hc]
  calc σ / K * |κ * sin (Ω * t) - Ω * cos (Ω * t)| ≤ σ / K * sqrt K :=
        mul_le_mul_of_nonneg_left habs hc
    _ = σ / sqrt K := by
        rw [div_mul_eq_mul_div, div_eq_div_iff hK.ne' hpos.ne', mul_assoc, hr]

/-! ## Lyapunov -/

/-- The spec's `V = L(x,t) − L(μ,t)` for one tongue at deviation `d`, as a function of the
breathing value `s`. -/
noncomputable def specV (w β d s : ℝ) : ℝ := lwsTerm w β d s - lwsTerm w β 0 s

/-- **The spec's `V` moves while `x` stands still.** At a fixed deviation `d > 0` it rises strictly
with the breathing value, so `dV/dt` has a `∂V/∂t` term that `V̇ = ∇ₓL·ẋ` leaves out. -/
theorem specV_strictMono_phase {w β d : ℝ} (hw : 0 < w) (hβ : 0 < β) (hd : 0 < d) :
    StrictMono (specV w β d) := by
  have hk : 0 < exp (β * d) - 1 := by
    have := exp_lt_exp.2 (mul_pos hβ hd)
    rw [exp_zero] at this
    linarith
  have e1 : ∀ x, specV w β d x = w * (exp (β * d) - 1) * exp (β * x) := fun x => by
    unfold specV lwsTerm
    rw [zero_add, mul_add, exp_add]
    ring
  intro a b hab
  rw [e1, e1]
  exact mul_lt_mul_of_pos_left (exp_lt_exp.2 (mul_lt_mul_of_pos_left hab hβ)) (mul_pos hw hk)

/-- One clamped descent step on the deviation, `d ← max 0 (d − c e^{β(d+s)})`, where `c` is step
size × weight × growth rate. -/
noncomputable def descend (c β d s : ℝ) : ℝ := max 0 (d - c * exp (β * (d + s)))

theorem descend_nonneg (c β d s : ℝ) : 0 ≤ descend c β d s := le_max_left _ _

/-- **The deviation never rises.** -/
theorem descend_le {c β d : ℝ} (hc : 0 ≤ c) (hd : 0 ≤ d) (s : ℝ) : descend c β d s ≤ d :=
  max_le hd (by have := mul_nonneg hc (exp_pos (β * (d + s))).le; linarith)

theorem descend_le_floor {c β d s : ℝ} (hc : 0 ≤ c) (hβ : 0 ≤ β) (hd : 0 ≤ d) (hs : -1 ≤ s) :
    descend c β d s ≤ max 0 (d - c * exp (-β)) := by
  apply max_le_max le_rfl
  have h1 : exp (-β) ≤ exp (β * (d + s)) := exp_le_exp.2 (by nlinarith)
  nlinarith

/-- A whole descent under any breathing schedule `s k`. -/
noncomputable def descentRun (c β d₀ : ℝ) (s : ℕ → ℝ) : ℕ → ℝ
  | 0 => d₀
  | k + 1 => descend c β (descentRun c β d₀ s k) (s k)

theorem descentRun_bound {c β d₀ : ℝ} {s : ℕ → ℝ} (hc : 0 ≤ c) (hβ : 0 ≤ β) (hd₀ : 0 ≤ d₀)
    (hs : ∀ k, -1 ≤ s k) (k : ℕ) :
    descentRun c β d₀ s k ≤ max 0 (d₀ - k * (c * exp (-β))) ∧ 0 ≤ descentRun c β d₀ s k := by
  induction k with
  | zero => simp [descentRun, hd₀]
  | succ k ih =>
    obtain ⟨ih1, ih2⟩ := ih
    refine ⟨?_, descend_nonneg _ _ _ _⟩
    have hδ : 0 ≤ c * exp (-β) := mul_nonneg hc (exp_pos _).le
    calc descentRun c β d₀ s (k + 1) ≤ max 0 (descentRun c β d₀ s k - c * exp (-β)) :=
          descend_le_floor hc hβ ih2 (hs k)
      _ ≤ max 0 (max 0 (d₀ - k * (c * exp (-β))) - c * exp (-β)) := max_le_max le_rfl (by linarith)
      _ = max 0 (d₀ - ((k + 1 : ℕ) : ℝ) * (c * exp (-β))) := by
          push_cast
          rcases le_total 0 (d₀ - k * (c * exp (-β))) with h | h
          · rw [max_eq_right h]; ring_nf
          · rw [max_eq_left h, max_eq_left (by linarith), max_eq_left (by nlinarith)]

/-- **Finite-time convergence under any breathing.** After `k ≥ d₀ e^{β} / c` clamped steps the
deviation is exactly zero, whatever phases `s k ∈ [−1, 1]` the breathing takes. -/
theorem descentRun_reaches_ideal {c β d₀ : ℝ} {s : ℕ → ℝ} (hc : 0 ≤ c) (hβ : 0 ≤ β) (hd₀ : 0 ≤ d₀)
    (hs : ∀ k, -1 ≤ s k) {k : ℕ} (hk : d₀ ≤ k * (c * exp (-β))) : descentRun c β d₀ s k = 0 := by
  obtain ⟨h1, h2⟩ := descentRun_bound hc hβ hd₀ hs k
  rw [max_eq_left (by linarith)] at h1
  linarith

end SCBE.Langues
