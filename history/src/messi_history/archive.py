from __future__ import annotations

import json
import time
from dataclasses import dataclass
from email.message import Message
from typing import Any, Callable, Mapping, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .models import Snapshot


DEFAULT_CDX_ENDPOINT = "https://web.archive.org/cdx/search/cdx"
DEFAULT_REPLAY_BASE = "https://web.archive.org/web"
DEFAULT_USER_AGENT = "messi-public-history/0.1 (personal-use archival research; low request rate)"
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    url: str
    headers: Mapping[str, str]


class Transport(Protocol):
    def __call__(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse: ...


def urllib_transport(
    url: str,
    *,
    params: Mapping[str, Any] | None,
    headers: Mapping[str, str],
    timeout: float,
) -> HttpResponse:
    request_url = f"{url}?{urlencode(params)}" if params else url
    request = Request(request_url, headers=dict(headers))
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - caller controls archive URL
            response_headers: Message = response.headers
            return HttpResponse(
                status=response.status,
                body=response.read(),
                url=response.geturl(),
                headers=dict(response_headers.items()),
            )
    except HTTPError as exc:
        return HttpResponse(
            status=exc.code,
            body=exc.read(),
            url=exc.geturl(),
            headers=dict(exc.headers.items()) if exc.headers else {},
        )


class ArchiveError(RuntimeError):
    pass


class WaybackClient:
    def __init__(
        self,
        *,
        cdx_endpoint: str = DEFAULT_CDX_ENDPOINT,
        replay_base: str = DEFAULT_REPLAY_BASE,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20.0,
        retries: int = 3,
        backoff: float = 0.75,
        rate_delay: float = 1.0,
        transport: Transport = urllib_transport,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cdx_endpoint = cdx_endpoint
        self.replay_base = replay_base
        self.user_agent = user_agent
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.rate_delay = rate_delay
        self.transport = transport
        self.sleeper = sleeper
        self.clock = clock
        self._last_request_at: float | None = None

    def cdx_params(
        self,
        url: str,
        *,
        date_from: str | None,
        date_to: str | None,
        max_snapshots: int,
        newest_first: bool = False,
    ) -> dict[str, str]:
        params = {
            "url": url,
            "output": "json",
            "fl": "timestamp,original,statuscode,digest,mimetype",
            "filter": "mimetype:text/html",
            "collapse": "digest",
            "limit": str(-max_snapshots if newest_first else max_snapshots),
        }
        if date_from:
            params["from"] = date_from
        if date_to:
            params["to"] = date_to
        return params

    def cdx_request_url(self, url: str, **kwargs: Any) -> str:
        return f"{self.cdx_endpoint}?{urlencode(self.cdx_params(url, **kwargs))}"

    def list_snapshots(
        self,
        url: str,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        max_snapshots: int = 20,
        newest_first: bool = False,
    ) -> list[Snapshot]:
        params = self.cdx_params(
            url,
            date_from=date_from,
            date_to=date_to,
            max_snapshots=max_snapshots,
            newest_first=newest_first,
        )
        response = self._request(self.cdx_endpoint, params=params)
        if response.status != 200:
            raise ArchiveError(f"CDX returned HTTP {response.status} for {url}")
        try:
            payload = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ArchiveError(f"CDX returned invalid JSON for {url}") from exc
        if not payload:
            return []
        header = payload[0]
        if not isinstance(header, list):
            raise ArchiveError("Unexpected CDX response shape")
        columns = {name: index for index, name in enumerate(header)}
        required = {"timestamp", "original"}
        if not required.issubset(columns):
            raise ArchiveError("CDX response omitted timestamp or original")
        snapshots: list[Snapshot] = []
        for row in payload[1 : max_snapshots + 1]:
            if not isinstance(row, list):
                continue
            status_text = self._cell(row, columns.get("statuscode"))
            snapshots.append(
                Snapshot(
                    timestamp=self._cell(row, columns["timestamp"]) or "",
                    original_url=self._cell(row, columns["original"]) or url,
                    status_code=int(status_text) if status_text and status_text.isdigit() else None,
                    digest=self._cell(row, columns.get("digest")),
                    mime_type=self._cell(row, columns.get("mimetype")),
                )
            )
        snapshots.sort(key=lambda item: item.timestamp)
        return snapshots

    def fetch_snapshot(self, snapshot: Snapshot) -> HttpResponse:
        return self._request(snapshot.archive_url(self.replay_base), params=None)

    def _request(self, url: str, *, params: Mapping[str, Any] | None) -> HttpResponse:
        last_error: Exception | None = None
        attempts = self.retries + 1
        for attempt in range(attempts):
            self._respect_rate_limit()
            try:
                response = self.transport(
                    url,
                    params=params,
                    headers={"User-Agent": self.user_agent, "Accept": "text/html,application/json"},
                    timeout=self.timeout,
                )
                self._last_request_at = self.clock()
            except (OSError, URLError) as exc:
                last_error = exc
                if attempt == attempts - 1:
                    break
                self.sleeper(self.backoff * (2**attempt))
                continue
            if response.status not in RETRYABLE_STATUSES or attempt == attempts - 1:
                return response
            retry_after = response.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else self.backoff * (2**attempt)
            self.sleeper(delay)
        raise ArchiveError(f"Archive request failed for {url}: {last_error}")

    def _respect_rate_limit(self) -> None:
        if self._last_request_at is None or self.rate_delay <= 0:
            return
        remaining = self.rate_delay - (self.clock() - self._last_request_at)
        if remaining > 0:
            self.sleeper(remaining)

    @staticmethod
    def _cell(row: list[Any], index: int | None) -> str | None:
        if index is None or index >= len(row) or row[index] in (None, "-"):
            return None
        return str(row[index])
