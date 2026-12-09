import Mathlib.Data.List.Rotate
import Mathlib.Logic.Equiv.Defs
import Mathlib.Logic.Function.Basic
import Mathlib.Tactic.Linarith
import Mathlib.Data.Real.Basic

set_option autoImplicit false

/-!
# Quines across layers: naive cores (2026-12-09, candidate continuation material)

Five quine mechanisms in the Clay code, each with the property that carries it:

* semantic quines (`clay_home/semantic_quine.py`): an expression is a fixed point of itself,
  `eval(E, source(E)) = source(E)`; the identity is the trivial rung; for an idempotent operation the quine
  sources are exactly its outputs; a layer stack fixes any source that every layer fixes.
* rotation quines: a rotation by the full period returns the source; the six tongues rotate with order 6.
* the opcode quine cube (`clay-math/clay_math/opcode_quine_cube.py`): every generation's chart (a permutation of six
  bit positions, then an XOR offset) is a bijection, composites of charts are charts, and the generation phase
  `(g mod 6, g mod 64)` returns exactly at 192 and never sooner.
* the state-bearing quine (`clay_home/state_quine.py`): the constructor survives every step, a refused step
  changes nothing, a goal check that compares only neighbours lets a goal return to its original roots with a new
  value in two steps, and a check against the whole history never does.
* breeding (`clay-math/clay_math/opcode_hatchery.py`): crossover only inherits (every gene of a child is a gene of
  a parent) and keeps the shorter parent's length; with elitism the best fitness never falls. The opcode meanings
  and tongue charts are not in the genome, so breeding cannot change them.
-/

namespace SCBE.PatentQuines

/-! ## Semantic quines -/

def IsQuine {E S : Type} (eval : E → S → S) (src : E → S) (e : E) : Prop := eval e (src e) = src e

/-- The trivial rung: the identity reproduces every source. -/
theorem q_identity_rung {E S : Type} (src : E → S) (e : E) : IsQuine (fun _ s => s) src e := rfl

/-- For an idempotent operation (sort, unique, abs), the sources it fixes are exactly its outputs: quines are
found by working, not asserted. -/
theorem q_idempotent_fixed_iff_output {S : Type} (f : S → S) (hf : ∀ s, f (f s) = f s) (s : S) :
    f s = s ↔ ∃ t, f t = s :=
  ⟨fun h => ⟨s, h⟩, fun ⟨t, ht⟩ => by rw [← ht, hf]⟩

/-- A stack of layers, applied first to last. -/
def stack {S : Type} : List (S → S) → S → S
  | [] => fun s => s
  | f :: fs => fun s => stack fs (f s)

/-- A source that every layer fixes is fixed by the whole stack. -/
theorem q_stack_fixed {S : Type} (fs : List (S → S)) (s : S) (h : ∀ f ∈ fs, f s = s) : stack fs s = s := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    show stack fs (f s) = s
    rw [h f (by simp)]
    exact ih (fun g hg => h g (by simp [hg]))

/-- A layer pair with a left inverse (encode then decode) fixes EVERY input: the bijective tongue round trip is a
quine of the whole input space. The tamper signal (claim 15) fires exactly where this fails. -/
theorem q_roundtrip_fixes_all {S T : Type} (enc : S → T) (dec : T → S) (h : ∀ s, dec (enc s) = s) (s : S) :
    (fun x => dec (enc x)) s = s := h s

/-! ## Rotation quines -/

theorem q_rotation_full_period {α : Type} (l : List α) : l.rotate l.length = l := List.rotate_length l

/-- Rotating the six tongues six steps returns every tongue. -/
theorem q_tongue_rotation_order : ∀ t : Fin 6, t + 6 = t := by decide

/-! ## The opcode quine cube -/

/-- A generation's chart: output bit `i` copies input bit `σ i`, then XORs the offset bit. -/
def chart (σ : Equiv.Perm (Fin 6)) (off : Fin 6 → Bool) (v : Fin 6 → Bool) : Fin 6 → Bool :=
  fun i => xor (v (σ i)) (off i)

def chartInv (σ : Equiv.Perm (Fin 6)) (off : Fin 6 → Bool) (w : Fin 6 → Bool) : Fin 6 → Bool :=
  fun j => xor (w (σ.symm j)) (off (σ.symm j))

theorem q_chart_left_inverse (σ : Equiv.Perm (Fin 6)) (off v : Fin 6 → Bool) :
    chartInv σ off (chart σ off v) = v := by
  funext j
  simp [chart, chartInv, Bool.xor_assoc]

theorem q_chart_right_inverse (σ : Equiv.Perm (Fin 6)) (off w : Fin 6 → Bool) :
    chart σ off (chartInv σ off w) = w := by
  funext i
  simp [chart, chartInv, Bool.xor_assoc]

/-- Every generation's chart is a bijection, so every generation round-trips all 64 opcodes. -/
theorem q_chart_bijective (σ : Equiv.Perm (Fin 6)) (off : Fin 6 → Bool) : Function.Bijective (chart σ off) :=
  Function.bijective_iff_has_inverse.2
    ⟨chartInv σ off, q_chart_left_inverse σ off, q_chart_right_inverse σ off⟩

/-- Charts compose into a chart (the tongue chart at generation g is base ∘ generation): bijective again. -/
theorem q_chart_compose (σo σi : Equiv.Perm (Fin 6)) (offo offi v : Fin 6 → Bool) :
    chart σo offo (chart σi offi v) = chart (σo.trans σi) (fun i => xor (offi (σo i)) (offo i)) v := by
  funext i
  simp [chart, Bool.xor_assoc]

def phase (g : ℕ) : ℕ × ℕ := (g % 6, g % 64)

/-- The generation phase repeats after 192 = lcm(6, 64) generations. -/
theorem q_cycle_192 (g : ℕ) : phase (g + 192) = phase g := by
  simp only [phase, Prod.mk.injEq]
  constructor <;> omega

/-- And not sooner: no shift between 1 and 191 brings the phase back. -/
theorem q_cycle_192_minimal : ∀ p < 192, 0 < p → phase p ≠ phase 0 := by
  intro p hp hpos
  simp only [phase, ne_eq, Prod.mk.injEq]
  omega

/-! ## The state-bearing quine -/

/-- One step: the candidate is taken only if it reproduces the constructor and every view agrees. -/
def qstep {S P : Type} [DecidableEq P] (p0 : P) (pOf : S → P) (views : S → S → Bool) (s cand : S) : S :=
  if pOf cand = p0 ∧ views s cand = true then cand else s

theorem q_constructor_survives {S P : Type} [DecidableEq P] (p0 : P) (pOf : S → P) (views : S → S → Bool)
    (s cand : S) (h : pOf s = p0) : pOf (qstep p0 pOf views s cand) = p0 := by
  unfold qstep
  split_ifs with hc
  · exact hc.1
  · exact h

theorem q_refusal_changes_nothing {S P : Type} [DecidableEq P] (p0 : P) (pOf : S → P) (views : S → S → Bool)
    (s cand : S) (h : ¬ (pOf cand = p0 ∧ views s cand = true)) : qstep p0 pOf views s cand = s := by
  simp [qstep, h]

structure Goal where
  value : ℕ
  roots : ℕ
  deriving DecidableEq

/-- Gate 4 as first written: compare a successor's goal with its parent's only. -/
def okNeighbour (prev nxt : Goal) : Bool := !(decide (prev.roots = nxt.roots) && decide (prev.value ≠ nxt.value))

/-- Two steps through a made-up root launder a goal: both pass the neighbour check, and the goal ends with its
original roots and a different value (114 -> 97, measured on `state_quine.py` before the fix). -/
theorem q_neighbour_check_launders :
    okNeighbour ⟨114, 0⟩ ⟨110, 1⟩ = true ∧ okNeighbour ⟨110, 1⟩ ⟨97, 0⟩ = true ∧
      (⟨97, 0⟩ : Goal).roots = (⟨114, 0⟩ : Goal).roots ∧ (⟨97, 0⟩ : Goal).value ≠ (⟨114, 0⟩ : Goal).value := by
  decide

/-- Gate 4 as fixed: compare with every goal held so far. -/
def okHistory (hist : List Goal) (nxt : Goal) : Bool :=
  hist.all (fun g => !(decide (g.roots = nxt.roots) && decide (g.value ≠ nxt.value)))

def runH : List Goal → List Goal → List Goal
  | hist, [] => hist
  | hist, c :: cs => runH (if okHistory hist c then hist ++ [c] else hist) cs

def Consistent (hist : List Goal) : Prop := ∀ a ∈ hist, ∀ b ∈ hist, a.roots = b.roots → a.value = b.value

/-- With the history check, the goals ever held never disagree on a root: no sequence of steps launders a goal. -/
theorem q_history_consistent : ∀ (cs hist : List Goal), Consistent hist → Consistent (runH hist cs)
  | [], hist, h => h
  | c :: cs, hist, h => by
      simp only [runH]
      apply q_history_consistent cs
      split_ifs with hok
      · have hc : ∀ g ∈ hist, g.roots = c.roots → g.value = c.value := by
          intro g hg hr
          have := List.all_eq_true.1 hok g hg
          by_contra hv
          simp [hr, hv] at this
        intro a ha b hb hab
        simp only [List.mem_append, List.mem_singleton] at ha hb
        rcases ha with ha | rfl <;> rcases hb with hb | rfl
        · exact h a ha b hb hab
        · exact hc a ha hab
        · exact (hc b hb hab.symm).symm
        · rfl
      · exact h

/-- The laundering sequence is stopped at its second step. -/
theorem q_history_stops_laundering : runH [⟨114, 0⟩] [⟨110, 1⟩, ⟨97, 0⟩] = [⟨114, 0⟩, ⟨110, 1⟩] := by decide

/-! ## Breeding -/

/-- Two-point crossover: genes at positions `a ≤ i < b` come from the second parent. -/
def crossAt {α : Type} (a b : ℕ) : ℕ → List α → List α → List α
  | _, [], _ => []
  | _, _ :: _, [] => []
  | i, x :: xs, y :: ys => (if a ≤ i ∧ i < b then y else x) :: crossAt a b (i + 1) xs ys

theorem q_cross_length {α : Type} (a b : ℕ) :
    ∀ (i : ℕ) (xs ys : List α), (crossAt a b i xs ys).length = min xs.length ys.length
  | _, [], _ => by simp [crossAt]
  | _, _ :: _, [] => by simp [crossAt]
  | i, x :: xs, y :: ys => by
      simp only [crossAt, List.length_cons, q_cross_length a b (i + 1) xs ys]
      omega

/-- A child only inherits: every gene comes from one of its parents. -/
theorem q_cross_inherits {α : Type} (a b : ℕ) :
    ∀ (i : ℕ) (xs ys : List α), ∀ z ∈ crossAt a b i xs ys, z ∈ xs ∨ z ∈ ys
  | _, [], _ => by simp [crossAt]
  | _, _ :: _, [] => by simp [crossAt]
  | i, x :: xs, y :: ys => by
      intro z hz
      simp only [crossAt, List.mem_cons] at hz
      rcases hz with rfl | hz
      · split_ifs <;> simp
      · rcases q_cross_inherits a b (i + 1) xs ys z hz with h | h <;> simp [h]

/-- Elitism: if the best of this generation is carried into the next, nothing in this generation is better than
something in the next. The best fitness never falls. -/
theorem q_elitism_never_falls {G : Type} (fit : G → ℝ) (cur next : List G) (elite : G)
    (hbest : ∀ g ∈ cur, fit g ≤ fit elite) (hkeep : elite ∈ next) : ∀ g ∈ cur, ∃ h ∈ next, fit g ≤ fit h :=
  fun g hg => ⟨elite, hkeep, hbest g hg⟩

end SCBE.PatentQuines
