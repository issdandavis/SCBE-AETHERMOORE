"""Run one bounded Lean proof candidate and emit a compact auditable receipt.

This is a trusted-offline gate, not an operating-system sandbox.  Tasks cannot
select imports or add declarations, and obvious metaprogramming and proof
shortcuts are refused before Lean starts.  Public or otherwise untrusted tasks
still require a separate process/container sandbox.  Pre-Lean analysis is
advisory only: it cannot rewrite a candidate or produce ``PROVED``.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any
import unicodedata

ROOT = Path(__file__).resolve().parent
DEFAULT_REPO_ROOT = ROOT.parents[1]
TASK_SCHEMA = "scbe.lean-proof-task.v2"
RECEIPT_SCHEMA = "scbe.lean-proof-gate-receipt.v2"
EXECUTION_PROFILE = "trusted-offline-core-v2"
TONGUE_ORDER = ("ko", "av", "ru", "ca", "um", "dr")
ALLOWED_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})

MAX_INPUT_BYTES = 128 * 1024
MAX_CLAIM_CHARS = 4_096
MAX_PROOF_CHARS = 16_384
MAX_PROOF_LINES = 256
MAX_SOURCE_BINDINGS = 16
MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_SOURCE_PATH_CHARS = 512
MAX_CONTEXT_CHARS = 1_024
MAX_KNOWN_ISSUES = 16
MAX_ISSUE_CHARS = 512
MAX_DIAGNOSTIC_CHARS = 4_096
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 30.0

TASK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
ISSUE_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
EXPECTED_TASK_FIELDS = frozenset(
    {
        "schema",
        "task_id",
        "claim",
        "proof",
        "purpose",
        "proof_rationale",
        "failure_hypothesis",
        "operational_effect",
        "known_issues",
        "source_paths",
    }
)
REQUIRED_TASK_FIELDS = frozenset(
    {
        "schema",
        "task_id",
        "claim",
        "proof",
        "purpose",
        "proof_rationale",
        "failure_hypothesis",
        "operational_effect",
        "known_issues",
    }
)

# These checks reduce the attack surface of the fixed wrapper.  They are not a
# substitute for an OS sandbox and are intentionally more restrictive than Lean.
BANNED_FRAGMENT_PATTERNS = (
    (
        "unfinished proof",
        re.compile(r"(?<![\w'])(?:sorry|admit|sorryAx|native_decide)(?![\w'])"),
    ),
    ("unsafe cast", re.compile(r"(?<![\w'])(?:unsafeCast|lcProof)(?![\w'])")),
    (
        "metaprogramming entry point",
        re.compile(
            r"(?<![\w'])(?:run_tac|elab|macro|syntax|initialize|builtin_initialize|trace|dbg_trace)(?![\w'])"
        ),
    ),
    (
        "effectful namespace",
        re.compile(
            r"(?<![\w'])(?:IO|System|Process|FilePath|Lean\.Elab|Lean\.Meta)(?![\w'])"
        ),
    ),
    (
        "declaration command",
        re.compile(
            r"(?<![\w'])(?:axiom|opaque|theorem|def|abbrev|structure|inductive|class|instance|"
            r"namespace|section|end|import|export|attribute|set_option|open|include|omit)(?![\w'])"
        ),
    ),
    (
        "unsafe or recursive command",
        re.compile(
            r"(?<![\w'])(?:unsafe|partial|extern|foreign|mutual|where|termination_by|decreasing_by|eval|compile)"
            r"(?![\w'])"
        ),
    ),
)


class GateStatus(str, Enum):
    PROVED = "PROVED"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"


class PolicyViolation(ValueError):
    """A task is outside the bounded proof-gate contract."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class KnownIssue:
    code: str
    description: str


@dataclass(frozen=True, slots=True)
class ProofTask:
    task_id: str
    claim: str
    proof: str
    purpose: str
    proof_rationale: str
    failure_hypothesis: str
    operational_effect: str
    known_issues: tuple[KnownIssue, ...]
    source_paths: tuple[str, ...]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_json_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _validate_text_controls(value: str, field: str, *, allow_newline: bool) -> None:
    for character in value:
        if character == "\n" and allow_newline:
            continue
        category = unicodedata.category(character)
        if category.startswith("C") or category in {"Zl", "Zp"}:
            raise PolicyViolation(
                "control_character", f"{field} contains a disallowed control character"
            )


def _validate_fragment(value: str, field: str) -> None:
    if "--" in value or "/-" in value or "-/" in value or "#" in value:
        raise PolicyViolation(
            "comment_or_command_escape", f"{field} contains a comment or command escape"
        )
    for label, pattern in BANNED_FRAGMENT_PATTERNS:
        if pattern.search(value):
            raise PolicyViolation(
                "banned_construct", f"{field} contains a banned {label}"
            )


def _validate_context(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PolicyViolation(f"invalid_{field}", f"{field} must be a non-empty string")
    if value != value.strip() or len(value.splitlines()) != 1:
        raise PolicyViolation(
            f"invalid_{field}_layout", f"{field} must be one trimmed line"
        )
    if len(value) > MAX_CONTEXT_CHARS:
        raise PolicyViolation(
            f"{field}_too_large", f"{field} exceeds {MAX_CONTEXT_CHARS} characters"
        )
    _validate_text_controls(value, field, allow_newline=False)
    if field == "failure_hypothesis" and value.casefold() in {
        "n/a",
        "na",
        "none",
        "nothing",
        "no failure",
    }:
        raise PolicyViolation(
            "missing_failure_hypothesis",
            "failure_hypothesis must state a plausible way the claim or proof could fail",
        )
    return value


def _validate_known_issues(value: object) -> tuple[KnownIssue, ...]:
    if not isinstance(value, list):
        raise PolicyViolation(
            "invalid_known_issues",
            "known_issues must be a list of {code, description} objects",
        )
    if len(value) > MAX_KNOWN_ISSUES:
        raise PolicyViolation(
            "too_many_known_issues", f"known_issues exceeds {MAX_KNOWN_ISSUES} entries"
        )
    issues: list[KnownIssue] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict) or set(item) != {"code", "description"}:
            raise PolicyViolation(
                "invalid_known_issue",
                f"known_issues[{index}] must contain exactly code and description",
            )
        code = item["code"]
        description = item["description"]
        if not isinstance(code, str) or not ISSUE_CODE_RE.fullmatch(code):
            raise PolicyViolation(
                "invalid_known_issue_code",
                f"known_issues[{index}].code must be 1-64 lowercase ASCII identifier characters",
            )
        if not isinstance(description, str) or not description.strip():
            raise PolicyViolation(
                "invalid_known_issue_description",
                f"known_issues[{index}].description must be a non-empty string",
            )
        if description != description.strip() or len(description.splitlines()) != 1:
            raise PolicyViolation(
                "invalid_known_issue_description",
                f"known_issues[{index}].description must be one trimmed line",
            )
        if len(description) > MAX_ISSUE_CHARS:
            raise PolicyViolation(
                "known_issue_too_large",
                f"known_issues[{index}].description exceeds {MAX_ISSUE_CHARS} characters",
            )
        _validate_text_controls(
            description, f"known_issues[{index}].description", allow_newline=False
        )
        issues.append(KnownIssue(code=code, description=description))
    if len({issue.code for issue in issues}) != len(issues):
        raise PolicyViolation(
            "duplicate_known_issue", "known issue codes must be unique"
        )
    return tuple(issues)


def validate_task(data: Mapping[str, object]) -> ProofTask:
    """Validate and normalize one v2 proof task without judging its logic."""

    fields = frozenset(data)
    missing = REQUIRED_TASK_FIELDS - fields
    if missing:
        raise PolicyViolation(
            "missing_task_fields",
            f"missing required fields: {', '.join(sorted(missing))}",
        )
    unknown = fields - EXPECTED_TASK_FIELDS
    if unknown:
        raise PolicyViolation(
            "unknown_task_fields",
            f"unknown fields: {', '.join(sorted(map(str, unknown)))}",
        )
    if data["schema"] != TASK_SCHEMA:
        raise PolicyViolation(
            "unsupported_task_schema", f"schema must be {TASK_SCHEMA}"
        )

    task_id = data["task_id"]
    claim = data["claim"]
    proof = data["proof"]
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise PolicyViolation(
            "invalid_task_id",
            "task_id must be 1-80 lowercase ASCII letters, digits, ., _, or -",
        )
    if not isinstance(claim, str) or not claim.strip():
        raise PolicyViolation("invalid_claim", "claim must be a non-empty string")
    if not isinstance(proof, str) or not proof.strip():
        raise PolicyViolation("invalid_proof", "proof must be a non-empty string")
    if len(claim) > MAX_CLAIM_CHARS:
        raise PolicyViolation(
            "claim_too_large", f"claim exceeds {MAX_CLAIM_CHARS} characters"
        )
    if len(proof) > MAX_PROOF_CHARS:
        raise PolicyViolation(
            "proof_too_large", f"proof exceeds {MAX_PROOF_CHARS} characters"
        )
    if "\r" in claim or "\r" in proof:
        raise PolicyViolation(
            "noncanonical_newline", "claim and proof must use LF newlines"
        )
    if len(claim.splitlines()) != 1 or claim != claim.strip():
        raise PolicyViolation("invalid_claim_layout", "claim must be one trimmed line")
    proof_lines = proof.split("\n")
    if len(proof_lines) > MAX_PROOF_LINES:
        raise PolicyViolation(
            "proof_too_many_lines", f"proof exceeds {MAX_PROOF_LINES} lines"
        )
    if ":=" in claim:
        raise PolicyViolation("claim_assignment_escape", "claim may not contain :=")
    _validate_text_controls(claim, "claim", allow_newline=False)
    _validate_text_controls(proof, "proof", allow_newline=True)
    _validate_fragment(claim, "claim")
    _validate_fragment(proof, "proof")

    purpose = _validate_context(data["purpose"], "purpose")
    proof_rationale = _validate_context(data["proof_rationale"], "proof_rationale")
    failure_hypothesis = _validate_context(
        data["failure_hypothesis"], "failure_hypothesis"
    )
    operational_effect = _validate_context(
        data["operational_effect"], "operational_effect"
    )
    known_issues = _validate_known_issues(data["known_issues"])

    source_paths_value = data.get("source_paths", [])
    if not isinstance(source_paths_value, list) or not all(
        isinstance(item, str) for item in source_paths_value
    ):
        raise PolicyViolation(
            "invalid_source_paths",
            "source_paths must be a list of POSIX-style relative paths",
        )
    if len(source_paths_value) > MAX_SOURCE_BINDINGS:
        raise PolicyViolation(
            "too_many_source_paths",
            f"source_paths exceeds {MAX_SOURCE_BINDINGS} entries",
        )
    if len(set(source_paths_value)) != len(source_paths_value):
        raise PolicyViolation("duplicate_source_path", "source_paths must be unique")
    if any(
        len(source_path) > MAX_SOURCE_PATH_CHARS for source_path in source_paths_value
    ):
        raise PolicyViolation(
            "source_path_too_large",
            f"source path exceeds {MAX_SOURCE_PATH_CHARS} characters",
        )

    return ProofTask(
        task_id=task_id,
        claim=claim,
        proof=proof,
        purpose=purpose,
        proof_rationale=proof_rationale,
        failure_hypothesis=failure_hypothesis,
        operational_effect=operational_effect,
        known_issues=known_issues,
        source_paths=tuple(source_paths_value),
    )


def _delimiter_issue(value: str, field: str) -> dict[str, str] | None:
    pairs = {"(": ")", "[": "]", "{": "}", "⟨": "⟩", "«": "»"}
    closing = {right: left for left, right in pairs.items()}
    stack: list[tuple[str, int]] = []
    in_string = False
    escaped = False
    for index, character in enumerate(value):
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in pairs:
            stack.append((character, index))
        elif character in closing:
            if not stack or stack[-1][0] != closing[character]:
                return {
                    "code": f"unbalanced_{field}_delimiters",
                    "severity": "WARNING",
                    "origin": "preflight",
                    "description": f"{field} has an unmatched {character!r} at character {index}",
                }
            stack.pop()
    if in_string:
        return {
            "code": f"unterminated_{field}_string",
            "severity": "WARNING",
            "origin": "preflight",
            "description": f"{field} contains an unterminated string literal",
        }
    if stack:
        character, index = stack[-1]
        return {
            "code": f"unbalanced_{field}_delimiters",
            "severity": "WARNING",
            "origin": "preflight",
            "description": f"{field} has an unmatched {character!r} at character {index}",
        }
    return None


def analyze_pre_lean(task: ProofTask) -> dict[str, object]:
    """Record advisory observations without changing or judging the candidate."""

    issues: list[dict[str, str]] = [
        {
            "code": issue.code,
            "severity": "KNOWN",
            "origin": "task",
            "description": issue.description,
        }
        for issue in task.known_issues
    ]
    delimiter_issues = [
        issue
        for issue in (
            _delimiter_issue(task.claim, "claim"),
            _delimiter_issue(task.proof, "proof"),
        )
        if issue is not None
    ]
    issues.extend(delimiter_issues)
    if task.source_paths:
        issues.append(
            {
                "code": "runtime_correspondence_unproved",
                "severity": "BOUNDARY",
                "origin": "gate",
                "description": "Source hashes bind files to the receipt but do not prove implementation correspondence.",
            }
        )
    issues.append(
        {
            "code": "trusted_offline_not_os_sandboxed",
            "severity": "BOUNDARY",
            "origin": "gate",
            "description": "The current execution profile is restricted but not an operating-system sandbox.",
        }
    )
    return {
        "authority": "ADVISORY_ONLY",
        "can_prove": False,
        "can_reject_as_false": False,
        "candidate_rewritten": False,
        "logic_verdict": None,
        "checks": [
            {
                "code": "candidate_preservation",
                "status": "PASS",
                "detail": "Claim and proof enter the fixed Lean wrapper verbatim; only proof-line indentation is added.",
            },
            {
                "code": "delimiter_scan",
                "status": "WARN" if delimiter_issues else "PASS",
                "detail": f"{len(delimiter_issues)} structural warning(s); Lean remains authoritative.",
            },
            {
                "code": "counterargument_recorded",
                "status": "PASS",
                "detail": "A pre-registered failure hypothesis is bound into the task hash.",
            },
            {
                "code": "known_issues_recorded",
                "status": "PASS",
                "detail": f"{len(task.known_issues)} task-declared issue(s) are bound into the receipt.",
            },
        ],
        "issues": issues,
    }


def _resolve_source_bindings(
    repo_root: Path, source_paths: tuple[str, ...]
) -> dict[str, str]:
    bindings: dict[str, str] = {}
    resolved_root = repo_root.resolve(strict=True)
    root_casefold = os.path.normcase(str(resolved_root))
    for source_path in source_paths:
        if "\\" in source_path:
            raise PolicyViolation(
                "invalid_source_path", "source_paths must use / separators"
            )
        logical = PurePosixPath(source_path)
        if (
            logical.is_absolute()
            or not logical.parts
            or any(part in {"", ".", ".."} for part in logical.parts)
        ):
            raise PolicyViolation(
                "source_path_outside_repo",
                f"source path is not a clean repo-relative path: {source_path}",
            )
        candidate = resolved_root.joinpath(*logical.parts)
        if candidate.is_symlink():
            raise PolicyViolation(
                "source_path_symlink",
                f"source binding may not be a symlink: {source_path}",
            )
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError as error:
            raise PolicyViolation(
                "source_path_missing", f"source binding does not exist: {source_path}"
            ) from error
        try:
            common = os.path.commonpath(
                (root_casefold, os.path.normcase(str(resolved)))
            )
        except ValueError as error:
            raise PolicyViolation(
                "source_path_outside_repo",
                f"source binding is outside the repo: {source_path}",
            ) from error
        if common != root_casefold or not resolved.is_file():
            raise PolicyViolation(
                "source_path_outside_repo",
                f"source binding is outside the repo: {source_path}",
            )
        if resolved.stat().st_size > MAX_SOURCE_BYTES:
            raise PolicyViolation(
                "source_binding_too_large",
                f"source binding exceeds {MAX_SOURCE_BYTES} bytes: {source_path}",
            )
        bindings[source_path] = _hash_file(resolved)
    return bindings


def build_lean_source(task: ProofTask) -> bytes:
    proof = "\n".join(f"  {line}" if line else "" for line in task.proof.split("\n"))
    source = (
        "set_option autoImplicit false\n\n"
        "namespace SCBEProofTask\n\n"
        f"theorem checked : {task.claim} := by\n"
        f"{proof}\n"
        "#print axioms SCBEProofTask.checked\n\n"
        "end SCBEProofTask\n"
    )
    return source.encode("utf-8")


def _load_tokenizer(repo_root: Path) -> tuple[Any, Path, str]:
    source_path = (repo_root / "src" / "crypto" / "sacred_tongues.py").resolve(
        strict=True
    )
    source_hash = _hash_file(source_path)
    module_name = f"_scbe_sacred_tongues_{source_hash[:16]}"
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, source_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("could not load Sacred Tongue tokenizer module")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
    return module.SacredTongueTokenizer(module.TONGUES), source_path, source_hash


def _hash_tokens(tokens: list[str]) -> str:
    digest = hashlib.sha256()
    for token in tokens:
        encoded = token.encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _tokenizer_receipt(repo_root: Path, source_bytes: bytes) -> dict[str, object]:
    tokenizer, source_path, source_hash = _load_tokenizer(repo_root)
    tongues: dict[str, object] = {}
    for code in TONGUE_ORDER:
        tokens = tokenizer.encode_bytes(code, source_bytes)
        recovered = tokenizer.decode_tokens(code, tokens)
        if recovered != source_bytes:
            raise RuntimeError(f"Sacred Tongue round trip failed for {code}")
        tongues[code] = {
            "name": tokenizer.tongues[code].name,
            "token_count": len(tokens),
            "tokens_sha256": _hash_tokens(tokens),
            "roundtrip_ok": True,
        }
    return {
        "source_path": source_path.relative_to(repo_root.resolve()).as_posix(),
        "source_sha256": source_hash,
        "canonical_bytes_sha256": _sha256(source_bytes),
        "tongues": tongues,
        "interpretation": "Six reversible labels of the same bytes; no additional entropy or proof strength.",
    }


def _lean_environment(temp_dir: Path) -> dict[str, str]:
    environment: dict[str, str] = {
        "LEAN_NUM_THREADS": "1",
        "LEAN_ABORT_ON_PANIC": "1",
        "TEMP": str(temp_dir),
        "TMP": str(temp_dir),
    }
    for key in ("PATH", "SystemRoot", "WINDIR", "PATHEXT", "COMSPEC"):
        value = os.environ.get(key)
        if value:
            environment[key] = value
    return environment


def _run_process(
    args: list[str],
    *,
    cwd: Path,
    environment: Mapping[str, str],
    timeout_seconds: float,
) -> subprocess.CompletedProcess[str]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    return subprocess.run(
        args,
        cwd=cwd,
        env=dict(environment),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
        shell=False,
        creationflags=creationflags,
    )


def _normalize_diagnostics(
    result: subprocess.CompletedProcess[str], temp_dir: Path, source_path: Path
) -> str:
    diagnostic = "\n".join(
        part for part in (result.stdout.strip(), result.stderr.strip()) if part
    ).replace("\r\n", "\n")
    for spelling in (
        str(source_path),
        source_path.as_posix(),
        str(temp_dir),
        temp_dir.as_posix(),
    ):
        diagnostic = diagnostic.replace(spelling, "<TASK>")
    return diagnostic


def _diagnostic_receipt(diagnostic: str) -> dict[str, object]:
    encoded = diagnostic.encode("utf-8")
    return {
        "bytes": len(encoded),
        "sha256": _sha256(encoded),
        "excerpt": diagnostic[:MAX_DIAGNOSTIC_CHARS],
        "truncated": len(diagnostic) > MAX_DIAGNOSTIC_CHARS,
    }


def _parse_axioms(output: str) -> list[str] | None:
    name = "SCBEProofTask.checked"
    if re.search(rf"'{re.escape(name)}' does not depend on any axioms", output):
        return []
    match = re.search(
        rf"'{re.escape(name)}' depends on axioms:\s*\[([^\]]*)\]", output, re.DOTALL
    )
    if match is None:
        return None
    return sorted(item.strip() for item in match.group(1).split(",") if item.strip())


def _new_receipt(
    data: Mapping[str, object], raw_input_sha256: str | None
) -> dict[str, object]:
    canonical = _canonical_json_bytes(data)
    claim = data.get("claim")
    proof = data.get("proof")
    task_id = data.get("task_id")
    known_issues = data.get("known_issues")

    def context_value(field: str) -> str | None:
        value = data.get(field)
        return value if isinstance(value, str) else None

    return {
        "schema": RECEIPT_SCHEMA,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": GateStatus.BLOCKED.value,
        "reason_code": "not_evaluated",
        "meaning": "The gate did not complete an admissible Lean check.",
        "task": {
            "schema": (
                data.get("schema") if isinstance(data.get("schema"), str) else None
            ),
            "task_id": task_id if isinstance(task_id, str) else None,
            "canonical_sha256": _sha256(canonical),
            "input_sha256": raw_input_sha256 or _sha256(canonical),
            "claim_sha256": (
                _sha256(claim.encode("utf-8")) if isinstance(claim, str) else None
            ),
            "proof_sha256": (
                _sha256(proof.encode("utf-8")) if isinstance(proof, str) else None
            ),
            "source_bindings": {},
        },
        "explanation": {
            "provenance": "Task-authored context is hash-bound but is not itself a Lean proof.",
            "purpose": context_value("purpose"),
            "why_expected_to_prove": context_value("proof_rationale"),
            "how_it_might_fail": context_value("failure_hypothesis"),
            "claimed_operational_effect": context_value("operational_effect"),
            "operational_effect_verified_by_lean": False,
            "known_issues": known_issues if isinstance(known_issues, list) else None,
            "outcome_basis": {
                "authority": "NOT_REACHED",
                "reason_code": "not_evaluated",
                "why": "The gate has not evaluated the task.",
            },
        },
        "policy": {
            "execution_profile": EXECUTION_PROFILE,
            "proof_authority": "Lean kernel plus the recorded axiom allowlist",
            "preflight_authority": "ADVISORY_ONLY",
            "preflight_can_prove": False,
            "preflight_can_reject_as_false": False,
            "candidate_rewriting_allowed": False,
            "sandboxed": False,
            "public_untrusted_input_allowed": False,
            "task_selected_imports": False,
            "allowed_axioms": sorted(ALLOWED_AXIOMS),
            "limits": {
                "input_bytes": MAX_INPUT_BYTES,
                "claim_chars": MAX_CLAIM_CHARS,
                "proof_chars": MAX_PROOF_CHARS,
                "proof_lines": MAX_PROOF_LINES,
                "context_chars_per_field": MAX_CONTEXT_CHARS,
                "known_issues": MAX_KNOWN_ISSUES,
                "source_bindings": MAX_SOURCE_BINDINGS,
                "timeout_seconds": MAX_TIMEOUT_SECONDS,
            },
            "evidence_boundary": (
                "Only Lean can produce PROVED. PROVED means Lean accepted this exact declaration under the "
                "recorded tool and axiom policy. Preflight observations never change the candidate or verdict. "
                "REJECTED means only that Lean did not accept the supplied proof; it does not prove the claim false. "
                "BLOCKED means the policy or execution boundary prevented a proof decision."
            ),
        },
        "implementation": {"gate_sha256": _hash_file(Path(__file__).resolve())},
    }


def _set_outcome(
    receipt: dict[str, object], status: GateStatus, reason_code: str, meaning: str
) -> None:
    receipt["status"] = status.value
    receipt["reason_code"] = reason_code
    receipt["meaning"] = meaning
    explanation = receipt.get("explanation")
    if isinstance(explanation, dict):
        authority = {
            GateStatus.PROVED: "LEAN_KERNEL",
            GateStatus.REJECTED: "LEAN_CHECK",
            GateStatus.BLOCKED: "ADMISSION_POLICY_OR_EXECUTION",
        }[status]
        explanation["outcome_basis"] = {
            "authority": authority,
            "reason_code": reason_code,
            "why": meaning,
        }


def run_proof_task(
    data: Mapping[str, object],
    *,
    repo_root: Path,
    lean_executable: Path | None,
    timeout_seconds: float = 10.0,
    raw_input_sha256: str | None = None,
) -> dict[str, object]:
    """Evaluate a validated task and return a receipt without writing it."""

    receipt = _new_receipt(data, raw_input_sha256)
    try:
        task = validate_task(data)
        if not MIN_TIMEOUT_SECONDS <= timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise PolicyViolation(
                "invalid_timeout",
                f"timeout must be between {MIN_TIMEOUT_SECONDS:g} and {MAX_TIMEOUT_SECONDS:g} seconds",
            )
        resolved_repo = repo_root.resolve(strict=True)
        if not resolved_repo.is_dir():
            raise PolicyViolation("repo_root_invalid", "repo_root must be a directory")
    except (PolicyViolation, FileNotFoundError) as error:
        code = error.code if isinstance(error, PolicyViolation) else "repo_root_missing"
        _set_outcome(receipt, GateStatus.BLOCKED, code, str(error))
        return receipt

    receipt["preflight"] = analyze_pre_lean(task)
    try:
        source_bindings = _resolve_source_bindings(resolved_repo, task.source_paths)
    except PolicyViolation as error:
        _set_outcome(receipt, GateStatus.BLOCKED, error.code, str(error))
        return receipt

    task_receipt = receipt["task"]
    assert isinstance(task_receipt, dict)
    task_receipt["source_bindings"] = source_bindings
    source_bytes = build_lean_source(task)
    receipt["generated_source"] = {
        "bytes": len(source_bytes),
        "sha256": _sha256(source_bytes),
    }
    try:
        receipt["tokenizer"] = _tokenizer_receipt(resolved_repo, source_bytes)
    except Exception as error:
        _set_outcome(
            receipt, GateStatus.BLOCKED, "tokenizer_verification_failed", str(error)
        )
        return receipt

    if lean_executable is None:
        _set_outcome(
            receipt,
            GateStatus.BLOCKED,
            "lean_unavailable",
            "no Lean executable was supplied or found",
        )
        return receipt
    try:
        resolved_lean = lean_executable.resolve(strict=True)
    except FileNotFoundError:
        _set_outcome(
            receipt,
            GateStatus.BLOCKED,
            "lean_unavailable",
            "the Lean executable does not exist",
        )
        return receipt
    if not resolved_lean.is_file():
        _set_outcome(
            receipt,
            GateStatus.BLOCKED,
            "lean_unavailable",
            "the Lean executable is not a file",
        )
        return receipt

    with tempfile.TemporaryDirectory(prefix="scbe-lean-gate-") as temporary:
        temp_dir = Path(temporary)
        environment = _lean_environment(temp_dir)
        try:
            version_result = _run_process(
                [str(resolved_lean), "--version"],
                cwd=temp_dir,
                environment=environment,
                timeout_seconds=min(timeout_seconds, 5.0),
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            reason = (
                "lean_timeout"
                if isinstance(error, subprocess.TimeoutExpired)
                else "lean_launch_failed"
            )
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                reason,
                "Lean could not be started within the gate boundary",
            )
            return receipt
        if version_result.returncode != 0:
            diagnostic = _normalize_diagnostics(
                version_result, temp_dir, temp_dir / "Task.lean"
            )
            receipt["diagnostics"] = _diagnostic_receipt(diagnostic)
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                "lean_version_failed",
                "Lean did not report a usable version",
            )
            return receipt

        receipt["lean"] = {
            "version": version_result.stdout.strip() or version_result.stderr.strip(),
            "executable_sha256": _hash_file(resolved_lean),
            "accepted": False,
            "return_code": None,
            "duration_ms": None,
            "axioms": None,
        }
        source_path = temp_dir / "Task.lean"
        source_path.write_bytes(source_bytes)
        started = time.perf_counter()
        try:
            result = _run_process(
                [str(resolved_lean), str(source_path)],
                cwd=temp_dir,
                environment=environment,
                timeout_seconds=timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            lean_receipt = receipt["lean"]
            assert isinstance(lean_receipt, dict)
            lean_receipt["duration_ms"] = round(
                (time.perf_counter() - started) * 1000, 3
            )
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                "lean_timeout",
                "Lean exceeded the bounded task timeout",
            )
            return receipt
        except OSError:
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                "lean_launch_failed",
                "Lean could not execute the task",
            )
            return receipt

        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        diagnostic = _normalize_diagnostics(result, temp_dir, source_path)
        receipt["diagnostics"] = _diagnostic_receipt(diagnostic)
        lean_receipt = receipt["lean"]
        assert isinstance(lean_receipt, dict)
        lean_receipt["return_code"] = result.returncode
        lean_receipt["duration_ms"] = elapsed_ms
        if result.returncode != 0:
            if "error:" in diagnostic.lower():
                diagnostic_receipt = receipt["diagnostics"]
                assert isinstance(diagnostic_receipt, dict)
                _set_outcome(
                    receipt,
                    GateStatus.REJECTED,
                    "lean_rejected_candidate",
                    f"Lean returned {result.returncode} with diagnostic "
                    f"{diagnostic_receipt['sha256']}. This does not establish that the claim is false.",
                )
            else:
                _set_outcome(
                    receipt,
                    GateStatus.BLOCKED,
                    "lean_execution_failed",
                    "Lean exited without a normal proof rejection diagnostic.",
                )
            return receipt

        axioms = _parse_axioms(diagnostic)
        if axioms is None:
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                "axiom_report_missing",
                "Lean accepted the source but did not emit the required axiom report.",
            )
            return receipt
        lean_receipt["accepted"] = True
        lean_receipt["axioms"] = axioms
        disallowed = sorted(set(axioms) - ALLOWED_AXIOMS)
        if disallowed:
            _set_outcome(
                receipt,
                GateStatus.BLOCKED,
                "disallowed_axiom_dependency",
                f"Lean accepted the proof, but its axiom policy rejected: {', '.join(disallowed)}",
            )
            return receipt
        _set_outcome(
            receipt,
            GateStatus.PROVED,
            "lean_accepted",
            f"Lean accepted generated source {receipt['generated_source']['sha256']} and reported allowed axiom "
            f"dependencies {axioms}. Preflight supplied no part of the proof verdict.",
        )
        return receipt


def write_receipt(path: Path, receipt: Mapping[str, object]) -> None:
    """Write one immutable JSON receipt atomically."""

    if path.exists():
        raise FileExistsError(f"refusing to overwrite receipt: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (
        json.dumps(
            receipt, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        )
        + "\n"
    )
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            temporary_path = Path(handle.name)
        # Linking a completed same-directory temporary file is atomic and fails
        # if another writer created the immutable destination in the meantime.
        os.link(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _input_error_receipt(
    raw_sha256: str | None, reason_code: str, meaning: str
) -> dict[str, object]:
    receipt = _new_receipt({}, raw_sha256)
    _set_outcome(receipt, GateStatus.BLOCKED, reason_code, meaning)
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Proof-task JSON")
    parser.add_argument(
        "--output", type=Path, required=True, help="New immutable receipt JSON"
    )
    parser.add_argument(
        "--repo", type=Path, default=DEFAULT_REPO_ROOT, help="SCBE repository root"
    )
    parser.add_argument(
        "--lean",
        type=Path,
        default=Path(shutil.which("lean")) if shutil.which("lean") else None,
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error(f"refusing to overwrite receipt: {args.output}")

    raw_hash: str | None = None
    try:
        if args.input.stat().st_size > MAX_INPUT_BYTES:
            raw_hash = _hash_file(args.input)
            receipt = _input_error_receipt(
                raw_hash, "input_too_large", f"input exceeds {MAX_INPUT_BYTES} bytes"
            )
        else:
            raw = args.input.read_bytes()
            raw_hash = _sha256(raw)
            decoded = raw.decode("utf-8")
            data = json.loads(
                decoded,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"invalid JSON constant: {value}")
                ),
            )
            if not isinstance(data, dict):
                receipt = _input_error_receipt(
                    raw_hash, "invalid_task_object", "input JSON must be an object"
                )
            else:
                receipt = run_proof_task(
                    data,
                    repo_root=args.repo,
                    lean_executable=args.lean,
                    timeout_seconds=args.timeout,
                    raw_input_sha256=raw_hash,
                )
    except FileNotFoundError:
        receipt = _input_error_receipt(
            raw_hash, "input_missing", "input task file does not exist"
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        receipt = _input_error_receipt(
            raw_hash, "invalid_json", "input is not valid UTF-8 JSON"
        )

    write_receipt(args.output, receipt)
    print(f"{receipt['status']}: {receipt['reason_code']}")
    print(args.output)
    return {
        GateStatus.PROVED.value: 0,
        GateStatus.REJECTED.value: 1,
        GateStatus.BLOCKED.value: 2,
    }[str(receipt["status"])]


if __name__ == "__main__":
    raise SystemExit(main())
