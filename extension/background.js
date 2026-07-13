"use strict";

importScripts("lib/core.js");

const CORE = MessiTrackerCore;
const KEYS = Object.freeze({
  settings: "vaultSettings",
  state: "vaultState",
  status: "vaultScanStatus",
  badge: "vaultBadgeState"
});
const ALARM_NAME = "messi-shirt-vault-scan";
let activeScan = null;
let offscreenCreation = null;
let badgeRefresh = Promise.resolve();

function storageGet(keys) {
  return chrome.storage.local.get(keys);
}

function storageSet(values) {
  return chrome.storage.local.set(values);
}

function sanitizeSettings(input) {
  const source = { ...CORE.DEFAULT_SETTINGS, ...(input || {}) };
  let catalogUrl = CORE.DEFAULT_CATALOG_URL;
  try {
    const parsed = new URL(source.catalogUrl);
    if (parsed.protocol === "https:" && /(^|\.)icons\.com$/i.test(parsed.hostname)) catalogUrl = parsed.toString();
  } catch (_) {
    // Keep the safe default.
  }
  const threshold = Math.min(100000, Math.max(1, Number(source.threshold) || 2000));
  const intervalMinutes = Math.min(1440, Math.max(1, Number(source.intervalMinutes) || 5));
  const maxPages = Math.min(12, Math.max(1, Number(source.maxPages) || 6));
  return { catalogUrl, threshold, intervalMinutes, maxPages };
}

async function readSnapshot() {
  const stored = await storageGet([KEYS.settings, KEYS.state, KEYS.status, KEYS.badge]);
  const state = stored[KEYS.state] || CORE.createEmptyState();
  const storedBadgeState = stored[KEYS.badge];
  const badgeState =
    storedBadgeState && Object.prototype.hasOwnProperty.call(storedBadgeState, "acknowledgedThroughEventId")
      ? storedBadgeState
      : CORE.badgeStateForExistingHistory(state);
  return {
    settings: sanitizeSettings(stored[KEYS.settings]),
    state,
    status: stored[KEYS.status] || { phase: "idle", lastError: null, source: null },
    badgeState
  };
}

async function setStatus(patch) {
  const stored = await storageGet(KEYS.status);
  const status = { phase: "idle", lastError: null, source: null, ...(stored[KEYS.status] || {}), ...patch };
  await storageSet({ [KEYS.status]: status });
  return status;
}

async function ensureOffscreenDocument() {
  let exists = false;
  if (chrome.offscreen.hasDocument) {
    exists = await chrome.offscreen.hasDocument();
  } else if (chrome.runtime.getContexts) {
    const contexts = await chrome.runtime.getContexts({
      contextTypes: ["OFFSCREEN_DOCUMENT"],
      documentUrls: [chrome.runtime.getURL("offscreen.html")]
    });
    exists = contexts.length > 0;
  } else {
    const matchedClients = await clients.matchAll();
    const offscreenUrl = chrome.runtime.getURL("offscreen.html");
    exists = matchedClients.some((client) => client.url === offscreenUrl);
  }
  if (exists) return;
  if (!offscreenCreation) {
    offscreenCreation = chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["DOM_PARSER"],
      justification: "Parse the public Icons.com catalogue without changing the user's active tab."
    }).finally(() => {
      offscreenCreation = null;
    });
  }
  await offscreenCreation;
}

async function parseHtml(html, pageUrl) {
  await ensureOffscreenDocument();
  const response = await chrome.runtime.sendMessage({
    target: "offscreen",
    type: "PARSE_HTML",
    html,
    pageUrl
  });
  if (!response || !response.ok) throw new Error((response && response.error) || "Catalogue parsing failed.");
  return response.result;
}

async function scanWithFetch(settings) {
  const products = [];
  const seen = new Set();
  const visitedPages = new Set();
  let pageUrl = settings.catalogUrl;

  for (let page = 0; page < settings.maxPages && pageUrl; page += 1) {
    if (visitedPages.has(pageUrl)) break;
    visitedPages.add(pageUrl);
    const response = await fetch(pageUrl, { cache: "no-store", credentials: "omit", redirect: "follow" });
    if (!response.ok) throw new Error(`Icons.com returned HTTP ${response.status}.`);
    const html = await response.text();
    const parsed = await parseHtml(html, response.url || pageUrl);
    if (!parsed.products.length && page === 0) throw new Error("The catalogue response contained no product cards.");
    for (const product of parsed.products) {
      const key = product.id || product.url;
      if (key && !seen.has(key)) {
        seen.add(key);
        products.push(product);
      }
    }
    pageUrl = parsed.nextPage;
  }

  if (!products.length) throw new Error("No signed-shirt listings were found.");
  return products;
}

function waitForTab(tabId, timeoutMs) {
  return new Promise((resolve, reject) => {
    let timer;
    const finish = (error) => {
      chrome.tabs.onUpdated.removeListener(onUpdated);
      clearTimeout(timer);
      if (error) reject(error);
      else resolve();
    };
    const onUpdated = (updatedId, changeInfo) => {
      if (updatedId === tabId && changeInfo.status === "complete") finish();
    };
    chrome.tabs.onUpdated.addListener(onUpdated);
    timer = setTimeout(() => finish(new Error("The background catalogue tab timed out.")), timeoutMs);
    chrome.tabs.get(tabId).then((tab) => {
      if (tab.status === "complete") finish();
    }).catch(() => {});
  });
}

async function scrapeTab(tabId) {
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    files: ["lib/dom-parser.js", "scraper-injected.js"]
  });
  const value = results && results[0] && results[0].result;
  if (!value || !Array.isArray(value.products)) throw new Error("The live catalogue could not be read.");
  return value;
}

async function scanWithInactiveTab(settings) {
  const tab = await chrome.tabs.create({ url: settings.catalogUrl, active: false });
  const products = [];
  const seen = new Set();
  const visitedPages = new Set();
  let pageUrl = settings.catalogUrl;
  try {
    for (let page = 0; page < settings.maxPages && pageUrl; page += 1) {
      if (visitedPages.has(pageUrl)) break;
      visitedPages.add(pageUrl);
      if (page > 0) {
        await chrome.tabs.update(tab.id, { url: pageUrl, active: false });
      }
      await waitForTab(tab.id, 30000);
      const parsed = await scrapeTab(tab.id);
      for (const product of parsed.products) {
        const key = product.id || product.url;
        if (key && !seen.has(key)) {
          seen.add(key);
          products.push(product);
        }
      }
      pageUrl = parsed.nextPage;
    }
  } finally {
    await chrome.tabs.remove(tab.id).catch(() => {});
  }
  if (!products.length) throw new Error("No product cards were visible in the live catalogue.");
  return products;
}

async function paintBadge(state, settings, badgeState) {
  const model = CORE.badgeModel(state, settings.threshold, badgeState);
  await Promise.all([
    chrome.action.setBadgeText({ text: model.text }),
    chrome.action.setBadgeBackgroundColor({ color: model.pending ? "#C34B6D" : "#78BDE8" }),
    chrome.action.setTitle({ title: model.title }),
    chrome.action.setBadgeTextColor
      ? chrome.action.setBadgeTextColor({ color: model.pending ? "#FFFFFF" : "#08101F" })
      : Promise.resolve()
  ]);
  return model;
}

function refreshBadge() {
  badgeRefresh = badgeRefresh
    .catch(() => undefined)
    .then(async () => {
      const snapshot = await readSnapshot();
      return paintBadge(snapshot.state, snapshot.settings, snapshot.badgeState);
    });
  return badgeRefresh;
}

async function performScan(trigger) {
  const snapshot = await readSnapshot();
  await setStatus({ phase: "scanning", startedAt: new Date().toISOString(), lastError: null, trigger });

  let rawProducts;
  let source = "direct";
  try {
    rawProducts = await scanWithFetch(snapshot.settings);
  } catch (directError) {
    source = "background tab";
    await setStatus({ phase: "scanning", source, directError: directError.message });
    rawProducts = await scanWithInactiveTab(snapshot.settings);
  }

  const at = new Date().toISOString();
  const result = CORE.applyScan(snapshot.state, rawProducts, { ...snapshot.settings, at });
  await storageSet({
    [KEYS.state]: result.state,
    [KEYS.status]: {
      phase: "idle",
      lastScanAt: at,
      lastError: null,
      source,
      productsFound: result.products.length,
      changesFound: result.events.length,
      trigger
    }
  });
  await refreshBadge();
  return { ok: true, events: result.events, source, productsFound: result.products.length };
}

async function scanCatalog(trigger) {
  if (!activeScan) {
    activeScan = performScan(trigger).catch(async (error) => {
      await setStatus({
        phase: "error",
        lastAttemptAt: new Date().toISOString(),
        lastError: error.message,
        trigger
      });
      throw error;
    }).finally(() => {
      activeScan = null;
    });
  }
  return activeScan;
}

async function scheduleAlarm(settings) {
  await chrome.alarms.clear(ALARM_NAME);
  chrome.alarms.create(ALARM_NAME, {
    delayInMinutes: settings.intervalMinutes,
    periodInMinutes: settings.intervalMinutes
  });
}

async function initialize() {
  const snapshot = await readSnapshot();
  await storageSet({
    [KEYS.settings]: snapshot.settings,
    [KEYS.state]: snapshot.state,
    [KEYS.badge]: snapshot.badgeState
  });
  await scheduleAlarm(snapshot.settings);
  await refreshBadge();
  scanCatalog("startup").catch(() => {});
}

chrome.runtime.onInstalled.addListener(() => initialize());
chrome.runtime.onStartup.addListener(() => initialize());
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) scanCatalog("scheduled").catch(() => {});
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.target === "offscreen") return false;

  (async () => {
    if (message.type === "GET_SNAPSHOT") {
      sendResponse({ ok: true, ...(await readSnapshot()) });
      return;
    }
    if (message.type === "SCAN_NOW") {
      sendResponse(await scanCatalog("manual"));
      return;
    }
    if (message.type === "SAVE_SETTINGS") {
      const settings = sanitizeSettings(message.settings);
      await storageSet({ [KEYS.settings]: settings });
      await scheduleAlarm(settings);
      await refreshBadge();
      sendResponse({ ok: true, settings });
      return;
    }
    if (message.type === "ACK_BADGE") {
      const snapshot = await readSnapshot();
      const badgeState = CORE.acknowledgeBadgeEvents(
        snapshot.state,
        snapshot.badgeState,
        message.throughEventId,
        new Date().toISOString()
      );
      await storageSet({ [KEYS.badge]: badgeState });
      const badge = await refreshBadge();
      sendResponse({ ok: true, badge });
      return;
    }
    if (message.type === "IMPORT_DATA") {
      const imported = message.data || {};
      if (!imported.state || typeof imported.state !== "object" || !imported.state.products) {
        throw new Error("This file does not contain a Messi Shirt Vault state.");
      }
      const settings = sanitizeSettings(imported.settings);
      const badgeState = CORE.badgeStateForExistingHistory(imported.state);
      await storageSet({
        [KEYS.settings]: settings,
        [KEYS.state]: imported.state,
        [KEYS.badge]: badgeState
      });
      await scheduleAlarm(settings);
      await refreshBadge();
      sendResponse({ ok: true });
      return;
    }
    sendResponse({ ok: false, error: "Unknown request." });
  })().catch((error) => sendResponse({ ok: false, error: error.message }));

  return true;
});
