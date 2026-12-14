"""Build-profile action cooldown service (v0.2.81)."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core import build_profile
from core.build_profile import BuildCooldownError
from core.database import Base
from services import build_cooldown_service, settings_service


@pytest.fixture(autouse=True)
def reset_profile():
    build_profile.reset_profile_cache()
    yield
    build_profile.reset_profile_cache()


@pytest.fixture
def memory_settings(monkeypatch):
    """Replace the app_settings backend with a dict for deterministic clocks."""
    store: dict[str, object] = {}

    def fake_get(key, default=None):
        return store.get(key, default)

    def fake_set(key, value):
        store[key] = value

    monkeypatch.setattr(build_cooldown_service, "get_setting", fake_get)
    monkeypatch.setattr(build_cooldown_service, "set_setting", fake_set)
    return store


def test_zero_cooldown_is_a_noop(memory_settings):
    build_profile.use_profile({"cooldowns": {"area_calculation_seconds": 0}})
    assert build_cooldown_service.remaining_seconds("area_calculation", now=1000) == 0
    build_cooldown_service.check_cooldown("area_calculation", now=1000)
    build_cooldown_service.record_cooldown("area_calculation", now=1000)
    assert memory_settings == {}


def test_record_and_wait_cycle(memory_settings):
    build_profile.use_profile({"cooldowns": {"area_calculation_seconds": 600}})
    build_cooldown_service.record_cooldown("area_calculation", now=1000)
    assert build_cooldown_service.remaining_seconds(
        "area_calculation", now=1000
    ) == 600
    assert build_cooldown_service.remaining_seconds(
        "area_calculation", now=1300
    ) == 300
    with pytest.raises(BuildCooldownError) as caught:
        build_cooldown_service.check_cooldown("area_calculation", now=1300)
    assert "Area Calculator calculation is limited" in str(caught.value)
    assert "5 minutes" in str(caught.value)

    # Once the wait has elapsed, the action is allowed again.
    assert build_cooldown_service.remaining_seconds(
        "area_calculation", now=1600
    ) == 0
    build_cooldown_service.check_cooldown("area_calculation", now=1600)


def test_check_does_not_start_the_clock(memory_settings):
    build_profile.use_profile({"cooldowns": {"valuation_estimate_seconds": 600}})
    build_cooldown_service.check_cooldown("valuation_estimate", now=1000)
    assert memory_settings == {}
    assert build_cooldown_service.remaining_seconds(
        "valuation_estimate", now=1000
    ) == 0


def test_clock_moving_backwards_does_not_lock_the_user_out(memory_settings):
    build_profile.use_profile({"cooldowns": {"valuation_estimate_seconds": 600}})
    build_cooldown_service.record_cooldown("valuation_estimate", now=2000)
    assert build_cooldown_service.remaining_seconds(
        "valuation_estimate", now=1000
    ) == 0


def test_invalid_stored_timestamp_is_ignored(memory_settings):
    build_profile.use_profile({"cooldowns": {"valuation_estimate_seconds": 600}})
    memory_settings[build_cooldown_service._setting_key("valuation_estimate")] = "not-a-time"
    assert build_cooldown_service.remaining_seconds(
        "valuation_estimate", now=1000
    ) == 0


def test_clear_cooldown_removes_the_recorded_time(memory_settings):
    build_profile.use_profile({"cooldowns": {"area_calculation_seconds": 600}})
    build_cooldown_service.record_cooldown("area_calculation", now=1000)
    build_cooldown_service.clear_cooldown("area_calculation")
    assert build_cooldown_service.remaining_seconds(
        "area_calculation", now=1000
    ) == 0


def test_format_wait_uses_readable_minutes_and_seconds():
    assert build_cooldown_service.format_wait(600) == "10 minutes"
    assert build_cooldown_service.format_wait(61) == "1 minute 1 second"
    assert build_cooldown_service.format_wait(59) == "59 seconds"
    assert build_cooldown_service.format_wait(0) == "0 seconds"


def test_cooldown_state_persists_in_the_settings_table(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'cooldown.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(settings_service, "SessionLocal", isolated)
    build_profile.use_profile({"cooldowns": {"area_calculation_seconds": 600}})
    try:
        build_cooldown_service.record_cooldown("area_calculation", now=1234)
        assert settings_service.get_setting(
            build_cooldown_service._setting_key("area_calculation")
        ) == 1234
        assert build_cooldown_service.remaining_seconds(
            "area_calculation", now=1234
        ) == 600
    finally:
        engine.dispose()
