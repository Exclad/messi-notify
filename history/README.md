# Public listing history reconstructor

This command-line tool reconstructs a **publicly observable** history of Lionel Messi products listed on Icons.com. It asks the Internet Archive's Wayback CDX API for a bounded number of captures, discovers Messi product links from archived category pages, parses archived product pages, and writes CSV and JSON evidence files.

It does not access Icons.com's private orders, and it cannot prove that a transaction occurred or recover a buyer's checkout price.

## Evidence labels

The output deliberately uses only these labels:

- `advertised_price`: a GBP amount directly observed on an archived public listing. It is not a confirmed sale price.
- `probable_sale`: an observed public transition from in-stock to out-of-stock. Withdrawal, reservation, inventory correction, cancellation, or another cause remains possible.
- `restock`: an observed public transition from out-of-stock to in-stock.
- `unknown_removal`: a 404/410 or an archived page explicitly saying it was removed/not found. This is never treated as a sale.

Each archived page with a visible GBP price gets an `advertised_price` record. If that same capture also establishes a stock transition, a separate inferred event is emitted so direct evidence and inference are never conflated.

## Install

Python 3.10 or newer is sufficient; there are no third-party runtime dependencies.

```powershell
cd history
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .
```

`requirements.txt` is intentionally empty apart from a comment because the runtime uses only the standard library.

## Safe preview (no network)

```powershell
messi-history dry-run --from 2018-01-01 --to 2026-07-13 --max-snapshots 20
```

`dry-run` validates the inputs and prints the exact bounded CDX request plan. It performs zero network requests. The default category is:

`https://www.icons.com/players/lionel-messi.html`

Override it with repeatable `--category-url` options. Add known listing URLs with repeatable `--product-url` options or `--url-file products.txt`.

## List available captures only

```powershell
messi-history list-snapshots `
  --from 2018-01-01 `
  --to 2026-07-13 `
  --max-snapshots 20 `
  --output exports/snapshots.json
```

This mode contacts only the CDX index. It does not fetch archived HTML or infer events. It lists category and explicitly supplied product URLs; product discovery requires `reconstruct` because discovery reads category HTML.

## Reconstruct and export

```powershell
messi-history reconstruct `
  --from 2018-01-01 `
  --to 2026-07-13 `
  --max-snapshots 20 `
  --max-products 100 `
  --rate-delay 1.5 `
  --user-agent "messi-history/0.1 (personal research; contact: you@example.com)" `
  --output-dir exports
```

Outputs:

- `exports/history.csv`: one row per evidence-labelled event, suitable for a spreadsheet. Its amount column is deliberately named `advertised_price_gbp`, never "sale price."
- `exports/history.json`: observations, events, source/archive URLs, warnings, and label definitions.

Useful controls:

- `--max-snapshots`: hard server-side and local bound per URL, 1-100.
- `--max-products`: hard bound on explicit plus discovered products, 1-500.
- `--rate-delay`: minimum delay between requests, 0.25-60 seconds.
- `--retries` and `--backoff`: exponential retry for HTTP 429 and temporary 5xx responses.
- `--newest-first`: request the newest bounded captures instead of the oldest.
- `--from` / `--to`: `YYYYMMDD`, `YYYY-MM-DD`, or full Wayback timestamps.

The replay URL uses Wayback's `id_` form to request the archived response with minimal toolbar rewriting. The client uses a descriptive user agent, retries temporary failures, and defaults to one request per second. For actual use, set `--user-agent` to include a contact address and keep the bounds conservative. Review the Internet Archive and retailer terms that apply at the time you run it.

## Limitations

- Wayback coverage is incomplete and irregular. No capture means only "not observed," not "not listed."
- CDX digest collapsing can omit repeated unchanged pages by design.
- An advertised price can differ from the final checkout price because of discounts, tax, shipping, currency conversion, cancellation, or refund.
- `probable_sale` is an inference from stock text, never proof of payment.
- A removed listing is `unknown_removal`; disappearance from a category page alone is not used as sale evidence.
- Old markup may not expose a parseable title, SKU, GBP price, or stock state. Such captures remain in JSON observations when possible but may emit no event.
- Category pages may have pagination or incomplete archived assets, so product discovery will not be exhaustive. Supply known product URLs explicitly to improve coverage.
- The parser stores text facts and source URLs only. It does not download, export, or republish product images.

Use this for personal research. Do not republish retailer imagery or present inferred events as confirmed transactions.

## Tests (no live calls)

All HTTP behavior is mocked and all HTML is local fixture data:

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```
