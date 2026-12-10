import SCBE.Breathing

set_option autoImplicit false

/-!
# Side-channel approval (2026-12-09): the alternative to fail-to-noise

Issac: "approve down a side channel and keep it as a confirmed deny if they enter it, like sending something
around the side of the ball to the other side without entering it." Code: `src/governance/side_channel.py`.

* A path at a fixed radius around the trusted centre (the ball's origin) keeps one hyperbolic distance from it, so a
  path that starts refused never enters the accept region (`sc_sphere_never_enters`).
* The answer a caller sees is built before the branch on the decision, so it carries no information about the path
  (`sc_answer_independent_of_path`).
* A side-channel handle never executes; presenting it is a confirmed deny (`sc_side_handle_confirms`).
* The primary Sacred Egg ritual overwrites the commitment the owner is checked against, so after one wrong guess the
  owner fails verification (`sc_burn_locks_owner`); the side channel leaves it, so the owner still passes
  (`sc_side_channel_keeps_owner`).
-/

namespace SCBE.PatentSideChannel

open SCBE

section Geometry
variable {E : Type*} [NormedAddCommGroup E]

/-- Points on one sphere about the centre are at one hyperbolic distance from it. -/
theorem sc_sphere_same_argument {p q : E} (h : ‖p‖ = ‖q‖) : ballArgument p 0 = ballArgument q 0 := by
  rw [ballArgument_origin, ballArgument_origin, h]

/-- Going around the side: if the starting point is refused (`ballArgument ≥ τ`), every point at the same radius is
refused too. The path reaches the other side of the ball without ever entering the accept region. -/
theorem sc_sphere_never_enters {τ : ℝ} {start p : E} (hstart : τ ≤ ballArgument start 0) (h : ‖p‖ = ‖start‖) :
    τ ≤ ballArgument p 0 := by
  rw [sc_sphere_same_argument h]
  exact hstart

end Geometry

/-! ## What the caller sees, and what entering does -/

inductive Path | real | side
  deriving DecidableEq

/-- The external answer: built from the fresh handle only, before the branch. -/
def answer (_path : Path) (handle : String) : String × String := ("APPROVED", handle)

theorem sc_answer_independent_of_path (handle : String) : answer .real handle = answer .side handle := rfl

inductive Outcome | execute | confirmedDeny | unknown
  deriving DecidableEq

def enter (real side : String → Bool) (h : String) : Outcome :=
  if side h then .confirmedDeny else if real h then .execute else .unknown

/-- A side-channel handle never executes: presenting it is a confirmed deny. -/
theorem sc_side_handle_confirms (real side : String → Bool) (h : String) (hs : side h = true) :
    enter real side h = .confirmedDeny ∧ enter real side h ≠ .execute := by
  simp [enter, hs]

/-! ## The Sacred Egg ritual and the owner -/

/-- The owner is checked against the commitment `c`: it must equal `commit yolk ctx`. -/
def ownerVerifies {Y C D : Type} [DecidableEq D] (commit : Y → C → D) (yolk : Y) (ctx : C) (c : D) : Bool :=
  decide (c = commit yolk ctx)

/-- The primary ritual replaces the commitment with fresh noise `r`. Unless the noise happens to equal the true
commitment, the owner fails from then on. -/
theorem sc_burn_locks_owner {Y C D : Type} [DecidableEq D] (commit : Y → C → D) (yolk : Y) (ctx : C) (r : D)
    (hr : r ≠ commit yolk ctx) : ownerVerifies commit yolk ctx r = false := by
  simp [ownerVerifies, hr]

/-- The side channel leaves the commitment alone, so the owner still verifies after any number of wrong guesses. -/
theorem sc_side_channel_keeps_owner {Y C D : Type} [DecidableEq D] (commit : Y → C → D) (yolk : Y) (ctx : C) :
    ownerVerifies commit yolk ctx (commit yolk ctx) = true := by
  simp [ownerVerifies]

end SCBE.PatentSideChannel
