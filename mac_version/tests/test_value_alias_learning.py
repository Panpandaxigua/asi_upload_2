# -*- coding: utf-8 -*-
"""自动学习「同一个 Code 被改名」的别名，供老 Excel 继续上传。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

import asi_value_aliases as ava
from asi_field_sync import install_value_aliases

RENAME_BEFORE = {"product_type": {"Sports & Fitness": "$048", "Headwear": "$040"}}
RENAME_AFTER = {"product_type": {"Athletic & Fitness": "$048", "Headwear": "$040"}}


class AliasLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = self.root / "asi_code_map.json"
        self.aliases = self.root / "asi_value_aliases.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write_store(self, data):
        self.store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _aliases(self):
        return json.loads(self.aliases.read_text(encoding="utf-8"))

    def test_first_run_only_records_the_snapshot(self):
        result = install_value_aliases(RENAME_AFTER, self.store, self.aliases)
        self.assertEqual(result["learned_values"], 0)
        self.assertTrue(self.store.exists())
        self.assertFalse(self.aliases.exists())
        self.assertEqual(json.loads(self.store.read_text(encoding="utf-8")), RENAME_AFTER)

    def test_same_code_with_new_label_becomes_an_alias(self):
        self._write_store(RENAME_BEFORE)
        result = install_value_aliases(RENAME_AFTER, self.store, self.aliases)
        self.assertEqual(result["learned_values"], 1)
        self.assertEqual(self._aliases(), {"product_type": {"Sports & Fitness": "Athletic & Fitness"}})

    def test_unchanged_labels_learn_nothing(self):
        self._write_store({"product_type": {"Headwear": "$040"}})
        result = install_value_aliases({"product_type": {"Headwear": "$040"}}, self.store, self.aliases)
        self.assertEqual(result["learned_values"], 0)

    def test_different_code_is_not_a_rename(self):
        self._write_store({"product_type": {"Sports & Fitness": "$048"}})
        result = install_value_aliases({"product_type": {"Sports & Fitness": "$049"}}, self.store, self.aliases)
        self.assertEqual(result["learned_values"], 0)

    def test_aliases_merge_with_existing_file(self):
        self._write_store({"product_type": {"Old A": "$048", "Old B": "$04x"}})
        self.aliases.write_text(
            json.dumps({"product_type": {"Legacy": "Headwear"}}, ensure_ascii=False), encoding="utf-8"
        )
        install_value_aliases({"product_type": {"New A": "$048", "New B": "$04x"}}, self.store, self.aliases)
        table = self._aliases()["product_type"]
        self.assertEqual(table["Legacy"], "Headwear")
        self.assertEqual(table["Old A"], "New A")
        self.assertEqual(table["Old B"], "New B")

    def test_non_dict_input_is_rejected(self):
        with self.assertRaises(ValueError):
            install_value_aliases([], self.store, self.aliases)


class RuntimeAliasTests(unittest.TestCase):
    """写盘后的别名要在下一次上传时立刻生效（resolve 会读盘）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.aliases_file = Path(self.tmp.name) / "asi_value_aliases.json"
        self._original = ava.ALIASES_FILE
        ava.ALIASES_FILE = self.aliases_file
        ava._RUNTIME_CACHE["mtime"] = None

    def tearDown(self):
        ava.ALIASES_FILE = self._original
        ava._RUNTIME_CACHE["mtime"] = None
        ava._RUNTIME_CACHE["data"] = {}
        self.tmp.cleanup()

    def _write(self, data):
        self.aliases_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # 保证 mtime 变化可被察觉
        stamp = self.aliases_file.stat().st_mtime
        os.utime(self.aliases_file, (stamp + 1, stamp + 1))

    def test_learned_alias_is_used(self):
        self._write({"product_type": {"Sports, Fitness, & Outdoors": "Athletic Fitness"}})
        self.assertEqual(ava.resolve("product_type", "sports fitness and outdoors"), "Athletic Fitness")

    def test_alias_chain_is_followed(self):
        self._write({"product_type": {"A Old": "B Mid", "B Mid": "C New"}})
        self.assertEqual(ava.resolve("product_type", "A Old"), "C New")

    def test_file_is_reloaded_when_it_changes(self):
        self._write({"product_type": {"A Old": "First"}})
        self.assertEqual(ava.resolve("product_type", "A Old"), "First")
        self._write({"product_type": {"A Old": "Second"}})
        self.assertEqual(ava.resolve("product_type", "A Old"), "Second")

    def test_hardcoded_aliases_still_work(self):
        self.assertFalse(self.aliases_file.exists())
        self.assertEqual(ava.resolve("product_type", "Caps & Hats"), "Headwear")


if __name__ == "__main__":
    unittest.main()
