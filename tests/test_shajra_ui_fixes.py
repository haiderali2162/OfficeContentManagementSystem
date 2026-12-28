"""Regression tests for Shajra UI settings, shortcuts, border units, and drag fixes."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHeaderView,
    QMessageBox,
    QTableWidget,
)

from shajra.models.project import MapLabel
from shajra.services.geometry_service import generate_square
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def test_hover_settings_toggle_color_and_persistence(window, monkeypatch, tmp_path):
    path = tmp_path / "shajra_settings.json"
    monkeypatch.setattr(mw, "_settings_config_path", lambda: path)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)

    defaults = {
        "hover_enabled": True,
        "hover_color": "#E8F0FE",
        "killa_number_size": 7.0,
        "square_number_size": 9.0,
        "numbers_fixed_screen_size": True,
        "hide_empty_killas": False,
        "hide_empty_killas_global": False,
        "square_no_on_each_killa": False,
        "ghost_live_apply": False,
        "panel_presets": {},
        "last_panel_preset": "",
    }
    assert mw._load_ui_settings() == defaults
    orig_exec = QDialog.exec
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    try:
        window._open_settings_dialog()
    finally:
        monkeypatch.setattr(QDialog, "exec", orig_exec)

    assert window._ui_settings == defaults
    assert "#E8F0FE" in window.styleSheet()

    window._ui_settings = {**defaults, "hover_enabled": False, "hover_color": "#FF0000"}
    mw._save_ui_settings(window._ui_settings)
    assert mw._load_ui_settings() == window._ui_settings

    window._apply_hover_styles()
    assert window.styleSheet() == ""

    window._ui_settings = {**defaults, "hover_enabled": True, "hover_color": "#FF0000"}
    window._apply_hover_styles()
    assert "#FF0000" in window.styleSheet()
    assert window.styleSheet().count("#FF0000") >= 2


def test_shortcuts_dialog_has_resizable_wide_shortcut_column(window, monkeypatch):
    captured = {}
    orig_exec = QDialog.exec

    def fake_exec(self):
        captured["dlg"] = self
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    try:
        window._open_shortcuts_dialog()
    finally:
        monkeypatch.setattr(QDialog, "exec", orig_exec)

    table = captured["dlg"].findChild(QTableWidget)
    assert table.columnWidth(2) >= 250
    header = table.horizontalHeader()
    assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.Interactive
    assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.Interactive
    assert table.item(0, 2).toolTip() is not None


def test_double_shift_requires_two_clean_presses_within_1500ms(window, monkeypatch):
    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(window, "_open_command_palette", lambda: calls.append(1))

    def reset():
        calls.clear()
        window._last_shift_press.invalidate()

    def shift_press(mods=Qt.KeyboardModifier.ShiftModifier, right=True):
        scan, vk, native_mods = (54, 0xA1, 0x02000000) if right else (42, 0xA0, 0x01000000)
        return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Shift, mods, scan, vk, native_mods)

    def key_press(key, mods=Qt.KeyboardModifier.NoModifier):
        return QKeyEvent(QEvent.Type.KeyPress, key, mods)

    def key_release(key, mods=Qt.KeyboardModifier.NoModifier):
        return QKeyEvent(QEvent.Type.KeyRelease, key, mods)

    def clean_double_shift():
        window.eventFilter(app, shift_press())
        window.eventFilter(app, key_release(Qt.Key.Key_Shift))
        window.eventFilter(app, shift_press())
        window.eventFilter(app, key_release(Qt.Key.Key_Shift))

    # A single right Shift press does not open the palette.
    reset()
    window.eventFilter(app, shift_press())
    window.eventFilter(app, key_release(Qt.Key.Key_Shift))
    assert not calls

    # Two left Shifts never open the palette.
    reset()
    for _ in range(2):
        window.eventFilter(app, shift_press(right=False))
        window.eventFilter(app, key_release(Qt.Key.Key_Shift))
    assert not calls

    # Two clean right Shift presses open the palette once.
    reset()
    clean_double_shift()
    assert calls == [1]

    # Control+Shift is not a standalone Shift press and must not arm detection.
    reset()
    window.eventFilter(app, key_press(Qt.Key.Key_Control))
    window.eventFilter(app, shift_press(Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
    window.eventFilter(app, key_release(Qt.Key.Key_Shift, Qt.KeyboardModifier.ControlModifier))
    window.eventFilter(app, key_release(Qt.Key.Key_Control))
    assert not calls
    window.eventFilter(app, shift_press())
    window.eventFilter(app, key_release(Qt.Key.Key_Shift))
    assert not calls

    # Any intervening key invalidates the first Shift press.
    reset()
    window.eventFilter(app, shift_press())
    window.eventFilter(app, key_release(Qt.Key.Key_Shift))
    window.eventFilter(app, key_press(Qt.Key.Key_A))
    window.eventFilter(app, key_release(Qt.Key.Key_A))
    window.eventFilter(app, shift_press())
    assert not calls

    # Timeout over 1500 ms also invalidates the first press.
    class SlowTimer:
        def __init__(self):
            self.valid = False
            self.ms = 0

        def isValid(self):
            return self.valid

        def elapsed(self):
            return self.ms

        def invalidate(self):
            self.valid = False

        def restart(self):
            self.valid = True
            self.ms = 1600

    reset()
    window._last_shift_press = SlowTimer()
    clean_double_shift()
    assert not calls


def test_border_units_scope_step_and_toggle(window):
    assert window.canvas.border_unit_scope == "off"
    assert window.border_scope_input.currentText() == "Off"

    window._set_border_scope("all")
    assert window.canvas.border_unit_scope == "all"
    assert window.border_scope_input.currentText() == "Complete map"

    window._set_border_scope("selected_square")
    window._toggle_measurements()
    assert window.canvas.border_unit_scope == "off"
    window._toggle_measurements()
    assert window.canvas.border_unit_scope == "selected_square"

    window._on_border_step_changed(10)
    assert window.canvas.border_unit_step_karams == Decimal("10")

    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    window.canvas.selected_square = 1
    window.canvas.selected_killa = "1/1"
    window._set_border_scope("selected_killa")
    window._refresh_canvas()
    assert window.canvas.border_unit_scope == "selected_killa"
    assert len(window.canvas._scene.items()) > 0


def test_label_resize_drag_does_not_raise_unbound_decimal(window):
    window._set_active_tool("move")
    window._project.labels.append(MapLabel(text="Hi", x_karam=Decimal("1"), y_karam=Decimal("1")))
    window.canvas.selected_label_index = 0
    window.canvas._drag_label_handle = ("resize", 0)
    window.canvas._drag_label_last_scene = (1.0, 1.0)
    window._refresh_canvas()

    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(50, 50),
        QPointF(50, 50),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.canvas.mouseMoveEvent(event)
    assert isinstance(window._project.labels[0].box_width_karam, Decimal)
    assert window._project.labels[0].box_height_karam >= Decimal("1")
