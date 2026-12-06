"""Naqsha Jeem: manual Wanda partition plans and snapshots (NAQ-9A).

Jeem is a Patwari working form. It starts from the owners and land rows already
saved in the khewat and records how the khewat is divided into two or more
Wandas. One land parcel may be split across Wandas (for example Killa 1 becomes
1/1 and 1/2), but the split parts must add back to the original parcel.

The service stores an editable draft plan and can freeze it into a separate
snapshot. It validates, but never guesses, the following:

* each Wanda's owner ownership total must equal its land-area total;
* all Wandas together must equal the khewat totals;
* an owner's remaining ownership for each Wanda is the original Alif ownership
  minus the amount already assigned in earlier Wandas. Per-row over-limit use
  is blocked when ``enforce_ownership_limit`` is on, unless that owner row
  carries the user's explicit override;
* split parts must equal the original land row area.

No official government form content, rate, or legal rule is added.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

from sqlalchemy import select

from core.area_engine import AreaSettings, LandArea
from core.database import SessionLocal
from core.models import (
    NaqshaJeemPlan,
    NaqshaJeemSnapshot,
    NaqshaJeemWanda,
    NaqshaJeemWandaLandPart,
    NaqshaJeemWandaOwner,
    utc_now,
)
from services import naqsha_service
from services.settings_service import get_setting, set_setting

JEEM_SETTINGS_KEY = "naqsha.jeem.settings"
JEEM_DOCUMENT_TYPE = "jeem"
JEEM_SNAPSHOT_VERSION = 2
JEEM_TITLE = "Naqsha Jeem"
MINIMUM_WANDAS = 2

# v0.2.65: the screen can show remaining areas and live totals in the same
# units as the rest of the Naqsha pages. ``kmf`` is the familiar Patwari
# Kanal-Marla-Feet notation; the other keys mirror ``naqsha_service.AREA_UNITS``.
JEEM_AREA_FORMATS = ("kmf", "marla", "square_feet", "kanal", "sarsahi")
JEEM_AREA_FORMAT_LABELS = {
    "kmf": "Kanal-Marla-Feet (K-M-F)",
    "marla": "Marla",
    "square_feet": "Square feet",
    "kanal": "Kanal",
    "sarsahi": "Sarsahi",
}
_AREA_SETTINGS = AreaSettings()

JEEM_HEADING_DEFAULTS: dict[str, dict[str, str]] = {
    "wanda_no": {"en": "Wanda no.", "ur": "وندہ نمبر"},
    "wanda_name": {"en": "Wanda name", "ur": "وندہ کا نام"},
    "owner_name": {"en": "Owner name", "ur": "مالک کا نام"},
    "ownership_area": {"en": "Ownership area", "ur": "ملکیت رقبہ"},
    "share": {"en": "Share", "ur": "حصہ"},
    "square_no": {"en": "Square no.", "ur": "مربع نمبر"},
    "killa_no": {"en": "Killa no.", "ur": "کلا نمبر"},
    "part_label": {"en": "Part", "ur": "حصہ کلا"},
    "land_type": {"en": "Land type", "ur": "قسم اراضی"},
    "land_area": {"en": "Land area", "ur": "رقبہ"},
    "owner_total": {"en": "Wanda ownership total", "ur": "وندہ ملکیت کل"},
    "land_total": {"en": "Wanda land total", "ur": "وندہ رقبہ کل"},
    "difference": {"en": "Difference", "ur": "فرق"},
    "checkage": {"en": "Checkage", "ur": "چیکج"},
    "grand_owner_total": {
        "en": "All-wanda ownership", "ur": "تمام وندہ ملکیت",
    },
    "grand_land_total": {"en": "All-wanda land", "ur": "تمام وندہ رقبہ"},
    "khewat_total": {"en": "Khewat total", "ur": "کھیوٹ کل"},
    "notes": {"en": "Notes", "ur": "نوٹ"},
}

DEFAULT_JEEM_SETTINGS = {
    # One owner may appear in more than one Wanda. The developer asked for a
    # setting/checkbox because that is not always allowed.
    "allow_multi_wanda_owners": True,
    # Restrict an owner from receiving more ownership across Wandas than the
    # owner's original Alif ownership. This is the developer's requested default.
    "enforce_ownership_limit": True,
    "heading_language": "urdu",
    "headings": JEEM_HEADING_DEFAULTS,
    # v0.2.65: display unit for remaining areas and live totals on screen.
    # Saved PDF/Excel totals keep their existing decimal-marla wording.
    "area_format": "kmf",
}
HEADING_LANGUAGES = ("urdu", "english", "both")

_MAX_LABEL_LENGTH = 120
_MAX_URDU_LABEL_LENGTH = 200
_MAX_WANDA_NO_LENGTH = 50
_MAX_WANDA_NAME_LENGTH = 200
_MAX_PART_LABEL_LENGTH = 50


class NaqshaJeemError(naqsha_service.NaqshaError):
    """Raised when a Jeem plan or settings entry cannot be used."""


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _normalize_headings(raw: Any) -> dict[str, dict[str, str]]:
    source = raw if isinstance(raw, dict) else {}
    result: dict[str, dict[str, str]] = {}
    for key, defaults in JEEM_HEADING_DEFAULTS.items():
        entry = source.get(key)
        if isinstance(entry, str):
            entry = {"en": entry, "ur": ""}
        if not isinstance(entry, dict):
            result[key] = dict(defaults)
            continue
        english = str(entry.get("en") or defaults["en"]).strip()
        urdu = str(entry.get("ur") or defaults["ur"]).strip()
        result[key] = {
            "en": english[:_MAX_LABEL_LENGTH] or defaults["en"],
            "ur": urdu[:_MAX_URDU_LABEL_LENGTH] or defaults["ur"],
        }
    return result


def normalize_jeem_settings(raw: Any = None) -> dict[str, Any]:
    """Validate Jeem settings without inventing official form labels."""
    source = raw if isinstance(raw, dict) else {}
    defaults = DEFAULT_JEEM_SETTINGS
    language = str(source.get("heading_language") or defaults["heading_language"])
    if language not in HEADING_LANGUAGES:
        language = defaults["heading_language"]
    area_format = str(
        source.get("area_format") or defaults["area_format"]
    ).strip().lower()
    if area_format not in JEEM_AREA_FORMATS:
        area_format = defaults["area_format"]
    return {
        "allow_multi_wanda_owners": _as_bool(
            source.get("allow_multi_wanda_owners"),
            bool(defaults["allow_multi_wanda_owners"]),
        ),
        "enforce_ownership_limit": _as_bool(
            source.get("enforce_ownership_limit"),
            bool(defaults["enforce_ownership_limit"]),
        ),
        "heading_language": language,
        "headings": _normalize_headings(source.get("headings")),
        "area_format": area_format,
    }


def get_jeem_settings() -> dict[str, Any]:
    """Return saved Jeem settings, falling back to safe built-in labels."""
    return normalize_jeem_settings(
        get_setting(JEEM_SETTINGS_KEY, DEFAULT_JEEM_SETTINGS)
    )


def set_jeem_settings(values: Any) -> dict[str, Any]:
    """Validate and persist Jeem settings in the additive app_settings table."""
    normalized = normalize_jeem_settings(values)
    set_setting(JEEM_SETTINGS_KEY, normalized)
    return normalized


def reset_jeem_settings() -> dict[str, Any]:
    """Restore the built-in Jeem settings and Urdu/English heading defaults."""
    return set_jeem_settings(DEFAULT_JEEM_SETTINGS)


def heading_for(key: str, settings: dict[str, Any] | None = None) -> str:
    """Return one heading in the selected language (never an empty string)."""
    settings = settings or get_jeem_settings()
    headings = settings.get("headings") if isinstance(settings, dict) else {}
    entry = (headings or {}).get(key) or JEEM_HEADING_DEFAULTS.get(key, {})
    language = settings.get("heading_language", "urdu")
    if language == "english":
        return str(entry.get("en") or JEEM_HEADING_DEFAULTS.get(key, {}).get("en", key))
    if language == "both":
        english = str(entry.get("en") or "")
        urdu = str(entry.get("ur") or "")
        if english and urdu and english != urdu:
            return f"{urdu} / {english}"
        return urdu or english or key
    return str(entry.get("ur") or JEEM_HEADING_DEFAULTS.get(key, {}).get("ur", key))


# ---------------------------------------------------------------------------
# Decimal helpers
# ---------------------------------------------------------------------------

def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise NaqshaJeemError("A Jeem numeric value cannot be a boolean.")
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NaqshaJeemError(f"'{value}' is not a valid number.") from exc
    if not result.is_finite():
        raise NaqshaJeemError(f"'{value}' is not a finite number.")
    return result


def _decimal_text(value: Decimal | None) -> str:
    if value is None:
        return ""
    return f"{value.normalize():f}"


def _sum_values(values: list[Decimal | None]) -> Decimal | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present, Decimal("0"))


def _ratio_text(numerator: Decimal | None, denominator: Decimal | None) -> str:
    """Render ownership / wanda-land-total as an exact readable fraction."""
    if numerator is None or denominator is None or denominator == 0:
        return ""
    ratio = Fraction(numerator) / Fraction(denominator)
    return f"{ratio.numerator}/{ratio.denominator}"


def _parse_area(raw: Any, label: str) -> Decimal | None:
    try:
        return naqsha_service.parse_area_marla(raw)
    except naqsha_service.NaqshaError as exc:
        raise NaqshaJeemError(f"{label}: {exc}") from exc


def _lenient_area(raw: Any) -> Decimal | None:
    """Parse an optional draft area, treating blank/invalid text as absent."""
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return naqsha_service.parse_area_marla(raw)
    except naqsha_service.NaqshaError:
        return None


def format_jeem_area(
    value_marla: Decimal | None,
    settings: dict[str, Any] | None = None,
    *,
    with_unit: bool = False,
) -> str:
    """Render an exact marla value in the Jeem screen's selected display unit."""
    if value_marla is None:
        return "—"
    settings = settings or get_jeem_settings()
    area_format = (
        settings.get("area_format")
        or DEFAULT_JEEM_SETTINGS["area_format"]
    )
    if area_format == "kmf":
        sign = "-" if value_marla < 0 else ""
        area = LandArea(
            abs(value_marla) * _AREA_SETTINGS.square_feet_per_marla
        )
        text = f"{sign}{area.format(_AREA_SETTINGS)}"
        return f"{text} K-M-F" if with_unit else text
    return naqsha_service.format_area_in_unit(
        value_marla, area_format, with_unit=with_unit
    )


def remaining_by_wanda(
    plan: dict[str, Any],
    owner_rows: list[dict[str, Any]] | None = None,
) -> list[dict[int, Decimal | None]]:
    """Return each owner's unused Alif ownership before every Wanda.

    The value shown for a Wanda is the owner's original Alif area minus the
    amount already assigned to that owner in *earlier* Wandas. It is clamped at
    zero so a fully used owner is never shown with negative ownership. This is
    a pure helper: it works on saved plan dictionaries and on unsaved UI drafts,
    and raises nothing for blank or invalid draft text.
    """
    originals: dict[int, Decimal | None] = {}
    for row in owner_rows or []:
        try:
            owner_id = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        originals[owner_id] = _to_decimal(row.get("area_marla"))
    used: dict[int, Decimal] = {
        owner_id: Decimal("0") for owner_id in originals
    }
    result: list[dict[int, Decimal | None]] = []
    for wanda in plan.get("wandas", []) or []:
        before: dict[int, Decimal | None] = {}
        for owner_id, original in originals.items():
            if original is None:
                before[owner_id] = None
                continue
            remaining = original - used[owner_id]
            before[owner_id] = remaining if remaining > 0 else Decimal("0")
        result.append(before)
        for owner in wanda.get("owners", []) or []:
            try:
                owner_id = int(owner.get("owner_row_id"))
            except (TypeError, ValueError):
                continue
            if owner_id not in used:
                continue
            amount = _to_decimal(owner.get("ownership_marla"))
            if amount is None:
                amount = _lenient_area(owner.get("ownership_text"))
            used[owner_id] += amount or Decimal("0")
    return result


def _issue(
    severity: str,
    code: str,
    message: str,
    *,
    red: bool = False,
    wanda_no: str = "",
    owner_row_id: int | None = None,
    land_row_id: int | None = None,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "message": message,
        "red": red,
        "wanda_no": wanda_no,
        "owner_row_id": owner_row_id,
        "land_row_id": land_row_id,
    }


# ---------------------------------------------------------------------------
# Plan normalization and persistence
# ---------------------------------------------------------------------------

def _normalize_plan_input(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise NaqshaJeemError("Jeem plan must be a mapping.")
    raw_wandas = raw.get("wandas")
    if isinstance(raw_wandas, (str, bytes)) or not isinstance(
        raw_wandas, (list, tuple)
    ):
        raise NaqshaJeemError("Jeem plan needs a list of wandas.")
    wandas: list[dict[str, Any]] = []
    for index, raw_wanda in enumerate(raw_wandas, start=1):
        if not isinstance(raw_wanda, dict):
            raise NaqshaJeemError(f"Wanda {index} must be a mapping.")
        wanda_no = str(raw_wanda.get("wanda_no") or "").strip()[
            :_MAX_WANDA_NO_LENGTH
        ]
        if not wanda_no:
            raise NaqshaJeemError(f"Wanda {index} needs a Wanda number.")
        name = str(raw_wanda.get("name") or "").strip()[
            :_MAX_WANDA_NAME_LENGTH
        ]
        raw_owners = raw_wanda.get("owners") or []
        raw_parts = raw_wanda.get("land_parts") or []
        if not isinstance(raw_owners, (list, tuple)):
            raise NaqshaJeemError(f"Wanda {wanda_no} owners must be a list.")
        if not isinstance(raw_parts, (list, tuple)):
            raise NaqshaJeemError(f"Wanda {wanda_no} land parts must be a list.")
        owners: list[dict[str, Any]] = []
        for owner_index, raw_owner in enumerate(raw_owners, start=1):
            if not isinstance(raw_owner, dict):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} owner {owner_index} must be a mapping."
                )
            try:
                owner_row_id = int(raw_owner.get("owner_row_id"))
            except (TypeError, ValueError):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} owner {owner_index} needs an owner row id."
                )
            ownership_text = str(
                raw_owner.get("ownership_text") or ""
            ).strip()
            if not ownership_text:
                raise NaqshaJeemError(
                    f"Wanda {wanda_no}: enter the ownership area for owner "
                    f"{owner_row_id}."
                )
            owners.append({
                "owner_row_id": owner_row_id,
                "ownership_text": ownership_text,
                "ownership_marla": _parse_area(
                    ownership_text, f"Wanda {wanda_no} ownership area"
                ),
                "allow_exceed_ownership": _as_bool(
                    raw_owner.get("allow_exceed_ownership"), False
                ),
            })
        parts: list[dict[str, Any]] = []
        for part_index, raw_part in enumerate(raw_parts, start=1):
            if not isinstance(raw_part, dict):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} land part {part_index} must be a mapping."
                )
            try:
                land_row_id = int(raw_part.get("land_row_id"))
            except (TypeError, ValueError):
                raise NaqshaJeemError(
                    f"Wanda {wanda_no} land part {part_index} needs a land row id."
                )
            part_label = str(raw_part.get("part_label") or "").strip()[
                :_MAX_PART_LABEL_LENGTH
            ]
            area_text = str(raw_part.get("area_text") or "").strip()
            if not area_text:
                raise NaqshaJeemError(
                    f"Wanda {wanda_no}: enter the land area for land row "
                    f"{land_row_id}."
                )
            parts.append({
                "land_row_id": land_row_id,
                "part_label": part_label,
                "area_text": area_text,
                "area_marla": _parse_area(
                    area_text, f"Wanda {wanda_no} land area"
                ),
            })
        wandas.append({
            "wanda_no": wanda_no,
            "name": name,
            "owners": owners,
            "land_parts": parts,
        })
    return {
        "note": str(raw.get("note") or "").strip(),
        "wandas": wandas,
    }


def _record_maps(record: dict[str, Any]) -> tuple[
    dict[int, dict[str, Any]], dict[int, dict[str, Any]]
]:
    owners = {row["id"]: row for row in record.get("owner_rows", [])}
    lands = {row["id"]: row for row in record.get("land_rows", [])}
    return owners, lands


def _check_plan_references(
    record: dict[str, Any], plan: dict[str, Any], settings: dict[str, Any],
) -> None:
    """Raise for structural problems that make the plan meaningless."""
    owners, lands = _record_maps(record)
    if len(plan["wandas"]) < MINIMUM_WANDAS:
        raise NaqshaJeemError(
            f"A Jeem plan needs at least {MINIMUM_WANDAS} wandas."
        )
    seen_wanda_numbers: set[str] = set()
    owner_wandas: dict[int, set[str]] = {}
    seen_parts: set[tuple[int, str]] = set()
    for wanda in plan["wandas"]:
        folded_no = wanda["wanda_no"].casefold()
        if folded_no in seen_wanda_numbers:
            raise NaqshaJeemError(
                f"Wanda number '{wanda['wanda_no']}' appears more than once."
            )
        seen_wanda_numbers.add(folded_no)
        seen_wanda_owners: set[int] = set()
        for owner in wanda["owners"]:
            owner_id = owner["owner_row_id"]
            if owner_id not in owners:
                raise NaqshaJeemError(
                    f"Owner row {owner_id} does not belong to this khewat."
                )
            if owner_id in seen_wanda_owners:
                raise NaqshaJeemError(
                    f"Owner row {owner_id} appears twice in Wanda "
                    f"{wanda['wanda_no']}."
                )
            seen_wanda_owners.add(owner_id)
            owner_wandas.setdefault(owner_id, set()).add(wanda["wanda_no"])
        for part in wanda["land_parts"]:
            land_id = part["land_row_id"]
            if land_id not in lands:
                raise NaqshaJeemError(
                    f"Land row {land_id} does not belong to this khewat."
                )
            key = (land_id, part["part_label"].casefold())
            if key in seen_parts:
                raise NaqshaJeemError(
                    "The same part label is used twice for land row "
                    f"{land_id}. Give each split a unique label such as 1/1 "
                    "and 1/2."
                )
            seen_parts.add(key)
    if not settings["allow_multi_wanda_owners"]:
        repeated = [
            owner_id for owner_id, wandas in owner_wandas.items()
            if len(wandas) > 1
        ]
        if repeated:
            raise NaqshaJeemError(
                "This setting does not allow one owner to appear in more "
                "than one Wanda. Enable 'Allow one owner in multiple wandas' "
                "or remove the repeated owner."
            )


def save_jeem_plan(
    record_id: int, plan_data: Any
) -> dict[str, Any]:
    """Replace the editable Jeem plan for one saved khewat.

    Structural problems (missing references, duplicate Wanda numbers, duplicate
    split labels, too few Wandas) raise. Numerical checkage problems are saved
    as draft issues so the user can continue editing; snapshot creation later
    refuses to freeze a plan that still has blocking errors.
    """
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    settings = get_jeem_settings()
    plan_input = _normalize_plan_input(plan_data)
    _check_plan_references(record, plan_input, settings)
    owners, lands = _record_maps(record)

    with SessionLocal.begin() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            plan = NaqshaJeemPlan(record_id=record_id, note=plan_input["note"])
            session.add(plan)
            session.flush()
        else:
            plan.note = plan_input["note"]
            plan.updated_at = utc_now()
            # Delete old wandas first so unique wanda/part constraints cannot
            # collide with the replacement plan.
            plan.wandas.clear()
            session.flush()
        for wanda_index, wanda_input in enumerate(
            plan_input["wandas"], start=1
        ):
            wanda = NaqshaJeemWanda(
                plan_id=plan.id,
                wanda_no=wanda_input["wanda_no"],
                name=wanda_input["name"],
                sort_order=wanda_index,
            )
            session.add(wanda)
            session.flush()
            land_total = _sum_values([
                part["area_marla"] for part in wanda_input["land_parts"]
            ])
            for owner_index, owner_input in enumerate(
                wanda_input["owners"], start=1
            ):
                owner_row = owners[owner_input["owner_row_id"]]
                session.add(NaqshaJeemWandaOwner(
                    wanda_id=wanda.id,
                    owner_row_id=owner_input["owner_row_id"],
                    owner_name=owner_row.get("owner_name") or "",
                    ownership_text=owner_input["ownership_text"],
                    ownership_marla=owner_input["ownership_marla"],
                    allow_exceed_ownership=owner_input["allow_exceed_ownership"],
                    share_text=_ratio_text(
                        owner_input["ownership_marla"], land_total
                    ),
                    sort_order=owner_index,
                ))
            for part_index, part_input in enumerate(
                wanda_input["land_parts"], start=1
            ):
                land_row = lands[part_input["land_row_id"]]
                session.add(NaqshaJeemWandaLandPart(
                    wanda_id=wanda.id,
                    land_row_id=part_input["land_row_id"],
                    square_no=land_row.get("square_no") or "",
                    killa_no=land_row.get("killa_no") or "",
                    land_type=land_row.get("land_type") or "",
                    part_label=part_input["part_label"],
                    area_text=part_input["area_text"],
                    area_marla=part_input["area_marla"],
                    sort_order=part_index,
                ))
        session.flush()
    plan_dict = get_jeem_plan(record_id) or {}
    plan_dict["validation"] = validate_jeem_plan(record_id, plan=plan_dict)
    return plan_dict


def _wanda_dict(row: NaqshaJeemWanda) -> dict[str, Any]:
    return {
        "id": row.id,
        "wanda_no": row.wanda_no,
        "name": row.name,
        "sort_order": row.sort_order,
        "owners": [
            {
                "id": owner.id,
                "owner_row_id": owner.owner_row_id,
                "owner_name": owner.owner_name,
                "ownership_text": owner.ownership_text,
                "ownership_marla": owner.ownership_marla,
                "allow_exceed_ownership": bool(owner.allow_exceed_ownership),
                "share_text": owner.share_text,
                "sort_order": owner.sort_order,
            }
            for owner in row.owners
        ],
        "land_parts": [
            {
                "id": part.id,
                "land_row_id": part.land_row_id,
                "square_no": part.square_no,
                "killa_no": part.killa_no,
                "land_type": part.land_type,
                "part_label": part.part_label,
                "area_text": part.area_text,
                "area_marla": part.area_marla,
                "sort_order": part.sort_order,
            }
            for part in row.land_parts
        ],
    }


def get_jeem_plan(record_id: int) -> dict[str, Any] | None:
    """Return the editable Jeem plan for one khewat, if it exists."""
    with SessionLocal() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            return None
        return {
            "id": plan.id,
            "record_id": plan.record_id,
            "note": plan.note,
            "created_at": plan.created_at.isoformat() if plan.created_at else "",
            "updated_at": plan.updated_at.isoformat() if plan.updated_at else "",
            "wandas": [_wanda_dict(wanda) for wanda in plan.wandas],
        }


def delete_jeem_plan(record_id: int) -> bool:
    """Delete one editable Jeem plan. True when a plan was removed."""
    with SessionLocal.begin() as session:
        plan = session.scalar(
            select(NaqshaJeemPlan).where(
                NaqshaJeemPlan.record_id == record_id
            )
        )
        if plan is None:
            return False
        session.delete(plan)
    return True


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_jeem_plan(
    record_id: int,
    *,
    plan: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return every Wanda, owner, split, and grand-total checkage issue."""
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    plan = plan if plan is not None else get_jeem_plan(record_id)
    if plan is None:
        raise NaqshaJeemError("Save a Jeem plan before checking it.")
    settings = settings or get_jeem_settings()
    owners, lands = _record_maps(record)
    issues: list[dict[str, Any]] = []

    owner_assigned: dict[int, Decimal] = {owner_id: Decimal("0") for owner_id in owners}
    land_assigned: dict[int, Decimal] = {land_id: Decimal("0") for land_id in lands}
    wanda_results: list[dict[str, Any]] = []
    grand_owner_total = Decimal("0")
    grand_land_total = Decimal("0")
    remaining_maps = remaining_by_wanda(plan, record.get("owner_rows", []))

    for wanda_index, wanda in enumerate(plan.get("wandas", [])):
        wanda_no = wanda.get("wanda_no") or ""
        remaining_before = (
            remaining_maps[wanda_index]
            if wanda_index < len(remaining_maps) else {}
        )
        owner_total = _sum_values([
            _to_decimal(owner.get("ownership_marla"))
            for owner in wanda.get("owners", [])
        ]) or Decimal("0")
        land_total = _sum_values([
            _to_decimal(part.get("area_marla"))
            for part in wanda.get("land_parts", [])
        ]) or Decimal("0")
        grand_owner_total += owner_total
        grand_land_total += land_total
        for owner in wanda.get("owners", []):
            amount = _to_decimal(owner.get("ownership_marla")) or Decimal("0")
            owner_id = owner["owner_row_id"]
            owner_assigned[owner_id] = (
                owner_assigned.get(owner_id, Decimal("0")) + amount
            )
            original = _to_decimal(
                (owners.get(owner_id) or {}).get("area_marla")
            )
            if original is None:
                continue
            available = remaining_before.get(owner_id)
            if available is None or amount <= available:
                continue
            name = (
                (owners.get(owner_id) or {}).get("owner_name")
                or f"Owner row {owner_id}"
            )
            allowed_here = _as_bool(
                owner.get("allow_exceed_ownership"), False
            )
            if settings["enforce_ownership_limit"] and not allowed_here:
                issues.append(_issue(
                    "error", "owner_exceeds_ownership",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains for this Wanda.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
            elif settings["enforce_ownership_limit"] and allowed_here:
                issues.append(_issue(
                    "warning", "owner_exceeds_ownership_override",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains; this row is allowed "
                    "to exceed the remaining area by the user's override.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
            else:
                issues.append(_issue(
                    "warning", "owner_exceeds_ownership_allowed",
                    f"Wanda {wanda_no}: {name} is assigned "
                    f"{_decimal_text(amount)} but only "
                    f"{_decimal_text(available)} of the original "
                    f"{_decimal_text(original)} remains; this is allowed by "
                    "the current setting.",
                    red=True, wanda_no=wanda_no, owner_row_id=owner_id,
                ))
        for part in wanda.get("land_parts", []):
            amount = _to_decimal(part.get("area_marla")) or Decimal("0")
            land_assigned[part["land_row_id"]] = (
                land_assigned.get(part["land_row_id"], Decimal("0")) + amount
            )
        difference = owner_total - land_total
        if difference != 0:
            issues.append(_issue(
                "error", "wanda_checkage",
                f"Wanda {wanda_no}: ownership {_decimal_text(owner_total)} "
                f"and land {_decimal_text(land_total)} do not match "
                f"(difference {_decimal_text(difference)}).",
                red=True, wanda_no=wanda_no,
            ))
        wanda_results.append({
            "wanda_no": wanda_no,
            "name": wanda.get("name") or "",
            "owner_total_marla": owner_total,
            "owner_total_text": _decimal_text(owner_total),
            "land_total_marla": land_total,
            "land_total_text": _decimal_text(land_total),
            "difference_marla": difference,
            "difference_text": _decimal_text(difference),
            "status": "valid" if difference == 0 else "mismatch",
        })

    for owner_id, assigned in owner_assigned.items():
        owner = owners[owner_id]
        original = _to_decimal(owner.get("area_marla"))
        name = owner.get("owner_name") or f"Owner row {owner_id}"
        if original is None:
            issues.append(_issue(
                "warning", "owner_ownership_missing",
                f"{name}: the original ownership area is not available, so "
                "the Jeem limit cannot be checked.",
                owner_row_id=owner_id,
            ))
            continue
        if assigned < original:
            issues.append(_issue(
                "warning", "owner_under_assigned",
                f"{name}: assigned ownership {_decimal_text(assigned)} is "
                f"less than the original Alif ownership "
                f"{_decimal_text(original)}.",
                owner_row_id=owner_id,
            ))

    for land_id, assigned in land_assigned.items():
        land = lands[land_id]
        original = _to_decimal(land.get("area_marla"))
        label = " ".join(filter(None, (
            f"Square {land.get('square_no')}" if land.get("square_no") else "",
            f"Killa {land.get('killa_no')}" if land.get("killa_no") else "",
        ))) or f"Land row {land_id}"
        if original is None:
            issues.append(_issue(
                "warning", "land_area_missing",
                f"{label}: the original land area is not available, so split "
                "parts cannot be checked.",
                land_row_id=land_id,
            ))
            continue
        if assigned > original:
            issues.append(_issue(
                "error", "land_split_exceeds_original",
                f"{label}: assigned parts {_decimal_text(assigned)} exceed "
                f"the original area {_decimal_text(original)}.",
                red=True, land_row_id=land_id,
            ))
        elif assigned < original:
            issues.append(_issue(
                "error", "land_split_below_original",
                f"{label}: assigned parts {_decimal_text(assigned)} are less "
                f"than the original area {_decimal_text(original)}.",
                red=True, land_row_id=land_id,
            ))

    khewat_land_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("land_rows", [])
    ])
    khewat_owner_total = _sum_values([
        _to_decimal(row.get("area_marla"))
        for row in record.get("owner_rows", [])
    ])
    if khewat_land_total is not None and grand_land_total != khewat_land_total:
        issues.append(_issue(
            "error", "grand_land_vs_khewat",
            f"All Wandas land total {_decimal_text(grand_land_total)} does "
            f"not equal the khewat land total "
            f"{_decimal_text(khewat_land_total)}.",
            red=True,
        ))
    if khewat_land_total is not None and grand_owner_total != khewat_land_total:
        issues.append(_issue(
            "error", "grand_owner_vs_khewat",
            f"All Wandas ownership total {_decimal_text(grand_owner_total)} "
            f"does not equal the khewat land total "
            f"{_decimal_text(khewat_land_total)}.",
            red=True,
        ))
    if grand_owner_total != grand_land_total:
        issues.append(_issue(
            "error", "grand_owner_vs_land",
            f"All Wandas ownership total {_decimal_text(grand_owner_total)} "
            f"does not equal their land total "
            f"{_decimal_text(grand_land_total)}.",
            red=True,
        ))
    if (
        khewat_land_total is not None
        and khewat_owner_total is not None
        and khewat_owner_total != khewat_land_total
    ):
        issues.append(_issue(
            "warning", "khewat_owner_land_mismatch",
            "The source khewat owner total "
            f"{_decimal_text(khewat_owner_total)} and land total "
            f"{_decimal_text(khewat_land_total)} already differ in Alif.",
        ))

    errors = [issue for issue in issues if issue["severity"] == "error"]
    warnings = [issue for issue in issues if issue["severity"] == "warning"]
    return {
        "ok": not errors,
        "issues": issues,
        "errors": errors,
        "warnings": warnings,
        "wandas": wanda_results,
        "totals": {
            "grand_owner_total_marla": grand_owner_total,
            "grand_owner_total_text": _decimal_text(grand_owner_total),
            "grand_land_total_marla": grand_land_total,
            "grand_land_total_text": _decimal_text(grand_land_total),
            "khewat_land_total_marla": khewat_land_total,
            "khewat_land_total_text": _decimal_text(khewat_land_total),
            "khewat_owner_total_marla": khewat_owner_total,
            "khewat_owner_total_text": _decimal_text(khewat_owner_total),
            "difference_marla": grand_owner_total - grand_land_total,
            "difference_text": _decimal_text(
                grand_owner_total - grand_land_total
            ),
        },
        "settings": settings,
    }


def _json_validation(validation: dict[str, Any]) -> dict[str, Any]:
    """Convert Decimal totals into JSON-safe document values."""
    totals = dict(validation.get("totals") or {})
    for key in list(totals):
        if isinstance(totals[key], Decimal):
            totals[key] = _decimal_text(totals[key])
    return {
        "ok": validation.get("ok", False),
        "issues": [dict(issue) for issue in validation.get("issues", [])],
        "errors": [dict(issue) for issue in validation.get("errors", [])],
        "warnings": [dict(issue) for issue in validation.get("warnings", [])],
        "wandas": [
            {
                **{
                    key: (_decimal_text(value) if isinstance(value, Decimal) else value)
                    for key, value in wanda.items()
                },
            }
            for wanda in validation.get("wandas", [])
        ],
        "totals": totals,
    }


# ---------------------------------------------------------------------------
# Frozen snapshot
# ---------------------------------------------------------------------------

def build_jeem_document(
    record: dict[str, Any],
    plan: dict[str, Any],
    *,
    settings: dict[str, Any] | None = None,
    validation: dict[str, Any] | None = None,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the JSON-safe Jeem document used by screen/PDF/Excel output."""
    if not isinstance(record, dict) or record.get("id") is None:
        raise NaqshaJeemError("Save the khewat before creating a Jeem document.")
    if not isinstance(plan, dict):
        raise NaqshaJeemError("Save a Jeem plan before creating a Jeem document.")
    settings = settings or get_jeem_settings()
    validation = validation or validate_jeem_plan(
        record["id"], plan=plan, settings=settings
    )
    wandas = []
    for wanda in plan.get("wandas", []):
        owner_total = _sum_values([
            _to_decimal(owner.get("ownership_marla"))
            for owner in wanda.get("owners", [])
        ]) or Decimal("0")
        land_total = _sum_values([
            _to_decimal(part.get("area_marla"))
            for part in wanda.get("land_parts", [])
        ]) or Decimal("0")
        wandas.append({
            "wanda_no": wanda.get("wanda_no") or "",
            "name": wanda.get("name") or "",
            "owners": [
                {
                    "owner_row_id": owner.get("owner_row_id"),
                    "owner_name": owner.get("owner_name") or "",
                    "ownership_text": owner.get("ownership_text") or "",
                    "ownership_marla": _decimal_text(
                        _to_decimal(owner.get("ownership_marla"))
                    ),
                    "allow_exceed_ownership": _as_bool(
                        owner.get("allow_exceed_ownership"), False
                    ),
                    "share_text": owner.get("share_text") or _ratio_text(
                        _to_decimal(owner.get("ownership_marla")), land_total
                    ),
                }
                for owner in wanda.get("owners", [])
            ],
            "land_parts": [
                {
                    "land_row_id": part.get("land_row_id"),
                    "square_no": part.get("square_no") or "",
                    "killa_no": part.get("killa_no") or "",
                    "part_label": part.get("part_label") or "",
                    "killa_display": (
                        part.get("part_label")
                        or part.get("killa_no")
                        or ""
                    ),
                    "land_type": part.get("land_type") or "",
                    "area_text": part.get("area_text") or "",
                    "area_marla": _decimal_text(
                        _to_decimal(part.get("area_marla"))
                    ),
                }
                for part in wanda.get("land_parts", [])
            ],
            "owner_total_marla": _decimal_text(owner_total),
            "land_total_marla": _decimal_text(land_total),
            "difference_marla": _decimal_text(owner_total - land_total),
            "status": "valid" if owner_total == land_total else "mismatch",
        })
    return {
        "document_type": JEEM_DOCUMENT_TYPE,
        "snapshot_version": JEEM_SNAPSHOT_VERSION,
        "record_id": int(record["id"]),
        "title": JEEM_TITLE,
        "generated_at": (generated_at or utc_now()).isoformat(),
        "location": {
            "province": record.get("province") or "",
            "district": record.get("district") or "",
            "tehsil": record.get("tehsil") or "",
            "qanoongoi": record.get("qanoongoi") or "",
            "mauza": record.get("mauza") or "",
            "khewat_no": record.get("khewat_no") or "",
            "khatoni_no": record.get("khatoni_no") or "",
            "source_note": record.get("source_note") or "",
        },
        "settings": settings,
        "headings": {
            key: heading_for(key, settings) for key in JEEM_HEADING_DEFAULTS
        },
        "note": plan.get("note") or "",
        "wandas": wandas,
        "totals": _json_validation(validation)["totals"],
        "issues": _json_validation(validation)["issues"],
        "checkage_ok": bool(validation.get("ok")),
    }


def _snapshot_payload(document: dict[str, Any]) -> str:
    return json.dumps(document, ensure_ascii=False, sort_keys=True)


def _snapshot_row_dict(row: NaqshaJeemSnapshot) -> dict[str, Any]:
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


def create_or_refresh_jeem_snapshot(record_id: int) -> dict[str, Any]:
    """Freeze a Jeem plan only when every blocking checkage issue is resolved."""
    record = naqsha_service.get_naqsha_record(record_id)
    if record is None:
        raise NaqshaJeemError(f"Saved khewat {record_id} was not found.")
    plan = get_jeem_plan(record_id)
    if plan is None:
        raise NaqshaJeemError("Save a Jeem plan before creating a snapshot.")
    settings = get_jeem_settings()
    validation = validate_jeem_plan(record_id, plan=plan, settings=settings)
    if validation["errors"]:
        first = validation["errors"][0]["message"]
        raise NaqshaJeemError(
            "The Jeem plan still has blocking problems: "
            f"{first} Resolve them, save the plan, then refresh the snapshot."
        )
    document = build_jeem_document(
        record, plan, settings=settings, validation=validation
    )
    payload = _snapshot_payload(document)
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        if row is None:
            row = NaqshaJeemSnapshot(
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
            row.updated_at = utc_now()
        session.flush()
        return _snapshot_row_dict(row)


def get_jeem_snapshot(record_id: int) -> dict[str, Any] | None:
    """Return the saved Jeem snapshot for a khewat, if one exists."""
    with SessionLocal() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        return _snapshot_row_dict(row) if row else None


def delete_jeem_snapshot(record_id: int) -> bool:
    """Delete one saved Jeem snapshot. True when a row was removed."""
    with SessionLocal.begin() as session:
        row = session.scalar(
            select(NaqshaJeemSnapshot).where(
                NaqshaJeemSnapshot.record_id == record_id
            )
        )
        if row is None:
            return False
        session.delete(row)
    return True
