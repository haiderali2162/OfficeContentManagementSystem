"""Naqsha PDF page setup tests (v0.2.70)."""

from reportlab.lib.pagesizes import A4, LEGAL, landscape
from reportlab.lib.units import mm

from services import naqsha_pdf_service as pdf


def test_pdf_page_setup_defaults_and_normalization():
    defaults = pdf.normalize_pdf_page_setup()
    assert defaults["pdf_orientation"] == "landscape"
    assert defaults["pdf_page_size"] == "A4"
    assert defaults["pdf_custom_width_mm"] == "210"
    assert defaults["pdf_custom_height_mm"] == "297"

    normalized = pdf.normalize_pdf_page_setup({
        "pdf_orientation": "portrait",
        "pdf_page_size": "letter",
        "pdf_custom_width_mm": "300",
        "pdf_custom_height_mm": "200.50",
    })
    assert normalized["pdf_orientation"] == "portrait"
    assert normalized["pdf_page_size"] == "LETTER"
    assert normalized["pdf_custom_width_mm"] == "300"
    assert normalized["pdf_custom_height_mm"] == "200.5"

    fallback = pdf.normalize_pdf_page_setup({
        "pdf_orientation": "diagonal",
        "pdf_page_size": "poster",
        "pdf_custom_width_mm": "not-a-number",
        "pdf_custom_height_mm": "5000",
    })
    assert fallback["pdf_orientation"] == "landscape"
    assert fallback["pdf_page_size"] == "A4"
    assert fallback["pdf_custom_width_mm"] == "210"
    assert fallback["pdf_custom_height_mm"] == "297"


def test_pdf_page_setup_custom_bounds_and_canonical_text():
    assert pdf.normalize_custom_mm("50") == "50"
    assert pdf.normalize_custom_mm("2000") == "2000"
    assert pdf.normalize_custom_mm("49.99") is None
    assert pdf.normalize_custom_mm("2000.01") is None
    assert pdf.normalize_custom_mm("") is None
    assert pdf.normalize_custom_mm("abc") is None
    assert pdf.normalize_custom_mm("210.50") == "210.5"


def test_resolve_pdf_page_size_keeps_old_landscape_a4_default():
    width, height = pdf.resolve_pdf_page_size({})
    old_width, old_height = landscape(A4)
    assert width == old_width
    assert height == old_height


def test_resolve_pdf_page_size_standard_and_custom_orientations():
    portrait_width, portrait_height = pdf.resolve_pdf_page_size({
        "pdf_orientation": "portrait",
        "pdf_page_size": "A4",
    })
    assert portrait_width == A4[0]
    assert portrait_height == A4[1]

    legal_width, legal_height = pdf.resolve_pdf_page_size({
        "pdf_orientation": "landscape",
        "pdf_page_size": "LEGAL",
    })
    assert legal_width == LEGAL[1]
    assert legal_height == LEGAL[0]

    custom_landscape = pdf.resolve_pdf_page_size({
        "pdf_orientation": "landscape",
        "pdf_page_size": "custom",
        "pdf_custom_width_mm": "300",
        "pdf_custom_height_mm": "200",
    })
    assert custom_landscape[0] == 300 * mm
    assert custom_landscape[1] == 200 * mm

    custom_portrait = pdf.resolve_pdf_page_size({
        "pdf_orientation": "portrait",
        "pdf_page_size": "custom",
        "pdf_custom_width_mm": "300",
        "pdf_custom_height_mm": "200",
    })
    assert custom_portrait[0] == 200 * mm
    assert custom_portrait[1] == 300 * mm
