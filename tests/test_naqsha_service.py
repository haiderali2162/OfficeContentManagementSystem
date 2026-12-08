"""Naqsha module tests on temporary SQLite databases (step 1)."""

import json
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from core.database import Base
from services import naqsha_layout_service, naqsha_service


def test_blank_fallbacks_fill_only_empty_khewat_cells_and_row_edits_win():
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n"
        "\t2-0-0\n"
        "12\t1-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    corrected = naqsha_service.apply_naqsha_corrections(
        headers, rows, mapping,
        dataset="land", custom_fields=[],
        blank_fallbacks={"khewat_no": "99"},
        row_overrides={3: {"khewat_no": ""}},
    )
    assert corrected["rows"][0][0] == "99"  # blank source cell was filled
    assert corrected["rows"][1][0] == ""  # explicit row clear wins
    assert not any("blank fallback" in warning
                   for warning in corrected["warnings"])


def test_field_requirements_defaults_and_saved_overrides(custom_field_store):
    land_defaults = naqsha_service.get_field_requirements("land")
    assert land_defaults["khewat_no"] is True
    assert land_defaults["area"] is False
    owner_defaults = naqsha_service.get_field_requirements("owner")
    assert owner_defaults["owner_name"] is True
    assert owner_defaults["area"] is True
    assert owner_defaults["khewat_no"] is False

    required_area = naqsha_service.set_field_requirement(
        "land", "area", True,
    )
    assert required_area["area"] is True
    optional_khewat = naqsha_service.set_field_requirement(
        "land", "khewat_no", False,
    )
    assert optional_khewat["khewat_no"] is False
    assert custom_field_store[naqsha_service.NAQSHA_REQUIRED_FIELDS_KEY][
        "land"
    ] == {"area": True, "khewat_no": False}

    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.set_field_requirement("land", "not_a_field", True)


def test_optional_khewat_suppresses_blank_row_warning():
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n\t2-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    required = naqsha_service.get_field_requirements("land")
    required_rows = naqsha_service.build_land_rows(
        headers, rows, mapping, required_fields=required,
    )
    assert "Khewat No. is empty" in required_rows[0]["problem"]
    required_issues = naqsha_service.diagnose_naqsha_preview(
        required_rows, [], [], land_required_fields=required,
    )
    assert any(issue["number"] == "NAQ-014"
               and "Khewat No." in issue["message"]
               for issue in required_issues)

    optional = {**required, "khewat_no": False}
    optional_rows = naqsha_service.build_land_rows(
        headers, rows, mapping, required_fields=optional,
    )
    assert optional_rows[0]["problem"] == ""
    optional_issues = naqsha_service.diagnose_naqsha_preview(
        optional_rows, [], [], land_required_fields=optional,
    )
    assert not any("Khewat No." in issue["message"]
                   for issue in optional_issues)


def test_required_custom_field_warns_but_still_saves(
    naqsha_database, custom_field_store,
):
    created = naqsha_service.add_custom_field("land", "Mutation No.")
    key = created["key"]
    requirements = naqsha_service.set_field_requirement("land", key, True)
    header_list, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n12\t2-0-0\n"
    )
    headers = [*header_list, "Mutation No."]
    rows = [[*row, ""] for row in rows]
    mapping = {
        **naqsha_service.suggest_column_mapping(header_list, "land"),
        key: 2,
    }
    land_rows = naqsha_service.build_land_rows(headers, rows, mapping)
    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, [], [], land_required_fields=requirements,
    )
    assert any(issue["number"] == "NAQ-014"
               and "Mutation No." in issue["message"]
               for issue in issues)

    groups = naqsha_service.build_naqsha_preview(land_rows, [])
    saved = naqsha_service.save_naqsha_records(
        {"mauza": "Required Field Mauza", "district": "Lahore"}, groups,
    )
    assert saved["records"] == 1


@pytest.fixture
def naqsha_database(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'naqsha.sqlite3').as_posix()}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    isolated_sessions = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(naqsha_service, "SessionLocal", isolated_sessions)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def custom_field_store(monkeypatch):
    """In-memory stand-in for the app_settings JSON table."""
    store = {}

    def remember(key, value):
        store[key] = json.loads(json.dumps(value))

    monkeypatch.setattr(
        naqsha_service, "get_setting",
        lambda key, default=None: store.get(key, default),
    )
    monkeypatch.setattr(naqsha_service, "set_setting", remember)
    return store


def _land_sample():
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No.\tKhatoni No.\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
        "12\t101\t5\t24\tNehri\t2-0-0\n"
        "12\t101\t5\t25\tBarani\t10k5m\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    return naqsha_service.build_land_rows(headers, rows, mapping)


def _owner_sample(khewat: str = "12"):
    headers, rows = naqsha_service.parse_pasted_table(
        "Name of Owner\tQaum\tHissa\tRaqba\n"
        "Ali s/o Muhammad\tRajput\t1/4\t1-0-0\n"
        "Ahmed d/o Fatima\tRajput\t\t20m\n"
        "Sara w/o Bilal\tJat\t2/4\t2-0-0\n"
        f"Imran widow of Kasim\tJat\t\t40m\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "owner")
    rows = naqsha_service.build_owner_rows(headers, rows, mapping)
    for row in rows:
        row["khewat_no"] = khewat
    return rows


def test_parse_pasted_table_handles_tabs_and_commas():
    headers, rows = naqsha_service.parse_pasted_table("A\tB\tC\n1\t2\t3\n")
    assert headers == ["A", "B", "C"] and rows == [["1", "2", "3"]]
    headers, rows = naqsha_service.parse_pasted_table("A,B\n1,2\n")
    assert headers == ["A", "B"] and rows == [["1", "2"]]
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.parse_pasted_table("   ")


def test_suggest_column_mapping_recognizes_portal_headers_and_ignores_extras():
    land_mapping = naqsha_service.suggest_column_mapping(
        ["Serial", "Khewat No", "Khatoni No", "Murabba No", "Killa No",
         "Qism Arazi", "Raqba (Area)", "Remarks"],
        "land",
    )
    assert land_mapping["khewat_no"] == 1
    assert land_mapping["khatoni_no"] == 2
    assert land_mapping["square_no"] == 3
    assert land_mapping["killa_no"] == 4
    assert land_mapping["land_type"] == 5
    assert land_mapping["area"] == 6  # "Serial" and "Remarks" stay unmapped
    owner_mapping = naqsha_service.suggest_column_mapping(
        ["Name of Owner", "Qaum", "Hissa", "Raqba"], "owner",
    )
    assert owner_mapping["owner_name"] == 0
    assert owner_mapping["caste"] == 1
    assert owner_mapping["share"] == 2
    assert owner_mapping["area"] == 3


def test_parse_owner_name_relations():
    assert naqsha_service.parse_owner_name("Ali s/o Muhammad") == (
        "Ali", "s/o", "Muhammad",
    )
    assert naqsha_service.parse_owner_name("Ahmed d/o Fatima") == (
        "Ahmed", "d/o", "Fatima",
    )
    assert naqsha_service.parse_owner_name("Sara w/o Bilal") == (
        "Sara", "w/o", "Bilal",
    )
    assert naqsha_service.parse_owner_name("Imran widow of Kasim") == (
        "Imran", "widow of", "Kasim",
    )
    assert naqsha_service.parse_owner_name("Just A Name") == ("Just A Name", "", "")


def test_land_rows_normalize_areas_and_report_problems():
    rows = naqsha_service.build_land_rows(
        ["Khewat", "Area", "Square"],
        [["12", "3K 15M", "5"], ["12", "banana", "6"], ["", "1-0-0", "7"]],
        {"khewat_no": 0, "area": 1, "square_no": 2},
    )
    assert rows[0]["area_marla"] == 75  # 3 kanal (60) + 15 marla
    assert rows[0]["problem"] == ""
    assert rows[1]["problem"] != "" and rows[1]["area_marla"] is None
    assert "Khewat" in rows[2]["problem"]


def test_area_normalization_and_share_examples():
    from decimal import Decimal

    # 3 kanal 15 marla = 75 marla.
    assert naqsha_service.parse_area_marla("3K 15M") == 75
    assert naqsha_service.parse_area_marla("10-5-0") == 205
    assert naqsha_service.parse_area_marla("100f") == pytest.approx(
        Decimal("100") / Decimal("272")
    )
    # Owner 1 kanal (20 marla) of a 4 kanal (80 marla) khewat -> 20/80.
    share, num, den = naqsha_service.corrected_share_text(20, 80)
    assert (share, num, den) == ("20/80", 20, 80)
    # Fractional marlas keep the exact fraction for storage but display the
    # compact ratio in the selected unit (20.5 / 80 marla).
    share, num, den = naqsha_service.corrected_share_text(
        __import__("decimal").Decimal("20.5"), 80,
    )
    assert (share, num, den) == ("20.5/80", 41, 160)
    # Zero total yields no share.
    assert naqsha_service.corrected_share_text(20, 0) == ("", None, None)


def test_preview_totals_checkage_and_share_correction():
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)
    assert len(groups) == 1
    group = groups[0]
    assert group["khewat_no"] == "12"
    # 2-0-0 + 2-0-0 + 10k5m = 40 + 40 + 205 = 285 marla.
    assert group["land_total_marla"] == 285
    # 1-0-0 + 20m + 2-0-0 + 40m = 20 + 20 + 40 + 40 = 120 marla.
    assert group["owner_total_marla"] == 120
    assert group["checkage_status"] == "mismatch"
    assert "120/285" in group["checkage_ratio"]
    corrected = {row["owner_name"]: row["share_text_corrected"]
                 for row in group["owner_rows"]}
    assert corrected["Ali"] == "20/285"
    assert corrected["Ahmed"] == "20/285"
    assert corrected["Sara"] == "40/285"
    assert corrected["Imran"] == "40/285"


def test_preview_pairs_owner_rows_by_khewat_and_reports_unmatched():
    land_rows = _land_sample()
    # Two khewats in the land dataset so unmarked owner rows cannot be
    # attached without guessing.
    land_rows[2]["khewat_no"] = "13"
    owners = _owner_sample("12")
    # Unmatched owners (no khewat in a multi-khewat land dataset).
    stray = naqsha_service.build_owner_rows(
        ["Name", "Hissa", "Raqba"],
        [["Z s/o Y", "1/1", "1-0-0"]],
        {"owner_name": 0, "share": 1, "area": 2},
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, owners + stray)
    assert any(group["khewat_no"] == "(khewat not in the land dataset)"
               for group in groups)
    # Forced assignment: the UI's "unmatched owners belong to khewat" field.
    groups = naqsha_service.build_naqsha_preview(
        land_rows, owners + stray, unmatched_owner_khewat="12",
    )
    khewat_12 = next(group for group in groups if group["khewat_no"] == "12")
    assert any(row["owner_name"] == "Z" for row in khewat_12["owner_rows"])
    assert len(groups) == 2  # khewat 12 (owners) + khewat 13 (no owners)


def test_save_round_trip_delete_and_duplicate_skip(naqsha_database):
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)
    result = naqsha_service.save_naqsha_records(
        {
            "district": "Sheikhupura", "tehsil": "Safdarabad",
            "qanoongoi": "Q1", "mauza": "Anmba", "province": "Punjab",
            "khatoni_no": "101", "source_note": "portal copy",
        },
        groups,
    )
    assert result["records"] == 1
    assert result["land_rows_added"] == 3
    assert result["owner_rows_added"] == 4
    assert result["skipped"] == 0

    records = naqsha_service.list_naqsha_records(khewat_no="12", mauza="anmb")
    assert len(records) == 1
    record = records[0]
    assert record["district"] == "Sheikhupura"
    assert record["khatoni_no"] == "101"
    assert record["source_note"] == "portal copy"
    assert len(record["land_rows"]) == 3
    assert len(record["owner_rows"]) == 4
    owner = next(row for row in record["owner_rows"] if row["owner_name"] == "Ali")
    assert owner["relation"] == "s/o" and owner["parent_name"] == "Muhammad"
    assert owner["share_text_corrected"] == "20/285"
    assert owner["share_numerator"] == 20 and owner["share_denominator"] == 285

    # Re-saving the same import skips every identical row, never duplicates.
    again = naqsha_service.save_naqsha_records(
        {"mauza": "Anmba", "district": "Sheikhupura",
         "tehsil": "Safdarabad", "qanoongoi": "Q1", "khatoni_no": "101"},
        naqsha_service.build_naqsha_preview(_land_sample(), _owner_sample()),
    )
    assert again["records"] == 0
    assert again["land_rows_added"] == 0
    assert again["owner_rows_added"] == 0
    assert again["skipped"] == 7

    # A changed land row is added beside the stored ones.
    changed = _land_sample()
    changed[0]["killa_no"] = "99"
    third = naqsha_service.save_naqsha_records(
        {"mauza": "Anmba", "district": "Sheikhupura",
         "tehsil": "Safdarabad", "qanoongoi": "Q1"},
        naqsha_service.build_naqsha_preview(changed, []),
    )
    assert third["land_rows_added"] == 1
    record = naqsha_service.list_naqsha_records(khewat_no="12")[0]
    assert len(record["land_rows"]) == 4

    summary = naqsha_service.summarize_naqsha_record(record)
    assert summary["land_total_marla"] == 325  # 285 stored + the added 40
    assert summary["checkage_status"] == "mismatch"

    valuation_rows = naqsha_service.naqsha_land_rows_for_valuation(record)
    assert valuation_rows[0]["mauza"] == "Anmba"
    assert valuation_rows[0]["square_no"] in {"5"}
    assert all("owner" not in row for row in valuation_rows)

    assert naqsha_service.delete_naqsha_record(record["id"]) is True
    assert naqsha_service.list_naqsha_records(khewat_no="12") == []
    assert naqsha_service.delete_naqsha_record(record["id"]) is False


def test_save_and_delete_write_read_only_history(naqsha_database):
    context = {
        "district": "Sheikhupura", "tehsil": "Safdarabad",
        "qanoongoi": "Q1", "mauza": "History Mauza", "province": "Punjab",
        "khatoni_no": "101", "source_note": "portal copy",
    }
    naqsha_service.save_naqsha_records(
        context,
        naqsha_service.build_naqsha_preview(_land_sample(), _owner_sample()),
    )
    record = naqsha_service.list_naqsha_records(
        mauza="History Mauza"
    )[0]

    created = naqsha_service.list_naqsha_record_history(record["id"])
    assert [entry["action"] for entry in created] == ["created"]
    assert created[0]["record_id"] == record["id"]
    assert created[0]["district"] == "Sheikhupura"
    assert created[0]["khewat_no"] == "12"
    assert created[0]["land_rows"] == 3
    assert created[0]["owner_rows"] == 4
    assert created[0]["created_at"]
    assert created[0]["snapshot"]["khewat_no"] == "12"

    # Re-saving the same import appends an "updated" snapshot without
    # duplicating the khewat rows.
    naqsha_service.save_naqsha_records(
        context,
        naqsha_service.build_naqsha_preview(_land_sample(), _owner_sample()),
    )
    updated = naqsha_service.list_naqsha_record_history(record["id"])
    assert [entry["action"] for entry in updated] == ["updated", "created"]
    assert updated[0]["land_rows"] == 3
    assert updated[0]["owner_rows"] == 4

    # A changed row is captured in the next snapshot.
    changed = _land_sample()
    changed[0]["killa_no"] = "99"
    naqsha_service.save_naqsha_records(
        context, naqsha_service.build_naqsha_preview(changed, []),
    )
    updated = naqsha_service.list_naqsha_record_history(record["id"])
    assert [entry["action"] for entry in updated] == [
        "updated", "updated", "created",
    ]
    assert updated[0]["land_rows"] == 4

    assert naqsha_service.delete_naqsha_record(record["id"]) is True
    assert naqsha_service.list_naqsha_record_history(record["id"]) == []
    history = naqsha_service.list_naqsha_history()
    assert history[0]["action"] == "deleted"
    assert history[0]["record_id"] is None
    assert history[0]["khewat_no"] == "12"
    assert history[0]["land_rows"] == 4
    assert history[0]["snapshot"]["mauza"] == "History Mauza"
    # Every earlier snapshot survives the delete with a NULL record id.
    assert {entry["record_id"] for entry in history} == {None}


def test_save_requires_mauza_and_rejects_problem_rows(naqsha_database):
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.save_naqsha_records(
            {"mauza": "", "khewat_no": "12"}, [],
        )
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    owner_rows[1]["problem"] = "Cannot read the area 'oops'"
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.save_naqsha_records(
            {"mauza": "Anmba", "khewat_no": "12"}, groups,
        )


def test_context_suggestions_and_get_record(naqsha_database):
    land_rows = _land_sample()
    naqsha_service.save_naqsha_records(
        {"mauza": "Anmba", "district": "Sheikhupura",
         "tehsil": "Safdarabad", "qanoongoi": "Q1"}, 
        naqsha_service.build_naqsha_preview(land_rows, []),
    )
    suggestions = naqsha_service.list_naqsha_context_suggestions()
    assert suggestions["mauza"] == ["Anmba"]
    assert suggestions["district"] == ["Sheikhupura"]
    record = naqsha_service.get_naqsha_record(
        naqsha_service.list_naqsha_records()[0]["id"],
    )
    assert record["mauza"] == "Anmba"
    assert naqsha_service.get_naqsha_record(99999) is None


def test_suggest_sheet_index_uses_headers_and_sheet_names_advisory_only():
    sheets = [
        {"name": "Notes", "headers": ["Serial", "Remarks"], "rows": []},
        {"name": "Khasran", "headers": [
            "Khewat No", "Khatoni No", "Murabba", "Killa",
            "Qism Arazi", "Raqba",
        ], "rows": []},
        {"name": "Owners", "headers": [
            "Name of Owner", "Qaum", "Hissa", "Raqba",
        ], "rows": []},
    ]
    assert naqsha_service.suggest_sheet_index(sheets, "land") == 1
    assert naqsha_service.suggest_sheet_index(sheets, "owner") == 2
    assert naqsha_service.suggest_sheet_index([], "land") == 0
    # Equal scores keep the first worksheet; the caller still asks for
    # confirmation instead of silently loading it.
    tied = [
        {"name": "First", "headers": ["Serial"], "rows": []},
        {"name": "Second", "headers": ["Serial"], "rows": []},
    ]
    assert naqsha_service.suggest_sheet_index(tied, "land") == 0


def test_grid_mapping_round_trip_and_invalid_choices_report_warnings():
    mapping = naqsha_service.suggest_column_mapping(
        ["Name of Owner", "Qaum", "Hissa", "Raqba"], "owner",
    )
    column_fields = naqsha_service.mapping_to_column_fields(
        mapping, "owner", custom_fields=[]
    )
    assert column_fields == {
        0: "owner_name", 1: "caste", 2: "share", 3: "area",
    }
    restored, warnings = naqsha_service.column_fields_to_mapping(
        column_fields, "owner", custom_fields=[]
    )
    assert restored == mapping
    assert warnings == []

    cleaned, warnings = naqsha_service.column_fields_to_mapping(
        {
            -1: "khewat_no",
            0: "owner_name",
            1: "owner_name",
            2: "not_a_field",
            3: None,
        },
        "owner",
        custom_fields=[],
    )
    assert cleaned == {
        "khewat_no": None, "owner_name": 0, "caste": None,
        "share": None, "area": None,
    }
    assert len(warnings) == 3
    assert any("invalid column" in warning for warning in warnings)
    assert any("already assigned" in warning for warning in warnings)
    assert any("unknown field" in warning for warning in warnings)


def test_find_empty_columns_uses_data_cells_not_header_text():
    headers = ["Khewat No", "Remarks", "Blank header", "Area"]
    rows = [
        ["12", "", "", "2-0-0"],
        ["13", "   ", "", "1-0-0"],
    ]
    assert naqsha_service.find_empty_columns(headers, rows) == {1, 2}
    # Header text alone does not make a column usable; data does.
    assert naqsha_service.find_empty_columns(["Notes"], [[]]) == {0}
    assert naqsha_service.find_empty_columns(["Name"], [["Ali"]]) == set()
    assert naqsha_service.find_empty_columns(
        ["Khewat No"], [["12"], ["13", "", ""]]
    ) == {1, 2}


def test_mapping_conversion_ignores_empty_column_sentinel():
    mapping, warnings = naqsha_service.column_fields_to_mapping(
        {0: naqsha_service.EMPTY_COLUMN_KEY, 1: "owner_name"}, "owner",
        custom_fields=[],
    )
    assert mapping["owner_name"] == 1
    assert warnings == []


def test_manual_column_values_fill_missing_fields_and_row_overrides_win():
    headers, rows = naqsha_service.parse_pasted_table(
        "Square No\tKilla No\tRaqba\n"
        "5\t23\t2-0-0\n"
        "5\t24\t1-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    assert mapping["khewat_no"] is None and mapping["khatoni_no"] is None

    corrected = naqsha_service.apply_naqsha_corrections(
        headers, rows, mapping,
        dataset="land", custom_fields=[],
        manual_values={"khewat_no": "12", "khatoni_no": "101"},
        row_overrides={2: {"khatoni_no": "102"}, 3: {"khewat_no": "13"}},
        row_numbers=[2, 3],
    )

    assert corrected["warnings"] == []
    assert corrected["mapping"]["khewat_no"] == 3
    assert corrected["mapping"]["khatoni_no"] == 4
    assert corrected["headers"][3:] == ["Khewat No.", "Khatoni No."]
    assert corrected["rows"] == [
        ["5", "23", "2-0-0", "12", "102"],
        ["5", "24", "1-0-0", "13", "101"],
    ]
    built = naqsha_service.build_land_rows(
        corrected["headers"], corrected["rows"], corrected["mapping"]
    )
    assert [row["khewat_no"] for row in built] == ["12", "13"]
    assert [row["khatoni_no"] for row in built] == ["102", "101"]
    assert all(not row["problem"] for row in built)
    # Inputs are untouched so the corrections can be cleared/re-applied.
    assert rows == [["5", "23", "2-0-0"], ["5", "24", "1-0-0"]]


def test_manual_column_value_ignores_usable_column_but_row_edits_apply():
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n12\t2-0-0\n13\t1-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land",)

    corrected = naqsha_service.apply_naqsha_corrections(
        headers, rows, mapping,
        dataset="land", custom_fields=[],
        manual_values={"khewat_no": "99"},
        row_overrides={
            2: {"khewat_no": "98", "not_a_field": "x"},
            3: {"khewat_no": ""},
            99: {"khewat_no": "missing"},
        },
        row_numbers=[2, 3],
    )
    assert [row[0] for row in corrected["rows"]] == ["98", ""]
    assert corrected["virtual_columns"] == {}
    assert any("Row 99" in warning for warning in corrected["warnings"])
    assert any("unknown field" in warning for warning in corrected["warnings"])

    built = naqsha_service.build_land_rows(
        corrected["headers"], corrected["rows"], corrected["mapping"]
    )
    assert built[0]["khewat_no"] == "98"
    assert "Khewat No. is empty" in built[1]["problem"]


def test_manual_column_value_reuses_explicitly_ignored_column():
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n\t2-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")

    corrected = naqsha_service.apply_naqsha_corrections(
        headers, rows, mapping,
        dataset="land", custom_fields=[],
        manual_values={"khewat_no": "12"},
        empty_columns={0},
    )
    assert corrected["empty_columns"] == set()
    assert corrected["virtual_columns"] == {}
    assert corrected["rows"][0][0] == "12"


def test_manual_custom_field_values_are_saved_with_each_row(
    naqsha_database, custom_field_store,
):
    field = naqsha_service.add_custom_field("land", "Mutation No.")
    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\n12\t2-0-0\n13\t1-0-0\n"
    )
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    corrected = naqsha_service.apply_naqsha_corrections(
        headers, rows, mapping,
        dataset="land", custom_fields=naqsha_service.get_custom_fields("land"),
        manual_values={field["key"]: "M-17"},
        row_overrides={3: {field["key"]: "M-18"}},
        row_numbers=[2, 3],
    )
    built = naqsha_service.build_land_rows(
        corrected["headers"], corrected["rows"], corrected["mapping"]
    )
    assert [row["custom_values"][field["key"]] for row in built] == [
        "M-17", "M-18",
    ]

    groups = naqsha_service.build_naqsha_preview(built, [])
    context = {
        "district": "Sheikhupura", "tehsil": "Safdarabad",
        "qanoongoi": "Q1", "mauza": "Anmba", "province": "Punjab",
    }
    naqsha_service.save_naqsha_records(context, groups)
    first = naqsha_service.list_naqsha_records(khewat_no="12")[0]
    second = naqsha_service.list_naqsha_records(khewat_no="13")[0]
    assert first["land_rows"][0]["custom_values"][field["key"]] == "M-17"
    assert second["land_rows"][0]["custom_values"][field["key"]] == "M-18"


def test_custom_fields_are_validated_and_persisted(custom_field_store):
    land = naqsha_service.add_custom_field("land", "  Mutation   No. ")
    owner = naqsha_service.add_custom_field("owner", "Serial No")
    assert land["key"] == "custom_land_1"
    assert land["label"] == "Mutation No."
    assert owner["key"] == "custom_owner_1"
    assert naqsha_service.get_custom_fields("land") == [land]
    assert naqsha_service.get_custom_fields("owner") == [owner]

    with pytest.raises(naqsha_service.NaqshaError, match="already exists"):
        naqsha_service.add_custom_field("land", "khewat no.")
    with pytest.raises(naqsha_service.NaqshaError, match="already exists"):
        naqsha_service.add_custom_field("land", "mutation no.")
    with pytest.raises(naqsha_service.NaqshaError, match="Enter a name"):
        naqsha_service.add_custom_field("owner", "   ")

    assert naqsha_service.delete_custom_field("land", land["key"]) is True
    assert naqsha_service.delete_custom_field("land", land["key"]) is False
    assert naqsha_service.get_custom_fields("land") == []
    assert naqsha_service.get_custom_fields("owner") == [owner]


def test_custom_fields_extend_mapping_and_row_values(custom_field_store):
    field = naqsha_service.add_custom_field("land", "Mutation No.")
    assert field["key"] in naqsha_service.fields_for_dataset("land")
    assert naqsha_service.field_labels("land")[field["key"]] == "Mutation No."

    headers, rows = naqsha_service.parse_pasted_table(
        "Khewat No\tRaqba\tMutation No\n12\t2-0-0\tM-17\n"
    )
    mapping, warnings = naqsha_service.column_fields_to_mapping(
        {0: "khewat_no", 1: "area", 2: field["key"]}, "land",
    )
    assert warnings == []
    assert mapping[field["key"]] == 2
    built = naqsha_service.build_land_rows(headers, rows, mapping)
    assert built[0]["custom_values"] == {field["key"]: "M-17"}
    inverted = naqsha_service.mapping_to_column_fields(mapping, "land")
    assert inverted[2] == field["key"]


def test_custom_values_save_reload_and_duplicate_backfill(
    naqsha_database, custom_field_store,
):
    land_field = naqsha_service.add_custom_field("land", "Mutation No.")
    owner_field = naqsha_service.add_custom_field("owner", "Serial No")

    def rows_with_values(land_value: str, owner_value: str):
        land_headers, land_rows = naqsha_service.parse_pasted_table(
            f"Khewat No\tRaqba\tMutation No\n12\t2-0-0\t{land_value}\n"
        )
        land_mapping = naqsha_service.suggest_column_mapping(
            land_headers, "land",
        )
        land_mapping[land_field["key"]] = 2
        land = naqsha_service.build_land_rows(
            land_headers, land_rows, land_mapping,
        )
        owner_headers, owner_rows = naqsha_service.parse_pasted_table(
            f"Name of Owner\tRaqba\tSerial No\nAli\t1-0-0\t{owner_value}\n"
        )
        owner_mapping = naqsha_service.suggest_column_mapping(
            owner_headers, "owner",
        )
        owner_mapping[owner_field["key"]] = 2
        owners = naqsha_service.build_owner_rows(
            owner_headers, owner_rows, owner_mapping,
        )
        for row in owners:
            row["khewat_no"] = "12"
        return naqsha_service.build_naqsha_preview(land, owners)

    context = {
        "district": "Sheikhupura", "tehsil": "Safdarabad",
        "qanoongoi": "Q1", "mauza": "Anmba", "province": "Punjab",
    }
    first = naqsha_service.save_naqsha_records(
        context, rows_with_values("", ""),
    )
    assert first["land_rows_added"] == 1 and first["owner_rows_added"] == 1
    record = naqsha_service.list_naqsha_records(khewat_no="12")[0]
    assert record["land_rows"][0]["custom_values"] == {
        land_field["key"]: "",
    }

    # A duplicate row is still skipped, but a newly filled custom value is
    # backfilled instead of silently lost.
    second = naqsha_service.save_naqsha_records(
        context, rows_with_values("M-17", "S-4"),
    )
    assert second["skipped"] == 2
    record = naqsha_service.get_naqsha_record(record["id"])
    assert record["land_rows"][0]["custom_values"] == {
        land_field["key"]: "M-17",
    }
    assert record["owner_rows"][0]["custom_values"] == {
        owner_field["key"]: "S-4",
    }

    # A later conflicting value never overwrites the saved snapshot.
    naqsha_service.save_naqsha_records(
        context, rows_with_values("M-99", "S-99"),
    )
    record = naqsha_service.get_naqsha_record(record["id"])
    assert record["land_rows"][0]["custom_values"][land_field["key"]] == "M-17"
    assert record["owner_rows"][0]["custom_values"][owner_field["key"]] == "S-4"


def test_diagnose_preview_reports_missing_owner_mapping_and_row_errors():
    land_rows = _land_sample()
    land_rows[2]["khewat_no"] = "13"  # two khewats: owner khewat cannot be guessed
    owner_rows = naqsha_service.build_owner_rows(
        ["Owner", "Raqba"],
        [["Ali", "banana"], ["Sara", "1-0-0"]],
        {"owner_name": 0, "area": 1, "khewat_no": None},
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"owner_name": None, "area": None, "khewat_no": None},
    )
    messages = [issue["message"] for issue in issues]
    fixes = [issue["fix"] for issue in issues]

    assert any("Owner Name" in text and "no mapped column" in text
               for text in messages)
    assert any("Raqba" in text and "no mapped column" in text
               for text in messages)
    assert any("several khewats" in text for text in messages)
    assert any("Row 2" in text and "banana" in text for text in messages)
    assert any("full-table dialog" in text for text in fixes)
    assert any("Unmatched owners belong to Khewat No." in text
               for text in fixes)

    # Once the user supplies the fallback khewat, that guidance is no longer
    # repeated; any genuinely unpaired rows are still reported by the orphan
    # warning above.
    resolved = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"owner_name": None, "area": None, "khewat_no": None},
        unmatched_owner_khewat="12",
    )
    assert not any("several khewats" in issue["message"]
                   for issue in resolved)


def test_diagnose_preview_explains_checkage_mismatch():
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"khewat_no": None, "owner_name": 0, "caste": 1,
                       "share": 2, "area": 3},
    )
    messages = [issue["message"] for issue in issues]
    fixes = [issue["fix"] for issue in issues]

    assert any("does not match land total" in text for text in messages)
    assert any("full-table row editor" in text for text in fixes)
    assert not any("no mapped column" in text for text in messages)


def test_diagnose_preview_reports_blank_owner_rows():
    land_rows = _land_sample()
    owner_rows = naqsha_service.build_owner_rows(
        ["Name of Owner", "Raqba", "Notes"],
        [["", "", "kept"]],
        {"owner_name": 0, "area": 1, "khewat_no": None},
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"owner_name": 0, "area": 1, "khewat_no": None},
        owner_source_rows=[["", "", "kept"]],
    )

    blank_issue = next(issue for issue in issues
                       if "no mapped value reached Dataset B" in issue["message"])
    assert blank_issue["number"] == "NAQ-006"
    assert blank_issue["row_number"] == 2
    assert any("Open full table mapping — Owner Details" in issue["fix"]
               for issue in issues)


def test_diagnose_preview_accepts_corrected_mapping_without_false_warning():
    land_rows = _land_sample()
    # Simulate the row builder after a whole-column fill created virtual
    # columns for fields that had no source column on the loaded sheet.
    effective_mapping = {
        "owner_name": 0, "area": 1, "khewat_no": 2,
    }
    owner_rows = naqsha_service.build_owner_rows(
        ["Owner", "Raqba", "Khewat No."], [["Ali", "2-0-0", "12"]],
        effective_mapping,
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping=effective_mapping,
        owner_source_rows=[["Ali", "2-0-0", "12"]],
    )

    assert not any("no mapped column" in issue["message"] for issue in issues)
    assert not any("no mapped value reached Dataset B" in issue["message"]
                   for issue in issues)


def test_diagnose_preview_gives_each_issue_a_unique_number():
    land_rows = _land_sample()
    land_rows[2]["khewat_no"] = "13"
    owner_rows = naqsha_service.build_owner_rows(
        ["Owner", "Raqba"],
        [["Ali", "banana"], ["Sara", "1-0-0"]],
        {"owner_name": 0, "area": 1, "khewat_no": None},
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"owner_name": None, "area": None, "khewat_no": None},
    )
    numbers = [issue["number"] for issue in issues]

    assert numbers
    assert len(numbers) == len(set(numbers))
    assert all(number.startswith("NAQ-") for number in numbers)
    assert next(issue for issue in issues
                if "Owner Name" in issue["message"])["number"] == "NAQ-003"
    assert next(issue for issue in issues
                if "Raqba" in issue["message"])["number"] == "NAQ-004"
    row_issue = next(issue for issue in issues
                     if "banana" in issue["message"])
    assert row_issue["row_number"] == 2
    assert row_issue["number"] == "NAQ-008"


def test_naqsha_page_builds_against_installed_flet_api():
    """The page control tree builds (catches removed-Flet-API mistakes)."""
    import flet as ft
    from ui.pages import naqsha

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
            handler(*args).close()
            return None

    root = naqsha.build_naqsha_page(FakePage())
    assert isinstance(root, ft.Control)


def _area_row(khewat: str, row_number: int, marla: Decimal) -> dict:
    """Minimal normalized row for calculation/diagnostic tests."""
    return {
        "khewat_no": khewat,
        "row_number": row_number,
        "khatoni_no": "101",
        "square_no": "5",
        "killa_no": str(row_number),
        "land_type": "Nehri",
        "area_text": str(marla),
        "area_marla": marla,
        "custom_values": {},
        "problem": "",
    }


def test_total_units_and_exact_checkage_warning():
    assert naqsha_service.format_area_in_unit(Decimal("501"), "marla") == "501"
    assert naqsha_service.format_area_in_unit(
        Decimal("501"), "square_feet"
    ) == "136272"
    assert naqsha_service.format_area_in_unit(
        Decimal("501"), "kanal"
    ) == "25.05"
    assert naqsha_service.format_area_in_unit(
        Decimal("501"), "sarsahi"
    ) == "4509"

    land = [_area_row("959", 2, Decimal("500.996"))]
    owner = [{
        **_area_row("959", 2, Decimal("501.004")),
        "owner_name": "Ali",
        "owner_name_raw": "Ali s/o Muhammad",
        "relation": "s/o",
        "parent_name": "Muhammad",
        "caste": "Rajput",
        "share_text": "1/1",
    }]
    group = naqsha_service.summarize_khewat_group(land, owner)
    issues = naqsha_service.diagnose_naqsha_preview(
        land, owner, [group],
        owner_mapping={"owner_name": 0, "area": 1, "khewat_no": 0},
        owner_source_rows=[["Ali s/o Muhammad", "501m1.088f", "959"]],
    )
    checkage = next(
        issue for issue in issues if issue["number"] == "NAQ-009"
    )
    assert group["checkage_status"] == "mismatch"
    assert "500.996" in checkage["message"]
    assert "501.004" in checkage["message"]
    assert "Difference 0.008 marla" in checkage["message"]


def test_share_unit_converts_both_sides_without_changing_the_ratio():
    assert naqsha_service.corrected_share_text(
        20, 80, unit="square_feet"
    ) == ("5440/21760 sq ft", 5440, 21760)
    assert naqsha_service.corrected_share_text(
        20, 80, unit="sarsahi"
    ) == ("180/720 sarsahi", 180, 720)
    assert naqsha_service.corrected_share_text(
        20, 80, unit="kanal"
    ) == ("1/4 kanal", 1, 4)
    result = naqsha_service.calculate_corrected_share(
        owner_marla=Decimal("20.5"), land_total_marla=Decimal("80"),
        unit="square_feet",
    )
    assert result["share_numerator"] == 5576
    assert result["share_denominator"] == 21760
    assert result["share_numerator_display"] == "5576"
    assert result["share_denominator_display"] == "21760"
    assert result["share_text_corrected"] == "5576/21760 sq ft"
    assert result["share_calculation"]["numerator_value_marla"] == "20.5"


def test_share_sources_selected_rows_owner_total_and_manual_values():
    land_rows = _land_sample()
    owner_rows = _owner_sample()

    selected = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows,
        denominator_source="selected_land_rows",
        selected_land_rows={"12": {2, 3}},
    )[0]
    ali = next(row for row in selected["owner_rows"] if row["owner_name"] == "Ali")
    assert ali["share_text_corrected"] == "20/80"
    assert ali["share_calculation"]["denominator_value_marla"] == "80"
    assert len(ali["share_calculation"]["selected_land_rows"]) == 2

    owner_total = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows, denominator_source="owner_total",
    )[0]
    assert owner_total["owner_rows"][0]["share_text_corrected"] == "20/120"

    manual = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows,
        share_unit="square_feet",
        numerator_source="manual", denominator_source="manual",
        manual_numerator="100", manual_denominator="501",
    )[0]
    manual_ali = manual["owner_rows"][0]
    assert manual_ali["share_text_corrected"] == "100/501 sq ft"
    assert manual_ali["share_calculation"]["manual_numerator_text"] == "100"
    assert manual_ali["share_calculation"]["manual_denominator_text"] == "501"


def test_missing_selected_land_rows_reports_a_share_problem():
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    groups = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows, denominator_source="selected_land_rows",
    )
    assert groups[0]["owner_rows"][0]["share_text_corrected"] == ""
    assert "Select at least one land row" in (
        groups[0]["owner_rows"][0]["share_problem"]
    )
    issues = naqsha_service.diagnose_naqsha_preview(
        land_rows, owner_rows, groups,
        owner_mapping={"owner_name": 0, "area": 3, "khewat_no": None},
    )
    assert any(
        issue["number"].startswith("NAQ-013") for issue in issues
    )


def test_saved_owner_row_keeps_share_calculation_snapshot(naqsha_database):
    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(), share_unit="sarsahi",
    )
    result = naqsha_service.save_naqsha_records({
        "province": "Punjab", "district": "Lahore", "tehsil": "Lahore",
        "qanoongoi": "Lahore", "mauza": "Snapshot Mauza",
        "source_note": "synthetic test data",
    }, groups)
    assert result["owner_rows_added"] == 4
    records = naqsha_service.list_naqsha_records(mauza="Snapshot Mauza")
    owner = next(
        row for row in records[0]["owner_rows"] if row["owner_name"] == "Ali"
    )
    assert owner["share_text_corrected"] == "180/2565 sarsahi"
    snapshot = owner["share_calculation"]
    assert snapshot["unit"] == "sarsahi"
    assert snapshot["numerator_source"] == "owner_area"
    assert snapshot["denominator_source"] == "land_total"
    assert snapshot["numerator_value_marla"] == "20"
    assert snapshot["denominator_value_marla"] == "285"


def test_rounding_options_validate_methods_precision_and_columns():
    defaults = naqsha_service.normalize_rounding_options()
    assert defaults["scope"] == "display_checkage"
    assert defaults["precision_mode"] == "global"
    assert defaults["method"] == "none"
    assert defaults["decimals"] == 2
    assert set(defaults["columns"]) == set(naqsha_service.ROUNDING_COLUMNS)

    invalid = naqsha_service.normalize_rounding_options({
        "scope": "invented", "precision_mode": "other", "method": "up",
        "decimals": 99,
    })
    assert invalid["scope"] == "display_checkage"
    assert invalid["precision_mode"] == "global"
    assert invalid["method"] == "none"
    assert invalid["decimals"] == 6  # capped to a deliberate safe maximum

    per_column = naqsha_service.normalize_rounding_options({
        "scope": "stored_values", "precision_mode": "per_column",
        "method": "round", "decimals": 4,
        "columns": {
            "land_area": {"method": "floor", "decimals": 0},
            "owner_area": {"method": "ceiling", "decimals": 1},
            "totals": {"method": "none", "decimals": 4},
        },
    })
    assert naqsha_service.rounding_for_column(
        per_column, "land_area"
    ) == ("floor", 0)
    assert naqsha_service.rounding_for_column(
        per_column, "owner_area"
    ) == ("ceiling", 1)
    assert naqsha_service.rounding_for_column(
        per_column, "corrected_share"
    ) == ("round", 4)
    # Different Raqba methods give totals no single precision to inherit.
    assert naqsha_service.rounding_for_column(
        per_column, "totals"
    ) == ("none", 4)

    matching_raqba = naqsha_service.normalize_rounding_options({
        "scope": "display_checkage", "precision_mode": "per_column",
        "method": "none", "decimals": 2,
        "columns": {
            "land_area": {"method": "round", "decimals": 0},
            "owner_area": {"method": "round", "decimals": 0},
            "totals": {"method": "none", "decimals": 2},
        },
    })
    assert naqsha_service.rounding_for_column(
        matching_raqba, "totals"
    ) == ("round", 0)

    explicit_totals = naqsha_service.normalize_rounding_options({
        "precision_mode": "per_column", "method": "none", "decimals": 2,
        "columns": {
            "land_area": {"method": "round", "decimals": 0},
            "owner_area": {"method": "round", "decimals": 0},
            "totals": {"method": "ceiling", "decimals": 1},
        },
    })
    assert naqsha_service.rounding_for_column(
        explicit_totals, "totals"
    ) == ("ceiling", 1)

    fixed = naqsha_service.normalize_rounding_options({
        "precision_mode": "fixed_2", "method": "ceiling", "decimals": 5,
    })
    assert naqsha_service.rounding_for_column(
        fixed, "totals"
    ) == ("ceiling", 2)

    assert naqsha_service.round_decimal(
        Decimal("1.25"), "round", 1
    ) == Decimal("1.3")
    assert naqsha_service.round_decimal(
        Decimal("1.29"), "floor", 1
    ) == Decimal("1.2")
    assert naqsha_service.round_decimal(
        Decimal("1.21"), "ceiling", 1
    ) == Decimal("1.3")
    assert naqsha_service.round_decimal(
        Decimal("1.23456789"), "none", 0
    ) == Decimal("1.23456789")


def test_rounding_scope_controls_checkage_without_rewriting_source_values():
    exact_artifact = Decimal("501.0000000000000000000000001")
    land = [_area_row("959", 2, exact_artifact)]
    owner = [{
        **_area_row("959", 2, Decimal("501")),
        "owner_name": "Ali",
        "owner_name_raw": "Ali s/o Muhammad",
        "relation": "s/o",
        "parent_name": "Muhammad",
        "caste": "Rajput",
        "share_text": "1/1",
    }]
    rounded_checkage = naqsha_service.normalize_rounding_options({
        "scope": "display_checkage", "precision_mode": "global",
        "method": "round", "decimals": 0,
    })
    group = naqsha_service.summarize_khewat_group(
        land, owner, rounding=rounded_checkage,
    )
    assert group["land_total_marla"] == exact_artifact
    assert group["land_total_text"] == "501"
    assert group["owner_total_text"] == "501"
    assert group["checkage_status"] == "valid"
    issues = naqsha_service.diagnose_naqsha_preview(
        land, owner, [group], rounding=rounded_checkage,
    )
    assert not any(issue["number"] == "NAQ-009" for issue in issues)

    display_only = naqsha_service.normalize_rounding_options({
        "scope": "display_only", "precision_mode": "global",
        "method": "round", "decimals": 0,
    })
    display_group = naqsha_service.summarize_khewat_group(
        land, owner, rounding=display_only,
    )
    assert display_group["land_total_text"] == "501"
    assert display_group["checkage_status"] == "mismatch"
    assert display_group["land_total_compare_marla"] == exact_artifact
    display_issues = naqsha_service.diagnose_naqsha_preview(
        land, owner, [display_group], rounding=display_only,
    )
    checkage = next(
        issue for issue in display_issues if issue["number"] == "NAQ-009"
    )
    assert "Difference 0.0000000000000000000000001 marla" in checkage["message"]
    assert "Checkage always uses exact areas" in checkage["fix"]

    row = {"area_text": "500m270.912f", "area_marla": Decimal("500.996")}
    assert naqsha_service.format_row_area_in_unit(
        row, "marla", rounding=None, column="land_area",
    ) == "500m270.912f"
    assert naqsha_service.format_row_area_in_unit(
        row, "marla", rounding=rounded_checkage, column="land_area",
    ) == "501"


def test_per_column_raqba_rounding_clears_tiny_checkage_artifact():
    exact_artifact = Decimal("501.0000000000000000000000001")
    land = [_area_row("959", 2, Decimal("501"))]
    owner = [{
        **_area_row("959", 2, exact_artifact),
        "owner_name": "Ali",
        "owner_name_raw": "Ali s/o Muhammad",
        "relation": "s/o",
        "parent_name": "Muhammad",
        "caste": "Rajput",
        "share_text": "1/1",
    }]
    options = naqsha_service.normalize_rounding_options({
        "scope": "display_checkage", "precision_mode": "per_column",
        "method": "none", "decimals": 2,
        "columns": {
            "land_area": {"method": "round", "decimals": 0},
            "owner_area": {"method": "round", "decimals": 0},
            "corrected_share": {"method": "none", "decimals": 2},
            "totals": {"method": "none", "decimals": 2},
        },
    })
    group = naqsha_service.summarize_khewat_group(
        land, owner, rounding=options,
    )
    # The tiny source difference is preserved, but display/checkage inherit
    # the matching Raqba rounding even though the totals method is "none".
    assert group["owner_total_marla"] == exact_artifact
    assert group["land_total_text"] == "501"
    assert group["owner_total_text"] == "501"
    assert group["checkage_status"] == "valid"
    issues = naqsha_service.diagnose_naqsha_preview(
        land, owner, [group], rounding=options,
    )
    assert not any(issue["number"] == "NAQ-009" for issue in issues)

    # If the two Raqba columns use different precision, totals stay exact and
    # the warning still explains why.
    mismatched = naqsha_service.normalize_rounding_options({
        "scope": "display_checkage", "precision_mode": "per_column",
        "method": "none", "decimals": 2,
        "columns": {
            "land_area": {"method": "round", "decimals": 0},
            "owner_area": {"method": "round", "decimals": 2},
            "totals": {"method": "none", "decimals": 2},
        },
    })
    mismatch_group = naqsha_service.summarize_khewat_group(
        land, owner, rounding=mismatched,
    )
    assert mismatch_group["checkage_status"] == "mismatch"
    mismatch_issues = naqsha_service.diagnose_naqsha_preview(
        land, owner, [mismatch_group], rounding=mismatched,
    )
    checkage = next(
        issue for issue in mismatch_issues
        if issue["number"] == "NAQ-009"
    )
    assert "No rounding (exact)" in checkage["fix"]
    assert "round both Raqba columns the same way" in checkage["fix"]


def test_stored_values_scope_rounds_parsed_areas_and_saves_context(
    naqsha_database,
):
    options = naqsha_service.normalize_rounding_options({
        "scope": "stored_values", "precision_mode": "per_column",
        "method": "none", "decimals": 2,
        "columns": {
            "land_area": {"method": "round", "decimals": 0},
            "owner_area": {"method": "round", "decimals": 0},
            "corrected_share": {"method": "round", "decimals": 0},
            "totals": {"method": "round", "decimals": 0},
        },
    })
    exact_artifact = Decimal("501.0000000000000000000000001")
    land = [_area_row("959", 2, exact_artifact)]
    owner = [{
        **_area_row("959", 2, Decimal("501")),
        "owner_name": "Ali",
        "owner_name_raw": "Ali s/o Muhammad",
        "relation": "s/o",
        "parent_name": "Muhammad",
        "caste": "Rajput",
        "share_text": "1/1",
    }]
    groups = naqsha_service.build_naqsha_preview(
        land, owner, rounding=options,
    )
    assert groups[0]["land_rows"][0]["area_marla"] == Decimal("501")
    # The raw cell text is preserved; only the parsed numeric value is rounded.
    assert groups[0]["land_rows"][0]["area_text"] == str(exact_artifact)

    result = naqsha_service.save_naqsha_records(
        {
            "province": "Punjab", "district": "Lahore", "tehsil": "Lahore",
            "qanoongoi": "Q1", "mauza": "Rounded Mauza",
            "source_note": "synthetic rounding test",
        },
        groups,
    )
    assert result["records"] == 1
    record = naqsha_service.list_naqsha_records(mauza="Rounded Mauza")[0]
    assert record["rounding"]["scope"] == "stored_values"
    assert record["land_rows"][0]["area_marla"] == Decimal("501")
    assert record["land_rows"][0]["area_text"] == str(exact_artifact)
    summary = naqsha_service.summarize_naqsha_record(record)
    assert summary["land_total_text"] == "501"
    assert summary["checkage_status"] == "valid"

    # Saving without an explicit argument still stores the preview's context.
    assert groups[0]["rounding"]["precision_mode"] == "per_column"


def test_preview_defaults_validate_units_sources_and_flags():
    defaults = naqsha_service.normalize_naqsha_preview_defaults()
    assert defaults == naqsha_service.DEFAULT_NAQSHA_PREVIEW_DEFAULTS
    assert defaults["totals_unit"] == "marla"
    assert defaults["show_totals_unit"] is True
    assert defaults["apply_defaults_on_clear"] is True

    invalid = naqsha_service.normalize_naqsha_preview_defaults({
        "totals_unit": "acres",
        "share_unit": "square_feet",
        "numerator_source": "invented",
        "denominator_source": "owner_total",
        "show_totals_unit": "yes",
        "apply_defaults_on_clear": "0",
    })
    assert invalid["totals_unit"] == "marla"
    assert invalid["share_unit"] == "square_feet"
    assert invalid["numerator_source"] == "owner_area"
    assert invalid["denominator_source"] == "owner_total"
    assert invalid["show_totals_unit"] is True
    assert invalid["apply_defaults_on_clear"] is False

    coerced = naqsha_service.normalize_naqsha_preview_defaults({
        "totals_unit": "kanal",
        "share_unit": "sarsahi",
        "numerator_source": "manual",
        "denominator_source": "selected_land_rows",
        "show_totals_unit": True,
        "apply_defaults_on_clear": False,
    })
    assert coerced["totals_unit"] == "kanal"
    assert coerced["share_unit"] == "sarsahi"
    assert coerced["numerator_source"] == "manual"
    assert coerced["denominator_source"] == "selected_land_rows"


def test_preview_defaults_get_set_and_reset_round_trip(custom_field_store):
    saved = naqsha_service.set_naqsha_preview_defaults({
        "totals_unit": "square_feet",
        "share_unit": "kanal",
        "numerator_source": "owner_total",
        "denominator_source": "owner_total",
        "show_totals_unit": True,
        "apply_defaults_on_clear": False,
    })
    assert custom_field_store[
        naqsha_service.NAQSHA_PREVIEW_DEFAULTS_KEY
    ] == saved
    assert naqsha_service.get_naqsha_preview_defaults() == saved

    # Malformed stored values (for example after an older/hand-edited record)
    # fall back to safe choices instead of raising on page construction.
    custom_field_store[naqsha_service.NAQSHA_PREVIEW_DEFAULTS_KEY] = {
        "totals_unit": "acres", "show_totals_unit": "maybe",
    }
    repaired = naqsha_service.get_naqsha_preview_defaults()
    assert repaired["totals_unit"] == "marla"
    assert repaired["show_totals_unit"] is True

    reset = naqsha_service.reset_naqsha_preview_defaults()
    assert reset == naqsha_service.DEFAULT_NAQSHA_PREVIEW_DEFAULTS
    assert naqsha_service.get_naqsha_preview_defaults() == reset


def test_saved_record_without_rounding_context_remains_exact(naqsha_database):
    # The database stores four decimal places (the existing model precision),
    # so this test uses a value that survives that storage unchanged.
    stored_exact = Decimal("501.1234")
    groups = naqsha_service.build_naqsha_preview(
        [_area_row("959", 2, stored_exact)], [],
    )
    naqsha_service.save_naqsha_records(
        {"mauza": "Exact Mauza", "district": "Lahore"}, groups,
    )
    record = naqsha_service.list_naqsha_records(mauza="Exact Mauza")[0]
    assert record["rounding"] == {}
    assert record["land_rows"][0]["area_marla"] == stored_exact
    summary = naqsha_service.summarize_naqsha_record(record)
    assert summary["land_total_text"] == "501.1234"


def test_naqsha_layout_document_preserves_exact_values_order_and_custom_fields():
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    for row in land_rows:
        row["custom_values"] = {"mutation": "M-17"}
    for row in owner_rows:
        row["custom_values"] = {"cnic": "35202-0000000-1"}
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)

    document = naqsha_layout_service.build_naqsha_layout_document(
        groups,
        location={
            "district": "Lahore", "tehsil": "Model Town",
            "qanoongoi": "Q-1", "mauza": "Test Mauza",
        },
        source_note="Synthetic test source",
        totals_unit="marla",
        show_totals_unit=True,
        custom_fields={
            "land": [{"key": "mutation", "label": "Mutation No."}],
            "owner": [{"key": "cnic", "label": "CNIC"}],
        },
        layout="sheet",
    )

    assert document["layout"] == "sheet"
    assert document["location_text"] == (
        "Lahore · Model Town · Q-1 · Test Mauza"
    )
    group = document["groups"][0]
    assert group["khewat_no"] == "12"
    assert group["land_headers"][-1] == "Mutation No."
    assert [row[5] for row in group["land_rows"]] == [
        "2-0-0", "2-0-0", "10k5m",
    ]
    assert [row[-1] for row in group["land_rows"]] == ["M-17"] * 3
    assert group["owner_headers"][-1] == "CNIC"
    assert [row[0] for row in group["owner_rows"]] == [
        "Ali s/o Muhammad", "Ahmed d/o Fatima",
        "Sara w/o Bilal", "Imran widow of Kasim",
    ]
    assert [row[5] for row in group["owner_rows"]] == [
        "1-0-0", "20m", "2-0-0", "40m",
    ]
    assert [row[-1] for row in group["owner_rows"]] == [
        "35202-0000000-1",
    ] * 4
    assert group["land_total_text"]
    assert group["owner_total_text"]
    # The source row dicts are not rewritten by document construction.
    assert [row["area_text"] for row in groups[0]["land_rows"]] == [
        "2-0-0", "2-0-0", "10k5m",
    ]


def test_saved_record_layout_document_keeps_saved_custom_values(
    naqsha_database, custom_field_store,
):
    land_rows = _land_sample()
    owner_rows = _owner_sample()
    for row in land_rows:
        row["custom_values"] = {"custom_land_1": "M-99"}
    for row in owner_rows:
        row["custom_values"] = {"custom_owner_1": "35202-1111111-2"}
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)
    naqsha_service.save_naqsha_records(
        {"mauza": "Saved Mauza", "district": "Lahore"}, groups,
    )
    record = naqsha_service.list_naqsha_records(mauza="Saved Mauza")[0]

    document = naqsha_layout_service.build_naqsha_layout_document(
        [naqsha_service.summarize_naqsha_record(record)],
        location=record,
        source_note=record.get("source_note") or "",
        totals_unit="marla",
        show_totals_unit=True,
        rounding=record.get("rounding") or None,
        custom_fields={
            "land": [{"key": "custom_land_1", "label": "Mutation No."}],
            "owner": [{"key": "custom_owner_1", "label": "CNIC"}],
        },
        layout="detailed",
    )

    assert document["layout"] == "detailed"
    assert document["location_text"].startswith("Lahore")
    assert document["groups"][0]["land_rows"][0][-1] == "M-99"
    assert document["groups"][0]["owner_rows"][0][-1] == "35202-1111111-2"
    assert [row[5] for row in document["groups"][0]["land_rows"]] == [
        "2-0-0", "2-0-0", "10k5m",
    ]


def test_naqsha_pdf_builds_printable_bytes_and_safe_filename():
    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(),
    )
    document = naqsha_layout_service.build_naqsha_layout_document(
        groups,
        location={"mauza": "Test Mauza"},
        layout="sheet",
    )

    payload = naqsha_layout_service.build_naqsha_pdf(document)

    assert payload.startswith(b"%PDF")
    assert payload.rstrip().endswith(b"%%EOF")
    assert len(payload) > 1000
    filename = naqsha_layout_service.naqsha_pdf_filename(document)
    assert filename.startswith("naqsha_Test_Mauza_12_")
    assert filename.endswith(".pdf")


def test_naqsha_layout_normalization_and_print_error(monkeypatch):
    assert naqsha_layout_service.normalize_naqsha_layout("sheet") == "sheet"
    assert naqsha_layout_service.normalize_naqsha_layout("unknown") == (
        naqsha_layout_service.DEFAULT_NAQSHA_LAYOUT
    )

    def fail(*_args, **_kwargs):
        raise naqsha_layout_service.ValuationReportError("printer unavailable")

    monkeypatch.setattr(naqsha_layout_service, "print_pdf", fail)
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_layout_service.print_naqsha_pdf(b"%PDF", "test")


def test_saved_share_snapshot_keeps_its_unit_when_settings_change(
    naqsha_database, custom_field_store,
):
    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(), share_unit="square_feet",
    )
    naqsha_service.save_naqsha_records(
        {"mauza": "Share Mauza", "district": "Lahore"}, groups,
    )
    record = naqsha_service.list_naqsha_records(mauza="Share Mauza")[0]
    saved_owner = record["owner_rows"][0]
    assert saved_owner["share_calculation"]["unit"] == "square_feet"
    assert saved_owner["share_text_corrected"].endswith("sq ft")

    # A later Settings change must not rewrite the saved corrected share.
    naqsha_service.set_naqsha_preview_defaults({
        "share_unit": "marla",
        "numerator_source": "owner_total",
        "denominator_source": "owner_total",
    })
    summary = naqsha_service.summarize_naqsha_record(record)
    summary_owner = summary["owner_rows"][0]
    assert summary_owner["share_calculation"]["unit"] == "square_feet"
    assert summary_owner["share_text_corrected"] == (
        saved_owner["share_text_corrected"]
    )
    assert summary_owner["share_numerator_display"]
    assert summary_owner["share_denominator_display"]


def test_saved_row_without_share_snapshot_uses_current_settings(
    naqsha_database, custom_field_store,
):
    from core.models import NaqshaOwnerRow

    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(),
    )
    naqsha_service.save_naqsha_records(
        {"mauza": "Legacy Share Mauza", "district": "Lahore"}, groups,
    )
    record = naqsha_service.list_naqsha_records(
        mauza="Legacy Share Mauza"
    )[0]
    with naqsha_service.SessionLocal.begin() as session:
        row = session.scalars(select(NaqshaOwnerRow)).first()
        row.share_calculation_json = "{}"
        row.share_text_corrected = ""
    legacy = naqsha_service.get_naqsha_record(record["id"])

    naqsha_service.set_naqsha_preview_defaults({
        "share_unit": "square_feet",
        "numerator_source": "owner_area",
        "denominator_source": "land_total",
    })
    summary = naqsha_service.summarize_naqsha_record(legacy)
    assert summary["owner_rows"][0]["share_calculation"]["unit"] == (
        "square_feet"
    )
    assert summary["owner_rows"][0]["share_text_corrected"].endswith("sq ft")


def test_naqsha_header_rows_parse_format_and_reject_invalid_layouts():
    text = (
        "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
        "Square | Killa | Qism | Area"
    )
    rows = naqsha_service.parse_naqsha_header_rows(text)
    assert rows[0][0] == {"text": "Khewat", "colspan": 1, "rowspan": 2}
    assert rows[0][2] == {
        "text": "Land details", "colspan": 4, "rowspan": 1,
    }
    assert [cell["text"] for cell in rows[1]] == [
        "Square", "Killa", "Qism", "Area",
    ]
    assert naqsha_service.parse_naqsha_header_rows(
        naqsha_service.format_naqsha_header_rows(rows)
    ) == rows

    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.parse_naqsha_header_rows("A ~* | B")
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_service.parse_naqsha_header_rows("A ~* | B ~*")


def test_expand_naqsha_header_rows_fills_labels_and_rejects_overflow():
    auto = ["Khewat", "Khatoni", "Square", "Killa", "Qism", "Area"]
    rows = naqsha_service.parse_naqsha_header_rows(
        "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
        "Square | Killa | Qism | Area"
    )
    grid = naqsha_service.expand_naqsha_header_rows(rows, auto)
    assert grid is not None
    assert len(grid) == 2 and len(grid[0]) == 6
    assert grid[1][0] is None and grid[1][1] is None
    assert grid[1][2]["text"] == "Square"
    assert grid[1][5]["text"] == "Area"

    # Columns the template does not cover receive their normal label.
    partial = naqsha_service.expand_naqsha_header_rows(
        naqsha_service.parse_naqsha_header_rows("A ~2"), auto,
    )
    assert partial[0][0]["text"] == "A"
    assert partial[0][1] is None
    assert [partial[0][index]["text"] for index in range(2, 6)] == [
        "Square", "Killa", "Qism", "Area",
    ]
    assert naqsha_service.expand_naqsha_header_rows(
        naqsha_service.parse_naqsha_header_rows("Too wide ~7"), auto,
    ) is None


def test_header_template_store_reset_and_malformed_fallback(custom_field_store):
    saved = naqsha_service.set_naqsha_header_templates({
        "land": "Khewat ^2 | Land details ~4\n"
                 "Square | Killa | Qism | Area",
        "owner": [["Owner", "Hissa"]],
    })
    assert saved["land"][0][0]["rowspan"] == 2
    assert saved["land"][0][1]["colspan"] == 4
    assert saved["owner"][0][1]["text"] == "Hissa"
    assert naqsha_service.get_naqsha_header_templates() == saved

    custom_field_store[naqsha_service.NAQSHA_HEADER_TEMPLATES_KEY] = {
        "land": "A ~* | B",  # malformed: '~*' must be last
    }
    repaired = naqsha_service.get_naqsha_header_templates()
    assert repaired == {"land": [], "owner": []}

    assert naqsha_service.reset_naqsha_header_templates() == {
        "land": [], "owner": [],
    }


def test_layout_document_compiles_headers_placeholders_and_direction():
    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(),
    )
    document = naqsha_layout_service.build_naqsha_layout_document(
        groups,
        location={
            "district": "Lahore", "tehsil": "Model Town",
            "qanoongoi": "Q-1", "mauza": "Header Mauza",
        },
        direction="rtl",
        header_templates={
            "land": naqsha_service.parse_naqsha_header_rows(
                "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
                "Square | Killa | Qism | Area"
            ),
            "owner": naqsha_service.parse_naqsha_header_rows(
                "Owner ^2 | Hissa ^2 | {mauza} / Khewat {khewat_no} ~5\n"
                "Name | Relation | Parent | Qaum | Raqba"
            ),
        },
    )
    assert document["direction"] == "rtl"
    assert naqsha_layout_service.normalize_naqsha_direction("unknown") == "ltr"
    group = document["groups"][0]
    assert group["land_header_rows"][0][2]["text"] == "Land details"
    assert group["land_header_rows"][1][0] is None
    assert group["owner_header_rows"][0][2]["text"] == (
        "Header Mauza / Khewat 12"
    )
    assert group["land_header_warnings"] == []

    unknown = naqsha_layout_service.build_naqsha_layout_document(
        groups,
        header_templates={
            "land": naqsha_service.parse_naqsha_header_rows(
                "{not_a_field}"
            ),
            "owner": [],
        },
    )
    assert unknown["groups"][0]["land_header_rows"][0][0]["text"] == (
        "{not_a_field}"
    )
    assert any(
        "not_a_field" in warning
        for warning in unknown["groups"][0]["land_header_warnings"]
    )


def test_pdf_renders_merged_headers_and_rtl_without_error():
    groups = naqsha_service.build_naqsha_preview(
        _land_sample(), _owner_sample(),
    )
    document = naqsha_layout_service.build_naqsha_layout_document(
        groups,
        location={"mauza": "PDF Header Mauza"},
        layout="sheet",
        direction="rtl",
        header_templates={
            "land": naqsha_service.parse_naqsha_header_rows(
                "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
                "Square | Killa | Qism | Area"
            ),
            "owner": [],
        },
    )
    payload = naqsha_layout_service.build_naqsha_pdf(document)
    assert payload.startswith(b"%PDF")
    assert payload.rstrip().endswith(b"%%EOF")
