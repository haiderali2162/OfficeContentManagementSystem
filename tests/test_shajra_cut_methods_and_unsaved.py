"""Tests for selectable corridor cut methods and unsaved-document protection."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from shajra.services.corridor_service import compute_corridor_impacts
from shajra.services.geometry_service import generate_square, killa_polygon_points, polygon_area
from shajra.services.project_store import project_from_dict
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def _sample_project():
    """Load the developer's read-only diagnostic project (never written to)."""
    data = json.loads((Path(__file__).resolve().parents[1] / "shajra" / "with_distorted_killa.json").read_text(encoding="utf-8"))
    return project_from_dict(data)


def _restore_uncut_square_one(project):
    project.squares[0] = generate_square(1, 0, 0, project.grid)


def test_cut_methods_on_distorted_sample_geometry():
    project = _sample_project()
    _restore_uncut_square_one(project)
    corridor = project.corridors[0]
    assert len(corridor.points) == 5  # V-shaped road through square 1

    centerline = compute_corridor_impacts(project, corridor, cut_method="centerline")
    by_killa = {imp.killa_number: len(imp.remaining_parts) for imp in centerline}
    # Matches the expected 2 clean sub-sections for killa 12 (and killa 11).
    assert by_killa == {"11": 2, "12": 2}
    for imp in centerline:
        k = next(kk for kk in project.squares[0].killas if str(kk.number) == imp.killa_number)
        original = polygon_area(killa_polygon_points(k, project.grid))
        assert abs(sum(polygon_area(p) for p in imp.remaining_parts) - original) < Decimal("0.01")

    detailed = compute_corridor_impacts(project, corridor, cut_method="detailed")
    assert next(i for i in detailed if i.killa_number == "12").remaining_parts and len(
        next(i for i in detailed if i.killa_number == "12").remaining_parts
    ) >= 6  # previous method preserved for comparison
    merged = compute_corridor_impacts(project, corridor, cut_method="merged")
    assert next(i for i in merged if i.killa_number == "12").remaining_parts


def test_ui_cut_method_selection_applies_two_parts_for_killa_12(window, monkeypatch):
    window._project = _sample_project()
    _restore_uncut_square_one(window._project)
    window._load_project_to_form()
    window._refresh_corridors_list()
    window.corridors_list.setCurrentIndex(0)
    assert window.corridor_cut_method_input.currentText().startswith("Centerline")
    assert window._corridor_cut_method() == "centerline"

    window._apply_corridor_cut()
    sq = window._project.squares[0]
    parts_12 = [k for k in sq.killas if str(k.number) == "12" or str(k.number).startswith("12-")]
    assert len(parts_12) == 2
    # Selecting centerline method ignores corner-only touches (10, 19 untouched).
    assert not any(str(k.number).startswith(("10-", "19-")) for k in sq.killas)
    assert "Applied corridor cut" in window.corridor_impact_text.toPlainText()

    # Legacy method remains selectable.
    window.corridor_cut_method_input.setCurrentText("Detailed strip cut (previous method)")
    assert window._corridor_cut_method() == "detailed"
    window.corridor_cut_method_input.setCurrentText("Merged strip cleanup")
    assert window._corridor_cut_method() == "merged"


def test_unsaved_changes_warns_on_close_and_can_save(window, monkeypatch, tmp_path):
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()  # untouched blank document closes without prompt

    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    window._refresh_canvas()
    assert window._is_dirty()
    assert window.windowTitle().endswith("*")

    prompts = []
    out = tmp_path / "saved.shajra.json"
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: (prompts.append(a), QMessageBox.StandardButton.Save)[1])
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    event = QCloseEvent()
    window.closeEvent(event)
    assert len(prompts) == 1
    assert "unsaved changes" in str(prompts[0][1]).lower()
    assert event.isAccepted()
    assert out.exists()
    assert not window._is_dirty()
    assert not window.windowTitle().endswith("*")


def test_unsaved_changes_cancel_keeps_document_open(window, monkeypatch):
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert window._is_dirty()

    # Discard allows closing.
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Discard)
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()


def test_new_and_open_respect_unsaved_prompt(window, monkeypatch, tmp_path):
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    window._new_project()
    assert len(window._project.squares) == 1  # cancelled: no reset

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Discard)
    window._new_project()
    assert not window._project.squares
    assert not window._is_dirty()

    # Open another file after edits; discard prompt clears dirty state.
    src = tmp_path / "other.json"
    src.write_text(json.dumps({"schema_version": 1, "metadata": {"village": "Test"}, "scale": {"karams_per_inch": "40", "karam_feet": "5.5"}}), encoding="utf-8")
    window._project.squares.append(generate_square(1, 0, 0, window._project.grid))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(src), ""))
    window._open_project()
    assert window._current_path == src
    assert not window._is_dirty()
