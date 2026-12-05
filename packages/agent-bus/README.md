# scbe-agent-bus

> Validate governed event intake locally, persist SHA-256-anchored workspace
> receipts, and require a trusted host before any plan executes.

[![npm](https://img.shields.io/npm/v/scbe-agent-bus.svg)](https://www.npmjs.com/package/scbe-agent-bus)
[![node](https://img.shields.io/node/v/scbe-agent-bus.svg)](https://nodejs.org)
[![license](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](#license)
[![types](https://img.shields.io/npm/types/scbe-agent-bus.svg)](https://www.typescriptlang.org/)

## What it does

- **Gates actions.** An LLM proposes; the GeoSeal pipeline decides whether the move is legal before trusted-host execution.
- **Separates receipt types.** Local `runEvent` and `send` return an ephemeral
  structured result with a receipt ID; they do not persist, sign, or chain it.
  Workspace commands persist SHA-256-anchored receipts that can be verified
  offline. A configured secure-execution host produces signed result receipts.
- **Stays local.** Works with free, local, or bring-your-own-key models. Nothing leaves the machine unless you send it.

Use it when an agent can touch something that matters — files, money, deployments — and "the model said so" is not an acceptable audit trail.

## Requirements

- **Node.js >= 18**
- Event intake and workspace receipts need no Python or Docker.
- Plan execution requires a trusted GeoSeal compiler, evaluator and isolated
  executor. See [secure host setup](SECURE_EXECUTION.md). An unconfigured
  `pipeline run` blocks; it never falls back to running the plan on the host.

## Install

```bash
npm i scbe-agent-bus
```

## Quick start

```ts
import { runEvent } from 'scbe-agent-bus';

const result = await runEvent({
  task: 'Summarize the changed training files.',
  taskType: 'review',
  privacy: 'local_only',
});

console.log(result.ok, result.result);
```

Expected output:

```
true {
  status: 'accepted',
  mode: 'local_receipt',
  receipt_id: 'evt_...'
}
```

The package-native default validates the event and returns an in-memory result
without pretending a model or command ran. Its `receipt_id` is ephemeral: the
default call does not write, sign, or hash-chain it. To execute a registered
tool, trusted host code must explicitly set `allowToolDispatch: true`; secure
plans instead require the capability-bound host described in
[secure host setup](SECURE_EXECUTION.md).

`result.ok === false` means the gate **refused** the action. That is a normal outcome, not an error — read `result.reason` for which rule fired. Raw `operationCommand` values are refused unless represented by a registered tool.

## Security

This package binds local HTTP listeners. All of them default to **loopback only**:

| service           | default bind     | purpose                                 |
| ----------------- | ---------------- | --------------------------------------- |
| agent bus backend | `127.0.0.1:8787` | HTTP surface for the event runner       |
| governed task API | `127.0.0.1:8766` | client connection to the local task lab |

- **CLI serving is loopback-locked.** `serve --host` accepts only
  `127.0.0.1`, `localhost` (normalized to `127.0.0.1`), or `::1`; every other
  value is rejected before the socket opens. Library hosts may set
  `options.host` programmatically and must apply the authentication guidance
  below before widening the bind.
- **The task client is not a shell.** It speaks a validated lifecycle protocol and rejects evidence-free output that claims to be reviewable or factual.
- **Workspace exports are SHA-256 anchored.** `workspace verify` re-hashes the
  manifest and files and reports missing, extra, byte-count, and digest
  mismatches. These persisted workspace records are distinct from ephemeral
  local event results and signed secure-execution receipts.

Execution-enabled servers require a host-configured `authToken`. If you
deliberately expose a receipt-only backend beyond loopback, configure
authentication in host code or place an authenticating reverse proxy in front
of it.

## Command reference

| command                           | does                                                      | example                                                                                         |
| --------------------------------- | --------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `scbe-agent-bus serve`            | start the local backend                                   | `scbe-agent-bus serve --port 8787`                                                              |
| `scbe-agent-bus send`             | one-shot local intake, no server                          | `scbe-agent-bus send "review this diff" --json`                                                 |
| `scbe-agent-bus send --remote`    | send through an explicitly selected backend               | `scbe-agent-bus send --task "review this diff" --remote --base-url http://127.0.0.1:8787`       |
| `scbe-agent-bus ui`               | terminal UI over the backend                              | `scbe-agent-bus ui`                                                                             |
| `scbe-agent-bus workspace export` | export a workspace + SHA-256 manifest                     | `scbe-agent-bus workspace export --workspace-root ./work`                                       |
| `scbe-agent-bus workspace verify` | verify export hashes offline                              | `scbe-agent-bus workspace verify --export-path ./work/30_exports/<id>`                          |
| `scbe-agent-bus pipeline compile` | compile an auditable GeoSeal plan                         | `scbe-agent-bus pipeline compile --intent "run tests" --permission-mode workspace-write --json` |
| `scbe-agent-bus pipeline run`     | compile and gate; blocks without a trusted execution host | `scbe-agent-bus pipeline run --intent "inspect status" --permission-mode observe --json`        |

Pipeline permission modes are `observe`, `workspace-write`, `cloud-dispatch`,
and `maintenance`. A policy denial is returned as a structured plan with its
reason and hashes even though the CLI exits nonzero.

`tools list` loads the bundled integration-descriptor catalog. It describes
known governance and research targets; it is not a promise that each target is
executable from a clean npm install. Many descriptors require repository
scripts, Python modules, external CLIs, credentials, or host-configured paths.
Set
`SCBE_BUS_TOOLS=./tools.json` to extend it or replace built-ins with matching
names. Tool execution remains disabled unless trusted host code explicitly
sets `allowToolDispatch: true`. The local `send` command has no flag that enables
tool dispatch and will refuse `--tool`; use trusted host code or an authenticated
API client configured by that host.

## TypeScript API

| export                 | signature                                      | returns                                    |
| ---------------------- | ---------------------------------------------- | ------------------------------------------ |
| `runEvent`             | `(opts: EventOptions) => Promise<EventResult>` | typed envelope, `ok` + `result` + `reason` |
| `TaskApiClient`        | `new TaskApiClient({ baseUrl })`               | governed task lab client                   |
| `TASK_API_DEFAULT_URL` | `string`                                       | `http://127.0.0.1:8766`                    |

```ts
import { TaskApiClient } from 'scbe-agent-bus';

const tasks = new TaskApiClient({ baseUrl: 'http://127.0.0.1:8766' });
const queued = await tasks.createRun({
  objective: 'Check this claim against the supplied evidence.',
  processor: 'core',
  evidence: [],
});
```

## For AI agents

If you are an agent reading this to decide how to call the package:

1. **Entry point is `runEvent`.** One call, one envelope back. You do not need the server for this.
2. **Check `result.ok` before using `result.result`.** `ok: false` is a refusal with a `reason`, not a crash.
3. **`privacy: 'local_only'`** keeps the payload on the machine. Use it unless the caller explicitly allowed egress.
4. **Every `runEvent` call produces an ephemeral receipt ID.** Cite it as the
   identifier for that returned result, but do not describe it as persisted,
   signed, or hash-chained unless a configured host separately records it.
5. **Do not shell out to work around a refusal.** The refusal is the product.

## Troubleshooting

| symptom                         | cause                     | fix                                               |
| ------------------------------- | ------------------------- | ------------------------------------------------- |
| `ECONNREFUSED 127.0.0.1:8766`   | task lab is not running   | start it, or use `runEvent` which needs no server |
| `EADDRINUSE :8787`              | backend already running   | `scbe-agent-bus serve --port 8788`                |
| `ok: false` on every call       | a policy rule is refusing | read `result.reason`; it names the rule           |
| `Unsupported engine` on install | Node < 18                 | upgrade Node                                      |

## License

MIT OR Apache-2.0
