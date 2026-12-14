"""Naqsha Alif / Bay / Jeem module — step 1 (developer objective).

Import land and owner records from the Punjab Zameen portal or
spreadsheets, validate and normalize them, and store them hierarchically
(District → Tehsil → Qanoongoi → Mauza → Khewat No.) so other modules can
reuse them later.

Two datasets are handled:

* Dataset A — Land Details: Khewat No., Khatoni No., Square No. (Murabba),
  Killa No., Type of Land (Qism Arazi), Area (Kanal-Marla-Sarsahi / sq ft).
* Dataset B — Owner Details: Owner Name & relation/parentage, Caste
  (Qaum), Share (Hissa), Area according to share (Raqba). Extra portal
  columns are ignored.

Per khewat the service totals both datasets, compares them (checkage),
and recalculates every owner's share from their area against the khewat
total (Hissa correction), because portal share values are often corrupted.

Areas are normalized to exact decimal marla through the existing area
engine (``core.area_engine.parse_area_expression``), so K-M-F, "10k5m",
"5m", "100f", and plain kanal numbers are all accepted.

v0.2.34 (NAQ-1) adds sheet suggestions for multi-sheet workbooks and helper
functions for the page's dropdown/full-table column mapping choice. Suggestions
are only a starting point; the user always confirms the worksheet and mapping.
Completely blank source columns are detected so the table mapper can ignore
them or let the user assign a field later. v0.2.35 adds user-created custom
mapping fields: their definitions live in the additive ``app_settings`` JSON
table, while each row's custom values are saved as JSON on that row so old
records are never rewritten. v0.2.36 adds whole-column manual values and
per-row corrections for fields missing or wrong in the source file; they are
applied before row building so preview, checkage, and saving all use them.
v0.2.37 adds actionable preview diagnostics and keeps the owner table visible
with its row errors instead of leaving a stale preview on screen. v0.2.38 also
reports owner rows whose mapped cells are all blank, so an empty Dataset B is
never mistaken for a successful preview. v0.2.39 gives every advisory issue a
unique reference number and only reports blank Dataset B rows when the mapped
source columns themselves have no data. v0.2.48 adds user-selected total/share
units and numerator/denominator sources, saves the calculation snapshot beside
each owner row, and shows exact (unrounded) totals in checkage warnings.
v0.2.49 adds opt-in rounding for the displayed/checkage totals, parsed areas
before storage, or display only. Scope, precision mode (global, fixed two
decimals, per-column), method (half-up, floor, ceiling), and decimal places
are validated here; identifiers are never rounded. Each saved khewat keeps its
rounding context so later views reproduce the same result, while legacy
records stay exact.
v0.2.50 adds blank-row fallbacks (so a Khewat No. can be supplied at any
stage without overwriting existing numbers) and user-marked required/optional
fields for both datasets. Required blanks produce advisory diagnostics but
do not block saving; the Khewat grouping key remains mandatory at save time.
"""

from __future__ import annotations

import csv
import io
import json
import re
from decimal import (
    Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP,
    localcontext,
)
from fractions import Fraction
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from core.area_engine import (
    AreaError,
    AreaSettings,
    LandArea,
    parse_area_expression,
)
from core.build_profile import BuildLimitError, limit
from core.database import SessionLocal
from core.models import (
    NaqshaLandRow,
    NaqshaOwnerRow,
    NaqshaRecord,
    NaqshaRecordHistory,
)
from core.search import like_pattern
from services.settings_service import get_setting, set_setting

# Hierarchy fields saved on every record (order matters for display).
LOCATION_FIELDS = ("district", "tehsil", "qanoongoi", "mauza", "province")

# Required columns per dataset (used for auto-mapping and validation).
LAND_FIELDS = (
    "khewat_no", "khatoni_no", "square_no", "killa_no", "land_type", "area",
)
OWNER_FIELDS = ("khewat_no", "owner_name", "caste", "share", "area")

LAND_FIELD_LABELS = {
    "khewat_no": "Khewat No.",
    "khatoni_no": "Khatoni No.",
    "square_no": "Square No. (Murabba)",
    "killa_no": "Killa No.",
    "land_type": "Type of Land (Qism Arazi)",
    "area": "Area (K-M-S / Sq. Ft.)",
}
OWNER_FIELD_LABELS = {
    "khewat_no": "Khewat No. (optional)",
    "owner_name": "Owner Name & Relation/Parentage",
    "caste": "Owner Caste (Qaum)",
    "share": "Owner Share (Hissa)",
    "area": "Owner Area according to share (Raqba)",
}

# Header keywords for auto-mapping (developer request: detect columns
# automatically, let the user override, and ignore everything else).
_LAND_FIELD_KEYWORDS = {
    "khewat_no": ("khewat", "khewt", "khatooni number field is separate"),
    "khatoni_no": ("khatoni", "khatooni"),
    "square_no": ("murabba", "square", "sq no", "sq. no"),
    "killa_no": ("killa", "kila", "killah"),
    "land_type": ("qism", "type of land", "land type", "class"),
    "area": ("raqba", "area", "kanal"),
}
_OWNER_FIELD_KEYWORDS = {
    "khewat_no": ("khewat", "khewt"),
    "owner_name": ("name of owner", "owner name", "name", "malik"),
    "caste": ("qaum", "caste", "biradari", "tribe"),
    "share": ("hissa", "share", "portion"),
    "area": ("raqba", "area according", "area"),
}
# Parentage markers copied from the portal (Name s/o d/o w/o Father).
_RELATION_PATTERN = re.compile(
    r"^(?P<name>.+?)\s*"
    r"(?:s/?/?o|s\.?o\.?|d/?/?o|d\.?o\.?|w/?/?o|w\.?o\.?|widow\s+of)\s*"
    r"(?P<rest>.+)$",
    re.IGNORECASE,
)
_RELATION_TOKENS = ("widow of", "s/o", "d/o", "w/o", "so", "do", "wo")

_AREA_SETTINGS = AreaSettings()
SARSAHI_PER_MARLA = Decimal(_AREA_SETTINGS.sarsahi_per_marla)

# Display units shared by the preview total rows and corrected-share controls.
# Square feet uses the configured square-feet-per-marla convention; kanal and
# sarsahi use the same AreaSettings values as the area engine.
AREA_UNITS = ("marla", "square_feet", "kanal", "sarsahi")
AREA_UNIT_LABELS = {
    "marla": "marla",
    "square_feet": "sq ft",
    "kanal": "kanal",
    "sarsahi": "sarsahi",
}
NUMERATOR_SOURCES = ("owner_area", "owner_total", "manual")
DENOMINATOR_SOURCES = (
    "land_total", "selected_land_rows", "owner_total", "manual",
)
NUMERATOR_SOURCE_LABELS = {
    "owner_area": "Each owner's Raqba",
    "owner_total": "Owner total",
    "manual": "Manual value",
}
DENOMINATOR_SOURCE_LABELS = {
    "land_total": "Whole khewat land total",
    "selected_land_rows": "Selected land rows",
    "owner_total": "Owner total",
    "manual": "Manual value",
}

# v0.2.49: user-selected area rounding. Identifiers (Khewat/Khatoni/Square/
# Killa) are never rounded; only area-bearing values and totals are.
ROUNDING_SCOPE_LABELS = {
    "display_checkage": "Round display + checkage (keep exact saved areas)",
    "stored_values": "Round parsed areas before totals/storage",
    "display_only": "Round display only (exact checkage)",
}
PRECISION_MODE_LABELS = {
    "global": "One method + decimals for all areas",
    "fixed_2": "One method, fixed 2 decimals",
    "per_column": "Separate method + decimals per area column",
}
ROUNDING_METHOD_LABELS = {
    "none": "No rounding (exact)",
    "round": "Round (half up)",
    "floor": "Floor",
    "ceiling": "Ceiling",
}
ROUNDING_COLUMNS = {
    "land_area": "Land Raqba",
    "owner_area": "Owner Raqba",
    "corrected_share": "Corrected share",
    "totals": "Totals / checkage",
}
NAQSHA_ROUNDING_KEY = "naqsha.rounding"
DEFAULT_NAQSHA_ROUNDING = {
    "scope": "display_checkage",
    "precision_mode": "global",
    "method": "none",
    "decimals": 2,
    "columns": {
        column: {"method": "none", "decimals": 2}
        for column in ROUNDING_COLUMNS
    },
}

# v0.2.53: persistent defaults for new Naqsha previews. Totals stay exact in
# marla internally; the unit controls how they are displayed. The defaults are
# deliberately conservative so existing previews keep their original wording.
NAQSHA_PREVIEW_DEFAULTS_KEY = "naqsha.preview_defaults"
NAQSHA_DIRECTION_LABELS = {
    "ltr": "Left to right (LTR)",
    "rtl": "Right to left (RTL)",
}
NAQSHA_DIRECTIONS = tuple(NAQSHA_DIRECTION_LABELS)
DEFAULT_NAQSHA_PREVIEW_DEFAULTS = {
    "totals_unit": "marla",
    "share_unit": "marla",
    "numerator_source": "owner_area",
    "denominator_source": "land_total",
    # Keep the pre-v0.2.53 summary wording (for example "10880 sq ft") unless
    # the user explicitly turns unit labels off in Settings.
    "show_totals_unit": True,
    "apply_defaults_on_clear": True,
    # v0.2.56: layout direction for the Naqsha preview, Alif dialog, and PDF.
    "direction": "ltr",
}

# v0.2.56: user-defined Excel-style merged header rows for the land and owner
# tables. Rows are stored as a list of cell dictionaries (text, colspan,
# rowspan); a colspan of 0 means "all remaining columns" (``~*`` in the
# editor). Each Alif snapshot keeps its own compiled copy.
NAQSHA_HEADER_TEMPLATES_KEY = "naqsha.header_templates"
HEADER_TABLE_KEYS = ("land", "owner")
DEFAULT_NAQSHA_HEADER_TEMPLATES = {"land": [], "owner": []}
HEADER_PLACEHOLDER_NAMES = (
    "province", "district", "tehsil", "qanoongoi", "mauza",
    "khewat_no", "khatoni_no", "land_total", "owner_total", "checkage",
)
_HEADER_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class NaqshaError(ValueError):
    """Raised when Naqsha data cannot be parsed, validated, or stored."""


# ---------------------------------------------------------------------------
# Dataset ingestion: pasted portal tables and spreadsheet files
# ---------------------------------------------------------------------------


def parse_pasted_table(text: Any) -> tuple[list[str], list[list[str]]]:
    """Parse a table pasted from the Punjab Zameen portal or a spreadsheet.

    Tab-separated lines (the portal's copy format) are split on tabs;
    otherwise comma-separated values are tried. The first non-empty line
    is the header row. Blank lines and columns are dropped.
    """
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    if not isinstance(text, str) or not text.strip():
        raise NaqshaError("Paste the table rows first — nothing to import.")
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip()]
    if len(lines) < 2:
        raise NaqshaError(
            "The pasted table needs a header row and at least one data row."
        )
    if "\t" in lines[0]:
        rows = [line.split("\t") for line in lines]
    else:
        try:
            rows = list(csv.reader(io.StringIO("\n".join(lines))))
        except csv.Error as exc:
            raise NaqshaError(
                "The pasted table could not be read as tab- or "
                f"comma-separated data: {exc}"
            ) from exc
    headers = [
        str(cell).replace("\xa0", " ").strip() for cell in rows[0]
    ]
    # Drop columns that are empty in the header AND every row (portal
    # copies often carry trailing tabs).
    column_count = max(len(row) for row in rows)
    keep = []
    for index in range(column_count):
        header = headers[index] if index < len(headers) else ""
        values = [row[index] for row in rows[1:] if index < len(row)]
        if header or any(str(value).strip() for value in values):
            keep.append(index)
    kept_headers = [headers[i] if i < len(headers) else f"Column {i + 1}" for i in keep]
    kept_rows = [
        [str(row[i]).replace("\xa0", " ").strip() if i < len(row) else "" for i in keep]
        for row in rows[1:]
    ]
    kept_rows = [row for row in kept_rows if any(cell for cell in row)]
    if not kept_rows:
        raise NaqshaError("The pasted table has no data rows under its header.")
    return kept_headers, kept_rows


def suggest_column_mapping(
    headers: Iterable[Any], dataset: str
) -> dict[str, int | None]:
    """Auto-map table columns to the required fields of one dataset.

    Headers are matched against field keywords (Qism, Khewat, Raqba, ...).
    Each field maps to at most one column and each column is used once;
    unrecognized columns are left unmapped and simply ignored. The result
    feeds the mapping UI where every assignment can be overridden.
    """
    keyword_map = (
        _LAND_FIELD_KEYWORDS if dataset == "land" else _OWNER_FIELD_KEYWORDS
    )
    fields = LAND_FIELDS if dataset == "land" else OWNER_FIELDS
    normalized = [
        re.sub(r"\s+", " ", str(header)).strip().casefold()
        for header in headers
    ]
    mapping: dict[str, int | None] = {field: None for field in fields}
    used: set[int] = set()
    # Exact keyword-in-header matches first, in field order.
    for field in fields:
        for keyword in keyword_map[field]:
            if any(
                keyword in header and index not in used
                for index, header in enumerate(normalized)
            ):
                mapping[field] = next(
                    index for index, header in enumerate(normalized)
                    if keyword in header and index not in used
                )
                used.add(mapping[field])
                break
    return mapping


# v0.2.34 (NAQ-1): workbook sheet choice and full-table mapping conversion.
# These helpers are deliberately pure so the UI can offer a suggestion without
# silently choosing a sheet or changing a saved import.
EMPTY_COLUMN_KEY = "__empty__"

# v0.2.35: user-created mapping fields. Definitions are global per dataset in
# the existing app_settings JSON table; values are snapshots on saved rows.
NAQSHA_CUSTOM_FIELDS_KEY = "naqsha.custom_fields"
CUSTOM_FIELD_PREFIX = "custom_"
_CUSTOM_DATASETS = ("land", "owner")
_MAX_CUSTOM_LABEL_LENGTH = 80
_MAX_CUSTOM_FIELDS_PER_DATASET = 50

# v0.2.50: user-marked required/optional fields. Stored overrides live in the
# existing app_settings JSON table; the defaults below preserve the original
# advisory behavior until the user changes a field.
NAQSHA_REQUIRED_FIELDS_KEY = "naqsha.required_fields"
_DEFAULT_REQUIRED_FIELDS: dict[str, dict[str, bool]] = {
    "land": {"khewat_no": True},
    "owner": {"owner_name": True, "area": True},
}

_SHEET_NAME_KEYWORDS = {
    "land": ("khasran", "khasra", "land", "arazi", "raqba", "murabba"),
    "owner": ("owner", "malkan", "malik", "hissa"),
}


def sheet_mapping_score(sheet: dict[str, Any], dataset: str) -> int:
    """Score how strongly one worksheet matches a Naqsha dataset.

    Required-header matches are the main signal; a suggestive worksheet name
    is only a tie-breaker. This is advisory — the page still asks the user to
    confirm the selected sheet before loading any rows.
    """
    mapping = suggest_column_mapping(sheet.get("headers", []), dataset)
    score = sum(1 for index in mapping.values() if index is not None)
    name = str(sheet.get("name", "")).strip().casefold()
    if any(word in name for word in _SHEET_NAME_KEYWORDS.get(dataset, ())):
        score += 1
    return score


def suggest_sheet_index(sheets: Iterable[dict[str, Any]], dataset: str) -> int:
    """Return the zero-based index of the most likely worksheet.

    An empty input returns 0 so callers can raise their own clear error. On a
    tie the first worksheet wins; nothing is mutated here.
    """
    materialized = list(sheets)
    if not materialized:
        return 0
    scores = [sheet_mapping_score(sheet, dataset) for sheet in materialized]
    return max(range(len(scores)), key=lambda index: scores[index])


def _builtin_fields_and_labels(dataset: str) -> tuple[tuple[str, ...], dict[str, str]]:
    if dataset == "land":
        return LAND_FIELDS, dict(LAND_FIELD_LABELS)
    if dataset == "owner":
        return OWNER_FIELDS, dict(OWNER_FIELD_LABELS)
    raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")


def _normalize_custom_definitions(values: Any) -> dict[str, list[dict[str, str]]]:
    """Sanitize stored/UI custom-field definitions without inventing keys."""
    result: dict[str, list[dict[str, str]]] = {
        dataset: [] for dataset in _CUSTOM_DATASETS
    }
    if not isinstance(values, dict):
        return result
    for dataset in _CUSTOM_DATASETS:
        raw_fields = values.get(dataset, [])
        if isinstance(raw_fields, (str, bytes)) or not isinstance(
            raw_fields, (list, tuple)
        ):
            continue
        builtin_labels = {
            label.casefold()
            for label in _builtin_fields_and_labels(dataset)[1].values()
        }
        seen_keys: set[str] = set()
        seen_labels: set[str] = set()
        for item in raw_fields:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            label = str(item.get("label") or "").strip()[:_MAX_CUSTOM_LABEL_LENGTH]
            if not key.startswith(CUSTOM_FIELD_PREFIX) or not label:
                continue
            folded = label.casefold()
            if key in seen_keys or folded in seen_labels or folded in builtin_labels:
                continue
            seen_keys.add(key)
            seen_labels.add(folded)
            result[dataset].append({"key": key, "label": label})
    return result


def _custom_definitions() -> dict[str, list[dict[str, str]]]:
    """Read custom-field definitions defensively from app settings."""
    return _normalize_custom_definitions(
        get_setting(NAQSHA_CUSTOM_FIELDS_KEY, {})
    )


def _coerce_custom_fields(
    dataset: str, custom_fields: Any,
) -> list[dict[str, str]]:
    """Accept explicit UI definitions, or read them from settings when absent."""
    if custom_fields is None:
        return get_custom_fields(dataset)
    if isinstance(custom_fields, (str, bytes)) or not isinstance(
        custom_fields, (list, tuple)
    ):
        return []
    return _normalize_custom_definitions({dataset: list(custom_fields)})[dataset]


def get_custom_fields(dataset: str) -> list[dict[str, str]]:
    """Return the saved custom fields for one dataset (``land``/``owner``)."""
    if dataset not in _CUSTOM_DATASETS:
        raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")
    return [dict(item) for item in _custom_definitions()[dataset]]


def add_custom_field(dataset: str, label: Any) -> dict[str, str]:
    """Create and persist one custom field; never duplicate a built-in name."""
    if dataset not in _CUSTOM_DATASETS:
        raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")
    clean = re.sub(r"\s+", " ", str(label or "")).strip()[:_MAX_CUSTOM_LABEL_LENGTH]
    if not clean:
        raise NaqshaError("Enter a name for the custom field.")
    definitions = _custom_definitions()
    builtin_labels = {
        value.casefold()
        for value in _builtin_fields_and_labels(dataset)[1].values()
    }
    existing_labels = {
        item["label"].casefold() for item in definitions[dataset]
    }
    if clean.casefold() in builtin_labels | existing_labels:
        raise NaqshaError(
            f"A field named '{clean}' already exists in this dataset."
        )
    if len(definitions[dataset]) >= _MAX_CUSTOM_FIELDS_PER_DATASET:
        raise NaqshaError(
            f"Only {_MAX_CUSTOM_FIELDS_PER_DATASET} custom fields are allowed "
            "per dataset."
        )
    used_keys = {item["key"] for item in definitions[dataset]}
    number = 1
    while (key := f"{CUSTOM_FIELD_PREFIX}{dataset}_{number}") in used_keys:
        number += 1
    created = {"key": key, "label": clean}
    definitions[dataset].append(created)
    try:
        set_setting(NAQSHA_CUSTOM_FIELDS_KEY, definitions)
    except Exception as exc:
        raise NaqshaError(f"Could not save the custom field: {exc}") from exc
    return dict(created)


def delete_custom_field(dataset: str, key: str) -> bool:
    """Remove a custom-field definition; saved row values stay untouched."""
    if dataset not in _CUSTOM_DATASETS:
        raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")
    definitions = _custom_definitions()
    remaining = [
        item for item in definitions[dataset]
        if item["key"] != str(key or "").strip()
    ]
    if len(remaining) == len(definitions[dataset]):
        return False
    definitions[dataset] = remaining
    try:
        set_setting(NAQSHA_CUSTOM_FIELDS_KEY, definitions)
    except Exception as exc:
        raise NaqshaError(f"Could not remove the custom field: {exc}") from exc
    return True


def fields_for_dataset(
    dataset: str, custom_fields: Any = None,
) -> tuple[str, ...]:
    """Built-in fields followed by saved custom field keys, in display order."""
    builtin, _labels = _builtin_fields_and_labels(dataset)
    return tuple(builtin) + tuple(
        item["key"] for item in _coerce_custom_fields(dataset, custom_fields)
    )


def field_labels(
    dataset: str, custom_fields: Any = None,
) -> dict[str, str]:
    """Labels for built-in and custom fields, used by mapping dropdowns."""
    _fields, labels = _builtin_fields_and_labels(dataset)
    for item in _coerce_custom_fields(dataset, custom_fields):
        labels[item["key"]] = item["label"]
    return labels


def get_field_requirements(
    dataset: str, custom_fields: Any = None,
) -> dict[str, bool]:
    """Return required flags for every field of one dataset.

    Defaults preserve the existing behavior (Khewat for land; Owner Name and
    Raqba for owners). Saved settings override a field only when both the
    field and the boolean value are valid; stale or malformed settings are
    ignored rather than silently changing a user's workflow.
    """
    if dataset not in _CUSTOM_DATASETS:
        raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")
    fields = fields_for_dataset(dataset, custom_fields)
    requirements = dict(_DEFAULT_REQUIRED_FIELDS.get(dataset, {}))
    stored = get_setting(NAQSHA_REQUIRED_FIELDS_KEY, {})
    overrides = stored.get(dataset) if isinstance(stored, dict) else None
    if isinstance(overrides, dict):
        for field, value in overrides.items():
            if field in fields and isinstance(value, bool):
                requirements[field] = value
    return {field: requirements.get(field, False) for field in fields}


def set_field_requirement(
    dataset: str, field: str, required: bool, custom_fields: Any = None,
) -> dict[str, bool]:
    """Persist one field's required/optional flag and return all flags."""
    if dataset not in _CUSTOM_DATASETS:
        raise NaqshaError(f"Unknown Naqsha dataset '{dataset}'.")
    if field not in fields_for_dataset(dataset, custom_fields):
        raise NaqshaError(f"Unknown field '{field}' for dataset '{dataset}'.")
    stored = get_setting(NAQSHA_REQUIRED_FIELDS_KEY, {})
    updated_all = dict(stored) if isinstance(stored, dict) else {}
    dataset_flags = updated_all.get(dataset)
    updated_flags = dict(dataset_flags) if isinstance(dataset_flags, dict) else {}
    updated_flags[field] = bool(required)
    updated_all[dataset] = updated_flags
    try:
        set_setting(NAQSHA_REQUIRED_FIELDS_KEY, updated_all)
    except Exception as exc:
        raise NaqshaError(
            f"Could not save the field requirement: {exc}"
        ) from exc
    return get_field_requirements(dataset, custom_fields)


def mapping_to_column_fields(
    mapping: dict[str, int | None], dataset: str, custom_fields: Any = None,
) -> dict[int, str]:
    """Invert ``field -> column`` into ``column -> field`` for grid editing."""
    fields = fields_for_dataset(dataset, custom_fields)
    return {
        column: field for field in fields
        if (column := mapping.get(field)) is not None and column >= 0
    }


def find_empty_columns(
    headers: Iterable[Any], rows: Iterable[Iterable[Any]],
) -> set[int]:
    """Return zero-based columns whose data cells are all blank.

    Header text is used only to size the table: a named column with no data is
    still empty, while a blank header over populated cells is not. This lets
    the full-table mapper ignore placeholder/export columns automatically
    without discarding the user's ability to assign them later.
    """
    header_list = list(headers)
    column_count = len(header_list)
    has_value = [False] * column_count
    for row in rows:
        if len(row) > column_count:
            column_count = len(row)
            has_value.extend([False] * (column_count - len(has_value)))
        for index, value in enumerate(row):
            if not has_value[index] and str(value).strip():
                has_value[index] = True
    return {
        index for index, found in enumerate(has_value) if not found
    }


def column_fields_to_mapping(
    column_fields: dict[int, str | None], dataset: str,
    custom_fields: Any = None,
) -> tuple[dict[str, int | None], list[str]]:
    """Convert grid ``column -> field`` choices back to the row-builder mapping.

    Invalid fields, negative columns, and duplicate field assignments are
    ignored and returned as warnings; custom fields are validated against the
    saved definitions so stale keys cannot silently create new columns.
    """
    fields = fields_for_dataset(dataset, custom_fields)
    labels = field_labels(dataset, custom_fields)
    mapping: dict[str, int | None] = {field: None for field in fields}
    warnings: list[str] = []
    claimed_fields: dict[str, int] = {}
    claimed_columns: dict[int, str] = {}
    for column in sorted(column_fields):
        field = column_fields[column]
        if not field or field == EMPTY_COLUMN_KEY:
            continue
        if not isinstance(column, int) or column < 0:
            warnings.append(f"Ignored an invalid column for {labels.get(field, field)}.")
            continue
        if field not in fields:
            warnings.append(f"Ignored unknown field '{field}' in column {column + 1}.")
            continue
        if field in claimed_fields:
            warnings.append(
                f"{labels[field]} is already assigned to column "
                f"{claimed_fields[field] + 1}; column {column + 1} was ignored."
            )
            continue
        if column in claimed_columns:
            warnings.append(
                f"Column {column + 1} is already assigned to "
                f"{labels[claimed_columns[column]]}; {labels[field]} was ignored."
            )
            continue
        mapping[field] = column
        claimed_fields[field] = column
        claimed_columns[column] = field
    return mapping, warnings


def apply_naqsha_corrections(
    headers: list[Any],
    rows: list[list[Any]],
    mapping: dict[str, int | None],
    *,
    dataset: str,
    custom_fields: Any = None,
    manual_values: dict[str, Any] | None = None,
    blank_fallbacks: dict[str, Any] | None = None,
    row_overrides: dict[int | str, dict[str, Any]] | None = None,
    row_numbers: Iterable[Any] | None = None,
    empty_columns: set[int] | None = None,
) -> dict[str, Any]:
    """Apply whole-column and per-row manual values without mutating inputs.

    A whole-column value is used only when the field has no usable source
    column (unmapped, out of range, or marked empty). It is appended as a
    virtual column, or written into a column the user explicitly marked
    empty. A blank fallback fills only cells that are still blank after the
    whole-column pass, so an existing Khewat No. is never overwritten. A row
    override is applied last and always wins for that row, including on
    virtual columns. Blank row values clear the cell; blank whole-column
    values are ignored so an empty box cannot erase source data.

    The returned mapping/headers/rows feed the existing row builders, so
    grouping, area parsing, custom snapshots, and saving need no separate
    correction path.
    """
    fields = fields_for_dataset(dataset, custom_fields)
    labels = field_labels(dataset, custom_fields)
    effective_headers = [str(header or "") for header in headers]
    effective_rows = [
        [str(cell or "") if cell is not None else "" for cell in row]
        for row in rows
    ]
    effective_mapping = {field: mapping.get(field) for field in fields}
    effective_empty = set(empty_columns or ())
    warnings: list[str] = []
    virtual_columns: dict[int, str] = {}
    next_virtual = len(effective_headers)

    def usable_column(field: str, *, allow_virtual: bool = True) -> int | None:
        column = effective_mapping.get(field)
        if column is None or column < 0 or column >= len(effective_headers):
            return None
        if column in effective_empty:
            return None
        if not allow_virtual and column in virtual_columns:
            return None
        return column

    def ensure_virtual_column(field: str) -> int:
        nonlocal next_virtual
        column = next_virtual
        next_virtual += 1
        effective_headers.append(labels.get(field, field))
        for row in effective_rows:
            row.append("")
        effective_mapping[field] = column
        virtual_columns[column] = field
        return column

    def column_for_correction(field: str) -> int:
        column = usable_column(field)
        if column is not None:
            return column
        current = effective_mapping.get(field)
        if current is not None and 0 <= current < len(effective_headers):
            # The user marked this column empty/ignored; reuse it rather than
            # adding a second column for the same field.
            effective_empty.discard(current)
            effective_headers[current] = labels.get(field, field)
            return current
        return ensure_virtual_column(field)

    for field, raw_value in (manual_values or {}).items():
        if field not in fields:
            warnings.append(f"Ignored manual value for unknown field '{field}'.")
            continue
        value = _clean_cell(raw_value)
        if not value:
            continue
        if usable_column(field, allow_virtual=False) is not None:
            # A populated source column wins; use a row override to change it.
            # Virtual columns created by earlier row edits are not a source
            # column, so a whole-column value may still fill them.
            continue
        column = column_for_correction(field)
        for row in effective_rows:
            while len(row) <= column:
                row.append("")
            row[column] = value

    for field, raw_value in (blank_fallbacks or {}).items():
        if field not in fields:
            warnings.append(f"Ignored blank fallback for unknown field '{field}'.")
            continue
        value = _clean_cell(raw_value)
        if not value:
            continue
        column = usable_column(field, allow_virtual=False)
        if column is None:
            column = column_for_correction(field)
        for row in effective_rows:
            while len(row) <= column:
                row.append("")
            if not _clean_cell(row[column]):
                row[column] = value

    numbers = (
        list(row_numbers) if row_numbers is not None
        else list(range(2, len(effective_rows) + 2))
    )
    number_to_offset: dict[int, int] = {}
    for offset, raw_number in enumerate(numbers):
        try:
            number = int(raw_number)
        except (TypeError, ValueError):
            continue
        number_to_offset.setdefault(number, offset)

    for raw_number, changes in (row_overrides or {}).items():
        try:
            number = int(raw_number)
        except (TypeError, ValueError):
            warnings.append(f"Ignored correction for invalid row '{raw_number}'.")
            continue
        offset = number_to_offset.get(number)
        if offset is None or offset >= len(effective_rows):
            warnings.append(
                f"Row {number} is not in the loaded data; correction ignored."
            )
            continue
        if isinstance(changes, (str, bytes)) or not isinstance(changes, dict):
            warnings.append(f"Ignored invalid correction for row {number}.")
            continue
        for field, raw_value in changes.items():
            if field not in fields:
                warnings.append(f"Row {number}: ignored unknown field '{field}'.")
                continue
            column = column_for_correction(field)
            row = effective_rows[offset]
            while len(row) <= column:
                row.append("")
            row[column] = _clean_cell(raw_value)

    return {
        "headers": effective_headers,
        "rows": effective_rows,
        "mapping": effective_mapping,
        "empty_columns": effective_empty,
        "virtual_columns": virtual_columns,
        "warnings": warnings,
    }


def parse_owner_name(raw: Any) -> tuple[str, str, str]:
    """Split '[Owner] s/o|d/o|w/o|widow of [Parent]' into its parts.

    The relation token is stored lowercase ("s/o", "d/o", "w/o",
    "widow of"). An unparseable value keeps the whole text as the name.
    """
    text = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not text:
        return "", "", ""
    match = _RELATION_PATTERN.match(text)
    if not match:
        return text, "", ""
    name = match.group("name").strip(" -:،")
    rest = match.group("rest").strip(" -:،")
    lowered = text.casefold()
    relation = ""
    for token in _RELATION_TOKENS:
        if token in lowered:
            relation = token
            break
    if relation == "so":
        relation = "s/o"
    elif relation == "do":
        relation = "d/o"
    elif relation == "wo":
        relation = "w/o"
    return name, relation, rest


def parse_area_marla(raw: Any) -> Decimal | None:
    """Normalize an area cell to exact decimal marla (None when blank).

    Accepts K-M-F ("10-10-0"), "10k5m", "5m", "100f", and plain kanal
    numbers — the same formats the deed parties use. Raises
    :class:`NaqshaError` for text that looks like an area but cannot be
    parsed, so preview problems are explicit per row.
    """
    text = str(raw or "").replace("\xa0", " ").strip()
    if not text:
        return None
    try:
        return parse_area_expression(text, settings=_AREA_SETTINGS)
    except AreaError as exc:
        raise NaqshaError(f"Cannot read the area '{text}': {exc}") from exc


def _clean_cell(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _custom_values_from_mapping(
    row: list[Any], mapping: dict[str, int | None],
) -> dict[str, str]:
    """Snapshot mapped custom-field cells as plain text key/value pairs."""
    return {
        field: _clean_cell(_cell(row, mapping.get(field)))
        for field, column in mapping.items()
        if field.startswith(CUSTOM_FIELD_PREFIX) and column is not None
        and column >= 0
    }


def build_land_rows(
    headers: list[str], rows: list[list[Any]], mapping: dict[str, int | None],
    *, required_fields: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Turn mapped land-dataset rows into normalized row dictionaries.

    Every row keeps its original table position (``row_number``) so import
    problems can be reported with useful row numbers. A blank Khewat No. is a
    row problem only while that field is marked required.
    """
    requirements = (
        get_field_requirements("land")
        if required_fields is None else required_fields
    )
    khewat_required = requirements.get("khewat_no", True)
    parsed: list[dict[str, Any]] = []
    for position, row in enumerate(rows, start=2):  # header is row 1
        values = {field: _clean_cell(_cell(row, mapping.get(field))) for field in LAND_FIELDS}
        area_marla: Decimal | None = None
        problem = ""
        try:
            area_marla = parse_area_marla(values["area"])
        except NaqshaError as exc:
            problem = str(exc)
        if not values["khewat_no"] and khewat_required:
            problem = problem or "Khewat No. is empty — the row cannot be grouped."
        parsed.append({
            "row_number": position,
            "khewat_no": values["khewat_no"],
            "khatoni_no": values["khatoni_no"],
            "square_no": values["square_no"],
            "killa_no": values["killa_no"],
            "land_type": values["land_type"],
            "area_text": values["area"],
            "area_marla": area_marla,
            "custom_values": _custom_values_from_mapping(row, mapping),
            "problem": problem,
        })
    return parsed


def build_owner_rows(
    headers: list[str], rows: list[list[Any]], mapping: dict[str, int | None],
) -> list[dict[str, Any]]:
    """Turn mapped owner-dataset rows into normalized row dictionaries.

    The Khewat column is optional: when the owner table carries one, rows
    are paired with the matching land khewat; otherwise they attach to the
    only khewat of the land dataset (see ``build_naqsha_preview``).
    """
    parsed: list[dict[str, Any]] = []
    for position, row in enumerate(rows, start=2):
        values = {field: _clean_cell(_cell(row, mapping.get(field))) for field in OWNER_FIELDS}
        name, relation, parent = parse_owner_name(values["owner_name"])
        area_marla: Decimal | None = None
        problem = ""
        try:
            area_marla = parse_area_marla(values["area"])
        except NaqshaError as exc:
            problem = str(exc)
        parsed.append({
            "row_number": position,
            "khewat_no": values["khewat_no"],
            "owner_name": name,
            "relation": relation,
            "parent_name": parent,
            "owner_name_raw": values["owner_name"],
            "caste": values["caste"],
            "share_text": values["share"],
            "area_text": values["area"],
            "area_marla": area_marla,
            "custom_values": _custom_values_from_mapping(row, mapping),
            "problem": problem,
        })
    return parsed


def _cell(row: list[Any], index: int | None) -> Any:
    if index is None or index < 0 or index >= len(row):
        return ""
    return row[index]


_LAND_FIELD_ROW_KEYS = {
    "khewat_no": "khewat_no",
    "khatoni_no": "khatoni_no",
    "square_no": "square_no",
    "killa_no": "killa_no",
    "land_type": "land_type",
    "area": "area_text",
}
_OWNER_FIELD_ROW_KEYS = {
    "khewat_no": "khewat_no",
    "owner_name": "owner_name_raw",
    "caste": "caste",
    "share": "share_text",
    "area": "area_text",
}


def _row_field_text(row: dict[str, Any], dataset: str, field: str) -> str:
    """Read a field's source text from a normalized row for required checks."""
    if str(field).startswith(CUSTOM_FIELD_PREFIX):
        return _clean_cell((row.get("custom_values") or {}).get(field))
    keys = _LAND_FIELD_ROW_KEYS if dataset == "land" else _OWNER_FIELD_ROW_KEYS
    return _clean_cell(row.get(keys.get(field, field)))


# ---------------------------------------------------------------------------
# Per-khewat calculations: totals, checkage, share normalization
# ---------------------------------------------------------------------------


def _decimal_or_none(value: Any) -> Decimal | None:
    """Normalize numeric caller inputs to Decimal without float rounding."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def normalize_rounding_options(raw: Any = None) -> dict[str, Any]:
    """Validate user rounding choices with exact-safe defaults."""
    source = raw if isinstance(raw, dict) else {}
    scope = str(source.get("scope") or DEFAULT_NAQSHA_ROUNDING["scope"])
    precision_mode = str(
        source.get("precision_mode")
        or DEFAULT_NAQSHA_ROUNDING["precision_mode"]
    )
    method = str(source.get("method") or DEFAULT_NAQSHA_ROUNDING["method"])
    if scope not in ROUNDING_SCOPE_LABELS:
        scope = DEFAULT_NAQSHA_ROUNDING["scope"]
    if precision_mode not in PRECISION_MODE_LABELS:
        precision_mode = DEFAULT_NAQSHA_ROUNDING["precision_mode"]
    if method not in ROUNDING_METHOD_LABELS:
        method = DEFAULT_NAQSHA_ROUNDING["method"]

    def safe_decimals(value: Any) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return int(DEFAULT_NAQSHA_ROUNDING["decimals"])
        return max(0, min(6, number))

    columns: dict[str, dict[str, Any]] = {}
    raw_columns = source.get("columns")
    raw_columns = raw_columns if isinstance(raw_columns, dict) else {}
    for column in ROUNDING_COLUMNS:
        spec = raw_columns.get(column)
        spec = spec if isinstance(spec, dict) else {}
        column_method = str(spec.get("method") or method)
        if column_method not in ROUNDING_METHOD_LABELS:
            column_method = method
        columns[column] = {
            "method": column_method,
            "decimals": safe_decimals(
                spec.get("decimals", source.get("decimals", 2))
            ),
        }
    return {
        "scope": scope,
        "precision_mode": precision_mode,
        "method": method,
        "decimals": safe_decimals(source.get("decimals", 2)),
        "columns": columns,
    }


def get_rounding_options() -> dict[str, Any]:
    """Return the stored Naqsha rounding preference, or safe defaults."""
    return normalize_rounding_options(
        get_setting(NAQSHA_ROUNDING_KEY, DEFAULT_NAQSHA_ROUNDING)
    )


def save_rounding_options(raw: Any) -> dict[str, Any]:
    """Persist a validated rounding preference in the additive settings table."""
    normalized = normalize_rounding_options(raw)
    set_setting(NAQSHA_ROUNDING_KEY, normalized)
    return normalized


def normalize_naqsha_preview_defaults(raw: Any = None) -> dict[str, Any]:
    """Validate persistent defaults for new Naqsha preview controls."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_NAQSHA_PREVIEW_DEFAULTS

    def choice(key: str, allowed: tuple[str, ...]) -> str:
        value = str(source.get(key) or defaults[key])
        return value if value in allowed else str(defaults[key])

    def flag(key: str) -> bool:
        value = source.get(key, defaults[key])
        if isinstance(value, bool):
            return value
        text = str(value or "").strip().casefold()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off"}:
            return False
        return bool(defaults[key])

    return {
        "totals_unit": choice("totals_unit", AREA_UNITS),
        "share_unit": choice("share_unit", AREA_UNITS),
        "numerator_source": choice(
            "numerator_source", NUMERATOR_SOURCES
        ),
        "denominator_source": choice(
            "denominator_source", DENOMINATOR_SOURCES
        ),
        "show_totals_unit": flag("show_totals_unit"),
        "apply_defaults_on_clear": flag("apply_defaults_on_clear"),
        "direction": choice("direction", NAQSHA_DIRECTIONS),
    }


def get_naqsha_preview_defaults() -> dict[str, Any]:
    """Return saved Naqsha preview defaults, or safe built-in defaults."""
    return normalize_naqsha_preview_defaults(
        get_setting(
            NAQSHA_PREVIEW_DEFAULTS_KEY, DEFAULT_NAQSHA_PREVIEW_DEFAULTS
        )
    )


def set_naqsha_preview_defaults(raw: Any) -> dict[str, Any]:
    """Persist validated Naqsha preview defaults in ``app_settings``."""
    normalized = normalize_naqsha_preview_defaults(raw)
    set_setting(NAQSHA_PREVIEW_DEFAULTS_KEY, normalized)
    return normalized


def reset_naqsha_preview_defaults() -> dict[str, Any]:
    """Restore the conservative built-in Naqsha preview defaults."""
    return set_naqsha_preview_defaults(DEFAULT_NAQSHA_PREVIEW_DEFAULTS)


def _clean_header_cell(value: Any) -> dict[str, Any]:
    """Coerce one header cell from JSON or editor input into a safe cell."""
    source = value if isinstance(value, dict) else {"text": value}
    raw_colspan = source.get("colspan", 1)
    if str(raw_colspan).strip() == "*":
        colspan = 0
    else:
        try:
            colspan = int(raw_colspan)
        except (TypeError, ValueError):
            colspan = 1
    try:
        rowspan = int(source.get("rowspan", 1))
    except (TypeError, ValueError):
        rowspan = 1
    return {
        "text": str(source.get("text") or ""),
        "colspan": max(0, colspan),
        "rowspan": max(1, rowspan),
    }


def _parse_header_cell_token(token: str) -> dict[str, Any]:
    """Read one ``Text ~colspan ^rowspan`` cell from the header editor."""
    text = str(token or "").strip()
    colspan = 1
    rowspan = 1
    # Both directives may appear, in either order, at the end of the cell.
    for _ in range(3):
        match = re.search(r"\s*~(\*|\d+)\s*$", text)
        if match:
            raw = match.group(1)
            colspan = 0 if raw == "*" else max(0, int(raw))
            text = text[: match.start()].rstrip()
            continue
        match = re.search(r"\s*\^(\d+)\s*$", text)
        if match:
            rowspan = max(1, int(match.group(1)))
            text = text[: match.start()].rstrip()
            continue
        break
    return {"text": text, "colspan": colspan, "rowspan": rowspan}


def expand_naqsha_header_rows(
    rows: list[list[dict[str, Any]]],
    auto_headers: list[str],
) -> list[list[dict[str, Any] | None]] | None:
    """Place merged-header cells into a grid matching the real columns.

    ``auto_headers`` are the table's normal column labels. Cells are placed
    left-to-right while skipping positions already covered by a rowspan. The
    final header row receives the normal label for every column the template
    does not cover, so a short template still labels the remaining columns.
    Returns ``None`` when the template cannot fit (for example because an
    explicit colspan is wider than the table), letting callers fall back to
    the automatic single-row header instead of dropping data.
    """
    width = len(auto_headers)
    if not rows or width <= 0:
        return None
    row_count = len(rows)
    grid: list[list[dict[str, Any] | None]] = [
        [None] * width for _ in range(row_count)
    ]
    covered = [[False] * width for _ in range(row_count)]
    for row_index, row in enumerate(rows):
        column = 0
        for cell in row:
            while column < width and (
                covered[row_index][column]
                or grid[row_index][column] is not None
            ):
                column += 1
            if column >= width:
                return None
            colspan = int(cell.get("colspan", 1) or 0)
            if colspan == 0:
                colspan = width - column
            if colspan <= 0 or column + colspan > width:
                return None
            rowspan = max(1, int(cell.get("rowspan", 1) or 1))
            if row_index + rowspan > row_count:
                return None
            for row_offset in range(rowspan):
                for column_offset in range(colspan):
                    target_row = row_index + row_offset
                    target_column = column + column_offset
                    if (
                        covered[target_row][target_column]
                        or grid[target_row][target_column] is not None
                    ):
                        return None
            grid[row_index][column] = {
                "text": str(cell.get("text") or ""),
                "colspan": colspan,
                "rowspan": rowspan,
            }
            for row_offset in range(rowspan):
                for column_offset in range(colspan):
                    if row_offset or column_offset:
                        covered[row_index + row_offset][
                            column + column_offset
                        ] = True
            column += colspan
    last_row = row_count - 1
    for column in range(width):
        if grid[last_row][column] is None and not covered[last_row][column]:
            grid[last_row][column] = {
                "text": auto_headers[column] if column < len(auto_headers) else "",
                "colspan": 1,
                "rowspan": 1,
            }
    for row_index in range(row_count):
        for column in range(width):
            if grid[row_index][column] is None and not covered[row_index][column]:
                grid[row_index][column] = {
                    "text": "", "colspan": 1, "rowspan": 1,
                }
    return grid


def _validate_naqsha_header_rows(rows: list[list[dict[str, Any]]]) -> None:
    """Reject header rows that cannot form a consistent merged grid."""
    if not rows:
        return
    width = 1
    for row in rows:
        row_width = 0
        for cell in row:
            colspan = int(cell.get("colspan", 1) or 0)
            row_width += 1 if colspan <= 0 else colspan
        width = max(width, row_width)
    if expand_naqsha_header_rows(rows, [str(i) for i in range(width)]) is None:
        raise NaqshaError(
            "The header rows do not form a consistent grid. Check the "
            "colspans, rowspans, and any '~*' cell."
        )


def parse_naqsha_header_rows(text: Any) -> list[list[dict[str, Any]]]:
    """Parse the Settings header editor into validated cell rows.

    One line is one header row and ``|`` separates cells. A cell may end with
    ``~N`` (span N columns), ``^N`` (span N rows), or ``~*`` (span all
    remaining columns). Directives can be combined, for example
    ``Land details ~4 | Khewat ^2``.
    """
    if isinstance(text, (list, tuple)):
        rows = [
            [_clean_header_cell(cell) for cell in row]
            for row in text if isinstance(row, (list, tuple))
        ]
        _validate_naqsha_header_rows(rows)
        return rows
    rows: list[list[dict[str, Any]]] = []
    for line_number, raw_line in enumerate(str(text or "").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        cells = [
            _parse_header_cell_token(token) for token in line.split("|")
        ]
        rest_positions = [
            index for index, cell in enumerate(cells)
            if cell["colspan"] == 0
        ]
        if len(rest_positions) > 1:
            raise NaqshaError(
                f"Header row {line_number}: use at most one '~*' cell."
            )
        if rest_positions and rest_positions[0] != len(cells) - 1:
            raise NaqshaError(
                f"Header row {line_number}: the '~*' cell must be last."
            )
        rows.append(cells)
    _validate_naqsha_header_rows(rows)
    return rows


def format_naqsha_header_rows(rows: list[list[dict[str, Any]]]) -> str:
    """Render stored header cells back into the Settings editor text."""
    lines: list[str] = []
    for row in rows or []:
        parts: list[str] = []
        for cell in row:
            text = str(cell.get("text") or "").replace("\n", " ").strip()
            colspan = int(cell.get("colspan", 1) or 0)
            rowspan = max(1, int(cell.get("rowspan", 1) or 1))
            if colspan == 0:
                text = f"{text} ~*".strip()
            elif colspan > 1:
                text = f"{text} ~{colspan}".strip()
            if rowspan > 1:
                text = f"{text} ^{rowspan}".strip()
            parts.append(text)
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def normalize_naqsha_header_templates(raw: Any) -> dict[str, list[list[dict[str, Any]]]]:
    """Validate and normalize both land/owner header templates."""
    source = raw if isinstance(raw, dict) else {}
    normalized: dict[str, list[list[dict[str, Any]]]] = {}
    for table in HEADER_TABLE_KEYS:
        value = source.get(table, [])
        if isinstance(value, str):
            rows = parse_naqsha_header_rows(value)
        elif isinstance(value, (list, tuple)):
            rows = [
                [_clean_header_cell(cell) for cell in row]
                for row in value if isinstance(row, (list, tuple))
            ]
            _validate_naqsha_header_rows(rows)
        else:
            rows = []
        normalized[table] = rows
    return normalized


def get_naqsha_header_templates() -> dict[str, list[list[dict[str, Any]]]]:
    """Return saved header templates, repairing malformed stored values."""
    stored = get_setting(
        NAQSHA_HEADER_TEMPLATES_KEY, DEFAULT_NAQSHA_HEADER_TEMPLATES
    )
    try:
        return normalize_naqsha_header_templates(stored)
    except NaqshaError:
        return {table: [] for table in HEADER_TABLE_KEYS}


def set_naqsha_header_templates(
    raw: Any,
) -> dict[str, list[list[dict[str, Any]]]]:
    """Persist validated merged-header templates in ``app_settings``."""
    normalized = normalize_naqsha_header_templates(raw)
    set_setting(NAQSHA_HEADER_TEMPLATES_KEY, normalized)
    return normalized


def reset_naqsha_header_templates() -> dict[str, list[list[dict[str, Any]]]]:
    """Remove both custom header templates (return to automatic headers)."""
    return set_naqsha_header_templates(DEFAULT_NAQSHA_HEADER_TEMPLATES)


def expand_header_placeholders(
    text: Any, values: dict[str, Any],
) -> tuple[str, list[str]]:
    """Replace ``{name}`` placeholders, preserving unknown ones for review."""
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return str(values[key])
        unknown.append(key)
        return match.group(0)

    return _HEADER_PLACEHOLDER.sub(replace, str(text or "")), unknown


def rounding_for_column(
    options: dict[str, Any] | None, column: str,
) -> tuple[str, int]:
    """Resolve the method/decimals that apply to one area-bearing column.

    In per-column mode, a ``none`` totals/checkage setting inherits the
    rounding when both Raqba columns use the same non-``none`` method and
    decimals. This keeps a tiny arithmetic artifact from surviving after the
    user rounds both area columns; a non-``none`` totals method always wins.
    If the two Raqba columns differ, there is no single precision to inherit
    and the configured totals method applies (exact when it is ``none``).
    """
    normalized = normalize_rounding_options(options)
    if normalized["precision_mode"] == "per_column":
        spec = normalized["columns"].get(
            column, {"method": normalized["method"],
                     "decimals": normalized["decimals"]}
        )
        if column == "totals" and spec["method"] == "none":
            land = normalized["columns"].get("land_area") or {}
            owner = normalized["columns"].get("owner_area") or {}
            if (
                land.get("method") not in (None, "", "none")
                and land.get("method") == owner.get("method")
                and land.get("decimals") == owner.get("decimals")
            ):
                return land["method"], land["decimals"]
        return spec["method"], spec["decimals"]
    if normalized["precision_mode"] == "fixed_2":
        return normalized["method"], 2
    return normalized["method"], normalized["decimals"]


def round_decimal(
    value: Decimal | None, method: str, decimals: int,
) -> Decimal | None:
    """Round a Decimal with an explicit method; ``none`` is unchanged."""
    if value is None or method == "none":
        return value
    rounder = {
        "round": ROUND_HALF_UP,
        "floor": ROUND_FLOOR,
        "ceiling": ROUND_CEILING,
    }.get(method)
    if rounder is None:
        return value
    quantum = Decimal(1).scaleb(-decimals)
    return value.quantize(quantum, rounding=rounder)


def rounded_marla(
    value: Decimal | None, options: dict[str, Any] | None, column: str,
) -> Decimal | None:
    """Round one normalized marla value for a named area column."""
    if options is None:
        return value
    method, decimals = rounding_for_column(options, column)
    return round_decimal(value, method, decimals)


def _share_rounding_snapshot(
    options: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Record the rounding actually applied to a corrected share."""
    if options is None:
        return None
    method, decimals = rounding_for_column(options, "corrected_share")
    return {"method": method, "decimals": decimals}


def prepare_rounding_rows(
    land_rows: list[dict[str, Any]],
    owner_rows: list[dict[str, Any]],
    options: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply the 'round parsed values' scope without mutating caller rows."""
    if not options or options.get("scope") != "stored_values":
        return land_rows, owner_rows
    return (
        [
            {
                **row,
                "area_marla": rounded_marla(
                    row.get("area_marla"), options, "land_area"
                ),
            }
            for row in land_rows
        ],
        [
            {
                **row,
                "area_marla": rounded_marla(
                    row.get("area_marla"), options, "owner_area"
                ),
            }
            for row in owner_rows
        ],
    )


def _decimal_text(value: Decimal) -> str:
    """Render a Decimal exactly, never in scientific notation."""
    return f"{value.normalize():f}"


def _share_display_text(value: Decimal) -> str:
    """Keep share display compact; exact values remain in the snapshot."""
    text = _decimal_text(value)
    if len(text) <= 18:
        return text
    with localcontext() as context:
        context.prec = max(30, len(value.as_tuple().digits) + 10)
        rounded = value.quantize(Decimal("0.000001"))
    return _decimal_text(rounded)


_SHARE_SIDE_LIMIT = 18


def _snapshot_marla(value: Any) -> Decimal | None:
    """Read an already-numeric share snapshot value as a Decimal.

    Snapshot fields hold plain marla numbers (for example ``"80"``). They must
    never be passed through the area parser, where a bare number means kanal.
    """
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return result if result.is_finite() else None


def _saved_share_is_compact(text: str) -> bool:
    """True when each side of a saved share is short enough to read."""
    if "/" not in text:
        return len(text) <= _SHARE_SIDE_LIMIT * 2
    numerator, denominator = text.split("/", 1)
    for side in (numerator, denominator):
        side = side.strip()
        for label in AREA_UNIT_LABELS.values():
            suffix = f" {label}"
            if side.endswith(suffix):
                side = side[: -len(suffix)].strip()
                break
        if len(side) > _SHARE_SIDE_LIMIT:
            return False
    return True


def format_share_ratio(
    numerator_marla: Decimal | None,
    denominator_marla: Decimal | None,
    unit: str = "marla",
) -> str:
    """Render a corrected share as a compact ratio in ``unit``.

    Whole values keep the familiar reduced fraction (``1/2``). Fractional
    values use a compact converted ratio (``25.433824/43``) instead of an
    unreadable exact reduced fraction.
    """
    numerator = _snapshot_marla(numerator_marla)
    denominator = _snapshot_marla(denominator_marla)
    if numerator is None or denominator is None or denominator <= 0:
        return ""
    if (
        numerator == numerator.to_integral_value()
        and denominator == denominator.to_integral_value()
    ):
        reduced = Fraction(numerator) / Fraction(denominator)
        return f"{reduced.numerator}/{reduced.denominator}"
    if unit not in AREA_UNIT_LABELS:
        unit = "marla"
    numerator_unit = _marla_to_unit(numerator, unit)
    denominator_unit = _marla_to_unit(denominator, unit)
    suffix = "" if unit == "marla" else f" {AREA_UNIT_LABELS[unit]}"
    return (
        f"{_share_display_text(numerator_unit)}/"
        f"{_share_display_text(denominator_unit)}{suffix}"
    )


def format_share_snapshot(
    owner_row: dict[str, Any] | None,
    unit: str | None = None,
) -> str:
    """Return a readable corrected share for a saved owner row.

    Older rows may have stored a huge exact fraction (for example
    ``1271691…/215000…``). The numerator/denominator marla values are kept in
    the saved ``share_calculation`` snapshot, so the display can be rebuilt
    compactly without changing the stored data. Already-short saved shares are
    kept unchanged for the saved unit (and for K-M-F, which has no ratio
    notation) unless a different unit is explicitly requested.
    """
    if not isinstance(owner_row, dict):
        return ""
    saved_text = str(
        owner_row.get("share_text_corrected")
        or owner_row.get("share_text") or ""
    ).strip()
    snapshot = owner_row.get("share_calculation")
    if not isinstance(snapshot, dict) or not snapshot:
        return saved_text
    snapshot_unit = str(snapshot.get("unit") or "marla").strip().lower()
    requested = (
        unit.strip().lower()
        if isinstance(unit, str) and unit.strip() else None
    )
    display_unit = requested or snapshot_unit
    compact = _saved_share_is_compact(saved_text)
    if compact and (display_unit == "kmf" or display_unit == snapshot_unit):
        return saved_text
    numerator = _snapshot_marla(snapshot.get("numerator_value_marla"))
    denominator = _snapshot_marla(snapshot.get("denominator_value_marla"))
    if numerator is None or denominator is None or denominator <= 0:
        return saved_text
    if display_unit == "kmf":
        return (
            f"{format_area_display(numerator, 'kmf')}/"
            f"{format_area_display(denominator, 'kmf')}"
        )
    if display_unit not in AREA_UNIT_LABELS:
        return saved_text
    result = calculate_corrected_share(
        owner_marla=numerator,
        land_total_marla=denominator,
        unit=display_unit,
        rounding=snapshot.get("rounding"),
    )
    text = str(result.get("share_text_corrected") or "")
    return text or saved_text


def _marla_text(area_marla: Decimal | None) -> str:
    """Format an exact marla value for diagnostics (no hidden rounding)."""
    if area_marla is None:
        return "—"
    return _decimal_text(area_marla)


def _fraction_to_decimal(value: Fraction) -> Decimal:
    """Turn an exact Fraction into Decimal without losing whole numbers."""
    if value.denominator == 1:
        return Decimal(value.numerator)
    with localcontext() as context:
        context.prec = max(
            50, len(str(abs(value.numerator))) + len(str(value.denominator)) + 20
        )
        result = Decimal(value.numerator) / Decimal(value.denominator)
        # Only claim exactness when the division really terminates; otherwise
        # the extended precision result is still a finite display value.
        if result * value.denominator == value.numerator:
            return result
        return result


def _marla_to_unit(area_marla: Decimal, unit: str) -> Decimal:
    """Convert exact marla into the requested display unit."""
    if unit == "marla":
        return area_marla
    exact = Fraction(area_marla)
    if unit == "square_feet":
        return _fraction_to_decimal(
            exact * _AREA_SETTINGS.square_feet_per_marla
        )
    if unit == "kanal":
        return _fraction_to_decimal(exact / _AREA_SETTINGS.marla_per_kanal)
    if unit == "sarsahi":
        return _fraction_to_decimal(
            exact * _AREA_SETTINGS.sarsahi_per_marla
        )
    raise NaqshaError(f"Unknown area unit '{unit}'.")


def format_area_in_unit(
    area_marla: Decimal | None, unit: str = "marla", *, with_unit: bool = False,
    rounding: dict[str, Any] | None = None, column: str = "totals",
) -> str:
    """Display a normalized marla area in a user-selected unit."""
    if area_marla is None:
        return "—"
    if unit not in AREA_UNIT_LABELS:
        raise NaqshaError(f"Unknown area unit '{unit}'.")
    value = _marla_to_unit(area_marla, unit)
    if rounding is not None:
        method, decimals = rounding_for_column(rounding, column)
        value = round_decimal(value, method, decimals)
    text = _decimal_text(value)
    return f"{text} {AREA_UNIT_LABELS[unit]}" if with_unit else text


AREA_DISPLAY_UNITS = ("kmf", "marla", "square_feet", "kanal", "sarsahi")
AREA_DISPLAY_UNIT_LABELS = {
    "kmf": "Kanal-Marla-Feet (K-M-F)",
    "marla": "Marla",
    "square_feet": "Square feet",
    "kanal": "Kanal",
    "sarsahi": "Sarsahi",
}


def format_area_display(
    area_marla: Decimal | None, unit: str = "kmf", *, with_unit: bool = False,
) -> str:
    """Display a marla area in a chosen unit, including K-M-F.

    This is the shared display helper for the Naqsha work forms. ``kmf`` uses
    the familiar Patwari notation and rounds to whole square feet exactly like
    the area engine. The other units reuse :func:`format_area_in_unit` so the
    Alif preview and the work forms never drift apart.
    """
    if area_marla is None:
        return "—"
    if unit == "kmf":
        value = Decimal(area_marla)
        sign = "-" if value < 0 else ""
        area = LandArea(abs(value) * _AREA_SETTINGS.square_feet_per_marla)
        text = f"{sign}{area.format(_AREA_SETTINGS)}"
        return f"{text} K-M-F" if with_unit else text
    return format_area_in_unit(area_marla, unit, with_unit=with_unit)


def format_area_entry(
    area_marla: Decimal | None, unit: str | None = None,
) -> str:
    """Return text that the area parser reads back as the same marla value.

    ``unit=None`` keeps the historical Jeem/Bay behaviour: whole square feet
    use K-M-F, and any value that cannot be written as whole feet keeps its
    exact marla text with an ``m`` suffix. An explicit unit always uses that
    unit so the user's selected entry unit is respected.
    """
    if area_marla is None:
        return ""
    value = Decimal(area_marla)
    feet = value * _AREA_SETTINGS.square_feet_per_marla
    if unit is None:
        # K-M-F carries whole square feet. When the value cannot be written
        # exactly in whole feet (for example after a sarsahi or karam
        # calculation) keep the exact marla text so a round trip never loses
        # precision or creates a false total mismatch.
        if feet == feet.to_integral_value():
            return format_area_display(value, "kmf")
        return f"{_decimal_text(value)}m"
    if unit == "kmf":
        # An explicit K-M-F choice always shows the K-M-F box, even when the
        # area is not a whole number of square feet. Callers that need to keep
        # the sub-foot precision (Bay/Jeem editors) carry the exact marla
        # value separately and only reparse the text when the user edits it.
        return format_area_display(value, "kmf")
    if unit == "marla":
        return f"{_decimal_text(value)}m"
    if unit == "square_feet":
        return f"{_decimal_text(feet)}f"
    if unit == "kanal":
        kanal = value / Decimal(_AREA_SETTINGS.marla_per_kanal)
        return f"{_decimal_text(kanal)}k"
    if unit == "sarsahi":
        # The parser has no sarsahi token; square feet carries the same area.
        return f"{_decimal_text(feet)}f"
    raise NaqshaError(f"Unknown area entry unit '{unit}'.")


def _area_marla_text(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        return _decimal_text(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError):
        return ""


def build_previous_status(record: dict[str, Any]) -> dict[str, Any]:
    """Return the saved Alif owner/land rows as the 'previous status' block.

    This is a read-only snapshot of what was imported/saved for the khewat.
    Bay and Jeem show it beside their current (edited) working data so the
    Patwari can compare the old record with the new status.
    """
    owners: list[dict[str, Any]] = []
    owner_total = Decimal("0")
    owner_counted = False
    for row in (record or {}).get("owner_rows") or []:
        value = row.get("area_marla")
        owner_total += Decimal(str(value)) if value is not None else Decimal("0")
        owner_counted = owner_counted or value is not None
        owners.append({
            "owner_row_id": row.get("id"),
            "owner_name": row.get("owner_name") or "",
            "relation": row.get("relation") or "",
            "parent_name": row.get("parent_name") or "",
            "caste": row.get("caste") or "",
            "share_text": (
                row.get("share_text_corrected") or row.get("share_text") or ""
            ),
            "area_text": row.get("area_text") or "",
            "area_marla": _area_marla_text(value),
            "custom_values": row.get("custom_values") or {},
        })
    land: list[dict[str, Any]] = []
    land_total = Decimal("0")
    land_counted = False
    for row in (record or {}).get("land_rows") or []:
        value = row.get("area_marla")
        land_total += Decimal(str(value)) if value is not None else Decimal("0")
        land_counted = land_counted or value is not None
        land.append({
            "land_row_id": row.get("id"),
            "square_no": row.get("square_no") or "",
            "killa_no": row.get("killa_no") or "",
            "land_type": row.get("land_type") or "",
            "area_text": row.get("area_text") or "",
            "area_marla": _area_marla_text(value),
            "custom_values": row.get("custom_values") or {},
        })
    return {
        "owners": owners,
        "land": land,
        "owner_total_marla": (
            _decimal_text(owner_total) if owner_counted else ""
        ),
        "land_total_marla": _decimal_text(land_total) if land_counted else "",
    }


# ---------------------------------------------------------------------------
# v0.2.69: arrangeable status sections (A/B/C/D)
# ---------------------------------------------------------------------------
#
# The status area is split into four read-only sections. The application
# never invents a legal meaning for them; they are only a layout choice:
#   A = current owners, B = current land,
#   C = previous owners, D = previous land.
STATUS_SECTION_CODES = ("A", "B", "C", "D")
STATUS_SECTION_LABELS = {
    "A": {"en": "Owners", "ur": "مالکان"},
    "B": {"en": "Land", "ur": "اراضی"},
    "C": {"en": "Owners", "ur": "مالکان"},
    "D": {"en": "Land", "ur": "اراضی"},
}
STATUS_LAYOUTS = ("row", "column", "grid", "free", "board")
# Previous status is kept first so the default screen mirrors the v0.2.67
# previous-before-current reading order.
DEFAULT_STATUS_ORDER = ("C", "D", "A", "B")
DEFAULT_STATUS_POSITIONS = {
    "C": (0, 0),
    "D": (0, 1),
    "A": (1, 0),
    "B": (1, 1),
}
_STATUS_POSITION_LIMIT = 8


def _status_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def normalize_status_order(raw: Any) -> list[str]:
    """Return A/B/C/D in a stable, complete order.

    Missing sections are appended in the default order so an older saved
    setting never loses a section.
    """
    if isinstance(raw, str):
        items = [part.strip().upper() for part in raw.replace(",", " ").split()]
    elif isinstance(raw, (list, tuple)):
        items = [str(part).strip().upper() for part in raw]
    else:
        items = []
    order: list[str] = []
    for code in items:
        if code in STATUS_SECTION_CODES and code not in order:
            order.append(code)
    for code in DEFAULT_STATUS_ORDER:
        if code not in order:
            order.append(code)
    return order


def normalize_status_positions(raw: Any) -> dict[str, list[int]]:
    """Return a safe grid position for every section."""
    source = raw if isinstance(raw, dict) else {}
    positions: dict[str, list[int]] = {}
    for code in STATUS_SECTION_CODES:
        value = source.get(code)
        x: Any = None
        y: Any = None
        if isinstance(value, dict):
            x, y = value.get("x"), value.get("y")
        elif isinstance(value, (list, tuple)) and len(value) >= 2:
            x, y = value[0], value[1]
        try:
            x = int(x) if x is not None else None
            y = int(y) if y is not None else None
        except (TypeError, ValueError):
            x = y = None
        if x is None or y is None:
            x, y = DEFAULT_STATUS_POSITIONS[code]
        positions[code] = [
            max(0, min(x, _STATUS_POSITION_LIMIT)),
            max(0, min(y, _STATUS_POSITION_LIMIT)),
        ]
    return positions


def normalize_status_rows(
    raw: Any, *, order: Any = None,
) -> list[list[str]]:
    """Return a safe row-based A/B/C/D board arrangement.

    Each inner list is one screen/printed row. A section appears exactly
    once; missing sections are appended to the last row in the fallback
    order so an older or partial setting never loses a section.
    """
    base_order = normalize_status_order(order)
    if raw is None:
        return [list(base_order)]
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return [list(base_order)]
    rows: list[list[str]] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            cells = [
                part.strip().upper()
                for part in item.replace(",", " ").split()
            ]
        elif isinstance(item, (list, tuple)):
            cells = [str(part).strip().upper() for part in item]
        else:
            continue
        row: list[str] = []
        for code in cells:
            if code in STATUS_SECTION_CODES and code not in seen:
                seen.add(code)
                row.append(code)
        if row:
            rows.append(row)
    missing = [code for code in base_order if code not in seen]
    if missing:
        if rows:
            rows[-1].extend(missing)
        else:
            rows = [missing]
    return rows or [list(base_order)]


def status_rows_for(settings: dict[str, Any] | None) -> list[list[str]]:
    """Return the current row grouping for screen/export rendering."""
    settings = settings if isinstance(settings, dict) else {}
    layout = str(settings.get("status_layout") or "row").strip().lower()
    order = normalize_status_order(settings.get("status_order"))
    if layout != "board":
        return [order]
    return normalize_status_rows(settings.get("status_rows"), order=order)


def visible_status_rows(settings: dict[str, Any] | None) -> list[list[str]]:
    """Return enabled section codes grouped into the saved board rows."""
    settings = settings if isinstance(settings, dict) else {}
    show_previous = _status_bool(settings.get("show_previous_status"), True)
    show_current_land = _status_bool(
        settings.get("show_current_land"), True
    )
    result: list[list[str]] = []
    for row in status_rows_for(settings):
        filtered: list[str] = []
        for code in row:
            if code in ("C", "D") and not show_previous:
                continue
            if code == "B" and not show_current_land:
                continue
            filtered.append(code)
        if filtered:
            result.append(filtered)
    return result


def normalize_status_layout(
    source: Any, *, show_current_land_default: bool = True,
) -> dict[str, Any]:
    """Validate the saved status-section layout without inventing choices."""
    source = source if isinstance(source, dict) else {}
    layout = str(source.get("status_layout") or "row").strip().lower()
    if layout not in STATUS_LAYOUTS:
        layout = "row"
    order = normalize_status_order(source.get("status_order"))
    result: dict[str, Any] = {
        "status_layout": layout,
        "status_order": order,
        "status_positions": normalize_status_positions(
            source.get("status_positions")
        ),
        "show_current_land": _status_bool(
            source.get("show_current_land"), show_current_land_default
        ),
    }
    if layout == "board":
        rows = normalize_status_rows(source.get("status_rows"), order=order)
        result["status_rows"] = rows
        result["status_order"] = [
            code for row in rows for code in row
        ]
    return result


def status_section_label(code: str, language: str = "english") -> str:
    """Return the small A/B/C/D label in the selected heading language."""
    labels = STATUS_SECTION_LABELS.get(code, {})
    language = str(language or "english").strip().lower()
    if language == "urdu":
        return labels.get("ur") or labels.get("en") or ""
    if language == "both":
        return " / ".join(
            part for part in (labels.get("ur"), labels.get("en")) if part
        )
    return labels.get("en") or ""


def visible_status_sections(settings: dict[str, Any] | None) -> list[str]:
    """Return the enabled section codes in the saved arrangement order."""
    settings = settings if isinstance(settings, dict) else {}
    order = [
        code for row in status_rows_for(settings) for code in row
    ]
    show_previous = _status_bool(settings.get("show_previous_status"), True)
    show_current_land = _status_bool(
        settings.get("show_current_land"), True
    )
    result: list[str] = []
    for code in order:
        if code in ("C", "D") and not show_previous:
            continue
        if code == "B" and not show_current_land:
            continue
        result.append(code)
    return result


def format_row_area_in_unit(
    row: dict[str, Any], unit: str = "marla", *,
    rounding: dict[str, Any] | None = None, column: str,
) -> str:
    """Show a source row's Raqba, rounded only when the user selected it.

    Raw cell text is the default so exact portal/deed wording stays visible.
    Once a non-``none`` method is selected for that column, the preview shows
    the rounded value in the selected totals unit without rewriting
    ``area_text`` or the stored source value (unless the caller deliberately
    chose the stored-values scope).
    """
    raw = str(row.get("area_text") or "").strip()
    area_marla = row.get("area_marla")
    if rounding is None or area_marla is None:
        return raw or "—"
    method, _decimals = rounding_for_column(rounding, column)
    if method == "none":
        return raw or "—"
    return format_area_in_unit(area_marla, unit, rounding=rounding, column=column)


def parse_manual_share_value(raw: Any, unit: str) -> Decimal | None:
    """Read a manual numerator/denominator as exact marla.

    A plain number is interpreted in the selected share unit; explicit forms
    such as ``10k5m`` or ``10-5-0`` are parsed by the area engine as usual.
    """
    text = str(raw or "").replace("\xa0", " ").strip()
    if not text:
        return None
    if unit not in AREA_UNIT_LABELS:
        raise NaqshaError(f"Unknown area unit '{unit}'.")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        value = Fraction(Decimal(text))
        if unit == "marla":
            return Decimal(text)
        if unit == "square_feet":
            return _fraction_to_decimal(
                value / _AREA_SETTINGS.square_feet_per_marla
            )
        if unit == "kanal":
            return _fraction_to_decimal(
                value * _AREA_SETTINGS.marla_per_kanal
            )
        return _fraction_to_decimal(value / _AREA_SETTINGS.sarsahi_per_marla)
    try:
        return parse_area_expression(text, settings=_AREA_SETTINGS)
    except AreaError as exc:
        raise NaqshaError(
            f"Cannot read the manual area '{text}': {exc}"
        ) from exc


def _empty_share_result(
    problem: str, *, unit: str, numerator_source: str,
    denominator_source: str, raw_numerator: str = "", raw_denominator: str = "",
    selected_rows: list[dict[str, Any]] | None = None,
    rounding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A blank share with a visible reason and a complete saved snapshot."""
    return {
        "share_text_corrected": "",
        "share_numerator": None,
        "share_denominator": None,
        "share_numerator_display": "",
        "share_denominator_display": "",
        "share_problem": problem,
        "share_calculation": {
            "unit": unit,
            "numerator_source": numerator_source,
            "denominator_source": denominator_source,
            "numerator_value_marla": "",
            "denominator_value_marla": "",
            "manual_numerator_text": raw_numerator
            if numerator_source == "manual" else "",
            "manual_denominator_text": raw_denominator
            if denominator_source == "manual" else "",
            "selected_land_rows": selected_rows or [],
            "problem": problem,
            "display_decimals_max": 6,
            "rounding": _share_rounding_snapshot(rounding),
        },
    }


def calculate_corrected_share(
    *,
    owner_marla: Decimal | None,
    land_total_marla: Decimal | None = None,
    owner_total_marla: Decimal | None = None,
    selected_land_marla: Decimal | None = None,
    manual_numerator_marla: Decimal | None = None,
    manual_denominator_marla: Decimal | None = None,
    unit: str = "marla",
    numerator_source: str = "owner_area",
    denominator_source: str = "land_total",
    raw_numerator: str = "",
    raw_denominator: str = "",
    selected_rows: list[dict[str, Any]] | None = None,
    rounding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute a share from selectable source values and units.

    Both sides are converted to ``unit`` before display; the underlying exact
    marla values drive the fraction so a unit choice never changes the ratio.
    The returned ``share_calculation`` snapshot is saved with each owner row.
    """
    if unit not in AREA_UNIT_LABELS:
        raise NaqshaError(f"Unknown share unit '{unit}'.")
    if numerator_source not in NUMERATOR_SOURCES:
        raise NaqshaError(f"Unknown numerator source '{numerator_source}'.")
    if denominator_source not in DENOMINATOR_SOURCES:
        raise NaqshaError(f"Unknown denominator source '{denominator_source}'.")

    owner_marla = _decimal_or_none(owner_marla)
    land_total_marla = _decimal_or_none(land_total_marla)
    owner_total_marla = _decimal_or_none(owner_total_marla)
    selected_land_marla = _decimal_or_none(selected_land_marla)
    manual_numerator_marla = _decimal_or_none(manual_numerator_marla)
    manual_denominator_marla = _decimal_or_none(manual_denominator_marla)

    def blank(problem: str) -> dict[str, Any]:
        return _empty_share_result(
            problem, unit=unit, numerator_source=numerator_source,
            denominator_source=denominator_source, raw_numerator=raw_numerator,
            raw_denominator=raw_denominator, selected_rows=selected_rows,
            rounding=rounding,
        )

    if numerator_source == "owner_area":
        numerator = owner_marla
    elif numerator_source == "owner_total":
        numerator = owner_total_marla
    else:
        numerator = manual_numerator_marla
        if numerator is None:
            return blank("Enter a manual numerator value.")

    if denominator_source == "land_total":
        denominator = land_total_marla
    elif denominator_source == "selected_land_rows":
        denominator = selected_land_marla
        if denominator is None:
            return blank("Select at least one land row for the denominator.")
    elif denominator_source == "owner_total":
        denominator = owner_total_marla
    else:
        denominator = manual_denominator_marla
        if denominator is None:
            return blank("Enter a manual denominator value.")

    if numerator is None:
        return blank("No owner area was available for the numerator.")
    if numerator < 0 or denominator is None or denominator < 0:
        return blank("Share values cannot be negative.")
    if denominator <= 0:
        return blank("The share denominator is zero.")

    share_method, share_decimals = (
        rounding_for_column(rounding, "corrected_share")
        if rounding is not None else ("none", 0)
    )
    numerator_unit = _marla_to_unit(numerator, unit)
    denominator_unit = _marla_to_unit(denominator, unit)
    numerator_unit = round_decimal(
        numerator_unit, share_method, share_decimals
    )
    denominator_unit = round_decimal(
        denominator_unit, share_method, share_decimals
    )
    if denominator_unit is None or denominator_unit <= 0:
        return blank("Rounding produced a zero share denominator.")
    both_whole = all(
        value == value.to_integral_value()
        for value in (numerator_unit, denominator_unit)
    )
    if both_whole:
        numerator_text = str(int(numerator_unit))
        denominator_text = str(int(denominator_unit))
        stored_numerator = int(numerator_unit)
        stored_denominator = int(denominator_unit)
    else:
        if share_method == "none":
            reduced = Fraction(numerator) / Fraction(denominator)
        else:
            reduced = Fraction(numerator_unit) / Fraction(denominator_unit)
        stored_numerator = reduced.numerator
        stored_denominator = reduced.denominator
        # Show the ratio in the selected unit rather than the exact reduced
        # fraction. Whole-foot K-M-F areas can produce huge reduced fractions
        # (for example 1271691…/215000…) that are unreadable on screen and in
        # print; the exact fraction is still kept in the stored fields above.
        numerator_text = _share_display_text(numerator_unit)
        denominator_text = _share_display_text(denominator_unit)
    legacy_text = unit == "marla"
    suffix = "" if legacy_text else f" {AREA_UNIT_LABELS[unit]}"
    share_text = f"{numerator_text}/{denominator_text}{suffix}"
    return {
        "share_text_corrected": share_text,
        "share_numerator": stored_numerator,
        "share_denominator": stored_denominator,
        "share_numerator_display": numerator_text,
        "share_denominator_display": denominator_text,
        "share_problem": "",
        "share_calculation": {
            "unit": unit,
            "numerator_source": numerator_source,
            "denominator_source": denominator_source,
            "numerator_value_marla": _decimal_text(numerator),
            "denominator_value_marla": _decimal_text(denominator),
            "manual_numerator_text": raw_numerator
            if numerator_source == "manual" else "",
            "manual_denominator_text": raw_denominator
            if denominator_source == "manual" else "",
            "selected_land_rows": selected_rows or [],
            "problem": "",
            "display_decimals_max": 6,
            "rounding": _share_rounding_snapshot(rounding),
        },
    }


def corrected_share_text(
    owner_marla: Decimal | None,
    total_marla: Decimal | None,
    *,
    unit: str = "marla",
) -> tuple[str, int | None, int | None]:
    """Compatibility wrapper for the original owner-area / land-total share."""
    result = calculate_corrected_share(
        owner_marla=owner_marla, land_total_marla=total_marla, unit=unit,
    )
    return (
        result["share_text_corrected"],
        result["share_numerator"],
        result["share_denominator"],
    )


def group_land_rows(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group rows by Khewat No. (case-insensitive, order preserved)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(row["khewat_no"].strip().casefold(), []).append(row)
    return groups


def _sum_marla(rows: Iterable[dict[str, Any]]) -> Decimal | None:
    total = Decimal("0")
    counted = False
    for row in rows:
        value = row.get("area_marla")
        if value is None:
            continue
        total += value
        counted = True
    return total if counted else None


def summarize_khewat_group(
    land_rows: list[dict[str, Any]],
    owner_rows: list[dict[str, Any]],
    *,
    share_unit: str = "marla",
    numerator_source: str = "owner_area",
    denominator_source: str = "land_total",
    manual_numerator_marla: Decimal | None = None,
    manual_denominator_marla: Decimal | None = None,
    raw_numerator: str = "",
    raw_denominator: str = "",
    selected_land_rows: set[Any] | None = None,
    rounding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Totals, checkage, and corrected shares for one khewat group.

    Checkage comparison follows the selected rounding scope; exact source
    values are still available in the returned snapshots. Shares may use a
    selected unit and source, and their calculation context is saved with
    each owner row.
    """
    options = normalize_rounding_options(rounding) if rounding is not None else None
    totals_method, totals_decimals = (
        rounding_for_column(options, "totals")
        if options is not None else ("none", 0)
    )
    land_total = _sum_marla(land_rows)
    owner_total = _sum_marla(owner_rows)
    land_display = round_decimal(land_total, totals_method, totals_decimals)
    owner_display = round_decimal(owner_total, totals_method, totals_decimals)
    land_text = (
        _decimal_text(land_display) if land_display is not None else "—"
    )
    owner_text = (
        _decimal_text(owner_display) if owner_display is not None else "—"
    )
    # Display-only rounding must never change checkage: compare the exact
    # values there. The other scopes intentionally compare rounded totals.
    compare_rounded = options is None or options["scope"] != "display_only"
    land_compare = land_display if compare_rounded else land_total
    owner_compare = owner_display if compare_rounded else owner_total
    if land_compare is None and owner_compare is None:
        status, ratio = "no data", ""
    elif land_compare is not None and owner_compare is not None:
        if land_compare == owner_compare:
            status, ratio = "valid", "1/1"
        else:
            status, ratio = "mismatch", f"{owner_text}/{land_text}"
    elif land_compare is not None:
        status, ratio = "owners missing", ""
    else:
        status, ratio = "land missing", ""

    selected_total: Decimal | None = None
    selected_snapshot: list[dict[str, Any]] = []
    for row in land_rows:
        if row.get("row_number") not in (selected_land_rows or set()):
            continue
        area = row.get("area_marla")
        selected_snapshot.append({
            "row_number": str(row.get("row_number", "")),
            "square_no": str(row.get("square_no") or ""),
            "killa_no": str(row.get("killa_no") or ""),
            "land_type": str(row.get("land_type") or ""),
            "area_text": str(row.get("area_text") or ""),
            "area_marla": _decimal_text(area) if area is not None else "",
        })
        if area is not None:
            selected_total = (
                area if selected_total is None else selected_total + area
            )
    if (
        selected_total is not None and options is not None
        and options["scope"] != "display_only"
    ):
        selected_total = round_decimal(
            selected_total, totals_method, totals_decimals
        )

    corrected = []
    for owner in owner_rows:
        share = calculate_corrected_share(
            owner_marla=owner.get("area_marla"),
            land_total_marla=land_total,
            owner_total_marla=owner_total,
            selected_land_marla=selected_total,
            manual_numerator_marla=manual_numerator_marla,
            manual_denominator_marla=manual_denominator_marla,
            unit=share_unit,
            numerator_source=numerator_source,
            denominator_source=denominator_source,
            raw_numerator=raw_numerator,
            raw_denominator=raw_denominator,
            selected_rows=selected_snapshot,
            rounding=options,
        )
        corrected.append({**owner, **share})
    return {
        "khewat_no": land_rows[0]["khewat_no"] if land_rows else (
            owner_rows[0].get("khewat_no", "") if owner_rows else ""
        ),
        "land_rows": land_rows,
        "owner_rows": corrected,
        "land_total_marla": land_total,
        "land_total_compare_marla": land_compare,
        "land_total_text": land_text,
        "owner_total_marla": owner_total,
        "owner_total_compare_marla": owner_compare,
        "owner_total_text": owner_text,
        "checkage_status": status,
        "checkage_ratio": ratio,
        "rounding": options,
        "problems": [
            f"Row {row['row_number']}: {row['problem']}"
            for row in [*land_rows, *owner_rows] if row.get("problem")
        ],
    }


def build_naqsha_preview(
    land_rows: list[dict[str, Any]],
    owner_rows: list[dict[str, Any]],
    *,
    unmatched_owner_khewat: str = "",
    share_unit: str = "marla",
    numerator_source: str = "owner_area",
    denominator_source: str = "land_total",
    manual_numerator: str = "",
    manual_denominator: str = "",
    selected_land_rows: dict[str, set[Any]] | None = None,
    rounding: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Group both datasets by khewat and summarize each group.

    Owner rows carrying a khewat number are paired with the matching land
    khewat; owner rows without one attach to the only khewat when the
    land dataset has exactly one, otherwise they are reported as
    unmatched so nothing is guessed. When the caller passes
    ``unmatched_owner_khewat`` (the import UI asks the user), unmatched
    owner rows join that khewat instead. Share options are applied to every
    group; selected land rows are keyed by case-folded khewat number. Rounding
    follows the user-selected scope without changing raw cell text.
    """
    rounding_options = (
        normalize_rounding_options(rounding) if rounding is not None else None
    )
    land_rows, owner_rows = prepare_rounding_rows(
        land_rows, owner_rows, rounding_options
    )
    groups = group_land_rows(land_rows)
    khewat_numbers = list(groups)
    paired: dict[str, list[dict[str, Any]]] = {key: [] for key in groups}
    unmatched: list[dict[str, Any]] = []
    forced_key = str(unmatched_owner_khewat or "").strip().casefold()
    for row in owner_rows:
        key = str(row.get("khewat_no") or "").strip().casefold()
        if key and key in groups:
            paired[key].append(row)
        elif len(khewat_numbers) == 1:
            paired[khewat_numbers[0]].append(row)
        elif forced_key and forced_key in groups:
            paired[forced_key].append(row)
        else:
            unmatched.append(row)
    manual_num = (
        parse_manual_share_value(manual_numerator, share_unit)
        if numerator_source == "manual" else None
    )
    manual_den = (
        parse_manual_share_value(manual_denominator, share_unit)
        if denominator_source == "manual" else None
    )
    summaries = [
        summarize_khewat_group(
            rows, paired[key],
            share_unit=share_unit,
            numerator_source=numerator_source,
            denominator_source=denominator_source,
            manual_numerator_marla=manual_num,
            manual_denominator_marla=manual_den,
            raw_numerator=manual_numerator,
            raw_denominator=manual_denominator,
            selected_land_rows=(selected_land_rows or {}).get(key),
            rounding=rounding_options,
        )
        for key, rows in groups.items()
    ]
    if unmatched:
        orphan = summarize_khewat_group(
            [], unmatched,
            share_unit=share_unit,
            numerator_source=numerator_source,
            denominator_source=denominator_source,
            manual_numerator_marla=manual_num,
            manual_denominator_marla=manual_den,
            raw_numerator=manual_numerator,
            raw_denominator=manual_denominator,
            rounding=rounding_options,
        )
        orphan["khewat_no"] = "(khewat not in the land dataset)"
        summaries.append(orphan)
    return summaries


def _fix_for_preview_problem(problem: str) -> str:
    """Suggest a concrete next action for a row-level preview problem."""
    text = problem.casefold()
    if "area" in text:
        return (
            "Open the full-table dialog and correct the Raqba cell. Use "
            "K-M-S, 10k5m, 5m, 100f, or a plain kanal number."
        )
    if "khewat" in text:
        return (
            "Map or fill Khewat No., type it in 'Khewat No. for blank rows "
            "(both datasets)', or edit that row in the full-table dialog "
            "before saving."
        )
    return (
        "Open the full-table dialog, correct the reported cell, then build "
        "the preview again."
    )


def number_preview_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach a unique, human-readable reference to each advisory issue.

    Issues created by ``diagnose_naqsha_preview`` already carry a stable
    ``NAQ-xxx`` code; this helper supplies a display-order fallback for callers
    that build their own error (for example a failed preview). Existing numbers
    are never overwritten.
    """
    for sequence, issue in enumerate(issues, start=1):
        issue.setdefault("number", f"NAQ-{sequence:03d}")
    return issues


def diagnose_naqsha_preview(
    land_rows: list[dict[str, Any]],
    owner_rows: list[dict[str, Any]],
    groups: list[dict[str, Any]],
    *,
    owner_dataset_loaded: bool = True,
    owner_mapping: dict[str, int | None] | None = None,
    unmatched_owner_khewat: str = "",
    owner_source_rows: list[list[Any]] | None = None,
    rounding: dict[str, Any] | None = None,
    land_required_fields: dict[str, bool] | None = None,
    owner_required_fields: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Return actionable, numbered ``severity``/``message``/``fix`` issues.

    This is advisory diagnostics, not legal or valuation logic. It points the
    user at the exact mapping/fill/cell that needs attention so a failed or
    partial preview is never mistaken for a successful check.
    """
    issues: list[dict[str, Any]] = []
    used_codes: dict[str, int] = {}
    rounding_options = (
        normalize_rounding_options(rounding) if rounding is not None else None
    )
    land_required = (
        get_field_requirements("land")
        if land_required_fields is None else land_required_fields
    )
    owner_required = (
        get_field_requirements("owner")
        if owner_required_fields is None else owner_required_fields
    )
    scope = rounding_options["scope"] if rounding_options else "display_only"
    if scope == "display_only":
        checkage_note = (
            "Checkage always uses exact areas; only the display is rounded."
        )
    else:
        totals_method, totals_decimals = rounding_for_column(
            rounding_options, "totals"
        )
        if totals_method == "none":
            checkage_note = (
                "Checkage uses exact totals because the Totals / checkage "
                "method is No rounding (exact). Choose a totals method, or "
                "round both Raqba columns the same way, to clear tiny "
                "differences."
            )
        else:
            method_label = ROUNDING_METHOD_LABELS.get(
                totals_method, totals_method
            )
            checkage_note = (
                f"Checkage compares totals rounded with {method_label} to "
                f"{totals_decimals} decimal place(s) in marla; exact source "
                "areas are preserved."
            )

    def add(
        severity: str, message: str, fix: str, *, code: str,
        row_number: Any | None = None,
    ) -> None:
        # Codes are stable per problem type; a repeated type gets a numbered
        # suffix so every displayed issue still has a unique reference.
        seen = used_codes.get(code, 0) + 1
        used_codes[code] = seen
        issue: dict[str, Any] = {
            "number": code if seen == 1 else f"{code}-{seen}",
            "severity": severity, "message": message, "fix": fix,
        }
        if row_number is not None:
            issue["row_number"] = row_number
        issues.append(issue)

    if not land_rows:
        add(
            "error", "No land rows were built.",
            "Load Land Details and map/fill Khewat No., Square/Killa, and Raqba.",
            code="NAQ-001",
        )

    if not owner_dataset_loaded:
        add(
            "info", "Owner Details were not loaded.",
            "Paste or load Dataset B if owners are needed for this khewat.",
            code="NAQ-002",
        )
    else:
        mapping = owner_mapping or {}
        owner_labels = field_labels("owner")
        for field in ("owner_name", "area"):
            if owner_required.get(field, False) and mapping.get(field) is None:
                add(
                    "warning",
                    f"{OWNER_FIELD_LABELS[field]} has no mapped column.",
                    "Choose a source column in the Owner Details mapping, or "
                    "use the full-table dialog to fill/correct it.",
                    code="NAQ-003" if field == "owner_name" else "NAQ-004",
                )
        for field, required in owner_required.items():
            if field in ("owner_name", "area") or not required:
                continue
            if mapping.get(field) is None:
                add(
                    "warning",
                    f"Required field '{owner_labels.get(field, field)}' has no "
                    "mapped column.",
                    "Map or fill this field in Owner Details, or mark it "
                    "optional in Field requirements.",
                    code="NAQ-014",
                )
        khewats = {
            str(row.get("khewat_no") or "").strip().casefold()
            for row in land_rows
        }
        khewats.discard("")
        if (
            len(khewats) > 1
            and mapping.get("khewat_no") is None
            and not str(unmatched_owner_khewat or "").strip()
        ):
            add(
                "warning",
                "Owner rows have no Khewat No. column while the land data "
                "has several khewats.",
                "Map or fill Khewat No. in Owner Details, use 'Khewat No. for "
                "blank rows', or type the correct number in 'Unmatched owners "
                "belong to Khewat No.'.",
                code="NAQ-005",
            )
        required_owner_values = [
            field for field in ("owner_name", "area")
            if owner_required.get(field, False)
        ]
        blank_owner_rows = [
            row for row in owner_rows
            if required_owner_values
            and all(not _row_field_text(row, "owner", field)
                    for field in required_owner_values)
        ]

        def mapped_column_has_values(field: str) -> bool:
            column = mapping.get(field)
            if column is None or column < 0:
                return False
            return any(
                column < len(row) and str(row[column]).strip()
                for row in (owner_source_rows or [])
            )

        # Only call this a mapping failure when the source columns chosen for
        # required owner fields are themselves empty. A mapped column with data
        # that did not reach the row builder is a different problem and is
        # reported separately instead of falsely blaming the user's mapping.
        mapped_source_has_values = any(
            mapped_column_has_values(field) for field in required_owner_values
        )
        if blank_owner_rows and not mapped_source_has_values:
            for row in blank_owner_rows:
                row_number = row.get("row_number", "?")
                add(
                    "error",
                    f"Row {row_number}: blank owner cells — no mapped value "
                    "reached Dataset B.",
                    "Open full table mapping — Owner Details, map Owner Name and "
                    "Raqba (or fill them for every row), then build the preview "
                    "again.",
                    code="NAQ-006", row_number=row_number,
                )
        elif blank_owner_rows:
            row_number = blank_owner_rows[0].get("row_number", "?")
            add(
                "error",
                "Mapped owner values did not reach the Dataset B rows.",
                "Close and reopen full table mapping — Owner Details, confirm "
                "Owner Name and Raqba still point at the populated columns, "
                "then build the preview again.",
                code="NAQ-007", row_number=row_number,
            )

    seen: set[str] = set()
    for row in [*land_rows, *owner_rows]:
        problem = str(row.get("problem") or "").strip()
        # A blank Khewat is reported by the required-field rule below so the
        # user's required/optional marking stays the single source of truth.
        if not problem or "Khewat No. is empty" in problem:
            continue
        message = f"Row {row.get('row_number', '?')}: {problem}"
        if message in seen:
            continue
        seen.add(message)
        add(
            "error", message, _fix_for_preview_problem(message),
            code="NAQ-008", row_number=row.get("row_number"),
        )

    for dataset, rows, required in (
        ("land", land_rows, land_required),
        ("owner", owner_rows, owner_required),
    ):
        if dataset == "owner" and not owner_dataset_loaded:
            continue
        labels = field_labels(dataset)
        for row in rows:
            blanks = [
                field for field, needed in required.items()
                if needed and not _row_field_text(row, dataset, field)
            ]
            if dataset == "owner" and {"owner_name", "area"}.issubset(blanks):
                # Blank owner rows already have the specific NAQ-006/007 fix.
                blanks = [
                    field for field in blanks
                    if field not in ("owner_name", "area")
                ]
            if not blanks:
                continue
            field_names = ", ".join(labels.get(field, field) for field in blanks)
            if "khewat_no" in blanks:
                fix = (
                    "Type the correct number in 'Khewat No. for blank rows "
                    "(both datasets)' and apply it, or correct the row in the "
                    "full-table dialog. A Khewat is still required before saving."
                )
            else:
                fix = (
                    "Fill the listed field(s) in the full-table dialog or with "
                    "a whole-column value, then build the preview again."
                )
            add(
                "warning",
                f"Row {row.get('row_number', '?')}: required field(s) "
                f"{field_names} are blank.",
                fix, code="NAQ-014", row_number=row.get("row_number"),
            )

    orphan_rows = 0
    for group in groups:
        khewat = group["khewat_no"]
        status = group["checkage_status"]
        if status == "mismatch":
            owner_total = group.get("owner_total_compare_marla")
            land_total = group.get("land_total_compare_marla")
            if owner_total is None:
                owner_total = group.get("owner_total_marla")
            if land_total is None:
                land_total = group.get("land_total_marla")
            difference = ""
            if owner_total is not None and land_total is not None:
                difference = (
                    f" Difference {_decimal_text(abs(owner_total - land_total))} "
                    "marla."
                )
            add(
                "warning",
                f"Khewat {khewat}: owner total "
                f"{group['owner_total_text']} marla does not match land total "
                f"{group['land_total_text']} marla.{difference}",
                f"Compare the Raqba cells in both tables; correct the wrong "
                f"row using the full-table row editor. {checkage_note}",
                code="NAQ-009",
            )
        elif status == "owners missing":
            add(
                "warning", f"Khewat {khewat}: no owner area was loaded.",
                "Load/paste Owner Details and map its Raqba column.",
                code="NAQ-010",
            )
        elif status == "land missing":
            add(
                "error", f"Khewat {khewat}: no land area was loaded.",
                "Load/paste Land Details and map its Raqba column.",
                code="NAQ-011",
            )
        if str(khewat).startswith("("):
            orphan_rows += len(group["owner_rows"])

    if orphan_rows:
        add(
            "warning",
            f"{orphan_rows} owner row(s) could not be paired with a land "
            "khewat.",
            "Fill Owner Details Khewat No., or set 'Unmatched owners belong "
            "to Khewat No.' to the correct khewat.",
            code="NAQ-012",
        )

    seen_share_problems: set[tuple[str, str]] = set()
    for group in groups:
        for row in group.get("owner_rows", []):
            problem = str(row.get("share_problem") or "").strip()
            if not problem:
                continue
            marker = (str(group["khewat_no"]), problem)
            if marker in seen_share_problems:
                continue
            seen_share_problems.add(marker)
            add(
                "warning",
                f"Khewat {group['khewat_no']}: corrected share not calculated "
                f"— {problem}",
                "Adjust the share unit/source controls above the preview, or "
                "fill the selected land rows/manual value, then build the "
                "preview again.",
                code="NAQ-013",
            )
    return number_preview_issues(issues)


# ---------------------------------------------------------------------------
# Hierarchical storage (District -> Tehsil -> Qanoongoi -> Mauza -> Khewat)
# ---------------------------------------------------------------------------


def _validated_context(values: dict[str, Any]) -> dict[str, str]:
    mauza = _clean_cell(values.get("mauza"))
    if not mauza:
        raise NaqshaError("Select or type the Mauza before saving.")
    khewat_no = _clean_cell(values.get("khewat_no"))
    if not khewat_no:
        raise NaqshaError("Enter the Khewat No. before saving.")
    if len(khewat_no) > 100:
        raise NaqshaError("Khewat No. cannot exceed 100 characters.")
    return {
        "province": _clean_cell(values.get("province")),
        "district": _clean_cell(values.get("district")),
        "tehsil": _clean_cell(values.get("tehsil")),
        "qanoongoi": _clean_cell(values.get("qanoongoi")),
        "mauza": mauza,
        "khewat_no": khewat_no,
        "khatoni_no": _clean_cell(values.get("khatoni_no")),
        "source_note": _clean_cell(values.get("source_note")),
    }


def _serialize_custom_values(row: dict[str, Any]) -> str:
    """Store only custom-field keys; built-in columns already have fields."""
    values = {
        str(key): str(value)
        for key, value in (row.get("custom_values") or {}).items()
        if str(key).startswith(CUSTOM_FIELD_PREFIX)
    }
    return json.dumps(values, ensure_ascii=False, sort_keys=True)


def _decode_custom_values(value: Any) -> dict[str, str]:
    """Read a saved JSON snapshot defensively (legacy rows stay empty)."""
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {
        str(key): str(item)
        for key, item in parsed.items()
        if str(key).startswith(CUSTOM_FIELD_PREFIX)
    }


def _merge_custom_values(stored_json: Any, incoming: dict[str, Any]) -> str:
    """Fill blank custom values on a duplicate row without overwriting data."""
    merged = _decode_custom_values(stored_json)
    for key, value in (incoming or {}).items():
        key = str(key)
        text = str(value or "")
        if key.startswith(CUSTOM_FIELD_PREFIX) and text.strip() and not merged.get(key, "").strip():
            merged[key] = text
    return json.dumps(merged, ensure_ascii=False, sort_keys=True)


def _serialize_share_calculation(row: dict[str, Any]) -> str:
    """Save the unit/source snapshot used to produce the corrected share."""
    snapshot = row.get("share_calculation") or {}
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True)


def _decode_share_calculation(value: Any) -> dict[str, Any]:
    """Read a saved share snapshot defensively (legacy rows stay empty)."""
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _serialize_rounding(options: Any) -> str:
    """Persist the rounding context, or ``{}`` for legacy exact behavior."""
    if not options:
        return "{}"
    return json.dumps(
        normalize_rounding_options(options), ensure_ascii=False, sort_keys=True
    )


def _decode_rounding(value: Any) -> dict[str, Any]:
    """Read saved rounding context defensively (legacy records stay empty)."""
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def save_naqsha_records(
    context: dict[str, Any],
    groups: list[dict[str, Any]],
    *,
    rounding: dict[str, Any] | None = None,
) -> dict[str, int]:
    """Save the previewed khewat groups under the location hierarchy.

    Each group becomes one :class:`NaqshaRecord` with its land and owner
    rows. Re-saving a khewat that already exists in the same mauza keeps
    the record and skips rows that are identical to stored ones (portal
    re-copies must never duplicate data); changed or new rows are added.
    ``rounding`` is normally the snapshot carried by the preview groups; it
    is saved with the record so the same display/checkage rule can be
    re-applied when the record is viewed later.
    Returns ``{"records", "land_rows_added", "owner_rows_added", "skipped"}``.
    """
    if not groups:
        raise NaqshaError("Nothing to save: the preview is empty.")
    # v0.2.80: reject the whole save before any group is committed when the
    # build-profile khewat limit would be exceeded. Re-saving an existing
    # khewat is always allowed, because it does not add a record.
    max_records = limit("naqsha_records", "naqsha")
    if max_records > 0:
        match_fields = (
            "district", "tehsil", "qanoongoi", "mauza", "khewat_no",
        )
        new_keys: set[tuple[str, ...]] = set()
        with SessionLocal() as session:
            existing_count = (
                session.scalar(select(func.count(NaqshaRecord.id))) or 0
            )
            for group in groups:
                khewat_no = _clean_cell(group.get("khewat_no"))
                if not khewat_no or khewat_no.startswith("("):
                    continue
                values = _validated_context(
                    {**context, "khewat_no": khewat_no}
                )
                key = tuple(str(values[field]) for field in match_fields)
                if key in new_keys:
                    continue
                found = session.scalar(
                    select(NaqshaRecord.id).where(*(
                        getattr(NaqshaRecord, field) == values[field]
                        for field in match_fields
                    ))
                )
                if found is None:
                    new_keys.add(key)
        if existing_count + len(new_keys) > max_records:
            raise BuildLimitError(
                f"This build allows at most {max_records} saved Naqsha "
                f"khewat records; saving this preview would add "
                f"{len(new_keys)} new record(s) to the {existing_count} "
                "already stored."
            )
    saved_records = 0
    land_added = 0
    owner_added = 0
    skipped = 0
    for group in groups:
        khewat_no = _clean_cell(group.get("khewat_no"))
        if not khewat_no or khewat_no.startswith("("):
            raise NaqshaError(
                "Every land row needs a Khewat No. before saving "
                f"(group '{group.get('khewat_no') or '?'}')."
            )
        values = _validated_context({**context, "khewat_no": khewat_no})
        group_rounding = rounding if rounding is not None else group.get("rounding")
        rounding_json = _serialize_rounding(group_rounding)
        with SessionLocal.begin() as session:
            # Match on exactly the unique-constraint fields so a re-import
            # with a differently-typed province still finds the record.
            record = session.scalar(select(NaqshaRecord).where(
                *(getattr(NaqshaRecord, field) == value
                  for field, value in values.items()
                  if field in ("district", "tehsil", "qanoongoi", "mauza",
                               "khewat_no")),
            ))
            created = record is None
            if record is None:
                record = NaqshaRecord(**{
                    field: value for field, value in values.items()
                    if field != "source_note"
                })
                record.source_note = values["source_note"]
                record.rounding_json = rounding_json
                session.add(record)
                session.flush()
                saved_records += 1
            else:
                if group_rounding:
                    record.rounding_json = rounding_json
                if not record.province and values["province"]:
                    record.province = values["province"]
                elif values["khatoni_no"] and not record.khatoni_no:
                    record.khatoni_no = values["khatoni_no"]
            existing_land = {
                (row.square_no, row.killa_no, row.land_type, row.area_text): row
                for row in session.scalars(
                    select(NaqshaLandRow).where(
                        NaqshaLandRow.record_id == record.id)
                ).all()
            }
            for row in group["land_rows"]:
                key = (row["square_no"], row["killa_no"], row["land_type"],
                       row["area_text"])
                if key in existing_land:
                    # Keep the old duplicate-skip behavior, but do not lose a
                    # newly mapped custom value on an already-stored row.
                    stored = existing_land[key]
                    stored.custom_values_json = _merge_custom_values(
                        stored.custom_values_json, row.get("custom_values") or {}
                    )
                    skipped += 1
                    continue
                new_land = NaqshaLandRow(
                    record_id=record.id,
                    khewat_no=row["khewat_no"],
                    khatoni_no=row["khatoni_no"],
                    square_no=row["square_no"],
                    killa_no=row["killa_no"],
                    land_type=row["land_type"],
                    area_text=row["area_text"],
                    area_marla=row["area_marla"],
                    custom_values_json=_serialize_custom_values(row),
                )
                session.add(new_land)
                existing_land[key] = new_land
                land_added += 1
            existing_owner = {
                (row.owner_name, row.relation, row.parent_name, row.caste,
                 row.share_text, row.area_text): row
                for row in session.scalars(
                    select(NaqshaOwnerRow).where(
                        NaqshaOwnerRow.record_id == record.id)
                ).all()
            }
            for row in group["owner_rows"]:
                if row.get("problem"):
                    raise NaqshaError(
                        f"Khewat {khewat_no}: {row['problem']} Fix the row "
                        "before saving."
                    )
                key = (row["owner_name"], row["relation"], row["parent_name"],
                       row["caste"], row["share_text"], row["area_text"])
                if key in existing_owner:
                    stored = existing_owner[key]
                    stored.custom_values_json = _merge_custom_values(
                        stored.custom_values_json, row.get("custom_values") or {}
                    )
                    skipped += 1
                    continue
                new_owner = NaqshaOwnerRow(
                    record_id=record.id,
                    owner_name=row["owner_name"],
                    relation=row["relation"],
                    parent_name=row["parent_name"],
                    caste=row["caste"],
                    share_text=row["share_text"],
                    area_text=row["area_text"],
                    area_marla=row["area_marla"],
                    share_numerator=row.get("share_numerator"),
                    share_denominator=row.get("share_denominator"),
                    share_text_corrected=row.get("share_text_corrected", ""),
                    share_calculation_json=_serialize_share_calculation(row),
                    custom_values_json=_serialize_custom_values(row),
                )
                session.add(new_owner)
                existing_owner[key] = new_owner
                owner_added += 1
            # NAQ-5: keep a read-only snapshot of every explicit save. The
            # rows were just flushed, so the snapshot reflects the merged
            # khewat, not only the incoming preview group.
            session.flush()
            session.expire(record, ["land_rows", "owner_rows"])
            _add_record_history(
                session, record,
                action="created" if created else "updated",
            )
    return {
        "records": saved_records,
        "land_rows_added": land_added,
        "owner_rows_added": owner_added,
        "skipped": skipped,
    }


def _record_dict(record: NaqshaRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "province": record.province,
        "district": record.district,
        "tehsil": record.tehsil,
        "qanoongoi": record.qanoongoi,
        "mauza": record.mauza,
        "khewat_no": record.khewat_no,
        "khatoni_no": record.khatoni_no,
        "source_note": record.source_note,
        "rounding": _decode_rounding(record.rounding_json),
        "created_at": record.created_at.isoformat() if record.created_at else "",
        "updated_at": record.updated_at.isoformat() if record.updated_at else "",
        "land_rows": [
            {
                "id": row.id,
                "khewat_no": row.khewat_no,
                "khatoni_no": row.khatoni_no,
                "square_no": row.square_no,
                "killa_no": row.killa_no,
                "land_type": row.land_type,
                "area_text": row.area_text,
                "area_marla": row.area_marla,
                "custom_values": _decode_custom_values(row.custom_values_json),
            }
            for row in record.land_rows
        ],
        "owner_rows": [
            {
                "id": row.id,
                "owner_name": row.owner_name,
                "relation": row.relation,
                "parent_name": row.parent_name,
                "owner_name_raw": " ".join(
                    part for part in (
                        row.owner_name,
                        row.relation and row.relation,
                        row.parent_name,
                    ) if part
                ),
                "caste": row.caste,
                "share_text": row.share_text,
                "area_text": row.area_text,
                "area_marla": row.area_marla,
                "share_text_corrected": row.share_text_corrected,
                "share_numerator": row.share_numerator,
                "share_denominator": row.share_denominator,
                "share_calculation": _decode_share_calculation(
                    row.share_calculation_json
                ),
                "custom_values": _decode_custom_values(row.custom_values_json),
            }
            for row in record.owner_rows
        ],
    }


def _history_snapshot_json(record_dict: dict[str, Any]) -> str:
    """Serialise a khewat snapshot for the read-only history table."""
    return json.dumps(
        record_dict, ensure_ascii=False, sort_keys=True, default=str,
    )


def _history_dict(row: NaqshaRecordHistory) -> dict[str, Any]:
    try:
        snapshot = json.loads(row.snapshot_json or "{}")
    except (TypeError, ValueError):
        snapshot = {}
    if not isinstance(snapshot, dict):
        snapshot = {}
    return {
        "id": row.id,
        "record_id": row.record_id,
        "action": row.action,
        "district": row.district,
        "tehsil": row.tehsil,
        "qanoongoi": row.qanoongoi,
        "mauza": row.mauza,
        "khewat_no": row.khewat_no,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "land_rows": len(snapshot.get("land_rows") or []),
        "owner_rows": len(snapshot.get("owner_rows") or []),
        "snapshot": snapshot,
    }


def _add_record_history(
    session,
    record: NaqshaRecord,
    *,
    action: str,
    snapshot: dict[str, Any] | None = None,
) -> None:
    """Append one audit snapshot in the same transaction as the save/delete."""
    data = snapshot if snapshot is not None else _record_dict(record)
    session.add(NaqshaRecordHistory(
        record_id=None if action == "deleted" else record.id,
        action=action,
        district=str(data.get("district") or ""),
        tehsil=str(data.get("tehsil") or ""),
        qanoongoi=str(data.get("qanoongoi") or ""),
        mauza=str(data.get("mauza") or ""),
        khewat_no=str(data.get("khewat_no") or ""),
        snapshot_json=_history_snapshot_json(data),
    ))


def list_naqsha_record_history(
    record_id: int, *, limit: int = 100,
) -> list[dict[str, Any]]:
    """Read-only save/delete history for one khewat, newest first."""
    with SessionLocal() as session:
        rows = session.scalars(
            select(NaqshaRecordHistory)
            .where(NaqshaRecordHistory.record_id == record_id)
            .order_by(NaqshaRecordHistory.created_at.desc(),
                      NaqshaRecordHistory.id.desc())
            .limit(max(1, limit))
        ).all()
        return [_history_dict(row) for row in rows]


def list_naqsha_history(*, limit: int = 200) -> list[dict[str, Any]]:
    """Read all history entries (including deleted khewats), newest first."""
    with SessionLocal() as session:
        rows = session.scalars(
            select(NaqshaRecordHistory)
            .order_by(NaqshaRecordHistory.created_at.desc(),
                      NaqshaRecordHistory.id.desc())
            .limit(max(1, limit))
        ).all()
        return [_history_dict(row) for row in rows]


def list_naqsha_records(
    *, khewat_no: str = "", mauza: str = "", district: str = "",
    tehsil: str = "", qanoongoi: str = "", limit: int = 200,
) -> list[dict[str, Any]]:
    """Search saved Naqsha khewats; empty scopes return everything."""
    statement = (
        select(NaqshaRecord)
        .options(joinedload(NaqshaRecord.land_rows),
                 joinedload(NaqshaRecord.owner_rows))
        .order_by(NaqshaRecord.mauza, NaqshaRecord.khewat_no)
        .limit(max(1, limit))
    )
    for field, value in (("khewat_no", khewat_no), ("mauza", mauza),
                         ("district", district), ("tehsil", tehsil),
                         ("qanoongoi", qanoongoi)):
        if str(value or "").strip():
            statement = statement.where(
                getattr(NaqshaRecord, field).ilike(
                    like_pattern(str(value)), escape="\\",
                )
            )
    with SessionLocal() as session:
        return [
            _record_dict(record)
            for record in session.scalars(statement).unique().all()
        ]


def get_naqsha_record(record_id: int) -> dict[str, Any] | None:
    with SessionLocal() as session:
        record = session.scalar(
            select(NaqshaRecord)
            .options(joinedload(NaqshaRecord.land_rows),
                     joinedload(NaqshaRecord.owner_rows))
            .where(NaqshaRecord.id == record_id)
        )
        return _record_dict(record) if record else None


def delete_naqsha_record(record_id: int) -> bool:
    """Delete one saved Naqsha record with its rows. True when deleted."""
    with SessionLocal.begin() as session:
        record = session.get(NaqshaRecord, record_id)
        if record is None:
            return False
        snapshot = _record_dict(record)
        _add_record_history(
            session, record, action="deleted", snapshot=snapshot,
        )
        session.delete(record)
    return True


def _overlay_saved_share_fields(
    owner: dict[str, Any], saved: dict[str, Any],
) -> None:
    """Keep the share unit/source snapshot stored with a saved owner row.

    Totals/checkage are still recomputed (and displayed with the current
    Settings unit), but a corrected share that was calculated when the khewat
    was saved must not silently change from sq ft/sarsahi back to marla. Older
    rows without a snapshot keep the Settings-based recomputed value.
    """
    snapshot = saved.get("share_calculation")
    if not isinstance(snapshot, dict) or not snapshot:
        return
    text = format_share_snapshot(saved)
    owner["share_text_corrected"] = text
    owner["share_numerator"] = saved.get("share_numerator")
    owner["share_denominator"] = saved.get("share_denominator")
    owner["share_calculation"] = snapshot
    owner["share_problem"] = str(snapshot.get("problem") or "")
    numerator_display = ""
    denominator_display = ""
    if "/" in text:
        numerator_display, denominator_display = text.split("/", 1)
        unit = str(snapshot.get("unit") or "")
        suffix = f" {AREA_UNIT_LABELS.get(unit, unit)}"
        if suffix.strip() and denominator_display.endswith(suffix):
            denominator_display = denominator_display[: -len(suffix)]
    owner["share_numerator_display"] = numerator_display
    owner["share_denominator_display"] = denominator_display


def summarize_naqsha_record(record: dict[str, Any]) -> dict[str, Any]:
    """Totals/checkage for a saved record (recomputed, never stored stale).

    The display unit/sources come from the current Naqsha Settings for rows
    that predate the saved share snapshot. Rows that do carry a snapshot keep
    the corrected share text/unit/sources that were saved with them.
    """
    defaults = get_naqsha_preview_defaults()
    land_rows = [
        {**row, "row_number": row["id"], "problem": "",
         "khewat_no": record["khewat_no"]}
        for row in record["land_rows"]
    ]
    owner_rows = [
        {**row, "row_number": row["id"], "problem": "",
         "khewat_no": record["khewat_no"]}
        for row in record["owner_rows"]
    ]
    summary = summarize_khewat_group(
        land_rows, owner_rows,
        share_unit=defaults["share_unit"],
        numerator_source=defaults["numerator_source"],
        denominator_source=defaults["denominator_source"],
        rounding=record.get("rounding") or None,
    )
    saved_owner_rows = {
        row["id"]: row for row in record["owner_rows"]
    }
    for owner in summary["owner_rows"]:
        saved = saved_owner_rows.get(owner["id"])
        if saved is not None:
            _overlay_saved_share_fields(owner, saved)
    return summary


def naqsha_land_rows_for_valuation(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract the land data for the Valuation & Taxes page.

    Owner details are filtered out. Rural rows need Mauza + Square/Killa;
    urban rows need Revenue Circle + Property Area and either Khasra No.
    or Square/Killa (mutually exclusive) — the naqsha dataset only
    carries Mauza/Square/Killa, so callers complete the urban fields.
    """
    return [
        {
            "mauza": record["mauza"],
            "district": record["district"],
            "tehsil": record["tehsil"],
            "qanoongoi": record["qanoongoi"],
            "square_no": row["square_no"],
            "killa_no": row["killa_no"],
            "land_type": row["land_type"],
            "area_text": row["area_text"],
        }
        for row in record["land_rows"]
    ]


def list_naqsha_context_suggestions() -> dict[str, list[str]]:
    """Distinct saved hierarchy values for the save form's type-ahead."""
    with SessionLocal() as session:
        rows = session.execute(
            select(
                NaqshaRecord.district, NaqshaRecord.tehsil,
                NaqshaRecord.qanoongoi, NaqshaRecord.mauza,
            ).distinct()
        ).all()
    merged: dict[str, list[str]] = {field: [] for field in LOCATION_FIELDS}
    for district, tehsil, qanoongoi, mauza in rows:
        for field, value in (
            ("district", district), ("tehsil", tehsil),
            ("qanoongoi", qanoongoi), ("mauza", mauza),
        ):
            if value and value not in merged[field]:
                merged[field].append(value)
    for field, values in merged.items():
        merged[field] = sorted(values)[:100]
    return merged
