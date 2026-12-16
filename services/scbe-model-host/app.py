"""Private, hash-pinned inference host for the SCBE coding model."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator


MODEL_ID = "scbe-coding-agent-vtc-qwen15-v1-q4"
MODEL_REPO_ID = "issdandavis/scbe-coding-agent-vtc-qwen15-v1-gguf"
MODEL_REVISION = "eea805a8380e309434d3e801c2aa4bcbe43349f7"
MODEL_FILE = "scbe-coding-agent-vtc-qwen15-v1.Q4_K_M.gguf"
MODEL_SIZE_BYTES = 986_048_000
MODEL_SHA256 = "250c0baf3df85ea419f5520208d29970945184ffcadf6b1342f84bc31fdc5bb6"

MAX_CONTEXT = 4_096
MAX_OUTPUT_TOKENS = 256
MAX_MESSAGE_CHARS = 16_384
MAX_TOTAL_CHARS = 32_768
MAX_STOP_ITEMS = 8

logger = logging.getLogger("scbe_model_host")


def _bounded_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


@dataclass(frozen=True)
class Settings:
    gateway_token: str
    allowed_origins: tuple[str, ...] = ()
    context_size: int = MAX_CONTEXT
    threads: int = 2
    request_timeout_seconds: int = 180

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("SCBE_GATEWAY_TOKEN", "")
        origins = tuple(
            origin.strip()
            for origin in os.getenv("SCBE_ALLOWED_ORIGINS", "").split(",")
            if origin.strip()
        )
        if "*" in origins:
            raise ValueError("wildcard CORS is not permitted")
        return cls(
            gateway_token=token,
            allowed_origins=origins,
            context_size=_bounded_int("SCBE_CONTEXT_SIZE", MAX_CONTEXT, 512, MAX_CONTEXT),
            threads=_bounded_int("SCBE_THREADS", 2, 1, 8),
            request_timeout_seconds=_bounded_int(
                "SCBE_REQUEST_TIMEOUT_SECONDS", 180, 10, 600
            ),
        )


class RuntimeBusy(RuntimeError):
    pass


class ModelRuntime:
    """Loads exactly one immutable model asset and serializes CPU inference."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.phase = "not_started"
        self.error_code: str | None = None
        self._model: Any = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self.phase == "ready" and self._model is not None

    def load(self) -> None:
        if self.ready:
            return
        with self._load_lock:
            if self.ready:
                return
            self.phase = "loading"
            self.error_code = None
            try:
                from huggingface_hub import hf_hub_download
                from llama_cpp import Llama

                model_path = Path(
                    hf_hub_download(
                        repo_id=MODEL_REPO_ID,
                        filename=MODEL_FILE,
                        revision=MODEL_REVISION,
                    )
                )
                stat = model_path.stat()
                if stat.st_size != MODEL_SIZE_BYTES:
                    raise ValueError("model_size_mismatch")
                digest = hashlib.sha256()
                with model_path.open("rb") as model_file:
                    for chunk in iter(lambda: model_file.read(8 * 1024 * 1024), b""):
                        digest.update(chunk)
                if not hmac.compare_digest(digest.hexdigest(), MODEL_SHA256):
                    raise ValueError("model_hash_mismatch")

                self._model = Llama(
                    model_path=str(model_path),
                    n_ctx=self.settings.context_size,
                    n_threads=self.settings.threads,
                    n_threads_batch=self.settings.threads,
                    verbose=False,
                )
                self.phase = "ready"
            except Exception as exc:
                self._model = None
                self.phase = "failed"
                self.error_code = type(exc).__name__
                logger.exception("model load failed", extra={"error_code": self.error_code})

    def generate(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
        top_p: float,
        stop: list[str] | None,
    ) -> dict[str, Any]:
        if not self.ready:
            raise RuntimeError("model_not_ready")
        if not self._inference_lock.acquire(blocking=False):
            raise RuntimeBusy("model_busy")
        try:
            return self._model.create_chat_completion(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                top_p=top_p,
                stop=stop,
                stream=False,
            )
        finally:
            self._inference_lock.release()


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = MODEL_ID
    messages: list[ChatMessage] = Field(min_length=1, max_length=64)
    max_tokens: int = Field(default=128, ge=1, le=MAX_OUTPUT_TOKENS)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    top_p: float = Field(default=0.95, gt=0.0, le=1.0)
    stop: list[str] | None = Field(default=None, max_length=MAX_STOP_ITEMS)
    stream: bool = False

    @field_validator("messages")
    @classmethod
    def validate_total_input(cls, messages: list[ChatMessage]) -> list[ChatMessage]:
        if sum(len(message.content) for message in messages) > MAX_TOTAL_CHARS:
            raise ValueError(f"total message content exceeds {MAX_TOTAL_CHARS} characters")
        return messages

    @field_validator("stop")
    @classmethod
    def validate_stops(cls, stops: list[str] | None) -> list[str] | None:
        if stops is not None and any(not item or len(item) > 128 for item in stops):
            raise ValueError("stop strings must contain 1 to 128 characters")
        return stops


def _safe_settings() -> tuple[Settings, str | None]:
    try:
        return Settings.from_env(), None
    except ValueError as exc:
        logger.error("invalid service configuration", extra={"error_code": type(exc).__name__})
        return Settings(gateway_token=""), type(exc).__name__


def create_app(
    settings: Settings | None = None,
    runtime: ModelRuntime | None = None,
) -> FastAPI:
    if settings is None:
        settings, config_error = _safe_settings()
    else:
        config_error = None
    runtime = runtime or ModelRuntime(settings)
    load_task: asyncio.Task[None] | None = None

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        nonlocal load_task

        async def load_model() -> None:
            await asyncio.to_thread(runtime.load)

        if config_error is None and settings.gateway_token:
            load_task = asyncio.create_task(load_model(), name="load-pinned-scbe-model")
        yield
        if load_task is not None and not load_task.done():
            load_task.cancel()

    app = FastAPI(
        title="SCBE Custom Model Host",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.runtime = runtime
    app.state.config_error = config_error

    if settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.allowed_origins),
            allow_credentials=False,
            allow_methods=["POST", "GET"],
            allow_headers=["Content-Type", "X-SCBE-Key"],
        )

    def require_key(x_scbe_key: str | None = Header(default=None)) -> None:
        if config_error is not None or len(settings.gateway_token) < 32:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="service authentication is not configured",
            )
        if x_scbe_key is None or not hmac.compare_digest(x_scbe_key, settings.gateway_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid service credential",
            )

    @app.get("/")
    async def root() -> dict[str, str]:
        return {"service": "scbe-custom-model-host", "status": runtime.phase}

    @app.get("/livez")
    async def livez() -> dict[str, bool]:
        return {"alive": True}

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": runtime.ready and config_error is None and len(settings.gateway_token) >= 32,
            "phase": runtime.phase,
            "model": MODEL_ID,
            "revision": MODEL_REVISION,
        }
        if config_error is not None:
            payload["error_code"] = config_error
        elif runtime.error_code is not None:
            payload["error_code"] = runtime.error_code
        return payload

    @app.get("/v1/models", dependencies=[Depends(require_key)])
    async def models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [
                {
                    "id": MODEL_ID,
                    "object": "model",
                    "owned_by": "issdandavis",
                    "revision": MODEL_REVISION,
                    "sha256": MODEL_SHA256,
                    "ready": runtime.ready,
                }
            ],
        }

    @app.post("/v1/chat/completions", dependencies=[Depends(require_key)])
    async def chat_completion(request: ChatCompletionRequest) -> dict[str, Any]:
        if request.model != MODEL_ID:
            raise HTTPException(status_code=404, detail="unknown model")
        if request.stream:
            raise HTTPException(status_code=400, detail="streaming is not supported")
        if not runtime.ready:
            raise HTTPException(status_code=503, detail="model is not ready")

        request_id = f"chatcmpl-{uuid.uuid4().hex}"
        started = time.perf_counter()
        wire_messages = [message.model_dump() for message in request.messages]
        prompt_digest = hashlib.sha256(
            json.dumps(wire_messages, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    runtime.generate,
                    wire_messages,
                    request.max_tokens,
                    request.temperature,
                    request.top_p,
                    request.stop,
                ),
                timeout=settings.request_timeout_seconds,
            )
        except RuntimeBusy as exc:
            raise HTTPException(status_code=429, detail="model is busy") from exc
        except asyncio.TimeoutError as exc:
            raise HTTPException(status_code=504, detail="inference timed out") from exc

        elapsed_ms = round((time.perf_counter() - started) * 1000)
        choices = result.get("choices") or []
        message = choices[0].get("message", {}) if choices else {}
        usage = result.get("usage") or {}
        logger.info(
            "inference complete",
            extra={
                "request_id": request_id,
                "prompt_sha256": prompt_digest,
                "elapsed_ms": elapsed_ms,
            },
        )
        return {
            "id": request_id,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": MODEL_ID,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": str(message.get("content", "")),
                    },
                    "finish_reason": choices[0].get("finish_reason") if choices else "stop",
                }
            ],
            "usage": usage,
            "scbe_receipt": {
                "request_sha256": prompt_digest,
                "model_revision": MODEL_REVISION,
                "model_sha256": MODEL_SHA256,
                "elapsed_ms": elapsed_ms,
            },
        }

    return app


app = create_app()
