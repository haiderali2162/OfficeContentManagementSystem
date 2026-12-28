"""Tests for Stage D Khewat/Wanda before-after sources, model, and rendering."""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from openpyxl import Workbook
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.models import NaqshaLandRow, NaqshaRecord, NaqshaJeemSnapshot
from services import naqsha_jeem_service, naqsha_service

from shajra.models.project import (
    DivisionLandRow,
    DivisionWandaPart,
    KhewatDivisionOverlay,
    Killa,
    ShajraProject,
    Square,
)
from shajra.services import jeem_source_service as src
from shajra.services.project_store import load_project, project_from_dict, project_to_dict, save_project
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(mw, "_recent_config_path", lambda: tmp_path / "shajra_recent.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def _sample_jeem_workbook() -> Path:
    return Path(__file__).resolve().parents[1] / "jeem_new_rtl.xlsx"


def test_parse_existing_jeem_excel_format():
    data = src.parse_jeem_excel(_sample_jeem_workbook())
    assert data["source_kind"] == "jeem_excel"
    assert len(data["before_owners"]) == 10
    assert len(data["before_land"]) == 38
    assert [w["wanda_no"] for w in data["wandas"]] == ["1", "2", "3", "4"]
    assert [len(w["land_parts"]) for w in data["wandas"]] == [20, 18, 1, 1]
    assert data["wandas"][0]["land_parts"][0]["killa_no"] == "3/2"
    assert data["warnings"] == []

    before, parts = src.division_to_model_rows(data)
    assert len(before) == 38
    assert len(parts) == 40
    assert isinstance(parts[0], DivisionWandaPart)
    assert parts[0].wanda_no == "1"
    assert parts[0].killa_no == "3/2"


def test_parse_ltr_english_jeem_excel(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Previous status", "", "", "", "", "", "", "Current status", "", "", "", "", ""])
    ws.append(["Khewat", "Previous owners", "Share", "Malkiat", "Square no", "Killa no", "Area",
               "Owner name", "Area", "Share", "Square no", "Killa no", "Area"])
    ws.append(["1", "Owner A", "1/1", "8-18-0", "12", "5", "8-18-0",
               "Wanda no. 1", "", "", "", "", ""])
    ws.append(["", "", "", "", "12", "6", "8-18-0",
               "Owner A", "8-18-0", "1/1", "12", "5/1", "8-18-0"])
    ws.append(["", "", "", "", "", "", "",
               "", "", "", "12", "6", "8-18-0"])
    ws.append(["", "", "", "", "", "", "",
               "Total", "16-36-0", "", "", "2", "16-36-0"])
    path = tmp_path / "ltr_jeem.xlsx"
    wb.save(path)
    data = src.parse_jeem_excel(path)
    assert len(data["before_land"]) == 2
    assert [w["wanda_no"] for w in data["wandas"]] == ["1"]
    assert len(data["wandas"][0]["land_parts"]) == 2
    assert data["wandas"][0]["land_parts"][0]["killa_no"] == "5/1"


def test_invalid_excel_reports_clear_error(tmp_path):
    wb = Workbook()
    wb.active.append(["Unrelated", "sheet"])
    path = tmp_path / "other.xlsx"
    wb.save(path)
    with pytest.raises(src.JeemSourceError, match="Jeem-kind"):
        src.parse_jeem_excel(path)


def test_saved_khewat_snapshot_is_read_only_source(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'naqsha.sqlite3').as_posix()}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    isolated = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(naqsha_service, "SessionLocal", isolated)
    monkeypatch.setattr(naqsha_jeem_service, "SessionLocal", isolated)
    try:
        with isolated.begin() as session:
            record = NaqshaRecord(
                province="Punjab", district="Lahore", tehsil="Model Town",
                qanoongoi="Q1", mauza="Test Mauza", khewat_no="12",
            )
            session.add(record)
            session.flush()
            session.add(NaqshaLandRow(
                record_id=record.id, khewat_no="12", square_no="5",
                killa_no="1", area_text="8-0-0", area_marla=Decimal("160"),
            ))
            snapshot_doc = {
                "location": {"mauza": "Test Mauza", "khewat_no": "12"},
                "previous_status": {
                    "land": [{"square_no": "5", "killa_no": "1", "area_text": "8-0-0"}],
                    "owners": [],
                },
                "wandas": [{
                    "wanda_no": "1",
                    "name": "Wanda one",
                    "owners": [],
                    "land_parts": [{
                        "square_no": "5", "killa_no": "1", "part_label": "1/1",
                        "killa_display": "1/1", "area_text": "4-0-0",
                    }],
                }],
            }
            import json
            session.add(NaqshaJeemSnapshot(
                record_id=record.id, district="Lahore", tehsil="Model Town",
                qanoongoi="Q1", mauza="Test Mauza", khewat_no="12",
                snapshot_json=json.dumps(snapshot_doc, ensure_ascii=False),
            ))
            rid = record.id
    finally:
        engine.dispose()

    listed = src.list_saved_khewats(khewat_no="12", mauza="Test Mauza")
    assert len(listed) == 1
    assert listed[0]["id"] == rid

    data = src.load_saved_khewat_division(rid)
    assert data["source_kind"] == "saved_khewat"
    assert data["location_text"] == "Test Mauza, 12"
    assert len(data["before_land"]) == 1
    assert data["before_land"][0]["killa_no"] == "1"
    assert len(data["wandas"]) == 1
    assert data["wandas"][0]["land_parts"][0]["killa_display"] == "1/1"

    before, parts = src.division_to_model_rows(data)
    assert before[0].killa_no == "1"
    assert parts[0].killa_no == "1/1"
    assert parts[0].wanda_no == "1"


def test_project_store_round_trip_preserves_divisions(tmp_path):
    p = ShajraProject()
    p.khewat_divisions = [KhewatDivisionOverlay(
        division_id="d1", name="Khewat 244",
        source_kind="jeem_excel", source_label="jeem_new_rtl.xlsx",
        before_land=[DivisionLandRow(square_no="138", killa_no="10", area_text="8-18-0")],
        wanda_parts=[DivisionWandaPart(wanda_no="1", square_no="138", killa_no="10", part_label="10")],
    )]
    out = tmp_path / "d.json"
    save_project(p, out)
    loaded = load_project(out)
    assert len(loaded.khewat_divisions) == 1
    d = loaded.khewat_divisions[0]
    assert d.name == "Khewat 244"
    assert d.before_land[0].killa_no == "10"
    assert d.wanda_parts[0].wanda_no == "1"

    old = project_to_dict(p)
    old.pop("khewat_divisions", None)
    assert project_from_dict(old).khewat_divisions == []


def test_canvas_draws_before_and_after_division_labels(window):
    window._project.squares = [Square(
        number=138, grid_row=0, grid_col=0,
        killas=[Killa(number="10", row=0, col=0, width_karams=Decimal("20"), height_karams=Decimal("20"))],
    )]
    div = KhewatDivisionOverlay(
        division_id="d1", name="Khewat 244",
        before_land=[DivisionLandRow(square_no="138", killa_no="10", area_text="8-18-0")],
        wanda_parts=[DivisionWandaPart(wanda_no="1", square_no="138", killa_no="10/1", before_killa_no="10")],
    )
    window._project.khewat_divisions = [div]
    window._refresh_canvas()
    all_text = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert any("B:10" in t for t in all_text)
    assert any("W1:10/1" in t for t in all_text)

    div.show_before = False
    window._refresh_canvas()
    before_off = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert not any("B:10" in t for t in before_off)
    assert any("W1:10/1" in t for t in before_off)


def test_canvas_draws_schematic_even_without_base_square(window):
    # No base squares/killas in project: schematic should still be drawn.
    div = KhewatDivisionOverlay(
        division_id="d2", name="Khewat 1",
        before_land=[DivisionLandRow(square_no="5", killa_no="1", area_text="8-0-0")],
        wanda_parts=[DivisionWandaPart(wanda_no="1", square_no="5", killa_no="1/1", before_killa_no="1", area_text="4-0-0")],
    )
    window._project.khewat_divisions = [div]
    window._refresh_canvas()
    all_text = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert any("Square 5 - Before" in t for t in all_text)
    assert any("Square 5 - After (Wanda)" in t for t in all_text)
    assert any(t.strip() == "1" for t in all_text)
    assert any("W1:1/1" in t for t in all_text)


def test_hide_empty_killas_and_number_size_options(window):
    window._project.squares = [Square(
        number=1, grid_row=0, grid_col=0,
        killas=[
            Killa(number="1", row=0, col=0, width_karams=Decimal("40"), height_karams=Decimal("40")),
            Killa(number="2", row=0, col=1, width_karams=Decimal("40"), height_karams=Decimal("40")),
        ],
    )]
    # Mark only killa 1 as having content via division reference.
    window._project.khewat_divisions = [KhewatDivisionOverlay(
        division_id="d", name="D",
        before_land=[DivisionLandRow(square_no="1", killa_no="1", area_text="1-0-0")],
    )]

    window.canvas.hide_empty_killas = True
    window.canvas.square_no_on_each_killa = False
    window.canvas.killa_number_font_size = 11.0
    window.canvas.square_number_font_size = 13.0
    window.canvas.numbers_fixed_screen_size = False
    window._refresh_canvas()
    texts = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert "1" in texts  # visible killa/content number
    assert "2" not in [t for t in texts if t.strip() == "2"]  # hidden empty killa number
    assert "Sq 1" not in texts  # we show square number as "1"
    # square number is still shown
    assert any(t.strip() == "1" for t in texts)

    window.canvas.square_no_on_each_killa = True
    window._refresh_canvas()
    # still renders without error; with only one visible killa, one square number label exists
    texts2 = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert any(t.strip() == "1" for t in texts2)


def test_hide_empty_global_does_not_repeat_square_number_without_visible_killas(window):
    window._project.squares = [Square(
        number=1, grid_row=0, grid_col=0,
        killas=[
            Killa(number="1", row=0, col=0, width_karams=Decimal("40"), height_karams=Decimal("40")),
            Killa(number="2", row=0, col=1, width_karams=Decimal("40"), height_karams=Decimal("40")),
        ],
    )]
    window._project.khewat_divisions = []
    window.canvas.hide_empty_killas = True
    window.canvas.hide_empty_killas_global = True
    window.canvas.square_no_on_each_killa = True
    window._refresh_canvas()
    texts = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert sum(1 for t in texts if t.strip() == "1") <= 1
    assert "2" not in texts


def test_saved_khewat_list_filters_by_mauza_and_search(window, monkeypatch):
    records = [
        {"id": 1, "mauza": "Alpha", "khewat_no": "10", "khatoni_no": "1", "qanoongoi": "Q", "label": "#1 | Alpha / Khewat 10"},
        {"id": 2, "mauza": "Beta", "khewat_no": "20", "khatoni_no": "2", "qanoongoi": "Q", "label": "#2 | Beta / Khewat 20"},
    ]
    monkeypatch.setattr(src, "list_saved_khewats", lambda **kwargs: records)
    window._load_saved_khewats()
    assert window.jeem_mauza_combo.count() == 3  # All + Alpha + Beta
    assert window.jeem_saved_khewat_list.count() == 2

    window.jeem_mauza_combo.setCurrentIndex(window.jeem_mauza_combo.findData("Beta"))
    assert window.jeem_saved_khewat_list.count() == 1
    assert window.jeem_saved_khewat_list.item(0).text().startswith("#2")

    window.jeem_mauza_combo.setCurrentIndex(0)
    window.jeem_khewat_search_input.setText("Alpha")
    assert window.jeem_saved_khewat_list.count() == 1
    assert window.jeem_saved_khewat_list.item(0).text().startswith("#1")


def test_ui_adds_division_from_excel_source(window):
    data = src.parse_jeem_excel(_sample_jeem_workbook())
    window._set_division_data(data)
    window.division_name_input.setText("Jeem sample")
    window._add_khewat_division()
    assert len(window._project.khewat_divisions) == 1
    assert window.divisions_list.count() == 1
    div = window._project.khewat_divisions[0]
    assert div.name == "Jeem sample"
    assert len(div.before_land) == 38
    assert len(div.wanda_parts) == 40
    assert window.divisions_list.currentItem().checkState() == Qt.CheckState.Checked
    assert window.division_show_before_cb.isChecked()
    assert window.division_show_after_cb.isChecked()

    window._on_division_visibility_changed(window.divisions_list.currentItem())
    assert div.visible is True
    window.divisions_list.currentItem().setCheckState(Qt.CheckState.Unchecked)
    assert div.visible is False
    window.divisions_list.currentItem().setCheckState(Qt.CheckState.Checked)
    assert div.visible is True

    window._delete_khewat_division()
    assert window._project.khewat_divisions == []
    assert window.divisions_list.count() == 0


def test_division_schematic_offset_persists_and_renders(window):
    data = src.parse_jeem_excel(_sample_jeem_workbook())
    window._set_division_data(data)
    window.division_name_input.setText("Offset test")
    window._add_khewat_division()
    div = window._project.khewat_divisions[0]
    div.schematic_offset_x_karam = Decimal("30")
    div.schematic_offset_y_karam = Decimal("-10")

    payload = window._project
    from shajra.services.project_store import project_to_dict, project_from_dict
    loaded = project_from_dict(project_to_dict(payload))
    assert str(loaded.khewat_divisions[0].schematic_offset_x_karam) == "30"
    assert str(loaded.khewat_divisions[0].schematic_offset_y_karam) == "-10"

    window._project = loaded
    window.canvas.render_project(window._project, 'karams', False)
    texts = [i.text() for i in window.canvas._scene.items() if hasattr(i, 'text')]
    assert any('Offset test' in t for t in texts)


def test_empty_canvas_meta_overlay_does_not_grow(window):
    # Re-rendering an empty project should keep stable scene bounds (no growing header/footer distance).
    window._project.squares = []
    window._project.khewat_divisions = []
    window.canvas.render_project(window._project, 'karams', False)
    r1 = window.canvas._scene.sceneRect()
    window.canvas.render_project(window._project, 'karams', False)
    r2 = window.canvas._scene.sceneRect()
    window.canvas.render_project(window._project, 'karams', False)
    r3 = window.canvas._scene.sceneRect()
    assert abs(r1.top() - r2.top()) < 1.0
    assert abs(r2.top() - r3.top()) < 1.0
    assert abs(r1.height() - r2.height()) < 1.0
    assert abs(r2.height() - r3.height()) < 1.0


def test_dragging_division_schematic_updates_offsets_and_inputs(window):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    window._project.squares = [Square(
        number=1, grid_row=0, grid_col=0,
        killas=[Killa(number="1", row=0, col=0, width_karams=Decimal("40"), height_karams=Decimal("40"))],
    )]
    window._project.khewat_divisions = [KhewatDivisionOverlay(
        division_id="d", name="D",
        before_land=[DivisionLandRow(square_no="1", killa_no="1", area_text="1-0-0")],
    )]
    window._refresh_divisions_list()
    window.canvas.show()
    window.canvas.resetTransform()
    window.canvas._zoom = 1.0
    window._refresh_canvas()
    assert window.canvas._schematic_blocks
    blk = window.canvas._schematic_blocks[0]
    start_scene = QPointF(blk["x"] + blk["w"] / 2, blk["y"] + 6.0)
    end_scene = QPointF(start_scene.x() + 12.0, start_scene.y() - 7.0)
    start_vp = window.canvas.mapFromScene(start_scene)
    end_vp = window.canvas.mapFromScene(end_scene)
    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, start_vp,
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.canvas.mousePressEvent(press)
    assert window.canvas._drag_division_id == "d"
    move = QMouseEvent(QMouseEvent.Type.MouseMove, end_vp,
                       Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.canvas.mouseMoveEvent(move)
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, end_vp,
                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    window.canvas.mouseReleaseEvent(release)
    assert window.canvas._drag_division_id is None
    div = window._project.khewat_divisions[0]
    assert div.schematic_offset_x_karam == Decimal("12")
    assert div.schematic_offset_y_karam == Decimal("-7")
    assert window.division_offset_x_input.value() == 12.0
    assert window.division_offset_y_input.value() == -7.0

def test_wanda_distance_division_splits_killa_and_records_parts(window):
    window._project.squares = [Square(
        number=1, grid_row=0, grid_col=0,
        killas=[Killa(number="1", row=0, col=0, width_karams=Decimal("40"), height_karams=Decimal("40"))],
    )]
    div = KhewatDivisionOverlay(
        division_id="d1", name="Imported",
        before_land=[DivisionLandRow(square_no="1", killa_no="1", area_text="8-0-0")],
    )
    window._project.khewat_divisions = [div]
    window._refresh_divisions_list()
    window.divisions_list.setCurrentRow(0)
    window.canvas.selected_square = 1
    window.canvas.selected_killa = "1"

    window.div_wanda_no_input.setText("1")
    window.div_wanda_name_input.setText("Wanda One")
    window.div_part1_input.setText("1/1")
    window.div_part2_input.setText("1/2")
    window.div_split_direction_input.setCurrentText("Vertical (E-W split)")
    window.div_split_from_input.setCurrentText("West")
    window.div_split_distance_input.setText("10")
    window._divide_selected_killa_for_wanda_by_distance()

    sq = window._project.squares[0]
    assert [k.number for k in sq.killas] == ["1/1", "1/2"]
    assert str(sq.killas[0].width_karams) == "10"
    assert str(sq.killas[1].width_karams) == "30"
    assert len(div.wanda_parts) == 2
    assert div.wanda_parts[0].wanda_no == "1"
    assert div.wanda_parts[0].before_killa_no == "1"
    assert div.wanda_parts[0].killa_no == "1/1"
    assert div.wanda_parts[1].killa_no == "1/2"
    assert any(r.square_no == "1" and r.killa_no == "1" for r in div.before_land)


def test_wanda_line_division_splits_killa_and_records_parts(window):
    from shajra.models.project import VillageSymbol
    window._project.squares = [Square(
        number=1, grid_row=0, grid_col=0,
        killas=[Killa(number="1", row=0, col=0, width_karams=Decimal("40"), height_karams=Decimal("40"))],
    )]
    # Vertical cut line through middle of killa (x=20)
    window._project.symbols = [VillageSymbol(
        symbol_type="Other", shape="polyline", label="cut",
        points=[{"x_karam": "20", "y_karam": "0"}, {"x_karam": "20", "y_karam": "40"}],
    )]
    div = KhewatDivisionOverlay(division_id="d2", name="Imported")
    window._project.khewat_divisions = [div]
    window._refresh_divisions_list()
    window.divisions_list.setCurrentRow(0)
    window.canvas.selected_square = 1
    window.canvas.selected_killa = "1"

    window.div_wanda_no_input.setText("2")
    window.div_part1_input.setText("1/A")
    window.div_part2_input.setText("1/B")
    window._divide_selected_killa_for_wanda_by_line()

    sq = window._project.squares[0]
    assert [k.number for k in sq.killas] == ["1/A", "1/B"]
    assert str(sq.killas[0].width_karams) == "20"
    assert str(sq.killas[1].width_karams) == "20"
    assert [p.killa_no for p in div.wanda_parts] == ["1/A", "1/B"]
    assert all(p.before_killa_no == "1" and p.wanda_no == "2" for p in div.wanda_parts)
