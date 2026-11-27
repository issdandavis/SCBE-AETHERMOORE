#!/usr/bin/env python3
"""Run a claim-by-claim engineering evidence tournament.

The score emitted by this tool is an engineering evidence score.  It is not a
patentability, validity, priority, scope, infringement, or legal-opinion score.
Each declared proof is executed once and may support several claim routines.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable

SCHEMA = "scbe.claim-tournament.v1"
ROLE_POINTS = {
    "positive": 2.5,
    "negative": 2.0,
    "comparator": 1.5,
    "replay": 1.0,
}
IMPLEMENTATION_POINTS = 2.0
DOCUMENTATION_POINTS = 1.0
ALLOWED_RUNNERS = {"pytest", "vitest", "python_script"}


class ManifestError(ValueError):
    """Raised when a tournament manifest is unsafe or internally inconsistent."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _under_root(repo_root: Path, raw: str, *, node_suffix: bool = False) -> Path:
    candidate_text = raw.split("::", 1)[0] if node_suffix else raw
    candidate = (repo_root / candidate_text).resolve()
    try:
        candidate.relative_to(repo_root)
    except ValueError as exc:
        raise ManifestError(f"path escapes repository root: {raw}") from exc
    return candidate


def _unique_ids(rows: Iterable[dict[str, Any]], label: str) -> set[str]:
    seen: set[str] = set()
    for row in rows:
        row_id = str(row.get("id", "")).strip()
        if not row_id:
            raise ManifestError(f"{label} row has no id")
        if row_id in seen:
            raise ManifestError(f"duplicate {label} id: {row_id}")
        seen.add(row_id)
    return seen


def validate_manifest(manifest: dict[str, Any], repo_root: Path) -> None:
    if manifest.get("schema") != SCHEMA:
        raise ManifestError(f"manifest schema must be {SCHEMA!r}")
    proofs = manifest.get("proofs")
    claims = manifest.get("claims")
    if not isinstance(proofs, list) or not isinstance(claims, list):
        raise ManifestError("manifest proofs and claims must be lists")

    proof_ids = _unique_ids(proofs, "proof")
    _unique_ids(claims, "claim")

    for proof in proofs:
        runner = proof.get("runner")
        if runner not in ALLOWED_RUNNERS:
            raise ManifestError(
                f"proof {proof['id']} uses unsupported runner {runner!r}"
            )
        timeout = int(proof.get("timeout_seconds", 180))
        if timeout < 1 or timeout > 3600:
            raise ManifestError(
                f"proof {proof['id']} timeout must be between 1 and 3600 seconds"
            )
        if runner in {"pytest", "vitest"}:
            targets = proof.get("targets", [])
            if not isinstance(targets, list) or not targets:
                raise ManifestError(f"proof {proof['id']} must declare targets")
            for target in targets:
                _under_root(repo_root, str(target), node_suffix=True)
        else:
            script = str(proof.get("script", ""))
            if not script:
                raise ManifestError(f"proof {proof['id']} must declare a script")
            _under_root(repo_root, script)

    for claim in claims:
        for path in claim.get("code_paths", []):
            _under_root(repo_root, str(path))
        proof_roles = claim.get("proof_roles", {})
        if not isinstance(proof_roles, dict):
            raise ManifestError(f"claim {claim['id']} proof_roles must be an object")
        for role, refs in proof_roles.items():
            if role not in ROLE_POINTS:
                raise ManifestError(
                    f"claim {claim['id']} uses unsupported proof role {role!r}"
                )
            if not isinstance(refs, list):
                raise ManifestError(
                    f"claim {claim['id']} proof role {role} must be a list"
                )
            unknown = sorted(set(map(str, refs)) - proof_ids)
            if unknown:
                raise ManifestError(
                    f"claim {claim['id']} references unknown proofs: {unknown}"
                )

        replay_refs = set(map(str, proof_roles.get("replay", [])))
        primary_refs = {
            str(proof_id)
            for role in ("positive", "negative", "comparator")
            for proof_id in proof_roles.get(role, [])
        }
        duplicated_replays = sorted(replay_refs & primary_refs)
        if duplicated_replays:
            raise ManifestError(
                f"claim {claim['id']} reuses primary proofs as replay evidence: "
                f"{duplicated_replays}"
            )


def load_manifest(path: Path, repo_root: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ManifestError("manifest root must be an object")
    validate_manifest(payload, repo_root)
    return payload


def _git(repo_root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout.strip()


def _repo_metadata(repo_root: Path) -> dict[str, Any]:
    try:
        return {
            "remote": _git(repo_root, "remote", "get-url", "origin"),
            "branch": _git(repo_root, "branch", "--show-current"),
            "commit_sha": _git(repo_root, "rev-parse", "HEAD"),
            "worktree_dirty_at_start": bool(_git(repo_root, "status", "--porcelain")),
        }
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {
            "remote": "UNKNOWN",
            "branch": "UNKNOWN",
            "commit_sha": "UNKNOWN",
            "worktree_dirty_at_start": None,
        }


def _resolve_vitest(repo_root: Path, node_modules_root: Path | None) -> Path:
    roots = [repo_root]
    if node_modules_root is not None:
        roots.append(node_modules_root)
    suffix = (
        Path("node_modules") / ".bin" / ("vitest.cmd" if os.name == "nt" else "vitest")
    )
    for root in roots:
        candidate = root / suffix
        if candidate.exists():
            return candidate
    raise FileNotFoundError("vitest executable not found; pass --node-modules-root")


def subprocess_environment(node_modules_root: Path | None) -> dict[str, str]:
    env = dict(os.environ)
    if node_modules_root is None:
        return env
    modules = node_modules_root / "node_modules"
    existing_node_path = env.get("NODE_PATH", "")
    env["NODE_PATH"] = str(modules) + (
        os.pathsep + existing_node_path if existing_node_path else ""
    )
    existing_path = env.get("PATH", "")
    env["PATH"] = str(modules / ".bin") + (
        os.pathsep + existing_path if existing_path else ""
    )
    return env


def build_command(
    proof: dict[str, Any],
    repo_root: Path,
    artifact_dir: Path,
    node_modules_root: Path | None,
) -> list[str]:
    runner = proof["runner"]
    if runner == "pytest":
        targets = [str(target) for target in proof["targets"]]
        return [
            sys.executable,
            "-m",
            "pytest",
            "--import-mode=importlib",
            "-q",
            *targets,
        ]
    if runner == "vitest":
        executable = _resolve_vitest(repo_root, node_modules_root)
        targets = [str(target) for target in proof["targets"]]
        return [str(executable), "run", "--reporter=dot", *targets]

    script = _under_root(repo_root, str(proof["script"]))
    args = [
        str(value).replace("{artifact_dir}", str(artifact_dir))
        for value in proof.get("args", [])
    ]
    return [sys.executable, str(script), *args]


def execute_proof(
    proof: dict[str, Any],
    repo_root: Path,
    artifact_dir: Path,
    node_modules_root: Path | None,
) -> dict[str, Any]:
    proof_id = str(proof["id"])
    log_dir = artifact_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{proof_id}.log"
    started = time.perf_counter()
    try:
        command = build_command(proof, repo_root, artifact_dir, node_modules_root)
        completed = subprocess.run(
            command,
            cwd=repo_root,
            env=subprocess_environment(node_modules_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=int(proof.get("timeout_seconds", 180)),
            check=False,
        )
        output = (
            f"COMMAND: {json.dumps(command)}\n"
            f"EXIT_CODE: {completed.returncode}\n\n"
            f"STDOUT\n{completed.stdout}\n\nSTDERR\n{completed.stderr}"
        )
        status = "passed" if completed.returncode == 0 else "failed"
        exit_code: int | None = completed.returncode
        error = ""
    except subprocess.TimeoutExpired as exc:
        command = [str(part) for part in (exc.cmd or [])]
        output = f"COMMAND: {json.dumps(command)}\nTIMEOUT: {exc.timeout}\n"
        status = "timeout"
        exit_code = None
        error = f"timed out after {exc.timeout} seconds"
    except (FileNotFoundError, ManifestError, OSError) as exc:
        command = []
        output = f"ERROR: {type(exc).__name__}: {exc}\n"
        status = "unavailable"
        exit_code = None
        error = str(exc)

    log_path.write_text(output, encoding="utf-8")
    return {
        "id": proof_id,
        "status": status,
        "runner": proof["runner"],
        "command": command,
        "elapsed_seconds": round(time.perf_counter() - started, 6),
        "exit_code": exit_code,
        "error": error,
        "log_path": str(log_path),
        "log_sha256": sha256_file(log_path),
        "claim_boundary": proof.get("claim_boundary", "unspecified"),
    }


def inventory_code_paths(
    claim: dict[str, Any], repo_root: Path
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in claim.get("code_paths", []):
        path = _under_root(repo_root, str(raw))
        row: dict[str, Any] = {"path": str(raw), "exists": path.is_file()}
        if path.is_file():
            row["sha256"] = sha256_file(path)
            row["bytes"] = path.stat().st_size
        rows.append(row)
    return rows


def _role_fraction(refs: list[str], proof_results: dict[str, dict[str, Any]]) -> float:
    if not refs:
        return 0.0
    passed = sum(
        1 for proof_id in refs if proof_results[proof_id]["status"] == "passed"
    )
    return passed / len(refs)


def score_claim(
    claim: dict[str, Any],
    repo_root: Path,
    proof_results: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    code = inventory_code_paths(claim, repo_root)
    implementation_fraction = (
        sum(1 for row in code if row["exists"]) / len(code) if code else 0.0
    )
    implementation_score = IMPLEMENTATION_POINTS * implementation_fraction

    role_scores: dict[str, dict[str, Any]] = {}
    execution_score = 0.0
    proof_roles = claim.get("proof_roles", {})
    for role, maximum in ROLE_POINTS.items():
        refs = [str(ref) for ref in proof_roles.get(role, [])]
        fraction = _role_fraction(refs, proof_results)
        earned = maximum * fraction
        execution_score += earned
        role_scores[role] = {
            "proof_ids": refs,
            "passed_fraction": round(fraction, 6),
            "earned": round(earned, 3),
            "maximum": maximum,
        }

    source_documented = (
        bool(claim.get("source_state")) and claim.get("claim_number") is not None
    )
    limitations_documented = bool(claim.get("limitations"))
    documentation_score = 0.5 * float(source_documented) + 0.5 * float(
        limitations_documented
    )
    total = round(
        min(10.0, implementation_score + execution_score + documentation_score), 3
    )

    positive_pass = role_scores["positive"]["passed_fraction"] == 1.0 and bool(
        role_scores["positive"]["proof_ids"]
    )
    negative_pass = role_scores["negative"]["passed_fraction"] == 1.0 and bool(
        role_scores["negative"]["proof_ids"]
    )
    if implementation_fraction == 0.0:
        state = "unmapped"
    elif positive_pass and negative_pass:
        state = "tested"
    elif implementation_fraction == 1.0 and execution_score == 0.0:
        state = "implemented"
    else:
        state = "partial"

    return {
        "id": claim["id"],
        "claim_number": claim.get("claim_number"),
        "title": claim.get("title", claim["id"]),
        "independent": bool(claim.get("independent", False)),
        "importance_weight": float(
            claim.get("importance_weight", 2.0 if claim.get("independent") else 1.0)
        ),
        "source_state": claim.get("source_state", "UNKNOWN"),
        "verification_state": state,
        "score": total,
        "score_breakdown": {
            "implementation": round(implementation_score, 3),
            "execution": round(execution_score, 3),
            "documentation": round(documentation_score, 3),
            "maximum": 10.0,
        },
        "role_scores": role_scores,
        "code_evidence": code,
        "limitations": list(claim.get("limitations", [])),
        "public_control_ids": list(claim.get("public_control_ids", [])),
    }


def summarize_claims(claims: list[dict[str, Any]]) -> dict[str, Any]:
    total = round(sum(float(claim["score"]) for claim in claims), 3)
    average = round(total / len(claims), 3) if claims else 0.0
    weight = sum(float(claim["importance_weight"]) for claim in claims)
    weighted = (
        round(
            sum(
                float(claim["score"]) * float(claim["importance_weight"])
                for claim in claims
            )
            / weight,
            3,
        )
        if weight
        else 0.0
    )
    independent_scores = [
        float(claim["score"]) for claim in claims if claim["independent"]
    ]
    states: dict[str, int] = {}
    for claim in claims:
        state = str(claim["verification_state"])
        states[state] = states.get(state, 0) + 1
    weakest = sorted(claims, key=lambda row: (float(row["score"]), str(row["id"])))[:5]
    return {
        "claim_count": len(claims),
        "all_around_total": total,
        "all_around_maximum": len(claims) * 10.0,
        "unweighted_average": average,
        "independent_weighted_average": weighted,
        "independent_claim_floor": (
            round(min(independent_scores), 3) if independent_scores else None
        ),
        "verification_states": states,
        "weakest_apparatus": [
            {"id": row["id"], "title": row["title"], "score": row["score"]}
            for row in weakest
        ],
        "claim_boundary": (
            "Engineering evidence coverage only. Scores do not establish patentability, validity, "
            "priority, claim scope, infringement, or superiority over prior art."
        ),
    }


def write_markdown(report: dict[str, Any], destination: Path) -> None:
    summary = report["summary"]
    lines = [
        "# Patent Claim Engineering Tournament",
        "",
        f"- Generated: `{report['generated_at_utc']}`",
        f"- Repository commit: `{report['repository']['commit_sha']}`",
        f"- Manifest SHA-256: `{report['manifest_sha256']}`",
        f"- All-around: **{summary['all_around_total']}/{summary['all_around_maximum']}**",
        f"- Average: **{summary['unweighted_average']}/10**",
        f"- Independent-weighted average: **{summary['independent_weighted_average']}/10**",
        f"- Independent-claim floor: **{summary['independent_claim_floor']}/10**",
        "",
        f"> {summary['claim_boundary']}",
        "",
        "## Apparatus Scores",
        "",
        "| Claim | Routine | State | Score | Positive | Negative | Comparator | Replay |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for claim in report["claims"]:
        roles = claim["role_scores"]
        lines.append(
            f"| `{claim['id']}` | {claim['title']} | `{claim['verification_state']}` "
            f"| {claim['score']:.3f} | {roles['positive']['earned']:.3f} "
            f"| {roles['negative']['earned']:.3f} | {roles['comparator']['earned']:.3f} "
            f"| {roles['replay']['earned']:.3f} |"
        )

    lines.extend(["", "## Weakest Apparatus", ""])
    for row in summary["weakest_apparatus"]:
        lines.append(f"- `{row['id']}` — {row['title']}: **{row['score']}/10**")

    lines.extend(["", "## Proof Runs", ""])
    for proof in report["proofs"]:
        lines.append(
            f"- `{proof['id']}`: **{proof['status']}**, {proof['elapsed_seconds']} s, "
            f"log `{proof['log_sha256']}` — {proof['claim_boundary']}"
        )

    lines.extend(["", "## Public Comparison Controls", ""])
    for control in report.get("public_controls", []):
        lines.append(
            f"- `{control['id']}` — [{control['title']}]({control['url']}): "
            f"{control['comparison_boundary']}"
        )
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--node-modules-root", default="")
    parser.add_argument("--validate-only", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = Path(args.repo_root).resolve(strict=True)
    manifest_path = Path(args.manifest).resolve(strict=True)
    manifest = load_manifest(manifest_path, repo_root)
    if args.validate_only:
        print(f"valid {SCHEMA}: {manifest_path}")
        return 0

    if args.output_dir:
        artifact_dir = Path(args.output_dir).resolve()
    else:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        artifact_dir = repo_root / "artifacts" / "patent_claim_tournament" / stamp
    artifact_dir.mkdir(parents=True, exist_ok=False)
    node_modules_root = (
        Path(args.node_modules_root).resolve() if args.node_modules_root else None
    )

    proof_rows = [
        execute_proof(proof, repo_root, artifact_dir, node_modules_root)
        for proof in manifest["proofs"]
    ]
    proof_results = {row["id"]: row for row in proof_rows}
    claim_rows = [
        score_claim(claim, repo_root, proof_results) for claim in manifest["claims"]
    ]
    report = {
        "schema": "scbe.claim-tournament-report.v1",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repository": _repo_metadata(repo_root),
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "proofs": proof_rows,
        "claims": claim_rows,
        "summary": summarize_claims(claim_rows),
        "public_controls": manifest.get("public_controls", []),
    }
    json_path = artifact_dir / "TOURNAMENT_REPORT.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path = artifact_dir / "TOURNAMENT_REPORT.md"
    write_markdown(report, md_path)
    receipt = {
        "schema": "scbe.claim-tournament-receipt.v1",
        "report_json": str(json_path),
        "report_json_sha256": sha256_file(json_path),
        "report_markdown": str(md_path),
        "report_markdown_sha256": sha256_file(md_path),
    }
    receipt_path = artifact_dir / "RECEIPT.json"
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"output_dir": str(artifact_dir), "summary": report["summary"]}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
