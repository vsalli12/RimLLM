import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import curate_glossary as curator


class CurationTests(unittest.TestCase):
    def test_exact_filter_and_length_limits(self):
        item = {"defTag": "ThingDef"}
        self.assertTrue(curator.omit("Wall", item))
        self.assertFalse(curator.omit("void metal wall", item))
        self.assertTrue(curator.omit("Crashlanded", {"defTag": "ScenarioDef"}))
        self.assertEqual(curator.compact("Teleport.", "Teleport to another location."), "Teleport.")
        self.assertIsNone(curator.compact("word " * 25, "word " * 21))

    @patch("curate_glossary.requests.post")
    def test_invalid_batch_cannot_silently_drop_terms(self, post):
        post.return_value.json.return_value = {"message": {"content": "{}"}}
        with self.assertRaises(ValueError):
            curator.classify({"term": {"defTag": "ThingDef", "description": "Lore"}})

    @patch("curate_glossary.classify")
    def test_resume_keeps_existing_work_and_remembers_omissions(self, classify):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = {key: {"defTag": "ThingDef", "description": "Original description."}
                      for key in ("wall", "old", "new", "ordinary", "later")}
            output = root / "glossary_curated.json"
            original = {key: source[key] for key in ("wall", "old")}
            curator.save(root / "glossary_total.json", source)
            curator.save(output, original)
            curator.curate(root, 8, dry_run=True)
            self.assertEqual(json.loads(output.read_text()), original)
            classify.assert_not_called()
            classify.side_effect = [{"new": "Short.", "ordinary": ""}, {"later": "Lore."}]
            curator.curate(root, 8, limit=2)
            curator.curate(root, 8)
            curator.curate(root, 8)
            self.assertEqual([list(call.args[0]) for call in classify.call_args_list],
                             [["new", "ordinary"], ["later"]])
            self.assertEqual(set(json.loads(output.read_text())), {"old", "new", "later"})
            backup = root / "glossary_curated.original.json"
            self.assertEqual(json.loads(backup.read_text()), original)
