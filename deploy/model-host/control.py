#!/usr/bin/env python3
"""Deploy one pinned SCBE model to one existing free private HF Space.

The control plane cannot create a Space, change hardware, attach storage, or
select another model. Apply operations upload an exact source bundle only after
the remote is proven private, Docker-based, and on free ``cpu-basic`` hardware.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, MutableMapping, Protocol, Sequence

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
DEFAULT_CONFIG = HERE / "deployment.json"
DEFAULT_STATE_DIR = HERE / ".state"

CONFIG_SCHEMA = "scbe_private_cpu_space_v1"
PLAN_SCHEMA = "scbe_private_cpu_space_plan_v1"
DEPLOY_RECEIPT_SCHEMA = "scbe_private_cpu_space_deploy_receipt_v1"
ROLLBACK_RECEIPT_SCHEMA = "scbe_private_cpu_space_rollback_receipt_v1"
ACTIVE_SCHEMA = "scbe_private_cpu_space_active_v1"

HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
HF_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


class ModelHostError(RuntimeError):
    """A fail-closed local, provider, endpoint, or receipt error."""


class SpaceProvider(Protocol):
    def inspect(self, repo_id: str, token: str) -> dict[str, Any]: ...

    def upload(
        self,
        repo_id: str,
        bundle_dir: Path,
        token: str,
        parent_commit: str,
        commit_message: str,
    ) -> str: ...

    def read_file(
        self, repo_id: str, revision: str, filename: str, token: str
    ) -> bytes: ...


class HuggingFaceSpaceProvider:
    """Minimal provider adapter. It intentionally exposes no create/resize API."""

    @staticmethod
    def _enum_value(value: Any) -> Any:
        return getattr(value, "value", value)

    def inspect(self, repo_id: str, token: str) -> dict[str, Any]:
        try:
            from huggingface_hub import HfApi

            api = HfApi()
            info = api.repo_info(repo_id, repo_type="space", token=token)
            runtime = api.get_space_runtime(repo_id, token=token)
        except Exception as exc:
            raise ModelHostError(
                f"unable to inspect existing Space: {type(exc).__name__}"
            ) from exc
        return {
            "repo_id": info.id,
            "commit": info.sha,
            "private": info.private,
            "sdk": info.sdk,
            "disabled": info.disabled,
            "hardware": self._enum_value(runtime.hardware),
            "requested_hardware": self._enum_value(runtime.requested_hardware),
            "storage": self._enum_value(runtime.storage),
            "stage": self._enum_value(runtime.stage),
        }

    def upload(
        self,
        repo_id: str,
        bundle_dir: Path,
        token: str,
        parent_commit: str,
        commit_message: str,
    ) -> str:
        try:
            from huggingface_hub import HfApi

            result = HfApi().upload_folder(
                repo_id=repo_id,
                repo_type="space",
                folder_path=bundle_dir,
                token=token,
                parent_commit=parent_commit,
                commit_message=commit_message,
                delete_patterns="*",
            )
        except Exception as exc:
            raise ModelHostError(f"Space upload failed: {type(exc).__name__}") from exc
        _require(
            bool(HEX40.fullmatch(result.oid or "")),
            "provider returned an invalid commit SHA",
        )
        return result.oid

    def read_file(
        self, repo_id: str, revision: str, filename: str, token: str
    ) -> bytes:
        try:
            from huggingface_hub import hf_hub_download

            path = hf_hub_download(
                repo_id=repo_id,
                repo_type="space",
                revision=revision,
                filename=filename,
                token=token,
                force_download=True,
            )
            return Path(path).read_bytes()
        except Exception as exc:
            raise ModelHostError(
                f"unable to read deployed marker: {type(exc).__name__}"
            ) from exc


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ModelHostError(message)


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def record_hash(record: Mapping[str, Any], field: str) -> str:
    body = dict(record)
    body.pop(field, None)
    return sha256_bytes(canonical_json(body))


def utc_now() -> str:
    from datetime import datetime, timezone

    return (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ModelHostError(f"file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ModelHostError(f"invalid JSON in {path}: {exc.msg}") from exc


def _object(value: Any, location: str) -> MutableMapping[str, Any]:
    _require(isinstance(value, dict), f"{location} must be an object")
    return value


def _string(value: Any, location: str) -> str:
    _require(
        isinstance(value, str) and bool(value), f"{location} must be a non-empty string"
    )
    return value


def _safe_relative_path(value: str, location: str) -> Path:
    path = Path(value)
    _require(
        not path.is_absolute() and ".." not in path.parts,
        f"{location} must be a safe relative path",
    )
    return path


def _validate_model_pin(pin: Mapping[str, Any], location: str) -> None:
    _string(pin.get("model_id"), f"{location}.model_id")
    _require(
        bool(HF_REPO.fullmatch(_string(pin.get("repo_id"), f"{location}.repo_id"))),
        f"{location}.repo_id is invalid",
    )
    _require(
        bool(HEX40.fullmatch(_string(pin.get("revision"), f"{location}.revision"))),
        f"{location}.revision must be an immutable commit SHA",
    )
    filename = _string(pin.get("filename"), f"{location}.filename")
    _require(
        Path(filename).name == filename, f"{location}.filename must not contain a path"
    )
    _require(
        isinstance(pin.get("size_bytes"), int) and pin["size_bytes"] > 0,
        f"{location}.size_bytes is invalid",
    )
    _require(
        bool(HEX64.fullmatch(_string(pin.get("sha256"), f"{location}.sha256"))),
        f"{location}.sha256 is invalid",
    )


def _bundle_manifest(
    source_dir: Path, required_files: Sequence[str]
) -> tuple[list[dict[str, Any]], str]:
    manifest: list[dict[str, Any]] = []
    source_root = source_dir.resolve()
    for name in sorted(required_files):
        relative = _safe_relative_path(name, "required_files entry")
        path = source_dir / relative
        _require(
            path.is_file() and not path.is_symlink(),
            f"required source file is missing or unsafe: {name}",
        )
        _require(
            path.resolve().is_relative_to(source_root),
            f"required source file escapes source_dir: {name}",
        )
        raw = path.read_bytes()
        manifest.append(
            {
                "path": relative.as_posix(),
                "size_bytes": len(raw),
                "sha256": sha256_bytes(raw),
            }
        )
    return manifest, sha256_bytes(canonical_json(manifest))


def validate_config(
    config_path: Path = DEFAULT_CONFIG,
) -> tuple[dict[str, Any], str, Path, list[dict[str, Any]], str]:
    try:
        raw = config_path.read_bytes()
    except FileNotFoundError as exc:
        raise ModelHostError(f"deployment config not found: {config_path}") from exc
    try:
        config = _object(json.loads(raw), "deployment config")
    except json.JSONDecodeError as exc:
        raise ModelHostError(f"invalid deployment config JSON: {exc.msg}") from exc
    _require(
        config.get("schema_version") == CONFIG_SCHEMA,
        f"deployment schema must be {CONFIG_SCHEMA}",
    )
    _require(
        config.get("provider_action_boundary") == "upload_to_existing_space_only",
        "provider action boundary must forbid resource creation",
    )

    source_relative = _safe_relative_path(
        _string(config.get("source_dir"), "source_dir"), "source_dir"
    )
    _require(
        source_relative.as_posix() == "services/scbe-model-host",
        "source_dir must be services/scbe-model-host",
    )
    source_dir = REPO_ROOT / source_relative
    files = config.get("required_files")
    _require(
        isinstance(files, list)
        and files
        and all(isinstance(item, str) for item in files),
        "required_files must be a non-empty string list",
    )
    _require(
        len(files) == len(set(files)), "required_files must not contain duplicates"
    )
    expected_files = {
        "app.py",
        "Dockerfile",
        "MODEL_PROVENANCE.json",
        "NOTICE.md",
        "README.md",
        "requirements.txt",
    }
    _require(
        set(files) == expected_files,
        "required_files must contain only the minimal runtime and provenance bundle",
    )

    provenance = _object(
        _load_json(source_dir / "MODEL_PROVENANCE.json"), "MODEL_PROVENANCE.json"
    )
    _require(
        provenance.get("schema_version") == 1, "MODEL_PROVENANCE.json schema must be 1"
    )
    deployed = _object(provenance.get("deployed_artifact"), "deployed_artifact")
    _validate_model_pin(deployed, "deployed_artifact")
    base = _object(provenance.get("base_model"), "base_model")
    _require(
        bool(HF_REPO.fullmatch(_string(base.get("repo_id"), "base_model.repo_id"))),
        "base_model.repo_id is invalid",
    )
    _require(
        bool(
            HEX40.fullmatch(
                _string(base.get("revision_in_effect"), "base_model.revision_in_effect")
            )
        ),
        "base_model.revision_in_effect must be immutable",
    )
    _require(
        base.get("license") == "Apache-2.0", "base model license must remain Apache-2.0"
    )
    app_source = (source_dir / "app.py").read_text(encoding="utf-8")
    app_constants = {
        match.group("name"): match.group("value")
        for match in re.finditer(
            r'^(?P<name>MODEL_ID|MODEL_REPO_ID|MODEL_REVISION|MODEL_FILE|MODEL_SHA256) = "(?P<value>[^"]+)"$',
            app_source,
            flags=re.MULTILINE,
        )
    }
    expected_constants = {
        "MODEL_ID": deployed["model_id"],
        "MODEL_REPO_ID": deployed["repo_id"],
        "MODEL_REVISION": deployed["revision"],
        "MODEL_FILE": deployed["filename"],
        "MODEL_SHA256": deployed["sha256"],
    }
    _require(
        app_constants == expected_constants,
        "app.py model constants differ from MODEL_PROVENANCE.json",
    )

    space = _object(config.get("space"), "space")
    for env_field in ("platform_token_env", "gateway_token_env"):
        _require(
            bool(
                ENV_NAME.fullmatch(_string(space.get(env_field), f"space.{env_field}"))
            ),
            f"space.{env_field} is invalid",
        )
    _require(
        space.get("repo_id") == "issdandavis/scbe-private-model-host",
        "Space repository must be the approved private model host",
    )
    _require(
        space.get("url") == "https://issdandavis-scbe-private-model-host.hf.space",
        "Space URL must be the approved private model host origin",
    )
    _require(space.get("visibility") == "private", "Space must be private")
    _require(space.get("sdk") == "docker", "Space SDK must be docker")
    _require(
        space.get("hardware") == "cpu-basic", "Space hardware must be free cpu-basic"
    )
    _require(space.get("persistent_storage") is None, "persistent storage is forbidden")
    _require(space.get("app_port") == 7860, "Space app port must be 7860")
    _require(space.get("external_port") == 443, "Space external port must be 443")
    _require(
        space.get("health_path") == "/healthz", "Space health path must be /healthz"
    )
    _require(
        space.get("models_path") == "/v1/models", "Space models path must be /v1/models"
    )
    limits = _object(config.get("cost_limits_usd"), "cost_limits_usd")
    _require(
        limits == {"max_hourly": "0.00", "max_monthly": "0.00"},
        "cost ceilings must both be exactly 0.00 USD",
    )
    variables = _object(config.get("variables"), "variables")
    _require(
        variables
        == {
            "SCBE_CONTEXT_SIZE": "4096",
            "SCBE_THREADS": "2",
            "SCBE_REQUEST_TIMEOUT_SECONDS": "180",
        },
        "non-secret runtime variables differ from the approved CPU profile",
    )

    dockerfile = (source_dir / "Dockerfile").read_text(encoding="utf-8")
    readme = (source_dir / "README.md").read_text(encoding="utf-8")
    _require(
        "EXPOSE 7860" in dockerfile and '"--port", "7860"' in dockerfile,
        "Dockerfile must expose and run port 7860",
    )
    for marker in ("sdk: docker", "app_port: 7860", "suggested_hardware: cpu-basic"):
        _require(
            marker in readme, f"Space README is missing required metadata: {marker}"
        )

    manifest, bundle_sha = _bundle_manifest(source_dir, files)
    resolved_config = dict(config)
    resolved_config["model_pin"] = dict(deployed)
    return resolved_config, sha256_bytes(raw), source_dir, manifest, bundle_sha


def _space_repo_and_url(
    config: Mapping[str, Any], _environ: Mapping[str, str]
) -> tuple[str, str]:
    space = config["space"]
    repo_id = space["repo_id"]
    url = space["url"]
    _require(
        bool(HF_REPO.fullmatch(repo_id)),
        "Space repository must be an owner/space repository ID",
    )
    parsed = urllib.parse.urlsplit(url)
    _require(
        parsed.scheme == "https" and bool(parsed.hostname),
        "Space URL must be an HTTPS Space origin",
    )
    _require(
        parsed.username is None and parsed.password is None,
        "Space URL must not embed credentials",
    )
    _require(
        parsed.path in {"", "/"} and not parsed.query and not parsed.fragment,
        "Space URL must be an origin without path, query, or fragment",
    )
    _require((parsed.port or 443) == 443, "Space URL must use external port 443")
    _require(
        parsed.hostname.endswith(".hf.space"), "Space URL must use the hf.space domain"
    )
    expected_host = repo_id.lower().replace("/", "-").replace("_", "-") + ".hf.space"
    _require(
        parsed.hostname.lower() == expected_host,
        "Space URL hostname does not match the repository ID",
    )
    return repo_id, url.rstrip("/")


def create_plan(
    config_path: Path, *, environ: Mapping[str, str], created_at: str | None = None
) -> dict[str, Any]:
    config, config_sha, _source, manifest, bundle_sha = validate_config(config_path)
    repo_id, url = _space_repo_and_url(config, environ)
    source_files = {entry["path"]: entry["sha256"] for entry in manifest}
    plan: dict[str, Any] = {
        "schema_version": PLAN_SCHEMA,
        "created_at": created_at or utc_now(),
        "deployment_config_sha256": config_sha,
        "bundle_sha256": bundle_sha,
        "bundle_manifest": manifest,
        "source_manifest_sha256": sha256_bytes(canonical_json(source_files)),
        "source_files": source_files,
        "model": config["model_pin"],
        "space": {
            "repo_id": repo_id,
            "url": url,
            "visibility": "private",
            "sdk": "docker",
            "hardware": "cpu-basic",
            "persistent_storage": None,
            "app_port": 7860,
            "external_port": 443,
        },
        "cost_limits_usd": {"max_hourly": "0.00", "max_monthly": "0.00"},
        "variables": config["variables"],
        "provider_action_boundary": "upload_to_existing_space_only",
    }
    plan["plan_sha256"] = record_hash(plan, "plan_sha256")
    return plan


def _verify_plan(
    plan_path: Path, config_path: Path, approved_sha256: str, environ: Mapping[str, str]
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    plan = _object(_load_json(plan_path), "plan")
    _require(
        plan.get("schema_version") == PLAN_SCHEMA, f"plan schema must be {PLAN_SCHEMA}"
    )
    actual = record_hash(plan, "plan_sha256")
    _require(plan.get("plan_sha256") == actual, "plan content hash is invalid")
    _require(
        bool(HEX64.fullmatch(approved_sha256)) and approved_sha256 == actual,
        "approved plan SHA does not match plan",
    )
    config, config_sha, source, manifest, bundle_sha = validate_config(config_path)
    repo_id, url = _space_repo_and_url(config, environ)
    _require(
        plan.get("deployment_config_sha256") == config_sha,
        "deployment config changed after planning",
    )
    _require(
        plan.get("bundle_sha256") == bundle_sha
        and plan.get("bundle_manifest") == manifest,
        "source bundle changed after planning",
    )
    source_files = {entry["path"]: entry["sha256"] for entry in manifest}
    _require(
        plan.get("source_files") == source_files
        and plan.get("source_manifest_sha256")
        == sha256_bytes(canonical_json(source_files)),
        "source file manifest changed after planning",
    )
    _require(
        plan.get("model") == config["model_pin"],
        "planned model differs from the single allowed model",
    )
    _require(
        plan.get("space", {}).get("repo_id") == repo_id
        and plan.get("space", {}).get("url") == url,
        "Space target changed after planning",
    )
    _require(
        plan.get("cost_limits_usd") == {"max_hourly": "0.00", "max_monthly": "0.00"},
        "plan cost ceilings are not zero",
    )
    _require(
        plan.get("variables") == config["variables"],
        "planned runtime variables differ from the approved CPU profile",
    )
    _require(
        plan.get("provider_action_boundary") == "upload_to_existing_space_only",
        "plan attempts an unsupported provider action",
    )
    return dict(plan), config, source


def deployment_marker(evidence: Mapping[str, Any]) -> tuple[dict[str, Any], bytes, str]:
    """Build the deterministic seventh remote file used by every upload."""

    model = _object(evidence.get("model"), "marker model evidence")
    space = _object(evidence.get("space"), "marker Space evidence")
    source_files = _object(evidence.get("source_files"), "marker source files")
    marker: dict[str, Any] = {
        "schema_version": 1,
        "target": space.get("repo_id"),
        "source_manifest_sha256": evidence.get("source_manifest_sha256"),
        "source_bundle_sha256": evidence.get("bundle_sha256"),
        "source_files": dict(source_files),
        "model": {
            field: model.get(field)
            for field in ("repo_id", "revision", "filename", "sha256", "size_bytes")
        },
        "visibility": "private",
        "sdk": "docker",
        "hardware": "cpu-basic",
        "variables": evidence.get("variables"),
    }
    _require(
        bool(HEX64.fullmatch(marker["source_manifest_sha256"] or "")),
        "marker source manifest hash is invalid",
    )
    _require(
        bool(HEX64.fullmatch(marker["source_bundle_sha256"] or "")),
        "marker source bundle hash is invalid",
    )
    raw = (
        json.dumps(marker, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    ).encode("utf-8")
    return marker, raw, sha256_bytes(raw)


def _verify_free_private_space(state: Mapping[str, Any], repo_id: str) -> None:
    _require(state.get("repo_id") == repo_id, "provider returned a different Space")
    _require(state.get("private") is True, "Space is not private")
    _require(state.get("sdk") == "docker", "Space SDK is not docker")
    _require(state.get("disabled") in {False, None}, "Space is disabled")
    _require(
        state.get("hardware") == "cpu-basic", "Space is not on free cpu-basic hardware"
    )
    _require(
        state.get("requested_hardware") in {None, "cpu-basic"},
        "Space has a non-free hardware request",
    )
    _require(state.get("storage") is None, "Space has persistent storage attached")
    _require(
        bool(HEX40.fullmatch(state.get("commit") or "")),
        "Space current commit is invalid",
    )


def _http_json(url: str, headers: Mapping[str, str], timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(1024 * 1024 + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelHostError(f"endpoint request failed: {type(exc).__name__}") from exc
    _require(len(raw) <= 1024 * 1024, "endpoint response exceeds 1 MiB")
    try:
        return _object(json.loads(raw), "endpoint response")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelHostError("endpoint response is not valid JSON") from exc


def probe_endpoint(
    url: str,
    config: Mapping[str, Any],
    hf_token: str,
    gateway_token: str,
    ready_timeout: float,
) -> str:
    _require(
        1 <= ready_timeout <= 1800, "ready timeout must be between 1 and 1800 seconds"
    )
    deadline = time.monotonic() + ready_timeout
    last_error = "not ready"
    while time.monotonic() < deadline:
        try:
            common = {
                "X-HF-Authorization": f"Bearer {hf_token}",
                "Accept": "application/json",
            }
            health = _http_json(
                url + config["space"]["health_path"], common, min(30, ready_timeout)
            )
            pin = config["model_pin"]
            _require(health.get("ok") is True, "health endpoint did not report ready")
            _require(
                health.get("model") == pin["model_id"]
                and health.get("revision") == pin["revision"],
                "health model identity does not match the deployment pin",
            )
            models = _http_json(
                url + config["space"]["models_path"],
                {**common, "X-SCBE-Key": gateway_token},
                min(30, ready_timeout),
            )
            entries = models.get("data")
            _require(
                isinstance(entries, list) and len(entries) == 1,
                "models endpoint must expose exactly one model",
            )
            entry = _object(entries[0], "models entry")
            _require(
                entry.get("id") == pin["model_id"],
                "models endpoint returned the wrong model",
            )
            _require(
                entry.get("revision") == pin["revision"],
                "models endpoint returned the wrong revision",
            )
            _require(
                entry.get("sha256") == pin["sha256"],
                "models endpoint returned the wrong artifact hash",
            )
            _require(entry.get("ready") is True, "models endpoint did not report ready")
            return sha256_bytes(canonical_json({"health": health, "models": models}))
        except ModelHostError as exc:
            last_error = str(exc)
            time.sleep(min(5, max(0, deadline - time.monotonic())))
    raise ModelHostError(f"Space did not become ready: {last_error}")


def _copy_bundle(
    source: Path,
    required_files: Sequence[str],
    destination: Path,
    expected_sha256: str,
) -> None:
    if destination.exists():
        manifest, digest = _bundle_manifest(destination, required_files)
        _require(len(manifest) == len(required_files), "stored bundle is incomplete")
        _require(digest == expected_sha256, "stored bundle content hash is invalid")
        return
    destination.mkdir(parents=True)
    for name in required_files:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    _manifest, digest = _bundle_manifest(destination, required_files)
    _require(digest == expected_sha256, "copied bundle content hash differs from plan")


def _stage_remote_bundle(
    stored_bundle: Path,
    required_files: Sequence[str],
    destination: Path,
    marker_raw: bytes,
) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    _require(not any(destination.iterdir()), "remote staging directory must be empty")
    for name in required_files:
        shutil.copy2(stored_bundle / name, destination / name)
    (destination / "DEPLOYMENT.json").write_bytes(marker_raw)
    actual = {path.name for path in destination.iterdir() if path.is_file()}
    _require(
        actual == {*required_files, "DEPLOYMENT.json"},
        "remote bundle must contain six source files and DEPLOYMENT.json",
    )


def _write_exclusive(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except FileExistsError as exc:
        raise ModelHostError(f"refusing to overwrite existing file: {path}") from exc


def _write_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        ) as handle:
            temporary = handle.name
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def write_plan(path: Path, plan: Mapping[str, Any]) -> None:
    _write_exclusive(path, plan)


def _receipt(state_dir: Path, name: str) -> dict[str, Any]:
    _require(
        Path(name).name == name
        and name.startswith("deploy-")
        and name.endswith(".json"),
        "receipt name is invalid",
    )
    value = _object(_load_json(state_dir / "receipts" / name), "deploy receipt")
    _require(
        value.get("schema_version") == DEPLOY_RECEIPT_SCHEMA,
        "target is not a deploy receipt",
    )
    _require(
        value.get("receipt_sha256") == record_hash(value, "receipt_sha256"),
        "deploy receipt content hash is invalid",
    )
    return dict(value)


def _read_verified_remote_files(
    provider: SpaceProvider,
    *,
    repo_id: str,
    revision: str,
    token: str,
    required_files: Sequence[str],
    source_files: Mapping[str, str],
    expected_marker: bytes,
) -> tuple[dict[str, bytes], str]:
    remote: dict[str, bytes] = {}
    for name in [*required_files, "DEPLOYMENT.json"]:
        remote[name] = provider.read_file(repo_id, revision, name, token)
    _require(
        remote["DEPLOYMENT.json"] == expected_marker,
        "remote DEPLOYMENT.json does not match the deterministic marker",
    )
    for name in required_files:
        _require(
            sha256_bytes(remote[name]) == source_files.get(name),
            f"remote source file hash does not match marker: {name}",
        )
    evidence = {name: sha256_bytes(raw) for name, raw in sorted(remote.items())}
    return remote, sha256_bytes(canonical_json(evidence))


def _archive_remote_files(
    state_dir: Path, remote_commit: str, remote_files: Mapping[str, bytes]
) -> Path:
    archive_root = state_dir / "archives"
    archive = archive_root / remote_commit
    expected_names = set(remote_files)
    if archive.exists():
        _require(
            archive.is_dir() and not archive.is_symlink(),
            "remote archive path is unsafe",
        )
        actual_names = {path.name for path in archive.iterdir() if path.is_file()}
        _require(
            actual_names == expected_names, "stored remote archive file set is invalid"
        )
        for name, raw in remote_files.items():
            _require(
                (archive / name).read_bytes() == raw,
                f"stored remote archive differs: {name}",
            )
        return archive

    archive_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{remote_commit}.", dir=archive_root))
    try:
        for name, raw in remote_files.items():
            path = staging / name
            _require(Path(name).name == name, "remote archive filename is unsafe")
            path.write_bytes(raw)
        os.replace(staging, archive)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return archive


def adopt_current(
    config_path: Path,
    state_dir: Path,
    *,
    environ: Mapping[str, str],
    apply: bool,
    provider: SpaceProvider | None = None,
    endpoint_probe: Callable[
        [str, Mapping[str, Any], str, str, float], str
    ] = probe_endpoint,
    ready_timeout: float = 900,
    verified_at: str | None = None,
) -> dict[str, Any]:
    """Adopt the verified current Space HEAD without mutating the provider."""

    config, config_sha, _source, manifest, bundle_sha = validate_config(config_path)
    repo_id, url = _space_repo_and_url(config, environ)
    source_files = {entry["path"]: entry["sha256"] for entry in manifest}
    evidence: dict[str, Any] = {
        "bundle_sha256": bundle_sha,
        "bundle_manifest": manifest,
        "source_manifest_sha256": sha256_bytes(canonical_json(source_files)),
        "source_files": source_files,
        "model": config["model_pin"],
        "space": {
            "repo_id": repo_id,
            "url": url,
            "visibility": "private",
            "sdk": "docker",
            "hardware": "cpu-basic",
            "persistent_storage": None,
            "app_port": 7860,
            "external_port": 443,
        },
        "variables": config["variables"],
    }
    _marker, marker_raw, marker_sha = deployment_marker(evidence)
    space = config["space"]
    hf_token = environ.get(space["platform_token_env"], "").strip()
    gateway_token = environ.get(space["gateway_token_env"], "")
    _require(bool(hf_token), f"{space['platform_token_env']} is required")
    _require(
        len(gateway_token) >= 32,
        f"{space['gateway_token_env']} must contain at least 32 characters",
    )
    provider = provider or HuggingFaceSpaceProvider()
    before = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(before, repo_id)
    remote_commit = before["commit"]
    remote_files, remote_files_sha = _read_verified_remote_files(
        provider,
        repo_id=repo_id,
        revision=remote_commit,
        token=hf_token,
        required_files=config["required_files"],
        source_files=source_files,
        expected_marker=marker_raw,
    )
    endpoint_sha = endpoint_probe(url, config, hf_token, gateway_token, ready_timeout)
    after = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(after, repo_id)
    _require(
        after["commit"] == remote_commit,
        "Space HEAD changed during adoption verification",
    )

    adoption_plan = {
        "schema_version": "scbe_private_cpu_space_adoption_v1",
        "deployment_config_sha256": config_sha,
        "bundle_sha256": bundle_sha,
        "source_manifest_sha256": evidence["source_manifest_sha256"],
        "deployment_marker_sha256": marker_sha,
        "remote_files_sha256": remote_files_sha,
        "remote_commit": remote_commit,
        "model": config["model_pin"],
        "space": evidence["space"],
        "variables": config["variables"],
        "provider_action": "read_only_adopt_current",
    }
    adoption_plan_sha = sha256_bytes(canonical_json(adoption_plan))
    deployment_id = sha256_bytes(
        canonical_json(
            {
                "action": "adopt",
                "remote_commit": remote_commit,
                "deployment_marker_sha256": marker_sha,
            }
        )
    )[:24]
    receipt_name = f"deploy-adopt-{deployment_id}.json"
    if not apply:
        return {
            "ok": True,
            "applied": False,
            "remote_commit": remote_commit,
            "adoption_plan_sha256": adoption_plan_sha,
            "deployment_marker_sha256": marker_sha,
            "provider_mutated": False,
        }

    archive = _archive_remote_files(state_dir, remote_commit, remote_files)
    bundle_dir = state_dir / "bundles" / bundle_sha
    _copy_bundle(archive, config["required_files"], bundle_dir, bundle_sha)
    active_path = state_dir / "active.json"
    receipt_path = state_dir / "receipts" / receipt_name
    if active_path.exists():
        active = _object(_load_json(active_path), "active state")
        _require(
            active.get("schema_version") == ACTIVE_SCHEMA,
            "active state schema is invalid",
        )
        _require(
            active.get("remote_commit") == remote_commit
            and active.get("source_deploy_receipt") == receipt_name,
            "existing active state differs from verified Space HEAD",
        )
        existing = _receipt(state_dir, receipt_name)
        _require(
            active.get("source_deploy_receipt_sha256") == existing["receipt_sha256"],
            "active state does not match adoption receipt",
        )
        _require(
            existing.get("adoption_plan_sha256") == adoption_plan_sha
            and existing.get("remote_files_sha256") == remote_files_sha,
            "existing adoption receipt differs from current evidence",
        )
        return {
            "ok": True,
            "applied": True,
            "idempotent": True,
            "deployment_receipt": receipt_name,
            "deployment_receipt_sha256": existing["receipt_sha256"],
            "remote_commit": remote_commit,
            "provider_mutated": False,
        }

    reused_receipt = receipt_path.exists()
    if reused_receipt:
        receipt = _receipt(state_dir, receipt_name)
        _require(
            receipt.get("adoption_plan_sha256") == adoption_plan_sha
            and receipt.get("remote_files_sha256") == remote_files_sha,
            "existing adoption receipt differs from current evidence",
        )
    else:
        timestamp = verified_at or utc_now()
        receipt = {
            "schema_version": DEPLOY_RECEIPT_SCHEMA,
            "deployment_id": deployment_id,
            "verified_at": timestamp,
            "plan_sha256": adoption_plan_sha,
            "adoption_plan_sha256": adoption_plan_sha,
            "bundle_sha256": bundle_sha,
            "bundle_manifest": manifest,
            "source_manifest_sha256": evidence["source_manifest_sha256"],
            "source_files": source_files,
            "model": config["model_pin"],
            "space": evidence["space"],
            "variables": config["variables"],
            "deployment_marker_sha256": marker_sha,
            "remote_files_sha256": remote_files_sha,
            "archive": archive.relative_to(state_dir).as_posix(),
            "remote_commit": remote_commit,
            "endpoint_evidence_sha256": endpoint_sha,
            "provider_action": "read_only_adopt_current",
            "cost_limits_usd": {"max_hourly": "0.00", "max_monthly": "0.00"},
            "provider_resource_created": False,
            "paid_resource_created": False,
        }
        receipt["receipt_sha256"] = record_hash(receipt, "receipt_sha256")
        _write_exclusive(receipt_path, receipt)
    active = {
        "schema_version": ACTIVE_SCHEMA,
        "updated_at": receipt["verified_at"],
        "transition": "adopt",
        "source_deploy_receipt": receipt_name,
        "source_deploy_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": remote_commit,
    }
    _write_atomic(active_path, active)
    return {
        "ok": True,
        "applied": True,
        "idempotent": reused_receipt,
        "deployment_receipt": receipt_name,
        "deployment_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": remote_commit,
        "provider_mutated": False,
    }


def deploy(
    plan_path: Path,
    config_path: Path,
    state_dir: Path,
    *,
    approved_sha256: str,
    environ: Mapping[str, str],
    apply: bool,
    provider: SpaceProvider | None = None,
    endpoint_probe: Callable[
        [str, Mapping[str, Any], str, str, float], str
    ] = probe_endpoint,
    ready_timeout: float = 900,
    verified_at: str | None = None,
) -> dict[str, Any]:
    plan, config, source = _verify_plan(
        plan_path, config_path, approved_sha256, environ
    )
    if not apply:
        return {
            "ok": True,
            "applied": False,
            "plan_sha256": plan["plan_sha256"],
            "paid_resource_created": False,
        }
    space = config["space"]
    hf_token = environ.get(space["platform_token_env"], "").strip()
    gateway_token = environ.get(space["gateway_token_env"], "")
    _require(bool(hf_token), f"{space['platform_token_env']} is required")
    _require(
        len(gateway_token) >= 32,
        f"{space['gateway_token_env']} must contain at least 32 characters",
    )
    provider = provider or HuggingFaceSpaceProvider()
    repo_id = plan["space"]["repo_id"]
    before = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(before, repo_id)
    bundle_dir = state_dir / "bundles" / plan["bundle_sha256"]
    _copy_bundle(
        source,
        config["required_files"],
        bundle_dir,
        plan["bundle_sha256"],
    )
    _marker, marker_raw, marker_sha = deployment_marker(plan)
    with tempfile.TemporaryDirectory() as stage_directory:
        stage = Path(stage_directory)
        _stage_remote_bundle(bundle_dir, config["required_files"], stage, marker_raw)
        commit = provider.upload(
            repo_id,
            stage,
            hf_token,
            before["commit"],
            f"Deploy SCBE model host {plan['bundle_sha256'][:12]}",
        )
    after = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(after, repo_id)
    _require(
        after["commit"] == commit,
        "provider commit after upload does not match upload receipt",
    )
    remote_marker = provider.read_file(repo_id, commit, "DEPLOYMENT.json", hf_token)
    _require(
        sha256_bytes(remote_marker) == marker_sha,
        "deployed DEPLOYMENT.json hash does not match the generated marker",
    )
    endpoint_sha = endpoint_probe(
        plan["space"]["url"], config, hf_token, gateway_token, ready_timeout
    )
    timestamp = verified_at or utc_now()
    deployment_id = sha256_bytes(
        canonical_json(
            {"plan": plan["plan_sha256"], "commit": commit, "verified_at": timestamp}
        )
    )[:24]
    name = f"deploy-{deployment_id}.json"
    receipt: dict[str, Any] = {
        "schema_version": DEPLOY_RECEIPT_SCHEMA,
        "deployment_id": deployment_id,
        "verified_at": timestamp,
        "plan_sha256": plan["plan_sha256"],
        "bundle_sha256": plan["bundle_sha256"],
        "bundle_manifest": plan["bundle_manifest"],
        "source_manifest_sha256": plan["source_manifest_sha256"],
        "source_files": plan["source_files"],
        "model": plan["model"],
        "space": plan["space"],
        "variables": plan["variables"],
        "deployment_marker_sha256": marker_sha,
        "remote_commit": commit,
        "endpoint_evidence_sha256": endpoint_sha,
        "cost_limits_usd": {"max_hourly": "0.00", "max_monthly": "0.00"},
        "provider_resource_created": False,
        "paid_resource_created": False,
    }
    receipt["receipt_sha256"] = record_hash(receipt, "receipt_sha256")
    _write_exclusive(state_dir / "receipts" / name, receipt)
    active = {
        "schema_version": ACTIVE_SCHEMA,
        "updated_at": timestamp,
        "transition": "deploy",
        "source_deploy_receipt": name,
        "source_deploy_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": commit,
    }
    _write_atomic(state_dir / "active.json", active)
    return {
        "ok": True,
        "applied": True,
        "deployment_receipt": name,
        "deployment_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": commit,
        "paid_resource_created": False,
    }


def rollback(
    config_path: Path,
    state_dir: Path,
    *,
    to_receipt: str,
    approved_receipt_sha256: str,
    environ: Mapping[str, str],
    apply: bool,
    provider: SpaceProvider | None = None,
    endpoint_probe: Callable[
        [str, Mapping[str, Any], str, str, float], str
    ] = probe_endpoint,
    ready_timeout: float = 900,
    verified_at: str | None = None,
) -> dict[str, Any]:
    config, _config_sha, _source, _manifest, _bundle = validate_config(config_path)
    repo_id, url = _space_repo_and_url(config, environ)
    target = _receipt(state_dir, to_receipt)
    _require(
        bool(HEX64.fullmatch(approved_receipt_sha256))
        and approved_receipt_sha256 == target["receipt_sha256"],
        "approved receipt SHA does not match rollback target",
    )
    _require(
        target.get("model") == config["model_pin"],
        "rollback receipt is for a different model pin",
    )
    _require(
        target.get("space", {}).get("repo_id") == repo_id
        and target.get("space", {}).get("url") == url,
        "rollback receipt is for a different Space",
    )
    bundle_dir = state_dir / "bundles" / target["bundle_sha256"]
    _manifest_check, bundle_sha = _bundle_manifest(bundle_dir, config["required_files"])
    _require(
        bundle_sha == target["bundle_sha256"],
        "stored rollback bundle hash does not match receipt",
    )
    if not apply:
        return {
            "ok": True,
            "applied": False,
            "to_deployment_receipt": to_receipt,
            "paid_resource_created": False,
        }
    space = config["space"]
    hf_token = environ.get(space["platform_token_env"], "").strip()
    gateway_token = environ.get(space["gateway_token_env"], "")
    _require(bool(hf_token), f"{space['platform_token_env']} is required")
    _require(
        len(gateway_token) >= 32,
        f"{space['gateway_token_env']} must contain at least 32 characters",
    )
    provider = provider or HuggingFaceSpaceProvider()
    before = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(before, repo_id)
    _marker, marker_raw, marker_sha = deployment_marker(target)
    with tempfile.TemporaryDirectory() as stage_directory:
        stage = Path(stage_directory)
        _stage_remote_bundle(bundle_dir, config["required_files"], stage, marker_raw)
        commit = provider.upload(
            repo_id,
            stage,
            hf_token,
            before["commit"],
            f"Roll back SCBE model host to {target['bundle_sha256'][:12]}",
        )
    after = provider.inspect(repo_id, hf_token)
    _verify_free_private_space(after, repo_id)
    _require(
        after["commit"] == commit,
        "provider commit after rollback does not match upload receipt",
    )
    remote_marker = provider.read_file(repo_id, commit, "DEPLOYMENT.json", hf_token)
    _require(
        sha256_bytes(remote_marker) == marker_sha,
        "rolled-back DEPLOYMENT.json hash does not match the generated marker",
    )
    endpoint_sha = endpoint_probe(url, config, hf_token, gateway_token, ready_timeout)
    timestamp = verified_at or utc_now()
    rollback_id = sha256_bytes(
        canonical_json(
            {"source": to_receipt, "commit": commit, "verified_at": timestamp}
        )
    )[:24]
    name = f"rollback-{rollback_id}.json"
    receipt: dict[str, Any] = {
        "schema_version": ROLLBACK_RECEIPT_SCHEMA,
        "rollback_id": rollback_id,
        "verified_at": timestamp,
        "source_deploy_receipt": to_receipt,
        "source_deploy_receipt_sha256": target["receipt_sha256"],
        "bundle_sha256": target["bundle_sha256"],
        "deployment_marker_sha256": marker_sha,
        "remote_commit": commit,
        "endpoint_evidence_sha256": endpoint_sha,
        "cost_limits_usd": {"max_hourly": "0.00", "max_monthly": "0.00"},
        "provider_resource_created": False,
        "paid_resource_created": False,
    }
    receipt["receipt_sha256"] = record_hash(receipt, "receipt_sha256")
    _write_exclusive(state_dir / "receipts" / name, receipt)
    active = {
        "schema_version": ACTIVE_SCHEMA,
        "updated_at": timestamp,
        "transition": "rollback",
        "source_deploy_receipt": to_receipt,
        "source_deploy_receipt_sha256": target["receipt_sha256"],
        "rollback_receipt": name,
        "rollback_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": commit,
    }
    _write_atomic(state_dir / "active.json", active)
    return {
        "ok": True,
        "applied": True,
        "source_deployment_receipt": to_receipt,
        "rollback_receipt": name,
        "rollback_receipt_sha256": receipt["receipt_sha256"],
        "remote_commit": commit,
        "paid_resource_created": False,
    }


def status(state_dir: Path) -> dict[str, Any]:
    active_path = state_dir / "active.json"
    if not active_path.exists():
        return {"ok": True, "active": False}
    active = _object(_load_json(active_path), "active state")
    _require(
        active.get("schema_version") == ACTIVE_SCHEMA, "active state schema is invalid"
    )
    source = _receipt(state_dir, active.get("source_deploy_receipt", ""))
    _require(
        active.get("source_deploy_receipt_sha256") == source["receipt_sha256"],
        "active state does not match source receipt",
    )
    return {
        "ok": True,
        "active": True,
        "transition": active["transition"],
        "updated_at": active["updated_at"],
        "model": source["model"],
        "space": source["space"],
        "remote_commit": active["remote_commit"],
        "paid_resource_created": False,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deploy one pinned model to one existing private free HF Space."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    validate_cmd = commands.add_parser(
        "validate",
        help="Validate the exact model, bundle, target, and zero-cost policy",
    )
    validate_cmd.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    plan_cmd = commands.add_parser(
        "plan", help="Create a content-hashed deployment plan"
    )
    plan_cmd.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    plan_cmd.add_argument("--out", type=Path, required=True)
    deploy_cmd = commands.add_parser(
        "deploy", help="Upload to an existing private cpu-basic Space and verify it"
    )
    deploy_cmd.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    deploy_cmd.add_argument("--plan", type=Path, required=True)
    deploy_cmd.add_argument("--approve-plan", required=True)
    deploy_cmd.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    deploy_cmd.add_argument("--ready-timeout", type=float, default=900)
    deploy_cmd.add_argument("--apply", action="store_true")
    adopt_cmd = commands.add_parser(
        "adopt-current",
        help="Verify and record the current Space HEAD without provider mutation",
    )
    adopt_cmd.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    adopt_cmd.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    adopt_cmd.add_argument("--ready-timeout", type=float, default=900)
    adopt_cmd.add_argument("--apply", action="store_true")
    rollback_cmd = commands.add_parser(
        "rollback", help="Re-upload and verify a previously receipted bundle"
    )
    rollback_cmd.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    rollback_cmd.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    rollback_cmd.add_argument("--to", required=True)
    rollback_cmd.add_argument("--approve-receipt", required=True)
    rollback_cmd.add_argument("--ready-timeout", type=float, default=900)
    rollback_cmd.add_argument("--apply", action="store_true")
    status_cmd = commands.add_parser("status", help="Verify local deployment receipts")
    status_cmd.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    return parser


def run(
    argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    args = build_parser().parse_args(argv)
    env = os.environ if environ is None else environ
    if args.command == "validate":
        config, digest, _source, _manifest, bundle = validate_config(args.config)
        return {
            "ok": True,
            "deployment_config_sha256": digest,
            "bundle_sha256": bundle,
            "model_id": config["model_pin"]["model_id"],
            "hardware": "cpu-basic",
            "max_hourly_usd": "0.00",
            "max_monthly_usd": "0.00",
        }
    if args.command == "plan":
        plan = create_plan(args.config, environ=env)
        write_plan(args.out, plan)
        return {"ok": True, "plan": str(args.out), "plan_sha256": plan["plan_sha256"]}
    if args.command == "deploy":
        return deploy(
            args.plan,
            args.config,
            args.state_dir,
            approved_sha256=args.approve_plan,
            environ=env,
            apply=args.apply,
            ready_timeout=args.ready_timeout,
        )
    if args.command == "adopt-current":
        return adopt_current(
            args.config,
            args.state_dir,
            environ=env,
            apply=args.apply,
            ready_timeout=args.ready_timeout,
        )
    if args.command == "rollback":
        return rollback(
            args.config,
            args.state_dir,
            to_receipt=args.to,
            approved_receipt_sha256=args.approve_receipt,
            environ=env,
            apply=args.apply,
            ready_timeout=args.ready_timeout,
        )
    if args.command == "status":
        return status(args.state_dir)
    raise AssertionError(args.command)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        result = run(argv)
    except ModelHostError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
