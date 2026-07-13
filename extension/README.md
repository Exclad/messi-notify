# Messi Shirt Vault — Chrome extension

A local, visual price ledger for official Lionel Messi signed shirts on Icons.com. It scans the public signed-shirt catalogue while Chrome is running, records only price or stock changes, and keeps the data in `chrome.storage.local` on this Chrome profile.

This extension is intentionally separate from the NAS/Telegram monitor. It contains no Telegram settings or credentials and cannot provide 24/7 monitoring when Chrome is closed.

## Install in Chrome

1. Open `chrome://extensions`.
2. Turn on **Developer mode** in the top-right corner.
3. Choose **Load unpacked**.
4. Select this `extension` folder.
5. Pin **Messi Shirt Vault** from Chrome's Extensions menu.

Chrome runs an initial scan after installation. That first scan is a quiet baseline: existing inventory is recorded but is **not** labelled as a batch of new listings. Later scans detect:

- new signed-shirt listings;
- price drops and newly visible sale prices;
- restocks;
- items explicitly marked out of stock.

The toolbar badge is the number of in-stock Messi-signed shirts at or below the configured budget. When an unseen qualifying new listing or price drop arrives, the badge adds a compact attention count (`16•2`) and changes from sky blue to garnet. Hovering the action shows the exact available, new-listing, and price-drop totals even when the compact badge is capped. Opening the popup acknowledges only the catalogue snapshot it rendered and returns the badge to the available total; the event and price history remain intact. Existing or imported history starts as read, so an upgrade never creates a retroactive alert backlog.

## Settings and data

The default catalogue is:

`https://www.icons.com/players/lionel-messi.html?icons_product_type=Signed+shirts&product_list_order=price_asc`

The default budget is **£2,000 inclusive**, with a fifteen-minute scan interval. Both are configurable in **Vault settings**. Chrome alarms have a practical one-minute minimum.

Use **Export JSON** for a complete restorable backup. **Export CSV** creates a spreadsheet-friendly change history. Import accepts only a JSON backup created by this extension.

Removing the extension normally removes its local storage. Export JSON first if the history matters.

## How scanning works

The service worker fetches the server-rendered catalogue and sends the HTML to a small offscreen document for DOM parsing. It reads the live Icons.com selectors under `#categoryGrid`, including `.catalog-item`, `data-product-id`, `finalPrice`, product labels, and explicit unavailable labels. The default scan reads one price-ascending catalogue page; that page currently contains every shirt at or below the budget plus a small over-budget buffer, which is enough to recognize a reduction into budget while keeping retailer traffic low.

If direct HTML retrieval is blocked or contains no catalogue cards, the extension briefly opens an **inactive** Icons.com tab, reads the rendered catalogue with `chrome.scripting`, follows pagination, and closes the tab. It never changes the active tab on purpose.

Only titles that contain Messi, a signed/autographed term, and shirt/jersey are stored. Items above the budget remain in the private ledger so a later reduction into budget is recognized as a real price drop.

## Known limits

- A public listing disappearing entirely is not automatically called “sold”; only an explicit out-of-stock state is treated as such. Removal could mean a catalogue reorganization.
- The tracker sees advertised public prices, not private orders, checkout discounts, or Icons.com's internal sales history.
- Sites can change their markup. The parser has selector fallbacks, and the dashboard displays a clear scan error if no valid product cards are found.
- Scheduled scans run only while the Chrome profile and extension are available. Use the separate NAS monitor for always-on Telegram alerts.

## Tests

The logic tests use Node's built-in test runner and install no packages:

```powershell
cd extension
npm test
```

The suite covers the Messi signed-shirt classifier, inclusive £2,000 threshold, quiet baseline, change-only history, new listings, price drops, stock transitions, compact badge capping, migration, and race-safe popup acknowledgement.
