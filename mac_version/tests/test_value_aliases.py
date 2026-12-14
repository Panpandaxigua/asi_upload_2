# -*- coding: utf-8 -*-
"""asi_value_aliases：ASI 改文案后旧值仍能落到同一 Code 的别名表。"""
from __future__ import annotations

import unittest

from asi_value_aliases import (
    aliases_for,
    hint,
    is_removed,
    norm,
    removed_hint,
    resolve,
)


class NormTests(unittest.TestCase):
    def test_normalizes_case_punctuation_and_ampersand(self):
        self.assertEqual(norm("Sports, Fitness, & Outdoors"), "sports fitness and outdoors")
        self.assertEqual(norm("  SPORTS &   FITNESS "), "sports and fitness")
        self.assertEqual(norm(""), "")
        self.assertEqual(norm(None), "")

    def test_equal_forms_collapse(self):
        self.assertEqual(norm("Bags & Luggage"), norm("bags and luggage"))
        self.assertEqual(norm("Toys, Games, & Novelties"), norm("toys games and novelties"))


class ResolveTests(unittest.TestCase):
    def test_known_aliases(self):
        self.assertEqual(resolve("product_type", "Sports, Fitness, & Outdoors"), "Sports & Fitness")
        self.assertEqual(resolve("product_type", "caps & hats"), "Headwear")
        self.assertEqual(resolve("product_type", "Bags & Luggage"), "Bags & Totes")

    def test_current_value_is_not_an_alias(self):
        self.assertEqual(resolve("product_type", "Sports & Fitness"), "")
        self.assertEqual(resolve("product_type", "Drinkware"), "")

    def test_unknown_group_has_no_aliases(self):
        self.assertEqual(resolve("country", "Africa"), "")
        self.assertEqual(aliases_for("nope"), {})

    def test_hint_text_mentions_target(self):
        message = hint("product_type", "Home & Garden")
        self.assertIn("Home Decor", message)
        self.assertEqual(hint("product_type", "Drinkware"), "")


class RemovedValueTests(unittest.TestCase):
    def test_values_asi_deleted_are_flagged(self):
        self.assertTrue(is_removed("product_type", "Holiday & Religious Items"))
        self.assertTrue(is_removed("product_type", "Other"))
        self.assertTrue(is_removed("product_type", "holiday and religious items"))

    def test_current_values_are_not_removed(self):
        self.assertFalse(is_removed("product_type", "Sports & Fitness"))
        self.assertFalse(is_removed("product_type", "Drinkware"))
        self.assertFalse(is_removed("country", "Other"))

    def test_removed_hint_is_actionable(self):
        message = removed_hint("product_type", "Other")
        self.assertIn("下线", message)
        self.assertEqual(removed_hint("product_type", "Drinkware"), "")


if __name__ == "__main__":
    unittest.main()
