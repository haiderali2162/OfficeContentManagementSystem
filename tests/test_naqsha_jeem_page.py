"""Naqsha Jeem screen tests (NAQ-9C)."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import flet as ft

from services import naqsha_font_service
from services import naqsha_jeem_service as jeem
from services import naqsha_service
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


def _dropdown_by_key(root, key):
    control = _find(
        root,
        lambda item: isinstance(item, ft.Dropdown)
        and getattr(item, "key", None) == key,
    )
    assert control is not None, f"Dropdown '{key}' was not found"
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


def _record():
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
            "area_text": "8-0-0", "area_marla": Decimal("160"),
            "custom_values": {},
        }],
        "owner_rows": [
            {
                "id": 1, "owner_name": "Ali", "relation": "s/o",
                "parent_name": "Muhammad",
                "owner_name_raw": "Ali s/o Muhammad", "caste": "Rajput",
                "share_text": "1/2", "area_text": "4-0-0",
                "area_marla": Decimal("80"), "share_text_corrected": "1/2",
                "share_numerator": 1, "share_denominator": 2,
                "share_calculation": {}, "custom_values": {},
            },
            {
                "id": 2, "owner_name": "Ahmed", "relation": "s/o",
                "parent_name": "Bilal",
                "owner_name_raw": "Ahmed s/o Bilal", "caste": "Jat",
                "share_text": "1/2", "area_text": "4-0-0",
                "area_marla": Decimal("80"), "share_text_corrected": "1/2",
                "share_numerator": 1, "share_denominator": 2,
                "share_calculation": {}, "custom_values": {},
            },
        ],
    }


def _validation(plan_data, *, ok=True):
    wandas = plan_data.get("wandas") or []
    return {
        "ok": ok,
        "totals": {
            "grand_owner_total_text": "8-0-0",
            "grand_land_total_text": "8-0-0",
            "khewat_land_total_text": "8-0-0",
            "difference_text": "0",
        },
        "wandas": [
            {
                "wanda_no": wanda.get("wanda_no"),
                "owner_total_text": "4-0-0",
                "land_total_text": "4-0-0",
                "difference_text": "0",
                "status": "valid" if ok else "mismatch",
            }
            for wanda in wandas
        ],
        "issues": [] if ok else [{
            "severity": "error",
            "wanda_no": "1",
            "message": "Wanda ownership and land totals do not match.",
        }],
    }


def _snapshot_document(record):
    return {
        "title": "Naqsha Jeem",
        "location": {
            "district": record["district"],
            "tehsil": record["tehsil"],
            "qanoongoi": record["qanoongoi"],
            "mauza": record["mauza"],
            "khewat_no": record["khewat_no"],
            "khatoni_no": record["khatoni_no"],
            "source_note": record["source_note"],
        },
        "generated_at": "2026-12-06T10:00:00+00:00",
        "note": "",
        "headings": {},
        "settings": {"heading_language": "urdu"},
        "wandas": [],
        "totals": {},
        "issues": [],
        "checkage_ok": True,
    }


def _state():
    return {
        "settings": jeem.normalize_jeem_settings({}),
        "plan": None,
        "validation_ok": True,
        "snapshot": None,
        "save_calls": [],
        "snapshot_calls": [],
        "delete_calls": [],
        "writes": [],
        "prints": [],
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
        naqsha, "get_jeem_settings", lambda: dict(state["settings"]),
    )

    def set_settings(values):
        state["settings"] = jeem.normalize_jeem_settings(values)
        return dict(state["settings"])

    monkeypatch.setattr(naqsha, "set_jeem_settings", set_settings)
    monkeypatch.setattr(
        naqsha, "get_jeem_plan", lambda record_id: state["plan"],
    )

    def validate_plan(record_id):
        if not state["plan"]:
            return None
        return _validation(state["plan"], ok=state["validation_ok"])

    monkeypatch.setattr(naqsha, "validate_jeem_plan", validate_plan)

    def save_plan(record_id, plan_data):
        saved = {
            "note": plan_data.get("note", ""),
            "wandas": plan_data.get("wandas") or [],
            "validation": _validation(
                plan_data, ok=state["validation_ok"],
            ),
        }
        state["plan"] = saved
        state["save_calls"].append(plan_data)
        return saved

    monkeypatch.setattr(naqsha, "save_jeem_plan", save_plan)

    def create_snapshot(record_id):
        if not state["validation_ok"]:
            raise jeem.NaqshaJeemError("blocking problems remain")
        state["snapshot"] = {
            "id": 1,
            "record_id": record_id,
            "created_at": "2026-12-06T10:00:00+00:00",
            "updated_at": "2026-12-06T10:00:00+00:00",
            "document": _snapshot_document(record),
        }
        state["snapshot_calls"].append(record_id)
        return state["snapshot"]

    monkeypatch.setattr(
        naqsha, "create_or_refresh_jeem_snapshot", create_snapshot,
    )
    monkeypatch.setattr(
        naqsha, "get_jeem_snapshot", lambda record_id: state["snapshot"],
    )

    def delete_plan(record_id):
        state["delete_calls"].append(record_id)
        state["plan"] = None
        state["snapshot"] = None
        return True

    monkeypatch.setattr(naqsha, "delete_jeem_plan", delete_plan)

    def write_out(folder, filename, payload):
        state["writes"].append((folder, filename, payload))
        return f"C:/out/{filename}"

    monkeypatch.setattr(naqsha, "write_export_to_folder", write_out)
    monkeypatch.setattr(
        naqsha, "build_jeem_pdf", lambda document: b"%PDF-jeem",
    )
    monkeypatch.setattr(
        naqsha, "build_jeem_excel", lambda document: b"xlsx-jeem",
    )
    monkeypatch.setattr(
        naqsha, "jeem_pdf_filename", lambda document: "jeem_test.pdf",
    )
    monkeypatch.setattr(
        naqsha, "jeem_excel_filename", lambda document: "jeem_test.xlsx",
    )

    def print_pdf(payload, job_name="naqsha_jeem"):
        state["prints"].append((payload, job_name))
        return "jeem.pdf"

    monkeypatch.setattr(naqsha, "print_jeem_pdf", print_pdf)

    page = FakePage()
    root = naqsha.build_naqsha_page(page)
    return page, root


def _open_jeem(monkeypatch, state, record=None):
    page, root = _build_page(monkeypatch, record or _record(), state)
    _button(root, "Jeem").on_click(object())
    return page, root, page.dialogs[-1]


def test_jeem_button_opens_dialog_with_default_wandas_and_saves(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    assert _text_containing(dialog, "Naqsha Jeem — Khewat 12")
    assert _field_by_key(dialog, "jeem_wanda_no_0").value == "1"
    assert _field_by_key(dialog, "jeem_wanda_no_1").value == "2"

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_owner_area_0_0"
    ).value == "4-0-0"

    land_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_land_select_0_0"
    )
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    ).value == "8-0-0"

    asyncio.run(_button(page.dialogs[-1], "Save plan").on_click(object()))

    assert state["save_calls"]
    saved_plan = state["save_calls"][0]
    assert saved_plan["wandas"][0]["owners"][0]["owner_row_id"] == 1
    assert saved_plan["wandas"][0]["land_parts"][0]["land_row_id"] == 1
    assert _text_containing(page.dialogs[-1], "Jeem plan saved")


def test_jeem_validation_blocks_and_renders_issues(monkeypatch):
    state = _state()
    state["validation_ok"] = False
    page, _root, dialog = _open_jeem(monkeypatch, state)

    asyncio.run(_button(dialog, "Save plan").on_click(object()))

    assert _text_containing(dialog, "saved as a draft")
    assert _text_containing(dialog, "Blocking problems remain")
    assert _text_containing(dialog, "do not match")

    asyncio.run(
        _button(dialog, "Create / refresh snapshot").on_click(object())
    )
    assert _text_containing(dialog, "Could not create the Jeem snapshot")
    assert state["snapshot_calls"] == []


def test_jeem_outputs_require_snapshot_then_export(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    asyncio.run(_button(dialog, "Save Jeem PDF…").on_click(object()))
    assert _text_containing(dialog, "Create the Jeem snapshot first")
    asyncio.run(_button(dialog, "Save Jeem Excel…").on_click(object()))
    assert _text_containing(dialog, "then save its Excel workbook")
    asyncio.run(_button(dialog, "Print Jeem").on_click(object()))
    assert _text_containing(dialog, "then print it")

    asyncio.run(_button(dialog, "Save plan").on_click(object()))
    asyncio.run(
        _button(dialog, "Create / refresh snapshot").on_click(object())
    )
    assert state["snapshot_calls"] == [1]
    assert _text_containing(dialog, "Jeem snapshot created")

    asyncio.run(_button(dialog, "Save Jeem PDF…").on_click(object()))
    assert state["writes"][0][1] == "jeem_test.pdf"
    assert state["writes"][0][2] == b"%PDF-jeem"
    assert _text_containing(dialog, "Jeem PDF saved to C:/out/jeem_test.pdf")

    asyncio.run(_button(dialog, "Save Jeem Excel…").on_click(object()))
    assert state["writes"][1][1] == "jeem_test.xlsx"
    assert state["writes"][1][2] == b"xlsx-jeem"
    assert _text_containing(
        dialog, "Jeem Excel saved to C:/out/jeem_test.xlsx"
    )

    asyncio.run(_button(dialog, "Print Jeem").on_click(object()))
    assert state["prints"] == [(b"%PDF-jeem", "naqsha_jeem")]
    assert _text_containing(
        dialog, "Jeem PDF sent to the Windows default printer"
    )
    assert page.updated > 0


def test_jeem_settings_toggles_and_heading_language(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    multi = _checkbox_by_label(
        dialog, "Allow one owner in multiple wandas"
    )
    assert multi.value is True
    multi.value = False
    multi.on_change(SimpleNamespace(control=multi))
    assert state["settings"]["allow_multi_wanda_owners"] is False

    limit = _checkbox_by_label(
        page.dialogs[-1], "Limit owners to original Alif ownership"
    )
    assert limit.value is True
    limit.value = False
    limit.on_change(SimpleNamespace(control=limit))
    assert state["settings"]["enforce_ownership_limit"] is False

    language = _dropdown_by_label(
        page.dialogs[-1], "Jeem heading language"
    )
    language.value = "english"
    language.on_select(SimpleNamespace(control=language))
    assert state["settings"]["heading_language"] == "english"
    assert any(
        getattr(field, "label", None) == "Ownership area"
        for field in _walk(page.dialogs[-1])
        if isinstance(field, ft.TextField)
    )


def test_jeem_delete_plan_resets_after_confirmation(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    asyncio.run(_button(dialog, "Save plan").on_click(object()))
    assert state["plan"] is not None

    _button(page.dialogs[-1], "Delete plan…").on_click(object())
    confirm = page.dialogs[-1]
    assert _text_containing(confirm, "Delete Jeem plan?")
    _button(confirm, "Delete").on_click(object())

    assert state["delete_calls"] == [1]
    parent = page.dialogs[-1]
    assert _text_containing(parent, "Jeem plan deleted")
    assert _field_by_key(parent, "jeem_wanda_no_0").value == "1"
    assert _field_by_key(parent, "jeem_wanda_no_1").value == "2"


def test_jeem_owner_list_is_searchable_and_marks_fully_used(monkeypatch):
    state = _state()
    state["plan"] = {
        "note": "",
        "wandas": [
            {
                "wanda_no": "1", "name": "",
                "owners": [{
                    "owner_row_id": 1,
                    "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 1, "part_label": "1/1",
                    "area_text": "4-0-0",
                }],
            },
            {
                "wanda_no": "2", "name": "",
                "owners": [{
                    "owner_row_id": 2,
                    "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 1, "part_label": "1/2",
                    "area_text": "4-0-0",
                }],
            },
        ],
    }
    page, _root, dialog = _open_jeem(monkeypatch, state)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_1_0")
    assert owner_select.enable_filter is True
    ali = next(option for option in owner_select.options if option.key == "1")
    ahmed = next(option for option in owner_select.options if option.key == "2")
    # Ali used all his Alif area in Wanda 1, so Wanda 2 must not select him.
    assert ali.disabled is True
    assert ali.content is not None
    assert "fully used" in ali.text
    assert ahmed.disabled is False


def test_jeem_override_checkbox_is_saved(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))

    override = _checkbox_by_label(
        page.dialogs[-1], "Allow exceeding remaining here"
    )
    assert override.value is False
    override.value = True
    override.on_change(SimpleNamespace(control=override))

    asyncio.run(_button(page.dialogs[-1], "Save plan").on_click(object()))
    assert state["save_calls"][0]["wandas"][0]["owners"][0][
        "allow_exceed_ownership"
    ] is True


def test_jeem_live_wanda_totals_update(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    land_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_land_select_0_0"
    )
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))
    land_area = _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    )
    land_area.value = "4-0-0"
    land_area.on_change(SimpleNamespace(control=land_area))

    live = _find(
        page.dialogs[-1],
        lambda item: isinstance(item, ft.Text)
        and getattr(item, "key", None) == "jeem_wanda_live_0",
    )
    assert live is not None
    assert "4-0-0" in live.value
    assert "OK" in live.value


def test_jeem_area_format_selector_persists(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    selector = _dropdown_by_label(dialog, "Area display unit")
    assert selector.value == "kmf"
    selector.value = "square_feet"
    selector.on_select(SimpleNamespace(control=selector))
    assert state["settings"]["area_format"] == "square_feet"

    owner_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_owner_select_0_0"
    )
    ali = next(option for option in owner_select.options if option.key == "1")
    assert "21760" in ali.text


# ---------------------------------------------------------------------------
# v0.2.66: land remaining, selection refresh, inline calculator, auto Wanda
# ---------------------------------------------------------------------------

def _two_land_record():
    record = _record()
    record["land_rows"].append({
        "id": 2, "khewat_no": "12", "khatoni_no": "101",
        "square_no": "6", "killa_no": "24", "land_type": "Nehri",
        "area_text": "8-0-0", "area_marla": Decimal("160"),
        "custom_values": {},
    })
    return record


def _control_by_key(root, key, kind=None):
    control = _find(
        root,
        lambda item: getattr(item, "key", None) == key
        and (kind is None or isinstance(item, kind)),
    )
    assert control is not None, f"Control '{key}' was not found"
    return control


def test_jeem_land_list_shows_remaining_and_marks_fully_used(monkeypatch):
    state = _state()
    state["plan"] = {
        "note": "",
        "wandas": [
            {
                "wanda_no": "1", "name": "",
                "owners": [{
                    "owner_row_id": 1, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 1, "part_label": "1/1",
                    "area_text": "8-0-0",
                }],
            },
            {
                "wanda_no": "2", "name": "",
                "owners": [{
                    "owner_row_id": 2, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 2, "part_label": "24/1",
                    "area_text": "8-0-0",
                }],
            },
        ],
    }
    page, _root, dialog = _open_jeem(
        monkeypatch, state, record=_two_land_record(),
    )

    first = _dropdown_by_key(dialog, "jeem_land_select_0_0")
    assert first.enable_filter is True
    land_two = next(option for option in first.options if option.key == "2")
    assert land_two.disabled is False
    assert "remaining 8-0-0" in land_two.text

    second = _dropdown_by_key(dialog, "jeem_land_select_1_0")
    land_one = next(option for option in second.options if option.key == "1")
    assert land_one.disabled is True
    assert land_one.content is not None
    assert "fully used in this Wanda" in land_one.text
    land_two_again = next(
        option for option in second.options if option.key == "2"
    )
    assert land_two_again.disabled is False


def test_jeem_land_list_marks_duplicate_in_same_wanda(monkeypatch):
    state = _state()
    state["plan"] = {
        "note": "",
        "wandas": [
            {
                "wanda_no": "1", "name": "",
                "owners": [{
                    "owner_row_id": 1, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [
                    {"land_row_id": 1, "part_label": "1/1",
                     "area_text": "4-0-0"},
                    {"land_row_id": 1, "part_label": "1/2",
                     "area_text": "4-0-0"},
                ],
            },
            {
                "wanda_no": "2", "name": "",
                "owners": [{
                    "owner_row_id": 2, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [],
            },
        ],
    }
    page, _root, dialog = _open_jeem(monkeypatch, state)

    second_part = _dropdown_by_key(dialog, "jeem_land_select_0_1")
    land_one = next(option for option in second_part.options if option.key == "1")
    # The selected row stays selectable but is flagged as a duplicate.
    assert land_one.disabled is False
    assert land_one.content is not None
    assert "already in this Wanda" in land_one.text
    assert _text_containing(
        page.dialogs[-1], "already used by another part in this Wanda"
    )


def test_jeem_changing_selection_refreshes_area(monkeypatch):
    state = _state()
    record = _record()
    record["owner_rows"][1]["area_text"] = "2-0-0"
    record["owner_rows"][1]["area_marla"] = Decimal("40")
    record["land_rows"].append({
        "id": 2, "khewat_no": "12", "khatoni_no": "101",
        "square_no": "6", "killa_no": "24", "land_type": "Nehri",
        "area_text": "4-0-0", "area_marla": Decimal("80"),
        "custom_values": {},
    })
    page, _root, dialog = _open_jeem(monkeypatch, state, record=record)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_owner_area_0_0"
    ).value == "4-0-0"

    owner_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_owner_select_0_0"
    )
    owner_select.value = "2"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_owner_area_0_0"
    ).value == "2-0-0"

    land_select = _dropdown_by_key(dialog, "jeem_land_select_0_0")
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    ).value == "8-0-0"

    land_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_land_select_0_0"
    )
    land_select.value = "2"
    land_select.on_select(SimpleNamespace(control=land_select))
    area = _field_by_key(page.dialogs[-1], "jeem_land_area_0_0")
    assert area.value == "4-0-0"
    # The shorthand formats are advertised on both area boxes.
    assert "1k10m" in area.hint_text
    assert "1-10" in area.hint_text
    owner_area = _field_by_key(page.dialogs[-1], "jeem_owner_area_0_0")
    assert "1k10m" in owner_area.hint_text


def test_jeem_land_inline_calculator_adds_and_subtracts(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    land_select = _dropdown_by_key(dialog, "jeem_land_select_0_0")
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))

    toggle = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_0_0", ft.Checkbox,
    )
    toggle.value = True
    toggle.on_change(SimpleNamespace(control=toggle))

    base = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_base_0_0", ft.TextField,
    )
    assert base.value == "8-0-0"

    amount = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_amount_0_0", ft.TextField,
    )
    amount.value = "1k10m"
    amount.on_change(SimpleNamespace(control=amount))
    operation = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_op_0_0", ft.Dropdown,
    )
    operation.value = "subtract"
    operation.on_select(SimpleNamespace(control=operation))
    apply_button = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_apply_0_0", ft.TextButton,
    )
    apply_button.on_click(object())

    assert _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    ).value == "6-10-0"

    amount = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_amount_0_0", ft.TextField,
    )
    amount.value = "10m"
    amount.on_change(SimpleNamespace(control=amount))
    operation = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_op_0_0", ft.Dropdown,
    )
    operation.value = "add"
    operation.on_select(SimpleNamespace(control=operation))
    apply_button = _control_by_key(
        page.dialogs[-1], "jeem_land_calc_apply_0_0", ft.TextButton,
    )
    apply_button.on_click(object())

    assert _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    ).value == "7-0-0"


def test_jeem_auto_generate_next_wanda_prefills_remaining(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "Auto-generate next Wanda").on_click(object())
    current = page.dialogs[-1]

    assert _field_by_key(current, "jeem_wanda_no_2").value == "3"
    assert _field_by_key(current, "jeem_owner_area_2_0").value == "4-0-0"
    assert _field_by_key(current, "jeem_owner_area_2_1").value == "4-0-0"
    assert _dropdown_by_key(current, "jeem_owner_select_2_0").value == "1"
    assert _dropdown_by_key(current, "jeem_owner_select_2_1").value == "2"
    assert _field_by_key(current, "jeem_part_label_2_0").value == "23"
    assert _field_by_key(current, "jeem_land_area_2_0").value == "8-0-0"
    assert _dropdown_by_key(current, "jeem_land_select_2_0").value == "1"
    assert _text_containing(current, "Added a Wanda from the remaining")


def test_jeem_auto_generate_reports_when_nothing_remains(monkeypatch):
    state = _state()
    state["plan"] = {
        "note": "",
        "wandas": [
            {
                "wanda_no": "1", "name": "",
                "owners": [{
                    "owner_row_id": 1, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 1, "part_label": "1/1",
                    "area_text": "4-0-0",
                }],
            },
            {
                "wanda_no": "2", "name": "",
                "owners": [{
                    "owner_row_id": 2, "ownership_text": "4-0-0",
                    "allow_exceed_ownership": False,
                }],
                "land_parts": [{
                    "land_row_id": 1, "part_label": "1/2",
                    "area_text": "4-0-0",
                }],
            },
        ],
    }
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "Auto-generate next Wanda").on_click(object())
    current = page.dialogs[-1]
    assert _text_containing(current, "Nothing remains to add")
    assert _find(
        current,
        lambda item: isinstance(item, ft.TextField)
        and getattr(item, "key", None) == "jeem_wanda_no_2",
    ) is None


# ---------------------------------------------------------------------------
# v0.2.67: previous status, editable headings, wanda units, share display
# ---------------------------------------------------------------------------

def test_jeem_previous_status_toggle_and_editable_headings(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
        "show_previous_status": True,
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    assert "Previous status" in _all_texts(dialog)
    assert "Current status" in _all_texts(dialog)
    assert "Ali" in _all_texts(dialog)
    assert "Ahmed" in _all_texts(dialog)

    _button(dialog, "Edit status headings…").on_click(object())
    headings_dialog = page.dialogs[-1]
    _field_by_label(
        headings_dialog, "Previous status (English)"
    ).value = "Old record"
    _field_by_label(
        headings_dialog, "Current status (English)"
    ).value = "New record"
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


def test_jeem_wanda_units_share_display_and_export_unit(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
    })
    record = _record()
    for owner in record["owner_rows"]:
        owner["share_calculation"] = {
            "numerator_value_marla": "80",
            "denominator_value_marla": "160",
        }
    page, _root, dialog = _open_jeem(monkeypatch, state, record=record)

    # Selecting an owner shows the saved share in the Wanda form.
    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    share = _control_by_key(
        page.dialogs[-1], "jeem_owner_share_0_0", ft.Text,
    )
    assert share.value == "Share: 1/2"

    # The share unit re-renders the ratio without changing the saved share.
    share_unit = _dropdown_by_label(
        page.dialogs[-1], "Wanda share unit"
    )
    assert share_unit.value == "kmf"
    share_unit.value = "marla"
    share_unit.on_select(SimpleNamespace(control=share_unit))
    assert state["settings"]["wanda_share_unit"] == "marla"
    share = _control_by_key(
        page.dialogs[-1], "jeem_owner_share_0_0", ft.Text,
    )
    assert share.value == "Share: 1/2"

    # The ownership unit controls owner area entry and auto-generation.
    ownership_unit = _dropdown_by_label(
        page.dialogs[-1], "Wanda ownership unit"
    )
    ownership_unit.value = "marla"
    ownership_unit.on_select(SimpleNamespace(control=ownership_unit))
    assert state["settings"]["wanda_ownership_unit"] == "marla"

    owner_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_owner_select_0_0"
    )
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_owner_area_0_0"
    ).value == "80m"

    _button(page.dialogs[-1], "Auto-generate next Wanda").on_click(object())
    generated = page.dialogs[-1]
    # Ahmed is still fully unassigned; his owner area uses the chosen unit.
    assert _field_by_key(generated, "jeem_owner_area_2_0").value == "80m"
    # Land parts keep the standard K-M-F notation.
    assert _field_by_key(generated, "jeem_land_area_2_0").value == "8-0-0"

    export_unit = _dropdown_by_label(generated, "Export area unit")
    assert export_unit.value == "kmf"
    export_unit.value = "kanal"
    export_unit.on_select(SimpleNamespace(control=export_unit))
    assert state["settings"]["export_area_format"] == "kanal"


def test_jeem_correct_area_units_rewrites_owner_and_land_boxes(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    land_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_land_select_0_0"
    )
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))
    assert _field_by_key(
        page.dialogs[-1], "jeem_owner_area_0_0"
    ).value == "4-0-0"
    assert _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    ).value == "8-0-0"

    ownership_unit = _dropdown_by_label(
        page.dialogs[-1], "Wanda ownership unit"
    )
    ownership_unit.value = "marla"
    ownership_unit.on_select(SimpleNamespace(control=ownership_unit))

    _button(page.dialogs[-1], "Correct area units").on_click(object())
    corrected = page.dialogs[-1]
    assert _field_by_key(corrected, "jeem_owner_area_0_0").value == "80m"
    assert _field_by_key(corrected, "jeem_land_area_0_0").value == "160m"
    assert _text_containing(corrected, "Corrected 2 area box")


def test_jeem_live_totals_compare_display_values(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    owner_select = _dropdown_by_key(dialog, "jeem_owner_select_0_0")
    owner_select.value = "1"
    owner_select.on_select(SimpleNamespace(control=owner_select))
    land_select = _dropdown_by_key(
        page.dialogs[-1], "jeem_land_select_0_0"
    )
    land_select.value = "1"
    land_select.on_select(SimpleNamespace(control=land_select))

    # 80.001 marla is 4-0-0 in K-M-F after rounding to whole square feet.
    land_area = _field_by_key(
        page.dialogs[-1], "jeem_land_area_0_0"
    )
    land_area.value = "80.001m"
    land_area.on_change(SimpleNamespace(control=land_area))

    live = _control_by_key(
        page.dialogs[-1], "jeem_wanda_live_0", ft.Text,
    )
    assert "4-0-0" in live.value
    assert "OK" in live.value
    assert "Mismatch" not in live.value


def test_jeem_pdf_page_setup_dialog_saves_standard_size(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "PDF page setup…").on_click(object())
    setup = page.dialogs[-1]

    orientation = _dropdown_by_label(setup, "PDF orientation")
    page_size = _dropdown_by_label(setup, "PDF page size")
    assert orientation.value == "landscape"
    assert page_size.value == "A4"

    orientation.value = "portrait"
    page_size.value = "LEGAL"
    _button(setup, "Save page setup").on_click(object())

    assert state["settings"]["pdf_orientation"] == "portrait"
    assert state["settings"]["pdf_page_size"] == "LEGAL"
    # Switching back to a standard size keeps the stored custom dimensions.
    assert state["settings"]["pdf_custom_width_mm"] == "210"
    assert state["settings"]["pdf_custom_height_mm"] == "297"


def test_jeem_pdf_fonts_dialog_saves_fonts_and_sizes(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "PDF fonts…").on_click(object())
    fonts_dialog = page.dialogs[-1]

    entries = naqsha_font_service.list_system_fonts()
    assert entries, "No system fonts were discovered"
    table_heading = _dropdown_by_label(fonts_dialog, "Table heading font")
    footer = _dropdown_by_label(fonts_dialog, "Footer font")
    table_heading_size = _field_by_label(
        fonts_dialog, "Table heading size (pt)",
    )
    body_size = _field_by_label(fonts_dialog, "Body size (pt)")
    footer_size = _field_by_label(fonts_dialog, "Footer size (pt)")
    assert table_heading.value == ""
    assert footer.value == ""
    assert table_heading_size.value == "6.1"
    assert body_size.value == "8"
    assert footer_size.value == "7"

    table_heading.value = entries[0]["key"]
    footer.value = entries[0]["key"]
    table_heading_size.value = "7"
    body_size.value = "9"
    footer_size.value = "8.5"
    _button(fonts_dialog, "Save PDF fonts").on_click(object())

    assert state["settings"]["pdf_table_heading_font"] == entries[0]["key"]
    assert state["settings"]["pdf_table_heading_size"] == "7"
    assert state["settings"]["pdf_body_size"] == "9"
    assert state["settings"]["pdf_footer_font"] == entries[0]["key"]
    assert state["settings"]["pdf_footer_size"] == "8.5"


def test_jeem_pdf_layout_dialog_saves_layout_and_direction(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "PDF layout…").on_click(object())
    layout_dialog = page.dialogs[-1]

    layout = _dropdown_by_label(layout_dialog, "PDF section arrangement")
    direction = _dropdown_by_label(layout_dialog, "PDF direction")
    assert layout.value == "grouped"
    # v0.2.84 Stage A: default direction is LTR.
    assert direction.value == "ltr"

    layout.value = "classic"
    direction.value = "rtl"
    _button(layout_dialog, "Save PDF layout").on_click(object())

    assert state["settings"]["pdf_section_layout"] == "classic"
    assert state["settings"]["pdf_direction"] == "rtl"


def test_jeem_pdf_formats_dialog_saves_and_applies_arrangement(monkeypatch):
    presets = []

    def fake_get(form):
        assert form == "jeem"
        return [dict(item) for item in presets]

    def fake_save(form, name, settings):
        assert form == "jeem"
        presets.clear()
        presets.append({
            "name": name,
            "values": pdf.pdf_format_snapshot(settings, form),
        })
        return [dict(item) for item in presets]

    monkeypatch.setattr(naqsha, "get_pdf_formats", fake_get)
    monkeypatch.setattr(naqsha, "save_pdf_format", fake_save)

    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "pdf_section_layout": "classic",
        "pdf_direction": "rtl",
        "pdf_page_size": "LEGAL",
        "heading_language": "english",
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "PDF formats…").on_click(object())
    formats_dialog = page.dialogs[-1]
    _field_by_label(formats_dialog, "Format name").value = "Classic setup"
    _button(formats_dialog, "Save current setup").on_click(object())
    assert [item["name"] for item in presets] == ["Classic setup"]
    assert presets[0]["values"]["pdf_section_layout"] == "classic"
    assert presets[0]["values"]["pdf_direction"] == "rtl"
    _button(formats_dialog, "Cancel").on_click(object())

    state["settings"] = jeem.normalize_jeem_settings({
        "pdf_section_layout": "grouped",
        "pdf_direction": "auto",
        "pdf_page_size": "A4",
        "heading_language": "english",
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "PDF formats…").on_click(object())
    formats_dialog = page.dialogs[-1]
    _dropdown_by_label(
        formats_dialog, "Saved PDF formats",
    ).value = "Classic setup"
    _button(formats_dialog, "Apply").on_click(object())

    assert state["settings"]["pdf_section_layout"] == "classic"
    assert state["settings"]["pdf_direction"] == "rtl"
    assert state["settings"]["pdf_page_size"] == "LEGAL"
    assert state["settings"]["heading_language"] == "english"


def test_jeem_status_layout_and_current_land_toggle(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    # Jeem has a current-land plan, so section B starts visible.
    assert naqsha.visible_status_sections(state["settings"]) == [
        "C", "D", "A", "B",
    ]
    layout = _dropdown_by_label(dialog, "Status layout")
    assert layout.value == "row"
    layout.value = "column"
    layout.on_select(SimpleNamespace(control=layout))
    assert state["settings"]["status_layout"] == "column"

    checkbox = _checkbox_by_label(
        page.dialogs[-1], "Show current land section"
    )
    assert checkbox.value is True
    checkbox.value = False
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert state["settings"]["show_current_land"] is False
    assert naqsha.visible_status_sections(state["settings"]) == [
        "C", "D", "A",
    ]
    assert "B" not in _all_texts(page.dialogs[-1])


def test_jeem_status_arrange_dialog_saves_order_positions_and_free_layout(
    monkeypatch,
):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "Arrange status sections…").on_click(object())
    arrange = page.dialogs[-1]
    assert "Arrange status sections" in _all_texts(arrange)
    assert state["settings"]["show_current_land"] is True

    layout = _dropdown_by_label(arrange, "Status layout")
    layout.value = "free"
    current = _checkbox_by_label(arrange, "Show current land section")
    current.value = False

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
    x_fields[0].value = "3"
    y_fields[0].value = "2"

    _icon_button_by_tooltip(arrange, "Move down", 0).on_click(object())
    _button(arrange, "Save arrangement").on_click(object())

    assert state["settings"]["status_layout"] == "free"
    assert state["settings"]["status_order"] == ["D", "C", "A", "B"]
    assert state["settings"]["status_positions"]["C"] == [3, 2]
    assert state["settings"]["show_current_land"] is False
    parent = page.dialogs[-1]
    assert any(isinstance(item, ft.Stack) for item in _walk(parent))


def test_jeem_status_board_vertical_preset(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)
    _button(dialog, "Arrange status sections…").on_click(object())
    arrange = page.dialogs[-1]
    _button(arrange, "Vertical").on_click(object())
    _button(arrange, "Save arrangement").on_click(object())

    assert state["settings"]["status_layout"] == "board"
    assert state["settings"]["status_rows"] == [
        ["C"], ["D"], ["A"], ["B"],
    ]
    assert state["settings"]["status_order"] == ["C", "D", "A", "B"]


def test_jeem_pdf_columns_dialog_saves_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "PDF columns…").on_click(object())
    columns_dialog = page.dialogs[-1]
    land_type_boxes = _find_all(
        columns_dialog,
        lambda item: isinstance(item, ft.Checkbox)
        and getattr(item, "label", None) == "Land type",
    )
    share_boxes = _find_all(
        columns_dialog,
        lambda item: isinstance(item, ft.Checkbox)
        and getattr(item, "label", None) == "Share",
    )
    assert len(land_type_boxes) == 2
    assert len(share_boxes) == 2
    for box in land_type_boxes + share_boxes:
        assert box.value is True
        box.value = False
    _button(columns_dialog, "Save columns").on_click(object())

    hidden = state["settings"]["pdf_hidden_columns"]
    assert hidden["current_land"] == ["land_type"]
    assert hidden["previous_land"] == ["land_type"]
    assert hidden["current_owner"] == ["share"]
    assert hidden["previous_owner"] == ["share"]


def test_jeem_columns_dialog_saves_all_output_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "Columns…").on_click(object())
    columns_dialog = page.dialogs[-1]
    wanda_name = _checkbox_by_label(columns_dialog, "Wanda name")
    assert wanda_name.value is True
    wanda_name.value = False
    _button(columns_dialog, "Save columns").on_click(object())

    assert state["settings"]["hidden_columns"] == {
        "wanda_summary": ["wanda_name"],
    }
    # The PDF-only selection is a separate setting and stays untouched.
    assert state["settings"]["pdf_hidden_columns"] == {}


def test_jeem_screen_summary_respects_all_output_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
        "show_previous_status": True,
        "show_current_land": True,
        "hidden_columns": {
            "previous_owner": ["share"],
            "previous_land": ["land_type"],
        },
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    texts = _all_texts(dialog)
    assert "Share" not in texts
    assert "Land type" not in texts
    assert "Owner name" in texts
    assert "Land area" in texts


def test_jeem_screen_summary_handles_all_hidden_columns(monkeypatch):
    state = _state()
    state["settings"] = jeem.normalize_jeem_settings({
        "heading_language": "english",
        "show_previous_status": True,
        "hidden_columns": {
            "previous_owner": [
                "owner_name", "share", "ownership_area",
            ],
        },
    })
    page, _root, dialog = _open_jeem(monkeypatch, state)

    assert "All columns are hidden for this table." in _all_texts(dialog)


def test_jeem_top_heading_dialog_saves_title_and_visibility(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "Top heading…").on_click(object())
    heading = page.dialogs[-1]
    _field_by_label(heading, "Top heading").value = "Office Jeem"
    _checkbox_by_label(
        heading, "Show the top heading in the PDF",
    ).value = False
    _button(heading, "Save heading").on_click(object())

    assert state["settings"]["pdf_title"] == "Office Jeem"
    assert state["settings"]["pdf_show_title"] is False


def test_jeem_pdf_header_dialog_saves_visibility_and_text(monkeypatch):
    state = _state()
    page, _root, dialog = _open_jeem(monkeypatch, state)

    _button(dialog, "PDF header…").on_click(object())
    header = page.dialogs[-1]
    _checkbox_by_label(
        header, "Show the 'Generated:' line",
    ).value = False
    _checkbox_by_label(header, "Show the disclaimer").value = False
    _field_by_label(header, "Source text").value = "  Manual source  "
    _field_by_label(header, "Note text").value = "Manual note"
    _field_by_label(header, "Disclaimer text").value = "  Manual warning  "
    _button(header, "Save header details").on_click(object())

    assert state["settings"]["pdf_show_generated"] is False
    assert state["settings"]["pdf_show_disclaimer"] is False
    assert state["settings"]["pdf_show_summary"] is True
    assert state["settings"]["pdf_source_text"] == "Manual source"
    assert state["settings"]["pdf_note_text"] == "Manual note"
    assert state["settings"]["pdf_disclaimer_text"] == "Manual warning"
