"""Shared Naqsha A/B/C/D status-board tests (v0.2.71)."""

from services import naqsha_service as naqsha


def test_normalize_status_rows_parses_rows_and_fills_missing():
    assert naqsha.normalize_status_rows(
        [["A", "B"], ["C", "D"]]
    ) == [["A", "B"], ["C", "D"]]
    assert naqsha.normalize_status_rows(
        "A B C D"
    ) == [["A", "B", "C", "D"]]
    assert naqsha.normalize_status_rows(
        [["A", "A", "X"], ["B"]]
    ) == [["A"], ["B", "C", "D"]]
    assert naqsha.normalize_status_rows(
        [], order=["D", "C", "B", "A"]
    ) == [["D", "C", "B", "A"]]
    # A missing/None value keeps the full default order in one row.
    assert naqsha.normalize_status_rows(
        None, order=["D", "C", "B", "A"]
    ) == [["D", "C", "B", "A"]]


def test_normalize_status_layout_board_flattens_order_and_drops_rows_elsewhere():
    board = naqsha.normalize_status_layout({
        "status_layout": "board",
        "status_rows": [["A", "B"], ["C", "D"]],
        "status_order": ["A", "B", "C", "D"],
    })
    assert board["status_layout"] == "board"
    assert board["status_rows"] == [["A", "B"], ["C", "D"]]
    assert board["status_order"] == ["A", "B", "C", "D"]

    board_default = naqsha.normalize_status_layout({
        "status_layout": "board",
    })
    assert board_default["status_rows"] == [
        ["C", "D", "A", "B"]
    ]

    row = naqsha.normalize_status_layout({
        "status_layout": "row",
        "status_rows": [["A", "B"], ["C", "D"]],
        "status_order": ["D", "C", "B", "A"],
    })
    assert "status_rows" not in row
    assert row["status_order"] == ["D", "C", "B", "A"]


def test_visible_status_rows_respects_toggles_and_flattens_sections():
    settings = {
        "status_layout": "board",
        "status_rows": [["A", "B"], ["C", "D"]],
        "status_order": ["A", "B", "C", "D"],
        "show_previous_status": False,
        "show_current_land": False,
    }
    assert naqsha.visible_status_rows(settings) == [["A"]]
    assert naqsha.visible_status_sections(settings) == ["A"]

    settings["show_previous_status"] = True
    settings["show_current_land"] = True
    assert naqsha.visible_status_rows(settings) == [
        ["A", "B"], ["C", "D"],
    ]
    assert naqsha.visible_status_sections(settings) == [
        "A", "B", "C", "D",
    ]


def test_status_rows_for_non_board_layouts_keeps_single_order_row():
    assert naqsha.status_rows_for({
        "status_layout": "row",
        "status_order": ["D", "C", "B", "A"],
    }) == [["D", "C", "B", "A"]]
    assert naqsha.status_rows_for({
        "status_layout": "column",
        "status_order": ["A", "B", "C", "D"],
    }) == [["A", "B", "C", "D"]]
