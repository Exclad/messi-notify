from __future__ import annotations

from html import escape
import random
import time
from typing import Protocol

import requests

from .database import PendingEvent


class TelegramError(RuntimeError):
    pass


class SessionLike(Protocol):
    def post(self, url: str, **kwargs: object) -> object: ...


def _money(pence: object) -> str:
    return f"£{int(pence) / 100:,.2f}"


def format_event(event: PendingEvent) -> str:
    product = event.payload
    title = escape(str(product["title"]))
    url = escape(str(product.get("canonical_url") or product["url"]), quote=True)
    current = _money(product["current_price_pence"])
    stock = str(product.get("stock", "unknown")).replace("_", " ").title()
    badge_values = product.get("badges") or []
    badges = ", ".join(escape(str(value)) for value in badge_values)

    if event.event_type == "price_drop":
        previous = _money(product["previous_price_pence"])
        heading = "🔻 <b>Messi shirt price drop</b>"
        price_line = f"<b>{escape(previous)} → {escape(current)}</b>"
    else:
        heading = "🆕 <b>New qualifying Messi shirt</b>"
        old = product.get("old_price_pence")
        price_line = f"<b>{escape(current)}</b>"
        if old and int(old) > int(product["current_price_pence"]):
            price_line += f" (was {escape(_money(old))})"

    lines = [
        heading,
        "",
        title,
        price_line,
        f"Stock: {escape(stock)}",
    ]
    signed_by = product.get("signed_by")
    product_type = product.get("product_type")
    if signed_by or product_type:
        detail = " · ".join(
            escape(str(value)) for value in (signed_by, product_type) if value
        )
        lines.append(f"Verified: {detail}")
    if badges:
        lines.append(f"Label: {badges}")
    lines.extend(["", f'<a href="{url}">View on Icons.com</a>'])
    return "\n".join(lines)


class TelegramClient:
    def __init__(
        self,
        token: str,
        chat_id: str,
        *,
        session: SessionLike | None = None,
        timeout_seconds: float = 20,
        retries: int = 3,
        backoff_seconds: float = 2,
    ) -> None:
        if not token or not chat_id:
            raise ValueError("Telegram bot token and chat ID are required")
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.chat_id = chat_id
        self.session = session or requests.Session()
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self.backoff_seconds = backoff_seconds

    def _request(self, method: str, payload: dict[str, object] | None = None) -> dict:
        last_error = "unknown error"
        for attempt in range(self.retries):
            response = None
            try:
                response = self.session.post(
                    f"{self.base_url}/{method}",
                    json=payload or {},
                    timeout=self.timeout_seconds,
                )
                # Protocol keeps tests lightweight; requests responses have both.
                response.raise_for_status()  # type: ignore[attr-defined]
                data = response.json()  # type: ignore[attr-defined]
                if not data.get("ok"):
                    raise TelegramError(str(data.get("description", "Telegram API rejected request")))
                return data
            except (requests.RequestException, TelegramError, OSError, ValueError) as exc:
                if isinstance(exc, TelegramError):
                    last_error = str(exc)
                else:
                    status_code = getattr(response, "status_code", None)
                    status = f" HTTP {status_code}" if status_code is not None else ""
                    # requests exceptions may contain the request URL, which
                    # embeds the bot token. Never retain or log that string.
                    last_error = f"{type(exc).__name__}{status}"
                if attempt + 1 < self.retries:
                    retry_after = None
                    try:
                        retry_after = response.json().get("parameters", {}).get("retry_after")
                    except (AttributeError, ValueError):
                        pass
                    delay = (
                        float(retry_after)
                        if retry_after is not None
                        else self.backoff_seconds * (2**attempt) + random.uniform(0, 0.5)
                    )
                    time.sleep(delay)
        raise TelegramError(f"Telegram request failed: {last_error}")

    def send_event(self, event: PendingEvent) -> None:
        self._request(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": format_event(event),
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            },
        )

    def send_test(self) -> None:
        self._request(
            "sendMessage",
            {
                "chat_id": self.chat_id,
                "text": "✅ <b>Messi Notify is connected.</b>\nTelegram alerts are ready.",
                "parse_mode": "HTML",
            },
        )
