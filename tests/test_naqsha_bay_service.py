"""Naqsha Bay calculations, custom columns, and snapshots (NAQ-9A)."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.models import (
    NaqshaBayPossession,
    NaqshaLandRow,
    NaqshaOwnerRow,
    NaqshaRecord,
)
from services import (
    naqsha_bay_service as bay,
    naqsha_service,
    settings_service,
)


@pytest.fixture
def naqsha_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'bay.sqlite3').as_posix()}"
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    isolated = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    for module in (naqsha_service, bay, settings_service):
        monkeypatch.setattr(module, "SessionLocal", isolated)
    try:
        yield engine
    finally:
        engine.dispose()


def _create_record(session):
    record = NaqshaRecord(
        province="Punjab",
        district="Lahore",
        tehsil="Model Town",
        qanoongoi="Qanoongoi 1",
        mauza="Test Mauza",
        khewat_no="12",
        khatoni_no="101",
        source_note="test",
    )
    session.add(record)
    session.flush()
    session.add(NaqshaLandRow(
        record_id=record.id,
        khewat_no="12",
        khatoni_no="101",
        square_no="5",
        killa_no="1",
        land_type="Nehri",
        area_text="8-0-0",
        area_marla=Decimal("160"),
    ))
    first = NaqshaOwnerRow(
        record_id=record.id,
        owner_name="Ali",
        relation="s/o",
        parent_name="Muhammad",
        caste="Rajput",
        share_text="1/2",
        area_text="4-0-0",
        area_marla=Decimal("80"),
        share_text_corrected="1/2",
    )
    second = NaqshaOwnerRow(
        record_id=record.id,
        owner_name="Ahmed",
        relation="s/o",
        parent_name="Bilal",
        caste="Jat",
        share_text="1/2",
        area_text="4-0-0",
        area_marla=Decimal("80"),
        share_text_corrected="1/2",
    )
    session.add_all([first, second])
    session.flush()
    ids = (record.id, first.id, second.id)
    session.commit()
    return ids


def test_bay_settings_defaults_and_updates(naqsha_database):
    defaults = bay.get_bay_settings()
    assert defaults["show_negative_sign"] is False
    assert defaults["heading_language"] == "urdu"
    assert defaults["area_format"] == "kmf"
    # v0.2.84 Stage A: direction defaults to LTR; export mode plumbing exists.
    assert defaults["pdf_direction"] == "ltr"
    assert defaults["pdf_export_mode"] == "legacy"
    assert defaults["headings"]["owner_name"]["ur"] == "مالک کا نام"

    updated = bay.set_bay_settings({
        "show_negative_sign": True,
        "heading_language": "both",
        "area_format": "marla",
        "headings": {"owner_name": {"en": "Name", "ur": "نام"}},
    })
    assert updated["show_negative_sign"] is True
    assert updated["heading_language"] == "both"
    assert updated["area_format"] == "marla"
    assert updated["headings"]["owner_name"] == {"en": "Name", "ur": "نام"}
    # Unspecified headings keep their defaults.
    assert updated["headings"]["kami"]["en"] == "Kami (less)"
    # An unknown area format falls back to the safe default.
    assert bay.set_bay_settings({"area_format": "unknown"})["area_format"] == "kmf"

    reset = bay.reset_bay_settings()
    assert reset["show_negative_sign"] is False
    assert reset["area_format"] == "kmf"
    assert reset["headings"]["owner_name"]["en"] == "Owner name"


def test_bay_status_settings_and_previous_status(naqsha_database):
    defaults = bay.get_bay_settings()
    assert defaults["show_previous_status"] is True
    assert defaults["export_area_format"] == "kmf"
    assert defaults["headings"]["previous_status"]["en"] == "Previous status"
    assert defaults["headings"]["current_status"]["en"] == "Current status"
    # v0.2.69: arrangeable status sections.
    assert defaults["status_layout"] == "row"
    assert defaults["status_order"] == ["C", "D", "A", "B"]
    assert defaults["status_positions"]["C"] == [0, 0]
    assert defaults["show_current_land"] is False
    # v0.2.70: PDF page setup defaults keep the old landscape A4 output.
    assert defaults["pdf_orientation"] == "landscape"
    assert defaults["pdf_page_size"] == "A4"
    assert defaults["pdf_custom_width_mm"] == "210"
    assert defaults["pdf_custom_height_mm"] == "297"

    updated = bay.set_bay_settings({
        "show_previous_status": False,
        "export_area_format": "marla",
        "headings": {
            "previous_status": {"en": "Old record", "ur": "پرانا ریکارڈ"},
            "current_status": {"en": "New record", "ur": "نیا ریکارڈ"},
        },
    })
    assert updated["show_previous_status"] is False
    assert updated["export_area_format"] == "marla"
    assert updated["headings"]["previous_status"] == {
        "en": "Old record", "ur": "پرانا ریکارڈ",
    }
    # An unknown export unit falls back to the standard K-M-F.
    fallback = bay.set_bay_settings({"export_area_format": "unknown"})
    assert fallback["export_area_format"] == "kmf"

    arranged = bay.set_bay_settings({
        "status_layout": "free",
        "status_order": "A, B, A, Z, C, D",
        "status_positions": {"A": [2, 3], "B": {"x": 1, "y": 0}},
        "show_current_land": True,
    })
    assert arranged["status_layout"] == "free"
    assert arranged["status_order"] == ["A", "B", "C", "D"]
    assert arranged["status_positions"]["A"] == [2, 3]
    assert arranged["status_positions"]["B"] == [1, 0]
    assert arranged["status_positions"]["C"] == [0, 0]
    assert arranged["show_current_land"] is True
    assert bay.set_bay_settings(
        {"status_layout": "diagonal"}
    )["status_layout"] == "row"

    board = bay.set_bay_settings({
        "status_layout": "board",
        "status_rows": [["A", "B"], ["C", "D"]],
    })
    assert board["status_layout"] == "board"
    assert board["status_rows"] == [["A", "B"], ["C", "D"]]
    assert board["status_order"] == ["A", "B", "C", "D"]

    page_setup = bay.set_bay_settings({
        "pdf_orientation": "portrait",
        "pdf_page_size": "letter",
        "pdf_custom_width_mm": "300",
        "pdf_custom_height_mm": "200.5",
    })
    assert page_setup["pdf_orientation"] == "portrait"
    assert page_setup["pdf_page_size"] == "LETTER"
    assert page_setup["pdf_custom_width_mm"] == "300"
    assert page_setup["pdf_custom_height_mm"] == "200.5"
    fallback_setup = bay.set_bay_settings({
        "pdf_orientation": "diagonal",
        "pdf_page_size": "poster",
        "pdf_custom_width_mm": "49",
        "pdf_custom_height_mm": "5000",
    })
    assert fallback_setup["pdf_orientation"] == "landscape"
    assert fallback_setup["pdf_page_size"] == "A4"
    assert fallback_setup["pdf_custom_width_mm"] == "210"
    assert fallback_setup["pdf_custom_height_mm"] == "297"


def test_bay_document_contains_read_only_previous_status(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, _first_id, _second_id = _create_record(session)

    settings = bay.set_bay_settings({"heading_language": "english"})
    document = bay.build_bay_document(
        naqsha_service.get_naqsha_record(record_id),
        settings=settings,
    )
    previous = document["previous_status"]
    assert [owner["owner_name"] for owner in previous["owners"]] == [
        "Ali", "Ahmed",
    ]
    assert previous["owners"][0]["share_text"] == "1/2"
    assert previous["owners"][0]["area_marla"] == "80"
    assert previous["land"][0]["killa_no"] == "1"
    assert previous["land"][0]["area_marla"] == "160"
    assert previous["owner_total_marla"] == "160"
    assert previous["land_total_marla"] == "160"
    # The saved Alif rows are independent of the Bay possession rows.
    assert document["rows"][0]["possession_marla"] is None
    # Status headings and export unit travel with the document.
    assert document["headings"]["previous_status"] == "Previous status"
    assert document["headings"]["current_status"] == "Current status"
    assert document["settings"]["export_area_format"] == "kmf"


def test_bay_area_entry_text_is_unit_aware(naqsha_database):
    assert bay.area_entry_text(Decimal("80"), "kmf") == "4-0-0"
    assert bay.area_entry_text(Decimal("80"), "marla") == "80m"
    assert bay.area_entry_text(Decimal("80"), "square_feet") == "21760f"
    assert bay.area_entry_text(Decimal("80"), "sarsahi") == "21760f"
    assert bay.area_entry_text(Decimal("80"), "kanal") == "4k"
    # The default keeps the previous behaviour.
    assert bay.area_entry_text(Decimal("80")) == "4-0-0"
    # An explicit K-M-F choice always shows K-M-F, even for a value that is
    # not a whole number of square feet.
    assert bay.area_entry_text(Decimal("25.4338"), "kmf") == "1-5-118"
    assert bay.area_entry_text(
        Decimal("25.4338"), "marla"
    ) == "25.4338m"


def test_bay_area_entry_text_round_trips_exactly(naqsha_database):
    assert bay.area_entry_text(Decimal("80")) == "4-0-0"
    assert bay.area_entry_text(Decimal("0")) == "0-0-0"
    assert bay.area_entry_text(None) == ""

    fractional = bay.area_entry_text(Decimal("25.4338"))
    assert fractional == "25.4338m"
    assert naqsha_service.parse_area_marla(fractional) == Decimal("25.4338")
    assert naqsha_service.parse_area_marla("4-0-0") == Decimal("80")

    assert bay.possession_equals_ownership(
        {"possession_marla": Decimal("80")}, {"area_marla": Decimal("80")}
    ) is True
    assert bay.possession_equals_ownership(
        {"possession_marla": Decimal("79")}, {"area_marla": Decimal("80")}
    ) is False
    assert bay.possession_equals_ownership(
        {}, {"area_marla": Decimal("80")}
    ) is False


def test_bay_possession_marks_kami_beshi_and_missing(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, first_id, second_id = _create_record(session)

    bay.save_bay_possessions(record_id, {
        first_id: {"possession_text": "3-0-0"},
        second_id: {"possession_text": "5-0-0"},
    })
    document = bay.build_bay_document(
        naqsha_service.get_naqsha_record(record_id)
    )
    first, second = document["rows"]

    assert first["ownership_marla"] == "80"
    assert first["possession_marla"] == "60"
    assert first["difference_marla"] == "-20"
    assert first["kami_marla"] == "20"
    assert first["beshi_marla"] == "0"
    assert first["status"] == "kami"
    # Default display format is Kanal-Marla-Feet.
    assert first["ownership_text"] == "4-0-0"
    assert first["possession_text"] == "3-0-0"
    assert first["difference_text"] == "-1-0-0"
    assert first["kami_text"] == "1-0-0"
    assert first["beshi_text"] == "0-0-0"

    assert second["difference_marla"] == "20"
    assert second["kami_marla"] == "0"
    assert second["beshi_marla"] == "20"
    assert second["status"] == "beshi"
    assert second["difference_text"] == "1-0-0"
    assert second["kami_text"] == "0-0-0"
    assert second["beshi_text"] == "1-0-0"

    totals = document["totals"]
    assert totals["ownership_total_marla"] == "160"
    assert totals["possession_total_marla"] == "160"
    assert totals["kami_total_marla"] == "20"
    assert totals["beshi_total_marla"] == "20"
    assert totals["checkage_status"] == "valid"
    assert totals["ownership_total_text"] == "8-0-0"
    assert totals["possession_total_text"] == "8-0-0"
    assert totals["kami_total_text"] == "1-0-0"
    assert totals["beshi_total_text"] == "1-0-0"
    assert totals["checkage_difference_text"] == "0-0-0"

    # A missing possession is reported rather than silently treated as zero.
    bay.save_bay_possessions(record_id, {first_id: {"possession_text": ""}})
    document = bay.build_bay_document(
        naqsha_service.get_naqsha_record(record_id)
    )
    assert document["rows"][0]["status"] == "missing"
    assert any(
        "Possession area is not entered" in warning
        for warning in document["warnings"]
    )


def test_bay_possession_rejects_unknown_owner_and_bad_area(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, _first_id, _second_id = _create_record(session)

    with pytest.raises(bay.NaqshaBayError):
        bay.save_bay_possessions(record_id, {999: {"possession_text": "1-0-0"}})
    with pytest.raises(bay.NaqshaBayError):
        bay.save_bay_possessions(
            record_id, {1: {"possession_text": "not-an-area"}}
        )


def test_bay_custom_columns_validate_and_calculate(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, first_id, _second_id = _create_record(session)

    double_difference = bay.add_bay_custom_column({
        "label_en": "Double difference",
        "source": "formula",
        "formula": "{difference_marla} * 2",
    })
    assert double_difference["column_key"] == "double_difference"

    manual = bay.add_bay_custom_column({
        "label_en": "Extra possession",
        "source": "manual",
        "include_in_checkage": True,
        "checkage_side": "possession",
    })

    bay.save_bay_possessions(record_id, {
        first_id: {
            "possession_text": "3-0-0",
            "custom_values": {manual["column_key"]: "10"},
        },
    })
    document = bay.build_bay_document(
        naqsha_service.get_naqsha_record(record_id)
    )
    first = document["rows"][0]
    assert first["custom_values"]["double_difference"] == "-40"
    assert first["custom_values"]["extra_possession"] == "10"
    assert document["totals"]["effective_possession_marla"] == "70"
    assert document["totals"]["checkage_status"] == "mismatch"

    with pytest.raises(bay.NaqshaBayError):
        bay.add_bay_custom_column({
            "label_en": "Bad formula",
            "source": "formula",
            "formula": "{not_a_field} * 2",
        })
    with pytest.raises(bay.NaqshaBayError):
        bay.add_bay_custom_column({
            "label_en": "Bad source",
            "source": "not_a_source",
        })

    updated = bay.update_bay_custom_column(
        double_difference["id"],
        {"label_en": "Difference x3", "formula": "{difference_marla} * 3"},
    )
    assert updated["label_en"] == "Difference x3"
    assert updated["formula"] == "{difference_marla} * 3"

    reordered = bay.reorder_bay_custom_columns(
        [manual["column_key"], double_difference["column_key"]]
    )
    assert [item["column_key"] for item in reordered] == [
        manual["column_key"], double_difference["column_key"],
    ]
    assert bay.delete_bay_custom_column(double_difference["id"]) is True
    assert bay.delete_bay_custom_column(double_difference["id"]) is False


def test_bay_snapshot_stays_frozen_until_refresh(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, first_id, second_id = _create_record(session)

    bay.save_bay_possessions(record_id, {
        first_id: {"possession_text": "3-0-0"},
        second_id: {"possession_text": "5-0-0"},
    })
    snapshot = bay.create_or_refresh_bay_snapshot(record_id)
    assert snapshot["document"]["rows"][0]["kami_marla"] == "20"

    # Editing possession does not rewrite the frozen snapshot.
    bay.save_bay_possessions(record_id, {first_id: {"possession_text": "4-0-0"}})
    unchanged = bay.get_bay_snapshot(record_id)
    assert unchanged["document"]["rows"][0]["kami_marla"] == "20"

    refreshed = bay.create_or_refresh_bay_snapshot(record_id)
    assert refreshed["document"]["rows"][0]["kami_marla"] == "0"
    assert refreshed["document"]["rows"][0]["status"] == "barabar"

    assert bay.delete_bay_snapshot(record_id) is True
    assert bay.get_bay_snapshot(record_id) is None
    assert bay.delete_bay_snapshot(record_id) is False


def test_bay_possession_rows_cascade_when_owner_rows_are_removed(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, first_id, second_id = _create_record(session)

    bay.save_bay_possessions(record_id, {
        first_id: {"possession_text": "3-0-0"},
        second_id: {"possession_text": "5-0-0"},
    })
    with sessionmaker(bind=naqsha_database)() as session:
        owner_row = session.get(NaqshaOwnerRow, first_id)
        session.delete(owner_row)
        session.commit()
        remaining = session.scalars(select(NaqshaBayPossession)).all()
        assert [row.owner_row_id for row in remaining] == [second_id]
