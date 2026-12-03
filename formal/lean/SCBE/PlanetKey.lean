import Mathlib.Data.Real.Archimedean
import Mathlib.Algebra.Order.Round
import Mathlib.Algebra.Order.Floor.Ring
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Ring
import Mathlib.Tactic.FieldSimp

/-!
# Planet key: drift-tolerant snapping and nested shells

Statements behind `src/crypto/planet_key.py`, which binds a context vector into an ML-KEM key.

* Code-offset snapping. Enrollment snaps `x` to `k = round (x / g)` and records the offset
  `o = x − k g`. Rederivation snaps `(x' − o)/g`. If `|x' − x| < g/2` it lands on `k`
  (`snap_tolerates_drift`); a drift of one full step lands on `k + 1` (`snap_detects_step`), so the
  check can fail. The code applies this to the octave, then the radius, then each direction component.
* Nested shells. The radius in steps splits as `steps = shell · m + depth` with `0 ≤ depth < m`,
  the split is unique (`planet_split`, `planet_split_unique`), and a farther point never sits in a
  nearer shell (`shell_mono`).

Rounding is half up (`round x = ⌊x + 1/2⌋`), which the Python `snap` reproduces.
-/

namespace SCBE.PlanetKey

/-- **Drift below half a step snaps back to the enrolled grid point.** -/
theorem snap_tolerates_drift {g x x' : ℝ} (hg : 0 < g) (h : |x' - x| < g / 2) :
    round ((x' - (x - round (x / g) * g)) / g) = round (x / g) := by
  have e : (x' - (x - round (x / g) * g)) / g = (x' - x) / g + (round (x / g) : ℝ) := by
    field_simp
    ring
  have ht : |(x' - x) / g| < 1 / 2 := by
    rw [abs_div, abs_of_pos hg, div_lt_iff₀ hg]
    linarith
  obtain ⟨hl, hr⟩ := abs_lt.1 ht
  have h0 : round ((x' - x) / g) = 0 := by
    rw [round_eq, Int.floor_eq_zero_iff]
    constructor <;> linarith
  rw [e, round_add_intCast, h0, zero_add]

/-- **A drift of one full step is caught: it lands on the next grid point.** -/
theorem snap_detects_step {g x : ℝ} (hg : 0 < g) :
    round ((x + g - (x - round (x / g) * g)) / g) = round (x / g) + 1 := by
  have e : (x + g - (x - round (x / g) * g)) / g = 1 + (round (x / g) : ℝ) := by
    field_simp
    ring
  rw [e, round_add_intCast, round_one, add_comm]

/-- **Nested shells:** `steps = shell · m + depth` with `0 ≤ depth < m`. -/
theorem planet_split (k m : ℤ) (hm : 0 < m) :
    k = k / m * m + k % m ∧ 0 ≤ k % m ∧ k % m < m := by
  refine ⟨?_, Int.emod_nonneg k (ne_of_gt hm), Int.emod_lt_of_pos k hm⟩
  rw [mul_comm]
  exact (Int.ediv_add_emod k m).symm

/-- The split is unique: any `shell · m + depth` with `0 ≤ depth < m` is the `divmod` split. -/
theorem planet_split_unique {k m s d : ℤ} (hm : 0 < m) (hk : k = s * m + d) (hd0 : 0 ≤ d)
    (hdm : d < m) : k / m = s ∧ k % m = d := by
  subst hk
  have hq : (s * m + d) / m = s := by
    rw [add_comm, Int.add_mul_ediv_right _ _ (ne_of_gt hm), Int.ediv_eq_zero_of_lt hd0 hdm, zero_add]
  refine ⟨hq, ?_⟩
  have := Int.ediv_add_emod (s * m + d) m
  rw [hq] at this
  linarith

/-- **A farther point never sits in a nearer shell.** -/
theorem shell_mono {k k' m : ℤ} (hm : 0 < m) (h : k ≤ k') : k / m ≤ k' / m :=
  Int.ediv_le_ediv hm h

end SCBE.PlanetKey
