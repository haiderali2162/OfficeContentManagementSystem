"""Geometry/scale helpers for Aks Masavi Shajra.

All math uses Decimal for precision. No Qt/Flet imports.
"""

from __future__ import annotations

from decimal import Decimal

from shajra.models.project import GridSettings, Killa, ScaleSettings, Square


def karams_to_inches(karams: Decimal, scale: ScaleSettings) -> Decimal:
    if scale.karams_per_inch <= 0:
        raise ValueError("karams_per_inch must be > 0")
    return Decimal(karams) / Decimal(scale.karams_per_inch)


def inches_to_karams(inches: Decimal, scale: ScaleSettings) -> Decimal:
    return Decimal(inches) * Decimal(scale.karams_per_inch)


def karams_to_feet(karams: Decimal, scale: ScaleSettings) -> Decimal:
    return Decimal(karams) * Decimal(scale.karam_feet)


def feet_to_karams(feet: Decimal, scale: ScaleSettings) -> Decimal:
    if scale.karam_feet <= 0:
        raise ValueError("karam_feet must be > 0")
    return Decimal(feet) / Decimal(scale.karam_feet)


def square_size_inches(grid: GridSettings, scale: ScaleSettings) -> tuple[Decimal, Decimal]:
    """Return (width_inches, height_inches) for one full square."""
    return (
        karams_to_inches(grid.square_width_karams, scale),
        karams_to_inches(grid.square_height_karams, scale),
    )


def generate_killas_for_square(square_number: int, grid: GridSettings) -> list[Killa]:
    """Generate full killa grid for one square using serpentine numbering.

    Rule (as specified): start from north side, west to east, then one step
    south and east to west, alternating. Killa 1 is the north-west killa.
    """
    killas: list[Killa] = []
    number = 1
    for row in range(grid.square_rows):
        cols = range(grid.square_cols) if row % 2 == 0 else range(grid.square_cols - 1, -1, -1)
        for col in cols:
            killas.append(
                Killa(
                    number=str(number),
                    row=row,
                    col=col,
                    width_karams=grid.killa_size_karams,
                    height_karams=grid.killa_size_karams,
                )
            )
            number += 1
    # Return in stable row/col order for rendering; numbering already assigned.
    killas.sort(key=lambda k: (k.row, k.col))
    return killas


def generate_square(
    number: int,
    grid_row: int,
    grid_col: int,
    grid: GridSettings,
    *,
    partial: bool = False,
    killas: list[Killa] | None = None,
) -> Square:
    """Create a square. Full squares get generated killas unless provided."""
    if killas is None:
        killas = [] if partial else generate_killas_for_square(number, grid)
    return Square(
        number=number,
        grid_row=grid_row,
        grid_col=grid_col,
        killas=killas,
        is_partial=partial,
    )


def serpentine_square_numbering(
    row_lengths: list[int],
    *,
    start_number: int = 1,
    start_direction: str = "east",
) -> list[tuple[int, int, int]]:
    """Return (square_number, grid_row, grid_col) for a serpentine village layout.

    row_lengths are given from north to south. Each row starts at west and uses
    columns 0..length-1 in logical map space. Direction alternates by row:
    - even row index (0-based): west->east when start_direction='east'
    - odd row index: opposite

    This follows the stated rule: west->east until boundary, step south, then
    east->west, etc.
    """
    if start_direction not in {"east", "west"}:
        raise ValueError("start_direction must be 'east' or 'west'")
    result: list[tuple[int, int, int]] = []
    number = start_number
    for row_index, length in enumerate(row_lengths):
        if length < 0:
            raise ValueError("row length must not be negative")
        go_east = (row_index % 2 == 0) == (start_direction == "east")
        cols = range(length) if go_east else range(length - 1, -1, -1)
        for col in cols:
            result.append((number, row_index, col))
            number += 1
    return result

def killa_origin_karams(killa: Killa, grid: GridSettings) -> tuple[Decimal, Decimal]:
    """Return (x_karams, y_karams) of killa top-left within its square.

    Origin is the north-west corner of the square. X grows east, Y grows south.
    Offsets support partial/split killas.
    """
    return (
        Decimal(killa.col) * grid.killa_size_karams + Decimal(getattr(killa, "x_offset_karams", 0) or 0),
        Decimal(killa.row) * grid.killa_size_karams + Decimal(getattr(killa, "y_offset_karams", 0) or 0),
    )
