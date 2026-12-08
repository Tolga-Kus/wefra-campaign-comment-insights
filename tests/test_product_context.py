import unittest

from campaign_insights.db import _product_use


class ProductContextTests(unittest.TestCase):
    def test_product_context_preserves_priority_and_null_fallbacks(self):
        for raw, expected in [
            ('{"category":"A","indication":"B"}', "A"),
            ('{"category":null,"indication":"B","product_category":"C"}', "B"),
            ('{"product_category":"C"}', "C"),
            ('{"category":"","indication":"B"}', ""),
            ('{}', ""),
            (None, ""),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(_product_use(raw), expected)
