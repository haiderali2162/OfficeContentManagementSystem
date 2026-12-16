
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError

from core.build_profile import enforce_limit
from core.database import SessionLocal
from core.search import like_pattern
from core.models import (
    Client,
    ClientAsset,
    ClientCustomFieldValue,
    CustomFieldDefinition,
)
from core.security import encrypt_secret
from services.client_format_service import ClientFormatError, parse_client_date


class ClientServiceError(Exception):
    """Expected client-management error."""


SUPPORTED_FIELD_TYPES = {
    "text",
    "long_text",
    "integer",
    "decimal",
    "date",
    "boolean",
    "choice",
}


def normalize_field_value(data_type: str, value: str | None):
    """Validate and normalize a custom-field value."""
    if value is None or value == "":
        return None

    try:
        if data_type in {"text", "long_text", "choice"}:
            return value

        if data_type == "integer":
            return str(int(value))

        if data_type == "decimal":
            number = Decimal(value)
            if not number.is_finite():
                raise ValueError("Enter a finite decimal number.")
            return str(number)

        if data_type == "date":
            return date.fromisoformat(value).isoformat()

        if data_type == "boolean":
            normalized = value.strip().lower()
            if normalized not in {"true", "false", "yes", "no", "1", "0"}:
                raise ValueError("Enter Yes or No.")
            return str(normalized in {"true", "yes", "1"}).lower()

    except (ValueError, InvalidOperation) as exc:
        raise ClientServiceError(
            f"Invalid value for {data_type}: {value}"
        ) from exc

    raise ClientServiceError(
        f"Unsupported custom field type: {data_type}"
    )

# it fetches all the clients from the db
def list_clients(
    search: str = "",
    status: str = "",
    sort_by: str = "name",
    sort_direction: str = "asc",
) -> list[Client]:
    """Return filtered clients in a validated sort order and direction."""
    with SessionLocal() as session:
        pending_amount = func.coalesce(Client.payment_amount, 0) - func.coalesce(Client.amount_received, 0)
        direction = (sort_direction or "asc").strip().lower()
        descending = direction == "desc"

        def ordered(column):
            return column.desc() if descending else column.asc()

        paid_group = case(
            (
                Client.payment_amount.is_(None),
                2,
            ),
            (pending_amount <= 0, 0),
            else_=1,
        )
        sort_columns = {
            "modified": (ordered(Client.updated_at), ordered(func.lower(Client.name))),
            "name": (ordered(func.lower(Client.name)),),
            "tehsil": (
                ordered(func.lower(Client.tehsil)),
                ordered(func.lower(Client.district)),
                ordered(func.lower(Client.city)),
                ordered(func.lower(Client.name)),
            ),
            "district": (
                ordered(func.lower(Client.district)),
                ordered(func.lower(Client.tehsil)),
                ordered(func.lower(Client.city)),
                ordered(func.lower(Client.name)),
            ),
            "city": (
                ordered(func.lower(Client.city)),
                ordered(func.lower(Client.district)),
                ordered(func.lower(Client.tehsil)),
                ordered(func.lower(Client.name)),
            ),
            "pending": (ordered(pending_amount), ordered(func.lower(Client.name))),
            "paid": (
                ordered(paid_group),
                ordered(pending_amount),
                ordered(func.lower(Client.name)),
            ),
        }
        # Only predefined sort keys are accepted. Unknown directions default
        # to ascending order in ordered() above.
        statement = select(Client).order_by(
            *sort_columns.get(sort_by, sort_columns["name"])
        )

        if search.strip():
            term = like_pattern(search)
            statement = statement.where(
                # what the search term matches
                or_(
                    Client.name.ilike(term, escape="\\"),
                    Client.father_name.ilike(term, escape="\\"),
                    Client.cnic.ilike(term, escape="\\"),
                    Client.ntn_number.ilike(term, escape="\\"),
                    Client.referred_by.ilike(term, escape="\\"),
                    Client.address.ilike(term, escape="\\"),
                    Client.tehsil.ilike(term, escape="\\"),
                    Client.district.ilike(term, escape="\\"),
                    Client.city.ilike(term, escape="\\"),
                    Client.province.ilike(term, escape="\\"),
                )
            )

        if status and status != "All statuses":
            statement = statement.where(
                Client.current_status == status
            )

        # Return detached records with the scalar fields loaded.
        return list(session.scalars(statement).all())


# get a client with its id
def get_client(client_id: int) -> Client | None:
    with SessionLocal() as session:
        return session.get(Client, client_id)


def update_client_status(client_id: int, status: str) -> None:
    """Persist a card-level status change without resubmitting client details."""
    normalized_status = (status or "").strip()
    if normalized_status not in {"", "Active", "Inactive", "Pending"}:
        raise ClientServiceError("Choose Active, Inactive, Pending, or Unspecified.")

    with SessionLocal.begin() as session:
        client = session.get(Client, client_id)
        if client is None:
            raise ClientServiceError("Client record not found.")

        # Keep the status change date in step with the card action; SQLAlchemy
        # also advances updated_at when this row is committed.
        client.current_status = normalized_status or None
        client.status_updated_date = date.today()


def update_client_payment_received(client_id: int, received: bool) -> Decimal:
    """Persist a card-level "Payment received" change (v0.2.83).

    The card checkbox is derived from the existing ``payment_amount`` and
    ``amount_received`` columns, so no new column or migration is needed.
    Checking it records the full business amount as received; clearing it
    records nothing received. A client without a total payment cannot be
    marked received until that amount is entered in the edit form.
    """
    with SessionLocal.begin() as session:
        client = session.get(Client, client_id)
        if client is None:
            raise ClientServiceError("Client record not found.")

        if received:
            if client.payment_amount is None:
                raise ClientServiceError(
                    "Enter the total payment before marking it received."
                )
            client.amount_received = client.payment_amount
        else:
            client.amount_received = Decimal("0.00")
        return client.amount_received


def list_referrers() -> list[str]:
    """Return distinct referral names for the editable form suggestions."""
    with SessionLocal() as session:
        statement = (
            select(func.min(Client.referred_by))
            .where(Client.referred_by.is_not(None), Client.referred_by != "")
            .group_by(func.lower(func.trim(Client.referred_by)))
            .order_by(func.lower(func.min(Client.referred_by)))
        )
        return list(session.scalars(statement).all())


def get_referrer_payment_totals() -> list[dict[str, Decimal | int | str]]:
    """Summarize total business, money received, and balance by referrer."""
    with SessionLocal() as session:
        statement = (
            select(
                func.min(Client.referred_by),
                func.count(Client.id),
                func.coalesce(func.sum(Client.payment_amount), 0),
                func.coalesce(func.sum(Client.amount_received), 0),
            )
            .where(Client.referred_by.is_not(None), Client.referred_by != "")
            .group_by(func.lower(func.trim(Client.referred_by)))
            .order_by(func.lower(func.min(Client.referred_by)))
        )
        results = []
        for referrer, count, business, received in session.execute(statement):
            total = Decimal(str(business or 0)).quantize(Decimal("0.01"))
            paid = Decimal(str(received or 0)).quantize(Decimal("0.01"))
            results.append({
                "referrer": referrer,
                "clients": count,
                "business": total,
                "received": paid,
                "pending": max(total - paid, Decimal("0.00")),
            })
        return results


def _parse_date(
    value: str, label: str, *, required: bool = False
) -> date | None:
    value = (value or "").strip()
    if not value:
        if required:
            raise ClientServiceError(f"{label} is required.")
        return None
    try:
        return parse_client_date(value, label)
    except ClientFormatError as exc:
        raise ClientServiceError(str(exc)) from exc


def _parse_amount(
    value: str | Decimal | None,
    label: str,
    *,
    default: str | None = None,
) -> Decimal:
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is not None:
            return Decimal(default)
        raise ClientServiceError(f"{label} is required.")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ClientServiceError(f"{label} must be a valid amount.") from exc
    if not amount.is_finite() or amount < 0:
        raise ClientServiceError(f"{label} must be a non-negative amount.")
    try:
        amount = amount.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ClientServiceError(f"{label} is too large.") from exc
    if amount > Decimal("9999999999.99"):
        raise ClientServiceError(f"{label} exceeds the supported maximum.")
    return amount


def _validate_client_data(
    *, name, cnic, ntn_number, cnic_expiry_date, phone_number, email, referred_by,
    payment_amount, amount_received, required: dict[str, bool] | None = None,
    father_name: str = "", tehsil: str = "", district: str = "",
    city: str = "", province: str = "", cnic_lifetime: bool = False,
):
    """Validate one client's core values.

    ``required`` optionally overrides which identity/contact fields are
    mandatory (the client import lets the user mark fields optional). When
    it is ``None`` — every manual form path — the original rules apply:
    a CNIC or NTN is needed, and phone, e-mail, and referrer are required.
    """
    normalized_name = (name or "").strip()
    if not normalized_name:
        raise ClientServiceError("Client name is required.")

    # CNIC cells from spreadsheets arrive with or without dashes (and
    # sometimes with stray spaces); normalize any 13-digit value to the
    # stored 00000-0000000-0 shape before the format check.
    normalized_cnic = re.sub(r"\D", "", str(cnic or ""))
    if normalized_cnic and re.fullmatch(r"\d{13}", normalized_cnic):
        normalized_cnic = (
            f"{normalized_cnic[:5]}-{normalized_cnic[5:12]}-{normalized_cnic[12]}"
        )
    else:
        normalized_cnic = str(cnic or "").strip()
    normalized_ntn = (ntn_number or "").strip()
    if normalized_cnic and not re.fullmatch(r"\d{5}-\d{7}-\d", normalized_cnic):
        raise ClientServiceError(
            "CNIC must use 00000-0000000-0 format (dashes optional)."
        )
    if len(normalized_ntn) > 30:
        raise ClientServiceError("NTN number cannot exceed 30 characters.")
    if required is None:
        if not normalized_cnic and not normalized_ntn:
            raise ClientServiceError("Enter a CNIC number, an NTN number, or both.")
    else:
        if required.get("cnic") and not normalized_cnic:
            raise ClientServiceError("CNIC is marked mandatory but missing.")
        if required.get("ntn_number") and not normalized_ntn:
            raise ClientServiceError("NTN number is marked mandatory but missing.")

    normalized_referrer = (referred_by or "").strip()
    if required is None and not normalized_referrer:
        raise ClientServiceError("Referred by is required.")
    if required is not None and required.get("referred_by") and not normalized_referrer:
        raise ClientServiceError("Referred by is marked mandatory but missing.")

    normalized_phone = (phone_number or "").strip()
    digits = re.sub(r"\D", "", normalized_phone)
    if normalized_phone and (
        not 7 <= len(digits) <= 15
        or not re.fullmatch(r"\+?[0-9 ().-]+", normalized_phone)
    ):
        raise ClientServiceError("Enter a valid phone number (7 to 15 digits).")
    if required is None and not normalized_phone:
        raise ClientServiceError("Enter a valid phone number (7 to 15 digits).")
    if required is not None and required.get("phone_number") and not normalized_phone:
        raise ClientServiceError("Phone number is marked mandatory but missing.")

    normalized_email = (email or "").strip()
    if normalized_email and not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", normalized_email
    ):
        raise ClientServiceError("Enter a valid email address.")
    if required is None and not normalized_email:
        raise ClientServiceError("Enter a valid email address.")
    if required is not None and required.get("email") and not normalized_email:
        raise ClientServiceError("Email is marked mandatory but missing.")

    # Plain address/location fields: never required in the manual forms;
    # the import may mark them mandatory (father/husband name generates
    # from the name split when it is optional and a parentage is given).
    if required is not None:
        plain_specs = {
            "father_name": ("Father/husband name", father_name),
            "tehsil": ("Tehsil", tehsil),
            "district": ("District", district),
            "city": ("City", city),
            "province": ("Province", province),
        }
        missing_plain = [
            label for field, (label, value) in plain_specs.items()
            if required.get(field) and not str(value or "").strip()
        ]
        if missing_plain:
            raise ClientServiceError(
                "Marked mandatory but missing: " + ", ".join(missing_plain)
            )

    # CNIC expiry applies only when the record includes a CNIC identifier.
    # The import's optional-fields choice also relaxes it (the manual
    # forms keep the original rule). A lifetime CNIC deliberately stores no
    # expiry date at all.
    lifetime = bool(cnic_lifetime)
    if isinstance(cnic_lifetime, str):
        lifetime = cnic_lifetime.strip().lower() in {
            "1", "true", "yes", "on",
        }
    lifetime = lifetime and bool(normalized_cnic)
    expiry = None if lifetime else _parse_date(
        cnic_expiry_date,
        "CNIC expiry date",
        required=bool(normalized_cnic) and required is None,
    )
    # The payment total is required in the manual forms; the import's
    # optional-fields choice relaxes it (empty totals default to zero).
    total = _parse_amount(
        payment_amount, "Payment",
        default=None if required is None else "0",
    )
    received = _parse_amount(amount_received, "Amount received", default="0")
    if received > total:
        raise ClientServiceError("Amount received cannot exceed the payment amount.")

    return (
        normalized_name, normalized_cnic or None, normalized_ntn or None,
        expiry, normalized_referrer,
        normalized_phone or None, normalized_email or None, total, received,
        lifetime,
    )


def _save_custom_values(session, client: Client, values: dict[int, str]) -> None:
    """Validate and persist current active custom fields in the same transaction."""
    fields = list(
        session.scalars(
            select(CustomFieldDefinition).where(
                CustomFieldDefinition.entity_type == "client",
                CustomFieldDefinition.is_active.is_(True),
            )
        ).all()
    )
    old_values = {
        item.field_id: item
        for item in session.scalars(
            select(ClientCustomFieldValue).where(
                ClientCustomFieldValue.client_id == client.id
            )
        ).all()
    } if client.id is not None else {}

    for field in fields:
        raw = str(values.get(field.id, "") or "")
        if field.is_required and not raw.strip():
            raise ClientServiceError(f"{field.label} is required.")
        normalized = normalize_field_value(field.data_type, raw)
        record = old_values.get(field.id)
        if record is None and normalized is not None:
            session.add(ClientCustomFieldValue(
                client_id=client.id,
                field_id=field.id,
                value_text=normalized,
            ))
        elif record is not None:
            record.value_text = normalized


def _encrypt_optional(value: str | None) -> bytes | None:
    normalized = (value or "").strip()
    return encrypt_secret(normalized) if normalized else None


def create_client(
    *,
    name: str,
    father_name: str = "",
    cnic: str = "",
    ntn_number: str = "",
    cnic_expiry_date: str = "",
    cnic_lifetime: bool = False,
    date_of_birth: str = "",
    registration_date: str = "",
    status_updated_date: str = "",
    phone_number: str = "",
    email: str = "",
    address: str = "",
    tehsil: str = "",
    district: str = "",
    city: str = "",
    province: str = "",
    payment_amount: str | Decimal | None = None,
    amount_received: str | Decimal | None = None,
    current_status: str = "",
    referred_by: str = "",
    password: str = "",
    pin: str = "",
    custom_values: dict[int, str] | None = None,
    field_requirements: dict[str, bool] | None = None,
    allow_missing_password: bool = False,
) -> int:
    values = _validate_client_data(
        name=name, cnic=cnic, ntn_number=ntn_number,
        cnic_expiry_date=cnic_expiry_date,
        cnic_lifetime=cnic_lifetime,
        phone_number=phone_number, email=email, referred_by=referred_by,
        payment_amount=payment_amount, amount_received=amount_received,
        required=field_requirements,
    )
    (
        name, cnic, ntn_number, expiry, referred_by,
        phone_number, email, total, received, lifetime,
    ) = values
    password = (password or "").strip()
    if not password and not allow_missing_password:
        raise ClientServiceError("Password is required.")

    with SessionLocal.begin() as session:
        # v0.2.80: enforce the optional build-profile client limit. v0.2.81
        # scopes it to the FBR Clients page so a profile can restrict that
        # page without changing an unrelated global limit.
        enforce_limit(
            "clients",
            session.scalar(select(func.count(Client.id))) or 0,
            page="clients",
        )
        client = Client(
            name=name,
            father_name=father_name.strip() or None,
            cnic=cnic,
            ntn_number=ntn_number,
            cnic_expiry_date=expiry,
            cnic_lifetime=lifetime,
            date_of_birth=_parse_date(date_of_birth, "Date of birth"),
            registration_date=_parse_date(registration_date, "Registration date") or date.today(),
            status_updated_date=_parse_date(status_updated_date, "Status update date") or date.today(),
            phone_number=phone_number,
            email=email,
            address=address.strip() or None,
            tehsil=tehsil.strip() or None,
            district=district.strip() or None,
            city=city.strip() or None,
            province=province.strip() or None,
            payment_amount=total,
            amount_received=received,
            current_status=current_status.strip() or None,
            referred_by=referred_by,
            # No password given (relaxed import): no credentials are
            # stored at all — the column stays NULL, never plain text.
            password_ciphertext=encrypt_secret(password) if password else None,
            pin_ciphertext=_encrypt_optional(pin),
        )
        session.add(client)
        try:
            session.flush()
            _save_custom_values(session, client, custom_values or {})
            return client.id
        except IntegrityError as exc:
            raise ClientServiceError(
                "This CNIC or NTN already exists in the client database."
            ) from exc


def update_client(
    client_id: int,
    *,
    name: str,
    father_name: str = "",
    cnic: str = "",
    ntn_number: str = "",
    cnic_expiry_date: str = "",
    cnic_lifetime: bool = False,
    date_of_birth: str = "",
    registration_date: str = "",
    status_updated_date: str = "",
    phone_number: str = "",
    email: str = "",
    address: str = "",
    tehsil: str = "",
    district: str = "",
    city: str = "",
    province: str = "",
    payment_amount: str | Decimal | None = None,
    amount_received: str | Decimal | None = None,
    current_status: str = "",
    referred_by: str = "",
    password: str = "",
    pin: str = "",
    custom_values: dict[int, str] | None = None,
) -> None:
    values = _validate_client_data(
        name=name, cnic=cnic, ntn_number=ntn_number,
        cnic_expiry_date=cnic_expiry_date,
        cnic_lifetime=cnic_lifetime,
        phone_number=phone_number, email=email, referred_by=referred_by,
        payment_amount=payment_amount, amount_received=amount_received,
    )
    (
        name, cnic, ntn_number, expiry, referred_by,
        phone_number, email, total, received, lifetime,
    ) = values

    with SessionLocal.begin() as session:
        client = session.get(Client, client_id)
        if client is None:
            raise ClientServiceError("Client record not found.")

        old_status = client.current_status
        new_status = current_status.strip() or None
        entered_status_date = _parse_date(
            status_updated_date, "Status update date"
        )
        client.name = name
        client.father_name = father_name.strip() or None
        client.cnic = cnic
        client.ntn_number = ntn_number
        client.cnic_expiry_date = expiry
        client.cnic_lifetime = lifetime
        client.date_of_birth = _parse_date(date_of_birth, "Date of birth")
        client.registration_date = _parse_date(registration_date, "Registration date") or client.registration_date or date.today()
        if (
            old_status != new_status
            and entered_status_date in {None, client.status_updated_date}
        ):
            client.status_updated_date = date.today()
        else:
            client.status_updated_date = (
                entered_status_date
                or client.status_updated_date
                or date.today()
            )
        client.phone_number = phone_number
        client.email = email
        client.address = address.strip() or None
        client.tehsil = tehsil.strip() or None
        client.district = district.strip() or None
        client.city = city.strip() or None
        client.province = province.strip() or None
        client.payment_amount = total
        client.amount_received = received
        client.current_status = new_status
        client.referred_by = referred_by
        new_password = (password or "").strip()
        if new_password:
            client.password_ciphertext = encrypt_secret(new_password)
        elif client.password_ciphertext is None:
            raise ClientServiceError("Password is required for this client.")
        if (pin or "").strip():
            client.pin_ciphertext = encrypt_secret(pin.strip())

        try:
            session.flush()
            _save_custom_values(session, client, custom_values or {})
        except IntegrityError as exc:
            raise ClientServiceError(
                "This CNIC or NTN belongs to another client."
            ) from exc


def delete_client(client_id: int) -> None:
    # v0.2.32: ORM cascades remove child rows but cannot remove physical
    # app-managed challan copies. Collect the paths first, delete the client,
    # then remove only those app copies. Archive rows and linked originals are
    # deliberately untouched.
    from services.atl_psid_service import (
        managed_psid_paths_for_client,
        remove_managed_psid_paths,
    )

    managed_paths = managed_psid_paths_for_client(client_id)
    with SessionLocal() as session:
        client = session.get(Client, client_id)

        if client is None:
            raise ClientServiceError("Client record not found.")

        session.delete(client)
        session.commit()

    remove_managed_psid_paths(managed_paths)


def list_custom_fields(
    entity_type: str = "client",
) -> list[CustomFieldDefinition]:
    with SessionLocal() as session:
        statement = (
            select(CustomFieldDefinition)
            .where(
                CustomFieldDefinition.entity_type == entity_type,
                CustomFieldDefinition.is_active.is_(True),
            )
            .order_by(CustomFieldDefinition.id)
        )
        return list(session.scalars(statement).all())


def create_custom_field(
    *,
    key: str,
    label: str,
    data_type: str,
    entity_type: str = "client",
    is_required: bool = False,
) -> int:
    import re

    key = key.strip().lower()
    label = label.strip()
    data_type = data_type.strip().lower()

    if not re.fullmatch(r"[a-z][a-z0-9_]{0,99}", key):
        raise ClientServiceError(
            "Field key must start with a letter and contain "
            "only lowercase letters, digits, and underscores."
        )

    if not label:
        raise ClientServiceError("Column heading is required.")

    if data_type not in SUPPORTED_FIELD_TYPES:
        raise ClientServiceError("Unsupported field type.")

    with SessionLocal() as session:
        field = CustomFieldDefinition(
            entity_type=entity_type,
            key=key,
            label=label,
            data_type=data_type,
            is_required=is_required,
            is_active=True,
        )

        session.add(field)

        try:
            session.commit()
            session.refresh(field)
            return field.id
        except IntegrityError as exc:
            session.rollback()
            raise ClientServiceError(
                "A field with this key already exists."
            ) from exc


def delete_custom_field(field_id: int) -> None:
    """Deactivate a custom field without destroying historical data."""
    with SessionLocal() as session:
        field = session.get(CustomFieldDefinition, field_id)

        if field is None:
            raise ClientServiceError("Custom field not found.")

        field.is_active = False
        session.commit()


def save_custom_values(
    client_id: int,
    values: dict[int, str],
) -> None:
    """Validate and save values for a client's custom fields."""
    with SessionLocal() as session:
        client = session.get(Client, client_id)

        if client is None:
            raise ClientServiceError("Client record not found.")

        fields = list(
            session.scalars(
                select(CustomFieldDefinition).where(
                    CustomFieldDefinition.entity_type == "client",
                    CustomFieldDefinition.is_active.is_(True),
                )
            ).all()
        )

        existing_values = {
            item.field_id: item
            for item in session.scalars(
                select(ClientCustomFieldValue).where(
                    ClientCustomFieldValue.client_id == client_id
                )
            ).all()
        }

        for field in fields:
            raw = values.get(field.id, "")

            if field.is_required and not str(raw).strip():
                raise ClientServiceError(
                    f"{field.label} is required."
                )

            normalized = normalize_field_value(
                field.data_type, str(raw)
            )

            record = existing_values.get(field.id)

            if record is None:
                if normalized is not None:
                    session.add(
                        ClientCustomFieldValue(
                            client_id=client_id,
                            field_id=field.id,
                            value_text=normalized,
                        )
                    )
            else:
                record.value_text = normalized

        session.commit()


def get_custom_values(client_id: int) -> dict[int, str]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ClientCustomFieldValue).where(
                ClientCustomFieldValue.client_id == client_id
            )
        ).all()

        return {
            row.field_id: row.value_text or ""
            for row in rows
        }


def create_asset(
    *,
    client_id: int,
    asset_type: str,
    category: str = "Other",
    fiscal_year: str = "",
    tax_year: str = "",
    description: str = "",
    valuation_amount: Decimal | None = None,
    location: str = "",
    make_model: str = "",
    registration_number: str = "",
    purchase_date: str = "",
    sale_date: str = "",
    purchase_price: str | Decimal | None = None,
    sale_price: str | Decimal | None = None,
    income_source_type: str = "",
    annual_income: str | Decimal | None = None,
) -> int:
    values = _validate_asset_data(
        asset_type=asset_type, category=category,
        fiscal_year=fiscal_year, tax_year=tax_year,
        description=description,
        valuation_amount=valuation_amount, location=location,
        make_model=make_model, registration_number=registration_number,
        purchase_date=purchase_date, sale_date=sale_date,
        purchase_price=purchase_price, sale_price=sale_price,
        income_source_type=income_source_type, annual_income=annual_income,
    )
    with SessionLocal.begin() as session:
        if session.get(Client, client_id) is None:
            raise ClientServiceError("Client record not found.")

        asset = ClientAsset(client_id=client_id, **values)
        session.add(asset)
        session.flush()
        return asset.id


def _optional_asset_amount(value, label: str) -> Decimal | None:
    """Parse a blankable non-negative monetary value for asset records."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return _parse_amount(value, label)


def _resolve_fiscal_year(fiscal_year: str, tax_year: str) -> str:
    """Require a fiscal year or derive it from its ending tax year."""
    fiscal = (fiscal_year or "").strip()
    tax = (tax_year or "").strip()

    if tax:
        if not re.fullmatch(r"\d{4}", tax):
            raise ClientServiceError(
                "Tax year must be a four-digit year, such as 2026."
            )
        tax_end = int(tax)
        if tax_end < 1901 or tax_end > 9999:
            raise ClientServiceError("Enter a tax year between 1901 and 9999.")
        derived = f"{tax_end - 1}-{tax_end % 100:02d}"
        if fiscal and fiscal != derived:
            raise ClientServiceError(
                f"Tax year {tax} corresponds to fiscal year {derived}."
            )
        return derived

    match = re.fullmatch(r"(\d{4})-(\d{2})", fiscal)
    if not match:
        raise ClientServiceError(
            "Enter a fiscal year like 2025-26 or enter its tax year, such as 2026."
        )
    start_year, end_suffix = int(match.group(1)), match.group(2)
    if (
        start_year < 1900
        or start_year >= 9999
        or end_suffix != f"{(start_year + 1) % 100:02d}"
    ):
        raise ClientServiceError("Fiscal year must be consecutive, such as 2025-26.")
    return fiscal


def _validate_asset_data(
    *, asset_type, category, fiscal_year, tax_year, description,
    valuation_amount, location,
    make_model, registration_number, purchase_date, sale_date,
    purchase_price, sale_price, income_source_type, annual_income,
) -> dict:
    allowed_categories = {
        "Property", "Motor vehicle", "Income source", "Other",
    }
    normalized_category = (category or "Other").strip()
    if normalized_category not in allowed_categories:
        raise ClientServiceError("Choose a supported asset category.")
    normalized_type = (asset_type or "").strip()
    if not normalized_type:
        raise ClientServiceError("Asset or source name is required.")
    normalized_fiscal_year = _resolve_fiscal_year(fiscal_year, tax_year)

    purchased = _parse_date(purchase_date, "Purchase date")
    sold = _parse_date(sale_date, "Sale date")
    if purchased and sold and sold < purchased:
        raise ClientServiceError("Sale date cannot be before the purchase date.")

    valuation = _optional_asset_amount(valuation_amount, "Current value")
    purchase = _optional_asset_amount(purchase_price, "Purchase price")
    sale = _optional_asset_amount(sale_price, "Sale price")
    income = _optional_asset_amount(annual_income, "Annual income")
    return {
        "asset_type": normalized_type,
        "category": normalized_category,
        "fiscal_year": normalized_fiscal_year,
        "description": (description or "").strip() or None,
        "location": (location or "").strip() or None,
        "make_model": (make_model or "").strip() or None,
        "registration_number": (registration_number or "").strip() or None,
        "purchase_date": purchased,
        "sale_date": sold,
        "purchase_price": purchase,
        "sale_price": sale,
        "income_source_type": (income_source_type or "").strip() or None,
        "annual_income": income,
        # Older records use this column for a valuation; keep it populated
        # while new forms write a decimal-backed current value.
        "valuation_amount": float(valuation) if valuation is not None else None,
    }


def update_asset(
    *, asset_id: int, client_id: int, asset_type: str,
    category: str = "Other", fiscal_year: str = "", tax_year: str = "",
    description: str = "",
    valuation_amount: Decimal | None = None, location: str = "",
    make_model: str = "", registration_number: str = "",
    purchase_date: str = "", sale_date: str = "",
    purchase_price: str | Decimal | None = None,
    sale_price: str | Decimal | None = None,
    income_source_type: str = "",
    annual_income: str | Decimal | None = None,
) -> None:
    """Update one asset only when it belongs to the requested client."""
    values = _validate_asset_data(
        asset_type=asset_type, category=category,
        fiscal_year=fiscal_year, tax_year=tax_year,
        description=description,
        valuation_amount=valuation_amount, location=location,
        make_model=make_model, registration_number=registration_number,
        purchase_date=purchase_date, sale_date=sale_date,
        purchase_price=purchase_price, sale_price=sale_price,
        income_source_type=income_source_type, annual_income=annual_income,
    )
    with SessionLocal.begin() as session:
        asset = session.get(ClientAsset, asset_id)
        if asset is None or asset.client_id != client_id:
            raise ClientServiceError("Asset record not found for this client.")
        for field, value in values.items():
            setattr(asset, field, value)


def list_assets(client_id: int) -> list[ClientAsset]:
    with SessionLocal() as session:
        statement = (
            select(ClientAsset)
            .where(ClientAsset.client_id == client_id)
            .order_by(ClientAsset.id.desc())
        )
        return list(session.scalars(statement).all())
