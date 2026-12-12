"""Application registration, lock policy, and OS-native unlock storage.

v0.2.75 adds an offline registration lock requested by the developer:

* An unregistered copy runs in **locked mode**: only Valuation & Taxes and a
  reduced Settings screen are reachable, Calculate cannot save/export/print,
  and one schedule import is allowed up to a stored-record limit.
* Registration is removed by either pasting a unique 1000-character key or by
  entering the developer's exact name, phone number, and email address.
* The registration record is stored in the operating system's per-user
  preference store, never in the application database or the application
  folder:
    - Windows: ``HKEY_CURRENT_USER\\Software\\LandOffice\\Registration``
    - macOS:   ``~/Library/Preferences/com.landoffice.registration.plist``
    - Linux:   ``$XDG_CONFIG_HOME/landoffice/registration.json``
* The record is signed and version-independent, so future versions of the
  application remain registered for the same OS user.
* The raw key is never stored; only a SHA-256 hash is kept.

The key and the signing secret live in this module, so a determined user could
extract them from a built EXE. This is a distribution deterrent, not strong
DRM, and the module docstring says so honestly.

Tests inject ``MemoryStore`` or ``JsonFileStore`` so they never touch the live
registry or the real user profile.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import weakref
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from core.config import APP_VERSION
from core.security_flags import security_enabled
from services.settings_service import get_setting, set_setting

logger = logging.getLogger(__name__)

PRODUCT_ID = "landoffice"
APPLICATION_NAME = "LandOffice"
REGISTRATION_FORMAT = 1

# A generated key is exactly 1000 characters:
#   8-character prefix + 928-character random body + 64-character signature.
KEY_LENGTH = 1000
KEY_PREFIX = "LO1SEC01"
KEY_BODY_LENGTH = 928
KEY_SIGNATURE_LENGTH = 64

# Developer unlock identity (supplied by the developer, v0.2.75).
ADMIN_NAME = "Haider Ali"
ADMIN_PHONE = "+92300-6593188"
ADMIN_EMAIL = "haider.ali2162@yahoo.com"

# Locked-mode navigation and schedule-import policy.
LOCK_MODE_ALLOWED_PAGES = frozenset({"valuation", "settings"})
LOCK_RECORD_LIMIT = 25_000
LOCK_IMPORT_SETTING_KEY = "security.lock_import"

# Developer deliverable: the key file lives in the project root only. The
# application never reads it, so a distributed copy does not carry the key.
KEY_FILE_NAME = "REGISTRATION_KEY.txt"

# App-bound secrets. A 1000-character key is only valid for this application
# family, and a stored record only validates when signed with this secret.
_KEY_SECRET = bytes.fromhex(
    "f5f2c16e76977f0562d95fed1283d1c4a03238dc9430d2188c57b518859290a9"
)
_RECORD_SECRET = bytes.fromhex(
    "28ab789d5c0f2a46659ff37164852fb17e7d9fc7ec6be308253e6a9aa64dd3fd"
)


class RegistrationError(RuntimeError):
    """Raised when a registration record cannot be stored."""


class RegistrationStore(Protocol):
    """Minimal per-user storage contract for one signed registration record."""

    def read(self) -> dict[str, Any] | None: ...

    def write(self, record: dict[str, Any]) -> None: ...

    def clear(self) -> None: ...


class MemoryStore:
    """In-memory store used by tests and dry runs."""

    def __init__(self, record: dict[str, Any] | None = None) -> None:
        self.record = dict(record) if isinstance(record, dict) else None

    def read(self) -> dict[str, Any] | None:
        return dict(self.record) if self.record is not None else None

    def write(self, record: dict[str, Any]) -> None:
        self.record = dict(record)

    def clear(self) -> None:
        self.record = None


class JsonFileStore:
    """JSON-file store (used for Linux/XDG and tests)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read(self) -> dict[str, Any] | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return raw if isinstance(raw, dict) else None

    def write(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(record, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            # Windows ACLs govern file access; chmod is best effort there.
            pass

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class WindowsRegistryStore:
    """Per-user Windows registry store (never requires administrator rights)."""

    REGISTRY_PATH = r"Software\LandOffice\Registration"
    VALUE_NAME = "record"

    def read(self) -> dict[str, Any] | None:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                self.REGISTRY_PATH,
                0,
                winreg.KEY_READ,
            ) as key:
                raw, _kind = winreg.QueryValueEx(key, self.VALUE_NAME)
        except (FileNotFoundError, OSError):
            return None
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def write(self, record: dict[str, Any]) -> None:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            self.REGISTRY_PATH,
            0,
            winreg.KEY_WRITE,
        ) as key:
            winreg.SetValueEx(
                key,
                self.VALUE_NAME,
                0,
                winreg.REG_SZ,
                json.dumps(record, sort_keys=True),
            )

    def clear(self) -> None:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                self.REGISTRY_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(key, self.VALUE_NAME)
        except FileNotFoundError:
            return
        except OSError:
            logger.warning("Could not remove the stored registration record.")


class MacPreferencesStore:
    """Per-user macOS preferences store."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = (
            Path(path)
            if path
            else Path.home()
            / "Library"
            / "Preferences"
            / "com.landoffice.registration.plist"
        )

    def read(self) -> dict[str, Any] | None:
        import plistlib

        try:
            data = plistlib.loads(self.path.read_bytes())
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None
        raw = data.get("record") if isinstance(data, dict) else None
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                return None
        return raw if isinstance(raw, dict) else None

    def write(self, record: dict[str, Any]) -> None:
        import plistlib

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"record": json.dumps(record, sort_keys=True)}
        self.path.write_bytes(plistlib.dumps(payload))

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            return


class XdgConfigStore(JsonFileStore):
    """Per-user Linux configuration store (respects ``XDG_CONFIG_HOME``)."""

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            base = os.environ.get("XDG_CONFIG_HOME") or str(
                Path.home() / ".config"
            )
            path = Path(base) / "landoffice" / "registration.json"
        super().__init__(path)


@dataclass(frozen=True)
class RegistrationStatus:
    """Snapshot used by the shell, Settings, and tests."""

    enabled: bool
    registered: bool
    method: str | None = None
    unlocked_at: str | None = None
    app_version: str | None = None


# ---------------------------------------------------------------------------
# Key generation and verification
# ---------------------------------------------------------------------------


def normalize_key(text: Any) -> str:
    """Return the canonical key form (no whitespace/dashes, upper case)."""
    if text is None:
        return ""
    # Cap pathological pastes before running the regular expression.
    value = str(text)[:KEY_LENGTH * 8]
    return re.sub(r"[\s\-]+", "", value).upper()


def _key_signature(body: str) -> str:
    """Return the lower-case HMAC signature for a key body.

    The body is signed in lower case so generation (lower-case hex) and
    validation (upper-case key text) always agree.
    """
    return hmac.new(
        _KEY_SECRET,
        f"{PRODUCT_ID}:{body.lower()}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def generate_registration_key() -> str:
    """Return a fresh, unique 1000-character registration key."""
    body = secrets.token_hex(KEY_BODY_LENGTH // 2)
    signature = _key_signature(body).upper()
    key = f"{KEY_PREFIX}{body.upper()}{signature}"
    assert len(key) == KEY_LENGTH
    return key


def validate_registration_key(text: Any) -> bool:
    """Return True only for a well-formed key bound to this application."""
    key = normalize_key(text)
    if len(key) != KEY_LENGTH or not key.startswith(KEY_PREFIX):
        return False
    body_start = len(KEY_PREFIX)
    body = key[body_start:body_start + KEY_BODY_LENGTH]
    signature = key[body_start + KEY_BODY_LENGTH:]
    if len(body) != KEY_BODY_LENGTH or len(signature) != KEY_SIGNATURE_LENGTH:
        return False
    if not all(character in "0123456789ABCDEF" for character in body):
        return False
    return hmac.compare_digest(signature, _key_signature(body).upper())


# ---------------------------------------------------------------------------
# Signed registration records
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _canonical(record: dict[str, Any]) -> bytes:
    payload = {key: value for key, value in record.items() if key != "signature"}
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _record_signature(record: dict[str, Any]) -> str:
    return hmac.new(
        _RECORD_SECRET, _canonical(record), hashlib.sha256
    ).hexdigest()


def _signed_record(**fields: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "product": PRODUCT_ID,
        "format": REGISTRATION_FORMAT,
        **fields,
    }
    record["signature"] = _record_signature(record)
    return record


def _record_is_valid(record: dict[str, Any] | None) -> bool:
    if not isinstance(record, dict):
        return False
    if record.get("product") != PRODUCT_ID:
        return False
    signature = record.get("signature")
    if not isinstance(signature, str):
        return False
    try:
        record_format = int(record.get("format", 0))
    except (TypeError, ValueError):
        return False
    if record_format < 1:
        return False
    return hmac.compare_digest(signature, _record_signature(record))


def _normalize_name(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _normalize_phone(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    # Accept the local 0300-... form as well as the international +92 form.
    if len(digits) == 11 and digits.startswith("0"):
        digits = "92" + digits[1:]
    return digits


def _normalize_email(value: Any) -> str:
    return str(value or "").strip().casefold()


def admin_identity_matches(name: Any, phone: Any, email: Any) -> bool:
    """Return True only when all three developer details match exactly."""
    checks = (
        _normalize_name(name) == _normalize_name(ADMIN_NAME),
        _normalize_phone(phone) == _normalize_phone(ADMIN_PHONE),
        _normalize_email(email) == _normalize_email(ADMIN_EMAIL),
    )
    return all(checks)


# ---------------------------------------------------------------------------
# Storage selection
# ---------------------------------------------------------------------------


def get_default_store() -> RegistrationStore:
    """Return the OS-native store for this user.

    ``LANDOFFICE_REGISTRATION_FILE`` overrides it with a JSON file, which is
    useful for tests and for a portable copy that cannot use the registry.
    """
    override = (os.environ.get("LANDOFFICE_REGISTRATION_FILE") or "").strip()
    if override:
        return JsonFileStore(override)
    if sys.platform.startswith("win"):
        return WindowsRegistryStore()
    if sys.platform == "darwin":
        return MacPreferencesStore()
    return XdgConfigStore()


def describe_storage() -> str:
    """Return a human-readable location for the registration record."""
    if (os.environ.get("LANDOFFICE_REGISTRATION_FILE") or "").strip():
        return "the configured registration file"
    if sys.platform.startswith("win"):
        return (
            "the Windows registry "
            r"(HKEY_CURRENT_USER\Software\LandOffice\Registration)"
        )
    if sys.platform == "darwin":
        return "~/Library/Preferences/com.landoffice.registration.plist"
    return "$XDG_CONFIG_HOME/landoffice/registration.json"


def _verified_record(
    store: RegistrationStore | None = None,
) -> dict[str, Any] | None:
    backend = store or get_default_store()
    try:
        record = backend.read()
    except Exception:  # A damaged store must simply keep the app locked.
        logger.exception("Could not read the registration record.")
        return None
    return record if _record_is_valid(record) else None


# ---------------------------------------------------------------------------
# Public registration API
# ---------------------------------------------------------------------------


def get_status(store: RegistrationStore | None = None) -> RegistrationStatus:
    if not security_enabled():
        return RegistrationStatus(
            enabled=False,
            registered=True,
            method="disabled",
            app_version=APP_VERSION,
        )
    record = _verified_record(store)
    if record is None:
        return RegistrationStatus(enabled=True, registered=False)
    return RegistrationStatus(
        enabled=True,
        registered=True,
        method=str(record.get("method") or "key"),
        unlocked_at=record.get("unlocked_at"),
        app_version=record.get("app_version"),
    )


def is_registered(store: RegistrationStore | None = None) -> bool:
    return get_status(store).registered


def unlock_with_key(
    text: Any, store: RegistrationStore | None = None
) -> tuple[bool, str]:
    """Validate a pasted key and store the signed registration record."""
    if not security_enabled():
        return True, "This build has no registration lock."
    key = normalize_key(text)
    if not key:
        return False, "Paste the registration key first."
    if not validate_registration_key(key):
        return False, "That registration key is not valid for this application."
    record = _signed_record(
        method="key",
        unlocked_at=_now(),
        app_version=APP_VERSION,
        key_hash=hashlib.sha256(key.encode("ascii")).hexdigest(),
    )
    try:
        (store or get_default_store()).write(record)
    except Exception as exc:
        logger.exception("Could not store the key registration.")
        return False, f"The registration could not be saved: {exc}"
    return True, "This copy of LandOffice is now registered."


def unlock_with_admin(
    name: Any,
    phone: Any,
    email: Any,
    store: RegistrationStore | None = None,
) -> tuple[bool, str]:
    """Store a registration record after checking the developer identity."""
    if not security_enabled():
        return True, "This build has no registration lock."
    if not admin_identity_matches(name, phone, email):
        return (
            False,
            "The developer name, phone number, or email did not match this "
            "application.",
        )
    identity = "|".join((
        _normalize_name(name),
        _normalize_phone(phone),
        _normalize_email(email),
    ))
    record = _signed_record(
        method="admin",
        unlocked_at=_now(),
        app_version=APP_VERSION,
        identity_hash=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
    )
    try:
        (store or get_default_store()).write(record)
    except Exception as exc:
        logger.exception("Could not store the developer registration.")
        return False, f"The registration could not be saved: {exc}"
    return True, "This copy of LandOffice is now registered."


def lock(store: RegistrationStore | None = None) -> None:
    """Remove the registration record (developer/testing helper)."""
    (store or get_default_store()).clear()


# ---------------------------------------------------------------------------
# Locked-mode schedule-import policy
# ---------------------------------------------------------------------------


def lock_import_settings() -> dict[str, Any]:
    try:
        value = get_setting(LOCK_IMPORT_SETTING_KEY, {})
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def lock_import_available() -> bool:
    """Return True when a schedule import may still run on this copy."""
    if not security_enabled() or is_registered():
        return True
    return not bool(lock_import_settings().get("used"))


def mark_lock_import_used(*, rows: int = 0) -> None:
    """Persist that the single locked-mode import has been used."""
    set_setting(
        LOCK_IMPORT_SETTING_KEY,
        {
            "used": True,
            "at": _now(),
            "rows": int(rows or 0),
            "app_version": APP_VERSION,
        },
    )


# ---------------------------------------------------------------------------
# UI change notification
# ---------------------------------------------------------------------------

_listeners: list[weakref.WeakMethod] = []


def add_listener(callback: Callable[[], None]) -> None:
    """Register a UI refresh callback fired after the lock state changes."""
    try:
        reference = weakref.WeakMethod(callback)  # type: ignore[arg-type]
    except TypeError:
        logger.warning("Registration listener is not a bound method; ignored.")
        return
    _listeners.append(reference)


def remove_listener(callback: Callable[[], None]) -> None:
    for reference in list(_listeners):
        target = reference()
        if target is None or target == callback:
            _listeners.remove(reference)


def notify_registration_changed() -> None:
    """Tell registered shell callbacks that the lock state changed."""
    alive: list[weakref.WeakMethod] = []
    for reference in list(_listeners):
        callback = reference()
        if callback is None:
            continue
        alive.append(reference)
        try:
            callback()
        except Exception:
            logger.exception("A registration UI listener failed.")
    _listeners[:] = alive


# ---------------------------------------------------------------------------
# Developer key file helper
# ---------------------------------------------------------------------------


def read_key_file(path: str | Path) -> str:
    """Return the first valid key found in a key file, or an empty string."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    for line in text.splitlines():
        candidate = normalize_key(line)
        if validate_registration_key(candidate):
            return candidate
    return ""


def ensure_key_file(
    path: str | Path | None = None,
    *,
    force: bool = False,
) -> Path:
    """Write the developer-facing key file and return its path.

    This is only called by the developer tool. The application never creates
    or reads this file, so a distributed copy does not contain the key.
    """
    target = Path(path) if path else Path(__file__).resolve().parent.parent / KEY_FILE_NAME
    if target.exists() and not force and read_key_file(target):
        return target
    key = generate_registration_key()
    header = (
        "LandOffice registration key (1000 characters)\n"
        "Keep this file private. Anyone with this key can register a copy of\n"
        "the application. The application does not read this file.\n"
        "\n"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"{header}{key}\n", encoding="utf-8")
    return target
