"""Registration lock service tests (v0.2.75).

All tests use in-memory or temporary-file stores; they never read or write the
real Windows registry, user profile, application database, or key file.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from services import registration_service as rs


@pytest.fixture(autouse=True)
def force_security_enabled(monkeypatch):
    """Ignore any developer LANDOFFICE_NO_SECURITY value in the environment."""
    monkeypatch.setattr(rs, "security_enabled", lambda: True)


# ---------------------------------------------------------------------------
# Key format and validation
# ---------------------------------------------------------------------------


def test_generated_key_is_exactly_1000_characters_and_valid():
    key = rs.generate_registration_key()
    assert len(key) == 1000
    assert key.startswith(rs.KEY_PREFIX)
    assert rs.validate_registration_key(key)
    assert key != rs.generate_registration_key()


def test_key_normalization_ignores_case_spaces_and_dashes():
    key = rs.generate_registration_key()
    formatted = "\n".join(
        key[index:index + 60] for index in range(0, len(key), 60)
    )
    spaced = " ".join(formatted)
    assert rs.normalize_key(spaced) == key
    assert rs.validate_registration_key(spaced)


def test_key_validation_rejects_tampering_and_foreign_keys():
    key = rs.generate_registration_key()
    assert not rs.validate_registration_key("")
    assert not rs.validate_registration_key(key[:-1] + ("A" if key[-1] != "A" else "B"))
    # A well-shaped key signed with another application secret is rejected.
    body = key[len(rs.KEY_PREFIX):len(rs.KEY_PREFIX) + rs.KEY_BODY_LENGTH]
    assert not rs.validate_registration_key(
        rs.KEY_PREFIX + body + ("0" * rs.KEY_SIGNATURE_LENGTH)
    )


# ---------------------------------------------------------------------------
# Unlock flows and signed records
# ---------------------------------------------------------------------------


def test_unlock_with_key_stores_only_a_hash_of_the_key():
    store = rs.MemoryStore()
    key = rs.generate_registration_key()

    ok, message = rs.unlock_with_key(key, store=store)

    assert ok, message
    record = store.read()
    assert record is not None
    assert record["method"] == "key"
    assert rs._record_is_valid(record)
    assert key not in json.dumps(record)
    assert record["key_hash"] == hashlib.sha256(key.encode("ascii")).hexdigest()

    status = rs.get_status(store=store)
    assert status.enabled is True
    assert status.registered is True
    assert status.method == "key"


def test_unlock_with_key_rejects_an_invalid_key():
    store = rs.MemoryStore()
    ok, message = rs.unlock_with_key("not-a-key", store=store)
    assert ok is False
    assert "not valid" in message
    assert store.read() is None
    assert rs.get_status(store=store).registered is False


def test_developer_identity_accepts_formatting_variants():
    assert rs.admin_identity_matches(
        "  Haider   Ali ",
        "+92 300 6593188",
        "HAIDER.ALI2162@YAHOO.COM",
    )
    assert rs.admin_identity_matches(
        rs.ADMIN_NAME, "0300-6593188", rs.ADMIN_EMAIL
    )
    assert not rs.admin_identity_matches(
        "Someone Else", rs.ADMIN_PHONE, rs.ADMIN_EMAIL
    )


def test_unlock_with_developer_details_stores_a_signed_record():
    store = rs.MemoryStore()
    ok, message = rs.unlock_with_admin(
        rs.ADMIN_NAME, rs.ADMIN_PHONE, rs.ADMIN_EMAIL, store=store
    )
    assert ok, message
    record = store.read()
    assert record["method"] == "admin"
    assert rs._record_is_valid(record)
    assert rs.get_status(store=store).registered is True


def test_unlock_with_wrong_developer_details_is_rejected():
    store = rs.MemoryStore()
    ok, message = rs.unlock_with_admin(
        "Wrong Name", rs.ADMIN_PHONE, rs.ADMIN_EMAIL, store=store
    )
    assert ok is False
    assert "did not match" in message
    assert store.read() is None


def test_tampered_record_keeps_the_application_locked():
    store = rs.MemoryStore()
    assert rs.unlock_with_key(rs.generate_registration_key(), store=store)[0]
    record = store.read()
    record["method"] = "admin"
    store.write(record)

    assert rs._record_is_valid(store.read()) is False
    assert rs.get_status(store=store).registered is False


def test_registration_survives_future_app_versions(monkeypatch):
    store = rs.MemoryStore()
    monkeypatch.setattr(rs, "APP_VERSION", "0.1.0")
    assert rs.unlock_with_key(rs.generate_registration_key(), store=store)[0]

    monkeypatch.setattr(rs, "APP_VERSION", "9.9.9")
    status = rs.get_status(store=store)
    assert status.registered is True
    # The record keeps the version that registered it; it is not re-signed.
    assert status.app_version == "0.1.0"


def test_disabled_build_needs_no_key_or_identity(monkeypatch):
    monkeypatch.setattr(rs, "security_enabled", lambda: False)
    status = rs.get_status(store=rs.MemoryStore())
    assert status.enabled is False
    assert status.registered is True
    assert status.method == "disabled"
    assert rs.unlock_with_key("anything", store=rs.MemoryStore())[0] is True
    assert rs.lock_import_available() is True


# ---------------------------------------------------------------------------
# Locked-mode schedule-import policy
# ---------------------------------------------------------------------------


def test_locked_import_allows_exactly_one_import(monkeypatch):
    stored: dict[str, object] = {}
    monkeypatch.setattr(
        rs, "get_setting", lambda key, default=None: stored.get(key, default)
    )
    monkeypatch.setattr(
        rs, "set_setting", lambda key, value: stored.__setitem__(key, value)
    )
    monkeypatch.setattr(rs, "is_registered", lambda store=None: False)

    assert rs.lock_import_available() is True
    rs.mark_lock_import_used(rows=123)
    assert stored[rs.LOCK_IMPORT_SETTING_KEY]["used"] is True
    assert stored[rs.LOCK_IMPORT_SETTING_KEY]["rows"] == 123
    assert rs.lock_import_available() is False


def test_registered_or_disabled_copies_can_always_import(monkeypatch):
    monkeypatch.setattr(rs, "get_setting", lambda key, default=None: {"used": True})
    monkeypatch.setattr(rs, "is_registered", lambda store=None: True)
    assert rs.lock_import_available() is True

    monkeypatch.setattr(rs, "is_registered", lambda store=None: False)
    monkeypatch.setattr(rs, "security_enabled", lambda: False)
    assert rs.lock_import_available() is True


def test_default_store_honours_registration_file_override(monkeypatch, tmp_path):
    path = tmp_path / "registration.json"
    monkeypatch.setenv("LANDOFFICE_REGISTRATION_FILE", str(path))
    store = rs.get_default_store()
    assert isinstance(store, rs.JsonFileStore)

    record = {"product": rs.PRODUCT_ID, "format": 1}
    store.write(record)
    assert store.read() == record
    store.clear()
    assert store.read() is None


def test_key_file_round_trip_keeps_a_valid_key(tmp_path):
    target = tmp_path / "REGISTRATION_KEY.txt"
    written = rs.ensure_key_file(target)
    first = rs.read_key_file(written)
    assert rs.validate_registration_key(first)
    assert first in written.read_text(encoding="utf-8")

    # A second call keeps the same valid key unless --force is requested.
    assert rs.ensure_key_file(target) == target
    assert rs.read_key_file(target) == first

    rs.ensure_key_file(target, force=True)
    assert rs.read_key_file(target) != first
