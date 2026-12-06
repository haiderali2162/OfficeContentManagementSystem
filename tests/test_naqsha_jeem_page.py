"""Naqsha Jeem screen tests (NAQ-9C)."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import flet as ft

from services import naqsha_jeem_service as jeem
from services import naqsha_service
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
