"""Naqsha Bay: possession comparison and frozen snapshots (NAQ-9A).

Bay is a Patwari working form, not an official government form. It reuses the
saved Alif data (owners, land rows, location, khewat) and adds a manually
entered possession area per owner. The service then reports:

* ``kami`` - the owner possesses less land than the recorded ownership;
* ``beshi`` - the owner possesses more land than the recorded ownership;
* ``barabar`` - ownership and possession are equal.

Kami and Beshi are always positive magnitudes in their own columns. The optional
signed difference follows the saved ``show_negative_sign`` setting.

Everything in this module is additive. It never rewrites saved land/owner rows
or an existing Alif snapshot. A Bay snapshot stays frozen until the caller
explicitly refreshes it.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select

from core.area_engine import AreaSettings, LandArea
from core.database import SessionLocal
from core.models import (
    NaqshaBayCustomColumn,
    NaqshaBayPossession,
    NaqshaBaySnapshot,
    utc_now,
)
from services import naqsha_font_service
from services import naqsha_pdf_service
from services import naqsha_service
from services.naqsha_formula_service import (
    NaqshaFormulaError,
    evaluate_formula,
    validate_formula,
)
from services.settings_service import get_setting, set_setting

BAY_SETTINGS_KEY = "naqsha.bay.settings"
BAY_DOCUMENT_TYPE = "bay"
BAY_SNAPSHOT_VERSION = 1
BAY_TITLE = "Naqsha Bay"

# These headings are application labels only. The developer asked for Urdu as
# the primary language and for every heading to be editable in Settings.
BAY_HEADING_DEFAULTS: dict[str, dict[str, str]] = {
    "owner_name": {"en": "Owner name", "ur": "مالک کا نام"},
    "relation": {"en": "Relation", "ur": "رشتہ"},
    "parent_name": {"en": "Father / husband", "ur": "والد / شوہر کا نام"},
    "caste": {"en": "Caste", "ur": "قوم"},
    "share": {"en": "Ownership share", "ur": "حصہ"},
    "ownership_area": {"en": "Ownership area", "ur": "ملکیت رقبہ"},
    "possession_area": {"en": "Possession area", "ur": "قبضہ رقبہ"},
    "kami": {"en": "Kami (less)", "ur": "کمی"},
    "beshi": {"en": "Beshi (excess)", "ur": "بیشی"},
    "difference": {"en": "Difference", "ur": "فرق"},
    "status": {"en": "Status", "ur": "حالت"},
    "square_no": {"en": "Square no.", "ur": "مربع نمبر"},
    "killa_no": {"en": "Killa no.", "ur": "کلا نمبر"},
    "land_type": {"en": "Land type", "ur": "قسم اراضی"},
    "land_area": {"en": "Land area", "ur": "رقبہ"},
    "total_ownership": {"en": "Total ownership", "ur": "کل ملکیت"},
    "total_possession": {"en": "Total possession", "ur": "کل قبضہ"},
    "total_kami": {"en": "Total kami", "ur": "کل کمی"},
    "total_beshi": {"en": "Total beshi", "ur": "کل بیشی"},
    "checkage": {"en": "Checkage", "ur": "چیکج"},
    "notes": {"en": "Notes", "ur": "نوٹ"},
    # v0.2.67: explicit headings for the two status blocks. Previous status is
    # the saved Alif land/owner record; current status is the Bay possession.
    "previous_status": {"en": "Previous status", "ur": "سابقہ حالت"},
    "current_status": {"en": "Current status", "ur": "موجودہ حالت"},
}

DEFAULT_BAY_SETTINGS = {
    # Kami/beshi always render as positive magnitudes. This flag adds a
    # separate signed difference column when the office wants it.
    "show_negative_sign": False,
    "heading_language": "urdu",
    # Kanal-Marla-Feet is the familiar Patwari land notation and avoids long
    # decimal marla values. Exact decimal marla remains user-selectable.
    "area_format": "kmf",
    # Show the saved Alif record (previous status) next to the Bay possession
    # (current status). The developer can hide the previous block per office.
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
    # on-screen read-only summary tables, Excel, and the PDF. Editable entry
    # rows (possession input and so on) keep every field.
    "hidden_columns": {},
    # v0.2.84 (Stage A): default direction is LTR; RTL remains available.
    "pdf_direction": "ltr",
    # Stage A plumbing: "legacy" keeps existing output; "new" reserved for the
    # rewritten layout and currently falls back to legacy.
    "pdf_export_mode": "legacy",
    # v0.2.69: arrangeable A/B/C/D status sections. The current-land section
    # (B) is optional for Bay and hidden by default because Bay has no separate
    # current land entry; when enabled it shows the saved land rows read-only.
    "status_layout": "row",
    "status_order": list(naqsha_service.DEFAULT_STATUS_ORDER),
    "status_positions": {
        code: list(position)
        for code, position in naqsha_service.DEFAULT_STATUS_POSITIONS.items()
    },
    "show_current_land": False,
    "headings": BAY_HEADING_DEFAULTS,
}
HEADING_LANGUAGES = ("urdu", "english", "both")
PDF_DIRECTIONS = ("auto", "ltr", "rtl")
DEFAULT_PDF_DIRECTION = "ltr"
PDF_EXPORT_MODES = ("legacy", "new")
DEFAULT_PDF_EXPORT_MODE = "legacy"
AREA_FORMATS = ("kmf", "marla")
BAY_EXPORT_AREA_FORMATS = naqsha_service.AREA_DISPLAY_UNITS
_AREA_SETTINGS = AreaSettings()

BAY_COLUMN_SOURCES = (
    "owner_field",
    "owner_custom",
    "possession",
    "ownership",
    "difference",
    "kami",
    "beshi",
    "formula",
    "manual",
)
BAY_CHECKAGE_SIDES = ("ownership", "possession")
BAY_OWNER_FIELD_KEYS = (
    "owner_name",
    "relation",
    "parent_name",
    "caste",
    "share_text",
    "share_text_corrected",
    "area_text",
    "area_marla",
    "khewat_no",
)
BAY_FORMULA_FIELDS = (
    "ownership_marla",
    "possession_marla",
    "difference_marla",
    "kami_marla",
    "beshi_marla",
    "land_total_marla",
    "ownership_total_marla",
    "possession_total_marla",
)

_MAX_COLUMN_KEY_LENGTH = 80
_MAX_LABEL_LENGTH = 120
_MAX_URDU_LABEL_LENGTH = 200


class NaqshaBayError(naqsha_service.NaqshaError):
    """Raised when Bay settings, possessions, columns, or snapshots are invalid."""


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
    for key, defaults in BAY_HEADING_DEFAULTS.items():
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


def normalize_bay_settings(raw: Any = None) -> dict[str, Any]:
    """Validate Bay settings without inventing values or official labels."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_BAY_SETTINGS
    language = str(source.get("heading_language") or defaults["heading_language"])
    if language not in HEADING_LANGUAGES:
        language = defaults["heading_language"]
    area_format = str(source.get("area_format") or defaults["area_format"])
    if area_format not in AREA_FORMATS:
        area_format = defaults["area_format"]
    export_area_format = str(
        source.get("export_area_format") or defaults["export_area_format"]
    ).strip().lower()
    if export_area_format not in BAY_EXPORT_AREA_FORMATS:
        export_area_format = defaults["export_area_format"]
    status_layout = naqsha_service.normalize_status_layout(
        source, show_current_land_default=bool(
            defaults["show_current_land"]
        ),
    )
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
    return {
        "show_negative_sign": _as_bool(
            source.get("show_negative_sign"),
            bool(defaults["show_negative_sign"]),
        ),
        "show_previous_status": _as_bool(
            source.get("show_previous_status"),
            bool(defaults["show_previous_status"]),
        ),
        "heading_language": language,
        "area_format": area_format,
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
        "pdf_direction": pdf_direction,
        "pdf_export_mode": pdf_export_mode,
        **status_layout,
        "headings": _normalize_headings(source.get("headings")),
    }


def get_bay_settings() -> dict[str, Any]:
    """Return saved Bay settings, falling back to safe built-in labels."""
    return normalize_bay_settings(
        get_setting(BAY_SETTINGS_KEY, DEFAULT_BAY_SETTINGS)
    )


def set_bay_settings(values: Any) -> dict[str, Any]:
    """Validate and persist Bay settings in the additive app_settings table."""
    normalized = normalize_bay_settings(values)
    set_setting(BAY_SETTINGS_KEY, normalized)
    return normalized


def reset_bay_settings() -> dict[str, Any]:
    """Restore the built-in Bay settings and Urdu/English heading defaults."""
    return set_bay_settings(DEFAULT_BAY_SETTINGS)


def heading_for(key: str, settings: dict[str, Any] | None = None) -> str:
    """Return one heading in the selected language (never an empty string)."""
    settings = settings or get_bay_settings()
    headings = settings.get("headings") if isinstance(settings, dict) else {}
    entry = (headings or {}).get(key) or BAY_HEADING_DEFAULTS.get(key, {})
    language = settings.get("heading_language", "urdu")
    if language == "english":
        return str(entry.get("en") or BAY_HEADING_DEFAULTS.get(key, {}).get("en", key))
    if language == "both":
        english = str(entry.get("en") or "")
        urdu = str(entry.get("ur") or "")
        if english and urdu and english != urdu:
            return f"{urdu} / {english}"
        return urdu or english or key
    return str(entry.get("ur") or BAY_HEADING_DEFAULTS.get(key, {}).get("ur", key))


def document_title(settings: dict[str, Any] | None = None) -> str:
    """Return the custom top heading, or the built-in Bay title."""
    custom = naqsha_pdf_service.normalize_pdf_title(
        (settings or {}).get("pdf_title"),
    )
    return custom or BAY_TITLE


# ---------------------------------------------------------------------------
# Custom columns
# ---------------------------------------------------------------------------

def _slugify(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")
    if not text:
        text = "bay_column"
    if text[0].isdigit():
        text = f"bay_{text}"
    return text[:_MAX_COLUMN_KEY_LENGTH]


def _owner_custom_field_keys() -> set[str]:
    return {
        str(field.get("key"))
        for field in naqsha_service.get_custom_fields("owner")
        if field.get("key")
    }


def bay_formula_fields() -> set[str]:
    """Field names allowed inside a Bay custom-column formula."""
    return set(BAY_FORMULA_FIELDS) | _owner_custom_field_keys()


def _normalize_custom_column(
    values: Any, *, existing_key: str | None = None
) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise NaqshaBayError("Bay column settings must be a mapping.")
    label_en = str(values.get("label_en") or "").strip()[:_MAX_LABEL_LENGTH]
    if not label_en:
        raise NaqshaBayError("Enter an English label for the Bay column.")
    label_ur = str(values.get("label_ur") or "").strip()[:_MAX_URDU_LABEL_LENGTH]
    source = str(values.get("source") or "formula").strip().casefold()
    if source not in BAY_COLUMN_SOURCES:
        raise NaqshaBayError(f"Unknown Bay column source '{source}'.")
    source_field = str(values.get("source_field") or "").strip()
    if source == "owner_field":
        if source_field not in BAY_OWNER_FIELD_KEYS:
            raise NaqshaBayError(
                f"Unknown owner field '{source_field}' for a Bay column."
            )
    elif source == "owner_custom":
        if source_field not in _owner_custom_field_keys():
            raise NaqshaBayError(
                f"Unknown owner custom field '{source_field}'."
            )
    else:
        source_field = ""
    formula = str(values.get("formula") or "").strip()
    if source == "formula":
        try:
            formula = validate_formula(formula, bay_formula_fields())
        except NaqshaFormulaError as exc:
            raise NaqshaBayError(
                f"Bay column formula problem ({formula}): {exc}"
            ) from exc
    else:
        formula = ""
    include_in_checkage = _as_bool(values.get("include_in_checkage"), False)
    checkage_side = str(values.get("checkage_side") or "possession").casefold()
    if checkage_side not in BAY_CHECKAGE_SIDES:
        checkage_side = "possession"
    column_key = str(values.get("column_key") or "").strip()
    if not column_key:
        column_key = existing_key or _slugify(label_en)
    try:
        sort_order = int(values.get("sort_order") or 0)
    except (TypeError, ValueError):
        sort_order = 0
    return {
        "column_key": column_key[:_MAX_COLUMN_KEY_LENGTH],
        "label_en": label_en,
        "label_ur": label_ur,
        "source": source,
        "source_field": source_field,
        "formula": formula,
        "include_in_checkage": include_in_checkage,
        "checkage_side": checkage_side,
        "sort_order": sort_order,
    }


def _column_dict(row: NaqshaBayCustomColumn) -> dict[str, Any]:
    return {
        "id": row.id,
        "column_key": row.column_key,
        "label_en": row.label_en,
        "label_ur": row.label_ur,
        "source": row.source,
        "source_field": row.source_field,
        "formula": row.formula,
        "include_in_checkage": bool(row.include_in_checkage),
        "checkage_side": row.checkage_side,
        "sort_order": row.sort_order,
    }


def list_bay_custom_columns() -> list[dict[str, Any]]:
    """Return the saved global Bay custom columns in display order."""
    with SessionLocal() as session:
        rows = session.scalars(
            select(NaqshaBayCustomColumn).order_by(
                NaqshaBayCustomColumn.sort_order,
                NaqshaBayCustomColumn.id,
            )
        ).all()
        return [_column_dict(row) for row in rows]


def _unique_column_key(
    session, desired: str, *, allow_id: int | None = None
) -> str:
    base = desired[:_MAX_COLUMN_KEY_LENGTH]
    candidate = base
    number = 2
    while True:
        row = session.scalar(
            select(NaqshaBayCustomColumn).where(
                NaqshaBayCustomColumn.column_key == candidate
            )
        )
        if row is None or (allow_id is not None and row.id == allow_id):
            return candidate
        candidate = f"{base}_{number}"[:_MAX_COLUMN_KEY_LENGTH]
        number += 1


def add_bay_custom_column(values: Any) -> dict[str, Any]:
    """Create one global Bay custom column with validated source/formula."""
    normalized = _normalize_custom_column(values)
    with SessionLocal.begin() as session:
        normalized["column_key"] = _unique_column_key(
            session, normalized["column_key"]
        )
        if not normalized.get("sort_order"):
            highest = session.scalars(
                select(NaqshaBayCustomColumn.sort_order)
                .order_by(NaqshaBayCustomColumn.sort_order.desc())
            ).first()
            normalized["sort_order"] = int(highest or 0) + 1
        row = NaqshaBayCustomColumn(**normalized)
        session.add(row)
        session.flush()
        return _column_dict(row)


def update_bay_custom_column(
    column_id: int, values: Any
) -> dict[str, Any]:
    """Update one Bay custom column; unknown ids are reported explicitly."""
    with SessionLocal.begin() as session:
        row = session.get(NaqshaBayCustomColumn, column_id)
        if row is None:
            raise NaqshaBayError(f"Bay column {column_id} was not found.")
        if values is not None and not isinstance(values, dict):
            raise NaqshaBayError("Bay column settings must be a mapping.")
        combined = {**_column_dict(row), **(values or {})}
        normalized = _normalize_custom_column(
            combined, existing_key=row.column_key
        )
        normalized["column_key"] = _unique_column_key(
            session, normalized["column_key"], allow_id=row.id
        )
        for key, value in normalized.items():
            setattr(row, key, value)
        row.updated_at = utc_now()
        session.flush()
        return _column_dict(row)


def delete_bay_custom_column(column_id: int) -> bool:
    """Delete one Bay custom column definition. True when removed."""
    with SessionLocal.begin() as session:
        row = session.get(NaqshaBayCustomColumn, column_id)
        if row is None:
            return False
        session.delete(row)
    return True


def reorder_bay_custom_columns(column_keys: list[str]) -> list[dict[str, Any]]:
    """Persist a new display order; missing keys keep their previous order."""
    with SessionLocal.begin() as session:
        rows = session.scalars(select(NaqshaBayCustomColumn)).all()
        by_key = {row.column_key: row for row in rows}
        order = [
            by_key[key] for key in column_keys if key in by_key
        ]
        seen = {row.id for row in order}
        order.extend(row for row in rows if row.id not in seen)
        for index, row in enumerate(order, start=1):
            row.sort_order = index
        session.flush()
    return list_bay_custom_columns()


# ---------------------------------------------------------------------------
# Manual possession
# ---------------------------------------------------------------------------

def _decode_custom_values(raw: str | None) -> dict[str, str]:
    try:
        values = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in values.items()
        if str(key).strip()
    }


def _encode_custom_values(values: Any) -> str:
    if not isinstance(values, dict):
        return "{}"
    cleaned = {
        str(key): str(value).strip()
        for key, value in values.items()
        if str(key).strip() and str(value).strip()
    }
    return json.dumps(cleaned, ensure_ascii=False, sort_keys=True)


def _possession_dict(row: NaqshaBayPossession) -> dict[str, Any]:
    return {
        "id": row.id,
        "record_id": row.record_id,
        "owner_row_id": row.owner_row_id,
        "possession_text": row.possession_text,
        "possession_marla": row.possession_marla,
        "custom_values": _decode_custom_values(row.custom_values_json),
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def list_bay_possessions(record_id: int) -> dict[int, dict[str, Any]]:
    """Return manual possession/custom values keyed by owner-row id."""
    with SessionLocal() as session:
        rows = session.scalars(
            select(NaqshaBayPossession).where(
                NaqshaBayPossession.record_id == record_id
            )
        ).all()
        return {row.owner_row_id: _possession_dict(row) for row in rows}


def _parse_area_entry(raw: Any, label: str) -> Decimal | None:
    try:
        return naqsha_service.parse_area_marla(raw)
    except naqsha_service.NaqshaError as exc:
        raise NaqshaBayError(f"{label}: {exc}") from exc


def save_bay_possessions(
    record_id: int, entries: Any
) -> dict[int, dict[str, Any]]:
    """Upsert manual possession for one saved khewat.

    ``entries`` is a mapping ``owner_row_id -> {possession_text/custom_values}``
    or a list of dictionaries with ``owner_row_id``. Only owners belonging to
    the given khewat are accepted. A blank possession with no custom values
    removes the stored row rather than leaving an empty placeholder.
    """
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaBayError(f"Saved khewat {record_id} was not found.")
    owner_ids = {row["id"] for row in record["owner_rows"]}
    if isinstance(entries, dict):
        normalized_entries = []
        for key, value in entries.items():
            if not isinstance(value, dict):
                raise NaqshaBayError(
                    "Each possession entry must be a mapping."
                )
            normalized_entries.append({"owner_row_id": key, **value})
    elif isinstance(entries, (list, tuple)):
        normalized_entries = list(entries)
    else:
        raise NaqshaBayError("Bay possession entries must be a mapping or list.")

    prepared: dict[int, dict[str, Any]] = {}
    for entry in normalized_entries:
        if not isinstance(entry, dict):
            raise NaqshaBayError("Each possession entry must be a mapping.")
        try:
            owner_row_id = int(entry.get("owner_row_id"))
        except (TypeError, ValueError):
            raise NaqshaBayError("Each possession entry needs an owner row id.")
        if owner_row_id not in owner_ids:
            raise NaqshaBayError(
                f"Owner row {owner_row_id} does not belong to this khewat."
            )
        text = str(entry.get("possession_text") or "").strip()
        area = None
        raw_hidden = entry.get("possession_marla")
        if raw_hidden is not None and raw_hidden != "":
            try:
                area = _to_decimal(raw_hidden)
            except NaqshaBayError:
                area = None
            if area is not None and area < 0:
                raise NaqshaBayError("Possession area cannot be negative.")
        if area is None:
            area = _parse_area_entry(text, "Possession area")
        custom_values = _encode_custom_values(entry.get("custom_values"))
        prepared[owner_row_id] = {
            "possession_text": text,
            "possession_marla": area,
            "custom_values_json": custom_values,
        }

    with SessionLocal.begin() as session:
        existing = {
            row.owner_row_id: row
            for row in session.scalars(
                select(NaqshaBayPossession).where(
                    NaqshaBayPossession.record_id == record_id
                )
            ).all()
        }
        for owner_row_id, values in prepared.items():
            row = existing.get(owner_row_id)
            if (
                not values["possession_text"]
                and values["possession_marla"] is None
                and values["custom_values_json"] == "{}"
            ):
                if row is not None:
                    session.delete(row)
                continue
            if row is None:
                row = NaqshaBayPossession(
                    record_id=record_id,
                    owner_row_id=owner_row_id,
                    possession_text=values["possession_text"],
                    possession_marla=values["possession_marla"],
                    custom_values_json=values["custom_values_json"],
                )
                session.add(row)
            else:
                row.possession_text = values["possession_text"]
                row.possession_marla = values["possession_marla"]
                row.custom_values_json = values["custom_values_json"]
                row.updated_at = utc_now()
        session.flush()
    return list_bay_possessions(record_id)


# ---------------------------------------------------------------------------
# Calculation
# ---------------------------------------------------------------------------

def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise NaqshaBayError("A Bay numeric value cannot be a boolean.")
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NaqshaBayError(f"'{value}' is not a valid number.") from exc
    if not result.is_finite():
        raise NaqshaBayError(f"'{value}' is not a finite number.")
    return result


def _decimal_text(value: Decimal | None) -> str:
    if value is None:
        return ""
    return f"{value.normalize():f}"


def _area_text(
    value: Decimal | None, settings: dict[str, Any],
) -> str:
    """Render a marla area in the Bay setting's selected display format.

    ``marla`` keeps the exact decimal value. ``kmf`` converts to the familiar
    Kanal-Marla-Feet notation and keeps a negative sign for differences.
    """
    if value is None:
        return ""
    if (settings.get("area_format") or DEFAULT_BAY_SETTINGS["area_format"]) != "kmf":
        return _decimal_text(value)
    sign = "-" if value < 0 else ""
    area = LandArea(abs(value) * _AREA_SETTINGS.square_feet_per_marla)
    return f"{sign}{area.format(_AREA_SETTINGS)}"


def area_entry_text(value: Any, unit: str | None = None) -> str:
    """Return an exact, re-parseable entry string for a marla area.

    The possession box must never be filled with a bare decimal because the
    area parser reads a plain number as *kanal*. The shared helper uses
    Kanal-Marla-Feet when it round-trips exactly (for example 80 marla ->
    ``4-0-0``); otherwise the exact marla value is written with the explicit
    ``m`` suffix (for example ``25.4338m``). Pass ``unit`` to honour the
    developer's selected entry unit.
    """
    decimal_value = _to_decimal(value)
    if decimal_value is None:
        return ""
    return naqsha_service.format_area_entry(decimal_value, unit)


def possession_equals_ownership(
    possession: Any, owner: Any,
) -> bool:
    """True when a saved possession area exactly matches the owner's area."""
    if not isinstance(possession, dict) or not isinstance(owner, dict):
        return False
    try:
        saved = _to_decimal(possession.get("possession_marla"))
        ownership = _to_decimal(owner.get("area_marla"))
    except NaqshaBayError:
        return False
    return saved is not None and ownership is not None and saved == ownership


def _json_safe(value: Any) -> Any:
    """Convert Decimal values before a document is stored as JSON."""
    if isinstance(value, Decimal):
        return _decimal_text(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _sum_values(values: list[Decimal | None]) -> Decimal | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present, Decimal("0"))


def _custom_value(
    column: dict[str, Any],
    *,
    owner: dict[str, Any],
    possession: dict[str, Any],
    ownership: Decimal | None,
    possession_marla: Decimal | None,
    difference: Decimal | None,
    kami: Decimal | None,
    beshi: Decimal | None,
    land_total: Decimal | None,
    ownership_total: Decimal | None,
    possession_total: Decimal | None,
    formula_fields: set[str],
) -> tuple[Any, Decimal | None, str]:
    """Return (display value, numeric value, problem) for one custom column."""
    source = column.get("source")
    if source == "owner_field":
        value = owner.get(column.get("source_field") or "")
    elif source == "owner_custom":
        value = (owner.get("custom_values") or {}).get(
            column.get("source_field") or ""
        )
    elif source == "possession":
        value = possession_marla
    elif source == "ownership":
        value = ownership
    elif source == "difference":
        value = difference
    elif source == "kami":
        value = kami
    elif source == "beshi":
        value = beshi
    elif source == "manual":
        value = (possession.get("custom_values") or {}).get(
            column.get("column_key") or ""
        )
    elif source == "formula":
        values = {
            "ownership_marla": ownership,
            "possession_marla": possession_marla,
            "difference_marla": difference,
            "kami_marla": kami,
            "beshi_marla": beshi,
            "land_total_marla": land_total,
            "ownership_total_marla": ownership_total,
            "possession_total_marla": possession_total,
        }
        for key, raw in (owner.get("custom_values") or {}).items():
            try:
                values[key] = _to_decimal(raw)
            except NaqshaBayError:
                values.pop(key, None)
        values = {key: value for key, value in values.items() if value is not None}
        try:
            numeric = evaluate_formula(
                column.get("formula") or "", values, formula_fields
            )
        except NaqshaFormulaError as exc:
            return "", None, str(exc)
        return _decimal_text(numeric), numeric, ""
    else:
        return "", None, f"Unknown Bay column source '{source}'."

    if value is None or value == "":
        return "", None, ""
    try:
        numeric = _to_decimal(value)
    except NaqshaBayError:
        return str(value), None, ""
    return _decimal_text(numeric), numeric, ""


def build_bay_rows(
    record: dict[str, Any],
    *,
    possessions: dict[int, dict[str, Any]] | None = None,
    custom_columns: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate Bay rows and totals from saved data plus manual possession."""
    if not isinstance(record, dict) or record.get("id") is None:
        raise NaqshaBayError("Save the khewat before building a Bay form.")
    settings = settings or get_bay_settings()
    possessions = possessions or {}
    custom_columns = custom_columns or []
    formula_fields = bay_formula_fields()

    land_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("land_rows", [])
    ])
    ownership_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("owner_rows", [])
    ])
    possession_values = [
        _to_decimal((possessions.get(row["id"]) or {}).get("possession_marla"))
        for row in record.get("owner_rows", [])
    ]
    possession_total = _sum_values(possession_values)

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    for owner in record.get("owner_rows", []):
        saved = possessions.get(owner["id"]) or {}
        ownership = _to_decimal(owner.get("area_marla"))
        possession_marla = _to_decimal(saved.get("possession_marla"))
        problems: list[str] = []
        if possession_marla is None:
            difference = None
            kami = None
            beshi = None
            status = "missing"
            problems.append("Possession area is not entered.")
        elif ownership is None:
            difference = None
            kami = None
            beshi = None
            status = "missing"
            problems.append("Owner ownership area is not available.")
        else:
            difference = possession_marla - ownership
            kami = max(Decimal("0"), ownership - possession_marla)
            beshi = max(Decimal("0"), possession_marla - ownership)
            if difference == 0:
                status = "barabar"
            elif difference < 0:
                status = "kami"
            else:
                status = "beshi"

        column_values: dict[str, Any] = {}
        column_numeric: dict[str, Decimal | None] = {}
        checkage_ownership = Decimal("0")
        checkage_possession = Decimal("0")
        for column in custom_columns:
            display, numeric, problem = _custom_value(
                column,
                owner=owner,
                possession=saved,
                ownership=ownership,
                possession_marla=possession_marla,
                difference=difference,
                kami=kami,
                beshi=beshi,
                land_total=land_total,
                ownership_total=ownership_total,
                possession_total=possession_total,
                formula_fields=formula_fields,
            )
            column_values[column["column_key"]] = display
            column_numeric[column["column_key"]] = numeric
            if problem:
                problems.append(
                    f"{column.get('label_en') or column['column_key']}: {problem}"
                )
            if column.get("include_in_checkage") and numeric is not None:
                if column.get("checkage_side") == "ownership":
                    checkage_ownership += numeric
                else:
                    checkage_possession += numeric

        for problem in problems:
            warnings.append(
                f"{owner.get('owner_name') or 'Owner'}: {problem}"
            )
        rows.append({
            "owner_row_id": owner["id"],
            "owner_name": owner.get("owner_name") or "",
            "relation": owner.get("relation") or "",
            "parent_name": owner.get("parent_name") or "",
            "caste": owner.get("caste") or "",
            "share_text": owner.get("share_text_corrected")
            or owner.get("share_text") or "",
            "ownership_marla": ownership,
            "ownership_text": _area_text(ownership, settings),
            "possession_marla": possession_marla,
            "possession_text": (
                _area_text(possession_marla, settings)
                if possession_marla is not None
                else saved.get("possession_text") or ""
            ),
            "difference_marla": difference,
            "difference_text": _area_text(difference, settings),
            "kami_marla": kami,
            "kami_text": _area_text(kami, settings),
            "beshi_marla": beshi,
            "beshi_text": _area_text(beshi, settings),
            "status": status,
            "custom_values": column_values,
            "custom_numeric": column_numeric,
            "checkage_ownership_marla": checkage_ownership,
            "checkage_possession_marla": checkage_possession,
            "problems": problems,
        })

    effective_ownership = (ownership_total or Decimal("0")) + sum(
        (row["checkage_ownership_marla"] for row in rows), Decimal("0")
    )
    effective_possession = (possession_total or Decimal("0")) + sum(
        (row["checkage_possession_marla"] for row in rows), Decimal("0")
    )
    if ownership_total is None and possession_total is None:
        checkage_status = "no data"
    elif ownership_total is None:
        checkage_status = "ownership missing"
    elif possession_total is None:
        checkage_status = "possession missing"
    elif effective_ownership == effective_possession:
        checkage_status = "valid"
    else:
        checkage_status = "mismatch"

    totals = {
        "ownership_total_marla": ownership_total,
        "ownership_total_text": _area_text(ownership_total, settings),
        "possession_total_marla": possession_total,
        "possession_total_text": _area_text(possession_total, settings),
        "kami_total_marla": _sum_values([row["kami_marla"] for row in rows]),
        "beshi_total_marla": _sum_values([row["beshi_marla"] for row in rows]),
        "effective_ownership_marla": effective_ownership,
        "effective_possession_marla": effective_possession,
        "checkage_difference_marla": effective_ownership - effective_possession,
        "checkage_status": checkage_status,
    }
    totals["kami_total_text"] = _area_text(totals["kami_total_marla"], settings)
    totals["beshi_total_text"] = _area_text(totals["beshi_total_marla"], settings)
    totals["checkage_difference_text"] = _area_text(
        totals["checkage_difference_marla"], settings,
    )
    return {
        "rows": rows,
        "totals": totals,
        "warnings": warnings,
        "settings": settings,
        "custom_columns": [dict(column) for column in custom_columns],
    }


def build_bay_document(
    record: dict[str, Any],
    *,
    possessions: dict[int, dict[str, Any]] | None = None,
    custom_columns: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the Bay document used by on-screen, PDF, and Excel output."""
    if not isinstance(record, dict) or record.get("id") is None:
        raise NaqshaBayError("Save the khewat before creating a Bay document.")
    settings = settings or get_bay_settings()
    result = build_bay_rows(
        record,
        possessions=(
            possessions
            if possessions is not None
            else list_bay_possessions(record["id"])
        ),
        custom_columns=(
            custom_columns
            if custom_columns is not None
            else list_bay_custom_columns()
        ),
        settings=settings,
    )
    return _json_safe({
        "document_type": BAY_DOCUMENT_TYPE,
        "snapshot_version": BAY_SNAPSHOT_VERSION,
        "record_id": int(record["id"]),
        "title": document_title(settings),
        "generated_at": (
            generated_at or utc_now()
        ).isoformat(),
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
            key: heading_for(key, settings) for key in BAY_HEADING_DEFAULTS
        },
        "previous_status": naqsha_service.build_previous_status(record),
        **result,
    })


# ---------------------------------------------------------------------------
# Frozen snapshot
# ---------------------------------------------------------------------------

def _snapshot_payload(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True)


def _snapshot_row_dict(row: NaqshaBaySnapshot) -> dict[str, Any]:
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


def create_or_refresh_bay_snapshot(record_id: int) -> dict[str, Any]:
    """Create or explicitly refresh the frozen Bay snapshot for one khewat."""
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaBayError(f"Saved khewat {record_id} was not found.")
    document = build_bay_document(record)
    payload = _snapshot_payload(document)
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaBaySnapshot).where(
                NaqshaBaySnapshot.record_id == record_id
            )
        )
        if row is None:
            row = NaqshaBaySnapshot(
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


def get_bay_snapshot(record_id: int) -> dict[str, Any] | None:
    """Return the saved Bay snapshot for a khewat, if one exists."""
    with SessionLocal() as session:
        row = session.scalar(
            select(NaqshaBaySnapshot).where(
                NaqshaBaySnapshot.record_id == record_id
            )
        )
        return _snapshot_row_dict(row) if row else None


def delete_bay_snapshot(record_id: int) -> bool:
    """Delete one saved Bay snapshot. True when a row was removed."""
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaBaySnapshot).where(
                NaqshaBaySnapshot.record_id == record_id
            )
        )
        if row is None:
            return False
        session.delete(row)
    return True
