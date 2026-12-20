"""QGraphicsView canvas for rendering Aks Masavi Shajra projects (Stage 2)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from shajra.models.project import GridSettings, Killa, ShajraProject, Square
from shajra.services.geometry_service import killa_origin_karams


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
        self._zoom = 1.0
        self.selection_callback = None  # callable(square_number, killa_number|None)
        self.mouse_move_callback = None  # callable(dict)
        self.selected_square: int | None = None
        self.selected_killa: str | None = None
        self.selected_cells: set[tuple[int, str]] = set()  # multi-select (sq, killa)
        self.setMouseTracking(True)

    def wheelEvent(self, event):  # type: ignore[override]
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.15 if delta > 0 else 1 / 1.15
        new_zoom = self._zoom * factor
        if 0.05 <= new_zoom <= 40.0:
            self.scale(factor, factor)
            self._zoom = new_zoom

    def render_project(self, project: ShajraProject, measurement_unit: str = "karams", show_measurements: bool = True) -> None:
        self._project = project
        self._measurement_unit = measurement_unit
        self._show_measurements = show_measurements
        self._scene.clear()
        grid = project.grid
        for square in project.squares:
            self._draw_square(square, grid, project, measurement_unit, show_measurements)
        self._draw_symbols(project)
        self._draw_selection(project)
        self._draw_meta_overlay(project)
        self._scene.setSceneRect(self._scene.itemsBoundingRect().adjusted(-60, -80, 60, 100))

    def _draw_meta_overlay(self, project: ShajraProject) -> None:
        rect = self._scene.itemsBoundingRect()
        if rect.isNull():
            rect = self._scene.sceneRect()
        x = rect.x()
        top = rect.y() - 60
        bottom = rect.y() + rect.height() + 10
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

    def _draw_symbols(self, project: ShajraProject) -> None:
        grid = project.grid
        for sym in project.symbols:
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

    def mouseMoveEvent(self, event):  # type: ignore[override]
        super().mouseMoveEvent(event)
        project = getattr(self, "_project", None)
        if project is None or self.mouse_move_callback is None:
            return
        pos = self.mapToScene(event.position().toPoint())
        info = {"x_karam": float(pos.x()), "y_karam": float(pos.y()), "square": None, "killa": None}
        for square in project.squares:
            x0 = float(square.grid_col) * float(project.grid.square_width_karams)
            y0 = float(square.grid_row) * float(project.grid.square_height_karams)
            w = float(project.grid.square_width_karams)
            h = float(project.grid.square_height_karams)
            if x0 <= pos.x() <= x0 + w and y0 <= pos.y() <= y0 + h:
                info["square"] = square.number
                info["sq_x"] = float(pos.x() - x0)
                info["sq_y"] = float(pos.y() - y0)
                for k in square.killas:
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

    def mousePressEvent(self, event):  # type: ignore[override]
        super().mousePressEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        project = getattr(self, "_project", None)
        if project is None:
            return
        pos = self.mapToScene(event.position().toPoint())
        found_sq = None
        found_killa = None
        for square in project.squares:
            x0 = float(square.grid_col) * float(project.grid.square_width_karams)
            y0 = float(square.grid_row) * float(project.grid.square_height_karams)
            w = float(project.grid.square_width_karams)
            h = float(project.grid.square_height_karams)
            if x0 <= pos.x() <= x0 + w and y0 <= pos.y() <= y0 + h:
                found_sq = square.number
                for k in square.killas:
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
                        ox, oy = killa_origin_karams(k, grid)
                        kx = x0 + float(ox)
                        ky = y0 + float(oy)
                        kw = float(k.width_karams)
                        kh = float(k.height_karams)
                        kpen = QPen(QColor("#F97316"))
                        kpen.setWidthF(2.0)
                        kpen.setCosmetic(True)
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

        # Draw killas (if any). For partial/empty squares, just draw outline.
        for killa in square.killas:
            if self._killa_is_cut(square, killa, grid):
                continue
            self._draw_killa(square, killa, grid, x0, y0, killa_pen, project, measurement_unit, show_measurements)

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
        target_killa = None
        for k in square.killas:
            if str(k.number) == "13":
                target_killa = k
                break
        if target_killa is None and square.killas:
            # Fallback: middle by row/col.
            mid_row = grid.square_rows // 2
            mid_col = grid.square_cols // 2
            for k in square.killas:
                if k.row == mid_row and k.col == mid_col:
                    target_killa = k
                    break
        if target_killa is not None:
            ox, oy = killa_origin_karams(target_killa, grid)
            lx = x0 + float(ox) + float(target_killa.width_karams) / 2 - 4
            ly = y0 + float(oy) + float(target_killa.height_karams) / 2 - 10
        else:
            lx = x0 + (w / 2) - 4
            ly = y0 + (h / 2) - 10

        label = QGraphicsSimpleTextItem(str(square.number))
        label.setBrush(QColor(grid.square_line_color))
        font = QFont()
        font.setPointSizeF(9)
        font.setBold(True)
        label.setFont(font)
        label.setPos(lx, ly)
        label.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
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
        ox, oy = killa_origin_karams(killa, grid)
        x = square_x0 + float(ox)
        y = square_y0 + float(oy)
        w = float(killa.width_karams)
        h = float(killa.height_karams)
        self._scene.addRect(x, y, w, h, pen)

        # Killa number centered.
        text = QGraphicsSimpleTextItem(str(killa.number))
        text.setBrush(QColor("#333333"))
        font = QFont()
        font.setPointSizeF(7)
        text.setFont(font)
        text.setFlag(QGraphicsSimpleTextItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        # Position near center; because ItemIgnoresTransformations uses screen coords,
        # place in scene then adjust with a small offset.
        text.setPos(x + (w / 2) - 4, y + (h / 2) - 4)
        self._scene.addItem(text)

        # Measurements along killa lines (user-selected unit).
        if show_measurements:
            width_label = self._format_measurement(killa.width_karams, project, measurement_unit)
            height_label = self._format_measurement(killa.height_karams, project, measurement_unit)
            self._add_measure_label(width_label, x + (w / 2) - 6, y + 2)
            self._add_measure_label(height_label, x + 2, y + (h / 2) - 6)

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
