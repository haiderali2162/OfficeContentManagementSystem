"""Free text label tests for Aks Masavi Shajra."""

from __future__ import annotations

from decimal import Decimal

from shajra.models.project import MapLabel, ShajraProject
from shajra.services.project_store import load_project, save_project


def test_map_label_survives_project_round_trip(tmp_path):
    project = ShajraProject()
    project.labels.append(
        MapLabel(
            text="North boundary",
            x_karam=Decimal("3"),
            y_karam=Decimal("5"),
            font_family="Arial",
            font_size=14.0,
            bold=True,
            italic=False,
            color="#CC0000",
            rotation=15.0,
        )
    )

    path = save_project(project, tmp_path / "labels.json")
    loaded = load_project(path)
    assert len(loaded.labels) == 1
    label = loaded.labels[0]
    assert label.text == "North boundary"
    assert label.x_karam == Decimal("3")
    assert label.y_karam == Decimal("5")
    assert label.font_family == "Arial"
    assert label.font_size == 14.0
    assert label.bold is True
    assert label.italic is False
    assert label.color == "#CC0000"
    assert label.rotation == 15.0


def test_old_project_without_labels_loads():
    project = ShajraProject()
    assert project.labels == []
