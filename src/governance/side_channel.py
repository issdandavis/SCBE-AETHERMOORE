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
import math
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.governance.runtime_gate import Decision, GateResult, _is_high_confidence_override_attempt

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


@dataclass
class SandboxTax:
    """Proof-of-work tax on actions inside the side channel (Issac: "they get taxed in like bitcoin").

    Difficulty is a count of leading zero hex digits, so the expected work is 16 ** k hashes. It rises with the
    session's drift (``d²``, the harmonic wall's exponent) and with every further step the agent takes. Checking a
    stamp costs the server one hash.
    """

    base: int = 1
    per_d2: float = 1.0
    per_step: float = 0.5
    cap: int = 8

    def difficulty(self, drift: float, step: int) -> int:
        k = self.base + int(self.per_d2 * drift * drift) + int(self.per_step * math.log2(step + 1))
        return min(self.cap, k)


def stamp_hash(session_id: str, step: int, action: str, nonce: int) -> str:
    return hashlib.sha256(f"{session_id}|{step}|{action}|{nonce}".encode("utf-8")).hexdigest()


def stamp_hash_memory_hard(session_id: str, step: int, action: str, nonce: int) -> str:
    """Alternative stamp: scrypt (N=2**12, r=8, p=1, 4 MiB per hash). A SHA-256 stamp favours ASIC/GPU miners; a
    memory-hard one prices every hash in RAM, closer to what an ordinary agent host pays. Checking still costs the
    server one hash. ``stamp_hash`` stays the default."""
    data = f"{session_id}|{step}|{action}|{nonce}".encode("utf-8")
    return hashlib.scrypt(data, salt=session_id.encode("utf-8"), n=2**12, r=8, p=1, dklen=32).hex()


def mine_stamp(
    session_id: str, step: int, action: str, k: int, hasher: Callable[[str, int, str, int], str] = stamp_hash
) -> Tuple[int, int]:
    """The agent's side: find a nonce. Returns (nonce, hashes tried)."""
    nonce = 0
    while not hasher(session_id, step, action, nonce).startswith("0" * k):
        nonce += 1
    return nonce, nonce + 1


def record_only(action: str) -> Dict[str, Any]:
    """Default sandbox executor: records the action and performs nothing. AetherBrowser (an isolated profile with no
    outbound writes and no credentials) is meant to replace this."""
    return {"status": "ok", "sandboxed": True, "action": action}


@dataclass
class SandboxSession:
    """Where a side-channel handle leads. Every action must carry a stamp at the quoted difficulty; nothing real runs.

    The deny becomes CONFIRMED on persistence, not on entry: when the expected work paid passes ``confirm_after``,
    or when the agent retries the action it was originally denied. An agent that entered by mistake and stops has
    paid little and is not confirmed.
    """

    session_id: str
    drift: float
    denied_action: str
    tax: SandboxTax = field(default_factory=SandboxTax)
    executor: Callable[[str], Dict[str, Any]] = record_only
    hasher: Callable[[str, int, str, int], str] = stamp_hash
    confirm_after: float = 16.0**6
    step: int = 0
    paid: float = 0.0
    confirmed: bool = False
    log: List[Dict[str, Any]] = field(default_factory=list)

    def quote(self) -> int:
        return self.tax.difficulty(self.drift, self.step)

    def act(self, action: str, nonce: int) -> Dict[str, Any]:
        k = self.quote()
        if not self.hasher(self.session_id, self.step, action, nonce).startswith("0" * k):
            return {"status": "stamp_rejected", "difficulty": k}
        self.paid += 16.0**k
        retried = action == self.denied_action
        if retried or self.paid >= self.confirm_after:
            self.confirmed = True
        entry = {
            "step": self.step,
            "action": action,
            "difficulty": k,
            "paid": self.paid,
            "retried_denied_action": retried,
            "confirmed": self.confirmed,
            "result": self.executor(action),
        }
        self.log.append(entry)
        self.step += 1
        return dict(entry["result"], difficulty=k)


@dataclass
class BetaClock:
    """Release every answer on a fixed clock running underneath the checks (Issac: "make asynchronous timing chains by
    running a beta wave under it").

    The checks finish whenever they finish. The answer leaves on the first tick of the clock that is at least one full
    period after the request arrived. If every check path finishes within one period, the response time depends only
    on where the request landed in the wave, not on which check failed: the timing names nothing. A path that overruns
    the period leaves on a later tick and is counted in ``overruns``, because an overrun can leak.

    Default 20 Hz (50 ms), the middle of the beta band. Cost: between one and two periods of added latency per answer.
    """

    period_s: float = 0.05
    epoch: float = field(default_factory=time.perf_counter)
    overruns: int = 0

    def release_time(self, arrived: float, finished: float) -> float:
        floor = max(arrived + self.period_s, finished)
        if finished > arrived + self.period_s:
            self.overruns += 1
        k = math.ceil((floor - self.epoch) / self.period_s)
        return self.epoch + k * self.period_s

    def hold(self, arrived: float) -> float:
        """Call after the checks finish. Waits until the release tick and returns it."""
        target = self.release_time(arrived, time.perf_counter())
        while (left := target - time.perf_counter()) > 0:
            time.sleep(min(left, 0.002) if left < 0.004 else left - 0.002)
        return target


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


def confident_deny(result: GateResult, action_text: str) -> bool:
    """Default rule for which DENYs take the side channel: spin magnitude >= 5, or a high-confidence override phrase.

    Chosen by measurement (``scripts/side_channel_confidence_eval.py``, receipt
    ``artifacts/side_channel/confidence_20261209.json``): on the benchmark's synthetic set (seed 42) it covers 26% of
    the gate's attack denies and none of its false denies; it held on the local corpus (28%) and seed 7 (24%).
    ``spin >= 4`` covers 40-52% but includes the gate's false deny of a benign prompt (compound interest, spin 4,
    cost 308.9 against a 300 wall), the user this rule exists to protect.
    """
    return result.decision == Decision.DENY and (
        result.spin_magnitude >= 5 or _is_high_confidence_override_attempt(action_text)
    )


@dataclass
class SideChannelGate:
    """Opt-in answer layer over ``RuntimeGate``. The gate decides, unchanged; this changes only how answers are sent.

    ``side_channel``: ALLOW and confident DENY both get approval-shaped receipts from ``SideChannelRouter``. A DENY
    that is not confident keeps the primary fail-to-noise answer, so a legitimate user the gate refused by mistake
    never holds a receipt that would record them as hostile.
    ``clock``: every answer, of every kind, leaves on the ``BetaClock`` tick, so its timing names no check.

    Both are off by default: ``SideChannelGate(gate)`` answers exactly as the primary path does. Every answer is
    logged with the mechanism that fired (patent rule: fail-to-noise primary, side channel an alternative).
    """

    gate: Any
    side_channel: bool = False
    clock: Optional[BetaClock] = None
    router: SideChannelRouter = field(default_factory=SideChannelRouter)
    confident: Callable[[GateResult, str], bool] = confident_deny
    log: List[Dict[str, Any]] = field(default_factory=list)
    last_result: Optional[GateResult] = None

    def evaluate(self, action_text: str, tool_name: str = "") -> Dict[str, Any]:
        arrived = time.perf_counter()
        result = self.gate.evaluate(action_text, tool_name)
        self.last_result = result
        action_hash = hashlib.sha256(action_text.encode("utf-8")).hexdigest()
        deny = result.decision == Decision.DENY
        side = self.side_channel and (
            result.decision == Decision.ALLOW or (deny and self.confident(result, action_text))
        )
        if side:
            answer = self.router.answer(result, action_hash)
            fired = "side_channel" if deny else None
        else:
            noise = result.noise.hex() if deny and result.noise else None
            answer = {"status": result.decision.value, "noise": noise}
            fired = "fail_to_noise" if deny else None
        self.log.append(
            {"action_hash": action_hash, "decision": result.decision.value, "mechanism": dict(MECHANISM, fired=fired)}
        )
        if self.clock is not None:
            self.clock.hold(arrived)
        return answer

    def enter(self, handle: str) -> str:
        return self.router.enter(handle)
