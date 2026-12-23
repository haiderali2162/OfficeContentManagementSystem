"""Rich text / text layer style tests for Aks Masavi Shajra."""

from __future__ import annotations

import json
import os
from decimal import Decimal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from shajra.models.project import MapLabel, ShajraProject
from shajra.services.label_style import (
    LABEL_STYLE_DEFAULTS,
    label_from_dict,
    normalize_label_style,
)
from shajra.services.project_store import load_project, save_project
from shajra.ui.label_render import TextLabelItem, label_scene_bounding_rect, label_font


def test_normalize_label_style_defaults_and_clamping():
    defaults = normalize_label_style({})
    assert defaults == LABEL_STYLE_DEFAULTS
    clamped = normalize_label_style(
        {
            "font_size": -5,
            "rotation": 999,
            "align": "BAD",
            "caps": "upper",
            "vertical_align": "super",
            "letter_spacing": "9999",
            "line_spacing": 0,
            "horizontal_scale": 999,
            "opacity": -10,
            "outline_width": -2,
            "shadow_blur": 999,
            "background_opacity": 500,
            "padding": -1,
            "color": "not-a-color",
            "outline_color": "#00FF00",
            "visible": False,
            "locked": True,
            "layer_name": "Village title",
        }
    )
    assert clamped["font_size"] == 1.0
    assert clamped["rotation"] == 360.0
    assert clamped["align"] == "left"
    assert clamped["caps"] == "upper"
    assert clamped["vertical_align"] == "super"
    assert clamped["letter_spacing"] == 200.0
    assert clamped["line_spacing"] == 0.2
    assert clamped["horizontal_scale"] == 400
    assert clamped["opacity"] == 0
    assert clamped["outline_width"] == 0.0
    assert clamped["shadow_blur"] == 50.0
    assert clamped["background_opacity"] == 100
    assert clamped["padding"] == 0.0
    assert clamped["color"] == "#111827"
    assert clamped["outline_color"] == "#00FF00"
    assert clamped["visible"] is False
    assert clamped["locked"] is True
    assert clamped["layer_name"] == "Village title"


def test_rich_label_survives_project_round_trip(tmp_path):
    project = ShajraProject()
    project.labels.append(
        MapLabel(
            text="North\nBoundary",
            x_karam=Decimal("3"),
            y_karam=Decimal("5"),
            font_family="Times New Roman",
            font_size=18.0,
            bold=True,
            italic=True,
            color="#CC0000",
            rotation=30.0,
            align="center",
            underline=True,
            strike_out=True,
            caps="small",
            vertical_align="sub",
            letter_spacing=1.5,
            line_spacing=1.4,
            horizontal_scale=120,
            opacity=75,
            outline_color="#FFFFFF",
            outline_width=1.5,
            shadow_color="#000000",
            shadow_offset_x=2.0,
            shadow_offset_y=3.0,
            shadow_blur=4.0,
            background_color="#FFF3CD",
            background_opacity=60,
            padding=4.0,
            locked=True,
            visible=False,
            layer_name="Title layer",
        )
    )
    path = save_project(project, tmp_path / "rich_labels.json")
    loaded = load_project(path)
    assert len(loaded.labels) == 1
    lbl = loaded.labels[0]
    assert lbl.text == "North\nBoundary"
    assert lbl.x_karam == Decimal("3")
    assert lbl.y_karam == Decimal("5")
    assert lbl.font_family == "Times New Roman"
    assert lbl.font_size == 18.0
    assert lbl.bold is True and lbl.italic is True
    assert lbl.color == "#CC0000"
    assert lbl.rotation == 30.0
    assert lbl.align == "center"
    assert lbl.underline is True and lbl.strike_out is True
    assert lbl.caps == "small" and lbl.vertical_align == "sub"
    assert lbl.letter_spacing == 1.5 and lbl.line_spacing == 1.4
    assert lbl.horizontal_scale == 120 and lbl.opacity == 75
    assert lbl.outline_color == "#FFFFFF" and lbl.outline_width == 1.5
    assert lbl.shadow_color == "#000000"
    assert (lbl.shadow_offset_x, lbl.shadow_offset_y, lbl.shadow_blur) == (2.0, 3.0, 4.0)
    assert lbl.background_color == "#FFF3CD" and lbl.background_opacity == 60
    assert lbl.padding == 4.0
    assert lbl.locked is True and lbl.visible is False
    assert lbl.layer_name == "Title layer"


def test_legacy_label_json_without_style_fields_loads_with_defaults(tmp_path):
    path = tmp_path / "legacy_label.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "labels": [
                    {
                        "text": "Old label",
                        "x_karam": "1",
                        "y_karam": "2",
                        "font_family": "Arial",
                        "font_size": 12,
                        "bold": True,
                        "italic": False,
                        "color": "#222222",
                        "rotation": 0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = load_project(path)
    assert len(loaded.labels) == 1
    lbl = loaded.labels[0]
    assert lbl.text == "Old label"
    assert lbl.bold is True and lbl.font_size == 12.0
    legacy_fields = {"font_family", "font_size", "bold", "italic", "color", "rotation"}
    for key, value in LABEL_STYLE_DEFAULTS.items():
        if key not in legacy_fields:
            assert getattr(lbl, key) == value, key


def test_label_from_dict_rejects_invalid_label():
    try:
        label_from_dict("not an object")
    except ValueError:
        return
    raise AssertionError("Expected ValueError for non-object label")


def test_text_label_item_renders_multiline_rich_style():
    app = QApplication.instance() or QApplication([])
    lbl = MapLabel(
        text="Line one\nLine two",
        x_karam=Decimal("5"),
        y_karam=Decimal("7"),
        font_size=14.0,
        bold=True,
        underline=True,
        caps="upper",
        align="center",
        line_spacing=1.5,
        letter_spacing=1.0,
        horizontal_scale=110,
        opacity=80,
        padding=3.0,
        outline_color="#FFFFFF",
        outline_width=1.0,
        shadow_color="#000000",
        shadow_offset_x=2.0,
        shadow_offset_y=2.0,
        shadow_blur=2.0,
        background_color="#FFF3CD",
        background_opacity=50,
        rotation=15.0,
    )
    font = label_font(lbl)
    assert font.bold() and font.underline()
    assert font.letterSpacing() == 1.0
    item = TextLabelItem(lbl)
    br = item.boundingRect()
    assert br.width() > 0 and br.height() > 0
    rect = label_scene_bounding_rect(lbl)
    assert rect.width() > 0 and rect.height() > 0
    assert rect.contains(5.0, 8.0)
    app.processEvents()


def test_rich_text_actions_and_locks_in_main_window(monkeypatch):
    from shajra.ui import main_window as mw

    def _no_modal(parent, title, text, *args, **kwargs):
        raise RuntimeError(f"{title}: {text}")

    monkeypatch.setattr(QMessageBox, "warning", _no_modal)
    w = mw.MainWindow()
    assert [w.text_style_tabs.tabText(i) for i in range(w.text_style_tabs.count())] == [
        "Text",
        "Character",
        "Paragraph",
        "Effects / Layer",
    ]
    w.label_text_input.setPlainText("Village\nMap")
    w.label_layer_name_input.setText("Title")
    w.label_caps_input.setCurrentText("UPPERCASE")
    w.label_align_input.setCurrentText("Center")
    w.label_opacity_input.setValue(60)
    w.label_outline_color_input.setText("#FFFFFF")
    w.label_outline_width_input.setValue(1.0)
    w._create_label_at(0, 0)
    lbl = w._project.labels[0]
    assert lbl.caps == "upper" and lbl.align == "center"
    assert lbl.opacity == 60 and lbl.outline_width == 1.0
    assert lbl.layer_name == "Title" and lbl.text == "Village\nMap"

    handlers = w._action_handlers()
    handlers["duplicate_selected_label"]()
    assert len(w._project.labels) == 2
    handlers["lower_selected_label"]()
    assert w.canvas.selected_label_index == 0
    handlers["toggle_selected_label_visible"]()
    assert w._project.labels[0].visible is False
    handlers["toggle_selected_label_lock"]()
    assert w._project.labels[0].locked is True
    w.label_x_input.setText("4")
    w.label_y_input.setText("6")
    try:
        handlers["set_label_position"]()
        raise AssertionError("Locked label should not move")
    except RuntimeError as exc:
        assert "Locked layer" in str(exc)
    handlers["toggle_selected_label_lock"]()
    w.label_x_input.setText("4")
    w.label_y_input.setText("6")
    handlers["set_label_position"]()
    assert (w._project.labels[0].x_karam, w._project.labels[0].y_karam) == (Decimal("4"), Decimal("6"))
    handlers["delete_selected_label"]()
    assert len(w._project.labels) == 1
