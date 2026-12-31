"""Durable single-host SQLite payment-intent repository.

Payment intent and Snap checkout-session state are separate from the prepaid
ledger. Checkout sessions are persisted and guarded by a bounded SQLite claim
lease. A successful ledger credit is always posted with a stable idempotency
key before mark_paid(); if the process crashes between those operations,
webhook retry/reconciliation repeats the credit safely and then records the
paid state.
"""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
import stat
import time
from decimal import Decimal
from pathlib import Path
from typing import Callable

from zen_platform.payment import (
    PaymentCheckout,
    PaymentCheckoutInProgress,
    PaymentIntent,
    PaymentIntentConflict,
    PaymentVerificationError,
)

_ORDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,49}")
_TENANT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")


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
            if version not in (0, 1, 2, 3):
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
                    checkout_token TEXT,
                    checkout_url TEXT,
                    checkout_claim_token TEXT,
                    checkout_claimed_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(payment_intents)"
                ).fetchall()
            }
            if "checkout_token" not in columns:
                connection.execute(
                    "ALTER TABLE payment_intents ADD COLUMN checkout_token TEXT"
                )
            if "checkout_url" not in columns:
                connection.execute(
                    "ALTER TABLE payment_intents ADD COLUMN checkout_url TEXT"
                )
            if "checkout_claim_token" not in columns:
                connection.execute(
                    "ALTER TABLE payment_intents "
                    "ADD COLUMN checkout_claim_token TEXT"
                )
            if "checkout_claimed_at" not in columns:
                connection.execute(
                    "ALTER TABLE payment_intents "
                    "ADD COLUMN checkout_claimed_at REAL"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS payment_intents_state_created "
                "ON payment_intents(state, created_at)"
            )
            connection.execute("PRAGMA user_version=3")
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

    def claim_checkout(self, order_id: str, *, lease_seconds: int = 90) -> str | None:
        if type(order_id) is not str or not _ORDER_ID.fullmatch(order_id):
            raise PaymentVerificationError("Payment order ID is invalid")
        if type(lease_seconds) is not int or not 30 <= lease_seconds <= 300:
            raise ValueError("checkout lease must be between 30 and 300 seconds")
        now = float(self._clock())
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state, checkout_token, checkout_url, checkout_claimed_at "
                "FROM payment_intents WHERE order_id=?",
                (order_id,),
            ).fetchone()
            if row is None:
                raise PaymentVerificationError("Trusted payment intent was not found")
            if row["state"] == "paid":
                raise PaymentIntentConflict("payment order is already paid")
            if row["checkout_token"] is not None or row["checkout_url"] is not None:
                connection.commit()
                return None
            claimed_at = row["checkout_claimed_at"]
            if claimed_at is not None and now - float(claimed_at) < lease_seconds:
                connection.commit()
                return None
            claim_token = secrets.token_urlsafe(32)
            connection.execute(
                "UPDATE payment_intents SET checkout_claim_token=?, "
                "checkout_claimed_at=?, updated_at=? "
                "WHERE order_id=? AND state='pending'",
                (claim_token, now, now, order_id),
            )
            connection.commit()
            return claim_token
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_checkout(self, order_id: str) -> PaymentCheckout | None:
        if type(order_id) is not str or not _ORDER_ID.fullmatch(order_id):
            raise PaymentVerificationError("Payment order ID is invalid")
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT state, checkout_token, checkout_url, checkout_claim_token "
                "FROM payment_intents WHERE order_id=?",
                (order_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise PaymentVerificationError("Trusted payment intent was not found")
        if row["state"] == "paid":
            raise PaymentIntentConflict("payment order is already paid")
        token = row["checkout_token"]
        redirect_url = row["checkout_url"]
        if token is None and redirect_url is None:
            return None
        if (
            type(token) is not str
            or not token
            or type(redirect_url) is not str
            or not redirect_url.startswith("https://")
        ):
            raise PaymentIntentConflict("stored checkout session is incomplete")
        return PaymentCheckout(order_id, token, redirect_url)

    def save_checkout(
        self, checkout: PaymentCheckout, *, claim_token: str | None = None
    ) -> PaymentCheckout:
        if (
            not isinstance(checkout, PaymentCheckout)
            or type(checkout.order_id) is not str
            or not _ORDER_ID.fullmatch(checkout.order_id)
            or type(checkout.token) is not str
            or not checkout.token
            or len(checkout.token) > 4096
            or type(checkout.redirect_url) is not str
            or not checkout.redirect_url.startswith("https://")
            or len(checkout.redirect_url) > 4096
            or type(claim_token) is not str
            or not claim_token
            or len(claim_token) > 128
        ):
            raise ValueError("checkout session is invalid")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state, checkout_token, checkout_url, checkout_claim_token "
                "FROM payment_intents WHERE order_id=?",
                (checkout.order_id,),
            ).fetchone()
            if row is None:
                raise PaymentVerificationError("Trusted payment intent was not found")
            if row["state"] == "paid":
                raise PaymentIntentConflict("payment order is already paid")
            if row["checkout_claim_token"] != claim_token:
                raise PaymentCheckoutInProgress(
                    "checkout creation claim is no longer owned by this request"
                )
            token = row["checkout_token"]
            redirect_url = row["checkout_url"]
            if token is not None or redirect_url is not None:
                if (
                    type(token) is not str
                    or not token
                    or type(redirect_url) is not str
                    or not redirect_url.startswith("https://")
                ):
                    raise PaymentIntentConflict("stored checkout session is incomplete")
                connection.commit()
                return PaymentCheckout(checkout.order_id, token, redirect_url)
            updated = connection.execute(
                "UPDATE payment_intents SET checkout_token=?, checkout_url=?, "
                "checkout_claim_token=NULL, checkout_claimed_at=NULL, updated_at=? "
                "WHERE order_id=? AND state='pending' "
                "AND checkout_claim_token=? AND checkout_token IS NULL "
                "AND checkout_url IS NULL",
                (
                    checkout.token,
                    checkout.redirect_url,
                    float(self._clock()),
                    checkout.order_id,
                    claim_token,
                ),
            )
            if updated.rowcount != 1:
                raise PaymentCheckoutInProgress(
                    "checkout creation claim was lost before persistence"
                )
            connection.commit()
            return checkout
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def release_checkout_claim(self, order_id: str, claim_token: str) -> None:
        if type(order_id) is not str or not _ORDER_ID.fullmatch(order_id):
            raise ValueError("order_id is invalid")
        if type(claim_token) is not str or not claim_token or len(claim_token) > 128:
            raise ValueError("checkout claim token is invalid")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE payment_intents SET checkout_claim_token=NULL, "
                "checkout_claimed_at=NULL WHERE order_id=? AND state='pending' "
                "AND checkout_claim_token=? AND checkout_token IS NULL "
                "AND checkout_url IS NULL",
                (order_id, claim_token),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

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
