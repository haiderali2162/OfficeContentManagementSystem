"""Naqsha Bay screen tests (NAQ-9B)."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import flet as ft

from services import naqsha_service
from services import naqsha_bay_service as bay
from services import naqsha_font_service
from services import naqsha_pdf_service as pdf
from ui.pages import naqsha


class FakePage:
    def __init__(self):
        self.services = []
        self.dialogs = []
        self.updated = 0

    def update(self):
        self.updated += 1

    def show_dialog(self, dialog):
        self.dialogs.append(dialog)

    def pop_dialog(self):
        if self.dialogs:
            self.dialogs.pop()

    def run_task(self, handler, *args):
        return asyncio.run(handler(*args))


class FakeClipboard:
    async def set(self, value):
        return None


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


def _find_all(root, predicate):
    return [control for control in _walk(root) if predicate(control)]


def _icon_button_by_tooltip(root, tooltip, index=0):
    controls = _find_all(
        root,
        lambda item: isinstance(item, ft.IconButton)
        and getattr(item, "tooltip", None) == tooltip,
    )
    assert len(controls) > index, f"Icon button '{tooltip}' was not found"
    return controls[index]


def _label(control):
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


def _text_containing(root, snippet):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Text)
        and snippet in (getattr(item, "value", "") or ""),
    )
    assert control is not None, f"Text containing '{snippet}' was not found"
    return control


def _all_texts(root):
    return [
        str(getattr(item, "value", "") or "")
        for item in _walk(root)
        if isinstance(item, ft.Text)
    ]


def _field_by_key(root, key):
    control = _find(
        root,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "key", None) == key,
    )
    assert control is not None, f"Text field '{key}' was not found"
    return control


def _field_by_label(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Text field '{label}' was not found"
    return control


def _dropdown_by_label(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Dropdown)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Dropdown '{label}' was not found"
    return control


def _checkbox_by_label(root, label):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Checkbox)
        and getattr(item, "label", None) == label,
    )
    assert control is not None, f"Checkbox '{label}' was not found"
    return control


def _record(owner_area: Decimal = Decimal("20")):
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
            "custom_values": {},
        }],
        "owner_rows": [{
            "id": 1, "owner_name": "Ali", "relation": "s/o",
            "parent_name": "Muhammad", "owner_name_raw": "Ali s/o Muhammad",
            "caste": "Rajput", "share_text": "1/2", "area_text": "1-0-0",
            "area_marla": owner_area, "share_text_corrected": "1/2",
            "share_numerator": 1, "share_denominator": 2,
            "share_calculation": {}, "custom_values": {},
        }],
    }


def _build_page(monkeypatch, record, state):
    async def choose_default(*_args, **_kwargs):
        return "default"

    def get_custom_fields(dataset):
        return []

    monkeypatch.setattr(ft, "FilePicker", type("FakePicker", (), {}))
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    monkeypatch.setattr(naqsha, "ask_location_choice", choose_default)
    monkeypatch.setattr(naqsha, "get_default_file_location", lambda: "")
    monkeypatch.setattr(
        naqsha, "list_naqsha_context_suggestions", lambda: {},
    )
    monkeypatch.setattr(
        naqsha, "list_naqsha_records", lambda **_kwargs: [record],
    )
    monkeypatch.setattr(naqsha, "get_custom_fields", get_custom_fields)
    monkeypatch.setattr(
        naqsha_service, "get_custom_fields", get_custom_fields,
    )
    monkeypatch.setattr(
        naqsha, "add_custom_field", lambda dataset, label: {},
    )
    monkeypatch.setattr(
        naqsha, "delete_custom_field", lambda dataset, key: True,
    )
    monkeypatch.setattr(
        naqsha, "get_field_requirements",
        lambda dataset, custom_fields=None: {},
    )
    monkeypatch.setattr(
        naqsha, "set_field_requirement",
        lambda dataset, field, required, custom_fields=None: {},
    )
    monkeypatch.setattr(
        naqsha, "get_rounding_options",
        lambda: naqsha.normalize_rounding_options(),
    )
    monkeypatch.setattr(
        naqsha, "save_rounding_options",
        lambda raw: naqsha.normalize_rounding_options(raw),
    )
    monkeypatch.setattr(
        naqsha, "get_naqsha_preview_defaults",
        lambda: naqsha_service.normalize_naqsha_preview_defaults(),
    )
    monkeypatch.setattr(
        naqsha, "get_naqsha_header_templates", lambda: {},
    )
    monkeypatch.setattr(naqsha, "get_heading_templates", lambda: [])

    monkeypatch.setattr(
        naqsha, "get_bay_settings", lambda: dict(state["settings"]),
    )

    def set_settings(values):
        state["settings"] = bay.normalize_bay_settings(values)
        return dict(state["settings"])

    monkeypatch.setattr(naqsha, "set_bay_settings", set_settings)
    monkeypatch.setattr(
        naqsha, "list_bay_custom_columns",
        lambda: [dict(column) for column in state["columns"]],
    )

    def add_column(values):
        column = {
            "id": len(state["columns"]) + 1,
            "column_key": str(values.get("label_en") or "column")
            .casefold().replace(" ", "_"),
            "label_en": str(values.get("label_en") or ""),
            "label_ur": str(values.get("label_ur") or ""),
            "source": str(values.get("source") or "manual"),
            "source_field": str(values.get("source_field") or ""),
            "formula": str(values.get("formula") or ""),
            "include_in_checkage": bool(
                values.get("include_in_checkage")
            ),
            "checkage_side": str(
                values.get("checkage_side") or "possession"
            ),
            "sort_order": len(state["columns"]) + 1,
        }
        state["columns"].append(column)
        return dict(column)

    monkeypatch.setattr(naqsha, "add_bay_custom_column", add_column)

    def update_column(column_id, values):
        for column in state["columns"]:
            if column["id"] == column_id:
                column.update(values)
                return dict(column)
        raise AssertionError("column not found")

    monkeypatch.setattr(
        naqsha, "update_bay_custom_column", update_column,
    )

    def delete_column(column_id):
        before = len(state["columns"])
        state["columns"] = [
            column for column in state["columns"]
            if column["id"] != column_id
        ]
        return len(state["columns"]) != before

    monkeypatch.setattr(
        naqsha, "delete_bay_custom_column", delete_column,
    )
    monkeypatch.setattr(
        naqsha, "list_bay_possessions",
        lambda record_id: dict(state["possessions"]),
    )

    def save_possessions(record_id, entries):
        saved = {}
        for owner_id, entry in entries.items():
            text = str(entry.get("possession_text") or "").strip()
            hidden = entry.get("possession_marla")
            saved[int(owner_id)] = {
                "id": int(owner_id),
                "record_id": record_id,
                "owner_row_id": int(owner_id),
                "possession_text": text,
                # Mirror the real service: a hidden exact value wins over the
                # rounded text box (for example ``1-5-118`` for 25.4338).
                "possession_marla": (
                    hidden if hidden is not None
                    else (naqsha.parse_area_marla(text) if text else None)
                ),
                "custom_values": dict(
                    entry.get("custom_values") or {}
                ),
                "updated_at": "",
            }
        state["possessions"] = saved
        state["save_calls"].append(entries)
        return dict(saved)

    monkeypatch.setattr(naqsha, "save_bay_possessions", save_possessions)
    monkeypatch.setattr(
        naqsha, "get_bay_snapshot", lambda record_id: state["snapshot"],
    )

    def create_snapshot(record_id):
        document = bay.build_bay_document(
            record,
            possessions=state["possessions"],
            custom_columns=state["columns"],
            settings=state["settings"],
        )
        state["snapshot"] = {
            "id": 1,
            "record_id": record_id,
            "created_at": "2026-12-06T10:00:00+00:00",
            "updated_at": "2026-12-06T10:00:00+00:00",
            "document": document,
        }
        state["snapshot_calls"].append(record_id)
        return state["snapshot"]

    monkeypatch.setattr(
        naqsha, "create_or_refresh_bay_snapshot", create_snapshot,
    )

    def write_out(folder, filename, payload):
        state["writes"].append((folder, filename, payload))
        return f"C:/out/{filename}"

    monkeypatch.setattr(naqsha, "write_export_to_folder", write_out)
    monkeypatch.setattr(
        naqsha, "build_bay_pdf", lambda document: b"%PDF-bay",
    )
    monkeypatch.setattr(
        naqsha, "build_bay_excel", lambda document: b"xlsx-bay",
    )
    monkeypatch.setattr(
        naqsha, "bay_pdf_filename", lambda document: "bay_test.pdf",
    )
    monkeypatch.setattr(
        naqsha, "bay_excel_filename", lambda document: "bay_test.xlsx",
    )

    def print_pdf(payload, job_name="naqsha_bay"):
        state["prints"].append((payload, job_name))
        return "bay.pdf"

    monkeypatch.setattr(naqsha, "print_bay_pdf", print_pdf)

    page = FakePage()
    root = naqsha.build_naqsha_page(page)
    return page, root


def _state():
    return {
        "settings": bay.normalize_bay_settings({}),
        "columns": [],
        "possessions": {},
        "snapshot": None,
        "save_calls": [],
        "snapshot_calls": [],
        "writes": [],
        "prints": [],
    }


def test_bay_button_opens_dialog_and_saves_possession(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)

    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]
    assert _text_containing(dialog, "Naqsha Bay — Khewat 12")
    assert "Ali" in _all_texts(dialog)
    assert _button(dialog, "Save possession") is not None

    possession = _field_by_key(dialog, "bay_possession_1")
    possession.value = "1-0-0"
    possession.on_change(SimpleNamespace(control=possession))
    asyncio.run(_button(dialog, "Save possession").on_click(object()))

    assert state["save_calls"]
    assert state["save_calls"][0][1]["possession_text"] == "1-0-0"
    assert _text_containing(dialog, "Bay possession saved")
    assert "Barabar" in _all_texts(dialog)


def test_bay_outputs_require_a_snapshot_then_export(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    asyncio.run(_button(dialog, "Save Bay PDF…").on_click(object()))
    assert _text_containing(dialog, "Create the Bay snapshot first")
    asyncio.run(_button(dialog, "Save Bay Excel…").on_click(object()))
    assert _text_containing(dialog, "then save its Excel workbook")
    asyncio.run(_button(dialog, "Print Bay").on_click(object()))
    assert _text_containing(dialog, "then print it")

    asyncio.run(
        _button(dialog, "Create / refresh snapshot").on_click(object())
    )
    assert state["snapshot_calls"] == [1]
    assert _text_containing(dialog, "Bay snapshot created")

    asyncio.run(_button(dialog, "Save Bay PDF…").on_click(object()))
    assert state["writes"][0][1] == "bay_test.pdf"
    assert state["writes"][0][2] == b"%PDF-bay"
    assert _text_containing(dialog, "Bay PDF saved to C:/out/bay_test.pdf")

    asyncio.run(_button(dialog, "Save Bay Excel…").on_click(object()))
    assert state["writes"][1][1] == "bay_test.xlsx"
    assert state["writes"][1][2] == b"xlsx-bay"
    assert _text_containing(dialog, "Bay Excel saved to C:/out/bay_test.xlsx")

    asyncio.run(_button(dialog, "Print Bay").on_click(object()))
    assert state["prints"] == [(b"%PDF-bay", "naqsha_bay")]
    assert _text_containing(
        dialog, "Bay PDF sent to the Windows default printer"
    )


def test_bay_difference_setting_and_custom_column_manager(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    difference_heading = bay.heading_for("difference", state["settings"])
    assert difference_heading not in _all_texts(dialog)

    checkbox = _checkbox_by_label(dialog, "Show signed difference")
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert state["settings"]["show_negative_sign"] is True
    assert bay.heading_for(
        "difference", state["settings"]
    ) in _all_texts(page.dialogs[-1])

    _button(page.dialogs[-1], "Manage Bay columns…").on_click(object())
    columns_dialog = page.dialogs[-1]
    _field_by_label(columns_dialog, "English label").value = "Extra"
    _field_by_label(columns_dialog, "Urdu label").value = "اضافی"
    source = _dropdown_by_label(columns_dialog, "Column source")
    source.value = "manual"
    source.on_select(object())
    _button(columns_dialog, "Save column").on_click(object())

    assert state["columns"]
    assert state["columns"][0]["label_en"] == "Extra"
    assert _text_containing(columns_dialog, "Bay column saved")
    parent_texts = _all_texts(page.dialogs[0])
    expected_label = naqsha._bay_custom_label(
        state["columns"][0], state["settings"]
    )
    assert expected_label in parent_texts


def test_bay_area_format_selector_switches_between_kmf_and_marla(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    # Default display is Kanal-Marla-Feet: 20 marla is 1-0-0.
    assert "1-0-0" in _all_texts(dialog)
    area_format = _dropdown_by_label(dialog, "Area format")
    area_format.value = "marla"
    area_format.on_select(SimpleNamespace(control=area_format))

    assert state["settings"]["area_format"] == "marla"
    assert "20" in _all_texts(page.dialogs[-1])

    area_format = _dropdown_by_label(page.dialogs[-1], "Area format")
    area_format.value = "kmf"
    area_format.on_select(SimpleNamespace(control=area_format))

    assert state["settings"]["area_format"] == "kmf"
    assert "1-0-0" in _all_texts(page.dialogs[-1])


def test_bay_previous_status_toggle_and_editable_headings(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
        "show_previous_status": True,
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    # Default headings are English because the heading language is English.
    assert "Previous status" in _all_texts(dialog)
    assert "Current status" in _all_texts(dialog)
    # The saved Alif owner and land rows are shown as the previous status.
    assert "Ali" in _all_texts(dialog)
    assert "23" in _all_texts(dialog)

    _button(dialog, "Edit status headings…").on_click(object())
    headings_dialog = page.dialogs[-1]
    previous_en = _field_by_label(
        headings_dialog, "Previous status (English)"
    )
    previous_en.value = "Old record"
    current_en = _field_by_label(headings_dialog, "Current status (English)")
    current_en.value = "New record"
    _button(headings_dialog, "Save headings").on_click(object())

    assert state["settings"]["headings"]["previous_status"]["en"] == (
        "Old record"
    )
    assert state["settings"]["headings"]["current_status"]["en"] == (
        "New record"
    )
    parent = page.dialogs[-1]
    assert "Old record" in _all_texts(parent)
    assert "New record" in _all_texts(parent)

    toggle = _checkbox_by_label(parent, "Show previous status")
    assert toggle.value is True
    toggle.value = False
    toggle.on_change(SimpleNamespace(control=toggle))
    assert state["settings"]["show_previous_status"] is False
    hidden = page.dialogs[-1]
    assert "Old record" not in _all_texts(hidden)
    assert "New record" in _all_texts(hidden)

    toggle = _checkbox_by_label(hidden, "Show previous status")
    toggle.value = True
    toggle.on_change(SimpleNamespace(control=toggle))
    assert state["settings"]["show_previous_status"] is True
    assert "Old record" in _all_texts(page.dialogs[-1])


def test_bay_export_unit_and_correct_area_units(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    export_unit = _dropdown_by_label(dialog, "Export area unit")
    assert export_unit.value == "kmf"
    export_unit.value = "square_feet"
    export_unit.on_select(SimpleNamespace(control=export_unit))
    assert state["settings"]["export_area_format"] == "square_feet"
    # The screen entry format is separate from the export unit.
    assert state["settings"]["area_format"] == "kmf"

    # Enter a possession, switch the screen format to Marla, then correct.
    possession = _field_by_key(page.dialogs[-1], "bay_possession_1")
    possession.value = "1-0-0"
    possession.on_change(SimpleNamespace(control=possession))
    area_format = _dropdown_by_label(page.dialogs[-1], "Area format")
    area_format.value = "marla"
    area_format.on_select(SimpleNamespace(control=area_format))

    _button(page.dialogs[-1], "Correct area units").on_click(object())
    corrected = _field_by_key(page.dialogs[-1], "bay_possession_1")
    assert corrected.value == "20m"
    assert _text_containing(page.dialogs[-1], "Corrected 1 possession area")


def test_bay_same_as_ownership_checkbox_fills_exact_area(monkeypatch):
    state = _state()
    page, root = _build_page(
        monkeypatch, _record(owner_area=Decimal("25.4338")), state
    )
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    checkbox = _checkbox_by_label(dialog, "= Ownership")
    assert checkbox.value is False
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))

    field = _field_by_key(page.dialogs[-1], "bay_possession_1")
    # A fractional ownership area still shows the K-M-F box; the exact marla
    # value is carried separately so the copied possession is not rounded.
    assert field.value == "1-5-118"
    assert field.read_only is True

    asyncio.run(
        _button(page.dialogs[-1], "Save possession").on_click(object())
    )
    assert state["save_calls"][0][1]["possession_text"] == "1-5-118"
    assert state["save_calls"][0][1]["possession_marla"] == Decimal("25.4338")
    assert state["possessions"][1]["possession_marla"] == Decimal("25.4338")
    assert "Barabar" in _all_texts(page.dialogs[-1])


def test_bay_pdf_page_setup_dialog_saves_orientation_and_custom_size(
    monkeypatch,
):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF page setup…").on_click(object())
    setup = page.dialogs[-1]

    orientation = _dropdown_by_label(setup, "PDF orientation")
    page_size = _dropdown_by_label(setup, "PDF page size")
    width = _field_by_label(setup, "Custom width (mm)")
    height = _field_by_label(setup, "Custom height (mm)")
    assert orientation.value == "landscape"
    assert page_size.value == "A4"
    assert width.disabled is True
    assert height.disabled is True

    page_size.value = "custom"
    page_size.on_select(SimpleNamespace(control=page_size))
    assert width.disabled is False
    assert height.disabled is False

    orientation.value = "portrait"
    width.value = "20"
    height.value = "300"
    _button(setup, "Save page setup").on_click(object())
    assert state["settings"]["pdf_orientation"] == "landscape"
    assert any(
        "must both be between" in text for text in _all_texts(setup)
    )

    width.value = "300"
    height.value = "200"
    _button(setup, "Save page setup").on_click(object())
    assert state["settings"]["pdf_orientation"] == "portrait"
    assert state["settings"]["pdf_page_size"] == "custom"
    assert state["settings"]["pdf_custom_width_mm"] == "300"
    assert state["settings"]["pdf_custom_height_mm"] == "200"


def test_bay_pdf_fonts_dialog_saves_fonts_and_sizes(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF fonts…").on_click(object())
    dialog = page.dialogs[-1]

    entries = naqsha_font_service.list_system_fonts()
    assert entries, "No system fonts were discovered"
    heading = _dropdown_by_label(dialog, "Heading font")
    body = _dropdown_by_label(dialog, "Body font")
    heading_size = _field_by_label(dialog, "Heading size (pt)")
    body_size = _field_by_label(dialog, "Body size (pt)")
    footer_size = _field_by_label(dialog, "Footer size (pt)")
    assert heading.value == ""
    assert body.value == ""
    assert heading_size.value == "15"
    assert body_size.value == "8"
    assert footer_size.value == "7"

    heading.value = entries[0]["key"]
    body.value = entries[0]["key"]
    heading_size.value = "22"
    body_size.value = "9.5"
    footer_size.value = "8"
    _button(dialog, "Save PDF fonts").on_click(object())

    assert state["settings"]["pdf_heading_font"] == entries[0]["key"]
    assert state["settings"]["pdf_heading_size"] == "22"
    assert state["settings"]["pdf_body_font"] == entries[0]["key"]
    assert state["settings"]["pdf_body_size"] == "9.5"
    assert state["settings"]["pdf_footer_size"] == "8"


def test_bay_pdf_fonts_dialog_rejects_invalid_size(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF fonts…").on_click(object())
    dialog = page.dialogs[-1]
    before = dict(state["settings"])

    body_size = _field_by_label(dialog, "Body size (pt)")
    body_size.value = "1"
    _button(dialog, "Save PDF fonts").on_click(object())

    assert page.dialogs[-1] is dialog
    assert state["settings"] == before
    assert _text_containing(dialog, "must be between 4 and 36 pt")


def test_bay_status_layout_and_current_land_toggle(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
        "show_previous_status": True,
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    # Bay has no separate current-land entry, so section B starts hidden.
    assert naqsha.visible_status_sections(state["settings"]) == [
        "C", "D", "A",
    ]
    layout = _dropdown_by_label(dialog, "Status layout")
    assert layout.value == "row"
    layout.value = "grid"
    layout.on_select(SimpleNamespace(control=layout))
    assert state["settings"]["status_layout"] == "grid"

    checkbox = _checkbox_by_label(
        page.dialogs[-1], "Show current land section"
    )
    assert checkbox.value is False
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert state["settings"]["show_current_land"] is True
    assert naqsha.visible_status_sections(state["settings"]) == [
        "C", "D", "A", "B",
    ]
    assert "B" in _all_texts(page.dialogs[-1])


def test_bay_status_arrange_dialog_saves_order_positions_and_free_layout(
    monkeypatch,
):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
        "show_previous_status": True,
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(
        page.dialogs[-1], "Arrange status sections…"
    ).on_click(object())
    arrange = page.dialogs[-1]
    assert "Arrange status sections" in _all_texts(arrange)
    assert state["settings"]["show_current_land"] is False

    layout = _dropdown_by_label(arrange, "Status layout")
    layout.value = "free"
    current = _checkbox_by_label(arrange, "Show current land section")
    current.value = True

    x_fields = _find_all(
        arrange,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "label", None) == "X",
    )
    y_fields = _find_all(
        arrange,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "label", None) == "Y",
    )
    # The first row is section C in the default C, D, A, B order.
    x_fields[0].value = "2"
    y_fields[0].value = "1"

    _icon_button_by_tooltip(arrange, "Move down", 0).on_click(object())
    _button(arrange, "Save arrangement").on_click(object())

    assert state["settings"]["status_layout"] == "free"
    assert state["settings"]["status_order"] == ["D", "C", "A", "B"]
    assert state["settings"]["status_positions"]["C"] == [2, 1]
    assert state["settings"]["show_current_land"] is True
    parent = page.dialogs[-1]
    assert any(isinstance(item, ft.Stack) for item in _walk(parent))


def test_bay_status_board_presets_and_drag_chips(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
        "show_previous_status": True,
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "Arrange status sections…").on_click(object())
    arrange = page.dialogs[-1]

    draggables = _find_all(
        arrange, lambda item: isinstance(item, ft.Draggable),
    )
    assert {item.data for item in draggables} == {"A", "B", "C", "D"}

    _button(arrange, "2 columns").on_click(object())
    assert _dropdown_by_label(arrange, "Status layout").value == "board"
    _button(arrange, "Save arrangement").on_click(object())

    assert state["settings"]["status_layout"] == "board"
    assert state["settings"]["status_rows"] == [["C", "D"], ["A", "B"]]
    assert state["settings"]["status_order"] == ["C", "D", "A", "B"]
    assert any(
        isinstance(item, ft.Row) for item in _walk(page.dialogs[-1])
    )


def test_bay_pdf_columns_dialog_saves_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    _button(dialog, "PDF columns…").on_click(object())
    columns_dialog = page.dialogs[-1]
    relation = _checkbox_by_label(columns_dialog, "Relation")
    parent = _checkbox_by_label(columns_dialog, "Father / husband")
    assert relation.value is True
    assert parent.value is True
    relation.value = False
    parent.value = False
    _button(columns_dialog, "Save columns").on_click(object())

    assert state["settings"]["pdf_hidden_columns"] == {
        "main": ["relation", "parent_name"],
    }


def test_bay_columns_dialog_saves_all_output_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    _button(dialog, "Columns…").on_click(object())
    columns_dialog = page.dialogs[-1]
    relation = _checkbox_by_label(columns_dialog, "Relation")
    assert relation.value is True
    relation.value = False
    _button(columns_dialog, "Save columns").on_click(object())

    assert state["settings"]["hidden_columns"] == {"main": ["relation"]}
    # The PDF-only selection is a separate setting and stays untouched.
    assert state["settings"]["pdf_hidden_columns"] == {}


def test_bay_screen_summary_respects_all_output_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
        "show_previous_status": True,
        "show_current_land": True,
        "hidden_columns": {
            "main": ["possession_area"],
            "previous_owner": ["share"],
        },
    })
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    dialog = page.dialogs[-1]

    texts = _all_texts(dialog)
    # Possession area stays in the editable header but leaves summary A.
    assert texts.count("Possession area") == 1
    # Ownership share stays in the editable header and summary A, and leaves
    # the read-only previous-owner summary (C).
    assert texts.count("Ownership share") == 2
    # The editable possession input is never removed.
    assert _field_by_key(dialog, "bay_possession_1") is not None


def test_bay_top_heading_dialog_saves_title_and_visibility(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "Top heading…").on_click(object())
    heading = page.dialogs[-1]

    _field_by_label(heading, "Top heading").value = "Office copy"
    _checkbox_by_label(
        heading, "Show the top heading in the PDF",
    ).value = False
    _button(heading, "Save heading").on_click(object())

    assert state["settings"]["pdf_title"] == "Office copy"
    assert state["settings"]["pdf_show_title"] is False


def test_bay_top_heading_template_save_and_apply(monkeypatch):
    templates = []

    def fake_save(name, **kwargs):
        templates.clear()
        templates.append({
            "name": name,
            "title": kwargs.get("title") or "",
            "show_title": bool(kwargs.get("show_title", True)),
            "headings": kwargs.get("headings") or {},
        })
        return [dict(item) for item in templates]

    monkeypatch.setattr(naqsha, "save_heading_template", fake_save)

    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "heading_language": "english",
    })
    page, root = _build_page(monkeypatch, _record(), state)
    # Apply after _build_page so its default empty-template patch is replaced.
    monkeypatch.setattr(
        naqsha, "get_heading_templates",
        lambda: [dict(item) for item in templates],
    )
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "Top heading…").on_click(object())
    heading = page.dialogs[-1]

    _field_by_label(heading, "Template name").value = "Office A"
    _field_by_label(heading, "Top heading").value = "Office A copy"
    _button(heading, "Save as template").on_click(object())
    assert [item["name"] for item in templates] == ["Office A"]

    _dropdown_by_label(heading, "Saved templates").value = "Office A"
    _button(heading, "Apply").on_click(object())

    assert state["settings"]["pdf_title"] == "Office A copy"
    assert state["settings"]["pdf_show_title"] is True


def test_bay_pdf_formats_dialog_saves_applies_and_deletes(monkeypatch):
    presets = []

    def fake_get(form):
        assert form == "bay"
        return [dict(item) for item in presets]

    def fake_save(form, name, settings):
        assert form == "bay"
        presets.clear()
        presets.append({
            "name": name,
            "values": pdf.pdf_format_snapshot(settings, form),
        })
        return [dict(item) for item in presets]

    def fake_delete(form, name):
        assert form == "bay"
        presets[:] = [
            item for item in presets
            if item["name"].casefold() != str(name).casefold()
        ]
        return [dict(item) for item in presets]

    monkeypatch.setattr(naqsha, "get_pdf_formats", fake_get)
    monkeypatch.setattr(naqsha, "save_pdf_format", fake_save)
    monkeypatch.setattr(naqsha, "delete_pdf_format", fake_delete)

    state = _state()
    state["settings"] = bay.normalize_bay_settings({
        "pdf_page_size": "LEGAL",
        "pdf_orientation": "portrait",
        "pdf_title": "Office Bay",
        "heading_language": "english",
    })
    page, root = _build_page(monkeypatch, _record(), state)

    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF formats…").on_click(object())
    formats_dialog = page.dialogs[-1]

    _field_by_label(formats_dialog, "Format name").value = "Office setup"
    _button(formats_dialog, "Save current setup").on_click(object())
    assert [item["name"] for item in presets] == ["Office setup"]
    assert presets[0]["values"]["pdf_page_size"] == "LEGAL"
    assert "heading_language" not in presets[0]["values"]

    _button(formats_dialog, "Cancel").on_click(object())

    # Change the live setup, then apply the saved format from a fresh dialog.
    state["settings"] = bay.normalize_bay_settings({
        "pdf_page_size": "A4",
        "pdf_title": "Current",
        "heading_language": "english",
    })
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF formats…").on_click(object())
    formats_dialog = page.dialogs[-1]
    _dropdown_by_label(
        formats_dialog, "Saved PDF formats",
    ).value = "Office setup"
    _button(formats_dialog, "Apply").on_click(object())

    assert state["settings"]["pdf_page_size"] == "LEGAL"
    assert state["settings"]["pdf_orientation"] == "portrait"
    assert state["settings"]["pdf_title"] == "Office Bay"
    # General form settings stay untouched by a PDF format.
    assert state["settings"]["heading_language"] == "english"

    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF formats…").on_click(object())
    formats_dialog = page.dialogs[-1]
    _dropdown_by_label(
        formats_dialog, "Saved PDF formats",
    ).value = "Office setup"
    _button(formats_dialog, "Delete").on_click(object())
    assert presets == []


def test_bay_pdf_header_dialog_saves_visibility_and_text(monkeypatch):
    state = _state()
    page, root = _build_page(monkeypatch, _record(), state)
    _button(root, "Bay").on_click(object())
    _button(page.dialogs[-1], "PDF header…").on_click(object())
    dialog = page.dialogs[-1]

    _checkbox_by_label(
        dialog, "Show the 'Generated:' line",
    ).value = False
    _checkbox_by_label(dialog, "Show the disclaimer").value = False
    _field_by_label(dialog, "Source text").value = "  Custom source  "
    _field_by_label(dialog, "Note text").value = "Office note"
    _button(dialog, "Save header details").on_click(object())

    assert state["settings"]["pdf_show_generated"] is False
    assert state["settings"]["pdf_show_disclaimer"] is False
    assert state["settings"]["pdf_show_location"] is True
    assert state["settings"]["pdf_source_text"] == "Custom source"
    assert state["settings"]["pdf_note_text"] == "Office note"
    assert state["settings"]["pdf_disclaimer_text"] == ""
