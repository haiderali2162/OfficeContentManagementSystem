from pathlib import Path
p = Path(r"D:\Projects\Python\LandOffice\shajra\ui\canvas_view.py")
text = p.read_text(encoding='utf-8')
old = """    def _draw_selection(self, project: ShajraProject) -> None:
        if self.selected_square is None:
            return
        grid = project.grid
        for square in project.squares:
            if square.number != self.selected_square:
                continue
            x0 = float(square.grid_col) * float(grid.square_width_karams)
            y0 = float(square.grid_row) * float(grid.square_height_karams)
            if self.selected_killa is None:
                pen = QPen(QColor(\"#0EA5E9\"), 1.2)
                self._scene.addRect(x0, y0, float(grid.square_width_karams), float(grid.square_height_karams), pen)
                return
            for k in square.killas:
                if str(k.number) != str(self.selected_killa):
                    continue
                ox, oy = killa_origin_karams(k, grid)
                kx = x0 + float(ox)
                ky = y0 + float(oy)
                pen = QPen(QColor(\"#0EA5E9\"), 1.0)
                self._scene.addRect(kx, ky, float(k.width_karams), float(k.height_karams), pen)
                return"""
new = """    def _draw_selection(self, project: ShajraProject) -> None:
        grid = project.grid
        # Multi-selected killas
        for sq_no, k_no in getattr(self, 'selected_cells', set()):
            for square in project.squares:
                if square.number != sq_no:
                    continue
                x0 = float(square.grid_col) * float(grid.square_width_karams)
                y0 = float(square.grid_row) * float(grid.square_height_karams)
                for k in square.killas:
                    if str(k.number) != str(k_no):
                        continue
                    ox, oy = killa_origin_karams(k, grid)
                    kx = x0 + float(ox)
                    ky = y0 + float(oy)
                    pen = QPen(QColor(\"#0EA5E9\"), 1.0)
                    self._scene.addRect(kx, ky, float(k.width_karams), float(k.height_karams), pen)
                    break
                break
        # If only square selected (no killa), highlight square
        if self.selected_square is not None and not getattr(self, 'selected_cells', set()) and self.selected_killa is None:
            for square in project.squares:
                if square.number != self.selected_square:
                    continue
                x0 = float(square.grid_col) * float(grid.square_width_karams)
                y0 = float(square.grid_row) * float(grid.square_height_karams)
                pen = QPen(QColor(\"#0EA5E9\"), 1.2)
                self._scene.addRect(x0, y0, float(grid.square_width_karams), float(grid.square_height_karams), pen)
                return"""
if old not in text:
    print('NOT FOUND'); raise SystemExit(1)
p.write_text(text.replace(old, new), encoding='utf-8')
print('ok')
