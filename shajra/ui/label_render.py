"""Rich text label rendering for Aks Masavi Shajra (Photoshop-like text layers)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPen,
    QTextOption,
)
from PySide6.QtWidgets import QGraphicsItem


def _style(value: Any, name: str, default: Any) -> Any:
    return getattr(value, name, default)


def label_font(lbl: Any) -> QFont:
    """Build the Qt font for a label, including character styling."""
    font = QFont(str(_style(lbl, "font_family", "Arial") or "Arial"))
    try:
        font.setPointSizeF(float(_style(lbl, "font_size", 10.0) or 10.0))
    except (TypeError, ValueError):
        font.setPointSizeF(10.0)
    font.setBold(bool(_style(lbl, "bold", False)))
    font.setItalic(bool(_style(lbl, "italic", False)))
    font.setUnderline(bool(_style(lbl, "underline", False)))
    font.setStrikeOut(bool(_style(lbl, "strike_out", False)))
    try:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(_style(lbl, "letter_spacing", 0.0) or 0.0))
        font.setStretch(int(round(float(_style(lbl, "horizontal_scale", 100) or 100))))
        caps = str(_style(lbl, "caps", "normal") or "normal").lower()
        if caps == "upper":
            font.setCapitalization(QFont.Capitalization.AllUppercase)
        elif caps == "small":
            font.setCapitalization(QFont.Capitalization.SmallCaps)
    except (TypeError, ValueError):
        pass
    return font


def _color(value: Any, default: str = "#111827") -> QColor:
    color = QColor(str(value or default))
    return color if color.isValid() else QColor(default)


def _box_size(lbl: Any) -> tuple[float, float]:
    try:
        bw = float(_style(lbl, "box_width_karam", 0) or 0)
    except (TypeError, ValueError):
        bw = 0.0
    try:
        bh = float(_style(lbl, "box_height_karam", 0) or 0)
    except (TypeError, ValueError):
        bh = 0.0
    return max(0.0, bw), max(0.0, bh)


def _wrap_line(line: str, fm: QFontMetricsF, max_width: float) -> list[str]:
    if max_width <= 1 or not line:
        return [line]
    if fm.horizontalAdvance(line) <= max_width:
        return [line]
    words = line.split(" ")
    if len(words) == 1:
        out, cur = [], ""
        for ch in line:
            test = cur + ch
            if cur and fm.horizontalAdvance(test) > max_width:
                out.append(cur)
                cur = ch
            else:
                cur = test
        out.append(cur)
        return out or [line]
    out: list[str] = []
    cur = ""
    for word in words:
        test = word if not cur else cur + " " + word
        if cur and fm.horizontalAdvance(test) > max_width:
            out.append(cur)
            cur = word
        else:
            cur = test
    if cur:
        if fm.horizontalAdvance(cur) > max_width:
            out.extend(_wrap_line(cur, fm, max_width))
        else:
            out.append(cur)
    return out or [line]


def label_lines(lbl: Any, max_width: float | None = None) -> list[str]:
    text = str(_style(lbl, "text", "") or "")
    caps = str(_style(lbl, "caps", "normal") or "normal").lower()
    if caps == "upper":
        text = text.upper()
    raw_lines = text.split("\n") or [""]
    if not max_width or max_width <= 1:
        return raw_lines
    font = label_font(lbl)
    fm = QFontMetricsF(font)
    wrapped: list[str] = []
    for line in raw_lines:
        wrapped.extend(_wrap_line(line, fm, max_width))
    return wrapped or [""]


def label_metrics(lbl: Any) -> tuple[float, float, float, float, float, tuple]:
    """Return (width, height, extra_w, extra_h, line_height, extra)."""
    font = label_font(lbl)
    try:
        size = float(_style(lbl, "font_size", 10.0) or 10.0)
    except (TypeError, ValueError):
        size = 10.0
    try:
        leading = float(_style(lbl, "line_spacing", 1.0) or 1.0)
    except (TypeError, ValueError):
        leading = 1.0
    try:
        padding = float(_style(lbl, "padding", 2.0) or 0.0)
    except (TypeError, ValueError):
        padding = 2.0
    try:
        outline_width = float(_style(lbl, "outline_width", 0.0) or 0.0)
    except (TypeError, ValueError):
        outline_width = 0.0
    try:
        sh_x = float(_style(lbl, "shadow_offset_x", 0.0) or 0.0)
        sh_y = float(_style(lbl, "shadow_offset_y", 0.0) or 0.0)
        sh_blur = float(_style(lbl, "shadow_blur", 0.0) or 0.0)
    except (TypeError, ValueError):
        sh_x = sh_y = sh_blur = 0.0
    shadow_on = bool(_style(lbl, "shadow_color", ""))
    box_w, box_h = _box_size(lbl)
    content_max_w = (box_w - 2 * padding) if box_w > 0 else None
    lines = label_lines(lbl, content_max_w)
    fm = QFontMetricsF(font)
    max_width = max([fm.horizontalAdvance(line) for line in lines] + [1.0])
    if box_w > 0:
        max_width = max(1.0, box_w - 2 * padding)
    line_height = max(1.0, size * leading)
    width = max_width + 2 * padding
    height = len(lines) * line_height + 2 * padding
    if box_h > 0:
        height = box_h
    ml = max(0.0, outline_width, (-sh_x + sh_blur) if shadow_on else 0.0)
    mr = max(0.0, outline_width, (sh_x + sh_blur) if shadow_on else 0.0)
    mt = max(0.0, outline_width, (-sh_y + sh_blur) if shadow_on else 0.0)
    mb = max(0.0, outline_width, (sh_y + sh_blur) if shadow_on else 0.0)
    return width, height, ml + mr, mt + mb, line_height, (ml, mt, padding, max_width, lines)


class TextLabelItem(QGraphicsItem):
    """QGraphicsItem rendering a richly styled, Photoshop-like text layer."""

    def __init__(self, lbl: Any) -> None:
        super().__init__()
        self.label = lbl
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)

    def boundingRect(self) -> QRectF:  # type: ignore[override]
        width, height, _extra_w, _extra_h, _lh, extra = label_metrics(self.label)
        left, top, padding, max_width, _lines = extra
        outline = float(_style(self.label, "outline_width", 0.0) or 0.0)
        sh_on = bool(_style(self.label, "shadow_color", ""))
        try:
            sh_x = float(_style(self.label, "shadow_offset_x", 0.0) or 0.0)
            sh_y = float(_style(self.label, "shadow_offset_y", 0.0) or 0.0)
            sh_blur = float(_style(self.label, "shadow_blur", 0.0) or 0.0)
        except (TypeError, ValueError):
            sh_x = sh_y = sh_blur = 0.0
        l = max(left, outline, (-sh_x + sh_blur) if sh_on else 0.0)
        r = max(0.0, outline, (sh_x + sh_blur) if sh_on else 0.0)
        t = max(top, outline, (-sh_y + sh_blur) if sh_on else 0.0)
        b = max(0.0, outline, (sh_y + sh_blur) if sh_on else 0.0)
        return QRectF(-l, -t, width + l + r, height + t + b)

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:  # type: ignore[override]
        lbl = self.label
        try:
            opacity = max(0, min(100, int(_style(lbl, "opacity", 100))))
        except (TypeError, ValueError):
            opacity = 100
        if opacity <= 0:
            return
        painter.save()
        painter.setOpacity(opacity / 100.0)
        try:
            width, height, _ew, _eh, line_height, extra = label_metrics(lbl)
            left, top, padding, max_width, lines = extra
            box_w, box_h = _box_size(lbl)
            bg_color = str(_style(lbl, "background_color", "") or "")
            if bg_color or box_w > 0 or box_h > 0:
                if bg_color:
                    try:
                        bg_opacity = max(0, min(100, int(_style(lbl, "background_opacity", 100))))
                    except (TypeError, ValueError):
                        bg_opacity = 100
                    bg = _color(bg_color)
                    bg.setAlphaF(bg.alphaF() * bg_opacity / 100.0)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(bg))
                    painter.drawRect(QRectF(left, top, width, height))
                if box_w > 0 or box_h > 0:
                    painter.setPen(QPen(QColor("#94a3b8"), 0, Qt.PenStyle.DashLine))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(QRectF(left, top, width, height))
            font = label_font(lbl)
            align = str(_style(lbl, "align", "left") or "left").lower()
            vert = str(_style(lbl, "vertical_align", "normal") or "normal").lower()
            fill_color = _color(_style(lbl, "color", "#111827"))
            outline_color = str(_style(lbl, "outline_color", "") or "")
            try:
                outline_width = float(_style(lbl, "outline_width", 0.0) or 0.0)
            except (TypeError, ValueError):
                outline_width = 0.0
            shadow_color = str(_style(lbl, "shadow_color", "") or "")
            try:
                sh_x = float(_style(lbl, "shadow_offset_x", 0.0) or 0.0)
                sh_y = float(_style(lbl, "shadow_offset_y", 0.0) or 0.0)
                sh_blur = float(_style(lbl, "shadow_blur", 0.0) or 0.0)
            except (TypeError, ValueError):
                sh_x = sh_y = sh_blur = 0.0
            if box_h > 0:
                painter.setClipRect(QRectF(left, top, width, height))
            for idx, line in enumerate(lines):
                line_font = QFont(font)
                baseline_shift = 0.0
                if vert in ("super", "sub") and line_font.pointSizeF() > 1:
                    line_font.setPointSizeF(line_font.pointSizeF() * 0.7)
                    baseline_shift = (-0.30 if vert == "super" else 0.28) * line_height
                line_fm = QFontMetricsF(line_font)
                lw = line_fm.horizontalAdvance(line)
                x = left + padding
                if align == "center":
                    x = left + padding + (max_width - lw) / 2.0
                elif align == "right":
                    x = left + padding + (max_width - lw)
                y_top = top + padding + idx * line_height
                y_base = y_top + line_height * 0.80 + baseline_shift
                if box_h > 0 and y_top > top + height:
                    break

                def draw_pass(dx: float, dy: float, color: QColor, use_justify: bool = False) -> None:
                    painter.setFont(line_font)
                    painter.setPen(QPen(color))
                    painter.setBrush(QBrush(color))
                    if use_justify and align == "justify" and idx < len(lines) - 1 and box_w > 0:
                        opt = QTextOption(Qt.AlignmentFlag.AlignJustify)
                        rect = QRectF(left + padding + dx, y_top + dy, max_width, line_height)
                        painter.drawText(rect, line, opt)
                    else:
                        painter.drawText(QPointF(x + dx, y_base + dy), line)

                if shadow_color:
                    sc = _color(shadow_color)
                    steps = max(1, int(math.ceil(sh_blur)) + 1)
                    for step in range(steps):
                        frac = 0.0 if steps == 1 else (step / (steps - 1)) * sh_blur
                        dx = sh_x + frac * 0.5
                        dy = sh_y + frac * 0.5
                        alpha = sc.alphaF() / max(1, steps * 0.75)
                        pass_color = QColor(sc)
                        pass_color.setAlphaF(min(1.0, alpha))
                        draw_pass(dx, dy, pass_color)
                if outline_color and outline_width > 0:
                    oc = _color(outline_color)
                    painter.setPen(QPen(oc, 0))
                    offsets = [
                        (ox * outline_width, oy * outline_width)
                        for ox, oy in ((-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1))
                    ]
                    for dx, dy in offsets:
                        draw_pass(dx, dy, oc)
                draw_pass(0.0, 0.0, fill_color, use_justify=True)
        finally:
            painter.restore()


def label_scene_bounding_rect(lbl: Any) -> QRectF:
    """Bounding rectangle of a label in scene coordinates (including rotation)."""
    from PySide6.QtGui import QTransform

    item = TextLabelItem(lbl)
    transform = QTransform()
    transform.translate(float(_style(lbl, "x_karam", 0.0) or 0.0), float(_style(lbl, "y_karam", 0.0) or 0.0))
    try:
        transform.rotate(float(_style(lbl, "rotation", 0.0) or 0.0))
    except (TypeError, ValueError):
        pass
    return transform.mapRect(item.boundingRect())
