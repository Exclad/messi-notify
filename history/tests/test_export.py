from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from messi_history.export import export_result  # noqa: E402
from messi_history.models import HistoryEvent  # noqa: E402
from messi_history.reconstruct import ReconstructionResult  # noqa: E402


class ExportTests(unittest.TestCase):
    def test_export_names_amount_as_advertised_not_sale_price(self) -> None:
        result = ReconstructionResult(
            events=[
                HistoryEvent(
                    event_type="probable_sale",
                    timestamp="20200101000000",
                    source_url="https://www.icons.com/lionel-messi-shirt-12345.html",
                    archive_url="https://web.archive.org/example",
                    title="Messi shirt",
                    sku="M10",
                    price_gbp=Decimal("2000.00"),
                    stock="out_of_stock",
                    evidence="Observed stock transition; not proof of a sale.",
                )
            ]
        )
        with tempfile.TemporaryDirectory() as directory:
            csv_path, json_path = export_result(result, Path(directory))
            with csv_path.open(encoding="utf-8-sig", newline="") as handle:
                row = next(csv.DictReader(handle))
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(row["advertised_price_gbp"], "2000.00")
        self.assertNotIn("sale_price_gbp", row)
        self.assertEqual(payload["events"][0]["advertised_price_gbp"], "2000.00")


if __name__ == "__main__":
    unittest.main()
