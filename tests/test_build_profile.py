"""Build-profile core tests (v0.2.80)."""

from __future__ import annotations

import json

import pytest

from core import build_profile
from core import security_flags


@pytest.fixture(autouse=True)
def reset_profile():
    build_profile.reset_profile_cache()
    yield
    build_profile.reset_profile_cache()


def test_default_profile_allows_everything():
    profile = build_profile.default_profile()
    assert set(profile["pages"]) == set(build_profile.PAGE_KEYS)
    assert all(mode == "normal" for mode in profile["pages"].values())
    assert all(profile["features"].values())
    assert all(value == 0 for value in profile["limits"].values())
    assert all(value == 0 for value in profile["cooldowns"].values())


def test_normalize_fills_missing_and_accepts_friendly_values():
    profile = build_profile.normalize_profile({
        "profile_name": "  Client A  ",
        "application": {"show_locked_pages_in_navigation": "no"},
        "pages": {"clients": "LOCKED", "naqsha": "hidden"},
        "features": {"exports": "false", "printing": 0},
        "limits": {"clients": "25"},
    })
    assert profile["profile_name"] == "Client A"
    assert profile["application"]["show_locked_pages_in_navigation"] is False
    assert profile["pages"]["clients"] == "locked"
    assert profile["pages"]["naqsha"] == "hidden"
    assert profile["pages"]["dashboard"] == "normal"
    assert profile["features"]["exports"] is False
    assert profile["features"]["printing"] is False
    assert profile["features"]["imports"] is True
    assert profile["limits"]["clients"] == 25
    assert profile["limits"]["import_rows"] == 0


def test_unknown_names_and_bad_values_are_rejected():
    with pytest.raises(build_profile.BuildProfileError) as caught:
        build_profile.normalize_profile({
            "page": {},
            "pages": {"dashbord": "normal", "clients": "sometimes"},
            "features": {"teleport": True},
            "limits": {"clients": -1, "import_rows": "many"},
        })
    message = str(caught.value)
    assert "Unknown top-level option(s): page" in message
    assert "Unknown page(s): dashbord" in message
    assert 'pages.clients must be "normal", "locked", or "hidden".' in message
    assert "Unknown feature(s): teleport" in message
    assert "limits.clients cannot be negative." in message
    assert "limits.import_rows must be a whole number" in message


def test_page_objects_accept_feature_and_limit_overrides():
    profile = build_profile.normalize_profile({
        "pages": {
            "valuation": {
                "mode": "normal",
                "features": {"imports": False, "exports": True},
                "limits": {"import_rows": "5000"},
            },
            "clients": {"mode": "locked"},
        }
    })
    assert profile["pages"]["valuation"] == {
        "mode": "normal",
        "features": {"imports": False, "exports": True},
        "limits": {"import_rows": 5000},
    }
    # An object without overrides stays equivalent to the short form.
    assert profile["pages"]["clients"] == "locked"
    assert profile["pages"]["dashboard"] == "normal"


def test_page_objects_reject_unknown_options_and_bad_values():
    with pytest.raises(build_profile.BuildProfileError) as caught:
        build_profile.normalize_profile({
            "pages": {
                "valuation": {
                    "mode": "open",
                    "features": {"private_data": True, "backup": False},
                    "limits": {"import_rows": -1, "dragons": 2},
                    "colour": "blue",
                },
                "clients": 5,
            },
            "cooldowns": {"area_calculation_seconds": -5, "hourly": 60},
        })
    message = str(caught.value)
    assert 'pages.valuation.mode must be "normal", "locked", or "hidden".' in message
    assert "Unknown pages.valuation option(s): colour" in message
    assert "Unknown pages.valuation feature(s): backup, private_data" in message
    assert "Unknown pages.valuation limit(s): dragons" in message
    assert "pages.clients must be" in message
    assert "cooldowns.area_calculation_seconds cannot be negative." in message
    assert "Unknown cooldown(s): hourly" in message


def test_page_available_only_for_normal_pages():
    build_profile.use_profile({
        "pages": {
            "clients": {"mode": "locked"},
            "naqsha": "hidden",
            "valuation": "normal",
        }
    })
    assert build_profile.page_available("clients") is False
    assert build_profile.page_available("naqsha") is False
    assert build_profile.page_available("valuation") is True
    assert build_profile.page_available("dashboard") is True


def test_page_feature_override_can_only_restrict_globally_enabled_features():
    build_profile.use_profile({
        "features": {"imports": True, "exports": True},
        "pages": {
            "valuation": {
                "features": {"imports": False},
            }
        },
    })
    assert build_profile.feature_enabled("imports") is True
    assert build_profile.feature_enabled("imports", "valuation") is False
    assert build_profile.feature_enabled("imports", "clients") is True
    assert build_profile.feature_enabled("exports", "valuation") is True

    # A page cannot re-enable a globally disabled feature.
    build_profile.use_profile({
        "features": {"exports": False},
        "pages": {"valuation": {"features": {"exports": True}}},
    })
    assert build_profile.feature_enabled("exports", "valuation") is False


def test_page_limits_only_make_the_global_limit_stricter():
    build_profile.use_profile({
        "limits": {"import_rows": 100},
        "pages": {
            "valuation": {"limits": {"import_rows": 5000}},
            "clients": {"limits": {"import_rows": 10}},
        },
    })
    assert build_profile.limit("import_rows") == 100
    # A page value above the global value is ignored.
    assert build_profile.limit("import_rows", "valuation") == 100
    assert build_profile.limit("import_rows", "clients") == 10

    build_profile.use_profile({
        "limits": {"import_rows": 0},
        "pages": {"valuation": {"limits": {"import_rows": 5000}}},
    })
    assert build_profile.limit("import_rows") == 0
    assert build_profile.limit("import_rows", "valuation") == 5000

    build_profile.use_profile({
        "limits": {"import_rows": 10},
        "pages": {"valuation": {"limits": {"import_rows": 0}}},
    })
    assert build_profile.limit("import_rows", "valuation") == 10


def test_cooldowns_normalize_and_report_action_seconds():
    profile = build_profile.normalize_profile({
        "cooldowns": {
            "area_calculation_seconds": "600",
            "valuation_estimate_seconds": 0,
        }
    })
    assert profile["cooldowns"] == {
        "area_calculation_seconds": 600,
        "valuation_estimate_seconds": 0,
    }
    build_profile.use_profile(profile)
    assert build_profile.cooldown_seconds("area_calculation") == 600
    assert build_profile.cooldown_seconds("area_calculation_seconds") == 600
    assert build_profile.cooldown_seconds("valuation_estimate") == 0
    assert build_profile.cooldown_seconds("unknown_action") == 0


def test_page_visibility_and_lock_modes():
    build_profile.use_profile({
        "profile_name": "test",
        "application": {"show_locked_pages_in_navigation": True},
        "pages": {
            "clients": "hidden",
            "naqsha": "locked",
            "valuation": "normal",
        },
    })
    assert build_profile.page_visible("clients") is False
    assert build_profile.page_locked("clients") is False
    assert build_profile.page_visible("naqsha") is True
    assert build_profile.page_locked("naqsha") is True
    assert build_profile.page_visible("valuation") is True
    assert build_profile.page_mode("unknown") == "normal"


def test_locked_pages_can_be_removed_from_the_sidebar():
    build_profile.use_profile({
        "application": {"show_locked_pages_in_navigation": False},
        "pages": {"naqsha": "locked"},
    })
    assert build_profile.page_locked("naqsha") is True
    assert build_profile.page_visible("naqsha") is False


def test_require_feature_and_limits():
    build_profile.use_profile({
        "profile_name": "limited",
        "features": {"exports": False},
        "limits": {"clients": 2, "import_rows": 3},
    })
    with pytest.raises(build_profile.BuildFeatureDisabledError) as caught:
        build_profile.require_feature("exports")
    assert "File exports and generated PDFs is disabled" in str(caught.value)

    build_profile.enforce_limit("clients", 1)  # below the limit: allowed
    with pytest.raises(build_profile.BuildLimitError):
        build_profile.enforce_limit("clients", 2)
    with pytest.raises(build_profile.BuildLimitError):
        build_profile.enforce_limit("clients", 99)

    build_profile.check_import_rows(3)
    with pytest.raises(build_profile.BuildLimitError):
        build_profile.check_import_rows(4)


def test_zero_limits_are_unlimited():
    build_profile.use_profile({"limits": {"clients": 0, "import_rows": 0}})
    build_profile.enforce_limit("clients", 10_000)
    build_profile.check_import_rows(1_000_000)


def test_profile_file_round_trip(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({
        "profile_name": "round-trip",
        "pages": {"clients": "hidden"},
        "features": {"backup": False},
        "limits": {"clients": 10},
    }), encoding="utf-8")
    profile = build_profile.read_profile_file(path)
    assert profile["profile_name"] == "round-trip"
    assert profile["pages"]["clients"] == "hidden"
    assert profile["features"]["backup"] is False
    assert profile["limits"]["clients"] == 10


def test_profile_file_errors_are_readable(tmp_path):
    missing = tmp_path / "missing.json"
    with pytest.raises(build_profile.BuildProfileError) as caught:
        build_profile.read_profile_file(missing)
    assert "Could not read the build profile" in str(caught.value)

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(build_profile.BuildProfileError) as caught:
        build_profile.read_profile_file(broken)
    assert "is not valid JSON" in str(caught.value)


def test_describe_names_pages_features_and_limits():
    build_profile.use_profile({"profile_name": "summary"})
    lines = build_profile.describe()
    assert lines[0] == "Profile: summary"
    assert any("page clients: normal" in line for line in lines)
    assert any("feature printing: on" in line for line in lines)
    assert any("limit clients: unlimited" in line for line in lines)
    assert any("cooldown area_calculation_seconds: off" in line for line in lines)


def test_describe_renders_page_overrides_and_cooldowns():
    build_profile.use_profile({
        "profile_name": "preset",
        "pages": {"valuation": {
            "mode": "normal",
            "features": {"imports": False},
            "limits": {"import_rows": 5000},
        }},
        "cooldowns": {"area_calculation_seconds": 600},
    })
    lines = build_profile.describe()
    assert any("page valuation: normal" in line for line in lines)
    assert "    imports: OFF" in lines
    assert "    limit import_rows: 5000" in lines
    assert any("cooldown area_calculation_seconds: 600s" in line for line in lines)


def test_security_lock_can_be_disabled_by_profile(monkeypatch):
    monkeypatch.delenv("LANDOFFICE_NO_SECURITY", raising=False)
    monkeypatch.setattr(security_flags.sys, "frozen", False, raising=False)
    build_profile.use_profile({"features": {"security_lock": False}})
    assert security_flags.security_enabled() is False

    build_profile.use_profile({"features": {"security_lock": True}})
    assert security_flags.security_enabled() is True
