# scbe-polly-pad-cli

> A terminal workspace that remembers. Task state, model routing, and a locally hash-chained record of what an AI operator did in your project.

[![npm](https://img.shields.io/npm/v/scbe-polly-pad-cli.svg)](https://www.npmjs.com/package/scbe-polly-pad-cli)
[![node](https://img.shields.io/node/v/scbe-polly-pad-cli.svg)](https://nodejs.org)
[![license](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](#license)

## What it does

Shell sessions forget. Polly does not.

- **Keeps task state across sessions** — close the terminal, come back, the work is still there.
- **Routes prompts to whichever model you want** — local, free, or your own key.
- **Writes a hash-chained audit trail** — every run leaves a receipt, and partial or accidental edits break the chain.

Use it when you want a record of what an AI actually did in a repo, not just what it said.

## Requirements

- **Node.js >= 20**

## Install

```bash
npm install -g scbe-polly-pad-cli
```

Installs one command: `polly`.

## Quick start — 60 seconds

```bash
polly init my-project          # create the workspace
polly task add "first task"    # add work
polly ask "what should I start with?"
polly snapshot                # save a recoverable checkpoint
polly audit verify             # check the local ledger's hash-chain consistency
```

Expected output from `polly audit verify`:

```
audit chain OK — 4 entries, head 9f2c1a...
```

If that says anything other than OK, the local record is inconsistent. An OK
result proves only that the files agree with their current unkeyed hash chain.
It does not authenticate the chain against a trusted external head, signature,
or transparency log.

## Where state lives

Everything is under `.polly/` in the current project — plain files, no database, safe to commit or gitignore as you prefer:

| path | holds |
|---|---|
| `.polly/pad.json` | pad metadata, tasks, attached repo |
| `.polly/runs/` | saved model and recipe runs |
| `.polly/snapshots/` | validated pad + runs + audit snapshots |
| `.polly/recovery/` | pre-restore state preserved automatically |
| `.polly/audit.jsonl` | hash-chained local receipts; Polly appends during normal operation |

## Command reference

| command | does | example |
|---|---|---|
| `polly init` | create a workspace | `polly init my-project` |
| `polly task add` | add a task | `polly task add "write tests"` |
| `polly task submit` | submit a governed run | `polly task submit "verify claim" --wait --json` |
| `polly ask` | one-shot model question | `polly ask "what next?"` |
| `polly run` | run a recipe | `polly run plan --dry-run "ship a website"` |
| `polly snapshot` | create a recoverable checkpoint | `polly snapshot --json` |
| `polly snapshot list` | list checkpoints and restore readiness | `polly snapshot list --json` |
| `polly snapshot show` | validate and inspect a checkpoint | `polly snapshot show <id>` |
| `polly snapshot restore` | restore after preserving current state | `polly snapshot restore <id> --yes` |
| `polly audit verify` | verify the hash chain | `polly audit verify` |
| `polly cross pack` | cross-language packet | `polly cross pack --text "def add(x,y): return x+y" --lang python` |
| `polly shell` | interactive session | `polly shell` |

## Security

- **Local by default.** State is files in your project; nothing is uploaded unless you route a prompt to a remote model.
- **`--dry-run` shows the plan without executing it.** Use it before anything destructive.
- **The audit check has a deliberate boundary.** `polly audit verify` detects
  broken links, partial edits, and accidental corruption. Because the chain is
  local and unkeyed, a writer with full workspace access can rewrite the entire
  ledger and recompute every hash. Use an externally stored signed head or
  transparency service when hostile-writer resistance is required.
- **Restore is guarded.** Inspect with `polly snapshot show <id>` or preview with
  `--dry-run`; an actual restore requires `--yes`. Polly first copies the current
  pad, runs, and raw audit ledger into `.polly/recovery/`.
- Snapshots created before 0.2.2 remain inspectable but are not restorable because
  they did not contain the audit ledger needed for a safe recovery.
- **Model keys** come from your environment, never from `.polly/`. Do not commit keys into the workspace.

Snapshot validation fails before recovery files or workspace state are changed.
The restore boundary accepts at most an 8 MiB snapshot, JSON depth 16, 4,096
tasks, 4,096 notes, 1,024 runs, and 16,384 audit events. Individual JSON strings
are capped at 1 MiB; task text is capped at 64 KiB and run prompts at 256 KiB.
Pads, tasks, runs, and audit events must also match their declared schemas.

## For AI agents

1. **`polly task submit --json`** is the machine surface. Parse that, not the human output.
2. **`--dry-run` first** on anything with side effects, then run for real.
3. **Cite the receipt id** from the run when you report completion — it is checkable.
4. **`polly audit verify` before you use prior state.** A broken chain makes the
   history unreliable; an intact local chain establishes consistency, not
   external authenticity.
5. **Runs are marked non-promotable until reviewed.** Do not restate their output as fact.

## Troubleshooting

| symptom | cause | fix |
|---|---|---|
| `Unsupported engine` | Node < 20 | upgrade Node |
| `no pad found` | not initialised here | `polly init <name>` |
| `audit chain BROKEN` | `.polly/audit.jsonl` was edited | `polly snapshot list`, then `polly snapshot restore <id> --yes`; do not hand-repair |
| model call fails | key not in environment | export the provider key, then retry |

## License

MIT OR Apache-2.0
