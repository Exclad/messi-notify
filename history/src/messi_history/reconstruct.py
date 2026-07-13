from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .archive import ArchiveError, WaybackClient
from .models import HistoryEvent, Observation, Snapshot
from .parser import discover_product_urls, parse_product


@dataclass
class ReconstructionResult:
    category_snapshots: list[Snapshot] = field(default_factory=list)
    product_snapshots: list[Snapshot] = field(default_factory=list)
    product_urls: list[str] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    events: list[HistoryEvent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class HistoryReconstructor:
    def __init__(self, client: WaybackClient, warn: Callable[[str], None] | None = None) -> None:
        self.client = client
        self.warn = warn or (lambda _message: None)

    def run(
        self,
        *,
        category_urls: list[str],
        product_urls: list[str],
        date_from: str | None,
        date_to: str | None,
        max_snapshots: int,
        max_products: int,
        newest_first: bool = False,
    ) -> ReconstructionResult:
        result = ReconstructionResult()
        discovered: set[str] = set(product_urls)

        for category_url in category_urls:
            try:
                snapshots = self.client.list_snapshots(
                    category_url,
                    date_from=date_from,
                    date_to=date_to,
                    max_snapshots=max_snapshots,
                    newest_first=newest_first,
                )
            except ArchiveError as exc:
                self._warning(result, str(exc))
                continue
            result.category_snapshots.extend(snapshots)
            for snapshot in snapshots:
                if snapshot.status_code not in (None, 200):
                    continue
                try:
                    response = self.client.fetch_snapshot(snapshot)
                except ArchiveError as exc:
                    self._warning(result, str(exc))
                    continue
                if response.status != 200:
                    self._warning(result, f"Archive replay returned HTTP {response.status}: {snapshot.archive_url(self.client.replay_base)}")
                    continue
                html = _decode_html(response.body, response.headers.get("Content-Type"))
                discovered.update(discover_product_urls(html, category_url))
                if len(discovered) >= max_products:
                    break
            if len(discovered) >= max_products:
                break

        # Explicit URLs are intentional inputs and therefore take priority over
        # category discoveries when the configured product bound is reached.
        ordered_products = list(dict.fromkeys(product_urls))
        ordered_products.extend(sorted(discovered.difference(ordered_products)))
        ordered_products = ordered_products[:max_products]
        result.product_urls = ordered_products
        for product_url in ordered_products:
            try:
                snapshots = self.client.list_snapshots(
                    product_url,
                    date_from=date_from,
                    date_to=date_to,
                    max_snapshots=max_snapshots,
                    newest_first=newest_first,
                )
            except ArchiveError as exc:
                self._warning(result, str(exc))
                continue
            result.product_snapshots.extend(snapshots)
            for snapshot in snapshots:
                archive_url = snapshot.archive_url(self.client.replay_base)
                if snapshot.status_code in {404, 410}:
                    result.observations.append(
                        Observation(
                            timestamp=snapshot.timestamp,
                            source_url=product_url,
                            archive_url=archive_url,
                            capture_status=snapshot.status_code,
                            stock="unknown",
                            removed=True,
                        )
                    )
                    continue
                if snapshot.status_code not in (None, 200):
                    self._warning(result, f"Skipped non-product capture HTTP {snapshot.status_code}: {archive_url}")
                    continue
                try:
                    response = self.client.fetch_snapshot(snapshot)
                except ArchiveError as exc:
                    self._warning(result, str(exc))
                    continue
                if response.status in {404, 410}:
                    result.observations.append(
                        Observation(
                            timestamp=snapshot.timestamp,
                            source_url=product_url,
                            archive_url=archive_url,
                            capture_status=response.status,
                            stock="unknown",
                            removed=True,
                        )
                    )
                    continue
                if response.status != 200:
                    self._warning(result, f"Archive replay returned HTTP {response.status}: {archive_url}")
                    continue
                parsed = parse_product(_decode_html(response.body, response.headers.get("Content-Type")))
                result.observations.append(
                    Observation(
                        timestamp=snapshot.timestamp,
                        source_url=product_url,
                        archive_url=archive_url,
                        capture_status=response.status,
                        title=parsed.title,
                        sku=parsed.sku,
                        price_gbp=parsed.price_gbp,
                        stock=parsed.stock,
                        removed=parsed.removed,
                    )
                )

        result.observations.sort(key=lambda item: (item.source_url, item.timestamp))
        result.events = derive_events(result.observations)
        return result

    def _warning(self, result: ReconstructionResult, message: str) -> None:
        result.warnings.append(message)
        self.warn(message)


def derive_events(observations: list[Observation]) -> list[HistoryEvent]:
    events: list[HistoryEvent] = []
    previous_stock: dict[str, str] = {}
    last_identity: dict[str, tuple[str | None, str | None]] = {}
    for observation in sorted(observations, key=lambda item: (item.source_url, item.timestamp)):
        prior_title, prior_sku = last_identity.get(observation.source_url, (None, None))
        title = observation.title or prior_title
        sku = observation.sku or prior_sku
        if observation.title or observation.sku:
            last_identity[observation.source_url] = (title, sku)

        if observation.removed:
            events.append(
                _event(
                    observation,
                    event_type="unknown_removal",
                    title=title,
                    sku=sku,
                    evidence="The archived product page was missing or explicitly marked removed; no sale is inferred.",
                )
            )
            previous_stock.pop(observation.source_url, None)
            continue

        if observation.price_gbp is not None:
            events.append(
                _event(
                    observation,
                    event_type="advertised_price",
                    title=title,
                    sku=sku,
                    evidence="GBP price directly observed on the archived public listing; this is not a transaction price.",
                )
            )

        prior_stock = previous_stock.get(observation.source_url)
        if prior_stock == "in_stock" and observation.stock == "out_of_stock":
            events.append(
                _event(
                    observation,
                    event_type="probable_sale",
                    title=title,
                    sku=sku,
                    evidence="Public stock changed from observed in-stock to observed out-of-stock; this may also reflect withdrawal or inventory changes.",
                )
            )
        elif prior_stock == "out_of_stock" and observation.stock == "in_stock":
            events.append(
                _event(
                    observation,
                    event_type="restock",
                    title=title,
                    sku=sku,
                    evidence="Public stock changed from observed out-of-stock to observed in-stock.",
                )
            )
        if observation.stock in {"in_stock", "out_of_stock"}:
            previous_stock[observation.source_url] = observation.stock

    events.sort(key=lambda item: (item.timestamp, item.source_url, item.event_type))
    return events


def _event(
    observation: Observation,
    *,
    event_type: str,
    title: str | None,
    sku: str | None,
    evidence: str,
) -> HistoryEvent:
    return HistoryEvent(
        event_type=event_type,
        timestamp=observation.timestamp,
        source_url=observation.source_url,
        archive_url=observation.archive_url,
        title=title,
        sku=sku,
        price_gbp=observation.price_gbp,
        stock=observation.stock,
        evidence=evidence,
    )


def _decode_html(body: bytes, content_type: str | None) -> str:
    charset = "utf-8"
    if content_type and "charset=" in content_type.lower():
        charset = content_type.lower().split("charset=", 1)[1].split(";", 1)[0].strip()
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")
