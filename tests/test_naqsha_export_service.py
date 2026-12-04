"""NAQ-4 Excel export tests (synthetic data only)."""

from datetime import datetime
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from services import naqsha_export_service, naqsha_service


def _sheets(payload: bytes):
    return load_workbook(BytesIO(payload))


def _values(sheet, column: int) -> list[str]:
    letter = get_column_letter(column)
    return [
        str(cell.value) for cell in sheet[letter] if cell.value is not None
    ]


def _preview_group():
    land_rows = naqsha_service.build_land_rows(
        ["Khewat No", "Khatoni No", "Murabba", "Killa", "Qism Arazi", "Raqba"],
        [
            ["12", "101", "5", "23", "Nehri", "2-0-0"],
            ["12", "101", "5", "24", "Nehri", "1-0-0"],
        ],
        naqsha_service.suggest_column_mapping(
            ["Khewat No", "Khatoni No", "Murabba", "Killa", "Qism Arazi",
             "Raqba"],
            "land",
        ),
    )
    land_rows[0]["custom_values"] = {"custom_land_1": "M-17"}
    owner_rows = naqsha_service.build_owner_rows(
        ["Name of Owner", "Qaum", "Hissa", "Raqba"],
        [["Ali s/o Muhammad", "Rajput", "1/4", "1-0-0"]],
        naqsha_service.suggest_column_mapping(
            ["Name of Owner", "Qaum", "Hissa", "Raqba"], "owner",
        ),
    )
    owner_rows[0]["custom_values"] = {"custom_owner_1": "35202-0000000-1"}
    group = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows,
    )[0]
    return group


def test_preview_excel_has_summary_land_owner_warnings_and_notes():
    payload = naqsha_export_service.build_naqsha_preview_excel(
        [_preview_group()],
        location={
            "district": "Lahore", "tehsil": "Model Town",
            "qanoongoi": "Q-1", "mauza": "Test Mauza",
        },
        source_note="Synthetic source",
        custom_fields={
            "land": [{"key": "custom_land_1", "label": "Mutation No."}],
            "owner": [{"key": "custom_owner_1", "label": "CNIC"}],
        },
        issues=[{
            "number": "NAQ-010", "severity": "warning",
            "message": "Owner total differs from land total.",
            "fix": "Compare the source rows and correct the Raqba.",
        }],
        totals_unit="marla",
        show_totals_unit=True,
        generated_at=datetime(2026, 12, 4, 10, 30, 0),
    )

    workbook = _sheets(payload)
    assert workbook.sheetnames == [
        "Summary", "Land Details", "Owner Details", "Warnings", "Notes",
    ]

    summary = workbook["Summary"]
    assert "Naqsha" in str(summary["A1"].value)
    assert "2026-12-04 10:30:00" in _values(summary, 2)
    assert any("marla" in value for value in _values(summary, 2))
    assert "Test Mauza" in _values(summary, 5)
    assert "20/60 (mismatch)" in " ".join(_values(summary, 10))
    assert "2" in _values(summary, 11)  # generic issue + checkage mismatch

    land = workbook["Land Details"]
    assert "Mutation No." in _values(land, 12)
    land_text = " ".join(
        str(cell.value) for row in land.iter_rows() for cell in row
        if cell.value is not None
    )
    assert "2-0-0" in land_text and "M-17" in land_text

    owners = workbook["Owner Details"]
    assert "CNIC" in _values(owners, 14)
    owner_text = " ".join(
        str(cell.value) for row in owners.iter_rows() for cell in row
        if cell.value is not None
    )
    assert "Ali s/o Muhammad" in owner_text
    assert "35202-0000000-1" in owner_text
    assert "1/4" in owner_text

    warnings = workbook["Warnings"]
    warning_text = " ".join(
        str(cell.value) for row in warnings.iter_rows() for cell in row
        if cell.value is not None
    )
    assert "NAQ-010" in warning_text
    assert "Compare the source rows" in warning_text
    assert "Checkage mismatch" in warning_text

    notes = workbook["Notes"]
    note_text = " ".join(
        str(cell.value) for row in notes.iter_rows() for cell in row
        if cell.value is not None
    )
    assert "not an official government Alif/Bay/Jeem form" in note_text


def test_saved_records_excel_uses_saved_summary(monkeypatch):
    group = _preview_group()
    monkeypatch.setattr(
        naqsha_export_service, "summarize_naqsha_record",
        lambda _record: group,
    )
    record = {
        "id": 7,
        "province": "Punjab",
        "district": "Lahore",
        "tehsil": "Model Town",
        "qanoongoi": "Q-1",
        "mauza": "Test Mauza",
        "khewat_no": "12",
        "source_note": "Saved synthetic source",
        "rounding": {},
    }

    payload = naqsha_export_service.build_naqsha_records_excel(
        [record], custom_fields={"land": [], "owner": []},
        generated_at=datetime(2026, 12, 4, 11, 0, 0),
    )

    workbook = _sheets(payload)
    assert workbook.sheetnames == [
        "Summary", "Land Details", "Owner Details", "Warnings", "Notes",
    ]
    summary = workbook["Summary"]
    assert "saved khewat" in str(summary["A1"].value)
    assert "Saved synthetic source" in _values(summary, 2)
    owner_text = " ".join(
        str(cell.value) for row in workbook["Owner Details"].iter_rows()
        for cell in row if cell.value is not None
    )
    assert "Ali s/o Muhammad" in owner_text


def test_excel_filename_is_location_based_and_sanitised():
    filename = naqsha_export_service.naqsha_excel_filename(
        {"mauza": "Test Mauza / East"},
        khewat_no="12",
        now=datetime(2026, 12, 4, 10, 30, 0),
    )
    assert filename == "naqsha_Test_Mauza_East_12_20261204_103000.xlsx"
    assert naqsha_export_service.naqsha_excel_filename(
        None, now=datetime(2026, 12, 4, 10, 30, 0),
    ) == "naqsha_mauza_multiple_20261204_103000.xlsx"
