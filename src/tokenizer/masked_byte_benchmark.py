"""Fairness and metric harness for the masked-byte experiment.

The harness does not contain a model and does not manufacture a quality claim.
It creates deterministic held-out cases, validates routing/work receipts, and
separates representation gain (six fixed views minus bytes) from routing gain
(six adaptive views minus six fixed views).

Three arms are the core comparison. An optional fourth arm, ``six_view_resample``,
may commit a masked position more than once, so a wrong byte can still be
repaired. It measures revision gain (resample minus fixed) at the same candidate
budget, separately from routing gain.

Every run also reports a miss split. A wrong byte is ``unresolved`` (never
committed), ``misranked`` (the target byte was inside the declared top ranks of
the candidate distribution but lost) or ``missing`` (the target byte was outside
them). A better ranking can repair a misranked byte. A missing byte needs a
better model.

The rank split cannot tell a ranking error from a byte that is random over a
small alphabet. A run may therefore attach oracle-context distributions: the
same model's prediction for each masked byte when every other masked byte is
set to its true value. With them, a wrong byte is a ``schedule_miss`` (the model
is right once its context is right, so order or revision can repair it) or a
``model_miss`` (the model is wrong even then). ``oracle_context_exact_recovery``
is the exact recovery the model reaches when every context is right.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
import random
import re
from statistics import fmean, median, stdev
from typing import Iterable, Mapping, Sequence

SCHEMA = "scbe.masked-byte-routing-benchmark.v1"


class BenchmarkContractError(ValueError):
    """A run cannot be compared without violating the benchmark contract."""


class BenchmarkArm(str, Enum):
    BYTE_BASELINE = "byte_baseline"
    SIX_VIEW_FIXED = "six_view_fixed"
    SIX_VIEW_ADAPTIVE = "six_view_adaptive"
    SIX_VIEW_RESAMPLE = "six_view_resample"


CORE_ARMS: tuple[BenchmarkArm, ...] = (
    BenchmarkArm.BYTE_BASELINE,
    BenchmarkArm.SIX_VIEW_FIXED,
    BenchmarkArm.SIX_VIEW_ADAPTIVE,
)
FOUR_ARMS: tuple[BenchmarkArm, ...] = (*CORE_ARMS, BenchmarkArm.SIX_VIEW_RESAMPLE)

# A wrong byte whose target sits at rank 2..MISS_RANK_CUTOFF of the candidate
# distribution is misranked. Past the cutoff it is missing. The cutoff is
# declared here, before any run, and every report repeats it.
MISS_RANK_CUTOFF = 8
# Two arms spend the same work when their mean candidate evaluations differ by at most 5%.
WORK_MATCH_TOLERANCE = 0.05


class MaskKind(str, Enum):
    SINGLE = "single"
    SPAN = "span"
    STRUCTURE = "structure"


@dataclass(frozen=True, slots=True)
class MaskedByteCase:
    case_id: str
    split: str
    target: bytes
    masked_positions: tuple[int, ...]
    mask_kind: MaskKind

    def __post_init__(self) -> None:
        if not self.case_id or not self.split or not self.target:
            raise BenchmarkContractError("case identity, split, and target are required")
        if not self.masked_positions:
            raise BenchmarkContractError("at least one byte must be masked")
        if tuple(sorted(set(self.masked_positions))) != self.masked_positions:
            raise BenchmarkContractError("masked positions must be sorted and unique")
        if self.masked_positions[0] < 0 or self.masked_positions[-1] >= len(self.target):
            raise BenchmarkContractError("masked position is outside the target")


@dataclass(frozen=True, slots=True)
class RoutingStep:
    step: int
    position: int
    score: float
    candidate_evaluations: int
    predicted_byte: int
    reason: str

    def __post_init__(self) -> None:
        if self.step < 0 or self.position < 0:
            raise BenchmarkContractError("step and position must be non-negative")
        if not math.isfinite(self.score):
            raise BenchmarkContractError("routing score must be finite")
        if self.candidate_evaluations < 1:
            raise BenchmarkContractError("candidate evaluations must be positive")
        if not 0 <= self.predicted_byte <= 255:
            raise BenchmarkContractError("predicted byte must be in 0..255")
        if not self.reason:
            raise BenchmarkContractError("routing reason is required")


@dataclass(frozen=True, slots=True)
class CaseObservation:
    case_id: str
    reconstruction: bytes
    candidate_distributions: tuple[tuple[float, ...], ...]
    trace: tuple[RoutingStep, ...]
    forward_passes: int
    # Optional diagnostic, one distribution per masked byte: the same model's
    # prediction for that byte when every other masked byte is set to its true
    # value. It is computed after the run, it reads the hidden target, and it is
    # never billed or used for routing. It separates a schedule miss from a
    # model miss.
    oracle_context_distributions: tuple[tuple[float, ...], ...] = ()

    def __post_init__(self) -> None:
        if not self.case_id:
            raise BenchmarkContractError("observation case_id is required")
        if self.forward_passes < 0:
            raise BenchmarkContractError("forward_passes must be non-negative")
        for distribution in (*self.candidate_distributions, *self.oracle_context_distributions):
            if len(distribution) != 256:
                raise BenchmarkContractError("each candidate distribution must contain 256 byte probabilities")
            if any(not math.isfinite(value) or value < 0.0 for value in distribution):
                raise BenchmarkContractError("candidate probabilities must be finite and non-negative")
            if not math.isclose(math.fsum(distribution), 1.0, rel_tol=1e-9, abs_tol=1e-9):
                raise BenchmarkContractError("candidate distributions must sum to one")


@dataclass(frozen=True, slots=True)
class ArmRun:
    arm: BenchmarkArm
    seed: int
    model_parameters: int
    training_updates: int
    max_candidate_evaluations: int
    observations: tuple[CaseObservation, ...]

    def __post_init__(self) -> None:
        if self.model_parameters < 1 or self.training_updates < 1:
            raise BenchmarkContractError("model parameters and training updates must be positive")
        if self.max_candidate_evaluations < 1:
            raise BenchmarkContractError("candidate budget must be positive")


def _case_id(split: str, seed: int, index: int, target: bytes, positions: Sequence[int]) -> str:
    digest = hashlib.sha256()
    digest.update(SCHEMA.encode("ascii"))
    digest.update(split.encode("utf-8"))
    digest.update(seed.to_bytes(8, "big", signed=True))
    digest.update(index.to_bytes(8, "big"))
    digest.update(target)
    for position in positions:
        digest.update(position.to_bytes(8, "big"))
    return digest.hexdigest()[:24]


def generate_structured_cases(*, split: str, seed: int, count: int) -> tuple[MaskedByteCase, ...]:
    """Generate deterministic structured records without reading model outputs."""

    if split not in {"train", "validation", "test"}:
        raise BenchmarkContractError("split must be train, validation, or test")
    if count < 1:
        raise BenchmarkContractError("count must be positive")
    domain_seed = int.from_bytes(hashlib.sha256(f"{SCHEMA}:{split}:{seed}".encode()).digest()[:8], "big")
    rng = random.Random(domain_seed)
    cases: list[MaskedByteCase] = []
    for index in range(count):
        payload = "".join(chr(rng.randrange(97, 123)) for _ in range(rng.randrange(4, 13)))
        body = {"id": index, "kind": split[0], "payload": payload}
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        checksum = hashlib.sha256(canonical).hexdigest()[:8]
        target = canonical[:-1] + f',"sum":"{checksum}"}}'.encode("ascii")
        kind = tuple(MaskKind)[index % len(MaskKind)]
        if kind is MaskKind.SINGLE:
            positions = (rng.randrange(len(target)),)
        elif kind is MaskKind.SPAN:
            width = min(4, len(target))
            start = rng.randrange(0, len(target) - width + 1)
            positions = tuple(range(start, start + width))
        else:
            structure = [offset for offset, value in enumerate(target) if value in b'{}[],:"']
            take = min(4, len(structure))
            positions = tuple(sorted(rng.sample(structure, take)))
        cases.append(
            MaskedByteCase(
                case_id=_case_id(split, seed, index, target, positions),
                split=split,
                target=target,
                masked_positions=positions,
                mask_kind=kind,
            )
        )
    return tuple(cases)


_STRUCTURED_RECORD = re.compile(rb'\{"id":(\d+),"kind":"(.)","payload":"([a-z]+)","sum":"([0-9a-f]{8})"\}')


def structured_record_byte_classes(target: bytes) -> tuple[str, ...] | None:
    """Class of every byte of a record made by ``generate_structured_cases``.

    ``template`` bytes follow from the record layout. ``id_digit`` and
    ``payload_letter`` bytes are random. ``checksum_hex`` bytes are SHA-256 of
    the record body. A learned model cannot do better than a guess on the last
    three classes. Returns None for a record with another layout.
    """

    match = _STRUCTURED_RECORD.fullmatch(target)
    if match is None:
        return None
    classes = ["template"] * len(target)
    for group, name in ((1, "id_digit"), (3, "payload_letter"), (4, "checksum_hex")):
        for index in range(match.start(group), match.end(group)):
            classes[index] = name
    return tuple(classes)


def _target_rank(distribution: Sequence[float], target: int) -> int:
    """Rank of the target byte in a candidate distribution. Rank 1 is the argmax."""

    target_probability = distribution[target]
    return 1 + sum(1 for value in distribution if value > target_probability)


def evaluate_run(
    cases: Sequence[MaskedByteCase], run: ArmRun, *, miss_rank_cutoff: int = MISS_RANK_CUTOFF
) -> dict[str, object]:
    """Validate one run and compute metrics from its auditable observations."""

    if not 2 <= miss_rank_cutoff <= 255:
        raise BenchmarkContractError("miss_rank_cutoff must be in 2..255")
    allow_revision = run.arm is BenchmarkArm.SIX_VIEW_RESAMPLE
    case_by_id = {case.case_id: case for case in cases}
    if len(case_by_id) != len(cases):
        raise BenchmarkContractError("case IDs must be unique")
    observation_by_id = {observation.case_id: observation for observation in run.observations}
    if len(observation_by_id) != len(run.observations):
        raise BenchmarkContractError("observation case IDs must be unique")
    if set(observation_by_id) != set(case_by_id):
        raise BenchmarkContractError("every run must cover exactly the same cases")

    exact: list[float] = []
    losses: list[float] = []
    work: list[int] = []
    exact_work: list[int] = []
    passes: list[int] = []
    buckets: dict[str, list[float]] = {kind.value: [] for kind in MaskKind}
    masked_bytes = 0
    wrong = {"unresolved": 0, "misranked": 0, "missing": 0}
    wrong_ranks: list[int] = []
    inexact_cases = 0
    inexact_cases_misranked_only = 0
    revision = {"recommits": 0, "changed_recommits": 0, "repaired_positions": 0, "broken_positions": 0}
    with_oracle = sum(1 for observation in run.observations if observation.oracle_context_distributions)
    if with_oracle not in (0, len(run.observations)):
        raise BenchmarkContractError("oracle-context distributions must cover every case of a run or none")
    schedule = {"schedule_miss": 0, "model_miss": 0}
    oracle_exact: list[float] = []
    template_only_exact: list[float] = []
    classified_cases = 0
    for case_id, case in case_by_id.items():
        observation = observation_by_id[case_id]
        if len(observation.reconstruction) != len(case.target):
            raise BenchmarkContractError("reconstruction length must match its target")
        if len(observation.candidate_distributions) != len(case.masked_positions):
            raise BenchmarkContractError("one candidate distribution is required per masked byte")
        # A masked byte counts as recovered only when the run committed it. A byte the
        # reconstruction holds without a commit was not paid for.
        committed = {step.position for step in observation.trace}
        recovered = {
            position: position in committed and observation.reconstruction[position] == case.target[position]
            for position in case.masked_positions
        }
        oracle_rows = observation.oracle_context_distributions
        if oracle_rows:
            if len(oracle_rows) != len(case.masked_positions):
                raise BenchmarkContractError("one oracle-context distribution is required per masked byte")
            oracle_right = [
                max(range(256), key=row.__getitem__) == case.target[position]
                for position, row in zip(case.masked_positions, oracle_rows, strict=True)
            ]
            oracle_exact.append(float(all(oracle_right)))
            for position, right in zip(case.masked_positions, oracle_right, strict=True):
                if not recovered[position]:
                    schedule["schedule_miss" if right else "model_miss"] += 1
        if observation.forward_passes < len(observation.trace):
            raise BenchmarkContractError("forward-pass count cannot be smaller than the routing trace")
        _validate_trace(case, observation, allow_revision=allow_revision)
        candidate_work = sum(step.candidate_evaluations for step in observation.trace)
        if candidate_work > run.max_candidate_evaluations:
            raise BenchmarkContractError("routing trace exceeds the declared candidate budget")
        is_exact = float(all(recovered.values()))
        exact.append(is_exact)
        if is_exact:
            exact_work.append(candidate_work)
        buckets[case.mask_kind.value].append(is_exact)
        byte_classes = structured_record_byte_classes(case.target)
        if byte_classes is not None:
            classified_cases += 1
            if all(byte_classes[position] == "template" for position in case.masked_positions):
                template_only_exact.append(is_exact)
        commits: dict[int, list[int]] = {}
        for step in observation.trace:
            commits.setdefault(step.position, []).append(step.predicted_byte)
        case_wrong_kinds: set[str] = set()
        for position, distribution in zip(case.masked_positions, observation.candidate_distributions, strict=True):
            target = case.target[position]
            target_probability = distribution[target]
            if target_probability <= 0.0:
                raise BenchmarkContractError("target byte probability must be positive for finite NLL")
            losses.append(-math.log(target_probability))
            masked_bytes += 1
            history = commits.get(position, [])
            revision["recommits"] += max(0, len(history) - 1)
            revision["changed_recommits"] += sum(1 for before, after in zip(history, history[1:]) if before != after)
            if len(history) > 1:
                if history[0] != target and history[-1] == target:
                    revision["repaired_positions"] += 1
                elif history[0] == target and history[-1] != target:
                    revision["broken_positions"] += 1
            if recovered[position]:
                continue
            if not history:
                kind = "unresolved"
            else:
                rank = _target_rank(distribution, target)
                wrong_ranks.append(rank)
                kind = "misranked" if rank <= miss_rank_cutoff else "missing"
            wrong[kind] += 1
            case_wrong_kinds.add(kind)
        if not is_exact:
            inexact_cases += 1
            if case_wrong_kinds == {"misranked"}:
                inexact_cases_misranked_only += 1
        work.append(candidate_work)
        passes.append(observation.forward_passes)

    wrong_bytes = sum(wrong.values())
    return {
        "schema": SCHEMA,
        "arm": run.arm.value,
        "seed": run.seed,
        "case_ids": sorted(case_by_id),
        "model_parameters": run.model_parameters,
        "training_updates": run.training_updates,
        "candidate_budget": run.max_candidate_evaluations,
        "exact_recovery": fmean(exact),
        "mean_target_nll": fmean(losses),
        "mean_candidate_evaluations": fmean(work),
        "mean_work_to_exact_recovery": fmean(exact_work) if exact_work else None,
        "mean_forward_passes": fmean(passes),
        "exact_by_mask_kind": {name: fmean(values) for name, values in buckets.items() if values},
        "miss_split": {
            "rank_cutoff": miss_rank_cutoff,
            "masked_bytes": masked_bytes,
            "wrong_bytes": wrong_bytes,
            "unresolved": wrong["unresolved"],
            "misranked": wrong["misranked"],
            "missing": wrong["missing"],
            "median_target_rank_of_wrong_commits": median(wrong_ranks) if wrong_ranks else None,
            "inexact_cases": inexact_cases,
            "inexact_cases_misranked_only": inexact_cases_misranked_only,
        },
        "revision": dict(revision),
        # Cases whose masked bytes all follow from the record template. The other
        # cases hold a random or SHA-256 byte and bound exact recovery from above.
        # None when no case has the layout of generate_structured_cases.
        "template_only": (
            {
                "cases": len(template_only_exact),
                "share_of_cases": len(template_only_exact) / classified_cases,
                "exact_recovery": fmean(template_only_exact) if template_only_exact else None,
            }
            if classified_cases
            else None
        ),
        # None when the run carries no oracle-context distributions.
        "schedule_split": (
            {
                "schedule_miss": schedule["schedule_miss"],
                "model_miss": schedule["model_miss"],
                "oracle_context_exact_recovery": fmean(oracle_exact),
            }
            if oracle_exact
            else None
        ),
    }


def _validate_trace(case: MaskedByteCase, observation: CaseObservation, *, allow_revision: bool = False) -> None:
    positions = [step.position for step in observation.trace]
    if [step.step for step in observation.trace] != list(range(len(observation.trace))):
        raise BenchmarkContractError("routing steps must be contiguous from zero")
    if not allow_revision and len(set(positions)) != len(positions):
        raise BenchmarkContractError("a masked position may be committed at most once")
    if not set(positions) <= set(case.masked_positions):
        raise BenchmarkContractError("routing trace may select only masked positions")
    distribution_by_position = dict(zip(case.masked_positions, observation.candidate_distributions, strict=True))
    # The last commit at a position is the one that stands. Earlier commits of a
    # revising arm are billed as work but cannot be checked against the final
    # candidate distribution.
    final_step = {step.position: step for step in observation.trace}
    for step in final_step.values():
        if observation.reconstruction[step.position] != step.predicted_byte:
            raise BenchmarkContractError("trace prediction must match the submitted reconstruction")
        distribution = distribution_by_position[step.position]
        predicted = max(range(256), key=distribution.__getitem__)
        if predicted != step.predicted_byte:
            raise BenchmarkContractError("trace prediction must be the candidate-distribution argmax")


def _compare(
    cases: Sequence[MaskedByteCase],
    runs: Iterable[ArmRun],
    arms: tuple[BenchmarkArm, ...],
    parameter_tolerance: float,
) -> tuple[int, list[dict[str, object]], dict[BenchmarkArm, list[float]], dict[BenchmarkArm, list[float]]]:
    if not 0.0 <= parameter_tolerance <= 1.0:
        raise BenchmarkContractError("parameter_tolerance must be in [0, 1]")
    by_seed: dict[int, dict[BenchmarkArm, ArmRun]] = {}
    for run in runs:
        seed_runs = by_seed.setdefault(run.seed, {})
        if run.arm in seed_runs:
            raise BenchmarkContractError("each seed may contain only one run per arm")
        seed_runs[run.arm] = run
    if len(by_seed) < 3:
        raise BenchmarkContractError("at least three matched seeds are required")

    count_word = {3: "three", 4: "four"}[len(arms)]
    per_run: list[dict[str, object]] = []
    scores: dict[BenchmarkArm, list[float]] = {arm: [] for arm in arms}
    work: dict[BenchmarkArm, list[float]] = {arm: [] for arm in arms}
    for seed, seed_runs in sorted(by_seed.items()):
        if set(seed_runs) != set(arms):
            if set(arms) < set(seed_runs):
                raise BenchmarkContractError(f"seed {seed} contains an arm this comparison does not accept")
            raise BenchmarkContractError(f"seed {seed} does not contain all {count_word} arms")
        parameters = [run.model_parameters for run in seed_runs.values()]
        if (max(parameters) - min(parameters)) / max(parameters) > parameter_tolerance:
            raise BenchmarkContractError("model parameter counts are not matched")
        if len({run.training_updates for run in seed_runs.values()}) != 1:
            raise BenchmarkContractError("training update counts are not matched")
        fixed = seed_runs[BenchmarkArm.SIX_VIEW_FIXED]
        adaptive = seed_runs[BenchmarkArm.SIX_VIEW_ADAPTIVE]
        if fixed.max_candidate_evaluations != adaptive.max_candidate_evaluations:
            raise BenchmarkContractError("fixed and adaptive candidate budgets are not matched")
        if BenchmarkArm.SIX_VIEW_RESAMPLE in arms:
            resample = seed_runs[BenchmarkArm.SIX_VIEW_RESAMPLE]
            if fixed.max_candidate_evaluations != resample.max_candidate_evaluations:
                raise BenchmarkContractError("fixed and resample candidate budgets are not matched")
        for arm in arms:
            metrics = evaluate_run(cases, seed_runs[arm])
            per_run.append(metrics)
            scores[arm].append(float(metrics["exact_recovery"]))
            work[arm].append(float(metrics["mean_candidate_evaluations"]))
    return len(by_seed), per_run, scores, work


def compare_three_arms(
    cases: Sequence[MaskedByteCase], runs: Iterable[ArmRun], *, parameter_tolerance: float = 0.01
) -> dict[str, object]:
    """Compare matched multi-seed runs without blending representation and routing gains."""

    seed_count, per_run, scores, work = _compare(cases, runs, CORE_ARMS, parameter_tolerance)

    def gain(candidate: BenchmarkArm, control: BenchmarkArm) -> dict[str, object]:
        return _gain(scores[candidate], scores[control], work=(work[candidate], work[control]))

    return {
        "schema": SCHEMA,
        "seed_count": seed_count,
        "runs": per_run,
        "representation_gain": gain(BenchmarkArm.SIX_VIEW_FIXED, BenchmarkArm.BYTE_BASELINE),
        "routing_gain": gain(BenchmarkArm.SIX_VIEW_ADAPTIVE, BenchmarkArm.SIX_VIEW_FIXED),
    }


def compare_four_arms(
    cases: Sequence[MaskedByteCase], runs: Iterable[ArmRun], *, parameter_tolerance: float = 0.01
) -> dict[str, object]:
    """The three-arm comparison plus the resample arm.

    ``revision_gain`` is resample minus fixed: what the freedom to commit a byte
    again buys under the same budget ceiling. ``routing_minus_revision`` is
    adaptive minus resample: which of the two buys more.

    The budget is a ceiling. The arms can spend different work under it, so each
    gain carries ``work_ratio`` and ``work_matched``. A gain between arms that
    spend different work needs a control that spends the same work.
    """

    seed_count, per_run, scores, work = _compare(cases, runs, FOUR_ARMS, parameter_tolerance)

    def gain(candidate: BenchmarkArm, control: BenchmarkArm) -> dict[str, object]:
        return _gain(scores[candidate], scores[control], work=(work[candidate], work[control]))

    return {
        "schema": SCHEMA,
        "seed_count": seed_count,
        "runs": per_run,
        "representation_gain": gain(BenchmarkArm.SIX_VIEW_FIXED, BenchmarkArm.BYTE_BASELINE),
        "routing_gain": gain(BenchmarkArm.SIX_VIEW_ADAPTIVE, BenchmarkArm.SIX_VIEW_FIXED),
        "revision_gain": gain(BenchmarkArm.SIX_VIEW_RESAMPLE, BenchmarkArm.SIX_VIEW_FIXED),
        "routing_minus_revision": gain(BenchmarkArm.SIX_VIEW_ADAPTIVE, BenchmarkArm.SIX_VIEW_RESAMPLE),
    }


def _gain(
    candidate: Sequence[float],
    control: Sequence[float],
    *,
    work: tuple[Sequence[float], Sequence[float]] | None = None,
) -> dict[str, object]:
    """Gain of ``candidate`` over ``control``. ``work`` is their candidate evaluations per case, by seed."""

    delta = fmean(candidate) - fmean(control)
    pooled_sd = math.sqrt((stdev(candidate) ** 2 + stdev(control) ** 2) / 2.0)
    threshold = 2.0 * pooled_sd
    # Seeds are matched across arms, so the per-seed differences are shown as a
    # diagnostic. The decision rule stays the pooled one declared in the spec.
    per_seed = [after - before for after, before in zip(candidate, control, strict=True)]
    result: dict[str, object] = {
        "exact_recovery_delta": delta,
        "pooled_sd": pooled_sd,
        "required_delta": threshold,
        "powered_positive_result": delta > threshold,
        "per_seed_delta": per_seed,
        "seeds_with_positive_delta": sum(1 for value in per_seed if value > 0.0),
    }
    if work is not None:
        candidate_work, control_work = fmean(work[0]), fmean(work[1])
        ratio = candidate_work / control_work if control_work else None
        result["mean_candidate_evaluations"] = {"candidate": candidate_work, "control": control_work}
        result["work_ratio"] = ratio
        # "powered_positive_result" is a statement about seeds. It does not say that
        # the two arms spent the same work.
        result["work_matched"] = ratio is not None and abs(ratio - 1.0) <= WORK_MATCH_TOLERANCE
    return result


def report_json(report: Mapping[str, object]) -> str:
    return json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
