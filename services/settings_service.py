"""Persistent key/value application settings.

Preferences are stored in the additive ``app_settings`` table as JSON text so
new page/tab options can be added without another schema change. Reads are
defensive: a missing table (for example in a very old database) or malformed
value falls back to the caller's default instead of breaking a page.

Two DC/FBR rate-card preference groups live here:

* ``CARD_APPEARANCE_KEY`` — heading template and colours (see
  :func:`get_card_appearance`).
* ``CARD_FIELDS_KEY`` — which body fields are shown on each card and optional
  formula lines that compute derived values from the schedule row (see
  :func:`get_card_fields`).

Version history: v0.2.26 stored only import/export and rate-card preferences.
v0.2.27 adds :func:`reveal_directory`, a validated cross-platform way for
Settings buttons to open the backup and log folders in the file manager.
v0.2.28 adds ``valuation.estimate_naming`` (strict task-number mode, automatic
task-number fallback, and token-based estimate names). v0.2.29 keeps that key
but replaces the hard-coded client requirement with a configurable
``required_identity_fields`` list (task no., waseeka name, registry area,
client). v0.2.30 adds ``warnings.settings`` (app-wide setup warning toggles,
suppressed codes, and severity choice). v0.2.31 adds ``clients.copy_fields``
(one-click copy buttons shown on FBR Clients cards). v0.2.32 adds
``clients.atl_psid_archive`` (ATL PSID expiry, archive retention, and the
last cleanup timestamp). All groups use the existing ``app_settings`` JSON
table; no new settings table or column is involved.
"""

from __future__ import annotations

import ast
import json
import operator as operator_module
import os
import re
import subprocess
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from string import Formatter
from typing import Any

from sqlalchemy import select

from core.database import SessionLocal
from core.models import DC_RATE_UNIT_LABELS
from core.models import AppSetting


CADASTRAL_STORAGE_KEY = "dc_rates.cadastral_storage"
CADASTRAL_STORAGE_MODES = ("ranges", "individual")
# Individual storage is the default (developer request): collective/range
# values in one record can lead to wrong search and valuation results.
# Keeping ranges is still possible but warned about in the import dialog.
DEFAULT_CADASTRAL_STORAGE = "individual"

FILE_LOCATION_KEY = "files.default_location"

# v0.2.30: one additive app_settings key controls the app-wide setup warning
# system. Stable codes are used for suppression so wording changes cannot
# accidentally re-enable a warning the user deliberately ignored.
SETUP_WARNINGS_KEY = "warnings.settings"
SETUP_WARNING_CHECK_LABELS = {
    "database": "Database read checks",
    "clients": "Missing clients",
    "dc_rates": "Missing DC schedule rates",
    "fbr_rates": "Missing FBR schedule rates",
    "tax_rules": "Missing tax and fee rules",
    "registry_formulas": "Missing registry fee formulas",
    "default_folder": "Missing default export folder",
    "backups": "Backup readiness",
    "verification": "Unverified rates, rules, and formulas",
}
SETUP_WARNING_CODES = frozenset({
    "database_read_failed",
    "no_clients",
    "no_dc_rates",
    "no_fbr_rates",
    "no_tax_rules",
    "no_registry_formulas",
    "no_default_folder",
    "backups_disabled",
    "backup_folder_missing",
    "unverified_dc_rates",
    "unverified_tax_rules",
    "unverified_registry_formulas",
})
DEFAULT_SETUP_WARNING_SETTINGS = {
    "enabled": True,
    "show_info": True,
    "checks": {key: True for key in SETUP_WARNING_CHECK_LABELS},
    "ignored_codes": [],
}

# v0.2.31: FBR Clients used to hard-code CNIC/address/password copy buttons.
# The selected built-in fields now come from this additive setting; email and
# phone are enabled by default because they were the most requested additions.
# User-defined custom client columns are intentionally excluded: they have no
# stable identity and are managed separately on the FBR Clients page.
CLIENT_COPY_FIELDS_KEY = "clients.copy_fields"
CLIENT_COPY_FIELD_LABELS = {
    "name": "Client name",
    "father_name": "Father / husband name",
    "cnic": "CNIC",
    "ntn_number": "NTN number",
    "cnic_expiry_date": "CNIC expiry date",
    "date_of_birth": "Date of birth",
    "registration_date": "Registration date",
    "status_updated_date": "Status updated date",
    "phone_number": "Phone number",
    "email": "Email",
    "address": "Address",
    "tehsil": "Tehsil",
    "district": "District",
    "city": "City",
    "province": "Province",
    "payment_amount": "Payment amount",
    "amount_received": "Amount received",
    "current_status": "Current status",
    "referred_by": "Referred by",
    "password": "Password",
}
DEFAULT_CLIENT_COPY_FIELDS = [
    "cnic", "phone_number", "email", "address", "password",
]

# v0.2.58: FBR Clients card view mode (grid/list) persists across restart.
CLIENT_VIEW_MODE_KEY = "clients.view_mode"
CLIENT_VIEW_MODES = ("grid", "list")
DEFAULT_CLIENT_VIEW_MODE = "grid"


def get_client_view_mode() -> str:
    """Return the saved FBR Clients card view mode."""
    value = get_setting(CLIENT_VIEW_MODE_KEY, DEFAULT_CLIENT_VIEW_MODE)
    return value if value in CLIENT_VIEW_MODES else DEFAULT_CLIENT_VIEW_MODE


def set_client_view_mode(mode: str) -> str:
    """Persist the FBR Clients card view mode."""
    normalized = str(mode or "").strip().lower()
    if normalized not in CLIENT_VIEW_MODES:
        raise SettingsError("Client view mode must be 'grid' or 'list'.")
    set_setting(CLIENT_VIEW_MODE_KEY, normalized)
    return normalized

# v0.2.32: one additive app_settings key controls the optional ATL PSID
# expiry/archive workflow. Zero days means "no rule" and "keep forever",
# so an older database never starts deleting files after an upgrade.
ATL_PSID_ARCHIVE_KEY = "clients.atl_psid_archive"
DEFAULT_ATL_PSID_ARCHIVE_SETTINGS = {
    "enabled": False,
    "default_expiry_days": 0,
    "retention_days": 0,
    "last_cleanup_at": "",
}
_MAX_ATL_PSID_DAYS = 3650

CARD_APPEARANCE_KEY = "dc_rates.card_appearance"
DEFAULT_CARD_APPEARANCE = {
    # The land type (urban/rural) belongs in the heading next to the schedule
    # (developer request: cards used to show only DC/FBR).
    "heading_template": "{schedule} · {land_type} schedule · {location}",
    "background_color": "#FFFFFF",
    "border_color": "#E2E8F0",
    "heading_color": "#0F172A",
    "body_color": "#475569",
}
CARD_COLOR_FIELDS = (
    "background_color",
    "border_color",
    "heading_color",
    "body_color",
)
CARD_COLOR_LABELS = {
    "background_color": "Card background",
    "border_color": "Card border",
    "heading_color": "Heading text",
    "body_color": "Body text",
}
CARD_HEADING_FIELDS = frozenset({
    "schedule",
    "location",
    "classification",
    "property_type",
    "district",
    "tehsil",
    "mauza",
    "land_type",
    "year",
})
_MAX_HEADING_LENGTH = 200
_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?$")


class SettingsError(ValueError):
    """Raised when a setting value is not supported."""


def get_setting(key: str, default: Any = None) -> Any:
    """Return a stored setting value, or ``default`` when unavailable."""
    try:
        with SessionLocal() as session:
            row = session.scalar(
                select(AppSetting).where(AppSetting.setting_key == key)
            )
            if row is None:
                return default
            try:
                return json.loads(row.value_json)
            except (TypeError, ValueError):
                return default
    except Exception:
        # A page must remain usable even if the settings table is temporarily
        # unavailable (for example before database initialization finishes).
        return default


def set_setting(key: str, value: Any) -> None:
    """Insert or update one setting value."""
    serialized = json.dumps(value)
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(AppSetting).where(AppSetting.setting_key == key)
        )
        if row is None:
            session.add(AppSetting(setting_key=key, value_json=serialized))
        else:
            row.value_json = serialized


def get_cadastral_storage_mode() -> str:
    """Return ``ranges`` or ``individual`` for newly stored cadastral values."""
    value = get_setting(CADASTRAL_STORAGE_KEY, DEFAULT_CADASTRAL_STORAGE)
    return value if value in CADASTRAL_STORAGE_MODES else DEFAULT_CADASTRAL_STORAGE


def set_cadastral_storage_mode(mode: str) -> None:
    """Persist the cadastral storage preference for future imports/entries."""
    if mode not in CADASTRAL_STORAGE_MODES:
        raise SettingsError(
            "Cadastral storage must be 'ranges' or 'individual'."
        )
    set_setting(CADASTRAL_STORAGE_KEY, mode)


def normalize_directory_path(value: Any) -> str:
    """Validate an absolute existing folder and return its resolved path.

    An empty value intentionally clears the preference. Relative paths are
    rejected because the application's working directory can differ between
    launches and operating systems.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SettingsError("Default folder must be text.")
    value = value.strip()
    if not value:
        return ""
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise SettingsError("Default folder must be an absolute path.")
    resolved = path.resolve()
    if not resolved.exists():
        raise SettingsError("Default folder does not exist.")
    if not resolved.is_dir():
        raise SettingsError("Default folder must be a folder, not a file.")
    return str(resolved)


def reveal_directory(path: Any) -> Path:
    """Open an existing folder in the operating system's file manager.

    The caller shows any :class:`SettingsError`. Validation happens before
    launching a process so a malformed preference can never be passed to the
    shell. ``subprocess`` is used without ``shell=True`` on non-Windows
    platforms; no user data or password is included in the command.
    """
    normalized = normalize_directory_path(path)
    if not normalized:
        raise SettingsError("Choose a folder first.")
    folder = Path(normalized)
    try:
        if os.name == "nt":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except OSError as exc:
        raise SettingsError(f"Could not open the folder: {exc}") from exc
    return folder


def get_default_file_location() -> str:
    """Return the saved default import/export folder, or an empty string."""
    stored = get_setting(FILE_LOCATION_KEY, "")
    try:
        return normalize_directory_path(stored)
    except SettingsError:
        # A folder may have been moved or deleted after it was saved. Treat the
        # preference as unset rather than breaking import/export actions.
        return ""


def set_default_file_location(path: Any) -> str:
    """Validate and persist the default import/export folder.

    An empty value clears the preference so export dialogs ask for a location.
    """
    normalized = normalize_directory_path(path)
    set_setting(FILE_LOCATION_KEY, normalized)
    return normalized


def normalize_setup_warning_settings(values: Any) -> dict[str, Any]:
    """Validate and complete the v0.2.30 app-wide warning preferences.

    Unknown check names or warning codes are rejected instead of being ignored:
    a typo in Settings should be visible, not silently leave a check disabled
    forever. Codes are stored in a canonical order for stable comparisons.
    """
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise SettingsError("Warning settings must be a mapping.")

    checks_input = values.get("checks", {})
    if not isinstance(checks_input, dict):
        raise SettingsError("Warning checks must be a mapping.")
    unknown_checks = set(checks_input) - set(SETUP_WARNING_CHECK_LABELS)
    if unknown_checks:
        supported = ", ".join(sorted(SETUP_WARNING_CHECK_LABELS))
        raise SettingsError(
            f"Unsupported warning check '{sorted(unknown_checks)[0]}'. Use one of: {supported}."
        )
    checks = {
        key: bool(checks_input.get(key, DEFAULT_SETUP_WARNING_SETTINGS["checks"][key]))
        for key in SETUP_WARNING_CHECK_LABELS
    }

    codes_input = values.get("ignored_codes", [])
    if isinstance(codes_input, (str, bytes)) or not isinstance(
        codes_input, (list, tuple, set)
    ):
        raise SettingsError("Ignored warning codes must be a list.")
    seen_codes: list[str] = []
    for item in codes_input:
        code = str(item).strip()
        if code not in SETUP_WARNING_CODES:
            supported = ", ".join(sorted(SETUP_WARNING_CODES))
            raise SettingsError(
                f"Unsupported warning code '{code}'. Use one of: {supported}."
            )
        if code not in seen_codes:
            seen_codes.append(code)
    ignored_codes = sorted(seen_codes)

    return {
        "enabled": bool(values.get("enabled", DEFAULT_SETUP_WARNING_SETTINGS["enabled"])),
        "show_info": bool(
            values.get("show_info", DEFAULT_SETUP_WARNING_SETTINGS["show_info"])
        ),
        "checks": checks,
        "ignored_codes": ignored_codes,
    }


def get_setup_warning_settings() -> dict[str, Any]:
    """Return saved warning preferences with defensive defaults."""
    stored = get_setting(SETUP_WARNINGS_KEY, None)
    try:
        return normalize_setup_warning_settings(stored)
    except SettingsError:
        return {
            "enabled": DEFAULT_SETUP_WARNING_SETTINGS["enabled"],
            "show_info": DEFAULT_SETUP_WARNING_SETTINGS["show_info"],
            "checks": dict(DEFAULT_SETUP_WARNING_SETTINGS["checks"]),
            "ignored_codes": list(DEFAULT_SETUP_WARNING_SETTINGS["ignored_codes"]),
        }


def set_setup_warning_settings(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist app-wide warning preferences."""
    normalized = normalize_setup_warning_settings(values)
    set_setting(SETUP_WARNINGS_KEY, normalized)
    return normalized


def reset_setup_warning_settings() -> dict[str, Any]:
    """Restore the built-in warning preferences."""
    defaults = {
        "enabled": DEFAULT_SETUP_WARNING_SETTINGS["enabled"],
        "show_info": DEFAULT_SETUP_WARNING_SETTINGS["show_info"],
        "checks": dict(DEFAULT_SETUP_WARNING_SETTINGS["checks"]),
        "ignored_codes": list(DEFAULT_SETUP_WARNING_SETTINGS["ignored_codes"]),
    }
    set_setting(SETUP_WARNINGS_KEY, defaults)
    return defaults


def normalize_client_copy_fields(values: Any) -> list[str]:
    """Validate the v0.2.31 FBR Clients one-click copy preferences.

    The stored list is re-ordered by :data:`CLIENT_COPY_FIELD_LABELS`, so card
    buttons stay stable even if Settings saved them in a different order.
    Unknown keys are rejected instead of silently producing a missing button.
    """
    if values is None:
        values = DEFAULT_CLIENT_COPY_FIELDS
    if isinstance(values, (str, bytes)) or not isinstance(
        values, (list, tuple, set)
    ):
        raise SettingsError("Client copy fields must be a list.")
    chosen: set[str] = set()
    for item in values:
        field = str(item).strip()
        if field not in CLIENT_COPY_FIELD_LABELS:
            supported = ", ".join(sorted(CLIENT_COPY_FIELD_LABELS))
            raise SettingsError(
                f"Unsupported client copy field '{field}'. Use one of: {supported}."
            )
        chosen.add(field)
    return [key for key in CLIENT_COPY_FIELD_LABELS if key in chosen]


def get_client_copy_fields() -> list[str]:
    """Return saved copy fields, with v0.2.31 defaults for older databases."""
    stored = get_setting(CLIENT_COPY_FIELDS_KEY, None)
    try:
        return normalize_client_copy_fields(stored)
    except SettingsError:
        return list(DEFAULT_CLIENT_COPY_FIELDS)


def set_client_copy_fields(values: list[str]) -> list[str]:
    """Validate and persist the selected copy fields."""
    normalized = normalize_client_copy_fields(values)
    set_setting(CLIENT_COPY_FIELDS_KEY, normalized)
    return normalized


def reset_client_copy_fields() -> list[str]:
    """Restore the built-in CNIC/phone/email/address/password buttons."""
    defaults = list(DEFAULT_CLIENT_COPY_FIELDS)
    set_setting(CLIENT_COPY_FIELDS_KEY, defaults)
    return defaults


# v0.2.57: FBR Client date entry/display format and the email auto-generation
# template. Both are additive ``app_settings`` values; stored dates remain ISO
# so changing the display format never rewrites existing client rows.
CLIENT_FORMAT_KEY = "clients.format_defaults"
CLIENT_DATE_FORMAT_PRESETS = {
    "YYYY-MM-DD (2026-12-04)": "%Y-%m-%d",
    "DD-MM-YYYY (04-12-2026)": "%d-%m-%Y",
    "DD/MM/YYYY (04/12/2026)": "%d/%m/%Y",
    "MM/DD/YYYY (12/04/2026)": "%m/%d/%Y",
    "DD.MM.YYYY (04.12.2026)": "%d.%m.%Y",
    "DD-Mon-YYYY (04-Dec-2026)": "%d-%b-%Y",
}
CLIENT_EMAIL_PLACEHOLDERS = (
    "name",
    "father_name",
    "referred_by",
    "cnic",
    "cnic_first5",
    "cnic_last6",
    "cnic_last4",
    "cnic_last3",
)
CLIENT_EMAIL_PROVIDERS = (
    "gmail.com",
    "yopmail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
)
DEFAULT_CLIENT_FORMAT_SETTINGS = {
    "date_format": "%Y-%m-%d",
    "email_template": "{name}.{cnic_last4}",
    "email_domain": "gmail.com",
}
_ALLOWED_CLIENT_DATE_DIRECTIVES = frozenset("dmyYbB")


def _normalize_client_date_format(value: Any) -> str:
    """Validate a custom strftime/strptime pattern for client dates."""
    text = str(value or "").strip()
    if not text:
        raise SettingsError("Client date format cannot be empty.")
    directives = re.findall(r"%(.)", text)
    unsupported = [
        token for token in directives
        if token not in _ALLOWED_CLIENT_DATE_DIRECTIVES
    ]
    if unsupported:
        raise SettingsError(
            "Client date format supports only %d, %m, %Y, %y, %b, and %B "
            "tokens."
        )
    month_tokens = text.count("%m") + text.count("%b") + text.count("%B")
    if (
        text.count("%d") != 1
        or month_tokens != 1
        or (text.count("%Y") + text.count("%y")) != 1
    ):
        raise SettingsError(
            "Client date format must contain one day, one month, and one "
            "year token."
        )
    try:
        sample = datetime.now().strftime(text)
        datetime.strptime(sample, text)
    except (TypeError, ValueError) as exc:
        raise SettingsError(
            f"Client date format is not valid: {exc}"
        ) from exc
    return text


def _normalize_client_email_template(value: Any) -> str:
    """Validate the local-part template used by the email generator."""
    text = str(value or "").strip()
    if not text:
        raise SettingsError("Email template cannot be empty.")
    if "@" in text:
        raise SettingsError(
            "Enter only the part before @ in the template; set the domain "
            "separately."
        )
    try:
        parsed = list(Formatter().parse(text))
    except ValueError as exc:
        raise SettingsError("Email template has unmatched braces.") from exc
    fields: list[str] = []
    for _, field, format_spec, conversion in parsed:
        if format_spec or conversion:
            raise SettingsError(
                "Use plain {name}-style placeholders in the email template."
            )
        if field:
            fields.append(field)
    unknown = sorted(set(fields) - set(CLIENT_EMAIL_PLACEHOLDERS))
    if unknown:
        raise SettingsError(
            "Unsupported email placeholder(s): " + ", ".join(unknown)
            + ". Use: "
            + ", ".join(f"{{{name}}}" for name in CLIENT_EMAIL_PLACEHOLDERS)
            + "."
        )
    return text


def _normalize_client_email_domain(value: Any) -> str:
    """Validate the provider/domain used after the ``@`` symbol."""
    text = str(value or "").strip().lstrip("@").lower()
    if not text:
        raise SettingsError("Email domain cannot be empty.")
    if not re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+",
        text,
    ):
        raise SettingsError(
            "Email domain must look like gmail.com or yopmail.com."
        )
    return text


def normalize_client_format_settings(values: Any) -> dict[str, str]:
    """Validate and complete the FBR Client date/email format preferences."""
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise SettingsError("Client format settings must be a mapping.")
    unknown = set(values) - set(DEFAULT_CLIENT_FORMAT_SETTINGS)
    if unknown:
        raise SettingsError(
            "Unsupported client format setting: " + ", ".join(sorted(unknown))
        )
    normalized = {
        "date_format": _normalize_client_date_format(
            values.get(
                "date_format", DEFAULT_CLIENT_FORMAT_SETTINGS["date_format"]
            )
        ),
        "email_template": _normalize_client_email_template(
            values.get(
                "email_template",
                DEFAULT_CLIENT_FORMAT_SETTINGS["email_template"],
            )
        ),
        "email_domain": _normalize_client_email_domain(
            values.get(
                "email_domain", DEFAULT_CLIENT_FORMAT_SETTINGS["email_domain"]
            )
        ),
    }
    return normalized


def get_client_format_settings() -> dict[str, str]:
    """Return saved client formats, tolerating invalid individual old values."""
    result = dict(DEFAULT_CLIENT_FORMAT_SETTINGS)
    stored = get_setting(CLIENT_FORMAT_KEY, None)
    if not isinstance(stored, dict):
        return result
    normalizers = {
        "date_format": _normalize_client_date_format,
        "email_template": _normalize_client_email_template,
        "email_domain": _normalize_client_email_domain,
    }
    for key, normalizer in normalizers.items():
        if key not in stored:
            continue
        try:
            result[key] = normalizer(stored[key])
        except SettingsError:
            # Keep the default for this one invalid field, not the whole group.
            continue
    return result


def set_client_format_settings(values: Any) -> dict[str, str]:
    """Merge, validate, and persist client date/email format preferences."""
    if not isinstance(values, dict):
        raise SettingsError("Client format settings must be a mapping.")
    unknown = set(values) - set(DEFAULT_CLIENT_FORMAT_SETTINGS)
    if unknown:
        raise SettingsError(
            "Unsupported client format setting: " + ", ".join(sorted(unknown))
        )
    merged = get_client_format_settings()
    merged.update(values)
    normalized = normalize_client_format_settings(merged)
    set_setting(CLIENT_FORMAT_KEY, normalized)
    return normalized


def reset_client_format_settings() -> dict[str, str]:
    """Restore ISO dates, the name/CNIC email template, and gmail.com."""
    defaults = dict(DEFAULT_CLIENT_FORMAT_SETTINGS)
    set_setting(CLIENT_FORMAT_KEY, defaults)
    return defaults


def _normalize_atl_psid_days(value: Any, label: str) -> int:
    """Validate a non-negative day count; zero disables that rule."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise SettingsError(f"{label} must be a whole number of days.")
    if value < 0 or value > _MAX_ATL_PSID_DAYS:
        raise SettingsError(
            f"{label} must be between 0 and {_MAX_ATL_PSID_DAYS} days."
        )
    return value


def normalize_atl_psid_archive_settings(values: Any) -> dict[str, Any]:
    """Validate and complete the v0.2.32 ATL PSID archive preferences."""
    if values is None:
        values = DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    if not isinstance(values, dict):
        raise SettingsError("ATL PSID archive settings must be a mapping.")

    unknown = set(values) - set(DEFAULT_ATL_PSID_ARCHIVE_SETTINGS)
    if unknown:
        raise SettingsError(
            "Unsupported ATL PSID archive setting: " + ", ".join(sorted(unknown))
        )

    enabled = values.get(
        "enabled", DEFAULT_ATL_PSID_ARCHIVE_SETTINGS["enabled"]
    )
    if not isinstance(enabled, bool):
        raise SettingsError("ATL PSID automatic cleanup must be on or off.")

    last_cleanup_at = values.get("last_cleanup_at", "")
    if last_cleanup_at is None:
        last_cleanup_at = ""
    if not isinstance(last_cleanup_at, str):
        raise SettingsError("The last cleanup timestamp must be text.")

    return {
        "enabled": enabled,
        "default_expiry_days": _normalize_atl_psid_days(
            values.get(
                "default_expiry_days",
                DEFAULT_ATL_PSID_ARCHIVE_SETTINGS["default_expiry_days"],
            ),
            "Default expiry",
        ),
        "retention_days": _normalize_atl_psid_days(
            values.get(
                "retention_days",
                DEFAULT_ATL_PSID_ARCHIVE_SETTINGS["retention_days"],
            ),
            "Archive retention",
        ),
        "last_cleanup_at": last_cleanup_at,
    }


def get_atl_psid_archive_settings() -> dict[str, Any]:
    """Return saved ATL PSID archive settings with safe defaults."""
    stored = get_setting(ATL_PSID_ARCHIVE_KEY, None)
    try:
        return normalize_atl_psid_archive_settings(stored)
    except SettingsError:
        return dict(DEFAULT_ATL_PSID_ARCHIVE_SETTINGS)


def set_atl_psid_archive_settings(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist ATL PSID archive settings, keeping cleanup time."""
    normalized = normalize_atl_psid_archive_settings(values)
    stored = get_setting(ATL_PSID_ARCHIVE_KEY, None)
    if isinstance(stored, dict) and isinstance(
        stored.get("last_cleanup_at"), str
    ):
        normalized["last_cleanup_at"] = stored["last_cleanup_at"]
    set_setting(ATL_PSID_ARCHIVE_KEY, normalized)
    return normalized


def reset_atl_psid_archive_settings() -> dict[str, Any]:
    """Restore the non-destructive ATL PSID archive defaults."""
    defaults = dict(DEFAULT_ATL_PSID_ARCHIVE_SETTINGS)
    set_setting(ATL_PSID_ARCHIVE_KEY, defaults)
    return defaults


def record_atl_psid_cleanup(timestamp: str) -> dict[str, Any]:
    """Store the last automatic cleanup time without changing user choices."""
    settings = get_atl_psid_archive_settings()
    settings["last_cleanup_at"] = str(timestamp)
    set_setting(ATL_PSID_ARCHIVE_KEY, settings)
    return settings


def _normalize_heading_template(template: Any) -> str:
    """Validate a card heading template and return its trimmed form.

    Only simple ``{name}`` placeholders from :data:`CARD_HEADING_FIELDS` are
    supported. Rejecting format specifications and attribute/index access keeps
    the value safe to apply to every rendered card and gives the settings page
    a precise error to show the user.
    """
    if not isinstance(template, str):
        raise SettingsError("Card heading template must be text.")
    template = template.strip()
    if not template:
        raise SettingsError("Card heading template cannot be empty.")
    if len(template) > _MAX_HEADING_LENGTH:
        raise SettingsError(
            f"Card heading template must be at most {_MAX_HEADING_LENGTH} characters."
        )
    try:
        parsed = list(Formatter().parse(template))
    except ValueError as exc:
        raise SettingsError(
            "Card heading template has an unmatched '{' or '}'."
        ) from exc
    for _literal, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if (
            field_name not in CARD_HEADING_FIELDS
            or format_spec
            or conversion
            or "." in field_name
            or "[" in field_name
        ):
            supported = ", ".join(
                f"{{{name}}}" for name in sorted(CARD_HEADING_FIELDS)
            )
            raise SettingsError(
                f"Unsupported placeholder '{{{field_name}}}'. "
                f"Use one of: {supported}."
            )
    # Land type upgrade: headings saved before the land type existed show the
    # schedule's urban/rural kind next to DC/FBR (developer request).
    if "{land_type}" not in template:
        template = template.replace("{schedule}", "{schedule} · {land_type}", 1)
    return template


def _normalize_color(value: Any, field_name: str) -> str:
    """Return an upper-case ``#RRGGBB``/``#RRGGBBAA`` colour value."""
    if not isinstance(value, str):
        raise SettingsError(
            f"{CARD_COLOR_LABELS[field_name]} must be a hex colour."
        )
    value = value.strip()
    if not _HEX_COLOR.fullmatch(value):
        raise SettingsError(
            f"{CARD_COLOR_LABELS[field_name]} must be a hex colour "
            "such as #FFFFFF."
        )
    return value.upper()


def normalize_card_appearance(values: dict[str, Any] | None) -> dict[str, str]:
    """Validate and merge card appearance values with the defaults.

    Partial dictionaries are accepted so callers can update one option without
    restating the rest. Unknown keys are ignored deliberately; stored settings
    from a newer build must not stop an older page from rendering.
    """
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise SettingsError("Card appearance must be a mapping of settings.")
    merged = dict(DEFAULT_CARD_APPEARANCE)
    for key in DEFAULT_CARD_APPEARANCE:
        if key in values:
            merged[key] = values[key]
    merged["heading_template"] = _normalize_heading_template(
        merged["heading_template"]
    )
    for field_name in CARD_COLOR_FIELDS:
        merged[field_name] = _normalize_color(merged[field_name], field_name)
    return merged


def get_card_appearance() -> dict[str, str]:
    """Return the saved card appearance, falling back field-by-field.

    A malformed stored value never stops the rates page: each unusable field is
    replaced by its default while valid fields are still honoured.
    """
    stored = get_setting(CARD_APPEARANCE_KEY, None)
    if not isinstance(stored, dict):
        return dict(DEFAULT_CARD_APPEARANCE)

    appearance = dict(DEFAULT_CARD_APPEARANCE)
    if "heading_template" in stored:
        try:
            appearance["heading_template"] = _normalize_heading_template(
                stored["heading_template"]
            )
        except SettingsError:
            pass
    for field_name in CARD_COLOR_FIELDS:
        if field_name in stored:
            try:
                appearance[field_name] = _normalize_color(
                    stored[field_name], field_name
                )
            except SettingsError:
                pass
    return appearance


def set_card_appearance(values: dict[str, Any]) -> dict[str, str]:
    """Validate and persist rate-card heading and colour preferences.

    A partial dictionary updates only the supplied fields; omitted fields keep
    their currently saved values.
    """
    if not isinstance(values, dict):
        raise SettingsError("Card appearance must be a mapping of settings.")
    merged = get_card_appearance()
    merged.update({
        key: values[key]
        for key in DEFAULT_CARD_APPEARANCE
        if key in values
    })
    appearance = normalize_card_appearance(merged)
    set_setting(CARD_APPEARANCE_KEY, appearance)
    return appearance


def reset_card_appearance() -> dict[str, str]:
    """Restore and persist the default rate-card appearance."""
    appearance = dict(DEFAULT_CARD_APPEARANCE)
    set_setting(CARD_APPEARANCE_KEY, appearance)
    return appearance


def format_card_heading(template: str, record: dict) -> str:
    """Apply a heading template to one rate record.

    ``record`` follows the dictionaries returned by the DC-rate service. An
    invalid template falls back to the default heading so a corrupted stored
    setting cannot break the rate list.
    """
    try:
        template = _normalize_heading_template(template)
    except SettingsError:
        template = DEFAULT_CARD_APPEARANCE["heading_template"]

    schedule = str(record.get("schedule_type") or "dc").upper()
    land_type = str(record.get("land_type") or "").strip()
    values = {
        "schedule": schedule,
        "land_type": land_type.title() or "Unspecified",
        "location": record.get("location_name") or "Unknown location",
        "classification": (
            record.get("classification") or record.get("property_type") or ""
        ),
        "property_type": record.get("property_type") or "",
        "district": record.get("district") or "",
        "tehsil": record.get("tehsil") or "",
        "mauza": record.get("mauza") or "",
        "year": str(record.get("published_year") or "Not supplied"),
    }
    values["land_type"] = land_type.title() or "Unspecified"
    heading = template.format_map(values)
    # FBR cards lead with their revenue circle (developer request: the card
    # used to show only "- FBR Urban" without saying which circle).
    if schedule == "FBR":
        circle = str(record.get("revenue_circle") or "").strip()
        if circle:
            heading = f"{circle} · {heading}"
    return heading


# --------------------------------------------------------------------------
# Rate-card content (chosen body fields + formula-calculated lines).
#
# Requirement source: improvements.txt item about letting the user decide what
# information appears on the schedule card, including formula-computed values
# such as a per-kanal equivalent derived from the per-marla rate.
#
# The stored shape under CARD_FIELDS_KEY is:
#     {"fields":    ["classification", "rate", ...],   # subset, order kept
#      "formulas":  [{"label": "...", "expression": "..."}, ...]}
# An EMPTY field list (the default) intentionally keeps the built-in card
# layout, so existing cards do not change until the user customises them.
# --------------------------------------------------------------------------

CARD_FIELDS_KEY = "dc_rates.card_fields"

#: Body fields the user may put on a card, in the order offered. Values are
#: read from the DC-rate record dictionaries; ``None``/empty values are
#: skipped on render so empty records do not produce stray ``Label:`` text.
CARD_BODY_FIELD_LABELS = {
    "classification": "Classification",
    "rate": "Rate (value + unit)",
    "rate_unit": "Unit",
    "floor": "Floor",
    "location_summary": "Location summary",
    "land_type": "Land type",
    "district": "District",
    "tehsil": "Tehsil",
    "qanoongoi": "Qanoongoi",
    "mauza": "Mauza",
    "committee_town": "Committee / town",
    "revenue_circle": "Revenue circle",
    "property_area": "Property area",
    "locality": "Locality",
    "hadbast_number": "Hadbast no.",
    "serial_no": "Serial no.",
    "square_no": "Square no.",
    "kila_no": "Kila no.",
    "khasra_no": "Khasra no.",
    "published_year": "Published year",
    "source_reference": "Source reference",
    "effective_from": "Effective from",
    "effective_to": "Effective to",
    "verification_status": "Verification",
}

#: Record keys usable inside formula expressions. Only plain numbers (values
#: convertible to :class:`decimal.Decimal`) make sense in arithmetic, so the
#: whitelist is deliberately small and numeric.
FORMULA_FIELDS = (
    "rate_value",
    "published_year",
    "serial_no",
    "hadbast_number",
    "structure_rate",
)

#: Guard rails for stored expressions: a card renders on every list draw, so
#: expressions stay short and few.
_MAX_FORMULA_LENGTH = 120
_MAX_FORMULA_LINES = 6
_MAX_FORMULA_LABEL_LENGTH = 60


class CardFormulaError(ValueError):
    """Raised when a card formula is not a supported numeric expression."""


def _format_formula_decimal(value: Decimal) -> str:
    """Render a formula result without exponent or trailing zeros.

    ``Decimal.normalize()`` would turn 250000 into ``2.5E+5``; the explicit
    fixed-point format keeps card text plain and readable. Display results are
    rounded to four decimal places only for the card text — the underlying
    computation always keeps full Decimal precision.
    """
    try:
        rendered = value.quantize(Decimal("0.0001"))
    except InvalidOperation:
        # Values too large for that scale (scientific presets) keep full form.
        rendered = value
    text = format(rendered, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _formula_number(record: dict, name: str) -> Decimal:
    """Convert one whitelisted record value to a Decimal for formula use."""
    value = record.get(name)
    if value is None:
        raise CardFormulaError(f"{{{name}}} is empty for this record.")
    # Values are stored as Numeric (Decimal) or text/ints; Decimal(str(value))
    # avoids constructing from a rounded float per the project's Decimal rule.
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise CardFormulaError(
            f"{{{name}}} is not a usable number ('{value}')."
        ) from exc


#: Arithmetic operators a card formula may use, mapped to their implementations.
#: Everything else (power, modulo, bitwise, comparisons, function calls) is
#: deliberately rejected so a formula can never execute general Python.
_FORMULA_BINOPS = {
    ast.Add: operator_module.add,
    ast.Sub: operator_module.sub,
    ast.Mult: operator_module.mul,
    ast.Div: operator_module.truediv,
}

#: Card formulas write placeholders in the same ``{rate_value}`` style as the
#: heading template, but to Python a brace is a set literal, so the braces are
#: stripped before parsing. Each match must be a bare well-formed field name;
#: any brace that does not belong to a placeholder is rejected afterwards.
_FORMULA_PLACEHOLDER = re.compile(r"\{([A-Za-z_]\w*)\}")


def _prepare_formula_source(expression: str) -> str:
    """Turn ``{rate_value} * 20`` into the ``rate_value * 20`` Python form.

    Stray braces (an accidental ``{速率}`` or a set literal such as
    ``{1, 2}``) raise instead of being interpreted as data, keeping the
    formula grammar small and predictable.
    """
    prepared = _FORMULA_PLACEHOLDER.sub(r"\1", expression)
    if "{" in prepared or "}" in prepared:
        raise CardFormulaError(
            "Use whole {field} placeholders — braces around calculations "
            "or anything else are not supported."
        )
    return prepared


def evaluate_card_formula(expression: str, record: dict) -> Decimal:
    """Evaluate one arithmetic card formula against a rate record.

    Only four arithmetic operations, parentheses, sign, and the whitelisted
    ``{field}`` names in :data:`FORMULA_FIELDS` are allowed. The expression is
    parsed with Python's :mod:`ast` module and every disallowed construct
    (function calls, attribute access, strings, keywords, comparisons) is
    rejected, so a formula can never execute arbitrary Python or query data.

    Args:
        expression: formula text such as ``"{rate_value} * 20"``.
        record: one DC-rate record dictionary.
    Returns:
        The computed value as a :class:`~decimal.Decimal`.
    Raises:
        CardFormulaError: for syntax errors, disallowed constructs, unknown
            field names, missing/non-numeric record values, or division by
            zero.
    """
    try:
        tree = ast.parse(_prepare_formula_source(expression), mode="eval")
    except SyntaxError as exc:
        raise CardFormulaError(
            "Formula syntax is not valid: only numbers, {field} placeholders, "
            "+ - * / and ( ) are allowed."
        ) from exc

    # Strict whitelist below: each accepted node type is listed explicitly and
    # every node that falls through raises, so unintended constructs cannot
    # pass through unnoticed.
    def _eval(node) -> Decimal:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.BinOp):
            operator_fn = _FORMULA_BINOPS.get(type(node.op))
            if operator_fn is None:
                raise CardFormulaError("Only + - * / calculations are supported.")
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise CardFormulaError("A formula divides by zero.")
            return operator_fn(left, right)
        if isinstance(node, ast.UnaryOp):
            operand = _eval(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise CardFormulaError("Only + and - signs are supported.")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(
                node.value, (int, float)
            ):
                raise CardFormulaError("Only plain numbers may appear in a formula.")
            return Decimal(str(node.value))
        if isinstance(node, ast.Name):
            if node.id not in FORMULA_FIELDS:
                supported = ", ".join(f"{{{name}}}" for name in FORMULA_FIELDS)
                raise CardFormulaError(
                    f"Unsupported placeholder {{{node.id}}}. Use one of: {supported}."
                )
            return _formula_number(record, node.id)
        raise CardFormulaError(
            "Formulas support only numbers, {field} placeholders, + - * / and ( )."
        )

    return _eval(tree.body)


def validate_card_formula(expression: Any) -> str:
    """Validate a formula without a real record and return the cleaned text.

    Every whitelisted placeholder resolves to ``Decimal("1")`` during
    validation, which proves the syntax and the field names without touching
    any data. Stored formulas are validated with this helper when saved; the
    per-record evaluation may still fail later (a missing rate value, for
    example) and the card renders ``—`` for that line.
    """
    if not isinstance(expression, str):
        raise SettingsError("A card formula must be text.")
    expression = expression.strip()
    if not expression:
        raise SettingsError("A card formula cannot be empty.")
    if len(expression) > _MAX_FORMULA_LENGTH:
        raise SettingsError(
            f"A card formula must be at most {_MAX_FORMULA_LENGTH} characters."
        )
    try:
        evaluate_card_formula(expression, {
            name: Decimal("1") for name in FORMULA_FIELDS
        })
    except CardFormulaError as exc:
        raise SettingsError(
            f"Card formula problem ({expression}): {exc}"
        ) from exc
    return expression


def normalize_card_fields(values: Any) -> dict[str, Any]:
    """Validate and complete a card-content configuration.

    Unknown field keys raise :class:`SettingsError`; duplicate fields collapse
    to their first occurrence so the remaining order stays meaningful. An
    empty configuration is the default ("keep the built-in card layout").
    """
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise SettingsError("Card content must be a mapping of settings.")
    fields_raw = values.get("fields") or []
    if not isinstance(fields_raw, (list, tuple)):
        raise SettingsError("Card fields must be a list of field names.")
    fields: list[str] = []
    for field_name in fields_raw:
        if field_name not in CARD_BODY_FIELD_LABELS:
            supported = ", ".join(sorted(CARD_BODY_FIELD_LABELS))
            raise SettingsError(
                f"Unsupported card field '{field_name}'. Use one of: {supported}."
            )
        if field_name not in fields:
            fields.append(field_name)
    formulas_raw = values.get("formulas") or []
    if not isinstance(formulas_raw, (list, tuple)):
        raise SettingsError("Card formulas must be a list of formula lines.")
    if len(formulas_raw) > _MAX_FORMULA_LINES:
        raise SettingsError(
            f"Use at most {_MAX_FORMULA_LINES} formula lines per card."
        )
    formulas = []
    for formula_raw in formulas_raw:
        if not isinstance(formula_raw, dict):
            raise SettingsError("Each formula line needs a label and expression.")
        label = formula_raw.get("label")
        if not isinstance(label, str) or not label.strip():
            raise SettingsError("Every formula line needs a label.")
        label = label.strip()
        if len(label) > _MAX_FORMULA_LABEL_LENGTH:
            raise SettingsError(
                f"Formula labels must be at most {_MAX_FORMULA_LABEL_LENGTH} characters."
            )
        formulas.append({
            "label": label,
            "expression": validate_card_formula(formula_raw.get("expression")),
        })
    return {"fields": fields, "formulas": formulas}


def get_card_fields() -> dict[str, Any]:
    """Return the saved card-content configuration, falling back safely.

    A stored config from a newer build or one malformed entry never breaks the
    rates page: unusable parts are replaced by the default (which renders the
    built-in card layout), while valid parts are still honoured.
    """
    stored = get_setting(CARD_FIELDS_KEY, None)
    try:
        return normalize_card_fields(stored)
    except SettingsError:
        return {"fields": [], "formulas": []}


def set_card_fields(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist the card-content configuration."""
    normalized = normalize_card_fields(values)
    set_setting(CARD_FIELDS_KEY, normalized)
    return normalized


def reset_card_fields() -> dict[str, Any]:
    """Restore the built-in card layout (empty field and formula lists)."""
    normalized = {"fields": [], "formulas": []}
    set_setting(CARD_FIELDS_KEY, normalized)
    return normalized


def _card_field_value(field_name: str, record: dict) -> str:
    """Format one chosen body field for a card; empty values are skipped.

    The special keys ``rate``/``rate_unit``/``location_summary`` reproduce the
    pieces of the built-in card so a custom card can keep (or drop) each part
    deliberately.
    """
    if field_name == "rate":
        value = record.get("rate_value")
        unit = record.get("rate_unit")
        if value is None:
            return ""
        return (
            f"{value} {DC_RATE_UNIT_LABELS.get(unit, unit)}"
            if unit in DC_RATE_UNIT_LABELS
            else str(value)
        )
    if field_name == "rate_unit":
        unit = record.get("rate_unit") or ""
        return DC_RATE_UNIT_LABELS.get(unit, str(unit))
    if field_name == "location_summary":
        # Same administrative pieces the built-in card shows: land type,
        # district, tehsil, committee/town, revenue circle, and Mauza.
        return " / ".join(
            str(part) for part in (
                record.get("land_type"),
                record.get("district"),
                record.get("tehsil"),
                record.get("committee_town"),
                record.get("revenue_circle"),
                record.get("mauza"),
            ) if part
        )
    if field_name == "land_type":
        # Human-readable kind on the card: Urban / Rural (developer request).
        return str(record.get("land_type") or "").strip().title()
    if field_name in {"effective_from", "effective_to"}:
        value = record.get(field_name)
        return value.isoformat() if value else ""
    if field_name == "verification_status":
        return str(record.get("verification_status") or "").strip()
    value = record.get(field_name)
    return str(value).strip() if value is not None and str(value).strip() else ""


def format_card_body_lines(record: dict, config: dict | None = None) -> list[str]:
    """Build the custom body lines for one rate card.

    Selected content fields (in the saved order) form one wrapped line of
    ``Label: value`` segments; each formula line follows as
    ``<label>: <computed value>``. A formula that cannot be evaluated for the
    record renders as ``label: —`` so the card stays honest without failing.

    An empty configuration returns ``[]`` and the caller falls back to the
    built-in card layout, which keeps existing cards unchanged.
    """
    config = config or get_card_fields()
    lines: list[str] = []
    segments = []
    for field_name in config.get("fields", []):
        value = _card_field_value(field_name, record)
        if value:
            segments.append(
                f"{CARD_BODY_FIELD_LABELS[field_name]}: {value}"
            )
    if segments:
        lines.append(" · ".join(segments))
    for formula in config.get("formulas", []):
        try:
            value = _format_formula_decimal(
                evaluate_card_formula(formula["expression"], record)
            )
        except CardFormulaError:
            # A record without a numeric value (legacy import row, for
            # example) must not break the card; show the gap honestly.
            value = "—"
        lines.append(f"{formula['label']}: {value}")
    return lines


# --------------------------------------------------------------------------
# Valuation result table templates and PDF/print report options.
#
# Both groups live in the additive app_settings table. An older database simply
# falls back to the defaults below; no migration or invented fee data is added.
# --------------------------------------------------------------------------

VALUATION_TABLE_TEMPLATE_KEY = "valuation.table_template"

#: Preset styles for the on-screen fee-comparison table and PDF tables. Each
#: value is applied verbatim by the UI/report renderers after the id/label are
#: removed, so only supported colour/font keys are stored.
VALUATION_TABLE_TEMPLATES = {
    "classic": {
        "label": "Classic blue",
        "header_bg": "#1F4E78",
        "header_text": "#FFFFFF",
        "row_even": "#F8FAFC",
        "row_odd": "#FFFFFF",
        "total_bg": "#E2E8F0",
        "border_color": "#CBD5E1",
        "text_color": "#1E293B",
        "positive_color": "#B45309",
        "font_size": 11,
        "compact": False,
    },
    "mint": {
        "label": "Fresh green",
        "header_bg": "#0F766E",
        "header_text": "#FFFFFF",
        "row_even": "#ECFDF5",
        "row_odd": "#FFFFFF",
        "total_bg": "#D1FAE5",
        "border_color": "#A7F3D0",
        "text_color": "#064E3B",
        "positive_color": "#B45309",
        "font_size": 11,
        "compact": False,
    },
    "slate": {
        "label": "Slate professional",
        "header_bg": "#334155",
        "header_text": "#FFFFFF",
        "row_even": "#F1F5F9",
        "row_odd": "#FFFFFF",
        "total_bg": "#E2E8F0",
        "border_color": "#CBD5E1",
        "text_color": "#0F172A",
        "positive_color": "#9A3412",
        "font_size": 11,
        "compact": False,
    },
    "contrast": {
        "label": "High contrast",
        "header_bg": "#0F172A",
        "header_text": "#FFFFFF",
        "row_even": "#E2E8F0",
        "row_odd": "#FFFFFF",
        "total_bg": "#CBD5E1",
        "border_color": "#475569",
        "text_color": "#000000",
        "positive_color": "#991B1B",
        "font_size": 12,
        "compact": False,
    },
    "compact": {
        "label": "Compact grid",
        "header_bg": "#475569",
        "header_text": "#FFFFFF",
        "row_even": "#F8FAFC",
        "row_odd": "#FFFFFF",
        "total_bg": "#E2E8F0",
        "border_color": "#CBD5E1",
        "text_color": "#334155",
        "positive_color": "#B45309",
        "font_size": 9,
        "compact": True,
    },
}
DEFAULT_VALUATION_TABLE_TEMPLATE = "classic"


def get_valuation_table_template() -> dict[str, Any]:
    """Return the saved table template with its resolved style values."""
    stored = get_setting(VALUATION_TABLE_TEMPLATE_KEY, None)
    name = stored if stored in VALUATION_TABLE_TEMPLATES else DEFAULT_VALUATION_TABLE_TEMPLATE
    return {**VALUATION_TABLE_TEMPLATES[name], "id": name}


def set_valuation_table_template(name: Any) -> dict[str, Any]:
    """Persist one of :data:`VALUATION_TABLE_TEMPLATES` by id."""
    if name not in VALUATION_TABLE_TEMPLATES:
        supported = ", ".join(sorted(VALUATION_TABLE_TEMPLATES))
        raise SettingsError(
            f"Unsupported table template '{name}'. Use one of: {supported}."
        )
    set_setting(VALUATION_TABLE_TEMPLATE_KEY, name)
    return get_valuation_table_template()


def reset_valuation_table_template() -> dict[str, Any]:
    """Restore the default valuation table template."""
    set_setting(VALUATION_TABLE_TEMPLATE_KEY, DEFAULT_VALUATION_TABLE_TEMPLATE)
    return get_valuation_table_template()


VALUATION_REPORT_KEY = "valuation.report_options"

#: Selectable PDF/print sections. The title, task number, and generated time
#: always remain part of the report header.
REPORT_SECTION_LABELS = {
    "property_details": "Property & valuation details",
    "charges": "Itemized taxes and fees",
    "fee_comparison": "Fee comparison",
    "explanation": "Calculation explanation",
    "warnings": "Warnings",
}

#: Itemized-charge columns, in the order offered and printed.
REPORT_CHARGE_COLUMN_LABELS = {
    "charge": "Charge",
    "category": "Category",
    "payer": "Payer",
    "party": "Party",
    "method": "Method",
    "base": "Base",
    "rate": "Rate",
    "amount": "Amount",
    "currency": "Currency",
    "source": "Source",
    "effective_dates": "Effective dates",
    "verification": "Verification",
}

#: Fee-comparison columns. ``charge`` is shared by both tables so a saved
#: choice works consistently in both places.
REPORT_COMPARISON_COLUMN_LABELS = {
    "charge": "Charge",
    "calculated": "On calculated valuation",
    "written": "On written value",
    "difference": "Difference (deficient)",
}

DEFAULT_VALUATION_REPORT_OPTIONS = {
    "sections": list(REPORT_SECTION_LABELS),
    "charge_columns": list(REPORT_CHARGE_COLUMN_LABELS),
    "comparison_columns": list(REPORT_COMPARISON_COLUMN_LABELS),
}


def _normalize_report_list(
    values: Any,
    allowed: dict[str, str],
    label: str,
    default: list[str],
) -> list[str]:
    """Validate an ordered subset of report sections or columns."""
    raw = default if values is None else values
    if not isinstance(raw, (list, tuple)):
        raise SettingsError(f"{label} must be a list.")
    result: list[str] = []
    for item in raw:
        if item not in allowed:
            supported = ", ".join(sorted(allowed))
            raise SettingsError(
                f"Unsupported {label[:-1]} '{item}'. Use one of: {supported}."
            )
        if item not in result:
            result.append(item)
    if not result:
        raise SettingsError(f"Select at least one {label[:-1]}.")
    return result


def normalize_valuation_report_options(values: Any) -> dict[str, Any]:
    """Validate and complete a PDF/print preference configuration."""
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise SettingsError("Valuation report options must be a mapping.")
    return {
        "sections": _normalize_report_list(
            values.get("sections"), REPORT_SECTION_LABELS, "sections",
            DEFAULT_VALUATION_REPORT_OPTIONS["sections"],
        ),
        "charge_columns": _normalize_report_list(
            values.get("charge_columns"), REPORT_CHARGE_COLUMN_LABELS,
            "charge_columns", DEFAULT_VALUATION_REPORT_OPTIONS["charge_columns"],
        ),
        "comparison_columns": _normalize_report_list(
            values.get("comparison_columns"), REPORT_COMPARISON_COLUMN_LABELS,
            "comparison_columns", DEFAULT_VALUATION_REPORT_OPTIONS["comparison_columns"],
        ),
    }


def get_valuation_report_options() -> dict[str, Any]:
    """Return saved PDF/print options, falling back field-by-field."""
    stored = get_setting(VALUATION_REPORT_KEY, None)
    if not isinstance(stored, dict):
        return {key: list(value) for key, value in DEFAULT_VALUATION_REPORT_OPTIONS.items()}
    result: dict[str, Any] = {}
    for key, allowed, label in (
        ("sections", REPORT_SECTION_LABELS, "sections"),
        ("charge_columns", REPORT_CHARGE_COLUMN_LABELS, "charge_columns"),
        ("comparison_columns", REPORT_COMPARISON_COLUMN_LABELS, "comparison_columns"),
    ):
        try:
            result[key] = _normalize_report_list(
                stored.get(key), allowed, label,
                DEFAULT_VALUATION_REPORT_OPTIONS[key],
            )
        except SettingsError:
            result[key] = list(DEFAULT_VALUATION_REPORT_OPTIONS[key])
    return result


def set_valuation_report_options(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist PDF/print sections and columns."""
    normalized = normalize_valuation_report_options(values)
    set_setting(VALUATION_REPORT_KEY, normalized)
    return normalized


def reset_valuation_report_options() -> dict[str, Any]:
    """Restore all PDF/print sections and columns."""
    normalized = {
        key: list(value) for key, value in DEFAULT_VALUATION_REPORT_OPTIONS.items()
    }
    set_setting(VALUATION_REPORT_KEY, normalized)
    return normalized


# --------------------------------------------------------------------------
# Estimate identity / naming preferences (v0.2.28, extended v0.2.29).
#
# v0.2.26 saved task numbers only inside ``input_snapshot_json`` and offered
# no naming choice. The user could forget the task number and every estimate
# looked the same in history/export filenames. v0.2.27 added error logging but
# did not touch estimate data. v0.2.28 adds one additive ``app_settings`` key
# with a strict reporting switch, an auto-task fallback, and a token template
# so an estimate can be named by task number, date, time, custom text, or any
# supported combination.
#
# v0.2.29 fixes the report from developer testing: v0.2.28's save service
# required a linked client even though the calculator's client box was hidden
# in the collapsed advanced panel. The client link is now optional by default.
# ``required_identity_fields`` lets the user require any combination of the
# four identity fields, and the client selector is visible in the main form.
# No fee/tax rule is affected by these preferences.
# --------------------------------------------------------------------------

VALUATION_NAMING_KEY = "valuation.estimate_naming"

#: Named starting points shown in Settings. The template remains editable so
#: the user is not limited to these presets.
ESTIMATE_NAME_PRESETS = {
    "task_date_time": {
        "label": "Task no + date + time",
        "template": "{task_no}_{date}_{time}",
    },
    "task_date": {
        "label": "Task no + date",
        "template": "{task_no}_{date}",
    },
    "task_only": {
        "label": "Task no only",
        "template": "{task_no}",
    },
    "waseeka_task_date": {
        "label": "Waseeka + task no + date",
        "template": "{waseeka}_{task_no}_{date}",
    },
    "date_time": {
        "label": "Date + time",
        "template": "{date}_{time}",
    },
    "custom_date_time": {
        "label": "Custom text + date + time",
        "template": "{custom}_{date}_{time}",
    },
    "custom_task_date": {
        "label": "Custom text + task no + date",
        "template": "{custom}_{task_no}_{date}",
    },
}

#: Identity fields that may be required before an estimate is saved (v0.2.29).
#: Keys are deliberately storage keys, not translated labels, so old settings
#: remain readable even if the UI wording changes.
ESTIMATE_REQUIRED_IDENTITY_FIELDS = {
    "task_no": "Task number",
    "waseeka_name": "Waseeka name",
    "registry_area": "Registry area",
    "client": "Client record",
}

#: Default required fields from the developer's v0.2.29 decision: task number
#: and waseeka name are enough; registry area and client stay optional.
DEFAULT_REQUIRED_IDENTITY_FIELDS = ("task_no", "waseeka_name")

DEFAULT_ESTIMATE_NAMING = {
    # v0.2.28: strict mode required a task number. v0.2.29: strict mode now
    # enforces the selected identity fields; auto task numbers still satisfy
    # the task-number requirement when the field is left blank.
    "strict_mode": True,
    "auto_task_no": True,
    "required_identity_fields": list(DEFAULT_REQUIRED_IDENTITY_FIELDS),
    "preset": "task_date_time",
    "template": ESTIMATE_NAME_PRESETS["task_date_time"]["template"],
    "custom_text": "",
}

#: Tokens accepted in a naming template. ``waseeka`` and ``registry_area`` are
#: included because the developer asked to save and report both values.
ESTIMATE_NAME_TOKENS = {
    "task_no", "date", "time", "datetime", "custom", "waseeka", "registry_area",
}


def normalize_estimate_naming(values: Any) -> dict[str, Any]:
    """Validate and complete an estimate-naming preference dictionary."""
    if values is None:
        # No saved policy: use the v0.2.29 defaults (task no. + waseeka).
        # A stored v0.2.28 policy without the new key is handled below and
        # keeps its original task-number-only meaning.
        values = dict(DEFAULT_ESTIMATE_NAMING)
    if not isinstance(values, dict):
        raise SettingsError("Estimate naming settings must be a mapping.")

    preset = str(values.get("preset") or DEFAULT_ESTIMATE_NAMING["preset"]).strip()
    if preset not in ESTIMATE_NAME_PRESETS:
        supported = ", ".join(sorted(ESTIMATE_NAME_PRESETS))
        raise SettingsError(
            f"Unsupported estimate naming preset '{preset}'. Use one of: {supported}."
        )
    fallback_template = ESTIMATE_NAME_PRESETS[preset]["template"]
    template = str(values.get("template") or fallback_template).strip()
    if not template:
        raise SettingsError("Enter an estimate naming template.")

    used_tokens: list[str] = []
    for _literal, field, format_spec, conversion in Formatter().parse(template):
        if field is None:
            continue
        if field not in ESTIMATE_NAME_TOKENS:
            supported = ", ".join(sorted(ESTIMATE_NAME_TOKENS))
            raise SettingsError(
                f"Unknown naming token '{field}'. Use one of: {supported}."
            )
        if format_spec or conversion:
            raise SettingsError("Naming tokens do not support formatting options.")
        if field not in used_tokens:
            used_tokens.append(field)
    if not used_tokens:
        raise SettingsError(
            "Include at least one naming token such as {task_no} or {date}."
        )

    custom_text = str(values.get("custom_text") or "").strip()
    if len(custom_text) > 120:
        raise SettingsError("Custom naming text must be 120 characters or fewer.")

    # v0.2.29: an old v0.2.28 setting has no ``required_identity_fields`` key.
    # Preserve the old meaning (task number only) rather than silently adding
    # new requirements to an existing user's saved policy.
    if "required_identity_fields" in values:
        raw_fields = values["required_identity_fields"]
        if isinstance(raw_fields, (str, bytes)) or not isinstance(raw_fields, (list, tuple, set)):
            raise SettingsError(
                "Required identity fields must be a list of field names."
            )
        seen: list[str] = []
        for item in raw_fields:
            field = str(item).strip()
            if field not in ESTIMATE_REQUIRED_IDENTITY_FIELDS:
                supported = ", ".join(sorted(ESTIMATE_REQUIRED_IDENTITY_FIELDS))
                raise SettingsError(
                    f"Unsupported required identity field '{field}'. Use one of: {supported}."
                )
            if field not in seen:
                seen.append(field)
        # Keep a canonical order so Settings, validation messages, and saved
        # snapshots are deterministic regardless of JSON/UI ordering.
        required_fields = [
            field for field in ESTIMATE_REQUIRED_IDENTITY_FIELDS if field in seen
        ]
    elif bool(values.get("strict_mode", DEFAULT_ESTIMATE_NAMING["strict_mode"])):
        required_fields = ["task_no"]
    else:
        required_fields = []

    return {
        "strict_mode": bool(values.get("strict_mode", DEFAULT_ESTIMATE_NAMING["strict_mode"])),
        "auto_task_no": bool(values.get("auto_task_no", DEFAULT_ESTIMATE_NAMING["auto_task_no"])),
        "required_identity_fields": required_fields,
        "preset": preset,
        "template": template[:255],
        "custom_text": custom_text,
    }


def get_estimate_naming() -> dict[str, Any]:
    """Return saved naming preferences with defaults for invalid/old values."""
    stored = get_setting(VALUATION_NAMING_KEY, None)
    try:
        return normalize_estimate_naming(stored)
    except SettingsError:
        return {key: value for key, value in DEFAULT_ESTIMATE_NAMING.items()}


def set_estimate_naming(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist estimate-name settings."""
    normalized = normalize_estimate_naming(values)
    set_setting(VALUATION_NAMING_KEY, normalized)
    return normalized


def reset_estimate_naming() -> dict[str, Any]:
    """Restore the built-in estimate naming preferences."""
    normalized = {key: value for key, value in DEFAULT_ESTIMATE_NAMING.items()}
    set_setting(VALUATION_NAMING_KEY, normalized)
    return normalized


def format_estimate_template(template: str, values: dict[str, Any]) -> str:
    """Render a validated naming template with caller-supplied token values.

    Path separators and control characters are replaced so the rendered name
    is safe to show in history and to pass through the PDF filename sanitizer.
    """
    safe_values: dict[str, str] = {}
    for key in ESTIMATE_NAME_TOKENS:
        text = str(values.get(key) or "").strip()
        text = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", "-", text)
        safe_values[key] = re.sub(r"\s+", " ", text).strip()
    try:
        rendered = str(template).format_map(safe_values)
    except (KeyError, ValueError, IndexError) as exc:
        raise SettingsError(f"Could not render the naming template: {exc}") from exc
    rendered = re.sub(r"[-_]{2,}", lambda match: match.group(0)[:1], rendered)
    rendered = re.sub(r"\s+", " ", rendered).strip(" -_") or "estimate"
    return rendered[:255]
