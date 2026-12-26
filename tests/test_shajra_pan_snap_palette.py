"""Tests for right-Shift command palette, Photoshop-style pan, and toolbar snap."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from shajra.models.project import MapGuide
from shajra.services.geometry_service import generate_square
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    app = QApplication.instance() or QApplication([])
    w = mw.MainWindow()
    w._project.squares.append(generate_square(1, 0, 0, w._project.grid))
    w._refresh_canvas()
    w.show()
    QApplication.processEvents()
    w.canvas.fit_project()
    w.canvas.scale(4, 4)
    w.canvas._zoom = 4.0
    QApplication.processEvents()
    return w


def _shift_event(event_type, vk, scan=0, native_mods=0):
    return QKeyEvent(
        event_type, Qt.Key.Key_Shift, Qt.KeyboardModifier.ShiftModifier,
        scan, vk, native_mods,
    )


def _mouse(event_type, x, y, button, buttons):
    return QMouseEvent(event_type, QPointF(x, y), button, buttons, Qt.KeyboardModifier.NoModifier)


def _press_right_shift(w):
    w.eventFilter(w, _shift_event(QEvent.Type.KeyPress, 0x10, 54, 0x02000000))


def test_command_palette_requires_two_right_shifts_within_1500ms(window, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "_open_command_palette", lambda: opened.append(1))

    # Two left Shifts (windows VK_LSHIFT or left scan code) never open it.
    for etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
        window.eventFilter(window, _shift_event(etype, 0xA0, 42, 0x01000000))
    assert opened == []

    # Single right Shift press+release does not open it.
    window._last_shift_press.invalidate()
    _press_right_shift(window)
    window.eventFilter(window, _shift_event(QEvent.Type.KeyRelease, 0x10, 54, 0x02000000))
    assert opened == []

    # Another key in between cancels the gesture.
    window.eventFilter(
        window,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"),
    )
    _press_right_shift(window)
    assert opened == []

    # Two standalone right Shifts within 1500 ms open it once.
    window.eventFilter(window, _shift_event(QEvent.Type.KeyRelease, 0x10, 54, 0x02000000))
    _press_right_shift(window)
    assert len(opened) == 1

    # After palette opens, the gesture timer is cleared.
    _press_right_shift(window)
    assert len(opened) == 1

    # Expired timer (> 1500 ms) does not open it.
    window._last_shift_press.invalidate()
    _press_right_shift(window)
    window._last_shift_press.elapsed = lambda: 1501  # type: ignore[method-assign]
    _press_right_shift(window)
    assert len(opened) == 1


def test_space_hold_and_hand_tool_pan_while_drawing_without_adding_points(window):
    for tool in ("line", "corridor"):
        window._set_active_tool(tool)
        sb = window.canvas.horizontalScrollBar()
        before = sb.value()
        press = _mouse(QMouseEvent.Type.MouseButtonPress, 100, 100,
                       Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        move = _mouse(QMouseEvent.Type.MouseMove, 160, 100,
                      Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        release = _mouse(QMouseEvent.Type.MouseButtonRelease, 160, 100,
                         Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)

        window.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
        assert window.canvas._space_held is True
        window.canvas.mousePressEvent(press)
        window.canvas.mouseMoveEvent(move)
        window.canvas.mouseReleaseEvent(release)
        window.canvas.keyReleaseEvent(QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
        assert sb.value() != before
        assert window.canvas._space_held is False
        assert window.canvas._panning is False
        assert window.canvas.draft_line_points == []
        assert window.canvas.draft_corridor_points == []

        # Release Space -> normal click adds a snapped point again.
        window.canvas.mousePressEvent(press)
        window.canvas.mouseReleaseEvent(release)
        if tool == "line":
            assert len(window.canvas.draft_line_points) == 1
            window.canvas.draft_line_points = []
        else:
            assert len(window.canvas.draft_corridor_points) == 1
            window.canvas.draft_corridor_points = []

    # Explicit Hand tool (H) pans on plain left-drag.
    window._set_active_tool("hand")
    assert window.canvas.hand_tool_enabled is True
    sb = window.canvas.horizontalScrollBar()
    before = sb.value()
    press = _mouse(QMouseEvent.Type.MouseButtonPress, 100, 100,
                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    move = _mouse(QMouseEvent.Type.MouseMove, 160, 100,
                  Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    release = _mouse(QMouseEvent.Type.MouseButtonRelease, 160, 100,
                     Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    window.canvas.mousePressEvent(press)
    window.canvas.mouseMoveEvent(move)
    window.canvas.mouseReleaseEvent(release)
    assert sb.value() != before
    assert window.canvas.hand_tool_enabled is True

    # Hand tool is registered with shortcut H and listed in actions.
    keys = [key for key, _l, _kw, _d in mw.ACTION_SPECS]
    assert "tool_hand" in keys
    assert mw.DEFAULT_SHORTCUTS["tool_hand"] == "H"
    assert window._action_handlers()["tool_hand"] is not None


def test_toolbar_snap_toggle_syncs_panel_canvas_and_disables_guide_snap(window):
    assert window.action_snap.isChecked() is True
    assert window.snap_enabled_input.isChecked() is True
    assert window.canvas.snap_karams == Decimal("1.0000")

    window.action_snap.trigger()
    assert window.action_snap.isChecked() is False
    assert window.snap_enabled_input.isChecked() is False
    assert window.canvas.snap_karams is None

    # Even with a guide and "Snap to guides" enabled, snap OFF means free placement.
    window._project.guides.append(MapGuide(orientation="vertical", position_karam=Decimal("18.4")))
    window.canvas.show_guides = True
    window.canvas.snap_to_guides = True
    assert window.canvas._snap_axis(Decimal("18.37"), "x") == Decimal("18.37")

    window.action_snap.trigger()
    assert window.action_snap.isChecked() is True
    assert window.snap_enabled_input.isChecked() is True
    assert window.canvas.snap_karams == Decimal("1.0000")
    assert window.canvas._snap_axis(Decimal("18.37"), "x") == Decimal("18.4")  # guide wins within tol

    # Panel checkbox also keeps toolbar action in sync.
    window.snap_enabled_input.setChecked(False)
    assert window.action_snap.isChecked() is False

    # Command palette / shortcuts registry includes snap toggle with unique default.
    assert "toggle_snap_enabled" in [k for k, _l, _kw, _d in mw.ACTION_SPECS]
    assert window._action_handlers()["toggle_snap_enabled"] is not None
    window._action_handlers()["toggle_snap_enabled"]()
    assert window.action_snap.isChecked() is True
    assert mw.DEFAULT_SHORTCUTS["toggle_snap_enabled"] == "Ctrl+Shift+X"


def test_snap_applies_to_point_line_and_corridor_clicks_with_feedback(window):
    window._set_active_tool("line")
    vp = window.canvas.viewportTransform().map(QPointF(18.37, 27.82))
    click = _mouse(QMouseEvent.Type.MouseButtonPress, float(vp.x()), float(vp.y()),
                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    move = _mouse(QMouseEvent.Type.MouseMove, float(vp.x()), float(vp.y()),
                  Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)

    window.canvas.mouseMoveEvent(move)
    assert window.canvas._snap_indicator is not None
    window.canvas.mousePressEvent(click)
    assert window.canvas.draft_line_points[-1]["x_karam"] == "18"
    assert window.canvas.draft_line_points[-1]["y_karam"] == "28"
    assert "Snap: 18, 28 karams" in window.cursor_label.text()

    window.action_snap.trigger()  # OFF
    assert window.canvas._snap_indicator is None
    window.canvas.draft_line_points = []
    window.canvas.mouseMoveEvent(move)
    window.canvas.mousePressEvent(click)
    pt = window.canvas.draft_line_points[-1]
    assert Decimal(pt["x_karam"]) != Decimal("18")
    assert pt["snap_karams"] == ""

    window.action_snap.trigger()  # ON
    window._set_active_tool("corridor")
    window.canvas.draft_corridor_points = []
    window.canvas.mousePressEvent(click)
    assert window.canvas.draft_corridor_points[-1]["x_karam"] == "18"
    assert window.canvas.draft_corridor_points[-1]["y_karam"] == "28"

    # Invalid step -> snap disabled with clear status message, no silent grid snap.
    window.snap_step_input.setText("0")
    assert window.canvas.snap_karams is None
    assert "invalid" in window.statusBar().currentMessage().lower()
