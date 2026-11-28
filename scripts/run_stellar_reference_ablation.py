"""Run the registered stellar-reference ablation and write a compact receipt."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from dataclasses import asdict
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from src.symphonic_cipher.audio import StellarReferenceAblation  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Path for the JSON result receipt.",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=[3, 11, 29, 47, 71],
        help="Distinct nonnegative experiment seeds.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    experiment = StellarReferenceAblation()
    result = experiment.run(args.seeds)
    payload = {
        "schema": "scbe.stellar-reference-ablation.result.v1",
        "compute_target": {
            "kind": "local-cpu",
            "platform": platform.platform(),
            "python": platform.python_version(),
        },
        "registered_question": (
            "Does a stellar-derived carrier beat exact ordinary tuning on fixed, "
            "independently specified modal banks at equal command effort?"
        ),
        "configuration": asdict(experiment.config),
        "result": result.to_dict(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(args.output)
    print(json.dumps(payload["result"]["gate"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
