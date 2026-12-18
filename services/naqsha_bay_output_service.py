"""Naqsha Bay PDF and Excel output (NAQ-9B).

Bay is a Patwari-created working form, not an official government form. The
builders in this module render the JSON-safe document produced by
:func:`services.naqsha_bay_service.build_bay_document`. They never read or
rewrite saved land/owner rows and add no rates, legal rules, or official field
definitions.

The document is frozen into ``naqsha_bay_snapshots`` before it is exported, so
later possession edits do not silently change a saved PDF or workbook.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO
import re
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

BAY_EXPORT_DISCLAIMER = (
    "Application-generated Bay working form built only from saved Naqsha "
    "data and manually entered possession. It is not an official government "
    "form and adds no official rates, legal rules, or field definitions."
)
BAY_STATUS_LABELS = {
    "kami": "Kami",
    "beshi": "Beshi",
    "barabar": "Barabar",
    "missing": "Missing",
}

# v0.2.72: PDF-only column keys, in printed order. Custom columns are keyed as
# ``custom:<column_key>`` so they never collide with built-in keys. Screen and
# Excel output never use these lists to drop columns.
BAY_MAIN_BASE_COLUMN_KEYS = (
    "owner_name", "relation", "parent_name", "caste", "share",
    "ownership_area", "possession_area", "kami", "beshi",
)
BAY_DIFFERENCE_COLUMN_KEY = "difference"
BAY_STATUS_COLUMN_KEY = "status"
BAY_PREVIOUS_OWNER_COLUMN_KEYS = ("owner_name", "share", "ownership_area")
BAY_PREVIOUS_LAND_COLUMN_KEYS = (
    "square_no", "killa_no", "land_type", "land_area",
)
# v0.2.78: column keys for the read-only current-owner status block (section A)
# so its Excel copy can honour the all-output hidden selection.
BAY_CURRENT_OWNER_COLUMN_KEYS = (
    "owner_name", "share", "ownership_area", "possession_area",
)

# Dialog metadata for the PDF-only column picker. The page may append custom
# columns to the ``main`` group.
BAY_PDF_COLUMN_GROUPS = (
    ("main", "Current owners (section A)", (
        ("owner_name", "Owner name"),
        ("relation", "Relation"),
        ("parent_name", "Father / husband"),
        ("caste", "Caste"),
        ("share", "Ownership share"),
        ("ownership_area", "Ownership area"),
        ("possession_area", "Possession area"),
        ("kami", "Kami (less)"),
        ("beshi", "Beshi (excess)"),
        ("difference", "Difference"),
        ("status", "Status"),
    )),
    ("previous_owner", "Previous owners (section C)", (
        ("owner_name", "Owner name"),
        ("share", "Ownership share"),
        ("ownership_area", "Ownership area"),
    )),
    ("previous_land", "Land rows (sections B and D)", (
        ("square_no", "Square no."),
        ("killa_no", "Killa no."),
        ("land_type", "Land type"),
        ("land_area", "Land area"),
    )),
)

_TITLE_FONT = Font(bold=True, size=14, color="1F4E78")
_LABEL_FONT = Font(bold=True, color="334155")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill(fill_type="solid", fgColor="1F4E78")
_TOTAL_FILL = PatternFill(fill_type="solid", fgColor="E2E8F0")
_WRAP = Alignment(vertical="top", wrap_text=True)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _status_text(value: Any) -> str:
    key = _text(value).strip().casefold()
    return BAY_STATUS_LABELS.get(key, _text(value))


def _custom_column_label(
    column: dict[str, Any], settings: dict[str, Any],
) -> str:
    """Pick the custom-column label for the saved heading language."""
    label_en = _text(column.get("label_en")).strip()
    label_ur = _text(column.get("label_ur")).strip()
    language = _text(settings.get("heading_language")).strip().casefold()
    if language == "english":
        return label_en or label_ur or _text(column.get("column_key"))
    if language == "both":
        if label_ur and label_en and label_ur != label_en:
            return f"{label_ur} / {label_en}"
        return label_ur or label_en or _text(column.get("column_key"))
    return label_ur or label_en or _text(column.get("column_key"))


def _heading(headings: dict[str, Any], key: str, fallback: str) -> str:
    return _text(headings.get(key)).strip() or fallback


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
    """Resolve saved PDF direction (v0.2.84 default: LTR)."""
    settings = document.get("settings") or {}
    direction = _text(settings.get("pdf_direction")).strip().lower()
    if direction == "rtl":
        return True
    if direction == "ltr":
        return False
    # Legacy saved values may be missing/unknown; default is LTR from now on.
    return False


def _all_hidden_columns(document: dict[str, Any], group: str) -> list[str]:
    """Return the saved all-output hidden keys for one table group.

    These apply to the screen summary tables, Excel, and PDF. Editable entry
    rows ignore them so an input column is never removed.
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


def bay_main_column_keys(document: dict[str, Any]) -> list[str]:
    """Return the printed section-A column keys for PDF filtering."""
    settings = document.get("settings") or {}
    keys = list(BAY_MAIN_BASE_COLUMN_KEYS)
    if settings.get("show_negative_sign"):
        keys.append(BAY_DIFFERENCE_COLUMN_KEY)
    keys.append(BAY_STATUS_COLUMN_KEY)
    for column in document.get("custom_columns") or []:
        keys.append(f"custom:{_text(column.get('column_key'))}")
    return keys


def bay_previous_tables(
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
        _heading(headings, "share", "Ownership share"),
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


def bay_status_blocks(
    document: dict[str, Any],
) -> dict[str, tuple[list[str], list[list[str]]]]:
    """Return the read-only A/B/C/D summary tables for Bay exports."""
    headings = document.get("headings") or {}
    previous_owner, previous_land = bay_previous_tables(document)
    current_headers = [
        _heading(headings, "owner_name", "Owner name"),
        _heading(headings, "share", "Ownership share"),
        _heading(headings, "ownership_area", "Ownership area"),
        _heading(headings, "possession_area", "Possession area"),
    ]
    current_rows = [
        [
            _text(row.get("owner_name")),
            _text(row.get("share_text")),
            _area(document, row.get("ownership_marla")),
            _area(document, row.get("possession_marla")),
        ]
        for row in document.get("rows") or []
    ]
    return {
        "A": (current_headers, current_rows),
        "B": previous_land,
        "C": previous_owner,
        "D": previous_land,
    }


def bay_visible_status_sections(document: dict[str, Any]) -> list[str]:
    """Return enabled status sections in the saved arrangement order."""
    settings = document.get("settings") or {}
    visible = naqsha_service.visible_status_sections(settings)
    return visible or ["A"]


def bay_table(
    document: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str]]:
    """Return the shared Bay header, body, and total rows for PDF/Excel."""
    settings = document.get("settings") or {}
    headings = document.get("headings") or {}
    custom_columns = list(document.get("custom_columns") or [])
    include_difference = bool(settings.get("show_negative_sign"))

    headers = [
        _heading(headings, "owner_name", "Owner name"),
        _heading(headings, "relation", "Relation"),
        _heading(headings, "parent_name", "Father / husband"),
        _heading(headings, "caste", "Caste"),
        _heading(headings, "share", "Ownership share"),
        _heading(headings, "ownership_area", "Ownership area"),
        _heading(headings, "possession_area", "Possession area"),
        _heading(headings, "kami", "Kami (less)"),
        _heading(headings, "beshi", "Beshi (excess)"),
    ]
    if include_difference:
        headers.append(_heading(headings, "difference", "Difference"))
    headers.append(_heading(headings, "status", "Status"))
    headers.extend(
        _custom_column_label(column, settings) for column in custom_columns
    )

    rows: list[list[str]] = []
    for row in document.get("rows") or []:
        values = [
            _text(row.get("owner_name")),
            _text(row.get("relation")),
            _text(row.get("parent_name")),
            _text(row.get("caste")),
            _text(row.get("share_text")),
            _area(document, row.get("ownership_marla")),
            _area(document, row.get("possession_marla")),
            _area(document, row.get("kami_marla")),
            _area(document, row.get("beshi_marla")),
        ]
        if include_difference:
            values.append(_area(document, row.get("difference_marla")))
        values.append(_status_text(row.get("status")))
        custom_values = row.get("custom_values") or {}
        values.extend(
            _text(custom_values.get(column.get("column_key")))
            for column in custom_columns
        )
        rows.append(values)

    totals = document.get("totals") or {}
    total_row = [
        "TOTAL",
        "",
        "",
        "",
        "",
        _area(document, totals.get("ownership_total_marla")),
        _area(document, totals.get("possession_total_marla")),
        _area(document, totals.get("kami_total_marla")),
        _area(document, totals.get("beshi_total_marla")),
    ]
    if include_difference:
        total_row.append(_area(
            document, totals.get("checkage_difference_marla"),
        ))
    checkage = _text(totals.get("checkage_status")) or "no data"
    total_row.append(checkage)
    total_row.extend("" for _column in custom_columns)
    return headers, rows, total_row


def bay_pdf_main_table_data(
    document: dict[str, Any],
) -> tuple[list[str], list[list[str]], list[str] | None]:
    """Return the section-A PDF table after hidden columns are removed."""
    headers, rows, total_row = bay_table(document)
    if not rows:
        return [], [], None
    headers, rows, total_row = naqsha_pdf_service.filter_columns(
        headers, rows, total_row,
        bay_main_column_keys(document),
        _hidden_columns(document, "main"),
    )
    return headers, rows, total_row


def bay_pdf_status_block_data(
    document: dict[str, Any], code: str,
) -> tuple[list[str], list[list[str]]]:
    """Return a B/C/D status block after hidden columns are removed."""
    blocks = bay_status_blocks(document)
    headers, rows = blocks.get(code, ([], []))
    if not rows:
        return [], []
    if code == "C":
        group = "previous_owner"
        keys = BAY_PREVIOUS_OWNER_COLUMN_KEYS
    else:
        group = "previous_land"
        keys = BAY_PREVIOUS_LAND_COLUMN_KEYS
    headers, rows, _ = naqsha_pdf_service.filter_columns(
        headers, rows, None, keys,
        _hidden_columns(document, group),
    )
    return headers, rows


def _summary_text(document: dict[str, Any]) -> str:
    totals = document.get("totals") or {}
    return (
        f"Ownership: "
        f"{_area(document, totals.get('ownership_total_marla')) or '—'} · "
        f"Possession: "
        f"{_area(document, totals.get('possession_total_marla')) or '—'} · "
        f"Kami: "
        f"{_area(document, totals.get('kami_total_marla')) or '—'} · "
        f"Beshi: "
        f"{_area(document, totals.get('beshi_total_marla')) or '—'} · "
        f"Checkage: {_text(totals.get('checkage_status')) or 'no data'}"
    )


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
    rtl: bool = False,
    layout: dict[str, Any] | None = None,
) -> LongTable:
    column_count = max(1, len(headers))
    column_width = width / column_count
    head = list(headers)
    body_rows = [list(row) for row in rows]
    total = list(total_row) if total_row is not None else None
    head_style = header_style
    body_style = cell_style
    if rtl:
        head = list(reversed(head))
        body_rows = [list(reversed(row)) for row in body_rows]
        if total is not None:
            total = list(reversed(total))
        head_style = ParagraphStyle(
            f"{header_style.name}Rtl", parent=header_style, alignment=TA_RIGHT,
        )
        body_style = ParagraphStyle(
            f"{cell_style.name}Rtl", parent=cell_style, alignment=TA_RIGHT,
        )
    data = [[_pdf_cell(header, head_style) for header in head]]
    data.extend([_pdf_cell(value, body_style) for value in row] for row in body_rows)
    if total is not None:
        data.append([_pdf_cell(value, body_style) for value in total])
    layout = layout or {}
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
    if total is not None:
        style.append((
            "BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0"),
        ))
    table.setStyle(TableStyle(style))
    return table


def _bay_pdf_main_table(
    document: dict[str, Any],
    *,
    width: float,
    font_name: str,
    header_style: ParagraphStyle,
    cell_style: ParagraphStyle,
    rtl: bool = False,
) -> LongTable | None:
    """Build the full editable-table equivalent used as section A."""
    headers, rows, total_row = bay_pdf_main_table_data(document)
    if not headers or not rows:
        return None
    head = list(headers)
    body_rows = [list(row) for row in rows]
    total = list(total_row)
    head_style = header_style
    body_style = cell_style
    if rtl:
        head = list(reversed(head))
        body_rows = [list(reversed(row)) for row in body_rows]
        total = list(reversed(total))
        head_style = ParagraphStyle(
            f"{header_style.name}RtlMain", parent=header_style, alignment=TA_RIGHT,
        )
        body_style = ParagraphStyle(
            f"{cell_style.name}RtlMain", parent=cell_style, alignment=TA_RIGHT,
        )
    column_count = max(1, len(head))
    column_width = width / column_count
    data = [[_pdf_cell(header, head_style) for header in head]]
    data.extend([_pdf_cell(value, body_style) for value in row] for row in body_rows)
    data.append([_pdf_cell(value, body_style) for value in total])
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
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
    ]
    if len(data) > 2:
        style.append((
            "ROWBACKGROUNDS", (0, 1), (-1, -2),
            [colors.white, colors.HexColor("#F8FAFC")],
        ))
    table.setStyle(TableStyle(style))
    return table


def bay_pdf_page_size(document: dict[str, Any]) -> tuple[float, float]:
    """Return the PDF media box saved with this Bay document."""
    return naqsha_pdf_service.resolve_pdf_page_size(
        (document or {}).get("settings"),
    )


def build_bay_pdf(document: dict[str, Any]) -> bytes:
    """Render one frozen Bay document as a print-ready PDF."""
    require_feature("exports", "naqsha")
    layout = _pdf_layout(document)
    output = BytesIO()
    page_size = bay_pdf_page_size(document)
    pdf = SimpleDocTemplate(
        output,
        pagesize=page_size,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title=_text(document.get("title")) or "Naqsha Bay",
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
    section_size = naqsha_font_service.section_heading_size(heading_size, "bay")
    font_name = body_font
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "BayTitle",
        parent=styles["Title"],
        fontName=heading_font,
        fontSize=heading_size,
        leading=round(heading_size * 1.2, 2),
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1F4E78"),
        spaceAfter=3 * mm,
    )
    body = ParagraphStyle(
        "BayBody",
        parent=styles["BodyText"],
        fontName=body_font,
        fontSize=body_size,
        leading=round(body_size * 1.375, 2),
        wordWrap="LTR",
        textColor=colors.HexColor("#334155"),
    )
    cell_style = ParagraphStyle(
        "BayCell",
        parent=body,
        fontSize=cell_size,
        leading=round(cell_size * 1.25, 2),
    )
    header_style = ParagraphStyle(
        "BayHeader",
        parent=cell_style,
        fontName=table_heading_font,
        textColor=colors.white,
        fontSize=table_heading_size,
        leading=round(table_heading_size * 1.25, 2),
    )
    wanda_style = ParagraphStyle(
        "BaySection",
        parent=body,
        fontName=heading_font,
        fontSize=section_size,
        leading=round(section_size * 1.33, 2),
        textColor=colors.HexColor("#1F4E78"),
        spaceBefore=2 * mm,
        spaceAfter=1 * mm,
    )

    rtl = _pdf_rtl(document)
    if rtl:
        body = ParagraphStyle(
            "BayBodyRtl", parent=body, alignment=TA_RIGHT, wordWrap="RTL",
        )
        cell_style = ParagraphStyle(
            "BayCellRtl", parent=cell_style, alignment=TA_RIGHT, wordWrap="RTL",
        )
        header_style = ParagraphStyle(
            "BayHeaderRtl", parent=header_style, alignment=TA_RIGHT, wordWrap="RTL",
        )
        wanda_style = ParagraphStyle(
            "BaySectionRtl", parent=wanda_style, alignment=TA_RIGHT, wordWrap="RTL",
        )

    story: list[Any] = []
    if _pdf_show_title(document):
        story.append(Paragraph(
            escape(shape_pdf_text(_text(document.get("title")) or "Naqsha Bay")),
            title_style,
        ))
    generated_text = (
        _display_datetime(document.get("generated_at"))
        if document.get("generated_at")
        else ""
    )
    source_note = _text(document.get("source_note")).strip()
    if not source_note:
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
        disclaimer=BAY_EXPORT_DISCLAIMER,
    )
    for line in header_lines:
        story.append(Paragraph(escape(shape_pdf_text(line)), body))
    story.append(Spacer(1, 3 * mm))

    table_width = page_size[0] - 20 * mm
    export_mode = _text((document.get("settings") or {}).get("pdf_export_mode")).strip().lower() or "legacy"
    if export_mode == "new":
        # Stage C: side-by-side (left=previous/old owners+complete khewat land,
        # right=current Bay possession/status + totals/checkage).
        # Multiple outer rows so ReportLab can split across pages.
        col_gap = 4 * mm
        col_width = (table_width - col_gap) / 2
        left_chunks: list[list[Any]] = []
        right_chunks: list[list[Any]] = []
        for code in bay_visible_status_sections(document):
            caption = status_section_caption(document, code)
            headers_block, rows_block = bay_pdf_status_block_data(document, code)
            is_previous = code in {"C", "D"}
            target = left_chunks if is_previous else right_chunks
            chunk: list[Any] = [Paragraph(escape(shape_pdf_text(caption)), wanda_style)]
            if code == "A":
                table = _bay_pdf_main_table(
                    document, width=col_width, font_name=font_name,
                    header_style=header_style, cell_style=cell_style, rtl=rtl,
                )
                if table is not None:
                    chunk.append(table)
                else:
                    chunk.append(Paragraph("No Bay owner rows are available.", body))
                target.append(chunk)
                continue
            if not headers_block or not rows_block:
                chunk.append(Paragraph("No rows available.", body))
                target.append(chunk)
                continue
            chunk.append(_pdf_block(
                headers_block, rows_block, None,
                width=col_width, font_name=font_name,
                header_style=header_style, cell_style=cell_style, rtl=rtl,
                layout=layout,
            ))
            target.append(chunk)

        # Totals/checkage on both sides (per user request)
        totals = document.get("totals") or {}
        summary = _summary_text(document)
        issues = list(document.get("issues") or [])
        errors = [i for i in issues if _text(i.get("severity")) == "error"]
        warnings = [i for i in issues if _text(i.get("severity")) == "warning"]
        checkage_text = "All checks passed" if document.get("checkage_ok") else f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
        footer_chunk = [
            Paragraph(escape(shape_pdf_text("Totals / Checkage")), wanda_style),
            Paragraph(escape(shape_pdf_text(summary)), body),
            Paragraph(escape(shape_pdf_text(
                f"Khewat total: {_text(totals.get('khewat_total_marla') or totals.get('khewat_land_total_marla') or '')} | "
                f"Ownership total: {_text(totals.get('ownership_total_marla') or '')} | "
                f"Possession total: {_text(totals.get('possession_total_marla') or '')}"
            )), body),
            Paragraph(escape(shape_pdf_text(f"Checkage: {checkage_text}")), body),
        ]
        right_chunks.append(list(footer_chunk))
        left_chunks.append(list(footer_chunk))

        if not left_chunks:
            left_chunks.append([
                Paragraph(escape(shape_pdf_text(_heading((document.get('headings') or {}), 'previous_status', 'Previous status'))), wanda_style),
                Paragraph("No previous status rows available.", body),
            ])
        if not right_chunks:
            right_chunks.append([Paragraph("No current status rows available.", body)])

        row_count = max(len(left_chunks), len(right_chunks), 1)
        while len(left_chunks) < row_count:
            left_chunks.append([Paragraph("", body)])
        while len(right_chunks) < row_count:
            right_chunks.append([Paragraph("", body)])
        data_rows = []
        for i in range(row_count):
            lflow, rflow = left_chunks[i], right_chunks[i]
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
    else:
        for code in bay_visible_status_sections(document):
            caption = status_section_caption(document, code)
            if code == "A":
                story.append(Paragraph(
                    escape(shape_pdf_text(caption)), wanda_style,
                ))
                table = _bay_pdf_main_table(
                    document, width=table_width, font_name=font_name,
                    header_style=header_style, cell_style=cell_style, rtl=rtl,
                )
                if table is not None:
                    story.append(table)
                else:
                    story.append(Paragraph(
                        "No Bay owner rows are available.", body,
                    ))
                continue
            headers_block, rows_block = bay_pdf_status_block_data(document, code)
            if not headers_block or not rows_block:
                continue
            story.append(Paragraph(
                escape(shape_pdf_text(caption)), wanda_style,
            ))
            story.append(_pdf_block(
                headers_block, rows_block, None,
                width=table_width, font_name=font_name,
                header_style=header_style, cell_style=cell_style, rtl=rtl,
                layout=layout,
            ))
            story.append(Spacer(1, 1.5 * mm))

    for line in (layout.get("extra_footer_lines") or []):
        story.append(Paragraph(escape(shape_pdf_text(line)), body))
    warnings = list(fonts.get("warnings") or []) + list(
        document.get("warnings") or []
    )
    if warnings:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("Warnings", body))
        for warning in warnings:
            story.append(Paragraph(
                "• " + escape(shape_pdf_text(warning)), body,
            ))

    def footer(canvas, _pdf):
        canvas.saveState()
        canvas.setFont(footer_font, footer_size)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(
            10 * mm, 6 * mm,
            "Land Office Manager · Naqsha Bay",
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


def _write_table(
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
        sheet.column_dimensions[get_column_letter(column)].width = max(
            11, min(34, len(_text(header)) + 3),
        )
    for offset, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(
                row=start_row + offset, column=column, value=value,
            )
            cell.alignment = _WRAP
    last_row = start_row + len(rows)
    if total_row is not None:
        last_row += 1
        for column, value in enumerate(total_row, start=1):
            cell = sheet.cell(row=last_row, column=column, value=value)
            cell.font = _LABEL_FONT
            cell.fill = _TOTAL_FILL
            cell.alignment = _WRAP
    sheet.freeze_panes = f"A{start_row + 1}"
    if headers:
        sheet.auto_filter.ref = (
            f"A{start_row}:{get_column_letter(len(headers))}{last_row}"
        )
    sheet.row_dimensions[start_row].height = 30
    return last_row + 2


def build_bay_excel(document: dict[str, Any]) -> bytes:
    """Build a formatted Bay workbook from one frozen Bay document."""
    require_feature("exports", "naqsha")
    generated = _display_datetime(document.get("generated_at"))
    headers, rows, total_row = bay_table(document)
    headers, rows, total_row = naqsha_pdf_service.filter_columns(
        headers, rows, total_row,
        bay_main_column_keys(document),
        _all_hidden_columns(document, "main"),
    )
    column_count = max(1, len(headers))

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Bay"
    sheet.sheet_view.showGridLines = False
    settings = document.get("settings") or {}
    export_mode = _text(settings.get("pdf_export_mode")).strip().lower() or "legacy"
    rtl_mode = _pdf_rtl(document)

    def _write_block_at(ws, row, col_start, headers_b, rows_b, total_b=None):
        for i, h in enumerate(headers_b):
            cell = ws.cell(row=row, column=col_start+i, value=h)
            cell.font = _HEADER_FONT; cell.fill = _HEADER_FILL; cell.alignment = _CENTER
        r = row
        for off, row_vals in enumerate(rows_b, start=1):
            for i, v in enumerate(row_vals):
                cell = ws.cell(row=row+off, column=col_start+i, value=v)
                cell.alignment = _WRAP
            r = row + off
        if total_b is not None:
            r += 1
            for i, v in enumerate(total_b):
                cell = ws.cell(row=r, column=col_start+i, value=v)
                cell.font = _LABEL_FONT; cell.fill = _TOTAL_FILL; cell.alignment = _WRAP
        return r + 2
    def _section_at(ws, row, col_start, span, text):
        cell = ws.cell(row=row, column=col_start, value=text)
        cell.font = _LABEL_FONT
        if span > 1:
            ws.merge_cells(start_row=row, start_column=col_start, end_row=row, end_column=col_start+span-1)
        return row + 1

    if export_mode == "new":
        sheet["A1"] = _text(document.get("title")) or "Naqsha Bay"
        sheet["A1"].font = _TITLE_FONT
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=10)
        sheet["A2"] = "Application-generated Bay working form built from saved Naqsha data and manually entered possession."
        sheet["A2"].font = Font(italic=True, color="64748B")
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=10)
        next_row = _write_meta(sheet, [
            ("Generated", generated),
            ("Location", _location_text(document)),
            ("Summary", _summary_text(document)),
            ("Source", _text(document.get("source_note") or (document.get("location") or {}).get("source_note"))),
            ("Disclaimer", BAY_EXPORT_DISCLAIMER),
        ], columns=5, start_row=4)

        left_col = 8 if rtl_mode else 1
        right_col = 1 if rtl_mode else 8
        gap = 7
        sheet.column_dimensions[get_column_letter(gap)].width = 2
        lrow = next_row
        rrow = next_row
        # Left: previous (C/D). Right: current (A/B).
        for code in bay_visible_status_sections(document):
            caption = status_section_caption(document, code)
            is_previous = code in {"C", "D"}
            col = left_col if is_previous else right_col
            row = lrow if is_previous else rrow
            row = _section_at(sheet, row, col, 5, caption)
            if code == "A":
                h, rr, tr = bay_pdf_main_table_data(document)
                h, rr, tr = naqsha_pdf_service.filter_columns(h, rr, tr, bay_main_column_keys(document), _all_hidden_columns(document, "main"))
                if h and rr:
                    row = _write_block_at(sheet, row, col, h, rr, tr)
                else:
                    sheet.cell(row=row, column=col, value="No Bay owner rows are available.").alignment = _WRAP
                    row += 2
            else:
                headers_block, rows_block = bay_pdf_status_block_data(document, code)
                if headers_block and rows_block:
                    row = _write_block_at(sheet, row, col, headers_block, rows_block, None)
                else:
                    sheet.cell(row=row, column=col, value="No rows available.").alignment = _WRAP
                    row += 2
            if is_previous:
                lrow = row
            else:
                rrow = row
        # Totals/checkage on both sides (per user request)
        totals = document.get("totals") or {}
        issues = list(document.get("issues") or [])
        errors = [i for i in issues if _text(i.get("severity")) == "error"]
        warnings = [i for i in issues if _text(i.get("severity")) == "warning"]
        checkage_text = "All checks passed" if document.get("checkage_ok") else f"{len(errors)} blocking error(s), {len(warnings)} warning(s)"
        footer_rows = [
            ("Summary", _summary_text(document)),
            ("Khewat total", _text(totals.get("khewat_total_marla") or totals.get("khewat_land_total_marla") or "")),
            ("Ownership total", _text(totals.get("ownership_total_marla") or "")),
            ("Possession total", _text(totals.get("possession_total_marla") or "")),
            ("Checkage", checkage_text),
        ]
        for col, row in ((right_col, rrow), (left_col, lrow)):
            rr = _section_at(sheet, row, col, 5, "Totals / Checkage")
            for label, value in footer_rows:
                sheet.cell(row=rr, column=col, value=label).font = _LABEL_FONT
                sheet.cell(row=rr, column=col+1, value=value).alignment = _WRAP
                try:
                    sheet.merge_cells(start_row=rr, start_column=col+1, end_row=rr, end_column=col+4)
                except Exception:
                    pass
                rr += 1
            if col == right_col:
                rrow = rr
            else:
                lrow = rr
        next_row = max(lrow, rrow) + 1
    else:
        sheet["A1"] = _text(document.get("title")) or "Naqsha Bay"
        sheet["A1"].font = _TITLE_FONT
        if column_count > 1:
            sheet.merge_cells(
                start_row=1, start_column=1, end_row=1, end_column=column_count,
            )
        sheet["A2"] = (
            "Application-generated Bay working form built from saved Naqsha "
            "data and manually entered possession."
        )
        sheet["A2"].font = Font(italic=True, color="64748B")
        if column_count > 1:
            sheet.merge_cells(
                start_row=2, start_column=1, end_row=2, end_column=column_count,
            )

        next_row = _write_meta(sheet, [
            ("Generated", generated),
            ("Location", _location_text(document)),
            ("Summary", _summary_text(document)),
            ("Source", _text(
                document.get("source_note")
                or (document.get("location") or {}).get("source_note")
            )),
            ("Disclaimer", BAY_EXPORT_DISCLAIMER),
        ], columns=column_count, start_row=4)
        _write_table(sheet, next_row, headers, rows, total_row)

    status_sheet = _worksheet_title(workbook, "Status sections")
    status_sheet["A1"] = "Status sections"
    status_sheet["A1"].font = _TITLE_FONT
    status_row = 3
    blocks = bay_status_blocks(document)
    for code in bay_visible_status_sections(document):
        headers_block, rows_block = blocks.get(code, ([], []))
        if not rows_block:
            continue
        if code == "A":
            keys = BAY_CURRENT_OWNER_COLUMN_KEYS
            group = "main"
        elif code == "C":
            keys = BAY_PREVIOUS_OWNER_COLUMN_KEYS
            group = "previous_owner"
        else:
            keys = BAY_PREVIOUS_LAND_COLUMN_KEYS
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
        status_row = _write_table(
            status_sheet, status_row, headers_block, rows_block,
        )
        status_row += 1

    headings = document.get("headings") or {}
    if _show_previous(document):
        previous_sheet = _worksheet_title(workbook, "Previous status")
        previous_sheet["A1"] = _heading(
            headings, "previous_status", "Previous status",
        )
        previous_sheet["A1"].font = _TITLE_FONT
        previous_row = 3
        owner_table, land_table = bay_previous_tables(document)
        owner_table = naqsha_pdf_service.filter_columns(
            owner_table[0], owner_table[1], None,
            BAY_PREVIOUS_OWNER_COLUMN_KEYS,
            _all_hidden_columns(document, "previous_owner"),
        )[:2]
        land_table = naqsha_pdf_service.filter_columns(
            land_table[0], land_table[1], None,
            BAY_PREVIOUS_LAND_COLUMN_KEYS,
            _all_hidden_columns(document, "previous_land"),
        )[:2]
        for headers_block, rows_block in (owner_table, land_table):
            if rows_block:
                previous_row = _write_table(
                    previous_sheet, previous_row, headers_block, rows_block,
                )
                previous_row += 1

    warnings = list(document.get("warnings") or [])
    if warnings:
        warning_sheet = _worksheet_title(workbook, "Warnings")
        _write_table(
            warning_sheet, 1, ["No.", "Warning"],
            [[str(index), _text(warning)] for index, warning in
             enumerate(warnings, start=1)],
        )

    notes = _worksheet_title(workbook, "Notes")
    _write_meta(notes, [
        ("Generated", generated),
        ("Title", _text(document.get("title")) or "Naqsha Bay"),
        ("Disclaimer", BAY_EXPORT_DISCLAIMER),
        ("Area format", (
            "Ownership, possession, Kami, Beshi, and difference are printed "
            "in the saved export unit (standard Kanal-Marla-Feet unless the "
            "Bay export setting selects another unit)."
        )),
        ("Kami / Beshi", (
            "Kami and Beshi are always positive magnitudes. The signed "
            "difference column appears only when the Bay setting enables it."
        )),
        ("Checkage", (
            "Checkage compares the effective ownership and possession totals "
            "after any custom columns marked for checkage. A mismatch is a "
            "warning, not a legal conclusion."
        )),
        ("Snapshot", (
            "This workbook came from a frozen Bay snapshot. Refresh the "
            "snapshot in the Naqsha Bay screen after changing possession."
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


def bay_pdf_filename(
    document: dict[str, Any], *, now: datetime | None = None,
) -> str:
    """Build a location-based Bay PDF name without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    mauza = _filename_token(document, "mauza", "mauza")
    khewat = _filename_token(document, "khewat_no", "khewat")
    return f"bay_{mauza}_{khewat}_{stamp}.pdf"


def bay_excel_filename(
    document: dict[str, Any], *, now: datetime | None = None,
) -> str:
    """Build a location-based Bay Excel name without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    mauza = _filename_token(document, "mauza", "mauza")
    khewat = _filename_token(document, "khewat_no", "khewat")
    return f"bay_{mauza}_{khewat}_{stamp}.xlsx"


def print_bay_pdf(payload: bytes, job_name: str = "naqsha_bay") -> str:
    """Send a Bay PDF to the Windows default printer."""
    return print_naqsha_pdf(payload, job_name=job_name)
