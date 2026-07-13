from __future__ import annotations

import logging
import random
import threading
import time

from .config import Config
from .database import Database, IngestResult
from .models import Product
from .scraper import CatalogueScraper, ScrapeError
from .telegram import TelegramClient, TelegramError


LOG = logging.getLogger(__name__)


class Monitor:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.database = Database(config.database_path)
        self.database.initialize()
        self.scraper = CatalogueScraper(
            user_agent=config.user_agent,
            timeout_seconds=config.request_timeout_seconds,
            retries=config.request_retries,
            backoff_seconds=config.retry_backoff_seconds,
            max_pages=config.max_pages,
            threshold_pence=config.threshold_pence,
            stop_after_threshold_page=config.stop_after_threshold_page,
        )
        self.telegram = (
            TelegramClient(
                config.telegram_bot_token,
                config.telegram_chat_id,
                timeout_seconds=config.request_timeout_seconds,
                retries=config.request_retries,
                backoff_seconds=config.retry_backoff_seconds,
            )
            if config.telegram_bot_token and config.telegram_chat_id
            else None
        )

    def poll_once(self, *, notify: bool = True) -> IngestResult:
        cards = self.scraper.scrape(self.config.urls)
        products = self.database.enrich_known(cards)
        needs_detail = [
            product
            for product in products
            if product.card_candidate(self.config.threshold_pence)
            and not product.detail_verified
        ]
        baseline_complete = self.database.is_baseline_complete()
        if (
            not baseline_complete
            and len(needs_detail) > self.config.max_detail_requests_per_poll
        ):
            raise ScrapeError(
                f"Initial baseline needs {len(needs_detail)} detail checks, exceeding "
                f"MAX_DETAIL_REQUESTS_PER_POLL={self.config.max_detail_requests_per_poll}"
            )

        selected = needs_detail[: self.config.max_detail_requests_per_poll]
        verified: dict[str, Product] = {}
        failed_ids: set[str] = {
            product.source_id
            for product in needs_detail[self.config.max_detail_requests_per_poll :]
        }
        for product in selected:
            if self.config.detail_request_delay_seconds:
                time.sleep(self.config.detail_request_delay_seconds)
            try:
                verified[product.source_id] = self.scraper.verify_product(product)
            except ScrapeError as exc:
                failed_ids.add(product.source_id)
                LOG.error("Detail verification failed for %s: %s", product.url, exc)

        products = [
            verified.get(product.source_id, product)
            for product in products
            if product.source_id not in failed_ids
        ]
        if not baseline_complete and failed_ids:
            raise ScrapeError(
                "Initial baseline was not stored because one or more qualifying "
                "detail pages could not be verified"
            )
        if not products:
            raise ScrapeError("No verified or non-candidate products remained to ingest")

        result = self.database.ingest(products, self.config.threshold_pence)
        qualifying = sum(
            product.qualifies(self.config.threshold_pence) for product in products
        )
        LOG.info(
            "Scan complete: %d listings, %d qualifying, %d changed observations, %d new events",
            len(products),
            qualifying,
            result.observations_added,
            result.events_created,
        )
        if result.was_baseline:
            LOG.info("Initial baseline stored; existing listings were intentionally not alerted")
        if notify:
            self.deliver_pending()
        return result

    def deliver_pending(self) -> int:
        pending = self.database.pending_events()
        if not pending:
            return 0
        if self.telegram is None:
            LOG.warning(
                "%d notification(s) remain pending because Telegram is not configured",
                len(pending),
            )
            return 0

        delivered = 0
        for event in pending:
            try:
                self.telegram.send_event(event)
            except TelegramError as exc:
                self.database.mark_failed(event.id, str(exc))
                LOG.error("Telegram delivery failed for event %d: %s", event.id, exc)
                # A bot/network failure will probably affect every event. Preserve
                # the rest for the next poll instead of hammering the API.
                break
            else:
                self.database.mark_notified(event.id)
                delivered += 1
                LOG.info("Delivered Telegram event %d", event.id)
        return delivered

    def run(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        consecutive_failures = 0
        while not stop.is_set():
            try:
                self.poll_once()
                consecutive_failures = 0
                delay = self.config.poll_interval_seconds + random.uniform(
                    -self.config.poll_jitter_seconds,
                    self.config.poll_jitter_seconds,
                )
            except Exception:
                consecutive_failures += 1
                LOG.exception("Poll failed; state was not changed")
                delay = min(
                    900.0,
                    self.config.poll_interval_seconds
                    * (2 ** min(consecutive_failures - 1, 4)),
                )
                delay += random.uniform(0, self.config.poll_jitter_seconds)
            delay = max(1.0, delay)
            LOG.info("Next poll in %.0f seconds", delay)
            stop.wait(delay)
