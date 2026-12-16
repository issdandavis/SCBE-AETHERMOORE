"""Small CLI for the private SCBE custom-model Space."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from huggingface_hub import get_token

from app import MODEL_ID


DEFAULT_KEY_FILE = Path.home() / ".scbe" / "credentials" / "scbe-private-model-host.token"


class ClientError(RuntimeError):
    pass


def _read_gateway_key(path: Path) -> str:
    environment_key = os.getenv("SCBE_GATEWAY_TOKEN", "").strip()
    if environment_key:
        return environment_key
    try:
        value = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise ClientError(
            "gateway credential not found; set SCBE_GATEWAY_TOKEN or use --key-file"
        ) from exc
    if len(value) < 32:
        raise ClientError("gateway credential is invalid")
    return value


def _headers(key_file: Path, *, include_gateway_key: bool) -> dict[str, str]:
    hf_token = os.getenv("HF_TOKEN", "").strip() or get_token()
    if not hf_token:
        raise ClientError("Hugging Face login is required for the private Space")
    headers = {
        "X-HF-Authorization": f"Bearer {hf_token}",
        "Accept": "application/json",
    }
    if include_gateway_key:
        headers["X-SCBE-Key"] = _read_gateway_key(key_file)
    return headers


def _request(
    url: str,
    path: str,
    *,
    key_file: Path,
    payload: dict[str, Any] | None = None,
    include_gateway_key: bool = False,
    timeout: float = 240.0,
) -> dict[str, Any]:
    headers = _headers(key_file, include_gateway_key=include_gateway_key)
    body = None
    method = "GET"
    if payload is not None:
        method = "POST"
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        f"{url.rstrip('/')}{path}", data=body, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ClientError(f"model host returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ClientError(f"model host is unreachable: {exc.reason}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Call the private SCBE custom model")
    parser.add_argument(
        "--url",
        default=os.getenv("SCBE_MODEL_HOST_URL", ""),
        help="private Space origin (or SCBE_MODEL_HOST_URL)",
    )
    parser.add_argument("--key-file", type=Path, default=DEFAULT_KEY_FILE)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("health", help="show model readiness")
    chat = subparsers.add_parser("chat", help="run one non-streaming coding request")
    chat.add_argument("prompt", nargs="?", help="prompt; omit to read standard input")
    chat.add_argument("--max-tokens", type=int, default=128, choices=range(1, 257))
    chat.add_argument("--json", action="store_true", help="print the full response")
    return parser


def run(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.url.startswith("https://"):
        raise ClientError("--url must be an HTTPS origin")
    if args.command == "health":
        response = _request(args.url, "/healthz", key_file=args.key_file)
        print(json.dumps(response, indent=2, sort_keys=True))
        return 0 if response.get("ok") is True else 1

    prompt = args.prompt if args.prompt is not None else sys.stdin.read()
    if not prompt.strip():
        raise ClientError("a non-empty prompt is required")
    response = _request(
        args.url,
        "/v1/chat/completions",
        key_file=args.key_file,
        include_gateway_key=True,
        payload={
            "model": MODEL_ID,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": args.max_tokens,
        },
    )
    if args.json:
        print(json.dumps(response, indent=2, sort_keys=True))
    else:
        print(response["choices"][0]["message"]["content"])
    return 0


def main() -> int:
    try:
        return run()
    except ClientError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
