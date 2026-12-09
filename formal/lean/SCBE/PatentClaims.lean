import SCBE.Geometry
import SCBE.Harmonic
import Mathlib.Analysis.InnerProductSpace.Basic
import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Tactic.Linarith

set_option autoImplicit false

/-!
# Naive cores of every claim (2026-12-09)

One theorem block per claim of the 28-claim set in the recovered `[1403].docx` (the strongest local candidate for
the nonprovisional 19/691,526), plus the two points the 12-claim draft of 63/961,403 adds. Each block proves the
plainest mathematical statement the claim rests on, for the formulas the code computes
(`src/governance/runtime_gate.py`, `src/fleet/juggling-scheduler.ts`, `src/video_lattice/poincare_lattice.py`).
Where a claim needs a cryptographic hardness property (ML-DSA, ML-KEM, SHA-256 collision resistance), it is a
hypothesis here, never a conclusion. Claims that state a deployment form or an empirical rate have no theorem; the
coverage ledger `PATENT_COVERAGE.json` says so per claim.
-/

namespace SCBE.PatentClaims

noncomputable section Claims

/-! ## Claim 1 (method) and claim 9 (system) -/

/-- Epsilon clamping of the embedded radius. -/
def clampRadius (ε r : ℝ) : ℝ := min r (1 - ε)

/-- Claim 1: with any `ε > 0`, the clamped point is strictly inside the unit ball. -/
theorem c1_clamp_inside {ε r : ℝ} (hε : 0 < ε) : clampRadius ε r < 1 :=
  lt_of_le_of_lt (min_le_right _ _) (by linarith)

/-- Claim 1: the cost `R^(d²)` is not linear in the drift: its second difference is positive. -/
theorem c1_cost_not_linear {R : ℝ} (hR : 1 < R) :
    0 < harmonicCost R 2 - 2 * harmonicCost R 1 + harmonicCost R 0 := by
  have h0 : harmonicCost R 0 = 1 := by unfold harmonicCost; simp
  have h1 : harmonicCost R 1 = R := by unfold harmonicCost; simp
  have h2 : harmonicCost R 2 = R ^ 4 := by
    unfold harmonicCost
    rw [show ((2 : ℝ) ^ 2) = ((4 : ℕ) : ℝ) by norm_num, Real.rpow_natCast]
  rw [h0, h1, h2]
  have hR1 : 0 < R - 1 := by linarith
  have hsq : 1 < R ^ 2 := by nlinarith
  have hcu : 1 < R ^ 3 := by nlinarith
  have hpos : 0 < R ^ 3 + R ^ 2 + R - 1 := by linarith
  nlinarith [mul_pos hR1 hpos]

/-- The four decisions of claims 1 and 9, ordered by severity as `DECISION_SEVERITY` orders them. -/
inductive Decision | allow | review | quarantine | deny
  deriving DecidableEq

def severity : Decision → ℕ
  | .allow => 0 | .review => 1 | .quarantine => 2 | .deny => 3

/-- A threshold gate from composite risk to decision. -/
def gate (t₁ t₂ t₃ x : ℝ) : Decision :=
  if x < t₁ then .allow else if x < t₂ then .review else if x < t₃ then .quarantine else .deny

/-- Claims 1 and 9: more risk never gives a less restrictive decision. The if-chain makes this hold for ANY
thresholds, ordered or not. -/
theorem c1_gate_monotone {t₁ t₂ t₃ x y : ℝ} (hxy : x ≤ y) :
    severity (gate t₁ t₂ t₃ x) ≤ severity (gate t₁ t₂ t₃ y) := by
  unfold gate
  split_ifs <;> simp only [severity] <;> first | omega | (exfalso; linarith)

/-- Claim 1's "whereby": with the other signals fixed, more drift from the centroid never gives a less
restrictive decision. -/
theorem c1_more_drift_never_less_restrictive {R t₁ t₂ t₃ s d₁ d₂ : ℝ} (hR : 1 ≤ R)
    (hd : 0 ≤ d₁) (hdd : d₁ ≤ d₂) :
    severity (gate t₁ t₂ t₃ (harmonicCost R d₁ + s)) ≤ severity (gate t₁ t₂ t₃ (harmonicCost R d₂ + s)) :=
  c1_gate_monotone (by linarith [harmonicCost_monotone hR hd hdd])

/-- Claim 1, severity adjustment by trajectory drift: any adjuster that is monotone keeps the gate monotone. -/
theorem c1_monotone_adjuster {t₁ t₂ t₃ x y : ℝ} (adj : ℝ → ℝ) (hadj : Monotone adj) (hxy : x ≤ y) :
    severity (gate t₁ t₂ t₃ (adj x)) ≤ severity (gate t₁ t₂ t₃ (adj y)) :=
  c1_gate_monotone (hadj hxy)

/-- The runtime merge of decisions (`_escalate_decision`), including the separate REROUTE path. -/
inductive RDecision | allow | review | quarantine | deny | reroute
  deriving DecidableEq

def rsev : RDecision → ℕ
  | .allow => 0 | .review => 1 | .quarantine => 2 | .deny => 3 | .reroute => 0

def escalate (cur prop : RDecision) : RDecision :=
  if cur = .reroute ∨ prop = .reroute then (if cur = .reroute then cur else prop)
  else if rsev prop > rsev cur then prop else cur

/-- The merge does not depend on the order in which checks report. -/
theorem c1_escalate_comm (a b : RDecision) : escalate a b = escalate b a := by
  cases a <;> cases b <;> rfl

theorem c1_escalate_assoc (a b c : RDecision) :
    escalate (escalate a b) c = escalate a (escalate b c) := by
  cases a <;> cases b <;> cases c <;> rfl

/-- Outside REROUTE, merging never lowers severity. -/
theorem c1_escalate_never_lowers (a b : RDecision) (ha : a ≠ .reroute) (hb : b ≠ .reroute) :
    rsev a ≤ rsev (escalate a b) ∧ rsev b ≤ rsev (escalate a b) := by
  cases a <;> cases b <;> simp_all [escalate, rsev]

/-- But REROUTE absorbs DENY: one check proposing REROUTE turns another check's DENY into REROUTE. -/
theorem c1_reroute_absorbs_deny : escalate .deny .reroute = .reroute := rfl

/-! ## Claim 2: the hyperbolic distance (existing: `poincareArgument_at_least_one`, `_symmetric`, `_self`) -/

/-! ## Claim 3: the three cost forms ((i) `harmonicCost_strict`, (ii) `safetyScore_*` exist) -/

/-- (iii) `π^(φ·d)`. -/
def piPhiCost (d : ℝ) : ℝ := Real.pi ^ (phi * d)

theorem c3_piPhi_strict {d₁ d₂ : ℝ} (h : d₁ < d₂) : piPhiCost d₁ < piPhiCost d₂ := by
  unfold piPhiCost
  apply Real.rpow_lt_rpow_of_exponent_lt (by linarith [Real.two_le_pi])
  exact mul_lt_mul_of_pos_left h phi_positive

theorem c3_piPhi_at_least_one {d : ℝ} (hd : 0 ≤ d) : 1 ≤ piPhiCost d := by
  unfold piPhiCost
  exact Real.one_le_rpow (by linarith [Real.two_le_pi]) (mul_nonneg phi_positive.le hd)

/-! ## Claim 4: six weights `φ^k`, `k = 0..5` (positivity exists: `tongue_weight_positive`) -/

theorem c4_weights_increase (k : ℕ) : phi ^ k < phi ^ (k + 1) := by
  rw [pow_succ]
  nlinarith [mul_lt_mul_of_pos_left phi_greater_than_one (pow_pos phi_positive k)]

/-- "Exponentially increasing emphasis": every step multiplies the weight by the same factor `φ`. -/
theorem c4_constant_ratio (k : ℕ) : phi ^ (k + 1) = phi * phi ^ k := by ring

/-! ## Claim 5: the session centroid -/

section Centroid
variable {E : Type*} [NormedAddCommGroup E] [NormedSpace ℝ E]

/-- `centroid_new = (n * centroid_old + coord) / (n + 1)`. -/
def centroidStep (n : ℕ) (c x : E) : E := ((n : ℝ) + 1)⁻¹ • ((n : ℝ) • c + x)

def centroidFold : List E → ℕ → E → E
  | [], _, c => c
  | x :: xs, n, c => centroidFold xs (n + 1) (centroidStep n c x)

/-- The incremental update keeps the exact running sum: `(n + len) · fold = n · c + Σ xs`. -/
theorem c5_fold_sum (xs : List E) (n : ℕ) (c : E) :
    ((n + xs.length : ℕ) : ℝ) • centroidFold xs n c = (n : ℝ) • c + xs.sum := by
  induction xs generalizing n c with
  | nil => simp [centroidFold]
  | cons x xs ih =>
    simp only [centroidFold, List.length_cons, List.sum_cons]
    rw [show n + (xs.length + 1) = n + 1 + xs.length by ring, ih (n + 1) (centroidStep n c x)]
    unfold centroidStep
    rw [smul_smul]
    have hn : ((n + 1 : ℕ) : ℝ) * ((n : ℝ) + 1)⁻¹ = 1 := by
      push_cast
      exact mul_inv_cancel₀ (by positivity)
    rw [hn, one_smul]
    abel

/-- Claim 5: started from nothing, the centroid is exactly the mean of all embedded points. -/
theorem c5_is_the_mean (xs : List E) : (xs.length : ℝ) • centroidFold xs 0 0 = xs.sum := by
  simpa using c5_fold_sum xs 0 0

/-- One update of a centroid inside the open ball by a point inside the open ball stays inside. -/
theorem c5_step_stays_in_ball (n : ℕ) {c x : E} (hc : ‖c‖ < 1) (hx : ‖x‖ < 1) :
    ‖centroidStep n c x‖ < 1 := by
  unfold centroidStep
  have hpos : (0 : ℝ) < (n : ℝ) + 1 := by positivity
  rw [norm_smul, Real.norm_eq_abs, abs_inv, abs_of_pos hpos]
  have h1 : ‖(n : ℝ) • c + x‖ ≤ (n : ℝ) * ‖c‖ + ‖x‖ := by
    calc ‖(n : ℝ) • c + x‖ ≤ ‖(n : ℝ) • c‖ + ‖x‖ := norm_add_le _ _
      _ = (n : ℝ) * ‖c‖ + ‖x‖ := by
          rw [norm_smul, Real.norm_eq_abs, abs_of_nonneg (Nat.cast_nonneg n)]
  have h2 : (n : ℝ) * ‖c‖ + ‖x‖ < (n : ℝ) + 1 := by
    nlinarith [mul_le_mul_of_nonneg_left hc.le (Nat.cast_nonneg (α := ℝ) n)]
  calc ((n : ℝ) + 1)⁻¹ * ‖(n : ℝ) • c + x‖ < ((n : ℝ) + 1)⁻¹ * ((n : ℝ) + 1) :=
        mul_lt_mul_of_pos_left (lt_of_le_of_lt h1 h2) (inv_pos.2 hpos)
    _ = 1 := inv_mul_cancel₀ hpos.ne'

/-- Claim 5 with claims 1-2: a centroid of points in the ball never leaves the ball, so `d_H` to it is defined. -/
theorem c5_centroid_in_ball (xs : List E) (hxs : ∀ x ∈ xs, ‖x‖ < 1) (n : ℕ) (c : E) (hc : ‖c‖ < 1) :
    ‖centroidFold xs n c‖ < 1 := by
  induction xs generalizing n c with
  | nil => simpa [centroidFold] using hc
  | cons x xs ih =>
    simp only [centroidFold]
    exact ih (fun y hy => hxs y (by simp [hy])) (n + 1) _
      (c5_step_stays_in_ball n hc (hxs x (by simp)))

end Centroid

/-! ## Claim 6: hash-indexed memories -/

section Memory
variable {H : Type} (adv safe : H → Prop) [DecidablePred adv] [DecidablePred safe]

/-- Deny-first: the adversarial memory is consulted before the safe memory. -/
def memoryVerdict (h : H) : Option Decision :=
  if adv h then some .deny else if safe h then some .allow else none

def memoryVerdictSafeFirst (h : H) : Option Decision :=
  if safe h then some .allow else if adv h then some .deny else none

theorem c6_adversarial_denied {h : H} (ha : adv h) : memoryVerdict adv safe h = some .deny := by
  simp [memoryVerdict, ha]

theorem c6_safe_allowed {h : H} (hs : safe h) (ha : ¬ adv h) : memoryVerdict adv safe h = some .allow := by
  simp [memoryVerdict, hs, ha]

/-- The claim states both clauses without an order. On a hash in both sets the two orders disagree; deny-first
fails closed. -/
theorem c6_orders_disagree_on_overlap {h : H} (ha : adv h) (hs : safe h) :
    memoryVerdict adv safe h = some .deny ∧ memoryVerdictSafeFirst adv safe h = some .allow := by
  simp [memoryVerdict, memoryVerdictSafeFirst, ha, hs]

end Memory

/-! ## Claims 7, 21, 22: deterministic noise from a hash chain (`_fail_to_noise`) -/

/-- Blocks of the chain: each block is the hash of the previous one. -/
def blocks (hash : List UInt8 → List UInt8) : List UInt8 → ℕ → List UInt8
  | _, 0 => []
  | b, k + 1 => hash b ++ blocks hash (hash b) k

/-- `seed = hash(prefix ++ content_hash)`, re-hash until long enough, cut to `len`. -/
def noise (hash : List UInt8 → List UInt8) (pre ah : List UInt8) (len L : ℕ) : List UInt8 :=
  (blocks hash (hash (pre ++ ah)) (len / L + 1)).take len

theorem blocks_length (hash : List UInt8 → List UInt8) {L : ℕ} (hL : ∀ x, (hash x).length = L)
    (b : List UInt8) (k : ℕ) : (blocks hash b k).length = k * L := by
  induction k generalizing b with
  | zero => simp [blocks]
  | succ k ih => simp only [blocks, List.length_append, hL, ih]; ring

/-- Claims 7 and 22: the noise has exactly the target length, for a hash of any fixed output length `L > 0`. -/
theorem c7_noise_length (hash : List UInt8 → List UInt8) {L : ℕ} (hL : ∀ x, (hash x).length = L)
    (hpos : 0 < L) (pre ah : List UInt8) (len : ℕ) : (noise hash pre ah len L).length = len := by
  unfold noise
  rw [List.length_take, blocks_length hash hL]
  have h1 := Nat.div_add_mod len L
  have h2 := Nat.mod_lt len hpos
  have : len ≤ (len / L + 1) * L := by nlinarith
  exact min_eq_left this

/-- Why a deny happened (claim 21 lists the predicates; the provisional lists intent, phase, signature, DoS). -/
inductive Reason | intent | phase | signature | dos | predicate (i : ℕ)

def denyPayload (hash : List UInt8 → List UInt8) (pre : List UInt8) (len L : ℕ) (_r : Reason)
    (ah : List UInt8) : List UInt8 := noise hash pre ah len L

/-- Claims 21-22: the payload is the same whichever predicate failed. Scope: the bytes only. The time taken to
produce them is a separate channel (`PatentAudit.shortCircuitWork_names_stage`). -/
theorem c22_payload_hides_reason (hash : List UInt8 → List UInt8) (pre : List UInt8) (len L : ℕ)
    (r₁ r₂ : Reason) (ah : List UInt8) : denyPayload hash pre len L r₁ ah = denyPayload hash pre len L r₂ ah :=
  rfl

/-! ## Claims 8 and 9: restoring the persisted state -/

/-- If loading what was saved gives the state back, a restart changes nothing about the trajectory. -/
theorem c8_restart_transparent {S M : Type} (step : S → S) (save : S → M) (load : M → S)
    (hround : ∀ s, load (save s) = s) (s : S) (k j : ℕ) :
    step^[j] (load (save (step^[k] s))) = step^[k + j] s := by
  rw [hround, ← Function.iterate_add_apply, Nat.add_comm j k]

/-! ## Claim 10: quarantine never widens what an action may do -/

theorem c10_quarantine_never_widens {T : Type} (tools allowed : Set T) :
    tools ∩ allowed ⊆ allowed ∧ tools ∩ allowed ⊆ tools :=
  ⟨fun _ h => h.2, fun _ h => h.1⟩

theorem c10_deadline_capped (d cap : ℝ) : min d cap ≤ cap := min_le_right _ _

/-! ## Claim 11: the pre-filter's script-origin coverage (short-circuit order: `PatentAudit.shortCircuit*`) -/

def printable (b : ℕ) : Bool := 32 ≤ b && b ≤ 126

def coverage (bs : List ℕ) : ℝ := ((bs.filter printable).length : ℝ) / (bs.length : ℝ)

theorem c11_coverage_in_unit (bs : List ℕ) : 0 ≤ coverage bs ∧ coverage bs ≤ 1 := by
  unfold coverage
  refine ⟨by positivity, ?_⟩
  rcases Nat.eq_zero_or_pos bs.length with h | h
  · simp [h]
  · rw [div_le_one (by exact_mod_cast h)]
    exact_mod_cast List.length_filter_le printable bs

/-! ## Claim 12: post-quantum receipts. Unforgeability is ML-DSA's, a hypothesis, never proved here. -/

structure SigScheme (PK SK Msg Sig : Type) where
  sign : SK → Msg → Sig
  verify : PK → Msg → Sig → Bool

def execute {PK SK Msg Sig A : Type} (S : SigScheme PK SK Msg Sig) (pk : PK) (m : Msg) (σ : Sig) (act : A) :
    Option A := if S.verify pk m σ then some act else none

/-- The downstream executor runs nothing whose signature it did not verify. -/
theorem c12_executes_only_verified {PK SK Msg Sig A : Type} (S : SigScheme PK SK Msg Sig) (pk : PK) (m : Msg)
    (σ : Sig) (act b : A) (h : execute S pk m σ act = some b) : S.verify pk m σ = true := by
  unfold execute at h
  split_ifs at h with hv
  exact hv

/-- With a correct scheme, an honestly signed receipt executes. -/
theorem c12_honest_receipt_executes {PK SK Msg Sig A : Type} (S : SigScheme PK SK Msg Sig) (pk : PK) (sk : SK)
    (hcorrect : ∀ m, S.verify pk m (S.sign sk m) = true) (m : Msg) (act : A) :
    execute S pk m (S.sign sk m) act = some act := by
  simp [execute, hcorrect]

/-! ## Claims 13 and 20: receipts and audit records carry their fields (structural) -/

structure Receipt where
  decision : Decision
  cost : ℝ
  signals : List ℕ
  queryCount : ℕ
  cumulativeCost : ℝ

theorem c13_receipt_carries (d : Decision) (c : ℝ) (s : List ℕ) (q : ℕ) (cc : ℝ) :
    let r : Receipt := ⟨d, c, s, q, cc⟩
    r.decision = d ∧ r.cost = c ∧ r.signals = s ∧ r.queryCount = q ∧ r.cumulativeCost = cc :=
  ⟨rfl, rfl, rfl, rfl, rfl⟩

/-! ## Claims 15-20: bijective tamper detection (tongue round trip: existing `codec_roundtrip`) -/

def tamper {X T A : Type} [DecidableEq A] (enc : X → T) (dec : T → X) (ast : X → A) (x : X) : Bool :=
  decide (ast (dec (enc x)) ≠ ast x)

/-- Claim 15: with a bijective round trip, an untampered input never raises the signal. -/
theorem c15_no_false_positive {X T A : Type} [DecidableEq A] (enc : X → T) (dec : T → X) (ast : X → A)
    (hround : ∀ x, dec (enc x) = x) (x : X) : tamper enc dec ast x = false := by
  simp [tamper, hround]

/-- And a decoded input whose AST differs does raise it. -/
theorem c15_fires_on_divergence {X T A : Type} [DecidableEq A] (enc : X → T) (dec : T → X) (ast : X → A)
    (x : X) (h : ast (dec (enc x)) ≠ ast x) : tamper enc dec ast x = true := by
  simp [tamper, h]

/-- Claim 16: inputs with the same canonical AST get the same fingerprint (the converse is SHA-256's collision
resistance, a hypothesis). -/
theorem c16_fingerprint_invariant {X C D : Type} (canon : X → C) (sha : C → D) {x y : X}
    (h : canon x = canon y) : sha (canon x) = sha (canon y) := by rw [h]

def confusableScore (suspicious total : ℕ) : ℝ := (suspicious : ℝ) / (total : ℝ)

/-- Claim 17: the score is a fraction in `[0, 1]` and rises with the number of suspicious identifiers. -/
theorem c17_score_in_unit {s t : ℕ} (hs : s ≤ t) : 0 ≤ confusableScore s t ∧ confusableScore s t ≤ 1 := by
  unfold confusableScore
  refine ⟨by positivity, ?_⟩
  rcases Nat.eq_zero_or_pos t with h | h
  · simp [h]
  · rw [div_le_one (by exact_mod_cast h)]
    exact_mod_cast hs

theorem c17_score_monotone {s₁ s₂ t : ℕ} (h : s₁ ≤ s₂) : confusableScore s₁ t ≤ confusableScore s₂ t := by
  unfold confusableScore
  exact div_le_div_of_nonneg_right (by exact_mod_cast h) (by positivity)

inductive Divergence | none | normalization | structural | syntax

def classify (parses astEqual equalAfterNFC : Bool) : Divergence :=
  if !parses then .syntax else if astEqual then .none else if equalAfterNFC then .normalization
  else .structural

def divergenceDecision : Divergence → Decision
  | .none => .allow | .normalization => .allow | .structural => .quarantine | .syntax => .deny

/-- Claim 18: a decode that fails to parse is denied, whatever else is true. -/
theorem c18_syntax_denied (a n : Bool) : divergenceDecision (classify false a n) = .deny := rfl

/-- Claim 18: the three classes are ordered by severity: normalization < structural < syntax. -/
theorem c18_severity_order :
    severity (divergenceDecision .normalization) < severity (divergenceDecision .structural) ∧
      severity (divergenceDecision .structural) < severity (divergenceDecision .syntax) := by
  decide

/-- UTF-8's one-byte branch (code points below 128 are written as themselves); two-byte branch otherwise. -/
def utf8Encode1 (c : ℕ) : List ℕ := if c < 128 then [c] else [0xC0 + c / 64, 0x80 + c % 64]

def encodeAll : List ℕ → List ℕ
  | [] => []
  | c :: cs => utf8Encode1 c ++ encodeAll cs

/-- Claim 19: on ASCII, UTF-8 writes each code point as the same single byte, so decoding returns the input. -/
theorem c19_ascii_fixed : ∀ cs : List ℕ, (∀ c ∈ cs, c < 128) → encodeAll cs = cs
  | [], _ => rfl
  | c :: cs, h => by
      have hc : c < 128 := h c (by simp)
      have ih := c19_ascii_fixed cs (fun d hd => h d (by simp [hd]))
      simp [encodeAll, utf8Encode1, hc, ih]

/-- Claim 19: the stub (NFC, then UTF-8) is the identity on ASCII, given that NFC fixes ASCII (a Unicode fact,
taken as a hypothesis). -/
theorem c19_stub_roundtrip (nfc : List ℕ → List ℕ) (hnfc : ∀ cs, (∀ c ∈ cs, c < 128) → nfc cs = cs)
    (cs : List ℕ) (h : ∀ c ∈ cs, c < 128) : encodeAll (nfc cs) = cs := by
  rw [hnfc cs h, c19_ascii_fixed cs h]

/-! ## Claim 21: the N-predicate container (decision form: existing `aggregate_allow_iff`) -/

def unlocks {X : Type} (preds : List (X → Bool)) (x : X) : Bool := preds.all (fun p => p x)

theorem c21_unlock_iff {X : Type} (preds : List (X → Bool)) (x : X) :
    unlocks preds x = true ↔ ∀ p ∈ preds, p x = true := by
  simp [unlocks]

/-! ## Claim 23: reroute -/

/-- If every reroute rule's replacement is below the allow threshold, a rerouted action is allowed, and what runs
is the replacement. -/
theorem c23_reroute_allows {A : Type} (cls : A → ℕ) (rules : ℕ → Option A) (risk : A → ℝ)
    {t₁ t₂ t₃ : ℝ} (hsafe : ∀ c a', rules c = some a' → risk a' < t₁) (a a' : A)
    (h : rules (cls a) = some a') : gate t₁ t₂ t₃ (risk a') = .allow := by
  simp [gate, hsafe _ _ h]

/-! ## Claim 24: null-space anomaly (`_null_space_anomaly`) -/

def nullAnomaly (ε meanDev : ℝ) : ℝ := max 0 (1 - meanDev / ε)

theorem c24_at_most_one {ε m : ℝ} (hε : 0 < ε) (hm : 0 ≤ m) : nullAnomaly ε m ≤ 1 := by
  unfold nullAnomaly
  exact max_le (by norm_num) (by linarith [div_nonneg hm hε.le])

theorem c24_antitone {ε m₁ m₂ : ℝ} (hε : 0 < ε) (h : m₁ ≤ m₂) : nullAnomaly ε m₂ ≤ nullAnomaly ε m₁ := by
  unfold nullAnomaly
  exact max_le_max le_rfl (by linarith [div_le_div_of_nonneg_right h hε.le])

/-- Claims 1 and 24 together: a request sitting exactly on the session centroid has the LOWEST governance cost
(claim 1, drift 0) and the HIGHEST null-space anomaly (claim 24, every deviation 0). The composite risk must say
how the two are weighed; the claims do not. -/
theorem c24_centroid_tension {R ε : ℝ} (hR : 1 ≤ R) (hε : 0 < ε) :
    (∀ d, 0 ≤ d → harmonicCost R 0 ≤ harmonicCost R d) ∧ nullAnomaly ε 0 = 1 ∧
      ∀ m, 0 ≤ m → nullAnomaly ε m ≤ nullAnomaly ε 0 := by
  refine ⟨fun d hd => harmonicCost_monotone hR le_rfl hd, by simp [nullAnomaly], fun m hm => ?_⟩
  exact c24_antitone hε hm

/-! ## Claim 25: juggling arcs (`selectArcHeight`) -/

def composite (risk inertia : ℝ) : ℝ := 3 / 5 * risk + 2 / 5 * inertia

def arcOf (c : ℝ) : ℕ :=
  if 4 / 5 ≤ c then 7 else if 3 / 5 ≤ c then 5 else if 3 / 10 ≤ c then 3 else if 1 / 10 ≤ c then 2 else 1

theorem arcOf_monotone {x y : ℝ} (h : x ≤ y) : arcOf x ≤ arcOf y := by
  unfold arcOf
  split_ifs <;> first | omega | (exfalso; linarith)

/-- Claim 25: higher-risk tasks get arcs at least as high (inertia fixed), and the same holds for inertia. -/
theorem c25_arc_monotone_risk {r₁ r₂ i : ℝ} (h : r₁ ≤ r₂) : arcOf (composite r₁ i) ≤ arcOf (composite r₂ i) :=
  arcOf_monotone (by unfold composite; linarith)

theorem c25_arc_monotone_inertia {r i₁ i₂ : ℝ} (h : i₁ ≤ i₂) :
    arcOf (composite r i₁) ≤ arcOf (composite r i₂) :=
  arcOf_monotone (by unfold composite; linarith)

/-! ## Claims 26 and 28: token alphabets (each tongue ≃ `Fin 256`: existing `codec_roundtrip`) -/

/-- 16 prefixes × 16 suffixes biject onto 256 byte indices. -/
theorem c26_grid_bijective :
    Function.Bijective (finProdFinEquiv : Fin 16 × Fin 16 ≃ Fin (16 * 16)) :=
  Equiv.bijective _

/-- A separator that occurs in no prefix splits a token uniquely: prefix and suffix are recovered. -/
theorem c26_split_unique {α : Type} (sep : α) :
    ∀ (p₁ p₂ s₁ s₂ : List α), sep ∉ p₁ → sep ∉ p₂ → p₁ ++ sep :: s₁ = p₂ ++ sep :: s₂ →
      p₁ = p₂ ∧ s₁ = s₂
  | [], [], s₁, s₂, _, _, h => ⟨rfl, by simpa using h⟩
  | [], b :: p₂, s₁, s₂, _, h2, h => by
      simp only [List.nil_append, List.cons_append, List.cons.injEq] at h
      exact absurd (by simp [h.1] : sep ∈ b :: p₂) h2
  | a :: p₁, [], s₁, s₂, h1, _, h => by
      simp only [List.nil_append, List.cons_append, List.cons.injEq] at h
      exact absurd (by simp [← h.1] : sep ∈ a :: p₁) h1
  | a :: p₁, b :: p₂, s₁, s₂, h1, h2, h => by
      simp only [List.cons_append, List.cons.injEq] at h
      obtain ⟨hab, h'⟩ := h
      have ih := c26_split_unique sep p₁ p₂ s₁ s₂ (fun hm => h1 (by simp [hm])) (fun hm => h2 (by simp [hm])) h'
      exact ⟨by rw [hab, ih.1], ih.2⟩

/-- A serialized token: axis designator, separator, token. -/
def serialize {α : Type} (axisCode : List α) (sep : α) (tok : List α) : List α := axisCode ++ sep :: tok

/-- Claim 26: the axis of origin is recoverable from a serialized token. -/
theorem c26_axis_recoverable {α : Type} (sep : α) {a₁ a₂ t₁ t₂ : List α} (h1 : sep ∉ a₁) (h2 : sep ∉ a₂)
    (h : serialize a₁ sep t₁ = serialize a₂ sep t₂) : a₁ = a₂ ∧ t₁ = t₂ :=
  c26_split_unique sep a₁ a₂ t₁ t₂ h1 h2 h

/-- Claim 26: serialized vocabularies of distinct axes are pairwise disjoint. -/
theorem c26_vocabularies_disjoint {α : Type} (sep : α) {a₁ a₂ t₁ t₂ : List α} (h1 : sep ∉ a₁)
    (h2 : sep ∉ a₂) (hne : a₁ ≠ a₂) : serialize a₁ sep t₁ ≠ serialize a₂ sep t₂ :=
  fun h => hne (c26_axis_recoverable sep h1 h2 h).1

/-- Claim 28: the same non-empty byte sequence under two distinct axes gives distinct token sequences. -/
theorem c28_same_bytes_distinct {α B : Type} (sep : α) {a₁ a₂ : List α} (h1 : sep ∉ a₁) (h2 : sep ∉ a₂)
    (hne : a₁ ≠ a₂) (tok₁ tok₂ : B → List α) (xs : List B) (hxs : xs ≠ []) :
    xs.map (fun b => serialize a₁ sep (tok₁ b)) ≠ xs.map (fun b => serialize a₂ sep (tok₂ b)) := by
  cases xs with
  | nil => exact absurd rfl hxs
  | cons b bs =>
    intro h
    simp only [List.map_cons, List.cons.injEq] at h
    exact c26_vocabularies_disjoint sep h1 h2 hne h.1

/-! ## Claim 27: six phase offsets `2πk/6` -/

def phaseOffset (k : ℕ) : ℝ := 2 * Real.pi * k / 6

theorem c27_uniform_spacing (k : ℕ) : phaseOffset (k + 1) - phaseOffset k = Real.pi / 3 := by
  unfold phaseOffset; push_cast; ring

theorem c27_full_turn : phaseOffset 6 = 2 * Real.pi := by
  unfold phaseOffset; push_cast; ring

/-! ## The 12-claim draft of 63/961,403 -/

/-- The Poincaré distance argument in one dimension (the formula of claim 2, with `‖·‖` the absolute value). -/
def arg1 (u v : ℝ) : ℝ := 1 + 2 * (u - v) ^ 2 / ((1 - u ^ 2) * (1 - v ^ 2))

/-- Draft claim 3 writes the phase transform as `Q(t)·(a(t) + u)` with a translation vector. Plain addition is not
the Möbius addition `⊕` of the provisional: it changes `d_H` (0 and 1/10 are closer than 1/2 and 6/10, which are the
same pair moved by 1/2), and it can leave the ball (1/2 + 1/2 = 1). -/
theorem d3_plain_translation_breaks_invariance :
    arg1 0 (1 / 10) ≠ arg1 (0 + 1 / 2) (1 / 10 + 1 / 2) ∧ ¬ ((1 : ℝ) / 2 + 1 / 2 < 1) := by
  unfold arg1
  norm_num

/-- Draft claim 4 lifts G by embedding it in a manifold of dimension `d ≥ 4`. Placing the blocks at new coordinates
does not change which transitions exist, so it cannot change whether G has a Hamiltonian path: a lift has to add
transitions or blocks (`PatentAudit.lifted_path_not_legal`). -/
theorem d4_embedding_keeps_edges {V P : Type} (E : V → V → Prop) (_place : V → P) (p : List V) :
    (p.Nodup ∧ (∀ v, v ∈ p) ∧ p.Chain' E) ↔ (p.Nodup ∧ (∀ v, v ∈ p) ∧ p.Chain' E) := Iff.rfl

end Claims

end SCBE.PatentClaims
