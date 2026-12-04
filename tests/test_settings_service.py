"""Rate-card appearance settings tests on temporary SQLite databases."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base
from services import settings_service


@pytest.fixture
def settings_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'settings.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated_sessions = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(settings_service, "SessionLocal", isolated_sessions)
    try:
        yield isolated_sessions
    finally:
        engine.dispose()


def test_card_appearance_defaults_when_no_setting_is_stored(settings_database):
    assert settings_service.get_card_appearance() == settings_service.DEFAULT_CARD_APPEARANCE


def test_card_appearance_defaults_when_settings_table_is_missing(
    tmp_path, monkeypatch
):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'empty.sqlite3').as_posix()}"
    )
    isolated_sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(settings_service, "SessionLocal", isolated_sessions)
    try:
        assert (
            settings_service.get_card_appearance()
            == settings_service.DEFAULT_CARD_APPEARANCE
        )
    finally:
        engine.dispose()


def test_card_appearance_round_trip_and_partial_update(settings_database):
    saved = settings_service.set_card_appearance({
        "heading_template": "  {schedule} · {land_type} · {location}  ",
        "background_color": "#fff8e7",
        "border_color": "#c2410c",
        "heading_color": "#7c2d12",
        "body_color": "#1e293b",
    })

    assert saved == {
        "heading_template": "{schedule} · {land_type} · {location}",
        "background_color": "#FFF8E7",
        "border_color": "#C2410C",
        "heading_color": "#7C2D12",
        "body_color": "#1E293B",
    }
    assert settings_service.get_card_appearance() == saved

    partial = settings_service.set_card_appearance({"body_color": "#334155"})
    assert partial["body_color"] == "#334155"
    assert partial["heading_template"] == "{schedule} · {land_type} · {location}"
    assert partial["background_color"] == "#FFF8E7"


def test_card_appearance_validation_rejects_bad_values(settings_database):
    with pytest.raises(settings_service.SettingsError, match="cannot be empty"):
        settings_service.set_card_appearance({"heading_template": "   "})

    with pytest.raises(settings_service.SettingsError, match="Unsupported placeholder"):
        settings_service.set_card_appearance({"heading_template": "{unknown}"})

    with pytest.raises(settings_service.SettingsError, match="unmatched"):
        settings_service.set_card_appearance({"heading_template": "{location"})

    with pytest.raises(settings_service.SettingsError, match="hex colour"):
        settings_service.set_card_appearance({"background_color": "white"})

    assert (
        settings_service.get_card_appearance()
        == settings_service.DEFAULT_CARD_APPEARANCE
    )


def test_reset_card_appearance_restores_and_persists_defaults(settings_database):
    settings_service.set_card_appearance({"background_color": "#000000"})
    reset = settings_service.reset_card_appearance()

    assert reset == settings_service.DEFAULT_CARD_APPEARANCE
    assert settings_service.get_card_appearance() == settings_service.DEFAULT_CARD_APPEARANCE


def test_invalid_stored_fields_fall_back_individually(settings_database):
    settings_service.set_setting(
        settings_service.CARD_APPEARANCE_KEY,
        {
            "heading_template": "{unknown}",
            "background_color": "not-a-colour",
            "border_color": "#123456",
            "heading_color": 12,
        },
    )

    appearance = settings_service.get_card_appearance()
    assert appearance["heading_template"] == "{schedule} · {land_type} schedule · {location}"
    assert appearance["background_color"] == "#FFFFFF"
    assert appearance["border_color"] == "#123456"
    assert appearance["heading_color"] == "#0F172A"
    assert appearance["body_color"] == "#475569"


def test_format_card_heading_uses_default_and_custom_placeholders():
    record = {
        "schedule_type": "fbr",
        "location_name": "Test Mauza",
        "classification": "Residential",
        "property_type": "Residential",
        "district": "Test District",
        "tehsil": "Test Tehsil",
        "mauza": "Test Mauza",
        "land_type": "urban",
        "published_year": 2025,
    }

    assert (
        settings_service.format_card_heading(
            settings_service.DEFAULT_CARD_APPEARANCE["heading_template"], record
        )
        == "FBR · Urban schedule · Test Mauza"
    )
    assert (
        settings_service.format_card_heading(
            "{schedule} · {land_type}: {classification} in {tehsil} ({year})", record
        )
        == "FBR · Urban: Residential in Test Tehsil (2025)"
    )
    assert (
        settings_service.format_card_heading("{unknown}", record)
        == "FBR · Urban schedule · Test Mauza"
    )


def test_cadastral_storage_preference_round_trip(settings_database):
    # Individual storage is the default (developer request); ranges remain
    # selectable but are warned about in the import dialog.
    assert settings_service.get_cadastral_storage_mode() == "individual"
    settings_service.set_cadastral_storage_mode("ranges")
    assert settings_service.get_cadastral_storage_mode() == "ranges"

    with pytest.raises(settings_service.SettingsError):
        settings_service.set_cadastral_storage_mode("columns")


# --------------------------------------------------------------------------
# Card content (chosen fields + formula lines) tests.
# --------------------------------------------------------------------------

def _content_record(**overrides):
    """A DC-rate record shaped like the service output for card rendering."""
    record = {
        "classification": "Commercial",
        "property_type": "Commercial",
        "rate_value": "12500",
        "rate_unit": "per_marla",
        "floor": None,
        "land_type": "urban",
        "district": "Test District",
        "tehsil": "Test Tehsil",
        "qanoongoi": "Qanoongoi A",
        "mauza": "Test Mauza",
        "committee_town": "",
        "revenue_circle": None,
        "property_area": None,
        "hadbast_number": "123",
        "serial_no": "45",
        "square_no": "12",
        "kila_no": "7",
        "khasra_no": "30",
        "published_year": 2025,
        "source_reference": "Sample schedule",
        "effective_from": date(2025, 7, 1),
        "effective_to": None,
        "verification_status": "unverified",
    }
    record.update(overrides)
    return record


def test_card_fields_default_keeps_the_built_in_layout(settings_database):
    saved = settings_service.set_card_fields({"fields": [], "formulas": []})
    assert saved == {"fields": [], "formulas": []}
    # An empty configuration must not render any custom line; the page falls
    # back to its built-in card body.
    assert settings_service.format_card_body_lines(
        _content_record(), saved
    ) == []


def test_card_fields_round_trip_orders_and_deduplicates(settings_database):
    saved = settings_service.set_card_fields({
        "fields": ["rate", "classification", "rate", "mauza"],
        "formulas": [
            {"label": " Per 1 kanal ", "expression": " {rate_value} * 20 "},
        ],
    })
    assert saved["fields"] == ["rate", "classification", "mauza"]
    # Labels are trimmed; the placeholder braces stay in the stored text so
    # the editor shows the user's own wording back.
    assert saved["formulas"] == [
        {"label": "Per 1 kanal", "expression": "{rate_value} * 20"},
    ]
    assert settings_service.get_card_fields() == saved


def test_card_fields_reject_unknown_field(settings_database):
    with pytest.raises(settings_service.SettingsError) as excinfo:
        settings_service.set_card_fields({"fields": ["wazirabad"]})
    assert "Unsupported card field 'wazirabad'" in str(excinfo.value)


def test_card_body_lines_render_chosen_fields_and_formulas(settings_database):
    saved = settings_service.set_card_fields({
        "fields": ["classification", "rate", "mauza", "kila_no"],
        "formulas": [
            {"label": "Per 1 kanal", "expression": "{rate_value} * 20"},
            {"label": "Per kanal (site 1)", "expression": "{rate_value} * 20"},
        ],
    })
    lines = settings_service.format_card_body_lines(
        _content_record(), saved
    )
    assert lines[0] == (
        "Classification: Commercial · Rate (value + unit): "
        "12500 Per marla · Mauza: Test Mauza · Kila no.: 7"
    )
    assert lines[1] == "Per 1 kanal: 250000"
    # Empty record values are skipped instead of printing "Label:".
    blank = settings_service.format_card_body_lines(
        _content_record(mauza="", kila_no=""), saved
    )
    assert "Mauza" not in blank[0] and "Kila no." not in blank[0]


def test_card_formula_results_use_four_decimal_places_only(settings_database):
    saved = settings_service.set_card_fields({
        "formulas": [
            {"label": "Per sq ft", "expression": "{rate_value} / 272.25"},
        ],
    })
    lines = settings_service.format_card_body_lines(
        _content_record(rate_value="12500"), saved
    )
    assert lines[0] == "Per sq ft: 45.9137"


def test_card_formula_rejects_unsafe_or_invalid_expressions(settings_database):
    for bad in (
        "{rate_value} *",
        "1/0",
        "{profile_source}",
        "__import__('os')",
        "'a' * 2",
        "{1, 2} * 3",
        "{rate_value} ** 2",
        "{rate_value} > 100",
    ):
        with pytest.raises(settings_service.SettingsError) as excinfo:
            settings_service.set_card_fields({
                "formulas": [{"label": "X", "expression": bad}],
            })
        assert "Card formula problem" in str(excinfo.value)


def test_card_lines_render_uncomputable_formulas_as_a_placeholder(settings_database):
    saved = settings_service.set_card_fields({
        "formulas": [{"label": "Per 1 kanal", "expression": "{rate_value} * 20"}],
    })
    # A legacy record without a numeric rate value renders a visible gap.
    lines = settings_service.format_card_body_lines(
        _content_record(rate_value=""), saved
    )
    assert lines == ["Per 1 kanal: —"]


def test_invalid_stored_card_fields_fall_back_to_defaults(settings_database):
    from services.settings_service import set_setting
    set_setting(settings_service.CARD_FIELDS_KEY, {"fields": ["not-a-field"]})
    assert settings_service.get_card_fields() == {"fields": [], "formulas": []}


def test_reset_card_fields_restores_the_built_in_layout(settings_database):
    settings_service.set_card_fields({
        "fields": ["rate"],
        "formulas": [{"label": "X", "expression": "{rate_value}"}],
    })
    settings_service.reset_card_fields()
    assert settings_service.get_card_fields() == {"fields": [], "formulas": []}


def test_default_file_location_round_trip_and_clear(settings_database, tmp_path):
    folder = tmp_path / "exports"
    folder.mkdir()

    assert settings_service.get_default_file_location() == ""
    saved = settings_service.set_default_file_location(str(folder))
    assert saved == str(folder.resolve())
    assert settings_service.get_default_file_location() == str(folder.resolve())

    assert settings_service.set_default_file_location("") == ""
    assert settings_service.get_default_file_location() == ""


def test_default_file_location_validation(settings_database, tmp_path):
    file_path = tmp_path / "existing.txt"
    file_path.write_text("test", encoding="utf-8")

    with pytest.raises(settings_service.SettingsError, match="absolute"):
        settings_service.set_default_file_location("relative/folder")
    with pytest.raises(settings_service.SettingsError, match="does not exist"):
        settings_service.set_default_file_location(str(tmp_path / "missing"))
    with pytest.raises(settings_service.SettingsError, match="not a file"):
        settings_service.set_default_file_location(str(file_path))

    assert settings_service.get_default_file_location() == ""


def test_missing_saved_default_folder_is_treated_as_unset(
    settings_database, tmp_path
):
    settings_service.set_setting(
        settings_service.FILE_LOCATION_KEY, str(tmp_path / "moved-away")
    )

    assert settings_service.get_default_file_location() == ""


# --------------------------------------------------------------------------
# Valuation table templates and PDF/print report options.
# --------------------------------------------------------------------------

def test_valuation_table_template_defaults_round_trips_and_resets(settings_database):
    default = settings_service.get_valuation_table_template()
    assert default["id"] == settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    assert default["label"] == settings_service.VALUATION_TABLE_TEMPLATES[
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    ]["label"]

    saved = settings_service.set_valuation_table_template("mint")
    assert saved["id"] == "mint"
    assert saved["header_bg"] == "#0F766E"
    assert settings_service.get_valuation_table_template() == saved

    assert settings_service.reset_valuation_table_template()["id"] == (
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    )


def test_valuation_table_template_rejects_unknown_id(settings_database):
    with pytest.raises(settings_service.SettingsError, match="Unsupported table template"):
        settings_service.set_valuation_table_template("not-a-template")
    assert settings_service.get_valuation_table_template()["id"] == (
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    )


def test_invalid_stored_template_falls_back_to_default(settings_database):
    settings_service.set_setting(settings_service.VALUATION_TABLE_TEMPLATE_KEY, "old")
    assert settings_service.get_valuation_table_template()["id"] == (
        settings_service.DEFAULT_VALUATION_TABLE_TEMPLATE
    )


def test_report_options_round_trip_order_deduplication_and_reset(settings_database):
    saved = settings_service.set_valuation_report_options({
        "sections": ["charges", "fee_comparison", "charges"],
        "charge_columns": ["amount", "charge", "amount"],
        "comparison_columns": ["calculated", "charge"],
    })
    assert saved["sections"] == ["charges", "fee_comparison"]
    assert saved["charge_columns"] == ["amount", "charge"]
    assert saved["comparison_columns"] == ["calculated", "charge"]
    assert settings_service.get_valuation_report_options() == saved

    reset = settings_service.reset_valuation_report_options()
    assert reset == settings_service.DEFAULT_VALUATION_REPORT_OPTIONS
    assert settings_service.get_valuation_report_options() == reset


def test_report_options_reject_unknown_and_empty_selections(settings_database):
    with pytest.raises(settings_service.SettingsError, match="Unsupported"):
        settings_service.set_valuation_report_options({
            "sections": ["not-a-section"],
        })
    with pytest.raises(settings_service.SettingsError, match="at least one"):
        settings_service.set_valuation_report_options({
            "sections": [],
        })
    assert settings_service.get_valuation_report_options() == (
        settings_service.DEFAULT_VALUATION_REPORT_OPTIONS
    )


def test_invalid_stored_report_options_fall_back_field_by_field(settings_database):
    settings_service.set_setting(settings_service.VALUATION_REPORT_KEY, {
        "sections": ["charges"],
        "charge_columns": ["not-a-column"],
        "comparison_columns": ["difference", "difference"],
    })
    options = settings_service.get_valuation_report_options()
    assert options["sections"] == ["charges"]
    assert options["charge_columns"] == (
        settings_service.DEFAULT_VALUATION_REPORT_OPTIONS["charge_columns"]
    )
    assert options["comparison_columns"] == ["difference"]


# --------------------------------------------------------------------------
# Estimate naming / strict reporting preferences (v0.2.28, extended v0.2.29).
# --------------------------------------------------------------------------

def test_estimate_naming_defaults_round_trips_and_resets(settings_database):
    assert settings_service.get_estimate_naming() == (
        settings_service.DEFAULT_ESTIMATE_NAMING
    )
    assert settings_service.get_estimate_naming()[
        "required_identity_fields"
    ] == ["task_no", "waseeka_name"]
    saved = settings_service.set_estimate_naming({
        "strict_mode": True,
        "auto_task_no": False,
        "preset": "custom_task_date",
        "template": "{custom} {task_no} {date}",
        "custom_text": "Deed",
    })
    assert saved["strict_mode"] is True
    assert saved["auto_task_no"] is False
    assert settings_service.get_estimate_naming() == saved

    reset = settings_service.reset_estimate_naming()
    assert reset == settings_service.DEFAULT_ESTIMATE_NAMING


def test_estimate_naming_rejects_unknown_tokens_and_presets(settings_database):
    with pytest.raises(settings_service.SettingsError, match="Unknown naming token"):
        settings_service.set_estimate_naming({"template": "{task_no}-{unknown}"})
    with pytest.raises(settings_service.SettingsError, match="Unsupported"):
        settings_service.set_estimate_naming({"preset": "not-a-preset"})
    with pytest.raises(settings_service.SettingsError, match="at least one naming token"):
        settings_service.set_estimate_naming({"template": "plain text"})
    assert settings_service.get_estimate_naming() == (
        settings_service.DEFAULT_ESTIMATE_NAMING
    )


def test_estimate_naming_required_fields_validate_and_keep_canonical_order(settings_database):
    """v0.2.29: any combination of identity fields may be required."""
    saved = settings_service.set_estimate_naming({
        "required_identity_fields": [
            "client", "waseeka_name", "client", "registry_area",
        ],
    })
    assert saved["required_identity_fields"] == [
        "waseeka_name", "registry_area", "client",
    ]
    assert settings_service.get_estimate_naming() == saved

    with pytest.raises(settings_service.SettingsError, match="Unsupported required identity field"):
        settings_service.set_estimate_naming({
            "required_identity_fields": ["task_no", "unknown"],
        })
    with pytest.raises(settings_service.SettingsError, match="must be a list"):
        settings_service.set_estimate_naming({
            "required_identity_fields": "task_no",
        })
    assert settings_service.get_estimate_naming() == saved


def test_legacy_estimate_naming_keeps_v028_task_only_requirement(settings_database):
    """A saved v0.2.28 policy is not silently given new requirements."""
    settings_service.set_setting(settings_service.VALUATION_NAMING_KEY, {
        "strict_mode": True,
        "auto_task_no": False,
        "preset": "task_only",
        "template": "{task_no}",
        "custom_text": "",
    })
    naming = settings_service.get_estimate_naming()
    assert naming["required_identity_fields"] == ["task_no"]


def test_invalid_stored_estimate_naming_falls_back_to_defaults(settings_database):
    settings_service.set_setting(settings_service.VALUATION_NAMING_KEY, {
        "template": "{not_a_token}",
    })
    assert settings_service.get_estimate_naming() == (
        settings_service.DEFAULT_ESTIMATE_NAMING
    )


def test_format_estimate_template_sanitizes_path_characters():
    rendered = settings_service.format_estimate_template(
        "{custom}_{task_no}_{date}",
        {
            "custom": "Deed/2026",
            "task_no": "12/26",
            "date": "2026-11-27",
        },
    )
    assert rendered == "Deed-2026_12-26_2026-11-27"


# --------------------------------------------------------------------------
# App-wide setup warning preferences (v0.2.30).
# --------------------------------------------------------------------------

def test_setup_warning_settings_defaults_round_trips_and_resets(
    settings_database
):
    assert settings_service.get_setup_warning_settings() == (
        settings_service.DEFAULT_SETUP_WARNING_SETTINGS
    )

    saved = settings_service.set_setup_warning_settings({
        "enabled": False,
        "show_info": False,
        "checks": {"clients": False, "backups": True},
        "ignored_codes": ["no_clients", "no_dc_rates", "no_clients"],
    })
    expected_checks = dict(
        settings_service.DEFAULT_SETUP_WARNING_SETTINGS["checks"]
    )
    expected_checks["clients"] = False
    assert saved == {
        "enabled": False,
        "show_info": False,
        "checks": expected_checks,
        "ignored_codes": ["no_clients", "no_dc_rates"],
    }
    assert settings_service.get_setup_warning_settings() == saved

    reset = settings_service.reset_setup_warning_settings()
    assert reset == settings_service.DEFAULT_SETUP_WARNING_SETTINGS


def test_setup_warning_settings_reject_unknown_checks_and_codes(
    settings_database
):
    with pytest.raises(
        settings_service.SettingsError, match="Unsupported warning check"
    ):
        settings_service.set_setup_warning_settings({
            "checks": {"not_a_check": True},
        })
    with pytest.raises(
        settings_service.SettingsError, match="Unsupported warning code"
    ):
        settings_service.set_setup_warning_settings({
            "ignored_codes": ["not_a_code"],
        })
    with pytest.raises(
        settings_service.SettingsError, match="must be a list"
    ):
        settings_service.set_setup_warning_settings({
            "ignored_codes": "no_clients",
        })
    assert settings_service.get_setup_warning_settings() == (
        settings_service.DEFAULT_SETUP_WARNING_SETTINGS
    )


def test_invalid_stored_warning_settings_fall_back_to_defaults(
    settings_database
):
    settings_service.set_setting(settings_service.SETUP_WARNINGS_KEY, {
        "checks": {"unknown_check": False},
    })

    assert settings_service.get_setup_warning_settings() == (
        settings_service.DEFAULT_SETUP_WARNING_SETTINGS
    )


# --------------------------------------------------------------------------
# FBR Clients one-click copy fields (v0.2.31).
# --------------------------------------------------------------------------

def test_client_copy_fields_defaults_include_email_and_phone(settings_database):
    defaults = settings_service.get_client_copy_fields()
    assert defaults == [
        "cnic", "phone_number", "email", "address", "password",
    ]
    assert defaults == settings_service.DEFAULT_CLIENT_COPY_FIELDS


def test_client_copy_fields_round_trip_orders_and_deduplicates(
    settings_database
):
    saved = settings_service.set_client_copy_fields([
        "password", "email", "name", "email", "phone_number",
    ])
    assert saved == ["name", "phone_number", "email", "password"]
    assert settings_service.get_client_copy_fields() == saved

    # An empty selection is valid: the card simply has no copy buttons.
    assert settings_service.set_client_copy_fields([]) == []


def test_client_copy_fields_reject_unknown_and_wrong_types(settings_database):
    with pytest.raises(
        settings_service.SettingsError, match="Unsupported client copy field"
    ):
        settings_service.set_client_copy_fields(["password_ciphertext"])
    with pytest.raises(
        settings_service.SettingsError, match="must be a list"
    ):
        settings_service.set_client_copy_fields("email")

    assert settings_service.get_client_copy_fields() == (
        settings_service.DEFAULT_CLIENT_COPY_FIELDS
    )


def test_invalid_stored_client_copy_fields_fall_back_to_defaults(
    settings_database
):
    settings_service.set_setting(
        settings_service.CLIENT_COPY_FIELDS_KEY, ["not-a-field"]
    )
    assert settings_service.get_client_copy_fields() == (
        settings_service.DEFAULT_CLIENT_COPY_FIELDS
    )


def test_reset_client_copy_fields_restores_defaults(settings_database):
    settings_service.set_client_copy_fields(["name"])
    assert settings_service.reset_client_copy_fields() == (
        settings_service.DEFAULT_CLIENT_COPY_FIELDS
    )
    assert settings_service.get_client_copy_fields() == (
        settings_service.DEFAULT_CLIENT_COPY_FIELDS
    )


# --------------------------------------------------------------------------
# ATL PSID expiry and archive settings (v0.2.32).
# --------------------------------------------------------------------------

def test_atl_archive_defaults_are_non_destructive(settings_database):
    assert settings_service.get_atl_psid_archive_settings() == (
        settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    )
    assert settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS["enabled"] is False
    assert settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS["retention_days"] == 0


def test_atl_archive_settings_round_trip_preserves_cleanup_time(settings_database):
    settings_service.record_atl_psid_cleanup("2026-11-27T10:00:00+00:00")
    saved = settings_service.set_atl_psid_archive_settings({
        "enabled": True,
        "default_expiry_days": 365,
        "retention_days": 180,
    })
    assert saved["enabled"] is True
    assert saved["last_cleanup_at"] == "2026-11-27T10:00:00+00:00"
    assert settings_service.get_atl_psid_archive_settings() == saved


def test_atl_archive_settings_reject_invalid_values(settings_database):
    with pytest.raises(settings_service.SettingsError, match="whole number"):
        settings_service.set_atl_psid_archive_settings({"default_expiry_days": "30"})
    with pytest.raises(settings_service.SettingsError, match="between 0 and"):
        settings_service.set_atl_psid_archive_settings({"retention_days": -1})
    with pytest.raises(settings_service.SettingsError, match="on or off"):
        settings_service.set_atl_psid_archive_settings({"enabled": "yes"})
    with pytest.raises(settings_service.SettingsError, match="Unsupported"):
        settings_service.set_atl_psid_archive_settings({"unknown": 1})
    assert settings_service.get_atl_psid_archive_settings() == (
        settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    )


def test_invalid_stored_atl_archive_settings_fall_back_and_reset(
    settings_database
):
    settings_service.set_setting(settings_service.ATL_PSID_ARCHIVE_KEY, {
        "enabled": "maybe", "retention_days": -5,
    })
    assert settings_service.get_atl_psid_archive_settings() == (
        settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    )
    settings_service.set_atl_psid_archive_settings({"enabled": True})
    assert settings_service.reset_atl_psid_archive_settings() == (
        settings_service.DEFAULT_ATL_PSID_ARCHIVE_SETTINGS
    )


# --------------------------------------------------------------------------
# FBR Clients date/email format settings (v0.2.57).
# --------------------------------------------------------------------------

def test_client_format_settings_defaults(settings_database):
    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )
    assert (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS["date_format"]
        == "%Y-%m-%d"
    )
    assert (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS["email_domain"]
        == "gmail.com"
    )


def test_client_format_settings_round_trip_and_partial_merge(
    settings_database
):
    saved = settings_service.set_client_format_settings({
        "date_format": "%d-%m-%Y",
        "email_template": "lom.{name}.{cnic_last4}",
        "email_domain": "@yopmail.com",
    })
    assert saved == {
        "date_format": "%d-%m-%Y",
        "email_template": "lom.{name}.{cnic_last4}",
        "email_domain": "yopmail.com",
    }
    assert settings_service.get_client_format_settings() == saved

    # A partial update keeps the values it does not mention.
    updated = settings_service.set_client_format_settings({
        "email_domain": "outlook.com",
    })
    assert updated["date_format"] == "%d-%m-%Y"
    assert updated["email_template"] == "lom.{name}.{cnic_last4}"
    assert updated["email_domain"] == "outlook.com"


def test_client_format_settings_reject_invalid_date_patterns(
    settings_database
):
    with pytest.raises(settings_service.SettingsError, match="one day"):
        settings_service.set_client_format_settings({"date_format": "%d-%Y"})
    with pytest.raises(settings_service.SettingsError, match="supports only"):
        settings_service.set_client_format_settings({
            "date_format": "%d/%m/%Y %H",
        })
    with pytest.raises(
        settings_service.SettingsError, match="cannot be empty"
    ):
        settings_service.set_client_format_settings({"date_format": "  "})
    with pytest.raises(settings_service.SettingsError, match="Unsupported"):
        settings_service.set_client_format_settings({"unknown": "x"})
    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )


def test_client_format_settings_reject_bad_email_template_and_domain(
    settings_database
):
    with pytest.raises(settings_service.SettingsError, match="before @"):
        settings_service.set_client_format_settings({
            "email_template": "ali@gmail.com",
        })
    with pytest.raises(
        settings_service.SettingsError, match="Unsupported email placeholder"
    ):
        settings_service.set_client_format_settings({
            "email_template": "{name}.{unknown}",
        })
    with pytest.raises(
        settings_service.SettingsError, match="unmatched braces"
    ):
        settings_service.set_client_format_settings({
            "email_template": "{name",
        })
    with pytest.raises(settings_service.SettingsError, match="look like"):
        settings_service.set_client_format_settings({
            "email_domain": "not a domain",
        })
    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )


def test_invalid_stored_client_format_fields_fall_back_individually(
    settings_database
):
    settings_service.set_setting(
        settings_service.CLIENT_FORMAT_KEY,
        {
            "date_format": "%d-%m-%Y",
            "email_template": "{bad}",
            "email_domain": "gmail.com",
        },
    )
    loaded = settings_service.get_client_format_settings()
    assert loaded["date_format"] == "%d-%m-%Y"
    assert loaded["email_template"] == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS["email_template"]
    )
    assert loaded["email_domain"] == "gmail.com"


def test_reset_client_format_settings_restores_defaults(settings_database):
    settings_service.set_client_format_settings({
        "date_format": "%d/%m/%Y",
        "email_domain": "yopmail.com",
    })
    assert settings_service.reset_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )
    assert settings_service.get_client_format_settings() == (
        settings_service.DEFAULT_CLIENT_FORMAT_SETTINGS
    )
