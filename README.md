# Messi Notify

A personal-use toolkit for finding and researching official Lionel Messi-signed shirts on Icons.com: a visual Chrome price vault, an always-on NAS/Telegram monitor, and a conservative public-history reconstructor.

Messi Notify monitors public listings only. It never purchases an item, accesses private orders, or treats an advertised price or stock change as proof that a sale completed.

![Messi Shirt Vault dashboard](docs/images/vault-dashboard.png)

![Messi Shirt Vault extension popup](docs/images/extension-popup.png)

## Choose the right component

| Component | Best for | Runtime | Local data |
|---|---|---|---|
| [Chrome extension](extension/README.md) | A polished price, sale, and stock ledger with a compact attention badge | Chrome 109+; only while the profile is available | `chrome.storage.local`, exportable as JSON/CSV |
| [NAS monitor](nas/README.md) | Continuous qualifying new-listing and price-drop alerts through Telegram | Docker Compose on a NAS, or Python 3.12 | SQLite observations and durable notification events |
| [History reconstructor](history/README.md) | Researching whatever public listing evidence survives in the Wayback Machine | Python 3.10+ | Evidence-labelled CSV/JSON exports |

The components are deliberately separate. They do not share credentials, a database, or synchronization state, so each can be used independently.

## Architecture

```mermaid
flowchart LR
    icons["Icons.com public catalogue"]
    wayback["Wayback CDX and archived pages"]

    icons --> extension["Chrome extension"]
    extension --> chromeStore["Local Chrome storage"]
    chromeStore --> vault["Popup, badge, and vault dashboard"]

    icons --> monitor["NAS monitor and detail verification"]
    monitor --> sqlite["SQLite observations and event outbox"]
    sqlite --> telegram["Telegram alerts"]

    wayback --> history["History CLI"]
    history --> exports["CSV and JSON evidence"]
```

## Quick start

### Chrome price vault

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode** and choose **Load unpacked**.
3. Select the repository's `extension` folder and pin **Messi Shirt Vault**.

The first scan quietly establishes a baseline. The extension then records new listings, price and sale changes, restocks, and explicit out-of-stock states while Chrome is available. See the [extension guide](extension/README.md) for badge behavior, settings, import/export, and scanning details.

### NAS and Telegram monitor

1. Create a private Telegram bot with `@BotFather`, send it a message, and obtain the destination chat ID.
2. Copy `nas/.env.example` to `nas/.env` and add the token and chat ID locally.
3. From `nas/`, build, verify the Telegram connection, and start the service:

```sh
docker compose build
docker compose run --rm messi-notify test-telegram
docker compose up -d
docker compose logs -f messi-notify
```

The named Docker volume contains the SQLite history and should be included in NAS backups. See the [NAS guide](nas/README.md) for Synology/QNAP notes, configuration, commands, and non-Docker installation.

### Public-history reconstruction

Install the standalone CLI from `history/`, preview its bounded request plan without network access, and then run a reconstruction:

```sh
cd history
python -m venv .venv
python -m pip install -e .
messi-history dry-run --from 2018-01-01 --max-snapshots 20
messi-history reconstruct --from 2018-01-01 --max-snapshots 20 --output-dir exports
```

Use a conservative rate delay and an identifying user agent when making real archive requests. The [history guide](history/README.md) documents all bounds, output fields, and archive limitations.

## What triggers an alert?

The NAS service sends a Telegram alert only when all of these conditions hold:

1. the current advertised price is at or below the configured limit—GBP 2,000 by default;
2. the listing identifies Lionel Messi and says signed or autographed;
3. the product is a shirt or jersey and is not explicitly unavailable;
4. its detail page corroborates the signer, product type, price/currency, and availability; and
5. it is either a newly discovered qualifying listing after baseline or a qualifying price reduction.

The first successful scan is intentionally quiet, so deploying the monitor does not create a burst of alerts for existing inventory. Repeated identical scans create neither duplicate observations nor duplicate local events.

The extension has a broader local-ledger role. It records catalogue movements for inspection in the vault and highlights unseen, qualifying new listings and price drops in its badge; opening the popup acknowledges the rendered snapshot without deleting its history.

## Reading historical evidence

The history reconstructor keeps direct observations separate from inferences:

| Label | Meaning |
|---|---|
| `advertised_price` | A GBP amount directly visible on an archived public listing; not a transaction price |
| `probable_sale` | An observed in-stock to out-of-stock transition; withdrawal or inventory changes remain possible |
| `restock` | An observed out-of-stock to in-stock transition |
| `unknown_removal` | An archived 404/410 or page explicitly marked removed/not found; never treated as a sale |

Absence from a category page alone is not used as sale or removal evidence. No tool can reveal a private discount, checkout total, shipping, tax, cancellation, refund, or buyer identity.

## Security and privacy

- Keep `nas/.env` private. Never commit or share the Telegram bot token or chat ID, and redact credentials, usernames, NAS addresses, and chat details from logs and screenshots.
- The Docker service runs as an unprivileged user with a read-only root filesystem and `no-new-privileges`. Credentials are supplied at runtime rather than embedded in the image or source tree.
- The extension contains no Telegram credentials. Its listing history stays in the current Chrome profile unless you export it; removing the extension can remove that local data.
- Back up the NAS volume and extension JSON only where appropriate. These files contain listing URLs, prices, timestamps, and product metadata even though they contain no private Icons.com order history.
- The extension and NAS monitor contact Icons.com; the NAS service also contacts Telegram; the history CLI contacts the Internet Archive. There is no purchasing workflow or analytics service in this project.
- Keep request rates conservative, retain jitter and hard request bounds, and review the retailer and archive terms and robots policies that apply when you run the tools.
- Do not republish retailer product images or present inferred events as confirmed transactions.

## Tests

The test suites use checked-in fixtures and mocks; they do not require live Icons.com, Telegram, or Wayback requests.

Chrome extension:

```sh
cd extension
npm test
```

NAS monitor, after installing `nas/` and its dependencies:

```sh
cd nas
python -m pip install -e .
python -m unittest discover -s tests -v
```

History reconstructor:

```powershell
cd history
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

On POSIX shells, use `PYTHONPATH=src python -m unittest discover -s tests -v` for the history suite.

## Limitations

- Monitoring is poll-based, not instantaneous. The NAS default is 90 seconds plus jitter; the extension default is 15 minutes and depends on Chrome being available; retailer, network, and Telegram delays can add latency.
- Live history begins with each component's quiet first baseline. It cannot reconstruct earlier live observations retroactively.
- Retailer markup, pagination, blocking, or catalogue reorganization can cause missed or delayed observations. Parsers fail closed where possible rather than recording a block page as inventory.
- A vanished or out-of-stock listing is not proof of payment. All recorded amounts are public advertised prices, not checkout or confirmed sale prices.
- Wayback coverage is incomplete and irregular, and digest collapsing intentionally omits repeated unchanged captures.
- A timeout after Telegram accepted a message can rarely cause a retry and duplicate notification, even though local event creation is idempotent.
- Extension storage is profile-local, NAS data is SQLite-local, and archive exports are file-local; there is no cross-component synchronization.
- The project does not reserve, bid on, or buy merchandise.

## Repository layout

```text
extension/  Chrome Manifest V3 tracker, popup, and vault dashboard
nas/        Python monitor, SQLite event store, Telegram client, and Docker setup
history/    Wayback reconstruction CLI and evidence exporters
```

For complete configuration and operational details, continue with the [extension](extension/README.md), [NAS](nas/README.md), or [history](history/README.md) guide.
