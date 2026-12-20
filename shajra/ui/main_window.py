"""Main window for the Aks Masavi Shajra editor (Stage 2 canvas shell)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolBar,
    QVBoxLayout,
    QWidget,
)


class CollapsibleSection(QGroupBox):
    """Checkable section: checked = expanded, unchecked = collapsed."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(title, parent)
        self.setCheckable(True)
        self.setChecked(True)
        self.toggled.connect(self._set_body_visible)
        self._body_visible = True

    def setContentLayout(self, layout) -> None:
        super().setLayout(layout)
        self._set_body_visible(self.isChecked())

    def _set_body_visible(self, visible: bool) -> None:
        self._body_visible = bool(visible)
        layout = self.layout()
        if layout is None:
            return
        for i in range(layout.count()):
            item = layout.itemAt(i)
            w = item.widget()
            if w is not None:
                w.setVisible(visible)
            sub = item.layout()
            if sub is not None:
                self._set_layout_visible(sub, visible)
        # Keep compact when collapsed.
        if visible:
            self.setMaximumHeight(16777215)
        else:
            self.setMaximumHeight(30)

    def _set_layout_visible(self, layout, visible: bool) -> None:
        for i in range(layout.count()):
            item = layout.itemAt(i)
            w = item.widget()
            if w is not None:
                w.setVisible(visible)
            sub = item.layout()
            if sub is not None:
                self._set_layout_visible(sub, visible)

from shajra.models.project import GridSettings, Killa, ScaleSettings, ShajraProject, VillageMetadata
from shajra.services.geometry_service import generate_square, serpentine_square_numbering
from shajra.services.numbering_service import next_killa_number, normalize_killa_number, split_killa_number
from shajra.services.project_store import ProjectStoreError, load_project, save_project
from shajra.services.undo_service import UndoRedoStack
from shajra.ui.canvas_view import ShajraCanvasView


class MainWindow(QMainWindow):
    """Native top-level window with basic map canvas (Stage 2)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Aks Masavi Shajra")
        self.resize(1200, 800)
        self._project = ShajraProject()
        self._current_path: Path | None = None
        self._undo = UndoRedoStack()

        self.canvas = ShajraCanvasView(self)
        self.canvas.selection_callback = self._on_canvas_select
        self._build_ui()
        self._new_project()

    def _build_ui(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.action_new = toolbar.addAction("New")
        self.action_open = toolbar.addAction("Open")
        self.action_save = toolbar.addAction("Save")
        self.action_save_as = toolbar.addAction("Save As")
        toolbar.addSeparator()
        self.action_fit = toolbar.addAction("Fit View")

        self.action_new.triggered.connect(self._new_project)
        self.action_open.triggered.connect(self._open_project)
        self.action_save.triggered.connect(self._save_project)
        self.action_save_as.triggered.connect(self._save_project_as)
        self.action_fit.triggered.connect(self.canvas.fit_project)

        # ---- Left panel (scrollable, detachable, collapsible) ----
        side_content = QWidget(self)
        side_layout = QVBoxLayout(side_content)
        side_layout.setContentsMargins(8, 8, 8, 8)
        side_layout.setSpacing(8)

        # Project / metadata section
        project_group = CollapsibleSection("Project / Metadata")
        project_form = QFormLayout()
        self.village_input = QLineEdit()
        self.hadbast_input = QLineEdit()
        self.tehsil_input = QLineEdit()
        self.district_input = QLineEdit()
        project_form.addRow("Village", self.village_input)
        project_form.addRow("Hadbast No", self.hadbast_input)
        project_form.addRow("Tehsil", self.tehsil_input)
        project_form.addRow("District", self.district_input)
        project_group.setContentLayout(project_form)
        side_layout.addWidget(project_group)

        # Scale / display section
        scale_group = CollapsibleSection("Scale / Display")
        scale_form = QFormLayout()
        self.scale_input = QLineEdit("40")
        self.karam_feet_input = QLineEdit("5.5")
        self.square_color_input = QLineEdit("#D32F2F")
        self.killa_color_input = QLineEdit("#222222")
        self.boundary_color_input = QLineEdit("#1565C0")
        self.row_width_input = QLineEdit("5")
        self.measure_unit_input = QComboBox()
        self.measure_unit_input.addItems(["Karams", "Feet"])
        self.measure_unit_input.currentTextChanged.connect(lambda _: self._refresh_canvas())
        self.show_measurements = True
        self.show_measurements_btn = QPushButton("Hide measurements")
        self.show_measurements_btn.clicked.connect(self._toggle_measurements)
        scale_form.addRow("Scale (karams/inch)", self.scale_input)
        scale_form.addRow("Karam (feet)", self.karam_feet_input)
        scale_form.addRow("Square line color", self.square_color_input)
        scale_form.addRow("Killa line color", self.killa_color_input)
        scale_form.addRow("Boundary line color", self.boundary_color_input)
        scale_form.addRow("Squares per row (layout)", self.row_width_input)
        scale_form.addRow("Measurement unit", self.measure_unit_input)
        scale_form.addRow("", self.show_measurements_btn)
        scale_group.setContentLayout(scale_form)
        side_layout.addWidget(scale_group)

        # Squares section
        squares_group = CollapsibleSection("Squares")
        squares_layout = QVBoxLayout()
        sq_form = QFormLayout()
        self.remove_square_input = QLineEdit()
        self.remove_square_input.setPlaceholderText("Square no (blank = last)")
        sq_form.addRow("Remove square no", self.remove_square_input)
        squares_layout.addLayout(sq_form)
        apply_btn = QPushButton("Apply settings")
        add_square_btn = QPushButton("Add full square (25 killas)")
        add_5_btn = QPushButton("Add 5 squares (row)")
        remove_btn = QPushButton("Remove square")
        clear_btn = QPushButton("Clear squares")
        apply_btn.clicked.connect(self._apply_settings)
        add_square_btn.clicked.connect(self._add_one_square)
        add_5_btn.clicked.connect(self._add_five_squares)
        remove_btn.clicked.connect(self._remove_square)
        clear_btn.clicked.connect(self._clear_squares)
        for b in (apply_btn, add_square_btn, add_5_btn, remove_btn, clear_btn):
            squares_layout.addWidget(b)
        squares_group.setContentLayout(squares_layout)
        side_layout.addWidget(squares_group)

        # Selection / edit section
        edit_group = CollapsibleSection("Selection / Edit")
        edit_layout = QVBoxLayout()
        self.selection_label = QLabel("Selected: none")
        self.selection_label.setWordWrap(True)
        edit_layout.addWidget(self.selection_label)

        move_form = QFormLayout()
        self.move_row_input = QLineEdit("0")
        self.move_col_input = QLineEdit("0")
        move_form.addRow("Square row", self.move_row_input)
        move_form.addRow("Square col", self.move_col_input)
        edit_layout.addLayout(move_form)
        move_btn = QPushButton("Move selected square")
        move_btn.clicked.connect(self._move_selected_square)
        edit_layout.addWidget(move_btn)
        edit_group.setContentLayout(edit_layout)
        side_layout.addWidget(edit_group)

        # Split / killa section
        split_group = CollapsibleSection("Split / Killa")
        split_layout = QVBoxLayout()
        split_form = QFormLayout()
        self.split_parts_input = QLineEdit("2")
        self.split_direction_input = QComboBox()
        self.split_direction_input.addItems(["Vertical (N-S line)", "Horizontal (E-W line)"])
        self.split_from_input = QComboBox()
        self.split_from_input.addItems(["West", "East", "North", "South"])
        self.split_distance_input = QLineEdit()
        self.split_distance_input.setPlaceholderText("Distance in karams")
        self.split_name1_input = QLineEdit()
        self.split_name1_input.setPlaceholderText("Part 1 name (auto)")
        self.split_name2_input = QLineEdit()
        self.split_name2_input.setPlaceholderText("Part 2 name (auto)")
        self.custom_killa_number_input = QLineEdit()
        self.custom_killa_number_input.setPlaceholderText("e.g. 7/1")
        self.killa_width_input = QLineEdit()
        self.killa_height_input = QLineEdit()
        split_form.addRow("Split parts", self.split_parts_input)
        split_form.addRow("Split direction", self.split_direction_input)
        split_form.addRow("Split from side", self.split_from_input)
        split_form.addRow("Split distance", self.split_distance_input)
        split_form.addRow("Part 1 name", self.split_name1_input)
        split_form.addRow("Part 2 name", self.split_name2_input)
        split_form.addRow("Custom killa no", self.custom_killa_number_input)
        split_form.addRow("Killa width (karams)", self.killa_width_input)
        split_form.addRow("Killa height (karams)", self.killa_height_input)
        split_layout.addLayout(split_form)

        split_btn = QPushButton("Split selected killa")
        rename_btn = QPushButton("Rename selected killa")
        partial_btn = QPushButton("Apply killa size/partial")
        delete_killa_btn = QPushButton("Delete selected killa")
        split_btn.clicked.connect(self._split_selected_killa)
        rename_btn.clicked.connect(self._rename_selected_killa)
        partial_btn.clicked.connect(self._apply_killa_size)
        delete_killa_btn.clicked.connect(self._delete_selected_killa)
        for b in (split_btn, rename_btn, partial_btn, delete_killa_btn):
            split_layout.addWidget(b)
        split_group.setContentLayout(split_layout)
        side_layout.addWidget(split_group)

        # History / info section
        history_group = CollapsibleSection("History / Info")
        history_layout = QVBoxLayout()
        undo_row = QHBoxLayout()
        undo_btn = QPushButton("Undo")
        redo_btn = QPushButton("Redo")
        undo_btn.clicked.connect(self._undo_action)
        redo_btn.clicked.connect(self._redo_action)
        undo_row.addWidget(undo_btn)
        undo_row.addWidget(redo_btn)
        history_layout.addLayout(undo_row)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("color: #555;")
        history_layout.addWidget(self.info_label)
        history_group.setContentLayout(history_layout)
        side_layout.addWidget(history_group)

        side_layout.addStretch(1)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(side_content)
        scroll.setMinimumWidth(300)

        self.side_dock = QDockWidget("Controls", self)
        self.side_dock.setWidget(scroll)
        self.side_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.side_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.side_dock)

        # View menu: panel + sections visibility (Photoshop/GIMP style)
        view_menu = self.menuBar().addMenu("View")
        toggle_panel_action = self.side_dock.toggleViewAction()
        toggle_panel_action.setText("Controls Panel")
        view_menu.addAction(toggle_panel_action)

        dock_action = view_menu.addAction("Dock Controls Panel")
        dock_action.triggered.connect(self._dock_controls_panel)
        float_action = view_menu.addAction("Float Controls Panel")
        float_action.triggered.connect(self._float_controls_panel)
        view_menu.addSeparator()

        self._section_actions = {}
        for name, group in [
            ("Project / Metadata", project_group),
            ("Scale / Display", scale_group),
            ("Squares", squares_group),
            ("Selection / Edit", edit_group),
            ("Split / Killa", split_group),
            ("History / Info", history_group),
        ]:
            act = view_menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(lambda checked, g=group, a=act: self._set_section_visible(g, a, checked))
            group.toggled.connect(lambda checked, a=act: a.setChecked(checked))
            self._section_actions[name] = (act, group)

        view_menu.addSeparator()
        view_menu.addAction(self.action_fit)

        self.setCentralWidget(self.canvas)
        self.statusBar().showMessage("Ready (standalone module)")

    def _new_project(self) -> None:
        self._project = ShajraProject()
        self._current_path = None
        self._undo = UndoRedoStack()
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self._load_project_to_form()
        self._refresh_canvas()
        self._update_selection_label()
        self._set_status("New project")

    def _load_project_to_form(self) -> None:
        p = self._project
        self.village_input.setText(p.metadata.village)
        self.hadbast_input.setText(p.metadata.hadbast_no)
        self.tehsil_input.setText(p.metadata.tehsil)
        self.district_input.setText(p.metadata.district)
        self.scale_input.setText(str(p.scale.karams_per_inch))
        self.karam_feet_input.setText(str(p.scale.karam_feet))
        self.square_color_input.setText(p.grid.square_line_color)
        self.killa_color_input.setText(p.grid.killa_line_color)
        self.boundary_color_input.setText(p.grid.boundary_line_color)

    def _apply_settings(self) -> None:
        try:
            scale = ScaleSettings(
                karams_per_inch=Decimal(self.scale_input.text().strip() or "40"),
                karam_feet=Decimal(self.karam_feet_input.text().strip() or "5.5"),
            )
            if scale.karams_per_inch <= 0 or scale.karam_feet <= 0:
                raise ValueError("Scale values must be > 0")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid scale", str(exc))
            return
        grid = self._project.grid
        self._project.scale = scale
        self._project.metadata = VillageMetadata(
            village=self.village_input.text().strip(),
            hadbast_no=self.hadbast_input.text().strip(),
            tehsil=self.tehsil_input.text().strip(),
            district=self.district_input.text().strip(),
            prepared_by=self._project.metadata.prepared_by,
            verified_by=self._project.metadata.verified_by,
            direction=self._project.metadata.direction,
            notes=self._project.metadata.notes,
        )
        self._project.grid = GridSettings(
            killa_size_karams=grid.killa_size_karams,
            square_rows=grid.square_rows,
            square_cols=grid.square_cols,
            square_line_color=self.square_color_input.text().strip() or grid.square_line_color,
            killa_line_color=self.killa_color_input.text().strip() or grid.killa_line_color,
            boundary_line_color=self.boundary_color_input.text().strip() or grid.boundary_line_color,
        )
        self._refresh_canvas()
        self._set_status("Settings applied")

    def _row_width(self) -> int:
        try:
            value = int(self.row_width_input.text().strip() or "5")
        except Exception:
            value = 5
        return max(1, value)

    def _next_square_number(self) -> int:
        return (max((s.number for s in self._project.squares), default=0) + 1)

    def _add_one_square(self) -> None:
        self._add_squares(1)

    def _add_five_squares(self) -> None:
        self._add_squares(5)

    def _add_squares(self, count: int) -> None:
        self._apply_settings()
        self._push_undo()
        row_width = self._row_width()
        start = self._next_square_number()
        existing = len(self._project.squares)
        # Build positions for enough squares in a serpentine layout.
        total = existing + count
        rows_needed = (total + row_width - 1) // row_width
        row_lengths = [row_width for _ in range(rows_needed)]
        positions = serpentine_square_numbering(row_lengths, start_number=1)
        # Take positions for the new range.
        for number, grid_row, grid_col in positions[existing:total]:
            sq_no = start + (number - (existing + 1))
            self._project.squares.append(
                generate_square(sq_no, grid_row=grid_row, grid_col=grid_col, grid=self._project.grid)
            )
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status(f"Added {count} square(s)")

    def _on_canvas_select(self, square_number, killa_number) -> None:
        self._update_selection_label(square_number, killa_number)
        sq = self._get_square(square_number)
        if sq is not None:
            self.move_row_input.setText(str(sq.grid_row))
            self.move_col_input.setText(str(sq.grid_col))
        k = self._get_killa(square_number, killa_number)
        if k is not None:
            self.custom_killa_number_input.setText(str(k.number))
            self.killa_width_input.setText(str(k.width_karams))
            self.killa_height_input.setText(str(k.height_karams))
            # suggest next split
            existing = [x.number for x in sq.killas] if sq else []
            try:
                self.custom_killa_number_input.setPlaceholderText(next_killa_number(existing, str(k.number)))
            except Exception:
                pass
        self._refresh_canvas()

    def _update_selection_label(self, square_number=None, killa_number=None) -> None:
        if hasattr(self, "selection_label"):
            if square_number is None:
                self.selection_label.setText("Selected: none")
            else:
                self.selection_label.setText(f"Selected: square {square_number}, killa {killa_number or '-'}")

    def _get_square(self, square_number):
        for sq in self._project.squares:
            if sq.number == square_number:
                return sq
        return None

    def _get_killa(self, square_number, killa_number):
        sq = self._get_square(square_number)
        if sq is None or killa_number is None:
            return None
        for k in sq.killas:
            if str(k.number) == str(killa_number):
                return k
        return None

    def _push_undo(self) -> None:
        self._undo.push(self._project)

    def _undo_action(self) -> None:
        result = self._undo.undo(self._project)
        if result is None:
            self._set_status("Nothing to undo")
            return
        self._project = result
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self._refresh_canvas()
        self._update_selection_label()
        self._set_status("Undo")

    def _redo_action(self) -> None:
        result = self._undo.redo(self._project)
        if result is None:
            self._set_status("Nothing to redo")
            return
        self._project = result
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self._refresh_canvas()
        self._update_selection_label()
        self._set_status("Redo")

    def _move_selected_square(self) -> None:
        sq_no = self.canvas.selected_square
        sq = self._get_square(sq_no)
        if sq is None:
            QMessageBox.warning(self, "No selection", "Select a square first.")
            return
        try:
            row = int(self.move_row_input.text().strip())
            col = int(self.move_col_input.text().strip())
        except Exception:
            QMessageBox.warning(self, "Invalid input", "Row/col must be integers.")
            return
        self._push_undo()
        sq.grid_row = row
        sq.grid_col = col
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status(f"Moved square {sq_no}")

    def _split_selected_killa(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        sq = self._get_square(sq_no)
        k = self._get_killa(sq_no, k_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        try:
            parts = int(self.split_parts_input.text().strip() or "2")
            if parts < 2:
                raise ValueError("Split parts must be >= 2")
            new_numbers = split_killa_number(str(k.number), parts)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid split", str(exc))
            return

        # Allow custom names for first two parts.
        name1 = normalize_killa_number(self.split_name1_input.text()) or new_numbers[0]
        name2 = normalize_killa_number(self.split_name2_input.text()) or (new_numbers[1] if len(new_numbers) > 1 else "")
        if name1:
            new_numbers[0] = name1
        if name2 and len(new_numbers) > 1:
            new_numbers[1] = name2

        direction = self.split_direction_input.currentText()
        from_side = self.split_from_input.currentText()
        dist_text = self.split_distance_input.text().strip()

        base = k
        idx = sq.killas.index(k)
        try:
            if not dist_text:
                raise ValueError("Enter split distance in karams.")
            dist = Decimal(dist_text)
            if dist <= 0:
                raise ValueError("Distance must be > 0")
            if parts == 2:
                new_killas = self._geometric_split_killa(base, direction, from_side, dist, new_numbers[0], new_numbers[1])
            else:
                new_killas = self._even_split_killa(base, direction, from_side, dist, new_numbers)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid split", str(exc))
            return

        self._push_undo()
        sq.killas[idx:idx + 1] = new_killas
        sq.is_partial = True
        self.canvas.selected_killa = new_killas[0].number if new_killas else None
        self._refresh_canvas()
        self._update_selection_label(sq_no, self.canvas.selected_killa)
        self._set_status(f"Split killa {k_no} into {len(new_killas)} parts")

    def _geometric_split_killa(self, base: Killa, direction: str, from_side: str, dist: Decimal, name1: str, name2: str) -> list[Killa]:
        """Split one killa into two by a line at distance from a side."""
        is_vertical = str(direction).startswith("Vertical")
        base_x = Decimal(getattr(base, "x_offset_karams", 0) or 0)
        base_y = Decimal(getattr(base, "y_offset_karams", 0) or 0)
        w = Decimal(str(base.width_karams))
        h = Decimal(str(base.height_karams))

        def mk(number, x_off, y_off, width, height):
            return Killa(
                number=number,
                row=base.row,
                col=base.col,
                width_karams=width,
                height_karams=height,
                is_partial=True,
                parent_number=str(base.number),
                notes=base.notes,
                x_offset_karams=x_off,
                y_offset_karams=y_off,
            )

        if is_vertical:
            # Vertical line: split left/right.
            if from_side not in ("West", "East"):
                from_side = "West"
            first_w = dist if from_side == "West" else (w - dist)
            second_w = w - first_w
            if first_w <= 0 or second_w <= 0:
                raise ValueError("Split distance must be inside the killa width.")
            left = mk(name1, base_x, base_y, first_w, h)
            right = mk(name2, base_x + first_w, base_y, second_w, h)
            # If measured from East, first named part is the east side.
            if from_side == "East":
                left = mk(name2, base_x, base_y, second_w, h)
                right = mk(name1, base_x + second_w, base_y, first_w, h)
            return [left, right]

        # Horizontal line: split top/bottom.
        if from_side not in ("North", "South"):
            from_side = "North"
        first_h = dist if from_side == "North" else (h - dist)
        second_h = h - first_h
        if first_h <= 0 or second_h <= 0:
            raise ValueError("Split distance must be inside the killa height.")
        top = mk(name1, base_x, base_y, w, first_h)
        bottom = mk(name2, base_x, base_y + first_h, w, second_h)
        if from_side == "South":
            top = mk(name2, base_x, base_y, w, second_h)
            bottom = mk(name1, base_x, base_y + second_h, w, first_h)
        return [top, bottom]

    def _even_split_killa(self, base: Killa, direction: str, from_side: str, dist: Decimal, new_numbers: list[str]) -> list[Killa]:
        """Split into N parts; first part uses dist, remaining share the rest evenly."""
        is_vertical = str(direction).startswith("Vertical")
        base_x = Decimal(getattr(base, "x_offset_karams", 0) or 0)
        base_y = Decimal(getattr(base, "y_offset_karams", 0) or 0)
        w = Decimal(str(base.width_karams))
        h = Decimal(str(base.height_karams))
        total = w if is_vertical else h
        first = dist
        remaining = total - first
        if first <= 0 or remaining <= 0:
            raise ValueError("Split distance must be inside the killa.")
        other_count = len(new_numbers) - 1
        other = remaining / Decimal(other_count)
        sizes = [first] + [other for _ in range(other_count)]
        sizes[-1] = total - sum(sizes[:-1], Decimal("0"))
        if sizes[-1] <= 0:
            raise ValueError("Split sizes are invalid for this killa.")

        result: list[Killa] = []
        offset = Decimal("0")
        reverse = (is_vertical and from_side == "East") or ((not is_vertical) and from_side == "South")
        names = list(new_numbers)
        size_list = list(sizes)
        if reverse:
            names = list(reversed(names))
            size_list = list(reversed(size_list))
        for name, size in zip(names, size_list):
            if is_vertical:
                result.append(Killa(number=name, row=base.row, col=base.col, width_karams=size, height_karams=h,
                                    is_partial=True, parent_number=str(base.number), notes=base.notes,
                                    x_offset_karams=base_x + offset, y_offset_karams=base_y))
            else:
                result.append(Killa(number=name, row=base.row, col=base.col, width_karams=w, height_karams=size,
                                    is_partial=True, parent_number=str(base.number), notes=base.notes,
                                    x_offset_karams=base_x, y_offset_karams=base_y + offset))
            offset += size
        if reverse:
            result = list(reversed(result))
        return result

    def _rename_selected_killa(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        k = self._get_killa(sq_no, k_no)
        sq = self._get_square(sq_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        new_no = normalize_killa_number(self.custom_killa_number_input.text())
        if not new_no:
            QMessageBox.warning(self, "Invalid number", "Enter a killa number.")
            return
        # allow custom numbers (including k/x2 style) by not over-validating
        existing = {str(x.number) for x in sq.killas if x is not k}
        if new_no in existing:
            QMessageBox.warning(self, "Duplicate", f"Killa number {new_no} already exists in this square.")
            return
        self._push_undo()
        old = k.number
        k.number = new_no
        k.is_partial = True
        k.parent_number = k.parent_number or str(old)
        sq.is_partial = True
        self.canvas.selected_killa = new_no
        self._refresh_canvas()
        self._update_selection_label(sq_no, new_no)
        self._set_status(f"Renamed killa {old} to {new_no}")

    def _apply_killa_size(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        k = self._get_killa(sq_no, k_no)
        sq = self._get_square(sq_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        try:
            w = Decimal(self.killa_width_input.text().strip() or str(k.width_karams))
            h = Decimal(self.killa_height_input.text().strip() or str(k.height_karams))
            if w <= 0 or h <= 0:
                raise ValueError("Width/height must be > 0")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid size", str(exc))
            return
        self._push_undo()
        k.width_karams = w
        k.height_karams = h
        k.is_partial = True
        sq.is_partial = True
        self._refresh_canvas()
        self._set_status(f"Updated killa {k_no} size")

    def _delete_selected_killa(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        sq = self._get_square(sq_no)
        if sq is None or k_no is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        self._push_undo()
        sq.killas = [k for k in sq.killas if str(k.number) != str(k_no)]
        sq.is_partial = True
        self.canvas.selected_killa = None
        self._refresh_canvas()
        self._update_selection_label(sq_no, None)
        self._set_status(f"Deleted killa {k_no} from square {sq_no}")

    def _remove_square(self) -> None:
        if not self._project.squares:
            self._set_status("No squares to remove")
            return
        raw = self.remove_square_input.text().strip()
        if raw:
            try:
                number = int(raw)
            except Exception:
                QMessageBox.warning(self, "Invalid square number", "Enter a valid square number.")
                return
            before = len(self._project.squares)
            if not any(s.number == number for s in self._project.squares):
                QMessageBox.warning(self, "Square not found", f"Square {number} was not found.")
                return
            self._push_undo()
            self._project.squares = [s for s in self._project.squares if s.number != number]
            self._set_status(f"Removed square {number}")
        else:
            self._push_undo()
            removed = self._project.squares.pop()
            self._set_status(f"Removed square {removed.number}")
        self._refresh_canvas()

    def _clear_squares(self) -> None:
        if not self._project.squares:
            self._set_status("No squares to clear")
            return
        self._push_undo()
        self._project.squares = []
        self._refresh_canvas()
        self._set_status("Squares cleared")

    def _toggle_measurements(self) -> None:
        self.show_measurements = not self.show_measurements
        self.show_measurements_btn.setText("Show measurements" if not self.show_measurements else "Hide measurements")
        self._refresh_canvas()

    def _dock_controls_panel(self) -> None:
        self.side_dock.setFloating(False)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.side_dock)
        self.side_dock.show()

    def _float_controls_panel(self) -> None:
        self.side_dock.setFloating(True)
        self.side_dock.show()

    def _set_section_visible(self, group: CollapsibleSection, action, checked: bool) -> None:
        # Show/hide whole section from View menu (Photoshop-style).
        group.setVisible(bool(checked))
        action.setChecked(bool(checked))

    def _refresh_canvas(self) -> None:
        unit = self.measure_unit_input.currentText().lower() if hasattr(self, "measure_unit_input") else "karams"
        show = bool(getattr(self, "show_measurements", True))
        self.canvas.render_project(self._project, measurement_unit=unit, show_measurements=show)
        p = self._project
        self.info_label.setText(
            f"Squares: {len(p.squares)} | Scale: {p.scale.karams_per_inch} karam/inch | "
            f"Karam: {p.scale.karam_feet} ft | Killa: {p.grid.killa_size_karams}x{p.grid.killa_size_karams} karams"
        )
        title = "Aks Masavi Shajra"
        if self._current_path:
            title += f" - {self._current_path.name}"
        self.setWindowTitle(title)

    def _set_status(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def _open_project(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Shajra Project",
            str(self._current_path or Path.cwd()),
            "Shajra JSON (*.json);;All Files (*)",
        )
        if not path:
            return
        try:
            self._project = load_project(path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not open project", str(exc))
            return
        self._current_path = Path(path)
        self._load_project_to_form()
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status(f"Opened {self._current_path.name}")

    def _save_project(self) -> None:
        if self._current_path is None:
            self._save_project_as()
            return
        self._apply_settings()
        try:
            save_project(self._project, self._current_path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        self._refresh_canvas()
        self._set_status(f"Saved {self._current_path.name}")

    def _save_project_as(self) -> None:
        self._apply_settings()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Shajra Project",
            str(self._current_path or Path.cwd() / "village.shajra.json"),
            "Shajra JSON (*.json);;All Files (*)",
        )
        if not path:
            return
        try:
            saved = save_project(self._project, path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        self._current_path = saved
        self._refresh_canvas()
        self._set_status(f"Saved {self._current_path.name}")
