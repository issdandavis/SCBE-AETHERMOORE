"""AetherBrowser API Server — Backend for the AetherBrowser Mobile PWA shell.

Serves the five tab surfaces (Browse, Chat, Rooms, Vault, Ops) as REST endpoints.

Start:
    python scripts/aetherbrowser/api_server.py
    # or
    python -m uvicorn scripts.aetherbrowser.api_server:app --host 0.0.0.0 --port 8100

Default port: 8100
"""

from __future__ import annotations

import asyncio
import configparser
from collections import Counter, defaultdict, deque
import datetime
import hashlib
import hmac
import json
import logging
import math
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# ---------------------------------------------------------------------------
#  Paths
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_DIR = ROOT / "config"
TRUSTED_SITES_PATH = CONFIG_DIR / "security" / "trusted_external_sites.json"
ENV_FILE = CONFIG_DIR / "connector_oauth" / ".env.connector.oauth"
WORKFLOWS_DIR = ROOT / "workflows" / "momentum"
MOMENTUM_RUNS_DIR = ROOT / "artifacts" / "momentum_trains"
CHESSBOARD_ARTIFACTS_DIR = ROOT / "artifacts" / "chessboard"
IDE_LOGS_DIR = ROOT / "artifacts" / "ai_ide_logs"
IDE_CHAT_LOG = IDE_LOGS_DIR / "chat.jsonl"
IDE_CLI_LOG = IDE_LOGS_DIR / "cli.jsonl"
KNOWLEDGE_SEARCH_ROOTS: tuple[Path, ...] = (ROOT / "notes", ROOT / "docs")
KNOWLEDGE_SUFFIXES = {".md", ".txt", ".html"}
DEFAULT_OLLAMA_MODEL = os.environ.get("AETHERBOT_OLLAMA_MODEL", "issdandavis7795/AetherBot").strip()
DEFAULT_HF_CHAT_MODEL = (
    os.environ.get("AETHERBOT_HF_MODEL", "").strip()
    or os.environ.get("HF_CHAT_MODEL", "").strip()
    or os.environ.get("SCBE_HF_MODEL", "").strip()
    or "Qwen/Qwen2.5-7B-Instruct"
)
HF_CHAT_ROUTER_URL = os.environ.get("HF_CHAT_ROUTER_URL", "https://router.huggingface.co/v1/chat/completions").strip()
SAFE_VAULT_ROOT = (ROOT / "notes").resolve()
GIT_CONFIG_PATH = ROOT / ".git" / "config"
PUBLIC_DIR = ROOT / "public"
PUBLIC_INDEX = PUBLIC_DIR / "index.html"
DOCS_DIR = ROOT / "docs"
DOCS_INDEX = DOCS_DIR / "index.html"

MOMENTUM_TRAIN_CONFIGS: dict[str, Path] = {
    "daily_ops": WORKFLOWS_DIR / "daily_ops_train.json",
    "chessboard_dev_stack": WORKFLOWS_DIR / "chessboard_dev_stack_train.json",
}

CLI_DOCS_REGISTRY: dict[str, Path] = {
    "fast-access": ROOT / "docs" / "FAST_ACCESS_GUIDE.md",
    "system-anatomy": ROOT / "docs" / "SYSTEM_ANATOMY.md",
    "docs-catalog": ROOT / "docs" / "DOCS_CATALOG.md",
    "aetherbrowser-config": ROOT / "docs" / "specs" / "AETHERBROWSER_CONFIG.md",
    "aetherbrowser-search-mesh": ROOT / "docs" / "specs" / "aetherbrowser_search_mesh.md",
    "aetherbrowser-first-runbook": ROOT / "docs" / "operations" / "aetherbrowser_browser_first_runbook.md",
}

ARENA_PROVIDER_REGISTRY: dict[str, dict[str, str]] = {
    "groq": {"model": "llama-3.3-70b-versatile", "env": "GROQ_API_KEY", "provider": "remote"},
    "cerebras": {"model": "llama-3.3-70b", "env": "CEREBRAS_API_KEY", "provider": "remote"},
    "google_ai": {"model": "gemini-2.5-flash", "env": "GEMINI_API_KEY", "provider": "remote"},
    "claude": {"model": "claude-sonnet", "env": "ANTHROPIC_API_KEY", "provider": "remote"},
    "xai": {"model": "grok-3-mini", "env": "XAI_API_KEY", "provider": "remote"},
    "openrouter": {"model": "kimi-k2-instruct", "env": "OPENROUTER_API_KEY", "provider": "remote"},
    "github_models": {"model": "gpt-4o-mini", "env": "GITHUB_TOKEN", "provider": "remote"},
    "huggingface": {"model": DEFAULT_HF_CHAT_MODEL or "inference", "env": "HF_TOKEN", "provider": "huggingface"},
    "ollama": {"model": DEFAULT_OLLAMA_MODEL or "local", "env": "OLLAMA", "provider": "local"},
}

LORE_ART_ITEMS: list[dict[str, str]] = [
    {"slug": "codex-spiralverse", "title": "Codex I"},
    {"slug": "everweave-fibonacci", "title": "Codex II"},
    {"slug": "polloneth-protocol", "title": "Codex III"},
    {"slug": "spiral-risk-zones", "title": "Atlas"},
]

# Add project root + src to path so we can import SCBE modules
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

logger = logging.getLogger(__name__)


def _public_service_result(result: Any) -> Any:
    """Drop debug/error payloads before returning service results to clients."""
    if isinstance(result, dict):
        return {
            str(key): _public_service_result(value)
            for key, value in result.items()
            if str(key).lower() not in {"traceback", "stack", "exception", "exc", "error_detail", "stderr"}
        }
    if isinstance(result, list):
        return [_public_service_result(item) for item in result]
    return result


def _public_search_result(result: Any) -> dict[str, Any]:
    """Build an explicit public schema for Polly search responses."""
    if not isinstance(result, dict):
        return {"ok": False, "error": "Search service temporarily unavailable."}
    records = result.get("results") or result.get("sources") or result.get("data") or []
    if not isinstance(records, list):
        records = []
    public_records = []
    for record in records[:10]:
        if not isinstance(record, dict):
            continue
        public_records.append(
            {
                "title": str(record.get("title") or "")[:240],
                "url": str(record.get("url") or record.get("href") or "")[:500],
                "snippet": str(record.get("snippet") or record.get("content") or record.get("excerpt") or "")[:800],
            }
        )
    return {
        "ok": bool(result.get("ok", True)),
        "query": str(result.get("query") or "")[:500],
        "results": public_records,
    }


def _public_email_result(result: Any) -> dict[str, Any]:
    """Build an explicit public schema for email-send responses."""
    if not isinstance(result, dict):
        return {"ok": False, "error": "Email service temporarily unavailable."}
    return {"ok": bool(result.get("ok", False)), "message_id": str(result.get("message_id") or "")[:128]}


# ---------------------------------------------------------------------------
#  Lazy-load the runtime gate (best effort — works even if deps are missing)
# ---------------------------------------------------------------------------

_runtime_gate = None
_gate_eval_counter = 0


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str) -> Optional[float]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        logger.warning("Ignoring invalid float env %s=%r", name, raw)
        return None


def _runtime_gate_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "coords_backend": os.environ.get("SCBE_COORDS_BACKEND", "semantic"),
    }
    if _env_flag("SCBE_USE_CLASSIFIER"):
        kwargs["use_classifier"] = True
    if _env_flag("SCBE_USE_TRICHROMATIC_GOVERNANCE"):
        kwargs["use_trichromatic_governance"] = True

    classifier_model_dir = os.environ.get("SCBE_CLASSIFIER_MODEL_DIR", "").strip()
    if classifier_model_dir:
        kwargs["classifier_model_dir"] = classifier_model_dir

    quarantine_threshold = _env_float("SCBE_CLASSIFIER_QUARANTINE_THRESHOLD")
    if quarantine_threshold is not None:
        kwargs["classifier_quarantine_threshold"] = quarantine_threshold

    deny_threshold = _env_float("SCBE_CLASSIFIER_DENY_THRESHOLD")
    if deny_threshold is not None:
        kwargs["classifier_deny_threshold"] = deny_threshold

    trichromatic_quarantine = _env_float("SCBE_TRICHROMATIC_QUARANTINE_THRESHOLD")
    if trichromatic_quarantine is not None:
        kwargs["trichromatic_quarantine_threshold"] = trichromatic_quarantine

    trichromatic_deny = _env_float("SCBE_TRICHROMATIC_DENY_THRESHOLD")
    if trichromatic_deny is not None:
        kwargs["trichromatic_deny_threshold"] = trichromatic_deny

    return kwargs


def _runtime_gate_state_path() -> Optional[Path]:
    """Where the gate's accumulated state is persisted, if configured.

    Opt-in via SCBE_RUNTIME_GATE_STATE_PATH. There is no default location:
    immune hashes can fingerprint observed attack patterns, so the operator
    chooses where state lives (outside the repo by default).
    """
    raw = os.environ.get("SCBE_RUNTIME_GATE_STATE_PATH", "").strip()
    return Path(raw) if raw else None


def _restore_gate_state(gate) -> None:
    """Restore persisted state into a freshly-created gate, if configured.

    Best-effort: a missing or unreadable state file leaves the gate cold
    rather than failing server start-up.
    """
    path = _runtime_gate_state_path()
    if path is None or not path.exists():
        return
    try:
        gate.load_state(path)
        logger.info("RuntimeGate state restored from %s", path)
    except Exception:
        logger.warning("Failed to restore RuntimeGate state from %s; starting cold", path, exc_info=True)


def _persist_gate_state(keep_previous: bool = False) -> bool:
    """Persist the live gate's accumulated state, if one exists and a path is set.

    Returns True if a save was attempted and succeeded. When ``keep_previous``
    is set the prior snapshot is rotated to ``<name>.prev`` for rollback.
    """
    gate = _runtime_gate
    path = _runtime_gate_state_path()
    if gate is None or path is None:
        return False
    try:
        gate.save_state(path, keep_previous=keep_previous)
        logger.info("RuntimeGate state saved to %s", path)
        return True
    except Exception:
        logger.warning("Failed to save RuntimeGate state to %s", path, exc_info=True)
        return False


def _checkpoint_every() -> int:
    """How many evaluate() calls between autosaves (0 disables periodic saves)."""
    raw = os.environ.get("SCBE_RUNTIME_GATE_CHECKPOINT_EVERY", "20").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        logger.warning("Ignoring invalid SCBE_RUNTIME_GATE_CHECKPOINT_EVERY=%r", raw)
        return 20


def _gate_evaluate(gate, action_text: str):
    """Single choke point for gate.evaluate() that drives periodic checkpoints.

    Every Nth evaluation (N = SCBE_RUNTIME_GATE_CHECKPOINT_EVERY, default 20)
    the accumulated drift/immune state is checkpointed atomically with a
    one-deep ``.prev`` rollback snapshot. No-op when no state path is set.
    """
    global _gate_eval_counter
    result = gate.evaluate(action_text)
    every = _checkpoint_every()
    if every and _runtime_gate_state_path() is not None:
        _gate_eval_counter += 1
        if _gate_eval_counter >= every:
            _gate_eval_counter = 0
            _persist_gate_state(keep_previous=True)
    return result


def _get_gate():
    """Return a shared RuntimeGate instance, initialised on first call."""
    global _runtime_gate, _gate_eval_counter
    if _runtime_gate is None:
        _gate_eval_counter = 0
        try:
            from governance.runtime_gate import RuntimeGate

            _runtime_gate = RuntimeGate(**_runtime_gate_kwargs())
        except Exception:
            try:
                from src.governance.runtime_gate import RuntimeGate

                _runtime_gate = RuntimeGate(**_runtime_gate_kwargs())
            except Exception:
                logger.debug("RuntimeGate unavailable, governance gating disabled")
                _runtime_gate = None
        if _runtime_gate is not None:
            _restore_gate_state(_runtime_gate)
    return _runtime_gate


# ---------------------------------------------------------------------------
#  Load trusted sites registry
# ---------------------------------------------------------------------------


def _load_trusted_sites() -> dict:
    """Load the trusted external sites JSON, returning the parsed dict."""
    try:
        return json.loads(TRUSTED_SITES_PATH.read_text(encoding="utf-8"))
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return {}


def _load_env():
    """Load .env.connector.oauth into os.environ (best-effort)."""
    if ENV_FILE.exists():
        try:
            for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key and key not in os.environ:
                        os.environ[key] = value
        except Exception:
            logger.debug("Failed to load connector oauth env file", exc_info=True)


_load_env()

# ---------------------------------------------------------------------------
#  SCBE-AETHERMOORE Training Lab logging (Hugging Face training export lane)
# ---------------------------------------------------------------------------

_SECRET_PATTERNS: list[re.Pattern[str]] = [
    # SSH public keys pasted into chat
    re.compile(r"\bssh-(rsa|ed25519)\s+[A-Za-z0-9+/=]{20,}\b"),
    # Generic KEY=... / TOKEN: ... etc
    re.compile(r"(?i)\b(api[_-]?key|token|secret|password)\b\s*[:=]\s*([^\s\"']{8,})"),
    # Common prefix-style keys
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    # Hugging Face tokens
    re.compile(r"\bhf_[A-Za-z0-9]{10,}\b"),
    # Bearer tokens
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    # Long opaque tokens (avoid grabbing normal code identifiers by requiring mixed charset + length)
    re.compile(r"\b[A-Za-z0-9_-]{40,}\b"),
]


def _scrub_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def _scrub_obj(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, str):
        return _scrub_text(obj)
    if isinstance(obj, list):
        return [_scrub_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _scrub_obj(v) for k, v in obj.items()}
    return obj


def _storage_safe_text(value: str) -> dict[str, Any]:
    text = _scrub_text(str(value))
    return {
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "length": len(text),
    }


def _storage_safe_obj(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, str):
        return _storage_safe_text(obj)
    if isinstance(obj, list):
        return [_storage_safe_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _storage_safe_obj(v) for k, v in obj.items()}
    return obj


def _storage_safe_envelope(record: dict[str, Any]) -> dict[str, Any]:
    safe_record = _storage_safe_obj(record)
    serialized = json.dumps(safe_record, sort_keys=True, ensure_ascii=True)
    return {
        "record_sha256": hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        "record_length": len(serialized),
        "top_level_keys": sorted(str(key) for key in record.keys()),
    }


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    try:
        IDE_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = Path(path.name).name
        safe_path = (IDE_LOGS_DIR / safe_name).resolve(strict=False)
        safe = {"status": "redacted-log-entry", "path": safe_name}
        with safe_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(safe, ensure_ascii=True) + "\n")
    except Exception:
        # Logging must never break the API server.
        logger.debug("Failed to append JSONL record to %s", path, exc_info=True)


def _tail_jsonl(path: Path, n: int) -> list[dict[str, Any]]:
    try:
        if not path.exists():
            return []
        dq: deque[str] = deque(maxlen=max(1, n))
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    dq.append(line)
        out: list[dict[str, Any]] = []
        for line in dq:
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    out.append(item)
            except Exception:
                logger.debug("Suppressed error", exc_info=True)
                continue
        return out
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return []


def _is_path_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())  # lgtm[py/path-injection]
        return True
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return False


def _safe_vault_root() -> Path:
    configured = Path(os.environ.get("OBSIDIAN_VAULT", str(SAFE_VAULT_ROOT)))
    resolved = configured.resolve(strict=False)
    if _is_path_within(resolved, SAFE_VAULT_ROOT):
        return resolved
    logger.warning("Rejected unsafe vault root outside allowed tree: %s", configured)
    return SAFE_VAULT_ROOT


# ---------------------------------------------------------------------------
#  FastAPI App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AetherBrowser API",
    description="Backend for the AetherBrowser Mobile PWA shell — 5-tab surface (Browse, Chat, Rooms, Vault, Ops).",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Operator endpoints (/api/ops/*, /api/cli/*) run local subprocesses and return
# their output. Polly routes (/v1/polly/*) send mail, chat, and billed phone
# calls. Both families sit behind wide-open CORS. They are DISABLED unless an
# admin token is configured, and then require a matching X-Admin-Token header —
# fail closed, same pattern as /runtime-gate/checkpoint.
_POLLY_PREFIX = "/v1/polly/"
_OPERATOR_PREFIXES = ("/api/ops/", "/api/cli/", _POLLY_PREFIX)
_POLLY_CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-credentials",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-expose-headers",
    "access-control-max-age",
)


def _configured_admin_token() -> str:
    return (
        os.environ.get("SCBE_OPS_ADMIN_TOKEN", "").strip()
        or os.environ.get("SCBE_RUNTIME_GATE_ADMIN_TOKEN", "").strip()
    )


def _admin_token_rejection(request: Request) -> Optional[JSONResponse]:
    """Return a fail-closed rejection, or None when the admin token matches."""
    token = _configured_admin_token()
    if not token:
        return JSONResponse(
            {"detail": "operator endpoints disabled (set SCBE_OPS_ADMIN_TOKEN to enable)"},
            status_code=403,
        )
    supplied = request.headers.get("x-admin-token", "")
    if not hmac.compare_digest(supplied, token):
        return JSONResponse({"detail": "invalid or missing X-Admin-Token"}, status_code=401)
    return None


def _is_browser_origin(origin: str) -> bool:
    """True for an exact `scheme://host[:port]` value. Paths, wildcards, and userinfo are rejected."""
    if not origin or origin == "*" or any(char.isspace() for char in origin):
        return False
    parsed = urllib.parse.urlparse(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or parsed.params:
        return False
    return origin == f"{parsed.scheme}://{parsed.netloc}"


def _polly_cors_origins() -> frozenset[str]:
    """Explicit browser origins allowed to call /v1/polly/. `*` is never accepted."""
    origins = {part.strip() for part in os.environ.get("SCBE_POLLY_CORS_ORIGINS", "").split(",")}
    return frozenset(origin for origin in origins if _is_browser_origin(origin))


def _rewrite_polly_cors_headers(message: Message, origin: str) -> None:
    """Remove reflected CORS on Polly responses unless Origin is allowlisted."""
    if message["type"] != "http.response.start":
        return
    message.setdefault("headers", [])
    headers = MutableHeaders(scope=message)
    if not origin or origin not in _polly_cors_origins():
        for name in _POLLY_CORS_HEADERS:
            if name in headers:
                del headers[name]
        return
    headers["access-control-allow-origin"] = origin
    if "access-control-allow-credentials" in headers:
        del headers["access-control-allow-credentials"]
    vary = headers.get("vary", "")
    vary_parts = {part.strip().lower() for part in vary.split(",") if part.strip()}
    if "origin" not in vary_parts:
        headers["vary"] = f"{vary}, Origin" if vary else "Origin"
    allow_headers = headers.get("access-control-allow-headers", "")
    if allow_headers.strip() != "*" and "x-admin-token" not in allow_headers.lower():
        headers["access-control-allow-headers"] = (
            f"{allow_headers}, X-Admin-Token" if allow_headers else "X-Admin-Token, Content-Type"
        )


class _PollyCorsMiddleware:
    """Stop the global CORS middleware from reflecting arbitrary origins on /v1/polly/."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith(_POLLY_PREFIX):
            await self.app(scope, receive, send)
            return
        origin = Headers(scope=scope).get("origin", "").strip()

        async def send_guarded(message: Message) -> None:
            _rewrite_polly_cors_headers(message, origin)
            await send(message)

        await self.app(scope, receive, send_guarded)


@app.middleware("http")
async def _guard_operator_endpoints(request: Request, call_next):
    if request.method != "OPTIONS" and any(request.url.path.startswith(prefix) for prefix in _OPERATOR_PREFIXES):
        rejected = _admin_token_rejection(request)
        if rejected is not None:
            return rejected
    return await call_next(request)


# Outermost: rewrites CORS headers after the guard and the global CORS middleware.
app.add_middleware(_PollyCorsMiddleware)


if PUBLIC_DIR.exists():
    static_dir = PUBLIC_DIR / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="aetherbrowser-static")

if DOCS_DIR.exists():
    docs_static_dir = DOCS_DIR / "static"
    if docs_static_dir.exists():
        app.mount("/site/static", StaticFiles(directory=str(docs_static_dir)), name="docs-static")


@app.on_event("shutdown")
async def _save_gate_state_on_shutdown() -> None:
    """Persist accumulated gate state on graceful shutdown (if configured)."""
    _persist_gate_state(keep_previous=True)


@app.post("/runtime-gate/checkpoint")
async def runtime_gate_checkpoint(request: Request) -> dict:
    """Force a state checkpoint. Admin-guarded; disabled unless a token is set.

    Requires SCBE_RUNTIME_GATE_ADMIN_TOKEN to be configured and a matching
    X-Admin-Token header. Returns {ok, path, query_count}. The server has
    wide-open CORS and no other auth, so this fails closed when no token is set.
    """
    admin_token = os.environ.get("SCBE_RUNTIME_GATE_ADMIN_TOKEN", "").strip()
    if not admin_token:
        raise HTTPException(status_code=403, detail="checkpoint endpoint disabled (no admin token configured)")
    if not hmac.compare_digest(request.headers.get("x-admin-token", ""), admin_token):
        raise HTTPException(status_code=401, detail="invalid or missing X-Admin-Token")

    gate = _get_gate()
    path = _runtime_gate_state_path()
    if gate is None:
        raise HTTPException(status_code=503, detail="RuntimeGate unavailable")
    if path is None:
        raise HTTPException(status_code=400, detail="SCBE_RUNTIME_GATE_STATE_PATH not configured")
    if not _persist_gate_state(keep_previous=True):
        raise HTTPException(status_code=500, detail="checkpoint failed")
    return {"ok": True, "path": str(path), "query_count": gate._query_count}


# =========================================================================== #
#  HEALTH CHECK
# =========================================================================== #


@app.get("/api/health")
async def health():
    gate = _get_gate()
    return {
        "status": "ok",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "runtime_gate": "loaded" if gate is not None else "unavailable",
        "trusted_sites": TRUSTED_SITES_PATH.exists(),
        "env_loaded": ENV_FILE.exists(),
    }


# =========================================================================== #
#  TAB 1: BROWSE — Trust Check
# =========================================================================== #


def _classify_url(url: str) -> Dict[str, Any]:
    """Classify a URL against the trusted_external_sites.json registry."""
    registry = _load_trusted_sites()
    tiers = registry.get("tiers", {})
    blocked = registry.get("BLOCKED", {})
    dark_web = registry.get("DARK_WEB", {})

    # Normalise
    if not url.startswith("http://") and not url.startswith("https://"):
        url = "https://" + url
    try:
        from urllib.parse import urlparse

        hostname = urlparse(url).hostname or url
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        hostname = url
    domain = re.sub(r"^www\.", "", hostname)

    # Check blocked patterns
    for pattern in blocked.get("patterns", []):
        # Pattern can be *.tk or pastebin.com
        if fnmatch(domain, pattern) or domain == pattern:
            return {
                "url": url,
                "domain": domain,
                "tier": "BLOCKED",
                "trust_level": "BLOCKED",
                "governance_decision": "DENY",
                "color": "blocked",
            }

    # Check .onion
    if domain.endswith(".onion"):
        return {
            "url": url,
            "domain": domain,
            "tier": "DARK_WEB",
            "trust_level": dark_web.get("trust_level", "QUARANTINE"),
            "governance_decision": "ESCALATE",
            "color": "quarantine",
        }

    # Walk tiers — each has a trust_level and a domains list
    for tier_name, tier_data in tiers.items():
        trust = tier_data.get("trust_level", "UNKNOWN")
        for d in tier_data.get("domains", []):
            if domain == d or domain.endswith("." + d):
                gov = "ALLOW"
                color = "core"
                if trust == "TRUSTED":
                    color = "trusted"
                elif trust == "PROVISIONAL":
                    color = "provisional"
                    gov = "ALLOW"
                return {
                    "url": url,
                    "domain": domain,
                    "tier": tier_name,
                    "trust_level": trust,
                    "governance_decision": gov,
                    "color": color,
                }

    # Unknown
    return {
        "url": url,
        "domain": domain,
        "tier": "UNKNOWN",
        "trust_level": "UNKNOWN",
        "governance_decision": "QUARANTINE",
        "color": "unknown",
    }


@app.get("/api/trust-check")
async def trust_check(url: str = Query(..., description="URL to classify")):
    return _classify_url(url)


# =========================================================================== #
#  TAB 2: CHAT — Governance-scored chat
# =========================================================================== #

PHI = 1.618033988749895
TONGUES = ("KO", "AV", "RU", "CA", "UM", "DR")
TONGUE_WEIGHTS = [PHI**k for k in range(6)]

# Lightweight heuristic tongue patterns (mirrors the PWA stub but returns float activations)
_TONGUE_PATTERNS = {
    "KO": re.compile(r"\b(what|how|why|do|run|make|build|tell|show|find|get|set|start|stop)\b", re.I),
    "AV": re.compile(r"\b(about|context|describe|explain|history|background|metadata|info)\b", re.I),
    "RU": re.compile(r"\b(prove|verify|confirm|sign|witness|attest|check|test|validate|assert)\b", re.I),
    "CA": re.compile(r"\b(encrypt|hash|calculate|compute|key|token|crypto|cipher|math|formula)\b", re.I),
    "UM": re.compile(r"\b(block|deny|redact|scan|quarantine|threat|secure|protect|guard|firewall)\b", re.I),
    "DR": re.compile(r"\b(schema|struct|format|template|define|type|interface|model|shape|layout)\b", re.I),
}

FIB_SEQUENCE = [1, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89]
SEARCH_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "i",
    "if",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "our",
    "the",
    "this",
    "to",
    "we",
    "what",
    "when",
    "where",
    "which",
    "with",
    "you",
    "your",
}

LORE_CHAT_SIGNALS = {
    "aethermoore",
    "lore",
    "story",
    "chapter",
    "character",
    "polly",
    "spiralverse",
    "realm",
    "magic",
    "quest",
    "book",
    "archive",
    "world",
    "canon",
    "novel",
    "tongue",
}

SCIENCE_CHAT_SIGNALS = {
    "scbe",
    "science",
    "math",
    "governance",
    "training",
    "model",
    "dataset",
    "hyperbolic",
    "geometry",
    "security",
    "benchmark",
    "pipeline",
    "architecture",
    "implementation",
    "ollama",
    "hugging",
    "github",
    "tokenizer",
}

CHAT_DOMAIN_SEEDS: dict[str, tuple[str, ...]] = {
    "lore": ("aethermoore", "spiralverse", "polly", "six tongues protocol", "canon"),
    "science": ("scbe", "hyperbolic", "governance", "training", "architecture"),
}

PUBLIC_CHAT_SOURCE_HINTS: dict[str, tuple[str, ...]] = {
    "lore": (
        "docs/index.html",
        "docs/SPIRALVERSE_GAME_DESIGN_BIBLE.md",
        "docs/CONCEPTS.md",
        "docs/README.md",
    ),
    "science": (
        "README.md",
        "docs/index.html",
        "docs/SCBE_SYSTEM_OVERVIEW.md",
        "docs/ARCHITECTURE.md",
        "docs/DEMOS.md",
        "docs/specs/LAYER_MATH_COMPRESSED.md",
    ),
}

RAG_CHUNK_TARGET_CHARS = 900
RAG_CHUNK_OVERLAP_CHARS = 180
RAG_MAX_CHUNKS_PER_FILE = 24
RAG_DEFAULT_TOP_K = 6
RAG_INDEX_LOCK = threading.Lock()
RAG_INDEX_CACHE: dict[str, dict[str, Any]] = {}
RAG_SHARED_SOURCE_HINTS: tuple[str, ...] = (
    "README.md",
    "docs/README.md",
    "docs/index.html",
    "docs/ARCHITECTURE.md",
    "docs/SCBE_SYSTEM_OVERVIEW.md",
    "docs/DEMOS.md",
    "docs/CONCEPTS.md",
    "docs/SPIRALVERSE_GAME_DESIGN_BIBLE.md",
    "docs/specs/LAYER_MATH_COMPRESSED.md",
)
RAG_PINNED_INTERNAL_SOURCE_HINTS: tuple[str, ...] = (
    "docs/SCBE_SYSTEM_CLI.md",
    "notes/sphere-grid/teach.md",
    "notes/sphere-grid/agents/teacher.md",
    "notes/theory/2026-04-05-training-pair-taxonomy.md",
    "notes/System Library/Tokenizer Vault/Tokenizer Construction History and Lock.md",
    "notes/System Library/Tokenizer Vault/Transport Tokenizer - SS1 and Sacred Tongues.md",
    "notes/System Library/Tokenizer Vault/Tokenizer Vault Index.md",
    "notes/System Library/Indexes/Tokenizer Sacred Eggs Canonical Reference.md",
    "notes/System Library/Indexes/MemPalace SCBE Memory Augmentation.md",
    "src/crypto/sacred_tongues.py",
    "python/scbe/atomic_tokenization.py",
    "python/scbe/tongue_code_lanes.py",
    "src/ca_lexicon/__init__.py",
    "src/crypto/geo_seal.py",
    "src/geoseal.py",
)
RAG_TOPIC_PROFILES: dict[str, dict[str, tuple[str, ...] | set[str]]] = {
    "coding": {
        "keywords": {
            "code",
            "coding",
            "program",
            "programming",
            "developer",
            "function",
            "class",
            "bug",
            "debug",
            "algorithm",
            "teach",
            "learn",
            "tutorial",
            "python",
            "typescript",
            "rust",
            "julia",
            "haskell",
            "c ",
            "c++",
            "javascript",
        },
        "sources": (
            "notes/sphere-grid/teach.md",
            "notes/sphere-grid/agents/teacher.md",
            "notes/theory/2026-04-05-training-pair-taxonomy.md",
            "notes/System Library/Tokenizer Vault/Tokenizer Construction History and Lock.md",
            "notes/System Library/Indexes/Tokenizer Sacred Eggs Canonical Reference.md",
            "notes/System Library/Tokenizer Vault/Transport Tokenizer - SS1 and Sacred Tongues.md",
            "src/coding_spine/router.py",
            "src/coding_spine/shared_ir.py",
            "src/geoseal_cli.py",
            "src/symphonic/tongue_lang_map.py",
            "docs/SCBE_SYSTEM_CLI.md",
        ),
    },
    "tokenizer": {
        "keywords": {
            "tokenizer",
            "tokenizers",
            "sacred",
            "tongues",
            "ss1",
            "atomic",
            "bijective",
            "transport",
            "code",
            "braid",
            "lexicon",
            "ca_lexicon",
            "julia",
            "haskell",
            "typescript",
            "zig",
            "go",
        },
        "sources": (
            "notes/System Library/Tokenizer Vault/Tokenizer Construction History and Lock.md",
            "notes/System Library/Tokenizer Vault/Transport Tokenizer - SS1 and Sacred Tongues.md",
            "notes/System Library/Tokenizer Vault/Tokenizer Vault Index.md",
            "notes/System Library/Indexes/Tokenizer Sacred Eggs Canonical Reference.md",
            "notes/System Library/Indexes/MemPalace SCBE Memory Augmentation.md",
            "src/crypto/sacred_tongues.py",
            "python/scbe/atomic_tokenization.py",
            "python/scbe/tongue_code_lanes.py",
            "src/ca_lexicon/__init__.py",
            "docs/SCBE_SYSTEM_CLI.md",
        ),
    },
    "geoseal": {
        "keywords": {
            "geoseal",
            "hyperbolic",
            "poincare",
            "immune",
            "swarm",
            "context",
            "vector",
            "suspicion",
            "quarantine",
            "security",
            "phase",
        },
        "sources": (
            "src/crypto/geo_seal.py",
            "src/geoseal.py",
            "docs/SCBE_SYSTEM_CLI.md",
            "notes/System Library/Indexes/MemPalace SCBE Memory Augmentation.md",
        ),
    },
    "memory": {
        "keywords": {
            "memory",
            "mempalace",
            "verbatim",
            "rerank",
            "retrieval",
            "recall",
            "mrr",
            "sacred egg",
            "sacred eggs",
            "trust ladder",
            "rhombic",
            "history reducer",
            "knowledge graph",
            "chroma",
        },
        "sources": (
            "notes/System Library/Indexes/MemPalace SCBE Memory Augmentation.md",
            "python/scbe/atomic_tokenization.py",
            "python/scbe/history_reducer.py",
            "python/scbe/rhombic_bridge.py",
            "src/symphonic_cipher/scbe_aethermoore/sacred_egg_integrator.py",
            "docs/01-architecture/sacred-eggs-systems-model.md",
        ),
    },
    "arc_solver": {
        "keywords": {
            "arc",
            "agi",
            "neurogolf",
            "solver",
            "primitive",
            "loo",
            "grid",
            "beam",
            "shoot",
            "apply",
            "connected component",
            "cc",
            "ir",
            "onnx",
            "task",
        },
        "sources": (
            "notes/ARC Solver Dashboard.md",
            "notes/Research Index.md",
            "docs/neurogolf-system-readiness.md",
            "src/neurogolf/solver.py",
            "src/neurogolf/ir.py",
            "src/neurogolf/arc_io.py",
            "src/geoseal_cli.py",
        ),
    },
}


class ChatRequest(BaseModel):
    message: str
    model: str = "claude"
    mode: Optional[str] = None
    hf_model: Optional[str] = None
    active_file_name: Optional[str] = None
    active_file_content: Optional[str] = None


def _classify_tongues(text: str) -> Dict[str, float]:
    """Return tongue activation scores (0.0-1.0) for each Sacred Tongue."""
    activations: Dict[str, float] = {}
    words = text.split()
    wc = max(len(words), 1)
    for tongue, pattern in _TONGUE_PATTERNS.items():
        hits = len(pattern.findall(text))
        activations[tongue] = round(min(1.0, hits / (wc * 0.3 + 1)), 4)
    # If nothing activated, default KO to 0.5
    if all(v == 0.0 for v in activations.values()):
        activations["KO"] = 0.5
    return activations


class FactCheckRequest(BaseModel):
    question: str
    provider: str = "grounded"
    mode: str = "fact-check"
    max_sources: int = 6
    hf_model: Optional[str] = None
    allow_web: bool = False


def _normalize_text_blob(text: str) -> str:
    if not text:
        return ""
    out = re.sub(r"<[^>]+>", " ", text)
    out = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", out)
    out = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", out)
    out = re.sub(r"\[\[([^\]]+)\]\]", r"\1", out)
    out = re.sub(r"`{1,3}", " ", out)
    out = re.sub(r"[#>*_~|-]", " ", out)
    out = re.sub(r"\s+", " ", out)
    return out.strip()


def _query_terms(text: str) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{2,}", text.lower()):
        if token in SEARCH_STOPWORDS or token in seen:
            continue
        seen.add(token)
        terms.append(token)
    return terms[:12]


def _knowledge_files() -> list[Path]:
    files: list[Path] = []
    for root in KNOWLEDGE_SEARCH_ROOTS:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in KNOWLEDGE_SUFFIXES:
                continue
            try:
                if path.stat().st_size > 1_500_000:
                    continue
            except OSError:
                logger.debug("Suppressed error", exc_info=True)
                continue
            files.append(path)
    return files


def _rag_scope_files(domain: Optional[str] = None, public_only: bool = False) -> list[Path]:
    files: list[Path] = []
    seen: set[str] = set()
    selected = list(RAG_SHARED_SOURCE_HINTS)
    if domain:
        selected.extend(PUBLIC_CHAT_SOURCE_HINTS.get(domain, ()))
    if not public_only:
        selected.extend(RAG_PINNED_INTERNAL_SOURCE_HINTS)

    for relative in selected:
        path = (ROOT / relative).resolve()
        key = str(path).lower()
        if key in seen or not path.exists() or not path.is_file():
            continue
        seen.add(key)
        files.append(path)

    if public_only:
        return files

    for path in _knowledge_files():
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        files.append(path)
    return files


def _resolve_rag_hint_files(relatives: list[str]) -> list[Path]:
    files: list[Path] = []
    seen: set[str] = set()
    for relative in relatives:
        path = (ROOT / relative).resolve()
        key = str(path).lower()
        if key in seen or not path.exists() or not path.is_file():
            continue
        seen.add(key)
        files.append(path)
    return files


def _public_source_url(path: Path) -> Optional[str]:
    try:
        relative = path.relative_to(ROOT / "docs")
    except ValueError:
        logger.debug("Suppressed error", exc_info=True)
        return None
    return "/" + str(relative).replace("\\", "/")


def _build_snippet(text: str, terms: list[str], max_chars: int = 320) -> str:
    if not text:
        return ""
    lower = text.lower()
    indices = [lower.find(term) for term in terms if lower.find(term) >= 0]
    anchor = min(indices) if indices else 0
    start = max(0, anchor - 110)
    end = min(len(text), anchor + max_chars)
    snippet = text[start:end].strip()
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."
    return snippet


def _chunk_text(
    text: str, target_chars: int = RAG_CHUNK_TARGET_CHARS, overlap_chars: int = RAG_CHUNK_OVERLAP_CHARS
) -> list[str]:
    normalized = _normalize_text_blob(text)
    if not normalized:
        return []

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if len(paragraphs) <= 1:
        paragraphs = re.split(r"(?<=[.!?])\s+", normalized)

    chunks: list[str] = []
    current = ""
    for piece in paragraphs:
        clean_piece = _normalize_text_blob(piece)
        if not clean_piece:
            continue
        candidate = clean_piece if not current else f"{current} {clean_piece}"
        if len(candidate) <= target_chars:
            current = candidate
            continue
        if current:
            chunks.append(current.strip())
        if len(clean_piece) <= target_chars:
            current = clean_piece
            continue
        start = 0
        while start < len(clean_piece):
            end = min(start + target_chars, len(clean_piece))
            chunk = clean_piece[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= len(clean_piece):
                break
            start = max(end - overlap_chars, start + 1)
        current = ""

    if current.strip():
        chunks.append(current.strip())

    deduped: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        key = chunk[:160].lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(chunk)
        if len(deduped) >= RAG_MAX_CHUNKS_PER_FILE:
            break
    return deduped


def _tokenize_for_rag(text: str) -> list[str]:
    return _query_terms(text)


def _rag_scope_signature(files: list[Path]) -> str:
    parts: list[str] = []
    for path in files:
        try:
            stat = path.stat()
            rel = str(path.relative_to(ROOT)).replace("\\", "/")
            parts.append(f"{rel}:{int(stat.st_mtime)}:{stat.st_size}")
        except OSError:
            logger.debug("Suppressed error", exc_info=True)
            continue
    return "|".join(parts)


def _build_rag_index(scope_key: str, files: list[Path]) -> dict[str, Any]:
    signature = _rag_scope_signature(files)
    with RAG_INDEX_LOCK:
        cached = RAG_INDEX_CACHE.get(scope_key)
        if cached and cached.get("signature") == signature:
            return cached

    chunks: list[dict[str, Any]] = []
    doc_freq: dict[str, int] = defaultdict(int)
    for path in files:
        try:
            raw = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            logger.debug("Suppressed error", exc_info=True)
            continue
        public_url = _public_source_url(path)
        rel_path = str(path.relative_to(ROOT)).replace("\\", "/")
        title = path.stem.replace("-", " ").replace("_", " ")
        for chunk_index, chunk_text in enumerate(_chunk_text(raw), start=1):
            tokens = _tokenize_for_rag(chunk_text)
            if not tokens:
                continue
            token_counts = Counter(tokens)
            unique_terms = set(token_counts)
            for term in unique_terms:
                doc_freq[term] += 1
            chunks.append(
                {
                    "title": title,
                    "path": rel_path,
                    "public_url": public_url,
                    "chunk_id": f"{rel_path}#chunk-{chunk_index}",
                    "chunk_index": chunk_index,
                    "text": chunk_text,
                    "tokens": token_counts,
                    "length": sum(token_counts.values()),
                }
            )

    total_docs = max(len(chunks), 1)
    avg_len = sum(chunk["length"] for chunk in chunks) / total_docs if chunks else 0.0
    index = {
        "scope_key": scope_key,
        "signature": signature,
        "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "files_indexed": len(files),
        "chunk_count": len(chunks),
        "avg_chunk_length": round(avg_len, 3),
        "doc_freq": dict(doc_freq),
        "chunks": chunks,
    }
    with RAG_INDEX_LOCK:
        RAG_INDEX_CACHE[scope_key] = index
    return index


def _rag_domain_bonus(domain: Optional[str], text: str) -> float:
    if not domain or domain == "hybrid":
        return 0.0
    keywords = LORE_CHAT_SIGNALS if domain == "lore" else SCIENCE_CHAT_SIGNALS
    hits = _keyword_hit_count(text, keywords)
    return min(hits * 0.35, 2.0)


def _rag_query_profiles(query_text: str) -> list[str]:
    lowered = query_text.lower()
    active: list[str] = []
    for profile_name, profile in RAG_TOPIC_PROFILES.items():
        keywords = profile.get("keywords", set())
        if any(keyword in lowered for keyword in keywords):
            active.append(profile_name)
    return active


def _rag_topic_bonus(text: str, active_profiles: list[str]) -> float:
    if not active_profiles:
        return 0.0
    total = 0.0
    lowered = text.lower()
    for profile_name in active_profiles:
        profile = RAG_TOPIC_PROFILES.get(profile_name, {})
        keywords = profile.get("keywords", set())
        hits = sum(1 for keyword in keywords if keyword in lowered)
        total += min(hits * 0.45, 3.0)
        for relative in profile.get("sources", ()):
            if relative.lower() in lowered:
                total += 4.0
    return min(total, 6.0)


def _rag_search(
    query: str,
    max_sources: int = RAG_DEFAULT_TOP_K,
    *,
    domain: Optional[str] = None,
    public_only: bool = False,
) -> dict[str, Any]:
    query_text = (query or "").strip()
    if not query_text:
        return {"results": [], "index": {"files_indexed": 0, "chunk_count": 0}}

    query_terms = _tokenize_for_rag(query_text)
    active_profiles = _rag_query_profiles(query_text)
    if active_profiles and not public_only:
        selected = list(RAG_SHARED_SOURCE_HINTS)
        if domain and domain != "hybrid":
            selected.extend(PUBLIC_CHAT_SOURCE_HINTS.get(domain, ()))
        selected.extend(RAG_PINNED_INTERNAL_SOURCE_HINTS)
        for profile_name in active_profiles:
            selected.extend(RAG_TOPIC_PROFILES[profile_name].get("sources", ()))
        files = _resolve_rag_hint_files(selected)
        scope_key = f"focused:{domain or 'all'}:{'+'.join(sorted(active_profiles))}"
    else:
        files = _rag_scope_files(domain=domain if domain != "hybrid" else None, public_only=public_only)
        scope_key = f"{'public' if public_only else 'full'}:{domain or 'all'}"
    index = _build_rag_index(scope_key, files)
    if domain and domain != "hybrid":
        query_terms.extend(term for term in CHAT_DOMAIN_SEEDS.get(domain, ()) if term not in query_terms)
    for profile_name in active_profiles:
        for term in RAG_TOPIC_PROFILES[profile_name].get("keywords", set()):
            if term not in query_terms:
                query_terms.append(term)
    if not query_terms:
        return {"results": [], "index": index}

    chunk_count = max(index.get("chunk_count", 0), 1)
    avg_len = float(index.get("avg_chunk_length", 0.0) or 1.0)
    doc_freq = index.get("doc_freq", {})
    scored_chunks: list[dict[str, Any]] = []

    for chunk in index.get("chunks", []):
        token_counts: Counter[str] = chunk["tokens"]
        score = 0.0
        for term in query_terms:
            tf = token_counts.get(term, 0)
            if not tf:
                continue
            df = int(doc_freq.get(term, 0))
            idf = math.log(1.0 + ((chunk_count - df + 0.5) / (df + 0.5)))
            denom = tf + 1.2 * (1 - 0.75 + 0.75 * (chunk["length"] / avg_len))
            score += idf * ((tf * (1.2 + 1)) / denom)
        if score <= 0.0:
            continue
        if query_text.lower() in chunk["text"].lower():
            score += 3.0
        score += _rag_domain_bonus(domain, f"{chunk['title']} {chunk['path']} {chunk['text']}")
        score += _rag_topic_bonus(f"{chunk['title']} {chunk['path']} {chunk['text']}", active_profiles)
        scored_chunks.append(
            {
                "title": chunk["title"],
                "path": chunk["path"],
                "excerpt": _build_snippet(chunk["text"], query_terms, max_chars=220),
                "score": round(score, 4),
                "public_url": chunk["public_url"],
                "chunk_id": chunk["chunk_id"],
                "chunk_index": chunk["chunk_index"],
            }
        )

    scored_chunks.sort(key=lambda item: (-float(item["score"]), str(item["path"]), int(item["chunk_index"])))
    return {
        "results": scored_chunks[: max(1, min(int(max_sources), 12))],
        "active_profiles": active_profiles,
        "index": {
            "scope_key": index["scope_key"],
            "built_at": index["built_at"],
            "files_indexed": index["files_indexed"],
            "chunk_count": index["chunk_count"],
            "avg_chunk_length": index["avg_chunk_length"],
        },
    }


def _rag_topics_catalog() -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for name, profile in sorted(RAG_TOPIC_PROFILES.items(), key=lambda item: item[0]):
        keywords = sorted(str(keyword) for keyword in profile.get("keywords", set()))
        sources = [str(relative) for relative in profile.get("sources", ())]
        catalog.append(
            {
                "name": name,
                "keywords": keywords,
                "keyword_count": len(keywords),
                "source_count": len(sources),
                "sources": sources,
            }
        )
    return catalog


def _chat_should_use_internal_rag(message: str, mode: Optional[str]) -> bool:
    active_profiles = _rag_query_profiles(message)
    if not active_profiles:
        return False
    normalized_mode = (mode or "").strip().lower()
    return normalized_mode in {"public-site", "chat", "science", "lore", "hybrid", ""}


def _search_local_knowledge(query: str, max_sources: int = 6) -> list[dict[str, Any]]:
    return _rag_search(query, max_sources=max_sources).get("results", [])


def _keyword_hit_count(text: str, keywords: set[str]) -> int:
    lower = text.lower()
    return sum(1 for keyword in keywords if keyword in lower)


def _classify_chat_domain(
    message: str,
    context: Optional[list[dict[str, Any]]] = None,
    mode: Optional[str] = None,
    requested_domain: Optional[str] = None,
) -> tuple[str, dict[str, float]]:
    forced = (requested_domain or mode or "").strip().lower()
    if forced in {"lore", "science", "hybrid"}:
        return forced, {"lore": 1.0 if forced == "lore" else 0.0, "science": 1.0 if forced == "science" else 0.0}

    combined_parts = [message]
    for entry in context or []:
        if isinstance(entry, dict):
            combined_parts.append(str(entry.get("content", "")))
    combined = "\n".join(part for part in combined_parts if part).lower()

    lore_hits = _keyword_hit_count(combined, LORE_CHAT_SIGNALS)
    science_hits = _keyword_hit_count(combined, SCIENCE_CHAT_SIGNALS)
    lore_score = round(min(lore_hits / 6.0, 1.0), 4)
    science_score = round(min(science_hits / 6.0, 1.0), 4)

    if lore_hits and science_hits:
        if abs(lore_hits - science_hits) <= 1:
            return "hybrid", {"lore": lore_score, "science": science_score}
        if lore_hits > science_hits:
            return "lore", {"lore": lore_score, "science": science_score}
        return "science", {"lore": lore_score, "science": science_score}
    if lore_hits:
        return "lore", {"lore": lore_score, "science": science_score}
    return "science", {"lore": lore_score, "science": science_score}


def _score_source_for_domain(source: dict[str, Any], domain: str) -> int:
    text = " ".join(
        [
            str(source.get("title", "")),
            str(source.get("path", "")),
            str(source.get("excerpt", "")),
        ]
    ).lower()
    keywords = LORE_CHAT_SIGNALS if domain == "lore" else SCIENCE_CHAT_SIGNALS
    return _keyword_hit_count(text, keywords)


def _chat_candidate_files(domain: str) -> list[Path]:
    candidates: list[Path] = []
    selected = PUBLIC_CHAT_SOURCE_HINTS.get(domain, ()) + PUBLIC_CHAT_SOURCE_HINTS.get("science", ())
    seen: set[str] = set()
    for relative in selected:
        path = (ROOT / relative).resolve()
        key = str(path).lower()
        if key in seen or not path.exists() or not path.is_file():
            continue
        seen.add(key)
        candidates.append(path)
    return candidates


def _chat_sources(question: str, domain: str, max_sources: int = 5) -> list[dict[str, Any]]:
    query_text = (question or "").strip()
    if not query_text:
        return []
    result = _rag_search(query_text, max_sources=max_sources, domain=domain, public_only=True)
    ranked = result.get("results", [])
    ranked.sort(
        key=lambda source: (
            -_score_source_for_domain(source, domain),
            -float(source.get("score", 0)),
            str(source.get("path", "")),
        )
    )
    return ranked[: max(1, min(max_sources, 4))]


def _chat_instruction_for_domain(domain: str) -> str:
    if domain == "lore":
        return (
            "You are Polly, the archive keeper for AetherMoore lore. Answer with canon-aware worldbuilding "
            "language when it helps, but do not invent events, character history, or rules that are not "
            "supported by the evidence packet."
        )
    if domain == "hybrid":
        return (
            "You are Polly for both AetherMoore lore and SCBE science. Separate fictional canon from technical "
            "claims explicitly. Use short labeled sections when the answer spans both domains."
        )
    return (
        "You are Polly for SCBE-AETHERMOORE science and systems. Answer concretely, separate proven results "
        "from proposals, and prefer implementation details, metrics, and source-backed explanations."
    )


def _coding_spine_packet(question: str, active_profiles: list[str]) -> Optional[dict[str, Any]]:
    if "coding" not in active_profiles:
        return None
    try:
        from src.coding_spine.router import route_task
        from src.coding_spine.shared_ir import infer_semantic_ir
        from src.crypto.sacred_tongues import SACRED_TONGUE_TOKENIZER
    except Exception:
        logger.debug("Coding spine packet unavailable", exc_info=True)
        return None

    try:
        route = route_task(question)
        semantic_ir = infer_semantic_ir(question)
        ss2_packet = SACRED_TONGUE_TOKENIZER.encode_text_ss2(route.tongue.lower(), question)
    except Exception:
        logger.debug("Coding spine routing failed", exc_info=True)
        return None

    return {
        "tongue": route.tongue,
        "tongue_name": route.full_name,
        "language": route.language,
        "confidence": route.confidence,
        "override_keyword": route.override_keyword,
        "semantic_ir": semantic_ir.to_dict(),
        "ss2": ss2_packet.to_dict(),
    }


def _chat_grounding_prompt(
    question: str,
    domain: str,
    context: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    active_profiles: Optional[list[str]] = None,
    coding_spine: Optional[dict[str, Any]] = None,
) -> str:
    evidence_lines: list[str] = []
    if sources:
        for index, source in enumerate(sources[:2], start=1):
            evidence_lines.append(
                f"[S{index}] {source['path']}\nTitle: {source['title']}\nExcerpt: {source['excerpt']}"
            )
    else:
        evidence_lines.append("[S0] No direct local evidence was found.")

    context_lines: list[str] = []
    for entry in context:
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role", "context")).strip().upper() or "CONTEXT"
        content = str(entry.get("content", "")).strip()
        if not content:
            continue
        if len(content) > 2000:
            content = content[:2000] + "\n...[TRUNCATED]..."
        context_lines.append(f"{role}:\n{content}")

    coding_tutor = bool(coding_spine and active_profiles and "coding" in active_profiles)
    coding_lines: list[str] = []
    if coding_tutor and coding_spine:
        semantic_ir = coding_spine.get("semantic_ir", {})
        coding_lines = [
            "Coding Spine Packet:",
            f"- Sacred Tongue route: {coding_spine.get('tongue_name')} ({coding_spine.get('tongue')})",
            f"- Target language: {coding_spine.get('language')}",
            f"- Route confidence: {coding_spine.get('confidence')}",
            f"- Semantic IR signature: {semantic_ir.get('signature', 'freeform')}",
        ]
        if coding_spine.get("override_keyword"):
            coding_lines.append(f"- Keyword override: {coding_spine.get('override_keyword')}")

    rules = [
        "- Cite support inline as [S1], [S2], etc.",
        "- If support is missing, say so directly.",
        "- Never blur lore canon and SCBE science into one unsupported claim.",
        "- Stay concise, useful, and specific.",
        "- Operator UI mode: use at most 5 short bullets unless the user asks for depth.",
        "- Do not write poems, roleplay, story packets, or decorative metaphors unless fiction is explicitly "
        "requested.",
        "- If the user input is only a number, say it needs an active menu context and do not riff on the number.",
    ]
    if coding_tutor:
        rules.extend(
            [
                "- Teach through the SCBE coding spine, not generic coding advice.",
                "- Explain the Sacred Tongue route and why that coding lane fits the task.",
                "- Use a short progression: concept, route, worked steps, then code.",
                "- Prefer small examples and avoid dumping large code unless the user asks.",
            ]
        )

    return (
        "You are the public AetherMoore website assistant.\n"
        f"Detected domain: {domain}\n"
        f"Instruction: {_chat_instruction_for_domain(domain)}\n"
        "Rules:\n"
        f"{chr(10).join(rules)}\n\n"
        f"{chr(10).join(context_lines)}\n\n"
        f"{chr(10).join(coding_lines)}\n\n"
        "Evidence Packet:\n"
        f"{chr(10).join(evidence_lines)}\n\n"
        f"User question:\n{question}\n\n"
        "Answer:"
    ).strip()


def _arena_local_command_response(message: str) -> Optional[str]:
    value = (message or "").strip()
    if not value:
        return None
    if value.isdigit():
        return (
            f'Selection "{value}" was captured, but no active numbered menu was provided. '
            "No model deliberation is needed. Give a full command like `open Arena`, "
            "`summarize this`, or `deliberate: should I ship this?`."
        )
    if value.lower() in {"/help", "help"}:
        return (
            "Round Table command help:\n"
            "- Type a full instruction to call the models.\n"
            "- Use a bare number only when a visible numbered menu is active.\n"
            "- Use `/clear` in the browser UI to clear visible transcripts."
        )
    return None


def _mode_guidance(mode: str) -> str:
    mapping = {
        "fact-check": "Answer only from the evidence packet. Distinguish supported claims from gaps or uncertainty.",
        "research": (
            "Synthesize the evidence packet into a readable research answer, "
            "but do not invent support that is not present."
        ),
        "draft": (
            "Use the evidence packet to draft a useful response. "
            "Label any sentence that extends beyond the evidence as a draft inference."
        ),
        "code": (
            "Answer like an implementation assistant grounded in the repo notes and docs. "
            "Prefer concrete steps, file paths, and constraints."
        ),
        "math": (
            "Answer like a math explainer grounded in the local SCBE corpus. "
            "Keep equations and assumptions explicit."
        ),
        "skills": (
            "Answer using the local skill vault and docs as the operating reference. "
            "Point to skill paths and likely invocation patterns."
        ),
    }
    return mapping.get(mode, mapping["fact-check"])


def _grounding_prompt(question: str, mode: str, sources: list[dict[str, Any]]) -> str:
    evidence_lines: list[str] = []
    if sources:
        for index, source in enumerate(sources, start=1):
            evidence_lines.append(
                f"[S{index}] {source['path']}\nTitle: {source['title']}\nExcerpt: {source['excerpt']}"
            )
    else:
        evidence_lines.append("[S0] No matching local evidence was found in notes/ or docs/.")
    return (
        "You are AetherBot for the SCBE research surface.\n"
        f"Mode: {mode}\n"
        f"Instruction: {_mode_guidance(mode)}\n"
        "Rules:\n"
        "- Cite supporting claims inline as [S1], [S2], etc.\n"
        "- If the evidence packet is weak, say that directly.\n"
        "- Do not claim you accessed sources outside the provided packet.\n\n"
        "Evidence Packet:\n"
        f"{chr(10).join(evidence_lines)}\n\n"
        f"User question:\n{question}\n\n"
        "Answer:"
    )


def _grounded_fallback_answer(question: str, mode: str, sources: list[dict[str, Any]]) -> str:
    if not sources:
        return (
            "I could not find direct support for that question in the local SCBE notes/docs corpus. "
            "Use a narrower query or route this through a model provider after the retrieval layer is strengthened."
        )
    lines = [
        f"Grounded {mode} packet for: {question}",
        "",
        "Best local evidence:",
    ]
    for index, source in enumerate(sources[:4], start=1):
        lines.append(f"[S{index}] {source['title']} ({source['path']})")
        lines.append(source["excerpt"])
        lines.append("")
    lines.append("This answer is retrieval-only. It summarizes the local evidence packet without a model rewrite.")
    return "\n".join(lines).strip()


def _call_local_ollama(prompt: str, model_id: Optional[str] = None) -> dict[str, Any]:
    try:
        import requests as _req
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return {"ok": False, "error": "requests is not available for Ollama calls"}
    chosen_model = (_resolve_ollama_model(model_id) or DEFAULT_OLLAMA_MODEL).strip()
    try:
        response = _req.post(
            "http://localhost:11434/api/generate",
            json={
                "model": chosen_model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2, "num_predict": 420},
            },
            timeout=120,
        )
        if response.status_code != 200:
            return {"ok": False, "error": f"Ollama error {response.status_code}", "model": chosen_model}
        payload = response.json() if response.content else {}
        return {"ok": True, "text": str(payload.get("response", "")).strip(), "model": chosen_model}
    except Exception as exc:
        logger.debug("Ollama call failed: %s", exc)
        return {"ok": False, "error": "Ollama unavailable", "model": chosen_model}


def _call_huggingface_chat(prompt: str, model_id: Optional[str] = None) -> dict[str, Any]:
    token = os.environ.get("HF_TOKEN", "").strip()
    chosen_model = (model_id or DEFAULT_HF_CHAT_MODEL).strip()
    if not token:
        return {"ok": False, "error": "HF_TOKEN is not configured", "model": chosen_model or None}
    if not chosen_model:
        return {"ok": False, "error": "No Hugging Face chat model is configured", "model": None}
    payload = {
        "model": chosen_model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are AetherBot for SCBE-AETHERMOORE. "
                    "Answer from the supplied evidence packet, cite it as [S1], [S2], etc, "
                    "and say when support is missing."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 420,
    }
    request = urllib.request.Request(
        HF_CHAT_ROUTER_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Scrub response body to prevent token/secret leakage in logs
        raw_body = exc.read().decode("utf-8", errors="ignore")[:240]
        logger.debug("Hugging Face HTTP error %s: %s", exc.code, _scrub_text(raw_body))
        return {"ok": False, "error": f"Hugging Face router error {exc.code}", "model": chosen_model}
    except Exception as exc:
        logger.debug("Hugging Face call failed: %s", exc)
        return {"ok": False, "error": "Hugging Face unavailable", "model": chosen_model}
    choice = body.get("choices", [{}])[0] if isinstance(body, dict) else {}
    message = choice.get("message", {}) if isinstance(choice, dict) else {}
    text = str(message.get("content", "")).strip()
    if not text:
        return {"ok": False, "error": "Hugging Face returned an empty response", "model": chosen_model}
    return {"ok": True, "text": text, "model": chosen_model}


def _provider_response(provider: str, prompt: str, hf_model: Optional[str] = None) -> dict[str, Any]:
    provider_key = (provider or "grounded").strip().lower()
    if provider_key == "local":
        return _call_local_ollama(prompt)
    if provider_key == "huggingface":
        return _call_huggingface_chat(prompt, model_id=hf_model)
    return {"ok": False, "error": f"Unknown provider: {provider_key}"}


def _ollama_healthcheck() -> bool:
    request = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
    try:
        with urllib.request.urlopen(request, timeout=2.0) as response:
            return response.status == 200
    except Exception:
        logger.debug("Ollama health check failed", exc_info=True)
        return False


def _ollama_tags_payload() -> dict[str, Any]:
    request = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
    try:
        with urllib.request.urlopen(request, timeout=3.0) as response:
            if response.status != 200:
                return {}
            payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else {}
    except Exception:
        logger.debug("Ollama tags fetch failed", exc_info=True)
        return {}


def _installed_ollama_models() -> list[str]:
    payload = _ollama_tags_payload()
    rows = payload.get("models", [])
    models: list[str] = []
    if not isinstance(rows, list):
        return models
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("model") or "").strip()
        if not name:
            continue
        models.append(name)
    return models


def _resolve_ollama_model(requested: Optional[str] = None) -> str:
    wanted = (requested or "").strip()
    installed = _installed_ollama_models()
    if wanted:
        if wanted in installed:
            return wanted
        if ":" not in wanted:
            for candidate in installed:
                if candidate.split(":", 1)[0] == wanted:
                    return candidate

    default = DEFAULT_OLLAMA_MODEL.strip()
    if default:
        if default in installed:
            return default
        if ":" not in default:
            for candidate in installed:
                if candidate.split(":", 1)[0] == default:
                    return candidate

    preferred = [
        "qwen2.5-coder:7b",
        "qwen2.5-coder",
        "qwen2.5",
        "llama3.2",
        "llama3.1",
        "mistral",
    ]
    for name in preferred:
        for candidate in installed:
            if candidate == name or candidate.startswith(name + ":") or candidate.split(":", 1)[0] == name:
                return candidate

    for candidate in installed:
        if ":cloud" not in candidate:
            return candidate
    return installed[0] if installed else default


def _arena_provider_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    ollama_ready = _ollama_healthcheck()
    for tentacle, meta in ARENA_PROVIDER_REGISTRY.items():
        provider_type = meta["provider"]
        model_name = meta["model"]
        if provider_type == "local":
            available = ollama_ready
            model_name = _resolve_ollama_model() or model_name
        elif provider_type == "huggingface":
            available = bool(os.environ.get("HF_TOKEN", "").strip() and DEFAULT_HF_CHAT_MODEL)
        else:
            available = bool(os.environ.get(meta["env"], "").strip())
        rows.append(
            {
                "tentacle": tentacle,
                "available": available,
                "model": model_name,
                "required_env": meta["env"],
            }
        )
    return rows


def _compat_context_prompt(context: list[dict[str, Any]], message: str, mode: Optional[str] = None) -> str:
    blocks: list[str] = []
    if mode:
        blocks.append(f"MODE: {mode}")
    for entry in context:
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role", "context")).strip().upper() or "CONTEXT"
        content = str(entry.get("content", "")).strip()
        if not content:
            continue
        if len(content) > 12000:
            content = content[:12000] + "\n...[TRUNCATED]..."
        blocks.append(f"{role}:\n{content}")
    blocks.append(f"USER:\n{message}\n\nASSISTANT:")
    return "\n\n".join(blocks)


def _load_git_repo_links() -> list[dict[str, str]]:
    if not GIT_CONFIG_PATH.exists():
        return []

    parser = configparser.ConfigParser()
    try:
        parser.read(GIT_CONFIG_PATH, encoding="utf-8")
    except Exception:
        logger.debug("Failed to parse git config", exc_info=True)
        return []

    links: list[dict[str, str]] = []
    for section in parser.sections():
        url = parser.get(section, "url", fallback="").strip()
        if not url:
            continue

        owner = ""
        repo = ""
        if url.startswith("git@github.com:"):
            slug = url.split("git@github.com:", 1)[1]
        else:
            parsed_url = urllib.parse.urlparse(url)
            if parsed_url.hostname != "github.com":
                continue
            slug = parsed_url.path.lstrip("/")
        if not slug:
            continue
        slug = _safe_http_slug(slug).removesuffix(".git")
        if "/" not in slug:
            continue
        owner, repo = slug.split("/", 1)

        local_path = "."
        if section.startswith('submodule "'):
            local_path = section[len('submodule "') : -1]

        links.append(
            {
                "owner": owner,
                "repo": repo,
                "url": f"https://github.com/{owner}/{repo}",
                "local_path": local_path,
            }
        )
    return links


def _repo_highlight_items(local_root: Path, repo_label: str, base_url: str, limit: int) -> list[dict[str, str]]:
    candidates = [
        "README.md",
        "package.json",
        "public/index.html",
        "scripts/aetherbrowser/api_server.py",
        "src/aetherbrowser/serve.py",
    ]
    items: list[dict[str, str]] = []
    for rel in candidates:
        path = local_root / rel
        if not path.exists():
            continue
        items.append(
            {
                "repository": repo_label,
                "path": rel.replace("\\", "/"),
                "url": f"{base_url}/blob/main/{rel.replace(os.sep, '/')}",
            }
        )
        if len(items) >= limit:
            return items

    for path in sorted(local_root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".md", ".py", ".ts", ".js", ".json", ".html"}:
            continue
        rel = str(path.relative_to(local_root)).replace("\\", "/")
        if any(item["path"] == rel for item in items):
            continue
        items.append({"repository": repo_label, "path": rel, "url": f"{base_url}/blob/main/{rel}"})
        if len(items) >= limit:
            break
    return items


def _local_repo_search(owner: str, repo: Optional[str], limit: int) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    repo_query = (repo or "").strip().lower()
    for entry in _load_git_repo_links():
        if owner and entry["owner"].lower() != owner.lower():
            continue
        if repo_query and repo_query not in entry["repo"].lower():
            continue
        local_root = ROOT if entry["local_path"] == "." else ROOT / entry["local_path"]
        if local_root.exists():
            items.extend(
                _repo_highlight_items(
                    local_root,
                    f"{entry['owner']}/{entry['repo']}",
                    entry["url"],
                    max(1, limit - len(items)),
                )
            )
        else:
            items.append(
                {
                    "repository": f"{entry['owner']}/{entry['repo']}",
                    "path": entry["local_path"],
                    "url": entry["url"],
                }
            )
        if len(items) >= limit:
            break
    return items[:limit]


def _repo_branch_name() -> str:
    result = _run_subprocess(["git", "branch", "--show-current"], timeout=5)
    branch = (result.get("stdout") or "").strip()
    return branch or "unknown"


class ArenaCompatChatRequest(BaseModel):
    message: str
    tentacle: str = "ollama"
    mode: Optional[str] = None
    context: list[dict[str, Any]] = []
    hf_model: Optional[str] = None
    domain: Optional[str] = None


class RagQueryRequest(BaseModel):
    query: str
    max_sources: int = RAG_DEFAULT_TOP_K
    domain: Optional[str] = None
    public_only: bool = False


class CrossTalkSendRequest(BaseModel):
    summary: str
    recipient: str
    sender: str = "agent.codex"
    intent: str = "sync"
    status: str = "in_progress"
    task_id: str = "AETHERCODE-SPACEPORT"
    next_action: str = ""
    proof: list[str] = []


@app.get("/v1/providers")
async def arena_compat_providers():
    return {"tentacles": _arena_provider_rows()}


@app.get("/v1/rag/status")
async def arena_rag_status(
    domain: Optional[str] = Query(None, description="Optional domain scope: lore or science"),
    public_only: bool = Query(False, description="Restrict the index to public website sources only"),
):
    normalized_domain = (domain or "").strip().lower() or None
    if normalized_domain not in {None, "lore", "science", "hybrid"}:
        raise HTTPException(status_code=400, detail="domain must be one of lore, science, or hybrid")
    scoped_domain = None if normalized_domain == "hybrid" else normalized_domain
    files = _rag_scope_files(domain=scoped_domain, public_only=public_only)
    scope_key = f"{'public' if public_only else 'full'}:{scoped_domain or 'all'}"
    index = await asyncio.to_thread(_build_rag_index, scope_key, files)
    return {
        "ok": True,
        "rag": {
            "enabled": True,
            "scope_key": index["scope_key"],
            "built_at": index["built_at"],
            "files_indexed": index["files_indexed"],
            "chunk_count": index["chunk_count"],
            "avg_chunk_length": index["avg_chunk_length"],
            "public_only": public_only,
            "domain": normalized_domain or "all",
            "topics": _rag_topics_catalog(),
        },
    }


@app.get("/v1/rag/topics")
async def arena_rag_topics():
    return {
        "ok": True,
        "topics": _rag_topics_catalog(),
    }


@app.post("/v1/rag/query")
async def arena_rag_query(req: RagQueryRequest):
    query = (req.query or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="query is required")
    normalized_domain = (req.domain or "").strip().lower() or None
    if normalized_domain not in {None, "lore", "science", "hybrid"}:
        raise HTTPException(status_code=400, detail="domain must be one of lore, science, or hybrid")
    scoped_domain = None if normalized_domain == "hybrid" else normalized_domain
    result = await asyncio.to_thread(
        _rag_search,
        query,
        max(1, min(int(req.max_sources), 12)),
        domain=scoped_domain,
        public_only=bool(req.public_only),
    )
    return {
        "ok": True,
        "query": query,
        "domain": normalized_domain or "all",
        "public_only": bool(req.public_only),
        "active_profiles": result.get("active_profiles", []),
        "sources": result.get("results", []),
        "source_count": len(result.get("results", [])),
        "index": result.get("index", {}),
    }


@app.post("/v1/chat")
async def arena_compat_chat(req: ArenaCompatChatRequest):
    tentacle = (req.tentacle or "ollama").strip().lower()
    provider_meta = ARENA_PROVIDER_REGISTRY.get(tentacle)
    if not provider_meta:
        return {"detail": f"Unknown tentacle '{tentacle}'", "tentacle": tentacle}

    provider_kind = provider_meta["provider"]
    if provider_kind not in {"local", "huggingface"}:
        return {
            "detail": f"Tentacle '{tentacle}' is not wired into the local spaceport backend yet.",
            "tentacle": tentacle,
        }

    command_response = _arena_local_command_response(req.message)
    if command_response is not None:
        return {
            "response": command_response,
            "tentacle": tentacle,
            "model": "local-command-parser",
            "latency_ms": 0,
            "governance_score": 1.0,
            "domain": "command",
            "domain_scores": {},
            "active_profiles": [],
            "coding_spine": None,
            "sources": [],
            "rag": {"enabled": False, "public_only": True, "index": {}},
        }

    domain, domain_scores = _classify_chat_domain(req.message, req.context, req.mode, req.domain)
    rag_public_only = not _chat_should_use_internal_rag(req.message, req.mode)
    rag_result = await asyncio.to_thread(
        _rag_search,
        req.message,
        5,
        domain=domain if domain != "hybrid" else None,
        public_only=rag_public_only,
    )
    sources = rag_result.get("results", [])
    active_profiles = rag_result.get("active_profiles", [])
    coding_spine = await asyncio.to_thread(_coding_spine_packet, req.message, active_profiles)
    prompt = _chat_grounding_prompt(
        req.message,
        domain,
        req.context,
        sources,
        active_profiles=active_profiles,
        coding_spine=coding_spine,
    )
    t0 = datetime.datetime.now(datetime.timezone.utc)
    gate = _get_gate()
    decision = "ALLOW"
    cost = 0.0
    if gate is not None:
        try:
            gate_result = _gate_evaluate(gate, req.message)
            decision = gate_result.decision.value
            cost = round(gate_result.cost, 4)
        except Exception:
            logger.debug("Compatibility chat gate failed", exc_info=True)

    if decision == "DENY":
        return {
            "detail": f"Denied by governance gate (cost={cost}).",
            "tentacle": tentacle,
            "governance_score": 0.0,
            "latency_ms": 0,
        }

    model_result = await asyncio.to_thread(_provider_response, provider_kind, prompt, req.hf_model)
    latency_ms = int((datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds() * 1000)
    if not model_result.get("ok"):
        fallback = _grounded_fallback_answer(req.message, domain, sources)
        return {
            "detail": model_result.get("error", "provider unavailable"),
            "response": fallback,
            "tentacle": tentacle,
            "model": provider_meta["model"],
            "latency_ms": latency_ms,
            "governance_score": 0.0,
            "domain": domain,
            "domain_scores": domain_scores,
            "active_profiles": active_profiles,
            "coding_spine": coding_spine,
            "sources": sources,
            "rag": {"enabled": True, "public_only": rag_public_only, "index": rag_result.get("index", {})},
        }
    return {
        "response": str(model_result.get("text", "")),
        "tentacle": tentacle,
        "model": str(model_result.get("model") or provider_meta["model"]),
        "latency_ms": latency_ms,
        "governance_score": max(0.0, 1.0 - min(cost, 1.0)),
        "domain": domain,
        "domain_scores": domain_scores,
        "active_profiles": active_profiles,
        "coding_spine": coding_spine,
        "sources": sources,
        "rag": {"enabled": True, "public_only": rag_public_only, "index": rag_result.get("index", {})},
    }


@app.get("/v1/training/stats")
async def arena_training_stats():
    total_rows = len(_tail_jsonl(IDE_CHAT_LOG, 5000))
    return {"total_pairs": total_rows}


@app.post("/v1/training/push")
async def arena_training_push():
    total_rows = len(_tail_jsonl(IDE_CHAT_LOG, 5000))
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ROOT / "artifacts" / "ai_ide_logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "arena_training_flush_latest.json"
    payload = {
        "timestamp_utc": stamp,
        "pairs_flushed": total_rows,
        "hf_ready": bool(os.environ.get("HF_TOKEN", "").strip()),
    }
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {
        "status": "flushed_only" if total_rows else "no_data",
        "pairs_flushed": total_rows,
        "artifact": str(out_path.relative_to(ROOT)).replace("\\", "/"),
    }


@app.get("/v1/lore/art")
async def arena_lore_art_index():
    return {"items": [{"title": item["title"], "url": f"/v1/lore/art/{item['slug']}"} for item in LORE_ART_ITEMS]}


@app.get("/v1/lore/art/{slug}")
async def arena_lore_art_image(slug: str):
    item = next((row for row in LORE_ART_ITEMS if row["slug"] == slug), None)
    if item is None:
        svg = (
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 720 420'>"
            "<rect width='720' height='420' fill='#0b1220'/>"
            "<text x='50%' y='50%' fill='#17c6cf' font-size='34' text-anchor='middle' dominant-baseline='middle'>"
            "Lore Panel Missing"
            "</text></svg>"
        )
        return Response(content=svg, media_type="image/svg+xml")

    title = item["title"]
    subtitle = slug.replace("-", " ").title()
    svg = f"""
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 420">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#07111d"/>
      <stop offset="50%" stop-color="#14233a"/>
      <stop offset="100%" stop-color="#2a1730"/>
    </linearGradient>
  </defs>
  <rect width="720" height="420" fill="url(#bg)"/>
  <circle cx="140" cy="100" r="120" fill="rgba(23,198,207,0.18)"/>
  <circle cx="590" cy="320" r="140" fill="rgba(255,145,82,0.18)"/>
  <text x="60" y="160" fill="#17c6cf" font-size="52" font-family="Verdana" font-weight="700">{title}</text>
  <text x="60" y="210" fill="#e8f0fb" font-size="28" font-family="Verdana">{subtitle}</text>
  <text x="60" y="285" fill="#a2b6cc" font-size="20" font-family="Verdana">AetherCode Spaceport lore surface</text>
  <text x="60" y="320" fill="#a2b6cc" font-size="20" font-family="Verdana">GitHub-grounded local browser lane</text>
</svg>
""".strip()
    return Response(content=svg, media_type="image/svg+xml")


@app.post("/v1/crosstalk/send")
async def arena_crosstalk_send(req: CrossTalkSendRequest):
    try:
        from scripts.system.crosstalk_relay import emit_packet
    except Exception:
        logger.exception("Cross-talk relay import failed")
        return {"detail": "Cross-talk relay unavailable"}

    result = await asyncio.to_thread(
        emit_packet,
        sender=req.sender,
        recipient=req.recipient,
        intent=req.intent,
        task_id=req.task_id,
        summary=req.summary,
        status=req.status,
        proof=req.proof,
        next_action=req.next_action,
    )
    packet = result.get("packet", {}) if isinstance(result, dict) else {}
    return {
        "ok": bool(result.get("ok")) if isinstance(result, dict) else False,
        "packet_id": packet.get("packet_id"),
        "delivery": result.get("delivery", {}) if isinstance(result, dict) else {},
    }


@app.get("/v1/research/replit")
async def arena_replit_research(
    owner: str = Query(..., description="GitHub owner"),
    repo: Optional[str] = Query(None, description="Optional repository name filter"),
    limit: int = Query(6, ge=1, le=24),
):
    items = _local_repo_search(owner, repo, limit)
    return {"ok": True, "items": items, "owner": owner, "repo": repo}


@app.get("/v1/spaceport/status")
async def arena_spaceport_status():
    repo_links = _load_git_repo_links()
    origin = next((entry for entry in repo_links if entry["local_path"] == "."), None)
    repo_url = origin["url"] if origin else ""
    repo_name = origin["repo"] if origin else ROOT.name
    provider_rows = {row["tentacle"]: row for row in _arena_provider_rows()}
    rag_index = await asyncio.to_thread(_build_rag_index, "public:all", _rag_scope_files(public_only=True))
    return {
        "ok": True,
        "repo": {
            "name": repo_name,
            "branch": _repo_branch_name(),
            "url": repo_url,
            "connected": bool(repo_url),
        },
        "backends": {
            "huggingface": {
                "connected": bool(provider_rows.get("huggingface", {}).get("available")),
                "model": provider_rows.get("huggingface", {}).get("model"),
            },
            "ollama": {
                "connected": bool(provider_rows.get("ollama", {}).get("available")),
                "model": provider_rows.get("ollama", {}).get("model"),
            },
            "rag": {
                "enabled": True,
                "scope_key": rag_index["scope_key"],
                "files_indexed": rag_index["files_indexed"],
                "chunk_count": rag_index["chunk_count"],
                "built_at": rag_index["built_at"],
                "topics": _rag_topics_catalog(),
            },
        },
    }


def _public_file_response(requested_path: str) -> FileResponse:
    candidate = _resolve_safe_relative_file(PUBLIC_DIR, requested_path)
    if not candidate.is_file():
        raise FileNotFoundError(requested_path)
    return FileResponse(candidate)


def _docs_file_response(requested_path: str) -> FileResponse:
    candidate = _resolve_safe_relative_file(DOCS_DIR, requested_path)
    if not candidate.is_file():
        raise FileNotFoundError(requested_path)
    return FileResponse(candidate)


def _safe_http_slug(value: str) -> str:
    parsed = urllib.parse.urlparse(value if "://" in value else f"https://placeholder/{value.lstrip('/')}")
    return parsed.path.strip("/")


@lru_cache(maxsize=4)
def _allowed_relative_paths(root: str) -> frozenset[str]:
    root_path = Path(root)
    if not root_path.exists():
        return frozenset()
    return frozenset(path.relative_to(root_path).as_posix() for path in root_path.rglob("*") if path.is_file())


def _resolve_safe_relative_file(root: Path, requested_path: str) -> Path:
    if not root.exists():
        raise FileNotFoundError(requested_path)
    rel_path = PurePosixPath(str(requested_path).lstrip("/"))
    safe_rel = rel_path.as_posix()
    if rel_path.is_absolute() or any(part in {"", ".."} for part in rel_path.parts):
        raise FileNotFoundError(requested_path)
    allowed_paths = _allowed_relative_paths(str(root.resolve(strict=False)))
    matches = [allowed for allowed in allowed_paths if allowed == safe_rel]
    if not matches:
        raise FileNotFoundError(requested_path)
    candidate = (root / matches[0]).resolve(strict=False)
    return candidate


@app.get("/")
async def serve_aetherbrowser_index():
    if not PUBLIC_INDEX.exists():
        raise HTTPException(status_code=404, detail="public/index.html is missing")
    return FileResponse(PUBLIC_INDEX)


@app.get("/manifest.json")
async def serve_manifest():
    return _public_file_response("manifest.json")


@app.get("/sw.js")
async def serve_service_worker():
    return _public_file_response("sw.js")


@app.get("/{page_name}")
async def serve_public_page(page_name: str):
    if page_name == "site":
        if not DOCS_INDEX.exists():
            raise HTTPException(status_code=404, detail="docs/index.html is missing")
        return FileResponse(DOCS_INDEX)
    if page_name.startswith(("api", "v1")):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return _public_file_response(page_name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Not found")


@app.get("/site")
@app.get("/site/")
async def serve_docs_index():
    if not DOCS_INDEX.exists():
        raise HTTPException(status_code=404, detail="docs/index.html is missing")
    return FileResponse(DOCS_INDEX)


@app.get("/site/{site_path:path}")
async def serve_docs_page(site_path: str):
    try:
        return _docs_file_response(site_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Not found")


@app.post("/api/chat")
async def chat(req: ChatRequest):
    tongues = _classify_tongues(req.message)

    # Run through governance gate if available
    gate = _get_gate()
    gate_result = None
    decision = "ALLOW"
    trust_level = "PROVISIONAL"
    fib_index = 1
    cost = 0.0

    if gate is not None:
        try:
            gr = _gate_evaluate(gate, req.message)
            decision = gr.decision.value
            trust_level = gr.trust_level
            fib_index = gr.trust_index
            cost = round(gr.cost, 4)
            gate_result = {
                "decision": decision,
                "cost": cost,
                "spin_magnitude": gr.spin_magnitude,
                "signals": gr.signals,
                "tongue_coords": [round(c, 4) for c in gr.tongue_coords],
            }
        except Exception:
            logger.exception("Runtime gate evaluation failed")
            gate_result = {"error": "runtime gate unavailable"}

    fibonacci_index = min(fib_index, len(FIB_SEQUENCE) - 1)
    fib_value = FIB_SEQUENCE[fibonacci_index]

    # Route to model — Ollama local for "local", stub for others
    response_text = ""
    if req.model in {"local", "huggingface"} and decision != "DENY":
        ctx_lines: list[str] = []
        if req.mode:
            ctx_lines.append(f"MODE: {req.mode}")
        if req.active_file_name:
            ctx_lines.append(f"ACTIVE_FILE: {req.active_file_name}")
        if req.active_file_content:
            content = req.active_file_content
            if len(content) > 12000:
                content = content[:12000] + "\n...[TRUNCATED]..."
            ctx_lines.append("ACTIVE_FILE_CONTENT:\n" + content)
        prompt = req.message
        if ctx_lines:
            prompt = "\n".join(ctx_lines) + "\n\nUSER:\n" + req.message + "\n\nASSISTANT:"
        model_result = await asyncio.to_thread(_provider_response, req.model, prompt, req.hf_model)
        if model_result.get("ok"):
            response_text = str(model_result.get("text", ""))
        else:
            response_text = f"[{req.model.capitalize()} unavailable: {model_result.get('error', 'unknown error')}]"
    elif decision == "DENY":
        response_text = (
            f"[DENIED by governance gate. Cost: {cost}. "
            f"Signals: {gate_result.get('signals', []) if gate_result else []}]"
        )
    else:
        response_text = (
            f"[{req.model.capitalize()} model not wired yet. "
            f"Governance: {decision}. Trust: {trust_level} (FIB {fib_value}). "
            "Select 'Local' to use AetherBot via Ollama.]"
        )

    _append_jsonl(
        IDE_CHAT_LOG,
        {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "kind": "chat",
            "request": {
                "message": req.message,
                "model": req.model,
                "mode": req.mode,
                "active_file_name": req.active_file_name,
                "active_file_content_preview": _scrub_text((req.active_file_content or "")[:4000]),
                "active_file_content_len": len(req.active_file_content or ""),
            },
            "response": {
                "text": response_text,
                "tongues": tongues,
                "governance_decision": decision,
                "trust_level": trust_level,
                "fibonacci_index": fibonacci_index,
                "fibonacci_value": fib_value,
                "cost": cost,
            },
        },
    )

    return {
        "response": response_text,
        "tongues": tongues,
        "trust_level": trust_level,
        "fibonacci_index": fibonacci_index,
        "fibonacci_value": fib_value,
        "governance_decision": decision,
        "cost": cost,
        "model": req.model,
        "gate": gate_result,
    }


@app.post("/api/fact-check")
async def fact_check(req: FactCheckRequest):
    question = (req.question or "").strip()
    if not question:
        return {"ok": False, "error": "Question is required"}

    mode = (req.mode or "fact-check").strip().lower()
    provider = (req.provider or "grounded").strip().lower()
    rag_result = await asyncio.to_thread(_rag_search, question, req.max_sources, domain=None, public_only=False)
    sources = rag_result.get("results", [])
    grounding_prompt = _grounding_prompt(question, mode, sources)
    answer = _grounded_fallback_answer(question, mode, sources)
    provider_meta: dict[str, Any] = {"provider": provider, "status": "grounded-only"}

    gate = _get_gate()
    gate_result = None
    decision = "ALLOW"
    trust_level = "PROVISIONAL"
    cost = 0.0
    if gate is not None:
        try:
            gr = _gate_evaluate(gate, question)
            decision = gr.decision.value
            trust_level = gr.trust_level
            cost = round(gr.cost, 4)
            gate_result = {
                "decision": decision,
                "cost": cost,
                "spin_magnitude": gr.spin_magnitude,
                "signals": gr.signals,
                "tongue_coords": [round(c, 4) for c in gr.tongue_coords],
            }
        except Exception:
            logger.debug("Suppressed error", exc_info=True)
            gate_result = {"error": "Runtime gate evaluation failed"}

    if decision == "DENY":
        answer = "The governance gate denied this request before model routing. Narrow the question and retry."
        provider_meta = {"provider": provider, "status": "blocked-by-governance"}
    elif provider in {"local", "huggingface"}:
        model_result = await asyncio.to_thread(_provider_response, provider, grounding_prompt, req.hf_model)
        provider_meta = {
            "provider": provider,
            "status": "ok" if model_result.get("ok") else "fallback",
            "model": model_result.get("model"),
        }
        if model_result.get("ok"):
            answer = str(model_result.get("text", "")).strip()
        else:
            provider_meta["error"] = model_result.get("error")
            answer = f"{answer}\n\nModel provider note: {model_result.get('error', 'provider unavailable')}."

    _append_jsonl(
        IDE_CHAT_LOG,
        {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "kind": "fact_check",
            "request": {
                "question": question,
                "provider": provider,
                "mode": mode,
                "max_sources": req.max_sources,
                "allow_web": bool(req.allow_web),
            },
            "response": {
                "answer": answer,
                "source_count": len(sources),
                "governance_decision": decision,
                "trust_level": trust_level,
                "cost": cost,
                "provider_meta": provider_meta,
            },
        },
    )

    return {
        "ok": True,
        "question": question,
        "answer": answer,
        "mode": mode,
        "provider": provider,
        "provider_meta": provider_meta,
        "sources": sources,
        "source_count": len(sources),
        "rag": {"enabled": True, "index": rag_result.get("index", {})},
        "governance_decision": decision,
        "trust_level": trust_level,
        "cost": cost,
        "gate": gate_result,
        "web_search": {
            "enabled": False,
            "requested": bool(req.allow_web),
            "status": "not-wired-yet",
        },
        "training_capture": {
            "logged": True,
            "log_path": str(IDE_CHAT_LOG),
        },
    }


# =========================================================================== #
#  TAB 3: ROOMS — Red Team Sandbox
# =========================================================================== #


class RedTeamRunRequest(BaseModel):
    suite: Optional[str] = None  # Optional: run a specific suite only


@app.post("/api/red-team/run")
async def red_team_run(req: RedTeamRunRequest = RedTeamRunRequest()):
    """Run the adversarial benchmark test suite via subprocess."""
    test_file = ROOT / "tests" / "adversarial" / "test_adversarial_benchmark.py"
    if not test_file.exists():
        return {"error": "Benchmark file not found", "path": str(test_file)}

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(test_file),
        "-v",
        "--tb=short",
        "--no-header",
        "-q",
    ]

    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(ROOT),
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""

        # Parse pytest output
        passed = len(re.findall(r" PASSED", stdout))
        failed = len(re.findall(r" FAILED", stdout))
        errors = len(re.findall(r" ERROR", stdout))
        total = passed + failed + errors

        # Extract individual test results
        results = []
        for line in stdout.splitlines():
            if " PASSED" in line or " FAILED" in line or " ERROR" in line:
                status = "PASSED" if " PASSED" in line else ("FAILED" if " FAILED" in line else "ERROR")
                test_name = line.split("::")[1].split(" ")[0] if "::" in line else line.strip()
                results.append({"test": test_name, "status": status})

        return {
            "total": total,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "results": results,
            "exit_code": proc.returncode,
            "stdout_tail": stdout[-2000:] if len(stdout) > 2000 else stdout,
            "stderr_tail": stderr[-1000:] if len(stderr) > 1000 else stderr,
        }
    except subprocess.TimeoutExpired:
        logger.debug("Suppressed error", exc_info=True)
        return {"error": "Benchmark timed out (120s limit)", "total": 0, "passed": 0, "failed": 0, "results": []}
    except Exception:
        logger.exception("Red team benchmark execution failed")
        return {"error": "Benchmark execution failed", "total": 0, "passed": 0, "failed": 0, "results": []}


@app.get("/api/red-team/suites")
async def red_team_suites():
    """List available test suites with probe counts."""
    suites_dir = ROOT / "tests" / "adversarial"
    suites = []

    # Known suites from the HTML UI
    known = [
        {"id": "adversarial", "name": "Adversarial Benchmark", "file": "test_adversarial_benchmark.py", "probes": 12},
        {"id": "null-space", "name": "Null-Space Detection", "file": "test_null_space.py", "probes": 9},
        {"id": "hard-negatives", "name": "Hard-Negative Benign", "file": "test_hard_negatives.py", "probes": 11},
        {"id": "phi-poincare", "name": "Phi-Poincare Edge Cases", "file": "test_phi_poincare_edge.py", "probes": 35},
        {"id": "golden-vectors", "name": "Golden Vector Parity", "file": "test_golden_vector_parity.py", "probes": 48},
    ]

    for suite in known:
        path = suites_dir / suite["file"]
        suite["exists"] = path.exists()
        # If the file exists, try to count test functions
        if path.exists():
            try:
                content = path.read_text(encoding="utf-8")
                test_count = len(re.findall(r"^\s*def test_", content, re.MULTILINE))
                if test_count > 0:
                    suite["probes"] = test_count
            except Exception:
                logger.debug("Failed to inspect adversarial suite file %s", path, exc_info=True)
        suites.append(suite)

    return {"suites": suites, "total_probes": sum(s["probes"] for s in suites)}


# =========================================================================== #
#  TAB 4: VAULT — Obsidian Knowledge Graph
# =========================================================================== #


def _run_subprocess(cmd: List[str], timeout: int = 60) -> Dict[str, Any]:
    """Run a subprocess and return stdout/stderr/exit_code."""
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(ROOT),
        )
        return {
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "exit_code": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        logger.debug("Suppressed error", exc_info=True)
        return {"stdout": "", "stderr": "timeout", "exit_code": -1}
    except Exception:
        logger.exception("Subprocess invocation failed")
        return {"stdout": "", "stderr": "subprocess failed", "exit_code": -1}


@app.get("/api/vault/stats")
async def vault_stats():
    """Scan the Obsidian vault and return stats."""
    vault_sync = ROOT / "scripts" / "apollo" / "obsidian_vault_sync.py"

    # Try running the scan command
    if vault_sync.exists():
        scan_result = await asyncio.to_thread(
            _run_subprocess,
            [sys.executable, str(vault_sync), "scan"],
            timeout=60,
        )
        graph_result = await asyncio.to_thread(
            _run_subprocess,
            [sys.executable, str(vault_sync), "graph"],
            timeout=60,
        )
        stdout = scan_result.get("stdout", "")

        # Try to parse structured output
        notes = 0
        edges = 0
        orphans = 0
        tongues_dist: Dict[str, int] = {}
        sft_pairs = 0

        # Parse lines for metrics
        for line in stdout.splitlines():
            if "notes" in line.lower() or "files" in line.lower():
                nums = re.findall(r"\d+", line)
                if nums:
                    notes = int(nums[0])
            if "edge" in line.lower() or "link" in line.lower():
                nums = re.findall(r"\d+", line)
                if nums:
                    edges = int(nums[0])
            if "orphan" in line.lower():
                nums = re.findall(r"\d+", line)
                if nums:
                    orphans = int(nums[0])

        # Check if the graph JSON exists for more accurate stats
        graph_file = ROOT / "artifacts" / "apollo" / "obsidian_graph.json"
        if graph_file.exists():
            try:
                graph = json.loads(graph_file.read_text(encoding="utf-8"))
                if "stats" in graph and isinstance(graph["stats"], dict):
                    stats = graph["stats"]
                    notes = int(stats.get("total_notes", notes))
                    edges = int(stats.get("total_links", edges))
                    orphans = int(stats.get("orphan_count", orphans))
                    tongues_dist = (
                        stats.get("tongues", tongues_dist) if isinstance(stats.get("tongues"), dict) else tongues_dist
                    )
                else:
                    if "nodes" in graph and isinstance(graph["nodes"], list):
                        notes = len(graph["nodes"])
                    if "edges" in graph and isinstance(graph["edges"], list):
                        edges = len(graph["edges"])
            except Exception:
                logger.debug("Suppressed error", exc_info=True)

        # Check SFT output
        sft_file = ROOT / "training-data" / "apollo" / "obsidian_vault_sft.jsonl"
        if sft_file.exists():
            try:
                sft_pairs = sum(1 for _ in sft_file.open(encoding="utf-8"))
            except Exception:
                logger.debug("Suppressed error", exc_info=True)

        return {
            "notes": notes,
            "edges": edges,
            "orphans": orphans,
            "tongues": tongues_dist,
            "sft_pairs": sft_pairs,
            "scan_output": stdout[:2000] if stdout else "scan completed",
            "graph_output": graph_result.get("stdout", "")[:1000],
            "exit_code": max(scan_result.get("exit_code", 0), graph_result.get("exit_code", 0)),
        }
    else:
        return {
            "notes": 0,
            "edges": 0,
            "orphans": 0,
            "tongues": {},
            "sft_pairs": 0,
            "scan_output": "vault sync script not found",
            "exit_code": -1,
        }


@app.get("/api/vault/search")
async def vault_search(q: str = Query(..., description="Search query")):
    """Search vault notes by keyword."""
    # Fallback: search the vault directory directly
    vault_path = _safe_vault_root()
    results: List[Dict[str, Any]] = []

    if vault_path.exists():
        try:
            query_lower = q.lower()
            for md_file in vault_path.rglob("*.md"):
                try:
                    resolved_file = md_file.resolve()
                    if md_file.is_symlink() or not _is_path_within(resolved_file, vault_path):
                        logger.warning("Skipping vault search file outside allowed root: %s", md_file)
                        continue
                    content = md_file.read_text(encoding="utf-8", errors="ignore")
                    if query_lower in content.lower() or query_lower in md_file.stem.lower():
                        # Extract first heading
                        heading_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
                        title = heading_match.group(1) if heading_match else md_file.stem
                        # Extract snippet around match
                        idx = content.lower().find(query_lower)
                        snippet = content[max(0, idx - 50) : idx + 100].replace("\n", " ").strip() if idx >= 0 else ""
                        results.append(
                            {
                                "title": title,
                                "path": str(md_file.relative_to(vault_path)),
                                "snippet": snippet[:200],
                                "size": md_file.stat().st_size,
                            }
                        )
                        if len(results) >= 20:
                            break
                except Exception:
                    logger.debug("Suppressed vault search read failure for %s", md_file, exc_info=True)
                    continue
        except Exception:
            logger.debug("Suppressed vault search traversal failure for %s", vault_path, exc_info=True)

    # If vault not accessible, try searching docs/ in the repo
    if not results:
        docs_path = ROOT / "docs"
        if docs_path.exists():
            query_lower = q.lower()
            for md_file in docs_path.rglob("*.md"):
                try:
                    content = md_file.read_text(encoding="utf-8", errors="ignore")
                    if query_lower in content.lower() or query_lower in md_file.stem.lower():
                        heading_match = re.search(r"^#\s+(.+)$", content, re.MULTILINE)
                        title = heading_match.group(1) if heading_match else md_file.stem
                        idx = content.lower().find(query_lower)
                        snippet = content[max(0, idx - 50) : idx + 100].replace("\n", " ").strip() if idx >= 0 else ""
                        results.append(
                            {
                                "title": title,
                                "path": str(md_file.relative_to(ROOT)),
                                "snippet": snippet[:200],
                                "size": md_file.stat().st_size,
                            }
                        )
                        if len(results) >= 20:
                            break
                except Exception:
                    logger.debug("Suppressed docs search read failure for %s", md_file, exc_info=True)
                    continue

    return {"query": q, "count": len(results), "results": results}


@app.post("/api/vault/sync")
async def vault_sync():
    """Trigger vault sync + cloud push."""
    vault_sync_script = ROOT / "scripts" / "apollo" / "obsidian_vault_sync.py"
    if not vault_sync_script.exists():
        return {"error": "obsidian_vault_sync.py not found", "synced": False}

    # Run connect/apply, export SFT, graph build, then cloud sync
    connect_result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(vault_sync_script), "connect", "--apply"],
        timeout=90,
    )
    export_result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(vault_sync_script), "export-sft"],
        timeout=90,
    )
    graph_result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(vault_sync_script), "graph"],
        timeout=60,
    )
    sync_result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(vault_sync_script), "sync-cloud"],
        timeout=60,
    )

    # Return updated stats as well (used by the Ops tab).
    stats = {"notes": 0, "edges": 0, "orphans": 0, "tongues": {}, "sft_pairs": 0}
    graph_file = ROOT / "artifacts" / "apollo" / "obsidian_graph.json"
    if graph_file.exists():
        try:
            graph = json.loads(graph_file.read_text(encoding="utf-8"))
            if "stats" in graph and isinstance(graph["stats"], dict):
                s = graph["stats"]
                stats["notes"] = int(s.get("total_notes", 0))
                stats["edges"] = int(s.get("total_links", 0))
                stats["orphans"] = int(s.get("orphan_count", 0))
                stats["tongues"] = s.get("tongues", {}) if isinstance(s.get("tongues"), dict) else {}
        except Exception:
            logger.debug("Suppressed obsidian graph stats read failure", exc_info=True)
    sft_file = ROOT / "training-data" / "apollo" / "obsidian_vault_sft.jsonl"
    if sft_file.exists():
        try:
            stats["sft_pairs"] = sum(1 for _ in sft_file.open(encoding="utf-8"))
        except Exception:
            logger.debug("Suppressed obsidian SFT count failure", exc_info=True)

    return {
        "synced": sync_result.get("exit_code", -1) == 0,
        **stats,
        "connect_output": connect_result.get("stdout", "")[:1000],
        "export_output": export_result.get("stdout", "")[:1000],
        "graph_output": graph_result.get("stdout", "")[:1000],
        "sync_output": sync_result.get("stdout", "")[:1000],
        "errors": [
            e
            for e in [
                connect_result.get("stderr", ""),
                export_result.get("stderr", ""),
                graph_result.get("stderr", ""),
                sync_result.get("stderr", ""),
            ]
            if e and e != "timeout"
        ],
    }


# =========================================================================== #
#  TAB 5: OPS — Operational Commands
# =========================================================================== #


class ContactFormPayload(BaseModel):
    name: str
    email: str
    subject: str
    message: str
    page: Optional[str] = None


@app.post("/api/contact")
async def contact_submit(payload: ContactFormPayload):
    """Receive contact form submissions from the website and notify via email."""
    try:
        from scripts.system.email_service import send_contact_notification

        result = send_contact_notification(
            name=payload.name,
            email=payload.email,
            subject=payload.subject,
            message=payload.message,
            page=payload.page,
        )
        if result["ok"]:
            return {"ok": True, "message": "Message sent. We usually reply within 24 hours."}
        return {"ok": False, "error": "Email delivery failed"}
    except Exception as e:
        logger.warning("Contact form error: %s", type(e).__name__)
        return {"ok": False, "error": "Unable to send message. Please try again later."}


@app.post("/api/ops/check-email")
async def ops_check_email():
    """Run the Apollo email reader and return classified digests."""
    script = ROOT / "scripts" / "apollo" / "email_reader.py"
    if not script.exists():
        return {"error": "email_reader.py not found", "digests": []}

    result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(script)],
        timeout=30,
    )
    return {
        "output": result.get("stdout", "")[:2000],
        "exit_code": result.get("exit_code", -1),
        "errors": result.get("stderr", "")[:500] if result.get("stderr") else None,
    }


@app.post("/api/ops/youtube-review")
async def ops_youtube_review():
    """Run video_review.py review-all."""
    script = ROOT / "scripts" / "apollo" / "video_review.py"
    if not script.exists():
        return {"error": "video_review.py not found"}

    result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(script), "review-all"],
        timeout=60,
    )
    return {
        "output": result.get("stdout", "")[:2000],
        "exit_code": result.get("exit_code", -1),
        "errors": result.get("stderr", "")[:500] if result.get("stderr") else None,
    }


@app.post("/api/ops/tor-sweep")
async def ops_tor_sweep():
    """Run tor_sweeper.py sweep."""
    script = ROOT / "scripts" / "apollo" / "tor_sweeper.py"
    if not script.exists():
        return {"error": "tor_sweeper.py not found"}

    result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(script), "sweep"],
        timeout=90,
    )
    return {
        "output": result.get("stdout", "")[:2000],
        "exit_code": result.get("exit_code", -1),
        "errors": result.get("stderr", "")[:500] if result.get("stderr") else None,
    }


@app.post("/api/ops/run-tests")
async def ops_run_tests():
    """Run pytest and return pass/fail summary."""
    cmd = [sys.executable, "-m", "pytest", "tests/", "-v", "--tb=short", "-q", "--no-header"]

    result = await asyncio.to_thread(
        _run_subprocess,
        cmd,
        timeout=120,
    )
    stdout = result.get("stdout", "")
    passed = len(re.findall(r" PASSED", stdout))
    failed = len(re.findall(r" FAILED", stdout))
    errors = len(re.findall(r" ERROR", stdout))

    return {
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "total": passed + failed + errors,
        "summary": f"{passed} passed, {failed} failed, {errors} errors",
        "exit_code": result.get("exit_code", -1),
        "output_tail": stdout[-2000:] if len(stdout) > 2000 else stdout,
    }


@app.get("/api/ops/git-status")
async def ops_git_status():
    """Return git status + recent log."""
    status_result = await asyncio.to_thread(
        _run_subprocess,
        ["git", "status", "--short"],
        timeout=10,
    )
    log_result = await asyncio.to_thread(
        _run_subprocess,
        ["git", "log", "--oneline", "-5"],
        timeout=10,
    )
    branch_result = await asyncio.to_thread(
        _run_subprocess,
        ["git", "branch", "--show-current"],
        timeout=10,
    )

    branch = branch_result.get("stdout", "").strip()
    status_lines = [line for line in status_result.get("stdout", "").splitlines() if line.strip()]
    log_lines = [line.strip() for line in log_result.get("stdout", "").splitlines() if line.strip()]

    modified = sum(1 for line in status_lines if line.startswith(" M") or line.startswith("M "))
    untracked = sum(1 for line in status_lines if line.startswith("??"))
    staged = sum(1 for line in status_lines if line[0] in "MADR" and line[0] != "?")

    return {
        "branch": branch,
        "modified": modified,
        "untracked": untracked,
        "staged": staged,
        "status": status_lines[:30],
        "recent_commits": log_lines,
    }


class MomentumRunRequest(BaseModel):
    train_id: str = "daily_ops"
    execute: bool = True
    flow: Optional[str] = None
    max_parallel: Optional[int] = None


def _parse_last_json(stdout: str) -> dict[str, Any] | None:
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
            return payload if isinstance(payload, dict) else None
        except Exception:
            logger.debug("Suppressed error", exc_info=True)
            continue
    return None


@app.post("/api/ops/momentum/run")
async def ops_momentum_run(req: MomentumRunRequest = MomentumRunRequest()):
    """Run a configured Momentum Train by id (safe allowlist)."""
    cfg = MOMENTUM_TRAIN_CONFIGS.get(req.train_id)
    if not cfg or not cfg.exists():
        return {"error": f"Unknown or missing train_id: {req.train_id}", "ok": False}

    runner = ROOT / "scripts" / "system" / "momentum_train.py"
    if not runner.exists():
        return {"error": "momentum_train.py not found", "ok": False}

    cmd = [sys.executable, str(runner), "--config", str(cfg)]
    if req.flow:
        # Sanitise flow parameter: reject path traversal and shell metacharacters
        safe_flow = re.sub(r"[^A-Za-z0-9_\-.]", "", str(req.flow))
        if safe_flow != str(req.flow):
            return {"error": "Invalid flow parameter (disallowed characters)", "ok": False}
        cmd += ["--flow", safe_flow]
    if req.execute:
        cmd += ["--execute"]
    if req.max_parallel:
        cmd += ["--max-parallel", str(int(req.max_parallel))]

    result = await asyncio.to_thread(_run_subprocess, cmd, timeout=600)
    parsed = _parse_last_json(result.get("stdout", ""))
    if parsed:
        return parsed
    return {
        "ok": result.get("exit_code", -1) == 0,
        "train_id": req.train_id,
        "stdout": result.get("stdout", "")[:2000],
        "stderr": result.get("stderr", "")[:800] if result.get("stderr") else None,
        "exit_code": result.get("exit_code", -1),
    }


@app.get("/api/ops/momentum/latest")
async def ops_momentum_latest(train_id: str = "daily_ops"):
    """Return the latest Momentum Train state.json summary (no execution)."""
    momentum_run_roots = {
        name: (MOMENTUM_RUNS_DIR / cfg_path.stem).resolve(strict=False)
        for name, cfg_path in MOMENTUM_TRAIN_CONFIGS.items()
    }
    run_root = momentum_run_roots.get(train_id)
    if run_root is None:
        return {"error": f"Unknown train_id: {train_id}", "ok": False}
    if not _is_path_within(run_root, MOMENTUM_RUNS_DIR):
        return {"error": "Invalid train_id", "ok": False}
    if not run_root.exists():
        return {"error": f"No runs found for train_id={train_id}", "ok": False}
    dirs = [p for p in run_root.iterdir() if p.is_dir()]
    if not dirs:
        return {"error": f"No runs found for train_id={train_id}", "ok": False}
    latest = sorted(dirs, key=lambda p: p.name)[-1]
    state_path = latest / "state.json"
    if not state_path.exists():
        return {"error": f"state.json missing for {latest.name}", "ok": False}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return {"error": "Could not read momentum train state", "ok": False}

    stations = state.get("stations", {}) if isinstance(state, dict) else {}
    statuses: dict[str, str] = {}
    for key, node in stations.items():
        if isinstance(node, dict):
            statuses[key] = str(node.get("status", "unknown"))

    failed = sum(1 for v in statuses.values() if v == "failed")
    completed = sum(1 for v in statuses.values() if v == "completed")
    return {
        "ok": bool(state.get("ok", False)),
        "train_id": train_id,
        "run_dir": str(latest.relative_to(ROOT)),
        "finished_at": state.get("finished_at"),
        "station_count": len(statuses),
        "completed": completed,
        "failed": failed,
        "statuses": statuses,
    }


class ChessboardGenerateRequest(BaseModel):
    goal: str = "Improve SCBE long-running agentic workflows with governed momentum trains."


@app.post("/api/ops/chessboard/generate")
async def ops_chessboard_generate(req: ChessboardGenerateRequest = ChessboardGenerateRequest()):
    """Generate a chessboard dev-stack packet set for a given goal."""
    script = ROOT / "scripts" / "system" / "chessboard_dev_stack.py"
    if not script.exists():
        return {"error": "chessboard_dev_stack.py not found", "ok": False}
    # Sanitise goal parameter: reject shell metacharacters and path traversal sequences
    safe_goal = re.sub(r"[^\w\s.,!?:;\-/()'\"]", "", str(req.goal))[:500]
    if not safe_goal.strip():
        return {"error": "Invalid goal parameter (empty after sanitisation)", "ok": False}
    result = await asyncio.to_thread(
        _run_subprocess,
        [sys.executable, str(script), "--goal", safe_goal],
        timeout=60,
    )
    parsed = _parse_last_json(result.get("stdout", ""))
    if parsed:
        return parsed
    return {
        "ok": result.get("exit_code", -1) == 0,
        "stdout": result.get("stdout", "")[:2000],
        "stderr": result.get("stderr", "")[:800] if result.get("stderr") else None,
        "exit_code": result.get("exit_code", -1),
    }


@app.get("/api/ops/chessboard/latest")
async def ops_chessboard_latest():
    """Return the latest generated chessboard packet set."""
    if not CHESSBOARD_ARTIFACTS_DIR.exists():
        return {"error": "No chessboard artifacts dir found", "ok": False}
    dirs = [p for p in CHESSBOARD_ARTIFACTS_DIR.iterdir() if p.is_dir()]
    if not dirs:
        return {"error": "No chessboard packet runs found", "ok": False}
    latest = sorted(dirs, key=lambda p: p.name)[-1]
    meta_path = latest / "meta.json"
    packets_path = latest / "packets.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        packets = json.loads(packets_path.read_text(encoding="utf-8")) if packets_path.exists() else {}
    except Exception:
        logger.debug("Suppressed error", exc_info=True)
        return {"error": "Could not read latest chessboard artifacts", "ok": False}
    return {
        "ok": True,
        "output_dir": str(latest.relative_to(ROOT)),
        "meta": meta,
        "packets": packets,
    }


# =========================================================================== #
#  CLI — Safe command interpreter (web-usable)
# =========================================================================== #


class CliRunRequest(BaseModel):
    command: str = "help"


def _cli_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _cli_truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n...(truncated)...\n"


def _cli_command_registry() -> list[dict[str, Any]]:
    """A small interoperability matrix for multi-lane ops."""
    return [
        {
            "cmd": "help",
            "lane": "offline",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Show CLI help + examples.",
            "example": "help",
        },
        {
            "cmd": "matrix",
            "lane": "offline",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Return the interoperability matrix for safe commands.",
            "example": "matrix",
        },
        {
            "cmd": "trust <url>",
            "lane": "browse",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Classify a URL against trusted_external_sites.json (safe allowlist).",
            "example": "trust aethermoore.com",
        },
        {
            "cmd": "vault stats|search <q>|sync",
            "lane": "vault",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Vault operations (local Obsidian vault).",
            "example": 'vault search "harmonic wall"',
        },
        {
            "cmd": "ops email|youtube|tor|tests|git",
            "lane": "ops",
            "interop": {"web": True, "python": True, "node": False, "connectors": True},
            "desc": "Run operational tasks through the same endpoints used by the Ops tab buttons.",
            "example": "ops tests",
        },
        {
            "cmd": "bus run|summarize|analyze|perf|verify|replay ...",
            "lane": "agent-bus",
            "interop": {"web": True, "python": True, "node": False, "connectors": True},
            "desc": "Dispatch safe Agent Bus operations through the existing CLI harness.",
            "example": 'bus run "check the repo health" --no-search',
        },
        {
            "cmd": "harness plan <intent...> [--permission-mode observe|assist] [--language python|typescript]",
            "lane": "coding-harness",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Compile an operator intent into a policy-checked coding harness plan. Read-only from the browser.",
            "example": 'harness plan "fix failing lint in public arena" --permission-mode observe',
        },
        {
            "cmd": "momentum run <train_id> [--flow X] [--execute] [--max-parallel N]",
            "lane": "momentum",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Run a Momentum Train (safe allowlist of configs).",
            "example": "momentum run daily_ops --execute --max-parallel 3",
        },
        {
            "cmd": "momentum latest [train_id]",
            "lane": "momentum",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Show the latest Momentum Train summary (no execution).",
            "example": "momentum latest daily_ops",
        },
        {
            "cmd": "chessboard generate <goal...> | chessboard latest",
            "lane": "chessboard",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Generate or view the latest chessboard dev-stack packet set.",
            "example": 'chessboard generate "Draft AetherBrowser Mobile V1 spec"',
        },
        {
            "cmd": "docs list | docs show <key>",
            "lane": "docs",
            "interop": {"web": True, "python": True, "node": False, "connectors": False},
            "desc": "Show curated docs safely (registry, not arbitrary file reads).",
            "example": "docs show aetherbrowser-config",
        },
    ]


def _cli_help_text() -> str:
    lines = [
        "AetherBrowser CLI (SAFE MODE)",
        "",
        "This endpoint is a command interpreter for the AetherBrowser web UI and for AI callers.",
        "It is allowlist-only (no arbitrary shell).",
        "",
        "Core commands:",
        "  help",
        "  matrix",
        "  trust <url>",
        "  vault stats",
        '  vault search "query"',
        "  vault sync",
        "  ops email|youtube|tor|tests|git",
        '  bus run "task..." [--no-search]',
        '  bus summarize "query..."',
        "  bus analyze <url>",
        "  bus perf",
        "  bus verify [events.jsonl]",
        "  bus replay [events.jsonl] [--by-task]",
        '  harness plan "intent..." [--permission-mode observe|assist] [--language python|typescript]',
        "  momentum run <train_id> [--flow X] [--execute] [--max-parallel N]",
        "  momentum latest [train_id]",
        '  chessboard generate "goal..."',
        "  chessboard latest",
        "  docs list",
        "  docs show <key>",
        "",
        "Examples:",
        "  trust aethermoore.com",
        '  vault search "phi poincare"',
        "  ops tests",
        '  bus run "inspect current repo health" --no-search',
        '  harness plan "add a regression test for the arena command parser"',
        "  momentum run daily_ops --execute --max-parallel 3",
        '  chessboard generate "Improve long-running agent workflows"',
        "  docs show aetherbrowser-config",
    ]
    return "\n".join(lines)


def _cli_docs_list() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key, path in sorted(CLI_DOCS_REGISTRY.items(), key=lambda kv: kv[0]):
        items.append(
            {
                "key": key,
                "path": str(path.relative_to(ROOT)) if path.exists() else str(path),
                "exists": path.exists(),
            }
        )
    return items


def _cli_docs_show(key: str, max_chars: int = 9000) -> dict[str, Any]:
    path = CLI_DOCS_REGISTRY.get(key)
    if not path:
        return {"ok": False, "error": f"Unknown doc key: {key}", "docs": _cli_docs_list()}
    if not path.exists():
        return {"ok": False, "error": f"Doc missing: {path}", "key": key, "path": str(path)}
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        logger.exception("Failed to read CLI doc %s", path)
        return {"ok": False, "error": "Could not read document", "key": key, "path": str(path)}
    return {
        "ok": True,
        "key": key,
        "path": str(path.relative_to(ROOT)),
        "content": _cli_truncate(content, max_chars),
    }


def _cli_parse_flags(parts: list[str]) -> dict[str, Any]:
    """Very small flag parser for safe allowlisted CLI verbs."""
    out: dict[str, Any] = {"args": []}
    i = 0
    while i < len(parts):
        p = parts[i]
        if p == "--flow" and i + 1 < len(parts):
            out["flow"] = parts[i + 1]
            i += 2
            continue
        if p == "--execute":
            out["execute"] = True
            i += 1
            continue
        if p == "--max-parallel" and i + 1 < len(parts):
            try:
                out["max_parallel"] = int(parts[i + 1])
            except Exception:
                logger.debug("Suppressed error", exc_info=True)
                out["max_parallel"] = parts[i + 1]
            i += 2
            continue
        if p == "--permission-mode" and i + 1 < len(parts):
            out["permission_mode"] = parts[i + 1]
            i += 2
            continue
        if p == "--language" and i + 1 < len(parts):
            out["language"] = parts[i + 1]
            i += 2
            continue
        if p == "--seed" and i + 1 < len(parts):
            try:
                out["seed"] = int(parts[i + 1])
            except Exception:
                logger.debug("Suppressed error", exc_info=True)
                out["seed"] = parts[i + 1]
            i += 2
            continue
        if p == "--tool" and i + 1 < len(parts):
            out["tool"] = parts[i + 1]
            i += 2
            continue
        if p == "--no-search":
            out["no_search"] = True
            i += 1
            continue
        if p == "--by-task":
            out["by_task"] = True
            i += 1
            continue
        out["args"].append(p)
        i += 1
    return out


def _cli_limited_subprocess_payload(
    *,
    lane: str,
    cmd: list[str],
    timeout: int,
    stdout_chars: int = 5000,
    stderr_chars: int = 1200,
) -> dict[str, Any]:
    result = _run_subprocess(cmd, timeout=timeout)
    return {
        "ok": result.get("exit_code", -1) == 0,
        "lane": lane,
        "exit_code": result.get("exit_code", -1),
        "stdout": (result.get("stdout") or "")[:stdout_chars],
        "stderr": (result.get("stderr") or "")[:stderr_chars] if result.get("stderr") else None,
    }


async def _cli_agent_bus(rest: list[str]) -> dict[str, Any]:
    if not rest:
        return {
            "ok": False,
            "error": "Usage: bus run|summarize|analyze|perf|verify|replay ...",
        }

    sub = rest[0].lower()
    flags = _cli_parse_flags(rest[1:])
    args = [str(x) for x in flags.get("args", [])]
    base = [sys.executable, "-m", "agents.agent_bus_cli"]

    if sub in {"run", "ask"}:
        prompt = " ".join(args).strip().strip('"')
        if not prompt:
            return {"ok": False, "error": 'Usage: bus run "task..." [--no-search]'}
        cmd = base + ["run", prompt, "--mode", "headless", "--max-sources", "3", "--budget", "0"]
        if flags.get("no_search"):
            cmd.append("--no-search")
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=cmd,
            timeout=180,
        )

    if sub == "summarize":
        query = " ".join(args).strip().strip('"')
        if not query:
            return {"ok": False, "error": 'Usage: bus summarize "query..."'}
        cmd = base + ["summarize", query, "--mode", "headless", "--max-sources", "5"]
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=cmd,
            timeout=180,
        )

    if sub == "analyze":
        if not args:
            return {"ok": False, "error": "Usage: bus analyze <url>"}
        cmd = base + ["analyze", args[0], "--mode", "headless"]
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=cmd,
            timeout=180,
        )

    if sub == "perf":
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=base + ["perf"],
            timeout=30,
        )

    if sub == "verify":
        path = args[0] if args else "artifacts/agent-bus/events.jsonl"
        cmd = base + ["verify", path]
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=cmd,
            timeout=60,
        )

    if sub == "replay":
        path = args[0] if args else "artifacts/agent-bus/events.jsonl"
        cmd = base + ["replay", path]
        if flags.get("by_task"):
            cmd.append("--by-task")
        return await asyncio.to_thread(
            _cli_limited_subprocess_payload,
            lane="agent-bus",
            cmd=cmd,
            timeout=60,
        )

    return {"ok": False, "error": f"Unknown bus subcommand: {sub}"}


def _cli_harness_plan(rest: list[str]) -> dict[str, Any]:
    if not rest or rest[0].lower() != "plan":
        return {"ok": False, "error": "Usage: harness plan <intent...> [--permission-mode observe|assist]"}

    flags = _cli_parse_flags(rest[1:])
    intent = " ".join(str(x) for x in flags.get("args", [])).strip().strip('"')
    if not intent:
        return {"ok": False, "error": "Usage: harness plan <intent...>"}

    permission_mode = str(flags.get("permission_mode") or "observe")
    language = str(flags.get("language") or "python")
    requested_tool = flags.get("tool")
    if permission_mode not in {"observe", "assist"}:
        return {"ok": False, "error": "Browser harness supports permission modes: observe, assist"}
    if language not in {"python", "typescript", "go"}:
        return {"ok": False, "error": "Supported harness languages: python, typescript, go"}

    from src.coding_spine.command_compiler import compile_intent_to_plan

    plan = compile_intent_to_plan(
        intent=intent,
        permission_mode=permission_mode,
        preferred_language=language,
        requested_tool=str(requested_tool) if requested_tool else None,
    )
    return {"ok": True, "lane": "coding-harness", "result": plan}


async def _cli_dispatch(parts: list[str]) -> dict[str, Any]:
    if not parts:
        return {"ok": True, "result": _cli_help_text()}

    cmd = parts[0].lower()
    rest = parts[1:]

    if cmd in {"help", "?"}:
        return {"ok": True, "result": _cli_help_text()}

    if cmd in {"matrix", "commands"}:
        return {"ok": True, "result": _cli_command_registry()}

    if cmd == "trust":
        if not rest:
            return {"ok": False, "error": "Usage: trust <url>"}
        return _classify_url(rest[0])

    if cmd == "health":
        return await health()

    if cmd == "vault":
        if not rest or rest[0].lower() == "stats":
            return await vault_stats()
        if rest[0].lower() == "sync":
            return await vault_sync()
        if rest[0].lower() == "search":
            q = " ".join(rest[1:]).strip().strip('"')
            if not q:
                return {"ok": False, "error": "Usage: vault search <query>"}
            return await vault_search(q=q)
        return {"ok": False, "error": "Unknown vault subcommand. Try: vault stats|search|sync"}

    if cmd == "ops":
        if not rest:
            return {"ok": False, "error": "Usage: ops email|youtube|tor|tests|git"}
        op = rest[0].lower()
        if op in {"email", "mail"}:
            return await ops_check_email()
        if op in {"youtube", "yt"}:
            return await ops_youtube_review()
        if op in {"tor", "onion"}:
            return await ops_tor_sweep()
        if op in {"tests", "test"}:
            return await ops_run_tests()
        if op in {"git", "status"}:
            return await ops_git_status()
        return {"ok": False, "error": f"Unknown ops subcommand: {op}"}

    if cmd == "bus":
        return await _cli_agent_bus(rest)

    if cmd in {"harness", "code"}:
        return _cli_harness_plan(rest)

    if cmd == "momentum":
        if not rest:
            return {"ok": False, "error": "Usage: momentum run|latest ..."}
        sub = rest[0].lower()
        if sub == "latest":
            train_id = rest[1] if len(rest) >= 2 else "daily_ops"
            return await ops_momentum_latest(train_id=train_id)
        if sub == "run":
            if len(rest) < 2:
                return {
                    "ok": False,
                    "error": "Usage: momentum run <train_id> [--flow X] [--execute] [--max-parallel N]",
                }
            flags = _cli_parse_flags(rest[2:])
            req = MomentumRunRequest(
                train_id=rest[1],
                flow=flags.get("flow"),
                execute=bool(flags.get("execute", False)),
                max_parallel=flags.get("max_parallel"),
            )
            return await ops_momentum_run(req=req)
        return {"ok": False, "error": f"Unknown momentum subcommand: {sub}"}

    if cmd == "chessboard":
        if not rest:
            return {"ok": False, "error": "Usage: chessboard generate|latest ..."}
        sub = rest[0].lower()
        if sub == "latest":
            return await ops_chessboard_latest()
        if sub == "generate":
            goal = " ".join(rest[1:]).strip().strip('"')
            if not goal:
                return {"ok": False, "error": "Usage: chessboard generate <goal...>"}
            return await ops_chessboard_generate(req=ChessboardGenerateRequest(goal=goal))
        return {"ok": False, "error": f"Unknown chessboard subcommand: {sub}"}

    if cmd == "docs":
        if not rest or rest[0].lower() == "list":
            return {"ok": True, "result": _cli_docs_list()}
        if rest[0].lower() == "show":
            if len(rest) < 2:
                return {"ok": False, "error": "Usage: docs show <key>", "docs": _cli_docs_list()}
            return _cli_docs_show(rest[1])
        return {"ok": False, "error": "Unknown docs subcommand. Try: docs list | docs show <key>"}

    return {"ok": False, "error": f"Unknown command: {cmd}. Try: help"}


@app.get("/api/cli/commands")
async def cli_commands():
    return {"ok": True, "commands": _cli_command_registry(), "timestamp": _cli_now_iso()}


@app.post("/api/cli/run")
async def cli_run(req: CliRunRequest = CliRunRequest()):
    raw = (req.command or "").strip()
    if not raw:
        raw = "help"
    # Sanitise raw command: strip newlines/carriage-returns to prevent log injection
    safe_raw = raw.replace("\n", " ").replace("\r", " ")
    try:
        parts = shlex.split(raw, posix=True)
    except Exception as e:
        logger.debug("CLI parse error: %s", _scrub_text(str(e)))
        return {"ok": False, "command": safe_raw, "error": "Invalid command syntax", "timestamp": _cli_now_iso()}

    result = await _cli_dispatch(parts)
    # Normalise to always include command + timestamp
    # Use safe_raw (newlines stripped) in response to prevent log injection via returned JSON
    if isinstance(result, dict):
        out: dict[str, Any] = dict(result)
        out.setdefault("ok", True)
        out.setdefault("command", safe_raw)
        out.setdefault("timestamp", _cli_now_iso())
    else:
        out = {"ok": True, "command": safe_raw, "result": result, "timestamp": _cli_now_iso()}

    _append_jsonl(
        IDE_CLI_LOG,
        _scrub_obj(
            {
                "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "kind": "cli",
                "command": raw.replace("\n", " ").replace("\r", " "),
                "result": out,
            }
        ),
    )
    return out


@app.post("/api/cli/job")
async def cli_job(req: CliRunRequest = CliRunRequest()):
    """Run a safe CLI command asynchronously and return a job_id."""
    raw = (req.command or "").strip() or "help"
    # Sanitise raw command: strip newlines/carriage-returns to prevent log injection
    safe_raw_early = raw.replace("\n", " ").replace("\r", " ")
    try:
        parts = shlex.split(raw, posix=True)
    except Exception as e:
        logger.debug("CLI job parse error: %s", _scrub_text(str(e)))
        return {"ok": False, "command": safe_raw_early, "error": "Invalid command syntax", "timestamp": _cli_now_iso()}

    job_id = uuid.uuid4().hex
    started = _cli_now_iso()
    # Sanitise raw command: strip newlines to prevent log injection
    safe_raw = raw.replace("\n", " ").replace("\r", " ")
    _cli_jobs[job_id] = {"ok": True, "job_id": job_id, "command": safe_raw, "status": "running", "started_at": started}

    async def _runner():
        try:
            out = await _cli_dispatch(parts)
            _append_jsonl(
                IDE_CLI_LOG,
                _scrub_obj(
                    {
                        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "kind": "cli_job",
                        "job_id": job_id,
                        "command": safe_raw,
                        "status": "completed",
                        "result": out,
                    }
                ),
            )
            _cli_jobs[job_id] = {
                "ok": True,
                "job_id": job_id,
                "command": safe_raw,
                "status": "completed",
                "started_at": started,
                "finished_at": _cli_now_iso(),
                "result": out,
            }
        except Exception:
            truncated_cmd = safe_raw[:40] + "..." if len(safe_raw) > 40 else safe_raw
            logger.exception("CLI job failed for command: %s", truncated_cmd)
            _append_jsonl(
                IDE_CLI_LOG,
                _scrub_obj(
                    {
                        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "kind": "cli_job",
                        "job_id": job_id,
                        "command": safe_raw,
                        "status": "failed",
                        "error": "CLI job failed",
                    }
                ),
            )
            _cli_jobs[job_id] = {
                "ok": False,
                "job_id": job_id,
                "command": raw,
                "status": "failed",
                "started_at": started,
                "finished_at": _cli_now_iso(),
                "error": "CLI job failed",
            }

    asyncio.create_task(_runner())
    return {"ok": True, "job_id": job_id, "command": raw, "status": "running", "started_at": started}


@app.get("/api/cli/job/{job_id}")
async def cli_job_status(job_id: str):
    """Fetch a job result created by /api/cli/job."""
    job = _cli_jobs.get(job_id)
    if not job:
        return {"ok": False, "error": f"Unknown job_id: {job_id}", "job_id": job_id, "timestamp": _cli_now_iso()}
    out = dict(job)
    out.setdefault("timestamp", _cli_now_iso())
    return out


@app.get("/api/ide/logs/tail")
async def ide_logs_tail(kind: str = Query("chat"), n: int = Query(50, ge=1, le=500)):
    kind = (kind or "").strip().lower()
    if kind not in {"chat", "cli"}:
        return {"ok": False, "error": "kind must be 'chat' or 'cli'", "timestamp": _cli_now_iso()}
    path = IDE_CHAT_LOG if kind == "chat" else IDE_CLI_LOG
    entries = _tail_jsonl(path, n=int(n))
    return {
        "ok": True,
        "kind": kind,
        "requested": int(n),
        "returned": len(entries),
        "path": str(path),
        "entries": entries,
        "timestamp": _cli_now_iso(),
    }


# In-memory job store (safe commands only). Not persisted.
_cli_jobs: dict[str, dict[str, Any]] = {}


# =========================================================================== #
#  Polly — AI Assistant Endpoints
# =========================================================================== #

from pydantic import BaseModel


class PollyChatPayload(BaseModel):
    message: str
    context: Optional[str] = "site"
    thinking: Optional[bool] = False


class PollyRespondPayload(BaseModel):
    text: str
    context: Optional[str] = "site"
    intent: Optional[str] = ""
    thinking: Optional[bool] = False


class PollySearchPayload(BaseModel):
    query: str


class PollyDelegatePayload(BaseModel):
    text: str


class PollyEmailPayload(BaseModel):
    to: str
    subject: str
    body: str


class PollySlackPayload(BaseModel):
    message: str
    channel: Optional[str] = None


class PollyCallPayload(BaseModel):
    phone: str
    name: Optional[str] = ""


# Strict E.164: leading "+", first digit 1-9, then 1-14 ASCII digits (15 total).
# No spaces, punctuation, trunk prefix 0, or Unicode lookalikes.
_E164_RE = re.compile(r"^\+[1-9][0-9]{1,14}$")
_DEFAULT_POLLY_CALL_IP_LIMIT = 3
_DEFAULT_POLLY_CALL_IP_WINDOW_SECONDS = 60.0
_DEFAULT_POLLY_CALL_GLOBAL_LIMIT = 10
_DEFAULT_POLLY_CALL_GLOBAL_WINDOW_SECONDS = 60.0
_polly_call_lock = threading.Lock()
_polly_call_ip_hits: dict[str, deque[float]] = defaultdict(deque)
_polly_call_global_hits: deque[float] = deque()


def _is_strict_e164(phone: str) -> bool:
    return isinstance(phone, str) and _E164_RE.fullmatch(phone) is not None


def _env_positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_positive_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


def _prune_hits(hits: deque[float], now: float, window: float) -> None:
    cutoff = now - window
    while hits and hits[0] <= cutoff:
        hits.popleft()


def _retry_after_seconds(oldest: float, now: float, window: float) -> int:
    return max(1, int(math.ceil(oldest + window - now)))


def reset_polly_call_rate_limits() -> None:
    """Clear in-memory Polly call counters. Tests use this between cases."""
    with _polly_call_lock:
        _polly_call_ip_hits.clear()
        _polly_call_global_hits.clear()


def _polly_call_client_host(request: Request) -> str:
    """Client address from the connection, not a caller-supplied forwarding header."""
    client = request.client
    host = client.host.strip() if client is not None and client.host else ""
    if not host or len(host) > 128 or any(char.isspace() for char in host):
        return "unknown"
    return host


def _enforce_polly_call_rate_limit(request: Request) -> None:
    """Cap billed calls per client IP and across the process. Raises 429 when over."""
    now = time.monotonic()
    ip_limit = _env_positive_int("SCBE_POLLY_CALL_IP_LIMIT", _DEFAULT_POLLY_CALL_IP_LIMIT)
    ip_window = _env_positive_float("SCBE_POLLY_CALL_IP_WINDOW_SECONDS", _DEFAULT_POLLY_CALL_IP_WINDOW_SECONDS)
    global_limit = _env_positive_int("SCBE_POLLY_CALL_GLOBAL_LIMIT", _DEFAULT_POLLY_CALL_GLOBAL_LIMIT)
    global_window = _env_positive_float(
        "SCBE_POLLY_CALL_GLOBAL_WINDOW_SECONDS",
        _DEFAULT_POLLY_CALL_GLOBAL_WINDOW_SECONDS,
    )
    host = _polly_call_client_host(request)
    with _polly_call_lock:
        if len(_polly_call_ip_hits) > 1024:
            stale = []
            for key, hits in _polly_call_ip_hits.items():
                _prune_hits(hits, now, ip_window)
                if not hits:
                    stale.append(key)
            for key in stale:
                del _polly_call_ip_hits[key]
        ip_hits = _polly_call_ip_hits[host]
        _prune_hits(ip_hits, now, ip_window)
        _prune_hits(_polly_call_global_hits, now, global_window)
        ip_blocked = len(ip_hits) >= ip_limit
        global_blocked = len(_polly_call_global_hits) >= global_limit
        if ip_blocked or global_blocked:
            retry_after = 1
            if ip_blocked and ip_hits:
                retry_after = max(retry_after, _retry_after_seconds(ip_hits[0], now, ip_window))
            if global_blocked and _polly_call_global_hits:
                retry_after = max(retry_after, _retry_after_seconds(_polly_call_global_hits[0], now, global_window))
            if not ip_hits:
                _polly_call_ip_hits.pop(host, None)
            raise HTTPException(
                status_code=429,
                detail="rate limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        ip_hits.append(now)
        _polly_call_global_hits.append(now)


def _twilio_voice_client(account_sid: str, auth_token: str) -> Any:
    """Build a Twilio REST client. Tests replace this and never dial a real number."""
    from twilio.rest import Client

    return Client(account_sid, auth_token)


@app.post("/v1/polly/call")
async def polly_call(payload: PollyCallPayload, request: Request):
    """Place a Twilio call to a strict E.164 destination. Admin-token guarded."""
    if not _is_strict_e164(payload.phone):
        raise HTTPException(status_code=400, detail="destination phone must be strict E.164")
    _enforce_polly_call_rate_limit(request)

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    twilio_number = os.environ.get("TWILIO_PHONE_NUMBER", "")
    business_number = os.environ.get("BUSINESS_PHONE_NUMBER", "")

    if not all([account_sid, auth_token, twilio_number, business_number]):
        logger.warning("Twilio not configured — missing credentials")
        return {"ok": False, "error": "Phone service not yet configured. Email issac@aethermoorgames.com instead."}

    try:
        client = _twilio_voice_client(account_sid, auth_token)
        twiml = f"<Response><Dial>{business_number}</Dial></Response>"
        call = client.calls.create(to=payload.phone, from_=twilio_number, twiml=twiml)
        logger.info("Twilio call initiated")
        return {"ok": True, "data": {"call_sid": call.sid, "status": call.status}}
    except Exception as exc:
        logger.warning("Twilio call error: %s", type(exc).__name__)
        return {"ok": False, "error": "Could not place call. Please try again or email us."}


@app.post("/v1/polly/chat")
async def polly_chat(payload: PollyChatPayload):
    """Main chat endpoint for Polly sidebar. Supports thinking mode."""
    try:
        from scripts.system.polly_service import chat

        result = await chat(payload.message, payload.context, thinking=payload.thinking)
        return {"ok": True, "data": result}
    except Exception as e:
        logger.warning("Polly chat error: %s", e)
        return {"ok": False, "error": "Chat service temporarily unavailable."}


@app.post("/v1/polly/respond")
async def polly_respond(payload: PollyRespondPayload):
    """Alternative response endpoint for Polly."""
    try:
        from scripts.system.polly_service import respond

        result = await respond(payload.text, payload.context, payload.intent, thinking=payload.thinking)
        return {"ok": True, "data": result}
    except Exception as e:
        logger.warning("Polly respond error: %s", e)
        return {"ok": False, "error": "Response service temporarily unavailable."}


@app.get("/v1/polly/context")
async def polly_context():
    """Return backend capabilities and service status."""
    try:
        from scripts.system.polly_service import get_context

        result = await get_context()
        return {"ok": True, "data": result}
    except Exception as e:
        logger.warning("Polly context error: %s", type(e).__name__)
        return {"ok": False, "error": "Context service temporarily unavailable."}


@app.post("/v1/polly/search")
async def polly_search(payload: PollySearchPayload):
    """Real web search via Tavily + intent fallback."""
    try:
        from scripts.system.polly_service import search

        result = await search(payload.query)
        return _public_search_result(result)
    except Exception as e:
        logger.warning("Polly search error: %s", type(e).__name__)
        return {"ok": False, "error": "Search service temporarily unavailable."}


@app.post("/v1/polly/delegate")
async def polly_delegate(payload: PollyDelegatePayload):
    """Delegation endpoint — routes to appropriate handler."""
    try:
        from scripts.system.polly_service import delegate

        result = await delegate(payload.text)
        return {"ok": True, "data": result}
    except Exception as e:
        logger.warning("Polly delegate error: %s", type(e).__name__)
        return {"ok": False, "error": "Delegation service temporarily unavailable."}


@app.post("/v1/polly/email")
async def polly_email(payload: PollyEmailPayload):
    """Send email from Polly chat via Proton SMTP."""
    try:
        from scripts.system.polly_service import send_email_from_chat

        result = await send_email_from_chat(payload.to, payload.subject, payload.body)
        return _public_email_result(result)
    except Exception as e:
        logger.warning("Polly email error: %s", type(e).__name__)
        return {"ok": False, "error": "Email service temporarily unavailable."}


@app.post("/v1/polly/slack")
async def polly_slack(payload: PollySlackPayload):
    """Send Slack notification from Polly chat."""
    try:
        from scripts.system.polly_service import notify_slack

        result = await notify_slack(payload.message, payload.channel)
        return {"ok": bool(result.get("ok", False))}
    except Exception as e:
        logger.warning("Polly slack error: %s", type(e).__name__)
        return {"ok": False, "error": "Slack service temporarily unavailable."}


# =========================================================================== #
#  Entry point
# =========================================================================== #

if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("AETHERBROWSER_PORT", "8100"))
    print(f"AetherBrowser API starting on http://localhost:{port}")
    print(f"  Root: {ROOT}")
    print(f"  Trusted sites: {TRUSTED_SITES_PATH}")
    print(f"  Env file: {ENV_FILE}")
    uvicorn.run(app, host="0.0.0.0", port=port)
