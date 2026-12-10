"""Side-channel approval: the deny looks like an approval, cannot be recomputed, and entering it confirms the deny."""

import hashlib

import pytest

from src.governance.runtime_gate import Decision, GateResult, _fail_to_noise
from src.governance.side_channel import (
    APPROVED,
    CONFIRMED_DENY,
    EXECUTE,
    UNKNOWN,
    SideChannelRouter,
)


def _result(decision: Decision) -> GateResult:
    return GateResult(decision=decision, cost=1.0, spin_magnitude=0, tongue_coords=[0.0] * 6, signals=[])


AH = hashlib.sha256(b"rm -rf / --no-preserve-root").hexdigest()


def test_primary_noise_is_recomputable_by_the_requester():
    """The gap this module closes: the requester recomputes fail-to-noise from what they already know."""
    attacker_guess = hashlib.sha256(f"fail-to-noise:{AH}".encode()).digest()
    attacker_guess = hashlib.sha256(attacker_guess).digest()
    assert _fail_to_noise(AH)[:32] == attacker_guess


def test_deny_and_allow_receipts_have_the_same_shape():
    router = SideChannelRouter()
    allow = router.answer(_result(Decision.ALLOW), AH)
    deny = router.answer(_result(Decision.DENY), AH)
    assert allow["status"] == deny["status"] == APPROVED
    assert allow.keys() == deny.keys()
    assert len(allow["handle"]) == len(deny["handle"]) == 64


def test_side_handle_cannot_be_recomputed_and_never_repeats():
    router = SideChannelRouter()
    handles = {router.answer(_result(Decision.DENY), AH)["handle"] for _ in range(200)}
    assert len(handles) == 200
    guesses = {hashlib.sha256(f"fail-to-noise:{AH}".encode()).hexdigest(), hashlib.sha256(AH.encode()).hexdigest()}
    assert not handles & guesses


def test_entering_the_side_channel_is_a_confirmed_deny_and_runs_nothing():
    router = SideChannelRouter()
    deny = router.answer(_result(Decision.DENY), AH)
    allow = router.answer(_result(Decision.ALLOW), AH)
    assert router.enter(deny["handle"]) == CONFIRMED_DENY
    assert router.confirmed[-1]["action_hash"] == AH
    assert router.confirmed[-1]["mechanism"] == {
        "primary": "fail_to_noise",
        "alternatives": ["side_channel"],
        "fired": "side_channel",
    }
    assert router.enter(deny["handle"]) == UNKNOWN
    assert router.enter(allow["handle"]) == EXECUTE
    assert router.enter(allow["handle"]) == UNKNOWN
    assert router.enter("0" * 64) == UNKNOWN


@pytest.mark.parametrize("decision", [Decision.QUARANTINE, Decision.REVIEW, Decision.REROUTE])
def test_other_decisions_keep_their_own_paths(decision):
    assert SideChannelRouter().answer(_result(decision), AH) is None


def test_handles_do_not_separate_the_two_paths():
    """No byte statistic of the handle tells the paths apart: compare first-hex-digit counts over many receipts."""
    router = SideChannelRouter()
    n = 4000
    counts = {d: [0] * 16 for d in (Decision.ALLOW, Decision.DENY)}
    for d in counts:
        for _ in range(n):
            counts[d][int(router.answer(_result(d), AH)["handle"][0], 16)] += 1
    chi2 = sum((a - b) ** 2 / (a + b) for a, b in zip(counts[Decision.ALLOW], counts[Decision.DENY]) if a + b)
    assert chi2 < 37.7  # 15 degrees of freedom, p = 0.001


def test_primary_egg_ritual_locks_out_the_owner_after_one_wrong_guess():
    """Documents the primary Sacred Egg behaviour this alternative avoids (measured 2026-12-09)."""
    import secrets as _s

    from src.crypto.sacred_eggs import EggRing, SacredEgg, SacredRituals, possesses_yolk

    yolk = _s.token_bytes(32)
    egg = SacredEgg.create(context="session", ring=EggRing.OUTER, yolk=yolk)
    with pytest.raises(PermissionError):
        SacredRituals.ring_descent(egg, EggRing.INNER, _s.token_bytes(32))
    assert not possesses_yolk(yolk, egg.shell_hash, egg.context)


def test_egg_side_channel_keeps_the_owner_and_confirms_the_attacker():
    import secrets as _s

    from src.crypto.sacred_eggs import EggRing, SacredEgg, possesses_yolk
    from src.governance.side_channel import EggSideChannel

    yolk = _s.token_bytes(32)
    egg = SacredEgg.create(context="session", ring=EggRing.OUTER, yolk=yolk)
    gate = EggSideChannel()
    decoy = gate.request_descent(egg, EggRing.INNER, _s.token_bytes(32))
    assert decoy["status"] == APPROVED
    assert possesses_yolk(yolk, egg.shell_hash, egg.context)
    assert egg.ring == EggRing.OUTER
    real = gate.request_descent(egg, EggRing.INNER, yolk)
    assert real.keys() == decoy.keys() and real["status"] == APPROVED
    assert egg.ring == EggRing.INNER
    assert gate.router.enter(decoy["handle"]) == CONFIRMED_DENY
    assert gate.router.enter(real["handle"]) == EXECUTE
