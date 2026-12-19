"""Naqsha PDF font settings and system font discovery tests (v0.2.77)."""

from decimal import Decimal
from pathlib import Path

import pytest
import reportlab

from services import naqsha_bay_service as bay
from services import naqsha_font_service as fonts
from services import naqsha_jeem_service as jeem


@pytest.fixture(autouse=True)
def _clear_font_cache():
    fonts.reset_font_cache()
    yield
    fonts.reset_font_cache()


def _real_truetype_font() -> Path:
    return Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"


def test_default_font_settings_preserve_existing_sizes():
    settings = fonts.normalize_pdf_font_settings({})
    assert settings == fonts.DEFAULT_PDF_FONT_SETTINGS
    assert settings["pdf_heading_size"] == "15"
    assert settings["pdf_table_heading_size"] == "6.1"
    assert settings["pdf_body_size"] == "8"
    assert settings["pdf_footer_size"] == "7"


def test_font_keys_drop_absolute_paths_and_limit_length():
    assert fonts.normalize_pdf_font_key(
        r"C:\Windows\Fonts\Arial.ttf"
    ) == "Arial.ttf"
    assert fonts.normalize_pdf_font_key(
        "/usr/share/fonts/truetype/DejaVuSans.ttf"
    ) == "DejaVuSans.ttf"
    assert fonts.normalize_pdf_font_key(None) == ""
    assert len(fonts.normalize_pdf_font_key("x" * 500)) == 200


def test_font_sizes_are_validated_per_role():
    assert fonts.parse_pdf_font_size("heading", "22") == Decimal("22")
    assert fonts.parse_pdf_font_size("body", "8.54") == Decimal("8.5")
    assert fonts.parse_pdf_font_size("body", "1") is None
    assert fonts.parse_pdf_font_size("heading", "99") is None
    assert fonts.parse_pdf_font_size("body", "not-a-number") is None
    assert fonts.normalize_pdf_font_size("body", "1") == "8"
    assert fonts.normalize_pdf_font_size("footer", "8.5") == "8.5"


def test_table_and_section_sizes_follow_saved_body_and_heading():
    assert fonts.table_body_size(8) == 6.1
    assert fonts.table_body_size(16) == 12.2
    assert fonts.section_heading_size(15, "bay") == 9.0
    assert fonts.section_heading_size(15, "jeem") == 10.0
    assert fonts.section_heading_size(30, "bay") == 18.0


def test_system_font_list_uses_file_names_and_ignores_other_files(
    tmp_path, monkeypatch,
):
    (tmp_path / "Alpha Font.ttf").write_bytes(b"x" * 512)
    (tmp_path / "Beta.OTF").write_bytes(b"x" * 512)
    (tmp_path / "notes.txt").write_text("not a font")
    (tmp_path / "tiny.ttf").write_bytes(b"x")
    monkeypatch.setattr(fonts, "_font_directories", lambda: [tmp_path])
    fonts.reset_font_cache()

    entries = fonts.list_system_fonts(refresh=True)
    assert {entry["key"] for entry in entries} == {
        "Alpha Font.ttf", "Beta.OTF",
    }
    assert all(entry["path"] for entry in entries)
    assert any(
        entry["label"].startswith("Alpha Font")
        for entry in entries
    )


def test_missing_font_reports_fallback_message():
    status = fonts.font_status("definitely-not-installed.ttf")
    assert status["available"] is False
    assert status["urdu"] is False
    assert "not found" in status["message"]


def test_latin_only_font_is_loadable_but_not_urdu(tmp_path, monkeypatch):
    source = _real_truetype_font()
    if not source.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    target = tmp_path / "Vera.ttf"
    target.write_bytes(source.read_bytes())
    monkeypatch.setattr(fonts, "_font_directories", lambda: [tmp_path])
    fonts.reset_font_cache()

    status = fonts.font_status("Vera.ttf")
    assert status["available"] is True
    assert status["urdu"] is False
    assert "Urdu" in status["message"]


def test_font_family_name_resolves_browsers_and_excel_names(tmp_path, monkeypatch):
    source = _real_truetype_font()
    if not source.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    target = tmp_path / "Vera.ttf"
    target.write_bytes(source.read_bytes())
    monkeypatch.setattr(fonts, "_font_directories", lambda: [tmp_path])
    fonts.reset_font_cache()

    assert fonts.font_family_name("Vera.ttf") == "Bitstream Vera Sans"
    assert fonts.find_font_path("Bitstream Vera Sans") == target


def test_font_has_glyphs_checks_actual_text_not_whole_urdu_probe(tmp_path, monkeypatch):
    source = _real_truetype_font()
    if not source.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    target = tmp_path / "Vera.ttf"
    target.write_bytes(source.read_bytes())
    monkeypatch.setattr(fonts, "_font_directories", lambda: [tmp_path])
    fonts.reset_font_cache()

    assert fonts.font_has_glyphs("Vera.ttf", "Hello 123") is True
    assert fonts.font_has_glyphs(target, "Hello 123") is True
    assert fonts.font_has_glyphs("Vera.ttf", "اردو") is False


def test_register_pdf_font_is_cached(tmp_path):
    source = _real_truetype_font()
    if not source.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    target = tmp_path / "Vera.ttf"
    target.write_bytes(source.read_bytes())

    first = fonts.register_pdf_font(target)
    second = fonts.register_pdf_font(target)
    assert first == second
    assert first.startswith("NaqshaFont")


def test_resolve_fonts_uses_default_and_reports_missing_choice(monkeypatch):
    monkeypatch.setattr(fonts, "default_pdf_font_name", lambda: "Helvetica")

    default = fonts.resolve_pdf_fonts({})
    assert default["warnings"] == []
    assert default["fonts"]["heading"]["font_name"] == "Helvetica"
    assert default["fonts"]["body"]["font_size"] == 8.0
    assert default["fonts"]["table_heading"]["font_size"] == 6.1

    missing = fonts.resolve_pdf_fonts({
        "pdf_heading_font": "definitely-not-installed.ttf",
    })
    assert missing["fonts"]["heading"]["font_name"] == "Helvetica"
    assert missing["fonts"]["heading"]["used_default"] is True
    assert any("not found" in warning for warning in missing["warnings"])


def test_resolve_fonts_falls_back_when_urdu_glyphs_are_missing(
    tmp_path, monkeypatch,
):
    source = _real_truetype_font()
    if not source.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    (tmp_path / "Vera.ttf").write_bytes(source.read_bytes())
    monkeypatch.setattr(fonts, "_font_directories", lambda: [tmp_path])
    monkeypatch.setattr(fonts, "default_pdf_font_name", lambda: "Helvetica")
    fonts.reset_font_cache()

    result = fonts.resolve_pdf_fonts({"pdf_body_font": "Vera.ttf"})
    assert result["fonts"]["body"]["font_name"] == "Helvetica"
    assert result["fonts"]["body"]["used_default"] is True
    assert any("Urdu" in warning for warning in result["warnings"])


def test_bay_and_jeem_settings_round_trip_font_choices():
    values = {
        "pdf_heading_font": "arial.ttf",
        "pdf_heading_size": "21.5",
        "pdf_table_heading_font": "tahoma.ttf",
        "pdf_table_heading_size": "7",
        "pdf_body_font": "calibri.ttf",
        "pdf_body_size": "9.5",
        "pdf_footer_font": "segoeui.ttf",
        "pdf_footer_size": "8",
    }
    for settings in (
        bay.normalize_bay_settings(values),
        jeem.normalize_jeem_settings(values),
    ):
        for key, expected in values.items():
            assert settings[key] == expected
