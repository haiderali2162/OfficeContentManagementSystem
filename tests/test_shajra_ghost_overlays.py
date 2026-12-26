"""Tests for Shajra ghost map / offset copy (Stage C)."""

from __future__ import annotations

import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from shajra.models.project import GhostOverlay, ShajraProject, Square
from shajra.services.project_store import load_project, project_from_dict, project_to_dict, save_project
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(mw, "_recent_config_path", lambda: tmp_path / "shajra_recent.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def test_project_store_round_trip_preserves_ghost_overlays(tmp_path):
    p = ShajraProject()
    p.squares = [Square(number=1, grid_row=0, grid_col=0)]
    p.ghost_overlays = [GhostOverlay(ghost_id="g1", name="Whole", source_type="whole_map", direction="E", distance_karams=Decimal("10"), unit="karam", dotted=True, show_distance_label=True, draw_target=True)]
    out = tmp_path / "g.json"
    save_project(p, out)
    loaded = load_project(out)
    assert len(loaded.ghost_overlays) == 1
    g = loaded.ghost_overlays[0]
    assert g.ghost_id == "g1"
    assert g.source_type == "whole_map"
    assert g.direction == "E"
    assert str(g.distance_karams) == "10"
    assert g.draw_target is True

    # backward compat
    d = project_to_dict(p)
    d.pop("ghost_overlays", None)
    old = project_from_dict(d)
    assert old.ghost_overlays == []


def test_ghost_whole_map_renders_and_offset_draw_target_shifts_label(window):
    p = window._project
    p.squares = [Square(number=1, grid_row=0, grid_col=0)]
    window._refresh_canvas()
    base = len(window.canvas._scene.items())

    p.ghost_overlays = [GhostOverlay(ghost_id="g1", name="Ghost", source_type="whole_map", direction="E", distance_karams=Decimal("5"), unit="karam", visible=True, dotted=True, show_distance_label=True)]
    window._refresh_canvas()
    assert len(window.canvas._scene.items()) > base

    # option C: active draw target offsets new labels
    p.ghost_overlays[0].draw_target = True
    window.label_text_input.setPlainText("T")
    window._create_label_at(Decimal("10"), Decimal("20"))
    lbl = p.labels[-1]
    assert str(lbl.x_karam) == "15"
    assert str(lbl.y_karam) == "20"
