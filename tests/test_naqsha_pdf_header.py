"""Shared PDF header-detail tests (v0.2.74)."""

from services import naqsha_pdf_service as pdf


def test_normalize_pdf_header_settings_defaults():
    assert pdf.normalize_pdf_header_settings(None) == {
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
    assert pdf.DEFAULT_PDF_HEADER_SETTINGS["pdf_show_summary"] is True


def test_normalize_pdf_header_settings_coerces_and_trims():
    saved = pdf.normalize_pdf_header_settings({
        "pdf_show_location": "off",
        "pdf_show_generated": "no",
        "pdf_show_summary": "0",
        "pdf_show_source": "yes",
        "pdf_show_disclaimer": "on",
        "pdf_show_note": "0",
        "pdf_source_text": "  Punjab Zameen  ",
        "pdf_disclaimer_text": "  Custom note  ",
        "pdf_note_text": 123,
    })
    assert saved["pdf_show_location"] is False
    assert saved["pdf_show_generated"] is False
    assert saved["pdf_show_summary"] is False
    assert saved["pdf_show_source"] is True
    assert saved["pdf_show_disclaimer"] is True
    assert saved["pdf_show_note"] is False
    assert saved["pdf_source_text"] == "Punjab Zameen"
    assert saved["pdf_disclaimer_text"] == "Custom note"
    assert saved["pdf_note_text"] == "123"


def test_normalize_pdf_header_text_caps_length():
    assert pdf.normalize_pdf_header_text(None) == ""
    assert len(pdf.normalize_pdf_header_text("x" * 5000)) == (
        pdf.MAX_PDF_HEADER_TEXT_LENGTH
    )


def test_build_pdf_header_lines_default_order():
    lines = pdf.build_pdf_header_lines(
        {},
        location="Khewat 959 · Sheikhupura",
        generated="2026-12-07 21:13",
        summary="All-wanda ownership: 25-1-0 · Checkage: all checks passed",
        note="Office note",
        source="Punjab Zameen",
        disclaimer="Application-generated form.",
    )
    assert lines == [
        "Khewat 959 · Sheikhupura",
        "Generated: 2026-12-07 21:13",
        "All-wanda ownership: 25-1-0 · Checkage: all checks passed",
        "Note: Office note",
        "Source: Punjab Zameen",
        "Application-generated form.",
    ]


def test_build_pdf_header_lines_skips_empty_values():
    assert pdf.build_pdf_header_lines(None) == []
    assert pdf.build_pdf_header_lines(
        {}, location="   ", generated="", summary="", source="",
    ) == []


def test_build_pdf_header_lines_respects_each_toggle():
    raw = {
        "pdf_show_location": False,
        "pdf_show_generated": False,
        "pdf_show_summary": False,
        "pdf_show_source": False,
        "pdf_show_disclaimer": False,
        "pdf_show_note": False,
    }
    assert pdf.build_pdf_header_lines(
        raw,
        location="Location",
        generated="Time",
        summary="Summary",
        note="Note",
        source="Source",
        disclaimer="Disclaimer",
    ) == []


def test_build_pdf_header_lines_overrides_and_keeps_summary_computed():
    lines = pdf.build_pdf_header_lines(
        {
            "pdf_source_text": "Manual source",
            "pdf_note_text": "Manual note",
            "pdf_disclaimer_text": "Manual disclaimer",
        },
        location="Location",
        generated="Time",
        summary="Computed summary",
        note="Saved note",
        source="Saved source",
        disclaimer="Built-in disclaimer",
    )
    assert lines == [
        "Location",
        "Generated: Time",
        "Computed summary",
        "Note: Manual note",
        "Source: Manual source",
        "Manual disclaimer",
    ]
    # An empty override falls back to the supplied default text.
    assert pdf.build_pdf_header_lines(
        {"pdf_source_text": "   "}, source="Saved source",
    ) == ["Source: Saved source"]


def test_bay_and_jeem_settings_store_header_options():
    from services import naqsha_bay_service as bay
    from services import naqsha_jeem_service as jeem

    for normalise in (
        bay.normalize_bay_settings, jeem.normalize_jeem_settings,
    ):
        defaults = normalise({})
        for key, value in pdf.DEFAULT_PDF_HEADER_SETTINGS.items():
            assert defaults[key] == value

        saved = normalise({
            "pdf_show_generated": "off",
            "pdf_show_disclaimer": "no",
            "pdf_source_text": "  Office source  ",
            "pdf_note_text": "  Office note  ",
            "pdf_disclaimer_text": "  Office disclaimer  ",
        })
        assert saved["pdf_show_generated"] is False
        assert saved["pdf_show_disclaimer"] is False
        assert saved["pdf_show_location"] is True
        assert saved["pdf_source_text"] == "Office source"
        assert saved["pdf_note_text"] == "Office note"
        assert saved["pdf_disclaimer_text"] == "Office disclaimer"
