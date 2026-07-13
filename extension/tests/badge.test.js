"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Core = require("../lib/core.js");

function shirt(id, price) {
  return {
    id,
    name: `Lionel Messi Official Signed Argentina Home Shirt ${id}`,
    url: `https://www.icons.com/${id}.html`,
    image: `https://www.icons.com/media/${id}.webp`,
    price,
    regularPrice: null,
    inStock: true,
    currency: "GBP",
    badge: ""
  };
}

test("badge shows available total plus exact unseen qualifying listing and drop counts", () => {
  const affordable = Array.from({ length: 14 }, (_, index) => shirt(`baseline-${index}`, 1700 + index));
  const expensive = shirt("expensive", 2300);
  const baseline = Core.applyScan(Core.createEmptyState(), [...affordable, expensive], {
    threshold: 2000,
    at: "2026-07-13T10:00:00.000Z"
  });
  const reduced = { ...expensive, price: 1950, regularPrice: 2300, badge: "SALE" };
  const arrival = shirt("arrival", 1900);
  const changed = Core.applyScan(baseline.state, [...affordable, reduced, arrival], {
    threshold: 2000,
    at: "2026-07-13T10:05:00.000Z"
  });

  const badge = Core.badgeModel(changed.state, 2000, {
    acknowledgedThroughEventId: null,
    acknowledgedAt: null
  });
  assert.deepEqual(
    {
      available: badge.available,
      unseen: badge.unseen,
      newListings: badge.newListings,
      priceDrops: badge.priceDrops,
      text: badge.text,
      pending: badge.pending
    },
    { available: 16, unseen: 2, newListings: 1, priceDrops: 1, text: "16•2", pending: true }
  );
  assert.equal(
    badge.title,
    "Messi Shirt Vault — 16 available qualifying jerseys; 2 unseen qualifying changes (1 new listing, 1 price drop)."
  );
});

test("acknowledging the popup clears pending badge state without changing event history", () => {
  const baseline = Core.applyScan(Core.createEmptyState(), [shirt("original", 2200)], {
    threshold: 2000,
    at: "2026-07-13T10:00:00.000Z"
  });
  const changed = Core.applyScan(
    baseline.state,
    [shirt("original", 1900), shirt("arrival", 1800)],
    { threshold: 2000, at: "2026-07-13T10:05:00.000Z" }
  );
  const historyBefore = JSON.parse(JSON.stringify(changed.state));
  const acknowledged = Core.acknowledgeBadgeEvents(
    changed.state,
    { acknowledgedThroughEventId: null, acknowledgedAt: null },
    changed.state.events[0].id,
    "2026-07-13T10:06:00.000Z"
  );
  const badge = Core.badgeModel(changed.state, 2000, acknowledged);

  assert.equal(acknowledged.acknowledgedAt, "2026-07-13T10:06:00.000Z");
  assert.equal(acknowledged.acknowledgedThroughEventId, changed.state.events[0].id);
  assert.equal(badge.text, "2");
  assert.equal(badge.unseen, 0);
  assert.equal(badge.pending, false);
  assert.equal(
    badge.title,
    "Messi Shirt Vault — 2 available qualifying jerseys; no unseen qualifying changes."
  );
  assert.deepEqual(changed.state, historyBefore);
  assert.equal(changed.state.events.length, 2);
});

test("badge text caps both large totals and pending counts to four characters", () => {
  const products = Object.fromEntries(
    Array.from({ length: 105 }, (_, index) => {
      const product = Core.normalizeProduct(shirt(`shirt-${index}`, 1800), "2026-07-13T10:00:00.000Z");
      return [product.id, product];
    })
  );
  const events = Array.from({ length: 12 }, (_, index) => ({
    id: `event-${index}`,
    type: "new_listing",
    at: `2026-07-13T10:${String(index).padStart(2, "0")}:00.000Z`,
    newPrice: 1800,
    withinThreshold: true,
    inStock: true
  }));
  const state = { ...Core.createEmptyState(), initialized: true, products, events };

  const pending = Core.badgeModel(state, 2000, {
    acknowledgedThroughEventId: null,
    acknowledgedAt: null
  });
  assert.equal(pending.text, "99•+");
  assert.equal(pending.text.length, 4);
  assert.equal(pending.available, 105);
  assert.equal(pending.unseen, 12);

  const acknowledged = Core.acknowledgeBadgeEvents(
    state,
    null,
    state.events[0].id,
    "2026-07-13T10:10:00.000Z"
  );
  const normal = Core.badgeModel(state, 2000, acknowledged);
  assert.equal(normal.text, "99+");
  assert.equal(normal.available, 105);
  assert.equal(normal.unseen, 0);
});

test("badge ignores restocks, sales and events above the current threshold", () => {
  const product = Core.normalizeProduct(shirt("one", 1800), "2026-07-13T10:00:00.000Z");
  const state = {
    ...Core.createEmptyState(),
    initialized: true,
    products: { one: product },
    events: [
      { id: "drop", type: "price_drop", newPrice: 1800, withinThreshold: true, inStock: true },
      { id: "sold-drop", type: "price_drop", newPrice: 1700, withinThreshold: true, inStock: false },
      { id: "restock", type: "restock", newPrice: 1800, withinThreshold: true, inStock: true },
      { id: "sale", type: "sale_started", newPrice: 1800, withinThreshold: true, inStock: true },
      { id: "expensive", type: "new_listing", newPrice: 2200, withinThreshold: false, inStock: true }
    ]
  };
  const badge = Core.badgeModel(state, 2000, null);
  assert.equal(badge.text, "1•1");
  assert.equal(badge.unseen, 1);
  assert.equal(badge.newListings, 0);
  assert.equal(badge.priceDrops, 1);
});

test("migration marks existing history read while later events remain pending", () => {
  const oldEvent = {
    id: "old-event",
    type: "new_listing",
    at: "2026-07-13T09:00:00.000Z",
    newPrice: 1800,
    withinThreshold: true,
    inStock: true
  };
  const product = Core.normalizeProduct(shirt("one", 1800), oldEvent.at);
  const existingState = {
    ...Core.createEmptyState(),
    initialized: true,
    products: { one: product },
    events: [oldEvent]
  };
  const migrated = Core.badgeStateForExistingHistory(existingState, "2026-07-13T09:30:00.000Z");
  assert.equal(migrated.acknowledgedThroughEventId, "old-event");
  assert.equal(Core.badgeModel(existingState, 2000, migrated).unseen, 0);

  const freshEvent = {
    id: "fresh-event",
    type: "price_drop",
    at: "2026-07-13T10:00:00.000Z",
    newPrice: 1700,
    withinThreshold: true,
    inStock: true
  };
  const afterScan = { ...existingState, events: [freshEvent, oldEvent] };
  const badge = Core.badgeModel(afterScan, 2000, migrated);
  assert.equal(badge.unseen, 1);
  assert.equal(badge.text, "1•1");
});

test("snapshot cursor leaves a concurrent newer scan unread", () => {
  const rendered = {
    id: "rendered-event",
    type: "new_listing",
    at: "2026-07-13T10:00:00.000Z",
    newPrice: 1800,
    withinThreshold: true,
    inStock: true
  };
  const concurrent = {
    id: "concurrent-event",
    type: "price_drop",
    at: "2026-07-13T10:00:01.000Z",
    newPrice: 1700,
    withinThreshold: true,
    inStock: true
  };
  const product = Core.normalizeProduct(shirt("one", 1700), concurrent.at);
  const currentState = {
    ...Core.createEmptyState(),
    initialized: true,
    products: { one: product },
    events: [concurrent, rendered]
  };

  const acknowledged = Core.acknowledgeBadgeEvents(
    currentState,
    { acknowledgedThroughEventId: null, acknowledgedAt: null },
    "rendered-event",
    "2026-07-13T10:00:02.000Z"
  );
  const badge = Core.badgeModel(currentState, 2000, acknowledged);
  assert.equal(badge.unseen, 1);
  assert.equal(badge.priceDrops, 1);
  assert.equal(badge.text, "1•1");
});

test("out-of-order popup acknowledgements never rewind a newer cursor", () => {
  const newest = {
    id: "newest",
    type: "price_drop",
    at: "2026-07-13T10:02:00.000Z",
    newPrice: 1700,
    withinThreshold: true,
    inStock: true
  };
  const older = {
    id: "older",
    type: "new_listing",
    at: "2026-07-13T10:01:00.000Z",
    newPrice: 1800,
    withinThreshold: true,
    inStock: true
  };
  const product = Core.normalizeProduct(shirt("one", 1700), newest.at);
  const state = {
    ...Core.createEmptyState(),
    initialized: true,
    products: { one: product },
    events: [newest, older]
  };
  const newerAcknowledgement = Core.acknowledgeBadgeEvents(
    state,
    null,
    "newest",
    "2026-07-13T10:03:00.000Z"
  );
  const staleAcknowledgement = Core.acknowledgeBadgeEvents(
    state,
    newerAcknowledgement,
    "older",
    "2026-07-13T10:04:00.000Z"
  );

  assert.deepEqual(staleAcknowledgement, newerAcknowledgement);
  assert.equal(Core.badgeModel(state, 2000, staleAcknowledgement).unseen, 0);
});
