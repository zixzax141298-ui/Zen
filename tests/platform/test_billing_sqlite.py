"""Tests for durable SQLite-backed prepaid billing."""

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from decimal import Decimal
import multiprocessing
import stat
import pytest
from zen_platform.billing import (
    BillingConflict,
    EntryKind,
    InsufficientCredit,
    ReservationNotFound,
    ReservationStatus,
)
from zen_platform.billing_sqlite import SQLitePrepaidBillingLedger


class Clock:
    def __init__(self):
        self.value = 1_800_000_000.0

    def __call__(self):
        return self.value


def make_ledger(path):
    ledger = SQLitePrepaidBillingLedger(path, clock=Clock())
    ledger.open_account("tenant-a", "USD")
    return ledger


def credit(ledger, amount="10.00000000", key="payment-1"):
    return ledger.credit(
        "tenant-a",
        Decimal(amount),
        currency="USD",
        idempotency_key=key,
        payment_reference=f"provider-{key}",
    )


def _reserve_in_process(args):
    path, index = args
    ledger = SQLitePrepaidBillingLedger(path, clock=Clock())
    try:
        ledger.reserve(
            "tenant-a",
            f"process-exec-{index}",
            Decimal("1"),
            currency="USD",
            idempotency_key=f"process-reserve-{index}",
        )
        return True
    except InsufficientCredit:
        return False


def test_credit_reservation_settlement_survive_reopen_and_replay(tmp_path):
    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    original_credit = credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("6"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    settled = ledger.settle(
        "tenant-a",
        reservation.reservation_id,
        Decimal("2.5"),
        usage_event_id="usage-1",
    )

    reopened = SQLitePrepaidBillingLedger(path, clock=Clock())
    assert (
        reopened.credit(
            "tenant-a",
            Decimal("10"),
            currency="USD",
            idempotency_key="payment-1",
            payment_reference="provider-payment-1",
        )
        == original_credit
    )
    assert (
        reopened.reserve(
            "tenant-a",
            "exec-1",
            Decimal("6"),
            currency="USD",
            idempotency_key="reserve-1",
        ).status
        is ReservationStatus.SETTLED
    )
    assert (
        reopened.settle(
            "tenant-a",
            reservation.reservation_id,
            Decimal("2.5"),
            usage_event_id="usage-1",
        )
        == settled
    )
    snapshot = reopened.snapshot("tenant-a")
    assert snapshot.credited_total == Decimal("10.00000000")
    assert snapshot.charged_total == Decimal("2.50000000")
    assert snapshot.reserved_total == Decimal("0")
    assert snapshot.available_balance == Decimal("7.50000000")
    assert [entry.kind for entry in reopened.entries("tenant-a")] == [
        EntryKind.CREDIT,
        EntryKind.RESERVATION,
        EntryKind.CHARGE,
        EntryKind.RELEASE,
    ]


def test_payment_reference_is_unique_after_restart(tmp_path):
    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    first = credit(ledger)
    reopened = SQLitePrepaidBillingLedger(path)
    assert (
        reopened.credit(
            "tenant-a",
            Decimal("10"),
            currency="USD",
            idempotency_key="new-provider-event",
            payment_reference="provider-payment-1",
        )
        == first
    )
    with pytest.raises(BillingConflict):
        reopened.credit(
            "tenant-a",
            Decimal("11"),
            currency="USD",
            idempotency_key="different-event",
            payment_reference="provider-payment-1",
        )
    assert reopened.snapshot("tenant-a").credited_total == Decimal("10.00000000")


def test_release_is_durable_and_idempotent_after_restart(tmp_path):
    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("4"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    first = ledger.release(
        "tenant-a", reservation.reservation_id, idempotency_key="cancel-1"
    )
    reopened = SQLitePrepaidBillingLedger(path)
    replay = reopened.release(
        "tenant-a", reservation.reservation_id, idempotency_key="cancel-1"
    )
    assert replay == first
    assert reopened.snapshot("tenant-a").available_balance == Decimal("10.00000000")
    assert (
        reopened.reservation("tenant-a", reservation.reservation_id).status
        is ReservationStatus.RELEASED
    )


def test_independent_instances_do_not_overdraw_balance(tmp_path):
    path = tmp_path / "billing.sqlite3"
    first = make_ledger(path)
    credit(first, amount="5")
    second = SQLitePrepaidBillingLedger(path, clock=Clock())

    def reserve(index):
        ledger = first if index % 2 == 0 else second
        try:
            ledger.reserve(
                "tenant-a",
                f"exec-{index}",
                Decimal("1"),
                currency="USD",
                idempotency_key=f"reserve-{index}",
            )
            return True
        except InsufficientCredit:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(reserve, range(10)))
    assert sum(results) == 5
    snapshot = first.snapshot("tenant-a")
    assert snapshot.available_balance == Decimal("0")
    assert snapshot.reserved_total == Decimal("5.00000000")


def test_failed_reservation_rolls_back_all_writes(tmp_path):
    class FailingSecondClock:
        def __init__(self):
            self.calls = 0

        def __call__(self):
            self.calls += 1
            if self.calls == 2:
                return float("nan")
            return 1_800_000_000.0

    path = tmp_path / "billing.sqlite3"
    ledger = SQLitePrepaidBillingLedger(path, clock=Clock())
    ledger.open_account("tenant-a", "USD")
    credit(ledger)
    failing = SQLitePrepaidBillingLedger(path, clock=FailingSecondClock())

    with pytest.raises(ValueError, match="clock"):
        failing.reserve(
            "tenant-a",
            "exec-rollback",
            Decimal("2"),
            currency="USD",
            idempotency_key="reserve-rollback",
        )
    assert ledger.snapshot("tenant-a").reserved_total == Decimal("0")
    with pytest.raises(ReservationNotFound):
        ledger.reservation("tenant-a", "nonexistent")


def test_database_file_permissions_are_restricted(tmp_path):
    path = tmp_path / "billing.sqlite3"
    make_ledger(path)
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600


def test_symlink_database_path_is_rejected(tmp_path):
    actual = tmp_path / "actual.sqlite3"
    make_ledger(actual)
    link = tmp_path / "linked.sqlite3"
    link.symlink_to(actual)
    with pytest.raises(ValueError, match="regular non-symlink"):
        SQLitePrepaidBillingLedger(link)


def test_group_or_world_writable_database_directory_is_rejected(tmp_path):
    directory = tmp_path / "unsafe"
    directory.mkdir()
    directory.chmod(0o777)
    try:
        with pytest.raises(ValueError, match="not be accessible by group/world"):
            SQLitePrepaidBillingLedger(directory / "billing.sqlite3")
    finally:
        directory.chmod(0o700)


@pytest.mark.parametrize("path", [":memory:", "file:billing.sqlite3"])
def test_non_durable_or_uri_database_paths_are_rejected(tmp_path, path):
    with pytest.raises(ValueError, match="durable filesystem path"):
        SQLitePrepaidBillingLedger(path)


def test_unsupported_schema_version_fails_closed(tmp_path):
    import sqlite3

    path = tmp_path / "future.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 999")
    connection.close()
    with pytest.raises(RuntimeError, match="unsupported"):
        SQLitePrepaidBillingLedger(path)


def test_amount_and_tenant_validation_match_domain_contract(tmp_path):
    ledger = make_ledger(tmp_path / "billing.sqlite3")
    with pytest.raises(ValueError):
        ledger.credit(
            "tenant-a",
            1.0,
            currency="USD",
            idempotency_key="bad",
            payment_reference="bad",
        )
    with pytest.raises(ValueError):
        ledger.snapshot("../tenant-a")
    with pytest.raises(BillingConflict):
        ledger.open_account("tenant-a", "IDR")


def test_tenant_cannot_access_another_tenants_reservation(tmp_path):
    ledger = make_ledger(tmp_path / "billing.sqlite3")
    credit(ledger)
    reservation = ledger.reserve(
        "tenant-a",
        "exec-1",
        Decimal("2"),
        currency="USD",
        idempotency_key="reserve-1",
    )
    ledger.open_account("tenant-b", "USD")
    with pytest.raises(ReservationNotFound):
        ledger.reservation("tenant-b", reservation.reservation_id)
    with pytest.raises(ReservationNotFound):
        ledger.settle(
            "tenant-b",
            reservation.reservation_id,
            Decimal("1"),
            usage_event_id="usage-b",
        )
    assert ledger.snapshot("tenant-a").reserved_total == Decimal("2.00000000")
    assert ledger.snapshot("tenant-b").available_balance == Decimal("0")


def test_separate_processes_cannot_overdraw_balance(tmp_path):
    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    credit(ledger, amount="3")
    with ProcessPoolExecutor(
        max_workers=6, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        results = list(
            pool.map(_reserve_in_process, [(str(path), i) for i in range(8)])
        )
    assert sum(results) == 3
    snapshot = ledger.snapshot("tenant-a")
    assert snapshot.available_balance == Decimal("0")
    assert snapshot.reserved_total == Decimal("3.00000000")


def test_unversioned_database_with_existing_tables_fails_closed(tmp_path):
    import sqlite3

    path = tmp_path / "unexpected.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE unexpected (value TEXT)")
    connection.close()
    with pytest.raises(RuntimeError, match="unversioned"):
        SQLitePrepaidBillingLedger(path)


def test_database_parent_directory_must_be_private(tmp_path):
    directory = tmp_path / "readable"
    directory.mkdir()
    directory.chmod(0o755)
    try:
        with pytest.raises(ValueError, match="not be accessible by group/world"):
            SQLitePrepaidBillingLedger(directory / "billing.sqlite3")
    finally:
        directory.chmod(0o700)


def test_ledger_entries_are_append_only(tmp_path):
    import sqlite3

    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    entry = credit(ledger)
    connection = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE ledger_entries SET amount = '0' WHERE entry_id = ?",
                (entry.entry_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM ledger_entries WHERE entry_id = ?", (entry.entry_id,)
            )
    finally:
        connection.close()


def test_idempotency_result_corruption_fails_closed(tmp_path):
    import sqlite3

    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    credit(ledger)
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE idempotency_records SET result_json = '[]' "
        "WHERE tenant_id = 'tenant-a' AND idempotency_key = 'payment-1'"
    )
    connection.commit()
    connection.close()
    with pytest.raises(BillingConflict, match="invalid shape"):
        ledger.credit(
            "tenant-a",
            Decimal("10"),
            currency="USD",
            idempotency_key="payment-1",
            payment_reference="provider-payment-1",
        )


def test_payment_reference_foreign_key_is_tenant_scoped(tmp_path):
    import sqlite3

    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    credit(ledger)
    ledger.open_account("tenant-b", "USD")
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO payment_references "
                "(tenant_id, payment_reference, amount, currency, entry_id) "
                "VALUES ('tenant-b', 'cross-tenant-ref', '1', 'USD', "
                "(SELECT entry_id FROM ledger_entries WHERE tenant_id='tenant-a' LIMIT 1))"
            )
    finally:
        connection.close()


def test_entry_lookup_requires_matching_tenant(tmp_path):
    import sqlite3

    path = tmp_path / "billing.sqlite3"
    ledger = make_ledger(path)
    entry = credit(ledger)
    ledger.open_account("tenant-b", "USD")
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        with pytest.raises(BillingConflict, match="unavailable entry"):
            ledger._entry_by_id(connection, "tenant-b", entry.entry_id)
    finally:
        connection.close()


def test_versioned_schema_with_missing_guard_fails_closed(tmp_path):
    import sqlite3

    path = tmp_path / "tampered.sqlite3"
    make_ledger(path)
    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER ledger_entries_no_delete")
    connection.commit()
    connection.close()
    with pytest.raises(RuntimeError, match="append-only trigger definition"):
        SQLitePrepaidBillingLedger(path)


def test_versioned_schema_rejects_noop_update_trigger(tmp_path):
    import sqlite3

    path = tmp_path / "noop-update.sqlite3"
    make_ledger(path)
    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER ledger_entries_no_update")
    connection.execute("""
        CREATE TRIGGER ledger_entries_no_update
        BEFORE UPDATE ON ledger_entries
        WHEN 0
        BEGIN
            SELECT RAISE(ABORT, 'ledger entries are append-only');
        END
    """)
    connection.commit()
    connection.close()

    with pytest.raises(RuntimeError, match="append-only trigger definition"):
        SQLitePrepaidBillingLedger(path)


def test_versioned_schema_rejects_partial_update_trigger(tmp_path):
    import sqlite3

    path = tmp_path / "partial-update.sqlite3"
    make_ledger(path)
    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER ledger_entries_no_update")
    connection.execute("""
        CREATE TRIGGER ledger_entries_no_update
        BEFORE UPDATE OF amount ON ledger_entries
        BEGIN
            SELECT RAISE(ABORT, 'ledger entries are append-only');
        END
    """)
    connection.commit()
    connection.close()

    with pytest.raises(RuntimeError, match="append-only trigger definition"):
        SQLitePrepaidBillingLedger(path)


def test_versioned_schema_rejects_noop_delete_trigger(tmp_path):
    import sqlite3

    path = tmp_path / "noop-delete.sqlite3"
    make_ledger(path)
    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER ledger_entries_no_delete")
    connection.execute("""
        CREATE TRIGGER ledger_entries_no_delete
        BEFORE DELETE ON ledger_entries
        WHEN 0
        BEGIN
            SELECT RAISE(ABORT, 'ledger entries are append-only');
        END
    """)
    connection.commit()
    connection.close()

    with pytest.raises(RuntimeError, match="append-only trigger definition"):
        SQLitePrepaidBillingLedger(path)


def test_legacy_schema_rejects_unexpected_ledger_trigger_before_migration(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-trigger.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE accounts (
            tenant_id TEXT PRIMARY KEY,
            currency TEXT NOT NULL
                CHECK (length(currency)=3 AND currency GLOB '[A-Z][A-Z][A-Z]')
        );
        CREATE TABLE reservations (
            reservation_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
            execution_id TEXT NOT NULL, amount TEXT NOT NULL, currency TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('HELD','SETTLED','RELEASED')),
            created_at REAL NOT NULL, settled_amount TEXT,
            UNIQUE (tenant_id, reservation_id),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
        );
        CREATE TABLE ledger_entries (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_id TEXT NOT NULL UNIQUE, tenant_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('CREDIT','RESERVATION','CHARGE','RELEASE')),
            amount TEXT NOT NULL, currency TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            execution_id TEXT, reservation_id TEXT, reference_id TEXT, created_at REAL NOT NULL,
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
            FOREIGN KEY (tenant_id, reservation_id)
                REFERENCES reservations(tenant_id, reservation_id)
        );
        CREATE INDEX ledger_entries_tenant_sequence
            ON ledger_entries(tenant_id, sequence);
        CREATE TABLE idempotency_records (
            tenant_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            operation TEXT NOT NULL, fingerprint_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            PRIMARY KEY (tenant_id, idempotency_key),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
        );
        CREATE TABLE payment_references (
            tenant_id TEXT NOT NULL, payment_reference TEXT NOT NULL,
            amount TEXT NOT NULL, currency TEXT NOT NULL, entry_id TEXT NOT NULL,
            PRIMARY KEY (tenant_id, payment_reference),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
            FOREIGN KEY (entry_id) REFERENCES ledger_entries(entry_id)
        );
        CREATE TRIGGER ledger_entries_no_update
            BEFORE UPDATE ON ledger_entries
            BEGIN SELECT RAISE(ABORT, 'legacy trigger'); END;
        PRAGMA user_version = 1;
    """)
    connection.commit()
    connection.close()

    with pytest.raises(RuntimeError, match="unexpected ledger triggers"):
        SQLitePrepaidBillingLedger(path)

    check = sqlite3.connect(path)
    try:
        assert check.execute("PRAGMA user_version").fetchone()[0] == 1
    finally:
        check.close()


def test_schema_v1_migrates_payment_reference_fk_without_data_loss(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-v1.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE accounts (
            tenant_id TEXT PRIMARY KEY,
            currency TEXT NOT NULL CHECK (length(currency)=3 AND currency GLOB '[A-Z][A-Z][A-Z]')
        );
        CREATE TABLE reservations (
            reservation_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL,
            execution_id TEXT NOT NULL, amount TEXT NOT NULL, currency TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('HELD','SETTLED','RELEASED')),
            created_at REAL NOT NULL, settled_amount TEXT,
            UNIQUE (tenant_id, reservation_id),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
        );
        CREATE TABLE ledger_entries (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT NOT NULL UNIQUE,
            tenant_id TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('CREDIT','RESERVATION','CHARGE','RELEASE')),
            amount TEXT NOT NULL, currency TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            execution_id TEXT, reservation_id TEXT, reference_id TEXT, created_at REAL NOT NULL,
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
            FOREIGN KEY (tenant_id, reservation_id) REFERENCES reservations(tenant_id, reservation_id)
        );
        CREATE INDEX ledger_entries_tenant_sequence ON ledger_entries(tenant_id, sequence);
        CREATE TABLE idempotency_records (
            tenant_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, operation TEXT NOT NULL,
            fingerprint_json TEXT NOT NULL, result_json TEXT NOT NULL,
            PRIMARY KEY (tenant_id, idempotency_key),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id)
        );
        CREATE TABLE payment_references (
            tenant_id TEXT NOT NULL, payment_reference TEXT NOT NULL, amount TEXT NOT NULL,
            currency TEXT NOT NULL, entry_id TEXT NOT NULL,
            PRIMARY KEY (tenant_id, payment_reference),
            FOREIGN KEY (tenant_id) REFERENCES accounts(tenant_id),
            FOREIGN KEY (entry_id) REFERENCES ledger_entries(entry_id)
        );
        INSERT INTO accounts VALUES ('tenant-a', 'USD');
        INSERT INTO ledger_entries
            (entry_id, tenant_id, kind, amount, currency, idempotency_key, reference_id, created_at)
            VALUES ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'tenant-a', 'CREDIT', '3', 'USD', 'pay-1', 'provider-1', 1.0);
        INSERT INTO payment_references VALUES
            ('tenant-a', 'provider-1', '3', 'USD', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
        PRAGMA user_version = 1;
    """)
    connection.commit()
    connection.close()

    migrated = SQLitePrepaidBillingLedger(path)
    assert migrated.snapshot("tenant-a").credited_total == Decimal("3")
    check = sqlite3.connect(path)
    try:
        assert check.execute("PRAGMA user_version").fetchone()[0] == 2
        fk_rows = check.execute(
            "PRAGMA foreign_key_list(payment_references)"
        ).fetchall()
        assert any(
            row[2] == "ledger_entries" and row[3] == "tenant_id" for row in fk_rows
        )
    finally:
        check.close()
