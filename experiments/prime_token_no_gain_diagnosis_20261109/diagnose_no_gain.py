"""Diagnose why the frozen six-view retrieval result produced no gain.

This is a post-hoc, read-only analysis of an existing development result.  It
does not tune a route, score the prospective holdout, or write model weights.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import mean
import sys
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from python.scbe.prime_token_catalog import VIEW_NAMES, search_goal


SCHEMA = "scbe.prime-token-no-gain-diagnosis.v1"


def sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normal_path(value: str) -> str:
    return value.replace("\\", "/").casefold().lstrip("./")


def source_matches(source_uri: str, relevant_suffix: str) -> bool:
    return normal_path(source_uri).endswith(normal_path(relevant_suffix))


def outcomes_by_query(run: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(row["query_id"]): row for row in run["outcomes"]}


def reciprocal(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / int(rank)


def compare_ranks(
    candidate: Mapping[str, Mapping[str, Any]],
    control: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    counts = Counter()
    deltas = []
    exact = 0
    for query_id, candidate_row in candidate.items():
        control_row = control[query_id]
        left = reciprocal(candidate_row["rank"])
        right = reciprocal(control_row["rank"])
        delta = left - right
        deltas.append(delta)
        counts["better" if delta > 0 else "worse" if delta < 0 else "tied"] += 1
        exact += candidate_row["rank"] == control_row["rank"]
    return {
        "queries": len(deltas),
        "better": counts["better"],
        "tied": counts["tied"],
        "worse": counts["worse"],
        "exact_rank_identity": exact,
        "mean_reciprocal_rank_delta": mean(deltas) if deltas else 0.0,
    }


def best_relevant_row(
    results: Sequence[Mapping[str, Any]], relevant_suffix: str
) -> tuple[int | None, Mapping[str, Any] | None]:
    for rank, row in enumerate(results, start=1):
        if source_matches(str(row["source_uri"]), relevant_suffix):
            return rank, row
    return None, None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.output.exists():
        raise FileExistsError(f"refusing to overwrite diagnosis: {args.output}")
    result = json.loads(args.result.read_text(encoding="utf-8-sig"))
    benchmark = json.loads(args.benchmark.read_text(encoding="utf-8-sig"))
    catalog = Path(result["catalog"]).resolve()
    catalog_hash = sha256_file(catalog)
    if catalog_hash != result["catalog_sha256"]:
        raise RuntimeError("catalog hash differs from the frozen result")
    if sha256_file(args.benchmark) != result["benchmark_sha256"]:
        raise RuntimeError("benchmark hash differs from the frozen result")

    with sqlite3.connect(catalog) as connection:
        section_count = int(connection.execute("SELECT COUNT(*) FROM sections").fetchone()[0])

    arms = result["arms"]
    full = outcomes_by_query(arms["full"][0])
    lexical = outcomes_by_query(arms["lexical_only"][0])
    stored_comparisons = {
        "full_vs_lexical_only": compare_ranks(full, lexical),
    }
    for arm_name, runs in arms.items():
        if arm_name in {"full", "shuffled_binding"}:
            continue
        stored_comparisons[f"full_vs_{arm_name}"] = compare_ranks(
            full, outcomes_by_query(runs[0])
        )

    view_totals: dict[str, Counter[str]] = {
        view: Counter() for view in VIEW_NAMES
    }
    view_coverage: dict[str, list[float]] = defaultdict(list)
    view_maxima: dict[str, list[float]] = defaultdict(list)
    per_query = []
    rerun_mismatches = []
    relevant_sources = Counter()
    nonlexical_only_sections = []
    top_twenty_order_changes = 0
    limit_sensitive_full_queries = 0
    limit_sensitive_lexical_queries = 0
    ablate_nonlexical = [view for view in VIEW_NAMES if view != "lexical"]
    result_limit = int(result["result_limit"])

    for query in benchmark["queries"]:
        query_id = str(query["id"])
        relevant_suffix = str(query["relevant_source_suffix"])
        relevant_sources[normal_path(relevant_suffix)] += 1
        full_replay = search_goal(
            catalog,
            query["query"],
            limit=result_limit,
            expected_catalog_sha256=catalog_hash,
        )
        lexical_replay = search_goal(
            catalog,
            query["query"],
            limit=result_limit,
            ablate_views=ablate_nonlexical,
            expected_catalog_sha256=catalog_hash,
        )
        full_rank, _ = best_relevant_row(full_replay["results"], relevant_suffix)
        lexical_rank, _ = best_relevant_row(lexical_replay["results"], relevant_suffix)
        if full_rank != full[query_id]["rank"] or lexical_rank != lexical[query_id]["rank"]:
            rerun_mismatches.append(
                {
                    "query_id": query_id,
                    "stored_full": full[query_id]["rank"],
                    "rerun_full": full_rank,
                    "stored_lexical": lexical[query_id]["rank"],
                    "rerun_lexical": lexical_rank,
                }
            )

        # Full-catalog receipts expose raw per-view coverage, but the current
        # topology frontier depends on ``limit``.  Keep this instrumentation
        # separate from the exact top-20 replay above.
        full_receipt = search_goal(
            catalog,
            query["query"],
            limit=section_count,
            expected_catalog_sha256=catalog_hash,
        )
        lexical_receipt = search_goal(
            catalog,
            query["query"],
            limit=section_count,
            ablate_views=ablate_nonlexical,
            expected_catalog_sha256=catalog_hash,
        )
        _, relevant_row = best_relevant_row(full_receipt["results"], relevant_suffix)
        full_ids = [str(row["section_id"]) for row in full_receipt["results"]]
        lexical_ids = [str(row["section_id"]) for row in lexical_receipt["results"]]
        replay_full_ids = [str(row["section_id"]) for row in full_replay["results"]]
        replay_lexical_ids = [str(row["section_id"]) for row in lexical_replay["results"]]
        extra = len(set(full_ids) - set(lexical_ids))
        nonlexical_only_sections.append(extra)
        if replay_full_ids != replay_lexical_ids:
            top_twenty_order_changes += 1
        limit_sensitive_full_queries += replay_full_ids != full_ids[:result_limit]
        limit_sensitive_lexical_queries += replay_lexical_ids != lexical_ids[:result_limit]

        view_rows = {}
        for view in VIEW_NAMES:
            raw_scores = [
                float(row.get("view_scores", {}).get(view, 0.0))
                for row in full_receipt["results"]
            ]
            nonzero = [value for value in raw_scores if value > 0.0]
            relevant_score = (
                0.0
                if relevant_row is None
                else float(relevant_row.get("view_scores", {}).get(view, 0.0))
            )
            present = full_receipt["query_view_status"][view] == "PRESENT"
            view_totals[view]["query_present"] += int(present)
            view_totals[view]["matched_any_section"] += int(bool(nonzero))
            view_totals[view]["matched_relevant_source"] += int(relevant_score > 0.0)
            view_totals[view]["nonzero_section_rows"] += len(nonzero)
            coverage = len(nonzero) / section_count if section_count else 0.0
            view_coverage[view].append(coverage)
            view_maxima[view].append(max(nonzero, default=0.0))
            view_rows[view] = {
                "query_present": present,
                "coverage_fraction": coverage,
                "relevant_raw_score": relevant_score,
                "maximum_raw_score": max(nonzero, default=0.0),
            }

        per_query.append(
            {
                "query_id": query_id,
                "relevant_source_suffix": relevant_suffix,
                "stored_full_rank": full[query_id]["rank"],
                "stored_lexical_rank": lexical[query_id]["rank"],
                "nonlexical_only_sections": extra,
                "top_twenty_order_changed": replay_full_ids != replay_lexical_ids,
                "full_ranking_limit_sensitive": replay_full_ids != full_ids[:result_limit],
                "lexical_ranking_limit_sensitive": replay_lexical_ids != lexical_ids[:result_limit],
                "views": view_rows,
            }
        )

    view_summary = {}
    for view in VIEW_NAMES:
        view_summary[view] = {
            **dict(view_totals[view]),
            "mean_section_coverage_fraction": mean(view_coverage[view]),
            "maximum_section_coverage_fraction": max(view_coverage[view], default=0.0),
            "mean_query_maximum_raw_score": mean(view_maxima[view]),
        }

    payload = {
        "schema": SCHEMA,
        "status": "DIAGNOSIS_COMPLETE_NO_TUNING",
        "inputs": {
            "result": str(args.result.resolve()),
            "result_sha256": sha256_file(args.result),
            "benchmark": str(args.benchmark.resolve()),
            "benchmark_sha256": sha256_file(args.benchmark),
            "catalog": str(catalog),
            "catalog_sha256": catalog_hash,
            "algorithm_revision": result["algorithm_revision"],
        },
        "query_count": len(benchmark["queries"]),
        "section_count": section_count,
        "stored_result_status": result["status"],
        "stored_comparisons": stored_comparisons,
        "relevant_source_distribution": dict(sorted(relevant_sources.items())),
        "view_summary": view_summary,
        "full_vs_lexical_structure": {
            "queries_with_top_twenty_order_changes": top_twenty_order_changes,
            "mean_nonlexical_only_sections": mean(nonlexical_only_sections),
            "maximum_nonlexical_only_sections": max(nonlexical_only_sections, default=0),
            "full_queries_changed_when_limit_expanded": limit_sensitive_full_queries,
            "lexical_queries_changed_when_limit_expanded": limit_sensitive_lexical_queries,
            "warning": (
                "Full-catalog instrumentation changes the current topology frontier; "
                "only the result-limit replay is compared with stored ranks."
            ),
        },
        "rerun_mismatches": rerun_mismatches,
        "per_query": per_query,
        "promotion": "NONE",
        "claim_boundary": (
            "Post-hoc diagnosis of an existing development result. The same 31 requests "
            "must not be reused as an unbiased capability holdout, and no model or route "
            "was trained, tuned, promoted, or partially unfrozen."
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": payload["status"],
        "output": str(args.output.resolve()),
        "rerun_mismatches": len(rerun_mismatches),
        "full_vs_lexical": stored_comparisons["full_vs_lexical_only"],
        "view_summary": view_summary,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

