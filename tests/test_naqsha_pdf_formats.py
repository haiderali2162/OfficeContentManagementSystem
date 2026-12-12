"""Saved PDF format-preset tests (v0.2.79)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base
from services import naqsha_bay_service as bay
from services import naqsha_jeem_service as jeem
from services import naqsha_pdf_service as pdf
from services import settings_service


@pytest.fixture
def settings_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'pdf_formats.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(settings_service, "SessionLocal", isolated)
    try:
        yield isolated
    finally:
        engine.dispose()


def _bay_settings():
    return bay.normalize_bay_settings({
        "pdf_page_size": "LEGAL",
        "pdf_orientation": "portrait",
        "pdf_title": "Office Bay",
        "pdf_show_title": False,
        "pdf_show_summary": False,
        "pdf_source_text": "Custom source",
        "pdf_heading_font": "NotoNaskhArabic-Regular.ttf",
        "pdf_heading_size": "18",
        "pdf_hidden_columns": {"main": ["possession_area"]},
        "hidden_columns": {"main": ["kami"]},
        "status_layout": "board",
        "status_order": ["A", "B", "C", "D"],
        "show_current_land": True,
        "show_previous_status": False,
        # General form settings must never be captured.
        "heading_language": "english",
        "export_area_format": "marla",
    })


def _jeem_settings():
    return jeem.normalize_jeem_settings({
        "pdf_section_layout": "classic",
        "pdf_direction": "rtl",
        "pdf_body_size": "9",
        "heading_language": "english",
    })


def test_pdf_format_keys_are_form_specific():
    base = set(pdf.PDF_FORMAT_KEYS_BASE)
    bay_keys = set(pdf.pdf_format_keys("bay"))
    jeem_keys = set(pdf.pdf_format_keys("jeem"))

    assert bay_keys == base
    assert jeem_keys == base | set(pdf.PDF_FORMAT_KEYS_JEEM)
    assert "heading_language" not in base
    assert "export_area_format" not in base
    assert "pdf_section_layout" not in bay_keys
    assert "pdf_section_layout" in jeem_keys


def test_pdf_format_keys_reject_unknown_form():
    with pytest.raises(ValueError):
        pdf.pdf_format_keys("alif")
    with pytest.raises(ValueError):
        pdf.get_pdf_formats("alif")


def test_pdf_format_snapshot_copies_only_captured_keys():
    settings = _bay_settings()
    snapshot = pdf.pdf_format_snapshot(settings, "bay")

    assert snapshot["pdf_page_size"] == "LEGAL"
    assert snapshot["status_layout"] == "board"
    assert snapshot["status_rows"] == settings["status_rows"]
    assert "heading_language" not in snapshot
    assert "export_area_format" not in snapshot
    assert "headings" not in snapshot

    # Nested values are deep-copied, not aliased to the source settings.
    snapshot["pdf_hidden_columns"]["main"].append("difference")
    assert "difference" not in settings["pdf_hidden_columns"]["main"]


def test_pdf_format_snapshot_skips_absent_status_rows():
    settings = bay.normalize_bay_settings({"status_layout": "row"})
    snapshot = pdf.pdf_format_snapshot(settings, "bay")
    assert snapshot["status_layout"] == "row"
    assert "status_rows" not in snapshot


def test_normalize_pdf_formats_drops_invalid_and_duplicate_names():
    normalized = pdf.normalize_pdf_formats([
        None,
        {"name": ""},
        {"name": "A", "values": {"pdf_page_size": "LEGAL"}},
        {"name": "a", "values": {"pdf_page_size": "A3"}},
        {"name": "B", "values": {}},
        {"name": "C", "values": {"pdf_page_size": "A3", "nonsense": 1}},
    ], "bay")

    assert [item["name"] for item in normalized] == ["A", "C"]
    assert normalized[0]["values"] == {"pdf_page_size": "LEGAL"}
    # Unknown keys are not stored.
    assert normalized[1]["values"] == {"pdf_page_size": "A3"}


def test_normalize_pdf_formats_caps_name_length_and_count():
    long_name = "x" * 500
    normalized = pdf.normalize_pdf_formats(
        [{"name": long_name, "values": {"pdf_page_size": "A4"}}],
        "bay",
    )
    assert len(normalized[0]["name"]) == pdf.MAX_PDF_FORMAT_NAME_LENGTH

    many = [
        {
            "name": f"Format {index}",
            "values": {"pdf_page_size": "A4"},
        }
        for index in range(pdf.MAX_PDF_FORMAT_COUNT + 5)
    ]
    assert len(pdf.normalize_pdf_formats(many, "bay")) == (
        pdf.MAX_PDF_FORMAT_COUNT
    )


def test_save_get_replace_and_delete_pdf_format(settings_database):
    settings = _bay_settings()
    saved = pdf.save_pdf_format("bay", "  Office A  ", settings)

    assert len(saved) == 1
    assert saved[0]["name"] == "Office A"
    assert saved[0]["values"]["pdf_page_size"] == "LEGAL"
    assert pdf.get_pdf_formats("bay") == saved

    # Same name with different case replaces the stored values.
    saved = pdf.save_pdf_format(
        "bay", "office a", bay.normalize_bay_settings({"pdf_title": "Second"}),
    )
    assert len(saved) == 1
    assert saved[0]["values"]["pdf_title"] == "Second"

    assert pdf.delete_pdf_format("bay", "OFFICE A") == []
    assert pdf.get_pdf_formats("bay") == []


def test_save_pdf_format_requires_a_name_and_settings(settings_database):
    with pytest.raises(ValueError):
        pdf.save_pdf_format("bay", "   ", _bay_settings())
    with pytest.raises(ValueError):
        pdf.save_pdf_format("bay", "Empty", {})


def test_pdf_formats_are_stored_per_form(settings_database):
    pdf.save_pdf_format("bay", "Bay setup", _bay_settings())
    pdf.save_pdf_format("jeem", "Jeem setup", _jeem_settings())

    bay_names = [item["name"] for item in pdf.get_pdf_formats("bay")]
    jeem_names = [item["name"] for item in pdf.get_pdf_formats("jeem")]
    assert bay_names == ["Bay setup"]
    assert jeem_names == ["Jeem setup"]


def test_apply_pdf_format_preserves_general_form_settings():
    current = bay.normalize_bay_settings({
        "heading_language": "english",
        "export_area_format": "marla",
        "pdf_page_size": "A4",
        "pdf_title": "Current",
    })
    preset = {
        "name": "Legal",
        "values": {
            "pdf_page_size": "LEGAL",
            "pdf_title": "Preset",
            "pdf_section_layout": "classic",  # Jeem-only key, ignored.
        },
    }

    merged = pdf.apply_pdf_format(preset, current, "bay")
    assert merged["pdf_page_size"] == "LEGAL"
    assert merged["pdf_title"] == "Preset"
    assert merged["heading_language"] == "english"
    assert merged["export_area_format"] == "marla"
    assert "pdf_section_layout" not in merged

    # The merged map feeds the existing form normalizer safely.
    normalized = bay.normalize_bay_settings(merged)
    assert normalized["pdf_page_size"] == "LEGAL"
    assert normalized["pdf_title"] == "Preset"
    assert normalized["heading_language"] == "english"


def test_apply_pdf_format_tolerates_bad_input():
    current = bay.normalize_bay_settings({})
    assert pdf.apply_pdf_format(None, current, "bay") == current
    assert pdf.apply_pdf_format({"values": "nope"}, current, "bay") == current


def test_apply_row_preset_drops_stale_board_rows():
    board = bay.normalize_bay_settings({
        "status_layout": "board",
        "status_order": ["A", "B", "C", "D"],
    })
    assert "status_rows" in board
    row_settings = bay.normalize_bay_settings({"status_layout": "row"})
    row_preset = {
        "name": "Row layout",
        "values": pdf.pdf_format_snapshot(row_settings, "bay"),
    }
    assert "status_rows" not in row_preset["values"]

    merged = pdf.apply_pdf_format(row_preset, board, "bay")
    normalized = bay.normalize_bay_settings(merged)
    assert normalized["status_layout"] == "row"
    assert "status_rows" not in normalized


def test_round_trip_through_jeem_normalizer_keeps_arrangement():
    settings = _jeem_settings()
    snapshot = pdf.pdf_format_snapshot(settings, "jeem")
    assert snapshot["pdf_section_layout"] == "classic"
    assert snapshot["pdf_direction"] == "rtl"
    assert "heading_language" not in snapshot

    merged = pdf.apply_pdf_format(
        {"name": "Classic", "values": snapshot},
        jeem.normalize_jeem_settings({}),
        "jeem",
    )
    normalized = jeem.normalize_jeem_settings(merged)
    assert normalized["pdf_section_layout"] == "classic"
    assert normalized["pdf_direction"] == "rtl"
