"""Naqsha Alif / Bay / Jeem page — step 1 (developer objective).

Import Land Details (Dataset A) and Owner Details (Dataset B) by pasting
Punjab Zameen portal tables or reading spreadsheet files, map the columns
(auto-detected with manual override), check every khewat (totals, owner
vs. land checkage, corrected shares), and save the records under the
District → Tehsil → Qanoongoi → Mauza → Khewat hierarchy. Saved khewats
can be viewed, deleted, and are imported into the Valuation & Taxes page
from that page itself (developer request 4).

v0.2.34 (NAQ-1): spreadsheet files now ask which worksheet is the owners
sheet and which is the khasran/land sheet before loading rows. Mapping can
be done with the original field dropdowns or a full-table dialog showing every
row; blank columns are detected and can be ignored or assigned explicitly.
v0.2.35 lets the user create custom mapping fields. Their definitions are
saved in app settings and their values are saved with each land/owner row, so
they reappear when a khewat is viewed again. v0.2.36 adds whole-column manual
values and per-row corrections in the full-table dialog, so a missing Khewat
No./Khatoni No. (or any other field) can be completed before preview and save.
v0.2.37 clears stale previews, separates the land/owner tables, and shows
actionable issue/fix guidance beside them. v0.2.38 keeps Dataset B mapping and
row editors consistent when the full-table dialog is reopened. v0.2.39 adds an
editing-mode checkbox to both full-table dialogs and numbers every advisory
issue so it can be referenced precisely. v0.2.40 retries the narrow CPython
signal-race OSError during file picking/workbook reading and reports remaining
load failures as numbered, readable status messages instead of tracebacks.
v0.2.41 fixes that race at its source with a startup signal.signal guard and
adds one-click copy buttons for numbered issues and load-error statuses.
v0.2.42 scans workbook bytes in a worker thread so Python signal handlers
cannot interrupt the scan, and filters only the exact signal-race unraisable.
v0.2.44 shows the worksheet dialog after a header-only scan and reads only the
confirmed sheet's full rows, so large workbooks no longer delay the dialog.
v0.2.45 reports row progress during a large confirmed-sheet read and separates
column preparation from the reading status. v0.2.46 stops at the last row with
real data instead of Excel's format-only maximum row, and reports any skipped
empty tail in the load status. v0.2.47 adds one button to clear all unsaved
files/data without touching saved khewat records. v0.2.48 adds selectable unit
totals, selectable corrected-share units/sources, land-row selection for the
denominator, and exact checkage warning values.
v0.2.49 adds opt-in rounding controls: scope (display+checkage, parsed areas
before storage, or display only), precision mode (one global method/decimals,
fixed two decimals, or per-column settings), method, and decimal places. The
choices drive the preview rows, totals, checkage, and saved rounding context
so tiny arithmetic artifacts can be cleared without silently rewriting source
text unless the user explicitly chooses the stored-values scope.
v0.2.50 adds a preview field for entering a Khewat No. at any stage (filling
only blank cells in both datasets) and a dialog to mark any built-in/custom
field required or optional. Required blanks are warnings, not save blockers;
Khewat No. is still needed before a khewat can be saved.
v0.2.54 (NAQ-2) adds a layout selector for the current detailed tables or a
print-friendly Naqsha sheet, for both the live preview and saved khewats. The
same layout can be saved as a PDF or sent to the Windows default printer. The
sheet keeps source rows, their order, area text, and custom fields unchanged;
it is an application layout, not an official Alif form.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import flet as ft

from services.naqsha_alif_service import (
    alif_pdf_filename,
    build_alif_pdf,
    create_or_refresh_alif_document,
    get_alif_document,
    print_alif_pdf,
)
from services.naqsha_bay_service import (
    BAY_CHECKAGE_SIDES,
    BAY_COLUMN_SOURCES,
    BAY_FORMULA_FIELDS,
    BAY_OWNER_FIELD_KEYS,
    NaqshaBayError,
    add_bay_custom_column,
    area_entry_text,
    build_bay_rows,
    create_or_refresh_bay_snapshot,
    delete_bay_custom_column,
    get_bay_settings,
    get_bay_snapshot,
    heading_for,
    list_bay_custom_columns,
    list_bay_possessions,
    possession_equals_ownership,
    save_bay_possessions,
    set_bay_settings,
    update_bay_custom_column,
)
from services.naqsha_bay_output_service import (
    BAY_EXPORT_DISCLAIMER,
    BAY_PDF_COLUMN_GROUPS,
    BAY_PREVIOUS_LAND_COLUMN_KEYS,
    BAY_PREVIOUS_OWNER_COLUMN_KEYS,
    bay_excel_filename,
    bay_pdf_filename,
    build_bay_excel,
    build_bay_pdf,
    print_bay_pdf,
)
from services.naqsha_jeem_service import (
    JEEM_AREA_FORMAT_LABELS,
    JEEM_AREA_FORMATS,
    MINIMUM_WANDAS,
    PDF_SECTION_LAYOUTS,
    NaqshaJeemError,
    area_entry_text,
    build_auto_wanda,
    calculate_area_change,
    create_or_refresh_jeem_snapshot,
    delete_jeem_plan,
    format_jeem_area,
    format_owner_share,
    get_jeem_plan,
    get_jeem_settings,
    get_jeem_snapshot,
    heading_for as jeem_heading_for,
    remaining_by_wanda,
    remaining_land_by_wanda,
    save_jeem_plan,
    set_jeem_settings,
    validate_jeem_plan,
)
from services.naqsha_jeem_output_service import (
    JEEM_CURRENT_LAND_SUMMARY_KEYS,
    JEEM_EXPORT_DISCLAIMER,
    JEEM_PDF_COLUMN_GROUPS,
    JEEM_PREVIOUS_LAND_COLUMN_KEYS,
    JEEM_PREVIOUS_OWNER_COLUMN_KEYS,
    build_jeem_excel,
    build_jeem_pdf,
    jeem_excel_filename,
    jeem_pdf_filename,
    print_jeem_pdf,
)
from services.naqsha_export_service import (
    build_naqsha_preview_excel,
    build_naqsha_records_excel,
    naqsha_excel_filename,
)
from services.naqsha_layout_service import (
    DEFAULT_NAQSHA_LAYOUT,
    NAQSHA_LAYOUTS,
    build_naqsha_layout_document,
    build_naqsha_pdf,
    naqsha_pdf_filename,
    normalize_naqsha_direction,
    normalize_naqsha_layout,
    print_naqsha_pdf,
)
from services.naqsha_service import (
    AREA_DISPLAY_UNIT_LABELS,
    AREA_DISPLAY_UNITS,
    AREA_UNIT_LABELS,
    AREA_UNITS,
    DENOMINATOR_SOURCE_LABELS,
    DENOMINATOR_SOURCES,
    EMPTY_COLUMN_KEY,
    NUMERATOR_SOURCE_LABELS,
    NUMERATOR_SOURCES,
    PRECISION_MODE_LABELS,
    ROUNDING_COLUMNS,
    ROUNDING_METHOD_LABELS,
    ROUNDING_SCOPE_LABELS,
    STATUS_LAYOUTS,
    STATUS_SECTION_CODES,
    DEFAULT_STATUS_POSITIONS,
    NaqshaError,
    add_custom_field,
    apply_naqsha_corrections,
    build_land_rows,
    build_naqsha_preview,
    build_owner_rows,
    column_fields_to_mapping,
    delete_custom_field,
    delete_naqsha_record,
    diagnose_naqsha_preview,
    field_labels,
    fields_for_dataset,
    find_empty_columns,
    format_area_in_unit,
    format_row_area_in_unit,
    get_custom_fields,
    get_field_requirements,
    get_naqsha_header_templates,
    get_naqsha_preview_defaults,
    get_naqsha_record,
    get_rounding_options,
    list_naqsha_context_suggestions,
    list_naqsha_history,
    list_naqsha_record_history,
    list_naqsha_records,
    mapping_to_column_fields,
    normalize_rounding_options,
    normalize_status_layout,
    normalize_status_order,
    normalize_status_positions,
    normalize_status_rows,
    number_preview_issues,
    parse_area_marla,
    parse_pasted_table,
    save_naqsha_records,
    save_rounding_options,
    set_field_requirement,
    suggest_column_mapping,
    suggest_sheet_index,
    summarize_naqsha_record,
    status_section_label,
    visible_status_rows,
    visible_status_sections,
)
from services import naqsha_font_service
from services.naqsha_pdf_service import (
    PDF_PAGE_SIZE_CUSTOM,
    PDF_PAGE_SIZE_LABELS,
    PDF_PAGE_SIZE_NAMES,
    apply_heading_template,
    apply_pdf_format,
    delete_heading_template,
    delete_pdf_format,
    filter_column_indices,
    get_heading_templates,
    get_pdf_formats,
    normalize_custom_mm,
    normalize_hidden_columns,
    normalize_pdf_page_setup,
    save_heading_template,
    save_pdf_format,
)
from services.dc_rate_service import is_signal_race_error
from services.settings_service import get_default_file_location
from ui.file_location import ask_location_choice, write_export_to_folder
from ui.flet_compat import text_button

# Full-table mapping dialog geometry. A fixed cell width keeps every data row
# aligned with the mapping dropdowns above it; Flet's row/column scrolling
# handles workbooks wider or taller than the dialog.
_TABLE_CELL_WIDTH = 150
_TABLE_ROW_NUMBER_WIDTH = 58
_TABLE_DIALOG_WIDTH = 960
_TABLE_DIALOG_HEIGHT = 520


def _collapsible_card(
    page: ft.Page,
    title: str,
    body_controls: list[ft.Control],
    *,
    visible: bool = True,
) -> ft.Container:
    """Card with a click-to-collapse header (same pattern as the estimate tab)."""
    body = ft.Column(body_controls, spacing=10)
    toggle_icon = ft.IconButton(icon=ft.Icons.EXPAND_LESS, tooltip="Collapse")

    def toggle(_=None):
        body.visible = not body.visible
        toggle_icon.icon = (
            ft.Icons.EXPAND_MORE if not body.visible else ft.Icons.EXPAND_LESS
        )
        page.update()

    toggle_icon.on_click = toggle
    header = ft.Row(
        [ft.Text(title, size=15, weight=ft.FontWeight.BOLD, color="#1E293B",
                 expand=True), toggle_icon],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    return ft.Container(
        ft.Column([header, body], spacing=8),
        padding=14,
        bgcolor="#FFFFFF",
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=10,
        visible=visible,
    )


# ---------------------------------------------------------------------------
# v0.2.69: arrangeable A/B/C/D status sections
# ---------------------------------------------------------------------------
#
# A = current owners, B = current land, C = previous owners, D = previous land.
# The page keeps its editable table/Wanda plan separate from these read-only
# sections so arranging the summaries never changes saved Alif/Bay/Jeem data.
_STATUS_SECTION_GROUP_KEYS = {
    "A": "current_status",
    "B": "current_status",
    "C": "previous_status",
    "D": "previous_status",
}
_STATUS_SECTION_GROUP_FALLBACKS = {
    "current_status": "Current status",
    "previous_status": "Previous status",
}


def _status_section_shell(
    code: str,
    group_heading: str,
    label: str,
    body: ft.Control,
    *,
    page_rtl: bool = False,
) -> ft.Container:
    """Wrap one read-only status section with its A/B/C/D heading."""
    return ft.Container(
        ft.Column([
            ft.Row([
                ft.Container(
                    ft.Text(
                        code, size=11, weight=ft.FontWeight.BOLD,
                        color="#FFFFFF",
                    ),
                    bgcolor="#1F4E78",
                    border_radius=4,
                    padding=ft.Padding(7, 2, 7, 2),
                ),
                ft.Text(
                    group_heading, size=12, weight=ft.FontWeight.BOLD,
                    color="#1F4E78",
                ),
                ft.Text(label, size=11, color="#475569"),
            ], spacing=6, wrap=True, rtl=page_rtl,
                vertical_alignment=ft.CrossAxisAlignment.CENTER),
            body,
        ], spacing=4),
        padding=10,
        border=ft.Border.all(1, "#CBD5E1"),
        border_radius=8,
        bgcolor="#FFFFFF",
    )


def _free_status_sections(
    *,
    settings: dict[str, Any],
    sections: dict[str, ft.Control],
    visible: list[str],
    page_rtl: bool,
    on_change,
    section_width: int,
) -> ft.Control:
    """Free-placement grid with drag-and-drop position swapping."""
    positions = normalize_status_positions(settings.get("status_positions"))
    cell_width = section_width + 20
    cell_height = 460

    def swap_positions(source_code: Any, target_code: str) -> None:
        if not source_code or source_code == target_code:
            return
        if source_code not in visible or target_code not in visible:
            return
        updated = {
            code: list(value) for code, value in positions.items()
        }
        updated[source_code], updated[target_code] = (
            list(positions[target_code]), list(positions[source_code])
        )
        on_change(status_positions=updated)

    def accept_handler(target_code: str):
        def accept(event) -> None:
            source_code = getattr(
                getattr(event, "src", None), "data", None,
            )
            swap_positions(source_code, target_code)
        return accept

    max_x = max(positions[code][0] for code in visible)
    max_y = max(positions[code][1] for code in visible)
    stack_controls: list[ft.Control] = []
    for code in visible:
        x, y = positions[code]
        draggable = ft.Draggable(
            content=sections[code],
            group="naqsha_status_sections",
            data=code,
            content_feedback=ft.Container(
                ft.Text(
                    f"Move section {code}", size=11, color="#FFFFFF",
                ),
                bgcolor="#1F4E78", padding=8, border_radius=6,
            ),
        )
        target = ft.DragTarget(
            content=draggable,
            group="naqsha_status_sections",
            on_accept=accept_handler(code),
        )
        stack_controls.append(ft.Container(
            target,
            left=x * cell_width,
            top=y * cell_height,
            width=section_width,
        ))
    return ft.Column([
        ft.Text(
            "Free placement is a screen arrangement only. Drag a section "
            "onto another to swap their grid positions. PDF and Excel follow "
            "the saved order.",
            size=10, color="#64748B",
        ),
        ft.Container(
            ft.Stack(
                stack_controls,
                width=(max_x + 1) * cell_width,
                height=(max_y + 1) * cell_height,
            ),
            height=(max_y + 1) * cell_height,
            alignment=ft.Alignment.TOP_LEFT,
        ),
    ], spacing=4)


def _status_sections_area(
    *,
    settings: dict[str, Any],
    sections: dict[str, ft.Control],
    page_rtl: bool,
    on_change,
    on_open_arrange,
    section_width: int = 420,
) -> ft.Control:
    """Render the saved A/B/C/D layout plus its layout controls."""
    layout = normalize_status_layout(settings)["status_layout"]
    visible = [
        code for code in visible_status_sections(settings)
        if code in sections
    ]

    def change_layout(event) -> None:
        on_change(status_layout=str(event.control.value or "row"))

    def toggle_current_land(event) -> None:
        on_change(show_current_land=bool(event.control.value))

    toolbar = ft.Row([
        ft.Dropdown(
            label="Status layout",
            value=layout,
            width=180,
            options=[
                ft.dropdown.Option("row", "Row"),
                ft.dropdown.Option("column", "Column"),
                ft.dropdown.Option("grid", "2 x 2 grid"),
                ft.dropdown.Option("board", "Row / column board"),
                ft.dropdown.Option("free", "Free placement"),
            ],
            on_select=change_layout,
        ),
        ft.Checkbox(
            label="Show current land section",
            value=bool(settings.get("show_current_land", True)),
            on_change=toggle_current_land,
        ),
        ft.OutlinedButton(
            "Arrange status sections…", on_click=on_open_arrange,
        ),
    ], wrap=True, spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER)

    if not visible:
        body: ft.Control = ft.Text(
            "No status sections are visible. Enable previous status or the "
            "current land section to show them.",
            size=11, color="#64748B",
        )
    elif layout == "column":
        body = ft.Column(
            [sections[code] for code in visible], spacing=12,
        )
    elif layout == "grid":
        grid_rows: list[ft.Control] = []
        for index in range(0, len(visible), 2):
            pair = visible[index:index + 2]
            grid_rows.append(ft.Row(
                [
                    ft.Container(sections[code], expand=True)
                    for code in pair
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.START,
            ))
        body = ft.Column(grid_rows, spacing=12)
    elif layout == "board":
        board_rows: list[ft.Control] = []
        for row in visible_status_rows(settings):
            board_rows.append(ft.Row(
                [
                    ft.Container(sections[code], expand=True)
                    for code in row
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.START,
            ))
        body = ft.Column(board_rows, spacing=12)
    elif layout == "free":
        body = _free_status_sections(
            settings=settings,
            sections=sections,
            visible=visible,
            page_rtl=page_rtl,
            on_change=on_change,
            section_width=section_width,
        )
    else:
        body = ft.Row(
            [sections[code] for code in visible],
            spacing=12,
            wrap=True,
            rtl=page_rtl,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )
    return ft.Column([toolbar, body], spacing=8)


def _open_status_arrange_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    page_rtl: bool = False,
) -> None:
    """Open the order/layout editor for the four status sections."""
    settings = get_settings() or {}
    normalized = normalize_status_layout(settings)
    order_state = {
        "value": normalize_status_order(settings.get("status_order")),
    }
    positions_state = {
        code: list(value)
        for code, value in normalize_status_positions(
            settings.get("status_positions")
        ).items()
    }
    language = str(settings.get("heading_language") or "english")

    def initial_rows() -> list[list[str]]:
        layout = normalized["status_layout"]
        order = list(order_state["value"])
        if layout == "board":
            rows = normalized.get("status_rows") or [order]
            return [list(row) for row in rows]
        if layout == "column":
            return [[code] for code in order]
        if layout == "grid":
            return [
                order[index:index + 2]
                for index in range(0, len(order), 2)
            ]
        if layout == "free":
            positions = normalized["status_positions"]
            ordered = sorted(
                order,
                key=lambda code: (
                    positions[code][1], positions[code][0]
                ),
            )
            rows: list[list[str]] = []
            current_y: int | None = None
            for code in ordered:
                y = positions[code][1]
                if current_y is None or y != current_y:
                    rows.append([])
                    current_y = y
                rows[-1].append(code)
            return rows or [order]
        return [order]

    board_state = {"rows": initial_rows()}
    layout_dropdown = ft.Dropdown(
        label="Status layout",
        width=220,
        value=normalized["status_layout"],
        options=[
            ft.dropdown.Option("row", "Row"),
            ft.dropdown.Option("column", "Column"),
            ft.dropdown.Option("grid", "2 x 2 grid"),
            ft.dropdown.Option("board", "Row / column board"),
            ft.dropdown.Option("free", "Free placement"),
        ],
    )
    previous_checkbox = ft.Checkbox(
        label="Show previous status",
        value=bool(settings.get("show_previous_status", True)),
    )
    current_land_checkbox = ft.Checkbox(
        label="Show current land section",
        value=bool(settings.get("show_current_land", True)),
    )
    order_column = ft.Column(spacing=6)
    board_column = ft.Column(spacing=8)
    position_fields: dict[str, tuple[ft.TextField, ft.TextField]] = {}
    rows_by_code: dict[str, ft.Control] = {}

    def move(code: str, delta: int) -> None:
        order = order_state["value"]
        try:
            index = order.index(code)
        except ValueError:
            return
        new_index = index + delta
        if not (0 <= new_index < len(order)):
            return
        order[index], order[new_index] = order[new_index], order[index]
        order_column.controls = [rows_by_code[item] for item in order]
        page.update()

    def move_handler(code: str, delta: int):
        return lambda _: move(code, delta)

    for code in STATUS_SECTION_CODES:
        x_field = ft.TextField(
            label="X", width=68, text_size=11,
            value=str(positions_state[code][0]),
        )
        y_field = ft.TextField(
            label="Y", width=68, text_size=11,
            value=str(positions_state[code][1]),
        )
        position_fields[code] = (x_field, y_field)
        group_key = _STATUS_SECTION_GROUP_KEYS[code]
        group_heading = _STATUS_SECTION_GROUP_FALLBACKS[group_key]
        description = (
            f"{group_heading} · {status_section_label(code, language)}"
        )
        rows_by_code[code] = ft.Container(
            ft.Row([
                ft.Container(
                    ft.Text(
                        code, size=11, weight=ft.FontWeight.BOLD,
                        color="#FFFFFF",
                    ),
                    bgcolor="#1F4E78",
                    border_radius=4,
                    padding=ft.Padding(7, 2, 7, 2),
                ),
                ft.Text(description, size=11, expand=True),
                ft.IconButton(
                    icon=ft.Icons.ARROW_UPWARD, tooltip="Move up",
                    on_click=move_handler(code, -1),
                ),
                ft.IconButton(
                    icon=ft.Icons.ARROW_DOWNWARD, tooltip="Move down",
                    on_click=move_handler(code, 1),
                ),
                x_field,
                y_field,
            ], spacing=6, rtl=page_rtl,
                vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=6,
            border=ft.Border.all(1, "#E2E8F0"),
            border_radius=6,
        )
    order_column.controls = [
        rows_by_code[code] for code in order_state["value"]
    ]

    def board_label(code: str) -> str:
        return f"{code} · {status_section_label(code, language)}"

    def find_position(code: str):
        for row_index, row in enumerate(board_state["rows"]):
            if code in row:
                return row_index, row.index(code)
        return None

    def sync_order() -> None:
        order_state["value"] = [
            code for row in board_state["rows"] for code in row
        ]
        order_column.controls = [
            rows_by_code[item] for item in order_state["value"]
            if item in rows_by_code
        ]

    def trim_empty_rows() -> None:
        board_state["rows"] = [
            row for row in board_state["rows"] if row
        ] or [[]]

    def board_chip(code: str) -> ft.Control:
        draggable = ft.Draggable(
            content=ft.Container(
                ft.Text(
                    board_label(code), size=11,
                    weight=ft.FontWeight.BOLD, color="#FFFFFF",
                ),
                bgcolor="#1F4E78",
                padding=ft.Padding(10, 6, 10, 6),
                border_radius=6,
            ),
            group="naqsha_status_board",
            data=code,
            content_feedback=ft.Container(
                ft.Text(
                    f"Move {code}", size=11, color="#FFFFFF",
                ),
                bgcolor="#0F766E", padding=8, border_radius=6,
            ),
        )
        return ft.DragTarget(
            content=draggable,
            group="naqsha_status_board",
            on_accept=chip_accept(code),
        )

    def redraw_board(update: bool = True) -> None:
        lanes: list[ft.Control] = []
        for row_index, row in enumerate(board_state["rows"]):
            chips = [board_chip(code) for code in row]
            lane = ft.DragTarget(
                content=ft.Container(
                    ft.Row(
                        chips or [ft.Text(
                            "Drop a section name here", size=10,
                            color="#94A3B8",
                        )],
                        spacing=8, wrap=True,
                    ),
                    padding=10,
                    border=ft.Border.all(1, "#CBD5E1"),
                    border_radius=8,
                    bgcolor="#F8FAFC",
                    width=520,
                ),
                group="naqsha_status_board",
                on_accept=lane_accept(row_index),
            )
            lanes.append(ft.Row([
                ft.Text(
                    f"Row {row_index + 1}", size=10, color="#64748B",
                    width=52,
                ),
                lane,
            ], spacing=6, rtl=page_rtl))
        board_column.controls = lanes
        if update:
            page.update()

    def swap_codes(source: str, target: str) -> None:
        if not source or not target or source == target:
            return
        source_pos = find_position(source)
        target_pos = find_position(target)
        if not source_pos or not target_pos:
            return
        rows = board_state["rows"]
        rows[source_pos[0]][source_pos[1]] = target
        rows[target_pos[0]][target_pos[1]] = source
        sync_order()
        redraw_board()

    def move_to_row(code: str, row_index: int) -> None:
        located = find_position(code)
        if not located:
            return
        source_row, source_index = located
        if source_row == row_index:
            return
        rows = board_state["rows"]
        rows[source_row].pop(source_index)
        rows[row_index].append(code)
        trim_empty_rows()
        sync_order()
        redraw_board()

    def chip_accept(target_code: str):
        def accept(event) -> None:
            source = getattr(getattr(event, "src", None), "data", None)
            swap_codes(str(source or ""), target_code)
        return accept

    def lane_accept(row_index: int):
        def accept(event) -> None:
            source = getattr(getattr(event, "src", None), "data", None)
            if source:
                move_to_row(str(source), row_index)
        return accept

    def apply_rows(new_rows: list[list[str]]) -> None:
        board_state["rows"] = [list(row) for row in new_rows]
        layout_dropdown.value = "board"
        sync_order()
        redraw_board()

    def preset_row(_=None) -> None:
        apply_rows([list(order_state["value"])])

    def preset_two_columns(_=None) -> None:
        order = list(order_state["value"])
        apply_rows([order[0:2], order[2:4]])

    def preset_vertical(_=None) -> None:
        apply_rows([[code] for code in order_state["value"]])

    def add_row(_=None) -> None:
        board_state["rows"].append([])
        redraw_board()

    redraw_board(update=False)

    def save_arrangement(_=None) -> None:
        raw_positions = {
            code: [x_field.value, y_field.value]
            for code, (x_field, y_field) in position_fields.items()
        }
        layout = str(layout_dropdown.value or "row")
        payload: dict[str, Any] = {
            "status_layout": layout,
            "status_order": list(order_state["value"]),
            "status_positions": normalize_status_positions(raw_positions),
            "show_previous_status": bool(previous_checkbox.value),
            "show_current_land": bool(current_land_checkbox.value),
        }
        if layout == "board":
            rows = normalize_status_rows(
                board_state["rows"], order=order_state["value"],
            )
            payload["status_rows"] = rows
            payload["status_order"] = [
                code for row in rows for code in row
            ]
        saved = on_save(**payload)
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text("Arrange status sections"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "Choose a layout, or use the row board to place A/B/C/D. "
                    "Drag a section name onto another section to swap them, "
                    "or onto a row to move it there. The board is used when "
                    "'Row / column board' is selected.",
                    size=11, color="#64748B",
                ),
                layout_dropdown,
                ft.Row(
                    [previous_checkbox, current_land_checkbox],
                    wrap=True, spacing=12,
                ),
                ft.Text(
                    "Row / column board", size=12,
                    weight=ft.FontWeight.BOLD,
                ),
                ft.Row([
                    ft.TextButton("Single row", on_click=preset_row),
                    ft.TextButton(
                        "2 columns", on_click=preset_two_columns,
                    ),
                    ft.TextButton("Vertical", on_click=preset_vertical),
                    ft.TextButton("Add row", on_click=add_row),
                ], wrap=True, spacing=8),
                board_column,
                ft.Text(
                    "Advanced: order and free-placement grid "
                    "(used by the non-board layouts)",
                    size=11, color="#64748B",
                ),
                order_column,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            width=620,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save arrangement", on_click=save_arrangement,
            ),
        ],
    ))


def _open_pdf_page_setup_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Open the PDF orientation/page-size editor for one Naqsha form."""
    settings = get_settings() or {}
    setup = normalize_pdf_page_setup(settings)

    orientation = ft.Dropdown(
        label="PDF orientation",
        width=200,
        value=setup["pdf_orientation"],
        options=[
            ft.dropdown.Option("portrait", "Portrait"),
            ft.dropdown.Option("landscape", "Landscape"),
        ],
    )
    page_size = ft.Dropdown(
        label="PDF page size",
        width=260,
        value=setup["pdf_page_size"],
        options=[
            ft.dropdown.Option(
                name, PDF_PAGE_SIZE_LABELS.get(name, name),
            )
            for name in PDF_PAGE_SIZE_NAMES
        ] + [
            ft.dropdown.Option(
                PDF_PAGE_SIZE_CUSTOM, "Custom size (mm)",
            ),
        ],
    )
    width_field = ft.TextField(
        label="Custom width (mm)", width=170, text_size=12,
        value=setup["pdf_custom_width_mm"],
    )
    height_field = ft.TextField(
        label="Custom height (mm)", width=170, text_size=12,
        value=setup["pdf_custom_height_mm"],
    )
    custom_hint = ft.Text(
        "", size=11, color="#64748B",
    )
    setup_status = ft.Text(
        "", size=11, color="#B91C1C", selectable=True,
    )

    def is_custom() -> bool:
        return (
            str(page_size.value or "").strip().lower()
            == PDF_PAGE_SIZE_CUSTOM
        )

    def refresh_custom(_=None) -> None:
        custom = is_custom()
        width_field.disabled = not custom
        height_field.disabled = not custom
        custom_hint.value = (
            "Enter a width and height between 50 and 2000 mm. "
            "Orientation still decides which side is the width."
            if custom else
            "Choose Custom size to enter your own width and height."
        )
        page.update()

    width_field.disabled = not is_custom()
    height_field.disabled = not is_custom()
    custom_hint.value = (
        "Enter a width and height between 50 and 2000 mm. "
        "Orientation still decides which side is the width."
        if is_custom() else
        "Choose Custom size to enter your own width and height."
    )
    page_size.on_select = refresh_custom

    def save_setup(_=None) -> None:
        custom = is_custom()
        width_text = setup["pdf_custom_width_mm"]
        height_text = setup["pdf_custom_height_mm"]
        if custom:
            normalized_width = normalize_custom_mm(width_field.value)
            normalized_height = normalize_custom_mm(height_field.value)
            if normalized_width is None or normalized_height is None:
                setup_status.value = (
                    "Custom width and height must both be between "
                    "50 and 2000 mm."
                )
                page.update()
                return
            width_text = normalized_width
            height_text = normalized_height
        saved = on_save(
            pdf_orientation=str(orientation.value or "landscape"),
            pdf_page_size=str(page_size.value or "A4"),
            pdf_custom_width_mm=width_text,
            pdf_custom_height_mm=height_text,
        )
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF page setup — {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "This applies to PDF output only. The on-screen tables "
                    "and Excel workbooks keep their current layout.",
                    size=11, color="#64748B",
                ),
                ft.Row(
                    [orientation, page_size], wrap=True, spacing=12,
                    rtl=page_rtl,
                ),
                ft.Row(
                    [width_field, height_field], wrap=True, spacing=12,
                    rtl=page_rtl,
                ),
                custom_hint,
                setup_status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            width=560,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save page setup", on_click=save_setup,
            ),
        ],
    ))


def _open_pdf_fonts_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Open the saved heading/table/body/footer font editor.

    The picker lists every discoverable system TTF/OTF file. The selected
    fonts are stored by file name and applied to the PDF only. A font that
    cannot be loaded or lacks Urdu glyphs is reported here and falls back to
    the built-in Unicode font when the PDF is generated.
    """
    settings = get_settings() or {}
    current = naqsha_font_service.normalize_pdf_font_settings(settings)
    font_entries = naqsha_font_service.list_system_fonts(refresh=True)
    known_keys = {entry["key"].casefold() for entry in font_entries}

    def resolved_key(raw: Any) -> str:
        clean = naqsha_font_service.normalize_pdf_font_key(raw)
        if not clean:
            return ""
        for entry in font_entries:
            if entry["key"].casefold() == clean.casefold():
                return entry["key"]
        return clean

    def dropdown_options(saved_key: str) -> list[ft.dropdown.Option]:
        options = [ft.dropdown.Option("", "Default Unicode font")]
        for entry in font_entries:
            options.append(
                ft.dropdown.Option(entry["key"], entry["label"])
            )
        if saved_key and saved_key.casefold() not in known_keys:
            options.append(ft.dropdown.Option(
                saved_key, f"{saved_key} (not found)",
            ))
        return options

    font_dropdowns: dict[str, ft.Dropdown] = {}
    size_fields: dict[str, ft.TextField] = {}
    font_hints: dict[str, ft.Text] = {}
    rows: list[ft.Control] = [
        ft.Text(
            "Choose the PDF fonts and sizes. The picker lists every TTF/OTF "
            "font installed on this computer. A font that cannot load or "
            "does not include Urdu glyphs falls back to the built-in Unicode "
            "font and prints a warning in the PDF. Screen and Excel output "
            "are unchanged.",
            size=11, color="#64748B", selectable=True,
        ),
    ]

    def refresh_font_hint(role: str, _=None) -> None:
        key = naqsha_font_service.normalize_pdf_font_key(
            font_dropdowns[role].value,
        )
        status = naqsha_font_service.font_status(key)
        hint = font_hints[role]
        hint.value = status["message"]
        hint.color = (
            "#15803D"
            if status["available"] and status["urdu"]
            else "#B45309"
        )
        page.update()

    for role in naqsha_font_service.PDF_FONT_ROLES:
        label = naqsha_font_service.PDF_FONT_ROLE_LABELS[role]
        saved_key = resolved_key(current[f"pdf_{role}_font"])
        dropdown = ft.Dropdown(
            label=f"{label} font",
            width=340,
            value=saved_key,
            options=dropdown_options(saved_key),
            enable_filter=True,
            menu_height=320,
        )
        size_field = ft.TextField(
            label=f"{label} size (pt)",
            width=150,
            text_size=12,
            value=current[f"pdf_{role}_size"],
        )
        hint = ft.Text("", size=10, color="#64748B", selectable=True)
        font_dropdowns[role] = dropdown
        size_fields[role] = size_field
        font_hints[role] = hint
        dropdown.on_select = (
            lambda _event, role=role: refresh_font_hint(role)
        )
        rows.append(ft.Column([
            ft.Row(
                [dropdown, size_field], wrap=True, spacing=12,
                rtl=page_rtl,
            ),
            hint,
        ], spacing=2, tight=True))
        refresh_font_hint(role)

    table_hint = ft.Text("", size=10, color="#64748B", selectable=True)
    rows.append(table_hint)

    def refresh_table_hint(_=None) -> None:
        parsed = naqsha_font_service.parse_pdf_font_size(
            "body", size_fields["body"].value,
        )
        if parsed is None:
            table_hint.value = (
                "Enter a valid body size to see the compact table-row size."
            )
        else:
            table_hint.value = (
                "Table rows print at "
                f"{naqsha_font_service.table_body_size(parsed):g} pt, a "
                "compact size derived from the body size."
            )
        page.update()

    size_fields["body"].on_change = refresh_table_hint
    refresh_table_hint()

    dialog_status = ft.Text(
        "", size=11, color="#B91C1C", selectable=True,
    )
    rows.append(dialog_status)

    def save_fonts(_=None) -> None:
        changes: dict[str, str] = {}
        for role in naqsha_font_service.PDF_FONT_ROLES:
            parsed = naqsha_font_service.parse_pdf_font_size(
                role, size_fields[role].value,
            )
            if parsed is None:
                minimum, maximum, _default = (
                    naqsha_font_service.PDF_FONT_SIZE_RANGES[role]
                )
                dialog_status.value = (
                    f"{naqsha_font_service.PDF_FONT_ROLE_LABELS[role]} size "
                    f"must be between {minimum} and {maximum} pt."
                )
                page.update()
                return
            changes[f"pdf_{role}_font"] = (
                naqsha_font_service.normalize_pdf_font_key(
                    font_dropdowns[role].value,
                )
            )
            changes[f"pdf_{role}_size"] = (
                naqsha_font_service.normalize_pdf_font_size(
                    role, size_fields[role].value,
                )
            )
        saved = on_save(**changes)
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF fonts — {form_label}"),
        content=ft.Container(
            ft.Column(rows, spacing=10, scroll=ft.ScrollMode.AUTO),
            width=620,
            height=540,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save PDF fonts", on_click=save_fonts,
            ),
        ],
    ))


def _open_top_heading_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    default_title: str,
    page_rtl: bool = False,
) -> None:
    """Edit the PDF top heading and manage reusable heading templates.

    Templates are global (not tied to one record) so a heading saved on one
    naqsha can be applied to another. A template stores the heading text, its
    show/hide flag, and the current editable heading labels; applying it merges
    only the labels that the destination form actually uses.
    """
    settings = get_settings() or {}
    headings = settings.get("headings") or {}
    show_box = ft.Checkbox(
        label="Show the top heading in the PDF",
        value=bool(settings.get("pdf_show_title", True)),
    )
    title_field = ft.TextField(
        label="Top heading",
        value=str(settings.get("pdf_title") or ""),
        hint_text=default_title,
        width=420,
        text_size=12,
    )
    status = ft.Text("", size=11, color="#475569", selectable=True)
    template_name = ft.TextField(
        label="Template name", width=300, text_size=12,
    )
    template_picker = ft.Dropdown(
        label="Saved templates", width=300, text_size=12, options=[],
    )

    def refresh_templates() -> None:
        try:
            templates = get_heading_templates()
        except Exception as exc:
            status.value = f"Could not load heading templates: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        template_picker.options = [
            ft.dropdown.Option(item["name"]) for item in templates
        ]
        if template_picker.value not in {
            item["name"] for item in templates
        }:
            template_picker.value = None
        page.update()

    def save_heading(_=None) -> None:
        saved = on_save(
            pdf_title=(title_field.value or "").strip(),
            pdf_show_title=bool(show_box.value),
        )
        if saved:
            page.pop_dialog()

    def save_template(_=None) -> None:
        name = (template_name.value or "").strip()
        if not name:
            status.value = "Enter a template name first."
            status.color = "#B91C1C"
            page.update()
            return
        try:
            save_heading_template(
                name,
                title=title_field.value,
                show_title=show_box.value,
                headings=headings,
            )
        except Exception as exc:
            status.value = f"Could not save the template: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        template_name.value = ""
        status.value = f"Template '{name}' saved."
        status.color = "#047857"
        refresh_templates()

    def apply_template(_=None) -> None:
        name = str(template_picker.value or "").strip()
        try:
            templates = get_heading_templates()
        except Exception as exc:
            status.value = f"Could not load heading templates: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        chosen = next(
            (item for item in templates if item["name"] == name), None,
        )
        if chosen is None:
            status.value = "Choose a saved template first."
            status.color = "#B91C1C"
            page.update()
            return
        merged = apply_heading_template(chosen, headings)
        if on_save(
            pdf_title=chosen["title"],
            pdf_show_title=chosen["show_title"],
            headings=merged,
        ):
            page.pop_dialog()

    def remove_template(_=None) -> None:
        name = str(template_picker.value or "").strip()
        if not name:
            status.value = "Choose a saved template first."
            status.color = "#B91C1C"
            page.update()
            return
        try:
            delete_heading_template(name)
        except Exception as exc:
            status.value = f"Could not delete the template: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        status.value = f"Template '{name}' deleted."
        status.color = "#475569"
        refresh_templates()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"Top heading — {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "The top heading is used at the top of the PDF and the "
                    "Excel sheet. Clear the text to use the built-in title. "
                    "The show/hide checkbox affects the PDF only; the "
                    "on-screen table is unchanged.",
                    size=11, color="#64748B",
                ),
                show_box,
                title_field,
                ft.Divider(height=1, color="#E2E8F0"),
                ft.Text(
                    "Heading templates are shared by every naqsha. A template "
                    "saves the heading text, its visibility, and the current "
                    "editable heading labels.",
                    size=11, color="#64748B",
                ),
                ft.Row(
                    [template_name, ft.OutlinedButton(
                        "Save as template", on_click=save_template,
                    )],
                    wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                ft.Row(
                    [template_picker, ft.OutlinedButton(
                        "Apply", on_click=apply_template,
                    ), ft.TextButton(
                        "Delete", on_click=remove_template,
                    )],
                    wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            width=640,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save heading", on_click=save_heading,
            ),
        ],
    ))
    refresh_templates()


def _open_bay_pdf_options_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Choose Bay PDF/Excel export mode and reading direction (Stage A)."""
    settings = get_settings() or {}
    mode_dropdown = ft.Dropdown(
        label="Export mode",
        value=str(settings.get("pdf_export_mode") or "legacy"),
        options=[
            ft.DropdownOption(key="legacy", text="Legacy (current output)"),
            ft.DropdownOption(key="new", text="New layout (side-by-side)"),
        ],
        width=440,
    )
    direction_dropdown = ft.Dropdown(
        label="PDF direction",
        value=str(settings.get("pdf_direction") or "ltr"),
        options=[
            ft.DropdownOption(key="ltr", text="Left to right (default)"),
            ft.DropdownOption(key="rtl", text="Right to left"),
            ft.DropdownOption(key="auto", text="Auto (follow heading language)"),
        ],
        width=440,
    )

    def save_layout(_=None) -> None:
        saved = on_save(
            pdf_export_mode=str(mode_dropdown.value or "legacy"),
            pdf_direction=str(direction_dropdown.value or "ltr"),
        )
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF options - {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "Legacy keeps the current Bay PDF/Excel output. New layout "
                    "uses the side-by-side previous-vs-current export (Bay). "
                    "Direction applies to PDF output (default: left to right).",
                    size=11, color="#64748B", selectable=True,
                ),
                mode_dropdown,
                direction_dropdown,
            ], spacing=10, tight=True, rtl=page_rtl),
            width=520,
        ),
        actions=[
            ft.TextButton("Layout editor...", on_click=lambda _: _open_export_layout_editor_dialog(page, get_settings=get_settings, on_save=on_save, form_label=form_label, page_rtl=page_rtl)),
            ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
            ft.FilledButton("Save PDF options", on_click=save_layout),
        ],
    ))



def _open_export_grid_editor_dialog(
    page: ft.Page,
    *,
    get_workbook_bytes,
    default_filename: str,
    form_label: str,
    page_rtl: bool = False,
    save_excel_payload=None,
    save_pdf_payload=None,
    format_ui_error=None,
    pdf_settings: dict | None = None,
) -> None:
    """Excel-like pre-export grid editor (values + basic formatting)."""
    from services import export_grid_service
    import openpyxl
    from io import BytesIO
    from typing import Any
    _fmt = format_ui_error or (lambda code, action, exc: f"{code}: Could not {action}: {exc}")

    def _grid_font_family(font: dict | None) -> str:
        """Normalize saved file names to family names for Flet 1.0.4."""
        name = str((font or {}).get("name") or "Calibri")
        try:
            return export_grid_service.font_name_for_excel(name)
        except Exception:
            return name

    status = ft.Text("", size=11, color="#64748B", selectable=True)

    def _set_status(message: str, color: str = "#475569", bold: bool = False) -> None:
        """Show a result inside the open dialog, not just on the page."""
        status.value = message
        status.color = color
        status.weight = ft.FontWeight.BOLD if bold else None
        # Flet 1.0.4 does not always push nested AlertDialog control changes
        # through page.update(); refresh the control and its dialog as well.
        try:
            status.update()
        except Exception:
            pass
        dlg = locals().get("dialog")
        # `dialog` is assigned later in this scope; read it from closure safely.
        try:
            dlg = dialog  # type: ignore[name-defined]
        except Exception:
            dlg = None
        try:
            if dlg is not None:
                dlg.update()
        except Exception:
            pass
        page.update()

    grid_state: dict[str, Any] = {"grid": None, "web_session": None}
    sel_row = ft.TextField(label="Row (1-based)", value="1", width=90, dense=True)
    sel_col = ft.TextField(label="Col (1-based)", value="1", width=90, dense=True)
    sel_row2 = ft.TextField(label="To row", value="1", width=90, dense=True)
    sel_col2 = ft.TextField(label="To col", value="1", width=90, dense=True)
    cell_value = ft.TextField(label="Cell value", value="", width=260, dense=True)
    font_name = ft.TextField(label="Font", value="Calibri", width=120, dense=True)
    font_size = ft.TextField(label="Size", value="11", width=70, dense=True)
    text_color = ft.TextField(label="Text color #RRGGBB", value="000000", width=130, dense=True)
    fill_color = ft.TextField(label="Fill #RRGGBB", value="", width=120, dense=True)
    col_width = ft.TextField(label="Col width", value="8.43", width=90, dense=True)
    row_height = ft.TextField(label="Row height", value="15", width=90, dense=True)
    bold = ft.Checkbox(label="Bold", value=False)
    italic = ft.Checkbox(label="Italic", value=False)
    underline = ft.Checkbox(label="Underline", value=False)
    strike = ft.Checkbox(label="Strike", value=False)
    wrap = ft.Checkbox(label="Wrap", value=False)
    b_top = ft.Checkbox(label="Top border", value=False)
    b_bottom = ft.Checkbox(label="Bottom border", value=False)
    b_left = ft.Checkbox(label="Left border", value=False)
    b_right = ft.Checkbox(label="Right border", value=False)
    h_align = ft.Dropdown(label="H align", value="left", width=110, dense=True, options=[ft.dropdown.Option(x,x.capitalize()) for x in ["left","center","right","justify"]])
    v_align = ft.Dropdown(label="V align", value="top", width=110, dense=True, options=[ft.dropdown.Option(x,x.capitalize()) for x in ["top","center","bottom"]])
    grid_host = ft.Column([], scroll=ft.ScrollMode.AUTO, spacing=2, tight=True)

    def _idx(tf, default=1):
        try: return max(1, int(float(str(tf.value or default))))
        except Exception: return default

    def _selection():
        r1,c1,r2,c2 = _idx(sel_row)-1, _idx(sel_col)-1, _idx(sel_row2)-1, _idx(sel_col2)-1
        return r1,c1,r2,c2

    def _load_selected_into_controls():
        g = grid_state.get("grid")
        if not g: return
        r,c,_,_ = _selection()
        rows = g.get("rows") or []
        if r < len(rows) and c < len((rows[r] if rows else [])):
            cell = rows[r][c]
            cell_value.value = str(cell.get("value", ""))
            st = (cell.get("style") or {})
            f = st.get("font") or {}
            font_name.value = _grid_font_family(f)
            font_size.value = str(f.get("size") or 11)
            bold.value = bool(f.get("bold"))
            italic.value = bool(f.get("italic"))
            underline.value = bool(f.get("underline"))
            strike.value = bool(f.get("strike"))
            text_color.value = str(f.get("color") or "000000")
            fill_color.value = str((st.get("fill") or {}).get("color") or "")
            al = st.get("align") or {}
            h_align.value = str(al.get("horizontal") or "left")
            v_align.value = str(al.get("vertical") or "top")
            wrap.value = bool(al.get("wrap_text"))
            bd = st.get("border") or {}
            b_top.value = bool(bd.get("top")); b_bottom.value = bool(bd.get("bottom"))
            b_left.value = bool(bd.get("left")); b_right.value = bool(bd.get("right"))
            col_width.value = str((g.get("col_widths") or [8.43])[c] if c < len(g.get("col_widths") or []) else 8.43)
            row_height.value = str((g.get("row_heights") or [15])[r] if r < len(g.get("row_heights") or []) else 15)

    def render_grid():
        g = grid_state.get("grid")
        grid_host.controls.clear()
        if not g:
            grid_host.controls.append(ft.Text("No grid loaded.", size=11, color="#64748B"))
            return
        rows = g.get("rows") or []
        col_widths = g.get("col_widths") or []
        # header row
        hdr = [ft.Container(ft.Text("#", size=10, weight=ft.FontWeight.BOLD), width=36, padding=4)]
        for ci in range(len(col_widths)):
            hdr.append(ft.Container(ft.Text(str(ci+1), size=10, weight=ft.FontWeight.BOLD), width=max(55, min(180, int(float(col_widths[ci]) * 7))), padding=4, bgcolor="#E2E8F0", border=ft.Border.all(1, "#CBD5E1")))
        grid_host.controls.append(ft.Row(hdr, spacing=1, tight=True))
        max_view_rows = min(len(rows), 60)
        for ri in range(max_view_rows):
            row_controls = [ft.Container(ft.Text(str(ri+1), size=10), width=36, padding=4, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"))]
            for ci, cell in enumerate(rows[ri]):
                w = max(55, min(180, int(float(col_widths[ci]) * 7))) if ci < len(col_widths) else 80
                st = (cell.get("style") or {}).get("font") or {}
                txt = str(cell.get("value", ""))
                def _make_click(rr=ri, cc=ci):
                    def _click(_=None):
                        sel_row.value = str(rr+1); sel_col.value = str(cc+1)
                        sel_row2.value = str(rr+1); sel_col2.value = str(cc+1)
                        _load_selected_into_controls()
                        status.value = f"Selected cell R{rr+1}C{cc+1}."
                        page.update()
                    return _click
                row_controls.append(ft.Container(
                    ft.Text(txt[:60], size=10, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                            font_family=_grid_font_family(st),
                            weight=ft.FontWeight.BOLD if st.get("bold") else None,
                            italic=bool(st.get("italic")),
                            color="#0F172A"),
                    width=w, padding=4, border=ft.Border.all(1, "#CBD5E1"), bgcolor="#FFFFFF",
                    on_click=_make_click(),
                ))
            grid_host.controls.append(ft.Row(row_controls, spacing=1, tight=True, vertical_alignment=ft.CrossAxisAlignment.START))
        if len(rows) > max_view_rows:
            grid_host.controls.append(ft.Text(f"Showing first {max_view_rows} of {len(rows)} rows. Use row controls to add/remove/edit any row by number.", size=10, color="#64748B"))

    def refresh(msg: str | None = None):
        render_grid()
        if msg is not None:
            _set_status(msg)
        else:
            page.update()

    def load_grid(_=None):
        try:
            wb_bytes = get_workbook_bytes()
            wb = openpyxl.load_workbook(BytesIO(wb_bytes))
            g = export_grid_service.workbook_to_grid(wb)
            export_grid_service.ensure_grid_shape(g)
            grid_state["grid"] = g
            sel_row.value = "1"; sel_col.value = "1"
            sel_row2.value = "1"; sel_col2.value = "1"
            _load_selected_into_controls()
            refresh(f"Loaded grid: {len(g['rows'])} rows x {len(g['col_widths'])} cols. Click a cell to select. Use Extend selection or row/col range for multi-cell formatting.")
        except Exception as exc:
            _set_status(_fmt('NAQ-963', 'load export grid', exc), "#B91C1C", True)

    def apply_cell_value(_=None):
        g = grid_state.get("grid")
        if not g: return
        r,c,_,_ = _selection()
        export_grid_service.set_cell_value(g, r, c, str(cell_value.value or ""))
        refresh(f"Updated cell R{r+1}C{c+1}.")

    def apply_style(_=None):
        g = grid_state.get("grid")
        if not g: return
        r1,c1,r2,c2 = _selection()
        try: fsize = float(font_size.value or 11)
        except Exception: fsize = 11.0
        patch = {
            "font": {"name": str(font_name.value or "Calibri"), "size": fsize, "bold": bool(bold.value), "italic": bool(italic.value), "underline": bool(underline.value), "strike": bool(strike.value), "color": str(text_color.value or "000000").lstrip("#")},
            "fill": {"color": str(fill_color.value or "").lstrip("#")},
            "align": {"horizontal": str(h_align.value or "left"), "vertical": str(v_align.value or "top"), "wrap_text": bool(wrap.value)},
            "border": {"top": bool(b_top.value), "bottom": bool(b_bottom.value), "left": bool(b_left.value), "right": bool(b_right.value), "color": str(text_color.value or "000000").lstrip("#")},
        }
        export_grid_service.apply_style(g, r1, c1, r2, c2, patch)
        refresh(f"Applied formatting to R{r1+1}C{c1+1}:R{r2+1}C{c2+1}.")

    def apply_size(_=None):
        g = grid_state.get("grid")
        if not g: return
        r,c,_,_ = _selection()
        try: cw = float(col_width.value or 8.43)
        except Exception: cw = 8.43
        try: rh = float(row_height.value or 15)
        except Exception: rh = 15.0
        if 0 <= c < len(g.get("col_widths") or []): g["col_widths"][c] = max(2.0, min(80.0, cw))
        if 0 <= r < len(g.get("row_heights") or []): g["row_heights"][r] = max(10.0, min(120.0, rh))
        refresh(f"Updated row {r+1} height / column {c+1} width.")

    def add_row_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        export_grid_service.add_row(g, _idx(sel_row)-1)
        refresh("Row added.")
    def remove_row_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        export_grid_service.remove_row(g, _idx(sel_row)-1)
        refresh("Row removed.")
    def add_col_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        export_grid_service.add_col(g, _idx(sel_col)-1)
        refresh("Column added.")
    def remove_col_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        export_grid_service.remove_col(g, _idx(sel_col)-1)
        refresh("Column removed.")
    def merge_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        r1,c1,r2,c2 = _selection()
        export_grid_service.merge_cells(g, r1,c1,r2,c2)
        refresh("Cells merged.")
    def unmerge_click(_=None):
        g = grid_state.get("grid")
        if not g: return
        r1,c1,r2,c2 = _selection()
        export_grid_service.unmerge_cells(g, r1,c1,r2,c2)
        refresh("Cells unmerged.")

    def open_web_grid(_=None):
        g = grid_state.get("grid")
        if not g:
            _set_status("Load the grid first.", "#B91C1C", True)
            return
        try:
            from services import web_grid_editor_service
            sess = grid_state.get("web_session")
            if sess is not None:
                try: web_grid_editor_service.stop_session(sess)
                except Exception: pass
            sess = web_grid_editor_service.start_session(g, title=f"{form_label} Grid Editor")
            grid_state["web_session"] = sess
            web_grid_editor_service.open_session(sess)
            _set_status(
                f"Web grid editor opened at {sess.url}. Edit there, click "
                "'Save to app', then click 'Import web grid' here.",
                "#1D4ED8",
            )
        except Exception as exc:
            _set_status(_fmt('NAQ-964', 'open web grid editor', exc), "#B91C1C", True)

    def import_web_grid(_=None):
        sess = grid_state.get("web_session")
        if sess is None:
            _set_status(
                "Import web grid failed: open the web grid editor first.",
                "#B91C1C", True,
            )
            return
        saved = getattr(sess, "saved_grid", None)
        if not saved:
            _set_status(
                "Import web grid failed: no saved grid received. In the web "
                "editor click 'Save to app', then try again.",
                "#B91C1C", True,
            )
            return
        try:
            from services import export_grid_service as _egs
            _egs.ensure_grid_shape(saved)
            grid_state["grid"] = saved
            refresh()
            rows = len(saved.get("rows") or [])
            cols = len(saved.get("col_widths") or [])
            _set_status(
                f"Imported edited grid from web editor successfully: "
                f"{rows} rows x {cols} columns. Ready to export.",
                "#15803D", True,
            )
        except Exception as exc:
            _set_status(_fmt('NAQ-965', 'import web grid', exc), "#B91C1C", True)

    async def export_excel(_=None):
        g = grid_state.get("grid")
        if not g:
            _set_status("Load the grid first.", "#B91C1C", True); return
        try:
            payload = await asyncio.to_thread(export_grid_service.grid_to_excel_bytes, g)
            if save_excel_payload is None:
                _set_status('Excel save is not available in this context.', "#B91C1C", True)
            else:
                dest = await save_excel_payload(payload, default_filename)
                if dest:
                    _set_status(f"Excel saved to {dest}.", "#15803D", True)
                else:
                    _set_status("Excel save cancelled.", "#64748B")
        except Exception as exc:
            _set_status(_fmt('NAQ-961', 'export edited grid to Excel', exc), "#B91C1C", True)

    async def export_pdf_grid(_=None):
        g = grid_state.get("grid")
        if not g:
            _set_status("Load the grid first.", "#B91C1C", True); return
        try:
            payload = await asyncio.to_thread(
                export_grid_service.grid_to_simple_pdf_bytes,
                g, form_label, pdf_settings,
            )
            fname = default_filename.rsplit('.',1)[0] + '.pdf'
            if save_pdf_payload is None:
                _set_status('PDF save is not available in this context.', "#B91C1C", True)
            else:
                dest = await save_pdf_payload(payload, fname)
                if dest:
                    _set_status(f"PDF saved to {dest}.", "#15803D", True)
                else:
                    _set_status("PDF save cancelled.", "#64748B")
        except Exception as exc:
            _set_status(_fmt('NAQ-962', 'export edited grid to PDF', exc), "#B91C1C", True)

    selected_label = ft.Text("Selected: R1C1", size=11, weight=ft.FontWeight.BOLD, color="#1D4ED8")
    extend_selection = ft.Checkbox(label="Extend selection (multi-cell range)", value=False)

    def _mark_selection(rr, cc, rr2=None, cc2=None, extend=False):
        if extend and rr2 is None and cc2 is None:
            # extend from current start
            sr = _idx(sel_row)-1; sc = _idx(sel_col)-1
            sel_row.value = str(sr+1); sel_col.value = str(sc+1)
            sel_row2.value = str(rr+1); sel_col2.value = str(cc+1)
        else:
            sel_row.value = str(rr+1); sel_col.value = str(cc+1)
            sel_row2.value = str((rr2 if rr2 is not None else rr)+1)
            sel_col2.value = str((cc2 if cc2 is not None else cc)+1)
        _load_selected_into_controls()
        r1,c1,r2,c2 = _selection()
        same = (r1==r2 and c1==c2)
        selected_label.value = f"Selected: R{r1+1}C{c1+1}" + ("" if same else f" to R{r2+1}C{c2+1}")
        _set_status(selected_label.value)

    # patch render_grid to use inline TextFields and visible selection
    def render_grid_editable():
        g = grid_state.get("grid")
        grid_host.controls.clear()
        if not g:
            grid_host.controls.append(ft.Text("No grid loaded.", size=11, color="#64748B"))
            return
        rows = g.get("rows") or []
        col_widths = g.get("col_widths") or []
        if not rows or not col_widths:
            grid_host.controls.append(ft.Text("Grid is empty (no rows/columns). Try Reload from export.", size=11, color="#B91C1C"))
            return
        sr, sc, sr2, sc2 = _selection()
        rmin, rmax = sorted((sr, sr2))
        cmin, cmax = sorted((sc, sc2))
        hdr = [ft.Container(ft.Text("#", size=10, weight=ft.FontWeight.BOLD), width=36, padding=4)]
        for ci in range(len(col_widths)):
            hdr.append(ft.Container(ft.Text(str(ci+1), size=10, weight=ft.FontWeight.BOLD), width=max(70, min(180, int(float(col_widths[ci]) * 7))), padding=4, bgcolor="#E2E8F0", border=ft.Border.all(1, "#CBD5E1")))
        grid_host.controls.append(ft.Row(hdr, spacing=1, tight=True))
        max_view_rows = min(len(rows), 60)
        for ri in range(max_view_rows):
            row_controls = [ft.Container(ft.Text(str(ri+1), size=10), width=36, padding=4, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"))]
            for ci, cell in enumerate(rows[ri]):
                w = max(70, min(180, int(float(col_widths[ci]) * 7))) if ci < len(col_widths) else 90
                is_sel = (rmin <= ri <= rmax and cmin <= ci <= cmax)
                txt = str(cell.get("value", ""))
                def _make_change(rr=ri, cc=ci):
                    def _chg(e):
                        gg = grid_state.get("grid")
                        if gg:
                            export_grid_service.set_cell_value(gg, rr, cc, str(e.control.value or ""))
                    return _chg
                def _make_focus(rr=ri, cc=ci):
                    def _focus(_=None):
                        extending = bool(extend_selection.value)
                        _mark_selection(rr, cc, extend=extending)
                        if extending:
                            render_grid()
                            try: page.update()
                            except Exception: pass
                    return _focus
                st = (cell.get("style") or {})
                font = st.get("font") or {}
                fill = (st.get("fill") or {}).get("color") or ""
                cell_color = str(font.get("color") or "000000").lstrip("#")
                try:
                    cell_size = float(font.get("size") or 11)
                except Exception:
                    cell_size = 11.0
                text_style = ft.TextStyle(
                    size=cell_size,
                    font_family=_grid_font_family(font),
                    weight=ft.FontWeight.BOLD if font.get("bold") else None,
                    italic=bool(font.get("italic")),
                    color="#" + cell_color if cell_color else "#0F172A",
                )
                row_controls.append(ft.Container(
                    ft.TextField(
                        value=txt,
                        dense=True,
                        multiline=False,
                        text_size=cell_size,
                        text_style=text_style,
                        border=ft.InputBorder.NONE,
                        content_padding=ft.Padding(4, 4, 4, 4),
                        on_change=_make_change(),
                        on_focus=_make_focus(),
                    ),
                    width=w,
                    padding=0,
                    border=ft.Border.all(2 if is_sel else 1, "#2563EB" if is_sel else "#CBD5E1"),
                    bgcolor=("#" + fill) if fill else ("#DBEAFE" if is_sel else "#FFFFFF"),
                ))
            grid_host.controls.append(ft.Row(row_controls, spacing=1, tight=True, vertical_alignment=ft.CrossAxisAlignment.START))
        if len(rows) > max_view_rows:
            grid_host.controls.append(ft.Text(f"Showing first {max_view_rows} of {len(rows)} rows. Use row controls to add/remove/edit any row by number.", size=10, color="#64748B"))

    # replace render_grid used by refresh/load
    def render_grid():
        render_grid_editable()

    def close_dialog(_=None):
        sess = grid_state.get("web_session")
        if sess is not None:
            try:
                from services import web_grid_editor_service
                web_grid_editor_service.stop_session(sess)
            except Exception:
                pass
            grid_state["web_session"] = None
        page.pop_dialog()

    def show_range(_=None):
        r1,c1,r2,c2 = _selection()
        same = (r1==r2 and c1==c2)
        selected_label.value = f"Selected: R{r1+1}C{c1+1}" + ("" if same else f" to R{r2+1}C{c2+1}")
        _load_selected_into_controls()
        refresh(selected_label.value)

    # Keep controls in wrapped rows (not expand containers). The earlier two
    # expanding child containers could occupy the dialog with an empty grey box
    # in Flet 1.0.4; rows below stay visible and still group the options.
    format_grid = ft.Container(
        ft.Column([
            ft.Text("Selection / Range", size=11, weight=ft.FontWeight.BOLD, color="#334155"),
            ft.Row([selected_label, extend_selection, ft.OutlinedButton("Show range", on_click=show_range)], wrap=True, spacing=8),
            ft.Row([sel_row, sel_col, sel_row2, sel_col2], wrap=True, spacing=6),
            ft.Row([cell_value, ft.OutlinedButton("Apply value", on_click=apply_cell_value)], wrap=True, spacing=6),
            ft.Text("Formatting (applies to selected range)", size=11, weight=ft.FontWeight.BOLD, color="#334155"),
            ft.Row([font_name, font_size, text_color, fill_color, h_align, v_align], wrap=True, spacing=6),
            ft.Row([bold, italic, underline, strike, wrap], wrap=True, spacing=10),
            ft.Row([b_top, b_bottom, b_left, b_right, ft.FilledButton("Apply format", on_click=apply_style)], wrap=True, spacing=8),
            ft.Text("Rows / Columns / Size", size=11, weight=ft.FontWeight.BOLD, color="#334155"),
            ft.Row([col_width, row_height, ft.OutlinedButton("Apply size", on_click=apply_size)], wrap=True, spacing=6),
            ft.Row([
                ft.OutlinedButton("Add row", on_click=add_row_click),
                ft.OutlinedButton("Remove row", on_click=remove_row_click),
                ft.OutlinedButton("Add col", on_click=add_col_click),
                ft.OutlinedButton("Remove col", on_click=remove_col_click),
                ft.OutlinedButton("Merge", on_click=merge_click),
                ft.OutlinedButton("Unmerge", on_click=unmerge_click),
                ft.OutlinedButton("Reload", on_click=load_grid),
            ], wrap=True, spacing=6),
        ], tight=True, spacing=6),
        padding=8,
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=8,
        bgcolor="#FFFFFF",
    )

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(f"Grid editor (before export) - {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text("Edit cells directly in the grid. Click a cell to select it (highlighted). Use range fields to apply formatting to multiple cells. Then export.", size=11, color="#64748B", selectable=True),
                format_grid,
                status,
                ft.Container(
                    ft.Row([grid_host], scroll=ft.ScrollMode.AUTO, width=1120),
                    border=ft.Border.all(1, "#CBD5E1"), padding=6, height=340,
                ),
            ], tight=True, spacing=8, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            width=1160,
        ),
        actions=[
            ft.TextButton("Close", on_click=close_dialog),
            ft.OutlinedButton("Open web grid editor", on_click=open_web_grid),
            ft.OutlinedButton("Import web grid", on_click=import_web_grid),
            ft.OutlinedButton("Export PDF (grid)", on_click=export_pdf_grid),
            ft.FilledButton("Export Excel (grid)", on_click=export_excel),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    page.show_dialog(dialog)
    load_grid()
def _open_export_layout_editor_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    # Basic pre-export layout editor (font/style/spacing/extra rows).
    settings = get_settings() or {}
    def _f(key, default):
        return str(settings.get(key, default))

    row_padding = ft.TextField(label="Row padding (pt)", value=_f("pdf_row_padding", "2"), width=180)
    col_width = ft.TextField(label="Column width scale (%)", value=_f("pdf_col_width_scale", "100"), width=180)
    body_leading = ft.TextField(label="Body line spacing", value=_f("pdf_body_leading", "1.25"), width=180)
    title_underline = ft.Checkbox(label="Underline title", value=bool(settings.get("pdf_title_underline", False)))
    title_bold = ft.Checkbox(label="Bold title", value=bool(settings.get("pdf_title_bold", True)))
    header_bold = ft.Checkbox(label="Bold table headers", value=bool(settings.get("pdf_header_bold", True)))
    extra_lines = settings.get("pdf_extra_footer_lines") or []
    if isinstance(extra_lines, str):
        extra_lines = [l for l in extra_lines.splitlines() if l.strip()]
    extra_lines_field = ft.TextField(
        label="Extra footer rows/lines (one per line; add/remove by editing lines)",
        value="\n".join(str(x) for x in extra_lines),
        multiline=True,
        min_lines=3,
        max_lines=8,
        width=520,
    )

    def save_editor(_=None):
        lines = [l.rstrip() for l in str(extra_lines_field.value or "").splitlines()]
        lines = [l for l in lines if l.strip()][:20]
        def _num(val, default, lo, hi):
            try:
                v = float(val)
            except Exception:
                v = default
            return max(lo, min(hi, v))
        saved = on_save(
            pdf_row_padding=_num(row_padding.value, 2.0, 0.5, 10.0),
            pdf_col_width_scale=_num(col_width.value, 100.0, 60.0, 180.0),
            pdf_body_leading=_num(body_leading.value, 1.25, 1.0, 2.0),
            pdf_title_underline=bool(title_underline.value),
            pdf_title_bold=bool(title_bold.value),
            pdf_header_bold=bool(header_bold.value),
            pdf_extra_footer_lines=lines,
        )
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"Export layout editor - {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text("Basic pre-export layout options. Use Extra footer rows/lines to add or remove custom lines in the export.", size=11, color="#64748B", selectable=True),
                ft.Row([row_padding, col_width, body_leading], wrap=True),
                ft.Row([title_bold, title_underline, header_bold], wrap=True),
                extra_lines_field,
            ], tight=True, spacing=10, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            width=560,
        ),
        actions=[
            ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
            ft.FilledButton("Save layout", on_click=save_editor),
        ],
    ))


def _open_pdf_layout_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Choose the Jeem PDF section arrangement and reading direction.

    ``classic`` keeps the existing A/B/C/D section order. ``grouped`` prints
    the saved previous owners/land first, then each Wanda's owners and assigned
    land together. Direction defaults to LTR (v0.2.84); RTL remains available.
    """
    settings = get_settings() or {}
    layout_options = [
        ft.DropdownOption(key=key, text=label)
        for key, label in PDF_SECTION_LAYOUTS.items()
    ]
    layout_dropdown = ft.Dropdown(
        label="PDF section arrangement",
        value=str(settings.get("pdf_section_layout") or "classic"),
        options=layout_options,
        width=440,
    )
    mode_dropdown = ft.Dropdown(
        label="Export mode",
        value=str(settings.get("pdf_export_mode") or "legacy"),
        options=[
            ft.DropdownOption(key="legacy", text="Legacy (current output)"),
            ft.DropdownOption(key="new", text="New layout (side-by-side)"),
        ],
        width=440,
    )
    direction_dropdown = ft.Dropdown(
        label="PDF direction",
        value=str(settings.get("pdf_direction") or "ltr"),
        options=[
            ft.DropdownOption(key="ltr", text="Left to right (default)"),
            ft.DropdownOption(key="rtl", text="Right to left"),
            ft.DropdownOption(key="auto", text="Auto (follow heading language)"),
        ],
        width=440,
    )

    def save_layout(_=None) -> None:
        saved = on_save(
            pdf_section_layout=str(layout_dropdown.value or "classic"),
            pdf_direction=str(direction_dropdown.value or "ltr"),
            pdf_export_mode=str(mode_dropdown.value or "legacy"),
        )
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF layout - {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "Classic keeps the current A/B/C/D section order. "
                    "Grouped prints the previous owners and land first, then "
                    "each Wanda's owners and assigned land. Legacy keeps the "
                    "current PDF/Excel output; New layout uses the side-by-side "
                    "previous-vs-wanda export (Jeem). Direction defaults to left to right.",
                    size=11, color="#64748B", selectable=True,
                ),
                layout_dropdown,
                mode_dropdown,
                direction_dropdown,
            ], spacing=10, tight=True, rtl=page_rtl),
            width=520,
        ),
        actions=[
            ft.TextButton("Layout editor...", on_click=lambda _: _open_export_layout_editor_dialog(page, get_settings=get_settings, on_save=on_save, form_label=form_label, page_rtl=page_rtl)),
            ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
            ft.FilledButton("Save PDF layout", on_click=save_layout),
        ],
    ))


def _open_pdf_header_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form_label: str,
    default_disclaimer: str,
    page_rtl: bool = False,
) -> None:
    """Choose which PDF header details print and edit their text.

    Only the PDF changes: the location, ``Generated:``, totals/checkage,
    ``Source:``, note, and disclaimer lines can be hidden. The totals/checkage
    line is always computed by the output service and has no text override.
    The on-screen table and Excel workbook keep their current details.
    """
    settings = get_settings() or {}

    def _checked(key: str) -> bool:
        return bool(settings.get(key, True))

    location_box = ft.Checkbox(
        label="Show the location line", value=_checked("pdf_show_location"),
    )
    generated_box = ft.Checkbox(
        label="Show the 'Generated:' line",
        value=_checked("pdf_show_generated"),
    )
    summary_box = ft.Checkbox(
        label="Show the totals / checkage line",
        value=_checked("pdf_show_summary"),
    )
    source_box = ft.Checkbox(
        label="Show the 'Source:' line", value=_checked("pdf_show_source"),
    )
    note_box = ft.Checkbox(
        label="Show the note line", value=_checked("pdf_show_note"),
    )
    disclaimer_box = ft.Checkbox(
        label="Show the disclaimer", value=_checked("pdf_show_disclaimer"),
    )
    source_field = ft.TextField(
        label="Source text",
        value=str(settings.get("pdf_source_text") or ""),
        hint_text="Leave empty to use the saved source note",
        width=420,
        text_size=12,
    )
    note_field = ft.TextField(
        label="Note text",
        value=str(settings.get("pdf_note_text") or ""),
        hint_text="Leave empty to use the saved plan note, if any",
        width=420,
        text_size=12,
    )
    disclaimer_field = ft.TextField(
        label="Disclaimer text",
        value=str(settings.get("pdf_disclaimer_text") or ""),
        hint_text=default_disclaimer,
        width=420,
        text_size=12,
        multiline=True,
        min_lines=2,
        max_lines=5,
    )
    status = ft.Text("", size=11, color="#475569", selectable=True)

    def save_header(_=None) -> None:
        saved = on_save(
            pdf_show_location=bool(location_box.value),
            pdf_show_generated=bool(generated_box.value),
            pdf_show_summary=bool(summary_box.value),
            pdf_show_source=bool(source_box.value),
            pdf_show_note=bool(note_box.value),
            pdf_show_disclaimer=bool(disclaimer_box.value),
            pdf_source_text=(source_field.value or "").strip(),
            pdf_note_text=(note_field.value or "").strip(),
            pdf_disclaimer_text=(disclaimer_field.value or "").strip(),
        )
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF header details — {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "These options change the printed PDF only. The on-screen "
                    "table and Excel workbook keep their current header "
                    "details. The totals / checkage line is always computed "
                    "from the saved data; hide it or leave it visible, but it "
                    "cannot be retyped.",
                    size=11, color="#64748B",
                ),
                location_box,
                generated_box,
                summary_box,
                ft.Divider(height=1, color="#E2E8F0"),
                source_box,
                source_field,
                note_box,
                note_field,
                ft.Divider(height=1, color="#E2E8F0"),
                disclaimer_box,
                disclaimer_field,
                status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            width=640,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save header details", on_click=save_header,
            ),
        ],
    ))


def _open_columns_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    groups: list[tuple[str, str, list[tuple[str, str]]]],
    form_label: str,
    setting_key: str = "hidden_columns",
    title: str = "Columns",
    explanation: str | None = None,
    page_rtl: bool = False,
) -> None:
    """Choose which table columns are hidden for one saved column map.

    Each group is ``(saved_key, label, [(column_key, column_label), ...])``.
    The default ``hidden_columns`` map drops unchecked columns from the
    on-screen read-only summary tables, Excel, and PDF. The older
    ``pdf_hidden_columns`` map drops them from the PDF only. Editable entry
    rows always keep every field.
    """
    settings = get_settings() or {}
    hidden_map = normalize_hidden_columns(settings.get(setting_key))
    if explanation is None:
        if setting_key == "pdf_hidden_columns":
            explanation = (
                "Uncheck a column to leave it out of the PDF only. The "
                "on-screen table and Excel workbooks keep every column."
            )
        else:
            explanation = (
                "Uncheck a column to hide it in the on-screen summary "
                "tables, Excel, and the PDF. Editable entry rows keep every "
                "field."
            )
    boxes: dict[str, list[tuple[str, ft.Checkbox]]] = {}
    group_controls: list[ft.Control] = []

    def set_group_visible(group_key: str, visible: bool) -> None:
        for _key, box in boxes.get(group_key, []):
            box.value = visible
        page.update()

    for group_key, group_label, columns in groups:
        hidden = set(hidden_map.get(group_key) or [])
        group_boxes: list[tuple[str, ft.Checkbox]] = []
        for column_key, column_label in columns:
            box = ft.Checkbox(
                label=column_label,
                value=column_key not in hidden,
            )
            group_boxes.append((column_key, box))
        boxes[group_key] = group_boxes
        group_controls.append(ft.Container(
            ft.Column([
                ft.Row([
                    ft.Text(
                        group_label, size=12, weight=ft.FontWeight.BOLD,
                        expand=True,
                    ),
                    ft.TextButton(
                        "Show all",
                        on_click=lambda _=None, key=group_key: (
                            set_group_visible(key, True)
                        ),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row(
                    [box for _key, box in group_boxes],
                    wrap=True, spacing=8, rtl=page_rtl,
                ),
            ], spacing=4),
            padding=8,
            border=ft.Border.all(1, "#E2E8F0"),
            border_radius=6,
        ))

    def save_columns(_=None) -> None:
        result: dict[str, list[str]] = {}
        for group_key, group_boxes in boxes.items():
            hidden_keys = [
                key for key, box in group_boxes if not box.value
            ]
            if hidden_keys:
                result[group_key] = hidden_keys
        saved = on_save(**{setting_key: result})
        if saved:
            page.pop_dialog()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"{title} — {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(explanation, size=11, color="#64748B"),
                *group_controls,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            width=640,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
            ft.FilledButton(
                "Save columns", on_click=save_columns,
            ),
        ],
    ))


def _open_pdf_columns_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    groups: list[tuple[str, str, list[tuple[str, str]]]],
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Choose which table columns are hidden in PDF output only."""
    _open_columns_dialog(
        page,
        get_settings=get_settings,
        on_save=on_save,
        groups=groups,
        form_label=form_label,
        setting_key="pdf_hidden_columns",
        title="PDF columns",
        page_rtl=page_rtl,
    )


def _open_pdf_formats_dialog(
    page: ft.Page,
    *,
    get_settings,
    on_save,
    form: str,
    form_label: str,
    page_rtl: bool = False,
) -> None:
    """Save, apply, and delete full PDF format presets for one form.

    A preset captures the page setup, top heading, header details/text, fonts
    and sizes, both column-hiding maps, and the status/section arrangement. It
    does not capture general form settings such as heading language or export
    area unit. Applying a preset merges its values over the current settings
    and lets the form normalizer validate them.
    """
    status = ft.Text("", size=11, color="#475569", selectable=True)
    name_field = ft.TextField(
        label="Format name", width=300, text_size=12,
    )
    format_picker = ft.Dropdown(
        label="Saved PDF formats", width=300, text_size=12, options=[],
    )

    def refresh_formats() -> None:
        try:
            formats = get_pdf_formats(form)
        except Exception as exc:
            status.value = f"Could not load PDF formats: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        format_picker.options = [
            ft.dropdown.Option(item["name"]) for item in formats
        ]
        if format_picker.value not in {
            item["name"] for item in formats
        }:
            format_picker.value = None
        page.update()

    def save_format(_=None) -> None:
        name = (name_field.value or "").strip()
        if not name:
            status.value = "Enter a format name first."
            status.color = "#B91C1C"
            page.update()
            return
        try:
            save_pdf_format(form, name, get_settings() or {})
        except Exception as exc:
            status.value = f"Could not save the PDF format: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        name_field.value = ""
        status.value = f"PDF format '{name}' saved."
        status.color = "#047857"
        refresh_formats()

    def apply_format(_=None) -> None:
        name = str(format_picker.value or "").strip()
        if not name:
            status.value = "Choose a saved PDF format first."
            status.color = "#B91C1C"
            page.update()
            return
        try:
            formats = get_pdf_formats(form)
        except Exception as exc:
            status.value = f"Could not load PDF formats: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        chosen = next(
            (item for item in formats if item["name"] == name), None,
        )
        if chosen is None:
            status.value = "Choose a saved PDF format first."
            status.color = "#B91C1C"
            page.update()
            return
        merged = apply_pdf_format(chosen, get_settings() or {}, form)
        if not chosen.get("values"):
            status.value = "That format has no saved settings."
            status.color = "#B91C1C"
            page.update()
            return
        if on_save(**merged):
            page.pop_dialog()

    def remove_format(_=None) -> None:
        name = str(format_picker.value or "").strip()
        if not name:
            status.value = "Choose a saved PDF format first."
            status.color = "#B91C1C"
            page.update()
            return
        try:
            delete_pdf_format(form, name)
        except Exception as exc:
            status.value = f"Could not delete the PDF format: {exc}"
            status.color = "#B91C1C"
            page.update()
            return
        status.value = f"PDF format '{name}' deleted."
        status.color = "#475569"
        refresh_formats()

    page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(f"PDF formats — {form_label}"),
        content=ft.Container(
            ft.Column([
                ft.Text(
                    "Save the current PDF setup as a named format. A format "
                    "remembers the page size and orientation, top heading, "
                    "header details and text, fonts and sizes, hidden columns, "
                    "and the section arrangement. Heading language and export "
                    "area unit stay unchanged.",
                    size=11, color="#64748B", selectable=True,
                ),
                ft.Row(
                    [name_field, ft.OutlinedButton(
                        "Save current setup", on_click=save_format,
                    )],
                    wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                ft.Row(
                    [format_picker, ft.OutlinedButton(
                        "Apply", on_click=apply_format,
                    ), ft.TextButton(
                        "Delete", on_click=remove_format,
                    )],
                    wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            width=640,
        ),
        actions=[
            ft.TextButton(
                "Cancel", on_click=lambda _: page.pop_dialog(),
            ),
        ],
    ))
    refresh_formats()


def _data_table(
    headers: list[str],
    rows: list[list[str]],
    *,
    selection_column: bool = False,
    selected_indices: set[int] | None = None,
    on_selection=None,
    total_row: list[str] | None = None,
    header_rows: list[list[dict[str, Any] | None]] | None = None,
    rtl: bool = False,
) -> ft.Control:
    """Compact table; optionally selectable rows with a bold TOTAL row.

    ``header_rows`` renders a multi-line merged-header approximation: each
    column label stacks the header text that starts above it, while positions
    covered by a colspan/rowspan stay blank. The PDF uses true merged cells;
    Flet's DataTable has no span support, so this keeps the on-screen preview
    readable without hiding the structure.
    """
    if not rows and total_row is None:
        return ft.Text("No rows.", size=12, color="#64748B")
    columns = list(headers)
    compiled_headers: list[list[dict[str, Any] | None]] | None = None
    if header_rows:
        compiled_headers = [list(row) for row in header_rows]
    if selection_column:
        columns.insert(0, "Use")
        if compiled_headers:
            for index, row in enumerate(compiled_headers):
                compiled_headers[index] = [None] + list(row)
            if compiled_headers:
                compiled_headers[-1][0] = {
                    "text": "Use", "colspan": 1, "rowspan": 1,
                }
    selected = selected_indices or set()

    def cell(text: str, *, bold: bool = False) -> ft.DataCell:
        return ft.DataCell(ft.Container(
            ft.Text(
                str(text), size=11, max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
                weight=ft.FontWeight.BOLD if bold else None,
                rtl=rtl,
            ),
            width=110,
        ))

    def column_label(index: int) -> ft.Control:
        if not compiled_headers:
            return ft.Text(
                columns[index], size=11, weight=ft.FontWeight.BOLD, rtl=rtl,
            )
        labels: list[str] = []
        for row in compiled_headers:
            cell_value = row[index] if index < len(row) else None
            labels.append(
                str(cell_value.get("text") or "") if cell_value else ""
            )
        return ft.Column(
            [
                ft.Text(
                    label or " ", size=11, weight=ft.FontWeight.BOLD,
                    rtl=rtl, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
                for label in labels
            ],
            spacing=0, tight=True,
        )

    data_rows: list[ft.DataRow] = []
    for index, row in enumerate(rows):
        cells: list[ft.DataCell] = []
        if selection_column:
            cells.append(ft.DataCell(ft.Checkbox(
                value=index in selected,
                on_change=(
                    lambda event, index=index: on_selection(
                        index, bool(event.value)
                    )
                ) if on_selection else None,
            )))
        cells.extend(cell(value) for value in row)
        data_rows.append(ft.DataRow(cells=cells))
    if total_row is not None:
        values = list(total_row)
        if selection_column:
            values.insert(0, "")
        data_rows.append(ft.DataRow(
            cells=[cell(value, bold=True) for value in values]
        ))
    header_line_count = max(1, len(compiled_headers or []))
    return ft.DataTable(
        columns=[
            ft.DataColumn(column_label(index), rtl=rtl)
            for index in range(len(columns))
        ],
        rows=data_rows,
        column_spacing=12,
        heading_row_height=max(30, 18 * header_line_count),
        rtl=rtl,
        # Flet 1.0.4 replaced data_row_height with min/max bounds. Setting both
        # preserves the previous fixed 34px row height.
        data_row_min_height=34,
        data_row_max_height=34,
    )


def _row_status(
    row: dict[str, Any], dataset: str,
    issues: list[dict[str, Any]] | None = None,
) -> str:
    """Show a useful status and the matching issue number for a bad row."""
    reference = ""
    for issue in issues or []:
        row_number = issue.get("row_number")
        if row_number is not None and row_number == row.get("row_number"):
            number = str(issue.get("number") or "")
            reference = f"{number}: " if number else ""
            break
    problem = str(row.get("problem") or "").strip()
    if problem:
        return reference + problem
    fields = (
        ("owner_name", "owner_name_raw", "area_text")
        if dataset == "owner" else
        ("khewat_no", "square_no", "killa_no", "area_text")
    )
    if not any(str(row.get(field) or "").strip() for field in fields):
        return reference + "Blank row — check mapping"
    return "OK"


_BAY_SOURCE_LABELS = {
    "owner_field": "Owner field",
    "owner_custom": "Owner custom field",
    "possession": "Possession",
    "ownership": "Ownership",
    "difference": "Difference",
    "kami": "Kami",
    "beshi": "Beshi",
    "formula": "Formula",
    "manual": "Manual entry",
}
_BAY_OWNER_FIELD_LABELS = {
    "owner_name": "Owner name",
    "relation": "Relation",
    "parent_name": "Father / husband",
    "caste": "Caste",
    "share_text": "Share (source)",
    "share_text_corrected": "Corrected share",
    "area_text": "Area (source)",
    "area_marla": "Area (marla)",
    "khewat_no": "Khewat no.",
}
_BAY_STATUS_LABELS = {
    "kami": "Kami",
    "beshi": "Beshi",
    "barabar": "Barabar",
    "missing": "Missing",
}
_BAY_STATUS_COLORS = {
    "kami": "#B45309",
    "beshi": "#166534",
    "barabar": "#1E293B",
    "missing": "#B91C1C",
}


def _bay_custom_label(
    column: dict[str, Any], settings: dict[str, Any],
) -> str:
    """Return a Bay custom-column label in the saved heading language."""
    label_en = str(column.get("label_en") or "").strip()
    label_ur = str(column.get("label_ur") or "").strip()
    language = str(settings.get("heading_language") or "").casefold()
    if language == "english":
        return label_en or label_ur or str(column.get("column_key") or "")
    if language == "both":
        if label_ur and label_en and label_ur != label_en:
            return f"{label_ur} / {label_en}"
        return label_ur or label_en or str(column.get("column_key") or "")
    return label_ur or label_en or str(column.get("column_key") or "")


def _bay_pdf_column_group_list(
    settings: dict[str, Any],
    custom_columns: list[dict[str, Any]],
):
    """Return PDF column-picker groups with the saved heading labels."""
    groups: list[tuple[str, str, list[tuple[str, str]]]] = []
    for group_key, group_label, columns in BAY_PDF_COLUMN_GROUPS:
        labelled: list[tuple[str, str]] = []
        for column_key, fallback in columns:
            try:
                label = heading_for(column_key, settings) or fallback
            except Exception:
                label = fallback
            labelled.append((column_key, label))
        if group_key == "main":
            for column in custom_columns:
                labelled.append((
                    f"custom:{column.get('column_key')}",
                    _bay_custom_label(column, settings),
                ))
        groups.append((group_key, group_label, labelled))
    return groups


def _jeem_pdf_column_group_list(settings: dict[str, Any]):
    """Return the Jeem PDF column-picker groups with heading labels."""
    groups: list[tuple[str, str, list[tuple[str, str]]]] = []
    for group_key, group_label, columns in JEEM_PDF_COLUMN_GROUPS:
        labelled: list[tuple[str, str]] = []
        for column_key, fallback in columns:
            try:
                label = jeem_heading_for(column_key, settings) or fallback
            except Exception:
                label = fallback
            labelled.append((column_key, label))
        groups.append((group_key, group_label, labelled))
    return groups


def _bay_status_label(value: Any) -> str:
    key = str(value or "").strip().casefold()
    return _BAY_STATUS_LABELS.get(key, str(value or ""))


def _bay_status_color(value: Any) -> str:
    key = str(value or "").strip().casefold()
    return _BAY_STATUS_COLORS.get(key, "#1E293B")


def build_naqsha_page(page: ft.Page) -> ft.Control:
    """Build the Naqsha Alif / Bay / Jeem workspace."""
    file_picker = next(
        (service for service in page.services if isinstance(service, ft.FilePicker)),
        None,
    )
    if file_picker is None:
        file_picker = ft.FilePicker()
        page.services.append(file_picker)
    # v0.2.41: one-click copy for numbered issues and load errors. Reuse the
    # page clipboard service instead of creating a second one per page build.
    clipboard = next(
        (service for service in page.services if isinstance(service, ft.Clipboard)),
        None,
    )
    if clipboard is None:
        clipboard = ft.Clipboard()
        page.services.append(clipboard)

    status = ft.Text("", size=12, color="#475569", selectable=True)

    # Loaded datasets: headers/rows/source row numbers, both mapping shapes,
    # and the confirmed worksheet name. Nothing here is persisted yet.
    datasets: dict[str, dict[str, Any]] = {"land": {}, "owner": {}}
    preview_groups: list[dict[str, Any]] = []
    preview_issues: list[dict[str, Any]] = []
    # Selected source row numbers for "Selected land rows" denominators,
    # keyed by case-folded khewat. Held in the current import only; saved rows
    # keep their own share-calculation snapshot.
    selected_land_rows: dict[str, set[Any]] = {}
    # Custom fields are loaded once and refreshed after add/remove. Passing
    # this list into mapping helpers keeps dropdowns and tables consistent
    # without repeated settings reads for every dropdown.
    custom_fields: dict[str, list[dict[str, str]]] = {
        "land": get_custom_fields("land"),
        "owner": get_custom_fields("owner"),
    }

    # ------------------------------------------------------------------
    # Dataset loading (paste or file) + column mapping
    # ------------------------------------------------------------------
    land_paste = ft.TextField(
        label="Paste Land Details here (copy the table from the portal)",
        multiline=True, min_lines=3, max_lines=6, expand=True,
    )
    owner_paste = ft.TextField(
        label="Paste Owner Details here (copy the table from the portal)",
        multiline=True, min_lines=3, max_lines=6, expand=True,
    )
    land_file_text = ft.Text("", size=11, color="#64748B")
    owner_file_text = ft.Text("", size=11, color="#64748B")
    # Columns (not wrap Rows) so the responsive mapping grid inside them has
    # a bounded width to lay out against.
    land_mapping_row = ft.Column(spacing=10)
    owner_mapping_row = ft.Column(spacing=10)
    land_load_status = ft.Text("", size=11, color="#64748B", selectable=True)
    owner_load_status = ft.Text("", size=11, color="#64748B", selectable=True)
    # v0.2.34 (NAQ-1): one switch controls both datasets. The grid uses plain
    # Flet rows/dropdowns, not DataTable, because late DataTable rendering
    # caused problems in the portable EXE.
    mapping_mode = ft.Dropdown(
        label="Column mapping method",
        value="dropdown",
        options=[
            ft.dropdown.Option("dropdown", "Dropdown columns"),
            ft.dropdown.Option("grid", "Grid columns"),
        ],
    )

    import traceback as _traceback
    import time as _time

    def _format_ui_error(code: str, action: str, exc: Exception) -> str:
        tb = _traceback.format_exc()
        ts = _time.strftime('%Y%m%d-%H%M%S')
        return (
            f"{code}-{ts} - Could not {action}.\n"
            f"Error: {type(exc).__name__}: {exc}\n"
            f"Details (copy/paste):\n{tb}"
        )

    async def _copy_text_async(
        value: str, label: str, feedback: ft.Text,
    ) -> None:
        """Copy text on one click and report the result in the page status."""
        if not value:
            feedback.value = f"NAQ-920 · Nothing to copy for {label}."
            feedback.color = "#B45309"
            page.update()
            return
        try:
            await clipboard.set(value)
            feedback.value = f"{label} copied to clipboard."
            feedback.color = "#166534"
        except Exception as exc:
            feedback.value = f"NAQ-921 · Could not copy {label}: {exc}"
            feedback.color = "#B91C1C"
        page.update()

    def _copy_text(value: str, label: str, feedback: ft.Text) -> None:
        if hasattr(page, "run_task"):
            page.run_task(_copy_text_async, value, label, feedback)
        else:
            asyncio.run(_copy_text_async(value, label, feedback))

    def _copy_status(source: ft.Text, label: str, feedback: ft.Text) -> None:
        _copy_text(source.value or "", label, feedback)

    async def _pick_file_bytes(dialog_title: str) -> tuple[bytes, str] | None:
        default_location = ""
        try:
            default_location = get_default_file_location()
        except Exception:
            default_location = ""
        choice = await ask_location_choice(
            page, action="open", default_location=default_location,
        )
        if choice is None:
            return None
        result = None
        for attempt in range(2):
            try:
                result = await file_picker.pick_files(
                    dialog_title=dialog_title,
                    initial_directory=(
                        default_location if choice == "default" else None
                    ),
                    allowed_extensions=["xlsx", "xls", "ods", "csv"],
                    allow_multiple=False,
                    with_data=True,
                )
                break
            except OSError as exc:
                # Python can raise this when a signal races a handler change
                # while the native picker is open. The signal was ignored, so
                # one retry is safe and keeps the user from seeing a traceback.
                if is_signal_race_error(exc) and attempt == 0:
                    continue
                raise
        # flet 1.0.4 returns the chosen files as a plain list here; older
        # shapes returned a result object with a ``files`` attribute.
        chosen_files = getattr(result, "files", result)
        if not chosen_files:
            return None
        chosen = chosen_files[0]
        return chosen.bytes, chosen.name

    async def _save_export_payload(
        payload: bytes, filename: str, *, kind: str = "PDF",
    ) -> str | None:
        """Save a generated Naqsha export through the default folder or picker."""
        default_location = ""
        try:
            default_location = get_default_file_location()
        except Exception:
            default_location = ""
        choice = await ask_location_choice(
            page, action=f"save Naqsha {kind}",
            default_location=default_location,
        )
        if choice is None:
            return None
        if choice == "default":
            return write_export_to_folder(
                default_location, filename, payload,
            )
        extension = Path(filename).suffix.lstrip(".").lower() or "pdf"
        destination = await file_picker.save_file(
            dialog_title=f"Save Naqsha {kind}",
            file_name=filename,
            allowed_extensions=[extension],
            src_bytes=payload,
        )
        if destination:
            path = Path(destination)
            if not path.is_file() or path.stat().st_size != len(payload):
                path.write_bytes(payload)
        return destination

    async def _save_pdf_payload(payload: bytes, filename: str) -> str | None:
        """Save a generated Naqsha PDF (kept for existing call sites)."""
        return await _save_export_payload(payload, filename, kind="PDF")

    def _apply_dataset(dataset: str, headers: list[Any], rows: list[list[Any]],
                       *, filename: str = "", sheet_name: str = "",
                       source_rows: list[Any] | None = None) -> None:
        """Store one confirmed sheet/paste as the active dataset state."""
        clean_headers = [str(header) for header in headers]
        clean_rows = [
            [str(cell) if cell is not None else "" for cell in row]
            for row in rows
        ]
        mapping = suggest_column_mapping(clean_headers, dataset)
        # Custom fields are never auto-suggested; include them as explicitly
        # unmapped choices so both mapping methods can select them.
        for field in fields_for_dataset(dataset, custom_fields[dataset]):
            mapping.setdefault(field, None)
        empty_columns = find_empty_columns(clean_headers, clean_rows)
        # A header can look like a required field even when every data cell is
        # blank. Do not start with a mapping to a column that has no values.
        for field, column in list(mapping.items()):
            if column in empty_columns:
                mapping[field] = None
        datasets[dataset] = {
            "headers": clean_headers,
            "rows": clean_rows,
            "source_rows": (
                [int(number) for number in source_rows]
                if source_rows else list(range(2, len(clean_rows) + 2))
            ),
            "mapping": mapping,
            "column_fields": mapping_to_column_fields(
                mapping, dataset, custom_fields[dataset]
            ),
            "empty_columns": empty_columns,
            # v0.2.36: manual completion/corrections are an overlay on the
            # loaded sheet. The original cells stay intact so a value can be
            # cleared or changed before the preview is saved.
            "manual_values": {},
            "row_overrides": {},
            "file": filename,
            "sheet": sheet_name,
        }

    def _load_dataset(dataset: str, text: str) -> None:
        headers, rows = parse_pasted_table(text)
        _apply_dataset(dataset, headers, rows)

    async def _offer_sheet_choice(dataset: str, file_bytes: bytes,
                                  filename: str) -> None:
        """Ask which worksheet feeds this dataset; never silently use sheet 0.

        v0.2.42: Python signal handlers only run in the main thread. Workbook
        reads run in a worker thread so a tripped SIGINT cannot turn into the
        CPython "Signal 2 ignored due to race condition" unraisable error.
        v0.2.44: only sheet names and headers are read before the dialog. The
        full rows of the confirmed sheet are read after the user clicks Load.
        v0.2.46: the reader finds the last row that actually holds data, so
        format-only rows up to Excel's 1,048,576-row maximum are not scanned.
        """
        from services.dc_rate_service import (
            describe_schedule_sheets,
            read_named_schedule_sheet,
        )

        sheets = await asyncio.to_thread(
            describe_schedule_sheets, file_bytes, filename
        )
        if not sheets:
            raise NaqshaError("The selected file has no readable sheet.")
        suggested = suggest_sheet_index(sheets, dataset)
        description = (
            "Land Details / Khasran" if dataset == "land"
            else "Owner Details"
        )
        selector = ft.Dropdown(
            label="Worksheet",
            value=str(suggested),
            options=[
                ft.dropdown.Option(
                    str(index),
                    str(sheet.get("name") or f"Sheet {index + 1}"),
                )
                for index, sheet in enumerate(sheets)
            ],
        )
        suggestion = ft.Text(
            f"Suggested: {sheets[suggested].get('name') or 'Sheet 1'}. "
            "This is only a hint — confirm the correct sheet before loading.",
            size=11, color="#64748B",
        )

        reading = False
        dialog_open = True

        async def read_selected_sheet() -> None:
            nonlocal reading
            if reading:
                return
            reading = True
            index = int(selector.value or suggested)
            selected_name = str(
                sheets[index].get("name") or f"Sheet {index + 1}"
            )
            suggestion.value = (
                f"Finding the last used row in '{selected_name}'…"
            )
            suggestion.color = "#64748B"
            load_button.disabled = True
            page.update()
            loop = asyncio.get_running_loop()
            last_progress = {"rows": 0}

            def report_progress(rows_read: int,
                                total_rows: int | None) -> None:
                """Show long-sheet progress without touching Flet off-thread."""
                def update() -> None:
                    if not dialog_open:
                        return
                    if (
                        rows_read != total_rows
                        and rows_read - last_progress["rows"] < 5000
                    ):
                        return
                    last_progress["rows"] = rows_read
                    total_text = f" / {total_rows:,}" if total_rows else ""
                    suggestion.value = (
                        f"Reading sheet '{selected_name}'… "
                        f"{rows_read:,}{total_text} rows"
                    )
                    page.update()

                loop.call_soon_threadsafe(update)

            try:
                sheet = await asyncio.to_thread(
                    read_named_schedule_sheet,
                    file_bytes,
                    filename,
                    selected_name,
                    progress=report_progress,
                )
            except NaqshaError as exc:
                reading = False
                if not dialog_open:
                    return
                prefix = "NAQ-913" if dataset == "land" else "NAQ-918"
                suggestion.value = f"{prefix} · {exc}"
                suggestion.color = "#B91C1C"
                load_button.disabled = False
                page.update()
                return
            except Exception as exc:
                reading = False
                if not dialog_open:
                    return
                prefix = "NAQ-914" if dataset == "land" else "NAQ-919"
                label = "land" if dataset == "land" else "owner"
                suggestion.value = (
                    f"{prefix} · Could not read the {label} sheet: {exc}"
                )
                suggestion.color = "#B91C1C"
                load_button.disabled = False
                page.update()
                return
            if not dialog_open:
                return
            suggestion.value = f"Preparing columns for '{selected_name}'…"
            page.update()
            _apply_dataset(
                dataset,
                sheet.get("headers", []),
                sheet.get("rows", []),
                filename=filename,
                sheet_name=str(sheet.get("name") or selected_name),
                source_rows=sheet.get("row_numbers"),
            )
            page.pop_dialog()
            file_text, load_status = (
                (land_file_text, land_load_status) if dataset == "land"
                else (owner_file_text, owner_load_status)
            )
            file_text.value = (
                f"{filename} · {datasets[dataset]['sheet']} "
                f"({len(datasets[dataset]['rows'])} rows)"
            )
            load_note = ""
            skipped_rows = int(sheet.get("skipped_trailing_rows") or 0)
            if skipped_rows:
                load_note = (
                    f" Skipped {skipped_rows:,} trailing empty/formatted rows."
                )
            elif int(sheet.get("declared_max_row") or 0) >= 1048576:
                load_note = (
                    " Sheet reaches Excel's 1,048,576-row limit; "
                    ".xlsx cannot store more rows."
                )
            load_status.value = (
                f"{description} loaded from sheet "
                f"'{datasets[dataset]['sheet']}': "
                f"{len(datasets[dataset]['rows'])} row(s)."
                f"{load_note} Check the column mapping below."
            )
            load_status.color = "#166534"
            refresh_mapping_rows()

        def load_selected(_=None):
            if hasattr(page, "run_task"):
                page.run_task(read_selected_sheet)
            else:
                asyncio.run(read_selected_sheet())

        def cancel(_=None):
            nonlocal dialog_open
            dialog_open = False
            page.pop_dialog()

        load_button = text_button(
            "Load selected sheet", on_click=load_selected
        )
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(f"Choose the {description} sheet"),
            content=ft.Column([
                ft.Text(
                    "The workbook can contain several sheets. Pick the one "
                    "that holds this dataset.",
                    size=12,
                ),
                selector,
                suggestion,
            ], spacing=8),
            actions=[
                text_button("Cancel", on_click=cancel),
                load_button,
            ],
        ))

    def _render_dropdown_mapping(dataset: str) -> ft.Control:
        state = datasets[dataset]
        fields = fields_for_dataset(dataset, custom_fields[dataset])
        labels = field_labels(dataset, custom_fields[dataset])
        controls: list[ft.Control] = []
        empty_columns = state.get("empty_columns", set())
        for field in fields:
            options = [ft.dropdown.Option(key="-1", text="(not mapped)")]
            for index, header in enumerate(state["headers"]):
                if index in empty_columns:
                    continue
                options.append(ft.dropdown.Option(
                    key=str(index), text=f"{index + 1}. {header}"[:60],
                ))
            dropdown = ft.Dropdown(
                label=labels[field], options=options,
                col={"xs": 12, "sm": 6, "md": 4},
                value=str(state["mapping"].get(field))
                if state["mapping"].get(field) is not None else "-1",
            )

            def on_map_change(_e, field=field, dataset=dataset,
                              dropdown=dropdown):
                value = int(dropdown.value)
                column = value if value >= 0 else None
                state = datasets[dataset]
                state["mapping"][field] = column
                # A column chosen here is usable even if it was detected as
                # blank earlier; otherwise the correction layer silently
                # ignores it and the table looks empty.
                if column is not None:
                    state.setdefault("empty_columns", set()).discard(column)
                state["column_fields"] = mapping_to_column_fields(
                    state["mapping"], dataset, custom_fields[dataset],
                )

            dropdown.on_change = on_map_change
            controls.append(dropdown)
        name = "Land Details" if dataset == "land" else "Owner Details"
        return ft.Column([
            ft.ResponsiveRow(controls, run_spacing=10),
            ft.OutlinedButton(
                f"Fill missing values / correct rows — {name}",
                on_click=lambda _: _open_grid_mapping_dialog(dataset),
            ),
        ], spacing=6)

    def _grid_summary(dataset: str) -> str:
        state = datasets[dataset]
        empty_count = len(state.get("empty_columns", set()))
        ignored = (
            f"{empty_count} empty column(s) ignored"
            if empty_count else "no empty columns"
        )
        return (
            f"{len(state['headers'])} column(s), {len(state['rows'])} row(s); "
            f"{ignored}."
        )

    def _effective_dataset(dataset: str) -> dict[str, Any]:
        """Return a correction-applied copy used by the grid and preview."""
        state = datasets[dataset]
        return apply_naqsha_corrections(
            state["headers"], state["rows"], state["mapping"],
            dataset=dataset,
            custom_fields=custom_fields[dataset],
            manual_values=state.get("manual_values") or {},
            blank_fallbacks=state.get("blank_fallbacks") or {},
            row_overrides=state.get("row_overrides") or {},
            row_numbers=state.get("source_rows"),
            empty_columns=state.get("empty_columns") or set(),
        )

    def _open_grid_mapping_dialog(dataset: str) -> None:
        """Show every row with mapping, whole-column fill, and row corrections."""
        state = datasets[dataset]
        fields = fields_for_dataset(dataset, custom_fields[dataset])
        labels = field_labels(dataset, custom_fields[dataset])
        name = "Land Details" if dataset == "land" else "Owner Details"
        # Rebuild the column->field view from the authoritative mapping every
        # time the dialog opens. A stale cached view used to make saved owner
        # mappings look lost on reopen.
        state["column_fields"] = mapping_to_column_fields(
            state["mapping"], dataset, custom_fields[dataset]
        )
        state.setdefault("empty_columns", set())
        state.setdefault("manual_values", {})
        state.setdefault("row_overrides", {})
        editing_enabled = bool(state.get("row_editing_enabled", True))

        summary_text = ft.Text(_grid_summary(dataset), size=11, color="#475569")
        warning_text = ft.Text("", size=11, color="#B45309")
        correction_summary = ft.Text("", size=11, color="#166534")
        fill_field = ft.Dropdown(
            label="Field to fill", width=220, value=fields[0],
            options=[
                ft.dropdown.Option(field, labels[field]) for field in fields
            ],
        )
        fill_value = ft.TextField(label="Value for every row", width=260)
        mapping_dropdowns: dict[int, ft.Dropdown] = {}
        row_inputs: dict[tuple[int, str], ft.TextField] = {}

        def correction_summary_text() -> str:
            manual = len(state["manual_values"])
            rows = sum(len(changes) for changes in state["row_overrides"].values())
            if not manual and not rows:
                return "No manual values yet."
            parts = []
            if manual:
                parts.append(f"{manual} whole-column value(s)")
            if rows:
                parts.append(f"{rows} row correction(s)")
            return "Active: " + ", ".join(parts) + "."

        def _editing_checkbox() -> ft.Checkbox:
            """Explicit toggle so a fill/rebuild never silently loses editing."""
            checkbox = ft.Checkbox(
                label=f"Enable editing mode — {name}",
                value=editing_enabled,
            )

            def on_toggle(_=None) -> None:
                nonlocal editing_enabled
                editing_enabled = bool(checkbox.value)
                state["row_editing_enabled"] = editing_enabled
                rebuild_content()

            checkbox.on_change = on_toggle
            return checkbox

        def on_fill_field_change(_=None) -> None:
            field = str(fill_field.value or fields[0])
            fill_value.value = state["manual_values"].get(field, "")
            page.update()

        fill_field.on_change = on_fill_field_change

        def rebuild_content() -> None:
            content_column.controls = render_content()
            correction_summary.value = correction_summary_text()
            page.update()

        def apply_fill(_=None) -> None:
            field = str(fill_field.value or fields[0])
            if field not in fields:
                warning_text.value = f"Unknown field '{field}'."
                page.update()
                return
            value = str(fill_value.value or "").strip()
            if value:
                state["manual_values"][field] = value
            else:
                state["manual_values"].pop(field, None)
            warning_text.value = ""
            # Rebuild only the dialog. Re-rendering the page's mapping rows
            # while the dialog is open made its editors appear to vanish.
            rebuild_content()

        def record_row_change(number: int, field: str,
                              control: ft.TextField) -> None:
            try:
                key = int(number)
            except (TypeError, ValueError):
                return
            state["row_overrides"].setdefault(key, {})[field] = control.value or ""
            correction_summary.value = correction_summary_text()
            page.update()

        def clear_corrections(_=None) -> None:
            state["manual_values"] = {}
            state["row_overrides"] = {}
            fill_value.value = ""
            warning_text.value = ""
            rebuild_content()

        def apply_mapping_change(index: int, choice: str | None) -> None:
            # Virtual columns created for missing fields keep their fixed
            # field; only original sheet columns can be reassigned here.
            if index >= len(state["headers"]):
                return
            current = dict(state["column_fields"])
            empty_columns = state["empty_columns"]
            if choice == EMPTY_COLUMN_KEY:
                current.pop(index, None)
                empty_columns.add(index)
            elif not choice or choice == "-1":
                current.pop(index, None)
                empty_columns.discard(index)
            else:
                for other, field in list(current.items()):
                    if field == choice and other != index:
                        current.pop(other)
                current[index] = choice
                empty_columns.discard(index)
            active = {
                column: field for column, field in current.items()
                if field != EMPTY_COLUMN_KEY
            }
            mapping, warnings = column_fields_to_mapping(
                active, dataset, custom_fields[dataset]
            )
            state["column_fields"] = current
            state["mapping"] = mapping
            state["empty_columns"] = empty_columns
            rebuild_content()

        def render_content() -> list[ft.Control]:
            effective = _effective_dataset(dataset)
            virtual_columns = effective["virtual_columns"]
            field_by_column = mapping_to_column_fields(
                effective["mapping"], dataset, custom_fields[dataset]
            )
            # Keep row editors for any column the user mapped even if the
            # correction layer had to reindex it; this was most visible in
            # Dataset B, where it looked like editing was unavailable.
            for column, field in (state.get("column_fields") or {}).items():
                field_by_column.setdefault(column, field)
            mapped_labels = [
                labels.get(field, field)
                for field, column in effective["mapping"].items()
                if column is not None
            ]
            mapping_dropdowns.clear()
            row_inputs.clear()

            summary = _grid_summary(dataset)
            summary += (
                " Mapped: " + (", ".join(mapped_labels) if mapped_labels else "none")
                + "."
            )
            if state["manual_values"]:
                applied = ", ".join(
                    labels.get(field, field) for field in state["manual_values"]
                )
                summary += f" Manual value(s): {applied}."
            summary_text.value = summary
            correction_summary.value = correction_summary_text()
            warning_text.value = " ".join(effective["warnings"])

            border = ft.Border.all(1, "#CBD5E1")
            mapping_cells = [
                ft.Container(
                    ft.Text("Map", size=10, weight=ft.FontWeight.BOLD),
                    width=_TABLE_ROW_NUMBER_WIDTH, padding=6, bgcolor="#E2E8F0",
                    border=border,
                )
            ]
            header_cells = [
                ft.Container(
                    ft.Text("Row", size=10, weight=ft.FontWeight.BOLD),
                    width=_TABLE_ROW_NUMBER_WIDTH, padding=6, bgcolor="#E2E8F0",
                    border=border,
                )
            ]
            for index, header in enumerate(effective["headers"]):
                options = [ft.dropdown.Option(EMPTY_COLUMN_KEY, "Empty / ignore")]
                options.extend(
                    ft.dropdown.Option(field, labels[field]) for field in fields
                )
                options.append(ft.dropdown.Option("-1", "Not mapped"))
                is_virtual = index in virtual_columns
                value = virtual_columns[index] if is_virtual else (
                    EMPTY_COLUMN_KEY if index in effective["empty_columns"]
                    else field_by_column.get(index, "-1")
                )
                dropdown = ft.Dropdown(
                    label=f"Column {index + 1} field",
                    value=value, options=options, width=_TABLE_CELL_WIDTH,
                    disabled=is_virtual,
                )
                if not is_virtual:
                    dropdown.on_change = (
                        lambda _e, index=index, dropdown=dropdown:
                        apply_mapping_change(index, dropdown.value)
                    )
                mapping_dropdowns[index] = dropdown
                mapping_cells.append(
                    ft.Container(dropdown, width=_TABLE_CELL_WIDTH, padding=2)
                )
                header_text = f"{index + 1}. {header}"
                if is_virtual:
                    header_text += " (manual)"
                header_cells.append(ft.Container(
                    ft.Text(header_text, size=11, weight=ft.FontWeight.BOLD),
                    width=_TABLE_CELL_WIDTH, padding=6,
                    bgcolor=(
                        "#FEF3C7" if is_virtual else
                        "#F1F5F9" if index in effective["empty_columns"]
                        else "#E2E8F0"
                    ),
                    border=border,
                ))

            data_rows: list[ft.Control] = []
            for offset, row in enumerate(effective["rows"]):
                number = (
                    state["source_rows"][offset]
                    if offset < len(state["source_rows"]) else offset + 2
                )
                cells = [ft.Container(
                    ft.Text(str(number), size=11, color="#64748B"),
                    width=_TABLE_ROW_NUMBER_WIDTH, padding=6,
                    bgcolor="#F8FAFC", border=border,
                )]
                for index in range(len(effective["headers"])):
                    value = row[index] if index < len(row) else ""
                    field = field_by_column.get(index)
                    background = (
                        "#FEF3C7" if index in virtual_columns else
                        "#F1F5F9" if index in effective["empty_columns"]
                        else ("#FFFFFF" if offset % 2 == 0 else "#F8FAFC")
                    )
                    if field and editing_enabled:
                        cell_control: ft.Control = ft.TextField(
                            label=f"Row {number} — {labels.get(field, field)}",
                            value=str(value), width=_TABLE_CELL_WIDTH,
                        )
                        row_inputs[(int(number), field)] = cell_control
                        cell_control.on_change = (
                            lambda _e, number=number, field=field,
                            control=cell_control:
                            record_row_change(number, field, control)
                        )
                    else:
                        # Editing is deliberately opt-in per dataset. Turning
                        # the checkbox off keeps every mapped value readable
                        # without exposing editable cells.
                        cell_control = ft.Text(str(value), size=11)
                    cells.append(ft.Container(
                        cell_control, width=_TABLE_CELL_WIDTH, padding=4,
                        bgcolor=background, border=border,
                    ))
                data_rows.append(ft.Row(cells, spacing=0))

            table_width = (
                _TABLE_ROW_NUMBER_WIDTH
                + _TABLE_CELL_WIDTH * len(effective["headers"])
            )
            grid = ft.Column(
                controls=[
                    ft.Row(mapping_cells, spacing=0),
                    ft.Row(header_cells, spacing=0),
                    *data_rows,
                ],
                width=table_width,
                height=_TABLE_DIALOG_HEIGHT - 170,
                spacing=0,
                scroll=ft.ScrollMode.AUTO,
            )
            hint = (
                "Choose the target field above each column. Fill a field for "
                "every row when the source has no usable column; edit any "
                "mapped cell below to correct a single row."
                if editing_enabled else
                "Editing is off. Tick 'Enable editing mode' to correct mapped "
                "cells; whole-column values can still be applied below."
            )
            return [
                _editing_checkbox(),
                summary_text,
                ft.Text(hint, size=11, color="#64748B"),
                ft.Row([
                    fill_field,
                    fill_value,
                    ft.FilledButton(
                        "Apply to every row", on_click=apply_fill
                    ),
                ], wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Text(
                    "Whole-column values are used only for missing/ignored "
                    "columns. Individual row edits always take precedence.",
                    size=11, color="#64748B",
                ),
                ft.Row([grid], scroll=ft.ScrollMode.AUTO,
                       width=_TABLE_DIALOG_WIDTH - 40),
                warning_text,
                correction_summary,
            ]

        content_column = ft.Column(
            render_content(), width=_TABLE_DIALOG_WIDTH, spacing=8
        )
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Full table mapping — {name}"),
            content=content_column,
            actions=[
                text_button("Clear all manual values", on_click=clear_corrections),
                text_button("Done", on_click=lambda _: (
                    page.pop_dialog(), refresh_mapping_rows()
                )),
            ],
        ))

    def _render_grid_mapping(dataset: str) -> ft.Control:
        """Launcher for the full-table dialog; no cramped inline preview."""
        name = "Land Details" if dataset == "land" else "Owner Details"
        return ft.Column([
            ft.Text(
                "Open the complete table to map columns, fill a missing field "
                "for every row, or correct a single row. Every row is shown; "
                "blank columns are detected automatically.",
                size=11, color="#64748B",
            ),
            ft.Row([
                ft.FilledButton(
                    f"Open full table mapping — {name}",
                    on_click=lambda _: _open_grid_mapping_dialog(dataset),
                ),
                ft.Text(_grid_summary(dataset), size=11, color="#475569"),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], spacing=4)

    def _render_mapping(dataset: str) -> ft.Control:
        if not datasets.get(dataset):
            name = "Land Details" if dataset == "land" else "Owner Details"
            return ft.Text(
                f"Load the {name} data first.", size=11, color="#64748B",
            )
        if (mapping_mode.value or "dropdown") == "grid":
            return _render_grid_mapping(dataset)
        return _render_dropdown_mapping(dataset)

    def refresh_mapping_rows() -> None:
        land_mapping_row.controls = [_render_mapping("land")]
        owner_mapping_row.controls = [_render_mapping("owner")]
        page.update()

    mapping_mode.on_change = lambda _e: refresh_mapping_rows()

    def _open_custom_fields_dialog() -> None:
        """Create/remove user fields saved in app settings and row snapshots."""
        dataset_selector = ft.Dropdown(
            label="Applies to",
            value="land",
            width=220,
            options=[
                ft.dropdown.Option("land", "Land Details"),
                ft.dropdown.Option("owner", "Owner Details"),
            ],
        )
        new_field = ft.TextField(
            label="New custom field name",
            hint_text="e.g. Mutation No., Patwar Circle",
            width=330,
        )
        message = ft.Text("", size=11, color="#166534")
        field_list = ft.Column(spacing=6)

        def render_field_list() -> None:
            dataset = dataset_selector.value or "land"
            controls: list[ft.Control] = []
            for definition in custom_fields[dataset]:
                controls.append(ft.Row([
                    ft.Text(
                        f"{definition['label']}  ({definition['key']})",
                        size=12, expand=True,
                    ),
                    text_button(
                        "Remove",
                        on_click=lambda _, key=definition["key"], ds=dataset: (
                            remove_field(ds, key)
                        ),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER))
            if not controls:
                controls.append(ft.Text(
                    "No custom fields for this dataset yet.",
                    size=11, color="#64748B",
                ))
            field_list.controls = controls

        def add_field(_=None) -> None:
            dataset = dataset_selector.value or "land"
            try:
                created = add_custom_field(dataset, new_field.value or "")
            except NaqshaError as exc:
                message.value = str(exc)
                message.color = "#B91C1C"
                page.update()
                return
            custom_fields[dataset] = get_custom_fields(dataset)
            for state in datasets.values():
                if state:
                    state["mapping"].setdefault(created["key"], None)
            new_field.value = ""
            message.value = (
                f"Added '{created['label']}'. Choose it in either mapping "
                "method; its values will be saved with the khewat."
            )
            message.color = "#166534"
            render_field_list()
            refresh_mapping_rows()

        def remove_field(dataset: str, key: str) -> None:
            try:
                removed = delete_custom_field(dataset, key)
            except NaqshaError as exc:
                message.value = str(exc)
                message.color = "#B91C1C"
                page.update()
                return
            if not removed:
                return
            custom_fields[dataset] = get_custom_fields(dataset)
            state = datasets.get(dataset) or {}
            if state:
                state["mapping"].pop(key, None)
                state["column_fields"] = {
                    column: field for column, field in
                    state["column_fields"].items() if field != key
                }
            message.value = (
                "Field removed from new mapping; saved values stay in "
                "existing records."
            )
            message.color = "#B45309"
            render_field_list()
            refresh_mapping_rows()

        def on_dataset_change(_=None) -> None:
            message.value = ""
            render_field_list()
            page.update()

        dataset_selector.on_change = on_dataset_change
        render_field_list()
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Custom Naqsha fields"),
            content=ft.Column([
                ft.Text(
                    "Add a field when a portal column is missing from the "
                    "built-in list. Custom fields appear in both mapping "
                    "methods and are saved with each land/owner row.",
                    size=12, color="#475569",
                ),
                dataset_selector,
                ft.Row([
                    new_field,
                    ft.FilledButton("Add field", on_click=add_field),
                ], wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Text("Current custom fields", size=12,
                        weight=ft.FontWeight.W_600),
                field_list,
                message,
            ], width=620, spacing=10, scroll=ft.ScrollMode.AUTO),
            actions=[text_button("Close", on_click=lambda _: page.pop_dialog())],
        ))

    def _open_field_requirements_dialog() -> None:
        """Mark any built-in/custom field required or optional per dataset."""
        message = ft.Text("", size=11, color="#166534")
        columns: list[ft.Control] = []

        def toggle_requirement(
            dataset: str, field: str, label: str, checkbox: ft.Checkbox,
        ) -> None:
            try:
                set_field_requirement(
                    dataset, field, bool(checkbox.value), custom_fields[dataset]
                )
            except NaqshaError as exc:
                message.value = str(exc)
                message.color = "#B91C1C"
                page.update()
                return
            message.value = (
                f"'{label}' is now "
                f"{'required' if checkbox.value else 'optional'}."
            )
            message.color = "#166534"
            build_preview()

        for dataset, name in (("land", "Land Details"),
                              ("owner", "Owner Details")):
            labels = field_labels(dataset, custom_fields[dataset])
            checks: list[ft.Control] = []
            try:
                requirements = get_field_requirements(
                    dataset, custom_fields[dataset]
                )
            except NaqshaError as exc:
                requirements = {}
                message.value = str(exc)
                message.color = "#B91C1C"
            for field in fields_for_dataset(dataset, custom_fields[dataset]):
                label = labels.get(field, field)
                checkbox = ft.Checkbox(
                    label=f"{name} — Required: {label}",
                    value=bool(requirements.get(field, False)),
                )
                checkbox.on_change = (
                    lambda _e, dataset=dataset, field=field, label=label,
                    checkbox=checkbox:
                    toggle_requirement(dataset, field, label, checkbox)
                )
                checks.append(checkbox)
            columns.append(ft.Column([
                ft.Text(name, size=13, weight=ft.FontWeight.W_600),
                ft.Column(checks, spacing=6, scroll=ft.ScrollMode.AUTO),
            ], expand=True))

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Field requirements"),
            content=ft.Column([
                ft.Text(
                    "A required blank field gets a preview warning, but does "
                    "not stop saving. Khewat No. is the grouping key and is "
                    "still required before a khewat can be saved.",
                    size=12, color="#475569",
                ),
                ft.Row(columns, spacing=16),
                message,
            ], width=720, height=_TABLE_DIALOG_HEIGHT,
                spacing=10, scroll=ft.ScrollMode.AUTO),
            actions=[text_button("Close", on_click=lambda _: page.pop_dialog())],
        ))

    def _custom_table_values(
        dataset: str, rows: list[dict[str, Any]],
    ) -> tuple[list[str], list[list[str]]]:
        """Return custom headers and aligned values for preview/view tables."""
        definitions = custom_fields[dataset]
        return (
            [definition["label"] for definition in definitions],
            [
                [str((row.get("custom_values") or {}).get(
                    definition["key"], ""
                )) for definition in definitions]
                for row in rows
            ],
        )

    def _record_custom_table_values(
        dataset: str, rows: list[dict[str, Any]],
    ) -> tuple[list[str], list[list[str]]]:
        """Keep saved custom values even when their definition was removed."""
        definitions = custom_fields[dataset]
        keys = [str(item["key"]) for item in definitions if item.get("key")]
        labels = {
            str(item["key"]): str(item.get("label") or item["key"])
            for item in definitions if item.get("key")
        }
        for row in rows:
            for key in (row.get("custom_values") or {}):
                key_text = str(key)
                if key_text and key_text not in keys:
                    keys.append(key_text)
        return (
            [labels.get(key, key) for key in keys],
            [
                [str((row.get("custom_values") or {}).get(key, ""))
                 for key in keys]
                for row in rows
            ],
        )

    def load_land_data(_=None):
        try:
            _load_dataset("land", land_paste.value or "")
        except NaqshaError as exc:
            land_load_status.value = f"NAQ-910 · {exc}"
            land_load_status.color = "#B91C1C"
            page.update()
            return
        except Exception as exc:
            land_load_status.value = (
                f"NAQ-911 · Could not read the land data: {exc}"
            )
            land_load_status.color = "#B91C1C"
            page.update()
            return
        state = datasets["land"]
        land_file_text.value = (
            f"Land file loaded: {state['file']} ({len(state['rows'])} rows)"
            if state["file"] else ""
        )
        land_load_status.value = (
            f"Land data loaded: {len(state['rows'])} row(s), "
            f"{len(state['headers'])} column(s). Check the mapping below."
        )
        land_load_status.color = "#166534"
        land_mapping_row.controls = [_render_mapping("land")]
        page.update()

    def load_land_file(_=None):
        async def run():
            # v0.2.40: picker failures used to escape run_task as a raw
            # traceback. Report them with a stable reference instead.
            try:
                picked = await _pick_file_bytes("Open the Land Details file")
            except Exception as exc:
                land_load_status.value = (
                    f"NAQ-912 · Could not choose the Land Details file: {exc}"
                )
                land_load_status.color = "#B91C1C"
                page.update()
                return
            if not picked:
                return
            file_bytes, filename = picked
            try:
                await _offer_sheet_choice("land", file_bytes, filename)
            except NaqshaError as exc:
                land_load_status.value = f"NAQ-913 · {exc}"
                land_load_status.color = "#B91C1C"
            except Exception as exc:
                land_load_status.value = (
                    f"NAQ-914 · Could not read the land file: {exc}"
                )
                land_load_status.color = "#B91C1C"
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(run)
        else:
            page.update()

    def load_owner_data(_=None):
        try:
            _load_dataset("owner", owner_paste.value or "")
        except NaqshaError as exc:
            owner_load_status.value = f"NAQ-915 · {exc}"
            owner_load_status.color = "#B91C1C"
            page.update()
            return
        except Exception as exc:
            owner_load_status.value = (
                f"NAQ-916 · Could not read the owner data: {exc}"
            )
            owner_load_status.color = "#B91C1C"
            page.update()
            return
        state = datasets["owner"]
        owner_file_text.value = (
            f"Owner file loaded: {state['file']} ({len(state['rows'])} rows)"
            if state["file"] else ""
        )
        owner_load_status.value = (
            f"Owner data loaded: {len(state['rows'])} row(s). "
            "Check the mapping below."
        )
        owner_load_status.color = "#166534"
        owner_mapping_row.controls = [_render_mapping("owner")]
        page.update()

    def load_owner_file(_=None):
        async def run():
            # v0.2.40: keep a persistent picker failure inside the task and
            # show a numbered status rather than leaking a traceback.
            try:
                picked = await _pick_file_bytes("Open the Owner Details file")
            except Exception as exc:
                owner_load_status.value = (
                    f"NAQ-917 · Could not choose the Owner Details file: {exc}"
                )
                owner_load_status.color = "#B91C1C"
                page.update()
                return
            if not picked:
                return
            file_bytes, filename = picked
            try:
                await _offer_sheet_choice("owner", file_bytes, filename)
            except NaqshaError as exc:
                owner_load_status.value = f"NAQ-918 · {exc}"
                owner_load_status.color = "#B91C1C"
            except Exception as exc:
                owner_load_status.value = (
                    f"NAQ-919 · Could not read the owner file: {exc}"
                )
                owner_load_status.color = "#B91C1C"
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(run)
        else:
            page.update()

    # ------------------------------------------------------------------
    # Preview: per-khewat totals, checkage, corrected shares
    # ------------------------------------------------------------------
    unmatched_khewat_field = ft.TextField(
        label="Unmatched owners belong to Khewat No. (optional)",
    )
    blank_khewat_field = ft.TextField(
        label="Khewat No. for blank rows (both datasets)",
        hint_text="Fills only blank Khewat cells; existing numbers are kept",
    )

    def apply_blank_khewat(_=None) -> None:
        """Fill blank Khewat cells at any stage and rebuild the preview."""
        value = str(blank_khewat_field.value or "").strip()
        for dataset in ("land", "owner"):
            if not datasets.get(dataset):
                continue
            if value:
                datasets[dataset]["blank_fallbacks"] = {"khewat_no": value}
            else:
                datasets[dataset].pop("blank_fallbacks", None)
        build_preview()

    apply_blank_khewat_button = ft.OutlinedButton(
        "Apply to blank rows", on_click=apply_blank_khewat,
    )

    # v0.2.53: start new previews from the units/sources saved in Settings.
    # "Apply & save rounding" still controls rounding separately.
    preview_defaults = get_naqsha_preview_defaults()
    show_totals_unit = bool(preview_defaults["show_totals_unit"])
    page_direction = preview_defaults["direction"]
    page_rtl = page_direction == "rtl"
    header_templates = get_naqsha_header_templates()

    def _unit_dropdown(label: str, value: str = "marla") -> ft.Dropdown:
        return ft.Dropdown(
            label=label,
            value=value,
            options=[
                ft.dropdown.Option(key, AREA_UNIT_LABELS[key])
                for key in AREA_UNITS
            ],
        )

    totals_unit_dropdown = _unit_dropdown(
        "Totals unit (both tables)", preview_defaults["totals_unit"]
    )
    share_unit_dropdown = _unit_dropdown(
        "Corrected share unit", preview_defaults["share_unit"]
    )
    numerator_source_dropdown = ft.Dropdown(
        label="Share numerator",
        value=preview_defaults["numerator_source"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in NUMERATOR_SOURCE_LABELS.items()
        ],
    )
    denominator_source_dropdown = ft.Dropdown(
        label="Share denominator",
        value=preview_defaults["denominator_source"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in DENOMINATOR_SOURCE_LABELS.items()
        ],
    )
    manual_numerator_field = ft.TextField(
        label="Manual numerator (selected unit)",
        hint_text="e.g. 100 or 10k5m",
    )
    manual_denominator_field = ft.TextField(
        label="Manual denominator (selected unit)",
        hint_text="e.g. 501 or 25-0-0",
    )
    apply_share_options_button = ft.OutlinedButton("Apply share options")
    preview_options_note = ft.Text(
        "Totals and both sides of the corrected share use the selected unit. "
        "A plain manual number means that unit; explicit forms such as 10k5m "
        "are also accepted.",
        size=11, color="#64748B",
    )

    # v0.2.49: rounding is opt-in. Scope, precision mode, method, and decimal
    # places are all visible so the user can choose the result that suits the
    # current khewat. Identifiers are never rounded; only Raqba/share/totals.
    saved_rounding = get_rounding_options()
    rounding_scope_dropdown = ft.Dropdown(
        label="Rounding scope",
        value=saved_rounding["scope"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in ROUNDING_SCOPE_LABELS.items()
        ],
    )
    rounding_precision_dropdown = ft.Dropdown(
        label="Rounding precision",
        value=saved_rounding["precision_mode"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in PRECISION_MODE_LABELS.items()
        ],
    )
    rounding_method_dropdown = ft.Dropdown(
        label="Rounding method",
        value=saved_rounding["method"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in ROUNDING_METHOD_LABELS.items()
        ],
    )
    rounding_decimals_dropdown = ft.Dropdown(
        label="Decimal places",
        value=str(saved_rounding["decimals"]),
        options=[
            ft.dropdown.Option(str(value), str(value))
            for value in range(0, 7)
        ],
    )
    rounding_column_controls: dict[str, dict[str, ft.Dropdown]] = {}
    rounding_column_rows: list[ft.Control] = []
    for column, column_label in ROUNDING_COLUMNS.items():
        column_settings = saved_rounding["columns"].get(
            column, {"method": saved_rounding["method"],
                     "decimals": saved_rounding["decimals"]},
        )
        method_control = ft.Dropdown(
            label=f"{column_label} method",
            value=column_settings["method"],
            options=[
                ft.dropdown.Option(key, text)
                for key, text in ROUNDING_METHOD_LABELS.items()
            ],
        )
        decimals_control = ft.Dropdown(
            label=f"{column_label} decimals",
            value=str(column_settings["decimals"]),
            options=[
                ft.dropdown.Option(str(value), str(value))
                for value in range(0, 7)
            ],
        )
        rounding_column_controls[column] = {
            "method": method_control, "decimals": decimals_control,
        }
        rounding_column_rows.append(ft.ResponsiveRow(
            [
                ft.Container(ft.Text(column_label, size=11),
                             col={"xs": 12, "sm": 4, "md": 4}),
                ft.Container(method_control,
                             col={"xs": 12, "sm": 4, "md": 4}),
                ft.Container(decimals_control,
                             col={"xs": 12, "sm": 4, "md": 4}),
            ],
            run_spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ))
    rounding_column_container = ft.Column(
        rounding_column_rows, spacing=6, visible=False,
    )
    apply_rounding_button = ft.OutlinedButton("Apply & save rounding")
    rounding_note = ft.Text("", size=11, color="#64748B")
    rounding_warning = ft.Text("", size=11, color="#B91C1C", selectable=True)
    rounding_save_warning = ""
    rounding_precision_state = {"last": saved_rounding["precision_mode"]}
    preview_column = ft.Column(spacing=10, rtl=page_rtl)
    layout_dropdown = ft.Dropdown(
        label="Naqsha layout",
        value=DEFAULT_NAQSHA_LAYOUT,
        options=[
            ft.dropdown.Option(key, label)
            for key, label in NAQSHA_LAYOUTS.items()
        ],
    )

    def _rounding_decimals(control: ft.Dropdown) -> int:
        try:
            return max(0, min(6, int(control.value or 2)))
        except (TypeError, ValueError):
            return 2

    def _current_rounding_options() -> dict[str, Any]:
        columns = {
            column: {
                "method": controls["method"].value or "none",
                "decimals": _rounding_decimals(controls["decimals"]),
            }
            for column, controls in rounding_column_controls.items()
        }
        return normalize_rounding_options({
            "scope": rounding_scope_dropdown.value or "display_checkage",
            "precision_mode": (
                rounding_precision_dropdown.value or "global"
            ),
            "method": rounding_method_dropdown.value or "none",
            "decimals": _rounding_decimals(rounding_decimals_dropdown),
            "columns": columns,
        })

    def refresh_rounding_visibility() -> None:
        mode = rounding_precision_dropdown.value or "global"
        previous_mode = rounding_precision_state["last"]
        if mode == "per_column" and previous_mode != "per_column":
            # Start per-column controls from the currently visible global
            # choice instead of silently dropping back to "No rounding".
            source_method = rounding_method_dropdown.value or "none"
            source_decimals = (
                _rounding_decimals(rounding_decimals_dropdown)
                if previous_mode == "global" else 2
            )
            for controls in rounding_column_controls.values():
                if (controls["method"].value or "none") == "none":
                    controls["method"].value = source_method
                    controls["decimals"].value = str(source_decimals)
        rounding_precision_state["last"] = mode
        rounding_method_dropdown.visible = mode != "per_column"
        rounding_decimals_dropdown.visible = mode == "global"
        rounding_column_container.visible = mode == "per_column"
        scope = rounding_scope_dropdown.value or "display_checkage"
        notes = {
            "display_checkage": (
                "Display and checkage use the selected rounding. Saved "
                "Raqba values keep their exact source areas."
            ),
            "stored_values": (
                "Parsed Raqba values are rounded before totals and before "
                "they are saved with the khewat."
            ),
            "display_only": (
                "Only the display is rounded. Checkage still compares exact "
                "areas, so the warning may remain."
            ),
        }
        decimals_note = (
            "Decimal places apply in the displayed unit; checkage is in marla."
            if mode != "per_column"
            else "Each area column uses its own method and decimal places."
        )
        totals_note = ""
        if mode == "per_column":
            totals_method = (
                rounding_column_controls["totals"]["method"].value or "none"
            )
            land_method = (
                rounding_column_controls["land_area"]["method"].value or "none"
            )
            owner_method = (
                rounding_column_controls["owner_area"]["method"].value or "none"
            )
            land_decimals = _rounding_decimals(
                rounding_column_controls["land_area"]["decimals"]
            )
            owner_decimals = _rounding_decimals(
                rounding_column_controls["owner_area"]["decimals"]
            )
            if totals_method == "none":
                if (
                    land_method != "none"
                    and land_method == owner_method
                    and land_decimals == owner_decimals
                ):
                    method_label = ROUNDING_METHOD_LABELS.get(
                        land_method, land_method
                    )
                    totals_note = (
                        " Totals/checkage inherits the matching Raqba rounding "
                        f"({method_label}, {land_decimals} decimals); set a "
                        "totals method to override it."
                    )
                else:
                    totals_note = (
                        " Totals/checkage stays exact. Set its method, or "
                        "round both Raqba columns the same way, to clear tiny "
                        "differences."
                    )
        rounding_note.value = (
            f"{notes.get(scope, '')} {decimals_note}{totals_note} "
            "Khewat, Khatoni, Square and Killa numbers are never rounded."
        )

    def _rounding_changed(_=None) -> None:
        refresh_rounding_visibility()
        build_preview()

    def _render_issues(issues: list[dict[str, Any]]) -> ft.Control:
        """Show issue -> fix guidance; never hide a partial preview."""
        palette = {
            "error": ("#B91C1C", "#FEF2F2", "Problem"),
            "warning": ("#B45309", "#FFFBEB", "Warning"),
            "info": ("#1D4ED8", "#EFF6FF", "Note"),
        }

        def issue_text(issue: dict[str, Any]) -> str:
            _color, _background, label = palette.get(
                issue.get("severity", "info"), palette["info"]
            )
            number = str(issue.get("number") or "")
            heading = f"{number} · {label}" if number else label
            return (
                f"{heading}: {issue.get('message', '')}\n"
                f"Fix: {issue.get('fix', '')}"
            )

        if not issues:
            return ft.Container(
                ft.Text(
                    "No preview issues found. Review the totals before saving.",
                    size=11, color="#166534", selectable=True,
                ),
                padding=8, bgcolor="#F0FDF4",
                border=ft.Border.all(1, "#BBF7D0"), border_radius=6,
            )
        controls: list[ft.Control] = [
            ft.Row([
                ft.Text("Preview issues and fixes", size=12,
                        weight=ft.FontWeight.BOLD, color="#1E293B"),
                text_button(
                    "Copy all issues",
                    on_click=lambda _: _copy_text(
                        "\n\n".join(issue_text(issue) for issue in issues),
                        "All issues", status,
                    ),
                ),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ]
        for issue in issues:
            color, background, label = palette.get(
                issue.get("severity", "info"), palette["info"]
            )
            number = str(issue.get("number") or "")
            heading = f"{number} · {label}" if number else label
            controls.append(ft.Container(
                ft.Column([
                    ft.Text(
                        f"{heading}: {issue.get('message', '')}",
                        size=11, weight=ft.FontWeight.BOLD, color=color,
                        selectable=True,
                    ),
                    ft.Text(
                        f"Fix: {issue.get('fix', '')}",
                        size=11, color="#475569", selectable=True,
                    ),
                    text_button(
                        "Copy this issue",
                        on_click=lambda _, issue=issue: _copy_text(
                            issue_text(issue), f"issue {number}", status
                        ),
                    ),
                ], spacing=2),
                padding=8, bgcolor=background,
                border=ft.Border.all(1, color), border_radius=6,
            ))
        return ft.Column(controls, spacing=6)

    def refresh_share_option_visibility() -> None:
        """Show manual inputs only for the sources that use them."""
        manual_numerator_field.visible = (
            (numerator_source_dropdown.value or "owner_area") == "manual"
        )
        manual_denominator_field.visible = (
            (denominator_source_dropdown.value or "land_total") == "manual"
        )

    def build_preview(_=None):
        nonlocal preview_groups, preview_issues
        refresh_share_option_visibility()
        refresh_rounding_visibility()
        rounding_options = _current_rounding_options()
        land_requirements = get_field_requirements(
            "land", custom_fields["land"]
        )
        owner_requirements = get_field_requirements(
            "owner", custom_fields["owner"]
        )
        # Clear the previous preview first: a failed re-build must never leave
        # an old table that looks like the result of the latest mapping.
        preview_groups = []
        preview_issues = []
        preview_column.controls = [
            ft.Text("Building preview…", size=12, color="#64748B")
        ]
        save_section.visible = False
        if not datasets["land"]:
            status.value = "Load the Land Details (Dataset A) first."
            preview_issues = number_preview_issues([{
                "number": "NAQ-001",
                "severity": "error",
                "message": "Land Details have not been loaded.",
                "fix": "Paste or load Dataset A, confirm its sheet, then "
                       "build the preview again.",
            }])
            preview_column.controls = [_render_issues(preview_issues)]
            page.update()
            return
        correction_warnings: list[str] = []
        effective_owner_mapping: dict[str, int | None] | None = None
        effective_owner_rows: list[list[Any]] = []
        try:
            effective_land = _effective_dataset("land")
            correction_warnings.extend(effective_land["warnings"])
            land_rows = build_land_rows(
                effective_land["headers"], effective_land["rows"],
                effective_land["mapping"],
                required_fields=land_requirements,
            )
            owner_rows: list[dict[str, Any]] = []
            if datasets["owner"]:
                effective_owner = _effective_dataset("owner")
                effective_owner_mapping = effective_owner["mapping"]
                effective_owner_rows = effective_owner["rows"]
                correction_warnings.extend(effective_owner["warnings"])
                owner_rows = build_owner_rows(
                    effective_owner["headers"], effective_owner["rows"],
                    effective_owner["mapping"],
                )
            preview_groups = build_naqsha_preview(
                land_rows, owner_rows,
                unmatched_owner_khewat=unmatched_khewat_field.value or "",
                share_unit=share_unit_dropdown.value or "marla",
                numerator_source=(
                    numerator_source_dropdown.value or "owner_area"
                ),
                denominator_source=(
                    denominator_source_dropdown.value or "land_total"
                ),
                manual_numerator=manual_numerator_field.value or "",
                manual_denominator=manual_denominator_field.value or "",
                selected_land_rows=selected_land_rows,
                rounding=rounding_options,
            )
            issues = diagnose_naqsha_preview(
                land_rows, owner_rows, preview_groups,
                owner_dataset_loaded=bool(datasets["owner"]),
                owner_mapping=effective_owner_mapping,
                unmatched_owner_khewat=unmatched_khewat_field.value or "",
                owner_source_rows=effective_owner_rows,
                rounding=rounding_options,
                land_required_fields=land_requirements,
                owner_required_fields=owner_requirements,
            )
        except NaqshaError as exc:
            status.value = str(exc)
            preview_issues = number_preview_issues([{
                "number": "NAQ-900",
                "severity": "error", "message": str(exc),
                "fix": "Check the mapping and any filled values, then build "
                       "the preview again.",
            }])
            preview_column.controls = [_render_issues(preview_issues)]
            page.update()
            return
        except Exception as exc:
            status.value = f"Preview failed: {exc}"
            preview_issues = number_preview_issues([{
                "number": "NAQ-901",
                "severity": "error", "message": f"Preview failed: {exc}",
                "fix": "Check the loaded data and mapping, then build the "
                       "preview again.",
            }])
            preview_column.controls = [_render_issues(preview_issues)]
            page.update()
            return
        preview_issues = issues
        render_preview()
        save_section.visible = True
        status.value = (
            f"Preview ready: {len(preview_groups)} khewat(s), "
            f"{len(issues)} issue(s). Review the tables and checkage below, "
            "then save under a location."
        )
        if correction_warnings:
            status.value += " Corrections: " + " ".join(correction_warnings)
        rounding_warning.value = rounding_save_warning
        if rounding_save_warning:
            status.value += " " + rounding_save_warning
        page.update()

    def _share_options_changed(_=None) -> None:
        refresh_share_option_visibility()
        build_preview()

    def apply_rounding_options(_=None) -> None:
        nonlocal rounding_save_warning
        try:
            save_rounding_options(_current_rounding_options())
            rounding_save_warning = ""
        except Exception as exc:
            rounding_save_warning = (
                "Rounding is applied to this preview, but the preference "
                f"could not be saved: {exc}"
            )
        build_preview()

    totals_unit_dropdown.on_change = lambda _event: build_preview()
    share_unit_dropdown.on_change = lambda _event: _share_options_changed()
    numerator_source_dropdown.on_change = (
        lambda _event: _share_options_changed()
    )
    denominator_source_dropdown.on_change = (
        lambda _event: _share_options_changed()
    )
    apply_share_options_button.on_click = build_preview
    for rounding_control in (
        rounding_scope_dropdown, rounding_precision_dropdown,
        rounding_method_dropdown, rounding_decimals_dropdown,
        *[
            control
            for controls in rounding_column_controls.values()
            for control in controls.values()
        ],
    ):
        rounding_control.on_change = _rounding_changed
    apply_rounding_button.on_click = apply_rounding_options
    refresh_share_option_visibility()
    refresh_rounding_visibility()

    def _render_group(
        group: dict[str, Any], issues: list[dict[str, Any]] | None = None,
    ) -> ft.Control:
        totals_unit = totals_unit_dropdown.value or "marla"
        rounding_options = _current_rounding_options()
        denominator_source = (
            denominator_source_dropdown.value or "land_total"
        )
        use_selected_rows = denominator_source == "selected_land_rows"
        group_key = str(group["khewat_no"]).strip().casefold()
        selected_numbers = selected_land_rows.get(group_key, set())
        selected_indices = {
            index for index, row in enumerate(group["land_rows"])
            if row.get("row_number") in selected_numbers
        }

        def toggle_land_row(index: int, checked: bool) -> None:
            row = group["land_rows"][index]
            row_number = row.get("row_number")
            if row_number is None:
                return
            numbers = selected_land_rows.setdefault(group_key, set())
            if checked:
                numbers.add(row_number)
            else:
                numbers.discard(row_number)

        checkage_color = {
            "valid": "#166534", "mismatch": "#B91C1C",
        }.get(group["checkage_status"], "#B45309")
        checkage_text = (
            f"Checkage: {group['checkage_ratio']} ({group['checkage_status']})"
            if group["checkage_ratio"]
            else f"Checkage: {group['checkage_status']}"
        )
        land_custom_headers, land_custom_cells = _custom_table_values(
            "land", group["land_rows"]
        )
        land_headers = (
            ["Khewat", "Khatoni", "Square", "Killa", "Qism Arazi", "Area"]
            + land_custom_headers + ["Status"]
        )
        land_total_row = (
            ["TOTAL", "", "", "", "",
             format_area_in_unit(
                 group["land_total_marla"], totals_unit,
                 with_unit=show_totals_unit,
                 rounding=rounding_options, column="totals",
             )]
            + [""] * len(land_custom_headers) + [""]
        )
        land_table = _data_table(
            land_headers,
            [[row["khewat_no"], row["khatoni_no"], row["square_no"],
              row["killa_no"], row["land_type"],
              format_row_area_in_unit(
                  row, totals_unit, rounding=rounding_options,
                  column="land_area",
              )]
             + cells + [_row_status(row, "land", issues)]
             for row, cells in zip(group["land_rows"], land_custom_cells)],
            selection_column=use_selected_rows,
            selected_indices=selected_indices,
            on_selection=toggle_land_row,
            total_row=land_total_row,
            rtl=page_rtl,
        )
        owner_custom_headers, owner_custom_cells = _custom_table_values(
            "owner", group["owner_rows"]
        )
        owner_headers = (
            ["Owner", "Relation", "Parent", "Qaum", "Hissa", "Raqba",
             "Corrected share"] + owner_custom_headers + ["Status"]
        )
        owner_total_row = (
            ["TOTAL", "", "", "", "",
             format_area_in_unit(
                 group["owner_total_marla"], totals_unit,
                 with_unit=show_totals_unit,
                 rounding=rounding_options, column="totals",
             ),
             ""]
            + [""] * len(owner_custom_headers) + [""]
        )
        owner_table = _data_table(
            owner_headers,
            [[row["owner_name"] or row["owner_name_raw"], row["relation"],
              row["parent_name"], row["caste"], row["share_text"],
              format_row_area_in_unit(
                  row, totals_unit, rounding=rounding_options,
                  column="owner_area",
              ),
              row["share_text_corrected"] or "—"]
             + cells + [_row_status(row, "owner", issues)]
             for row, cells in zip(group["owner_rows"], owner_custom_cells)],
            total_row=owner_total_row,
            rtl=page_rtl,
        ) if group["owner_rows"] else ft.Text(
            "No owner rows were loaded for this khewat.", size=12,
            color="#64748B", rtl=page_rtl,
        )
        return ft.Container(
            ft.Column([
                ft.Text(
                    f"Khewat {group['khewat_no']}", size=13,
                    weight=ft.FontWeight.BOLD, color="#1E293B",
                ),
                ft.Text(
                    f"Land rows: {len(group['land_rows'])} · "
                    f"Total land area: " + format_area_in_unit(
                        group["land_total_marla"], totals_unit,
                        with_unit=show_totals_unit,
                        rounding=rounding_options, column="totals",
                    ) + f" · Owners: {len(group['owner_rows'])} · "
                    f"Total owner area: " + format_area_in_unit(
                        group["owner_total_marla"], totals_unit,
                        with_unit=show_totals_unit,
                        rounding=rounding_options, column="totals",
                    ),
                    size=11, color="#64748B",
                ),
                ft.Text(checkage_text, size=12, weight=ft.FontWeight.BOLD,
                        color=checkage_color),
                *([
                    ft.Text(
                        "Land total and owner total differ — check which "
                        "dataset row is wrong before saving.", size=11,
                        color="#B91C1C",
                    )
                ] if group["checkage_status"] == "mismatch" else []),
                *([ft.Column(
                    [ft.Text(problem, size=11, color="#B91C1C")
                     for problem in group["problems"]], spacing=2,
                )] if group["problems"] else []),
                ft.Text("Land Details (Dataset A)", size=12,
                        weight=ft.FontWeight.BOLD, color="#1E293B"),
                land_table,
                # A real gap/divider stops the two source tables from looking
                # like one continuous sheet in the preview.
                ft.Divider(height=18, color="#CBD5E1", thickness=1),
                ft.Text("Owner Details (Dataset B)", size=12,
                        weight=ft.FontWeight.BOLD, color="#1E293B"),
                owner_table,
            ], spacing=6),
            padding=10,
            bgcolor="#F8FAFC",
            border=ft.Border.all(1, "#E2E8F0"),
            border_radius=8,
            rtl=page_rtl,
        )

    # ------------------------------------------------------------------
    # NAQ-2 layout selection and PDF/print output
    # ------------------------------------------------------------------
    def _preview_location() -> dict[str, Any]:
        return {
            "province": province_field.value,
            "district": district_field.value,
            "tehsil": tehsil_field.value,
            "qanoongoi": qanoongoi_field.value,
            "mauza": mauza_field.value,
        }

    def _document_for_preview() -> dict[str, Any]:
        return build_naqsha_layout_document(
            preview_groups,
            location=_preview_location(),
            source_note=source_note_field.value or "",
            totals_unit=totals_unit_dropdown.value or "marla",
            show_totals_unit=show_totals_unit,
            rounding=_current_rounding_options(),
            custom_fields=custom_fields,
            layout=layout_dropdown.value or DEFAULT_NAQSHA_LAYOUT,
            direction=page_direction,
            header_templates=header_templates,
        )

    def _document_for_record(
        record: dict[str, Any], layout: str,
    ) -> dict[str, Any]:
        return build_naqsha_layout_document(
            [summarize_naqsha_record(record)],
            location=record,
            source_note=record.get("source_note") or "",
            totals_unit=preview_defaults["totals_unit"],
            show_totals_unit=bool(preview_defaults["show_totals_unit"]),
            rounding=record.get("rounding") or None,
            custom_fields={
                "land": get_custom_fields("land"),
                "owner": get_custom_fields("owner"),
            },
            layout=layout,
            direction=page_direction,
            header_templates=header_templates,
        )

    def _render_sheet_group(
        group: dict[str, Any], *, direction: str | None = None,
    ) -> ft.Control:
        rtl = (direction or page_direction) == "rtl"
        land_headers = list(group.get("land_headers") or [])
        land_total_row = [""] * len(land_headers)
        if land_total_row:
            land_total_row[0] = "TOTAL"
        if "Area" in land_headers:
            land_total_row[land_headers.index("Area")] = (
                group.get("land_total_text") or ""
            )
        land_table = _data_table(
            land_headers,
            list(group.get("land_rows") or []),
            total_row=land_total_row,
            header_rows=group.get("land_header_rows") or None,
            rtl=rtl,
        )

        owner_headers = list(group.get("owner_headers") or [])
        owner_rows = list(group.get("owner_rows") or [])
        if owner_rows:
            owner_total_row = [""] * len(owner_headers)
            if owner_total_row:
                owner_total_row[0] = "TOTAL"
            if "Raqba" in owner_headers:
                owner_total_row[owner_headers.index("Raqba")] = (
                    group.get("owner_total_text") or ""
                )
            owner_table: ft.Control = _data_table(
                owner_headers, owner_rows, total_row=owner_total_row,
                header_rows=group.get("owner_header_rows") or None,
                rtl=rtl,
            )
        else:
            owner_table = ft.Text(
                "No owner rows were loaded for this khewat.", size=12,
                color="#64748B", rtl=rtl,
            )
        checkage_color = {
            "valid": "#166534", "mismatch": "#B91C1C",
        }.get(group.get("checkage_status"), "#B45309")
        return ft.Container(
            ft.Column([
                ft.Text(
                    f"Khewat {group.get('khewat_no') or '—'}",
                    size=13, weight=ft.FontWeight.BOLD, color="#1E293B",
                    rtl=rtl,
                ),
                ft.Text(
                    f"Land rows: {len(group.get('land_rows') or [])} · "
                    f"Total land area: {group.get('land_total_text') or '—'} · "
                    f"Owners: {len(owner_rows)} · Total owner area: "
                    f"{group.get('owner_total_text') or '—'}",
                    size=11, color="#64748B", rtl=rtl,
                ),
                ft.Text(
                    f"Checkage: {group.get('checkage_text') or '—'}",
                    size=12, weight=ft.FontWeight.BOLD,
                    color=checkage_color, rtl=rtl,
                ),
                *([
                    ft.Column(
                        [ft.Text(problem, size=11, color="#B91C1C", rtl=rtl)
                         for problem in group.get("problems") or []],
                        spacing=2,
                    )
                ] if group.get("problems") else []),
                *([
                    ft.Column(
                        [ft.Text(warning, size=11, color="#B45309", rtl=rtl)
                         for warning in (
                             list(group.get("land_header_warnings") or [])
                             + list(group.get("owner_header_warnings") or [])
                         )],
                        spacing=2,
                    )
                ] if (
                    group.get("land_header_warnings")
                    or group.get("owner_header_warnings")
                ) else []),
                ft.Text("Land Details (Dataset A)", size=12,
                        weight=ft.FontWeight.BOLD, color="#1E293B", rtl=rtl),
                land_table,
                ft.Divider(height=18, color="#CBD5E1", thickness=1),
                ft.Text("Owner Details (Dataset B)", size=12,
                        weight=ft.FontWeight.BOLD, color="#1E293B", rtl=rtl),
                owner_table,
            ], spacing=6, rtl=rtl),
            padding=10,
            bgcolor="#FFFFFF",
            border=ft.Border.all(1, "#E2E8F0"),
            border_radius=8,
            rtl=rtl,
        )

    def render_preview() -> None:
        if not preview_groups:
            return
        if normalize_naqsha_layout(layout_dropdown.value) == "sheet":
            document = _document_for_preview()
            direction = document.get("direction") or page_direction
            sheet_rtl = direction == "rtl"
            header: list[ft.Control] = []
            if document.get("location_text"):
                header.append(ft.Text(
                    document["location_text"], size=12,
                    weight=ft.FontWeight.BOLD, color="#334155",
                    rtl=sheet_rtl,
                ))
            if document.get("source_note"):
                header.append(ft.Text(
                    f"Source: {document['source_note']}",
                    size=11, color="#64748B", rtl=sheet_rtl,
                ))
            preview_column.controls = [
                _render_issues(preview_issues),
                *header,
                ft.Text(
                    "Naqsha sheet — values are shown exactly as imported. "
                    "This is an application layout, not an official Alif form.",
                    size=11, color="#64748B", rtl=sheet_rtl,
                ),
                *[
                    _render_sheet_group(group, direction=direction)
                    for group in document.get("groups") or []
                ],
            ]
        else:
            preview_column.controls = [
                _render_issues(preview_issues),
                *[
                    _render_group(group, preview_issues)
                    for group in preview_groups
                ],
            ]

    def _layout_changed(_=None) -> None:
        render_preview()
        page.update()

    layout_dropdown.on_change = _layout_changed

    async def save_preview_pdf(_=None) -> None:
        if not preview_groups:
            status.value = "Build the preview before saving a Naqsha PDF."
            page.update()
            return
        try:
            document = _document_for_preview()
            payload = await asyncio.to_thread(build_naqsha_pdf, document)
            filename = naqsha_pdf_filename(document)
            destination = await _save_pdf_payload(payload, filename)
        except Exception as exc:
            status.value = _format_ui_error('NAQ-950', 'create the Naqsha PDF', exc)
            page.update()
            return
        status.value = (
            f"Naqsha PDF saved to {destination}."
            if destination else "Naqsha PDF save cancelled."
        )
        page.update()

    async def print_preview_pdf(_=None) -> None:
        if not preview_groups:
            status.value = "Build the preview before printing Naqsha data."
            page.update()
            return
        try:
            document = _document_for_preview()
            payload = await asyncio.to_thread(build_naqsha_pdf, document)
            await asyncio.to_thread(
                print_naqsha_pdf, payload, "naqsha_preview",
            )
        except Exception as exc:
            status.value = f"Could not print the Naqsha PDF: {exc}"
            page.update()
            return
        status.value = "Naqsha PDF sent to the Windows default printer."
        page.update()

    async def save_preview_excel(_=None) -> None:
        if not preview_groups:
            status.value = "Build the preview before saving a Naqsha Excel file."
            page.update()
            return
        try:
            location = _preview_location()
            sources = {
                dataset: {
                    "file": datasets[dataset].get("file") or "",
                    "sheet": datasets[dataset].get("sheet") or "",
                }
                for dataset in ("land", "owner")
            }
            payload = await asyncio.to_thread(
                build_naqsha_preview_excel,
                preview_groups,
                location=location,
                source_note=source_note_field.value or "",
                custom_fields=custom_fields,
                issues=preview_issues,
                totals_unit=totals_unit_dropdown.value or "marla",
                show_totals_unit=show_totals_unit,
                rounding=_current_rounding_options(),
                sources=sources,
            )
            khewat_no = (
                str(preview_groups[0].get("khewat_no") or "")
                if len(preview_groups) == 1 else ""
            )
            filename = naqsha_excel_filename(
                location, khewat_no=khewat_no,
            )
            destination = await _save_export_payload(
                payload, filename, kind="Excel",
            )
        except Exception as exc:
            status.value = _format_ui_error('NAQ-951', 'create the Naqsha Excel file', exc)
            page.update()
            return
        status.value = (
            f"Naqsha Excel saved to {destination}."
            if destination else "Naqsha Excel save cancelled."
        )
        page.update()

    # ------------------------------------------------------------------
    # Save under the hierarchy
    # ------------------------------------------------------------------
    province_field = ft.TextField(label="Province (optional)")
    district_field = ft.TextField(label="District")
    tehsil_field = ft.TextField(label="Tehsil")
    qanoongoi_field = ft.TextField(label="Qanoongoi")
    mauza_field = ft.TextField(label="Mauza")
    source_note_field = ft.TextField(
        label="Source note (optional)",
        hint_text="e.g. Punjab Zameen portal, 15-11-2026",
    )

    def refresh_context_suggestions() -> None:
        async def load():
            try:
                suggestions = await asyncio.to_thread(
                    list_naqsha_context_suggestions
                )
            except Exception:
                suggestions = {}
            for field, key in (
                (district_field, "district"), (tehsil_field, "tehsil"),
                (qanoongoi_field, "qanoongoi"), (mauza_field, "mauza"),
                (province_field, "province"),
            ):
                field.suggestions = [
                    ft.AutoCompleteSuggestion(key=value, value=value)
                    for value in suggestions.get(key, [])
                ]
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(load)

    def save_records(_=None):
        try:
            result = save_naqsha_records(
                {
                    "province": province_field.value,
                    "district": district_field.value,
                    "tehsil": tehsil_field.value,
                    "qanoongoi": qanoongoi_field.value,
                    "mauza": mauza_field.value,
                    "source_note": source_note_field.value,
                },
                preview_groups,
                rounding=_current_rounding_options(),
            )
        except NaqshaError as exc:
            status.value = str(exc)
            page.update()
            return
        except Exception as exc:
            status.value = f"Saving failed: {exc}"
            page.update()
            return
        status.value = (
            f"Saved: {result['records']} new khewat record(s), "
            f"{result['land_rows_added']} land row(s), "
            f"{result['owner_rows_added']} owner row(s) added, "
            f"{result['skipped']} duplicate row(s) skipped."
        )
        refresh_context_suggestions()
        refresh_saved_records()

    # ------------------------------------------------------------------
    # Saved records: search, view, delete
    # ------------------------------------------------------------------
    search_khewat = ft.TextField(label="Khewat No.")
    search_mauza = ft.TextField(label="Mauza")
    search_district = ft.TextField(label="District")
    search_tehsil = ft.TextField(label="Tehsil")
    search_qanoongoi = ft.TextField(label="Qanoongoi")
    saved_table = ft.Column(spacing=8)
    saved_records_state: dict[str, list[dict[str, Any]]] = {"records": []}

    def clear_saved_search(_=None):
        for field in (search_khewat, search_mauza, search_district,
                      search_tehsil, search_qanoongoi):
            field.value = ""
        refresh_saved_records()

    def refresh_saved_records(_=None):
        async def load():
            try:
                records = await asyncio.to_thread(
                    list_naqsha_records,
                    khewat_no=search_khewat.value or "",
                    mauza=search_mauza.value or "",
                    district=search_district.value or "",
                    tehsil=search_tehsil.value or "",
                    qanoongoi=search_qanoongoi.value or "",
                )
            except Exception as exc:
                status.value = f"Could not load the saved khewats: {exc}"
                page.update()
                return
            saved_records_state["records"] = list(records)
            saved_table.controls = [
                _render_saved_record(record) for record in records
            ] or [ft.Text(
                "No saved khewat matches. Import records above or clear "
                "the search.", size=12, color="#64748B",
            )]
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(load)

    def _render_saved_record(record: dict[str, Any]) -> ft.Control:
        summary = summarize_naqsha_record(record)
        return ft.Container(
            ft.Column([
                ft.Row([
                    ft.Text(
                        f"{record['mauza']} · Khewat {record['khewat_no']}"
                        + (f" · Khatoni {record['khatoni_no']}"
                           if record["khatoni_no"] else ""),
                        size=13, weight=ft.FontWeight.BOLD, color="#1E293B",
                        expand=True,
                    ),
                    ft.TextButton(
                        "Alif",
                        on_click=lambda _, r=record: alif_record(r),
                    ),
                    ft.TextButton(
                        "Bay",
                        on_click=lambda _, r=record: bay_record(r),
                    ),
                    ft.TextButton(
                        "Jeem",
                        on_click=lambda _, r=record: jeem_record(r),
                    ),
                    ft.TextButton(
                        "Reuse",
                        on_click=lambda _, r=record: reuse_record(r),
                    ),
                    ft.TextButton(
                        "History",
                        on_click=lambda _, r=record: show_history(r),
                    ),
                    ft.TextButton("View",
                                  on_click=lambda _, r=record: view_record(r)),
                    ft.TextButton(
                        "Delete",
                        on_click=lambda _, r=record: confirm_delete_record(r),
                    ),
                ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Text(
                    f"{record['district']} · {record['tehsil']} · "
                    f"{record['qanoongoi']} · Land rows: "
                    f"{len(record['land_rows'])} · Owners: "
                    f"{len(record['owner_rows'])} · Checkage: "
                    f"{summary['checkage_ratio'] or summary['checkage_status']}",
                    size=11, color="#64748B",
                ),
            ], spacing=2),
            padding=10,
            bgcolor="#FFFFFF",
            border=ft.Border.all(1, "#E2E8F0"),
            border_radius=8,
        )

    def _apply_saved_rounding(rounding: dict[str, Any] | None) -> None:
        """Apply a saved khewat's rounding snapshot to the rounding controls."""
        if not rounding:
            return
        try:
            options = normalize_rounding_options(rounding)
        except Exception:
            return
        rounding_scope_dropdown.value = options["scope"]
        rounding_precision_dropdown.value = options["precision_mode"]
        rounding_method_dropdown.value = options["method"]
        rounding_decimals_dropdown.value = str(options["decimals"])
        for column, controls in rounding_column_controls.items():
            settings = options["columns"].get(column) or {
                "method": options["method"],
                "decimals": options["decimals"],
            }
            controls["method"].value = settings["method"]
            controls["decimals"].value = str(settings["decimals"])
        rounding_precision_state["last"] = options["precision_mode"]
        refresh_rounding_visibility()

    def reuse_record(record: dict[str, Any]) -> None:
        """Load a saved khewat into the preview/save workflow (NAQ-5)."""
        nonlocal preview_groups, preview_issues
        try:
            fresh = get_naqsha_record(record["id"]) or record
        except Exception as exc:
            status.value = f"Could not reuse the saved khewat: {exc}"
            page.update()
            return
        for field, control in (
            ("province", province_field), ("district", district_field),
            ("tehsil", tehsil_field), ("qanoongoi", qanoongoi_field),
            ("mauza", mauza_field),
        ):
            control.value = str(fresh.get(field) or "")
        source_note_field.value = str(fresh.get("source_note") or "")
        _apply_saved_rounding(fresh.get("rounding") or {})
        preview_groups = [summarize_naqsha_record(fresh)]
        preview_issues = []
        selected_land_rows.clear()
        layout_dropdown.value = DEFAULT_NAQSHA_LAYOUT
        render_preview()
        save_section.visible = True
        status.value = (
            f"Khewat {fresh.get('khewat_no') or '—'} in "
            f"{fresh.get('mauza') or '—'} loaded into the preview. The saved "
            "record is unchanged until you click 'Save khewat records'."
        )
        status.color = "#166534"
        page.update()

    def show_history(record: dict[str, Any] | None = None) -> None:
        """Show the read-only save/delete audit trail (NAQ-5)."""
        title = (
            f"History — Khewat {record['khewat_no']} · {record['mauza']}"
            if record else "Naqsha saved-khewat history"
        )
        body = ft.Column(
            [ft.Text("Loading history…", size=12, color="#64748B")],
            spacing=6, scroll=ft.ScrollMode.AUTO,
        )

        def render(entries: list[dict[str, Any]]) -> None:
            if not entries:
                body.controls = [ft.Text(
                    "No history entries were recorded for this selection.",
                    size=12, color="#64748B",
                )]
                return
            controls: list[ft.Control] = [ft.Text(
                "Read-only audit trail. Restoring an old snapshot is not "
                "performed automatically.",
                size=11, color="#64748B",
            )]
            labels = {
                "created": "Saved", "updated": "Re-saved",
                "deleted": "Deleted",
            }
            for entry in entries:
                timestamp = str(entry.get("created_at") or "").replace(
                    "T", " ", 1,
                )[:19]
                action = labels.get(
                    str(entry.get("action")), str(entry.get("action") or "—"),
                )
                location = " · ".join(
                    part for part in (
                        str(entry.get("district") or ""),
                        str(entry.get("tehsil") or ""),
                        str(entry.get("qanoongoi") or ""),
                        str(entry.get("mauza") or ""),
                    ) if part
                )
                controls.append(ft.Container(
                    ft.Column([
                        ft.Text(
                            f"{action} · Khewat "
                            f"{entry.get('khewat_no') or '—'} · "
                            f"{timestamp or 'time not recorded'}",
                            size=12, weight=ft.FontWeight.BOLD,
                            color="#1E293B",
                        ),
                        ft.Text(
                            f"{location or 'Location not recorded'} · "
                            f"Land rows: {entry.get('land_rows', 0)} · "
                            f"Owners: {entry.get('owner_rows', 0)}",
                            size=11, color="#64748B",
                        ),
                    ], spacing=2),
                    padding=8, bgcolor="#FFFFFF",
                    border=ft.Border.all(1, "#E2E8F0"), border_radius=6,
                ))
            body.controls = controls

        async def load() -> None:
            try:
                entries = await asyncio.to_thread(
                    list_naqsha_record_history, record["id"],
                ) if record else await asyncio.to_thread(list_naqsha_history)
            except Exception as exc:
                body.controls = [ft.Text(
                    f"Could not load the history: {exc}",
                    size=12, color="#B91C1C",
                )]
                page.update()
                return
            render(entries)
            page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Container(body, width=620, height=420),
            actions=[ft.TextButton(
                "Close", on_click=lambda _: page.pop_dialog(),
            )],
        ))
        if hasattr(page, "run_task"):
            page.run_task(load)

    async def export_saved_excel(_=None) -> None:
        """Export the current saved-khewat search result to .xlsx (NAQ-4)."""
        records = list(saved_records_state["records"])
        if not records:
            status.value = (
                "No saved khewats to export. Search or save a khewat first."
            )
            page.update()
            return
        location = (
            records[0] if len(records) == 1 else {
                "district": search_district.value or "",
                "tehsil": search_tehsil.value or "",
                "qanoongoi": search_qanoongoi.value or "",
                "mauza": search_mauza.value or "",
            }
        )
        khewat_no = (
            str(records[0].get("khewat_no") or "")
            if len(records) == 1 else ""
        )
        try:
            payload = await asyncio.to_thread(
                build_naqsha_records_excel,
                records,
                custom_fields=custom_fields,
            )
            filename = naqsha_excel_filename(
                location, khewat_no=khewat_no, prefix="naqsha_saved",
            )
            destination = await _save_export_payload(
                payload, filename, kind="Excel",
            )
        except Exception as exc:
            status.value = f"Could not export the saved khewats: {exc}"
            page.update()
            return
        status.value = (
            f"Saved-khewat Excel exported to {destination}."
            if destination else "Saved-khewat Excel export cancelled."
        )
        page.update()

    def alif_record(record: dict[str, Any]):
        """View or create the frozen Alif snapshot for one saved khewat."""
        dialog_body = ft.Column(spacing=8)
        dialog_status = ft.Text("", size=11, color="#475569", selectable=True)
        snapshot_state: dict[str, Any] = {"value": None}

        def render_snapshot() -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_body.controls = [
                    ft.Text(
                        "No saved Alif document exists for this khewat yet.",
                        size=12, color="#64748B", rtl=page_rtl,
                    ),
                    ft.Text(
                        "Create it from the saved khewat to freeze the current "
                        "location, land rows, owner rows, custom values, and "
                        "rounding. Later khewat edits do not change it until "
                        "you refresh it here.",
                        size=11, color="#64748B", rtl=page_rtl,
                    ),
                ]
                return
            document = snapshot.get("document") or {}
            direction = document.get("direction") or page_direction
            rtl = normalize_naqsha_direction(direction) == "rtl"
            controls: list[ft.Control] = []
            if document.get("location_text"):
                controls.append(ft.Text(
                    document["location_text"], size=12,
                    weight=ft.FontWeight.BOLD, color="#334155", rtl=rtl,
                ))
            if document.get("source_note"):
                controls.append(ft.Text(
                    f"Source: {document['source_note']}", size=11,
                    color="#64748B", rtl=rtl,
                ))
            if document.get("disclaimer"):
                controls.append(ft.Text(
                    document["disclaimer"], size=11, color="#64748B",
                    rtl=rtl,
                ))
            controls.extend(
                _render_sheet_group(group, direction=direction)
                for group in document.get("groups") or []
            )
            controls.append(ft.Text(
                "Snapshot saved: "
                + (snapshot.get("updated_at")
                   or snapshot.get("created_at") or "—"),
                size=10, color="#94A3B8", rtl=rtl,
            ))
            dialog_body.controls = controls

        def load_snapshot() -> None:
            try:
                snapshot_state["value"] = get_alif_document(record["id"])
            except Exception as exc:
                snapshot_state["value"] = None
                dialog_status.value = (
                    f"Could not load the Alif document: {exc}"
                )
            render_snapshot()

        async def save_snapshot(_=None) -> None:
            existed = snapshot_state["value"] is not None
            try:
                snapshot = await asyncio.to_thread(
                    create_or_refresh_alif_document, record["id"],
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-952', 'create the Alif document', exc)
                page.update()
                return
            snapshot_state["value"] = snapshot
            render_snapshot()
            dialog_status.value = (
                "Alif document refreshed from the current saved khewat."
                if existed else
                "Alif document created from the current saved khewat."
            )
            page.update()

        async def save_alif_pdf(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Alif document first, then save its PDF."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(build_alif_pdf, document)
                destination = await _save_pdf_payload(
                    payload, alif_pdf_filename(document),
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-953', 'create the Alif PDF', exc)
                page.update()
                return
            dialog_status.value = (
                f"Alif PDF saved to {destination}."
                if destination else "Alif PDF save cancelled."
            )
            page.update()

        async def print_alif_document(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Alif document first, then print it."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(build_alif_pdf, document)
                await asyncio.to_thread(
                    print_alif_pdf, payload, "naqsha_alif",
                )
            except Exception as exc:
                dialog_status.value = f"Could not print the Alif PDF: {exc}"
                page.update()
                return
            dialog_status.value = (
                "Alif PDF sent to the Windows default printer."
            )
            page.update()

        load_snapshot()
        snapshot = snapshot_state["value"] or {}
        alif_direction = normalize_naqsha_direction(
            (snapshot.get("document") or {}).get("direction") or page_direction
        )
        alif_rtl = alif_direction == "rtl"
        dialog_body.rtl = alif_rtl
        dialog_status.rtl = alif_rtl
        page.show_dialog(ft.AlertDialog(
            modal=True,
            rtl=alif_rtl,
            title=ft.Text(
                f"Naqsha Alif — Khewat {record['khewat_no']} · "
                f"{record['mauza']}",
                rtl=alif_rtl,
            ),
            content=ft.Column([
                ft.Text(
                    f"{record['district']} · {record['tehsil']} · "
                    f"{record['qanoongoi']}"
                    + (f" · {record['province']}"
                       if record["province"] else ""),
                    size=11, color="#64748B", rtl=alif_rtl,
                ),
                dialog_body,
                dialog_status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO, rtl=alif_rtl),
            actions=[
                ft.TextButton("Close",
                              on_click=lambda _: page.pop_dialog()),
                ft.TextButton(
                    "Create / refresh from khewat",
                    on_click=save_snapshot,
                ),
                ft.TextButton("Save Alif PDF…", on_click=save_alif_pdf),
                ft.TextButton("Print Alif", on_click=print_alif_document),
            ],
        ))

    def bay_record(record: dict[str, Any]):
        """Enter possession and build the Bay working form for one khewat."""
        dialog_body = ft.Column(spacing=8)
        dialog_status = ft.Text("", size=11, color="#475569", selectable=True)
        settings_state: dict[str, Any] = {"value": get_bay_settings()}
        columns_state: dict[str, Any] = {"value": list_bay_custom_columns()}
        possessions_state: dict[str, Any] = {
            "value": list_bay_possessions(record["id"]),
        }
        snapshot_state: dict[str, Any] = {"value": None}
        drafts: dict[int, dict[str, Any]] = {}
        owner_by_id = {
            owner["id"]: owner for owner in record.get("owner_rows") or []
        }

        def _unit() -> str:
            """The selected on-screen entry unit for Bay areas."""
            return str(settings_state["value"].get("area_format") or "kmf")

        def _exact_area(value: Any) -> Decimal | None:
            """Read a hidden exact marla value without the area parser."""
            if value is None or value == "":
                return None
            try:
                return Decimal(str(value))
            except Exception:
                return None

        def _drafts_from_saved() -> None:
            drafts.clear()
            for owner in record.get("owner_rows") or []:
                saved = possessions_state["value"].get(owner["id"]) or {}
                same_as_ownership = possession_equals_ownership(saved, owner)
                if same_as_ownership:
                    exact = _exact_area(owner.get("area_marla"))
                    text = area_entry_text(exact, _unit())
                else:
                    exact = _exact_area(saved.get("possession_marla"))
                    text = (
                        area_entry_text(exact, _unit())
                        if exact is not None
                        else str(saved.get("possession_text") or "")
                    )
                drafts[owner["id"]] = {
                    "possession_text": text,
                    "possession_marla": exact,
                    "same_as_ownership": same_as_ownership,
                    "custom_values": {
                        str(key): str(value)
                        for key, value in (
                            saved.get("custom_values") or {}
                        ).items()
                    },
                }

        def _draft_possessions() -> tuple[
            dict[int, dict[str, Any]], list[str]
        ]:
            entries: dict[int, dict[str, Any]] = {}
            errors: list[str] = []
            for owner in record.get("owner_rows") or []:
                draft = drafts.get(owner["id"]) or {}
                if draft.get("same_as_ownership"):
                    area = _exact_area(owner.get("area_marla"))
                    text = area_entry_text(area, _unit())
                else:
                    text = str(draft.get("possession_text") or "").strip()
                    area = _exact_area(draft.get("possession_marla"))
                    if area is None and text:
                        try:
                            area = parse_area_marla(text)
                        except NaqshaError as exc:
                            errors.append(
                                f"{owner.get('owner_name') or 'Owner'}: {exc}"
                            )
                entries[owner["id"]] = {
                    "possession_text": text,
                    "possession_marla": area,
                    "custom_values": dict(
                        draft.get("custom_values") or {}
                    ),
                }
            return entries, errors

        def _set_possession(owner_row_id: int, value: str) -> None:
            draft = drafts.setdefault(owner_row_id, {})
            draft["possession_text"] = value
            text = str(value or "").strip()
            draft["possession_marla"] = None
            if text:
                try:
                    draft["possession_marla"] = parse_area_marla(text)
                except NaqshaError:
                    pass

        def _toggle_same_possession(
            owner_row_id: int, checked: bool,
        ) -> None:
            draft = drafts.setdefault(owner_row_id, {})
            draft["same_as_ownership"] = checked
            if checked:
                owner = owner_by_id.get(owner_row_id) or {}
                exact = _exact_area(owner.get("area_marla"))
                draft["possession_marla"] = exact
                draft["possession_text"] = area_entry_text(exact, _unit())
            render_ui()
            page.update()

        def _set_custom(
            owner_row_id: int, column_key: str, value: str,
        ) -> None:
            draft = drafts.setdefault(owner_row_id, {})
            custom_values = draft.setdefault("custom_values", {})
            custom_values[column_key] = value

        def _cell(control: ft.Control, width: int) -> ft.Container:
            return ft.Container(
                control, width=width, padding=ft.Padding(6, 4, 6, 4),
            )

        def _text_cell(
            value: Any, width: int, *, color: str = "#1E293B",
            weight=None, size: int = 11,
        ) -> ft.Container:
            return _cell(ft.Text(
                str(value or "—"), size=size, color=color, weight=weight,
                max_lines=3, overflow=ft.TextOverflow.ELLIPSIS,
            ), width)

        def _owner_cell(row: dict[str, Any]) -> ft.Container:
            lines: list[ft.Control] = [ft.Text(
                str(row.get("owner_name") or "—"), size=11,
                weight=ft.FontWeight.BOLD, color="#1E293B",
                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
            )]
            detail = " ".join(
                part for part in (
                    str(row.get("relation") or "").strip(),
                    str(row.get("parent_name") or "").strip(),
                ) if part
            )
            if detail:
                lines.append(ft.Text(
                    detail, size=10, color="#64748B", max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ))
            if row.get("caste"):
                lines.append(ft.Text(
                    str(row.get("caste")), size=10, color="#64748B",
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                ))
            return _cell(ft.Column(lines, spacing=0, tight=True), 190)

        def _possession_cell(
            owner: dict[str, Any], row: dict[str, Any],
        ) -> ft.Container:
            owner_id = owner["id"]
            draft = drafts.get(owner_id) or {}
            same_as_ownership = bool(draft.get("same_as_ownership"))
            ownership_available = owner.get("area_marla") is not None
            exact = (
                _exact_area(owner.get("area_marla"))
                if same_as_ownership
                else _exact_area(draft.get("possession_marla"))
            )
            display_value = (
                area_entry_text(exact, _unit())
                if exact is not None
                else draft.get("possession_text") or ""
            )
            field = ft.TextField(
                value=display_value,
                hint_text="e.g. 2-0-0",
                text_size=11,
                dense=True,
                width=118,
                read_only=same_as_ownership,
                content_padding=ft.Padding(6, 4, 6, 4),
                key=f"bay_possession_{owner_id}",
                on_change=(
                    lambda event, oid=owner_id:
                    _set_possession(oid, event.control.value)
                ),
            )
            checkbox = ft.Checkbox(
                label="= Ownership",
                value=same_as_ownership,
                disabled=not ownership_available,
                on_change=(
                    lambda event, oid=owner_id:
                    _toggle_same_possession(
                        oid, bool(event.control.value)
                    )
                ),
            )
            return _cell(
                ft.Column([field, checkbox], spacing=0, tight=True), 150,
            )

        def _manual_cell(
            owner: dict[str, Any], column: dict[str, Any],
        ) -> ft.Container:
            owner_id = owner["id"]
            column_key = str(column.get("column_key") or "")
            return _cell(ft.TextField(
                value=drafts.get(owner_id, {}).get(
                    "custom_values", {}
                ).get(column_key, ""),
                text_size=11,
                dense=True,
                width=118,
                content_padding=ft.Padding(6, 4, 6, 4),
                key=f"bay_custom_{owner_id}_{column_key}",
                on_change=(
                    lambda event, oid=owner_id, key=column_key:
                    _set_custom(oid, key, event.control.value)
                ),
            ), 130)

        def _header_cell(label: str, width: int) -> ft.Container:
            return _cell(ft.Text(
                label, size=11, weight=ft.FontWeight.BOLD,
                color="#1E293B", max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            ), width)

        def _mini_cell(value: Any, width: int) -> ft.Container:
            return _cell(ft.Text(
                str(value if value not in (None, "") else "—"),
                size=10, color="#1E293B", max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            ), width)

        def _mini_table(
            title: str, headers: list[str], rows: list[list[Any]],
            widths: list[int],
            *,
            keys: list[str] | tuple[str, ...] | None = None,
            group: str | None = None,
        ) -> ft.Column:
            if keys is not None and group is not None:
                hidden = normalize_hidden_columns(
                    (settings_state["value"] or {}).get("hidden_columns"),
                ).get(group, [])
                keep = filter_column_indices(keys, hidden)
                if not keep:
                    return ft.Column([
                        ft.Text(
                            title, size=10, weight=ft.FontWeight.BOLD,
                            color="#475569",
                        ),
                        ft.Text(
                            "All columns are hidden for this table.",
                            size=10, color="#64748B",
                        ),
                    ], spacing=1)
                headers = [
                    headers[index] for index in keep
                    if index < len(headers)
                ]
                widths = [
                    widths[index] for index in keep
                    if index < len(widths)
                ]
                rows = [
                    [
                        row[index] if index < len(row) else ""
                        for index in keep
                    ]
                    for row in rows
                ]
            controls: list[ft.Control] = [ft.Text(
                title, size=10, weight=ft.FontWeight.BOLD, color="#475569",
            )]
            if headers:
                controls.append(ft.Container(ft.Row(
                    [_mini_cell(label, width)
                     for label, width in zip(headers, widths)],
                    spacing=0,
                ), bgcolor="#E2E8F0", border_radius=4))
            for index, row in enumerate(rows):
                controls.append(ft.Container(ft.Row(
                    [_mini_cell(value, width)
                     for value, width in zip(row, widths)],
                    spacing=0,
                ), bgcolor="#FFFFFF" if index % 2 == 0 else "#F8FAFC",
                    border_radius=3))
            return ft.Column(controls, spacing=1)

        def _editor_panel(rows_controls: list[ft.Control]) -> ft.Container:
            """The editable Bay working table (kept outside the A/B/C/D area)."""
            settings = settings_state["value"]
            return ft.Container(
                ft.Column([
                    ft.Text(
                        heading_for("current_status", settings),
                        size=12, weight=ft.FontWeight.BOLD,
                        color="#1F4E78",
                    ),
                    ft.Text(
                        "Editable Bay working table", size=10,
                        color="#64748B",
                    ),
                    ft.Column(rows_controls, spacing=1),
                ], spacing=4),
                padding=10,
                border=ft.Border.all(1, "#CBD5E1"),
                border_radius=8,
            )

        def _status_sections(
            result: dict[str, Any],
        ) -> ft.Control:
            """Build the read-only A/B/C/D summary sections."""
            settings = settings_state["value"]
            language = settings.get("heading_language") or "english"
            current_heading = heading_for("current_status", settings)
            previous_heading = heading_for("previous_status", settings)

            current_owner_rows = [
                [
                    row.get("owner_name"),
                    row.get("share_text"),
                    row.get("ownership_text"),
                    row.get("possession_text"),
                ]
                for row in result.get("rows") or []
            ]
            totals = result.get("totals") or {}
            current_owner_body = ft.Column([
                _mini_table(
                    heading_for("owner_name", settings),
                    [
                        heading_for("owner_name", settings),
                        heading_for("share", settings),
                        heading_for("ownership_area", settings),
                        heading_for("possession_area", settings),
                    ],
                    current_owner_rows, [150, 60, 95, 95],
                    keys=(
                        "owner_name", "share", "ownership_area",
                        "possession_area",
                    ),
                    group="main",
                ),
                ft.Text(
                    f"{heading_for('total_ownership', settings)}: "
                    f"{totals.get('ownership_total_text') or '—'} · "
                    f"{heading_for('total_possession', settings)}: "
                    f"{totals.get('possession_total_text') or '—'}",
                    size=10, color="#475569", selectable=True,
                ),
            ], spacing=6)

            previous_owner_rows = [
                [
                    owner.get("owner_name"),
                    owner.get("share_text_corrected")
                    or owner.get("share_text"),
                    area_entry_text(owner.get("area_marla"), _unit()),
                ]
                for owner in record.get("owner_rows") or []
            ]
            land_rows = [
                [
                    row.get("square_no"),
                    row.get("killa_no"),
                    row.get("land_type"),
                    area_entry_text(row.get("area_marla"), _unit()),
                ]
                for row in record.get("land_rows") or []
            ]
            owner_total = sum(
                (
                    Decimal(str(row.get("area_marla")))
                    for row in record.get("owner_rows") or []
                    if row.get("area_marla") is not None
                ),
                Decimal("0"),
            )
            land_total = sum(
                (
                    Decimal(str(row.get("area_marla")))
                    for row in record.get("land_rows") or []
                    if row.get("area_marla") is not None
                ),
                Decimal("0"),
            )
            previous_owner_body = ft.Column([
                _mini_table(
                    heading_for("owner_name", settings),
                    [
                        heading_for("owner_name", settings),
                        heading_for("share", settings),
                        heading_for("ownership_area", settings),
                    ],
                    previous_owner_rows, [160, 70, 100],
                    keys=BAY_PREVIOUS_OWNER_COLUMN_KEYS,
                    group="previous_owner",
                ),
                ft.Text(
                    f"{heading_for('total_ownership', settings)}: "
                    f"{area_entry_text(owner_total, _unit()) or '—'}",
                    size=10, color="#475569", selectable=True,
                ),
            ], spacing=6)
            def _land_body() -> ft.Column:
                # Build a fresh control per section: a Flet control can only
                # belong to one parent, and B/D both show the saved land rows.
                return ft.Column([
                    _mini_table(
                        heading_for("land_area", settings),
                        [
                            heading_for("square_no", settings),
                            heading_for("killa_no", settings),
                            heading_for("land_type", settings),
                            heading_for("land_area", settings),
                        ],
                        land_rows, [55, 55, 90, 100],
                        keys=BAY_PREVIOUS_LAND_COLUMN_KEYS,
                        group="previous_land",
                    ),
                    ft.Text(
                        f"{heading_for('total_possession', settings)}: "
                        f"{area_entry_text(land_total, _unit()) or '—'}",
                        size=10, color="#475569", selectable=True,
                    ),
                ], spacing=6)

            sections = {
                "A": _status_section_shell(
                    "A", current_heading,
                    status_section_label("A", language),
                    current_owner_body, page_rtl=page_rtl,
                ),
                "B": _status_section_shell(
                    "B", current_heading,
                    status_section_label("B", language),
                    _land_body(), page_rtl=page_rtl,
                ),
                "C": _status_section_shell(
                    "C", previous_heading,
                    status_section_label("C", language),
                    previous_owner_body, page_rtl=page_rtl,
                ),
                "D": _status_section_shell(
                    "D", previous_heading,
                    status_section_label("D", language),
                    _land_body(), page_rtl=page_rtl,
                ),
            }
            return _status_sections_area(
                settings=settings,
                sections=sections,
                page_rtl=page_rtl,
                on_change=_persist_settings,
                on_open_arrange=lambda _=None: _open_status_arrange_dialog(
                    page,
                    get_settings=lambda: settings_state["value"],
                    on_save=_persist_settings,
                    page_rtl=page_rtl,
                ),
            )

        def render_ui() -> None:
            try:
                entries, parse_errors = _draft_possessions()
                result = build_bay_rows(
                    record,
                    possessions=entries,
                    custom_columns=columns_state["value"],
                    settings=settings_state["value"],
                )
            except Exception as exc:
                dialog_body.controls = [ft.Text(
                    f"Could not build the Bay rows: {exc}", size=12,
                    color="#B91C1C", selectable=True,
                )]
                return

            settings = settings_state["value"]
            columns = columns_state["value"]
            show_difference = bool(settings.get("show_negative_sign"))
            specs: list[tuple[str, str, int]] = [
                ("owner", heading_for("owner_name", settings), 190),
                ("share", heading_for("share", settings), 90),
                ("ownership", heading_for("ownership_area", settings), 110),
                ("possession", heading_for("possession_area", settings), 150),
                ("kami", heading_for("kami", settings), 90),
                ("beshi", heading_for("beshi", settings), 90),
            ]
            if show_difference:
                specs.append((
                    "difference", heading_for("difference", settings), 100,
                ))
            specs.append(("status", heading_for("status", settings), 90))
            for column in columns:
                specs.append((
                    f"custom:{column.get('column_key')}",
                    _bay_custom_label(column, settings),
                    130,
                ))
            widths = {key: width for key, _label, width in specs}

            rows_controls: list[ft.Control] = [ft.Container(
                ft.Row(
                    [
                        _header_cell(label, width)
                        for _key, label, width in specs
                    ],
                    spacing=0,
                ),
                bgcolor="#E2E8F0",
                border_radius=6,
            )]
            for index, row in enumerate(result.get("rows") or []):
                owner = owner_by_id.get(row.get("owner_row_id")) or {}
                cells = [
                    _owner_cell(row),
                    _text_cell(row.get("share_text"), widths["share"]),
                    _text_cell(
                        row.get("ownership_text"), widths["ownership"],
                    ),
                    _possession_cell(owner, row),
                    _text_cell(
                        row.get("kami_text"), widths["kami"],
                        color="#B45309",
                    ),
                    _text_cell(
                        row.get("beshi_text"), widths["beshi"],
                        color="#166534",
                    ),
                ]
                if show_difference:
                    difference = row.get("difference_text")
                    try:
                        negative = str(difference or "").startswith("-")
                    except Exception:
                        negative = False
                    cells.append(_text_cell(
                        difference, widths["difference"],
                        color="#B91C1C" if negative else "#166534",
                    ))
                status = row.get("status")
                cells.append(_text_cell(
                    _bay_status_label(status), widths["status"],
                    color=_bay_status_color(status),
                    weight=ft.FontWeight.BOLD,
                ))
                for column in columns:
                    if column.get("source") == "manual":
                        cells.append(_manual_cell(owner, column))
                    else:
                        values = row.get("custom_values") or {}
                        cells.append(_text_cell(
                            values.get(column.get("column_key")),
                            widths[f"custom:{column.get('column_key')}"],
                        ))
                rows_controls.append(ft.Container(
                    ft.Row(cells, spacing=0),
                    bgcolor="#FFFFFF" if index % 2 == 0 else "#F8FAFC",
                    border_radius=4,
                ))

            totals = result.get("totals") or {}
            total_cells = [
                _cell(ft.Text(
                    "TOTAL", size=11, weight=ft.FontWeight.BOLD,
                    color="#1E293B",
                ), widths["owner"]),
                _text_cell("", widths["share"]),
                _text_cell(
                    totals.get("ownership_total_text"),
                    widths["ownership"], weight=ft.FontWeight.BOLD,
                ),
                _text_cell(
                    totals.get("possession_total_text"),
                    widths["possession"], weight=ft.FontWeight.BOLD,
                ),
                _text_cell(
                    totals.get("kami_total_text"), widths["kami"],
                    color="#B45309", weight=ft.FontWeight.BOLD,
                ),
                _text_cell(
                    totals.get("beshi_total_text"), widths["beshi"],
                    color="#166534", weight=ft.FontWeight.BOLD,
                ),
            ]
            if show_difference:
                total_cells.append(_text_cell(
                    totals.get("checkage_difference_text")
                    or totals.get("checkage_difference_marla"),
                    widths["difference"], weight=ft.FontWeight.BOLD,
                ))
            total_cells.append(_text_cell(
                totals.get("checkage_status"), widths["status"],
                weight=ft.FontWeight.BOLD,
            ))
            total_cells.extend(
                _text_cell("", widths[f"custom:{column.get('column_key')}"])
                for column in columns
            )
            rows_controls.append(ft.Container(
                ft.Row(total_cells, spacing=0), bgcolor="#E2E8F0",
                border_radius=6,
            ))

            messages = [*parse_errors, *(result.get("warnings") or [])]
            warning_controls: list[ft.Control] = []
            if messages:
                warning_controls.append(ft.Text(
                    "Warnings", size=12, weight=ft.FontWeight.BOLD,
                    color="#B91C1C",
                ))
                warning_controls.extend(
                    ft.Text(
                        f"• {message}", size=11, color="#B91C1C",
                        selectable=True,
                    )
                    for message in messages[:30]
                )
                if len(messages) > 30:
                    warning_controls.append(ft.Text(
                        f"… and {len(messages) - 30} more warning(s).",
                        size=11, color="#B91C1C",
                    ))

            snapshot = snapshot_state["value"]
            if snapshot:
                stamp = (
                    snapshot.get("updated_at")
                    or snapshot.get("created_at") or "—"
                )
                snapshot_text = ft.Text(
                    f"Frozen Bay snapshot saved: {stamp}", size=11,
                    color="#475569", selectable=True,
                )
            else:
                snapshot_text = ft.Text(
                    "No frozen Bay snapshot exists for this khewat yet. "
                    "Create one before exporting a PDF or Excel workbook.",
                    size=11, color="#64748B",
                )

            checkage_color = {
                "valid": "#166534", "mismatch": "#B91C1C",
            }.get(str(totals.get("checkage_status")), "#B45309")
            summary = ft.Text(
                f"{heading_for('total_ownership', settings)}: "
                f"{totals.get('ownership_total_text') or '—'} · "
                f"{heading_for('total_possession', settings)}: "
                f"{totals.get('possession_total_text') or '—'} · "
                f"{heading_for('total_kami', settings)}: "
                f"{totals.get('kami_total_text') or '—'} · "
                f"{heading_for('total_beshi', settings)}: "
                f"{totals.get('beshi_total_text') or '—'} · "
                f"{heading_for('checkage', settings)}: "
                f"{totals.get('checkage_status') or 'no data'}",
                size=12, weight=ft.FontWeight.BOLD, color=checkage_color,
                selectable=True,
            )

            heading_language = settings.get("heading_language") or "urdu"
            export_unit = settings.get("export_area_format") or "kmf"
            settings_row = ft.Row([
                ft.Checkbox(
                    label="Show signed difference",
                    value=bool(settings.get("show_negative_sign")),
                    on_change=toggle_difference,
                ),
                ft.Checkbox(
                    label="Show previous status",
                    value=bool(settings.get("show_previous_status")),
                    on_change=toggle_previous_status,
                ),
                ft.Dropdown(
                    label="Area format",
                    value=settings.get("area_format") or "kmf",
                    width=180,
                    options=[
                        ft.dropdown.Option("kmf", "Kanal-Marla-Feet"),
                        ft.dropdown.Option("marla", "Marla"),
                    ],
                    on_select=change_area_format,
                ),
                ft.Dropdown(
                    label="Export area unit",
                    value=export_unit,
                    width=230,
                    options=[
                        ft.dropdown.Option(
                            key, AREA_DISPLAY_UNIT_LABELS.get(key, key),
                        )
                        for key in AREA_DISPLAY_UNITS
                    ],
                    on_select=change_export_area_format,
                ),
                ft.Dropdown(
                    label="Bay heading language",
                    value=heading_language,
                    width=190,
                    options=[
                        ft.dropdown.Option("urdu", "Urdu"),
                        ft.dropdown.Option("english", "English"),
                        ft.dropdown.Option("both", "Urdu / English"),
                    ],
                    on_select=change_heading_language,
                ),
                ft.OutlinedButton(
                    "Correct area units",
                    on_click=correct_area_units,
                    tooltip=(
                        "Rewrite every possession box in the selected Area "
                        "format without changing the stored area value."
                    ),
                ),
                ft.TextButton(
                    "Edit status headings…",
                    on_click=open_status_headings_dialog,
                ),
                ft.OutlinedButton(
                    "PDF page setup…",
                    on_click=lambda _=None: _open_pdf_page_setup_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF fonts…",
                    tooltip=(
                        "Choose the saved heading, table heading, body, and "
                        "footer fonts and sizes for the Bay PDF."
                    ),
                    on_click=lambda _=None: _open_pdf_fonts_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Columns…",
                    tooltip=(
                        "Hide selected columns in the Bay on-screen summary "
                        "tables, Excel, and PDF. Editable entry rows keep "
                        "every field."
                    ),
                    on_click=lambda _=None: _open_columns_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        groups=_bay_pdf_column_group_list(
                            settings_state["value"],
                            columns_state["value"],
                        ),
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF columns…",
                    tooltip="Leave selected columns out of the Bay PDF only.",
                    on_click=lambda _=None: _open_pdf_columns_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        groups=_bay_pdf_column_group_list(
                            settings_state["value"],
                            columns_state["value"],
                        ),
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Top heading…",
                    tooltip=(
                        "Edit the PDF top heading or reuse a saved template."
                    ),
                    on_click=lambda _=None: _open_top_heading_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Bay",
                        default_title="Naqsha Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF header…",
                    tooltip=(
                        "Show, hide, or edit the PDF header details."
                    ),
                    on_click=lambda _=None: _open_pdf_header_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Bay",
                        default_disclaimer=BAY_EXPORT_DISCLAIMER,
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF formats…",
                    tooltip=(
                        "Save, apply, or delete a full Bay PDF setup and "
                        "arrangement."
                    ),
                    on_click=lambda _=None: _open_pdf_formats_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form="bay",
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Manage Bay columns…",
                    on_click=lambda _: open_columns_dialog(),
                ),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)

            action_row = ft.Row([
                ft.OutlinedButton(
                    "Recalculate preview", on_click=recalculate,
                ),
                ft.FilledButton(
                    "Save possession", on_click=save_possessions,
                ),
                ft.OutlinedButton(
                    "Create / refresh snapshot", on_click=create_snapshot,
                ),
                ft.OutlinedButton(
                    "Bay PDF options.",
                    on_click=lambda _=None: _open_bay_pdf_options_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Bay",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Save Bay PDF…", on_click=save_bay_pdf,
                ),
                ft.OutlinedButton(
                    "Save Bay Excel…", on_click=save_bay_excel,
                ),
                ft.OutlinedButton("Edit grid...", on_click=open_bay_grid_editor),
                ft.OutlinedButton("Print Bay", on_click=print_bay),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)

            location_text = " · ".join(
                part for part in (
                    str(record.get("district") or ""),
                    str(record.get("tehsil") or ""),
                    str(record.get("qanoongoi") or ""),
                    str(record.get("mauza") or ""),
                    f"Khewat {record.get('khewat_no') or '—'}",
                    f"Khatoni {record.get('khatoni_no')}"
                    if record.get("khatoni_no") else "",
                ) if part
            )
            dialog_body.controls = [
                ft.Text(
                    location_text, size=12, weight=ft.FontWeight.BOLD,
                    color="#334155",
                ),
                ft.Text(
                    "Bay is a Patwari working form. Possession is entered "
                    "manually for each saved owner; Kami and Beshi are shown "
                    "as positive values. This screen does not add official "
                    "rates or legal rules.",
                    size=11, color="#64748B",
                ),
                settings_row,
                action_row,
                summary,
                _editor_panel(rows_controls),
                _status_sections(result),
                *warning_controls,
                snapshot_text,
            ]

        def _persist_settings(**changes) -> bool:
            try:
                updated = set_bay_settings({
                    **settings_state["value"], **changes,
                })
            except Exception as exc:
                dialog_status.value = (
                    f"Could not save the Bay setting: {exc}"
                )
                page.update()
                return False
            settings_state["value"] = updated
            render_ui()
            page.update()
            return True

        def toggle_difference(event) -> None:
            _persist_settings(
                show_negative_sign=bool(event.control.value)
            )

        def change_heading_language(event) -> None:
            _persist_settings(
                heading_language=str(event.control.value or "urdu")
            )

        def change_area_format(event) -> None:
            _persist_settings(
                area_format=str(event.control.value or "kmf")
            )

        def toggle_previous_status(event) -> None:
            _persist_settings(
                show_previous_status=bool(event.control.value)
            )

        def change_export_area_format(event) -> None:
            _persist_settings(
                export_area_format=str(event.control.value or "kmf")
            )

        def correct_area_units(_=None) -> None:
            """Rewrite possession text in the selected unit, values unchanged."""
            unit = _unit()
            corrected = 0
            skipped = 0
            for owner in record.get("owner_rows") or []:
                draft = drafts.setdefault(owner["id"], {})
                if draft.get("same_as_ownership"):
                    value = _exact_area(owner.get("area_marla"))
                else:
                    text = str(draft.get("possession_text") or "").strip()
                    value = _exact_area(draft.get("possession_marla"))
                    if value is None and text:
                        try:
                            value = parse_area_marla(text)
                        except NaqshaError:
                            skipped += 1
                            continue
                if value is None:
                    continue
                draft["possession_text"] = area_entry_text(value, unit)
                draft["possession_marla"] = value
                corrected += 1
            render_ui()
            dialog_status.value = (
                f"Corrected {corrected} possession area(s) to "
                f"{unit.upper() if unit == 'kmf' else unit}."
                + (f" {skipped} value(s) could not be read and were left "
                   "unchanged." if skipped else "")
            )
            page.update()

        def open_status_headings_dialog(_=None) -> None:
            headings = settings_state["value"].get("headings") or {}
            previous = headings.get("previous_status") or {}
            current = headings.get("current_status") or {}
            previous_en = ft.TextField(
                label="Previous status (English)", width=260,
                value=str(previous.get("en") or ""), text_size=12,
            )
            previous_ur = ft.TextField(
                label="Previous status (Urdu)", width=260,
                value=str(previous.get("ur") or ""), text_size=12,
            )
            current_en = ft.TextField(
                label="Current status (English)", width=260,
                value=str(current.get("en") or ""), text_size=12,
            )
            current_ur = ft.TextField(
                label="Current status (Urdu)", width=260,
                value=str(current.get("ur") or ""), text_size=12,
            )
            heading_status = ft.Text(
                "", size=11, color="#475569", selectable=True,
            )

            def save_headings(_=None) -> None:
                updated = dict(headings)
                updated["previous_status"] = {
                    "en": (previous_en.value or "").strip()
                    or "Previous status",
                    "ur": (previous_ur.value or "").strip()
                    or "سابقہ حالت",
                }
                updated["current_status"] = {
                    "en": (current_en.value or "").strip()
                    or "Current status",
                    "ur": (current_ur.value or "").strip()
                    or "موجودہ حالت",
                }
                if _persist_settings(headings=updated):
                    page.pop_dialog()
                    dialog_status.value = "Status headings saved."
                    page.update()

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Status headings"),
                content=ft.Column([
                    ft.Text(
                        "These headings appear above the previous and "
                        "current status blocks. Urdu is used when the "
                        "heading language is Urdu or Urdu / English.",
                        size=11, color="#64748B",
                    ),
                    ft.Row([previous_en, previous_ur], wrap=True, spacing=8),
                    ft.Row([current_en, current_ur], wrap=True, spacing=8),
                    heading_status,
                ], spacing=8, scroll=ft.ScrollMode.AUTO),
                actions=[
                    ft.TextButton(
                        "Cancel", on_click=lambda _: page.pop_dialog(),
                    ),
                    ft.FilledButton("Save headings", on_click=save_headings),
                ],
            ))

        def recalculate(_=None) -> None:
            render_ui()
            dialog_status.value = (
                "Preview recalculated from the entered possession values. "
                "Save possession to store them."
            )
            page.update()

        async def save_possessions(_=None) -> None:
            entries, errors = _draft_possessions()
            if errors:
                dialog_status.value = (
                    "Could not save Bay possession: " + "; ".join(errors)
                )
                page.update()
                return
            try:
                saved = await asyncio.to_thread(
                    save_bay_possessions, record["id"], entries,
                )
            except Exception as exc:
                dialog_status.value = (
                    f"Could not save Bay possession: {exc}"
                )
                page.update()
                return
            possessions_state["value"] = saved
            _drafts_from_saved()
            render_ui()
            dialog_status.value = (
                "Bay possession saved for this khewat. Refresh the frozen "
                "snapshot before exporting if you changed a value."
            )
            page.update()

        async def create_snapshot(_=None) -> None:
            existed = snapshot_state["value"] is not None
            try:
                snapshot = await asyncio.to_thread(
                    create_or_refresh_bay_snapshot, record["id"],
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-954', 'create the Bay snapshot', exc)
                page.update()
                return
            snapshot_state["value"] = snapshot
            render_ui()
            dialog_status.value = (
                "Bay snapshot refreshed from the current saved khewat and "
                "possession values."
                if existed else
                "Bay snapshot created from the current saved khewat and "
                "possession values."
            )
            page.update()

        async def save_bay_pdf(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Bay snapshot first, then save its PDF."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_bay_pdf, document,
                )
                destination = await _save_pdf_payload(
                    payload, bay_pdf_filename(document),
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-955', 'create the Bay PDF', exc)
                page.update()
                return
            dialog_status.value = (
                f"Bay PDF saved to {destination}."
                if destination else "Bay PDF save cancelled."
            )
            page.update()

        async def save_bay_excel(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Bay snapshot first, then save its Excel "
                    "workbook."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_bay_excel, document,
                )
                destination = await _save_export_payload(
                    payload, bay_excel_filename(document), kind="Excel",
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-956', 'create the Bay Excel workbook', exc)
                page.update()
                return
            dialog_status.value = (
                f"Bay Excel saved to {destination}."
                if destination else "Bay Excel save cancelled."
            )
            page.update()

        def open_bay_grid_editor(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = "Create the Bay snapshot first, then open the grid editor."
                page.update()
                return
            document = snapshot.get("document") or {}

            def _get_workbook_bytes():
                return build_bay_excel(document)

            async def _save_xlsx(payload, filename):
                return await _save_export_payload(payload, filename, kind="Excel")

            async def _save_pdf(payload, filename):
                return await _save_pdf_payload(payload, filename)

            _open_export_grid_editor_dialog(
                page,
                get_workbook_bytes=_get_workbook_bytes,
                default_filename=bay_excel_filename(document),
                form_label="Bay",
                page_rtl=page_rtl,
                save_excel_payload=_save_xlsx,
                save_pdf_payload=_save_pdf,
                format_ui_error=_format_ui_error,
                pdf_settings=document.get("settings") or settings_state["value"],
            )

        async def print_bay(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Bay snapshot first, then print it."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_bay_pdf, document,
                )
                await asyncio.to_thread(
                    print_bay_pdf, payload, "naqsha_bay",
                )
            except Exception as exc:
                dialog_status.value = (
                    f"Could not print the Bay PDF: {exc}"
                )
                page.update()
                return
            dialog_status.value = (
                "Bay PDF sent to the Windows default printer."
            )
            page.update()

        def open_columns_dialog(_=None) -> None:
            state: dict[str, Any] = {"editing_id": None}
            label_en = ft.TextField(label="English label", width=220)
            label_ur = ft.TextField(label="Urdu label", width=220)
            source = ft.Dropdown(
                label="Column source", width=220, value="manual",
                options=[
                    ft.dropdown.Option(
                        key, _BAY_SOURCE_LABELS.get(key, key),
                    )
                    for key in BAY_COLUMN_SOURCES
                ],
            )
            source_field = ft.Dropdown(label="Owner field", width=220)
            formula = ft.TextField(
                label="Formula", width=440,
                hint_text="e.g. {ownership_marla} - {possession_marla}",
            )
            include_checkage = ft.Checkbox(
                label="Include in checkage", value=False,
            )
            checkage_side = ft.Dropdown(
                label="Checkage side", width=190, value="possession",
                options=[
                    ft.dropdown.Option(side, side.title())
                    for side in BAY_CHECKAGE_SIDES
                ],
            )
            list_column = ft.Column(spacing=6)
            column_status = ft.Text(
                "", size=11, color="#475569", selectable=True,
            )

            def refresh_source_fields() -> None:
                src = str(source.value or "manual")
                if src in {"owner_field", "owner_custom"}:
                    if src == "owner_field":
                        source_field.label = "Owner field"
                        options = [
                            ft.dropdown.Option(
                                key,
                                _BAY_OWNER_FIELD_LABELS.get(key, key),
                            )
                            for key in BAY_OWNER_FIELD_KEYS
                        ]
                    else:
                        source_field.label = "Owner custom field"
                        options = [
                            ft.dropdown.Option(
                                str(field.get("key")),
                                str(field.get("label") or field.get("key")),
                            )
                            for field in get_custom_fields("owner")
                            if field.get("key")
                        ]
                    source_field.options = options
                    valid = {option.key for option in options}
                    if source_field.value not in valid:
                        source_field.value = next(iter(valid), None)
                    source_field.visible = True
                    formula.visible = False
                elif src == "formula":
                    source_field.visible = False
                    formula.visible = True
                else:
                    source_field.visible = False
                    formula.visible = False

            def render_columns() -> None:
                controls: list[ft.Control] = []
                for column in columns_state["value"]:
                    detail = [
                        _BAY_SOURCE_LABELS.get(
                            str(column.get("source")), str(column.get("source")),
                        )
                    ]
                    if column.get("source_field"):
                        detail.append(str(column["source_field"]))
                    if column.get("formula"):
                        detail.append(str(column["formula"]))
                    if column.get("include_in_checkage"):
                        detail.append(
                            "checkage: "
                            + str(column.get("checkage_side") or "possession")
                        )
                    title = str(column.get("label_en") or "")
                    if column.get("label_ur"):
                        title = f"{title} / {column['label_ur']}"
                    controls.append(ft.Container(
                        ft.Row([
                            ft.Column([
                                ft.Text(
                                    title, size=12,
                                    weight=ft.FontWeight.BOLD,
                                    color="#1E293B",
                                ),
                                ft.Text(
                                    " · ".join(detail), size=10,
                                    color="#64748B",
                                ),
                            ], spacing=1, expand=True),
                            ft.TextButton(
                                "Edit",
                                on_click=(
                                    lambda _, c=column: edit_column(c)
                                ),
                            ),
                            ft.TextButton(
                                "Delete",
                                on_click=(
                                    lambda _, c=column: ask_delete_column(c)
                                ),
                            ),
                        ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        padding=8,
                        border=ft.Border.all(1, "#E2E8F0"),
                        border_radius=6,
                    ))
                if not controls:
                    controls = [ft.Text(
                        "No custom Bay columns have been defined.",
                        size=11, color="#64748B",
                    )]
                list_column.controls = controls

            def clear_form(_=None) -> None:
                state["editing_id"] = None
                label_en.value = ""
                label_ur.value = ""
                source.value = "manual"
                source_field.value = None
                formula.value = ""
                include_checkage.value = False
                checkage_side.value = "possession"
                column_status.value = ""
                refresh_source_fields()
                page.update()

            def edit_column(column: dict[str, Any]) -> None:
                state["editing_id"] = column.get("id")
                label_en.value = str(column.get("label_en") or "")
                label_ur.value = str(column.get("label_ur") or "")
                source.value = str(column.get("source") or "manual")
                refresh_source_fields()
                if column.get("source_field"):
                    source_field.value = str(column["source_field"])
                formula.value = str(column.get("formula") or "")
                include_checkage.value = bool(
                    column.get("include_in_checkage")
                )
                checkage_side.value = str(
                    column.get("checkage_side") or "possession"
                )
                column_status.value = (
                    f"Editing {column.get('label_en') or 'Bay column'}."
                )
                page.update()

            def refresh_parent() -> None:
                columns_state["value"] = list_bay_custom_columns()
                render_columns()
                render_ui()
                page.update()

            def save_column(_=None) -> None:
                values = {
                    "label_en": label_en.value or "",
                    "label_ur": label_ur.value or "",
                    "source": source.value or "manual",
                    "source_field": source_field.value or "",
                    "formula": formula.value or "",
                    "include_in_checkage": bool(include_checkage.value),
                    "checkage_side": checkage_side.value or "possession",
                }
                try:
                    if state["editing_id"]:
                        update_bay_custom_column(
                            int(state["editing_id"]), values,
                        )
                    else:
                        add_bay_custom_column(values)
                except Exception as exc:
                    column_status.value = (
                        f"Could not save the Bay column: {exc}"
                    )
                    page.update()
                    return
                refresh_parent()
                clear_form()
                column_status.value = "Bay column saved."
                page.update()

            def ask_delete_column(column: dict[str, Any]) -> None:
                def do_delete(_=None) -> None:
                    try:
                        delete_bay_custom_column(int(column["id"]))
                    except Exception as exc:
                        page.pop_dialog()
                        column_status.value = (
                            f"Could not delete the Bay column: {exc}"
                        )
                        page.update()
                        return
                    page.pop_dialog()
                    refresh_parent()
                    column_status.value = "Bay column deleted."
                    page.update()

                page.show_dialog(ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Delete Bay column?"),
                    content=ft.Text(
                        f"Delete '{column.get('label_en') or 'this column'}' "
                        "from every saved khewat? Stored manual values for "
                        "this column remain in the database but are no longer "
                        "displayed.",
                        size=12,
                    ),
                    actions=[
                        ft.TextButton(
                            "Cancel",
                            on_click=lambda _: page.pop_dialog(),
                        ),
                        ft.TextButton("Delete", on_click=do_delete),
                    ],
                ))

            source.on_select = (
                lambda _: (refresh_source_fields(), page.update())
            )
            refresh_source_fields()
            render_columns()
            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Bay custom columns"),
                content=ft.Column([
                    ft.Text(
                        "Custom columns are global for every saved khewat. "
                        "Use a manual column when the value must be typed "
                        "per owner; use a formula for derived values. "
                        "Available formula fields: "
                        + ", ".join(BAY_FORMULA_FIELDS),
                        size=11, color="#64748B",
                    ),
                    list_column,
                    ft.Divider(),
                    ft.Text(
                        "Add or edit a column", size=12,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Row([label_en, label_ur], wrap=True, spacing=8),
                    ft.Row([source], wrap=True, spacing=8),
                    source_field,
                    formula,
                    ft.Row(
                        [include_checkage, checkage_side],
                        wrap=True, spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row([
                        ft.FilledButton("Save column", on_click=save_column),
                        ft.TextButton("Clear form", on_click=clear_form),
                    ], wrap=True, spacing=8),
                    column_status,
                ], spacing=8, scroll=ft.ScrollMode.AUTO),
                actions=[ft.TextButton(
                    "Close", on_click=lambda _: page.pop_dialog(),
                )],
            ))

        _drafts_from_saved()

        def load_snapshot() -> None:
            try:
                snapshot_state["value"] = get_bay_snapshot(record["id"])
            except Exception as exc:
                snapshot_state["value"] = None
                dialog_status.value = (
                    f"Could not load the Bay snapshot: {exc}"
                )

        load_snapshot()
        render_ui()
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(
                f"Naqsha Bay — Khewat {record['khewat_no']} · "
                f"{record['mauza']}",
            ),
            content=ft.Column([
                dialog_body,
                dialog_status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton(
                "Close", on_click=lambda _: page.pop_dialog(),
            )],
        ))

    def jeem_record(record: dict[str, Any]):
        """Build a manual Wanda partition plan and its frozen outputs."""
        dialog_body = ft.Column(spacing=12)
        dialog_status = ft.Text("", size=11, color="#475569", selectable=True)
        settings_state: dict[str, Any] = {"value": get_jeem_settings()}
        plan_state: dict[str, Any] = {"value": None}
        validation_state: dict[str, Any] = {"value": None}
        snapshot_state: dict[str, Any] = {"value": None}
        draft_state: dict[str, Any] = {"value": None}
        dirty_state: dict[str, Any] = {"value": False}
        remaining_state: dict[str, Any] = {"value": []}
        land_remaining_state: dict[str, Any] = {"value": []}
        # Inline add/subtract calculator: transient per-entry mode and inputs.
        calc_mode: set[tuple[str, int, int]] = set()
        calc_state: dict[tuple[str, int, int], dict[str, str]] = {}
        plan_column = ft.Column(spacing=8)
        validation_column = ft.Column(spacing=4)
        wanda_live: dict[int, ft.Text] = {}
        grand_live = ft.Text(
            "", size=12, weight=ft.FontWeight.BOLD, color="#64748B",
            selectable=True,
        )
        note_field = ft.TextField(
            label="Plan note (optional)", multiline=True, min_lines=1,
            max_lines=3, text_size=12, key="jeem_note",
        )
        owner_by_id = {
            owner["id"]: owner for owner in record.get("owner_rows") or []
        }
        land_by_id = {
            land["id"]: land for land in record.get("land_rows") or []
        }

        def _owner_label(owner: dict[str, Any]) -> str:
            name = (
                owner.get("owner_name") or owner.get("owner_name_raw")
                or f"Owner row {owner.get('id')}"
            )
            detail = " ".join(
                part for part in (
                    str(owner.get("relation") or "").strip(),
                    str(owner.get("parent_name") or "").strip(),
                ) if part
            )
            area = str(owner.get("area_text") or "").strip()
            parts = [str(name)]
            if detail:
                parts.append(detail)
            if area:
                parts.append(area)
            return " · ".join(parts)

        def _land_label(land: dict[str, Any]) -> str:
            parts = []
            if land.get("square_no"):
                parts.append(f"Square {land['square_no']}")
            if land.get("killa_no"):
                parts.append(f"Killa {land['killa_no']}")
            if land.get("land_type"):
                parts.append(str(land["land_type"]))
            if land.get("area_text"):
                parts.append(str(land["area_text"]))
            return " · ".join(parts) or f"Land row {land.get('id')}"

        def _empty_owner() -> dict[str, Any]:
            return {
                "owner_row_id": None,
                "ownership_text": "",
                "ownership_marla": None,
                "allow_exceed_ownership": False,
            }

        def _empty_part() -> dict[str, Any]:
            return {
                "land_row_id": None, "part_label": "", "area_text": "",
                "area_marla": None,
            }

        def _default_draft() -> dict[str, Any]:
            return {
                "note": "",
                "wandas": [
                    {
                        "wanda_no": str(index + 1),
                        "name": "",
                        "owners": [_empty_owner()],
                        "land_parts": [_empty_part()],
                    }
                    for index in range(MINIMUM_WANDAS)
                ],
            }

        def _draft_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
            return {
                "note": str(plan.get("note") or ""),
                "wandas": [
                    {
                        "wanda_no": str(wanda.get("wanda_no") or ""),
                        "name": str(wanda.get("name") or ""),
                        "owners": [
                            {
                                "owner_row_id": owner.get("owner_row_id"),
                                "ownership_text": str(
                                    owner.get("ownership_text") or ""
                                ),
                                "ownership_marla": owner.get("ownership_marla"),
                                "allow_exceed_ownership": bool(
                                    owner.get("allow_exceed_ownership")
                                ),
                            }
                            for owner in wanda.get("owners") or []
                        ],
                        "land_parts": [
                            {
                                "land_row_id": part.get("land_row_id"),
                                "part_label": str(
                                    part.get("part_label") or ""
                                ),
                                "area_text": str(part.get("area_text") or ""),
                                "area_marla": part.get("area_marla"),
                            }
                            for part in wanda.get("land_parts") or []
                        ],
                    }
                    for wanda in plan.get("wandas") or []
                ],
            }

        def _draft_to_plan_data() -> dict[str, Any]:
            """Drop untouched blank rows so a new Wanda can start empty."""
            wandas: list[dict[str, Any]] = []
            for wanda in draft_state["value"]["wandas"]:
                owners: list[dict[str, Any]] = []
                for owner in wanda.get("owners") or []:
                    owner_id = owner.get("owner_row_id")
                    text = str(owner.get("ownership_text") or "").strip()
                    if owner_id in (None, "") and not text:
                        continue
                    owners.append({
                        "owner_row_id": owner_id,
                        "ownership_text": text,
                        "ownership_marla": owner.get("ownership_marla"),
                        "allow_exceed_ownership": bool(
                            owner.get("allow_exceed_ownership")
                        ),
                    })
                parts: list[dict[str, Any]] = []
                for part in wanda.get("land_parts") or []:
                    land_id = part.get("land_row_id")
                    label = str(part.get("part_label") or "").strip()
                    area = str(part.get("area_text") or "").strip()
                    if land_id in (None, "") and not label and not area:
                        continue
                    parts.append({
                        "land_row_id": land_id,
                        "part_label": label,
                        "area_text": area,
                        "area_marla": part.get("area_marla"),
                    })
                wandas.append({
                    "wanda_no": str(wanda.get("wanda_no") or "").strip(),
                    "name": str(wanda.get("name") or "").strip(),
                    "owners": owners,
                    "land_parts": parts,
                })
            return {
                "note": str(draft_state["value"].get("note") or "").strip(),
                "wandas": wandas,
            }

        def _mark_dirty() -> None:
            dirty_state["value"] = True

        def _draft_area(raw: Any) -> Decimal | None:
            text = str(raw or "").strip()
            if not text:
                return None
            try:
                return parse_area_marla(text)
            except NaqshaError:
                return None

        def _exact_area(value: Any) -> Decimal | None:
            """Read a hidden exact marla value without the area parser."""
            if value is None or value == "":
                return None
            try:
                return Decimal(str(value))
            except Exception:
                return None

        def _owner_area(owner: dict[str, Any]) -> Decimal | None:
            hidden = _exact_area(owner.get("ownership_marla"))
            return (
                hidden if hidden is not None
                else _draft_area(owner.get("ownership_text"))
            )

        def _part_area(part: dict[str, Any]) -> Decimal | None:
            hidden = _exact_area(part.get("area_marla"))
            return (
                hidden if hidden is not None
                else _draft_area(part.get("area_text"))
            )

        def _area_box_text(value: Decimal | None, text: str, unit: str) -> str:
            """Show the selected unit in an editable box, keeping exact values."""
            if value is None:
                return str(text or "").strip()
            return area_entry_text(value, unit)

        def _input_area_text(row: dict[str, Any], unit: str | None = None) -> str:
            """Return parseable area text for a newly selected saved row.

            The saved exact marla value is re-rendered in the selected
            whole-Wanda unit so the entry box follows the developer's unit
            choice. The original text is only used when no marla value exists.
            """
            value = row.get("area_marla")
            if value is not None:
                if not isinstance(value, Decimal):
                    try:
                        value = Decimal(str(value))
                    except Exception:
                        value = None
                if value is not None:
                    return area_entry_text(value, unit)
            return str(row.get("area_text") or "").strip()

        def _draft_totals() -> dict[str, Any]:
            wanda_totals: list[tuple[Decimal, Decimal]] = []
            for wanda in (draft_state["value"] or {}).get("wandas", []):
                owner_total = Decimal("0")
                for owner in wanda.get("owners") or []:
                    value = _owner_area(owner)
                    if value is not None:
                        owner_total += value
                land_total = Decimal("0")
                for part in wanda.get("land_parts") or []:
                    value = _part_area(part)
                    if value is not None:
                        land_total += value
                wanda_totals.append((owner_total, land_total))
            grand_owner = sum(
                (owner for owner, _land in wanda_totals), Decimal("0")
            )
            grand_land = sum(
                (land for _owner, land in wanda_totals), Decimal("0")
            )
            khewat_land = Decimal("0")
            for row in record.get("land_rows") or []:
                value = row.get("area_marla")
                if value is not None:
                    khewat_land += (
                        value if isinstance(value, Decimal)
                        else Decimal(str(value))
                    )
            return {
                "wandas": wanda_totals,
                "grand_owner": grand_owner,
                "grand_land": grand_land,
                "khewat_land": khewat_land,
            }

        def _refresh_live_totals() -> None:
            if not draft_state["value"]:
                return
            settings = settings_state["value"]
            totals = _draft_totals()
            for index, (owner_total, land_total) in enumerate(
                totals["wandas"]
            ):
                control = wanda_live.get(index)
                if control is None:
                    continue
                difference = owner_total - land_total
                owner_text = format_jeem_area(owner_total, settings)
                land_text = format_jeem_area(land_total, settings)
                if owner_total == 0 and land_total == 0:
                    status, color = "empty", "#64748B"
                elif owner_text == land_text:
                    # Compare the displayed values: a K-M-F display rounds to
                    # whole square feet, so an exact Decimal comparison could
                    # report a mismatch the Patwari cannot see.
                    status, color = "OK", "#166534"
                else:
                    status, color = "Mismatch", "#B91C1C"
                control.value = (
                    f"{jeem_heading_for('owner_total', settings)}: "
                    f"{owner_text} · "
                    f"{jeem_heading_for('land_total', settings)}: "
                    f"{land_text} · "
                    f"{jeem_heading_for('difference', settings)}: "
                    f"{format_jeem_area(difference, settings)} · {status}"
                )
                control.color = color
            grand_owner = totals["grand_owner"]
            grand_land = totals["grand_land"]
            khewat_land = totals["khewat_land"]
            difference = grand_owner - grand_land
            grand_owner_text = format_jeem_area(grand_owner, settings)
            grand_land_text = format_jeem_area(grand_land, settings)
            khewat_text = format_jeem_area(khewat_land, settings)
            if grand_owner == 0 and grand_land == 0:
                status, color = "not started", "#64748B"
            elif (
                grand_owner_text == grand_land_text == khewat_text
            ):
                status, color = "equals khewat", "#166534"
            else:
                status, color = "does not equal khewat", "#B91C1C"
            grand_live.value = (
                f"{jeem_heading_for('grand_owner_total', settings)}: "
                f"{grand_owner_text} · "
                f"{jeem_heading_for('grand_land_total', settings)}: "
                f"{grand_land_text} · "
                f"{jeem_heading_for('khewat_total', settings)}: "
                f"{khewat_text} · "
                f"{jeem_heading_for('difference', settings)}: "
                f"{format_jeem_area(difference, settings)} · {status}"
            )
            grand_live.color = color

        def _rebuild(event=None) -> None:
            _render()
            page.update()

        # -- inline add/subtract calculator ---------------------------------
        def _calc_controls(
            kind: str, wanda_index: int, item_index: int,
            current_text: str,
        ) -> ft.Control:
            key = (kind, wanda_index, item_index)
            state = calc_state.setdefault(key, {})
            if "base" not in state:
                state["base"] = current_text or ""
            state.setdefault("op", "subtract")
            state.setdefault("amount", "")

            def store(field: str, value: Any) -> None:
                state[field] = str(value or "")

            base = ft.TextField(
                label="Base area",
                width=130,
                value=state.get("base") or "",
                hint_text="e.g. 8-0-0",
                text_size=12,
                dense=True,
                key=f"jeem_{kind}_calc_base_{wanda_index}_{item_index}",
                on_change=(
                    lambda event: store("base", event.control.value)
                ),
            )
            operation = ft.Dropdown(
                label="Operation",
                width=120,
                text_size=12,
                dense=True,
                value=state.get("op") or "subtract",
                options=[
                    ft.dropdown.Option("add", "Add"),
                    ft.dropdown.Option("subtract", "Subtract"),
                ],
                key=f"jeem_{kind}_calc_op_{wanda_index}_{item_index}",
                on_select=(
                    lambda event: store("op", event.control.value)
                ),
            )
            amount = ft.TextField(
                label="Amount",
                width=130,
                value=state.get("amount") or "",
                hint_text="e.g. 1k10m",
                text_size=12,
                dense=True,
                key=f"jeem_{kind}_calc_amount_{wanda_index}_{item_index}",
                on_change=(
                    lambda event: store("amount", event.control.value)
                ),
            )
            apply_button = ft.TextButton(
                "Apply",
                key=f"jeem_{kind}_calc_apply_{wanda_index}_{item_index}",
                on_click=(
                    lambda _, wi=wanda_index, ii=item_index, k=kind:
                    _calc_apply(k, wi, ii)
                ),
            )
            return ft.Row(
                [base, operation, amount, apply_button],
                wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )

        def _calc_toggle(
            kind: str, wanda_index: int, item_index: int, value: bool,
        ) -> None:
            key = (kind, wanda_index, item_index)
            if value:
                calc_mode.add(key)
            else:
                calc_mode.discard(key)
            # Rebuild the inputs from the current area text each time the
            # calculator is opened, so the base is never stale.
            calc_state.pop(key, None)
            _render()
            page.update()

        def _calc_apply(kind: str, wanda_index: int, item_index: int) -> None:
            key = (kind, wanda_index, item_index)
            state = calc_state.get(key) or {}
            try:
                result = calculate_area_change(
                    state.get("base"),
                    state.get("op") or "subtract",
                    state.get("amount"),
                )
            except NaqshaJeemError as exc:
                dialog_status.value = f"Could not calculate the area: {exc}"
                page.update()
                return
            text = area_entry_text(result)
            if kind == "owner":
                _set_owner_text(wanda_index, item_index, text)
            else:
                _set_part_text(wanda_index, item_index, "area_text", text)
            calc_state[key] = {
                "base": text,
                "op": state.get("op") or "subtract",
                "amount": "",
            }
            _render()
            page.update()

        def _auto_generate_wanda(_=None) -> None:
            plan = draft_state["value"] or {"wandas": []}
            new_wanda = build_auto_wanda(
                plan,
                record.get("owner_rows") or [],
                record.get("land_rows") or [],
                wanda_no=str(len(plan.get("wandas") or []) + 1),
                ownership_unit=str(
                    settings_state["value"].get("wanda_ownership_unit")
                    or "kmf"
                ),
            )
            if not new_wanda["owners"] and not new_wanda["land_parts"]:
                dialog_status.value = (
                    "Nothing remains to add: every owner and land row is "
                    "already fully assigned."
                )
                page.update()
                return
            plan.setdefault("wandas", []).append(new_wanda)
            _mark_dirty()
            _render()
            dialog_status.value = (
                "Added a Wanda from the remaining ownership and land area. "
                "Review and adjust it before saving."
            )
            page.update()

        # -- draft edit handlers -------------------------------------------
        def _set_note(value: str) -> None:
            draft_state["value"]["note"] = value
            _mark_dirty()

        def _set_wanda_text(
            wanda_index: int, field: str, value: str,
        ) -> None:
            draft_state["value"]["wandas"][wanda_index][field] = value
            _mark_dirty()

        def _set_owner_id(
            wanda_index: int, owner_index: int, value: str,
        ) -> None:
            owner = draft_state["value"]["wandas"][wanda_index][
                "owners"
            ][owner_index]
            try:
                owner_id = int(value) if value else None
            except (TypeError, ValueError):
                owner_id = None
            owner["owner_row_id"] = owner_id
            if owner_id is not None:
                saved = owner_by_id.get(owner_id) or {}
                owner["ownership_text"] = _input_area_text(
                    saved,
                    str(
                        settings_state["value"].get("wanda_ownership_unit")
                        or "kmf"
                    ),
                )
                owner["ownership_marla"] = _exact_area(
                    saved.get("area_marla")
                )
            else:
                owner["ownership_marla"] = None
            calc_mode.discard(("owner", wanda_index, owner_index))
            calc_state.pop(("owner", wanda_index, owner_index), None)
            _mark_dirty()
            _render()
            page.update()

        def _set_owner_text(
            wanda_index: int, owner_index: int, value: str,
        ) -> None:
            owner = draft_state["value"]["wandas"][wanda_index][
                "owners"
            ][owner_index]
            owner["ownership_text"] = value
            owner["ownership_marla"] = _draft_area(value)
            _mark_dirty()
            _refresh_live_totals()
            page.update()

        def _set_owner_override(
            wanda_index: int, owner_index: int, value: bool,
        ) -> None:
            draft_state["value"]["wandas"][wanda_index][
                "owners"
            ][owner_index]["allow_exceed_ownership"] = bool(value)
            _mark_dirty()
            _render()
            page.update()

        def _set_part_id(
            wanda_index: int, part_index: int, value: str,
        ) -> None:
            part = draft_state["value"]["wandas"][wanda_index][
                "land_parts"
            ][part_index]
            try:
                land_id = int(value) if value else None
            except (TypeError, ValueError):
                land_id = None
            part["land_row_id"] = land_id
            if land_id is not None:
                saved = land_by_id.get(land_id) or {}
                part["area_text"] = _input_area_text(
                    saved,
                    str(
                        settings_state["value"].get("wanda_ownership_unit")
                        or "kmf"
                    ),
                )
                part["area_marla"] = _exact_area(saved.get("area_marla"))
            else:
                part["area_marla"] = None
            calc_mode.discard(("land", wanda_index, part_index))
            calc_state.pop(("land", wanda_index, part_index), None)
            _mark_dirty()
            _render()
            page.update()

        def _set_part_text(
            wanda_index: int, part_index: int, field: str, value: str,
        ) -> None:
            part = draft_state["value"]["wandas"][wanda_index][
                "land_parts"
            ][part_index]
            part[field] = value
            if field == "area_text":
                part["area_marla"] = _draft_area(value)
            _mark_dirty()
            _refresh_live_totals()
            page.update()

        def _add_wanda(_=None) -> None:
            wandas = draft_state["value"]["wandas"]
            wandas.append({
                "wanda_no": str(len(wandas) + 1),
                "name": "",
                "owners": [_empty_owner()],
                "land_parts": [_empty_part()],
            })
            _mark_dirty()
            _render()
            page.update()

        def _remove_wanda(wanda_index: int) -> None:
            wandas = draft_state["value"]["wandas"]
            if len(wandas) <= MINIMUM_WANDAS:
                dialog_status.value = (
                    f"A Jeem plan needs at least {MINIMUM_WANDAS} wandas."
                )
                page.update()
                return
            del wandas[wanda_index]
            _mark_dirty()
            _render()
            page.update()

        def _add_owner(wanda_index: int) -> None:
            draft_state["value"]["wandas"][wanda_index]["owners"].append(
                _empty_owner()
            )
            _mark_dirty()
            _render()
            page.update()

        def _remove_owner(wanda_index: int, owner_index: int) -> None:
            draft_state["value"]["wandas"][wanda_index]["owners"].pop(
                owner_index
            )
            _mark_dirty()
            _render()
            page.update()

        def _add_part(wanda_index: int) -> None:
            draft_state["value"]["wandas"][wanda_index]["land_parts"].append(
                _empty_part()
            )
            _mark_dirty()
            _render()
            page.update()

        def _remove_part(wanda_index: int, part_index: int) -> None:
            draft_state["value"]["wandas"][wanda_index]["land_parts"].pop(
                part_index
            )
            _mark_dirty()
            _render()
            page.update()

        # -- editor rendering ----------------------------------------------
        def _owner_editor(
            wanda: dict[str, Any], wanda_index: int,
            owner: dict[str, Any], owner_index: int,
        ) -> ft.Control:
            settings = settings_state["value"]
            selected = owner.get("owner_row_id")
            remaining_maps = remaining_state.get("value") or []
            remaining_now = (
                remaining_maps[wanda_index]
                if wanda_index < len(remaining_maps) else {}
            )
            used_in_wanda = {
                row.get("owner_row_id")
                for row in wanda.get("owners") or []
                if row.get("owner_row_id") not in (None, "")
            }
            options: list[ft.dropdown.Option] = []
            for saved in record.get("owner_rows") or []:
                saved_id = saved.get("id")
                remaining = remaining_now.get(saved_id)
                fully_used = remaining is not None and remaining <= 0
                duplicate = saved_id in used_in_wanda and saved_id != selected
                disabled = duplicate or (fully_used and saved_id != selected)
                label = _owner_label(saved)
                if remaining is not None:
                    label = (
                        f"{label} · remaining "
                        f"{format_jeem_area(remaining, settings)}"
                    )
                if fully_used and saved_id != selected:
                    label = f"{label} · fully used"
                elif duplicate:
                    label = f"{label} · already in this Wanda"
                if fully_used and saved_id != selected:
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                        content=ft.Text(label, size=12, color="#B91C1C"),
                    ))
                elif duplicate:
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                        content=ft.Text(label, size=12, color="#94A3B8"),
                    ))
                else:
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                    ))
            dropdown = ft.Dropdown(
                label="Saved owner",
                width=340,
                value=str(selected) if selected else None,
                options=options,
                enable_filter=True,
                key=f"jeem_owner_select_{wanda_index}_{owner_index}",
                on_select=(
                    lambda event, wi=wanda_index, oi=owner_index:
                    _set_owner_id(wi, oi, event.control.value)
                ),
            )
            area = ft.TextField(
                label=jeem_heading_for("ownership_area", settings),
                width=150,
                value=_area_box_text(
                    _owner_area(owner),
                    owner.get("ownership_text") or "",
                    str(settings.get("wanda_ownership_unit") or "kmf"),
                ),
                hint_text="4-0-0, 1k10m, 10f, 1-10",
                text_size=12,
                dense=True,
                key=f"jeem_owner_area_{wanda_index}_{owner_index}",
                on_change=(
                    lambda event, wi=wanda_index, oi=owner_index:
                    _set_owner_text(wi, oi, event.control.value)
                ),
                on_blur=_rebuild,
            )
            override = ft.Checkbox(
                label="Allow exceeding remaining here",
                value=bool(owner.get("allow_exceed_ownership")),
                key=f"jeem_owner_override_{wanda_index}_{owner_index}",
                tooltip=(
                    "Default OFF. Check only when this owner may receive more "
                    "area in this Wanda than the Alif ownership still free."
                ),
                on_change=(
                    lambda event, wi=wanda_index, oi=owner_index:
                    _set_owner_override(wi, oi, bool(event.control.value))
                ),
            )
            hint_value = ""
            hint_color = "#64748B"
            if selected in owner_by_id:
                remaining = remaining_now.get(selected)
                entered = _owner_area(owner)
                if remaining is not None and entered is not None:
                    if entered > remaining:
                        over_by = entered - remaining
                        if bool(owner.get("allow_exceed_ownership")):
                            hint_value = (
                                f"Over this Wanda's remaining "
                                f"{format_jeem_area(remaining, settings)} by "
                                f"{format_jeem_area(over_by, settings)} "
                                "(allowed by override)."
                            )
                            hint_color = "#B45309"
                        else:
                            hint_value = (
                                f"Entered {format_jeem_area(entered, settings)} "
                                "exceeds this Wanda's remaining "
                                f"{format_jeem_area(remaining, settings)}. "
                                "Reduce the area or check the override."
                            )
                            hint_color = "#B91C1C"
                    else:
                        hint_value = (
                            "Remaining for this Wanda: "
                            f"{format_jeem_area(remaining, settings)}"
                        )
                        hint_color = (
                            "#166534" if remaining > 0 else "#64748B"
                        )
                elif remaining is not None:
                    hint_value = (
                        "Remaining for this Wanda: "
                        f"{format_jeem_area(remaining, settings)}"
                    )
            hint = ft.Text(
                hint_value, size=11, color=hint_color, selectable=True,
            )
            calc_key = ("owner", wanda_index, owner_index)
            calc_toggle = ft.Checkbox(
                label="Add / subtract area",
                value=calc_key in calc_mode,
                key=f"jeem_owner_calc_{wanda_index}_{owner_index}",
                tooltip=(
                    "Open a base area and an Add/Subtract amount. Applying "
                    "the result replaces this owner's area."
                ),
                on_change=(
                    lambda event, wi=wanda_index, oi=owner_index:
                    _calc_toggle(
                        "owner", wi, oi, bool(event.control.value)
                    )
                ),
            )
            share_value = (
                format_owner_share(owner_by_id.get(selected), settings)
                if selected not in (None, "") else ""
            )
            share_text = ft.Text(
                f"{jeem_heading_for('share', settings)}: "
                f"{share_value or '—'}",
                size=11, color="#475569", selectable=True,
                key=f"jeem_owner_share_{wanda_index}_{owner_index}",
            )
            controls: list[ft.Control] = [
                ft.Row([
                    dropdown,
                    area,
                    share_text,
                    override,
                    ft.TextButton(
                        "Remove",
                        key=f"jeem_owner_remove_{wanda_index}_{owner_index}",
                        on_click=(
                            lambda _, wi=wanda_index, oi=owner_index:
                            _remove_owner(wi, oi)
                        ),
                    ),
                ], wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                hint,
                calc_toggle,
            ]
            if calc_key in calc_mode:
                controls.append(_calc_controls(
                    "owner", wanda_index, owner_index,
                    str(owner.get("ownership_text") or ""),
                ))
            return ft.Column(controls, spacing=2)

        def _part_editor(
            wanda: dict[str, Any], wanda_index: int,
            part: dict[str, Any], part_index: int,
        ) -> ft.Control:
            settings = settings_state["value"]
            selected = part.get("land_row_id")
            remaining_maps = land_remaining_state.get("value") or []
            remaining_now = (
                remaining_maps[wanda_index]
                if wanda_index < len(remaining_maps) else {}
            )
            other_parts = [
                other for index, other in enumerate(
                    wanda.get("land_parts") or []
                )
                if index != part_index
            ]
            used_by_others: dict[int, Decimal] = {}
            duplicate_ids = {
                other.get("land_row_id")
                for other in other_parts
                if other.get("land_row_id") not in (None, "")
            }
            for other in other_parts:
                other_id = other.get("land_row_id")
                if other_id in (None, ""):
                    continue
                other_amount = _draft_area(other.get("area_text"))
                if other_amount is None:
                    continue
                used_by_others[other_id] = (
                    used_by_others.get(other_id, Decimal("0")) + other_amount
                )
            options: list[ft.dropdown.Option] = []
            for saved in record.get("land_rows") or []:
                saved_id = saved.get("id")
                remaining = remaining_now.get(saved_id)
                available = (
                    remaining - used_by_others.get(saved_id, Decimal("0"))
                    if remaining is not None else None
                )
                if available is not None and available < 0:
                    available = Decimal("0")
                fully_used = available is not None and available <= 0
                duplicate = saved_id in duplicate_ids
                disabled = (
                    saved_id != selected and (duplicate or fully_used)
                )
                label = _land_label(saved)
                if available is not None:
                    label = (
                        f"{label} · remaining "
                        f"{format_jeem_area(available, settings)}"
                    )
                if duplicate:
                    label = f"{label} · already in this Wanda"
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                        content=ft.Text(label, size=12, color="#94A3B8"),
                    ))
                elif fully_used and saved_id != selected:
                    label = f"{label} · fully used in this Wanda"
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                        content=ft.Text(label, size=12, color="#B91C1C"),
                    ))
                else:
                    options.append(ft.dropdown.Option(
                        key=str(saved_id), text=label, disabled=disabled,
                    ))
            dropdown = ft.Dropdown(
                label="Saved land row",
                width=380,
                value=str(selected) if selected else None,
                options=options,
                enable_filter=True,
                key=f"jeem_land_select_{wanda_index}_{part_index}",
                on_select=(
                    lambda event, wi=wanda_index, pi=part_index:
                    _set_part_id(wi, pi, event.control.value)
                ),
            )
            label = ft.TextField(
                label=jeem_heading_for("part_label", settings),
                width=120,
                value=str(part.get("part_label") or ""),
                hint_text="e.g. 1/1",
                text_size=12,
                dense=True,
                key=f"jeem_part_label_{wanda_index}_{part_index}",
                on_change=(
                    lambda event, wi=wanda_index, pi=part_index:
                    _set_part_text(
                        wi, pi, "part_label", event.control.value
                    )
                ),
            )
            area = ft.TextField(
                label=jeem_heading_for("land_area", settings),
                width=150,
                value=str(part.get("area_text") or ""),
                hint_text="4-0-0, 1k10m, 10f, 1-10",
                text_size=12,
                dense=True,
                key=f"jeem_land_area_{wanda_index}_{part_index}",
                on_change=(
                    lambda event, wi=wanda_index, pi=part_index:
                    _set_part_text(wi, pi, "area_text", event.control.value)
                ),
                on_blur=_rebuild,
            )
            hint_value = ""
            hint_color = "#64748B"
            current_label = str(part.get("part_label") or "").strip()
            if selected in land_by_id:
                remaining = remaining_now.get(selected)
                entered = _part_area(part)
                available_for_part = None
                if remaining is not None:
                    available_for_part = remaining - used_by_others.get(
                        selected, Decimal("0")
                    )
                if available_for_part is not None and entered is not None:
                    if entered > available_for_part:
                        hint_value = (
                            f"Entered {format_jeem_area(entered, settings)} "
                            "exceeds the area available for this Wanda "
                            f"({format_jeem_area(available_for_part, settings)}"
                            ")."
                        )
                        hint_color = "#B91C1C"
                    else:
                        hint_value = (
                            "Available for this part: "
                            f"{format_jeem_area(available_for_part, settings)}"
                        )
                        hint_color = (
                            "#166534" if available_for_part > 0 else "#64748B"
                        )
                elif available_for_part is not None:
                    hint_value = (
                        "Available for this part: "
                        f"{format_jeem_area(available_for_part, settings)}"
                    )
            if current_label and any(
                str(other.get("part_label") or "").strip().casefold()
                == current_label.casefold()
                and other.get("land_row_id") == selected
                for other in other_parts
            ):
                hint_value = (
                    f"{hint_value} This part label is already used in this "
                    "Wanda."
                ).strip()
                hint_color = "#B91C1C"
            if selected in duplicate_ids:
                hint_value = (
                    f"{hint_value} This land row is already used by another "
                    "part in this Wanda."
                ).strip()
                hint_color = "#B91C1C"
            hint = ft.Text(
                hint_value, size=11, color=hint_color, selectable=True,
            )
            calc_key = ("land", wanda_index, part_index)
            calc_toggle = ft.Checkbox(
                label="Add / subtract area",
                value=calc_key in calc_mode,
                key=f"jeem_land_calc_{wanda_index}_{part_index}",
                tooltip=(
                    "Open a base area and an Add/Subtract amount. Applying "
                    "the result replaces this land part's area."
                ),
                on_change=(
                    lambda event, wi=wanda_index, pi=part_index:
                    _calc_toggle(
                        "land", wi, pi, bool(event.control.value)
                    )
                ),
            )
            controls: list[ft.Control] = [
                ft.Row([
                    dropdown,
                    label,
                    area,
                    ft.TextButton(
                        "Remove",
                        key=f"jeem_part_remove_{wanda_index}_{part_index}",
                        on_click=(
                            lambda _, wi=wanda_index, pi=part_index:
                            _remove_part(wi, pi)
                        ),
                    ),
                ], wrap=True, spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                hint,
                calc_toggle,
            ]
            if calc_key in calc_mode:
                controls.append(_calc_controls(
                    "land", wanda_index, part_index,
                    str(part.get("area_text") or ""),
                ))
            return ft.Column(controls, spacing=2)

        def _wanda_editor(
            wanda: dict[str, Any], wanda_index: int,
        ) -> ft.Control:
            settings = settings_state["value"]
            header = ft.Row([
                ft.TextField(
                    label=jeem_heading_for("wanda_no", settings),
                    width=130,
                    value=str(wanda.get("wanda_no") or ""),
                    text_size=12,
                    dense=True,
                    key=f"jeem_wanda_no_{wanda_index}",
                    on_change=(
                        lambda event, wi=wanda_index:
                        _set_wanda_text(
                            wi, "wanda_no", event.control.value
                        )
                    ),
                ),
                ft.TextField(
                    label=jeem_heading_for("wanda_name", settings),
                    width=260,
                    value=str(wanda.get("name") or ""),
                    text_size=12,
                    dense=True,
                    key=f"jeem_wanda_name_{wanda_index}",
                    on_change=(
                        lambda event, wi=wanda_index:
                        _set_wanda_text(
                            wi, "name", event.control.value
                        )
                    ),
                ),
                ft.TextButton(
                    "Remove Wanda",
                    on_click=(
                        lambda _, wi=wanda_index: _remove_wanda(wi)
                    ),
                ),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)

            owner_controls: list[ft.Control] = [
                ft.Text(
                    "Owners in this Wanda", size=12,
                    weight=ft.FontWeight.BOLD, color="#334155",
                ),
            ]
            owner_controls.extend(
                _owner_editor(wanda, wanda_index, owner, owner_index)
                for owner_index, owner in enumerate(
                    wanda.get("owners") or []
                )
            )
            owner_controls.append(ft.TextButton(
                "Add owner", on_click=(
                    lambda _, wi=wanda_index: _add_owner(wi)
                ),
            ))

            part_controls: list[ft.Control] = [
                ft.Text(
                    "Land parts in this Wanda", size=12,
                    weight=ft.FontWeight.BOLD, color="#334155",
                ),
            ]
            part_controls.extend(
                _part_editor(wanda, wanda_index, part, part_index)
                for part_index, part in enumerate(
                    wanda.get("land_parts") or []
                )
            )
            part_controls.append(ft.TextButton(
                "Add land part", on_click=(
                    lambda _, wi=wanda_index: _add_part(wi)
                ),
            ))

            live = ft.Text(
                "", size=11, color="#64748B", selectable=True,
                key=f"jeem_wanda_live_{wanda_index}",
            )
            wanda_live[wanda_index] = live
            return ft.Container(
                ft.Column([
                    header,
                    *owner_controls,
                    ft.Divider(height=1),
                    *part_controls,
                    live,
                ], spacing=6),
                padding=10,
                bgcolor="#FFFFFF",
                border=ft.Border.all(1, "#E2E8F0"),
                border_radius=8,
            )

        def _validation_area(
            entry: dict[str, Any], key: str, settings: dict[str, Any],
        ) -> str:
            value = entry.get(f"{key}_marla")
            if value is not None:
                return format_jeem_area(value, settings)
            return entry.get(f"{key}_text") or "—"

        def _validation_controls() -> list[ft.Control]:
            settings = settings_state["value"]
            controls: list[ft.Control] = [grand_live]
            validation = validation_state["value"]
            if not validation:
                controls.append(ft.Text(
                    "Live totals update as you type. Save the plan to run the "
                    "Wanda, split, owner-limit, and grand-total checks.",
                    size=11, color="#64748B",
                ))
                return controls
            if validation.get("ok"):
                controls.append(ft.Text(
                    "All Jeem checks passed.", size=12,
                    weight=ft.FontWeight.BOLD, color="#166534",
                ))
            else:
                controls.append(ft.Text(
                    "Blocking problems remain. Fix them and save the plan "
                    "before creating the snapshot.",
                    size=12, weight=ft.FontWeight.BOLD, color="#B91C1C",
                ))
            totals = validation.get("totals") or {}
            controls.append(ft.Text(
                f"{jeem_heading_for('grand_owner_total', settings)}: "
                f"{_validation_area(totals, 'grand_owner_total', settings)} · "
                f"{jeem_heading_for('grand_land_total', settings)}: "
                f"{_validation_area(totals, 'grand_land_total', settings)} · "
                f"{jeem_heading_for('khewat_total', settings)}: "
                f"{_validation_area(totals, 'khewat_land_total', settings)} · "
                f"{jeem_heading_for('difference', settings)}: "
                f"{_validation_area(totals, 'difference', settings)}",
                size=12, weight=ft.FontWeight.BOLD, color="#1E293B",
                selectable=True,
            ))
            for wanda in validation.get("wandas") or []:
                valid = wanda.get("status") == "valid"
                controls.append(ft.Text(
                    f"Wanda {wanda.get('wanda_no')}: "
                    f"{jeem_heading_for('owner_total', settings)} "
                    f"{_validation_area(wanda, 'owner_total', settings)} · "
                    f"{jeem_heading_for('land_total', settings)} "
                    f"{_validation_area(wanda, 'land_total', settings)} · "
                    f"{jeem_heading_for('difference', settings)} "
                    f"{_validation_area(wanda, 'difference', settings)} · "
                    f"{wanda.get('status')}",
                    size=11,
                    color="#166534" if valid else "#B91C1C",
                    selectable=True,
                ))
            issues = list(validation.get("issues") or [])
            if issues:
                controls.append(ft.Text(
                    "Checkage issues", size=12,
                    weight=ft.FontWeight.BOLD, color="#B91C1C",
                ))
                for issue in issues[:60]:
                    severity = str(issue.get("severity") or "")
                    if severity == "error" or issue.get("red"):
                        color = "#B91C1C"
                    else:
                        color = "#B45309"
                    controls.append(ft.Text(
                        f"• {issue.get('message') or ''}", size=11,
                        color=color, selectable=True,
                    ))
                if len(issues) > 60:
                    controls.append(ft.Text(
                        f"… and {len(issues) - 60} more issue(s).",
                        size=11, color="#B91C1C",
                    ))
            return controls

        def _settings_row() -> ft.Row:
            settings = settings_state["value"]
            return ft.Row([
                ft.Checkbox(
                    label="Allow one owner in multiple wandas",
                    value=bool(settings.get("allow_multi_wanda_owners")),
                    on_change=toggle_multi_wanda,
                ),
                ft.Checkbox(
                    label="Limit owners to original Alif ownership",
                    value=bool(settings.get("enforce_ownership_limit")),
                    on_change=toggle_ownership_limit,
                ),
                ft.Checkbox(
                    label="Show previous status",
                    value=bool(settings.get("show_previous_status")),
                    on_change=toggle_previous_status,
                ),
                ft.Dropdown(
                    label="Jeem heading language",
                    value=settings.get("heading_language") or "urdu",
                    width=190,
                    options=[
                        ft.dropdown.Option("urdu", "Urdu"),
                        ft.dropdown.Option("english", "English"),
                        ft.dropdown.Option("both", "Urdu / English"),
                    ],
                    on_select=change_heading_language,
                ),
                ft.Dropdown(
                    label="Area display unit",
                    value=settings.get("area_format") or "kmf",
                    width=230,
                    options=[
                        ft.dropdown.Option(key, JEEM_AREA_FORMAT_LABELS[key])
                        for key in JEEM_AREA_FORMATS
                    ],
                    on_select=change_area_format,
                ),
                ft.Dropdown(
                    label="Wanda ownership unit",
                    value=settings.get("wanda_ownership_unit") or "kmf",
                    width=230,
                    options=[
                        ft.dropdown.Option(
                            key, AREA_DISPLAY_UNIT_LABELS.get(key, key),
                        )
                        for key in AREA_DISPLAY_UNITS
                    ],
                    on_select=change_wanda_ownership_unit,
                ),
                ft.Dropdown(
                    label="Wanda share unit",
                    value=settings.get("wanda_share_unit") or "kmf",
                    width=230,
                    options=[
                        ft.dropdown.Option(
                            key, AREA_DISPLAY_UNIT_LABELS.get(key, key),
                        )
                        for key in AREA_DISPLAY_UNITS
                    ],
                    on_select=change_wanda_share_unit,
                ),
                ft.Dropdown(
                    label="Export area unit",
                    value=settings.get("export_area_format") or "kmf",
                    width=230,
                    options=[
                        ft.dropdown.Option(
                            key, AREA_DISPLAY_UNIT_LABELS.get(key, key),
                        )
                        for key in AREA_DISPLAY_UNITS
                    ],
                    on_select=change_export_area_format,
                ),
                ft.OutlinedButton(
                    "Correct area units",
                    on_click=correct_area_units,
                    tooltip=(
                        "Rewrite every owner and land-part area box in the "
                        "selected Wanda ownership unit without changing the "
                        "stored area value."
                    ),
                ),
                ft.TextButton(
                    "Edit status headings…",
                    on_click=open_status_headings_dialog,
                ),
                ft.OutlinedButton(
                    "PDF page setup…",
                    on_click=lambda _=None: _open_pdf_page_setup_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF fonts…",
                    tooltip=(
                        "Choose the saved heading, table heading, body, and "
                        "footer fonts and sizes for the Jeem PDF."
                    ),
                    on_click=lambda _=None: _open_pdf_fonts_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Columns…",
                    tooltip=(
                        "Hide selected columns in the Jeem on-screen summary "
                        "tables, Excel, and PDF. Editable Wanda entry rows "
                        "keep every field."
                    ),
                    on_click=lambda _=None: _open_columns_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        groups=_jeem_pdf_column_group_list(
                            settings_state["value"],
                        ),
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF columns…",
                    tooltip="Leave selected columns out of the Jeem PDF only.",
                    on_click=lambda _=None: _open_pdf_columns_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        groups=_jeem_pdf_column_group_list(
                            settings_state["value"],
                        ),
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "Top heading…",
                    tooltip=(
                        "Edit the PDF top heading or reuse a saved template."
                    ),
                    on_click=lambda _=None: _open_top_heading_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Jeem",
                        default_title="Naqsha Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF header…",
                    tooltip=(
                        "Show, hide, or edit the PDF header details."
                    ),
                    on_click=lambda _=None: _open_pdf_header_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Jeem",
                        default_disclaimer=JEEM_EXPORT_DISCLAIMER,
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF layout…",
                    tooltip=(
                        "Choose the Jeem section arrangement and reading "
                        "direction."
                    ),
                    on_click=lambda _=None: _open_pdf_layout_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
                ft.OutlinedButton(
                    "PDF formats…",
                    tooltip=(
                        "Save, apply, or delete a full Jeem PDF setup and "
                        "arrangement."
                    ),
                    on_click=lambda _=None: _open_pdf_formats_dialog(
                        page,
                        get_settings=lambda: settings_state["value"],
                        on_save=_persist_settings,
                        form="jeem",
                        form_label="Jeem",
                        page_rtl=page_rtl,
                    ),
                ),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def _snapshot_text() -> ft.Text:
            snapshot = snapshot_state["value"]
            if snapshot:
                stamp = (
                    snapshot.get("updated_at")
                    or snapshot.get("created_at") or "—"
                )
                return ft.Text(
                    f"Frozen Jeem snapshot saved: {stamp}", size=11,
                    color="#475569", selectable=True,
                )
            return ft.Text(
                "No frozen Jeem snapshot exists for this khewat yet. "
                "Create one before exporting a PDF or Excel workbook.",
                size=11, color="#64748B",
            )

        def _action_row() -> ft.Row:
            return ft.Row([
                ft.FilledButton("Save plan", on_click=save_plan),
                ft.OutlinedButton(
                    "Create / refresh snapshot", on_click=create_snapshot,
                ),
                ft.OutlinedButton(
                    "Save Jeem PDF…", on_click=save_jeem_pdf,
                ),
                ft.OutlinedButton(
                    "Save Jeem Excel…", on_click=save_jeem_excel,
                ),
                ft.OutlinedButton("Edit grid...", on_click=open_jeem_grid_editor),
                ft.OutlinedButton("Print Jeem", on_click=print_jeem),
                ft.TextButton("Delete plan…", on_click=confirm_delete_plan),
            ], wrap=True, spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def _status_mini_cell(value: Any, width: int) -> ft.Container:
            return ft.Container(ft.Text(
                str(value if value not in (None, "") else "—"),
                size=10, color="#1E293B", max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            ), width=width, padding=ft.Padding(6, 4, 6, 4))

        def _status_mini_table(
            title: str, headers: list[str], rows: list[list[Any]],
            widths: list[int],
            *,
            keys: list[str] | tuple[str, ...] | None = None,
            group: str | None = None,
        ) -> ft.Column:
            if keys is not None and group is not None:
                hidden = normalize_hidden_columns(
                    (settings_state["value"] or {}).get("hidden_columns"),
                ).get(group, [])
                keep = filter_column_indices(keys, hidden)
                if not keep:
                    return ft.Column([
                        ft.Text(
                            title, size=10, weight=ft.FontWeight.BOLD,
                            color="#475569",
                        ),
                        ft.Text(
                            "All columns are hidden for this table.",
                            size=10, color="#64748B",
                        ),
                    ], spacing=1)
                headers = [
                    headers[index] for index in keep
                    if index < len(headers)
                ]
                widths = [
                    widths[index] for index in keep
                    if index < len(widths)
                ]
                rows = [
                    [
                        row[index] if index < len(row) else ""
                        for index in keep
                    ]
                    for row in rows
                ]
            controls: list[ft.Control] = [ft.Text(
                title, size=10, weight=ft.FontWeight.BOLD, color="#475569",
            )]
            if headers:
                controls.append(ft.Container(ft.Row(
                    [_status_mini_cell(label, width)
                     for label, width in zip(headers, widths)],
                    spacing=0,
                ), bgcolor="#E2E8F0", border_radius=4))
            for index, row in enumerate(rows):
                controls.append(ft.Container(ft.Row(
                    [_status_mini_cell(value, width)
                     for value, width in zip(row, widths)],
                    spacing=0,
                ), bgcolor="#FFFFFF" if index % 2 == 0 else "#F8FAFC",
                    border_radius=3))
            return ft.Column(controls, spacing=1)

        def _previous_area(value: Any, settings: dict[str, Any]) -> str:
            if value is None or value == "":
                return ""
            try:
                return format_jeem_area(Decimal(str(value)), settings)
            except Exception:
                return str(value)

        def _editor_panel(
            header_row: ft.Control, plan_column: ft.Column,
        ) -> ft.Container:
            """The editable Wanda plan (kept outside the A/B/C/D area)."""
            settings = settings_state["value"]
            return ft.Container(
                ft.Column([
                    ft.Text(
                        jeem_heading_for("current_status", settings),
                        size=12, weight=ft.FontWeight.BOLD,
                        color="#1F4E78",
                    ),
                    ft.Text(
                        "Editable Wanda plan", size=10, color="#64748B",
                    ),
                    header_row,
                    plan_column,
                ], spacing=6),
                padding=10,
                border=ft.Border.all(1, "#CBD5E1"),
                border_radius=8,
            )

        def _status_sections() -> ft.Control:
            """Build the read-only A/B/C/D summary sections."""
            settings = settings_state["value"]
            language = settings.get("heading_language") or "english"
            current_heading = jeem_heading_for("current_status", settings)
            previous_heading = jeem_heading_for("previous_status", settings)

            current_owner_rows: list[list[Any]] = []
            current_land_rows: list[list[Any]] = []
            owner_total = Decimal("0")
            land_total = Decimal("0")
            for wanda in (draft_state["value"] or {}).get("wandas") or []:
                wanda_no = str(wanda.get("wanda_no") or "")
                for owner in wanda.get("owners") or []:
                    saved = owner_by_id.get(owner.get("owner_row_id")) or {}
                    area_value = _owner_area(owner)
                    if area_value is not None:
                        owner_total += area_value
                    current_owner_rows.append([
                        wanda_no,
                        saved.get("owner_name")
                        or saved.get("owner_name_raw") or "—",
                        _previous_area(area_value, settings)
                        or owner.get("ownership_text") or "",
                    ])
                for part in wanda.get("land_parts") or []:
                    saved = land_by_id.get(part.get("land_row_id")) or {}
                    area_value = _part_area(part)
                    if area_value is not None:
                        land_total += area_value
                    current_land_rows.append([
                        wanda_no,
                        saved.get("square_no") or "",
                        saved.get("killa_no") or "",
                        part.get("part_label")
                        or saved.get("killa_display") or "",
                        _previous_area(area_value, settings)
                        or part.get("area_text") or "",
                    ])

            current_owner_body = ft.Column([
                _status_mini_table(
                    jeem_heading_for("owner_name", settings),
                    [
                        jeem_heading_for("wanda_no", settings),
                        jeem_heading_for("owner_name", settings),
                        jeem_heading_for("ownership_area", settings),
                    ],
                    current_owner_rows, [55, 200, 105],
                    keys=("wanda_no", "owner_name", "ownership_area"),
                    group="current_owner",
                ),
                ft.Text(
                    f"{jeem_heading_for('grand_owner_total', settings)}: "
                    f"{_previous_area(owner_total, settings) or '—'}",
                    size=10, color="#475569", selectable=True,
                ),
            ], spacing=6)
            current_land_body = ft.Column([
                _status_mini_table(
                    jeem_heading_for("land_area", settings),
                    [
                        jeem_heading_for("wanda_no", settings),
                        jeem_heading_for("square_no", settings),
                        jeem_heading_for("killa_no", settings),
                        jeem_heading_for("part_label", settings),
                        jeem_heading_for("land_area", settings),
                    ],
                    current_land_rows, [50, 50, 50, 75, 95],
                    keys=JEEM_CURRENT_LAND_SUMMARY_KEYS,
                    group="current_land",
                ),
                ft.Text(
                    f"{jeem_heading_for('grand_land_total', settings)}: "
                    f"{_previous_area(land_total, settings) or '—'}",
                    size=10, color="#475569", selectable=True,
                ),
            ], spacing=6)

            previous_owner_rows = [
                [
                    owner.get("owner_name"),
                    owner.get("share_text_corrected")
                    or owner.get("share_text"),
                    _previous_area(owner.get("area_marla"), settings),
                ]
                for owner in record.get("owner_rows") or []
            ]
            previous_land_rows = [
                [
                    row.get("square_no"),
                    row.get("killa_no"),
                    row.get("land_type"),
                    _previous_area(row.get("area_marla"), settings),
                ]
                for row in record.get("land_rows") or []
            ]
            previous_owner_body = ft.Column([
                _status_mini_table(
                    jeem_heading_for("owner_name", settings),
                    [
                        jeem_heading_for("owner_name", settings),
                        jeem_heading_for("share", settings),
                        jeem_heading_for("ownership_area", settings),
                    ],
                    previous_owner_rows, [160, 70, 100],
                    keys=JEEM_PREVIOUS_OWNER_COLUMN_KEYS,
                    group="previous_owner",
                ),
            ], spacing=6)
            previous_land_body = ft.Column([
                _status_mini_table(
                    jeem_heading_for("land_area", settings),
                    [
                        jeem_heading_for("square_no", settings),
                        jeem_heading_for("killa_no", settings),
                        jeem_heading_for("land_type", settings),
                        jeem_heading_for("land_area", settings),
                    ],
                    previous_land_rows, [55, 55, 90, 100],
                    keys=JEEM_PREVIOUS_LAND_COLUMN_KEYS,
                    group="previous_land",
                ),
            ], spacing=6)

            sections = {
                "A": _status_section_shell(
                    "A", current_heading,
                    status_section_label("A", language),
                    current_owner_body, page_rtl=page_rtl,
                ),
                "B": _status_section_shell(
                    "B", current_heading,
                    status_section_label("B", language),
                    current_land_body, page_rtl=page_rtl,
                ),
                "C": _status_section_shell(
                    "C", previous_heading,
                    status_section_label("C", language),
                    previous_owner_body, page_rtl=page_rtl,
                ),
                "D": _status_section_shell(
                    "D", previous_heading,
                    status_section_label("D", language),
                    previous_land_body, page_rtl=page_rtl,
                ),
            }
            return _status_sections_area(
                settings=settings,
                sections=sections,
                page_rtl=page_rtl,
                on_change=_persist_settings,
                on_open_arrange=lambda _=None: _open_status_arrange_dialog(
                    page,
                    get_settings=lambda: settings_state["value"],
                    on_save=_persist_settings,
                    page_rtl=page_rtl,
                ),
            )

        def _render() -> None:
            remaining_state["value"] = remaining_by_wanda(
                draft_state["value"] or {},
                record.get("owner_rows") or [],
            )
            land_remaining_state["value"] = remaining_land_by_wanda(
                draft_state["value"] or {},
                record.get("land_rows") or [],
            )
            wanda_live.clear()
            plan_column.controls = [
                _wanda_editor(wanda, index)
                for index, wanda in enumerate(
                    draft_state["value"]["wandas"]
                )
            ]
            validation_column.controls = _validation_controls()
            note_field.value = str(draft_state["value"].get("note") or "")
            location_text = " · ".join(
                part for part in (
                    str(record.get("district") or ""),
                    str(record.get("tehsil") or ""),
                    str(record.get("qanoongoi") or ""),
                    str(record.get("mauza") or ""),
                    f"Khewat {record.get('khewat_no') or '—'}",
                    f"Khatoni {record.get('khatoni_no')}"
                    if record.get("khatoni_no") else "",
                ) if part
            )
            dialog_body.controls = [
                ft.Text(
                    location_text, size=12, weight=ft.FontWeight.BOLD,
                    color="#334155",
                ),
                ft.Text(
                    "Jeem is a manual Patwari partition plan built from the "
                    "saved owners and land rows. It needs at least "
                    f"{MINIMUM_WANDAS} Wandas. Split parts such as 1/1 and "
                    "1/2 must add back to the original parcel, and all "
                    "Wandas must equal the khewat total. No official rates "
                    "or legal rules are added.",
                    size=11, color="#64748B",
                ),
                _settings_row(),
                note_field,
                _editor_panel(
                    ft.Row([
                        ft.Text(
                            "Wanda plan", size=13,
                            weight=ft.FontWeight.BOLD, color="#1E293B",
                            expand=True,
                        ),
                        ft.TextButton(
                            "Auto-generate next Wanda",
                            on_click=_auto_generate_wanda,
                            tooltip=(
                                "Add a Wanda pre-filled with the ownership "
                                "and land area still unassigned, with the "
                                "next split part numbers. Review and edit it "
                                "before saving."
                            ),
                        ),
                        ft.TextButton("Add Wanda", on_click=_add_wanda),
                    ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    plan_column,
                ),
                _status_sections(),
                ft.Divider(),
                ft.Text(
                    "Checks and totals", size=13,
                    weight=ft.FontWeight.BOLD, color="#1E293B",
                ),
                validation_column,
                _snapshot_text(),
                _action_row(),
            ]
            _refresh_live_totals()

        # -- settings handlers ---------------------------------------------
        def _persist_settings(**changes) -> bool:
            try:
                updated = set_jeem_settings({
                    **settings_state["value"], **changes,
                })
            except Exception as exc:
                dialog_status.value = (
                    f"Could not save the Jeem setting: {exc}"
                )
                page.update()
                return False
            settings_state["value"] = updated
            if plan_state["value"] is not None:
                dirty_state["value"] = True
                try:
                    validation_state["value"] = validate_jeem_plan(
                        record["id"]
                    )
                except Exception:
                    validation_state["value"] = None
            _render()
            page.update()
            return True

        def toggle_multi_wanda(event) -> None:
            _persist_settings(
                allow_multi_wanda_owners=bool(event.control.value)
            )

        def toggle_ownership_limit(event) -> None:
            _persist_settings(
                enforce_ownership_limit=bool(event.control.value)
            )

        def change_heading_language(event) -> None:
            _persist_settings(
                heading_language=str(event.control.value or "urdu")
            )

        def change_area_format(event) -> None:
            _persist_settings(
                area_format=str(event.control.value or "kmf")
            )

        def change_wanda_ownership_unit(event) -> None:
            _persist_settings(
                wanda_ownership_unit=str(event.control.value or "kmf")
            )

        def change_wanda_share_unit(event) -> None:
            _persist_settings(
                wanda_share_unit=str(event.control.value or "kmf")
            )

        def toggle_previous_status(event) -> None:
            _persist_settings(
                show_previous_status=bool(event.control.value)
            )

        def change_export_area_format(event) -> None:
            _persist_settings(
                export_area_format=str(event.control.value or "kmf")
            )

        def correct_area_units(_=None) -> None:
            """Rewrite every plan area box in the selected ownership unit."""
            unit = str(
                settings_state["value"].get("wanda_ownership_unit") or "kmf"
            )
            corrected = 0
            skipped = 0
            for wanda in (draft_state["value"] or {}).get("wandas", []):
                for owner in wanda.get("owners") or []:
                    text = str(owner.get("ownership_text") or "").strip()
                    if not text:
                        continue
                    value = _owner_area(owner)
                    if value is None:
                        skipped += 1
                        continue
                    owner["ownership_text"] = area_entry_text(value, unit)
                    owner["ownership_marla"] = value
                    corrected += 1
                for part in wanda.get("land_parts") or []:
                    text = str(part.get("area_text") or "").strip()
                    if not text:
                        continue
                    value = _part_area(part)
                    if value is None:
                        skipped += 1
                        continue
                    part["area_text"] = area_entry_text(value, unit)
                    part["area_marla"] = value
                    corrected += 1
            _mark_dirty()
            _render()
            dialog_status.value = (
                f"Corrected {corrected} area box(es) to "
                f"{unit.upper() if unit == 'kmf' else unit}."
                + (f" {skipped} value(s) could not be read and were left "
                   "unchanged." if skipped else "")
            )
            page.update()

        def open_status_headings_dialog(_=None) -> None:
            headings = settings_state["value"].get("headings") or {}
            previous = headings.get("previous_status") or {}
            current = headings.get("current_status") or {}
            previous_en = ft.TextField(
                label="Previous status (English)", width=260,
                value=str(previous.get("en") or ""), text_size=12,
            )
            previous_ur = ft.TextField(
                label="Previous status (Urdu)", width=260,
                value=str(previous.get("ur") or ""), text_size=12,
            )
            current_en = ft.TextField(
                label="Current status (English)", width=260,
                value=str(current.get("en") or ""), text_size=12,
            )
            current_ur = ft.TextField(
                label="Current status (Urdu)", width=260,
                value=str(current.get("ur") or ""), text_size=12,
            )
            heading_status = ft.Text(
                "", size=11, color="#475569", selectable=True,
            )

            def save_headings(_=None) -> None:
                updated = dict(headings)
                updated["previous_status"] = {
                    "en": (previous_en.value or "").strip()
                    or "Previous status",
                    "ur": (previous_ur.value or "").strip()
                    or "سابقہ حالت",
                }
                updated["current_status"] = {
                    "en": (current_en.value or "").strip()
                    or "Current status",
                    "ur": (current_ur.value or "").strip()
                    or "موجودہ حالت",
                }
                if _persist_settings(headings=updated):
                    page.pop_dialog()
                    dialog_status.value = "Status headings saved."
                    page.update()

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Status headings"),
                content=ft.Column([
                    ft.Text(
                        "These headings appear above the previous and "
                        "current status blocks. Urdu is used when the "
                        "heading language is Urdu or Urdu / English.",
                        size=11, color="#64748B",
                    ),
                    ft.Row([previous_en, previous_ur], wrap=True, spacing=8),
                    ft.Row([current_en, current_ur], wrap=True, spacing=8),
                    heading_status,
                ], spacing=8, scroll=ft.ScrollMode.AUTO),
                actions=[
                    ft.TextButton(
                        "Cancel", on_click=lambda _: page.pop_dialog(),
                    ),
                    ft.FilledButton("Save headings", on_click=save_headings),
                ],
            ))

        # -- saving and outputs --------------------------------------------
        async def save_plan(_=None) -> None:
            try:
                saved = await asyncio.to_thread(
                    save_jeem_plan, record["id"], _draft_to_plan_data(),
                )
            except NaqshaJeemError as exc:
                dialog_status.value = (
                    f"Could not save the Jeem plan: {exc}"
                )
                page.update()
                return
            except Exception as exc:
                dialog_status.value = (
                    f"Could not save the Jeem plan: {exc}"
                )
                page.update()
                return
            validation = saved.get("validation") or {}
            plan_state["value"] = saved
            validation_state["value"] = validation
            draft_state["value"] = _draft_from_plan(saved)
            dirty_state["value"] = False
            _render()
            dialog_status.value = (
                "Jeem plan saved. All checks passed; you can create or "
                "refresh the snapshot."
                if validation.get("ok") else
                "Jeem plan saved as a draft. Review the blocking issues "
                "before creating the snapshot."
            )
            page.update()

        async def create_snapshot(_=None) -> None:
            if dirty_state["value"]:
                dialog_status.value = (
                    "Save the Jeem plan first, then create the snapshot."
                )
                page.update()
                return
            existed = snapshot_state["value"] is not None
            try:
                snapshot = await asyncio.to_thread(
                    create_or_refresh_jeem_snapshot, record["id"],
                )
            except NaqshaJeemError as exc:
                dialog_status.value = _format_ui_error('NAQ-957', 'create the Jeem snapshot', exc)
                page.update()
                return
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-957', 'create the Jeem snapshot', exc)
                page.update()
                return
            snapshot_state["value"] = snapshot
            load_snapshot(force=True)
            _render()
            dialog_status.value = (
                "Jeem snapshot refreshed from the saved plan and settings."
                if existed else
                "Jeem snapshot created from the saved plan and settings."
            )
            page.update()

        async def save_jeem_pdf(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Jeem snapshot first, then save its PDF."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_jeem_pdf, document,
                )
                destination = await _save_pdf_payload(
                    payload, jeem_pdf_filename(document),
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-958', 'create the Jeem PDF', exc)
                page.update()
                return
            dialog_status.value = (
                f"Jeem PDF saved to {destination}."
                if destination else "Jeem PDF save cancelled."
            )
            page.update()

        async def save_jeem_excel(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Jeem snapshot first, then save its Excel "
                    "workbook."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_jeem_excel, document,
                )
                destination = await _save_export_payload(
                    payload, jeem_excel_filename(document), kind="Excel",
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-959', 'create the Jeem Excel workbook', exc)
                page.update()
                return
            dialog_status.value = (
                f"Jeem Excel saved to {destination}."
                if destination else "Jeem Excel save cancelled."
            )
            page.update()

        def open_jeem_grid_editor(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = "Create the Jeem snapshot first, then open the grid editor."
                page.update()
                return
            document = snapshot.get("document") or {}

            def _get_workbook_bytes():
                return build_jeem_excel(document)

            async def _save_xlsx(payload, filename):
                return await _save_export_payload(payload, filename, kind="Excel")

            async def _save_pdf(payload, filename):
                return await _save_pdf_payload(payload, filename)

            _open_export_grid_editor_dialog(
                page,
                get_workbook_bytes=_get_workbook_bytes,
                default_filename=jeem_excel_filename(document),
                form_label="Jeem",
                page_rtl=page_rtl,
                save_excel_payload=_save_xlsx,
                save_pdf_payload=_save_pdf,
                format_ui_error=_format_ui_error,
                pdf_settings=document.get("settings") or settings_state["value"],
            )

        async def print_jeem(_=None) -> None:
            snapshot = snapshot_state["value"]
            if not snapshot:
                dialog_status.value = (
                    "Create the Jeem snapshot first, then print it."
                )
                page.update()
                return
            document = snapshot.get("document") or {}
            try:
                payload = await asyncio.to_thread(
                    build_jeem_pdf, document,
                )
                await asyncio.to_thread(
                    print_jeem_pdf, payload, "naqsha_jeem",
                )
            except Exception as exc:
                dialog_status.value = (
                    f"Could not print the Jeem PDF: {exc}"
                )
                page.update()
                return
            dialog_status.value = (
                "Jeem PDF sent to the Windows default printer."
            )
            page.update()

        def confirm_delete_plan(_=None) -> None:
            def do_delete(_=None) -> None:
                try:
                    delete_jeem_plan(record["id"])
                except Exception as exc:
                    page.pop_dialog()
                    dialog_status.value = (
                        f"Could not delete the Jeem plan: {exc}"
                    )
                    page.update()
                    return
                page.pop_dialog()
                plan_state["value"] = None
                validation_state["value"] = None
                draft_state["value"] = _default_draft()
                dirty_state["value"] = False
                _render()
                dialog_status.value = (
                    "Jeem plan deleted. Any frozen snapshot remains until "
                    "it is replaced."
                )
                page.update()

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Delete Jeem plan?"),
                content=ft.Text(
                    "Delete the editable Jeem plan for this khewat? A frozen "
                    "snapshot is kept until you replace it. Saved land and "
                    "owner rows are not changed.",
                    size=12,
                ),
                actions=[
                    ft.TextButton(
                        "Cancel", on_click=lambda _: page.pop_dialog(),
                    ),
                    ft.TextButton("Delete", on_click=do_delete),
                ],
            ))

        # -- initial load ---------------------------------------------------
        def load_plan() -> None:
            try:
                plan = get_jeem_plan(record["id"])
            except Exception as exc:
                plan = None
                dialog_status.value = (
                    f"Could not load the Jeem plan: {exc}"
                )
            plan_state["value"] = plan
            draft_state["value"] = (
                _draft_from_plan(plan) if plan else _default_draft()
            )
            if plan:
                try:
                    validation_state["value"] = validate_jeem_plan(
                        record["id"]
                    )
                except Exception:
                    validation_state["value"] = None

        def load_snapshot(force: bool = False) -> None:
            if snapshot_state["value"] is not None and not force:
                return
            try:
                snapshot_state["value"] = get_jeem_snapshot(record["id"])
            except Exception as exc:
                snapshot_state["value"] = None
                dialog_status.value = (
                    f"Could not load the Jeem snapshot: {exc}"
                )

        note_field.on_change = (
            lambda event: _set_note(event.control.value)
        )
        load_plan()
        load_snapshot()
        _render()
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(
                f"Naqsha Jeem — Khewat {record['khewat_no']} · "
                f"{record['mauza']}",
            ),
            content=ft.Column([
                dialog_body,
                dialog_status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton(
                "Close", on_click=lambda _: page.pop_dialog(),
            )],
        ))

    def view_record(record: dict[str, Any]):
        summary = summarize_naqsha_record(record)
        dialog_layout = ft.Dropdown(
            label="Naqsha layout",
            value=DEFAULT_NAQSHA_LAYOUT,
            width=250,
            options=[
                ft.dropdown.Option(key, label)
                for key, label in NAQSHA_LAYOUTS.items()
            ],
        )
        dialog_body = ft.Column(spacing=8)
        dialog_status = ft.Text("", size=11, color="#475569", selectable=True)

        def render_dialog_body() -> None:
            layout = normalize_naqsha_layout(dialog_layout.value)
            if layout == "sheet":
                document = _document_for_record(record, layout)
                direction = document.get("direction") or page_direction
                sheet_rtl = normalize_naqsha_direction(direction) == "rtl"
                sheet_header: list[ft.Control] = []
                if document.get("location_text"):
                    sheet_header.append(ft.Text(
                        document["location_text"], size=12,
                        weight=ft.FontWeight.BOLD, color="#334155",
                        rtl=sheet_rtl,
                    ))
                if document.get("source_note"):
                    sheet_header.append(ft.Text(
                        f"Source: {document['source_note']}",
                        size=11, color="#64748B", rtl=sheet_rtl,
                    ))
                dialog_body.controls = [
                    *sheet_header,
                    ft.Text(
                        document["disclaimer"], size=11, color="#64748B",
                        rtl=sheet_rtl,
                    ),
                    *[
                        _render_sheet_group(group, direction=direction)
                        for group in document.get("groups") or []
                    ],
                ]
                return
            checkage_color = {
                "valid": "#166534", "mismatch": "#B91C1C",
            }.get(summary["checkage_status"], "#B45309")
            dialog_body.controls = [
                ft.Text(
                    f"Total land area: {summary['land_total_text']} marla · "
                    f"Total owner area: {summary['owner_total_text']} marla",
                    size=12, rtl=page_rtl,
                ),
                ft.Text(
                    f"Checkage: {summary['checkage_ratio'] or summary['checkage_status']}",
                    size=12, weight=ft.FontWeight.BOLD, color=checkage_color,
                    rtl=page_rtl,
                ),
                _data_table(
                    ["Khewat", "Khatoni", "Square", "Killa", "Qism", "Area"]
                    + _record_custom_table_values(
                        "land", record["land_rows"]
                    )[0],
                    [[row["khewat_no"], row["khatoni_no"], row["square_no"],
                      row["killa_no"], row["land_type"], row["area_text"]]
                     + cells
                     for row, cells in zip(
                         record["land_rows"],
                         _record_custom_table_values(
                             "land", record["land_rows"]
                         )[1],
                     )],
                    rtl=page_rtl,
                ),
                _data_table(
                    ["Owner", "Relation", "Parent", "Qaum", "Hissa",
                     "Raqba", "Corrected share"]
                    + _record_custom_table_values(
                        "owner", record["owner_rows"]
                    )[0],
                    [[row["owner_name_raw"] or row["owner_name"],
                      row["relation"], row["parent_name"], row["caste"],
                      row["share_text"], row["area_text"],
                      row["share_text_corrected"] or "—"]
                     + cells
                     for row, cells in zip(
                         record["owner_rows"],
                         _record_custom_table_values(
                             "owner", record["owner_rows"]
                         )[1],
                     )],
                    rtl=page_rtl,
                ),
            ]

        def change_dialog_layout(_=None) -> None:
            render_dialog_body()
            page.update()

        dialog_layout.on_change = change_dialog_layout
        render_dialog_body()

        async def save_record_pdf(_=None) -> None:
            try:
                layout = normalize_naqsha_layout(dialog_layout.value)
                document = _document_for_record(record, layout)
                payload = await asyncio.to_thread(build_naqsha_pdf, document)
                destination = await _save_pdf_payload(
                    payload, naqsha_pdf_filename(document),
                )
            except Exception as exc:
                dialog_status.value = _format_ui_error('NAQ-960', 'create the Naqsha PDF', exc)
                page.update()
                return
            dialog_status.value = (
                f"PDF saved to {destination}."
                if destination else "PDF save cancelled."
            )
            page.update()

        async def print_record_pdf(_=None) -> None:
            try:
                layout = normalize_naqsha_layout(dialog_layout.value)
                document = _document_for_record(record, layout)
                payload = await asyncio.to_thread(build_naqsha_pdf, document)
                await asyncio.to_thread(
                    print_naqsha_pdf, payload, "naqsha_saved",
                )
            except Exception as exc:
                dialog_status.value = f"Could not print the Naqsha PDF: {exc}"
                page.update()
                return
            dialog_status.value = "PDF sent to the Windows default printer."
            page.update()

        dialog_body.rtl = page_rtl
        dialog_status.rtl = page_rtl
        page.show_dialog(ft.AlertDialog(
            modal=True,
            rtl=page_rtl,
            title=ft.Text(
                f"Khewat {record['khewat_no']} — {record['mauza']}",
                rtl=page_rtl,
            ),
            content=ft.Column([
                ft.Text(
                    f"{record['district']} · {record['tehsil']} · "
                    f"{record['qanoongoi']}"
                    + (f" · {record['province']}" if record["province"] else "")
                    + (f" · Source: {record['source_note']}"
                       if record["source_note"] else ""),
                    size=11, color="#64748B", rtl=page_rtl,
                ),
                dialog_layout,
                dialog_body,
                dialog_status,
            ], spacing=8, scroll=ft.ScrollMode.AUTO, rtl=page_rtl),
            actions=[
                ft.TextButton("Close",
                              on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Save PDF…", on_click=save_record_pdf),
                ft.TextButton("Print PDF", on_click=print_record_pdf),
            ],
        ))

    def confirm_delete_record(record: dict[str, Any]):
        def do_delete(_=None):
            try:
                deleted = delete_naqsha_record(record["id"])
            except Exception as exc:
                page.pop_dialog()
                status.value = f"Could not delete: {exc}"
                page.update()
                return
            page.pop_dialog()
            status.value = (
                f"Khewat {record['khewat_no']} in {record['mauza']} deleted."
                if deleted else "This khewat record was already gone."
            )
            refresh_saved_records()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Delete saved khewat?"),
            content=ft.Text(
                f"Delete Khewat {record['khewat_no']} in {record['mauza']} "
                "with all of its land and owner rows? This cannot be "
                "undone.", size=13,
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Delete", on_click=do_delete),
            ],
        ))

    def clear_all_loaded_data(_=None) -> None:
        """Clear the current import only; saved khewats stay untouched."""
        nonlocal preview_groups, preview_issues, show_totals_unit
        for dataset in ("land", "owner"):
            datasets[dataset] = {}
        preview_groups = []
        preview_issues = []
        layout_dropdown.value = DEFAULT_NAQSHA_LAYOUT
        preview_column.controls = [ft.Text(
            "No preview yet. Load both datasets, map columns, then build "
            "the preview.",
            size=12, color="#64748B",
        )]
        for control in (
            land_paste, owner_paste, land_file_text, owner_file_text,
            land_load_status, owner_load_status, unmatched_khewat_field,
            blank_khewat_field, manual_numerator_field,
            manual_denominator_field,
        ):
            control.value = ""
        selected_land_rows.clear()
        # v0.2.53: saved preview defaults are optional on clear so a user
        # who changed units for this session can keep them after clearing.
        defaults = get_naqsha_preview_defaults()
        if defaults["apply_defaults_on_clear"]:
            totals_unit_dropdown.value = defaults["totals_unit"]
            share_unit_dropdown.value = defaults["share_unit"]
            numerator_source_dropdown.value = defaults["numerator_source"]
            denominator_source_dropdown.value = defaults["denominator_source"]
            show_totals_unit = bool(defaults["show_totals_unit"])
        refresh_share_option_visibility()
        refresh_rounding_visibility()
        for status_text in (land_load_status, owner_load_status):
            status_text.color = "#64748B"
        save_section.visible = False
        status.value = (
            "Loaded Naqsha files/data cleared. "
            "Saved khewat records were not changed."
        )
        status.color = "#166534"
        refresh_mapping_rows()
        page.update()

    # ------------------------------------------------------------------
    # Layout (save_section is built here, after `save_records` exists,
    # so the button can reference the handler)
    # ------------------------------------------------------------------
    import_section = _collapsible_card(page, "1. Import Naqsha data", [
        ft.Text(
            "Dataset A (Land Details) and Dataset B (Owner Details) can be "
            "pasted straight from the Punjab Zameen portal or read from "
            ".xlsx / .xls / .ods / .csv files. Columns are detected "
            "automatically; correct any wrong assignment below. Missing "
            "fields (for example Khewat No.) can be filled for every row or "
            "corrected row by row in the full-table dialog. Extra portal "
            "columns are ignored.",
            size=12, color="#64748B",
        ),
        ft.ResponsiveRow([
            ft.Container(mapping_mode, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(
                ft.OutlinedButton(
                    "Add / manage custom fields…",
                    on_click=lambda _: _open_custom_fields_dialog(),
                ),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton(
                    "Field requirements…",
                    on_click=lambda _: _open_field_requirements_dialog(),
                ),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton(
                    "Clear all loaded files/data",
                    on_click=clear_all_loaded_data,
                ),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Text(
            "Choose dropdowns (one field at a time) or a spreadsheet-style "
            "grid (one field per column). Add a custom field when a "
            "needed portal column is missing.",
            size=11, color="#64748B",
        ),
        ft.Text("Dataset A — Land Details", size=13,
                weight=ft.FontWeight.W_600),
        land_paste,
        ft.ResponsiveRow([
            ft.Container(
                ft.OutlinedButton("Load pasted land data", on_click=load_land_data),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton("Load land file…", on_click=load_land_file),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(land_file_text, col={"xs": 12, "sm": 12, "md": 6}),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.ResponsiveRow([
            ft.Container(land_load_status, col={"xs": 12, "md": 9}),
            ft.Container(
                text_button(
                    "Copy land status",
                    on_click=lambda _: _copy_status(
                        land_load_status, "land status", status
                    ),
                ),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Container(land_mapping_row),
        ft.Divider(height=8),
        ft.Text("Dataset B — Owner Details", size=13,
                weight=ft.FontWeight.W_600),
        owner_paste,
        ft.ResponsiveRow([
            ft.Container(
                ft.OutlinedButton("Load pasted owner data", on_click=load_owner_data),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton("Load owner file…", on_click=load_owner_file),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(owner_file_text, col={"xs": 12, "sm": 12, "md": 6}),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.ResponsiveRow([
            ft.Container(owner_load_status, col={"xs": 12, "md": 9}),
            ft.Container(
                text_button(
                    "Copy owner status",
                    on_click=lambda _: _copy_status(
                        owner_load_status, "owner status", status
                    ),
                ),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Container(owner_mapping_row),
        unmatched_khewat_field,
        ft.ResponsiveRow([
            ft.Container(blank_khewat_field, col={"xs": 12, "sm": 8, "md": 6}),
            ft.Container(
                apply_blank_khewat_button,
                col={"xs": 12, "sm": 4, "md": 3},
            ),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Text(
            "A Khewat for blank rows can be entered here at any stage. It "
            "fills only blank cells in both datasets; the separate unmatched "
            "owner field above stays unchanged.",
            size=11, color="#64748B",
        ),
        ft.Row([ft.FilledButton("Build preview & checkage",
                                on_click=build_preview)], spacing=8),
    ])
    preview_section = _collapsible_card(page, "2. Preview, totals & checkage", [
        ft.Column([
            ft.ResponsiveRow(
                [
                    ft.Container(layout_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 3}),
                    ft.Container(
                        ft.OutlinedButton(
                            "Save preview PDF…", on_click=save_preview_pdf,
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                    ft.Container(
                        ft.OutlinedButton(
                            "Save preview Excel…", on_click=save_preview_excel,
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                    ft.Container(
                        ft.OutlinedButton(
                            "Print preview PDF", on_click=print_preview_pdf,
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(totals_unit_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(share_unit_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(numerator_source_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 4}),
                    ft.Container(denominator_source_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 4}),
                    ft.Container(apply_share_options_button,
                                 col={"xs": 12, "sm": 6, "md": 4}),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(manual_numerator_field,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(manual_denominator_field,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            preview_options_note,
            ft.Divider(height=8),
            ft.Text(
                "Rounding (optional)", size=13, weight=ft.FontWeight.W_600,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(rounding_scope_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(rounding_precision_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(rounding_method_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 5}),
                    ft.Container(rounding_decimals_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 3}),
                    ft.Container(apply_rounding_button,
                                 col={"xs": 12, "sm": 12, "md": 4}),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            rounding_column_container,
            rounding_note,
            rounding_warning,
        ], spacing=8),
        preview_column,
    ])
    save_section = _collapsible_card(page, "Save location", [
        ft.Text(
            "The saved khewats are grouped District → Tehsil → Qanoongoi → "
            "Mauza → Khewat. The same khewat number may exist in several "
            "mauzas; re-saving a khewat skips rows that are already stored.",
            size=12, color="#64748B",
        ),
        ft.ResponsiveRow([
            ft.Container(province_field, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(district_field, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(tehsil_field, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(qanoongoi_field, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(mauza_field, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(source_note_field, col={"xs": 12, "sm": 6, "md": 2}),
        ], run_spacing=8),
        ft.Row([
            ft.FilledButton("Save khewat records", on_click=save_records),
        ], spacing=8),
    ], visible=False)
    saved_section = _collapsible_card(page, "3. Saved khewat records", [
        ft.Text(
            "Saved records can be imported into the Valuation & Taxes page "
            "from its Calculate tab ('Load from Naqsha') and from the "
            "DC / FBR rates khewat option ('Import from Naqsha').",
            size=12, color="#64748B",
        ),
        ft.ResponsiveRow([
            ft.Container(search_khewat, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(search_mauza, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(search_district, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(search_tehsil, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(search_qanoongoi, col={"xs": 12, "sm": 6, "md": 2}),
        ], run_spacing=8),
        ft.Row([
            ft.OutlinedButton("Search", on_click=refresh_saved_records),
            ft.OutlinedButton(
                "Export saved Excel…", on_click=export_saved_excel,
            ),
            ft.TextButton("All history", on_click=lambda _: show_history()),
            ft.TextButton("Show all", on_click=clear_saved_search),
        ], wrap=True, spacing=8,
           vertical_alignment=ft.CrossAxisAlignment.CENTER),
        saved_table,
    ])

    refresh_context_suggestions()
    refresh_saved_records()

    return ft.Container(
        ft.Column([
            ft.Text("Naqsha Alif / Bay / Jeem", size=22,
                    weight=ft.FontWeight.BOLD),
            ft.Text(
                "Import land and owner records (Punjab Zameen portal or "
                "spreadsheets), check every khewat, and save it for reuse "
                "in Valuation & Taxes. Step 1: data import, mapping, "
                "validation, and storage.",
                size=12, color="#64748B",
            ),
            status,
            import_section,
            preview_section,
            save_section,
            saved_section,
        ], spacing=12, scroll=ft.ScrollMode.AUTO, expand=True),
        padding=ft.Padding(16, 28, 16, 28),
        expand=True,
    )
