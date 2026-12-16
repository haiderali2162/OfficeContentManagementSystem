"""Naqsha Jeem: manual Wanda partition plans and snapshots (NAQ-9A).

Jeem is a Patwari working form. It starts from the owners and land rows already
saved in the khewat and records how the khewat is divided into two or more
Wandas. One land parcel may be split across Wandas (for example Killa 1 becomes
1/1 and 1/2), but the split parts must add back to the original parcel.

The service stores an editable draft plan and can freeze it into a separate
snapshot. It validates, but never guesses, the following:

* each Wanda's owner ownership total must equal its land-area total;
* all Wandas together must equal the khewat totals;
* an owner's remaining ownership for each Wanda is the original Alif ownership
  minus the amount already assigned in earlier Wandas. Per-row over-limit use
  is blocked when ``enforce_ownership_limit`` is on, unless that owner row
  carries the user's explicit override;
* split parts must equal the original land row area.

No official government form content, rate, or legal rule is added.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select

from core.area_engine import (
    AreaSettings,
    LandArea,
    subtract_areas,
    sum_areas,
)
from core.database import SessionLocal
from core.models import (
    NaqshaJeemPlan,
    NaqshaJeemSnapshot,
    NaqshaJeemWanda,
    NaqshaJeemWandaLandPart,
    NaqshaJeemWandaOwner,
    utc_now,
)
from services import naqsha_font_service
from services import naqsha_pdf_service
from services import naqsha_service
from services.settings_service import get_setting, set_setting

JEEM_SETTINGS_KEY = "naqsha.jeem.settings"
JEEM_DOCUMENT_TYPE = "jeem"
JEEM_SNAPSHOT_VERSION = 2
JEEM_TITLE = "Naqsha Jeem"
MINIMUM_WANDAS = 2

# v0.2.65: the screen can show remaining areas and live totals in the same
# units as the rest of the Naqsha pages. ``kmf`` is the familiar Patwari
# Kanal-Marla-Feet notation; the other keys mirror ``naqsha_service.AREA_UNITS``.
JEEM_AREA_FORMATS = ("kmf", "marla", "square_feet", "kanal", "sarsahi")
JEEM_AREA_FORMAT_LABELS = {
    "kmf": "Kanal-Marla-Feet (K-M-F)",
    "marla": "Marla",
    "square_feet": "Square feet",
    "kanal": "Kanal",
    "sarsahi": "Sarsahi",
}
_AREA_SETTINGS = AreaSettings()

JEEM_HEADING_DEFAULTS: dict[str, dict[str, str]] = {
    "wanda_no": {"en": "Wanda no.", "ur": "وندہ نمبر"},
    "wanda_name": {"en": "Wanda name", "ur": "وندہ کا نام"},
    "owner_name": {"en": "Owner name", "ur": "مالک کا نام"},
    "ownership_area": {"en": "Ownership area", "ur": "ملکیت رقبہ"},
    "share": {"en": "Share", "ur": "حصہ"},
    "square_no": {"en": "Square no.", "ur": "مربع نمبر"},
    "killa_no": {"en": "Killa no.", "ur": "کلا نمبر"},
    "part_label": {"en": "Part", "ur": "حصہ کلا"},
    "land_type": {"en": "Land type", "ur": "قسم اراضی"},
    "land_area": {"en": "Land area", "ur": "رقبہ"},
    "owner_total": {"en": "Wanda ownership total", "ur": "وندہ ملکیت کل"},
    "land_total": {"en": "Wanda land total", "ur": "وندہ رقبہ کل"},
    "difference": {"en": "Difference", "ur": "فرق"},
    "checkage": {"en": "Checkage", "ur": "چیکج"},
    "grand_owner_total": {
        "en": "All-wanda ownership", "ur": "تمام وندہ ملکیت",
    },
    "grand_land_total": {"en": "All-wanda land", "ur": "تمام وندہ رقبہ"},
    "khewat_total": {"en": "Khewat total", "ur": "کھیوٹ کل"},
    "notes": {"en": "Notes", "ur": "نوٹ"},
    # v0.2.67: explicit headings for the previous/current status blocks.
    "previous_status": {"en": "Previous status", "ur": "سابقہ حالت"},
    "current_status": {"en": "Current status", "ur": "موجودہ حالت"},
    # v0.2.76: grouped Jeem PDF captions. The previous block prints first, then
    # each Wanda's owners and assigned land.
    "previous_owners": {"en": "Previous owners", "ur": "سابقہ مالکان"},
    "previous_land": {
        "en": "Previous land details", "ur": "سابقہ اراضی کی تفصیل",
    },
    "wanda_owners": {"en": "Owners", "ur": "مالکان"},
    "wanda_land": {"en": "Assigned land", "ur": "مختص اراضی"},
}

DEFAULT_JEEM_SETTINGS = {
    # One owner may appear in more than one Wanda. The developer asked for a
    # setting/checkbox because that is not always allowed.
    "allow_multi_wanda_owners": True,
    # Restrict an owner from receiving more ownership across Wandas than the
    # owner's original Alif ownership. This is the developer's requested default.
    "enforce_ownership_limit": True,
    "heading_language": "urdu",
    "headings": JEEM_HEADING_DEFAULTS,
    # v0.2.65: display unit for remaining areas and live totals on screen.
    # Saved PDF/Excel totals keep their existing decimal-marla wording.
    "area_format": "kmf",
    # v0.2.67: whole-Wanda entry/display units. Auto-generated ownership and
    # the area boxes use ``wanda_ownership_unit``; each owner's share is shown
    # in ``wanda_share_unit``. Both are app-level settings.
    "wanda_ownership_unit": "kmf",
    "wanda_share_unit": "kmf",
    # Show the saved Alif record beside the current Wanda plan.
    "show_previous_status": True,
    # Printed/exported work uses the standard K-M-F notation unless the
    # developer explicitly selects another export unit.
    "export_area_format": "kmf",
    # v0.2.70: PDF orientation and paper size (standard or custom mm).
    **naqsha_pdf_service.DEFAULT_PDF_PAGE_SETUP,
    # v0.2.73: editable top heading and its PDF visibility.
    **naqsha_pdf_service.DEFAULT_PDF_TITLE_SETTINGS,
    # v0.2.74: PDF-only header detail visibility and text overrides.
    **naqsha_pdf_service.DEFAULT_PDF_HEADER_SETTINGS,
    # v0.2.77: saved PDF heading/table-heading/body/footer fonts and sizes.
    **naqsha_font_service.DEFAULT_PDF_FONT_SETTINGS,
    # v0.2.72: PDF-only column hiding, keyed by table group. Screen and Excel
    # output stay complete.
    "pdf_hidden_columns": {},
    # v0.2.78: all-output column hiding. Hidden columns are dropped from the
    # on-screen read-only summary tables, Excel, and the PDF. Editable Wanda
    # entry rows keep every field.
    "hidden_columns": {},
    # v0.2.69: arrangeable A/B/C/D status sections. Jeem shows the current
    # land summary (B) by default because the Wanda plan already tracks it.
    "status_layout": "row",
    "status_order": list(naqsha_service.DEFAULT_STATUS_ORDER),
    "status_positions": {
        code: list(position)
        for code, position in naqsha_service.DEFAULT_STATUS_POSITIONS.items()
    },
    "show_current_land": True,
    # v0.2.76: Jeem PDF section arrangement. ``grouped`` (the requested
    # default) prints the previous block first, then each Wanda's owners and
    # assigned land together. ``classic`` keeps the older A/B/C/D order.
    # ``auto`` direction follows the heading language (Urdu prints
    # right-to-left).
    "pdf_section_layout": "grouped",
    # v0.2.84: default direction is LTR; RTL remains available (both modes).
    "pdf_direction": "ltr",
    # Stage A plumbing: "legacy" keeps the existing output. "new" is reserved
    # for the rewritten layout (Stages B/C) and currently falls back to legacy.
    "pdf_export_mode": "legacy",
}
HEADING_LANGUAGES = ("urdu", "english", "both")
JEEM_WANDA_UNITS = naqsha_service.AREA_DISPLAY_UNITS

PDF_SECTION_LAYOUTS = {
    "grouped": "Previous block, then each Wanda",
    "classic": "Classic A/B/C/D sections",
}
DEFAULT_PDF_SECTION_LAYOUT = "grouped"
PDF_DIRECTIONS = ("auto", "ltr", "rtl")
DEFAULT_PDF_DIRECTION = "ltr"
PDF_EXPORT_MODES = ("legacy", "new")
DEFAULT_PDF_EXPORT_MODE = "legacy"

_MAX_LABEL_LENGTH = 120
_MAX_URDU_LABEL_LENGTH = 200
_MAX_WANDA_NO_LENGTH = 50
_MAX_WANDA_NAME_LENGTH = 200
_MAX_PART_LABEL_LENGTH = 50


class NaqshaJeemError(naqsha_service.NaqshaError):
    """Raised when a Jeem plan or settings entry cannot be used."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _normalize_headings(raw: Any) -> dict[str, dict[str, str]]:
    source = raw if isinstance(raw, dict) else {}
    result: dict[str, dict[str, str]] = {}
    for key, defaults in JEEM_HEADING_DEFAULTS.items():
        entry = source.get(key)
        if isinstance(entry, str):
            entry = {"en": entry, "ur": ""}
        if not isinstance(entry, dict):
            result[key] = dict(defaults)
            continue
        english = str(entry.get("en") or defaults["en"]).strip()
        urdu = str(entry.get("ur") or defaults["ur"]).strip()
        result[key] = {
            "en": english[:_MAX_LABEL_LENGTH] or defaults["en"],
            "ur": urdu[:_MAX_URDU_LABEL_LENGTH] or defaults["ur"],
        }
    return result


def normalize_jeem_settings(raw: Any = None) -> dict[str, Any]:
    """Validate Jeem settings without inventing official form labels."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_JEEM_SETTINGS
    language = str(source.get("heading_language") or defaults["heading_language"])
    if language not in HEADING_LANGUAGES:
        language = defaults["heading_language"]
    area_format = str(
        source.get("area_format") or defaults["area_format"]
    ).strip().lower()
    if area_format not in JEEM_AREA_FORMATS:
        area_format = defaults["area_format"]
    ownership_unit = str(
        source.get("wanda_ownership_unit")
        or defaults["wanda_ownership_unit"]
    ).strip().lower()
    if ownership_unit not in JEEM_WANDA_UNITS:
        ownership_unit = defaults["wanda_ownership_unit"]
    share_unit = str(
        source.get("wanda_share_unit") or defaults["wanda_share_unit"]
    ).strip().lower()
    if share_unit not in JEEM_WANDA_UNITS:
        share_unit = defaults["wanda_share_unit"]
    export_area_format = str(
        source.get("export_area_format")
        or defaults["export_area_format"]
    ).strip().lower()
    if export_area_format not in JEEM_WANDA_UNITS:
        export_area_format = defaults["export_area_format"]
    pdf_section_layout = str(
        source.get("pdf_section_layout")
        or defaults["pdf_section_layout"]
    ).strip().lower()
    if pdf_section_layout not in PDF_SECTION_LAYOUTS:
        pdf_section_layout = defaults["pdf_section_layout"]
    pdf_direction = str(
        source.get("pdf_direction") or defaults["pdf_direction"]
    ).strip().lower()
    if pdf_direction not in PDF_DIRECTIONS:
        pdf_direction = defaults["pdf_direction"]
    pdf_export_mode = str(
        source.get("pdf_export_mode") or defaults["pdf_export_mode"]
    ).strip().lower()
    if pdf_export_mode not in PDF_EXPORT_MODES:
        pdf_export_mode = defaults["pdf_export_mode"]
    status_layout = naqsha_service.normalize_status_layout(
        source, show_current_land_default=bool(
            defaults["show_current_land"]
        ),
    )
    return {
        "allow_multi_wanda_owners": _as_bool(
            source.get("allow_multi_wanda_owners"),
            bool(defaults["allow_multi_wanda_owners"]),
        ),
        "enforce_ownership_limit": _as_bool(
            source.get("enforce_ownership_limit"),
            bool(defaults["enforce_ownership_limit"]),
        ),
        "heading_language": language,
        "headings": _normalize_headings(source.get("headings")),
        "area_format": area_format,
        "wanda_ownership_unit": ownership_unit,
        "wanda_share_unit": share_unit,
        "show_previous_status": _as_bool(
            source.get("show_previous_status"),
            bool(defaults["show_previous_status"]),
        ),
        "export_area_format": export_area_format,
        **naqsha_pdf_service.normalize_pdf_page_setup(source),
        **naqsha_pdf_service.normalize_pdf_title_settings(source),
        **naqsha_pdf_service.normalize_pdf_header_settings(source),
        **naqsha_font_service.normalize_pdf_font_settings(source),
        "pdf_hidden_columns": naqsha_pdf_service.normalize_hidden_columns(
            source.get("pdf_hidden_columns"),
        ),
        "hidden_columns": naqsha_pdf_service.normalize_hidden_columns(
            source.get("hidden_columns"),
        ),
        "pdf_section_layout": pdf_section_layout,
        "pdf_direction": pdf_direction,
        "pdf_export_mode": pdf_export_mode,
        **status_layout,
    }


def get_jeem_settings() -> dict[str, Any]:
    """Return saved Jeem settings, falling back to safe built-in labels."""
    return normalize_jeem_settings(
        get_setting(JEEM_SETTINGS_KEY, DEFAULT_JEEM_SETTINGS)
    )


def set_jeem_settings(values: Any) -> dict[str, Any]:
    """Validate and persist Jeem settings in the additive app_settings table."""
    normalized = normalize_jeem_settings(values)
    set_setting(JEEM_SETTINGS_KEY, normalized)
    return normalized


def reset_jeem_settings() -> dict[str, Any]:
    """Restore the built-in Jeem settings and Urdu/English heading defaults."""
    return set_jeem_settings(DEFAULT_JEEM_SETTINGS)


def heading_for(key: str, settings: dict[str, Any] | None = None) -> str:
    """Return one heading in the selected language (never an empty string)."""
    settings = settings or get_jeem_settings()
    headings = settings.get("headings") if isinstance(settings, dict) else {}
    entry = (headings or {}).get(key) or JEEM_HEADING_DEFAULTS.get(key, {})
    language = settings.get("heading_language", "urdu")
    if language == "english":
        return str(entry.get("en") or JEEM_HEADING_DEFAULTS.get(key, {}).get("en", key))
    if language == "both":
        english = str(entry.get("en") or "")
        urdu = str(entry.get("ur") or "")
        if english and urdu and english != urdu:
            return f"{urdu} / {english}"
        return urdu or english or key
    return str(entry.get("ur") or JEEM_HEADING_DEFAULTS.get(key, {}).get("ur", key))


def document_title(settings: dict[str, Any] | None = None) -> str:
    """Return the custom top heading, or the built-in Jeem title."""
    custom = naqsha_pdf_service.normalize_pdf_title(
        (settings or {}).get("pdf_title"),
    )
    return custom or JEEM_TITLE


# ---------------------------------------------------------------------------
# Decimal helpers
# ---------------------------------------------------------------------------

def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise NaqshaJeemError("A Jeem numeric value cannot be a boolean.")
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NaqshaJeemError(f"'{value}' is not a valid number.") from exc
    if not result.is_finite():
        raise NaqshaJeemError(f"'{value}' is not a finite number.")
    return result


def _decimal_text(value: Decimal | None) -> str:
    if value is None:
        return ""
    return f"{value.normalize():f}"


def _sum_values(values: list[Decimal | None]) -> Decimal | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present, Decimal("0"))


def _ratio_text(numerator: Decimal | None, denominator: Decimal | None) -> str:
    """Render ownership / wanda-land-total as a compact readable fraction."""
    return naqsha_service.format_share_ratio(numerator, denominator, "marla")


def _parse_area(raw: Any, label: str) -> Decimal | None:
    try:
        return naqsha_service.parse_area_marla(raw)
    except naqsha_service.NaqshaError as exc:
        raise NaqshaJeemError(f"{label}: {exc}") from exc


def _lenient_area(raw: Any) -> Decimal | None:
    """Parse an optional draft area, treating blank/invalid text as absent."""
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return naqsha_service.parse_area_marla(raw)
    except naqsha_service.NaqshaError:
        return None


def _provided_area(raw_value: Any, text: Any, label: str) -> Decimal:
    """Prefer an exact marla value supplied by an editor box.

    The Bay/Jeem entry boxes can show a rounded K-M-F label while carrying the
    original exact marla value separately. That hidden value is authoritative
    until the user edits the text, at which point the UI supplies the newly
    parsed value instead. Invalid hidden values fall back to parsing the text.
    """
    if raw_value is not None and raw_value != "":
        try:
            value = _to_decimal(raw_value)
        except NaqshaJeemError:
            value = None
        if value is not None:
            if value < 0:
                raise NaqshaJeemError(f"{label} cannot be negative.")
            return value
    parsed = _parse_area(text, label)
    if parsed is not None and parsed < 0:
        raise NaqshaJeemError(f"{label} cannot be negative.")
    return parsed


def format_jeem_area(
    value_marla: Decimal | None,
    settings: dict[str, Any] | None = None,
    *,
    with_unit: bool = False,
) -> str:
    """Render an exact marla value in the Jeem screen's selected display unit."""
    if value_marla is None:
        return "—"
    settings = settings or get_jeem_settings()
    area_format = (
        settings.get("area_format")
        or DEFAULT_JEEM_SETTINGS["area_format"]
    )
    if area_format == "kmf":
        sign = "-" if value_marla < 0 else ""
        area = LandArea(
            abs(value_marla) * _AREA_SETTINGS.square_feet_per_marla
        )
        text = f"{sign}{area.format(_AREA_SETTINGS)}"
        return f"{text} K-M-F" if with_unit else text
    return naqsha_service.format_area_in_unit(
        value_marla, area_format, with_unit=with_unit
    )


def remaining_by_wanda(
    plan: dict[str, Any],
    owner_rows: list[dict[str, Any]] | None = None,
) -> list[dict[int, Decimal | None]]:
    """Return each owner's unused Alif ownership before every Wanda.

    The value shown for a Wanda is the owner's original Alif area minus the
    amount already assigned to that owner in *earlier* Wandas. It is clamped at
    zero so a fully used owner is never shown with negative ownership. This is
    a pure helper: it works on saved plan dictionaries and on unsaved UI drafts,
    and raises nothing for blank or invalid draft text.
    """
    originals: dict[int, Decimal | None] = {}
    for row in owner_rows or []:
        try:
            owner_id = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        originals[owner_id] = _to_decimal(row.get("area_marla"))
    used: dict[int, Decimal] = {
        owner_id: Decimal("0") for owner_id in originals
    }
    result: list[dict[int, Decimal | None]] = []
    for wanda in plan.get("wandas", []) or []:
        before: dict[int, Decimal | None] = {}
        for owner_id, original in originals.items():
            if original is None:
                before[owner_id] = None
                continue
            remaining = original - used[owner_id]
            before[owner_id] = remaining if remaining > 0 else Decimal("0")
        result.append(before)
        for owner in wanda.get("owners", []) or []:
            try:
                owner_id = int(owner.get("owner_row_id"))
            except (TypeError, ValueError):
                continue
            if owner_id not in used:
                continue
            amount = _to_decimal(owner.get("ownership_marla"))
            if amount is None:
                amount = _lenient_area(owner.get("ownership_text"))
            used[owner_id] += amount or Decimal("0")
    return result


def remaining_land_by_wanda(
    plan: dict[str, Any],
    land_rows: list[dict[str, Any]] | None = None,
) -> list[dict[int, Decimal | None]]:
    """Return each land row's unused area before every Wanda.

    Mirrors :func:`remaining_by_wanda` for land rows. A land row may be split
    into several parts inside one Wanda, so a caller that wants the amount still
    free for *one more part* must also subtract the parts already entered in the
    current Wanda.
    """
    originals: dict[int, Decimal | None] = {}
    for row in land_rows or []:
        try:
            land_id = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        originals[land_id] = _to_decimal(row.get("area_marla"))
    used: dict[int, Decimal] = {
        land_id: Decimal("0") for land_id in originals
    }
    result: list[dict[int, Decimal | None]] = []
    for wanda in plan.get("wandas", []) or []:
        before: dict[int, Decimal | None] = {}
        for land_id, original in originals.items():
            if original is None:
                before[land_id] = None
                continue
            remaining = original - used[land_id]
            before[land_id] = remaining if remaining > 0 else Decimal("0")
        result.append(before)
        for part in wanda.get("land_parts", []) or []:
            try:
                land_id = int(part.get("land_row_id"))
            except (TypeError, ValueError):
                continue
            if land_id not in used:
                continue
            amount = _to_decimal(part.get("area_marla"))
            if amount is None:
                amount = _lenient_area(part.get("area_text"))
            used[land_id] += amount or Decimal("0")
    return result


def area_entry_text(
    value_marla: Decimal | None, unit: str | None = None,
) -> str:
    """Render a marla value as text that the area parser reads back exactly.

    The shared helper writes whole-square-foot values in K-M-F (``0-6-220``)
    and keeps exact marla text (``0.5m``) when K-M-F would lose precision. Pass
    ``unit`` to honour the selected whole-Wanda ownership unit.
    """
    return naqsha_service.format_area_entry(value_marla, unit)


def format_owner_share(
    owner_row: dict[str, Any] | None, settings: dict[str, Any] | None = None,
) -> str:
    """Show an owner's corrected share in the selected share unit.

    The corrected share and its numerator/denominator are stored with each
    Alif owner row. When that snapshot exists the ratio is re-rendered in the
    requested unit; otherwise the saved share text is returned unchanged.
    Already-short saved shares stay as they are, and K-M-F keeps the saved
    ratio unless the old stored text is an unreadable exact fraction.
    """
    if not isinstance(owner_row, dict):
        return ""
    settings = settings or get_jeem_settings()
    unit = str(
        settings.get("wanda_share_unit")
        or DEFAULT_JEEM_SETTINGS["wanda_share_unit"]
    ).strip().lower()
    return naqsha_service.format_share_snapshot(owner_row, unit)


def _parent_of_part_label(label: str) -> str:
    head, separator, _tail = label.rpartition("/")
    return head if separator else ""


def _part_label_index(label: str) -> int | None:
    _head, separator, tail = label.rpartition("/")
    if not separator or not tail.isdigit():
        return None
    return int(tail)


def next_part_label(
    killa_no: str,
    existing_labels: list[str] | None = None,
    *,
    parent: str | None = None,
) -> str:
    """Return the next split part number for one land row.

    The Patwari convention keeps the original Killa number until the parcel is
    divided: ``1`` then becomes ``1/1``, ``1/2``, ``1/3`` and so on. If a part
    such as ``1/1`` is divided again, its children are ``1/1/1``, ``1/1/2``,
    ``1/1/3``. Pass ``parent`` to number the children of a specific part;
    otherwise the next sibling at the existing level is returned.
    """
    labels = [
        str(label or "").strip()
        for label in existing_labels or []
        if str(label or "").strip()
    ]
    if parent:
        prefix = str(parent).strip().strip("/")
        children = [
            label for label in labels
            if _parent_of_part_label(label) == prefix
        ]
        numbers = [
            number for number in (
                _part_label_index(label) for label in children
            ) if number is not None
        ]
        return f"{prefix}/{max(numbers) + 1 if numbers else 1}"
    base = str(killa_no or "").strip()
    if not base:
        return ""
    if not labels:
        # The parcel is still whole; keep its original Killa number.
        return base
    direct_children = [
        label for label in labels if _parent_of_part_label(label) == base
    ]
    if direct_children:
        numbers = [
            number for number in (
                _part_label_index(label) for label in direct_children
            ) if number is not None
        ]
        return f"{base}/{max(numbers) + 1 if numbers else 1}"
    # No direct children yet (for example the only label is ``1/1/1``), so
    # extend the deepest existing division.
    parents = sorted(
        {
            _parent_of_part_label(label)
            for label in labels
            if _parent_of_part_label(label)
        },
        key=lambda value: value.count("/"),
        reverse=True,
    )
    for prefix in parents:
        children = [
            label for label in labels
            if _parent_of_part_label(label) == prefix
        ]
        numbers = [
            number for number in (
                _part_label_index(label) for label in children
            ) if number is not None
        ]
        if numbers:
            return f"{prefix}/{max(numbers) + 1}"
    return f"{base}/1"


def calculate_area_change(
    base_text: Any,
    operation: str,
    amount_text: Any,
) -> Decimal:
    """Add or subtract two written area expressions, returning exact marla.

    Reuses the shared area engine that powers the Land Area Calculator. The
    result is a Decimal marla value ready for
    :func:`area_entry_text`.
    """
    base = _parse_area(base_text, "Base area")
    amount = _parse_area(amount_text, "Amount")
    if base is None or amount is None:
        raise NaqshaJeemError("Enter both a base area and an amount.")
    square_feet_per_marla = _AREA_SETTINGS.square_feet_per_marla
    first = LandArea(base * square_feet_per_marla)
    second = LandArea(amount * square_feet_per_marla)
    choice = str(operation or "").strip().casefold()
    try:
        if choice in {"add", "+"}:
            result = sum_areas([first, second])
        elif choice in {"subtract", "sub", "-"}:
            result = subtract_areas(first, second)
        else:
            raise NaqshaJeemError("Choose Add or Subtract.")
    except NaqshaJeemError:
        raise
    except Exception as exc:
        raise NaqshaJeemError(f"Area calculation failed: {exc}") from exc
    return result.square_feet / square_feet_per_marla


def build_auto_wanda(
    plan: dict[str, Any],
    owner_rows: list[dict[str, Any]] | None = None,
    land_rows: list[dict[str, Any]] | None = None,
    *,
    wanda_no: str | None = None,
    ownership_unit: str | None = None,
) -> dict[str, Any]:
    """Build the next Wanda from the ownership and land still unassigned.

    Owners and land rows with no remaining area are skipped. Each remaining
    owner gets its full free ownership; each remaining land row gets its full
    free area with the next split part number. The returned mapping is an
    unsaved draft row that the user can adjust before saving. ``ownership_unit``
    selects the unit used for the generated ownership text (default keeps the
    exact K-M-F / marla round trip).
    """
    owners: dict[int, dict[str, Any]] = {}
    for row in owner_rows or []:
        try:
            owners[int(row.get("id"))] = row
        except (TypeError, ValueError):
            continue
    lands: dict[int, dict[str, Any]] = {}
    for row in land_rows or []:
        try:
            lands[int(row.get("id"))] = row
        except (TypeError, ValueError):
            continue
    used_owner = {owner_id: Decimal("0") for owner_id in owners}
    used_land = {land_id: Decimal("0") for land_id in lands}
    labels: dict[int, list[str]] = {land_id: [] for land_id in lands}
    for wanda in plan.get("wandas", []) or []:
        for owner in wanda.get("owners", []) or []:
            try:
                owner_id = int(owner.get("owner_row_id"))
            except (TypeError, ValueError):
                continue
            if owner_id not in used_owner:
                continue
            amount = _to_decimal(owner.get("ownership_marla"))
            if amount is None:
                amount = _lenient_area(owner.get("ownership_text"))
            used_owner[owner_id] += amount or Decimal("0")
        for part in wanda.get("land_parts", []) or []:
            try:
                land_id = int(part.get("land_row_id"))
            except (TypeError, ValueError):
                continue
            if land_id not in used_land:
                continue
            amount = _to_decimal(part.get("area_marla"))
            if amount is None:
                amount = _lenient_area(part.get("area_text"))
            used_land[land_id] += amount or Decimal("0")
            label = str(part.get("part_label") or "").strip()
            if label:
                labels[land_id].append(label)
    number = str(wanda_no or "").strip()
    if not number:
        number = str(len(plan.get("wandas", []) or []) + 1)
    new_wanda: dict[str, Any] = {
        "wanda_no": number,
        "name": "",
        "owners": [],
        "land_parts": [],
    }
    for owner_id, row in owners.items():
        original = _to_decimal(row.get("area_marla"))
        if original is None:
            continue
        remaining = original - used_owner[owner_id]
        if remaining <= 0:
            continue
        new_wanda["owners"].append({
            "owner_row_id": owner_id,
            "ownership_text": area_entry_text(remaining, ownership_unit),
            "ownership_marla": remaining,
            "allow_exceed_ownership": False,
        })
    for land_id, row in lands.items():
        original = _to_decimal(row.get("area_marla"))
        if original is None:
            continue
        remaining = original - used_land[land_id]
        if remaining <= 0:
            continue
        new_wanda["land_parts"].append({
            "land_row_id": land_id,
            "part_label": next_part_label(
                str(row.get("killa_no") or ""), labels[land_id],
            ),
            "area_text": area_entry_text(remaining),
            "area_marla": remaining,
        })
    return new_wanda


def _issue(
    severity: str,
    code: str,
    message: str,
    *,
    red: bool = False,
    wanda_no: str = "",
    owner_row_id: int | None = None,
    land_row_id: int | None = None,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "message": message,
        "red": red,
        "wanda_no": wanda_no,
        "owner_row_id": owner_row_id,
        "land_row_id": land_row_id,
    }


# ---------------------------------------------------------------------------
# Plan normalization and persistence
# ---------------------------------------------------------------------------

def _normalize_plan_input(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise NaqshaJeemError("Jeem plan must be a mapping.")
    raw_wandas = raw.get("wandas")
    if isinstance(raw_wandas, (str, bytes)) or not isinstance(
        raw_wandas, (list, tuple)
    ):
        raise NaqshaJeemError("Jeem plan needs a list of wandas.")
    wandas: list[dict[str, Any]] = []
    for index, raw_wanda in enumerate(raw_wandas, start=1):
        if not isinstance(raw_wanda, dict):
            raise NaqshaJeemError(f"Wanda {index} must be a mapping.")
        wanda_no = str(raw_wanda.get("wanda_no") or "").strip()[
            :_MAX_WANDA_NO_LENGTH
        ]
        if not wanda_no:
            raise NaqshaJeemError(f"Wanda {index} needs a Wanda number.")
        name = str(raw_wanda.get("name") or "").strip()[
            :_MAX_WANDA_NAME_LENGTH
        ]
        raw_owners = raw_wanda.get("owners") or []
        raw_parts = raw_wanda.get("land_parts") or []
        if not isinstance(raw_owners, (list, tuple)):
            raise NaqshaJeemError(f"Wanda {wanda_no} owners must be a list.")
        if not isinstance(raw_parts, (list, tuple)):
            raise NaqshaJeemError(f"Wanda {wanda_no} land parts must be a list.")
        owners: list[dict[str, Any]] = []
        for owner_index, raw_owner in enumerate(raw_owners, start=1):
            if not isinstance(raw_owner, dict):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} owner {owner_index} must be a mapping."
                )
            try:
                owner_row_id = int(raw_owner.get("owner_row_id"))
            except (TypeError, ValueError):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} owner {owner_index} needs an owner row id."
                )
            ownership_text = str(
                raw_owner.get("ownership_text") or ""
            ).strip()
            if not ownership_text:
                raise NaqshaJeemError(
                    f"Wanda {wanda_no}: enter the ownership area for owner "
                    f"{owner_row_id}."
                )
            ownership_marla = _provided_area(
                raw_owner.get("ownership_marla"),
                ownership_text,
                f"Wanda {wanda_no} ownership area",
            )
            owners.append({
                "owner_row_id": owner_row_id,
                "ownership_text": ownership_text,
                "ownership_marla": ownership_marla,
                "allow_exceed_ownership": _as_bool(
                    raw_owner.get("allow_exceed_ownership"), False
                ),
            })
        parts: list[dict[str, Any]] = []
        for part_index, raw_part in enumerate(raw_parts, start=1):
            if not isinstance(raw_part, dict):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} land part {part_index} must be a mapping."
                )
            try:
                land_row_id = int(raw_part.get("land_row_id"))
            except (TypeError, ValueError):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} land part {part_index} needs a land row id."
                )
            part_label = str(raw_part.get("part_label") or "").strip()[
                :_MAX_PART_LABEL_LENGTH
            ]
            area_text = str(raw_part.get("area_text") or "").strip()
            if not area_text:
                raise NaqshaJeemError(
                    f"Wanda {wanda_no}: enter the land area for land row "
                    f"{land_row_id}."
                )
            parts.append({
                "land_row_id": land_row_id,
                "part_label": part_label,
                "area_text": area_text,
                "area_marla": _provided_area(
                    raw_part.get("area_marla"),
                    area_text,
                    f"Wanda {wanda_no} land area",
                ),
            })
        wandas.append({
            "wanda_no": wanda_no,
            "name": name,
            "owners": owners,
            "land_parts": parts,
        })
    return {
        "note": str(raw.get("note") or "").strip(),
        "wandas": wandas,
    }


def _record_maps(record: dict[str, Any]) -> tuple[
    dict[int, dict[str, Any]], dict[int, dict[str, Any]]
]:
    owners = {row["id"]: row for row in record.get("owner_rows", [])}
    lands = {row["id"]: row for row in record.get("land_rows", [])}
    return owners, lands


def _check_plan_references(
    record: dict[str, Any], plan: dict[str, Any], settings: dict[str, Any],
) -> None:
    """Raise for structural problems that make the plan meaningless."""
    owners, lands = _record_maps(record)
    if len(plan["wandas"]) < MINIMUM_WANDAS:
        raise NaqshaJeemError(
            f"A Jeem plan needs at least {MINIMUM_WANDAS} wandas."
        )
    seen_wanda_numbers: set[str] = set()
    owner_wandas: dict[int, set[str]] = {}
    seen_parts: set[tuple[int, str]] = set()
    for wanda in plan["wandas"]:
        folded_no = wanda["wanda_no"].casefold()
        if folded_no in seen_wanda_numbers:
            raise NaqshaJeemError(
                f"Wanda number '{wanda['wanda_no']}' appears more than once."
            )
        seen_wanda_numbers.add(folded_no)
        seen_wanda_owners: set[int] = set()
        seen_wanda_parts: set[tuple[int, str]] = set()
        for owner in wanda["owners"]:
            owner_id = owner["owner_row_id"]
            if owner_id not in owners:
                raise NaqshaJeemError(
                    f"Owner row {owner_id} does not belong to this khewat."
                )
            if owner_id in seen_wanda_owners:
                raise NaqshaJeemError(
                    f"Owner row {owner_id} appears twice in Wanda "
                    f"{wanda['wanda_no']}."
                )
            seen_wanda_owners.add(owner_id)
            owner_wandas.setdefault(owner_id, set()).add(wanda["wanda_no"])
        for part in wanda["land_parts"]:
            land_id = part["land_row_id"]
            if land_id not in lands:
                raise NaqshaJeemError(
                    f"Land row {land_id} does not belong to this khewat."
                )
            key = (land_id, part["part_label"].casefold())
            if key in seen_wanda_parts:
                raise NaqshaJeemError(
                    f"Land row {land_id} part "
                    f"'{part['part_label'] or '(no label)'}' appears twice "
                    f"in Wanda {wanda['wanda_no']}. Each part of the same "
                    "land may be used only once in a Wanda."
                )
            seen_wanda_parts.add(key)
            if key in seen_parts:
                raise NaqshaJeemError(
                    "The same part label is used twice for land row "
                    f"{land_id}. Give each split a unique label such as 1/1 "
                    "and 1/2."
                )
            seen_parts.add(key)
    if not settings["allow_multi_wanda_owners"]:
        repeated = [
            owner_id for owner_id, wandas in owner_wandas.items()
            if len(wandas) > 1
        ]
        if repeated:
            raise NaqshaJeemError(
                "This setting does not allow one owner to appear in more "
                "than one Wanda. Enable 'Allow one owner in multiple wandas' "
                "or remove the repeated owner."
            )


def save_jeem_plan(
    record_id: int, plan_data: Any
) -> dict[str, Any]:
    """Replace the editable Jeem plan for one saved khewat.

    Structural problems (missing references, duplicate Wanda numbers, duplicate
    split labels, too few Wandas) raise. Numerical checkage problems are saved
    as draft issues so the user can continue editing; snapshot creation later
    refuses to freeze a plan that still has blocking errors.
    """
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    settings = get_jeem_settings()
    plan_input = _normalize_plan_input(plan_data)
    _check_plan_references(record, plan_input, settings)
    owners, lands = _record_maps(record)

    with SessionLocal.begin() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            plan = NaqshaJeemPlan(record_id=record_id, note=plan_input["note"])
            session.add(plan)
            session.flush()
        else:
            plan.note = plan_input["note"]
            plan.updated_at = utc_now()
            # Delete old wandas first so unique wanda/part constraints cannot
            # collide with the replacement plan.
            plan.wandas.clear()
            session.flush()
        for wanda_index, wanda_input in enumerate(
            plan_input["wandas"], start=1
        ):
            wanda = NaqshaJeemWanda(
                plan_id=plan.id,
                wanda_no=wanda_input["wanda_no"],
                name=wanda_input["name"],
                sort_order=wanda_index,
            )
            session.add(wanda)
            session.flush()
            land_total = _sum_values([
                part["area_marla"] for part in wanda_input["land_parts"]
            ])
            for owner_index, owner_input in enumerate(
                wanda_input["owners"], start=1
            ):
                owner_row = owners[owner_input["owner_row_id"]]
                session.add(NaqshaJeemWandaOwner(
                    wanda_id=wanda.id,
                    owner_row_id=owner_input["owner_row_id"],
                    owner_name=owner_row.get("owner_name") or "",
                    ownership_text=owner_input["ownership_text"],
                    ownership_marla=owner_input["ownership_marla"],
                    allow_exceed_ownership=owner_input["allow_exceed_ownership"],
                    share_text=_ratio_text(
                        owner_input["ownership_marla"], land_total
                    ),
                    sort_order=owner_index,
                ))
            for part_index, part_input in enumerate(
                wanda_input["land_parts"], start=1
            ):
                land_row = lands[part_input["land_row_id"]]
                session.add(NaqshaJeemWandaLandPart(
                    wanda_id=wanda.id,
                    land_row_id=part_input["land_row_id"],
                    square_no=land_row.get("square_no") or "",
                    killa_no=land_row.get("killa_no") or "",
                    land_type=land_row.get("land_type") or "",
                    part_label=part_input["part_label"],
                    area_text=part_input["area_text"],
                    area_marla=part_input["area_marla"],
                    sort_order=part_index,
                ))
        session.flush()
    plan_dict = get_jeem_plan(record_id) or {}
    plan_dict["validation"] = validate_jeem_plan(record_id, plan=plan_dict)
    return plan_dict


def _wanda_dict(row: NaqshaJeemWanda) -> dict[str, Any]:
    return {
        "id": row.id,
        "wanda_no": row.wanda_no,
        "name": row.name,
        "sort_order": row.sort_order,
        "owners": [
            {
                "id": owner.id,
                "owner_row_id": owner.owner_row_id,
                "owner_name": owner.owner_name,
                "ownership_text": owner.ownership_text,
                "ownership_marla": owner.ownership_marla,
                "allow_exceed_ownership": bool(owner.allow_exceed_ownership),
                "share_text": owner.share_text,
                "sort_order": owner.sort_order,
            }
            for owner in row.owners
        ],
        "land_parts": [
            {
                "id": part.id,
                "land_row_id": part.land_row_id,
                "square_no": part.square_no,
                "killa_no": part.killa_no,
                "land_type": part.land_type,
                "part_label": part.part_label,
                "area_text": part.area_text,
                "area_marla": part.area_marla,
                "sort_order": part.sort_order,
            }
            for part in row.land_parts
        ],
    }


def get_jeem_plan(record_id: int) -> dict[str, Any] | None:
    """Return the editable Jeem plan for one khewat, if it exists."""
    with SessionLocal() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            return None
        return {
            "id": plan.id,
            "record_id": plan.record_id,
            "note": plan.note,
            "created_at": plan.created_at.isoformat() if plan.created_at else "",
            "updated_at": plan.updated_at.isoformat() if plan.updated_at else "",
            "wandas": [_wanda_dict(wanda) for wanda in plan.wandas],
        }


def delete_jeem_plan(record_id: int) -> bool:
    """Delete one editable Jeem plan. True when a plan was removed."""
    with SessionLocal.begin() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            return False
        session.delete(plan)
    return True


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_jeem_plan(
    record_id: int,
    *,
    plan: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return every Wanda, owner, split, and grand-total checkage issue."""
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    plan = plan if plan is not None else get_jeem_plan(record_id)
    if plan is None:
        raise NaqshaJeemError("Save a Jeem plan before checking it.")
    settings = settings or get_jeem_settings()
    owners, lands = _record_maps(record)
    issues: list[dict[str, Any]] = []

    owner_assigned: dict[int, Decimal] = {owner_id: Decimal("0") for owner_id in owners}
    land_assigned: dict[int, Decimal] = {land_id: Decimal("0") for land_id in lands}
    wanda_results: list[dict[str, Any]] = []
    grand_owner_total = Decimal("0")
    grand_land_total = Decimal("0")
    remaining_maps = remaining_by_wanda(plan, record.get("owner_rows", []))
    land_remaining_maps = remaining_land_by_wanda(
        plan, record.get("land_rows", [])
    )

    for wanda_index, wanda in enumerate(plan.get("wandas", [])):
        wanda_no = wanda.get("wanda_no") or ""
        remaining_before = (
            remaining_maps[wanda_index]
            if wanda_index < len(remaining_maps) else {}
        )
        owner_total = _sum_values([
            _to_decimal(owner.get("ownership_marla"))
            for owner in wanda.get("owners", [])
        ]) or Decimal("0")
        land_total = _sum_values([
            _to_decimal(part.get("area_marla"))
            for part in wanda.get("land_parts", [])
        ]) or Decimal("0")
        grand_owner_total += owner_total
        grand_land_total += land_total
        for owner in wanda.get("owners", []):
            amount = _to_decimal(owner.get("ownership_marla")) or Decimal("0")
            owner_id = owner["owner_row_id"]
            owner_assigned[owner_id] = (
                owner_assigned.get(owner_id, Decimal("0")) + amount
            )
            original = _to_decimal(
                (owners.get(owner_id) or {}).get("area_marla")
            )
            if original is None:
                continue
            available = remaining_before.get(owner_id)
            if available is None or amount <= available:
                continue
            name = (
                (owners.get(owner_id) or {}).get("owner_name")
                or f"Owner row {owner_id}"
            )
            allowed_here = _as_bool(
                owner.get("allow_exceed_ownership"), False
            )
            if settings["enforce_ownership_limit"] and not allowed_here:
                issues.append(_issue(
                    "error", "owner_exceeds_ownership",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains for this Wanda.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
            elif settings["enforce_ownership_limit"] and allowed_here:
                issues.append(_issue(
                    "warning", "owner_exceeds_ownership_override",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains; this row is allowed "
                    "to exceed the remaining area by the user's override.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
            else:
                issues.append(_issue(
                    "warning", "owner_exceeds_ownership_allowed",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains; this is allowed by "
                    "the current setting.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
        land_remaining_before = (
            land_remaining_maps[wanda_index]
            if wanda_index < len(land_remaining_maps) else {}
        )
        wanda_land_used: dict[int, Decimal] = {}
        wanda_land_labels: dict[int, set[str]] = {}
        for part in wanda.get("land_parts", []):
            amount = _to_decimal(part.get("area_marla")) or Decimal("0")
            land_id = part["land_row_id"]
            label_text = str(part.get("part_label") or "").strip()
            folded_label = label_text.casefold()
            labels_here = wanda_land_labels.setdefault(land_id, set())
            if folded_label in labels_here:
                issues.append(_issue(
                    "error", "land_part_duplicate_in_wanda",
                    f"Wanda {wanda_no}: land row {land_id} part "
                    f"'{label_text or '(no label)'}' is used twice. Each "
                    "part of the same land may appear only once in a Wanda.",
                    red=True, wanda_no=wanda_no, land_row_id=land_id,
                ))
            labels_here.add(folded_label)
            prior_here = wanda_land_used.get(land_id, Decimal("0"))
            available_here = land_remaining_before.get(land_id)
            if (
                available_here is not None
                and prior_here + amount > available_here
            ):
                land = lands.get(land_id) or {}
                land_label = " ".join(filter(None, (
                    f"Square {land.get('square_no')}"
                    if land.get("square_no") else "",
                    f"Killa {land.get('killa_no')}"
                    if land.get("killa_no") else "",
                ))) or f"Land row {land_id}"
                issues.append(_issue(
                    "error", "land_exceeds_remaining_in_wanda",
                    f"Wanda {wanda_no}: {land_label} already has "
                    f"{_decimal_text(prior_here)} entered in this Wanda and "
                    f"only {_decimal_text(available_here)} is available for "
                    "this Wanda. A fully used land row cannot be reused here.",
                    red=True, wanda_no=wanda_no, land_row_id=land_id,
                ))
            wanda_land_used[land_id] = prior_here + amount
            land_assigned[land_id] = (
                land_assigned.get(land_id, Decimal("0")) + amount
            )
        difference = owner_total - land_total
        if difference != 0:
            issues.append(_issue(
                "error", "wanda_checkage",
                f"Wanda {wanda_no}: ownership {_decimal_text(owner_total)} "
                f"and land {_decimal_text(land_total)} do not match "
                f"(difference {_decimal_text(difference)}).",
                red=True, wanda_no=wanda_no,
            ))
        wanda_results.append({
            "wanda_no": wanda_no,
            "name": wanda.get("name") or "",
            "owner_total_marla": owner_total,
            "owner_total_text": _decimal_text(owner_total),
            "land_total_marla": land_total,
            "land_total_text": _decimal_text(land_total),
            "difference_marla": difference,
            "difference_text": _decimal_text(difference),
            "status": "valid" if difference == 0 else "mismatch",
        })

    for owner_id, assigned in owner_assigned.items():
        owner = owners[owner_id]
        original = _to_decimal(owner.get("area_marla"))
        name = owner.get("owner_name") or f"Owner row {owner_id}"
        if original is None:
            issues.append(_issue(
                "warning", "owner_ownership_missing",
                f"{name}: the original ownership area is not available, so "
                "the Jeem limit cannot be checked.",
                owner_row_id=owner_id,
            ))
            continue
        if assigned < original:
            issues.append(_issue(
                "warning", "owner_under_assigned",
                f"{name}: assigned ownership {_decimal_text(assigned)} is "
                f"less than the original Alif ownership "
                f"{_decimal_text(original)}.",
                owner_row_id=owner_id,
            ))

    for land_id, assigned in land_assigned.items():
        land = lands[land_id]
        original = _to_decimal(land.get("area_marla"))
        label = " ".join(filter(None, (
            f"Square {land.get('square_no')}" if land.get("square_no") else "",
            f"Killa {land.get('killa_no')}" if land.get("killa_no") else "",
        ))) or f"Land row {land_id}"
        if original is None:
            issues.append(_issue(
                "warning", "land_area_missing",
                f"{label}: the original land area is not available, so split "
                "parts cannot be checked.",
                land_row_id=land_id,
            ))
            continue
        if assigned > original:
            issues.append(_issue(
                "error", "land_split_exceeds_original",
                f"{label}: assigned parts {_decimal_text(assigned)} exceed "
                f"the original area {_decimal_text(original)}.",
                red=True, land_row_id=land_id,
            ))
        elif assigned < original:
            issues.append(_issue(
                "error", "land_split_below_original",
                f"{label}: assigned parts {_decimal_text(assigned)} are less "
                f"than the original area {_decimal_text(original)}.",
                red=True, land_row_id=land_id,
            ))

    khewat_land_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("land_rows", [])
    ])
    khewat_owner_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("owner_rows", [])
    ])
    if khewat_land_total is not None and grand_land_total != khewat_land_total:
        issues.append(_issue(
            "error", "grand_land_vs_khewat",
            f"All Wandas land total {_decimal_text(grand_land_total)} does "
            f"not equal the khewat land total "
            f"{_decimal_text(khewat_land_total)}.",
            red=True,
        ))
    if khewat_land_total is not None and grand_owner_total != khewat_land_total:
        issues.append(_issue(
            "error", "grand_owner_vs_khewat",
            f"All Wandas ownership total {_decimal_text(grand_owner_total)} "
            f"does not equal the khewat land total "
            f"{_decimal_text(khewat_land_total)}.",
            red=True,
        ))
    if grand_owner_total != grand_land_total:
        issues.append(_issue(
            "error", "grand_owner_vs_land",
            f"All Wandas ownership total {_decimal_text(grand_owner_total)} "
            f"does not equal their land total "
            f"{_decimal_text(grand_land_total)}.",
            red=True,
        ))
    if (
        khewat_land_total is not None
        and khewat_owner_total is not None
        and khewat_owner_total != khewat_land_total
    ):
        issues.append(_issue(
            "warning", "khewat_owner_land_mismatch",
            "The source khewat owner total "
            f"{_decimal_text(khewat_owner_total)} and land total "
            f"{_decimal_text(khewat_land_total)} already differ in Alif.",
        ))

    errors = [issue for issue in issues if issue["severity"] == "error"]
    warnings = [issue for issue in issues if issue["severity"] == "warning"]
    return {
        "ok": not errors,
        "issues": issues,
        "errors": errors,
        "warnings": warnings,
        "wandas": wanda_results,
        "totals": {
            "grand_owner_total_marla": grand_owner_total,
            "grand_owner_total_text": _decimal_text(grand_owner_total),
            "grand_land_total_marla": grand_land_total,
            "grand_land_total_text": _decimal_text(grand_land_total),
            "khewat_land_total_marla": khewat_land_total,
            "khewat_land_total_text": _decimal_text(khewat_land_total),
            "khewat_owner_total_marla": khewat_owner_total,
            "khewat_owner_total_text": _decimal_text(khewat_owner_total),
            "difference_marla": grand_owner_total - grand_land_total,
            "difference_text": _decimal_text(
                grand_owner_total - grand_land_total
            ),
        },
        "settings": settings,
    }


def _json_validation(validation: dict[str, Any]) -> dict[str, Any]:
    """Convert Decimal totals into JSON-safe document values."""
    totals = dict(validation.get("totals") or {})
    for key in list(totals):
        if isinstance(totals[key], Decimal):
            totals[key] = _decimal_text(totals[key])
    return {
        "ok": validation.get("ok", False),
        "issues": [dict(issue) for issue in validation.get("issues", [])],
        "errors": [dict(issue) for issue in validation.get("errors", [])],
        "warnings": [dict(issue) for issue in validation.get("warnings", [])],
        "wandas": [
            {
                **{
                    key: (_decimal_text(value) if isinstance(value, Decimal) else value)
                    for key, value in wanda.items()
                },
            }
            for wanda in validation.get("wandas", [])
        ],
        "totals": totals,
    }


# ---------------------------------------------------------------------------
# Frozen snapshot
# ---------------------------------------------------------------------------

def build_jeem_document(
    record: dict[str, Any],
    plan: dict[str, Any],
    *,
    settings: dict[str, Any] | None = None,
    validation: dict[str, Any] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the JSON-safe Jeem document used by screen/PDF/Excel output."""
    if not isinstance(record, dict) or record.get("id") is None:
        raise NaqshaJeemError("Save the khewat before creating a Jeem document.")
    if not isinstance(plan, dict):
        raise NaqshaJeemError("Save a Jeem plan before creating a Jeem document.")
    settings = settings or get_jeem_settings()
    validation = validation or validate_jeem_plan(
        record["id"], plan=plan, settings=settings
    )
    wandas = []
    for wanda in plan.get("wandas", []):
        owner_total = _sum_values([
            _to_decimal(owner.get("ownership_marla"))
            for owner in wanda.get("owners", [])
        ]) or Decimal("0")
        land_total = _sum_values([
            _to_decimal(part.get("area_marla"))
            for part in wanda.get("land_parts", [])
        ]) or Decimal("0")
        wandas.append({
            "wanda_no": wanda.get("wanda_no") or "",
            "name": wanda.get("name") or "",
            "owners": [
                {
                    "owner_row_id": owner.get("owner_row_id"),
                    "owner_name": owner.get("owner_name") or "",
                    "ownership_text": owner.get("ownership_text") or "",
                    "ownership_marla": _decimal_text(
                        _to_decimal(owner.get("ownership_marla"))
                    ),
                    "allow_exceed_ownership": _as_bool(
                        owner.get("allow_exceed_ownership"), False
                    ),
                    "share_text": owner.get("share_text") or _ratio_text(
                        _to_decimal(owner.get("ownership_marla")), land_total
                    ),
                }
                for owner in wanda.get("owners", [])
            ],
            "land_parts": [
                {
                    "land_row_id": part.get("land_row_id"),
                    "square_no": part.get("square_no") or "",
                    "killa_no": part.get("killa_no") or "",
                    "part_label": part.get("part_label") or "",
                    "killa_display": (
                        part.get("part_label")
                        or part.get("killa_no")
                        or ""
                    ),
                    "land_type": part.get("land_type") or "",
                    "area_text": part.get("area_text") or "",
                    "area_marla": _decimal_text(
                        _to_decimal(part.get("area_marla"))
                    ),
                }
                for part in wanda.get("land_parts", [])
            ],
            "owner_total_marla": _decimal_text(owner_total),
            "land_total_marla": _decimal_text(land_total),
            "difference_marla": _decimal_text(owner_total - land_total),
            "status": "valid" if owner_total == land_total else "mismatch",
        })
    return {
        "document_type": JEEM_DOCUMENT_TYPE,
        "snapshot_version": JEEM_SNAPSHOT_VERSION,
        "record_id": int(record["id"]),
        "title": document_title(settings),
        "generated_at": (generated_at or utc_now()).isoformat(),
        "location": {
            "province": record.get("province") or "",
            "district": record.get("district") or "",
            "tehsil": record.get("tehsil") or "",
            "qanoongoi": record.get("qanoongoi") or "",
            "mauza": record.get("mauza") or "",
            "khewat_no": record.get("khewat_no") or "",
            "khatoni_no": record.get("khatoni_no") or "",
            "source_note": record.get("source_note") or "",
        },
        "settings": settings,
        "headings": {
            key: heading_for(key, settings) for key in JEEM_HEADING_DEFAULTS
        },
        "previous_status": naqsha_service.build_previous_status(record),
        "note": plan.get("note") or "",
        "wandas": wandas,
        "totals": _json_validation(validation)["totals"],
        "issues": _json_validation(validation)["issues"],
        "checkage_ok": bool(validation.get("ok")),
    }


def _snapshot_payload(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True)


def _snapshot_row_dict(row: NaqshaJeemSnapshot) -> dict[str, Any]:
    try:
        document = json.loads(row.snapshot_json or "{}")
    except (TypeError, ValueError):
        document = {}
    if not isinstance(document, dict):
        document = {}
    return {
        "id": row.id,
        "record_id": row.record_id,
        "district": row.district,
        "tehsil": row.tehsil,
        "qanoongoi": row.qanoongoi,
        "mauza": row.mauza,
        "khewat_no": row.khewat_no,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        "document": document,
    }


def create_or_refresh_jeem_snapshot(record_id: int) -> dict[str, Any]:
    """Freeze a Jeem plan only when every blocking checkage issue is resolved."""
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    plan = get_jeem_plan(record_id)
    if plan is None:
        raise NaqshaJeemError("Save a Jeem plan before creating a snapshot.")
    settings = get_jeem_settings()
    validation = validate_jeem_plan(record_id, plan=plan, settings=settings)
    if validation["errors"]:
        first = validation["errors"][0]["message"]
        raise NaqshaJeemError(
            "The Jeem plan still has blocking problems: "
            f"{first} Resolve them, save the plan, then refresh the snapshot."
        )
    document = build_jeem_document(
        record, plan, settings=settings, validation=validation
    )
    payload = _snapshot_payload(document)
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        if row is None:
            row = NaqshaJeemSnapshot(
                record_id=record_id,
                district=record["district"],
                tehsil=record["tehsil"],
                qanoongoi=record["qanoongoi"],
                mauza=record["mauza"],
                khewat_no=record["khewat_no"],
                snapshot_json=payload,
            )
            session.add(row)
        else:
            row.district = record["district"]
            row.tehsil = record["tehsil"]
            row.qanoongoi = record["qanoongoi"]
            row.mauza = record["mauza"]
            row.khewat_no = record["khewat_no"]
            row.snapshot_json = payload
            row.updated_at = utc_now()
        session.flush()
        return _snapshot_row_dict(row)


def get_jeem_snapshot(record_id: int) -> dict[str, Any] | None:
    """Return the saved Jeem snapshot for a khewat, if one exists."""
    with SessionLocal() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        return _snapshot_row_dict(row) if row else None


def delete_jeem_snapshot(record_id: int) -> bool:
    """Delete one saved Jeem snapshot. True when a row was removed."""
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        if row is None:
            return False
        session.delete(row)
    return True
