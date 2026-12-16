"""Naqsha Jeem PDF/Excel output tests (NAQ-9C)."""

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
    naqsha_font_service as fonts,
    naqsha_jeem_output_service as output,
    naqsha_jeem_service as jeem,
    naqsha_pdf_service as pdf,
    naqsha_service,
    settings_service,
)


@pytest.fixture
def naqsha_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'jeem_output.sqlite3').as_posix()}"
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
    for module in (naqsha_service, jeem, settings_service):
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
    land = NaqshaLandRow(
        record_id=record.id,
        khewat_no="12",
        khatoni_no="101",
        square_no="5",
        killa_no="1",
        land_type="Nehri",
        area_text="8-0-0",
        area_marla=Decimal("160"),
    )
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
    session.add_all([land, first, second])
    session.flush()
    ids = (record.id, land.id, first.id, second.id)
    session.commit()
    return ids


def _valid_plan(land_id, first_id, second_id):
    return {
        "note": "first plan",
        "wandas": [
            {
                "wanda_no": "1",
                "name": "Wanda one",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "4-0-0"},
                ],
                "land_parts": [
                    {
                        "land_row_id": land_id,
                        "part_label": "1/1",
                        "area_text": "4-0-0",
                    },
                ],
            },
            {
                "wanda_no": "2",
                "name": "Wanda two",
                "owners": [
                    {"owner_row_id": second_id, "ownership_text": "4-0-0"},
                ],
                "land_parts": [
                    {
                        "land_row_id": land_id,
                        "part_label": "1/2",
                        "area_text": "4-0-0",
                    },
                ],
            },
        ],
    }


def _document(naqsha_database, *, settings=None, mismatch=False):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    if settings is not None:
        jeem.set_jeem_settings(settings)
    plan_data = _valid_plan(land_id, first_id, second_id)
    if mismatch:
        plan_data["wandas"][1]["owners"][0]["ownership_text"] = "3-0-0"
    plan = jeem.save_jeem_plan(record_id, plan_data)
    record = naqsha_service.get_naqsha_record(record_id)
    return jeem.build_jeem_document(record, plan)


def test_jeem_tables_and_filenames_use_selected_headings(naqsha_database):
    document = _document(
        naqsha_database,
        settings={"heading_language": "english"},
    )
    first_wanda = document["wandas"][0]
    headers, rows, total_row = output.jeem_owner_table(
        document, first_wanda,
    )
    assert headers == ["Owner name", "Share", "Ownership area"]
    assert rows == [["Ali", "1/1", "4-0-0"]]
    assert total_row[0] == "Wanda ownership total"
    assert total_row[-1] == "4-0-0"

    land_headers, land_rows, land_total = output.jeem_land_table(
        document, first_wanda,
    )
    assert land_headers == [
        "Square no.", "Killa no.", "Part", "Land type", "Land area",
    ]
    assert land_rows == [["5", "1", "1/1", "Nehri", "4-0-0"]]
    assert land_total[-1] == "4-0-0"

    summary_headers, summary_rows = output.jeem_wanda_summary_table(
        document,
    )
    assert summary_headers[0] == "Wanda no."
    assert summary_rows[0][0] == "1"
    assert summary_rows[0][-1] == "Valid"

    now = datetime(2026, 12, 6, 10, 0, 0)
    assert output.jeem_pdf_filename(
        document, now=now
    ) == "jeem_Test_Mauza_12_20261206_100000.pdf"
    assert output.jeem_excel_filename(
        document, now=now
    ) == "jeem_Test_Mauza_12_20261206_100000.xlsx"


def _pdf_mediabox(payload):
    match = re.search(
        rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", payload,
    )
    assert match, "PDF is missing a MediaBox"
    return float(match.group(1)), float(match.group(2))


def test_jeem_pdf_is_generated(naqsha_database):
    document = _document(naqsha_database)
    payload = output.build_jeem_pdf(document)
    assert payload.startswith(b"%PDF")
    assert len(payload) > 1000


def test_jeem_pdf_uses_configured_custom_page_size(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "pdf_orientation": "portrait",
            "pdf_page_size": "custom",
            "pdf_custom_width_mm": "200",
            "pdf_custom_height_mm": "300",
        },
    )
    expected = pdf.resolve_pdf_page_size(document["settings"])
    width, height = _pdf_mediabox(output.build_jeem_pdf(document))
    assert width == pytest.approx(expected[0], abs=0.01)
    assert height == pytest.approx(expected[1], abs=0.01)
    assert height > width


def test_jeem_pdf_uses_configured_standard_landscape_size(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "pdf_orientation": "landscape",
            "pdf_page_size": "LEGAL",
        },
    )
    expected = pdf.resolve_pdf_page_size(document["settings"])
    width, height = _pdf_mediabox(output.build_jeem_pdf(document))
    assert width == pytest.approx(expected[0], abs=0.01)
    assert height == pytest.approx(expected[1], abs=0.01)
    assert width > height


def test_jeem_excel_contains_wandas_and_issues(naqsha_database):
    document = _document(
        naqsha_database, mismatch=True,
        settings={"heading_language": "english"},
    )
    payload = output.build_jeem_excel(document)
    workbook = load_workbook(BytesIO(payload))

    assert workbook.sheetnames == [
        "Jeem", "Status sections", "Previous status", "Issues", "Notes",
    ]
    sheet = workbook["Jeem"]
    values = [
        cell.value
        for row in sheet.iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Ali" in values
    assert "Ahmed" in values
    assert any(
        isinstance(value, str) and "Wanda no. 1" in value for value in values
    )
    assert any(
        isinstance(value, str) and "1/2" in value for value in values
    )

    issue_values = [
        cell.value
        for row in workbook["Issues"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert any(
        isinstance(value, str) and "do not match" in value
        for value in issue_values
    )


def test_jeem_excel_omits_issue_sheet_when_clean(naqsha_database):
    document = _document(naqsha_database)
    payload = output.build_jeem_excel(document)
    workbook = load_workbook(BytesIO(payload))
    assert workbook.sheetnames == [
        "Jeem", "Status sections", "Previous status", "Notes",
    ]
    assert document["checkage_ok"] is True


def test_jeem_export_area_unit_override(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "export_area_format": "marla",
        },
    )
    first_wanda = document["wandas"][0]
    headers, rows, total_row = output.jeem_owner_table(
        document, first_wanda,
    )
    assert headers == ["Owner name", "Share", "Ownership area"]
    assert rows == [["Ali", "1/1", "80"]]
    assert total_row[-1] == "80"

    land_headers, land_rows, land_total = output.jeem_land_table(
        document, first_wanda,
    )
    assert land_rows == [["5", "1", "1/1", "Nehri", "80"]]
    assert land_total[-1] == "80"

    (owner_headers, owner_rows), (previous_land_headers, land_rows) = (
        output.jeem_previous_tables(document)
    )
    assert owner_headers == ["Owner name", "Share", "Ownership area"]
    assert owner_rows[0] == ["Ali", "1/2", "80"]
    assert previous_land_headers[-1] == "Land area"
    assert land_rows[0] == ["5", "1", "Nehri", "160"]


def test_jeem_previous_status_can_be_hidden_from_exports(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": False,
        },
    )
    payload = output.build_jeem_excel(document)
    workbook = load_workbook(BytesIO(payload))
    assert workbook.sheetnames == ["Jeem", "Status sections", "Notes"]
    assert "Previous status" not in workbook.sheetnames

    pdf = output.build_jeem_pdf(document)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000


def test_jeem_status_sections_follow_saved_order(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "status_order": ["D", "C", "B", "A"],
        },
    )
    assert output.jeem_visible_status_sections(document) == [
        "D", "C", "B", "A",
    ]

    payload = output.build_jeem_excel(document)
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


def test_jeem_pdf_hidden_columns_apply_to_pdf_data_only(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "pdf_hidden_columns": {
                "current_owner": ["share"],
                "current_land": ["land_type"],
                "previous_owner": ["share"],
                "wanda_summary": ["wanda_name"],
            },
        },
    )
    first_wanda = document["wandas"][0]

    # Shared builders (screen/Excel) keep every column.
    shared_headers, _rows, _total = output.jeem_owner_table(
        document, first_wanda,
    )
    assert shared_headers == ["Owner name", "Share", "Ownership area"]

    pdf_headers, pdf_rows, pdf_total = output.jeem_pdf_owner_table_data(
        document, first_wanda,
    )
    assert pdf_headers == ["Owner name", "Ownership area"]
    assert pdf_rows == [["Ali", "4-0-0"]]
    assert pdf_total is not None
    assert len(pdf_total) == len(pdf_headers)

    land_headers, land_rows, land_total = output.jeem_pdf_land_table_data(
        document, first_wanda,
    )
    assert "Land type" not in land_headers
    assert land_rows and len(land_rows[0]) == len(land_headers)
    assert land_total is not None
    assert len(land_total) == len(land_headers)

    previous_headers, previous_rows = output.jeem_pdf_status_block_data(
        document, "C",
    )
    assert "Share" not in previous_headers
    assert previous_rows
    assert len(previous_rows[0]) == len(previous_headers)

    summary_headers, summary_rows = output.jeem_pdf_summary_table_data(
        document,
    )
    assert "Wanda name" not in summary_headers
    assert summary_rows and len(summary_rows[0]) == len(summary_headers)

    assert output.build_jeem_pdf(document).startswith(b"%PDF")


def test_jeem_all_output_hidden_columns_hide_excel_and_pdf(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "show_current_land": True,
            "hidden_columns": {
                "current_owner": ["share"],
                "previous_owner": ["share"],
                "wanda_summary": ["wanda_name"],
            },
            "pdf_hidden_columns": {"current_land": ["land_type"]},
        },
    )
    first_wanda = document["wandas"][0]

    # Shared builders (screen/editable rows) keep every column.
    shared_headers, _rows, _total = output.jeem_owner_table(
        document, first_wanda,
    )
    assert shared_headers == ["Owner name", "Share", "Ownership area"]

    pdf_headers, _pdf_rows, _pdf_total = output.jeem_pdf_owner_table_data(
        document, first_wanda,
    )
    assert "Share" not in pdf_headers
    land_headers, _land_rows, _land_total = output.jeem_pdf_land_table_data(
        document, first_wanda,
    )
    assert "Land type" not in land_headers

    workbook = load_workbook(BytesIO(output.build_jeem_excel(document)))
    main_values = [
        cell.value
        for row in workbook["Jeem"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Share" not in main_values
    assert "Owner name" in main_values
    assert "Wanda name" not in main_values
    # The PDF-only land-type choice must not remove an Excel column.
    assert "Land type" in main_values

    previous_values = [
        cell.value
        for row in workbook["Previous status"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Share" not in previous_values
    assert "Owner name" in previous_values

    status_values = [
        cell.value
        for row in workbook["Status sections"].iter_rows()
        for cell in row
        if cell.value is not None
    ]
    assert "Share" not in status_values
    assert "Owner name" in status_values


def test_jeem_hidden_columns_survive_settings_round_trip(naqsha_database):
    jeem.set_jeem_settings({
        "hidden_columns": {
            "current_land": ["part_label"],
            "wanda_summary": ["difference"],
        },
    })
    saved = jeem.get_jeem_settings()
    assert saved["hidden_columns"] == {
        "current_land": ["part_label"],
        "wanda_summary": ["difference"],
    }
    assert saved["pdf_hidden_columns"] == {}


def test_jeem_custom_top_heading_and_visibility(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "pdf_title": "Office Jeem Copy",
            "pdf_show_title": True,
        },
    )
    assert document["title"] == "Office Jeem Copy"
    assert output.build_jeem_pdf(document).startswith(b"%PDF")

    # Hiding the heading keeps the rest of the PDF intact.
    hidden = dict(document)
    hidden["settings"] = {**document["settings"], "pdf_show_title": False}
    assert output.build_jeem_pdf(hidden).startswith(b"%PDF")
    assert output._pdf_show_title(hidden) is False


def test_jeem_pdf_header_details_hide_and_override(naqsha_database):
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
    )
    lines = pdf.build_pdf_header_lines(
        document["settings"],
        location=output._location_text(document),
        generated=output._display_datetime(
            document.get("generated_at")
        ),
        summary=output._summary_text(document),
        note=output._text(document.get("note")).strip(),
        source=output._text(
            (document.get("location") or {}).get("source_note")
        ).strip(),
        disclaimer=output.JEEM_EXPORT_DISCLAIMER,
    )
    assert lines[0] == output._summary_text(document)
    assert "Note: Manual note" in lines
    assert "Source: Manual source" in lines
    assert output.JEEM_EXPORT_DISCLAIMER not in lines
    assert all(not line.startswith("Generated:") for line in lines)
    assert all(not line.startswith("Khewat ") for line in lines)
    assert output.build_jeem_pdf(document).startswith(b"%PDF")


def test_print_jeem_pdf_forwards_to_shared_printer(monkeypatch):
    captured = []

    def fake_print(payload, job_name="naqsha"):
        captured.append((payload, job_name))
        return "jeem.pdf"

    monkeypatch.setattr(output, "print_naqsha_pdf", fake_print)
    assert output.print_jeem_pdf(b"%PDF-jeem") == "jeem.pdf"
    assert captured == [(b"%PDF-jeem", "naqsha_jeem")]


def test_jeem_grouped_layout_prints_previous_block_then_each_wanda(
    naqsha_database,
):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "pdf_section_layout": "grouped",
        },
    )
    entries = output.jeem_grouped_layout_entries(document)
    captions = [
        entry["text"] for entry in entries if entry["kind"] == "caption"
    ]

    # Section 1 is always the previous block, printed only once.
    assert captions[:3] == [
        "Previous status", "Previous owners", "Previous land details",
    ]
    assert captions.count("Previous status") == 1
    assert captions.count("Previous owners") == 1
    assert captions.count("Previous land details") == 1

    current_index = captions.index("Current status")
    assert current_index == 3

    first_index = captions.index("Wanda no. 1 — Wanda one")
    second_index = captions.index("Wanda no. 2 — Wanda two")
    assert first_index < second_index
    assert captions[first_index + 1:first_index + 3] == [
        "Owners", "Assigned land",
    ]
    assert captions[second_index + 1:second_index + 3] == [
        "Owners", "Assigned land",
    ]

    tables = [entry for entry in entries if entry["kind"] == "table"]
    assert [table["wanda_no"] for table in tables] == [
        "", "", "1", "1", "2", "2",
    ]
    assert tables[0]["headers"] == [
        "Owner name", "Share", "Ownership area",
    ]
    assert tables[1]["headers"] == [
        "Square no.", "Killa no.", "Land type", "Land area",
    ]
    assert tables[2]["headers"] == [
        "Owner name", "Share", "Ownership area",
    ]
    assert tables[3]["headers"] == [
        "Square no.", "Killa no.", "Part", "Land type", "Land area",
    ]
    assert tables[2]["total_row"][0] == "Wanda ownership total"
    assert tables[3]["total_row"][-1] == "4-0-0"

    # Each Wanda ends with its own difference/checkage note.
    notes = [entry for entry in entries if entry["kind"] == "note"]
    assert [note["wanda_no"] for note in notes] == ["1", "2"]
    assert all("Checkage" in note["text"] for note in notes)

    assert output.build_jeem_pdf(document).startswith(b"%PDF")


def test_jeem_grouped_layout_respects_hidden_columns(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "english",
            "show_previous_status": True,
            "pdf_section_layout": "grouped",
            "pdf_hidden_columns": {
                "previous_owner": ["share"],
                "current_owner": ["share"],
            },
        },
    )
    tables = [
        entry for entry in output.jeem_grouped_layout_entries(document)
        if entry["kind"] == "table"
    ]
    assert tables[0]["headers"] == ["Owner name", "Ownership area"]
    assert tables[2]["headers"] == ["Owner name", "Ownership area"]
    assert all("Share" not in table["headers"] for table in tables)
    assert output.build_jeem_pdf(document).startswith(b"%PDF")


def test_jeem_pdf_direction_resolution_and_grouped_build(naqsha_database):
    document = _document(
        naqsha_database,
        settings={
            "heading_language": "urdu",
            "pdf_section_layout": "grouped",
        },
    )
    # v0.2.84 Stage A: default direction is LTR (even for Urdu headings).
    assert output._pdf_rtl(document) is False

    # Explicit auto preserves the old heading-language behavior.
    auto_urdu = dict(document)
    auto_urdu["settings"] = {**document["settings"], "pdf_direction": "auto"}
    assert output._pdf_rtl(auto_urdu) is True

    english = dict(document)
    english["settings"] = {
        **document["settings"], "heading_language": "english",
    }
    assert output._pdf_rtl(english) is False

    forced_ltr = dict(document)
    forced_ltr["settings"] = {**document["settings"], "pdf_direction": "ltr"}
    assert output._pdf_rtl(forced_ltr) is False

    forced_rtl = dict(english)
    forced_rtl["settings"] = {**english["settings"], "pdf_direction": "rtl"}
    assert output._pdf_rtl(forced_rtl) is True

    both = dict(document)
    both["settings"] = {
        **document["settings"], "heading_language": "both", "pdf_direction": "auto",
    }
    assert output._pdf_rtl(both) is True

    assert output.build_jeem_pdf(document).startswith(b"%PDF")


def test_jeem_grouped_layout_is_default_and_classic_still_outputs(
    naqsha_database,
):
    document = _document(naqsha_database)
    assert document["settings"]["pdf_section_layout"] == "grouped"
    assert output.build_jeem_pdf(document).startswith(b"%PDF")

    classic = dict(document)
    classic["settings"] = {
        **document["settings"], "pdf_section_layout": "classic",
    }
    assert output.build_jeem_pdf(classic).startswith(b"%PDF")


def test_jeem_new_export_mode_builds_side_by_side_pdf_and_excel(naqsha_database):
    document = _document(
        naqsha_database,
        settings={"pdf_export_mode": "new", "pdf_direction": "ltr"},
    )
    pdf_bytes = output.build_jeem_pdf(document)
    assert pdf_bytes.startswith(b"%PDF")

    workbook = load_workbook(BytesIO(output.build_jeem_excel(document)))
    sheet = workbook["Jeem"]
    left_texts = []
    right_texts = []
    for row in sheet.iter_rows():
        for cell in row:
            if not cell.value:
                continue
            text = str(cell.value)
            if cell.column <= 4:
                left_texts.append(text)
            if cell.column >= 7:
                right_texts.append(text)
    # Left side has previous/owner/land context; right side has wanda blocks.
    assert any("Ali" in t for t in left_texts)
    assert any("Ali" in t for t in right_texts)
    # Right side includes wanda totals/checkage content.
    assert any(s in t for t in right_texts for s in ("0", "Barabar", "Kami", "Beshi", "Missing"))

    # RTL mode also builds (same document, direction overridden).
    rtl_doc = dict(document)
    rtl_doc["settings"] = {**(document.get("settings") or {}), "pdf_direction": "rtl", "pdf_export_mode": "new"}
    assert output.build_jeem_pdf(rtl_doc).startswith(b"%PDF")
    wb_rtl = load_workbook(BytesIO(output.build_jeem_excel(rtl_doc)))
    assert "Jeem" in wb_rtl.sheetnames


def test_jeem_pdf_applies_saved_font_files_and_sizes(naqsha_database):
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

    payload = output.build_jeem_pdf(document)
    assert payload.startswith(b"%PDF")
    assert b"Arial" in payload
    assert b"Calibri" in payload
    assert b"Tahoma" in payload
