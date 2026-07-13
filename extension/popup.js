"use strict";

const UI = MessiVaultUi;
const CORE = MessiTrackerCore;
const nodes = {
  available: document.querySelector("#availableCount"),
  threshold: document.querySelector("#thresholdValue"),
  tracked: document.querySelector("#trackedCount"),
  events: document.querySelector("#recentEvents"),
  status: document.querySelector("#scanStatus"),
  dot: document.querySelector("#statusDot"),
  scan: document.querySelector("#scanNow"),
  open: document.querySelector("#openDashboard")
};

function renderEvent(event) {
  const anchor = UI.element("a", "event-row");
  anchor.href = event.url;
  anchor.target = "_blank";
  anchor.rel = "noreferrer";
  const name = UI.element("span", "event-name", event.name);
  const price = UI.element("span", "event-price", UI.money(event.newPrice));
  const meta = UI.element("span", "event-meta");
  const [label] = UI.eventMeta(event.type);
  meta.append(UI.element("span", "mark", "◆"), document.createTextNode(`${label} · ${UI.relativeTime(event.at)}`));
  anchor.append(name, price, meta);
  return anchor;
}

function render(snapshot) {
  const summary = CORE.summarizeState(snapshot.state, snapshot.settings.threshold);
  nodes.available.textContent = String(summary.availableWithinThreshold);
  nodes.threshold.textContent = UI.money(snapshot.settings.threshold);
  nodes.tracked.textContent = `${summary.tracked} tracked`;
  nodes.events.replaceChildren();
  const events = snapshot.state.events.filter((event) => event.withinThreshold).slice(0, 3);
  if (!events.length) {
    nodes.events.append(
      UI.element(
        "p",
        "event-empty",
        snapshot.state.initialized
          ? "No qualifying movement yet. The first scan is a clean baseline; changes appear here afterward."
          : "The first scan will quietly establish today’s catalogue as your baseline."
      )
    );
  } else {
    events.forEach((event) => nodes.events.append(renderEvent(event)));
  }

  nodes.dot.className = "status-dot";
  if (snapshot.status.phase === "scanning") {
    nodes.dot.classList.add("live");
    nodes.status.textContent = "Reading the Icons.com catalogue…";
  } else if (snapshot.status.phase === "error") {
    nodes.dot.classList.add("error");
    nodes.status.textContent = snapshot.status.lastError || "The last scan failed.";
  } else {
    nodes.dot.classList.add("live");
    nodes.status.textContent = snapshot.state.lastScanAt
      ? `Last scan ${UI.relativeTime(snapshot.state.lastScanAt)} · every ${snapshot.settings.intervalMinutes} min`
      : "Ready to establish the first baseline";
  }
}

async function refresh(acknowledgeRenderedSnapshot) {
  try {
    const snapshot = await UI.message({ type: "GET_SNAPSHOT" });
    render(snapshot);
    if (acknowledgeRenderedSnapshot) {
      await UI.message({
        type: "ACK_BADGE",
        throughEventId: snapshot.state.events[0] ? snapshot.state.events[0].id : null
      });
    }
  } catch (error) {
    nodes.dot.className = "status-dot error";
    nodes.status.textContent = error.message;
  }
}

nodes.scan.addEventListener("click", async () => {
  nodes.scan.disabled = true;
  nodes.scan.textContent = "Scanning…";
  try {
    await UI.message({ type: "SCAN_NOW" });
  } catch (error) {
    nodes.status.textContent = error.message;
    nodes.dot.className = "status-dot error";
  } finally {
    nodes.scan.disabled = false;
    nodes.scan.textContent = "Scan now";
    await refresh(true);
  }
});

nodes.open.addEventListener("click", () => chrome.runtime.openOptionsPage());
chrome.storage.onChanged.addListener(() => refresh());

async function openPopup() {
  await refresh(true);
}

openPopup();
