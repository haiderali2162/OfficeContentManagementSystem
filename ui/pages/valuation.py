"""Valuation workflow, saved-estimate history, and tax-rule management UI.

The calculator calls valuation/tax services; those services query persisted
schedule/rule models. Saving stores input/output snapshots through the estimate
service so historical calculations remain reviewable when live rules change.

v0.2.28 adds task-number/waseeka/registry-area identity fields, strict naming
feedback, history filters and selection, combined batch PDFs, and individual
PDF ZIP exports. v0.2.29 moves the Client box into the visible identity row
and shows precise validation guidance; the client link is optional unless the
user requires it in Settings. Existing calculation behaviour is preserved.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import json
import re
from pathlib import Path
from typing import Any, Callable

import flet as ft

from core import database_config
from core.build_profile import BuildCooldownError
from core.config import DATA_DIR
from services.build_cooldown_service import check_cooldown, record_cooldown
from services.settings_service import (
    ESTIMATE_REQUIRED_IDENTITY_FIELDS,
    format_estimate_template,
    get_default_file_location,
    get_estimate_naming,
    get_valuation_report_options,
    get_valuation_table_template,
    VALUATION_TABLE_TEMPLATES,
)
from ui.file_location import write_export_to_folder

# Static import (do not use __import__ here): PyInstaller's dependency scan
# misses dynamic imports, which broke the standalone .exe with
# "No module named 'ui.pages.dc_rates'".
from ui.pages import dc_rates as _dc_rates_page_module

from core.area_engine import (
    AreaError,
    AreaSettings,
    normalize_area_expression,
    parse_area_share_expression,
)
from core.models import DC_RATE_UNITS
from services.dc_rate_service import (
    DCRateServiceError,
    clear_location_hint_cache,
    expand_references,
    find_schedule_location_matches,
    get_dc_rate,
    list_classifications,
    list_dc_rates,
    list_location_hint_values,
    list_mauza_names,
    list_saved_khewat_mauzas,
    preload_location_dimensions,
    search_khewats,
)
from services.estimate_service import (
    get_estimate,
    list_client_choices,
    list_estimates,
    save_estimate,
)
from services.naqsha_service import (
    list_naqsha_records,
    naqsha_land_rows_for_valuation,
)
from services.schedule_lookup_service import (
    ScheduleLookupError,
    delete_schedule_lookup,
    find_duplicate_schedule_lookups,
    list_all_schedule_lookups,
    list_schedule_lookups,
    remove_saved_lookup_rows,
    row_fingerprint,
    row_reference_label,
    save_schedule_lookup,
    search_saved_lookups_summary,
    summarize_schedule_lookups,
    sync_saved_lookup_to_registry,
    unsync_deleted_lookup_from_registry,
    update_schedule_lookup,
)
from services.tax_service import (
    TaxRuleError,
    apply_236_schedule_basis,
    calculate_charges,
    calculate_charges_for_parties,
    create_tax_fee_rule,
    delete_tax_fee_rule,
    list_tax_fee_rules,
    update_tax_fee_rule,
)
from services.valuation_report_service import (
    build_current_export_record,
    estimate_name,
    export_estimate_history,
    export_estimate_csv,
    export_estimate_json,
    export_estimate_pdf,
    export_estimate_xlsx,
    export_estimate_ods,
    export_estimates_combined_pdf,
    export_estimates_zip,
    print_pdf,
    registry_area,
    saved_at_text,
    task_number,
    valuation_pdf_filename,
    waseeka_name,
)
from services.registry_fee_service import (
    RegistryFeeFormulaError,
    calculate_registry_fee_formulas,
    create_registry_fee_formula,
    delete_registry_fee_formula,
    list_registry_fee_formulas,
    update_registry_fee_formula,
    create_registry_fee_custom_field,
    list_registry_fee_custom_fields,
    delete_registry_fee_custom_field,
)
from services.valuation_service import ValuationError, calculate_dual_valuation


RATE_UNITS = {
    "per_square_foot": "Per square foot", "per_square_yard": "Per square yard",
    "per_square_meter": "Per square meter", "per_marla": "Per marla",
    "per_kanal": "Per kanal", "per_acre": "Per acre", "per_kila": "Per kila",
    "per_plot": "Per plot",
}
AREA_UNITS = {
    "kmf": "K-M-F", "square_foot": "Square feet", "square_yard": "Square yards",
    "square_meter": "Square meters", "marla": "Marla", "kanal": "Kanal",
    "acre": "Acres", "kila": "Kilas",
}


def _money(value: Any, currency: str = "PKR") -> str:
    if value is None:
        return "Not supplied"
    return f"{currency} {Decimal(str(value)):,.2f}"


def _comparison_cell(
    value: str,
    *,
    expand: int,
    color: str,
    bgcolor: str,
    border_color: str,
    size: int,
    bold: bool = False,
) -> ft.Container:
    """One bordered cell of the on-screen fee-comparison table."""
    return ft.Container(
        content=ft.Text(
            str(value),
            size=size,
            weight=ft.FontWeight.BOLD if bold else None,
            color=color,
            no_wrap=True,
            overflow=ft.TextOverflow.ELLIPSIS,
            selectable=True,
        ),
        padding=ft.Padding(left=8, top=5, right=8, bottom=5),
        bgcolor=bgcolor,
        border=ft.Border.all(1, border_color),
        expand=expand,
    )


def _build_comparison_table(
    cells: list[tuple[str, str, str, str, bool]],
    template: dict[str, Any],
) -> ft.Container:
    """Render the comparison as one styled table control.

    A single container is appended to the result panel; the rows are built with
    it rather than added one-by-one to the page, which keeps the portable Flet
    client from skipping freshly added nested controls.
    """
    header_labels = (
        "Charge", "On calculated valuation", "On written value",
        "Difference (deficient)",
    )
    weights = (3, 2, 2, 2)
    size = int(template.get("font_size", 11))
    border_color = str(template.get("border_color", "#CBD5E1"))
    text_color = str(template.get("text_color", "#1E293B"))
    positive_color = str(template.get("positive_color", "#B45309"))
    header_bg = str(template.get("header_bg", "#1F4E78"))
    header_text = str(template.get("header_text", "#FFFFFF"))
    total_bg = str(template.get("total_bg", "#E2E8F0"))
    row_even = str(template.get("row_even", "#F8FAFC"))
    row_odd = str(template.get("row_odd", "#FFFFFF"))

    def row_control(values: tuple[str, ...], *, header: bool, deficient: bool,
                    total: bool, stripe: int = 0) -> ft.Row:
        background = (
            header_bg if header else total_bg if total
            else row_even if stripe % 2 == 0 else row_odd
        )
        color = header_text if header else positive_color if deficient else text_color
        return ft.Row(
            controls=[
                _comparison_cell(
                    value, expand=weight, bgcolor=background, border_color=border_color,
                    color=color, size=size, bold=header or total or deficient,
                )
                for value, weight in zip(values, weights)
            ],
            spacing=0,
        )

    rows: list[ft.Control] = []
    rows.append(row_control(header_labels, header=True, deficient=False, total=False))
    for index, cell in enumerate(cells):
        values = (str(cell[0]), str(cell[1]), str(cell[2]), str(cell[3]))
        rows.append(row_control(
            values, header=False, deficient=bool(cell[4]),
            total=str(cell[0]) == "Total", stripe=index,
        ))
        if index != len(cells) - 1:
            rows.append(ft.Container(height=1, bgcolor=border_color))
    return ft.Container(
        content=ft.Column(controls=rows, spacing=0, tight=True),
        bgcolor=row_odd,
        border=ft.Border.all(1, border_color),
        border_radius=8,
        expand=True,
        data="valuation_comparison_table",
    )


# Cached location draft (rural/urban choice and each typed field value).
# Navigation rebuilds this page from scratch, so without this cache every
# visit to another tab and back wiped the user's location inputs.
_LOCATION_DRAFT: dict[str, Any] = {}

_DRAFT_FIELDS = (
    "district", "tehsil", "qanoongoi", "mauza", "town", "revenue_circle",
    "property_area", "schedule_location", "square_no", "kila_no", "khasra_no",
    "classification", "property_profile", "area_value", "location_search",
)


def build_valuation_page(
    page: ft.Page,
    *,
    on_rates_tab_change: Callable[[bool], None] | None = None,
    locked: bool = False,
) -> ft.Control:
    """Build the estimate workflow plus the existing rates and tax-rule pages.

    v0.2.75: ``locked`` (unregistered copy) disables every save/export/print
    action on the Calculate tab. The tax/fee rule tab stays fully usable and
    the DC/FBR rates page enforces the locked-mode schedule-import limit.
    """
    # Populate this list asynchronously after the lightweight control tree is
    # attached; schedule location hints are queried directly from the database.
    clients: list[dict[str, Any]] = []

    status = ft.Text("", size=12, color="#475569")
    form_error = ft.Text("", color="#B91C1C", size=12)

    def _lock_notice() -> None:
        """Explain why a save/export/print action did nothing (v0.2.75)."""
        status.value = (
            "This action is disabled until the application is registered."
        )
        page.update()
    result_panel = ft.Column(
        spacing=8,
        scroll=ft.ScrollMode.AUTO,
        # Fixed height inside the fixed-height result card. `expand=True` here
        # rendered inconsistently in the portable Flet client.
        height=328,
        expand=False,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
    )

    def _reset_result_panel():
        result_panel.controls.clear()
        result_panel.controls.append(
            ft.Container(
                ft.Column([
                    ft.Icon(ft.Icons.CALCULATE_OUTLINED, size=40, color="#94A3B8"),
                    ft.Text("Calculation Breakdown", size=15, weight=ft.FontWeight.BOLD, color="#334155"),
                    ft.Text(
                        "Enter location, area (K-M-F), and DC/FBR rate above, then click 'Calculate estimate'.",
                        size=13, color="#64748B", text_align=ft.TextAlign.CENTER,
                    ),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                alignment=ft.Alignment.CENTER,
                padding=ft.Padding(16, 28, 16, 28),
            )
        )

    _reset_result_panel()
    history_list = ft.ListView(
        height=230, spacing=6, data="valuation_estimate_history"
    )
    history_period = ft.Dropdown(
        label="Saved estimates",
        value="all",
        options=[
            ft.dropdown.Option("all", "All saved dates"),
            ft.dropdown.Option("today", "Today"),
            ft.dropdown.Option("yesterday", "Yesterday"),
            ft.dropdown.Option("last_7_days", "Last 7 days"),
            ft.dropdown.Option("custom", "Custom date range"),
        ],
        data="history_period",
    )
    history_from = ft.TextField(
        label="From date (YYYY-MM-DD)", data="history_from"
    )
    history_to = ft.TextField(
        label="To date (YYYY-MM-DD)", data="history_to"
    )
    history_task_filter = ft.TextField(
        label="Find task no.", data="history_task_filter"
    )
    history_waseeka_filter = ft.TextField(
        label="Find waseeka name", data="history_waseeka_filter"
    )
    history_status = ft.Text("", size=12, color="#475569", data="history_status")
    report_source = ft.Dropdown(
        label="Print / PDF source",
        value="selected",
        options=[
            ft.dropdown.Option("selected", "Selected estimates"),
            ft.dropdown.Option("filtered", "Current filtered list"),
            ft.dropdown.Option("today", "Today's saved estimates"),
            ft.dropdown.Option("all", "All saved estimates"),
        ],
        data="batch_report_source",
    )
    history_records: list[dict[str, Any]] = []
    selected_estimates: set[int] = set()
    last_calculation: dict[str, Any] = {}
    file_picker = next(
        (service for service in page.services if isinstance(service, ft.FilePicker)),
        None,
    )
    if file_picker is None:
        file_picker = ft.FilePicker()
        page.services.append(file_picker)

    async def save_report(payload: bytes, filename: str, extension: str) -> None:
        if locked:
            _lock_notice()
            return
        destination = await file_picker.save_file(
            dialog_title=f"Save {extension.upper()} valuation report",
            file_name=filename,
            allowed_extensions=[extension],
            src_bytes=payload,
        )
        if destination:
            # Flet's save dialog has been observed to return the chosen path
            # without always writing src_bytes, which produced empty PDFs.
            # Guarantee the file holds the payload; writing a few KB is fast
            # enough to stay in the event handler.
            path = Path(destination)
            if not path.is_file() or path.stat().st_size != len(payload):
                path.write_bytes(payload)
        status.value = f"Report saved to {destination}." if destination else "Report export cancelled."
        page.update()

    def save_report_to_folder(payload: bytes, filename: str) -> None:
        """Save a PDF without a picker so portable exports work reliably."""
        if locked:
            _lock_notice()
            return
        folder = get_default_file_location() or str(DATA_DIR / "exports")
        destination = write_export_to_folder(folder, filename, payload)
        status.value = f"Report saved to {destination}."
        page.update()

    def _current_report_record() -> dict[str, Any]:
        # Identity fields can be typed after Calculate. Copy them into the
        # export record at export time so the PDF/filename always shows the
        # values currently visible in the form.
        inputs = dict(last_calculation["inputs"])
        inputs.update({
            "task_no": (task_no.value or "").strip() or None,
            "waseeka_name": (waseeka_name_field.value or "").strip() or None,
            "registry_area": (registry_area_field.value or "").strip() or None,
        })
        return build_current_export_record(
            inputs=inputs,
            valuation=last_calculation["valuation"],
            charges=last_calculation["charges"],
            location=last_calculation.get("location"),
            dc_rate=last_calculation.get("dc_rate"),
            fbr_rate=last_calculation.get("fbr_rate"),
        )

    def _report_settings():
        """Read the latest saved PDF/print options and table style."""
        return get_valuation_report_options(), get_valuation_table_template()

    def _active_database_label() -> str:
        """Describe the opened database without exposing server credentials."""
        options = database_config.load_options()
        backend = str(options.get("backend") or "sqlite")
        if backend == "sqlite":
            return str(options.get("path") or "the default SQLite file")
        return database_config.backend_label(backend)

    def estimate_export_handler(estimate_id: int, file_format: str):
        async def export(_):
            if locked:
                _lock_notice()
                return
            try:
                saved = get_estimate(estimate_id)
                if saved is None:
                    raise ValueError("Saved estimate was not found.")
                if file_format == "pdf":
                    options, template = _report_settings()
                    payload = export_estimate_pdf(saved, options, template)
                    filename = valuation_pdf_filename(saved)
                else:
                    exporters = {
                        "csv": export_estimate_csv,
                        "xlsx": export_estimate_xlsx,
                        "ods": export_estimate_ods,
                        "json": export_estimate_json,
                    }
                    payload = exporters[file_format](saved)
                    filename = (
                        f"valuation_estimate_{estimate_id}_"
                        f"{date.today().isoformat()}.{file_format}"
                    )
                await save_report(payload, filename, file_format)
            except Exception as exc:
                status.value = f"Could not export estimate: {exc}"
                page.update()
        return export

    def current_export_handler(file_format: str):
        async def export(_):
            # Export reads only the in-memory result; nothing is written to
            # the database just to produce a report.
            if not last_calculation:
                form_error.value = "Calculate an estimate before exporting it."
                page.update()
                return
            try:
                record = _current_report_record()
                if file_format == "pdf":
                    options, template = _report_settings()
                    payload = export_estimate_pdf(record, options, template)
                    filename = valuation_pdf_filename(record)
                    save_report_to_folder(payload, filename)
                else:
                    exporters = {
                        "csv": export_estimate_csv,
                        "xlsx": export_estimate_xlsx,
                        "ods": export_estimate_ods,
                        "json": export_estimate_json,
                    }
                    payload = exporters[file_format](record)
                    filename = (
                        f"valuation_estimate_current_"
                        f"{date.today().isoformat()}.{file_format}"
                    )
                    await save_report(payload, filename, file_format)
            except Exception as exc:
                form_error.value = f"Could not export the current result: {exc}"
                page.update()
        return export

    def current_print_handler(_=None):
        """Print the current calculation directly to the default Windows printer."""
        if locked:
            _lock_notice()
            return
        form_error.value = ""
        if not last_calculation:
            form_error.value = "Calculate an estimate before printing it."
            page.update()
            return
        try:
            record = _current_report_record()
            options, template = _report_settings()
            payload = export_estimate_pdf(record, options, template)
            job_name = "valuation_{0}_{1}".format(
                task_number(record) or "task",
                date.today().isoformat(),
            )
            print_pdf(payload, job_name)
            status.value = "Estimate sent to the default printer."
        except Exception as exc:
            form_error.value = f"Could not print the current result: {exc}"
        page.update()

    def history_export_handler(file_format: str):
        async def export(_):
            try:
                full_records = _batch_estimate_records("filtered")
                payload = export_estimate_history(full_records, file_format)
                await save_report(
                    payload,
                    f"valuation_estimate_history_{date.today().isoformat()}.{file_format}",
                    file_format,
                )
            except Exception as exc:
                status.value = f"Could not export estimate history: {exc}"
                page.update()
        return export

    def _history_filter_kwargs() -> dict[str, Any]:
        """Translate the user's visible history choices into service filters."""
        period = str(history_period.value or "all")
        today = date.today()
        kwargs: dict[str, Any] = {}
        if period == "today":
            kwargs = {"since": today, "until": today}
        elif period == "yesterday":
            previous = today - timedelta(days=1)
            kwargs = {"since": previous, "until": previous}
        elif period == "last_7_days":
            kwargs = {"since": today - timedelta(days=6), "until": today}
        elif period == "custom":
            # The service validates the format and the ordering.
            kwargs = {
                "since": (history_from.value or "").strip() or None,
                "until": (history_to.value or "").strip() or None,
            }
        task_filter = (history_task_filter.value or "").strip()
        waseeka_filter = (history_waseeka_filter.value or "").strip()
        if task_filter:
            kwargs["task_no_contains"] = task_filter
        if waseeka_filter:
            kwargs["waseeka_name_contains"] = waseeka_filter
        return kwargs

    def _batch_estimate_records(source: str) -> list[dict[str, Any]]:
        """Resolve the selected/filtered/today/all reports into full records."""
        source = str(source or "selected")
        if source == "selected":
            if not selected_estimates:
                raise ValueError(
                    "Select at least one estimate checkbox, or choose another "
                    "Print / PDF source."
                )
            summaries = list_estimates(ids=sorted(selected_estimates), limit=500)
        elif source == "filtered":
            summaries = history_records
        elif source == "today":
            summaries = list_estimates(
                since=date.today(), until=date.today(), limit=500
            )
        else:
            summaries = list_estimates(limit=500)
        records = [get_estimate(row["id"]) for row in summaries]
        records = [record for record in records if record]
        if not records:
            raise ValueError("No saved estimates matched this report source.")
        return records

    def _batch_report_handler(mode: str):
        """Print, combine, or package the estimates chosen in the history UI."""

        def run(_):
            if not hasattr(page, "run_task"):
                _run_batch_report(mode)
                return

            async def worker():
                _run_batch_report(mode)

            page.run_task(worker)

        return run

    def _run_batch_report(mode: str) -> None:
        if locked:
            _lock_notice()
            return
        status.value = ""
        try:
            source = str(report_source.value or "selected")
            records = _batch_estimate_records(source)
            options, template = _report_settings()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            source_label = source.replace("_", "-")
            if mode == "print":
                payload = export_estimates_combined_pdf(
                    records, options, template,
                    title=f"Valuation estimate report — {source_label}",
                )
                print_pdf(payload, f"valuation_batch_{date.today().isoformat()}")
                status.value = (
                    f"Sent {len(records)} estimate(s) to the default printer."
                )
            elif mode == "pdf":
                payload = export_estimates_combined_pdf(
                    records, options, template,
                    title=f"Valuation estimate report — {source_label}",
                )
                filename = f"valuation_batch_{source_label}_{stamp}.pdf"
                save_report_to_folder(payload, filename)
                status.value = (
                    f"Combined PDF saved with {len(records)} estimate(s)."
                )
            else:
                payload = export_estimates_zip(records, options, template)
                filename = f"valuation_individual_{source_label}_{stamp}.zip"
                save_report_to_folder(payload, filename)
                status.value = (
                    f"ZIP saved with {len(records)} individual estimate PDF(s)."
                )
        except Exception as exc:
            status.value = f"Could not produce the batch report: {exc}"
        page.update()

    def _apply_history_filters(_=None) -> None:
        try:
            refresh_history()
        except Exception as exc:
            history_status.value = f"Could not apply history filters: {exc}"
            history_status.color = "#B91C1C"
            page.update()

    def _clear_history_filters(_=None) -> None:
        history_period.value = "all"
        for field in (history_from, history_to,
                      history_task_filter, history_waseeka_filter):
            field.value = ""
        refresh_history()

    def _select_all_history(_=None) -> None:
        selected_estimates.update(record["id"] for record in history_records)
        _refresh_history_checkboxes()

    def _clear_history_selection(_=None) -> None:
        selected_estimates.clear()
        _refresh_history_checkboxes()

    def _refresh_history_checkboxes() -> None:
        def walk(control):
            yield control
            for child in getattr(control, "controls", ()) or ():
                yield from walk(child)
            content = getattr(control, "content", None)
            if isinstance(content, ft.Control):
                yield from walk(content)

        for control in walk(history_list):
            if (
                isinstance(control, ft.Checkbox)
                and str(control.data or "").startswith("estimate_select:")
            ):
                estimate_id = int(str(control.data).split(":", 1)[1])
                control.value = estimate_id in selected_estimates
        selected_count = len(selected_estimates)
        history_status.value = (
            f"{len(history_records)} saved estimate(s) shown; "
            f"{selected_count} selected."
        )
        history_status.color = "#475569"
        page.update()

    def _toggle_history_selection(estimate_id: int, selected: bool) -> None:
        if selected:
            selected_estimates.add(estimate_id)
        else:
            selected_estimates.discard(estimate_id)
        _refresh_history_checkboxes()

    # These four identity inputs live in a responsive row, so they stay
    # width-flexible: the grid cell decides the width and the field fills it.
    client = ft.Dropdown(
        label="Client (optional unless required in Settings)",
        value="none",
        data="estimate_client",
        options=[
            ft.dropdown.Option("none", "No client linked"),
            *[ft.dropdown.Option(str(item["id"]), item["name"]) for item in clients],
        ],
    )
    task_no = ft.TextField(
        label="Task no. (printed at the top of PDF/print)",
        hint_text="e.g. 1234/26",
        data="estimate_task_no",
    )
    waseeka_name_field = ft.TextField(
        label="Waseeka name (saved with estimate)",
        hint_text="e.g. Deed of sale, 12/26",
        data="estimate_waseeka_name",
    )
    registry_area_field = ft.TextField(
        label="Registry area (saved with estimate)",
        hint_text="Leave blank to use the property profile area",
        data="estimate_registry_area",
    )
    naming_policy = get_estimate_naming()

    def _naming_values() -> dict[str, str]:
        now = datetime.now()
        return {
            "task_no": (task_no.value or "").strip() or "1234/26",
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H-%M-%S"),
            "datetime": now.strftime("%Y-%m-%d_%H-%M-%S"),
            "custom": naming_policy["custom_text"] or "Deed",
            "waseeka": (waseeka_name_field.value or "").strip() or "Waseeka",
            "registry_area": (
                (registry_area_field.value or "").strip() or "Registry area"
            ),
        }

    def _naming_message() -> str:
        try:
            preview = format_estimate_template(
                str(naming_policy["template"]), _naming_values()
            )
        except Exception as exc:
            return f"Estimate naming preview unavailable: {exc}"
        required = [
            ESTIMATE_REQUIRED_IDENTITY_FIELDS.get(field, field)
            for field in naming_policy["required_identity_fields"]
        ]
        location_hint = (
            " Client is selected in the Client box beside Task no. at the top "
            "of the Calculate tab."
        )
        if naming_policy["strict_mode"] and naming_policy["auto_task_no"]:
            mode = (
                "Strict reporting is on; enter a task no. before saving when "
                "required, or leave it blank for automatic numbering. "
                "Required fields: "
                + (", ".join(required) if required else "none selected")
                + "."
            )
        elif naming_policy["strict_mode"]:
            mode = (
                "Strict reporting is on; enter a task no. before saving when "
                "required. Required fields: "
                + (", ".join(required) if required else "none selected")
                + "."
            )
        elif naming_policy["auto_task_no"]:
            mode = "A blank task no. is generated automatically."
        else:
            mode = "Task no. is optional; enter one for easier reporting."
        return f"{mode}{location_hint} Saved name: {preview}.pdf"

    naming_hint = ft.Text(
        _naming_message(), size=12, color="#64748B",
        data="estimate_naming_hint", selectable=True,
    )

    def _refresh_naming_hint(_=None) -> None:
        naming_hint.value = _naming_message()
        page.update()

    task_no.on_change = _refresh_naming_hint
    waseeka_name_field.on_change = _refresh_naming_hint
    registry_area_field.on_change = _refresh_naming_hint
    client.on_change = _refresh_naming_hint
    # Effective date is fixed to today's date for the streamlined workflow.
    transaction_date = date.today()
    property_profile = ft.RadioGroup(value="rural", content=ft.Row([
        ft.Radio(value="rural", label="Rural"), ft.Radio(value="urban", label="Urban"),
    ], spacing=16))
    # Location inputs are placed in a ResponsiveRow below; leaving their width
    # unset lets each one fill its grid cell instead of leaving a right gap.
    district = ft.AutoComplete(data="district", suggestions_max_height=220)
    tehsil = ft.AutoComplete(data="tehsil", suggestions_max_height=220)
    qanoongoi = ft.AutoComplete(data="qanoongoi", suggestions_max_height=220)
    mauza = ft.AutoComplete(data="mauza", suggestions_max_height=220)
    town = ft.AutoComplete(data="town", suggestions_max_height=220)
    revenue_circle = ft.AutoComplete(data="revenue_circle", suggestions_max_height=220)
    property_area = ft.AutoComplete(data="property_area", suggestions_max_height=220)
    schedule_location = ft.AutoComplete(data="schedule_location", suggestions_max_height=220)
    square_no = ft.AutoComplete(data="square_no", suggestions_max_height=220)
    kila_no = ft.AutoComplete(data="kila_no", suggestions_max_height=220)
    khasra_no = ft.TextField(label="Khasra no. (optional)")
    # Classification choices are DB-backed: the same unique values are shown
    # in rural and urban modes and passed to Lowest/Highest rate fetching.
    classification = ft.Dropdown(label="Classification (optional)", options=[
        ft.dropdown.Option("none", "All / not specified"),
        *[
            ft.dropdown.Option(value, value)
            for value in list_classifications()
        ],
    ])
    floor = ft.TextField(label="Floor (if applicable)")
    # Searchable rate menus: the developer asked for a permanently visible
    # DC schedule dropdown with a type-to-filter entry option.
    dc_rate_unit = ft.Dropdown(label="DC rate unit", hint_text="Unit appears when a matching rate is found", options=[
        ft.dropdown.Option(unit, RATE_UNITS[unit]) for unit in DC_RATE_UNITS
    ], menu_height=200)
    fbr_rate_unit = ft.Dropdown(label="FBR rate unit (if available)", options=[
        ft.dropdown.Option(unit, RATE_UNITS[unit]) for unit in DC_RATE_UNITS
    ], menu_height=200)
    area_value = ft.TextField(label="Area (K-M-F or 10k5m)",
                              hint_text="e.g. 2-5-0, 10k5m, 5m, 100f; plain number = kanal")
    area_unit = ft.Dropdown(label="Area input unit", value="kmf", visible=False, options=[
        ft.dropdown.Option("kmf", "K-M-F")
    ])
    dc_rate_choice = ft.Dropdown(
        label="Matched DC rate", hint_text="No matching rate yet", expand=True,
        options=[], enable_filter=True, editable=True, menu_height=200,
    )
    fbr_rate_choice = ft.Dropdown(
        label="Matched FBR rate (editable)", hint_text="No matching rate yet", expand=True,
        options=[], enable_filter=True, editable=True, menu_height=200, visible=False,
    )
    location_match = ft.Dropdown(
        label="Choose matching schedule location", expand=True, options=[],
        visible=False, enable_filter=True, editable=True, menu_height=180,
    )
    # Display mode for the schedule location choices: the rows exactly as
    # imported ("Square 1, 13, 40-41") or expanded into one choice per
    # individual square/Kila pair using the importer's expansion rules.
    # Display only; stored schedule records are never rewritten.
    schedule_display = ft.RadioGroup(
        value="individual",
        content=ft.Row([
            ft.Radio(value="imported", label="As imported"),
            ft.Radio(value="individual", label="Individual values"),
        ], spacing=14, wrap=True),
        visible=False,
    )
    # Exact schedule matching works through individual values (developer
    # request); choosing the compact "As imported" view shows a warning
    # because collective range records can lead to wrong results.
    schedule_display_warning = ft.Text(
        "", size=11, color="#B45309",
    )

    def _refresh_schedule_display_warning() -> None:
        schedule_display_warning.value = (
            "As imported keeps collective Square/Kila ranges in one record, "
            "which could lead to wrong results. Exact schedule matching works "
            "through individual values."
            if (schedule_display.value or "individual") == "imported" else ""
        )

    # The display-mode radio sits at the top of the card, right after the
    # Rural/Urban choice and separated by a vertical divider (developer
    # request); the divider is hidden whenever the radio itself is hidden.
    schedule_display_divider = ft.VerticalDivider(width=18, visible=False)

    def _set_schedule_display_visible(value: bool, disabled: bool) -> None:
        schedule_display.visible = value
        schedule_display.disabled = disabled
        schedule_display_divider.visible = value
        schedule_display_warning.visible = value
        _refresh_schedule_display_warning()
    # Searchable square/Kila filter: typing "2/12" or "2 - 12" fills the two
    # cadastral inputs at once and re-runs the schedule match, so rural DC
    # rates are fetched from Mauza + square + Kila in one place. Alphanumeric
    # Kila values (3/B, 12-a) are accepted; a dash is treated as the pair
    # separator, never as a numeric range, in this one field.
    location_search = ft.TextField(
        label="Search by Square/Kila (examples: 2/12, 2 - 12, 3/3B)",
        hint_text="Square and Kila separated by / or -",
        expand=True, visible=False,
    )
    # The combined "2/12" Square/Kila search box is optional (developer
    # request): unchecked, the queries use the Square and Kila fields; when
    # the user prefers the combined notation, the checkbox reveals it.
    combined_search_toggle = ft.Checkbox(
        label="Search by combined Square/Kila (e.g. 2/12)",
        value=False,
    )
    # v0.2.83: a rate card can copy its schedule ID; pasting it here fetches
    # that exact DC/FBR schedule without re-entering location filters.
    schedule_id_field = ft.TextField(
        label="Schedule ID",
        hint_text="Paste copied schedule ID",
        width=220,
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    # Backend suggestion fetches report themselves so the user knows lists
    # are loading (developer request).
    suggestions_status = ft.Text("", size=11, color="#64748B")

    # Restore the cached draft so leaving and re-entering this tab keeps the
    # user's location inputs. This runs before any handlers are wired, so no
    # change event fires during restoration.
    if _LOCATION_DRAFT:
        property_profile.value = str(_LOCATION_DRAFT.get("property_profile") or property_profile.value)
        for field_name in _DRAFT_FIELDS:
            if field_name == "property_profile":
                continue
            control = {"district": district, "tehsil": tehsil, "qanoongoi": qanoongoi,
                       "mauza": mauza, "town": town, "revenue_circle": revenue_circle,
                       "property_area": property_area, "schedule_location": schedule_location,
                       "square_no": square_no, "kila_no": kila_no, "khasra_no": khasra_no,
                       "classification": classification, "area_value": area_value,
                       "location_search": location_search}[field_name]
            restored = _LOCATION_DRAFT.get(field_name)
            if restored is not None:
                control.value = restored
    rate_match_status = ft.Text("Enter schedule details to find matching DC and FBR rates.", size=12, color="#475569")
    marla_setting = ft.Dropdown(label="Square feet per marla", value="272", options=[
        ft.dropdown.Option("272", "272 sq ft"), ft.dropdown.Option("225", "225 sq ft")
    ])
    registry_written_value = ft.TextField(label="Registry written value (PKR)")
    # v0.2.43: 236C/236K can be assessed from either schedule for both rural
    # and urban deeds. "FBR when available" uses the matched FBR schedule when
    # one exists and falls back to DC otherwise; "DC schedule" always uses DC.
    # The chosen basis is copied into the saved estimate inputs.
    filer_tax_basis = ft.Dropdown(
        label="236C/236K basis",
        value="fbr_when_available",
        data="filer_tax_basis",
        options=[
            ft.dropdown.Option("fbr_when_available", "FBR schedule when available (else DC)"),
            ft.dropdown.Option("dc", "DC schedule"),
        ],
    )
    # Written-value comparison column basis (developer request 2.i): checked
    # = the written column's FBR-based fees (236C/236K) keep the found FBR
    # schedule; unchecked = the written value replaces that base. This only
    # applies when the main 236C/236K basis is an available FBR schedule.
    written_fbr_toggle = ft.Checkbox(
        label="Written column on FBR schedule",
        value=False,
        tooltip="Applies only when 236C/236K use an available FBR schedule.",
    )
    # Urban extended FBR finder (developer request): the FBR schedule lives
    # on sibling rows keyed by its own columns, so it is searched directly
    # by revenue circle, property area, classification, location, and the
    # location square number. The fields show DB hints while typing
    # (developer note 1.3).
    fbr_search_circle = ft.AutoComplete(suggestions_max_height=200, data="revenue_circle")
    fbr_search_area = ft.AutoComplete(suggestions_max_height=200, data="property_area")
    fbr_search_classification = ft.TextField(label="Classification")
    fbr_search_location = ft.AutoComplete(suggestions_max_height=200, data="locality")
    fbr_search_square = ft.AutoComplete(suggestions_max_height=200, data="square_no")
    fbr_search_button = ft.OutlinedButton("Search FBR schedule")
    fbr_search_status = ft.Text("", size=11, color="#64748B")
    fbr_search_result = ft.Dropdown(
        label="Matching FBR schedule", expand=True, options=[],
        visible=False, enable_filter=True, editable=True, menu_height=180,
    )
    fbr_search_rows: dict[str, dict[str, Any]] = {}
    fbr_search_pin: dict[str, Any] | None = None
    fbr_search_body = ft.Column([
        ft.Text(
            "The FBR schedule sheet is keyed by its own columns. Search it "
            "directly here; the matched rate is used for the FBR valuation "
            "and the 236C/236K fees.",
            size=11, color="#64748B",
        ),
        ft.ResponsiveRow([
            ft.Container(
                ft.Column([ft.Text("Revenue circle"), fbr_search_circle], spacing=2),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.Column([ft.Text("Property area"), fbr_search_area], spacing=2),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.Column([ft.Text("Classification"), fbr_search_classification], spacing=2),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.Column([ft.Text("Location square no."), fbr_search_square], spacing=2),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.Column([ft.Text("Location"), fbr_search_location], spacing=2),
                col={"xs": 12, "sm": 8, "md": 8},
            ),
            ft.Container(
                ft.Column([ft.Text(""), fbr_search_button], spacing=2),
                col={"xs": 12, "sm": 4, "md": 4},
            ),
        ], run_spacing=6),
        fbr_search_status,
        fbr_search_result,
    ], spacing=6)
    fbr_search_toggle_icon = ft.IconButton(
        icon=ft.Icons.EXPAND_LESS, tooltip="Collapse or expand this section",
    )

    def toggle_fbr_search_section(_=None):
        fbr_search_body.visible = not fbr_search_body.visible
        fbr_search_toggle_icon.icon = (
            ft.Icons.EXPAND_MORE if not fbr_search_body.visible
            else ft.Icons.EXPAND_LESS
        )
        page.update()

    fbr_search_toggle_icon.on_click = toggle_fbr_search_section
    fbr_search_section = ft.Container(
        ft.Column([
            ft.Row([
                ft.Text("4. Find FBR schedule (extended search)", size=13,
                        weight=ft.FontWeight.BOLD, color="#1E293B", expand=True),
                fbr_search_toggle_icon,
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
            fbr_search_body,
        ], spacing=6),
        padding=12,
        bgcolor="#F8FAFC",
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=8,
        visible=False,
    )
    constructed = ft.Checkbox(label="Property is constructed", value=False)
    building_material_value = ft.TextField(label="Building material value (PKR)", value="0")
    transaction_type = ft.Dropdown(label="Transaction type", value="sale", options=[
        ft.dropdown.Option(item, item.title()) for item in ("sale", "purchase", "gift", "transfer", "other")
    ])
    # Multiple buyers/sellers per deed: each party owns a share of the deed
    # area and has its own FBR tax status, so filer-dependent rules (for
    # example the 236C/236K presets) can be assessed per party. Rows start
    # with one buyer and one seller, matching the previous single fields.
    party_rows: list[dict[str, Any]] = []
    party_rows_column = ft.Column(spacing=6)

    def _render_party_rows() -> None:
        party_rows_column.controls = [row["container"] for row in party_rows]

    def _make_party_remove(row_controls: dict[str, Any]):
        def _remove(_=None):
            party_rows.remove(row_controls)
            _render_party_rows()
            page.update()
        return _remove

    def _add_party(_=None) -> None:
        _append_party_row(role_value="buyer")
        _render_party_rows()
        page.update()

    def _append_party_row(role_value: str, name_value: str = "",
                          area_text: str = "", status_value: str = "unknown") -> None:
        row_controls: dict[str, Any] = {
            "role": ft.Dropdown(label="Role", value=role_value, options=[
                ft.dropdown.Option("buyer", "Buyer"), ft.dropdown.Option("seller", "Seller"),
            ]),
            "name": ft.TextField(label="Name (optional)", value=name_value),
            "area": ft.TextField(label="Area share (K-M-F or 10k5m)", value=area_text,
                                 hint_text="e.g. 2-5-0, 10k5m, 5m, 100f; 1/2 = half the deed area"),
            "same_as_deed": ft.Checkbox(
                label="Same as deed area", value=False,
                tooltip="Use the whole deed area from 'Valuation Rates & Area'.",
            ),
            "status": ft.Dropdown(label="Tax status", value=status_value, options=[
                ft.dropdown.Option(item, label) for item, label in (
                    ("unknown", "Unknown"), ("ATL", "ATL / active filer"),
                    ("late_filer", "Late filer"), ("non_ATL", "Non-ATL / inactive"),
                )
            ]),
        }

        def _same_as_deed_changed(_=None, controls=row_controls):
            checked = bool(controls["same_as_deed"].value)
            controls["area"].disabled = checked
            if checked:
                controls["area"].value = area_value.value or ""
            page.update()

        row_controls["same_as_deed"].on_change = _same_as_deed_changed
        # A responsive row keeps the party controls on one line when the
        # width allows and wraps them in a predictable order when it does
        # not, instead of pushing the checkbox/Remove button under the
        # nearest text box.
        row_controls["container"] = ft.ResponsiveRow([
            ft.Container(row_controls["role"], col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(row_controls["name"], col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(row_controls["area"], col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(row_controls["same_as_deed"], col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(row_controls["status"], col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(
                ft.OutlinedButton("Remove", on_click=_make_party_remove(row_controls)),
                col={"xs": 12, "sm": 6, "md": 2},
            ),
        ], spacing=6, run_spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER)
        party_rows.append(row_controls)

    _append_party_row(role_value="buyer")
    _append_party_row(role_value="seller")
    _render_party_rows()

    def _sync_same_as_deed_areas(_=None):
        for row in party_rows:
            if row["same_as_deed"].value:
                row["area"].value = area_value.value or ""

    area_value.on_change = _sync_same_as_deed_areas

    custom_formula_fields: list[dict[str, Any]] = []
    custom_field_inputs: dict[str, ft.TextField] = {}
    custom_field_controls = ft.ResponsiveRow(run_spacing=5)

    def render_custom_field_inputs(fields: list[dict[str, Any]]) -> None:
        """Build numeric form inputs from saved custom formula field definitions."""
        custom_formula_fields.clear()
        custom_formula_fields.extend(fields)
        custom_field_inputs.clear()
        custom_field_controls.controls.clear()
        for item in custom_formula_fields:
            key = item["field_key"]
            field = ft.TextField(label=item["label"], hint_text="Optional numeric formula input")
            custom_field_inputs[key] = field
            custom_field_controls.controls.append(
                ft.Container(field, col={"xs": 12, "md": 4})
            )

    rate_records: dict[str, list[dict[str, Any]]] = {"dc": [], "fbr": []}
    # Candidate count from the latest refresh_rate_matches run, so calculate()
    # can tell "nothing matched" apart from "matched but no active rate".
    match_state: dict[str, int] = {"candidates": 0}

    hint_generation = 0

    def _text_value(control) -> str:
        return (control.value or "").strip()

    def _active_location_fields():
        if property_profile.value == "rural":
            return [("district", district), ("tehsil", tehsil),
                    ("qanoongoi", qanoongoi), ("mauza", mauza),
                    ("locality", schedule_location), ("square_no", square_no), ("kila_no", kila_no)]
        return [("tehsil", tehsil), ("committee_town", town), ("revenue_circle", revenue_circle),
                ("property_area", property_area), ("locality", schedule_location),
                ("square_no", square_no), ("kila_no", kila_no), ("khasra_no", khasra_no)]

    def _location_context() -> dict[str, str]:
        return {
            key: _text_value(control)
            for key, control in _active_location_fields()
        }

    def _dc_unit_options() -> list[ft.dropdown.Option]:
        """Rebuild the full DC unit menu so fetching never hides the field."""
        return [
            ft.dropdown.Option(unit, RATE_UNITS[unit]) for unit in DC_RATE_UNITS
        ]

    def _schedule_filters() -> dict[str, str]:
        """Any entered field is enough to fetch a schedule.

        Only fields visible for the current rural/urban profile are included,
        so a stale value from the other profile cannot silently narrow the
        query. Classification is included alongside the other fields.
        """
        filters = {
            key: value
            for key, value in _location_context().items()
            if value
        }
        selected_class = _text_value(classification)
        if selected_class and selected_class.casefold() != "none":
            filters["classification"] = selected_class
        return filters

    def _apply_location_hints(values_by_field: dict[str, list[str]]) -> None:
        for key, control in _active_location_fields():
            control.suggestions = [
                ft.AutoCompleteSuggestion(key=value, value=value)
                for value in values_by_field.get(key, [])
            ]

    def refresh_location_hints() -> None:
        """Load schedule-backed type-ahead values directly from the database."""
        active = _active_location_fields()
        try:
            values_by_field = list_location_hint_values(
                land_type=property_profile.value,
                context=_location_context(),
                fields=[key for key, _control in active],
                limit=100,
                # Rural levels cascade: district filters Tehsil, Tehsil filters
                # Qanoongoi and Mauza, and so on down to Kila.
                hierarchy=property_profile.value == "rural",
            )
        except Exception as exc:
            status.value = f"Could not load location suggestions: {exc}"
            page.update()
            return
        _apply_location_hints(values_by_field)
        page.update()

    def schedule_location_hint_refresh() -> None:
        """Debounce keystroke queries so only the latest input reaches the DB."""
        nonlocal hint_generation
        hint_generation += 1
        generation = hint_generation
        # Let the user know suggestions are being fetched in the background.
        suggestions_status.value = "Loading location suggestions…"
        page.update()

        async def load_hints():
            await asyncio.sleep(0.15)
            if generation != hint_generation:
                return
            active = _active_location_fields()
            try:
                values_by_field = await asyncio.to_thread(
                    list_location_hint_values,
                    land_type=property_profile.value,
                    context=_location_context(),
                    fields=[key for key, _control in active],
                    limit=100,
                    hierarchy=property_profile.value == "rural",
                )
            except Exception as exc:
                if generation == hint_generation:
                    suggestions_status.value = ""
                    status.value = f"Could not load location suggestions: {exc}"
                    page.update()
                return
            if generation != hint_generation:
                return
            _apply_location_hints(values_by_field)
            suggestions_status.value = ""
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(load_hints)
        else:
            refresh_location_hints()
            suggestions_status.value = ""

    def matching_locations():
        # The DC / FBR rates tab searches without a candidate cap; the
        # calculator previously stopped at 200 locations, so a matching
        # schedule could be found there but "not fetched" here (developer
        # report 2). 1000 keeps the dropdown usable while matching the
        # rates-tab reach for real office data.
        return find_schedule_location_matches(
            land_type=property_profile.value,
            context=_location_context(),
            limit=1000,
        )

    def _rate_label(rate: dict[str, Any]) -> str:
        place = rate.get("mauza") or rate.get("property_area") or rate.get("committee_town") or rate.get("location_name") or "Location"
        unit = RATE_UNITS.get(rate.get("rate_unit"), rate.get("rate_unit") or "Unit")
        # Numeric columns return long fixed-point values such as
        # 2640100.00000000; show two decimals with thousand separators.
        try:
            amount = f"{Decimal(str(rate.get('rate_value'))):,.2f}"
        except (InvalidOperation, ValueError, TypeError):
            amount = str(rate.get("rate_value"))
        return f"Rs. {amount} / {unit.removeprefix('Per ')} · {rate.get('classification') or rate.get('property_type')} · {place}"

    def _location_option_label(row: dict[str, Any], include_cadastral: bool = True) -> str:
        """Compact, non-repeating location label with square/Kila tokens.

        The dropdown once read "village, district, tehsil, village"; the
        Mauza and village names are usually identical, so list each distinct
        name once and append Square/Kila so rows can be told apart.
        Individual pair options pass ``include_cadastral=False`` because the
        pair (Square X · Kila Y) is appended separately.
        """
        seen: set[str] = set()
        parts: list[str] = []
        for key in ("name", "mauza", "district", "tehsil", "committee_town", "property_area"):
            value = str(row.get(key) or "").strip()
            if value and value.casefold() not in seen:
                seen.add(value.casefold())
                parts.append(value)
        if include_cadastral:
            square = str(row.get("square_no") or "").strip()
            kila = str(row.get("kila_no") or "").strip()
            khasra = str(row.get("khasra_no") or "").strip()
            if square:
                parts.append(f"Square {square}")
            if kila:
                parts.append(f"Kila {kila}")
            if khasra:
                parts.append(f"Khasra {khasra}")
        return " · ".join(parts) or "Schedule location"

    def _rate_effective_on(row: dict[str, Any]) -> bool:
        """True when a rate row covers the transaction date.

        Mirrors the SQL effective-window condition; unparsable dates are
        kept (they were visible before this check existed).
        """
        start = row.get("effective_from")
        end = row.get("effective_to")
        try:
            if isinstance(start, str) and start:
                start = date.fromisoformat(str(start)[:10])
            if isinstance(end, str) and end:
                end = date.fromisoformat(str(end)[:10])
        except ValueError:
            return True
        if isinstance(start, date) and start > transaction_date:
            return False
        if isinstance(end, date) and end < transaction_date:
            return False
        return True

    def refresh_rate_matches(_=None):
        """Fetch active schedule rows and preselect unique unit/rate matches."""
        # Cache the current location inputs so page rebuilds (tab switches)
        # can restore them.
        draft_controls = {
            "district": district, "tehsil": tehsil, "qanoongoi": qanoongoi,
            "mauza": mauza, "town": town, "revenue_circle": revenue_circle,
            "property_area": property_area, "schedule_location": schedule_location,
            "square_no": square_no, "kila_no": kila_no, "khasra_no": khasra_no,
            "classification": classification, "area_value": area_value,
            "location_search": location_search,
        }
        _LOCATION_DRAFT.clear()
        _LOCATION_DRAFT["property_profile"] = property_profile.value
        for field_name, control in draft_controls.items():
            if control.value not in (None, ""):
                _LOCATION_DRAFT[field_name] = control.value
        # Any one entered schedule field (Mauza, Revenue circle, Qanoongoi,
        # Classification, etc.) is enough to fetch. Hidden fields from the
        # other rural/urban profile are excluded by _schedule_filters().
        schedule_filters = _schedule_filters()
        candidates = matching_locations() if schedule_filters else []
        candidate_ids = [int(item["id"]) for item in candidates]
        # The rates tab shows schedule rows regardless of their effective
        # window; the calculator filtered them by the transaction date, so a
        # schedule fetched successfully there was "not fetched" here
        # (developer report 2). All rows of the matched locations are
        # fetched now; rows effective on the transaction date are preferred,
        # and when only out-of-window rows exist they stay selectable with a
        # clear warning instead of vanishing.
        all_rates = [row for schedule in ("dc", "fbr")
                     for row in list_dc_rates(location_ids=candidate_ids,
                                              schedule_type=schedule)]
        effective_rates = [row for row in all_rates if _rate_effective_on(row)]
        rates_out_of_window = bool(all_rates) and not effective_rates
        if effective_rates:
            all_rates = effective_rates
        typed_classification = (
            classification.value if classification.value not in (None, "", "none") else None
        )
        if typed_classification:
            # A typed Classification narrows the candidate locations too:
            # only locations that still hold at least one matching DC rate
            # row stay selectable, which helps spot the exact schedule.
            matched_ids = {
                int(row["location_id"]) for row in all_rates
                if row.get("schedule_type") == "dc"
                and str(row.get("classification") or "").casefold() == typed_classification.casefold()
            }
            if matched_ids:
                candidates = [row for row in candidates if int(row["id"]) in matched_ids]
                all_rates = [row for row in all_rates if int(row["location_id"]) in matched_ids]
        # How many schedule rows actually matched the typed details right now.
        match_state["candidates"] = len(candidates)

        # A previously chosen option keeps its row selected. Individual-mode
        # option keys look like "id:square:kila", so compare the id part only.
        selected_key = str(location_match.value) if location_match.value else ""
        selected_id = selected_key.split(":")[0] if selected_key else ""
        if selected_id and any(str(row["id"]) == selected_id for row in candidates):
            candidates = [row for row in candidates if str(row["id"]) == selected_id]

        # With both Square and Kila typed, rows holding exactly that one pair
        # (a single square and a single Kila value) are the strongest matches;
        # a single such row is selected automatically.
        typed_square = _text_value(square_no)
        typed_kila = _text_value(kila_no)
        exact_keys: set[str] = set()
        typed_square_tokens: set[str] = set()
        typed_kila_tokens: set[str] = set()
        if typed_square and typed_kila:
            try:
                typed_square_tokens = {token.casefold() for token in expand_references(typed_square)}
                typed_kila_tokens = {token.casefold() for token in expand_references(typed_kila)}
            except DCRateServiceError:
                typed_square_tokens = typed_kila_tokens = set()
            if typed_square_tokens and typed_kila_tokens:
                for row in candidates:
                    try:
                        row_squares = [token.casefold() for token in expand_references(row.get("square_no"))]
                        row_kilas = [token.casefold() for token in expand_references(row.get("kila_no"))]
                    except DCRateServiceError:
                        continue
                    if (len(row_squares) == 1 and row_squares[0] in typed_square_tokens
                            and len(row_kilas) == 1 and row_kilas[0] in typed_kila_tokens):
                        exact_keys.add(str(row["id"]))

        # The location choices also show each location's measurement unit or
        # units so the user can tell schedules apart before picking one.
        dc_units_by_location: dict[str, set[str]] = {}
        for rate_row in all_rates:
            if rate_row.get("schedule_type") == "dc" and rate_row.get("rate_unit"):
                dc_units_by_location.setdefault(
                    str(rate_row["location_id"]), set()
                ).add(RATE_UNITS.get(rate_row["rate_unit"], rate_row["rate_unit"]))

        def _label_with_units(row: dict[str, Any], base_label: str) -> str:
            units = sorted(dc_units_by_location.get(str(row["id"]), ()))
            return f"{base_label} · {' / '.join(units)}" if units else base_label

        entries: list[tuple[str, str, str, str]] = [
            (str(row["id"]), _label_with_units(row, _location_option_label(row)), "", "")
            for row in candidates
        ]
        if (property_profile.value == "rural"
                and schedule_display.value == "individual" and candidates):
            expanded: list[tuple[str, str, str, str]] = []
            overflow = False
            for row in candidates:
                try:
                    squares = expand_references(row.get("square_no")) or [""]
                    kilas = expand_references(row.get("kila_no")) or [""]
                except DCRateServiceError:
                    # A stored range wider than the expansion cap cannot be
                    # shown as individual values; fall back to imported rows.
                    overflow = True
                    break
                pairs = [(square, kila) for square in squares for kila in kilas]
                if len(pairs) > 40 or len(expanded) + len(pairs) > 500:
                    overflow = True
                    break
                base_label = _location_option_label(row, include_cadastral=False)
                for square, kila in pairs:
                    key = f"{row['id']}:{square}:{kila}"
                    detail = " · ".join(part for part in (
                        f"Square {square}" if square else "",
                        f"Kila {kila}" if kila else "",
                    ) if part)
                    pair_label = f"{base_label} · {detail}" if detail else base_label
                    expanded.append((
                        key,
                        _label_with_units(row, pair_label),
                        square, kila,
                    ))
            if not overflow:
                entries = expanded
                if typed_square_tokens and typed_kila_tokens:
                    # In individual mode the exact keys are the pair entries
                    # matching the typed Square and Kila.
                    exact_keys = {
                        key for key, _label, square, kila in entries
                        if square.casefold() in typed_square_tokens
                        and kila.casefold() in typed_kila_tokens
                    }
                # Keep only expanded choices covering the typed Square/Kila so
                # a typed pair points straight at the relevant schedules.
                if len(entries) > 1 and (typed_square or typed_kila):
                    narrowed = [
                        entry for entry in entries
                        if (not typed_square_tokens or entry[2].casefold() in typed_square_tokens)
                        and (not typed_kila_tokens or entry[3].casefold() in typed_kila_tokens)
                    ]
                    if narrowed:
                        entries = narrowed

        if exact_keys:
            # Show the most exact schedules first in the dropdown.
            entries.sort(key=lambda entry: 0 if entry[0] in exact_keys else 1)
        location_match.options = [ft.dropdown.Option(key, label) for key, label, _sq, _kl in entries]
        location_match.visible = len(entries) > 1
        # The combined Square/Kila search box appears only when the user asks
        # for it via the checkbox (developer request); otherwise the separate
        # Square and Kila fields drive the queries.
        location_search.visible = bool(candidates) and bool(combined_search_toggle.value)
        # Individual expansion follows the rural import rules only. The radio
        # stays visible for rural so the user always finds it; without
        # candidates it is disabled because there is nothing to display yet.
        _set_schedule_display_visible(property_profile.value == "rural", not candidates)
        valid_keys = {entry[0] for entry in entries}
        current_value = str(location_match.value) if location_match.value else ""
        if len(entries) == 1:
            location_match.value = entries[0][0]
        elif len(exact_keys) == 1 and next(iter(exact_keys)) in valid_keys:
            location_match.value = next(iter(exact_keys))
        elif current_value not in valid_keys:
            # The selected option (for example a row id kept while switching
            # to individual pair keys) no longer exists; clear the stale pick.
            location_match.value = None
        if location_match.value is None and len(exact_keys) > 1:
            # Rural auto-fetch: Mauza + Square + Kila can identify the exact
            # schedule outright. Duplicate schedule rows for the same pair
            # (for example road-side variants sharing one published rate) are
            # not a real choice: when every matched location's DC rows carry
            # the identical rate, select the first exact pair automatically.
            exact_ids = sorted({key.split(":")[0] for key in exact_keys})
            dc_exact = [
                row for row in all_rates
                if row.get("schedule_type") == "dc" and str(row.get("location_id")) in exact_ids
            ]

            def _rate_signature(row: dict[str, Any]) -> tuple[str, ...]:
                return (
                    str(row.get("rate_value")), str(row.get("rate_unit")),
                    str(row.get("classification")), str(row.get("floor")),
                    str(row.get("effective_from")),
                )

            if dc_exact and len({_rate_signature(row) for row in dc_exact}) == 1:
                location_match.value = sorted(exact_keys)[0]
        if not candidates:
            rate_records["dc"], rate_records["fbr"] = [], []
            dc_rate_choice.options, fbr_rate_choice.options = [], []
            dc_rate_choice.value, fbr_rate_choice.value = None, None
            # The DC unit menu stays fully populated even with no matches, so
            # fetching never makes the control appear enabled/disabled.
            dc_rate_unit.options = _dc_unit_options()
            fbr_rate_unit.options = []
            dc_rate_unit.value, fbr_rate_unit.value = None, None
            # The DC unit and rate dropdowns stay visible permanently
            # (developer request): an empty menu with its hint beats a
            # control that appears and disappears.
            dc_rate_unit.visible = dc_rate_choice.visible = True
            fbr_rate_unit.visible = fbr_rate_choice.visible = False
            rate_match_status.value = "No schedule location matches these details. Check the selected Mauza, square and Kila."
            # Rural keeps the display radio visible but inactive (no rows to
            # show either way).
            _set_schedule_display_visible(property_profile.value == "rural", True)
            page.update()
            return

        # A chosen (or auto-selected) location determines the exact DC
        # schedule: its rate rows feed the DC unit/rate menus below, so a
        # unique rate is picked automatically instead of asking the user to
        # disambiguate rows from other candidate locations.
        selected_key_value = str(location_match.value) if location_match.value else ""
        selected_location_id = selected_key_value.split(":")[0]
        dc_pool = [row for row in all_rates if row.get("schedule_type") == "dc"]
        fbr_pool = [row for row in all_rates if row.get("schedule_type") == "fbr"]
        if selected_location_id:
            dc_pool = [
                row for row in dc_pool
                if str(row.get("location_id")) == selected_location_id
            ]
            fbr_on_picked = [
                row for row in fbr_pool
                if str(row.get("location_id")) == selected_location_id
            ]
            if not fbr_on_picked:
                # Urban/FBR: the FBR schedule usually lives on a sibling
                # location row imported from the FBR sheet (only the shared
                # columns match — tehsil, revenue circle, location, square).
                # Keep the context-matched FBR rows of the other candidates so
                # the FBR valuation still resolves (developer report).
                fbr_pool = fbr_on_picked or fbr_pool

        if classification.value not in (None, "", "none"):
            dc_pool = [row for row in dc_pool if str(row.get("classification") or "").casefold()
                       == classification.value.casefold()]
            fbr_pool = [row for row in fbr_pool if str(row.get("classification") or "").casefold()
                        == classification.value.casefold()]
        for schedule, unit_control, rate_control in (
            ("dc", dc_rate_unit, dc_rate_choice), ("fbr", fbr_rate_unit, fbr_rate_choice)
        ):
            rows = dc_pool if schedule == "dc" else fbr_pool
            # A rate pinned by the extended FBR search survives the refresh:
            # it is added to the pool and kept selected (developer report
            # 1.2), until the user picks a different rate in the menu.
            if (schedule == "fbr" and fbr_search_pin is not None
                    and str(fbr_search_pin["id"]) not in {str(row["id"]) for row in rows}):
                rows = [fbr_search_pin, *rows]
            units = sorted({row["rate_unit"] for row in rows})
            unit_control.options = [
                ft.dropdown.Option(unit, RATE_UNITS.get(unit, unit)) for unit in units
            ]
            # The DC unit and rate menus stay permanently visible (developer
            # request). FBR menus appear whenever the matched locations carry
            # FBR schedule rows — including rural deeds, so rural FBR taxes
            # can actually calculate.
            unit_control.visible = (
                schedule == "dc" or bool(units)
            )
            # When the schedule is unambiguous (one location selected or a
            # single candidate) the first unit and rate are selected
            # automatically (developer rule: if more than one unit appears,
            # select any one of them). With several candidate locations the
            # choice stays open so the user picks the exact schedule first.
            unambiguous = bool(selected_location_id) or len(candidates) == 1
            if unambiguous:
                unit_control.value = units[0] if units else None
            elif unit_control.value not in units:
                unit_control.value = None
            # A pinned extended-search row keeps its own unit selected.
            if (schedule == "fbr" and fbr_search_pin is not None
                    and fbr_search_pin.get("rate_unit") in units):
                unit_control.value = fbr_search_pin["rate_unit"]
            rows = [row for row in rows if not unit_control.value or row["rate_unit"] == unit_control.value]
            rate_records[schedule] = rows
            rate_control.options = [ft.dropdown.Option(str(row["id"]), _rate_label(row)) for row in rows]
            rate_control.visible = (
                schedule == "dc" or bool(rows)
            )
            if unambiguous:
                rate_control.value = str(rows[0]["id"]) if rows else None
            elif (schedule == "fbr" and fbr_search_pin is not None
                    and str(fbr_search_pin["id"]) in {str(row["id"]) for row in rows}):
                rate_control.value = str(fbr_search_pin["id"])
            elif rate_control.value not in {str(row["id"]) for row in rows}:
                rate_control.value = None
        # The classification menu stays DB-backed; do not narrow it to the
        # current search results (that made options appear/disappear).
        selected_dc = next((row for row in rate_records["dc"]
                            if str(row["id"]) == dc_rate_choice.value), None)
        window_note = ""
        if rates_out_of_window:
            windows = sorted({
                f"{row.get('effective_from')} to {row.get('effective_to') or 'open'}"
                for row in all_rates
            })
            window_note = (
                f" Note: none of these rows is effective on "
                f"{transaction_date.isoformat()} (window(s): "
                f"{'; '.join(windows[:3])}). Check the schedule dates "
                "before relying on the result."
            )
        if selected_dc:
            rate_match_status.value = (
                f"DC rate found: {_rate_label(selected_dc)}" + window_note
            )
        elif rate_records["dc"]:
            rate_match_status.value = (
                f"{len(rate_records['dc'])} DC rate(s) found. Choose a unit "
                "and rate to continue." + window_note
            )
        else:
            rate_match_status.value = (
                "The location matches, but no active DC rate was found for today's date."
            )
        page.update()

    def fetch_extreme_dc_rate(_=None, *, highest: bool = False):
        """Select the true lowest/highest DC rate of the entered details.

        The rates tab calculates its range over every matching row (all
        units, all schedule rows, no effective-date cut). The calculator used
        to look only at ``rate_records["dc"]``, which had already been
        narrowed to one unit and to rows effective on the transaction date.
        It also required a Mauza, so a single Revenue circle or a selected
        classification could not fetch anything. Query the rate table here
        with every entered field, merge those rows into the selectable pool,
        and pick the extreme from the complete set.
        """
        word = "highest" if highest else "lowest"
        rows = list(rate_records["dc"])
        lookup_note = ""

        filters = _schedule_filters()
        if filters:
            try:
                fresh_rows = list_dc_rates(schedule_type="dc", **filters)
                known_ids = {str(row["id"]) for row in rows}
                rows.extend(
                    row for row in fresh_rows
                    if str(row["id"]) not in known_ids
                )
                # Keep the dropdown/calculation pool in sync with what the
                # button just selected from.
                rate_records["dc"] = rows
                if not fresh_rows:
                    lookup_note = (
                        " No extra schedule rows were found for the entered "
                        "details outside the current search."
                    )
            except Exception as exc:
                # A failed convenience lookup must not break the button; the
                # previously fetched rows remain usable.
                lookup_note = f" Schedule lookup failed: {exc}"

        if not rows:
            rate_match_status.value = (
                "Fetch a schedule first — there is no DC rate row to pick from."
            )
            page.update()
            return

        def amount(row: dict[str, Any]) -> Decimal | None:
            try:
                return Decimal(str(row.get("rate_value")))
            except (InvalidOperation, ValueError, TypeError):
                return None

        candidates = [row for row in rows if amount(row) is not None]
        if not candidates:
            rate_match_status.value = (
                "None of the fetched DC rows carries a numeric rate value."
            )
            page.update()
            return
        target = (max if highest else min)(candidates, key=amount)
        # Rebuild both menus from the complete pool: the target's unit may not
        # have been offered by the narrowed pre-button search.
        # Keep the full unit menu available; only the selected value changes.
        # This stops the field appearing to enable/disable while fetching.
        dc_rate_unit.options = _dc_unit_options()
        dc_rate_unit.value = str(target["rate_unit"])
        unit_rows = [
            row for row in rows
            if str(row["rate_unit"]) == str(target["rate_unit"])
        ]
        dc_rate_choice.options = [
            ft.dropdown.Option(str(row["id"]), _rate_label(row))
            for row in unit_rows
        ]
        dc_rate_choice.value = str(target["id"])
        unit_label = RATE_UNITS.get(dc_rate_unit.value, dc_rate_unit.value or "")
        window_note = (
            " This row is outside the transaction-date window — check the "
            "schedule dates before relying on it."
            if not _rate_effective_on(target) else ""
        )
        rate_match_status.value = (
            f"Fetched the {word} DC rate for {unit_label}: {_rate_label(target)}. "
            "The estimate calculates against it."
            + window_note + lookup_note
        )
        page.update()

    def fetch_lowest_dc_rate(_=None):
        fetch_extreme_dc_rate(_=None, highest=False)

    def fetch_highest_dc_rate(_=None):
        fetch_extreme_dc_rate(_=None, highest=True)

    def fetch_schedule_by_id(_=None):
        """Load a specific DC/FBR schedule by copied ID (v0.2.83)."""
        raw = (schedule_id_field.value or "").strip()
        if not raw:
            rate_match_status.value = "Enter a schedule ID to fetch."
            page.update()
            return
        try:
            rate_id = int(raw)
        except ValueError:
            rate_match_status.value = "Schedule ID must be a number."
            page.update()
            return
        try:
            record = get_dc_rate(rate_id)
        except Exception as exc:
            rate_match_status.value = f"Could not load schedule ID #{rate_id}: {exc}"
            page.update()
            return
        if record is None:
            rate_match_status.value = f"No DC/FBR schedule found for ID #{rate_id}."
            page.update()
            return

        schedule = str(record.get("schedule_type") or "dc").lower()
        loc_id = str(record.get("location_id") or "")
        unit = str(record.get("rate_unit") or "")

        # Populate location/profile fields from the fetched schedule so the
        # normal Calculate/refresh flow has the context it expects.
        land_type = str(record.get("land_type") or "").strip().lower()
        if land_type in {"urban", "rural"} and property_profile.value != land_type:
            property_profile.value = land_type
            try:
                switch_property_profile()
            except Exception:
                pass

        field_map = {
            "district": district,
            "tehsil": tehsil,
            "qanoongoi": qanoongoi,
            "mauza": mauza,
            "committee_town": town,
            "revenue_circle": revenue_circle,
            "property_area": property_area,
            "schedule_location": schedule_location,
            "square_no": square_no,
            "kila_no": kila_no,
            "khasra_no": khasra_no,
            "classification": classification,
        }
        for key, control in field_map.items():
            value = record.get(key)
            if value not in (None, ""):
                control.value = str(value)

        # Rebuild normal match/rate state, then force-select the fetched record.
        refresh_rate_matches()

        if loc_id:
            option_keys = {str(opt.key) for opt in (location_match.options or [])}
            loc_option = ft.dropdown.Option(
                loc_id,
                record.get("name") or record.get("location_name") or f"Location #{loc_id}",
            )
            if loc_id not in option_keys:
                location_match.options = [loc_option, *(location_match.options or [])]
            location_match.value = loc_id
            location_match.visible = True
            # Re-run once so the rate pools align to the selected location.
            refresh_rate_matches()

        if schedule == "fbr":
            rate_records.setdefault("fbr", [])
            if all(str(row.get("id")) != str(record["id"]) for row in rate_records["fbr"]):
                rate_records["fbr"].insert(0, record)
            if unit:
                existing_units = [str(opt.key) for opt in (fbr_rate_unit.options or [])]
                if unit not in existing_units:
                    fbr_rate_unit.options = [
                        *(fbr_rate_unit.options or []),
                        ft.dropdown.Option(unit, RATE_UNITS.get(unit, unit)),
                    ]
                fbr_rate_unit.value = unit
                fbr_rate_unit.visible = True
            fbr_rows = [row for row in rate_records["fbr"] if str(row.get("rate_unit")) == unit] or rate_records["fbr"]
            fbr_rate_choice.options = [
                ft.dropdown.Option(str(row["id"]), _rate_label(row)) for row in fbr_rows
            ]
            fbr_rate_choice.value = str(record["id"])
            fbr_rate_choice.visible = True
        else:
            rate_records.setdefault("dc", [])
            if all(str(row.get("id")) != str(record["id"]) for row in rate_records["dc"]):
                rate_records["dc"].insert(0, record)
            dc_rate_unit.options = _dc_unit_options()
            if unit:
                dc_rate_unit.value = unit
            dc_rows = [
                row for row in rate_records["dc"]
                if not unit or str(row.get("rate_unit")) == unit
            ] or rate_records["dc"]
            dc_rate_choice.options = [
                ft.dropdown.Option(str(row["id"]), _rate_label(row)) for row in dc_rows
            ]
            dc_rate_choice.value = str(record["id"])
            dc_rate_choice.visible = True
            dc_rate_unit.visible = True

        place = " ".join(
            part for part in [
                record.get("mauza"),
                record.get("district"),
                record.get("tehsil"),
            ] if part
        )
        where = f" ({place})" if place else ""
        rate_match_status.value = (
            f"Fetched {schedule.upper()} schedule ID #{record['id']}{where}. "
            "Review the selected rate before calculating."
        )
        page.update()

    def refresh_location_state(_=None):
        # Any location change starts a new search context: a previously
        # pinned extended-search FBR rate must not leak into the next
        # registry entry (developer bug report 2).
        nonlocal fbr_search_pin
        fbr_search_pin = None
        schedule_location_hint_refresh()
        refresh_rate_matches()

    for control in (district, tehsil, qanoongoi, mauza, town, revenue_circle, property_area,
                    schedule_location, square_no, kila_no, khasra_no, classification,
                    dc_rate_unit, fbr_rate_unit, location_match):
        # Flet 1.0.4 Dropdown fires on_select when an option is picked; it has
        # no on_change event (AutoComplete fires on_select on pick and
        # on_change per keystroke, so both stay wired).
        if isinstance(control, (ft.Dropdown, ft.AutoComplete)):
            control.on_select = refresh_location_state
        control.on_change = refresh_location_state

    def on_mauza_change(_=None):
        # A new Mauza invalidates cadastral choices from the prior record.
        square_no.value = ""
        kila_no.value = ""
        # Drop the previously loaded suggestion lists right away: until the
        # async hint reload finishes they would still show Square/Kila values
        # from the old Mauza.
        square_no.suggestions = []
        kila_no.suggestions = []
        # The typed Square/Kila pair belonged to the previous Mauza search.
        location_search.value = ""
        refresh_location_state()

    def on_square_change(_=None):
        # Kila suggestions are scoped to the selected square.
        kila_no.value = ""
        kila_no.suggestions = []
        refresh_location_state()

    def on_district_change(_=None):
        # Selecting a District invalidates every level below it in the rural
        # hierarchy (Tehsil, Qanoongoi, Mauza, Square, Kila), otherwise stale
        # child values filter the next level's schedule lookups.
        tehsil.value = ""
        qanoongoi.value = ""
        mauza.value = ""
        square_no.value = ""
        kila_no.value = ""
        # The old suggestion lists were loaded for the previous District;
        # clearing them immediately keeps the async hint reload (which takes
        # a moment on a large database) from showing other tehsils' values.
        tehsil.suggestions = []
        qanoongoi.suggestions = []
        mauza.suggestions = []
        square_no.suggestions = []
        kila_no.suggestions = []
        location_search.value = ""
        refresh_location_state()

    def on_tehsil_change(_=None):
        qanoongoi.value = ""
        mauza.value = ""
        square_no.value = ""
        kila_no.value = ""
        qanoongoi.suggestions = []
        mauza.suggestions = []
        square_no.suggestions = []
        kila_no.suggestions = []
        location_search.value = ""
        refresh_location_state()

    def on_qanoongoi_change(_=None):
        mauza.value = ""
        square_no.value = ""
        kila_no.value = ""
        mauza.suggestions = []
        square_no.suggestions = []
        kila_no.suggestions = []
        location_search.value = ""
        refresh_location_state()

    # District → Tehsil → Qanoongoi cascade: both keystrokes (on_change) and
    # picking a suggestion (on_select) must reset the levels below.
    district.on_change = on_district_change
    district.on_select = on_district_change
    tehsil.on_change = on_tehsil_change
    tehsil.on_select = on_tehsil_change
    qanoongoi.on_change = on_qanoongoi_change
    qanoongoi.on_select = on_qanoongoi_change

    def on_location_search(_=None):
        """Turn a typed "square/kila" pair into the two cadastral inputs.

        The same schedule match then applies, so rates come from Mauza +
        Square + Kila (rural) exactly as the request describes. Clearing the
        field restores the unfiltered candidate list.
        """
        raw = (location_search.value or "").strip()
        if not raw:
            # Clearing the search gives back the unfiltered candidate list by
            # resetting the two parsed inputs as well.
            square_no.value = ""
            kila_no.value = ""
            refresh_rate_matches()
            return
        parts = [part.strip() for part in re.split(r"\s*[/\-]\s*", raw) if part.strip()]
        if not parts:
            return
        # Programmatic assignment deliberately skips the square handler that
        # clears Kila, so the parsed pair survives into the match query.
        square_no.value = parts[0]
        kila_no.value = parts[1] if len(parts) > 1 else ""
        refresh_rate_matches()

    location_search.on_change = on_location_search

    def on_combined_search_toggle(_=None):
        """Show/hide the combined Square/Kila entry; queries follow the checkbox.

        Unchecking clears the combined field and the two cadastral inputs it
        had filled, so subsequent queries use the Square/Kila fields only.
        """
        if not combined_search_toggle.value:
            location_search.value = ""
            square_no.value = ""
            kila_no.value = ""
            refresh_rate_matches()
            return
        refresh_rate_matches()
        page.update()

    combined_search_toggle.on_change = on_combined_search_toggle

    def search_fbr_schedule(_=None):
        """Find FBR schedules by their own sheet columns (developer request).

        Revenue circle, property area, location, and the location square
        number filter the FBR rows; the classification is matched on the
        rate rows. Empty fields are simply not applied, so any single field
        alone finds schedules. Fields left blank are prefilled from the
        typed urban context (Tehsil/Town/Revenue circle/Property area/
        Location/Square) so one search covers both sheet layouts.
        """
        prefill = (
            (fbr_search_circle, revenue_circle),
            (fbr_search_area, property_area),
            (fbr_search_location, schedule_location),
            (fbr_search_square, square_no),
        )
        for field, source in prefill:
            if not (field.value or "").strip() and (source.value or "").strip():
                field.value = source.value
        try:
            rows = list_dc_rates(
                schedule_type="fbr",
                revenue_circle=fbr_search_circle.value or "",
                property_area=fbr_search_area.value or "",
                locality=fbr_search_location.value or "",
                square_no=fbr_search_square.value or "",
                land_type="urban",
            )
        except Exception as exc:
            fbr_search_status.value = f"Could not search FBR schedules: {exc}"
            page.update()
            return
        classification = (fbr_search_classification.value or "").strip()
        if classification:
            rows = [
                row for row in rows
                if str(row.get("classification") or "").casefold()
                == classification.casefold()
            ]
        fbr_search_rows.clear()
        fbr_search_rows.update({str(row["id"]): row for row in rows})
        fbr_search_result.options = [
            ft.dropdown.Option(str(row["id"]), _rate_label(row)) for row in rows
        ]
        fbr_search_result.visible = bool(rows)
        if not rows:
            # A search that finds nothing clears a previously pinned rate so
            # the calculation falls back to the found DC rate (developer
            # request: FBR first, DC only as fallback).
            nonlocal fbr_search_pin
            fbr_search_pin = None
            fbr_search_result.value = None
            fbr_search_status.value = "No FBR schedule matched those fields."
            page.update()
            return
        if len(rows) == 1:
            fbr_search_result.value = str(rows[0]["id"])
        elif fbr_search_result.value not in {str(row["id"]) for row in rows}:
            fbr_search_result.value = None
        fbr_search_status.value = f"{len(rows)} FBR schedule(s) found."
        if len(rows) == 1:
            # A single match is used immediately (same auto-select rule as
            # the unit/rate menus); several matches wait for the user pick.
            pick_fbr_search_result()
            return
        page.update()

    def pick_fbr_search_result(_=None):
        """Use the chosen extended-search row as the calculation's FBR rate."""
        nonlocal fbr_search_pin
        row = fbr_search_rows.get(str(fbr_search_result.value or ""))
        if not row:
            return
        # Pin the row so the debounced rate refresh keeps it selected even
        # when the sibling location is not among the urban candidates
        # (developer report 1.2: the found schedule was lost on calculate).
        fbr_search_pin = dict(row)
        rate_records["fbr"] = [row]
        unit = row.get("rate_unit") or ""
        fbr_rate_unit.options = [
            ft.dropdown.Option(unit, RATE_UNITS.get(unit, unit))
        ] if unit else []
        fbr_rate_unit.value = unit or None
        fbr_rate_unit.visible = True
        fbr_rate_choice.options = [ft.dropdown.Option(str(row["id"]), _rate_label(row))]
        fbr_rate_choice.value = str(row["id"])
        fbr_rate_choice.visible = True
        fbr_search_status.value = f"FBR schedule selected: {_rate_label(row)}"
        page.update()

    fbr_search_button.on_click = search_fbr_schedule
    fbr_search_result.on_select = pick_fbr_search_result
    fbr_search_result.on_change = pick_fbr_search_result

    # Typing hints for the extended FBR fields (developer note 1.3): each
    # field offers the schedule-backed values matching what was typed, with
    # the other FBR fields as context.
    fbr_hint_generation = 0

    def fbr_finder_hint_refresh() -> None:
        nonlocal fbr_hint_generation
        fbr_hint_generation += 1
        generation = fbr_hint_generation

        def apply_fbr_hints() -> None:
            try:
                values_by_field = list_location_hint_values(
                    land_type="urban",
                    context={
                        "revenue_circle": fbr_search_circle.value or "",
                        "property_area": fbr_search_area.value or "",
                        "locality": fbr_search_location.value or "",
                        "square_no": fbr_search_square.value or "",
                    },
                    fields=["revenue_circle", "property_area", "locality", "square_no"],
                    limit=100,
                    hierarchy=False,
                )
            except Exception:
                return
            for field_name, control in (
                ("revenue_circle", fbr_search_circle),
                ("property_area", fbr_search_area),
                ("locality", fbr_search_location),
                ("square_no", fbr_search_square),
            ):
                control.suggestions = [
                    ft.AutoCompleteSuggestion(key=value, value=value)
                    for value in values_by_field.get(field_name, [])
                ]
            page.update()

        async def load_fbr_hints():
            await asyncio.sleep(0.15)
            if generation != fbr_hint_generation:
                return
            await asyncio.to_thread(apply_fbr_hints)

        if hasattr(page, "run_task"):
            page.run_task(load_fbr_hints)
        else:
            apply_fbr_hints()

    for fbr_field in (fbr_search_circle, fbr_search_area,
                      fbr_search_location, fbr_search_square):
        fbr_field.on_change = lambda event: fbr_finder_hint_refresh()
        fbr_field.on_select = lambda event: fbr_finder_hint_refresh()



    def on_fbr_rate_choice_manual(_=None):
        """A manual pick in the FBR menu replaces the extended-search pin."""
        nonlocal fbr_search_pin
        fbr_search_pin = None
        refresh_rate_matches(_)

    fbr_rate_choice.on_select = on_fbr_rate_choice_manual

    mauza.on_change = on_mauza_change
    mauza.on_select = on_mauza_change
    square_no.on_change = on_square_change
    square_no.on_select = on_square_change
    property_profile.on_change = refresh_location_state
    # Switching between imported and individual display rebuilds the choices.
    schedule_display.on_change = refresh_rate_matches

    def refresh_cached_location_lists(_=None):
        """Drop the cached suggestion lists and reload them from the DB.

        The location-hint service caches type-ahead values so repeated
        keystrokes and tab switches stay fast; this button is the developer's
        manual escape hatch after a schedule import or any doubt that the
        cached district/tehsil/qanoongoi/mauza lists are stale. The dimension
        cache is reloaded right away, otherwise the first queries after a
        refresh would silently fall back to the slow whole-table scans.
        """
        clear_location_hint_cache()
        suggestions_status.value = "Reloading location lists from the saved schedules…"
        status.value = ""
        page.update()

        async def reload_lists():
            try:
                await asyncio.to_thread(preload_location_dimensions)
            except Exception as exc:
                status.value = f"Could not reload location lists: {exc}"
                suggestions_status.value = ""
                page.update()
                return
            # Refresh the visible suggestions synchronously here instead of
            # scheduling the debounced task: the dimension cache is already
            # reloaded, so the four top-level fields answer from memory and
            # the cadastral query is scoped and quick.
            refresh_location_hints()
            suggestions_status.value = ""
            status.value = "Location suggestion lists refreshed from the saved schedules."
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(reload_lists)
        else:
            preload_location_dimensions()
            refresh_location_state()
            suggestions_status.value = ""
            status.value = "Location suggestion lists refreshed from the saved schedules."
            page.update()

    location_refresh_button = ft.OutlinedButton(
        "Refresh lists", on_click=refresh_cached_location_lists,
        tooltip=("Clears the cached district/tehsil/qanoongoi/mauza suggestion "
                 "lists and reloads them from the saved schedules."),
    )
    dc_rate_choice.on_select = refresh_rate_matches
    # fbr_rate_choice.on_select is wired to the pin-aware handler above.

    def show_estimate(estimate_id: int):
        saved = get_estimate(estimate_id)
        if not saved:
            status.value = "Saved estimate not found."
            page.update()
            return
        valuation = saved.get("result_snapshot", {}).get("valuation", {})
        charges = saved.get("result_snapshot", {}).get("charges", {})
        details = [
            f"Estimate #{saved['id']} · {saved['transaction_date']}",
            f"Task no.: {task_number(saved) or 'Not entered'}",
            f"Saved as: {estimate_name(saved) or 'Not named'}",
            f"Waseeka name: {waseeka_name(saved) or 'Not entered'}",
            f"Registry area: {registry_area(saved) or 'Not entered'}",
            f"Saved at: {saved_at_text(saved)}",
            f"Client: {saved.get('client_name') or 'Unlinked'}",
            f"Location: {(saved.get('location_snapshot') or {}).get('name', 'Not available')}",
            f"Transferred value: {_money(saved.get('transferred_value'))}",
            f"Registry written value: {_money(saved.get('input_snapshot', {}).get('registry_written_value', saved.get('declared_consideration')))}",
            "Charge totals: " + ", ".join(
                f"{currency} {amount}" for currency, amount in charges.get("totals_by_currency", {}).items()
            ),
            "Warnings: " + ("; ".join(saved.get("warnings", [])) or "None"),
            "Saved inputs: " + json.dumps(saved.get("input_snapshot", {}), ensure_ascii=False),
        ]
        for item in saved.get("charges", []):
            details.append(f"{item['name']} ({item.get('payer') or 'payer unspecified'}): {_money(item['amount'], item.get('currency_code', 'PKR'))}")
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Saved estimate #{estimate_id}"),
            content=ft.Column([ft.Text(line, selectable=True) for line in details],
                              tight=True, scroll=ft.ScrollMode.AUTO, width=640, height=500),
            actions=[
                ft.OutlinedButton("Export CSV", on_click=estimate_export_handler(estimate_id, "csv"), disabled=locked),
                ft.OutlinedButton("Export Excel", on_click=estimate_export_handler(estimate_id, "xlsx"), disabled=locked),
                ft.OutlinedButton("Export PDF", on_click=estimate_export_handler(estimate_id, "pdf"), disabled=locked),
                ft.OutlinedButton("Export ODS", on_click=estimate_export_handler(estimate_id, "ods"), disabled=locked),
                ft.OutlinedButton("Export JSON", on_click=estimate_export_handler(estimate_id, "json"), disabled=locked),
                ft.TextButton("Close", on_click=lambda _: page.pop_dialog()),
            ],
        ))

    def refresh_history(records=None):
        history_list.controls.clear()
        selected_estimates.clear()
        try:
            if records is None:
                records = list_estimates(limit=500, **_history_filter_kwargs())
            else:
                # Initial load passes the default recent list; still apply the
                # default period filters so the displayed count is consistent.
                records = list(records)
            history_records[:] = records
            if not records:
                history_list.controls.append(ft.Text(
                    "No saved estimates matched the current filters.",
                    color="#64748B",
                ))
            for record in records:
                estimate_id = record["id"]
                checkbox = ft.Checkbox(
                    value=False,
                    data=f"estimate_select:{estimate_id}",
                    tooltip="Include this estimate in a batch report",
                )

                def _on_select(event, estimate_id=estimate_id, checkbox=checkbox):
                    control = getattr(event, "control", None) or checkbox
                    _toggle_history_selection(estimate_id, bool(control.value))

                checkbox.on_change = _on_select
                identity = (
                    record.get("estimate_name")
                    or record.get("task_no")
                    or f"Estimate #{estimate_id}"
                )
                detail_bits = [
                    record.get("client_name") or "Unlinked client",
                    f"transferred {_money(record['transferred_value'])}",
                ]
                if record.get("task_no"):
                    detail_bits.insert(0, f"task {record['task_no']}")
                if record.get("waseeka_name"):
                    detail_bits.append(f"waseeka {record['waseeka_name']}")
                history_list.controls.append(ft.Container(
                    padding=10, bgcolor="#FFFFFF", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
                    content=ft.Row([
                        checkbox,
                        ft.Column([
                            ft.Text(
                                f"{identity} · {record['transaction_date']}",
                                weight=ft.FontWeight.BOLD,
                            ),
                            ft.Text(" · ".join(detail_bits), size=12),
                            ft.Text(
                                f"Saved: {saved_at_text(record)}", size=11,
                                color="#64748B",
                            ),
                        ], spacing=3, expand=True),
                        ft.TextButton("Open", on_click=lambda _, estimate_id=estimate_id: show_estimate(estimate_id)),
                    ]),
                ))
            history_status.value = (
                f"{len(records)} saved estimate(s) shown; 0 selected."
            )
            history_status.color = "#475569"
        except Exception as exc:
            history_records.clear()
            history_list.controls.append(ft.Text(
                f"Could not load saved estimates: {exc}", color="#B91C1C"
            ))
            history_status.value = f"Could not load saved estimates: {exc}"
            history_status.color = "#B91C1C"
        page.update()

    def draw_result(valuation: dict[str, Any], charges: dict[str, Any]):
        result_panel.controls.clear()
        result_panel.controls.extend([
            ft.Text(f"DC valuation: {_money(valuation['dc_value'])}", size=17, weight=ft.FontWeight.BOLD),
            ft.Text(f"FBR valuation: {_money(valuation['fbr_value']) if valuation['fbr_value'] is not None else 'Schedule unavailable'}", size=16),
            ft.Text(f"Registry written value: {_money(valuation['registry_written_value'])}", size=13),
            ft.Divider(),
        ])
        # Optional under-valuation check: when the written amount was entered,
        # state the deficient amount explicitly instead of hiding it in the
        # explanation text.
        comparison = valuation.get("comparison") or {}
        if comparison:
            difference = comparison["difference_declared_minus_valuation"]
            if comparison["declared_is_below_valuation"]:
                result_panel.controls.append(ft.Text(
                    f"Deficient amount (calculated valuation above written value): "
                    f"{_money(abs(difference))}",
                    size=14, weight=ft.FontWeight.BOLD, color="#B45309",
                ))
            elif difference == 0:
                result_panel.controls.append(ft.Text(
                    "Written value equals the calculated valuation.", size=12, color="#15803D"))
            else:
                result_panel.controls.append(ft.Text(
                    f"Written value exceeds the calculated valuation by {_money(difference)}.",
                    size=12, color="#15803D"))
        result_panel.controls.extend(ft.Text(line, size=12) for line in valuation["explanation"])
        if charges["charges"]:
            result_panel.controls.append(ft.Text("Taxes and fees", weight=ft.FontWeight.BOLD))
            result_panel.controls.extend(ft.Text(
                f"{line['name']} · {line.get('payer') or 'payer unspecified'}"
                + (f" — {line['party']['label']} ({line['party']['role']})" if line.get("party") else "")
                + f": {_money(line['amount'], line['currency_code'])}"
            ) for line in charges["charges"])
        else:
            result_panel.controls.append(ft.Text(
                "No tax/fee charges were calculated.", color="#64748B"
            ))
            rule_count = int(last_calculation.get("rule_count", 0))
            formula_count = int(last_calculation.get("formula_count", 0))
            if not rule_count and not formula_count:
                result_panel.controls.append(ft.Text(
                    "No tax or fee rules exist in the active database: "
                    f"{_active_database_label()}. Open Settings → Database and connect "
                    "the database that contains your saved rules, then calculate again.",
                    color="#B45309", size=12,
                ))
            else:
                result_panel.controls.append(ft.Text(
                    "Rules are configured but did not match this deed. "
                    "See 'Review required' below for the reason.",
                    color="#B45309", size=12,
                ))
        result_panel.controls.extend(ft.Text(
            f"Total {currency}: {_money(amount, currency)}", weight=ft.FontWeight.BOLD
        ) for currency, amount in charges["totals_by_currency"].items())
        # Optional comparison: the same fees computed on the registry written
        # value, side by side with the calculated ones. Rendered as one styled
        # container built together so the portable Flet client shows it.
        charges_written = charges.get("charges_on_written_valuation")
        if charges_written is not None:
            def _charge_key(line: dict[str, Any]) -> tuple[str, str]:
                party = line.get("party") or {}
                return (str(line.get("name")), str(party.get("label") or ""))

            written_by_key = {_charge_key(line): line for line in charges_written["charges"]}
            written_totals = charges_written.get("totals_by_currency", {})
            comparison_cells: list[tuple[str, str, str, str, bool]] = []
            for line in charges["charges"]:
                key = _charge_key(line)
                other = written_by_key.get(key)
                written_amount = other["amount"] if other else None
                difference = (
                    line["amount"] - written_amount
                    if written_amount is not None else None
                )
                deficient = bool(difference and difference > 0)
                comparison_cells.append((
                    f"{line['name']}"
                    + (f" — {line['party']['label']}" if line.get("party") else ""),
                    _money(line["amount"], line["currency_code"]),
                    _money(written_amount, other.get("currency_code", "PKR"))
                    if other else "—",
                    _money(difference, line["currency_code"])
                    if difference is not None else "—",
                    deficient,
                ))
            comparison_cells.append((
                "Total",
                " · ".join(f"{currency}: {_money(amount, currency)}" for currency, amount
                           in charges["totals_by_currency"].items()) or "—",
                " · ".join(f"{currency}: {_money(amount, currency)}" for currency, amount
                           in written_totals.items()) or "—",
                " · ".join(
                    f"{currency}: {_money(charges['totals_by_currency'].get(currency, Decimal('0')) - written_totals.get(currency, Decimal('0')), currency)}"
                    for currency in sorted(
                        set(charges["totals_by_currency"]) | set(written_totals)
                    )
                ) or "—",
                False,
            ))

            result_panel.controls.append(ft.Text(
                "Fee comparison (calculated valuation vs written value)",
                weight=ft.FontWeight.BOLD,
            ))
            result_panel.controls.append(_build_comparison_table(
                comparison_cells,
                last_calculation.get("table_template") or get_valuation_table_template(),
            ))

        warnings = valuation["warnings"] + charges["warnings"] + [
            f"{item['rule']}: {item['reason']}" for item in charges["skipped_rules"]
        ]
        if warnings:
            result_panel.controls.append(ft.Text("Review required", color="#B45309", weight=ft.FontWeight.BOLD))
            result_panel.controls.extend(ft.Text(f"• {warning}", color="#B45309", size=12) for warning in warnings)
        result_panel.controls.extend(ft.Text(line, size=12, color="#64748B") for line in charges.get("explanation", []))
        # Update through the page, not the nested panel control. A control-level
        # update requires the panel to be attached to a live page; the portable
        # build could silently skip freshly added result controls in that path.
        page.update()

    def clear_all_fields(_=None):
        """Clear every input on the Calculate tab for the next registry entry.

        Location fields, area, written value, rate menus, parties, advanced
        inputs, custom fields, and the extended FBR finder all reset; the
        location draft is cleared too so re-entering the tab cannot bring
        the cleared values back (developer request 3).
        """
        nonlocal fbr_search_pin
        fbr_search_pin = None
        text_controls = (
            district, tehsil, qanoongoi, mauza, schedule_location,
            square_no, kila_no, khasra_no, town, revenue_circle,
            property_area, area_value, registry_written_value, location_search,
            classification, task_no, waseeka_name_field, registry_area_field,
        )
        for control in text_controls:
            control.value = ""
        for control in (district, tehsil, qanoongoi, mauza,
                        square_no, kila_no, khasra_no):
            control.suggestions = []
        location_match.value = None
        location_match.options = []
        for field in fbr_search_circle, fbr_search_area, fbr_search_location, fbr_search_square:
            field.value = ""
            field.suggestions = []
        fbr_search_result.value = None
        fbr_search_result.options = []
        fbr_search_result.visible = False
        fbr_search_status.value = ""
        party_rows.clear()
        _append_party_row(role_value="buyer")
        _append_party_row(role_value="seller")
        _render_party_rows()
        client.value = "none"
        constructed.value = False
        building_material_value.value = "0"
        transaction_type.value = "sale"
        filer_tax_basis.value = "fbr_when_available"
        written_fbr_toggle.value = False
        floor.value = ""
        marla_setting.value = "272"
        for field in custom_field_inputs.values():
            field.value = ""
        form_error.value = ""
        last_calculation.clear()
        _reset_result_panel()
        _refresh_naming_hint()
        # The draft cache must not restore the cleared values on rebuild.
        _LOCATION_DRAFT.clear()
        switch_property_profile()
        status.value = "All fields cleared for the next registry entry."
        page.update()

    clear_all_button = ft.OutlinedButton("Clear all fields", on_click=clear_all_fields)

    def calculate(_):
        form_error.value = ""
        last_calculation.clear()
        try:
            # v0.2.81: a build profile can require a wait between two
            # "Calculate estimate" actions. The wait is consumed only after a
            # successful calculation, so fixing a validation error never
            # starts the clock.
            check_cooldown("valuation_estimate")
            dc_rate = next((row for row in rate_records["dc"]
                            if str(row["id"]) == dc_rate_choice.value), None)
            if dc_rate is None:
                refresh_rate_matches()
                dc_rate = next((row for row in rate_records["dc"]
                                if str(row["id"]) == dc_rate_choice.value), None)
            if dc_rate is None:
                location_typed = (
                    _text_value(mauza) if property_profile.value == "rural"
                    else (_text_value(property_area) or _text_value(town))
                )
                if not location_typed:
                    raise ValuationError(
                        "Choose a location first: enter the Mauza (rural) or Town/Property area "
                        "(urban) in the 'Property Profile & Location' section above."
                    )
                if not rate_records["dc"]:
                    if match_state["candidates"] == 0:
                        raise ValuationError(
                            "No schedule location matched the details you typed. "
                            "Check the District, Tehsil, Qanoongoi and Mauza spellings "
                            "in the 'Property Profile & Location' section above; the "
                            "suggestions only list values from the selected levels."
                        )
                    raise ValuationError(
                        "The location matched, but no active DC rate was found for today's date. "
                        "Check the Square/Kila fields and the classification filter."
                    )
                if len(location_match.options) > 1 and not location_match.value:
                    raise ValuationError(
                        "Several schedule locations match. Pick the exact one in the "
                        "'Choose matching schedule location' dropdown, then choose a DC rate."
                    )
                raise ValuationError(
                    "Several DC rates match this location. Choose one in the "
                    "'Matched DC rate' dropdown, then calculate again."
                )
            selected_location = dc_rate
            selected_mauza = (_text_value(mauza) if property_profile.value == "rural"
                              else selected_location.get("mauza") or selected_location.get("name") or "").strip()
            if not selected_mauza:
                selected_mauza = selected_location.get("name") or ""
            effective_classification = (
                classification.value if classification.value not in (None, "", "none")
                else dc_rate.get("classification") or dc_rate.get("property_type")
            )
            settings = AreaSettings(square_feet_per_marla=int(marla_setting.value))
            material_value = Decimal((building_material_value.value or "0").strip()) if constructed.value else Decimal("0")
            if material_value < 0:
                raise ValuationError("Building material value cannot be negative.")
            written_value = (registry_written_value.value or "").strip() or None
            # Both area notations are accepted everywhere (developer
            # request): the canonical K-M-F dash form and the compact
            # "10k5m" / "5m" / "100f" / plain-kanal forms. The value is
            # normalized to K-M-F before it reaches the valuation engine.
            area_input = _text_value(area_value)
            normalized_area = area_input
            if area_input:
                try:
                    normalized_area = normalize_area_expression(area_input, settings=settings)
                except AreaError as exc:
                    raise ValuationError(str(exc)) from None
            fbr_rate = next((row for row in rate_records["fbr"]
                             if str(row["id"]) == fbr_rate_choice.value), None)
            valuation = calculate_dual_valuation(
                location_id=int(dc_rate["location_id"]),
                fbr_location_id=int(fbr_rate["location_id"]) if fbr_rate else None,
                property_type=effective_classification,
                classification=effective_classification,
                floor=dc_rate.get("floor"),
                transaction_date=transaction_date,
                area_value=normalized_area,
                area_unit="kmf",
                dc_rate_unit=dc_rate_unit.value or None,
                fbr_rate_unit=fbr_rate_unit.value or None,
                dc_rate_override=dc_rate,
                fbr_rate_override=fbr_rate,
                registry_written_value=written_value,
                settings=settings,
            )
            area_marla = Decimal(str(valuation["area_square_feet"])) / Decimal(settings.square_feet_per_marla)
            area_kanal = area_marla / Decimal(20)
            area_acre = area_kanal / Decimal(8)
            context = {
                "transaction_type": transaction_type.value,
                "property_type": effective_classification,
                "classification": effective_classification,
                "land_type": selected_location.get("land_type"),
                "property_value": valuation["property_value"],
                "transferred_value": valuation["transferred_value"],
                "declared_consideration": valuation["registry_written_value"],
                "registry_written_value": valuation["registry_written_value"],
                "building_material_value": material_value,
                "dc_value": valuation["dc_value"],
                "fbr_value": valuation["fbr_value"],
                "area": area_marla,
                "area_marla": area_marla,
                "area_kanal": area_kanal,
                "area_acre": area_acre,
                "area_square_feet": valuation["area_square_feet"],
                "mauza": selected_mauza,
                "property_profile": property_profile.value,
                "district": _text_value(district) or selected_location.get("district"),
                "tehsil": _text_value(tehsil) or selected_location.get("tehsil"),
                "town": _text_value(town) or selected_location.get("committee_town"),
                "revenue_circle": _text_value(revenue_circle) or selected_location.get("revenue_circle"),
                "property_area": _text_value(property_area) or selected_location.get("property_area"),
                "location": _text_value(schedule_location) or selected_location.get("locality") or selected_location.get("name"),
                "square_no": (square_no.value or "").strip() or None,
                "kila_no": (kila_no.value or "").strip() or None,
                "khasra_no": (khasra_no.value or "").strip() or None,
                "has_fbr_schedule": valuation["fbr_value"] is not None,
                "area_quantity": valuation["rate_quantity"],
                "area_rate_unit": valuation["rate_unit"],
                "plot_count": 1,
                "plot_unit": "plot",
                "property_count": 1,
                "property_unit": "property",
            }
            # Deed parties replace the previous single buyer/seller status
            # dropdowns. A role with exactly one party keeps its status in the
            # global context; with several parties the filer-dependent rules
            # are evaluated per party instead. Party areas accept the same
            # written formats as the deed area: "10" or "10k" means 10 kanal,
            # "5m" marla, "100f" square feet, "10k5m9f" or "10-5-9" the full
            # K-M-F form (case-insensitive). A plain fraction such as "1/2" is
            # read against the deed area from 'Valuation Rates & Area'.
            parties = []
            for row in party_rows:
                area_text = (row["area"].value or "").strip()
                party_name = (row["name"].value or "").strip() or row["role"].value or "party"
                area_marla_text = None
                if row["same_as_deed"].value:
                    if area_marla <= 0:
                        raise ValueError(
                            f"Party '{party_name}': enter the deed area in "
                            "'Valuation Rates & Area' before ticking "
                            "'Same as deed area'."
                        )
                    area_marla_text = str(area_marla)
                elif area_text:
                    try:
                        area_marla_value = parse_area_share_expression(
                            area_text, area_marla, settings=settings,
                        )
                    except AreaError as exc:
                        raise ValueError(f"Party '{party_name}': {exc}") from None
                    area_marla_text = str(area_marla_value)
                parties.append({
                    "role": row["role"].value or "buyer",
                    "name": (row["name"].value or "").strip() or None,
                    "area_marla": area_marla_text,
                    "filer_status": row["status"].value or "unknown",
                })
            buyer_parties = [party for party in parties if party["role"] == "buyer"]
            seller_parties = [party for party in parties if party["role"] == "seller"]
            context["buyer_filer_status"] = (
                buyer_parties[0]["filer_status"] if len(buyer_parties) == 1 else "unknown"
            )
            context["seller_filer_status"] = (
                seller_parties[0]["filer_status"] if len(seller_parties) == 1 else "unknown"
            )
            custom_values = {}
            for key, field in custom_field_inputs.items():
                value = (field.value or "").strip()
                if value:
                    try:
                        custom_values[key] = Decimal(value)
                    except (InvalidOperation, ValueError):
                        raise ValueError(f"Custom field '{field.label}' must be a valid number.") from None
            context.update(custom_values)
            rules = list_tax_fee_rules()
            formulas = list_registry_fee_formulas()
            # v0.2.43: the schedule choice applies to rural and urban deeds
            # alike. An FBR schedule is used only when the user selected it
            # and one actually resolved; otherwise 236C/236K fall back to DC,
            # so a preset saved with base=fbr_value still calculates by filer
            # status in rural/no-FBR cases. Only calculation copies change;
            # saved rules and their filer conditions are untouched.
            use_fbr_for_filer_rules = (
                filer_tax_basis.value != "dc"
                and fbr_rate is not None
                and valuation["fbr_value"] is not None
            )
            rules = apply_236_schedule_basis(
                rules, use_fbr_schedule=use_fbr_for_filer_rules
            )
            # Both values are available to rules; each rule explicitly picks
            # DC or FBR as its calculation base. Registry formulas use the same
            # separated context and save their expression/source snapshots.
            def compute_charges(ctx: dict[str, Any]) -> dict[str, Any]:
                """Compute rule charges plus registry formulas for one context."""
                if parties:
                    result = calculate_charges_for_parties(
                        rules=rules, transaction_date=transaction_date, context=ctx,
                        parties=parties, jurisdiction=["Punjab", "Punjab, Pakistan"],
                    )
                else:
                    result = calculate_charges(
                        rules=rules, transaction_date=transaction_date,
                        context=ctx, jurisdiction=["Punjab", "Punjab, Pakistan"])
                formulas_result = calculate_registry_fee_formulas(
                    formulas=formulas, effective_on=transaction_date,
                    context=ctx, jurisdictions=["Punjab", "Punjab, Pakistan"],
                    custom_variables=[field["field_key"] for field in custom_formula_fields],
                )
                result["charges"].extend(formulas_result["charges"])
                for currency, amount in formulas_result["totals_by_currency"].items():
                    result["totals_by_currency"][currency] = result["totals_by_currency"].get(currency, Decimal("0")) + amount
                result["warnings"].extend(formulas_result["warnings"])
                result["warnings"].extend(f"{item['rule']}: {item['reason']}" for item in formulas_result["skipped_rules"])
                if result["skipped_rules"]:
                    result["warnings"].extend(
                        f"{item['rule']}: {item['reason']}" for item in result["skipped_rules"]
                    )
                return result

            charges = compute_charges(context)
            # 236C/236K are filer-dependent and must never be assumed. When a
            # rule is configured but a party's status is still Unknown, say so
            # explicitly instead of silently omitting the charge (the portable
            # build made this look like a calculation failure).
            filer_rules_configured = any(
                str(rule.get("category") or "").casefold() in {"236c", "236k"}
                for rule in rules
            )
            unknown_roles = sorted({
                str(party.get("role") or "")
                for party in parties
                if str(party.get("filer_status") or "unknown").casefold() == "unknown"
            })
            if filer_rules_configured and unknown_roles:
                charges["warnings"].append(
                    "236C/236K rules are configured, but the "
                    + " and ".join(unknown_roles)
                    + " tax status is Unknown. Select ATL, Non-ATL, or Late filer "
                    "for the relevant party to calculate those filer-based charges."
                )
            if (filer_rules_configured and filer_tax_basis.value != "dc"
                    and not use_fbr_for_filer_rules):
                charges["warnings"].append(
                    "236C/236K fees used the DC schedule because no FBR schedule "
                    "was found for this deed."
                )
            # Second comparison base (developer request): the registry
            # written value. The same fees are computed against it so the
            # result can show a side-by-side comparison. A checkbox chooses
            # whether the FBR-based rules (236C/236K) in THIS column use the
            # found FBR schedule (checked) or the DC schedule (unchecked —
            # the written value replaces the FBR base too); it affects this
            # column only.
            written_base = valuation.get("registry_written_value")
            if written_base is not None:
                written_context = dict(context)
                written_context["dc_value"] = written_base
                written_context["property_value"] = written_base
                written_context["transferred_value"] = written_base
                if not written_fbr_toggle.value:
                    written_context["fbr_value"] = written_base
                charges["charges_on_written_valuation"] = compute_charges(written_context)
            inputs = {
                "location_id": int(dc_rate["location_id"]),
                "client_id": int(client.value) if client.value not in (None, "none") else None,
                "task_no": (task_no.value or "").strip() or None,
                "waseeka_name": (waseeka_name_field.value or "").strip() or None,
                "registry_area": (registry_area_field.value or "").strip() or None,
                "transaction_date": transaction_date,
                "transaction_type": transaction_type.value,
                "jurisdiction": "Punjab",
                "mauza": selected_mauza,
                "square_no": (square_no.value or "").strip() or None,
                "kila_no": (kila_no.value or "").strip() or None,
                "khasra_no": (khasra_no.value or "").strip() or None,
                "property_type": effective_classification,
                "classification": effective_classification,
                "schedule_type": "dc_and_fbr",
                "transaction_date_is_automatic": True,
                "floor": dc_rate.get("floor"),
                "area_value": area_value.value,
                "area_unit": "kmf",
                "square_feet_per_marla": settings.square_feet_per_marla,
                "dc_rate_unit": dc_rate_unit.value,
                "fbr_rate_unit": fbr_rate_unit.value,
                # v0.2.43: preserve which schedule the user requested and what
                # was actually applied, so a later rule edit cannot reinterpret
                # this saved estimate's 236C/236K basis.
                "filer_tax_basis": filer_tax_basis.value,
                "filer_tax_basis_applied": (
                    "fbr_value" if use_fbr_for_filer_rules else "dc_value"
                ),
                "written_column_on_fbr_schedule": bool(written_fbr_toggle.value),
                "registry_written_value": valuation["registry_written_value"],
                "building_material_value": material_value,
                "constructed": constructed.value,
                # Model compatibility: the selected property is treated as a
                # complete property for this stage; no share inputs are shown.
                "share_numerator": 1,
                "share_denominator": 1,
                "declared_consideration": valuation["registry_written_value"],
                "parties": [
                    {key: party[key] for key in ("role", "name", "area_marla", "filer_status")}
                    for party in parties
                ],
                "buyer_filer_status": context["buyer_filer_status"],
                "seller_filer_status": context["seller_filer_status"],
                "custom_formula_fields": custom_values,
                "fbr_rate_id": int(fbr_rate["id"]) if fbr_rate else None,
            }
            last_calculation.update({
                "inputs": inputs, "valuation": valuation, "charges": charges,
                # Rendering needs to distinguish an empty database from rules
                # that exist but did not match this deed.
                "rule_count": len(rules), "formula_count": len(formulas),
                # Needed by the current-result exporters: the schedule row and
                # rates behind this particular calculation.
                "location": {key: value for key, value in dc_rate.items()
                             if not str(key).startswith("_")},
                "dc_rate": dc_rate,
                "fbr_rate": fbr_rate,
                # The style selected in Settings is captured with the result so
                # exports and re-renders use the same table appearance.
                "table_template": get_valuation_table_template(),
            })
            draw_result(valuation, charges)
            record_cooldown("valuation_estimate")
            status.value = "Estimate calculated. Review warnings before relying on any charge." 
        except BuildCooldownError as exc:
            form_error.value = str(exc)
        except (ValuationError, TaxRuleError, RegistryFeeFormulaError, ValueError, TypeError, StopIteration) as exc:
            form_error.value = str(exc)
        except Exception as exc:
            form_error.value = f"Could not calculate estimate: {exc}"
        page.update()

    def save_current(_):
        if locked:
            _lock_notice()
            return
        if not last_calculation:
            status.value = "Calculate an estimate before saving it."
            page.update()
            return
        try:
            payload = last_calculation
            inputs = dict(payload["inputs"])
            inputs.update({
                "task_no": (task_no.value or "").strip() or None,
                "waseeka_name": (waseeka_name_field.value or "").strip() or None,
                "registry_area": (registry_area_field.value or "").strip() or None,
            })
            client_id = inputs.get("client_id")
            estimate_id = save_estimate(
                inputs=inputs, valuation=payload["valuation"],
                charges=payload["charges"], client_id=client_id,
            )
            # The service may generate a task number. Show the final identity
            # in the form so the user can quote it immediately.
            saved = get_estimate(estimate_id)
            if saved:
                if saved.get("task_no"):
                    task_no.value = saved["task_no"]
                last_calculation["inputs"].update(inputs)
                last_calculation["inputs"]["task_no"] = saved.get("task_no")
                last_calculation["inputs"]["estimate_name"] = estimate_name(saved)
                _refresh_naming_hint()
            refresh_history()
            label = estimate_name(saved) if saved else None
            status.value = (
                f"Estimate #{estimate_id} saved as {label}. Rate and charge "
                "snapshots are preserved."
                if label
                else f"Estimate #{estimate_id} saved with its rate and charge snapshots."
            )
        except Exception as exc:
            status.value = f"Could not save estimate: {exc}"
        page.update()

    formula_list = ft.ListView(height=180, spacing=5)

    def confirm_remove_formula(record: dict[str, Any]) -> None:
        """Ask before deleting one formula; nothing is removed without approval."""

        def do_remove(_=None):
            try:
                delete_registry_fee_formula(int(record["id"]))
                page.pop_dialog()
                refresh_formulas()
                status.value = f"Removed formula '{record['name']}'."
                status.color = "#15803D"
            except RegistryFeeFormulaError as exc:
                page.pop_dialog()
                status.value = str(exc)
                status.color = "#B91C1C"
            except Exception as exc:
                page.pop_dialog()
                status.value = f"Could not remove formula: {exc}"
                status.color = "#B91C1C"
            page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Remove registry formula?"),
            content=ft.Column([
                ft.Text(f"Remove formula '{record['name']}' ({record.get('formula_expression', '')})? It will stop applying to future calculations.", size=13),
                ft.Text("Saved estimates keep the charge snapshots recorded when they were saved.", size=12, color="#64748B"),
            ], tight=True, spacing=8),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Remove", on_click=do_remove),
            ],
        ))

    def refresh_formulas():
        """Reload persisted fee formulas shown directly under the calculator."""
        formula_list.controls.clear()
        try:
            formulas = list_registry_fee_formulas()
            if not formulas:
                formula_list.controls.append(ft.Text("No registry fee formulas saved.", color="#64748B"))
            for formula in formulas:
                formula_list.controls.append(ft.Row([
                    ft.Column([
                        ft.Text(f"{formula['name']} · {formula['category']}", weight=ft.FontWeight.BOLD),
                        ft.Text(f"{formula['formula_expression']} · {formula['verification_status']}", size=12),
                    ], expand=True, spacing=2),
                    ft.TextButton("Remove", on_click=lambda _, row=formula: confirm_remove_formula(row)),
                    ft.TextButton("Edit", on_click=lambda _, row=formula: open_formula_dialog(row)),
                ]))
        except Exception as exc:
            formula_list.controls.append(ft.Text(f"Could not load registry formulas: {exc}", color="#B91C1C"))

    def open_formula_dialog(existing: dict[str, Any] | None = None):
        """Create or update one persisted formula; formulas remain unverified by default."""
        existing = existing or {}
        name = ft.TextField(label="Fee name", value=existing.get("name", ""), expand=True)
        category = ft.TextField(label="Category", value=existing.get("category", "registry_fee"), expand=True)
        expression = ft.TextField(
            label="Formula", value=existing.get("formula_expression", ""),
            hint_text="Example: area * 2.5% + 2000", expand=True,
        )
        conditions = ft.TextField(
            label="Optional match conditions (JSON)",
            value=existing.get("eligibility_conditions_json", ""),
            hint_text='Example: {"when":{"mauza":"Sample","square_no":"12"}}',
            multiline=True, min_lines=2, max_lines=4, expand=True,
        )
        source = ft.TextField(label="Source reference (optional)", value=existing.get("source_reference") or "", expand=True)
        effective_from = ft.TextField(
            label="Effective from", value=str(existing.get("effective_from") or date.today().isoformat()), expand=True
        )
        effective_to = ft.TextField(
            label="Effective to (optional)", value=str(existing.get("effective_to") or ""), expand=True
        )
        payer = ft.Dropdown(label="Payer (optional)", value=existing.get("payer"), expand=True, options=[
            ft.dropdown.Option("buyer", "Buyer"), ft.dropdown.Option("seller", "Seller"),
            ft.dropdown.Option("other", "Other"),
        ])
        formula_error = ft.Text("", color="#B91C1C", size=12)

        def use_plra_formula(_=None):
            name.value = "PLRA charges"
            category.value = "plra"
            expression.value = "3300 if dc_value < 3000000 else dc_value * 0.1%"
            page.update()

        def save_formula(_):
            try:
                values = {
                    "name": name.value, "category": category.value,
                    "jurisdiction": "Punjab", "formula_expression": expression.value,
                    "eligibility_conditions_json": conditions.value,
                    "source_reference": source.value,
                    "effective_from": effective_from.value,
                    "effective_to": effective_to.value,
                    "payer": payer.value,
                    "verification_status": "unverified",
                }
                if existing.get("id"):
                    update_registry_fee_formula(formula_id=existing["id"], **values)
                else:
                    create_registry_fee_formula(**values)
                page.pop_dialog()
                refresh_formulas()
                status.value = "Registry fee formula saved. It is marked unverified until confirmed from an authoritative source."
            except (RegistryFeeFormulaError, ValueError) as exc:
                formula_error.value = str(exc)
            except Exception as exc:
                formula_error.value = f"Could not save formula: {exc}"
            page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True, title=ft.Text("Registry fee formula"),
            content=ft.Column([
                ft.Text(
                    "Built-in values: area (marlas), area_kanal, area_acre, area_square_feet, dc_value, fbr_value, registry_written_value, building_material_value. "
                    "Use + - * /, parentheses, and numeric conditions. Custom numeric fields are available as formula keys.",
                    size=12, color="#475569",
                ),
                ft.Text("PLRA example supplied by the user (unverified; assumes DC valuation): fixed 3,300 below 3,000,000, otherwise 0.1% of DC valuation.", size=12, color="#9A3412"),
                ft.OutlinedButton("Use supplied PLRA formula", on_click=use_plra_formula),
                ft.ResponsiveRow([
                    ft.Container(name, col={"xs": 12, "md": 6}),
                    ft.Container(category, col={"xs": 12, "md": 6}),
                    ft.Container(expression, col=12),
                    ft.Container(conditions, col=12),
                    ft.Container(source, col=12),
                    ft.Container(effective_from, col={"xs": 12, "md": 6}),
                    ft.Container(effective_to, col={"xs": 12, "md": 6}),
                    ft.Container(payer, col={"xs": 12, "md": 6}),
                ], run_spacing=4),
                formula_error,
            ], tight=True, scroll=ft.ScrollMode.AUTO, width=620, height=460),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                *([
                    ft.TextButton(
                        "Remove formula",
                        style=ft.ButtonStyle(color="#B91C1C"),
                        on_click=lambda _, row=existing: [page.pop_dialog(), confirm_remove_formula(row)],
                    )
                ] if existing.get("id") else []),
                ft.FilledButton("Save formula", on_click=save_formula),
            ],
        ))

    custom_fields_status = ft.Text("", size=12, color="#475569")

    def open_custom_fields_dialog(_=None):
        """Manage numeric inputs that are exposed to saved fee formulas."""
        label_field = ft.TextField(label="Field label", width=240)
        key_field = ft.TextField(label="Formula key", hint_text="e.g. plot_count_extra", width=240)
        error = ft.Text("", size=12, color="#B91C1C")
        saved_fields = ft.Column(height=260, spacing=5, scroll=ft.ScrollMode.AUTO)

        def load_fields():
            saved_fields.controls.clear()
            try:
                rows = list_registry_fee_custom_fields()
                render_custom_field_inputs(rows)
                if not rows:
                    saved_fields.controls.append(ft.Text("No custom fields defined yet."))
                for item in rows:
                    saved_fields.controls.append(ft.Row([
                        ft.Text(f"{item['label']}  ·  {item['field_key']}", expand=True),
                        ft.TextButton("Remove", on_click=lambda _, row=item: remove_field(row)),
                    ]))
            except Exception as exc:
                saved_fields.controls.append(ft.Text(f"Could not load custom fields: {exc}", color="#B91C1C"))

        def add_field(_=None):
            try:
                create_registry_fee_custom_field(label=label_field.value, field_key=key_field.value)
                label_field.value = ""
                key_field.value = ""
                error.value = ""
                load_fields()
                custom_fields_status.value = "Custom numeric field added. It is now available in the Calculate form and fee formulas."
                page.update()
            except (RegistryFeeFormulaError, ValueError) as exc:
                error.value = str(exc)
                page.update()
            except Exception as exc:
                error.value = f"Could not add custom field: {exc}"
                page.update()

        def remove_field(item):
            try:
                delete_registry_fee_custom_field(item["id"])
                error.value = ""
                load_fields()
                custom_fields_status.value = f"Removed custom field '{item['label']}'."
            except RegistryFeeFormulaError as exc:
                error.value = str(exc)
            page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True, title=ft.Text("Custom formula fields"),
            content=ft.Column([
                ft.Text("Custom fields are numeric inputs. Formula keys use lowercase letters, digits, and underscores; fields used by saved formulas cannot be removed."),
                ft.Row([label_field, key_field, ft.Button("Add field", on_click=add_field)], wrap=True),
                error, ft.Divider(), saved_fields,
            ], width=680, height=430, spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton("Close", on_click=lambda _: page.pop_dialog())],
        ))
        load_fields()
        page.update()

    # These controls form one shared chain: profile-specific location fields
    # query schedule-backed locations, the rate selectors expose the matching
    # DC/FBR rows, and Calculate passes those exact rows to the valuation
    # service rather than asking it to guess from a partial address.
    district_col = ft.Container(ft.Column([ft.Text("District", size=12, weight=ft.FontWeight.W_500), district], spacing=4), col={"xs": 12, "sm": 6, "md": 3})
    tehsil_col = ft.Container(ft.Column([ft.Text("Tehsil", size=12, weight=ft.FontWeight.W_500), tehsil], spacing=4), col={"xs": 12, "sm": 6, "md": 3})
    qanoongoi_col = ft.Container(ft.Column([ft.Text("Qanoongoi (optional)", size=12, weight=ft.FontWeight.W_500), qanoongoi], spacing=4), col={"xs": 12, "sm": 6, "md": 3})
    mauza_col = ft.Container(ft.Column([ft.Text("Mauza (type to search schedules)", size=12, weight=ft.FontWeight.W_500), mauza], spacing=4), col={"xs": 12, "sm": 6, "md": 3})
    town_col = ft.Container(ft.Column([ft.Text("Town / city", size=12, weight=ft.FontWeight.W_500), town], spacing=4), col={"xs": 12, "sm": 6, "md": 3}, visible=False)
    revenue_circle_col = ft.Container(ft.Column([ft.Text("Revenue circle", size=12, weight=ft.FontWeight.W_500), revenue_circle], spacing=4), col={"xs": 12, "sm": 6, "md": 3}, visible=False)
    property_area_col = ft.Container(ft.Column([ft.Text("Property area", size=12, weight=ft.FontWeight.W_500), property_area], spacing=4), col={"xs": 12, "sm": 6, "md": 3}, visible=False)
    classification_col = ft.Container(ft.Column([ft.Text("Classification", size=12, weight=ft.FontWeight.W_500), classification], spacing=4), col={"xs": 12, "sm": 6, "md": 3}, visible=True)
    locality_col = ft.Container(ft.Column([ft.Text("Locality / sub-area (optional)", size=12, weight=ft.FontWeight.W_500), schedule_location], spacing=4), col={"xs": 12, "sm": 6, "md": 6})
    square_col = ft.Container(ft.Column([ft.Text("Square no. (optional)", size=12, weight=ft.FontWeight.W_500), square_no], spacing=4), col={"xs": 6, "sm": 3, "md": 3})
    kila_col = ft.Container(ft.Column([ft.Text("Kila no. (optional)", size=12, weight=ft.FontWeight.W_500), kila_no], spacing=4), col={"xs": 6, "sm": 3, "md": 3})
    khasra_col = ft.Container(ft.Column([ft.Text("Khasra no. (optional)", size=12, weight=ft.FontWeight.W_500), khasra_no], spacing=4), col={"xs": 6, "sm": 3, "md": 3}, visible=False)

    location_fields_row = ft.ResponsiveRow([
        district_col,
        tehsil_col,
        qanoongoi_col,
        mauza_col,
        town_col,
        revenue_circle_col,
        property_area_col,
        classification_col,
        locality_col,
        square_col,
        kila_col,
        khasra_col,
    ], run_spacing=8)

    advanced_inputs = ft.Container(
        ft.ResponsiveRow([
            ft.Container(constructed, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(building_material_value, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(transaction_type, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(floor, col={"xs": 12, "sm": 6, "md": 6}),
            ft.Container(marla_setting, col={"xs": 12, "sm": 6, "md": 6}),
        ], run_spacing=8),
        padding=12,
        bgcolor="#F8FAFC",
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=8,
        visible=False,
    )
    advanced_button = ft.TextButton("6. Show advanced calculation fields")

    def toggle_advanced_inputs(_=None):
        advanced_inputs.visible = not advanced_inputs.visible
        advanced_button.content = "6. Hide advanced calculation fields" if advanced_inputs.visible else "6. Show advanced calculation fields"
        page.update()

    def switch_property_profile(_=None):
        is_rural = property_profile.value == "rural"
        district_col.visible = is_rural
        qanoongoi_col.visible = is_rural
        mauza_col.visible = is_rural
        town_col.visible = not is_rural
        revenue_circle_col.visible = not is_rural
        property_area_col.visible = not is_rural
        # Classification is available in both rural and urban modes: the
        # Lowest/Highest buttons use it alongside any other entered fields.
        classification_col.visible = True
        khasra_col.visible = not is_rural
        if is_rural:
            # Rural: two full rows of four equal cells (district/tehsil/
            # qanoongoi/mauza, then classification/locality/square/kila).
            locality_col.col = {"xs": 12, "sm": 6, "md": 3}
            square_col.col = {"xs": 6, "sm": 6, "md": 3}
            kila_col.col = {"xs": 6, "sm": 6, "md": 3}
        else:
            # Urban: tehsil/town/revenue circle/property area, then
            # classification/locality with the narrower square/Kila/Khasra.
            locality_col.col = {"xs": 12, "sm": 6, "md": 3}
            square_col.col = {"xs": 4, "sm": 4, "md": 2}
            kila_col.col = {"xs": 4, "sm": 4, "md": 2}
            khasra_col.col = {"xs": 4, "sm": 4, "md": 2}
        # FBR dropdowns are no longer hidden for rural deeds here; the rate
        # refresh shows them whenever the matched locations carry FBR rows,
        # so rural FBR fees can calculate.
        # The extended FBR finder is an urban tool (developer request).
        fbr_search_section.visible = not is_rural
        # Switching rural/urban starts a new search context: drop any pinned
        # extended-search rate (developer bug report 2).
        nonlocal fbr_search_pin
        fbr_search_pin = None
        refresh_rate_matches()

    advanced_button.on_click = toggle_advanced_inputs
    property_profile.on_change = switch_property_profile
    switch_property_profile()

    result_card = ft.Container(
        result_panel,
        padding=16,
        bgcolor="#FFFFFF",
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=10,
        height=360,
        alignment=ft.Alignment.TOP_LEFT,
        expand=False,
    )

    # Every input section is collapsible/expandable (developer request 4).
    def make_collapsible_card(title: str, body_controls: list, *, visible: bool = True,
                              number: int | None = None):
        body = ft.Column(body_controls, spacing=10)
        toggle_icon = ft.IconButton(
            icon=ft.Icons.EXPAND_LESS,
            tooltip="Collapse or expand this section",
        )
        header_title = f"{number}. {title}" if number is not None else title

        def toggle(_=None):
            body.visible = not body.visible
            toggle_icon.icon = (
                ft.Icons.EXPAND_MORE if not body.visible else ft.Icons.EXPAND_LESS
            )
            page.update()

        toggle_icon.on_click = toggle
        header = ft.Row(
            [ft.Text(header_title, size=15, weight=ft.FontWeight.BOLD, color="#1E293B", expand=True),
             toggle_icon],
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

    # Khewat schedule lookup (developer request 3): save the searched
    # schedule (location + selected DC/FBR rates, urban includes FBR) under
    # a khewat number and recall it later without re-typing; several
    # schedule rows may live under one khewat number. Each khewat belongs
    # to a mauza, so the search can be scoped by mauza/district/tehsil,
    # and khewats saved on the DC/FBR rates tab are offered here too
    # (developer request, next batch: both stores have the same job).
    khewat_no_field = ft.TextField(label="Khewat no.")
    # Mauza scopes the khewat search and is auto-filled from the currently
    # searched schedule (rural and urban) when a row is saved; it offers
    # type-ahead hints of the available mauzas (developer request).
    khewat_mauza_scope = ft.AutoComplete(
        data="khewat_mauza_scope", suggestions_max_height=220,
    )
    khewat_mauza_col = ft.Column([
        ft.Text("Mauza (auto-filled)", size=12, weight=ft.FontWeight.W_500),
        khewat_mauza_scope,
    ], spacing=4)
    khewat_save_button = ft.OutlinedButton(
        "Save current schedule",
        disabled=locked,
        tooltip=(
            "Register the application to save schedule rows." if locked else None
        ),
    )
    khewat_load_button = ft.OutlinedButton("Load from khewat no.")
    khewat_view_button = ft.OutlinedButton("View all khewats")
    khewat_duplicates_button = ft.OutlinedButton(
        "Find duplicate rows",
        tooltip="Find and remove rows stored twice in one khewat",
    )
    khewat_naqsha_button = ft.OutlinedButton(
        "Load from Naqsha", tooltip="Load land data saved in the Naqsha module",
    )
    khewat_pick = ft.Dropdown(
        label="Schedule rows under this khewat", expand=True, options=[],
        visible=False, menu_height=180,
    )
    khewat_status = ft.Text("", size=11, color="#64748B")
    khewat_section = make_collapsible_card("Khewat schedule lookup", [
        ft.Text(
            "Save the currently searched schedule (location fields + the "
            "selected DC and FBR rates; urban stores the FBR too) under a "
            "khewat number. Loading fills every field again; when several "
            "schedule rows share a khewat no, pick the row to use. Khewats "
            "saved on the DC / FBR rates tab are offered here as well.",
            size=12, color="#64748B",
        ),
        # Fields and actions are separate responsive bands: the two inputs
        # fill their row, and the five buttons then form a predictable
        # toolbar instead of wrapping underneath the text boxes.
        ft.ResponsiveRow([
            ft.Container(khewat_no_field, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(khewat_mauza_col, col={"xs": 12, "sm": 6, "md": 8}),
        ], run_spacing=8),
        ft.ResponsiveRow([
            ft.Container(khewat_save_button, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(khewat_load_button, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(khewat_view_button, col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(khewat_duplicates_button, col={"xs": 12, "sm": 6, "md": 6}),
            ft.Container(khewat_naqsha_button, col={"xs": 12, "sm": 6, "md": 6}),
        ], spacing=8, run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        khewat_pick,
        khewat_status,
    ], number=1)
    _saved_fbr_rows: dict[str, dict[str, Any]] = {}

    # Khewat schedule lookup handlers (developer request 3).
    def _current_schedule_entry() -> dict[str, Any]:
        """Snapshot the selected schedule ROW for khewat storage.

        The stored details come from the fetched schedule row (the selected
        DC rate row carries the full location snapshot; the individual
        Square/Kila pair comes from the selected location option) — not
        from whatever happens to be typed in the input fields. Only the
        khewat number is asked from the user (developer request
        2026-11-20).
        """
        selected_dc = next((row for row in rate_records["dc"]
                            if str(row["id"]) == dc_rate_choice.value), None)
        selected_fbr = next((row for row in rate_records["fbr"]
                             if str(row["id"]) == fbr_rate_choice.value), None)
        if selected_dc is None:
            raise ValueError(
                "Calculate or select a DC schedule row before saving it to "
                "a khewat — the stored details come from the row itself."
            )
        row = selected_dc
        # A selected individual Square/Kila pair (option key "id:sq:kila")
        # is part of the row's own expansion; trust it when it belongs to
        # this row's location.
        pair_square = pair_kila = None
        selected_key = str(location_match.value or "")
        key_parts = selected_key.split(":")
        if (len(key_parts) == 3
                and key_parts[0] == str(row.get("location_id"))):
            pair_square, pair_kila = key_parts[1], key_parts[2]
        return {
            "land_type": row.get("land_type") or property_profile.value,
            "district": row.get("district"),
            "tehsil": row.get("tehsil"),
            "qanoongoi": row.get("qanoongoi"),
            "mauza": row.get("mauza"),
            "square_no": (pair_square or row.get("square_no")) or None,
            "kila_no": (pair_kila or row.get("kila_no")) or None,
            "locality": row.get("locality"),
            "committee_town": row.get("committee_town"),
            "revenue_circle": row.get("revenue_circle")
            or (selected_fbr or {}).get("revenue_circle"),
            "property_area": row.get("property_area")
            or (selected_fbr or {}).get("property_area"),
            "classification": row.get("classification")
            or effective_classification_value(),
            "dc_rate_id": int(row["id"]),
            "dc_rate_label": _rate_label(row),
            "fbr_rate_id": int(selected_fbr["id"]) if selected_fbr else None,
            "fbr_rate_label": _rate_label(selected_fbr) if selected_fbr else None,
        }

    def effective_classification_value() -> str | None:
        value = classification.value
        return value if value not in (None, "", "none") else None

    def refresh_khewat_mauza_hints() -> None:
        """Offer the available mauzas as type-ahead hints for the khewat field.

        Saved khewat mauzas (rates tab) and schedule mauzas are merged so a
        mauza can be typed or picked without remembering the spelling.
        """
        def fetch():
            saved: list[str] = []
            names: list[str] = []
            try:
                saved = list(list_saved_khewat_mauzas(limit=100))
            except Exception:
                saved = []
            try:
                names = list(list_mauza_names(limit=100))
            except Exception:
                names = []
            return saved, names

        async def load_hints():
            saved, names = await asyncio.to_thread(fetch)
            merged = list(dict.fromkeys(
                [value for value in [*saved, *names] if str(value).strip()]
            ))[:120]
            khewat_mauza_scope.suggestions = [
                ft.AutoCompleteSuggestion(key=value, value=value)
                for value in merged
            ]
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(load_hints)
        else:
            saved, names = fetch()
            khewat_mauza_scope.suggestions = [
                ft.AutoCompleteSuggestion(key=value, value=value)
                for value in dict.fromkeys([*saved, *names])
            ]

    def save_current_to_khewat(_=None, *, allow_duplicate: bool = False):
        if locked:
            _lock_notice()
            return
        number = (khewat_no_field.value or "").strip()
        try:
            entry = _current_schedule_entry()
        except ValueError as exc:
            khewat_status.value = str(exc)
            page.update()
            return
        # Auto-fill the mauza from the currently searched schedule (rural
        # and urban) instead of asking the user to retype it.
        if not (khewat_mauza_scope.value or "").strip():
            khewat_mauza_scope.value = str(entry.get("mauza") or "")
        try:
            result = save_schedule_lookup(number, entry,
                                          allow_duplicate=allow_duplicate)
        except ScheduleLookupError as exc:
            khewat_status.value = str(exc)
            page.update()
            return
        if str(result.get("status")) == "duplicate_in_mauza":
            # The same schedule row already exists under another khewat of
            # this mauza: warn with a dialog before storing anything
            # (developer request 2026-11-20).
            existing = ", ".join(
                f"khewat {item}" for item in result.get("existing_in") or []
            ) or "another khewat of this mauza"

            def save_anyway(_=None):
                page.pop_dialog()
                save_current_to_khewat(allow_duplicate=True)

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Duplicate schedule row"),
                content=ft.Column([
                    ft.Text(
                        f"This schedule row is already stored under "
                        f"{existing}. Nothing was added yet.",
                        size=13,
                    ),
                    ft.Text(
                        f"Save it again under khewat "
                        f"{result.get('khewat_no')} anyway? (Shared squares "
                        "and kilas can legitimately belong to several "
                        "khewats.)",
                        size=12, color="#64748B",
                    ),
                ], tight=True, spacing=8),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                    ft.TextButton("Save anyway", on_click=save_anyway),
                ],
            ))
            page.update()
            return
        stored_number = str(result.get("khewat_no") or number)
        rows = result.get("rows", 0)
        status_text = {
            "saved": (
                f"Schedule saved under khewat {stored_number} "
                f"({rows} row(s) stored)."
            ),
            "updated": (
                f"This schedule row was already saved under khewat "
                f"{stored_number}; its stored rate selection was refreshed "
                f"in place ({rows} row(s) stored)."
            ),
            "duplicate": (
                f"This schedule row is already saved under khewat "
                f"{stored_number} — no duplicate was added ({rows} row(s) "
                "stored). Use View all khewats to edit it."
            ),
        }.get(str(result.get("status")), "Schedule saved.")
        try:
            sync_note = sync_saved_lookup_to_registry(stored_number, entry)
        except Exception as exc:
            sync_note = f"Rates-tab mirror skipped: {exc}"
        if sync_note:
            status_text = f"{status_text} {sync_note}"
        khewat_status.value = status_text
        refresh_khewat_mauza_hints()
        page.update()

    def _apply_saved_lookup(entry: dict[str, Any]) -> None:
        """Fill every field from a stored khewat row and select its rates."""
        property_profile.value = entry.get("land_type") or "rural"
        field_map = {
            "district": district, "tehsil": tehsil, "qanoongoi": qanoongoi,
            "mauza": mauza, "square_no": square_no, "kila_no": kila_no,
            "locality": schedule_location, "committee_town": town,
            "revenue_circle": revenue_circle, "property_area": property_area,
        }
        for key, control in field_map.items():
            value = entry.get(key)
            control.value = str(value) if value not in (None, "") else ""
        switch_property_profile()
        # Select the stored DC rate; fetch it if the candidate pool changed.
        dc_id = entry.get("dc_rate_id")
        if dc_id is not None:
            row = next((r for r in rate_records["dc"]
                        if str(r["id"]) == str(dc_id)), None)
            if row is None:
                fetched = get_dc_rate(int(dc_id))
                if fetched is not None:
                    rate_records["dc"] = [fetched]
                    row = fetched
            if row is not None:
                dc_rate_choice.options = [
                    ft.dropdown.Option(str(row["id"]), _rate_label(row))
                ]
                dc_rate_choice.value = str(row["id"])
        # Same for the stored FBR rate (urban schedules).
        fbr_id = entry.get("fbr_rate_id")
        if fbr_id is not None:
            row = next((r for r in rate_records["fbr"]
                        if str(r["id"]) == str(fbr_id)), None)
            if row is None:
                fetched = get_dc_rate(int(fbr_id))
                if fetched is not None:
                    rate_records["fbr"] = [fetched]
                    row = fetched
            if row is not None:
                unit = row.get("rate_unit") or ""
                fbr_rate_unit.options = [
                    ft.dropdown.Option(unit, RATE_UNITS.get(unit, unit))
                ] if unit else []
                fbr_rate_unit.value = unit or None
                fbr_rate_unit.visible = True
                fbr_rate_choice.options = [
                    ft.dropdown.Option(str(row["id"]), _rate_label(row))
                ]
                fbr_rate_choice.value = str(row["id"])
                fbr_rate_choice.visible = True
        khewat_status.value = (
            "Loaded schedule row: "
            + ", ".join(str(part) for part in (
                entry.get("mauza"), entry.get("square_no"), entry.get("kila_no"),
                entry.get("fbr_rate_id") and "FBR included",
            ) if part)
        )
        page.update()

    def load_from_khewat(_=None):
        """Load a khewat: saved Calculate rows + DC/FBR-rates-tab khewats.

        The khewat belongs to a mauza, so the search can be scoped by
        mauza/district/tehsil (qanoongoi optional); entries from both
        stores are offered in one picker (developer requests 1 and 2).
        """
        number = (khewat_no_field.value or "").strip()
        mauza_scope = (khewat_mauza_scope.value or "").strip() or (
            _text_value(mauza)
        )
        if not mauza_scope and not khewat_mauza_scope.value:
            khewat_mauza_scope.value = mauza_scope
        try:
            entries = list_schedule_lookups(
                number, mauza=mauza_scope,
            )
        except ScheduleLookupError as exc:
            khewat_status.value = str(exc)
            page.update()
            return
        choices: list[tuple[str, str, dict[str, Any]]] = []
        for index, entry in enumerate(entries, start=1):
            label = " · ".join(str(part) for part in (
                f"Row {index}",
                entry.get("district"),
                entry.get("tehsil"),
                entry.get("mauza"),
                f"Square {entry.get('square_no')}" if entry.get("square_no") else None,
                f"Kila {entry.get('kila_no')}" if entry.get("kila_no") else None,
                "FBR" if entry.get("fbr_rate_id") else None,
            ) if part)
            choices.append((f"s:{index}", label, {"kind": "saved", "entry": entry}))
        # Khewats saved on the DC / FBR rates tab share the same job: their
        # mauza context and square/kila references are offered too.
        try:
            rates_khewats = search_khewats(khewat_number=number)
        except Exception as exc:
            rates_khewats = []
            status.value = f"Could not load rates-tab khewats: {exc}"
        for khewat in rates_khewats:
            squares = [square for square in khewat.get("squares") or [] if square]
            kilas = [kila for kila in khewat.get("kilas") or [] if kila]
            base_label = " · ".join(str(part) for part in (
                "Khewat record",
                khewat.get("district"),
                khewat.get("tehsil"),
                khewat.get("qanoongoi"),
                khewat.get("mauza_name"),
            ) if part)
            if squares and kilas:
                pairs = [
                    (square, kila) for square in squares for kila in kilas
                ][:40]
                for square, kila in pairs:
                    choices.append((
                        f"k:{khewat['id']}:{square}:{kila}",
                        f"{base_label} · Square {square} · Kila {kila}",
                        {
                            "kind": "rates_khewat", "record": khewat,
                            "square": square, "kila": kila,
                        },
                    ))
            else:
                choices.append((f"k:{khewat['id']}", base_label,
                                {"kind": "rates_khewat", "record": khewat}))
        if not choices:
            khewat_status.value = (
                f"No schedule rows or khewat records are stored under khewat {number}."
            )
            khewat_pick.options = []
            khewat_pick.visible = False
            page.update()
            return
        if len(choices) == 1:
            _key, _label, payload = choices[0]
            khewat_pick.visible = False
            _apply_khewat_payload(payload)
            return
        khewat_pick.options = [
            ft.dropdown.Option(key, label) for key, label, _payload in choices
        ]
        khewat_pick.value = None
        khewat_pick.visible = True
        _saved_fbr_rows.clear()
        _saved_fbr_rows.update({key: payload for key, _label, payload in choices})
        khewat_status.value = (
            f"{len(choices)} schedule row(s) found for khewat {number}; "
            "pick the row to load."
        )
        page.update()

    def _apply_khewat_payload(payload: dict[str, Any]) -> None:
        if payload.get("kind") == "saved":
            _apply_saved_lookup(payload["entry"])
            return
        # A DC/FBR-rates-tab khewat: fill the mauza context and its
        # square/kila pair, then the normal schedule flow finds the rates.
        record = payload["record"]
        property_profile.value = "rural"
        mauza.value = str(record.get("mauza_name") or "")
        district.value = str(record.get("district") or "")
        tehsil.value = str(record.get("tehsil") or "")
        qanoongoi.value = str(record.get("qanoongoi") or "")
        square = payload.get("square")
        kila = payload.get("kila")
        square_no.value = str(square) if square else ""
        kila_no.value = str(kila) if kila else ""
        switch_property_profile()
        khewat_status.value = (
            "Loaded khewat record: "
            + ", ".join(str(part) for part in (
                record.get("mauza_name"),
                f"Square {square}" if square else None,
                f"Kila {kila}" if kila else None,
            ) if part)
            + ". The matching rates appear below."
        )
        page.update()

    def pick_saved_khewat_row(_=None):
        entry = _saved_fbr_rows.get(str(khewat_pick.value or ""))
        if entry:
            _apply_khewat_payload(entry)

    # View-all dialog (developer request): every saved khewat schedule
    # grouped mauza-wise with row counts and the lowest/highest schedule
    # reference stored in each khewat, plus edit/delete per row.
    def _describe_saved_row(record: dict[str, Any]) -> str:
        parts = [row_reference_label(record)]
        if record.get("land_type"):
            parts.append(str(record["land_type"]))
        if record.get("fbr_rate_id"):
            parts.append("FBR")
        saved_at = str(record.get("saved_at") or "")
        if saved_at:
            parts.append("saved " + saved_at[:10])
        return " · ".join(str(part) for part in parts if part)

    def _registry_note_for(mauza: str, khewat_no: str) -> str:
        """One-line summary of the matching rates-tab khewat record(s)."""
        try:
            records = search_khewats(mauza=mauza) if mauza.strip() else []
        except Exception:
            return ""
        matches = [
            record for record in records
            if str(record.get("khewat_number") or "").strip().casefold()
            == khewat_no.strip().casefold()
        ]
        if not matches:
            return ""
        squares = sum(len(record.get("squares") or []) for record in matches)
        kilas = sum(len(record.get("kilas") or []) for record in matches)
        years = ", ".join(
            str(record.get("rhz_year")) for record in matches if record.get("rhz_year")
        )
        detail = f"{squares} square(s) / {kilas} kila(s)"
        if years:
            detail = f"{detail} · RHZ {years}"
        return f"Rates tab: {len(matches)} khewat record(s) · {detail}"

    def _saved_row_line(record: dict[str, Any]) -> ft.Control:
        fingerprint = row_fingerprint(record)
        return ft.Row([
            ft.Text(_describe_saved_row(record), size=12, expand=True),
            ft.TextButton(
                "Load schedule", on_click=lambda _, r=record: load_saved_row(r),
            ),
            ft.TextButton("Edit", on_click=lambda _, r=record: edit_saved_row(r)),
            ft.TextButton(
                "Delete",
                on_click=lambda _, r=record, f=fingerprint: confirm_delete_row(r, f),
            ),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def load_saved_row(record: dict[str, Any]):
        """Load a saved row straight from the view-all dialog into the form."""
        page.pop_dialog()
        khewat_no_field.value = str(record.get("khewat_no") or "")
        khewat_mauza_scope.value = str(record.get("mauza") or "")
        _apply_saved_lookup(record)

    # The search values survive dialog re-opens (after edit/delete) so the
    # filtered view stays where the user left it.
    overview_search_state = {"khewat_no": "", "mauza": "", "district": "",
                             "tehsil": "", "qanoongoi": ""}

    def open_khewat_overview(_=None):
        refresh_khewat_mauza_hints()
        try:
            summaries = search_saved_lookups_summary(**overview_search_state)
            all_rows = list_all_schedule_lookups()
        except Exception as exc:
            status.value = f"Could not load the saved khewats: {exc}"
            page.update()
            return
        if not summarize_schedule_lookups():
            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Saved khewat schedules"),
                content=ft.Text(
                    "No khewat schedules are saved yet. Search a schedule on "
                    "this tab and use 'Save current schedule'.",
                    size=13,
                ),
                actions=[ft.TextButton("Close", on_click=lambda _: page.pop_dialog())],
            ))
            return
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for record in all_rows:
            key = (
                str(record.get("mauza") or "").strip().casefold(),
                str(record.get("khewat_no") or "").strip().casefold(),
            )
            groups.setdefault(key, []).append(record)

        def render_results(group_summaries: list[dict[str, Any]]) -> list[ft.Control]:
            blocks: list[ft.Control] = []
            for summary in group_summaries:
                key = (
                    str(summary["mauza"]).strip().casefold(),
                    str(summary["khewat_no"]).strip().casefold(),
                )
                registry_note = _registry_note_for(
                    str(summary["mauza"]), str(summary["khewat_no"]),
                )
                context_parts = [
                    f"{field.title()}: {summary[field]}"
                    for field in ("district", "tehsil", "qanoongoi")
                    if summary.get(field)
                ]
                rows_text = f"{summary['rows']} saved row(s)"
                if summary["rows"] > 1:
                    rows_text += (
                        f" · Lowest: {summary['lowest']} · Highest: {summary['highest']}"
                    )
                header = ft.Column([
                    ft.Text(
                        f"{summary['mauza']} · Khewat {summary['khewat_no']}",
                        size=13, weight=ft.FontWeight.BOLD, color="#1E293B",
                    ),
                    ft.Text(rows_text, size=11, color="#64748B"),
                    *([ft.Text(" · ".join(context_parts), size=11,
                               color="#64748B")] if context_parts else []),
                    *([ft.Text(registry_note, size=11, color="#0F766E")]
                      if registry_note else []),
                ], spacing=2)
                blocks.append(ft.Container(
                    ft.Column(
                        [header, *[ft.Container(
                            _saved_row_line(record), padding=ft.Padding(left=12),
                        ) for record in groups.get(key, [])]],
                        spacing=4,
                    ),
                    padding=10,
                    bgcolor="#FFFFFF",
                    border=ft.Border.all(1, "#E2E8F0"),
                    border_radius=8,
                ))
            if not blocks:
                blocks.append(ft.Text(
                    "No saved khewat matches this search. Adjust the fields "
                    "or press Show all.",
                    size=12, color="#64748B",
                ))
            return blocks

        search_no = ft.TextField(
            label="Khewat no.", value=overview_search_state["khewat_no"], width=140,
        )
        search_mauza = ft.TextField(
            label="Mauza", value=overview_search_state["mauza"], width=150,
        )
        search_district = ft.TextField(
            label="District (optional)", value=overview_search_state["district"],
            width=150,
        )
        search_tehsil = ft.TextField(
            label="Tehsil (optional)", value=overview_search_state["tehsil"],
            width=150,
        )
        search_qanoongoi = ft.TextField(
            label="Qanoongoi (optional)", value=overview_search_state["qanoongoi"],
            width=150,
        )
        search_status = ft.Text("", size=11, color="#64748B")
        search_fields = [search_no, search_mauza, search_district,
                         search_tehsil, search_qanoongoi]
        results_column = ft.Column(
            render_results(summaries), spacing=10,
        )

        def run_search(_=None):
            overview_search_state.update({
                "khewat_no": search_no.value or "",
                "mauza": search_mauza.value or "",
                "district": search_district.value or "",
                "tehsil": search_tehsil.value or "",
                "qanoongoi": search_qanoongoi.value or "",
            })
            try:
                found = search_saved_lookups_summary(**overview_search_state)
            except Exception as exc:
                search_status.value = f"Search failed: {exc}"
                page.update()
                return
            results_column.controls = render_results(found)
            shown = sum(item["rows"] for item in found)
            search_status.value = (
                f"{len(found)} khewat(s) · {shown} saved row(s) match."
                if overview_search_state["khewat_no"].strip()
                or any(
                    overview_search_state[field].strip()
                    for field in ("mauza", "district", "tehsil", "qanoongoi")
                )
                else ""
            )
            page.update()

        def clear_search(_=None):
            for field in search_fields:
                field.value = ""
            overview_search_state.update({key: "" for key in overview_search_state})
            results_column.controls = render_results(
                summarize_schedule_lookups()
            )
            search_status.value = ""
            page.update()

        search_button = ft.OutlinedButton("Search", on_click=run_search)
        show_all_button = ft.TextButton("Show all", on_click=clear_search)
        for field in search_fields:
            field.on_submit = run_search
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Saved khewat schedules (mauza-wise)"),
            content=ft.Column([
                ft.Text(
                    "Search a khewat by number (may be partial) and its "
                    "location; mauza separates khewats that share a number.",
                    size=11, color="#64748B",
                ),
                ft.Row([*search_fields, search_button, show_all_button],
                       wrap=True, spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                search_status,
                results_column,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton("Close", on_click=lambda _: page.pop_dialog())],
        ))

    def edit_saved_row(record: dict[str, Any]):
        if locked:
            _lock_notice()
            return
        page.pop_dialog()
        # Only the identifying fields are editable here; the rest of the
        # stored snapshot (rate selection etc.) is kept untouched.
        editable = {
            key: record.get(key)
            for key in record
            if key not in ("khewat_no", "saved_at", "row_fingerprint")
        }
        number_field = ft.TextField(
            label="Khewat no.", value=str(record.get("khewat_no") or ""), width=160,
        )
        mauza_field = ft.TextField(
            label="Mauza", value=str(record.get("mauza") or ""), width=180,
        )
        square_field = ft.TextField(
            label="Square no.", value=str(record.get("square_no") or ""), width=130,
        )
        kila_field = ft.TextField(
            label="Kila no.", value=str(record.get("kila_no") or ""), width=130,
        )
        locality_field = ft.TextField(
            label="Locality (urban)", value=str(record.get("locality") or ""), width=200,
        )
        error_text = ft.Text("", size=11, color="#B91C1C")

        def do_save(_=None):
            editable.update({
                "khewat_no": number_field.value.strip(),
                "mauza": mauza_field.value.strip(),
                "square_no": square_field.value.strip() or None,
                "kila_no": kila_field.value.strip() or None,
                "locality": locality_field.value.strip() or None,
            })
            try:
                update_schedule_lookup(
                    record.get("khewat_no"), row_fingerprint(record), editable,
                )
            except ScheduleLookupError as exc:
                error_text.value = str(exc)
                page.update()
                return
            page.pop_dialog()
            khewat_status.value = "Saved row updated."
            open_khewat_overview()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Edit saved khewat row"),
            content=ft.Column([
                ft.Row([number_field, mauza_field], wrap=True, spacing=8),
                ft.Row([square_field, kila_field, locality_field],
                       wrap=True, spacing=8),
                ft.Text(
                    "Other stored details (rate selection, classification, "
                    "area context) are kept. Square/Kila belong to rural "
                    "schedules; the locality line belongs to urban ones.",
                    size=11, color="#64748B",
                ),
                error_text,
            ], tight=True, spacing=8),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Save", on_click=do_save),
            ],
        ))

    def confirm_delete_row(record: dict[str, Any], fingerprint: str):
        if locked:
            _lock_notice()
            return

        def do_delete(_=None):
            try:
                deleted = delete_schedule_lookup(
                    record.get("khewat_no"), fingerprint,
                )
                note = ""
                if deleted:
                    note = unsync_deleted_lookup_from_registry(
                        record.get("khewat_no"), record,
                    )
            except ScheduleLookupError as exc:
                page.pop_dialog()
                khewat_status.value = str(exc)
                page.update()
                return
            page.pop_dialog()
            page.pop_dialog()
            khewat_status.value = (
                "Saved row deleted."
                + (f" {note}" if note else "")
            )
            open_khewat_overview()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Delete saved khewat row?"),
            content=ft.Column([
                ft.Text(
                    f"Remove the saved row '{_describe_saved_row(record)}' from "
                    f"khewat {record.get('khewat_no')}?",
                    size=13,
                ),
                ft.Text(
                    "Its Square/Kila reference is also removed from the "
                    "matching rates-tab khewat, unless another saved row of "
                    "the same khewat still uses it.",
                    size=12, color="#64748B",
                ),
            ], tight=True, spacing=8),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Delete", on_click=do_delete),
            ],
        ))

    # Naqsha loader (developer request 4): pick a khewat saved in the
    # Naqsha module and fill the location/square/kila fields from its land
    # data; owner details are filtered out automatically.
    naqsha_search_state = {"khewat_no": "", "mauza": ""}

    def open_naqsha_loader(_=None):
        naqsha_no_field = ft.TextField(
            label="Khewat No.", value=naqsha_search_state["khewat_no"], width=140,
        )
        naqsha_mauza_field = ft.TextField(
            label="Mauza", value=naqsha_search_state["mauza"], width=160,
        )
        naqsha_status = ft.Text("", size=11, color="#64748B")
        naqsha_results = ft.Column(spacing=8)

        def use_naqsha_row(record: dict[str, Any], land_row: dict[str, Any]):
            page.pop_dialog()
            property_profile.value = "rural"
            field_map = {
                "district": district, "tehsil": tehsil, "qanoongoi": qanoongoi,
                "mauza": mauza, "square_no": square_no, "kila_no": kila_no,
            }
            for key, control in field_map.items():
                control.value = str(land_row.get(key) or "")
            khewat_no_field.value = str(record.get("khewat_no") or "")
            khewat_mauza_scope.value = str(record.get("mauza") or "")
            switch_property_profile()
            refresh_khewat_mauza_hints()
            khewat_status.value = (
                f"Loaded from Naqsha: khewat {record['khewat_no']} in "
                f"{record['mauza']}"
                + (f", Square {land_row['square_no']}" if land_row.get("square_no") else "")
                + (f", Kila {land_row['killa_no']}" if land_row.get("killa_no") else "")
                + (f" ({land_row['land_type']})" if land_row.get("land_type") else "")
                + ". The matching rates appear below."
            )
            refresh_rate_matches()
            page.update()

        def render_naqsha_records(records: list[dict[str, Any]]) -> list[ft.Control]:
            blocks: list[ft.Control] = []
            for record in records:
                land_rows = naqsha_land_rows_for_valuation(record)
                blocks.append(ft.Container(
                    ft.Column([
                        ft.Text(
                            f"{record['mauza']} · Khewat {record['khewat_no']}"
                            + (f" · Khatoni {record['khatoni_no']}"
                               if record["khatoni_no"] else ""),
                            size=13, weight=ft.FontWeight.BOLD, color="#1E293B",
                        ),
                        *([ft.Container(
                            ft.TextButton(
                                f"Use Square {row['square_no'] or '—'} · "
                                f"Kila {row['killa_no'] or '—'}"
                                + (f" · {row['land_type']}" if row["land_type"] else "")
                                + (f" · {row['area_text']}" if row["area_text"] else ""),
                                on_click=lambda _, r=record, w=row: use_naqsha_row(r, w),
                            ),
                            padding=ft.Padding(left=12),
                        ) for row in land_rows] or [ft.Text(
                            "This record has no land rows.", size=12,
                            color="#B91C1C",
                        )]),
                    ], spacing=2),
                    padding=10,
                    bgcolor="#FFFFFF",
                    border=ft.Border.all(1, "#E2E8F0"),
                    border_radius=8,
                ))
            if not blocks:
                blocks.append(ft.Text(
                    "No saved Naqsha khewat matches this search.", size=12,
                    color="#64748B",
                ))
            return blocks

        def run_naqsha_search(_=None):
            naqsha_search_state.update({
                "khewat_no": naqsha_no_field.value or "",
                "mauza": naqsha_mauza_field.value or "",
            })

            async def load():
                try:
                    records = await asyncio.to_thread(
                        list_naqsha_records,
                        khewat_no=naqsha_search_state["khewat_no"],
                        mauza=naqsha_search_state["mauza"],
                    )
                except Exception as exc:
                    naqsha_status.value = f"Could not load Naqsha records: {exc}"
                    page.update()
                    return
                naqsha_results.controls = render_naqsha_records(records)
                page.update()

            if hasattr(page, "run_task"):
                page.run_task(load)
            else:
                records = list_naqsha_records(
                    khewat_no=naqsha_search_state["khewat_no"],
                    mauza=naqsha_search_state["mauza"],
                )
                naqsha_results.controls = render_naqsha_records(records)

        naqsha_no_field.on_submit = run_naqsha_search
        naqsha_mauza_field.on_submit = run_naqsha_search
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Load from Naqsha"),
            content=ft.Column([
                ft.Text(
                    "Saved Naqsha khewats (land data only; owner details "
                    "stay in the Naqsha module). Pick a land row to fill "
                    "the fields, then the matching rates appear below.",
                    size=11, color="#64748B",
                ),
                ft.Row([naqsha_no_field, naqsha_mauza_field,
                        ft.OutlinedButton("Search", on_click=run_naqsha_search)],
                       wrap=True, spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                naqsha_status,
                naqsha_results,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton("Close", on_click=lambda _: page.pop_dialog())],
        ))
        run_naqsha_search(None)

    # Duplicate finder (developer request 2026-11-20): find rows stored
    # twice in one khewat and let the user pick which copies to remove.
    def open_duplicate_finder(_=None):
        dup_khewat_field = ft.TextField(
            label="Khewat No.",
            value=str(khewat_no_field.value or ""), width=140,
        )
        dup_mauza_field = ft.TextField(
            label="Mauza (optional)",
            value=str(khewat_mauza_scope.value or ""), width=160,
        )
        dup_status = ft.Text("", size=11, color="#64748B")
        dup_results = ft.Column(spacing=8)
        checked: dict[str, dict[str, Any]] = {}

        def render_groups(groups: list[list[dict[str, Any]]]) -> list[ft.Control]:
            checked.clear()
            blocks: list[ft.Control] = []
            for group_index, group in enumerate(groups):
                rows_controls: list[ft.Control] = []
                for row_index, record in enumerate(group):
                    checkbox = ft.Checkbox(value=False)

                    def on_toggle(e, record=record, checkbox=checkbox):
                        if checkbox.value:
                            checked[str(id(record))] = record
                        else:
                            checked.pop(str(id(record)), None)

                    checkbox.on_change = on_toggle
                    rows_controls.append(ft.Row([
                        checkbox,
                        ft.Text(_describe_saved_row(record), size=12,
                                expand=True),
                    ], vertical_alignment=ft.CrossAxisAlignment.CENTER))
                blocks.append(ft.Container(
                    ft.Column([
                        ft.Text(
                            f"{len(group)} identical copies: "
                            f"{row_reference_label(group[0])}",
                            size=13, weight=ft.FontWeight.BOLD,
                            color="#1E293B",
                        ),
                        *rows_controls,
                    ], spacing=4),
                    padding=10,
                    bgcolor="#FFFFFF",
                    border=ft.Border.all(1, "#E2E8F0"),
                    border_radius=8,
                ))
            if not blocks:
                blocks.append(ft.Text(
                    "No duplicate rows found in this khewat — every stored "
                    "schedule row is unique.", size=12, color="#64748B",
                ))
            return blocks

        def run_dup_search(_=None):
            async def load():
                try:
                    groups = await asyncio.to_thread(
                        find_duplicate_schedule_lookups,
                        dup_khewat_field.value or "",
                        mauza=dup_mauza_field.value or "",
                    )
                except ScheduleLookupError as exc:
                    dup_status.value = str(exc)
                    page.update()
                    return
                except Exception as exc:
                    dup_status.value = f"Could not search duplicates: {exc}"
                    page.update()
                    return
                dup_results.controls = render_groups(groups)
                total = sum(len(group) - 1 for group in groups)
                dup_status.value = (
                    f"{len(groups)} duplicate group(s) found "
                    f"({total} extra row(s))."
                    if groups else ""
                )
                page.update()

            if hasattr(page, "run_task"):
                page.run_task(load)
            else:
                groups = find_duplicate_schedule_lookups(
                    dup_khewat_field.value or "",
                    mauza=dup_mauza_field.value or "",
                )
                dup_results.controls = render_groups(groups)

        def remove_selected(_=None):
            if not checked:
                dup_status.value = "Tick the copies to remove first."
                page.update()
                return
            selected = list(checked.values())

            def do_remove(_=None):
                try:
                    removed = remove_saved_lookup_rows(
                        dup_khewat_field.value or "", selected,
                    )
                except ScheduleLookupError as exc:
                    page.pop_dialog()
                    dup_status.value = str(exc)
                    page.update()
                    return
                page.pop_dialog()
                khewat_status.value = (
                    f"Removed {removed} duplicate row(s) from khewat "
                    f"{dup_khewat_field.value or ''}."
                )
                refresh_khewat_mauza_hints()
                page.update()
                run_dup_search(None)

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text("Remove selected duplicate rows?"),
                content=ft.Text(
                    f"Remove {len(selected)} selected row copy/copies from "
                    f"khewat {dup_khewat_field.value or ''}? The remaining "
                    "copies keep the schedule usable.",
                    size=13,
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                    ft.TextButton("Remove", on_click=do_remove),
                ],
            ))

        dup_khewat_field.on_submit = run_dup_search
        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Find duplicate rows in a khewat"),
            content=ft.Column([
                ft.Text(
                    "Rows with identical schedule details stored twice in "
                    "one khewat (for example saved twice before duplicate "
                    "protection existed). Tick the copies to remove; at "
                    "least one copy of each row should stay.",
                    size=11, color="#64748B",
                ),
                ft.Row([dup_khewat_field, dup_mauza_field,
                        ft.OutlinedButton("Search", on_click=run_dup_search),
                        ft.OutlinedButton("Remove selected",
                                          on_click=remove_selected)],
                       wrap=True, spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                dup_status,
                dup_results,
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton("Close", on_click=lambda _: page.pop_dialog())],
        ))
        run_dup_search(None)

    khewat_save_button.on_click = save_current_to_khewat
    khewat_load_button.on_click = load_from_khewat
    khewat_view_button.on_click = open_khewat_overview
    khewat_duplicates_button.on_click = open_duplicate_finder
    khewat_naqsha_button.on_click = open_naqsha_loader
    khewat_pick.on_select = pick_saved_khewat_row
    khewat_pick.on_change = pick_saved_khewat_row
    refresh_khewat_mauza_hints()
    estimate_form = ft.Column([
        ft.Text("Estimate inputs", size=19, weight=ft.FontWeight.BOLD),
        ft.Text("Choose Rural or Urban, enter schedule-backed location details, then enter the area in K-M-F format. Matching DC and FBR rates are fetched from saved schedules.", size=12, color="#9A3412"),
        ft.Container(
            visible=locked,
            data="valuation_lock_banner",
            bgcolor="#FFFBEB",
            border=ft.Border.all(1, "#FDE68A"),
            border_radius=9,
            padding=12,
            content=ft.Column(
                controls=[
                    ft.Text(
                        "Locked mode",
                        weight=ft.FontWeight.BOLD,
                        color="#9A3412",
                    ),
                    ft.Text(
                        "This copy is not registered. Calculating, searching, "
                        "and the Tax / fee rules tab work normally, but saving, "
                        "exporting, printing, and saved-schedule changes are "
                        "disabled.",
                        size=12,
                        color="#9A3412",
                        selectable=True,
                    ),
                ],
                spacing=4,
                tight=True,
            ),
        ),
        ft.ResponsiveRow([
            ft.Container(task_no, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(waseeka_name_field, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(registry_area_field, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(client, col={"xs": 12, "sm": 6, "md": 3}),
        ], run_spacing=8),
        naming_hint,
        khewat_section,
        make_collapsible_card("Property Profile & Location", [
            # Display-mode radio sits at the top, right after the
            # Rural/Urban choice and a vertical divider (developer
            # request); it stays disabled until a Mauza matches. The
            # combined Square/Kila search box is opt-in via checkbox.
            ft.Row([property_profile, schedule_display_divider, schedule_display,
                    combined_search_toggle],
                   wrap=True, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            schedule_display_warning,
            suggestions_status,
            location_fields_row,
            location_match,
            location_search,
            ft.Row([rate_match_status, location_refresh_button],
                   wrap=True, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], number=2),
        make_collapsible_card("Valuation Rates & Area", [
            ft.ResponsiveRow([
                ft.Container(dc_rate_unit, col={"xs": 12, "md": 4}),
                ft.Container(dc_rate_choice, col={"xs": 12, "md": 8}),
                ft.Container(fbr_rate_unit, col={"xs": 12, "md": 4}),
                ft.Container(fbr_rate_choice, col={"xs": 12, "md": 8}),
                ft.Container(area_value, col={"xs": 12, "md": 4}),
                # Optional written amount drives the under-valuation check
                # (deficient amount) and the written-value fee comparison.
                ft.Container(registry_written_value, col={"xs": 12, "md": 8}),
            ], run_spacing=8),
            ft.ResponsiveRow([
                ft.Container(filer_tax_basis, col={"xs": 12, "md": 7}),
                ft.Container(written_fbr_toggle, col={"xs": 12, "md": 5}),
            ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            # Fetch the cheapest/dearest DC rate for the entered details
            # (including any single field and the classification filter).
            ft.Row([
                ft.Text("Fetch schedule by amount:", size=12, color="#64748B"),
                ft.OutlinedButton("Lowest rate", on_click=fetch_lowest_dc_rate),
                ft.OutlinedButton("Highest rate", on_click=fetch_highest_dc_rate),
            ], wrap=True, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                ft.Text("Fetch schedule by ID:", size=12, color="#64748B"),
                schedule_id_field,
                ft.OutlinedButton("Fetch by ID", on_click=fetch_schedule_by_id),
            ], wrap=True, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], number=3),
        fbr_search_section,
        make_collapsible_card("Buyers & sellers (deed parties)", [
            ft.Text(
                "Add each buyer and seller with their own area share and tax status. "
                "Areas accept 2-5-0, 10k5m, 5m, or 100f (a plain number means kanal). "
                "Tick 'Same as deed area' for a party that owns the whole deed area, "
                "or enter a fraction such as 1/2 or 1/4 of the deed area. "
                "Taxes that depend on filer status are calculated per party on that party's share.",
                size=12, color="#64748B",
            ),
            party_rows_column,
            ft.Row([ft.OutlinedButton("+ Add party", on_click=_add_party)], wrap=True, spacing=8),
        ], number=5),
        advanced_button,
        advanced_inputs,
        custom_field_controls,
        ft.Row([
            ft.Button("Calculate estimate", on_click=calculate),
            ft.OutlinedButton(
                "Save estimate",
                on_click=save_current,
                disabled=locked,
                tooltip=(
                    "Register the application to save estimates."
                    if locked
                    else None
                ),
            ),
            clear_all_button,
        ], wrap=True, spacing=8),
        ft.Row([
            ft.Text("Export current result:", size=12, color="#475569"),
            ft.OutlinedButton("CSV", on_click=current_export_handler("csv"), disabled=locked),
            ft.OutlinedButton("Excel", on_click=current_export_handler("xlsx"), disabled=locked),
            ft.OutlinedButton("PDF", on_click=current_export_handler("pdf"),
                              disabled=locked,
                              tooltip="Save PDF to the default export folder"),
            ft.OutlinedButton("ODS", on_click=current_export_handler("ods"), disabled=locked),
            ft.OutlinedButton("JSON", on_click=current_export_handler("json"), disabled=locked),
            ft.OutlinedButton("Print estimate", on_click=current_print_handler,
                              disabled=locked,
                              tooltip="Print the current calculation with Task no. at the top"),
        ], wrap=True, spacing=6),
        form_error,
        status,
        ft.ResponsiveRow([
            ft.Container(result_card, col=12),
        ]),
        ft.Text("Saved estimate history", size=18, weight=ft.FontWeight.BOLD),
        ft.Text(
            "Filter saved estimates by save date, task number, or waseeka name. "
            "Tick the estimates to include them in a batch report.",
            size=12, color="#64748B",
        ),
        ft.ResponsiveRow([
            ft.Container(history_period, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(history_from, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(history_to, col={"xs": 12, "sm": 6, "md": 2}),
            ft.Container(history_task_filter, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(history_waseeka_filter, col={"xs": 12, "sm": 6, "md": 3}),
        ], run_spacing=8),
        ft.Row([
            ft.Button("Apply history filters", on_click=_apply_history_filters),
            ft.OutlinedButton("Clear filters", on_click=_clear_history_filters),
        ], wrap=True, spacing=8),
        ft.Row([
            ft.OutlinedButton("Select all shown", on_click=_select_all_history),
            ft.OutlinedButton("Clear selection", on_click=_clear_history_selection),
            history_status,
        ], wrap=True, spacing=8),
        history_list,
        ft.Divider(),
        ft.ResponsiveRow([
            ft.Container(report_source, col={"xs": 12, "sm": 6, "md": 3}),
            ft.Container(
                ft.Button("Print batch", on_click=_batch_report_handler("print"),
                          disabled=locked,
                          tooltip="Print all estimates from the chosen source in one job"),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton("Combined PDF", on_click=_batch_report_handler("pdf"),
                                  disabled=locked,
                                  tooltip="Save all chosen estimates in one PDF"),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
            ft.Container(
                ft.OutlinedButton("Individual PDFs (ZIP)", on_click=_batch_report_handler("zip"),
                                  disabled=locked,
                                  tooltip="Save one PDF per estimate inside a ZIP file"),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
        ], run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ft.Row([
            ft.Text("History summary exports:", size=12, color="#475569"),
            ft.OutlinedButton("Export history CSV", on_click=history_export_handler("csv"), disabled=locked),
            ft.OutlinedButton("Export history Excel", on_click=history_export_handler("xlsx"), disabled=locked),
            ft.OutlinedButton("Export history PDF", on_click=history_export_handler("pdf"), disabled=locked),
            ft.OutlinedButton("Export history JSON", on_click=history_export_handler("json"), disabled=locked),
        ], wrap=True, spacing=6),
    ], spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
    history_list.controls.append(ft.Text("Loading estimate history…", color="#64748B"))
    formula_list.controls.append(ft.Text("Loading saved formulas…", color="#64748B"))

    rule_status = ft.Text("", size=12, color="#475569")
    # Keep the viewport collapsed when empty. It grows with the rows up to a
    # scrollable limit so an empty list cannot leave a gray block on the page.
    rules_list = ft.ListView(data="tax_fee_rules", height=1, spacing=8, padding=4, visible=False)
    rules_empty_state = ft.Text("Loading tax and fee rules…", size=12, color="#64748B")

    def refresh_rules(rules=None):
        rules_list.controls.clear()
        try:
            rules = list_tax_fee_rules() if rules is None else rules
            if not rules:
                rules_list.visible = False
                rules_list.height = 1
                rules_empty_state.value = "No tax or fee rules saved yet."
                rules_empty_state.color = "#64748B"
                rules_empty_state.visible = True
                page.update()
                return
            for rule in rules:
                method_value = rule["calculation_method"]
                # Human-readable method name; falls back to the raw value so
                # an old rule saved with an unexpected method still shows up.
                method_label = {
                    "percentage": "Percentage",
                    "fixed_amount": "Fixed amount",
                    "per_unit": "Per unit",
                    "fixed_or_percentage": "Fixed or percentage",
                }.get(method_value, method_value)
                details = f"{rule['jurisdiction']} · {rule['category']} · {method_label} · {rule.get('verification_status', 'unverified').upper()}"
                if method_value == "fixed_amount":
                    amount = _money(rule.get("fixed_amount"), rule.get("currency_code", "PKR"))
                elif method_value == "fixed_or_percentage":
                    # Show both halves of the hybrid rule explicitly so the
                    # list explains the same behaviour the calculation uses.
                    amount = (
                        f"{_money(rule.get('fixed_amount'), rule.get('currency_code', 'PKR'))}"
                        f" if value below {rule.get('percentage_threshold')}, "
                        f"otherwise {rule.get('rate_value')}%"
                    )
                else:
                    amount = f"{rule.get('rate_value')} {rule.get('rate_unit') or '%'}"
                rules_list.controls.append(ft.Container(
                    padding=10, bgcolor="#FFFFFF", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
                    content=ft.Row([
                        ft.Column([ft.Text(rule["name"], weight=ft.FontWeight.BOLD),
                                   ft.Text(details, size=12),
                                   ft.Text(f"{amount} · {rule['effective_from']} to {rule.get('effective_to') or 'open'}", size=12)],
                                  spacing=3, expand=True),
                        ft.TextButton("Remove", on_click=lambda _, record=rule: confirm_remove_rule(record)),
                        ft.TextButton("Edit", on_click=lambda _, record=rule: open_rule_dialog(record)),
                    ]),
                ))
            # One compact row is enough for one rule; larger collections grow
            # to a capped viewport and scroll independently of the page.
            rules_list.height = min(300, max(104, len(rules) * 112))
            rules_list.visible = True
            rules_empty_state.visible = False
        except Exception as exc:
            rules_list.visible = False
            rules_list.height = 1
            rules_empty_state.value = f"Could not load rules: {exc}"
            rules_empty_state.color = "#B91C1C"
            rules_empty_state.visible = True
        page.update()

    def confirm_remove_rule(record: dict[str, Any]) -> None:
        """Ask before deleting one rule; nothing is removed without approval.

        Saved estimates keep their own charge snapshots, so removal affects
        only future calculations.
        """

        def do_remove(_=None):
            try:
                delete_tax_fee_rule(int(record["id"]))
                page.pop_dialog()
                refresh_rules()
                rule_status.value = (
                    f"Removed rule '{record['name']}'. Saved estimates keep "
                    "their recorded charges."
                )
                notification = ft.SnackBar(
                    content=ft.Text("Tax / fee rule removed."), duration=2500
                )
            except TaxRuleError as exc:
                page.pop_dialog()
                rule_status.value = str(exc)
                rule_status.color = "#B91C1C"
            except Exception as exc:
                page.pop_dialog()
                rule_status.value = f"Could not remove rule: {exc}"
                rule_status.color = "#B91C1C"
            page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Remove tax/fee rule?"),
            content=ft.Column([
                ft.Text(
                    f"Remove rule '{record['name']}'? It will stop applying to "
                    "future calculations.",
                    size=13,
                ),
                ft.Text(
                    "Saved estimates are not changed; each one keeps the charge "
                    "snapshot recorded when it was saved.",
                    size=12, color="#64748B",
                ),
            ], tight=True, spacing=8),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.TextButton("Remove", on_click=do_remove),
            ],
        ))

    def open_rule_dialog(existing: dict[str, Any] | None = None):
        existing = existing or {}
        rule_name = ft.TextField(label="Rule name", value=existing.get("name", ""), width=260)
        category = ft.TextField(label="Category", value=existing.get("category", ""), width=220)
        rule_jurisdiction = ft.TextField(label="Jurisdiction", value=existing.get("jurisdiction", "Punjab"), width=220)
        method = ft.Dropdown(label="Calculation method", value=existing.get("calculation_method", "percentage"), width=220, options=[
            ft.dropdown.Option("percentage", "Percentage"),
            ft.dropdown.Option("fixed_amount", "Fixed amount"),
            ft.dropdown.Option("per_unit", "Per unit"),
            ft.dropdown.Option("fixed_or_percentage", "Fixed or percentage"),
        ])
        rate = ft.TextField(label="Rate / percent", value=str(existing.get("rate_value") or ""), width=180)
        fixed = ft.TextField(label="Fixed amount", value=str(existing.get("fixed_amount") or ""), width=180)
        # Hybrid method only: base value below this number takes the fixed
        # amount, otherwise the percentage applies. Never shown for the
        # other methods so it cannot gather a stale value.
        threshold = ft.TextField(
            label="Use fixed below this value (% above)",
            value=str(existing.get("percentage_threshold") or ""), width=200,
        )
        rate_unit_field = ft.TextField(label="Rate unit (required for per-unit)", value=existing.get("rate_unit") or "", width=220)
        minimum = ft.TextField(label="Minimum charge", value=str(existing.get("minimum_amount") or ""), width=180)
        maximum = ft.TextField(label="Maximum charge", value=str(existing.get("maximum_amount") or ""), width=180)
        conditions = ft.TextField(
            label="Eligibility / payer / base JSON", multiline=True,
            value=existing.get("eligibility_conditions_json") or '{"base":"transferred_value","payer":"buyer"}',
            width=560, min_lines=2, max_lines=5,
            hint_text='Percentage bases include property_value, transferred_value, registry_written_value, building_material_value, dc_value, and fbr_value.',
        )
        error = ft.Text("", color="#B91C1C", size=12)

        def update_rule_method(_=None):
            """Keep method-specific fields visible and clear stale values."""
            # Rate applies everywhere except the pure fixed rule; the fixed
            # amount applies to fixed and the hybrid; the threshold only to
            # the hybrid; the unit only to per-unit.
            rate.visible = method.value in ("percentage", "per_unit", "fixed_or_percentage")
            fixed.visible = method.value in ("fixed_amount", "fixed_or_percentage")
            threshold.visible = method.value == "fixed_or_percentage"
            rate_unit_field.visible = method.value == "per_unit"
            # Clear fields that the chosen method ignores so switching
            # method cannot leave a hidden stale value in the saved rule.
            if not rate.visible:
                rate.value = ""
            if not fixed.visible:
                fixed.value = ""
            if not threshold.visible:
                threshold.value = ""
            page.update()

        method.on_select = update_rule_method
        update_rule_method()

        def use_percentage_preset(label: str):
            rule_name.value = label
            category.value = label.casefold().replace(" ", "_")
            method.value = "percentage"
            rate.value = ""
            conditions.value = '{"base":"dc_value","payer":"buyer"}'
            update_rule_method()

        def open_236_case_chooser(section: str):
            """Preset for 236C/236K, which apply different rates by filer case.

            Section 236C applies to the seller (transferor), while Section 236K
            applies to the buyer (purchaser). Each section has its own rate for
            active filers (ATL), in-active cases, and late filers (previous years).
            """
            cases = [
                ("Active filer", "ATL"),
                ("In-active case", "non_ATL"),
                ("Late filer (previous years)", "late_filer"),
            ]
            payer = "seller" if section == "236C" else "buyer"
            filer_key = "seller_filer_status" if section == "236C" else "buyer_filer_status"
            role_label = "seller (transferor)" if section == "236C" else "buyer (purchaser)"

            def choose(case_label, status, _=None):
                rule_name.value = f"{section} ({case_label})"
                category.value = "236c" if section == "236C" else "236k"
                method.value = "percentage"
                rate.value = ""
                # The preset records the preferred FBR base. Since v0.2.43 the
                # calculator applies the selected 236C/236K basis and falls back
                # to DC when no FBR schedule exists, for rural and urban deeds;
                # this saved rule is never rewritten (filer condition retained).
                conditions.value = json.dumps({
                    "base": "fbr_value",
                    "payer": payer,
                    "when": {filer_key: status},
                }, sort_keys=True)
                update_rule_method()
                page.pop_dialog()

            page.show_dialog(ft.AlertDialog(
                modal=True,
                title=ft.Text(f"{section} case rate"),
                content=ft.Column([
                    ft.Text(
                        f"Section {section} applies a different rate in each filer "
                        f"case. For {section}, the tax is payable by the {role_label}.\n"
                        f"Choose the filer case below, then enter the applicable rate "
                        f"from your verified source.",
                        size=12, color="#475569",
                    ),
                    ft.Row([
                        ft.OutlinedButton(
                            label,
                            on_click=lambda _, c=label, s=status: choose(c, s),
                        )
                        for label, status in cases
                    ], wrap=True),
                    ft.Text(
                        "Late filer (previous years) usually needs an "
                        "effective date range covering the earlier years; set "
                        "it after saving via Edit.",
                        size=12, color="#475569",
                    ),
                ], tight=True, spacing=10),
                actions=[ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog())],
            ))

        def use_custom_preset(_=None):
            """Preset for a fee the user names themselves.

            Clears the name so the typed value is always the user's own fee
            name; everything else matches the percentage presets. The name
            field is required by the service, so saving without one is
            caught there.
            """
            rule_name.value = ""
            category.value = "custom_fee"
            method.value = "percentage"
            rate.value = ""
            conditions.value = '{"base":"transferred_value","payer":"buyer"}'
            update_rule_method()

        def use_fixed_preset(_=None):
            rule_name.value = "Service charge"
            category.value = "service_charge"
            method.value = "fixed_amount"
            fixed.value = ""
            conditions.value = '{"payer":"other"}'
            update_rule_method()

        def save(_):
            try:
                values = {
                    "name": rule_name.value, "category": category.value,
                    "jurisdiction": rule_jurisdiction.value,
                    "calculation_method": method.value,
                    "rate_value": (rate.value or "").strip() or None,
                    "fixed_amount": (fixed.value or "").strip() or None,
                    "percentage_threshold": (threshold.value or "").strip() or None,
                    "rate_unit": rate_unit_field.value,
                    # The compact dialog hides schedule metadata. Existing
                    # metadata is preserved on edit; new rules start today
                    # and remain unverified until reviewed elsewhere.
                    "effective_from": existing.get("effective_from") or date.today(),
                    "effective_to": existing.get("effective_to"),
                    "minimum_amount": (minimum.value or "").strip() or None,
                    "maximum_amount": (maximum.value or "").strip() or None,
                    "eligibility_conditions_json": conditions.value,
                    "source_reference": existing.get("source_reference"),
                    "source_date": existing.get("source_date"),
                    "verification_status": existing.get("verification_status") or "unverified",
                    "verified_by": existing.get("verified_by"),
                }
                if existing.get("id"):
                    update_tax_fee_rule(rule_id=existing["id"], **values)
                else:
                    create_tax_fee_rule(**values)
                refresh_rules()
                rule_status.value = "Rule saved. Applicable rules are included in the next deed cost calculation."
                if existing.get("id"):
                    page.pop_dialog()
                else:
                    # Keep Add open for consecutive entries, but reset every
                    # input so the next rule cannot inherit stale values.
                    rule_name.value = ""
                    category.value = ""
                    rule_jurisdiction.value = "Punjab"
                    method.value = "percentage"
                    rate.value = ""
                    fixed.value = ""
                    threshold.value = ""
                    rate_unit_field.value = ""
                    minimum.value = ""
                    maximum.value = ""
                    conditions.value = '{"base":"transferred_value","payer":"buyer"}'
                    update_rule_method()
                notification = ft.SnackBar(
                    content=ft.Text("Tax / fee rule saved successfully."), duration=2500
                )
                if hasattr(page, "show_dialog"):
                    page.show_dialog(notification)
                else:
                    notification.open = True
                    page.snack_bar = notification
                page.update()
            except (TaxRuleError, ValueError, TypeError) as exc:
                error.value = str(exc)
                page.update()
            except Exception as exc:
                # Keep storage/runtime errors inside the dialog so a failed
                # write does not escape the Flet click handler and crash UI.
                error.value = f"Could not save rule: {exc}"
                page.update()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Edit tax/fee rule" if existing.get("id") else "Add tax/fee rule"),
            content=ft.Column([
                ft.Text("Start with a common rule type. Enter the applicable percentage or amount from your verified source. 236C and 236K first ask for the filer case (active, non-active, or late filer) because each case has its own rate.", size=12, color="#475569"),
                ft.Row([
                    ft.OutlinedButton("Stamp fee", on_click=lambda _: use_percentage_preset("Stamp fee")),
                    ft.OutlinedButton("Mutation fee", on_click=lambda _: use_percentage_preset("Mutation fee")),
                    ft.OutlinedButton("Committee fee", on_click=lambda _: use_percentage_preset("Committee fee")),
                    ft.OutlinedButton("236C", on_click=lambda _: open_236_case_chooser("236C")),
                    ft.OutlinedButton("236K", on_click=lambda _: open_236_case_chooser("236K")),
                    ft.OutlinedButton("PLRA fee", on_click=lambda _: use_percentage_preset("PLRA fee")),
                    ft.OutlinedButton("Commission fee", on_click=lambda _: use_percentage_preset("Commission fee")),
                    ft.OutlinedButton("Custom fee", on_click=use_custom_preset),
                    ft.OutlinedButton("Fixed service charge", on_click=use_fixed_preset),
                ], wrap=True),
                ft.ResponsiveRow([
                    ft.Container(rule_name, col={"xs": 12, "md": 4}),
                    ft.Container(category, col={"xs": 12, "md": 4}),
                    ft.Container(rule_jurisdiction, col={"xs": 12, "md": 4}),
                    ft.Container(method, col={"xs": 12, "md": 4}),
                    ft.Container(rate, col={"xs": 12, "md": 4}),
                    ft.Container(fixed, col={"xs": 12, "md": 4}),
                    ft.Container(threshold, col={"xs": 12, "md": 4}),
                    ft.Container(rate_unit_field, col={"xs": 12, "md": 4}),
                    ft.Container(minimum, col={"xs": 12, "md": 4}),
                    ft.Container(maximum, col={"xs": 12, "md": 4}),
                ], run_spacing=8),
                conditions, error,
            ], tight=True, scroll=ft.ScrollMode.AUTO, width=720, height=540, spacing=10),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                *([
                    ft.TextButton(
                        "Remove rule",
                        style=ft.ButtonStyle(color="#B91C1C"),
                        on_click=lambda _, record=existing: [page.pop_dialog(), confirm_remove_rule(record)],
                    )
                ] if existing.get("id") else []),
                ft.Button("Save rule", on_click=save),
            ],
        ))

    rule_page = ft.Column([
        ft.Text("Tax and fee rules", size=20, weight=ft.FontWeight.BOLD),
        ft.Text("Enter rules from their official source. Verification requires a source and reviewer. The calculator reports estimates and missing eligibility inputs.", size=12, color="#9A3412"),
        ft.Row([ft.Button("Add rule", on_click=lambda _: open_rule_dialog()), ft.TextButton("Refresh", on_click=lambda _: refresh_rules()), rule_status], wrap=True),
        rules_list,
        rules_empty_state,
        ft.Divider(),
        ft.Row([
            ft.Text("Custom registry formulas", size=18, weight=ft.FontWeight.BOLD, expand=True),
            ft.OutlinedButton("Add formula", on_click=lambda _: open_formula_dialog()),
            ft.OutlinedButton("Manage custom fields", on_click=open_custom_fields_dialog),
        ]),
        ft.Text("Formula fields are numeric inputs shown on Calculate. Formulas are dated and default to unverified. Example: area * 2.5% + 2000.", size=12, color="#64748B"),
        custom_fields_status,
        formula_list,
    ], expand=True, spacing=10, scroll=ft.ScrollMode.AUTO)

    # Keep existing DC/FBR maintenance available in the same page. Each tab
    # remains an independently built section with its own service callbacks.
    # Keep the schedule tab truly lazy: its first query starts only when the
    # user selects it, so valuation-page navigation has no competing I/O.
    rate_page_loader: dict[str, Any] = {}
    rates_page = _dc_rates_page_module.build_dc_rates_page(
        page,
        defer_initial_load=True,
        on_load_ready=lambda loader: rate_page_loader.update(load=loader),
        locked=locked,
    )
    rates_load_started = False

    def on_valuation_tab_change(event):
        nonlocal rates_load_started
        rates_tab_selected = event.control.selected_index == 2
        valuation_heading.visible = not rates_tab_selected
        valuation_description.visible = not rates_tab_selected
        if on_rates_tab_change is not None:
            on_rates_tab_change(rates_tab_selected)
        if rates_tab_selected and not rates_load_started:
            rates_load_started = True
            loader = rate_page_loader.get("load")
            if loader is not None:
                page.run_task(loader)
    tabs = ft.Tabs(
        content=ft.Column([
            ft.TabBar(tabs=[ft.Tab(label="Calculate"), ft.Tab(label="Tax / fee rules"), ft.Tab(label="DC / FBR rates")]),
            ft.TabBarView(controls=[estimate_form, rule_page, rates_page], expand=True),
        ], spacing=0, expand=True),
        length=3,
        selected_index=0,
        on_change=on_valuation_tab_change,
        expand=True,
    )
    valuation_heading = ft.Text("Property Valuation & Taxes", size=25, weight=ft.FontWeight.BOLD)
    valuation_description = ft.Text(
        "Calculate an explainable estimate, manage configurable charges, and maintain valuation schedules.",
        color="#64748B",
    )
    root = ft.Column([
        valuation_heading,
        valuation_description,
        tabs,
    ], spacing=8, expand=True)

    async def load_initial_data():
        """Fetch page data on worker threads so navigation stays responsive."""
        try:
            loaded_clients, estimates, rules, formulas, custom_fields = await asyncio.gather(
                asyncio.to_thread(list_client_choices),
                asyncio.to_thread(list_estimates, limit=100),
                asyncio.to_thread(list_tax_fee_rules),
                asyncio.to_thread(list_registry_fee_formulas),
                asyncio.to_thread(list_registry_fee_custom_fields),
            )
            clients.extend(loaded_clients)
            client.options = [ft.dropdown.Option("none", "No client linked"), *[
                ft.dropdown.Option(str(item["id"]), item["name"]) for item in clients
            ]]
            refresh_history(estimates)
            refresh_rules(rules)
            refresh_formulas_with_records(formulas)
            render_custom_field_inputs(custom_fields)
            # Preload the tiny rural hierarchy (districts/tehsils/qanoongois/
            # mauzas) so type-ahead suggestions are instant and always
            # available, then populate the schedule-backed square/kila hints.
            try:
                await asyncio.to_thread(preload_location_dimensions)
            except Exception as exc:
                status.value = f"Could not preload location lists: {exc}"
            refresh_location_hints()
            refresh_rate_matches()
            page.update()
        except Exception as exc:
            status.value = f"Could not load valuation data: {exc}"
            page.update()

    def refresh_formulas_with_records(formulas):
        """Render the already fetched formula rows without another DB read."""
        formula_list.controls.clear()
        if not formulas:
            formula_list.controls.append(ft.Text("No registry fee formulas saved.", color="#64748B"))
        for formula in formulas:
            formula_list.controls.append(ft.Row([
                ft.Column([
                    ft.Text(f"{formula['name']} · {formula['category']}", weight=ft.FontWeight.BOLD),
                    ft.Text(f"{formula['formula_expression']} · {formula['verification_status']}", size=12),
                ], expand=True, spacing=2),
                ft.TextButton("Remove", on_click=lambda _, row=formula: confirm_remove_formula(row)),
                ft.TextButton("Edit", on_click=lambda _, row=formula: open_formula_dialog(row)),
            ]))

    if hasattr(page, "run_task"):
        page.run_task(load_initial_data)
    return root
