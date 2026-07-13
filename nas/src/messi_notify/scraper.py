from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import logging
import random
import re
import time
from typing import Protocol
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
import requests

from .models import Product


LOG = logging.getLogger(__name__)


class ScrapeError(RuntimeError):
    pass


class DetailVerificationError(ScrapeError):
    pass


class ResponseLike(Protocol):
    text: str
    status_code: int

    def raise_for_status(self) -> None: ...


class SessionLike(Protocol):
    def get(self, url: str, **kwargs: object) -> ResponseLike: ...


@dataclass(frozen=True, slots=True)
class ParsedPage:
    products: tuple[Product, ...]
    next_url: str | None


def _price_pence(node: Tag | None, fallback_text: str = "") -> int | None:
    if node is None and not fallback_text:
        return None
    raw = ""
    if node is not None:
        raw = str(node.get("data-price-amount") or node.get("content") or "")
        if not raw:
            raw = node.get_text(" ", strip=True)
    raw = raw or fallback_text
    match = re.search(r"(?:GBP|£)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)", raw)
    if not match:
        return None
    try:
        return int((Decimal(match.group(1).replace(",", "")) * 100).quantize(Decimal("1")))
    except InvalidOperation:
        return None


def _first_text_link(card: Tag) -> Tag | None:
    preferred = card.select_one(
        ".product-item-link, .product.name a, .product-item-name a, h2 a, h3 a"
    )
    if preferred and preferred.get_text(" ", strip=True) and preferred.get("href"):
        return preferred
    for link in card.select("a[href]"):
        if link.get_text(" ", strip=True):
            return link
    return None


def _stock(card: Tag) -> str:
    text = card.get_text(" ", strip=True).lower()
    if card.select_one(".bg-label-unavailable") or re.search(
        r"\b(out of stock|sold out|unavailable)\b", text
    ):
        return "out_of_stock"
    if re.search(r"\b(pre[ -]?order)\b", text):
        return "preorder"
    return "in_stock"


def _availability(value: str) -> str:
    normalized = value.lower().replace("-", "").replace("_", "")
    if "outofstock" in normalized or "soldout" in normalized:
        return "out_of_stock"
    if "preorder" in normalized:
        return "preorder"
    if "instock" in normalized:
        return "in_stock"
    if "unavailable" in normalized:
        return "unavailable"
    return "unknown"


def _specification(soup: BeautifulSoup, label: str) -> str | None:
    wanted = " ".join(label.lower().split())
    for row in soup.select("tr"):
        cells = row.select("th, td")
        first_cell = (
            " ".join(cells[0].get_text(" ", strip=True).lower().split())
            if cells
            else ""
        )
        if len(cells) >= 2 and first_cell == wanted:
            value = cells[1].get_text(" ", strip=True)
            if value:
                return value
    for term in soup.select("dt"):
        if " ".join(term.get_text(" ", strip=True).lower().split()) == wanted:
            value_node = term.find_next_sibling("dd")
            if value_node:
                value = value_node.get_text(" ", strip=True)
                if value:
                    return value
    for node in soup.select("[data-th]"):
        if " ".join(str(node.get("data-th")).lower().split()) == wanted:
            value = node.get_text(" ", strip=True)
            if value:
                return value
    return None


def parse_product_detail(html: str, product: Product, page_url: str) -> Product:
    """Corroborate a card against authoritative product-page metadata."""
    soup = BeautifulSoup(html, "html.parser")
    canonical_node = soup.select_one("link[rel='canonical'][href]")
    sku_node = soup.select_one("meta[itemprop='sku'][content]")
    price_node = soup.select_one("meta[itemprop='price'][content]")
    currency_node = soup.select_one("meta[itemprop='priceCurrency'][content]")
    availability_node = soup.select_one("link[itemprop='availability']")

    canonical_value = canonical_node.get("href") if canonical_node else None
    sku_value = sku_node.get("content") if sku_node else None
    currency_value = currency_node.get("content") if currency_node else None
    availability_value = None
    if availability_node:
        availability_value = (
            availability_node.get("href")
            or availability_node.get("content")
            or availability_node.get_text(" ", strip=True)
        )
    detail_price = _price_pence(price_node)
    missing = [
        name
        for name, value in (
            ("canonical", canonical_value),
            ("sku", sku_value),
            ("price", detail_price),
            ("priceCurrency", currency_value),
            ("availability", availability_value),
        )
        if value in (None, "")
    ]
    if missing:
        raise DetailVerificationError(
            "Product detail metadata is incomplete: " + ", ".join(missing)
        )

    currency = str(currency_value).strip().upper()
    availability = _availability(str(availability_value))
    if availability == "unknown":
        raise DetailVerificationError("Product detail availability value was not recognised")
    signed_by = _specification(soup, "Signed by")
    product_type = _specification(soup, "Product type(s)") or _specification(
        soup, "Product type"
    )
    evidence = [
        "canonical",
        "sku",
        "meta_price_currency",
        "schema_availability",
    ]
    if signed_by:
        evidence.append("signed_by_specification")
    if product_type:
        evidence.append("product_type_specification")

    return replace(
        product,
        current_price_pence=int(detail_price),
        currency=currency,
        sku=str(sku_value).strip(),
        canonical_url=urljoin(page_url, str(canonical_value)),
        signed_by=signed_by,
        product_type=product_type,
        detail_availability=availability,
        detail_verified=True,
        verification_evidence=tuple(evidence),
    )


def parse_catalogue(html: str, page_url: str) -> ParsedPage:
    """Parse the server-rendered UK Icons catalogue without executing scripts."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("#categoryGrid .catalog-item.item.product")
    if not cards:
        # Kept for minor Magento template changes, but scoped so navigation/promos
        # cannot be mistaken for listings.
        cards = soup.select("#categoryGrid .product-item-info, #categoryGrid li.product-item")
    if not cards:
        raise ScrapeError(
            "No product cards found; the page layout may have changed or access was blocked"
        )

    products: list[Product] = []
    for card in cards:
        link = _first_text_link(card)
        price_box = card.select_one("[data-role='priceBox']")
        current_node = card.select_one("[data-price-type='finalPrice'][data-price-amount]")
        if current_node is None:
            current_node = card.select_one(".special-price .price, .price-final_price .price")
        current = _price_pence(current_node)
        if link is None or current is None:
            LOG.warning("Skipping malformed product card (missing title, URL, or final price)")
            continue

        title = link.get_text(" ", strip=True)
        url = urljoin(page_url, str(link.get("href")))
        source_id = ""
        if price_box:
            source_id = str(price_box.get("data-product-id") or "").strip()
        if not source_id:
            source_id = str(card.get("data-product-id") or "").strip()
        if not source_id:
            source_id = "url-" + sha256(url.encode()).hexdigest()[:20]

        old_node = card.select_one(
            "[data-price-type='oldPrice'][data-price-amount], .old-price [data-price-amount], "
            ".old-price .price, .was-price"
        )
        old = _price_pence(old_node)
        image = card.select_one("img.product-image-photo, img")
        image_url = None
        if image:
            image_value = image.get("src") or image.get("data-src") or image.get("data-original")
            if image_value:
                image_url = urljoin(page_url, str(image_value))

        badge_texts: list[str] = []
        for badge in card.select(".product-label, [class*='product-label']"):
            value = badge.get_text(" ", strip=True)
            if value and value not in badge_texts:
                badge_texts.append(value)

        visible_price = current_node.get_text(" ", strip=True) if current_node else ""
        currency_hint = ""
        if current_node:
            currency_hint = str(current_node.get("data-price-currency") or "")
        if not currency_hint and price_box:
            currency_hint = str(price_box.get("data-price-currency") or "")
        currency_text = f"{currency_hint} {visible_price}".upper()
        if "GBP" in currency_text or "£" in visible_price:
            currency = "GBP"
        elif "USD" in currency_text or "$" in visible_price:
            currency = "USD"
        elif "EUR" in currency_text or "€" in visible_price:
            currency = "EUR"
        else:
            # The canonical non-/us Icons storefront is GBP. Data attributes
            # often contain only a numeric amount.
            path = urlparse(page_url).path.lower()
            currency = (
                "GBP"
                if "icons.com" in page_url and not path.startswith("/us/")
                else "UNKNOWN"
            )
        products.append(
            Product(
                source_id=source_id,
                title=title,
                url=url,
                image_url=image_url,
                current_price_pence=current,
                old_price_pence=old,
                currency=currency,
                stock=_stock(card),
                badges=tuple(badge_texts),
            )
        )

    if not products:
        raise ScrapeError("Product cards were present, but none contained usable prices and links")

    next_node = soup.select_one("#nextPage[data-next-page-url]")
    next_value = next_node.get("data-next-page-url") if next_node else None
    if not next_value:
        next_node = soup.select_one("a[rel='next'][href]")
        next_value = next_node.get("href") if next_node else None
    next_url = urljoin(page_url, str(next_value)) if next_value else None
    return ParsedPage(tuple(products), next_url)


class CatalogueScraper:
    def __init__(
        self,
        *,
        session: SessionLike | None = None,
        user_agent: str,
        timeout_seconds: float,
        retries: int,
        backoff_seconds: float,
        max_pages: int,
        threshold_pence: int,
        stop_after_threshold_page: bool,
    ) -> None:
        self.session = session or requests.Session()
        self.headers = {
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-GB,en;q=0.8",
        }
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.backoff_seconds = backoff_seconds
        self.max_pages = max_pages
        self.threshold_pence = threshold_pence
        self.stop_after_threshold_page = stop_after_threshold_page

    def _fetch(self, url: str) -> str:
        last_error: Exception | None = None
        for attempt in range(self.retries):
            try:
                response = self.session.get(
                    url,
                    headers=self.headers,
                    timeout=self.timeout_seconds,
                    allow_redirects=True,
                )
                response.raise_for_status()
                return response.text
            except (requests.RequestException, OSError) as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    delay = self.backoff_seconds * (2**attempt) + random.uniform(0, 0.75)
                    LOG.warning("Fetch failed (%s); retrying in %.1fs", exc, delay)
                    time.sleep(delay)
        raise ScrapeError(f"Failed to fetch {url}: {last_error}")

    def scrape(self, start_urls: tuple[str, ...]) -> list[Product]:
        found: dict[str, Product] = {}
        for start_url in start_urls:
            current: str | None = start_url
            visited: set[str] = set()
            for page_number in range(1, self.max_pages + 1):
                if current is None or current in visited:
                    break
                if urlparse(current).netloc != urlparse(start_url).netloc:
                    raise ScrapeError(f"Refusing cross-site pagination URL: {current}")
                visited.add(current)
                LOG.info("Fetching catalogue page %d: %s", page_number, current)
                parsed = parse_catalogue(self._fetch(current), current)
                for product in parsed.products:
                    found[product.source_id] = product

                # The default URL is explicitly price-ascending. Once a page
                # crosses the threshold, all later pages are irrelevant.
                crosses_threshold = any(
                    p.currency == "GBP" and p.current_price_pence > self.threshold_pence
                    for p in parsed.products
                )
                if self.stop_after_threshold_page and crosses_threshold:
                    break
                current = parsed.next_url
        if not found:
            raise ScrapeError("Catalogue scan returned no products")
        return list(found.values())

    def verify_product(self, product: Product) -> Product:
        LOG.info("Verifying product detail: %s", product.url)
        return parse_product_detail(self._fetch(product.url), product, product.url)
