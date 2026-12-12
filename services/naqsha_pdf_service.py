"""Naqsha PDF page setup and shared PDF options for Bay and Jeem.

The developer can choose a portrait/landscape orientation and a standard
paper size, or enter a custom width and height in millimetres. These values
are saved with the existing Bay/Jeem settings and are applied only to PDF
output; Excel and the on-screen tables are unchanged.

v0.2.73 adds the editable top heading (text plus show/hide) and reusable
heading templates. A template is stored once in ``app_settings`` and can be
applied to any Bay or Jeem naqsha. Templates only carry labels; they never
carry rates, legal rules, or official form definitions.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from reportlab.lib import pagesizes
from reportlab.lib.units import mm

from services.settings_service import get_setting, set_setting

PDF_ORIENTATIONS = ("portrait", "landscape")
PDF_PAGE_SIZE_CUSTOM = "custom"

# v0.2.73: top-heading and template options. The template list is global so a
# heading saved on one naqsha can be reused on another.
PDF_HEADING_TEMPLATES_KEY = "naqsha.pdf.heading_templates"
DEFAULT_PDF_TITLE_SETTINGS = {
    "pdf_title": "",
    "pdf_show_title": True,
}
MAX_PDF_TITLE_LENGTH = 200
MAX_TEMPLATE_NAME_LENGTH = 80
MAX_TEMPLATE_COUNT = 50
MAX_TEMPLATE_HEADINGS = 120
MAX_TEMPLATE_HEADING_LENGTH = 200

# v0.2.74: PDF-only header detail options. Each detail line can be hidden in
# the PDF; the source, disclaimer, and note text can be overridden. The totals
# and checkage line is always computed from the document by the output service;
# there is deliberately no text override for it. Screen and Excel are unchanged.
DEFAULT_PDF_HEADER_SETTINGS = {
    "pdf_show_location": True,
    "pdf_show_generated": True,
    "pdf_show_summary": True,
    "pdf_show_source": True,
    "pdf_show_disclaimer": True,
    "pdf_show_note": True,
    "pdf_source_text": "",
    "pdf_disclaimer_text": "",
    "pdf_note_text": "",
}
MAX_PDF_HEADER_TEXT_LENGTH = 1000

# Printable standard sizes. Tiny envelope sizes (A7-A10 etc.) are omitted
# because the Naqsha tables need a usable page width.
PDF_PAGE_SIZE_NAMES = (
    "A0", "A1", "A2", "A3", "A4", "A5", "A6",
    "B0", "B1", "B2", "B3", "B4", "B5", "B6",
    "C0", "C1", "C2", "C3", "C4", "C5", "C6",
    "LETTER", "LEGAL", "TABLOID", "LEDGER",
    "GOV_LETTER", "GOV_LEGAL", "JUNIOR_LEGAL", "HALF_LETTER",
    "ELEVENSEVENTEEN",
)

PDF_PAGE_SIZE_LABELS = {
    "LETTER": "Letter",
    "LEGAL": "Legal",
    "TABLOID": "Tabloid",
    "LEDGER": "Ledger",
    "GOV_LETTER": "Government Letter",
    "GOV_LEGAL": "Government Legal",
    "JUNIOR_LEGAL": "Junior Legal",
    "HALF_LETTER": "Half Letter",
    "ELEVENSEVENTEEN": "11 x 17",
}

DEFAULT_PDF_PAGE_SETUP = {
    "pdf_orientation": "landscape",
    "pdf_page_size": "A4",
    "pdf_custom_width_mm": "210",
    "pdf_custom_height_mm": "297",
}

_MIN_CUSTOM_MM = Decimal("50")
_MAX_CUSTOM_MM = Decimal("2000")


def pdf_page_size_label(name: Any) -> str:
    """Return a readable label for a saved page-size key."""
    key = str(name or "").strip().upper()
    return PDF_PAGE_SIZE_LABELS.get(key, key)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def normalize_pdf_title(value: Any) -> str:
    """Return a trimmed custom top heading.

    An empty string means "use the built-in form title" (``Naqsha Bay`` or
    ``Naqsha Jeem``); it is never treated as an official form name.
    """
    if value is None:
        return ""
    return str(value).strip()[:MAX_PDF_TITLE_LENGTH]


def normalize_pdf_title_settings(raw: Any = None) -> dict[str, Any]:
    """Validate the saved top-heading text and show/hide flag."""
    source = raw if isinstance(raw, dict) else {}
    return {
        "pdf_title": normalize_pdf_title(source.get("pdf_title")),
        "pdf_show_title": _as_bool(source.get("pdf_show_title"), True),
    }


def normalize_pdf_header_text(value: Any) -> str:
    """Return trimmed header text capped to a safe length (empty = default)."""
    if value is None:
        return ""
    return str(value).strip()[:MAX_PDF_HEADER_TEXT_LENGTH]


def normalize_pdf_header_settings(raw: Any = None) -> dict[str, Any]:
    """Validate the PDF-only header detail show/hide flags and overrides."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_PDF_HEADER_SETTINGS
    result: dict[str, Any] = {}
    for key in (
        "pdf_show_location",
        "pdf_show_generated",
        "pdf_show_summary",
        "pdf_show_source",
        "pdf_show_disclaimer",
        "pdf_show_note",
    ):
        result[key] = _as_bool(source.get(key), bool(defaults[key]))
    for key in ("pdf_source_text", "pdf_disclaimer_text", "pdf_note_text"):
        result[key] = normalize_pdf_header_text(source.get(key))
    return result


def build_pdf_header_lines(
    raw_settings: Any = None,
    *,
    location: Any = "",
    generated: Any = "",
    summary: Any = "",
    note: Any = "",
    source: Any = "",
    disclaimer: Any = "",
) -> list[str]:
    """Return the header detail lines that should print in the PDF.

    The caller supplies the already-computed values (location, generation time,
    totals/checkage summary, saved note/source, disclaimer). Saved show/hide
    flags decide which lines print. ``pdf_source_text``, ``pdf_disclaimer_text``,
    and ``pdf_note_text`` replace the supplied text when non-empty, but the
    summary is never replaced because it must stay computed.
    """
    settings = normalize_pdf_header_settings(raw_settings)
    lines: list[str] = []

    def add(text: Any) -> None:
        value = normalize_pdf_header_text(text)
        if value:
            lines.append(value)

    if settings["pdf_show_location"]:
        add(location)
    if settings["pdf_show_generated"]:
        generated_text = normalize_pdf_header_text(generated)
        if generated_text:
            lines.append(f"Generated: {generated_text}")
    if settings["pdf_show_summary"]:
        add(summary)
    if settings["pdf_show_note"]:
        note_text = (
            settings["pdf_note_text"]
            or normalize_pdf_header_text(note)
        )
        if note_text:
            lines.append(f"Note: {note_text}")
    if settings["pdf_show_source"]:
        source_text = (
            settings["pdf_source_text"]
            or normalize_pdf_header_text(source)
        )
        if source_text:
            lines.append(f"Source: {source_text}")
    if settings["pdf_show_disclaimer"]:
        disclaimer_text = (
            settings["pdf_disclaimer_text"]
            or normalize_pdf_header_text(disclaimer)
        )
        if disclaimer_text:
            lines.append(disclaimer_text)
    return lines


def _normalize_template_headings(raw: Any) -> dict[str, dict[str, str]]:
    """Keep only usable ``{key: {en, ur}}`` label entries for a template."""
    source = raw if isinstance(raw, dict) else {}
    result: dict[str, dict[str, str]] = {}
    for key, entry in source.items():
        key_text = str(key or "").strip()[:MAX_TEMPLATE_NAME_LENGTH]
        if not key_text or key_text in result:
            continue
        if isinstance(entry, str):
            entry = {"en": entry, "ur": ""}
        if not isinstance(entry, dict):
            continue
        english = str(entry.get("en") or "").strip()[
            :MAX_TEMPLATE_HEADING_LENGTH
        ]
        urdu = str(entry.get("ur") or "").strip()[
            :MAX_TEMPLATE_HEADING_LENGTH
        ]
        if not english and not urdu:
            continue
        result[key_text] = {"en": english, "ur": urdu}
        if len(result) >= MAX_TEMPLATE_HEADINGS:
            break
    return result


def normalize_heading_templates(raw: Any) -> list[dict[str, Any]]:
    """Validate the global list of saved heading templates.

    A template stores the top heading text, its show/hide flag, and the
    editable heading labels that were active when it was saved. Names are
    compared case-insensitively; the first occurrence wins. Malformed entries
    are dropped instead of breaking the dialog.
    """
    source = raw if isinstance(raw, (list, tuple)) else []
    result: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for item in source:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:MAX_TEMPLATE_NAME_LENGTH]
        if not name:
            continue
        signature = name.casefold()
        if signature in seen_names:
            continue
        seen_names.add(signature)
        result.append({
            "name": name,
            "title": normalize_pdf_title(item.get("title")),
            "show_title": _as_bool(item.get("show_title"), True),
            "headings": _normalize_template_headings(item.get("headings")),
        })
        if len(result) >= MAX_TEMPLATE_COUNT:
            break
    return result


def get_heading_templates() -> list[dict[str, Any]]:
    """Return saved heading templates, tolerating missing/invalid storage."""
    try:
        stored = get_setting(PDF_HEADING_TEMPLATES_KEY, [])
    except Exception:
        return []
    return normalize_heading_templates(stored)


def set_heading_templates(values: Any) -> list[dict[str, Any]]:
    """Validate and persist the global heading-template list."""
    normalized = normalize_heading_templates(values)
    set_setting(PDF_HEADING_TEMPLATES_KEY, normalized)
    return normalized


def save_heading_template(
    name: Any,
    *,
    title: Any = "",
    show_title: Any = True,
    headings: Any = None,
) -> list[dict[str, Any]]:
    """Add or replace one named template and return the saved list."""
    clean_name = str(name or "").strip()[:MAX_TEMPLATE_NAME_LENGTH]
    if not clean_name:
        raise ValueError("A heading template needs a name.")
    signature = clean_name.casefold()
    templates = [
        item
        for item in get_heading_templates()
        if str(item.get("name") or "").casefold() != signature
    ]
    templates.append({
        "name": clean_name,
        "title": normalize_pdf_title(title),
        "show_title": _as_bool(show_title, True),
        "headings": _normalize_template_headings(headings),
    })
    return set_heading_templates(templates)


def delete_heading_template(name: Any) -> list[dict[str, Any]]:
    """Remove one named template and return the remaining list."""
    target = str(name or "").strip().casefold()
    templates = [
        item
        for item in get_heading_templates()
        if str(item.get("name") or "").casefold() != target
    ]
    return set_heading_templates(templates)


def apply_heading_template(
    template: dict[str, Any] | None,
    current_headings: Any = None,
) -> dict[str, dict[str, str]]:
    """Merge a template's labels over the current heading map.

    Unknown keys are left in place; the Bay/Jeem settings normalizer keeps only
    the keys that form actually uses, so a template can be shared across forms.
    """
    merged = dict(current_headings) if isinstance(current_headings, dict) else {}
    if not isinstance(template, dict):
        return merged
    headings = template.get("headings")
    if isinstance(headings, dict):
        for key, entry in headings.items():
            if isinstance(entry, dict):
                merged[str(key)] = {
                    "en": str(entry.get("en") or ""),
                    "ur": str(entry.get("ur") or ""),
                }
            elif isinstance(entry, str):
                merged[str(key)] = {"en": entry, "ur": ""}
    return merged


def normalize_custom_mm(value: Any) -> str | None:
    """Return a canonical custom dimension string, or ``None`` if invalid."""
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite():
        return None
    if number < _MIN_CUSTOM_MM or number > _MAX_CUSTOM_MM:
        return None
    number = number.quantize(Decimal("0.01"))
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or None


def _normalize_mm(value: Any, default: str) -> str:
    """Return a canonical millimetre string, or the safe default."""
    return normalize_custom_mm(value) or default


def normalize_pdf_page_setup(raw: Any = None) -> dict[str, str]:
    """Validate the saved PDF page setup without inventing dimensions."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_PDF_PAGE_SETUP

    orientation = str(
        source.get("pdf_orientation") or defaults["pdf_orientation"]
    ).strip().lower()
    if orientation not in PDF_ORIENTATIONS:
        orientation = defaults["pdf_orientation"]

    size_value = str(
        source.get("pdf_page_size") or defaults["pdf_page_size"]
    ).strip()
    if size_value.strip().lower() == PDF_PAGE_SIZE_CUSTOM:
        page_size = PDF_PAGE_SIZE_CUSTOM
    else:
        page_size = size_value.upper()
        if page_size not in PDF_PAGE_SIZE_NAMES:
            page_size = defaults["pdf_page_size"]

    return {
        "pdf_orientation": orientation,
        "pdf_page_size": page_size,
        "pdf_custom_width_mm": _normalize_mm(
            source.get("pdf_custom_width_mm"),
            defaults["pdf_custom_width_mm"],
        ),
        "pdf_custom_height_mm": _normalize_mm(
            source.get("pdf_custom_height_mm"),
            defaults["pdf_custom_height_mm"],
        ),
    }


def normalize_hidden_columns(raw: Any = None) -> dict[str, list[str]]:
    """Validate a saved ``{table_group: [column keys]}`` PDF-only map.

    Empty groups are dropped so "no hidden columns" is simply an empty dict.
    Values are kept as plain strings; unknown column keys are harmless because
    the PDF builders only match keys that actually exist in a table.
    """
    source = raw if isinstance(raw, dict) else {}
    result: dict[str, list[str]] = {}
    for group, values in source.items():
        group_key = str(group).strip() if group is not None else ""
        if not group_key:
            continue
        if isinstance(values, str):
            items = [
                part.strip()
                for part in values.replace(",", " ").split()
            ]
        elif isinstance(values, (list, tuple, set)):
            items = [str(value).strip() for value in values]
        else:
            continue
        cleaned: list[str] = []
        for item in items:
            if item and item not in cleaned:
                cleaned.append(item)
        if cleaned:
            result[group_key] = cleaned
    return result


def filter_columns(
    headers: list[str],
    rows: list[list[str]],
    total_row: list[str] | None,
    keys: list[str] | tuple[str, ...],
    hidden: list[str] | tuple[str, ...] | set[str] | None,
) -> tuple[list[str], list[list[str]], list[str] | None]:
    """Drop hidden columns from a PDF table, keeping row alignment.

    Screen and Excel builders never call this; the hidden selection is
    PDF-only. If every column is hidden the headers/rows come back empty and
    the caller can skip the table instead of rendering a broken one.
    """
    hidden_set = {str(key) for key in (hidden or []) if str(key)}
    if not hidden_set:
        return headers, rows, total_row
    keep = [
        index for index, key in enumerate(keys)
        if str(key) not in hidden_set
    ]
    if not keep:
        return [], [], (None if total_row is None else [])
    filtered_headers = [headers[index] for index in keep]
    filtered_rows = [
        [
            row[index] if index < len(row) else ""
            for index in keep
        ]
        for row in rows
    ]
    if total_row is None:
        filtered_total = None
    else:
        filtered_total = [
            total_row[index] if index < len(total_row) else ""
            for index in keep
        ]
    return filtered_headers, filtered_rows, filtered_total


def resolve_pdf_page_size(settings: Any = None) -> tuple[float, float]:
    """Return the PDF media box in points for the saved page setup."""
    setup = normalize_pdf_page_setup(settings)
    if setup["pdf_page_size"] == PDF_PAGE_SIZE_CUSTOM:
        width = float(setup["pdf_custom_width_mm"]) * mm
        height = float(setup["pdf_custom_height_mm"]) * mm
    else:
        width, height = getattr(
            pagesizes, setup["pdf_page_size"], pagesizes.A4,
        )
    if setup["pdf_orientation"] == "landscape":
        width, height = max(width, height), min(width, height)
    else:
        width, height = min(width, height), max(width, height)
    return float(width), float(height)
