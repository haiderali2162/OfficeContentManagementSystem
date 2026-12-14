"""Selectable Naqsha layouts and PDF/print output (NAQ-2).

The layouts are display formats only. They read the already imported preview
groups or saved khewat dictionaries and never rewrite source cells, row order,
khewat grouping, area text, or custom-field values. The print layout is an
application layout, not a claim of an official government Alif form.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from io import BytesIO
import os
import re
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle,
)

from core.build_profile import require_feature
from services.naqsha_service import (
    NaqshaError,
    expand_header_placeholders,
    expand_naqsha_header_rows,
    format_area_in_unit,
)
from services.valuation_report_service import ValuationReportError, print_pdf

NAQSHA_LAYOUTS: dict[str, str] = {
    "detailed": "Detailed tables",
    "sheet": "Naqsha sheet (print-friendly)",
}
DEFAULT_NAQSHA_LAYOUT = "detailed"
NAQSHA_DIRECTIONS = ("ltr", "rtl")
DEFAULT_NAQSHA_DIRECTION = "ltr"

LAYOUT_DISCLAIMER = (
    "Values are shown as imported. This is an application layout, not an "
    "official government Alif form."
)


def normalize_naqsha_layout(value: Any) -> str:
    """Return a supported layout id, falling back to the detailed tables."""
    key = str(value or "").strip().lower()
    return key if key in NAQSHA_LAYOUTS else DEFAULT_NAQSHA_LAYOUT


def normalize_naqsha_direction(value: Any) -> str:
    """Return ``ltr`` or ``rtl``; anything unknown stays left-to-right."""
    key = str(value or "").strip().lower()
    return key if key in NAQSHA_DIRECTIONS else DEFAULT_NAQSHA_DIRECTION


def layout_options() -> list[tuple[str, str]]:
    """Layout ids and labels in selector order."""
    return list(NAQSHA_LAYOUTS.items())


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _custom_headers(
    rows: list[dict[str, Any]],
    definitions: list[dict[str, Any]] | None,
) -> list[tuple[str, str]]:
    """Custom-field keys in first-seen order, with saved/current labels."""
    keys: list[str] = []
    for row in rows:
        for key in (row.get("custom_values") or {}):
            key_text = str(key)
            if key_text and key_text not in keys:
                keys.append(key_text)
    labels = {
        str(item.get("key")): str(item.get("label") or item.get("key"))
        for item in (definitions or [])
        if item.get("key")
    }
    return [(key, labels.get(key, key)) for key in keys]


def _custom_row(
    row: dict[str, Any], headers: list[tuple[str, str]],
) -> list[str]:
    values = row.get("custom_values") or {}
    return [_text(values.get(key, "")) for key, _label in headers]


def _area_total(
    total_marla: Decimal | None,
    unit: str,
    show_unit: bool,
    rounding: dict[str, Any] | None,
) -> str:
    return format_area_in_unit(
        total_marla, unit, with_unit=show_unit, rounding=rounding,
        column="totals",
    )


def _compiled_header_rows(
    template_rows: list[list[dict[str, Any]]],
    auto_headers: list[str],
    values: dict[str, Any],
) -> tuple[list[list[dict[str, Any] | None]], list[str]]:
    """Compile a merged-header template against one table's real columns.

    The returned grid keeps ``None`` for positions covered by a colspan or
    rowspan. Placeholder text is expanded, and unknown placeholders are
    reported as warnings instead of silently disappearing.
    """
    if not template_rows:
        return [], []
    grid = expand_naqsha_header_rows(template_rows, auto_headers)
    if grid is None:
        return [], [
            "The custom header rows do not fit this table, so the automatic "
            "header row was used."
        ]
    warnings: list[str] = []
    compiled: list[list[dict[str, Any] | None]] = []
    for row in grid:
        compiled_row: list[dict[str, Any] | None] = []
        for cell in row:
            if cell is None:
                compiled_row.append(None)
                continue
            text, unknown = expand_header_placeholders(
                cell.get("text") or "", values
            )
            for key in unknown:
                message = f"Unknown header placeholder {{{key}}}."
                if message not in warnings:
                    warnings.append(message)
            compiled_row.append({
                "text": text,
                "colspan": int(cell.get("colspan", 1) or 1),
                "rowspan": int(cell.get("rowspan", 1) or 1),
            })
        compiled.append(compiled_row)
    return compiled, warnings


def _khatoni_text(land_rows: list[dict[str, Any]]) -> str:
    values: list[str] = []
    for row in land_rows:
        value = _text(row.get("khatoni_no")).strip()
        if value and value not in values:
            values.append(value)
    return ", ".join(values)


def _group_document(
    group: dict[str, Any],
    *,
    totals_unit: str,
    show_totals_unit: bool,
    rounding: dict[str, Any] | None,
    custom_fields: dict[str, list[dict[str, Any]]] | None,
    header_templates: dict[str, list[list[dict[str, Any]]]] | None,
    location_values: dict[str, str],
) -> dict[str, Any]:
    land_rows = list(group.get("land_rows") or [])
    owner_rows = list(group.get("owner_rows") or [])
    definitions = custom_fields or {}
    land_custom = _custom_headers(land_rows, definitions.get("land"))
    owner_custom = _custom_headers(owner_rows, definitions.get("owner"))

    land_headers = [
        "Khewat", "Khatoni", "Square", "Killa", "Qism", "Area",
    ] + [label for _key, label in land_custom]
    land_data = [
        [
            _text(row.get("khewat_no")),
            _text(row.get("khatoni_no")),
            _text(row.get("square_no")),
            _text(row.get("killa_no")),
            _text(row.get("land_type")),
            _text(row.get("area_text")),
        ] + _custom_row(row, land_custom)
        for row in land_rows
    ]
    land_status = [
        _text(row.get("problem")) or "OK" for row in land_rows
    ]

    owner_headers = [
        "Owner", "Relation", "Parent", "Qaum", "Hissa", "Raqba",
        "Corrected share",
    ] + [label for _key, label in owner_custom]
    owner_data = [
        [
            _text(row.get("owner_name_raw") or row.get("owner_name")),
            _text(row.get("relation")),
            _text(row.get("parent_name")),
            _text(row.get("caste")),
            _text(row.get("share_text")),
            _text(row.get("area_text")),
            _text(row.get("share_text_corrected")),
        ] + _custom_row(row, owner_custom)
        for row in owner_rows
    ]
    owner_status = [
        _text(row.get("problem")) or "OK" for row in owner_rows
    ]

    land_total_text = _area_total(
        group.get("land_total_marla"), totals_unit, show_totals_unit,
        rounding,
    )
    owner_total_text = _area_total(
        group.get("owner_total_marla"), totals_unit, show_totals_unit,
        rounding,
    )
    checkage_text = (
        _text(group.get("checkage_ratio"))
        or _text(group.get("checkage_status"))
        or "—"
    )
    header_values = {
        **location_values,
        "khewat_no": _text(group.get("khewat_no")),
        "khatoni_no": _khatoni_text(land_rows),
        "land_total": land_total_text,
        "owner_total": owner_total_text,
        "checkage": checkage_text,
    }
    templates = header_templates or {}
    land_header_rows, land_header_warnings = _compiled_header_rows(
        templates.get("land") or [], land_headers, header_values,
    )
    owner_header_rows, owner_header_warnings = _compiled_header_rows(
        templates.get("owner") or [], owner_headers, header_values,
    )

    return {
        "khewat_no": _text(group.get("khewat_no")),
        "land_headers": land_headers,
        "land_header_rows": land_header_rows,
        "land_header_warnings": land_header_warnings,
        "land_rows": land_data,
        "land_status": land_status,
        "land_total_text": land_total_text,
        "owner_headers": owner_headers,
        "owner_header_rows": owner_header_rows,
        "owner_header_warnings": owner_header_warnings,
        "owner_rows": owner_data,
        "owner_status": owner_status,
        "owner_total_text": owner_total_text,
        "checkage_text": checkage_text,
        "checkage_status": _text(group.get("checkage_status")),
        "problems": [
            _text(problem) for problem in (group.get("problems") or [])
        ],
    }


def _sum_area(groups: list[dict[str, Any]], key: str) -> Decimal | None:
    total = Decimal("0")
    counted = False
    for group in groups:
        value = group.get(key)
        if value is None:
            continue
        total += value
        counted = True
    return total if counted else None


def build_naqsha_layout_document(
    groups: list[dict[str, Any]],
    *,
    location: dict[str, Any] | None = None,
    source_note: str = "",
    totals_unit: str = "marla",
    show_totals_unit: bool = True,
    rounding: dict[str, Any] | None = None,
    custom_fields: dict[str, list[dict[str, Any]]] | None = None,
    layout: str = DEFAULT_NAQSHA_LAYOUT,
    direction: str = DEFAULT_NAQSHA_DIRECTION,
    header_templates: dict[str, list[list[dict[str, Any]]]] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the exact-data document used by both on-screen and PDF layouts."""
    layout_id = normalize_naqsha_layout(layout)
    direction_id = normalize_naqsha_direction(direction)
    clean_location = {
        key: _text((location or {}).get(key))
        for key in ("province", "district", "tehsil", "qanoongoi", "mauza")
    }
    location_parts = [
        clean_location[key] for key in
        ("district", "tehsil", "qanoongoi", "mauza", "province")
        if clean_location[key]
    ]
    generated = generated_at or datetime.now()
    return {
        "layout": layout_id,
        "direction": direction_id,
        "title": (
            "Naqsha — Detailed tables"
            if layout_id == "detailed" else "Naqsha sheet"
        ),
        "generated_at": generated.strftime("%Y-%m-%d %H:%M"),
        "location": clean_location,
        "location_text": " · ".join(location_parts),
        "source_note": _text(source_note),
        "totals_unit": totals_unit,
        "show_totals_unit": bool(show_totals_unit),
        "disclaimer": LAYOUT_DISCLAIMER,
        "land_total_text": _area_total(
            _sum_area(groups, "land_total_marla"), totals_unit,
            show_totals_unit, rounding,
        ),
        "owner_total_text": _area_total(
            _sum_area(groups, "owner_total_marla"), totals_unit,
            show_totals_unit, rounding,
        ),
        "groups": [
            _group_document(
                group,
                totals_unit=totals_unit,
                show_totals_unit=show_totals_unit,
                rounding=rounding,
                custom_fields=custom_fields,
                header_templates=header_templates,
                location_values=clean_location,
            )
            for group in groups
        ],
    }


def _pdf_font_name() -> str:
    """Use the same local Unicode font strategy as the valuation reports."""
    candidates = [
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts",
                     "arial.ttf"),
        os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts",
                     "segoeui.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                if "NaqshaUnicode" not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont("NaqshaUnicode", path))
                return "NaqshaUnicode"
            except Exception:
                continue
    return "Helvetica"


def _shape_pdf_text(value: Any) -> str:
    text = _text(value)
    if not any("\u0600" <= char <= "\u08ff" for char in text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
    except ImportError:
        return text
    return get_display(arabic_reshaper.reshape(text))


def _pdf_cell(value: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(_shape_pdf_text(value)), style)


def _pdf_header_grid(
    headers: list[str],
    header_rows: list[list[dict[str, Any] | None]] | None,
    include_status: bool,
) -> tuple[list[list[str]], list[tuple[int, int, int, int]]]:
    """Compile the merged header into reportlab rows plus SPAN commands."""
    auto_headers = list(headers)
    if include_status:
        auto_headers.append("Status")
    if not header_rows:
        return [auto_headers], []
    rows = [list(row) + [None] for row in header_rows]
    if include_status:
        status_index = len(auto_headers) - 1
        rows[-1] = list(rows[-1])
        while len(rows[-1]) < len(auto_headers):
            rows[-1].append(None)
        rows[-1][status_index] = {
            "text": "Status", "colspan": 1, "rowspan": 1,
        }
    grid: list[list[str]] = []
    spans: list[tuple[int, int, int, int]] = []
    for row_index, row in enumerate(rows):
        line = [""] * len(auto_headers)
        for column, cell in enumerate(row):
            if column >= len(auto_headers):
                break
            if cell is None:
                continue
            colspan = max(1, int(cell.get("colspan", 1) or 1))
            rowspan = max(1, int(cell.get("rowspan", 1) or 1))
            colspan = min(colspan, len(auto_headers) - column)
            rowspan = min(rowspan, len(rows) - row_index)
            line[column] = str(cell.get("text") or "")
            if colspan > 1 or rowspan > 1:
                spans.append((
                    column, row_index,
                    column + colspan - 1, row_index + rowspan - 1,
                ))
        grid.append(line)
    return grid, spans


def _pdf_table(
    headers: list[str],
    rows: list[list[str]],
    total_text: str,
    *,
    area_header: str,
    font_name: str,
    cell_style: ParagraphStyle,
    include_status: bool = False,
    statuses: list[str] | None = None,
    header_rows: list[list[dict[str, Any] | None]] | None = None,
    rtl: bool = False,
) -> LongTable:
    header_grid, spans = _pdf_header_grid(
        headers, header_rows, include_status,
    )
    column_count = len(headers) + (1 if include_status else 0)
    data: list[list[str]] = [list(row) for row in header_grid]
    for index, row in enumerate(rows):
        cells = list(row)
        if include_status:
            status = statuses[index] if index < len(statuses or []) else "OK"
            cells.append(status)
        data.append(cells)
    total_row = [""] * column_count
    if total_row:
        total_row[0] = "TOTAL"
    if area_header in headers:
        total_row[headers.index(area_header)] = total_text
    elif len(total_row) > 1:
        total_row[-1] = total_text
    data.append(total_row)

    if rtl:
        data = [list(reversed(row)) for row in data]
        spans = [
            (column_count - 1 - end_col, start_row,
             column_count - 1 - start_col, end_row)
            for start_col, start_row, end_col, end_row in spans
        ]

    width = landscape(A4)[0] - 20 * mm
    column_width = width / max(1, column_count)
    paragraph_data = [
        [_pdf_cell(cell, cell_style) for cell in row]
        for row in data
    ]
    header_count = len(header_grid)
    table = LongTable(
        paragraph_data,
        colWidths=[column_width] * column_count,
        repeatRows=header_count,
    )
    style = [
        ("BACKGROUND", (0, 0), (-1, header_count - 1),
         colors.HexColor("#1F4E78")),
        ("TEXTCOLOR", (0, 0), (-1, header_count - 1), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, -1), 6.4),
        ("LEADING", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, header_count - 1), "MIDDLE"),
        ("VALIGN", (0, header_count), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
    ]
    body_end = len(data) - 2
    if body_end >= header_count:
        style.append((
            "ROWBACKGROUNDS", (0, header_count), (-1, body_end),
            [colors.white, colors.HexColor("#F8FAFC")],
        ))
    style.extend(
        ("SPAN", (start_col, start_row), (end_col, end_row))
        for start_col, start_row, end_col, end_row in spans
    )
    table.setStyle(TableStyle(style))
    return table


def build_naqsha_pdf(document: dict[str, Any]) -> bytes:
    """Render one Naqsha layout document as a print-ready PDF."""
    require_feature("exports", "naqsha")
    output = BytesIO()
    page_size = landscape(A4)
    pdf = SimpleDocTemplate(
        output, pagesize=page_size, rightMargin=10 * mm, leftMargin=10 * mm,
        topMargin=10 * mm, bottomMargin=12 * mm,
        title=str(document.get("title") or "Naqsha"),
        author="Land Office Manager",
    )
    rtl = normalize_naqsha_direction(document.get("direction")) == "rtl"
    text_alignment = TA_RIGHT if rtl else 0
    font_name = _pdf_font_name()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "NaqshaTitle", parent=styles["Title"], fontName=font_name,
        fontSize=15, leading=18, alignment=TA_CENTER,
        textColor=colors.HexColor("#1F4E78"), spaceAfter=3 * mm,
    )
    body = ParagraphStyle(
        "NaqshaBody", parent=styles["BodyText"], fontName=font_name,
        fontSize=8, leading=11, wordWrap="LTR",
        alignment=text_alignment,
        textColor=colors.HexColor("#334155"),
    )
    heading = ParagraphStyle(
        "NaqshaHeading", parent=styles["Heading2"], fontName=font_name,
        fontSize=10.5, leading=13, textColor=colors.HexColor("#1F4E78"),
        alignment=text_alignment,
        spaceBefore=4 * mm, spaceAfter=1.5 * mm,
    )
    cell_style = ParagraphStyle(
        "NaqshaCell", parent=body, fontSize=6.4, leading=8,
        alignment=text_alignment,
    )
    story: list[Any] = [
        Paragraph(escape(_shape_pdf_text(document.get("title"))), title_style),
    ]
    if document.get("location_text"):
        story.append(Paragraph(
            escape(_shape_pdf_text(document["location_text"])), body,
        ))
    summary = (
        f"Total land area: {document.get('land_total_text', '—')} · "
        f"Total owner area: {document.get('owner_total_text', '—')}"
    )
    story.append(Paragraph(escape(_shape_pdf_text(summary)), body))
    if document.get("source_note"):
        story.append(Paragraph(
            "Source: " + escape(_shape_pdf_text(document["source_note"])), body,
        ))
    story.append(Paragraph(
        "Generated: " + escape(_shape_pdf_text(document.get("generated_at"))),
        body,
    ))
    story.append(Paragraph(
        escape(_shape_pdf_text(document.get("disclaimer"))), body,
    ))
    story.append(Spacer(1, 3 * mm))

    groups = document.get("groups") or []
    if not groups:
        story.append(Paragraph("No khewat rows are available.", body))
    include_status = document.get("layout") == "detailed"
    for group in groups:
        story.append(Paragraph(
            "Khewat " + escape(_shape_pdf_text(group.get("khewat_no"))),
            heading,
        ))
        meta = (
            f"Checkage: {group.get('checkage_text', '—')} · "
            f"Land rows: {len(group.get('land_rows') or [])} · "
            f"Owners: {len(group.get('owner_rows') or [])}"
        )
        story.append(Paragraph(escape(_shape_pdf_text(meta)), body))
        for problem in group.get("problems") or []:
            story.append(Paragraph(
                "Warning: " + escape(_shape_pdf_text(problem)), body,
            ))
        for warning in (
            list(group.get("land_header_warnings") or [])
            + list(group.get("owner_header_warnings") or [])
        ):
            story.append(Paragraph(
                "Header: " + escape(_shape_pdf_text(warning)), body,
            ))
        story.append(Paragraph("Land Details (Dataset A)", body))
        story.append(_pdf_table(
            group.get("land_headers") or [],
            group.get("land_rows") or [],
            str(group.get("land_total_text") or ""),
            area_header="Area",
            font_name=font_name,
            cell_style=cell_style,
            include_status=include_status,
            statuses=group.get("land_status"),
            header_rows=group.get("land_header_rows") or [],
            rtl=rtl,
        ))
        if group.get("owner_rows"):
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph("Owner Details (Dataset B)", body))
            story.append(_pdf_table(
                group.get("owner_headers") or [],
                group.get("owner_rows") or [],
                str(group.get("owner_total_text") or ""),
                area_header="Raqba",
                font_name=font_name,
                cell_style=cell_style,
                include_status=include_status,
                statuses=group.get("owner_status"),
                header_rows=group.get("owner_header_rows") or [],
                rtl=rtl,
            ))
        else:
            story.append(Paragraph(
                "No owner rows were loaded for this khewat.", body,
            ))
        story.append(Spacer(1, 3 * mm))

    def footer(canvas, _pdf):
        canvas.saveState()
        canvas.setFont(font_name, 7)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(
            10 * mm, 6 * mm,
            "Land Office Manager · Naqsha layout",
        )
        canvas.drawRightString(
            page_size[0] - 10 * mm, 6 * mm, f"Page {_pdf.page}",
        )
        canvas.restoreState()

    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def _file_token(value: Any, fallback: str = "naqsha") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", _text(value)).strip("._-")
    return text[:60] or fallback


# Public rendering primitives shared with the Bay/Jeem output builders. They
# keep the same Unicode font, Urdu shaping, and safe filename rules as the
# existing Naqsha PDF exports.
def pdf_unicode_font_name() -> str:
    """Return the shared Unicode PDF font used by Naqsha output."""
    return _pdf_font_name()


def shape_pdf_text(value: Any) -> str:
    """Shape Urdu/Arabic text for reportlab using the shared helper."""
    return _shape_pdf_text(value)


def pdf_file_token(value: Any, fallback: str = "naqsha") -> str:
    """Return a safe filename token using the shared Naqsha rules."""
    return _file_token(value, fallback)


def naqsha_pdf_filename(
    document: dict[str, Any], *, now: datetime | None = None,
    prefix: str = "naqsha",
) -> str:
    """Build a location-based PDF name without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    location = document.get("location") or {}
    mauza = _file_token(location.get("mauza"), "mauza")
    groups = document.get("groups") or []
    if len(groups) == 1:
        khewat = _file_token(groups[0].get("khewat_no"), "khewat")
    else:
        khewat = "multiple"
    token = _file_token(prefix, "naqsha")
    return f"{token}_{mauza}_{khewat}_{stamp}.pdf"


def print_naqsha_pdf(payload: bytes, job_name: str = "naqsha") -> str:
    """Send a Naqsha PDF to the Windows default printer."""
    try:
        return str(print_pdf(payload, job_name=job_name, page="naqsha"))
    except ValuationReportError as exc:
        raise NaqshaError(str(exc)) from exc
