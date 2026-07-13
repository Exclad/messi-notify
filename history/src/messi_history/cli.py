from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

from .archive import DEFAULT_USER_AGENT, ArchiveError, WaybackClient
from .export import export_result
from .reconstruct import HistoryReconstructor


DEFAULT_CATEGORY_URL = "https://www.icons.com/players/lionel-messi.html"
DATE_RE = re.compile(r"^\d{8}(?:\d{6})?$")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="messi-history",
        description="Reconstruct public Icons.com Messi listing observations from the Wayback Machine.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("dry-run", "Validate and print the bounded request plan without network access."),
        ("list-snapshots", "Query CDX only; do not fetch archived page bodies."),
        ("reconstruct", "Fetch bounded archive captures and export evidence-labelled history."),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        _add_common_arguments(subparser)
        if command == "list-snapshots":
            subparser.add_argument("--output", type=Path, help="Optional JSON output path; stdout by default.")
        if command == "reconstruct":
            subparser.add_argument("--output-dir", type=Path, default=Path("exports"))
    return parser


def _add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--category-url", action="append", default=[], help="Repeatable Icons.com Messi category URL.")
    parser.add_argument("--product-url", action="append", default=[], help="Repeatable explicit Icons.com product URL.")
    parser.add_argument("--url-file", type=Path, help="Text file containing one explicit product URL per line.")
    parser.add_argument("--from", dest="date_from", type=_date_value, help="Earliest capture: YYYYMMDD or YYYYMMDDhhmmss.")
    parser.add_argument("--to", dest="date_to", type=_date_value, help="Latest capture: YYYYMMDD or YYYYMMDDhhmmss.")
    parser.add_argument("--max-snapshots", type=_bounded_int(1, 100), default=20, help="Maximum captures per URL (1-100).")
    parser.add_argument("--max-products", type=_bounded_int(1, 500), default=100, help="Maximum product URLs to process (1-500).")
    parser.add_argument("--newest-first", action="store_true", help="Ask CDX for the most recent bounded captures.")
    parser.add_argument("--rate-delay", type=_bounded_float(0.25, 60.0), default=1.0, help="Minimum delay between requests in seconds (0.25-60).")
    parser.add_argument("--timeout", type=_bounded_float(1.0, 120.0), default=20.0)
    parser.add_argument("--retries", type=_bounded_int(0, 8), default=3)
    parser.add_argument("--backoff", type=_bounded_float(0.1, 60.0), default=0.75)
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="Identify this personal-use archival client; include contact details when possible.")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        category_urls, product_urls = _resolve_urls(args)
    except ValueError as exc:
        parser.error(str(exc))

    client = WaybackClient(
        user_agent=args.user_agent,
        timeout=args.timeout,
        retries=args.retries,
        backoff=args.backoff,
        rate_delay=args.rate_delay,
    )
    if args.command == "dry-run":
        plan = _request_plan(client, category_urls, product_urls, args)
        print(json.dumps(plan, indent=2))
        return 0
    if args.command == "list-snapshots":
        return _list_snapshots(client, category_urls, product_urls, args)

    reconstructor = HistoryReconstructor(client, warn=lambda message: print(f"warning: {message}", file=sys.stderr))
    result = reconstructor.run(
        category_urls=category_urls,
        product_urls=product_urls,
        date_from=args.date_from,
        date_to=args.date_to,
        max_snapshots=args.max_snapshots,
        max_products=args.max_products,
        newest_first=args.newest_first,
    )
    csv_path, json_path = export_result(result, args.output_dir)
    print(f"Wrote {len(result.events)} events from {len(result.observations)} observations.")
    print(csv_path.resolve())
    print(json_path.resolve())
    return 0


def _request_plan(client: WaybackClient, categories: list[str], products: list[str], args: argparse.Namespace) -> dict[str, object]:
    urls = categories + products
    return {
        "network_access": False,
        "category_urls": categories,
        "explicit_product_urls": products,
        "discovered_products": f"up to {args.max_products}; only known after category captures are parsed",
        "max_snapshots_per_url": args.max_snapshots,
        "date_from": args.date_from,
        "date_to": args.date_to,
        "rate_delay_seconds": args.rate_delay,
        "cdx_requests": [
            client.cdx_request_url(
                url,
                date_from=args.date_from,
                date_to=args.date_to,
                max_snapshots=args.max_snapshots,
                newest_first=args.newest_first,
            )
            for url in urls
        ],
    }


def _list_snapshots(client: WaybackClient, categories: list[str], products: list[str], args: argparse.Namespace) -> int:
    rows: list[dict[str, object]] = []
    for url in categories + products:
        try:
            snapshots = client.list_snapshots(
                url,
                date_from=args.date_from,
                date_to=args.date_to,
                max_snapshots=args.max_snapshots,
                newest_first=args.newest_first,
            )
        except ArchiveError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rows.extend(
            {
                "timestamp": snapshot.timestamp,
                "original_url": snapshot.original_url,
                "status_code": snapshot.status_code,
                "digest": snapshot.digest,
                "mime_type": snapshot.mime_type,
                "archive_url": snapshot.archive_url(client.replay_base),
            }
            for snapshot in snapshots
        )
    text = json.dumps(rows, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(f"{text}\n", encoding="utf-8")
        print(args.output.resolve())
    else:
        print(text)
    return 0


def _resolve_urls(args: argparse.Namespace) -> tuple[list[str], list[str]]:
    categories = args.category_url or [DEFAULT_CATEGORY_URL]
    products = list(args.product_url)
    if args.url_file:
        if not args.url_file.is_file():
            raise ValueError(f"URL file does not exist: {args.url_file}")
        for raw_line in args.url_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                products.append(line)
    categories = _validate_icons_urls(categories, "category")
    products = _validate_icons_urls(products, "product")
    return categories, products


def _validate_icons_urls(urls: list[str], kind: str) -> list[str]:
    validated: list[str] = []
    for url in urls:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in {"icons.com", "www.icons.com"}:
            raise ValueError(f"{kind} URL must be HTTPS on icons.com: {url}")
        validated.append(url)
    return list(dict.fromkeys(validated))


def _date_value(value: str) -> str:
    compact = value.replace("-", "").replace(":", "").replace("T", "").replace("Z", "")
    if not DATE_RE.fullmatch(compact):
        raise argparse.ArgumentTypeError("expected YYYYMMDD or YYYYMMDDhhmmss")
    return compact


def _bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("expected an integer") from exc
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"expected {minimum}-{maximum}")
        return number

    return parse


def _bounded_float(minimum: float, maximum: float):
    def parse(value: str) -> float:
        try:
            number = float(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("expected a number") from exc
        if not minimum <= number <= maximum:
            raise argparse.ArgumentTypeError(f"expected {minimum}-{maximum}")
        return number

    return parse


if __name__ == "__main__":
    raise SystemExit(main())
