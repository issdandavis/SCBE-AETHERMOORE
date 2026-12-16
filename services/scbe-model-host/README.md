---
title: SCBE Custom Model Host
emoji: "🔒"
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 7860
suggested_hardware: cpu-basic
models:
  - issdandavis/scbe-coding-agent-vtc-qwen15-v1-gguf
preload_from_hub:
  - issdandavis/scbe-coding-agent-vtc-qwen15-v1-gguf scbe-coding-agent-vtc-qwen15-v1.Q4_K_M.gguf eea805a8380e309434d3e801c2aa4bcbe43349f7
---

# SCBE Custom Model Host

Private, bounded inference for one custom coding model. The runtime downloads
only the pinned Q4_K_M GGUF revision, verifies its exact byte length and SHA-256,
then exposes a small non-streaming OpenAI-style chat endpoint.

Required secret:

- `SCBE_GATEWAY_TOKEN`: a random value of at least 32 characters. Send it in
  `X-SCBE-Key`. A private Hugging Face Space also requires the caller's Hugging
  Face bearer token at the platform boundary.

Optional bounded variables:

- `SCBE_CONTEXT_SIZE`: 512–4096; default 4096.
- `SCBE_THREADS`: 1–8; default 2.
- `SCBE_REQUEST_TIMEOUT_SECONDS`: 10–600; default 180.
- `SCBE_ALLOWED_ORIGINS`: comma-separated exact browser origins. Wildcards are
  rejected. Leave empty for server-to-server use.

Routes:

- `GET /livez`: container liveness.
- `GET /healthz`: readiness and pinned revision; contains no secrets.
- `GET /v1/models`: authenticated model metadata.
- `POST /v1/chat/completions`: authenticated, non-streaming inference.

This is a compact custom coding assistant, not a frontier or general-purpose
model. Inputs are not written to logs; request receipts contain only a digest,
the pinned model hashes, and latency.
