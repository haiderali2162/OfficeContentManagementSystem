"""Naqsha Alif document snapshots and print output (NAQ-3).

NAQ-3 stores one Alif snapshot per saved Naqsha khewat. The snapshot is built
only from data already saved on the khewat (location hierarchy, land rows,
owner rows, custom values, totals, and checkage). It does not add official
government fields, rates, or legal rules, and it never rewrites the imported
land/owner rows.

An existing snapshot stays frozen when the khewat is edited or re-saved. The
caller can explicitly refresh it with :func:`create_or_refresh_alif_document`.
"""

from __future__ import annotations

from datetime import datetime
import json
from typing import Any

from sqlalchemy import select

from core.database import SessionLocal
from core.models import NaqshaAlifDocument, utc_now
from services.naqsha_layout_service import (
    build_naqsha_layout_document,
    build_naqsha_pdf,
    naqsha_pdf_filename,
    print_naqsha_pdf,
)
from services.naqsha_service import (
    NaqshaError,
    get_custom_fields,
    get_naqsha_header_templates,
    get_naqsha_preview_defaults,
    get_naqsha_record,
    summarize_naqsha_record,
)

ALIF_DOCUMENT_TYPE = "alif"
ALIF_DOCUMENT_TITLE = "Naqsha Alif"
ALIF_SNAPSHOT_VERSION = 1
ALIF_DISCLAIMER = (
    "Application-generated Alif record built only from saved Naqsha data. "
    "No official government fields, rates, or legal rules are added."
)


def _custom_field_definitions() -> dict[str, list[dict[str, Any]]]:
    return {
        "land": get_custom_fields("land"),
        "owner": get_custom_fields("owner"),
    }


def build_alif_document(
    record: dict[str, Any],
    *,
    custom_fields: dict[str, list[dict[str, Any]]] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the exact-data Alif snapshot for one saved khewat.

    The source ``record`` dictionary is not mutated. Rows keep their saved
    order, identifiers, ``area_text`` values, custom values, and rounding
    snapshot. The document is an application layout, not an official form.
    """
    if not isinstance(record, dict) or record.get("id") is None:
        raise NaqshaError("Save the khewat before creating an Alif document.")
    preview_defaults = get_naqsha_preview_defaults()
    document = build_naqsha_layout_document(
        [summarize_naqsha_record(record)],
        location=record,
        source_note=record.get("source_note") or "",
        totals_unit=preview_defaults["totals_unit"],
        show_totals_unit=bool(preview_defaults["show_totals_unit"]),
        rounding=record.get("rounding") or None,
        custom_fields=custom_fields or _custom_field_definitions(),
        layout="sheet",
        direction=preview_defaults["direction"],
        header_templates=get_naqsha_header_templates(),
        generated_at=generated_at,
    )
    document.update({
        "document_type": ALIF_DOCUMENT_TYPE,
        "snapshot_version": ALIF_SNAPSHOT_VERSION,
        "record_id": int(record["id"]),
        "title": ALIF_DOCUMENT_TITLE,
        "disclaimer": ALIF_DISCLAIMER,
    })
    return document


def _snapshot_payload(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True)


def _document_row_dict(row: NaqshaAlifDocument) -> dict[str, Any]:
    try:
        document = json.loads(row.snapshot_json or "{}")
    except (TypeError, ValueError):
        document = {}
    if not isinstance(document, dict):
        document = {}
    return {
        "id": row.id,
        "record_id": row.record_id,
        "district": row.district,
        "tehsil": row.tehsil,
        "qanoongoi": row.qanoongoi,
        "mauza": row.mauza,
        "khewat_no": row.khewat_no,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        "document": document,
    }


def create_or_refresh_alif_document(
    record_id: int,
    *,
    custom_fields: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Create or refresh the Alif snapshot for one saved khewat."""
    record = get_naqsha_record(record_id)
    if record is None:
        raise NaqshaError(f"Saved khewat {record_id} was not found.")
    document = build_alif_document(record, custom_fields=custom_fields)
    payload = _snapshot_payload(document)
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaAlifDocument).where(
                NaqshaAlifDocument.record_id == record_id
            )
        )
        if row is None:
            row = NaqshaAlifDocument(
                record_id=record_id,
                district=record["district"],
                tehsil=record["tehsil"],
                qanoongoi=record["qanoongoi"],
                mauza=record["mauza"],
                khewat_no=record["khewat_no"],
                snapshot_json=payload,
            )
            session.add(row)
        else:
            row.district = record["district"]
            row.tehsil = record["tehsil"]
            row.qanoongoi = record["qanoongoi"]
            row.mauza = record["mauza"]
            row.khewat_no = record["khewat_no"]
            row.snapshot_json = payload
            # An explicit refresh updates the timestamp even when the
            # regenerated payload happens to be identical.
            row.updated_at = utc_now()
        session.flush()
        return _document_row_dict(row)


def get_alif_document(record_id: int) -> dict[str, Any] | None:
    """Return the saved Alif snapshot for a khewat, if one exists."""
    with SessionLocal() as session:
        row = session.scalar(
            select(NaqshaAlifDocument).where(
                NaqshaAlifDocument.record_id == record_id
            )
        )
        return _document_row_dict(row) if row else None


def delete_alif_document(record_id: int) -> bool:
    """Delete one saved Alif snapshot. True when a row was removed."""
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaAlifDocument).where(
                NaqshaAlifDocument.record_id == record_id
            )
        )
        if row is None:
            return False
        session.delete(row)
    return True


def build_alif_pdf(document: dict[str, Any]) -> bytes:
    """Render one Alif snapshot as a print-ready PDF."""
    return build_naqsha_pdf(document)


def alif_pdf_filename(
    document: dict[str, Any], *, now: datetime | None = None,
) -> str:
    """Build a location-based Alif PDF name without client identity data."""
    return naqsha_pdf_filename(document, now=now, prefix="alif")


def print_alif_pdf(payload: bytes, job_name: str = "alif") -> str:
    """Send an Alif PDF to the Windows default printer."""
    return print_naqsha_pdf(payload, job_name=job_name)
