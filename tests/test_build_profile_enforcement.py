"""Service-level wiring for build-profile feature switches and limits."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core import build_profile
from core.build_profile import BuildFeatureDisabledError, BuildLimitError
from core.database import Base
from services import (
    area_history_service,
    client_import_service,
    dc_rate_service,
    valuation_report_service,
)


@pytest.fixture(autouse=True)
def reset_profile():
    build_profile.reset_profile_cache()
    yield
    build_profile.reset_profile_cache()


def test_import_switch_blocks_client_rows():
    build_profile.use_profile({"features": {"imports": False}})
    with pytest.raises(BuildFeatureDisabledError):
        client_import_service.import_clients([])


def test_import_row_limit_is_checked_before_writing():
    build_profile.use_profile({"limits": {"import_rows": 1}})
    rows = [
        {"row_number": 1, "problem": "missing name"},
        {"row_number": 2, "problem": "missing name"},
    ]
    with pytest.raises(BuildLimitError) as caught:
        client_import_service.import_clients(rows)
    assert "at most 1 rows in one import" in str(caught.value)


def test_export_switch_blocks_client_export():
    build_profile.use_profile({"features": {"exports": False}})
    with pytest.raises(BuildFeatureDisabledError):
        client_import_service.export_clients([], "csv")
    with pytest.raises(BuildFeatureDisabledError):
        valuation_report_service.export_estimate_json({"id": 1})


def test_import_switch_blocks_khewat_assignment_import():
    build_profile.use_profile({"features": {"imports": False}})
    with pytest.raises(BuildFeatureDisabledError):
        dc_rate_service.import_khewat_assignments([])


def test_printing_switch_blocks_the_shared_printer_entry_point():
    build_profile.use_profile({"features": {"printing": False}})
    with pytest.raises(BuildFeatureDisabledError):
        valuation_report_service.print_pdf(b"", "test")


def test_area_history_limit_is_enforced_by_the_service(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'area.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(area_history_service, "SessionLocal", isolated)
    build_profile.use_profile({"limits": {"area_calculations": 1}})
    try:
        area_history_service.save_calculation(
            operation="convert",
            input_format="marla",
            inputs={"value": 1},
            settings={"unit": "marla"},
            result="1",
            details="",
        )
        with pytest.raises(BuildLimitError):
            area_history_service.save_calculation(
                operation="convert",
                input_format="marla",
                inputs={"value": 2},
                settings={"unit": "marla"},
                result="2",
                details="",
            )
    finally:
        engine.dispose()


def test_page_scoped_import_switch_only_blocks_that_page():
    build_profile.use_profile({
        "features": {"imports": True},
        "pages": {"valuation": {"features": {"imports": False}}},
    })
    with pytest.raises(BuildFeatureDisabledError) as caught:
        dc_rate_service.import_khewat_assignments([])
    assert "Valuation & Taxes page" in str(caught.value)

    # The FBR Clients page keeps the globally enabled import feature.
    result = client_import_service.import_clients([])
    assert result["created"] == 0


def test_page_scoped_import_limit_is_checked_before_writing():
    build_profile.use_profile({
        "limits": {"import_rows": 0},
        "pages": {"valuation": {"limits": {"import_rows": 1}}},
    })
    with pytest.raises(BuildLimitError) as caught:
        dc_rate_service.import_khewat_assignments([{}, {}])
    assert "at most 1 rows in one import on the Valuation & Taxes page" in str(
        caught.value
    )

    # The same two rows are fine on a page without a stricter limit.
    result = client_import_service.import_clients([
        {"row_number": 1, "problem": "missing name"},
        {"row_number": 2, "problem": "missing name"},
    ])
    assert result["skipped"] == 2


def test_page_scoped_export_switch_only_blocks_that_page():
    build_profile.use_profile({
        "features": {"exports": True},
        "pages": {"valuation": {"features": {"exports": False}}},
    })
    with pytest.raises(BuildFeatureDisabledError) as caught:
        valuation_report_service.export_estimate_json({"id": 1})
    assert "Valuation & Taxes page" in str(caught.value)

    assert b"Client name" in client_import_service.export_clients([], "csv")


def test_page_scoped_area_history_limit_is_enforced(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'area_page.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(area_history_service, "SessionLocal", isolated)
    build_profile.use_profile({
        "limits": {"area_calculations": 0},
        "pages": {"area_calculator": {"limits": {"area_calculations": 1}}},
    })
    try:
        area_history_service.save_calculation(
            operation="convert",
            input_format="marla",
            inputs={"value": 1},
            settings={"unit": "marla"},
            result="1",
            details="",
        )
        with pytest.raises(BuildLimitError) as caught:
            area_history_service.save_calculation(
                operation="convert",
                input_format="marla",
                inputs={"value": 2},
                settings={"unit": "marla"},
                result="2",
                details="",
            )
        assert "Area Calculator page" in str(caught.value)
    finally:
        engine.dispose()


def test_unlimited_profile_does_not_block_area_history(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'area.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(area_history_service, "SessionLocal", isolated)
    try:
        for value in range(3):
            area_history_service.save_calculation(
                operation="convert",
                input_format="marla",
                inputs={"value": value},
                settings={"unit": "marla"},
                result=str(value),
                details="",
            )
    finally:
        engine.dispose()
