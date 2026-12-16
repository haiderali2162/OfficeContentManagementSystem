"""Naqsha Jeem Wanda plans, validation, and snapshots (NAQ-9A)."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.models import NaqshaLandRow, NaqshaOwnerRow, NaqshaRecord
from services import (
    naqsha_jeem_service as jeem,
    naqsha_service,
    settings_service,
)


@pytest.fixture
def naqsha_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'jeem.sqlite3').as_posix()}"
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
    for module in (naqsha_service, jeem, settings_service):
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
    land = NaqshaLandRow(
        record_id=record.id,
        khewat_no="12",
        khatoni_no="101",
        square_no="5",
        killa_no="1",
        land_type="Nehri",
        area_text="8-0-0",
        area_marla=Decimal("160"),
    )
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
    session.add_all([land, first, second])
    session.flush()
    ids = (record.id, land.id, first.id, second.id)
    session.commit()
    return ids


def _valid_plan(land_id, first_id, second_id):
    return {
        "note": "first plan",
        "wandas": [
            {
                "wanda_no": "1",
                "name": "Wanda one",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "4-0-0"},
                ],
                "land_parts": [
                    {
                        "land_row_id": land_id,
                        "part_label": "1/1",
                        "area_text": "4-0-0",
                    },
                ],
            },
            {
                "wanda_no": "2",
                "name": "Wanda two",
                "owners": [
                    {"owner_row_id": second_id, "ownership_text": "4-0-0"},
                ],
                "land_parts": [
                    {
                        "land_row_id": land_id,
                        "part_label": "1/2",
                        "area_text": "4-0-0",
                    },
                ],
            },
        ],
    }


def test_jeem_settings_defaults_and_updates(naqsha_database):
    defaults = jeem.get_jeem_settings()
    assert defaults["allow_multi_wanda_owners"] is True
    assert defaults["enforce_ownership_limit"] is True
    assert defaults["heading_language"] == "urdu"
    assert defaults["headings"]["wanda_no"]["ur"] == "وندہ نمبر"

    updated = jeem.set_jeem_settings({
        "allow_multi_wanda_owners": False,
        "enforce_ownership_limit": False,
        "heading_language": "english",
        "headings": {"wanda_no": {"en": "Wanda", "ur": "وندہ"}},
    })
    assert updated["allow_multi_wanda_owners"] is False
    assert updated["enforce_ownership_limit"] is False
    assert updated["headings"]["wanda_no"]["en"] == "Wanda"
    assert updated["headings"]["owner_name"]["en"] == "Owner name"

    reset = jeem.reset_jeem_settings()
    assert reset["enforce_ownership_limit"] is True


def test_jeem_pdf_layout_settings_default_and_roundtrip(naqsha_database):
    defaults = jeem.get_jeem_settings()
    assert defaults["pdf_section_layout"] == "grouped"
    # v0.2.84 Stage A: default direction is LTR; export mode plumbing added.
    assert defaults["pdf_direction"] == "ltr"
    assert defaults["pdf_export_mode"] == "legacy"

    updated = jeem.set_jeem_settings({
        **defaults,
        "pdf_section_layout": "classic",
        "pdf_direction": "rtl",
        "pdf_export_mode": "new",
    })
    assert updated["pdf_section_layout"] == "classic"
    assert updated["pdf_direction"] == "rtl"
    assert updated["pdf_export_mode"] == "new"
    assert jeem.get_jeem_settings()["pdf_section_layout"] == "classic"
    assert jeem.get_jeem_settings()["pdf_direction"] == "rtl"
    assert jeem.get_jeem_settings()["pdf_export_mode"] == "new"

    invalid = jeem.set_jeem_settings({
        **defaults,
        "pdf_section_layout": "unknown",
        "pdf_direction": "diagonal",
        "pdf_export_mode": "sideways",
    })
    assert invalid["pdf_section_layout"] == "grouped"
    assert invalid["pdf_direction"] == "ltr"
    assert invalid["pdf_export_mode"] == "legacy"


def test_jeem_plan_roundtrip_and_valid_checkage(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan = jeem.save_jeem_plan(
        record_id, _valid_plan(land_id, first_id, second_id)
    )
    assert plan["validation"]["ok"] is True
    assert plan["validation"]["errors"] == []
    assert len(plan["wandas"]) == 2
    assert plan["wandas"][0]["owners"][0]["share_text"] == "1/1"
    assert plan["wandas"][0]["land_parts"][0]["part_label"] == "1/1"
    assert plan["wandas"][1]["land_parts"][0]["part_label"] == "1/2"

    stored = jeem.get_jeem_plan(record_id)
    assert stored["note"] == "first plan"
    assert [wanda["wanda_no"] for wanda in stored["wandas"]] == ["1", "2"]
    assert stored["wandas"][1]["owners"][0]["owner_name"] == "Ahmed"


def test_jeem_requires_two_wandas_and_unique_labels(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    one_wanda = _valid_plan(land_id, first_id, second_id)
    one_wanda["wandas"] = one_wanda["wandas"][:1]
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.save_jeem_plan(record_id, one_wanda)

    duplicate_part = _valid_plan(land_id, first_id, second_id)
    duplicate_part["wandas"][1]["land_parts"][0]["part_label"] = "1/1"
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.save_jeem_plan(record_id, duplicate_part)

    duplicate_owner = _valid_plan(land_id, first_id, second_id)
    duplicate_owner["wandas"][0]["owners"].append({
        "owner_row_id": first_id, "ownership_text": "1-0-0",
    })
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.save_jeem_plan(record_id, duplicate_owner)

    unknown_owner = _valid_plan(land_id, first_id, second_id)
    unknown_owner["wandas"][0]["owners"][0]["owner_row_id"] = 999
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.save_jeem_plan(record_id, unknown_owner)


def test_jeem_blocks_over_ownership_by_default(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan_data = {
        "wandas": [
            {
                "wanda_no": "1",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "4-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/1",
                     "area_text": "4-0-0"},
                ],
            },
            {
                "wanda_no": "2",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "2-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/2",
                     "area_text": "2-0-0"},
                ],
            },
        ],
    }
    plan = jeem.save_jeem_plan(record_id, plan_data)
    codes = [issue["code"] for issue in plan["validation"]["errors"]]
    assert "owner_exceeds_ownership" in codes
    assert plan["validation"]["ok"] is False

    with pytest.raises(jeem.NaqshaJeemError):
        jeem.create_or_refresh_jeem_snapshot(record_id)

    jeem.set_jeem_settings({"enforce_ownership_limit": False})
    allowed = jeem.validate_jeem_plan(record_id)
    allowed_codes = [issue["code"] for issue in allowed["issues"]]
    assert "owner_exceeds_ownership_allowed" in allowed_codes
    over = next(
        issue for issue in allowed["issues"]
        if issue["code"] == "owner_exceeds_ownership_allowed"
    )
    assert over["severity"] == "warning"
    assert over["red"] is True


def test_jeem_split_parts_must_equal_the_original_area(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    over = _valid_plan(land_id, first_id, second_id)
    over["wandas"][1]["land_parts"][0]["area_text"] = "5-0-0"
    plan = jeem.save_jeem_plan(record_id, over)
    codes = [issue["code"] for issue in plan["validation"]["errors"]]
    assert "land_split_exceeds_original" in codes

    under = _valid_plan(land_id, first_id, second_id)
    under["wandas"][1]["land_parts"][0]["area_text"] = "2-0-0"
    plan = jeem.save_jeem_plan(record_id, under)
    codes = [issue["code"] for issue in plan["validation"]["errors"]]
    assert "land_split_below_original" in codes


def test_jeem_wanda_and_grand_totals_are_checked(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    mismatch = _valid_plan(land_id, first_id, second_id)
    mismatch["wandas"][1]["owners"][0]["ownership_text"] = "3-0-0"
    plan = jeem.save_jeem_plan(record_id, mismatch)
    codes = [issue["code"] for issue in plan["validation"]["errors"]]
    assert "wanda_checkage" in codes
    assert "grand_owner_vs_khewat" in codes

    # Both wandas sum correctly, but together they leave part of the khewat.
    short = _valid_plan(land_id, first_id, second_id)
    short["wandas"][0]["owners"][0]["ownership_text"] = "3-0-0"
    short["wandas"][0]["land_parts"][0]["area_text"] = "3-0-0"
    short["wandas"][1]["owners"][0]["ownership_text"] = "3-0-0"
    short["wandas"][1]["land_parts"][0]["area_text"] = "3-0-0"
    plan = jeem.save_jeem_plan(record_id, short)
    codes = [issue["code"] for issue in plan["validation"]["errors"]]
    assert "grand_land_vs_khewat" in codes
    assert "grand_owner_vs_khewat" in codes


def test_jeem_multi_wanda_owner_setting(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan_data = {
        "wandas": [
            {
                "wanda_no": "1",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "2-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/1",
                     "area_text": "2-0-0"},
                ],
            },
            {
                "wanda_no": "2",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "2-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/2",
                     "area_text": "2-0-0"},
                ],
            },
        ],
    }
    jeem.set_jeem_settings({"allow_multi_wanda_owners": False})
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.save_jeem_plan(record_id, plan_data)

    jeem.set_jeem_settings({"allow_multi_wanda_owners": True})
    saved = jeem.save_jeem_plan(record_id, plan_data)
    assert len(saved["wandas"]) == 2


def test_jeem_snapshot_stays_frozen_until_refresh(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    jeem.save_jeem_plan(record_id, _valid_plan(land_id, first_id, second_id))
    snapshot = jeem.create_or_refresh_jeem_snapshot(record_id)
    assert snapshot["document"]["note"] == "first plan"
    assert snapshot["document"]["checkage_ok"] is True
    assert snapshot["document"]["wandas"][0]["owners"][0]["share_text"] == "1/1"

    changed = _valid_plan(land_id, first_id, second_id)
    changed["note"] = "changed plan"
    jeem.save_jeem_plan(record_id, changed)
    unchanged = jeem.get_jeem_snapshot(record_id)
    assert unchanged["document"]["note"] == "first plan"

    refreshed = jeem.create_or_refresh_jeem_snapshot(record_id)
    assert refreshed["document"]["note"] == "changed plan"

    assert jeem.delete_jeem_snapshot(record_id) is True
    assert jeem.get_jeem_snapshot(record_id) is None
    assert jeem.delete_jeem_snapshot(record_id) is False


def test_jeem_plan_replace_and_delete(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    jeem.save_jeem_plan(record_id, _valid_plan(land_id, first_id, second_id))
    replaced = _valid_plan(land_id, first_id, second_id)
    replaced["note"] = "replacement"
    replaced["wandas"][0]["wanda_no"] = "A"
    replaced["wandas"][1]["wanda_no"] = "B"
    saved = jeem.save_jeem_plan(record_id, replaced)
    assert [wanda["wanda_no"] for wanda in saved["wandas"]] == ["A", "B"]
    assert saved["note"] == "replacement"

    assert jeem.delete_jeem_plan(record_id) is True
    assert jeem.get_jeem_plan(record_id) is None
    assert jeem.delete_jeem_plan(record_id) is False


def test_jeem_remaining_area_progression_and_override(naqsha_database):
    """Remaining area follows the Wanda order and the override is persisted."""
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan_data = {
        "wandas": [
            {
                "wanda_no": "1",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "2-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/1",
                     "area_text": "2-0-0"},
                ],
            },
            {
                "wanda_no": "2",
                "owners": [
                    {"owner_row_id": first_id, "ownership_text": "2-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/2",
                     "area_text": "2-0-0"},
                ],
            },
            {
                "wanda_no": "3",
                "owners": [
                    {
                        "owner_row_id": first_id,
                        "ownership_text": "1-0-0",
                        "allow_exceed_ownership": True,
                    },
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/3",
                     "area_text": "1-0-0"},
                ],
            },
            {
                "wanda_no": "4",
                "owners": [
                    {"owner_row_id": second_id, "ownership_text": "3-0-0"},
                ],
                "land_parts": [
                    {"land_row_id": land_id, "part_label": "1/4",
                     "area_text": "3-0-0"},
                ],
            },
        ],
    }
    plan = jeem.save_jeem_plan(record_id, plan_data)
    codes = [issue["code"] for issue in plan["validation"]["issues"]]
    assert "owner_exceeds_ownership_override" in codes
    assert "owner_exceeds_ownership" not in codes
    assert plan["validation"]["ok"] is True

    owner_rows = [
        {"id": first_id, "area_marla": Decimal("80")},
        {"id": second_id, "area_marla": Decimal("80")},
    ]
    remaining = jeem.remaining_by_wanda(plan, owner_rows)
    assert remaining[0][first_id] == Decimal("80")
    assert remaining[1][first_id] == Decimal("40")
    assert remaining[2][first_id] == Decimal("0")
    assert remaining[3][first_id] == Decimal("0")
    assert remaining[3][second_id] == Decimal("80")

    stored = jeem.get_jeem_plan(record_id)
    assert stored["wandas"][2]["owners"][0]["allow_exceed_ownership"] is True
    assert stored["wandas"][0]["owners"][0]["allow_exceed_ownership"] is False

    snapshot = jeem.create_or_refresh_jeem_snapshot(record_id)
    owner = snapshot["document"]["wandas"][2]["owners"][0]
    assert owner["allow_exceed_ownership"] is True


def test_jeem_override_defaults_off(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    jeem.save_jeem_plan(record_id, _valid_plan(land_id, first_id, second_id))
    stored = jeem.get_jeem_plan(record_id)
    assert stored["wandas"][0]["owners"][0]["allow_exceed_ownership"] is False
    assert stored["wandas"][1]["owners"][0]["allow_exceed_ownership"] is False


def test_jeem_area_display_format(naqsha_database):
    defaults = jeem.get_jeem_settings()
    assert defaults["area_format"] == "kmf"

    updated = jeem.set_jeem_settings({"area_format": "square_feet"})
    assert updated["area_format"] == "square_feet"
    fallback = jeem.set_jeem_settings({"area_format": "not-a-unit"})
    assert fallback["area_format"] == "kmf"

    kmf = {"area_format": "kmf"}
    marla = {"area_format": "marla"}
    feet = {"area_format": "square_feet"}
    assert jeem.format_jeem_area(Decimal("80"), kmf) == "4-0-0"
    assert jeem.format_jeem_area(Decimal("80"), marla) == "80"
    assert jeem.format_jeem_area(Decimal("80"), feet) == "21760"
    assert jeem.format_jeem_area(Decimal("-80"), kmf) == "-4-0-0"
    assert jeem.format_jeem_area(None, kmf) == "—"


# ---------------------------------------------------------------------------
# v0.2.66: remaining land, split labels, inline calculator, auto-generate
# ---------------------------------------------------------------------------

def test_remaining_land_by_wanda_progression(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan = _valid_plan(land_id, first_id, second_id)
    plan["wandas"].append({
        "wanda_no": "3",
        "owners": [],
        "land_parts": [{
            "land_row_id": land_id, "part_label": "1/3",
            "area_text": "4-0-0",
        }],
    })
    land_rows = [
        {"id": land_id, "area_marla": Decimal("160")},
        {"id": 999, "area_marla": None},
    ]
    remaining = jeem.remaining_land_by_wanda(plan, land_rows)
    assert remaining[0][land_id] == Decimal("160")
    assert remaining[1][land_id] == Decimal("80")
    assert remaining[2][land_id] == Decimal("0")
    # A land row with no original area stays unknown rather than zero.
    assert remaining[0][999] is None


def test_remaining_land_by_wanda_clamps_overuse(naqsha_database):
    plan = {"wandas": [{
        "wanda_no": "1",
        "owners": [],
        "land_parts": [{
            "land_row_id": 1, "part_label": "1/1",
            "area_text": "12-0-0",
        }],
    }]}
    remaining = jeem.remaining_land_by_wanda(
        plan, [{"id": 1, "area_marla": Decimal("160")}]
    )
    assert remaining[0][1] == Decimal("160")


def test_next_part_label_sequences():
    assert jeem.next_part_label("1", []) == "1"
    assert jeem.next_part_label("1", ["1/1"]) == "1/2"
    assert jeem.next_part_label("1", ["1/1", "1/2"]) == "1/3"
    assert jeem.next_part_label("1", ["1/2"]) == "1/3"
    assert jeem.next_part_label("1", ["1/1/1"]) == "1/1/2"
    assert jeem.next_part_label("1", ["1/1/1", "1/1/2"]) == "1/1/3"
    assert jeem.next_part_label("1", ["1/1/1"], parent="1/1") == "1/1/2"
    assert jeem.next_part_label("1", ["1/2/1"]) == "1/2/2"
    assert jeem.next_part_label("23", ["23/1"]) == "23/2"
    assert jeem.next_part_label("", ["1/1"]) == ""


def test_calculate_area_change_add_subtract():
    assert jeem.calculate_area_change("4-0-0", "add", "1k10m") == Decimal(
        "110"
    )
    assert jeem.calculate_area_change("4-0-0", "subtract", "2-0-0") == (
        Decimal("40")
    )
    # Shorthand forms accepted by the shared area parser.
    assert jeem.calculate_area_change("1k10m", "subtract", "10m") == Decimal(
        "20"
    )
    assert jeem.calculate_area_change("10f", "add", "10f") == Decimal(
        Decimal("20") / Decimal("272")
    )
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.calculate_area_change("4-0-0", "subtract", "5-0-0")
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.calculate_area_change("", "add", "1m")
    with pytest.raises(jeem.NaqshaJeemError):
        jeem.calculate_area_change("4-0-0", "multiply", "1m")


def test_area_entry_text_roundtrips_through_parser():
    for value in (Decimal("160"), Decimal("80"), Decimal("10"),
                  Decimal("130"), Decimal("0.5")):
        text = jeem.area_entry_text(value)
        assert naqsha_service.parse_area_marla(text) == value


def test_build_auto_wanda_uses_remaining_and_next_labels(naqsha_database):
    owner_rows = [
        {"id": 1, "area_marla": Decimal("80")},
        {"id": 2, "area_marla": Decimal("80")},
    ]
    land_rows = [{"id": 1, "killa_no": "1", "area_marla": Decimal("160")}]
    plan = {"wandas": [{
        "wanda_no": "1",
        "owners": [{"owner_row_id": 1, "ownership_text": "2-0-0"}],
        "land_parts": [{
            "land_row_id": 1, "part_label": "1/1", "area_text": "2-0-0",
        }],
    }]}

    wanda = jeem.build_auto_wanda(plan, owner_rows, land_rows)
    assert wanda["wanda_no"] == "2"
    assert [owner["owner_row_id"] for owner in wanda["owners"]] == [1, 2]
    assert wanda["owners"][0]["ownership_text"] == "2-0-0"
    assert wanda["owners"][1]["ownership_text"] == "4-0-0"
    assert wanda["land_parts"] == [{
        "land_row_id": 1,
        "part_label": "1/2",
        "area_text": "6-0-0",
        "area_marla": Decimal("120"),
    }]

    # With nothing assigned, the whole parcel keeps its original Killa number.
    fresh = jeem.build_auto_wanda(
        {"wandas": []}, owner_rows, land_rows, wanda_no="7",
    )
    assert fresh["wanda_no"] == "7"
    assert fresh["land_parts"][0]["part_label"] == "1"
    assert fresh["land_parts"][0]["area_text"] == "8-0-0"


def test_build_auto_wanda_skips_fully_used_rows(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan = jeem.save_jeem_plan(
        record_id, _valid_plan(land_id, first_id, second_id)
    )
    saved = jeem.get_jeem_plan(record_id)
    wanda = jeem.build_auto_wanda(
        saved, saved.get("owner_rows") or [
            {"id": first_id, "area_marla": Decimal("80")},
            {"id": second_id, "area_marla": Decimal("80")},
        ], [
            {"id": land_id, "killa_no": "1", "area_marla": Decimal("160")},
        ],
    )
    assert wanda["owners"] == []
    assert wanda["land_parts"] == []
    assert plan["validation"]["ok"] is True


def test_save_flags_fully_used_land_in_same_wanda(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan_data = {"wandas": [
        {
            "wanda_no": "1",
            "owners": [{"owner_row_id": first_id,
                        "ownership_text": "8-0-0"}],
            "land_parts": [
                {"land_row_id": land_id, "part_label": "1/1",
                 "area_text": "8-0-0"},
                {"land_row_id": land_id, "part_label": "1/3",
                 "area_text": "1m"},
            ],
        },
        {
            "wanda_no": "2",
            "owners": [{"owner_row_id": second_id,
                        "ownership_text": "0m"}],
            "land_parts": [
                {"land_row_id": land_id, "part_label": "1/2",
                 "area_text": "0m"},
            ],
        },
    ]}
    plan = jeem.save_jeem_plan(record_id, plan_data)
    codes = [issue["code"] for issue in plan["validation"]["issues"]]
    assert "land_exceeds_remaining_in_wanda" in codes
    assert plan["validation"]["ok"] is False


def test_save_blocks_same_part_twice_in_one_wanda(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan_data = _valid_plan(land_id, first_id, second_id)
    plan_data["wandas"][0]["land_parts"].append({
        "land_row_id": land_id, "part_label": "1/1", "area_text": "0m",
    })
    with pytest.raises(
        jeem.NaqshaJeemError, match="appears twice in Wanda"
    ):
        jeem.save_jeem_plan(record_id, plan_data)


def test_validate_jeem_plan_flags_duplicate_part_in_wanda(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    plan = {"wandas": [
        {
            "wanda_no": "1",
            "owners": [{"owner_row_id": first_id,
                        "ownership_marla": Decimal("80")}],
            "land_parts": [
                {"land_row_id": land_id, "part_label": "1/1",
                 "area_marla": Decimal("80")},
                {"land_row_id": land_id, "part_label": "1/1",
                 "area_marla": Decimal("80")},
            ],
        },
        {
            "wanda_no": "2",
            "owners": [{"owner_row_id": second_id,
                        "ownership_marla": Decimal("80")}],
            "land_parts": [
                {"land_row_id": land_id, "part_label": "1/2",
                 "area_marla": Decimal("80")},
            ],
        },
    ]}
    result = jeem.validate_jeem_plan(record_id, plan=plan)
    codes = [issue["code"] for issue in result["issues"]]
    assert "land_part_duplicate_in_wanda" in codes
    assert result["ok"] is False


# ---------------------------------------------------------------------------
# v0.2.67: previous/current status, wanda units, share display
# ---------------------------------------------------------------------------

def test_jeem_wanda_unit_settings_defaults_and_updates(naqsha_database):
    defaults = jeem.get_jeem_settings()
    assert defaults["wanda_ownership_unit"] == "kmf"
    assert defaults["wanda_share_unit"] == "kmf"
    assert defaults["show_previous_status"] is True
    assert defaults["export_area_format"] == "kmf"
    assert defaults["headings"]["previous_status"]["en"] == "Previous status"
    assert defaults["headings"]["current_status"]["en"] == "Current status"
    # v0.2.69: arrangeable status sections.
    assert defaults["status_layout"] == "row"
    assert defaults["status_order"] == ["C", "D", "A", "B"]
    assert defaults["status_positions"]["C"] == [0, 0]
    assert defaults["show_current_land"] is True
    # v0.2.70: PDF page setup defaults keep the old landscape A4 output.
    assert defaults["pdf_orientation"] == "landscape"
    assert defaults["pdf_page_size"] == "A4"
    assert defaults["pdf_custom_width_mm"] == "210"
    assert defaults["pdf_custom_height_mm"] == "297"

    updated = jeem.set_jeem_settings({
        "wanda_ownership_unit": "marla",
        "wanda_share_unit": "square_feet",
        "show_previous_status": False,
        "export_area_format": "kanal",
        "headings": {
            "previous_status": {"en": "Old status", "ur": "پرانی حالت"},
            "current_status": {"en": "New status", "ur": "نئی حالت"},
        },
    })
    assert updated["wanda_ownership_unit"] == "marla"
    assert updated["wanda_share_unit"] == "square_feet"
    assert updated["show_previous_status"] is False
    assert updated["export_area_format"] == "kanal"
    assert updated["headings"]["previous_status"]["en"] == "Old status"
    assert updated["headings"]["current_status"]["en"] == "New status"

    # Unknown units fall back to the standard K-M-F default.
    fallback = jeem.set_jeem_settings({
        "wanda_ownership_unit": "not-a-unit",
        "wanda_share_unit": "not-a-unit",
        "export_area_format": "not-a-unit",
    })
    assert fallback["wanda_ownership_unit"] == "kmf"
    assert fallback["wanda_share_unit"] == "kmf"
    assert fallback["export_area_format"] == "kmf"

    arranged = jeem.set_jeem_settings({
        "status_layout": "free",
        "status_order": "A, B, A, Z, C, D",
        "status_positions": {"A": [2, 3], "B": {"x": 1, "y": 0}},
        "show_current_land": False,
    })
    assert arranged["status_layout"] == "free"
    assert arranged["status_order"] == ["A", "B", "C", "D"]
    assert arranged["status_positions"]["A"] == [2, 3]
    assert arranged["status_positions"]["B"] == [1, 0]
    assert arranged["status_positions"]["C"] == [0, 0]
    assert arranged["show_current_land"] is False
    assert jeem.set_jeem_settings(
        {"status_layout": "diagonal"}
    )["status_layout"] == "row"

    board = jeem.set_jeem_settings({
        "status_layout": "board",
        "status_rows": [["A", "B"], ["C", "D"]],
    })
    assert board["status_layout"] == "board"
    assert board["status_rows"] == [["A", "B"], ["C", "D"]]
    assert board["status_order"] == ["A", "B", "C", "D"]

    page_setup = jeem.set_jeem_settings({
        "pdf_orientation": "portrait",
        "pdf_page_size": "letter",
        "pdf_custom_width_mm": "300",
        "pdf_custom_height_mm": "200.5",
    })
    assert page_setup["pdf_orientation"] == "portrait"
    assert page_setup["pdf_page_size"] == "LETTER"
    assert page_setup["pdf_custom_width_mm"] == "300"
    assert page_setup["pdf_custom_height_mm"] == "200.5"
    fallback_setup = jeem.set_jeem_settings({
        "pdf_orientation": "diagonal",
        "pdf_page_size": "poster",
        "pdf_custom_width_mm": "49",
        "pdf_custom_height_mm": "5000",
    })
    assert fallback_setup["pdf_orientation"] == "landscape"
    assert fallback_setup["pdf_page_size"] == "A4"
    assert fallback_setup["pdf_custom_width_mm"] == "210"
    assert fallback_setup["pdf_custom_height_mm"] == "297"


def test_jeem_format_owner_share_in_each_unit(naqsha_database):
    owner = {
        "share_text_corrected": "1/2",
        "share_calculation": {
            "numerator_value_marla": "80",
            "denominator_value_marla": "160",
        },
    }
    assert jeem.format_owner_share(
        owner, {"wanda_share_unit": "kmf"}
    ) == "1/2"
    # The saved share is already short, so the saved unit and K-M-F keep it
    # unchanged. Other units re-render the ratio with the converted values.
    assert jeem.format_owner_share(
        owner, {"wanda_share_unit": "marla"}
    ) == "1/2"
    assert jeem.format_owner_share(
        owner, {"wanda_share_unit": "square_feet"}
    ) == "21760/43520 sq ft"
    assert jeem.format_owner_share(
        owner, {"wanda_share_unit": "kanal"}
    ) == "4/8 kanal"
    assert jeem.format_owner_share(
        owner, {"wanda_share_unit": "sarsahi"}
    ) == "720/1440 sarsahi"
    # Without a stored ratio the saved share text is kept unchanged.
    assert jeem.format_owner_share(
        {"share_text_corrected": "1/3"}, {"wanda_share_unit": "marla"}
    ) == "1/3"
    assert jeem.format_owner_share(None, {"wanda_share_unit": "marla"}) == ""


def test_build_auto_wanda_respects_ownership_unit(naqsha_database):
    owner_rows = [
        {"id": 1, "area_marla": Decimal("80")},
        {"id": 2, "area_marla": Decimal("80")},
    ]
    land_rows = [{"id": 1, "killa_no": "1", "area_marla": Decimal("160")}]
    plan = {"wandas": [{
        "wanda_no": "1",
        "owners": [{"owner_row_id": 1, "ownership_text": "2-0-0"}],
        "land_parts": [{
            "land_row_id": 1, "part_label": "1/1", "area_text": "2-0-0",
        }],
    }]}

    marla = jeem.build_auto_wanda(
        plan, owner_rows, land_rows, ownership_unit="marla",
    )
    assert marla["owners"][0]["ownership_text"] == "40m"
    assert marla["owners"][1]["ownership_text"] == "80m"
    # Land parts stay in the standard K-M-F notation.
    assert marla["land_parts"][0]["area_text"] == "6-0-0"

    feet = jeem.build_auto_wanda(
        plan, owner_rows, land_rows, ownership_unit="square_feet",
    )
    assert feet["owners"][0]["ownership_text"] == "10880f"
    assert feet["owners"][1]["ownership_text"] == "21760f"

    kanal = jeem.build_auto_wanda(
        plan, owner_rows, land_rows, ownership_unit="kanal",
    )
    assert kanal["owners"][0]["ownership_text"] == "2k"
    assert kanal["owners"][1]["ownership_text"] == "4k"

    # The default keeps the K-M-F notation used before this change.
    default = jeem.build_auto_wanda(plan, owner_rows, land_rows)
    assert default["owners"][0]["ownership_text"] == "2-0-0"


def test_jeem_document_contains_previous_status(naqsha_database):
    with sessionmaker(bind=naqsha_database)() as session:
        record_id, land_id, first_id, second_id = _create_record(session)

    jeem.save_jeem_plan(record_id, _valid_plan(land_id, first_id, second_id))
    snapshot = jeem.create_or_refresh_jeem_snapshot(record_id)
    document = snapshot["document"]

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

    # Current (Jeem) status is separate from the saved Alif snapshot.
    assert document["wandas"][0]["owners"][0]["share_text"] == "1/1"
    assert document["settings"]["show_previous_status"] is True
    assert document["settings"]["wanda_ownership_unit"] == "kmf"
