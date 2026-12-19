"""System font selection for Naqsha Bay and Jeem PDF output (v0.2.77).

The developer can choose a heading font, a table-heading font, a body font,
and a footer font, each with its own size. The selection is saved with the
existing Bay/Jeem settings in the additive ``app_settings`` JSON, so no
database schema change is needed. Fonts apply to PDF output only; the
on-screen tables and Excel workbooks are unchanged.

Only a font file name (not an absolute path) is stored. ``reportlab`` can load
TrueType fonts and TrueType-flavoured OpenType fonts. OpenType fonts with
PostScript/CFF outlines are detected and treated as unusable because reportlab
cannot embed them. A selected font that cannot be loaded, or that does not
include the Urdu glyphs used by the PDF shaper, falls back to the existing
built-in Unicode font and adds a warning to the PDF.

The font list is built from file names so opening the picker stays fast. The
Urdu glyph check opens only the fonts that are actually selected (and caches
the result).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import os
from pathlib import Path
from struct import unpack_from
import threading
from typing import Any

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

PDF_FONT_ROLES = ("heading", "table_heading", "body", "footer")
PDF_FONT_ROLE_LABELS = {
    "heading": "Heading",
    "table_heading": "Table heading",
    "body": "Body",
    "footer": "Footer",
}

# Size defaults preserve the existing PDF look: 15 pt title, 6.1 pt table
# headings/cells, 8 pt body text, and a 7 pt footer.
DEFAULT_PDF_FONT_SETTINGS = {
    "pdf_heading_font": "",
    "pdf_heading_size": "15",
    "pdf_table_heading_font": "",
    "pdf_table_heading_size": "6.1",
    "pdf_body_font": "",
    "pdf_body_size": "8",
    "pdf_footer_font": "",
    "pdf_footer_size": "7",
}

# Inclusive editable ranges. Values outside a range are rejected by the dialog
# and fall back to the default when an old/corrupt setting is read.
PDF_FONT_SIZE_RANGES = {
    "heading": (Decimal("6"), Decimal("72"), "15"),
    "table_heading": (Decimal("3"), Decimal("36"), "6.1"),
    "body": (Decimal("4"), Decimal("36"), "8"),
    "footer": (Decimal("3"), Decimal("24"), "7"),
}

MAX_FONT_KEY_LENGTH = 200
MIN_FONT_FILE_SIZE = 256

# The body size is the narrative body size. Table rows use the existing
# compact 6.1 pt look at the default 8 pt body size and scale proportionally
# when the developer changes the body size.
BODY_BASE_SIZE = Decimal("8")
TABLE_BODY_BASE_SIZE = Decimal("6.1")

# Section captions are headings. They keep their existing 9 pt (Bay) and
# 10 pt (Jeem) look at the default 15 pt heading size and scale with it.
HEADING_BASE_SIZE = Decimal("15")
SECTION_HEADING_BASE = {
    "bay": Decimal("9"),
    "jeem": Decimal("10"),
}

_FONT_EXTENSIONS = {".ttf", ".otf"}

# A representative Urdu sample. The PDF shaper emits Arabic presentation forms
# (U+FBxx/U+FExx), so both the base letters and the shaped forms must exist.
_URDU_PROBE_TEXT = (
    "اردو پاکستان مالکان سابقہ کھیوٹ"
)

_font_cache_lock = threading.Lock()
_font_cache: list[dict[str, str]] | None = None

_register_lock = threading.Lock()
_registered_fonts: dict[str, str] = {}


# ---------------------------------------------------------------------------
# Settings normalization
# ---------------------------------------------------------------------------

def normalize_pdf_font_key(value: Any) -> str:
    """Return a safe font file name, or an empty string for the default.

    Absolute paths are never stored. A Windows or POSIX directory prefix is
    stripped so an old setting or a pasted path cannot leak a local path into
    the saved settings.
    """
    if value is None:
        return ""
    text = str(value).strip().replace("\\", "/")
    if not text:
        return ""
    text = text.split("/")[-1]
    text = "".join(char for char in text if char.isprintable()).strip()
    return text[:MAX_FONT_KEY_LENGTH]


def parse_pdf_font_size(role: Any, value: Any) -> Decimal | None:
    """Return a valid point size for one role, or ``None`` if it is invalid."""
    key = str(role or "").strip().lower()
    bounds = PDF_FONT_SIZE_RANGES.get(key)
    if bounds is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite():
        return None
    minimum, maximum, _default = bounds
    if number < minimum or number > maximum:
        return None
    return number.quantize(Decimal("0.1"))


def normalize_pdf_font_size(role: Any, value: Any) -> str:
    """Return a canonical point-size string, or the role default if invalid."""
    key = str(role or "").strip().lower()
    bounds = PDF_FONT_SIZE_RANGES.get(key)
    if bounds is None:
        return ""
    parsed = parse_pdf_font_size(key, value)
    if parsed is None:
        return bounds[2]
    return _decimal_text(parsed)


def normalize_pdf_font_settings(raw: Any = None) -> dict[str, str]:
    """Validate saved font choices and sizes without storing absolute paths."""
    source = raw if isinstance(raw, dict) else {}
    result: dict[str, str] = {}
    for role in PDF_FONT_ROLES:
        result[f"pdf_{role}_font"] = normalize_pdf_font_key(
            source.get(f"pdf_{role}_font")
        )
        result[f"pdf_{role}_size"] = normalize_pdf_font_size(
            role, source.get(f"pdf_{role}_size")
        )
    return result


def _decimal_text(number: Decimal) -> str:
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# ---------------------------------------------------------------------------
# System font discovery
# ---------------------------------------------------------------------------

def _font_directories() -> list[Path]:
    """Return existing font folders for Windows, macOS, and Linux."""
    candidates: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        # User-installed fonts should win over system fonts with the same name.
        candidates.append(
            Path(local_app_data) / "Microsoft" / "Windows" / "Fonts"
        )
    windir = os.environ.get("WINDIR")
    if windir:
        candidates.append(Path(windir) / "Fonts")
    home = Path.home()
    candidates.extend([
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
        home / "Library" / "Fonts",
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        home / ".fonts",
        home / ".local" / "share" / "fonts",
    ])
    result: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            resolved = str(path.resolve()).casefold()
        except OSError:
            continue
        if resolved in seen or not path.is_dir():
            continue
        seen.add(resolved)
        result.append(path)
    return result


def _font_label(path: Path) -> str:
    label = path.stem.replace("_", " ").replace("-", " ").strip()
    label = " ".join(label.split())
    suffix = path.suffix.lower().lstrip(".")
    return f"{label} ({suffix})" if label else path.name


def _fallback_font_family(key: Any) -> str:
    """Readable family guess when a font file has no usable name table."""
    text = Path(str(key or "")).stem.replace("_", " ").replace("-", " ")
    return " ".join(text.split())


def _decode_font_name(raw: bytes, platform_id: int, encoding_id: int) -> str:
    """Decode one sfnt ``name`` record without adding a font dependency."""
    try:
        if platform_id == 3 or encoding_id in (10, 11, 12):
            return raw.decode("utf-16-be")
        if platform_id == 1:
            return raw.decode("mac_roman")
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace")


def _name_table_range(data: bytes) -> tuple[int, int] | None:
    """Locate the sfnt ``name`` table, including the first font in a TTC."""
    if len(data) < 12:
        return None
    directory_offset = 0
    if data[:4] == b"ttcf":
        if len(data) < 12:
            return None
        directory_offset = unpack_from(">I", data, 8)[0]
    if data[directory_offset:directory_offset + 4] not in (
        b"\x00\x01\x00\x00", b"true", b"OTTO", b"ttcf"
    ):
        return None
    count = unpack_from(">H", data, directory_offset + 4)[0]
    records = directory_offset + 12
    for index in range(count):
        start = records + index * 16
        if start + 16 > len(data):
            break
        tag, _checksum, offset, length = unpack_from(">4sIII", data, start)
        if tag == b"name" and offset + length <= len(data):
            return offset, length
    return None


@lru_cache(maxsize=512)
def _font_family_from_file(path_text: str, modified_ns: int) -> str:
    """Read the typographic/family name from a TTF/OTF sfnt name table."""
    try:
        data = Path(path_text).read_bytes()
    except OSError:
        return ""
    table = _name_table_range(data)
    if table is None:
        return ""
    name_offset, name_length = table
    if name_offset + 6 > len(data):
        return ""
    _format, count, string_offset = unpack_from(">HHH", data, name_offset)
    records_start = name_offset + 6
    best: tuple[tuple[int, int, int, int], str] | None = None
    for index in range(count):
        start = records_start + index * 12
        if start + 12 > len(data) or start + 12 > name_offset + name_length:
            break
        platform, encoding, language, name_id, length, text_offset = unpack_from(
            ">HHHHHH", data, start
        )
        if name_id not in (16, 1, 4):
            continue
        value_start = name_offset + string_offset + text_offset
        if value_start + length > len(data):
            continue
        text = _decode_font_name(
            data[value_start:value_start + length], platform, encoding
        )
        text = " ".join(text.replace("\x00", "").split())
        if not text or text.lower().startswith("copyright"):
            continue
        rank = (
            {16: 0, 1: 1, 4: 2}[name_id],
            0 if platform == 3 else 1 if platform == 1 else 2,
            0 if language == 0x409 else 1,
            0 if encoding in (1, 10) else 1,
        )
        if best is None or rank < best[0]:
            best = (rank, text)
    return best[1] if best else ""


def font_family_name(key: Any) -> str:
    """Return the family name browsers and Excel need for a saved font key."""
    clean = normalize_pdf_font_key(key)
    if not clean:
        return ""
    path = _find_font_path(clean)
    if path is None:
        return _fallback_font_family(clean)
    try:
        modified_ns = path.stat().st_mtime_ns
    except OSError:
        modified_ns = 0
    return _font_family_from_file(str(path), modified_ns) or _fallback_font_family(
        clean
    )


def _scan_fonts() -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for directory in _font_directories():
        for root, _dirs, files in os.walk(
            directory, onerror=lambda _error: None,
        ):
            for filename in files:
                path = Path(root) / filename
                if path.suffix.lower() not in _FONT_EXTENSIONS:
                    continue
                try:
                    if path.stat().st_size < MIN_FONT_FILE_SIZE:
                        continue
                except OSError:
                    continue
                key = path.name.casefold()
                if key in seen:
                    continue
                seen.add(key)
                entries.append({
                    "key": path.name,
                    "path": str(path),
                    "label": _font_label(path),
                })
    entries.sort(key=lambda item: (item["label"].casefold(), item["key"]))
    return entries


def list_system_fonts(*, refresh: bool = False) -> list[dict[str, str]]:
    """Return discoverable TTF/OTF files as ``{key, path, label}`` items.

    ``key`` is the file name saved in settings. ``label`` is a readable name
    derived from the file name, so the picker does not have to open all fonts.
    """
    global _font_cache
    with _font_cache_lock:
        if refresh or _font_cache is None:
            _font_cache = _scan_fonts()
        return [dict(entry) for entry in _font_cache]


def reset_font_cache() -> None:
    """Clear the discovered-font cache (used by tests and refresh actions)."""
    global _font_cache
    with _font_cache_lock:
        _font_cache = None


def _find_font_path(key: Any) -> Path | None:
    target = normalize_pdf_font_key(key).casefold()
    if not target:
        return None
    for entry in list_system_fonts():
        if entry["key"].casefold() == target:
            return Path(entry["path"])
    return None


def find_font_path(key_or_family: Any) -> Path | None:
    """Find a font file from a saved file key or a readable family name.

    The web editor stores family names so browsers and Excel can use them;
    older grids may still contain file names. Both forms must resolve for the
    grid PDF exporter.
    """
    clean = normalize_pdf_font_key(key_or_family)
    if not clean:
        return None
    exact = _find_font_path(clean)
    if exact is not None:
        return exact
    target = clean.casefold()
    for entry in list_system_fonts():
        family = font_family_name(entry.get("key"))
        if family and family.casefold() == target:
            return Path(entry["path"])
    return None


# ---------------------------------------------------------------------------
# Font validation and registration
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _urdu_probe_codepoints() -> tuple[int, ...]:
    codepoints = {
        ord(char) for char in _URDU_PROBE_TEXT if ord(char) > 0x7F
    }
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        shaped = get_display(arabic_reshaper.reshape(_URDU_PROBE_TEXT))
        codepoints.update(
            ord(char) for char in shaped if ord(char) > 0x7F
        )
    except Exception:
        # The base letters are still a useful check if the shaper is missing.
        pass
    return tuple(sorted(codepoints))


@lru_cache(maxsize=512)
def _probe_font(path_text: str, modified_ns: int) -> tuple[bool, bool, str]:
    """Return ``(loadable, supports_urdu, reason)`` for one font file."""
    probe_name = "NaqshaProbe" + hashlib.sha1(
        f"{path_text}|{modified_ns}".encode("utf-8")
    ).hexdigest()[:10]
    try:
        probe = TTFont(probe_name, path_text)
    except Exception as exc:
        message = str(exc).strip() or exc.__class__.__name__
        return (
            False,
            False,
            f"could not be loaded ({message})",
        )
    glyphs = getattr(probe.face, "charToGlyph", None) or {}
    missing = [
        codepoint
        for codepoint in _urdu_probe_codepoints()
        if codepoint not in glyphs
    ]
    if missing:
        return (
            True,
            False,
            "does not include all Urdu glyphs; Urdu text may not print "
            "correctly",
        )
    return True, True, "supports Urdu"


def _font_status(key: Any) -> dict[str, Any]:
    clean = normalize_pdf_font_key(key)
    if not clean:
        return {
            "key": "",
            "path": "",
            "available": True,
            "urdu": True,
            "message": "Uses the built-in Unicode font.",
        }
    path = _find_font_path(clean)
    if path is None:
        return {
            "key": clean,
            "path": "",
            "available": False,
            "urdu": False,
            "message": (
                f"{clean!r} was not found in the system font folders; "
                "the PDF will use the built-in Unicode font."
            ),
        }
    try:
        modified_ns = path.stat().st_mtime_ns
    except OSError:
        modified_ns = 0
    loadable, urdu, reason = _probe_font(str(path), modified_ns)
    if not loadable:
        return {
            "key": clean,
            "path": str(path),
            "available": False,
            "urdu": False,
            "message": (
                f"{path.name!r} {reason}; the PDF will use the built-in "
                "Unicode font."
            ),
        }
    if not urdu:
        return {
            "key": clean,
            "path": str(path),
            "available": True,
            "urdu": False,
            "message": (
                f"{path.name!r} {reason}; the PDF will use the built-in "
                "Unicode font."
            ),
        }
    return {
        "key": clean,
        "path": str(path),
        "available": True,
        "urdu": True,
        "message": f"{path.name!r} supports Urdu.",
    }


def font_status(key: Any) -> dict[str, Any]:
    """Describe whether a saved font choice can be used for Urdu PDFs."""
    return _font_status(key)


def register_pdf_font(path: Any) -> str:
    """Register one font with reportlab and return its internal font name."""
    path_text = str(Path(str(path)).resolve())
    with _register_lock:
        cached = _registered_fonts.get(path_text)
        if cached:
            return cached
        digest = hashlib.sha1(
            path_text.casefold().encode("utf-8")
        ).hexdigest()[:12]
        name = f"NaqshaFont{digest}"
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, path_text))
        _registered_fonts[path_text] = name
        return name


@lru_cache(maxsize=512)
def _glyph_map(path_text: str, modified_ns: int) -> frozenset[int]:
    """Return the codepoints a TTF/OTF can actually draw."""
    try:
        probe = TTFont("NaqshaGlyphProbe", path_text)
        return frozenset((getattr(probe.face, "charToGlyph", None) or {}).keys())
    except Exception:
        return frozenset()


def font_has_glyphs(key_or_family: Any, text: Any) -> bool:
    """Return whether a font can draw every non-space character in ``text``.

    This is deliberately narrower than :func:`font_status`: a font may fail the
    general Urdu probe yet still cover the exact text in one cell. Grid PDF
    export uses it so a user's chosen font is kept whenever it really works.
    """
    path = None
    raw = key_or_family
    if isinstance(raw, Path):
        path = raw if raw.is_file() else None
    else:
        text_path = Path(str(raw or ""))
        if text_path.is_file():
            path = text_path
    if path is None:
        path = find_font_path(key_or_family)
    if path is None:
        return False
    codepoints = {ord(char) for char in str(text or "") if not char.isspace()}
    codepoints = {point for point in codepoints if point > 0x1F}
    if not codepoints:
        return True
    try:
        modified_ns = path.stat().st_mtime_ns
    except OSError:
        modified_ns = 0
    glyphs = _glyph_map(str(path), modified_ns)
    return bool(glyphs) and codepoints.issubset(glyphs)


def default_pdf_font_name() -> str:
    """Return the existing built-in Unicode font name (or Helvetica)."""
    try:
        from services.naqsha_layout_service import pdf_unicode_font_name

        return pdf_unicode_font_name()
    except Exception:
        return "Helvetica"


def resolve_pdf_fonts(raw_settings: Any = None) -> dict[str, Any]:
    """Resolve saved font choices into reportlab font names and point sizes.

    The return value is::

        {
            "fonts": {
                "heading": {"font_name": ..., "font_size": 15.0,
                            "requested": "", "used_default": True},
                ...
            },
            "warnings": ["..."],
        }

    A missing, unloadable, or non-Urdu font falls back to the built-in Unicode
    font and produces a warning that the PDF builders print.
    """
    settings = normalize_pdf_font_settings(raw_settings)
    fallback = default_pdf_font_name()
    fonts: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for role in PDF_FONT_ROLES:
        label = PDF_FONT_ROLE_LABELS[role]
        key = settings[f"pdf_{role}_font"]
        size = float(settings[f"pdf_{role}_size"])
        font_name = fallback
        used_default = True
        if key:
            status = _font_status(key)
            if status["available"] and status["urdu"]:
                try:
                    font_name = register_pdf_font(status["path"])
                    used_default = False
                except Exception as exc:
                    message = str(exc).strip() or exc.__class__.__name__
                    warnings.append(
                        f"{label} font {key!r} could not be registered "
                        f"({message}); the PDF uses {fallback}."
                    )
            else:
                warnings.append(f"{label} font: {status['message']}")
        fonts[role] = {
            "font_name": font_name,
            "font_size": size,
            "requested": key,
            "used_default": used_default,
        }
    return {"fonts": fonts, "warnings": warnings}


def table_body_size(body_size: Any) -> float:
    """Return the compact table-row size that follows the body size setting."""
    try:
        size = Decimal(str(body_size).strip())
    except (InvalidOperation, TypeError, ValueError):
        size = BODY_BASE_SIZE
    if not size.is_finite() or size <= 0:
        size = BODY_BASE_SIZE
    value = size * TABLE_BODY_BASE_SIZE / BODY_BASE_SIZE
    return float(value.quantize(Decimal("0.01")))


def section_heading_size(heading_size: Any, form: Any) -> float:
    """Return the section-caption size that follows the heading size setting."""
    try:
        size = Decimal(str(heading_size).strip())
    except (InvalidOperation, TypeError, ValueError):
        size = HEADING_BASE_SIZE
    if not size.is_finite() or size <= 0:
        size = HEADING_BASE_SIZE
    base = SECTION_HEADING_BASE.get(str(form or "").strip().lower())
    if base is None:
        base = SECTION_HEADING_BASE["bay"]
    value = size * base / HEADING_BASE_SIZE
    value = max(Decimal("4"), value)
    return float(value.quantize(Decimal("0.01")))
