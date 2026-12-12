"""Shared PDF top-heading and heading-template tests (v0.2.73)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.database import Base
from services import naqsha_pdf_service as pdf
from services import settings_service


@pytest.fixture
def settings_database(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'pdf_heading.sqlite3').as_posix()}"
    )
    Base.metadata.create_all(engine)
    isolated = sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(settings_service, "SessionLocal", isolated)
    try:
        yield isolated
    finally:
        engine.dispose()


def test_normalize_pdf_title_settings_defaults_and_caps():
    assert pdf.normalize_pdf_title(None) == ""
    assert pdf.normalize_pdf_title("  Office copy  ") == "Office copy"
    assert len(pdf.normalize_pdf_title("x" * 400)) == pdf.MAX_PDF_TITLE_LENGTH

    assert pdf.normalize_pdf_title_settings(None) == {
        "pdf_title": "",
        "pdf_show_title": True,
    }
    assert pdf.normalize_pdf_title_settings({
        "pdf_title": "  Office Bay  ",
        "pdf_show_title": "no",
    }) == {"pdf_title": "Office Bay", "pdf_show_title": False}
    assert pdf.normalize_pdf_title_settings({
        "pdf_title": 123,
        "pdf_show_title": "yes",
    }) == {"pdf_title": "123", "pdf_show_title": True}


def test_heading_templates_round_trip_and_replace(settings_database):
    assert pdf.get_heading_templates() == []

    saved = pdf.save_heading_template(
        "Office A",
        title="  Naqsha copy  ",
        show_title=False,
        headings={
            "owner_name": {"en": "Owner", "ur": "مالک"},
            "status": "State",
            "empty": {"en": "", "ur": ""},
            "bad": 5,
        },
    )
    assert len(saved) == 1
    template = saved[0]
    assert template["name"] == "Office A"
    assert template["title"] == "Naqsha copy"
    assert template["show_title"] is False
    assert template["headings"] == {
        "owner_name": {"en": "Owner", "ur": "مالک"},
        "status": {"en": "State", "ur": ""},
    }

    # Saving the same name with different case replaces the first template.
    saved = pdf.save_heading_template("office a", title="Second copy")
    assert len(saved) == 1
    assert saved[0]["title"] == "Second copy"

    assert pdf.delete_heading_template("OFFICE A") == []
    assert pdf.get_heading_templates() == []


def test_save_heading_template_requires_a_name(settings_database):
    with pytest.raises(ValueError):
        pdf.save_heading_template("   ")


def test_normalize_heading_templates_drops_invalid_and_duplicates():
    normalised = pdf.normalize_heading_templates([
        None,
        {"name": ""},
        {"name": "A"},
        {"name": "a", "title": "should be ignored"},
        {
            "name": "B",
            "title": "y" * 400,
            "show_title": "on",
            "headings": "not-a-map",
        },
    ])
    assert [item["name"] for item in normalised] == ["A", "B"]
    assert normalised[0]["title"] == ""
    assert len(normalised[1]["title"]) == pdf.MAX_PDF_TITLE_LENGTH
    assert normalised[1]["show_title"] is True
    assert normalised[1]["headings"] == {}


def test_apply_heading_template_merges_labels_without_dropping_current():
    current = {
        "owner_name": {"en": "Old owner", "ur": "پرانا مالک"},
        "status": {"en": "Status", "ur": "حالت"},
    }
    template = {
        "headings": {
            "owner_name": {"en": "New owner", "ur": "نیا مالک"},
            "wanda_no": {"en": "Wanda", "ur": "وندہ"},
        },
    }
    merged = pdf.apply_heading_template(template, current)
    assert merged["owner_name"] == {"en": "New owner", "ur": "نیا مالک"}
    assert merged["status"] == {"en": "Status", "ur": "حالت"}
    assert merged["wanda_no"] == {"en": "Wanda", "ur": "وندہ"}

    assert pdf.apply_heading_template(None, current) == current
    assert pdf.apply_heading_template({}, None) == {}


def test_bay_and_jeem_settings_store_title_options():
    from services import naqsha_bay_service as bay
    from services import naqsha_jeem_service as jeem

    for normalise in (
        bay.normalize_bay_settings, jeem.normalize_jeem_settings,
    ):
        defaults = normalise({})
        assert defaults["pdf_title"] == ""
        assert defaults["pdf_show_title"] is True

        saved = normalise({
            "pdf_title": "  Office copy  ",
            "pdf_show_title": "off",
        })
        assert saved["pdf_title"] == "Office copy"
        assert saved["pdf_show_title"] is False

    assert bay.document_title({"pdf_title": "Custom Bay"}) == "Custom Bay"
    assert bay.document_title({}) == bay.BAY_TITLE
    assert jeem.document_title({"pdf_title": "Custom Jeem"}) == "Custom Jeem"
    assert jeem.document_title({}) == jeem.JEEM_TITLE

