import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Data.List.Permutation
import Mathlib.Data.Fintype.Pigeonhole
import Mathlib.Tactic.Linarith

set_option autoImplicit false

/-!
# Adversarial audit of provisional 63/961,403 (2026-12-09)

Each section takes one mechanism of the provisional at its strongest reading and proves, for the
formulas exactly as written, either the property the text claims or a precise statement of where the
claim fails. Nothing here changes a claim-bearing mechanism: the companion report proposes additive
alternatives that sit beside each primary mechanism.

* `accepts_mono_of_one_le`, `loosens_strictly`: PBHG. With breathing (which multiplies the distance
  from the trusted centre by exactly `b`, `SCBE.breathing_scales_distance` in `Breathing.lean`) and
  the moving threshold `base * exp b` (III.2.2), raising `b` above 1 LOOSENS the gate. The text says a
  rising `b` "tightens trust criteria".
* `dirac_holds_but_no_directed_path`, `straight_line_fails_dirac_has_path`: TLCFI, III.3.2. Dirac's and
  Ore's theorems are about undirected graphs; a control-flow graph is directed.
* `lifted_path_not_legal`, `switch_has_no_ham_path`: TLCFI, III.3.3. If the program's graph has no
  Hamiltonian path, the Hamiltonian path of any lifted graph is not a legal control-flow path.
* `stateOnly_blind`, `hijack_same_alarm`: TLCFI, III.3.5. A deviation computed from the current state
  alone gives a reordered (hijacked) trace the same verdict as the legal one.
* `shortCircuitWork_names_stage`: fail-to-noise. A pipeline that stops at the first failing check
  (`src/api/orderedRejection.ts`) does work equal to the index of that check, so timing names it.
* `no_cycle`, `converges`: Innovation 4 (positive): a strict discrete Lyapunov function rules out
  oscillation; on a finite state space every run settles. Applied to Innovation 3, it says the
  Hopfield "convergence failure" signal never fires, for authentic and forged requests alike.
-/

namespace SCBE.PatentAudit

/-! ## 1. PBHG: breathing plus the moving threshold -/

/-- Acceptance at breathing level `b` of a request at distance `d` from the trusted centre before
breathing: breathing multiplies the distance by `b`, the threshold is `base * exp b`. -/
def accepts (base b d : ℝ) : Prop := b * d < base * Real.exp b

theorem key_le {b₁ b₂ : ℝ} (h1 : 1 ≤ b₁) (h12 : b₁ ≤ b₂) :
    b₂ * Real.exp b₁ ≤ b₁ * Real.exp b₂ := by
  have he : Real.exp b₂ = Real.exp b₁ * Real.exp (b₂ - b₁) := by
    rw [← Real.exp_add]; congr 1; ring
  have hx := Real.add_one_le_exp (b₂ - b₁)
  have hb : (0 : ℝ) ≤ b₁ := by linarith
  have h3 : b₂ ≤ b₁ * Real.exp (b₂ - b₁) := by
    nlinarith [mul_nonneg (sub_nonneg.mpr h1) (sub_nonneg.mpr h12), mul_le_mul_of_nonneg_left hx hb]
  rw [he]
  calc b₂ * Real.exp b₁ ≤ (b₁ * Real.exp (b₂ - b₁)) * Real.exp b₁ :=
        mul_le_mul_of_nonneg_right h3 (Real.exp_pos b₁).le
    _ = b₁ * (Real.exp b₁ * Real.exp (b₂ - b₁)) := by ring

theorem key_lt {b₁ b₂ : ℝ} (h1 : 1 ≤ b₁) (h12 : b₁ < b₂) :
    b₂ * Real.exp b₁ < b₁ * Real.exp b₂ := by
  have he : Real.exp b₂ = Real.exp b₁ * Real.exp (b₂ - b₁) := by
    rw [← Real.exp_add]; congr 1; ring
  have hx := Real.add_one_lt_exp (by linarith : b₂ - b₁ ≠ 0)
  have hb : (0 : ℝ) < b₁ := by linarith
  have h3 : b₂ < b₁ * Real.exp (b₂ - b₁) := by
    nlinarith [mul_nonneg (sub_nonneg.mpr h1) (sub_nonneg.mpr h12.le), mul_lt_mul_of_pos_left hx hb]
  rw [he]
  calc b₂ * Real.exp b₁ < (b₁ * Real.exp (b₂ - b₁)) * Real.exp b₁ :=
        mul_lt_mul_of_pos_right h3 (Real.exp_pos b₁)
    _ = b₁ * (Real.exp b₁ * Real.exp (b₂ - b₁)) := by ring

/-- For `1 ≤ b₁ ≤ b₂`, whatever the gate accepted at the lower threat level it still accepts at the
higher one: in the regime the text calls "threat rising", the gate never tightens. Scope: the trusted
centre at the origin, the setting of `breathing_scales_distance`. Off the origin the fidelity review
(2026-12-09) found the picture mixed for small steps in `b`; see the report. -/
theorem accepts_mono_of_one_le {base b₁ b₂ d : ℝ} (hbase : 0 < base) (h1 : 1 ≤ b₁) (h12 : b₁ ≤ b₂)
    (h : accepts base b₁ d) : accepts base b₂ d := by
  unfold accepts at *
  have hb1 : 0 < b₁ := by linarith
  have hb2 : 0 < b₂ := by linarith
  have k := key_le h1 h12
  have : b₁ * (b₂ * d) < b₁ * (base * Real.exp b₂) := by
    calc b₁ * (b₂ * d) = b₂ * (b₁ * d) := by ring
      _ < b₂ * (base * Real.exp b₁) := mul_lt_mul_of_pos_left h hb2
      _ = base * (b₂ * Real.exp b₁) := by ring
      _ ≤ base * (b₁ * Real.exp b₂) := mul_le_mul_of_nonneg_left k hbase.le
      _ = b₁ * (base * Real.exp b₂) := by ring
  exact lt_of_mul_lt_mul_left this hb1.le

/-- And strictly: for every `1 ≤ b₁ < b₂` some request refused at `b₁` is accepted at `b₂` (trusted
centre at the origin; off the origin the fidelity review found a loosened request in every case tried). -/
theorem loosens_strictly {base b₁ b₂ : ℝ} (hbase : 0 < base) (h1 : 1 ≤ b₁) (h12 : b₁ < b₂) :
    ∃ d, 0 < d ∧ ¬ accepts base b₁ d ∧ accepts base b₂ d := by
  have hb1 : 0 < b₁ := by linarith
  have hne : b₁ ≠ 0 := hb1.ne'
  refine ⟨base * Real.exp b₁ / b₁, by positivity, ?_, ?_⟩
  · unfold accepts
    have : b₁ * (base * Real.exp b₁ / b₁) = base * Real.exp b₁ := by field_simp
    rw [this]
    exact lt_irrefl _
  · unfold accepts
    have k := mul_lt_mul_of_pos_left (key_lt h1 h12) hbase
    rw [show b₂ * (base * Real.exp b₁ / b₁) = (base * (b₂ * Real.exp b₁)) / b₁ by ring,
      div_lt_iff₀ hb1]
    linarith

/-- The additive alternative: hold the threshold at `base` and let breathing move only the points
(what the TypeScript kernel does, per PATENT_VS_CODE_20261203 row 6). -/
def acceptsFixed (base b d : ℝ) : Prop := b * d < base

/-- With a fixed threshold, raising `b` tightens, as the text intends: whatever is accepted at the
higher level was accepted at every lower level, for any distance `d ≥ 0`. -/
theorem fixed_threshold_tightens {base b₁ b₂ d : ℝ} (hd : 0 ≤ d) (h12 : b₁ ≤ b₂)
    (h : acceptsFixed base b₂ d) : acceptsFixed base b₁ d := by
  unfold acceptsFixed at *
  nlinarith [mul_le_mul_of_nonneg_right h12 hd]

/-- And strictly: for `0 < b₁ < b₂` some request accepted at `b₁` is refused at `b₂`. -/
theorem fixed_threshold_tightens_strictly {base b₁ b₂ : ℝ} (hbase : 0 < base) (hb1 : 0 < b₁)
    (h12 : b₁ < b₂) : ∃ d, 0 < d ∧ acceptsFixed base b₁ d ∧ ¬ acceptsFixed base b₂ d := by
  have hb2 : 0 < b₂ := by linarith
  refine ⟨base / b₂, by positivity, ?_, ?_⟩
  · unfold acceptsFixed
    rw [show b₁ * (base / b₂) = base * (b₁ / b₂) by ring]
    have : b₁ / b₂ < 1 := (div_lt_one hb2).2 h12
    nlinarith
  · unfold acceptsFixed
    rw [show b₂ * (base / b₂) = base by field_simp]
    exact lt_irrefl _

/-! ## 2. TLCFI: Hamiltonian tests on a directed control-flow graph -/

/-- A directed Hamiltonian path: every block exactly once, each step an edge of `E`. -/
def IsHamPath {V : Type} (E : V → V → Prop) (p : List V) : Prop :=
  p.Nodup ∧ (∀ v, v ∈ p) ∧ p.Chain' E

/-- To show a finite graph has no Hamiltonian path it is enough to check every ordering. -/
theorem no_ham_of_perms {V : Type} (E : V → V → Prop) (all : List V) (hall : all.Nodup)
    (hcov : ∀ v, v ∈ all) (h : ∀ p ∈ all.permutations, ¬ p.Chain' E) :
    ∀ p, ¬ IsHamPath E p := by
  intro p ⟨hnd, hcv, hch⟩
  have hperm : p.Perm all :=
    (List.perm_ext_iff_of_nodup hnd hall).2 (fun x => ⟨fun _ => hcov x, fun _ => hcv x⟩)
  exact h p (List.mem_permutations.2 hperm) hch

inductive B4 | a | b | c | d
  deriving DecidableEq

open B4

def allB4 : List B4 := [a, b, c, d]

theorem allB4_nodup : allB4.Nodup := by decide

theorem mem_allB4 (v : B4) : v ∈ allB4 := by cases v <;> decide

/-- On four blocks a Hamiltonian path is a 4-tuple of blocks, so checking all 4^4 tuples is complete. -/
theorem no_ham_of_quads (E : B4 → B4 → Prop)
    (h : ∀ w ∈ allB4, ∀ x ∈ allB4, ∀ y ∈ allB4, ∀ z ∈ allB4, ¬ [w, x, y, z].Chain' E) :
    ∀ p, ¬ IsHamPath E p := by
  intro p ⟨hnd, hcv, hch⟩
  have hperm : p.Perm allB4 :=
    (List.perm_ext_iff_of_nodup hnd allB4_nodup).2 (fun v => ⟨fun _ => mem_allB4 v, fun _ => hcv v⟩)
  have hlen : p.length = 4 := hperm.length_eq
  rcases p with _ | ⟨w, _ | ⟨x, _ | ⟨y, _ | ⟨z, _ | ⟨u, rest⟩⟩⟩⟩⟩ <;> simp at hlen
  exact h w (mem_allB4 w) x (mem_allB4 x) y (mem_allB4 y) z (mem_allB4 z) hch

/-- Undirected degree of `v` (neighbours by an edge in either direction), as Dirac counts it. -/
def udeg (E : B4 → B4 → Bool) (v : B4) : Nat :=
  (allB4.filter (fun w => w != v && (E v w || E w v))).length

/-- A four-cycle with two entries `a`, `c` and two exits `b`, `d`: a → b, c → b, c → d, a → d. -/
def twoEntry : B4 → B4 → Bool
  | a, b => true | c, b => true | c, d => true | a, d => true | _, _ => false

/-- Dirac's hypothesis holds (every block has degree `≥ n / 2 = 2`), and the undirected path
a - b - c - d exists, yet the directed graph has no Hamiltonian path. III.3.2 applies
Dirac's result to the directed graph G of III.3.1. Scope: degree read as undirected (or in + out)
degree. Under a directed criterion such as Ghouila-Houri the hypothesis fails here, and the sentence
is then true; the finding is that the undirected test is the wrong test for G. -/
theorem dirac_holds_but_no_directed_path :
    (∀ v, 2 ≤ udeg twoEntry v) ∧ ∀ p, ¬ IsHamPath (fun x y => twoEntry x y = true) p := by
  refine ⟨by intro v; cases v <;> decide, ?_⟩
  exact no_ham_of_quads _ (by decide)

/-- The most common graph of all, straight-line code a → b → c → d: Dirac fails (end blocks have
degree 1 < 2), Ore fails (non-adjacent a, c: 1 + 2 < 4), and it has a Hamiltonian path. Scope: a
Hamiltonian PATH, which is what III.3.2 says CFI wants; it has no Hamiltonian cycle, which is what
Dirac and Ore conclude. "Likely" is a heuristic; one graph shows the test is uninformative here. -/
def straight : B4 → B4 → Bool
  | a, b => true | b, c => true | c, d => true | _, _ => false

theorem straight_line_fails_dirac_has_path :
    udeg straight a < 2 ∧ udeg straight a + udeg straight c < 4 ∧
      IsHamPath (fun x y => straight x y = true) [a, b, c, d] := by
  refine ⟨by decide, by decide, by decide, mem_allB4, by decide⟩

/-- III.3.3: if the program's graph `E` has no Hamiltonian path, then a Hamiltonian path of ANY
lifted or augmented graph `E'` on the same blocks is not a legal control-flow path of the program:
somewhere it steps along a transition the program does not have. Scope: the same block set. With
added waypoint vertices the same holds for the order in which the path visits the original blocks;
that projection step is not formalised here. -/
theorem lifted_path_not_legal {V : Type} (E E' : V → V → Prop) (hnone : ∀ p, ¬ IsHamPath E p)
    (p : List V) (hp : IsHamPath E' p) : ¬ p.Chain' E :=
  fun h => hnone p ⟨hp.1, hp.2.1, h⟩

/-- A switch: block `a` branches to three arms `b`, `c`, `d` that each return. Bipartite (III.3.3's
own example of an obstacle); no Hamiltonian path; so any lifted path jumps from one arm into another. -/
def switch3 : B4 → B4 → Bool
  | a, b => true | a, c => true | a, d => true | _, _ => false

theorem switch_has_no_ham_path : ∀ p, ¬ IsHamPath (fun x y => switch3 x y = true) p :=
  no_ham_of_quads _ (by decide)

/-- III.3.5: an alarm that fires when some visited state deviates from the principal curve, where
the deviation is a function of the state alone (the runtime instruction pointer's embedding). -/
def alarm {V : Type} (dev : V → ℝ) (δ : ℝ) (trace : List V) : Prop := ∃ v ∈ trace, δ < dev v

/-- Such an alarm gives the same verdict to any two traces that visit the same blocks, whatever
order they visit them in and whichever edges they use. -/
theorem stateOnly_blind {V : Type} (dev : V → ℝ) (δ : ℝ) (t₁ t₂ : List V)
    (h : ∀ v, v ∈ t₁ ↔ v ∈ t₂) : alarm dev δ t₁ ↔ alarm dev δ t₂ := by
  unfold alarm
  constructor
  · rintro ⟨v, hv, hd⟩; exact ⟨v, (h v).1 hv, hd⟩
  · rintro ⟨v, hv, hd⟩; exact ⟨v, (h v).2 hv, hd⟩

/-- Return-oriented programming in miniature, on straight-line code: the hijacked trace a, c, b, d
reuses only legal blocks, in an illegal order. For EVERY deviation function and threshold, if the
legal run raises no alarm (no false positive), the hijack raises none; the edge check separates them. -/
theorem hijack_same_alarm (dev : B4 → ℝ) (δ : ℝ) (hlegal : ¬ alarm dev δ [a, b, c, d]) :
    ¬ alarm dev δ [a, c, b, d] ∧
      [a, b, c, d].Chain' (fun x y => straight x y = true) ∧
      ¬ [a, c, b, d].Chain' (fun x y => straight x y = true) := by
  refine ⟨?_, by decide, by decide⟩
  rw [stateOnly_blind dev δ [a, c, b, d] [a, b, c, d] (by intro v; cases v <;> decide)]
  exact hlegal

/-! ## 3. Fail-to-noise: an ordered pipeline that stops at the first failure -/

/-- Checks run in order; each costs one unit; the pipeline stops at the first `false`. -/
def shortCircuitWork : List Bool → Nat
  | [] => 0
  | true :: rest => 1 + shortCircuitWork rest
  | false :: _ => 1

/-- Failing first at stage `i` costs exactly `i + 1` units, whatever comes after: the time to the
noise names the stage that failed (timestamp, replay, nonce, context, trust, policy). Scope: a unit
cost per stage. Measured locally (fidelity review) the real stages fall into three timing groups. -/
theorem shortCircuitWork_names_stage (i : Nat) (rest : List Bool) :
    shortCircuitWork (List.replicate i true ++ false :: rest) = i + 1 := by
  induction i with
  | zero => rfl
  | succ n ih => simp [List.replicate_succ, shortCircuitWork, ih]; omega

/-- Two requests rejected at different stages take different amounts of work. -/
theorem shortCircuit_distinguishes {i j : Nat} (hij : i ≠ j) (r s : List Bool) :
    shortCircuitWork (List.replicate i true ++ false :: r) ≠
      shortCircuitWork (List.replicate j true ++ false :: s) := by
  rw [shortCircuitWork_names_stage, shortCircuitWork_names_stage]; omega

/-- A pipeline that runs every check and then combines does the same work for every request of the
same shape: it carries no stage information in its timing (at this cost model). -/
def fullWork (checks : List Bool) : Nat := checks.length

theorem fullWork_constant (r s : List Bool) (h : r.length = s.length) : fullWork r = fullWork s := h

/-! ## 4. Innovation 4 (and 3): strict discrete Lyapunov functions -/

theorem step_le {X : Type} (f : X → X) (V : X → ℝ) (hV : ∀ x, f x ≠ x → V (f x) < V x) (y : X) :
    V (f y) ≤ V y := by
  by_cases h : f y = y
  · rw [h]
  · exact (hV y h).le

theorem orbit_le {X : Type} (f : X → X) (V : X → ℝ) (hV : ∀ x, f x ≠ x → V (f x) < V x) (y : X) :
    ∀ k, V (f^[k] y) ≤ V y
  | 0 => le_rfl
  | k + 1 => by
      rw [Function.iterate_succ_apply']
      exact (step_le f V hV _).trans (orbit_le f V hV y k)

/-- No oscillation: if every move strictly lowers `V`, a state that comes back is a fixed point. -/
theorem no_cycle {X : Type} (f : X → X) (V : X → ℝ) (hV : ∀ x, f x ≠ x → V (f x) < V x)
    (x : X) (n : Nat) (hn : f^[n + 1] x = x) : f x = x := by
  by_contra hne
  have h1 := hV x hne
  have h2 := orbit_le f V hV (f x) n
  have hback : f^[n] (f x) = x := by rw [← Function.iterate_succ_apply]; exact hn
  rw [hback] at h2
  linarith

/-- On a finite state space every run settles at a fixed point. For Innovation 3, narrowly: IF the
network updates one unit at a time with symmetric weights and zero self-weights, and has no step
budget (none of which the text states), Hopfield's energy meets `hV` (classical, assumed here, not
proved) and every request converges, authentic or forged. With synchronous updates 2-cycles occur
(fidelity review: 2,464 of 3,000 random symmetric 12-unit nets), so the signal then fires for a
reason unrelated to authenticity. The residual-energy half of the signal is not affected. -/
theorem converges {X : Type} [Finite X] (f : X → X) (V : X → ℝ)
    (hV : ∀ x, f x ≠ x → V (f x) < V x) (x : X) : ∃ n, f (f^[n] x) = f^[n] x := by
  by_contra hcon
  push_neg at hcon
  obtain ⟨i, j, hij, heq⟩ := Finite.exists_ne_map_eq_of_infinite (fun n : Nat => f^[n] x)
  rcases lt_or_gt_of_ne hij with hlt | hgt
  · obtain ⟨m, rfl⟩ : ∃ m, j = m + 1 + i := ⟨j - i - 1, by omega⟩
    rw [Function.iterate_add_apply] at heq
    exact hcon i (no_cycle f V hV (f^[i] x) m heq.symm)
  · obtain ⟨m, rfl⟩ : ∃ m, i = m + 1 + j := ⟨i - j - 1, by omega⟩
    rw [Function.iterate_add_apply] at heq
    exact hcon j (no_cycle f V hV (f^[j] x) m heq)

end SCBE.PatentAudit
