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
    number_preview_issues,
    parse_pasted_table,
    save_naqsha_records,
    save_rounding_options,
    set_field_requirement,
    suggest_column_mapping,
    suggest_sheet_index,
    summarize_naqsha_record,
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
            status.value = f"Could not create the Naqsha PDF: {exc}"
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
            status.value = f"Could not create the Naqsha Excel file: {exc}"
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
                dialog_status.value = (
                    f"Could not create the Alif document: {exc}"
                )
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
                dialog_status.value = f"Could not create the Alif PDF: {exc}"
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
                dialog_status.value = f"Could not create the Naqsha PDF: {exc}"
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
