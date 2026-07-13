from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from messi_history.archive import HttpResponse, WaybackClient  # noqa: E402


class QueueTransport:
    def __init__(self, responses: list[HttpResponse]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, object] | None, dict[str, str]]] = []

    def __call__(self, url, *, params, headers, timeout):
        self.calls.append((url, dict(params) if params else None, dict(headers)))
        return self.responses.pop(0)


class ArchiveClientTests(unittest.TestCase):
    def test_cdx_is_bounded_and_parsed_without_live_http(self) -> None:
        payload = [
            ["timestamp", "original", "statuscode", "digest", "mimetype"],
            ["20200101000000", "https://www.icons.com/item.html", "200", "ABC", "text/html"],
        ]
        transport = QueueTransport([HttpResponse(200, json.dumps(payload).encode(), "mock", {})])
        client = WaybackClient(transport=transport, rate_delay=0)
        snapshots = client.list_snapshots(
            "https://www.icons.com/item.html",
            date_from="20200101",
            date_to="20201231",
            max_snapshots=7,
        )
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].status_code, 200)
        params = transport.calls[0][1]
        self.assertEqual(params["limit"], "7")
        self.assertEqual(params["from"], "20200101")
        self.assertEqual(params["to"], "20201231")
        self.assertIn("personal-use", transport.calls[0][2]["User-Agent"])

    def test_retry_uses_backoff_for_retryable_status(self) -> None:
        payload = [["timestamp", "original", "statuscode", "digest", "mimetype"]]
        transport = QueueTransport(
            [
                HttpResponse(503, b"busy", "mock", {}),
                HttpResponse(200, json.dumps(payload).encode(), "mock", {}),
            ]
        )
        sleeps: list[float] = []
        client = WaybackClient(transport=transport, rate_delay=0, retries=1, backoff=0.5, sleeper=sleeps.append)
        self.assertEqual(client.list_snapshots("https://www.icons.com/item.html", max_snapshots=1), [])
        self.assertEqual(sleeps, [0.5])
        self.assertEqual(len(transport.calls), 2)


if __name__ == "__main__":
    unittest.main()
