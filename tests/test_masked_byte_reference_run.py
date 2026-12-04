import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_SPEC = importlib.util.spec_from_file_location(
    "masked_byte_reference_run", ROOT / "scripts" / "benchmark" / "masked_byte_reference_run.py"
)
reference_run = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(reference_run)


def _report(tmp_path: Path, *args: str) -> dict:
    out = tmp_path / "report.json"
    assert reference_run.main([*args, "--out", str(out)]) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_random_pick_control_spends_the_work_of_the_adaptive_arm(tmp_path: Path, capsys) -> None:
    report = _report(tmp_path, "--seeds", "3", "--train-records", "200", "--test-cases", "60")

    adaptive = report["per_arm"]["six_view_adaptive"]
    random_pick = report["controls"]["random_pick"]
    assert random_pick["mean_candidate_evaluations"] == adaptive["mean_candidate_evaluations"]
    assert random_pick["adaptive_minus_control"]["work_matched"] is True
    # The outside-in order spends the work of arm B. Arm C spends more than arm B.
    assert report["controls"]["fixed_outside_in"]["control_minus_fixed"]["work_matched"] is True
    assert report["gains"]["routing_gain"]["work_matched"] is False
    # A one-byte mask leaves no order to choose, so every schedule fills the same byte.
    singles = {row["exact_by_mask_kind_mean"]["single"] for row in report["per_arm"].values()}
    assert len(singles) == 1


def test_a_run_with_no_template_only_case_still_reports(tmp_path: Path, capsys) -> None:
    def template_share(seed: int) -> float:
        cases = reference_run.generate_structured_cases(split="test", seed=seed, count=2)
        return reference_run.generator_ceiling(cases)["share_fully_template"]

    seed = next(seed for seed in range(1, 500) if template_share(seed) == 0.0)

    report = _report(tmp_path, "--seeds", "3", "--train-records", "200", "--test-cases", "2", "--test-seed", str(seed))

    assert report["per_arm"]["six_view_fixed"]["template_only_exact_recovery_mean"] is None
    assert report["controls"]["random_pick"]["template_only_exact_recovery_mean"] is None


def test_too_few_seeds_are_refused_before_any_work(capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        reference_run.main(["--seeds", "2"])

    assert stop.value.code == 2
    assert "at least 3" in capsys.readouterr().err


def test_a_test_record_that_is_also_a_train_record_stops_the_run(monkeypatch, capsys) -> None:
    real = reference_run.generate_structured_cases
    # Every split returns the test records, so every test record is also a train record.
    monkeypatch.setattr(
        reference_run,
        "generate_structured_cases",
        lambda *, split, seed, count: real(split="test", seed=7, count=count),
    )

    code = reference_run.main(["--seeds", "3", "--train-records", "20", "--test-cases", "20", "--test-seed", "7"])

    assert code == 2
    assert "also train records" in capsys.readouterr().err
