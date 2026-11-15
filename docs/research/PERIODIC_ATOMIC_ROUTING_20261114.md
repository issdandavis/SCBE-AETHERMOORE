# Periodic atomic routing

Date: 14 November 2026

## Outcome

The atomic side now resolves all 118 physical element identities while leaving
the existing seven-class linguistic chemistry lattice unchanged.  The two
planes have different jobs:

- the linguistic plane maps token roles such as action, entity, relation, and
  negation;
- the physical plane maps atomic number, symbol/name, period, group placement,
  block, display atomic weight, and a reference mass number;
- the six KO/AV/RU/CA/UM/DR values are deterministic routing coordinates
  derived from the physical row.  They are not extra Shannon information and
  are not a chemical-property predictor.

`periodic_identity.py`, when present in a newer integration branch, remains the
identity-only authority.  `periodic_table.py` validates against it and adds the
NIST display-weight/reference-mass fields needed by dimensional accounting.
The existing layout convention keeps La/Ac as group-3 d-block anchors and
marks Ce--Lu and Th--Lr as the f-block spans; this is an address convention,
not a claim that every group-3 presentation question is universally settled.

## Review-not-close behavior

Every chemistry-shaped lookup returns a disposition:

- `RESOLVED`: an element or formula was fully identified;
- `REVIEW`: the output retains known fragments, unknown fragments, parser
  diagnostics, and a next action;
- `NOT_APPLICABLE`: the token is ordinary non-chemistry input.

A `REVIEW` row cannot authorize chemistry execution or promotion, but it is
still an information-bearing result.  Optional workflow-unit construction uses
the same pattern: exceptions are surfaced as a bounded review record instead
of silently erasing the failure.

Material recognition now also requires complete periodic resolution.  This
prevents language/action tokens such as `Run`, `Can`, and `Map` from leaking
into atomic review, and prevents an acronym such as `GPU` from being treated as
the material pair phosphorus/uranium.  Ambiguous chemistry-shaped input still
survives as `REVIEW`; it simply does not gain material-lane authority.

Formula symbol order is retained in the routing packet (`FeCl` remains
`[Fe, Cl]`).  Dimensional totals may be commutative, but the token path and its
provenance are not silently reordered.

## Competition boundary

This map can organize the atomic/semantic lanes of the DFTHC-SOS search, but it
does not change the Google VQCC score by itself.  A score improvement requires
lower verified circuit/factorization cost while preserving every official
constraint.  Token lanes propose and explain candidates; the unchanged
official verifier remains the authority.

The live competition bridge is
`C:/dev/kaggle-ops/competitions/google-vqcc-2026/tools/chemistry_six_lane_controller.py`.
It currently reads the identity-only manifest from
`C:/Users/issda/SCBE-AETHERMOORE/python/scbe/periodic_identity.py`, emits all
118 atomic addresses plus Fe/Mo/S task addresses, and routes missing catalog
evidence to `REVIEW` without hiding the candidate.

## Evidence

- Source: NIST SP 966, June 2024 periodic table.  Parenthesized values are the
  mass number of the longest-lived isotope.
- Coverage: contiguous atomic numbers 1 through 118, unique symbols and names.
- Routing: six bounded values and six trits for every element.
- Dimensional accounting: all 118 symbols are accepted.
- Failure behavior: a token such as `NaXx2` returns `REVIEW`, preserves `Na`,
  identifies `Xx`, and supplies a next action.

The expanded chemistry/token regression surface passed `157` tests with `2`
environment-dependent skips after integration; Ruff also passed every touched
Python file.  A final cross-branch identity-compatibility probe covered all 118
rows, followed by a 32-test dependent-surface rerun.  No model-weight or
competition promotion is claimed by this representation-only change.

The later lane-separation audit ran the full directly dependent surface again:
`110 passed, 4 skipped`.  It caught and repaired one formula-order regression;
the focused post-repair suite passed `18/18`, and Ruff passed the touched files.

## Primary files

- `python/scbe/periodic_table.py`
- `python/scbe/atomic_tokenization.py`
- `python/scbe/chemistry_dimensions.py`
- `python/scbe/token_lookup.py`
- `python/scbe/cube_faces.py`
- `src/tokenizer/atomic_workflow_units.py`
- `tests/test_periodic_table.py`
