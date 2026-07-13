from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from .reconstruct import ReconstructionResult


EVENT_FIELDS = [
    "event_type",
    "timestamp",
    "source_url",
    "archive_url",
    "title",
    "sku",
    "advertised_price_gbp",
    "stock",
    "evidence",
]


def export_result(result: ReconstructionResult, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "history.csv"
    json_path = output_dir / "history.json"

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EVENT_FIELDS)
        writer.writeheader()
        writer.writerows(event.to_dict() for event in result.events)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "Public Wayback snapshots only; advertised prices are not confirmed transaction prices.",
        "labels": {
            "advertised_price": "A GBP price directly observed on a public archived listing.",
            "probable_sale": "An observed in-stock to out-of-stock transition; not proof of a sale.",
            "restock": "An observed out-of-stock to in-stock transition.",
            "unknown_removal": "A missing or removed listing; never treated as a confirmed sale.",
        },
        "product_urls": result.product_urls,
        "observations": [observation.to_dict() for observation in result.observations],
        "events": [event.to_dict() for event in result.events],
        "warnings": result.warnings,
    }
    with json_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return csv_path, json_path
