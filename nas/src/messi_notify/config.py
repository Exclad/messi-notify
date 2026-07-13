from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


DEFAULT_URL = (
    "https://www.icons.com/players/lionel-messi.html"
    "?icons_product_type=Signed+shirts&product_list_order=price_asc"
)


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.getenv(name)
    try:
        value = default if raw in (None, "") else int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _float(name: str, default: float, minimum: float = 0) -> float:
    raw = os.getenv(name)
    try:
        value = default if raw in (None, "") else float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    if raw.lower() in {"1", "true", "yes", "on"}:
        return True
    if raw.lower() in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


@dataclass(frozen=True, slots=True)
class Config:
    urls: tuple[str, ...]
    threshold_pence: int
    poll_interval_seconds: int
    poll_jitter_seconds: int
    request_timeout_seconds: float
    request_retries: int
    retry_backoff_seconds: float
    max_pages: int
    stop_after_threshold_page: bool
    max_detail_requests_per_poll: int
    detail_request_delay_seconds: float
    database_path: Path
    telegram_bot_token: str | None
    telegram_chat_id: str | None
    user_agent: str

    @classmethod
    def from_env(cls) -> "Config":
        raw_urls = os.getenv("ICONS_URLS", DEFAULT_URL)
        urls = tuple(url.strip() for url in raw_urls.split(",") if url.strip())
        if not urls:
            raise ValueError("ICONS_URLS must contain at least one URL")
        threshold_gbp = _float("PRICE_THRESHOLD_GBP", 2000.0, 0)
        return cls(
            urls=urls,
            threshold_pence=round(threshold_gbp * 100),
            poll_interval_seconds=_int("POLL_INTERVAL_SECONDS", 90, 60),
            poll_jitter_seconds=_int("POLL_JITTER_SECONDS", 15, 0),
            request_timeout_seconds=_float("REQUEST_TIMEOUT_SECONDS", 20.0, 1),
            request_retries=_int("REQUEST_RETRIES", 3, 1),
            retry_backoff_seconds=_float("RETRY_BACKOFF_SECONDS", 2.0, 0),
            max_pages=_int("MAX_PAGES", 5, 1),
            stop_after_threshold_page=_bool("STOP_AFTER_THRESHOLD_PAGE", True),
            max_detail_requests_per_poll=_int(
                "MAX_DETAIL_REQUESTS_PER_POLL", 20, 1
            ),
            detail_request_delay_seconds=_float(
                "DETAIL_REQUEST_DELAY_SECONDS", 1.0, 0
            ),
            database_path=Path(os.getenv("DATABASE_PATH", "/data/messi_notify.db")),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN") or None,
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID") or None,
            user_agent=os.getenv(
                "HTTP_USER_AGENT",
                "MessiNotify/0.1 (personal-use; low-frequency monitor)",
            ),
        )

    @property
    def threshold_gbp(self) -> str:
        return f"{self.threshold_pence / 100:.2f}"
