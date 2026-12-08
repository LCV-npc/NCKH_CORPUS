"""Reproducible silver-only concept normalization pilot.

Run from backend/: python -m scripts.run_icd10_normalization_pilot --corpus ../text/corpus
Optional semantic arm: --embedding-model <local sentence-transformers model path>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np

from core.icd10_normalizer import ICD10Normalizer
from core.ner_context import _bounded_sentence
from core.ner_dict import HIERARCHY_CROSSWALK_PATH, normalize_match_text


def load_rows(corpus: Path, split: str) -> list[dict]:
    rows = []
    for line in (corpus / f"{split}.jsonl").read_text(encoding="utf-8").splitlines():
        article = json.loads(line)
        for entity in article.get("entities", []):
            if (entity.get("label") != "DISEASE" or not entity.get("concept_id", "").startswith("ICD10:")
                    or entity.get("match_method") in {"fuzzy", "fuzzy_candidate"}):
                continue
            start, end = entity["start"], entity["end"]
            if article["text"][start:end] != entity["text"]:
                continue
            left, right = _bounded_sentence(article["text"], start, end)
            rows.append({"article_id": article["article_id"], "mention": entity["text"],
                         "sentence": article["text"][left:right].strip(),
                         "concept_id": entity["concept_id"], "match_method": entity["match_method"],
                         "annotation_status": "SILVER", "source": article.get("source", ""),
                         "dictionary_version": article.get("dictionary", {}).get("dictionary_version", "")})
    return rows


def features(mention: str, sentence: str, candidate: dict) -> np.ndarray:
    mention_words = set(normalize_match_text(mention).split())
    candidate_words = set(normalize_match_text(candidate["matched_surface"]).split())
    context_words = set(normalize_match_text(sentence).split()) - mention_words
    union = mention_words | candidate_words
    return np.array([
        candidate["char_score"],
        len(mention_words & candidate_words) / max(1, len(union)),
        min(len(mention_words), len(candidate_words)) / max(1, max(len(mention_words), len(candidate_words))),
        len(context_words & candidate_words) / max(1, len(candidate_words)),
    ], dtype=np.float64)


class WeakRanker:
    """Pairwise logistic ranker trained on silver positives and hard negatives."""

    def __init__(self, weights: np.ndarray | None = None):
        self.weights = np.zeros(4, dtype=np.float64) if weights is None else weights

    def score(self, mention: str, sentence: str, candidate: dict) -> float:
        return float(self.weights @ features(mention, sentence, candidate))

    def fit(self, rows: list[dict], normalizer: ICD10Normalizer, *, epochs: int = 80) -> dict:
        pairs = []
        positives = 0
        for row in rows:
            candidates = normalizer.retrieve(row["mention"], limit=30)
            positive = next((c for c in candidates if c["concept_id"] == row["concept_id"]), None)
            if positive is None:
                continue
            positives += 1
            for negative in [c for c in candidates if c["concept_id"] != row["concept_id"]][:5]:
                pairs.append(features(row["mention"], row["sentence"], positive)
                             - features(row["mention"], row["sentence"], negative))
        if not pairs:
            return {"silver_rows": len(rows), "positive_retrieved": positives, "training_pairs": 0}
        matrix = np.stack(pairs)
        weights = np.zeros(matrix.shape[1], dtype=np.float64)
        for _ in range(epochs):
            margin = np.clip(matrix @ weights, -30, 30)
            gradient = matrix.T @ (1 / (1 + np.exp(margin))) / len(matrix) - 0.01 * weights
            weights += 0.5 * gradient
        self.weights = weights
        return {"silver_rows": len(rows), "positive_retrieved": positives, "training_pairs": len(pairs),
                "feature_weights": weights.round(5).tolist()}


def _metrics(ranks: list[int | None]) -> dict:
    n = len(ranks)
    return {"n": n, "recall_at_1": round(sum(r == 1 for r in ranks) / n, 4) if n else None,
            "recall_at_3": round(sum(r is not None and r <= 3 for r in ranks) / n, 4) if n else None,
            "mrr": round(sum(1 / r for r in ranks if r is not None) / n, 4) if n else None,
            "coverage": round(sum(r is not None for r in ranks) / n, 4) if n else None}


def evaluate(rows: list[dict], normalizer: ICD10Normalizer, ranker: WeakRanker,
             embedder=None) -> dict:
    ranks = {name: [] for name in ("exact_controlled", "character", "weak_ranker")}
    if embedder is not None:
        ranks["semantic_embedding"] = []
    examples = []
    for row in rows:
        candidates = normalizer.retrieve(row["mention"], limit=30)
        exact = [c for c in candidates if c["exact"]]
        orders = {"exact_controlled": exact, "character": candidates,
                  "weak_ranker": sorted(candidates, key=lambda c: -ranker.score(row["mention"], row["sentence"], c))}
        if embedder is not None and candidates:
            vectors = embedder.encode([row["mention"]] + [c["matched_surface"] for c in candidates], normalize_embeddings=True)
            orders["semantic_embedding"] = sorted(zip(candidates, vectors[1:]),
                key=lambda pair: -float(np.dot(vectors[0], pair[1])))
            orders["semantic_embedding"] = [c for c, _ in orders["semantic_embedding"]]
        elif embedder is not None:
            orders["semantic_embedding"] = []
        for name, ordered in orders.items():
            rank = next((i for i, c in enumerate(ordered, 1) if c["concept_id"] == row["concept_id"]), None)
            ranks[name].append(rank)
        if len(examples) < 20:
            examples.append({"article_id": row["article_id"], "mention": row["mention"],
                             "silver_concept_id": row["concept_id"],
                             "top3": [c["concept_id"] for c in orders["weak_ranker"][:3]]})
    return {"metrics": {name: _metrics(values) for name, values in ranks.items()}, "examples": examples}


def run(corpus: Path, output: Path, *, embedding_model: str | None = None, seed: int = 42) -> dict:
    manifest = json.loads((corpus / "corpus_manifest.json").read_text(encoding="utf-8"))
    if manifest.get("annotation_status") != "PROVISIONAL":
        raise ValueError("Pilot chỉ nhận corpus PROVISIONAL để tránh nhầm nhãn gold.")
    splits = {name: load_rows(corpus, name) for name in ("train", "dev", "test")}
    ids = {name: {r["article_id"] for r in rows} for name, rows in splits.items()}
    if any(ids[a] & ids[b] for a, b in (("train", "dev"), ("train", "test"), ("dev", "test"))):
        raise ValueError("Rò rỉ article_id giữa các tập.")
    # A held-out form must still have another known name for its concept;
    # otherwise no retrieval method can reach the target from this dictionary.
    full_index = ICD10Normalizer()
    alternative = {(term.concept_id, normalize_match_text(term.surface)) for term in full_index.terms}
    test_forms = sorted({normalize_match_text(r["mention"]) for r in splits["test"]
        if any(cid == r["concept_id"] and surface != normalize_match_text(r["mention"])
               for cid, surface in alternative)})
    rng = random.Random(seed)
    rng.shuffle(test_forms)
    heldout = set(test_forms)
    train = [r for r in splits["train"] if normalize_match_text(r["mention"]) not in heldout]
    test = [r for r in splits["test"] if normalize_match_text(r["mention"]) in heldout]
    dev = [r for r in splits["dev"] if normalize_match_text(r["mention"]) not in heldout]
    dev_heldout = [r for r in splits["dev"] if normalize_match_text(r["mention"]) in heldout]
    normalizer = ICD10Normalizer(excluded_surfaces=heldout)
    ranker = WeakRanker()
    training = ranker.fit(train, normalizer)
    embedder = None
    if embedding_model:
        from sentence_transformers import SentenceTransformer
        embedder = SentenceTransformer(embedding_model, local_files_only=True)
    dev_unseen = evaluate(dev_heldout, normalizer, ranker, embedder)
    character_dev = dev_unseen["metrics"]["character"]
    ranker_dev = dev_unseen["metrics"]["weak_ranker"]
    ranker_selected = bool(dev_heldout and ranker_dev["recall_at_1"] > character_dev["recall_at_1"]
                           and ranker_dev["recall_at_3"] >= character_dev["recall_at_3"])
    report = {"study_type": "weak_supervision_pilot", "labels": "SILVER/PROVISIONAL",
              "clinical_validation": False, "dictionary_version": normalizer.version,
              "crosswalk_sha256": hashlib.sha256(HIERARCHY_CROSSWALK_PATH.read_bytes()).hexdigest(),
              "corpus_manifest_sha256": hashlib.sha256((corpus / "corpus_manifest.json").read_bytes()).hexdigest(),
              "seed": seed, "split_counts": {name: len(rows) for name, rows in splits.items()},
              "evaluation_counts": {"train": len(train), "dev": len(dev), "dev_heldout": len(dev_heldout), "test_heldout": len(test),
                                    "heldout_surface_forms": len(heldout)},
              "heldout_surface_forms": sorted(heldout), "training": training,
              "model_selection": {"selected": "weak_ranker" if ranker_selected else "character",
                                  "selection_split": "dev_heldout", "rule": "ranker Recall@1 > character and Recall@3 >= character"},
              "semantic_embedding": {"status": "evaluated" if embedder else "not_available",
                                     "model": embedding_model},
              "dev": evaluate(dev, normalizer, ranker, embedder),
              "dev_heldout": dev_unseen,
              "test_heldout": evaluate(test, normalizer, ranker, embedder),
              "limitations": ["Nhãn do từ điển sinh, chưa được chuyên gia xác nhận.",
                              "Tập giữ lại chỉ đo các surface form hiện có trong corpus.",
                              "NER span được cung cấp sẵn; đây không phải đánh giá end-to-end."]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=Path("../text/corpus"))
    parser.add_argument("--output", type=Path, default=Path("../text/icd10_normalization_pilot.json"))
    parser.add_argument("--embedding-model", help="Local sentence-transformers model directory (optional)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(run(args.corpus, args.output, embedding_model=args.embedding_model, seed=args.seed), ensure_ascii=True)[:5000])
