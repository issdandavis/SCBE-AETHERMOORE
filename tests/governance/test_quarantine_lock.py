from __future__ import annotations

from src.agentic.dcp import (
    CompletionGate,
    GoalSpec,
    ToolEntry,
    ToolScope,
    TrustState,
    create_dcp,
)
from src.agentic.quarantine_lock import (
    apply_quarantine_lock_to_dcp,
    create_quarantine_lock,
)


def test_allow_receipt_leaves_execution_open() -> None:
    receipt = create_quarantine_lock("ALLOW")

    assert receipt.mode == "normal"
    assert receipt.block_execution is False
    assert receipt.allowed_tool_classes == ("*",)


def test_quarantine_receipt_is_bounded_without_terminating_session() -> None:
    receipt = create_quarantine_lock(
        "QUARANTINE", suspicion=0.9, reasons=["policy drift"]
    )

    assert receipt.mode == "quarantine_lock"
    assert receipt.locked is True
    assert receipt.isolate is True
    assert receipt.timeout_seconds == 15
    assert "read" in receipt.allowed_tool_classes
    assert "shell" in receipt.blocked_tool_classes
    assert receipt.reasons == ("policy drift",)


def test_quarantine_applies_tool_and_deadline_constraints_to_workcell() -> None:
    dcp = create_dcp("inspect suspicious output", GoalSpec("preserve evidence"))
    dcp.tools = [ToolEntry("read"), ToolEntry("shell")]
    dcp.completion_gates = [
        CompletionGate("review", "review evidence", "verify", timeout_seconds=60)
    ]
    receipt = create_quarantine_lock("QUARANTINE")

    result = apply_quarantine_lock_to_dcp(dcp, receipt)

    assert result is dcp
    assert dcp.tools[0].scope == ToolScope.RESTRICTED
    assert dcp.tools[0].trust_state == TrustState.QUARANTINE
    assert dcp.tools[1].scope == ToolScope.DENIED
    assert dcp.tools[1].trust_state == TrustState.QUARANTINE
    assert dcp.completion_gates[0].timeout_seconds == receipt.timeout_seconds
    assert "quarantine_lock:quarantine_lock" in dcp.processing_space.constraints


def test_deny_closes_every_tool_class() -> None:
    dcp = create_dcp("blocked action", GoalSpec("do not execute"))
    dcp.tools = [ToolEntry("read"), ToolEntry("network")]
    receipt = create_quarantine_lock("DENY")

    apply_quarantine_lock_to_dcp(dcp, receipt)

    assert receipt.block_execution is True
    assert receipt.allowed_tool_classes == ()
    assert all(tool.scope == ToolScope.DENIED for tool in dcp.tools)
    assert all(tool.trust_state == TrustState.DENY for tool in dcp.tools)
