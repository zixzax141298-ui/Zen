"""Durable single-host SQLite payment-intent repository.

Payment intent state is separate from the prepaid ledger. A successful ledger
credit is always posted with a stable idempotency key before mark_paid(); if
the process crashes between those operations, webhook retry/reconciliation
repeats the credit safely and then records the paid state.
"""

from __future__ import annotations

import os
import re
import sqlite3
import stat
import time
from decimal import Decimal
from pathlib import Path
from typing import Callable

from zen_platform.payment import PaymentIntent, PaymentVerificationError

_ORDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,49}")
_TENANT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


class PaymentIntentConflict(Exception):
    """An order or provider transaction conflicts with persisted payment data."""


class SQLitePaymentIntentRepository:
    """Durable payment intents for a single-host SQLite deployment.

    This database is not a distributed transaction coordinator. It may be
    colocated with the billing database, but ledger credit and payment-state
    update remain separate commits and are reconciled through idempotency.
    """

    def __init__(
        self,
        database_path: str | os.PathLike[str],
        clock: Callable[[], float] = time.time,
        *,
        busy_timeout_ms: int = 5_000,
    ) -> None:
        if not callable(clock):
            raise TypeError("clock must be callable")
        if type(busy_timeout_ms) is not int or not 1 <= busy_timeout_ms <= 60_000:
            raise ValueError("busy_timeout_ms must be an integer from 1 to 60000")
        raw = os.fspath(database_path)
        if (
            type(raw) is not str
            or not raw
            or raw == ":memory:"
            or raw.startswith("file:")
        ):
            raise ValueError("database_path must be a durable filesystem path")
        requested = Path(raw).expanduser()
        parent = requested.parent.resolve(strict=True)
        if not parent.is_dir():
            raise ValueError("database parent must be a directory")
        parent_stat = parent.stat()
        if hasattr(os, "geteuid") and parent_stat.st_uid != os.geteuid():
            raise ValueError("database parent must be owned by the service user")
        if stat.S_IMODE(parent_stat.st_mode) & 0o077:
            raise ValueError("database parent must not be group/world accessible")
        self._path = parent / requested.name
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(self._path, flags, 0o600)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("database must be a regular non-symlink file")
            if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
                raise ValueError("database must be owned by the service user")
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        self._clock = clock
        self._busy_timeout_ms = busy_timeout_ms
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self._path,
            timeout=self._busy_timeout_ms / 1000,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute(f"PRAGMA busy_timeout={self._busy_timeout_ms}")
        return connection

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise RuntimeError("SQLite WAL mode is required")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version not in (0, 1):
                raise RuntimeError("unsupported payment database schema version")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS payment_intents (
                    order_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    amount_idr TEXT NOT NULL,
                    currency TEXT NOT NULL CHECK(currency = 'IDR'),
                    state TEXT NOT NULL CHECK(state IN ('pending', 'paid')),
                    provider_transaction_id TEXT UNIQUE,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS payment_intents_state_created "
                "ON payment_intents(state, created_at)"
            )
            connection.execute("PRAGMA user_version=1")
        finally:
            connection.close()

    def create(self, intent: PaymentIntent) -> PaymentIntent:
        if not isinstance(intent, PaymentIntent):
            raise TypeError("intent must be a PaymentIntent")
        now = float(self._clock())
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM payment_intents WHERE order_id=?",
                (intent.order_id,),
            ).fetchone()
            if row is not None:
                existing = self._to_intent(row)
                if existing != intent:
                    raise PaymentIntentConflict(
                        "order ID already belongs to another intent"
                    )
                connection.commit()
                return existing
            connection.execute(
                """
                INSERT INTO payment_intents
                (order_id, tenant_id, amount_idr, currency, state,
                 provider_transaction_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', NULL, ?, ?)
                """,
                (
                    intent.order_id,
                    intent.tenant_id,
                    str(int(intent.amount)),
                    intent.currency,
                    now,
                    now,
                ),
            )
            connection.commit()
            return intent
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_by_order_id(self, order_id: str) -> PaymentIntent:
        if type(order_id) is not str or not _ORDER_ID.fullmatch(order_id):
            raise PaymentVerificationError("Payment order ID is invalid")
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM payment_intents WHERE order_id=?", (order_id,)
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise PaymentVerificationError("Trusted payment intent was not found")
        return self._to_intent(row)

    def mark_paid(self, order_id: str, transaction_id: str) -> None:
        if type(order_id) is not str or not _ORDER_ID.fullmatch(order_id):
            raise ValueError("order_id is invalid")
        if (
            type(transaction_id) is not str
            or not transaction_id
            or len(transaction_id) > 128
        ):
            raise ValueError("transaction_id is invalid")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state, provider_transaction_id FROM payment_intents "
                "WHERE order_id=?",
                (order_id,),
            ).fetchone()
            if row is None:
                raise PaymentVerificationError("Trusted payment intent was not found")
            if row["state"] == "paid":
                if row["provider_transaction_id"] != transaction_id:
                    raise PaymentIntentConflict(
                        "order is already paid by another transaction"
                    )
                connection.commit()
                return
            try:
                connection.execute(
                    """
                    UPDATE payment_intents
                    SET state='paid', provider_transaction_id=?, updated_at=?
                    WHERE order_id=? AND state='pending'
                    """,
                    (transaction_id, float(self._clock()), order_id),
                )
            except sqlite3.IntegrityError:
                raise PaymentIntentConflict(
                    "provider transaction is already linked to another order"
                ) from None
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_pending(self, *, limit: int = 100) -> tuple[PaymentIntent, ...]:
        if type(limit) is not int or not 1 <= limit <= 1_000:
            raise ValueError("limit must be an integer from 1 to 1000")
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM payment_intents WHERE state='pending' "
                "ORDER BY created_at, order_id LIMIT ?",
                (limit,),
            ).fetchall()
        finally:
            connection.close()
        return tuple(self._to_intent(row) for row in rows)

    @staticmethod
    def _to_intent(row: sqlite3.Row) -> PaymentIntent:
        return PaymentIntent(
            order_id=row["order_id"],
            tenant_id=row["tenant_id"],
            amount=Decimal(row["amount_idr"]),
            currency=row["currency"],
        )
