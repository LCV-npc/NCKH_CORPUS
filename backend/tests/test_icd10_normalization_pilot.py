from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.icd10_normalizer import ICD10Normalizer
from core.ner_dict import normalize_match_text
from scripts.run_icd10_normalization_pilot import WeakRanker, _metrics, load_rows, run


class ICD10NormalizationPilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = ICD10Normalizer()

    def test_unambiguous_controlled_mapping_is_traceable(self):
        matches = self.index.retrieve("tăng huyết áp")
        self.assertEqual("ICD10:I10:base", matches[0]["concept_id"])
        self.assertTrue(matches[0]["exact"])
        self.assertIn(matches[0]["term_source"], {"icd10_v1.json", "concept_hierarchy_crosswalk_v1.json"})

    def test_heldout_surface_is_absent_and_results_remain_review_only(self):
        heldout = ICD10Normalizer(excluded_surfaces={"tăng huyết áp"})
        self.assertNotIn(normalize_match_text("tăng huyết áp"), heldout.exact)
        result = heldout.suggest("tăng huyết áp", "Bệnh nhân được ghi nhận tăng huyết áp.")
        self.assertEqual("SUGGESTION/UNCERTAIN", result["status"])
        self.assertFalse(result["auto_applied"])
        self.assertLessEqual(len(result["candidates"]), 3)
        self.assertTrue(all(not item["score_calibrated"] for item in result["candidates"]))

    def test_invalid_sentence_is_rejected(self):
        with self.assertRaises(ValueError):
            self.index.suggest("tăng huyết áp", "Không có bệnh được nhắc đến.")

    def test_silver_loader_rejects_fuzzy_and_bad_offsets(self):
        article = {"article_id": 1, "text": "Có tăng huyết áp.", "entities": [
            {"label": "DISEASE", "concept_id": "ICD10:I10:base", "text": "tăng huyết áp", "start": 3, "end": 16, "match_method": "exact"},
            {"label": "DISEASE", "concept_id": "ICD10:I10:base", "text": "tăng huyết áp", "start": 3, "end": 16, "match_method": "fuzzy_candidate"},
            {"label": "DISEASE", "concept_id": "ICD10:I10:base", "text": "sai", "start": 3, "end": 6, "match_method": "exact"}]}
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "train.jsonl").write_text(json.dumps(article, ensure_ascii=False) + "\n", encoding="utf-8")
            rows = load_rows(Path(directory), "train")
        self.assertEqual(1, len(rows))
        self.assertEqual("SILVER", rows[0]["annotation_status"])

    def test_metrics_count_unretrieved_as_misses(self):
        self.assertEqual({"n": 2, "recall_at_1": 0.5, "recall_at_3": 0.5,
                          "mrr": 0.5, "coverage": 0.5}, _metrics([1, None]))


if __name__ == "__main__":
    unittest.main()
