from dataclasses import replace

import pytest

from src.tokenizer.masked_byte_benchmark import (
    ArmRun,
    BenchmarkArm,
    BenchmarkContractError,
    CaseObservation,
    RoutingStep,
    compare_four_arms,
    compare_three_arms,
    evaluate_run,
    generate_structured_cases,
    report_json,
    structured_record_byte_classes,
)


def _observation(case, *, exact: bool = True, extra_work: int = 0) -> CaseObservation:
    reconstruction = bytearray(case.target)
    if not exact:
        reconstruction[case.masked_positions[0]] ^= 1
    distributions = []
    for position in case.masked_positions:
        predicted = reconstruction[position]
        target = case.target[position]
        row = [0.1 / 254.0] * 256
        if predicted == target:
            row = [0.1 / 255.0] * 256
            row[target] = 0.9
        else:
            row[predicted] = 0.7
            row[target] = 0.2
        distributions.append(tuple(row))
    trace = tuple(
        RoutingStep(
            step=step,
            position=position,
            score=1.0 / (step + 1),
            candidate_evaluations=1 + (extra_work if step == 0 else 0),
            predicted_byte=reconstruction[position],
            reason="declared uncertainty order",
        )
        for step, position in enumerate(case.masked_positions)
    )
    return CaseObservation(
        case_id=case.case_id,
        reconstruction=bytes(reconstruction),
        candidate_distributions=tuple(distributions),
        trace=trace,
        forward_passes=len(trace),
    )


def _run(cases, arm: BenchmarkArm, seed: int, *, exact: bool = True) -> ArmRun:
    return ArmRun(
        arm=arm,
        seed=seed,
        model_parameters=10_000,
        training_updates=100,
        max_candidate_evaluations=32,
        observations=tuple(_observation(case, exact=exact) for case in cases),
    )


def test_structured_cases_are_replayable_and_split_disjoint() -> None:
    first = generate_structured_cases(split="test", seed=7, count=9)
    second = generate_structured_cases(split="test", seed=7, count=9)
    train = generate_structured_cases(split="train", seed=7, count=9)

    assert first == second
    assert {case.case_id for case in first}.isdisjoint(case.case_id for case in train)
    assert {case.mask_kind.value for case in first} == {"single", "span", "structure"}


def test_evaluate_run_recomputes_exactness_and_work() -> None:
    cases = generate_structured_cases(split="test", seed=11, count=3)
    run = _run(cases, BenchmarkArm.BYTE_BASELINE, 1, exact=True)

    report = evaluate_run(cases, run)

    assert report["exact_recovery"] == 1.0
    assert report["mean_candidate_evaluations"] >= 1.0
    assert report["mean_work_to_exact_recovery"] == report["mean_candidate_evaluations"]
    assert report["mean_target_nll"] > 0.0
    assert '"schema": "scbe.masked-byte-routing-benchmark.v1"' in report_json(report)


def test_evaluator_rejects_unreported_budget_overrun() -> None:
    cases = generate_structured_cases(split="test", seed=13, count=1)
    observation = _observation(cases[0], extra_work=100)
    run = ArmRun(
        arm=BenchmarkArm.SIX_VIEW_ADAPTIVE,
        seed=1,
        model_parameters=100,
        training_updates=10,
        max_candidate_evaluations=4,
        observations=(observation,),
    )

    with pytest.raises(BenchmarkContractError, match="candidate budget"):
        evaluate_run(cases, run)


def test_evaluator_rejects_trace_that_disagrees_with_reconstruction() -> None:
    cases = generate_structured_cases(split="test", seed=17, count=1)
    observation = _observation(cases[0])
    bad_step = replace(observation.trace[0], predicted_byte=observation.trace[0].predicted_byte ^ 1)
    bad = replace(observation, trace=(bad_step, *observation.trace[1:]))
    run = _run(cases, BenchmarkArm.SIX_VIEW_FIXED, 1)
    run = replace(run, observations=(bad,))

    with pytest.raises(BenchmarkContractError, match="trace prediction"):
        evaluate_run(cases, run)


def test_observation_rejects_non_normalized_candidate_distribution() -> None:
    cases = generate_structured_cases(split="test", seed=18, count=1)
    observation = _observation(cases[0])
    malformed = ((0.0,) * 256, *observation.candidate_distributions[1:])

    with pytest.raises(BenchmarkContractError, match="sum to one"):
        replace(observation, candidate_distributions=malformed)


def test_comparison_separates_representation_and_routing_gains() -> None:
    cases = generate_structured_cases(split="test", seed=19, count=3)
    runs = []
    for seed in (1, 2, 3):
        runs.extend(
            [
                _run(cases, BenchmarkArm.BYTE_BASELINE, seed, exact=False),
                _run(cases, BenchmarkArm.SIX_VIEW_FIXED, seed, exact=True),
                _run(cases, BenchmarkArm.SIX_VIEW_ADAPTIVE, seed, exact=True),
            ]
        )

    report = compare_three_arms(cases, runs)

    assert report["representation_gain"]["exact_recovery_delta"] == 1.0
    assert report["representation_gain"]["powered_positive_result"] is True
    assert report["routing_gain"]["exact_recovery_delta"] == 0.0
    assert report["routing_gain"]["powered_positive_result"] is False


def test_comparison_rejects_parameter_mismatch() -> None:
    cases = generate_structured_cases(split="test", seed=23, count=1)
    runs = []
    for seed in (1, 2, 3):
        baseline = _run(cases, BenchmarkArm.BYTE_BASELINE, seed)
        fixed = replace(_run(cases, BenchmarkArm.SIX_VIEW_FIXED, seed), model_parameters=20_000)
        adaptive = _run(cases, BenchmarkArm.SIX_VIEW_ADAPTIVE, seed)
        runs.extend((baseline, fixed, adaptive))

    with pytest.raises(BenchmarkContractError, match="parameter counts"):
        compare_three_arms(cases, runs)


def _ranked_row(predicted: int, target: int, *, target_rank: int) -> tuple[float, ...]:
    """A distribution whose argmax is ``predicted`` and whose target byte has the given rank."""

    if predicted == target:
        row = [0.1 / 255.0] * 256
        row[target] = 0.9
        return tuple(row)
    others = [value for value in range(256) if value not in (predicted, target)]
    between = others[: target_rank - 2]
    rest = others[target_rank - 2 :]
    row = [0.0] * 256
    row[predicted] = 0.5
    row[target] = 0.01
    for value in between:
        row[value] = 0.02
    remainder = 1.0 - 0.5 - 0.01 - 0.02 * len(between)
    for value in rest:
        row[value] = remainder / len(rest)
    return tuple(row)


def _step(step: int, position: int, predicted: int) -> RoutingStep:
    return RoutingStep(
        step=step,
        position=position,
        score=1.0,
        candidate_evaluations=1,
        predicted_byte=predicted,
        reason="declared order",
    )


def _single_arm_run(arm: BenchmarkArm, observation: CaseObservation) -> ArmRun:
    return ArmRun(
        arm=arm,
        seed=1,
        model_parameters=100,
        training_updates=10,
        max_candidate_evaluations=32,
        observations=(observation,),
    )


def test_miss_split_separates_unresolved_misranked_and_missing() -> None:
    cases = generate_structured_cases(split="test", seed=29, count=3)
    case = next(case for case in cases if case.mask_kind.value == "span")
    first, second, third, fourth = case.masked_positions
    reconstruction = bytearray(case.target)
    reconstruction[first] = case.target[first] ^ 1  # committed, target at rank 2: misranked
    reconstruction[second] = case.target[second] ^ 2  # committed, target at rank 20: missing
    reconstruction[third] = case.target[third] ^ 1  # never committed: unresolved
    observation = CaseObservation(
        case_id=case.case_id,
        reconstruction=bytes(reconstruction),
        candidate_distributions=(
            _ranked_row(reconstruction[first], case.target[first], target_rank=2),
            _ranked_row(reconstruction[second], case.target[second], target_rank=20),
            _ranked_row(case.target[third], case.target[third], target_rank=1),
            _ranked_row(case.target[fourth], case.target[fourth], target_rank=1),
        ),
        trace=(
            _step(0, first, reconstruction[first]),
            _step(1, second, reconstruction[second]),
            _step(2, fourth, case.target[fourth]),
        ),
        forward_passes=3,
    )

    report = evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, observation))

    assert report["miss_split"] == {
        "rank_cutoff": 8,
        "masked_bytes": 4,
        "wrong_bytes": 3,
        "unresolved": 1,
        "misranked": 1,
        "missing": 1,
        "median_target_rank_of_wrong_commits": 11.0,
        "inexact_cases": 1,
        "inexact_cases_misranked_only": 0,
    }
    # The cutoff is a declared input: a wider one moves the rank-20 byte to misranked.
    wide = evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, observation), miss_rank_cutoff=20)
    assert wide["miss_split"]["misranked"] == 2
    assert wide["miss_split"]["missing"] == 0


def test_resample_arm_may_commit_again_and_reports_the_repair() -> None:
    cases = generate_structured_cases(split="test", seed=31, count=1)
    case = cases[0]
    position = case.masked_positions[0]
    target = case.target[position]
    observation = CaseObservation(
        case_id=case.case_id,
        reconstruction=case.target,
        candidate_distributions=tuple(
            _ranked_row(case.target[masked], case.target[masked], target_rank=1) for masked in case.masked_positions
        ),
        trace=(_step(0, position, target ^ 1), _step(1, position, target)),
        forward_passes=2,
    )

    report = evaluate_run(cases, _single_arm_run(BenchmarkArm.SIX_VIEW_RESAMPLE, observation))

    assert report["exact_recovery"] == 1.0
    assert report["mean_candidate_evaluations"] == 2.0  # both commits are billed
    assert report["revision"] == {
        "recommits": 1,
        "changed_recommits": 1,
        "repaired_positions": 1,
        "broken_positions": 0,
    }
    # Control: the same trace is refused for an arm that may not revise.
    with pytest.raises(BenchmarkContractError, match="committed at most once"):
        evaluate_run(cases, _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, observation))


def test_resample_arm_last_commit_must_match_the_reconstruction() -> None:
    cases = generate_structured_cases(split="test", seed=37, count=1)
    case = cases[0]
    position = case.masked_positions[0]
    target = case.target[position]
    observation = CaseObservation(
        case_id=case.case_id,
        reconstruction=case.target,
        candidate_distributions=tuple(
            _ranked_row(case.target[masked], case.target[masked], target_rank=1) for masked in case.masked_positions
        ),
        trace=(_step(0, position, target), _step(1, position, target ^ 1)),
        forward_passes=2,
    )

    with pytest.raises(BenchmarkContractError, match="match the submitted reconstruction"):
        evaluate_run(cases, _single_arm_run(BenchmarkArm.SIX_VIEW_RESAMPLE, observation))


def test_four_arm_comparison_reports_revision_gain_apart_from_routing_gain() -> None:
    cases = generate_structured_cases(split="test", seed=41, count=3)
    runs = []
    for seed in (1, 2, 3):
        runs.extend(
            [
                _run(cases, BenchmarkArm.BYTE_BASELINE, seed, exact=False),
                _run(cases, BenchmarkArm.SIX_VIEW_FIXED, seed, exact=False),
                _run(cases, BenchmarkArm.SIX_VIEW_ADAPTIVE, seed, exact=False),
                _run(cases, BenchmarkArm.SIX_VIEW_RESAMPLE, seed, exact=True),
            ]
        )

    report = compare_four_arms(cases, runs)

    assert report["routing_gain"]["exact_recovery_delta"] == 0.0
    assert report["revision_gain"]["exact_recovery_delta"] == 1.0
    assert report["revision_gain"]["powered_positive_result"] is True
    assert report["revision_gain"]["per_seed_delta"] == [1.0, 1.0, 1.0]
    assert report["revision_gain"]["seeds_with_positive_delta"] == 3
    assert report["routing_minus_revision"]["exact_recovery_delta"] == -1.0
    assert len(report["runs"]) == 12

    with pytest.raises(BenchmarkContractError, match="does not accept"):
        compare_three_arms(cases, runs)
    core_only = [run for run in runs if run.arm is not BenchmarkArm.SIX_VIEW_RESAMPLE]
    with pytest.raises(BenchmarkContractError, match="all four arms"):
        compare_four_arms(cases, core_only)
    assert compare_three_arms(cases, core_only)["seed_count"] == 3


def test_schedule_split_separates_schedule_misses_from_model_misses() -> None:
    cases = generate_structured_cases(split="test", seed=47, count=3)
    case = next(case for case in cases if case.mask_kind.value == "span")
    first, second, third, fourth = case.masked_positions
    reconstruction = bytearray(case.target)
    reconstruction[first] = case.target[first] ^ 1  # wrong; right once the context is right
    reconstruction[second] = case.target[second] ^ 1  # wrong; wrong with the right context too
    rows = tuple(
        _ranked_row(
            reconstruction[position], case.target[position], target_rank=2 if position in (first, second) else 1
        )
        for position in case.masked_positions
    )
    oracle = (
        _ranked_row(case.target[first], case.target[first], target_rank=1),
        _ranked_row(reconstruction[second], case.target[second], target_rank=2),
        _ranked_row(case.target[third], case.target[third], target_rank=1),
        _ranked_row(case.target[fourth], case.target[fourth], target_rank=1),
    )
    observation = CaseObservation(
        case_id=case.case_id,
        reconstruction=bytes(reconstruction),
        candidate_distributions=rows,
        trace=tuple(
            _step(step, position, reconstruction[position]) for step, position in enumerate(case.masked_positions)
        ),
        forward_passes=4,
        oracle_context_distributions=oracle,
    )

    report = evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, observation))

    assert report["schedule_split"] == {
        "schedule_miss": 1,
        "model_miss": 1,
        "oracle_context_exact_recovery": 0.0,
    }
    # Both wrong bytes sit at rank 2, so the rank split alone calls both misranked.
    assert report["miss_split"]["misranked"] == 2

    without = replace(observation, oracle_context_distributions=())
    assert evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, without))["schedule_split"] is None
    with pytest.raises(BenchmarkContractError, match="one oracle-context distribution"):
        evaluate_run(
            (case,),
            _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, replace(observation, oracle_context_distributions=oracle[:2])),
        )


def test_oracle_context_distributions_cover_every_case_or_none() -> None:
    cases = generate_structured_cases(split="test", seed=53, count=2)
    plain = _observation(cases[0])
    with_oracle = replace(
        _observation(cases[1]), oracle_context_distributions=_observation(cases[1]).candidate_distributions
    )
    run = replace(_run(cases, BenchmarkArm.SIX_VIEW_FIXED, 1), observations=(plain, with_oracle))

    with pytest.raises(BenchmarkContractError, match="every case of a run or none"):
        evaluate_run(cases, run)


def test_template_only_cases_are_reported_apart() -> None:
    cases = generate_structured_cases(split="test", seed=59, count=60)
    classes = {case.case_id: structured_record_byte_classes(case.target) for case in cases}
    assert all(value is not None for value in classes.values())
    template_only = [
        case
        for case in cases
        if all(classes[case.case_id][position] == "template" for position in case.masked_positions)
    ]
    assert 0 < len(template_only) < len(cases)
    # Every structure mask lands on a template byte by construction.
    assert all(case in template_only for case in cases if case.mask_kind.value == "structure")
    # A run that is right exactly on the template-only cases.
    easy = {case.case_id for case in template_only}
    run = replace(
        _run(cases, BenchmarkArm.SIX_VIEW_FIXED, 1),
        observations=tuple(_observation(case, exact=case.case_id in easy) for case in cases),
    )

    report = evaluate_run(cases, run)

    assert report["template_only"] == {
        "cases": len(template_only),
        "share_of_cases": len(template_only) / len(cases),
        "exact_recovery": 1.0,
    }
    assert report["exact_recovery"] == len(template_only) / len(cases)
    assert structured_record_byte_classes(b"not a generated record") is None


def test_four_arm_comparison_rejects_a_larger_resample_budget() -> None:
    cases = generate_structured_cases(split="test", seed=43, count=1)
    runs = []
    for seed in (1, 2, 3):
        runs.extend(_run(cases, arm, seed) for arm in BenchmarkArm if arm is not BenchmarkArm.SIX_VIEW_RESAMPLE)
        runs.append(replace(_run(cases, BenchmarkArm.SIX_VIEW_RESAMPLE, seed), max_candidate_evaluations=64))

    with pytest.raises(BenchmarkContractError, match="resample candidate budgets"):
        compare_four_arms(cases, runs)


def test_a_masked_byte_without_a_commit_is_not_recovered() -> None:
    case = generate_structured_cases(split="test", seed=31, count=1)[0]
    rows = tuple(
        _ranked_row(case.target[position], case.target[position], target_rank=1) for position in case.masked_positions
    )
    # The reconstruction equals the target, and the run committed nothing and paid nothing.
    free = CaseObservation(
        case_id=case.case_id, reconstruction=case.target, candidate_distributions=rows, trace=(), forward_passes=0
    )

    report = evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, free))

    assert report["mean_candidate_evaluations"] == 0
    assert report["exact_recovery"] == 0.0
    assert report["miss_split"]["unresolved"] == len(case.masked_positions)
    assert report["miss_split"]["wrong_bytes"] == len(case.masked_positions)

    # Control: the same reconstruction with a commit for every masked byte is exact.
    trace = tuple(_step(index, position, case.target[position]) for index, position in enumerate(case.masked_positions))
    paid = replace(free, trace=trace, forward_passes=len(trace))
    assert evaluate_run((case,), _single_arm_run(BenchmarkArm.SIX_VIEW_FIXED, paid))["exact_recovery"] == 1.0


def test_every_gain_reports_the_work_each_arm_spent() -> None:
    cases = generate_structured_cases(split="test", seed=41, count=3)
    runs = []
    for seed in (1, 2, 3):
        costly = tuple(_observation(case, extra_work=3) for case in cases)
        runs.extend(
            [
                _run(cases, BenchmarkArm.BYTE_BASELINE, seed, exact=False),
                _run(cases, BenchmarkArm.SIX_VIEW_FIXED, seed, exact=False),
                replace(_run(cases, BenchmarkArm.SIX_VIEW_ADAPTIVE, seed), observations=costly),
            ]
        )

    report = compare_three_arms(cases, runs)

    same = report["representation_gain"]
    assert same["work_ratio"] == 1.0
    assert same["work_matched"] is True
    routing = report["routing_gain"]
    work = routing["mean_candidate_evaluations"]
    assert work["candidate"] == work["control"] + 3
    # The gain clears the seed rule, and it was bought with more work. The report says both.
    assert routing["powered_positive_result"] is True
    assert routing["work_ratio"] > 1.05
    assert routing["work_matched"] is False
