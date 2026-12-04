"""NAQ-1 tests for the Naqsha sheet chooser and mapping mode switch."""

import asyncio
import threading
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import flet as ft
from openpyxl import Workbook, load_workbook

from services import dc_rate_service, naqsha_service
from services import naqsha_layout_service
from services.naqsha_service import EMPTY_COLUMN_KEY
from ui.pages import naqsha


class FakePage:
    """Minimal page double that runs Flet tasks synchronously in the test."""

    def __init__(self):
        self.services = []
        self.dialogs = []

    def update(self):
        return None

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def pop_dialog(self):
        if self.dialogs:
            self.dialogs.pop()

    def run_task(self, handler, *args):
        return asyncio.run(handler(*args))


class FakeClipboard:
    """Minimal clipboard double that records one-click copy values."""

    def __init__(self):
        self.values = []

    async def set(self, value):
        self.values.append(value)


def _walk(control):
    yield control
    for child in getattr(control, "controls", []) or []:
        yield from _walk(child)
    for attribute in ("content", "title"):
        child = getattr(control, attribute, None)
        if isinstance(child, ft.Control):
            yield from _walk(child)
    for action in getattr(control, "actions", []) or []:
        yield from _walk(action)


def _find(root, predicate):
    return next((control for control in _walk(root) if predicate(control)), None)


def _label(control):
    """Flet 1.0.4 buttons store their caption in ``content``, not ``text``."""
    label = getattr(control, "text", None)
    if label is None:
        label = getattr(control, "content", None)
    if isinstance(label, ft.Control):
        return getattr(label, "value", None) or getattr(label, "text", None)
    return label


def _button(root, text):
    control = _find(
        root,
        lambda item: _label(item) == text
        and callable(getattr(item, "on_click", None)),
    )
    assert control is not None, f"Button '{text}' was not found"
    return control


def _dropdown(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Dropdown)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Dropdown '{label}' was not found"
    return control


def _text_field(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Text field '{label}' was not found"
    return control


def _checkbox(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Checkbox)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Checkbox '{label}' was not found"
    return control


def _text_containing(root, snippet):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Text)
        and snippet in (getattr(item, "value", "") or ""),
    )
    assert control is not None, f"Text containing '{snippet}' was not found"
    return control


def _xlsx_bytes(sheets):
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets:
        worksheet = workbook.create_sheet(name)
        for row in rows:
            worksheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _patch_custom_fields(monkeypatch):
    """In-memory stand-ins for the Naqsha custom-field settings handlers."""
    store = {"land": [], "owner": []}

    def get(dataset):
        return [dict(item) for item in store[dataset]]

    def add(dataset, label):
        clean = " ".join(str(label or "").split())
        item = {
            "key": f"custom_{dataset}_{len(store[dataset]) + 1}",
            "label": clean,
        }
        store[dataset].append(item)
        return dict(item)

    def remove(dataset, key):
        before = len(store[dataset])
        store[dataset] = [
            item for item in store[dataset] if item["key"] != key
        ]
        return len(store[dataset]) != before

    monkeypatch.setattr(naqsha, "get_custom_fields", get)
    monkeypatch.setattr(naqsha, "add_custom_field", add)
    monkeypatch.setattr(naqsha, "delete_custom_field", remove)
    return store


def _patch_field_requirements(monkeypatch):
    """Keep field requirement flags in memory instead of app_settings."""
    store = {
        dataset: naqsha_service.get_field_requirements(dataset)
        for dataset in ("land", "owner")
    }

    def get(dataset, custom_fields=None):
        return dict(store[dataset])

    def put(dataset, field, required, custom_fields=None):
        store[dataset][field] = bool(required)
        return dict(store[dataset])

    monkeypatch.setattr(naqsha, "get_field_requirements", get)
    monkeypatch.setattr(naqsha, "set_field_requirement", put)
    return store


def _patch_rounding_settings(monkeypatch):
    """Keep rounding preferences in memory instead of the live database."""
    store = {"options": naqsha.normalize_rounding_options()}

    def get():
        return store["options"]

    def save(raw):
        store["options"] = naqsha.normalize_rounding_options(raw)
        return store["options"]

    monkeypatch.setattr(naqsha, "get_rounding_options", get)
    monkeypatch.setattr(naqsha, "save_rounding_options", save)
    return store


def _patch_preview_defaults(monkeypatch, options=None):
    """Keep Naqsha preview defaults in memory instead of the live database."""
    store = {
        "options": naqsha_service.normalize_naqsha_preview_defaults(options)
    }

    def get():
        return dict(store["options"])

    monkeypatch.setattr(naqsha, "get_naqsha_preview_defaults", get)
    return store


def _patch_header_templates(monkeypatch, templates=None):
    """Keep merged header templates in memory instead of the live database."""
    store = {
        "templates": naqsha_service.normalize_naqsha_header_templates(
            templates or {}
        )
    }

    def get():
        return store["templates"]

    monkeypatch.setattr(naqsha, "get_naqsha_header_templates", get)
    return store


def _page_with_workbook(
    monkeypatch, workbook_bytes, filename="naqsha.xlsx", preview_defaults=None,
    saved_records=None, header_templates=None,
):
    custom_store = _patch_custom_fields(monkeypatch)
    requirement_store = _patch_field_requirements(monkeypatch)
    rounding_store = _patch_rounding_settings(monkeypatch)
    preview_defaults_store = _patch_preview_defaults(
        monkeypatch, preview_defaults
    )
    header_template_store = _patch_header_templates(
        monkeypatch, header_templates
    )

    async def choose_default(*_args, **_kwargs):
        return "default"

    class FakePicker:
        async def pick_files(self, **_kwargs):
            return [SimpleNamespace(bytes=workbook_bytes, name=filename)]

    monkeypatch.setattr(ft, "FilePicker", FakePicker)
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    monkeypatch.setattr(naqsha, "ask_location_choice", choose_default)
    monkeypatch.setattr(naqsha, "get_default_file_location", lambda: "")
    monkeypatch.setattr(naqsha, "list_naqsha_context_suggestions", lambda: {})
    monkeypatch.setattr(naqsha, "list_naqsha_records", lambda **_kwargs: list(saved_records or []))
    page = FakePage()
    page.custom_fields = custom_store
    page.field_requirements = requirement_store
    page.rounding_store = rounding_store
    page.preview_defaults_store = preview_defaults_store
    page.header_template_store = header_template_store
    root = naqsha.build_naqsha_page(page)
    return page, root


def _multi_sheet_workbook():
    return _xlsx_bytes([
        ("Notes", [["Serial", "Remarks"], ["1", "ignore me"]]),
        ("Khasran", [[
            "Khewat No", "Khatoni No", "Murabba", "Killa",
            "Qism Arazi", "Raqba",
        ], ["12", "101", "5", "23", "Nehri", "2-0-0"]]),
        ("Owners", [[
            "Name of Owner", "Qaum", "Hissa", "Raqba",
        ], ["Ali s/o Muhammad", "Rajput", "1/4", "1-0-0"]]),
    ])


def test_land_file_asks_for_sheet_and_loads_confirmed_choice(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load land file…").on_click(object())

    assert len(page.dialogs) == 1
    dialog = page.dialogs[0]
    assert "Choose the Land Details / Khasran sheet" in dialog.title.value
    selector = _dropdown(dialog, "Worksheet")
    assert [option.text for option in selector.options] == [
        "Notes", "Khasran", "Owners",
    ]
    assert selector.value == "1"  # advisory suggestion, not an automatic load

    selector.value = "1"
    _button(dialog, "Load selected sheet").on_click(object())

    assert page.dialogs == []
    status = _text_containing(root, "Land Details / Khasran loaded from sheet")
    assert "Khasran" in status.value
    assert "1 row(s)" in status.value


def test_workbook_scan_runs_off_the_main_thread(monkeypatch):
    """v0.2.42: a tripped SIGINT must not interrupt Python inside the scan."""
    observed_threads = []
    original_describe = dc_rate_service.describe_schedule_sheets

    def recording_describe(file_bytes, filename):
        observed_threads.append(threading.current_thread())
        return original_describe(file_bytes, filename)

    monkeypatch.setattr(
        dc_rate_service, "describe_schedule_sheets", recording_describe
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load land file…").on_click(object())

    assert len(observed_threads) == 1
    assert observed_threads[0] is not threading.main_thread()
    assert "Choose the Land Details / Khasran sheet" in page.dialogs[0].title.value


def test_full_rows_are_read_only_after_sheet_confirmation(monkeypatch):
    """v0.2.44: the dialog waits for headers, then reads the chosen sheet."""
    summary_calls = []
    named_calls = []

    def forbidden_full_read(*_args, **_kwargs):
        raise AssertionError("Full workbook read must not precede confirmation")

    def describe(file_bytes, filename):
        summary_calls.append((file_bytes, filename))
        return [
            {"name": "Notes", "headers": ["Serial", "Remarks"]},
            {"name": "Khasran", "headers": [
                "Khewat No", "Khatoni No", "Murabba", "Killa",
                "Qism Arazi", "Raqba",
            ]},
        ]

    def read_named(file_bytes, filename, sheet_name, progress=None):
        named_calls.append(sheet_name)
        return {
            "name": sheet_name,
            "headers": ["Serial", "Remarks"],
            "rows": [["1", "kept"]],
            "row_numbers": [2],
        }

    monkeypatch.setattr(dc_rate_service, "read_schedule_sheets", forbidden_full_read)
    monkeypatch.setattr(dc_rate_service, "describe_schedule_sheets", describe)
    monkeypatch.setattr(dc_rate_service, "read_named_schedule_sheet", read_named)
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load land file…").on_click(object())
    dialog = page.dialogs[0]
    assert len(summary_calls) == 1
    assert named_calls == []

    # The user may override the advisory suggestion; that exact choice is read.
    _dropdown(dialog, "Worksheet").value = "0"
    _button(dialog, "Load selected sheet").on_click(object())

    assert named_calls == ["Notes"]
    assert page.dialogs == []
    status = _text_containing(root, "Land Details / Khasran loaded from sheet")
    assert "Notes" in status.value


def test_loaded_sheet_reports_skipped_empty_tail(monkeypatch):
    """A format-only Excel tail is visible in the load status, not hidden."""
    def read_named(_file_bytes, _filename, sheet_name, progress=None):
        return {
            "name": sheet_name,
            "headers": ["Name of Owner", "Hissa"],
            "rows": [["Ali", "1/4"]],
            "row_numbers": [2],
            "declared_max_row": 1048576,
            "last_data_row": 2,
            "skipped_trailing_rows": 1048574,
        }

    monkeypatch.setattr(
        dc_rate_service, "read_named_schedule_sheet", read_named
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load owner file…").on_click(object())
    dialog = page.dialogs[0]
    _button(dialog, "Load selected sheet").on_click(object())

    status = _text_containing(root, "Owner Details loaded from sheet")
    assert "Skipped 1,048,574 trailing empty/formatted rows." in status.value


def test_loaded_sheet_explains_excel_row_limit(monkeypatch):
    """Data at Excel's maximum is reported as a format limit, not a silent cut."""
    def read_named(_file_bytes, _filename, sheet_name, progress=None):
        return {
            "name": sheet_name,
            "headers": ["Name of Owner", "Hissa"],
            "rows": [["Ali", "1/4"]],
            "row_numbers": [2],
            "declared_max_row": 1048576,
            "last_data_row": 1048576,
        }

    monkeypatch.setattr(
        dc_rate_service, "read_named_schedule_sheet", read_named
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load owner file…").on_click(object())
    dialog = page.dialogs[0]
    _button(dialog, "Load selected sheet").on_click(object())

    status = _text_containing(root, "Owner Details loaded from sheet")
    assert "Sheet reaches Excel's 1,048,576-row limit" in status.value
    assert ".xlsx cannot store more rows" in status.value


def test_confirmed_sheet_read_runs_off_the_main_thread(monkeypatch):
    """Both the summary and the deferred full read avoid signal handlers."""
    observed_threads = []
    original_describe = dc_rate_service.describe_schedule_sheets
    original_named = dc_rate_service.read_named_schedule_sheet

    def recording_describe(file_bytes, filename):
        observed_threads.append(threading.current_thread())
        return original_describe(file_bytes, filename)

    def recording_named(file_bytes, filename, sheet_name, progress=None):
        observed_threads.append(threading.current_thread())
        return original_named(file_bytes, filename, sheet_name, progress)

    monkeypatch.setattr(
        dc_rate_service, "describe_schedule_sheets", recording_describe
    )
    monkeypatch.setattr(
        dc_rate_service, "read_named_schedule_sheet", recording_named
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load land file…").on_click(object())
    dialog = page.dialogs[0]
    _button(dialog, "Load selected sheet").on_click(object())

    assert len(observed_threads) == 2
    assert all(
        thread is not threading.main_thread() for thread in observed_threads
    )


def test_confirmed_sheet_read_receives_progress_callback(monkeypatch):
    """Large sheets report row progress back to the Flet event loop."""
    captured = {}

    def recording_named(file_bytes, filename, sheet_name, progress=None):
        captured["progress"] = progress
        assert callable(progress)
        progress(2000, 5000)
        return {
            "name": sheet_name,
            "headers": ["Name of Owner", "Hissa"],
            "rows": [["Ali", "1/4"]],
            "row_numbers": [2],
        }

    monkeypatch.setattr(
        dc_rate_service, "read_named_schedule_sheet", recording_named
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load owner file…").on_click(object())
    dialog = page.dialogs[0]
    _button(dialog, "Load selected sheet").on_click(object())

    assert callable(captured["progress"])
    assert page.dialogs == []


def test_failed_confirmed_sheet_read_keeps_dialog_open(monkeypatch):
    """A deferred read failure is numbered and does not silently pick a sheet."""
    def fail_read(_file_bytes, _filename, _sheet_name, progress=None):
        raise dc_rate_service.DCRateServiceError("Worksheet is empty.")

    monkeypatch.setattr(
        dc_rate_service, "read_named_schedule_sheet", fail_read
    )
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load owner file…").on_click(object())
    dialog = page.dialogs[0]
    _button(dialog, "Load selected sheet").on_click(object())

    assert len(page.dialogs) == 1
    message = _text_containing(dialog, "NAQ-919")
    assert "Could not read the owner sheet" in message.value
    assert message.color == "#B91C1C"
    assert not _button(dialog, "Load selected sheet").disabled


def test_owner_file_suggests_and_confirms_owner_sheet(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _multi_sheet_workbook())

    _button(root, "Load owner file…").on_click(object())

    dialog = page.dialogs[0]
    assert "Choose the Owner Details sheet" in dialog.title.value
    selector = _dropdown(dialog, "Worksheet")
    assert selector.value == "2"

    selector.value = "2"
    _button(dialog, "Load selected sheet").on_click(object())

    assert page.dialogs == []
    status = _text_containing(root, "Owner Details loaded from sheet")
    assert "Owners" in status.value


def _page_with_picker(monkeypatch, picker_class):
    """Build the page with a controlled file-picker double."""
    _patch_custom_fields(monkeypatch)
    _patch_preview_defaults(monkeypatch)

    async def choose_default(*_args, **_kwargs):
        return "default"

    monkeypatch.setattr(ft, "FilePicker", picker_class)
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    monkeypatch.setattr(naqsha, "ask_location_choice", choose_default)
    monkeypatch.setattr(naqsha, "get_default_file_location", lambda: "")
    monkeypatch.setattr(naqsha, "list_naqsha_context_suggestions", lambda: {})
    monkeypatch.setattr(naqsha, "list_naqsha_records", lambda **_kwargs: [])
    page = FakePage()
    root = naqsha.build_naqsha_page(page)
    picker = next(
        service for service in page.services if isinstance(service, picker_class)
    )
    return page, root, picker


def test_picker_signal_race_is_retried_once(monkeypatch):
    """A transient signal race must not block the confirmed sheet chooser."""
    race = OSError("Signal 2 ignored due to race condition")

    class RetryPicker:
        def __init__(self):
            self.calls = 0

        async def pick_files(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise race
            return [SimpleNamespace(
                bytes=_multi_sheet_workbook(), name="naqsha.xlsx"
            )]

    page, root, picker = _page_with_picker(monkeypatch, RetryPicker)
    _button(root, "Load owner file…").on_click(object())

    assert picker.calls == 2
    assert len(page.dialogs) == 1
    assert "Choose the Owner Details sheet" in page.dialogs[0].title.value


def test_persistent_picker_error_shows_numbered_status(monkeypatch):
    """A repeated picker failure is readable, numbered, and not a traceback."""
    race = OSError("Signal 2 ignored due to race condition")

    class FailingPicker:
        def __init__(self):
            self.calls = 0

        async def pick_files(self, **_kwargs):
            self.calls += 1
            raise race

    page, root, picker = _page_with_picker(monkeypatch, FailingPicker)
    _button(root, "Load land file…").on_click(object())

    assert picker.calls == 2
    assert page.dialogs == []
    status = _text_containing(root, "NAQ-912")
    assert "Could not choose the Land Details file" in status.value
    assert "Signal 2 ignored due to race condition" in status.value
    assert status.color == "#B91C1C"

    clipboard = next(
        service for service in page.services if isinstance(service, FakeClipboard)
    )
    _button(root, "Copy land status").on_click(object())
    assert clipboard.values[-1] == status.value


def _load_land_paste(root, text):
    land_paste = _find(
        root,
        lambda item: isinstance(item, ft.TextField)
        and "Paste Land Details here" in (getattr(item, "label", "") or ""),
    )
    land_paste.value = text
    _button(root, "Load pasted land data").on_click(object())


def _load_owner_paste(root, text):
    owner_paste = _find(
        root,
        lambda item: isinstance(item, ft.TextField)
        and "Paste Owner Details here" in (getattr(item, "label", "") or ""),
    )
    owner_paste.value = text
    _button(root, "Load pasted owner data").on_click(object())


def _open_full_table_mapping(root):
    mode = _dropdown(root, "Column mapping method")
    assert mode.value == "dropdown"
    assert any(
        isinstance(control, ft.Dropdown)
        and control.label == "Khewat No."
        for control in _walk(root)
    )
    mode.value = "grid"
    mode.on_change(object())
    assert not any(
        isinstance(control, ft.Dropdown)
        and (control.label or "").startswith("Column ")
        and (control.label or "").endswith(" field")
        for control in _walk(root)
    )
    _button(root, "Open full table mapping — Land Details").on_click(object())
    return root


def _dialog_texts(dialog):
    # v0.2.36: editable row cells are TextFields, so include their displayed
    # values alongside ordinary Text controls.
    return [
        control.value or "" for control in _walk(dialog)
        if isinstance(control, (ft.Text, ft.TextField))
    ]


def _datatable_texts(table):
    """DataTable columns/rows are not part of the generic control walk."""
    texts = []
    for column in table.columns:
        if isinstance(column.label, ft.Control):
            texts.extend(
                control.value or ""
                for control in _walk(column.label)
                if isinstance(control, ft.Text)
            )
    for row in table.rows:
        for cell in row.cells:
            texts.extend(
                control.value or ""
                for control in _walk(cell)
                if isinstance(control, ft.Text)
            )
    return texts


def test_grid_mode_opens_full_table_dialog_with_every_row(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, (
        "Khewat No\tKhatoni No\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
        "13\t101\t5\t24\tNehri\t1-0-0\n"
        "14\t102\t6\t25\tBarani\t3-0-0\n"
    ))
    _open_full_table_mapping(root)

    assert len(page.dialogs) == 1
    dialog = page.dialogs[0]
    assert any(
        "Full table mapping — Land Details" in text
        for text in _dialog_texts(dialog)
    )
    mapping_fields = [
        control.label for control in _walk(dialog)
        if isinstance(control, ft.Dropdown)
        and (control.label or "").startswith("Column ")
        and (control.label or "").endswith(" field")
    ]
    assert mapping_fields == [f"Column {index} field" for index in range(1, 7)]
    assert not any(isinstance(control, ft.DataTable) for control in _walk(dialog))

    texts = _dialog_texts(dialog)
    for value in ("Barani", "3-0-0", "14", "3 row(s)"):
        assert any(value in text for text in texts)

    first_column = _dropdown(dialog, "Column 1 field")
    first_column.value = "khewat_no"
    first_column.on_change(object())
    _button(dialog, "Done").on_click(object())
    assert page.dialogs == []


def test_full_table_mapping_ignores_empty_columns_and_allows_override(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, (
        "Khewat No\tArea\tRemarks\n"
        "12\t2-0-0\t\n"
        "13\t1-0-0\t\n"
    ))
    _open_full_table_mapping(root)

    dialog = page.dialogs[0]
    remarks = _dropdown(dialog, "Column 3 field")
    assert remarks.value == EMPTY_COLUMN_KEY
    assert any(
        "1 empty column(s) ignored" in text for text in _dialog_texts(dialog)
    )

    remarks.value = "area"
    remarks.on_change(object())
    assert remarks.value == "area"
    assert _dropdown(dialog, "Column 2 field").value == "-1"
    assert any(
        "no empty columns" in text for text in _dialog_texts(dialog)
    )

    remarks.value = EMPTY_COLUMN_KEY
    remarks.on_change(object())
    assert any(
        "1 empty column(s) ignored" in text for text in _dialog_texts(dialog)
    )


def test_build_preview_uses_installed_datatable_api(monkeypatch):
    """Regression: build_preview must not pass removed Flet kwargs."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, (
        "Khewat No\tKhatoni No\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
    ))

    _button(root, "Build preview & checkage").on_click(object())

    assert any("Preview ready" in text for text in _dialog_texts(root))
    assert any(isinstance(control, ft.DataTable) for control in _walk(root))


def test_custom_field_can_be_created_mapped_and_previewed(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, (
        "Khewat No\tRaqba\tMutation No\n"
        "12\t2-0-0\tM-17\n"
    ))

    _button(root, "Add / manage custom fields…").on_click(object())
    dialog = page.dialogs[0]
    assert _dropdown(dialog, "Applies to").value == "land"
    field_name = _find(
        dialog,
        lambda item: isinstance(item, ft.TextField)
        and item.label == "New custom field name",
    )
    field_name.value = "Mutation No."
    _button(dialog, "Add field").on_click(object())

    assert page.custom_fields["land"] == [
        {"key": "custom_land_1", "label": "Mutation No."},
    ]
    assert any("Added 'Mutation No.'" in text for text in _dialog_texts(dialog))
    _button(dialog, "Close").on_click(object())

    # The new field appears in the original dropdown mapping method.
    assert _dropdown(root, "Mutation No.") is not None

    # It also appears above the columns in the full-table dialog.
    mode = _dropdown(root, "Column mapping method")
    mode.value = "grid"
    mode.on_change(object())
    _button(root, "Open full table mapping — Land Details").on_click(object())
    table_dialog = page.dialogs[-1]
    third_column = _dropdown(table_dialog, "Column 3 field")
    assert any(
        option.key == "custom_land_1" for option in third_column.options
    )
    third_column.value = "custom_land_1"
    third_column.on_change(object())
    _button(table_dialog, "Done").on_click(object())

    _button(root, "Build preview & checkage").on_click(object())
    tables = [
        control for control in _walk(root) if isinstance(control, ft.DataTable)
    ]
    land_table = next(
        table for table in tables
        if any("Khewat" in text for text in _datatable_texts(table))
    )
    preview_texts = _datatable_texts(land_table)
    assert "Mutation No." in preview_texts
    assert "M-17" in preview_texts

    # Removing the definition clears future mapping choices but does not
    # touch the already-built preview's saved values.
    _button(root, "Add / manage custom fields…").on_click(object())
    manage_dialog = page.dialogs[-1]
    _button(manage_dialog, "Remove").on_click(object())
    assert page.custom_fields["land"] == []
    assert any("saved values stay" in text for text in _dialog_texts(manage_dialog))
    _button(manage_dialog, "Close").on_click(object())
    mode.value = "dropdown"
    mode.on_change(object())
    assert _find(
        root,
        lambda item: isinstance(item, ft.Dropdown)
        and item.label == "Mutation No.",
    ) is None


def test_full_table_dialog_fills_missing_fields_and_corrects_one_row(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, (
        "Square No\tKilla No\tRaqba\n"
        "5\t23\t2-0-0\n"
        "5\t24\t1-0-0\n"
    ))

    # Dropdown mapping users reach the same full-table correction dialog.
    _button(root, "Fill missing values / correct rows — Land Details").on_click(
        object()
    )
    dialog = page.dialogs[0]

    fill_field = _dropdown(dialog, "Field to fill")
    fill_field.value = "khewat_no"
    fill_field.on_change(object())
    _text_field(dialog, "Value for every row").value = "12"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]
    assert any("Khewat No. (manual)" in text for text in _dialog_texts(dialog))

    fill_field = _dropdown(dialog, "Field to fill")
    fill_field.value = "khatoni_no"
    fill_field.on_change(object())
    _text_field(dialog, "Value for every row").value = "101"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]

    row_two_khatoni = _text_field(dialog, "Row 2 — Khatoni No.")
    assert row_two_khatoni.value == "101"
    row_two_khatoni.value = "102"
    row_two_khatoni.on_change(object())
    assert any("1 row correction(s)" in text for text in _dialog_texts(dialog))
    _button(dialog, "Done").on_click(object())

    _button(root, "Build preview & checkage").on_click(object())
    tables = [
        control for control in _walk(root) if isinstance(control, ft.DataTable)
    ]
    land_table = next(
        table for table in tables
        if any("Khewat" in text for text in _datatable_texts(table))
    )
    preview_texts = _datatable_texts(land_table)
    assert "12" in preview_texts
    assert "101" in preview_texts
    assert "102" in preview_texts


def test_whole_column_manual_value_does_not_replace_populated_column(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")

    _open_full_table_mapping(root)
    dialog = page.dialogs[0]
    fill_field = _dropdown(dialog, "Field to fill")
    fill_field.value = "khewat_no"
    fill_field.on_change(object())
    _text_field(dialog, "Value for every row").value = "99"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]

    assert _text_field(dialog, "Row 2 — Khewat No.").value == "12"
    assert not any(
        "Khewat No. (manual)" in text for text in _dialog_texts(dialog)
    )


def test_clear_all_manual_values_restores_the_loaded_sheet(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Square No\tRaqba\n5\t2-0-0\n")

    _button(root, "Fill missing values / correct rows — Land Details").on_click(
        object()
    )
    dialog = page.dialogs[0]
    fill_field = _dropdown(dialog, "Field to fill")
    fill_field.value = "khewat_no"
    fill_field.on_change(object())
    _text_field(dialog, "Value for every row").value = "12"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]
    assert any("Khewat No. (manual)" in text for text in _dialog_texts(dialog))

    _button(dialog, "Clear all manual values").on_click(object())
    dialog = page.dialogs[-1]
    assert not any(
        "Khewat No. (manual)" in text for text in _dialog_texts(dialog)
    )
    assert any("No manual values yet." in text for text in _dialog_texts(dialog))


def test_clear_all_loaded_data_resets_import_and_preview(monkeypatch):
    """The new button clears unsaved data but leaves saved records alone."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t2-0-0\n")
    _dropdown(root, "Totals unit (both tables)").value = "square_feet"
    _dropdown(root, "Corrected share unit").value = "kanal"
    _dropdown(root, "Share numerator").value = "manual"
    _dropdown(root, "Share denominator").value = "manual"
    _text_field(root, "Manual numerator (selected unit)").value = "1"
    _text_field(root, "Manual denominator (selected unit)").value = "4"
    _button(root, "Apply share options").on_click(object())

    save_sections = [
        item for item in _walk(root)
        if isinstance(item, ft.Container)
        and any(
            isinstance(child, ft.Text) and child.value == "Save location"
            for child in _walk(item)
        )
    ]
    assert save_sections
    save_section = save_sections[-1]
    assert save_section.visible is True

    _button(root, "Clear all loaded files/data").on_click(object())

    status = _text_containing(root, "Loaded Naqsha files/data cleared.")
    assert "Saved khewat records were not changed." in status.value
    assert save_section.visible is False
    assert _text_containing(root, "Load the Land Details data first.")
    assert _text_containing(root, "Load the Owner Details data first.")
    assert _text_containing(root, "No preview yet.")
    assert _text_containing(root, "No saved khewat matches.")
    assert _find(
        root,
        lambda item: isinstance(item, ft.Text)
        and "Land Details loaded from sheet" in (item.value or ""),
    ) is None
    for label in (
        "Paste Land Details here",
        "Paste Owner Details here",
    ):
        paste = _find(
            root,
            lambda item, label=label: isinstance(item, ft.TextField)
            and label in (item.label or ""),
        )
        assert paste.value == ""
    assert _dropdown(root, "Totals unit (both tables)").value == "marla"
    assert _dropdown(root, "Corrected share unit").value == "marla"
    assert _dropdown(root, "Share numerator").value == "owner_area"
    assert _dropdown(root, "Share denominator").value == "land_total"
    assert _text_field(root, "Manual numerator (selected unit)").value == ""
    assert _text_field(root, "Manual denominator (selected unit)").value == ""
    assert _text_field(root, "Manual numerator (selected unit)").visible is False
    assert _text_field(root, "Manual denominator (selected unit)").visible is False


def _owner_preview_table(root):
    tables = [
        control for control in _walk(root) if isinstance(control, ft.DataTable)
    ]
    return next(
        table for table in tables
        if any(text == "Owner" for text in _datatable_texts(table))
    )


def _land_preview_table(root):
    tables = [
        control for control in _walk(root) if isinstance(control, ft.DataTable)
    ]
    return next(
        table for table in tables
        if any(text == "Khewat" for text in _datatable_texts(table))
    )


def test_preview_totals_and_share_use_selected_units(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())

    land_texts = _datatable_texts(_land_preview_table(root))
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "TOTAL" in land_texts and "40 marla" in land_texts
    assert "TOTAL" in owner_texts and "20 marla" in owner_texts
    assert "20/40" in owner_texts

    _dropdown(root, "Totals unit (both tables)").value = "square_feet"
    _dropdown(root, "Totals unit (both tables)").on_change(object())
    _dropdown(root, "Corrected share unit").value = "square_feet"
    _dropdown(root, "Corrected share unit").on_change(object())

    land_texts = _datatable_texts(_land_preview_table(root))
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "10880 sq ft" in land_texts
    assert "5440 sq ft" in owner_texts and "20/40" not in owner_texts
    assert "5440/10880 sq ft" in owner_texts
    assert _text_containing(root, "Total land area: 10880 sq ft")
    assert _text_containing(root, "Total owner area: 5440 sq ft")


def test_preview_defaults_seed_units_sources_and_total_labels(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        preview_defaults={
            "totals_unit": "square_feet",
            "share_unit": "kanal",
            "numerator_source": "owner_total",
            "denominator_source": "selected_land_rows",
            "show_totals_unit": True,
            "apply_defaults_on_clear": True,
        },
    )
    assert _dropdown(root, "Totals unit (both tables)").value == "square_feet"
    assert _dropdown(root, "Corrected share unit").value == "kanal"
    assert _dropdown(root, "Share numerator").value == "owner_total"
    assert _dropdown(root, "Share denominator").value == "selected_land_rows"

    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())

    land_texts = _datatable_texts(_land_preview_table(root))
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "10880 sq ft" in land_texts
    assert "5440 sq ft" in owner_texts
    assert _text_containing(root, "Total land area: 10880 sq ft")
    assert _text_containing(root, "Total owner area: 5440 sq ft")


def test_preview_defaults_can_hide_total_unit_labels(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        preview_defaults={
            "totals_unit": "square_feet",
            "show_totals_unit": False,
        },
    )
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())

    land_texts = _datatable_texts(_land_preview_table(root))
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "10880" in land_texts and "10880 sq ft" not in land_texts
    assert "5440" in owner_texts and "5440 sq ft" not in owner_texts
    summaries = [
        control.value or ""
        for control in _walk(root)
        if isinstance(control, ft.Text)
        and "Total land area:" in (control.value or "")
    ]
    assert summaries
    assert all("10880 sq ft" not in text for text in summaries)
    assert any("Total land area: 10880" in text for text in summaries)


def test_clear_applies_saved_preview_defaults_only_when_enabled(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
    )
    page.preview_defaults_store["options"] = (
        naqsha_service.normalize_naqsha_preview_defaults({
            "totals_unit": "kanal",
            "share_unit": "sarsahi",
            "numerator_source": "owner_total",
            "denominator_source": "owner_total",
            "apply_defaults_on_clear": True,
        })
    )
    _dropdown(root, "Totals unit (both tables)").value = "square_feet"
    _dropdown(root, "Corrected share unit").value = "square_feet"
    _dropdown(root, "Share numerator").value = "owner_area"
    _dropdown(root, "Share denominator").value = "land_total"

    _button(root, "Clear all loaded files/data").on_click(object())
    assert _dropdown(root, "Totals unit (both tables)").value == "kanal"
    assert _dropdown(root, "Corrected share unit").value == "sarsahi"
    assert _dropdown(root, "Share numerator").value == "owner_total"
    assert _dropdown(root, "Share denominator").value == "owner_total"

    page.preview_defaults_store["options"] = (
        naqsha_service.normalize_naqsha_preview_defaults({
            "totals_unit": "kanal",
            "share_unit": "sarsahi",
            "numerator_source": "owner_total",
            "denominator_source": "owner_total",
            "apply_defaults_on_clear": False,
        })
    )
    _dropdown(root, "Totals unit (both tables)").value = "square_feet"
    _dropdown(root, "Corrected share unit").value = "square_feet"
    _dropdown(root, "Share numerator").value = "owner_area"
    _dropdown(root, "Share denominator").value = "land_total"

    _button(root, "Clear all loaded files/data").on_click(object())
    assert _dropdown(root, "Totals unit (both tables)").value == "square_feet"
    assert _dropdown(root, "Corrected share unit").value == "square_feet"
    assert _dropdown(root, "Share numerator").value == "owner_area"
    assert _dropdown(root, "Share denominator").value == "land_total"


def test_selected_land_rows_denominator_survives_unit_change(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(
        root,
        "Khewat No\tSquare\tRaqba\n12\t5\t1-0-0\n"
        "12\t5\t1-0-0\n12\t6\t2-0-0\n",
    )
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _dropdown(root, "Share denominator").value = "selected_land_rows"
    _dropdown(root, "Share denominator").on_change(object())

    table = _land_preview_table(root)
    checkboxes = [
        control
        for row in table.rows for cell in row.cells
        for control in _walk(cell) if isinstance(control, ft.Checkbox)
    ]
    assert len(checkboxes) == 3
    checkboxes[0].on_change(SimpleNamespace(value=True))
    checkboxes[1].on_change(SimpleNamespace(value=True))
    _button(root, "Apply share options").on_click(object())
    assert "20/40" in _datatable_texts(_owner_preview_table(root))

    _dropdown(root, "Totals unit (both tables)").value = "kanal"
    _dropdown(root, "Totals unit (both tables)").on_change(object())
    assert "20/40" in _datatable_texts(_owner_preview_table(root))
    selected_again = [
        control
        for row in _land_preview_table(root).rows for cell in row.cells
        for control in _walk(cell) if isinstance(control, ft.Checkbox)
    ]
    assert [control.value for control in selected_again] == [True, True, False]


def test_checkage_warning_shows_exact_unrounded_totals(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n959\t500m270.912f\n")
    _load_owner_paste(
        root, "Name of Owner\tRaqba\nAli s/o Muhammad\t501m1.088f\n"
    )
    _button(root, "Build preview & checkage").on_click(object())

    texts = [_text_containing(root, snippet).value for snippet in (
        "owner total 501.004 marla",
        "land total 500.996 marla",
        "Difference 0.008 marla",
    )]
    assert all(texts)


def test_preview_refreshes_after_owner_mapping_is_fixed(monkeypatch):
    """A stale table must not survive a mapping fix and second preview."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t2-0-0\n")

    name_dropdown = _dropdown(root, "Owner Name & Relation/Parentage")
    name_dropdown.value = "-1"
    name_dropdown.on_change(object())
    area_dropdown = _dropdown(root, "Owner Area according to share (Raqba)")
    area_dropdown.value = "-1"
    area_dropdown.on_change(object())

    _button(root, "Build preview & checkage").on_click(object())
    first_texts = _dialog_texts(root)
    assert any("Preview issues and fixes" in text for text in first_texts)
    assert any("has no mapped column" in text for text in first_texts)
    assert "Ali" not in _datatable_texts(_owner_preview_table(root))

    # The user corrects the mapping and rebuilds: the old blank table and the
    # old mapping warnings must be gone in the same page tree.
    name_dropdown = _dropdown(root, "Owner Name & Relation/Parentage")
    name_dropdown.value = "0"
    name_dropdown.on_change(object())
    area_dropdown = _dropdown(root, "Owner Area according to share (Raqba)")
    area_dropdown.value = "1"
    area_dropdown.on_change(object())
    _button(root, "Build preview & checkage").on_click(object())

    second_texts = _dialog_texts(root)
    assert not any("has no mapped column" in text for text in second_texts)
    assert any("No preview issues found" in text for text in second_texts)
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "Ali" in owner_texts
    assert "Status" in owner_texts


def test_preview_renders_owner_table_with_error_and_fix_guidance(monkeypatch):
    """A bad owner cell is shown on the row with a concrete fix."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\tbanana\n")

    _button(root, "Build preview & checkage").on_click(object())

    texts = _dialog_texts(root)
    assert any("Preview issues and fixes" in text for text in texts)
    assert any("Row 2: Cannot read the area 'banana'" in text
               for text in texts)
    assert any(
        "Fix: Open the full-table dialog and correct the Raqba cell" in text
        for text in texts
    )
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "Ali" in owner_texts
    assert "banana" in owner_texts
    assert any("Cannot read the area" in text for text in owner_texts)


def test_preview_separates_bold_land_and_owner_headings(monkeypatch):
    """The two source tables get their own bold heading and a visible gap."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli\t2-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())

    titles = {
        control.value: control
        for control in _walk(root)
        if isinstance(control, ft.Text)
        and control.value in (
            "Land Details (Dataset A)", "Owner Details (Dataset B)",
        )
    }
    assert set(titles) == {
        "Land Details (Dataset A)", "Owner Details (Dataset B)",
    }
    assert all(control.weight == ft.FontWeight.BOLD
               for control in titles.values())

    group_column = next(
        control for control in _walk(root)
        if isinstance(control, ft.Column)
        and all(title in control.controls for title in titles.values())
    )
    land_index = group_column.controls.index(titles["Land Details (Dataset A)"])
    owner_index = group_column.controls.index(
        titles["Owner Details (Dataset B)"]
    )
    between = group_column.controls[land_index + 1:owner_index]
    assert land_index < owner_index
    assert any(
        isinstance(control, ft.Divider) and float(control.height or 0) >= 12
        for control in between
    )


def test_owner_grid_mapping_persists_and_keeps_row_editors(monkeypatch):
    """Dataset B mapping must survive reopening and expose row editing."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(
        root, "A\tB\tC\tD\nAli s/o Muhammad\tRajput\t1/4\t2-0-0\n"
    )

    mode = _dropdown(root, "Column mapping method")
    mode.value = "grid"
    mode.on_change(object())
    _button(root, "Open full table mapping — Owner Details").on_click(object())
    dialog = page.dialogs[-1]
    expected = {
        1: "owner_name", 2: "caste", 3: "share", 4: "area",
    }
    for column, field in expected.items():
        control = _dropdown(dialog, f"Column {column} field")
        control.value = field
        control.on_change(object())

    texts = _dialog_texts(dialog)
    assert any("Mapped:" in text for text in texts)
    assert any("Owner Name & Relation/Parentage" in text for text in texts)
    editor_labels = [
        control.label for control in _walk(dialog)
        if isinstance(control, ft.TextField)
        and (control.label or "").startswith("Row ")
    ]
    for label in (
        "Owner Name & Relation/Parentage", "Owner Caste (Qaum)",
        "Owner Share (Hissa)", "Owner Area according to share (Raqba)",
    ):
        assert any(label in item for item in editor_labels)
    _button(dialog, "Done").on_click(object())

    _button(root, "Open full table mapping — Owner Details").on_click(object())
    dialog = page.dialogs[-1]
    for column, field in expected.items():
        assert _dropdown(dialog, f"Column {column} field").value == field
    _button(dialog, "Done").on_click(object())

    _button(root, "Build preview & checkage").on_click(object())
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "Ali" in owner_texts
    assert "Rajput" in owner_texts
    assert "2-0-0" in owner_texts


def test_blank_owner_rows_get_actionable_preview_issue(monkeypatch):
    """Blank Dataset B cells are explained instead of showing only Status OK."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(
        root, "Name of Owner\tRaqba\tNotes\n\t\tkeep this row\n"
    )

    _button(root, "Build preview & checkage").on_click(object())

    texts = _dialog_texts(root)
    assert any("no mapped value reached Dataset B" in text for text in texts)
    assert any(
        "NAQ-" in text and "no mapped value reached Dataset B" in text
        for text in texts
    )
    assert any(
        "Fix: Open full table mapping — Owner Details" in text
        for text in texts
    )
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "Status" in owner_texts
    assert any("Blank row — check mapping" in text for text in owner_texts)


def _row_editor_labels(root):
    return [
        control.label for control in _walk(root)
        if isinstance(control, ft.TextField)
        and (control.label or "").startswith("Row ")
    ]


def test_editing_checkbox_survives_apply_fill_for_owner_details(monkeypatch):
    """Applying a whole-column Khewat No. must not remove row editing."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(
        root, "Name of Owner\tQaum\tHissa\tRaqba\n"
              "Ali s/o Muhammad\tRajput\t1/4\t2-0-0\n"
    )
    mode = _dropdown(root, "Column mapping method")
    mode.value = "grid"
    mode.on_change(object())
    _button(root, "Open full table mapping — Owner Details").on_click(object())
    dialog = page.dialogs[-1]
    checkbox = _checkbox(dialog, "Enable editing mode — Owner Details")
    assert checkbox.value is True

    for column, field in enumerate(
        ("owner_name", "caste", "share", "area"), start=1
    ):
        control = _dropdown(dialog, f"Column {column} field")
        control.value = field
        control.on_change(object())
        dialog = page.dialogs[-1]

    fill = _dropdown(dialog, "Field to fill")
    fill.value = "khewat_no"
    fill.on_change(object())
    dialog = page.dialogs[-1]
    _text_field(dialog, "Value for every row").value = "12"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]

    assert _checkbox(dialog, "Enable editing mode — Owner Details").value is True
    editors = _row_editor_labels(dialog)
    assert any("Owner Name" in label for label in editors)
    assert any("Owner Area" in label for label in editors)
    assert any("Khewat No." in label for label in editors)

    checkbox = _checkbox(dialog, "Enable editing mode — Owner Details")
    checkbox.value = False
    checkbox.on_change(object())
    dialog = page.dialogs[-1]
    assert _row_editor_labels(dialog) == []
    assert any("Editing is off" in text for text in _dialog_texts(dialog))

    checkbox = _checkbox(dialog, "Enable editing mode — Owner Details")
    checkbox.value = True
    checkbox.on_change(object())
    dialog = page.dialogs[-1]
    assert _row_editor_labels(dialog)

    _button(dialog, "Done").on_click(object())


def test_land_dialog_has_editing_checkbox(monkeypatch):
    """Dataset A gets the same explicit editing control as Dataset B."""
    _page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    mode = _dropdown(root, "Column mapping method")
    mode.value = "grid"
    mode.on_change(object())
    _button(root, "Open full table mapping — Land Details").on_click(object())
    dialog = _page.dialogs[-1]
    checkbox = _checkbox(dialog, "Enable editing mode — Land Details")
    assert checkbox.value is True


def test_mapped_owner_values_do_not_report_blank_dataset_b(monkeypatch):
    """A fully mapped, populated Dataset B stays clean after Khewat fill."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(
        root, "Name of Owner\tQaum\tHissa\tRaqba\n"
              "Ali s/o Muhammad\tRajput\t1/4\t2-0-0\n"
    )
    mode = _dropdown(root, "Column mapping method")
    mode.value = "grid"
    mode.on_change(object())
    _button(root, "Open full table mapping — Owner Details").on_click(object())
    dialog = page.dialogs[-1]
    for column, field in enumerate(
        ("owner_name", "caste", "share", "area"), start=1
    ):
        control = _dropdown(dialog, f"Column {column} field")
        control.value = field
        control.on_change(object())
        dialog = page.dialogs[-1]
    fill = _dropdown(dialog, "Field to fill")
    fill.value = "khewat_no"
    fill.on_change(object())
    dialog = page.dialogs[-1]
    _text_field(dialog, "Value for every row").value = "12"
    _button(dialog, "Apply to every row").on_click(object())
    dialog = page.dialogs[-1]
    _button(dialog, "Done").on_click(object())

    _button(root, "Build preview & checkage").on_click(object())
    texts = _dialog_texts(root)
    assert not any("no mapped value reached Dataset B" in text for text in texts)
    assert not any("Blank row — check mapping" in text for text in texts)
    assert not any("has no mapped column" in text for text in texts)
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert "Ali" in owner_texts
    assert "2-0-0" in owner_texts
    assert "OK" in owner_texts


def test_preview_issues_are_numbered_and_shown_on_status(monkeypatch):
    """Every advisory issue has a reference a user can quote back."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\tbanana\n")

    _button(root, "Build preview & checkage").on_click(object())

    texts = _dialog_texts(root)
    issue_headings = [
        text for text in texts if " · Problem: " in text
    ]
    assert issue_headings
    assert all(text.startswith("NAQ-") for text in issue_headings)
    numbers = [text.split(" ", 1)[0] for text in issue_headings]
    assert len(numbers) == len(set(numbers))
    owner_texts = _datatable_texts(_owner_preview_table(root))
    assert numbers[0] in " ".join(owner_texts)


def test_preview_issues_can_be_copied_with_one_click(monkeypatch):
    """Numbered problems and fixes are copyable as a single block."""
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\tbanana\n")
    _button(root, "Build preview & checkage").on_click(object())

    clipboard = next(
        service for service in page.services if isinstance(service, FakeClipboard)
    )
    _button(root, "Copy all issues").on_click(object())
    assert clipboard.values
    copied = clipboard.values[-1]
    assert "NAQ-" in copied
    assert "banana" in copied
    assert "Fix:" in copied

    _button(root, "Copy this issue").on_click(object())
    assert len(clipboard.values) == 2
    assert "NAQ-" in clipboard.values[-1]
    assert "Fix:" in clipboard.values[-1]


def test_rounding_controls_offer_scope_precision_and_column_choices(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))

    scope = _dropdown(root, "Rounding scope")
    assert {option.key for option in scope.options} == set(
        naqsha.ROUNDING_SCOPE_LABELS
    )
    assert scope.value == "display_checkage"
    precision = _dropdown(root, "Rounding precision")
    assert {option.key for option in precision.options} == set(
        naqsha.PRECISION_MODE_LABELS
    )
    method = _dropdown(root, "Rounding method")
    assert method.value == "none"
    decimals = _dropdown(root, "Decimal places")
    assert decimals.value == "2"
    assert _dropdown(root, "Land Raqba method") is not None
    assert _dropdown(root, "Owner Raqba decimals") is not None

    precision.value = "per_column"
    precision.on_change(object())
    assert method.visible is False
    assert decimals.visible is False
    assert any(
        "Each area column uses its own method" in text
        for text in _dialog_texts(root)
    )

    precision.value = "fixed_2"
    precision.on_change(object())
    assert method.visible is True
    assert decimals.visible is False


def test_rounding_selection_clears_tiny_checkage_artifact(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(
        root,
        "Khewat No\tRaqba\n959\t501.0000000000000000000000001m\n",
    )
    _load_owner_paste(
        root, "Name of Owner\tRaqba\nAli s/o Muhammad\t501m\n",
    )
    _button(root, "Build preview & checkage").on_click(object())
    assert any(
        "does not match land total" in text for text in _dialog_texts(root)
    )

    _dropdown(root, "Rounding scope").value = "display_checkage"
    _dropdown(root, "Rounding method").value = "round"
    _dropdown(root, "Decimal places").value = "0"
    _button(root, "Apply & save rounding").on_click(object())

    assert page.rounding_store["options"]["method"] == "round"
    assert page.rounding_store["options"]["decimals"] == 0
    assert not any(
        "does not match land total" in text for text in _dialog_texts(root)
    )
    assert any("Checkage: 1/1 (valid)" in text for text in _dialog_texts(root))
    assert any("No preview issues found" in text for text in _dialog_texts(root))
    land_texts = _datatable_texts(_land_preview_table(root))
    assert "501" in land_texts


def test_rounding_changes_recheck_immediately_and_seed_per_column(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(
        root,
        "Khewat No\tRaqba\n959\t501.0000000000000000000000001m\n",
    )
    _load_owner_paste(
        root, "Name of Owner\tRaqba\nAli s/o Muhammad\t501m\n",
    )
    _button(root, "Build preview & checkage").on_click(object())
    assert any(
        "does not match land total" in text for text in _dialog_texts(root)
    )

    # Changing a rounding control rebuilds the preview immediately; the
    # preference is only persisted by "Apply & save rounding".
    method = _dropdown(root, "Rounding method")
    method.value = "round"
    method.on_change(object())
    assert not any(
        "does not match land total" in text for text in _dialog_texts(root)
    )
    assert page.rounding_store["options"]["method"] == "none"

    decimals = _dropdown(root, "Decimal places")
    decimals.value = "0"
    decimals.on_change(object())
    assert any("Checkage: 1/1 (valid)" in text for text in _dialog_texts(root))

    # Switching to per-column starts from the visible global choice instead
    # of silently resetting every column to "No rounding (exact)".
    precision = _dropdown(root, "Rounding precision")
    precision.value = "per_column"
    precision.on_change(object())
    assert _dropdown(root, "Land Raqba method").value == "round"
    assert _dropdown(root, "Owner Raqba method").value == "round"
    assert _dropdown(root, "Totals / checkage method").value == "round"
    assert _dropdown(root, "Totals / checkage decimals").value == "0"
    assert not any(
        "does not match land total" in text for text in _dialog_texts(root)
    )


def test_per_column_raqba_rounding_clears_tiny_checkage_without_totals_method(
    monkeypatch,
):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(
        root,
        "Khewat No\tRaqba\n959\t501m\n",
    )
    _load_owner_paste(
        root,
        "Name of Owner\tRaqba\n"
        "Ali s/o Muhammad\t501.0000000000000000000000001m\n",
    )
    _button(root, "Build preview & checkage").on_click(object())
    assert any(
        "does not match land total" in text for text in _dialog_texts(root)
    )

    precision = _dropdown(root, "Rounding precision")
    precision.value = "per_column"
    precision.on_change(object())
    for label in ("Land Raqba", "Owner Raqba"):
        _dropdown(root, f"{label} decimals").value = "0"
        _dropdown(root, f"{label} decimals").on_change(object())
        _dropdown(root, f"{label} method").value = "round"
        _dropdown(root, f"{label} method").on_change(object())

    assert _dropdown(root, "Totals / checkage method").value == "none"
    assert not any(
        "does not match land total" in text for text in _dialog_texts(root)
    )
    assert any("Checkage: 1/1 (valid)" in text for text in _dialog_texts(root))
    assert any(
        "Totals/checkage inherits the matching Raqba rounding" in text
        for text in _dialog_texts(root)
    )


def test_field_requirements_dialog_can_mark_any_field(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _button(root, "Field requirements…").on_click(object())
    dialog = page.dialogs[-1]

    khewat = _checkbox(dialog, "Land Details — Required: Khewat No.")
    assert khewat.value is True
    area = _checkbox(dialog, "Land Details — Required: Area (K-M-S / Sq. Ft.)")
    assert area.value is False
    assert _checkbox(
        dialog, "Owner Details — Required: Owner Name & Relation/Parentage"
    ).value is True

    area.value = True
    area.on_change(object())
    assert page.field_requirements["land"]["area"] is True

    khewat.value = False
    khewat.on_change(object())
    assert page.field_requirements["land"]["khewat_no"] is False


def test_preview_khewat_field_fills_blank_rows_at_any_stage(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t2-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())

    assert any(
        "Khewat No." in text and "required field" in text
        for text in _dialog_texts(root)
    )
    _text_field(
        root, "Khewat No. for blank rows (both datasets)"
    ).value = "77"
    _button(root, "Apply to blank rows").on_click(object())

    assert not any(
        "Khewat No." in text and "required field" in text
        for text in _dialog_texts(root)
    )
    assert any("Khewat 77" in text for text in _dialog_texts(root))
    assert any(
        "Checkage: 1/1 (valid)" in text for text in _dialog_texts(root)
    )
    assert "77" in _datatable_texts(_land_preview_table(root))

    _button(root, "Clear all loaded files/data").on_click(object())
    assert _text_field(
        root, "Khewat No. for blank rows (both datasets)"
    ).value == ""


def _saved_record_sample():
    return {
        "id": 1,
        "province": "Punjab",
        "district": "Lahore",
        "tehsil": "Model Town",
        "qanoongoi": "Q-1",
        "mauza": "Test Mauza",
        "khewat_no": "12",
        "khatoni_no": "101",
        "source_note": "Synthetic test source",
        "rounding": {},
        "land_rows": [{
            "id": 1, "khewat_no": "12", "khatoni_no": "101",
            "square_no": "5", "killa_no": "23", "land_type": "Nehri",
            "area_text": "2-0-0", "area_marla": Decimal("40"),
            "custom_values": {"mutation": "M-17"},
        }],
        "owner_rows": [{
            "id": 1, "owner_name": "Ali", "relation": "s/o",
            "parent_name": "Muhammad", "owner_name_raw": "Ali s/o Muhammad",
            "caste": "Rajput", "share_text": "1/4", "area_text": "1-0-0",
            "area_marla": Decimal("20"), "share_text_corrected": "1/4",
            "share_numerator": 1, "share_denominator": 4,
            "share_calculation": {},
            "custom_values": {"cnic": "35202-0000000-1"},
        }],
    }


def test_naqsha_layout_selector_switches_preview_to_print_sheet(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(
        root,
        "Khewat No\tKhatoni No\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
        "12\t101\t5\t24\tNehri\t10k5m\n",
    )
    _load_owner_paste(
        root, "Name of Owner\tQaum\tHissa\tRaqba\n"
        "Ali s/o Muhammad\tRajput\t1/4\t1-0-0\n",
    )
    _button(root, "Build preview & checkage").on_click(object())

    layout = _dropdown(root, "Naqsha layout")
    assert layout.value == "detailed"
    assert "Status" in _datatable_texts(_land_preview_table(root))

    layout.value = "sheet"
    layout.on_change(object())
    sheet_texts = _datatable_texts(_land_preview_table(root))
    assert "2-0-0" in sheet_texts and "10k5m" in sheet_texts
    assert "Status" not in sheet_texts
    assert _text_containing(root, "not an official Alif form")

    layout.value = "detailed"
    layout.on_change(object())
    assert "Status" in _datatable_texts(_land_preview_table(root))


def test_preview_print_uses_the_selected_layout(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())
    _dropdown(root, "Naqsha layout").value = "sheet"
    _dropdown(root, "Naqsha layout").on_change(object())

    printed = []
    monkeypatch.setattr(
        naqsha, "print_naqsha_pdf",
        lambda payload, job_name: printed.append((payload, job_name)) or "job.pdf",
    )
    asyncio.run(_button(root, "Print preview PDF").on_click(object()))

    assert len(printed) == 1
    payload, job_name = printed[0]
    assert payload.startswith(b"%PDF")
    assert job_name == "naqsha_preview"
    assert _text_containing(root, "sent to the Windows default printer")


def test_saved_khewat_dialog_switches_layout_and_has_pdf_actions(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[_saved_record_sample()],
    )
    _button(root, "View").on_click(object())
    dialog = page.dialogs[-1]

    layout = _dropdown(dialog, "Naqsha layout")
    assert layout.value == "detailed"
    assert _button(dialog, "Save PDF…") is not None
    assert _button(dialog, "Print PDF") is not None
    assert "M-17" in _datatable_texts(
        next(
            table for table in _walk(dialog)
            if isinstance(table, ft.DataTable)
            and "Khewat" in _datatable_texts(table)
        )
    )

    layout.value = "sheet"
    layout.on_change(object())
    sheet_texts = [
        text for table in _walk(dialog) if isinstance(table, ft.DataTable)
        for text in _datatable_texts(table)
    ]
    assert "M-17" in sheet_texts
    assert "35202-0000000-1" in sheet_texts
    assert _text_containing(dialog, "Lahore · Model Town · Q-1 · Test Mauza")
    assert _text_containing(dialog, "not an official government Alif form")


def _alif_snapshot(record, *, direction="ltr", header_templates=None):
    document = naqsha_layout_service.build_naqsha_layout_document(
        [naqsha_service.summarize_naqsha_record(record)],
        location=record,
        source_note=record.get("source_note") or "",
        custom_fields={"land": [], "owner": []},
        layout="sheet",
        direction=direction,
        header_templates=header_templates,
    )
    document.update({
        "document_type": "alif",
        "record_id": record["id"],
        "title": "Naqsha Alif",
        "disclaimer": (
            "Application-generated Alif record built only from saved Naqsha "
            "data. No official government fields."
        ),
    })
    return {
        "id": 1,
        "record_id": record["id"],
        "created_at": "2026-12-03T09:00:00+00:00",
        "updated_at": "2026-12-03T09:00:00+00:00",
        "document": document,
    }


def _all_table_texts(root):
    return [
        text for table in _walk(root) if isinstance(table, ft.DataTable)
        for text in _datatable_texts(table)
    ]


def test_saved_record_alif_dialog_creates_snapshot_and_pdf_actions(monkeypatch):
    record = _saved_record_sample()
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[record],
    )
    monkeypatch.setattr(naqsha, "get_alif_document", lambda record_id: None)
    created = []
    monkeypatch.setattr(
        naqsha, "create_or_refresh_alif_document",
        lambda record_id: created.append(record_id) or _alif_snapshot(record),
    )

    _button(root, "Alif").on_click(object())
    dialog = page.dialogs[-1]
    assert _text_containing(dialog, "No saved Alif document exists")
    assert _button(dialog, "Create / refresh from khewat") is not None

    # PDF/print are guarded until the snapshot exists.
    asyncio.run(_button(dialog, "Save Alif PDF…").on_click(object()))
    assert _text_containing(
        dialog, "Create the Alif document first, then save its PDF"
    )
    asyncio.run(_button(dialog, "Print Alif").on_click(object()))
    assert _text_containing(
        dialog, "Create the Alif document first, then print it"
    )

    asyncio.run(
        _button(dialog, "Create / refresh from khewat").on_click(object())
    )
    assert created == [record["id"]]
    assert _text_containing(
        dialog, "Alif document created from the current saved khewat"
    )
    assert _text_containing(dialog, "No official government fields")
    assert "M-17" in _all_table_texts(dialog)
    assert "35202-0000000-1" in _all_table_texts(dialog)

    destinations = []
    monkeypatch.setattr(
        naqsha, "build_alif_pdf", lambda document: b"%PDF-alif",
    )
    monkeypatch.setattr(
        naqsha, "write_export_to_folder",
        lambda folder, filename, payload: (
            destinations.append((folder, filename, payload))
            or f"C:/out/{filename}"
        ),
    )
    asyncio.run(_button(dialog, "Save Alif PDF…").on_click(object()))
    assert len(destinations) == 1
    folder, filename, payload = destinations[0]
    assert folder == ""
    assert payload == b"%PDF-alif"
    assert filename.startswith("alif_Test_Mauza_12_")
    assert filename.endswith(".pdf")
    assert _text_containing(dialog, "Alif PDF saved to C:/out/")

    printed = []
    monkeypatch.setattr(
        naqsha, "print_alif_pdf",
        lambda payload, job_name: (
            printed.append((payload, job_name)) or "alif.pdf"
        ),
    )
    asyncio.run(_button(dialog, "Print Alif").on_click(object()))
    assert printed == [(b"%PDF-alif", "naqsha_alif")]
    assert _text_containing(
        dialog, "Alif PDF sent to the Windows default printer"
    )


def test_saved_record_alif_dialog_shows_existing_snapshot_and_refreshes(
    monkeypatch,
):
    record = _saved_record_sample()
    snapshot = _alif_snapshot(record)
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[record],
    )
    monkeypatch.setattr(
        naqsha, "get_alif_document", lambda record_id: snapshot,
    )
    refreshed = []
    monkeypatch.setattr(
        naqsha, "create_or_refresh_alif_document",
        lambda record_id: (
            refreshed.append(record_id) or _alif_snapshot(record)
        ),
    )

    _button(root, "Alif").on_click(object())
    dialog = page.dialogs[-1]
    assert _text_containing(dialog, "Lahore · Model Town · Q-1 · Test Mauza")
    assert _text_containing(
        dialog, "Snapshot saved: 2026-12-03T09:00:00+00:00"
    )
    assert "M-17" in _all_table_texts(dialog)

    asyncio.run(
        _button(dialog, "Create / refresh from khewat").on_click(object())
    )
    assert refreshed == [record["id"]]
    assert _text_containing(
        dialog, "Alif document refreshed from the current saved khewat"
    )


def test_preview_uses_settings_direction_and_merged_headers(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        preview_defaults={"direction": "rtl"},
        header_templates={
            "land": (
                "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
                "Square | Killa | Qism | Area"
            ),
            "owner": [],
        },
    )
    _load_land_paste(
        root,
        "Khewat No\tKhatoni No\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n",
    )
    _load_owner_paste(
        root, "Name of Owner\tQaum\tHissa\tRaqba\n"
        "Ali s/o Muhammad\tRajput\t1/4\t1-0-0\n",
    )
    _button(root, "Build preview & checkage").on_click(object())
    layout = _dropdown(root, "Naqsha layout")
    layout.value = "sheet"
    layout.on_change(object())

    table = _land_preview_table(root)
    assert table.rtl is True
    assert "Land details" in _datatable_texts(table)
    labels = table.columns[2].label
    assert isinstance(labels, ft.Column)
    label_texts = [
        control.value for control in labels.controls
        if isinstance(control, ft.Text)
    ]
    assert label_texts[:2] == ["Land details", "Square"]


def test_alif_dialog_uses_snapshot_direction_and_headers(monkeypatch):
    record = _saved_record_sample()
    snapshot = _alif_snapshot(
        record,
        direction="rtl",
        header_templates={
            "land": naqsha_service.parse_naqsha_header_rows(
                "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
                "Square | Killa | Qism | Area"
            ),
            "owner": [],
        },
    )
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[record],
    )
    monkeypatch.setattr(
        naqsha, "get_alif_document", lambda record_id: snapshot,
    )

    _button(root, "Alif").on_click(object())
    dialog = page.dialogs[-1]
    assert dialog.rtl is True
    tables = [
        control for control in _walk(dialog)
        if isinstance(control, ft.DataTable)
    ]
    assert tables and all(table.rtl is True for table in tables)
    assert "Land details" in _all_table_texts(dialog)


def test_saved_record_view_uses_settings_direction(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        preview_defaults={"direction": "rtl"},
        header_templates={
            "land": (
                "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
                "Square | Killa | Qism | Area"
            ),
            "owner": [],
        },
        saved_records=[_saved_record_sample()],
    )
    _button(root, "View").on_click(object())
    dialog = page.dialogs[-1]
    assert dialog.rtl is True
    layout = _dropdown(dialog, "Naqsha layout")
    layout.value = "sheet"
    layout.on_change(object())
    tables = [
        control for control in _walk(dialog)
        if isinstance(control, ft.DataTable)
    ]
    assert tables and all(table.rtl is True for table in tables)
    assert "Land details" in _all_table_texts(dialog)


def test_preview_excel_action_exports_workbook(monkeypatch):
    page, root = _page_with_workbook(monkeypatch, _xlsx_bytes([
        ("Sheet1", [["Notes"], ["nothing"]]),
    ]))
    _load_land_paste(root, "Khewat No\tRaqba\n12\t2-0-0\n")
    _load_owner_paste(root, "Name of Owner\tRaqba\nAli s/o Muhammad\t1-0-0\n")
    _button(root, "Build preview & checkage").on_click(object())
    _text_field(root, "District").value = "Lahore"
    _text_field(root, "Tehsil").value = "Model Town"
    _text_field(root, "Qanoongoi").value = "Q-1"
    _text_field(root, "Mauza").value = "Test Mauza"

    saved = []
    monkeypatch.setattr(
        naqsha, "write_export_to_folder",
        lambda folder, filename, payload: (
            saved.append((folder, filename, payload))
            or f"C:/out/{filename}"
        ),
    )
    asyncio.run(_button(root, "Save preview Excel…").on_click(object()))

    assert len(saved) == 1
    _folder, filename, payload = saved[0]
    assert filename.startswith("naqsha_Test_Mauza_12_")
    assert filename.endswith(".xlsx")
    workbook = load_workbook(BytesIO(payload))
    assert workbook.sheetnames == [
        "Summary", "Land Details", "Owner Details", "Warnings", "Notes",
    ]
    assert "preview export" in str(workbook["Summary"]["A1"].value)
    owner_text = " ".join(
        str(cell.value) for row in workbook["Owner Details"].iter_rows()
        for cell in row if cell.value is not None
    )
    assert "Ali s/o Muhammad" in owner_text
    assert _text_containing(root, "Naqsha Excel saved to C:/out/")


def test_saved_records_excel_action_exports_search_result(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[_saved_record_sample()],
    )
    saved = []
    monkeypatch.setattr(
        naqsha, "write_export_to_folder",
        lambda folder, filename, payload: (
            saved.append((folder, filename, payload))
            or f"C:/out/{filename}"
        ),
    )
    asyncio.run(_button(root, "Export saved Excel…").on_click(object()))

    assert len(saved) == 1
    _folder, filename, payload = saved[0]
    assert filename.startswith("naqsha_saved_Test_Mauza_12_")
    assert filename.endswith(".xlsx")
    workbook = load_workbook(BytesIO(payload))
    assert "saved khewat" in str(workbook["Summary"]["A1"].value)
    owner_text = " ".join(
        str(cell.value) for row in workbook["Owner Details"].iter_rows()
        for cell in row if cell.value is not None
    )
    assert "Ali s/o Muhammad" in owner_text
    assert _text_containing(root, "Saved-khewat Excel exported")


def test_saved_record_history_dialog_shows_audit_entries(monkeypatch):
    record = _saved_record_sample()
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[record],
    )
    monkeypatch.setattr(
        naqsha, "list_naqsha_record_history",
        lambda record_id: [{
            "id": 3, "record_id": record_id, "action": "updated",
            "district": "Lahore", "tehsil": "Model Town",
            "qanoongoi": "Q-1", "mauza": "Test Mauza", "khewat_no": "12",
            "created_at": "2026-12-04T09:00:00+00:00",
            "land_rows": 1, "owner_rows": 1, "snapshot": {},
        }],
    )

    _button(root, "History").on_click(object())
    dialog = page.dialogs[-1]
    assert _text_containing(dialog, "Re-saved · Khewat 12")
    assert _text_containing(dialog, "2026-12-04 09:00:00")
    assert _text_containing(dialog, "Land rows: 1 · Owners: 1")
    assert _text_containing(dialog, "Read-only audit trail")


def test_all_history_dialog_includes_deleted_snapshots(monkeypatch):
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[_saved_record_sample()],
    )
    monkeypatch.setattr(
        naqsha, "list_naqsha_history",
        lambda: [{
            "id": 9, "record_id": None, "action": "deleted",
            "district": "Lahore", "tehsil": "Model Town",
            "qanoongoi": "Q-1", "mauza": "Test Mauza", "khewat_no": "12",
            "created_at": "2026-12-04T10:00:00+00:00",
            "land_rows": 2, "owner_rows": 3, "snapshot": {},
        }],
    )

    _button(root, "All history").on_click(object())
    dialog = page.dialogs[-1]
    assert _text_containing(dialog, "Deleted · Khewat 12")
    assert _text_containing(dialog, "Land rows: 2 · Owners: 3")


def test_reuse_loads_saved_khewat_into_preview_and_rounding(monkeypatch):
    record = _saved_record_sample()
    record["rounding"] = naqsha_service.normalize_rounding_options({
        "scope": "display_checkage",
        "precision_mode": "global",
        "method": "round",
        "decimals": 2,
    })
    page, root = _page_with_workbook(
        monkeypatch,
        _xlsx_bytes([("Sheet1", [["Notes"], ["nothing"]])]),
        saved_records=[record],
    )
    monkeypatch.setattr(
        naqsha, "get_naqsha_record", lambda record_id: record,
    )

    _button(root, "Reuse").on_click(object())

    assert _text_field(root, "District").value == "Lahore"
    assert _text_field(root, "Tehsil").value == "Model Town"
    assert _text_field(root, "Qanoongoi").value == "Q-1"
    assert _text_field(root, "Mauza").value == "Test Mauza"
    assert _text_field(root, "Source note (optional)").value == (
        "Synthetic test source"
    )
    assert _dropdown(root, "Rounding method").value == "round"
    assert _dropdown(root, "Decimal places").value == "2"
    assert _text_containing(root, "loaded into the preview")
    assert _text_containing(root, "Khewat 12")
    assert "Ali" in _all_table_texts(root)
