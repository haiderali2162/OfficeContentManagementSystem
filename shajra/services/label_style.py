"""Validation and normalization for rich text label styling (text layers).

All style fields are additive to ``MapLabel`` and default to values that keep
older projects visually identical.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from shajra.models.project import MapLabel

ALIGN_CHOICES = ("left", "center", "right", "justify")
CAPS_CHOICES = ("normal", "upper", "small")
VERTICAL_ALIGN_CHOICES = ("normal", "super", "sub")

_HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

LABEL_STYLE_DEFAULTS: dict[str, Any] = {
    "font_family": "Arial",
    "font_size": 10.0,
    "bold": False,
    "italic": False,
    "color": "#111827",
    "rotation": 0.0,
    "align": "left",
    "underline": False,
    "strike_out": False,
    "caps": "normal",
    "vertical_align": "normal",
    "letter_spacing": 0.0,
    "line_spacing": 1.0,
    "horizontal_scale": 100,
    "opacity": 100,
    "outline_color": "",
    "outline_width": 0.0,
    "shadow_color": "",
    "shadow_offset_x": 0.0,
    "shadow_offset_y": 0.0,
    "shadow_blur": 0.0,
    "background_color": "",
    "background_opacity": 100,
    "padding": 2.0,
    "padding_top": None,
    "padding_right": None,
    "padding_bottom": None,
    "padding_left": None,
    "paragraph_space_before": 0.0,
    "paragraph_space_after": 0.0,
    "text_indent": 0.0,
    "outline_opacity": 100,
    "shadow_opacity": 100,
    "corner_radius": 0.0,
    "locked": False,
    "visible": True,
    "layer_name": "",
    "layer_id": "",
}


def _number(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        result = float(Decimal(str(value)))
    except (InvalidOperation, TypeError, ValueError):
        return default
    if result != result:  # NaN
        return default
    return max(minimum, min(maximum, result))


def _integer(value: Any, default: int, minimum: int, maximum: int) -> int:
    return int(round(_number(value, float(default), float(minimum), float(maximum))))


def _choice(value: Any, choices: tuple[str, ...], default: str) -> str:
    text = str(value or "").strip().lower()
    return text if text in choices else default


def _color(value: Any, default: str = "", allow_empty: bool = True) -> str:
    text = str(value or "").strip()
    if not text:
        return "" if allow_empty else default
    if _HEX_COLOR.match(text):
        return text.upper()
    return "" if allow_empty else default


def _bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return default


def normalize_label_style(values: dict[str, Any] | None) -> dict[str, Any]:
    """Return a validated dict of all ``MapLabel`` style fields."""
    src = values or {}
    return {
        "font_family": str(src.get("font_family") or LABEL_STYLE_DEFAULTS["font_family"]).strip() or "Arial",
        "font_size": _number(src.get("font_size"), 10.0, 1.0, 2000.0),
        "bold": _bool(src.get("bold"), False),
        "italic": _bool(src.get("italic"), False),
        "color": _color(src.get("color"), "#111827", allow_empty=False),
        "rotation": _number(src.get("rotation"), 0.0, -360.0, 360.0),
        "align": _choice(src.get("align"), ALIGN_CHOICES, "left"),
        "underline": _bool(src.get("underline"), False),
        "strike_out": _bool(src.get("strike_out"), False),
        "caps": _choice(src.get("caps"), CAPS_CHOICES, "normal"),
        "vertical_align": _choice(src.get("vertical_align"), VERTICAL_ALIGN_CHOICES, "normal"),
        "letter_spacing": _number(src.get("letter_spacing"), 0.0, -50.0, 200.0),
        "line_spacing": _number(src.get("line_spacing"), 1.0, 0.2, 10.0),
        "horizontal_scale": _integer(src.get("horizontal_scale"), 100, 25, 400),
        "opacity": _integer(src.get("opacity"), 100, 0, 100),
        "outline_color": _color(src.get("outline_color"), ""),
        "outline_width": _number(src.get("outline_width"), 0.0, 0.0, 50.0),
        "shadow_color": _color(src.get("shadow_color"), ""),
        "shadow_offset_x": _number(src.get("shadow_offset_x"), 0.0, -200.0, 200.0),
        "shadow_offset_y": _number(src.get("shadow_offset_y"), 0.0, -200.0, 200.0),
        "shadow_blur": _number(src.get("shadow_blur"), 0.0, 0.0, 50.0),
        "background_color": _color(src.get("background_color"), ""),
        "background_opacity": _integer(src.get("background_opacity"), 100, 0, 100),
        "padding": _number(src.get("padding"), 2.0, 0.0, 100.0),
        "padding_top": (None if src.get("padding_top") in (None, "") else _number(src.get("padding_top"), 2.0, 0.0, 100.0)),
        "padding_right": (None if src.get("padding_right") in (None, "") else _number(src.get("padding_right"), 2.0, 0.0, 100.0)),
        "padding_bottom": (None if src.get("padding_bottom") in (None, "") else _number(src.get("padding_bottom"), 2.0, 0.0, 100.0)),
        "padding_left": (None if src.get("padding_left") in (None, "") else _number(src.get("padding_left"), 2.0, 0.0, 100.0)),
        "paragraph_space_before": _number(src.get("paragraph_space_before"), 0.0, 0.0, 200.0),
        "paragraph_space_after": _number(src.get("paragraph_space_after"), 0.0, 0.0, 200.0),
        "text_indent": _number(src.get("text_indent"), 0.0, -200.0, 200.0),
        "outline_opacity": _integer(src.get("outline_opacity"), 100, 0, 100),
        "shadow_opacity": _integer(src.get("shadow_opacity"), 100, 0, 100),
        "corner_radius": _number(src.get("corner_radius"), 0.0, 0.0, 100.0),
        "locked": _bool(src.get("locked"), False),
        "visible": _bool(src.get("visible"), True),
        "layer_name": str(src.get("layer_name") or ""),
        "layer_id": str(src.get("layer_id") or ""),
    }


def label_from_dict(data: dict[str, Any]) -> MapLabel:
    """Build a ``MapLabel`` from a JSON object, tolerating older project files."""
    if not isinstance(data, dict):
        raise ValueError("Each label must be an object.")
    style = normalize_label_style(data)
    box_w = _decimal(data.get("box_width_karam"), Decimal("0"))
    box_h = _decimal(data.get("box_height_karam"), Decimal("0"))
    if box_w < 0:
        box_w = Decimal("0")
    if box_h < 0:
        box_h = Decimal("0")
    return MapLabel(
        text=str(data.get("text", "") or ""),
        x_karam=_decimal(data.get("x_karam")),
        y_karam=_decimal(data.get("y_karam")),
        box_width_karam=box_w,
        box_height_karam=box_h,
        **style,
    )
