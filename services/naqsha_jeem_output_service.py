"""Naqsha Jeem PDF and Excel output (NAQ-9C).

Jeem is a Patwari-created working form. It is not an official government form.
The builders in this module render the JSON-safe document produced by
:func:`services.naqsha_jeem_service.build_jeem_document`. They never read or
rewrite saved land/owner rows from the khewat, and they add no official rates,
legal rules, or official field definitions.

The document is frozen into ``naqsha_jeem_snapshots`` before it is exported, so
later plan edits do not silently change a saved PDF or workbook.

Layout notes:

* each Wanda is printed as an owner section and a land-part section;
* individual areas are shown exactly as the Patwari typed them in the plan;
* Wanda and grand totals are decimal marla, matching the Jeem service;
* blocking errors and warnings are printed and also written to an ``Issues``
  worksheet in the Excel workbook.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from core.build_profile import require_feature
from services.naqsha_layout_service import (
    pdf_file_token,
    print_naqsha_pdf,
    shape_pdf_text,
)
from services import naqsha_font_service
from services import naqsha_pdf_service
from services import naqsha_service

JEEM_EXPORT_DISCLAIMER = (
    "Application-generated Jeem working form built only from the saved Naqsha "
    "khewat and the manually entered Wanda plan. It is not an official "
    "government form and adds no official rates, legal rules, or field "
    "definitions."
)
JEEM_STATUS_LABELS = {
    "valid": "Valid",
    "mismatch": "Mismatch",
}

# v0.2.72: PDF-only column keys, in printed order. Screen and Excel output
# never use these lists to drop columns.
JEEM_OWNER_TABLE_COLUMN_KEYS = ("owner_name", "share", "ownership_area")
JEEM_LAND_TABLE_COLUMN_KEYS = (
    "square_no", "killa_no", "part_label", "land_type", "land_area",
)
JEEM_CURRENT_LAND_SUMMARY_KEYS = (
    "wanda_no", "square_no", "killa_no", "part_label", "land_area",
)
JEEM_PREVIOUS_OWNER_COLUMN_KEYS = ("owner_name", "share", "ownership_area")
JEEM_PREVIOUS_LAND_COLUMN_KEYS = (
    "square_no", "killa_no", "land_type", "land_area",
)
JEEM_WANDA_SUMMARY_COLUMN_KEYS = (
    "wanda_no", "wanda_name", "owner_total", "land_total",
    "difference", "checkage",
)
# v0.2.78: column keys for the read-only current-owner status block (section A)
# so its Excel copy can honour the all-output hidden selection. The per-Wanda
# owner tables have no Wanda column and use JEEM_OWNER_TABLE_COLUMN_KEYS.
JEEM_CURRENT_OWNER_SUMMARY_KEYS = (
    "wanda_no", "owner_name", "share", "ownership_area",
)

# Dialog metadata for the PDF-only column picker.
JEEM_PDF_COLUMN_GROUPS = (
    ("current_owner", "Current Wanda owners (section A)", (
        ("owner_name", "Owner name"),
        ("share", "Share"),
        ("ownership_area", "Ownership area"),
    )),
    ("current_land", "Current land (sections A and B)", (
        ("wanda_no", "Wanda no."),
        ("square_no", "Square no."),
        ("killa_no", "Killa no."),
        ("part_label", "Part"),
        ("land_type", "Land type"),
        ("land_area", "Land area"),
    )),
    ("previous_owner", "Previous owners (section C)", (
        ("owner_name", "Owner name"),
        ("share", "Share"),
        ("ownership_area", "Ownership area"),
    )),
    ("previous_land", "Previous land (section D)", (
        ("square_no", "Square no."),
        ("killa_no", "Killa no."),
        ("land_type", "Land type"),
        ("land_area", "Land area"),
    )),
    ("wanda_summary", "All-wanda totals", (
        ("wanda_no", "Wanda no."),
        ("wanda_name", "Wanda name"),
        ("owner_total", "Wanda ownership total"),
        ("land_total", "Wanda land total"),
        ("difference", "Difference"),
        ("checkage", "Checkage"),
    )),
)

_TITLE_FONT = Font(bold=True, size=14, color="1F4E78")
_LABEL_FONT = Font(bold=True, color="334155")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill(fill_type="solid", fgColor="1F4E78")
_TOTAL_FILL = PatternFill(fill_type="solid", fgColor="E2E8F0")
_WRAP = Alignment(vertical="top", wrap_text=True)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
_SECTION_FONT = Font(bold=True, size=12, color="1F4E78")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _heading(headings: dict[str, Any], key: str, fallback: str) -> str:
    return _text(headings.get(key)).strip() or fallback


def _status_text(value: Any) -> str:
    key = _text(value).strip().casefold()
    return JEEM_STATUS_LABELS.get(key, _text(value))


def _location_text(document: dict[str, Any]) -> str:
    location = document.get("location") or {}
    parts = []
    khewat = _text(location.get("khewat_no")).strip()
    khatoni = _text(location.get("khatoni_no")).strip()
    if khewat:
        parts.append(f"Khewat {khewat}")
    if khatoni:
        parts.append(f"Khatoni {khatoni}")
    for key in ("district", "tehsil", "qanoongoi", "mauza", "province"):
        value = _text(location.get(key)).strip()
        if value:
            parts.append(value)
    return " · ".join(parts)


def _display_datetime(value: Any) -> str:
    text = _text(value).strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text.replace("T", " ", 1)[:16]


def _export_unit(document: dict[str, Any]) -> str:
    """Return the saved export unit (standard K-M-F unless chosen)."""
    unit = _text((document.get("settings") or {}).get("export_area_format"))
    return unit.strip().lower() or "kmf"


def _area(document: dict[str, Any], value: Any) -> str:
    """Format a stored marla value in the export unit."""
    if value is None or value == "":
        return ""
    try:
        decimal_value = Decimal(str(value))
    except (ArithmeticError, TypeError, ValueError):
        return _text(value)
    return naqsha_service.format_area_display(
        decimal_value, _export_unit(document),
    )


def _show_previous(document: dict[str, Any]) -> bool:
    return bool((document.get("settings") or {}).get("show_previous_status"))


def _pdf_show_title(document: dict[str, Any]) -> bool:
    """Return whether the saved top heading should print in the PDF."""
    settings = document.get("settings") or {}
    return bool(settings.get("pdf_show_title", True))


def _pdf_rtl(document: dict[str, Any]) -> bool:
    """Resolve the saved PDF direction, defaulting to the heading language."""
    settings = document.get("settings") or {}
    direction = _text(settings.get("pdf_direction")).strip().lower()
    if direction == "rtl":
        return True
    if direction == "ltr":
        return False
    language = _text(settings.get("heading_language")).strip().lower()
    return language in {"urdu", "both"}


def _all_hidden_columns(document: dict[str, Any], group: str) -> list[str]:
    """Return the saved all-output hidden keys for one table group.

    These apply to the screen summary tables, Excel, and PDF. Editable Wanda
    entry rows ignore them so an input column is never removed.
    """
    settings = document.get("settings") or {}
    return naqsha_pdf_service.normalize_hidden_columns(
        settings.get("hidden_columns"),
    ).get(group, [])


def _hidden_columns(document: dict[str, Any], group: str) -> list[str]:
    """Return the effective PDF-hidden keys: all-output plus PDF-only."""
    settings = document.get("settings") or {}
    combined = list(_all_hidden_columns(document, group))
    for key in naqsha_pdf_service.normalize_hidden_columns(
        settings.get("pdf_hidden_columns"),
    ).get(group, []):
        if key not in combined:
            combined.append(key)
    return combined


def jeem_previous_tables(
    document: dict[str, Any],
) -> tuple[
    tuple[list[str], list[list[str]]],
    tuple[list[str], list[list[str]]],
]:
    """Return the saved Alif owner and land tables for 'previous status'."""
    previous = document.get("previous_status") or {}
    headings = document.get("headings") or {}
    owner_headers = [
        _heading(headings, "owner_name", "Owner name"),
        _heading(headings, "share", "Share"),
        _heading(headings, "ownership_area", "Ownership area"),
    ]
    owner_rows = [
        [
            _text(row.get("owner_name")),
            _text(row.get("share_text")),
            _area(document, row.get("area_marla")),
        ]
        for row in previous.get("owners") or []
    ]
    land_headers = [
        _heading(headings, "square_no", "Square no."),
        _heading(headings, "killa_no", "Killa no."),
        _heading(headings, "land_type", "Land type"),
        _heading(headings, "land_area", "Land area"),
    ]
    land_rows = [
        [
            _text(row.get("square_no")),
            _text(row.get("killa_no")),
            _text(row.get("land_type")),
            _area(document, row.get("area_marla")),
        ]
        for row in previous.get("land") or []
    ]
    return (owner_headers, owner_rows), (land_headers, land_rows)


_STATUS_SECTION_GROUPS = {
    "A": ("current_status", "Current status"),
    "B": ("current_status", "Current status"),
    "C": ("previous_status", "Previous status"),
    "D": ("previous_status", "Previous status"),
}


def status_section_caption(
    document: dict[str, Any], code: str,
) -> str:
    """Return the printed caption for one status section."""
    headings = document.get("headings") or {}
    settings = document.get("settings") or {}
    group_key, fallback = _STATUS_SECTION_GROUPS.get(
        code, ("current_status", "Current status"),
    )
    group = _heading(headings, group_key, fallback)
    label = naqsha_service.status_section_label(
        code, _text(settings.get("heading_language")).strip() or "english",
    )
    return f"{code} · {group} · {label}"


def jeem_status_blocks(
    document: dict[str, Any],
) -> dict[str, tuple[list[str], list[list[str]]]]:
    """Return the read-only A/B/C/D summary tables for Jeem exports."""
    headings = document.get("headings") or {}
    current_owner_headers = [
        _heading(headings, "wanda_no", "Wanda no."),
        _heading(headings, "owner_name", "Owner name"),
        _heading(headings, "share", "Share"),
        _heading(headings, "ownership_area", "Ownership area"),
    ]
    current_land_headers = [
        _heading(headings, "wanda_no", "Wanda no."),
        _heading(headings, "square_no", "Square no."),
        _heading(headings, "killa_no", "Killa no."),
        _heading(headings, "part_label", "Part"),
        _heading(headings, "land_area", "Land area"),
    ]
    current_owner_rows: list[list[str]] = []
    current_land_rows: list[list[str]] = []
    for wanda in document.get("wandas") or []:
        wanda_no = _text(wanda.get("wanda_no"))
        for owner in wanda.get("owners") or []:
            current_owner_rows.append([
                wanda_no,
                _text(owner.get("owner_name")),
                _text(owner.get("share_text")),
                _area(document, owner.get("ownership_marla")),
            ])
        for part in wanda.get("land_parts") or []:
            current_land_rows.append([
                wanda_no,
                _text(part.get("square_no")),
                _text(part.get("killa_no")),
                _text(part.get("part_label") or part.get("killa_display")),
                _area(document, part.get("area_marla")),
            ])
    previous_owner, previous_land = jeem_previous_tables(document)
    return {
        "A": (current_owner_headers, current_owner_rows),
        "B": (current_land_headers, current_land_rows),
        "C": previous_owner,
        "D": previous_land,
    }


def jeem_visible_status_sections(document: dict[str, Any]) -> list[str]:
    """Return enabled status sections in the saved arrangement order."""
    settings = document.get("settings") or {}
    visible = naqsha_service.visible_status_sections(settings)
    return visible or ["A"]


def _summary_text(document: dict[str, Any]) -> str:
    totals = document.get("totals") or {}
    errors = [
        issue for issue in document.get("issues") or []
        if _text(issue.get("severity")) == "error"
    ]
    warnings = [
        issue for issue in document.get("issues") or []
        if _text(issue.get("severity")) == "warning"
    ]
    status = "all checks passed" if document.get("checkage_ok") else (
        f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
    )
    return (
        f"All-wanda ownership: "
        f"{_area(document, totals.get('grand_owner_total_marla')) or '—'} · "
        f"All-wanda land: "
        f"{_area(document, totals.get('grand_land_total_marla')) or '—'} · "
        f"Khewat land: "
        f"{_area(document, totals.get('khewat_land_total_marla')) or '—'} · "
        f"Checkage: {status}"
    )


def jeem_owner_table(
    document: dict[str, Any], wanda: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str]]:
    """Return the owner header/body/total rows for one Wanda."""
    headings = document.get("headings") or {}
    headers = [
        _heading(headings, "owner_name", "Owner name"),
        _heading(headings, "share", "Share"),
        _heading(headings, "ownership_area", "Ownership area"),
    ]
    rows = [
        [
            _text(owner.get("owner_name")),
            _text(owner.get("share_text")),
            _area(document, owner.get("ownership_marla")),
        ]
        for owner in wanda.get("owners") or []
    ]
    total_row = [
        _heading(headings, "owner_total", "Wanda ownership total"),
        "",
        _area(document, wanda.get("owner_total_marla")),
    ]
    return headers, rows, total_row


def jeem_land_table(
    document: dict[str, Any], wanda: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str]]:
    """Return the land-part header/body/total rows for one Wanda."""
    headings = document.get("headings") or {}
    headers = [
        _heading(headings, "square_no", "Square no."),
        _heading(headings, "killa_no", "Killa no."),
        _heading(headings, "part_label", "Part"),
        _heading(headings, "land_type", "Land type"),
        _heading(headings, "land_area", "Land area"),
    ]
    rows = [
        [
            _text(part.get("square_no")),
            _text(part.get("killa_no")),
            _text(part.get("part_label") or part.get("killa_display")),
            _text(part.get("land_type")),
            _area(document, part.get("area_marla")),
        ]
        for part in wanda.get("land_parts") or []
    ]
    total_row = [
        "",
        "",
        "",
        _heading(headings, "land_total", "Wanda land total"),
        _area(document, wanda.get("land_total_marla")),
    ]
    return headers, rows, total_row


def jeem_wanda_summary_table(
    document: dict[str, Any],
) -> tuple[list[str], list[list[str]]]:
    """Return the per-Wanda ownership/land/difference comparison rows."""
    headings = document.get("headings") or {}
    headers = [
        _heading(headings, "wanda_no", "Wanda no."),
        _heading(headings, "wanda_name", "Wanda name"),
        _heading(headings, "owner_total", "Wanda ownership total"),
        _heading(headings, "land_total", "Wanda land total"),
        _heading(headings, "difference", "Difference"),
        _heading(headings, "checkage", "Checkage"),
    ]
    rows = [
        [
            _text(wanda.get("wanda_no")),
            _text(wanda.get("name")),
            _area(document, wanda.get("owner_total_marla")),
            _area(document, wanda.get("land_total_marla")),
            _area(document, wanda.get("difference_marla")),
            _status_text(wanda.get("status")),
        ]
        for wanda in document.get("wandas") or []
    ]
    return headers, rows


def jeem_pdf_owner_table_data(
    document: dict[str, Any], wanda: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str] | None]:
    """Return one Wanda's owner table after PDF-hidden columns are removed."""
    headers, rows, total_row = jeem_owner_table(document, wanda)
    return naqsha_pdf_service.filter_columns(
        headers, rows, total_row,
        JEEM_OWNER_TABLE_COLUMN_KEYS,
        _hidden_columns(document, "current_owner"),
    )


def jeem_pdf_land_table_data(
    document: dict[str, Any], wanda: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str] | None]:
    """Return one Wanda's land table after PDF-hidden columns are removed."""
    headers, rows, total_row = jeem_land_table(document, wanda)
    return naqsha_pdf_service.filter_columns(
        headers, rows, total_row,
        JEEM_LAND_TABLE_COLUMN_KEYS,
        _hidden_columns(document, "current_land"),
    )


def jeem_pdf_status_block_data(
    document: dict[str, Any], code: str,
) -> tuple[list[str], list[list[str]]]:
    """Return a B/C/D status block after PDF-hidden columns are removed."""
    blocks = jeem_status_blocks(document)
    headers, rows = blocks.get(code, ([], []))
    if not rows:
        return [], []
    if code == "B":
        group = "current_land"
        keys = JEEM_CURRENT_LAND_SUMMARY_KEYS
    elif code == "C":
        group = "previous_owner"
        keys = JEEM_PREVIOUS_OWNER_COLUMN_KEYS
    else:
        group = "previous_land"
        keys = JEEM_PREVIOUS_LAND_COLUMN_KEYS
    headers, rows, _ = naqsha_pdf_service.filter_columns(
        headers, rows, None, keys, _hidden_columns(document, group),
    )
    return headers, rows


def jeem_grouped_layout_entries(
    document: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return the grouped Jeem PDF print order for the given document.

    Section 1 is always the saved previous block (previous owners, then
    previous land). Section 2 prints each Wanda's owners and assigned land
    together, followed by that Wanda's difference/checkage note. Entries are
    returned in print order and carry a ``kind``:

    * ``caption`` - ``text`` and ``level`` (``section`` or ``sub``);
    * ``table`` - ``headers``, ``rows``, ``total_row`` and ``wanda_no``;
    * ``note`` - ``text`` for the difference/checkage line;
    * ``message`` - ``text`` for an informational line.

    Hidden columns are already removed here. Keeping the arrangement in data
    form lets tests assert the requested order without parsing PDF bytes.
    """
    headings = document.get("headings") or {}
    entries: list[dict[str, Any]] = []

    previous_tables = jeem_previous_tables(document)
    owner_headers, owner_rows = previous_tables[0]
    land_headers, land_rows = previous_tables[1]
    owner_headers, owner_rows, _ = naqsha_pdf_service.filter_columns(
        owner_headers, owner_rows, None,
        JEEM_PREVIOUS_OWNER_COLUMN_KEYS,
        _hidden_columns(document, "previous_owner"),
    )
    land_headers, land_rows, _ = naqsha_pdf_service.filter_columns(
        land_headers, land_rows, None,
        JEEM_PREVIOUS_LAND_COLUMN_KEYS,
        _hidden_columns(document, "previous_land"),
    )

    if owner_rows or land_rows:
        entries.append({
            "kind": "caption",
            "level": "section",
            "text": _heading(headings, "previous_status", "Previous status"),
        })
        if owner_rows:
            entries.append({
                "kind": "caption",
                "level": "sub",
                "text": _heading(headings, "previous_owners", "Previous owners"),
            })
            entries.append({
                "kind": "table",
                "headers": owner_headers,
                "rows": owner_rows,
                "total_row": None,
                "wanda_no": "",
            })
        if land_rows:
            entries.append({
                "kind": "caption",
                "level": "sub",
                "text": _heading(
                    headings, "previous_land", "Previous land details",
                ),
            })
            entries.append({
                "kind": "table",
                "headers": land_headers,
                "rows": land_rows,
                "total_row": None,
                "wanda_no": "",
            })

    wandas = document.get("wandas") or []
    entries.append({
        "kind": "caption",
        "level": "section",
        "text": _heading(headings, "current_status", "Current status"),
    })
    if not wandas:
        entries.append({
            "kind": "message",
            "text": "No Jeem Wandas are available.",
        })
    for wanda in wandas:
        wanda_no = _text(wanda.get("wanda_no")).strip()
        name = _text(wanda.get("name")).strip()
        label = f"{_heading(headings, 'wanda_no', 'Wanda')} {wanda_no}"
        if name:
            label += f" — {name}"
        entries.append({
            "kind": "caption",
            "level": "section",
            "text": label,
            "wanda_no": wanda_no,
        })

        owner_headers, owner_rows, owner_total = (
            jeem_pdf_owner_table_data(document, wanda)
        )
        if owner_headers:
            entries.append({
                "kind": "caption",
                "level": "sub",
                "text": _heading(headings, "wanda_owners", "Owners"),
                "wanda_no": wanda_no,
            })
            entries.append({
                "kind": "table",
                "headers": owner_headers,
                "rows": owner_rows,
                "total_row": owner_total,
                "wanda_no": wanda_no,
            })

        land_headers, land_rows, land_total = (
            jeem_pdf_land_table_data(document, wanda)
        )
        if land_headers:
            entries.append({
                "kind": "caption",
                "level": "sub",
                "text": _heading(headings, "wanda_land", "Assigned land"),
                "wanda_no": wanda_no,
            })
            entries.append({
                "kind": "table",
                "headers": land_headers,
                "rows": land_rows,
                "total_row": land_total,
                "wanda_no": wanda_no,
            })

        difference = _area(document, wanda.get("difference_marla")) or "0"
        status = _status_text(wanda.get("status")) or "—"
        entries.append({
            "kind": "note",
            "text": (
                f"{_heading(headings, 'difference', 'Difference')}: "
                f"{difference} · "
                f"{_heading(headings, 'checkage', 'Checkage')}: {status}"
            ),
            "wanda_no": wanda_no,
        })
    return entries


def jeem_pdf_summary_table_data(
    document: dict[str, Any],
) -> tuple[list[str], list[list[str]]]:
    """Return the all-Wanda totals table after PDF-hidden columns."""
    headers, rows = jeem_wanda_summary_table(document)
    headers, rows, _ = naqsha_pdf_service.filter_columns(
        headers, rows, None,
        JEEM_WANDA_SUMMARY_COLUMN_KEYS,
        _hidden_columns(document, "wanda_summary"),
    )
    return headers, rows


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def _pdf_cell(value: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(shape_pdf_text(value)), style)


def _pdf_layout(document: dict[str, Any]) -> dict[str, Any]:
    s = (document or {}).get("settings") or {}
    def _f(key, default, lo, hi):
        try:
            v = float(s.get(key, default))
        except Exception:
            v = default
        return max(lo, min(hi, v))
    extra = s.get("pdf_extra_footer_lines") or []
    if isinstance(extra, str):
        extra = [line for line in extra.splitlines()]
    return {
        "row_padding": _f("pdf_row_padding", 2.0, 0.5, 10.0),
        "col_width_scale": _f("pdf_col_width_scale", 100.0, 60.0, 180.0) / 100.0,
        "title_bold": bool(s.get("pdf_title_bold", True)),
        "title_underline": bool(s.get("pdf_title_underline", False)),
        "header_bold": bool(s.get("pdf_header_bold", True)),
        "body_leading": _f("pdf_body_leading", 1.25, 1.0, 2.0),
        "extra_footer_lines": [str(x) for x in extra if str(x).strip()][:20],
    }


def _pdf_block(
    headers: list[str],
    rows: list[list[str]],
    total_row: list[str] | None,
    *,
    width: float,
    font_name: str,
    header_style: ParagraphStyle,
    cell_style: ParagraphStyle,
    total_row_style: ParagraphStyle | None = None,
    rtl: bool = False,
    layout: dict[str, Any] | None = None,
) -> LongTable:
    layout = layout or {}
    column_count = max(1, len(headers))
    column_width = (width / column_count) * float(layout.get("col_width_scale", 1.0) or 1.0)
    # keep total width bounded to requested width
    total = column_width * column_count
    if total > 0:
        column_width = column_width * (width / total)
    if rtl:
        header_style = ParagraphStyle(
            f"{header_style.name}Rtl", parent=header_style, alignment=TA_RIGHT,
        )
        cell_style = ParagraphStyle(
            f"{cell_style.name}Rtl", parent=cell_style, alignment=TA_RIGHT,
        )
    data = [[_pdf_cell(header, header_style) for header in headers]]
    data.extend([_pdf_cell(value, cell_style) for value in row] for row in rows)
    if total_row is not None:
        data.append(
            [_pdf_cell(value, cell_style) for value in total_row]
        )
    if rtl:
        data = [list(reversed(row)) for row in data]
    pad = float(layout.get("row_padding", 2.0) or 2.0)
    table = LongTable(
        data, colWidths=[column_width] * column_count, repeatRows=1,
    )
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 6.1),
        ("LEADING", (0, 0), (-1, -1), 7.6),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
    ]
    if len(data) > 2:
        style.append((
            "ROWBACKGROUNDS", (0, 1), (-1, -2),
            [colors.white, colors.HexColor("#F8FAFC")],
        ))
    if total_row is not None:
        style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")))
    table.setStyle(TableStyle(style))
    return table


def jeem_pdf_page_size(document: dict[str, Any]) -> tuple[float, float]:
    """Return the PDF media box saved with this Jeem document."""
    return naqsha_pdf_service.resolve_pdf_page_size(
        (document or {}).get("settings"),
    )


def _jeem_new_layout_blocks(
    document: dict[str, Any],
    *,
    body_style: ParagraphStyle,
    section_style: ParagraphStyle,
) -> tuple[list[list[Any]], list[list[Any]]]:
    """Build side-by-side flowable blocks for the new Jeem layout (Stage B).

    Returns chunk lists for left/right columns. Each chunk becomes a row in the
    outer side-by-side table so content can split across pages (avoids a single
    giant row that ReportLab cannot split).
    Left: previous/old owners + complete-khewat land.
    Right: all wandas stacked (each with full info + total), then grand totals.
    """
    headings = document.get("headings") or {}

    def caption(text, style=section_style):
        return Paragraph(escape(shape_pdf_text(_text(text))), style)

    def note(text):
        return Paragraph(escape(shape_pdf_text(_text(text))), body_style)

    # Left side chunks
    left: list[list[Any]] = []
    left_header: list[Any] = [caption(_heading(headings, "previous_status", "Previous status"))]
    owner_headers, owner_rows = jeem_previous_tables(document)[0]
    land_headers, land_rows = jeem_previous_tables(document)[1]
    owner_headers, owner_rows, _ = naqsha_pdf_service.filter_columns(
        owner_headers, owner_rows, None,
        JEEM_PREVIOUS_OWNER_COLUMN_KEYS,
        _hidden_columns(document, "previous_owner"),
    )
    land_headers, land_rows, _ = naqsha_pdf_service.filter_columns(
        land_headers, land_rows, None,
        JEEM_PREVIOUS_LAND_COLUMN_KEYS,
        _hidden_columns(document, "previous_land"),
    )
    if owner_rows:
        left_header.append(caption(_heading(headings, "previous_owners", "Previous owners"), body_style))
        left_header.append(("table", owner_headers, owner_rows, None))
    else:
        left_header.append(note("No previous owners."))
    left.append(left_header)

    land_chunk: list[Any] = []
    if land_rows:
        land_chunk.append(caption(_heading(headings, "previous_land", "Previous land details"), body_style))
        land_chunk.append(("table", land_headers, land_rows, None))
    else:
        land_chunk.append(note("No previous land rows."))
    totals = document.get("totals") or {}
    land_chunk.append(Spacer(1, 1.5 * mm))
    land_chunk.append(note(
        f"{_heading(headings, 'khewat_total', 'Khewat total')}: "
        f"{_area(document, totals.get('khewat_land_total_marla'))}"
    ))
    left.append(land_chunk)

    # Footer/checkage on left side too (per user request: both sides).
    left_footer: list[Any] = [caption(_heading(headings, "checkage", "Checkage / Totals"))]
    left_footer.append(note(
        f"{_heading(headings, 'grand_owner_total', 'All-wanda ownership')}: "
        f"{_area(document, totals.get('grand_owner_total_marla'))}"
    ))
    left_footer.append(note(
        f"{_heading(headings, 'grand_land_total', 'All-wanda land')}: "
        f"{_area(document, totals.get('grand_land_total_marla'))}"
    ))
    left_footer.append(note(
        f"{_heading(headings, 'khewat_total', 'Khewat total')}: "
        f"{_area(document, totals.get('khewat_land_total_marla'))}"
    ))
    left_footer.append(note(
        f"{_heading(headings, 'difference', 'Difference')}: "
        f"{_area(document, totals.get('difference_marla'))}"
    ))
    issues = list(document.get("issues") or [])
    errors = [i for i in issues if _text(i.get("severity")) == "error"]
    warnings = [i for i in issues if _text(i.get("severity")) == "warning"]
    checkage_text = "All checks passed" if document.get("checkage_ok") else f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
    left_footer.append(note(f"{_heading(headings, 'checkage', 'Checkage')}: {checkage_text}"))
    left.append(left_footer)

    # Right side chunks: one per wanda + grand totals
    right: list[list[Any]] = []
    wandas = document.get("wandas") or []
    if not wandas:
        right.append([
            caption(_heading(headings, "current_status", "Current status / Wandas")),
            note("No Jeem Wandas are available."),
        ])
    for idx, wanda in enumerate(wandas):
        chunk: list[Any] = []
        if idx == 0:
            chunk.append(caption(_heading(headings, "current_status", "Current status / Wandas")))
        wanda_no = _text(wanda.get("wanda_no")).strip()
        name = _text(wanda.get("name")).strip()
        label = f"{_heading(headings, 'wanda_no', 'Wanda')} {wanda_no}"
        if name:
            label += f" - {name}"
        chunk.append(caption(label))
        o_headers, o_rows, o_total = jeem_pdf_owner_table_data(document, wanda)
        if o_headers:
            chunk.append(caption(_heading(headings, "wanda_owners", "Owners"), body_style))
            chunk.append(("table", o_headers, o_rows, o_total))
        l_headers, l_rows, l_total = jeem_pdf_land_table_data(document, wanda)
        if l_headers:
            chunk.append(caption(_heading(headings, "wanda_land_parts", "Land parts"), body_style))
            chunk.append(("table", l_headers, l_rows, l_total))
        difference = _area(document, wanda.get("difference_marla")) or "0"
        status = _status_text(wanda.get("status")) or "-"
        chunk.append(note(
            f"{_heading(headings, 'difference', 'Difference')}: {difference} | "
            f"{_heading(headings, 'checkage', 'Checkage')}: {status}"
        ))
        right.append(chunk)

    totals_chunk: list[Any] = [caption(_heading(headings, "grand_owner_total", "All-wanda totals"))]
    summary_headers, summary_rows = jeem_pdf_summary_table_data(document)
    if summary_rows and summary_headers:
        totals_chunk.append(("table", summary_headers, summary_rows, None))
    totals_chunk.append(note(
        f"{_heading(headings, 'grand_owner_total', 'All-wanda ownership')}: "
        f"{_area(document, totals.get('grand_owner_total_marla'))}"
    ))
    totals_chunk.append(note(
        f"{_heading(headings, 'grand_land_total', 'All-wanda land')}: "
        f"{_area(document, totals.get('grand_land_total_marla'))}"
    ))
    totals_chunk.append(note(
        f"{_heading(headings, 'khewat_total', 'Khewat total')}: "
        f"{_area(document, totals.get('khewat_land_total_marla'))}"
    ))
    totals_chunk.append(note(
        f"{_heading(headings, 'difference', 'Difference')}: "
        f"{_area(document, totals.get('difference_marla'))}"
    ))
    issues = list(document.get("issues") or [])
    errors = [i for i in issues if _text(i.get("severity")) == "error"]
    warnings = [i for i in issues if _text(i.get("severity")) == "warning"]
    checkage_text = "All checks passed" if document.get("checkage_ok") else f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
    totals_chunk.append(note(f"{_heading(headings, 'checkage', 'Checkage')}: {checkage_text}"))
    right.append(totals_chunk)
    return left, right


def _render_jeem_new_column(
    blocks: list[Any],
    *,
    width: float,
    font_name: str,
    header_style: ParagraphStyle,
    cell_style: ParagraphStyle,
    rtl: bool,
    layout: dict[str, Any] | None = None,
) -> list[Any]:
    """Convert block descriptors into flowables for one side column."""
    flow: list[Any] = []
    for block in blocks:
        if isinstance(block, tuple) and block and block[0] == "table":
            _, headers, rows, total_row = block
            flow.append(_pdf_block(
                headers, rows, total_row,
                width=width, font_name=font_name,
                header_style=header_style, cell_style=cell_style,
                rtl=rtl,
                layout=layout,
            ))
            flow.append(Spacer(1, 1.2 * mm))
        else:
            flow.append(block)
    return flow


def build_jeem_pdf(document: dict[str, Any]) -> bytes:
    """Render one frozen Jeem document as a print-ready PDF."""
    require_feature("exports", "naqsha")
    pdf_layout = _pdf_layout(document)
    output = BytesIO()
    page_size = jeem_pdf_page_size(document)
    pdf = SimpleDocTemplate(
        output,
        pagesize=page_size,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title=_text(document.get("title")) or "Naqsha Jeem",
        author="Land Office Manager",
    )
    fonts = naqsha_font_service.resolve_pdf_fonts(document.get("settings"))
    roles = fonts["fonts"]
    heading_font = roles["heading"]["font_name"]
    heading_size = roles["heading"]["font_size"]
    table_heading_font = roles["table_heading"]["font_name"]
    table_heading_size = roles["table_heading"]["font_size"]
    body_font = roles["body"]["font_name"]
    body_size = roles["body"]["font_size"]
    footer_font = roles["footer"]["font_name"]
    footer_size = roles["footer"]["font_size"]
    cell_size = naqsha_font_service.table_body_size(body_size)
    section_size = naqsha_font_service.section_heading_size(
        heading_size, "jeem",
    )
    font_name = body_font
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "JeemTitle",
        parent=styles["Title"],
        fontName=heading_font,
        fontSize=heading_size,
        leading=round(heading_size * 1.2, 2),
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1F4E78"),
        spaceAfter=3 * mm,
        underline=1 if pdf_layout.get("title_underline") else 0,
    )
    body = ParagraphStyle(
        "JeemBody",
        parent=styles["BodyText"],
        fontName=body_font,
        fontSize=body_size,
        leading=round(body_size * 1.375, 2),
        wordWrap="LTR",
        textColor=colors.HexColor("#334155"),
    )
    wanda_style = ParagraphStyle(
        "JeemWanda",
        parent=body,
        fontName=heading_font,
        fontSize=section_size,
        leading=round(section_size * 1.3, 2),
        textColor=colors.HexColor("#1F4E78"),
        spaceBefore=2 * mm,
        spaceAfter=1 * mm,
    )
    cell_style = ParagraphStyle(
        "JeemCell",
        parent=body,
        fontSize=cell_size,
        leading=round(cell_size * 1.25, 2),
    )
    header_style = ParagraphStyle(
        "JeemHeader",
        parent=cell_style,
        fontName=table_heading_font,
        textColor=colors.white,
        fontSize=table_heading_size,
        leading=round(table_heading_size * 1.25, 2),
    )
    error_style = ParagraphStyle(
        "JeemIssueError",
        parent=body,
        textColor=colors.HexColor("#B91C1C"),
    )
    warning_style = ParagraphStyle(
        "JeemIssueWarning",
        parent=body,
        textColor=colors.HexColor("#B45309"),
    )

    story: list[Any] = []
    if _pdf_show_title(document):
        story.append(Paragraph(
            escape(shape_pdf_text(_text(document.get("title")) or "Naqsha Jeem")),
            title_style,
        ))
    generated_text = (
        _display_datetime(document.get("generated_at"))
        if document.get("generated_at")
        else ""
    )
    source_note = _text(
        (document.get("location") or {}).get("source_note")
    ).strip()
    header_lines = naqsha_pdf_service.build_pdf_header_lines(
        document.get("settings"),
        location=_location_text(document),
        generated=generated_text,
        summary=_summary_text(document),
        note=_text(document.get("note")).strip(),
        source=source_note,
        disclaimer=JEEM_EXPORT_DISCLAIMER,
    )
    for line in header_lines:
        story.append(Paragraph(escape(shape_pdf_text(line)), body))
    story.append(Spacer(1, 2 * mm))

    headings = document.get("headings") or {}
    table_width = page_size[0] - 20 * mm
    settings = document.get("settings") or {}
    layout = _text(settings.get("pdf_section_layout")).strip().lower()
    export_mode = _text(settings.get("pdf_export_mode")).strip().lower() or "legacy"
    rtl = _pdf_rtl(document)

    def add_grouped_block(
        headers: list[str],
        rows: list[list[str]],
        total_row: list[str] | None,
    ) -> None:
        if not headers:
            return
        story.append(_pdf_block(
            headers, rows, total_row,
            width=table_width, font_name=font_name,
            header_style=header_style, cell_style=cell_style,
            rtl=rtl,
            layout=pdf_layout,
        ))
        story.append(Spacer(1, 1.5 * mm))

    if export_mode == "new":
        # Stage B: side-by-side layout (left=old owners+complete khewat land,
        # right=wanda blocks stacked then grand totals). Legacy mode unchanged.
        # Built as multiple outer rows so ReportLab can split across pages.
        left_chunks, right_chunks = _jeem_new_layout_blocks(
            document,
            body_style=body,
            section_style=wanda_style,
        )
        col_gap = 4 * mm
        col_width = (table_width - col_gap) / 2

        def _render_chunks(chunks):
            rendered = []
            for chunk in chunks:
                flow = _render_jeem_new_column(
                    chunk, width=col_width, font_name=font_name,
                    header_style=header_style, cell_style=cell_style, rtl=rtl,
                    layout=pdf_layout,
                )
                rendered.append(flow or [Paragraph("", body)])
            return rendered

        left_rows = _render_chunks(left_chunks)
        right_rows = _render_chunks(right_chunks)
        row_count = max(len(left_rows), len(right_rows), 1)
        while len(left_rows) < row_count:
            left_rows.append([Paragraph("", body)])
        while len(right_rows) < row_count:
            right_rows.append([Paragraph("", body)])

        data_rows = []
        for i in range(row_count):
            lflow, rflow = left_rows[i], right_rows[i]
            data_rows.append([rflow, lflow] if rtl else [lflow, rflow])
        side_table = LongTable(data_rows, colWidths=[col_width, col_width], hAlign="LEFT")
        side_table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        story.append(side_table)
    elif layout == "grouped":
        # v0.2.76: section 1 is the saved previous block; section 2 prints each
        # Wanda's owners and assigned land together. This is the arrangement
        # the developer requested while the classic A/B/C/D order stays
        # available as a separate saved option. The print order lives in
        # ``jeem_grouped_layout_entries`` so it can be tested directly.
        for entry in jeem_grouped_layout_entries(document):
            kind = entry.get("kind")
            if kind == "caption":
                style = wanda_style if entry.get("level") == "section" else body
                story.append(Paragraph(
                    escape(shape_pdf_text(entry.get("text"))), style,
                ))
            elif kind == "message":
                story.append(Paragraph(entry.get("text"), body))
            elif kind == "table":
                add_grouped_block(
                    entry.get("headers") or [],
                    entry.get("rows") or [],
                    entry.get("total_row"),
                )
            elif kind == "note":
                story.append(Paragraph(
                    escape(shape_pdf_text(entry.get("text"))), body,
                ))
    else:
        for code in jeem_visible_status_sections(document):
            caption = status_section_caption(document, code)
            if code == "A":
                story.append(Paragraph(
                    escape(shape_pdf_text(caption)), wanda_style,
                ))
                wandas = document.get("wandas") or []
                if not wandas:
                    story.append(Paragraph(
                        "No Jeem Wandas are available.", body,
                    ))
                for wanda in wandas:
                    wanda_no = _text(wanda.get("wanda_no")).strip()
                    name = _text(wanda.get("name")).strip()
                    label = f"{_heading(headings, 'wanda_no', 'Wanda')} {wanda_no}"
                    if name:
                        label += f" — {name}"
                    story.append(Paragraph(
                        escape(shape_pdf_text(label)), wanda_style,
                    ))

                    owner_headers, owner_rows, owner_total = (
                        jeem_pdf_owner_table_data(document, wanda)
                    )
                    if owner_headers:
                        story.append(_pdf_block(
                            owner_headers, owner_rows, owner_total,
                            width=table_width, font_name=font_name,
                            header_style=header_style, cell_style=cell_style,
                            rtl=rtl,
                        ))
                        story.append(Spacer(1, 1.5 * mm))

                    land_headers, land_rows, land_total = (
                        jeem_pdf_land_table_data(document, wanda)
                    )
                    if land_headers:
                        story.append(_pdf_block(
                            land_headers, land_rows, land_total,
                            width=table_width, font_name=font_name,
                            header_style=header_style, cell_style=cell_style,
                            rtl=rtl,
                        ))
                    difference = (
                        _area(document, wanda.get("difference_marla")) or "0"
                    )
                    status = _status_text(wanda.get("status")) or "—"
                    story.append(Paragraph(
                        escape(shape_pdf_text(
                            f"{_heading(headings, 'difference', 'Difference')}: "
                            f"{difference} · "
                            f"{_heading(headings, 'checkage', 'Checkage')}: "
                            f"{status}"
                        )),
                        body,
                    ))
                continue
            headers_block, rows_block = jeem_pdf_status_block_data(document, code)
            if not headers_block or not rows_block:
                continue
            story.append(Paragraph(
                escape(shape_pdf_text(caption)), wanda_style,
            ))
            story.append(_pdf_block(
                headers_block, rows_block, None,
                width=table_width, font_name=font_name,
                header_style=header_style, cell_style=cell_style,
                rtl=rtl,
            ))
            story.append(Spacer(1, 1.5 * mm))

    if export_mode != "new":
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(
            escape(shape_pdf_text(_heading(
                headings, "grand_owner_total", "All-wanda totals",
            ))),
            wanda_style,
        ))
        summary_headers, summary_rows = jeem_pdf_summary_table_data(document)
        if summary_rows and summary_headers:
            story.append(_pdf_block(
                summary_headers, summary_rows, None,
                width=table_width, font_name=font_name,
                header_style=header_style, cell_style=cell_style,
                rtl=rtl,
            ))

        totals = document.get("totals") or {}
        story.append(Paragraph(
            escape(shape_pdf_text(
                f"{_heading(headings, 'grand_owner_total', 'All-wanda ownership')}: "
                f"{_area(document, totals.get('grand_owner_total_marla')) or '—'} · "
                f"{_heading(headings, 'grand_land_total', 'All-wanda land')}: "
                f"{_area(document, totals.get('grand_land_total_marla')) or '—'} · "
                f"{_heading(headings, 'khewat_total', 'Khewat total')}: "
                f"{_area(document, totals.get('khewat_land_total_marla')) or '—'} · "
                f"{_heading(headings, 'difference', 'Difference')}: "
                f"{_area(document, totals.get('difference_marla')) or '—'}"
            )),
            body,
        ))

    font_warnings = list(fonts.get("warnings") or [])
    if font_warnings:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph("PDF font warnings", wanda_style))
        for warning in font_warnings:
            story.append(Paragraph(
                "• " + escape(shape_pdf_text(warning)), warning_style,
            ))

    issues = list(document.get("issues") or [])
    story.append(Spacer(1, 2 * mm))
    for line in (pdf_layout.get("extra_footer_lines") or []):
        story.append(Paragraph(escape(shape_pdf_text(line)), body))

    story.append(Paragraph("Checkage issues", wanda_style))
    if not issues:
        story.append(Paragraph(
            escape(shape_pdf_text("No checkage issues were recorded.")), body,
        ))
    for issue in issues:
        severity = _text(issue.get("severity")).strip().lower()
        prefix = "Error" if severity == "error" else "Warning"
        wanda_ref = _text(issue.get("wanda_no")).strip()
        if wanda_ref:
            prefix += f" · Wanda {wanda_ref}"
        story.append(Paragraph(
            escape(shape_pdf_text(
                f"• [{prefix}] {_text(issue.get('message'))}"
            )),
            error_style if severity == "error" else warning_style,
        ))

    def footer(canvas, _pdf):
        canvas.saveState()
        canvas.setFont(footer_font, footer_size)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(
            10 * mm, 6 * mm,
            "Land Office Manager · Naqsha Jeem",
        )
        canvas.drawRightString(
            page_size[0] - 10 * mm, 6 * mm, f"Page {_pdf.page}",
        )
        canvas.restoreState()

    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

def _worksheet_title(workbook: Workbook, name: str):
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    return sheet


def _write_meta(
    sheet, rows: list[tuple[str, str]], *, columns: int,
    start_row: int = 1,
) -> int:
    row_number = start_row
    for label, value in rows:
        label_cell = sheet.cell(row=row_number, column=1, value=label)
        label_cell.font = _LABEL_FONT
        value_cell = sheet.cell(row=row_number, column=2, value=value)
        value_cell.alignment = _WRAP
        if columns > 1:
            sheet.merge_cells(
                start_row=row_number,
                start_column=2,
                end_row=row_number,
                end_column=max(2, columns),
            )
        row_number += 1
    return row_number


def _write_block(
    sheet,
    start_row: int,
    headers: list[str],
    rows: list[list[str]],
    total_row: list[str] | None = None,
) -> int:
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row=start_row, column=column, value=header)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _CENTER
    for offset, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(
                row=start_row + offset, column=column, value=value,
            )
            cell.alignment = _WRAP
    row_number = start_row + len(rows)
    if total_row is not None:
        row_number += 1
        for column, value in enumerate(total_row, start=1):
            cell = sheet.cell(row=row_number, column=column, value=value)
            cell.font = _LABEL_FONT
            cell.fill = _TOTAL_FILL
            cell.alignment = _WRAP
    return row_number + 2


def _write_section(sheet, row: int, text: str, *, columns: int) -> int:
    cell = sheet.cell(row=row, column=1, value=text)
    cell.font = _SECTION_FONT
    if columns > 1:
        sheet.merge_cells(
            start_row=row, start_column=1, end_row=row, end_column=columns,
        )
    return row + 1


def build_jeem_excel(document: dict[str, Any]) -> bytes:
    """Build a formatted Jeem workbook from one frozen Jeem document."""
    require_feature("exports", "naqsha")
    generated = _display_datetime(document.get("generated_at"))
    headings = document.get("headings") or {}
    wandas = list(document.get("wandas") or [])
    issues = list(document.get("issues") or [])
    settings = document.get("settings") or {}
    export_mode = _text(settings.get("pdf_export_mode")).strip().lower() or "legacy"
    columns = 13 if export_mode == "new" else 5

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Jeem"
    sheet.sheet_view.showGridLines = False

    errors = [
        issue for issue in issues
        if _text(issue.get("severity")) == "error"
    ]
    warnings = [
        issue for issue in issues
        if _text(issue.get("severity")) == "warning"
    ]
    checkage_text = (
        "All checks passed" if document.get("checkage_ok") else
        f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
    )

    if export_mode != "new":
        sheet["A1"] = _text(document.get("title")) or "Naqsha Jeem"
        sheet["A1"].font = _TITLE_FONT
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columns)
        sheet["A2"] = (
            "Application-generated Jeem working form built from the saved Naqsha "
            "khewat and the manually entered Wanda plan."
        )
        sheet["A2"].font = Font(italic=True, color="64748B")
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=columns)
        next_row = _write_meta(sheet, [
            ("Generated", generated),
            ("Location", _location_text(document)),
            ("Note", _text(document.get("note"))),
            ("Summary", _summary_text(document)),
            ("Checkage", checkage_text),
            ("Source", _text((document.get("location") or {}).get("source_note"))),
            ("Disclaimer", JEEM_EXPORT_DISCLAIMER),
        ], columns=columns, start_row=4)
    else:
        next_row = 4

    if export_mode == "new":
        # Template-based side-by-side layout (matches jeem_new_rtl.xlsx structure).
        # RTL: left block (A-G)=before division, right block (H-M)=after division (as template).
        # LTR: flip sides.
        rtl_mode = _pdf_rtl(document)
        before_start = 1 if rtl_mode else 8  # A or H
        after_start = 8 if rtl_mode else 1
        # column offsets within 7-col block
        # before: [khewat, name, share, malkiat, murabba, killa, raqba]
        # after:  [name, raqba, share, murabba, killa, raqba_tadadi]
        def _c(block_start, offset):
            return block_start + offset

        # widen columns
        widths = {1:10,2:24,3:14,4:12,5:8,6:8,7:10,8:24,9:12,10:14,11:8,12:8,13:10}
        for col, w in widths.items():
            sheet.column_dimensions[get_column_letter(col)].width = w

        # Title / meta
        sheet["A1"] = _text(document.get("title")) or "Naqsha Jeem"
        sheet["A1"].font = _TITLE_FONT
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=13)
        sheet["A2"] = "Application-generated Jeem working form built from the saved Naqsha khewat and the manually entered Wanda plan."
        sheet["A2"].font = Font(italic=True, color="64748B")
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=13)

        # Top meta rows (compact)
        meta_row = 3
        meta_items = [
            ("Location", _location_text(document)),
            ("Generated", generated),
            ("Checkage", checkage_text),
            ("Source", _text((document.get("location") or {}).get("source_note"))),
        ]
        for i, (label, value) in enumerate(meta_items):
            cell = sheet.cell(row=meta_row+i, column=1, value=f"{label}: {value}")
            cell.font = Font(size=9, color="475569")
            sheet.merge_cells(start_row=meta_row+i, start_column=1, end_row=meta_row+i, end_column=13)
        # section headers row
        hdr = meta_row + len(meta_items) + 1
        # block titles
        btitle = sheet.cell(row=hdr, column=_c(before_start,0), value=_heading(headings, "previous_status", "کیفیت کھیوٹ ہذا قبل از تقسیم"))
        btitle.font = _SECTION_FONT; btitle.alignment = _CENTER
        sheet.merge_cells(start_row=hdr, start_column=_c(before_start,0), end_row=hdr, end_column=_c(before_start,6))
        atitle = sheet.cell(row=hdr, column=_c(after_start,0), value=_heading(headings, "current_status", "کیفیت کھیوٹ بعد از تقسیم"))
        atitle.font = _SECTION_FONT; atitle.alignment = _CENTER
        sheet.merge_cells(start_row=hdr, start_column=_c(after_start,0), end_row=hdr, end_column=_c(after_start,5))
        # column headers (2 rows like template)
        h1 = hdr + 1
        h2 = hdr + 2
        before_headers = [
            (_heading(headings, "khewat_no", "کھیوٹ"), _heading(headings, "khatoni_no", "کھتونی")),
            (_heading(headings, "previous_owners", "نام مالکان (قبل از تقسیم)"), None),
            (_heading(headings, "share", "???"), None),
            (_heading(headings, "ownership_area", "ملکیت"), None),
            (_heading(headings, "square_no", "مربع نمبر"), None),
            (_heading(headings, "killa_no", "نمبر خسرہ"), None),
            (_heading(headings, "land_area", "رقبہ تعدادی"), None),
        ]
        after_headers = [
            (_heading(headings, "owner_name", "نام مالک (بعد از تقسیم)"), None),
            (_heading(headings, "ownership_area", "رقبہ"), None),
            (_heading(headings, "share", "???"), None),
            (_heading(headings, "square_no", "مربع نمبر"), None),
            (_heading(headings, "killa_no", "نمبر خسرہ"), None),
            (_heading(headings, "land_area", "رقبہ تعدادی"), None),
        ]
        def _write_hdrs(block_start, headers):
            for i,(top, bottom) in enumerate(headers):
                col = block_start + i
                cell = sheet.cell(row=h1, column=col, value=top)
                cell.font = _HEADER_FONT; cell.fill = _HEADER_FILL; cell.alignment = _CENTER
                cell2 = sheet.cell(row=h2, column=col, value=bottom or "")
                cell2.font = _HEADER_FONT; cell2.fill = _HEADER_FILL; cell2.alignment = _CENTER
                if not bottom:
                    sheet.merge_cells(start_row=h1, start_column=col, end_row=h2, end_column=col)
        _write_hdrs(before_start, before_headers)
        _write_hdrs(after_start, after_headers)
        # ensure bottom header cells in merged khewat/khatauni have fill/font
        for r in (h1,h2):
            c = sheet.cell(row=r, column=_c(before_start,0))
            c.font = _HEADER_FONT; c.fill = _HEADER_FILL; c.alignment = _CENTER

        data_start = h2 + 1

        # ---- Left/before block data ----
        prev = document.get("previous_status") or {}
        prev_owners = list(prev.get("owners") or [])
        prev_lands = list(prev.get("land") or [])
        location = document.get("location") or {}
        khewat_no = _text(location.get("khewat_no")).strip()
        khatoni_no = _text(location.get("khatoni_no")).strip()

        # Build rows: interleave owners and land like template (owner row can carry first land)
        before_rows = []
        max_len = max(len(prev_owners), len(prev_lands), 1)
        for i in range(max_len):
            row = [""] * 7
            if i < len(prev_owners):
                o = prev_owners[i]
                row[0] = khewat_no if i == 0 else ""
                row[1] = _text(o.get("owner_name"))
                row[2] = _text(o.get("share_text"))
                row[3] = _area(document, o.get("area_marla"))
            elif i == len(prev_owners) and khatoni_no and len(prev_owners) > 0:
                # no-op; khatoni shown in header
                pass
            if i < len(prev_lands):
                l = prev_lands[i]
                row[4] = _text(l.get("square_no"))
                row[5] = _text(l.get("killa_no"))
                row[6] = _area(document, l.get("area_marla"))
            # if owner exists but no land on this slot, still include owner row
            if any(str(v).strip() for v in row):
                before_rows.append(row)
        # if owners more than lands already handled; if lands more than owners also handled
        # ensure at least something
        if not before_rows:
            before_rows = [["", "No previous owners/land.", "", "", "", "", ""]]

        # write before rows
        brow = data_start
        for row in before_rows:
            for i, v in enumerate(row):
                cell = sheet.cell(row=brow, column=_c(before_start,i), value=v)
                cell.alignment = _WRAP
            brow += 1
        # total row for before block (khewat total / pieces)
        totals = document.get("totals") or {}
        total_land_count = len(prev_lands)
        khewat_total = _area(document, totals.get("khewat_land_total_marla"))
        bt = brow
        # place "میزان کل" under malkiat/name area like template
        sheet.cell(row=bt, column=_c(before_start,3), value="میزان کل").font = _LABEL_FONT
        sheet.cell(row=bt, column=_c(before_start,4), value="قطعات").font = _LABEL_FONT
        sheet.cell(row=bt, column=_c(before_start,5), value=total_land_count).font = _LABEL_FONT
        sheet.cell(row=bt, column=_c(before_start,6), value=khewat_total).font = _LABEL_FONT
        for i in range(7):
            sheet.cell(row=bt, column=_c(before_start,i)).fill = _TOTAL_FILL
        brow = bt + 2

        # ---- Right/after block data (wandas stacked) ----
        arow = data_start
        if not wandas:
            sheet.cell(row=arow, column=_c(after_start,0), value="No Jeem Wandas are available.").alignment = _WRAP
            arow += 2
        for wanda in wandas:
            wanda_no = _text(wanda.get("wanda_no")).strip()
            wname = _text(wanda.get("name")).strip()
            label = f"ونڈہ نمبر {wanda_no}" if wanda_no else _heading(headings, "wanda_no", "Wanda")
            if wname:
                label += f" - {wname}"
            # wanda heading merged across after block
            cell = sheet.cell(row=arow, column=_c(after_start,0), value=label)
            cell.font = _SECTION_FONT; cell.alignment = _CENTER
            sheet.merge_cells(start_row=arow, start_column=_c(after_start,0), end_row=arow, end_column=_c(after_start,5))
            arow += 1

            owners = list(wanda.get("owners") or [])
            parts = list(wanda.get("land_parts") or [])
            max_len2 = max(len(owners), len(parts), 1)
            for i in range(max_len2):
                rowvals = [""] * 6
                if i < len(owners):
                    o = owners[i]
                    rowvals[0] = _text(o.get("owner_name"))
                    rowvals[1] = _area(document, o.get("ownership_marla"))
                    rowvals[2] = _text(o.get("share_text"))
                if i < len(parts):
                    p = parts[i]
                    rowvals[3] = _text(p.get("square_no"))
                    rowvals[4] = _text(p.get("killa_no"))
                    rowvals[5] = _area(document, p.get("area_marla"))
                if any(str(v).strip() for v in rowvals):
                    for j, v in enumerate(rowvals):
                        cell = sheet.cell(row=arow, column=_c(after_start,j), value=v)
                        cell.alignment = _WRAP
                    arow += 1

            # per-wanda total row (template: میزان کل, ownership total, 1/1, قطعات, count, land total)
            w_owner_total = _area(document, wanda.get("owner_total_marla"))
            w_land_total = _area(document, wanda.get("land_total_marla"))
            pieces = len(parts)
            total_vals = ["میزان کل", w_owner_total, "1/1", "قطعات", pieces, w_land_total]
            for j, v in enumerate(total_vals):
                cell = sheet.cell(row=arow, column=_c(after_start,j), value=v)
                cell.font = _LABEL_FONT; cell.fill = _TOTAL_FILL; cell.alignment = _WRAP
            arow += 1
            # small gap between wandas
            arow += 1

        # Footer/checkage on both sides (per user request: apply at both sides).
        totals = document.get("totals") or {}
        def _footer_rows(block_start, row):
            rows = [
                (_heading(headings, "grand_owner_total", "All-wanda ownership"), _area(document, totals.get("grand_owner_total_marla"))),
                (_heading(headings, "grand_land_total", "All-wanda land"), _area(document, totals.get("grand_land_total_marla"))),
                (_heading(headings, "khewat_total", "Khewat total"), _area(document, totals.get("khewat_land_total_marla"))),
                (_heading(headings, "difference", "Difference"), _area(document, totals.get("difference_marla"))),
                (_heading(headings, "checkage", "Checkage"), checkage_text),
            ]
            for label, value in rows:
                c1 = sheet.cell(row=row, column=block_start, value=label)
                c1.font = _LABEL_FONT
                c2 = sheet.cell(row=row, column=block_start+1, value=value)
                c2.alignment = _WRAP
                # merge value across remaining columns in block
                span_end = block_start + (6 if block_start == before_start else 5)
                if span_end > block_start+1:
                    try:
                        sheet.merge_cells(start_row=row, start_column=block_start+1, end_row=row, end_column=span_end)
                    except Exception:
                        pass
                row += 1
            return row
        # left footer
        brow += 1
        brow = _footer_rows(before_start, brow)
        # right footer
        arow += 1
        arow = _footer_rows(after_start, arow)

        next_row = max(brow, arow) + 1
    else:
        if not wandas:
            next_row = _write_section(
                sheet, next_row, "No Jeem Wandas are available.",
                columns=columns,
            )

        for wanda in wandas:
            wanda_no = _text(wanda.get("wanda_no")).strip()
            name = _text(wanda.get("name")).strip()
            label = f"{_heading(headings, 'wanda_no', 'Wanda')} {wanda_no}"
            if name:
                label += f" - {name}"
            next_row = _write_section(
                sheet, next_row, label, columns=columns,
            )
            owner_headers, owner_rows, owner_total = jeem_owner_table(
                document, wanda,
            )
            owner_headers, owner_rows, owner_total = (
                naqsha_pdf_service.filter_columns(
                    owner_headers, owner_rows, owner_total,
                    JEEM_OWNER_TABLE_COLUMN_KEYS,
                    _all_hidden_columns(document, "current_owner"),
                )
            )
            if owner_headers:
                next_row = _write_block(
                    sheet, next_row, owner_headers, owner_rows, owner_total,
                )
            land_headers, land_rows, land_total = jeem_land_table(
                document, wanda,
            )
            land_headers, land_rows, land_total = (
                naqsha_pdf_service.filter_columns(
                    land_headers, land_rows, land_total,
                    JEEM_LAND_TABLE_COLUMN_KEYS,
                    _all_hidden_columns(document, "current_land"),
                )
            )
            if land_headers:
                next_row = _write_block(
                    sheet, next_row, land_headers, land_rows, land_total,
                )
            difference = _text(wanda.get("difference_marla")) or "0"
            status = _status_text(wanda.get("status")) or "-"
            cell = sheet.cell(
                row=next_row,
                column=1,
                value=(
                    f"{_heading(headings, 'difference', 'Difference')}: "
                    f"{difference} | {_heading(headings, 'checkage', 'Checkage')}: "
                    f"{status}"
                ),
            )
            cell.alignment = _WRAP
            sheet.merge_cells(
                start_row=next_row, start_column=1,
                end_row=next_row, end_column=columns,
            )
            next_row += 2

        next_row = _write_section(
            sheet, next_row,
            _heading(headings, "grand_owner_total", "All-wanda totals"),
            columns=columns,
        )
        summary_headers, summary_rows = jeem_wanda_summary_table(document)
        summary_headers, summary_rows, _ = naqsha_pdf_service.filter_columns(
            summary_headers, summary_rows, None,
            JEEM_WANDA_SUMMARY_COLUMN_KEYS,
            _all_hidden_columns(document, "wanda_summary"),
        )
        if summary_rows:
            next_row = _write_block(
                sheet, next_row, summary_headers, summary_rows, None,
            )
        totals = document.get("totals") or {}
        next_row = _write_meta(sheet, [
            (
                _heading(headings, "grand_owner_total", "All-wanda ownership"),
                _area(document, totals.get("grand_owner_total_marla")),
            ),
            (
                _heading(headings, "grand_land_total", "All-wanda land"),
                _area(document, totals.get("grand_land_total_marla")),
            ),
            (
                _heading(headings, "khewat_total", "Khewat total"),
                _area(document, totals.get("khewat_land_total_marla")),
            ),
            (
                _heading(headings, "difference", "Difference"),
                _area(document, totals.get("difference_marla")),
            ),
        ], columns=columns, start_row=next_row)

    for column in range(1, columns + 1):
        sheet.column_dimensions[get_column_letter(column)].width = (
            28 if column == 1 else 18
        )

    status_sheet = _worksheet_title(workbook, "Status sections")
    status_sheet["A1"] = "Status sections"
    status_sheet["A1"].font = _TITLE_FONT
    status_row = 3
    blocks = jeem_status_blocks(document)
    for code in jeem_visible_status_sections(document):
        headers_block, rows_block = blocks.get(code, ([], []))
        if not rows_block:
            continue
        if code == "A":
            keys = JEEM_CURRENT_OWNER_SUMMARY_KEYS
            group = "current_owner"
        elif code == "B":
            keys = JEEM_CURRENT_LAND_SUMMARY_KEYS
            group = "current_land"
        elif code == "C":
            keys = JEEM_PREVIOUS_OWNER_COLUMN_KEYS
            group = "previous_owner"
        else:
            keys = JEEM_PREVIOUS_LAND_COLUMN_KEYS
            group = "previous_land"
        headers_block, rows_block, _ = naqsha_pdf_service.filter_columns(
            headers_block, rows_block, None,
            keys, _all_hidden_columns(document, group),
        )
        if not rows_block:
            continue
        caption_cell = status_sheet.cell(
            row=status_row, column=1,
            value=status_section_caption(document, code),
        )
        caption_cell.font = _LABEL_FONT
        status_row += 1
        status_row = _write_block(
            status_sheet, status_row, headers_block, rows_block,
        )
    for column in range(1, 6):
        status_sheet.column_dimensions[get_column_letter(column)].width = (
            28 if column == 1 else 18
        )

    if _show_previous(document):
        previous_sheet = _worksheet_title(workbook, "Previous status")
        previous_sheet["A1"] = _heading(
            headings, "previous_status", "Previous status",
        )
        previous_sheet["A1"].font = _TITLE_FONT
        previous_row = 3
        owner_table, land_table = jeem_previous_tables(document)
        owner_table = naqsha_pdf_service.filter_columns(
            owner_table[0], owner_table[1], None,
            JEEM_PREVIOUS_OWNER_COLUMN_KEYS,
            _all_hidden_columns(document, "previous_owner"),
        )[:2]
        land_table = naqsha_pdf_service.filter_columns(
            land_table[0], land_table[1], None,
            JEEM_PREVIOUS_LAND_COLUMN_KEYS,
            _all_hidden_columns(document, "previous_land"),
        )[:2]
        for headers_block, rows_block in (owner_table, land_table):
            if rows_block:
                previous_row = _write_block(
                    previous_sheet, previous_row,
                    headers_block, rows_block,
                )
                previous_row += 1
        for column in range(1, 4):
            previous_sheet.column_dimensions[get_column_letter(column)].width = (
                28 if column == 1 else 18
            )

    if issues:
        issue_sheet = _worksheet_title(workbook, "Issues")
        _write_block(
            issue_sheet, 1, ["No.", "Severity", "Wanda", "Message"],
            [
                [
                    str(index),
                    _text(issue.get("severity")).title(),
                    _text(issue.get("wanda_no")),
                    _text(issue.get("message")),
                ]
                for index, issue in enumerate(issues, start=1)
            ],
        )
        issue_sheet.column_dimensions["A"].width = 6
        issue_sheet.column_dimensions["B"].width = 12
        issue_sheet.column_dimensions["C"].width = 12
        issue_sheet.column_dimensions["D"].width = 90

    notes = _worksheet_title(workbook, "Notes")
    _write_meta(notes, [
        ("Generated", generated),
        ("Title", _text(document.get("title")) or "Naqsha Jeem"),
        ("Disclaimer", JEEM_EXPORT_DISCLAIMER),
        ("Heading language", _text(
            (document.get("settings") or {}).get("heading_language")
        ) or "urdu"),
        ("Multi-wanda owners", (
            "Allowed by the saved setting."
            if (document.get("settings") or {}).get("allow_multi_wanda_owners")
            else "Not allowed by the saved setting."
        )),
        ("Ownership limit", (
            "Owners are limited to their original Alif ownership."
            if (document.get("settings") or {}).get("enforce_ownership_limit")
            else "Owners may exceed their original Alif ownership; "
                 "this is flagged with a red warning."
        )),
        ("Areas", (
            "Owner and land-part areas are printed in the saved export unit "
            "(standard Kanal-Marla-Feet unless the Jeem export setting "
            "selects another unit). Wanda and grand totals use the same unit."
        )),
        ("Checkage", (
            "A valid Wanda has equal ownership and land totals. Every split "
            "part must add back to the original parcel, and all Wandas must "
            "equal the khewat total. A mismatch is a checkage warning, not a "
            "legal conclusion."
        )),
        ("Snapshot", (
            "This workbook came from a frozen Jeem snapshot. Refresh the "
            "snapshot in the Naqsha Jeem screen after changing the plan."
        )),
    ], columns=2)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Filenames and printing
# ---------------------------------------------------------------------------

def _filename_token(document: dict[str, Any], key: str, fallback: str) -> str:
    location = document.get("location") or {}
    return pdf_file_token(location.get(key), fallback)


def jeem_pdf_filename(
    document: dict[str, Any], *, now: datetime | None = None,
) -> str:
    """Build a location-based Jeem PDF name without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    mauza = _filename_token(document, "mauza", "mauza")
    khewat = _filename_token(document, "khewat_no", "khewat")
    return f"jeem_{mauza}_{khewat}_{stamp}.pdf"


def jeem_excel_filename(
    document: dict[str, Any], *, now: datetime | None = None,
) -> str:
    """Build a location-based Jeem Excel name without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    mauza = _filename_token(document, "mauza", "mauza")
    khewat = _filename_token(document, "khewat_no", "khewat")
    return f"jeem_{mauza}_{khewat}_{stamp}.xlsx"


def print_jeem_pdf(payload: bytes, job_name: str = "naqsha_jeem") -> str:
    """Send a Jeem PDF to the Windows default printer."""
    return print_naqsha_pdf(payload, job_name=job_name)
