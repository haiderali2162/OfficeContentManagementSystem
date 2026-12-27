"""Read-only source adapters for Stage D Khewat/Wanda before-after overlays.

Shajra is a standalone tool, so the main Land Office database and Naqsha
services are imported lazily and only when the user explicitly chooses
"Load saved khewat". Nothing in this module writes to the Land Office
database or changes saved Alif/Bay/Jeem records.

Two sources are supported:

* ``saved_khewat``: a saved Naqsha khewat and its saved Jeem snapshot/plan
  (previous status = Alif owner/land rows; current status = Wandas).
* ``jeem_excel``: the exact 13-column side-by-side Jeem workbook that the app
  already generates/exports (before-division block + after-division block),
  both RTL (before on the left) and LTR (before on the right) column orders.

No rates, legal rules, or missing numbers are invented. Invalid or unclear
rows are reported with their Excel row numbers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from shajra.models.project import DivisionLandRow, DivisionWandaPart


class JeemSourceError(ValueError):
    """Raised when a Jeem data source cannot be read or is not a valid format."""


_BEFORE_HEADER_TOKENS = (
    "قبل از تقسیم", "پچھلی حالت", "سابقہ", "previous owners", "previous owner",
    "previous status", "before division",
)
_AFTER_HEADER_TOKENS = (
    "بعد از تقسیم", "موجودہ حالت", "current status", "wanda", "وندہ",
    "nam malik (baad", "owner name", "after division",
)
_TOTAL_TOKENS = ("میزان کل", "حاصل جمع", "total", "قطعات")
_WANDA_TOKENS = ("وندہ نمبر", "ونڈہ نمبر", "وڑنڈہ نمبر", "wanda no", "wanda")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _location_text(location: dict[str, Any]) -> str:
    parts = [
        _text(location.get(key))
        for key in ("province", "district", "tehsil", "qanoongoi", "mauza", "khewat_no", "khatoni_no")
    ]
    return ", ".join(p for p in parts if p)


def _contains_any(text: str, tokens: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(token in low for token in tokens)


def list_saved_khewats(
    *, khewat_no: str = "", mauza: str = "", limit: int = 200
) -> list[dict[str, Any]]:
    """Return a compact read-only list of saved Naqsha khewats."""
    try:
        from services import naqsha_service
    except Exception as exc:  # pragma: no cover - dependency missing
        raise JeemSourceError(f"Could not load Naqsha service: {exc}") from exc
    records = naqsha_service.list_naqsha_records(
        khewat_no=khewat_no, mauza=mauza, limit=limit
    )
    return [
        {
            "id": r.get("id"),
            "district": r.get("district") or "",
            "tehsil": r.get("tehsil") or "",
            "qanoongoi": r.get("qanoongoi") or "",
            "mauza": r.get("mauza") or "",
            "khewat_no": r.get("khewat_no") or "",
            "khatoni_no": r.get("khatoni_no") or "",
            "label": (
                f"#{r.get('id')} | "
                + " / ".join(
                    p for p in (
                        r.get("mauza") or "",
                        f"Khewat {r.get('khewat_no')}" if r.get("khewat_no") else "",
                        f"Khatoni {r.get('khatoni_no')}" if r.get("khatoni_no") else "",
                    ) if p
                )
            ),
        }
        for r in records
    ]


def _normalize_document(document: dict[str, Any], *, record: dict[str, Any], source_label: str) -> dict[str, Any]:
    """Convert a Jeem document (snapshot or built fresh) to a division payload."""
    previous = document.get("previous_status") or {}
    before_land = [
        {
            "square_no": _text(row.get("square_no")),
            "killa_no": _text(row.get("killa_no")),
            "area_text": _text(row.get("area_text")),
            "owner_name": "",
        }
        for row in (previous.get("land") or [])
        if _text(row.get("killa_no"))
    ]
    if not before_land:
        before_land = [
            {
                "square_no": _text(row.get("square_no")),
                "killa_no": _text(row.get("killa_no")),
                "area_text": _text(row.get("area_text")),
                "owner_name": "",
            }
            for row in (record.get("land_rows") or [])
            if _text(row.get("killa_no"))
        ]

    wandas: list[dict[str, Any]] = []
    warnings: list[str] = []
    for wanda in document.get("wandas") or []:
        wanda_no = _text(wanda.get("wanda_no"))
        wanda_name = _text(wanda.get("name"))
        parts = []
        for part in wanda.get("land_parts") or []:
            killa_display = _text(part.get("killa_display")) or _text(part.get("part_label")) or _text(part.get("killa_no"))
            parts.append({
                "square_no": _text(part.get("square_no")),
                "killa_no": killa_display,
                "part_label": _text(part.get("part_label")),
                "killa_display": killa_display,
                "area_text": _text(part.get("area_text")),
                "owner_name": "",
                "before_killa_no": _text(part.get("killa_no")),
            })
        wandas.append({
            "wanda_no": wanda_no,
            "wanda_name": wanda_name,
            "owners": list(wanda.get("owners") or []),
            "land_parts": parts,
        })
    if not wandas:
        warnings.append("No saved Jeem Wanda plan found for this khewat; only before-division rows are available.")
    return {
        "source_kind": "saved_khewat",
        "record_id": record.get("id"),
        "source_label": source_label,
        "location_text": _location_text(document.get("location") or record or {}),
        "before_owners": list(previous.get("owners") or []),
        "before_land": before_land,
        "wandas": wandas,
        "warnings": warnings,
    }


def load_saved_khewat_division(record_id: int) -> dict[str, Any]:
    """Load previous/current state for one saved Naqsha khewat (read-only)."""
    try:
        from services import naqsha_jeem_service, naqsha_service
    except Exception as exc:
        raise JeemSourceError(f"Could not load Naqsha services: {exc}") from exc
    record = naqsha_service.get_naqsha_record(int(record_id))
    if record is None:
        raise JeemSourceError(f"Saved khewat #{record_id} was not found.")
    label = f"#{record_id} | " + " / ".join(
        p for p in (record.get("mauza") or "", f"Khewat {record.get('khewat_no')}" if record.get("khewat_no") else "") if p
    )
    snapshot = naqsha_jeem_service.get_jeem_snapshot(int(record_id))
    if snapshot and snapshot.get("document"):
        return _normalize_document(snapshot["document"], record=record, source_label=label)
    plan = naqsha_jeem_service.get_jeem_plan(int(record_id))
    if plan is None:
        return _normalize_document(
            {"previous_status": naqsha_service.build_previous_status(record), "wandas": []},
            record=record,
            source_label=label,
        )
    document = naqsha_jeem_service.build_jeem_document(record, plan)
    return _normalize_document(document, record=record, source_label=label)


def division_to_model_rows(division: dict[str, Any]) -> tuple[list[DivisionLandRow], list[DivisionWandaPart]]:
    """Convert a normalized division payload into additive Shajra model rows."""
    before = [
        DivisionLandRow(
            square_no=_text(row.get("square_no")),
            killa_no=_text(row.get("killa_no")),
            area_text=_text(row.get("area_text")),
            owner_name=_text(row.get("owner_name")),
        )
        for row in division.get("before_land") or []
    ]
    parts: list[DivisionWandaPart] = []
    for wanda in division.get("wandas") or []:
        wanda_no = _text(wanda.get("wanda_no"))
        wanda_name = _text(wanda.get("wanda_name"))
        for part in wanda.get("land_parts") or []:
            killa_no = _text(part.get("killa_display")) or _text(part.get("killa_no"))
            parts.append(DivisionWandaPart(
                wanda_no=wanda_no,
                wanda_name=wanda_name,
                square_no=_text(part.get("square_no")),
                killa_no=killa_no,
                part_label=_text(part.get("part_label")),
                area_text=_text(part.get("area_text")),
                owner_name=_text(part.get("owner_name")),
                before_killa_no=_text(part.get("before_killa_no")),
            ))
    return before, parts


def _parse_wanda_number(heading: str) -> str:
    """Extract the number after 'ونڈہ نمبر' / 'Wanda no.' without inventing one."""
    low = heading.lower()
    for token in _WANDA_TOKENS:
        pos = low.find(token)
        if pos >= 0:
            rest = heading[pos + len(token):].strip(" :.-")
            if rest:
                return rest
            break
    return heading


def parse_jeem_excel(path: str | Path) -> dict[str, Any]:
    """Parse the app's exact Jeem side-by-side Excel format (RTL or LTR).

    Before-division block (7 columns): khewat, owner, share, ownership,
    square, killa, area. After-division block (6 columns): Wanda heading /
    owner, area, share, square, new killa/part no, area.
    """
    try:
        from openpyxl import load_workbook
    except Exception as exc:
        raise JeemSourceError(f"Excel support is unavailable: {exc}") from exc
    path = Path(path)
    if not path.is_file():
        raise JeemSourceError(f"Excel file not found: {path}")
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise JeemSourceError(f"Could not open Excel file: {exc}") from exc
    try:
        sheet = wb.active
        rows = [[_text(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
    finally:
        wb.close()

    before_start: int | None = None
    after_start: int | None = None
    header_row: int | None = None
    for idx, row in enumerate(rows[:40]):
        for col, value in enumerate(row):
            if not value:
                continue
            if before_start is None and _contains_any(value, _BEFORE_HEADER_TOKENS) and ("مالک" in value or "owner" in value.lower()):
                before_start = max(0, col - 1)
                header_row = idx
            if after_start is None and _contains_any(value, _AFTER_HEADER_TOKENS) and ("مالک" in value or "owner" in value.lower() or "وندہ" in value or "ونڈہ" in value or "wanda" in value.lower()):
                after_start = col
                header_row = idx
    if before_start is None or after_start is None:
        # Fallback to block titles (row 2 in jeem_new_rtl.xlsx).
        for idx, row in enumerate(rows[:20]):
            for col, value in enumerate(row):
                if "قبل از تقسیم" in value or "previous status" in value.lower():
                    before_start = col
                    header_row = idx + 1
                elif "بعد از تقسیم" in value or "current status" in value.lower():
                    after_start = col
                    header_row = idx + 1
    if before_start is None or after_start is None or header_row is None:
        raise JeemSourceError(
            "This is not a Jeem-kind Excel sheet: expected the before-division "
            "and after-division side-by-side blocks."
        )
    if before_start + 6 >= len(rows[header_row]) or after_start + 5 >= len(rows[header_row]):
        raise JeemSourceError("Jeem workbook is missing required columns in one of the two blocks.")

    def cell(row: list[str], col: int) -> str:
        return row[col] if 0 <= col < len(row) else ""

    _COLUMN_HEADER_TOKENS = (
        "مربع نمبر", "نمبر خسرہ", "رقبہ تعدادی", "square no", "killa no",
        "nam malikan", "نام مالکان", "حصہ", "ملکیت", "share", "ownership",
    )
    data_start = header_row + 1
    while data_start < len(rows) and any(
        _contains_any(cell(rows[data_start], c), _COLUMN_HEADER_TOKENS)
        for c in (before_start + 1, before_start + 4, before_start + 5, after_start, after_start + 3, after_start + 4)
    ):
        data_start += 1

    before_land: list[dict[str, str]] = []
    before_owners: list[dict[str, str]] = []
    wandas: list[dict[str, Any]] = []
    warnings: list[str] = []
    current_wanda: dict[str, Any] | None = None

    for excel_row_no, row in enumerate(rows[data_start:], start=data_start + 1):
        if not any(row):
            continue
        if any(_contains_any(value, _TOTAL_TOKENS) for value in row):
            continue
        b_owner = cell(row, before_start + 1)
        b_share = cell(row, before_start + 2)
        b_malkiat = cell(row, before_start + 3)
        b_square = cell(row, before_start + 4)
        b_killa = cell(row, before_start + 5)
        b_area = cell(row, before_start + 6)
        if b_owner:
            before_owners.append({"owner_name": b_owner, "share_text": b_share, "area_text": b_malkiat})
        if b_square or b_killa:
            if b_square and b_killa:
                before_land.append({
                    "square_no": b_square,
                    "killa_no": b_killa,
                    "area_text": b_area,
                    "owner_name": "",
                })
            else:
                warnings.append(f"Row {excel_row_no}: incomplete before-division square/killa pair.")

        a_first = cell(row, after_start)
        a_area = cell(row, after_start + 1)
        a_share = cell(row, after_start + 2)
        a_square = cell(row, after_start + 3)
        a_killa = cell(row, after_start + 4)
        a_tadadi = cell(row, after_start + 5)
        if a_first and not a_area and _contains_any(a_first, _WANDA_TOKENS) and not (a_square and a_killa):
            wanda_no = _parse_wanda_number(a_first)
            current_wanda = {"wanda_no": wanda_no, "wanda_name": a_first, "owners": [], "land_parts": []}
            wandas.append(current_wanda)
            continue
        if a_square and a_killa:
            if current_wanda is None:
                warnings.append(f"Row {excel_row_no}: after-division land row appears before any Wanda heading.")
                current_wanda = {"wanda_no": "", "wanda_name": "", "owners": [], "land_parts": []}
                wandas.append(current_wanda)
            current_wanda["land_parts"].append({
                "square_no": a_square,
                "killa_no": a_killa,
                "part_label": a_killa,
                "killa_display": a_killa,
                "area_text": a_tadadi,
                "owner_name": "",
                "before_killa_no": "",
            })
        if a_first and a_area:
            if current_wanda is None:
                warnings.append(f"Row {excel_row_no}: after-division owner appears before any Wanda heading.")
                current_wanda = {"wanda_no": "", "wanda_name": "", "owners": [], "land_parts": []}
                wandas.append(current_wanda)
            current_wanda["owners"].append({
                "owner_name": a_first,
                "ownership_text": a_area,
                "share_text": a_share,
            })
        elif a_first and not (a_square and a_killa) and not _contains_any(a_first, _WANDA_TOKENS):
            warnings.append(f"Row {excel_row_no}: after-division owner without an ownership area.")

    if not before_land and not wandas:
        raise JeemSourceError("No before-division or after-division rows were found in the Excel file.")
    if not wandas:
        warnings.append("No Wanda headings were found in the after-division block.")
    return {
        "source_kind": "jeem_excel",
        "record_id": None,
        "source_label": path.name,
        "location_text": "",
        "before_owners": before_owners,
        "before_land": before_land,
        "wandas": wandas,
        "warnings": warnings,
    }
