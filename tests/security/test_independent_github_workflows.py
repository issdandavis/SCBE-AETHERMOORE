from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow_text(name: str) -> str:
    path = WORKFLOWS / name
    return path.read_text(encoding="utf-8")


def test_claude_workflows_are_local_only_and_do_not_call_external_ai_actions() -> None:
    for name in ("claude.yml", "claude-code-review.yml"):
        text = _workflow_text(name)
        yaml.safe_load(text)

        assert "anthropics/claude-code-action" not in text
        assert "CLAUDE_CODE_OAUTH_TOKEN" not in text
        assert "id-token: write" not in text
        assert "pull-requests: write" not in text
        assert "External AI invoked: no" in text


def test_daily_dependency_audit_uses_one_rolling_issue_not_daily_issue_spam() -> None:
    # daily-dep-audit.yml was retired into weekly-security-scan.yml (#2784).
    # The rolling-issue policy still applies to the surviving owner.
    assert not (WORKFLOWS / "daily-dep-audit.yml").exists()
    text = _workflow_text("weekly-security-scan.yml")
    yaml.safe_load(text)

    assert "Security Scan - rolling" in text
    assert "Security Scan - ${today}" not in text
    assert "reconcileRollingIssue" in text
    assert "active: hasIssues" in text
    assert "legacyTitlePrefixes: ['Security Scan -']" in text

    helper = (ROOT / ".github" / "scripts" / "issue-lifecycle.cjs").read_text(encoding="utf-8")
    assert "github.rest.issues.update" in helper
    assert "state_reason: 'completed'" in helper


def test_weekly_security_scan_updates_the_audited_build_toolchain() -> None:
    text = _workflow_text("weekly-security-scan.yml")
    yaml.safe_load(text)

    assert '"setuptools>=84.1.0"' in text
    assert '"pip-audit==2.10.1"' in text
    assert "scripts/security/pip_audit_all.py" in text


def test_weekly_gov_contracts_uses_documented_sam_v2_search_contract() -> None:
    text = _workflow_text("weekly-gov-contracts-check.yml")
    yaml.safe_load(text)

    # Updated 2026-12: API key lapsed; now uses public daily extract (no secret required)
    assert "SAM_GOV_API_KEY" not in text
    assert "--source extract" in text
    assert "scripts/system/scan_sam_opportunities.py" in text
    assert "scan_complete" in text
    assert "successfulProfiles === profileCount" in text
    assert "A zero result is **UNKNOWN**" in text
    assert "Enforce complete SAM.gov scan" in text
    assert "steps.sam_query.outputs.errors != '0'" in text
    assert "reconcileRollingIssue" in text
    assert "no API key" in text.lower() or "public daily data extract" in text
