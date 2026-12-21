"""Geometry/scale helpers for Aks Masavi Shajra.

All math uses Decimal for precision. No Qt/Flet imports.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from shajra.models.project import GridSettings, Killa, ScaleSettings, ShajraProject, Square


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


def snap_karam(value: Decimal, step: Decimal | None) -> Decimal:
    """Snap a karam coordinate to the nearest multiple of ``step``.

    ``step`` of None means no snapping. Uses Decimal arithmetic and rounds
    halfway values away from zero (e.g. 0.5 -> 1 with step 1).
    """
    value = Decimal(value)
    if step is None:
        return value
    step = Decimal(step)
    if step <= 0:
        raise ValueError("snap step must be > 0")
    return (value / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step


def killa_polygon_points(killa: Killa, grid: GridSettings) -> list[tuple[Decimal, Decimal]]:
    """Return killa polygon as square-local (x,y) karam points.

    Uses explicit polygon_points when present; otherwise derives rectangle from
    row/col/offset/size.
    """
    pts = getattr(killa, "polygon_points", None) or []
    out: list[tuple[Decimal, Decimal]] = []
    for p in pts:
        if not isinstance(p, dict):
            continue
        try:
            out.append((Decimal(str(p.get("x", 0))), Decimal(str(p.get("y", 0)))))
        except Exception:
            continue
    if len(out) >= 3:
        return out
    ox, oy = killa_origin_karams(killa, grid)
    w = Decimal(str(killa.width_karams))
    h = Decimal(str(killa.height_karams))
    return [(ox, oy), (ox + w, oy), (ox + w, oy + h), (ox, oy + h)]


def polygon_bbox(points: list[tuple[Decimal, Decimal]]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def polygon_area(points: list[tuple[Decimal, Decimal]]) -> Decimal:
    if len(points) < 3:
        return Decimal("0")
    area2 = Decimal("0")
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        area2 += x1 * y2 - x2 * y1
    return abs(area2) / Decimal("2")


def polygon_edge_lengths(points: list[tuple[Decimal, Decimal]]) -> list[Decimal]:
    out = []
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        dx = x2 - x1
        dy = y2 - y1
        out.append((dx * dx + dy * dy).sqrt() if hasattr(Decimal, 'sqrt') else Decimal(str(((float(dx)**2 + float(dy)**2) ** 0.5))))
    return out


def _line_side(a, b, p) -> Decimal:
    # cross product (b-a) x (p-a)
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _segment_intersection(p1, p2, q1, q2):
    # intersection of infinite lines p1-p2 and segment? here infinite line q1-q2? We'll use line p1-p2 and edge q1-q2
    x1,y1=p1; x2,y2=p2; x3,y3=q1; x4,y4=q2
    den = (x1-x2)*(y3-y4) - (y1-y2)*(x3-x4)
    if den == 0:
        return None
    px = ((x1*y2-y1*x2)*(x3-x4) - (x1-x2)*(x3*y4-y3*x4)) / den
    py = ((x1*y2-y1*x2)*(y3-y4) - (y1-y2)*(x3*y4-y3*x4)) / den
    # check if on edge q1-q2
    eps = Decimal("0.000001")
    if min(x3,x4)-eps <= px <= max(x3,x4)+eps and min(y3,y4)-eps <= py <= max(y3,y4)+eps:
        # also on direction of line p1-p2 (infinite)
        return (px, py)
    return None


def split_polygon_by_line(points: list[tuple[Decimal, Decimal]], a, b):
    """Split convex polygon by infinite line through a-b.

    Returns two polygons (lists of points) or None if not a clean split.
    """
    if len(points) < 3 or a == b:
        return None
    eps = Decimal("0.000001")
    sides = [_line_side(a,b,p) for p in points]
    pos = any(s > eps for s in sides)
    neg = any(s < -eps for s in sides)
    if not (pos and neg):
        return None
    left = []   # >= 0
    right = []  # <= 0
    n = len(points)
    inter = []
    for i in range(n):
        cur = points[i]
        nxt = points[(i+1) % n]
        sc = sides[i]
        sn = sides[(i+1) % n]
        # add current to appropriate side(s)
        on_line = abs(sc) <= eps
        if sc >= -eps:
            left.append(cur)
        if sc <= eps:
            right.append(cur)
        if on_line:
            inter.append(cur)
        # proper edge crossing (interior)
        if (sc > eps and sn < -eps) or (sc < -eps and sn > eps):
            ip = _segment_intersection(a,b,cur,nxt)
            if ip is None:
                return None
            left.append(ip)
            right.append(ip)
            inter.append(ip)
    # dedupe consecutive
    def dedupe(seq):
        out=[]
        for p in seq:
            if not out or abs(out[-1][0]-p[0])>eps or abs(out[-1][1]-p[1])>eps:
                out.append(p)
        if len(out)>1 and abs(out[0][0]-out[-1][0])<=eps and abs(out[0][1]-out[-1][1])<=eps:
            out.pop()
        return out
    left = dedupe(left); right = dedupe(right)
    if len(left) < 3 or len(right) < 3 or len(inter) < 2:
        return None
    return left, right


def point_in_polygon(point, polygon) -> bool:
    x,y = point
    inside = False
    n=len(polygon)
    for i in range(n):
        x1,y1 = polygon[i]
        x2,y2 = polygon[(i+1)%n]
        if ((y1>y) != (y2>y)):
            xinters = (x2-x1)*(y-y1)/(y2-y1+Decimal('0')) + x1
            if x < xinters:
                inside = not inside
    return inside


def locate_point(
    project: ShajraProject, x_karam: Decimal, y_karam: Decimal
) -> tuple[int | None, str | None]:
    """Return ``(square_number, killa_number)`` containing a karam point.

    Coordinates are absolute map karams: X grows east, Y grows south from the
    north-west corner of square 1. Returns ``(None, None)`` when outside all
    squares.
    """
    x_karam = Decimal(x_karam)
    y_karam = Decimal(y_karam)
    sw = project.grid.square_width_karams
    sh = project.grid.square_height_karams
    for square in project.squares:
        x0 = Decimal(square.grid_col) * sw
        y0 = Decimal(square.grid_row) * sh
        if not (x0 <= x_karam <= x0 + sw and y0 <= y_karam <= y0 + sh):
            continue
        for killa in square.killas:
            poly = killa_polygon_points(killa, project.grid)
            if getattr(killa, "polygon_points", None) and len(poly) >= 3:
                # point in polygon expects square-local coords
                local = (x_karam - x0, y_karam - y0)
                if point_in_polygon(local, poly):
                    return square.number, str(killa.number)
                continue
            ox, oy = killa_origin_karams(killa, project.grid)
            kx = x0 + ox
            ky = y0 + oy
            if (
                kx <= x_karam <= kx + Decimal(killa.width_karams)
                and ky <= y_karam <= ky + Decimal(killa.height_karams)
            ):
                return square.number, str(killa.number)
        return square.number, None
    return None, None
