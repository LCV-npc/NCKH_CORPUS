"""Deterministic assertion and context rules for dictionary NER.

The dictionary decides *what* span may be a concept.  This module records
what the surrounding sentence says about that span.  It deliberately keeps
the concept in the result: negated and uncertain mentions are still useful
for review, but downstream consumers can filter them using ``assertion`` and
``experiencer``.

The rules are conservative, local to the containing sentence and explainable.
Their scores are heuristic context scores, not calibrated probabilities.
"""

from __future__ import annotations

import re
from typing import Any, Iterable


_SENTENCE_BOUNDARY = re.compile(r"[.!?;:\n\r]+")

# Longer and more specific phrases must be checked before their shorter
# prefixes.  ``không loại trừ`` and ``chưa loại trừ`` are explicitly
# uncertainty cues, not negation cues.
_CUE_RULES: tuple[tuple[str, str, str, str], ...] = (
    ("POSSIBLE", "CERTAINTY", "không loại trừ", "negative_exclusion"),
    ("POSSIBLE", "CERTAINTY", "chưa loại trừ", "negative_exclusion"),
    ("POSSIBLE", "CERTAINTY", "nghi ngờ", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "có khả năng", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "có thể", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "gợi ý", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "theo dõi", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "suspected", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "possible", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "probable", "uncertainty"),
    ("POSSIBLE", "CERTAINTY", "likely", "uncertainty"),
    ("NEGATED", "ASSERTION", "không có dấu hiệu", "negation"),
    ("NEGATED", "ASSERTION", "không ghi nhận", "negation"),
    ("NEGATED", "ASSERTION", "không mắc", "negation"),
    ("NEGATED", "ASSERTION", "không bị", "negation"),
    ("NEGATED", "ASSERTION", "không có", "negation"),
    ("NEGATED", "ASSERTION", "chưa có", "negation"),
    ("NEGATED", "ASSERTION", "âm tính với", "negation"),
    ("NEGATED", "ASSERTION", "loại trừ", "negation"),
    ("NEGATED", "ASSERTION", "không", "negation"),
    ("NEGATED", "ASSERTION", "no evidence of", "negation"),
    ("NEGATED", "ASSERTION", "negative for", "negation"),
    ("NEGATED", "ASSERTION", "without", "negation"),
    ("HISTORICAL", "ASSERTION", "tiền sử", "historical"),
    ("HISTORICAL", "ASSERTION", "tiền căn", "historical"),
    ("HISTORICAL", "ASSERTION", "đã từng", "historical"),
    ("HISTORICAL", "ASSERTION", "trước đây", "historical"),
    ("HISTORICAL", "ASSERTION", "history of", "historical"),
    ("HYPOTHETICAL", "ASSERTION", "nếu", "hypothetical"),
    ("HYPOTHETICAL", "ASSERTION", "nguy cơ", "hypothetical"),
    ("HYPOTHETICAL", "ASSERTION", "risk of", "hypothetical"),
    ("FAMILY_HISTORY", "EXPERIENCER", "tiền sử gia đình", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "gia đình có", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "mẹ mắc", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "bố mắc", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "cha mắc", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "mẹ bị", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "bố bị", "family"),
    ("FAMILY_HISTORY", "EXPERIENCER", "family history of", "family"),
)

_PRECEDING_ONLY_KINDS = {"negation", "historical", "family", "hypothetical"}
_MAX_CONTEXT_CHARS = 180


def _bounded_sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """Return the containing sentence span, capped around the entity."""
    left_boundary = 0
    for match in _SENTENCE_BOUNDARY.finditer(text, 0, start):
        left_boundary = match.end()
    right_match = _SENTENCE_BOUNDARY.search(text, end)
    right_boundary = right_match.start() if right_match else len(text)
    left = max(left_boundary, start - _MAX_CONTEXT_CHARS)
    right = min(right_boundary, end + _MAX_CONTEXT_CHARS)
    return left, right


def _word_pattern(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in phrase.casefold().split()]
    # Separators tolerate PDF line breaks and repeated whitespace, while the
    # surrounding lookarounds prevent matching inside another word.
    separator = r"[\s]+"
    return re.compile(
        rf"(?<![\w]){separator.join(parts)}(?![\w])",
        flags=re.IGNORECASE | re.UNICODE,
    )


_COMPILED_RULES = tuple((status, field, _word_pattern(phrase), kind, phrase) for status, field, phrase, kind in _CUE_RULES)


def assess_entity_context(text: str, start: int, end: int) -> dict[str, Any]:
    """Assess assertion, certainty and experiencer around one source span."""
    if not text or start < 0 or end <= start or end > len(text):
        return {
            "assertion": "PRESENT",
            "certainty": "CERTAIN",
            "experiencer": "PATIENT",
            "context_confidence": 0.5,
            "context_cues": [],
            "context_window": "",
        }

    left, right = _bounded_sentence(text, start, end)
    sentence = text[left:right]
    entity_start = start - left
    entity_end = end - left
    cues: list[dict[str, Any]] = []

    for status, field, pattern, kind, phrase in _COMPILED_RULES:
        for match in pattern.finditer(sentence):
            # A cue inside the entity itself is not context.  A cue after an
            # entity is useful for certainty ("X, nghi ngờ"), but not for
            # negation/history/family rules which conventionally scope left.
            if match.start() >= entity_start and match.end() <= entity_end:
                continue
            if kind in _PRECEDING_ONLY_KINDS and match.end() > entity_start:
                continue
            if kind == "uncertainty" and match.start() > entity_end:
                # A short postposed cue is allowed; distant later clauses are
                # excluded by the sentence and bounded-window limits.
                if match.start() - entity_end > 60:
                    continue
            cues.append({
                "status": status,
                "field": field,
                "cue": phrase,
                "kind": kind,
                "start": left + match.start(),
                "end": left + match.end(),
                "direction": "preceding" if match.end() <= entity_start else "following",
            })

    # Prefer the most specific cue and the cue closest to the entity.  The
    # explicit exclusion phrases must win over the generic "không" rule.
    def cue_rank(cue: dict[str, Any]) -> tuple[int, int, int]:
        specific = len(str(cue["cue"]).split())
        distance = abs(int(cue["start"]) - start)
        status_priority = {
            "FAMILY_HISTORY": 5,
            "POSSIBLE": 4,
            "NEGATED": 3,
            "HISTORICAL": 2,
            "HYPOTHETICAL": 1,
        }.get(str(cue["status"]), 0)
        return (specific, status_priority, -distance)

    selected_status = "PRESENT"
    selected_experiencer = "PATIENT"
    if cues:
        family = [cue for cue in cues if cue["status"] == "FAMILY_HISTORY"]
        if family:
            selected_status = "FAMILY_HISTORY"
            selected_experiencer = "FAMILY"
        else:
            selected_status = max(cues, key=cue_rank)["status"]
    certainty = "UNCERTAIN" if selected_status in {"POSSIBLE", "HYPOTHETICAL"} else "CERTAIN"
    if selected_status in {"NEGATED", "HISTORICAL", "FAMILY_HISTORY"}:
        certainty = "NOT_CURRENT"

    context_confidence = 0.99 if cues else 0.95
    return {
        "assertion": selected_status,
        "certainty": certainty,
        "experiencer": selected_experiencer,
        "context_confidence": context_confidence,
        "context_cues": cues,
        "context_window": text[left:right],
    }


def annotate_entities(text: str, entities: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return copied entities with explainable context metadata."""
    annotated: list[dict[str, Any]] = []
    for entity in entities:
        item = dict(entity)
        item.update(assess_entity_context(text, int(item["start"]), int(item["end"])))
        annotated.append(item)
    return annotated
