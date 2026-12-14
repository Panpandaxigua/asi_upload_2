# -*- coding: utf-8 -*-
"""install_live_options 必须以接口为准做「替换」，并把退役旧值留档。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from asi_field_sync import install_live_options

BUNDLED = {
    "product_type": {
        "label": "Product Type",
        "options": ["Sports, Fitness, & Outdoors", "Caps & Hats", "Drinkware"],
    },
    "material": {"label": "Material", "options": ["Felt", "Nylon"]},
    "product_color": {"label": "Color", "options": ["Navy Blue"]},
    "validation_rules": {"product_type_check": {"label": "Product Type 校验"}},
}


class InstallLiveOptionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bundled = self.root / "asi_options.json"
        self.bundled.write_text(json.dumps(BUNDLED, ensure_ascii=False), encoding="utf-8")
        self.target = self.root / "out" / "asi_options.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, catalog):
        return install_live_options(catalog, self.bundled, self.target)

    def _doc(self):
        return json.loads(self.target.read_text(encoding="utf-8"))

    def test_live_values_replace_stale_ones(self):
        result = self._run({"product_type": ["Sports & Fitness", "Headwear", "Drinkware"]})
        doc = self._doc()
        self.assertEqual(
            doc["product_type"]["options"], ["Sports & Fitness", "Headwear", "Drinkware"]
        )
        self.assertEqual(result["option_group_counts"]["product_type"], 3)
        self.assertEqual(result["retired_values"], 2)
        self.assertEqual(sorted(doc["retired_options"]["product_type"]),
                         sorted(["Sports, Fitness, & Outdoors", "Caps & Hats"]))

    def test_groups_without_live_values_are_left_alone(self):
        self._run({"product_type": ["Sports & Fitness"], "material": [], "unknown": ["x"]})
        doc = self._doc()
        self.assertEqual(doc["material"]["options"], ["Felt", "Nylon"])
        self.assertEqual(doc["product_color"]["options"], ["Navy Blue"])
        self.assertNotIn("unknown", doc)

    def test_retired_values_accumulate_across_runs(self):
        self._run({"product_type": ["Sports & Fitness", "Headwear", "Drinkware"]})
        first = self._doc()
        self.bundled.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
        second = self._run({"product_type": ["Sports & Fitness", "Drinkware"]})
        doc = self._doc()
        self.assertEqual(doc["product_type"]["options"], ["Sports & Fitness", "Drinkware"])
        self.assertIn("Headwear", doc["retired_options"]["product_type"])
        self.assertIn("Caps & Hats", doc["retired_options"]["product_type"])
        self.assertEqual(second["retired_counts"], {"product_type": 1})

    def test_validation_rules_are_preserved(self):
        self._run({"product_type": ["Sports & Fitness"]})
        self.assertIn("validation_rules", self._doc())

    def test_nothing_to_update_raises_and_keeps_file(self):
        with self.assertRaises(ValueError):
            self._run({"product_type": [], "material": []})
        self.assertFalse(self.target.exists())

    def test_duplicate_live_values_collapse(self):
        result = self._run({"product_type": ["Sports & Fitness", "Sports & Fitness", " sports & fitness "]})
        self.assertEqual(result["option_group_counts"]["product_type"], 1)
        self.assertEqual(self._doc()["product_type"]["options"], ["Sports & Fitness"])


if __name__ == "__main__":
    unittest.main()
