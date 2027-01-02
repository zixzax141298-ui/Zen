"""Durable single-host SQLite identity and API-key store."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import stat
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .identity import (
    SCOPES,
    AuthenticationError,
    MAX_API_KEY_TTL_SECONDS,
    MAX_KEY_ROTATION_OVERLAP_SECONDS,
    Principal,
    _KEY_PATTERN,
    _MIN_PEPPER_BYTES,
    _deadline,
    _read_clock,
    _require_finite_number,
    _require_id,
)

_KEY_ID_PATTERN = re.compile(r"[0-9a-f]{16}")
_SCHEMA_VERSION = 1


class SQLiteIdentityService:
    """SQLite-backed tenant, agent and API-key identity store.

    This backend is intended for one trusted service host with a local
    filesystem. It is not a distributed database or a cross-host trust
    boundary. The HMAC pepper must be supplied from a secret manager and
    remain stable across service restarts.
    """

    def __init__(
        self,
        database_path: str | os.PathLike[str],
        pepper: bytes,
        clock: Callable[[], float] = time.time,
        *,
        busy_timeout_ms: int = 5_000,
    ) -> None:
        if type(pepper) is not bytes or len(pepper) < _MIN_PEPPER_BYTES:
            raise ValueError("pepper must be at least 32 bytes")
        if not callable(clock):
            raise TypeError("clock must be callable")
        if type(busy_timeout_ms) is not int or not 1 <= busy_timeout_ms <= 60_000:
            raise ValueError("busy_timeout_ms must be from 1 to 60000")
        self._pepper = pepper
        self._clock = clock
        self._busy_timeout_ms = busy_timeout_ms
        self._database_path = self._prepare_database_file(database_path)
        self._initialize_schema()

    @property
    def database_path(self) -> Path:
        return self._database_path

    @staticmethod
    def _prepare_database_file(database_path: str | os.PathLike[str]) -> Path:
        raw = os.fspath(database_path)
        if (
            type(raw) is not str
            or not raw
            or raw == ":memory:"
            or raw.startswith("file:")
            or "\x00" in raw
        ):
            raise ValueError("database_path must be a durable filesystem path")
        requested = Path(raw).expanduser()
        if requested.name in {"", ".", ".."}:
            raise ValueError("database_path must name a database file")
        parent = requested.parent.resolve(strict=True)
        if not parent.is_dir():
            raise ValueError("database parent must be a directory")
        parent_info = parent.stat()
        if hasattr(os, "geteuid") and parent_info.st_uid != os.geteuid():
            raise ValueError("database parent must be owned by the service user")
        if stat.S_IMODE(parent_info.st_mode) & 0o077:
            raise ValueError("database parent must not be group/world accessible")
        path = parent / requested.name
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags, 0o600)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("database must be a regular non-symlink file")
            if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
                raise ValueError("database must be owned by the service user")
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
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute(f"PRAGMA busy_timeout={self._busy_timeout_ms}")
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

    def _initialize_schema(self) -> None:
        connection = self._connect()
        try:
            mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise RuntimeError("SQLite WAL mode is required")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version not in (0, _SCHEMA_VERSION):
                raise RuntimeError("unsupported identity database schema version")
            existing = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            required = {"tenants", "agents", "api_keys", "api_key_scopes"}
            if version == 0 and existing and not required.issubset(existing):
                raise RuntimeError("unversioned identity database is not empty")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tenants (
                    tenant_id TEXT PRIMARY KEY,
                    active INTEGER NOT NULL CHECK(active IN (0, 1))
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS agents (
                    tenant_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    PRIMARY KEY (tenant_id, agent_id),
                    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    key_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    digest BLOB NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at REAL NOT NULL,
                    revoked INTEGER NOT NULL CHECK(revoked IN (0, 1)),
                    replacement_key_id TEXT,
                    FOREIGN KEY (tenant_id, agent_id)
                        REFERENCES agents(tenant_id, agent_id),
                    FOREIGN KEY (replacement_key_id) REFERENCES api_keys(key_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS api_key_scopes (
                    key_id TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    PRIMARY KEY (key_id, scope),
                    FOREIGN KEY (key_id) REFERENCES api_keys(key_id)
                        ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS api_keys_owner "
                "ON api_keys(tenant_id, agent_id, created_at)"
            )
            connection.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_tenant(self, tenant_id: str) -> None:
        _require_id(tenant_id, "tenant_id")
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO tenants(tenant_id, active) VALUES (?, 1)",
                (tenant_id,),
            )

    def create_agent(self, tenant_id: str, project_id: str, agent_id: str) -> None:
        _require_id(tenant_id, "tenant_id")
        _require_id(project_id, "project_id")
        _require_id(agent_id, "agent_id")
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO agents(tenant_id, agent_id, project_id, active)
                VALUES (?, ?, ?, 1)
                """,
                (tenant_id, agent_id, project_id),
            )

    def disable_tenant(self, tenant_id: str) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "UPDATE tenants SET active=0 WHERE tenant_id=?",
                (tenant_id,),
            )
            if cursor.rowcount != 1:
                raise ValueError("unknown tenant")

    def disable_agent(self, tenant_id: str, agent_id: str) -> None:
        with self._transaction() as connection:
            cursor = connection.execute(
                "UPDATE agents SET active=0 WHERE tenant_id=? AND agent_id=?",
                (tenant_id, agent_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(agent_id)

    def issue_key(
        self,
        tenant_id: str,
        agent_id: str,
        scopes: frozenset[str],
        ttl_seconds: float,
    ) -> str:
        if type(scopes) is not frozenset or not scopes or not scopes <= SCOPES:
            raise ValueError("scopes must be a non-empty set of known scopes")
        ttl = _require_finite_number(ttl_seconds, "ttl_seconds", positive=True)
        if ttl > MAX_API_KEY_TTL_SECONDS:
            raise ValueError("ttl_seconds exceeds the maximum API key lifetime")
        now = _read_clock(self._clock)
        expires_at = _deadline(now, ttl, "expires_at")
        secret = secrets.token_urlsafe(32)
        key_id = secrets.token_hex(8)
        with self._transaction() as connection:
            row = connection.execute(
                """
                SELECT a.project_id
                FROM agents AS a
                JOIN tenants AS t ON t.tenant_id=a.tenant_id
                WHERE a.tenant_id=? AND a.agent_id=?
                  AND a.active=1 AND t.active=1
                """,
                (tenant_id, agent_id),
            ).fetchone()
            if row is None:
                raise ValueError("unknown or disabled agent")
            connection.execute(
                """
                INSERT INTO api_keys
                (key_id, tenant_id, project_id, agent_id, digest,
                 expires_at, created_at, revoked, replacement_key_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL)
                """,
                (
                    key_id,
                    tenant_id,
                    row["project_id"],
                    agent_id,
                    self._digest(secret),
                    expires_at,
                    now,
                ),
            )
            connection.executemany(
                "INSERT INTO api_key_scopes(key_id, scope) VALUES (?, ?)",
                [(key_id, scope) for scope in sorted(scopes)],
            )
        return f"zk_{key_id}_{secret}"

    def rotate_key(
        self,
        key_id: str,
        ttl_seconds: float,
        overlap_seconds: float = 0.0,
        *,
        tenant_id: str | None = None,
        agent_id: str | None = None,
    ) -> str:
        self._validate_key_id(key_id)
        ttl = _require_finite_number(ttl_seconds, "ttl_seconds", positive=True)
        overlap = _require_finite_number(
            overlap_seconds, "overlap_seconds", positive=False
        )
        if ttl > MAX_API_KEY_TTL_SECONDS:
            raise ValueError("ttl_seconds exceeds the maximum API key lifetime")
        if overlap > MAX_KEY_ROTATION_OVERLAP_SECONDS:
            raise ValueError("overlap_seconds exceeds the maximum rotation overlap")
        now = _read_clock(self._clock)
        new_expires_at = _deadline(now, ttl, "expires_at")
        overlap_expires_at = _deadline(now, overlap, "overlap_expires_at")
        new_secret = secrets.token_urlsafe(32)
        new_key_id = secrets.token_hex(8)
        with self._transaction() as connection:
            row = connection.execute(
                """
                SELECT k.*, a.active AS agent_active, t.active AS tenant_active
                FROM api_keys AS k
                JOIN agents AS a
                  ON a.tenant_id=k.tenant_id AND a.agent_id=k.agent_id
                JOIN tenants AS t ON t.tenant_id=k.tenant_id
                WHERE k.key_id=?
                """,
                (key_id,),
            ).fetchone()
            if (
                row is None
                or row["revoked"]
                or now >= row["expires_at"]
                or row["replacement_key_id"] is not None
                or not row["agent_active"]
                or not row["tenant_active"]
                or (tenant_id is not None and row["tenant_id"] != tenant_id)
                or (agent_id is not None and row["agent_id"] != agent_id)
            ):
                raise ValueError("only an active owned key can be rotated")
            connection.execute(
                """
                INSERT INTO api_keys
                (key_id, tenant_id, project_id, agent_id, digest,
                 expires_at, created_at, revoked, replacement_key_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL)
                """,
                (
                    new_key_id,
                    row["tenant_id"],
                    row["project_id"],
                    row["agent_id"],
                    self._digest(new_secret),
                    new_expires_at,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO api_key_scopes(key_id, scope)
                SELECT ?, scope FROM api_key_scopes WHERE key_id=?
                """,
                (new_key_id, key_id),
            )
            connection.execute(
                """
                UPDATE api_keys
                SET expires_at=?, replacement_key_id=?
                WHERE key_id=?
                """,
                (min(row["expires_at"], overlap_expires_at), new_key_id, key_id),
            )
        return f"zk_{new_key_id}_{new_secret}"

    def revoke_key(
        self,
        key_id: str,
        *,
        tenant_id: str | None = None,
        agent_id: str | None = None,
    ) -> None:
        self._validate_key_id(key_id)
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT tenant_id, agent_id FROM api_keys WHERE key_id=?",
                (key_id,),
            ).fetchone()
            if (
                row is None
                or (tenant_id is not None and row["tenant_id"] != tenant_id)
                or (agent_id is not None and row["agent_id"] != agent_id)
            ):
                raise KeyError(key_id)
            current_id: str | None = key_id
            visited: set[str] = set()
            while current_id is not None and current_id not in visited:
                visited.add(current_id)
                current = connection.execute(
                    "SELECT replacement_key_id FROM api_keys WHERE key_id=?",
                    (current_id,),
                ).fetchone()
                if current is None:
                    break
                connection.execute(
                    "UPDATE api_keys SET revoked=1 WHERE key_id=?",
                    (current_id,),
                )
                current_id = current["replacement_key_id"]

    def list_keys(
        self, tenant_id: str, agent_id: str
    ) -> tuple[dict[str, object], ...]:
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT key_id, expires_at, created_at, revoked, replacement_key_id
                FROM api_keys
                WHERE tenant_id=? AND agent_id=?
                ORDER BY created_at, key_id
                """,
                (tenant_id, agent_id),
            ).fetchall()
        finally:
            connection.close()
        items = []
        for row in rows:
            items.append(
                {
                    "key_id": row["key_id"],
                    "expires_at": row["expires_at"],
                    "created_at": row["created_at"],
                    "revoked": bool(row["revoked"]),
                    "replacement_key_id": row["replacement_key_id"],
                    "scopes": self._scopes_for_key(row["key_id"]),
                }
            )
        return tuple(items)

    def authenticate(self, api_key: object) -> Principal:
        match = _KEY_PATTERN.fullmatch(api_key) if type(api_key) is str else None
        if match is None:
            raise AuthenticationError("malformed")
        key_id, secret = match.groups()
        digest = self._digest(secret)
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT k.*, a.active AS agent_active, t.active AS tenant_active
                FROM api_keys AS k
                JOIN agents AS a
                  ON a.tenant_id=k.tenant_id AND a.agent_id=k.agent_id
                JOIN tenants AS t ON t.tenant_id=k.tenant_id
                WHERE k.key_id=?
                """,
                (key_id,),
            ).fetchone()
        finally:
            connection.close()
        stored = row["digest"] if row is not None else bytes(len(digest))
        if row is None or not hmac.compare_digest(digest, stored):
            raise AuthenticationError("unknown key or wrong secret")
        if row["revoked"]:
            raise AuthenticationError("revoked")
        try:
            now = _read_clock(self._clock)
        except ValueError as error:
            raise AuthenticationError("invalid clock") from error
        if now >= row["expires_at"]:
            raise AuthenticationError("expired")
        if not row["tenant_active"]:
            raise AuthenticationError("tenant disabled")
        if not row["agent_active"]:
            raise AuthenticationError("agent disabled")
        scopes = frozenset(self._scopes_for_key(row["key_id"]))
        if not scopes or not scopes <= SCOPES:
            raise AuthenticationError("invalid stored scopes")
        return Principal(
            row["tenant_id"],
            row["project_id"],
            row["agent_id"],
            row["key_id"],
            scopes,
        )

    def _scopes_for_key(self, key_id: str) -> tuple[str, ...]:
        # Scope records are intentionally stored in a separate table so the
        # database never has to parse caller-controlled serialized scope data.
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT scope FROM api_key_scopes WHERE key_id=? ORDER BY scope",
                (key_id,),
            ).fetchall()
        finally:
            connection.close()
        return tuple(row["scope"] for row in rows)

    def rotate_key_for_agent(
        self,
        tenant_id: str,
        agent_id: str,
        key_id: str,
        ttl_seconds: float,
        overlap_seconds: float = 0.0,
    ) -> str:
        return self.rotate_key(
            key_id,
            ttl_seconds,
            overlap_seconds,
            tenant_id=tenant_id,
            agent_id=agent_id,
        )

    def revoke_key_for_agent(
        self, tenant_id: str, agent_id: str, key_id: str
    ) -> None:
        self.revoke_key(key_id, tenant_id=tenant_id, agent_id=agent_id)

    def _digest(self, secret: str) -> bytes:
        return hmac.new(self._pepper, secret.encode("ascii"), hashlib.sha256).digest()

    @staticmethod
    def _validate_key_id(key_id: str) -> None:
        if type(key_id) is not str or not _KEY_ID_PATTERN.fullmatch(key_id):
            raise ValueError("invalid key identifier")
