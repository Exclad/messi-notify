(function attachCore(root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.MessiTrackerCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function createCore() {
  "use strict";

  const DEFAULT_CATALOG_URL =
    "https://www.icons.com/players/lionel-messi.html?icons_product_type=Signed+shirts&product_list_order=price_asc";

  const DEFAULT_SETTINGS = Object.freeze({
    catalogUrl: DEFAULT_CATALOG_URL,
    threshold: 2000,
    intervalMinutes: 15,
    maxPages: 1
  });

  const MAX_EVENTS = 300;
  const MAX_HISTORY_POINTS = 180;

  function finiteNumber(value) {
    if (typeof value === "number") return Number.isFinite(value) ? value : null;
    if (typeof value !== "string") return null;
    const cleaned = value.replace(/[^0-9.,-]/g, "").replace(/,/g, "");
    if (!cleaned) return null;
    const number = Number(cleaned);
    return Number.isFinite(number) ? number : null;
  }

  function cleanText(value) {
    return String(value || "").replace(/\s+/g, " ").trim();
  }

  function canonicalUrl(value) {
    try {
      const parsed = new URL(value);
      parsed.hash = "";
      ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"].forEach((key) =>
        parsed.searchParams.delete(key)
      );
      return parsed.toString();
    } catch (_) {
      return cleanText(value);
    }
  }

  function slugFromUrl(url) {
    try {
      const pathname = new URL(url).pathname.replace(/\/$/, "");
      return pathname.split("/").pop().replace(/\.html$/i, "");
    } catch (_) {
      return cleanText(url).toLowerCase().replace(/[^a-z0-9]+/g, "-");
    }
  }

  function normalizeProduct(raw, scannedAt) {
    const url = canonicalUrl(raw && raw.url);
    const name = cleanText(raw && raw.name);
    const rawId = cleanText(raw && raw.id);
    const id = rawId || slugFromUrl(url) || name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
    const price = finiteNumber(raw && raw.price);
    let regularPrice = finiteNumber(raw && raw.regularPrice);
    if (regularPrice !== null && price !== null && regularPrice <= price) regularPrice = null;

    return {
      id,
      name,
      url,
      image: canonicalUrl(raw && raw.image),
      price,
      regularPrice,
      currency: cleanText((raw && raw.currency) || "GBP").toUpperCase(),
      inStock: raw && typeof raw.inStock === "boolean" ? raw.inStock : true,
      badge: cleanText(raw && raw.badge),
      scannedAt: scannedAt || new Date().toISOString()
    };
  }

  function isMessiSignedShirt(product) {
    const text = cleanText(product && product.name).toLowerCase();
    const hasMessi = /\b(?:lionel\s+)?messi\b/.test(text);
    const hasSignature = /\b(?:back[ -])?signed\b|\bautograph(?:ed)?\b/.test(text);
    const hasShirt = /\bshirt(?:s)?\b|\bjersey(?:s)?\b/.test(text);
    return hasMessi && hasSignature && hasShirt;
  }

  function isOnSale(product) {
    if (!product) return false;
    if (product.regularPrice !== null && product.price !== null && product.regularPrice > product.price) return true;
    return /\bsale\b|reduced|special price/i.test(product.badge || "");
  }

  function isWithinThreshold(product, threshold) {
    const ceiling = finiteNumber(threshold);
    return (
      isMessiSignedShirt(product) &&
      product.price !== null &&
      ceiling !== null &&
      product.price <= ceiling
    );
  }

  function createEmptyState() {
    return {
      version: 1,
      initialized: false,
      firstScanAt: null,
      lastScanAt: null,
      products: {},
      histories: {},
      events: [],
      scanCount: 0
    };
  }

  function copyState(input) {
    const source = input && typeof input === "object" ? input : createEmptyState();
    return {
      version: 1,
      initialized: Boolean(source.initialized),
      firstScanAt: source.firstScanAt || null,
      lastScanAt: source.lastScanAt || null,
      products: { ...(source.products || {}) },
      histories: Object.fromEntries(
        Object.entries(source.histories || {}).map(([id, points]) => [id, Array.isArray(points) ? [...points] : []])
      ),
      events: Array.isArray(source.events) ? [...source.events] : [],
      scanCount: Number.isFinite(source.scanCount) ? source.scanCount : 0
    };
  }

  function historyPoint(product, at, reasons) {
    return {
      at,
      price: product.price,
      regularPrice: product.regularPrice,
      inStock: product.inStock,
      reasons: [...reasons]
    };
  }

  function eventFor(type, previous, current, at, threshold) {
    return {
      id: `${at}:${current.id}:${type}`,
      type,
      at,
      productId: current.id,
      name: current.name,
      url: current.url,
      image: current.image,
      oldPrice: previous ? previous.price : null,
      newPrice: current.price,
      inStock: current.inStock,
      withinThreshold: isWithinThreshold(current, threshold)
    };
  }

  function appendHistory(state, product, at, reasons) {
    const points = state.histories[product.id] ? [...state.histories[product.id]] : [];
    points.push(historyPoint(product, at, reasons));
    state.histories[product.id] = points.slice(-MAX_HISTORY_POINTS);
  }

  function comparablePrice(value) {
    return value === null ? null : Math.round(value * 100);
  }

  function applyScan(previousState, rawProducts, options) {
    const settings = { ...DEFAULT_SETTINGS, ...(options || {}) };
    const at = options && options.at ? options.at : new Date().toISOString();
    const state = copyState(previousState);
    const unique = new Map();

    for (const raw of rawProducts || []) {
      const product = normalizeProduct(raw, at);
      if (product.id && product.name && isMessiSignedShirt(product)) unique.set(product.id, product);
    }

    const currentProducts = Object.fromEntries(unique);
    const createdEvents = [];

    if (!state.initialized) {
      state.initialized = true;
      state.firstScanAt = at;
      for (const product of unique.values()) appendHistory(state, product, at, ["baseline"]);
    } else {
      for (const product of unique.values()) {
        const previous = state.products[product.id];
        if (!previous) {
          appendHistory(state, product, at, ["new_listing"]);
          createdEvents.push(eventFor("new_listing", null, product, at, settings.threshold));
          continue;
        }

        const reasons = [];
        const oldPrice = comparablePrice(previous.price);
        const newPrice = comparablePrice(product.price);
        if (oldPrice !== newPrice) {
          if (oldPrice !== null && newPrice !== null && newPrice < oldPrice) {
            reasons.push("price_drop");
            createdEvents.push(eventFor("price_drop", previous, product, at, settings.threshold));
          } else if (oldPrice !== null && newPrice !== null && newPrice > oldPrice) {
            reasons.push("price_increase");
          } else {
            reasons.push("price_changed");
          }
        }

        if (comparablePrice(previous.regularPrice) !== comparablePrice(product.regularPrice)) {
          reasons.push(isOnSale(product) ? "sale_started" : "sale_ended");
          if (isOnSale(product) && !reasons.includes("price_drop")) {
            createdEvents.push(eventFor("sale_started", previous, product, at, settings.threshold));
          }
        }

        if (previous.inStock !== product.inStock) {
          const type = product.inStock ? "restock" : "out_of_stock";
          reasons.push(type);
          createdEvents.push(eventFor(type, previous, product, at, settings.threshold));
        }

        if (reasons.length) appendHistory(state, product, at, [...new Set(reasons)]);
      }
    }

    state.products = currentProducts;
    state.lastScanAt = at;
    state.scanCount += 1;
    state.events = [...createdEvents].reverse().concat(state.events).slice(0, MAX_EVENTS);

    return { state, events: createdEvents, products: [...unique.values()] };
  }

  function summarizeState(state, threshold) {
    const products = Object.values((state && state.products) || {});
    const qualifying = products.filter((product) => isWithinThreshold(product, threshold));
    return {
      tracked: products.length,
      withinThreshold: qualifying.length,
      availableWithinThreshold: qualifying.filter((product) => product.inStock).length,
      onSale: products.filter(isOnSale).length
    };
  }

  function relevantBadgeEvents(state, threshold) {
    const ceiling = finiteNumber(threshold);
    if (ceiling === null) return [];
    const seen = new Set();
    return ((state && state.events) || []).filter((event) => {
      if (!event || seen.has(event.id)) return false;
      const relevantType = event.type === "new_listing" || event.type === "price_drop";
      const relevantPrice = finiteNumber(event.newPrice);
      const qualifies = event.withinThreshold === true && event.inStock === true;
      if (!relevantType || !qualifies || relevantPrice === null || relevantPrice > ceiling) return false;
      seen.add(event.id);
      return true;
    });
  }

  function compactBadgeText(available, unseen) {
    const total = Math.max(0, Math.floor(Number(available) || 0));
    const pending = Math.max(0, Math.floor(Number(unseen) || 0));
    if (!pending) return total > 99 ? "99+" : String(total);
    const totalPart = String(Math.min(total, 99));
    const pendingPart = pending > 9 ? "+" : String(pending);
    return `${totalPart}•${pendingPart}`;
  }

  function eventWindowAfterCursor(state, badgeState) {
    const events = Array.isArray(state && state.events) ? state.events : [];
    const cursor = badgeState && badgeState.acknowledgedThroughEventId;
    if (cursor) {
      const cursorIndex = events.findIndex((event) => event && event.id === cursor);
      if (cursorIndex >= 0) return events.slice(0, cursorIndex);
    }
    const acknowledgedAt = badgeState && badgeState.acknowledgedAt;
    if (acknowledgedAt) {
      const cutoff = new Date(acknowledgedAt).getTime();
      if (Number.isFinite(cutoff)) {
        return events.filter((event) => new Date(event.at).getTime() > cutoff);
      }
    }
    return cursor ? [] : events;
  }

  function badgeModel(state, threshold, badgeState) {
    const available = summarizeState(state, threshold).availableWithinThreshold;
    const unseenState = { events: eventWindowAfterCursor(state, badgeState) };
    const unseenEvents = relevantBadgeEvents(unseenState, threshold);
    const newListings = unseenEvents.filter((event) => event.type === "new_listing").length;
    const priceDrops = unseenEvents.filter((event) => event.type === "price_drop").length;
    const unseen = unseenEvents.length;
    const jerseyWord = available === 1 ? "jersey" : "jerseys";
    const changeWord = unseen === 1 ? "change" : "changes";
    const details = [];
    if (newListings) details.push(`${newListings} new ${newListings === 1 ? "listing" : "listings"}`);
    if (priceDrops) details.push(`${priceDrops} price ${priceDrops === 1 ? "drop" : "drops"}`);
    const pendingText = unseen
      ? `${unseen} unseen qualifying ${changeWord}${details.length ? ` (${details.join(", ")})` : ""}`
      : "no unseen qualifying changes";

    return {
      available,
      unseen,
      newListings,
      priceDrops,
      text: compactBadgeText(available, unseen),
      pending: unseen > 0,
      title: `Messi Shirt Vault — ${available} available qualifying ${jerseyWord}; ${pendingText}.`
    };
  }

  function acknowledgeBadgeEvents(state, badgeState, throughEventId, acknowledgedAt) {
    const events = Array.isArray(state && state.events) ? state.events : [];
    const requestedCursor = typeof throughEventId === "string" ? throughEventId : null;
    const requestedIndex = requestedCursor
      ? events.findIndex((event) => event && event.id === requestedCursor)
      : -1;
    if (requestedIndex < 0) {
      return {
        acknowledgedThroughEventId: (badgeState && badgeState.acknowledgedThroughEventId) || null,
        acknowledgedAt: (badgeState && badgeState.acknowledgedAt) || null
      };
    }
    const currentCursor = badgeState && badgeState.acknowledgedThroughEventId;
    const currentIndex = currentCursor
      ? events.findIndex((event) => event && event.id === currentCursor)
      : -1;
    if (currentIndex >= 0 && currentIndex <= requestedIndex) {
      return {
        acknowledgedThroughEventId: currentCursor,
        acknowledgedAt: (badgeState && badgeState.acknowledgedAt) || null
      };
    }
    if (currentCursor && currentIndex < 0 && badgeState && badgeState.acknowledgedAt) {
      const requestedAt = new Date(events[requestedIndex].at).getTime();
      const currentAt = new Date(badgeState.acknowledgedAt).getTime();
      if (Number.isFinite(requestedAt) && Number.isFinite(currentAt) && requestedAt <= currentAt) {
        return {
          acknowledgedThroughEventId: currentCursor,
          acknowledgedAt: badgeState.acknowledgedAt
        };
      }
    }
    return {
      acknowledgedThroughEventId: requestedCursor,
      acknowledgedAt: acknowledgedAt || new Date().toISOString()
    };
  }

  function badgeStateForExistingHistory(state, acknowledgedAt) {
    const events = Array.isArray(state && state.events) ? state.events : [];
    return {
      acknowledgedThroughEventId: events[0] && events[0].id ? events[0].id : null,
      acknowledgedAt: events.length ? acknowledgedAt || new Date().toISOString() : null
    };
  }

  return {
    DEFAULT_CATALOG_URL,
    DEFAULT_SETTINGS,
    applyScan,
    acknowledgeBadgeEvents,
    badgeModel,
    badgeStateForExistingHistory,
    compactBadgeText,
    createEmptyState,
    finiteNumber,
    isMessiSignedShirt,
    isOnSale,
    isWithinThreshold,
    normalizeProduct,
    relevantBadgeEvents,
    summarizeState
  };
});
