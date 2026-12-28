"""Tests for drawn corridor selection/highlight and ghost corridor list (Stage C fix)."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from shajra.models.project import CorridorFeature, CorridorPoint, Square
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(mw, "_recent_config_path", lambda: tmp_path / "shajra_recent.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def _add_two_corridors(window):
    window._project.squares = [Square(number=1, grid_row=0, grid_col=0)]
    window._project.corridors = [
        CorridorFeature(
            corridor_type="Road", name="Road A", number="1",
            width_karam=Decimal("10"),
            points=[CorridorPoint(x_karam=Decimal("10"), y_karam=Decimal("10")),
                    CorridorPoint(x_karam=Decimal("90"), y_karam=Decimal("10"))],
        ),
        CorridorFeature(
            corridor_type="Stream", name="Stream B", number="2",
            width_karam=Decimal("10"),
            points=[CorridorPoint(x_karam=Decimal("10"), y_karam=Decimal("60")),
                    CorridorPoint(x_karam=Decimal("90"), y_karam=Decimal("60"))],
        ),
    ]
    window._refresh_corridors_list()
    window._refresh_canvas()


def test_canvas_corridor_hit_test_and_highlight(window):
    _add_two_corridors(window)
    assert window.canvas._hit_test_corridor(window._project, 50.0, 10.0) == 0
    assert window.canvas._hit_test_corridor(window._project, 50.0, 60.0) == 1
    assert window.canvas._hit_test_corridor(window._project, 50.0, 35.0) is None

    window.canvas.selected_corridor_index = 1
    window._refresh_canvas()
    with_highlight = len(window.canvas._scene.items())
    window.canvas.selected_corridor_index = None
    window._refresh_canvas()
    without_highlight = len(window.canvas._scene.items())
    assert with_highlight > without_highlight


def test_clicking_corridor_selects_and_syncs_lists(window):
    _add_two_corridors(window)
    pos = window.canvas.mapFromScene(QPointF(50.0, 60.0))
    event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(pos),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.canvas.mousePressEvent(event)

    assert window.selected_corridor_index == 1
    assert window.canvas.selected_corridor_index == 1
    assert window.corridors_list.currentIndex() == 1
    assert window.ghost_corridor_list.currentRow() == 1
    assert window.corridor_name_input.text() == "Stream B"


def test_ghost_source_corridor_shows_all_corridors_and_two_way_selection(window):
    _add_two_corridors(window)
    window.show()
    window.ghost_source_combo.setCurrentText("Selected corridor")
    assert window.ghost_corridor_list.isVisible()
    assert window.ghost_corridor_list.count() == 2
    assert "Road A" in window.ghost_corridor_list.item(0).text()
    assert "Stream B" in window.ghost_corridor_list.item(1).text()

    window.ghost_corridor_list.setCurrentRow(1)
    assert window.selected_corridor_index == 1
    assert window.canvas.selected_corridor_index == 1
    assert window.corridors_list.currentIndex() == 1

    window.corridors_list.setCurrentIndex(0)
    assert window.selected_corridor_index == 0
    assert window.canvas.selected_corridor_index == 0
    assert window.ghost_corridor_list.currentRow() == 0

    window.ghost_distance_input.setText("12")
    window._add_ghost_overlay()
    assert len(window._project.ghost_overlays) == 1
    assert window._project.ghost_overlays[0].source_type == "corridor"
    assert window._project.ghost_overlays[0].source_corridor_index == 0


def test_load_selected_corridor_points_to_draft_without_error(window):
    _add_two_corridors(window)
    window.corridors_list.setCurrentIndex(1)
    window._load_selected_corridor_points_to_draft()
    assert len(window.canvas.draft_corridor_points) == 2
    assert window.corridor_name_input.text() == "Stream B"


def test_ghost_overlay_properties_apply_and_persist(window):
    _add_two_corridors(window)
    window.ghost_source_combo.setCurrentText("Whole map")
    window.ghost_name_input.setText("G1")
    window.ghost_distance_input.setText("5")
    window.ghost_color_input.setText("#123456")
    window.ghost_opacity_spin.setValue(70)
    window.ghost_line_style_combo.setCurrentText("Dashed")
    window.ghost_label_text_input.setText("My Label")
    window.ghost_label_pos_combo.setCurrentText("Bottom")
    window.ghost_label_cb.setChecked(True)
    window._add_ghost_overlay()
    g = window._project.ghost_overlays[0]
    assert g.opacity == 70
    assert g.line_style == "dashed"
    assert g.label_text == "My Label"
    assert g.label_position == "bottom"
    assert g.dotted is False

    # edit selected
    window.ghost_list.setCurrentRow(0)
    window.ghost_opacity_spin.setValue(25)
    window.ghost_line_style_combo.setCurrentText("Solid")
    window.ghost_label_pos_combo.setCurrentText("Center")
    window._apply_ghost_overlay_changes()
    g2 = window._project.ghost_overlays[0]
    assert g2.opacity == 25
    assert g2.line_style == "solid"
    assert g2.label_position == "center"

    # render should not error
    window._refresh_canvas()
