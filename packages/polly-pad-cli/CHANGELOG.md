# Changelog

## Unreleased

## 0.2.3 - 2026-12-05

- Correct the audit documentation to state the exact guarantee: the local,
  unkeyed hash chain detects broken links, partial edits, and accidental
  corruption, but does not prevent a full-workspace writer from rebuilding the
  ledger and recomputing its hashes.

## 0.2.2 - 2026-12-05

- Make snapshots recoverable: each new snapshot contains the pad, runs, a
  validated audit ledger, and a content hash.
- Add `polly snapshot list`, `show`, and guarded `restore` commands.
- Preserve the current pad, runs, and raw audit ledger under
  `.polly/recovery/` before every confirmed restore.
- Validate complete pad/run/audit schemas before recovery creation and bound
  snapshot bytes, nesting depth, collection counts, and string sizes.

## 0.2.1 - 2026-12-05

- Preserve recipe text that follows boolean flags, including the documented
  `polly run plan --dry-run "task"` ordering.
- Parse value-taking short flags such as `-f` and `-t` consistently with their
  long forms.
- Replace repository-only Python router discovery with package-native
  Cerebras, Groq, and HuggingFace routing so installed copies cannot execute a
  consumer project's lookalike script.
- Add a clean-tarball consumer gate that installs the exact packed artifact and
  verifies its version, help, and doctor commands before publication.

## 0.2.0

- Add governed task submission, status, and wait commands.
- Persist remote task IDs and fail-closed evidence dispositions in the pad.
- Add owned-network URL enforcement and strict non-promotion validation.

## 0.1.0

- Initial governed terminal workpad release.
