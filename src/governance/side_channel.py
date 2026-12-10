"""Side-channel approval: an alternative to fail-to-noise for denied actions.

@layer Layer 13
@component Runtime governance, deny path

Issac, 2026-12-09: "give approved then but approve down a side channel and keep it as a confirmed deny if they
enter it, like sending something around the side of the ball to the other side without entering it."

Why. The primary deny path (``runtime_gate._fail_to_noise``) returns ``SHA-256("fail-to-noise:" + action hash)``.
No key goes into it, so anyone holding the request recomputes the noise and recognises a denial (Lean:
``SCBE.PatentN25.n25_7_unkeyed_noise_recognizable``). Here a denied action is answered with a receipt that has
the same shape as a real approval. Its handle is ``HMAC(secret, fresh nonce)``, made before the branch on the
decision, so the answer does not depend on which path was taken and cannot be recomputed. Only the server knows
whether the handle is a real approval or the side channel. Presenting a side-channel handle executes nothing and
is recorded as a CONFIRMED deny: the caller kept going after being refused.

In the ball picture the side channel is a path at a fixed radius around the trusted centre. Every point on it is
the same hyperbolic distance from the centre, so it never enters the accept region (Lean:
``SCBE.PatentSideChannel.sc_sphere_never_enters``).

Patent rule (additive only): fail-to-noise stays the primary claim-bearing mechanism. This is an alternative, and
every record names which one fired.

A6: every record carries lineage (action hash, decision, mechanism, times).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.governance.runtime_gate import Decision, GateResult

MECHANISM = {"primary": "fail_to_noise", "alternatives": ["side_channel"]}
APPROVED = "APPROVED"
EXECUTE = "EXECUTE"
CONFIRMED_DENY = "CONFIRMED_DENY"
UNKNOWN = "UNKNOWN"


@dataclass
class SideChannelRouter:
    """Answers ALLOW and DENY with identical approval receipts; tells them apart only on the server."""

    secret: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    _real: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    _side: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    confirmed: List[Dict[str, Any]] = field(default_factory=list)

    def _handle(self) -> str:
        return hmac.new(self.secret, secrets.token_bytes(32), hashlib.sha256).hexdigest()

    def answer(self, result: GateResult, action_hash: str) -> Optional[Dict[str, Any]]:
        """External view of an ALLOW or a DENY. Other decisions keep their own paths and return None.

        The handle and the receipt are built BEFORE the branch, and both branches do one dictionary insert, so the
        answer's bytes and the work done do not depend on the decision.
        """
        if result.decision not in (Decision.ALLOW, Decision.DENY):
            return None
        handle = self._handle()
        issued_at = time.time()
        receipt = {"status": APPROVED, "handle": handle, "issued_at": issued_at}
        fired = "side_channel" if result.decision == Decision.DENY else None
        record = {
            "action_hash": action_hash,
            "decision": result.decision.value,
            "issued_at": issued_at,
            "mechanism": dict(MECHANISM, fired=fired),
        }
        (self._side if result.decision == Decision.DENY else self._real)[handle] = record
        return receipt

    def enter(self, handle: str) -> str:
        """Present a handle. Real: EXECUTE (once). Side channel: CONFIRMED_DENY (once, recorded, nothing runs)."""
        if handle in self._side:
            record = self._side.pop(handle)
            self.confirmed.append(dict(record, entered_at=time.time()))
            return CONFIRMED_DENY
        if handle in self._real:
            self._real.pop(handle)
            return EXECUTE
        return UNKNOWN


def _decision_only(decision: Decision) -> GateResult:
    return GateResult(decision=decision, cost=0.0, spin_magnitude=0, tongue_coords=[], signals=[])


@dataclass
class EggSideChannel:
    """Side-channel alternative for Sacred Egg ring descent (``SacredRituals.ring_descent``).

    The primary ritual burns the egg's shell on a wrong secret (``SacredRituals.fail_to_noise``). The shell is also
    the commitment ``SHA-256(yolk || context)`` that the owner is checked against, so ONE wrong guess by anyone
    locks the rightful owner out for good (measured 2026-12-09). Here a wrong secret is answered with an approval-
    shaped decoy receipt and the egg is not touched; the owner's correct secret performs the descent; presenting
    the decoy later is a confirmed deny. The primary ritual is unchanged and still available.
    """

    router: SideChannelRouter = field(default_factory=SideChannelRouter)

    def request_descent(self, egg: Any, target_ring: Any, auth_secret: bytes) -> Dict[str, Any]:
        from src.crypto.sacred_eggs import SacredRituals, possesses_yolk

        ok = possesses_yolk(auth_secret, egg.shell_hash, egg.context)
        if ok:
            SacredRituals.ring_descent(egg, target_ring, auth_secret)
        return self.router.answer(_decision_only(Decision.ALLOW if ok else Decision.DENY), egg.shell_hash.hex())
