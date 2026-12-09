"""Gate: is the naive core of every claim decided in Lean?

Reads PATENT_COVERAGE.json and an axiom receipt (the "axioms" map that verify.py writes to validation.json:
theorem name -> list of axioms). Fails (exit 1) when
  - a claim of kind math, crypto or structural lists no theorem,
  - a listed theorem is not in the receipt (not compiled, misspelled, or renamed),
  - a listed theorem depends on anything beyond propext, Classical.choice, Quot.sound,
  - a status is not one of the known values,
  - an open_problem has no note saying why it cannot be decided,
  - a goal has no carrying theorem, or names a theorem missing from the receipt.
An open_problem is reported on its own line; it does not fail the gate, and it is never counted as decided.

    python -I patent_coverage.py --receipt validation.json
"""
import argparse
import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STANDARD = {"propext", "Classical.choice", "Quot.sound"}
DECIDED = {"proved", "proved_with_finding", "refuted_with_correction", "relative", "structural"}
UNDECIDABLE_HERE = {"not_mathematical", "empirical"}
OPEN = {"open_problem"}
NEEDS_THEOREM = {"math", "crypto", "structural"}


def check(ledger: dict, axioms: dict) -> tuple[list[str], dict]:
    problems, by_set = [], collections.defaultdict(collections.Counter)
    for c in ledger["claims"]:
        cid, kind, status, thms = c["id"], c["kind"], c["status"], c["theorems"]
        by_set[cid.split("-")[0]][status] += 1
        if status not in DECIDED | UNDECIDABLE_HERE | OPEN:
            problems.append(f"{cid}: unknown status {status}")
        if status in OPEN and not c.get("note"):
            problems.append(f"{cid}: open_problem needs a note saying why")
        if kind in NEEDS_THEOREM and not thms and status not in OPEN:
            problems.append(f"{cid}: kind {kind} but no theorem")
        if kind in NEEDS_THEOREM and status not in DECIDED | OPEN:
            problems.append(f"{cid}: kind {kind} must be decided, status is {status}")
        for t in thms:
            if t not in axioms:
                problems.append(f"{cid}: {t} is not in the receipt")
            elif not set(axioms[t]) <= STANDARD:
                problems.append(f"{cid}: {t} uses {sorted(set(axioms[t]) - STANDARD)}")
    for g in ledger.get("goals", []):
        if not g["carried_by"]:
            problems.append(f"goal '{g['goal']}' has no carrying theorem")
        for t in g["carried_by"] + g["threatened_by"]:
            if t not in axioms:
                problems.append(f"goal '{g['goal']}': {t} is not in the receipt")
            elif not set(axioms[t]) <= STANDARD:
                problems.append(f"goal '{g['goal']}': {t} uses {sorted(set(axioms[t]) - STANDARD)}")
    return problems, by_set


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", type=Path, default=HERE / "PATENT_COVERAGE.json")
    ap.add_argument("--receipt", type=Path, required=True)
    a = ap.parse_args()
    ledger = json.loads(a.ledger.read_text(encoding="utf-8"))
    axioms = json.loads(a.receipt.read_text(encoding="utf-8"))["axioms"]
    problems, by_set = check(ledger, axioms)
    n_math = sum(1 for c in ledger["claims"] if c["kind"] in NEEDS_THEOREM)
    n_dec = sum(1 for c in ledger["claims"] if c["kind"] in NEEDS_THEOREM and c["status"] in DECIDED)
    for s, cnt in sorted(by_set.items()):
        print(f"{s:4} " + "  ".join(f"{k} {v}" for k, v in sorted(cnt.items())))
    cited = {t for c in ledger["claims"] for t in c["theorems"]}
    print(f"mathematical claims decided: {n_dec}/{n_math} | distinct theorems cited: {len(cited)} | "
          f"all in receipt with standard axioms: {not any('receipt' in p or 'uses' in p for p in problems)}")
    print("GOALS (what the claims are for):")
    for g in ledger.get("goals", []):
        print(f"  {g['goal']:52} carried by {len(g['carried_by'])}, threatened by {len(g['threatened_by'])}: {g['state']}")
    for c in ledger["claims"]:
        if c["status"] in OPEN:
            print(f"OPEN {c['id']}: {c['note']}")
    for p in problems:
        print("FAIL", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
