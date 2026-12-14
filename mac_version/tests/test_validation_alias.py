# -*- coding: utf-8 -*-
"""预检层：旧名走别名放行，真正退役的值给出可读提示。"""
from __future__ import annotations

import unittest

from tools import _eval_in_options_rule

OPTIONS = {
    "product_type": {"options": ["Sports & Fitness", "Headwear", "Drinkware"]},
    "product_color": {"options": ["Medium Blue", "Medium Red"]},
    "retired_options": {
        "product_type": ["Sports, Fitness, & Outdoors", "Caps & Hats"],
        "product_color": ["Navy Blue"],
    },
}


def row(**values):
    import pandas as pd

    return pd.Series(values)


class InOptionsAliasTests(unittest.TestCase):
    def test_current_value_passes(self):
        errors = _eval_in_options_rule(row(Product_Type="Headwear"), ["Product_Type"], "product_type", OPTIONS)
        self.assertEqual(errors, [])

    def test_old_name_is_accepted_through_alias(self):
        errors = _eval_in_options_rule(
            row(Product_Type="Sports, Fitness, & Outdoors"), ["Product_Type"], "product_type", OPTIONS
        )
        self.assertEqual(errors, [])

    def test_retired_value_with_alias_is_accepted(self):
        errors = _eval_in_options_rule(row(Product_Type="Caps & Hats"), ["Product_Type"], "product_type", OPTIONS)
        self.assertEqual(errors, [])

    def test_retired_value_without_alias_reports_clearly(self):
        errors = _eval_in_options_rule(row(Product_Color="Navy Blue"), ["Product_Color"], "product_color", OPTIONS)
        self.assertEqual(len(errors), 1)
        self.assertIn("下线", errors[0])
        self.assertIn("Navy Blue", errors[0])

    def test_unknown_value_still_errors(self):
        errors = _eval_in_options_rule(row(Product_Type="Spaceships"), ["Product_Type"], "product_type", OPTIONS)
        self.assertEqual(len(errors), 1)
        self.assertIn("不在可选项中", errors[0])

    def test_empty_cell_is_ignored(self):
        errors = _eval_in_options_rule(row(Product_Type=""), ["Product_Type"], "product_type", OPTIONS)
        self.assertEqual(errors, [])

    def test_multi_value_item_alias(self):
        errors = _eval_in_options_rule(
            row(Product_Color="Medium Blue,Caps & Hats"),
            ["Product_Color"],
            "product_type",
            OPTIONS,
            is_multi=True,
        )
        # Medium Blue 不是 product_type 的合法值，但 Caps & Hats 走别名放行
        self.assertEqual(len(errors), 1)
        self.assertIn("Medium Blue", errors[0])


class RemovedValuePrecheckTests(unittest.TestCase):
    """字段更新还没跑、老缓存里仍留着已删值的场景。"""

    STALE = {
        "product_type": {
            "options": [
                "Sports & Fitness",
                "Sports, Fitness, & Outdoors",
                "Holiday & Religious Items",
                "Other",
            ]
        }
    }

    def test_value_still_in_stale_cache_but_deleted_by_asi_errors(self):
        for value in ("Holiday & Religious Items", "Other"):
            errors = _eval_in_options_rule(row(Product_Type=value), ["Product_Type"], "product_type", self.STALE)
            self.assertEqual(len(errors), 1, value)
            self.assertIn("下线", errors[0])

    def test_renamed_value_in_stale_cache_passes(self):
        errors = _eval_in_options_rule(
            row(Product_Type="Sports, Fitness, & Outdoors"), ["Product_Type"], "product_type", self.STALE
        )
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
