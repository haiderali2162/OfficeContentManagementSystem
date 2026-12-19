"""Editable export grid model (pre-export layout/value editor).

Converts an openpyxl worksheet into a plain JSON-safe grid the UI can edit
before export, then renders the grid back to an Excel workbook. Naqsha export
flows use this for the "Edit before export" grid editor.
"""
from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

DEFAULT_FONT = {"name": "Calibri", "size": 11, "bold": False, "italic": False, "underline": False, "strike": False, "color": "000000"}
DEFAULT_FILL = {"color": ""}
DEFAULT_ALIGN = {"horizontal": "left", "vertical": "top", "wrap_text": False}
DEFAULT_BORDER = {"top": False, "bottom": False, "left": False, "right": False, "color": "000000"}


def _norm_color(value: Any) -> str:
    if not value:
        return ""
    s = str(value).strip().lstrip("#")
    if len(s) == 8:
        s = s[2:]
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        return s.upper()
    return ""


def font_name_for_excel(value: Any) -> str:
    """Return the installed font family Excel/browser can actually use.

    The web editor used to save ``Jameel Noori Nastaleeq.ttf``. Excel expects
    ``Jameel Noori Nastaleeq``; CSS has the same problem. Older grids with a
    file name are normalized here without losing a hand-typed family.
    """
    requested = str(value or "").strip()
    if not requested:
        return str(DEFAULT_FONT["name"])
    try:
        from services import naqsha_font_service

        path = naqsha_font_service.find_font_path(requested)
        if path is not None:
            family = naqsha_font_service.font_family_name(path.name)
            if family:
                return family
    except Exception:
        # Font discovery is best-effort; the readable typed value still works.
        pass
    cleaned = requested
    lowered = cleaned.casefold()
    for suffix in (".ttf", ".otf"):
        if lowered.endswith(suffix):
            cleaned = cleaned[:-len(suffix)]
            break
    return cleaned.replace("_", " ").replace("-", " ").strip() or str(
        DEFAULT_FONT["name"]
    )


def _style_from_cell(cell) -> dict[str, Any]:
    font = cell.font or Font()
    fill = cell.fill or PatternFill()
    align = cell.alignment or Alignment()
    border = cell.border or Border()

    def _has_side(side: Side | None) -> bool:
        return bool(side and side.style and str(side.style).lower() not in ("none",))

    fill_color = ""
    try:
        if fill.fill_type == "solid" and fill.fgColor:
            fill_color = _norm_color(getattr(fill.fgColor, "rgb", None) or "")
    except Exception:
        fill_color = ""
    return {
        "font": {
            "name": str(getattr(font, "name", None) or DEFAULT_FONT["name"]),
            "size": float(getattr(font, "size", None) or DEFAULT_FONT["size"]),
            "bold": bool(getattr(font, "bold", False)),
            "italic": bool(getattr(font, "italic", False)),
            "underline": bool(getattr(font, "underline", None) and str(font.underline) not in ("none", "None", "False")),
            "strike": bool(getattr(font, "strike", False)),
            "color": _norm_color(getattr(getattr(font, "color", None), "rgb", None)) or "000000",
        },
        "fill": {"color": fill_color},
        "align": {
            "horizontal": str(getattr(align, "horizontal", None) or "left"),
            "vertical": str(getattr(align, "vertical", None) or "top"),
            "wrap_text": bool(getattr(align, "wrap_text", False)),
        },
        "border": {
            "top": _has_side(getattr(border, "top", None)),
            "bottom": _has_side(getattr(border, "bottom", None)),
            "left": _has_side(getattr(border, "left", None)),
            "right": _has_side(getattr(border, "right", None)),
            "color": _norm_color(getattr(getattr(getattr(border, "left", None), "color", None), "rgb", None)) or "000000",
        },
    }


def workbook_to_grid(wb: Workbook, sheet_name: str | None = None, *, max_rows: int = 250, max_cols: int = 40) -> dict[str, Any]:
    ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
    max_row = min(max(ws.max_row or 1, 1), max_rows)
    max_col = min(max(ws.max_column or 1, 1), max_cols)
    rows: list[list[dict[str, Any]]] = []
    for r in range(1, max_row + 1):
        row_cells = []
        for c in range(1, max_col + 1):
            cell = ws.cell(row=r, column=c)
            value = "" if cell.value is None else str(cell.value)
            row_cells.append({"value": value, "style": _style_from_cell(cell)})
        rows.append(row_cells)
    col_widths = []
    for c in range(1, max_col + 1):
        letter = get_column_letter(c)
        dim = ws.column_dimensions.get(letter)
        col_widths.append(round(float(dim.width), 2) if dim and dim.width else 8.43)
    row_heights = []
    for r in range(1, max_row + 1):
        dim = ws.row_dimensions.get(r)
        row_heights.append(round(float(dim.height), 2) if dim and dim.height else 15.0)
    merges = []
    for rng in ws.merged_cells.ranges:
        if rng.min_row <= max_row and rng.min_col <= max_col:
            merges.append({"min_row": rng.min_row, "min_col": rng.min_col, "max_row": min(rng.max_row, max_row), "max_col": min(rng.max_col, max_col)})
    return {"sheet_name": ws.title, "rows": rows, "col_widths": col_widths, "row_heights": row_heights, "merges": merges}


def _default_cell() -> dict[str, Any]:
    return {"value": "", "style": {"font": dict(DEFAULT_FONT), "fill": dict(DEFAULT_FILL), "align": dict(DEFAULT_ALIGN), "border": dict(DEFAULT_BORDER)}}


def ensure_grid_shape(grid: dict[str, Any]) -> dict[str, Any]:
    rows = list(grid.get("rows") or [])
    if not rows:
        rows = [[_default_cell()]]
    col_count = max((len(r) for r in rows), default=1)
    for row in rows:
        while len(row) < col_count:
            row.append(_default_cell())
    grid["rows"] = rows
    col_widths = list(grid.get("col_widths") or [])
    while len(col_widths) < col_count:
        col_widths.append(8.43)
    grid["col_widths"] = col_widths[:col_count]
    row_heights = list(grid.get("row_heights") or [])
    while len(row_heights) < len(rows):
        row_heights.append(15.0)
    grid["row_heights"] = row_heights[:len(rows)]
    grid.setdefault("merges", [])
    grid.setdefault("sheet_name", "Sheet1")
    direction = str(grid.get("direction") or "ltr").strip().lower()
    grid["direction"] = "rtl" if direction == "rtl" else "ltr"
    return grid


def add_row(grid: dict[str, Any], at: int | None = None) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    idx = len(grid["rows"]) if at is None else max(0, min(int(at), len(grid["rows"])))
    grid["rows"].insert(idx, [_default_cell() for _ in range(len(grid["col_widths"]))])
    grid["row_heights"].insert(idx, 15.0)
    new_merges = []
    for m in grid.get("merges", []):
        m = dict(m)
        if m["min_row"] - 1 >= idx:
            m["min_row"] += 1; m["max_row"] += 1
        elif m["max_row"] - 1 >= idx:
            m["max_row"] += 1
        new_merges.append(m)
    grid["merges"] = new_merges
    return grid


def remove_row(grid: dict[str, Any], at: int) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    at = int(at)
    if len(grid["rows"]) <= 1 or at < 0 or at >= len(grid["rows"]):
        return grid
    grid["rows"].pop(at); grid["row_heights"].pop(at)
    new_merges = []
    for m in grid.get("merges", []):
        m = dict(m)
        if m["min_row"] - 1 == at and m["max_row"] - 1 == at:
            continue
        if m["min_row"] - 1 > at: m["min_row"] -= 1
        if m["max_row"] - 1 > at: m["max_row"] -= 1
        if m["max_row"] >= m["min_row"]: new_merges.append(m)
    grid["merges"] = new_merges
    return grid


def add_col(grid: dict[str, Any], at: int | None = None) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    idx = len(grid["col_widths"]) if at is None else max(0, min(int(at), len(grid["col_widths"])))
    for row in grid["rows"]:
        row.insert(idx, _default_cell())
    grid["col_widths"].insert(idx, 8.43)
    new_merges = []
    for m in grid.get("merges", []):
        m = dict(m)
        if m["min_col"] - 1 >= idx:
            m["min_col"] += 1; m["max_col"] += 1
        elif m["max_col"] - 1 >= idx:
            m["max_col"] += 1
        new_merges.append(m)
    grid["merges"] = new_merges
    return grid


def remove_col(grid: dict[str, Any], at: int) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    at = int(at)
    if len(grid["col_widths"]) <= 1 or at < 0 or at >= len(grid["col_widths"]):
        return grid
    for row in grid["rows"]:
        row.pop(at)
    grid["col_widths"].pop(at)
    new_merges = []
    for m in grid.get("merges", []):
        m = dict(m)
        if m["min_col"] - 1 == at and m["max_col"] - 1 == at:
            continue
        if m["min_col"] - 1 > at: m["min_col"] -= 1
        if m["max_col"] - 1 > at: m["max_col"] -= 1
        if m["max_col"] >= m["min_col"]: new_merges.append(m)
    grid["merges"] = new_merges
    return grid


def apply_style(grid: dict[str, Any], r1: int, c1: int, r2: int, c2: int, patch: dict[str, Any]) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    rows = grid["rows"]
    rr1, rr2 = sorted((max(0, int(r1)), min(len(rows) - 1, int(r2))))
    cc1, cc2 = sorted((max(0, int(c1)), min(len(grid["col_widths"]) - 1, int(c2))))
    for r in range(rr1, rr2 + 1):
        for c in range(cc1, cc2 + 1):
            style = rows[r][c].setdefault("style", {})
            for group, vals in (patch or {}).items():
                if isinstance(vals, dict):
                    style.setdefault(group, {}).update(vals)
                else:
                    style[group] = vals
    return grid


def set_cell_value(grid: dict[str, Any], r: int, c: int, value: str) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    r, c = int(r), int(c)
    if 0 <= r < len(grid["rows"]) and 0 <= c < len(grid["col_widths"]):
        grid["rows"][r][c]["value"] = str(value)
    return grid


def grid_to_workbook(grid: dict[str, Any]) -> Workbook:
    grid = ensure_grid_shape(deepcopy(grid))
    wb = Workbook()
    ws = wb.active
    ws.title = str(grid.get("sheet_name") or "Sheet1")[:31] or "Sheet1"
    for r_idx, row in enumerate(grid["rows"], start=1):
        for c_idx, cell in enumerate(row, start=1):
            ws_cell = ws.cell(row=r_idx, column=c_idx, value=cell.get("value", ""))
            st = cell.get("style") or {}
            f = st.get("font") or {}
            fill = st.get("fill") or {}
            al = st.get("align") or {}
            bd = st.get("border") or {}
            color = _norm_color(f.get("color")) or "000000"
            ws_cell.font = Font(
                name=font_name_for_excel(f.get("name")),
                size=float(f.get("size") or 11),
                bold=bool(f.get("bold")),
                italic=bool(f.get("italic")),
                underline="single" if f.get("underline") else "none",
                strike=bool(f.get("strike")),
                color=color,
            )
            fill_color = _norm_color(fill.get("color"))
            if fill_color:
                ws_cell.fill = PatternFill(fill_type="solid", fgColor=fill_color)
            ws_cell.alignment = Alignment(
                horizontal=str(al.get("horizontal") or "left"),
                vertical=str(al.get("vertical") or "top"),
                wrap_text=bool(al.get("wrap_text")),
            )
            side_color = _norm_color(bd.get("color")) or "000000"
            def _side(on: bool):
                return Side(style="thin", color=side_color) if on else Side(style=None)
            ws_cell.border = Border(left=_side(bool(bd.get("left"))), right=_side(bool(bd.get("right"))), top=_side(bool(bd.get("top"))), bottom=_side(bool(bd.get("bottom"))))
    for c_idx, width in enumerate(grid.get("col_widths") or [], start=1):
        ws.column_dimensions[get_column_letter(c_idx)].width = float(width or 8.43)
    for r_idx, height in enumerate(grid.get("row_heights") or [], start=1):
        ws.row_dimensions[r_idx].height = float(height or 15.0)
    for m in grid.get("merges") or []:
        try:
            ws.merge_cells(start_row=int(m["min_row"]), start_column=int(m["min_col"]), end_row=int(m["max_row"]), end_column=int(m["max_col"]))
        except Exception:
            pass
    return wb


def merge_cells(grid: dict[str, Any], r1: int, c1: int, r2: int, c2: int) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    rr1, rr2 = sorted((max(0, int(r1)), min(len(grid["rows"]) - 1, int(r2))))
    cc1, cc2 = sorted((max(0, int(c1)), min(len(grid["col_widths"]) - 1, int(c2))))
    grid.setdefault("merges", [])
    grid["merges"].append({"min_row": rr1+1, "min_col": cc1+1, "max_row": rr2+1, "max_col": cc2+1})
    return grid


def unmerge_cells(grid: dict[str, Any], r1: int, c1: int, r2: int, c2: int) -> dict[str, Any]:
    grid = ensure_grid_shape(grid)
    rr1, rr2 = sorted((max(0, int(r1)), min(len(grid["rows"]) - 1, int(r2))))
    cc1, cc2 = sorted((max(0, int(c1)), min(len(grid["col_widths"]) - 1, int(c2))))
    keep = []
    for m in grid.get("merges", []):
        if not (int(m.get("min_row",1))-1 == rr1 and int(m.get("min_col",1))-1 == cc1 and int(m.get("max_row",1))-1 == rr2 and int(m.get("max_col",1))-1 == cc2):
            keep.append(m)
    grid["merges"] = keep
    return grid


def grid_to_excel_bytes(grid: dict[str, Any]) -> bytes:
    out = BytesIO()
    grid_to_workbook(grid).save(out)
    return out.getvalue()


def _contains_urdu(value: Any) -> bool:
    text = str(value or "")
    return any(
        "\u0600" <= char <= "\u06ff"
        or "\u0750" <= char <= "\u077f"
        or "\ufb50" <= char <= "\ufdff"
        or "\ufe70" <= char <= "\ufeff"
        for char in text
    )


def _wrap_urdu_pdf_lines(
    text: Any,
    font_name: str,
    font_size: float,
    max_width: float,
) -> list[str]:
    """Wrap RTL text before shaping so wrapped lines keep their word order.

    ReportLab's optional bidi support is not installed. ``shape_pdf_text``
    therefore returns a visually ordered string; letting ``Paragraph`` wrap
    that string can put the first logical words on the second line. Wrapping
    the original words first and shaping each line preserves reading order.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from services import naqsha_layout_service

    source = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    result: list[str] = []
    for logical_line in source.split("\n"):
        words = logical_line.split()
        if not words:
            result.append("")
            continue
        current: list[str] = []
        for word in words:
            candidate = " ".join(current + [word])
            shaped = naqsha_layout_service.shape_pdf_text(candidate)
            if current and stringWidth(shaped, font_name, font_size) > max_width:
                result.append(" ".join(current))
                current = [word]
            else:
                current.append(word)
        if current:
            result.append(" ".join(current))
    return result


def _shape_for_pdf_font(
    text: str, font_name: str, naqsha_font_service: Any, naqsha_layout_service: Any,
) -> str:
    """Shape Urdu text for the font that will actually draw it.

    The default PDF path uses arabic_reshaper + bidi and produces presentation
    forms. Some installed Urdu fonts (e.g. Jameel Noori) contain base Arabic
    glyphs but not those presentation forms; for them we fall back to bidi-only
    visual ordering so the selected font can still render.
    """
    shaped = naqsha_layout_service.shape_pdf_text(text)
    if naqsha_font_service.font_has_glyphs(font_name, shaped):
        return shaped
    try:
        from bidi.algorithm import get_display

        visual = get_display(str(text or ""))
    except Exception:
        visual = str(text or "")
    if naqsha_font_service.font_has_glyphs(font_name, visual):
        return visual
    return shaped


def _pdf_font_for_cell(
    cell_style: dict[str, Any],
    fallback_font: str,
    fallback_size: float,
    value: Any,
    naqsha_font_service: Any,
) -> tuple[str, float, str]:
    """Resolve one cell's saved font for the grid PDF.

    Returns (font_name, size, mode) where mode is "shaped", "visual", or
    "fallback". A saved family name or an older file name both resolve through
    the shared Naqsha font service. The font is kept when it can draw the
    actual cell text; only genuinely missing glyphs fall back.
    """
    font = (cell_style or {}).get("font") or {}
    requested = str(font.get("name") or "").strip()
    try:
        size = float(font.get("size") or fallback_size)
    except (TypeError, ValueError):
        size = fallback_size
    if not requested:
        return fallback_font, size, "fallback"
    try:
        path = naqsha_font_service.find_font_path(requested)
        if path is None:
            return fallback_font, size, "fallback"
        status = naqsha_font_service.font_status(path.name)
        if not status.get("available"):
            return fallback_font, size, "fallback"
        registered = naqsha_font_service.register_pdf_font(path)
        if _contains_urdu(value):
            from services import naqsha_layout_service

            shaped = naqsha_layout_service.shape_pdf_text(value)
            if naqsha_font_service.font_has_glyphs(path, shaped):
                return registered, size, "shaped"
            try:
                from bidi.algorithm import get_display

                visual = get_display(str(value or ""))
            except Exception:
                visual = str(value or "")
            if naqsha_font_service.font_has_glyphs(path, visual):
                return registered, size, "visual"
            return fallback_font, size, "fallback"
        # Non-Urdu text: keep selected font when it has the glyphs.
        if naqsha_font_service.font_has_glyphs(path, value):
            return registered, size, "plain"
        return fallback_font, size, "fallback"
    except Exception:
        # A broken font choice must not prevent the whole grid from exporting.
        return fallback_font, size, "fallback"


def _grid_pdf_font_roles(resolved: dict[str, Any], texts: list[Any]) -> dict[str, Any]:
    """Use an installed Urdu font if the saved/default choice cannot render it.

    This is limited to the simple grid PDF export. It leaves explicit saved
    font choices untouched and does not change the shared Bay/Jeem defaults.
    """
    roles = resolved["fonts"]
    if not any(_contains_urdu(text) for text in texts):
        return roles
    if not any(bool(info.get("used_default")) for info in roles.values()):
        return roles
    try:
        from services import naqsha_font_service

        entries = list(naqsha_font_service.list_system_fonts())

        def _sort_key(entry: dict[str, Any]) -> tuple[int, str]:
            key = str(entry.get("key") or "").casefold()
            hinted = any(
                word in key
                for word in ("noto", "arabic", "urdu", "nastaleeq", "jameel")
            )
            return (0 if hinted else 1, key)

        for entry in sorted(entries, key=_sort_key):
            status = naqsha_font_service.font_status(entry.get("key"))
            if status["available"] and status["urdu"] and status["path"]:
                font_name = naqsha_font_service.register_pdf_font(status["path"])
                for info in roles.values():
                    if info.get("used_default"):
                        info["font_name"] = font_name
                break
    except Exception:
        pass
    return roles


def grid_to_simple_pdf_bytes(
    grid: dict[str, Any], title: str = "Export",
    settings: dict[str, Any] | None = None,
) -> bytes:
    """Render the edited grid to a PDF using Naqsha's Unicode font path.

    The simple grid export previously used ReportLab's built-in Helvetica,
    which cannot display Urdu and produced black boxes. It now reuses the same
    font resolver and Arabic shaper as the Bay/Jeem PDF builders, so saved
    Urdu-capable font choices apply here as well.
    """
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib.units import mm

    from services import naqsha_font_service, naqsha_layout_service

    grid = ensure_grid_shape(deepcopy(grid))
    rows = grid.get("rows") or []
    col_widths = grid.get("col_widths") or []
    direction = str(grid.get("direction") or "ltr").strip().lower()
    is_rtl = direction == "rtl"
    ncols = max(len(col_widths), max((len(r) for r in rows), default=0), 1)
    out = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(out, pagesize=page, leftMargin=8*mm, rightMargin=8*mm, topMargin=8*mm, bottomMargin=8*mm, title=title)
    resolved = naqsha_font_service.resolve_pdf_fonts(settings or {})
    all_texts = [title or "Export"]
    all_texts.extend(
        str((cell or {}).get("value") or "")
        for row in rows for cell in row
    )
    roles = _grid_pdf_font_roles(resolved, all_texts)
    heading_font = roles["heading"]["font_name"]
    heading_size = float(roles["heading"]["font_size"])
    body_font = roles["body"]["font_name"]
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "GridTitle",
        parent=styles["Title"],
        fontName=heading_font,
        fontSize=heading_size,
        leading=round(heading_size * 1.2, 2),
    )
    body = ParagraphStyle(
        "GridBody",
        parent=styles["BodyText"],
        fontName=body_font,
        fontSize=7,
        leading=8.5,
        wordWrap="LTR",
    )
    paragraph_styles: dict[tuple[str, float, bool, str], Any] = {}

    def cell_paragraph_style(
        font_name: str, font_size: float, rtl: bool, color: str,
    ) -> Any:
        key = (font_name, font_size, rtl, color)
        if key not in paragraph_styles:
            # rlbidi is not installed, so the shaper supplies visual order.
            # Urdu lines are right-aligned to match that visual order.
            paragraph_styles[key] = ParagraphStyle(
                "GridCell",
                parent=body,
                fontName=font_name,
                fontSize=font_size,
                leading=round(font_size * 1.25, 2),
                alignment=TA_RIGHT if rtl else TA_LEFT,
                textColor=colors.HexColor("#" + color) if color else colors.black,
                wordWrap="LTR",
            )
        return paragraph_styles[key]

    total = sum(float(w or 8.43) for w in col_widths) or 1.0
    avail = page[0] - 16*mm
    widths = [max(12, avail * (float(w or 8.43) / total)) for w in col_widths]
    display_widths = list(reversed(widths)) if is_rtl else widths
    shaped_title = naqsha_layout_service.shape_pdf_text(str(title or "Export"))
    story = [Paragraph(escape(shaped_title), title_style), Spacer(1, 2*mm)]
    def _display_col(c_idx: int) -> int:
        return (ncols - 1 - c_idx) if is_rtl else c_idx

    data = []
    for row in rows:
        render_row = list(reversed(row)) if is_rtl else list(row)
        data_row = []
        for display_idx, cell in enumerate(render_row):
            c_idx = (ncols - 1 - display_idx) if is_rtl else display_idx
            val = str((cell or {}).get("value") or "")
            cell_style = (cell or {}).get("style") or {}
            cell_font, cell_size, mode = _pdf_font_for_cell(
                cell_style, body_font, 7.0, val, naqsha_font_service,
            )
            font_color = _norm_color(
                (cell_style.get("font") or {}).get("color")
            ) or "000000"
            if _contains_urdu(val):
                cell_width = max(12, widths[c_idx] - 6) if c_idx < len(widths) else 60
                lines = _wrap_urdu_pdf_lines(
                    val, cell_font, cell_size, cell_width,
                )
                def _shape_line(line: str) -> str:
                    if mode == "visual":
                        try:
                            from bidi.algorithm import get_display
                            return get_display(line)
                        except Exception:
                            return line
                    return naqsha_layout_service.shape_pdf_text(line)

                shaped = "<br/>".join(
                    escape(_shape_line(line))
                    for line in lines
                )
                data_row.append(Paragraph(
                    shaped,
                    cell_paragraph_style(cell_font, cell_size, True, font_color),
                ))
            else:
                shaped = naqsha_layout_service.shape_pdf_text(val)
                data_row.append(Paragraph(
                    escape(shaped).replace("\n", "<br/>"),
                    cell_paragraph_style(cell_font, cell_size, False, font_color),
                ))
        data.append(data_row)
    if not data:
        data = [[""]]
    t = Table(data, colWidths=display_widths, repeatRows=1)
    style_cmds = [
        ("GRID", (0,0), (-1,-1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("LEFTPADDING", (0,0), (-1,-1), 2),
        ("RIGHTPADDING", (0,0), (-1,-1), 2),
        ("TOPPADDING", (0,0), (-1,-1), 1.5),
        ("BOTTOMPADDING", (0,0), (-1,-1), 1.5),
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row):
            st = (cell or {}).get("style") or {}
            dc = _display_col(c_idx)
            fill = (st.get("fill") or {}).get("color") or ""
            if fill:
                try:
                    style_cmds.append(("BACKGROUND", (dc,r_idx), (dc,r_idx), colors.HexColor("#" + _norm_color(fill))))
                except Exception:
                    pass
            align = (st.get("align") or {}).get("horizontal") or "left"
            if align in ("center","right"):
                style_cmds.append(("ALIGN", (dc,r_idx), (dc,r_idx), align.upper()))
    t.setStyle(TableStyle(style_cmds))
    story.append(t)
    doc.build(story)
    return out.getvalue()
