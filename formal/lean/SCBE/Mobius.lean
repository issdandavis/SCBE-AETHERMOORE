import Mathlib.Analysis.InnerProductSpace.Basic
import Mathlib.Analysis.InnerProductSpace.LinearMap
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Positivity
import Mathlib.Tactic.Ring

/-!
# Layer 7: Möbius addition in the Poincaré ball

Exact real arithmetic in an arbitrary real inner product space `E`, so every theorem holds in
every dimension (the kernel's `D = 6` realified to 12 coordinates included). The formula is the one
written in the provisional (section III.2.4) and the later draft ([0033]):

  a ⊕ u = ((1 + 2⟪a,u⟫ + ‖u‖²) a + (1 - ‖a‖²) u) / (1 + 2⟪a,u⟫ + ‖a‖²‖u‖²).

`ballArgument u v` is the argument passed to `arcosh` in the Layer 5 distance, so two pairs with
equal arguments have equal hyperbolic distances. IEEE-754 rounding is not modelled.

Results: the denominator is positive inside the ball; the sum stays inside the ball; the
conformal factor and separation identities; Möbius translation preserves the distance argument
(an isometry); left cancellation; equivariance under negation and under every linear isometry,
which proves the composition-order conversion `Q (a ⊕ u) = (Q a) ⊕ (Q u)`; and the edge mirror
`a ⊕ -((-a) ⊕ u)` from the 2026-03-19 note is an involutive isometry that fixes its anchor.
-/

namespace SCBE

noncomputable section

open InnerProductSpace

variable {E : Type*} [NormedAddCommGroup E] [InnerProductSpace ℝ E]

/-- Denominator of Möbius addition. -/
def mobiusDen (a u : E) : ℝ := 1 + 2 * ⟪a, u⟫_ℝ + ‖a‖ ^ 2 * ‖u‖ ^ 2

/-- Möbius addition, as written in the provisional and the draft. -/
def mobiusAdd (a u : E) : E :=
  (mobiusDen a u)⁻¹ • ((1 + 2 * ⟪a, u⟫_ℝ + ‖u‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • u)

/-- The `arcosh` argument of the Poincaré distance, in any real inner product space. -/
def ballArgument (u v : E) : ℝ := 1 + 2 * ‖u - v‖ ^ 2 / ((1 - ‖u‖ ^ 2) * (1 - ‖v‖ ^ 2))

/-- Coefficient of `a` in `a ⊕ u`, written with `p = ‖a‖²`, `q = ‖u‖²`, `x = ⟪a,u⟫`. -/
def mobiusAlpha (p q x : ℝ) : ℝ := (1 + 2 * x + p * q)⁻¹ * (1 + 2 * x + q)

/-- Coefficient of `u` in `a ⊕ u`, written with `p = ‖a‖²`, `q = ‖u‖²`, `x = ⟪a,u⟫`. -/
def mobiusBeta (p q x : ℝ) : ℝ := (1 + 2 * x + p * q)⁻¹ * (1 - p)

/-- Edge mirror from the 2026-03-19 note: reflection through the anchor `a`. -/
def edgeMirror (a u : E) : E := mobiusAdd a (-(mobiusAdd (-a) u))

theorem norm_sq_lincomb2 (α β : ℝ) (a u : E) :
    ‖α • a + β • u‖ ^ 2 = α ^ 2 * ‖a‖ ^ 2 + 2 * α * β * ⟪a, u⟫_ℝ + β ^ 2 * ‖u‖ ^ 2 := by
  rw [← real_inner_self_eq_norm_sq]
  simp only [inner_add_left, inner_add_right, real_inner_smul_left, real_inner_smul_right]
  rw [real_inner_comm a u, real_inner_self_eq_norm_sq, real_inner_self_eq_norm_sq]
  ring

theorem norm_sq_lincomb3 (α β γ : ℝ) (a u v : E) :
    ‖α • a + β • u + γ • v‖ ^ 2 =
      α ^ 2 * ‖a‖ ^ 2 + β ^ 2 * ‖u‖ ^ 2 + γ ^ 2 * ‖v‖ ^ 2
        + 2 * α * β * ⟪a, u⟫_ℝ + 2 * α * γ * ⟪a, v⟫_ℝ + 2 * β * γ * ⟪u, v⟫_ℝ := by
  rw [← real_inner_self_eq_norm_sq]
  simp only [inner_add_left, inner_add_right, real_inner_smul_left, real_inner_smul_right]
  rw [real_inner_comm a u, real_inner_comm a v, real_inner_comm u v]
  simp only [real_inner_self_eq_norm_sq]
  ring

/-- Inside the open ball the Möbius denominator is at least `(1 - ‖a‖‖u‖)² > 0`. -/
theorem mobiusDen_pos {a u : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) : 0 < mobiusDen a u := by
  have hx : -(‖a‖ * ‖u‖) ≤ ⟪a, u⟫_ℝ := neg_le_of_abs_le (abs_real_inner_le_norm a u)
  have hm : ‖a‖ * ‖u‖ < 1 := by nlinarith [norm_nonneg a, norm_nonneg u]
  have hsq : 0 < (1 - ‖a‖ * ‖u‖) ^ 2 := pow_pos (sub_pos.2 hm) 2
  unfold mobiusDen
  nlinarith [hsq, hx]

theorem mobiusAdd_eq (a u : E) :
    mobiusAdd a u = mobiusAlpha (‖a‖ ^ 2) (‖u‖ ^ 2) ⟪a, u⟫_ℝ • a
      + mobiusBeta (‖a‖ ^ 2) (‖u‖ ^ 2) ⟪a, u⟫_ℝ • u := by
  rw [mobiusAdd, smul_add, smul_smul, smul_smul, mobiusAlpha, mobiusBeta, mobiusDen]

theorem mobiusAdd_zero_left (u : E) : mobiusAdd 0 u = u := by
  simp [mobiusAdd, mobiusDen]

theorem mobiusAdd_zero_right (a : E) : mobiusAdd a 0 = a := by
  simp [mobiusAdd, mobiusDen]

/-- Conformal factor: `1 - ‖a ⊕ u‖² = (1 - ‖a‖²)(1 - ‖u‖²) / D`. -/
theorem one_sub_norm_sq_mobiusAdd {a u : E} (hD : mobiusDen a u ≠ 0) :
    1 - ‖mobiusAdd a u‖ ^ 2 = (1 - ‖a‖ ^ 2) * (1 - ‖u‖ ^ 2) / mobiusDen a u := by
  rw [mobiusAdd_eq, norm_sq_lincomb2]
  unfold mobiusDen at hD ⊢
  unfold mobiusAlpha mobiusBeta
  field_simp
  ring

/-- Möbius addition keeps both points inside the open unit ball. -/
theorem norm_mobiusAdd_lt_one {a u : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) :
    ‖mobiusAdd a u‖ < 1 := by
  have hD := mobiusDen_pos ha hu
  have hpa : 0 < 1 - ‖a‖ ^ 2 := by nlinarith [norm_nonneg a]
  have hpu : 0 < 1 - ‖u‖ ^ 2 := by nlinarith [norm_nonneg u]
  have hpos : 0 < 1 - ‖mobiusAdd a u‖ ^ 2 := by
    rw [one_sub_norm_sq_mobiusAdd hD.ne']
    exact div_pos (mul_pos hpa hpu) hD
  nlinarith [norm_nonneg (mobiusAdd a u)]

/-- Denominator-free separation identity in the six inner-product scalars
`p = ‖a‖²`, `q = ‖u‖²`, `r = ‖v‖²`, `x = ⟪a,u⟫`, `y = ⟪a,v⟫`, `z = ⟪u,v⟫`. -/
theorem mobius_separation_poly (p q r x y z : ℝ) :
    ((1 + 2 * y + p * r) * (1 + 2 * x + q) - (1 + 2 * x + p * q) * (1 + 2 * y + r)) ^ 2 * p
      + ((1 + 2 * y + p * r) * (1 - p)) ^ 2 * q + (-((1 + 2 * x + p * q) * (1 - p))) ^ 2 * r
      + 2 * ((1 + 2 * y + p * r) * (1 + 2 * x + q) - (1 + 2 * x + p * q) * (1 + 2 * y + r))
          * ((1 + 2 * y + p * r) * (1 - p)) * x
      + 2 * ((1 + 2 * y + p * r) * (1 + 2 * x + q) - (1 + 2 * x + p * q) * (1 + 2 * y + r))
          * (-((1 + 2 * x + p * q) * (1 - p))) * y
      + 2 * ((1 + 2 * y + p * r) * (1 - p)) * (-((1 + 2 * x + p * q) * (1 - p))) * z
    = (1 - p) ^ 2 * (q - 2 * z + r) * ((1 + 2 * x + p * q) * (1 + 2 * y + p * r)) := by
  ring

/-- Separation: `‖a⊕u - a⊕v‖² = (1 - ‖a‖²)² ‖u - v‖² / (D(a,u) D(a,v))`. -/
theorem norm_sub_mobiusAdd_sq {a u v : E} (hu : mobiusDen a u ≠ 0) (hv : mobiusDen a v ≠ 0) :
    ‖mobiusAdd a u - mobiusAdd a v‖ ^ 2
      = (1 - ‖a‖ ^ 2) ^ 2 * ‖u - v‖ ^ 2 / (mobiusDen a u * mobiusDen a v) := by
  have e1 : (mobiusDen a u * mobiusDen a v)⁻¹ * mobiusDen a v = (mobiusDen a u)⁻¹ := by
    rw [mul_inv, mul_assoc, inv_mul_cancel₀ hv, mul_one]
  have e2 : (mobiusDen a u * mobiusDen a v)⁻¹ * mobiusDen a u = (mobiusDen a v)⁻¹ := by
    rw [mul_inv, mul_comm (mobiusDen a u)⁻¹, mul_assoc, inv_mul_cancel₀ hu, mul_one]
  have hsplit : mobiusAdd a u - mobiusAdd a v =
      (mobiusDen a u * mobiusDen a v)⁻¹ •
        (mobiusDen a v • ((1 + 2 * ⟪a, u⟫_ℝ + ‖u‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • u)
          - mobiusDen a u • ((1 + 2 * ⟪a, v⟫_ℝ + ‖v‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • v)) := by
    rw [smul_sub, smul_smul, smul_smul, e1, e2]
    rfl
  have hW : mobiusDen a v • ((1 + 2 * ⟪a, u⟫_ℝ + ‖u‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • u)
        - mobiusDen a u • ((1 + 2 * ⟪a, v⟫_ℝ + ‖v‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • v)
      = (mobiusDen a v * (1 + 2 * ⟪a, u⟫_ℝ + ‖u‖ ^ 2)
            - mobiusDen a u * (1 + 2 * ⟪a, v⟫_ℝ + ‖v‖ ^ 2)) • a
          + (mobiusDen a v * (1 - ‖a‖ ^ 2)) • u + (-(mobiusDen a u * (1 - ‖a‖ ^ 2))) • v := by
    rw [smul_add, smul_add, smul_smul, smul_smul, smul_smul, smul_smul, sub_smul, neg_smul]
    abel
  have hnorm : ‖mobiusDen a v • ((1 + 2 * ⟪a, u⟫_ℝ + ‖u‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • u)
        - mobiusDen a u • ((1 + 2 * ⟪a, v⟫_ℝ + ‖v‖ ^ 2) • a + (1 - ‖a‖ ^ 2) • v)‖ ^ 2
      = (1 - ‖a‖ ^ 2) ^ 2 * ‖u - v‖ ^ 2 * (mobiusDen a u * mobiusDen a v) := by
    rw [hW, norm_sq_lincomb3, norm_sub_sq_real]
    unfold mobiusDen
    exact mobius_separation_poly _ _ _ _ _ _
  rw [hsplit, norm_smul, mul_pow, hnorm, Real.norm_eq_abs, sq_abs]
  field_simp
  ring

/-- **Layer 7 isometry.** Möbius translation preserves the Poincaré distance argument. -/
theorem ballArgument_mobiusAdd {a u v : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) (hv : ‖v‖ < 1) :
    ballArgument (mobiusAdd a u) (mobiusAdd a v) = ballArgument u v := by
  have hDu := mobiusDen_pos ha hu
  have hDv := mobiusDen_pos ha hv
  have hpa : 0 < 1 - ‖a‖ ^ 2 := by nlinarith [norm_nonneg a]
  have hpu : 0 < 1 - ‖u‖ ^ 2 := by nlinarith [norm_nonneg u]
  have hpv : 0 < 1 - ‖v‖ ^ 2 := by nlinarith [norm_nonneg v]
  have h1 := hDu.ne'
  have h2 := hDv.ne'
  have h3 := hpa.ne'
  have h4 := hpu.ne'
  have h5 := hpv.ne'
  unfold ballArgument
  rw [norm_sub_mobiusAdd_sq h1 h2, one_sub_norm_sq_mobiusAdd h1, one_sub_norm_sq_mobiusAdd h2]
  field_simp
  ring

/-- Scalar identity behind left cancellation: the coefficient of `a` vanishes. -/
theorem mobius_cancel_coeff_a {p q x : ℝ} (hD : 1 + 2 * x + p * q ≠ 0) :
    1 + 2 * -(mobiusAlpha p q x * p + mobiusBeta p q x * x)
        + (mobiusAlpha p q x ^ 2 * p + 2 * mobiusAlpha p q x * mobiusBeta p q x * x
          + mobiusBeta p q x ^ 2 * q)
      = (1 - p) * mobiusAlpha p q x := by
  unfold mobiusAlpha mobiusBeta
  field_simp
  ring

/-- Scalar identity behind left cancellation: the new denominator equals `(1 - p) β`. -/
theorem mobius_cancel_coeff_u {p q x : ℝ} (hD : 1 + 2 * x + p * q ≠ 0) :
    1 + 2 * -(mobiusAlpha p q x * p + mobiusBeta p q x * x)
        + p * (mobiusAlpha p q x ^ 2 * p + 2 * mobiusAlpha p q x * mobiusBeta p q x * x
          + mobiusBeta p q x ^ 2 * q)
      = (1 - p) * mobiusBeta p q x := by
  unfold mobiusAlpha mobiusBeta
  field_simp
  ring

/-- **Left cancellation** (gyrogroup law): `(-a) ⊕ (a ⊕ u) = u` inside the ball. -/
theorem mobiusAdd_left_cancel {a u : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) :
    mobiusAdd (-a) (mobiusAdd a u) = u := by
  have hD : 1 + 2 * ⟪a, u⟫_ℝ + ‖a‖ ^ 2 * ‖u‖ ^ 2 ≠ 0 := (mobiusDen_pos ha hu).ne'
  have hna : ‖-a‖ < 1 := by rwa [norm_neg]
  have hD' := (mobiusDen_pos hna (norm_mobiusAdd_lt_one ha hu)).ne'
  have k1 := mobius_cancel_coeff_a hD
  have k2 := mobius_cancel_coeff_u hD
  set α := mobiusAlpha (‖a‖ ^ 2) (‖u‖ ^ 2) ⟪a, u⟫_ℝ with hα
  set β := mobiusBeta (‖a‖ ^ 2) (‖u‖ ^ 2) ⟪a, u⟫_ℝ with hβ
  have hw : mobiusAdd a u = α • a + β • u := mobiusAdd_eq a u
  have haw : ⟪-a, mobiusAdd a u⟫_ℝ = -(α * ‖a‖ ^ 2 + β * ⟪a, u⟫_ℝ) := by
    rw [hw, inner_neg_left, inner_add_right, real_inner_smul_right, real_inner_smul_right,
      real_inner_self_eq_norm_sq]
  have hww : ‖mobiusAdd a u‖ ^ 2
      = α ^ 2 * ‖a‖ ^ 2 + 2 * α * β * ⟪a, u⟫_ℝ + β ^ 2 * ‖u‖ ^ 2 := by
    rw [hw, norm_sq_lincomb2]
  have hden : mobiusDen (-a) (mobiusAdd a u) = (1 - ‖a‖ ^ 2) * β := by
    rw [mobiusDen, haw, hww, norm_neg, ← k2]
  have hnum : 1 + 2 * ⟪-a, mobiusAdd a u⟫_ℝ + ‖mobiusAdd a u‖ ^ 2 = (1 - ‖a‖ ^ 2) * α := by
    rw [haw, hww, ← k1]
  have hβ0 : (1 - ‖a‖ ^ 2) * β ≠ 0 := hden ▸ hD'
  calc mobiusAdd (-a) (mobiusAdd a u)
      = ((1 - ‖a‖ ^ 2) * β)⁻¹ • (((1 - ‖a‖ ^ 2) * α) • (-a) + (1 - ‖a‖ ^ 2) • (α • a + β • u)) := by
        rw [mobiusAdd, hden, hnum, norm_neg, ← hw]
    _ = ((1 - ‖a‖ ^ 2) * β)⁻¹ • (((1 - ‖a‖ ^ 2) * β) • u) := by
        congr 1
        rw [smul_neg, smul_add, smul_smul, smul_smul]
        abel
    _ = u := by rw [smul_smul, inv_mul_cancel₀ hβ0, one_smul]

/-- Negation commutes with Möbius addition. -/
theorem mobiusAdd_neg (a u : E) : mobiusAdd (-a) (-u) = -(mobiusAdd a u) := by
  simp only [mobiusAdd, mobiusDen, inner_neg_left, inner_neg_right, neg_neg, norm_neg, smul_neg,
    ← neg_add, smul_neg]

/-- Möbius translation by a nonzero shift does **not** commute with the whole mirror. The
2026-03-19 note's conclusion that every SCBE transform satisfies `T(-u) = -T(u)` fails for
Layer 7 whenever `a ≠ 0`; what holds instead is `mobiusAdd_neg`, which turns translation by `a`
into translation by `-a`. -/
theorem mobiusAdd_not_mirror_equivariant {a : E} (ha : a ≠ 0) :
    ¬ ∀ u : E, mobiusAdd a (-u) = -(mobiusAdd a u) := by
  intro h
  have h0 := h 0
  rw [neg_zero, mobiusAdd_zero_right] at h0
  have h2 : (2 : ℝ) • a = 0 := by
    rw [two_smul]
    calc a + a = a + -a := by rw [← h0]
      _ = 0 := add_neg_cancel a
  exact ha ((smul_eq_zero.1 h2).resolve_left two_ne_zero)

/-- `(-a) ⊕ a = 0`. -/
theorem mobiusAdd_neg_self (a : E) : mobiusAdd (-a) a = 0 := by
  have h : (1 + 2 * ⟪-a, a⟫_ℝ + ‖a‖ ^ 2) • (-a) + (1 - ‖-a‖ ^ 2) • a = 0 := by
    rw [inner_neg_left, real_inner_self_eq_norm_sq, norm_neg, smul_neg, ← neg_smul, ← add_smul]
    have : -(1 + 2 * -‖a‖ ^ 2 + ‖a‖ ^ 2) + (1 - ‖a‖ ^ 2) = 0 := by ring
    rw [this, zero_smul]
  rw [mobiusAdd, h, smul_zero]

omit [InnerProductSpace ℝ E] in
/-- **Whole mirror** `u ↦ -u` preserves the distance argument (2026-03-19 note, section 3.3). -/
theorem ballArgument_neg (u v : E) : ballArgument (-u) (-v) = ballArgument u v := by
  simp only [ballArgument, norm_neg, neg_sub_neg, norm_sub_rev]

/-- Every linear isometry preserves the distance argument (Layer 7 rotation). -/
theorem ballArgument_isometry (Q : E →ₗᵢ[ℝ] E) (u v : E) :
    ballArgument (Q u) (Q v) = ballArgument u v := by
  simp only [ballArgument, ← map_sub, LinearIsometry.norm_map]

/-- **Composition order.** `Q (a ⊕ u) = (Q a) ⊕ (Q u)`: the text's translate-then-rotate equals the
kernel's rotate-then-translate once the shift is rotated, which is what `adaptLayer7Shift` does. -/
theorem isometry_mobiusAdd (Q : E →ₗᵢ[ℝ] E) (a u : E) :
    Q (mobiusAdd a u) = mobiusAdd (Q a) (Q u) := by
  simp only [mobiusAdd, mobiusDen, LinearIsometry.inner_map_map, LinearIsometry.norm_map, map_smul,
    map_add]

/-- The full Layer 7 phase transform `u ↦ Q (a ⊕ u)` is an isometry of the ball. -/
theorem ballArgument_phaseTransform (Q : E →ₗᵢ[ℝ] E) {a u v : E}
    (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) (hv : ‖v‖ < 1) :
    ballArgument (Q (mobiusAdd a u)) (Q (mobiusAdd a v)) = ballArgument u v := by
  rw [ballArgument_isometry, ballArgument_mobiusAdd ha hu hv]

/-- The edge mirror fixes its anchor. -/
theorem edgeMirror_anchor (a : E) : edgeMirror a a = a := by
  rw [edgeMirror, mobiusAdd_neg_self, neg_zero, mobiusAdd_zero_right]

/-- The edge mirror is an involution inside the ball. -/
theorem edgeMirror_involutive {a u : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) :
    edgeMirror a (edgeMirror a u) = u := by
  have hna : ‖-a‖ < 1 := by rwa [norm_neg]
  have hw : ‖-(mobiusAdd (-a) u)‖ < 1 := by rw [norm_neg]; exact norm_mobiusAdd_lt_one hna hu
  rw [edgeMirror, edgeMirror, mobiusAdd_left_cancel ha hw, neg_neg]
  have := mobiusAdd_left_cancel (a := -a) hna hu
  rwa [neg_neg] at this

/-- The edge mirror is an isometry inside the ball. -/
theorem ballArgument_edgeMirror {a u v : E} (ha : ‖a‖ < 1) (hu : ‖u‖ < 1) (hv : ‖v‖ < 1) :
    ballArgument (edgeMirror a u) (edgeMirror a v) = ballArgument u v := by
  have hna : ‖-a‖ < 1 := by rwa [norm_neg]
  have hu' : ‖-(mobiusAdd (-a) u)‖ < 1 := by rw [norm_neg]; exact norm_mobiusAdd_lt_one hna hu
  have hv' : ‖-(mobiusAdd (-a) v)‖ < 1 := by rw [norm_neg]; exact norm_mobiusAdd_lt_one hna hv
  rw [edgeMirror, edgeMirror, ballArgument_mobiusAdd ha hu' hv', ballArgument_neg,
    ballArgument_mobiusAdd hna hu hv]

end
end SCBE
