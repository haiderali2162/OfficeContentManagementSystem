"""Settings-page tests for rate-card appearance customization."""

import asyncio
from pathlib import Path

import flet as ft
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core import build_profile
from core.database import Base
from services import (
    backup_service,
    logging_service,
    naqsha_service,
    settings_service,
    setup_warning_service,
)
from ui.pages import settings


class FakePage:
    def __init__(self):
        self.services = []
        self.dialogs = []

    def update(self):
        pass

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def pop_dialog(self):
        if self.dialogs:
            self.dialogs.pop()

    def run_task(self, handler, *args):
        """Run the page's background coroutine synchronously in tests."""
        return asyncio.run(handler(*args))


def _walk(control):
    yield control
    for child in getattr(control, "controls", []) or []:
        yield from _walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from _walk(content)


@pytest.fixture
def settings_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'settings_page.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated_sessions = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(settings_service, "SessionLocal", isolated_sessions)
    # v0.2.30: the warning card reads the same temporary database during page
    # construction; never let it touch the live office database.
    monkeypatch.setattr(
        setup_warning_service, "SessionLocal", isolated_sessions
    )
    # v0.2.32: the new ATL archive tile must not create the real archive
    # database while a settings-page test builds the page.
    monkeypatch.setattr(settings, "archive_summary", lambda: {"rows": 0})
    try:
        yield isolated_sessions
    finally:
        engine.dispose()


def _field(root, label):
    return next(
        control for control in _walk(root)
        if isinstance(control, ft.TextField) and control.label == label
    )


def _button(root, text):
    return next(
        control for control in _walk(root)
        if isinstance(control, (ft.Button, ft.OutlinedButton))
        and control.content == text
    )


def _checkbox_by_data(root, data):
    return next(
        control for control in _walk(root)
        if isinstance(control, ft.Checkbox) and control.data == data
    )


def _dropdown_by_label(root, label):
    return next(
        control for control in _walk(root)
        if isinstance(control, ft.Dropdown) and control.label == label
    )


def _preview_heading(root):
    for control in _walk(root):
        value = (control.value or "") if isinstance(control, ft.Text) else ""
        if (
            "Sample Mauza" in value
            and not value.startswith(("urban", "Residential"))
        ):
            return control
    raise StopIteration("Preview heading not found")


def test_settings_page_renders_defaults_and_preview(settings_database):
    root = settings.build_settings_page(FakePage())

    assert _field(root, "Card heading template").value == (
        "{schedule} · {land_type} schedule · {location}"
    )
    assert _field(root, "Card background").value == "#FFFFFF"
    assert _field(root, "Card border").value == "#E2E8F0"
    assert _field(root, "Heading text").value == "#0F172A"
    assert _field(root, "Body text").value == "#475569"
    assert _preview_heading(root).value == "DC · Urban schedule · Sample Mauza"


def test_settings_page_preview_updates_and_save_persists(settings_database):
    page = FakePage()
    root = settings.build_settings_page(page)
    heading = _field(root, "Card heading template")
    background = _field(root, "Card background")

    heading.value = "{schedule} · {land_type} - {location} ({year})"
    background.value = "#fff8e7"
    heading.on_change(None)
    assert _preview_heading(root).value == "DC · Urban - Sample Mauza (2025)"

    _button(root, "Save appearance").on_click(None)

    saved = settings_service.get_card_appearance()
    assert saved["heading_template"] == "{schedule} · {land_type} - {location} ({year})"
    assert saved["background_color"] == "#FFF8E7"
    assert any(
        "saved" in (control.value or "").lower()
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )


def test_card_content_editor_saves_fields_and_formula_lines(settings_database):
    page = FakePage()
    root = settings.build_settings_page(page)
    checkboxes = [
        control
        for control in _walk(root)
        if isinstance(control, ft.Checkbox)
        and control.label in ("Rate (value + unit)", "Classification")
    ]
    assert checkboxes, "Card content checkboxes must be offered"
    for checkbox in checkboxes:
        checkbox.value = True

    _button(root, "Add formula line").on_click(None)
    _field(root, "Formula 1 label").value = "Per 1 kanal"
    _field(root, "Expression").value = "{rate_value} * 20"
    _field(root, "Expression").on_change(None)

    _button(root, "Save content").on_click(None)

    saved = settings_service.get_card_fields()
    assert saved["fields"] == [
        "classification", "rate",
    ] or saved["fields"] == ["rate", "classification"]
    assert saved["formulas"] == [
        {"label": "Per 1 kanal", "expression": "{rate_value} * 20"}
    ]
    # The preview must show a computed result, not just the stored formula.
    assert any(
        "Per 1 kanal: 250005" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_card_content_editor_blocks_invalid_formula(settings_database):
    root = settings.build_settings_page(FakePage())
    _button(root, "Add formula line").on_click(None)
    _field(root, "Formula 1 label").value = "Broken"
    _field(root, "Expression").value = "{rate_value} ** 2"

    _button(root, "Save content").on_click(None)

    assert settings_service.get_card_fields() == {"fields": [], "formulas": []}
    assert any(
        "Card formula problem" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_card_content_reset_restores_built_in_layout(settings_database):
    settings_service.set_card_fields({
        "fields": ["rate"],
        "formulas": [{"label": "X", "expression": "{rate_value}"}],
    })
    root = settings.build_settings_page(FakePage())

    _button(root, "Reset to built-in layout").on_click(None)

    assert settings_service.get_card_fields() == {"fields": [], "formulas": []}
    card_field_labels = set(settings_service.CARD_BODY_FIELD_LABELS.values())
    assert all(
        checkbox.value is False
        for checkbox in _walk(root)
        if isinstance(checkbox, ft.Checkbox)
        and checkbox.label in card_field_labels
    )
    assert any(
        "built-in layout" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_settings_page_offers_restore_from_backup_list(settings_database, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    backup_name = "land_office_backup_20260101_120000.sqlite3"
    (folder / backup_name).write_bytes(b"not opened by the UI test")

    backup_service.save_backup_settings(
        enabled=False, frequency_hours=24, location=str(folder), keep_count=5,
    )
    root = settings.build_settings_page(FakePage())

    assert _button(root, "Restore selected backup")
    dropdown = next(
        control for control in _walk(root)
        if isinstance(control, ft.Dropdown)
        and control.label == "Restore from backup"
    )
    assert [option.text for option in dropdown.options] == [backup_name]
    assert dropdown.value == str(folder / backup_name)


def test_settings_page_validation_blocks_invalid_colour(settings_database):
    root = settings.build_settings_page(FakePage())
    background = _field(root, "Card background")
    background.value = "orange"

    _button(root, "Save appearance").on_click(None)

    assert settings_service.get_card_appearance() == settings_service.DEFAULT_CARD_APPEARANCE
    status = next(
        control for control in _walk(root)
        if isinstance(control, ft.Text)
        and "hex colour" in (control.value or "")
    )
    assert status.color == "#B91C1C"


def test_settings_page_reset_restores_defaults(settings_database):
    settings_service.set_card_appearance({
        "heading_template": "{schedule} - {location}",
        "background_color": "#000000",
    })
    root = settings.build_settings_page(FakePage())
    assert _field(root, "Card background").value == "#000000"

    _button(root, "Reset to defaults").on_click(None)

    assert _field(root, "Card background").value == "#FFFFFF"
    assert _field(root, "Card heading template").value == (
        "{schedule} · {land_type} schedule · {location}"
    )
    assert settings_service.get_card_appearance() == settings_service.DEFAULT_CARD_APPEARANCE


def test_settings_page_renders_saved_default_folder(settings_database, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    settings_service.set_default_file_location(str(folder))

    root = settings.build_settings_page(FakePage())

    assert _field(root, "Default import/export folder").value == str(
        folder.resolve()
    )


def test_settings_page_saves_and_clears_default_folder(settings_database, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()
    root = settings.build_settings_page(FakePage())
    field = _field(root, "Default import/export folder")
    assert field.value == ""

    field.value = str(folder)
    _button(root, "Save folder").on_click(None)

    assert settings_service.get_default_file_location() == str(folder.resolve())
    assert any(
        "Default folder saved" in (control.value or "")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )

    _button(root, "Clear default").on_click(None)

    assert settings_service.get_default_file_location() == ""
    assert field.value == ""


def test_settings_page_rejects_a_missing_default_folder(settings_database, tmp_path):
    root = settings.build_settings_page(FakePage())
    field = _field(root, "Default import/export folder")
    field.value = str(tmp_path / "missing")

    _button(root, "Save folder").on_click(None)

    assert settings_service.get_default_file_location() == ""
    assert any(
        "does not exist" in (control.value or "")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )


def test_settings_page_browse_uses_the_folder_picker(
    settings_database, tmp_path, monkeypatch
):
    calls = []

    class FakePicker:
        async def get_directory_path(self, **kwargs):
            calls.append(kwargs)
            return str(tmp_path)

    monkeypatch.setattr(ft, "FilePicker", FakePicker)
    page = FakePage()
    root = settings.build_settings_page(page)

    asyncio.run(_button(root, "Browse folder").on_click())

    assert _field(root, "Default import/export folder").value == str(tmp_path)
    assert calls[0]["initial_directory"] is None
    assert any(
        "Folder selected" in (control.value or "")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )


def test_settings_page_renders_custom_formulas_guide(settings_database):
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "Custom registry formulas — user guide" in titles


def test_report_settings_save_persists_template_sections_and_columns(settings_database):
    root = settings.build_settings_page(FakePage())
    _dropdown_by_label(root, "Table template").value = "slate"
    _checkbox_by_data(root, "report_section:warnings").value = False
    _checkbox_by_data(root, "report_charge_column:source").value = False
    _checkbox_by_data(root, "report_comparison_column:difference").value = False

    _button(root, "Save report settings").on_click(None)

    template = settings_service.get_valuation_table_template()
    options = settings_service.get_valuation_report_options()
    assert template["id"] == "slate"
    assert "warnings" not in options["sections"]
    assert "source" not in options["charge_columns"]
    assert "difference" not in options["comparison_columns"]
    assert any(
        "Report settings saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )
    assert any(
        control.data == "valuation_report_preview"
        for control in _walk(root)
    )


def test_report_settings_reset_restores_template_and_all_options(settings_database):
    settings_service.set_valuation_table_template("compact")
    settings_service.set_valuation_report_options({
        "sections": ["charges"],
        "charge_columns": ["amount", "charge"],
        "comparison_columns": ["written"],
    })
    root = settings.build_settings_page(FakePage())

    _button(root, "Reset report settings").on_click(None)

    assert settings_service.get_valuation_table_template()["id"] == (
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    )
    assert settings_service.get_valuation_report_options() == (
        settings_service.DEFAULT_VALUATION_REPORT_OPTIONS
    )
    assert _dropdown_by_label(root, "Table template").value == (
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    )
    assert _checkbox_by_data(root, "report_section:warnings").value is True
    assert _checkbox_by_data(root, "report_charge_column:source").value is True
    assert _checkbox_by_data(root, "report_comparison_column:difference").value is True


def test_report_settings_blocks_an_empty_section_selection(settings_database):
    root = settings.build_settings_page(FakePage())
    for key in settings_service.REPORT_SECTION_LABELS:
        _checkbox_by_data(root, f"report_section:{key}").value = False

    _button(root, "Save report settings").on_click(None)

    assert settings_service.get_valuation_report_options() == (
        settings_service.DEFAULT_VALUATION_REPORT_OPTIONS
    )
    assert any(
        "at least one section" in (control.value or "").lower()
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_settings_page_has_logs_category(settings_database):
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "Logs — backend errors and crash reports" in titles
    assert _button(root, "Save log settings")
    assert _button(root, "Open log folder")


def test_manual_backup_button_creates_backup_and_reports_success(
    settings_database, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        settings, "create_backup_now",
        lambda: calls.append(True) or {
            "target": "D:/backups/land_office_backup_test.sqlite3",
            "removed_old": [],
            "created_at": "2026-12-18 14:05:00",
        },
    )
    monkeypatch.setattr(settings, "list_backups", lambda _location: [])
    root = settings.build_settings_page(FakePage())

    _button(root, "Back up now").on_click(None)

    assert calls == [True]
    assert any(
        "Backup created: land_office_backup_test.sqlite3 at 2026-12-18 14:05:00"
        in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_open_backup_folder_button_reports_success(
    settings_database, monkeypatch
):
    monkeypatch.setattr(
        settings, "open_backup_folder", lambda: Path("D:/backups")
    )
    root = settings.build_settings_page(FakePage())

    _button(root, "Open backup folder").on_click(None)

    assert any(
        "Opened backup folder" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_estimate_naming_category_saves_strict_mode_and_template(settings_database):
    """v0.2.28 naming controls plus v0.2.29 identity choices persist."""
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "Valuation estimates — task numbers and naming" in titles

    _checkbox_by_data(root, "naming_strict_mode").value = True
    _checkbox_by_data(root, "naming_auto_task_no").value = False
    # v0.2.29: Settings can require any combination of identity fields.
    _checkbox_by_data(root, "naming_required_waseeka_name").value = False
    _checkbox_by_data(root, "naming_required_registry_area").value = True
    _checkbox_by_data(root, "naming_required_client").value = True
    _dropdown_by_label(root, "Estimate name preset").value = "custom_date_time"
    _dropdown_by_label(root, "Estimate name preset").on_change(None)
    _field(root, "Custom naming text").value = "Deed"
    _field(root, "Custom naming text").on_change(None)

    _button(root, "Save estimate naming").on_click(None)

    saved = settings_service.get_estimate_naming()
    assert saved["strict_mode"] is True
    assert saved["auto_task_no"] is False
    assert saved["required_identity_fields"] == [
        "task_no", "registry_area", "client",
    ]
    assert saved["preset"] == "custom_date_time"
    assert saved["template"] == "{custom}_{date}_{time}"
    assert saved["custom_text"] == "Deed"
    assert any(
        "Preview: Deed_" in (control.value or "")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )


def test_estimate_naming_preset_updates_template_and_reset_restores_defaults(settings_database):
    settings_service.set_estimate_naming({
        "strict_mode": True, "auto_task_no": False,
        "preset": "task_only", "template": "{task_no}",
    })
    root = settings.build_settings_page(FakePage())
    assert _field(root, "Estimate naming template").value == "{task_no}"

    preset = _dropdown_by_label(root, "Estimate name preset")
    preset.value = "task_date"
    preset.on_change(None)
    assert _field(root, "Estimate naming template").value == "{task_no}_{date}"

    _button(root, "Reset estimate naming").on_click(None)

    assert settings_service.get_estimate_naming() == (
        settings_service.DEFAULT_ESTIMATE_NAMING
    )
    assert _field(root, "Estimate naming template").value == (
        settings_service.DEFAULT_ESTIMATE_NAMING["template"]
    )
    assert _checkbox_by_data(root, "naming_strict_mode").value is True
    assert _checkbox_by_data(root, "naming_required_waseeka_name").value is True
    assert _checkbox_by_data(root, "naming_required_client").value is False


def test_estimate_naming_blocks_unknown_token_without_saving(settings_database):
    root = settings.build_settings_page(FakePage())
    _field(root, "Estimate naming template").value = "{task_no}_{unknown}"

    _button(root, "Save estimate naming").on_click(None)

    assert settings_service.get_estimate_naming() == (
        settings_service.DEFAULT_ESTIMATE_NAMING
    )
    assert any(
        "Unknown naming token" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_log_settings_save_and_open_folder(settings_database, monkeypatch, tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    reconfigured = []
    opened = []
    monkeypatch.setattr(
        logging_service, "reconfigure_logging",
        lambda: reconfigured.append(True),
    )
    monkeypatch.setattr(
        logging_service, "open_log_folder",
        lambda: opened.append(True) or folder,
    )
    root = settings.build_settings_page(FakePage())
    _field(root, "Log folder (blank = Documents)").value = str(folder)

    _button(root, "Save log settings").on_click(None)

    assert logging_service.get_log_settings() == {
        "enabled": True, "location": str(folder.resolve())
    }
    assert reconfigured

    _button(root, "Open log folder").on_click(None)

    assert opened
    assert any(
        "Opened log folder" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_warning_settings_category_saves_toggles_and_ignored_code(
    settings_database
):
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "Warnings — missing data and setup checks" in titles

    _checkbox_by_data(root, "warning_show_info").value = False
    _checkbox_by_data(root, "warning_check_clients").value = False
    _checkbox_by_data(root, "warning_ignore_no_clients").value = True

    _button(root, "Save warning settings").on_click(None)

    saved = settings_service.get_setup_warning_settings()
    assert saved["enabled"] is True
    assert saved["show_info"] is False
    assert saved["checks"]["clients"] is False
    assert saved["ignored_codes"] == ["no_clients"]
    assert any(
        "Warning settings saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_warning_settings_reset_restores_all_checks(settings_database):
    settings_service.set_setup_warning_settings({
        "enabled": False,
        "show_info": False,
        "checks": {
            key: False for key in settings_service.SETUP_WARNING_CHECK_LABELS
        },
        "ignored_codes": ["no_clients", "no_dc_rates"],
    })
    root = settings.build_settings_page(FakePage())

    _button(root, "Reset warning settings").on_click(None)

    assert settings_service.get_setup_warning_settings() == (
        settings_service.DEFAULT_SETUP_WARNING_SETTINGS
    )
    assert _checkbox_by_data(root, "warning_enabled").value is True
    assert _checkbox_by_data(root, "warning_show_info").value is True
    assert _checkbox_by_data(root, "warning_check_clients").value is True
    assert _checkbox_by_data(root, "warning_ignore_no_clients").value is False
    assert any(
        "Warning settings reset" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_hidden_warning_remains_reviewable_in_settings(settings_database):
    settings_service.set_setup_warning_settings({
        "enabled": False,
        "ignored_codes": ["no_dc_rates"],
    })
    root = settings.build_settings_page(FakePage())

    assert any(
        "No DC schedule rates" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )
    assert _checkbox_by_data(root, "warning_ignore_no_dc_rates").value is True
    assert setup_warning_service.visible_setup_warnings() == []


def test_client_copy_fields_category_offers_and_saves_all_builtin_fields(
    settings_database
):
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "FBR Clients — direct copy fields" in titles
    assert {
        control.data.removeprefix("client_copy_field:")
        for control in _walk(root)
        if isinstance(control, ft.Checkbox)
        and str(control.data).startswith("client_copy_field:")
    } == set(settings_service.CLIENT_COPY_FIELD_LABELS)

    for key in settings_service.DEFAULT_CLIENT_COPY_FIELDS:
        assert _checkbox_by_data(root, f"client_copy_field:{key}").value is True

    _checkbox_by_data(root, "client_copy_field:password").value = False
    _checkbox_by_data(root, "client_copy_field:name").value = True

    _button(root, "Save copy fields").on_click(None)

    assert settings_service.get_client_copy_fields() == [
        "name", "cnic", "phone_number", "email", "address",
    ]
    assert any(
        "Copy fields saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_client_copy_fields_reset_restores_defaults(settings_database):
    settings_service.set_client_copy_fields(["name"])
    root = settings.build_settings_page(FakePage())

    _button(root, "Reset copy fields").on_click(None)

    assert settings_service.get_client_copy_fields() == (
        settings_service.DEFAULT_CLIENT_COPY_FIELDS
    )
    assert _checkbox_by_data(root, "client_copy_field:email").value is True
    assert _checkbox_by_data(root, "client_copy_field:phone_number").value is True
    assert _checkbox_by_data(root, "client_copy_field:name").value is False
    assert any(
        "Copy fields reset" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_client_format_category_offers_defaults_and_saves(settings_database):
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "FBR Clients — date format and email generator" in titles

    date_dropdown = _dropdown_by_label(root, "Client date format")
    assert date_dropdown.value == "YYYY-MM-DD (2026-12-04)"
    template = _field(root, "Email local-part template")
    assert template.value == "{name}.{cnic_last4}"
    domain = _dropdown_by_label(root, "Email provider / domain")
    assert domain.value == "gmail.com"

    date_dropdown.value = "DD-MM-YYYY (04-12-2026)"
    date_dropdown.on_select(None)
    template.value = "lom.{name}.{cnic_last4}"
    domain.value = "Custom provider…"
    domain.on_select(None)
    custom_domain = _field(root, "Custom domain")
    assert custom_domain.visible is True
    custom_domain.value = "company.com.pk"
    custom_domain.on_change(None)

    _button(root, "Save client date/email settings").on_click(None)

    saved = settings_service.get_client_format_settings()
    assert saved["date_format"] == "%d-%m-%Y"
    assert saved["email_template"] == "lom.{name}.{cnic_last4}"
    assert saved["email_domain"] == "company.com.pk"
    assert any(
        "settings saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_client_format_save_blocks_an_invalid_custom_date_pattern(
    settings_database
):
    root = settings.build_settings_page(FakePage())
    date_dropdown = _dropdown_by_label(root, "Client date format")
    date_dropdown.value = "Custom pattern…"
    date_dropdown.on_select(None)
    custom_date = _field(root, "Custom date pattern")
    custom_date.value = "%d-%Y"  # missing a month token

    _button(root, "Save client date/email settings").on_click(None)

    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )
    assert any(
        "one day" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_client_format_reset_restores_defaults(settings_database):
    settings_service.set_client_format_settings({
        "date_format": "%d/%m/%Y",
        "email_template": "office.{cnic_last4}",
        "email_domain": "yopmail.com",
    })
    root = settings.build_settings_page(FakePage())

    _button(root, "Reset client date/email settings").on_click(None)

    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )
    assert _dropdown_by_label(root, "Client date format").value == (
        "YYYY-MM-DD (2026-12-04)"
    )
    assert _dropdown_by_label(root, "Email provider / domain").value == (
        "gmail.com"
    )
    assert _field(root, "Email local-part template").value == (
        "{name}.{cnic_last4}"
    )


def test_atl_psid_archive_category_renders_and_saves_settings(settings_database):
    """v0.2.32: the archive category is editable without touching live data."""
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "FBR Clients — ATL PSID archive" in titles

    enabled = _checkbox_by_data(root, "atl_archive_enabled")
    default_days = _field(
        root, "Default expiry age in days (0 = only per-record dates)"
    )
    retention_days = _field(
        root, "Keep archived PDFs for days (0 = forever)"
    )
    assert enabled.value is False
    assert default_days.value == "0"
    assert retention_days.value == "0"

    enabled.value = True
    default_days.value = "365"
    retention_days.value = "180"
    _button(root, "Save archive settings").on_click(None)

    saved = settings_service.get_atl_psid_archive_settings()
    assert saved["enabled"] is True
    assert saved["default_expiry_days"] == 365
    assert saved["retention_days"] == 180
    assert any(
        "ATL PSID archive settings saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_atl_psid_archive_category_reset_restores_non_destructive_defaults(
    settings_database
):
    settings_service.set_atl_psid_archive_settings({
        "enabled": True, "default_expiry_days": 90, "retention_days": 30,
    })
    root = settings.build_settings_page(FakePage())
    _button(root, "Reset archive settings").on_click(None)

    assert settings_service.get_atl_psid_archive_settings() == (
        settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    )
    assert _checkbox_by_data(root, "atl_archive_enabled").value is False
    assert _field(
        root, "Default expiry age in days (0 = only per-record dates)"
    ).value == "0"


def test_naqsha_preview_defaults_category_renders_saved_values(
    settings_database,
):
    naqsha_service.set_naqsha_preview_defaults({
        "totals_unit": "square_feet",
        "share_unit": "kanal",
        "numerator_source": "owner_total",
        "denominator_source": "selected_land_rows",
        "show_totals_unit": True,
        "apply_defaults_on_clear": False,
    })
    naqsha_service.save_rounding_options({
        "scope": "stored_values",
        "precision_mode": "per_column",
        "method": "round",
        "decimals": 1,
        "columns": {
            "land_area": {"method": "floor", "decimals": 0},
            "owner_area": {"method": "ceiling", "decimals": 2},
            "corrected_share": {"method": "round", "decimals": 1},
            "totals": {"method": "none", "decimals": 2},
        },
    })
    root = settings.build_settings_page(FakePage())
    titles = [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]
    assert "Naqsha — preview defaults" in titles
    assert _dropdown_by_label(
        root, "Defaults · land/owner totals unit"
    ).value == "square_feet"
    assert _dropdown_by_label(
        root, "Defaults · corrected share unit"
    ).value == "kanal"
    assert _dropdown_by_label(
        root, "Defaults · share numerator source"
    ).value == "owner_total"
    assert _dropdown_by_label(
        root, "Defaults · share denominator source"
    ).value == "selected_land_rows"
    assert _checkbox_by_data(root, "naqsha_show_totals_unit").value is True
    assert _checkbox_by_data(
        root, "naqsha_apply_defaults_on_clear"
    ).value is False
    assert _dropdown_by_label(root, "Default rounding scope").value == (
        "stored_values"
    )
    assert _dropdown_by_label(root, "Default rounding precision").value == (
        "per_column"
    )
    assert _dropdown_by_label(root, "Land Raqba method").value == "floor"


def test_naqsha_preview_defaults_category_saves_units_and_rounding(
    settings_database,
):
    root = settings.build_settings_page(FakePage())
    _dropdown_by_label(
        root, "Defaults · land/owner totals unit"
    ).value = "kanal"
    _dropdown_by_label(
        root, "Defaults · corrected share unit"
    ).value = "sarsahi"
    _dropdown_by_label(
        root, "Defaults · share numerator source"
    ).value = "manual"
    _dropdown_by_label(
        root, "Defaults · share denominator source"
    ).value = "owner_total"
    _checkbox_by_data(root, "naqsha_show_totals_unit").value = True
    _checkbox_by_data(root, "naqsha_apply_defaults_on_clear").value = False

    _dropdown_by_label(root, "Default rounding scope").value = "stored_values"
    precision = _dropdown_by_label(root, "Default rounding precision")
    precision.value = "per_column"
    precision.on_change(None)
    _dropdown_by_label(root, "Land Raqba method").value = "round"
    _dropdown_by_label(root, "Land Raqba decimals").value = "0"
    _dropdown_by_label(root, "Owner Raqba method").value = "round"
    _dropdown_by_label(root, "Owner Raqba decimals").value = "0"
    _dropdown_by_label(root, "Totals / checkage method").value = "round"
    _dropdown_by_label(root, "Totals / checkage decimals").value = "0"
    _button(root, "Save Naqsha defaults").on_click(None)

    saved = naqsha_service.get_naqsha_preview_defaults()
    assert saved == naqsha_service.normalize_naqsha_preview_defaults({
        "totals_unit": "kanal",
        "share_unit": "sarsahi",
        "numerator_source": "manual",
        "denominator_source": "owner_total",
        "show_totals_unit": True,
        "apply_defaults_on_clear": False,
    })
    rounding = naqsha_service.get_rounding_options()
    assert rounding["scope"] == "stored_values"
    assert rounding["precision_mode"] == "per_column"
    assert naqsha_service.rounding_for_column(
        rounding, "land_area"
    ) == ("round", 0)
    assert naqsha_service.rounding_for_column(
        rounding, "owner_area"
    ) == ("round", 0)
    assert any(
        "Naqsha preview defaults saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_naqsha_preview_defaults_category_reset_restores_defaults(
    settings_database,
):
    naqsha_service.set_naqsha_preview_defaults({
        "totals_unit": "square_feet",
        "share_unit": "kanal",
        "show_totals_unit": True,
        "apply_defaults_on_clear": False,
    })
    naqsha_service.save_rounding_options({
        "scope": "display_only",
        "precision_mode": "fixed_2",
        "method": "round",
        "decimals": 0,
    })
    root = settings.build_settings_page(FakePage())
    _button(root, "Reset Naqsha defaults").on_click(None)

    assert naqsha_service.get_naqsha_preview_defaults() == (
        naqsha_service.DEFAULT_NAQSHA_PREVIEW_DEFAULTS
    )
    assert naqsha_service.get_rounding_options() == (
        naqsha_service.normalize_rounding_options(
            naqsha_service.DEFAULT_NAQSHA_ROUNDING
        )
    )
    assert _dropdown_by_label(
        root, "Defaults · land/owner totals unit"
    ).value == "marla"
    assert _dropdown_by_label(
        root, "Defaults · corrected share unit"
    ).value == "marla"
    assert _checkbox_by_data(root, "naqsha_show_totals_unit").value is True
    assert _checkbox_by_data(
        root, "naqsha_apply_defaults_on_clear"
    ).value is True
    assert _dropdown_by_label(root, "Default rounding scope").value == (
        "display_checkage"
    )
    assert _dropdown_by_label(root, "Default rounding method").value == "none"


def test_naqsha_preview_defaults_category_saves_direction_and_headers(
    settings_database,
):
    root = settings.build_settings_page(FakePage())
    _dropdown_by_label(root, "Layout direction").value = "rtl"
    _field(root, "Land table header rows (optional)").value = (
        "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
        "Square | Killa | Qism | Area"
    )
    _field(root, "Owner table header rows (optional)").value = (
        "Owner ^2 | Hissa ^2 | Raqba ~5\n"
        "Name | Relation | Parent | Qaum | Corrected share"
    )
    _button(root, "Save Naqsha defaults").on_click(None)

    defaults = naqsha_service.get_naqsha_preview_defaults()
    assert defaults["direction"] == "rtl"
    templates = naqsha_service.get_naqsha_header_templates()
    assert templates["land"][0][0] == {
        "text": "Khewat", "colspan": 1, "rowspan": 2,
    }
    assert templates["land"][0][2]["colspan"] == 4
    assert templates["owner"][0][2]["colspan"] == 5
    assert any(
        "Naqsha preview defaults saved" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_naqsha_preview_defaults_reject_invalid_header_and_keeps_saved(
    settings_database,
):
    naqsha_service.set_naqsha_header_templates({
        "land": "Khewat ^2 | Land details ~4\nSquare | Killa | Qism | Area",
        "owner": [],
    })
    root = settings.build_settings_page(FakePage())
    field = _field(root, "Land table header rows (optional)")
    field.value = "A ~* | B"
    _button(root, "Save Naqsha defaults").on_click(None)

    assert naqsha_service.get_naqsha_header_templates()["land"][0][0]["text"] == (
        "Khewat"
    )
    assert any(
        "Could not save Naqsha defaults" in (control.value or "")
        for control in _walk(root) if isinstance(control, ft.Text)
    )


def test_naqsha_preview_defaults_reset_clears_direction_and_headers(
    settings_database,
):
    naqsha_service.set_naqsha_preview_defaults({
        "direction": "rtl",
        "show_totals_unit": False,
    })
    naqsha_service.set_naqsha_header_templates({
        "land": "Khewat ^2 | Land details ~4\nSquare | Killa | Qism | Area",
        "owner": [["Owner"]],
    })
    root = settings.build_settings_page(FakePage())
    _button(root, "Reset Naqsha defaults").on_click(None)

    assert naqsha_service.get_naqsha_preview_defaults()["direction"] == "ltr"
    assert naqsha_service.get_naqsha_header_templates() == {
        "land": [], "owner": [],
    }
    assert _dropdown_by_label(root, "Layout direction").value == "ltr"
    assert _field(root, "Land table header rows (optional)").value == ""

def test_settings_database_section_uses_responsive_layout(settings_database):
    """Database settings inputs fill grid cells instead of fixed widths."""
    root = settings.build_settings_page(FakePage())
    controls = list(_walk(root))

    path_field = _field(root, "SQLite database file")
    assert getattr(path_field, "width", None) is None

    url_field = _field(root, "SQLAlchemy URL")
    assert getattr(url_field, "width", None) is None

    date_dropdown = next(
        control for control in controls
        if isinstance(control, ft.Dropdown)
        and control.label == "Client date format"
    )
    assert getattr(date_dropdown, "width", None) is None

    responsive_rows = [c for c in controls if isinstance(c, ft.ResponsiveRow)]
    assert len(responsive_rows) >= 5

# ---------------------------------------------------------------------------
# v0.2.75 registration lock
# ---------------------------------------------------------------------------


def test_locked_settings_page_shows_lock_notice_and_hidden_target():
    page = FakePage()
    root = settings.build_settings_page(page, locked=True)

    texts = [control.value for control in _walk(root) if isinstance(control, ft.Text)]
    assert "Settings are locked" in texts
    target = next(
        control for control in _walk(root)
        if getattr(control, "data", None) == "registration_click_target"
    )
    assert target is not None
    # The reduced page must not expose database/backup controls.
    assert not any(
        getattr(control, "data", None) == "settings_database_section"
        for control in _walk(root)
    )


def test_full_settings_page_keeps_the_hidden_registration_target(settings_database):
    root = settings.build_settings_page(FakePage())
    assert any(
        getattr(control, "data", None) == "registration_click_target"
        for control in _walk(root)
    )


def test_twenty_clicks_open_the_registration_dialog(monkeypatch):
    page = FakePage()
    root = settings.build_settings_page(page, locked=True)
    target = next(
        control for control in _walk(root)
        if getattr(control, "data", None) == "registration_click_target"
    )
    monkeypatch.setattr(
        settings.registration_service,
        "get_status",
        lambda store=None: settings.registration_service.RegistrationStatus(
            enabled=True, registered=False
        ),
    )

    for _ in range(19):
        target.on_click(None)
    assert page.dialogs == []

    target.on_click(None)
    assert len(page.dialogs) == 1
    assert page.dialogs[0].data == "registration_dialog"


def test_click_target_ignores_clicks_spread_beyond_twenty_seconds(monkeypatch):
    page = FakePage()
    root = settings.build_settings_page(page, locked=True)
    target = next(
        control for control in _walk(root)
        if getattr(control, "data", None) == "registration_click_target"
    )
    clock = {"now": 0.0}
    monkeypatch.setattr(settings, "_monotonic", lambda: clock["now"])
    monkeypatch.setattr(
        settings.registration_service,
        "get_status",
        lambda store=None: settings.registration_service.RegistrationStatus(
            enabled=True, registered=False
        ),
    )

    for _ in range(19):
        target.on_click(None)
    clock["now"] = 21.0
    target.on_click(None)

    assert page.dialogs == []


def test_registration_dialog_unlocks_with_developer_details(monkeypatch):
    page = FakePage()
    monkeypatch.setattr(
        settings.registration_service,
        "get_status",
        lambda store=None: settings.registration_service.RegistrationStatus(
            enabled=True, registered=False
        ),
    )
    monkeypatch.setattr(
        settings.registration_service,
        "unlock_with_admin",
        lambda name, phone, email, store=None: (True, "registered"),
    )
    notified = []
    monkeypatch.setattr(
        settings.registration_service,
        "notify_registration_changed",
        lambda: notified.append(True),
    )

    settings._open_registration_dialog(page)
    dialog = page.dialogs[0]
    controls = {
        getattr(control, "data", None): control for control in _walk(dialog)
    }
    controls["registration_admin_name"].value = settings.registration_service.ADMIN_NAME
    controls["registration_admin_phone"].value = settings.registration_service.ADMIN_PHONE
    controls["registration_admin_email"].value = settings.registration_service.ADMIN_EMAIL

    button = next(
        control for control in _walk(dialog)
        if getattr(control, "content", None) == "Unlock as developer"
    )
    button.on_click(None)

    assert notified == [True]
    assert page.dialogs == []

def _settings_titles(root):
    return [
        control.title.value
        for control in _walk(root)
        if isinstance(control, ft.ExpansionTile)
    ]


def test_build_profile_hides_categories_for_unavailable_pages(settings_database):
    build_profile.use_profile({
        "profile_name": "restricted",
        "pages": {
            "clients": "hidden",
            "valuation": "locked",
            "naqsha": "hidden",
        },
        "features": {
            "database_switch": False,
            "backup": False,
            "imports": False,
            "exports": False,
        },
    })
    root = settings.build_settings_page(FakePage())
    titles = _settings_titles(root)

    assert not any(title.startswith("Database") for title in titles)
    assert not any(title.startswith("Files") for title in titles)
    assert not any(title.startswith("Automatic backups") for title in titles)
    assert not any(title.startswith("FBR Clients") for title in titles)
    assert not any(title.startswith("Rate cards") for title in titles)
    assert not any(title.startswith("Valuation reports") for title in titles)
    assert not any(title.startswith("Valuation estimates") for title in titles)
    assert not any(title.startswith("Naqsha") for title in titles)
    assert not any(title.startswith("Custom registry formulas") for title in titles)
    # Safety and diagnostics settings stay available.
    assert any(title.startswith("Logs") for title in titles)
    assert any(title.startswith("Warnings") for title in titles)

    notice = next(
        control.value for control in _walk(root)
        if isinstance(control, ft.Text)
        and (control.value or "").startswith("This build profile hides settings for:")
    )
    assert "FBR Clients" in notice
    assert "Rate cards and Valuation" in notice
    assert "Naqsha" in notice
    assert "Database" in notice
    assert "Files" in notice
    assert "Automatic backups" in notice


def test_unrestricted_profile_shows_every_settings_category(settings_database):
    build_profile.use_profile({"profile_name": "full"})
    root = settings.build_settings_page(FakePage())
    titles = _settings_titles(root)

    assert any(title.startswith("Database") for title in titles)
    assert any(title.startswith("Files") for title in titles)
    assert any(title.startswith("Automatic backups") for title in titles)
    assert any(title.startswith("FBR Clients") for title in titles)
    assert any(title.startswith("Rate cards") for title in titles)
    assert any(title.startswith("Valuation reports") for title in titles)
    assert any(title.startswith("Valuation estimates") for title in titles)
    assert any(title.startswith("Naqsha") for title in titles)
    assert any(title.startswith("Custom registry formulas") for title in titles)
    assert not any(
        (control.value or "").startswith("This build profile hides settings for:")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )
