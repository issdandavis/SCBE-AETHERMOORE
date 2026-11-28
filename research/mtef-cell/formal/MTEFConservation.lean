/-!
M-TEF shared-input conservation guard in fixed-point arithmetic.

`em`, `teng`, `pmic`, and `scale` are nonnegative integer rates expressed at
the same scale. This theorem proves the bookkeeping invariant only; it does not
claim that a physical M-TEF device reaches any particular efficiency.
-/

namespace MTEF

def combinedScaled (input em teng pmic : Nat) : Nat :=
  input * (em + teng) * pmic

theorem raw_output_le_input
    (input em teng scale : Nat)
    (hChannels : em + teng <= scale) :
    input * (em + teng) <= input * scale := by
  exact Nat.mul_le_mul_left input hChannels

theorem managed_output_le_input
    (input em teng pmic scale : Nat)
    (hChannels : em + teng <= scale)
    (hPmic : pmic <= scale) :
    combinedScaled input em teng pmic <= input * scale * scale := by
  unfold combinedScaled
  exact Nat.mul_le_mul (Nat.mul_le_mul_left input hChannels) hPmic

end MTEF
