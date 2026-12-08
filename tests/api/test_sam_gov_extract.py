"""Keyless SAM.gov extract client: filters, field mapping, encoding, and a full scan with no API key."""

from __future__ import annotations

import csv
import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.darpa_prep.sam_extract import SamGovExtractClient

REPO_ROOT = Path(__file__).resolve().parents[2]
HEADER = [
    "NoticeId",
    "Title",
    "Sol#",
    "Department/Ind.Agency",
    "Sub-Tier",
    "Office",
    "PostedDate",
    "Type",
    "SetASideCode",
    "SetASide",
    "ResponseDeadLine",
    "NaicsCode",
    "ClassificationCode",
    "Active",
    "AdditionalInfoLink",
    "Link",
    "Description",
]


def _row(
    notice,
    title,
    *,
    days_ago=1,
    typ="Solicitation",
    naics="541511",
    dept="DEPT OF DEFENSE",
    sub="DEFENSE ADVANCED RESEARCH PROJECTS AGENCY  (DARPA)",
    active="Yes",
):
    posted = (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")
    deadline = (datetime.now(UTC) + timedelta(days=20)).strftime("%Y-%m-%dT17:00:00-05:00")
    return [
        notice,
        title,
        "SOL-" + notice,
        dept,
        sub,
        "OFFICE",
        posted,
        typ,
        "",
        "",
        deadline,
        naics,
        "R425",
        active,
        "",
        "",
        "x" * 200_000,
    ]  # a description longer than csv's default field limit


def _write(tmp_path: Path, rows) -> Path:
    path = tmp_path / "opps.csv"
    with path.open("w", encoding="cp1252", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return path


def _client(tmp_path):
    return SamGovExtractClient(
        _write(
            tmp_path,
            [
                _row("N1", "AI Safety Assurance – Phase I"),  # en dash: byte 0x96 in cp1252, as in the real extract
                _row(
                    "N2",
                    "Maintenance of HVAC systems",
                    naics="238220",
                    sub="ARMY",
                    typ="Combined Synopsis/Solicitation",
                ),
                _row("N3", "Post-quantum cryptography study", typ="Sources Sought", days_ago=3),
                _row("N4", "Old AI safety notice", days_ago=40),
                _row("N5", "AI safety award", typ="Award Notice"),
            ],
        )
    )


def test_title_words_are_whole_words(tmp_path):
    rows = _client(tmp_path).search_opportunities(
        query="AI safety", days_back=14, notice_types=("p", "r", "o", "k", "s")
    )
    assert [r["noticeId"] for r in rows] == ["N1"]  # not N2 ("mAIntenance"), not N4 (too old), not N5 (award)


def test_organization_naics_and_types(tmp_path):
    client = _client(tmp_path)
    darpa = client.search_opportunities(organization_name="Defense Advanced Research Projects Agency", days_back=14)
    assert {r["noticeId"] for r in darpa} == {"N1", "N3", "N5"}
    assert [r["noticeId"] for r in client.search_opportunities(naics_code="238220", days_back=14)] == ["N2"]
    sources_sought = client.search_opportunities(days_back=14, notice_types="r")
    assert [r["noticeId"] for r in sources_sought] == ["N3"]


def test_window_limit_and_order(tmp_path):
    client = _client(tmp_path)
    assert len(client.search_opportunities(days_back=14)) == 4
    assert len(client.search_opportunities(days_back=60)) == 5
    assert len(client.search_opportunities(days_back=60, limit=2)) == 2
    posted = [r["postedDate"] for r in client.search_opportunities(days_back=60)]
    assert posted == sorted(posted, reverse=True)


def test_api_field_names(tmp_path):
    row = _client(tmp_path).search_opportunities(query="cryptography", days_back=14)[0]
    assert row["noticeId"] == "N3"
    assert row["uiLink"] == "https://sam.gov/opp/N3/view"
    assert row["fullParentPathName"] == "DEPT OF DEFENSE.DEFENSE ADVANCED RESEARCH PROJECTS AGENCY (DARPA).OFFICE"
    assert row["solicitationNumber"] == "SOL-N3" and row["naicsCode"] == "541511" and row["active"] == "Yes"


def test_full_scan_needs_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SAM_GOV_API_KEY", raising=False)
    monkeypatch.delenv("SAM_API_KEY", raising=False)
    spec = importlib.util.spec_from_file_location(
        "scan_sam_extract", REPO_ROOT / "scripts/system/scan_sam_opportunities.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    report = module.run_scan(
        _client(tmp_path), profiles=module.default_profiles(), days=14, per_profile=50, min_score=6, max_results=100
    )
    assert report["scan_complete"] is True
    assert report["successful_profiles"] == report["profile_count"] == 16
    assert report["query_errors"] == []
    assert report["policy"]["source"].startswith("SAM.gov Contract Opportunities public data extract")
    assert "N1" in {o["notice_id"] for o in report["opportunities"]}
