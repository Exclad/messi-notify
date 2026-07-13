from __future__ import annotations

import argparse
import logging
from pathlib import Path
import signal
import sys
import threading

from .config import Config
from .database import Database
from .service import Monitor
from .telegram import TelegramClient


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="messi-notify",
        description="Monitor Icons.com for qualifying Messi signed shirts.",
    )
    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    once = commands.add_parser("poll-once", help="Scan once, persist changes, then exit")
    once.add_argument(
        "--no-notify", action="store_true", help="Do not deliver pending Telegram events"
    )
    commands.add_parser("run", help="Run continuously until stopped")
    commands.add_parser("test-telegram", help="Send a test message to the configured chat")
    export = commands.add_parser("export-csv", help="Export immutable observation history")
    export.add_argument(
        "--output", "-o", default="-", help="CSV path, or - for standard output"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = Config.from_env()
        if args.command == "poll-once":
            Monitor(config).poll_once(notify=not args.no_notify)
            return 0
        if args.command == "run":
            stop = threading.Event()

            def request_stop(_signum: int, _frame: object) -> None:
                logging.getLogger(__name__).info("Shutdown requested")
                stop.set()

            signal.signal(signal.SIGTERM, request_stop)
            signal.signal(signal.SIGINT, request_stop)
            Monitor(config).run(stop)
            return 0
        if args.command == "test-telegram":
            if not config.telegram_bot_token or not config.telegram_chat_id:
                raise ValueError(
                    "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured"
                )
            TelegramClient(
                config.telegram_bot_token,
                config.telegram_chat_id,
                timeout_seconds=config.request_timeout_seconds,
                retries=config.request_retries,
                backoff_seconds=config.retry_backoff_seconds,
            ).send_test()
            print("Telegram test message sent.")
            return 0
        if args.command == "export-csv":
            database = Database(config.database_path)
            database.initialize()
            if args.output == "-":
                database.export_observations(sys.stdout)
            else:
                path = Path(args.output)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", encoding="utf-8", newline="") as output:
                    count = database.export_observations(output)
                print(f"Exported {count} observations to {path}")
            return 0
    except (OSError, ValueError, RuntimeError) as exc:
        logging.getLogger(__name__).error("%s", exc)
        return 1
    return 2
