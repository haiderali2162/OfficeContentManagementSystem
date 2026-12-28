"""Main window for the Aks Masavi Shajra editor (Stage 2 canvas shell)."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QToolButton,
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

from shajra.models.project import GridSettings, Killa, ScaleSettings, ShajraProject, VillageMetadata, VillageSymbol
from shajra.services.geometry_service import (
    generate_square, killa_polygon_points, polygon_bbox, serpentine_square_numbering, split_polygon_by_line,
)
from shajra.services.numbering_service import next_killa_number, normalize_killa_number, split_killa_number
from shajra.services.project_store import ProjectStoreError, load_project, save_project
from shajra.services.undo_service import UndoRedoStack
from shajra.ui.canvas_view import ShajraCanvasView


def _clean_decimal(value: Decimal) -> Decimal:
    """Trim trailing decimal zeros without switching to scientific notation for integers."""
    if value == value.to_integral_value():
        return value.quantize(Decimal("1"))
    return value.normalize()


def _is_right_shift_event(event) -> bool:
    """Distinguish right Shift from left Shift for the double-tap palette gesture.

    On Windows Qt reports both Shift keys as ``Qt.Key.Key_Shift``; the physical
    key must be identified from the native virtual key, scan code, or Qt's
    native modifier bits. Returns False when no right-Shift evidence exists.
    """
    if getattr(event, 'key', lambda: None)() != Qt.Key.Key_Shift:
        return False
    vk = int(getattr(event, 'nativeVirtualKey', lambda: 0)() or 0)
    scan = int(getattr(event, 'nativeScanCode', lambda: 0)() or 0)
    native_mods = int(getattr(event, 'nativeModifiers', lambda: 0)() or 0)
    if vk in (0xA1, 161):  # VK_RSHIFT
        return True
    if vk in (0xA0, 160):  # VK_LSHIFT
        return False
    if scan == 54:  # PS/2 right Shift scan code
        return True
    if scan == 42:  # PS/2 left Shift scan code
        return False
    if native_mods & 0x02000000:  # Qt RK_RSHIFT
        return True
    if native_mods & 0x01000000:  # Qt RK_LSHIFT
        return False
    return False


# Central registry of every user-facing Shajra action.
# (key, display label, search keywords, default Qt shortcut)
# Every entry is listed in the Command Palette and editable in Keyboard Shortcuts.
ACTION_SPECS: list[tuple[str, str, str, str]] = [
    # File / project / history
    ("new_project", "New project", "new create blank", "Ctrl+N"),
    ("open_project", "Open project", "open load json", "Ctrl+O"),
    ("save_project", "Save project", "save json", "Ctrl+S"),
    ("save_project_as", "Save project as...", "save as copy", "Ctrl+Shift+S"),
    ("clear_recent_files", "Clear recent files", "recent files history clear", ""),
    ("exit_app", "Exit Shajra", "quit close exit", ""),
    ("command_palette", "Command palette", "search commands tools palette double shift", "Ctrl+Shift+P"),
    ("settings_dialog", "Settings...", "settings preferences hover color", ""),
    ("keyboard_shortcuts", "Keyboard shortcuts...", "settings shortcuts configure key bindings", ""),
    ("fit_view", "Fit view", "zoom fit canvas", "Ctrl+0"),
    ("zoom_in", "Zoom in", "zoom in bigger magnify", "Ctrl+=, Ctrl++"),
    ("zoom_out", "Zoom out", "zoom out smaller", "Ctrl+-"),
    ("reset_window_layout", "Reset toolbars/layout to default", "reset layout toolbars default arrange", ""),
    ("undo", "Undo", "undo revert", "Ctrl+Z"),
    ("redo", "Redo", "redo", "Ctrl+Y, Ctrl+Shift+Z"),
    ("find_square_or_killa", "Find square/killa (number or name)", "search find square killa name number", "Ctrl+F"),
    ("focus_tools_search", "Focus: Tools panel search", "search tools sections panel", ""),
    ("focus_properties_search", "Focus: Properties panel search", "search properties palettes sections", ""),

    # View: panels, sections, workspace layout
    ("view_tools_panel", "Toggle Tools panel", "view show hide tools panel", ""),
    ("view_properties_panel", "Toggle Properties / Palettes panel", "view show hide properties palettes panel", ""),
    ("view_info_panel", "Toggle Info panel", "view show hide info panel", ""),
    ("section_project_metadata", "Toggle section: Project / Metadata", "view section project metadata", ""),
    ("section_title_footer", "Toggle section: Title / Footer", "view section title footer", ""),
    ("section_area_totals", "Toggle section: Area Totals", "view section area totals", ""),
    ("section_scale_display", "Toggle section: Scale / Display", "view section scale display rulers guides", ""),
    ("section_map_layers", "Toggle section: Map Layers", "view section layers map drawing base grid", ""),
    ("add_map_layer", "Add map layer", "layer add new drawing", ""),
    ("rename_map_layer", "Rename map layer", "layer rename", ""),
    ("delete_map_layer", "Delete map layer", "layer delete remove", ""),
    ("set_active_map_layer", "Set active map layer", "layer active current", ""),
    ("section_ghost_map", "Toggle section: Ghost Map / Offset Copy", "ghost offset copy whole map square killa corridor", ""),
    ("add_ghost_overlay", "Add ghost map overlay", "ghost whole map square killa corridor symbol offset", ""),
    ("apply_ghost_properties", "Apply ghost overlay properties to selected ghost", "ghost apply opacity color style label position", ""),
    ("delete_ghost_overlay", "Delete selected ghost overlay", "ghost remove delete", ""),
    ("set_ghost_draw_target", "Use ghost as drawing offset target", "ghost draw offset layer option c", ""),
    ("clear_ghost_draw_target", "Clear ghost drawing offset target", "ghost draw offset clear", ""),
    ("section_khewat_divisions", "Toggle section: Khewat / Wanda (Before-After)", "khewat wanda division before after alif bay jeem", ""),
    ("load_saved_khewats", "Load saved khewats (Alif/Bay/Jeem)", "load saved khewat database naqsha alif bay jeem", ""),
    ("import_jeem_excel", "Upload Jeem Excel", "upload import jeem excel naqsha before after", ""),
    ("add_khewat_division", "Add khewat division to map", "khewat wanda add division before after draw", ""),
    ("delete_khewat_division", "Delete selected khewat division", "khewat wanda division delete remove", ""),
    ("divide_killa_wanda_by_distance", "Divide selected killa for Wanda by E/W/N/S distance", "wanda division split killa east west north south distance", ""),
    ("divide_killa_wanda_by_line", "Divide selected killa for Wanda by drawn line", "wanda division split killa cut line draw", ""),
    ("section_symbols", "Toggle section: Symbols / Village Marks", "view section symbols village marks", ""),
    ("section_squares", "Toggle section: Squares / Placement", "view section squares placement", ""),
    ("section_selection_edit", "Toggle section: Selection / Edit", "view section selection edit", ""),
    ("section_text_labels", "Toggle section: Text / Labels", "view section text labels layers", ""),
    ("section_split_killa", "Toggle section: Split / Killa", "view section split killa", ""),
    ("section_history_info", "Toggle section: History / Info", "view section history info", ""),
    ("save_workspace_layout", "Save workspace layout", "workspace save layout dock", ""),
    ("load_workspace_layout", "Load workspace layout", "workspace load layout dock", ""),
    ("reset_workspace_layout", "Reset workspace layout", "workspace reset layout dock", ""),
    ("save_panel_preset", "Save panel preset (use-case layout)", "panel preset save workspace dock use case", ""),
    ("load_panel_preset", "Load panel preset...", "panel preset load workspace dock use case", ""),
    ("delete_panel_preset", "Delete panel preset...", "panel preset delete workspace dock", ""),
    ("assign_panel_preset_shortcut", "Assign shortcut to panel preset...", "panel preset shortcut assign use case", ""),
    ("apply_last_panel_preset", "Apply last panel preset", "panel preset last apply workspace", ""),
    ("apply_panel_preset_1", "Apply panel preset slot 1", "panel preset slot 1 apply workspace", ""),
    ("apply_panel_preset_2", "Apply panel preset slot 2", "panel preset slot 2 apply workspace", ""),
    ("apply_panel_preset_3", "Apply panel preset slot 3", "panel preset slot 3 apply workspace", ""),
    ("apply_panel_preset_4", "Apply panel preset slot 4", "panel preset slot 4 apply workspace", ""),
    ("apply_panel_preset_5", "Apply panel preset slot 5", "panel preset slot 5 apply workspace", ""),

    # Tools (top toolbar)
    ("tool_select", "Select tool", "select tool cursor pan", "Ctrl+1"),
    ("tool_hand", "Hand / Pan tool", "hand pan move canvas space photoshop", "H"),
    ("tool_move", "Move tool (drag symbol/vertex)", "move tool cursor drag", "Ctrl+2"),
    ("tool_point", "Point tool", "point tool cursor mark", "Ctrl+3"),
    ("tool_line", "Line tool", "line tool cursor draw", "Ctrl+4"),
    ("tool_insert_vertex", "Insert Vertex tool", "insert vertex polyline segment", "Ctrl+5"),
    ("tool_delete_vertex", "Delete Vertex tool", "delete vertex polyline point", "Ctrl+6"),
    ("tool_text", "Text tool", "text label place write font", "Ctrl+7"),
    ("tool_corridor", "Corridor tool (Road/Stream/Sam)", "road stream sam corridor draw", "Ctrl+8"),

    # Squares / layout
    ("apply_settings", "Apply settings", "settings apply square killa dimensions", "Ctrl+Enter"),
    ("add_square", "Add N squares (row)", "squares row add count", "Ctrl+Shift+A"),
    ("add_one_square", "Add 1 square", "square add single", ""),
    ("add_square_at_position", "Add square at row/col", "square position add", ""),
    ("add_square_left", "Add square left of selected", "square left insert", ""),
    ("add_square_right", "Add square right of selected", "square right insert", ""),
    ("relayout_squares", "Re-layout squares", "squares layout rearrange start position", ""),
    ("remove_square", "Remove square", "square delete remove", "Ctrl+Shift+D"),
    ("clear_squares", "Clear all squares", "squares clear all", ""),
    ("move_square", "Move selected square", "square move row col", "Ctrl+Shift+G"),
    ("apply_square_boundary", "Apply boundary/partial/cut to selected square", "square boundary partial cut north south east west", ""),
    ("clear_square_cut", "Clear square cut", "square cut clear", ""),

    # Display / rulers / guides
    ("toggle_measurements", "Toggle border units (square/killa)", "show hide measurements dimensions border units ruler", "Ctrl+Shift+M"),
    ("toggle_killa_names", "Show/hide killa names", "killa name display toggle", ""),
    ("toggle_rulers", "Rulers / crosshair ON/OFF", "ruler on off show hide crosshair", "Ctrl+R"),
    ("toggle_guides", "Guide lines ON/OFF", "guide lines on off show hide", "Ctrl+G"),
    ("toggle_snap_guides", "Snap to guides ON/OFF", "snap guides toggle", ""),
    ("toggle_snap_enabled", "Snap ON/OFF (toolbar)", "snap point grid snapping enable disable toggle", "Ctrl+Shift+X"),
    ("add_guide", "Add guide (from form)", "guide add orientation position", ""),
    ("add_vertical_guide", "Add vertical guide", "guide vertical ruler add", ""),
    ("add_horizontal_guide", "Add horizontal guide", "guide horizontal ruler add", ""),
    ("remove_selected_guide", "Remove selected guide", "guide delete remove", ""),
    ("clear_guides", "Clear all guides", "guides clear remove all", ""),
    ("focus_ruler_unit", "Focus: Ruler unit (karam/feet/meter)", "ruler unit change scale display", ""),
    ("focus_border_units_scope", "Focus: Border units view (Off/Killa/Square/Map)", "border units ruler karam scope", ""),
    ("focus_guide_orientation", "Focus: Guide orientation", "guide orientation vertical horizontal", ""),
    ("focus_guide_position", "Focus: Guide position (karam)", "guide position karam", ""),
    ("focus_guides_list", "Focus: Guides list", "guides list select", ""),

    # Symbols / lines / snap
    ("add_symbol", "Add symbol/mark", "symbol mark add", "Ctrl+M"),
    ("toggle_point_placement", "Point placement ON/OFF", "point placement exact mark", "Ctrl+P"),
    ("toggle_line_drawing", "Line drawing ON/OFF", "line drawing polyline", "Ctrl+Shift+L"),
    ("finish_line", "Finish line", "finish line drawing save polyline", ""),
    ("cancel_line", "Cancel line", "cancel draft line", ""),
    ("finish_corridor", "Finish corridor", "finish road stream sam drawing", ""),
    ("cancel_corridor", "Cancel corridor", "cancel draft corridor", ""),
    ("apply_corridor_cut", "Apply corridor cut to killas", "apply split killas by corridor remaining karams", ""),
    ("apply_corridor_properties", "Apply corridor properties to selected corridor", "corridor apply type name width color fill update", ""),
    ("toggle_symbol_legend", "Toggle symbol/corridor legend on map", "legend symbols corridors map key", ""),
    ("preview_corridor_impact", "Show corridor remaining karams", "preview remaining karams after corridor split", ""),
    ("add_corridor_killa_step", "Add corridor step from selected killa", "corridor per killa west east north south offset width", ""),
    ("delete_selected_corridor", "Delete selected corridor", "corridor remove delete", ""),
    ("toggle_symbol_move_mode", "Move symbol mode ON/OFF", "move drag symbol line", ""),
    ("remove_selected_symbol", "Remove selected symbol", "symbol remove selected", ""),
    ("delete_selected_symbol", "Delete selected symbol/line", "delete symbol line mark", ""),
    ("clear_all_symbols", "Clear all symbols", "clear symbols marks lines", ""),
    ("move_selected_symbol", "Move selected symbol/line by dx/dy", "move symbol line dx dy offset", ""),
    ("duplicate_selected_symbol", "Duplicate selected symbol/line", "duplicate copy symbol line", ""),
    ("delete_selected_vertex", "Delete selected polyline vertex", "delete vertex line point", ""),
    ("focus_snap_enable", "Focus: Enable snap", "snap setting on off", ""),
    ("focus_snap_step", "Focus: Snap step", "snap setting step karam feet meter", ""),
    ("focus_snap_unit", "Focus: Snap unit", "snap setting unit karam feet meter", ""),
    ("focus_feet_per_karam", "Focus: Feet per karam", "snap setting conversion feet karam", ""),
    ("focus_symbol_size", "Focus: Point symbol size", "symbol setting size karam", ""),
    ("focus_add_count", "Focus: Squares to add", "squares setting row count", ""),
    ("focus_killa_width", "Focus: Killa width", "killa setting width karam", ""),
    ("focus_killa_height", "Focus: Killa height", "killa setting height karam", ""),

    # Text / labels
    ("add_label_at_default", "Add text at left", "text label add place", ""),
    ("apply_selected_label_style", "Apply style to selected text", "text font size color rotation apply", ""),
    ("delete_selected_label", "Delete selected text", "delete text label", ""),
    ("duplicate_selected_label", "Duplicate selected text layer", "duplicate copy text label layer", "Ctrl+Shift+T"),
    ("copy_label_style", "Copy selected text style", "copy text style font paragraph effects", ""),
    ("paste_label_style", "Paste text style to selected label", "paste text style font paragraph effects", ""),
    ("fit_label_frame_to_text", "Fit text frame to text", "fit text frame auto width height", ""),
    ("align_all_labels", "Apply current alignment to all text layers", "text align all labels paragraph", ""),
    ("toggle_selected_label_visible", "Show/hide selected text layer", "text layer visibility toggle", ""),
    ("toggle_selected_label_lock", "Lock/unlock selected text layer", "text layer lock prevent move", ""),
    ("raise_selected_label", "Bring text layer forward", "text layer order raise front", ""),
    ("lower_selected_label", "Send text layer backward", "text layer order lower back", ""),
    ("set_label_position", "Set selected text layer position (X/Y)", "text label position karam", ""),
    ("auto_size_label_frame", "Auto-size selected text frame", "text frame box width height auto", ""),
    ("focus_label_layer_name", "Focus: Text layer name", "text layer name", ""),
    ("focus_label_style", "Focus: Text style (font/character)", "character font style bold italic underline", ""),
    ("focus_label_paragraph", "Focus: Text paragraph (align/leading)", "paragraph alignment justification leading", ""),
    ("focus_label_effects", "Focus: Text effects (outline/shadow/background)", "effects outline shadow background opacity", ""),
    ("focus_label_text", "Focus: Text content", "text label content", ""),
    ("focus_label_font", "Focus: Text font", "text font family", ""),
    ("focus_label_size", "Focus: Text size", "text font size", ""),
    ("focus_label_color", "Focus: Text color", "text color", ""),
    ("focus_label_rotation", "Focus: Text rotation", "text rotation angle", ""),
    ("focus_labels_list", "Focus: Text labels list", "text labels select", ""),

    # Split / killa
    ("split_killa", "Split selected killa", "split killa parts", "Ctrl+K"),
    ("split_killa_by_line", "Split selected killa by drawn line", "split line killa polyline", ""),
    ("merge_killas", "Merge selected killas", "merge killa parts", ""),
    ("rename_killa", "Rename selected killa", "rename killa number", "F2"),
    ("set_killa_name", "Set selected killa name", "killa name set label", ""),
    ("apply_killa_size", "Apply killa size/partial", "killa width height partial", ""),
    ("delete_killa", "Delete selected killa", "delete killa", "Delete"),

    # Export
    ("export_svg", "Export SVG...", "export svg", ""),
    ("export_png", "Export PNG...", "export png", ""),
    ("export_jpg", "Export JPG...", "export jpg", ""),
    ("export_pdf", "Export PDF...", "export pdf", ""),
    ("export_selected_killa_png", "Export selected killa (PNG)...", "export selected killa crop png", ""),
]

DEFAULT_SHORTCUTS: dict[str, str] = {key: default for key, _label, _kw, default in ACTION_SPECS}
ACTION_LABELS: dict[str, str] = {key: label for key, label, _kw, _default in ACTION_SPECS}
ACTION_KEYWORDS: dict[str, str] = {key: f"{label} {kw} {key} {default}" for key, label, kw, default in ACTION_SPECS}

def _settings_config_path() -> Path:
    return Path.home() / ".land_office" / "shajra_settings.json"


def _load_ui_settings() -> dict[str, object]:
    defaults: dict[str, object] = {
        "hover_enabled": True,
        "hover_color": "#E8F0FE",
        "killa_number_size": 7.0,
        "square_number_size": 9.0,
        "numbers_fixed_screen_size": True,
        "hide_empty_killas": False,
        "hide_empty_killas_global": False,
        "square_no_on_each_killa": False,
        "ghost_live_apply": False,
        "panel_presets": {},
        "last_panel_preset": "",
    }
    try:
        path = _settings_config_path()
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if "hover_enabled" in raw:
                    defaults["hover_enabled"] = bool(raw["hover_enabled"])
                if "hover_color" in raw and QColor(str(raw["hover_color"])).isValid():
                    defaults["hover_color"] = str(raw["hover_color"]).upper()
                for key in ("killa_number_size", "square_number_size"):
                    if key in raw:
                        try:
                            val = float(raw[key])
                            if 2.0 <= val <= 48.0:
                                defaults[key] = val
                        except Exception:
                            pass
                for key in ("numbers_fixed_screen_size", "hide_empty_killas", "hide_empty_killas_global", "square_no_on_each_killa", "ghost_live_apply"):
                    if key in raw:
                        defaults[key] = bool(raw[key])
                if isinstance(raw.get("panel_presets"), dict):
                    defaults["panel_presets"] = raw.get("panel_presets")
                if isinstance(raw.get("last_panel_preset"), str):
                    defaults["last_panel_preset"] = raw.get("last_panel_preset")
    except Exception:
        pass
    return defaults


def _save_ui_settings(data: dict[str, object]) -> None:
    path = _settings_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _recent_config_path() -> Path:
    return Path.home() / ".land_office" / "shajra_recent.json"


MAX_RECENT_FILES = 10


def _load_recent_files() -> list[str]:
    """Return saved recent Shajra project paths (newest first)."""
    try:
        path = _recent_config_path()
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [str(item) for item in raw if isinstance(item, str) and item.strip()][:MAX_RECENT_FILES]
    except (OSError, ValueError):
        pass
    return []


def _save_recent_files(paths: list[str]) -> None:
    path = _recent_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(paths[:MAX_RECENT_FILES], ensure_ascii=False, indent=2), encoding="utf-8")


def _remember_recent_file(file_path: str | Path) -> None:
    """Move a successfully opened/saved project to the front of recent files."""
    try:
        resolved = str(Path(file_path).resolve())
    except OSError:
        resolved = str(file_path)
    existing = _load_recent_files()
    key = resolved.lower()
    updated = [resolved] + [p for p in existing if str(Path(p)).lower() != key]
    _save_recent_files(updated[:MAX_RECENT_FILES])


def _clear_recent_files_history() -> None:
    _save_recent_files([])


def _shortcuts_config_path() -> Path:
    return Path.home() / ".land_office" / "shajra_shortcuts.json"


def _load_shortcuts() -> dict[str, str]:
    data = dict(DEFAULT_SHORTCUTS)
    path = _shortcuts_config_path()
    try:
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in data and isinstance(v, str):
                        data[k] = v.strip()
    except Exception:
        pass
    return data


def _save_shortcuts(data: dict[str, str]) -> None:
    path = _shortcuts_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class CommandPaletteDialog(QDialog):
    """Searchable command palette (double Shift or Ctrl+Shift+P)."""

    def __init__(self, commands: list[tuple[str, str, object]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.resize(560, 420)
        self.commands = commands
        layout = QVBoxLayout(self)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search commands/tools/settings... (e.g. snap, split, export)")
        layout.addWidget(self.search)
        self.list = QListWidget(self)
        layout.addWidget(self.list)
        hint = QLabel("Enter or double-click to run. Esc to close.")
        hint.setStyleSheet("color:#666;")
        layout.addWidget(hint)
        self.search.textChanged.connect(self._filter)
        self.list.itemActivated.connect(self._activate)
        self.search.returnPressed.connect(self._run_current)
        self._filter("")

    def _filter(self, text: str) -> None:
        q = (text or "").strip().lower()
        self.list.clear()
        for title, keywords, fn in self.commands:
            if q and q not in f"{title} {keywords}".lower():
                continue
            item = QListWidgetItem(title)
            item.setData(1, fn)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _current(self):
        return self.list.currentItem()

    def _activate(self, item) -> None:
        self._run_item(item)

    def _run_current(self) -> None:
        self._run_item(self._current())

    def _run_item(self, item) -> None:
        if item is None:
            return
        fn = item.data(1)
        self.accept()
        if callable(fn):
            fn()


class MainWindow(QMainWindow):
    """Native top-level window with basic map canvas (Stage 2)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Aks Masavi Shajra")
        self.resize(1200, 800)
        self._project = ShajraProject()
        self._current_path: Path | None = None
        self._undo = UndoRedoStack()
        self._saved_snapshot = self._project_snapshot()
        self.selected_corridor_index: int | None = None

        self.canvas = ShajraCanvasView(self)
        self.canvas.selection_callback = self._on_canvas_select
        self.canvas.context_menu_callback = self._show_canvas_context_menu
        self.canvas.text_callback = self._on_canvas_text
        self.canvas.label_callback = self._on_canvas_label_selected
        self.canvas.guide_drag_start_callback = lambda *_: self._push_undo()
        self.canvas.guide_drag_end_callback = lambda *_: self._refresh_guides_list()
        self.canvas.guide_added_callback = self._on_guide_added_from_ruler
        self.canvas.mouse_move_callback = self._on_canvas_mouse_move
        self.canvas.point_callback = self._on_canvas_point
        self.canvas.line_callback = self._on_canvas_line
        self.canvas.corridor_callback = self._on_corridor_canvas_points
        self.canvas.corridor_selection_callback = self._on_canvas_corridor_selected
        self.canvas.symbol_callback = self._on_canvas_symbol
        self.canvas.symbol_drag_start_callback = self._on_symbol_drag_start
        self.canvas.symbol_drag_end_callback = self._on_symbol_drag_end
        self.canvas.division_drag_callback = self._on_division_drag
        self._shortcuts = _load_shortcuts()
        self._ui_settings = _load_ui_settings()
        self._shortcut_bindings: list[QShortcut] = []
        self._last_shift_press = QElapsedTimer()
        self._last_shift_press.invalidate()
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._build_ui()
        self._install_shortcuts()
        self._new_project()

    def _build_ui(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setObjectName("toolbar_main")
        toolbar.setMovable(True)
        self.addToolBar(toolbar)

        view_toolbar = QToolBar("View")
        view_toolbar.setObjectName("toolbar_view")
        view_toolbar.setMovable(True)
        self.addToolBar(view_toolbar)

        tools_toolbar = QToolBar("Tools")
        tools_toolbar.setObjectName("toolbar_tools")
        tools_toolbar.setMovable(True)
        self.addToolBar(tools_toolbar)

        self.action_new = toolbar.addAction("New")
        self.action_open = toolbar.addAction("Open")
        self.action_save = toolbar.addAction("Save")
        self.action_save_as = toolbar.addAction("Save As")
        toolbar.addSeparator()
        self.action_palette = toolbar.addAction("Command Palette")
        self.action_tool_info = toolbar.addAction("Info")
        self.action_fit = view_toolbar.addAction("Fit View")
        self.action_zoom_in = view_toolbar.addAction("Zoom In")
        self.action_zoom_out = view_toolbar.addAction("Zoom Out")
        self.action_snap = view_toolbar.addAction("Snap")
        self.action_snap.setCheckable(True)
        self.action_snap.setChecked(True)
        self.action_snap.setToolTip("Enable/disable point snapping (grid/guides). Shortcut-friendly: also available in Symbols panel.")

        self.action_new.triggered.connect(self._new_project)
        self.action_open.triggered.connect(self._open_project)
        self.action_save.triggered.connect(self._save_project)
        self.action_save_as.triggered.connect(self._save_project_as)
        self.action_fit.triggered.connect(self.canvas.fit_project)
        self.action_zoom_in.triggered.connect(self.canvas.zoom_in)
        self.action_zoom_in.setToolTip("Zoom in (Ctrl+= / Ctrl++)")
        self.action_zoom_out.triggered.connect(self.canvas.zoom_out)
        self.action_zoom_out.setToolTip("Zoom out (Ctrl+-)")
        self.action_palette.triggered.connect(self._open_command_palette)
        self.action_tool_info.setToolTip("Show info for current tool/control usage")
        self.action_tool_info.triggered.connect(self._show_tool_info)
        self.action_snap.toggled.connect(self._toggle_snap_enabled)

        toolbar.addSeparator()
        toolbar.addWidget(QLabel("Find:"))
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("Square/killa no or name (e.g. 12 or 5/2 or name)")
        self.find_input.setMaximumWidth(260)
        self.find_input.returnPressed.connect(self._find_square_or_killa)
        toolbar.addWidget(self.find_input)
        find_btn = toolbar.addAction("Go")
        find_btn.triggered.connect(self._find_square_or_killa)

        tools_toolbar.addSeparator()
        self._view_toolbar = view_toolbar
        self._tools_toolbar = tools_toolbar
        self._main_toolbar = toolbar
        def _icon(kind: str):
            from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QPolygonF, QFont
            from PySide6.QtCore import QPointF, Qt as _Qt
            pm = QPixmap(24, 24)
            pm.fill(_Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor('#1f2937')); pen.setWidthF(1.8); p.setPen(pen)
            if kind == 'select':
                # arrow cursor
                poly = QPolygonF([QPointF(5,3), QPointF(5,19), QPointF(9.5,14.5), QPointF(13,20), QPointF(15,19), QPointF(11.5,13.5), QPointF(17,13.5)])
                p.setBrush(QColor('#e5e7eb')); p.drawPolygon(poly)
            elif kind == 'move':
                p.drawLine(12,4,12,20); p.drawLine(4,12,20,12)
                for pts in [ [(12,3),(9,6),(15,6)], [(12,21),(9,18),(15,18)], [(3,12),(6,9),(6,15)], [(21,12),(18,9),(18,15)] ]:
                    poly = QPolygonF([QPointF(float(x), float(y)) for (x,y) in pts])
                    p.setBrush(QColor('#1f2937')); p.drawPolygon(poly)
            elif kind == 'insert_vertex':
                p.drawLine(4,16,12,8); p.drawLine(12,8,20,16)
                p.setBrush(QColor('#1f2937'))
                for x,y in [(4,16),(12,8),(20,16)]: p.drawEllipse(QPointF(x,y),1.8,1.8)
                pen2 = QPen(QColor('#16a34a')); pen2.setWidthF(1.8); p.setPen(pen2)
                p.drawLine(18,4,18,10); p.drawLine(15,7,21,7)
            elif kind == 'delete_vertex':
                p.drawLine(4,16,12,8); p.drawLine(12,8,20,16)
                p.setBrush(QColor('#1f2937'))
                for x,y in [(4,16),(12,8),(20,16)]: p.drawEllipse(QPointF(x,y),1.8,1.8)
                pen2 = QPen(QColor('#dc2626')); pen2.setWidthF(1.8); p.setPen(pen2)
                p.drawLine(15,7,21,7)
            elif kind == 'point':
                p.setBrush(QColor('#2563eb')); p.setPen(QPen(QColor('#1d4ed8'),1.2)); p.drawEllipse(QPointF(12,12),4.5,4.5)
            elif kind == 'line':
                p.drawLine(4,18,10,10); p.drawLine(10,10,20,6)
                p.setBrush(QColor('#1f2937'))
                for x,y in [(4,18),(10,10),(20,6)]: p.drawEllipse(QPointF(x,y),1.8,1.8)
            elif kind == 'text':
                p.setFont(QFont('Arial', 12, QFont.Bold))
                p.drawText(QPointF(3, 17), 'T')
            elif kind == 'hand':
                # open-hand pan icon
                p.setBrush(QColor('#e5e7eb'))
                poly = QPolygonF([QPointF(6,13), QPointF(6,9), QPointF(8,9), QPointF(8,11),
                                  QPointF(9,11), QPointF(9,6), QPointF(11,6), QPointF(11,10),
                                  QPointF(12,10), QPointF(12,5), QPointF(14,5), QPointF(14,10),
                                  QPointF(15,10), QPointF(15,7), QPointF(17,7), QPointF(17,14),
                                  QPointF(15,19), QPointF(9,19), QPointF(6,16)])
                p.drawPolygon(poly)
            else:
                p.drawRect(4,4,16,16)
            p.end()
            return QIcon(pm)

        self.tool_select_action = tools_toolbar.addAction(_icon('select'), "Select")
        self.tool_hand_action = tools_toolbar.addAction(_icon('hand'), "Hand")
        self.tool_move_action = tools_toolbar.addAction(_icon('move'), "Move")
        self.tool_insert_vertex_action = tools_toolbar.addAction(_icon('insert_vertex'), "Insert Vertex")
        self.tool_delete_vertex_action = tools_toolbar.addAction(_icon('delete_vertex'), "Delete Vertex")
        self.tool_point_action = tools_toolbar.addAction(_icon('point'), "Point")
        self.tool_line_action = tools_toolbar.addAction(_icon('line'), "Line")
        self.tool_text_action = tools_toolbar.addAction(_icon('text'), "Text")
        self._tool_actions = {
            'select': self.tool_select_action,
            'hand': self.tool_hand_action,
            'move': self.tool_move_action,
            'insert_vertex': self.tool_insert_vertex_action,
            'delete_vertex': self.tool_delete_vertex_action,
            'point': self.tool_point_action,
            'line': self.tool_line_action,
            'text': self.tool_text_action,
        }
        tool_tips = {
            'select': 'Select (V) - pan/select objects',
            'hand': 'Hand / Pan (H) - drag to pan; or hold Space + drag with any tool (Photoshop-style)',
            'move': 'Move (Ctrl+2) - drag selected symbol/vertex',
            'insert_vertex': 'Insert Vertex (Ctrl+5) - click polyline segment to add vertex',
            'delete_vertex': 'Delete Vertex (Ctrl+6) - click polyline vertex to remove',
            'point': 'Point (Ctrl+3) - place point mark',
            'line': 'Line (Ctrl+4) - draw segmented polyline',
            'text': 'Text (Ctrl+7) - click map to place a customizable text label',
            'corridor': 'Corridor (Ctrl+8) - click points for road/stream/sam; right-click or double-click to finish',
        }
        for name, a in self._tool_actions.items():
            a.setCheckable(True)
            a.setToolTip(tool_tips.get(name, name))
            a.setStatusTip(tool_tips.get(name, name))
        self.tool_select_action.setChecked(True)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tools_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        self.tool_select_action.triggered.connect(lambda checked: self._set_active_tool('select'))
        self.tool_hand_action.triggered.connect(lambda checked: self._set_active_tool('hand' if checked else 'select'))
        self.tool_move_action.triggered.connect(lambda checked: self._set_active_tool('move' if checked else 'select'))
        self.tool_insert_vertex_action.triggered.connect(lambda checked: self._set_active_tool('insert_vertex' if checked else 'select'))
        self.tool_delete_vertex_action.triggered.connect(lambda checked: self._set_active_tool('delete_vertex' if checked else 'select'))
        self.tool_point_action.triggered.connect(lambda checked: self._set_active_tool('point' if checked else 'select'))
        self.tool_line_action.triggered.connect(lambda checked: self._set_active_tool('line' if checked else 'select'))
        self.tool_text_action.triggered.connect(lambda checked: self._set_active_tool('text' if checked else 'select'))

        # Standard File menu (toolbar buttons remain as quick shortcuts).
        file_menu = self.menuBar().addMenu("File")
        self.file_new_action = file_menu.addAction(ACTION_LABELS["new_project"])
        self.file_open_action = file_menu.addAction(ACTION_LABELS["open_project"])
        self.file_save_action = file_menu.addAction(ACTION_LABELS["save_project"])
        self.file_save_as_action = file_menu.addAction(ACTION_LABELS["save_project_as"])
        for act, slot, key in (
            (self.file_new_action, self._new_project, "new_project"),
            (self.file_open_action, self._open_project, "open_project"),
            (self.file_save_action, self._save_project, "save_project"),
            (self.file_save_as_action, self._save_project_as, "save_project_as"),
        ):
            act.triggered.connect(slot)
            act.setStatusTip(ACTION_KEYWORDS.get(key, ""))
        file_menu.addSeparator()
        self.recent_files_menu = file_menu.addMenu("Recent Files")
        self.recent_files_menu.aboutToShow.connect(self._refresh_recent_files_menu)
        self.clear_recent_action = file_menu.addAction(ACTION_LABELS["clear_recent_files"])
        self.clear_recent_action.triggered.connect(self._clear_recent_files)
        file_menu.addSeparator()
        self.file_exit_action = file_menu.addAction(ACTION_LABELS["exit_app"])
        self.file_exit_action.triggered.connect(self.close)

        export_menu = self.menuBar().addMenu("Export")
        export_svg = export_menu.addAction("Export SVG...")
        export_png = export_menu.addAction("Export PNG...")
        export_jpg = export_menu.addAction("Export JPG...")
        export_pdf = export_menu.addAction("Export PDF...")
        export_menu.addSeparator()
        export_sel_png = export_menu.addAction("Export selected killa (PNG)...")
        export_svg.triggered.connect(self._export_svg)
        export_png.triggered.connect(self._export_png)
        export_jpg.triggered.connect(self._export_jpg)
        export_pdf.triggered.connect(self._export_pdf)
        export_sel_png.triggered.connect(self._export_selected_killa_png)

        # ---------- helper ----------
        def make_scroll(widget: QWidget, min_width: int = 280) -> QScrollArea:
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setWidget(widget)
            scroll.setMinimumWidth(min_width)
            return scroll

        # ---------- LEFT: Tools dock ----------
        tools_content = QWidget(self)
        tools_layout = QVBoxLayout(tools_content)
        tools_layout.setContentsMargins(8, 8, 8, 8)
        tools_layout.setSpacing(8)

        quick_group = CollapsibleSection("Quick Actions")
        quick_layout = QVBoxLayout()
        for label, fn in [
            ("Add N Squares", self._add_n_squares),
            ("Add 1 Square", self._add_one_square),
            ("Fit View", self.canvas.fit_project),
            ("Undo", self._undo_action),
            ("Redo", self._redo_action),
            ("Export PNG", self._export_png),
            ("Export PDF", self._export_pdf),
        ]:
            b = QPushButton(label)
            b.clicked.connect(fn)
            quick_layout.addWidget(b)
        quick_group.setContentLayout(quick_layout)
        tools_layout.addWidget(quick_group)

        # Squares / placement section (left tool)
        squares_group = CollapsibleSection("Squares / Placement")
        squares_layout = QVBoxLayout()
        sq_form = QFormLayout()
        self.remove_square_input = QLineEdit()
        self.remove_square_input.setPlaceholderText("Square no (blank = last)")
        self.add_count_input = QSpinBox()
        self.add_count_input.setMinimum(1)
        self.add_count_input.setMaximum(100000)
        self.add_count_input.setValue(5)
        self.add_count_input.setToolTip("Number of squares to add in one row (1-100000).")
        self.start_position_input = QComboBox()
        self.start_position_input.addItems(["North-West", "North-East", "Top-Middle"])
        self.add_row_input = QLineEdit("0")
        self.add_col_input = QLineEdit("0")
        sq_form.addRow("Remove square no", self.remove_square_input)
        sq_form.addRow("Squares to add (row)", self.add_count_input)
        sq_form.addRow("Start position", self.start_position_input)
        sq_form.addRow("Add at row", self.add_row_input)
        sq_form.addRow("Add at col", self.add_col_input)
        squares_layout.addLayout(sq_form)
        apply_btn = QPushButton("Apply settings")
        add_square_btn = QPushButton("Add 1 square")
        add_n_btn = QPushButton("Add N squares (row)")
        add_at_btn = QPushButton("Add square at row/col")
        add_left_btn = QPushButton("Add square left of selected")
        add_right_btn = QPushButton("Add square right of selected")
        relayout_btn = QPushButton("Re-layout squares (start position)")
        remove_btn = QPushButton("Remove square")
        clear_btn = QPushButton("Clear squares")
        apply_btn.clicked.connect(self._apply_settings)
        add_square_btn.clicked.connect(self._add_one_square)
        add_n_btn.clicked.connect(self._add_n_squares)
        add_at_btn.clicked.connect(self._add_square_at_position)
        add_left_btn.clicked.connect(lambda: self._add_square_adjacent('left'))
        add_right_btn.clicked.connect(lambda: self._add_square_adjacent('right'))
        relayout_btn.clicked.connect(self._relayout_squares)
        remove_btn.clicked.connect(self._remove_square)
        clear_btn.clicked.connect(self._clear_squares)
        for b in (apply_btn, add_square_btn, add_n_btn, add_at_btn, add_left_btn, add_right_btn, relayout_btn, remove_btn, clear_btn):
            squares_layout.addWidget(b)

        boundary_row = QHBoxLayout()
        self.boundary_n_cb = QCheckBox("N")
        self.boundary_s_cb = QCheckBox("S")
        self.boundary_e_cb = QCheckBox("E")
        self.boundary_w_cb = QCheckBox("W")
        for cb in (self.boundary_n_cb, self.boundary_s_cb, self.boundary_e_cb, self.boundary_w_cb):
            boundary_row.addWidget(cb)
        squares_layout.addWidget(QLabel("Boundary sides (selected square):"))
        squares_layout.addLayout(boundary_row)
        self.square_partial_cb = QCheckBox("Mark selected square as partial")
        squares_layout.addWidget(self.square_partial_cb)
        cut_form = QFormLayout()
        self.cut_side_input = QComboBox()
        self.cut_side_input.addItems(["None", "North", "South", "East", "West"])
        self.cut_distance_input = QLineEdit()
        self.cut_distance_input.setPlaceholderText("Distance from side (karams)")
        cut_form.addRow("Boundary cut side", self.cut_side_input)
        cut_form.addRow("Cut distance", self.cut_distance_input)
        squares_layout.addLayout(cut_form)
        apply_boundary_btn = QPushButton("Apply boundary/partial/cut to selected square")
        apply_boundary_btn.clicked.connect(self._apply_square_boundary)
        clear_cut_btn = QPushButton("Clear square cut")
        clear_cut_btn.clicked.connect(self._clear_square_cut)
        squares_layout.addWidget(apply_boundary_btn)
        squares_layout.addWidget(clear_cut_btn)
        squares_group.setContentLayout(squares_layout)
        tools_layout.addWidget(squares_group)

        # Selection/edit (left tool)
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
        tools_layout.addWidget(edit_group)

        tools_layout.addStretch(1)
        tools_wrap = QWidget(self)
        tools_wrap_l = QVBoxLayout(tools_wrap)
        tools_wrap_l.setContentsMargins(4,4,4,4); tools_wrap_l.setSpacing(4)
        self.tools_search_input = QLineEdit()
        self.tools_search_input.setPlaceholderText("Search tools/sections...")
        self.tools_search_input.textChanged.connect(lambda t: self._filter_dock_sections(self.tools_dock, t))
        tools_wrap_l.addWidget(self.tools_search_input)
        tools_wrap_l.addWidget(make_scroll(tools_content, 300))
        self.tools_dock = QDockWidget("Tools", self)
        self.tools_dock.setObjectName("dock_tools")
        self.tools_dock.setWidget(tools_wrap)
        self.tools_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.tools_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tools_dock)

        # ---------- RIGHT: Properties/Palettes dock ----------
        props_content = QWidget(self)
        props_layout = QVBoxLayout(props_content)
        props_layout.setContentsMargins(8, 8, 8, 8)
        props_layout.setSpacing(8)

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
        props_layout.addWidget(project_group)

        footer_group = CollapsibleSection("Title / Footer")
        footer_form = QFormLayout()
        self.direction_input = QComboBox()
        self.direction_input.addItems(["North", "South", "East", "West"])
        self.prepared_by_input = QLineEdit()
        self.prepared_designation_input = QLineEdit("Patwari")
        self.verified_by_input = QLineEdit()
        self.verified_designation_input = QLineEdit("Qanoongo")
        self.tehsildar_input = QLineEdit()
        footer_form.addRow("Direction (top)", self.direction_input)
        footer_form.addRow("Prepared by", self.prepared_by_input)
        footer_form.addRow("Prepared designation", self.prepared_designation_input)
        footer_form.addRow("Verified by", self.verified_by_input)
        footer_form.addRow("Verified designation", self.verified_designation_input)
        footer_form.addRow("Tehsildar", self.tehsildar_input)
        footer_group.setContentLayout(footer_form)
        props_layout.addWidget(footer_group)

        area_group = CollapsibleSection("Area Totals")
        area_form = QFormLayout()
        self.total_area_input = QLineEdit()
        self.agri_area_input = QLineEdit()
        self.res_area_input = QLineEdit()
        self.ind_area_input = QLineEdit()
        self.river_area_input = QLineEdit()
        self.graveyard_area_input = QLineEdit()
        self.other_area_input = QLineEdit()
        for label, widget in [("Total", self.total_area_input), ("Agricultural", self.agri_area_input), ("Residential", self.res_area_input), ("Industrial", self.ind_area_input), ("Rivers/Streams", self.river_area_input), ("Graveyards", self.graveyard_area_input), ("Other", self.other_area_input)]:
            widget.setPlaceholderText("e.g. 123-4-2 or acres")
            area_form.addRow(label, widget)
        area_group.setContentLayout(area_form)
        props_layout.addWidget(area_group)

        scale_group = CollapsibleSection("Scale / Display")
        scale_form = QFormLayout()
        self.scale_input = QLineEdit("40")
        self.karam_feet_input = QLineEdit("5.5")
        self.square_color_input, square_color_wrap = self._make_color_field("#D32F2F")
        self.killa_color_input, killa_color_wrap = self._make_color_field("#222222")
        self.boundary_color_input, boundary_color_wrap = self._make_color_field("#1565C0")
        self.row_width_input = QSpinBox()
        self.row_width_input.setMinimum(1)
        self.row_width_input.setMaximum(200)
        self.row_width_input.setValue(5)
        self.row_width_input.setToolTip("How many squares per row when adding/re-layout (serpentine).")
        self.measure_unit_input = QComboBox()
        self.measure_unit_input.addItems(["Karams", "Feet"])
        self.measure_unit_input.currentTextChanged.connect(lambda _: self._refresh_canvas())
        self.show_measurements = False
        self.border_scope_input = QComboBox()
        self.border_scope_input.addItems(["Off", "Selected killa", "Selected square", "Complete map"])
        self.border_scope_input.setToolTip("Ruler-style karam graduations along square and killa borders.")
        self.border_scope_input.currentTextChanged.connect(self._on_border_scope_changed)
        self.border_step_input = QSpinBox()
        self.border_step_input.setRange(1, 100)
        self.border_step_input.setValue(5)
        self.border_step_input.setSuffix(" karam")
        self.border_step_input.valueChanged.connect(self._on_border_step_changed)
        self._last_border_scope = "all"
        self.show_killa_names = False
        self.show_killa_names_cb = QCheckBox("Show killa names")
        self.show_killa_names_cb.toggled.connect(self._toggle_killa_names)
        self.show_rulers_cb = QCheckBox("Show rulers / crosshair")
        self.show_rulers_cb.toggled.connect(self._toggle_rulers)
        self.show_guides_cb = QCheckBox("Show guide lines")
        self.show_guides_cb.setChecked(True)
        self.show_guides_cb.toggled.connect(self._toggle_guides)
        self.snap_guides_cb = QCheckBox("Snap to guides")
        self.snap_guides_cb.setChecked(True)
        self.snap_guides_cb.toggled.connect(self._toggle_snap_guides)
        self.ruler_unit_input = QComboBox()
        self.ruler_unit_input.addItems(["karam", "feet", "meter"])
        self.ruler_unit_input.currentTextChanged.connect(self._on_ruler_unit_changed)
        scale_form.addRow("Scale (karams/inch)", self.scale_input)
        scale_form.addRow("Karam (feet)", self.karam_feet_input)
        scale_form.addRow("Square line color", square_color_wrap)
        scale_form.addRow("Killa line color", killa_color_wrap)
        scale_form.addRow("Boundary line color", boundary_color_wrap)
        scale_form.addRow("Squares per row (layout)", self.row_width_input)
        scale_form.addRow("Measurement unit", self.measure_unit_input)
        scale_form.addRow("Border units view", self.border_scope_input)
        scale_form.addRow("Border unit step", self.border_step_input)
        scale_form.addRow("", self.show_killa_names_cb)
        scale_form.addRow("", self.show_rulers_cb)
        scale_form.addRow("", self.show_guides_cb)
        scale_form.addRow("", self.snap_guides_cb)
        scale_form.addRow("Ruler unit", self.ruler_unit_input)
        self.guide_orientation_input = QComboBox()
        self.guide_orientation_input.addItems(["Vertical (X)", "Horizontal (Y)"])
        self.guide_position_input = QLineEdit("0")
        guide_form = QFormLayout()
        guide_form.addRow("Guide orientation", self.guide_orientation_input)
        guide_form.addRow("Guide position (karam)", self.guide_position_input)
        scale_form.addRow(guide_form)
        add_guide_btn = QPushButton("Add guide")
        remove_guide_btn = QPushButton("Remove selected guide")
        clear_guides_btn = QPushButton("Clear guides")
        add_guide_btn.clicked.connect(self._add_guide_from_form)
        remove_guide_btn.clicked.connect(self._remove_selected_guide)
        clear_guides_btn.clicked.connect(self._clear_guides)
        guide_btns = QHBoxLayout()
        for b in (add_guide_btn, remove_guide_btn, clear_guides_btn):
            guide_btns.addWidget(b)
        guide_btn_wrap = QWidget(); guide_btn_wrap.setLayout(guide_btns)
        scale_form.addRow(guide_btn_wrap)
        self.guides_list = QComboBox()
        self.guides_list.setPlaceholderText("No guides yet")
        self.guides_list.currentIndexChanged.connect(self._on_guides_list_selected)
        scale_form.addRow("Guides", self.guides_list)
        scale_group.setContentLayout(scale_form)
        props_layout.addWidget(scale_group)

        # ---------- Map Layers (overlays + optional base map) ----------
        layers_group = CollapsibleSection("Map Layers")
        layers_layout = QVBoxLayout()
        layers_help = QLabel("Layers control visibility/lock/opacity of symbols, corridors, labels and guides. 'Apply to base' also affects squares/killas/base grid.")
        layers_help.setWordWrap(True)
        layers_help.setStyleSheet("color:#555; font-size:11px;")
        layers_layout.addWidget(layers_help)
        self.layers_list = QListWidget()
        self.layers_list.setMaximumHeight(140)
        self.layers_list.currentRowChanged.connect(self._on_layer_selected)
        layers_layout.addWidget(self.layers_list)
        layer_btns = QHBoxLayout()
        add_layer_btn = QPushButton("Add")
        rename_layer_btn = QPushButton("Rename")
        del_layer_btn = QPushButton("Delete")
        add_layer_btn.clicked.connect(self._add_map_layer)
        rename_layer_btn.clicked.connect(self._rename_map_layer)
        del_layer_btn.clicked.connect(self._delete_map_layer)
        for b in (add_layer_btn, rename_layer_btn, del_layer_btn):
            layer_btns.addWidget(b)
        layer_btn_wrap = QWidget(); layer_btn_wrap.setLayout(layer_btns)
        layers_layout.addWidget(layer_btn_wrap)
        layer_opts = QHBoxLayout()
        self.layer_visible_cb = QCheckBox("Visible")
        self.layer_locked_cb = QCheckBox("Lock")
        self.layer_apply_base_cb = QCheckBox("Apply to base")
        self.layer_visible_cb.toggled.connect(self._apply_layer_fields)
        self.layer_locked_cb.toggled.connect(self._apply_layer_fields)
        self.layer_apply_base_cb.toggled.connect(self._apply_layer_fields)
        for w in (self.layer_visible_cb, self.layer_locked_cb, self.layer_apply_base_cb):
            layer_opts.addWidget(w)
        layer_opts_wrap = QWidget(); layer_opts_wrap.setLayout(layer_opts)
        layers_layout.addWidget(layer_opts_wrap)
        layer_op_row = QHBoxLayout()
        layer_op_row.addWidget(QLabel("Opacity %"))
        self.layer_opacity_spin = QSpinBox()
        self.layer_opacity_spin.setRange(0, 100)
        self.layer_opacity_spin.setValue(100)
        self.layer_opacity_spin.valueChanged.connect(self._apply_layer_fields)
        layer_op_row.addWidget(self.layer_opacity_spin)
        self.layer_active_btn = QPushButton("Set active")
        self.layer_active_btn.clicked.connect(self._set_active_layer)
        layer_op_row.addWidget(self.layer_active_btn)
        layer_op_wrap = QWidget(); layer_op_wrap.setLayout(layer_op_row)
        layers_layout.addWidget(layer_op_wrap)
        self.layer_status_label = QLabel("Active layer: (default)")
        self.layer_status_label.setWordWrap(True)
        layers_layout.addWidget(self.layer_status_label)
        layers_group.setContentLayout(layers_layout)
        props_layout.addWidget(layers_group)

        # ---------- Ghost Map / Offset Copy ----------
        ghost_group = CollapsibleSection("Ghost Map / Offset Copy")
        ghost_layout = QVBoxLayout()
        ghost_help = QLabel("Create dotted ghost copies (whole map / square / killa / corridor / symbol) or an offset drawing target. Direction uses N/S/E/W + distance.")
        ghost_help.setWordWrap(True)
        ghost_help.setStyleSheet("color:#555; font-size:11px;")
        ghost_layout.addWidget(ghost_help)
        ghost_form = QFormLayout()
        self.ghost_name_input = QLineEdit()
        self.ghost_name_input.setPlaceholderText("e.g. Ghost road")
        self.ghost_source_combo = QComboBox()
        self.ghost_source_combo.addItems(["Whole map", "Selected square", "Selected killa", "Selected corridor", "Selected symbol", "Offset drawing layer (new objects)"])
        self.ghost_source_combo.currentIndexChanged.connect(self._on_ghost_source_changed)
        self.ghost_corridor_list = QListWidget()
        self.ghost_corridor_list.setMaximumHeight(110)
        self.ghost_corridor_list.setToolTip("All drawn corridors: select one to highlight it and use as the ghost source.")
        self.ghost_corridor_list.currentRowChanged.connect(self._on_ghost_corridor_selected)
        self.ghost_corridor_list_label = QLabel("Drawn corridors (select to highlight):")
        self.ghost_corridor_list_label.setStyleSheet("color:#555; font-size:11px;")
        self.ghost_corridor_list_label.setVisible(False)
        self.ghost_corridor_list.setVisible(False)
        ghost_layout.addWidget(self.ghost_corridor_list_label)
        ghost_layout.addWidget(self.ghost_corridor_list)
        self.ghost_direction_combo = QComboBox(); self.ghost_direction_combo.addItems(["E", "W", "N", "S"])
        self.ghost_distance_input = QLineEdit("0")
        self.ghost_unit_combo = QComboBox(); self.ghost_unit_combo.addItems(["karam", "foot", "meter"])
        self.ghost_color_input, ghost_color_wrap = self._make_color_field("#6B7280")
        self.ghost_opacity_spin = QSpinBox(); self.ghost_opacity_spin.setRange(0, 100); self.ghost_opacity_spin.setValue(45); self.ghost_opacity_spin.setSuffix("%")
        self.ghost_line_style_combo = QComboBox(); self.ghost_line_style_combo.addItems(["Dotted", "Dashed", "Solid"])
        self.ghost_dotted_cb = QCheckBox("Dotted lines (legacy toggle)"); self.ghost_dotted_cb.setChecked(True)
        self.ghost_dotted_cb.setToolTip("Kept for compatibility; Line style controls the actual style.")
        self.ghost_label_cb = QCheckBox("Show distance/details label"); self.ghost_label_cb.setChecked(True)
        self.ghost_label_text_input = QLineEdit(); self.ghost_label_text_input.setPlaceholderText("Custom label text (blank = name + distance)")
        self.ghost_label_pos_combo = QComboBox(); self.ghost_label_pos_combo.addItems(["Top", "Bottom", "Left", "Right", "Center", "Start", "End"])
        ghost_form.addRow("Name", self.ghost_name_input)
        ghost_form.addRow("Source", self.ghost_source_combo)
        ghost_form.addRow("Direction", self.ghost_direction_combo)
        ghost_form.addRow("Distance", self.ghost_distance_input)
        ghost_form.addRow("Unit", self.ghost_unit_combo)
        ghost_form.addRow("Color", ghost_color_wrap)
        ghost_form.addRow("Opacity", self.ghost_opacity_spin)
        ghost_form.addRow("Line style", self.ghost_line_style_combo)
        ghost_form.addRow("Label text", self.ghost_label_text_input)
        ghost_form.addRow("Label position", self.ghost_label_pos_combo)
        ghost_form.addRow(self.ghost_dotted_cb)
        ghost_form.addRow(self.ghost_label_cb)
        self.ghost_live_apply_cb = QCheckBox("Live update selected ghost (optional)")
        self.ghost_live_apply_cb.setChecked(bool((getattr(self, '_ui_settings', {}) or {}).get('ghost_live_apply', False)))
        self.ghost_live_apply_cb.setToolTip("When checked, changing ghost properties updates the selected ghost on the map immediately.")
        self.ghost_live_apply_cb.toggled.connect(self._on_ghost_live_apply_toggled)
        ghost_form.addRow(self.ghost_live_apply_cb)
        ghost_form_wrap = QWidget(); ghost_form_wrap.setLayout(ghost_form)
        ghost_layout.addWidget(ghost_form_wrap)
        ghost_btns = QHBoxLayout()
        add_ghost_btn = QPushButton("Add ghost")
        apply_ghost_btn = QPushButton("Apply to selected")
        del_ghost_btn = QPushButton("Delete")
        target_ghost_btn = QPushButton("Use as draw offset")
        clear_target_btn = QPushButton("Clear draw offset")
        add_ghost_btn.clicked.connect(self._add_ghost_overlay)
        apply_ghost_btn.clicked.connect(self._apply_ghost_overlay_changes)
        del_ghost_btn.clicked.connect(self._delete_ghost_overlay)
        target_ghost_btn.clicked.connect(self._set_ghost_draw_target)
        clear_target_btn.clicked.connect(self._clear_ghost_draw_target)
        for b in (add_ghost_btn, apply_ghost_btn, del_ghost_btn, target_ghost_btn, clear_target_btn):
            ghost_btns.addWidget(b)
        ghost_btn_wrap = QWidget(); ghost_btn_wrap.setLayout(ghost_btns)
        ghost_layout.addWidget(ghost_btn_wrap)
        self.ghost_list = QListWidget(); self.ghost_list.setMaximumHeight(120)
        self.ghost_list.currentItemChanged.connect(self._on_ghost_selected)
        ghost_layout.addWidget(self.ghost_list)
        # Live-apply wiring (optional).
        for w in (self.ghost_name_input, self.ghost_distance_input, self.ghost_label_text_input):
            w.editingFinished.connect(self._ghost_live_apply_selected)
        for w in (self.ghost_direction_combo, self.ghost_unit_combo, self.ghost_line_style_combo, self.ghost_label_pos_combo):
            w.currentIndexChanged.connect(self._ghost_live_apply_selected)
        for w in (self.ghost_dotted_cb, self.ghost_label_cb):
            w.toggled.connect(self._ghost_live_apply_selected)
        self.ghost_opacity_spin.valueChanged.connect(self._ghost_live_apply_selected)
        self.ghost_color_input.editingFinished.connect(self._ghost_live_apply_selected)
        ghost_group.setContentLayout(ghost_layout)
        props_layout.addWidget(ghost_group)

        # ---------- Khewat / Wanda (Before-After) ----------
        division_group = CollapsibleSection("Khewat / Wanda (Before-After)")
        division_layout = QVBoxLayout()
        division_help = QLabel(
            "Load previous/current state from a saved khewat (Alif/Bay/Jeem) or an "
            "exact Jeem-kind Excel workbook, then draw before/after division with "
            "Wanda no. and new killa numbers on the map."
        )
        division_help.setWordWrap(True)
        division_help.setStyleSheet("color:#555; font-size:11px;")
        division_layout.addWidget(division_help)
        division_source_row = QHBoxLayout()
        self.division_source_combo = QComboBox()
        self.division_source_combo.addItems(["Saved khewat (Alif/Bay/Jeem)", "Jeem Excel upload"])
        division_source_row.addWidget(self.division_source_combo)
        division_layout.addLayout(division_source_row)
        self.division_saved_widget = QWidget()
        saved_layout = QVBoxLayout()
        load_khewats_btn = QPushButton("Load saved khewats / mauzas")
        load_khewats_btn.clicked.connect(self._load_saved_khewats)
        saved_layout.addWidget(load_khewats_btn)
        self.jeem_mauza_combo = QComboBox()
        self.jeem_mauza_combo.addItem("All mauzas", "")
        self.jeem_mauza_combo.currentIndexChanged.connect(self._refresh_saved_khewat_list)
        saved_layout.addWidget(QLabel("Mauza:"))
        saved_layout.addWidget(self.jeem_mauza_combo)
        self.jeem_khewat_search_input = QLineEdit()
        self.jeem_khewat_search_input.setPlaceholderText("Search khewat / mauza...")
        self.jeem_khewat_search_input.textChanged.connect(self._refresh_saved_khewat_list)
        saved_layout.addWidget(self.jeem_khewat_search_input)
        self.jeem_saved_khewat_list = QListWidget()
        self.jeem_saved_khewat_list.setMaximumHeight(140)
        self.jeem_saved_khewat_list.currentRowChanged.connect(lambda _r: self._load_selected_saved_khewat())
        saved_layout.addWidget(QLabel("Saved khewats (select to load):"))
        saved_layout.addWidget(self.jeem_saved_khewat_list)
        # Compatibility aliases for existing code/tests.
        self.jeem_khewat_no_input = self.jeem_khewat_search_input
        self.jeem_mauza_input = self.jeem_khewat_search_input
        self.jeem_saved_khewat_combo = self.jeem_mauza_combo
        self._saved_khewat_records: list[dict] = []
        self.division_saved_widget.setLayout(saved_layout)
        division_layout.addWidget(self.division_saved_widget)
        self.division_excel_widget = QWidget()
        excel_layout = QVBoxLayout()
        upload_jeem_btn = QPushButton("Upload Jeem Excel...")
        upload_jeem_btn.clicked.connect(self._import_jeem_excel)
        excel_layout.addWidget(upload_jeem_btn)
        self.division_excel_widget.setLayout(excel_layout)
        self.division_excel_widget.setVisible(False)
        division_layout.addWidget(self.division_excel_widget)
        self.division_source_combo.currentIndexChanged.connect(self._on_division_source_changed)
        self.division_preview_label = QLabel("No source loaded.")
        self.division_preview_label.setWordWrap(True)
        self.division_preview_label.setStyleSheet("color:#555; font-size:11px;")
        division_layout.addWidget(self.division_preview_label)
        division_name_row = QHBoxLayout()
        self.division_name_input = QLineEdit()
        self.division_name_input.setPlaceholderText("Division name (optional)")
        add_division_btn = QPushButton("Add to map")
        add_division_btn.clicked.connect(self._add_khewat_division)
        division_name_row.addWidget(self.division_name_input)
        division_name_row.addWidget(add_division_btn)
        division_layout.addLayout(division_name_row)
        division_opts_row = QHBoxLayout()
        self.division_show_before_cb = QCheckBox("Show before")
        self.division_show_before_cb.setChecked(True)
        self.division_show_after_cb = QCheckBox("Show after")
        self.division_show_after_cb.setChecked(True)
        del_division_btn = QPushButton("Delete selected")
        del_division_btn.clicked.connect(self._delete_khewat_division)
        division_opts_row.addWidget(self.division_show_before_cb)
        division_opts_row.addWidget(self.division_show_after_cb)
        division_opts_row.addWidget(del_division_btn)
        division_layout.addLayout(division_opts_row)
        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("Schematic X"))
        self.division_offset_x_input = QDoubleSpinBox()
        self.division_offset_x_input.setRange(-50000, 50000)
        self.division_offset_x_input.setDecimals(1)
        self.division_offset_x_input.setSingleStep(5.0)
        self.division_offset_x_input.setSuffix(" k")
        pos_row.addWidget(self.division_offset_x_input)
        pos_row.addWidget(QLabel("Y"))
        self.division_offset_y_input = QDoubleSpinBox()
        self.division_offset_y_input.setRange(-50000, 50000)
        self.division_offset_y_input.setDecimals(1)
        self.division_offset_y_input.setSingleStep(5.0)
        self.division_offset_y_input.setSuffix(" k")
        pos_row.addWidget(self.division_offset_y_input)
        apply_div_pos_btn = QPushButton("Apply position")
        apply_div_pos_btn.clicked.connect(self._apply_division_position)
        pos_row.addWidget(apply_div_pos_btn)
        division_layout.addLayout(pos_row)
        self.divisions_list = QListWidget()
        self.divisions_list.setMaximumHeight(110)
        self.divisions_list.currentRowChanged.connect(self._on_division_toggle_or_select)
        self.divisions_list.itemChanged.connect(self._on_division_visibility_changed)
        self.division_show_before_cb.toggled.connect(self._on_division_before_toggled)
        self.division_show_after_cb.toggled.connect(self._on_division_after_toggled)
        self.jeem_saved_khewat_combo.currentIndexChanged.connect(lambda _i: self._load_selected_saved_khewat())
        division_layout.addWidget(self.divisions_list)

        # Stage 4: Wanda division on a selected killa (after khewat import)
        wanda_split_label = QLabel("Wanda division on selected killa (select a division + a killa on map):")
        wanda_split_label.setWordWrap(True)
        wanda_split_label.setStyleSheet("color:#555; font-size:11px; margin-top:4px;")
        division_layout.addWidget(wanda_split_label)
        ws_form = QFormLayout()
        self.div_wanda_no_input = QLineEdit()
        self.div_wanda_no_input.setPlaceholderText("e.g. 1")
        self.div_wanda_name_input = QLineEdit()
        self.div_wanda_name_input.setPlaceholderText("Optional Wanda name")
        self.div_part1_input = QLineEdit()
        self.div_part1_input.setPlaceholderText("Part 1 killa no (auto)")
        self.div_part2_input = QLineEdit()
        self.div_part2_input.setPlaceholderText("Part 2 killa no (auto)")
        self.div_split_direction_input = QComboBox()
        self.div_split_direction_input.addItems(["Vertical (E-W split)", "Horizontal (N-S split)"])
        self.div_split_from_input = QComboBox()
        self.div_split_from_input.addItems(["West", "East", "North", "South"])
        self.div_split_distance_input = QLineEdit()
        self.div_split_distance_input.setPlaceholderText("Distance in karams from selected side (E/W/N/S)")
        ws_form.addRow("Wanda no", self.div_wanda_no_input)
        ws_form.addRow("Wanda name", self.div_wanda_name_input)
        ws_form.addRow("Part 1 no", self.div_part1_input)
        ws_form.addRow("Part 2 no", self.div_part2_input)
        ws_form.addRow("Direction", self.div_split_direction_input)
        ws_form.addRow("From side (E/W/N/S)", self.div_split_from_input)
        ws_form.addRow("Distance (karam)", self.div_split_distance_input)
        division_layout.addLayout(ws_form)
        ws_btn_row = QHBoxLayout()
        div_by_dist_btn = QPushButton("Divide by E/W/N/S value")
        div_by_dist_btn.setToolTip("Split selected killa at distance from the chosen E/W/N/S side and record Wanda parts in the selected division.")
        div_by_dist_btn.clicked.connect(self._divide_selected_killa_for_wanda_by_distance)
        div_by_line_btn = QPushButton("Divide by drawn line")
        div_by_line_btn.setToolTip("Split selected killa by the selected/drawn polyline and record Wanda parts in the selected division.")
        div_by_line_btn.clicked.connect(self._divide_selected_killa_for_wanda_by_line)
        ws_btn_row.addWidget(div_by_dist_btn)
        ws_btn_row.addWidget(div_by_line_btn)
        division_layout.addLayout(ws_btn_row)
        division_group.setContentLayout(division_layout)
        props_layout.addWidget(division_group)

        symbols_group = CollapsibleSection("Symbols / Village Marks")
        symbols_layout = QVBoxLayout()
        sym_form = QFormLayout()
        self.symbol_type_input = QComboBox()
        self.symbol_type_input.addItems(["Road", "Residential", "River", "Stream", "Graveyard", "Furl", "Drainage", "Bemean/Sam", "Other"])
        self.symbol_shape_input = QComboBox()
        self.symbol_shape_input.addItems(["Auto (by type)", "Rectangle", "Circle", "Triangle", "Diamond", "Cross", "Line", "Star", "Polyline"])
        self.symbol_label_input = QLineEdit()
        self.symbol_khasra_input = QLineEdit()
        self.symbol_square_input = QLineEdit()
        self.symbol_killa_input = QLineEdit()
        self.symbol_color_input, symbol_color_wrap = self._make_color_field("#333333")
        self.snap_enabled_input = QCheckBox("Enable snap")
        self.snap_enabled_input.setChecked(True)
        self.snap_enabled_input.toggled.connect(lambda _v: self._on_snap_changed())
        self.snap_step_input = QLineEdit("1")
        self.snap_step_input.setPlaceholderText("e.g. 1")
        self.snap_step_input.editingFinished.connect(self._on_snap_changed)
        self.snap_step_input.textChanged.connect(lambda _v: self._on_snap_changed())
        self.snap_unit_input = QComboBox()
        self.snap_unit_input.addItems(["Karam", "Foot", "Meter"])
        self.snap_unit_input.currentTextChanged.connect(self._on_snap_changed)
        self.feet_per_karam_input = QLineEdit("5.5")
        self.feet_per_karam_input.setPlaceholderText("5.5")
        self.feet_per_karam_input.setToolTip("Conversion factor used when snapping in Foot/Meter. Default 5.5 ft per karam (adjust if your local convention differs).")
        self.feet_per_karam_input.editingFinished.connect(self._on_snap_changed)
        self.feet_per_karam_input.textChanged.connect(lambda _v: self._on_snap_changed())
        snap_row = QHBoxLayout()
        snap_row.addWidget(self.snap_enabled_input)
        snap_row.addWidget(QLabel("Step"))
        snap_row.addWidget(self.snap_step_input)
        snap_row.addWidget(self.snap_unit_input)
        snap_wrap = QWidget(); snap_wrap.setLayout(snap_row)
        self.symbol_size_input = QLineEdit("20")
        sym_form.addRow(self._label_with_info("Type", "Symbol type", "Kind of village mark.\nExample: Road, River, Graveyard."), self.symbol_type_input)
        sym_form.addRow(self._label_with_info("Shape", "Symbol shape", "Visual shape for symbol.\nExample: Rectangle for building, Polyline for road line."), self.symbol_shape_input)
        sym_form.addRow(self._label_with_info("Label", "Symbol label", "Name shown on map.\nExample: 'Main Road'."), self.symbol_label_input)
        sym_form.addRow(self._label_with_info("Khasra no", "Khasra number", "Optional khasra/reference number.\nExample: 12/3."), self.symbol_khasra_input)
        sym_form.addRow(self._label_with_info("Square no (optional)", "Square number", "Fallback square for symbol placement.\nExample: 5."), self.symbol_square_input)
        sym_form.addRow(self._label_with_info("Killa no (optional)", "Killa number", "Fallback killa for symbol placement.\nExample: 12."), self.symbol_killa_input)
        sym_form.addRow(self._label_with_info("Color", "Symbol color", "Symbol display color.\nExample: blue for river."), symbol_color_wrap)
        sym_form.addRow(self._label_with_info("Snap", "Snap", "Enable snap and set step/unit for precise placement.\nExample: 1 Karam snap."), snap_wrap)
        sym_form.addRow(self._label_with_info("Feet per karam (for Foot/Meter snap)", "Feet per karam", "Conversion used for Foot/Meter snap.\nExample: 5.5 ft per karam."), self.feet_per_karam_input)
        sym_form.addRow(self._label_with_info("Point symbol size (karams)", "Point symbol size", "Size of point symbols in karams.\nExample: 20."), self.symbol_size_input)
        symbols_layout.addLayout(sym_form)
        self._on_snap_changed()  # sync canvas + toolbar snap state with defaults
        hint = QLabel(
            "Tip: select killa(s) on canvas (Ctrl+click for multiple). Add uses selected killa(s); "
            "manual square/killa is fallback. For exact marks, enable point placement and click the map."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#555;")
        symbols_layout.addWidget(hint)
        self.point_placement_btn = QPushButton("Point placement: OFF")
        self.point_placement_btn.setCheckable(True)
        self.point_placement_btn.setToolTip("When ON, click the canvas to add a mark at the exact snapped karam point.")
        self.point_placement_btn.toggled.connect(self._toggle_point_placement)
        symbols_layout.addWidget(self._wrap_with_info(self.point_placement_btn, "Point placement", "Toggle exact point placement. When ON, click map to place mark at snapped point.\nExample: place a well at exact location."))

        line_row = QHBoxLayout()
        self.line_draw_btn = QPushButton("Line drawing: OFF")
        self.line_draw_btn.setCheckable(True)
        self.line_draw_btn.setToolTip("When ON, left-click to add points, right-click or Finish to save segmented line.")
        self.line_draw_btn.toggled.connect(self._toggle_line_drawing)
        self.finish_line_btn = QPushButton("Finish line")
        self.finish_line_btn.clicked.connect(self._finish_line_drawing)
        self.cancel_line_btn = QPushButton("Cancel line")
        self.cancel_line_btn.clicked.connect(self._cancel_line_drawing)
        line_row.addWidget(self.line_draw_btn)
        line_row.addWidget(self.finish_line_btn)
        line_row.addWidget(self.cancel_line_btn)
        line_wrap = QWidget(); line_wrap.setLayout(line_row)
        symbols_layout.addWidget(self._wrap_with_info(line_wrap, "Line drawing", "Draw segmented line symbol. Click points, then Finish.\nExample: draw a stream path."))
        add_sym_btn = QPushButton("Add symbol/mark")
        remove_sym_btn = QPushButton("Remove selected symbol")
        add_sym_btn.setToolTip("Add symbol using current form/selection. Example: add Road mark to selected killa.")
        remove_sym_btn.setToolTip("Remove selected symbol from list/map.")
        add_sym_btn.clicked.connect(self._add_symbol)
        remove_sym_btn.clicked.connect(self._remove_selected_symbol)
        symbols_layout.addWidget(add_sym_btn)
        symbols_layout.addWidget(remove_sym_btn)
        self.symbols_list = QComboBox()
        self.symbols_list.setPlaceholderText("No symbols yet")
        self.symbols_list.currentIndexChanged.connect(self._on_symbol_selected)
        symbols_layout.addWidget(self.symbols_list)
        sym_btn_row = QHBoxLayout()
        del_sym_btn = QPushButton("Delete selected symbol")
        del_sym_btn.clicked.connect(self._delete_selected_symbol)
        clear_sym_btn = QPushButton("Clear all symbols")
        clear_sym_btn.clicked.connect(self._clear_all_symbols)
        sym_btn_row.addWidget(del_sym_btn)
        sym_btn_row.addWidget(clear_sym_btn)
        sym_btn_wrap = QWidget(); sym_btn_wrap.setLayout(sym_btn_row)
        symbols_layout.addWidget(sym_btn_wrap)

        move_sym_row = QHBoxLayout()
        self.move_symbol_dx_input = QLineEdit("0")
        self.move_symbol_dy_input = QLineEdit("0")
        move_sym_btn = QPushButton("Move selected symbol/line")
        dup_sym_btn = QPushButton("Duplicate selected symbol")
        move_sym_btn.clicked.connect(self._move_selected_symbol)
        dup_sym_btn.clicked.connect(self._duplicate_selected_symbol)
        move_sym_row.addWidget(QLabel("dx"))
        move_sym_row.addWidget(self.move_symbol_dx_input)
        move_sym_row.addWidget(QLabel("dy"))
        move_sym_row.addWidget(self.move_symbol_dy_input)
        move_sym_row.addWidget(move_sym_btn)
        move_sym_row.addWidget(dup_sym_btn)
        move_sym_wrap = QWidget(); move_sym_wrap.setLayout(move_sym_row)
        symbols_layout.addWidget(move_sym_wrap)
        self.move_symbol_mode_btn = QPushButton("Move symbol mode: OFF")
        self.move_symbol_mode_btn.setCheckable(True)
        self.move_symbol_mode_btn.setToolTip("When ON, drag a selected point/line symbol (or a polyline vertex) on the canvas to move it.")
        self.move_symbol_mode_btn.toggled.connect(self._toggle_symbol_move_mode)
        symbols_layout.addWidget(self.move_symbol_mode_btn)

        del_vertex_btn = QPushButton("Delete selected polyline vertex")
        del_vertex_btn.clicked.connect(self._delete_selected_vertex)
        symbols_layout.addWidget(del_vertex_btn)
        symbols_group.setContentLayout(symbols_layout)
        props_layout.addWidget(symbols_group)

        # ---------- Corridor / Road / Stream / Sam section ----------
        corridor_group = CollapsibleSection("Corridor / Road / Stream / Sam")
        c_layout = QVBoxLayout()
        c_form = QFormLayout()
        self.corridor_storage_input = QComboBox()
        self.corridor_storage_input.addItems(["Corridor list", "Village symbol (polyline)"])
        self.corridor_storage_input.setToolTip("Choose storage for new corridors; changing it converts the selected corridor.")
        self.corridor_storage_input.currentIndexChanged.connect(self._on_corridor_storage_changed)
        self.corridor_input_mode_input = QComboBox()
        self.corridor_input_mode_input.addItems(["Click polyline on map", "Per-killa entry"])
        self.corridor_input_mode_input.setToolTip("Switch between click-polyline and per-killa entry at any time.")
        self.corridor_type_input = QComboBox()
        self.corridor_type_input.addItems(["Road", "Stream", "Sam", "Drainage", "Other"])
        self.corridor_name_input = QLineEdit()
        self.corridor_name_input.setPlaceholderText("e.g. Sambar Road / Wanhar Stream")
        self.corridor_number_input = QLineEdit()
        self.corridor_number_input.setPlaceholderText("Unique number (auto if blank)")
        self.corridor_width_input = QLineEdit("10")
        self.corridor_width_input.setToolTip("Constant corridor width in karams. Use per-point override below to expand/shrink.")
        self.corridor_point_width_input = QLineEdit()
        self.corridor_point_width_input.setPlaceholderText("Blank = constant width")
        self.corridor_point_width_input.setToolTip("Optional width override (karam) applied to the next clicked point / per-killa step.")
        self.corridor_color_input, corridor_color_wrap = self._make_color_field("#7C5A2B")
        self.corridor_fill_checkbox = QCheckBox("Fill corridor strip (uncheck for outline only)")
        self.corridor_fill_checkbox.setChecked(True)
        self.corridor_fill_checkbox.setToolTip("When unchecked, corridor is drawn as edges/centerline only with no fill color.")
        self.corridor_label_interval_input = QLineEdit("100")
        self.corridor_label_interval_input.setToolTip("Repeat name + number label every N karams; editing it updates the selected corridor immediately.")
        self.corridor_label_interval_input.editingFinished.connect(self._update_selected_corridor_label_interval)
        c_form.addRow(self._label_with_info("Storage", "Corridor storage", "Where the corridor is saved.\nExample: 'Corridor list' for dedicated corridors, or 'Village symbol (polyline)' for legacy/symbol storage."), self.corridor_storage_input)
        c_form.addRow(self._label_with_info("Input method", "Corridor input method", "How you enter points.\nExample: 'Click polyline on map' to click points, or 'Per-killa entry' to calculate points from killa side/edges."), self.corridor_input_mode_input)
        c_form.addRow(self._label_with_info("Type", "Corridor type", "Kind of corridor.\nExample: Road, Stream, Sam, Drainage."), self.corridor_type_input)
        c_form.addRow(self._label_with_info("Name", "Corridor name", "Name shown on map labels.\nExample: 'Sambar Road'."), self.corridor_name_input)
        c_form.addRow(self._label_with_info("Unique number", "Corridor number", "Unique ID/number for this corridor.\nExample: R-1. Leave blank to auto-generate."), self.corridor_number_input)
        c_form.addRow(self._label_with_info("Width (karam)", "Corridor width", "Default corridor width in karams.\nExample: 10 means total width is 10 karams."), self.corridor_width_input)
        c_form.addRow(self._label_with_info("Next point width", "Next point width override", "Optional width for the next point only (karams). Blank uses default width.\nExample: 12 makes next point wider."), self.corridor_point_width_input)
        c_form.addRow(self._label_with_info("Color", "Corridor color", "Display color for corridor strip/line.\nExample: brown for road."), corridor_color_wrap)
        c_form.addRow(self._label_with_info("Fill", "Corridor fill", "Fill the corridor strip with color.\nUncheck to draw only lines/edges (no fill)."), self.corridor_fill_checkbox)
        c_form.addRow(self._label_with_info("Label every (karam)", "Label interval", "Repeat name+number along corridor every N karams.\nExample: 100 places labels every 100 karams."), self.corridor_label_interval_input)
        self.corridor_area_unit_input = QComboBox()
        self.corridor_area_unit_input.addItems(["K-M-F", "Square Karams", "Kanal-Marla-Sarsai", "Acres"])
        self.corridor_area_unit_input.setToolTip("Unit used for corridor area display on map and in impact text.")
        self.corridor_area_unit_input.currentIndexChanged.connect(lambda _i: (self._refresh_canvas(), self._preview_corridor_impact() if (self.corridor_impact_text.toPlainText() or '').strip() else None))
        c_form.addRow(self._label_with_info("Area unit", "Corridor area unit", "Choose how corridor total area is shown.\nExample: K-M-F shows Kanal-Marla-Foot style."), self.corridor_area_unit_input)
        c_layout.addLayout(c_form)

        cbtn_row = QHBoxLayout()
        self.corridor_draw_btn = QPushButton("Draw corridor on map (click points)")
        self.corridor_draw_btn.setCheckable(True)
        self.corridor_draw_btn.setToolTip("Enable map-click corridor drawing. Left-click to add points, right-click/double-click or Finish to save. Works with Storage=Corridoor list or Village symbol.")
        self.corridor_draw_btn.toggled.connect(self._toggle_corridor_drawing)
        self.finish_corridor_btn = QPushButton("Finish corridor")
        self.finish_corridor_btn.clicked.connect(self._finish_corridor)
        self.cancel_corridor_btn = QPushButton("Cancel corridor")
        self.cancel_corridor_btn.clicked.connect(self._cancel_corridor)
        self.apply_corridor_btn = QPushButton("Apply to selected")
        self.apply_corridor_btn.setToolTip("Apply Type/Name/Number/Width/Color/Fill/Label interval to the selected corridor.")
        self.apply_corridor_btn.clicked.connect(self._apply_corridor_properties)
        for b in (self.corridor_draw_btn, self.finish_corridor_btn, self.cancel_corridor_btn, self.apply_corridor_btn):
            cbtn_row.addWidget(b)
        cbtn_wrap = QWidget(); cbtn_wrap.setLayout(cbtn_row)
        c_layout.addWidget(self._wrap_with_info(cbtn_wrap, "Corridor drawing actions", "Draw/finish/cancel corridor drawing.\nExample: click Draw corridor on map, click points on map, then Finish corridor."))

        cstep_form = QFormLayout()
        self.corridor_step_mode_input = QComboBox()
        self.corridor_step_mode_input.addItems(["Edge crossing", "Corner offset"])
        self.corridor_step_mode_input.setToolTip("Edge crossing: one centerline point from a killa side. Corner offset: two edge-anchored points from a killa corner.")
        self.corridor_step_mode_input.currentIndexChanged.connect(lambda _i: self._on_corridor_step_mode_changed())
        cstep_form.addRow(self._label_with_info("Per-killa mode", "Per-killa entry mode",
            "Choose how to locate the corridor on the selected killa.\n"
            "Edge crossing: side + first edge + auto second edge.\n"
            "Corner offset: corner + two side offsets + optional segment length.\n"
            "Example: NW corner, 5 karam North toward East, 5 karam West toward South."),
            self.corridor_step_mode_input)
        self.corridor_killa_side_input = QComboBox()
        self.corridor_killa_side_input.addItems(["North", "South", "East", "West"])
        self.corridor_killa_side_input.setToolTip("Which side of the selected killa the corridor crosses/enters.")
        self.corridor_measure_from_input = QComboBox()
        self.corridor_measure_from_input.addItems(["West", "East", "North", "South"])
        self.corridor_measure_from_input.setToolTip("Reference side for measuring the first edge distance along the crossing side.")
        self.corridor_killa_start_input = QLineEdit("0")
        self.corridor_killa_start_input.setToolTip("Distance (karam) from the reference side to the first edge of the corridor.")
        self.corridor_killa_end_input = QLineEdit("")
        self.corridor_killa_end_input.setReadOnly(True)
        self.corridor_killa_end_input.setPlaceholderText("Auto: first edge + width")
        self.corridor_killa_end_input.setToolTip("Second edge is calculated automatically as first edge + corridor width.")
        cstep_form.addRow(
            self._label_with_info("Killa side crossed", "Killa side crossed",
                                  "Which side of the selected killa the corridor crosses.\nExample: choose North if the road enters this killa from its north boundary."),
            self._wrap_with_info(self.corridor_killa_side_input, "Killa side crossed",
                                 "Select the killa boundary the corridor passes through.\nExample: North means the corridor point is placed on the north edge of the selected killa."))
        cstep_form.addRow(
            self._label_with_info("Measure first edge from", "Measure first edge from",
                                  "Reference side used to measure distance along the crossing edge.\nExample: North/South crossing -> measure from West or East. East/West crossing -> measure from North or South."),
            self._wrap_with_info(self.corridor_measure_from_input, "Measure first edge from",
                                 "Pick where distance 0 starts.\nExample: crossing North side, measure from West, first edge 10 means 10 karams from west end of that north edge."))
        cstep_form.addRow(
            self._label_with_info("First edge distance (karam)", "First edge distance",
                                  "Distance from the reference side to the first edge of the corridor.\nExample: 10 means first edge starts 10 karams from the selected reference side."),
            self._wrap_with_info(self.corridor_killa_start_input, "First edge distance",
                                 "Enter distance in karams.\nExample: 10 = corridor first edge is 10 karams from West (if measuring from West)."))
        cstep_form.addRow(
            self._label_with_info("Second edge (auto)", "Second edge (auto)",
                                  "Automatically calculated as first edge + corridor width.\nExample: first edge 10, width 7 => second edge 17 karams from same reference side."),
            self._wrap_with_info(self.corridor_killa_end_input, "Second edge (auto)",
                                 "Read-only. Calculated from first edge + Width (karam).\nExample: 10 + 7 = 17."))
        c_layout.addLayout(cstep_form)
        cstep_btn = QPushButton("Add corridor point(s) for selected killa")
        cstep_btn.setToolTip("Adds corridor point(s) on the selected killa. Edge crossing: side + first edge + width. Corner offset: corner + two side offsets (+ optional segment length).")
        cstep_btn.clicked.connect(self._add_corridor_killa_step)
        c_layout.addWidget(self._wrap_with_info(cstep_btn, "Add corridor point(s) for selected killa",
                                                "Select a killa on canvas first, then click this.\n"
                                                "Edge crossing: side + measure-from + first edge + width (second edge auto).\n"
                                                "Corner offset: corner + offset along first side + offset along second side + optional segment length.\n"
                                                "Example: NW corner, 5 karam along North toward East, 5 karam along West toward South, width 10 => two points across the killa corner."))
        self.corridor_killa_start_input.textChanged.connect(self._update_corridor_second_edge_preview)
        self.corridor_width_input.textChanged.connect(self._update_corridor_second_edge_preview)
        self._update_corridor_second_edge_preview()

        # Corner-offset entry (professional corner-anchored road/stream description)
        corner_form = QFormLayout()
        self.corridor_corner_input = QComboBox()
        self.corridor_corner_input.addItems(["NW (North-West)", "NE (North-East)", "SE (South-East)", "SW (South-West)"])
        self.corridor_corner_input.setToolTip("Killa corner used as the zero reference for the two side offsets.")
        self.corridor_corner_offset1_input = QLineEdit("5")
        self.corridor_corner_offset1_input.setPlaceholderText("e.g. 5")
        self.corridor_corner_offset2_input = QLineEdit("5")
        self.corridor_corner_offset2_input.setPlaceholderText("e.g. 5")
        self.corridor_corner_length_input = QLineEdit()
        self.corridor_corner_length_input.setPlaceholderText("Blank = distance between edge anchors")
        self.corridor_corner_preview_label = QLabel("Computed from selected killa")
        corner_form.addRow(self._label_with_info("Corner anchor", "Corner anchor",
            "Killa corner from which both offsets are measured.\nExample: NW = north-west corner."),
            self._wrap_with_info(self.corridor_corner_input, "Corner anchor",
            "Pick NW / NE / SE / SW as the corner start.\nExample: NW corner for a road entering from the north-west."))
        def _corner_label_row(initial: str, title: str, info_text: str):
            lbl = QLabel(initial)
            ibtn = self._info_button(title, info_text)
            row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(4)
            row.addWidget(lbl); row.addWidget(ibtn); row.addStretch(1)
            wrap = QWidget(); wrap.setLayout(row)
            return lbl, wrap
        self.corridor_corner_label1, corner_lbl1_wrap = _corner_label_row(
            "North offset from NW → East (karam)", "First side offset",
            "Distance from the chosen corner inward along the horizontal side (shown in the label).\nExample: 5 karams east along the North edge from NW corner.")
        self.corridor_corner_label2, corner_lbl2_wrap = _corner_label_row(
            "West offset from NW → South (karam)", "Second side offset",
            "Distance from the chosen corner inward along the vertical side (shown in the label).\nExample: 5 karams south along the West edge from NW corner.")
        corner_form.addRow(corner_lbl1_wrap,
            self._wrap_with_info(self.corridor_corner_offset1_input, "First side offset",
            "Example: 5 = anchor 5 karams from the corner along the first side."))
        corner_form.addRow(corner_lbl2_wrap,
            self._wrap_with_info(self.corridor_corner_offset2_input, "Second side offset",
            "Example: 5 = anchor 5 karams from the corner along the second side."))
        corner_form.addRow(self._label_with_info("Segment length (karam)", "Corner segment length",
            "Optional length of the diagonal centerline between the two edge anchors. Blank uses the exact distance between them.\nExample: 10 extends a 5+5 corner cut to a 10-karam segment."),
            self._wrap_with_info(self.corridor_corner_length_input, "Corner segment length",
            "Leave blank for exact anchor-to-anchor distance, or enter a length.\nExample: 10."))
        corner_form.addRow(QLabel("Preview"), self.corridor_corner_preview_label)
        self.corridor_corner_widget = QWidget(); self.corridor_corner_widget.setLayout(corner_form)
        c_layout.addWidget(self._wrap_with_info(self.corridor_corner_widget, "Corner-offset entry",
            "Describe a road/stream passing near a killa corner using two side offsets from that corner.\n"
            "Example: NW corner, 5 karams along North from NW toward East, 5 karams along West from NW toward South, width 10 karams => adds two centerline points across that corner."))
        for w in (self.corridor_corner_input, self.corridor_corner_offset1_input,
                  self.corridor_corner_offset2_input, self.corridor_corner_length_input):
            w.currentIndexChanged.connect(lambda *_: self._update_corner_offset_preview()) if hasattr(w, 'currentIndexChanged') else w.textChanged.connect(lambda *_: self._update_corner_offset_preview())
        self._on_corridor_step_mode_changed()

        self.corridor_cut_method_input = QComboBox()
        self.corridor_cut_method_input.addItems([
            "Centerline split (2 sides, recommended)",
            "Merged strip cleanup",
            "Detailed strip cut (previous method)",
        ])
        self.corridor_cut_method_input.setToolTip("Choose how corridor cuts split killas into sub-sections.")
        c_layout.addWidget(self._wrap_with_info(self.corridor_cut_method_input, "Killa cut method",
            "Select how corridor cut creates killa sub-sections.\n"
            "Centerline split (2 sides, recommended): cuts along the road centerline entry->exit chord; a normal road crossing gives exactly 2 clean parts and ignores corner touches.\n"
            "Merged strip cleanup: clips by corridor strip, drops tiny slivers and merges adjacent remaining pieces.\n"
            "Detailed strip cut (previous method): keeps every strip-segment cut piece (can create many sub-sections at sharp road bends)."))

        cact_row = QHBoxLayout()
        preview_btn = QPushButton("Show remaining karams")
        preview_btn.setToolTip("Preview how much area/karams remain after corridor passes through killas.")
        preview_btn.clicked.connect(self._preview_corridor_impact)
        apply_btn = QPushButton("Apply corridor cut to killas")
        apply_btn.setToolTip("Apply corridor as real split on affected killas (undoable).")
        apply_btn.clicked.connect(self._apply_corridor_cut)
        for b in (preview_btn, apply_btn):
            cact_row.addWidget(b)
        cact_wrap = QWidget(); cact_wrap.setLayout(cact_row)
        c_layout.addWidget(self._wrap_with_info(cact_wrap, "Corridor impact actions", "Preview remaining karams or apply actual corridor cut.\nExample: choose cut method, click Show remaining karams, then Apply corridor cut to killas if you want real splits."))

        self.corridors_list = QComboBox()
        self.corridors_list.setPlaceholderText("No corridors yet")
        self.corridors_list.currentIndexChanged.connect(self._on_corridor_selected)
        c_layout.addWidget(self._wrap_with_info(self.corridors_list, "Corridors list",
            "Select an existing corridor/symbol corridor to preview, edit label interval, convert storage, or delete.\nExample: select 'Sambar Road R-1' then click Show remaining karams."))
        cdel_row = QHBoxLayout()
        del_corridor_btn = QPushButton("Delete selected corridor")
        del_corridor_btn.setToolTip("Delete selected corridor. Example: remove wrong road and redraw.")
        del_corridor_btn.clicked.connect(self._delete_selected_corridor)
        cdel_row.addWidget(del_corridor_btn)
        cdel_wrap = QWidget(); cdel_wrap.setLayout(cdel_row)
        c_layout.addWidget(self._wrap_with_info(cdel_wrap, "Delete corridor", "Deletes the selected corridor from the current storage.\nExample: select wrong corridor then click Delete selected corridor."))

        c_layout.addWidget(self._label_with_info("Draft points history", "Draft corridor points history",
            "Shows points added for the corridor currently being drawn (click-map or per-killa). Select a row to edit/delete it.\nExample: delete a wrong point, then add the corrected point and finish the corridor."))
        self.corridor_points_list = QTableWidget(0, 4)
        self.corridor_points_list.setHorizontalHeaderLabels(["X (karam)", "Y (karam)", "Width", "Source"])
        self.corridor_points_list.horizontalHeader().setStretchLastSection(True)
        self.corridor_points_list.setMaximumHeight(140)
        self.corridor_points_list.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.corridor_points_list.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        c_layout.addWidget(self.corridor_points_list)
        pts_btn_row = QHBoxLayout()
        self.corridor_edit_point_btn = QPushButton("Update selected point")
        self.corridor_edit_point_btn.clicked.connect(self._update_selected_corridor_draft_point)
        self.corridor_delete_point_btn = QPushButton("Delete selected point")
        self.corridor_delete_point_btn.clicked.connect(self._delete_selected_corridor_draft_point)
        self.corridor_load_points_btn = QPushButton("Load selected corridor to draft")
        self.corridor_load_points_btn.clicked.connect(self._load_selected_corridor_points_to_draft)
        pts_btn_row.addWidget(self.corridor_edit_point_btn)
        pts_btn_row.addWidget(self.corridor_delete_point_btn)
        pts_btn_row.addWidget(self.corridor_load_points_btn)
        pts_wrap = QWidget(); pts_wrap.setLayout(pts_btn_row)
        c_layout.addWidget(self._wrap_with_info(pts_wrap, "Draft point actions", "Edit/delete draft points, or load an existing corridor's points into draft for editing.\nExample: select corridor, click Load selected corridor to draft, edit a row, delete old corridor, then Finish corridor."))

        self.corridor_impact_text = QPlainTextEdit()
        self.corridor_impact_text.setReadOnly(True)
        self.corridor_impact_text.setMaximumHeight(110)
        self.corridor_impact_text.setPlaceholderText("Remaining karams after split will appear here.")
        c_layout.addWidget(self.corridor_impact_text)
        corridor_group.setContentLayout(c_layout)
        props_layout.addWidget(corridor_group)

        # ---------- Text / Labels section (Photoshop-like text layers) ----------
        from PySide6.QtGui import QFontDatabase

        text_group = CollapsibleSection("Text / Labels")
        self.text_style_tabs = text_tabs = QTabWidget()
        text_tabs.setObjectName("text_style_tabs")

        # Tab 1: Text content & layer list
        text_content_tab = QWidget()
        t_content_layout = QVBoxLayout(text_content_tab)
        t_content_form = QFormLayout()
        self.label_text_input = QPlainTextEdit()
        self.label_text_input.setPlaceholderText("Text to place on map (multi-line supported)")
        self.label_text_input.setMaximumHeight(90)
        self.label_layer_name_input = QLineEdit()
        self.label_layer_name_input.setPlaceholderText("Optional layer name")
        t_content_form.addRow(self._label_with_info("Text", "Text content", "Text shown on the map. Supports multiple lines.\nExample: 'Killa 1\\n12K-5M'."), self.label_text_input)
        t_content_form.addRow(self._label_with_info("Layer name", "Layer name", "Optional name for this text layer.\nExample: 'Village title' or 'Road label'."), self.label_layer_name_input)
        t_content_layout.addLayout(t_content_form)
        label_pos_row = QHBoxLayout()
        self.label_x_input = QLineEdit("0")
        self.label_y_input = QLineEdit("0")
        self.label_set_pos_btn = QPushButton("Set position")
        self.label_set_pos_btn.clicked.connect(self._set_selected_label_position)
        label_pos_row.addWidget(QLabel("X (karam)"))
        label_pos_row.addWidget(self.label_x_input)
        label_pos_row.addWidget(QLabel("Y (karam)"))
        label_pos_row.addWidget(self.label_y_input)
        label_pos_row.addWidget(self.label_set_pos_btn)
        label_pos_wrap = QWidget(); label_pos_wrap.setLayout(label_pos_row)
        self.label_x_input.setToolTip("Text X position in karams. Example: 0 = left edge of map.")
        self.label_y_input.setToolTip("Text Y position in karams. Example: 0 = top edge of map.")
        self.label_set_pos_btn.setToolTip("Apply X/Y to selected text layer. Example: set X=10,Y=20 then click Set position.")
        t_content_layout.addWidget(self._wrap_with_info(label_pos_wrap, "Text position", "Set selected text layer position in karams.\nExample: X=10, Y=20 places text 10 karams right and 20 karams down from map origin."))
        label_box_row = QHBoxLayout()
        self.label_box_w_input = QLineEdit("0")
        self.label_box_h_input = QLineEdit("0")
        self.label_box_auto_btn = QPushButton("Auto size frame")
        self.label_box_auto_btn.clicked.connect(self._auto_size_selected_label_frame)
        label_box_row.addWidget(QLabel("Frame W (karam, 0=auto)"))
        label_box_row.addWidget(self.label_box_w_input)
        label_box_row.addWidget(QLabel("H"))
        label_box_row.addWidget(self.label_box_h_input)
        label_box_row.addWidget(self.label_box_auto_btn)
        label_box_wrap = QWidget(); label_box_wrap.setLayout(label_box_row)
        self.label_box_w_input.setToolTip("Text frame width in karams. 0 = auto width. Example: 20 for fixed-width note box.")
        self.label_box_h_input.setToolTip("Text frame height in karams. 0 = auto height. Example: 10 for fixed-height box.")
        self.label_box_auto_btn.setToolTip("Reset frame to auto size. Example: use after manual frame sizing.")
        t_content_layout.addWidget(self._wrap_with_info(label_box_wrap, "Text frame size", "Control text frame width/height. 0 means auto.\nExample: W=30,H=10 makes a fixed box; Auto size frame returns to content-sized frame."))
        text_buttons = QHBoxLayout()
        place_btn = QPushButton("Place text (click map)")
        place_btn.setToolTip("Place text at a clicked map point. Example: click inside a killa to label it.")
        add_center_btn = QPushButton("Add text at left")
        add_center_btn.setToolTip("Add text using X/Y fields (default left side). Example: X=-20,Y=0 for outside note.")
        apply_text_btn = QPushButton("Apply style to selected text")
        apply_text_btn.setToolTip("Apply current form values to selected text layer. Example: change color/size then Apply.")
        dup_text_btn = QPushButton("Duplicate text")
        dup_text_btn.setToolTip("Duplicate selected text layer. Example: copy a label style/position then edit text.")
        del_text_btn = QPushButton("Delete selected text")
        del_text_btn.setToolTip("Delete selected text layer. Example: remove an old note.")
        place_btn.clicked.connect(lambda: self._set_active_tool('text'))
        add_center_btn.clicked.connect(self._add_label_at_default)
        apply_text_btn.clicked.connect(self._apply_selected_label_style)
        dup_text_btn.clicked.connect(self._duplicate_selected_label)
        del_text_btn.clicked.connect(self._delete_selected_label)
        for b in (place_btn, add_center_btn, apply_text_btn, dup_text_btn, del_text_btn):
            text_buttons.addWidget(b)
        btn_wrap = QWidget(); btn_wrap.setLayout(text_buttons)
        t_content_layout.addWidget(self._wrap_with_info(btn_wrap, "Text actions", "Place/Add/Apply/Duplicate/Delete text layers.\nExample: click 'Place text (click map)' then click the map where you want the label."))
        text_buttons2 = QHBoxLayout()
        copy_style_btn = QPushButton("Copy text style")
        copy_style_btn.setToolTip("Copy style from selected text (font, paragraph, effects, frame).")
        paste_style_btn = QPushButton("Paste text style")
        paste_style_btn.setToolTip("Paste copied style to selected text. Example: make all headings same style.")
        fit_frame_btn = QPushButton("Fit frame to text")
        fit_frame_btn.setToolTip("Set text frame to auto size (fit content). Example: after shrinking frame too much.")
        copy_style_btn.clicked.connect(self._copy_selected_label_style)
        paste_style_btn.clicked.connect(self._paste_selected_label_style)
        fit_frame_btn.clicked.connect(self._fit_selected_label_frame_to_text)
        for b in (copy_style_btn, paste_style_btn, fit_frame_btn):
            text_buttons2.addWidget(b)
        btn_wrap2 = QWidget(); btn_wrap2.setLayout(text_buttons2)
        t_content_layout.addWidget(self._wrap_with_info(btn_wrap2, "Style tools", "Copy/Paste style and fit frame.\nExample: select title text -> Copy text style -> select another label -> Paste text style."))
        self.labels_list = QComboBox()
        self.labels_list.setPlaceholderText("No text labels yet")
        self.labels_list.currentIndexChanged.connect(self._on_label_selected)
        t_content_layout.addWidget(self._label_with_info("Layers (top = last added):", "Text layers", "Select a text layer to edit. Top entries are most recently added.\nExample: pick 'Label 3: Road' then change its color and Apply."))
        t_content_layout.addWidget(self.labels_list)
        text_tabs.addTab(text_content_tab, "Text")

        # Tab 2: Character styling
        char_tab = QWidget()
        char_form = QFormLayout(char_tab)
        families = list(dict.fromkeys(["Arial", "Calibri", "Times New Roman", "Courier New", "Segoe UI", "DejaVu Sans"] + list(QFontDatabase.families())))
        self.label_font_input = QComboBox()
        self.label_font_input.setEditable(True)
        self.label_font_input.addItems(families)
        self.label_size_input = QLineEdit("10")
        self.label_color_input, label_color_wrap = self._make_color_field("#111827")
        self.label_bold_cb = QCheckBox("Bold")
        self.label_italic_cb = QCheckBox("Italic")
        self.label_underline_cb = QCheckBox("Underline")
        self.label_strike_cb = QCheckBox("Strikethrough")
        style_cb_row = QHBoxLayout()
        for cb in (self.label_bold_cb, self.label_italic_cb, self.label_underline_cb, self.label_strike_cb):
            style_cb_row.addWidget(cb)
        style_cb_wrap = QWidget(); style_cb_wrap.setLayout(style_cb_row)
        self.label_caps_input = QComboBox()
        self.label_caps_input.addItems(["Normal", "UPPERCASE", "Small caps"])
        self.label_vert_input = QComboBox()
        self.label_vert_input.addItems(["Normal", "Superscript", "Subscript"])
        self.label_tracking_input = QDoubleSpinBox()
        self.label_tracking_input.setRange(-50.0, 200.0)
        self.label_tracking_input.setSingleStep(0.5)
        self.label_tracking_input.setSuffix(" pt")
        self.label_hscale_input = QSpinBox()
        self.label_hscale_input.setRange(25, 400)
        self.label_hscale_input.setValue(100)
        self.label_hscale_input.setSuffix("%")
        self.label_opacity_input = QSpinBox()
        self.label_opacity_input.setRange(0, 100)
        self.label_opacity_input.setValue(100)
        self.label_opacity_input.setSuffix("%")
        char_form.addRow(self._label_with_info("Font", "Font", "Choose the text font family.\nExample: Arial for general labels, a Nastaliq/Urdu font for Urdu names."), self.label_font_input)
        char_form.addRow(self._label_with_info("Size (pt)", "Font size", "Text size in points.\nExample: 10 for normal labels, 16 for titles."), self.label_size_input)
        char_form.addRow(self._label_with_info("Color", "Text color", "Sets text fill color.\nExample: #111827 for dark text, #B91C1C for warnings."), label_color_wrap)
        char_form.addRow(self._label_with_info("Style", "Text style", "Toggle bold/italic/underline/strikethrough.\nExample: Bold for killa numbers, Underline for headings."), style_cb_wrap)
        char_form.addRow(self._label_with_info("Caps", "Caps mode", "Normal/UPPERCASE/Small caps display.\nExample: UPPERCASE for village name heading."), self.label_caps_input)
        char_form.addRow(self._label_with_info("Vertical position", "Superscript/Subscript", "Normal, superscript, or subscript.\nExample: ft^2 style can use superscript for 2."), self.label_vert_input)
        char_form.addRow(self._label_with_info("Tracking", "Letter spacing", "Extra spacing between letters (pt).\nExample: 1.0 makes headings look wider."), self.label_tracking_input)
        char_form.addRow(self._label_with_info("Horizontal scale", "Horizontal scale", "Stretches/compresses text width.\nExample: 120% makes text wider without changing height."), self.label_hscale_input)
        char_form.addRow(self._label_with_info("Opacity", "Text opacity", "Overall text transparency.\nExample: 60% for faint watermark/guide text."), self.label_opacity_input)
        text_tabs.addTab(char_tab, "Character")

        # Tab 3: Paragraph
        para_tab = QWidget()
        para_form = QFormLayout(para_tab)
        self.label_align_input = QComboBox()
        self.label_align_input.addItems(["Left", "Center", "Right", "Justify"])
        self.label_leading_input = QDoubleSpinBox()
        self.label_leading_input.setRange(0.2, 10.0)
        self.label_leading_input.setSingleStep(0.1)
        self.label_leading_input.setValue(1.0)
        self.label_rotation_input = QLineEdit("0")
        self.label_padding_input = QDoubleSpinBox()
        self.label_padding_input.setRange(0.0, 100.0); self.label_padding_input.setSingleStep(0.5); self.label_padding_input.setValue(2.0); self.label_padding_input.setSuffix(" pt")
        self.label_pad_top_input = QDoubleSpinBox(); self.label_pad_top_input.setRange(0,100); self.label_pad_top_input.setValue(2.0); self.label_pad_top_input.setSuffix(" pt")
        self.label_pad_right_input = QDoubleSpinBox(); self.label_pad_right_input.setRange(0,100); self.label_pad_right_input.setValue(2.0); self.label_pad_right_input.setSuffix(" pt")
        self.label_pad_bottom_input = QDoubleSpinBox(); self.label_pad_bottom_input.setRange(0,100); self.label_pad_bottom_input.setValue(2.0); self.label_pad_bottom_input.setSuffix(" pt")
        self.label_pad_left_input = QDoubleSpinBox(); self.label_pad_left_input.setRange(0,100); self.label_pad_left_input.setValue(2.0); self.label_pad_left_input.setSuffix(" pt")
        self.label_para_before_input = QDoubleSpinBox(); self.label_para_before_input.setRange(0,200); self.label_para_before_input.setSuffix(" pt")
        self.label_para_after_input = QDoubleSpinBox(); self.label_para_after_input.setRange(0,200); self.label_para_after_input.setSuffix(" pt")
        self.label_indent_input = QDoubleSpinBox(); self.label_indent_input.setRange(-200,200); self.label_indent_input.setSuffix(" pt")
        para_form.addRow(self._label_with_info("Alignment", "Alignment", "Left/Center/Right/Justify text.\nExample: Center for a title, Justify for multi-line notes."), self.label_align_input)
        para_form.addRow(self._label_with_info("Line spacing (leading)", "Line spacing", "Line height multiplier.\nExample: 1.0 normal, 1.5 for more readable notes."), self.label_leading_input)
        para_form.addRow(self._label_with_info("Rotation (deg)", "Rotation", "Rotate text in degrees.\nExample: 45 rotates label diagonally."), self.label_rotation_input)
        para_form.addRow(self._label_with_info("Padding (all/default)", "Padding (all)", "Default padding around text inside frame/background.\nExample: 2 pt keeps text from touching border."), self.label_padding_input)
        para_form.addRow(self._label_with_info("Padding top", "Padding top", "Top inner spacing.\nExample: 6 pt pushes text down inside a background box."), self.label_pad_top_input)
        para_form.addRow(self._label_with_info("Padding right", "Padding right", "Right inner spacing.\nExample: 8 pt keeps right edge clear."), self.label_pad_right_input)
        para_form.addRow(self._label_with_info("Padding bottom", "Padding bottom", "Bottom inner spacing.\nExample: 6 pt adds space below text."), self.label_pad_bottom_input)
        para_form.addRow(self._label_with_info("Padding left", "Padding left", "Left inner spacing.\nExample: 8 pt indents text from box edge."), self.label_pad_left_input)
        para_form.addRow(self._label_with_info("Paragraph space before", "Space before", "Extra space before first line.\nExample: 4 pt separates a paragraph from previous content."), self.label_para_before_input)
        para_form.addRow(self._label_with_info("Paragraph space after", "Space after", "Extra space after last line.\nExample: 4 pt adds breathing room below."), self.label_para_after_input)
        para_form.addRow(self._label_with_info("First-line indent", "First-line indent", "Indent first line only (pt).\nExample: 10 pt for paragraph-style notes."), self.label_indent_input)
        text_tabs.addTab(para_tab, "Paragraph")

        # Tab 4: Effects / Layer
        fx_tab = QWidget()
        fx_layout = QVBoxLayout(fx_tab)
        fx_form = QFormLayout()
        self.label_visible_cb = QCheckBox("Visible")
        self.label_visible_cb.setChecked(True)
        self.label_locked_cb = QCheckBox("Lock layer (prevent move/edit)")
        fx_form.addRow("", self.label_visible_cb)
        fx_form.addRow("", self.label_locked_cb)
        self.label_bg_color_input, label_bg_color_wrap = self._make_color_field("#FFFFFF")
        self.label_bg_color_input.setText("")
        self.label_bg_opacity_input = QSpinBox()
        self.label_bg_opacity_input.setRange(0, 100)
        self.label_bg_opacity_input.setValue(100)
        self.label_bg_opacity_input.setSuffix("%")
        self.label_outline_color_input, label_outline_color_wrap = self._make_color_field("#000000")
        self.label_outline_color_input.setText("")
        self.label_outline_width_input = QDoubleSpinBox()
        self.label_outline_width_input.setRange(0.0, 50.0)
        self.label_outline_width_input.setSingleStep(0.25)
        self.label_outline_width_input.setSuffix(" pt")
        self.label_outline_opacity_input = QSpinBox(); self.label_outline_opacity_input.setRange(0,100); self.label_outline_opacity_input.setValue(100); self.label_outline_opacity_input.setSuffix(" %")
        self.label_shadow_color_input, label_shadow_color_wrap = self._make_color_field("#000000")
        self.label_shadow_color_input.setText("")
        shadow_row = QHBoxLayout()
        self.label_shadow_dx_input = QDoubleSpinBox()
        self.label_shadow_dx_input.setRange(-200.0, 200.0)
        self.label_shadow_dy_input = QDoubleSpinBox()
        self.label_shadow_dy_input.setRange(-200.0, 200.0)
        self.label_shadow_blur_input = QDoubleSpinBox()
        self.label_shadow_blur_input.setRange(0.0, 50.0)
        self.label_shadow_opacity_input = QSpinBox(); self.label_shadow_opacity_input.setRange(0,100); self.label_shadow_opacity_input.setValue(100); self.label_shadow_opacity_input.setSuffix(" %")
        self.label_corner_radius_input = QDoubleSpinBox(); self.label_corner_radius_input.setRange(0,100); self.label_corner_radius_input.setSuffix(" pt")
        shadow_row.addWidget(QLabel("dx"))
        shadow_row.addWidget(self.label_shadow_dx_input)
        shadow_row.addWidget(QLabel("dy"))
        shadow_row.addWidget(self.label_shadow_dy_input)
        shadow_row.addWidget(QLabel("blur"))
        shadow_row.addWidget(self.label_shadow_blur_input)
        shadow_wrap = QWidget(); shadow_wrap.setLayout(shadow_row)
        fx_form.addRow(self._label_with_info("Background color", "Background color", "Fill behind text.\nExample: white background makes text readable over map lines."), label_bg_color_wrap)
        fx_form.addRow(self._label_with_info("Background opacity", "Background opacity", "Transparency of background fill.\nExample: 70% for soft highlight."), self.label_bg_opacity_input)
        fx_form.addRow(self._label_with_info("Corner radius", "Corner radius", "Rounds background box corners.\nExample: 4 pt for a soft label badge."), self.label_corner_radius_input)
        fx_form.addRow(self._label_with_info("Outline color", "Outline color", "Text stroke/outline color.\nExample: white outline helps dark text on busy map."), label_outline_color_wrap)
        fx_form.addRow(self._label_with_info("Outline width", "Outline width", "Thickness of text outline.\nExample: 0.5 pt for subtle edge."), self.label_outline_width_input)
        fx_form.addRow(self._label_with_info("Outline opacity", "Outline opacity", "Transparency of outline.\nExample: 50% for subtle outline."), self.label_outline_opacity_input)
        fx_form.addRow(self._label_with_info("Shadow color", "Shadow color", "Drop shadow color.\nExample: dark gray shadow improves contrast."), label_shadow_color_wrap)
        fx_form.addRow(self._label_with_info("Shadow offset/blur", "Shadow offset/blur", "dx/dy moves shadow; blur softens it.\nExample: dx=1, dy=1, blur=1 for subtle shadow."), shadow_wrap)
        fx_form.addRow(self._label_with_info("Shadow opacity", "Shadow opacity", "Transparency of shadow.\nExample: 60% for softer shadow."), self.label_shadow_opacity_input)
        fx_layout.addLayout(fx_form)
        layer_order_row = QHBoxLayout()
        raise_btn = QPushButton("Bring text layer forward")
        lower_btn = QPushButton("Send text layer backward")
        align_all_btn = QPushButton("Apply align to all text")
        raise_btn.clicked.connect(self._raise_selected_label)
        lower_btn.clicked.connect(self._lower_selected_label)
        align_all_btn.clicked.connect(self._apply_alignment_to_all_labels)
        raise_btn.setToolTip("Move selected text layer forward. Example: bring title above other labels.")
        lower_btn.setToolTip("Move selected text layer backward.")
        align_all_btn.setToolTip("Apply current Alignment value to all text labels. Example: center all headings.")
        layer_order_row.addWidget(raise_btn)
        layer_order_row.addWidget(lower_btn)
        layer_order_row.addWidget(align_all_btn)
        layer_order_wrap = QWidget(); layer_order_wrap.setLayout(layer_order_row)
        fx_layout.addWidget(self._wrap_with_info(layer_order_wrap, "Layer/order actions", "Change text layer order or apply alignment to all labels.\nExample: select Center alignment then click Apply align to all text."))
        text_tabs.addTab(fx_tab, "Effects / Layer")

        text_layout = QVBoxLayout()
        text_layout.addWidget(text_tabs)
        text_group.setContentLayout(text_layout)
        props_layout.addWidget(text_group)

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
        self.killa_name_input = QLineEdit()
        self.killa_name_input.setPlaceholderText("Optional killa name (e.g. North piece)")
        self.killa_width_input = QLineEdit()
        self.killa_height_input = QLineEdit()
        split_form.addRow(self._label_with_info("Split parts", "Split parts", "Number of parts to split selected killa into.\nExample: 2 splits into two parts."), self.split_parts_input)
        split_form.addRow(self._label_with_info("Split direction", "Split direction", "Direction of split line.\nExample: Vertical (N-S line) splits left/right."), self.split_direction_input)
        split_form.addRow(self._label_with_info("Split from side", "Split from side", "Reference side for split distance.\nExample: West means measure from west side."), self.split_from_input)
        split_form.addRow(self._label_with_info("Split distance", "Split distance", "Distance in karams from selected side.\nExample: 20 creates split at 20 karams."), self.split_distance_input)
        split_form.addRow(self._label_with_info("Part 1 name", "Part 1 name", "Optional name for first split part."), self.split_name1_input)
        split_form.addRow(self._label_with_info("Part 2 name", "Part 2 name", "Optional name for second split part."), self.split_name2_input)
        split_form.addRow(self._label_with_info("Custom killa no", "Custom killa number", "Rename selected killa number.\nExample: 7/1."), self.custom_killa_number_input)
        split_form.addRow(self._label_with_info("Killa name", "Killa name", "Optional display name for selected killa.\nExample: North piece."), self.killa_name_input)
        split_form.addRow(self._label_with_info("Killa width (karams)", "Killa width", "Set selected killa width.\nExample: 20."), self.killa_width_input)
        split_form.addRow(self._label_with_info("Killa height (karams)", "Killa height", "Set selected killa height.\nExample: 36."), self.killa_height_input)
        split_layout.addLayout(split_form)
        split_btn = QPushButton("Split selected killa")
        split_line_btn = QPushButton("Split selected killa by drawn line")
        merge_btn = QPushButton("Merge selected killas")
        rename_btn = QPushButton("Rename selected killa")
        set_name_btn = QPushButton("Set selected killa name")
        partial_btn = QPushButton("Apply killa size/partial")
        delete_killa_btn = QPushButton("Delete selected killa")
        split_btn.clicked.connect(self._split_selected_killa)
        split_line_btn.clicked.connect(self._split_selected_killa_by_line)
        merge_btn.clicked.connect(self._merge_selected_killas)
        rename_btn.clicked.connect(self._rename_selected_killa)
        set_name_btn.clicked.connect(self._set_selected_killa_name)
        partial_btn.clicked.connect(self._apply_killa_size)
        delete_killa_btn.clicked.connect(self._delete_selected_killa)
        split_btn.setToolTip("Split selected killa using parts/direction/distance. Example: 2 parts, vertical, from West, 20 karams.")
        split_line_btn.setToolTip("Split selected killa by a drawn line.")
        merge_btn.setToolTip("Merge selected killas (Ctrl+click to multi-select).")
        rename_btn.setToolTip("Rename selected killa number. Example: 7/1.")
        set_name_btn.setToolTip("Set selected killa display name.")
        partial_btn.setToolTip("Apply custom width/height to selected killa.")
        delete_killa_btn.setToolTip("Delete selected killa.")
        for b in (split_btn, split_line_btn, merge_btn, rename_btn, set_name_btn, partial_btn, delete_killa_btn):
            split_layout.addWidget(b)
        split_layout.addWidget(self._wrap_with_info(QLabel(""), "Split/Killa tools", "Use these actions on the selected killa.\nExample: select killa, set split distance 20 karams, click Split selected killa."))
        split_group.setContentLayout(split_layout)
        props_layout.addWidget(split_group)

        props_layout.addStretch(1)
        props_wrap = QWidget(self)
        props_wrap_l = QVBoxLayout(props_wrap)
        props_wrap_l.setContentsMargins(4,4,4,4); props_wrap_l.setSpacing(4)
        self.props_search_input = QLineEdit()
        self.props_search_input.setPlaceholderText("Search properties/sections...")
        self.props_search_input.textChanged.connect(lambda t: self._filter_dock_sections(self.props_dock, t))
        props_wrap_l.addWidget(self.props_search_input)
        props_wrap_l.addWidget(make_scroll(props_content, 340))
        self.props_dock = QDockWidget("Properties / Palettes", self)
        self.props_dock.setObjectName("dock_props")
        self.props_dock.setWidget(props_wrap)
        self.props_dock.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.props_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.props_dock)

        # ---------- BOTTOM: Info / quick status dock ----------
        info_content = QWidget(self)
        info_layout = QVBoxLayout(info_content)
        info_layout.setContentsMargins(8, 6, 8, 6)
        info_layout.setSpacing(6)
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
        self.cursor_label = QLabel("Cursor: -")
        self.cursor_label.setWordWrap(True)
        self.cursor_label.setStyleSheet("color: #555;")
        history_layout.addWidget(self.cursor_label)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("color: #555;")
        history_layout.addWidget(self.info_label)
        history_group.setContentLayout(history_layout)
        info_layout.addWidget(history_group)
        info_layout.addStretch(1)
        self.info_dock = QDockWidget("Info", self)
        self.info_dock.setObjectName("dock_info")
        self.info_dock.setWidget(make_scroll(info_content, 200))
        self.info_dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea | Qt.DockWidgetArea.TopDockWidgetArea)
        self.info_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.info_dock)

        # ---------- Menus: View / Workspace ----------
        view_menu = self.menuBar().addMenu("View")
        for dock, name in [(self.tools_dock, "Tools Panel"), (self.props_dock, "Properties Panel"), (self.info_dock, "Info Panel")]:
            act = dock.toggleViewAction()
            act.setText(name)
            view_menu.addAction(act)
        view_menu.addSeparator()

        self._section_actions = {}
        for name, group in [
            ("Project / Metadata", project_group),
            ("Title / Footer", footer_group),
            ("Area Totals", area_group),
            ("Scale / Display", scale_group),
            ("Map Layers", layers_group),
            ("Ghost Map / Offset Copy", ghost_group),
            ("Khewat / Wanda (Before-After)", division_group),
            ("Symbols / Village Marks", symbols_group),
            ("Squares / Placement", squares_group),
            ("Selection / Edit", edit_group),
            ("Text / Labels", text_group),
            ("Split / Killa", split_group),
            ("History / Info", history_group),
        ]:
            act = view_menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(lambda checked, g=group: g.setVisible(checked))
            self._section_actions[name] = (act, group)

        view_menu.addSeparator()
        view_menu.addAction(self.action_fit)
        view_menu.addAction(self.action_zoom_in)
        view_menu.addAction(self.action_zoom_out)
        toolbars_menu = view_menu.addMenu("Toolbars")
        for tb, name in [(self._main_toolbar, "Main Toolbar"), (self._view_toolbar, "View Toolbar"), (self._tools_toolbar, "Tools Toolbar")]:
            act = tb.toggleViewAction()
            act.setText(name)
            toolbars_menu.addAction(act)
        toolbars_menu.addSeparator()
        reset_toolbars_act = toolbars_menu.addAction("Reset Toolbars/Layout to Default")
        reset_toolbars_act.triggered.connect(self._reset_window_layout)

        workspace_menu = self.menuBar().addMenu("Workspace")
        save_layout_act = workspace_menu.addAction("Save Workspace Layout...")
        load_layout_act = workspace_menu.addAction("Load Workspace Layout...")
        reset_layout_act = workspace_menu.addAction("Reset Workspace Layout")
        save_layout_act.triggered.connect(self._save_workspace_layout)
        load_layout_act.triggered.connect(self._load_workspace_layout)
        reset_layout_act.triggered.connect(self._reset_workspace_layout)
        workspace_menu.addSeparator()
        save_preset_act = workspace_menu.addAction("Save Panel Preset...")
        load_preset_act = workspace_menu.addAction("Load Panel Preset...")
        delete_preset_act = workspace_menu.addAction("Delete Panel Preset...")
        assign_shortcut_act = workspace_menu.addAction("Assign Shortcut to Panel Preset...")
        save_preset_act.triggered.connect(self._save_panel_preset)
        load_preset_act.triggered.connect(self._load_panel_preset_dialog)
        delete_preset_act.triggered.connect(self._delete_panel_preset_dialog)
        assign_shortcut_act.triggered.connect(self._assign_shortcut_to_panel_preset)
        self._panel_presets_menu = workspace_menu.addMenu("Apply Panel Preset")
        self._refresh_panel_presets_menu()

        settings_menu = self.menuBar().addMenu("Settings")
        settings_action = settings_menu.addAction("Settings...")
        settings_action.triggered.connect(self._open_settings_dialog)
        shortcuts_action = settings_menu.addAction("Keyboard Shortcuts...")
        shortcuts_action.triggered.connect(self._open_shortcuts_dialog)

        self.setCentralWidget(self.canvas)
        self.statusBar().showMessage("Ready (standalone module)")
        self.status_cursor = QLabel("Cursor: -")
        self.status_cursor.setStyleSheet("color:#334155; padding-right:8px;")
        self.statusBar().addPermanentWidget(self.status_cursor)

    def _new_project(self) -> None:
        if not self._confirm_discard_changes():
            return
        self._project = ShajraProject()
        self._current_path = None
        self._undo = UndoRedoStack()
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self._load_project_to_form()
        self._refresh_canvas()
        self._mark_saved()
        self._update_selection_label()
        self._apply_hover_styles()
        self._apply_canvas_display_settings()
        self._set_status("New project")

    def _load_project_to_form(self) -> None:
        p = self._project
        self.village_input.setText(p.metadata.village)
        self.hadbast_input.setText(p.metadata.hadbast_no)
        self.tehsil_input.setText(p.metadata.tehsil)
        self.district_input.setText(p.metadata.district)
        self.direction_input.setCurrentText(str(p.metadata.direction or "North").capitalize())
        self.prepared_by_input.setText(p.metadata.prepared_by)
        self.prepared_designation_input.setText(p.metadata.prepared_by_designation)
        self.verified_by_input.setText(p.metadata.verified_by_name or p.metadata.verified_by)
        self.verified_designation_input.setText(p.metadata.verified_by_designation)
        self.tehsildar_input.setText(p.metadata.tehsildar_name)
        self.total_area_input.setText(p.metadata.total_area)
        self.agri_area_input.setText(p.metadata.agricultural_area)
        self.res_area_input.setText(p.metadata.residential_area)
        self.ind_area_input.setText(p.metadata.industrial_area)
        self.river_area_input.setText(p.metadata.river_area)
        self.graveyard_area_input.setText(p.metadata.graveyard_area)
        self.other_area_input.setText(p.metadata.other_area)
        self.scale_input.setText(str(p.scale.karams_per_inch))
        self.karam_feet_input.setText(str(p.scale.karam_feet))
        self.square_color_input.setText(p.grid.square_line_color)
        self.killa_color_input.setText(p.grid.killa_line_color)
        self.boundary_color_input.setText(p.grid.boundary_line_color)
        self._refresh_symbols_list()
        self._refresh_labels_list()
        self._refresh_guides_list()
        self._refresh_corridors_list()
        self._refresh_layers_list()
        self._refresh_ghost_list()
        self._refresh_divisions_list()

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
            prepared_by=self.prepared_by_input.text().strip(),
            verified_by=self._project.metadata.verified_by,
            direction=self.direction_input.currentText().strip().lower() or "north",
            notes=self._project.metadata.notes,
            prepared_by_designation=self.prepared_designation_input.text().strip() or "Patwari",
            verified_by_name=self.verified_by_input.text().strip(),
            verified_by_designation=self.verified_designation_input.text().strip() or "Qanoongo",
            tehsildar_name=self.tehsildar_input.text().strip(),
            total_area=self.total_area_input.text().strip(),
            agricultural_area=self.agri_area_input.text().strip(),
            residential_area=self.res_area_input.text().strip(),
            industrial_area=self.ind_area_input.text().strip(),
            river_area=self.river_area_input.text().strip(),
            graveyard_area=self.graveyard_area_input.text().strip(),
            other_area=self.other_area_input.text().strip(),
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
            if hasattr(self.row_width_input, "value"):
                value = int(self.row_width_input.value())
            else:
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

    def _add_n_squares(self) -> None:
        try:
            count = int(self.add_count_input.value()) if hasattr(self, "add_count_input") else 5
        except Exception:
            count = 5
        self._add_squares(max(1, count))

    def _start_offset(self, row_width: int) -> tuple[int, int]:
        # returns (row_offset, col_offset) for layout origin
        mode = self.start_position_input.currentText() if hasattr(self, 'start_position_input') else 'North-West'
        if mode == 'North-East':
            return (0, max(0, row_width - 1))
        if mode == 'Top-Middle':
            return (0, max(0, row_width // 2))
        return (0, 0)

    def _layout_positions(self, total: int, row_width: int) -> list[tuple[int, int, int]]:
        rows_needed = (total + row_width - 1) // row_width
        row_lengths = [row_width for _ in range(rows_needed)]
        positions = serpentine_square_numbering(row_lengths, start_number=1)
        mode = self.start_position_input.currentText() if hasattr(self, 'start_position_input') else 'North-West'
        out = []
        for number, grid_row, grid_col in positions[:total]:
            if mode == 'North-East':
                # mirror columns within row width so start is at east
                grid_col = (row_width - 1) - grid_col
            elif mode == 'Top-Middle':
                # shift right so first square is middle
                grid_col = grid_col + max(0, row_width // 2)
            out.append((number, grid_row, grid_col))
        return out

    def _add_squares(self, count: int) -> None:
        self._apply_settings()
        self._push_undo()
        row_width = self._row_width()
        start = self._next_square_number()
        existing = len(self._project.squares)
        total = existing + count
        positions = self._layout_positions(total, row_width)
        for number, grid_row, grid_col in positions[existing:total]:
            sq_no = start + (number - (existing + 1))
            self._project.squares.append(
                generate_square(sq_no, grid_row=grid_row, grid_col=grid_col, grid=self._project.grid)
            )
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status(f"Added {count} square(s)")

    def _add_square_adjacent(self, side: str) -> None:
        self._apply_settings()
        sq = self._get_square(self.canvas.selected_square)
        if sq is None:
            QMessageBox.warning(self, "No selection", "Select a square first.")
            return
        side = (side or '').lower()
        if side not in ('left', 'right'):
            return
        self._push_undo()
        row = int(sq.grid_row)
        col = int(sq.grid_col)
        if side == 'left':
            insert_col = col
            # shift selected and squares to the right on same row
            for s in self._project.squares:
                if int(s.grid_row) == row and int(s.grid_col) >= col:
                    s.grid_col = int(s.grid_col) + 1
        else:
            insert_col = col + 1
            for s in self._project.squares:
                if int(s.grid_row) == row and int(s.grid_col) >= insert_col:
                    s.grid_col = int(s.grid_col) + 1
        # normalize negative cols if any
        min_col = min([int(s.grid_col) for s in self._project.squares] + [insert_col])
        if min_col < 0:
            shift = -min_col
            for s in self._project.squares:
                s.grid_col = int(s.grid_col) + shift
            insert_col += shift
        sq_no = self._next_square_number()
        self._project.squares.append(generate_square(sq_no, grid_row=row, grid_col=insert_col, grid=self._project.grid))
        self._refresh_canvas()
        self.canvas.selected_square = sq_no
        self.canvas.selected_killa = None
        self.canvas.selected_cells = {(sq_no, None)}
        self._on_canvas_select(sq_no, None)
        self._set_status(f"Added square {sq_no} {side} of selected square")

    def _add_square_at_position(self) -> None:
        self._apply_settings()
        try:
            row = int(self.add_row_input.text().strip() or "0")
            col = int(self.add_col_input.text().strip() or "0")
        except Exception:
            QMessageBox.warning(self, "Invalid position", "Row/col must be integers.")
            return
        self._push_undo()
        sq_no = self._next_square_number()
        self._project.squares.append(generate_square(sq_no, grid_row=row, grid_col=col, grid=self._project.grid))
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status(f"Added square {sq_no} at row {row}, col {col}")

    def _relayout_squares(self) -> None:
        if not self._project.squares:
            return
        self._apply_settings()
        self._push_undo()
        row_width = self._row_width()
        positions = self._layout_positions(len(self._project.squares), row_width)
        # Keep squares in their current order but reassign row/col
        for sq, (_, grid_row, grid_col) in zip(self._project.squares, positions):
            sq.grid_row = grid_row
            sq.grid_col = grid_col
        self._refresh_canvas()
        self.canvas.fit_project()
        self._set_status("Re-laid out squares by start position")

    def _refresh_symbols_list(self) -> None:
        if not hasattr(self, "symbols_list"):
            return
        current = self.canvas.selected_symbol_index
        if current is not None and not (0 <= current < len(self._project.symbols)):
            current = None
            self.canvas.selected_symbol_index = None
        self.symbols_list.blockSignals(True)
        self.symbols_list.clear()
        for i, sym in enumerate(self._project.symbols):
            extra = ""
            pts = getattr(sym, 'points', None) or []
            if (sym.shape or '').lower() == 'polyline':
                extra = f" [line:{len(pts)} pts]"
            elif pts:
                extra = f" [point]"
            label = f"{i+1}. {sym.symbol_type} {sym.label or sym.khasra_no or ''} (sq {sym.square_number or '-'}, k {sym.killa_number or '-'}){extra}".strip()
            self.symbols_list.addItem(label)
        if not self._project.symbols:
            self.symbols_list.addItem("No symbols")
        self.symbols_list.blockSignals(False)
        if current is not None and 0 <= current < len(self._project.symbols):
            self.symbols_list.setCurrentIndex(current)

    def _on_symbol_selected(self, index: int) -> None:
        if not self._project.symbols:
            self.canvas.selected_symbol_index = None
            self.canvas.selected_vertex_index = None
            return
        if 0 <= index < len(self._project.symbols):
            self.canvas.selected_symbol_index = index
            self.canvas.selected_vertex_index = None
            self._refresh_canvas()

    def _on_canvas_symbol(self, index):
        self.canvas.selected_symbol_index = index
        self.canvas.selected_vertex_index = None
        if hasattr(self, 'symbols_list') and index is not None and 0 <= index < len(self._project.symbols):
            self.symbols_list.blockSignals(True)
            self.symbols_list.setCurrentIndex(index)
            self.symbols_list.blockSignals(False)
        self._refresh_canvas()
        if index is not None and 0 <= index < len(self._project.symbols):
            sym = self._project.symbols[index]
            self._set_status(f"Selected symbol #{index+1}: {sym.symbol_type} {sym.label or sym.khasra_no or ''}".strip())

    def _delete_selected_symbol(self) -> None:
        idx = self.canvas.selected_symbol_index
        combo_idx = self.symbols_list.currentIndex() if hasattr(self, 'symbols_list') else -1
        if idx is None or not (0 <= idx < len(self._project.symbols)):
            idx = combo_idx
        if not (0 <= idx < len(self._project.symbols)):
            QMessageBox.warning(self, "No symbol", "Select a symbol/line first.")
            return
        self._push_undo()
        removed = self._project.symbols.pop(idx)
        if self._project.symbols:
            self.canvas.selected_symbol_index = min(idx, len(self._project.symbols)-1)
        else:
            self.canvas.selected_symbol_index = None
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Deleted symbol: {removed.symbol_type} {removed.label or removed.khasra_no or ''}".strip())

    def _clear_all_symbols(self) -> None:
        if not self._project.symbols:
            return
        self._push_undo()
        count = len(self._project.symbols)
        self._project.symbols.clear()
        self.canvas.selected_symbol_index = None
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Cleared {count} symbol(s)")

    def _selected_symbol_index(self) -> int | None:
        idx = self.canvas.selected_symbol_index
        combo_idx = self.symbols_list.currentIndex() if hasattr(self, 'symbols_list') else -1
        if idx is None or not (0 <= idx < len(self._project.symbols)):
            idx = combo_idx
        if 0 <= idx < len(self._project.symbols):
            return idx
        return None

    def _move_selected_symbol(self) -> None:
        idx = self._selected_symbol_index()
        if idx is None:
            QMessageBox.warning(self, "No symbol", "Select a symbol/line first.")
            return
        try:
            dx = Decimal(str(self.move_symbol_dx_input.text()).strip() or '0')
            dy = Decimal(str(self.move_symbol_dy_input.text()).strip() or '0')
        except Exception:
            QMessageBox.warning(self, "Invalid delta", "Enter numeric dx/dy in karams.")
            return
        sym = self._project.symbols[idx]
        pts = getattr(sym, 'points', None) or []
        if not pts:
            QMessageBox.information(self, "Cannot move", "This symbol is attached to a square/killa (no exact points). Re-add as a point/line or change its square/killa.")
            return
        self._push_undo()
        new_pts = []
        for p in pts:
            if not isinstance(p, dict):
                new_pts.append(p); continue
            np = dict(p)
            try:
                np['x_karam'] = str(Decimal(str(p.get('x_karam', 0))) + dx)
                np['y_karam'] = str(Decimal(str(p.get('y_karam', 0))) + dy)
            except Exception:
                pass
            new_pts.append(np)
        sym.points = new_pts
        self.canvas.selected_symbol_index = idx
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Moved symbol #{idx+1} by dx={dx}, dy={dy} karams")

    def _delete_selected_vertex(self) -> None:
        idx = self._selected_symbol_index()
        if idx is None:
            QMessageBox.warning(self, "No symbol", "Select a polyline symbol first.")
            return
        sym = self._project.symbols[idx]
        pts = getattr(sym, 'points', None) or []
        if (sym.shape or '').lower() != 'polyline' or len(pts) < 2:
            QMessageBox.warning(self, "Not a polyline", "Select a polyline symbol with vertices.")
            return
        vi = self.canvas.selected_vertex_index
        if vi is None or not (0 <= vi < len(pts)):
            QMessageBox.information(self, "Select vertex", "In Move symbol mode, click a polyline vertex (orange/blue dot) to select it, then delete.")
            return
        if len(pts) <= 2:
            QMessageBox.warning(self, "Cannot delete", "A line needs at least 2 points. Delete the whole symbol instead.")
            return
        self._push_undo()
        del sym.points[vi]
        self.canvas.selected_vertex_index = None
        self._refresh_canvas()
        self._set_status(f"Deleted vertex {vi+1} from symbol #{idx+1}")

    def _duplicate_selected_symbol(self) -> None:
        idx = self._selected_symbol_index()
        if idx is None:
            QMessageBox.warning(self, "No symbol", "Select a symbol/line first.")
            return
        try:
            dx = Decimal(str(self.move_symbol_dx_input.text()).strip() or '0')
            dy = Decimal(str(self.move_symbol_dy_input.text()).strip() or '0')
        except Exception:
            dx, dy = Decimal('0'), Decimal('0')
        src = self._project.symbols[idx]
        self._push_undo()
        import copy
        dup = copy.deepcopy(src)
        pts = getattr(dup, 'points', None) or []
        if pts and (dx != 0 or dy != 0):
            new_pts = []
            for p in pts:
                if not isinstance(p, dict): new_pts.append(p); continue
                np = dict(p)
                try:
                    np['x_karam'] = str(Decimal(str(p.get('x_karam', 0))) + dx)
                    np['y_karam'] = str(Decimal(str(p.get('y_karam', 0))) + dy)
                except Exception:
                    pass
                new_pts.append(np)
            dup.points = new_pts
        self._project.symbols.append(dup)
        self.canvas.selected_symbol_index = len(self._project.symbols) - 1
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Duplicated symbol #{idx+1}")

    def _apply_square_boundary(self) -> None:
        sq = self._get_square(self.canvas.selected_square)
        if sq is None:
            QMessageBox.warning(self, "No selection", "Select a square first.")
            return
        self._push_undo()
        sq.boundary_north = self.boundary_n_cb.isChecked()
        sq.boundary_south = self.boundary_s_cb.isChecked()
        sq.boundary_east = self.boundary_e_cb.isChecked()
        sq.boundary_west = self.boundary_w_cb.isChecked()
        sq.is_partial = self.square_partial_cb.isChecked()
        # boundary cut (straight line)
        side = self.cut_side_input.currentText().strip().lower() if hasattr(self, 'cut_side_input') else 'none'
        dist_text = self.cut_distance_input.text().strip() if hasattr(self, 'cut_distance_input') else ''
        if side and side != 'none' and dist_text:
            try:
                dist = Decimal(dist_text)
                if dist <= 0:
                    raise ValueError("Cut distance must be > 0")
                max_d = self._project.grid.square_height_karams if side in ('north','south') else self._project.grid.square_width_karams
                if dist >= max_d:
                    raise ValueError("Cut distance must be inside the square.")
                sq.cut_side = side
                sq.cut_distance_karams = dist
                sq.is_partial = True
                # also mark that side as boundary
                if side == 'north': sq.boundary_north = True
                if side == 'south': sq.boundary_south = True
                if side == 'east': sq.boundary_east = True
                if side == 'west': sq.boundary_west = True
            except Exception as exc:
                # rollback
                if self._undo._undo:
                    self._undo._undo.pop()
                QMessageBox.warning(self, "Invalid cut", str(exc))
                return
        elif side == 'none':
            sq.cut_side = ''
            sq.cut_distance_karams = None
        self._refresh_canvas()
        self._set_status(f"Updated boundary/partial/cut for square {sq.number}")

    def _clear_square_cut(self) -> None:
        sq = self._get_square(self.canvas.selected_square)
        if sq is None:
            QMessageBox.warning(self, "No selection", "Select a square first.")
            return
        self._push_undo()
        sq.cut_side = ''
        sq.cut_distance_karams = None
        self._refresh_canvas()
        self._set_status(f"Cleared cut for square {sq.number}")

    def _symbol_form_values(self) -> tuple[str, str, str, str, str, Decimal]:
        """Read common symbol fields from the right-side palette."""
        shape = self.symbol_shape_input.currentText().strip() if hasattr(self, 'symbol_shape_input') else "Auto (by type)"
        shape_map = {
            "Auto (by type)": "auto", "Rectangle": "rectangle", "Circle": "circle", "Triangle": "triangle",
            "Diamond": "diamond", "Cross": "cross", "Line": "line", "Star": "star", "Polyline": "polyline",
        }
        try:
            size = Decimal(self.symbol_size_input.text().strip() or "20") if hasattr(self, 'symbol_size_input') else Decimal("20")
            if size <= 0:
                raise ValueError("Size must be > 0")
        except Exception:
            size = Decimal("20")
        return (
            self.symbol_type_input.currentText().strip() or "Other",
            self.symbol_label_input.text().strip(),
            self.symbol_khasra_input.text().strip(),
            self.symbol_color_input.text().strip() or "#333333",
            shape_map.get(shape, "auto"),
            size,
        )

    def _snap_step(self) -> Decimal | None:
        """Return snap step in karams, or None when snap is off."""
        if not hasattr(self, 'snap_enabled_input'):
            return None
        if not self.snap_enabled_input.isChecked():
            return None
        try:
            step = Decimal(str(self.snap_step_input.text()).strip() or '0')
        except Exception:
            return None
        if step <= 0:
            return None
        unit = self.snap_unit_input.currentText().strip().lower() if hasattr(self, 'snap_unit_input') else 'karam'
        if unit.startswith('karam'):
            return _clean_decimal(step)
        # Foot/Meter conversion to karams (explicit factor; default 5.5 ft per karam).
        try:
            feet_per_karam = Decimal(str(self.feet_per_karam_input.text()).strip() or '5.5')
        except Exception:
            feet_per_karam = Decimal('5.5')
        if feet_per_karam <= 0:
            feet_per_karam = Decimal('5.5')
        if unit.startswith('foot') or unit.startswith('feet') or unit == 'ft':
            return _clean_decimal((step / feet_per_karam).quantize(Decimal('0.0001')))
        if unit.startswith('meter'):
            feet = step * Decimal('3.280839895')
            return _clean_decimal((feet / feet_per_karam).quantize(Decimal('0.0001')))
        return _clean_decimal(step)

    def _toggle_point_placement(self, checked: bool) -> None:
        self._set_active_tool('point' if checked else 'select')

    def _toggle_point_placement_from_shortcut(self) -> None:
        self.point_placement_btn.setChecked(not self.point_placement_btn.isChecked())

    def _toggle_snap_enabled(self, checked: bool) -> None:
        """Toolbar toggle for snap on/off (keeps Symbols panel in sync)."""
        if hasattr(self, 'snap_enabled_input'):
            self.snap_enabled_input.blockSignals(True)
            self.snap_enabled_input.setChecked(bool(checked))
            self.snap_enabled_input.blockSignals(False)
        if hasattr(self, 'action_snap'):
            self.action_snap.blockSignals(True)
            self.action_snap.setChecked(bool(checked))
            self.action_snap.blockSignals(False)
        self._on_snap_changed()

    def _on_snap_changed(self, *_args) -> None:
        snap = self._snap_step()
        self.canvas.snap_karams = snap
        # Keep toolbar snap action in sync with panel checkbox.
        if hasattr(self, 'action_snap') and hasattr(self, 'snap_enabled_input'):
            want = bool(self.snap_enabled_input.isChecked())
            self.action_snap.blockSignals(True)
            self.action_snap.setChecked(want)
            self.action_snap.blockSignals(False)
        if self.canvas.point_placement_enabled:
            self.canvas.set_point_placement(True, snap)
        if self.canvas.line_drawing_enabled:
            self.canvas.set_line_drawing(True, snap)
        if getattr(self.canvas, 'symbol_move_enabled', False):
            self.canvas.set_symbol_move(True, snap)
        if getattr(self.canvas, 'vertex_insert_enabled', False):
            self.canvas.set_vertex_insert(True, snap)
        if getattr(self.canvas, 'text_placement_enabled', False):
            self.canvas.set_text_placement(True, snap)
        if getattr(self.canvas, 'corridor_drawing_enabled', False):
            self.canvas.set_corridor_drawing(True, snap)
        if hasattr(self, 'action_snap') and hasattr(self, 'snap_enabled_input'):
            if not self.snap_enabled_input.isChecked():
                self._set_status("Snap OFF (free placement; toolbar 'Snap' to re-enable)")
            elif snap is None:
                self._set_status("Snap ON but step invalid - enter a positive Snap step in Symbols panel")
            else:
                unit = self.snap_unit_input.currentText() if hasattr(self, 'snap_unit_input') else 'Karam'
                self._set_status(f"Snap ON: {snap} karam step ({self.snap_step_input.text() or '?'} {unit})")

    def _toggle_line_drawing(self, checked: bool) -> None:
        self._set_active_tool('line' if checked else 'select')

    def _finish_line_drawing(self) -> None:
        pts = list(getattr(self.canvas, 'draft_line_points', []) or [])
        if len(pts) < 2:
            self._set_status("Add at least 2 points before finishing a line")
            return
        self._on_canvas_line({"points": pts, "finish": True, "square": None, "killa": None})
        self.canvas.draft_line_points = []
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)

    def _cancel_line_drawing(self) -> None:
        self.canvas.draft_line_points = []
        if self.canvas.line_drawing_enabled:
            self.line_draw_btn.setChecked(False)
        else:
            self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
        self._set_status("Line drawing cancelled")

    def _on_canvas_line(self, info: dict) -> None:
        if not info.get('finish'):
            if info.get('cancelled'):
                self._set_status("Line drawing cancelled (need at least 2 points)")
            elif info.get('updated'):
                n = len(getattr(self.canvas, 'draft_line_points', []) or [])
                self._set_status(f"Polyline point removed. {n} draft point(s) remain.")
            return
        points = info.get('points') or []
        if len(points) < 2:
            self._set_status("Line needs at least 2 points")
            return
        shifted = []
        for p in points:
            if isinstance(p, dict):
                x, y = self._apply_ghost_draw_offset(p.get('x_karam', 0), p.get('y_karam', 0))
                q = dict(p)
                q['x_karam'] = str(x)
                q['y_karam'] = str(y)
                shifted.append(q)
            else:
                shifted.append(p)
        points = shifted
        sym_type, label, khasra, color, _shape_val, _size = self._symbol_form_values()
        self._push_undo()
        self._project.symbols.append(VillageSymbol(
            symbol_type=sym_type,
            label=label,
            khasra_no=khasra,
            square_number=info.get('square'),
            killa_number=info.get('killa'),
            points=list(points),
            color=color,
            shape='polyline',
            notes="plain_line",
            layer_id=str(getattr(self._project, 'active_layer_id', '') or ''),
        ))
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Added plain line with {len(points)} points (not a corridor)")

    # ---------- Corridor / Road / Stream / Sam ----------
    def _corridor_decimal(self, text: str, default: Decimal, *, positive: bool = True) -> Decimal:
        try:
            val = Decimal(str(text).strip())
        except Exception:
            return default
        if positive and val <= 0:
            return default
        return val

    def _corridor_form_values(self) -> dict:
        width = self._corridor_decimal(self.corridor_width_input.text(), Decimal("10"))
        interval = self._corridor_decimal(self.corridor_label_interval_input.text(), Decimal("100"))
        pt_text = self.corridor_point_width_input.text().strip()
        pt_width = None
        if pt_text:
            try:
                v = Decimal(pt_text)
                if v > 0:
                    pt_width = v
            except Exception:
                pass
        return {
            "corridor_type": self.corridor_type_input.currentText(),
            "name": self.corridor_name_input.text().strip(),
            "number": self.corridor_number_input.text().strip(),
            "width": width,
            "point_width": pt_width,
            "color": self.corridor_color_input.text().strip() or "#7C5A2B",
            "interval": interval,
            "storage": "symbol" if self.corridor_storage_input.currentIndex() == 1 else "corridor",
        }

    def _next_corridor_number(self) -> str:
        used = {str(getattr(c, 'number', '') or '') for c in getattr(self._project, 'corridors', [])}
        for sym in getattr(self._project, 'symbols', []):
            if (sym.symbol_type or '').lower() in {'road', 'stream', 'sam', 'drainage', 'bemean/sam'}:
                used.add(str(sym.khasra_no or '').strip())
        n = 1
        while str(n) in used:
            n += 1
        return str(n)

    def _toggle_corridor_drawing(self, checked: bool) -> None:
        self._set_active_tool('corridor' if checked else 'select')
        if checked:
            self._set_status("Corridor drawing ON: left-click map to add points; right-click/double-click or 'Finish corridor' to save. For per-killa entry, use the form below and 'Add corridor point(s) for selected killa'.")

    def _finish_corridor(self) -> None:
        pts = list(getattr(self.canvas, 'draft_corridor_points', []) or [])
        if len(pts) < 2:
            self._set_status("Add at least 2 corridor points before finishing")
            return
        self._on_corridor_canvas_points({"points": pts, "finish": True})
        self._refresh_corridor_points_list()

    def _cancel_corridor(self) -> None:
        self.canvas.draft_corridor_points = []
        self.corridor_draw_btn.blockSignals(True)
        self.corridor_draw_btn.setChecked(False)
        self.corridor_draw_btn.blockSignals(False)
        self.canvas.set_corridor_drawing(False)
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status("Corridor cancelled")

    def _on_corridor_canvas_points(self, info: dict) -> None:
        from shajra.models.project import CorridorFeature, CorridorPoint, VillageSymbol
        if not info.get('finish'):
            if info.get('cancelled'):
                self._set_status("Corridor cancelled (need at least 2 points)")
                self._refresh_corridor_points_list()
            elif info.get('added'):
                n = len(getattr(self.canvas, 'draft_corridor_points', []) or [])
                self._refresh_corridor_points_list()
                self._set_status(f"Corridor point #{n} added. Backspace removes last point; middle-drag pans; right-click/double-click or 'Finish corridor' when done.")
            elif info.get('updated'):
                n = len(getattr(self.canvas, 'draft_corridor_points', []) or [])
                self._refresh_corridor_points_list()
                self._set_status(f"Corridor point removed. {n} draft point(s) remain.")
            return
        pts = list(info.get('points') or [])
        if len(pts) < 2:
            self._set_status("Corridor needs at least 2 points")
            return
        shifted_pts = []
        for p in pts:
            if isinstance(p, dict):
                x, y = self._apply_ghost_draw_offset(p.get('x_karam', 0), p.get('y_karam', 0))
                q = dict(p)
                q['x_karam'] = str(x)
                q['y_karam'] = str(y)
                shifted_pts.append(q)
            else:
                shifted_pts.append(p)
        pts = shifted_pts
        vals = self._corridor_form_values()
        number = vals['number'] or self._next_corridor_number()
        label = f"{vals['name'] or vals['corridor_type']} {number}".strip()
        self._push_undo()
        fill_enabled = bool(getattr(self, 'corridor_fill_checkbox', None) and self.corridor_fill_checkbox.isChecked())
        if vals['storage'] == 'symbol':
            self._project.symbols.append(VillageSymbol(
                symbol_type=vals['corridor_type'],
                label=label,
                khasra_no=number,
                points=list(pts),
                color=vals['color'],
                shape='polyline',
                notes=self._corridor_notes_for_symbol(vals['width'], vals['interval'], fill_enabled),
                layer_id=str(getattr(self._project, 'active_layer_id', '') or ''),
            ))
            self._refresh_symbols_list()
        else:
            cpoints = []
            for i, p in enumerate(pts):
                w = vals['point_width'] if i == len(pts) - 1 and vals['point_width'] is not None else None
                cpoints.append(CorridorPoint(
                    x_karam=self._corridor_decimal(p.get('x_karam'), Decimal('0'), positive=False),
                    y_karam=self._corridor_decimal(p.get('y_karam'), Decimal('0'), positive=False),
                    width_karam=w,
                ))
            self._project.corridors.append(CorridorFeature(
                corridor_type=vals['corridor_type'],
                name=vals['name'],
                number=number,
                width_karam=vals['width'],
                color=vals['color'],
                label_interval_karams=vals['interval'],
                points=cpoints,
                storage_mode='corridor',
                layer_id=str(getattr(self._project, 'active_layer_id', '') or ''),
                fill_enabled=fill_enabled,
            ))
            self.corridor_number_input.setText(number)
            self._refresh_corridors_list()
        self.corridor_point_width_input.clear()
        self.canvas.draft_corridor_points = []
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status(f"Added corridor {label} (width {vals['width']} karam, {len(pts)} points)")

    def _update_corridor_second_edge_preview(self) -> None:
        try:
            first = Decimal(str(self.corridor_killa_start_input.text()).strip() or "0")
            width = self._corridor_decimal(self.corridor_width_input.text(), Decimal("10"))
            self.corridor_killa_end_input.setText(str(first + width))
        except Exception:
            self.corridor_killa_end_input.setText("")

    def _refresh_corridor_points_list(self) -> None:
        table = getattr(self, "corridor_points_list", None)
        if table is None:
            return
        points = list(getattr(self.canvas, "draft_corridor_points", []) or [])
        table.setRowCount(len(points))
        for row, p in enumerate(points):
            table.setItem(row, 0, QTableWidgetItem(str(p.get("x_karam", ""))))
            table.setItem(row, 1, QTableWidgetItem(str(p.get("y_karam", ""))))
            table.setItem(row, 2, QTableWidgetItem(str(p.get("width_karam", ""))))
            src = "killa" if p.get("square") is not None or p.get("source") == "killa" else "map"
            table.setItem(row, 3, QTableWidgetItem(src))
        table.resizeColumnsToContents()

    def _selected_corridor_draft_row(self) -> int:
        table = getattr(self, "corridor_points_list", None)
        if table is None:
            return -1
        row = table.currentRow()
        return row if row >= 0 else -1

    def _delete_selected_corridor_draft_point(self) -> None:
        row = self._selected_corridor_draft_row()
        pts = list(getattr(self.canvas, "draft_corridor_points", []) or [])
        if not (0 <= row < len(pts)):
            QMessageBox.information(self, "Corridor points", "Select a draft point row to delete.")
            return
        del pts[row]
        self.canvas.draft_corridor_points = pts
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status(f"Deleted corridor draft point #{row + 1}")

    def _update_selected_corridor_draft_point(self) -> None:
        row = self._selected_corridor_draft_row()
        pts = list(getattr(self.canvas, "draft_corridor_points", []) or [])
        if not (0 <= row < len(pts)):
            QMessageBox.information(self, "Corridor points", "Select a draft point row to update.")
            return
        table = self.corridor_points_list
        def cell(c):
            item = table.item(row, c)
            return "" if item is None else item.text().strip()
        try:
            x = Decimal(cell(0))
            y = Decimal(cell(1))
        except Exception:
            QMessageBox.warning(self, "Corridor points", "X and Y must be valid numbers (karams).")
            return
        wtxt = cell(2)
        pt = dict(pts[row])
        pt["x_karam"] = str(x)
        pt["y_karam"] = str(y)
        if wtxt:
            try:
                pt["width_karam"] = str(Decimal(wtxt))
            except Exception:
                QMessageBox.warning(self, "Corridor points", "Width must be blank or a valid number.")
                return
        else:
            pt.pop("width_karam", None)
        pts[row] = pt
        self.canvas.draft_corridor_points = pts
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status(f"Updated corridor draft point #{row + 1}")

    def _load_selected_corridor_points_to_draft(self) -> None:
        entries = self._corridor_entries()
        idx = self._selected_corridor_index()
        corridor = self._corridor_feature_from_entry(entries[idx]) if idx is not None else None
        if corridor is None:
            QMessageBox.information(self, "Corridor points", "Select a corridor first (or switch Storage mode to match).")
            return
        pts = []
        for p in corridor.points:
            d = {"x_karam": str(p.x_karam), "y_karam": str(p.y_karam), "source": "loaded"}
            if p.width_karam is not None:
                d["width_karam"] = str(p.width_karam)
            pts.append(d)
        self.canvas.draft_corridor_points = pts
        self.corridor_name_input.setText(corridor.name or "")
        self.corridor_number_input.setText(corridor.number or "")
        self.corridor_width_input.setText(str(corridor.width_karam))
        self.corridor_label_interval_input.setText(str(corridor.label_interval_karams))
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status(f"Loaded {len(pts)} corridor points into draft. Edit points, then delete old corridor and click Finish corridor to save changes.")

    def _corridor_per_killa_point(self, side: str, measure_from: str, first_edge: Decimal, width: Decimal):
        """Return (centerline_point_dict, first_edge, second_edge, description)."""
        from shajra.services.geometry_service import killa_polygon_points
        sq_no = self.canvas.selected_square
        killa_no = self.canvas.selected_killa
        if sq_no is None or killa_no is None:
            raise ValueError("Select a killa on the canvas first.")
        square = next((s for s in self._project.squares if str(s.number) == str(sq_no)), None)
        if square is None:
            raise ValueError("Selected square not found.")
        killa = next((k for k in square.killas if str(k.number) == str(killa_no)), None)
        if killa is None:
            raise ValueError("Selected killa not found.")
        poly = killa_polygon_points(killa, self._project.grid)
        if not poly:
            raise ValueError("Selected killa has no geometry.")
        xs = [float(p[0]) for p in poly]; ys = [float(p[1]) for p in poly]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        sx = float(square.grid_col) * float(self._project.grid.square_width_karams)
        sy = float(square.grid_row) * float(self._project.grid.square_height_karams)
        side = side.lower()
        measure_from = measure_from.lower()
        second_edge = first_edge + width
        center_offset = float(first_edge + (width / Decimal("2")))

        # Normalize measure_from to valid axis for the crossing side.
        if side in ("north", "south"):
            if measure_from not in ("west", "east"):
                measure_from = "west"
            x = (sx + minx + center_offset) if measure_from == "west" else (sx + maxx - center_offset)
            y = sy + (miny if side == "north" else maxy)
            axis_desc = f"{side} side, measured from {measure_from}"
        else:  # east/west
            if measure_from not in ("north", "south"):
                measure_from = "north"
            y = (sy + miny + center_offset) if measure_from == "north" else (sy + maxy - center_offset)
            x = sx + (minx if side == "west" else maxx)
            axis_desc = f"{side} side, measured from {measure_from}"

        pt = {
            "x_karam": str(Decimal(str(x))),
            "y_karam": str(Decimal(str(y))),
            "square": sq_no,
            "killa": str(killa_no),
            "source": "killa",
            "edge1": str(first_edge),
            "edge2": str(second_edge),
        }
        desc = f"sq {square.number} killa {killa_no} ({axis_desc}, edge1={first_edge}, edge2={second_edge}, width={width})"
        return pt, first_edge, second_edge, desc

    def _on_corridor_step_mode_changed(self) -> None:
        corner_mode = self.corridor_step_mode_input.currentText() == 'Corner offset'
        if hasattr(self, 'corridor_corner_widget'):
            self.corridor_corner_widget.setVisible(corner_mode)
        if hasattr(self, 'corridor_corner_preview_label'):
            self._update_corner_offset_preview()

    def _update_corner_offset_preview(self) -> None:
        """Refresh dynamic side labels and computed corner-anchor segment length."""
        if not hasattr(self, 'corridor_corner_preview_label'):
            return
        corner = str(self.corridor_corner_input.currentText()).split(' ')[0].upper()
        layout = {
            'NW': ('North offset from NW → East', 'West offset from NW → South'),
            'NE': ('North offset from NE → West', 'East offset from NE → South'),
            'SE': ('South offset from SE → West', 'East offset from SE → North'),
            'SW': ('South offset from SW → East', 'West offset from SW → North'),
        }.get(corner, ('First side offset', 'Second side offset'))
        self.corridor_corner_label1.setText(f"{layout[0]} (karam)")
        self.corridor_corner_label2.setText(f"{layout[1]} (karam)")
        try:
            from shajra.services.corridor_service import corner_offset_geometry
            from shajra.services.geometry_service import killa_polygon_points
            sq_no = self.canvas.selected_square
            killa_no = self.canvas.selected_killa
            square = next((s for s in self._project.squares if str(s.number) == str(sq_no)), None) if sq_no is not None else None
            killa = next((k for k in square.killas if str(k.number) == str(killa_no)), None) if (square is not None and killa_no is not None) else None
            if square is None or killa is None:
                self.corridor_corner_preview_label.setText(f"{corner}: select a killa to preview")
                return
            off1 = self._corridor_decimal(self.corridor_corner_offset1_input.text(), Decimal('0'), positive=False)
            off2 = self._corridor_decimal(self.corridor_corner_offset2_input.text(), Decimal('0'), positive=False)
            seg_len = self.corridor_corner_length_input.text().strip() or None
            a, b, length, desc = corner_offset_geometry(
                killa_polygon_points(killa, self._project.grid),
                (Decimal(str(square.grid_col)) * self._project.grid.square_width_karams,
                 Decimal(str(square.grid_row)) * self._project.grid.square_height_karams),
                corner, off1, off2, Decimal(seg_len) if seg_len else None,
            )
            self.corridor_corner_preview_label.setText(f"{desc} | anchors ({a[0]:.1f},{a[1]:.1f}) → ({b[0]:.1f},{b[1]:.1f})")
        except Exception as e:
            self.corridor_corner_preview_label.setText(f"{corner}: {e}")

    def _add_corridor_corner_step(self) -> None:
        """Append two edge-anchored centerline points for a corner-offset entry."""
        from shajra.services.corridor_service import corner_offset_geometry
        from shajra.services.geometry_service import killa_polygon_points
        sq_no = self.canvas.selected_square
        killa_no = self.canvas.selected_killa
        if sq_no is None or killa_no is None:
            raise ValueError("Select a killa on the canvas first.")
        square = next((s for s in self._project.squares if str(s.number) == str(sq_no)), None)
        if square is None:
            raise ValueError("Selected square not found.")
        killa = next((k for k in square.killas if str(k.number) == str(killa_no)), None)
        if killa is None:
            raise ValueError("Selected killa not found.")
        corner = str(self.corridor_corner_input.currentText()).split(' ')[0].upper()
        off1 = self._corridor_decimal(self.corridor_corner_offset1_input.text(), Decimal('0'), positive=False)
        off2 = self._corridor_decimal(self.corridor_corner_offset2_input.text(), Decimal('0'), positive=False)
        seg_text = self.corridor_corner_length_input.text().strip()
        seg_len = Decimal(seg_text) if seg_text else None
        origin = (Decimal(str(square.grid_col)) * self._project.grid.square_width_karams,
                  Decimal(str(square.grid_row)) * self._project.grid.square_height_karams)
        a, b, length, desc = corner_offset_geometry(
            killa_polygon_points(killa, self._project.grid), origin, corner, off1, off2, seg_len
        )
        vals = self._corridor_form_values()
        pts = []
        for p in (a, b):
            item = {
                "x_karam": str(p[0]),
                "y_karam": str(p[1]),
                "square": sq_no,
                "killa": str(killa_no),
                "source": "corner",
                "corner": corner,
                "offset1": str(off1),
                "offset2": str(off2),
                "segment_length": str(length),
            }
            if vals['point_width'] is not None:
                item['width_karam'] = str(vals['point_width'])
            pts.append(item)
        return pts, desc

    def _add_corridor_killa_step(self) -> None:
        """Append per-killa corridor centerline point(s) to the draft."""
        if self.corridor_step_mode_input.currentText() == 'Corner offset':
            try:
                pts, desc = self._add_corridor_corner_step()
            except Exception as e:
                QMessageBox.warning(self, "Corridor corner step", str(e))
                return
            draft = list(getattr(self.canvas, 'draft_corridor_points', []) or [])
            draft.extend(pts)
            self.canvas.draft_corridor_points = draft
            self.canvas.draft_corridor_redo = []
            self.corridor_point_width_input.clear()
            self._refresh_corridor_points_list()
            self._refresh_canvas()
            self._set_status(f"Added corner-offset corridor points: {desc}")
            return
        try:
            width = self._corridor_decimal(self.corridor_width_input.text(), Decimal('10'))
            first_edge = self._corridor_decimal(self.corridor_killa_start_input.text(), Decimal('0'), positive=False)
            pt, _e1, e2, desc = self._corridor_per_killa_point(
                self.corridor_killa_side_input.currentText(),
                self.corridor_measure_from_input.currentText(),
                first_edge,
                width,
            )
        except Exception as e:
            QMessageBox.warning(self, "Corridor step", str(e))
            return

        vals = self._corridor_form_values()
        if vals['point_width'] is not None:
            pt['width_karam'] = str(vals['point_width'])
        draft = list(getattr(self.canvas, 'draft_corridor_points', []) or [])
        draft.append(pt)
        self.canvas.draft_corridor_points = draft
        self.corridor_killa_end_input.setText(str(e2))
        self.corridor_point_width_input.clear()
        self._refresh_corridor_points_list()
        self._refresh_canvas()
        self._set_status(f"Added corridor point: {desc}")

    def _corridor_cut_method(self) -> str:
        txt = self.corridor_cut_method_input.currentText() if hasattr(self, "corridor_cut_method_input") else "Centerline"
        if txt.lower().startswith("detailed"):
            return "detailed"
        if txt.lower().startswith("merged"):
            return "merged"
        return "centerline"

    def _corridor_active_feature(self):
        entry = self._corridor_selected_entry()
        return None if entry is None else self._corridor_feature_from_entry(entry)

    def _format_corridor_area(self, corridor) -> str:
        from core.area_engine import AreaSettings, LandArea
        from shajra.services.corridor_service import corridor_area_sq_karams
        area_sqk = corridor_area_sq_karams(corridor)
        settings = AreaSettings()
        unit = self.corridor_area_unit_input.currentText() if hasattr(self, 'corridor_area_unit_input') else 'K-M-F'
        try:
            area_obj = LandArea(Decimal(str(area_sqk)) * (settings.feet_per_karam * settings.feet_per_karam))
        except Exception:
            return f"{area_sqk:.2f} sq.karams"
        if unit == 'Square Karams':
            return f"{area_sqk:.2f} sq.karams"
        if unit == 'Kanal-Marla-Sarsai':
            return area_obj.format_sarsahi(settings)
        if unit == 'Acres':
            acres = area_obj.square_feet / Decimal('43560')
            return f"{acres:.3f} acres"
        return area_obj.format(settings)

    def _preview_corridor_impact(self) -> None:
        from shajra.models.project import CorridorFeature, CorridorPoint
        from shajra.services.corridor_service import compute_corridor_impacts
        c = None
        draft = list(getattr(self.canvas, 'draft_corridor_points', []) or [])
        if len(draft) >= 2:
            vals = self._corridor_form_values()
            c = CorridorFeature(
                corridor_type=vals['corridor_type'], name=vals['name'],
                number=vals['number'] or 'draft', width_karam=vals['width'],
                color=vals['color'], label_interval_karams=vals['interval'],
                points=[CorridorPoint(
                    x_karam=self._corridor_decimal(p.get('x_karam'), Decimal('0'), positive=False),
                    y_karam=self._corridor_decimal(p.get('y_karam'), Decimal('0'), positive=False),
                    width_karam=self._corridor_decimal(p.get('width_karam'), Decimal('0')) if p.get('width_karam') else None,
                ) for p in draft],
            )
        else:
            c = self._corridor_active_feature()
        if c is None:
            QMessageBox.information(self, "Corridor remaining karams", "Draw or select a corridor first.")
            return
        impacts = compute_corridor_impacts(self._project, c, cut_method=self._corridor_cut_method())
        area_text = self._format_corridor_area(c)
        lines = [f"Corridor {c.name or c.corridor_type} {c.number}: width {c.width_karam} karam | total area {area_text}"]
        overlays = []
        for imp in impacts:
            lines.append(f"Sq {imp.square_number} / Killa {imp.killa_number}: remaining {imp.remaining_karams_text}")
            sq = next((s for s in self._project.squares if str(s.number) == str(imp.square_number)), None)
            ki = next((k for k in sq.killas if str(k.number) == str(imp.killa_number)), None) if sq else None
            if sq is not None and ki is not None:
                from shajra.services.geometry_service import killa_polygon_points
                poly = killa_polygon_points(ki, self._project.grid)
                cx = sum(float(p[0]) for p in poly) / len(poly) + float(sq.grid_col) * float(self._project.grid.square_width_karams)
                cy = sum(float(p[1]) for p in poly) / len(poly) + float(sq.grid_row) * float(self._project.grid.square_height_karams)
                overlays.append((cx, cy, f"rem {imp.remaining_karams_text}"))
        if len(lines) == 1:
            lines.append("No killas intersected.")
        self.corridor_impact_text.setPlainText("\n".join(lines))
        self.canvas.corridor_impact_overlays = overlays
        self._refresh_canvas()
        self._set_status(f"Corridor impact preview: {len(impacts)} killa(s)")

    def _apply_corridor_cut(self) -> None:
        """Explicitly split affected killa polygons into remaining parts and corridor strip."""
        from shajra.services.corridor_service import compute_corridor_impacts
        c = self._corridor_active_feature()
        if c is None:
            QMessageBox.information(self, "Apply corridor cut", "Draw or select a corridor first.")
            return
        impacts = compute_corridor_impacts(self._project, c, cut_method=self._corridor_cut_method())
        if not impacts:
            QMessageBox.information(self, "Apply corridor cut", "This corridor does not intersect any killa.")
            return
        applied = 0
        summary: list[str] = []
        self._push_undo()
        corridor_label = f"{c.name or c.corridor_type} {c.number}".strip()
        from shajra.models.project import Killa
        for imp in impacts:
            if not imp.remaining_parts and not imp.corridor_parts:
                continue
            sq = next((s for s in self._project.squares if str(s.number) == str(imp.square_number)), None)
            if sq is None:
                continue
            ki = next((k for k in sq.killas if str(k.number) == str(imp.killa_number)), None)
            if ki is None:
                continue
            base = str(ki.number)
            existing = {str(k.number) for k in sq.killas}
            def _bbox_meta(part):
                xs = [p[0] for p in part]; ys = [p[1] for p in part]
                return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)

            if imp.remaining_parts:
                first_part = imp.remaining_parts[0]
                ki.polygon_points = [{"x": str(x), "y": str(y)} for x, y in first_part]
                ki.x_offset_karams, ki.y_offset_karams, ki.width_karams, ki.height_karams = _bbox_meta(first_part)
                ki.is_partial = True
                ki.notes = (ki.notes + f" | Corridor cut: {corridor_label}").strip(" |")
                extras = list(enumerate(imp.remaining_parts[1:], start=1))
            else:
                # Corridor covers whole killa: keep killa but mark as corridor-affected.
                ki.is_partial = True
                ki.notes = (ki.notes + f" | Covered by corridor: {corridor_label}").strip(" |")
                extras = []
            # By default do NOT create corridor-strip killas (prevents extra divisions).
            # The corridor object/overlay already represents the corridor area.
            next_idx = len(imp.remaining_parts) + 1
            for suffix, part in extras:
                label_no = str(suffix)
                while f"{base}-{label_no}" in existing:
                    next_idx += 1
                    label_no = str(next_idx)
                existing.add(f"{base}-{label_no}")
                ox, oy, w, h = _bbox_meta(part)
                new_k = Killa(
                    number=f"{base}-{label_no}",
                    name=ki.name,
                    row=ki.row, col=ki.col,
                    width_karams=w, height_karams=h,
                    is_partial=True, parent_number=base,
                    notes=ki.notes,
                    x_offset_karams=ox, y_offset_karams=oy,
                    polygon_points=[{"x": str(x), "y": str(y)} for x, y in part],
                )
                sq.killas.append(new_k)
            summary.append(f"Sq {sq.number} / Killa {base}: remaining {imp.remaining_karams_text}")
            applied += 1
        self.corridor_impact_text.setPlainText(
            f"Applied corridor cut: {corridor_label}\n" + "\n".join(summary)
        )
        self.canvas.corridor_impact_overlays = []
        self._refresh_canvas()
        self._set_status(f"Applied corridor cut to {applied} killa(s)")

    _CORRIDOR_TYPES = {"road", "stream", "sam", "drainage", "other"}

    def _is_corridor_symbol(self, sym) -> bool:
        if (getattr(sym, 'shape', '') or '').lower() != 'polyline':
            return False
        notes = str(getattr(sym, 'notes', '') or '')
        return notes.startswith("width=") or (getattr(sym, 'symbol_type', '') or '').strip().lower() in self._CORRIDOR_TYPES

    def _corridor_entries(self) -> list[tuple[str, object]]:
        entries: list[tuple[str, object]] = []
        for c in getattr(self._project, 'corridors', []) or []:
            entries.append(('corridor', c))
        for sym in getattr(self._project, 'symbols', []) or []:
            if self._is_corridor_symbol(sym):
                entries.append(('symbol', sym))
        return entries

    @staticmethod
    def _corridor_notes_values(notes: str) -> tuple[Decimal | None, Decimal | None]:
        width = None
        interval = None
        for token in str(notes or '').split(';'):
            token = token.strip()
            if token.startswith('width='):
                try:
                    width = Decimal(token.split('=', 1)[1].replace('karam', '').strip())
                except Exception:
                    pass
            elif token.startswith('interval='):
                try:
                    interval = Decimal(token.split('=', 1)[1].replace('karam', '').strip())
                except Exception:
                    pass
        return width, interval

    def _corridor_feature_from_entry(self, entry: tuple[str, object]):
        from shajra.models.project import CorridorFeature, CorridorPoint
        kind, obj = entry
        if kind == 'corridor':
            return obj
        width, interval = self._corridor_notes_values(getattr(obj, 'notes', ''))
        number = str(getattr(obj, 'khasra_no', '') or '')
        label = str(getattr(obj, 'label', '') or '')
        name = label[:-len(number)].strip() if number and label.endswith(number) else label
        pts = []
        for p in getattr(obj, 'points', []) or []:
            if not isinstance(p, dict):
                continue
            pts.append(CorridorPoint(
                x_karam=self._corridor_decimal(p.get('x_karam'), Decimal('0'), positive=False),
                y_karam=self._corridor_decimal(p.get('y_karam'), Decimal('0'), positive=False),
            ))
        return CorridorFeature(
            corridor_type=obj.symbol_type or 'Road',
            name=name,
            number=number,
            width_karam=width or Decimal('10'),
            color=getattr(obj, 'color', '#7C5A2B') or '#7C5A2B',
            label_interval_karams=interval or Decimal('100'),
            points=pts,
            storage_mode='symbol',
        )

    def _selected_corridor_index(self) -> int | None:
        idx = getattr(self, 'selected_corridor_index', None)
        entries = self._corridor_entries()
        if idx is None or not (0 <= int(idx) < len(entries)):
            return None
        return int(idx)

    def _corridor_selected_entry(self) -> tuple[str, object] | None:
        entries = self._corridor_entries()
        if not entries:
            return None
        idx = self._selected_corridor_index()
        if idx is not None:
            return entries[idx]
        return entries[-1]

    @staticmethod
    def _corridor_entry_label(kind: str, obj) -> str:
        if kind == 'corridor':
            label = f"{obj.name or obj.corridor_type} {obj.number}".strip() or "(unnamed)"
            return f"[Corridor] {label}"
        label = f"{obj.label or obj.symbol_type} {obj.khasra_no or ''}".strip() or "(unnamed)"
        return f"[Symbol] {label}"

    def _refresh_corridors_list(self) -> None:
        combo = getattr(self, 'corridors_list', None)
        if combo is None:
            return
        entries = self._corridor_entries()
        prev = getattr(self, 'selected_corridor_index', combo.currentIndex())
        combo.blockSignals(True)
        combo.clear()
        for kind, obj in entries:
            combo.addItem(self._corridor_entry_label(kind, obj))
        if prev is not None and 0 <= int(prev) < combo.count():
            combo.setCurrentIndex(int(prev))
        combo.blockSignals(False)
        self._refresh_ghost_corridors_list()
        if self._selected_corridor_index() is not None:
            self._on_corridor_selected(self._selected_corridor_index())
        elif entries:
            self._on_corridor_selected(len(entries) - 1)

    def _refresh_ghost_corridors_list(self) -> None:
        lst = getattr(self, 'ghost_corridor_list', None)
        if lst is None:
            return
        entries = self._corridor_entries()
        sel = self._selected_corridor_index()
        lst.blockSignals(True)
        lst.clear()
        for kind, obj in entries:
            lst.addItem(self._corridor_entry_label(kind, obj))
        if sel is not None and 0 <= sel < lst.count():
            lst.setCurrentRow(sel)
        elif lst.count():
            lst.setCurrentRow(-1)
        lst.blockSignals(False)

    def _on_ghost_source_changed(self, _index: int = 0) -> None:
        show = bool(hasattr(self, 'ghost_source_combo') and self.ghost_source_combo.currentText() == 'Selected corridor')
        for attr in ('ghost_corridor_list_label', 'ghost_corridor_list'):
            if hasattr(self, attr):
                getattr(self, attr).setVisible(show)
        if show:
            self._refresh_ghost_corridors_list()

    def _on_ghost_corridor_selected(self, row: int) -> None:
        entries = self._corridor_entries()
        if not (0 <= row < len(entries)):
            return
        if row == self._selected_corridor_index():
            return
        self._on_corridor_selected(row)

    def _on_canvas_corridor_selected(self, index: int | None) -> None:
        self.selected_corridor_index = index
        self.canvas.selected_corridor_index = index
        combo = getattr(self, 'corridors_list', None)
        if combo is not None:
            combo.blockSignals(True)
            if index is not None and 0 <= int(index) < combo.count():
                combo.setCurrentIndex(int(index))
            combo.blockSignals(False)
        if index is not None:
            self._on_corridor_selected(int(index))
        else:
            self._refresh_ghost_corridors_list()

    def _on_corridor_selected(self, index: int) -> None:
        entries = self._corridor_entries()
        if not (0 <= index < len(entries)):
            return
        self.selected_corridor_index = index
        self.canvas.selected_corridor_index = index
        combo = getattr(self, 'corridors_list', None)
        if combo is not None and combo.currentIndex() != index:
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        lst = getattr(self, 'ghost_corridor_list', None)
        if lst is not None and lst.currentRow() != index and 0 <= index < lst.count():
            lst.blockSignals(True)
            lst.setCurrentRow(index)
            lst.blockSignals(False)
        kind, obj = entries[index]
        val = self._corridor_feature_from_entry(entries[index])
        self.corridor_storage_input.blockSignals(True)
        self.corridor_storage_input.setCurrentIndex(1 if kind == 'symbol' else 0)
        self.corridor_storage_input.blockSignals(False)
        self.corridor_type_input.setCurrentText(val.corridor_type)
        self.corridor_name_input.setText(val.name)
        self.corridor_number_input.setText(val.number)
        self.corridor_width_input.setText(str(val.width_karam))
        self.corridor_color_input.setText(val.color)
        self.corridor_label_interval_input.setText(str(val.label_interval_karams))
        if hasattr(self, 'corridor_fill_checkbox'):
            self.corridor_fill_checkbox.blockSignals(True)
            self.corridor_fill_checkbox.setChecked(bool(getattr(val, 'fill_enabled', True)))
            self.corridor_fill_checkbox.blockSignals(False)
        self._refresh_canvas()

    def _corridor_notes_for_symbol(self, width: Decimal, interval: Decimal, fill_enabled: bool) -> str:
        parts = [f"width={width} karam", f"interval={interval} karam"]
        if not fill_enabled:
            parts.append("fill=0")
        return "; ".join(parts)

    def _apply_corridor_properties(self) -> None:
        """Apply corridor form fields to the selected corridor (fixes stale type/style after edits)."""
        entry = self._corridor_selected_entry()
        if entry is None:
            QMessageBox.warning(self, "Corridor", "Select a corridor first.")
            return
        vals = self._corridor_form_values()
        interval = vals['interval']
        width = vals['width']
        fill_enabled = bool(getattr(self, 'corridor_fill_checkbox', None) and self.corridor_fill_checkbox.isChecked())
        kind, obj = entry
        self._push_undo()
        if kind == 'corridor':
            obj.corridor_type = vals['corridor_type']
            obj.name = vals['name']
            obj.number = vals['number'] or obj.number
            obj.width_karam = width
            obj.color = vals['color']
            obj.label_interval_karams = interval
            obj.fill_enabled = fill_enabled
        else:
            obj.symbol_type = vals['corridor_type']
            number = vals['number'] or str(getattr(obj, 'khasra_no', '') or '')
            obj.khasra_no = number
            obj.label = f"{vals['name'] or vals['corridor_type']} {number}".strip()
            obj.color = vals['color']
            obj.notes = self._corridor_notes_for_symbol(width, interval, fill_enabled)
        self._refresh_corridors_list()
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status("Applied corridor properties to selected corridor")

    def _update_selected_corridor_label_interval(self) -> None:
        entry = self._corridor_selected_entry()
        if entry is None:
            return
        interval = self._corridor_decimal(self.corridor_label_interval_input.text(), Decimal('100'))
        self.corridor_label_interval_input.setText(str(interval))
        kind, obj = entry
        if kind == 'corridor':
            if obj.label_interval_karams == interval:
                return
            self._push_undo()
            obj.label_interval_karams = interval
        else:
            width, _old = self._corridor_notes_values(getattr(obj, 'notes', ''))
            fill_enabled = ('fill=0' not in str(getattr(obj, 'notes', '') or '').lower() and 'no_fill' not in str(getattr(obj, 'notes', '') or '').lower())
            new_notes = self._corridor_notes_for_symbol(width or Decimal('10'), interval, fill_enabled)
            if (obj.notes or '') == new_notes:
                return
            self._push_undo()
            obj.notes = new_notes
        self._refresh_canvas()
        self._set_status(f"Label interval set to {interval} karam for selected corridor")

    def _on_corridor_storage_changed(self, index: int) -> None:
        """Convert the selected corridor between Corridor list and Village symbol."""
        entry = self._corridor_selected_entry()
        if entry is None:
            return
        target = 'symbol' if index == 1 else 'corridor'
        kind, obj = entry
        if kind == target:
            return
        from shajra.models.project import CorridorFeature, CorridorPoint, VillageSymbol
        feat = self._corridor_feature_from_entry(entry)
        self._push_undo()
        if target == 'symbol':
            self._project.corridors.remove(obj)
            self._project.symbols.append(VillageSymbol(
                symbol_type=feat.corridor_type,
                label=f"{feat.name or feat.corridor_type} {feat.number}".strip(),
                khasra_no=feat.number,
                points=[{"x_karam": str(p.x_karam), "y_karam": str(p.y_karam)} for p in feat.points],
                color=feat.color,
                shape='polyline',
                notes=self._corridor_notes_for_symbol(feat.width_karam, feat.label_interval_karams, bool(getattr(feat, 'fill_enabled', True))),
                layer_id=str(getattr(feat, 'layer_id', '') or getattr(self._project, 'active_layer_id', '') or ''),
            ))
            self._refresh_symbols_list()
        else:
            self._project.symbols.remove(obj)
            self._project.corridors.append(CorridorFeature(
                corridor_type=feat.corridor_type,
                name=feat.name,
                number=feat.number,
                width_karam=feat.width_karam,
                color=feat.color,
                label_interval_karams=feat.label_interval_karams,
                points=[CorridorPoint(x_karam=p.x_karam, y_karam=p.y_karam, width_karam=p.width_karam) for p in feat.points],
                notes=feat.notes,
                fill_enabled=bool(getattr(feat, 'fill_enabled', True)),
                storage_mode='corridor',
                layer_id=str(getattr(feat, 'layer_id', '') or getattr(self._project, 'active_layer_id', '') or ''),
            ))
            self._refresh_symbols_list()
        self.selected_corridor_index = None
        self._refresh_corridors_list()
        self._refresh_canvas()
        self._set_status(f"Converted selected corridor to {self.corridor_storage_input.currentText()}")

    def _delete_selected_corridor(self) -> None:
        entries = self._corridor_entries()
        if not entries:
            return
        idx = getattr(self, 'selected_corridor_index', None)
        if idx is None or not (0 <= idx < len(entries)):
            idx = len(entries) - 1
        kind, obj = entries[idx]
        self._push_undo()
        if kind == 'corridor':
            self._project.corridors.remove(obj)
        else:
            self._project.symbols.remove(obj)
            self._refresh_symbols_list()
        self.selected_corridor_index = None
        self._refresh_corridors_list()
        self._refresh_canvas()
        self._set_status("Corridor deleted")

    def _on_canvas_point(self, info: dict) -> None:
        """Add a symbol at an exact, snapped karam coordinate."""
        x_karam = info.get("x_karam")
        y_karam = info.get("y_karam")
        if x_karam is None or y_karam is None:
            return
        x_karam, y_karam = self._apply_ghost_draw_offset(x_karam, y_karam)
        sym_type, label, khasra, color, shape_val, size = self._symbol_form_values()
        step = self._snap_step()
        point = {
            "x_karam": str(x_karam),
            "y_karam": str(y_karam),
            "snap_karams": "" if step is None else str(step),
            "size_karams": str(size),
        }
        self._push_undo()
        self._project.symbols.append(
            VillageSymbol(
                symbol_type=sym_type,
                label=label,
                khasra_no=khasra,
                square_number=info.get("square"),
                killa_number=info.get("killa"),
                points=[point],
                color=color,
                shape=shape_val,
            )
        )
        self._refresh_symbols_list()
        self._refresh_canvas()
        square = info.get("square")
        killa = info.get("killa")
        self._set_status(
            f"Placed {sym_type} at {x_karam}, {y_karam} karams "
            f"(sq {square if square is not None else '-'}, killa {killa or '-'})"
        )

    def _add_symbol(self) -> None:
        targets: list[tuple[int | None, str | None]] = []
        # Prefer canvas selection (supports multi-select).
        selected = list(getattr(self.canvas, 'selected_cells', set()))
        if selected:
            # stable order
            selected.sort(key=lambda t: (t[0], str(t[1])))
            targets = [(int(sq), str(k)) for sq, k in selected]
        else:
            sq_text = self.symbol_square_input.text().strip()
            sq_no = int(sq_text) if sq_text.lstrip('-').isdigit() else None
            killa_no = self.symbol_killa_input.text().strip() or None
            # fallback to primary selection
            if sq_no is None and self.canvas.selected_square is not None:
                sq_no = int(self.canvas.selected_square)
                killa_no = str(self.canvas.selected_killa) if self.canvas.selected_killa is not None else killa_no
            if sq_no is None and killa_no is None:
                QMessageBox.warning(self, "No target", "Select a square/killa on canvas (Ctrl+click for multiple) or enter square/killa.")
                return
            targets = [(sq_no, killa_no)]

        sym_type, label, khasra, color, shape_val, _size = self._symbol_form_values()
        self._push_undo()
        for sq_no, killa_no in targets:
            self._project.symbols.append(VillageSymbol(
                symbol_type=sym_type,
                label=label,
                khasra_no=khasra,
                square_number=sq_no,
                killa_number=killa_no,
                color=color,
                shape=shape_val,
                layer_id=str(getattr(self._project, 'active_layer_id', '') or ''),
            ))
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Added {len(targets)} symbol(s): {sym_type}")

    def _remove_selected_symbol(self) -> None:
        idx = self.symbols_list.currentIndex() if hasattr(self, "symbols_list") else -1
        if idx < 0 or idx >= len(self._project.symbols):
            return
        self._push_undo()
        removed = self._project.symbols.pop(idx)
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Removed symbol: {removed.symbol_type}")

    def _on_canvas_mouse_move(self, info: dict) -> None:
        if not hasattr(self, 'cursor_label'):
            return
        xk = info.get('x_karam'); yk = info.get('y_karam')
        sq = info.get('square'); k = info.get('killa')
        parts = [f"Cursor: {xk:.2f}, {yk:.2f} karams" if xk is not None else "Cursor: -"]
        step = getattr(self.canvas, 'snap_karams', None)
        if (step is not None and step > 0 and self.action_snap.isChecked()
                and any((getattr(self.canvas, a, False) for a in (
                    'point_placement_enabled', 'line_drawing_enabled',
                    'corridor_drawing_enabled', 'text_placement_enabled',
                    'vertex_insert_enabled')))):
            sx = self.canvas._snap_axis(Decimal(str(xk)), 'x') if xk is not None else None
            sy = self.canvas._snap_axis(Decimal(str(yk)), 'y') if yk is not None else None
            if sx is not None and sy is not None:
                parts.append(f"Snap: {sx}, {sy} karams (step {step})")
        if sq is not None:
            parts.append(f"sq {sq}")
        if k is not None:
            parts.append(f"killa {k}")
        if info.get('killa_x') is not None:
            parts.append(f"inside killa: {info['killa_x']:.2f}E, {info['killa_y']:.2f}S karams")
        text = " | ".join(parts)
        self.cursor_label.setText(text)
        if hasattr(self, 'status_cursor'):
            self.status_cursor.setText(text)

    def _filter_dock_sections(self, dock, text: str) -> None:
        q = (text or '').strip().lower()
        root = dock.widget() if dock is not None else None
        if root is None:
            return
        # Find collapsible sections (QGroupBox subclasses)
        sections = root.findChildren(QGroupBox)
        for sec in sections:
            title = (sec.title() or '').lower()
            if not q:
                sec.setVisible(True)
                continue
            if q in title:
                sec.setVisible(True)
                continue
            inner_match = False
            for cls in (QPushButton, QLabel, QCheckBox, QLineEdit):
                try:
                    children = sec.findChildren(cls)
                except Exception:
                    continue
                for child in children:
                    try:
                        txt = child.text() if hasattr(child, 'text') else ''
                        txt = '' if txt is None else str(txt)
                        if q in txt.lower():
                            inner_match = True
                            break
                    except Exception:
                        pass
                if inner_match:
                    break
            sec.setVisible(inner_match)

    def _show_canvas_context_menu(self, global_pos, ctx: dict) -> None:
        menu = QMenu(self)
        tool = (ctx or {}).get('tool', 'select')

        # Tool submenu (related operations)
        tool_menu = menu.addMenu("Tool")
        tool_menu.addAction("Select", lambda: self._set_active_tool('select'))
        tool_menu.addAction("Move", lambda: self._set_active_tool('move'))
        tool_menu.addAction("Insert Vertex", lambda: self._set_active_tool('insert_vertex'))
        tool_menu.addAction("Delete Vertex", lambda: self._set_active_tool('delete_vertex'))
        tool_menu.addAction("Point", lambda: self._set_active_tool('point'))
        tool_menu.addAction("Line", lambda: self._set_active_tool('line'))
        tool_menu.addAction("Text", lambda: self._set_active_tool('text'))
        tool_menu.addAction("Corridor (Road/Stream/Sam)", lambda: self._set_active_tool('corridor'))

        if tool == 'line':
            line_menu = menu.addMenu("Line")
            line_menu.addAction("Finish line", self._finish_line_drawing)
            line_menu.addAction("Cancel draft", lambda: (setattr(self.canvas,'draft_line_points',[]), self._refresh_canvas()))
        elif tool == 'corridor':
            cmenu = menu.addMenu("Corridor")
            cmenu.addAction("Finish corridor", self._finish_corridor)
            cmenu.addAction("Cancel corridor", self._cancel_corridor)
            cmenu.addAction("Show remaining karams", self._preview_corridor_impact)
            cmenu.addAction("Apply corridor cut to killas", self._apply_corridor_cut)
        elif tool in ('move', 'insert_vertex', 'delete_vertex'):
            vmenu = menu.addMenu("Vertex/Symbol")
            vmenu.addAction("Move selected symbol by dx/dy...", self._move_selected_symbol)
            vmenu.addAction("Duplicate selected symbol/line", self._duplicate_selected_symbol)
            vmenu.addAction("Delete selected symbol/line", self._delete_selected_symbol)
            vmenu.addAction("Delete selected vertex", self._delete_selected_vertex)
        elif tool == 'point':
            pmenu = menu.addMenu("Point")
            pmenu.addAction("Add point at center (0,0 offset)", lambda: (self.symbol_x_input.setText('0'), self.symbol_y_input.setText('0')))
        else:
            smenu = menu.addMenu("Selection")
            smenu.addAction("Fit view", self.canvas.fit_project)

        sq_menu = menu.addMenu("Square")
        sq_menu.addAction("Add square left of selected", lambda: self._add_square_adjacent('left'))
        sq_menu.addAction("Add square right of selected", lambda: self._add_square_adjacent('right'))
        sq_menu.addAction("Add 1 square", self._add_one_square)
        sq_menu.addAction("Add N squares...", self._add_n_squares)

        k_menu = menu.addMenu("Killa")
        k_menu.addAction("Split selected killa", self._split_selected_killa)
        k_menu.addAction("Split selected killa by drawn line", self._split_selected_killa_by_line)
        k_menu.addAction("Merge selected killas", self._merge_selected_killas)
        k_menu.addAction("Set selected killa name", self._set_selected_killa_name)
        k_menu.addAction("Export selected killa (PNG)", self._export_selected_killa_png)

        t_menu = menu.addMenu("Text")
        t_menu.addAction("Place text (click map)", lambda: self._set_active_tool('text'))
        t_menu.addAction("Add text at (0,0)", self._add_label_at_default)
        t_menu.addAction("Apply style to selected text", self._apply_selected_label_style)
        t_menu.addAction("Duplicate selected text layer", self._duplicate_selected_label)
        t_menu.addAction("Show/hide selected text layer", self._toggle_selected_label_visible)
        t_menu.addAction("Lock/unlock selected text layer", self._toggle_selected_label_lock)
        t_menu.addAction("Bring text layer forward", self._raise_selected_label)
        t_menu.addAction("Send text layer backward", self._lower_selected_label)
        t_menu.addAction("Delete selected text", self._delete_selected_label)

        g_menu = menu.addMenu("Guides")
        g_menu.addAction("Add vertical guide at cursor X", lambda: self._on_guide_added_from_ruler('vertical', Decimal(str((ctx or {}).get('scene_x', 0)))))
        g_menu.addAction("Add horizontal guide at cursor Y", lambda: self._on_guide_added_from_ruler('horizontal', Decimal(str((ctx or {}).get('scene_y', 0)))))
        g_menu.addAction("Clear guides", self._clear_guides)

        bu_menu = menu.addMenu("Border units")
        for label, scope in self._BORDER_SCOPE_LABELS.items():
            bu_menu.addAction(label, lambda sc=scope: self._set_border_scope(sc))

        cmenu = menu.addMenu("Corridor")
        cmenu.addAction("Draw corridor on map (Click polyline)", lambda: (self.corridor_input_mode_input.setCurrentText("Click polyline on map"), self._set_active_tool('corridor')))
        cmenu.addAction("Add corridor step from selected killa", self._add_corridor_killa_step)
        cmenu.addAction("Finish corridor", self._finish_corridor)
        cmenu.addAction("Cancel corridor", self._cancel_corridor)
        cmenu.addAction("Show remaining karams", self._preview_corridor_impact)
        cmenu.addAction("Apply corridor cut to killas", self._apply_corridor_cut)
        cmenu.addAction("Delete selected corridor", self._delete_selected_corridor)

        menu.addSeparator()
        menu.addAction("Settings...", self._open_settings_dialog)
        menu.addAction("Keyboard Shortcuts...", self._open_shortcuts_dialog)

        menu.exec(global_pos)

    def _find_square_or_killa(self) -> None:
        q = (self.find_input.text() if hasattr(self, 'find_input') else '').strip()
        if not q:
            return
        ql = q.lower()
        # square number exact
        for sq in self._project.squares:
            if str(sq.number) == q:
                self.canvas.selected_square = int(sq.number)
                self.canvas.selected_killa = None
                self.canvas.selected_cells = {(int(sq.number), None)}
                self._on_canvas_select(int(sq.number), None)
                self._set_status(f"Selected square {sq.number}")
                return
        # killa number exact (first match)
        for sq in self._project.squares:
            for k in sq.killas:
                if str(k.number) == q:
                    self.canvas.selected_square = int(sq.number)
                    self.canvas.selected_killa = str(k.number)
                    self.canvas.selected_cells = {(int(sq.number), str(k.number))}
                    self._on_canvas_select(int(sq.number), str(k.number))
                    self._set_status(f"Selected killa {k.number} (square {sq.number})")
                    return
        # killa name match
        for sq in self._project.squares:
            for k in sq.killas:
                name = str(getattr(k, 'name', '') or '')
                if name and (name.lower() == ql or ql in name.lower()):
                    self.canvas.selected_square = int(sq.number)
                    self.canvas.selected_killa = str(k.number)
                    self.canvas.selected_cells = {(int(sq.number), str(k.number))}
                    self._on_canvas_select(int(sq.number), str(k.number))
                    self._set_status(f"Selected killa {k.number} '{name}' (square {sq.number})")
                    return
        QMessageBox.information(self, "Not found", f"No square/killa matched '{q}'.")

    def _on_canvas_select(self, square_number, killa_number) -> None:
        self._update_selection_label(square_number, killa_number)
        sq = self._get_square(square_number)
        if sq is not None:
            self.move_row_input.setText(str(sq.grid_row))
            self.move_col_input.setText(str(sq.grid_col))
            if hasattr(self, 'boundary_n_cb'):
                self.boundary_n_cb.setChecked(bool(getattr(sq, 'boundary_north', False)))
                self.boundary_s_cb.setChecked(bool(getattr(sq, 'boundary_south', False)))
                self.boundary_e_cb.setChecked(bool(getattr(sq, 'boundary_east', False)))
                self.boundary_w_cb.setChecked(bool(getattr(sq, 'boundary_west', False)))
                self.square_partial_cb.setChecked(bool(getattr(sq, 'is_partial', False)))
                if hasattr(self, 'cut_side_input'):
                    side = (getattr(sq, 'cut_side', '') or '').strip().lower()
                    side_map = {'north':'North','south':'South','east':'East','west':'West'}
                    self.cut_side_input.setCurrentText(side_map.get(side, 'None'))
                    d = getattr(sq, 'cut_distance_karams', None)
                    self.cut_distance_input.setText('' if d is None else str(d))
        k = self._get_killa(square_number, killa_number)
        if k is not None:
            self.custom_killa_number_input.setText(str(k.number))
            if hasattr(self, 'killa_name_input'):
                self.killa_name_input.setText(str(getattr(k, 'name', '') or ''))
            self.killa_width_input.setText(str(k.width_karams))
            self.killa_height_input.setText(str(k.height_karams))
            # suggest next split
            existing = [x.number for x in sq.killas] if sq else []
            try:
                self.custom_killa_number_input.setPlaceholderText(next_killa_number(existing, str(k.number)))
            except Exception:
                pass
        if hasattr(self, '_update_corner_offset_preview'):
            self._update_corner_offset_preview()
        self._refresh_canvas()

    def _update_selection_label(self, square_number=None, killa_number=None) -> None:
        if hasattr(self, "selection_label"):
            extra = ""
            count = len(getattr(self.canvas, 'selected_cells', set()))
            if count > 1:
                extra = f" ({count} killas selected - Ctrl+click to add/remove)"
            if square_number is None:
                self.selection_label.setText("Selected: none")
            else:
                self.selection_label.setText(f"Selected: square {square_number}, killa {killa_number or '-'}{extra}")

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
        # While drawing, Ctrl+Z undoes the last draft point (vector-editor behavior).
        if self.canvas.pop_last_draft_point():
            self._refresh_canvas()
            return
        result = self._undo.undo(self._project)
        if result is None:
            self._set_status("Nothing to undo")
            return
        self._project = result
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self._refresh_symbols_list()
        self._refresh_labels_list()
        self._refresh_guides_list()
        self._refresh_canvas()
        self._update_selection_label()
        self._set_status("Undo")

    def _redo_action(self) -> None:
        if self.canvas.redo_draft_point():
            self._refresh_canvas()
            return
        result = self._undo.redo(self._project)
        if result is None:
            self._set_status("Nothing to redo")
            return
        self._project = result
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self._refresh_symbols_list()
        self._refresh_labels_list()
        self._refresh_guides_list()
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

    def _split_selected_killa_by_line(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        sq = self._get_square(sq_no)
        k = self._get_killa(sq_no, k_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        # Find a line/polyline to use: selected symbol if polyline, else last polyline
        sym = None
        idx = self.symbols_list.currentIndex() if hasattr(self, "symbols_list") else -1
        if 0 <= idx < len(self._project.symbols):
            cand = self._project.symbols[idx]
            if (cand.shape or "").lower() == "polyline" and len(cand.points) >= 2:
                sym = cand
        if sym is None:
            for cand in reversed(self._project.symbols):
                if (cand.shape or "").lower() == "polyline" and len(cand.points) >= 2:
                    sym = cand
                    break
        if sym is None:
            QMessageBox.warning(self, "No line", "Draw/select a segmented line first (Line drawing tool), then split by line.")
            return
        # use first and last point as cut line (straight)
        try:
            p1 = sym.points[0]; p2 = sym.points[-1]
            a = (Decimal(str(p1["x_karam"])), Decimal(str(p1["y_karam"])))
            b = (Decimal(str(p2["x_karam"])), Decimal(str(p2["y_karam"])))
        except Exception as ex:
            QMessageBox.warning(self, "Invalid line", f"Line points invalid: {ex}")
            return
        # convert to square-local coords
        x0 = Decimal(sq.grid_col) * self._project.grid.square_width_karams
        y0 = Decimal(sq.grid_row) * self._project.grid.square_height_karams
        a = (a[0]-x0, a[1]-y0)
        b = (b[0]-x0, b[1]-y0)
        poly = killa_polygon_points(k, self._project.grid)
        parts = split_polygon_by_line(poly, a, b)
        if not parts:
            QMessageBox.warning(self, "Cannot split", "The drawn line does not cleanly split the selected killa. Draw a line that crosses the killa.")
            return
        left, right = parts
        name1 = normalize_killa_number(self.split_name1_input.text()) or split_killa_number(str(k.number), 2)[0]
        name2 = normalize_killa_number(self.split_name2_input.text()) or split_killa_number(str(k.number), 2)[1]
        def mk(number, pts):
            xs=[p[0] for p in pts]; ys=[p[1] for p in pts]
            return Killa(
                number=number,
                row=k.row, col=k.col,
                width_karams=max(xs)-min(xs),
                height_karams=max(ys)-min(ys),
                is_partial=True,
                parent_number=str(k.number),
                notes=k.notes,
                x_offset_karams=min(xs),
                y_offset_karams=min(ys),
                polygon_points=[{"x": str(x), "y": str(y)} for x,y in pts],
            )
        self._push_undo()
        idx_k = sq.killas.index(k)
        new_killas = [mk(name1, left), mk(name2, right)]
        sq.killas[idx_k:idx_k+1] = new_killas
        sq.is_partial = True
        self.canvas.selected_killa = new_killas[0].number
        self.canvas.selected_cells = {(int(sq.number), str(new_killas[0].number))}
        self._refresh_canvas()
        self._update_selection_label(sq_no, self.canvas.selected_killa)
        self._set_status(f"Split killa {k_no} by drawn line into {name1} and {name2}")

    def _merge_selected_killas(self) -> None:
        sq_no = self.canvas.selected_square
        sq = self._get_square(sq_no)
        if sq is None:
            QMessageBox.warning(self, "No selection", "Select a square first.")
            return
        selected = [(s,k) for s,k in getattr(self.canvas,'selected_cells',set()) if int(s)==int(sq_no)]
        if len(selected) < 2:
            QMessageBox.warning(self, "Select killas", "Ctrl+click to select 2+ killas in the same square, then merge.")
            return
        killas = []
        for _, kn in selected:
            kk = self._get_killa(sq_no, kn)
            if kk is not None:
                killas.append(kk)
        if len(killas) < 2:
            QMessageBox.warning(self, "Select killas", "Could not resolve selected killas.")
            return
        # collect all points (square-local)
        pts = []
        for kk in killas:
            pts.extend(killa_polygon_points(kk, self._project.grid))
        if len(pts) < 3:
            return
        # convex hull (monotone chain) - works for split/merge of convex killas
        pts = sorted(set(pts))
        def cross(o,a,b): return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
        lower=[]
        for p in pts:
            while len(lower)>=2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
            lower.append(p)
        upper=[]
        for p in reversed(pts):
            while len(upper)>=2 and cross(upper[-2], upper[-1], p) <= 0: upper.pop()
            upper.append(p)
        hull = lower[:-1] + upper[:-1]
        if len(hull) < 3:
            QMessageBox.warning(self, "Merge failed", "Could not compute merged shape.")
            return
        # name: prefer common parent number, else prompt/use first
        parent = killas[0].parent_number or str(killas[0].number).split('/')[0]
        name = normalize_killa_number(self.custom_killa_number_input.text()) or str(parent).strip() or str(killas[0].number)
        xs=[p[0] for p in hull]; ys=[p[1] for p in hull]
        # Ensure unique number (prevents unselectable/ambiguous merged killas)
        existing_nums = {str(kk.number) for kk in sq.killas}
        remove_nums_preview = {str(k) for _,k in selected}
        existing_nums -= remove_nums_preview
        base_name = name
        n = 2
        while name in existing_nums:
            name = f"{base_name}-M{n}"
            n += 1
        merged = Killa(
            number=name,
            row=killas[0].row, col=killas[0].col,
            width_karams=max(xs)-min(xs),
            height_karams=max(ys)-min(ys),
            is_partial=True,
            parent_number=parent if '/' in name else None,
            notes="",
            x_offset_karams=min(xs),
            y_offset_karams=min(ys),
            # Keep polygon points for reliable selection/rendering after merge.
            polygon_points=[{"x":str(x),"y":str(y)} for x,y in hull],
        )
        self._push_undo()
        # remove selected killas
        remove_nums = {str(k) for _,k in selected}
        sq.killas = [kk for kk in sq.killas if str(kk.number) not in remove_nums]
        sq.killas.append(merged)
        sq.is_partial = True
        self.canvas.selected_killa = merged.number
        self.canvas.selected_cells = {(int(sq.number), str(merged.number))}
        self._refresh_canvas()
        self._update_selection_label(sq_no, merged.number)
        self._set_status(f"Merged {len(remove_nums)} killas into {merged.number}")

    def _is_axis_aligned_rect(self, hull):
        if len(hull)!=4: return False
        xs=sorted(set([p[0] for p in hull])); ys=sorted(set([p[1] for p in hull]))
        return len(xs)==2 and len(ys)==2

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

    def _set_selected_killa_name(self) -> None:
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        k = self._get_killa(sq_no, k_no)
        if k is None:
            QMessageBox.warning(self, "No selection", "Select a killa first.")
            return
        name = self.killa_name_input.text().strip() if hasattr(self, 'killa_name_input') else ''
        self._push_undo()
        k.name = name
        self._refresh_canvas()
        self._set_status(f"Set killa name to '{name}'" if name else "Cleared killa name")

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

    _BORDER_SCOPE_LABELS = {
        "off": "Off",
        "selected_killa": "Selected killa",
        "selected_square": "Selected square",
        "all": "Complete map",
    }

    def _set_border_scope(self, scope: str) -> None:
        scope = scope if scope in self._BORDER_SCOPE_LABELS else "off"
        self.canvas.border_unit_scope = scope
        if scope != "off":
            self._last_border_scope = scope
        combo = getattr(self, "border_scope_input", None)
        if combo is not None:
            combo.blockSignals(True)
            combo.setCurrentText(self._BORDER_SCOPE_LABELS[scope])
            combo.blockSignals(False)
        self._refresh_canvas()

    def _on_border_scope_changed(self, text: str) -> None:
        lookup = {label: key for key, label in self._BORDER_SCOPE_LABELS.items()}
        self._set_border_scope(lookup.get(text, "off"))

    def _on_border_step_changed(self, value: int) -> None:
        self.canvas.border_unit_step_karams = Decimal(str(max(1, int(value))))
        self._refresh_canvas()

    def _toggle_measurements(self, checked=None) -> None:
        current = str(getattr(self.canvas, "border_unit_scope", "off") or "off")
        if checked is True:
            self._set_border_scope(self._last_border_scope)
        elif checked is False or current != "off":
            self._set_border_scope("off")
        else:
            self._set_border_scope(self._last_border_scope)

    def _toggle_killa_names(self, checked: bool) -> None:
        self.show_killa_names = bool(checked)
        self.canvas.show_killa_names = self.show_killa_names
        self._refresh_canvas()

    def _toggle_rulers(self, checked: bool) -> None:
        self.canvas.show_rulers = bool(checked)
        self.canvas.ruler_unit = (self.ruler_unit_input.currentText() if hasattr(self, 'ruler_unit_input') else 'karam')
        self.canvas.viewport().update()

    def _on_ruler_unit_changed(self, text: str) -> None:
        if hasattr(self, 'canvas'):
            self.canvas.ruler_unit = (text or 'karam').strip().lower()
            self.canvas.viewport().update()

    def _toggle_symbol_legend(self) -> None:
        self.canvas.show_symbol_legend = not bool(getattr(self.canvas, 'show_symbol_legend', True))
        self._refresh_canvas()
        self._set_status(f"Symbol legend {'ON' if self.canvas.show_symbol_legend else 'OFF'}")

    def _toggle_guides(self, checked: bool) -> None:
        self.canvas.show_guides = bool(checked)
        self.canvas.viewport().update()

    def _toggle_snap_guides(self, checked: bool) -> None:
        self.canvas.snap_to_guides = bool(checked)

    # ---------- Map layers ----------
    def _ensure_default_layer(self) -> None:
        if not self._project.layers:
            # Keep legacy projects working without forcing a layer; default means no layer.
            return

    def _current_layer(self):
        lid = str(getattr(self._project, 'active_layer_id', '') or '')
        for layer in self._project.layers:
            if layer.layer_id == lid:
                return layer
        if self._project.layers:
            return self._project.layers[0]
        return None

    def _refresh_layers_list(self) -> None:
        if not hasattr(self, 'layers_list'):
            return
        self.layers_list.blockSignals(True)
        self.layers_list.clear()
        active = str(getattr(self._project, 'active_layer_id', '') or '')
        for layer in self._project.layers:
            vis = '??' if layer.visible else '??'
            lock = '??' if layer.locked else ''
            base = '[BASE]' if getattr(layer, 'apply_to_base', False) else ''  # icon when applies to base grid/killas
            active_mark = '?' if layer.layer_id == active else ' '
            text = f"{active_mark} {vis}{lock}{base} {layer.name} ({layer.opacity}%)"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, layer.layer_id)
            item.setToolTip(f"Layer: {layer.name}\nID: {layer.layer_id}\nVisible: {layer.visible}\nLocked: {layer.locked}\nApply to base: {getattr(layer,'apply_to_base',False)}\nOpacity: {layer.opacity}%")
            self.layers_list.addItem(item)
        self.layers_list.blockSignals(False)
        # restore selection
        idx = 0
        for i, layer in enumerate(self._project.layers):
            if layer.layer_id == active:
                idx = i
                break
        if self._project.layers:
            self.layers_list.setCurrentRow(idx)
        self._sync_layer_fields()
        self._update_layer_status()

    def _update_layer_status(self) -> None:
        if not hasattr(self, 'layer_status_label'):
            return
        layer = self._current_layer()
        if layer is None:
            self.layer_status_label.setText("Active layer: (default / none)")
        else:
            flags = []
            if getattr(layer, 'apply_to_base', False):
                flags.append('applies to base grid/killas')
            if layer.locked:
                flags.append('locked')
            if not layer.visible:
                flags.append('hidden')
            suffix = f" [{' ,'.join(flags)}]" if False else (f" [{', '.join(flags)}]" if flags else "")
            self.layer_status_label.setText(f"Active layer: {layer.name}{suffix}")

    def _sync_layer_fields(self) -> None:
        layer = self._current_layer()
        for w in (getattr(self, 'layer_visible_cb', None), getattr(self, 'layer_locked_cb', None), getattr(self, 'layer_apply_base_cb', None), getattr(self, 'layer_opacity_spin', None)):
            if w is not None:
                w.blockSignals(True)
        try:
            if layer is None:
                if hasattr(self, 'layer_visible_cb'):
                    self.layer_visible_cb.setChecked(True)
                    self.layer_locked_cb.setChecked(False)
                    self.layer_apply_base_cb.setChecked(False)
                    self.layer_opacity_spin.setValue(100)
            else:
                self.layer_visible_cb.setChecked(bool(layer.visible))
                self.layer_locked_cb.setChecked(bool(layer.locked))
                self.layer_apply_base_cb.setChecked(bool(getattr(layer, 'apply_to_base', False)))
                self.layer_opacity_spin.setValue(int(max(0, min(100, getattr(layer, 'opacity', 100)))))
        finally:
            for w in (getattr(self, 'layer_visible_cb', None), getattr(self, 'layer_locked_cb', None), getattr(self, 'layer_apply_base_cb', None), getattr(self, 'layer_opacity_spin', None)):
                if w is not None:
                    w.blockSignals(False)

    def _on_layer_selected(self, _row: int) -> None:
        self._sync_layer_fields()
        self._update_layer_status()

    def _selected_layer_id_from_list(self) -> str:
        if not hasattr(self, 'layers_list'):
            return ''
        item = self.layers_list.currentItem()
        if item is None:
            return ''
        return str(item.data(Qt.ItemDataRole.UserRole) or '')

    def _set_active_layer(self) -> None:
        lid = self._selected_layer_id_from_list()
        if not lid:
            self._project.active_layer_id = ''
        else:
            self._project.active_layer_id = lid
        self._refresh_layers_list()
        self._push_undo()

    def _add_map_layer(self) -> None:
        from uuid import uuid4
        from shajra.models.project import MapLayer
        name, ok = QInputDialog.getText(self, "Add map layer", "Layer name:", text=f"Layer {len(self._project.layers) + 1}")
        if not ok:
            return
        layer = MapLayer(layer_id=uuid4().hex[:10], name=(name.strip() or f"Layer {len(self._project.layers) + 1}"))
        self._project.layers.append(layer)
        self._project.active_layer_id = layer.layer_id
        self._refresh_layers_list()
        self._push_undo()
        self._refresh_canvas()

    def _rename_map_layer(self) -> None:
        lid = self._selected_layer_id_from_list()
        layer = next((l for l in self._project.layers if l.layer_id == lid), None)
        if layer is None:
            return
        name, ok = QInputDialog.getText(self, "Rename map layer", "Layer name:", text=layer.name)
        if not ok:
            return
        layer.name = name.strip() or layer.name
        self._refresh_layers_list()
        self._push_undo()

    def _delete_map_layer(self) -> None:
        lid = self._selected_layer_id_from_list()
        layer = next((l for l in self._project.layers if l.layer_id == lid), None)
        if layer is None:
            return
        # Unassign objects from deleted layer (keeps them visible as default).
        for seq_name in ('symbols', 'labels', 'corridors', 'guides'):
            for obj in getattr(self._project, seq_name, []) or []:
                if getattr(obj, 'layer_id', '') == lid:
                    obj.layer_id = ''
        self._project.layers = [l for l in self._project.layers if l.layer_id != lid]
        if self._project.active_layer_id == lid:
            self._project.active_layer_id = self._project.layers[-1].layer_id if self._project.layers else ''
        self._refresh_layers_list()
        self._push_undo()
        self._refresh_canvas()

    def _apply_layer_fields(self) -> None:
        lid = self._selected_layer_id_from_list()
        layer = next((l for l in self._project.layers if l.layer_id == lid), None)
        if layer is None:
            return
        layer.visible = bool(self.layer_visible_cb.isChecked())
        layer.locked = bool(self.layer_locked_cb.isChecked())
        layer.apply_to_base = bool(self.layer_apply_base_cb.isChecked())
        layer.opacity = int(self.layer_opacity_spin.value())
        # Keep active in sync with selected row for convenience.
        self._project.active_layer_id = layer.layer_id
        self._refresh_layers_list()
        self._push_undo()
        self._refresh_canvas()

    # ---------- Ghost map / offset copy ----------
    def _refresh_ghost_list(self) -> None:
        if not hasattr(self, 'ghost_list'):
            return
        selected_id = None
        cur = self.ghost_list.currentItem()
        if cur is not None:
            selected_id = str(cur.data(Qt.ItemDataRole.UserRole) or '')
        self.ghost_list.blockSignals(True)
        self.ghost_list.clear()
        for g in getattr(self._project, 'ghost_overlays', []) or []:
            mark = '[DRAW]' if bool(getattr(g, 'draw_target', False)) else ''
            vis = 'on' if bool(getattr(g, 'visible', True)) else 'off'
            style = str(getattr(g, 'line_style', 'dotted' if getattr(g,'dotted',True) else 'solid') or 'dotted')
            txt = f"[{vis}]{mark} {getattr(g,'name','Ghost')} [{getattr(g,'source_type','')}] {getattr(g,'direction','E')} {getattr(g,'distance_karams','0')} {getattr(g,'unit','karam')} {style} {getattr(g,'opacity',45)}%"
            item = QListWidgetItem(txt)
            item.setData(Qt.ItemDataRole.UserRole, str(getattr(g, 'ghost_id', '')))
            item.setToolTip(txt)
            self.ghost_list.addItem(item)
        self.ghost_list.blockSignals(False)
        if selected_id:
            for i in range(self.ghost_list.count()):
                if str(self.ghost_list.item(i).data(Qt.ItemDataRole.UserRole) or '') == selected_id:
                    self.ghost_list.setCurrentRow(i)
                    break

    def _selected_ghost(self):
        if not hasattr(self, 'ghost_list'):
            return None
        item = self.ghost_list.currentItem()
        if item is None:
            return None
        gid = str(item.data(Qt.ItemDataRole.UserRole) or '')
        for g in getattr(self._project, 'ghost_overlays', []) or []:
            if str(getattr(g, 'ghost_id', '')) == gid:
                return g
        return None

    def _on_ghost_live_apply_toggled(self, checked: bool) -> None:
        self._ui_settings['ghost_live_apply'] = bool(checked)
        _save_ui_settings(self._ui_settings)

    def _ghost_live_apply_selected(self, *_args) -> None:
        if bool(getattr(self, '_loading_ghost_form', False)):
            return
        if not bool(getattr(self, 'ghost_live_apply_cb', None) and self.ghost_live_apply_cb.isChecked()):
            return
        g = self._selected_ghost()
        if g is None:
            return
        # Apply without undo spam during typing? use lightweight apply.
        try:
            dist = Decimal((self.ghost_distance_input.text() or '0').strip())
        except Exception:
            dist = g.distance_karams
        line_style = (self.ghost_line_style_combo.currentText().lower() if hasattr(self, 'ghost_line_style_combo') else 'dotted')
        g.name = (self.ghost_name_input.text().strip() or g.name)
        g.direction = self.ghost_direction_combo.currentText()
        g.distance_karams = dist
        g.unit = self.ghost_unit_combo.currentText()
        g.color = (self.ghost_color_input.text().strip() or g.color)
        g.opacity = int(self.ghost_opacity_spin.value()) if hasattr(self, 'ghost_opacity_spin') else getattr(g, 'opacity', 45)
        g.line_style = line_style
        g.dotted = (line_style == 'dotted')
        g.show_distance_label = bool(self.ghost_label_cb.isChecked())
        g.label_text = (self.ghost_label_text_input.text().strip() if hasattr(self, 'ghost_label_text_input') else '')
        g.label_position = (self.ghost_label_pos_combo.currentText().lower() if hasattr(self, 'ghost_label_pos_combo') else 'top')
        self._refresh_ghost_list()
        for i in range(self.ghost_list.count()):
            if str(self.ghost_list.item(i).data(Qt.ItemDataRole.UserRole) or '') == g.ghost_id:
                self.ghost_list.blockSignals(True)
                self.ghost_list.setCurrentRow(i)
                self.ghost_list.blockSignals(False)
                break
        self._refresh_canvas()
        self._update_window_title()

    def _on_ghost_selected(self, current, _previous=None) -> None:
        if current is None:
            return
        gid = str(current.data(Qt.ItemDataRole.UserRole) or '')
        ghost = next((g for g in getattr(self._project, 'ghost_overlays', []) or [] if str(getattr(g, 'ghost_id', '')) == gid), None)
        if ghost is None:
            return
        self._loading_ghost_form = True
        try:
            self.ghost_name_input.setText(str(getattr(ghost, 'name', '') or ''))
            src_map = {
                'whole_map': 'Whole map', 'square': 'Selected square', 'killa': 'Selected killa',
                'corridor': 'Selected corridor', 'symbol': 'Selected symbol', 'offset_layer': 'Offset drawing layer (new objects)',
            }
            self.ghost_source_combo.blockSignals(True)
            self.ghost_source_combo.setCurrentText(src_map.get(str(getattr(ghost, 'source_type', 'whole_map')), 'Whole map'))
            self.ghost_source_combo.blockSignals(False)
            self.ghost_direction_combo.setCurrentText(str(getattr(ghost, 'direction', 'E') or 'E').upper())
            self.ghost_distance_input.setText(str(getattr(ghost, 'distance_karams', '0') or '0'))
            self.ghost_unit_combo.setCurrentText(str(getattr(ghost, 'unit', 'karam') or 'karam').lower())
            self.ghost_color_input.setText(str(getattr(ghost, 'color', '#6B7280') or '#6B7280'))
            if hasattr(self, 'ghost_opacity_spin'):
                self.ghost_opacity_spin.setValue(max(0, min(100, int(getattr(ghost, 'opacity', 45) or 45))))
            style = str(getattr(ghost, 'line_style', '') or ('dotted' if bool(getattr(ghost, 'dotted', True)) else 'solid')).lower()
            style_label = {'dotted': 'Dotted', 'dashed': 'Dashed', 'solid': 'Solid'}.get(style, 'Dotted')
            if hasattr(self, 'ghost_line_style_combo'):
                self.ghost_line_style_combo.setCurrentText(style_label)
            self.ghost_dotted_cb.setChecked(style == 'dotted')
            self.ghost_label_cb.setChecked(bool(getattr(ghost, 'show_distance_label', True)))
            if hasattr(self, 'ghost_label_text_input'):
                self.ghost_label_text_input.setText(str(getattr(ghost, 'label_text', '') or ''))
            if hasattr(self, 'ghost_label_pos_combo'):
                pos = str(getattr(ghost, 'label_position', 'top') or 'top').lower()
                self.ghost_label_pos_combo.setCurrentText({'top':'Top','bottom':'Bottom','left':'Left','right':'Right','center':'Center','start':'Start','end':'End'}.get(pos, 'Top'))
        finally:
            self._loading_ghost_form = False

    def _apply_ghost_overlay_changes(self) -> None:
        g = self._selected_ghost()
        if g is None:
            QMessageBox.warning(self, "Ghost", "Select a ghost overlay first.")
            return
        try:
            dist = Decimal((self.ghost_distance_input.text() or '0').strip())
        except Exception:
            dist = Decimal('0')
        line_style = (self.ghost_line_style_combo.currentText().lower() if hasattr(self, 'ghost_line_style_combo') else 'dotted')
        g.name = (self.ghost_name_input.text().strip() or g.name)
        g.direction = self.ghost_direction_combo.currentText()
        g.distance_karams = dist
        g.unit = self.ghost_unit_combo.currentText()
        g.color = (self.ghost_color_input.text().strip() or g.color)
        g.opacity = int(self.ghost_opacity_spin.value()) if hasattr(self, 'ghost_opacity_spin') else getattr(g, 'opacity', 45)
        g.line_style = line_style
        g.dotted = (line_style == 'dotted')
        g.show_distance_label = bool(self.ghost_label_cb.isChecked())
        g.label_text = (self.ghost_label_text_input.text().strip() if hasattr(self, 'ghost_label_text_input') else '')
        g.label_position = (self.ghost_label_pos_combo.currentText().lower() if hasattr(self, 'ghost_label_pos_combo') else 'top')
        self._push_undo()
        self._refresh_ghost_list()
        # reselect by id
        for i in range(self.ghost_list.count()):
            if str(self.ghost_list.item(i).data(Qt.ItemDataRole.UserRole) or '') == g.ghost_id:
                self.ghost_list.setCurrentRow(i)
                break
        self._refresh_canvas()
        self._set_status(f"Updated ghost: {g.name}")

    def _add_ghost_overlay(self) -> None:
        from uuid import uuid4
        from decimal import Decimal
        from shajra.models.project import GhostOverlay
        src_label = self.ghost_source_combo.currentText() if hasattr(self, 'ghost_source_combo') else 'Whole map'
        source_type = {
            'Whole map': 'whole_map',
            'Selected square': 'square',
            'Selected killa': 'killa',
            'Selected corridor': 'corridor',
            'Selected symbol': 'symbol',
            'Offset drawing layer (new objects)': 'offset_layer',
        }.get(src_label, 'whole_map')
        corridor_index = self._selected_corridor_index()
        if source_type == 'corridor' and corridor_index is None:
            QMessageBox.information(self, "Ghost corridor", "Draw or select a corridor first (from the map, Corridors list, or Drawn corridors list).")
            return
        name = (self.ghost_name_input.text().strip() if hasattr(self, 'ghost_name_input') else '') or f"Ghost {len(getattr(self._project,'ghost_overlays',[]))+1}"
        try:
            dist = Decimal((self.ghost_distance_input.text() or '0').strip())
        except Exception:
            dist = Decimal('0')
        line_style = (self.ghost_line_style_combo.currentText().lower() if hasattr(self, 'ghost_line_style_combo') else ('dotted' if bool(getattr(self, 'ghost_dotted_cb', None) and self.ghost_dotted_cb.isChecked()) else 'solid'))
        ghost = GhostOverlay(
            ghost_id=uuid4().hex[:10],
            name=name,
            source_type=source_type,
            source_square=getattr(self.canvas, 'selected_square', None),
            source_killa=str(getattr(self.canvas, 'selected_killa', '') or ''),
            source_corridor_index=(corridor_index if source_type == 'corridor' else None),
            source_symbol_index=getattr(self, 'selected_symbol_index', None),
            direction=(self.ghost_direction_combo.currentText() if hasattr(self, 'ghost_direction_combo') else 'E'),
            distance_karams=dist,
            unit=(self.ghost_unit_combo.currentText() if hasattr(self, 'ghost_unit_combo') else 'karam'),
            visible=True,
            dotted=(line_style == 'dotted'),
            color=(self.ghost_color_input.text().strip() if hasattr(self, 'ghost_color_input') else '#6B7280') or '#6B7280',
            show_distance_label=bool(self.ghost_label_cb.isChecked()) if hasattr(self, 'ghost_label_cb') else True,
            draw_target=(source_type == 'offset_layer'),
            opacity=int(self.ghost_opacity_spin.value()) if hasattr(self, 'ghost_opacity_spin') else 45,
            line_style=line_style,
            label_position=(self.ghost_label_pos_combo.currentText().lower() if hasattr(self, 'ghost_label_pos_combo') else 'top'),
            label_text=(self.ghost_label_text_input.text().strip() if hasattr(self, 'ghost_label_text_input') else ''),
        )
        self._project.ghost_overlays.append(ghost)
        self._refresh_ghost_list()
        self._push_undo()
        self._refresh_canvas()
        self._set_status(f"Added ghost: {ghost.name} ({source_type})")

    def _delete_ghost_overlay(self) -> None:
        g = self._selected_ghost()
        if g is None:
            return
        self._project.ghost_overlays = [x for x in self._project.ghost_overlays if x.ghost_id != g.ghost_id]
        self._refresh_ghost_list()
        self._push_undo()
        self._refresh_canvas()

    def _set_ghost_draw_target(self) -> None:
        g = self._selected_ghost()
        if g is None:
            return
        for x in self._project.ghost_overlays:
            x.draw_target = (x.ghost_id == g.ghost_id)
        self._refresh_ghost_list()
        self._push_undo()
        self._refresh_canvas()
        self._set_status(f"Ghost draw offset target: {g.name} ({g.direction} {g.distance_karams} {g.unit})")

    def _clear_ghost_draw_target(self) -> None:
        for x in getattr(self._project, 'ghost_overlays', []) or []:
            x.draw_target = False
        self._refresh_ghost_list()
        self._push_undo()
        self._refresh_canvas()
        self._set_status("Ghost draw offset cleared")

    # ---------- Khewat / Wanda before-after (Stage D) ----------
    def _on_division_source_changed(self, _index: int = 0) -> None:
        if not hasattr(self, 'division_source_combo'):
            return
        is_saved = self.division_source_combo.currentIndex() == 0
        self.division_saved_widget.setVisible(is_saved)
        self.division_excel_widget.setVisible(not is_saved)

    def _set_division_data(self, data: dict) -> None:
        self._division_data = data
        before_count = len(data.get('before_land') or [])
        wandas = data.get('wandas') or []
        part_count = sum(len(w.get('land_parts') or []) for w in wandas)
        warning_count = len(data.get('warnings') or [])
        msg = (
            f"Loaded {data.get('source_label', 'source')}: "
            f"{before_count} before row(s), {len(wandas)} Wanda(s), {part_count} after part(s)."
        )
        if warning_count:
            first = data['warnings'][0]
            msg += f" {warning_count} note(s): {first}"
        self.division_preview_label.setText(msg)
        self._set_status(msg)

    def _load_saved_khewats(self) -> None:
        from shajra.services import jeem_source_service
        try:
            records = jeem_source_service.list_saved_khewats()
        except jeem_source_service.JeemSourceError as exc:
            QMessageBox.warning(self, "Saved khewats", str(exc))
            return
        self._saved_khewat_records = records
        mauzas = sorted({str(r.get("mauza") or "").strip() for r in records if str(r.get("mauza") or "").strip()})
        current = self.jeem_mauza_combo.currentData() if hasattr(self, "jeem_mauza_combo") else ""
        self.jeem_mauza_combo.blockSignals(True)
        self.jeem_mauza_combo.clear()
        self.jeem_mauza_combo.addItem("All mauzas", "")
        for mauza in mauzas:
            self.jeem_mauza_combo.addItem(mauza, mauza)
        idx = self.jeem_mauza_combo.findData(current or "")
        self.jeem_mauza_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.jeem_mauza_combo.blockSignals(False)
        self._refresh_saved_khewat_list()
        if not records:
            self._set_status("No saved khewats found in the local Naqsha database.")
        else:
            self._set_status(f"Loaded {len(records)} saved khewat(s) from {len(mauzas)} mauza(s).")

    def _refresh_saved_khewat_list(self, *_args) -> None:
        lst = getattr(self, "jeem_saved_khewat_list", None)
        if lst is None:
            return
        mauza = str(self.jeem_mauza_combo.currentData() or "").strip().lower() if hasattr(self, "jeem_mauza_combo") else ""
        query = str(self.jeem_khewat_search_input.text() or "").strip().lower() if hasattr(self, "jeem_khewat_search_input") else ""
        lst.blockSignals(True)
        lst.clear()
        for r in getattr(self, "_saved_khewat_records", []) or []:
            rec_mauza = str(r.get("mauza") or "").strip()
            label = str(r.get("label") or "")
            hay = " ".join([
                label, rec_mauza,
                str(r.get("khewat_no") or ""),
                str(r.get("khatoni_no") or ""),
                str(r.get("qanoongoi") or ""),
            ]).lower()
            if mauza and rec_mauza.lower() != mauza:
                continue
            if query and query not in hay:
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, r.get("id"))
            item.setToolTip(f"Mauza: {rec_mauza or '-'} | Khewat: {r.get('khewat_no') or '-'}")
            lst.addItem(item)
        lst.blockSignals(False)

    def _load_selected_saved_khewat(self) -> None:
        lst = getattr(self, "jeem_saved_khewat_list", None)
        if lst is None:
            return
        item = lst.currentItem()
        if item is None:
            return
        rid = item.data(Qt.ItemDataRole.UserRole)
        if rid is None:
            return
        from shajra.services import jeem_source_service
        try:
            data = jeem_source_service.load_saved_khewat_division(int(rid))
        except jeem_source_service.JeemSourceError as exc:
            QMessageBox.warning(self, "Saved khewat", str(exc))
            return
        self._set_division_data(data)

    def _import_jeem_excel(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Upload Jeem Excel", "", "Excel workbooks (*.xlsx *.xlsm)"
        )
        if not path:
            return
        from shajra.services import jeem_source_service
        try:
            data = jeem_source_service.parse_jeem_excel(path)
        except jeem_source_service.JeemSourceError as exc:
            QMessageBox.warning(self, "Jeem Excel", str(exc))
            return
        self._set_division_data(data)

    def _add_khewat_division(self) -> None:
        data = getattr(self, '_division_data', None)
        if data is None:
            QMessageBox.information(self, "Khewat division", "Load a saved khewat or upload a Jeem Excel first.")
            return
        from uuid import uuid4
        from shajra.models.project import KhewatDivisionOverlay
        from shajra.services.jeem_source_service import division_to_model_rows
        before, parts = division_to_model_rows(data)
        default_name = f"Division {data.get('source_label', '')}".strip()
        name = self.division_name_input.text().strip() or default_name
        div = KhewatDivisionOverlay(
            division_id=uuid4().hex[:10],
            name=name,
            source_kind=str(data.get('source_kind') or ''),
            source_label=str(data.get('source_label') or ''),
            location_text=str(data.get('location_text') or ''),
            before_land=before,
            wanda_parts=parts,
            show_before=self.division_show_before_cb.isChecked(),
            show_after=self.division_show_after_cb.isChecked(),
            notes="; ".join(data.get('warnings') or []),
        )
        self._push_undo()
        self._project.khewat_divisions.append(div)
        self._refresh_divisions_list()
        self.divisions_list.setCurrentRow(len(self._project.khewat_divisions) - 1)
        self._refresh_canvas()
        self._set_status(f"Added {name}: {len(before)} before row(s), {len(parts)} Wanda part(s)")

    def _refresh_divisions_list(self) -> None:
        lst = getattr(self, 'divisions_list', None)
        if lst is None:
            return
        lst.blockSignals(True)
        lst.clear()
        for div in getattr(self._project, 'khewat_divisions', []) or []:
            item = QListWidgetItem(
                f"{div.name} ({len(div.before_land)} before / {len(div.wanda_parts)} Wanda parts)"
            )
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if div.visible else Qt.CheckState.Unchecked
            )
            item.setData(Qt.ItemDataRole.UserRole, div.division_id)
            item.setToolTip(
                f"Source: {div.source_label}\nBefore: {len(div.before_land)} row(s)\n"
                f"After: {len(div.wanda_parts)} Wanda part(s)"
            )
            lst.addItem(item)
        lst.blockSignals(False)

    def _selected_division(self):
        lst = getattr(self, 'divisions_list', None)
        if lst is None:
            return None
        item = lst.currentItem()
        if item is None:
            return None
        did = str(item.data(Qt.ItemDataRole.UserRole) or '')
        for div in getattr(self._project, 'khewat_divisions', []) or []:
            if div.division_id == did:
                return div
        return None

    def _delete_khewat_division(self) -> None:
        div = self._selected_division()
        if div is None:
            return
        self._push_undo()
        self._project.khewat_divisions = [
            d for d in self._project.khewat_divisions if d.division_id != div.division_id
        ]
        self._refresh_divisions_list()
        self._refresh_canvas()
        self._set_status(f"Removed division: {div.name}")

    def _on_division_toggle_or_select(self, _row: int) -> None:
        div = self._selected_division()
        if div is None:
            return
        self.division_show_before_cb.blockSignals(True)
        self.division_show_before_cb.setChecked(div.show_before)
        self.division_show_before_cb.blockSignals(False)
        self.division_show_after_cb.blockSignals(True)
        self.division_show_after_cb.setChecked(div.show_after)
        self.division_show_after_cb.blockSignals(False)
        if hasattr(self, 'division_offset_x_input'):
            self.division_offset_x_input.blockSignals(True)
            self.division_offset_x_input.setValue(float(getattr(div, 'schematic_offset_x_karam', 0) or 0))
            self.division_offset_x_input.blockSignals(False)
        if hasattr(self, 'division_offset_y_input'):
            self.division_offset_y_input.blockSignals(True)
            self.division_offset_y_input.setValue(float(getattr(div, 'schematic_offset_y_karam', 0) or 0))
            self.division_offset_y_input.blockSignals(False)

    def _apply_division_position(self) -> None:
        div = self._selected_division()
        if div is None:
            QMessageBox.warning(self, "Division position", "Select a khewat division first.")
            return
        self._push_undo()
        div.schematic_offset_x_karam = Decimal(str(self.division_offset_x_input.value()))
        div.schematic_offset_y_karam = Decimal(str(self.division_offset_y_input.value()))
        self._refresh_canvas()
        self._update_window_title()
        self._set_status(f"Division schematic position updated: {div.name}")

    def _on_division_drag(self, division_id: str | None) -> None:
        """Sync position inputs/undo state with direct schematic drag on canvas."""
        if division_id is not None:
            self._push_undo()
            lst = getattr(self, 'divisions_list', None)
            if lst is not None:
                for row in range(lst.count()):
                    if str(lst.item(row).data(Qt.ItemDataRole.UserRole) or '') == division_id:
                        lst.blockSignals(True)
                        lst.setCurrentRow(row)
                        lst.blockSignals(False)
                        self._on_division_toggle_or_select(row)
                        break
            self._set_status("Dragging division schematic")
            return
        div = self._selected_division()
        if div is not None and hasattr(self, 'division_offset_x_input'):
            self.division_offset_x_input.blockSignals(True)
            self.division_offset_x_input.setValue(float(getattr(div, 'schematic_offset_x_karam', 0) or 0))
            self.division_offset_x_input.blockSignals(False)
        if div is not None and hasattr(self, 'division_offset_y_input'):
            self.division_offset_y_input.blockSignals(True)
            self.division_offset_y_input.setValue(float(getattr(div, 'schematic_offset_y_karam', 0) or 0))
            self.division_offset_y_input.blockSignals(False)
        self._update_window_title()
        self._set_status("Division schematic position updated")

    def _on_division_visibility_changed(self, item) -> None:
        did = str(item.data(Qt.ItemDataRole.UserRole) or '')
        visible = item.checkState() == Qt.CheckState.Checked
        for div in getattr(self._project, 'khewat_divisions', []) or []:
            if div.division_id == did:
                if div.visible != visible:
                    self._push_undo()
                    div.visible = visible
                    self._refresh_canvas()
                return

    # ---------- Stage 4: Wanda division on selected killa ----------
    def _selected_division_or_warn(self):
        div = self._selected_division()
        if div is None:
            QMessageBox.warning(self, "Wanda division", "Select a khewat division first (load/import and add a division, then select it in the list).")
        return div

    def _wanda_division_defaults(self, base_killa_no: str) -> tuple[str, str, str, str]:
        wanda_no = self.div_wanda_no_input.text().strip() if hasattr(self, 'div_wanda_no_input') else ''
        wanda_name = self.div_wanda_name_input.text().strip() if hasattr(self, 'div_wanda_name_input') else ''
        try:
            defaults = split_killa_number(str(base_killa_no), 2)
        except Exception:
            defaults = [f"{base_killa_no}/1", f"{base_killa_no}/2"]
        p1 = normalize_killa_number(self.div_part1_input.text()) if hasattr(self, 'div_part1_input') else ''
        p2 = normalize_killa_number(self.div_part2_input.text()) if hasattr(self, 'div_part2_input') else ''
        return wanda_no, wanda_name, (p1 or defaults[0]), (p2 or (defaults[1] if len(defaults) > 1 else f"{base_killa_no}/2"))

    def _record_wanda_parts_for_split(self, div, sq_no: int, before_killa_no: str, part_killas: list[Killa], wanda_no: str, wanda_name: str) -> None:
        from shajra.models.project import DivisionLandRow, DivisionWandaPart
        # ensure before row exists
        if not any(str(r.square_no) == str(sq_no) and str(r.killa_no) == str(before_killa_no) for r in div.before_land):
            div.before_land.append(DivisionLandRow(square_no=str(sq_no), killa_no=str(before_killa_no), area_text=""))
        # replace previous parts for same before killa in this division (same wanda context)
        kept = []
        for p in (div.wanda_parts or []):
            same = str(p.square_no) == str(sq_no) and str(p.before_killa_no or '') == str(before_killa_no)
            if same and wanda_no and str(p.wanda_no or '') == str(wanda_no):
                continue
            if same and not wanda_no:
                continue
            kept.append(p)
        div.wanda_parts = kept
        for part in part_killas:
            div.wanda_parts.append(DivisionWandaPart(
                wanda_no=str(wanda_no or ''),
                wanda_name=str(wanda_name or ''),
                square_no=str(sq_no),
                killa_no=str(part.number),
                part_label=str(part.number),
                area_text="",
                owner_name="",
                before_killa_no=str(before_killa_no),
            ))

    def _divide_selected_killa_for_wanda_by_distance(self) -> None:
        div = self._selected_division_or_warn()
        if div is None:
            return
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        sq = self._get_square(sq_no)
        k = self._get_killa(sq_no, k_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "Wanda division", "Select a killa on the map first.")
            return
        wanda_no, wanda_name, p1, p2 = self._wanda_division_defaults(str(k.number))
        direction = self.div_split_direction_input.currentText() if hasattr(self, 'div_split_direction_input') else 'Vertical (E-W split)'
        from_side = self.div_split_from_input.currentText() if hasattr(self, 'div_split_from_input') else 'West'
        dist_text = self.div_split_distance_input.text().strip() if hasattr(self, 'div_split_distance_input') else ''
        try:
            dist = Decimal(dist_text)
            if dist <= 0:
                raise ValueError("Distance must be > 0")
        except Exception as exc:
            QMessageBox.warning(self, "Wanda division", f"Enter a valid E/W/N/S distance in karams. {exc}")
            return
        idx = sq.killas.index(k)
        try:
            new_killas = self._geometric_split_killa(k, direction, from_side, dist, p1, p2)
        except Exception as exc:
            QMessageBox.warning(self, "Wanda division", str(exc))
            return
        self._push_undo()
        sq.killas[idx:idx + 1] = new_killas
        sq.is_partial = True
        self._record_wanda_parts_for_split(div, int(sq_no), str(k_no), new_killas, wanda_no, wanda_name)
        self.canvas.selected_killa = new_killas[0].number if new_killas else None
        self._refresh_divisions_list()
        # reselect division
        for i in range(self.divisions_list.count()):
            if str(self.divisions_list.item(i).data(Qt.ItemDataRole.UserRole) or '') == div.division_id:
                self.divisions_list.setCurrentRow(i)
                break
        self._refresh_canvas()
        self._update_selection_label(sq_no, self.canvas.selected_killa)
        self._set_status(f"Wanda division: split killa {k_no} into {len(new_killas)} part(s) for Wanda {wanda_no or '?'}")

    def _divide_selected_killa_for_wanda_by_line(self) -> None:
        div = self._selected_division_or_warn()
        if div is None:
            return
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        sq = self._get_square(sq_no)
        k = self._get_killa(sq_no, k_no)
        if sq is None or k is None:
            QMessageBox.warning(self, "Wanda division", "Select a killa on the map first.")
            return
        # Find a line/polyline to use: selected symbol if polyline, else last polyline
        sym = None
        idx_sym = self.symbols_list.currentIndex() if hasattr(self, "symbols_list") else -1
        if 0 <= idx_sym < len(self._project.symbols):
            cand = self._project.symbols[idx_sym]
            if (cand.shape or "").lower() == "polyline" and len(cand.points) >= 2:
                sym = cand
        if sym is None:
            for cand in reversed(self._project.symbols):
                if (cand.shape or "").lower() == "polyline" and len(cand.points) >= 2:
                    sym = cand
                    break
        if sym is None:
            QMessageBox.warning(self, "Wanda division", "Draw/select a segmented line first (Line drawing tool), then divide by line.")
            return
        try:
            p1 = sym.points[0]
            p2 = sym.points[-1]
            def _xy(p):
                if isinstance(p, dict):
                    return (Decimal(str(p.get("x_karam", 0))), Decimal(str(p.get("y_karam", 0))))
                return (Decimal(str(getattr(p, "x_karam", 0))), Decimal(str(getattr(p, "y_karam", 0))))
            a = _xy(p1)
            b = _xy(p2)
        except Exception as ex:
            QMessageBox.warning(self, "Wanda division", f"Line points invalid: {ex}")
            return
        # convert to square-local coords
        x0 = Decimal(sq.grid_col) * self._project.grid.square_width_karams
        y0 = Decimal(sq.grid_row) * self._project.grid.square_height_karams
        a = (a[0] - x0, a[1] - y0)
        b = (b[0] - x0, b[1] - y0)
        poly = killa_polygon_points(k, self._project.grid)
        parts = split_polygon_by_line(poly, a, b)
        if not parts:
            QMessageBox.warning(self, "Wanda division", "The drawn line does not cleanly split the selected killa. Draw a line that crosses the killa.")
            return
        left, right = parts
        wanda_no, wanda_name, name1, name2 = self._wanda_division_defaults(str(k.number))

        def mk(number, pts):
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            return Killa(
                number=number,
                row=k.row, col=k.col,
                width_karams=max(xs) - min(xs),
                height_karams=max(ys) - min(ys),
                is_partial=True,
                parent_number=str(k.number),
                notes=k.notes,
                x_offset_karams=min(xs),
                y_offset_karams=min(ys),
                polygon_points=[{"x": str(x), "y": str(y)} for x, y in pts],
            )

        new_killas = [mk(name1, left), mk(name2, right)]
        idx = sq.killas.index(k)
        self._push_undo()
        sq.killas[idx:idx + 1] = new_killas
        sq.is_partial = True
        self._record_wanda_parts_for_split(div, int(sq_no), str(k_no), new_killas, wanda_no, wanda_name)
        self.canvas.selected_killa = new_killas[0].number if new_killas else None
        self.canvas.selected_cells = {(int(sq.number), str(new_killas[0].number))}
        self._refresh_divisions_list()
        for i in range(self.divisions_list.count()):
            if str(self.divisions_list.item(i).data(Qt.ItemDataRole.UserRole) or '') == div.division_id:
                self.divisions_list.setCurrentRow(i)
                break
        self._refresh_canvas()
        self._update_selection_label(sq_no, self.canvas.selected_killa)
        self._set_status(f"Wanda division: line-split killa {k_no} into {len(new_killas)} part(s) for Wanda {wanda_no or '?'}")

    def _on_division_before_toggled(self, checked: bool) -> None:
        div = self._selected_division()
        if div is not None and div.show_before != bool(checked):
            self._push_undo()
            div.show_before = bool(checked)
            self._refresh_canvas()

    def _on_division_after_toggled(self, checked: bool) -> None:
        div = self._selected_division()
        if div is not None and div.show_after != bool(checked):
            self._push_undo()
            div.show_after = bool(checked)
            self._refresh_canvas()

    def _refresh_guides_list(self) -> None:
        if not hasattr(self, 'guides_list'):
            return
        self.guides_list.blockSignals(True)
        self.guides_list.clear()
        for idx, guide in enumerate(getattr(self._project, 'guides', None) or []):
            tag = 'V' if str(guide.orientation).lower().startswith('v') else 'H'
            self.guides_list.addItem(f"{tag} @ {guide.position_karam} karam", idx)
        sel = getattr(self.canvas, 'selected_guide_index', None)
        if sel is not None and 0 <= sel < self.guides_list.count():
            self.guides_list.setCurrentIndex(sel)
        self.guides_list.blockSignals(False)

    def _on_guides_list_selected(self, index: int) -> None:
        if index < 0 or not hasattr(self, 'guides_list'):
            return
        idx = self.guides_list.itemData(index)
        if idx is None:
            return
        self.canvas.selected_guide_index = int(idx)
        self.canvas.viewport().update()

    def _add_guide_from_form(self) -> None:
        from decimal import Decimal, InvalidOperation
        try:
            pos = Decimal(self.guide_position_input.text().strip() or '0')
        except InvalidOperation:
            QMessageBox.warning(self, 'Invalid guide', 'Enter a numeric guide position in karams.')
            return
        orient = 'vertical' if self.guide_orientation_input.currentIndex() == 0 else 'horizontal'
        self._add_guide(orient, pos)

    def _on_guide_added_from_ruler(self, orient: str, position) -> None:
        from decimal import Decimal
        self._add_guide(str(orient), Decimal(str(position)))

    def _add_guide(self, orient: str, position) -> None:
        from decimal import Decimal
        from shajra.models.project import MapGuide
        orient = 'vertical' if str(orient).lower().startswith('v') else 'horizontal'
        self._push_undo()
        guide = MapGuide(orientation=orient, position_karam=Decimal(str(position)), layer_id=str(getattr(self._project, 'active_layer_id', '') or ''))
        self._project.guides.append(guide)
        self.canvas.selected_guide_index = len(self._project.guides) - 1
        self._refresh_guides_list()
        self.canvas.viewport().update()
        self._set_status(f"Added {orient} guide at {guide.position_karam} karam (drag on canvas to move)")

    def _remove_selected_guide(self) -> None:
        idx = getattr(self.canvas, 'selected_guide_index', None)
        if idx is None or not (0 <= idx < len(getattr(self._project, 'guides', None) or [])):
            QMessageBox.warning(self, 'No guide selected', 'Select a guide in the Guides list or drag a guide on canvas.')
            return
        self._push_undo()
        self._project.guides.pop(idx)
        self.canvas.selected_guide_index = None
        self._refresh_guides_list()
        self.canvas.viewport().update()
        self._set_status('Removed guide')

    def _clear_guides(self) -> None:
        if not getattr(self._project, 'guides', None):
            return
        self._push_undo()
        self._project.guides.clear()
        self.canvas.selected_guide_index = None
        self._refresh_guides_list()
        self.canvas.viewport().update()
        self._set_status('Cleared guides')

    def _info_button(self, title: str, text: str) -> QToolButton:
        btn = QToolButton()
        btn.setText("i")
        btn.setToolTip(f"Info: {title}")
        btn.setAutoRaise(True)
        btn.setFixedSize(20, 20)
        btn.setStyleSheet("QToolButton{font-weight:bold;color:#2563EB;border:1px solid #93C5FD;border-radius:10px;}")
        btn.clicked.connect(lambda: QMessageBox.information(self, title, text))
        return btn

    def _wrap_with_info(self, widget: QWidget, title: str, text: str) -> QWidget:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        if isinstance(widget, QWidget):
            row.addWidget(widget, 1)
        row.addWidget(self._info_button(title, text))
        wrap = QWidget()
        wrap.setLayout(row)
        return wrap

    def _label_with_info(self, label: str, title: str, text: str) -> QWidget:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(QLabel(label))
        row.addWidget(self._info_button(title, text))
        row.addStretch(1)
        wrap = QWidget()
        wrap.setLayout(row)
        return wrap

    def _make_color_field(self, initial: str) -> tuple[QLineEdit, QWidget]:
        line = QLineEdit(initial)
        btn = QPushButton("Pick")
        btn.setFixedWidth(52)
        def pick():
            col = QColorDialog.getColor(QColor(line.text().strip() or initial or "#000000"), self, "Select color")
            if col.isValid():
                line.setText(col.name().upper())
        btn.clicked.connect(pick)
        wrap = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(line, 1)
        row.addWidget(btn)
        return line, wrap

    def eventFilter(self, obj, event):  # type: ignore[override]
        # Command palette opens only on two standalone RIGHT Shift presses
        # within 1500 ms with no other key pressed in between.
        if event.type() in (event.Type.KeyPress, event.Type.KeyRelease):
            key = getattr(event, 'key', lambda: None)()
            mods = getattr(event, 'modifiers', lambda: Qt.KeyboardModifier.NoModifier)()
            other_mods = mods & ~(Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier)
            is_auto_repeat = bool(getattr(event, 'isAutoRepeat', lambda: False)())
            is_right_shift = _is_right_shift_event(event)
            # Always clear temporary Space pan if focus leaves the canvas mid-drag.
            if event.type() == event.Type.KeyRelease and key == Qt.Key.Key_Space:
                self.canvas._space_held = False
                self.canvas._update_tool_cursor()
            if is_right_shift and not is_auto_repeat and not other_mods:
                if event.type() == event.Type.KeyPress:
                    if self._last_shift_press.isValid() and self._last_shift_press.elapsed() <= 1500:
                        self._last_shift_press.invalidate()
                        from PySide6.QtWidgets import QApplication
                        if QApplication.activeModalWidget() is None:
                            self._open_command_palette()
                        return True
                    self._last_shift_press.restart()
            elif key == Qt.Key.Key_Shift and event.type() == event.Type.KeyRelease and not other_mods and not is_auto_repeat:
                vk = int(getattr(event, 'nativeVirtualKey', lambda: 0)() or 0)
                scan = int(getattr(event, 'nativeScanCode', lambda: 0)() or 0)
                native_mods = int(getattr(event, 'nativeModifiers', lambda: 0)() or 0)
                is_left_shift = vk in (0xA0, 160) or scan == 42 or bool(native_mods & 0x01000000)
                # Generic Shift release without side info must not disarm the right-Shift press.
                if is_left_shift:
                    self._last_shift_press.invalidate()
            else:
                # Single left shift or any other key cancels the gesture.
                self._last_shift_press.invalidate()
        return super().eventFilter(obj, event)

    def _action_handlers(self) -> dict[str, object]:
        """Single source of callables for every ACTION_SPECS key."""
        def focus(attr: str):
            return lambda: (getattr(self, attr).setFocus(), getattr(self, attr).activateWindow()) if hasattr(self, attr) else None

        def toggle_checkbox(attr: str):
            return lambda: getattr(self, attr).click() if hasattr(self, attr) else None

        def trigger_section(name: str):
            return lambda: self._section_actions[name][0].trigger() if hasattr(self, '_section_actions') and name in self._section_actions else None

        return {
            "new_project": self._new_project,
            "open_project": self._open_project,
            "save_project": self._save_project,
            "save_project_as": self._save_project_as,
            "clear_recent_files": self._clear_recent_files,
            "exit_app": self.close,
            "command_palette": self._open_command_palette,
            "settings_dialog": self._open_settings_dialog,
            "keyboard_shortcuts": self._open_shortcuts_dialog,
            "fit_view": self.canvas.fit_project,
            "zoom_in": self.canvas.zoom_in,
            "zoom_out": self.canvas.zoom_out,
            "reset_window_layout": self._reset_window_layout,
            "undo": self._undo_action,
            "redo": self._redo_action,
            "find_square_or_killa": lambda: (self.find_input.setFocus(), self.find_input.selectAll()),
            "focus_tools_search": focus("tools_search_input"),
            "focus_properties_search": focus("props_search_input"),
            "view_tools_panel": self.tools_dock.toggleViewAction().trigger,
            "view_properties_panel": self.props_dock.toggleViewAction().trigger,
            "view_info_panel": self.info_dock.toggleViewAction().trigger,
            "section_project_metadata": trigger_section("Project / Metadata"),
            "section_title_footer": trigger_section("Title / Footer"),
            "section_area_totals": trigger_section("Area Totals"),
            "section_scale_display": trigger_section("Scale / Display"),
            "section_map_layers": trigger_section("Map Layers"),
            "add_map_layer": self._add_map_layer,
            "rename_map_layer": self._rename_map_layer,
            "delete_map_layer": self._delete_map_layer,
            "set_active_map_layer": self._set_active_layer,
            "section_ghost_map": trigger_section("Ghost Map / Offset Copy"),
            "section_khewat_divisions": trigger_section("Khewat / Wanda (Before-After)"),
            "load_saved_khewats": self._load_saved_khewats,
            "import_jeem_excel": self._import_jeem_excel,
            "add_khewat_division": self._add_khewat_division,
            "delete_khewat_division": self._delete_khewat_division,
            "divide_killa_wanda_by_distance": self._divide_selected_killa_for_wanda_by_distance,
            "divide_killa_wanda_by_line": self._divide_selected_killa_for_wanda_by_line,
            "add_ghost_overlay": self._add_ghost_overlay,
            "apply_ghost_properties": self._apply_ghost_overlay_changes,
            "delete_ghost_overlay": self._delete_ghost_overlay,
            "set_ghost_draw_target": self._set_ghost_draw_target,
            "clear_ghost_draw_target": self._clear_ghost_draw_target,
            "section_symbols": trigger_section("Symbols / Village Marks"),
            "section_squares": trigger_section("Squares / Placement"),
            "section_selection_edit": trigger_section("Selection / Edit"),
            "section_text_labels": trigger_section("Text / Labels"),
            "section_split_killa": trigger_section("Split / Killa"),
            "section_history_info": trigger_section("History / Info"),
            "save_workspace_layout": self._save_workspace_layout,
            "load_workspace_layout": self._load_workspace_layout,
            "reset_workspace_layout": self._reset_workspace_layout,
            "save_panel_preset": self._save_panel_preset,
            "load_panel_preset": self._load_panel_preset_dialog,
            "delete_panel_preset": self._delete_panel_preset_dialog,
            "assign_panel_preset_shortcut": self._assign_shortcut_to_panel_preset,
            "apply_last_panel_preset": self._apply_last_panel_preset,
            "apply_panel_preset_1": lambda: self._apply_panel_preset_slot(1),
            "apply_panel_preset_2": lambda: self._apply_panel_preset_slot(2),
            "apply_panel_preset_3": lambda: self._apply_panel_preset_slot(3),
            "apply_panel_preset_4": lambda: self._apply_panel_preset_slot(4),
            "apply_panel_preset_5": lambda: self._apply_panel_preset_slot(5),
            "tool_select": lambda: self._set_active_tool('select'),
            "tool_hand": lambda: self._set_active_tool('hand'),
            "tool_move": lambda: self._set_active_tool('move'),
            "tool_point": lambda: self._set_active_tool('point'),
            "tool_line": lambda: self._set_active_tool('line'),
            "tool_insert_vertex": lambda: self._set_active_tool('insert_vertex'),
            "tool_delete_vertex": lambda: self._set_active_tool('delete_vertex'),
            "tool_text": lambda: self._set_active_tool('text'),
            "tool_corridor": lambda: self._set_active_tool('corridor'),
            "apply_settings": self._apply_settings,
            "add_square": self._add_n_squares,
            "add_one_square": self._add_one_square,
            "add_square_at_position": self._add_square_at_position,
            "add_square_left": lambda: self._add_square_adjacent('left'),
            "add_square_right": lambda: self._add_square_adjacent('right'),
            "relayout_squares": self._relayout_squares,
            "remove_square": self._remove_square,
            "clear_squares": self._clear_squares,
            "move_square": self._move_selected_square,
            "apply_square_boundary": self._apply_square_boundary,
            "clear_square_cut": self._clear_square_cut,
            "toggle_measurements": self._toggle_measurements,
            "toggle_killa_names": toggle_checkbox("show_killa_names_cb"),
            "toggle_rulers": toggle_checkbox("show_rulers_cb"),
            "toggle_guides": toggle_checkbox("show_guides_cb"),
            "toggle_snap_guides": toggle_checkbox("snap_guides_cb"),
            "toggle_snap_enabled": lambda: self._toggle_snap_enabled(not self.snap_enabled_input.isChecked()),
            "add_guide": self._add_guide_from_form,
            "add_vertical_guide": lambda: (self.guide_orientation_input.setCurrentIndex(0), self._add_guide_from_form()),
            "add_horizontal_guide": lambda: (self.guide_orientation_input.setCurrentIndex(1), self._add_guide_from_form()),
            "remove_selected_guide": self._remove_selected_guide,
            "clear_guides": self._clear_guides,
            "focus_ruler_unit": focus("ruler_unit_input"),
            "focus_border_units_scope": focus("border_scope_input"),
            "focus_guide_orientation": focus("guide_orientation_input"),
            "focus_guide_position": focus("guide_position_input"),
            "focus_guides_list": focus("guides_list"),
            "add_symbol": self._add_symbol,
            "toggle_point_placement": self._toggle_point_placement_from_shortcut,
            "toggle_line_drawing": self._toggle_line_drawing_from_shortcut,
            "finish_line": self._finish_line_drawing,
            "cancel_line": self._cancel_line_drawing,
            "finish_corridor": self._finish_corridor,
            "cancel_corridor": self._cancel_corridor,
            "apply_corridor_cut": self._apply_corridor_cut,
            "apply_corridor_properties": self._apply_corridor_properties,
            "toggle_symbol_legend": self._toggle_symbol_legend,
            "preview_corridor_impact": self._preview_corridor_impact,
            "add_corridor_killa_step": self._add_corridor_killa_step,
            "delete_selected_corridor": self._delete_selected_corridor,
            "toggle_symbol_move_mode": self._toggle_symbol_move_from_shortcut,
            "remove_selected_symbol": self._remove_selected_symbol,
            "delete_selected_symbol": self._delete_selected_symbol,
            "clear_all_symbols": self._clear_all_symbols,
            "move_selected_symbol": self._move_selected_symbol,
            "duplicate_selected_symbol": self._duplicate_selected_symbol,
            "delete_selected_vertex": self._delete_selected_vertex,
            "focus_snap_enable": focus("snap_enabled_input"),
            "focus_snap_step": focus("snap_step_input"),
            "focus_snap_unit": focus("snap_unit_input"),
            "focus_feet_per_karam": focus("feet_per_karam_input"),
            "focus_symbol_size": focus("symbol_size_input"),
            "focus_add_count": focus("add_count_input"),
            "focus_killa_width": focus("killa_width_input"),
            "focus_killa_height": focus("killa_height_input"),
            "add_label_at_default": self._add_label_at_default,
            "apply_selected_label_style": self._apply_selected_label_style,
            "delete_selected_label": self._delete_selected_label,
            "duplicate_selected_label": self._duplicate_selected_label,
            "copy_label_style": self._copy_selected_label_style,
            "paste_label_style": self._paste_selected_label_style,
            "fit_label_frame_to_text": self._fit_selected_label_frame_to_text,
            "align_all_labels": self._apply_alignment_to_all_labels,
            "toggle_selected_label_visible": self._toggle_selected_label_visible,
            "toggle_selected_label_lock": self._toggle_selected_label_lock,
            "raise_selected_label": self._raise_selected_label,
            "lower_selected_label": self._lower_selected_label,
            "set_label_position": self._set_selected_label_position,
            "auto_size_label_frame": self._auto_size_selected_label_frame,
            "focus_label_layer_name": focus("label_layer_name_input"),
            "focus_label_style": lambda: self._focus_text_tab("Character", "label_font_input"),
            "focus_label_paragraph": lambda: self._focus_text_tab("Paragraph", "label_align_input"),
            "focus_label_effects": lambda: self._focus_text_tab("Effects / Layer", "label_bg_color_input"),
            "focus_label_text": focus("label_text_input"),
            "focus_label_font": focus("label_font_input"),
            "focus_label_size": focus("label_size_input"),
            "focus_label_color": focus("label_color_input"),
            "focus_label_rotation": focus("label_rotation_input"),
            "focus_labels_list": focus("labels_list"),
            "split_killa": self._split_selected_killa,
            "split_killa_by_line": self._split_selected_killa_by_line,
            "merge_killas": self._merge_selected_killas,
            "rename_killa": self._rename_selected_killa,
            "set_killa_name": self._set_selected_killa_name,
            "apply_killa_size": self._apply_killa_size,
            "delete_killa": self._delete_selected_killa,
            "export_svg": self._export_svg,
            "export_png": self._export_png,
            "export_jpg": self._export_jpg,
            "export_pdf": self._export_pdf,
            "export_selected_killa_png": self._export_selected_killa_png,
        }

    def _command_list(self) -> list[tuple[str, str, object]]:
        cmds: list[tuple[str, str, object]] = []
        handlers = self._action_handlers()
        for key, label, _kw, _default in ACTION_SPECS:
            fn = handlers.get(key)
            if callable(fn):
                cmds.append((label, ACTION_KEYWORDS[key], fn))
        # Also collect menu actions so anything added to menus automatically appears.
        seen = {c[0].lower() for c in cmds}
        def collect(menu):
            for act in menu.actions():
                text = act.text().replace("&", "").strip()
                if text and text.lower() not in seen and act.isEnabled():
                    seen.add(text.lower())
                    cmds.append((text, text, act.trigger))
                sub = act.menu()
                if sub:
                    collect(sub)
        for menu in self.menuBar().findChildren(QMenu):
            collect(menu)
        return cmds

    def _show_tool_info(self) -> None:
        tool = getattr(self.canvas, 'active_tool', 'select')
        info = {
            'select': "Select tool: click a killa to select it. Drag empty space to pan.\nExample: click killa 5 to select, then split or rename it.",
            'hand': "Hand / Pan tool: left-drag to pan the canvas without drawing. Hold Space + left-drag with any tool for the same temporary Hand pan (Photoshop-style).\nExample: with Line tool active, hold Space and drag to re-center the map, release Space and continue clicking points.",
            'move': "Move/Pan tool: drag to pan the canvas. Use mouse wheel to zoom.\nExample: drag map to view another square.",
            'killa': "Insert Killa: click an empty grid slot to add a killa (uses Killa Width/Height settings).\nExample: set width 20, height 36, click an empty slot.",
            'text': "Text tool: click map to place text at that point.\nExample: click near a killa and type its label.",
            'symbol': "Symbol tool: click map to place selected symbol type.\nExample: choose Well symbol then click location.",
            'line': "Line tool: click points to draw polyline; right-click/double-click to finish.\nExample: draw a road line point by point.",
            'corridor': "Corridor tool: click map points to draw corridor centerline (draft history updates). Right-click/double-click or Finish corridor to save.\nExample: click along road path, then Finish corridor.",
        }.get(tool, f"Current tool: {tool}")
        QMessageBox.information(self, "Tool / Control Info", info + "\n\nTip: Most controls in the right dock have small 'i' info buttons with examples. Use Command Palette (Ctrl+K) to find commands.")

    def _open_command_palette(self) -> None:
        # Avoid nested palettes if Shift is pressed rapidly while one is open.
        for dlg in self.findChildren(CommandPaletteDialog):
            if dlg.isVisible():
                dlg.raise_(); dlg.activateWindow()
                return
        dlg = CommandPaletteDialog(self._command_list(), self)
        dlg.exec()

    def _toggle_line_drawing_from_shortcut(self) -> None:
        if hasattr(self, 'line_draw_btn'):
            self.line_draw_btn.setChecked(not self.line_draw_btn.isChecked())

    def _toggle_symbol_move_mode(self, checked: bool) -> None:
        self._set_active_tool('move' if checked else 'select')

    def _toggle_symbol_move_from_shortcut(self) -> None:
        if hasattr(self, 'move_symbol_mode_btn'):
            self.move_symbol_mode_btn.setChecked(not self.move_symbol_mode_btn.isChecked())

    def _label_style_from_form(self) -> dict:
        from decimal import Decimal
        from shajra.services.label_style import normalize_label_style

        def _f(field, default):
            try:
                return float((field.text() if hasattr(field, 'text') else field.currentText()).strip())
            except (TypeError, ValueError):
                return default

        caps_map = {"Normal": "normal", "UPPERCASE": "upper", "Small caps": "small"}
        vert_map = {"Normal": "normal", "Superscript": "super", "Subscript": "sub"}
        align_map = {"Left": "left", "Center": "center", "Right": "right", "Justify": "justify"}
        values = {
            "text": self.label_text_input.toPlainText(),
            "layer_name": self.label_layer_name_input.text(),
            "font_family": self.label_font_input.currentText() or "Arial",
            "font_size": _f(self.label_size_input, 10.0),
            "bold": bool(self.label_bold_cb.isChecked()),
            "italic": bool(self.label_italic_cb.isChecked()),
            "color": self.label_color_input.text().strip() or "#111827",
            "rotation": _f(self.label_rotation_input, 0.0),
            "underline": bool(self.label_underline_cb.isChecked()),
            "strike_out": bool(self.label_strike_cb.isChecked()),
            "caps": caps_map.get(self.label_caps_input.currentText(), "normal"),
            "vertical_align": vert_map.get(self.label_vert_input.currentText(), "normal"),
            "letter_spacing": float(self.label_tracking_input.value()),
            "horizontal_scale": int(self.label_hscale_input.value()),
            "opacity": int(self.label_opacity_input.value()),
            "align": align_map.get(self.label_align_input.currentText(), "left"),
            "line_spacing": float(self.label_leading_input.value()),
            "padding": float(self.label_padding_input.value()),
            "padding_top": float(self.label_pad_top_input.value()),
            "padding_right": float(self.label_pad_right_input.value()),
            "padding_bottom": float(self.label_pad_bottom_input.value()),
            "padding_left": float(self.label_pad_left_input.value()),
            "paragraph_space_before": float(self.label_para_before_input.value()),
            "paragraph_space_after": float(self.label_para_after_input.value()),
            "text_indent": float(self.label_indent_input.value()),
            "visible": bool(self.label_visible_cb.isChecked()),
            "locked": bool(self.label_locked_cb.isChecked()),
            "background_color": self.label_bg_color_input.text().strip(),
            "background_opacity": int(self.label_bg_opacity_input.value()),
            "outline_color": self.label_outline_color_input.text().strip(),
            "outline_width": float(self.label_outline_width_input.value()),
            "outline_opacity": int(self.label_outline_opacity_input.value()),
            "shadow_color": self.label_shadow_color_input.text().strip(),
            "shadow_offset_x": float(self.label_shadow_dx_input.value()),
            "shadow_offset_y": float(self.label_shadow_dy_input.value()),
            "shadow_blur": float(self.label_shadow_blur_input.value()),
            "shadow_opacity": int(self.label_shadow_opacity_input.value()),
            "corner_radius": float(self.label_corner_radius_input.value()),
        }
        style = normalize_label_style(values)
        style["text"] = values["text"]
        style["layer_name"] = values["layer_name"]
        def _d(field, default='0'):
            try:
                return Decimal((field.text() or '').strip() or default)
            except Exception:
                return Decimal(default)
        style["box_width_karam"] = max(Decimal('0'), _d(self.label_box_w_input, '0'))
        style["box_height_karam"] = max(Decimal('0'), _d(self.label_box_h_input, '0'))
        return style

    def _load_label_to_form(self, lbl) -> None:
        """Populate all text/layer controls from a saved MapLabel."""
        self.label_text_input.setPlainText(str(lbl.text or ''))
        self.label_layer_name_input.setText(str(getattr(lbl, 'layer_name', '') or ''))
        self.label_color_input.setText(str(lbl.color or '#111827'))
        self.label_rotation_input.setText(str(lbl.rotation))
        self.label_size_input.setText(str(lbl.font_size))
        self.label_bold_cb.setChecked(bool(lbl.bold))
        self.label_italic_cb.setChecked(bool(lbl.italic))
        self.label_underline_cb.setChecked(bool(getattr(lbl, 'underline', False)))
        self.label_strike_cb.setChecked(bool(getattr(lbl, 'strike_out', False)))
        self.label_x_input.setText(str(lbl.x_karam))
        self.label_y_input.setText(str(lbl.y_karam))
        self.label_box_w_input.setText(str(getattr(lbl, 'box_width_karam', 0) or 0))
        self.label_box_h_input.setText(str(getattr(lbl, 'box_height_karam', 0) or 0))
        caps_map = {"upper": "UPPERCASE", "small": "Small caps"}
        self.label_caps_input.setCurrentText(caps_map.get(str(getattr(lbl, 'caps', 'normal')), "Normal"))
        vert_map = {"super": "Superscript", "sub": "Subscript"}
        self.label_vert_input.setCurrentText(vert_map.get(str(getattr(lbl, 'vertical_align', 'normal')), "Normal"))
        try:
            self.label_tracking_input.setValue(float(getattr(lbl, 'letter_spacing', 0.0) or 0.0))
        except (TypeError, ValueError):
            self.label_tracking_input.setValue(0.0)
        try:
            self.label_hscale_input.setValue(int(getattr(lbl, 'horizontal_scale', 100) or 100))
        except (TypeError, ValueError):
            self.label_hscale_input.setValue(100)
        try:
            self.label_opacity_input.setValue(int(getattr(lbl, 'opacity', 100)))
        except (TypeError, ValueError):
            self.label_opacity_input.setValue(100)
        align_map = {"center": "Center", "right": "Right", "justify": "Justify"}
        self.label_align_input.setCurrentText(align_map.get(str(getattr(lbl, 'align', 'left')), "Left"))
        try:
            self.label_leading_input.setValue(float(getattr(lbl, 'line_spacing', 1.0) or 1.0))
        except (TypeError, ValueError):
            self.label_leading_input.setValue(1.0)
        try:
            self.label_padding_input.setValue(float(getattr(lbl, 'padding', 2.0) or 0.0))
        except (TypeError, ValueError):
            self.label_padding_input.setValue(2.0)
        self.label_visible_cb.setChecked(bool(getattr(lbl, 'visible', True)))
        self.label_locked_cb.setChecked(bool(getattr(lbl, 'locked', False)))
        self.label_bg_color_input.setText(str(getattr(lbl, 'background_color', '') or ''))
        self.label_bg_opacity_input.setValue(int(getattr(lbl, 'background_opacity', 100)))
        self.label_corner_radius_input.setValue(float(getattr(lbl, 'corner_radius', 0.0) or 0.0))
        self.label_outline_color_input.setText(str(getattr(lbl, 'outline_color', '') or ''))
        self.label_outline_width_input.setValue(float(getattr(lbl, 'outline_width', 0.0) or 0.0))
        self.label_outline_opacity_input.setValue(int(getattr(lbl, 'outline_opacity', 100)))
        self.label_shadow_color_input.setText(str(getattr(lbl, 'shadow_color', '') or ''))
        self.label_shadow_dx_input.setValue(float(getattr(lbl, 'shadow_offset_x', 0.0) or 0.0))
        self.label_shadow_dy_input.setValue(float(getattr(lbl, 'shadow_offset_y', 0.0) or 0.0))
        self.label_shadow_blur_input.setValue(float(getattr(lbl, 'shadow_blur', 0.0) or 0.0))
        self.label_shadow_opacity_input.setValue(int(getattr(lbl, 'shadow_opacity', 100)))
        # per-side padding / paragraph
        def _fv(v, d=0.0):
            try: return float(v)
            except Exception: return d
        p = _fv(getattr(lbl, 'padding', 2.0), 2.0)
        self.label_pad_top_input.setValue(_fv(getattr(lbl, 'padding_top', None) if getattr(lbl, 'padding_top', None) is not None else p, p))
        self.label_pad_right_input.setValue(_fv(getattr(lbl, 'padding_right', None) if getattr(lbl, 'padding_right', None) is not None else p, p))
        self.label_pad_bottom_input.setValue(_fv(getattr(lbl, 'padding_bottom', None) if getattr(lbl, 'padding_bottom', None) is not None else p, p))
        self.label_pad_left_input.setValue(_fv(getattr(lbl, 'padding_left', None) if getattr(lbl, 'padding_left', None) is not None else p, p))
        self.label_para_before_input.setValue(_fv(getattr(lbl, 'paragraph_space_before', 0.0), 0.0))
        self.label_para_after_input.setValue(_fv(getattr(lbl, 'paragraph_space_after', 0.0), 0.0))
        self.label_indent_input.setValue(_fv(getattr(lbl, 'text_indent', 0.0), 0.0))
        fi = self.label_font_input.findText(str(lbl.font_family or 'Arial'))
        if fi >= 0:
            self.label_font_input.setCurrentIndex(fi)
        else:
            self.label_font_input.setCurrentText(str(lbl.font_family or 'Arial'))

    def _refresh_labels_list(self) -> None:
        if not hasattr(self, 'labels_list'):
            return
        self.labels_list.blockSignals(True)
        self.labels_list.clear()
        for idx, lbl in enumerate(getattr(self._project, 'labels', None) or []):
            name = str(getattr(lbl, 'layer_name', '') or '').strip()
            preview = str(lbl.text or '').replace('\n', ' ')[:40]
            title = f"{idx+1}: {name} [{preview}]" if name else f"{idx+1}: {preview}"
            if not bool(getattr(lbl, 'visible', True)):
                title += " (hidden)"
            if bool(getattr(lbl, 'locked', False)):
                title += " (locked)"
            self.labels_list.addItem(title, idx)
        sel = getattr(self.canvas, 'selected_label_index', None)
        if sel is not None and 0 <= sel < self.labels_list.count():
            self.labels_list.setCurrentIndex(sel)
        self.labels_list.blockSignals(False)

    def _on_canvas_label_selected(self, index) -> None:
        self._refresh_labels_list()
        if index is not None and 0 <= index < len(getattr(self._project, 'labels', None) or []):
            lbl = self._project.labels[index]
            self._load_label_to_form(lbl)
            self._set_status(f"Selected text layer {index+1}")

    def _on_label_selected(self, index: int) -> None:
        idx = self.labels_list.itemData(index)
        if idx is None:
            return
        self.canvas.selected_label_index = int(idx)
        self.canvas.selected_symbol_index = None
        self._on_canvas_label_selected(int(idx))
        self._refresh_canvas()

    def _selected_label_index(self):
        idx = getattr(self.canvas, 'selected_label_index', None)
        labels = getattr(self._project, 'labels', None) or []
        return idx if idx is not None and 0 <= idx < len(labels) else None

    def _create_label_at(self, x_karam, y_karam) -> None:
        from decimal import Decimal, InvalidOperation
        from shajra.models.project import MapLabel
        style = self._label_style_from_form()
        if not style['text'].strip():
            QMessageBox.warning(self, "Empty text", "Enter text in 'Text / Labels' -> Text first.")
            return
        x_karam, y_karam = self._apply_ghost_draw_offset(x_karam, y_karam)
        self._push_undo()
        lbl = MapLabel(
            text=style['text'], x_karam=Decimal(str(x_karam)), y_karam=Decimal(str(y_karam)),
        )
        for key, value in style.items():
            if key != 'text' and hasattr(lbl, key):
                setattr(lbl, key, value)
        lbl.layer_id = str(getattr(self._project, 'active_layer_id', '') or '')
        self._project.labels.append(lbl)
        self.canvas.selected_label_index = len(self._project.labels) - 1
        self._refresh_labels_list()
        self._refresh_canvas()
        self._set_status(f"Placed text layer: {lbl.text.replace(chr(10), ' ')[:40]}")

    def _on_canvas_text(self, info: dict) -> None:
        self._create_label_at(info.get('x_karam', 0), info.get('y_karam', 0))

    def _add_label_at_default(self) -> None:
        self._create_label_at(0, 0)

    def _apply_selected_label_style(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label on canvas or in 'Text / Labels'.")
            return
        lbl = self._project.labels[idx]
        if bool(getattr(lbl, 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before editing it.")
            return
        self._push_undo()
        style = self._label_style_from_form()
        for key, value in style.items():
            if hasattr(lbl, key):
                setattr(lbl, key, value)
        self._refresh_labels_list()
        self._refresh_canvas()
        self._set_status(f"Updated text layer {idx+1}")

    def _auto_size_selected_label_frame(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        lbl = self._project.labels[idx]
        if bool(getattr(lbl, 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before editing it.")
            return
        self._push_undo()
        from decimal import Decimal
        lbl.box_width_karam = Decimal('0')
        lbl.box_height_karam = Decimal('0')
        self.label_box_w_input.setText('0')
        self.label_box_h_input.setText('0')
        self._refresh_canvas()
        self._set_status('Text frame set to auto size')

    def _copy_selected_label_style(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        from dataclasses import asdict
        style = asdict(self._project.labels[idx])
        for k in ("text", "x_karam", "y_karam", "layer_name"):
            style.pop(k, None)
        self._copied_label_style = style
        self._set_status("Copied text style (font/paragraph/effects/frame). Select another label and paste.")

    def _paste_selected_label_style(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a target text label first.")
            return
        style = getattr(self, "_copied_label_style", None)
        if not style:
            QMessageBox.information(self, "No copied style", "Copy a text style first.")
            return
        lbl = self._project.labels[idx]
        if bool(getattr(lbl, 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before editing it.")
            return
        self._push_undo()
        for k, v in style.items():
            if hasattr(lbl, k):
                setattr(lbl, k, v)
        self._refresh_labels_list()
        self._load_label_to_form(lbl)
        self._refresh_canvas()
        self._set_status("Pasted text style to selected label")

    def _fit_selected_label_frame_to_text(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        lbl = self._project.labels[idx]
        if bool(getattr(lbl, 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before editing it.")
            return
        self._push_undo()
        from decimal import Decimal
        lbl.box_width_karam = Decimal('0')
        lbl.box_height_karam = Decimal('0')
        self.label_box_w_input.setText('0')
        self.label_box_h_input.setText('0')
        self._refresh_canvas()
        self._set_status("Text frame fit to text (auto width/height)")

    def _apply_alignment_to_all_labels(self) -> None:
        if not self._project.labels:
            QMessageBox.information(self, "No text labels", "Add at least one text label first.")
            return
        align_map = {"Left": "left", "Center": "center", "Right": "right", "Justify": "justify"}
        align = align_map.get(self.label_align_input.currentText(), "left")
        self._push_undo()
        for lbl in self._project.labels:
            if not bool(getattr(lbl, "locked", False)):
                lbl.align = align
        self._refresh_canvas()
        self._set_status(f"Applied alignment '{align}' to all unlocked text labels")

    def _duplicate_selected_label(self) -> None:
        from dataclasses import replace
        from decimal import Decimal
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        self._push_undo()
        orig = self._project.labels[idx]
        copy = replace(orig, x_karam=Decimal(str(orig.x_karam)) + Decimal('2'), y_karam=Decimal(str(orig.y_karam)) + Decimal('2'), locked=False)
        if copy.layer_name:
            copy.layer_name = f"{copy.layer_name} copy"
        self._project.labels.append(copy)
        self.canvas.selected_label_index = len(self._project.labels) - 1
        self._refresh_labels_list()
        self._load_label_to_form(copy)
        self._refresh_canvas()
        self._set_status("Duplicated text layer")

    def _set_selected_label_position(self) -> None:
        from decimal import Decimal, InvalidOperation
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        lbl = self._project.labels[idx]
        if bool(getattr(lbl, 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before moving it.")
            return
        try:
            nx = Decimal(self.label_x_input.text().strip() or '0')
            ny = Decimal(self.label_y_input.text().strip() or '0')
        except InvalidOperation:
            QMessageBox.warning(self, "Invalid position", "Enter numeric X/Y karam coordinates.")
            return
        self._push_undo()
        lbl.x_karam = nx
        lbl.y_karam = ny
        self._refresh_canvas()
        self._set_status(f"Moved text layer to ({nx}, {ny}) karam")

    def _toggle_selected_label_visible(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        self._push_undo()
        lbl = self._project.labels[idx]
        lbl.visible = not bool(getattr(lbl, 'visible', True))
        self._load_label_to_form(lbl)
        self._refresh_labels_list()
        self._refresh_canvas()

    def _toggle_selected_label_lock(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        self._push_undo()
        lbl = self._project.labels[idx]
        lbl.locked = not bool(getattr(lbl, 'locked', False))
        self._load_label_to_form(lbl)
        self._refresh_labels_list()
        self._set_status("Text layer " + ("locked" if lbl.locked else "unlocked"))

    def _raise_selected_label(self) -> None:
        self._reorder_selected_label(1)

    def _lower_selected_label(self) -> None:
        self._reorder_selected_label(-1)

    def _reorder_selected_label(self, delta: int) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        target = idx + delta
        labels = self._project.labels
        if not (0 <= target < len(labels)):
            return
        self._push_undo()
        labels[idx], labels[target] = labels[target], labels[idx]
        self.canvas.selected_label_index = target
        self._refresh_labels_list()
        self._refresh_canvas()
        self._set_status(f"Text layer order changed (index {target+1})")

    def _delete_selected_label(self) -> None:
        idx = self._selected_label_index()
        if idx is None:
            QMessageBox.warning(self, "No text selected", "Select a text label first.")
            return
        if bool(getattr(self._project.labels[idx], 'locked', False)):
            QMessageBox.warning(self, "Locked layer", "Unlock this text layer before deleting it.")
            return
        self._push_undo()
        self._project.labels.pop(idx)
        self.canvas.selected_label_index = None
        self._refresh_labels_list()
        self._refresh_canvas()
        self._set_status("Deleted text layer")

    def _focus_text_tab(self, tab_name: str, widget_attr: str) -> None:
        tabs = getattr(self, 'text_style_tabs', None)
        if tabs is None:
            tabs = self.findChild(QTabWidget, "text_style_tabs")
        if tabs is not None:
            for i in range(tabs.count()):
                if tabs.tabText(i) == tab_name:
                    tabs.setCurrentIndex(i)
                    break
        widget = getattr(self, widget_attr, None)
        if widget is not None:
            widget.setFocus()

    def _set_active_tool(self, tool: str) -> None:
        tool = (tool or 'select').lower()
        self.canvas.active_tool = tool
        # sync toolbar buttons
        mapping = getattr(self, '_tool_actions', {
            'select': self.tool_select_action, 'move': self.tool_move_action,
            'point': self.tool_point_action, 'line': self.tool_line_action,
        })
        for name, act in mapping.items():
            act.blockSignals(True); act.setChecked(name == tool); act.blockSignals(False)
        # sync mode buttons
        if hasattr(self, 'point_placement_btn'):
            self.point_placement_btn.blockSignals(True); self.point_placement_btn.setChecked(tool == 'point'); self.point_placement_btn.blockSignals(False)
            self.point_placement_btn.setText("Point placement: ON (click map)" if tool == 'point' else "Point placement: OFF")
        if hasattr(self, 'line_draw_btn'):
            self.line_draw_btn.blockSignals(True); self.line_draw_btn.setChecked(tool == 'line'); self.line_draw_btn.blockSignals(False)
            self.line_draw_btn.setText("Line drawing: ON (click points)" if tool == 'line' else "Line drawing: OFF")
        if hasattr(self, 'move_symbol_mode_btn'):
            self.move_symbol_mode_btn.blockSignals(True); self.move_symbol_mode_btn.setChecked(tool == 'move'); self.move_symbol_mode_btn.blockSignals(False)
            self.move_symbol_mode_btn.setText("Move mode: ON (drag symbol/vertex)" if tool == 'move' else "Move mode: OFF")
        if hasattr(self, 'corridor_draw_btn'):
            self.corridor_draw_btn.blockSignals(True); self.corridor_draw_btn.setChecked(tool == 'corridor'); self.corridor_draw_btn.blockSignals(False)
            self.corridor_draw_btn.setText("Draw corridor on map: ON (click points)" if tool == 'corridor' else "Draw corridor on map (click points)")
        # apply to canvas
        snap = self._snap_step()
        self.canvas.set_point_placement(tool == 'point', snap)
        self.canvas.set_line_drawing(tool == 'line', snap)
        self.canvas.set_symbol_move(tool == 'move', snap)
        self.canvas.set_vertex_insert(tool == 'insert_vertex', snap)
        self.canvas.set_vertex_delete(tool == 'delete_vertex')
        self.canvas.set_text_placement(tool == 'text', snap)
        self.canvas.set_corridor_drawing(tool == 'corridor', snap)
        self.canvas.set_hand_tool(tool == 'hand')
        labels = {
            'select': 'Select tool',
            'hand': 'Hand / Pan tool (left-drag to pan; hold Space + drag with any tool)',
            'move': 'Move tool (drag symbol/vertex/text)',
            'insert_vertex': 'Insert Vertex tool (click polyline segment)',
            'delete_vertex': 'Delete Vertex tool (click polyline vertex)',
            'point': 'Point placement tool',
            'line': 'Line drawing tool',
            'text': 'Text tool (click map to place text)',
            'corridor': 'Corridor tool (click points, right-click/double-click to finish)',
        }
        self._set_status(f"{labels.get(tool,'Select tool')} active")

    def _on_symbol_drag_start(self, index: int) -> None:
        # push undo once at drag start
        self._push_undo()
        self.canvas.selected_symbol_index = index
        if hasattr(self, 'symbols_list') and 0 <= index < len(self._project.symbols):
            self.symbols_list.blockSignals(True)
            self.symbols_list.setCurrentIndex(index)
            self.symbols_list.blockSignals(False)

    def _on_symbol_drag_end(self, index: int) -> None:
        self._refresh_symbols_list()
        self._refresh_canvas()
        self._set_status(f"Moved symbol #{index+1} by drag")

    def _install_shortcuts(self) -> None:
        # Clear existing
        for sc in getattr(self, '_shortcut_bindings', []):
            try:
                sc.setParent(None)
                sc.deleteLater()
            except Exception:
                pass
        self._shortcut_bindings = []
        handlers = self._action_handlers()
        for key, _label, _kw, _default in ACTION_SPECS:
            fn = handlers.get(key)
            if not callable(fn):
                continue
            seq = (self._shortcuts.get(key, DEFAULT_SHORTCUTS.get(key, '')) or '').strip()
            if not seq:
                continue
            # allow comma-separated alternatives, e.g. "Ctrl+Y, Ctrl+Shift+Z"
            for part in [s.strip() for s in seq.split(',') if s.strip()]:
                if part.lower() in {'shift', 'ctrl', 'control', 'alt', 'meta'}:
                    continue  # bare modifiers are reserved for double-Shift palette
                try:
                    sc = QShortcut(QKeySequence(part), self)
                    sc.activated.connect(fn)
                    self._shortcut_bindings.append(sc)
                except Exception:
                    continue

    def _open_shortcuts_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle('Keyboard Shortcuts')
        dlg.resize(960, 560)
        layout = QVBoxLayout(dlg)
        info = QLabel('Search or edit any Shajra command shortcut (Qt format, e.g. Ctrl+R, Ctrl+Shift+G, F2). Leave blank to disable. Drag column borders to resize.')
        info.setWordWrap(True)
        layout.addWidget(info)
        search = QLineEdit(dlg)
        search.setPlaceholderText('Search actions (e.g. ruler, guide, snap, split, text)...')
        layout.addWidget(search)
        keys = [key for key, _label, _kw, _default in ACTION_SPECS]
        table = QTableWidget(len(keys), 3, dlg)
        table.setHorizontalHeaderLabels(['Action', 'Key', 'Shortcut'])
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(80)
        table.setColumnWidth(0, 380)
        table.setColumnWidth(1, 200)
        table.setColumnWidth(2, 300)
        table.verticalHeader().setVisible(False)
        for row, key in enumerate(keys):
            name_item = QTableWidgetItem(ACTION_LABELS[key])
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            key_item = QTableWidgetItem(key)
            key_item.setFlags(key_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            val_item = QTableWidgetItem(self._shortcuts.get(key, DEFAULT_SHORTCUTS.get(key, '')))
            val_item.setToolTip(val_item.text() or '(disabled)')
            val_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(row, 0, name_item)
            table.setItem(row, 1, key_item)
            table.setItem(row, 2, val_item)
        table.resizeRowsToContents()

        def filter_rows(text: str) -> None:
            q = (text or '').strip().lower()
            for row, key in enumerate(keys):
                hay = ACTION_KEYWORDS[key].lower()
                table.setRowHidden(row, bool(q and q not in hay))
        search.textChanged.connect(filter_rows)
        layout.addWidget(table)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.RestoreDefaults)
        layout.addWidget(btns)

        def restore():
            for row, key in enumerate(keys):
                table.item(row, 2).setText(DEFAULT_SHORTCUTS.get(key, ''))
        def save():
            new_map = dict(self._shortcuts)
            for row, key in enumerate(keys):
                item = table.item(row, 2)
                new_map[key] = (item.text().strip() if item else '')
            self._shortcuts = new_map
            try:
                _save_shortcuts(self._shortcuts)
            except Exception as exc:
                QMessageBox.warning(self, 'Shortcuts', f'Could not save shortcuts: {exc}')
                return
            self._install_shortcuts()
            dlg.accept()
            self._set_status('Shortcuts updated')
        btns.accepted.connect(save)
        btns.rejected.connect(dlg.reject)
        for b in btns.buttons():
            if btns.buttonRole(b) == QDialogButtonBox.ButtonRole.ResetRole:
                b.clicked.connect(restore)
        dlg.exec()

    def _apply_canvas_display_settings(self) -> None:
        settings = getattr(self, "_ui_settings", None) or _load_ui_settings()
        c = self.canvas
        c.square_number_font_size = float(settings.get("square_number_size", 9.0))
        c.killa_number_font_size = float(settings.get("killa_number_size", 7.0))
        c.numbers_fixed_screen_size = bool(settings.get("numbers_fixed_screen_size", True))
        c.hide_empty_killas = bool(settings.get("hide_empty_killas", False))
        c.hide_empty_killas_global = bool(settings.get("hide_empty_killas_global", False))
        c.square_no_on_each_killa = bool(settings.get("square_no_on_each_killa", False))

    def _apply_hover_styles(self) -> None:
        settings = getattr(self, "_ui_settings", None) or _load_ui_settings()
        if not bool(settings.get("hover_enabled", True)):
            self.setStyleSheet("")
            return
        color = str(settings.get("hover_color", "#E8F0FE") or "#E8F0FE")
        if not QColor(color).isValid():
            color = "#E8F0FE"
        border = QColor(color).darker(130).name().upper()
        self.setStyleSheet(
            f"""
            QPushButton:hover {{ background-color: {color}; border: 1px solid {border}; }}
            QPushButton:pressed {{ background-color: {color}; }}
            QPushButton:checked {{ background-color: {color}; border: 1px solid {border}; }}
            QToolButton:hover {{ background-color: {color}; border: 1px solid {border}; }}
            QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
                border: 1px solid {border};
                background-color: {color};
            }}
            QCheckBox:hover {{ color: #1d4ed8; }}
            QHeaderView::section {{ padding: 4px; }}
            """
        )

    def _open_settings_dialog(self) -> None:
        """Settings dialog for hover color and other UI preferences."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Settings")
        dlg.resize(460, 320)
        layout = QVBoxLayout(dlg)
        form = QFormLayout()
        self._settings_hover_cb = QCheckBox("Enable hover color")
        self._settings_hover_cb.setChecked(bool(self._ui_settings.get("hover_enabled", True)))
        color_line, color_wrap = self._make_color_field(str(self._ui_settings.get("hover_color", "#E8F0FE")))
        self._settings_hover_color = color_line
        if QColor(color_line.text()).isValid():
            self._settings_hover_cb.toggled.connect(color_wrap.setEnabled)
            color_wrap.setEnabled(self._settings_hover_cb.isChecked())
        form.addRow("", self._settings_hover_cb)
        form.addRow("Hover color", color_wrap)

        self._settings_square_no_size = QDoubleSpinBox()
        self._settings_square_no_size.setRange(2.0, 48.0)
        self._settings_square_no_size.setDecimals(1)
        self._settings_square_no_size.setValue(float(self._ui_settings.get("square_number_size", 9.0)))
        self._settings_killa_no_size = QDoubleSpinBox()
        self._settings_killa_no_size.setRange(2.0, 48.0)
        self._settings_killa_no_size.setDecimals(1)
        self._settings_killa_no_size.setValue(float(self._ui_settings.get("killa_number_size", 7.0)))
        self._settings_numbers_fixed = QCheckBox("Keep square/killa numbers fixed screen size while zooming")
        self._settings_numbers_fixed.setChecked(bool(self._ui_settings.get("numbers_fixed_screen_size", True)))
        self._settings_hide_empty_killas = QCheckBox("Hide empty/unused killas in a square")
        self._settings_hide_empty_killas.setChecked(bool(self._ui_settings.get("hide_empty_killas", False)))
        self._settings_hide_empty_global = QCheckBox("Apply hide-empty-killas globally (even when square has no marked content)")
        self._settings_hide_empty_global.setChecked(bool(self._ui_settings.get("hide_empty_killas_global", False)))
        self._settings_square_no_each_killa = QCheckBox("When empty killas are hidden, show square no. in each visible killa")
        self._settings_square_no_each_killa.setChecked(bool(self._ui_settings.get("square_no_on_each_killa", False)))
        form.addRow("Square no. text size", self._settings_square_no_size)
        form.addRow("Killa no. text size", self._settings_killa_no_size)
        form.addRow("", self._settings_numbers_fixed)
        form.addRow("", self._settings_hide_empty_killas)
        form.addRow("", self._settings_hide_empty_global)
        form.addRow("", self._settings_square_no_each_killa)
        layout.addLayout(form)
        hint = QLabel("Text size applies to square/killa numbers on the map. Fixed-screen-size keeps numbers readable while zooming.")
        hint.setStyleSheet("color:#555;")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(btns)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        color_text = color_line.text().strip().upper()
        if not QColor(color_text).isValid():
            QMessageBox.warning(self, "Settings", "Enter a valid hover color (#RRGGBB).")
            return
        new_settings = dict(getattr(self, '_ui_settings', {}) or {})
        new_settings.update({
            "hover_enabled": bool(self._settings_hover_cb.isChecked()),
            "hover_color": color_text,
            "square_number_size": float(self._settings_square_no_size.value()),
            "killa_number_size": float(self._settings_killa_no_size.value()),
            "numbers_fixed_screen_size": bool(self._settings_numbers_fixed.isChecked()),
            "hide_empty_killas": bool(self._settings_hide_empty_killas.isChecked()),
            "hide_empty_killas_global": bool(self._settings_hide_empty_global.isChecked()),
            "square_no_on_each_killa": bool(self._settings_square_no_each_killa.isChecked()),
        })
        self._ui_settings = new_settings
        try:
            _save_ui_settings(self._ui_settings)
        except Exception as exc:
            QMessageBox.warning(self, "Settings", f"Could not save settings: {exc}")
            return
        self._apply_hover_styles()
        self._apply_canvas_display_settings()
        self._refresh_canvas()
        self._set_status("Settings updated")

    def _export_image(self, fmt: str) -> None:
        """Export current canvas to PNG/JPG."""
        from PySide6.QtCore import QRect, QSize
        from PySide6.QtGui import QImage, QPainter

        path, _ = QFileDialog.getSaveFileName(self, f"Export {fmt.upper()}", str(Path.home() / f"shajra.{fmt}"), f"{fmt.upper()} (*.{fmt})")
        if not path:
            return
        # Render without selection highlight
        sel_sq, sel_k, sel_cells = self.canvas.selected_square, self.canvas.selected_killa, set(getattr(self.canvas, 'selected_cells', set()))
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)

        rect = self.canvas._scene.itemsBoundingRect().adjusted(-40, -40, 40, 40)
        if rect.isNull():
            # restore
            self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
            self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
            QMessageBox.warning(self, "Export", "Nothing to export.")
            return
        width = max(800, int(rect.width() * 2))
        height = max(600, int(rect.height() * 2))
        image = QImage(QSize(width, height), QImage.Format.Format_ARGB32)
        image.fill(QColor("#FAFAF7"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.canvas._scene.render(painter, target=QRect(0, 0, width, height), source=rect)
        painter.end()
        ok = image.save(path)
        # restore selection
        self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
        if not ok:
            QMessageBox.warning(self, "Export failed", f"Could not save: {path}")
            return
        self._set_status(f"Exported {fmt.upper()}: {path}")

    def _export_selected_killa_png(self) -> None:
        """Export only the selected killa (tight crop, PNG)."""
        sq_no = self.canvas.selected_square
        k_no = self.canvas.selected_killa
        if sq_no is None or not k_no:
            QMessageBox.warning(self, "No killa selected", "Select a killa first, then use Export selected killa (PNG).")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export selected killa (PNG)", str(Path.home() / f"killa_{sq_no}_{str(k_no).replace('/','-')}.png"), "PNG (*.png)")
        if not path:
            return
        # Render without selection highlight, then crop to killa bounds
        sel_sq, sel_k, sel_cells = self.canvas.selected_square, self.canvas.selected_killa, set(getattr(self.canvas, 'selected_cells', set()))
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)

        rect = self.canvas.killa_scene_rect(self._project, sq_no, k_no)
        if rect is None or rect.isNull():
            self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
            self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
            QMessageBox.warning(self, "Export failed", "Could not determine selected killa bounds.")
            return
        rect = rect.adjusted(-20, -20, 20, 20)

        from PySide6.QtCore import QSize
        from PySide6.QtGui import QImage, QPainter, QColor
        scale = 4
        image = QImage(QSize(max(1, int(rect.width() * scale)), max(1, int(rect.height() * scale))), QImage.Format.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self.canvas._scene.render(painter, target=rect.translated(-rect.x(), -rect.y()), source=rect)
        painter.end()
        ok = image.save(path, "PNG")

        # restore selection
        self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
        if not ok:
            QMessageBox.warning(self, "Export failed", "Could not save PNG file.")
            return
        self._set_status(f"Exported selected killa to {path}")

    def _export_png(self) -> None:
        self._export_image("png")

    def _export_jpg(self) -> None:
        self._export_image("jpg")

    def _export_pdf(self) -> None:
        from PySide6.QtCore import QMarginsF, QRectF, QSizeF
        from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QPainter

        path, _ = QFileDialog.getSaveFileName(self, "Export PDF", str(Path.home() / "shajra.pdf"), "PDF (*.pdf)")
        if not path:
            return
        sel_sq, sel_k, sel_cells = self.canvas.selected_square, self.canvas.selected_killa, set(getattr(self.canvas, 'selected_cells', set()))
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)

        rect = self.canvas._scene.itemsBoundingRect().adjusted(-40, -40, 40, 40)
        if rect.isNull():
            self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
            self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
            QMessageBox.warning(self, "Export", "Nothing to export.")
            return

        writer = QPdfWriter(path)
        writer.setTitle("Aks Masavi Shajra")
        # Landscape or portrait based on content
        page_size = QPageSize(QPageSize.PageSizeId.A4)
        orientation = QPageLayout.Orientation.Landscape if rect.width() >= rect.height() else QPageLayout.Orientation.Portrait
        writer.setPageLayout(QPageLayout(page_size, orientation, QMarginsF(10, 10, 10, 10)))

        painter = QPainter(writer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        # target is full page in device units
        page_rect = writer.pageLayout().paintRectPixels(writer.resolution())
        target = QRectF(0, 0, page_rect.width(), page_rect.height())
        self.canvas._scene.render(painter, target=target, source=rect)
        painter.end()

        self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
        self._set_status(f"Exported PDF: {path}")

    def _export_svg(self) -> None:
        from PySide6.QtCore import QRectF, QSize
        from PySide6.QtSvg import QSvgGenerator
        from PySide6.QtGui import QPainter

        path, _ = QFileDialog.getSaveFileName(self, "Export SVG", str(Path.home() / "shajra.svg"), "SVG (*.svg)")
        if not path:
            return
        sel_sq, sel_k, sel_cells = self.canvas.selected_square, self.canvas.selected_killa, set(getattr(self.canvas, 'selected_cells', set()))
        self.canvas.selected_square = None
        self.canvas.selected_killa = None
        self.canvas.selected_cells = set()
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)

        rect = self.canvas._scene.itemsBoundingRect().adjusted(-40, -40, 40, 40)
        if rect.isNull():
            self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
            self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
            QMessageBox.warning(self, "Export", "Nothing to export.")
            return

        gen = QSvgGenerator()
        gen.setFileName(path)
        gen.setSize(QSize(max(800, int(rect.width() * 2)), max(600, int(rect.height() * 2))))
        gen.setViewBox(QRectF(0, 0, rect.width(), rect.height()))
        gen.setTitle("Aks Masavi Shajra")
        painter = QPainter(gen)
        self.canvas._scene.render(painter, target=QRectF(0, 0, rect.width(), rect.height()), source=rect)
        painter.end()

        self.canvas.selected_square, self.canvas.selected_killa, self.canvas.selected_cells = sel_sq, sel_k, sel_cells
        self.canvas.render_project(self._project, self._measurement_unit(), self.show_measurements)
        self._set_status(f"Exported SVG: {path}")

    def _workspace_config_path(self) -> Path:
        return Path.home() / ".land_office" / "shajra_workspace.json"

    def _panel_presets(self) -> dict:
        presets = (getattr(self, '_ui_settings', {}) or {}).get('panel_presets', {})
        return presets if isinstance(presets, dict) else {}

    def _save_panel_presets(self, presets: dict) -> None:
        self._ui_settings['panel_presets'] = presets
        _save_ui_settings(self._ui_settings)
        self._refresh_panel_presets_menu()

    def _capture_panel_preset(self, name: str) -> dict:
        sections = {}
        for sec_name, pair in (getattr(self, '_section_actions', {}) or {}).items():
            try:
                action, group = pair
                sections[sec_name] = bool(group.isVisible())
            except Exception:
                continue
        return {
            'name': name,
            'geometry': bytes(self.saveGeometry().toBase64()).decode('ascii'),
            'state': bytes(self.saveState().toBase64()).decode('ascii'),
            'tools_visible': bool(self.tools_dock.isVisible()) if hasattr(self, 'tools_dock') else True,
            'props_visible': bool(self.props_dock.isVisible()) if hasattr(self, 'props_dock') else True,
            'active_tool': str(getattr(self.canvas, 'active_tool', 'select') or 'select'),
            'visible_sections': sections,
            'shortcut': str((self._panel_presets().get(name, {}) or {}).get('shortcut', '') or ''),
        }

    def _refresh_panel_presets_menu(self) -> None:
        menu = getattr(self, '_panel_presets_menu', None)
        if menu is None:
            return
        menu.clear()
        presets = self._panel_presets()
        if not presets:
            act = menu.addAction("(No saved panel presets)")
            act.setEnabled(False)
        else:
            for name in sorted(presets.keys(), key=str.lower):
                preset = presets.get(name, {}) if isinstance(presets.get(name), dict) else {}
                sc = str((preset or {}).get('shortcut', '') or '').strip()
                label = f"{name}	{sc}" if sc else name
                act = menu.addAction(label)
                act.triggered.connect(lambda _checked=False, n=name: self._apply_panel_preset(n, prompt_panels=True))
        self._install_panel_preset_shortcuts()

    def _install_panel_preset_shortcuts(self) -> None:
        for sc in getattr(self, '_panel_preset_shortcuts', []):
            try:
                sc.setParent(None)
                sc.deleteLater()
            except Exception:
                pass
        self._panel_preset_shortcuts = []
        for name, preset in self._panel_presets().items():
            if not isinstance(preset, dict):
                continue
            seq = str(preset.get('shortcut', '') or '').strip()
            if not seq:
                continue
            try:
                q = QShortcut(QKeySequence(seq), self)
                q.setContext(Qt.ShortcutContext.WindowShortcut)
                q.activated.connect(lambda n=name: self._apply_panel_preset(n, prompt_panels=True))
                self._panel_preset_shortcuts.append(q)
            except Exception:
                continue

    def _assign_shortcut_to_panel_preset(self) -> None:
        presets = self._panel_presets()
        if not presets:
            QMessageBox.information(self, "Panel Presets", "No panel presets saved yet.")
            return
        name, ok = QInputDialog.getItem(self, "Assign Shortcut to Panel Preset", "Preset:", sorted(presets.keys(), key=str.lower), 0, False)
        if not ok or not name:
            return
        preset = presets.get(str(name), {}) if isinstance(presets.get(str(name)), dict) else {}
        current = str((preset or {}).get('shortcut', '') or '')
        seq, ok2 = QInputDialog.getText(self, "Panel Preset Shortcut", f"Shortcut for '{name}' (Qt key sequence, empty to clear):", text=current)
        if not ok2:
            return
        seq = str(seq or '').strip()
        presets = dict(presets)
        p2 = dict(presets.get(str(name), {}) or {})
        p2['shortcut'] = seq
        presets[str(name)] = p2
        self._save_panel_presets(presets)
        self._set_status(f"Shortcut {'cleared' if not seq else 'set'} for panel preset: {name}")

    def _save_panel_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Panel Preset", "Preset name (use case):")
        if not ok:
            return
        name = (name or '').strip()
        if not name:
            return
        presets = dict(self._panel_presets())
        presets[name] = self._capture_panel_preset(name)
        self._ui_settings['last_panel_preset'] = name
        self._save_panel_presets(presets)
        self._set_status(f"Panel preset saved: {name}")

    def _prompt_keep_panels_open(self, preset: dict) -> tuple[bool, bool]:
        dlg = QDialog(self)
        dlg.setWindowTitle("Load Panel Preset")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Choose panel visibility for this use case:"))
        left_cb = QCheckBox("Keep left panel (Tools) open")
        right_cb = QCheckBox("Keep right panel (Properties/Palettes) open")
        left_cb.setChecked(bool(preset.get('tools_visible', True)))
        right_cb.setChecked(bool(preset.get('props_visible', True)))
        lay.addWidget(left_cb)
        lay.addWidget(right_cb)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            raise RuntimeError("cancelled")
        return left_cb.isChecked(), right_cb.isChecked()

    def _apply_panel_preset(self, name: str, prompt_panels: bool = True) -> None:
        presets = self._panel_presets()
        preset = presets.get(name)
        if not isinstance(preset, dict):
            QMessageBox.warning(self, "Panel Preset", f"Preset not found: {name}")
            return
        try:
            keep_left, keep_right = self._prompt_keep_panels_open(preset) if prompt_panels else (bool(preset.get('tools_visible', True)), bool(preset.get('props_visible', True)))
        except RuntimeError:
            return
        try:
            geom = QByteArray.fromBase64(str(preset.get('geometry', '')).encode('ascii'))
            state = QByteArray.fromBase64(str(preset.get('state', '')).encode('ascii'))
            if not geom.isEmpty():
                self.restoreGeometry(geom)
            if not state.isEmpty():
                self.restoreState(state)
        except Exception:
            pass
        if hasattr(self, 'tools_dock'):
            self.tools_dock.setVisible(bool(keep_left))
        if hasattr(self, 'props_dock'):
            self.props_dock.setVisible(bool(keep_right))
        # Restore use-case section visibility (hide extra tools/sections).
        visible_sections = preset.get('visible_sections')
        if isinstance(visible_sections, dict) and hasattr(self, '_section_actions'):
            for sec_name, pair in self._section_actions.items():
                try:
                    action, group = pair
                    val = visible_sections.get(sec_name)
                    if isinstance(val, bool):
                        action.blockSignals(True)
                        action.setChecked(val)
                        action.blockSignals(False)
                        group.setVisible(val)
                except Exception:
                    continue
        tool = str(preset.get('active_tool', 'select') or 'select')
        try:
            self._set_active_tool(tool)
        except Exception:
            pass
        self._ui_settings['last_panel_preset'] = name
        _save_ui_settings(self._ui_settings)
        self._set_status(f"Panel preset applied: {name}")

    def _load_panel_preset_dialog(self) -> None:
        presets = self._panel_presets()
        if not presets:
            QMessageBox.information(self, "Panel Presets", "No panel presets saved yet.")
            return
        name, ok = QInputDialog.getItem(self, "Load Panel Preset", "Preset:", sorted(presets.keys(), key=str.lower), 0, False)
        if not ok or not name:
            return
        self._apply_panel_preset(str(name), prompt_panels=True)

    def _apply_last_panel_preset(self) -> None:
        name = str((getattr(self, '_ui_settings', {}) or {}).get('last_panel_preset', '') or '').strip()
        if not name:
            QMessageBox.information(self, "Panel Presets", "No last panel preset recorded yet.")
            return
        self._apply_panel_preset(name, prompt_panels=True)

    def _apply_panel_preset_slot(self, slot: int) -> None:
        names = sorted(self._panel_presets().keys(), key=str.lower)
        idx = int(slot) - 1
        if idx < 0 or idx >= len(names):
            QMessageBox.information(self, "Panel Presets", f"No panel preset in slot {slot}. Save a preset first (slots follow preset name order).")
            return
        self._apply_panel_preset(names[idx], prompt_panels=True)

    def _delete_panel_preset_dialog(self) -> None:
        presets = self._panel_presets()
        if not presets:
            QMessageBox.information(self, "Panel Presets", "No panel presets saved yet.")
            return
        name, ok = QInputDialog.getItem(self, "Delete Panel Preset", "Preset:", sorted(presets.keys(), key=str.lower), 0, False)
        if not ok or not name:
            return
        presets = dict(presets)
        presets.pop(str(name), None)
        if self._ui_settings.get('last_panel_preset') == name:
            self._ui_settings['last_panel_preset'] = ''
        self._save_panel_presets(presets)
        self._set_status(f"Panel preset deleted: {name}")

    def _save_workspace_layout(self) -> None:
        name, ok = QFileDialog.getSaveFileName(self, "Save Workspace Layout", str(self._workspace_config_path()), "Workspace (*.json)")
        if not name:
            return
        try:
            payload = {
                "geometry": bytes(self.saveGeometry().toBase64()).decode('ascii'),
                "state": bytes(self.saveState().toBase64()).decode('ascii'),
            }
            Path(name).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            self._set_status(f"Workspace saved: {name}")
        except Exception as exc:
            QMessageBox.warning(self, "Workspace", f"Could not save workspace: {exc}")

    def _load_workspace_layout(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Load Workspace Layout", str(self._workspace_config_path().parent), "Workspace (*.json)")
        if not name:
            return
        try:
            payload = json.loads(Path(name).read_text(encoding='utf-8'))
            from PySide6.QtCore import QByteArray
            geom = QByteArray.fromBase64(payload.get('geometry','').encode('ascii'))
            state = QByteArray.fromBase64(payload.get('state','').encode('ascii'))
            if not geom.isEmpty():
                self.restoreGeometry(geom)
            if not state.isEmpty():
                self.restoreState(state)
            self._set_status(f"Workspace loaded: {name}")
        except Exception as exc:
            QMessageBox.warning(self, "Workspace", f"Could not load workspace: {exc}")

    def _reset_workspace_layout(self) -> None:
        try:
            # simple reset: show docks in default areas
            self.tools_dock.setFloating(False); self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.tools_dock); self.tools_dock.show()
            self.props_dock.setFloating(False); self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.props_dock); self.props_dock.show()
            self.info_dock.setFloating(False);  self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.info_dock); self.info_dock.show()
            self._set_status("Workspace reset to default")
        except Exception as exc:
            QMessageBox.warning(self, "Workspace", f"Could not reset workspace: {exc}")

    def _reset_window_layout(self) -> None:
        """Reset movable toolbars to default visibility/positions."""
        try:
            for tb in [getattr(self, '_main_toolbar', None), getattr(self, '_view_toolbar', None), getattr(self, '_tools_toolbar', None)]:
                if tb is None:
                    continue
                tb.setVisible(True)
                self.removeToolBar(tb)
            if getattr(self, '_main_toolbar', None):
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._main_toolbar)
                self._main_toolbar.show()
            if getattr(self, '_view_toolbar', None):
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._view_toolbar)
                self._view_toolbar.show()
            if getattr(self, '_tools_toolbar', None):
                self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self._tools_toolbar)
                self._tools_toolbar.show()
            self._set_status("Toolbars/layout reset to default")
        except Exception as exc:
            QMessageBox.warning(self, "Layout", f"Could not reset toolbars/layout: {exc}")

    def _dock_controls_panel(self) -> None:
        # Legacy no-op (layout now uses Tools/Properties/Info docks).
        self._reset_workspace_layout()

    def _float_controls_panel(self) -> None:
        for dock in (getattr(self, 'tools_dock', None), getattr(self, 'props_dock', None), getattr(self, 'info_dock', None)):
            if dock is not None:
                dock.setFloating(True)
                dock.show()

    def _set_section_visible(self, group: CollapsibleSection, action, checked: bool) -> None:
        # Show/hide whole section from View menu (Photoshop-style).
        group.setVisible(bool(checked))
        action.setChecked(bool(checked))

    def _measurement_unit(self) -> str:
        return self.measure_unit_input.currentText().lower() if hasattr(self, "measure_unit_input") else "karams"

    def _refresh_canvas(self) -> None:
        unit = self._measurement_unit()
        show = bool(getattr(self, "show_measurements", True))
        self.canvas.show_killa_names = bool(getattr(self, 'show_killa_names', False))
        if hasattr(self, 'corridor_area_unit_input'):
            self.canvas.corridor_area_unit = self.corridor_area_unit_input.currentText()
        self.canvas.render_project(self._project, measurement_unit=unit, show_measurements=show)
        p = self._project
        self.info_label.setText(
            f"Squares: {len(p.squares)} | Scale: {p.scale.karams_per_inch} karam/inch | "
            f"Karam: {p.scale.karam_feet} ft | Killa: {p.grid.killa_size_karams}x{p.grid.killa_size_karams} karams"
        )
        self._update_window_title()

    def _project_snapshot(self) -> str:
        import json
        from shajra.services.project_store import project_to_dict
        return json.dumps(project_to_dict(self._project), sort_keys=True, ensure_ascii=False, default=str)

    def _is_dirty(self) -> bool:
        return self._saved_snapshot is None or self._project_snapshot() != self._saved_snapshot

    def _mark_saved(self) -> None:
        self._saved_snapshot = self._project_snapshot()
        self._update_window_title()

    def _update_window_title(self) -> None:
        title = "Aks Masavi Shajra"
        if self._current_path:
            title += f" - {self._current_path.name}"
        if self._is_dirty():
            title += " *"
        self.setWindowTitle(title)

    def _confirm_discard_changes(self) -> bool:
        """Ask to save/discard/cancel before closing or replacing the document."""
        if not self._is_dirty():
            return True
        result = QMessageBox.warning(
            self,
            "Unsaved changes",
            "This document has unsaved changes. Do you want to save them before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if result == QMessageBox.StandardButton.Save:
            return bool(self._save_project())
        return result == QMessageBox.StandardButton.Discard

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._confirm_discard_changes():
            event.accept()
        else:
            event.ignore()

    def _active_ghost_draw_offset(self) -> tuple[Decimal, Decimal, str]:
        """Return (dx,dy in karams, label) for the active ghost draw target (option C)."""
        for g in getattr(self._project, 'ghost_overlays', []) or []:
            if not bool(getattr(g, 'draw_target', False)) or not bool(getattr(g, 'visible', True)):
                continue
            try:
                dist = Decimal(str(getattr(g, 'distance_karams', '0') or '0'))
            except Exception:
                dist = Decimal('0')
            unit = str(getattr(g, 'unit', 'karam') or 'karam').lower()
            feet_per_karam = Decimal(str(getattr(self._project.scale, 'karam_feet', Decimal('5.5')) or '5.5'))
            if unit == 'foot':
                dist_k = dist / feet_per_karam if feet_per_karam else dist
            elif unit == 'meter':
                dist_k = (dist * Decimal('3.280839895')) / feet_per_karam if feet_per_karam else dist
            else:
                dist_k = dist
            direction = str(getattr(g, 'direction', 'E') or 'E').upper()
            dx = dist_k if direction == 'E' else (-dist_k if direction == 'W' else Decimal('0'))
            dy = -dist_k if direction == 'N' else (dist_k if direction == 'S' else Decimal('0'))
            name = str(getattr(g, 'name', 'Ghost') or 'Ghost')
            return dx, dy, name
        return Decimal('0'), Decimal('0'), ''

    def _apply_ghost_draw_offset(self, x_karam, y_karam):
        dx, dy, _name = self._active_ghost_draw_offset()
        return Decimal(str(x_karam)) + dx, Decimal(str(y_karam)) + dy

    def _set_status(self, message: str) -> None:
        self.statusBar().showMessage(message)

    def _refresh_recent_files_menu(self) -> None:
        """Populate File -> Recent Files from persisted recent project paths."""
        menu = getattr(self, 'recent_files_menu', None)
        if menu is None:
            return
        menu.clear()
        existing = [p for p in _load_recent_files() if Path(p).is_file()]
        if not existing:
            placeholder = menu.addAction("(No recent files)")
            placeholder.setEnabled(False)
            return
        for item in existing[:MAX_RECENT_FILES]:
            p = Path(item)
            act = menu.addAction(p.name)
            act.setToolTip(str(p))
            act.setStatusTip(str(p))
            act.triggered.connect(lambda _checked=False, path=item: self._open_recent_project(path))

    def _clear_recent_files(self) -> None:
        _clear_recent_files_history()
        self._set_status("Recent files cleared")

    def _open_recent_project(self, path: str) -> None:
        if not Path(path).is_file():
            QMessageBox.warning(self, "Recent file missing", f"Could not find:\n{path}")
            return
        self._load_project_file(path)

    def _load_project_file(self, path: str) -> None:
        if not self._confirm_discard_changes():
            return
        try:
            project = load_project(path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not open project", str(exc))
            return
        self._project = project
        self._current_path = Path(path)
        self._load_project_to_form()
        self._refresh_canvas()
        self._mark_saved()
        self.canvas.fit_project()
        _remember_recent_file(path)
        self._set_status(f"Opened {self._current_path.name}")

    def _open_project(self) -> None:
        if not self._confirm_discard_changes():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Shajra Project",
            str(self._current_path or Path.cwd()),
            "Shajra JSON (*.json);;All Files (*)",
        )
        if not path:
            return
        self._load_project_file(path)

    def _save_project(self) -> bool:
        if self._current_path is None:
            return self._save_project_as()
        self._apply_settings()
        try:
            save_project(self._project, self._current_path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return False
        self._refresh_canvas()
        self._mark_saved()
        _remember_recent_file(self._current_path)
        self._set_status(f"Saved {self._current_path.name}")
        return True

    def _save_project_as(self) -> bool:
        self._apply_settings()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Shajra Project",
            str(self._current_path or Path.cwd() / "village.shajra.json"),
            "Shajra JSON (*.json);;All Files (*)",
        )
        if not path:
            return False
        try:
            saved = save_project(self._project, path)
        except ProjectStoreError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return False
        self._current_path = saved
        self._refresh_canvas()
        self._mark_saved()
        _remember_recent_file(saved)
        self._set_status(f"Saved {self._current_path.name}")
        return True
