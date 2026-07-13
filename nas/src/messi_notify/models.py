from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re


@dataclass(frozen=True, slots=True)
class Product:
    source_id: str
    title: str
    url: str
    image_url: str | None
    current_price_pence: int
    old_price_pence: int | None
    currency: str
    stock: str
    badges: tuple[str, ...] = ()
    sku: str | None = None
    canonical_url: str | None = None
    signed_by: str | None = None
    product_type: str | None = None
    detail_availability: str | None = None
    detail_verified: bool = False
    verification_evidence: tuple[str, ...] = ()

    @property
    def snapshot_hash(self) -> str:
        data = asdict(self)
        data["badges"] = list(self.badges)
        encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        return sha256(encoded).hexdigest()

    def card_candidate(self, threshold_pence: int) -> bool:
        """Cheap, conservative filter applied before a bounded detail request."""
        name = " ".join(self.title.lower().split())
        is_messi = bool(re.search(r"\b(lionel\s+)?messi\b", name))
        is_signed = bool(re.search(r"\b(signed|autographed|hand[ -]?signed)\b", name))
        is_shirt = bool(re.search(r"\b(shirt|shirts|jersey|jerseys)\b", name))
        available = self.stock not in {"out_of_stock", "unavailable"}
        return (
            is_messi
            and is_signed
            and is_shirt
            and available
            and self.currency == "GBP"
            and self.current_price_pence <= threshold_pence
        )

    def qualifies(self, threshold_pence: int) -> bool:
        """Require both a qualifying card and corroborating detail-page evidence."""
        if not self.detail_verified or not self.card_candidate(threshold_pence):
            return False
        signer = (self.signed_by or "").lower()
        kind = (self.product_type or "").lower()
        signer_ok = bool(re.search(r"\b(lionel\s+)?messi\b", signer))
        type_ok = bool(re.search(r"\b(shirt|shirts|jersey|jerseys)\b", kind))
        detail_available = self.detail_availability not in {
            "out_of_stock",
            "unavailable",
        }
        return signer_ok and type_ok and detail_available
