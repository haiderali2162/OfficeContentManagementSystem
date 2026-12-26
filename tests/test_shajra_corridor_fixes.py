"""Regression tests for corridor-cut selection, corner entry, and draft editing."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from shajra.models.project import CorridorFeature, CorridorPoint
from shajra.services.corridor_service import corner_offset_geometry
from shajra.services.geometry_service import generate_square, killa_polygon_points, locate_point
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def test_border_units_with_dict_polygon_points_no_keyerror(window):
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    k = window._project.squares[0].killas[0]
    k.polygon_points = [{"x": "0", "y": "0"}, {"x": "20", "y": "0"},
                        {"x": "20", "y": "36"}, {"x": "0", "y": "36"}]
    window._set_border_scope("all")
    window._toggle_measurements(True)
    window._refresh_canvas()
    assert window.canvas.border_unit_scope == "all"


def test_corner_offset_geometry_nw_example():
    poly = [(Decimal("0"), Decimal("0")), (Decimal("20"), Decimal("0")),
            (Decimal("20"), Decimal("36")), (Decimal("0"), Decimal("36"))]
    a, b, span, desc = corner_offset_geometry(
        poly, (Decimal("0"), Decimal("0")), "NW", Decimal("5"), Decimal("5")
    )
    assert a == (Decimal("5"), Decimal("0"))
    assert b == (Decimal("0"), Decimal("5"))
    assert abs(span - Decimal("7.0710678")) < Decimal("0.001")
    assert "NW corner" in desc

    a2, b2, span2, _desc2 = corner_offset_geometry(
        poly, (Decimal("0"), Decimal("0")), "NW", Decimal("5"), Decimal("5"), Decimal("10")
    )
    assert abs(span2 - Decimal("10")) < Decimal("0.000001")
    assert a2[0] > a[0] and b2[1] > b[1]


def test_corner_offset_ui_adds_two_points_and_preview(window):
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    window.canvas.selected_square = 1
    window.canvas.selected_killa = "1"
    window.corridor_step_mode_input.setCurrentText("Corner offset")
    assert not window.corridor_corner_widget.isHidden()
    window.corridor_corner_input.setCurrentText("NW (North-West)")
    window.corridor_corner_offset1_input.setText("5")
    window.corridor_corner_offset2_input.setText("5")
    window.corridor_corner_length_input.setText("10")
    window._update_corner_offset_preview()
    assert "10.00 karam" in window.corridor_corner_preview_label.text()
    window._add_corridor_killa_step()
    pts = window.canvas.draft_corridor_points
    assert len(pts) == 2
    assert pts[0]["source"] == "corner"
    assert "NW" in window.statusBar().currentMessage() or "corner" in window.statusBar().currentMessage()


def test_corridor_cut_no_extra_corridor_killas_and_selectable_after_merge(window):
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    sq = window._project.squares[0]
    before_names = {str(k.number) for k in sq.killas}
    c = CorridorFeature(
        corridor_type="Road", name="Road", number="R-1", width_karam=Decimal("10"),
        points=[CorridorPoint(x_karam=Decimal("100"), y_karam=Decimal("0")),
                CorridorPoint(x_karam=Decimal("100"), y_karam=Decimal("180"))],
    )
    window._project.corridors.append(c)
    window._refresh_corridors_list()
    window.corridors_list.setCurrentIndex(0)
    window._apply_corridor_cut()
    # No "-corridorN" strip killas should be created.
    assert all("-corridor" not in str(k.number) for k in sq.killas)
    assert len(sq.killas) > len(before_names)
    # All resulting killas have unique numbers and are selectable via locate_point.
    nums = [str(k.number) for k in sq.killas]
    assert len(nums) == len(set(nums))
    for k in sq.killas:
        poly = killa_polygon_points(k, window._project.grid)
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        found_sq, found_k = locate_point(window._project, cx, cy)
        assert found_sq == 1 and found_k == str(k.number)
    # Merge two remaining parts without entering a custom name; merged killa is selectable.
    window.canvas.selected_square = 1
    window.canvas.selected_cells = {(1, nums[0]), (1, nums[1])}
    window.custom_killa_number_input.clear()
    window._merge_selected_killas()
    merged = window._get_killa(1, window.canvas.selected_killa)
    assert merged is not None
    assert merged.polygon_points
    all_nums = [str(k.number) for k in sq.killas]
    assert len(all_nums) == len(set(all_nums))
    cx = sum(Decimal(str(p["x"])) for p in merged.polygon_points) / len(merged.polygon_points)
    cy = sum(Decimal(str(p["y"])) for p in merged.polygon_points) / len(merged.polygon_points)
    assert locate_point(window._project, cx, cy) == (1, str(merged.number))


def test_draft_point_undo_redo_covers_corridor_and_line(window):
    window._set_active_tool("corridor")
    window.canvas.draft_corridor_points = [{"x_karam": "1", "y_karam": "1"}, {"x_karam": "2", "y_karam": "2"}]
    assert window.canvas.pop_last_draft_point()
    assert len(window.canvas.draft_corridor_points) == 1
    assert window.canvas.redo_draft_point()
    assert len(window.canvas.draft_corridor_points) == 2
    window._undo_action()
    assert len(window.canvas.draft_corridor_points) == 1
    window._redo_action()
    assert len(window.canvas.draft_corridor_points) == 2

    window._set_active_tool("line")
    window.canvas.draft_line_points = [{"x_karam": "1", "y_karam": "1"}, {"x_karam": "2", "y_karam": "2"}]
    window._undo_action()
    assert len(window.canvas.draft_line_points) == 1
    window._redo_action()
    assert len(window.canvas.draft_line_points) == 2
