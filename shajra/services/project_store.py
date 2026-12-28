"""JSON save/load for Aks Masavi Shajra projects.

Versioned schema. Pure Python (no Qt/Flet).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from shajra.models.project import (
    CorridorFeature,
    CorridorPoint,
    DivisionLandRow,
    DivisionWandaPart,
    GhostOverlay,
    KhewatDivisionOverlay,
    GridSettings,
    Killa,
    MapGuide,
    MapLabel,
    MapLayer,
    SCHEMA_VERSION,
    ScaleSettings,
    ShajraProject,
    Square,
    VillageMetadata,
    VillageSymbol,
)


class ProjectStoreError(ValueError):
    """Raised when a project file cannot be loaded/saved."""


def _dec(value: Any, default: Decimal) -> Decimal:
    if value is None or value == "":
        return default
    try:
        return Decimal(str(value))
    except Exception as exc:
        raise ProjectStoreError(f"Invalid decimal value: {value!r}") from exc


def _int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except Exception as exc:
        raise ProjectStoreError(f"Invalid integer value: {value!r}") from exc


def project_to_dict(project: ShajraProject) -> dict[str, Any]:
    data = asdict(project)
    return json.loads(json.dumps(data, default=_json_default))


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported JSON value: {type(value)!r}")


def project_from_dict(data: dict[str, Any]) -> ShajraProject:
    if not isinstance(data, dict):
        raise ProjectStoreError("Project data must be a JSON object.")
    version = _int(data.get("schema_version", SCHEMA_VERSION), SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ProjectStoreError(
            f"Unsupported schema_version {version}; expected {SCHEMA_VERSION}."
        )

    md = data.get("metadata") or {}
    sc = data.get("scale") or {}
    gd = data.get("grid") or {}

    metadata = VillageMetadata(
        village=str(md.get("village", "") or ""),
        hadbast_no=str(md.get("hadbast_no", "") or ""),
        tehsil=str(md.get("tehsil", "") or ""),
        district=str(md.get("district", "") or ""),
        prepared_by=str(md.get("prepared_by", "") or ""),
        verified_by=str(md.get("verified_by", "") or ""),
        direction=str(md.get("direction", "north") or "north"),
        notes=str(md.get("notes", "") or ""),
        prepared_by_designation=str(md.get("prepared_by_designation", "Patwari") or "Patwari"),
        verified_by_name=str(md.get("verified_by_name", "") or ""),
        verified_by_designation=str(md.get("verified_by_designation", "Qanoongo") or "Qanoongo"),
        tehsildar_name=str(md.get("tehsildar_name", "") or ""),
        total_area=str(md.get("total_area", "") or ""),
        agricultural_area=str(md.get("agricultural_area", "") or ""),
        residential_area=str(md.get("residential_area", "") or ""),
        industrial_area=str(md.get("industrial_area", "") or ""),
        river_area=str(md.get("river_area", "") or ""),
        graveyard_area=str(md.get("graveyard_area", "") or ""),
        other_area=str(md.get("other_area", "") or ""),
    )
    scale = ScaleSettings(
        karams_per_inch=_dec(sc.get("karams_per_inch"), ScaleSettings().karams_per_inch),
        karam_feet=_dec(sc.get("karam_feet"), ScaleSettings().karam_feet),
    )
    grid_defaults = GridSettings()
    grid = GridSettings(
        killa_size_karams=_dec(gd.get("killa_size_karams"), grid_defaults.killa_size_karams),
        square_rows=_int(gd.get("square_rows"), grid_defaults.square_rows),
        square_cols=_int(gd.get("square_cols"), grid_defaults.square_cols),
        square_line_color=str(gd.get("square_line_color", grid_defaults.square_line_color) or grid_defaults.square_line_color),
        killa_line_color=str(gd.get("killa_line_color", grid_defaults.killa_line_color) or grid_defaults.killa_line_color),
        boundary_line_color=str(gd.get("boundary_line_color", grid_defaults.boundary_line_color) or grid_defaults.boundary_line_color),
    )

    squares: list[Square] = []
    for sq in data.get("squares") or []:
        if not isinstance(sq, dict):
            raise ProjectStoreError("Each square must be an object.")
        killas: list[Killa] = []
        for k in sq.get("killas") or []:
            if not isinstance(k, dict):
                raise ProjectStoreError("Each killa must be an object.")
            killas.append(
                Killa(
                    number=str(k.get("number", "") or ""),
                    name=str(k.get("name", "") or ""),
                    row=_int(k.get("row"), 0),
                    col=_int(k.get("col"), 0),
                    width_karams=_dec(k.get("width_karams"), grid.killa_size_karams),
                    height_karams=_dec(k.get("height_karams"), grid.killa_size_karams),
                    is_partial=bool(k.get("is_partial", False)),
                    parent_number=(str(k["parent_number"]) if k.get("parent_number") not in (None, "") else None),
                    notes=str(k.get("notes", "") or ""),
                    x_offset_karams=_dec(k.get("x_offset_karams"), Decimal("0")),
                    y_offset_karams=_dec(k.get("y_offset_karams"), Decimal("0")),
                    polygon_points=[p for p in (k.get("polygon_points") or []) if isinstance(p, dict)],
                )
            )
        cut_dist = sq.get("cut_distance_karams", None)
        squares.append(
            Square(
                number=_int(sq.get("number"), 0),
                grid_row=_int(sq.get("grid_row"), 0),
                grid_col=_int(sq.get("grid_col"), 0),
                killas=killas,
                is_partial=bool(sq.get("is_partial", False)),
                notes=str(sq.get("notes", "") or ""),
                boundary_north=bool(sq.get("boundary_north", False)),
                boundary_south=bool(sq.get("boundary_south", False)),
                boundary_east=bool(sq.get("boundary_east", False)),
                boundary_west=bool(sq.get("boundary_west", False)),
                cut_side=str(sq.get("cut_side", "") or ""),
                cut_distance_karams=(_dec(cut_dist, Decimal("0")) if cut_dist not in (None, "") else None),
            )
        )

    symbols: list[VillageSymbol] = []
    for sym in data.get("symbols") or []:
        if not isinstance(sym, dict):
            raise ProjectStoreError("Each symbol must be an object.")
        points = sym.get("points") or []
        if not isinstance(points, list):
            raise ProjectStoreError("Symbol points must be a list.")
        symbols.append(
            VillageSymbol(
                symbol_type=str(sym.get("symbol_type", "") or ""),
                label=str(sym.get("label", "") or ""),
                khasra_no=str(sym.get("khasra_no", "") or ""),
                square_number=(_int(sym.get("square_number"), 0) if sym.get("square_number") not in (None, "") else None),
                killa_number=(str(sym.get("killa_number")) if sym.get("killa_number") not in (None, "") else None),
                points=[p for p in points if isinstance(p, dict)],
                color=str(sym.get("color", "#333333") or "#333333"),
                notes=str(sym.get("notes", "") or ""),
                shape=str(sym.get("shape", "auto") or "auto"),
                layer_id=str(sym.get("layer_id", "") or ""),
            )
        )

    from shajra.services.label_style import label_from_dict

    labels: list[MapLabel] = []
    for lbl in data.get("labels") or []:
        try:
            labels.append(label_from_dict(lbl))
        except ValueError as exc:
            raise ProjectStoreError(str(exc)) from exc

    guides: list[MapGuide] = []
    for gd_item in data.get("guides") or []:
        if not isinstance(gd_item, dict):
            raise ProjectStoreError("Each guide must be an object.")
        orient = str(gd_item.get("orientation", "vertical") or "vertical").lower()
        if orient not in ("vertical", "horizontal"):
            orient = "vertical"
        guides.append(MapGuide(
            orientation=orient,
            position_karam=_dec(gd_item.get("position_karam"), Decimal("0")),
            layer_id=str(gd_item.get("layer_id", "") or ""),
        ))

    corridors: list[CorridorFeature] = []
    for c in data.get("corridors") or []:
        if not isinstance(c, dict):
            raise ProjectStoreError("Each corridor must be an object.")
        pts: list[CorridorPoint] = []
        for p in c.get("points") or []:
            if not isinstance(p, dict):
                continue
            w = p.get("width_karam", None)
            pts.append(CorridorPoint(
                x_karam=_dec(p.get("x_karam"), Decimal("0")),
                y_karam=_dec(p.get("y_karam"), Decimal("0")),
                width_karam=(_dec(w, Decimal("0")) if w not in (None, "") else None),
            ))
        corridors.append(CorridorFeature(
            corridor_type=str(c.get("corridor_type", "Road") or "Road"),
            name=str(c.get("name", "") or ""),
            number=str(c.get("number", "") or ""),
            width_karam=_dec(c.get("width_karam"), Decimal("10")),
            color=str(c.get("color", "#7C5A2B") or "#7C5A2B"),
            label_interval_karams=_dec(c.get("label_interval_karams"), Decimal("100")),
            points=pts,
            notes=str(c.get("notes", "") or ""),
            active=bool(c.get("active", True)),
            storage_mode=str(c.get("storage_mode", "corridor") or "corridor"),
            layer_id=str(c.get("layer_id", "") or ""),
            fill_enabled=bool(c.get("fill_enabled", True)),
        ))

    layers: list[MapLayer] = []
    for layer in data.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        lid = str(layer.get("layer_id", "") or "").strip()
        if not lid:
            continue
        layers.append(MapLayer(
            layer_id=lid,
            name=str(layer.get("name", "Layer") or "Layer"),
            visible=bool(layer.get("visible", True)),
            locked=bool(layer.get("locked", False)),
            opacity=max(0, min(100, _int(layer.get("opacity", 100), 100))),
            apply_to_base=bool(layer.get("apply_to_base", False)),
            notes=str(layer.get("notes", "") or ""),
        ))

    active_layer_id = str(data.get("active_layer_id", "") or "")
    if active_layer_id and all(l.layer_id != active_layer_id for l in layers):
        active_layer_id = ""

    ghost_overlays: list[GhostOverlay] = []
    for g in data.get("ghost_overlays") or []:
        if not isinstance(g, dict):
            continue
        gid = str(g.get("ghost_id", "") or "").strip()
        if not gid:
            continue
        sq = g.get("source_square", None)
        ci = g.get("source_corridor_index", None)
        si = g.get("source_symbol_index", None)
        ghost_overlays.append(GhostOverlay(
            ghost_id=gid,
            name=str(g.get("name", "Ghost") or "Ghost"),
            source_type=str(g.get("source_type", "whole_map") or "whole_map"),
            source_square=(None if sq in (None, "") else _int(sq, 0)),
            source_killa=str(g.get("source_killa", "") or ""),
            source_corridor_index=(None if ci in (None, "") else _int(ci, 0)),
            source_symbol_index=(None if si in (None, "") else _int(si, 0)),
            direction=str(g.get("direction", "E") or "E").upper(),
            distance_karams=_dec(g.get("distance_karams", "0"), Decimal("0")),
            unit=str(g.get("unit", "karam") or "karam").lower(),
            visible=bool(g.get("visible", True)),
            dotted=bool(g.get("dotted", True)),
            color=str(g.get("color", "#6B7280") or "#6B7280"),
            show_distance_label=bool(g.get("show_distance_label", True)),
            draw_target=bool(g.get("draw_target", False)),
            notes=str(g.get("notes", "") or ""),
            opacity=max(0, min(100, _int(g.get("opacity", 45), 45))),
            line_style=str(g.get("line_style", "dotted" if bool(g.get("dotted", True)) else "solid") or "dotted").lower(),
            label_position=str(g.get("label_position", "top") or "top").lower(),
            label_text=str(g.get("label_text", "") or ""),
        ))

    khewat_divisions: list[KhewatDivisionOverlay] = []
    for d in data.get("khewat_divisions") or []:
        if not isinstance(d, dict):
            continue
        did = str(d.get("division_id", "") or "").strip()
        if not did:
            continue
        before_land = [
            DivisionLandRow(
                square_no=str(r.get("square_no", "") or ""),
                killa_no=str(r.get("killa_no", "") or ""),
                area_text=str(r.get("area_text", "") or ""),
                owner_name=str(r.get("owner_name", "") or ""),
            )
            for r in (d.get("before_land") or [])
            if isinstance(r, dict)
        ]
        wanda_parts = [
            DivisionWandaPart(
                wanda_no=str(r.get("wanda_no", "") or ""),
                wanda_name=str(r.get("wanda_name", "") or ""),
                square_no=str(r.get("square_no", "") or ""),
                killa_no=str(r.get("killa_no", "") or ""),
                part_label=str(r.get("part_label", "") or ""),
                area_text=str(r.get("area_text", "") or ""),
                owner_name=str(r.get("owner_name", "") or ""),
                before_killa_no=str(r.get("before_killa_no", "") or ""),
            )
            for r in (d.get("wanda_parts") or [])
            if isinstance(r, dict)
        ]
        khewat_divisions.append(KhewatDivisionOverlay(
            division_id=did,
            name=str(d.get("name", "Khewat division") or "Khewat division"),
            source_kind=str(d.get("source_kind", "") or ""),
            source_label=str(d.get("source_label", "") or ""),
            location_text=str(d.get("location_text", "") or ""),
            before_land=before_land,
            wanda_parts=wanda_parts,
            show_before=bool(d.get("show_before", True)),
            show_after=bool(d.get("show_after", True)),
            visible=bool(d.get("visible", True)),
            color_before=str(d.get("color_before", "#2563EB") or "#2563EB"),
            color_after=str(d.get("color_after", "#059669") or "#059669"),
            schematic_offset_x_karam=_dec(d.get("schematic_offset_x_karam", "0"), Decimal("0")),
            schematic_offset_y_karam=_dec(d.get("schematic_offset_y_karam", "0"), Decimal("0")),
            notes=str(d.get("notes", "") or ""),
        ))

    return ShajraProject(
        schema_version=version,
        metadata=metadata,
        scale=scale,
        grid=grid,
        squares=squares,
        symbols=symbols,
        labels=labels,
        guides=guides,
        corridors=corridors,
        layers=layers,
        active_layer_id=active_layer_id,
        ghost_overlays=ghost_overlays,
        khewat_divisions=khewat_divisions,
    )


def save_project(project: ShajraProject, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = project_to_dict(project)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_project(path: str | Path) -> ShajraProject:
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectStoreError(f"Could not read project file: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProjectStoreError(f"Invalid JSON in project file: {exc}") from exc
    return project_from_dict(data)
