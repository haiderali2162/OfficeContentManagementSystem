"""The FBR Clients page dialogs build against the installed Flet API."""

import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import flet as ft
import pytest

from services import client_format_service
from ui.pages import clients


@pytest.fixture(autouse=True)
def default_client_formats(monkeypatch):
    """Keep FBR page tests on the default formats without a live settings DB."""
    monkeypatch.setattr(
        client_format_service,
        "get_client_format_settings",
        lambda: {
            "date_format": "%Y-%m-%d",
            "email_template": "{name}.{cnic_last4}",
            "email_domain": "gmail.com",
        },
    )


class FakePage:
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
        asyncio.run(handler(*args))
        return None


def _walk(control):
    yield control
    for attribute in ("controls", "actions"):
        for child in getattr(control, attribute, ()) or ():
            if isinstance(child, ft.Control):
                yield from _walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from _walk(content)


def _fake_client():
    """Synthetic list-row data; no live client or password is used."""
    return SimpleNamespace(
        id=7,
        name="Test Client",
        father_name="Test Father",
        cnic="12345-6789012-3",
        ntn_number="NTN-1",
        cnic_expiry_date=None,
        cnic_lifetime=False,
        date_of_birth=None,
        registration_date=None,
        status_updated_date=None,
        phone_number="0300-1234567",
        email="client@example.com",
        address="House 1",
        tehsil="Model Town",
        district="Lahore",
        city="Lahore",
        province="Punjab",
        payment_amount=Decimal("1000.00"),
        amount_received=Decimal("250.00"),
        current_status="Active",
        referred_by="Referrer",
        password_ciphertext=b"encrypted-only",
    )


def _copy_buttons(root):
    return {
        control.data.removeprefix("copy_client_field:"): control
        for control in _walk(root)
        if isinstance(control, ft.OutlinedButton)
        and str(control.data).startswith("copy_client_field:")
    }


def _cnic_checkbox(root):
    return next(
        (
            control for control in _walk(root)
            if isinstance(control, ft.Checkbox)
            and control.data == "cnic_with_dashes"
        ),
        None,
    )


def _payment_checkbox(root):
    return next(
        (
            control for control in _walk(root)
            if isinstance(control, ft.Checkbox)
            and control.data == "payment_received"
        ),
        None,
    )


def _patch_client_listing(monkeypatch):
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [_fake_client()])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])


class FakeClipboard:
    def __init__(self):
        self.copied = []

    async def set(self, value):
        self.copied.append(value)


def test_client_card_offers_atl_psid_manager_and_add_form(monkeypatch):
    """v0.2.32: the new card action opens the PSID manager and add dialog."""
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(clients, "list_psids", lambda client_id: [])
    page = FakePage()
    root = clients.build_clients_page(page)
    card_buttons = {
        getattr(control, "content", ""): control
        for control in _walk(root)
        if isinstance(control, ft.TextButton)
    }
    assert "ATL PSIDs" in card_buttons

    card_buttons["ATL PSIDs"].on_click(None)
    assert page.dialogs, "The ATL PSID manager dialog did not open."
    manager_buttons = {
        getattr(control, "content", ""): control
        for control in _walk(page.dialogs[-1])
        if isinstance(control, (ft.Button, ft.TextButton, ft.OutlinedButton))
    }
    assert "Add PSID" in manager_buttons

    manager_buttons["Add PSID"].on_click(None)
    # The manager is closed before the form opens, so the form replaces it.
    assert len(page.dialogs) == 1, "The add form did not replace the manager."
    title = getattr(page.dialogs[-1], "title", None)
    assert isinstance(title, ft.Text) and title.value == "Add ATL surcharge PSID"
    storage_dropdown = next(
        control for control in _walk(page.dialogs[-1])
        if isinstance(control, ft.Dropdown)
        and control.label == "Challan PDF storage"
    )
    assert {option.key for option in storage_dropdown.options} == {
        "database", "managed_file", "linked_path",
    }
    assert "Store inside database" in {
        option.text for option in storage_dropdown.options
    }


def test_psid_without_pdf_can_be_edited_without_choosing_a_pdf(monkeypatch):
    """A PDF-less record must not be trapped by the storage-mode guard."""
    _patch_client_listing(monkeypatch)
    record = SimpleNamespace(
        id=9,
        storage_mode="none",
        financial_year="2025-26",
        psid_number="PSID-NOPDF",
        amount=None,
        payment_date=None,
        expiry_date=None,
        notes="before",
        original_filename=None,
        expiry_processed_at=None,
    )
    monkeypatch.setattr(clients, "list_psids", lambda client_id: [record])
    monkeypatch.setattr(clients, "get_psid", lambda psid_id: record)
    monkeypatch.setattr(clients, "notify", lambda page, message: None)
    calls = []
    monkeypatch.setattr(
        clients, "save_psid", lambda **kwargs: calls.append(kwargs) or 9
    )

    page = FakePage()
    root = clients.build_clients_page(page)
    card_buttons = {
        getattr(control, "content", ""): control
        for control in _walk(root)
        if isinstance(control, ft.TextButton)
    }
    card_buttons["ATL PSIDs"].on_click(None)
    manager_buttons = {
        getattr(control, "content", ""): control
        for control in _walk(page.dialogs[-1])
        if isinstance(control, (ft.Button, ft.TextButton, ft.OutlinedButton))
    }
    manager_buttons["Edit"].on_click(None)

    notes = next(
        control for control in _walk(page.dialogs[-1])
        if isinstance(control, ft.TextField) and control.label == "Notes"
    )
    notes.value = "after"
    form_buttons = {
        getattr(control, "content", ""): control
        for control in _walk(page.dialogs[-1])
        if isinstance(control, (ft.Button, ft.TextButton, ft.OutlinedButton))
    }
    form_buttons["Save PSID"].on_click(None)

    assert len(calls) == 1
    assert calls[0]["psid_id"] == 9
    assert calls[0]["notes"] == "after"
    assert calls[0]["clear_pdf"] is False


def test_client_dialogs_open_without_name_errors(monkeypatch):
    """Opening the import and column-swap dialogs must not raise.

    The import dialog's nested helpers annotate with typing.Any; a missing
    import only surfaces at dialog-open time (regression 2026-11-21).
    """
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])
    page = FakePage()
    root = clients.build_clients_page(page)
    buttons = {
        getattr(control, "content", ""): control
        for control in _walk(root)
        if isinstance(control, ft.OutlinedButton)
    }
    assert "Import clients" in buttons
    assert "Export clients" in buttons
    assert "Swap saved columns" in buttons
    buttons["Import clients"].on_click(None)
    assert page.dialogs, "The import dialog did not open."
    dialog_texts = []
    for control in _walk(page.dialogs[-1]):
        content = getattr(control, "content", None)
        if isinstance(content, str):
            dialog_texts.append(content)  # button labels are plain strings
        value = getattr(control, "value", None)
        if isinstance(value, str):
            dialog_texts.append(value)
    assert "Export problem rows (Excel)" in dialog_texts, (
        "The problem-row export button was not found in the import dialog."
    )
    page.pop_dialog()
    buttons["Swap saved columns"].on_click(None)
    assert page.dialogs, "The column-swap dialog did not open."


def test_default_client_card_has_email_and_phone_copy_buttons(monkeypatch):
    """v0.2.31: previous cards offered only CNIC, address, and password."""
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(
        clients,
        "get_client_copy_fields",
        lambda: ["cnic", "phone_number", "email", "address", "password"],
    )

    root = clients.build_clients_page(FakePage())
    buttons = _copy_buttons(root)

    assert list(buttons) == [
        "cnic", "phone_number", "email", "address", "password",
    ]
    assert buttons["cnic"].content == "Copy CNIC"
    assert buttons["phone_number"].content == "Copy phone number"
    assert buttons["email"].content == "Copy email"
    assert buttons["address"].content == "Copy address"
    assert buttons["password"].content == "Copy password"
    assert all(not button.disabled for button in buttons.values())


def test_copy_buttons_follow_saved_selection(monkeypatch):
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(
        clients,
        "get_client_copy_fields",
        lambda: ["name", "father_name", "city"],
    )

    root = clients.build_clients_page(FakePage())

    assert list(_copy_buttons(root)) == ["name", "father_name", "city"]


def test_cnic_copy_checkbox_is_temporary_and_per_card(monkeypatch):
    """v0.2.83: unchecked copies digits only; checking adds the dashes."""
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(clients, "get_client_copy_fields", lambda: ["cnic"])
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    page = FakePage()
    clipboard = FakeClipboard()
    page.services.append(clipboard)
    root = clients.build_clients_page(page)

    checkbox = _cnic_checkbox(root)
    assert checkbox is not None
    assert checkbox.label == "CNIC with dashes"
    assert checkbox.value is False

    button = _copy_buttons(root)["cnic"]
    asyncio.run(button.on_click(None))
    assert clipboard.copied == ["1234567890123"]

    checkbox.value = True
    asyncio.run(button.on_click(None))
    assert clipboard.copied == [
        "1234567890123", "12345-6789012-3",
    ]

    checkbox.value = False
    asyncio.run(button.on_click(None))
    assert clipboard.copied == [
        "1234567890123", "12345-6789012-3", "1234567890123",
    ]
    assert _cnic_checkbox(clients.build_clients_page(FakePage())).value is False


def test_card_payment_checkbox_saves_without_opening_edit(monkeypatch):
    """v0.2.83: the card can mark the full payment as received."""
    client = _fake_client()
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [client])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])
    calls = []

    def fake_update(client_id, received):
        calls.append((client_id, received))
        client.amount_received = (
            client.payment_amount if received else Decimal("0.00")
        )
        return client.amount_received

    monkeypatch.setattr(
        clients, "update_client_payment_received", fake_update
    )
    page = FakePage()
    root = clients.build_clients_page(page)

    checkbox = _payment_checkbox(root)
    assert checkbox is not None
    assert checkbox.label == "Payment received"
    assert checkbox.value is False  # the fixture has a partial payment
    assert checkbox.disabled is False

    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert calls == [(7, True)]
    refreshed = _payment_checkbox(root)
    assert refreshed is not checkbox
    assert refreshed.value is True

    refreshed.value = False
    refreshed.on_change(SimpleNamespace(control=refreshed))
    assert calls == [(7, True), (7, False)]
    assert _payment_checkbox(root).value is False


def test_card_payment_checkbox_is_disabled_without_a_total(monkeypatch):
    client = _fake_client()
    client.payment_amount = None
    client.amount_received = None
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [client])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])

    root = clients.build_clients_page(FakePage())

    checkbox = _payment_checkbox(root)
    assert checkbox is not None
    assert checkbox.disabled is True
    assert checkbox.value is False


def test_cnic_checkbox_is_absent_when_cnic_copy_is_not_configured(monkeypatch):
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(clients, "get_client_copy_fields", lambda: ["email"])

    root = clients.build_clients_page(FakePage())

    assert list(_copy_buttons(root)) == ["email"]
    assert _cnic_checkbox(root) is None


def test_cnic_form_explains_dashes_are_optional(monkeypatch):
    _patch_client_listing(monkeypatch)
    page = FakePage()
    root = clients.build_clients_page(page)
    add_button = next(
        control for control in _walk(root)
        if isinstance(control, (ft.Button, ft.TextButton))
        and getattr(control, "content", "") == "Add client"
    )

    add_button.on_click(None)
    cnic_field = next(
        control for control in _walk(page.dialogs[-1])
        if isinstance(control, ft.TextField)
        and control.label == "CNIC number (optional)"
    )
    assert cnic_field.hint_text == "00000-0000000-0"
    assert "with or without dashes" in cnic_field.helper


def test_email_and_phone_copy_handlers_are_awaited(monkeypatch):
    """A factory-made async handler, not a coroutine-returning lambda."""
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(
        clients,
        "get_client_copy_fields",
        lambda: ["email", "phone_number"],
    )
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    page = FakePage()
    clipboard = FakeClipboard()
    page.services.append(clipboard)
    root = clients.build_clients_page(page)
    buttons = _copy_buttons(root)

    asyncio.run(buttons["email"].on_click(None))
    asyncio.run(buttons["phone_number"].on_click(None))

    assert clipboard.copied == ["client@example.com", "0300-1234567"]


def test_password_copy_still_decrypts_only_on_click(monkeypatch):
    _patch_client_listing(monkeypatch)
    monkeypatch.setattr(clients, "get_client_copy_fields", lambda: ["password"])
    monkeypatch.setattr(ft, "Clipboard", FakeClipboard)
    calls = []
    monkeypatch.setattr(
        clients,
        "decrypted_password_for_copy",
        lambda client_id: calls.append(client_id) or "portal-secret",
    )
    page = FakePage()
    clipboard = FakeClipboard()
    page.services.append(clipboard)
    root = clients.build_clients_page(page)

    asyncio.run(_copy_buttons(root)["password"].on_click(None))

    assert calls == [7]
    assert clipboard.copied == ["portal-secret"]
    assert "portal-secret" not in str(_fake_client())


def _texts(root):
    return [
        control.value for control in _walk(root)
        if isinstance(control, ft.Text) and isinstance(control.value, str)
    ]


def _field_by_label(root, label):
    return next(
        control for control in _walk(root)
        if isinstance(control, ft.TextField) and control.label == label
    )


def _button_by_text(root, text):
    return next(
        control for control in _walk(root)
        if isinstance(control, (ft.Button, ft.TextButton, ft.OutlinedButton))
        and getattr(control, "content", "") == text
    )


def test_client_card_shows_cnic_expiry_date(monkeypatch):
    """v0.2.57: each card shows the CNIC expiry in the configured format."""
    record = _fake_client()
    record.cnic_expiry_date = date(2030, 1, 2)
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [record])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])

    root = clients.build_clients_page(FakePage())

    assert any("CNIC expiry: 2030-01-02" in value for value in _texts(root))


def test_client_card_shows_lifetime_instead_of_an_expiry_date(monkeypatch):
    record = _fake_client()
    record.cnic_expiry_date = None
    record.cnic_lifetime = True
    monkeypatch.setattr(clients, "list_clients", lambda **kwargs: [record])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])

    root = clients.build_clients_page(FakePage())

    assert any("CNIC expiry: Lifetime" in value for value in _texts(root))


def test_client_card_shows_a_dash_when_no_expiry_is_recorded(monkeypatch):
    _patch_client_listing(monkeypatch)

    root = clients.build_clients_page(FakePage())

    assert any("CNIC expiry: —" in value for value in _texts(root))


def test_client_form_lifetime_toggle_clears_and_disables_expiry(monkeypatch):
    _patch_client_listing(monkeypatch)
    page = FakePage()
    root = clients.build_clients_page(page)
    _button_by_text(root, "Add client").on_click(None)
    dialog = page.dialogs[-1]

    expiry_field = _field_by_label(
        dialog, "CNIC expiry date (required when CNIC is entered)"
    )
    lifetime = next(
        control for control in _walk(dialog)
        if isinstance(control, ft.Checkbox)
        and control.label == "Lifetime CNIC (no expiry date)"
    )
    expiry_field.value = "2030-01-02"

    lifetime.value = True
    lifetime.on_change(None)
    assert expiry_field.value == ""
    assert expiry_field.disabled is True

    lifetime.value = False
    lifetime.on_change(None)
    assert expiry_field.disabled is False


def test_client_form_auto_generates_an_editable_email(monkeypatch):
    _patch_client_listing(monkeypatch)
    page = FakePage()
    root = clients.build_clients_page(page)
    _button_by_text(root, "Add client").on_click(None)
    dialog = page.dialogs[-1]

    _field_by_label(dialog, "Client name *").value = "Ali Raza"
    _field_by_label(dialog, "Father name").value = "Muhammad Raza"
    _field_by_label(dialog, "CNIC number (optional)").value = (
        "35201-1234567-1"
    )
    email_field = _field_by_label(dialog, "Email *")

    _button_by_text(dialog, "Auto-generate email").on_click(None)

    assert email_field.value == "ali.raza.5671@gmail.com"
    assert any(
        "generated from the saved template" in value
        for value in _texts(dialog)
    )

def test_clients_toolbar_uses_responsive_fields_and_buttons(monkeypatch):
    """Search/filter fields and action buttons fill responsive grid cells."""
    _patch_client_listing(monkeypatch)
    root = clients.build_clients_page(FakePage())
    controls = list(_walk(root))

    search = next(
        control for control in controls
        if isinstance(control, ft.TextField)
        and control.label == "Search name, CNIC, NTN, referral, or address"
    )
    status = next(
        control for control in controls
        if isinstance(control, ft.Dropdown) and control.label == "Status"
    )
    assert getattr(search, "width", None) is None
    assert getattr(status, "width", None) is None
    assert getattr(search, "col", None) == {"xs": 12, "sm": 12, "md": 6}
    assert getattr(status, "col", None) == {"xs": 6, "sm": 4, "md": 2}

    refresh = next(
        control for control in controls
        if isinstance(control, ft.OutlinedButton) and control.content == "Refresh"
    )
    assert getattr(refresh, "col", None) == {"xs": 12, "sm": 6, "md": 3}

    responsive_rows = [
        control for control in controls if isinstance(control, ft.ResponsiveRow)
    ]
    assert len(responsive_rows) >= 2

def test_clients_page_shows_pending_inactive_stale_reminder(monkeypatch):
    pending = _fake_client()
    pending.id = 1
    pending.name = "Pending Person"
    pending.current_status = "Pending"
    pending.status_updated_date = None  # stale/missing

    inactive = _fake_client()
    inactive.id = 2
    inactive.name = "Inactive Person"
    inactive.current_status = "Inactive"
    inactive.status_updated_date = date(2020, 1, 1)

    def fake_list_clients(**kwargs):
        status = kwargs.get("status") or "All statuses"
        rows = [pending, inactive]
        if status == "All statuses":
            return rows
        return [r for r in rows if (r.current_status or "") == status]

    monkeypatch.setattr(clients, "list_clients", fake_list_clients)
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])
    monkeypatch.setattr(clients, "get_client_copy_fields", lambda: [])

    root = clients.build_clients_page(FakePage())
    texts = [str(getattr(c, "value", "")) for c in _walk(root) if isinstance(c, ft.Text)]

    assert any("Pending: 1" in t and "Inactive: 1" in t for t in texts)
    assert any("Stale" in t and "pending" in t.lower() for t in texts)
    assert any("Pending Person" in t for t in texts)
    assert any("Inactive Person" in t for t in texts)

    # Clicking Show Pending should filter the list.
    text_buttons = [c for c in _walk(root) if isinstance(c, ft.TextButton)]
    show_pending = next(
        b for b in text_buttons
        if str(getattr(b, "text", "") or getattr(b, "content", "")) == "Show Pending"
    )
    show_pending.on_click(None)
    # After click, reminder still present but card list is filtered (Pending Person shown)
    texts_after = [str(getattr(c, "value", "")) for c in _walk(root) if isinstance(c, ft.Text)]
    assert any("Pending Person" in t for t in texts_after)

def test_clients_page_view_mode_toggle_and_persistence(monkeypatch):
    c = _fake_client()
    c.current_status = "Active"
    mode = {"value": "grid"}
    saved = []

    monkeypatch.setattr(clients, "list_clients", lambda **kw: [c])
    monkeypatch.setattr(clients, "get_referrer_payment_totals", lambda: [])
    monkeypatch.setattr(clients, "get_client_copy_fields", lambda: [])
    monkeypatch.setattr(clients, "get_client_view_mode", lambda: mode["value"])
    monkeypatch.setattr(clients, "set_client_view_mode", lambda v: saved.append(v) or v)

    root = clients.build_clients_page(FakePage())
    buttons = [
        b for b in _walk(root)
        if isinstance(b, (ft.OutlinedButton, ft.Button, ft.TextButton))
    ]

    def _label(btn):
        return str(getattr(btn, "text", None) or getattr(btn, "content", None) or "")

    view_btn = next(b for b in buttons if _label(b) == "List view")
    hide_btn = next(b for b in buttons if _label(b) == "Hide controls")
    full_btn = next(b for b in buttons if _label(b) == "Full screen cards")

    # Default grid renders a ResponsiveRow.
    assert any(isinstance(node, ft.ResponsiveRow) for node in _walk(root))

    view_btn.on_click(None)
    assert saved == ["list"]
    mode["value"] = "list"
    assert _label(view_btn) == "Grid view"
    # List view renders cards directly (no card-grid ResponsiveRow with card col sizes).
    responsive_rows = [node for node in _walk(root) if isinstance(node, ft.ResponsiveRow)]
    assert not any(
        any(getattr(ctrl, "col", None) == {"xs": 12, "md": 6, "xxl": 4} for ctrl in getattr(row, "controls", []))
        for row in responsive_rows
    )

    hide_btn.on_click(None)
    assert _label(hide_btn) == "Show controls"
    full_btn.on_click(None)
    assert _label(full_btn) == "Exit full screen"
