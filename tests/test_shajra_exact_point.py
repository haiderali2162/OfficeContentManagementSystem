"""Exact karam point placement tests for Aks Masavi Shajra."""

from __future__ import annotations

from decimal import Decimal

import pytest

from shajra.models.project import GridSettings, ShajraProject, VillageSymbol
from shajra.services.geometry_service import generate_square, locate_point, snap_karam
from shajra.services.project_store import load_project, save_project


def test_snap_karam_uses_decimal_and_half_up():
    assert snap_karam(Decimal("10.4"), Decimal("1")) == Decimal("10")
    assert snap_karam(Decimal("10.5"), Decimal("1")) == Decimal("11")
    assert snap_karam(Decimal("10.24"), Decimal("0.5")) == Decimal("10.0")
    assert snap_karam(Decimal("10.26"), Decimal("0.5")) == Decimal("10.5")
    assert snap_karam(Decimal("10.26"), None) == Decimal("10.26")
    with pytest.raises(ValueError):
        snap_karam(Decimal("10"), Decimal("0"))


def test_locate_point_finds_square_and_killa():
    project = ShajraProject(grid=GridSettings())
    project.squares.append(generate_square(1, 0, 0, project.grid))

    assert locate_point(project, Decimal("20"), Decimal("20")) == (1, "1")
    assert locate_point(project, Decimal("180"), Decimal("180")) == (1, "25")
    assert locate_point(project, Decimal("250"), Decimal("20")) == (None, None)


def test_point_symbol_survives_project_round_trip(tmp_path):
    project = ShajraProject(grid=GridSettings())
    project.symbols.append(
        VillageSymbol(
            symbol_type="Road",
            label="R",
            points=[
                {
                    "x_karam": "12.5",
                    "y_karam": "7.5",
                    "snap_karams": "0.5",
                    "size_karams": "20",
                }
            ],
            shape="line",
        )
    )

    path = tmp_path / "point.shajra.json"
    save_project(project, path)
    loaded = load_project(path)

    assert len(loaded.symbols) == 1
    point = loaded.symbols[0].points[0]
    assert point["x_karam"] == "12.5"
    assert point["y_karam"] == "7.5"
    assert point["snap_karams"] == "0.5"
    assert point["size_karams"] == "20"
    assert loaded.symbols[0].shape == "line"
