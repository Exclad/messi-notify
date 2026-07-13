(function attachDomParser(root) {
  "use strict";

  function text(node) {
    return node ? String(node.textContent || "").replace(/\s+/g, " ").trim() : "";
  }

  function absolute(value, baseUrl) {
    try {
      return new URL(value, baseUrl).toString();
    } catch (_) {
      return String(value || "");
    }
  }

  function firstTextLink(card) {
    const preferred = card.querySelectorAll(
      ".product-item-link, .product.name a, .product-item-name a, a[href$='.html']"
    );
    return [...preferred].find((link) => text(link)) || null;
  }

  function amount(node) {
    if (!node) return null;
    const attr = node.getAttribute("data-price-amount");
    if (attr !== null && Number.isFinite(Number(attr))) return Number(attr);
    const match = text(node).replace(/,/g, "").match(/-?\d+(?:\.\d+)?/);
    return match ? Number(match[0]) : null;
  }

  function firstSrcsetUrl(value) {
    const firstCandidate = String(value || "").split(",")[0].trim();
    return firstCandidate.split(/\s+/)[0] || "";
  }

  function imageUrlFromCard(card, pageUrl) {
    const source = card.querySelector(
      "picture.product-image-photo source[type='image/webp'][srcset], picture source[srcset]"
    );
    const image = card.querySelector("img.product-image-photo, picture.product-image-photo img, img");
    const sourceValue = source && firstSrcsetUrl(source.getAttribute("srcset"));
    const imageValue =
      image &&
      (image.getAttribute("data-src") ||
        image.getAttribute("data-original") ||
        image.getAttribute("src"));
    return absolute(sourceValue || imageValue || "", pageUrl);
  }

  function parseCard(card, pageUrl) {
    if (card.matches(".category-block") || card.closest(".category-block")) return null;
    const link = firstTextLink(card);
    const name = text(link) || text(card.querySelector(".product-item-name, .product.name"));
    if (!name) return null;

    const priceBox = card.querySelector("[data-role='priceBox'][data-product-id], [data-product-id]");
    const finalPrice = card.querySelector("[data-price-type='finalPrice'][data-price-amount]");
    const oldPrice = card.querySelector(
      "[data-price-type='oldPrice'][data-price-amount], .old-price [data-price-amount]"
    );
    const label = card.querySelector(".product-label");
    const unavailable = card.querySelector(".bg-label-unavailable");
    const availabilityText = `${text(unavailable)} ${text(card.querySelector(".stock.unavailable"))}`;

    return {
      id:
        (priceBox && priceBox.getAttribute("data-product-id")) ||
        card.getAttribute("data-product-id") ||
        card.getAttribute("data-product-sku") ||
        "",
      name,
      url: absolute(link && link.getAttribute("href"), pageUrl),
      image: imageUrlFromCard(card, pageUrl),
      price: amount(finalPrice || card.querySelector(".price")),
      regularPrice: amount(oldPrice),
      currency: "GBP",
      inStock: !unavailable && !/out of stock|sold out|unavailable/i.test(availabilityText),
      badge: text(label)
    };
  }

  function parseCatalogDocument(document, pageUrl) {
    const cards = document.querySelectorAll(
      "#categoryGrid .catalog-item.item.product, #categoryGrid .catalog-item, .catalog-item.item.product"
    );
    const products = [...cards].map((card) => parseCard(card, pageUrl)).filter(Boolean);
    const next = document.querySelector(
      "#nextPage[data-next-page-url], a[rel='next'], .pages-item-next a, .action.next"
    );
    const nextValue = next && (next.getAttribute("data-next-page-url") || next.getAttribute("href"));
    return { products, nextPage: nextValue ? absolute(nextValue, pageUrl) : null };
  }

  root.MessiDomParser = { imageUrlFromCard, parseCatalogDocument };
})(typeof globalThis !== "undefined" ? globalThis : this);
