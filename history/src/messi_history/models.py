from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any


ALLOWED_EVENT_TYPES = {
    "advertised_price",
    "probable_sale",
    "restock",
    "unknown_removal",
}


@dataclass(frozen=True)
class Snapshot:
    timestamp: str
    original_url: str
    status_code: int | None = None
    digest: str | None = None
    mime_type: str | None = None

    def archive_url(self, replay_base: str) -> str:
        return f"{replay_base.rstrip('/')}/{self.timestamp}id_/{self.original_url}"


@dataclass(frozen=True)
class ParsedProduct:
    title: str | None = None
    sku: str | None = None
    price_gbp: Decimal | None = None
    stock: str = "unknown"
    removed: bool = False


@dataclass(frozen=True)
class Observation:
    timestamp: str
    source_url: str
    archive_url: str
    capture_status: int | None
    title: str | None = None
    sku: str | None = None
    price_gbp: Decimal | None = None
    stock: str = "unknown"
    removed: bool = False

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["advertised_price_gbp"] = (
            format(self.price_gbp, ".2f") if self.price_gbp is not None else None
        )
        del result["price_gbp"]
        return result


@dataclass(frozen=True)
class HistoryEvent:
    event_type: str
    timestamp: str
    source_url: str
    archive_url: str
    title: str | None
    sku: str | None
    price_gbp: Decimal | None
    stock: str
    evidence: str

    def __post_init__(self) -> None:
        if self.event_type not in ALLOWED_EVENT_TYPES:
            raise ValueError(f"Unsupported evidence label: {self.event_type}")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["advertised_price_gbp"] = (
            format(self.price_gbp, ".2f") if self.price_gbp is not None else None
        )
        del result["price_gbp"]
        return result
