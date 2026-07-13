from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from messi_history.models import Observation  # noqa: E402
from messi_history.reconstruct import derive_events  # noqa: E402


def observation(timestamp: str, *, stock: str, removed: bool = False, price: str | None = None) -> Observation:
    return Observation(
        timestamp=timestamp,
        source_url="https://www.icons.com/lionel-messi-shirt-12345.html",
        archive_url=f"https://web.archive.org/web/{timestamp}id_/https://www.icons.com/lionel-messi-shirt-12345.html",
        capture_status=404 if removed else 200,
        title="Messi shirt" if not removed else None,
        sku="M10" if not removed else None,
        price_gbp=Decimal(price) if price else None,
        stock=stock,
        removed=removed,
    )


class EventTests(unittest.TestCase):
    def test_direct_price_and_stock_transitions_get_separate_labels(self) -> None:
        events = derive_events(
            [
                observation("20200101000000", stock="in_stock", price="2000"),
                observation("20200201000000", stock="out_of_stock", price="2000"),
                observation("20200301000000", stock="in_stock", price="1800"),
            ]
        )
        self.assertEqual(
            [event.event_type for event in events],
            ["advertised_price", "advertised_price", "probable_sale", "advertised_price", "restock"],
        )
        self.assertNotIn("confirmed_sale", [event.event_type for event in events])

    def test_removal_is_unknown_and_resets_stock_chain(self) -> None:
        events = derive_events(
            [
                observation("20200101000000", stock="in_stock", price="2000"),
                observation("20200201000000", stock="unknown", removed=True),
                observation("20200301000000", stock="out_of_stock", price="2000"),
            ]
        )
        self.assertEqual(
            [event.event_type for event in events],
            ["advertised_price", "unknown_removal", "advertised_price"],
        )


if __name__ == "__main__":
    unittest.main()
