from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from messi_history.parser import discover_product_urls, parse_product  # noqa: E402


FIXTURES = Path(__file__).parent / "fixtures"


class ParserTests(unittest.TestCase):
    def test_parses_structured_gbp_product(self) -> None:
        parsed = parse_product((FIXTURES / "product_in_stock.html").read_text(encoding="utf-8"))
        self.assertEqual(parsed.title, "Lionel Messi Official Back-Signed Barcelona Shirt")
        self.assertEqual(parsed.sku, "ICONS-MESSI-32897")
        self.assertEqual(parsed.price_gbp, Decimal("2000.00"))
        self.assertEqual(parsed.stock, "in_stock")
        self.assertFalse(parsed.removed)

    def test_parses_meta_price_and_visible_stock(self) -> None:
        parsed = parse_product((FIXTURES / "product_out_of_stock.html").read_text(encoding="utf-8"))
        self.assertEqual(parsed.price_gbp, Decimal("1750.00"))
        self.assertEqual(parsed.sku, "ARG-MESSI-10")
        self.assertEqual(parsed.stock, "out_of_stock")

    def test_detects_removed_page_without_calling_it_a_sale(self) -> None:
        parsed = parse_product((FIXTURES / "removed.html").read_text(encoding="utf-8"))
        self.assertTrue(parsed.removed)
        self.assertEqual(parsed.stock, "unknown")

    def test_discovers_only_icons_messi_product_urls(self) -> None:
        urls = discover_product_urls(
            (FIXTURES / "category.html").read_text(encoding="utf-8"),
            "https://www.icons.com/players/lionel-messi.html",
        )
        self.assertEqual(
            urls,
            [
                "https://www.icons.com/lionel-messi-official-back-signed-shirt-32897.html",
                "https://www.icons.com/lionel-messi-signed-argentina-jersey-12345.html",
            ],
        )


if __name__ == "__main__":
    unittest.main()
