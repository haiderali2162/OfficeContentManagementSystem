"""Corridor (road/stream/sam) geometry helpers.

Additive, pure-Python/Decimal service used by the Shajra UI for corridor
preview, remaining-karam reporting, and explicit killa split.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from shajra.models.project import CorridorFeature, CorridorPoint, ShajraProject
from shajra.services.geometry_service import (
    _line_side,
    killa_polygon_points,
    polygon_area,
    split_polygon_by_line,
)

Point = tuple[Decimal, Decimal]
Polygon = list[Point]

_EPS = Decimal("0.000001")


@dataclass(slots=True)
class CorridorImpact:
    square_number: int
    killa_number: str
    remaining_parts: list[Polygon]  # square-local polygons
    corridor_parts: list[Polygon]  # square-local polygons
    remaining_karams_text: str


def _d(v) -> Decimal:
    return Decimal(str(v))


def _segment_length(a: Point, b: Point) -> Decimal:
    dx = float(_d(b[0]) - _d(a[0]))
    dy = float(_d(b[1]) - _d(a[1]))
    return Decimal(str((dx * dx + dy * dy) ** 0.5))


def corridor_points_xy(corridor: CorridorFeature) -> list[Point]:
    return [(_d(p.x_karam), _d(p.y_karam)) for p in corridor.points]


def corridor_notes_values(notes: str) -> tuple[Decimal | None, Decimal | None]:
    """Extract ``(width_karam, label_interval_karams)`` from corridor symbol notes."""
    width = None
    interval = None
    for token in str(notes or '').split(';'):
        token = token.strip()
        if token.startswith('width='):
            try:
                width = _d(token.split('=', 1)[1].replace('karam', '').strip())
            except Exception:
                pass
        elif token.startswith('interval='):
            try:
                interval = _d(token.split('=', 1)[1].replace('karam', '').strip())
            except Exception:
                pass
    return width, interval


def corridor_from_symbol(sym) -> CorridorFeature | None:
    """Interpret a corridor VillageSymbol polyline as a CorridorFeature.

    Explicit corridor symbols are marked with notes starting with ``width=``.
    Legacy corridor-like polylines (road/stream/sam/drainage/other types) are
    also accepted unless explicitly marked as a plain line.
    """
    if (getattr(sym, 'shape', '') or '').lower() != 'polyline':
        return None
    notes = str(getattr(sym, 'notes', '') or '')
    notes_l = notes.lower()
    if 'plain_line' in notes_l or 'not_corridor' in notes_l:
        return None
    sym_type = (getattr(sym, 'symbol_type', '') or '').strip()
    if not notes.startswith('width=') and sym_type.lower() not in {'road', 'stream', 'sam', 'drainage', 'other'}:
        return None
    width, interval = corridor_notes_values(notes)
    number = str(getattr(sym, 'khasra_no', '') or '')
    label = str(getattr(sym, 'label', '') or '')
    name = label[:-len(number)].strip() if number and label.endswith(number) else label
    pts = []
    for p in getattr(sym, 'points', []) or []:
        if not isinstance(p, dict):
            continue
        pts.append(CorridorPoint(
            x_karam=_d(p.get('x_karam', 0)),
            y_karam=_d(p.get('y_karam', 0)),
            width_karam=(_d(p['width_karam']) if p.get('width_karam') not in (None, '') else None),
        ))
    if len(pts) < 2:
        return None
    return CorridorFeature(
        corridor_type=sym_type or 'Road',
        name=name,
        number=number,
        width_karam=width or Decimal('10'),
        color=getattr(sym, 'color', '#7C5A2B') or '#7C5A2B',
        label_interval_karams=interval or Decimal('100'),
        points=pts,
        notes=notes,
        storage_mode='symbol',
        layer_id=str(getattr(sym, 'layer_id', '') or ''),
        fill_enabled=('fill=0' not in notes_l and 'no_fill' not in notes_l),
    )


_CORNER_LAYOUT = {
    # corner: (corner x from min/max, corner y from min/max,
    #          side1 name, side1 inward dir along x, side1 side of bbox,
    #          side2 name, side2 inward dir along y, side2 side of bbox)
    "NW": ("minx", "miny", "North", +1, "miny", "West", +1, "minx"),
    "NE": ("maxx", "miny", "North", -1, "miny", "East", +1, "maxx"),
    "SE": ("maxx", "maxy", "South", -1, "maxy", "East", -1, "maxx"),
    "SW": ("minx", "maxy", "South", +1, "maxy", "West", -1, "minx"),
}


def corner_offset_geometry(
    poly: Polygon,
    square_origin: Point,
    corner: str,
    offset_side1: Decimal,
    offset_side2: Decimal,
    segment_length: Decimal | None = None,
) -> tuple[Point, Point, Decimal, str]:
    """Compute two killa-edge anchor points for a corner-offset corridor entry.

    ``poly`` is square-local killa geometry; ``square_origin`` is the square's
    absolute (x,y) karam origin. ``corner`` is NW/NE/SE/SW. ``offset_side1`` is
    measured inward along the horizontal side from the corner, ``offset_side2``
    along the vertical side. ``segment_length`` optionally rescales the segment
    symmetrically about its midpoint while keeping the same direction.
    """
    if len(poly) < 3:
        raise ValueError("Selected killa has no usable polygon geometry.")
    key = str(corner or "").strip().upper()
    if key not in _CORNER_LAYOUT:
        raise ValueError("Corner must be NW, NE, SE or SW.")
    cx_key, cy_key, s1_name, s1_dir, s1_coord, s2_name, s2_dir, s2_coord = _CORNER_LAYOUT[key]
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    corner_x = minx if cx_key == "minx" else maxx
    corner_y = miny if cy_key == "miny" else maxy
    off1 = _d(offset_side1)
    off2 = _d(offset_side2)
    side1_len = maxx - minx
    side2_len = maxy - miny
    if off1 < 0 or off1 > side1_len:
        raise ValueError(f"{s1_name} offset must be between 0 and {side1_len} karams.")
    if off2 < 0 or off2 > side2_len:
        raise ValueError(f"{s2_name} offset must be between 0 and {side2_len} karams.")
    # Anchor A lies on the horizontal side (y fixed), anchor B on the vertical side (x fixed).
    a_local = (corner_x + s1_dir * off1, miny if s1_coord == "miny" else maxy)
    b_local = (minx if s2_coord == "minx" else maxx, corner_y + s2_dir * off2)
    a = (square_origin[0] + a_local[0], square_origin[1] + a_local[1])
    b = (square_origin[0] + b_local[0], square_origin[1] + b_local[1])
    span = _segment_length(a, b)
    if span <= _EPS:
        raise ValueError("Offsets place both anchors at the same point; increase one offset.")
    if segment_length is not None and str(segment_length).strip():
        target = _d(segment_length)
        if target <= 0:
            raise ValueError("Corner segment length must be > 0 karams.")
        scale = target / span
        mx = (a[0] + b[0]) / Decimal("2")
        my = (a[1] + b[1]) / Decimal("2")
        a = (mx + (a[0] - mx) * scale, my + (a[1] - my) * scale)
        b = (mx + (b[0] - mx) * scale, my + (b[1] - my) * scale)
        final_len = target
    else:
        final_len = span
    desc = (
        f"{key} corner: {off1} karam along {s1_name} from corner, "
        f"{off2} karam along {s2_name} from corner, segment {final_len:.2f} karam"
    )
    return a, b, final_len, desc


def corridor_length_karams(corridor: CorridorFeature) -> Decimal:
    pts = corridor_points_xy(corridor)
    total = Decimal('0')
    for a, b in zip(pts, pts[1:]):
        total += _segment_length(a, b)
    return total


def corridor_area_sq_karams(corridor: CorridorFeature) -> Decimal:
    """Approx corridor strip area in square karams (sum of segment length * avg width)."""
    pts = list(corridor.points or [])
    if len(pts) < 2:
        return Decimal('0')
    total = Decimal('0')
    default_w = _d(corridor.width_karam)
    for p1, p2 in zip(pts, pts[1:]):
        a = (_d(p1.x_karam), _d(p1.y_karam))
        b = (_d(p2.x_karam), _d(p2.y_karam))
        w1 = _d(p1.width_karam) if p1.width_karam is not None else default_w
        w2 = _d(p2.width_karam) if p2.width_karam is not None else default_w
        total += _segment_length(a, b) * ((w1 + w2) / Decimal('2'))
    return total


def _unit_normal(a: Point, b: Point) -> Point | None:
    dx = float(b[0] - a[0])
    dy = float(b[1] - a[1])
    ln = (dx * dx + dy * dy) ** 0.5
    if ln <= 1e-9:
        return None
    # Left normal of a->b.
    return (_d(-dy / ln), _d(dx / ln))


def _vertex_normal(points: list[Point], index: int) -> Point | None:
    """Miter-like normal at a polyline vertex."""
    if len(points) < 2:
        return None
    if index == 0:
        return _unit_normal(points[0], points[1])
    if index == len(points) - 1:
        return _unit_normal(points[-2], points[-1])
    n1 = _unit_normal(points[index - 1], points[index])
    n2 = _unit_normal(points[index], points[index + 1])
    if n1 is None:
        return n2
    if n2 is None:
        return n1
    nx = float(n1[0] + n2[0])
    ny = float(n1[1] + n2[1])
    ln = (nx * nx + ny * ny) ** 0.5
    return (_d(nx / ln), _d(ny / ln)) if ln > 1e-9 else n1


def offset_polyline(points: list[Point], offset: Decimal) -> list[Point]:
    """Offset a polyline to one side by ``offset`` karams."""
    if len(points) < 2:
        return list(points)
    out: list[Point] = []
    for i, p in enumerate(points):
        n = _vertex_normal(points, i)
        out.append(p if n is None else (p[0] + n[0] * offset, p[1] + n[1] * offset))
    return out


def corridor_edge_polylines(corridor: CorridorFeature) -> tuple[list[Point], list[Point]]:
    """Return left/right corridor edge polylines, honouring per-point widths."""
    pts = corridor_points_xy(corridor)
    w = _d(corridor.width_karam)
    half = w / Decimal("2")
    if len(pts) < 2:
        return pts, pts
    left: list[Point] = []
    right: list[Point] = []
    for i, p in enumerate(pts):
        pw = corridor.points[i].width_karam if i < len(corridor.points) else None
        h = (_d(pw) / Decimal("2")) if pw not in (None, "") else half
        n = _vertex_normal(pts, i)
        if n is None:
            left.append(p)
            right.append(p)
        else:
            left.append((p[0] + n[0] * h, p[1] + n[1] * h))
            right.append((p[0] - n[0] * h, p[1] - n[1] * h))
    return left, right


def corridor_strip_polygons(corridor: CorridorFeature) -> list[Polygon]:
    """Return one convex strip polygon per centerline segment (absolute karams).

    Supports angled segments and per-point width expansion/shrink.
    """
    pts = corridor_points_xy(corridor)
    left, right = corridor_edge_polylines(corridor)
    strips: list[Polygon] = []
    for i in range(len(pts) - 1):
        poly = [left[i], left[i + 1], right[i + 1], right[i]]
        if polygon_area(poly) > _EPS:
            strips.append(poly)
    return strips


def _point_segment_distance_sq(px, py, ax, ay, bx, by) -> float:
    abx, aby = bx - ax, by - ay
    apx, apy = px - ax, py - ay
    ab2 = abx * abx + aby * aby
    if ab2 <= 1e-12:
        dx, dy = px - ax, py - ay
        return dx * dx + dy * dy
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab2))
    cx, cy = ax + t * abx, ay + t * aby
    dx, dy = px - cx, py - cy
    return dx * dx + dy * dy


def polyline_hits_polygon(points: list[Point], polygon: Polygon, width: Decimal) -> bool:
    if len(points) < 2 or len(polygon) < 3:
        return False
    from shajra.services.geometry_service import point_in_polygon

    xs = [float(p[0]) for p in polygon]
    ys = [float(p[1]) for p in polygon]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    pad = float(width)
    for a, b in zip(points, points[1:]):
        ax, ay, bx, by = float(a[0]), float(a[1]), float(b[0]), float(b[1])
        if max(ax, bx) < minx - pad or min(ax, bx) > maxx + pad or max(ay, by) < miny - pad or min(ay, by) > maxy + pad:
            continue
        for p in (a, b):
            if point_in_polygon(p, polygon):
                return True
        for vx, vy in zip(xs, ys):
            if _point_segment_distance_sq(vx, vy, ax, ay, bx, by) <= (pad * pad + 1e-6):
                return True
    cx = sum(xs) / len(xs)
    cy = sum(ys) / len(ys)
    for a, b in zip(points, points[1:]):
        if _point_segment_distance_sq(cx, cy, float(a[0]), float(a[1]), float(b[0]), float(b[1])) <= (pad * pad + 1e-6):
            return True
    return False


def _centroid(poly: Polygon) -> Point:
    n = len(poly)
    return (sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n)


def _inside_side(a: Point, b: Point, p: Point, ref: Point) -> bool:
    """True if ``p`` is on the same side of line a-b as ``ref`` (or on the line)."""
    ref_side = _line_side(a, b, ref)
    p_side = _line_side(a, b, p)
    if abs(ref_side) <= _EPS:
        return True
    return (p_side >= -_EPS) if ref_side > 0 else (p_side <= _EPS)


def _clip_to_convex(pieces: list[Polygon], strip: Polygon, ref: Point) -> tuple[list[Polygon], list[Polygon]]:
    """Split each piece by the boundary lines of ``strip``.

    Returns ``(inside_strip, outside_strip)`` polygon lists. Pieces removed
    while clipping to successive half-planes are outside the strip.
    """
    inside_all: list[Polygon] = []
    outside_all: list[Polygon] = []
    edges = [(strip[i], strip[(i + 1) % len(strip)]) for i in range(len(strip))]
    for part in pieces:
        current = [part]
        for a, b in edges:
            if a == b:
                continue
            next_pieces: list[Polygon] = []
            for chunk in current:
                sp = split_polygon_by_line(chunk, a, b)
                candidates = list(sp) if sp is not None else [chunk]
                for cand in candidates:
                    if len(cand) < 3:
                        continue
                    if _inside_side(a, b, _centroid(cand), ref):
                        next_pieces.append(cand)
                    else:
                        outside_all.append(cand)
            current = next_pieces
        inside_all.extend(current)
    return inside_all, outside_all


def _format_karam(v: Decimal) -> str:
    q = v.quantize(Decimal("0.01"))
    if q == 0:
        return "0"
    return format(q.normalize(), "f")


def _norm_pt(p: Point) -> tuple[float, float]:
    return (round(float(p[0]), 5), round(float(p[1]), 5))


def _dedupe_poly(poly: Polygon) -> Polygon:
    out: Polygon = []
    for p in poly:
        if not out or _norm_pt(out[-1]) != _norm_pt(p):
            out.append((_d(p[0]), _d(p[1])))
    if len(out) > 1 and _norm_pt(out[0]) == _norm_pt(out[-1]):
        out.pop()
    # remove collinear-ish duplicates in a simple pass
    cleaned: Polygon = []
    n = len(out)
    for i in range(n):
        a, b, c = out[(i - 1) % n], out[i], out[(i + 1) % n]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(float(cross)) > 1e-6 or n <= 3:
            cleaned.append(b)
    return cleaned if len(cleaned) >= 3 else out


def _try_merge_two_polygons(a: Polygon, b: Polygon) -> Polygon | None:
    """Merge two polygons sharing a common boundary edge (opposite directions)."""
    a = _dedupe_poly(a)
    b = _dedupe_poly(b)
    if len(a) < 3 or len(b) < 3:
        return None
    # Find a shared directed edge a[i]->a[i+1] == b[j+1]->b[j]
    for i in range(len(a)):
        a1, a2 = _norm_pt(a[i]), _norm_pt(a[(i + 1) % len(a)])
        for j in range(len(b)):
            b1, b2 = _norm_pt(b[j]), _norm_pt(b[(j + 1) % len(b)])
            if a1 == b2 and a2 == b1:
                # Walk a, skipping the shared edge a[i]->a[i+1], and insert
                # the opposite path from b (from j+1 around to j).
                merged: Polygon = []
                for idx in range(len(a)):
                    if idx == i:
                        m = (j + 1) % len(b)
                        for _ in range(len(b) - 1):
                            merged.append(b[m])
                            m = (m + 1) % len(b)
                    else:
                        merged.append(a[idx])
                merged = _dedupe_poly(merged)
                if len(merged) >= 3 and polygon_area(merged) > _EPS:
                    return merged
    return None


def _merge_adjacent_polygons(parts: list[Polygon]) -> list[Polygon]:
    parts = [_dedupe_poly(p) for p in parts if len(p) >= 3 and polygon_area(p) > _EPS]
    changed = True
    while changed:
        changed = False
        out: list[Polygon] = []
        used = [False] * len(parts)
        for i in range(len(parts)):
            if used[i]:
                continue
            current = parts[i]
            merged_any = True
            while merged_any:
                merged_any = False
                for j in range(len(parts)):
                    if i == j or used[j]:
                        continue
                    m = _try_merge_two_polygons(current, parts[j])
                    if m is not None:
                        current = m
                        used[j] = True
                        merged_any = True
                        changed = True
            used[i] = True
            out.append(current)
        parts = out
    return parts


def _cleanup_remaining_parts(parts: list[Polygon], min_area_sqk: Decimal = Decimal("0.25")) -> list[Polygon]:
    cleaned = []
    for p in parts:
        p2 = _dedupe_poly(p)
        if len(p2) < 3:
            continue
        area = polygon_area(p2)
        if area <= _EPS or area < min_area_sqk:
            continue
        cleaned.append(p2)
    return _merge_adjacent_polygons(cleaned)


def _segment_intersection_point(p1: Point, p2: Point, q1: Point, q2: Point) -> Point | None:
    """Intersection of two finite segments (shared endpoints included)."""
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = q1
    x4, y4 = q2
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if den == 0:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    eps = Decimal("0.000001")
    if (
        min(x1, x2) - eps <= px <= max(x1, x2) + eps
        and min(y1, y2) - eps <= py <= max(y1, y2) + eps
        and min(x3, x4) - eps <= px <= max(x3, x4) + eps
        and min(y3, y4) - eps <= py <= max(y3, y4) + eps
    ):
        return (px, py)
    return None


def _polyline_crossing_events(poly: Polygon, pts: list[Point]) -> list[tuple[Decimal, Point]]:
    """Ordered boundary/endpoint crossing events of ``pts`` against ``poly``."""
    from shajra.services.geometry_service import point_in_polygon

    cum = [Decimal("0")]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2).sqrt())
    eps = Decimal("0.000001")
    events: list[tuple[Decimal, Point]] = []
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        t0, t1 = cum[i], cum[i + 1]
        denom = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
        local: list[tuple[Decimal, Point]] = [(t0, a)]
        for j in range(len(poly)):
            ip = _segment_intersection_point(a, b, poly[j], poly[(j + 1) % len(poly)])
            if ip is not None and denom > 0:
                u = ((ip[0] - a[0]) * (b[0] - a[0]) + (ip[1] - a[1]) * (b[1] - a[1])) / denom
                t = t0 + (t1 - t0) * max(Decimal("0"), min(Decimal("1"), u))
                local.append((t, ip))
        local.append((t1, b))
        local.sort(key=lambda e: e[0])
        for t, p in local:
            if not events or abs(t - events[-1][0]) > eps or abs(p[0] - events[-1][1][0]) > eps or abs(p[1] - events[-1][1][1]) > eps:
                events.append((t, p))
    # Verify which intervals lie inside the polygon (removes outside-only segments).
    interior: list[tuple[Decimal, Point]] = []
    for (t0, p0), (t1, p1) in zip(events, events[1:]):
        mid = ((p0[0] + p1[0]) / Decimal("2"), (p0[1] + p1[1]) / Decimal("2"))
        if point_in_polygon(mid, poly):
            if not interior:
                interior.append((t0, p0))
            interior.append((t1, p1))
    return interior


def _split_polygon_by_centerline(
    poly_abs: Polygon, pts: list[Point], *, min_area_sqk: Decimal = Decimal("0.25")
) -> list[Polygon]:
    """Split a killa polygon into clean sides using the corridor centerline.

    Each continuous interior pass of the centerline through the polygon creates
    one chord (entry -> exit). This avoids fragmenting a killa at sharp turns of
    a multi-segment road while ignoring corner touches that do not cross it.
    """
    from shajra.services.geometry_service import split_polygon_by_line

    events = _polyline_crossing_events(poly_abs, pts)
    if len(events) < 2:
        return []
    a, b = events[0][1], events[-1][1]
    if ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2).sqrt() <= Decimal("0.5"):
        return []
    parts: list[Polygon] = [poly_abs]
    for a, b in [(a, b)]:
        new_parts: list[Polygon] = []
        for part in parts:
            sp = split_polygon_by_line(part, a, b)
            if sp is None:
                new_parts.append(part)
                continue
            kept = [q for q in sp if polygon_area(_dedupe_poly(q)) >= min_area_sqk]
            if len(kept) >= 2:
                new_parts.extend(_dedupe_poly(q) for q in kept)
            else:
                new_parts.append(part)
        parts = new_parts
    if len(parts) < 2:
        return []
    return parts


def compute_corridor_impacts(project: ShajraProject, corridor: CorridorFeature, *, cut_method: str = "detailed") -> list[CorridorImpact]:
    pts = corridor_points_xy(corridor)
    if len(pts) < 2:
        return []
    strips_abs = corridor_strip_polygons(corridor)
    sw = project.grid.square_width_karams
    sh = project.grid.square_height_karams
    impacts: list[CorridorImpact] = []
    for sq in project.squares:
        x0 = _d(sq.grid_col) * sw
        y0 = _d(sq.grid_row) * sh
        for k in sq.killas:
            poly = killa_polygon_points(k, project.grid)
            abs_poly = [(x0 + p[0], y0 + p[1]) for p in poly]
            max_half = max((_d(p.width_karam) / Decimal("2") if p.width_karam not in (None, "") else _d(corridor.width_karam) / Decimal("2") for p in corridor.points), default=_d(corridor.width_karam) / Decimal("2"))
            if not polyline_hits_polygon(pts, abs_poly, max_half):
                continue
            method = str(cut_method or "detailed").strip().lower()
            if method == "centerline":
                # New method: cut killa into clean sides along the road centerline.
                abs_parts = _split_polygon_by_centerline(abs_poly, pts)
                if len(abs_parts) < 2:
                    continue
                remaining = [[(p[0] - x0, p[1] - y0) for p in part] for part in abs_parts]
                corridor_parts = []
            else:
                remaining: list[Polygon] = [poly]
                corridor_parts: list[Polygon] = []
                for strip_abs in strips_abs:
                    strip = [(p[0] - x0, p[1] - y0) for p in strip_abs]
                    ref = _centroid(strip)
                    inside, outside = _clip_to_convex(remaining, strip, ref)
                    if inside:
                        corridor_parts.extend(inside)
                        remaining = outside
                    if not remaining:
                        break
                if method != "detailed":
                    # Merged/fewer-parts: drop tiny slivers and merge adjacent remainder polygons.
                    remaining = _cleanup_remaining_parts(remaining, min_area_sqk=Decimal("0.25"))
                else:
                    remaining = [p for p in [_dedupe_poly(pp) for pp in remaining] if len(p) >= 3 and polygon_area(p) > _EPS]
                corridor_parts = [p for p in [_dedupe_poly(pp) for pp in corridor_parts] if len(p) >= 3 and polygon_area(p) > _EPS]

            ox0 = min(float(p[0]) for p in poly)
            oy0 = min(float(p[1]) for p in poly)
            ox1 = max(float(p[0]) for p in poly)
            oy1 = max(float(p[1]) for p in poly)
            rem_bits: list[str] = []
            for part in remaining:
                px0 = min(float(p[0]) for p in part)
                py0 = min(float(p[1]) for p in part)
                px1 = max(float(p[0]) for p in part)
                py1 = max(float(p[1]) for p in part)
                rem_bits.append(
                    f"N {_format_karam(_d(py0 - oy0))} / S {_format_karam(_d(oy1 - py1))} / "
                    f"W {_format_karam(_d(px0 - ox0))} / E {_format_karam(_d(ox1 - px1))} karam"
                    f" ({_format_karam(polygon_area(part))} sq.k)"
                )
            impacts.append(CorridorImpact(
                square_number=int(sq.number),
                killa_number=str(k.number),
                remaining_parts=remaining,
                corridor_parts=corridor_parts,
                remaining_karams_text="; ".join(rem_bits) if rem_bits else "0",
            ))
    return impacts
