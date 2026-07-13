"use strict";

const CORE = MessiTrackerCore;
const UI = MessiVaultUi;
let snapshot = null;
let activeFilter = "budget";
let selectedId = null;
let toastTimer = null;

const nodes = {
  headerStatus: document.querySelector("#headerStatus"),
  scanNow: document.querySelector("#scanNow"),
  summary: document.querySelector("#summarySentence"),
  lastRead: document.querySelector("#lastRead"),
  scanRhythm: document.querySelector("#scanRhythm"),
  recordBegan: document.querySelector("#recordBegan"),
  error: document.querySelector("#errorBanner"),
  count: document.querySelector("#resultCount"),
  search: document.querySelector("#searchInput"),
  sort: document.querySelector("#sortSelect"),
  inventory: document.querySelector("#inventoryList"),
  record: document.querySelector("#recordContent"),
  movement: document.querySelector("#movementList"),
  settingsForm: document.querySelector("#settingsForm"),
  threshold: document.querySelector("#thresholdInput"),
  interval: document.querySelector("#intervalInput"),
  catalog: document.querySelector("#catalogInput"),
  exportJson: document.querySelector("#exportJson"),
  exportCsv: document.querySelector("#exportCsv"),
  importJson: document.querySelector("#importJson"),
  importFile: document.querySelector("#importFile"),
  toast: document.querySelector("#toast")
};

function showToast(message) {
  clearTimeout(toastTimer);
  nodes.toast.textContent = message;
  nodes.toast.classList.add("visible");
  toastTimer = setTimeout(() => nodes.toast.classList.remove("visible"), 2800);
}

function statusLabel(status) {
  if (status.phase === "scanning") return ["Scanning catalogue", "live"];
  if (status.phase === "error") return ["Scan needs attention", "error"];
  return [status.lastScanAt ? `Read ${UI.relativeTime(status.lastScanAt)}` : "Ready for first scan", "live"];
}

function historyFor(id) {
  return (snapshot.state.histories[id] || []).slice().reverse();
}

function latestChange(id) {
  return historyFor(id).find((point) => !point.reasons.includes("baseline")) || null;
}

function reasonLabel(reasons) {
  const labels = {
    baseline: "Baseline recorded",
    new_listing: "New listing",
    price_drop: "Price dropped",
    price_increase: "Price increased",
    price_changed: "Price changed",
    sale_started: "Sale started",
    sale_ended: "Sale ended",
    restock: "Back in stock",
    out_of_stock: "Out of stock"
  };
  return (reasons || []).map((reason) => labels[reason] || reason.replace(/_/g, " ")).join(" · ");
}

function productPills(product) {
  const fragment = document.createDocumentFragment();
  if (!product.inStock) fragment.append(UI.element("span", "pill muted", "Unavailable"));
  else if (CORE.isOnSale(product)) fragment.append(UI.element("span", "pill garnet", "Sale"));
  else fragment.append(UI.element("span", "pill sky", "In stock"));
  if (product.badge && !/sale/i.test(product.badge)) fragment.append(UI.element("span", "pill", product.badge));
  return fragment;
}

function filteredProducts() {
  const query = nodes.search.value.trim().toLowerCase();
  let products = Object.values(snapshot.state.products);
  if (activeFilter === "budget") {
    products = products.filter((product) => CORE.isWithinThreshold(product, snapshot.settings.threshold));
  } else if (activeFilter === "unavailable") {
    products = products.filter((product) => !product.inStock);
  }
  if (query) products = products.filter((product) => product.name.toLowerCase().includes(query));

  const timestamp = (product) => {
    const point = latestChange(product.id);
    return point ? new Date(point.at).getTime() : 0;
  };
  products.sort((a, b) => {
    if (nodes.sort.value === "price-desc") return (b.price ?? -Infinity) - (a.price ?? -Infinity);
    if (nodes.sort.value === "recent") return timestamp(b) - timestamp(a);
    return (a.price ?? Infinity) - (b.price ?? Infinity);
  });
  return products;
}

function imageFor(product, className) {
  const image = UI.element("img", className);
  image.src = product.image || "";
  image.alt = "";
  image.loading = "lazy";
  image.addEventListener("error", () => image.removeAttribute("src"), { once: true });
  return image;
}

function renderInventory() {
  const products = filteredProducts();
  nodes.inventory.replaceChildren();
  nodes.count.textContent = `${products.length} ${products.length === 1 ? "record" : "records"}`;

  if (!products.length) {
    const empty = UI.element("div", "list-empty");
    const headline = activeFilter === "budget" ? "Nothing under the ceiling yet." : "No records match this view.";
    empty.append(UI.element("strong", "", headline));
    empty.append(
      document.createTextNode(
        snapshot.state.initialized
          ? "Adjust the filter or budget, then scan again when the catalogue changes."
          : "Run the first scan to establish your catalogue baseline."
      )
    );
    nodes.inventory.append(empty);
    return;
  }

  if (!products.some((product) => product.id === selectedId)) selectedId = products[0].id;
  for (const product of products) {
    const row = UI.element("button", `inventory-row${product.id === selectedId ? " selected" : ""}`);
    row.type = "button";
    row.dataset.id = product.id;
    row.setAttribute("aria-pressed", product.id === selectedId ? "true" : "false");
    row.append(imageFor(product, "item-image"));

    const main = UI.element("span", "item-main");
    main.append(UI.element("span", "item-name", product.name));
    const meta = UI.element("span", "item-meta");
    meta.append(productPills(product));
    const change = latestChange(product.id);
    if (change) meta.append(UI.element("span", "item-change", `${reasonLabel(change.reasons)} · ${UI.relativeTime(change.at)}`));
    main.append(meta);
    row.append(main);

    const price = UI.element("span", "item-price");
    if (product.regularPrice) price.append(UI.element("del", "", UI.money(product.regularPrice, product.currency)));
    price.append(document.createTextNode(UI.money(product.price, product.currency)));
    row.append(price);
    row.addEventListener("click", () => {
      selectedId = product.id;
      renderInventory();
      renderRecord();
    });
    nodes.inventory.append(row);
  }
}

function renderRecord() {
  const product = snapshot.state.products[selectedId];
  nodes.record.replaceChildren();
  if (!product) {
    nodes.record.className = "record-content empty-number";
    nodes.record.append(UI.element("p", "eyebrow", "Selected record"));
    nodes.record.append(UI.element("h2", "", "Choose a shirt"));
    nodes.record.append(UI.element("p", "record-empty", "Select an item from the ledger to inspect its price and availability history."));
    return;
  }

  nodes.record.className = "record-content";
  nodes.record.append(UI.element("p", "eyebrow", "Selected record"));
  nodes.record.append(UI.element("h2", "", product.name));
  const hero = UI.element("div", "record-hero");
  hero.append(imageFor(product, ""));
  const priceBlock = UI.element("div", "");
  const price = UI.element("p", "record-price");
  if (product.regularPrice) price.append(UI.element("del", "", `Was ${UI.money(product.regularPrice, product.currency)}`));
  price.append(document.createTextNode(UI.money(product.price, product.currency)));
  priceBlock.append(price, productPills(product));
  const link = UI.element("a", "record-link", "View official listing ↗");
  link.href = product.url;
  link.target = "_blank";
  link.rel = "noreferrer";
  priceBlock.append(link);
  hero.append(priceBlock);
  nodes.record.append(hero, UI.element("h3", "history-title", "Recorded history"));

  const history = UI.element("div", "history-list");
  historyFor(product.id).slice(0, 7).forEach((point) => {
    const row = UI.element("div", "history-row");
    row.append(UI.element("span", "history-mark"));
    const copy = UI.element("span", "history-copy");
    copy.append(UI.element("strong", "", reasonLabel(point.reasons)));
    copy.append(UI.element("small", "", UI.dateTime(point.at)));
    row.append(copy, UI.element("span", "history-price", UI.money(point.price, product.currency)));
    history.append(row);
  });
  nodes.record.append(history);
}

function renderMovement() {
  nodes.movement.replaceChildren();
  const events = snapshot.state.events.slice(0, 16);
  if (!events.length) {
    nodes.movement.append(
      UI.element(
        "div",
        "list-empty",
        snapshot.state.initialized
          ? "No movement yet. This archive begins with the first change after your baseline."
          : "Your first scan establishes a baseline without creating false new-listing alerts."
      )
    );
    return;
  }
  events.forEach((event) => {
    const row = UI.element("div", "movement-row");
    row.append(UI.element("time", "movement-time", UI.dateTime(event.at)));
    const [label, tone] = UI.eventMeta(event.type);
    row.append(UI.element("span", `pill ${tone}`, label));
    row.append(UI.element("span", "movement-name", event.name));
    const priceText =
      event.type === "price_drop" && event.oldPrice !== null
        ? `${UI.money(event.oldPrice)} → ${UI.money(event.newPrice)}`
        : UI.money(event.newPrice);
    row.append(UI.element("span", "movement-price", priceText));
    nodes.movement.append(row);
  });
}

function renderHeader() {
  const summary = CORE.summarizeState(snapshot.state, snapshot.settings.threshold);
  const [label, tone] = statusLabel(snapshot.status);
  nodes.headerStatus.replaceChildren();
  nodes.headerStatus.append(UI.element("i", `status-dot ${tone}`), document.createTextNode(label));
  nodes.summary.innerHTML = snapshot.state.initialized
    ? `<strong>${summary.availableWithinThreshold}</strong> of ${summary.tracked} tracked shirts are available at or below <strong>${UI.money(snapshot.settings.threshold)}</strong>. The ledger stores only price or stock changes.`
    : `Your first scan will record the current catalogue as a quiet baseline under <strong>${UI.money(snapshot.settings.threshold)}</strong>.`;
  nodes.lastRead.textContent = UI.dateTime(snapshot.state.lastScanAt);
  nodes.scanRhythm.textContent = `Every ${snapshot.settings.intervalMinutes} ${snapshot.settings.intervalMinutes === 1 ? "minute" : "minutes"}`;
  nodes.recordBegan.textContent = snapshot.state.firstScanAt ? UI.dateTime(snapshot.state.firstScanAt, true) : "Awaiting baseline";
  nodes.error.hidden = snapshot.status.phase !== "error";
  nodes.error.textContent = snapshot.status.lastError || "";
}

function renderSettings() {
  if (document.activeElement && nodes.settingsForm.contains(document.activeElement)) return;
  nodes.threshold.value = snapshot.settings.threshold;
  nodes.interval.value = snapshot.settings.intervalMinutes;
  nodes.catalog.value = snapshot.settings.catalogUrl;
}

function render() {
  renderHeader();
  renderInventory();
  renderRecord();
  renderMovement();
  renderSettings();
}

async function refresh() {
  try {
    snapshot = await UI.message({ type: "GET_SNAPSHOT" });
    render();
  } catch (error) {
    nodes.error.hidden = false;
    nodes.error.textContent = error.message;
  }
}

document.querySelectorAll(".filter-tab").forEach((button) => {
  button.addEventListener("click", () => {
    activeFilter = button.dataset.filter;
    document.querySelectorAll(".filter-tab").forEach((item) => item.classList.toggle("active", item === button));
    renderInventory();
    renderRecord();
  });
});
nodes.search.addEventListener("input", () => {
  renderInventory();
  renderRecord();
});
nodes.sort.addEventListener("change", () => {
  renderInventory();
  renderRecord();
});

nodes.scanNow.addEventListener("click", async () => {
  nodes.scanNow.disabled = true;
  nodes.scanNow.textContent = "Scanning…";
  try {
    const result = await UI.message({ type: "SCAN_NOW" });
    showToast(result.events.length ? `${result.events.length} catalogue changes recorded.` : "Scan complete. No changes found.");
  } catch (error) {
    showToast(error.message);
  } finally {
    nodes.scanNow.disabled = false;
    nodes.scanNow.textContent = "Scan catalogue";
    await refresh();
  }
});

nodes.settingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await UI.message({
      type: "SAVE_SETTINGS",
      settings: {
        ...snapshot.settings,
        threshold: Number(nodes.threshold.value),
        intervalMinutes: Number(nodes.interval.value),
        catalogUrl: nodes.catalog.value.trim()
      }
    });
    showToast("Settings saved.");
    await refresh();
  } catch (error) {
    showToast(error.message);
  }
});

nodes.exportJson.addEventListener("click", () => {
  const data = {
    format: "messi-shirt-vault",
    version: 1,
    exportedAt: new Date().toISOString(),
    settings: snapshot.settings,
    state: snapshot.state
  };
  UI.download(`messi-shirt-vault-${new Date().toISOString().slice(0, 10)}.json`, "application/json", JSON.stringify(data, null, 2));
  showToast("Full ledger exported as JSON.");
});

function csvCell(value) {
  const string = value === null || value === undefined ? "" : String(value);
  return `"${string.replace(/"/g, '""')}"`;
}

nodes.exportCsv.addEventListener("click", () => {
  const rows = [["product_id", "name", "url", "recorded_at", "price_gbp", "regular_price_gbp", "in_stock", "reasons"]];
  Object.entries(snapshot.state.histories).forEach(([id, history]) => {
    const product = snapshot.state.products[id] || {};
    history.forEach((point) => rows.push([id, product.name, product.url, point.at, point.price, point.regularPrice, point.inStock, point.reasons.join("|")]));
  });
  UI.download(
    `messi-shirt-history-${new Date().toISOString().slice(0, 10)}.csv`,
    "text/csv;charset=utf-8",
    rows.map((row) => row.map(csvCell).join(",")).join("\r\n")
  );
  showToast("Price history exported as CSV.");
});

nodes.importJson.addEventListener("click", () => nodes.importFile.click());
nodes.importFile.addEventListener("change", async () => {
  const file = nodes.importFile.files[0];
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    if (data.format !== "messi-shirt-vault") throw new Error("Choose a JSON export created by Messi Shirt Vault.");
    await UI.message({ type: "IMPORT_DATA", data });
    showToast("Ledger imported.");
    await refresh();
  } catch (error) {
    showToast(error.message);
  } finally {
    nodes.importFile.value = "";
  }
});

chrome.storage.onChanged.addListener(() => refresh());
refresh();
