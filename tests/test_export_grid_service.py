import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest
from openpyxl import Workbook
import reportlab
from reportlab.lib.enums import TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import reportlab.platypus

from services import (
    export_grid_service,
    naqsha_font_service,
    naqsha_layout_service,
    web_grid_editor_service,
)


def test_workbook_to_grid_and_back_preserves_values_and_style():
    wb = Workbook()
    ws = wb.active
    ws.title = "Bay"
    ws["A1"] = "Name"
    ws["B1"] = "Value"
    ws["A2"] = "Ali"
    ws["B2"] = "10"
    ws.column_dimensions["A"].width = 20
    ws.row_dimensions[1].height = 22
    from openpyxl.styles import Font, PatternFill
    ws["A1"].font = Font(bold=True, italic=True, size=13, color="FF0000")
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor="00FF00")

    grid = export_grid_service.workbook_to_grid(wb)
    assert grid["rows"][0][0]["value"] == "Name"
    assert grid["rows"][1][0]["value"] == "Ali"
    assert grid["rows"][0][0]["style"]["font"]["bold"] is True
    assert grid["rows"][0][0]["style"]["font"]["italic"] is True

    # edit + format
    export_grid_service.set_cell_value(grid, 1, 1, "99")
    export_grid_service.apply_style(grid, 1, 0, 1, 1, {"font": {"underline": True}, "align": {"horizontal": "center"}})
    export_grid_service.add_row(grid, 2)
    export_grid_service.add_col(grid, 1)

    out = export_grid_service.grid_to_workbook(grid)
    ws2 = out.active
    assert ws2["A2"].value == "Ali"
    assert ws2["C2"].value == "99"  # shifted by added col
    assert ws2["A2"].font.underline == "single"
    assert ws2.max_column == 3
    assert ws2.max_row == 3


def test_grid_pdf_uses_unicode_font_and_shapes_urdu(monkeypatch):
    font_path = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    if not font_path.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    font_name = "GridEditorUnicodeTest"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    monkeypatch.setattr(
        naqsha_font_service, "default_pdf_font_name", lambda: font_name,
    )
    monkeypatch.setattr(naqsha_font_service, "list_system_fonts", lambda: [])
    shaped: list[str] = []
    real_shape = naqsha_layout_service.shape_pdf_text

    def _spy(value):
        shaped.append(str(value))
        return real_shape(value)

    monkeypatch.setattr(naqsha_layout_service, "shape_pdf_text", _spy)

    used_fonts: list[str] = []
    used_alignments: list[Any] = []
    real_paragraph = reportlab.platypus.Paragraph

    def _paragraph(text, style):
        used_fonts.append(str(style.fontName))
        used_alignments.append(getattr(style, "alignment", None))
        return real_paragraph(text, style)

    monkeypatch.setattr(reportlab.platypus, "Paragraph", _paragraph)

    grid = {
        "sheet_name": "Bay",
        "rows": [[
            {"value": "اردو", "style": {}},
            {"value": "Note", "style": {}},
        ]],
        "col_widths": [12.0, 12.0],
        "row_heights": [15.0],
        "merges": [],
    }
    pdf = export_grid_service.grid_to_simple_pdf_bytes(
        grid, "عنوان", settings={"pdf_body_font": "Vera.ttf"},
    )

    assert pdf.startswith(b"%PDF")
    assert font_name in used_fonts
    assert "اردو" in shaped
    assert "عنوان" in shaped
    assert TA_RIGHT in used_alignments


def test_urdu_pdf_lines_wrap_before_shaping(monkeypatch):
    monkeypatch.setattr(
        pdfmetrics, "stringWidth",
        lambda text, font, size: 5.0 * len(str(text)),
    )
    lines = export_grid_service._wrap_urdu_pdf_lines(
        "اردو پاکستان مالکان", "TestFont", 7.0, 12.0,
    )

    assert lines == ["اردو", "پاکستان", "مالکان"]
    assert " ".join(lines) == "اردو پاکستان مالکان"


def test_grid_pdf_falls_back_to_installed_urdu_font(monkeypatch):
    font_path = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    if not font_path.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    font_name = "GridAutoUnicodeTest"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    monkeypatch.setattr(
        naqsha_font_service, "default_pdf_font_name", lambda: "Helvetica",
    )
    monkeypatch.setattr(
        naqsha_font_service, "list_system_fonts",
        lambda: [{"key": "Urdu.ttf", "path": str(font_path), "label": "Urdu"}],
    )
    monkeypatch.setattr(
        naqsha_font_service, "font_status",
        lambda key: {"available": True, "urdu": True, "path": str(font_path)},
    )
    monkeypatch.setattr(
        naqsha_font_service, "register_pdf_font", lambda path: font_name,
    )
    used_fonts: list[str] = []
    real_paragraph = reportlab.platypus.Paragraph

    def _paragraph(text, style):
        used_fonts.append(str(style.fontName))
        return real_paragraph(text, style)

    monkeypatch.setattr(reportlab.platypus, "Paragraph", _paragraph)

    grid = {
        "sheet_name": "Bay",
        "rows": [[{"value": "اردو", "style": {}}]],
        "col_widths": [12.0],
        "row_heights": [15.0],
        "merges": [],
    }
    pdf = export_grid_service.grid_to_simple_pdf_bytes(
        grid, "Export", settings={},
    )

    assert pdf.startswith(b"%PDF")
    assert font_name in used_fonts


def test_web_editor_has_excel_headers_and_reactive_merge():
    html = (
        Path(__file__).resolve().parents[1]
        / "ui" / "web_grid_editor" / "index.html"
    ).read_text(encoding="utf-8")

    assert "function colLabel" in html
    assert 'id="rangeText"' in html
    assert "data-col=" in html and "data-row=" in html
    assert "colspan=" in html and "rowspan=" in html
    assert "render();setStatus('Merged" in html
    assert "render();setStatus('Unmerged" in html
    # Browser regression: numeric and A1-style selection must both work.
    assert "rangeSource='numeric'" in html
    assert "rangeSource='range'" in html
    assert "focusCell('+r+','+c+',event)" in html
    # The old one-letter helper collided with browser globals on save.
    assert "function numOr(" in html
    assert "function n(" not in html
    assert "NAQ-966" in html
    assert "NAQ-969" in html
    # Installed-font hints and whole-row/column selection.
    assert 'id="fontList"' in html
    assert "loadFonts()" in html
    assert "NAQ-971" in html
    assert "function selectRow(" in html
    assert "function selectColumn(" in html
    assert 'onclick="selectRow(' in html
    assert 'onclick="selectColumn(' in html
    # Complete-grid selection and Excel-style mouse/keyboard selection.
    assert ">Select all grid</button>" in html
    assert "function selectAll(" in html
    assert 'onclick="selectAll(event)"' in html
    assert 'onmousedown="startDrag(' in html
    assert 'onmouseover="extendDrag(' in html
    assert "function handleGridKey(" in html
    assert "key.toLowerCase()==='a'" in html
    # Programmatic focus must not collapse a Shift+Arrow range.
    assert "suppressFocusSelection" in html
    assert "if(suppressFocusSelection)return" in html
    assert "function fontFamily(" in html
    assert "cssFontFamily(fontFamily(f.name))" in html
    # Font edits must not be overwritten by async font-list refresh.
    assert "fontTouched" in html
    assert "fontTouched=true;updateFontHint()" in html
    assert "if(!fontTouched)document.getElementById('fontName').value=fontFamily(f.name)" in html
    assert "Formatting applied to '+formatRange()+' with font" in html
    # One-click sheet direction flip.
    assert "function toggleDirection()" in html
    assert "Direction: LTR" in html
    assert "GRID.direction" in html


def test_web_editor_session_embeds_grid_and_accepts_save():
    grid = {
        "sheet_name": "Bay",
        "rows": [[{"value": "A1", "style": {}}, {"value": "B1", "style": {}}]],
        "col_widths": [8.43, 8.43],
        "row_heights": [15.0],
        "merges": [{"min_row": 1, "min_col": 1, "max_row": 1, "max_col": 2}],
    }
    session = web_grid_editor_service.start_session(grid, title="Save probe")
    try:
        html = urlopen(session.url, timeout=5).read().decode("utf-8")
        assert "const EMBEDDED_GRID = {" in html
        req = Request(
            session.url + "save",
            data=json.dumps(grid).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
        assert session.saved_grid == grid
    finally:
        web_grid_editor_service.stop_session(session)


def test_web_editor_fonts_endpoint_returns_names_without_paths(monkeypatch):
    monkeypatch.setattr(
        naqsha_font_service, "list_system_fonts",
        lambda: [
            {"key": "JameelNoori.ttf", "path": "C:/secret/Fonts/JameelNoori.ttf", "label": "Jameel Noori"},
            {"key": "Calibri.ttf", "path": "C:/secret/Fonts/Calibri.ttf", "label": "Calibri"},
        ],
    )
    monkeypatch.setattr(
        naqsha_font_service, "font_status",
        lambda key: {
            "available": True,
            "urdu": key == "JameelNoori.ttf",
        },
    )
    monkeypatch.setattr(
        naqsha_font_service, "font_family_name",
        lambda key: "Jameel Noori" if "Jameel" in str(key) else "Calibri",
    )
    session = web_grid_editor_service.start_session({"rows": [["x"]]})
    try:
        payload = json.loads(
            urlopen(session.url + "fonts.json", timeout=5).read().decode("utf-8")
        )
        assert payload["count"] == 2
        assert payload["urdu_fonts"] == ["JameelNoori.ttf"]
        assert payload["families"]["JameelNoori.ttf"] == "Jameel Noori"
        assert all("path" not in item for item in payload["items"])
        verified = {
            item["key"]: item["urdu_verified"] for item in payload["items"]
        }
        assert verified["JameelNoori.ttf"] is True
        assert verified["Calibri.ttf"] is False
    finally:
        web_grid_editor_service.stop_session(session)


def test_grid_excel_uses_font_family_not_file_name(monkeypatch):
    font_path = Path("C:/Fonts/Jameel Noori Nastaleeq.ttf")
    monkeypatch.setattr(
        naqsha_font_service, "find_font_path",
        lambda key: font_path if "Jameel" in str(key) else None,
    )
    monkeypatch.setattr(
        naqsha_font_service, "font_family_name",
        lambda key: "Jameel Noori Nastaleeq" if "Jameel" in str(key) else "",
    )
    grid = {
        "sheet_name": "Bay",
        "rows": [[{
            "value": " Urdu ",
            "style": {"font": {"name": "Jameel Noori Nastaleeq.ttf"}},
        }]],
        "col_widths": [12.0],
        "row_heights": [15.0],
        "merges": [],
    }

    ws = export_grid_service.grid_to_workbook(grid).active

    assert ws["A1"].font.name == "Jameel Noori Nastaleeq"


def test_grid_pdf_applies_saved_cell_font_and_size(monkeypatch):
    font_path = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    if not font_path.is_file():
        pytest.skip("Reportlab's bundled Vera.ttf was not found")
    font_name = "GridCellFontTest"
    if font_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    monkeypatch.setattr(
        naqsha_font_service, "default_pdf_font_name", lambda: "Helvetica",
    )
    monkeypatch.setattr(naqsha_font_service, "list_system_fonts", lambda: [])
    monkeypatch.setattr(
        naqsha_font_service, "find_font_path",
        lambda key: font_path if "Jameel" in str(key) else None,
    )
    monkeypatch.setattr(
        naqsha_font_service, "font_status",
        lambda key: {"available": True, "urdu": False, "path": str(font_path)},
    )
    monkeypatch.setattr(
        naqsha_font_service, "register_pdf_font", lambda path: font_name,
    )
    used: list[tuple[str, float]] = []
    real_paragraph = reportlab.platypus.Paragraph

    def _paragraph(text, style):
        used.append((str(style.fontName), float(style.fontSize)))
        return real_paragraph(text, style)

    monkeypatch.setattr(reportlab.platypus, "Paragraph", _paragraph)
    grid = {
        "sheet_name": "Bay",
        "rows": [[{
            "value": "Jameel font cell",
            "style": {
                "font": {"name": "Jameel Noori Nastaleeq", "size": 13},
            },
        }]],
        "col_widths": [40.0],
        "row_heights": [15.0],
        "merges": [],
    }

    pdf = export_grid_service.grid_to_simple_pdf_bytes(
        grid, "Export", settings={},
    )

    assert pdf.startswith(b"%PDF")
    assert (font_name, 13.0) in used


def test_grid_pdf_rtl_reverses_columns(monkeypatch):
    monkeypatch.setattr(naqsha_font_service, "default_pdf_font_name", lambda: "Helvetica")
    monkeypatch.setattr(naqsha_font_service, "list_system_fonts", lambda: [])
    captured = {}
    real_table = reportlab.platypus.Table

    def _table(data, *args, **kwargs):
        captured["data"] = data
        captured["colWidths"] = kwargs.get("colWidths") or (args[0] if args else None)
        return real_table(data, *args, **kwargs)

    monkeypatch.setattr(reportlab.platypus, "Table", _table)
    grid = {
        "sheet_name": "Bay",
        "direction": "rtl",
        "rows": [[{"value": "A", "style": {}}, {"value": "B", "style": {}}]],
        "col_widths": [10.0, 20.0],
        "row_heights": [15.0],
        "merges": [],
    }

    pdf = export_grid_service.grid_to_simple_pdf_bytes(grid, "Export", settings={})

    assert pdf.startswith(b"%PDF")
    row = captured["data"][0]
    texts = [getattr(cell, "text", str(cell)) for cell in row]
    assert texts == ["B", "A"]
    assert captured["colWidths"][0] > captured["colWidths"][1]


def test_grid_pdf_rtl_merges_preserve_anchor_text_and_format(monkeypatch):
    monkeypatch.setattr(naqsha_font_service, "default_pdf_font_name", lambda: "Helvetica")
    monkeypatch.setattr(naqsha_font_service, "list_system_fonts", lambda: [])
    captured = {}
    real_table = reportlab.platypus.Table

    class _Table(real_table):
        def setStyle(self, tblstyle):
            captured["commands"] = list(getattr(tblstyle, "_cmds", []))
            return super().setStyle(tblstyle)

    def _table(data, *args, **kwargs):
        captured["data"] = data
        return _Table(data, *args, **kwargs)

    monkeypatch.setattr(reportlab.platypus, "Table", _table)
    grid = {
        "sheet_name": "Bay",
        "direction": "rtl",
        "rows": [
            [
                {"value": "A1-merged", "style": {"font": {"name": "Arial", "size": 12, "color": "FF0000", "bold": True}, "fill": {"color": "FFFF00"}, "align": {"horizontal": "center", "vertical": "middle"}}},
                {"value": "B1-covered", "style": {}},
                {"value": "C1", "style": {}},
            ],
            [{"value": "A2", "style": {}}, {"value": "B2", "style": {}}, {"value": "C2", "style": {}}],
        ],
        "col_widths": [10.0, 10.0, 10.0],
        "row_heights": [15.0, 15.0],
        "merges": [{"min_row": 1, "min_col": 1, "max_row": 1, "max_col": 2}],
    }

    pdf = export_grid_service.grid_to_simple_pdf_bytes(grid, "Export", settings={})

    assert pdf.startswith(b"%PDF")
    # RTL reverses columns: source cols 0-1 become display cols 1-2.
    spans = [cmd for cmd in captured["commands"] if cmd[0] == "SPAN"]
    assert ("SPAN", (1, 0), (2, 0)) in spans

    row = captured["data"][0]
    def _ptext(cell):
        if hasattr(cell, "getPlainText"):
            try:
                return cell.getPlainText()
            except Exception:
                pass
        return getattr(cell, "text", str(cell))

    texts = [_ptext(cell) for cell in row]
    # Display order is reversed (C1, B1-slot, A1-slot); merged anchor A1 must be at left of span (col 1).
    assert "A1-merged" in texts[1]
    assert "B1-covered" not in " ".join(texts)
    # Covered display cell inside span should be empty.
    assert texts[2].strip() == "" or "A1-merged" not in texts[2]

    # Anchor formatting should apply across the span.
    bg_cmds = [cmd for cmd in captured["commands"] if cmd[0] == "BACKGROUND" and cmd[1] == (1, 0) and cmd[2] == (2, 0)]
    assert bg_cmds, "merged span should keep anchor background"
    align_cmds = [cmd for cmd in captured["commands"] if cmd[0] == "ALIGN" and cmd[1] == (1, 0) and cmd[2] == (2, 0)]
    assert ("ALIGN", (1, 0), (2, 0), "CENTER") in align_cmds
    valign_cmds = [cmd for cmd in captured["commands"] if cmd[0] == "VALIGN" and cmd[1] == (1, 0) and cmd[2] == (2, 0)]
    assert ("VALIGN", (1, 0), (2, 0), "MIDDLE") in valign_cmds


def test_grid_excel_roundtrip_preserves_direction():
    grid = {
        "sheet_name": "Bay",
        "direction": "rtl",
        "rows": [[{"value": "A", "style": {}}]],
        "col_widths": [10.0],
        "row_heights": [15.0],
        "merges": [],
    }
    wb = export_grid_service.grid_to_workbook(grid)
    ws = wb.active
    assert bool(getattr(ws.sheet_view, "rightToLeft", False)) is True

    out = export_grid_service.workbook_to_grid(wb)
    assert out.get("direction") == "rtl"
