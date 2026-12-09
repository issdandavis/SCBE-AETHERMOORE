import SCBE.PhiLadder
import SCBE.SpecAudit
import Mathlib.Data.Nat.Fib.Basic
import Mathlib.Data.Real.GoldenRatio
import Mathlib.Tactic.LinearCombination

set_option autoImplicit false

/-!
# Naive cores of the second provisional's claims 13-24 (supplemental to 63/961,403, February 2026)

Claims 14, 16, 17, 21 are deployment or pipeline forms; claim 13's 21-dimensional ball is covered by
`CoreTheorems.tanhProject_norm_lt_one`, which holds in every inner product space. Claim 24 asserts a transcendence
result that no known theorem gives (Gelfond-Schneider needs an algebraic base; it would follow from Schanuel's
conjecture, unproved); it is recorded as an open problem in `PATENT_COVERAGE.json`, not proved here.
-/

namespace SCBE.PatentSecond

/-! ## Claim 15: Byzantine-fault-tolerant consensus -/

/-- With `n = 3f + 1` agents and quorums of at least `2f + 1`, any two quorums share an agent outside any set of at
most `f` faulty agents: two conflicting decisions cannot both gather a quorum without an honest agent signing both. -/
theorem s15_bft_honest_witness {α : Type} [DecidableEq α] (U A B F : Finset α) (f : ℕ) (hA : A ⊆ U) (hB : B ⊆ U)
    (hU : U.card = 3 * f + 1) (hAc : 2 * f + 1 ≤ A.card) (hBc : 2 * f + 1 ≤ B.card) (hF : F.card ≤ f) :
    ∃ x ∈ A ∩ B, x ∉ F := by
  have hov := SCBE.SpecAudit.quorum_overlap U A B hA hB
  by_contra hcon
  push_neg at hcon
  have := Finset.card_le_card (show A ∩ B ⊆ F from fun x hx => hcon x hx)
  omega

/-! ## Claim 18: the bounded score (existing: `safetyScore_*`, `cost_and_score_have_opposite_orders`) -/

/-! ## Claim 19: six tongues, phi-ratio and Fibonacci weights, three policy levels -/

/-- "Fibonacci-weighted" and "phi-ratio weighted" are the same weights: `φ^(n+1) = F(n+1) φ + F(n)`. -/
theorem s19_phi_pow_fib (n : ℕ) : phi ^ (n + 1) = (Nat.fib (n + 1) : ℝ) * phi + (Nat.fib n : ℝ) := by
  induction n with
  | zero => simp
  | succ n ih =>
    have h2 : Nat.fib (n + 1 + 1) = Nat.fib n + Nat.fib (n + 1) := Nat.fib_add_two
    rw [pow_succ, ih, h2]
    push_cast
    linear_combination (Nat.fib (n + 1) : ℝ) * phi_sq

theorem s19_phi_bounds : (1618 : ℝ) / 1000 < phi ∧ phi < 16181 / 10000 := by
  have h1 : (2236 : ℝ) / 1000 < Real.sqrt 5 := by
    rw [Real.lt_sqrt (by norm_num)]; norm_num
  have h2 : Real.sqrt 5 < (22362 : ℝ) / 10000 := by
    rw [Real.sqrt_lt' (by norm_num)]; norm_num
  unfold phi
  constructor <;> linarith

/-- The listed coefficients 1.62, 2.62, 4.24, 6.85, 11.09 are `φ^1 .. φ^5`, each within 0.01. -/
theorem s19_listed_weights :
    |phi ^ 1 - 162 / 100| < 1 / 100 ∧ |phi ^ 2 - 262 / 100| < 1 / 100 ∧ |phi ^ 3 - 424 / 100| < 1 / 100 ∧
      |phi ^ 4 - 685 / 100| < 1 / 100 ∧ |phi ^ 5 - 1109 / 100| < 1 / 100 := by
  obtain ⟨lo, hi⟩ := s19_phi_bounds
  have e2 : phi ^ 2 = phi + 1 := phi_sq
  have e3 : phi ^ 3 = 2 * phi + 1 := by linear_combination (phi + 1) * phi_sq
  have e4 : phi ^ 4 = 3 * phi + 2 := by linear_combination (phi ^ 2 + phi + 2) * phi_sq
  have e5 : phi ^ 5 = 5 * phi + 3 := by linear_combination (phi ^ 3 + phi ^ 2 + 2 * phi + 3) * phi_sq
  rw [pow_one, e2, e3, e4, e5]
  refine ⟨?_, ?_, ?_, ?_, ?_⟩ <;> rw [abs_sub_lt_iff] <;> constructor <;> linarith

inductive Tongue | KO | AV | RU | CA | UM | DR
  deriving DecidableEq

/-- standard requires KO, strict requires RU, critical requires RU + UM + DR (as the claim lists them). -/
def required : ℕ → List Tongue
  | 0 => [.KO]
  | 1 => [.RU]
  | _ => [.RU, .UM, .DR]

def satisfies (held : List Tongue) (level : ℕ) : Bool := (required level).all (fun t => held.contains t)

/-- Critical does imply strict. -/
theorem s19_critical_implies_strict (held : List Tongue) (h : satisfies held 2 = true) :
    satisfies held 1 = true := by
  simp_all [satisfies, required]

/-- But the levels are not nested as written: a holder of RU alone passes STRICT and fails STANDARD, so
"escalation" skips the standard requirement. Nesting needs strict = {KO, RU}, critical = {KO, RU, UM, DR}. -/
theorem s19_levels_not_nested : satisfies [.RU] 1 = true ∧ satisfies [.RU] 0 = false := by decide

/-! ## Claim 23: 6D -> 3D quasicrystal projection -/

/-- The core of a quasicrystal cut-and-project: integer combinations `a + b φ` never collide, because `φ` is
irrational. Two lattice points with different integer coordinates never project to the same place. -/
theorem s23_phi_lattice_injective (a b c d : ℤ) (h : (a : ℝ) + b * phi = c + d * phi) : a = c ∧ b = d := by
  have hirr : Irrational phi := by rw [phi_eq_goldenRatio]; exact gold_irrational
  by_cases hbd : b = d
  · subst hbd
    exact ⟨by exact_mod_cast (by linarith : (a : ℝ) = c), rfl⟩
  · exfalso
    have hx : phi * ((b - d : ℤ) : ℝ) = ((c - a : ℤ) : ℝ) := by push_cast; linarith
    have := hirr.mul_intCast (sub_ne_zero.mpr hbd)
    rw [hx] at this
    exact Int.not_irrational _ this

end SCBE.PatentSecond
