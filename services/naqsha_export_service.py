"""Naqsha Excel exports (NAQ-4).

Exports the live preview or the saved-khewat search result to a formatted
``.xlsx`` workbook. The workbook keeps source Raqba text and exact normalized
marla values side by side, shows the selected display unit, per-khewat
totals/checkage, preview warnings, and the generation date. It is an
application export, not an official government Alif/Bay/Jeem form.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.build_profile import require_feature
from services.naqsha_service import (
    AREA_UNIT_LABELS,
    format_area_in_unit,
    format_row_area_in_unit,
    summarize_naqsha_record,
)

EXPORT_DISCLAIMER = (
    "Application-generated Naqsha export built only from imported or saved "
    "data. It is not an official government Alif/Bay/Jeem form and adds no "
    "official rates, legal rules, or field definitions."
)

_TITLE_FONT = Font(bold=True, size=14, color="1F4E78")
_LABEL_FONT = Font(bold=True, color="334155")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill(fill_type="solid", fgColor="1F4E78")
_SUBHEADER_FILL = PatternFill(fill_type="solid", fgColor="E2E8F0")
_WRAP = Alignment(vertical="top", wrap_text=True)
_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _file_token(value: Any, fallback: str = "naqsha") -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", _text(value)).strip("._-")
    return token[:60] or fallback


def _area_text(value: Any, unit: str = "marla") -> str:
    """Return an exact area string, or ``—`` when the value is missing."""
    if value is None:
        return "—"
    try:
        return format_area_in_unit(value, unit)
    except Exception:
        return _text(value)


def _source_label(source: Any) -> str:
    if isinstance(source, dict):
        parts = [
            _text(source.get("file")), _text(source.get("sheet")),
        ]
        return " · ".join(part for part in parts if part)
    return _text(source)


def _custom_headers(
    rows: list[dict[str, Any]],
    definitions: list[dict[str, Any]] | None,
) -> list[tuple[str, str]]:
    """Custom-field keys in first-seen/definition order, with labels."""
    keys: list[str] = []
    for item in definitions or []:
        key = _text(item.get("key"))
        if key and key not in keys:
            keys.append(key)
    for row in rows:
        for key in (row.get("custom_values") or {}):
            key_text = _text(key)
            if key_text and key_text not in keys:
                keys.append(key_text)
    labels = {
        _text(item.get("key")): _text(item.get("label") or item.get("key"))
        for item in (definitions or [])
        if item.get("key")
    }
    return [(key, labels.get(key, key)) for key in keys]


def _custom_cells(
    row: dict[str, Any], headers: list[tuple[str, str]],
) -> list[str]:
    values = row.get("custom_values") or {}
    return [_text(values.get(key, "")) for key, _label in headers]


def _owner_label(row: dict[str, Any]) -> str:
    raw = _text(row.get("owner_name_raw")).strip()
    if raw:
        return raw
    return " ".join(
        part for part in (
            _text(row.get("owner_name")).strip(),
            _text(row.get("relation")).strip(),
            _text(row.get("parent_name")).strip(),
        ) if part
    )


def _land_status(row: dict[str, Any]) -> str:
    return _text(row.get("problem")).strip() or "OK"


def _owner_status(row: dict[str, Any]) -> str:
    return _text(row.get("problem")).strip() or "OK"


def _checkage_text(group: dict[str, Any]) -> str:
    ratio = _text(group.get("checkage_ratio")).strip()
    status = _text(group.get("checkage_status")).strip() or "no data"
    return f"{ratio} ({status})" if ratio else status


def _issue_count(group: dict[str, Any], issues: list[dict[str, Any]]) -> int:
    numbers = {
        row.get("row_number")
        for row in [*group.get("land_rows", []), *group.get("owner_rows", [])]
        if row.get("row_number") is not None
    }
    count = sum(
        1 for issue in issues
        if issue.get("row_number") is None
        or issue.get("row_number") in numbers
    )
    if str(group.get("checkage_status")) == "mismatch":
        count += 1
    return count


def _entry(
    group: dict[str, Any],
    *,
    location: dict[str, Any] | None,
    source_note: str,
    rounding: dict[str, Any] | None,
    sources: dict[str, Any] | None,
    mode: str,
    issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "group": group,
        "location": location or {},
        "source_note": source_note,
        "rounding": rounding or {},
        "sources": sources or {},
        "mode": mode,
        "issues": issues or [],
    }


def _summary_rows(
    entries: list[dict[str, Any]], totals_unit: str, show_unit: bool,
) -> list[list[str]]:
    rows: list[list[str]] = []
    unit = AREA_UNIT_LABELS.get(totals_unit, totals_unit)
    for entry in entries:
        group = entry["group"]
        location = entry["location"]
        land_total = format_area_in_unit(
            group.get("land_total_marla"), totals_unit,
            with_unit=show_unit, rounding=entry["rounding"], column="totals",
        )
        owner_total = format_area_in_unit(
            group.get("owner_total_marla"), totals_unit,
            with_unit=show_unit, rounding=entry["rounding"], column="totals",
        )
        rows.append([
            _text(group.get("khewat_no")),
            _text(location.get("district")),
            _text(location.get("tehsil")),
            _text(location.get("qanoongoi")),
            _text(location.get("mauza")),
            str(len(group.get("land_rows") or [])),
            str(len(group.get("owner_rows") or [])),
            land_total,
            owner_total,
            _checkage_text(group),
            str(_issue_count(group, entry["issues"])),
            f"{land_total} / {owner_total} ({unit})",
        ])
    return rows


def _land_rows(
    entries: list[dict[str, Any]],
    totals_unit: str,
    custom: list[tuple[str, str]],
) -> list[list[str]]:
    rows: list[list[str]] = []
    for entry in entries:
        group = entry["group"]
        rounding = entry["rounding"]
        sources = entry["sources"]
        land_source = _source_label(sources.get("land"))
        for row in group.get("land_rows") or []:
            display_area = format_row_area_in_unit(
                row, totals_unit, rounding=rounding, column="land_area",
            )
            rows.append([
                _text(row.get("khewat_no") or group.get("khewat_no")),
                _text(row.get("khatoni_no")),
                _text(row.get("square_no")),
                _text(row.get("killa_no")),
                _text(row.get("land_type")),
                _text(row.get("area_text")),
                _area_text(row.get("area_marla"), "marla"),
                display_area,
                land_source,
                _text(row.get("row_number")),
                _land_status(row),
                *_custom_cells(row, custom),
            ])
    return rows


def _owner_rows(
    entries: list[dict[str, Any]],
    totals_unit: str,
    custom: list[tuple[str, str]],
) -> list[list[str]]:
    rows: list[list[str]] = []
    for entry in entries:
        group = entry["group"]
        rounding = entry["rounding"]
        sources = entry["sources"]
        owner_source = _source_label(sources.get("owner"))
        for row in group.get("owner_rows") or []:
            display_area = format_row_area_in_unit(
                row, totals_unit, rounding=rounding, column="owner_area",
            )
            rows.append([
                _text(row.get("khewat_no") or group.get("khewat_no")),
                _owner_label(row),
                _text(row.get("relation")),
                _text(row.get("parent_name")),
                _text(row.get("caste")),
                _text(row.get("share_text")),
                _text(row.get("area_text")),
                _area_text(row.get("area_marla"), "marla"),
                display_area,
                _text(row.get("share_text_corrected")) or "—",
                owner_source,
                _text(row.get("row_number")),
                _owner_status(row),
                *_custom_cells(row, custom),
            ])
    return rows


def _warning_rows(entries: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for entry in entries:
        group = entry["group"]
        khewat = _text(group.get("khewat_no"))
        for issue in entry["issues"]:
            rows.append([
                _text(issue.get("number")),
                _text(issue.get("severity")),
                khewat,
                _text(issue.get("row_number")),
                _text(issue.get("message")),
                _text(issue.get("fix")),
            ])
        for problem in group.get("problems") or []:
            rows.append([
                "", "error", khewat, "",
                _text(problem),
                "Correct the reported row before relying on this export.",
            ])
        if str(group.get("checkage_status")) == "mismatch":
            rows.append([
                "", "warning", khewat, "",
                f"Checkage mismatch: {_checkage_text(group)}.",
                "Compare the land and owner totals; correct the source data "
                "or the affected rows before relying on this export.",
            ])
        if not group.get("land_rows"):
            rows.append([
                "", "error", khewat, "",
                "No land rows are present for this khewat.",
                "Load Land Details and rebuild the preview.",
            ])
        if not group.get("owner_rows"):
            rows.append([
                "", "info", khewat, "",
                "No owner rows are present for this khewat.",
                "Load Owner Details if owners are needed.",
            ])
    return rows


def _rounded_note(rounding: dict[str, Any] | None) -> str:
    if not rounding:
        return "Exact (no rounding snapshot)"
    scope = _text(rounding.get("scope")) or "display_checkage"
    precision = _text(rounding.get("precision_mode")) or "global"
    method = _text(rounding.get("method")) or "none"
    decimals = _text(rounding.get("decimals"))
    return f"{scope} · {precision} · {method} · {decimals} decimal place(s)"


def _worksheet_title(workbook: Workbook, name: str) -> Any:
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    return sheet


def _write_meta(
    sheet, rows: list[tuple[str, str]], start_row: int = 1,
) -> int:
    row_number = start_row
    for label, value in rows:
        label_cell = sheet.cell(row=row_number, column=1, value=label)
        label_cell.font = _LABEL_FONT
        value_cell = sheet.cell(row=row_number, column=2, value=value)
        value_cell.alignment = _WRAP
        sheet.merge_cells(
            start_row=row_number, start_column=2,
            end_row=row_number, end_column=6,
        )
        row_number += 1
    return row_number


def _write_table(
    sheet, start_row: int, headers: list[str], rows: list[list[str]],
) -> int:
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row=start_row, column=column, value=header)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _CENTER
        sheet.column_dimensions[get_column_letter(column)].width = max(
            12, min(38, len(header) + 4),
        )
    for offset, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(
                row=start_row + offset, column=column, value=value,
            )
            cell.alignment = _WRAP
    last_row = start_row + len(rows)
    sheet.freeze_panes = f"A{start_row + 1}"
    if headers:
        sheet.auto_filter.ref = (
            f"A{start_row}:{get_column_letter(len(headers))}{last_row}"
        )
    sheet.row_dimensions[start_row].height = 30
    return last_row + 2


def _build_workbook(
    entries: list[dict[str, Any]],
    *,
    title: str,
    totals_unit: str,
    show_totals_unit: bool,
    generated_at: datetime | None,
    custom_fields: dict[str, list[dict[str, Any]]] | None,
) -> bytes:
    generated = generated_at or datetime.now()
    for entry in entries:
        definitions = custom_fields or {}
        entry["land_custom_fields"] = definitions.get("land") or []
        entry["owner_custom_fields"] = definitions.get("owner") or []

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.sheet_view.showGridLines = False
    summary["A1"] = title
    summary["A1"].font = _TITLE_FONT
    summary.merge_cells("A1:L1")
    summary["A2"] = (
        "This export is an application-generated worksheet built from "
        "imported or saved Naqsha data."
    )
    summary["A2"].font = Font(italic=True, color="64748B")
    summary.merge_cells("A2:L2")

    next_row = _write_meta(summary, [
        ("Generated", generated.strftime("%Y-%m-%d %H:%M:%S")),
        ("Units", (
            AREA_UNIT_LABELS.get(totals_unit, totals_unit)
            + (" (unit shown beside totals)" if show_totals_unit else "")
        )),
        ("Rounding", _rounded_note(entries[0]["rounding"]) if entries else "Exact"),
        ("Source note", " · ".join(dict.fromkeys(
            entry["source_note"] for entry in entries
            if entry["source_note"]
        ))),
        ("Disclaimer", EXPORT_DISCLAIMER),
    ], start_row=4)
    summary_headers = [
        "Khewat No.", "District", "Tehsil", "Qanoongoi", "Mauza",
        "Land rows", "Owner rows", "Land total", "Owner total",
        "Checkage", "Warnings", "Area reference",
    ]
    next_row = _write_table(
        summary, next_row, summary_headers,
        _summary_rows(entries, totals_unit, show_totals_unit),
    )

    land_sheet = _worksheet_title(workbook, "Land Details")
    land_headers = [
        "Khewat No.", "Khatoni No.", "Square No.", "Killa No.",
        "Qism Arazi", "Raqba (source)", "Raqba (marla)",
        f"Raqba ({AREA_UNIT_LABELS.get(totals_unit, totals_unit)})",
        "Source sheet/file", "Source row", "Status",
    ]
    land_custom = _custom_headers(
        [row for entry in entries for row in entry["group"].get("land_rows") or []],
        (custom_fields or {}).get("land") or [],
    )
    land_rows = _land_rows(entries, totals_unit, land_custom)
    _write_table(
        land_sheet, 1, land_headers + [label for _key, label in land_custom],
        land_rows,
    )

    owner_sheet = _worksheet_title(workbook, "Owner Details")
    owner_headers = [
        "Khewat No.", "Owner", "Relation", "Parent", "Qaum",
        "Hissa (source)", "Raqba (source)", "Raqba (marla)",
        f"Raqba ({AREA_UNIT_LABELS.get(totals_unit, totals_unit)})",
        "Corrected share", "Source sheet/file", "Source row", "Status",
    ]
    owner_custom = _custom_headers(
        [row for entry in entries for row in entry["group"].get("owner_rows") or []],
        (custom_fields or {}).get("owner") or [],
    )
    owner_rows = _owner_rows(entries, totals_unit, owner_custom)
    _write_table(
        owner_sheet, 1, owner_headers + [label for _key, label in owner_custom],
        owner_rows,
    )

    warnings_sheet = _worksheet_title(workbook, "Warnings")
    _write_table(
        warnings_sheet, 1,
        ["No.", "Severity", "Khewat No.", "Row", "Message", "Suggested fix"],
        _warning_rows(entries),
    )

    notes = _worksheet_title(workbook, "Notes")
    _write_meta(notes, [
        ("Generated", generated.strftime("%Y-%m-%d %H:%M:%S")),
        ("Title", title),
        ("Disclaimer", EXPORT_DISCLAIMER),
        ("Checkage", (
            "Checkage compares the selected totals for each khewat. A "
            "mismatch is a warning, not a legal conclusion."
        )),
        ("Exact areas", (
            "Raqba (marla) is the exact normalized value used by checkage. "
            "Raqba (source) preserves the imported cell text."
        )),
        ("History", (
            "Saved-khewat exports show the record's created/updated metadata "
            "where available; use the Naqsha History dialog for the read-only "
            "save/delete audit trail."
        )),
    ])

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _entries_from_groups(
    groups: list[dict[str, Any]],
    *,
    location: dict[str, Any] | None,
    source_note: str,
    rounding: dict[str, Any] | None,
    sources: dict[str, Any] | None,
    issues: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    return [
        _entry(
            group,
            location=location,
            source_note=source_note,
            rounding=rounding,
            sources=sources,
            mode="preview",
            issues=issues or [],
        )
        for group in groups
    ]


def build_naqsha_preview_excel(
    groups: list[dict[str, Any]],
    *,
    location: dict[str, Any] | None = None,
    source_note: str = "",
    custom_fields: dict[str, list[dict[str, Any]]] | None = None,
    issues: list[dict[str, Any]] | None = None,
    totals_unit: str = "marla",
    show_totals_unit: bool = True,
    rounding: dict[str, Any] | None = None,
    sources: dict[str, Any] | None = None,
    generated_at: datetime | None = None,
) -> bytes:
    """Build an Excel workbook for the current Naqsha preview."""
    require_feature("exports", "naqsha")
    entries = _entries_from_groups(
        groups, location=location, source_note=source_note,
        rounding=rounding, sources=sources, issues=issues,
    )
    return _build_workbook(
        entries,
        title="Naqsha — preview export",
        totals_unit=totals_unit,
        show_totals_unit=show_totals_unit,
        generated_at=generated_at,
        custom_fields=custom_fields,
    )


def build_naqsha_records_excel(
    records: list[dict[str, Any]],
    *,
    custom_fields: dict[str, list[dict[str, Any]]] | None = None,
    generated_at: datetime | None = None,
) -> bytes:
    """Build an Excel workbook for the saved-khewat search result."""
    require_feature("exports", "naqsha")
    entries: list[dict[str, Any]] = []
    for record in records:
        group = summarize_naqsha_record(record)
        location = {
            field: record.get(field) or ""
            for field in ("province", "district", "tehsil", "qanoongoi", "mauza")
        }
        source = record.get("source_note") or "Saved khewat"
        entries.append(_entry(
            group,
            location=location,
            source_note=record.get("source_note") or "",
            rounding=record.get("rounding") or {},
            sources={"land": source, "owner": source},
            mode="saved",
        ))
    return _build_workbook(
        entries,
        title="Naqsha — saved khewat export",
        totals_unit="marla",
        show_totals_unit=True,
        generated_at=generated_at,
        custom_fields=custom_fields,
    )


def naqsha_excel_filename(
    location: dict[str, Any] | None,
    *,
    khewat_no: str = "",
    now: datetime | None = None,
    prefix: str = "naqsha",
) -> str:
    """Build a location-based Excel filename without client identity data."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    location = location or {}
    mauza = _file_token(location.get("mauza"), "mauza")
    khewat = _file_token(khewat_no, "multiple") if khewat_no else "multiple"
    return f"{_file_token(prefix)}_{mauza}_{khewat}_{stamp}.xlsx"
