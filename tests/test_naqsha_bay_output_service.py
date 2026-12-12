"""Naqsha Bay PDF/Excel output tests (NAQ-9B)."""

import re
from datetime import datetime
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.models import NaqshaLandRow, NaqshaOwnerRow, NaqshaRecord
from services import (
    naqsha_bay_service as bay,
    naqsha_bay_output_service as output,
    naqsha_font_service as fonts,
    naqsha_pdf_service as pdf,
    naqsha_service,
    settings_service,
)


@pytest.fixture
def naqsha_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'bay_output.sqlite3').as_posix()}"
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    isolated = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    for module in (naqsha_service, bay, settings_service):
        monkeypatch.setattr(module, "SessionLocal", isolated)
    try:
        yield engine
    finally:
        engine.dispose()


def _create_record(session):
    record = NaqshaRecord(
        province="Punjab",
        district="Lahore",
        tehsil="Model Town",
        qanoongoi="Qanoongoi 1",
        mauza="Test Mauza",
        khewat_no="12",
        khatoni_no="101",
        source_note="Synthetic test source",
    )
    session.add(record)
    session.flush()
    session.add(NaqshaLandRow(
        record_id=record.id,
        khewat_no="12",
        khatoni_no="101",
        square_no="5",
        killa_no="1",
        land_type="Nehri",
        area_text="8-0-0",
        area_marla=Decimal("160"),
    ))
    first = NaqshaOwnerRow(
        record_id=record.id,
        owner_name="Ali",
        relation="s/o",
        parent_name="Muhammad",
        caste="Rajput",
        share_text="1/2",
        area_text="4-0-0",
        area_marla=Decimal("80"),
        share_text_corrected="1/2",
    )
    second = NaqshaOwnerRow(
        record_id=record.id,
        owner_name="Ahmed",
        relation="s/o",
        parent_name="Bilal",
        caste="Jat",
        share_text="1/2",
        area_text="4-0-0",
        area_marla=Decimal("80"),
        share_text_corrected="1/2",
    )
    session.add_all([first, second])
    session.flush()
    ids = (record.id, first.id, second.id)
    session.commit()
    return ids


def _document(naqsha_database, *, settings=None, custom_columns=True):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, first_id, second_id = _create_record(session)

    if settings is not None:
        bay.set_bay_settings(settings)
    if custom_columns:
        manual = bay.add_bay_custom_column({
            "label_en": "Extra possession",
            "label_ur": "اضافی قبضہ",
            "source": "manual",
            "include_in_checkage": True,
            "checkage_side": "possession",
        })
    else:
        manual = None
    bay.save_bay_possessions(record_id, {
        first_id: {
            "possession_text": "3-0-0",
            "custom_values": (
                {manual["column_key"]: "10"} if manual else {}
            ),
        },
        second_id: {"possession_text": "5-0-0"},
    })
    return bay.build_bay_document(
        naqsha_service.get_naqsha_record(record_id)
    )


def test_bay_table_and_filenames_use_selected_headings(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "show_negative_sign": True,
            "heading_language": "english",
            "area_format": "marla",
        },
    )
    headers, rows, total_row = output.bay_table(document)

    assert "Difference" in headers
    assert "Extra possession" in headers
    assert rows[0][0] == "Ali"
    # Exports default to the standard K-M-F even when the screen format is
    # set to Marla; only export_area_format changes the printed unit.
    assert rows[0][headers.index("Kami (less)")] == "1-0-0"
    assert rows[0][headers.index("Difference")] == "-1-0-0"
    assert rows[0][headers.index("Extra possession")] == "10"
    assert total_row[0] == "TOTAL"
    assert len(rows[0]) == len(headers) == len(total_row)

    now = datetime(2026, 12, 6, 10, 0, 0)
    assert output.bay_pdf_filename(
        document, now=now
    ) == "bay_Test_Mauza_12_20261206_100000.pdf"
    assert output.bay_excel_filename(
        document, now=now
    ) == "bay_Test_Mauza_12_20261206_100000.xlsx"


def test_bay_kmf_area_format_in_table(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "show_negative_sign": True,
            "heading_language": "english",
            "area_format": "kmf",
        },
        custom_columns=False,
    )
    headers, rows, total_row = output.bay_table(document)

    assert rows[0][headers.index("Ownership area")] == "4-0-0"
    assert rows[0][headers.index("Possession area")] == "3-0-0"
    assert rows[0][headers.index("Kami (less)")] == "1-0-0"
    assert rows[0][headers.index("Difference")] == "-1-0-0"
    assert total_row[headers.index("Ownership area")] == "8-0-0"
    assert total_row[headers.index("Possession area")] == "8-0-0"
    assert total_row[headers.index("Kami (less)")] == "1-0-0"
    assert total_row[headers.index("Beshi (excess)")] == "1-0-0"
    assert total_row[headers.index("Difference")] == "0-0-0"


def _pdf_mediabox(payload):
    match = re.search(
        rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", payload,
    )
    assert match, "PDF is missing a MediaBox"
    return float(match.group(1)), float(match.group(2))


def test_bay_pdf_is_generated(naqsha_database):
    document = _document(naqsha_database)
    payload = output.build_bay_pdf(document)
    assert payload.startswith(b"%PDF")
    assert len(payload) > 1000


def test_bay_pdf_uses_configured_custom_page_size(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "pdf_orientation": "landscape",
            "pdf_page_size": "custom",
            "pdf_custom_width_mm": "300",
            "pdf_custom_height_mm": "200",
        },
        custom_columns=False,
    )
    expected = pdf.resolve_pdf_page_size(document["settings"])
    width, height = _pdf_mediabox(output.build_bay_pdf(document))
    assert width == pytest.approx(expected[0], abs=0.01)
    assert height == pytest.approx(expected[1], abs=0.01)
    assert width > height


def test_bay_pdf_uses_configured_standard_portrait_size(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "pdf_orientation": "portrait",
            "pdf_page_size": "LEGAL",
        },
        custom_columns=False,
    )
    expected = pdf.resolve_pdf_page_size(document["settings"])
    width, height = _pdf_mediabox(output.build_bay_pdf(document))
    assert width == pytest.approx(expected[0], abs=0.01)
    assert height == pytest.approx(expected[1], abs=0.01)
    assert height > width


def test_bay_excel_contains_rows_and_warnings(naqsha_database):
    document = _document(naqsha_database)
    document["warnings"] = ["Ali: possession is below ownership."]
    payload = output.build_bay_excel(document)
    workbook = load_workbook(BytesIO(payload))

    assert workbook.sheetnames == [
        "Bay", "Status sections", "Previous status", "Warnings", "Notes",
    ]
    sheet = workbook["Bay"]
    values = [
        cell.value
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Ali" in values
    assert "Ahmed" in values
    assert any(
        isinstance(value, str) and "Kami" in value for value in values
    )
    warning_values = [
        cell.value
        for row in workbook["Warnings"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Ali: possession is below ownership." in warning_values
    status_values = [
        cell.value
        for row in workbook["Status sections"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert any(
        isinstance(value, str) and value.startswith("A ·")
        for value in status_values
    )


def test_bay_difference_column_is_optional(naqsha_database):
    document = _document(naqsha_database, custom_columns=False)
    headers, rows, _total = output.bay_table(document)
    assert "Difference" not in headers
    assert "فرق" not in headers
    assert len(rows[0]) == len(headers)


def test_bay_export_area_unit_override(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "show_negative_sign": True,
            "heading_language": "english",
            "export_area_format": "marla",
        },
        custom_columns=False,
    )
    headers, rows, total_row = output.bay_table(document)
    assert rows[0][headers.index("Ownership area")] == "80"
    assert rows[0][headers.index("Possession area")] == "60"
    assert rows[0][headers.index("Kami (less)")] == "20"
    assert rows[0][headers.index("Difference")] == "-20"
    assert total_row[headers.index("Ownership area")] == "160"
    assert total_row[headers.index("Possession area")] == "160"

    (owner_headers, owner_rows), (land_headers, land_rows) = (
        output.bay_previous_tables(document)
    )
    assert owner_headers == [
        "Owner name", "Ownership share", "Ownership area",
    ]
    assert owner_rows[0] == ["Ali", "1/2", "80"]
    assert land_rows[0] == ["5", "1", "Nehri", "160"]


def test_bay_previous_status_can_be_hidden_from_exports(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": False,
        },
        custom_columns=False,
    )
    payload = output.build_bay_excel(document)
    workbook = load_workbook(BytesIO(payload))
    assert workbook.sheetnames == ["Bay", "Status sections", "Notes"]
    assert "Previous status" not in workbook.sheetnames

    # The PDF still generates without the previous-status section.
    pdf = output.build_bay_pdf(document)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000


def test_bay_status_sections_follow_saved_order(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "status_order": ["D", "C", "B", "A"],
        },
        custom_columns=False,
    )
    assert output.bay_visible_status_sections(document) == [
        "D", "C", "B", "A",
    ]

    payload = output.build_bay_excel(document)
    workbook = load_workbook(BytesIO(payload))
    captions = [
        cell.value
        for row in workbook["Status sections"].iter_rows()
        for cell in row
        if (
            isinstance(cell.value, str)
            and " · " in cell.value
            and cell.value[:1] in {"A", "B", "C", "D"}
        )
    ]
    assert [value[0] for value in captions] == ["D", "C", "B", "A"]


def test_bay_pdf_hidden_columns_apply_to_pdf_data_only(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "pdf_hidden_columns": {
                "main": ["relation", "parent_name"],
                "previous_owner": ["share"],
            },
        },
        custom_columns=False,
    )

    # The shared table used by the screen and Excel keeps every column.
    shared_headers, _rows, _total = output.bay_table(document)
    assert "Relation" in shared_headers
    assert "Father / husband" in shared_headers

    pdf_headers, pdf_rows, pdf_total = output.bay_pdf_main_table_data(
        document,
    )
    assert "Relation" not in pdf_headers
    assert "Father / husband" not in pdf_headers
    assert pdf_rows and len(pdf_rows[0]) == len(pdf_headers)
    assert pdf_total is not None
    assert len(pdf_total) == len(pdf_headers)

    previous_headers, previous_rows = output.bay_pdf_status_block_data(
        document, "C",
    )
    assert "Ownership share" not in previous_headers
    assert previous_rows
    assert len(previous_rows[0]) == len(previous_headers)

    assert output.build_bay_pdf(document).startswith(b"%PDF")


def test_bay_all_output_hidden_columns_hide_excel_and_pdf(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "hidden_columns": {
                "main": ["relation"],
                "previous_owner": ["share"],
            },
            "pdf_hidden_columns": {"main": ["parent_name"]},
        },
        custom_columns=False,
    )

    # The shared table used by the editable rows keeps every column.
    shared_headers, _rows, _total = output.bay_table(document)
    assert "Relation" in shared_headers
    assert "Father / husband" in shared_headers

    # The PDF hides the union of the all-output and PDF-only selections.
    pdf_headers, _pdf_rows, _pdf_total = output.bay_pdf_main_table_data(
        document,
    )
    assert "Relation" not in pdf_headers
    assert "Father / husband" not in pdf_headers
    assert "Owner name" in pdf_headers

    workbook = load_workbook(BytesIO(output.build_bay_excel(document)))
    main_values = [
        cell.value
        for row in workbook["Bay"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Relation" not in main_values
    # The PDF-only choice must not remove an Excel column.
    assert "Father / husband" in main_values

    previous_values = [
        cell.value
        for row in workbook["Previous status"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Ownership share" not in previous_values
    assert "Owner name" in previous_values

    status_values = [
        cell.value
        for row in workbook["Status sections"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    # Section A keeps the share because only the previous-owner group was
    # hidden; section C loses it.
    assert status_values.count("Ownership share") == 1
    assert "Owner name" in status_values


def test_bay_hidden_columns_survive_settings_round_trip(naqsha_database):
    bay.set_bay_settings({
        "hidden_columns": {"main": ["caste"], "previous_land": ["land_type"]},
    })
    saved = bay.get_bay_settings()
    assert saved["hidden_columns"] == {
        "main": ["caste"],
        "previous_land": ["land_type"],
    }
    assert saved["pdf_hidden_columns"] == {}


def test_bay_custom_top_heading_and_visibility(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "pdf_title": "Office Bay Copy",
            "pdf_show_title": True,
        },
        custom_columns=False,
    )
    assert document["title"] == "Office Bay Copy"
    assert output.build_bay_pdf(document).startswith(b"%PDF")

    # Hiding the heading keeps the rest of the PDF intact.
    hidden = dict(document)
    hidden["settings"] = {**document["settings"], "pdf_show_title": False}
    assert output.build_bay_pdf(hidden).startswith(b"%PDF")
    assert output._pdf_show_title(hidden) is False


def test_bay_pdf_header_details_hide_and_override(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "pdf_show_location": False,
            "pdf_show_generated": False,
            "pdf_show_summary": True,
            "pdf_show_source": True,
            "pdf_show_disclaimer": False,
            "pdf_source_text": "Manual source",
            "pdf_note_text": "Manual note",
        },
        custom_columns=False,
    )
    lines = pdf.build_pdf_header_lines(
        document["settings"],
        location=output._location_text(document),
        generated=output._display_datetime(
            document.get("generated_at")
        ),
        summary=output._summary_text(document),
        note=output._text(document.get("note")).strip(),
        source=output._text(document.get("source_note")).strip(),
        disclaimer=output.BAY_EXPORT_DISCLAIMER,
    )
    assert lines[0] == output._summary_text(document)
    assert "Note: Manual note" in lines
    assert "Source: Manual source" in lines
    assert output.BAY_EXPORT_DISCLAIMER not in lines
    assert all(not line.startswith("Generated:") for line in lines)
    assert all(not line.startswith("Khewat ") for line in lines)
    assert output.build_bay_pdf(document).startswith(b"%PDF")


def test_print_bay_pdf_forwards_to_shared_printer(monkeypatch):
    captured = []

    def fake_print(payload, job_name="naqsha"):
        captured.append((payload, job_name))
        return "bay.pdf"

    monkeypatch.setattr(output, "print_naqsha_pdf", fake_print)
    assert output.print_bay_pdf(b"%PDF-bay") == "bay.pdf"
    assert captured == [(b"%PDF-bay", "naqsha_bay")]


def test_bay_pdf_applies_saved_font_files_and_sizes(naqsha_database):
    keys = ("arial.ttf", "calibri.ttf", "tahoma.ttf")
    if not all(fonts.font_status(key)["urdu"] for key in keys):
        pytest.skip("The Windows Urdu-capable test fonts are not installed")

    document = _document(naqsha_database, settings={
        "pdf_heading_font": "arial.ttf",
        "pdf_heading_size": "22",
        "pdf_table_heading_font": "calibri.ttf",
        "pdf_table_heading_size": "7",
        "pdf_body_font": "tahoma.ttf",
        "pdf_body_size": "9",
        "pdf_footer_font": "arial.ttf",
        "pdf_footer_size": "8",
    })
    assert document["settings"]["pdf_body_font"] == "tahoma.ttf"
    assert document["settings"]["pdf_body_size"] == "9"

    payload = output.build_bay_pdf(document)
    assert payload.startswith(b"%PDF")
    # Embedded subset font names confirm each role reached reportlab. The
    # generated PDF is compressed, so search the raw font dictionaries only.
    assert b"Arial" in payload
    assert b"Calibri" in payload
    assert b"Tahoma" in payload
