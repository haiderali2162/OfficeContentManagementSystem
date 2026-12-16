"""The area calculator page accepts the shorthand area expressions."""

import asyncio

import flet as ft

from core import build_profile
from services import build_cooldown_service
from ui.pages import area_calculator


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
    for child in getattr(control, "controls", ()) or ():
        yield from _walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from _walk(content)


def _find(root, control_type, label=None, text_prefix=None):
    for control in _walk(root):
        if not isinstance(control, control_type):
            continue
        if label is not None and control.label != label:
            continue
        if text_prefix is not None and not (control.value or "").startswith(text_prefix):
            continue
        return control
    raise AssertionError(f"Control not found: {control_type} {label or text_prefix}")


def _page_and_button():
    page = FakePage()
    root = area_calculator.build_area_calculator_page(page)
    value_a = _find(root, ft.TextField, label="A")
    value_b = _find(root, ft.TextField, label="B")
    operation = _find(root, ft.Dropdown, label="Operation")
    button = _find(root, ft.Button, label=None)
    assert button.content == "Calculate"
    return page, root, value_a, value_b, operation, button


def test_shorthand_preview_and_convert(monkeypatch):
    """The A preview understands 1k10m20f immediately."""
    monkeypatch.setattr(area_calculator, "save_calculation", lambda **kwargs: 1)
    monkeypatch.setattr(area_calculator, "list_calculations", lambda limit=100: [])
    _page, root, value_a, _b, _operation, _button = _page_and_button()
    value_a.value = "1k10m20f"
    value_a.on_change(None)
    preview = _find(root, ft.Text, text_prefix="Acres:")
    # 1 kanal + 10 marla + 20 sq ft: sarsahi (272/9 ft) rounds to 1.
    assert "K-M-S: 1-10-1" in preview.value
    assert "Marlas: 30.073529" in preview.value


def test_shorthand_in_calculate_operations(monkeypatch):
    """1k10m20f, 10m20f, 100f, and plain kanal work in A and B."""
    # Keep the calculation history out of the live office database.
    monkeypatch.setattr(area_calculator, "save_calculation", lambda **kwargs: 1)
    monkeypatch.setattr(area_calculator, "list_calculations", lambda limit=100: [])
    _page, root, value_a, value_b, operation, button = _page_and_button()

    # Convert a compound shorthand value.
    value_a.value = "1k10m20f"
    operation.value = "Convert"
    asyncio.run(button.on_click(None))
    result = _find(root, ft.Text, text_prefix="Result:")
    assert "K-M-F: 1-10-20" in result.value
    assert "Marlas: 30.073529" in result.value

    # Add two shorthand values: 10m20f + 10m20f = 20 marla + 40 ft
    # = exactly 1 kanal, 0 marla, 40 ft.
    value_a.value = "10m20f"
    value_b.value = "10m20f"
    operation.value = "Add"
    asyncio.run(button.on_click(None))
    result = _find(root, ft.Text, text_prefix="A = ")
    assert "A = 1-0-40 K-M-F" in result.value

    # A plain number still means kanal; 100f is exact square feet.
    value_a.value = "2"
    value_b.value = "100f"
    operation.value = "Add"
    asyncio.run(button.on_click(None))
    result = _find(root, ft.Text, text_prefix="A = ")
    assert "A = 2-0-100 K-M-F" in result.value

    # Both systems mix freely: K-M-F plus shorthand.
    value_a.value = "3-10-120"
    value_b.value = "10m20f"
    operation.value = "Add"
    asyncio.run(button.on_click(None))
    result = _find(root, ft.Text, text_prefix="A = ")
    assert "A = 4-0-140 K-M-F" in result.value

    # Invalid shorthand reports the combined guidance in the status line.
    value_a.value = "banana"
    operation.value = "Convert"
    asyncio.run(button.on_click(None))
    status = _find(root, ft.Text, text_prefix="Please check your inputs:")
    assert "shorthand such as 10k5m" in status.value

def test_area_calculator_layout_is_responsive(monkeypatch):
    """Main controls use responsive columns instead of fixed widths."""
    monkeypatch.setattr(area_calculator, "save_calculation", lambda **kwargs: 1)
    monkeypatch.setattr(area_calculator, "list_calculations", lambda limit=100: [])
    _page, root, value_a, value_b, operation, _button = _page_and_button()

    assert getattr(value_a, "col", None) == {"xs": 12, "sm": 6}
    assert getattr(value_b, "col", None) == {"xs": 12, "sm": 6}
    assert getattr(operation, "col", None) == {"xs": 12, "sm": 6}

    marla_dropdown = _find(root, ft.Dropdown, label="Square feet per marla")
    conversion = _find(root, ft.Dropdown, label="Show result as")
    assert getattr(marla_dropdown, "col", None) == {"xs": 12, "sm": 6}
    assert getattr(conversion, "col", None) == {"xs": 12, "sm": 6}
    assert getattr(marla_dropdown, "width", None) is None
    assert getattr(conversion, "width", None) is None

    responsive_rows = [c for c in _walk(root) if isinstance(c, ft.ResponsiveRow)]
    assert len(responsive_rows) >= 4

def _memory_cooldowns(monkeypatch):
    store = {}
    monkeypatch.setattr(
        build_cooldown_service,
        "get_setting",
        lambda key, default=None: store.get(key, default),
    )
    monkeypatch.setattr(
        build_cooldown_service,
        "set_setting",
        lambda key, value: store.__setitem__(key, value),
    )
    return store


def test_calculate_cooldown_blocks_the_second_action(monkeypatch):
    monkeypatch.setattr(area_calculator, "save_calculation", lambda **kwargs: 1)
    monkeypatch.setattr(area_calculator, "list_calculations", lambda limit=100: [])
    store = _memory_cooldowns(monkeypatch)
    build_profile.use_profile({
        "cooldowns": {"area_calculation_seconds": 600}
    })
    _page, root, value_a, _value_b, operation, button = _page_and_button()

    value_a.value = "1k"
    operation.value = "Convert"
    asyncio.run(button.on_click(None))
    assert any(
        (control.value or "").startswith("Calculation completed")
        for control in _walk(root)
        if isinstance(control, ft.Text)
    )
    assert store, "A successful calculation must record the cooldown."

    value_a.value = "2k"
    asyncio.run(button.on_click(None))
    status = _find(
        root, ft.Text, text_prefix="Area Calculator calculation is limited"
    )
    assert "Please try again later." in status.value
    # The UI must not expose the remaining cooldown time.
    assert "minute" not in status.value.lower()
    assert "second" not in status.value.lower()


def test_invalid_calculation_does_not_consume_the_cooldown(monkeypatch):
    monkeypatch.setattr(area_calculator, "save_calculation", lambda **kwargs: 1)
    monkeypatch.setattr(area_calculator, "list_calculations", lambda limit=100: [])
    store = _memory_cooldowns(monkeypatch)
    build_profile.use_profile({
        "cooldowns": {"area_calculation_seconds": 600}
    })
    _page, root, value_a, _value_b, operation, button = _page_and_button()

    value_a.value = "banana"
    operation.value = "Convert"
    asyncio.run(button.on_click(None))
    _find(root, ft.Text, text_prefix="Please check your inputs:")
    assert store == {}

    value_a.value = "1k"
    asyncio.run(button.on_click(None))
    assert store, "The cooldown starts only after a successful calculation."
