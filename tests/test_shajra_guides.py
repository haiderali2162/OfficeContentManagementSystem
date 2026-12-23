"""Persistent ruler guide tests for Aks Masavi Shajra."""

from __future__ import annotations

from decimal import Decimal

from shajra.models.project import MapGuide, ShajraProject
from shajra.services.project_store import load_project, save_project


def test_map_guides_survive_project_round_trip(tmp_path):
    project = ShajraProject()
    project.guides.append(MapGuide(orientation="vertical", position_karam=Decimal("40.5")))
    project.guides.append(MapGuide(orientation="horizontal", position_karam=Decimal("120")))

    path = save_project(project, tmp_path / "guides.json")
    loaded = load_project(path)
    assert len(loaded.guides) == 2
    assert loaded.guides[0].orientation == "vertical"
    assert loaded.guides[0].position_karam == Decimal("40.5")
    assert loaded.guides[1].orientation == "horizontal"
    assert loaded.guides[1].position_karam == Decimal("120")


def test_old_project_without_guides_loads():
    project = ShajraProject()
    assert project.guides == []


def test_invalid_guide_orientation_defaults_to_vertical(tmp_path):
    path = tmp_path / "bad_orient.json"
    path.write_text('{"schema_version": 1, "guides": [{"orientation": "diagonal", "position_karam": 12}]}', encoding="utf-8")
    loaded = load_project(path)
    assert len(loaded.guides) == 1
    assert loaded.guides[0].orientation == "vertical"
    assert loaded.guides[0].position_karam == Decimal("12")
