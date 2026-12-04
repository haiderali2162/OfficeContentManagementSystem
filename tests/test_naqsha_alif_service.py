"""Naqsha Alif snapshot tests on temporary SQLite databases (NAQ-3)."""

import json
from datetime import datetime
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from core.database import Base
from core.models import NaqshaAlifDocument
from services import naqsha_alif_service, naqsha_service


@pytest.fixture
def alif_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'naqsha_alif.sqlite3').as_posix()}"
    )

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
    monkeypatch.setattr(naqsha_alif_service, "SessionLocal", isolated_sessions)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def custom_fields(monkeypatch):
    """Keep Alif custom-field definitions out of the real settings table."""
    definitions = {"land": [], "owner": []}
    monkeypatch.setattr(
        naqsha_alif_service, "get_custom_fields",
        lambda dataset: list(definitions.get(dataset, [])),
    )
    return definitions


@pytest.fixture
def settings_store(monkeypatch):
    """Keep Naqsha Settings reads/writes in memory for Alif tests."""
    store = {}

    def get(key, default=None):
        return store.get(key, default)

    def put(key, value):
        store[key] = json.loads(json.dumps(value))

    monkeypatch.setattr(naqsha_service, "get_setting", get)
    monkeypatch.setattr(naqsha_service, "set_setting", put)
    return store


def _land_rows(text: str) -> list[dict]:
    headers, rows = naqsha_service.parse_pasted_table(text)
    mapping = naqsha_service.suggest_column_mapping(headers, "land")
    return naqsha_service.build_land_rows(headers, rows, mapping)


def _owner_rows(text: str, khewat_no: str = "12") -> list[dict]:
    headers, rows = naqsha_service.parse_pasted_table(text)
    mapping = naqsha_service.suggest_column_mapping(headers, "owner")
    rows = naqsha_service.build_owner_rows(headers, rows, mapping)
    for row in rows:
        row["khewat_no"] = khewat_no
    return rows


def _save_sample_record() -> dict:
    land_rows = _land_rows(
        "Khewat No.\tKhatoni No.\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
        "12\t101\t5\t24\tNehri\t10k5m\n"
    )
    land_rows[0]["custom_values"] = {"custom_mutation": "M-17"}
    owner_rows = _owner_rows(
        "Name of Owner\tQaum\tHissa\tRaqba\n"
        "Ali s/o Muhammad\tRajput\t1/4\t1-0-0\n"
    )
    owner_rows[0]["custom_values"] = {"custom_cnic": "35202-0000000-1"}
    groups = naqsha_service.build_naqsha_preview(land_rows, owner_rows)
    naqsha_service.save_naqsha_records(
        {
            "province": "Punjab", "district": "Lahore",
            "tehsil": "Model Town", "qanoongoi": "Q-1",
            "mauza": "Anmba", "khatoni_no": "101",
            "source_note": "synthetic source",
        },
        groups,
    )
    listed = naqsha_service.list_naqsha_records(khewat_no="12")
    return naqsha_service.get_naqsha_record(listed[0]["id"])


def _add_changed_land_row() -> None:
    land_rows = _land_rows(
        "Khewat No.\tKhatoni No.\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t99\tBarani\t1-0-0\n"
    )
    groups = naqsha_service.build_naqsha_preview(land_rows, [])
    naqsha_service.save_naqsha_records(
        {"mauza": "Anmba", "district": "Lahore",
         "tehsil": "Model Town", "qanoongoi": "Q-1"},
        groups,
    )


def _snapshot_count(engine) -> int:
    with sessionmaker(bind=engine)() as session:
        return len(session.scalars(select(NaqshaAlifDocument)).all())


def test_snapshot_preserves_exact_saved_values_and_freezes(
    alif_database, custom_fields,
):
    record = _save_sample_record()
    snapshot = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )

    assert snapshot["record_id"] == record["id"]
    assert snapshot["mauza"] == "Anmba"
    assert snapshot["khewat_no"] == "12"
    document = snapshot["document"]
    assert document["document_type"] == "alif"
    assert document["snapshot_version"] == naqsha_alif_service.ALIF_SNAPSHOT_VERSION
    assert document["record_id"] == record["id"]
    assert document["title"] == naqsha_alif_service.ALIF_DOCUMENT_TITLE
    assert document["layout"] == "sheet"
    assert "No official government fields" in document["disclaimer"]
    assert document["location"]["mauza"] == "Anmba"
    assert document["source_note"] == "synthetic source"

    group = document["groups"][0]
    # Row order, exact area text, and custom values are snapshotted as saved.
    assert [row[5] for row in group["land_rows"]] == ["2-0-0", "10k5m"]
    assert "M-17" in group["land_rows"][0]
    assert group["owner_rows"][0][0] == "Ali s/o Muhammad"
    assert group["owner_rows"][0][4] == "1/4"
    assert "35202-0000000-1" in group["owner_rows"][0]
    assert _snapshot_count(alif_database) == 1

    # Editing/re-saving the khewat must not rewrite the frozen snapshot.
    frozen_rows = [list(row) for row in group["land_rows"]]
    _add_changed_land_row()
    current = naqsha_service.get_naqsha_record(record["id"])
    assert len(current["land_rows"]) == 3
    still_frozen = naqsha_alif_service.get_alif_document(record["id"])
    assert still_frozen["document"]["groups"][0]["land_rows"] == frozen_rows
    assert len(still_frozen["document"]["groups"][0]["land_rows"]) == 2

    # An explicit refresh picks up the current saved khewat.
    refreshed = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )
    assert len(refreshed["document"]["groups"][0]["land_rows"]) == 3
    assert _snapshot_count(alif_database) == 1


def test_custom_values_survive_removed_field_definitions(
    alif_database, custom_fields,
):
    record = _save_sample_record()
    snapshot = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )
    # Definitions are gone, but the saved snapshot still carries the values.
    custom_fields["land"].clear()
    custom_fields["owner"].clear()
    frozen = naqsha_alif_service.get_alif_document(record["id"])
    group = frozen["document"]["groups"][0]
    assert "M-17" in group["land_rows"][0]
    assert "35202-0000000-1" in group["owner_rows"][0]
    assert frozen["document"] == snapshot["document"]


def test_missing_record_and_delete_behaviour(alif_database, custom_fields):
    with pytest.raises(naqsha_service.NaqshaError):
        naqsha_alif_service.create_or_refresh_alif_document(99999)
    assert naqsha_alif_service.get_alif_document(99999) is None
    assert naqsha_alif_service.delete_alif_document(99999) is False

    record = _save_sample_record()
    naqsha_alif_service.create_or_refresh_alif_document(record["id"])
    assert naqsha_alif_service.get_alif_document(record["id"]) is not None
    assert naqsha_alif_service.delete_alif_document(record["id"]) is True
    assert naqsha_alif_service.get_alif_document(record["id"]) is None


def test_deleting_saved_khewat_cascades_its_alif_snapshot(
    alif_database, custom_fields,
):
    record = _save_sample_record()
    naqsha_alif_service.create_or_refresh_alif_document(record["id"])
    assert _snapshot_count(alif_database) == 1

    assert naqsha_service.delete_naqsha_record(record["id"]) is True
    assert naqsha_alif_service.get_alif_document(record["id"]) is None
    assert _snapshot_count(alif_database) == 0


def test_alif_pdf_bytes_filename_and_print_wrapper(
    alif_database, custom_fields, monkeypatch,
):
    record = _save_sample_record()
    snapshot = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )
    document = snapshot["document"]

    payload = naqsha_alif_service.build_alif_pdf(document)
    assert payload.startswith(b"%PDF")

    filename = naqsha_alif_service.alif_pdf_filename(
        document, now=datetime(2026, 12, 3, 9, 0, 0),
    )
    assert filename == "alif_Anmba_12_20261203_090000.pdf"

    printed = []
    monkeypatch.setattr(
        naqsha_alif_service, "print_naqsha_pdf",
        lambda data, job_name: printed.append((data, job_name)) or "alif.pdf",
    )
    assert naqsha_alif_service.print_alif_pdf(payload) == "alif.pdf"
    assert printed == [(payload, "alif")]


def test_snapshot_payload_is_json_serialisable(alif_database, custom_fields):
    record = _save_sample_record()
    snapshot = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )
    payload = json.loads(json.dumps(snapshot["document"], ensure_ascii=False))
    assert payload["document_type"] == "alif"
    # The snapshot must not carry Decimal/non-JSON objects from the source.
    assert all(
        isinstance(row[5], str)
        for row in payload["groups"][0]["land_rows"]
    )
    assert Decimal("0") == Decimal("0")


def test_snapshot_uses_settings_direction_headers_and_saved_share_unit(
    alif_database, custom_fields, settings_store,
):
    land_rows = _land_rows(
        "Khewat No.\tKhatoni No.\tMurabba\tKilla\tQism Arazi\tRaqba\n"
        "12\t101\t5\t23\tNehri\t2-0-0\n"
        "12\t101\t5\t24\tNehri\t10k5m\n"
    )
    owner_rows = _owner_rows(
        "Name of Owner\tQaum\tHissa\tRaqba\n"
        "Ali s/o Muhammad\tRajput\t1/4\t1-0-0\n"
    )
    groups = naqsha_service.build_naqsha_preview(
        land_rows, owner_rows, share_unit="square_feet",
    )
    naqsha_service.save_naqsha_records(
        {"province": "Punjab", "district": "Lahore",
         "tehsil": "Model Town", "qanoongoi": "Q-1", "mauza": "Anmba"},
        groups,
    )
    record = naqsha_service.get_naqsha_record(
        naqsha_service.list_naqsha_records(khewat_no="12")[0]["id"]
    )

    # The Alif snapshot reads the current Settings, but the saved corrected
    # share keeps the unit that was used when the khewat was saved.
    naqsha_service.set_naqsha_preview_defaults({
        "totals_unit": "kanal",
        "share_unit": "marla",
        "direction": "rtl",
    })
    naqsha_service.set_naqsha_header_templates({
        "land": naqsha_service.parse_naqsha_header_rows(
            "Khewat ^2 | Khatoni ^2 | Land details ~4\n"
            "Square | Killa | Qism | Area"
        ),
        "owner": [],
    })

    snapshot = naqsha_alif_service.create_or_refresh_alif_document(
        record["id"],
    )
    document = snapshot["document"]
    assert document["direction"] == "rtl"
    assert document["groups"][0]["land_header_rows"][0][0]["text"] == "Khewat"
    assert document["groups"][0]["owner_rows"][0][6].endswith("sq ft")
    assert document["groups"][0]["land_rows"][0][5] == "2-0-0"

    # The saved snapshot is frozen: changing Settings again does not rewrite
    # its direction, headers, or corrected share.
    naqsha_service.set_naqsha_preview_defaults({
        "totals_unit": "marla", "direction": "ltr",
    })
    naqsha_service.reset_naqsha_header_templates()
    frozen = naqsha_alif_service.get_alif_document(record["id"])
    assert frozen["document"] == document
