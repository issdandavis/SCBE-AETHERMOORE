"""Reference run of the masked-byte benchmark with a count model.

There is no neural model here. A back-off byte context model is fitted on the
train split and fills the masked bytes of the held-out test split under the
schedules of arms B, C and D and under two controls. The run exists to answer
three questions with numbers:

1. What exact recovery can any schedule reach on the generated cases?
2. Do the adaptive order (arm C) or the resample schedule (arm D) beat the
   fixed order (arm B) under the same budget ceiling, and does arm C beat a
   control that spends the same work?
3. Are the wrong bytes schedule misses or model misses?

Controls for arm C:

    fixed outside-in   another fixed order, one evaluation per byte like arm B
    random pick        looks at every unresolved byte like arm C and commits one
                       at random: the same work as arm C without its choice

The six views are bijective relabels of one byte. A count table is the same
table under each relabel, so this script runs one schedule for arm A and arm B.
The representation gain of this run is zero by construction. It says nothing
about a neural model.

    python scripts/benchmark/masked_byte_reference_run.py --out report.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.tokenizer.masked_byte_benchmark import (  # noqa: E402
    ArmRun,
    BenchmarkArm,
    CaseObservation,
    MaskedByteCase,
    RoutingStep,
    _gain,
    compare_four_arms,
    evaluate_run,
    generate_structured_cases,
    structured_record_byte_classes,
)

BOS, EOS = 256, 257
MAX_CONTEXT = 3
JOINT_LEVELS = ((3, 3), (2, 2), (1, 1))
SMOOTHING = 0.5
# 4 + 3 + 2 + 1: what the adaptive arm needs to look at every unresolved byte of a four-byte mask.
BUDGET = 10


def _argmax(row: Sequence[float]) -> int:
    return max(range(256), key=row.__getitem__)


class ContextModel:
    """Byte counts given up to three known bytes on each side, with back-off."""

    def __init__(self, records: Sequence[bytes]) -> None:
        unigram = [0] * 256
        self.left = {k: defaultdict(lambda: defaultdict(int)) for k in range(1, MAX_CONTEXT + 1)}
        self.right = {k: defaultdict(lambda: defaultdict(int)) for k in range(1, MAX_CONTEXT + 1)}
        self.joint = {level: defaultdict(lambda: defaultdict(int)) for level in JOINT_LEVELS}
        for record in records:
            padded = [BOS] * MAX_CONTEXT + list(record) + [EOS] * MAX_CONTEXT
            for index, byte in enumerate(record):
                at = index + MAX_CONTEXT
                unigram[byte] += 1
                for k in range(1, MAX_CONTEXT + 1):
                    self.left[k][tuple(padded[at - k : at])][byte] += 1
                    self.right[k][tuple(padded[at + 1 : at + 1 + k])][byte] += 1
                for k_left, k_right in JOINT_LEVELS:
                    key = (tuple(padded[at - k_left : at]), tuple(padded[at + 1 : at + 1 + k_right]))
                    self.joint[(k_left, k_right)][key][byte] += 1
        total = sum(unigram)
        # Mixed with uniform so that every byte keeps a positive probability.
        self.prior = [0.99 * count / total + 0.01 / 256 for count in unigram]
        tables = [*self.left.values(), *self.right.values(), *self.joint.values()]
        self.parameters = 256 + sum(len(counts) for table in tables for counts in table.values())
        self.records = len(records)

    def _smooth(self, counts: dict[int, int]) -> list[float]:
        total = sum(counts.values())
        row = [SMOOTHING * value / (total + SMOOTHING) for value in self.prior]
        for byte, count in counts.items():
            row[byte] += count / (total + SMOOTHING)
        return row

    @staticmethod
    def _known_run(known: dict[int, int], position: int, step: int, length: int) -> tuple[int, ...]:
        run: list[int] = []
        index = position + step
        while len(run) < MAX_CONTEXT:
            if index < 0:
                run.append(BOS)
            elif index >= length:
                run.append(EOS)
            elif index in known:
                run.append(known[index])
            else:
                break
            index += step
        return tuple(reversed(run)) if step < 0 else tuple(run)

    def predict(self, length: int, known: dict[int, int], position: int) -> tuple[float, ...]:
        left = self._known_run(known, position, -1, length)
        right = self._known_run(known, position, 1, length)
        row: list[float] | None = None
        for k_left, k_right in JOINT_LEVELS:
            if len(left) >= k_left and len(right) >= k_right:
                counts = self.joint[(k_left, k_right)].get((left[-k_left:], right[:k_right]))
                if counts:
                    row = self._smooth(counts)
                    break
        if row is None:
            left_counts = next(
                (counts for k in range(min(len(left), MAX_CONTEXT), 0, -1) if (counts := self.left[k].get(left[-k:]))),
                None,
            )
            right_counts = next(
                (
                    counts
                    for k in range(min(len(right), MAX_CONTEXT), 0, -1)
                    if (counts := self.right[k].get(right[:k]))
                ),
                None,
            )
            if left_counts and right_counts:
                row = [
                    a * b / prior
                    for a, b, prior in zip(self._smooth(left_counts), self._smooth(right_counts), self.prior)
                ]
            elif left_counts:
                row = self._smooth(left_counts)
            elif right_counts:
                row = self._smooth(right_counts)
            else:
                row = list(self.prior)
        total = math.fsum(row)
        return tuple(value / total for value in row)


def _visible(case: MaskedByteCase) -> dict[int, int]:
    masked = set(case.masked_positions)
    return {index: byte for index, byte in enumerate(case.target) if index not in masked}


def _observation(
    model: ContextModel,
    case: MaskedByteCase,
    known: dict[int, int],
    rows: dict[int, tuple[float, ...]],
    trace: list[RoutingStep],
) -> CaseObservation:
    reconstruction = bytearray(case.target)
    for position in case.masked_positions:
        reconstruction[position] = known[position]
    truth = dict(enumerate(case.target))
    oracle = tuple(model.predict(len(case.target), truth, position) for position in case.masked_positions)
    return CaseObservation(
        case_id=case.case_id,
        reconstruction=bytes(reconstruction),
        candidate_distributions=tuple(rows[position] for position in case.masked_positions),
        trace=tuple(trace),
        forward_passes=sum(step.candidate_evaluations for step in trace),
        oracle_context_distributions=oracle,
    )


def _fixed_sweep(
    model: ContextModel, case: MaskedByteCase, known, rows, trace, order=None, reason="fixed left-to-right order"
) -> None:
    for position in order or case.masked_positions:
        row = model.predict(len(case.target), known, position)
        byte = _argmax(row)
        known[position] = byte
        rows[position] = row
        trace.append(RoutingStep(len(trace), position, row[byte], 1, byte, reason))


def run_fixed(model: ContextModel, case: MaskedByteCase) -> CaseObservation:
    known, rows, trace = _visible(case), {}, []
    _fixed_sweep(model, case, known, rows, trace)
    return _observation(model, case, known, rows, trace)


def outside_in(positions: Sequence[int]) -> list[int]:
    """First, last, second, second to last, and so on."""

    order: list[int] = []
    low, high = 0, len(positions) - 1
    while low <= high:
        order.append(positions[low])
        if high != low:
            order.append(positions[high])
        low, high = low + 1, high - 1
    return order


def run_fixed_outside_in(model: ContextModel, case: MaskedByteCase) -> CaseObservation:
    """Control for arm C: a fixed order that costs one evaluation per byte, like arm B.

    It separates the gain of choosing the order per case from the gain of not
    going left to right.
    """

    known, rows, trace = _visible(case), {}, []
    _fixed_sweep(model, case, known, rows, trace, outside_in(case.masked_positions), "fixed outside-in order")
    return _observation(model, case, known, rows, trace)


def run_adaptive(model: ContextModel, case: MaskedByteCase) -> CaseObservation:
    known, rows, trace = _visible(case), {}, []
    unresolved = list(case.masked_positions)
    while unresolved:
        scored = [(position, model.predict(len(case.target), known, position)) for position in unresolved]
        position, row = max(scored, key=lambda item: max(item[1]))
        byte = _argmax(row)
        known[position] = byte
        rows[position] = row
        reason = "highest top-candidate probability among unresolved positions"
        trace.append(RoutingStep(len(trace), position, row[byte], len(unresolved), byte, reason))
        unresolved.remove(position)
    return _observation(model, case, known, rows, trace)


def run_random_pick(model: ContextModel, case: MaskedByteCase, seed: int) -> CaseObservation:
    """Control for arm C at the same work: look at every unresolved byte, commit one at random.

    The difference between arm C and this control is the choice of the byte and nothing else.
    """

    rng = random.Random(f"{seed}:{case.case_id}")
    known, rows, trace = _visible(case), {}, []
    unresolved = list(case.masked_positions)
    while unresolved:
        scored = {position: model.predict(len(case.target), known, position) for position in unresolved}
        position = rng.choice(unresolved)
        row = scored[position]
        byte = _argmax(row)
        known[position] = byte
        rows[position] = row
        reason = "random unresolved position, same evaluations as the adaptive arm"
        trace.append(RoutingStep(len(trace), position, row[byte], len(unresolved), byte, reason))
        unresolved.remove(position)
    return _observation(model, case, known, rows, trace)


def run_resample(model: ContextModel, case: MaskedByteCase) -> CaseObservation:
    known, rows, trace = _visible(case), {}, []
    _fixed_sweep(model, case, known, rows, trace)
    spent = len(trace)
    changed = len(case.masked_positions) > 1
    while changed and spent < BUDGET:
        changed = False
        for position in case.masked_positions:
            if spent >= BUDGET:
                break
            row = model.predict(len(case.target), known, position)
            byte = _argmax(row)
            spent += 1
            changed = changed or byte != known[position]
            known[position] = byte
            rows[position] = row
            trace.append(RoutingStep(len(trace), position, row[byte], 1, byte, "resample with the other commits known"))
    return _observation(model, case, known, rows, trace)


SCHEDULES = {
    BenchmarkArm.BYTE_BASELINE: run_fixed,
    BenchmarkArm.SIX_VIEW_FIXED: run_fixed,
    BenchmarkArm.SIX_VIEW_ADAPTIVE: run_adaptive,
    BenchmarkArm.SIX_VIEW_RESAMPLE: run_resample,
}


def generator_ceiling(cases: Sequence[MaskedByteCase]) -> dict[str, object]:
    """Share of cases whose masked bytes all follow from the template.

    A payload letter and an id digit are random. A checksum digit is SHA-256 of
    the record body. No model can do better than a guess on those bytes.
    """

    by_kind: dict[str, list[float]] = defaultdict(list)
    masked_by_class: dict[str, int] = defaultdict(int)
    for case in cases:
        classes = structured_record_byte_classes(case.target)
        if classes is None:
            raise ValueError("record does not match the generator template")
        masked = [classes[position] for position in case.masked_positions]
        for name in masked:
            masked_by_class[name] += 1
        by_kind[case.mask_kind.value].append(float(all(name == "template" for name in masked)))
    every = [value for values in by_kind.values() for value in values]
    return {
        "cases": len(cases),
        "share_fully_template": fmean(every),
        "share_fully_template_by_mask_kind": {kind: fmean(values) for kind, values in sorted(by_kind.items())},
        "masked_bytes_by_class": dict(sorted(masked_by_class.items())),
    }


def _mean_or_none(values) -> float | None:
    kept = [value for value in values if value is not None]
    return fmean(kept) if kept else None


def _control_report(
    order: str, rows: list[dict[str, object]], fixed: dict[str, object], adaptive: dict[str, object]
) -> dict[str, object]:
    """One control schedule against arm B and against arm C, with the work each one spent."""

    scores = [float(row["exact_recovery"]) for row in rows]
    work = [float(row["mean_candidate_evaluations"]) for row in rows]
    return {
        "order": order,
        "exact_recovery_by_seed": scores,
        "exact_recovery_mean": fmean(scores),
        "mean_candidate_evaluations": fmean(work),
        "template_only_exact_recovery_mean": _mean_or_none(row["template_only"]["exact_recovery"] for row in rows),
        "schedule_miss": sum(row["schedule_split"]["schedule_miss"] for row in rows),
        "model_miss": sum(row["schedule_split"]["model_miss"] for row in rows),
        "control_minus_fixed": _gain(
            scores, fixed["exact_recovery_by_seed"], work=(work, fixed["candidate_evaluations_by_seed"])
        ),
        "adaptive_minus_control": _gain(
            adaptive["exact_recovery_by_seed"], scores, work=(adaptive["candidate_evaluations_by_seed"], work)
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=int, default=5, help="number of train seeds (at least 3)")
    parser.add_argument("--train-records", type=int, default=2000)
    parser.add_argument("--test-cases", type=int, default=3000)
    parser.add_argument("--test-seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.seeds < 3:
        parser.error("--seeds must be at least 3")
    if args.train_records < 1 or args.test_cases < 1:
        parser.error("--train-records and --test-cases must be positive")

    cases = generate_structured_cases(split="test", seed=args.test_seed, count=args.test_cases)
    test_targets = {case.target for case in cases}
    runs: list[ArmRun] = []
    train_overlap: dict[int, int] = {}
    control_rows: dict[str, list[dict[str, object]]] = {"fixed_outside_in": [], "random_pick": []}
    for seed in range(1, args.seeds + 1):
        records = [
            case.target for case in generate_structured_cases(split="train", seed=seed, count=args.train_records)
        ]
        train_overlap[seed] = len(test_targets & set(records))
        if train_overlap[seed]:
            # A test record that is also a train record is not held out.
            print(f"train seed {seed}: {train_overlap[seed]} test records are also train records", file=sys.stderr)
            return 2
        model = ContextModel(records)
        controls = {
            "fixed_outside_in": tuple(run_fixed_outside_in(model, case) for case in cases),
            "random_pick": tuple(run_random_pick(model, case, seed) for case in cases),
        }
        for name, observations in controls.items():
            control_rows[name].append(
                evaluate_run(
                    cases,
                    ArmRun(
                        arm=BenchmarkArm.SIX_VIEW_FIXED,
                        seed=seed,
                        model_parameters=model.parameters,
                        training_updates=model.records,
                        max_candidate_evaluations=BUDGET,
                        observations=observations,
                    ),
                )
            )
        for arm, schedule in SCHEDULES.items():
            runs.append(
                ArmRun(
                    arm=arm,
                    seed=seed,
                    model_parameters=model.parameters,
                    training_updates=model.records,
                    max_candidate_evaluations=BUDGET,
                    observations=tuple(schedule(model, case) for case in cases),
                )
            )
        print(f"  seed {seed}: {model.parameters} count cells", file=sys.stderr, flush=True)

    comparison = compare_four_arms(cases, runs)
    per_arm: dict[str, dict[str, object]] = {}
    for arm in BenchmarkArm:
        rows = [row for row in comparison["runs"] if row["arm"] == arm.value]
        kinds = sorted(rows[0]["exact_by_mask_kind"])
        per_arm[arm.value] = {
            "exact_recovery_by_seed": [row["exact_recovery"] for row in rows],
            "exact_recovery_mean": fmean(row["exact_recovery"] for row in rows),
            "exact_by_mask_kind_mean": {kind: fmean(row["exact_by_mask_kind"][kind] for row in rows) for kind in kinds},
            "candidate_evaluations_by_seed": [row["mean_candidate_evaluations"] for row in rows],
            "mean_candidate_evaluations": fmean(row["mean_candidate_evaluations"] for row in rows),
            "template_only_exact_recovery_mean": _mean_or_none(row["template_only"]["exact_recovery"] for row in rows),
            "oracle_context_exact_recovery_mean": fmean(
                row["schedule_split"]["oracle_context_exact_recovery"] for row in rows
            ),
            "wrong_bytes": sum(row["miss_split"]["wrong_bytes"] for row in rows),
            "schedule_miss": sum(row["schedule_split"]["schedule_miss"] for row in rows),
            "model_miss": sum(row["schedule_split"]["model_miss"] for row in rows),
            "rank_misranked": sum(row["miss_split"]["misranked"] for row in rows),
            "rank_missing": sum(row["miss_split"]["missing"] for row in rows),
            "repaired_positions": sum(row["revision"]["repaired_positions"] for row in rows),
            "broken_positions": sum(row["revision"]["broken_positions"] for row in rows),
        }
    fixed = per_arm[BenchmarkArm.SIX_VIEW_FIXED.value]
    adaptive = per_arm[BenchmarkArm.SIX_VIEW_ADAPTIVE.value]
    orders = {
        "fixed_outside_in": "fixed outside-in, one evaluation per masked byte",
        "random_pick": "random unresolved byte, every unresolved byte evaluated at each step like arm C",
    }
    report = {
        "schema": "scbe.masked-byte-reference-run.v2",
        "controls": {name: _control_report(orders[name], rows, fixed, adaptive) for name, rows in control_rows.items()},
        "model": "back-off byte context counts, up to 3 known bytes on each side",
        "note": "arm B equals arm A by construction for a count model; representation gain is not measured here",
        "seeds": args.seeds,
        "train_records_per_seed": args.train_records,
        "test_cases": args.test_cases,
        "test_seed": args.test_seed,
        "candidate_budget": BUDGET,
        "test_targets_also_in_train_by_seed": train_overlap,
        "generator_ceiling": generator_ceiling(cases),
        "per_arm": per_arm,
        "gains": {
            name: comparison[name]
            for name in ("representation_gain", "routing_gain", "revision_gain", "routing_minus_revision")
        },
    }
    text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
