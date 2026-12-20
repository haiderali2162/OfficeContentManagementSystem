"""QGraphicsView canvas for rendering Aks Masavi Shajra projects (Stage 2)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView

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
        self.selected_square: int | None = None
        self.selected_killa: str | None = None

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
        self._draw_selection(project)
        self._scene.setSceneRect(self._scene.itemsBoundingRect().adjusted(-40, -40, 40, 40))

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
        self.selected_square = found_sq
        self.selected_killa = found_killa
        if self.selection_callback:
            self.selection_callback(found_sq, found_killa)
        else:
            self.render_project(project, getattr(self, "_measurement_unit", "karams"), getattr(self, "_show_measurements", True))

    def _draw_selection(self, project: ShajraProject) -> None:
        if self.selected_square is None:
            return
        for square in project.squares:
            if square.number != self.selected_square:
                continue
            x0 = float(square.grid_col) * float(project.grid.square_width_karams)
            y0 = float(square.grid_row) * float(project.grid.square_height_karams)
            w = float(project.grid.square_width_karams)
            h = float(project.grid.square_height_karams)
            pen = QPen(QColor("#0EA5E9"))
            pen.setWidthF(2.0)
            pen.setCosmetic(True)
            self._scene.addRect(x0 - 1, y0 - 1, w + 2, h + 2, pen)
            if self.selected_killa is not None:
                for k in square.killas:
                    if str(k.number) == self.selected_killa:
                        ox, oy = killa_origin_karams(k, project.grid)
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
            self._draw_killa(square, killa, grid, x0, y0, killa_pen, project, measurement_unit, show_measurements)

        # Square outline on top.
        self._scene.addRect(x0, y0, w, h, square_pen)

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
