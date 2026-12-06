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
