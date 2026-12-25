"""Tests for Shajra corridor (road/stream/sam) storage, geometry, and UI."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from shajra.models.project import CorridorFeature, CorridorPoint
from shajra.services.corridor_service import (
    compute_corridor_impacts,
    corridor_edge_polylines,
    corridor_from_symbol,
    corridor_strip_polygons,
)
from shajra.services.geometry_service import generate_square, killa_polygon_points, polygon_area
from shajra.services.project_store import load_project, project_from_dict, project_to_dict, save_project
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def _square_project():
    from shajra.models.project import ShajraProject

    p = ShajraProject()
    p.squares.append(generate_square(1, 0, 0, p.grid))
    return p


def test_corridor_model_and_store_roundtrip(tmp_path):
    c = CorridorFeature(
        corridor_type="Road",
        name="Sambar Road",
        number="R-1",
        width_karam=Decimal("10"),
        label_interval_karams=Decimal("200"),
        color="#7C5A2B",
        storage_mode="corridor",
        points=[
            CorridorPoint(Decimal("0"), Decimal("10")),
            CorridorPoint(Decimal("60"), Decimal("10"), width_karam=Decimal("14")),
            CorridorPoint(Decimal("100"), Decimal("10")),
        ],
    )
    project = _square_project()
    project.corridors.append(c)
    data = project_to_dict(project)
    assert data["schema_version"] == 1
    restored = project_from_dict(data)
    assert len(restored.corridors) == 1
    rc = restored.corridors[0]
    assert rc.name == "Sambar Road"
    assert rc.number == "R-1"
    assert rc.width_karam == Decimal("10")
    assert rc.label_interval_karams == Decimal("200")
    assert [p.width_karam for p in rc.points] == [None, Decimal("14"), None]
    assert rc.points[1].x_karam == Decimal("60")

    path = tmp_path / "corridor_shajra.json"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded.corridors[0].points[1].width_karam == Decimal("14")


def test_corridor_strip_edges_support_angled_and_variable_width():
    c = CorridorFeature(
        width_karam=Decimal("10"),
        points=[
            CorridorPoint(Decimal("0"), Decimal("0")),
            CorridorPoint(Decimal("40"), Decimal("40"), width_karam=Decimal("20")),
        ],
    )
    left, right = corridor_edge_polylines(c)
    assert len(left) == 2 and len(right) == 2
    strips = corridor_strip_polygons(c)
    assert len(strips) == 1
    # Average strip width grows beyond constant 10 because endpoint is 20.
    assert polygon_area(strips[0]) > Decimal("400")


def test_corridor_impacts_axis_aligned_constant_width():
    project = _square_project()
    c = CorridorFeature(
        name="Road",
        number="1",
        width_karam=Decimal("10"),
        points=[CorridorPoint(Decimal("0"), Decimal("10")), CorridorPoint(Decimal("100"), Decimal("10"))],
    )
    impacts = compute_corridor_impacts(project, c)
    assert {(i.square_number, i.killa_number) for i in impacts} == {(1, "1"), (1, "3")}
    for imp in impacts:
        k = next(k for k in project.squares[0].killas if str(k.number) == imp.killa_number)
        original_area = polygon_area(killa_polygon_points(k, project.grid))
        total = sum(polygon_area(p) for p in imp.remaining_parts + imp.corridor_parts)
        assert abs(total - original_area) < Decimal("0.01")
        assert "N " in imp.remaining_karams_text and "karam" in imp.remaining_karams_text


def test_corridor_impacts_diagonal_and_multi_segment():
    project = _square_project()
    c = CorridorFeature(
        width_karam=Decimal("8"),
        points=[
            CorridorPoint(Decimal("0"), Decimal("0")),
            CorridorPoint(Decimal("40"), Decimal("40")),
            CorridorPoint(Decimal("100"), Decimal("20")),
        ],
    )
    impacts = compute_corridor_impacts(project, c)
    assert impacts
    assert all(imp.corridor_parts for imp in impacts)
    for imp in impacts:
        k = next(k for k in project.squares[0].killas if str(k.number) == imp.killa_number)
        original_area = polygon_area(killa_polygon_points(k, project.grid))
        total = sum(polygon_area(p) for p in imp.remaining_parts + imp.corridor_parts)
        assert abs(total - original_area) < Decimal("0.01")


def test_corridor_ui_actions_add_live_label_storage_conversion_and_cut(window):
    spec_keys = {s[0] for s in mw.ACTION_SPECS}
    for key in ("tool_corridor", "finish_corridor", "cancel_corridor", "apply_corridor_cut",
                "preview_corridor_impact", "add_corridor_killa_step", "delete_selected_corridor"):
        assert key in spec_keys
    assert (key := next(s for s in mw.ACTION_SPECS if s[0] == "tool_corridor"))[3] == "Ctrl+8"
    assert "corridor" in key[2].lower()

    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    window.corridor_name_input.setText("Sambar Road")
    window.corridor_number_input.setText("R-1")
    window.corridor_width_input.setText("10")
    window.corridor_label_interval_input.setText("100")
    window._set_active_tool("corridor")
    assert window.canvas.corridor_drawing_enabled

    window._on_corridor_canvas_points({"points": [
        {"x_karam": "0", "y_karam": "10"},
        {"x_karam": "100", "y_karam": "10"},
    ], "finish": True})
    assert len(window._project.corridors) == 1
    assert window._project.corridors[0].label_interval_karams == Decimal("100")

    # Live label-interval update for the already-created corridor.
    window.corridor_label_interval_input.setText("200")
    window._update_selected_corridor_label_interval()
    assert window._project.corridors[0].label_interval_karams == Decimal("200")

    # Preview remaining karams and apply explicit cut.
    window._preview_corridor_impact()
    assert "remaining" in window.corridor_impact_text.toPlainText()
    assert window.canvas.corridor_impact_overlays
    before = len(window._project.squares[0].killas)
    window._apply_corridor_cut()
    assert len(window._project.squares[0].killas) > before
    assert "Applied corridor cut" in window.corridor_impact_text.toPlainText()

    # Per-killa entry with an explicit width override.
    window.canvas.selected_square = 1
    window.canvas.selected_killa = "1"
    window.corridor_killa_side_input.setCurrentText("North")
    window.corridor_measure_from_input.setCurrentText("West")
    window.corridor_killa_start_input.setText("10")
    window.corridor_width_input.setText("10")
    assert window.corridor_killa_end_input.text() == "20"  # auto: first edge + width
    window.corridor_point_width_input.setText("12")
    window._add_corridor_killa_step()
    assert len(window.canvas.draft_corridor_points) == 1
    pt = window.canvas.draft_corridor_points[0]
    assert pt["width_karam"] == "12"
    assert pt["edge1"] == "10"
    assert pt["edge2"] == "20"
    assert pt["source"] == "killa"
    # draft points history table should show the point
    assert window.corridor_points_list.rowCount() == 1
    window._cancel_corridor()
    assert not window.canvas.corridor_drawing_enabled
    assert window.corridor_points_list.rowCount() == 0

    # Storage conversion both directions.
    window.selected_corridor_index = 0
    window.corridor_storage_input.setCurrentIndex(1)
    assert len(window._project.corridors) == 0
    sym = next(s for s in window._project.symbols if corridor_from_symbol(s))
    assert corridor_from_symbol(sym).label_interval_karams == Decimal("200")
    window.corridor_storage_input.setCurrentIndex(0)
    assert len(window._project.corridors) == 1
    assert window._project.corridors[0].number == "R-1"

    window._delete_selected_corridor()
    assert len(window._project.corridors) == 0
