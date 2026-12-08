"""Review-only ICD-10 concept retrieval for an already detected disease span.

Scores are ranking scores, never probabilities or confirmed clinical codes.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ner_dict import DICT_DIR, HIERARCHY_CROSSWALK_PATH, normalize_match_text


def _grams(value: str) -> Counter[str]:
    value = f"  {normalize_match_text(value)}  "
    return Counter(value[i:i + 3] for i in range(max(0, len(value) - 2)))


def _cosine(left: Counter[str], right: Counter[str]) -> float:
    if not left or not right:
        return 0.0
    numerator = sum(count * right.get(key, 0) for key, count in left.items())
    return numerator / math.sqrt(sum(x * x for x in left.values()) * sum(x * x for x in right.values()))


@dataclass(frozen=True)
class Term:
    surface: str
    concept_id: str
    method: str
    source: str


class ICD10Normalizer:
    """Index only active, unambiguous ICD-10 names and controlled variants."""

    def __init__(self, path: Path = HIERARCHY_CROSSWALK_PATH, *, excluded_surfaces: set[str] | None = None):
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.version = payload["dictionary_version"]
        self.path = str(path)
        self.concepts: dict[str, dict[str, Any]] = {}
        self.terms: list[Term] = []
        self.excluded_surfaces = {normalize_match_text(x) for x in (excluded_surfaces or set())}
        for node in payload["hierarchy"]["nodes"]:
            if node.get("node_type") != "concept" or node.get("source") != "ICD10" or not node.get("active_for_ner"):
                continue
            concept_id = node["node_id"]
            self.concepts[concept_id] = {
                "concept_id": concept_id,
                "concept_code": node.get("code", ""),
                "canonical_term": node.get("canonical_term", ""),
                "name_en": node.get("name_en", ""),
                "source": node.get("provenance", {}),
            }
            self._add(Term(node["canonical_term"], concept_id, "exact", "icd10_v1.json"))
        for entry in payload["controlled_vocabulary"]["entries"]:
            if (entry.get("concept_id") in self.concepts and entry.get("active_for_ner")
                    and not entry.get("ambiguous") and entry.get("status") == "ACTIVE"):
                self._add(Term(entry["surface_form"], entry["concept_id"], entry["match_method"],
                               "concept_hierarchy_crosswalk_v1.json"))
        icd = json.loads((DICT_DIR / "icd10_v1.json").read_text(encoding="utf-8"))
        for entry in icd["entries"]:
            if entry.get("id") in self.concepts and entry.get("active_for_ner") and not entry.get("ambiguous"):
                for alias in entry.get("aliases", []):
                    if isinstance(alias, str):
                        self._add(Term(alias, entry["id"], "alias", "icd10_v1.json"))
        self.exact: dict[str, set[str]] = defaultdict(set)
        self.exact_term_indexes: dict[str, list[int]] = defaultdict(list)
        self.postings: dict[str, set[int]] = defaultdict(set)
        self.term_grams: list[Counter[str]] = []
        for index, term in enumerate(self.terms):
            normalized = normalize_match_text(term.surface)
            self.exact[normalized].add(term.concept_id)
            self.exact_term_indexes[normalized].append(index)
            grams = _grams(term.surface)
            self.term_grams.append(grams)
            for gram in grams:
                self.postings[gram].add(index)

    def _add(self, term: Term) -> None:
        if normalize_match_text(term.surface) and normalize_match_text(term.surface) not in self.excluded_surfaces:
            self.terms.append(term)

    def retrieve(self, mention: str, *, limit: int = 30) -> list[dict[str, Any]]:
        """Return concept candidates using an inverted character trigram index."""
        key = normalize_match_text(mention)
        if not key:
            return []
        grams = _grams(key)
        overlap: Counter[int] = Counter()
        for gram, count in grams.items():
            for index in self.postings.get(gram, ()):
                overlap[index] += min(count, self.term_grams[index][gram])
        # Bound detailed similarity work but retain every exact match.
        indexes = [i for i, _ in overlap.most_common(max(200, limit * 12))]
        indexes.extend(self.exact_term_indexes.get(key, ()))
        best: dict[str, dict[str, Any]] = {}
        for index in set(indexes):
            term = self.terms[index]
            char_score = _cosine(grams, self.term_grams[index])
            exact = int(key == normalize_match_text(term.surface))
            candidate = {**self.concepts[term.concept_id], "matched_surface": term.surface,
                         "match_method": term.method, "term_source": term.source,
                         "char_score": round(char_score, 6), "exact": exact}
            old = best.get(term.concept_id)
            if old is None or (exact, char_score) > (old["exact"], old["char_score"]):
                best[term.concept_id] = candidate
        return sorted(best.values(), key=lambda c: (-c["exact"], -c["char_score"], c["concept_id"]))[:limit]

    def suggest(self, mention: str, sentence: str, *, ranker: Any = None,
                embedder: Any = None, max_candidates: int = 3) -> dict[str, Any]:
        mention_key = normalize_match_text(mention)
        sentence_key = normalize_match_text(sentence)
        if not mention_key or not sentence_key or f" {mention_key} " not in f" {sentence_key} ":
            raise ValueError("Cụm bệnh phải xuất hiện trong câu chứa nó.")
        candidates = self.retrieve(mention)
        for candidate in candidates:
            candidate["semantic_score"] = None
            candidate["rank_score"] = candidate["char_score"]
            candidate["score_type"] = "character_similarity"
            candidate["score_calibrated"] = False
            candidate["review_state"] = "SUGGESTION/UNCERTAIN"
        if embedder is not None and candidates:
            vectors = embedder.encode([mention] + [c["matched_surface"] for c in candidates], normalize_embeddings=True)
            for candidate, vector in zip(candidates, vectors[1:]):
                candidate["semantic_score"] = float(sum(float(a) * float(b) for a, b in zip(vectors[0], vector)))
        if ranker is not None:
            for candidate in candidates:
                candidate["rank_score"] = float(ranker.score(mention, sentence, candidate))
                candidate["score_type"] = "weak_ranker"
        candidates.sort(key=lambda c: (-c["rank_score"], -c["char_score"], c["concept_id"]))
        exact_ids = self.exact.get(normalize_match_text(mention), set())
        return {"mention": mention, "sentence": sentence, "status": "SUGGESTION/UNCERTAIN",
                "auto_applied": False, "exact_mapping_available": len(exact_ids) == 1,
                "dictionary_version": self.version, "candidates": candidates[:min(max_candidates, 3)]}
