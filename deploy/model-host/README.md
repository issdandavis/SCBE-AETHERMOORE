# Private CPU Space deployment control

This directory deploys exactly one custom model host:

- model: `scbe-coding-agent-vtc-qwen15-v1-q4`
- artifact: `issdandavis/scbe-coding-agent-vtc-qwen15-v1-gguf`
- revision: read from the canonical `services/scbe-model-host/MODEL_PROVENANCE.json`
- artifact SHA-256: `250c0baf3df85ea419f5520208d29970945184ffcadf6b1342f84bc31fdc5bb6`
- target: an **existing private** Hugging Face Docker Space on `cpu-basic`
- ports: container `7860`, external HTTPS `443`
- hourly/monthly paid-resource ceiling: `$0.00` / `$0.00`

The runtime and canonical provenance stay in
`services/scbe-model-host/`. The source bundle contains only its six runtime,
license, README, and provenance files. Each upload adds a deterministic,
non-secret `DEPLOYMENT.json` as the seventh remote file. Tests and developer
requirements are not uploaded.

The control deliberately has no Space-creation, hardware-change, storage, or
model-selection operation. It refuses a public Space, any hardware other than
`cpu-basic`, a pending non-free hardware request, or persistent storage.

## Required existing Space

Create or select a private Docker Space configured for free `cpu-basic` before
running `--apply`. Creation is outside this script so a deploy cannot silently
rent hardware or create another provider resource.

The approved target is fixed to the private Space
`issdandavis/scbe-private-model-host`. Set only its two secrets in the
environment; they are never written to plans, markers, or receipts:

```powershell
$env:HF_TOKEN = '<token allowed to update that private Space>'
$env:SCBE_GATEWAY_TOKEN = '<random value of at least 32 characters>'
```

Install `huggingface-hub==0.36.2` for apply operations. Local validation and
planning use only the Python standard library.

## Validate, plan, and deploy

```powershell
python deploy/model-host/control.py validate
python deploy/model-host/control.py plan --out deploy/model-host/plans/private-cpu.json
```

Inspect the plan, then copy its exact `plan_sha256`:

```powershell
python deploy/model-host/deploy.py `
  --plan deploy/model-host/plans/private-cpu.json `
  --approve-plan '<exact plan_sha256>' `
  --apply
```

Without `--apply`, no provider call or local state write occurs. With `--apply`,
the script:

1. proves the Space already exists and is private Docker `cpu-basic` with no storage;
2. uploads the six source files plus deterministic `DEPLOYMENT.json` without creating a provider resource;
3. proves the provider commit matches the upload;
4. waits for authenticated `/healthz` and `/v1/models` to report the pinned model revision and artifact hash; and
5. writes a content-hashed receipt and atomic active pointer.

The Space needs the `SCBE_GATEWAY_TOKEN` secret set to the same value before the
first deploy. Verification sends `HF_TOKEN` through the private Space proxy's
`X-HF-Authorization: Bearer ...` header and sends the application credential
separately through `X-SCBE-Key`. Neither value is persisted.

## Adopt an existing verified deployment

If the provider was deployed before local `.state` existed, adopt its current
HEAD without changing the Space:

```powershell
python deploy/model-host/control.py adopt-current --apply
```

This command has no upload or provider-mutation path. It verifies the fixed
private `cpu-basic` Space, reads `DEPLOYMENT.json` and all six source files at
the current immutable HEAD, checks every hash plus the authenticated health and
model identity, then archives the exact seven remote files locally. It writes a
normal content-hashed deployment receipt and an active pointer with
`transition: adopt`. Repeating the command fully re-verifies the provider and
returns the same receipt without duplicating state.

## Roll back

Every successful deploy stores the exact six-file bundle under ignored local
state. Rollback requires the desired deploy receipt filename and its exact hash:

```powershell
python deploy/model-host/rollback.py `
  --to deploy-<id>.json `
  --approve-receipt '<exact receipt_sha256>' `
  --apply
```

Rollback rechecks the zero-cost private Space policy, uploads the archived
bundle as a new provider commit, re-verifies model identity, and writes a
separate rollback receipt. It cannot switch models or bypass the `$0.00` policy.

```powershell
python deploy/model-host/control.py status
```
