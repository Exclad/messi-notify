from __future__ import annotations

import csv
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3
from typing import Iterable, TextIO

from .models import Product


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True, slots=True)
class IngestResult:
    was_baseline: bool
    observations_added: int
    events_created: int


@dataclass(frozen=True, slots=True)
class PendingEvent:
    id: int
    event_type: str
    payload: dict[str, object]
    attempts: int


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self) -> None:
        with closing(self.connect()) as connection, connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS products (
                    source_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    image_url TEXT,
                    current_price_pence INTEGER NOT NULL,
                    old_price_pence INTEGER,
                    currency TEXT NOT NULL,
                    stock TEXT NOT NULL,
                    badges_json TEXT NOT NULL,
                    sku TEXT,
                    canonical_url TEXT,
                    signed_by TEXT,
                    product_type TEXT,
                    detail_availability TEXT,
                    detail_verified INTEGER NOT NULL DEFAULT 0,
                    verification_evidence_json TEXT NOT NULL DEFAULT '[]',
                    snapshot_hash TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL REFERENCES products(source_id),
                    observed_at TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    image_url TEXT,
                    current_price_pence INTEGER NOT NULL,
                    old_price_pence INTEGER,
                    currency TEXT NOT NULL,
                    stock TEXT NOT NULL,
                    badges_json TEXT NOT NULL,
                    sku TEXT,
                    canonical_url TEXT,
                    signed_by TEXT,
                    product_type TEXT,
                    detail_availability TEXT,
                    detail_verified INTEGER NOT NULL DEFAULT 0,
                    verification_evidence_json TEXT NOT NULL DEFAULT '[]',
                    snapshot_hash TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS observations_product_time
                    ON observations(source_id, observed_at);
                CREATE TRIGGER IF NOT EXISTS observations_immutable_update
                    BEFORE UPDATE ON observations
                    BEGIN
                        SELECT RAISE(ABORT, 'observations are immutable');
                    END;
                CREATE TRIGGER IF NOT EXISTS observations_immutable_delete
                    BEFORE DELETE ON observations
                    BEGIN
                        SELECT RAISE(ABORT, 'observations are immutable');
                    END;

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_key TEXT NOT NULL UNIQUE,
                    event_type TEXT NOT NULL,
                    source_id TEXT NOT NULL REFERENCES products(source_id),
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    notified_at TEXT
                );
                CREATE INDEX IF NOT EXISTS events_pending
                    ON events(notified_at, id);
                """
            )

    @staticmethod
    def _payload(
        product: Product, *, previous_price_pence: int | None = None
    ) -> dict[str, object]:
        payload = asdict(product)
        payload["badges"] = list(product.badges)
        payload["verification_evidence"] = list(product.verification_evidence)
        payload["previous_price_pence"] = previous_price_pence
        return payload

    def is_baseline_complete(self) -> bool:
        with closing(self.connect()) as connection, connection:
            row = connection.execute(
                "SELECT 1 FROM meta WHERE key = 'baseline_complete'"
            ).fetchone()
        return row is not None

    def enrich_known(self, products: Iterable[Product]) -> list[Product]:
        """Attach previously verified evidence without refetching detail pages."""
        product_list = list(products)
        if not product_list:
            return []
        ids = [product.source_id for product in product_list]
        placeholders = ",".join("?" for _ in ids)
        with closing(self.connect()) as connection, connection:
            rows = connection.execute(
                f"SELECT * FROM products WHERE source_id IN ({placeholders})", ids
            ).fetchall()
        known = {str(row["source_id"]): row for row in rows}
        enriched: list[Product] = []
        for product in product_list:
            row = known.get(product.source_id)
            if row is None or not bool(row["detail_verified"]):
                enriched.append(product)
                continue
            enriched.append(
                replace(
                    product,
                    sku=row["sku"],
                    canonical_url=row["canonical_url"],
                    signed_by=row["signed_by"],
                    product_type=row["product_type"],
                    detail_availability=row["detail_availability"],
                    detail_verified=True,
                    verification_evidence=tuple(
                        json.loads(row["verification_evidence_json"])
                    ),
                )
            )
        return enriched

    def ingest(
        self,
        products: Iterable[Product],
        threshold_pence: int,
        *,
        observed_at: str | None = None,
    ) -> IngestResult:
        now = observed_at or utc_now()
        observations_added = 0
        events_created = 0
        product_list = list(products)
        if not product_list:
            raise ValueError("Refusing to ingest an empty scan")

        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            baseline_row = connection.execute(
                "SELECT value FROM meta WHERE key = 'baseline_complete'"
            ).fetchone()
            is_baseline = baseline_row is None

            for product in product_list:
                previous = connection.execute(
                    "SELECT * FROM products WHERE source_id = ?", (product.source_id,)
                ).fetchone()
                first_seen = previous["first_seen_at"] if previous else now
                badges_json = json.dumps(list(product.badges), separators=(",", ":"))
                evidence_json = json.dumps(
                    list(product.verification_evidence), separators=(",", ":")
                )
                connection.execute(
                    """
                    INSERT INTO products (
                        source_id, title, url, image_url, current_price_pence,
                        old_price_pence, currency, stock, badges_json,
                        sku, canonical_url, signed_by, product_type,
                        detail_availability, detail_verified,
                        verification_evidence_json,
                        snapshot_hash, first_seen_at, last_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        title=excluded.title,
                        url=excluded.url,
                        image_url=excluded.image_url,
                        current_price_pence=excluded.current_price_pence,
                        old_price_pence=excluded.old_price_pence,
                        currency=excluded.currency,
                        stock=excluded.stock,
                        badges_json=excluded.badges_json,
                        sku=excluded.sku,
                        canonical_url=excluded.canonical_url,
                        signed_by=excluded.signed_by,
                        product_type=excluded.product_type,
                        detail_availability=excluded.detail_availability,
                        detail_verified=excluded.detail_verified,
                        verification_evidence_json=excluded.verification_evidence_json,
                        snapshot_hash=excluded.snapshot_hash,
                        last_seen_at=excluded.last_seen_at
                    """,
                    (
                        product.source_id,
                        product.title,
                        product.url,
                        product.image_url,
                        product.current_price_pence,
                        product.old_price_pence,
                        product.currency,
                        product.stock,
                        badges_json,
                        product.sku,
                        product.canonical_url,
                        product.signed_by,
                        product.product_type,
                        product.detail_availability,
                        int(product.detail_verified),
                        evidence_json,
                        product.snapshot_hash,
                        first_seen,
                        now,
                    ),
                )

                changed = previous is None or previous["snapshot_hash"] != product.snapshot_hash
                observation_id: int | None = None
                if changed:
                    cursor = connection.execute(
                        """
                        INSERT INTO observations (
                            source_id, observed_at, title, url, image_url,
                            current_price_pence, old_price_pence, currency,
                            stock, badges_json, sku, canonical_url, signed_by,
                            product_type, detail_availability, detail_verified,
                            verification_evidence_json, snapshot_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            product.source_id,
                            now,
                            product.title,
                            product.url,
                            product.image_url,
                            product.current_price_pence,
                            product.old_price_pence,
                            product.currency,
                            product.stock,
                            badges_json,
                            product.sku,
                            product.canonical_url,
                            product.signed_by,
                            product.product_type,
                            product.detail_availability,
                            int(product.detail_verified),
                            evidence_json,
                            product.snapshot_hash,
                        ),
                    )
                    observation_id = cursor.lastrowid
                    observations_added += 1

                if is_baseline or not product.qualifies(threshold_pence):
                    continue

                event_type: str | None = None
                event_key: str | None = None
                previous_price: int | None = None
                if previous is None:
                    event_type = "new_listing"
                    event_key = f"new_listing:{product.source_id}"
                else:
                    previous_price = int(previous["current_price_pence"])
                    if product.current_price_pence < previous_price:
                        event_type = "price_drop"
                        event_key = f"price_drop:{product.source_id}:{observation_id}"
                    elif not bool(previous["detail_verified"]):
                        event_type = "new_listing"
                        event_key = f"new_listing:{product.source_id}"

                if event_type and event_key:
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO events (
                            event_key, event_type, source_id, payload_json, created_at
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            event_key,
                            event_type,
                            product.source_id,
                            json.dumps(
                                self._payload(
                                    product, previous_price_pence=previous_price
                                ),
                                sort_keys=True,
                                separators=(",", ":"),
                            ),
                            now,
                        ),
                    )
                    if cursor.rowcount == 1:
                        events_created += 1

            if is_baseline:
                connection.execute(
                    "INSERT INTO meta(key, value) VALUES('baseline_complete', ?)", (now,)
                )
            connection.commit()

        return IngestResult(is_baseline, observations_added, events_created)

    def pending_events(self, limit: int = 50) -> list[PendingEvent]:
        with closing(self.connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT id, event_type, payload_json, attempts
                FROM events
                WHERE notified_at IS NULL
                ORDER BY id
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            PendingEvent(
                id=int(row["id"]),
                event_type=str(row["event_type"]),
                payload=json.loads(row["payload_json"]),
                attempts=int(row["attempts"]),
            )
            for row in rows
        ]

    def mark_notified(self, event_id: int) -> None:
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """
                UPDATE events
                SET notified_at = ?, attempts = attempts + 1, last_error = NULL
                WHERE id = ? AND notified_at IS NULL
                """,
                (utc_now(), event_id),
            )

    def mark_failed(self, event_id: int, error: str) -> None:
        with closing(self.connect()) as connection, connection:
            connection.execute(
                """
                UPDATE events
                SET attempts = attempts + 1, last_error = ?
                WHERE id = ? AND notified_at IS NULL
                """,
                (error[:1000], event_id),
            )

    def export_observations(self, output: TextIO) -> int:
        fields = [
            "observation_id",
            "source_id",
            "observed_at",
            "title",
            "url",
            "image_url",
            "current_price_gbp",
            "old_price_gbp",
            "currency",
            "stock",
            "badges",
            "sku",
            "canonical_url",
            "signed_by",
            "product_type",
            "detail_availability",
            "detail_verified",
            "verification_evidence",
        ]
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        count = 0
        with closing(self.connect()) as connection, connection:
            rows = connection.execute("SELECT * FROM observations ORDER BY id").fetchall()
            for row in rows:
                writer.writerow(
                    {
                        "observation_id": row["id"],
                        "source_id": row["source_id"],
                        "observed_at": row["observed_at"],
                        "title": row["title"],
                        "url": row["url"],
                        "image_url": row["image_url"] or "",
                        "current_price_gbp": f"{row['current_price_pence'] / 100:.2f}",
                        "old_price_gbp": (
                            ""
                            if row["old_price_pence"] is None
                            else f"{row['old_price_pence'] / 100:.2f}"
                        ),
                        "currency": row["currency"],
                        "stock": row["stock"],
                        "badges": " | ".join(json.loads(row["badges_json"])),
                        "sku": row["sku"] or "",
                        "canonical_url": row["canonical_url"] or "",
                        "signed_by": row["signed_by"] or "",
                        "product_type": row["product_type"] or "",
                        "detail_availability": row["detail_availability"] or "",
                        "detail_verified": bool(row["detail_verified"]),
                        "verification_evidence": " | ".join(
                            json.loads(row["verification_evidence_json"])
                        ),
                    }
                )
                count += 1
        return count
