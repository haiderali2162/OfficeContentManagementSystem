"""Domain models for Aks Masavi Shajra.

Pure data structures (no Qt/Flet). JSON serialization is handled by
``shajra.services.project_store``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


SCHEMA_VERSION = 1

DEFAULT_KARAM_FEET = Decimal("5.5")
DEFAULT_KARAMS_PER_INCH = Decimal("40")
DEFAULT_KILLA_SIZE_KARAMS = Decimal("40")
DEFAULT_SQUARE_KILLA_ROWS = 5
DEFAULT_SQUARE_KILLA_COLS = 5


@dataclass(slots=True)
class VillageMetadata:
    village: str = ""
    hadbast_no: str = ""
    tehsil: str = ""
    district: str = ""
    prepared_by: str = ""
    verified_by: str = ""
    direction: str = "north"
    notes: str = ""
    # Footer / approval
    prepared_by_designation: str = "Patwari"
    verified_by_name: str = ""
    verified_by_designation: str = "Qanoongo"
    tehsildar_name: str = ""
    # Area totals (text/decimal strings in UI; keep flexible)
    total_area: str = ""
    agricultural_area: str = ""
    residential_area: str = ""
    industrial_area: str = ""
    river_area: str = ""
    graveyard_area: str = ""
    other_area: str = ""


@dataclass(slots=True)
class ScaleSettings:
    karams_per_inch: Decimal = DEFAULT_KARAMS_PER_INCH
    karam_feet: Decimal = DEFAULT_KARAM_FEET

    @property
    def feet_per_inch(self) -> Decimal:
        return self.karams_per_inch * self.karam_feet


@dataclass(slots=True)
class GridSettings:
    killa_size_karams: Decimal = DEFAULT_KILLA_SIZE_KARAMS
    square_rows: int = DEFAULT_SQUARE_KILLA_ROWS
    square_cols: int = DEFAULT_SQUARE_KILLA_COLS
    square_line_color: str = "#D32F2F"   # red
    killa_line_color: str = "#222222"    # black
    boundary_line_color: str = "#1565C0" # blue (user-selectable)

    @property
    def killas_per_square(self) -> int:
        return self.square_rows * self.square_cols

    @property
    def square_width_karams(self) -> Decimal:
        return self.killa_size_karams * Decimal(self.square_cols)

    @property
    def square_height_karams(self) -> Decimal:
        return self.killa_size_karams * Decimal(self.square_rows)


@dataclass(slots=True)
class Killa:
    """One killa (or partial killa) inside a square."""

    number: str  # "1", "1/1", "1/2/3" etc.
    name: str = ""  # optional user-defined name (shown optionally; number remains canonical)
    row: int = 0  # 0-based from top/north inside square
    col: int = 0  # 0-based from west inside square
    width_karams: Decimal = DEFAULT_KILLA_SIZE_KARAMS
    height_karams: Decimal = DEFAULT_KILLA_SIZE_KARAMS
    is_partial: bool = False
    parent_number: str | None = None
    notes: str = ""
    x_offset_karams: Decimal = Decimal("0")
    y_offset_karams: Decimal = Decimal("0")
    # Optional polygon vertices (square-local karams). When present, this takes
    # precedence over rect row/col/offset/size for rendering and splitting.
    polygon_points: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class Square:
    """One square (murabba) containing killas."""

    number: int
    grid_row: int = 0  # logical row from north to south (0 = top)
    grid_col: int = 0  # logical col from west to east (0 = west)
    killas: list[Killa] = field(default_factory=list)
    is_partial: bool = False
    notes: str = ""
    boundary_north: bool = False
    boundary_south: bool = False
    boundary_east: bool = False
    boundary_west: bool = False
    # Optional straight boundary cut (practical workflow; not freehand).
    cut_side: str = ""  # north/south/east/west
    cut_distance_karams: Decimal | None = None  # distance from cut_side into square


@dataclass(slots=True)
class VillageSymbol:
    """A village mark/symbol placed on the map."""

    symbol_type: str  # road, river, graveyard, etc.
    label: str = ""
    khasra_no: str = ""
    square_number: int | None = None
    killa_number: str | None = None
    points: list[dict[str, Any]] = field(default_factory=list)  # karam coords
    color: str = "#333333"
    notes: str = ""
    shape: str = "auto"  # auto|rectangle|circle|triangle|diamond|cross|line|star
    layer_id: str = ""  # "" = default/legacy layer


@dataclass(slots=True)
class MapLabel:
    """Free-standing text label placed anywhere on the shajra map."""

    text: str = ""
    x_karam: Decimal = Decimal("0")
    y_karam: Decimal = Decimal("0")
    font_family: str = "Arial"
    font_size: float = 10.0  # points (screen/print)
    bold: bool = False
    italic: bool = False
    color: str = "#111827"
    rotation: float = 0.0  # degrees counter-clockwise
    # Rich text / layer styling (additive; defaults preserve older labels)
    align: str = "left"  # left|center|right|justify
    underline: bool = False
    strike_out: bool = False
    caps: str = "normal"  # normal|upper|small
    vertical_align: str = "normal"  # normal|super|sub
    letter_spacing: float = 0.0  # pt tracking
    line_spacing: float = 1.0  # leading multiplier
    horizontal_scale: int = 100  # percent width stretch
    opacity: int = 100  # 0-100 layer opacity
    outline_color: str = ""
    outline_width: float = 0.0  # pt
    shadow_color: str = ""
    shadow_offset_x: float = 0.0  # pt
    shadow_offset_y: float = 0.0  # pt
    shadow_blur: float = 0.0  # pt
    background_color: str = ""
    background_opacity: int = 100  # 0-100
    padding: float = 2.0  # pt around text box (legacy fallback)
    padding_top: float | None = None
    padding_right: float | None = None
    padding_bottom: float | None = None
    padding_left: float | None = None
    paragraph_space_before: float = 0.0  # pt
    paragraph_space_after: float = 0.0  # pt
    text_indent: float = 0.0  # pt (first line)
    outline_opacity: int = 100  # 0-100
    shadow_opacity: int = 100  # 0-100
    corner_radius: float = 0.0  # pt
    box_width_karam: Decimal = Decimal("0")  # 0 = auto width text frame
    box_height_karam: Decimal = Decimal("0")  # 0 = auto height text frame
    locked: bool = False
    visible: bool = True
    layer_name: str = ""
    layer_id: str = ""  # "" = default/legacy map layer


@dataclass(slots=True)
class MapGuide:
    """Persistent horizontal or vertical ruler guide (karam coordinate)."""

    orientation: str = "vertical"  # "vertical" (X) or "horizontal" (Y)
    position_karam: Decimal = Decimal("0")
    layer_id: str = ""  # "" = default/legacy layer


@dataclass(slots=True)
class CorridorPoint:
    """One corridor path point in map-karam coordinates."""

    x_karam: Decimal = Decimal("0")
    y_karam: Decimal = Decimal("0")
    width_karam: Decimal | None = None  # None => use corridor default width


@dataclass(slots=True)
class CorridorFeature:
    """Road/stream/sam corridor crossing the map/killas."""

    corridor_type: str = "Road"  # Road, Stream, Sam, Drainage, Other
    name: str = ""
    number: str = ""
    width_karam: Decimal = Decimal("10")
    color: str = "#7C5A2B"
    label_interval_karams: Decimal = Decimal("100")
    points: list[CorridorPoint] = field(default_factory=list)
    notes: str = ""
    active: bool = True
    storage_mode: str = "corridor"  # corridor|symbol (UI preference)
    layer_id: str = ""  # "" = default/legacy layer
    fill_enabled: bool = True  # when False, draw outline only (no strip fill)


@dataclass(slots=True)
class MapLayer:
    """A drawing layer for overlays and (optionally) base map elements."""

    layer_id: str
    name: str = "Layer"
    visible: bool = True
    locked: bool = False
    opacity: int = 100  # 0-100
    apply_to_base: bool = False  # when True, layer visibility/opacity also affects squares/killas/base grid
    notes: str = ""


@dataclass(slots=True)
class GhostOverlay:
    """A ghost/offset copy of map geometry or an offset drawing target."""

    ghost_id: str
    name: str = "Ghost"
    source_type: str = "whole_map"  # whole_map|square|killa|corridor|symbol|offset_layer
    source_square: int | None = None
    source_killa: str = ""
    source_corridor_index: int | None = None
    source_symbol_index: int | None = None
    direction: str = "E"  # N,S,E,W
    distance_karams: Decimal = Decimal("0")
    unit: str = "karam"  # karam|foot|meter (distance converted to karams)
    visible: bool = True
    dotted: bool = True
    color: str = "#6B7280"
    show_distance_label: bool = True
    draw_target: bool = False  # option c: use as offset drawing target
    notes: str = ""
    opacity: int = 45  # 0-100 overlay opacity
    line_style: str = "dotted"  # dotted|dashed|solid
    label_position: str = "top"  # top|bottom|left|right|center|start|end
    label_text: str = ""  # custom label text; blank uses name+distance label


@dataclass(slots=True)
class DivisionLandRow:
    """One before-division land row from a saved khewat or Jeem Excel."""

    square_no: str = ""
    killa_no: str = ""
    area_text: str = ""
    owner_name: str = ""


@dataclass(slots=True)
class DivisionWandaPart:
    """One after-division land/part row assigned to a Wanda."""

    wanda_no: str = ""
    wanda_name: str = ""
    square_no: str = ""
    killa_no: str = ""  # new/part killa number shown after division
    part_label: str = ""
    area_text: str = ""
    owner_name: str = ""
    before_killa_no: str = ""  # original killa no for locating on the base map


@dataclass(slots=True)
class KhewatDivisionOverlay:
    """Saved before/after division data drawn on the Shajra map (Stage D)."""

    division_id: str
    name: str = "Khewat division"
    source_kind: str = ""  # saved_khewat|jeem_excel
    source_label: str = ""
    location_text: str = ""
    before_land: list[DivisionLandRow] = field(default_factory=list)
    wanda_parts: list[DivisionWandaPart] = field(default_factory=list)
    show_before: bool = True
    show_after: bool = True
    visible: bool = True
    color_before: str = "#2563EB"
    color_after: str = "#059669"
    schematic_offset_x_karam: Decimal = Decimal("0")
    schematic_offset_y_karam: Decimal = Decimal("0")
    notes: str = ""


@dataclass(slots=True)
class ShajraProject:
    schema_version: int = SCHEMA_VERSION
    metadata: VillageMetadata = field(default_factory=VillageMetadata)
    scale: ScaleSettings = field(default_factory=ScaleSettings)
    grid: GridSettings = field(default_factory=GridSettings)
    squares: list[Square] = field(default_factory=list)
    symbols: list[VillageSymbol] = field(default_factory=list)
    labels: list[MapLabel] = field(default_factory=list)
    guides: list[MapGuide] = field(default_factory=list)
    corridors: list[CorridorFeature] = field(default_factory=list)
    layers: list[MapLayer] = field(default_factory=list)
    active_layer_id: str = ""
    ghost_overlays: list[GhostOverlay] = field(default_factory=list)
    khewat_divisions: list[KhewatDivisionOverlay] = field(default_factory=list)
