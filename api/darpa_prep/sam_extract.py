"""Keyless SAM.gov contract-opportunity source: the public daily data extract.

SAM.gov publishes every active contract opportunity as one CSV, refreshed daily, with no API key:
https://sam.gov/data-services (Contract Opportunities > datagov), served from the falextracts bucket below.
The Opportunities v2 API needs a key that SAM.gov rejects once it lapses (HTTP 401 on every weekly scan from
2026-11-30). This client gives the same interface the scan uses (``public_query``, ``search_opportunities``,
``api_key``) and returns rows in the API's field names, so the report format does not change.

Matching, as close to the API's filters as the extract allows:
- ``query``: every word of the query appears in the title as a whole word, case ignored.
- ``organization_name``: substring of "department.sub-tier.office", case and repeated spaces ignored.
- ``naics_code``: equal to the notice's NAICS code.
- ``notice_types``: the API's ptype codes, mapped to the extract's Type names.
- posted-date window and ``active_only`` as in the API client. Rows come newest first.
"""

from __future__ import annotations

import csv
import re
import shutil
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, Sequence
from urllib.request import Request, urlopen

from api.darpa_prep.sam_public import _clean_notice_types, _date_window

EXTRACT_URL = "https://falextracts.s3.amazonaws.com/Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv"
EXTRACT_ENCODING = "cp1252"  # measured 2026-12-07: byte 0x96 (en dash) in titles; not valid UTF-8
SOURCE_LABEL = "SAM.gov Contract Opportunities public data extract (daily CSV, no API key)"

# API ptype code -> extract Type names (lower case)
TYPE_NAMES: dict[str, tuple[str, ...]] = {
    "p": ("presolicitation",),
    "r": ("sources sought",),
    "o": ("solicitation",),
    "k": ("combined synopsis/solicitation",),
    "s": ("special notice",),
    "a": ("award notice",),
    "u": ("justification", "justification and approval (j&a)"),
    "g": ("sale of surplus property",),
    "i": ("consolidate/(substantially) bundle", "intent to bundle requirements (dod-funded)"),
}


def _space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _posted(value: str) -> date | None:
    text = (value or "").strip()
    for pattern, width in (("%Y-%m-%d", 10), ("%m/%d/%Y", 10)):
        try:
            return datetime.strptime(text[:width], pattern).date()
        except ValueError:
            continue
    return None


def _api_row(row: dict[str, str]) -> dict[str, Any]:
    notice_id = (row.get("NoticeId") or "").strip()
    path = ".".join(
        _space(row.get(name, ""))
        for name in ("Department/Ind.Agency", "Sub-Tier", "Office")
        if _space(row.get(name, ""))
    )
    return {
        "noticeId": notice_id,
        "title": _space(row.get("Title", "")),
        "solicitationNumber": (row.get("Sol#") or "").strip(),
        "fullParentPathName": path,
        "type": (row.get("Type") or "").strip(),
        "postedDate": (row.get("PostedDate") or "").strip(),
        "responseDeadLine": (row.get("ResponseDeadLine") or "").strip(),
        "naicsCode": (row.get("NaicsCode") or "").strip(),
        "classificationCode": (row.get("ClassificationCode") or "").strip(),
        "setAside": (row.get("SetASide") or "").strip(),
        "setAsideCode": (row.get("SetASideCode") or "").strip(),
        "active": (row.get("Active") or "").strip(),
        "uiLink": f"https://sam.gov/opp/{notice_id}/view" if notice_id else "",
        "additionalInfoLink": (row.get("AdditionalInfoLink") or "").strip(),
    }


class SamGovExtractClient:
    """Reads the extract once per posted-date window and filters it in memory."""

    api_key = None  # nothing secret is used; run_scan reads this attribute when it redacts errors
    source_label = SOURCE_LABEL

    def __init__(self, path: str | Path | None = None, url: str = EXTRACT_URL, timeout_seconds: int = 300) -> None:
        self.path = Path(path) if path else None
        self.url = url
        self.timeout_seconds = timeout_seconds
        self._window: tuple[date, date] | None = None
        self._rows: list[tuple[date, dict[str, Any], str]] = []

    def _file(self) -> Path:
        if self.path is None:
            tmp = Path(tempfile.mkdtemp(prefix="sam_extract_")) / "opportunities.csv"
            request = Request(self.url, headers={"User-Agent": "SCBE-AETHERMOORE sam-extract/1.0"})
            with urlopen(request, timeout=self.timeout_seconds) as response, tmp.open("wb") as out:  # noqa: S310
                shutil.copyfileobj(response, out, 1 << 20)
            self.path = tmp
        return self.path

    def _load(self, start: date, end: date) -> list[tuple[date, dict[str, Any], str]]:
        if self._window is not None and self._window[0] <= start and end <= self._window[1]:
            return [item for item in self._rows if start <= item[0] <= end]
        csv.field_size_limit(min(sys.maxsize, 2**31 - 1))  # descriptions are long
        rows: list[tuple[date, dict[str, Any], str]] = []
        with self._file().open(encoding=EXTRACT_ENCODING, errors="replace", newline="") as stream:
            for raw in csv.DictReader(stream):
                posted = _posted(raw.get("PostedDate", ""))
                if posted is None or not start <= posted <= end:
                    continue
                rows.append((posted, _api_row(raw), (raw.get("Type") or "").strip().lower()))
        rows.sort(key=lambda item: item[1]["postedDate"], reverse=True)
        self._window, self._rows = (start, end), rows
        return rows

    def public_query(
        self,
        *,
        query: str = "",
        limit: int = 10,
        days_back: int = 180,
        posted_from: str | None = None,
        posted_to: str | None = None,
        notice_types: str | Sequence[str] | None = None,
        naics_code: str | None = None,
        organization_name: str | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        start, end = _date_window(days_back=days_back, posted_from=posted_from, posted_to=posted_to)
        out: dict[str, Any] = {"source": "extract", "postedFrom": start, "postedTo": end, "limit": str(int(limit))}
        if query.strip():
            out["title"] = query.strip()
        if naics_code:
            out["ncode"] = str(naics_code)
        if organization_name:
            out["organizationName"] = organization_name
        types = _clean_notice_types(notice_types)
        if types:
            out["ptype"] = types
        return out

    def search_opportunities(
        self,
        *,
        query: str = "",
        limit: int = 10,
        active_only: bool = True,
        days_back: int = 180,
        posted_from: str | None = None,
        posted_to: str | None = None,
        notice_types: str | Sequence[str] | None = None,
        naics_code: str | None = None,
        organization_name: str | None = None,
        **_: Any,
    ) -> list[dict[str, Any]]:
        start_s, end_s = _date_window(days_back=days_back, posted_from=posted_from, posted_to=posted_to)
        start = datetime.strptime(start_s, "%m/%d/%Y").date()
        end = datetime.strptime(end_s, "%m/%d/%Y").date()
        words = [re.compile(r"\b%s\b" % re.escape(w), re.IGNORECASE) for w in query.split()]
        org = _space(organization_name or "").lower()
        names: set[str] = set()
        for code in _clean_notice_types(notice_types):
            names.update(TYPE_NAMES.get(code, ()))
        found: list[dict[str, Any]] = []
        for _, row, type_name in self._load(start, end):
            if active_only and row["active"].lower() not in ("yes", "true"):
                continue
            if names and type_name not in names:
                continue
            if naics_code and row["naicsCode"] != str(naics_code).strip():
                continue
            if org and org not in row["fullParentPathName"].lower():
                continue
            if words and not all(w.search(row["title"]) for w in words):
                continue
            found.append(dict(row))
            if len(found) >= int(limit):
                break
        return found
