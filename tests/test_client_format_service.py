"""Client date formatting and e-mail auto-generation tests (v0.2.57)."""

from datetime import date

import pytest

from services import client_format_service
from services.client_format_service import (
    ClientFormatError,
    client_date_hint,
    describe_client_date_format,
    format_client_date,
    generate_client_email,
    parse_client_date,
)


@pytest.fixture
def default_formats(monkeypatch):
    """Use the built-in formats without reading the office database."""
    monkeypatch.setattr(
        client_format_service,
        "get_client_format_settings",
        lambda: {
            "date_format": "%Y-%m-%d",
            "email_template": "{name}.{cnic_last4}",
            "email_domain": "gmail.com",
        },
    )


def test_describe_and_format_client_date(default_formats):
    assert describe_client_date_format("%d-%m-%Y") == "DD-MM-YYYY"
    assert describe_client_date_format("%d/%m/%Y") == "DD/MM/YYYY"
    assert format_client_date(date(2026, 12, 4)) == "2026-12-04"
    assert (
        format_client_date(date(2026, 12, 4), pattern="%d/%m/%Y")
        == "04/12/2026"
    )
    assert format_client_date(None) == ""
    assert format_client_date("") == ""
    # A legacy free-text value is returned unchanged rather than failing.
    assert format_client_date("not a date") == "not a date"


def test_client_date_hint_uses_the_configured_pattern(default_formats):
    hint = client_date_hint("%d-%m-%Y")
    assert hint.startswith("e.g. ")
    assert hint.count("-") == 2


def test_parse_client_date_accepts_configured_iso_and_timestamps(
    default_formats,
):
    assert parse_client_date("2026-12-04") == date(2026, 12, 4)
    assert (
        parse_client_date("04-12-2026", pattern="%d-%m-%Y")
        == date(2026, 12, 4)
    )
    # ISO remains accepted even when another display pattern is configured.
    assert (
        parse_client_date("2026-12-04", pattern="%d-%m-%Y")
        == date(2026, 12, 4)
    )
    assert parse_client_date("2026-12-04 00:00:00") == date(2026, 12, 4)
    assert parse_client_date("") is None


def test_parse_client_date_reports_the_configured_format(default_formats):
    with pytest.raises(ClientFormatError) as excinfo:
        parse_client_date(
            "31/31/2026", "CNIC expiry date", pattern="%d-%m-%Y"
        )
    message = str(excinfo.value)
    assert "CNIC expiry date" in message
    assert "DD-MM-YYYY" in message


def test_generate_client_email_uses_name_and_cnic_digits(default_formats):
    email = generate_client_email(
        name="Ali Raza",
        father_name="Muhammad Raza",
        referred_by="Model Town Office",
        cnic="35201-1234567-1",
    )
    assert email == "ali.raza.5671@gmail.com"


def test_generate_client_email_supports_all_documented_placeholders(
    default_formats,
):
    template = (
        "{name}_{father_name}_{referred_by}_"
        "{cnic}_{cnic_first5}_{cnic_last6}_{cnic_last4}_{cnic_last3}"
    )
    email = generate_client_email(
        name="Sara Khan",
        father_name="Khan",
        referred_by="Office",
        cnic="3520112345671",
        template=template,
        domain="yopmail.com",
    )
    local = email.split("@", 1)[0]
    assert email.endswith("@yopmail.com")
    assert "sara.khan" in local
    assert "3520112345671" in local  # full CNIC digits
    assert "35201" in local  # first five digits
    assert "345671" in local  # last six digits
    assert "5671" in local  # last four digits
    assert "671" in local  # last three digits


def test_generate_client_email_keeps_fixed_template_text(default_formats):
    email = generate_client_email(
        name="Ali",
        cnic="35201-1234567-1",
        template="lom-{cnic_last4}",
        domain="outlook.com",
    )
    assert email == "lom-5671@outlook.com"


def test_generate_client_email_requires_name_or_cnic(default_formats):
    with pytest.raises(
        ClientFormatError, match="Enter a client name or CNIC"
    ):
        generate_client_email(
            template="{name}.{cnic_last4}", domain="gmail.com"
        )


def test_generate_client_email_rejects_unknown_placeholder(default_formats):
    with pytest.raises(ClientFormatError):
        generate_client_email(
            name="Ali", template="{unknown}", domain="gmail.com"
        )
