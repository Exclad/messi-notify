# Messi Notify — NAS service

A small Python 3.12 service that checks the server-rendered UK Icons.com Lionel
Messi catalogue and sends Telegram messages for:

- a newly seen qualifying listing after the initial baseline; or
- a price reduction whose new price is at most the configured threshold.

A listing qualifies only when its title identifies **Messi**, says **signed** or
**autographed**, says **shirt** or **jersey**, is not explicitly unavailable, is
priced in GBP, and has a current price at or below the limit. The default limit
is inclusive at **£2,000**. Boots, balls, photos, trophies, unsigned shirts,
other players, and over-budget products are not alerted.

Before any alert, a bounded one-time check of that product's detail page must
also succeed. The service corroborates and stores its canonical URL, SKU,
authoritative price/currency, schema.org availability, and the `Signed by` and
`Product type` specifications when present. Known verified products reuse this
evidence, so ordinary polls remain a single catalogue request.

The monitor never buys anything. Its first successful scan creates a quiet
baseline, so deploying it will not send a burst of messages for existing stock.

## Quick start with Docker Compose

1. In Telegram, message `@BotFather`, create a bot, and copy its token.
2. Send any message to the new bot. Open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` once and copy the numeric
   `chat.id` from the response. For a private bot, do not share either value.
3. Copy `.env.example` to `.env` and fill in `TELEGRAM_BOT_TOKEN` and
   `TELEGRAM_CHAT_ID`.
4. From this directory run:

   ```sh
   docker compose build
   docker compose run --rm messi-notify test-telegram
   docker compose up -d
   docker compose logs -f messi-notify
   ```

The SQLite database persists in the Docker-managed `messi-notify-data` volume.
`restart: unless-stopped` makes the service return after NAS or
container-engine restarts.

For Synology Container Manager, create a project from `docker-compose.yml`. For
QNAP Container Station, import the same Compose file. Include the named volume
in your NAS backup policy and keep `.env` readable only by the administrator.
The image runs as unprivileged UID 1000 with a read-only root filesystem.

## Commands

All commands read the same environment variables:

```sh
# One scan. On a new database this only establishes the baseline.
docker compose run --rm messi-notify poll-once

# Scan and persist without attempting Telegram delivery.
docker compose run --rm messi-notify poll-once --no-notify

# Run continuously (the normal container command).
docker compose run --rm messi-notify run

# Verify the bot token/chat with a harmless message.
docker compose run --rm messi-notify test-telegram

# Export every change-only observation for price/history analysis.
docker compose run --rm messi-notify export-csv > history.csv
```

Without Docker, use Python 3.12:

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e .
DATABASE_PATH=./data/messi_notify.db messi-notify poll-once --no-notify
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` and set
environment variables with `$env:DATABASE_PATH = ".\data\messi_notify.db"`.

## Configuration

| Variable | Default | Purpose |
|---|---:|---|
| `PRICE_THRESHOLD_GBP` | `2000` | Inclusive current-price limit |
| `POLL_INTERVAL_SECONDS` | `90` | Base interval; minimum accepted value is 60 |
| `POLL_JITTER_SECONDS` | `15` | Random plus/minus jitter to avoid rigid traffic |
| `DATABASE_PATH` | `/data/messi_notify.db` | SQLite file |
| `ICONS_URLS` | Messi catalogue, price ascending | Comma-separated catalogue URLs |
| `MAX_PAGES` | `5` | Hard request cap per configured URL and poll |
| `STOP_AFTER_THRESHOLD_PAGE` | `true` | Stop after an ascending page crosses the limit |
| `MAX_DETAIL_REQUESTS_PER_POLL` | `20` | Hard cap for newly relevant product checks |
| `DETAIL_REQUEST_DELAY_SECONDS` | `1` | Polite delay between product detail requests |
| `REQUEST_TIMEOUT_SECONDS` | `20` | HTTP request timeout |
| `REQUEST_RETRIES` | `3` | Bounded retries for transient failures |
| `RETRY_BACKOFF_SECONDS` | `2` | Exponential retry base |
| `HTTP_USER_AGENT` | Personal-use identifier | Request identification |

Keep `STOP_AFTER_THRESHOLD_PAGE=true` only when catalogue URLs are sorted by
ascending price, as the default is. This avoids fetching irrelevant expensive
pages. Multiple failures add exponential backoff (capped at 15 minutes), while
successful polls include jitter.

The first baseline verifies every currently qualifying card before committing;
if the count exceeds the detail cap, increase the cap explicitly or wait until
the qualifying catalogue is smaller. A later new item whose detail page cannot
be verified is withheld rather than alerted, and retried on the next poll.

## History and notification guarantees

SQLite stores a current product row, immutable observations only when a listing
changes, and durable notification events. Current and crossed-out/old prices,
stock label, badges, image, URL, and timestamps are retained. Repeated identical
polls add no observation and no duplicate event. SKU, canonical URL, detail
availability, signer/type specifications, and the verification evidence used are
also retained. A Telegram event is marked sent only after the API acknowledges
it; failed events stay pending for retry.

That gives local idempotency. As with any network API, a timeout after Telegram
accepted a message can rarely cause a retry and duplicate message. The database
records public listing history from the moment it is started; it does not expose
Icons.com's private sales or prove that a vanished/out-of-stock item sold.

## Responsible operation

This is intended for one person's low-frequency use. Keep the interval at 60
seconds or more, retain jitter, do not add parallel requests, and stop using it
if Icons.com asks or its terms/robots policy disallow the access. The parser
fails closed when product cards disappear, preventing a block page or layout
change from being recorded as catalogue data. No credentials are embedded in
the image or source tree.

## Offline tests

The tests use checked-in HTML fixtures and make no live network requests:

```sh
python -m unittest discover -s tests -v
```
