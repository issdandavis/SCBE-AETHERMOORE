# Claim Tournament

`scripts/patent_claim_tournament.py` runs a bounded engineering-evidence audit
for a claim manifest. It treats each claim as one apparatus in an all-around
competition. Shared proof commands run once and may support several claims.

The resulting number is **not** a patentability, validity, priority, claim-scope,
infringement, or legal-opinion score. It answers a narrower question: how much
declared, reproducible engineering evidence currently backs each technical
routine?

## Score

Each claim can earn ten engineering points:

| plane | maximum | requirement |
|---|---:|---|
| implementation | 2.0 | configured runtime files exist and are hashed |
| positive execution | 2.5 | declared positive proof commands pass |
| negative control | 2.0 | declared adverse/boundary commands pass |
| comparator or ablation | 1.5 | a simpler or matched control executes under the declared gate |
| replay | 1.0 | an independent/repeated proof command passes |
| documentation | 1.0 | source state and known limitations are explicit |

The report includes the sum, average, independent-claim-weighted average,
independent-claim floor, and weakest five routines. A high score on one claim
cannot erase a missing independent claim or a failed critical control.

## Evidence boundaries

- A file name earns no execution points.
- A test name earns no points unless the command was run in this tournament.
- A deterministic encoding of one byte is one observation in another view, not
  independent evidence.
- A public paper, patent, or standard is a comparison authority, not proof that
  SCBE implements or improves on it.
- A curated internal corpus is `MECHANICS_ONLY` unless a source-disjoint,
  preregistered comparison establishes more.
- Failed proofs remain in the report and log hashes.
- The manifest must identify recovered, official, later-portfolio, or unknown
  claim-source state. The runner never upgrades source authority.

## Safe execution

The manifest may use only three runners: repository-local `pytest` targets,
repository-local `vitest` targets, and repository-local Python scripts. Targets
that escape the repository are rejected. Commands use argument arrays and never
invoke a shell. Each proof has a bounded timeout and a content-hashed log.

## Example

```powershell
python scripts/patent_claim_tournament.py `
  --repo-root . `
  --manifest C:\private\NP28_TOURNAMENT_MANIFEST.json `
  --node-modules-root C:\path\to\checkout `
  --output-dir C:\private\claim-tournament-run
```

The output directory contains:

- `TOURNAMENT_REPORT.json` — structured claim, proof, score, and hash data;
- `TOURNAMENT_REPORT.md` — human-readable all-around report;
- `RECEIPT.json` — hashes of both reports;
- `logs/` — one content-hashed log per executed proof;
- any explicitly requested benchmark artifacts.

## Filing workflow boundary

Keep the historical as-filed packet immutable. Tournament results can support:

1. claim amendments that remain within the as-filed disclosure;
2. declarations or technical exhibits when procedurally appropriate;
3. continuation or divisional planning for already-supported subject matter;
4. a continuation-in-part or separate application for genuinely later matter;
5. the technical book's evidence and defect ledger.

The manifest and reports should never silently merge later implementations into
an earlier priority source.
