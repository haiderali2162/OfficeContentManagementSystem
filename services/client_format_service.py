"""Client date formatting and e-mail auto-generation helpers (v0.2.57).

Dates are stored as ISO values on the ``clients`` table. The display/input
pattern comes from the additive ``clients.format_defaults`` setting so an
office can enter ``DD-MM-YYYY`` while the database keeps a stable ISO date.

E-mail generation is deliberately simple and deterministic: a saved local-part
template such as ``{name}.{cnic_last4}`` is filled from the current form values
and combined with the saved provider/domain (for example ``gmail.com``). The
result is only a suggestion; the form keeps the e-mail field editable so the
user can replace it with a custom address.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from typing import Any

from services.settings_service import (
    CLIENT_EMAIL_PLACEHOLDERS,
    get_client_format_settings,
)


class ClientFormatError(ValueError):
    """Raised when a client date or generated e-mail cannot be formed."""


_DATE_TOKEN_LABELS = {
    "%d": "DD",
    "%m": "MM",
    "%Y": "YYYY",
    "%y": "YY",
    "%b": "Mon",
    "%B": "Month",
}


def describe_client_date_format(pattern: str | None = None) -> str:
    """Return a human-readable label such as ``DD-MM-YYYY`` for a pattern."""
    text = pattern or get_client_format_settings()["date_format"]
    described = text
    for token, label in _DATE_TOKEN_LABELS.items():
        described = described.replace(token, label)
    return described


def format_client_date(value: Any, pattern: str | None = None) -> str:
    """Format a date for display using the configured client date pattern."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date()
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return ""
        try:
            value = datetime.fromisoformat(text).date()
        except ValueError:
            # Already free text (for example a legacy value); show it unchanged.
            return text
    if not isinstance(value, date):
        return str(value)
    text = pattern or get_client_format_settings()["date_format"]
    try:
        return value.strftime(text)
    except (TypeError, ValueError):
        return value.isoformat()


def client_date_hint(pattern: str | None = None) -> str:
    """Return a short input hint, e.g. ``e.g. 04-12-2026``."""
    return f"e.g. {format_client_date(date.today(), pattern=pattern)}"


def parse_client_date(
    value: Any,
    label: str = "Date",
    *,
    pattern: str | None = None,
) -> date | None:
    """Parse a client date using the configured pattern (ISO always accepted)."""
    text = str(value or "").strip()
    if not text:
        return None
    configured = pattern or get_client_format_settings()["date_format"]
    candidates = [configured]
    if "%Y-%m-%d" not in candidates:
        candidates.append("%Y-%m-%d")
    for candidate in candidates:
        try:
            return datetime.strptime(text, candidate).date()
        except (TypeError, ValueError):
            continue
    # ISO timestamps and dates with a trailing time are common spreadsheet
    # values even when the office prefers another display pattern.
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        pass
    raise ClientFormatError(
        f"{label} must use {describe_client_date_format(configured)} format "
        f"({client_date_hint(configured)})."
    )


def _email_token(value: Any) -> str:
    """Lower-case a name-like value and turn it into an e-mail-safe token."""
    text = str(value or "").strip()
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().replace("@", " ")
    text = re.sub(r"[^a-z0-9]+", ".", text)
    return text.strip(".")


def _cnic_digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _sanitize_local_part(value: str) -> str:
    """Keep only characters accepted in the generated local part."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode()
    text = text.lower().replace("@", "")
    text = re.sub(r"\s+", ".", text)
    text = re.sub(r"[^a-z0-9._+-]", "", text)
    text = re.sub(r"\.{2,}", ".", text)
    return text.strip("._-+")


def generate_client_email(
    *,
    name: Any = "",
    father_name: Any = "",
    referred_by: Any = "",
    cnic: Any = "",
    template: str | None = None,
    domain: str | None = None,
) -> str:
    """Return a suggested e-mail from the saved template and form values.

    Available placeholders are listed in
    :data:`services.settings_service.CLIENT_EMAIL_PLACEHOLDERS`; fixed text in
    the template is kept and sanitized into the local part. The provider/domain
    is validated when saved, so it is only re-checked here for direct callers.
    """
    settings = get_client_format_settings()
    local_template = (
        template if template is not None else settings["email_template"]
    )
    email_domain = (
        domain if domain is not None else settings["email_domain"]
    )
    digits = _cnic_digits(cnic)
    values = {
        "name": _email_token(name),
        "father_name": _email_token(father_name),
        "referred_by": _email_token(referred_by),
        "cnic": digits,
        "cnic_first5": digits[:5],
        "cnic_last6": digits[-6:],
        "cnic_last4": digits[-4:],
        "cnic_last3": digits[-3:],
    }
    try:
        rendered = str(local_template).format_map(values)
    except (KeyError, ValueError, IndexError) as exc:
        raise ClientFormatError(
            "The saved email template could not be filled. Use only: "
            + ", ".join(f"{{{name}}}" for name in CLIENT_EMAIL_PLACEHOLDERS)
            + "."
        ) from exc
    local_part = _sanitize_local_part(rendered)
    if not local_part:
        raise ClientFormatError(
            "Enter a client name or CNIC before generating an email."
        )
    domain_text = str(email_domain or "").strip().lstrip("@").lower()
    email = f"{local_part}@{domain_text}"
    if not re.fullmatch(r"[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
        raise ClientFormatError(
            "The generated email is not valid. Check the name/CNIC and the "
            "saved email template and domain."
        )
    return email
