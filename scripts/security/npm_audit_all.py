#!/usr/bin/env python3
"""Audit every active npm lockfile in the repository.

The npm CLI audits one dependency tree at a time. SCBE contains several independent
trees, so auditing only the repository root leaves nested applications invisible.
This command discovers active package-lock.json files, runs npm audit without
installing packages or lifecycle scripts, and emits one aggregate report.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Iterable

SEVERITIES = ("info", "low", "moderate", "high", "critical")
WAIVER_SCHEMA = "scbe.npm-audit-waivers.v1"
MAX_WAIVER_DAYS = 90
DEFAULT_WAIVERS_PATH = Path("config/security/npm_audit_waivers.json")
DEFAULT_EXCLUDED_DIRECTORIES = frozenset(
    {
        ".git",
        ".npm-cache",
        ".vercel",
        "archive",
        "artifacts",
        "cloud-archive",
        "dist",
        "external",
        "external_repos",
        "hioujhn",
        "node_modules",
        "scbe-aethermoore",
        "spiralverse-protocol",
        "training-data",
        "_quarantine",
    }
)


@dataclass(frozen=True)
class Project:
    directory: Path
    relative_directory: str
    lockfile: str
    manifest_exists: bool


def discover_projects(root: Path, excluded_directories: Iterable[str] = DEFAULT_EXCLUDED_DIRECTORIES) -> list[Project]:
    """Return every non-vendored npm dependency tree beneath *root*."""

    root = root.resolve()
    excluded = set(excluded_directories)
    projects: list[Project] = []

    for current, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories if name not in excluded)
        if "package-lock.json" not in files:
            continue

        directory = Path(current)
        relative = directory.relative_to(root).as_posix() or "."
        projects.append(
            Project(
                directory=directory,
                relative_directory=relative,
                lockfile=(Path(relative) / "package-lock.json").as_posix() if relative != "." else "package-lock.json",
                manifest_exists=(directory / "package.json").is_file(),
            )
        )

    return sorted(projects, key=lambda project: project.relative_directory)


def parse_json_document(text: str) -> dict[str, Any]:
    """Parse npm JSON even when the CLI writes a warning before the document."""

    stripped = text.strip()
    if not stripped:
        raise ValueError("npm audit returned no JSON")

    try:
        value = json.loads(stripped)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for index, character in enumerate(stripped):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value

    raise ValueError("npm audit output did not contain a JSON object")


def vulnerability_counts(payload: dict[str, Any]) -> dict[str, int]:
    raw = payload.get("metadata", {}).get("vulnerabilities", {})
    counts = {severity: int(raw.get(severity, 0) or 0) for severity in SEVERITIES}
    counts["total"] = int(raw.get("total", sum(counts.values())) or 0)
    return counts


def finding_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    for name, value in sorted(payload.get("vulnerabilities", {}).items()):
        if not isinstance(value, dict):
            continue
        findings.append(
            {
                "name": name,
                "severity": value.get("severity", "unknown"),
                "direct": bool(value.get("isDirect", False)),
                "range": value.get("range", ""),
                "fix_available": value.get("fixAvailable", False),
            }
        )
    return findings


class WaiverError(ValueError):
    """Raised when the waiver file is malformed or violates policy."""


def _advisory_id(via: dict[str, Any]) -> str:
    url = str(via.get("url", "") or "")
    if "/advisories/" in url:
        return url.rstrip("/").rsplit("/", 1)[-1]
    source = via.get("source")
    return f"npm-{source}" if source is not None else ""


def load_waivers(path: Path | None, today: date) -> list[dict[str, Any]]:
    """Load and validate time-boxed npm audit waivers.

    A waiver names one package in one project and the exact advisory IDs it
    accepts. Expired waivers are ignored (so the finding fails the gate again),
    and a waiver may not run longer than MAX_WAIVER_DAYS from today.
    """

    if path is None or not path.is_file():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WaiverError(f"cannot read waiver file {path}: {exc}") from exc
    if not isinstance(document, dict) or document.get("schema") != WAIVER_SCHEMA:
        raise WaiverError(f"waiver file {path} must declare schema {WAIVER_SCHEMA!r}")

    waivers: list[dict[str, Any]] = []
    for index, raw in enumerate(document.get("waivers", [])):
        label = f"waiver[{index}]"
        if not isinstance(raw, dict):
            raise WaiverError(f"{label} must be an object")
        missing = [
            key for key in ("project", "package", "advisories", "max_severity", "expires", "reason") if not raw.get(key)
        ]
        if missing:
            raise WaiverError(f"{label} is missing required fields: {', '.join(missing)}")
        if raw["max_severity"] not in SEVERITIES:
            raise WaiverError(f"{label} has unknown max_severity {raw['max_severity']!r}")
        if raw["max_severity"] == "critical":
            raise WaiverError(f"{label}: critical advisories cannot be waived")
        try:
            expires = date.fromisoformat(str(raw["expires"]))
        except ValueError as exc:
            raise WaiverError(f"{label} has invalid expires date {raw['expires']!r}") from exc
        if (expires - today).days > MAX_WAIVER_DAYS:
            raise WaiverError(f"{label} expires {expires.isoformat()}, more than {MAX_WAIVER_DAYS} days out")
        advisories = raw["advisories"]
        if not isinstance(advisories, list) or not all(isinstance(item, str) and item for item in advisories):
            raise WaiverError(f"{label} advisories must be a non-empty list of advisory IDs")
        waivers.append(
            {
                "project": str(raw["project"]),
                "package": str(raw["package"]),
                "advisories": sorted(set(advisories)),
                "max_severity": raw["max_severity"],
                "expires": expires.isoformat(),
                "expired": expires < today,
                "reason": str(raw["reason"]),
                "tracking": str(raw.get("tracking", "")),
            }
        )
    return waivers


def apply_waivers(
    project_path: str, payload: dict[str, Any], waivers: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[int]]:
    """Return (waived findings, indexes of waivers that matched) for one project.

    An entry that carries advisories is waived only when an active waiver for that
    exact project and package lists every one of them. An entry that only
    inherits risk from other packages (npm's ``via`` strings, e.g. a parent of a
    vulnerable package) is waived only when everything it inherits from is
    waived. Anything else - including any new advisory - still fails the gate.
    """

    vulnerabilities = payload.get("vulnerabilities", {})
    if not isinstance(vulnerabilities, dict):
        return [], []
    rank = {severity: position for position, severity in enumerate(SEVERITIES)}
    entries = {name: value for name, value in vulnerabilities.items() if isinstance(value, dict)}

    direct: dict[str, int] = {}
    eligible: set[str] = set()
    for name, value in entries.items():
        vias = value.get("via", [])
        advisories = {_advisory_id(via) for via in vias if isinstance(via, dict)}
        references = [via for via in vias if isinstance(via, str)]
        if not advisories:
            if references:
                eligible.add(name)
            continue
        for index, waiver in enumerate(waivers):
            if waiver["expired"] or waiver["project"] != project_path or waiver["package"] != name:
                continue
            if rank.get(value.get("severity", "critical"), len(SEVERITIES)) > rank[waiver["max_severity"]]:
                continue
            if "" in advisories or not advisories.issubset(waiver["advisories"]):
                continue
            direct[name] = index
            eligible.add(name)
            break

    # Greatest fixpoint: drop anything that inherits from a non-waived package.
    changed = True
    while changed:
        changed = False
        for name in sorted(eligible):
            references = [via for via in entries[name].get("via", []) if isinstance(via, str)]
            if any(reference not in eligible for reference in references):
                eligible.discard(name)
                changed = True

    def source_waiver(name: str) -> int | None:
        seen: set[str] = set()
        queue = [name]
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if current in direct:
                return direct[current]
            queue.extend(via for via in entries[current].get("via", []) if isinstance(via, str))
        return None

    findings = []
    used: set[int] = set()
    for name in sorted(eligible):
        index = source_waiver(name)
        if index is None:
            continue
        used.add(index)
        findings.append(
            {
                "name": name,
                "severity": entries[name].get("severity", "unknown"),
                "inherited": name not in direct,
                "waiver_package": waivers[index]["package"],
                "waiver_expires": waivers[index]["expires"],
                "tracking": waivers[index]["tracking"],
            }
        )
    return findings, sorted(used)


def resolve_npm_command(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    candidates = ("npm.cmd", "npm") if os.name == "nt" else ("npm",)
    for candidate in candidates:
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise FileNotFoundError("npm was not found on PATH")


def audit_project(
    project: Project,
    npm_command: str,
    timeout_seconds: int,
    waivers: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "path": project.relative_directory,
        "lockfile": project.lockfile,
        "vulnerabilities": {**{severity: 0 for severity in SEVERITIES}, "total": 0},
        "findings": [],
        "waived": [],
        "waivers_used": [],
        "error": None,
    }
    if not project.manifest_exists:
        base["error"] = "package-lock.json has no sibling package.json"
        return base

    environment = os.environ.copy()
    environment.update(
        {
            "npm_config_audit": "true",
            "npm_config_fund": "false",
            "npm_config_ignore_scripts": "true",
            "npm_config_update_notifier": "false",
        }
    )
    try:
        completed = subprocess.run(
            [npm_command, "audit", "--package-lock-only", "--json", "--audit-level=none"],
            cwd=project.directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        base["error"] = f"npm audit timed out after {timeout_seconds}s"
        return base
    except OSError as exc:
        base["error"] = f"npm audit could not start: {exc}"
        return base

    combined = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    try:
        payload = parse_json_document(combined)
    except ValueError as exc:
        base["error"] = f"{exc} (exit {completed.returncode})"
        return base

    if payload.get("error"):
        error = payload["error"]
        base["error"] = error.get("summary", str(error)) if isinstance(error, dict) else str(error)
        return base

    counts = vulnerability_counts(payload)
    waived, used = apply_waivers(project.relative_directory, payload, waivers or [])
    waived_names = {finding["name"] for finding in waived}
    for finding in waived:
        severity = finding["severity"]
        if severity in counts and counts[severity] > 0:
            counts[severity] -= 1
            counts["total"] = max(0, counts["total"] - 1)
    base["vulnerabilities"] = counts
    base["findings"] = [row for row in finding_rows(payload) if row["name"] not in waived_names]
    base["waived"] = waived
    base["waivers_used"] = used
    return base


def aggregate_counts(results: Iterable[dict[str, Any]]) -> dict[str, int]:
    totals = {severity: 0 for severity in SEVERITIES}
    totals["total"] = 0
    for result in results:
        counts = result["vulnerabilities"]
        for key in totals:
            totals[key] += int(counts.get(key, 0) or 0)
    return totals


def exceeds_threshold(totals: dict[str, int], audit_level: str) -> bool:
    if audit_level == "none":
        return False
    minimum = SEVERITIES.index(audit_level)
    return any(totals[severity] > 0 for severity in SEVERITIES[minimum:])


def markdown_summary(report: dict[str, Any]) -> str:
    lines = [
        "## npm dependency audit",
        "",
        "| Project | Critical | High | Moderate | Low | Total | Status |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for result in report["projects"]:
        counts = result["vulnerabilities"]
        status = f"ERROR: {result['error']}" if result["error"] else ("clean" if counts["total"] == 0 else "review")
        if result.get("waived") and not result["error"]:
            status += f" ({len(result['waived'])} waived)"
        lines.append(
            f"| `{result['path']}` | {counts['critical']} | {counts['high']} | "
            f"{counts['moderate']} | {counts['low']} | {counts['total']} | {status} |"
        )
    totals = report["totals"]
    lines.append(
        f"| **Total** | **{totals['critical']}** | **{totals['high']}** | "
        f"**{totals['moderate']}** | **{totals['low']}** | **{totals['total']}** | "
        f"**{report['status']}** |"
    )
    waived = [(result["path"], finding) for result in report["projects"] for finding in result.get("waived", [])]
    if waived:
        lines += ["", "### Time-boxed waivers in effect", ""]
        for path, finding in waived:
            via = f" via `{finding['waiver_package']}`" if finding.get("inherited") else ""
            lines.append(
                f"- `{path}` `{finding['name']}` ({finding['severity']}){via} until {finding['waiver_expires']}"
                + (f" - {finding['tracking']}" if finding.get("tracking") else "")
            )
    for waiver in report.get("expired_waivers", []):
        lines.append(
            f"- EXPIRED waiver ignored: `{waiver['project']}` `{waiver['package']}` (expired {waiver['expires']})"
        )
    for waiver in report.get("unused_waivers", []):
        lines.append(f"- Unused waiver (remove it): `{waiver['project']}` `{waiver['package']}`")
    return "\n".join(lines) + "\n"


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--audit-level", choices=("none", *SEVERITIES), default="high")
    parser.add_argument("--report", type=Path, help="Write the aggregate JSON report here")
    parser.add_argument("--npm", help="Explicit npm executable")
    parser.add_argument("--timeout", type=int, default=120, help="Per-project timeout in seconds")
    parser.add_argument("--list", action="store_true", help="List discovered projects without auditing")
    parser.add_argument(
        "--waivers",
        type=Path,
        default=None,
        help=f"Time-boxed waiver file (default: {DEFAULT_WAIVERS_PATH.as_posix()} under --root when present)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    projects = discover_projects(root)

    if args.list:
        for project in projects:
            print(project.relative_directory)
        return 0

    try:
        npm_command = resolve_npm_command(args.npm)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    waiver_path = args.waivers if args.waivers is not None else root / DEFAULT_WAIVERS_PATH
    if not waiver_path.is_absolute():
        waiver_path = root / waiver_path
    try:
        waivers = load_waivers(waiver_path, datetime.now(timezone.utc).date())
    except WaiverError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    results = [audit_project(project, npm_command, args.timeout, waivers) for project in projects]
    used = {index for result in results for index in result.get("waivers_used", [])}
    totals = aggregate_counts(results)
    errors = [result["path"] for result in results if result["error"]]
    threshold_failed = exceeds_threshold(totals, args.audit_level)
    status = "error" if errors else ("vulnerable" if totals["total"] else "clean")
    report = {
        "schema": "scbe.npm-audit-all.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "audit_level": args.audit_level,
        "status": status,
        "project_count": len(projects),
        "totals": totals,
        "projects": results,
        "errors": errors,
        "threshold_failed": threshold_failed,
        "waived_total": sum(len(result.get("waived", [])) for result in results),
        "expired_waivers": [waiver for waiver in waivers if waiver["expired"]],
        "unused_waivers": [
            waiver for index, waiver in enumerate(waivers) if index not in used and not waiver["expired"]
        ],
    }

    summary = markdown_summary(report)
    print(summary, end="")
    if args.report:
        report_path = args.report if args.report.is_absolute() else root / args.report
        write_json_atomic(report_path, report)
        print(f"report: {report_path}")

    github_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if github_summary:
        with Path(github_summary).open("a", encoding="utf-8") as stream:
            stream.write(summary)

    if errors:
        return 2
    return 1 if threshold_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
