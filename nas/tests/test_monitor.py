from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import requests

from messi_notify.config import DEFAULT_URL
from messi_notify.database import Database, PendingEvent
from messi_notify.scraper import (
    CatalogueScraper,
    ScrapeError,
    parse_catalogue,
    parse_product_detail,
)
from messi_notify.telegram import TelegramClient, TelegramError, format_event


FIXTURES = Path(__file__).parent / "fixtures"
PAGE_URL = "https://www.icons.com/players/lionel-messi.html"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def force_verified(product):
    return replace(
        product,
        sku=f"SKU-{product.source_id}",
        canonical_url=product.url,
        signed_by="Lionel Messi",
        product_type="Signed football shirt",
        detail_availability="in_stock",
        detail_verified=True,
        verification_evidence=("test_detail",),
    )


def verify_candidates(products, threshold=200_000):
    return tuple(
        force_verified(product) if product.card_candidate(threshold) else product
        for product in products
    )


class FakeResponse:
    def __init__(self, text: str) -> None:
        self.text = text
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None


class FakeSession:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    def get(self, url: str, **_kwargs: object) -> FakeResponse:
        self.calls.append(url)
        return FakeResponse(self.pages[url])


class FakeTelegramResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return {"ok": True, "result": {"message_id": 1}}


class FakeTelegramSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def post(self, url: str, **kwargs: object) -> FakeTelegramResponse:
        self.calls.append((url, kwargs))
        return FakeTelegramResponse()


class FailingTelegramSession:
    def post(self, url: str, **kwargs: object) -> FakeTelegramResponse:
        raise requests.ConnectionError(f"failed URL {url}")


class FlakyTelegramSession:
    def __init__(self) -> None:
        self.calls = 0

    def post(self, url: str, **kwargs: object) -> FakeTelegramResponse:
        self.calls += 1
        if self.calls == 1:
            raise requests.Timeout(f"temporary failure for {url}")
        return FakeTelegramResponse()


class ConfigTests(unittest.TestCase):
    def test_default_catalogue_is_filtered_to_signed_shirts_and_price_ascending(self) -> None:
        self.assertIn("icons_product_type=Signed+shirts", DEFAULT_URL)
        self.assertIn("product_list_order=price_asc", DEFAULT_URL)


class ParserTests(unittest.TestCase):
    def test_parses_live_template_fields_and_ignores_promos(self) -> None:
        page = parse_catalogue(load("catalogue_initial.html"), PAGE_URL)
        self.assertEqual(8, len(page.products))
        product = page.products[0]
        self.assertEqual("101", product.source_id)
        self.assertEqual(200_000, product.current_price_pence)
        self.assertEqual(230_000, product.old_price_pence)
        self.assertEqual("GBP", product.currency)
        self.assertEqual("in_stock", product.stock)
        self.assertEqual(("SALE",), product.badges)
        self.assertEqual(
            "https://www.icons.com/media/messi-barcelona.jpg", product.image_url
        )
        self.assertEqual(
            "https://www.icons.com/players/lionel-messi.html?p=2", page.next_url
        )

    def test_qualification_is_conservative_and_threshold_is_inclusive(self) -> None:
        products = parse_catalogue(load("catalogue_initial.html"), PAGE_URL).products
        checked = tuple(force_verified(product) for product in products)
        self.assertTrue(checked[0].qualifies(200_000))
        self.assertFalse(checked[1].qualifies(200_000), "signed boot is not a shirt")
        self.assertFalse(checked[2].qualifies(200_000), "price is over threshold")
        self.assertFalse(checked[3].qualifies(200_000), "not signed by Messi")
        self.assertFalse(checked[4].qualifies(200_000), "out of stock")
        self.assertFalse(checked[5].qualifies(200_000), "unsigned shirt")
        self.assertFalse(checked[6].qualifies(200_000), "photo is not a shirt")
        self.assertFalse(checked[7].qualifies(200_000), "ball is not a shirt")

    def test_detail_page_corroborates_sku_price_stock_and_specifications(self) -> None:
        product = parse_catalogue(load("catalogue_initial.html"), PAGE_URL).products[0]
        verified = parse_product_detail(load("product_detail.html"), product, product.url)
        self.assertTrue(verified.detail_verified)
        self.assertEqual("ICONS-MESSI-101", verified.sku)
        self.assertEqual("https://www.icons.com/product/messi-barcelona", verified.canonical_url)
        self.assertEqual(180_000, verified.current_price_pence)
        self.assertEqual("GBP", verified.currency)
        self.assertEqual("in_stock", verified.detail_availability)
        self.assertEqual("Lionel Messi", verified.signed_by)
        self.assertEqual("Signed football shirt", verified.product_type)
        self.assertTrue(verified.qualifies(200_000))

        wrong_signer = parse_product_detail(
            load("product_detail_wrong_signer.html"), product, product.url
        )
        self.assertTrue(wrong_signer.detail_verified)
        self.assertFalse(wrong_signer.qualifies(200_000))

    def test_rejects_block_or_layout_change_instead_of_ingesting_empty_page(self) -> None:
        with self.assertRaises(ScrapeError):
            parse_catalogue("<html><h1>Access denied</h1></html>", PAGE_URL)

    def test_price_sorted_scan_stops_when_page_crosses_threshold(self) -> None:
        session = FakeSession({PAGE_URL: load("catalogue_initial.html")})
        scraper = CatalogueScraper(
            session=session,
            user_agent="test",
            timeout_seconds=1,
            retries=1,
            backoff_seconds=0,
            max_pages=5,
            threshold_pence=200_000,
            stop_after_threshold_page=True,
        )
        self.assertEqual(8, len(scraper.scrape((PAGE_URL,))))
        self.assertEqual([PAGE_URL], session.calls)


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temp_dir.name) / "history.db")
        self.database.initialize()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_quiet_baseline_change_only_history_and_idempotent_events(self) -> None:
        initial = verify_candidates(
            parse_catalogue(load("catalogue_initial.html"), PAGE_URL).products
        )
        changed = verify_candidates(
            parse_catalogue(load("catalogue_changed.html"), PAGE_URL).products
        )

        baseline = self.database.ingest(
            initial, 200_000, observed_at="2026-07-13T00:00:00+00:00"
        )
        self.assertTrue(baseline.was_baseline)
        self.assertEqual(8, baseline.observations_added)
        self.assertEqual(0, baseline.events_created)
        self.assertEqual([], self.database.pending_events())

        raw_existing = parse_catalogue(
            load("catalogue_changed.html"), PAGE_URL
        ).products[0]
        enriched_existing = self.database.enrich_known([raw_existing])[0]
        self.assertTrue(enriched_existing.detail_verified)
        self.assertEqual("SKU-101", enriched_existing.sku)
        self.assertEqual(180_000, enriched_existing.current_price_pence)

        update = self.database.ingest(
            changed, 200_000, observed_at="2026-07-13T00:02:00+00:00"
        )
        self.assertFalse(update.was_baseline)
        self.assertEqual(3, update.observations_added)
        self.assertEqual(3, update.events_created)
        events = self.database.pending_events()
        self.assertEqual(
            ["price_drop", "price_drop", "new_listing"],
            [event.event_type for event in events],
        )
        self.assertEqual(200_000, events[0].payload["previous_price_pence"])
        self.assertIn("£2,000.00", format_event(events[0]))
        self.assertIn("£1,800.00", format_event(events[0]))

        repeated = self.database.ingest(
            changed, 200_000, observed_at="2026-07-13T00:04:00+00:00"
        )
        self.assertEqual(0, repeated.observations_added)
        self.assertEqual(0, repeated.events_created)
        self.assertEqual(3, len(self.database.pending_events()))

        self.database.mark_failed(events[0].id, "temporary Telegram outage")
        retried = self.database.pending_events()[0]
        self.assertEqual(events[0].id, retried.id)
        self.assertEqual(1, retried.attempts)

        self.database.mark_notified(retried.id)
        self.assertEqual(2, len(self.database.pending_events()))

        output = io.StringIO()
        self.assertEqual(11, self.database.export_observations(output))
        self.assertEqual(12, len(output.getvalue().splitlines()))

    def test_false_positive_cards_seen_after_baseline_never_create_events(self) -> None:
        products = parse_catalogue(load("catalogue_initial.html"), PAGE_URL).products
        self.database.ingest(
            [force_verified(products[0])],
            200_000,
            observed_at="2026-07-13T00:00:00+00:00",
        )
        false_positives = [force_verified(product) for product in products[1:]]
        result = self.database.ingest(
            false_positives,
            200_000,
            observed_at="2026-07-13T00:02:00+00:00",
        )
        self.assertEqual(0, result.events_created)
        self.assertEqual([], self.database.pending_events())


class TelegramTests(unittest.TestCase):
    def test_price_drop_message_is_complete_and_html_safe(self) -> None:
        event = PendingEvent(
            id=7,
            event_type="price_drop",
            attempts=0,
            payload={
                "title": "Lionel Messi <Rare & Signed> Shirt",
                "url": "https://www.icons.com/fallback",
                "canonical_url": "https://www.icons.com/item?a=1&b=2",
                "current_price_pence": 195_000,
                "previous_price_pence": 210_000,
                "old_price_pence": 210_000,
                "stock": "in_stock",
                "badges": ["SALE & NEW"],
                "signed_by": "Lionel Messi",
                "product_type": "Signed football shirt",
            },
        )
        message = format_event(event)
        self.assertIn("Messi shirt price drop", message)
        self.assertIn("Lionel Messi &lt;Rare &amp; Signed&gt; Shirt", message)
        self.assertIn("£2,100.00 → £1,950.00", message)
        self.assertIn("Stock: In Stock", message)
        self.assertIn("Verified: Lionel Messi · Signed football shirt", message)
        self.assertIn("Label: SALE &amp; NEW", message)
        self.assertIn('href="https://www.icons.com/item?a=1&amp;b=2"', message)

    def test_new_listing_message_includes_sale_reference(self) -> None:
        event = PendingEvent(
            id=8,
            event_type="new_listing",
            attempts=0,
            payload={
                "title": "Lionel Messi Signed Argentina Shirt",
                "url": "https://www.icons.com/item",
                "canonical_url": None,
                "current_price_pence": 190_000,
                "previous_price_pence": None,
                "old_price_pence": 220_000,
                "stock": "preorder",
                "badges": [],
                "signed_by": "Lionel Messi",
                "product_type": "Shirt",
            },
        )
        message = format_event(event)
        self.assertIn("New qualifying Messi shirt", message)
        self.assertIn("£1,900.00", message)
        self.assertIn("was £2,200.00", message)
        self.assertIn("Stock: Preorder", message)

    def test_sends_via_bot_api_without_live_network(self) -> None:
        session = FakeTelegramSession()
        client = TelegramClient(
            "test-token",
            "12345",
            session=session,
            timeout_seconds=1,
            retries=1,
            backoff_seconds=0,
        )
        client.send_test()
        self.assertEqual(1, len(session.calls))
        url, kwargs = session.calls[0]
        self.assertEqual("https://api.telegram.org/bottest-token/sendMessage", url)
        self.assertEqual("12345", kwargs["json"]["chat_id"])
        self.assertEqual("HTML", kwargs["json"]["parse_mode"])

    def test_transient_failure_retries_then_succeeds(self) -> None:
        session = FlakyTelegramSession()
        client = TelegramClient(
            "test-token",
            "12345",
            session=session,
            timeout_seconds=1,
            retries=2,
            backoff_seconds=0,
        )
        with (
            patch("messi_notify.telegram.random.uniform", return_value=0),
            patch("messi_notify.telegram.time.sleep") as sleep,
        ):
            client.send_test()
        self.assertEqual(2, session.calls)
        sleep.assert_called_once_with(0)

    def test_network_errors_never_expose_bot_token(self) -> None:
        client = TelegramClient(
            "super-secret-token",
            "12345",
            session=FailingTelegramSession(),
            timeout_seconds=1,
            retries=1,
            backoff_seconds=0,
        )
        with self.assertRaises(TelegramError) as caught:
            client.send_test()
        self.assertNotIn("super-secret-token", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
