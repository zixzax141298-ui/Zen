"""Durable single-host SQLite backend for the prepaid billing ledger.

SQLite WAL with FULL synchronous commits provides local transactional
persistence. This backend is not a multi-node or network-filesystem database.
Only trusted internal callers may post verified credits or trusted charges.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from collections.abc import Callable
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator

from zen_platform.billing import (
    AccountNotFound,
    AccountSnapshot,
    BillingConflict,
    EntryKind,
    InsufficientCredit,
    LedgerEntry,
    Reservation,
    ReservationNotFound,
    ReservationStatus,
    _AMOUNT_QUANTUM,
    _CURRENCY_PATTERN,
    _ID_PATTERN,
    _MAX_AMOUNT,
    _REFERENCE_PATTERN,
)

_SCHEMA_VERSION = 2
_DEFAULT_BUSY_TIMEOUT_MS = 5_000


class SQLitePrepaidBillingLedger:
    """Durable prepaid ledger for one host and a local SQLite database.

    Each operation opens its own connection and uses an explicit transaction.
    ``BEGIN IMMEDIATE`` serializes balance-changing operations across threads,
    processes, and independent instances sharing this database file.
    """

    def __init__(
        self,
        database_path: str | os.PathLike[str],
        clock: Callable[[], float] = time.time,
        *,
        busy_timeout_ms: int = _DEFAULT_BUSY_TIMEOUT_MS,
    ) -> None:
        if not callable(clock):
            raise TypeError("clock must be callable")
        if type(busy_timeout_ms) is not int or not 1 <= busy_timeout_ms <= 60_000:
            raise ValueError("busy_timeout_ms must be an integer from 1 to 60000")
        self._clock = clock
        self._busy_timeout_ms = busy_timeout_ms
        self._database_path = self._prepare_database_file(database_path)
        self._initialize_schema()

    @property
    def database_path(self) -> Path:
        """Return the canonical absolute path of the database file."""
        return self._database_path

    @staticmethod
    def _prepare_database_file(database_path: str | os.PathLike[str]) -> Path:
        try:
            raw_path = os.fspath(database_path)
        except TypeError:
            raise TypeError("database_path must be a filesystem path") from None
        if (
            type(raw_path) is not str
            or not raw_path
            or raw_path in {":memory:", ""}
            or raw_path.startswith("file:")
            or "\x00" in raw_path
        ):
            raise ValueError("database_path must be a durable filesystem path")

        requested = Path(raw_path).expanduser()
        if requested.name in {"", ".", ".."}:
            raise ValueError("database_path must name a database file")
        try:
            parent = requested.parent.resolve(strict=True)
        except OSError:
            raise ValueError("database parent directory must already exist") from None
        if not parent.is_dir():
            raise ValueError("database parent must be a directory")
        parent_stat = parent.stat()
        parent_mode = stat.S_IMODE(parent_stat.st_mode)
        if hasattr(os, "geteuid") and parent_stat.st_uid != os.geteuid():
            raise ValueError(
                "database parent directory must be owned by the service user"
            )
        if parent_mode & 0o077:
            raise ValueError(
                "database parent directory must not be accessible by group/world"
            )

        path = parent / requested.name
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
        except OSError as exc:
            raise ValueError(
                "database file must be a regular non-symlink file"
            ) from exc
        try:
            file_stat = os.fstat(descriptor)
            if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_nlink != 1:
                raise ValueError("database file must be a regular, unlinked file")
            if hasattr(os, "geteuid") and file_stat.st_uid != os.geteuid():
                raise ValueError("database file must be owned by the service user")
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        return path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self._database_path,
            timeout=self._busy_timeout_ms / 1000,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def _read_transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _normalize_trigger_sql(sql: str | None) -> str:
        """Normalize stored SQLite trigger SQL for exact contract comparison."""
        if not isinstance(sql, str):
            return ""
        return " ".join(sql.upper().split()).rstrip(";")

    @classmethod
    def _validate_append_only_triggers(cls, connection: sqlite3.Connection) -> None:
        """Require exact full-table UPDATE and DELETE guards on ledger_entries."""
        expected = {
            "ledger_entries_no_update": (
                "CREATE TRIGGER LEDGER_ENTRIES_NO_UPDATE "
                "BEFORE UPDATE ON LEDGER_ENTRIES BEGIN "
                "SELECT RAISE(ABORT, 'LEDGER ENTRIES ARE APPEND-ONLY'); END"
            ),
            "ledger_entries_no_delete": (
                "CREATE TRIGGER LEDGER_ENTRIES_NO_DELETE "
                "BEFORE DELETE ON LEDGER_ENTRIES BEGIN "
                "SELECT RAISE(ABORT, 'LEDGER ENTRIES ARE APPEND-ONLY'); END"
            ),
        }
        rows = connection.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'trigger' AND tbl_name = 'ledger_entries'"
        ).fetchall()
        actual = {row["name"]: cls._normalize_trigger_sql(row["sql"]) for row in rows}
        if set(actual) != set(expected) or any(
            actual[name] != definition for name, definition in expected.items()
        ):
            raise RuntimeError(
                "billing database append-only trigger definition is invalid"
            )

    def _initialize_schema(self) -> None:
        connection = self._connect()
        try:
            journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
            if str(journal_mode).lower() != "wal":
                journal_mode = connection.execute(
                    "PRAGMA journal_mode = WAL"
                ).fetchone()[0]
            if str(journal_mode).lower() != "wal":
                raise RuntimeError("SQLite WAL mode is required")
            connection.execute("BEGIN IMMEDIATE")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version not in (0, 1, _SCHEMA_VERSION):
                raise RuntimeError("unsupported billing database schema version")
            existing_tables = {
                row["name"]
                for row in connection.execute(
                    """
                    SELECT name FROM sqlite_master
                    WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                    """
                ).fetchall()
            }
            required_tables = {
                "accounts",
                "reservations",
                "ledger_entries",
                "idempotency_records",
                "payment_references",
            }
            if version == 0 and existing_tables:
                raise RuntimeError(
                    "unversioned billing database contains existing tables"
                )
            if version in (1, _SCHEMA_VERSION):
                if not required_tables.issubset(existing_tables):
                    raise RuntimeError("billing database schema is incomplete")
                expected_columns = {
                    "accounts": {"tenant_id", "currency"},
                    "reservations": {
                        "reservation_id",
                        "tenant_id",
                        "execution_id",
                        "amount",
                        "currency",
                        "status",
                        "created_at",
                        "settled_amount",
                    },
                    "ledger_entries": {
                        "sequence",
                        "entry_id",
                        "tenant_id",
                        "kind",
                        "amount",
                        "currency",
                        "idempotency_key",
                        "execution_id",
                        "reservation_id",
                        "reference_id",
                        "created_at",
                    },
                    "idempotency_records": {
                        "tenant_id",
                        "idempotency_key",
                        "operation",
                        "fingerprint_json",
                        "result_json",
                    },
                    "payment_references": {
                        "tenant_id",
                        "payment_reference",
                        "amount",
                        "currency",
                        "entry_id",
                    },
                }
                for table, expected in expected_columns.items():
                    actual = {
                        row["name"]
                        for row in connection.execute(
                            f'PRAGMA table_info("{table}")'
                        ).fetchall()
                    }
                    if actual != expected:
                        raise RuntimeError(f"billing database schema mismatch: {table}")
                expected_primary_keys = {
                    "accounts": ["tenant_id"],
                    "reservations": ["reservation_id"],
                    "ledger_entries": ["sequence"],
                    "idempotency_records": ["tenant_id", "idempotency_key"],
                    "payment_references": ["tenant_id", "payment_reference"],
                }
                for table, expected in expected_primary_keys.items():
                    info = connection.execute(
                        f'PRAGMA table_info("{table}")'
                    ).fetchall()
                    actual = [
                        row["name"]
                        for row in sorted(info, key=lambda row: row["pk"])
                        if row["pk"]
                    ]
                    if actual != expected:
                        raise RuntimeError(
                            f"billing database primary key mismatch: {table}"
                        )
                required_not_null = {
                    "accounts": {"currency"},
                    "reservations": {
                        "tenant_id",
                        "execution_id",
                        "amount",
                        "currency",
                        "status",
                        "created_at",
                    },
                    "ledger_entries": {
                        "entry_id",
                        "tenant_id",
                        "kind",
                        "amount",
                        "currency",
                        "idempotency_key",
                        "created_at",
                    },
                    "idempotency_records": {
                        "tenant_id",
                        "idempotency_key",
                        "operation",
                        "fingerprint_json",
                        "result_json",
                    },
                    "payment_references": {
                        "tenant_id",
                        "payment_reference",
                        "amount",
                        "currency",
                        "entry_id",
                    },
                }
                for table, expected in required_not_null.items():
                    info = connection.execute(
                        f'PRAGMA table_info("{table}")'
                    ).fetchall()
                    actual = {row["name"] for row in info if row["notnull"]}
                    if not expected.issubset(actual):
                        raise RuntimeError(
                            f"billing database nullability mismatch: {table}"
                        )
                    create_sql = (
                        connection.execute(
                            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                            (table,),
                        )
                        .fetchone()["sql"]
                        .upper()
                    )
                    required_checks = {
                        "accounts": ("CHECK", "[A-Z][A-Z][A-Z]"),
                        "reservations": ("CHECK", "'HELD'", "'SETTLED'", "'RELEASED'"),
                        "ledger_entries": (
                            "CHECK",
                            "'CREDIT'",
                            "'RESERVATION'",
                            "'CHARGE'",
                            "'RELEASE'",
                        ),
                    }.get(table, ())
                    if any(token not in create_sql for token in required_checks):
                        raise RuntimeError(
                            f"billing database check constraints are invalid: {table}"
                        )
                expected_foreign_keys = {
                    "reservations": {("tenant_id", "accounts", "tenant_id")},
                    "ledger_entries": {
                        ("tenant_id", "accounts", "tenant_id"),
                        ("tenant_id", "reservations", "tenant_id"),
                        ("reservation_id", "reservations", "reservation_id"),
                    },
                    "idempotency_records": {("tenant_id", "accounts", "tenant_id")},
                }
                if version == 1:
                    expected_foreign_keys["payment_references"] = {
                        ("tenant_id", "accounts", "tenant_id"),
                        ("entry_id", "ledger_entries", "entry_id"),
                    }
                else:
                    expected_foreign_keys["payment_references"] = {
                        ("tenant_id", "accounts", "tenant_id"),
                        ("tenant_id", "ledger_entries", "tenant_id"),
                        ("entry_id", "ledger_entries", "entry_id"),
                    }
                for table, expected in expected_foreign_keys.items():
                    actual = {
                        (row["from"], row["table"], row["to"])
                        for row in connection.execute(
                            f'PRAGMA foreign_key_list("{table}")'
                        ).fetchall()
                    }
                    if not expected.issubset(actual):
                        raise RuntimeError(
                            f"billing database foreign keys are invalid: {table}"
                        )
                if version == _SCHEMA_VERSION:
                    self._validate_append_only_triggers(connection)
                    index_rows = connection.execute(
                        'PRAGMA index_list("ledger_entries")'
                    ).fetchall()
                    index_names = {row["name"] for row in index_rows}
                    unique_tenant_entry = any(
                        row["name"] == "ledger_entries_tenant_entry" and row["unique"]
                        for row in index_rows
                    )
                    if (
                        "ledger_entries_tenant_sequence" not in index_names
                        or not unique_tenant_entry
                    ):
                        raise RuntimeError(
                            "billing database ledger indexes are invalid"
                        )
                    index_columns = [
                        row["name"]
                        for row in connection.execute(
                            'PRAGMA index_info("ledger_entries_tenant_entry")'
                        ).fetchall()
                    ]
                    if index_columns != ["tenant_id", "entry_id"]:
                        raise RuntimeError(
                            "billing database tenant-entry index is invalid"
                        )
                    payment_fks = connection.execute(
                        'PRAGMA foreign_key_list("payment_references")'
                    ).fetchall()
                    composite_groups: dict[int, set[tuple[int, str, str]]] = {}
                    for row in payment_fks:
                        if row["table"] == "ledger_entries":
                            composite_groups.setdefault(row["id"], set()).add(
                                (row["seq"], row["from"], row["to"])
                            )
                    if not any(
                        pairs
                        == {(0, "tenant_id", "tenant_id"), (1, "entry_id", "entry_id")}
                        for pairs in composite_groups.values()
                    ):
                        raise RuntimeError(
                            "billing database composite tenant-entry foreign key is missing"
                        )

            if version != _SCHEMA_VERSION:
                legacy_triggers = connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'trigger' AND tbl_name = 'ledger_entries'"
                ).fetchall()
                if legacy_triggers:
                    raise RuntimeError(
                        "legacy billing database contains unexpected ledger triggers"
                    )

            statements = (
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    tenant_id TEXT PRIMARY KEY,
                    currency TEXT NOT NULL
                        CHECK (length(currency) = 3 AND currency GLOB '[A-Z][A-Z][A-Z]')
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS reservations (
                    reservation_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    execution_id TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('HELD', 'SETTLED', 'RELEASED')
                    ),
                    created_at REAL NOT NULL,
                    settled_amount TEXT,
                    UNIQUE (tenant_id, reservation_id),
                    FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS ledger_entries (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    entry_id TEXT NOT NULL UNIQUE,
                    tenant_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (
                        kind IN ('CREDIT', 'RESERVATION', 'CHARGE', 'RELEASE')
                    ),
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    execution_id TEXT,
                    reservation_id TEXT,
                    reference_id TEXT,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
                    FOREIGN KEY (tenant_id, reservation_id)
                        REFERENCES reservations(tenant_id, reservation_id),
                    UNIQUE (tenant_id, entry_id)
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS ledger_entries_tenant_sequence
                    ON ledger_entries(tenant_id, sequence)
                """,
                """
                CREATE UNIQUE INDEX IF NOT EXISTS ledger_entries_tenant_entry
                    ON ledger_entries(tenant_id, entry_id)
                """,
                """
                CREATE TABLE IF NOT EXISTS idempotency_records (
                    tenant_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    fingerprint_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, idempotency_key),
                    FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS payment_references (
                    tenant_id TEXT NOT NULL,
                    payment_reference TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    entry_id TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, payment_reference),
                    FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
                    FOREIGN KEY (tenant_id, entry_id)
                        REFERENCES ledger_entries(tenant_id, entry_id)
                )
                """,
            )
            for statement in statements:
                connection.execute(statement)
            if version == 1:
                # Rebuild the payment-reference relation to bind entry ownership
                # to the same tenant, preserving all existing records atomically.
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ledger_entries_tenant_entry "
                    "ON ledger_entries(tenant_id, entry_id)"
                )
                connection.execute(
                    "ALTER TABLE payment_references RENAME TO payment_references_v1"
                )
                connection.execute("""
                    CREATE TABLE payment_references (
                        tenant_id TEXT NOT NULL,
                        payment_reference TEXT NOT NULL,
                        amount TEXT NOT NULL,
                        currency TEXT NOT NULL,
                        entry_id TEXT NOT NULL,
                        PRIMARY KEY (tenant_id, payment_reference),
                        FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
                        FOREIGN KEY (tenant_id, entry_id)
                            REFERENCES ledger_entries(tenant_id, entry_id)
                    )
                """)
                connection.execute("""
                    INSERT INTO payment_references
                    (tenant_id, payment_reference, amount, currency, entry_id)
                    SELECT tenant_id, payment_reference, amount, currency, entry_id
                    FROM payment_references_v1
                """)
                connection.execute("DROP TABLE payment_references_v1")
            if version != _SCHEMA_VERSION:
                connection.execute("""
                    CREATE TRIGGER ledger_entries_no_update
                    BEFORE UPDATE ON ledger_entries
                    BEGIN SELECT RAISE(ABORT, 'ledger entries are append-only'); END
                """)
                connection.execute("""
                    CREATE TRIGGER ledger_entries_no_delete
                    BEFORE DELETE ON ledger_entries
                    BEGIN SELECT RAISE(ABORT, 'ledger entries are append-only'); END
                """)
            connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def open_account(self, tenant_id: str, currency: str = "USD") -> AccountSnapshot:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_currency(currency)
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT currency FROM accounts WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            if row is not None and row["currency"] != currency:
                raise BillingConflict("tenant account currency cannot be changed")
            connection.execute(
                "INSERT OR IGNORE INTO accounts(tenant_id, currency) VALUES (?, ?)",
                (tenant_id, currency),
            )
            return self._snapshot_unlocked(connection, tenant_id)

    def credit(
        self,
        tenant_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
        payment_reference: str,
    ) -> LedgerEntry:
        amount = self._positive_amount(amount)
        self._validate_currency(currency)
        self._validate_reference(idempotency_key, "idempotency_key")
        self._validate_reference(payment_reference, "payment_reference")
        fingerprint = [str(amount), currency, payment_reference]
        with self._transaction() as connection:
            self._require_account(connection, tenant_id, currency)
            replay = self._idempotent_result(
                connection, tenant_id, idempotency_key, "credit", fingerprint
            )
            if replay is not None:
                return self._entry_by_id(connection, tenant_id, replay["entry_id"])

            prior = connection.execute(
                """
                SELECT amount, currency, entry_id
                FROM payment_references
                WHERE tenant_id = ? AND payment_reference = ?
                """,
                (tenant_id, payment_reference),
            ).fetchone()
            if prior is not None:
                if prior["amount"] != str(amount) or prior["currency"] != currency:
                    raise BillingConflict(
                        "payment reference was reused with different value"
                    )
                self._remember(
                    connection,
                    tenant_id,
                    idempotency_key,
                    "credit",
                    fingerprint,
                    {"entry_id": prior["entry_id"]},
                )
                return self._entry_by_id(connection, tenant_id, prior["entry_id"])

            snapshot = self._snapshot_unlocked(connection, tenant_id)
            if snapshot.credited_total + amount > _MAX_AMOUNT:
                raise BillingConflict("account credit ceiling reached")
            entry = self._append_entry(
                connection,
                tenant_id=tenant_id,
                kind=EntryKind.CREDIT,
                amount=amount,
                currency=currency,
                idempotency_key=idempotency_key,
                reference_id=payment_reference,
            )
            self._remember(
                connection,
                tenant_id,
                idempotency_key,
                "credit",
                fingerprint,
                {"entry_id": entry.entry_id},
            )
            connection.execute(
                """
                INSERT INTO payment_references
                    (tenant_id, payment_reference, amount, currency, entry_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (tenant_id, payment_reference, str(amount), currency, entry.entry_id),
            )
            return entry

    def reserve(
        self,
        tenant_id: str,
        execution_id: str,
        amount: Decimal,
        *,
        currency: str,
        idempotency_key: str,
    ) -> Reservation:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(execution_id, "execution_id")
        amount = self._positive_amount(amount)
        self._validate_currency(currency)
        self._validate_reference(idempotency_key, "idempotency_key")
        fingerprint = [execution_id, str(amount), currency]
        with self._transaction() as connection:
            self._require_account(connection, tenant_id, currency)
            replay = self._idempotent_result(
                connection, tenant_id, idempotency_key, "reserve", fingerprint
            )
            if replay is not None:
                return self._get_reservation(
                    connection, tenant_id, replay["reservation_id"]
                )

            snapshot = self._snapshot_unlocked(connection, tenant_id)
            if snapshot.available_balance < amount:
                raise InsufficientCredit("insufficient available credit")

            reservation = Reservation(
                reservation_id=secrets.token_hex(16),
                tenant_id=tenant_id,
                execution_id=execution_id,
                amount=amount,
                currency=currency,
                status=ReservationStatus.HELD,
                created_at=self._now(),
            )
            connection.execute(
                """
                INSERT INTO reservations
                    (reservation_id, tenant_id, execution_id, amount, currency,
                     status, created_at, settled_amount)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    reservation.reservation_id,
                    tenant_id,
                    execution_id,
                    str(amount),
                    currency,
                    reservation.status.value,
                    reservation.created_at,
                ),
            )
            self._append_entry(
                connection,
                tenant_id=tenant_id,
                kind=EntryKind.RESERVATION,
                amount=amount,
                currency=currency,
                idempotency_key=idempotency_key,
                execution_id=execution_id,
                reservation_id=reservation.reservation_id,
            )
            self._remember(
                connection,
                tenant_id,
                idempotency_key,
                "reserve",
                fingerprint,
                {"reservation_id": reservation.reservation_id},
            )
            return reservation

    def settle(
        self,
        tenant_id: str,
        reservation_id: str,
        actual_amount: Decimal,
        *,
        usage_event_id: str,
    ) -> tuple[LedgerEntry, ...]:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        actual_amount = self._non_negative_amount(actual_amount)
        self._validate_reference(usage_event_id, "usage_event_id")
        fingerprint = [reservation_id, str(actual_amount)]
        with self._transaction() as connection:
            reservation = self._get_reservation(connection, tenant_id, reservation_id)
            self._require_account(connection, tenant_id, reservation.currency)
            replay = self._idempotent_result(
                connection, tenant_id, usage_event_id, "settle", fingerprint
            )
            if replay is not None:
                return tuple(
                    self._entry_by_id(connection, tenant_id, entry_id)
                    for entry_id in replay["entry_ids"]
                )
            if reservation.status is not ReservationStatus.HELD:
                raise BillingConflict("reservation is no longer held")
            if actual_amount > reservation.amount:
                raise BillingConflict("actual charge exceeds reserved amount")

            entries: list[LedgerEntry] = []
            unused = reservation.amount - actual_amount
            if actual_amount > 0:
                entries.append(
                    self._append_entry(
                        connection,
                        tenant_id=tenant_id,
                        kind=EntryKind.CHARGE,
                        amount=actual_amount,
                        currency=reservation.currency,
                        idempotency_key=usage_event_id,
                        execution_id=reservation.execution_id,
                        reservation_id=reservation_id,
                        reference_id=usage_event_id,
                    )
                )
            if unused > 0:
                entries.append(
                    self._append_entry(
                        connection,
                        tenant_id=tenant_id,
                        kind=EntryKind.RELEASE,
                        amount=unused,
                        currency=reservation.currency,
                        idempotency_key=usage_event_id,
                        execution_id=reservation.execution_id,
                        reservation_id=reservation_id,
                        reference_id=usage_event_id,
                    )
                )
            status = (
                ReservationStatus.SETTLED
                if actual_amount > 0
                else ReservationStatus.RELEASED
            )
            updated = connection.execute(
                """
                UPDATE reservations
                SET status = ?, settled_amount = ?
                WHERE reservation_id = ? AND tenant_id = ? AND status = 'HELD'
                """,
                (status.value, str(actual_amount), reservation_id, tenant_id),
            )
            if updated.rowcount != 1:
                raise BillingConflict("reservation state changed during settlement")
            self._remember(
                connection,
                tenant_id,
                usage_event_id,
                "settle",
                fingerprint,
                {"entry_ids": [entry.entry_id for entry in entries]},
            )
            return tuple(entries)

    def release(
        self,
        tenant_id: str,
        reservation_id: str,
        *,
        idempotency_key: str,
    ) -> LedgerEntry:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        self._validate_reference(idempotency_key, "idempotency_key")
        fingerprint = [reservation_id]
        with self._transaction() as connection:
            reservation = self._get_reservation(connection, tenant_id, reservation_id)
            self._require_account(connection, tenant_id, reservation.currency)
            replay = self._idempotent_result(
                connection, tenant_id, idempotency_key, "release", fingerprint
            )
            if replay is not None:
                return self._entry_by_id(connection, tenant_id, replay["entry_id"])
            if reservation.status is not ReservationStatus.HELD:
                raise BillingConflict("reservation is no longer held")

            entry = self._append_entry(
                connection,
                tenant_id=tenant_id,
                kind=EntryKind.RELEASE,
                amount=reservation.amount,
                currency=reservation.currency,
                idempotency_key=idempotency_key,
                execution_id=reservation.execution_id,
                reservation_id=reservation_id,
            )
            updated = connection.execute(
                """
                UPDATE reservations
                SET status = 'RELEASED', settled_amount = ?
                WHERE reservation_id = ? AND tenant_id = ? AND status = 'HELD'
                """,
                ("0", reservation_id, tenant_id),
            )
            if updated.rowcount != 1:
                raise BillingConflict("reservation state changed during release")
            self._remember(
                connection,
                tenant_id,
                idempotency_key,
                "release",
                fingerprint,
                {"entry_id": entry.entry_id},
            )
            return entry

    def snapshot(self, tenant_id: str) -> AccountSnapshot:
        self._validate_id(tenant_id, "tenant_id")
        with self._read_transaction() as connection:
            if not self._account_exists(connection, tenant_id):
                raise AccountNotFound("billing account not found")
            return self._snapshot_unlocked(connection, tenant_id)

    def entries(self, tenant_id: str) -> tuple[LedgerEntry, ...]:
        self._validate_id(tenant_id, "tenant_id")
        with self._read_transaction() as connection:
            if not self._account_exists(connection, tenant_id):
                raise AccountNotFound("billing account not found")
            rows = connection.execute(
                """
                SELECT * FROM ledger_entries
                WHERE tenant_id = ? ORDER BY sequence
                """,
                (tenant_id,),
            ).fetchall()
            return tuple(self._entry_from_row(row) for row in rows)

    def reservation(self, tenant_id: str, reservation_id: str) -> Reservation:
        self._validate_id(tenant_id, "tenant_id")
        self._validate_reference(reservation_id, "reservation_id")
        with self._read_transaction() as connection:
            return self._get_reservation(connection, tenant_id, reservation_id)

    def _snapshot_unlocked(
        self, connection: sqlite3.Connection, tenant_id: str
    ) -> AccountSnapshot:
        account = connection.execute(
            "SELECT currency FROM accounts WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        if account is None:
            raise AccountNotFound("billing account not found")
        rows = connection.execute(
            "SELECT kind, amount FROM ledger_entries WHERE tenant_id = ?",
            (tenant_id,),
        ).fetchall()
        credited = sum(
            (Decimal(row["amount"]) for row in rows if row["kind"] == "CREDIT"),
            Decimal("0"),
        )
        charged = sum(
            (Decimal(row["amount"]) for row in rows if row["kind"] == "CHARGE"),
            Decimal("0"),
        )
        reserved_rows = connection.execute(
            """
            SELECT amount FROM reservations
            WHERE tenant_id = ? AND status = 'HELD'
            """,
            (tenant_id,),
        ).fetchall()
        reserved = sum((Decimal(row["amount"]) for row in reserved_rows), Decimal("0"))
        return AccountSnapshot(
            tenant_id=tenant_id,
            currency=account["currency"],
            credited_total=credited,
            charged_total=charged,
            reserved_total=reserved,
            available_balance=credited - charged - reserved,
            entry_count=len(rows),
        )

    def _append_entry(
        self,
        connection: sqlite3.Connection,
        *,
        tenant_id: str,
        kind: EntryKind,
        amount: Decimal,
        currency: str,
        idempotency_key: str,
        execution_id: str | None = None,
        reservation_id: str | None = None,
        reference_id: str | None = None,
    ) -> LedgerEntry:
        entry_id = secrets.token_hex(16)
        created_at = self._now()
        cursor = connection.execute(
            """
            INSERT INTO ledger_entries
                (entry_id, tenant_id, kind, amount, currency, idempotency_key,
                 execution_id, reservation_id, reference_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                tenant_id,
                kind.value,
                str(amount),
                currency,
                idempotency_key,
                execution_id,
                reservation_id,
                reference_id,
                created_at,
            ),
        )
        return LedgerEntry(
            entry_id=entry_id,
            sequence=int(cursor.lastrowid),
            tenant_id=tenant_id,
            kind=kind,
            amount=amount,
            currency=currency,
            idempotency_key=idempotency_key,
            execution_id=execution_id,
            reservation_id=reservation_id,
            reference_id=reference_id,
            created_at=created_at,
        )

    def _idempotent_result(
        self,
        connection: sqlite3.Connection,
        tenant_id: str,
        key: str,
        operation: str,
        fingerprint: list[str],
    ) -> dict[str, object] | None:
        row = connection.execute(
            """
            SELECT operation, fingerprint_json, result_json
            FROM idempotency_records
            WHERE tenant_id = ? AND idempotency_key = ?
            """,
            (tenant_id, key),
        ).fetchone()
        if row is None:
            return None
        expected = json.dumps(fingerprint, separators=(",", ":"))
        if row["operation"] != operation or row["fingerprint_json"] != expected:
            raise BillingConflict("idempotency key was reused with different input")
        try:
            result = json.loads(row["result_json"])
        except (TypeError, ValueError, json.JSONDecodeError):
            raise BillingConflict("stored idempotency result is corrupt") from None
        required_keys = {
            "credit": {"entry_id"},
            "reserve": {"reservation_id"},
            "settle": {"entry_ids"},
            "release": {"entry_id"},
        }.get(operation)
        if (
            type(result) is not dict
            or required_keys is None
            or set(result) != required_keys
        ):
            raise BillingConflict("stored idempotency result has an invalid shape")
        if operation in {"credit", "release"}:
            value = result["entry_id"]
            if type(value) is not str or not re.fullmatch(r"[0-9a-f]{32}", value):
                raise BillingConflict("stored idempotency entry reference is invalid")
        elif operation == "reserve":
            value = result["reservation_id"]
            if type(value) is not str or not re.fullmatch(r"[0-9a-f]{32}", value):
                raise BillingConflict(
                    "stored idempotency reservation reference is invalid"
                )
        else:
            values = result["entry_ids"]
            if type(values) is not list or any(
                type(value) is not str or not re.fullmatch(r"[0-9a-f]{32}", value)
                for value in values
            ):
                raise BillingConflict("stored idempotency entry references are invalid")
        return result

    @staticmethod
    def _remember(
        connection: sqlite3.Connection,
        tenant_id: str,
        key: str,
        operation: str,
        fingerprint: list[str],
        result: dict[str, object],
    ) -> None:
        connection.execute(
            """
            INSERT INTO idempotency_records
                (tenant_id, idempotency_key, operation, fingerprint_json, result_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                tenant_id,
                key,
                operation,
                json.dumps(fingerprint, separators=(",", ":")),
                json.dumps(result, separators=(",", ":"), sort_keys=True),
            ),
        )

    @staticmethod
    def _entry_from_row(row: sqlite3.Row) -> LedgerEntry:
        return LedgerEntry(
            entry_id=row["entry_id"],
            sequence=int(row["sequence"]),
            tenant_id=row["tenant_id"],
            kind=EntryKind(row["kind"]),
            amount=Decimal(row["amount"]),
            currency=row["currency"],
            idempotency_key=row["idempotency_key"],
            execution_id=row["execution_id"],
            reservation_id=row["reservation_id"],
            reference_id=row["reference_id"],
            created_at=float(row["created_at"]),
        )

    def _entry_by_id(
        self, connection: sqlite3.Connection, tenant_id: str, entry_id: str
    ) -> LedgerEntry:
        row = connection.execute(
            "SELECT * FROM ledger_entries WHERE tenant_id = ? AND entry_id = ?",
            (tenant_id, entry_id),
        ).fetchone()
        if row is None:
            raise BillingConflict(
                "tenant idempotency record references an unavailable entry"
            )
        return self._entry_from_row(row)

    @staticmethod
    def _reservation_from_row(row: sqlite3.Row) -> Reservation:
        settled = row["settled_amount"]
        return Reservation(
            reservation_id=row["reservation_id"],
            tenant_id=row["tenant_id"],
            execution_id=row["execution_id"],
            amount=Decimal(row["amount"]),
            currency=row["currency"],
            status=ReservationStatus(row["status"]),
            created_at=float(row["created_at"]),
            settled_amount=Decimal(settled) if settled is not None else None,
        )

    def _get_reservation(
        self, connection: sqlite3.Connection, tenant_id: str, reservation_id: str
    ) -> Reservation:
        row = connection.execute(
            """
            SELECT * FROM reservations
            WHERE reservation_id = ? AND tenant_id = ?
            """,
            (reservation_id, tenant_id),
        ).fetchone()
        if row is None:
            raise ReservationNotFound("reservation not found")
        return self._reservation_from_row(row)

    def _require_account(
        self, connection: sqlite3.Connection, tenant_id: str, currency: str
    ) -> None:
        self._validate_id(tenant_id, "tenant_id")
        row = connection.execute(
            "SELECT currency FROM accounts WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        if row is None:
            raise AccountNotFound("billing account not found")
        if row["currency"] != currency:
            raise BillingConflict("currency does not match billing account")

    @staticmethod
    def _account_exists(connection: sqlite3.Connection, tenant_id: str) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM accounts WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            is not None
        )

    def _now(self) -> float:
        try:
            value = self._clock()
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError
            return float(value)
        except (OverflowError, TypeError, ValueError):
            raise ValueError("clock must return a finite number") from None

    @staticmethod
    def _validate_id(value: str, name: str) -> None:
        if type(value) is not str or not _ID_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must match {_ID_PATTERN.pattern}")

    @staticmethod
    def _validate_reference(value: str, name: str) -> None:
        if type(value) is not str or not _REFERENCE_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must be a non-empty safe identifier")

    @staticmethod
    def _validate_currency(currency: str) -> None:
        if type(currency) is not str or not _CURRENCY_PATTERN.fullmatch(currency):
            raise ValueError("currency must be a three-letter uppercase code")

    @staticmethod
    def _normalize_amount(value: Decimal, *, allow_zero: bool) -> Decimal:
        if type(value) is not Decimal or not value.is_finite():
            raise ValueError("amount must be a finite Decimal")
        if value < 0 or (not allow_zero and value == 0) or value > _MAX_AMOUNT:
            raise ValueError("amount is outside the allowed range")
        try:
            normalized = value.quantize(_AMOUNT_QUANTUM)
        except InvalidOperation:
            raise ValueError("amount precision is invalid") from None
        if normalized != value:
            raise ValueError("amount supports at most 8 decimal places")
        return normalized

    @classmethod
    def _positive_amount(cls, value: Decimal) -> Decimal:
        return cls._normalize_amount(value, allow_zero=False)

    @classmethod
    def _non_negative_amount(cls, value: Decimal) -> Decimal:
        return cls._normalize_amount(value, allow_zero=True)
