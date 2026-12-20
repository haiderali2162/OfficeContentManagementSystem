"""Stage 1 tests for Aks Masavi Shajra domain/geometry/numbering/store."""

from __future__ import annotations

from decimal import Decimal

import pytest

from shajra.models.project import GridSettings, Killa, ScaleSettings, ShajraProject, Square, VillageMetadata
from shajra.services.geometry_service import (
    feet_to_karams,
    generate_killas_for_square,
    generate_square,
    inches_to_karams,
    karams_to_feet,
    karams_to_inches,
    killa_origin_karams,
    serpentine_square_numbering,
    square_size_inches,
)
from shajra.services.numbering_service import (
    is_valid_killa_number,
    next_killa_number,
    normalize_killa_number,
    parent_killa_number,
    parse_killa_number,
    split_killa_number,
)
from shajra.services.project_store import ProjectStoreError, load_project, project_from_dict, project_to_dict, save_project


def test_scale_defaults_and_conversions():
    scale = ScaleSettings()  # 40 karams/inch, 5.5 ft/karam
    assert scale.karams_per_inch == Decimal("40")
    assert scale.karam_feet == Decimal("5.5")

    assert karams_to_inches(Decimal("40"), scale) == Decimal("1")
    assert karams_to_inches(Decimal("200"), scale) == Decimal("5")
    assert inches_to_karams(Decimal("1"), scale) == Decimal("40")

    assert karams_to_feet(Decimal("1"), scale) == Decimal("5.5")
    assert karams_to_feet(Decimal("40"), scale) == Decimal("220")
    assert feet_to_karams(Decimal("220"), scale) == Decimal("40")


def test_scale_supports_index_map_200_karams_per_inch():
    scale = ScaleSettings(karams_per_inch=Decimal("200"), karam_feet=Decimal("5.5"))
    assert karams_to_inches(Decimal("200"), scale) == Decimal("1")
    assert karams_to_inches(Decimal("40"), scale) == Decimal("0.2")


def test_square_size_inches_uses_grid_and_scale():
    grid = GridSettings()  # 5x5 killas, 40 karams each => 200x200 karams
    scale = ScaleSettings(karams_per_inch=Decimal("40"))
    assert square_size_inches(grid, scale) == (Decimal("5"), Decimal("5"))

    index_scale = ScaleSettings(karams_per_inch=Decimal("200"))
    assert square_size_inches(grid, index_scale) == (Decimal("1"), Decimal("1"))


def test_generate_killas_for_full_square_serpentine_numbering():
    grid = GridSettings()  # 5x5
    killas = generate_killas_for_square(1, grid)
    assert len(killas) == 25
    # Stable row/col order returned for rendering.
    assert [(k.row, k.col) for k in killas[:3]] == [(0, 0), (0, 1), (0, 2)]

    # Numbering follows stated rule: north row west->east 1..5,
    # next row south east->west 6..10, etc. (serpentine).
    by_pos = {(k.row, k.col): k.number for k in killas}
    assert by_pos[(0, 0)] == "1"
    assert by_pos[(0, 4)] == "5"
    assert by_pos[(1, 4)] == "6"
    assert by_pos[(1, 0)] == "10"
    assert by_pos[(2, 0)] == "11"
    assert by_pos[(4, 0)] == "21"
    assert by_pos[(4, 4)] == "25"

    assert all(k.width_karams == Decimal("40") for k in killas)
    assert all(k.height_karams == Decimal("40") for k in killas)


def test_killa_origin_karams():
    grid = GridSettings()
    k = Killa(number="1", row=2, col=3)
    assert killa_origin_karams(k, grid) == (Decimal("120"), Decimal("80"))


def test_generate_square_full_and_partial():
    grid = GridSettings()
    full = generate_square(1, grid_row=0, grid_col=0, grid=grid)
    assert full.number == 1
    assert full.is_partial is False
    assert len(full.killas) == 25

    partial = generate_square(2, grid_row=0, grid_col=1, grid=grid, partial=True)
    assert partial.is_partial is True
    assert partial.killas == []


def test_serpentine_square_numbering():
    # 3 rows: 4,3,4 squares (boundary-like shape), start at north row west->east.
    layout = serpentine_square_numbering([4, 3, 4])
    assert layout == [
        (1, 0, 0), (2, 0, 1), (3, 0, 2), (4, 0, 3),  # east
        (5, 1, 2), (6, 1, 1), (7, 1, 0),               # west
        (8, 2, 0), (9, 2, 1), (10, 2, 2), (11, 2, 3),  # east
    ]


def test_serpentine_square_numbering_validates_input():
    with pytest.raises(ValueError):
        serpentine_square_numbering([1], start_direction="north")
    with pytest.raises(ValueError):
        serpentine_square_numbering([-1])


def test_killa_number_helpers_and_split_suggestions():
    assert normalize_killa_number(" 7 / 1 / 2 ") == "7/1/2"
    assert is_valid_killa_number("7")
    assert is_valid_killa_number("7/1/2")
    assert not is_valid_killa_number("")
    assert not is_valid_killa_number("7//2")

    assert parse_killa_number("7/1/2") == ["7", "1", "2"]
    assert parent_killa_number("7/1/2") == "7/1"
    assert parent_killa_number("7") is None

    assert split_killa_number("7", 2) == ["7/1", "7/2"]
    assert split_killa_number("7/1", 3) == ["7/1/1", "7/1/2", "7/1/3"]
    assert next_killa_number(["7/1", "7/2"], "7") == "7/3"


def test_killa_number_invalid_raises():
    with pytest.raises(ValueError):
        parse_killa_number("")
    with pytest.raises(ValueError):
        split_killa_number("7", 1)


def test_project_json_round_trip(tmp_path):
    project = ShajraProject(
        metadata=VillageMetadata(village="TestVillage", hadbast_no="12", tehsil="Lahore", district="Lahore"),
        scale=ScaleSettings(karams_per_inch=Decimal("200"), karam_feet=Decimal("5.5")),
        grid=GridSettings(boundary_line_color="#00FF00"),
        squares=[
            generate_square(1, 0, 0, GridSettings()),
            Square(number=2, grid_row=0, grid_col=1, is_partial=True, killas=[Killa(number="1/1", row=0, col=0, is_partial=True, parent_number="1")]),
        ],
    )

    path = tmp_path / "sample.shajra.json"
    save_project(project, path)
    loaded = load_project(path)

    assert loaded.schema_version == 1
    assert loaded.metadata.village == "TestVillage"
    assert loaded.scale.karams_per_inch == Decimal("200")
    assert loaded.grid.boundary_line_color == "#00FF00"
    assert len(loaded.squares) == 2
    assert len(loaded.squares[0].killas) == 25
    assert loaded.squares[1].is_partial is True
    assert loaded.squares[1].killas[0].number == "1/1"
    assert loaded.squares[1].killas[0].parent_number == "1"


def test_project_from_dict_rejects_bad_schema():
    with pytest.raises(ProjectStoreError):
        project_from_dict({"schema_version": 999})
