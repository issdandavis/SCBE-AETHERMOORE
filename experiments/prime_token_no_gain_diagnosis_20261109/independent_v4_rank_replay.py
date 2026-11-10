"""Independent read-only rank replay for the frozen topology-v4 evaluator.

This module deliberately does not import or call ``search_goal``,
``evaluate_catalog``, or ``evaluate_v4_prospective_catalog``.  It reconstructs
the frozen SQL scoring, topology propagation, rank ledger, and search identity
through a separately written loop.  The lower-level atomic classifier,
function-lexicon registry, and prime sieve remain shared authorities and are
named as the residual common-mode boundary in the bundle verifier.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from hashlib import sha256
import math
from pathlib import Path
import re
import sqlite3
from statistics import mean
from typing import Any

from python.scbe.function_lexicon import FunctionLexicon
from python.scbe.atomic_tokenization import map_token_to_atomic_state
from python.scbe.chemistry_sieve_spectrum import primes_through


ALGORITHM_REVISION = "six-view-topology-v4"
SHUFFLED_CONTROL_HASH_SALT = "six-view-topology-v3"
TOPOLOGY_FRONTIER_BUDGET = 200
TOPOLOGY_DAMPING = 0.35
TOPOLOGY_STEPS = 2
VIEW_NAMES = ("lexical", "five_w", "speech", "atomic", "prime", "source")
VIEW_WEIGHTS = {
    "lexical": 2.0,
    "five_w": 1.0,
    "speech": 0.5,
    "atomic": 0.5,
    "prime": 0.75,
    "source": 0.75,
}
WORD_RE = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
ROLE_ORDER = ("who", "what", "when", "where", "why", "unknown")
ROLE_PRIMES = {"who": 2, "what": 3, "when": 5, "where": 7, "why": 11, "unknown": 13}
ROLE_COLORS = {
    "who": "#2563EB",
    "what": "#16A34A",
    "when": "#F59E0B",
    "where": "#7C3AED",
    "why": "#DC2626",
    "unknown": "#64748B",
}
WHEN_WORDS = {
    "after", "already", "before", "during", "eventually", "later", "meanwhile",
    "next", "now", "recently", "since", "soon", "then", "today", "tomorrow",
    "until", "when", "whenever", "yesterday",
}
WHERE_WORDS = {
    "above", "across", "at", "behind", "below", "beside", "between", "inside",
    "near", "outside", "over", "through", "under", "where", "within",
}
WHY_WORDS = {
    "because", "consequently", "due", "hence", "reason", "so", "therefore", "why",
}
WHO_WORDS = {
    "he", "her", "hers", "him", "his", "i", "me", "mine", "our", "ours", "she",
    "their", "theirs", "them", "they", "we", "who", "whom", "whose", "you", "your",
    "yours",
}
ARM_CONFIGS: dict[str, dict[str, Any]] = {
    "full": {"control": "aligned", "ablate_views": ()},
    "lexical_only": {
        "control": "aligned",
        "ablate_views": tuple(view for view in VIEW_NAMES if view != "lexical"),
    },
    "no_intervention": {
        "control": "aligned",
        "ablate_views": ("five_w", "prime", "source"),
    },
    "no_five_w": {"control": "aligned", "ablate_views": ("five_w",)},
    "no_prime": {"control": "aligned", "ablate_views": ("prime",)},
    "no_source": {"control": "aligned", "ablate_views": ("source",)},
    "no_atomic": {"control": "aligned", "ablate_views": ("atomic",)},
    "no_speech": {"control": "aligned", "ablate_views": ("speech",)},
    "no_topology": {
        "control": "aligned",
        "ablate_views": (),
        "topology_steps": 0,
    },
    "shuffled_binding": {"control": "shuffled", "ablate_views": ()},
}


def _stable_id(namespace: str, *parts: object) -> str:
    payload = "\x1f".join([namespace, *(str(part) for part in parts)])
    return sha256(payload.encode("utf-8")).hexdigest()


def _normal_path(value: str) -> str:
    return value.replace("\\", "/").casefold()


def _normalize_word(surface: str) -> str:
    return surface.casefold().replace("’", "'")


class _PrimeOracle:
    def __init__(self) -> None:
        self.limit = 1
        self.primes: tuple[int, ...] = ()
        self.prime_set: set[int] = set()

    def _grow(self, value: int) -> None:
        if value <= self.limit:
            return
        limit = max(1024, self.limit)
        while limit < value:
            limit *= 2
        self.primes = primes_through(limit)
        self.prime_set = set(self.primes)
        self.limit = limit

    def describe(self, value: int) -> dict[str, Any]:
        number = int(value)
        if number < 2:
            return {"kind": "edge", "factors": []}
        self._grow(number)
        if number in self.prime_set:
            return {"kind": "prime", "factors": [number]}
        rest = number
        factors: list[int] = []
        for prime in self.primes:
            if prime * prime > rest:
                break
            while rest % prime == 0:
                factors.append(prime)
                rest //= prime
        if rest > 1:
            factors.append(rest)
        return {"kind": "composite", "factors": factors}


def _atomic_features(surface: str) -> tuple[dict[str, Any], list[str]]:
    state = map_token_to_atomic_state(surface, language="en")
    payload = {
        "semantic_class": state.semantic_class,
        "resolved": bool(state.semantic_resolved),
        "element": state.element.symbol,
        "tau": state.tau.as_dict(),
    }
    features = [
        f"semantic:{state.semantic_class}",
        f"resolved:{int(state.semantic_resolved)}",
        f"element:{state.element.symbol}",
    ]
    features.extend(
        f"tau:{tongue}:{value}" for tongue, value in state.tau.as_dict().items()
    )
    return payload, features


def _speech_features(
    lexicon: FunctionLexicon, surface: str
) -> tuple[list[dict[str, Any]], list[str]]:
    compact = [
        {
            "id": row["id"],
            "kind": row["kind"],
            "family": row["family"],
            "upos": row["upos"],
        }
        for row in lexicon.lookup(surface)[:16]
    ]
    features = [
        feature
        for row in compact
        for feature in (
            f"primitive:{row['id']}",
            f"kind:{row['kind']}",
            f"family:{row['family']}",
            f"upos:{row['upos']}",
        )
    ]
    if not compact:
        features.append("candidate:ABSENT")
    return compact, features


def _five_w_primary(words: Sequence[dict[str, Any]]) -> tuple[str, str]:
    scores = Counter({role: 0.0 for role in ROLE_ORDER})
    evidence: dict[str, list[str]] = {role: [] for role in ROLE_ORDER}
    for word in words:
        normalized = word["normalized"]
        surface = word["surface"]
        atomic = word["atomic"]
        speech = word["speech"]

        def mark(role: str, amount: float) -> None:
            scores[role] += amount
            if surface not in evidence[role] and len(evidence[role]) < 12:
                evidence[role].append(surface)

        upos = {row["upos"] for row in speech}
        families = {row["family"] for row in speech}
        if (
            normalized in WHO_WORDS
            or "PRON" in upos
            or (surface[:1].isupper() and surface[1:].islower())
        ):
            mark("who", 1.25)
        if atomic["semantic_class"] in {"ACTION", "ENTITY", "MODIFIER"} or upos & {
            "NOUN", "VERB", "ADJ", "ADV",
        }:
            mark(
                "what",
                0.65
                if speech and all(row["kind"] == "function" for row in speech)
                else 1.0,
            )
        if normalized in WHEN_WORDS or atomic["semantic_class"] == "TEMPORAL":
            mark("when", 1.5)
        if normalized in WHERE_WORDS or (
            "preposition" in families and normalized not in WHEN_WORDS
        ):
            mark("where", 1.1)
        if normalized in WHY_WORDS or normalized in {"cause", "causes", "caused"}:
            mark("why", 1.6)
    nonzero = [role for role in ROLE_ORDER[:-1] if scores[role] > 0]
    primary = (
        max(
            nonzero,
            key=lambda role: (
                scores[role] / max(1, len(evidence[role])),
                scores[role],
                -ROLE_ORDER.index(role),
            ),
        )
        if nonzero
        else "unknown"
    )
    return primary, ROLE_COLORS[primary]


def _query_features_independent(goal: str) -> dict[str, set[str]]:
    """Assemble query views without production catalog feature helpers."""
    lexicon = FunctionLexicon()
    words: list[dict[str, Any]] = []
    features: dict[str, set[str]] = {view: set() for view in VIEW_NAMES}
    for match in WORD_RE.finditer(goal):
        surface = match.group(0)
        normalized = _normalize_word(surface)
        atomic, atomic_features = _atomic_features(surface)
        speech, speech_features = _speech_features(lexicon, surface)
        words.append(
            {
                "surface": surface,
                "normalized": normalized,
                "atomic": atomic,
                "speech": speech,
            }
        )
        features["lexical"].add(f"word:{normalized}")
        features["atomic"].update(atomic_features)
        features["speech"].update(speech_features)
    primary, color = _five_w_primary(words)
    features["five_w"].add(f"role:{primary}")
    features["five_w"].add(f"color:{color}")
    oracle = _PrimeOracle()
    route_prime = ROLE_PRIMES[primary]
    for ordinal in range(1, len(words) + 1):
        prime = oracle.describe(ordinal)
        features["prime"].add(f"kind:{prime['kind']}")
        features["prime"].add(
            f"route:{route_prime}:residue:{ordinal % route_prime}"
        )
        features["prime"].update(
            f"factor:{factor}" for factor in prime["factors"][:2]
        )
    return features


def _search_id(
    *,
    catalog_sha256: str,
    goal: str,
    control: str,
    control_seed: int,
    ablated_views: Sequence[str],
    topology_steps: int,
) -> str:
    return _stable_id(
        "search",
        catalog_sha256,
        goal,
        control,
        control_seed,
        sorted(ablated_views),
        [],
        topology_steps,
        TOPOLOGY_DAMPING,
        ALGORITHM_REVISION,
    )


def _rank_sources(
    connection: sqlite3.Connection,
    *,
    goal: str,
    catalog_sha256: str,
    control: str,
    control_seed: int,
    ablated_views: Sequence[str],
    topology_steps: int,
    limit: int,
) -> tuple[list[str], int, str]:
    query = _query_features_independent(goal)
    section_ids = [
        str(row[0])
        for row in connection.execute(
            "SELECT section_id FROM sections ORDER BY section_id"
        )
    ]
    offset = 0
    rotate: dict[str, str] = {}
    if len(section_ids) > 1:
        offset = 1
        if control_seed:
            offset = 1 + int(
                _stable_id(
                    "control-offset", control_seed, SHUFFLED_CONTROL_HASH_SALT
                ),
                16,
            ) % (len(section_ids) - 1)
        rotate = {
            section_id: section_ids[(index + offset) % len(section_ids)]
            for index, section_id in enumerate(section_ids)
        }

    ablated = set(ablated_views)
    scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for view_name in VIEW_NAMES:
        keys = query[view_name]
        if view_name in ablated or not keys:
            continue
        placeholders = ",".join("?" for _ in keys)
        rows = connection.execute(
            f"""
            SELECT sf.section_id, sf.feature_value, fc.section_frequency
            FROM section_features sf JOIN feature_catalog fc
              ON fc.view_name=sf.view_name AND fc.feature_key=sf.feature_key
            WHERE sf.view_name=? AND sf.feature_key IN ({placeholders})
            """,
            [view_name, *sorted(keys)],
        )
        for raw_section_id, raw_value, raw_frequency in rows:
            target = str(raw_section_id)
            if control == "shuffled" and view_name != "lexical":
                target = rotate[target]
            idf = 1.0 + math.log(
                (len(section_ids) + 1) / (int(raw_frequency) + 1)
            )
            scores[target][view_name] += float(raw_value) * idf

    maxima = {
        view_name: max(
            (
                view_scores.get(view_name, 0.0)
                for view_scores in scores.values()
            ),
            default=0.0,
        )
        for view_name in VIEW_NAMES
    }
    base: dict[str, float] = {}
    for section_id, view_scores in scores.items():
        weighted: list[tuple[float, float]] = []
        for view_name, value in view_scores.items():
            if view_name in ablated or maxima[view_name] <= 0:
                continue
            weighted.append(
                (
                    VIEW_WEIGHTS[view_name],
                    min(1.0, max(0.0, value / maxima[view_name])),
                )
            )
        total_weight = sum(weight for weight, _ in weighted) or 1.0
        base[section_id] = (
            sum(weight * value for weight, value in weighted) / total_weight
        )

    final_scores = base
    if base and topology_steps > 0:
        frontier = sorted(
            base, key=lambda section_id: (-base[section_id], section_id)
        )[:TOPOLOGY_FRONTIER_BUDGET]
        placeholders = ",".join("?" for _ in frontier)
        rows = connection.execute(
            f"""
            SELECT section_id, view_name, feature_key
            FROM section_features WHERE section_id IN ({placeholders})
            """,
            frontier,
        )
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for raw_section_id, raw_view, raw_key in rows:
            view_name = str(raw_view)
            if view_name not in ablated:
                groups[(view_name, str(raw_key))].append(str(raw_section_id))
        current = dict(base)
        center = sum(current.values()) / len(current)
        for _ in range(topology_steps):
            deltas: dict[str, list[float]] = defaultdict(list)
            for members in groups.values():
                active = [member for member in members if member in current]
                if len(active) < 2:
                    continue
                group_mean = sum(current[member] for member in active) / len(active)
                for member in active:
                    deltas[member].append(group_mean - center)
            current = {
                section_id: (1.0 - TOPOLOGY_DAMPING) * base[section_id]
                + TOPOLOGY_DAMPING
                * (
                    score
                    + sum(deltas[section_id]) / max(1, len(deltas[section_id]))
                )
                for section_id, score in current.items()
            }
        final_scores = current

    ranked = sorted(
        final_scores, key=lambda section_id: (-final_scores[section_id], section_id)
    )[:limit]
    source_by_section = {
        str(section_id): str(source_uri)
        for section_id, source_uri in connection.execute(
            """
            SELECT sec.section_id, src.source_uri
            FROM sections sec JOIN sources src ON src.source_id=sec.source_id
            """
        )
    }
    return (
        [source_by_section[section_id] for section_id in ranked],
        offset if control == "shuffled" else 0,
        _search_id(
            catalog_sha256=catalog_sha256,
            goal=goal,
            control=control,
            control_seed=control_seed,
            ablated_views=ablated_views,
            topology_steps=topology_steps,
        ),
    )


def _metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, float | int]:
    count = len(rows)
    reciprocal = [
        0.0 if row["rank"] is None else 1.0 / int(row["rank"]) for row in rows
    ]
    return {
        "queries": count,
        "mrr": mean(reciprocal) if reciprocal else 0.0,
        "recall_at_1": (
            sum(row["rank"] == 1 for row in rows) / count if count else 0.0
        ),
        "recall_at_5": (
            sum(
                row["rank"] is not None and int(row["rank"]) <= 5
                for row in rows
            )
            / count
            if count
            else 0.0
        ),
        "missed_within_limit": sum(row["rank"] is None for row in rows),
    }


def _resolve_queries(
    connection: sqlite3.Connection, benchmark: Mapping[str, Any]
) -> list[dict[str, str]]:
    sources = [
        str(row[0])
        for row in connection.execute("SELECT source_uri FROM sources ORDER BY source_uri")
    ]
    resolved: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(benchmark.get("queries", [])):
        if not isinstance(raw, Mapping):
            raise ValueError(f"query {index} must be an object")
        query_id = str(raw.get("id") or "").strip()
        text = str(raw.get("query") or "").strip()
        query_source = str(raw.get("query_source_uri") or "").strip()
        suffix = _normal_path(str(raw.get("relevant_source_suffix") or "").strip())
        if not query_id or query_id in seen_ids or not text or not query_source or not suffix:
            raise ValueError(f"query {index} has incomplete or duplicate identity")
        matches = [source for source in sources if _normal_path(source).endswith(suffix)]
        if len(matches) != 1:
            raise ValueError(
                f"query {query_id} relevance suffix matched {len(matches)} catalog sources"
            )
        seen_ids.add(query_id)
        review_stratum = str(raw.get("review_stratum") or "").strip()
        resolved.append(
            {
                "id": query_id,
                "query": text,
                "query_source_uri": query_source,
                "relevant_source_uri": matches[0],
                "review_stratum": review_stratum,
            }
        )
    if not resolved:
        raise ValueError("benchmark requires a nonempty queries list")
    return resolved


def independent_replay_rank_ledger(
    database: str | Path,
    benchmark: Mapping[str, Any],
    *,
    catalog_sha256: str,
    control_seeds: Sequence[int],
    limit: int,
) -> dict[str, list[dict[str, Any]]]:
    """Return the complete arm ledger from an independent read-only SQL replay."""
    seeds = tuple(int(seed) for seed in control_seeds)
    if len(seeds) < 3 or len(set(seeds)) != len(seeds):
        raise ValueError("at least three distinct control seeds are required")
    if limit < 5:
        raise ValueError("limit must be at least 5")
    database_path = Path(database).resolve(strict=True)
    connection = sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True)
    try:
        queries = _resolve_queries(connection, benchmark)
        arm_runs: dict[str, list[dict[str, Any]]] = {}
        for arm_name, config in ARM_CONFIGS.items():
            runs: list[dict[str, Any]] = []
            run_seeds = seeds if config["control"] == "shuffled" else (0,)
            for seed in run_seeds:
                outcomes: list[dict[str, Any]] = []
                control_offset = 0
                for query in queries:
                    source_order, control_offset, search_id = _rank_sources(
                        connection,
                        goal=query["query"],
                        catalog_sha256=catalog_sha256,
                        control=str(config["control"]),
                        control_seed=seed,
                        ablated_views=config["ablate_views"],
                        topology_steps=int(config.get("topology_steps", TOPOLOGY_STEPS)),
                        limit=limit,
                    )
                    relevant = _normal_path(query["relevant_source_uri"])
                    rank = next(
                        (
                            index
                            for index, source in enumerate(source_order, start=1)
                            if _normal_path(source) == relevant
                        ),
                        None,
                    )
                    outcome = {
                        "query_id": query["id"],
                        "query_source_uri": query["query_source_uri"],
                        "relevant_source_uri": query["relevant_source_uri"],
                        "rank": rank,
                        "reciprocal_rank": 0.0 if rank is None else 1.0 / rank,
                        "search_id": search_id,
                    }
                    if arm_name in {
                        "full",
                        "lexical_only",
                        "no_intervention",
                        "no_topology",
                        "shuffled_binding",
                    }:
                        outcome["review_stratum"] = query["review_stratum"]
                    outcomes.append(outcome)
                runs.append(
                    {
                        "control_seed": seed,
                        "control_offset": control_offset,
                        "metrics": _metrics(outcomes),
                        "outcomes": outcomes,
                    }
                )
            arm_runs[arm_name] = runs
        return arm_runs
    finally:
        connection.close()
