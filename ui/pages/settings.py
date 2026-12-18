"""Application settings pages.

The settings page is organised into collapsible categories (Flet
``ExpansionTile``): Database, Files, Automatic backups, Logs, FBR Clients
(copy fields and ATL PSID archive), Rate-card appearance, Rate-card content,
Valuation reports, and Naqsha preview defaults. Values are persisted
through ``services.settings_service`` and, for the database choice,
``core.database_config``.

v0.2.27: the backup category opens the backup folder and shows the real
last-backup age; the logs category configures the file/crash logger.
v0.2.29: the valuation-estimate category can require any combination of task
number, waseeka name, registry area, and client instead of assuming a client
link is mandatory.
v0.2.30: the warning category configures the app-wide missing-data/setup
banner, its checks, and suppressed warning codes. v0.2.31 fixes the previous
hard-coded copy buttons (CNIC/address/password only) by adding a category for
all built-in FBR Client fields, including the requested email and phone.
v0.2.32 adds the ATL PSID expiry/archive category with a separate archive DB
and PDF folder, never altering existing client records. v0.2.53 adds the
Naqsha preview-defaults category (totals/share units, share sources, unit
labels, clear behavior, and rounding) backed by additive ``app_settings`` keys.
v0.2.57 adds the FBR Clients date-format and email-generator category.

It also exposes the database-connection editor (``build_database_section``):
the user can point the running application at SQLite, PostgreSQL,
MySQL/MariaDB, Microsoft SQL Server, or a custom SQLAlchemy URL. The choice
is stored in ``data/database.json`` (outside the database) through
``core.database_config``; a successful "Save & connect" swaps the live engine
without restarting the app.
"""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from time import monotonic as _monotonic
from typing import Any

import flet as ft

from core import build_profile, database_config
from core.config import APP_VERSION
# Imported as a module (not ``from ... import engine``) so the live engine is
# looked up at save time: ``reconfigure_database`` reassigns the module's
# ``engine`` global after a successful switch to another database.
from core import database as core_database
from core.database import initialize_database, reconfigure_database
from core.database_copy import DatabaseCopyError, copy_sqlite_database
from services.backup_service import (
    BackupServiceError,
    backup_status as describe_backup_status,
    create_backup_now,
    get_backup_settings,
    list_backups,
    open_backup_folder,
    restore_backup,
    save_backup_settings,
)
from services.client_format_service import (
    ClientFormatError,
    format_client_date,
    generate_client_email,
)
from services import logging_service, registration_service, setup_warning_service
from services.atl_psid_archive_service import (
    AtlArchiveError,
    archive_summary,
    open_archive_folder,
)
from services.atl_psid_service import run_cleanup
from services.naqsha_service import (
    AREA_UNIT_LABELS,
    AREA_UNITS,
    DEFAULT_NAQSHA_ROUNDING,
    DENOMINATOR_SOURCE_LABELS,
    NAQSHA_DIRECTION_LABELS,
    NAQSHA_DIRECTIONS,
    NUMERATOR_SOURCE_LABELS,
    PRECISION_MODE_LABELS,
    ROUNDING_COLUMNS,
    ROUNDING_METHOD_LABELS,
    ROUNDING_SCOPE_LABELS,
    NaqshaError,
    format_naqsha_header_rows,
    get_naqsha_header_templates,
    get_naqsha_preview_defaults,
    get_rounding_options,
    normalize_naqsha_header_templates,
    normalize_naqsha_preview_defaults,
    normalize_rounding_options,
    parse_naqsha_header_rows,
    reset_naqsha_header_templates,
    reset_naqsha_preview_defaults,
    save_rounding_options,
    set_naqsha_header_templates,
    set_naqsha_preview_defaults,
)
from services.settings_service import (
    CARD_BODY_FIELD_LABELS,
    CARD_COLOR_FIELDS,
    CARD_COLOR_LABELS,
    CARD_HEADING_FIELDS,
    CLIENT_COPY_FIELD_LABELS,
    CLIENT_DATE_FORMAT_PRESETS,
    CLIENT_EMAIL_PLACEHOLDERS,
    CLIENT_EMAIL_PROVIDERS,
    DEFAULT_CARD_APPEARANCE,
    DEFAULT_ESTIMATE_NAMING,
    DEFAULT_VALUATION_REPORT_OPTIONS,
    DEFAULT_VALUATION_TABLE_TEMPLATE,
    ESTIMATE_NAME_PRESETS,
    ESTIMATE_REQUIRED_IDENTITY_FIELDS,
    FORMULA_FIELDS,
    SETUP_WARNING_CHECK_LABELS,
    REPORT_CHARGE_COLUMN_LABELS,
    REPORT_COMPARISON_COLUMN_LABELS,
    REPORT_SECTION_LABELS,
    SettingsError,
    VALUATION_TABLE_TEMPLATES,
    format_card_body_lines,
    format_card_heading,
    format_estimate_template,
    get_atl_psid_archive_settings,
    get_card_appearance,
    get_card_fields,
    get_client_copy_fields,
    get_client_format_settings,
    get_default_file_location,
    get_estimate_naming,
    get_setup_warning_settings,
    get_valuation_report_options,
    get_valuation_table_template,
    normalize_card_appearance,
    normalize_card_fields,
    normalize_valuation_report_options,
    reset_atl_psid_archive_settings,
    reset_card_appearance,
    reset_card_fields,
    reset_client_copy_fields,
    reset_client_format_settings,
    reset_estimate_naming,
    reset_setup_warning_settings,
    reset_valuation_report_options,
    reset_valuation_table_template,
    set_atl_psid_archive_settings,
    set_card_appearance,
    set_card_fields,
    set_client_copy_fields,
    set_client_format_settings,
    set_default_file_location,
    set_estimate_naming,
    set_setup_warning_settings,
    set_valuation_report_options,
    set_valuation_table_template,
)


#: Used by the live previews; the rate keys give the formula editor a
#: realistic per-marla value to compute from.
_PREVIEW_RECORD = {
    "schedule_type": "dc",
    "location_name": "Sample Mauza",
    "classification": "Residential",
    "property_type": "Residential",
    "district": "Lahore",
    "tehsil": "Model Town",
    "mauza": "Sample Mauza",
    "land_type": "urban",
    "published_year": 2025,
    "rate_value": "12500.25",
    "rate_unit": "per_marla",
    "serial_no": "45",
    "hadbast_number": "123",
}


def _placeholder_help() -> ft.Text:
    placeholders = ", ".join(
        f"{{{name}}}" for name in sorted(CARD_HEADING_FIELDS)
    )
    return ft.Text(
        f"Available placeholders: {placeholders}",
        size=11,
        color="#64748B",
        selectable=True,
    )


def _category_tile(
    title: str,
    summary: str,
    content: ft.Control,
    *,
    expanded: bool = False,
) -> ft.Control:
    """Wrap one settings category in a collapsible white tile.

    Categories use Flet's :class:`ft.ExpansionTile`: a collapsed tile shows
    only the title and one-line summary, keeping the page short, and the
    category's controls appear only while it is expanded. The white card
    styling (rounded corners, hairline border) matches the rest of the app
    so one settings page looks consistent.

    Args:
        title: short category name shown in the tile header.
        summary: one-line explanation shown under the title when collapsed.
        content: the section's controls (usually a tight ``ft.Column``).
        expanded: initial state; used to open the most-used category.
    """
    return ft.Container(
        bgcolor="#FFFFFF",
        border=ft.Border.all(1, "#E2E8F0"),
        border_radius=12,
        content=ft.ExpansionTile(
            title=ft.Text(
                title, size=16, weight=ft.FontWeight.BOLD, color="#172033"
            ),
            subtitle=ft.Text(summary, size=12, color="#64748B"),
            controls=[content],
            expanded=expanded,
            # Padding around the clickable header and, once expanded, the
            # section body. Horizontal alignment START keeps inner controls
            # anchored to the left instead of Flet's default centering.
            tile_padding=ft.Padding(left=16, right=16, top=6, bottom=10),
            controls_padding=10,
            expanded_cross_axis_alignment=ft.CrossAxisAlignment.START,
            bgcolor="#FFFFFF",
            collapsed_bgcolor="#FFFFFF",
            icon_color="#334155",
            collapsed_icon_color="#334155",
        ),
    )


def build_database_section(page: ft.Page, file_picker: ft.FilePicker) -> ft.Column:
    """Build the database-connection editor controls.

    Returns the section body as a plain :class:`ft.Column`; the caller wraps
    it in a collapsible category tile (see :func:`_category_tile`).

    The section lets the user choose a backend and its connection details,
    verify them with "Test connection", and then apply them live with
    "Save & connect". Details:

    * Options are persisted by :func:`core.database_config.save_options` into
      ``data/database.json`` — deliberately outside the database itself,
      because the file decides *which* database to open.
    * An empty password field keeps the previously saved (encrypted)
      password, so editing other fields cannot silently drop it.
    * **Opt-in data copy (SQLite only):** when the "Copy current application
      data" checkbox is ticked, the currently connected SQLite database is
      snapshotted to the chosen file *before* the switch (see
      :mod:`core.database_copy`). That file's previous content, if any, is
      replaced. Unticked, nothing is copied and the new database starts
      empty.
    * "Save & connect" tests first, saves only on success, swaps the live
      engine via :func:`core.database.reconfigure_database`, and creates the
      application tables in an empty database via
      :func:`core.database.initialize_database`.
    * A failed copy blocks the switch: the previous database stays connected
      and the saved configuration is untouched.
    """
    saved_options = database_config.load_options()

    backend_dropdown = ft.Dropdown(
        label="Database type",
        value=saved_options["backend"],
        options=[
            ft.dropdown.Option(
                key, text=database_config.backend_label(key)
            )
            for key in database_config.backend_keys()
        ],
    )
    db_status = ft.Text("", size=12, color="#475569", selectable=True)

    # One editor control per stored option. The password field starts empty
    # on purpose: stored passwords are encrypted on disk and are never shown.
    # Width comes from the responsive grid rows below, so the fields fill
    # their cells instead of leaving a gap or overflowing on narrow windows.
    db_fields: dict[str, ft.TextField] = {
        "host": ft.TextField(
            label="Server host", value=saved_options["host"]
        ),
        "port": ft.TextField(
            label="Port (optional)", value=saved_options["port"]
        ),
        "database": ft.TextField(
            label="Database name", value=saved_options["database"]
        ),
        "user": ft.TextField(
            label="User", value=saved_options["user"]
        ),
        "password": ft.TextField(
            label="Password (leave empty to keep the saved one)",
            value="",
            password=True,
            can_reveal_password=True,
        ),
        "driver": ft.TextField(
            label="Driver (leave empty to auto-select)",
            value=saved_options["driver"],
        ),
        "url": ft.TextField(
            label="SQLAlchemy URL",
            value=saved_options["url"],
            hint_text="postgresql+psycopg2://user:pass@host:5432/landoffice",
        ),
    }
    # Separate from the field dict: clearing is an explicit user decision, so
    # an untouched password never accidentally disappears from the config.
    clear_password_checkbox = ft.Checkbox(
        label="Clear the saved password",
        value=False,
    )
    # Opt-in whole-file copy for SQLite switches. Unticked (the default) the
    # new database starts empty; ticked, the currently connected SQLite file
    # is snapshotted into the chosen file before the app switches to it.
    copy_data_checkbox = ft.Checkbox(
        label="Copy current application data to this SQLite file",
        value=False,
    )
    path_field = ft.TextField(
        label="SQLite database file",
        value=saved_options["path"],
    )
    odbc_driver_field = ft.TextField(
        label="ODBC driver (for example: ODBC Driver 17 for SQL Server)",
    )

    async def browse_database_file(_=None):
        """Fill the SQLite path field from the native file picker.

        ``save_file`` is used because a new database file may not exist yet;
        if the user picks an existing name it is confirmed through the
        ``Test connection`` button before anything is saved.
        """
        if file_picker is None:
            return
        try:
            picked = await file_picker.save_file(
                dialog_title="Choose or name the SQLite database file",
                file_name="land_office.sqlite3",
                initial_directory=path_field.value or None,
            )
        except Exception as exc:
            db_status.value = f"Could not open the file picker: {exc}"
            db_status.color = "#B91C1C"
            page.update()
            return
        if picked:
            path_field.value = picked
            db_status.value = (
                "Database file chosen. Use Test connection or Save & "
                "connect to apply it."
            )
            db_status.color = "#475569"
            page.update()

    def collect_options() -> dict:
        """Gather the edited fields on top of the currently saved options.

        Starting from the saved options preserves anything the editor does
        not show (most importantly the encrypted password) and keeps the
        request self-contained for validation, testing, saving, and
        connecting.
        """
        options = dict(database_config.load_options())
        options["backend"] = backend_dropdown.value
        for field_name, field in db_fields.items():
            # The password is special-cased below: putting the empty field
            # value here would wipe the saved encrypted token.
            if field_name == "password":
                continue
            options[field_name] = field.value or ""
        if db_fields["password"].value:
            options["password"] = db_fields["password"].value
        options["path"] = path_field.value or ""
        options["odbc_driver"] = odbc_driver_field.value or ""
        # The explicit checkbox is the only way to clear a saved password;
        # a field left empty always keeps the previously stored token.
        if clear_password_checkbox.value:
            options["password"] = ""
        return options

    def sync_backend_visibility(_=None) -> None:
        """Show only the detail fields the selected backend actually uses."""
        backend = backend_dropdown.value
        path_row.visible = backend == "sqlite"
        sqlite_hint.visible = backend == "sqlite"
        # Only whole-file SQLite switches can copy data; server databases
        # start empty and the checkbox would be a misleading promise.
        copy_data_checkbox.visible = backend == "sqlite"
        copy_hint.visible = backend == "sqlite"
        url_row.visible = backend == "custom"
        server_fields.visible = backend in ("postgres", "mysql", "mssql")
        driver_row.visible = backend in ("postgres", "mysql", "mssql")
        odbc_row.visible = backend == "mssql"
        db_status.value = ""
        page.update()

    async def test_connection_click(_=None) -> None:
        """Run a connection attempt with the edited options and report."""
        db_status.value = "Testing connection…"
        db_status.color = "#475569"
        page.update()
        try:
            ok, message = await asyncio.to_thread(
                database_config.test_connection, collect_options()
            )
        except Exception as exc:  # defensive: message must always surface
            ok, message = False, f"Test failed unexpectedly: {exc}"
        db_status.value = message
        db_status.color = "#15803D" if ok else "#B91C1C"
        page.update()

    async def save_and_connect_click(_=None) -> None:
        """Validate, optionally copy data, save, and switch the database."""
        options = collect_options()
        db_status.value = "Validating and connecting…"
        db_status.color = "#475569"
        page.update()
        # Tick the checkbox (SQLite only) and the currently connected SQLite
        # database is snapshotted into the chosen file before the switch.
        copy_requested = (
            options["backend"] == "sqlite" and copy_data_checkbox.value
        )
        try:
            # Validation first so obviously incomplete data never reaches a
            # connect attempt or the saved configuration file.
            database_config.normalize_options(options)
            if copy_requested:
                db_status.value = "Copying current data to the new file…"
                page.update()
                await asyncio.to_thread(
                    copy_sqlite_database, core_database.engine, options["path"]
                )
            ok, message = await asyncio.to_thread(
                database_config.test_connection, options
            )
            if not ok:
                raise database_config.DatabaseConfigError(message)
            await asyncio.to_thread(database_config.save_options, options)
            url = await asyncio.to_thread(database_config.build_url, options)
            await asyncio.to_thread(reconfigure_database, url)
            # Create any application tables missing from an empty database.
            await asyncio.to_thread(initialize_database)
        except DatabaseCopyError as exc:
            db_status.value = f"Data was not copied: {exc}"
            db_status.color = "#B91C1C"
        except database_config.DatabaseConfigError as exc:
            db_status.value = f"Not connected: {exc}"
            db_status.color = "#B91C1C"
        except Exception as exc:
            db_status.value = f"Could not switch to the new database: {exc}"
            db_status.color = "#B91C1C"
        else:
            if copy_requested:
                db_status.value = (
                    f"Connected to {database_config.backend_label(options['backend'])}. "
                    "The data from the previous database was copied into "
                    "this file before the switch."
                )
            else:
                db_status.value = (
                    f"Connected to {database_config.backend_label(options['backend'])}. "
                    "The previous database was not changed and no data was "
                    "copied between databases."
                )
            db_status.color = "#15803D"
        page.update()

    backend_dropdown.on_change = sync_backend_visibility

    #: Hint shown only for SQLite; the app ships with a SQLite database file.
    sqlite_hint = ft.Text(
        "The bundled SQLite database is data/land_office.sqlite3. Choosing "
        "another file switches to an empty database (tables are created "
        "automatically); the existing one stays unchanged.",
        size=11,
        color="#64748B",
        selectable=True,
    )
    path_row = ft.ResponsiveRow(
        [
            ft.Container(path_field, col={"xs": 12, "md": 9}),
            ft.Container(
                ft.OutlinedButton("Browse file", on_click=browse_database_file),
                col={"xs": 12, "sm": 6, "md": 3},
            ),
        ],
        run_spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    url_row = ft.ResponsiveRow(
        [ft.Container(db_fields["url"], col={"xs": 12, "md": 12})],
        run_spacing=8,
    )
    server_fields = ft.ResponsiveRow(
        [
            ft.Container(db_fields["host"], col={"xs": 12, "sm": 6, "md": 5}),
            ft.Container(db_fields["port"], col={"xs": 6, "sm": 3, "md": 2}),
            ft.Container(db_fields["database"],
                         col={"xs": 12, "sm": 6, "md": 5}),
        ],
        run_spacing=8,
    )
    credentials_row = ft.ResponsiveRow(
        [
            ft.Container(db_fields["user"], col={"xs": 12, "sm": 6, "md": 4}),
            ft.Container(db_fields["password"],
                         col={"xs": 12, "sm": 6, "md": 5}),
            ft.Container(clear_password_checkbox,
                         col={"xs": 12, "sm": 12, "md": 3}),
        ],
        run_spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    driver_row = ft.ResponsiveRow(
        [ft.Container(db_fields["driver"], col={"xs": 12, "md": 12})],
        run_spacing=8,
    )
    odbc_row = ft.ResponsiveRow(
        [ft.Container(odbc_driver_field, col={"xs": 12, "md": 12})],
        run_spacing=8,
    )
    # Explains exactly what the copy checkbox does and warns that a chosen
    # file's previous content is replaced. Visible only for SQLite together
    # with the checkbox itself.
    copy_hint = ft.Text(
        "Ticked: the currently connected SQLite database is fully copied "
        "into the chosen file before the switch; anything already in that "
        "file is replaced. Unticked: the new file starts empty.",
        size=11,
        color="#92400E",
        selectable=True,
    )

    card = ft.Column(
        controls=[
            ft.Text(
                "Choose which database the application uses. SQLite "
                "works out of the box; other servers need their Python "
                "driver installed (pip install psycopg2-binary, pymysql, "
                "or pyodbc). The choice is saved in data/database.json "
                "and works the same on Windows, macOS, and Linux.",
                size=12,
                color="#64748B",
            ),
            backend_dropdown,
            path_row,
            sqlite_hint,
            copy_data_checkbox,
            copy_hint,
            url_row,
            server_fields,
            credentials_row,
            driver_row,
            odbc_row,
            ft.Text(
                "By default the new database starts empty (tables are "
                "created automatically). For SQLite you can choose to copy "
                "the current data with the checkbox above; server "
                "databases always start empty.",
                size=11,
                color="#92400E",
                selectable=True,
            ),
            ft.Row(
                controls=[
                    ft.Button("Save & connect", on_click=save_and_connect_click),
                    ft.OutlinedButton(
                        "Test connection", on_click=test_connection_click
                    ),
                ],
                spacing=8,
                wrap=True,
            ),
            db_status,
        ],
        spacing=10,
        tight=True,
    )
    sync_backend_visibility(None)
    return card


def _adopted_file_picker(page: ft.Page) -> ft.FilePicker:
    """Return the page's shared FilePicker, creating one when absent.

    Every settings section that opens the native folder picker reuses the
    same control, because Flet registers one picker per service instance.
    """
    file_picker = ft.FilePicker()
    existing_picker = next(
        (service for service in page.services if isinstance(service, ft.FilePicker)),
        None,
    )
    if existing_picker is None:
        page.services.append(file_picker)
        return file_picker
    return existing_picker


def _atl_days_value(field: ft.TextField, label: str) -> int:
    """Convert an optional day-count field; blank means zero (disabled)."""
    raw = str(field.value or "").strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError as exc:
        raise SettingsError(f"{label} must be a whole number of days.") from exc
    if value < 0:
        raise SettingsError(f"{label} cannot be negative.")
    return value


def build_atl_psid_archive_section(page: ft.Page) -> ft.Column:
    """Build the ATL PSID expiry and archive controls."""
    saved = get_atl_psid_archive_settings()
    enabled_checkbox = ft.Checkbox(
        label="Enable automatic daily cleanup",
        value=bool(saved["enabled"]),
        data="atl_archive_enabled",
    )
    default_expiry_field = ft.TextField(
        label="Default expiry age in days (0 = only per-record dates)",
        keyboard_type=ft.KeyboardType.NUMBER,
        value=str(saved["default_expiry_days"]),
        data="atl_archive_default_days",
    )
    retention_field = ft.TextField(
        label="Keep archived PDFs for days (0 = forever)",
        keyboard_type=ft.KeyboardType.NUMBER,
        value=str(saved["retention_days"]),
        data="atl_archive_retention_days",
    )
    status = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="atl_archive_status",
    )
    summary = ft.Text("", size=12, color="#475569", data="atl_archive_summary")

    def refresh_summary() -> None:
        try:
            count = archive_summary()["rows"]
        except Exception as exc:
            summary.value = f"Archive status unavailable: {exc}"
            summary.color = "#B91C1C"
        else:
            summary.value = (
                f"Archive: {count} PSID record(s) in "
                "data/atl_archive/atl_archive.sqlite3"
            )
            summary.color = "#475569"

    def apply_values(values: dict[str, Any]) -> None:
        enabled_checkbox.value = bool(values["enabled"])
        default_expiry_field.value = str(values["default_expiry_days"])
        retention_field.value = str(values["retention_days"])

    def save_settings(_=None) -> None:
        try:
            stored = set_atl_psid_archive_settings({
                "enabled": bool(enabled_checkbox.value),
                "default_expiry_days": _atl_days_value(
                    default_expiry_field, "Default expiry age"
                ),
                "retention_days": _atl_days_value(
                    retention_field, "Archive retention"
                ),
            })
        except (SettingsError, ValueError) as exc:
            status.value = str(exc)
            status.color = "#B91C1C"
        else:
            apply_values(stored)
            status.value = (
                "ATL PSID archive settings saved. Automatic cleanup is "
                + "enabled." if stored["enabled"] else
                "ATL PSID archive settings saved. Automatic cleanup is off."
            )
            status.color = "#15803D"
        page.update()

    def reset_settings(_=None) -> None:
        apply_values(reset_atl_psid_archive_settings())
        status.value = (
            "ATL PSID archive settings reset: automatic cleanup off, no "
            "default expiry, and archived PDFs kept forever."
        )
        status.color = "#15803D"
        page.update()

    def open_folder(_=None) -> None:
        try:
            path = open_archive_folder()
        except AtlArchiveError as exc:
            status.value = str(exc)
            status.color = "#B91C1C"
        else:
            status.value = f"Archive folder opened: {path}"
            status.color = "#15803D"
        page.update()

    def run_now(_=None) -> None:
        try:
            result = run_cleanup(force=True)
        except Exception as exc:
            status.value = f"Cleanup failed: {exc}"
            status.color = "#B91C1C"
        else:
            warnings = result.get("warnings") or []
            status.value = (
                f"Cleanup finished: {result.get('archived', 0)} PDF(s) archived; "
                f"{result.get('purged_rows', 0)} archive row(s) and "
                f"{result.get('purged_pdfs', 0)} archived PDF(s) permanently "
                "deleted."
            )
            if warnings:
                status.value += " " + " | ".join(str(item) for item in warnings[:3])
                status.color = "#B45309"
            else:
                status.color = "#15803D"
        refresh_summary()
        page.update()

    refresh_summary()
    return ft.Column(
        controls=[
            ft.Text(
                "Choose when expired ATL challans are archived. A per-record "
                "expiry date wins; otherwise the default age applies. Manual "
                "Delete on a client card remains immediate and is not archived.",
                size=12, color="#64748B",
            ),
            enabled_checkbox,
            ft.ResponsiveRow(
                [
                    ft.Container(default_expiry_field,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(retention_field,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            ft.Text(
                "Linked PDFs are copied into the archive when they expire but "
                "the original file outside the app is never deleted. The "
                "archive database and folder are not part of normal SQLite "
                "backups; 0 means the rule is off or files are kept forever.",
                size=11, color="#64748B", selectable=True,
            ),
            summary,
            ft.Row(
                controls=[
                    ft.Button("Save archive settings", on_click=save_settings),
                    ft.OutlinedButton(
                        "Reset archive settings", on_click=reset_settings
                    ),
                    ft.OutlinedButton("Open archive folder", on_click=open_folder),
                    ft.OutlinedButton("Run cleanup now", on_click=run_now),
                ],
                wrap=True, spacing=8,
            ),
            status,
        ],
        spacing=10,
        tight=True,
    )


def _registration_click_target(
    page: ft.Page,
    *,
    on_unlocked: Any = None,
) -> ft.Control:
    """Hidden Settings control: 20 clicks within 20 seconds.

    v0.2.75: the target looks like the version footer. It opens the
    registration dialog only when the developer's click pattern is met; there
    is deliberately no visible "Register" button for ordinary users.
    """
    clicks: list[float] = []

    def handle(_=None) -> None:
        now = _monotonic()
        clicks[:] = [stamp for stamp in clicks if now - stamp <= 20.0]
        clicks.append(now)
        if len(clicks) >= 20:
            clicks.clear()
            _open_registration_dialog(page, on_unlocked=on_unlocked)

    return ft.Container(
        content=ft.Text(
            f"Version {APP_VERSION}",
            size=11,
            color="#64748B",
        ),
        padding=ft.Padding(8, 8, 8, 8),
        ink=True,
        on_click=handle,
        data="registration_click_target",
    )


def _open_registration_dialog(
    page: ft.Page,
    *,
    on_unlocked: Any = None,
) -> None:
    """Show the key/developer unlock dialog (v0.2.75)."""
    status = registration_service.get_status()
    message = ft.Text("", size=12)
    if status.registered:
        message.value = (
            f"This copy is registered ({status.method or 'key'}"
            + (f", {status.unlocked_at}" if status.unlocked_at else "")
            + ")."
        )
        message.color = "#15803D"
    else:
        message.value = "This copy is not registered."
        message.color = "#B45309"

    key_field = ft.TextField(
        label="Registration key (1000 characters)",
        hint_text=(
            "Paste the whole key. Line breaks, spaces, and dashes are ignored."
        ),
        multiline=True,
        min_lines=4,
        max_lines=8,
        data="registration_key_field",
    )
    name_field = ft.TextField(label="Developer name", data="registration_admin_name")
    phone_field = ft.TextField(label="Developer phone", data="registration_admin_phone")
    email_field = ft.TextField(label="Developer email", data="registration_admin_email")

    def finish(ok: bool, text: str) -> None:
        message.value = text
        message.color = "#15803D" if ok else "#B91C1C"
        if ok:
            page.pop_dialog()
            if on_unlocked is not None:
                on_unlocked()
            registration_service.notify_registration_changed()
        page.update()

    def unlock_key(_=None) -> None:
        ok, text = registration_service.unlock_with_key(key_field.value or "")
        finish(ok, text)

    def unlock_admin(_=None) -> None:
        if not all(
            (control.value or "").strip()
            for control in (name_field, phone_field, email_field)
        ):
            finish(False, "Enter the developer name, phone number, and email.")
            return
        ok, text = registration_service.unlock_with_admin(
            name_field.value or "",
            phone_field.value or "",
            email_field.value or "",
        )
        finish(ok, text)

    dialog = ft.AlertDialog(
        modal=True,
        data="registration_dialog",
        title=ft.Text("Application registration"),
        content=ft.Container(
            width=720,
            content=ft.Column(
                controls=[
                    message,
                    ft.Text(
                        "Paste the 1000-character key",
                        weight=ft.FontWeight.BOLD,
                    ),
                    key_field,
                    ft.Row(
                        [ft.Button("Unlock with key", on_click=unlock_key)],
                        wrap=True,
                    ),
                    ft.Divider(),
                    ft.Text("Developer unlock", weight=ft.FontWeight.BOLD),
                    ft.Text(
                        "Enter the name, phone number, and email used when this "
                        "application was built.",
                        size=12,
                        color="#64748B",
                    ),
                    name_field,
                    phone_field,
                    email_field,
                    ft.Row(
                        [ft.Button("Unlock as developer", on_click=unlock_admin)],
                        wrap=True,
                    ),
                    ft.Text(
                        f"Registration is stored in {registration_service.describe_storage()}.",
                        size=11,
                        color="#64748B",
                        selectable=True,
                    ),
                ],
                spacing=8,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
            ),
        ),
        actions=[
            ft.TextButton("Close", on_click=lambda _: page.pop_dialog()),
        ],
    )
    page.show_dialog(dialog)


def _build_locked_settings_page(page: ft.Page) -> ft.Control:
    """Reduced Settings screen for an unregistered copy (v0.2.75)."""
    return ft.Column(
        controls=[
            ft.Text("Settings", size=25, weight=ft.FontWeight.BOLD),
            ft.Container(
                bgcolor="#FFFBEB",
                border=ft.Border.all(1, "#FDE68A"),
                border_radius=9,
                padding=16,
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "Settings are locked",
                            weight=ft.FontWeight.BOLD,
                            color="#9A3412",
                        ),
                        ft.Text(
                            "This copy of LandOffice is not registered. In "
                            "locked mode only Valuation & Taxes is available: "
                            "Calculate cannot save, export, or print, and the "
                            "schedule import is limited to one run and "
                            f"{registration_service.LOCK_RECORD_LIMIT:,} stored "
                            "records.",
                            size=12,
                            color="#9A3412",
                            selectable=True,
                        ),
                        ft.Text(
                            "Registration status: not registered.",
                            size=12,
                            color="#475569",
                        ),
                    ],
                    spacing=6,
                    tight=True,
                ),
            ),
            ft.Container(expand=True),
            _registration_click_target(page),
        ],
        spacing=12,
        expand=True,
    )


def build_settings_page(
    page: ft.Page, *, locked: bool = False
) -> ft.Control:
    """Build the settings page as collapsible categories.

    Categories (see :func:`_category_tile`):

    * **Database** — backend choice and live connection (open by default).
    * **Files** — the default import/export folder preference.
    * **Warnings** — app-wide missing-data/setup checks and suppressions.
    * **Rate cards — appearance** — heading template and colours.
    * **Rate cards — shown fields and formulas** — card content editor.
    * **Valuation reports** — table template, PDF/print sections, and columns.

    Each category owns its own status messages: opening one never disturbs
    another, and collapsed categories stay collapsed while other controls
    repaint themselves.
    """
    if locked:
        return _build_locked_settings_page(page)

    appearance = get_card_appearance()
    # v0.2.80: a build profile can remove database switching and backups.
    show_database = build_profile.feature_enabled("database_switch")
    show_backup = build_profile.feature_enabled("backup")
    database_card = (
        build_database_section(page, _adopted_file_picker(page))
        if show_database
        else None
    )
    atl_archive_card = build_atl_psid_archive_section(page)

    file_picker = ft.FilePicker()
    default_location = get_default_file_location()
    location_field = ft.TextField(
        label="Default import/export folder",
        value=default_location,
        hint_text="No default folder set; choose a location for every file action.",
    )
    location_status = ft.Text("", size=12, color="#475569", selectable=True)

    async def browse_for_folder(_=None):
        """Open the native folder picker and place the result in the field."""
        try:
            selected = await file_picker.get_directory_path(
                dialog_title="Choose the default import/export folder",
                initial_directory=location_field.value or None,
            )
        except Exception as exc:
            location_status.value = f"Could not open the folder picker: {exc}"
            location_status.color = "#B91C1C"
        else:
            if selected:
                location_field.value = selected
                location_status.value = (
                    "Folder selected. Save the folder to make it the default."
                )
                location_status.color = "#475569"
        page.update()

    def save_default_location(_=None):
        """Validate and persist the folder shown in the field."""
        try:
            saved = set_default_file_location(location_field.value or "")
        except SettingsError as exc:
            location_status.value = str(exc)
            location_status.color = "#B91C1C"
        except Exception as exc:
            location_status.value = f"Could not save the default folder: {exc}"
            location_status.color = "#B91C1C"
        else:
            location_field.value = saved
            location_status.value = (
                "Default folder saved. Import and export actions will ask "
                "whether to use it."
                if saved
                else "Default folder cleared. Each import and export will ask "
                "for a location."
            )
            location_status.color = "#15803D"
        page.update()

    def clear_default_location(_=None):
        """Remove the saved preference and restore per-action prompts."""
        try:
            set_default_file_location("")
        except Exception as exc:
            location_status.value = f"Could not clear the default folder: {exc}"
            location_status.color = "#B91C1C"
        else:
            location_field.value = ""
            location_status.value = (
                "Default folder cleared. Each import and export will ask for "
                "a location."
            )
            location_status.color = "#15803D"
        page.update()

    location_card = ft.Column(
        controls=[
            ft.Text(
                "When a default folder is set, the app asks before every "
                "import and export whether to use it or choose another "
                "location. Leave it empty to always choose a location.",
                size=12,
                color="#64748B",
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(location_field, col={"xs": 12, "md": 9}),
                    ft.Container(
                        ft.OutlinedButton(
                            "Browse folder", on_click=browse_for_folder
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(
                controls=[
                    ft.Button(
                        "Save folder", on_click=save_default_location
                    ),
                    ft.OutlinedButton(
                        "Clear default", on_click=clear_default_location
                    ),
                ],
                spacing=8,
                wrap=True,
            ),
            location_status,
        ],
        spacing=10,
        tight=True,
    )

    # Automatic backups (developer request 2026-11-20): on/off, frequency,
    # folder, retention count, a quick manual backup, and safe restore.
    # Preferences live in the app-setting store; snapshots come from
    # core.database_copy.
    backup_settings = get_backup_settings()
    backup_enabled = ft.Checkbox(
        label="Enable automatic backups (SQLite databases)",
        value=backup_settings["enabled"],
    )
    backup_frequency = ft.Dropdown(
        label="Back up every",
        value=str(backup_settings["frequency_hours"]),
        options=[
            ft.dropdown.Option("1", "1 hour"),
            ft.dropdown.Option("2", "2 hours"),
            ft.dropdown.Option("4", "4 hours"),
            ft.dropdown.Option("6", "6 hours"),
            ft.dropdown.Option("12", "12 hours"),
            ft.dropdown.Option("24", "24 hours"),
            ft.dropdown.Option("168", "1 week"),
        ],
    )
    backup_location = ft.TextField(
        label="Backup folder",
        value=backup_settings["location"],
        hint_text="Absolute folder path, e.g. D:\\Backups\\LandOffice",
    )
    backup_keep = ft.TextField(
        label="Keep this many old backups",
        value=str(backup_settings["keep_count"]),
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    backup_status = ft.Text("", size=12, color="#475569", selectable=True)
    backup_list_label = ft.Text("", size=12, color="#64748B", selectable=True)
    backup_restore_choice = ft.Dropdown(
        label="Restore from backup",
        hint_text="Choose a backup file from the folder above",
    )

    async def browse_backup_folder(_=None):
        try:
            selected = await file_picker.get_directory_path(
                dialog_title="Choose the backup folder",
                initial_directory=backup_location.value or None,
            )
        except Exception as exc:
            backup_status.value = f"Could not open the folder picker: {exc}"
            backup_status.color = "#B91C1C"
        else:
            if selected:
                backup_location.value = selected
                backup_status.value = (
                    "Folder selected. Save the backup settings to apply it."
                )
                backup_status.color = "#475569"
        page.update()

    def refresh_backup_list():
        backups = list_backups(backup_location.value or "")
        backup_restore_choice.options = [
            ft.dropdown.Option(item["path"], text=item["name"])
            for item in backups
        ]
        valid_paths = {item["path"] for item in backups}
        if backup_restore_choice.value not in valid_paths:
            backup_restore_choice.value = backups[0]["path"] if backups else None
        backup_list_label.value = (
            f"{len(backups)} backup file(s) in the folder"
            + (
                f"; newest: {backups[0]['name']} ({backups[0]['modified']})"
                if backups else ""
            )
        )

    def save_backup_prefs(_=None):
        try:
            saved = save_backup_settings(
                enabled=bool(backup_enabled.value),
                frequency_hours=int(backup_frequency.value or 24),
                location=backup_location.value or "",
                keep_count=backup_keep.value or 5,
            )
        except (BackupServiceError, ValueError) as exc:
            backup_status.value = str(exc)
            backup_status.color = "#B91C1C"
        except Exception as exc:
            backup_status.value = f"Could not save backup settings: {exc}"
            backup_status.color = "#B91C1C"
        else:
            # Show the schedule and the real last/next times so the developer
            # can see that automatic backups are active after saving.
            status = describe_backup_status()
            backup_status.value = (
                "Automatic backups "
                + ("enabled" if saved["enabled"] else "disabled")
                + f" — every {saved['frequency_hours']} hour(s), keeping "
                f"the newest {saved['keep_count']}. {status['message']}"
            )
            backup_status.color = "#15803D"
            refresh_backup_list()
        page.update()

    def manual_backup(_=None):
        async def run():
            try:
                summary = await asyncio.to_thread(create_backup_now)
            except BackupServiceError as exc:
                # v0.2.27: the visible message and the log both explain why
                # the button did not create a snapshot.
                backup_status.value = str(exc)
                backup_status.color = "#B91C1C"
                logging_service.log_error("Manual backup failed", exc)
            except Exception as exc:
                backup_status.value = f"Backup failed: {exc}"
                backup_status.color = "#B91C1C"
                logging_service.log_error("Manual backup failed", exc)
            else:
                removed = ", ".join(summary.get("removed_old") or []) or "none"
                created_at = summary.get("created_at")
                when = f" at {created_at}" if created_at else ""
                backup_status.value = (
                    "Backup created: "
                    f"{Path(str(summary.get('target', ''))).name}{when} "
                    f"(old backups removed: {removed})."
                )
                backup_status.color = "#15803D"
            refresh_backup_list()
            page.update()

        if hasattr(page, "run_task"):
            page.run_task(run)
        else:
            backup_status.value = (
                "Back up now works in the running application."
            )
            page.update()

    def reveal_backup_folder(_=None):
        """Open the saved backup folder; show a clear error when unavailable."""
        try:
            folder = open_backup_folder()
        except BackupServiceError as exc:
            backup_status.value = str(exc)
            backup_status.color = "#B91C1C"
            logging_service.log_error("Open backup folder failed", exc)
        except Exception as exc:
            backup_status.value = f"Could not open backup folder: {exc}"
            backup_status.color = "#B91C1C"
            logging_service.log_error("Open backup folder failed", exc)
        else:
            backup_status.value = f"Opened backup folder: {folder}"
            backup_status.color = "#15803D"
        page.update()

    def restore_selected_backup(_=None):
        """Restore the chosen backup into a new DB and switch to it."""
        selected = backup_restore_choice.value
        if not selected:
            backup_status.value = "Choose a backup file to restore."
            backup_status.color = "#B91C1C"
            page.update()
            return

        def perform_restore():
            async def run():
                try:
                    summary = await asyncio.to_thread(
                        restore_backup, str(selected)
                    )
                    restored_path = summary["restored_path"]
                    options = database_config.default_options()
                    options["backend"] = "sqlite"
                    options["path"] = restored_path
                    await asyncio.to_thread(
                        database_config.save_options, options
                    )
                    url = await asyncio.to_thread(
                        database_config.build_url, options
                    )
                    await asyncio.to_thread(reconfigure_database, url)
                    await asyncio.to_thread(initialize_database)
                except BackupServiceError as exc:
                    backup_status.value = str(exc)
                    backup_status.color = "#B91C1C"
                except Exception as exc:
                    backup_status.value = f"Restore failed: {exc}"
                    backup_status.color = "#B91C1C"
                else:
                    backup_status.value = (
                        f"Restored to {Path(restored_path).name}. "
                        "Current database saved as "
                        f"{Path(summary['safety_copy']).name}. "
                        "The app now uses the restored copy."
                    )
                    backup_status.color = "#15803D"
                    backup_restore_choice.value = None
                    refresh_backup_list()
                page.update()

            if hasattr(page, "run_task"):
                page.run_task(run)
            else:
                backup_status.value = "Restore works in the running application."
                backup_status.color = "#B91C1C"
                page.update()

        def confirm_restore(_=None):
            page.pop_dialog()
            perform_restore()

        page.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text("Restore backup"),
            content=ft.Column(
                controls=[
                    ft.Text(f"Selected: {Path(str(selected)).name}", size=12),
                    ft.Text(
                        "A verified copy of the current database will be "
                        "saved first. The backup will be restored into a "
                        "new database file and the app will switch to it. "
                        "Nothing in the current database is overwritten.",
                        size=12,
                        color="#475569",
                    ),
                ],
                spacing=8,
                tight=True,
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.pop_dialog()),
                ft.Button("Restore", on_click=confirm_restore),
            ],
        ))

    # v0.2.27: show the last real backup, elapsed time, and due state that
    # startup also uses instead of only the in-database timestamp.
    backup_status.value = describe_backup_status()["message"]
    refresh_backup_list()
    backup_card = ft.Column(
        controls=[
            ft.Text(
                "Automatic backups snapshot the whole SQLite database "
                "(verified copy) into the chosen folder, then keep only "
                "the newest files. The app checks once per minute while "
                "it runs; the frequency decides when the next snapshot is "
                "due. Restore copies a selected backup into a new database "
                "after saving the current one first. PostgreSQL/MySQL "
                "databases need their own backup tooling.",
                size=12,
                color="#64748B",
            ),
            backup_enabled,
            ft.ResponsiveRow(
                [
                    ft.Container(backup_frequency,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(backup_keep,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=8,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(backup_location, col={"xs": 12, "md": 9}),
                    ft.Container(
                        ft.OutlinedButton(
                            "Browse folder", on_click=browse_backup_folder
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(
                controls=[
                    ft.Button("Save backup settings", on_click=save_backup_prefs),
                    ft.OutlinedButton("Back up now", on_click=manual_backup),
                    ft.OutlinedButton(
                        "Open backup folder", on_click=reveal_backup_folder
                    ),
                    ft.OutlinedButton(
                        "Restore selected backup",
                        on_click=restore_selected_backup,
                    ),
                ],
                spacing=8,
                wrap=True,
            ),
            backup_restore_choice,
            backup_status,
            backup_list_label,
        ],
        spacing=10,
        tight=True,
    )

    # Backend log settings (v0.2.27): a rotating application log and crash
    # reports are written to Documents or a chosen folder. This is additive
    # app_settings data; no database schema change is involved.
    saved_log_settings = logging_service.get_log_settings()
    log_enabled = ft.Checkbox(
        label="Enable backend error logging and crash reports",
        value=saved_log_settings["enabled"],
    )
    log_location = ft.TextField(
        label="Log folder (blank = Documents)",
        value=saved_log_settings["location"],
        hint_text="Leave empty for Documents, or choose an absolute folder",
    )
    log_status = ft.Text("", size=12, color="#475569", selectable=True)

    async def browse_log_folder(_=None):
        try:
            selected = await file_picker.get_directory_path(
                dialog_title="Choose the log folder",
                initial_directory=log_location.value or None,
            )
        except Exception as exc:
            log_status.value = f"Could not open the folder picker: {exc}"
            log_status.color = "#B91C1C"
        else:
            if selected:
                log_location.value = selected
                log_status.value = (
                    "Folder selected. Save the log settings to apply it."
                )
                log_status.color = "#475569"
        page.update()

    def save_log_prefs(_=None):
        try:
            saved = logging_service.save_log_settings(
                enabled=bool(log_enabled.value), location=log_location.value or ""
            )
            logging_service.reconfigure_logging()
        except SettingsError as exc:
            log_status.value = str(exc)
            log_status.color = "#B91C1C"
        except Exception as exc:
            log_status.value = f"Could not save log settings: {exc}"
            log_status.color = "#B91C1C"
            logging_service.log_error("Save log settings failed", exc)
        else:
            log_location.value = saved["location"]
            log_status.value = (
                "Error logging enabled."
                if saved["enabled"] else
                "Error logging disabled."
            )
            if saved["location"]:
                log_status.value += f" Folder: {saved['location']}"
            log_status.color = "#15803D"
        page.update()

    def reveal_log_folder(_=None):
        try:
            folder = logging_service.open_log_folder()
        except SettingsError as exc:
            log_status.value = str(exc)
            log_status.color = "#B91C1C"
        except Exception as exc:
            log_status.value = f"Could not open log folder: {exc}"
            log_status.color = "#B91C1C"
            logging_service.log_error("Open log folder failed", exc)
        else:
            log_status.value = f"Opened log folder: {folder}"
            log_status.color = "#15803D"
        page.update()

    log_card = ft.Column(
        controls=[
            ft.Text(
                "Errors are written to a rotating land_office.log and "
                "unhandled failures also create a timestamped crash report. "
                "Nothing here stores client data, passwords, or database "
                "contents. Leave the folder blank to use Documents.",
                size=12, color="#64748B",
            ),
            log_enabled,
            ft.ResponsiveRow(
                [
                    ft.Container(log_location, col={"xs": 12, "md": 9}),
                    ft.Container(
                        ft.OutlinedButton(
                            "Browse folder", on_click=browse_log_folder
                        ),
                        col={"xs": 12, "sm": 6, "md": 3},
                    ),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(
                controls=[
                    ft.Button("Save log settings", on_click=save_log_prefs),
                    ft.OutlinedButton(
                        "Open log folder", on_click=reveal_log_folder
                    ),
                ],
                spacing=8, wrap=True,
            ),
            log_status,
        ],
        spacing=10, tight=True,
    )

    heading_field = ft.TextField(
        label="Card heading template",
        value=appearance["heading_template"],
        hint_text=DEFAULT_CARD_APPEARANCE["heading_template"],
        on_change=lambda _: update_preview(),
    )
    color_fields = {
        field_name: ft.TextField(
            label=CARD_COLOR_LABELS[field_name],
            value=appearance[field_name],
            max_length=9,
            on_change=lambda _: update_preview(),
        )
        for field_name in CARD_COLOR_FIELDS
    }

    preview_heading = ft.Text(
        weight=ft.FontWeight.BOLD,
        size=16,
        selectable=True,
    )
    preview_body = ft.Text(size=13, selectable=True)
    preview_meta = ft.Text(size=12, selectable=True)
    preview_card = ft.Container(
        padding=14,
        border_radius=10,
        content=ft.Column(
            controls=[preview_heading, preview_body, preview_meta],
            spacing=5,
            tight=True,
        ),
    )

    status_text = ft.Text("", size=12, color="#475569", selectable=True)

    def current_values() -> dict[str, str]:
        return {
            "heading_template": heading_field.value or "",
            **{
                field_name: field.value or ""
                for field_name, field in color_fields.items()
            },
        }

    def apply_to_fields(values: dict[str, str]) -> None:
        heading_field.value = values["heading_template"]
        for field_name, field in color_fields.items():
            field.value = values[field_name]

    def apply_to_preview(values: dict[str, str]) -> None:
        preview_card.bgcolor = values["background_color"]
        preview_card.border = ft.Border.all(1, values["border_color"])
        preview_heading.value = format_card_heading(
            values["heading_template"], _PREVIEW_RECORD
        )
        preview_heading.color = values["heading_color"]
        preview_body.value = (
            "Residential · Rate: 12,500 Per marla · "
            "Floor: All / not specified"
        )
        preview_body.color = values["body_color"]
        preview_meta.value = "urban · Lahore · Model Town · Sample Mauza"
        preview_meta.color = values["body_color"]

    def update_preview() -> None:
        try:
            values = normalize_card_appearance(current_values())
        except SettingsError as exc:
            status_text.value = str(exc)
            status_text.color = "#B91C1C"
        else:
            apply_to_preview(values)
            status_text.value = "Preview updated. Save to apply it to the rate list."
            status_text.color = "#475569"
        page.update()

    def save(_=None) -> None:
        try:
            saved = set_card_appearance(current_values())
        except SettingsError as exc:
            status_text.value = str(exc)
            status_text.color = "#B91C1C"
        except Exception as exc:  # The page must explain a persistence failure.
            status_text.value = f"Could not save rate-card appearance: {exc}"
            status_text.color = "#B91C1C"
        else:
            apply_to_fields(saved)
            apply_to_preview(saved)
            status_text.value = (
                "Rate-card appearance saved. Open Valuation → DC Rates "
                "to see it on the cards."
            )
            status_text.color = "#15803D"
        page.update()

    def restore_defaults(_=None) -> None:
        try:
            saved = reset_card_appearance()
        except Exception as exc:
            status_text.value = f"Could not reset rate-card appearance: {exc}"
            status_text.color = "#B91C1C"
        else:
            apply_to_fields(saved)
            apply_to_preview(saved)
            status_text.value = "Rate-card appearance reset to defaults."
            status_text.color = "#15803D"
        page.update()

    apply_to_preview(appearance)

    colour_fields_row = ft.ResponsiveRow(
        controls=[
            ft.Container(color_fields[field_name], col={"xs": 12, "sm": 6, "md": 3})
            for field_name in CARD_COLOR_FIELDS
        ],
        run_spacing=8,
    )

    editor_card = ft.Column(
        controls=[
            ft.Text(
                "Choose the card heading and colours used by the DC "
                "Valuation Rates list. Defaults preserve the current cards.",
                size=12,
                color="#64748B",
            ),
            heading_field,
            _placeholder_help(),
            ft.Text(
                "Example: {schedule} schedule · {location}",
                size=11,
                color="#64748B",
                selectable=True,
            ),
            ft.Text("Colors", size=13, weight=ft.FontWeight.BOLD),
            colour_fields_row,
            ft.Text("Preview", size=13, weight=ft.FontWeight.BOLD),
            preview_card,
            ft.Row(
                controls=[
                    ft.Button("Save appearance", on_click=save),
                    ft.OutlinedButton(
                        "Reset to defaults", on_click=restore_defaults
                    ),
                ],
                spacing=8,
                wrap=True,
            ),
            status_text,
        ],
        spacing=10,
        tight=True,
    )

    # -------------------------------------------------------------------
    # Rate-card CONTENT editor: which body fields are shown and optional
    # formula lines (e.g. "{rate_value} * 20" for a per-kanal equivalent).
    # An empty configuration keeps the built-in card layout, matching
    # services.settings_service.CARD_FIELDS_KEY documentation.
    # -------------------------------------------------------------------
    saved_content = get_card_fields()
    content_checkboxes = {
        field_name: ft.Checkbox(
            label=label,
            value=field_name in saved_content["fields"],
        )
        for field_name, label in CARD_BODY_FIELD_LABELS.items()
    }
    # Formula rows are plain Python state; delete/add reuses the saved values.
    content_formulas = [
        dict(formula) for formula in saved_content["formulas"]
    ]
    content_status = ft.Text("", size=12, color="#475569", selectable=True)

    def content_formula_rows() -> list[ft.Control]:
        """Create one responsive row of controls per formula line."""
        rows = []
        for index, formula in enumerate(content_formulas):
            label_field = ft.TextField(
                label=f"Formula {index + 1} label",
                value=formula.get("label", ""),
            )
            expression_field = ft.TextField(
                label="Expression",
                value=formula.get("expression", ""),
                hint_text="{rate_value} * 20",
            )

            def watch(_=None):
                update_content_preview()

            label_field.on_change = watch
            expression_field.on_change = watch

            def remove(_=None, _index=index):
                content_formulas.pop(_index)
                rebuild_content_formula_rows()

            rows.append(ft.ResponsiveRow(
                [
                    ft.Container(label_field,
                                 col={"xs": 12, "sm": 6, "md": 5}),
                    ft.Container(expression_field,
                                 col={"xs": 12, "sm": 6, "md": 5}),
                    ft.Container(
                        ft.TextButton("Remove", on_click=remove),
                        col={"xs": 12, "sm": 12, "md": 2},
                    ),
                ],
                run_spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ))
        return rows

    def rebuild_content_formula_rows() -> None:
        """Re-render the formula editor rows after add/remove."""
        formula_editor.controls = content_formula_rows() or [
            ft.Text(
                "No formula lines. Formulas turn schedule numbers into "
                "derived values, for example {rate_value} * 20 for a "
                "per-kanal equivalent.",
                size=12,
                color="#64748B",
            ),
        ]
        page.update()

    def add_content_formula(_=None) -> None:
        content_formulas.append({"label": "", "expression": ""})
        rebuild_content_formula_rows()

    def apply_content_to_controls(values: dict) -> None:
        """Load a saved configuration back into the editor controls."""
        for field_name, checkbox in content_checkboxes.items():
            checkbox.value = field_name in values["fields"]
        content_formulas.clear()
        content_formulas.extend(dict(f) for f in values["formulas"])
        rebuild_content_formula_rows()

    def current_content_values() -> dict:
        formulas = []
        for row in formula_editor.controls:
            if not isinstance(row, ft.ResponsiveRow):
                continue
            # Each formula row is: [Container(label), Container(expr), Container(remove)].
            fields = [
                container.content
                for container in row.controls
                if isinstance(container, ft.Container)
                and isinstance(container.content, ft.TextField)
            ]
            if len(fields) >= 2:
                formulas.append({
                    "label": fields[0].value or "",
                    "expression": fields[1].value or "",
                })
        return {
            "fields": [
                field_name
                for field_name, checkbox in content_checkboxes.items()
                if checkbox.value
            ],
            "formulas": formulas,
        }

    def update_content_preview() -> None:
        """Validate the editor contents and refresh the mini preview card."""
        try:
            values = normalize_card_fields(current_content_values())
        except SettingsError as exc:
            content_status.value = str(exc)
            content_status.color = "#B91C1C"
            page.update()
            return
        preview_lines = format_card_body_lines(_PREVIEW_RECORD, values)
        content_preview.controls = (
            [
                ft.Text(
                    format_card_heading(
                        appearance["heading_template"], _PREVIEW_RECORD
                    ),
                    weight=ft.FontWeight.BOLD,
                    size=14,
                    color=appearance["heading_color"],
                ),
                *[ft.Text(line, size=12, color=appearance["body_color"],
                          selectable=True) for line in preview_lines],
            ]
            or [ft.Text(
                "Empty configuration: cards keep the built-in layout.",
                size=12, color="#64748B",
            )]
        )
        content_status.value = "Preview updated. Save to apply it to the rate list."
        content_status.color = "#475569"
        page.update()

    def save_content(_=None) -> None:
        try:
            saved = set_card_fields(current_content_values())
        except SettingsError as exc:
            content_status.value = str(exc)
            content_status.color = "#B91C1C"
        except Exception as exc:  # The page must explain a persistence failure.
            content_status.value = f"Could not save card content: {exc}"
            content_status.color = "#B91C1C"
        else:
            apply_content_to_controls(saved)
            content_status.value = (
                "Card content saved. Open Valuation → DC Rates to see it on "
                "the cards."
            )
            content_status.color = "#15803D"
        page.update()

    def reset_content(_=None) -> None:
        try:
            saved = reset_card_fields()
        except Exception as exc:
            content_status.value = f"Could not reset card content: {exc}"
            content_status.color = "#B91C1C"
        else:
            apply_content_to_controls(saved)
            content_status.value = "Card content reset to the built-in layout."
            content_status.color = "#15803D"
        page.update()

    def _checkbox_groups(group_size: int = 6):
        """Split the offered card fields into wrap-friendly checkbox rows."""
        names = list(CARD_BODY_FIELD_LABELS)
        return [
            names[start:start + group_size]
            for start in range(0, len(names), group_size)
        ]

    field_checkboxes_row = ft.Column(
        controls=[
            ft.ResponsiveRow(
                controls=[
                    ft.Container(
                        content_checkboxes[field_name],
                        col={"xs": 12, "sm": 6, "md": 4},
                    )
                    for field_name in group
                ],
                run_spacing=4,
            )
            for group in _checkbox_groups()
        ],
        spacing=4,
        tight=True,
    )
    formula_editor = ft.Column(
        controls=content_formula_rows() or [],
        spacing=8,
        tight=True,
    )
    content_preview = ft.Column(
        controls=[],
        spacing=4,
        tight=True,
    )
    formula_help = ft.Text(
        "Formula placeholders: " + ", ".join(
            f"{{{name}}}" for name in FORMULA_FIELDS
        ) + " · operations: + - * / ( ) · results show up to 4 decimals.",
        size=11,
        color="#64748B",
        selectable=True,
    )
    content_card = ft.Column(
        controls=[
            ft.Text(
                "Choose what each schedule card shows. With nothing "
                "selected the card keeps its built-in layout. Formula "
                "lines calculate values from the schedule numbers, for "
                "example a per-kanal equivalent of a per-marla rate.",
                size=12,
                color="#64748B",
            ),
            ft.Text("Shown information", size=13, weight=ft.FontWeight.BOLD),
            field_checkboxes_row,
            ft.Text("Formula lines", size=13, weight=ft.FontWeight.BOLD),
            formula_help,
            formula_editor,
            ft.OutlinedButton("Add formula line", on_click=add_content_formula),
            ft.Text("Preview", size=13, weight=ft.FontWeight.BOLD),
            content_preview,
            ft.Row(
                controls=[
                    ft.Button("Save content", on_click=save_content),
                    ft.OutlinedButton(
                        "Reset to built-in layout", on_click=reset_content
                    ),
                ],
                spacing=8,
                wrap=True,
            ),
            content_status,
        ],
        spacing=10,
        tight=True,
    )
    apply_content_to_controls(saved_content)
    update_content_preview()

    # Valuation table style and PDF/print report contents. Both preferences
    # are additive app_settings keys, so older databases simply use defaults.
    saved_template = get_valuation_table_template()
    saved_report = get_valuation_report_options()
    report_status = ft.Text("", size=12, color="#475569", selectable=True)
    report_preview = ft.Column(
        controls=[], spacing=4, tight=True, data="valuation_report_preview"
    )

    def update_report_preview() -> None:
        """Refresh the small table preview from the unsaved editor values."""
        style = VALUATION_TABLE_TEMPLATES.get(
            str(template_dropdown.value),
            VALUATION_TABLE_TEMPLATES[DEFAULT_VALUATION_TABLE_TEMPLATE],
        )
        border_color = str(style["border_color"])
        header_bg = str(style["header_bg"])
        header_text = str(style["header_text"])
        row_bg = str(style["row_even"])
        text_color = str(style["text_color"])

        def preview_cell(text: str, background: str, color: str, weight: int = 1):
            return ft.Container(
                content=ft.Text(
                    text, size=10, color=color, no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    weight=ft.FontWeight.BOLD if color == header_text else None,
                ),
                padding=4,
                bgcolor=background,
                border=ft.Border.all(1, border_color),
                expand=weight,
            )

        preview_table = ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(controls=[
                        preview_cell("Charge", header_bg, header_text, 3),
                        preview_cell("Calculated", header_bg, header_text, 2),
                        preview_cell("Written", header_bg, header_text, 2),
                    ], spacing=0),
                    ft.Row(controls=[
                        preview_cell("Sample fee", row_bg, text_color, 3),
                        preview_cell("PKR 1,000.00", row_bg, text_color, 2),
                        preview_cell("PKR 900.00", row_bg, text_color, 2),
                    ], spacing=0),
                ],
                spacing=0,
                tight=True,
            ),
            bgcolor=str(style["row_odd"]),
            border=ft.Border.all(1, border_color),
            border_radius=6,
        )
        sections_text = ", ".join(
            REPORT_SECTION_LABELS[key]
            for key, checkbox in section_checkboxes.items() if checkbox.value
        ) or "None"
        charge_text = ", ".join(
            REPORT_CHARGE_COLUMN_LABELS[key]
            for key, checkbox in charge_checkboxes.items() if checkbox.value
        ) or "None"
        comparison_text = ", ".join(
            REPORT_COMPARISON_COLUMN_LABELS[key]
            for key, checkbox in comparison_checkboxes.items() if checkbox.value
        ) or "None"
        report_preview.controls = [
            ft.Text(f"Sections: {sections_text}", size=11, color="#475569"),
            ft.Text(f"Charge columns: {charge_text}", size=11, color="#475569"),
            ft.Text(f"Comparison columns: {comparison_text}", size=11, color="#475569"),
            preview_table,
        ]
        page.update()

    template_dropdown = ft.Dropdown(
        label="Table template",
        value=saved_template["id"],
        options=[
            ft.dropdown.Option(template_id, text=style["label"])
            for template_id, style in VALUATION_TABLE_TEMPLATES.items()
        ],
    )
    template_dropdown.on_change = lambda _: update_report_preview()
    section_checkboxes = {
        key: ft.Checkbox(
            label=label,
            value=key in saved_report["sections"],
            data=f"report_section:{key}",
            on_change=lambda _: update_report_preview(),
        )
        for key, label in REPORT_SECTION_LABELS.items()
    }
    charge_checkboxes = {
        key: ft.Checkbox(
            label=f"Charge column: {label}",
            value=key in saved_report["charge_columns"],
            data=f"report_charge_column:{key}",
            on_change=lambda _: update_report_preview(),
        )
        for key, label in REPORT_CHARGE_COLUMN_LABELS.items()
    }
    comparison_checkboxes = {
        key: ft.Checkbox(
            label=f"Comparison column: {label}",
            value=key in saved_report["comparison_columns"],
            data=f"report_comparison_column:{key}",
            on_change=lambda _: update_report_preview(),
        )
        for key, label in REPORT_COMPARISON_COLUMN_LABELS.items()
    }

    def _report_checkbox_rows(checkboxes: dict[str, ft.Checkbox], group_size: int = 4):
        keys = list(checkboxes)
        column_width = max(2, 12 // max(1, group_size))
        return ft.Column(
            controls=[
                ft.ResponsiveRow(
                    controls=[
                        ft.Container(
                            checkboxes[key],
                            col={"xs": 12, "sm": 6, "md": column_width},
                        )
                        for key in keys[start:start + group_size]
                    ],
                    run_spacing=4,
                )
                for start in range(0, len(keys), group_size)
            ],
            spacing=2, tight=True,
        )

    def current_report_values() -> dict[str, list[str]]:
        return {
            "sections": [
                key for key, checkbox in section_checkboxes.items() if checkbox.value
            ],
            "charge_columns": [
                key for key, checkbox in charge_checkboxes.items() if checkbox.value
            ],
            "comparison_columns": [
                key for key, checkbox in comparison_checkboxes.items()
                if checkbox.value
            ],
        }

    def apply_report_to_controls(
        template_id: str, options: dict[str, list[str]]
    ) -> None:
        template_dropdown.value = (
            template_id if template_id in VALUATION_TABLE_TEMPLATES
            else DEFAULT_VALUATION_TABLE_TEMPLATE
        )
        for key, checkbox in section_checkboxes.items():
            checkbox.value = key in options.get("sections", [])
        for key, checkbox in charge_checkboxes.items():
            checkbox.value = key in options.get("charge_columns", [])
        for key, checkbox in comparison_checkboxes.items():
            checkbox.value = key in options.get("comparison_columns", [])
        update_report_preview()

    def save_report_settings(_=None) -> None:
        try:
            normalized = normalize_valuation_report_options(current_report_values())
            template_id = str(template_dropdown.value or "")
            if template_id not in VALUATION_TABLE_TEMPLATES:
                raise SettingsError("Choose one of the offered table templates.")
            set_valuation_table_template(template_id)
            set_valuation_report_options(normalized)
        except SettingsError as exc:
            report_status.value = str(exc)
            report_status.color = "#B91C1C"
        except Exception as exc:
            report_status.value = f"Could not save report settings: {exc}"
            report_status.color = "#B91C1C"
        else:
            apply_report_to_controls(template_id, normalized)
            report_status.value = (
                "Report settings saved. New PDFs, print jobs, and calculations "
                "use the selected template and columns."
            )
            report_status.color = "#15803D"
        page.update()

    def reset_report_settings(_=None) -> None:
        try:
            template = reset_valuation_table_template()
            options = reset_valuation_report_options()
        except Exception as exc:
            report_status.value = f"Could not reset report settings: {exc}"
            report_status.color = "#B91C1C"
        else:
            apply_report_to_controls(template["id"], options)
            report_status.value = "Report settings reset to the built-in defaults."
            report_status.color = "#15803D"
        page.update()

    report_card = ft.Column(
        controls=[
            ft.Text(
                "Choose the table style and exactly which sections and columns "
                "appear in valuation PDFs and print jobs. At least one option "
                "must stay selected in each column group. The template is also "
                "used for the fee-comparison table on the next calculation.",
                size=12, color="#64748B",
            ),
            ft.Text("Table appearance", size=13, weight=ft.FontWeight.BOLD),
            template_dropdown,
            report_preview,
            ft.Text("PDF / print sections", size=13, weight=ft.FontWeight.BOLD),
            _report_checkbox_rows(section_checkboxes),
            ft.Text("Itemized charge columns", size=13, weight=ft.FontWeight.BOLD),
            _report_checkbox_rows(charge_checkboxes),
            ft.Text("Fee-comparison columns", size=13, weight=ft.FontWeight.BOLD),
            _report_checkbox_rows(comparison_checkboxes),
            ft.Row(
                controls=[
                    ft.Button("Save report settings", on_click=save_report_settings),
                    ft.OutlinedButton(
                        "Reset report settings", on_click=reset_report_settings
                    ),
                ],
                spacing=8, wrap=True,
            ),
            report_status,
        ],
        spacing=10, tight=True,
    )
    apply_report_to_controls(saved_template["id"], saved_report)

    # v0.2.28: strict/reporting mode and configurable estimate names. v0.2.29
    # adds selectable required identity fields. This is an additive app_settings
    # key; old databases keep their saved policy instead of gaining new rules.
    saved_naming = get_estimate_naming()
    naming_status = ft.Text("", size=12, color="#475569", selectable=True)
    naming_preview = ft.Text(
        "", size=12, color="#334155", selectable=True,
        data="estimate_naming_preview",
    )
    strict_checkbox = ft.Checkbox(
        label="Strict reporting mode — require the selected fields before saving",
        value=bool(saved_naming["strict_mode"]),
        data="naming_strict_mode",
    )
    auto_task_checkbox = ft.Checkbox(
        label="Generate a task number when the field is left blank",
        value=bool(saved_naming["auto_task_no"]),
        data="naming_auto_task_no",
    )
    required_identity_checkboxes = {
        field: ft.Checkbox(
            label=label,
            value=field in saved_naming["required_identity_fields"],
            data=f"naming_required_{field}",
        )
        for field, label in ESTIMATE_REQUIRED_IDENTITY_FIELDS.items()
    }
    naming_preset_dropdown = ft.Dropdown(
        label="Estimate name preset",
        value=saved_naming["preset"],
        options=[
            ft.dropdown.Option(preset_id, text=preset["label"])
            for preset_id, preset in ESTIMATE_NAME_PRESETS.items()
        ],
    )
    naming_template_field = ft.TextField(
        label="Estimate naming template",
        value=saved_naming["template"],
        hint_text="{task_no}_{date}_{time}",
        data="estimate_naming_template",
    )
    naming_custom_field = ft.TextField(
        label="Custom naming text",
        value=saved_naming["custom_text"],
        hint_text="Used when the template contains {custom}",
        data="estimate_naming_custom_text",
    )

    def update_naming_preview(_=None) -> None:
        """Render the template with harmless sample tokens."""
        template = str(naming_template_field.value or "")
        try:
            preview = format_estimate_template(template, {
                "task_no": "1234/26",
                "date": "2026-11-27",
                "time": "14-30-00",
                "datetime": "2026-11-27_14-30-00",
                "custom": str(naming_custom_field.value or "Deed"),
                "waseeka": "Sample deed",
                "registry_area": "Sample area",
            })
        except SettingsError as exc:
            naming_preview.value = f"Preview unavailable: {exc}"
            naming_preview.color = "#B91C1C"
        else:
            naming_preview.value = f"Preview: {preview}.pdf"
            naming_preview.color = "#334155"
        page.update()

    naming_template_field.on_change = update_naming_preview
    naming_custom_field.on_change = update_naming_preview

    def apply_naming_to_controls(values: dict) -> None:
        strict_checkbox.value = bool(values.get("strict_mode"))
        auto_task_checkbox.value = bool(values.get("auto_task_no"))
        required = set(values.get("required_identity_fields") or [])
        for field, checkbox in required_identity_checkboxes.items():
            checkbox.value = field in required
        naming_preset_dropdown.value = (
            values.get("preset") if values.get("preset") in ESTIMATE_NAME_PRESETS
            else DEFAULT_ESTIMATE_NAMING["preset"]
        )
        naming_template_field.value = values.get("template") or ""
        naming_custom_field.value = values.get("custom_text") or ""
        update_naming_preview()

    def choose_naming_preset(_=None) -> None:
        preset = ESTIMATE_NAME_PRESETS.get(str(naming_preset_dropdown.value))
        if preset:
            naming_template_field.value = preset["template"]
            update_naming_preview()

    naming_preset_dropdown.on_change = choose_naming_preset

    def current_naming_values() -> dict:
        return {
            "strict_mode": bool(strict_checkbox.value),
            "auto_task_no": bool(auto_task_checkbox.value),
            "required_identity_fields": [
                field
                for field, checkbox in required_identity_checkboxes.items()
                if checkbox.value
            ],
            "preset": str(naming_preset_dropdown.value or ""),
            "template": str(naming_template_field.value or ""),
            "custom_text": str(naming_custom_field.value or ""),
        }

    def save_naming_settings(_=None) -> None:
        values = current_naming_values()
        try:
            saved = set_estimate_naming(values)
        except SettingsError as exc:
            naming_status.value = str(exc)
            naming_status.color = "#B91C1C"
        except Exception as exc:
            naming_status.value = f"Could not save estimate naming: {exc}"
            naming_status.color = "#B91C1C"
        else:
            apply_naming_to_controls(saved)
            naming_status.value = (
                "Estimate naming saved. New estimates use this template; saved "
                "estimates keep the name they were saved with."
            )
            naming_status.color = "#15803D"
        page.update()

    def reset_naming_settings(_=None) -> None:
        try:
            defaults = reset_estimate_naming()
        except Exception as exc:
            naming_status.value = f"Could not reset estimate naming: {exc}"
            naming_status.color = "#B91C1C"
        else:
            apply_naming_to_controls(defaults)
            naming_status.value = "Estimate naming reset to the built-in defaults."
            naming_status.color = "#15803D"
        page.update()

    naming_card = ft.Column(
        controls=[
            ft.Text(
                "Choose how each new estimate is identified. Strict mode checks "
                "the fields selected below before saving; automatic numbering "
                "fills a blank task number instead of blocking the save. Client "
                "is optional unless selected. A saved estimate's name never "
                "changes when these settings change.",
                size=12, color="#64748B",
            ),
            _report_checkbox_rows(
                {"strict": strict_checkbox, "auto": auto_task_checkbox}, group_size=1
            ),
            ft.Text("Require before saving (when strict mode is on)",
                    size=12, weight=ft.FontWeight.W_500, color="#334155"),
            _report_checkbox_rows(required_identity_checkboxes, group_size=2),
            naming_preset_dropdown,
            naming_template_field,
            naming_custom_field,
            ft.Text(
                "Supported tokens: {task_no}, {date}, {time}, {datetime}, "
                "{custom}, {waseeka}, {registry_area}. "
                "Combine any of them; unsafe filename characters are replaced.",
                size=11, color="#64748B", selectable=True,
            ),
            naming_preview,
            ft.Row(
                controls=[
                    ft.Button("Save estimate naming", on_click=save_naming_settings),
                    ft.OutlinedButton(
                        "Reset estimate naming", on_click=reset_naming_settings
                    ),
                ],
                spacing=8, wrap=True,
            ),
            naming_status,
        ],
        spacing=10, tight=True,
    )
    apply_naming_to_controls(saved_naming)

    # v0.2.30: app-wide missing-data/setup warnings. The current warnings are
    # read-only; only the ignore boxes and the check switches are editable.
    saved_warnings = get_setup_warning_settings()
    warning_status = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="warning_settings_status",
    )
    warning_enabled = ft.Checkbox(
        label="Enable app-wide setup warnings",
        value=bool(saved_warnings["enabled"]),
        data="warning_enabled",
    )
    warning_show_info = ft.Checkbox(
        label="Show informational setup tips (not only warnings)",
        value=bool(saved_warnings["show_info"]),
        data="warning_show_info",
    )
    warning_checkboxes = {
        key: ft.Checkbox(
            label=label,
            value=bool(saved_warnings["checks"][key]),
            data=f"warning_check_{key}",
        )
        for key, label in SETUP_WARNING_CHECK_LABELS.items()
    }
    current_warnings = setup_warning_service.collect_setup_warnings()
    warning_ignore_checkboxes: dict[str, ft.Checkbox] = {}
    warning_rows: list[ft.Control] = []
    for item in current_warnings:
        code = item["code"]
        ignore_box = ft.Checkbox(
            label="Ignore this warning",
            value=bool(item["ignored"]),
            data=f"warning_ignore_{code}",
        )
        warning_ignore_checkboxes[code] = ignore_box
        colour = "#9A3412" if item["severity"] == "warning" else "#334155"
        warning_rows.append(ft.Container(
            bgcolor="#FFFBEB" if item["severity"] == "warning" else "#F8FAFC",
            border=ft.Border.all(1, "#FDE68A" if item["severity"] == "warning" else "#E2E8F0"),
            border_radius=8,
            padding=10,
            content=ft.Column(
                controls=[
                    ft.Text(
                        f"{item['severity'].upper()} · {item['title']}",
                        size=12, weight=ft.FontWeight.BOLD, color=colour,
                    ),
                    ft.Text(item["message"], size=12, color=colour, selectable=True),
                    ft.Text(f"Fix: {item['fix']}", size=11, color="#64748B", selectable=True),
                    ignore_box,
                ],
                spacing=4,
                tight=True,
            ),
        ))
    if not warning_rows:
        warning_rows.append(ft.Text(
            "No setup warnings detected in the active database.",
            size=12, color="#166534",
        ))

    def apply_warning_controls(values: dict) -> None:
        warning_enabled.value = bool(values["enabled"])
        warning_show_info.value = bool(values["show_info"])
        for key, checkbox in warning_checkboxes.items():
            checkbox.value = bool(values["checks"][key])
        ignored = set(values["ignored_codes"])
        for code, checkbox in warning_ignore_checkboxes.items():
            checkbox.value = code in ignored

    def save_warning_settings(_) -> None:
        try:
            saved = set_setup_warning_settings({
                "enabled": bool(warning_enabled.value),
                "show_info": bool(warning_show_info.value),
                "checks": {
                    key: bool(checkbox.value)
                    for key, checkbox in warning_checkboxes.items()
                },
                "ignored_codes": [
                    code for code, checkbox in warning_ignore_checkboxes.items()
                    if checkbox.value
                ],
            })
            warning_status.value = (
                "Warning settings saved. The banner refreshes after the next "
                f"page change; {len(saved['ignored_codes'])} warning code(s) ignored."
            )
            warning_status.color = "#15803D"
        except SettingsError as exc:
            warning_status.value = str(exc)
            warning_status.color = "#B91C1C"
        page.update()

    def reset_warning_settings(_) -> None:
        defaults = reset_setup_warning_settings()
        apply_warning_controls(defaults)
        warning_status.value = (
            "Warning settings reset: all checks on, informational tips shown."
        )
        warning_status.color = "#15803D"
        page.update()

    warning_card = ft.Column(
        controls=[
            ft.Text(
                "Choose which missing-data and setup checks appear in the "
                "app-wide banner. Unverified rates, rules, and formulas are "
                "always described as estimates; no check supplies an official "
                "rate or legal conclusion.",
                size=12, color="#64748B",
            ),
            warning_enabled,
            warning_show_info,
            ft.Text("Checks", size=12, weight=ft.FontWeight.W_500, color="#334155"),
            ft.ResponsiveRow(
                controls=[
                    ft.Container(
                        checkbox,
                        col={"xs": 12, "sm": 6, "md": 4},
                    )
                    for checkbox in warning_checkboxes.values()
                ],
                run_spacing=4,
            ),
            ft.Text("Current warnings", size=12, weight=ft.FontWeight.W_500, color="#334155"),
            *warning_rows,
            ft.Row(
                controls=[
                    ft.Button("Save warning settings", on_click=save_warning_settings),
                    ft.OutlinedButton(
                        "Reset warning settings", on_click=reset_warning_settings
                    ),
                ],
                wrap=True, spacing=8,
            ),
            warning_status,
        ],
        spacing=10, tight=True,
    )
    apply_warning_controls(saved_warnings)

    # v0.2.31: all stable built-in client columns can be one-click copy buttons.
    # v0.2.30 hard-coded only CNIC/address/password, so email and phone were
    # missing. Custom client columns remain under the FBR Clients column
    # manager because a renamed/deleted definition has no stable copy key.
    saved_copy_fields = get_client_copy_fields()
    copy_fields_status = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="client_copy_fields_status",
    )
    copy_field_checkboxes = {
        key: ft.Checkbox(
            label=label,
            value=key in saved_copy_fields,
            data=f"client_copy_field:{key}",
        )
        for key, label in CLIENT_COPY_FIELD_LABELS.items()
    }

    def apply_client_copy_fields(values: list[str]) -> None:
        selected = set(values)
        for key, checkbox in copy_field_checkboxes.items():
            checkbox.value = key in selected

    def save_copy_field_settings(_) -> None:
        selected = [
            key for key, checkbox in copy_field_checkboxes.items()
            if checkbox.value
        ]
        try:
            saved = set_client_copy_fields(selected)
            apply_client_copy_fields(saved)
            copy_fields_status.value = (
                f"Copy fields saved: {len(saved)} field(s) will appear on each "
                "FBR Clients card after the page is refreshed."
            )
            copy_fields_status.color = "#15803D"
        except SettingsError as exc:
            copy_fields_status.value = str(exc)
            copy_fields_status.color = "#B91C1C"
        page.update()

    def reset_copy_field_settings(_) -> None:
        defaults = reset_client_copy_fields()
        apply_client_copy_fields(defaults)
        copy_fields_status.value = (
            "Copy fields reset: CNIC, phone number, email, address, and "
            "password are selected."
        )
        copy_fields_status.color = "#15803D"
        page.update()

    copy_fields_card = ft.Column(
        controls=[
            ft.Text(
                "Tick every built-in client field that should have a direct "
                "Copy button on its FBR Clients card. An empty selection is "
                "allowed and leaves only the other card actions.",
                size=12, color="#64748B",
            ),
            ft.ResponsiveRow(
                controls=[
                    ft.Container(
                        checkbox,
                        col={"xs": 12, "sm": 6, "md": 4},
                    )
                    for checkbox in copy_field_checkboxes.values()
                ],
                run_spacing=4,
            ),
            ft.Text(
                "Password is reloaded and decrypted only when its Copy button "
                "is clicked; ciphertext is never shown as a field value. "
                "User-defined custom columns are managed on the FBR Clients "
                "page and are not saved here.",
                size=11, color="#64748B", selectable=True,
            ),
            ft.Row(
                controls=[
                    ft.Button("Save copy fields", on_click=save_copy_field_settings),
                    ft.OutlinedButton(
                        "Reset copy fields", on_click=reset_copy_field_settings
                    ),
                ],
                wrap=True, spacing=8,
            ),
            copy_fields_status,
        ],
        spacing=10, tight=True,
    )
    apply_client_copy_fields(saved_copy_fields)

    # v0.2.57: FBR Client date entry/display format and the e-mail generator
    # template/domain. Dates stay ISO in the database; only form/card display
    # and manual parsing follow this pattern.
    saved_client_formats = get_client_format_settings()
    client_format_status = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="client_format_status",
    )
    client_format_example = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="client_format_example",
    )
    _custom_date_label = "Custom pattern…"
    _custom_domain_label = "Custom provider…"
    _date_preset_labels = list(CLIENT_DATE_FORMAT_PRESETS)
    _saved_date_format = saved_client_formats["date_format"]
    _matched_date_label = next(
        (
            label for label, pattern in CLIENT_DATE_FORMAT_PRESETS.items()
            if pattern == _saved_date_format
        ),
        None,
    )
    client_date_format_dropdown = ft.Dropdown(
        label="Client date format",
        value=_matched_date_label or _custom_date_label,
        options=[
            ft.dropdown.Option(label) for label in _date_preset_labels
        ] + [ft.dropdown.Option(_custom_date_label)],
        data="client_date_format_preset",
    )
    client_date_custom_field = ft.TextField(
        label="Custom date pattern",
        value="" if _matched_date_label else _saved_date_format,
        hint_text="e.g. %d-%m-%Y",
        helper="%d day · %m month · %Y year · %y 2-digit year · %b/%B month name",
        visible=not _matched_date_label,
        data="client_date_format_custom",
    )
    client_email_template_field = ft.TextField(
        label="Email local-part template",
        value=saved_client_formats["email_template"],
        hint_text="{name}.{cnic_last4}",
        helper=(
            "Placeholders: "
            + ", ".join(f"{{{name}}}" for name in CLIENT_EMAIL_PLACEHOLDERS)
        ),
        data="client_email_template",
    )
    _provider_list = list(CLIENT_EMAIL_PROVIDERS)
    _saved_domain = saved_client_formats["email_domain"]
    _matched_domain = _saved_domain if _saved_domain in _provider_list else None
    client_email_domain_dropdown = ft.Dropdown(
        label="Email provider / domain",
        value=_matched_domain or _custom_domain_label,
        options=[
            ft.dropdown.Option(domain) for domain in _provider_list
        ] + [ft.dropdown.Option(_custom_domain_label)],
        data="client_email_domain_preset",
    )
    client_email_domain_field = ft.TextField(
        label="Custom domain",
        value="" if _matched_domain else _saved_domain,
        hint_text="e.g. company.com.pk",
        visible=not _matched_domain,
        data="client_email_domain_custom",
    )

    def _selected_date_pattern() -> str:
        label = client_date_format_dropdown.value
        if label in CLIENT_DATE_FORMAT_PRESETS:
            return CLIENT_DATE_FORMAT_PRESETS[label]
        return (client_date_custom_field.value or "").strip()

    def _selected_email_domain() -> str:
        value = client_email_domain_dropdown.value
        if value in CLIENT_EMAIL_PROVIDERS:
            return value
        return (client_email_domain_field.value or "").strip()

    def _refresh_client_format_preview() -> None:
        """Show an example date/e-mail using the currently selected values."""
        pattern = _selected_date_pattern()
        date_example = (
            format_client_date(date.today(), pattern=pattern)
            if pattern else "(enter a date pattern)"
        )
        if client_date_format_dropdown.value == _custom_date_label:
            client_date_custom_field.visible = True
        else:
            client_date_custom_field.visible = False
        if client_email_domain_dropdown.value == _custom_domain_label:
            client_email_domain_field.visible = True
        else:
            client_email_domain_field.visible = False
        try:
            email_example = generate_client_email(
                name="Ali Raza",
                father_name="Muhammad Raza",
                referred_by="Office",
                cnic="35201-1234567-1",
                template=client_email_template_field.value or "",
                domain=_selected_email_domain(),
            )
        except ClientFormatError as exc:
            client_format_example.value = (
                f"Example date: {date_example}  ·  Email: {exc}"
            )
            client_format_example.color = "#B45309"
        else:
            client_format_example.value = (
                f"Example date: {date_example}  ·  Example email: {email_example}"
            )
            client_format_example.color = "#475569"

    def _apply_client_format_values(values: dict[str, str]) -> None:
        matched = next(
            (
                label for label, pattern in CLIENT_DATE_FORMAT_PRESETS.items()
                if pattern == values["date_format"]
            ),
            None,
        )
        client_date_format_dropdown.value = matched or _custom_date_label
        client_date_custom_field.value = "" if matched else values["date_format"]
        client_email_template_field.value = values["email_template"]
        domain = values["email_domain"]
        client_email_domain_dropdown.value = (
            domain if domain in CLIENT_EMAIL_PROVIDERS else _custom_domain_label
        )
        client_email_domain_field.value = (
            "" if domain in CLIENT_EMAIL_PROVIDERS else domain
        )
        _refresh_client_format_preview()

    def _date_format_changed(_e=None) -> None:
        _refresh_client_format_preview()
        page.update()

    client_date_format_dropdown.on_select = _date_format_changed
    client_email_domain_dropdown.on_select = _date_format_changed
    client_email_template_field.on_change = _date_format_changed
    client_date_custom_field.on_change = _date_format_changed
    client_email_domain_field.on_change = _date_format_changed

    def save_client_format_settings(_) -> None:
        try:
            saved = set_client_format_settings({
                "date_format": _selected_date_pattern(),
                "email_template": client_email_template_field.value or "",
                "email_domain": _selected_email_domain(),
            })
        except SettingsError as exc:
            client_format_status.value = str(exc)
            client_format_status.color = "#B91C1C"
        else:
            _apply_client_format_values(saved)
            client_format_status.value = (
                "Client date and email settings saved. FBR Clients forms and "
                "cards use them after the page is refreshed."
            )
            client_format_status.color = "#15803D"
        page.update()

    def reset_client_format_settings_clicked(_) -> None:
        saved = reset_client_format_settings()
        _apply_client_format_values(saved)
        client_format_status.value = (
            "Client date and email settings reset: ISO dates, "
            "{name}.{cnic_last4} template, and gmail.com."
        )
        client_format_status.color = "#15803D"
        page.update()

    _refresh_client_format_preview()

    client_format_card = ft.Column(
        controls=[
            ft.Text(
                "Choose how dates are typed and shown on FBR Clients forms and "
                "cards. Stored dates remain ISO, so changing this format never "
                "rewrites existing records.",
                size=12, color="#64748B",
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(client_date_format_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 4}),
                    ft.Container(client_date_custom_field,
                                 col={"xs": 12, "sm": 6, "md": 8}),
                ],
                run_spacing=10,
            ),
            ft.Text(
                "Describe the email auto-generate button. The template is the "
                "part before @; use name/father/referrer/CNIC placeholders and "
                "any fixed text. The provider may be a preset or your own domain.",
                size=12, color="#64748B",
            ),
            ft.ResponsiveRow(
                [ft.Container(client_email_template_field,
                              col={"xs": 12, "md": 12})],
                run_spacing=10,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(client_email_domain_dropdown,
                                 col={"xs": 12, "sm": 6, "md": 5}),
                    ft.Container(client_email_domain_field,
                                 col={"xs": 12, "sm": 6, "md": 7}),
                ],
                run_spacing=10,
            ),
            client_format_example,
            ft.ResponsiveRow(
                [
                    ft.Container(
                        ft.Button(
                            "Save client date/email settings",
                            on_click=save_client_format_settings,
                        ),
                        col={"xs": 12, "sm": 6, "md": 4},
                    ),
                    ft.Container(
                        ft.OutlinedButton(
                            "Reset client date/email settings",
                            on_click=reset_client_format_settings_clicked,
                        ),
                        col={"xs": 12, "sm": 6, "md": 4},
                    ),
                ],
                run_spacing=8,
            ),
            client_format_status,
        ],
        spacing=10, tight=True,
    )

    guide_card = ft.Column(
        controls=[
            ft.Text(
                "Guide & Reference: How to write and use Custom Registry Fee Formulas in the Land Office application.",
                size=13,
                weight=ft.FontWeight.BOLD,
                color="#1E293B",
            ),
            ft.Text(
                "Custom formulas allow calculating dynamic registry expenses, stamp duties, PLRA fees, and mutation charges "
                "based on property valuation and land area.",
                size=12,
                color="#64748B",
            ),
            ft.Container(
                ft.Column([
                    ft.Text("1. Available Variables", size=13, weight=ft.FontWeight.BOLD, color="#334155"),
                    ft.Text("• area: Area in Marlas", size=12),
                    ft.Text("• area_marla: Explicit area in Marlas", size=12),
                    ft.Text("• area_kanal: Area in Kanals (1 Kanal = 20 Marlas)", size=12),
                    ft.Text("• area_acre: Area in Acres (1 Acre = 8 Kanals / 160 Marlas)", size=12),
                    ft.Text("• area_square_feet: Total land area in square feet", size=12),
                    ft.Text("• dc_value: Calculated DC Valuation (PKR)", size=12),
                    ft.Text("• fbr_value: Calculated FBR Valuation (PKR)", size=12),
                    ft.Text("• property_value: Full calculated property value (PKR)", size=12),
                    ft.Text("• transferred_value: Transferred consideration value (PKR)", size=12),
                    ft.Text("• registry_written_value: Declared/written deed amount (PKR)", size=12),
                    ft.Text("• building_material_value: Constructed structure value (PKR)", size=12),
                    ft.Text("• Custom fields: Any custom numeric field defined under Manage custom fields (e.g. plot_count, surcharge)", size=12, italic=True),
                ], spacing=4),
                padding=10, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
            ),
            ft.Container(
                ft.Column([
                    ft.Text("2. Operators & Syntax", size=13, weight=ft.FontWeight.BOLD, color="#334155"),
                    ft.Text("• Arithmetic: + (addition), - (subtraction), * (multiplication), / (division)", size=12),
                    ft.Text("• Grouping: Parentheses ( ) to group operations, e.g. (dc_value + 1000) * 2%", size=12),
                    ft.Text("• Percentages: Use % sign directly (e.g. 2.5%, 0.1%, 1%), equivalent to multiplying by rate / 100", size=12),
                    ft.Text("• Slabs / Conditionals: Python ternary syntax is supported:", size=12),
                    ft.Text("    fixed_amount if condition else rate_or_formula", size=12, color="#0369A1"),
                    ft.Text("    Example: 3300 if dc_value < 3000000 else dc_value * 0.1%", size=12, color="#0369A1"),
                    ft.Text("• Capping: min(value, cap) or max(value, floor)", size=12),
                ], spacing=4),
                padding=10, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
            ),
            ft.Container(
                ft.Column([
                    ft.Text("3. Step-by-Step Practical Examples", size=13, weight=ft.FontWeight.BOLD, color="#334155"),
                    ft.Text("Example A — Percentage with Base Surcharge:", weight=ft.FontWeight.W_500, size=12),
                    ft.Text("    transferred_value * 2% + 500", size=12, color="#0F766E"),
                    ft.Text("Example B — Per-Kanal Rate with Flat Registration Fee:", weight=ft.FontWeight.W_500, size=12),
                    ft.Text("    area_kanal * 1200 + 2000", size=12, color="#0F766E"),
                    ft.Text("Example C — Surcharge with Maximum Cap (e.g. Capped at 50,000 PKR):", weight=ft.FontWeight.W_500, size=12),
                    ft.Text("    min(transferred_value * 1%, 50000)", size=12, color="#0F766E"),
                    ft.Text("Example D — PLRA Official Fee Slab:", weight=ft.FontWeight.W_500, size=12),
                    ft.Text("    3300 if dc_value < 3000000 else dc_value * 0.1%", size=12, color="#0F766E"),
                ], spacing=4),
                padding=10, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
            ),
            ft.Container(
                ft.Column([
                    ft.Text("4. Eligibility Conditions (Optional JSON)", size=13, weight=ft.FontWeight.BOLD, color="#334155"),
                    ft.Text("Formulas can be limited to specific locations or transactions by setting conditions in JSON:", size=12),
                    ft.Text("    {\"when\": {\"mauza\": \"Chak 1\", \"transaction_type\": \"sale\"}}", size=12, color="#B45309"),
                    ft.Text("Leave blank to apply to all calculations in the jurisdiction.", size=12, color="#64748B"),
                ], spacing=4),
                padding=10, bgcolor="#F8FAFC", border=ft.Border.all(1, "#E2E8F0"), border_radius=8,
            ),
        ],
        spacing=10,
        tight=True,
    )

    # v0.2.53: persistent defaults for new Naqsha previews and the shared
    # rounding preference. These only affect new previews; saved khewat records
    # keep the rounding snapshot stored with them.
    saved_preview_defaults = get_naqsha_preview_defaults()
    saved_rounding = get_rounding_options()
    saved_header_templates = get_naqsha_header_templates()
    naqsha_status = ft.Text(
        "", size=12, color="#475569", selectable=True,
        data="naqsha_settings_status",
    )
    naqsha_totals_unit = ft.Dropdown(
        label="Defaults · land/owner totals unit",
        value=saved_preview_defaults["totals_unit"],
        options=[
            ft.dropdown.Option(key, AREA_UNIT_LABELS[key])
            for key in AREA_UNITS
        ],
    )
    naqsha_share_unit = ft.Dropdown(
        label="Defaults · corrected share unit",
        value=saved_preview_defaults["share_unit"],
        options=[
            ft.dropdown.Option(key, AREA_UNIT_LABELS[key])
            for key in AREA_UNITS
        ],
    )
    naqsha_numerator_source = ft.Dropdown(
        label="Defaults · share numerator source",
        value=saved_preview_defaults["numerator_source"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in NUMERATOR_SOURCE_LABELS.items()
        ],
    )
    naqsha_denominator_source = ft.Dropdown(
        label="Defaults · share denominator source",
        value=saved_preview_defaults["denominator_source"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in DENOMINATOR_SOURCE_LABELS.items()
        ],
    )
    naqsha_show_unit = ft.Checkbox(
        label="Show the selected unit beside preview totals",
        value=bool(saved_preview_defaults["show_totals_unit"]),
        data="naqsha_show_totals_unit",
    )
    naqsha_apply_on_clear = ft.Checkbox(
        label="Restore these defaults when loaded Naqsha data is cleared",
        value=bool(saved_preview_defaults["apply_defaults_on_clear"]),
        data="naqsha_apply_defaults_on_clear",
    )
    naqsha_direction = ft.Dropdown(
        label="Layout direction",
        value=saved_preview_defaults["direction"],
        options=[
            ft.dropdown.Option(key, label)
            for key, label in NAQSHA_DIRECTION_LABELS.items()
        ],
        data="naqsha_direction",
    )
    naqsha_land_header = ft.TextField(
        label="Land table header rows (optional)",
        value=format_naqsha_header_rows(saved_header_templates["land"]),
        multiline=True, min_lines=2, max_lines=8,
        hint_text="Khewat ^2 | Khatoni ^2 | Land details ~4",
        data="naqsha_land_header_rows",
    )
    naqsha_owner_header = ft.TextField(
        label="Owner table header rows (optional)",
        value=format_naqsha_header_rows(saved_header_templates["owner"]),
        multiline=True, min_lines=2, max_lines=8,
        hint_text="Owner ^2 | Hissa ^2 | Raqba ~*",
        data="naqsha_owner_header_rows",
    )
    naqsha_header_help = ft.Text(
        "One line per header row; separate cells with |. Add ~N for a "
        "colspan, ~* for all remaining columns, and ^N for a rowspan. "
        "Uncovered columns keep their normal labels. Placeholders: "
        "{province}, {district}, {tehsil}, {qanoongoi}, {mauza}, "
        "{khewat_no}, {khatoni_no}, {land_total}, {owner_total}, {checkage}.",
        size=11, color="#64748B", selectable=True,
    )
    naqsha_rounding_scope = ft.Dropdown(
        label="Default rounding scope",
        value=saved_rounding["scope"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in ROUNDING_SCOPE_LABELS.items()
        ],
    )
    naqsha_rounding_precision = ft.Dropdown(
        label="Default rounding precision",
        value=saved_rounding["precision_mode"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in PRECISION_MODE_LABELS.items()
        ],
    )
    naqsha_rounding_method = ft.Dropdown(
        label="Default rounding method",
        value=saved_rounding["method"],
        options=[
            ft.dropdown.Option(key, text)
            for key, text in ROUNDING_METHOD_LABELS.items()
        ],
    )
    naqsha_rounding_decimals = ft.Dropdown(
        label="Default rounding decimals",
        value=str(saved_rounding["decimals"]),
        options=[ft.dropdown.Option(str(value), str(value)) for value in range(7)],
    )
    naqsha_rounding_columns: dict[str, dict[str, ft.Dropdown]] = {}
    naqsha_rounding_rows: list[ft.Control] = []
    for column, column_label in ROUNDING_COLUMNS.items():
        column_values = saved_rounding["columns"][column]
        method_control = ft.Dropdown(
            label=f"{column_label} method",
            value=column_values["method"],
            options=[
                ft.dropdown.Option(key, text)
                for key, text in ROUNDING_METHOD_LABELS.items()
            ],
        )
        decimals_control = ft.Dropdown(
            label=f"{column_label} decimals",
            value=str(column_values["decimals"]),
            options=[ft.dropdown.Option(str(value), str(value)) for value in range(7)],
        )
        naqsha_rounding_columns[column] = {
            "method": method_control, "decimals": decimals_control,
        }
        naqsha_rounding_rows.append(ft.ResponsiveRow(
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
    naqsha_rounding_column_container = ft.Column(
        controls=naqsha_rounding_rows, spacing=6,
        visible=saved_rounding["precision_mode"] == "per_column",
    )
    naqsha_rounding_note = ft.Text(
        "", size=11, color="#64748B", selectable=True,
    )

    def _naqsha_decimals(control: ft.Dropdown) -> int:
        try:
            return max(0, min(6, int(control.value or 2)))
        except (TypeError, ValueError):
            return 2

    def _naqsha_rounding_values() -> dict[str, Any]:
        return normalize_rounding_options({
            "scope": naqsha_rounding_scope.value or "display_checkage",
            "precision_mode": (
                naqsha_rounding_precision.value or "global"
            ),
            "method": naqsha_rounding_method.value or "none",
            "decimals": _naqsha_decimals(naqsha_rounding_decimals),
            "columns": {
                column: {
                    "method": controls["method"].value or "none",
                    "decimals": _naqsha_decimals(controls["decimals"]),
                }
                for column, controls in naqsha_rounding_columns.items()
            },
        })

    def refresh_naqsha_rounding_visibility(_=None) -> None:
        mode = naqsha_rounding_precision.value or "global"
        source_method = naqsha_rounding_method.value or "none"
        source_decimals = _naqsha_decimals(naqsha_rounding_decimals)
        if mode == "per_column":
            for controls in naqsha_rounding_columns.values():
                if (controls["method"].value or "none") == "none":
                    controls["method"].value = source_method
                    controls["decimals"].value = str(source_decimals)
        naqsha_rounding_method.visible = mode != "per_column"
        naqsha_rounding_decimals.visible = mode == "global"
        naqsha_rounding_column_container.visible = mode == "per_column"
        if mode == "per_column":
            naqsha_rounding_note.value = (
                "Each area column uses its own method and decimals. A totals "
                "method of 'none' inherits matching land/owner Raqba rounding; "
                "differing precision leaves totals exact."
            )
        else:
            naqsha_rounding_note.value = (
                "Rounding applies to new previews only. Saved khewat records "
                "retain their original rounding snapshot."
            )
        page.update()

    def apply_naqsha_controls(
        defaults: dict[str, Any],
        rounding: dict[str, Any],
        header_templates: dict[str, list[list[dict[str, Any]]]],
    ) -> None:
        naqsha_totals_unit.value = defaults["totals_unit"]
        naqsha_share_unit.value = defaults["share_unit"]
        naqsha_numerator_source.value = defaults["numerator_source"]
        naqsha_denominator_source.value = defaults["denominator_source"]
        naqsha_show_unit.value = bool(defaults["show_totals_unit"])
        naqsha_apply_on_clear.value = bool(defaults["apply_defaults_on_clear"])
        naqsha_direction.value = defaults["direction"]
        naqsha_land_header.value = format_naqsha_header_rows(
            header_templates["land"]
        )
        naqsha_owner_header.value = format_naqsha_header_rows(
            header_templates["owner"]
        )
        naqsha_rounding_scope.value = rounding["scope"]
        naqsha_rounding_precision.value = rounding["precision_mode"]
        naqsha_rounding_method.value = rounding["method"]
        naqsha_rounding_decimals.value = str(rounding["decimals"])
        for column, controls in naqsha_rounding_columns.items():
            values = rounding["columns"][column]
            controls["method"].value = values["method"]
            controls["decimals"].value = str(values["decimals"])
        refresh_naqsha_rounding_visibility()

    def save_naqsha_settings(_=None) -> None:
        defaults = normalize_naqsha_preview_defaults({
            "totals_unit": naqsha_totals_unit.value,
            "share_unit": naqsha_share_unit.value,
            "numerator_source": naqsha_numerator_source.value,
            "denominator_source": naqsha_denominator_source.value,
            "show_totals_unit": bool(naqsha_show_unit.value),
            "apply_defaults_on_clear": bool(naqsha_apply_on_clear.value),
            "direction": naqsha_direction.value,
        })
        rounding = _naqsha_rounding_values()
        try:
            header_templates = normalize_naqsha_header_templates({
                "land": parse_naqsha_header_rows(
                    naqsha_land_header.value or ""
                ),
                "owner": parse_naqsha_header_rows(
                    naqsha_owner_header.value or ""
                ),
            })
        except NaqshaError as exc:
            naqsha_status.value = (
                f"Could not save Naqsha defaults: {exc}"
            )
            naqsha_status.color = "#B91C1C"
            page.update()
            return
        # Every value is normalized/validated before the first write so an
        # invalid header row cannot leave half-updated preferences behind.
        set_naqsha_preview_defaults(defaults)
        save_rounding_options(rounding)
        set_naqsha_header_templates(header_templates)
        apply_naqsha_controls(defaults, rounding, header_templates)
        naqsha_status.value = (
            "Naqsha preview defaults saved. New previews use these units, "
            "sources, direction, header rows, labels, and rounding; saved "
            "records are unchanged."
        )
        naqsha_status.color = "#15803D"
        page.update()

    def reset_naqsha_settings(_=None) -> None:
        defaults = reset_naqsha_preview_defaults()
        rounding = save_rounding_options(DEFAULT_NAQSHA_ROUNDING)
        header_templates = reset_naqsha_header_templates()
        apply_naqsha_controls(defaults, rounding, header_templates)
        naqsha_status.value = (
            "Naqsha preview defaults reset to marla, exact totals, unit "
            "labels on, LTR direction, and automatic headers. Saved khewat "
            "records were not changed."
        )
        naqsha_status.color = "#15803D"
        page.update()

    naqsha_rounding_precision.on_change = refresh_naqsha_rounding_visibility
    refresh_naqsha_rounding_visibility()
    naqsha_card = ft.Column(
        controls=[
            ft.Text(
                "These defaults apply when a new Naqsha preview is opened. "
                "Totals remain exact in marla internally; the selected unit "
                "only controls how they are displayed. Khewat/Khatoni/Square/"
                "Killa identifiers are never rounded. Direction and merged "
                "header rows apply to the preview, Alif dialog, saved-record "
                "view, and PDF; each saved Alif snapshot keeps the direction "
                "and header rows that were active when it was created.",
                size=12, color="#64748B",
            ),
            ft.Text("Totals and shares", size=12, weight=ft.FontWeight.W_500,
                    color="#334155"),
            ft.ResponsiveRow(
                [
                    ft.Container(naqsha_totals_unit,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(naqsha_share_unit,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(naqsha_numerator_source,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(naqsha_denominator_source,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            naqsha_show_unit,
            naqsha_apply_on_clear,
            ft.Text("Layout", size=12, weight=ft.FontWeight.W_500,
                    color="#334155"),
            naqsha_direction,
            ft.Text(
                "Custom merged header rows (optional)", size=12,
                weight=ft.FontWeight.W_500, color="#334155",
            ),
            naqsha_header_help,
            ft.ResponsiveRow(
                [
                    ft.Container(naqsha_land_header,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(naqsha_owner_header,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            ft.Text("Default rounding", size=12, weight=ft.FontWeight.W_500,
                    color="#334155"),
            ft.ResponsiveRow(
                [
                    ft.Container(naqsha_rounding_scope,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(naqsha_rounding_precision,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            ft.ResponsiveRow(
                [
                    ft.Container(naqsha_rounding_method,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                    ft.Container(naqsha_rounding_decimals,
                                 col={"xs": 12, "sm": 6, "md": 6}),
                ],
                run_spacing=10,
            ),
            naqsha_rounding_column_container,
            naqsha_rounding_note,
            ft.ResponsiveRow(
                [
                    ft.Container(
                        ft.Button("Save Naqsha defaults",
                                  on_click=save_naqsha_settings),
                        col={"xs": 12, "sm": 6, "md": 4},
                    ),
                    ft.Container(
                        ft.OutlinedButton("Reset Naqsha defaults",
                                          on_click=reset_naqsha_settings),
                        col={"xs": 12, "sm": 6, "md": 4},
                    ),
                ],
                run_spacing=8,
            ),
            naqsha_status,
        ],
        spacing=10, tight=True,
    )

    # v0.2.81: a build profile that locks or hides a page also hides the
    # Settings categories that only configure that page. The user cannot
    # reach the related feature anywhere else, so showing its settings would
    # be misleading.
    show_clients_settings = build_profile.page_available("clients")
    show_valuation_settings = build_profile.page_available("valuation")
    show_naqsha_settings = build_profile.page_available("naqsha")
    show_files_settings = (
        build_profile.feature_enabled("imports")
        or build_profile.feature_enabled("exports")
    )

    restricted_categories: list[str] = []
    if not show_database:
        restricted_categories.append("Database")
    if not show_files_settings:
        restricted_categories.append("Files")
    if not show_backup:
        restricted_categories.append("Automatic backups")
    if not show_clients_settings:
        restricted_categories.append("FBR Clients")
    if not show_valuation_settings:
        restricted_categories.append("Rate cards and Valuation")
    if not show_naqsha_settings:
        restricted_categories.append("Naqsha")

    controls: list[ft.Control] = [
        ft.Text("Settings", size=25, weight=ft.FontWeight.BOLD),
        ft.Text(
            "Application preferences in collapsible categories. Open a "
            "category, change what you need; saved preferences keep "
            "between launches.",
            color="#64748B",
        ),
    ]
    if restricted_categories:
        controls.append(ft.Container(
            content=ft.Text(
                "This build profile hides settings for: "
                + ", ".join(restricted_categories)
                + ". Rebuild with a profile that opens those pages to change "
                "their preferences.",
                size=12,
                color="#92400E",
            ),
            bgcolor="#FEF3C7",
            padding=10,
            border_radius=8,
        ))

    if show_database:
        controls.append(_category_tile(
            "Database",
            "SQLite file, PostgreSQL, MySQL, SQL Server, or a custom "
            "URL — applied live with Save & connect.",
            database_card,
            # Opened by default so the newest settings area is visible.
            expanded=True,
        ))
    if show_files_settings:
        controls.append(_category_tile(
            "Files — default import / export folder",
            "Where exports go by default, and whether the app asks "
            "before every import/export action.",
            location_card,
        ))
    if show_backup:
        controls.append(_category_tile(
            "Automatic backups",
            "On/off, backup frequency, folder, how many old backups "
            "to keep, a quick manual backup, and safe restore into a "
            "new database (SQLite databases).",
            backup_card,
        ))
    controls.append(_category_tile(
        "Logs — backend errors and crash reports",
        "Rotating error log, automatic crash reports, folder choice, "
        "and a button to open the active log folder.",
        log_card,
    ))
    controls.append(_category_tile(
        "Warnings — missing data and setup checks",
        "Choose which app-wide warnings appear, review current "
        "missing-data/setup findings, and ignore stable warning codes.",
        warning_card,
    ))
    if show_clients_settings:
        controls.append(_category_tile(
            "FBR Clients — direct copy fields",
            "Choose which built-in client fields get a one-click Copy "
            "button, including email, phone, address, CNIC, and password.",
            copy_fields_card,
        ))
        controls.append(_category_tile(
            "FBR Clients — date format and email generator",
            "Choose how dates are typed/shown, and build the auto-generated "
            "email template and provider used by the client form.",
            client_format_card,
        ))
        controls.append(_category_tile(
            "FBR Clients — ATL PSID archive",
            "Set per-record/default expiry, archived-PDF retention, and "
            "run the separate archive cleanup without touching live data.",
            atl_archive_card,
        ))
    if show_valuation_settings:
        controls.append(_category_tile(
            "Rate cards — appearance",
            "Card heading text and the colours used by the DC/FBR "
            "rate list.",
            editor_card,
        ))
        controls.append(_category_tile(
            "Rate cards — shown fields and formulas",
            "Which schedule fields appear on each card, plus formula "
            "lines such as a per-kanal equivalent.",
            content_card,
        ))
        controls.append(_category_tile(
            "Valuation reports — table template and PDF content",
            "Table style, PDF/print sections, charge columns, and "
            "fee-comparison columns. Saved separately from calculations.",
            report_card,
        ))
        controls.append(_category_tile(
            "Valuation estimates — task numbers and naming",
            "Strict reporting mode, automatic task numbers, and token-based "
            "estimate names using task, date, time, waseeka, and registry area.",
            naming_card,
        ))
    if show_naqsha_settings:
        controls.append(_category_tile(
            "Naqsha — preview defaults",
            "Default totals/share units, share sources, unit labels, "
            "clear behavior, and rounding for new Naqsha previews.",
            naqsha_card,
        ))
    if show_valuation_settings:
        controls.append(_category_tile(
            "Custom registry formulas — user guide",
            "How to write formula expressions, available variables (area, DC/FBR values), percentage syntax, and conditional slabs.",
            guide_card,
        ))
    controls.append(ft.Divider())
    # v0.2.75: inconspicuous registration target (20 clicks in 20s).
    controls.append(_registration_click_target(page))

    return ft.Column(
        controls=controls,
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )
