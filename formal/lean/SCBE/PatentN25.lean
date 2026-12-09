import SCBE.Harmonic
import SCBE.PatentClaims
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Analysis.SpecialFunctions.Pow.Real

set_option autoImplicit false

/-!
# The 25-claim set of `[1229].docx` (2026-12-09)

`[1229]` is the better candidate for what was filed as 19/691,526 on 2026-05-28. Its claims source at 00:04 that
day opens 17 of its 25 claims word for word, and has none of the 28-claim set's tongue and phase claims 26-28,
which first appear on 2026-05-30. The claims it shares with the 28-claim set use the theorems of
`PatentClaims.lean`. This file covers what `[1229]` words differently.
-/

namespace SCBE.PatentN25

open SCBE.PatentClaims

/-- Claim 1 (`[1229]`): "the governance cost increases super-exponentially". In the hyperbolic distance this holds:
`R^(d²)` overtakes every exponential `B^d` once `d > log B / log R`. (In Euclidean closeness to the boundary it does
not: `d` itself grows only like `log (2 / (1 - ‖x‖))`, `CoreTheorems.dist_origin_exp_le`.) -/
theorem n25_1_beats_every_exponential {R B d : ℝ} (hR : 1 < R) (hB : 1 < B) (hd : 0 < d)
    (hbig : Real.log B / Real.log R < d) : B ^ d < harmonicCost R d := by
  have hlR : 0 < Real.log R := Real.log_pos hR
  have h1 : Real.log B < d * Real.log R := (div_lt_iff₀ hlR).1 hbig
  unfold harmonicCost
  rw [Real.rpow_def_of_pos (by linarith), Real.rpow_def_of_pos (by linarith)]
  apply Real.exp_lt_exp.2
  nlinarith [mul_lt_mul_of_pos_right h1 hd]

/-- Claims 7, 21, 22 (`[1229]`): the noise is "indistinguishable from a valid output to an observer not holding the
governance keys". The derivation takes no key: a fixed public prefix and the request's content hash. Anyone holding
the request recomputes it and recognises a denial every time. A keyed derivation (an HMAC under a server secret)
would make the claim's condition meaningful, under the usual pseudorandom-function hypothesis. -/
def recognizesDeny (hash : List UInt8 → List UInt8) (pre : List UInt8) (len L : ℕ) (ah out : List UInt8) : Bool :=
  decide (out = noise hash pre ah len L)

theorem n25_7_unkeyed_noise_recognizable (hash : List UInt8 → List UInt8) (pre : List UInt8) (len L : ℕ)
    (r : Reason) (ah : List UInt8) :
    recognizesDeny hash pre len L ah (denyPayload hash pre len L r ah) = true := by
  simp [recognizesDeny, denyPayload]

/-- Claim 23 (`[1229]`): swarm trust `τ_new = α·τ_old + (1 − α)·v`. -/
noncomputable def ema (α τ v : ℝ) : ℝ := α * τ + (1 - α) * v

theorem n25_23_trust_in_unit {α τ v : ℝ} (hα0 : 0 ≤ α) (hα1 : α ≤ 1) (hτ0 : 0 ≤ τ) (hτ1 : τ ≤ 1)
    (hv0 : 0 ≤ v) (hv1 : v ≤ 1) : 0 ≤ ema α τ v ∧ ema α τ v ≤ 1 := by
  unfold ema
  constructor <;> nlinarith [mul_nonneg hα0 hτ0, mul_nonneg (sub_nonneg.2 hα1) hv0,
    mul_le_mul_of_nonneg_left hτ1 hα0, mul_le_mul_of_nonneg_left hv1 (sub_nonneg.2 hα1)]

/-- "Thereby producing a Byzantine-fault-tolerant swarm consensus": an agent at full trust that contributes one
invalid vote (`v = 0`) drops only to `α`, so whenever the participation threshold is at most `α` it is not
excluded. Exclusion by smoothed trust bounds how long a misbehaving agent stays, not what one vote can do; the
safety of a decision still needs quorum overlap (`PatentSecond.s15_bft_honest_witness`). -/
theorem n25_23_one_bad_vote_not_excluded {α θ : ℝ} (hθ : θ ≤ α) : θ ≤ ema α 1 0 := by
  unfold ema; linarith

/-- Claim 24 (`[1229]`): Hopfield energy `E(c) = −½·cᵀWc + θᵀc`. -/
noncomputable def hopE {n : ℕ} (W : Fin n → Fin n → ℝ) (θ c : Fin n → ℝ) : ℝ :=
  -(1 / 2) * Finset.univ.sum (fun i => Finset.univ.sum (fun j => W i j * c i * c j)) +
    Finset.univ.sum (fun i => θ i * c i)

/-- Flipping every sign changes the energy only through the bias term. -/
theorem n25_24_sign_flip {n : ℕ} (W : Fin n → Fin n → ℝ) (θ c : Fin n → ℝ) :
    hopE W θ (fun i => -c i) = hopE W θ c - 2 * Finset.univ.sum (fun i => θ i * c i) := by
  unfold hopE
  simp only [neg_mul, mul_neg, neg_neg, Finset.sum_neg_distrib]
  ring

/-- With zero bias, the exact inverse of a trained legitimate pattern has the same energy as the pattern: it is
classified as legitimate. A non-zero bias, or a check on the sign, is needed to tell them apart. -/
theorem n25_24_zero_bias_inverse_looks_legitimate {n : ℕ} (W : Fin n → Fin n → ℝ) (c : Fin n → ℝ) :
    hopE W (fun _ => 0) (fun i => -c i) = hopE W (fun _ => 0) c := by
  rw [n25_24_sign_flip]
  simp

end SCBE.PatentN25
