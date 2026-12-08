"""Tests for assertion context and source-backed concept relations."""

import json
import unittest
from pathlib import Path

from core.ner_context import assess_entity_context
from core.ner_dict import get_dictionary_runtime_status
from core.ner_engine import run_ner


class ContextAndHierarchyTests(unittest.TestCase):
    def test_context_rules_are_explainable_and_local(self):
        cases = (
            ("Không có tăng huyết áp.", "NEGATED", "PATIENT"),
            ("Nghi ngờ tăng huyết áp.", "POSSIBLE", "PATIENT"),
            ("Tiền sử tăng huyết áp.", "HISTORICAL", "PATIENT"),
            ("Mẹ bị tăng huyết áp.", "FAMILY_HISTORY", "FAMILY"),
            ("Chưa loại trừ tăng huyết áp.", "POSSIBLE", "PATIENT"),
            ("Tăng huyết áp được xác định.", "PRESENT", "PATIENT"),
        )
        for text, expected_assertion, expected_experiencer in cases:
            start = text.find("tăng huyết áp")
            context = assess_entity_context(text, start, start + len("tăng huyết áp"))
            self.assertEqual(expected_assertion, context["assertion"])
            self.assertEqual(expected_experiencer, context["experiencer"])
            self.assertTrue(context["context_confidence"] > 0)

    def test_ner_keeps_mention_and_adds_context_metadata(self):
        _, _, entities, log = run_ner("Không có tăng huyết áp.", include_suggestions=False)
        self.assertEqual(1, len(entities))
        self.assertEqual("NEGATED", entities[0]["assertion"])
        self.assertEqual("NOT_CURRENT", entities[0]["certainty"])
        self.assertEqual(1, log["context_summary"]["assertion_counts"]["NEGATED"])

    def test_hierarchy_and_crosswalk_are_manifested_without_external_inference(self):
        dictionary_dir = Path(__file__).resolve().parents[1] / "core" / "Tu Dien Y Hoc"
        manifest = json.loads((dictionary_dir / "manifest_v1.json").read_text(encoding="utf-8"))
        spec = manifest["files"]["hierarchy_crosswalk"]
        payload = json.loads((dictionary_dir / spec["path"]).read_text(encoding="utf-8"))
        self.assertEqual("concept_hierarchy_crosswalk", payload["kind"])
        self.assertEqual(spec["count"], len(payload["hierarchy"]["nodes"]))
        self.assertNotIn("controlled_vocabulary", manifest["files"])
        self.assertEqual(spec["controlled_variants"], len(payload["controlled_vocabulary"]["entries"]))
        source = json.loads((dictionary_dir / "icd10_v1.json").read_text(encoding="utf-8"))
        names = {entry["id"]: entry.get("name_en", "") for entry in source["entries"]}
        actual = {
            node["node_id"]: node["name_en"]
            for node in payload["hierarchy"]["nodes"]
            if node["source"] == "ICD10" and node["node_type"] == "concept"
        }
        self.assertEqual(names, actual)
        self.assertGreater(len(payload["hierarchy"]["edges"]), 0)
        self.assertGreater(payload["counts"]["verified_crosswalks"], 0)
        self.assertEqual([], payload["external_crosswalks"]["entries"])

    def test_runtime_metadata_exposes_hierarchy_counts(self):
        status = get_dictionary_runtime_status()
        self.assertTrue(status["available"])
        self.assertTrue(status["hierarchy_crosswalk_file"])
        self.assertEqual(status["hierarchy_crosswalk_file"], status["controlled_vocabulary_file"])
        self.assertGreater(status["hierarchy_crosswalk_counts"]["nodes"], 0)


if __name__ == "__main__":
    unittest.main()
