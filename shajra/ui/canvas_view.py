"""QGraphicsView canvas for rendering Aks Masavi Shajra projects (Stage 2)."""

from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from shajra.models.project import GridSettings, Killa, ShajraProject, Square
from shajra.services.geometry_service import (
    killa_origin_karams, killa_polygon_points, locate_point, polygon_edge_lengths,
    point_in_polygon, snap_karam,
)


class ShajraCanvasView(QGraphicsView):
    """Pan/zoom view that renders squares and killas from a project model."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setBackgroundBrush(QColor("#FAFAF7"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._zoom = 1.0
        self.selection_callback = None  # callable(square_number, killa_number|None)
        self.mouse_move_callback = None  # callable(dict)
        self.point_callback = None  # callable(dict) for exact karam mark placement
        self.point_placement_enabled = False
        self.snap_karams: Decimal | None = Decimal("1")
        self.line_callback = None  # callable(dict) for segmented line drawing
        self.context_menu_callback = None  # callable(global_pos, context_dict)
        self.text_callback = None  # callable(dict) for free text placement
        self.label_callback = None  # callable(int|None) for label selection
        self.text_placement_enabled = False
        self.selected_label_index: int | None = None
        self._drag_label_index: int | None = None
        self._drag_label_last_scene = None
        self._label_handle_scene: dict[int, dict[str, QPointF]] = {}
        self._drag_label_handle = None  # ('resize'|'rotate', index)
        self.show_rulers = False
        self.show_guides = True
        self.show_symbol_legend = True
        self.snap_to_guides = True
        self.guide_snap_tolerance_karams = Decimal('1.5')
        self.selected_guide_index: int | None = None
        self._drag_guide_index: int | None = None
        self.guide_drag_start_callback = None  # callable(int)
        self.guide_drag_end_callback = None  # callable(int)
        self.guide_added_callback = None  # callable(orientation, position_karam)
        self.ruler_unit = 'karam'  # karam|feet|meter
        self.border_unit_scope = 'off'  # off|selected_killa|selected_square|all
        self.border_unit_step_karams = Decimal('5')
        self.cursor_scene_pos = None  # (x,y) in karams/scene units
        self._panning = False
        self._pan_start = None
        self._pan_button = None
        self._space_held = False
        self.hand_tool_enabled = False
        self._snap_indicator = None  # QGraphicsItem showing active snap point
        self.line_drawing_enabled = False
        self.draft_line_points: list[dict] = []
        self.draft_line_redo: list[dict] = []
        self._draft_line_mouse = None
        self.corridor_drawing_enabled = False
        self.draft_corridor_points: list[dict] = []
        self.draft_corridor_redo: list[dict] = []
        self._draft_corridor_mouse = None  # (x,y) scene coords for rubber-band preview
        self.corridor_callback = None  # callable(dict)
        self.corridor_selection_callback = None  # callable(int|None)
        self.selected_corridor_index: int | None = None
        self.corridor_impact_overlays: list[tuple[float, float, str]] = []
        self.selected_symbol_index: int | None = None
        self.symbol_callback = None  # callable(int|None)
        # Display options (configurable via Settings dialog).
        self.square_number_font_size: float = 9.0
        self.killa_number_font_size: float = 7.0
        self.numbers_fixed_screen_size: bool = True
        self.hide_empty_killas: bool = False
        self.hide_empty_killas_global: bool = False
        self.square_no_on_each_killa: bool = False
        self.symbol_move_enabled = False
        self._drag_symbol_index: int | None = None
        self._drag_last_scene = None
        self.symbol_drag_start_callback = None  # callable(int)
        self.symbol_drag_end_callback = None  # callable(int)
        # Khewat/Wanda schematic drag (additive)
        self._schematic_blocks: list[dict] = []
        self._drag_division_id: str | None = None
        self._drag_division_last_scene = None
        self.division_drag_callback = None  # callable(str|None)
        self.selected_vertex_index: int | None = None
        self._drag_vertex_index: int | None = None
        self.vertex_insert_enabled = False
        self.vertex_delete_enabled = False
        self.selected_square: int | None = None
        self.selected_killa: str | None = None
        self.selected_cells: set[tuple[int, str]] = set()  # multi-select (sq, killa)
        self.setMouseTracking(True)

    def wheelEvent(self, event):  # type: ignore[override]
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.15 if delta > 0 else 1 / 1.15
        self._apply_zoom_factor(factor)

    def _apply_zoom_factor(self, factor: float) -> None:
        new_zoom = self._zoom * factor
        if 0.05 <= new_zoom <= 40.0:
            self.scale(factor, factor)
            self._zoom = new_zoom

    def zoom_in(self) -> None:
        self._apply_zoom_factor(1.2)

    def zoom_out(self) -> None:
        self._apply_zoom_factor(1 / 1.2)

    def _any_placement_tool(self) -> bool:
        return any((
            self.point_placement_enabled,
            self.line_drawing_enabled,
            self.corridor_drawing_enabled,
            self.text_placement_enabled,
            self.vertex_insert_enabled,
            self.vertex_delete_enabled,
            self.symbol_move_enabled,
            self.hand_tool_enabled,
        ))

    def _update_tool_cursor(self) -> None:
        if self._panning:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._space_held or self.hand_tool_enabled:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self.symbol_move_enabled:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        elif any((self.point_placement_enabled, self.line_drawing_enabled,
                  self.corridor_drawing_enabled, self.text_placement_enabled,
                  self.vertex_insert_enabled)):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self.vertex_delete_enabled:
            self.setCursor(Qt.CursorShape.ForbiddenCursor)
        else:
            self.unsetCursor()

    def _sync_drag_mode(self) -> None:
        self.setDragMode(
            QGraphicsView.DragMode.NoDrag if self._any_placement_tool()
            else QGraphicsView.DragMode.ScrollHandDrag
        )
        if not self._any_placement_tool():
            self.hand_tool_enabled = False
        self._update_tool_cursor()
        if not (self.snap_karams is not None and self._any_placement_tool() and not self.hand_tool_enabled):
            self._clear_snap_indicator()

    def set_hand_tool(self, enabled: bool) -> None:
        """Explicit Hand/Pan tool (Photoshop-style H); left-drag pans without drawing."""
        self.hand_tool_enabled = bool(enabled)
        if self.hand_tool_enabled:
            self.point_placement_enabled = False
            self.line_drawing_enabled = False
            self.corridor_drawing_enabled = False
            self.text_placement_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
        self._sync_drag_mode()

    def _is_pan_gesture(self, event) -> bool:
        """Middle-drag anywhere, or left-drag while Space is held / Hand tool active."""
        button = event.button()
        if button == Qt.MouseButton.MiddleButton:
            return True
        return button == Qt.MouseButton.LeftButton and (self._space_held or self.hand_tool_enabled)

    def _begin_pan(self, event) -> bool:
        if not self._is_pan_gesture(event):
            return False
        self._panning = True
        self._pan_button = event.button()
        self._pan_start = self._event_viewport_position(event).toPoint()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self._clear_snap_indicator()
        event.accept()
        return True

    def _end_pan(self, event=None) -> None:
        self._panning = False
        self._pan_start = None
        self._pan_button = None
        self._update_tool_cursor()

    def set_point_placement(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        """Enable click-to-place marks at exact (snapped) karam coordinates."""
        self.point_placement_enabled = bool(enabled)
        self.snap_karams = snap_karams
        if self.point_placement_enabled:
            self.line_drawing_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
            self.corridor_drawing_enabled = False
            self.hand_tool_enabled = False
            self.draft_corridor_points = []
            self.draft_line_points = []
        self._sync_drag_mode()

    def set_line_drawing(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        """Enable segmented boundary/line drawing by clicking points."""
        self.line_drawing_enabled = bool(enabled)
        self.snap_karams = snap_karams
        if self.line_drawing_enabled:
            self.point_placement_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
            self.corridor_drawing_enabled = False
            self.hand_tool_enabled = False
            # Preserve existing draft points so users can resume after pan/hand tool.
        else:
            # Keep draft points when leaving the tool temporarily; explicit cancel clears them.
            self._draft_line_mouse = None
        self._sync_drag_mode()

    def set_corridor_drawing(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        """Enable road/stream corridor drawing by clicking points."""
        self.corridor_drawing_enabled = bool(enabled)
        self.snap_karams = snap_karams
        if self.corridor_drawing_enabled:
            self.point_placement_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
            self.line_drawing_enabled = False
            self.hand_tool_enabled = False
            # Preserve existing draft points so users can resume after pan/hand tool.
        else:
            # Keep draft points when leaving the tool temporarily; explicit cancel clears them.
            self._draft_corridor_mouse = None
        self._sync_drag_mode()

    def set_symbol_move(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        """Enable drag-to-move for selected point/polyline symbol."""
        self.symbol_move_enabled = bool(enabled)
        self.snap_karams = snap_karams
        self._drag_symbol_index = None
        self._drag_last_scene = None
        self._drag_vertex_index = None
        if self.symbol_move_enabled:
            self.point_placement_enabled = False
            self.line_drawing_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
            self.hand_tool_enabled = False
            self.draft_line_points = []
        self._sync_drag_mode()

    def set_vertex_insert(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        self.vertex_insert_enabled = bool(enabled)
        self.snap_karams = snap_karams
        if self.vertex_insert_enabled:
            self.point_placement_enabled = False
            self.line_drawing_enabled = False
            self.symbol_move_enabled = False
            self.vertex_delete_enabled = False
            self.hand_tool_enabled = False
            self.draft_line_points = []
        self._sync_drag_mode()

    def set_vertex_delete(self, enabled: bool) -> None:
        self.vertex_delete_enabled = bool(enabled)
        if self.vertex_delete_enabled:
            self.point_placement_enabled = False
            self.line_drawing_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.hand_tool_enabled = False
            self.draft_line_points = []
        self._sync_drag_mode()

    def _layer_by_id(self, project: ShajraProject, layer_id: str | None):
        lid = str(layer_id or "")
        if not lid:
            return None
        for layer in (getattr(project, 'layers', None) or []):
            if str(getattr(layer, 'layer_id', '')) == lid:
                return layer
        return None

    def _layer_is_visible(self, project: ShajraProject, layer_id: str | None) -> bool:
        layer = self._layer_by_id(project, layer_id)
        return True if layer is None else bool(getattr(layer, 'visible', True))

    def _layer_is_locked(self, project: ShajraProject, layer_id: str | None) -> bool:
        layer = self._layer_by_id(project, layer_id)
        return False if layer is None else bool(getattr(layer, 'locked', False))

    def _layer_opacity(self, project: ShajraProject, layer_id: str | None) -> float:
        layer = self._layer_by_id(project, layer_id)
        if layer is None:
            return 1.0
        try:
            val = int(getattr(layer, 'opacity', 100))
        except (TypeError, ValueError):
            val = 100
        val = max(0, min(100, val))
        return val / 100.0

    def _base_layer_visible(self, project: ShajraProject) -> bool:
        for layer in (getattr(project, 'layers', None) or []):
            if bool(getattr(layer, 'apply_to_base', False)) and not bool(getattr(layer, 'visible', True)):
                return False
        return True

    def _base_layer_opacity(self, project: ShajraProject) -> float:
        opacity = 1.0
        for layer in (getattr(project, 'layers', None) or []):
            if bool(getattr(layer, 'apply_to_base', False)):
                try:
                    val = int(getattr(layer, 'opacity', 100))
                except (TypeError, ValueError):
                    val = 100
                opacity *= max(0, min(100, val)) / 100.0
        return opacity

    def _apply_item_layer_style(self, item, project: ShajraProject, layer_id: str | None) -> None:
        opacity = self._layer_opacity(project, layer_id)
        if opacity < 1.0:
            item.setOpacity(opacity)

    def _apply_layer_opacity_to_new_items(self, project: ShajraProject, layer_id: str | None, before_items: list) -> None:
        opacity = self._layer_opacity(project, layer_id)
        if opacity >= 1.0:
            return
        before = set(before_items)
        for item in self._scene.items():
            if item not in before:
                try:
                    item.setOpacity(opacity)
                except Exception:
                    pass

    def _ghost_offset_karams(self, project: ShajraProject, ghost) -> tuple[float, float, float]:
        """Return (dx, dy, distance_in_karams) for a ghost overlay."""
        try:
            dist = Decimal(str(getattr(ghost, 'distance_karams', '0') or '0'))
        except Exception:
            dist = Decimal('0')
        unit = str(getattr(ghost, 'unit', 'karam') or 'karam').lower()
        feet_per_karam = Decimal(str(getattr(getattr(project, 'scale', None), 'karam_feet', Decimal('5.5')) or '5.5'))
        if unit == 'foot':
            dist_k = dist / feet_per_karam if feet_per_karam else dist
        elif unit == 'meter':
            dist_k = (dist * Decimal('3.280839895')) / feet_per_karam if feet_per_karam else dist
        else:
            dist_k = dist
        d = float(dist_k)
        direction = str(getattr(ghost, 'direction', 'E') or 'E').upper()
        dx = d if direction == 'E' else (-d if direction == 'W' else 0.0)
        dy = -d if direction == 'N' else (d if direction == 'S' else 0.0)
        return dx, dy, d

    def render_project(self, project: ShajraProject, measurement_unit: str = "karams", show_measurements: bool = True) -> None:
        self._project = project
        self._measurement_unit = measurement_unit
        self._show_measurements = show_measurements
        h_val = self.horizontalScrollBar().value()
        v_val = self.verticalScrollBar().value()
        had_items = bool(self._scene.items())
        self._scene.clear()
        self._snap_indicator = None
        self._label_handle_scene = {}
        grid = project.grid
        base_visible = self._base_layer_visible(project)
        base_opacity = self._base_layer_opacity(project)
        base_start = len(self._scene.items())
        if base_visible:
            for square in project.squares:
                self._draw_square(square, grid, project, measurement_unit, show_measurements)
            self._draw_border_units(project)
            self._draw_meta_overlay(project)
            if base_opacity < 1.0:
                for item in list(self._scene.items()):
                    item.setOpacity(base_opacity)
        self._draw_ghost_overlays(project)
        self._draw_symbols(project)
        self._draw_corridors(project)
        self._draw_selected_corridor_highlight(project)
        self._draw_khewat_divisions(project)
        self._draw_labels(project)
        self._draw_symbol_selection(project)
        self._draw_draft_line()
        self._draw_draft_corridor()
        if base_visible:
            self._draw_selection(project)
        # Left-side legend for symbols/corridors currently used on the map.
        bounds = self._scene.itemsBoundingRect()
        if not bounds.isNull():
            self._draw_symbol_legend(project, bounds.x() - 95.0, bounds.y())
        self._scene.setSceneRect(self._scene.itemsBoundingRect().adjusted(-60, -80, 60, 100))
        # Preserve view position on re-render (e.g. clicking empty canvas) so drawing doesn't "jump".
        if had_items:
            self.horizontalScrollBar().setValue(h_val)
            self.verticalScrollBar().setValue(v_val)

    def _draw_meta_overlay(self, project: ShajraProject) -> None:
        rect = self._scene.itemsBoundingRect()
        if rect.isNull():
            # Use stable origin when canvas is empty; never use stale sceneRect (it grows on re-render).
            rect = QRectF(0.0, 0.0, float(project.grid.square_width_karams), float(project.grid.square_height_karams))
        x = rect.x()
        top = rect.y() - 40
        bottom = rect.y() + rect.height() + 8
        m = project.metadata
        title = f"Village: {m.village or '-'} | Hadbast: {m.hadbast_no or '-'} | Tehsil: {m.tehsil or '-'} | District: {m.district or '-'}"
        title_item = QGraphicsSimpleTextItem(title)
        title_item.setBrush(QColor("#111827"))
        tf = QFont(); tf.setPointSizeF(8); tf.setBold(True); title_item.setFont(tf)
        title_item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        title_item.setPos(x, top)
        self._scene.addItem(title_item)

        # Direction indicator
        direction = (m.direction or "north").upper()
        dir_item = QGraphicsSimpleTextItem(f"Direction: {direction}  (N ^)")
        dir_item.setBrush(QColor("#0F766E"))
        df = QFont(); df.setPointSizeF(8); df.setBold(True); dir_item.setFont(df)
        dir_item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        dir_item.setPos(x, top + 16)
        self._scene.addItem(dir_item)

        footer = (
            f"Prepared by: {m.prepared_by or '-'} ({m.prepared_by_designation or '-'})   "
            f"Verified by: {m.verified_by_name or m.verified_by or '-'} ({m.verified_by_designation or '-'})   "
            f"Tehsildar: {m.tehsildar_name or '-'}"
        )
        footer_item = QGraphicsSimpleTextItem(footer)
        footer_item.setBrush(QColor("#374151"))
        ff = QFont(); ff.setPointSizeF(7); footer_item.setFont(ff)
        footer_item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        footer_item.setPos(x, bottom)
        self._scene.addItem(footer_item)

        totals = []
        for label, val in [("Total", m.total_area), ("Agri", m.agricultural_area), ("Res", m.residential_area), ("Ind", m.industrial_area), ("River", m.river_area), ("Graveyard", m.graveyard_area), ("Other", m.other_area)]:
            if str(val or "").strip():
                totals.append(f"{label}: {val}")
        if totals:
            totals_item = QGraphicsSimpleTextItem("Areas: " + " | ".join(totals))
            totals_item.setBrush(QColor("#374151"))
            af = QFont(); af.setPointSizeF(7); totals_item.setFont(af)
            totals_item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            totals_item.setPos(x, bottom + 14)
            self._scene.addItem(totals_item)

    def _draw_ghost_overlays(self, project: ShajraProject) -> None:
        from shajra.services.corridor_service import corridor_points_xy, corridor_strip_polygons
        overlays = list(getattr(project, 'ghost_overlays', None) or [])
        if not overlays:
            return
        grid = project.grid
        for ghost in overlays:
            if not bool(getattr(ghost, 'visible', True)):
                continue
            dx, dy, dist_k = self._ghost_offset_karams(project, ghost)
            color = QColor(getattr(ghost, 'color', '#6B7280') or '#6B7280')
            if not color.isValid():
                color = QColor('#6B7280')
            opacity_pct = max(0, min(100, int(getattr(ghost, 'opacity', 45) or 45)))
            alpha = max(0, min(255, int(round(255 * opacity_pct / 100.0))))
            line_style = str(getattr(ghost, 'line_style', '') or ('dotted' if bool(getattr(ghost, 'dotted', True)) else 'solid')).lower()
            style_map = {
                'dotted': Qt.PenStyle.DotLine,
                'dashed': Qt.PenStyle.DashLine,
                'solid': Qt.PenStyle.SolidLine,
            }
            pen = QPen(QColor(color.red(), color.green(), color.blue(), alpha), 1.2)
            pen.setCosmetic(True)
            pen.setStyle(style_map.get(line_style, Qt.PenStyle.DotLine))
            brush = QBrush(QColor(color.red(), color.green(), color.blue(), max(0, min(255, int(alpha * 0.35)))))
            source_type = str(getattr(ghost, 'source_type', 'whole_map') or 'whole_map').lower()
            custom_label = str(getattr(ghost, 'label_text', '') or '').strip()
            if custom_label:
                label_text = custom_label
            else:
                label_parts = [str(getattr(ghost, 'name', 'Ghost') or 'Ghost')]
                if bool(getattr(ghost, 'show_distance_label', True)):
                    unit = str(getattr(ghost, 'unit', 'karam') or 'karam')
                    label_parts.append(f"{getattr(ghost,'direction','E')} {getattr(ghost,'distance_karams','0')} {unit}")
                label_text = " | ".join(label_parts)
            label_pos = str(getattr(ghost, 'label_position', 'top') or 'top').lower()

            def add_label(x, y, w=0.0, h=0.0):
                if not label_text:
                    return
                t = QGraphicsSimpleTextItem(label_text)
                t.setBrush(QColor(color.red(), color.green(), color.blue(), alpha))
                f = QFont(); f.setPointSizeF(7); t.setFont(f)
                t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                px = float(x) + dx
                py = float(y) + dy
                if label_pos == 'bottom':
                    px, py = px, py + float(h) + 2.0
                elif label_pos == 'left':
                    px, py = px - 4.0, py + float(h) / 2.0
                elif label_pos == 'right':
                    px, py = px + float(w) + 2.0, py + float(h) / 2.0
                elif label_pos == 'center':
                    px, py = px + float(w) / 2.0, py + float(h) / 2.0
                elif label_pos == 'start':
                    px, py = px, py
                elif label_pos == 'end':
                    px, py = px + float(w), py + float(h)
                else:  # top
                    px, py = px, py - 10.0
                t.setPos(px, py)
                self._scene.addItem(t)

            def draw_poly(points, close=True):
                if len(points) < 2:
                    return
                qpts = [QPointF(float(p[0]) + dx, float(p[1]) + dy) for p in points]
                if close and len(qpts) >= 3:
                    poly = QGraphicsPolygonItem(QPolygonF(qpts))
                    poly.setPen(pen); poly.setBrush(brush)
                    self._scene.addItem(poly)
                else:
                    for a,b in zip(qpts, qpts[1:]):
                        line = QGraphicsLineItem(a.x(), a.y(), b.x(), b.y())
                        line.setPen(pen)
                        self._scene.addItem(line)

            def draw_rect(x, y, w, h):
                item = QGraphicsRectItem(float(x)+dx, float(y)+dy, float(w), float(h))
                item.setPen(pen); item.setBrush(brush)
                self._scene.addItem(item)

            if source_type == 'offset_layer':
                # Option C: no source geometry copy; show a small marker at map origin offset.
                add_label(0, 0)
                marker = QGraphicsEllipseItem(-2+dx, -2+dy, 4, 4)
                marker.setPen(pen); marker.setBrush(brush)
                self._scene.addItem(marker)
                continue

            if source_type == 'whole_map':
                min_x = min_y = max_x = max_y = None
                for sq in project.squares:
                    sx = float(sq.grid_col) * float(grid.square_width_karams)
                    sy = float(sq.grid_row) * float(grid.square_height_karams)
                    sw = float(grid.square_width_karams)
                    sh = float(grid.square_height_karams)
                    draw_rect(sx, sy, sw, sh)
                    min_x = sx if min_x is None else min(min_x, sx)
                    min_y = sy if min_y is None else min(min_y, sy)
                    max_x = (sx + sw) if max_x is None else max(max_x, sx + sw)
                    max_y = (sy + sh) if max_y is None else max(max_y, sy + sh)
                    for k in sq.killas:
                        ox, oy = killa_origin_karams(k, grid)
                        pts = killa_polygon_points(k, grid)
                        if pts and len(pts) >= 3:
                            draw_poly([(sx+float(p[0]), sy+float(p[1])) for p in pts], close=True)
                        else:
                            draw_rect(sx+float(ox), sy+float(oy), float(k.width_karams), float(k.height_karams))
                if min_x is not None:
                    add_label(min_x, min_y, (max_x - min_x), (max_y - min_y))
                else:
                    add_label(0, 0)
                continue

            if source_type in ('square', 'killa'):
                sq_no = getattr(ghost, 'source_square', None)
                sq = next((s for s in project.squares if str(s.number) == str(sq_no)), None)
                if sq is None:
                    continue
                sx = float(sq.grid_col) * float(grid.square_width_karams)
                sy = float(sq.grid_row) * float(grid.square_height_karams)
                if source_type == 'square':
                    draw_rect(sx, sy, float(grid.square_width_karams), float(grid.square_height_karams))
                    for k in sq.killas:
                        ox, oy = killa_origin_karams(k, grid)
                        pts = killa_polygon_points(k, grid)
                        if pts and len(pts) >= 3:
                            draw_poly([(sx+float(p[0]), sy+float(p[1])) for p in pts], close=True)
                        else:
                            draw_rect(sx+float(ox), sy+float(oy), float(k.width_karams), float(k.height_karams))
                    add_label(sx, sy, float(grid.square_width_karams), float(grid.square_height_karams))
                else:
                    k_no = str(getattr(ghost, 'source_killa', '') or '')
                    k = next((kk for kk in sq.killas if str(kk.number) == k_no), None)
                    if k is None:
                        continue
                    ox, oy = killa_origin_karams(k, grid)
                    pts = killa_polygon_points(k, grid)
                    if pts and len(pts) >= 3:
                        draw_poly([(sx+float(p[0]), sy+float(p[1])) for p in pts], close=True)
                    else:
                        draw_rect(sx+float(ox), sy+float(oy), float(k.width_karams), float(k.height_karams))
                    add_label(sx+float(ox), sy+float(oy), float(k.width_karams), float(k.height_karams))
                continue

            if source_type == 'corridor':
                idx = getattr(ghost, 'source_corridor_index', None)
                entries = self._corridor_entries(project)
                if idx is None or not (0 <= int(idx) < len(entries)):
                    continue
                _kind, c = entries[int(idx)]
                pts = corridor_points_xy(c)
                if len(pts) >= 2:
                    for strip in corridor_strip_polygons(c):
                        draw_poly([(float(p[0]), float(p[1])) for p in strip], close=True)
                    draw_poly([(float(p[0]), float(p[1])) for p in pts], close=False)
                    add_label(pts[0][0], pts[0][1])
                continue

            if source_type == 'symbol':
                idx = getattr(ghost, 'source_symbol_index', None)
                syms = list(getattr(project, 'symbols', None) or [])
                if idx is None or not (0 <= int(idx) < len(syms)):
                    continue
                sym = syms[int(idx)]
                points = list(getattr(sym, 'points', None) or [])
                if points and len(points) >= 2 and str(getattr(sym, 'shape', '')).lower() == 'polyline':
                    draw_poly([(float(p.get('x_karam',0)), float(p.get('y_karam',0))) for p in points if isinstance(p, dict)], close=False)
                    if points:
                        add_label(float(points[0].get('x_karam',0)), float(points[0].get('y_karam',0)))
                elif points:
                    p0 = points[0]
                    if isinstance(p0, dict):
                        x = float(p0.get('x_karam', 0)); y = float(p0.get('y_karam', 0))
                        s = float(p0.get('size_karams', 10) or 10)
                        draw_rect(x-s/2, y-s/2, s, s)
                        add_label(x, y)
                continue

    def _draw_symbols(self, project: ShajraProject) -> None:
        from shajra.services.corridor_service import corridor_from_symbol
        grid = project.grid
        for sym in project.symbols:
            if not self._layer_is_visible(project, getattr(sym, 'layer_id', '')):
                continue
            before = list(self._scene.items())
            # Exact karam points take priority over square/killa placement.
            if getattr(sym, "points", None):
                if (sym.shape or "").lower() == "polyline" and len(sym.points) >= 2:
                    if corridor_from_symbol(sym) is None:
                        self._draw_polyline_symbol(sym)
                    self._apply_layer_opacity_to_new_items(project, getattr(sym, 'layer_id', ''), before)
                    continue
                drawn = False
                for point in sym.points:
                    if not isinstance(point, dict):
                        continue
                    try:
                        px = Decimal(str(point.get("x_karam", 0)))
                        py = Decimal(str(point.get("y_karam", 0)))
                        size = Decimal(str(point.get("size_karams", grid.killa_size_karams / 2)))
                    except Exception:
                        continue
                    if size <= 0:
                        continue
                    s = float(size)
                    self._draw_one_symbol(sym, float(px) - s / 2, float(py) - s / 2, s, s)
                    drawn = True
                if drawn:
                    self._apply_layer_opacity_to_new_items(project, getattr(sym, 'layer_id', ''), before)
                    continue

            x = y = w = h = None
            if sym.square_number is not None:
                for sq in project.squares:
                    if sq.number == sym.square_number:
                        sx = float(sq.grid_col) * float(grid.square_width_karams)
                        sy = float(sq.grid_row) * float(grid.square_height_karams)
                        # default: whole square
                        x, y, w, h = sx + 2, sy + 2, float(grid.square_width_karams) - 4, float(grid.square_height_karams) - 4
                        if sym.killa_number:
                            for k in sq.killas:
                                if str(k.number) == str(sym.killa_number):
                                    ox, oy = killa_origin_karams(k, grid)
                                    x = sx + float(ox) + 1
                                    y = sy + float(oy) + 1
                                    w = float(k.width_karams) - 2
                                    h = float(k.height_karams) - 2
                                    break
                        break
            if x is None:
                rect = self._scene.itemsBoundingRect()
                x = (rect.x() if not rect.isNull() else 0) - 40
                y = (rect.y() if not rect.isNull() else 0)
                w, h = 20, 20
            self._draw_one_symbol(sym, x, y, w, h)
            self._apply_layer_opacity_to_new_items(project, getattr(sym, 'layer_id', ''), before)

    def _draw_edge_ruler(
        self,
        start_x: float,
        start_y: float,
        length: float,
        horizontal: bool,
        origin_karam: Decimal,
        step_karam: Decimal,
        color: QColor,
    ) -> None:
        """Draw document-style karam graduations along one edge."""
        if length <= 0 or step_karam <= 0:
            return
        pen = QPen(color, 0.8)
        font = QFont()
        font.setPointSizeF(5)
        tick = 2.0
        n = int(float(step_karam))
        if n <= 0:
            return
        for k in range(0, int(length // n) + 1):
            offset = k * n
            if offset > length:
                break
            val = origin_karam + Decimal(offset)
            label = format(val.normalize(), 'f') if hasattr(val, 'normalize') else str(val)
            if horizontal:
                x = start_x + offset
                self._scene.addLine(x, start_y, x, start_y - tick, pen)
                t = QGraphicsSimpleTextItem(label)
                t.setFont(font)
                t.setBrush(color)
                t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                t.setPos(x - 4, start_y - tick - 8)
                self._scene.addItem(t)
            else:
                y = start_y + offset
                self._scene.addLine(start_x, y, start_x - tick, y, pen)
                t = QGraphicsSimpleTextItem(label)
                t.setFont(font)
                t.setBrush(color)
                t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                t.setPos(start_x - tick - (len(label) * 3.5 + 2), y - 4)
                self._scene.addItem(t)

    def _draw_border_units(self, project: ShajraProject) -> None:
        scope = str(getattr(self, 'border_unit_scope', 'off') or 'off').lower()
        if scope == 'off':
            return
        try:
            step = Decimal(str(getattr(self, 'border_unit_step_karams', Decimal('5')) or 5))
        except (TypeError, ValueError):
            step = Decimal('5')
        if step <= 0:
            step = Decimal('5')
        color = QColor('#0F766E')
        squares = list(project.squares)
        sel_sq = getattr(self, 'selected_square', None)
        sel_killa = getattr(self, 'selected_killa', None)
        if scope in ('selected_square', 'selected_killa'):
            squares = [s for s in squares if str(s.number) == str(sel_sq)]
        sw = float(project.grid.square_width_karams)
        sh = float(project.grid.square_height_karams)
        for square in squares:
            x0 = float(square.grid_col) * sw
            y0 = float(square.grid_row) * sh
            self._draw_edge_ruler(x0, y0, sw, True, Decimal('0'), step, color)
            self._draw_edge_ruler(x0, y0, sh, False, Decimal('0'), step, color)
            for killa in square.killas:
                if scope == 'selected_killa' and str(sel_killa) not in (str(killa.number), str(f"{square.number}/{killa.number}")):
                    continue
                if getattr(killa, 'polygon_points', None) and len(killa.polygon_points) >= 3:
                    def _ptxy(p):
                        if isinstance(p, dict):
                            return float(p.get('x', p.get('x_karam', 0))), float(p.get('y', p.get('y_karam', 0)))
                        return float(p[0]), float(p[1])
                    pts_xy = [_ptxy(p) for p in killa.polygon_points]
                    xs = [p[0] for p in pts_xy]
                    ys = [p[1] for p in pts_xy]
                    ox, oy = Decimal(str(min(xs))), Decimal(str(min(ys)))
                    kx, ky = x0 + float(ox), y0 + float(oy)
                    kw = max(xs) - min(xs)
                    kh = max(ys) - min(ys)
                else:
                    ox, oy = killa_origin_karams(killa, project.grid)
                    kx, ky = x0 + float(ox), y0 + float(oy)
                    kw = float(killa.width_karams)
                    kh = float(killa.height_karams)
                self._draw_edge_ruler(kx, ky, kw, True, ox, step, color)
                self._draw_edge_ruler(kx, ky, kh, False, oy, step, color)

    def _draw_labels(self, project: ShajraProject) -> None:
        from shajra.ui.label_render import TextLabelItem

        for idx, lbl in enumerate(getattr(project, 'labels', None) or []):
            if not self._layer_is_visible(project, getattr(lbl, 'layer_id', '')):
                continue
            text = str(getattr(lbl, 'text', '') or '')
            if not text:
                continue
            before = list(self._scene.items())
            item = TextLabelItem(lbl)
            item.setVisible(bool(getattr(lbl, 'visible', True)))
            try:
                item.setRotation(float(getattr(lbl, 'rotation', 0.0) or 0.0))
            except (TypeError, ValueError):
                pass
            item.setPos(float(lbl.x_karam), float(lbl.y_karam))
            self._scene.addItem(item)
            if self.selected_label_index == idx:
                br = item.boundingRect().adjusted(-3, -3, 3, 3)
                sel = QGraphicsRectItem(br)
                sel.setPen(QPen(QColor('#2563EB'), 1.5))
                sel.setBrush(QBrush(QColor(37, 99, 235, 30)))
                sel.setPos(item.pos())
                try:
                    sel.setRotation(item.rotation())
                except Exception:
                    pass
                self._scene.addItem(sel)
                # Resize + rotate handles (scene-space, drawn after transform via item group)
                try:
                    from PySide6.QtGui import QTransform
                    tr = QTransform()
                    tr.translate(float(lbl.x_karam), float(lbl.y_karam))
                    tr.rotate(float(getattr(lbl, 'rotation', 0.0) or 0.0))
                    corners = {
                        'resize': tr.map(br.bottomRight()),
                        'rotate': tr.map(QPointF(br.center().x(), br.top() - 10)),
                    }
                    self._label_handle_scene = getattr(self, '_label_handle_scene', {})
                    self._label_handle_scene[idx] = corners
                    # rotate stem
                    stem = self._scene.addLine(tr.map(QPointF(br.center().x(), br.top())).x(),
                                               tr.map(QPointF(br.center().x(), br.top())).y(),
                                               corners['rotate'].x(), corners['rotate'].y(),
                                               QPen(QColor('#2563EB'), 1.0))
                    # rotate handle
                    rh = QGraphicsRectItem(corners['rotate'].x()-3, corners['rotate'].y()-3, 6, 6)
                    rh.setPen(QPen(QColor('#2563EB'), 1.0)); rh.setBrush(QBrush(QColor('#FFFFFF')))
                    self._scene.addItem(rh)
                    # resize handle
                    rs = QGraphicsRectItem(corners['resize'].x()-3, corners['resize'].y()-3, 6, 6)
                    rs.setPen(QPen(QColor('#2563EB'), 1.0)); rs.setBrush(QBrush(QColor('#DBEAFE')))
                    self._scene.addItem(rs)
                except Exception:
                    pass
            self._apply_layer_opacity_to_new_items(project, getattr(lbl, 'layer_id', ''), before)

    def _hit_test_label_handle(self, scene_x: float, scene_y: float):
        # Returns ('resize'|'rotate', index) or None
        best = None
        best_d = 2.5
        for idx, handles in (getattr(self, '_label_handle_scene', None) or {}).items():
            for kind, pt in handles.items():
                d = ((float(pt.x()) - scene_x) ** 2 + (float(pt.y()) - scene_y) ** 2) ** 0.5
                if d <= best_d:
                    best_d = d
                    best = (kind, idx)
        return best

    def _hit_test_label(self, project: ShajraProject, scene_x: float, scene_y: float) -> int | None:
        from shajra.ui.label_render import label_scene_bounding_rect

        best = None
        best_d = 6.0
        for idx, lbl in enumerate(getattr(project, 'labels', None) or []):
            if not bool(getattr(lbl, 'visible', True)):
                continue
            if not self._layer_is_visible(project, getattr(lbl, 'layer_id', '')):
                continue
            if self._layer_is_locked(project, getattr(lbl, 'layer_id', '')):
                continue
            if not str(getattr(lbl, 'text', '') or '').strip():
                continue
            rect = label_scene_bounding_rect(lbl)
            d = max(rect.left() - scene_x, 0.0, scene_x - rect.right()) ** 2
            d += max(rect.top() - scene_y, 0.0, scene_y - rect.bottom()) ** 2
            d = d ** 0.5
            if d <= best_d:
                best_d = d
                best = idx
        return best

    def set_text_placement(self, enabled: bool, snap_karams: Decimal | None = None) -> None:
        self.text_placement_enabled = bool(enabled)
        self.snap_karams = snap_karams
        if self.text_placement_enabled:
            self.point_placement_enabled = False
            self.line_drawing_enabled = False
            self.symbol_move_enabled = False
            self.vertex_insert_enabled = False
            self.vertex_delete_enabled = False
            self.hand_tool_enabled = False
            self.draft_line_points = []
        self._sync_drag_mode()

    def _killa_is_cut(self, square, killa, grid) -> bool:
        cut_side = (getattr(square, 'cut_side', '') or '').lower()
        cut_dist = getattr(square, 'cut_distance_karams', None)
        if not cut_side or cut_dist is None:
            return False
        try:
            d = float(cut_dist)
        except Exception:
            return False
        if d <= 0:
            return False
        ox, oy = killa_origin_karams(killa, grid)
        cx = float(ox) + float(killa.width_karams) / 2.0
        cy = float(oy) + float(killa.height_karams) / 2.0
        sw = float(grid.square_width_karams)
        sh = float(grid.square_height_karams)
        # Keep the side indicated as retained distance from that side.
        if cut_side == 'north':
            return cy > d
        if cut_side == 'south':
            return cy < (sh - d)
        if cut_side == 'west':
            return cx > d
        if cut_side == 'east':
            return cx < (sw - d)
        return False

    _CORRIDOR_TYPES = {"road", "stream", "sam", "drainage", "other"}

    def _corridor_entries(self, project: ShajraProject) -> list[tuple[str, object]]:
        """Return selectable corridors in the same order as the Corridors list.

        Each entry is ``('corridor', CorridorFeature)`` or
        ``('symbol', VillageSymbol)``, matching MainWindow._corridor_entries().
        """
        from shajra.services.corridor_service import corridor_from_symbol
        entries: list[tuple[str, object]] = []
        for c in (getattr(project, 'corridors', []) or []):
            if bool(getattr(c, 'active', True)):
                entries.append(('corridor', c))
        for sym in (getattr(project, 'symbols', []) or []):
            notes = str(getattr(sym, 'notes', '') or '')
            sym_type = str(getattr(sym, 'symbol_type', '') or '').strip().lower()
            if notes.startswith('width=') or sym_type in self._CORRIDOR_TYPES:
                cf = corridor_from_symbol(sym)
                if cf is not None:
                    entries.append(('symbol', cf))
        return entries

    def _hit_test_corridor(self, project: ShajraProject, scene_x: float, scene_y: float) -> int | None:
        """Return the index in _corridor_entries() whose strip/centerline contains the point."""
        from shajra.services.corridor_service import (
            corridor_points_xy,
            corridor_strip_polygons,
        )
        entries = self._corridor_entries(project)
        best_idx: int | None = None
        best_dist = 1e18
        for idx, (_kind, feat) in enumerate(entries):
            if not self._layer_is_visible(project, getattr(feat, 'layer_id', '')):
                continue
            pts = corridor_points_xy(feat)
            if len(pts) < 2:
                continue
            strips = corridor_strip_polygons(feat)
            if any(point_in_polygon((Decimal(str(scene_x)), Decimal(str(scene_y))), strip) for strip in strips):
                return idx
            # Fall back to a small tolerance around the centerline so thin corridors stay clickable.
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                ax, ay, bx, by = float(ax), float(ay), float(bx), float(by)
                vx, vy = bx - ax, by - ay
                denom = vx * vx + vy * vy
                t = 0.0 if denom == 0 else max(0.0, min(1.0, ((scene_x - ax) * vx + (scene_y - ay) * vy) / denom))
                cx, cy = ax + t * vx, ay + t * vy
                d = ((scene_x - cx) ** 2 + (scene_y - cy) ** 2) ** 0.5
                if d < best_dist:
                    best_dist = d
                    best_idx = idx
        return best_idx if best_dist <= 4.0 else None

    def _khewat_killa_lookup(self, project: ShajraProject) -> tuple[dict, dict]:
        """Map (square, killa) and killa-only keys to (cx, cy, outline)."""
        grid = project.grid
        by_key: dict[tuple[str, str], tuple[float, float, list[tuple[float, float]]]] = {}
        by_killa_only: dict[str, list[tuple[float, float, list[tuple[float, float]]]]] = {}
        for square in project.squares:
            sx = float(square.grid_col) * float(grid.square_width_karams)
            sy = float(square.grid_row) * float(grid.square_height_karams)
            for k in square.killas:
                ox, oy = killa_origin_karams(k, grid)
                poly = killa_polygon_points(k, grid)
                if poly and len(poly) >= 3:
                    xs = [float(p[0]) for p in poly]
                    ys = [float(p[1]) for p in poly]
                    cx = sx + (min(xs) + max(xs)) / 2.0
                    cy = sy + (min(ys) + max(ys)) / 2.0
                    outline = [(sx + float(p[0]), sy + float(p[1])) for p in poly]
                else:
                    cx = sx + float(ox) + float(k.width_karams) / 2.0
                    cy = sy + float(oy) + float(k.height_karams) / 2.0
                    x0, y0 = sx + float(ox), sy + float(oy)
                    x1, y1 = x0 + float(k.width_karams), y0 + float(k.height_karams)
                    outline = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
                entry = (cx, cy, outline)
                by_key[(str(square.number), str(k.number))] = entry
                by_killa_only.setdefault(str(k.number), []).append(entry)
        return by_key, by_killa_only

    def _draw_khewat_divisions(self, project: ShajraProject) -> None:
        """Draw before/after division as actual square/killa schematics.

        Also annotates matching killas already present on the base map.
        """
        divisions = [d for d in (getattr(project, 'khewat_divisions', None) or []) if bool(getattr(d, 'visible', True))]
        if not divisions:
            return
        by_key, by_killa_only = self._khewat_killa_lookup(project)

        def locate(square_no: str, killa_no: str):
            key = (str(square_no or ''), str(killa_no or ''))
            if key in by_key:
                return by_key[key]
            candidates = list(by_killa_only.get(str(killa_no or ''), []))
            if key[0] and not candidates and '/' in key[1]:
                candidates = list(by_killa_only.get(key[1].split('/')[0], []))
            return candidates[0] if len(candidates) == 1 else None

        def add_outline(outline, color: QColor, dashed: bool, width: float, alpha: int = 28):
            pen = QPen(color, width)
            pen.setCosmetic(True)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            fill = QBrush(QColor(color.red(), color.green(), color.blue(), alpha))
            item = QGraphicsPolygonItem(QPolygonF([QPointF(x, y) for x, y in outline]))
            item.setPen(pen)
            item.setBrush(fill)
            self._scene.addItem(item)

        def add_text(x: float, y: float, text: str, color: QColor, size: float = 6.0, bold: bool = True, cosmetic: bool = True):
            t = QGraphicsSimpleTextItem(text)
            t.setBrush(color)
            f = QFont()
            f.setPointSizeF(size)
            f.setBold(bold)
            t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, cosmetic)
            t.setPos(x, y)
            self._scene.addItem(t)

        # Annotate existing base-map killas when they are present.
        for div in divisions:
            color_before = QColor(getattr(div, 'color_before', '#2563EB') or '#2563EB')
            color_after = QColor(getattr(div, 'color_after', '#059669') or '#059669')
            if not color_before.isValid():
                color_before = QColor('#2563EB')
            if not color_after.isValid():
                color_after = QColor('#059669')
            if bool(getattr(div, 'show_before', True)):
                for row in getattr(div, 'before_land', []) or []:
                    sq = str(getattr(row, 'square_no', '') or '')
                    kn = str(getattr(row, 'killa_no', '') or '')
                    hit = locate(sq, kn)
                    if hit is None:
                        continue
                    cx, cy, outline = hit
                    add_outline(outline, color_before, True, 1.2, 18)
                    add_text(cx - 8, cy - 5, f"B:{kn}", color_before)
            if bool(getattr(div, 'show_after', True)):
                offsets: dict[tuple[float, float], int] = {}
                for part in getattr(div, 'wanda_parts', []) or []:
                    sq = str(getattr(part, 'square_no', '') or '')
                    base_kn = str(getattr(part, 'before_killa_no', '') or '')
                    new_kn = str(getattr(part, 'killa_no', '') or '')
                    hit = locate(sq, base_kn) if base_kn else locate(sq, new_kn)
                    if hit is None and '/' in new_kn:
                        hit = locate(sq, new_kn.split('/')[0])
                    if hit is None:
                        continue
                    cx, cy, outline = hit
                    add_outline(outline, color_after, False, 1.4, 18)
                    n = offsets.get((cx, cy), 0)
                    offsets[(cx, cy)] = n + 1
                    wanda_no = str(getattr(part, 'wanda_no', '') or '')
                    add_text(cx - 12, cy + 2 + n * 8, f"W{wanda_no}:{new_kn}", color_after)

        self._draw_khewat_division_schematics(project, divisions)

    def _draw_khewat_division_schematics(self, project: ShajraProject, divisions: list) -> None:
        """Draw before/after schematic squares for division-specific killas."""
        from shajra.services.geometry_service import generate_killas_for_square
        self._schematic_blocks = []

        grid = project.grid
        template = generate_killas_for_square(0, grid)
        pos_by_number: dict[str, tuple[int, int, Decimal, Decimal]] = {}
        for k in template:
            pos_by_number[str(k.number)] = (int(k.row), int(k.col), Decimal(str(k.width_karams)), Decimal(str(k.height_karams)))
        cell_w = float(grid.killa_size_karams)
        cell_h = float(grid.killa_size_karams)
        sq_w = float(grid.square_width_karams)
        sq_h = float(grid.square_height_karams)

        # Anchor schematics below the actual map (stable across re-renders/clicks).
        map_bottom = 0.0
        map_left = 0.0
        if project.squares:
            for sq in project.squares:
                x0 = float(sq.grid_col) * float(grid.square_width_karams)
                y0 = float(sq.grid_row) * float(grid.square_height_karams)
                map_left = min(map_left, x0)
                map_bottom = max(map_bottom, y0 + float(grid.square_height_karams))
        else:
            map_bottom = float(grid.square_height_karams)
        start_x = map_left
        # Leave room for footer/totals drawn by meta overlay.
        start_y = map_bottom + 36.0
        margin = 10.0
        block_gap = 14.0
        x = start_x

        def add_text(xv: float, yv: float, text: str, color: QColor, size: float = 6.0, bold: bool = True, cosmetic: bool = True):
            t = QGraphicsSimpleTextItem(text)
            t.setBrush(color)
            f = QFont(); f.setPointSizeF(size); f.setBold(bold); t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, cosmetic)
            t.setPos(xv, yv)
            self._scene.addItem(t)

        def add_outline(outline, color: QColor, dashed: bool, width: float, alpha: int = 28):
            pen = QPen(color, width)
            pen.setCosmetic(True)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            fill = QBrush(QColor(color.red(), color.green(), color.blue(), alpha))
            item = QGraphicsPolygonItem(QPolygonF([QPointF(xv, yv) for xv, yv in outline]))
            item.setPen(pen)
            item.setBrush(fill)
            self._scene.addItem(item)

        def cell_rect(killa_no: str, fallback_index: int):
            base = str(killa_no or '').split('/')[0].strip()
            if base in pos_by_number:
                row, col, w, h = pos_by_number[base]
                return float(col) * cell_w, float(row) * cell_h, float(w), float(h), row, col
            # Non-standard number: place in reading order after known cells.
            cols = max(1, int(grid.square_cols))
            row = fallback_index // cols
            col = fallback_index % cols
            return float(col) * cell_w, float(row) * cell_h, cell_w, cell_h, row, col

        def draw_square_frame(ox: float, oy: float, sq_no: str, title: str, color: QColor):
            pen = QPen(color, 1.2); pen.setCosmetic(True)
            self._scene.addRect(ox, oy, sq_w, sq_h, pen, QBrush(Qt.BrushStyle.NoBrush))
            add_text(ox, oy - 9.0, f"Square {sq_no} - {title}", color, 6.5, True)
            # light grid
            light = QPen(QColor('#CBD5E1'), 0.6); light.setCosmetic(True)
            for r in range(int(grid.square_rows) + 1):
                yy = oy + r * cell_h
                self._scene.addLine(ox, yy, ox + sq_w, yy, light)
            for c in range(int(grid.square_cols) + 1):
                xx = ox + c * cell_w
                self._scene.addLine(xx, oy, xx, oy + sq_h, light)

        for div in divisions:
            color_before = QColor(getattr(div, 'color_before', '#2563EB') or '#2563EB')
            color_after = QColor(getattr(div, 'color_after', '#059669') or '#059669')
            if not color_before.isValid():
                color_before = QColor('#2563EB')
            if not color_after.isValid():
                color_after = QColor('#059669')

            before_by_sq: dict[str, list] = {}
            for row in getattr(div, 'before_land', []) or []:
                sq = str(getattr(row, 'square_no', '') or '?')
                before_by_sq.setdefault(sq, []).append(row)
            after_by_sq: dict[str, list] = {}
            for part in getattr(div, 'wanda_parts', []) or []:
                sq = str(getattr(part, 'square_no', '') or '?')
                after_by_sq.setdefault(sq, []).append(part)
            square_nos = list(dict.fromkeys([*before_by_sq.keys(), *after_by_sq.keys()]))
            if not square_nos:
                continue

            off_x = float(getattr(div, 'schematic_offset_x_karam', 0) or 0)
            off_y = float(getattr(div, 'schematic_offset_y_karam', 0) or 0)
            origin_x = x + off_x
            origin_y = start_y + off_y
            title = f"{getattr(div, 'name', 'Division')} ({getattr(div, 'source_label', '')})  [drag to move]"
            add_text(origin_x, origin_y - 12.0, title, QColor('#111827'), 7.0, True)
            # Drag handle area (title + schematic block) for direct repositioning.
            block_w = max(float(sq_w) * (2 if bool(getattr(div, 'show_before', True)) and bool(getattr(div, 'show_after', True)) else 1), 120.0)
            block_h = float(sq_h) + 22.0
            self._schematic_blocks.append({
                'division_id': str(getattr(div, 'division_id', '') or ''),
                'x': float(origin_x),
                'y': float(origin_y - 14.0),
                'w': float(block_w),
                'h': float(block_h),
            })
            block_y = origin_y
            max_block_h = sq_h + 18.0
            for sq_no in square_nos:
                show_before = bool(getattr(div, 'show_before', True))
                show_after = bool(getattr(div, 'show_after', True))
                cur_x = origin_x
                if show_before:
                    ox = cur_x
                    draw_square_frame(ox, block_y, sq_no, 'Before', color_before)
                    for idx, row in enumerate(before_by_sq.get(sq_no, [])):
                        kn = str(getattr(row, 'killa_no', '') or '')
                        rx, ry, rw, rh, _r, _c = cell_rect(kn, idx)
                        outline = [(ox + rx, block_y + ry), (ox + rx + rw, block_y + ry), (ox + rx + rw, block_y + ry + rh), (ox + rx, block_y + ry + rh)]
                        add_outline(outline, color_before, False, 1.1, 35)
                        area = str(getattr(row, 'area_text', '') or '')
                        add_text(ox + rx + 1.0, block_y + ry + 1.0, str(kn), color_before, 5.8, True)
                        if area:
                            add_text(ox + rx + 1.0, block_y + ry + 8.0, area, QColor('#374151'), 4.4, False)
                    cur_x += sq_w + margin

                if show_after:
                    ox = cur_x
                    draw_square_frame(ox, block_y, sq_no, 'After (Wanda)', color_after)
                    groups: dict[str, list] = {}
                    order: list[str] = []
                    for idx, part in enumerate(after_by_sq.get(sq_no, [])):
                        base = str(getattr(part, 'before_killa_no', '') or '').strip()
                        new_kn = str(getattr(part, 'killa_no', '') or '').strip()
                        key = base or (new_kn.split('/')[0] if '/' in new_kn else new_kn) or f"__{idx}"
                        if key not in groups:
                            groups[key] = []
                            order.append(key)
                        groups[key].append(part)
                    for gidx, key in enumerate(order):
                        parts = groups[key]
                        ref_kn = key if key and not key.startswith('__') else str(getattr(parts[0], 'killa_no', '') or '')
                        rx, ry, rw, rh, _r, _c = cell_rect(ref_kn, gidx)
                        n = max(1, len(parts))
                        for i, part in enumerate(parts):
                            sub_h = rh / n
                            sy0 = block_y + ry + i * sub_h
                            outline = [(ox + rx, sy0), (ox + rx + rw, sy0), (ox + rx + rw, sy0 + sub_h), (ox + rx, sy0 + sub_h)]
                            add_outline(outline, color_after, False, 1.0, 30)
                            wanda_no = str(getattr(part, 'wanda_no', '') or '')
                            new_kn = str(getattr(part, 'killa_no', '') or '')
                            label = f"W{wanda_no}:{new_kn}" if wanda_no else new_kn
                            add_text(ox + rx + 1.0, sy0 + 0.8, label, color_after, 5.0, True)
                            area = str(getattr(part, 'area_text', '') or '')
                            if area and sub_h > 6:
                                add_text(ox + rx + 1.0, sy0 + 7.0, area, QColor('#374151'), 4.0, False)
                    cur_x += sq_w + margin

                x = cur_x + block_gap
                if x > start_x + (sq_w * 4 + margin * 6):
                    x = start_x
                    block_y += max_block_h + block_gap
            start_y = block_y + max_block_h + block_gap
            x = start_x


    def _draw_selected_corridor_highlight(self, project: ShajraProject) -> None:
        """Highlight the currently selected corridor on the canvas."""
        from shajra.services.corridor_service import (
            corridor_points_xy,
            corridor_strip_polygons,
        )
        idx = getattr(self, 'selected_corridor_index', None)
        entries = self._corridor_entries(project)
        if idx is None or not (0 <= int(idx) < len(entries)):
            return
        _kind, feat = entries[int(idx)]
        if not self._layer_is_visible(project, getattr(feat, 'layer_id', '')):
            return
        pts = corridor_points_xy(feat)
        if len(pts) < 2:
            return
        highlight = QColor('#0EA5E9')
        pen = QPen(highlight, 3.0)
        pen.setCosmetic(True)
        pen.setStyle(Qt.PenStyle.SolidLine)
        fill = QBrush(QColor(14, 165, 233, 45))
        for strip in corridor_strip_polygons(feat):
            poly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in strip])
            item = QGraphicsPolygonItem(poly)
            item.setPen(pen)
            item.setBrush(fill)
            self._scene.addItem(item)
        center_pen = QPen(QColor('#0369A1'), 2.0)
        center_pen.setCosmetic(True)
        center_pen.setStyle(Qt.PenStyle.DashLine)
        for (a, b) in zip(pts, pts[1:]):
            line = QGraphicsLineItem(float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            line.setPen(center_pen)
            self._scene.addItem(line)
        for (x, y) in pts:
            dot = QGraphicsEllipseItem(float(x) - 1.6, float(y) - 1.6, 3.2, 3.2)
            dot.setPen(QPen(QColor('#0369A1')))
            dot.setBrush(QBrush(highlight))
            self._scene.addItem(dot)

    def _corridor_style(self, corridor) -> dict:
        kind = str(getattr(corridor, 'corridor_type', 'Other') or 'Other').strip().lower()
        # Distinct visual language per corridor kind (additive, no data loss).
        if kind == 'road':
            return {'center': Qt.PenStyle.DashLine, 'edge': Qt.PenStyle.SolidLine, 'fill_alpha': 45,
                    'edge_w': 1.6, 'center_w': 0.9, 'label': 'Road'}
        if kind == 'stream':
            return {'center': Qt.PenStyle.DashDotLine, 'edge': Qt.PenStyle.DashLine, 'fill_alpha': 35,
                    'edge_w': 1.4, 'center_w': 0.9, 'label': 'Stream'}
        if kind == 'sam':
            return {'center': Qt.PenStyle.DotLine, 'edge': Qt.PenStyle.SolidLine, 'fill_alpha': 30,
                    'edge_w': 1.5, 'center_w': 0.8, 'label': 'Sam'}
        if kind == 'drainage':
            return {'center': Qt.PenStyle.DashDotDotLine, 'edge': Qt.PenStyle.DashLine, 'fill_alpha': 30,
                    'edge_w': 1.3, 'center_w': 0.8, 'label': 'Drainage'}
        return {'center': Qt.PenStyle.DashLine, 'edge': Qt.PenStyle.SolidLine, 'fill_alpha': 35,
                'edge_w': 1.4, 'center_w': 0.8, 'label': (getattr(corridor, 'corridor_type', 'Other') or 'Other')}

    def _draw_corridors(self, project: ShajraProject) -> None:
        from shajra.services.corridor_service import (
            corridor_area_sq_karams,
            corridor_edge_polylines,
            corridor_points_xy,
            corridor_strip_polygons,
        )
        from core.area_engine import AreaSettings, LandArea
        corridors = [feat for _kind, feat in self._corridor_entries(project)]
        for c in corridors:
            if not self._layer_is_visible(project, getattr(c, 'layer_id', '')):
                continue
            pts = corridor_points_xy(c)
            if len(pts) < 2:
                continue
            color = QColor(getattr(c, 'color', '#7C5A2B') or '#7C5A2B')
            if not color.isValid():
                color = QColor('#7C5A2B')
            style = self._corridor_style(c)
            fill_enabled = bool(getattr(c, 'fill_enabled', True))
            if fill_enabled:
                fill = QColor(color)
                fill.setAlpha(int(style['fill_alpha']))
                for strip in corridor_strip_polygons(c):
                    poly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in strip])
                    item = QGraphicsPolygonItem(poly)
                    item.setBrush(QBrush(fill))
                    item.setPen(Qt.PenStyle.NoPen)
                    self._scene.addItem(item)
            left, right = corridor_edge_polylines(c)
            # edges / centerline with kind-specific styles
            for line_pts, is_center in ((left, False), (right, False), (pts, True)):
                for (a, b) in zip(line_pts, line_pts[1:]):
                    item = QGraphicsLineItem(float(a[0]), float(a[1]), float(b[0]), float(b[1]))
                    p = QPen(color)
                    p.setCosmetic(True)
                    if is_center:
                        p.setWidthF(float(style['center_w']))
                        p.setStyle(style['center'])
                    else:
                        p.setWidthF(float(style['edge_w']))
                        p.setStyle(style['edge'])
                    item.setPen(p)
                    self._scene.addItem(item)
            # labels along centerline (name/number + width + total area)
            base_name = f"{getattr(c, 'name', '') or getattr(c, 'corridor_type', 'Corridor')} {getattr(c, 'number', '')}".strip()
            if base_name:
                unit = getattr(self, 'corridor_area_unit', 'K-M-F')
                area_sqk = corridor_area_sq_karams(c)
                settings = AreaSettings()
                try:
                    area_obj = LandArea(Decimal(str(area_sqk)) * (settings.feet_per_karam * settings.feet_per_karam))
                except Exception:
                    area_obj = None
                if area_obj is None:
                    area_text = f"{area_sqk:.2f} sq.karams"
                elif unit == 'Square Karams':
                    area_text = f"{area_sqk:.2f} sq.karams"
                elif unit == 'Kanal-Marla-Sarsai':
                    area_text = area_obj.format_sarsahi(settings)
                elif unit == 'Acres':
                    acres = area_obj.square_feet / Decimal('43560')
                    area_text = f"{acres:.3f} acres"
                else:  # K-M-F
                    area_text = area_obj.format(settings)
                width_txt = str(getattr(c, 'width_karam', ''))
                label = f"{base_name}  W:{width_txt}k  A:{area_text}"
                interval = float(getattr(c, 'label_interval_karams', 100) or 100)
                acc = 0.0
                next_mark = 0.0
                for (a, b) in zip(pts, pts[1:]):
                    ax, ay, bx, by = float(a[0]), float(a[1]), float(b[0]), float(b[1])
                    seg = ((bx-ax)**2 + (by-ay)**2) ** 0.5
                    if seg <= 0:
                        continue
                    while next_mark <= acc + seg:
                        tmark = (next_mark - acc) / seg
                        x = ax + (bx-ax) * tmark
                        y = ay + (by-ay) * tmark
                        titem = QGraphicsSimpleTextItem(label)
                        titem.setBrush(color)
                        f = QFont(); f.setPointSizeF(6); f.setBold(True); titem.setFont(f)
                        titem.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
                        titem.setPos(x + 1.0, y - 1.0)
                        self._scene.addItem(titem)
                        next_mark += max(interval, 1.0)
                    acc += seg
        for x, y, text in (getattr(self, 'corridor_impact_overlays', None) or []):
            titem = QGraphicsSimpleTextItem(text)
            titem.setBrush(QColor('#0F766E'))
            f = QFont(); f.setPointSizeF(5); titem.setFont(f)
            titem.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            titem.setPos(float(x) - 5, float(y) + 2)
            self._scene.addItem(titem)

    def _draw_symbol_legend(self, project: ShajraProject, anchor_x: float, anchor_y: float) -> None:
        """Draw a small legend for corridor kinds and visible symbol types used on the map."""
        if not bool(getattr(self, 'show_symbol_legend', True)):
            return
        entries: list[tuple[str, QColor, str]] = []  # (label, color, kind)
        seen: set[str] = set()
        # Corridors present on map
        for _kind, feat in self._corridor_entries(project):
            ctype = str(getattr(feat, 'corridor_type', 'Corridor') or 'Corridor').strip() or 'Corridor'
            key = f"corridor:{ctype.lower()}"
            if key in seen:
                continue
            seen.add(key)
            color = QColor(getattr(feat, 'color', '#7C5A2B') or '#7C5A2B')
            if not color.isValid():
                color = QColor('#7C5A2B')
            entries.append((ctype, color, 'corridor'))
        # Non-corridor symbols used
        from shajra.services.corridor_service import corridor_from_symbol
        for sym in (getattr(project, 'symbols', []) or []):
            if (getattr(sym, 'shape', '') or '').lower() == 'polyline' and corridor_from_symbol(sym) is not None:
                continue
            stype = str(getattr(sym, 'symbol_type', '') or '').strip() or 'Symbol'
            key = f"symbol:{stype.lower()}"
            if key in seen:
                continue
            seen.add(key)
            color = QColor(getattr(sym, 'color', '#333333') or '#333333')
            if not color.isValid():
                color = QColor('#333333')
            entries.append((stype, color, 'symbol'))
        if not entries:
            return
        # Panel
        pad = 3.0
        row_h = 8.0
        w = 72.0
        h = pad * 2 + 10.0 + row_h * len(entries)
        panel = QGraphicsRectItem(anchor_x, anchor_y, w, h)
        panel.setPen(QPen(QColor('#9CA3AF')))
        panel.setBrush(QBrush(QColor(255, 255, 255, 235)))
        panel.setZValue(50)
        self._scene.addItem(panel)
        title = QGraphicsSimpleTextItem('Symbols / Corridors')
        tf = QFont(); tf.setPointSizeF(5.5); tf.setBold(True); title.setFont(tf)
        title.setBrush(QColor('#111827'))
        title.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        title.setPos(anchor_x + pad, anchor_y + pad)
        title.setZValue(51)
        self._scene.addItem(title)
        y = anchor_y + pad + 10.0
        for label, color, kind in entries:
            if kind == 'corridor':
                line = QGraphicsLineItem(anchor_x + pad, y + 2.5, anchor_x + pad + 12.0, y + 2.5)
                lp = QPen(color); lp.setWidthF(1.6); lp.setCosmetic(True); line.setPen(lp); line.setZValue(51)
                self._scene.addItem(line)
            else:
                dot = QGraphicsRectItem(anchor_x + pad, y, 4.0, 4.0)
                dot.setPen(QPen(color)); dot.setBrush(QBrush(color)); dot.setZValue(51)
                self._scene.addItem(dot)
            t = QGraphicsSimpleTextItem(label)
            f = QFont(); f.setPointSizeF(5.0); t.setFont(f)
            t.setBrush(QColor('#1F2937'))
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            t.setPos(anchor_x + pad + 15.0, y - 1.0)
            t.setZValue(51)
            self._scene.addItem(t)
            y += row_h

    def _draw_draft_corridor(self) -> None:
        pts = getattr(self, 'draft_corridor_points', []) or []
        if len(pts) < 1:
            return
        color = QColor('#7C5A2B')
        pen = QPen(color); pen.setWidthF(1.6); pen.setCosmetic(True); pen.setStyle(Qt.PenStyle.DashLine)
        xy = []
        for p in pts:
            try:
                xy.append((float(Decimal(str(p.get('x_karam', 0)))), float(Decimal(str(p.get('y_karam', 0))))))
            except Exception:
                continue
        # Draw segments between placed points.
        for (a, b) in zip(xy, xy[1:]):
            line = QGraphicsLineItem(a[0], a[1], b[0], b[1]); line.setPen(pen); self._scene.addItem(line)
        # Rubber-band line to mouse cursor while drawing.
        mouse = getattr(self, '_draft_corridor_mouse', None)
        if self.corridor_drawing_enabled and mouse is not None and xy:
            rb = QPen(QColor('#B45309')); rb.setWidthF(1.2); rb.setCosmetic(True); rb.setStyle(Qt.PenStyle.DotLine)
            rline = QGraphicsLineItem(xy[-1][0], xy[-1][1], float(mouse[0]), float(mouse[1]))
            rline.setPen(rb); self._scene.addItem(rline)
        # Draw visible dots and point numbers.
        for i, (x, y) in enumerate(xy, start=1):
            dot = QGraphicsEllipseItem(x-1.2, y-1.2, 2.4, 2.4)
            dot.setPen(QPen(QColor('#78350F'))); dot.setBrush(QBrush(color)); self._scene.addItem(dot)
            t = QGraphicsSimpleTextItem(str(i))
            t.setBrush(QColor('#78350F'))
            f = QFont(); f.setPointSizeF(5); f.setBold(True); t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            t.setPos(x + 1.2, y - 1.2)
            self._scene.addItem(t)

    def _draw_polyline_symbol(self, sym) -> None:
        color = QColor(sym.color or "#333333")
        if not color.isValid():
            color = QColor("#333333")
        pen = QPen(color)
        pen.setWidthF(1.6)
        pen.setCosmetic(True)
        pts = []
        for point in sym.points:
            if not isinstance(point, dict):
                continue
            try:
                pts.append((float(Decimal(str(point.get("x_karam", 0)))), float(Decimal(str(point.get("y_karam", 0))))))
            except Exception:
                continue
        if len(pts) < 2:
            return
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            line = QGraphicsLineItem(x1, y1, x2, y2)
            line.setPen(pen)
            self._scene.addItem(line)
        # vertex markers
        vpen = QPen(color); vpen.setCosmetic(True)
        for x, y in pts:
            dot = QGraphicsEllipseItem(x - 0.8, y - 0.8, 1.6, 1.6)
            dot.setPen(vpen)
            dot.setBrush(QBrush(color))
            self._scene.addItem(dot)
        label = (sym.label or sym.khasra_no or sym.symbol_type or "").strip()
        if label:
            t = QGraphicsSimpleTextItem(label)
            t.setBrush(color)
            f = QFont(); f.setPointSizeF(6); f.setBold(True); t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            t.setPos(pts[0][0] + 1.5, pts[0][1] - 1.5)
            self._scene.addItem(t)

    def _hit_test_symbol(self, project: ShajraProject, scene_x: float, scene_y: float) -> int | None:
        tol = 8.0
        best = None
        best_d = tol
        for idx, sym in enumerate(project.symbols):
            pts = getattr(sym, 'points', None) or []
            if (sym.shape or '').lower() == 'polyline' and len(pts) >= 2:
                xy = []
                for p in pts:
                    try:
                        xy.append((float(Decimal(str(p.get('x_karam',0)))), float(Decimal(str(p.get('y_karam',0))))))
                    except Exception:
                        continue
                for (x1,y1),(x2,y2) in zip(xy, xy[1:]):
                    # distance point to segment
                    px,py = scene_x-x1, scene_y-y1
                    vx,vy = x2-x1, y2-y1
                    denom = vx*vx+vy*vy
                    t = 0.0 if denom == 0 else max(0.0, min(1.0, (px*vx+py*vy)/denom))
                    cx,cy = x1+t*vx, y1+t*vy
                    d = ((scene_x-cx)**2 + (scene_y-cy)**2) ** 0.5
                    if d <= best_d:
                        best_d = d; best = idx
                continue
            # point symbols
            if pts:
                for p in pts:
                    try:
                        x = float(Decimal(str(p.get('x_karam',0))))
                        y = float(Decimal(str(p.get('y_karam',0))))
                        size = float(Decimal(str(p.get('size_karams', project.grid.killa_size_karams/2))))
                    except Exception:
                        continue
                    d = ((scene_x-x)**2 + (scene_y-y)**2) ** 0.5
                    if d <= max(best_d, size/2):
                        best_d = d; best = idx
            else:
                # killa-placed symbol: approximate by killa center
                if sym.square_number is None or sym.killa_number is None:
                    continue
                sq = next((s for s in project.squares if int(s.number) == int(sym.square_number)), None)
                if sq is None:
                    continue
                k = next((kk for kk in sq.killas if str(kk.number) == str(sym.killa_number)), None)
                if k is None:
                    continue
                x0 = float(Decimal(sq.grid_col) * project.grid.square_width_karams)
                y0 = float(Decimal(sq.grid_row) * project.grid.square_height_karams)
                ox, oy = killa_origin_karams(k, project.grid)
                cx = x0 + float(ox) + float(k.width_karams)/2
                cy = y0 + float(oy) + float(k.height_karams)/2
                d = ((scene_x-cx)**2 + (scene_y-cy)**2) ** 0.5
                if d <= max(best_d, float(project.grid.killa_size_karams)/2):
                    best_d = d; best = idx
        return best

    def _draw_symbol_selection(self, project: ShajraProject) -> None:
        idx = self.selected_symbol_index
        if idx is None or idx < 0 or idx >= len(project.symbols):
            return
        sym = project.symbols[idx]
        pen = QPen(QColor('#2563EB'))
        pen.setWidthF(2.0)
        pen.setCosmetic(True)
        pts = getattr(sym, 'points', None) or []
        if (sym.shape or '').lower() == 'polyline' and len(pts) >= 2:
            xy = []
            for p in pts:
                try:
                    xy.append((float(Decimal(str(p.get('x_karam',0)))), float(Decimal(str(p.get('y_karam',0))))))
                except Exception:
                    continue
            for (x1,y1),(x2,y2) in zip(xy, xy[1:]):
                line = QGraphicsLineItem(x1,y1,x2,y2)
                line.setPen(pen)
                self._scene.addItem(line)
            for vi,(x,y) in enumerate(xy):
                is_sel = (self.selected_vertex_index == vi)
                size = 3.5 if is_sel else 2.5
                color = QColor('#F59E0B') if is_sel else QColor('#2563EB')
                d = QGraphicsEllipseItem(x-size/2, y-size/2, size, size)
                d.setPen(QPen(color)); d.setBrush(QBrush(color))
                self._scene.addItem(d)
            return
        if pts:
            for p in pts:
                try:
                    x=float(Decimal(str(p.get('x_karam',0)))); y=float(Decimal(str(p.get('y_karam',0))))
                    size=float(Decimal(str(p.get('size_karams', project.grid.killa_size_karams/2))))
                except Exception:
                    continue
                r = QGraphicsRectItem(x-size/2-1, y-size/2-1, size+2, size+2)
                r.setPen(pen); r.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                self._scene.addItem(r)
            return
        # killa-placed symbol
        if sym.square_number is not None and sym.killa_number is not None:
            sq = next((s for s in project.squares if int(s.number) == int(sym.square_number)), None)
            if sq is None:
                return
            k = next((kk for kk in sq.killas if str(kk.number) == str(sym.killa_number)), None)
            if k is None:
                return
            x0 = float(Decimal(sq.grid_col) * project.grid.square_width_karams)
            y0 = float(Decimal(sq.grid_row) * project.grid.square_height_karams)
            ox, oy = killa_origin_karams(k, project.grid)
            x = x0 + float(ox); y = y0 + float(oy)
            w = float(k.width_karams); h = float(k.height_karams)
            r = QGraphicsRectItem(x-1,y-1,w+2,h+2)
            r.setPen(pen); r.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._scene.addItem(r)

    def _draw_draft_line(self) -> None:
        pts = getattr(self, "draft_line_points", []) or []
        if len(pts) < 1:
            return
        color = QColor("#0EA5E9")
        pen = QPen(color); pen.setWidthF(1.6); pen.setCosmetic(True); pen.setStyle(Qt.PenStyle.DashLine)
        xy = []
        for p in pts:
            try:
                xy.append((float(Decimal(str(p["x_karam"]))), float(Decimal(str(p["y_karam"])))))
            except Exception:
                continue
        for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
            line = QGraphicsLineItem(x1, y1, x2, y2)
            line.setPen(pen)
            self._scene.addItem(line)
        # Rubber-band preview to cursor while drawing.
        mouse = getattr(self, '_draft_line_mouse', None)
        if self.line_drawing_enabled and mouse is not None and xy:
            rb = QPen(QColor('#0284C7')); rb.setWidthF(1.2); rb.setCosmetic(True); rb.setStyle(Qt.PenStyle.DotLine)
            rline = QGraphicsLineItem(xy[-1][0], xy[-1][1], float(mouse[0]), float(mouse[1]))
            rline.setPen(rb); self._scene.addItem(rline)
        for i, (x, y) in enumerate(xy, start=1):
            dot = QGraphicsEllipseItem(x - 1.2, y - 1.2, 2.4, 2.4)
            dot.setPen(QPen(QColor('#0369A1')))
            dot.setBrush(QBrush(color))
            self._scene.addItem(dot)
            t = QGraphicsSimpleTextItem(str(i))
            t.setBrush(QColor('#0369A1'))
            f = QFont(); f.setPointSizeF(5); f.setBold(True); t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            t.setPos(x + 1.2, y - 1.2)
            self._scene.addItem(t)

    def _draw_one_symbol(self, sym, x: float, y: float, w: float, h: float) -> None:
        color = QColor(sym.color or "#333333")
        if not color.isValid():
            color = QColor("#333333")
        fill = QColor(color)
        fill.setAlpha(60)
        pen = QPen(color)
        pen.setWidthF(1.0)
        pen.setCosmetic(True)
        shape = (sym.shape or "auto").lower()
        stype = (sym.symbol_type or "").lower()
        if shape == "auto":
            # default shapes by type
            if "road" in stype or "rasta" in stype:
                shape = "line"
            elif "river" in stype or "stream" in stype or "nadi" in stype:
                shape = "line"
            elif "grave" in stype:
                shape = "cross"
            elif "residential" in stype or "abadi" in stype:
                shape = "rectangle"
            elif "drain" in stype:
                shape = "line"
            elif "furl" in stype or "path" in stype:
                shape = "line"
            else:
                shape = "diamond"

        cx, cy = x + w / 2, y + h / 2
        size = min(w, h)
        pad = max(2.0, size * 0.12)
        ix, iy, iw, ih = x + pad, y + pad, max(2.0, w - 2 * pad), max(2.0, h - 2 * pad)

        if shape == "rectangle":
            item = QGraphicsRectItem(ix, iy, iw, ih)
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)
        elif shape == "circle":
            item = QGraphicsEllipseItem(ix, iy, iw, ih)
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)
        elif shape == "triangle":
            poly = QPolygonF([QPointF(cx, iy), QPointF(ix + iw, iy + ih), QPointF(ix, iy + ih)])
            item = QGraphicsPolygonItem(poly)
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)
        elif shape == "diamond":
            poly = QPolygonF([QPointF(cx, iy), QPointF(ix + iw, cy), QPointF(cx, iy + ih), QPointF(ix, cy)])
            item = QGraphicsPolygonItem(poly)
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)
        elif shape == "cross":
            # draw two lines
            l1 = QGraphicsLineItem(cx, iy, cx, iy + ih)
            l2 = QGraphicsLineItem(ix, cy, ix + iw, cy)
            for l in (l1, l2):
                l.setPen(QPen(color, 1.2, Qt.PenStyle.SolidLine))
                self._scene.addItem(l)
        elif shape == "line":
            # diagonal/flow line across killa
            l = QGraphicsLineItem(ix, iy + ih, ix + iw, iy)
            lp = QPen(color, 1.4)
            lp.setCosmetic(True)
            l.setPen(lp)
            self._scene.addItem(l)
            # small arrow head
            l2 = QGraphicsLineItem(ix + iw - 4, iy + 2, ix + iw, iy)
            l2.setPen(lp); self._scene.addItem(l2)
        elif shape == "star":
            # simple 4-point star
            r1 = min(iw, ih) / 2
            r2 = r1 * 0.4
            pts = []
            import math
            for i in range(8):
                ang = math.radians(-90 + i * 45)
                r = r1 if i % 2 == 0 else r2
                pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
            item = QGraphicsPolygonItem(QPolygonF(pts))
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)
        else:
            item = QGraphicsRectItem(ix, iy, iw, ih)
            item.setPen(pen); item.setBrush(QBrush(fill))
            self._scene.addItem(item)

        label = (sym.label or sym.khasra_no or sym.symbol_type or "").strip()
        if label:
            t = QGraphicsSimpleTextItem(label)
            t.setBrush(QColor(color))
            f = QFont(); f.setPointSizeF(6); f.setBold(True); t.setFont(f)
            t.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            t.setPos(ix, iy - 2)
            self._scene.addItem(t)

    def _event_viewport_position(self, event) -> QPointF:
        if hasattr(event, "position"):
            return event.position()
        return QPointF(event.pos())

    def _event_scene_position(self, event) -> QPointF:
        # PySide6's mapToScene only accepts integer QPoint; use the viewport
        # transform directly so sub-karam click precision is preserved.
        inverted, ok = self.viewportTransform().inverted()
        if not ok:
            return QPointF(0, 0)
        return inverted.map(self._event_viewport_position(event))

    def mouseMoveEvent(self, event):  # type: ignore[override]
        # Pan (middle-drag anywhere, or Space+left-drag / Hand tool left-drag).
        if getattr(self, '_panning', False) and self._pan_start is not None:
            vp_now = self._event_viewport_position(event).toPoint()
            delta = vp_now - self._pan_start
            self._pan_start = vp_now
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            if getattr(self, 'show_rulers', False):
                self.viewport().update()
            event.accept()
            return
        try:
            pos = self._event_scene_position(event)
            self.cursor_scene_pos = (float(pos.x()), float(pos.y()))
            if getattr(self, 'show_rulers', False):
                self.viewport().update()
            # Rubber-band preview for corridor/line drawing.
            project = getattr(self, '_project', None)
            if project is not None and (
                (self.corridor_drawing_enabled and getattr(self, 'draft_corridor_points', None))
                or (self.line_drawing_enabled and getattr(self, 'draft_line_points', None))
            ):
                if self.corridor_drawing_enabled:
                    self._draft_corridor_mouse = (float(pos.x()), float(pos.y()))
                if self.line_drawing_enabled:
                    self._draft_line_mouse = (float(pos.x()), float(pos.y()))
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            self._update_snap_indicator(pos)
        except Exception:
            pass
        # Drag Khewat/Wanda division schematic by delta in scene karams.
        if self._drag_division_id is not None:
            project = getattr(self, '_project', None)
            if project is not None and self._drag_division_last_scene is not None:
                pos_s = self._event_scene_position(event)
                dx = float(pos_s.x()) - self._drag_division_last_scene[0]
                dy = float(pos_s.y()) - self._drag_division_last_scene[1]
                for div in getattr(project, 'khewat_divisions', []) or []:
                    if str(getattr(div, 'division_id', '')) == self._drag_division_id:
                        div.schematic_offset_x_karam += Decimal(str(dx))
                        div.schematic_offset_y_karam += Decimal(str(dy))
                        break
                self._drag_division_last_scene = (float(pos_s.x()), float(pos_s.y()))
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return

        # Drag persistent guide line
        if self._drag_guide_index is not None:
            project = getattr(self, '_project', None)
            if project is not None and 0 <= self._drag_guide_index < len(getattr(project, 'guides', None) or []):
                guide = project.guides[self._drag_guide_index]
                pos_s = self._event_scene_position(event)
                raw_val = Decimal(str(pos_s.x() if str(getattr(guide, 'orientation', '')).lower() == 'vertical' else pos_s.y()))
                guide.position_karam = snap_karam(raw_val, getattr(self, 'snap_karams', None))
                self.viewport().update()
            return

        # Drag resize/rotate text label handle
        if self.symbol_move_enabled and self._drag_label_handle is not None and self._drag_label_last_scene is not None:
            project = getattr(self, '_project', None)
            kind, idx = self._drag_label_handle
            if project is not None and 0 <= idx < len(getattr(project, 'labels', None) or []):
                lbl = project.labels[idx]
                if not bool(getattr(lbl, 'locked', False)):
                    pos_s = self._event_scene_position(event)
                    if kind == 'rotate':
                        import math
                        cx = float(lbl.x_karam)
                        cy = float(lbl.y_karam)
                        ang = math.degrees(math.atan2(float(pos_s.y()) - cy, float(pos_s.x()) - cx))
                        # handle is above top-center, so add 90 degrees
                        lbl.rotation = round(ang + 90.0, 2)
                    elif kind == 'resize':
                        from PySide6.QtGui import QTransform
                        inv, ok = QTransform().rotate(float(getattr(lbl, 'rotation', 0.0) or 0.0)).inverted()
                        if ok:
                            local = inv.map(QPointF(float(pos_s.x()) - float(lbl.x_karam), float(pos_s.y()) - float(lbl.y_karam)))
                            new_w = max(Decimal('1'), snap_karam(Decimal(str(local.x())), getattr(self, 'snap_karams', None)))
                            new_h = max(Decimal('1'), snap_karam(Decimal(str(local.y())), getattr(self, 'snap_karams', None)))
                            lbl.box_width_karam = new_w
                            lbl.box_height_karam = new_h
                    self._drag_label_last_scene = (float(pos_s.x()), float(pos_s.y()))
                    self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return

        # Drag-move a free text label
        if self.symbol_move_enabled and self._drag_label_index is not None and self._drag_label_last_scene is not None:
            project = getattr(self, '_project', None)
            if project is not None and 0 <= self._drag_label_index < len(getattr(project, 'labels', None) or []):
                lbl = project.labels[self._drag_label_index]
                if bool(getattr(lbl, 'locked', False)):
                    return
                pos_s = self._event_scene_position(event)
                raw_dx = Decimal(str(float(pos_s.x()) - self._drag_label_last_scene[0]))
                raw_dy = Decimal(str(float(pos_s.y()) - self._drag_label_last_scene[1]))
                if abs(raw_dx) > Decimal('0.0001') or abs(raw_dy) > Decimal('0.0001'):
                    new_x = self._snap_axis(Decimal(str(lbl.x_karam)) + raw_dx, 'x')
                    new_y = self._snap_axis(Decimal(str(lbl.y_karam)) + raw_dy, 'y')
                    lbl.x_karam = new_x
                    lbl.y_karam = new_y
                    self._drag_label_last_scene = (float(pos_s.x()), float(pos_s.y()))
                    self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return

        # Drag-move selected symbol/line or a single polyline vertex
        if self.symbol_move_enabled and self._drag_symbol_index is not None and self._drag_last_scene is not None:
            project = getattr(self, "_project", None)
            if project is not None and 0 <= self._drag_symbol_index < len(project.symbols):
                pos = self._event_scene_position(event)
                raw_dx = Decimal(str(float(pos.x()) - self._drag_last_scene[0]))
                raw_dy = Decimal(str(float(pos.y()) - self._drag_last_scene[1]))
                if abs(raw_dx) > Decimal('0.0001') or abs(raw_dy) > Decimal('0.0001'):
                    sym = project.symbols[self._drag_symbol_index]
                    pts = getattr(sym, 'points', None) or []
                    # Determine snapped delta. For vertex drag snap the vertex position; for whole-symbol drag snap the anchor.
                    dx = raw_dx
                    dy = raw_dy
                    if self._drag_vertex_index is not None and 0 <= self._drag_vertex_index < len(pts):
                        p = pts[self._drag_vertex_index]
                        if isinstance(p, dict):
                            try:
                                old_x = Decimal(str(p.get('x_karam', 0)))
                                old_y = Decimal(str(p.get('y_karam', 0)))
                                new_x = self._snap_axis(old_x + raw_dx, 'x')
                                new_y = self._snap_axis(old_y + raw_dy, 'y')
                                dx = new_x - old_x
                                dy = new_y - old_y
                            except Exception:
                                pass
                    else:
                        # whole symbol: snap by anchor (first point) to keep shape stable
                        anchor = next((p for p in pts if isinstance(p, dict)), None)
                        if isinstance(anchor, dict):
                            try:
                                ax = Decimal(str(anchor.get('x_karam', 0)))
                                ay = Decimal(str(anchor.get('y_karam', 0)))
                                nax = self._snap_axis(ax + raw_dx, 'x')
                                nay = self._snap_axis(ay + raw_dy, 'y')
                                dx = nax - ax
                                dy = nay - ay
                            except Exception:
                                pass
                    if abs(dx) > Decimal('0.0000001') or abs(dy) > Decimal('0.0000001'):
                        new_pts = []
                        for pi, p in enumerate(pts):
                            if not isinstance(p, dict):
                                new_pts.append(p); continue
                            np = dict(p)
                            # If dragging one vertex, move only that vertex.
                            if self._drag_vertex_index is not None and pi != self._drag_vertex_index:
                                new_pts.append(np); continue
                            try:
                                np['x_karam'] = str(Decimal(str(p.get('x_karam', 0))) + dx)
                                np['y_karam'] = str(Decimal(str(p.get('y_karam', 0))) + dy)
                            except Exception:
                                pass
                            new_pts.append(np)
                        sym.points = new_pts
                        self._drag_last_scene = (self._drag_last_scene[0] + float(dx), self._drag_last_scene[1] + float(dy))
                        self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                    else:
                        # still advance last scene for raw movement so small moves accumulate
                        self._drag_last_scene = (float(pos.x()), float(pos.y()))
            return
        super().mouseMoveEvent(event)
        project = getattr(self, "_project", None)
        if project is None or self.mouse_move_callback is None:
            return
        pos = self._event_scene_position(event)
        info = {"x_karam": float(pos.x()), "y_karam": float(pos.y()), "square": None, "killa": None}
        for square in project.squares:
            x0 = float(square.grid_col) * float(project.grid.square_width_karams)
            y0 = float(square.grid_row) * float(project.grid.square_height_karams)
            w = float(project.grid.square_width_karams)
            h = float(project.grid.square_height_karams)
            if x0 <= pos.x() <= x0 + w and y0 <= pos.y() <= y0 + h:
                info["square"] = square.number
                # which killa
                for k in square.killas:
                    poly = killa_polygon_points(k, project.grid)
                    local = (Decimal(str(pos.x() - x0)), Decimal(str(pos.y() - y0)))
                    if getattr(k, "polygon_points", None) and len(poly) >= 3:
                        if point_in_polygon(local, poly):
                            info["killa"] = str(k.number)
                            info["killa_x"] = float(local[0] - min(p[0] for p in poly))
                            info["killa_y"] = float(local[1] - min(p[1] for p in poly))
                            break
                        continue
                    ox, oy = killa_origin_karams(k, project.grid)
                    kx = x0 + float(ox)
                    ky = y0 + float(oy)
                    kw = float(k.width_karams)
                    kh = float(k.height_karams)
                    if kx <= pos.x() <= kx + kw and ky <= pos.y() <= ky + kh:
                        info["killa"] = str(k.number)
                        info["killa_x"] = float(pos.x() - kx)
                        info["killa_y"] = float(pos.y() - ky)
                        break
                break
        try:
            self.mouse_move_callback(info)
        except Exception:
            pass

    def pop_last_draft_point(self) -> bool:
        """Undo the last draft point while drawing corridor or polyline (vector-style)."""
        if self.corridor_drawing_enabled and self.draft_corridor_points:
            self.draft_corridor_redo.append(self.draft_corridor_points.pop())
            if self.corridor_callback:
                self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "updated": True})
            return True
        if self.line_drawing_enabled and self.draft_line_points:
            self.draft_line_redo.append(self.draft_line_points.pop())
            if self.line_callback:
                self.line_callback({"points": list(self.draft_line_points), "finish": False, "updated": True})
            return True
        return False

    def redo_draft_point(self) -> bool:
        """Restore the last removed draft point while drawing."""
        if self.corridor_drawing_enabled and self.draft_corridor_redo:
            self.draft_corridor_points.append(self.draft_corridor_redo.pop())
            if self.corridor_callback:
                self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "updated": True})
            return True
        if self.line_drawing_enabled and self.draft_line_redo:
            self.draft_line_points.append(self.draft_line_redo.pop())
            if self.line_callback:
                self.line_callback({"points": list(self.draft_line_points), "finish": False, "updated": True})
            return True
        return False

    def finish_active_draft(self) -> bool:
        """Finish current draft via Enter key (vector-style)."""
        project = getattr(self, '_project', None)
        if project is None:
            return False
        if self.corridor_drawing_enabled and self.corridor_callback:
            if len(self.draft_corridor_points) >= 2:
                self.corridor_callback({"points": list(self.draft_corridor_points), "finish": True})
            else:
                self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "cancelled": True})
            self.draft_corridor_points = []
            self.draft_corridor_redo = []
            self._draft_corridor_mouse = None
            self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return True
        if self.line_drawing_enabled and self.line_callback:
            if len(self.draft_line_points) >= 2:
                self.line_callback({"points": list(self.draft_line_points), "finish": True, "square": None, "killa": None})
            else:
                self.line_callback({"points": list(self.draft_line_points), "finish": False, "cancelled": True})
            self.draft_line_points = []
            self.draft_line_redo = []
            self._draft_line_mouse = None
            self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return True
        return False

    def keyPressEvent(self, event):  # type: ignore[override]
        try:
            key = event.key()
        except Exception:
            key = None
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            # Photoshop-style temporary Hand tool: hold Space + left-drag to pan
            # while Line/Corridor/Point/Text tools stay active and retain draft points.
            self._space_held = True
            self._update_tool_cursor()
            self._clear_snap_indicator()
            event.accept()
            return
        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            project = getattr(self, '_project', None)
            if self.pop_last_draft_point():
                if project is not None:
                    self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                event.accept(); return
        if key == Qt.Key.Key_Return or key == Qt.Key.Key_Enter:
            if self.finish_active_draft():
                event.accept(); return
        if key == Qt.Key.Key_Escape:
            if self.corridor_drawing_enabled:
                if self.corridor_callback:
                    self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "cancelled": True})
                self.draft_corridor_points = []
                self.draft_corridor_redo = []
                self._draft_corridor_mouse = None
                project = getattr(self, '_project', None)
                if project is not None:
                    self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                event.accept(); return
            if self.line_drawing_enabled:
                self.draft_line_points = []
                self.draft_line_redo = []
                self._draft_line_mouse = None
                project = getattr(self, '_project', None)
                if project is not None:
                    self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                event.accept(); return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):  # type: ignore[override]
        if event.key() == Qt.Key.Key_Space:
            if event.isAutoRepeat():
                event.accept()
                return
            self._space_held = False
            if not self._panning:
                self._update_tool_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mouseReleaseEvent(self, event):  # type: ignore[override]
        if self._panning and (
            event.button() == Qt.MouseButton.MiddleButton
            or event.button() == Qt.MouseButton.LeftButton
            or self._pan_button is None
        ):
            self._end_pan()
            event.accept()
            return
        if self._drag_division_id is not None:
            self._drag_division_id = None
            self._drag_division_last_scene = None
            if self.division_drag_callback:
                self.division_drag_callback(None)
            event.accept()
            return
        if self._drag_guide_index is not None:
            idx = self._drag_guide_index
            self._drag_guide_index = None
            if self.guide_drag_end_callback:
                self.guide_drag_end_callback(idx)
            self.viewport().update()
            event.accept()
            return
        if self._drag_label_handle is not None:
            kind, idx = self._drag_label_handle
            self._drag_label_handle = None
            self._drag_label_last_scene = None
            if self.symbol_drag_end_callback:
                self.symbol_drag_end_callback(idx)
            event.accept()
            return
        if self._drag_label_index is not None:
            idx = self._drag_label_index
            self._drag_label_index = None
            self._drag_label_last_scene = None
            if self.symbol_drag_end_callback:
                self.symbol_drag_end_callback(idx)
        if self._drag_symbol_index is not None:
            idx = self._drag_symbol_index
            self._drag_symbol_index = None
            self._drag_last_scene = None
            self._drag_vertex_index = None
            if self.symbol_drag_end_callback:
                self.symbol_drag_end_callback(idx)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):  # type: ignore[override]
        if self._space_held or self.hand_tool_enabled or self._panning:
            return
        super().mouseDoubleClickEvent(event)
        if not self.line_drawing_enabled or not self.line_callback:
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        # Finish draft on double-click (last point already added by press event).
        if len(self.draft_line_points) >= 2:
            project = getattr(self, "_project", None)
            if project is None:
                return
            self.line_callback({"points": list(self.draft_line_points), "finish": True, "square": None, "killa": None})
            self.draft_line_points = []
            self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))

    def contextMenuEvent(self, event):  # type: ignore[override]
        if getattr(self, 'show_rulers', False) and getattr(self, 'show_guides', True):
            vp_pt = self._event_viewport_position(event)
            vx, vy = float(vp_pt.x()), float(vp_pt.y())
            if vx <= 28 or vy <= 28:
                if vy <= 28 and vx > 28:
                    orient = 'vertical'
                    val = self._event_scene_position(event).x()
                elif vx <= 28 and vy > 28:
                    orient = 'horizontal'
                    val = self._event_scene_position(event).y()
                else:
                    orient, val = None, None
                if orient is not None and self.guide_added_callback:
                    guide_val = Decimal(str(val))
                    if getattr(self, 'snap_karams', None) is not None:
                        guide_val = snap_karam(guide_val, self.snap_karams)
                    self.guide_added_callback(orient, guide_val)
                    event.accept()
                    return
        pos = self._event_scene_position(event)
        ctx = {
            'scene_x': float(pos.x()), 'scene_y': float(pos.y()),
            'square': self.selected_square, 'killa': self.selected_killa,
            'tool': (
                'line' if self.line_drawing_enabled else
                'text' if self.text_placement_enabled else
                'point' if self.point_placement_enabled else
                'move' if self.symbol_move_enabled else
                'insert_vertex' if getattr(self, 'vertex_insert_enabled', False) else
                'delete_vertex' if getattr(self, 'vertex_delete_enabled', False) else
                'select'
            ),
            'line_points': list(self.draft_line_points),
        }
        if self.context_menu_callback:
            self.context_menu_callback(event.globalPos(), ctx)
            event.accept()
            return
        # fallback: old line finish behavior
        if self.line_drawing_enabled:
            project = getattr(self, "_project", None)
            if project is not None and self.line_callback and len(self.draft_line_points) >= 2:
                self.line_callback({"points": list(self.draft_line_points), "finish": True, "square": None, "killa": None})
            elif self.line_callback:
                self.line_callback({"points": list(self.draft_line_points), "finish": False, "cancelled": True})
            self.draft_line_points = []
            if getattr(self, '_project', None) is not None:
                self.render_project(self._project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            event.accept()
            return
        super().contextMenuEvent(event)

    def mousePressEvent(self, event):  # type: ignore[override]
        # Photoshop-style pan: middle-drag anywhere, Space+left-drag or Hand tool
        # left-drag while drawing (no draft points are added during a pan).
        if self._begin_pan(event):
            return
        super().mousePressEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        project = getattr(self, "_project", None)
        if project is None:
            return
        pos = self._event_scene_position(event)

        # Drag persistent guide lines (select/move tools only)
        if getattr(self, 'show_guides', True) and not any((
            getattr(self, 'point_placement_enabled', False),
            getattr(self, 'line_drawing_enabled', False),
            getattr(self, 'text_placement_enabled', False),
            getattr(self, 'vertex_insert_enabled', False),
            getattr(self, 'vertex_delete_enabled', False),
        )):
            vp_pt = self._event_viewport_position(event)
            gi = self._hit_test_guide_viewport(float(vp_pt.x()), float(vp_pt.y()))
            if gi is not None:
                self.selected_guide_index = gi
                self._drag_guide_index = gi
                if self.guide_drag_start_callback:
                    self.guide_drag_start_callback(gi)
                self.viewport().update()
                event.accept()
                return

        # Direct drag-to-move for Khewat/Wanda division schematics (select/move tools only).
        if not any((
            getattr(self, 'point_placement_enabled', False),
            getattr(self, 'line_drawing_enabled', False),
            getattr(self, 'text_placement_enabled', False),
            getattr(self, 'corridor_drawing_enabled', False),
            getattr(self, 'vertex_insert_enabled', False),
            getattr(self, 'vertex_delete_enabled', False),
            getattr(self, 'symbol_move_enabled', False),
        )):
            hit_div = None
            for blk in reversed(getattr(self, '_schematic_blocks', []) or []):
                if (blk['x'] <= float(pos.x()) <= blk['x'] + blk['w'] and
                        blk['y'] <= float(pos.y()) <= blk['y'] + blk['h']):
                    hit_div = blk['division_id']
                    break
            if hit_div is not None:
                self._drag_division_id = hit_div
                self._drag_division_last_scene = (float(pos.x()), float(pos.y()))
                if self.division_drag_callback:
                    self.division_drag_callback(hit_div)
                self.viewport().update()
                event.accept()
                return

        if self.text_placement_enabled and self.text_callback:
            x_karam = self._snap_axis(Decimal(str(pos.x())), 'x')
            y_karam = self._snap_axis(Decimal(str(pos.y())), 'y')
            square_number, killa_number = locate_point(project, x_karam, y_karam)
            self.text_callback({
                "x_karam": x_karam, "y_karam": y_karam,
                "square": square_number, "killa": killa_number,
            })
            return

        if self.point_placement_enabled and self.point_callback:
            x_karam = self._snap_axis(Decimal(str(pos.x())), 'x')
            y_karam = self._snap_axis(Decimal(str(pos.y())), 'y')
            square_number, killa_number = locate_point(project, x_karam, y_karam)
            self.point_callback(
                {
                    "x_karam": x_karam,
                    "y_karam": y_karam,
                    "square": square_number,
                    "killa": killa_number,
                }
            )
            return

        if self.line_drawing_enabled:
            x_karam = self._snap_axis(Decimal(str(pos.x())), 'x')
            y_karam = self._snap_axis(Decimal(str(pos.y())), 'y')
            square_number, killa_number = locate_point(project, x_karam, y_karam)
            pt = {
                "x_karam": str(x_karam),
                "y_karam": str(y_karam),
                "snap_karams": "" if self.snap_karams is None else str(self.snap_karams),
            }
            # Right-click finishes line; left-click adds point.
            if event.button() == Qt.MouseButton.RightButton:
                if self.line_callback and len(self.draft_line_points) >= 2:
                    self.line_callback({"points": list(self.draft_line_points), "finish": True, "square": square_number, "killa": killa_number})
                elif self.line_callback:
                    self.line_callback({"points": list(self.draft_line_points), "finish": False, "cancelled": True})
                self.draft_line_points = []
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                return
            if event.button() == Qt.MouseButton.LeftButton:
                self.draft_line_points.append(pt)
                self.draft_line_redo = []
                # Double-click finishes too
                if event.type() == event.Type.MouseButtonDblClick and len(self.draft_line_points) >= 2:
                    if self.line_callback:
                        self.line_callback({"points": list(self.draft_line_points), "finish": True, "square": square_number, "killa": killa_number})
                    self.draft_line_points = []
                    self._draft_line_mouse = None
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return

        if self.corridor_drawing_enabled:
            x_karam = self._snap_axis(Decimal(str(pos.x())), 'x')
            y_karam = self._snap_axis(Decimal(str(pos.y())), 'y')
            square_number, killa_number = locate_point(project, x_karam, y_karam)
            pt = {
                "x_karam": str(x_karam),
                "y_karam": str(y_karam),
                "snap_karams": "" if self.snap_karams is None else str(self.snap_karams),
                "square": square_number,
                "killa": killa_number,
            }
            if event.button() == Qt.MouseButton.RightButton:
                if self.corridor_callback and len(self.draft_corridor_points) >= 2:
                    self.corridor_callback({"points": list(self.draft_corridor_points), "finish": True, "square": square_number, "killa": killa_number})
                elif self.corridor_callback:
                    self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "cancelled": True})
                self.draft_corridor_points = []
                self._draft_corridor_mouse = None
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                return
            if event.button() == Qt.MouseButton.LeftButton:
                self.draft_corridor_points.append(pt)
                self.draft_corridor_redo = []
                if event.type() == event.Type.MouseButtonDblClick and len(self.draft_corridor_points) >= 2:
                    if self.corridor_callback:
                        self.corridor_callback({"points": list(self.draft_corridor_points), "finish": True, "square": square_number, "killa": killa_number})
                    self.draft_corridor_points = []
                    self._draft_corridor_mouse = None
                elif self.corridor_callback:
                    self.corridor_callback({"points": list(self.draft_corridor_points), "finish": False, "added": True, "square": square_number, "killa": killa_number})
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
            return

        found_sq = None
        found_killa = None
        # Symbol/line selection (does not block killa selection)
        if not self.point_placement_enabled and not self.line_drawing_enabled:
            handle = self._hit_test_label_handle(float(pos.x()), float(pos.y()))
            if handle is not None and self.symbol_move_enabled:
                kind, idx = handle
                lbls = getattr(project, 'labels', None) or []
                if 0 <= idx < len(lbls) and not bool(getattr(lbls[idx], 'locked', False)):
                    self.selected_label_index = idx
                    self._drag_label_handle = handle
                    self._drag_label_last_scene = (float(pos.x()), float(pos.y()))
                    if self.symbol_drag_start_callback:
                        self.symbol_drag_start_callback(idx)
                    if self.label_callback:
                        self.label_callback(idx)
                    return
            label_idx = self._hit_test_label(project, float(pos.x()), float(pos.y()))
            if label_idx != self.selected_label_index:
                self.selected_label_index = label_idx
                if self.label_callback:
                    self.label_callback(label_idx)
            if label_idx is not None and self.symbol_move_enabled and not bool(getattr(project.labels[label_idx], 'locked', False)):
                self._drag_label_index = label_idx
                self._drag_label_last_scene = (float(pos.x()), float(pos.y()))
                if self.symbol_drag_start_callback:
                    self.symbol_drag_start_callback(label_idx)
                return
            sym_idx = self._hit_test_symbol(project, float(pos.x()), float(pos.y()))
            if sym_idx != self.selected_symbol_index:
                self.selected_symbol_index = sym_idx
                if self.symbol_callback:
                    self.symbol_callback(sym_idx)
            # Move tool: drag selected vertex or whole symbol (no insert/delete here)
            if self.symbol_move_enabled and event.button() == Qt.MouseButton.LeftButton:
                if self.selected_symbol_index is not None and 0 <= self.selected_symbol_index < len(project.symbols):
                    sym = project.symbols[self.selected_symbol_index]
                    pts = getattr(sym, 'points', None) or []
                    if (sym.shape or '').lower() == 'polyline' and len(pts) >= 2:
                        best_vi = None; best_d = 6.0
                        for vi, p in enumerate(pts):
                            try:
                                vx = float(Decimal(str(p.get('x_karam', 0))))
                                vy = float(Decimal(str(p.get('y_karam', 0))))
                            except Exception:
                                continue
                            d = ((float(pos.x())-vx)**2 + (float(pos.y())-vy)**2) ** 0.5
                            if d <= best_d:
                                best_d = d; best_vi = vi
                        if best_vi is not None:
                            self.selected_vertex_index = best_vi
                            self._drag_symbol_index = self.selected_symbol_index
                            self._drag_vertex_index = best_vi
                            self._drag_last_scene = (float(pos.x()), float(pos.y()))
                            if self.symbol_drag_start_callback:
                                self.symbol_drag_start_callback(self.selected_symbol_index)
                            event.accept()
                            return
                if sym_idx is not None:
                    sym = project.symbols[sym_idx]
                    if getattr(sym, 'points', None):
                        self.selected_vertex_index = None
                        self._drag_vertex_index = None
                        self._drag_symbol_index = sym_idx
                        self._drag_last_scene = (float(pos.x()), float(pos.y()))
                        if self.symbol_drag_start_callback:
                            self.symbol_drag_start_callback(sym_idx)
                        event.accept()
                        return

            # Insert Vertex tool: click near polyline segment to insert.
            if self.vertex_insert_enabled and event.button() == Qt.MouseButton.LeftButton:
                if self.selected_symbol_index is not None and 0 <= self.selected_symbol_index < len(project.symbols):
                    sym = project.symbols[self.selected_symbol_index]
                    pts = getattr(sym, 'points', None) or []
                    if (sym.shape or '').lower() == 'polyline' and len(pts) >= 2:
                        best_seg = None; best_sd = 5.0; best_pt = None
                        xy = []
                        for p in pts:
                            try:
                                xy.append((float(Decimal(str(p.get('x_karam',0)))), float(Decimal(str(p.get('y_karam',0))))))
                            except Exception:
                                xy.append(None)
                        for si in range(len(xy)-1):
                            a = xy[si]; b = xy[si+1]
                            if a is None or b is None: continue
                            x1,y1=a; x2,y2=b
                            vx,vy = x2-x1, y2-y1
                            denom = vx*vx+vy*vy
                            t = 0.0 if denom == 0 else max(0.0, min(1.0, ((float(pos.x())-x1)*vx + (float(pos.y())-y1)*vy)/denom))
                            cx,cy = x1+t*vx, y1+t*vy
                            d = ((float(pos.x())-cx)**2 + (float(pos.y())-cy)**2) ** 0.5
                            if d <= best_sd:
                                best_sd = d; best_seg = si+1; best_pt = (cx,cy)
                        if best_seg is not None and best_pt is not None:
                            nx = self._snap_axis(Decimal(str(best_pt[0])), 'x')
                            ny = self._snap_axis(Decimal(str(best_pt[1])), 'y')
                            new_pt = {"x_karam": str(nx), "y_karam": str(ny), "snap_karams": "" if self.snap_karams is None else str(self.snap_karams)}
                            if self.symbol_drag_start_callback:
                                self.symbol_drag_start_callback(self.selected_symbol_index)
                            sym.points.insert(best_seg, new_pt)
                            self.selected_vertex_index = best_seg
                            if self.symbol_drag_end_callback:
                                self.symbol_drag_end_callback(self.selected_symbol_index)
                            self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                            event.accept()
                            return
                event.accept(); return

            # Delete Vertex tool: click near a vertex to delete it.
            if self.vertex_delete_enabled and event.button() == Qt.MouseButton.LeftButton:
                if self.selected_symbol_index is not None and 0 <= self.selected_symbol_index < len(project.symbols):
                    sym = project.symbols[self.selected_symbol_index]
                    pts = getattr(sym, 'points', None) or []
                    if (sym.shape or '').lower() == 'polyline' and len(pts) >= 3:
                        best_vi = None; best_d = 6.0
                        for vi, p in enumerate(pts):
                            try:
                                vx = float(Decimal(str(p.get('x_karam', 0))))
                                vy = float(Decimal(str(p.get('y_karam', 0))))
                            except Exception:
                                continue
                            d = ((float(pos.x())-vx)**2 + (float(pos.y())-vy)**2) ** 0.5
                            if d <= best_d:
                                best_d = d; best_vi = vi
                        if best_vi is not None:
                            if self.symbol_drag_start_callback:
                                self.symbol_drag_start_callback(self.selected_symbol_index)
                            del sym.points[best_vi]
                            self.selected_vertex_index = None
                            if self.symbol_drag_end_callback:
                                self.symbol_drag_end_callback(self.selected_symbol_index)
                            self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                            event.accept(); return
                event.accept(); return
            ci = self._hit_test_corridor(project, float(pos.x()), float(pos.y()))
            if ci is not None:
                if ci != self.selected_corridor_index:
                    self.selected_corridor_index = ci
                    if self.corridor_selection_callback:
                        self.corridor_selection_callback(ci)
                self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))
                return
        for square in project.squares:
            x0 = float(square.grid_col) * float(project.grid.square_width_karams)
            y0 = float(square.grid_row) * float(project.grid.square_height_karams)
            w = float(project.grid.square_width_karams)
            h = float(project.grid.square_height_karams)
            if x0 <= pos.x() <= x0 + w and y0 <= pos.y() <= y0 + h:
                found_sq = square.number
                for k in square.killas:
                    poly = killa_polygon_points(k, project.grid)
                    local = (Decimal(str(pos.x() - x0)), Decimal(str(pos.y() - y0)))
                    if getattr(k, "polygon_points", None) and len(poly) >= 3:
                        if point_in_polygon(local, poly):
                            found_killa = str(k.number)
                            break
                        continue
                    ox, oy = killa_origin_karams(k, project.grid)
                    kx = x0 + float(ox)
                    ky = y0 + float(oy)
                    kw = float(k.width_karams)
                    kh = float(k.height_karams)
                    if kx <= pos.x() <= kx + kw and ky <= pos.y() <= ky + kh:
                        found_killa = str(k.number)
                        break
                break
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if ctrl and found_sq is not None and found_killa is not None:
            key = (int(found_sq), str(found_killa))
            if key in self.selected_cells:
                self.selected_cells.discard(key)
            else:
                self.selected_cells.add(key)
            self.selected_square = found_sq
            self.selected_killa = found_killa
        else:
            self.selected_square = found_sq
            self.selected_killa = found_killa
            self.selected_cells.clear()
            if found_sq is not None and found_killa is not None:
                self.selected_cells.add((int(found_sq), str(found_killa)))
        if self.selection_callback:
            self.selection_callback(found_sq, found_killa)
        # Refresh so killa/symbol selection highlights update immediately.
        self.render_project(project, getattr(self, '_measurement_unit', 'karams'), getattr(self, '_show_measurements', True))

    def _draw_selection(self, project: ShajraProject) -> None:
        grid = project.grid
        # highlight primary selected square
        if self.selected_square is not None:
            for square in project.squares:
                if square.number != self.selected_square:
                    continue
                x0 = float(square.grid_col) * float(grid.square_width_karams)
                y0 = float(square.grid_row) * float(grid.square_height_karams)
                w = float(grid.square_width_karams)
                h = float(grid.square_height_karams)
                pen = QPen(QColor("#0EA5E9"))
                pen.setWidthF(2.0)
                pen.setCosmetic(True)
                self._scene.addRect(x0 - 1, y0 - 1, w + 2, h + 2, pen)
                break
        # highlight selected killas (multi-select)
        for sq_no, k_no in getattr(self, 'selected_cells', set()):
            for square in project.squares:
                if square.number != sq_no:
                    continue
                x0 = float(square.grid_col) * float(grid.square_width_karams)
                y0 = float(square.grid_row) * float(grid.square_height_karams)
                for k in square.killas:
                    if str(k.number) == str(k_no):
                        poly = killa_polygon_points(k, grid)
                        kpen = QPen(QColor("#F97316"))
                        kpen.setWidthF(2.0)
                        kpen.setCosmetic(True)
                        if getattr(k, "polygon_points", None) and len(poly) >= 3:
                            pts=[QPointF(x0+float(x), y0+float(y)) for x,y in poly]
                            item=QGraphicsPolygonItem(QPolygonF(pts))
                            item.setPen(kpen); item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                            self._scene.addItem(item)
                        else:
                            ox, oy = killa_origin_karams(k, grid)
                            kx = x0 + float(ox)
                            ky = y0 + float(oy)
                            kw = float(k.width_karams)
                            kh = float(k.height_karams)
                            self._scene.addRect(kx, ky, kw, kh, kpen)
                        break
                break

    def fit_project(self) -> None:
        rect = self._scene.itemsBoundingRect()
        if rect.isNull():
            return
        rect = rect.adjusted(-20, -20, 20, 20)
        self.resetTransform()
        self._zoom = 1.0
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def _killa_has_content(self, project: ShajraProject, square: Square, killa: Killa) -> bool:
        sq_no = str(square.number)
        k_no = str(killa.number)
        if str(getattr(killa, "name", "") or "").strip():
            return True
        for sym in getattr(project, "symbols", []) or []:
            if str(getattr(sym, "square_number", "")) == sq_no and str(getattr(sym, "killa_number", "")) == k_no:
                return True
        for lbl in getattr(project, "labels", []) or []:
            if str(getattr(lbl, "square_number", "")) == sq_no and str(getattr(lbl, "killa_number", "")) == k_no:
                return True
        for div in getattr(project, "khewat_divisions", []) or []:
            if not bool(getattr(div, "visible", True)):
                continue
            for row in getattr(div, "before_land", []) or []:
                if str(getattr(row, "square_no", "")) == sq_no and str(getattr(row, "killa_no", "")) == k_no:
                    return True
            for part in getattr(div, "wanda_parts", []) or []:
                if str(getattr(part, "square_no", "")) != sq_no:
                    continue
                for candidate in (getattr(part, "killa_no", ""), getattr(part, "before_killa_no", "")):
                    c = str(candidate or "")
                    if c == k_no or c.split('/')[0] == k_no:
                        return True
        return False

    def _draw_square(self, square: Square, grid: GridSettings, project: ShajraProject, measurement_unit: str, show_measurements: bool) -> None:
        x0 = float(square.grid_col) * float(grid.square_width_karams)
        y0 = float(square.grid_row) * float(grid.square_height_karams)
        w = float(grid.square_width_karams)
        h = float(grid.square_height_karams)

        killa_pen = QPen(QColor(grid.killa_line_color))
        killa_pen.setWidthF(0.6)
        killa_pen.setCosmetic(True)
        square_pen = QPen(QColor(grid.square_line_color))
        square_pen.setWidthF(1.4)
        square_pen.setCosmetic(True)

        hide_empty = bool(getattr(self, 'hide_empty_killas', False))
        visible_killas = []
        # Only hide empty killas when this square has at least one content killa
        # (e.g. division reference/symbol/label/name). Prevents blank normal squares.
        # "Global" option allows hiding even when no content markers exist.
        has_any_content = any(self._killa_has_content(project, square, k) for k in square.killas)
        effective_hide = hide_empty and (has_any_content or bool(getattr(self, 'hide_empty_killas_global', False)))
        # Draw killas (if any). For partial/empty squares, just draw outline.
        for killa in square.killas:
            if self._killa_is_cut(square, killa, grid):
                continue
            if effective_hide and not self._killa_has_content(project, square, killa):
                continue
            visible_killas.append(killa)
            self._draw_killa(square, killa, grid, x0, y0, killa_pen, project, measurement_unit, show_measurements)
        self._visible_killas_for_square = visible_killas
        self._effective_hide_empty_for_square = effective_hide

        # Square outline on top.
        self._scene.addRect(x0, y0, w, h, square_pen)

        # Boundary lines (village boundary) on marked sides.
        bpen = QPen(QColor(grid.boundary_line_color))
        bpen.setWidthF(2.2)
        bpen.setCosmetic(True)
        if getattr(square, "boundary_north", False):
            self._scene.addLine(x0, y0, x0 + w, y0, bpen)
        if getattr(square, "boundary_south", False):
            self._scene.addLine(x0, y0 + h, x0 + w, y0 + h, bpen)
        if getattr(square, "boundary_west", False):
            self._scene.addLine(x0, y0, x0, y0 + h, bpen)
        if getattr(square, "boundary_east", False):
            self._scene.addLine(x0 + w, y0, x0 + w, y0 + h, bpen)

        # Straight boundary cut line (practical cut workflow).
        cut_side = (getattr(square, 'cut_side', '') or '').lower()
        cut_dist = getattr(square, 'cut_distance_karams', None)
        if cut_side and cut_dist is not None:
            try:
                d = float(cut_dist)
            except Exception:
                d = None
            if d is not None and 0 < d < (h if cut_side in ('north','south') else w):
                cpen = QPen(QColor(grid.boundary_line_color))
                cpen.setWidthF(2.4)
                cpen.setCosmetic(True)
                cpen.setStyle(Qt.PenStyle.DashLine)
                if cut_side == 'north':
                    y = y0 + d
                    self._scene.addLine(x0, y, x0 + w, y, cpen)
                elif cut_side == 'south':
                    y = y0 + h - d
                    self._scene.addLine(x0, y, x0 + w, y, cpen)
                elif cut_side == 'west':
                    x = x0 + d
                    self._scene.addLine(x, y0, x, y0 + h, cpen)
                elif cut_side == 'east':
                    x = x0 + w - d
                    self._scene.addLine(x, y0, x, y0 + h, cpen)

        # Square number label: place in killa 13 (center) when present.
        hide_empty = bool(getattr(self, 'hide_empty_killas', False))
        effective_hide = bool(getattr(self, '_effective_hide_empty_for_square', hide_empty))
        show_sq_each = bool(getattr(self, 'square_no_on_each_killa', False))
        visible_killas = list(getattr(self, '_visible_killas_for_square', []) or [])
        candidate_killas = visible_killas if visible_killas else list(square.killas)
        target_killas: list[Killa] = []
        if effective_hide and show_sq_each and visible_killas:
            target_killas = visible_killas
        else:
            preferred = None
            for k in candidate_killas:
                if str(k.number) == "13":
                    preferred = k
                    break
            if preferred is None and candidate_killas:
                mid_row = grid.square_rows // 2
                mid_col = grid.square_cols // 2
                for k in candidate_killas:
                    if k.row == mid_row and k.col == mid_col:
                        preferred = k
                        break
            if preferred is None and candidate_killas:
                preferred = candidate_killas[0]
            if preferred is not None:
                target_killas = [preferred]
        if target_killas:
            for idx, target_killa in enumerate(target_killas):
                ox, oy = killa_origin_karams(target_killa, grid)
                lx = x0 + float(ox) + float(target_killa.width_karams) / 2 - 4
                ly = y0 + float(oy) + float(target_killa.height_karams) / 2 - 10
                if effective_hide and show_sq_each and len(target_killas) > 1:
                    ly = y0 + float(oy) + 2
                label = QGraphicsSimpleTextItem(str(square.number))
                label.setBrush(QColor(grid.square_line_color))
                font = QFont()
                font.setPointSizeF(float(getattr(self, 'square_number_font_size', 9.0)))
                font.setBold(True)
                label.setFont(font)
                label.setPos(lx, ly)
                label.setFlag(
                    QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations,
                    bool(getattr(self, 'numbers_fixed_screen_size', True)),
                )
                self._scene.addItem(label)
        else:
            lx = x0 + (w / 2) - 4
            ly = y0 + (h / 2) - 10
            label = QGraphicsSimpleTextItem(str(square.number))
            label.setBrush(QColor(grid.square_line_color))
            font = QFont()
            font.setPointSizeF(float(getattr(self, 'square_number_font_size', 9.0)))
            font.setBold(True)
            label.setFont(font)
            label.setPos(lx, ly)
            label.setFlag(
                QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations,
                bool(getattr(self, 'numbers_fixed_screen_size', True)),
            )
            self._scene.addItem(label)

    def _draw_killa(
        self,
        square: Square,
        killa: Killa,
        grid: GridSettings,
        square_x0: float,
        square_y0: float,
        pen: QPen,
        project: ShajraProject,
        measurement_unit: str,
        show_measurements: bool,
    ) -> None:
        poly = killa_polygon_points(killa, grid)
        if getattr(killa, "polygon_points", None) and len(poly) >= 3:
            pts = [QPointF(square_x0 + float(x), square_y0 + float(y)) for x, y in poly]
            item = QGraphicsPolygonItem(QPolygonF(pts))
            item.setPen(pen)
            item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._scene.addItem(item)
            # centroid-ish label position
            cx = sum(p[0] for p in poly) / Decimal(len(poly))
            cy = sum(p[1] for p in poly) / Decimal(len(poly))
            lx = square_x0 + float(cx)
            ly = square_y0 + float(cy)
            if show_measurements:
                # edge lengths (supports diagonal/irregular splits)
                for (x1,y1),(x2,y2) in zip(poly, poly[1:]+poly[:1]):
                    dx = float(x2-x1); dy = float(y2-y1)
                    length = Decimal(str((dx*dx+dy*dy) ** 0.5))
                    label = self._format_measurement(length, project, measurement_unit)
                    mx = square_x0 + (float(x1)+float(x2))/2
                    my = square_y0 + (float(y1)+float(y2))/2
                    self._add_measure_label(label, mx - 6, my - 6)
        else:
            ox, oy = killa_origin_karams(killa, grid)
            x = square_x0 + float(ox)
            y = square_y0 + float(oy)
            w = float(killa.width_karams)
            h = float(killa.height_karams)
            self._scene.addRect(x, y, w, h, pen)
            lx = x + (w / 2)
            ly = y + (h / 2)
            if show_measurements:
                width_label = self._format_measurement(killa.width_karams, project, measurement_unit)
                height_label = self._format_measurement(killa.height_karams, project, measurement_unit)
                self._add_measure_label(width_label, x + (w / 2) - 6, y + 2)
                self._add_measure_label(height_label, x + 2, y + (h / 2) - 6)

        label = str(killa.number)
        if getattr(self, 'show_killa_names', False) and getattr(killa, 'name', ''):
            label = f"{killa.number} ({killa.name})"
        text = QGraphicsSimpleTextItem(label)
        text.setBrush(QColor("#333333"))
        font = QFont()
        font.setPointSizeF(float(getattr(self, 'killa_number_font_size', 7.0)))
        text.setFont(font)
        text.setFlag(
            QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations,
            bool(getattr(self, 'numbers_fixed_screen_size', True)),
        )
        text.setPos(lx - 4, ly - 4)
        self._scene.addItem(text)

    def _clear_snap_indicator(self) -> None:
        item = getattr(self, '_snap_indicator', None)
        if item is not None:
            try:
                self._scene.removeItem(item)
            except RuntimeError:
                pass
            self._snap_indicator = None

    def _update_snap_indicator(self, scene_pos: QPointF) -> None:
        """Show a small green cross at the exact snapped point while placing points."""
        from PySide6.QtGui import QPen, QColor
        step = getattr(self, 'snap_karams', None)
        active = any((
            self.point_placement_enabled,
            self.line_drawing_enabled,
            self.corridor_drawing_enabled,
            self.text_placement_enabled,
            self.vertex_insert_enabled,
        )) and not self._panning and not self._space_held and not self.hand_tool_enabled
        if step is None or step <= 0 or not active:
            self._clear_snap_indicator()
            return
        sx = self._snap_axis(Decimal(str(scene_pos.x())), 'x')
        sy = self._snap_axis(Decimal(str(scene_pos.y())), 'y')
        item = getattr(self, '_snap_indicator', None)
        if item is None:
            from PySide6.QtWidgets import QGraphicsPathItem
            from PySide6.QtGui import QPainterPath
            path = QPainterPath()
            path.moveTo(-5, 0); path.lineTo(5, 0)
            path.moveTo(0, -5); path.lineTo(0, 5)
            path.addRect(-2, -2, 4, 4)
            item = QGraphicsPathItem(path)
            pen = QPen(QColor("#059669"))
            pen.setWidthF(1.5)
            item.setPen(pen)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
            item.setZValue(10000)
            self._scene.addItem(item)
            self._snap_indicator = item
        item.setPos(float(sx), float(sy))
        item.setVisible(True)

    def _snap_axis(self, value: Decimal, axis: str) -> Decimal:
        # Snap on X/Y axis, preferring persistent guides when enabled.
        # Snap disabled (None) means completely free placement, including guides.
        step = getattr(self, 'snap_karams', None)
        if step is None or step <= 0:
            return Decimal(value)
        axis = (axis or 'x').lower()
        use_guides = bool(getattr(self, 'show_guides', True) and getattr(self, 'snap_to_guides', True))
        project = getattr(self, '_project', None)
        if use_guides and project is not None:
            tol = getattr(self, 'guide_snap_tolerance_karams', Decimal('1.5'))
            tol = min(Decimal('5'), max(tol, step / 2))
            want_orient = 'vertical' if axis == 'x' else 'horizontal'
            best = None; best_d = tol
            for guide in getattr(project, 'guides', None) or []:
                if not self._layer_is_visible(project, getattr(guide, 'layer_id', '')):
                    continue
                if str(getattr(guide, 'orientation', '')).lower() != want_orient:
                    continue
                try:
                    gp = Decimal(str(guide.position_karam))
                    d = abs(value - gp)
                    if d <= best_d:
                        best_d = d; best = gp
                except Exception:
                    continue
            if best is not None:
                return best
        snapped = snap_karam(value, step)
        if snapped == snapped.to_integral_value():
            return snapped.quantize(Decimal('1'))
        return snapped.normalize()

    def _hit_test_guide_viewport(self, vx: float, vy: float) -> int | None:
        if not getattr(self, 'show_guides', True):
            return None
        project = getattr(self, '_project', None)
        if project is None:
            return None
        from PySide6.QtCore import QPointF
        best = None; best_d = 6.0
        for idx, guide in enumerate(getattr(project, 'guides', None) or []):
            if not self._layer_is_visible(project, getattr(guide, 'layer_id', '')):
                continue
            if self._layer_is_locked(project, getattr(guide, 'layer_id', '')):
                continue
            try:
                pos = float(Decimal(str(guide.position_karam)))
            except Exception:
                continue
            orient = str(getattr(guide, 'orientation', '')).lower()
            if orient == 'vertical':
                px = float(self.mapFromScene(QPointF(pos, 0)).x())
                d = abs(vx - px)
            elif orient == 'horizontal':
                py = float(self.mapFromScene(QPointF(0, pos)).y())
                d = abs(vy - py)
            else:
                continue
            if d <= best_d:
                best_d = d; best = idx
        return best

    def paintEvent(self, event):  # type: ignore[override]
        super().paintEvent(event)
        show_rulers = bool(getattr(self, 'show_rulers', False))
        show_guides = bool(getattr(self, 'show_guides', True))
        project = getattr(self, '_project', None)
        guides = (getattr(project, 'guides', None) or []) if project is not None else []
        if not show_rulers and not (show_guides and guides):
            return
        from PySide6.QtGui import QPainter, QPen, QColor, QFont
        from PySide6.QtCore import QPointF, QRectF, Qt
        vp = self.viewport()
        painter = QPainter(vp)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        margin = 28
        w = vp.width(); h = vp.height()
        if show_rulers:
            # ruler backgrounds
            painter.fillRect(0, 0, w, margin, QColor('#f3f4f6'))
            painter.fillRect(0, 0, margin, h, QColor('#f3f4f6'))
            painter.setPen(QPen(QColor('#9ca3af')))
            painter.drawLine(0, margin, w, margin)
            painter.drawLine(margin, 0, margin, h)
        # unit scale
        unit = getattr(self, 'ruler_unit', 'karam') or 'karam'
        project = getattr(self, '_project', None)
        feet_per_karam = 5.5
        if project is not None:
            try: feet_per_karam = float(project.grid.feet_per_karam)
            except Exception: feet_per_karam = 5.5
        def scene_to_unit(v):
            if unit == 'feet': return float(v) * feet_per_karam
            if unit == 'meter': return float(v) * feet_per_karam * 0.3048
            return float(v)
        # tick spacing in scene units
        step_scene = 1.0  # 1 karam
        if unit == 'feet': step_scene = 5.0 / max(feet_per_karam, 0.001)
        if unit == 'meter': step_scene = 2.0 / max(feet_per_karam*0.3048, 0.001)
        # visible scene bounds
        top_left = self.mapToScene(0, 0)
        bottom_right = self.mapToScene(w, h)
        x0 = min(top_left.x(), bottom_right.x()); x1 = max(top_left.x(), bottom_right.x())
        y0 = min(top_left.y(), bottom_right.y()); y1 = max(top_left.y(), bottom_right.y())
        font = QFont(); font.setPointSize(7); painter.setFont(font)
        painter.setPen(QPen(QColor('#374151')))
        if show_rulers:
            # X ticks
            import math
            start = math.floor(x0 / step_scene) * step_scene
            x = start
            while x <= x1 + step_scene:
                p = self.mapFromScene(QPointF(x, 0))
                px = p.x()
                if margin <= px <= w:
                    painter.drawLine(px, margin-6, px, margin)
                    lbl = str(int(round(scene_to_unit(x)))) if abs(scene_to_unit(x)-round(scene_to_unit(x))) < 0.01 else f"{scene_to_unit(x):.1f}"
                    painter.drawText(px+2, 10, lbl)
                x += step_scene
            # Y ticks
            starty = math.floor(y0 / step_scene) * step_scene
            y = starty
            while y <= y1 + step_scene:
                p = self.mapFromScene(QPointF(0, y))
                py = p.y()
                if margin <= py <= h:
                    painter.drawLine(margin-6, py, margin, py)
                    lbl = str(int(round(scene_to_unit(y)))) if abs(scene_to_unit(y)-round(scene_to_unit(y))) < 0.01 else f"{scene_to_unit(y):.1f}"
                    painter.save(); painter.translate(10, py-2); painter.rotate(-90); painter.drawText(0, 0, lbl); painter.restore()
                y += step_scene
        # persistent horizontal/vertical guides
        if show_guides:
            for idx, guide in enumerate(guides):
                try:
                    gpos = float(Decimal(str(guide.position_karam)))
                except Exception:
                    continue
                orient = str(getattr(guide, 'orientation', '')).lower()
                selected = (idx == getattr(self, 'selected_guide_index', None))
                gpen = QPen(QColor('#dc2626') if selected else QColor('#0d9488'))
                gpen.setWidthF(1.2 if selected else 1.0)
                gpen.setStyle(Qt.PenStyle.SolidLine)
                painter.setPen(gpen)
                glbl = f"{scene_to_unit(gpos):.1f} {unit}"
                if orient == 'vertical':
                    px = float(self.mapFromScene(QPointF(gpos, 0)).x())
                    if margin <= px <= w:
                        painter.drawLine(px, margin, px, h)
                        painter.setPen(QPen(QColor('#0f766e')))
                        painter.drawText(px + 3, margin + 12, glbl)
                elif orient == 'horizontal':
                    py = float(self.mapFromScene(QPointF(0, gpos)).y())
                    if margin <= py <= h:
                        painter.drawLine(margin, py, w, py)
                        painter.setPen(QPen(QColor('#0f766e')))
                        painter.drawText(margin + 4, py - 3, glbl)
        # crosshair / cursor guide
        cur = getattr(self, 'cursor_scene_pos', None)
        if cur is not None:
            cp = self.mapFromScene(QPointF(float(cur[0]), float(cur[1])))
            cx, cy = cp.x(), cp.y()
            pen = QPen(QColor('#2563eb')); pen.setStyle(Qt.PenStyle.DashLine); painter.setPen(pen)
            painter.drawLine(cx, margin, cx, h)
            painter.drawLine(margin, cy, w, cy)
            # readout
            painter.setPen(QPen(QColor('#111827')))
            painter.fillRect(margin+4, margin+4, 170, 18, QColor(255,255,255,220))
            painter.drawText(margin+8, margin+17, f"X={scene_to_unit(cur[0]):.2f} {unit}  Y={scene_to_unit(cur[1]):.2f} {unit}")
        painter.end()

    def killa_scene_rect(self, project: ShajraProject, square_number: int, killa_number: str):
        from PySide6.QtCore import QRectF
        sq = next((s for s in project.squares if int(s.number) == int(square_number)), None)
        if sq is None:
            return None
        k = next((kk for kk in sq.killas if str(kk.number) == str(killa_number)), None)
        if k is None:
            return None
        grid = project.grid
        x0 = float(sq.grid_col) * float(grid.square_width_karams)
        y0 = float(sq.grid_row) * float(grid.square_height_karams)
        pts = getattr(k, 'polygon_points', None) or []
        if pts:
            xs = [x0 + float(p.get('x', 0)) for p in pts]
            ys = [y0 + float(p.get('y', 0)) for p in pts]
            if xs and ys:
                return QRectF(min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys))
        # rect fallback
        kx = x0 + float(k.col) * float(grid.killa_size_karams) + float(getattr(k, 'x_offset_karams', 0) or 0)
        ky = y0 + float(k.row) * float(grid.killa_size_karams) + float(getattr(k, 'y_offset_karams', 0) or 0)
        kw = float(getattr(k, 'width_karams', grid.killa_size_karams) or grid.killa_size_karams)
        kh = float(getattr(k, 'height_karams', grid.killa_size_karams) or grid.killa_size_karams)
        return QRectF(kx, ky, kw, kh)

    def _format_measurement(self, karams_value, project: ShajraProject, measurement_unit: str) -> str:
        if measurement_unit == "feet":
            value = karams_value * project.scale.karam_feet
            suffix = "ft"
        else:
            value = karams_value
            suffix = "k"
        # Keep compact: 40k, 220ft
        text = format(value.normalize(), "f") if hasattr(value, "normalize") else str(value)
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return f"{text}{suffix}"

    def _add_measure_label(self, text: str, x: float, y: float) -> None:
        item = QGraphicsSimpleTextItem(text)
        item.setBrush(QColor("#666666"))
        font = QFont()
        font.setPointSizeF(5)
        item.setFont(font)
        item.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        item.setPos(x, y)
        self._scene.addItem(item)
