from __future__ import annotations

import json
from pathlib import Path

import yaml

from scripts.security import npm_audit_all

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_dependency_tree(root: Path, relative: str) -> None:
    directory = root / relative
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "package.json").write_text('{"name":"fixture","version":"1.0.0"}\n', encoding="utf-8")
    (directory / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")


def test_discovery_finds_nested_projects_and_prunes_generated_or_archived_trees(
    tmp_path: Path,
) -> None:
    _write_dependency_tree(tmp_path, ".")
    _write_dependency_tree(tmp_path, "apps/active")
    _write_dependency_tree(tmp_path, "archive/retired")
    _write_dependency_tree(tmp_path, "node_modules/vendor")

    projects = npm_audit_all.discover_projects(tmp_path)

    assert [project.relative_directory for project in projects] == [".", "apps/active"]


def test_discovery_reports_orphan_lockfile_for_auditor_error(tmp_path: Path) -> None:
    (tmp_path / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")

    projects = npm_audit_all.discover_projects(tmp_path)

    assert len(projects) == 1
    assert projects[0].manifest_exists is False


def test_parser_recovers_json_after_cli_warning() -> None:
    payload = {
        "metadata": {
            "vulnerabilities": {
                "info": 0,
                "low": 0,
                "moderate": 1,
                "high": 0,
                "critical": 0,
                "total": 1,
            }
        }
    }

    parsed = npm_audit_all.parse_json_document("npm warning fixture\n" + json.dumps(payload))

    assert npm_audit_all.vulnerability_counts(parsed)["moderate"] == 1


def test_threshold_only_fails_at_or_above_selected_severity() -> None:
    totals = {"info": 0, "low": 2, "moderate": 1, "high": 0, "critical": 0, "total": 3}

    assert npm_audit_all.exceeds_threshold(totals, "high") is False
    assert npm_audit_all.exceeds_threshold(totals, "moderate") is True
    assert npm_audit_all.exceeds_threshold(totals, "none") is False


def test_repository_inventory_covers_every_active_lockfile() -> None:
    projects = npm_audit_all.discover_projects(REPO_ROOT)
    paths = {project.relative_directory for project in projects}

    assert {
        ".",
        "apps/aether-desktop/shell",
        "apps/mobile/pwa",
        "conference-app",
        "game/spiral-engine",
        "packages/agent-bus",
        "packages/cli",
        "scbe-visual-system",
        "services/scbe-shim",
        "src",
    }.issubset(paths)
    assert not any(path == "archive" or path.startswith("archive/") for path in paths)


def test_security_workflows_use_the_repository_wide_auditor() -> None:
    workflows = REPO_ROOT / ".github" / "workflows"
    expected = {
        "npm-security-gate.yml",
        "security-checks.yml",
        "weekly-security-scan.yml",
    }

    for filename in expected:
        text = (workflows / filename).read_text(encoding="utf-8")
        assert "scripts/security/npm_audit_all.py" in text

    raw_workflow_audits = []
    for workflow in workflows.glob("*.yml"):
        if "run: npm audit" in workflow.read_text(encoding="utf-8"):
            raw_workflow_audits.append(workflow.name)
    assert raw_workflow_audits == []


def test_public_npm_publish_workflows_have_blocking_audits() -> None:
    workflows = REPO_ROOT / ".github" / "workflows"
    root_publish = (workflows / "npm-publish.yml").read_text(encoding="utf-8")
    assert "npm run security:audit:npm" in root_publish

    for filename in ("npm-publish-agent-bus.yml", "npm-publish-cli.yml"):
        text = (workflows / filename).read_text(encoding="utf-8")
        assert "npm audit --audit-level=high" in text
        assert "npm ci --ignore-scripts" in text


def test_agent_bus_ci_does_not_rewrite_the_lockfile() -> None:
    workflows = REPO_ROOT / ".github" / "workflows"
    for filename in (
        "agent-bus-auto-format.yml",
        "agent-bus-format-check.yml",
        "agent-bus-lint-and-test.yml",
    ):
        text = (workflows / filename).read_text(encoding="utf-8")
        assert "npm ci --ignore-scripts" in text
        assert "npm install --ignore-scripts" not in text


def test_weekly_scan_does_not_reintroduce_trivy() -> None:
    workflow = (REPO_ROOT / ".github" / "workflows" / "weekly-security-scan.yml").read_text(encoding="utf-8")

    assert "trivy" not in workflow.lower()


def test_dependabot_recursively_covers_monorepo_manifests() -> None:
    config = (REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")

    assert config.count('- "**/*"') >= 2
    assert 'package-ecosystem: "github-actions"' in config


def test_dependabot_keeps_notion_sdk_on_node20_compatible_releases() -> None:
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    npm_updates = next(update for update in config["updates"] if update["package-ecosystem"] == "npm")
    notion_rule = next(rule for rule in npm_updates["ignore"] if rule["dependency-name"] == "@notionhq/client")
    package = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((REPO_ROOT / "package-lock.json").read_text(encoding="utf-8"))

    assert notion_rule["versions"] == [">=5.30.0"]
    assert package["dependencies"]["@notionhq/client"] == "5.29.0"
    assert lock["packages"]["node_modules/@notionhq/client"]["version"] == "5.29.0"
    assert lock["packages"]["node_modules/@notionhq/client"]["engines"]["node"] == ">=18"


def test_security_overrides_remove_hono_and_minimatch_advisory_ranges() -> None:
    manifests = {
        relative: json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))
        for relative in ("package.json", "packages/cli/package.json", "scbe-visual-system/package.json")
    }
    locks = {
        relative: json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))
        for relative in (
            "package-lock.json",
            "packages/cli/package-lock.json",
            "scbe-visual-system/package-lock.json",
        )
    }

    assert manifests["package.json"]["overrides"]["hono"] == "4.13.16"
    assert manifests["packages/cli/package.json"]["overrides"]["hono"] == "4.13.16"
    for relative in ("package.json", "scbe-visual-system/package.json"):
        assert manifests[relative]["overrides"]["minimatch@>=7.0.0 <11.0.1"] == "11.0.9"

    for relative in ("package-lock.json", "packages/cli/package-lock.json"):
        assert locks[relative]["packages"]["node_modules/hono"]["version"] == "4.13.16"

    for lock in locks.values():
        minimatch_versions = {
            metadata["version"]
            for path, metadata in lock["packages"].items()
            if path == "node_modules/minimatch" or path.endswith("/node_modules/minimatch")
        }
        assert not any(7 <= int(version.split(".", maxsplit=1)[0]) < 11 for version in minimatch_versions)

    visual_versions = {
        metadata["version"]
        for path, metadata in locks["scbe-visual-system/package-lock.json"]["packages"].items()
        if path == "node_modules/minimatch" or path.endswith("/node_modules/minimatch")
    }
    assert visual_versions == {"3.1.5", "5.1.9", "11.0.9"}


def _waiver(**overrides: object) -> dict[str, object]:
    waiver: dict[str, object] = {
        "project": "app",
        "package": "tar",
        "advisories": ["GHSA-aaaa-bbbb-cccc"],
        "max_severity": "high",
        "expires": "2027-01-15",
        "reason": "fixture",
    }
    waiver.update(overrides)
    return waiver


def _write_waivers(tmp_path: Path, *waivers: dict[str, object]) -> Path:
    path = tmp_path / "waivers.json"
    path.write_text(
        json.dumps({"schema": npm_audit_all.WAIVER_SCHEMA, "waivers": list(waivers)}),
        encoding="utf-8",
    )
    return path


def _tar_payload(*advisories: str) -> dict[str, object]:
    return {
        "vulnerabilities": {
            "tar": {
                "severity": "high",
                "via": [{"url": f"https://github.com/advisories/{advisory}"} for advisory in advisories],
            },
            "node-gyp": {"severity": "high", "via": ["tar"]},
            "builder": {"severity": "high", "via": ["node-gyp", "builder-peer"]},
            "builder-peer": {"severity": "high", "via": ["builder"]},
        }
    }


def test_waiver_covers_listed_advisories_and_inherited_parents(tmp_path: Path) -> None:
    from datetime import date

    waivers = npm_audit_all.load_waivers(_write_waivers(tmp_path, _waiver()), date(2026, 12, 2))
    findings, used = npm_audit_all.apply_waivers("app", _tar_payload("GHSA-aaaa-bbbb-cccc"), waivers)

    assert {finding["name"] for finding in findings} == {"tar", "node-gyp", "builder", "builder-peer"}
    assert used == [0]


def test_waiver_does_not_cover_new_advisory_or_other_project(tmp_path: Path) -> None:
    from datetime import date

    waivers = npm_audit_all.load_waivers(_write_waivers(tmp_path, _waiver()), date(2026, 12, 2))
    new_advisory = _tar_payload("GHSA-aaaa-bbbb-cccc", "GHSA-new0-new0-new0")

    assert npm_audit_all.apply_waivers("app", new_advisory, waivers) == ([], [])
    assert npm_audit_all.apply_waivers("other", _tar_payload("GHSA-aaaa-bbbb-cccc"), waivers) == ([], [])


def test_parent_with_unwaived_dependency_still_fails(tmp_path: Path) -> None:
    from datetime import date

    waivers = npm_audit_all.load_waivers(_write_waivers(tmp_path, _waiver()), date(2026, 12, 2))
    payload = _tar_payload("GHSA-aaaa-bbbb-cccc")
    payload["vulnerabilities"]["ws"] = {"severity": "high", "via": [{"url": "https://github.com/advisories/GHSA-ws00"}]}
    payload["vulnerabilities"]["node-gyp"]["via"] = ["tar", "ws"]

    findings, _ = npm_audit_all.apply_waivers("app", payload, waivers)

    assert {finding["name"] for finding in findings} == {"tar"}


def test_expired_waiver_stops_applying(tmp_path: Path) -> None:
    from datetime import date

    waivers = npm_audit_all.load_waivers(_write_waivers(tmp_path, _waiver(expires="2026-12-01")), date(2026, 12, 2))

    assert waivers[0]["expired"] is True
    assert npm_audit_all.apply_waivers("app", _tar_payload("GHSA-aaaa-bbbb-cccc"), waivers) == ([], [])


def test_waiver_policy_rejects_long_critical_or_incomplete_waivers(tmp_path: Path) -> None:
    import pytest
    from datetime import date

    today = date(2026, 12, 2)
    for bad in (
        _waiver(expires="2027-12-31"),
        _waiver(max_severity="critical"),
        _waiver(reason=""),
        _waiver(advisories=[]),
    ):
        with pytest.raises(npm_audit_all.WaiverError):
            npm_audit_all.load_waivers(_write_waivers(tmp_path, bad), today)


def test_repository_waivers_are_valid_and_time_boxed() -> None:
    from datetime import date, datetime, timezone

    path = REPO_ROOT / npm_audit_all.DEFAULT_WAIVERS_PATH
    waivers = npm_audit_all.load_waivers(path, datetime.now(timezone.utc).date())
    for waiver in waivers:
        assert waiver["max_severity"] != "critical"
        assert date.fromisoformat(waiver["expires"]) <= date(2027, 3, 2)


def test_security_overrides_clear_cross_spawn_ws_and_old_tar() -> None:
    expected = {
        "package-lock.json": {"cross-spawn"},
        "packages/agent-bus/package-lock.json": {"cross-spawn"},
        "packages/cli/package-lock.json": {"cross-spawn", "ws"},
        "scbe-visual-system/package-lock.json": {"cross-spawn", "ws", "tar"},
        "apps/aether-desktop/shell/package-lock.json": {"ws"},
        "services/scbe-shim/package-lock.json": {"ws"},
    }
    minimum = {"cross-spawn": (7, 1, 0), "ws": (8, 23, 0), "tar": (7, 5, 24)}
    for relative, packages in expected.items():
        lock = json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))
        for name in packages:
            versions = [
                metadata["version"]
                for path, metadata in lock["packages"].items()
                if path == f"node_modules/{name}" or path.endswith(f"/node_modules/{name}")
            ]
            assert versions, f"{name} missing from {relative}"
            for version in versions:
                parts = tuple(int(part) for part in version.split("-")[0].split(".")[:3])
                assert parts >= minimum[name], f"{relative} resolves {name}@{version}"
