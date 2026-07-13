from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse, urlunparse

from .models import ParsedProduct


PRICE_RE = re.compile(r"£\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")
SKU_RE = re.compile(r"\bSKU\s*[:#]?\s*([A-Z0-9][A-Z0-9._/-]{2,})", re.IGNORECASE)
REMOVAL_RE = re.compile(
    r"\b(?:404|page (?:you requested )?(?:was |is )?not found|product (?:has been |is )?removed)\b",
    re.IGNORECASE,
)
PRODUCT_PATH_RE = re.compile(r"/lionel-messi-[^/?#]*-\d+\.html$", re.IGNORECASE)


class ProductHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.metas: list[dict[str, str]] = []
        self.links: list[tuple[str, str]] = []
        self.scripts: list[str] = []
        self.visible_parts: list[str] = []
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self._stack: list[str] = []
        self._script_parts: list[str] | None = None
        self._link_href: str | None = None
        self._link_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): (value or "") for key, value in attrs}
        self._stack.append(tag.lower())
        if tag.lower() == "meta":
            self.metas.append(attributes)
        if tag.lower() == "script" and attributes.get("type", "").lower() == "application/ld+json":
            self._script_parts = []
        if tag.lower() == "a" and attributes.get("href"):
            self._link_href = attributes["href"]
            self._link_text = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered == "script" and self._script_parts is not None:
            self.scripts.append("".join(self._script_parts))
            self._script_parts = None
        if lowered == "a" and self._link_href is not None and self._link_text is not None:
            self.links.append((self._link_href, " ".join(self._link_text)))
            self._link_href = None
            self._link_text = None
        if self._stack:
            for index in range(len(self._stack) - 1, -1, -1):
                if self._stack[index] == lowered:
                    del self._stack[index:]
                    break

    def handle_data(self, data: str) -> None:
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._script_parts is not None:
            self._script_parts.append(data)
            return
        if not any(tag in {"script", "style", "noscript"} for tag in self._stack):
            self.visible_parts.append(cleaned)
        if "title" in self._stack:
            self.title_parts.append(cleaned)
        if "h1" in self._stack:
            self.h1_parts.append(cleaned)
        if self._link_text is not None:
            self._link_text.append(cleaned)


def parse_product(html: str) -> ParsedProduct:
    parser = ProductHTMLParser()
    parser.feed(html)
    visible_text = " ".join(parser.visible_parts)

    structured_products = list(_structured_products(parser.scripts))
    title = _first_nonempty(
        *(_string(product.get("name")) for product in structured_products),
        " ".join(parser.h1_parts),
        _meta_content(parser.metas, "property", "og:title"),
        " ".join(parser.title_parts),
    )
    sku = _first_nonempty(
        *(
            _string(product.get(field))
            for product in structured_products
            for field in ("sku", "mpn", "productID")
        ),
        _visible_sku(visible_text),
    )
    price = _structured_gbp_price(structured_products)
    if price is None:
        price = _meta_gbp_price(parser.metas)
    if price is None:
        match = PRICE_RE.search(visible_text)
        price = _decimal(match.group(1)) if match else None

    stock = _structured_stock(structured_products)
    if stock == "unknown":
        lowered = visible_text.lower()
        if re.search(r"\b(?:out of stock|sold out|currently unavailable)\b", lowered):
            stock = "out_of_stock"
        elif re.search(r"\bin stock\b", lowered):
            stock = "in_stock"

    title_text = " ".join(parser.title_parts)
    removed = bool(REMOVAL_RE.search(f"{title_text} {visible_text}"))
    return ParsedProduct(title=title, sku=sku, price_gbp=price, stock=stock, removed=removed)


def discover_product_urls(html: str, category_url: str) -> list[str]:
    parser = ProductHTMLParser()
    parser.feed(html)
    found: set[str] = set()
    for href, anchor_text in parser.links:
        normalized_href = _strip_wayback_wrapper(href)
        absolute = urljoin(category_url, normalized_href)
        parsed = urlparse(absolute)
        if parsed.hostname not in {"icons.com", "www.icons.com"}:
            continue
        canonical = urlunparse(("https", "www.icons.com", parsed.path, "", "", ""))
        if PRODUCT_PATH_RE.search(parsed.path) or (
            "lionel messi" in anchor_text.lower()
            and parsed.path.lower().endswith(".html")
            and "/players/" not in parsed.path.lower()
        ):
            found.add(canonical)
    return sorted(found)


def _structured_products(scripts: Iterable[str]) -> Iterable[dict[str, Any]]:
    for script in scripts:
        try:
            payload = json.loads(script)
        except json.JSONDecodeError:
            continue
        yield from _walk_products(payload)


def _walk_products(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        type_value = value.get("@type")
        types = type_value if isinstance(type_value, list) else [type_value]
        if any(str(item).lower() == "product" for item in types):
            yield value
        for child in value.values():
            yield from _walk_products(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_products(child)


def _structured_gbp_price(products: list[dict[str, Any]]) -> Decimal | None:
    for product in products:
        offers = product.get("offers")
        offer_values = offers if isinstance(offers, list) else [offers]
        for offer in offer_values:
            if not isinstance(offer, dict):
                continue
            currency = _string(offer.get("priceCurrency"))
            raw_price = offer.get("price") or offer.get("lowPrice")
            if raw_price is None:
                continue
            raw_text = str(raw_price)
            if currency and currency.upper() != "GBP":
                continue
            if not currency and "£" not in raw_text:
                continue
            price = _decimal(raw_text)
            if price is not None:
                return price
    return None


def _meta_gbp_price(metas: list[dict[str, str]]) -> Decimal | None:
    currency = None
    raw_price = None
    for meta in metas:
        key = (meta.get("property") or meta.get("itemprop") or meta.get("name") or "").lower()
        if key in {"product:price:currency", "pricecurrency"}:
            currency = meta.get("content")
        elif key in {"product:price:amount", "price"}:
            raw_price = meta.get("content")
    if raw_price and ((currency and currency.upper() == "GBP") or "£" in raw_price):
        return _decimal(raw_price)
    return None


def _structured_stock(products: list[dict[str, Any]]) -> str:
    for product in products:
        offers = product.get("offers")
        offer_values = offers if isinstance(offers, list) else [offers]
        for offer in offer_values:
            if not isinstance(offer, dict):
                continue
            availability = str(offer.get("availability") or "").lower()
            if availability.endswith("outofstock") or availability.endswith("soldout"):
                return "out_of_stock"
            if availability.endswith("instock") or availability.endswith("preorder") or availability.endswith("backorder"):
                return "in_stock"
    return "unknown"


def _meta_content(metas: list[dict[str, str]], key: str, value: str) -> str | None:
    for meta in metas:
        if meta.get(key, "").lower() == value.lower() and meta.get("content"):
            return meta["content"].strip()
    return None


def _visible_sku(text: str) -> str | None:
    match = SKU_RE.search(text)
    return match.group(1) if match else None


def _decimal(value: str) -> Decimal | None:
    cleaned = value.replace("£", "").replace(",", "").strip()
    try:
        amount = Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount >= 0 else None


def _string(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def _first_nonempty(*values: str | None) -> str | None:
    for value in values:
        if value and value.strip():
            return value.strip()
    return None


def _strip_wayback_wrapper(href: str) -> str:
    match = re.match(r"https?://web\.archive\.org/web/\d+(?:[a-z_]+)?/(https?://.+)", href)
    return match.group(1) if match else href
