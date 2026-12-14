# -*- coding: utf-8 -*-
"""create_product 的产品类型匹配：认旧名、认新名、认 Code，且不会选中占位项。"""
from __future__ import annotations

import unittest

from asi_bot import AsiBot

OPTIONS = [
    {"value": "", "text": "Select a product type"},
    {"value": "$04x", "text": "Apparel & Performance Wear"},
    {"value": "$048", "text": "Sports & Fitness"},
    {"value": "$05z", "text": "Housewares"},
    {"value": "$2XM", "text": "Home Decor"},
]


class ProductTypeMatchTests(unittest.TestCase):
    def setUp(self):
        self.bot = AsiBot("00000", "u", "p")

    def match(self, wanted):
        return self.bot._match_product_type(OPTIONS, wanted)

    def test_placeholder_is_never_selected(self):
        value, text, how = self.match("")
        self.assertEqual((value, text, how), ("", "", ""))

    def test_exact_current_name(self):
        self.assertEqual(self.match("Sports & Fitness")[0], "$048")

    def test_exact_match_is_case_insensitive(self):
        self.assertEqual(self.match("sports & fitness")[0], "$048")

    def test_old_name_resolves_through_alias(self):
        value, text, how = self.match("Sports, Fitness, & Outdoors")
        self.assertEqual(value, "$048")
        self.assertEqual(text, "Sports & Fitness")
        self.assertTrue(how.startswith("alias"))

    def test_old_name_with_ampersand_variant(self):
        self.assertEqual(self.match("Home and Garden")[0], "$2XM")
        self.assertEqual(self.match("Kitchen & Dining")[0], "$05z")

    def test_contains_match(self):
        self.assertEqual(self.match("Apparel")[0], "$04x")

    def test_code_can_be_given_directly(self):
        value, text, how = self.match("$2XM")
        self.assertEqual((value, text, how), ("$2XM", "Home Decor", "code"))

    def test_unknown_value_returns_empty(self):
        self.assertEqual(self.match("Nonexistent Category"), ("", "", ""))

    def test_empty_option_list(self):
        self.assertEqual(self.bot._match_product_type([], "Sports & Fitness"), ("", "", ""))


if __name__ == "__main__":
    unittest.main()

