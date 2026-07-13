(function attachUi(root) {
  "use strict";

  function message(payload) {
    return chrome.runtime.sendMessage(payload).then((response) => {
      if (!response || response.ok === false) throw new Error((response && response.error) || "The extension did not respond.");
      return response;
    });
  }

  function money(value, currency) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "Price unavailable";
    return new Intl.NumberFormat("en-GB", {
      style: "currency",
      currency: currency || "GBP",
      maximumFractionDigits: Number(value) % 1 ? 2 : 0
    }).format(Number(value));
  }

  function dateTime(value, compact) {
    if (!value) return "Not scanned yet";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "Unknown time";
    return new Intl.DateTimeFormat("en-GB", {
      day: "numeric",
      month: "short",
      ...(compact ? {} : { year: "numeric" }),
      hour: "2-digit",
      minute: "2-digit"
    }).format(date);
  }

  function relativeTime(value) {
    if (!value) return "Awaiting first scan";
    const delta = new Date(value).getTime() - Date.now();
    if (!Number.isFinite(delta)) return "Unknown";
    const abs = Math.abs(delta);
    const formatter = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
    if (abs < 60000) return "just now";
    if (abs < 3600000) return formatter.format(Math.round(delta / 60000), "minute");
    if (abs < 86400000) return formatter.format(Math.round(delta / 3600000), "hour");
    return formatter.format(Math.round(delta / 86400000), "day");
  }

  function eventMeta(type) {
    const values = {
      new_listing: ["New listing", "sky"],
      price_drop: ["Price drop", "garnet"],
      sale_started: ["Sale started", "garnet"],
      restock: ["Back in stock", "sky"],
      out_of_stock: ["Out of stock", "muted"]
    };
    return values[type] || [String(type || "Change").replace(/_/g, " "), "muted"];
  }

  function element(tag, className, textValue) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (textValue !== undefined && textValue !== null) node.textContent = textValue;
    return node;
  }

  function download(name, type, content) {
    const blob = new Blob([content], { type });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = name;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  root.MessiVaultUi = { dateTime, download, element, eventMeta, message, money, relativeTime };
})(typeof globalThis !== "undefined" ? globalThis : this);
