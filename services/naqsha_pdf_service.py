"""Naqsha PDF page setup shared by Bay and Jeem.

The developer can choose a portrait/landscape orientation and a standard
paper size, or enter a custom width and height in millimetres. These values
are saved with the existing Bay/Jeem settings and are applied only to PDF
output; Excel and the on-screen tables are unchanged.

Page sizes come from ReportLab's built-in ``pagesizes`` constants. No rates,
legal rules, or official form definitions are added here.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from reportlab.lib import pagesizes
from reportlab.lib.units import mm

PDF_ORIENTATIONS = ("portrait", "landscape")
PDF_PAGE_SIZE_CUSTOM = "custom"

# Printable standard sizes. Tiny envelope sizes (A7-A10 etc.) are omitted
# because the Naqsha tables need a usable page width.
PDF_PAGE_SIZE_NAMES = (
    "A0", "A1", "A2", "A3", "A4", "A5", "A6",
    "B0", "B1", "B2", "B3", "B4", "B5", "B6",
    "C0", "C1", "C2", "C3", "C4", "C5", "C6",
    "LETTER", "LEGAL", "TABLOID", "LEDGER",
    "GOV_LETTER", "GOV_LEGAL", "JUNIOR_LEGAL", "HALF_LETTER",
    "ELEVENSEVENTEEN",
)

PDF_PAGE_SIZE_LABELS = {
    "LETTER": "Letter",
    "LEGAL": "Legal",
    "TABLOID": "Tabloid",
    "LEDGER": "Ledger",
    "GOV_LETTER": "Government Letter",
    "GOV_LEGAL": "Government Legal",
    "JUNIOR_LEGAL": "Junior Legal",
    "HALF_LETTER": "Half Letter",
    "ELEVENSEVENTEEN": "11 x 17",
}

DEFAULT_PDF_PAGE_SETUP = {
    "pdf_orientation": "landscape",
    "pdf_page_size": "A4",
    "pdf_custom_width_mm": "210",
    "pdf_custom_height_mm": "297",
}

_MIN_CUSTOM_MM = Decimal("50")
_MAX_CUSTOM_MM = Decimal("2000")


def pdf_page_size_label(name: Any) -> str:
    """Return a readable label for a saved page-size key."""
    key = str(name or "").strip().upper()
    return PDF_PAGE_SIZE_LABELS.get(key, key)


def normalize_custom_mm(value: Any) -> str | None:
    """Return a canonical custom dimension string, or ``None`` if invalid."""
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite():
        return None
    if number < _MIN_CUSTOM_MM or number > _MAX_CUSTOM_MM:
        return None
    number = number.quantize(Decimal("0.01"))
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or None


def _normalize_mm(value: Any, default: str) -> str:
    """Return a canonical millimetre string, or the safe default."""
    return normalize_custom_mm(value) or default


def normalize_pdf_page_setup(raw: Any = None) -> dict[str, str]:
    """Validate the saved PDF page setup without inventing dimensions."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_PDF_PAGE_SETUP

    orientation = str(
        source.get("pdf_orientation") or defaults["pdf_orientation"]
    ).strip().lower()
    if orientation not in PDF_ORIENTATIONS:
        orientation = defaults["pdf_orientation"]

    size_value = str(
        source.get("pdf_page_size") or defaults["pdf_page_size"]
    ).strip()
    if size_value.strip().lower() == PDF_PAGE_SIZE_CUSTOM:
        page_size = PDF_PAGE_SIZE_CUSTOM
    else:
        page_size = size_value.upper()
        if page_size not in PDF_PAGE_SIZE_NAMES:
            page_size = defaults["pdf_page_size"]

    return {
        "pdf_orientation": orientation,
        "pdf_page_size": page_size,
        "pdf_custom_width_mm": _normalize_mm(
            source.get("pdf_custom_width_mm"),
            defaults["pdf_custom_width_mm"],
        ),
        "pdf_custom_height_mm": _normalize_mm(
            source.get("pdf_custom_height_mm"),
            defaults["pdf_custom_height_mm"],
        ),
    }


def resolve_pdf_page_size(settings: Any = None) -> tuple[float, float]:
    """Return the PDF media box in points for the saved page setup."""
    setup = normalize_pdf_page_setup(settings)
    if setup["pdf_page_size"] == PDF_PAGE_SIZE_CUSTOM:
        width = float(setup["pdf_custom_width_mm"]) * mm
        height = float(setup["pdf_custom_height_mm"]) * mm
    else:
        width, height = getattr(
            pagesizes, setup["pdf_page_size"], pagesizes.A4,
        )
    if setup["pdf_orientation"] == "landscape":
        width, height = max(width, height), min(width, height)
    else:
        width, height = min(width, height), max(width, height)
    return float(width), float(height)
