"""Tests for Shajra Map Layers (Stage B)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from shajra.models.project import CorridorFeature, CorridorPoint, MapGuide, MapLabel, MapLayer, ShajraProject, Square, VillageSymbol
from shajra.services.project_store import load_project, project_from_dict, project_to_dict, save_project
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(mw, "_recent_config_path", lambda: tmp_path / "shajra_recent.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def test_project_store_round_trip_preserves_layers_and_object_layer_ids(tmp_path):
    project = ShajraProject()
    project.squares = [Square(number=1, grid_row=0, grid_col=0)]
    project.layers = [MapLayer(layer_id="L1", name="Roads", visible=False, locked=True, opacity=40, apply_to_base=True)]
    project.active_layer_id = "L1"
    project.symbols = [VillageSymbol(symbol_type="Road", layer_id="L1")]
    project.labels = [MapLabel(text="Hello", layer_id="L1")]
    project.corridors = [CorridorFeature(name="Canal", points=[CorridorPoint(0, 0), CorridorPoint(10, 0)], layer_id="L1")]
    project.guides = [MapGuide(orientation="vertical", position_karam=5, layer_id="L1")]

    path = tmp_path / "layered.shajra.json"
    save_project(project, path)
    loaded = load_project(path)

    assert loaded.active_layer_id == "L1"
    assert len(loaded.layers) == 1
    layer = loaded.layers[0]
    assert layer.layer_id == "L1"
    assert layer.name == "Roads"
    assert layer.visible is False
    assert layer.locked is True
    assert layer.opacity == 40
    assert layer.apply_to_base is True
    assert loaded.symbols[0].layer_id == "L1"
    assert loaded.labels[0].layer_id == "L1"
    assert loaded.corridors[0].layer_id == "L1"
    assert loaded.guides[0].layer_id == "L1"

    # Backward compat: old dict without layers loads fine.
    old = project_to_dict(project)
    old.pop("layers", None)
    old.pop("active_layer_id", None)
    for key in ("symbols", "labels", "corridors", "guides"):
        for item in old.get(key, []):
            item.pop("layer_id", None)
    loaded_old = project_from_dict(old)
    assert loaded_old.layers == []
    assert loaded_old.active_layer_id == ""
    assert loaded_old.symbols[0].layer_id == ""


def test_canvas_hides_overlay_layer_and_can_hide_base_when_apply_to_base(window):
    p = window._project
    p.squares = [Square(number=1, grid_row=0, grid_col=0)]
    p.layers = [
        MapLayer(layer_id="BASE", name="Base", visible=True, apply_to_base=True),
        MapLayer(layer_id="OV", name="Overlay", visible=True, apply_to_base=False),
    ]
    p.active_layer_id = "OV"
    p.symbols = [VillageSymbol(symbol_type="Road", points=[{"x_karam": "1", "y_karam": "1", "size_karams": "4"}], layer_id="OV")]

    window._refresh_canvas()
    base_items = len(window.canvas._scene.items())
    assert base_items > 0

    # Hiding overlay layer removes symbol items but keeps base.
    p.layers[1].visible = False
    window._refresh_canvas()
    hidden_overlay_items = len(window.canvas._scene.items())
    assert hidden_overlay_items < base_items
    assert hidden_overlay_items > 0

    # Hiding base-applying layer hides squares/killas/base grid.
    p.layers[1].visible = True
    p.layers[0].visible = False
    window._refresh_canvas()
    hidden_base_items = len(window.canvas._scene.items())
    assert hidden_base_items < hidden_overlay_items


def test_layer_ui_adds_layer_and_shows_apply_to_base_icon(window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Roads", True))
    window._add_map_layer()
    assert len(window._project.layers) == 1
    layer = window._project.layers[0]
    assert layer.name == "Roads"
    assert window._project.active_layer_id == layer.layer_id

    # Toggle apply-to-base and confirm icon/text is shown.
    window.layers_list.setCurrentRow(0)
    window.layer_apply_base_cb.setChecked(True)
    assert window._project.layers[0].apply_to_base is True
    item_text = window.layers_list.item(0).text()
    assert "[BASE]" in item_text  # icon when also applied to base grid/killas

    # New label gets active layer id.
    window.label_text_input.setPlainText("Test")
    window._add_label_at_default()
    assert window._project.labels[-1].layer_id == layer.layer_id
