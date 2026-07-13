"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Core = require("../lib/core.js");

function shirt(overrides) {
  return {
    id: "32897",
    name: "Lionel Messi Official Back Signed and Hero Framed Barcelona Home Shirt",
    url: "https://www.icons.com/messi-shirt-32897.html",
    image: "https://www.icons.com/media/shirt.jpg",
    price: 2000,
    regularPrice: null,
    inStock: true,
    currency: "GBP",
    badge: "",
    ...overrides
  };
}

test("classifier accepts signed Messi shirts and rejects adjacent memorabilia", () => {
  assert.equal(Core.isMessiSignedShirt(shirt()), true);
  assert.equal(Core.isMessiSignedShirt(shirt({ name: "Lionel Messi Autographed Argentina Jersey" })), true);
  assert.equal(Core.isMessiSignedShirt(shirt({ name: "Lionel Messi Signed Argentina Photograph" })), false);
  assert.equal(Core.isMessiSignedShirt(shirt({ name: "Lionel Messi Framed Barcelona Shirt" })), false);
  assert.equal(Core.isMessiSignedShirt(shirt({ name: "Cristiano Ronaldo Signed Home Shirt" })), false);
});

test("threshold is inclusive and price parsing handles GBP formatting", () => {
  const normalized = Core.normalizeProduct(shirt({ price: "£2,000.00" }), "2026-07-13T10:00:00.000Z");
  assert.equal(normalized.price, 2000);
  assert.equal(Core.isWithinThreshold(normalized, 2000), true);
  assert.equal(Core.isWithinThreshold({ ...normalized, price: 2000.01 }, 2000), false);
});

test("first scan is a quiet baseline, not a batch of new listings", () => {
  const result = Core.applyScan(Core.createEmptyState(), [shirt()], {
    threshold: 2000,
    at: "2026-07-13T10:00:00.000Z"
  });
  assert.equal(result.state.initialized, true);
  assert.deepEqual(result.events, []);
  assert.deepEqual(result.state.histories["32897"][0].reasons, ["baseline"]);
});

test("unchanged scans do not add history points", () => {
  const baseline = Core.applyScan(Core.createEmptyState(), [shirt()], {
    at: "2026-07-13T10:00:00.000Z"
  }).state;
  const repeat = Core.applyScan(baseline, [shirt()], {
    at: "2026-07-13T10:05:00.000Z"
  });
  assert.equal(repeat.state.histories["32897"].length, 1);
  assert.deepEqual(repeat.events, []);
});

test("price drops create one change-only point and an event", () => {
  const baseline = Core.applyScan(Core.createEmptyState(), [shirt({ price: 2300 })], {
    threshold: 2000,
    at: "2026-07-13T10:00:00.000Z"
  }).state;
  const drop = Core.applyScan(baseline, [shirt({ price: 1950, regularPrice: 2300, badge: "SALE" })], {
    threshold: 2000,
    at: "2026-07-13T10:05:00.000Z"
  });
  assert.equal(drop.state.histories["32897"].length, 2);
  assert.deepEqual(drop.state.histories["32897"][1].reasons.sort(), ["price_drop", "sale_started"]);
  assert.equal(drop.events.length, 1);
  assert.equal(drop.events[0].type, "price_drop");
  assert.equal(drop.events[0].oldPrice, 2300);
  assert.equal(drop.events[0].newPrice, 1950);
  assert.equal(drop.events[0].withinThreshold, true);
});

test("stock transitions distinguish unavailable and restocked", () => {
  const baseline = Core.applyScan(Core.createEmptyState(), [shirt()], {
    at: "2026-07-13T10:00:00.000Z"
  }).state;
  const unavailable = Core.applyScan(baseline, [shirt({ inStock: false })], {
    at: "2026-07-13T10:05:00.000Z"
  });
  assert.equal(unavailable.events[0].type, "out_of_stock");
  const restocked = Core.applyScan(unavailable.state, [shirt({ inStock: true })], {
    at: "2026-07-13T10:10:00.000Z"
  });
  assert.equal(restocked.events[0].type, "restock");
});

test("a product introduced after baseline is a new listing", () => {
  const baseline = Core.applyScan(Core.createEmptyState(), [shirt()], {
    at: "2026-07-13T10:00:00.000Z"
  }).state;
  const newItem = shirt({
    id: "new-10",
    name: "Lionel Messi Official Signed Argentina 2026 Home Shirt",
    url: "https://www.icons.com/new-10.html",
    price: 1800
  });
  const next = Core.applyScan(baseline, [shirt(), newItem], {
    threshold: 2000,
    at: "2026-07-13T10:05:00.000Z"
  });
  const event = next.events.find((item) => item.productId === "new-10");
  assert.equal(event.type, "new_listing");
  assert.equal(event.withinThreshold, true);
  assert.deepEqual(next.state.histories["new-10"][0].reasons, ["new_listing"]);
});

test("summary separates tracked shirts from available items within budget", () => {
  const state = Core.applyScan(
    Core.createEmptyState(),
    [shirt(), shirt({ id: "expensive", url: "https://www.icons.com/expensive.html", price: 2600 }), shirt({ id: "sold", url: "https://www.icons.com/sold.html", price: 1700, inStock: false })],
    { at: "2026-07-13T10:00:00.000Z" }
  ).state;
  assert.deepEqual(Core.summarizeState(state, 2000), {
    tracked: 3,
    withinThreshold: 2,
    availableWithinThreshold: 1,
    onSale: 0
  });
});

test("controlled scan sequence keeps UI history accurate and never duplicates unchanged alerts", () => {
  const original = shirt({ price: 2300 });
  const arrival = shirt({
    id: "arrival-10",
    name: "Lionel Messi Official Signed Argentina 2026 Home Shirt",
    url: "https://www.icons.com/arrival-10.html",
    price: 1900
  });

  const baseline = Core.applyScan(Core.createEmptyState(), [original], {
    threshold: 2000,
    at: "2026-07-13T10:00:00.000Z"
  });
  assert.deepEqual(baseline.events, []);

  const withArrival = Core.applyScan(baseline.state, [original, arrival], {
    threshold: 2000,
    at: "2026-07-13T10:05:00.000Z"
  });
  assert.deepEqual(withArrival.events.map((event) => event.type), ["new_listing"]);

  const reducedOriginal = shirt({ price: 1950, regularPrice: 2300, badge: "SALE" });
  const withReduction = Core.applyScan(withArrival.state, [reducedOriginal, arrival], {
    threshold: 2000,
    at: "2026-07-13T10:10:00.000Z"
  });
  assert.deepEqual(withReduction.events.map((event) => event.type), ["price_drop"]);
  assert.equal(withReduction.events[0].withinThreshold, true);

  const eventIdsBeforeRescan = withReduction.state.events.map((event) => event.id);
  const unchanged = Core.applyScan(withReduction.state, [reducedOriginal, arrival], {
    threshold: 2000,
    at: "2026-07-13T10:15:00.000Z"
  });

  assert.deepEqual(unchanged.events, []);
  assert.deepEqual(unchanged.state.events.map((event) => event.id), eventIdsBeforeRescan);
  assert.deepEqual(unchanged.state.events.map((event) => event.type), ["price_drop", "new_listing"]);
  assert.deepEqual(unchanged.state.histories["32897"].map((point) => point.reasons), [
    ["baseline"],
    ["price_drop", "sale_started"]
  ]);
  assert.deepEqual(unchanged.state.histories["arrival-10"].map((point) => point.reasons), [["new_listing"]]);
  assert.equal(unchanged.state.products["32897"].price, 1950);
  assert.equal(unchanged.state.lastScanAt, "2026-07-13T10:15:00.000Z");
  assert.equal(unchanged.state.scanCount, 4);
  assert.deepEqual(Core.summarizeState(unchanged.state, 2000), {
    tracked: 2,
    withinThreshold: 2,
    availableWithinThreshold: 2,
    onSale: 1
  });
});
