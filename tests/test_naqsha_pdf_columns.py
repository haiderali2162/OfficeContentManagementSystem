"""Shared PDF-only column visibility tests (v0.2.72)."""

from services import naqsha_bay_service as bay
from services import naqsha_jeem_service as jeem
from services import naqsha_pdf_service as pdf


def test_normalize_hidden_columns_parses_and_drops_empty_groups():
    assert pdf.normalize_hidden_columns(None) == {}
    assert pdf.normalize_hidden_columns({"main": ["relation", "relation", ""]}) == {
        "main": ["relation"],
    }
    assert pdf.normalize_hidden_columns("not-a-map") == {}
    assert pdf.normalize_hidden_columns({
        "main": "relation, parent_name",
    }) == {"main": ["relation", "parent_name"]}
    assert pdf.normalize_hidden_columns({"empty": []}) == {}
    assert pdf.normalize_hidden_columns({0: ["x"], "": ["y"]}) == {"0": ["x"]}


def test_filter_columns_removes_hidden_columns_and_keeps_alignment():
    headers = ["Owner", "Relation", "Father", "Share"]
    rows = [["Ali", "s/o", "Muhammad", "1/2"]]
    total = ["TOTAL", "", "", "1/2"]
    keys = ["owner_name", "relation", "parent_name", "share"]

    filtered_headers, filtered_rows, filtered_total = pdf.filter_columns(
        headers, rows, total, keys, ["relation", "parent_name"],
    )
    assert filtered_headers == ["Owner", "Share"]
    assert filtered_rows == [["Ali", "1/2"]]
    assert filtered_total == ["TOTAL", "1/2"]

    # No hidden keys is a pass-through.
    assert pdf.filter_columns(headers, rows, total, keys, []) == (
        headers, rows, total,
    )

    # Hiding every column produces an empty table the caller can skip.
    assert pdf.filter_columns(
        headers, rows, None, keys, keys,
    ) == ([], [], None)


def test_bay_and_jeem_settings_store_normalized_hidden_columns():
    bay_settings = bay.normalize_bay_settings({
        "pdf_hidden_columns": {
            "main": ["relation", "relation"], "land": [],
        },
    })
    assert bay_settings["pdf_hidden_columns"] == {"main": ["relation"]}
    assert bay.normalize_bay_settings({})["pdf_hidden_columns"] == {}

    jeem_settings = jeem.normalize_jeem_settings({
        "pdf_hidden_columns": {"current_land": "land_type part_label"},
    })
    assert jeem_settings["pdf_hidden_columns"] == {
        "current_land": ["land_type", "part_label"],
    }
    assert jeem.normalize_jeem_settings({})["pdf_hidden_columns"] == {}
