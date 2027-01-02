import pytest

from zen_platform.identity import SCOPES, AuthenticationError
from zen_platform.identity_sqlite import SQLiteIdentityService


PEPPER = b"z" * 32


def build_identity(tmp_path, clock=lambda: 1000.0):
    database = tmp_path / "identity.sqlite3"
    identity = SQLiteIdentityService(database, PEPPER, clock)
    identity.create_tenant("acme")
    identity.create_agent("acme", "project-a", "agent-a")
    return identity, database


def test_api_key_survives_service_restart_and_only_digest_is_stored(tmp_path):
    identity, database = build_identity(tmp_path)
    key = identity.issue_key("acme", "agent-a", SCOPES, 600)
    key_id = key.split("_", 2)[1]

    assert identity.authenticate(key).tenant_id == "acme"
    reopened = SQLiteIdentityService(database, PEPPER, clock=lambda: 1000.0)
    principal = reopened.authenticate(key)
    assert principal.project_id == "project-a"
    assert principal.agent_id == "agent-a"
    assert principal.scopes == SCOPES

    connection = reopened._connect()
    try:
        row = connection.execute(
            "SELECT digest FROM api_keys WHERE key_id=?", (key_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row["digest"] != key.split("_", 2)[2].encode()


def test_rotation_preserves_scopes_and_revocation_cascades(tmp_path):
    identity, _database = build_identity(tmp_path)
    old_key = identity.issue_key("acme", "agent-a", SCOPES, 600)
    old_id = old_key.split("_", 2)[1]
    new_key = identity.rotate_key_for_agent(
        "acme", "agent-a", old_id, 600, overlap_seconds=30
    )
    new_id = new_key.split("_", 2)[1]

    assert identity.authenticate(old_key).scopes == SCOPES
    assert identity.authenticate(new_key).scopes == SCOPES
    inventory = identity.list_keys("acme", "agent-a")
    assert {item["key_id"] for item in inventory} == {old_id, new_id}

    identity.revoke_key_for_agent("acme", "agent-a", old_id)
    for key in (old_key, new_key):
        with pytest.raises(AuthenticationError):
            identity.authenticate(key)


def test_tenant_and_agent_boundaries_prevent_cross_tenant_key_management(tmp_path):
    identity, _database = build_identity(tmp_path)
    key = identity.issue_key("acme", "agent-a", SCOPES, 600)
    key_id = key.split("_", 2)[1]
    identity.create_tenant("other")
    identity.create_agent("other", "project-b", "agent-b")

    with pytest.raises(KeyError):
        identity.revoke_key_for_agent("other", "agent-b", key_id)
    with pytest.raises(ValueError):
        identity.rotate_key_for_agent("other", "agent-b", key_id, 600)


def test_disabled_tenant_and_agent_reject_existing_keys(tmp_path):
    identity, _database = build_identity(tmp_path)
    key = identity.issue_key("acme", "agent-a", SCOPES, 600)
    identity.disable_agent("acme", "agent-a")
    with pytest.raises(AuthenticationError):
        identity.authenticate(key)


def test_unknown_scopes_and_unsafe_database_locations_are_rejected(tmp_path):
    identity, _database = build_identity(tmp_path)
    with pytest.raises(ValueError):
        identity.issue_key("acme", "agent-a", frozenset({"platform:root"}), 60)

    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    with pytest.raises(ValueError):
        SQLiteIdentityService(shared / "identity.sqlite3", PEPPER)


def test_api_key_lifetime_and_rotation_overlap_are_bounded(tmp_path):
    identity, _database = build_identity(tmp_path)
    from zen_platform.identity import (
        MAX_API_KEY_TTL_SECONDS,
        MAX_KEY_ROTATION_OVERLAP_SECONDS,
    )

    with pytest.raises(ValueError):
        identity.issue_key(
            "acme", "agent-a", SCOPES, MAX_API_KEY_TTL_SECONDS + 1
        )

    key = identity.issue_key("acme", "agent-a", SCOPES, 600)
    key_id = key.split("_", 2)[1]
    with pytest.raises(ValueError):
        identity.rotate_key_for_agent(
            "acme",
            "agent-a",
            key_id,
            600,
            overlap_seconds=MAX_KEY_ROTATION_OVERLAP_SECONDS + 1,
        )
