"use strict";

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.target !== "offscreen" || message.type !== "PARSE_HTML") return false;
  try {
    const document = new DOMParser().parseFromString(message.html, "text/html");
    sendResponse({ ok: true, result: MessiDomParser.parseCatalogDocument(document, message.pageUrl) });
  } catch (error) {
    sendResponse({ ok: false, error: error.message });
  }
  return true;
});
