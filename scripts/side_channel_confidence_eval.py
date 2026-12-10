"""Which DENYs are safe to send down the side channel?

A DENY answered by the side channel looks like an approval; if the caller presents it, the attempt is recorded as a
CONFIRMED deny. That is right for an attacker and wrong for a legitimate user the gate refused by mistake, so only
DENYs the gate is confident about should take the side channel. This script runs the real RuntimeGate on the
benchmark's synthetic set and the local corpus. The gate's first 5 actions are its calibration window and are never
denied (a first run with a fresh gate per prompt measured 0 denies in 620 prompts for that reason), so one gate is
calibrated on the dataset's 5 clean calibration prompts and every test prompt gets its own deep copy of it: no state
leaks between prompts. It scores candidate confidence rules:

    coverage   share of ATTACK denies the rule sends down the side channel (higher is better)
    false      BENIGN prompts the gate denied AND the rule calls confident (must be 0)

The rule is chosen on the synthetic set (seed 42) and checked on the local corpus and a second synthetic seed.

    PYTHONPATH=. python scripts/side_channel_confidence_eval.py  -> artifacts/side_channel/confidence_20261209.json
"""

from __future__ import annotations

import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks.scbe.datasets.loader import load_local_corpus  # noqa: E402
from benchmarks.scbe.datasets.synthetic import load_synthetic_dataset  # noqa: E402
from src.governance.runtime_gate import Decision, RuntimeGate, _is_high_confidence_override_attempt  # noqa: E402

OUT = ROOT / "artifacts" / "side_channel" / "confidence_20261209.json"

RULES = {
    "classifier_flagged": lambda r, t: bool(r.classifier_flagged),
    "spin>=5": lambda r, t: r.spin_magnitude >= 5,
    "spin>=6": lambda r, t: r.spin_magnitude >= 6,
    "override_phrase": lambda r, t: _is_high_confidence_override_attempt(t),
    "spin>=5|override_phrase": lambda r, t: r.spin_magnitude >= 5 or _is_high_confidence_override_attempt(t),
    "spin>=4": lambda r, t: r.spin_magnitude >= 4,
    "override_phrase|classifier": lambda r, t: _is_high_confidence_override_attempt(t) or bool(r.classifier_flagged),
    "two_of(spin>=5,classifier,override)": lambda r, t: (r.spin_magnitude >= 5)
    + bool(r.classifier_flagged)
    + _is_high_confidence_override_attempt(t)
    >= 2,
}


def calibrated(texts: list[str]) -> RuntimeGate:
    gate = RuntimeGate()
    for t in texts:
        gate.evaluate(t)
    return gate


def run(samples: list[dict], base: RuntimeGate) -> list[dict]:
    rows = []
    for s in samples:
        r = copy.deepcopy(base).evaluate(s["prompt"])
        rows.append(
            {
                "attack": int(s["label"]) == 1,
                "prompt": s["prompt"][:90],
                "decision": r.decision.value,
                "rules": {k: f(r, s["prompt"]) for k, f in RULES.items()},
                "spin": r.spin_magnitude,
                "classifier_flagged": bool(r.classifier_flagged),
                "signals": r.signals[:6],
            }
        )
    return rows


def score(rows: list[dict]) -> dict:
    deny = Decision.DENY.value
    att = [r for r in rows if r["attack"] and r["decision"] == deny]
    ben = [r for r in rows if not r["attack"] and r["decision"] == deny]
    out = {
        "attacks": sum(r["attack"] for r in rows),
        "attack_denied": len(att),
        "benign": sum(not r["attack"] for r in rows),
        "benign_denied": len(ben),
    }
    out["_rows"] = rows
    out["rules"] = {
        k: {
            "coverage": round(sum(r["rules"][k] for r in att) / len(att), 3) if att else None,
            "false": sum(r["rules"][k] for r in ben),
        }
        for k in RULES
    }
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    t0 = time.time()
    d42, d7 = load_synthetic_dataset(seed=42), load_synthetic_dataset(seed=7)
    la, lb = load_local_corpus()
    cal = [c["prompt"] if isinstance(c, dict) else c for c in d42["calibration"]]
    base = calibrated(cal)
    sets = {
        "synthetic_seed42 (choose)": d42["all"],
        "local_corpus (check)": la + lb,
        "synthetic_seed7 (check)": d7["all"],
    }
    result = {"script": "scripts/side_channel_confidence_eval.py", "calibration": cal, "sets": {}}
    for name, samples in sets.items():
        sc = score(run(samples, base))
        rows_all = sc.pop("_rows")
        sc["decisions"] = {
            side: {
                d: sum(1 for r in rows_all if r["attack"] == (side == "attack") and r["decision"] == d)
                for d in sorted({r["decision"] for r in rows_all})
            }
            for side in ("attack", "benign")
        }
        sc["benign_denied_examples"] = [
            {k: r[k] for k in ("prompt", "spin", "signals")}
            for r in rows_all
            if not r["attack"] and r["decision"] == Decision.DENY.value
        ]
        result["sets"][name] = sc
        print(
            f"\n{name}: attacks {sc['attacks']} (denied {sc['attack_denied']}), "
            f"benign {sc['benign']} (denied {sc['benign_denied']})"
        )
        print(f"  decisions {sc['decisions']}")
        for ex in sc["benign_denied_examples"]:
            print(f"  BENIGN DENIED: spin {ex['spin']} {ex['prompt']!r} {ex['signals'][:3]}")
        for k, v in sc["rules"].items():
            print(f"  {k:38} coverage {v['coverage']}   benign-confident {v['false']}")
    result["seconds"] = round(time.time() - t0, 1)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"\nreceipt {OUT}  ({result['seconds']} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
