
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional
from sqlalchemy import Integer, String, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Date,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Client(Base):
    """Core information about an FBR client."""

    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, index=True
    )

    name: Mapped[str] = mapped_column(String(200), index=True)
    father_name: Mapped[Optional[str]] = mapped_column(String(200))
    cnic: Mapped[Optional[str]] = mapped_column(
        String(20), unique=True, index=True
    )
    ntn_number: Mapped[Optional[str]] = mapped_column(
        String(30), unique=True, index=True
    )
    cnic_expiry_date: Mapped[Optional[date]] = mapped_column(Date)
    # v0.2.57: some CNICs are issued for life rather than an expiry date.
    # The flag lets the form/import record "Lifetime" without inventing a date.
    cnic_lifetime: Mapped[bool] = mapped_column(Boolean, default=False)
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date)
    registration_date: Mapped[Optional[date]] = mapped_column(Date)
    status_updated_date: Mapped[Optional[date]] = mapped_column(Date)
    phone_number: Mapped[Optional[str]] = mapped_column(String(30))
    email: Mapped[Optional[str]] = mapped_column(String(254))
    address: Mapped[Optional[str]] = mapped_column(Text)
    tehsil: Mapped[Optional[str]] = mapped_column(String(120))
    district: Mapped[Optional[str]] = mapped_column(String(120))
    city: Mapped[Optional[str]] = mapped_column(String(120))
    province: Mapped[Optional[str]] = mapped_column(String(120))
    payment_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    amount_received: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))

    current_status: Mapped[Optional[str]] = mapped_column(String(100))
    referred_by: Mapped[Optional[str]] = mapped_column(String(200))

    # These columns are reserved for encrypted credentials.
    # Never save passwords or PINs as ordinary text.
    password_ciphertext: Mapped[Optional[bytes]] = mapped_column(
        LargeBinary
    )
    pin_ciphertext: Mapped[Optional[bytes]] = mapped_column(
        LargeBinary
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
    )

    custom_values: Mapped[list["ClientCustomFieldValue"]] = (
        relationship(
            back_populates="client",
            cascade="all, delete-orphan",
        )
    )

    assets: Mapped[list["ClientAsset"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
    )

    # v0.2.32: one row per annual ATL surcharge PSID/challan. Child rows are
    # removed with their client, but the separate archive database is never
    # touched by client deletion.
    atl_psids: Mapped[list["ClientAtlPsid"]] = relationship(
        back_populates="client",
        cascade="all, delete-orphan",
    )

    # Tax estimates are historical records; deleting a client clears only
    # their optional link while preserving each estimate's saved snapshots.
    valuation_estimates: Mapped[list["ValuationEstimate"]] = relationship(
        back_populates="client",
        passive_deletes=True,
    )


class CustomFieldDefinition(Base):
    """Defines a user-created field or table column."""

    __tablename__ = "custom_field_definitions"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    # Examples: client, asset, valuation.
    entity_type: Mapped[str] = mapped_column(
        String(50), index=True
    )

    # Internal key, e.g. annual_income.
    key: Mapped[str] = mapped_column(String(100))

    # User-visible column heading.
    label: Mapped[str] = mapped_column(String(150))

    # Examples: text, integer, decimal, date, boolean, choice.
    data_type: Mapped[str] = mapped_column(String(30))

    is_required: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True
    )

    # Optional choices, validation rules, and display settings.
    settings_json: Mapped[Optional[str]] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint(
            "entity_type",
            "key",
            name="uq_custom_field_entity_key",
        ),
    )


class ClientCustomFieldValue(Base):
    """Stores values for client-defined fields."""

    __tablename__ = "client_custom_field_values"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        index=True,
    )

    field_id: Mapped[int] = mapped_column(
        ForeignKey(
            "custom_field_definitions.id",
            ondelete="RESTRICT",
        ),
        index=True,
    )

    # Values will be validated and converted using the
    # field definition's data_type by the service layer.
    value_text: Mapped[Optional[str]] = mapped_column(Text)

    client: Mapped["Client"] = relationship(
        back_populates="custom_values"
    )

    __table_args__ = (
        UniqueConstraint(
            "client_id",
            "field_id",
            name="uq_client_custom_field_value",
        ),
    )


class ClientAsset(Base):
    """An asset associated with a client."""

    __tablename__ = "client_assets"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True
    )

    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        index=True,
    )

    asset_type: Mapped[str] = mapped_column(String(100))
    category: Mapped[Optional[str]] = mapped_column(String(40))
    fiscal_year: Mapped[Optional[str]] = mapped_column(String(7))
    description: Mapped[Optional[str]] = mapped_column(Text)
    location: Mapped[Optional[str]] = mapped_column(Text)
    make_model: Mapped[Optional[str]] = mapped_column(String(160))
    registration_number: Mapped[Optional[str]] = mapped_column(String(60))
    purchase_date: Mapped[Optional[date]] = mapped_column(Date)
    sale_date: Mapped[Optional[date]] = mapped_column(Date)
    purchase_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    sale_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    income_source_type: Mapped[Optional[str]] = mapped_column(String(100))
    annual_income: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))

    valuation_amount: Mapped[Optional[float]] = mapped_column(
        Float
    )

    # Flexible metadata for asset-specific information.
    details_json: Mapped[Optional[str]] = mapped_column(Text)

    client: Mapped["Client"] = relationship(
        back_populates="assets"
    )


class ClientAtlPsid(Base):
    """One annual ATL surcharge PSID/challan attached to an FBR client.

    v0.2.32 adds this as a new child table only. It never alters or rewrites
    the ``clients`` table. PDFs can be stored as bytes in this row, as an
    app-managed file, or as a link to the user's original file; the chosen
    mode is preserved with the record. Expired records keep their PSID details
    but have their active PDF cleared after that PDF is archived separately.
    """

    __tablename__ = "client_atl_psids"
    __table_args__ = (
        CheckConstraint(
            "storage_mode IN ('none', 'database', 'managed_file', 'linked_path')",
            name="ck_client_atl_psid_storage_mode",
        ),
        Index("ix_client_atl_psid_client_year", "client_id", "financial_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        index=True,
    )

    financial_year: Mapped[str] = mapped_column(String(20), nullable=False)
    psid_number: Mapped[str] = mapped_column(String(100), nullable=False)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    payment_date: Mapped[Optional[date]] = mapped_column(Date)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date)
    expiry_processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )

    storage_mode: Mapped[str] = mapped_column(
        String(20), default="none", server_default="none", nullable=False
    )
    original_filename: Mapped[Optional[str]] = mapped_column(String(255))
    # Only one of these three fields is populated for a saved PDF.
    pdf_blob: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    pdf_relative_path: Mapped[Optional[str]] = mapped_column(String(500))
    pdf_source_path: Mapped[Optional[str]] = mapped_column(String(1000))
    pdf_size_bytes: Mapped[Optional[int]] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    client: Mapped["Client"] = relationship(back_populates="atl_psids")


# =========================================


class AreaCalculationHistory(Base):
    """Stores a calculation and the conventions used to produce it."""

    __tablename__ = "area_calculation_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    operation: Mapped[str] = mapped_column(String(50), nullable=False)
    input_format: Mapped[str] = mapped_column(String(50), nullable=False)

    # JSON strings preserve the original inputs and selected conventions.
    inputs_json: Mapped[str] = mapped_column(Text, nullable=False)
    settings_json: Mapped[str] = mapped_column(Text, nullable=False)

    result: Mapped[str] = mapped_column(Text, nullable=False)
    calculation_details: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


# Stored units remain explicit strings so imported schedules can be understood
# without assuming or silently applying a unit conversion in the database.
DC_RATE_UNITS = (
    "per_square_foot",
    "per_square_yard",
    "per_square_meter",
    "per_marla",
    "per_kanal",
    "per_acre",
    "per_kila",
    "per_plot",
)

# Human-readable unit labels shared by UI pages and services so card and
# report text never drift away from the stored unit keys.
DC_RATE_UNIT_LABELS = {
    "per_square_foot": "Per square foot",
    "per_square_yard": "Per square yard",
    "per_square_meter": "Per square meter",
    "per_marla": "Per marla",
    "per_kanal": "Per kanal",
    "per_acre": "Per acre",
    "per_kila": "Per kila",
    "per_plot": "Per plot",
}


class PropertyLocation(Base):
    """Structured administrative and locality details for valuation rates."""

    __tablename__ = "property_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    serial_no: Mapped[Optional[str]] = mapped_column(String(80), index=True)
    province: Mapped[Optional[str]] = mapped_column(String(120))
    district: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    tehsil: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    # Schedule selectors mirror the administrative dimensions shown by the
    # Punjab DC valuation portal; nullable additions preserve older locations.
    land_type: Mapped[Optional[str]] = mapped_column(String(20), index=True)
    committee_town: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    revenue_circle: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    property_area: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    qanoongoi: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    patwar_circle: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    square_no: Mapped[Optional[str]] = mapped_column(String(80), index=True)
    kila_no: Mapped[Optional[str]] = mapped_column(String(80), index=True)
    khasra_no: Mapped[Optional[str]] = mapped_column(String(100), index=True)
    mauza: Mapped[Optional[str]] = mapped_column(String(200), index=True)
    hadbast_number: Mapped[Optional[str]] = mapped_column(String(50), index=True)
    locality: Mapped[Optional[str]] = mapped_column(String(200))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    dc_rates: Mapped[list["DCValuationRate"]] = relationship(
        back_populates="location", passive_deletes=True
    )
    valuation_estimates: Mapped[list["ValuationEstimate"]] = relationship(
        back_populates="location", passive_deletes=True
    )


class DCValuationRate(Base):
    """A source-traceable DC valuation rate for a location and property class."""

    __tablename__ = "dc_valuation_rates"
    __table_args__ = (
        CheckConstraint(
            "rate_unit IN (" + ", ".join(
                f"'{unit}'" for unit in DC_RATE_UNITS
            ) + ")",
            name="ck_dc_rate_unit",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_dc_rate_effective_dates",
        ),
        CheckConstraint(
            "rate_value >= 0", name="ck_dc_rate_non_negative"
        ),
        CheckConstraint(
            "verification_status IN ('unverified', 'verified')",
            name="ck_dc_rate_verification_status",
        ),
        CheckConstraint("schedule_type IN ('dc', 'fbr')", name="ck_valuation_schedule_type"),
        Index(
            "ix_dc_rate_lookup", "location_id", "property_type", "classification"
        ),
        Index(
            "ix_dc_rate_effective_dates", "effective_from", "effective_to"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # DC and FBR schedules stay independently searchable and source-traceable.
    schedule_type: Mapped[str] = mapped_column(
        String(10), default="dc", server_default="dc", nullable=False, index=True
    )
    location_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("property_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    property_type: Mapped[str] = mapped_column(
        String(100), nullable=False, index=True
    )
    classification: Mapped[Optional[str]] = mapped_column(String(120), index=True)
    floor: Mapped[Optional[str]] = mapped_column(String(100), index=True)
    rate_value: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    # Some schedules publish additional structure and per-marla amounts
    # alongside the primary rate/unit. Keep these values without conflating
    # them with the rate used by the valuation engine.
    structure_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    per_marla_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    rate_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # Year printed on the schedule; effective_from is retained for existing
    # valuation queries and is normalized to January 1 of this year.
    published_year: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, index=True)
    source_reference: Mapped[Optional[str]] = mapped_column(Text)
    source_date: Mapped[Optional[date]] = mapped_column(Date)
    verification_status: Mapped[str] = mapped_column(
        String(20), default="unverified", nullable=False, index=True
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    verified_by: Mapped[Optional[str]] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    location: Mapped[Optional[PropertyLocation]] = relationship(
        back_populates="dc_rates"
    )
    estimates: Mapped[list["ValuationEstimate"]] = relationship(
        back_populates="dc_rate", passive_deletes=True
    )


class DCRateDuplicateProfile(Base):
    """A saved custom policy for identifying duplicate DC rates."""

    __tablename__ = "dc_rate_duplicate_profiles"
    __table_args__ = (
        CheckConstraint(
            "schedule_scope IN ('rural_dc', 'urban_dc', 'fbr', 'any')",
            name="ck_dc_duplicate_profile_scope",
        ),
        CheckConstraint(
            "date_mode IN ('overlap', 'exact', 'ignore')",
            name="ck_dc_duplicate_profile_date_mode",
        ),
        CheckConstraint(
            "import_action IN ('skip', 'import')",
            name="ck_dc_duplicate_profile_import_action",
        ),
        UniqueConstraint("name", name="uq_dc_duplicate_profile_name"),
        Index("ix_dc_duplicate_profile_scope", "schedule_scope"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    schedule_scope: Mapped[str] = mapped_column(
        String(20), default="any", server_default="any", nullable=False
    )
    match_fields_json: Mapped[str] = mapped_column(Text, nullable=False)
    date_mode: Mapped[str] = mapped_column(
        String(10), default="overlap", server_default="overlap", nullable=False
    )
    import_action: Mapped[str] = mapped_column(
        String(10), default="skip", server_default="skip", nullable=False
    )
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )


class PropertyKhewat(Base):
    """A Khewat number and its square/Kila references within a Mauza."""

    __tablename__ = "property_khewats"
    __table_args__ = (
        UniqueConstraint(
            "province", "district", "tehsil", "qanoongoi", "patwar_circle",
            "mauza_name", "hadbast_number", "khewat_number", "rhz_year",
            name="uq_property_khewat_mauza_number_year",
        ),
        Index("ix_property_khewat_mauza", "mauza_name", "district", "tehsil"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Save the Mauza context as a snapshot: a Khewat can group cadastral
    # references even when multiple schedule rows describe that same Mauza.
    province: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    district: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    tehsil: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    qanoongoi: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    patwar_circle: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    mauza_name: Mapped[str] = mapped_column(String(200), nullable=False)
    hadbast_number: Mapped[str] = mapped_column(String(50), default="", server_default="", nullable=False)
    # Khewat numbers are identifiers, not quantities; keep them as text so
    # numbers containing slash segments such as 30/2/1 are preserved.
    khewat_number: Mapped[str] = mapped_column(String(100), nullable=False)
    # Nullable only for rows created before RHZ year tracking was introduced.
    rhz_year: Mapped[Optional[str]] = mapped_column(String(7), index=True)
    khewat_size: Mapped[Optional[str]] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    references: Mapped[list["KhewatReference"]] = relationship(
        back_populates="khewat", cascade="all, delete-orphan", passive_deletes=True
    )


class KhewatReference(Base):
    """One selected square or Kila attached to a property Khewat."""

    __tablename__ = "khewat_references"
    __table_args__ = (
        CheckConstraint(
            "reference_type IN ('square', 'kila')",
            name="ck_khewat_reference_type",
        ),
        UniqueConstraint(
            "khewat_id", "reference_type", "reference_value",
            name="uq_khewat_reference_value",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    khewat_id: Mapped[int] = mapped_column(
        ForeignKey("property_khewats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reference_type: Mapped[str] = mapped_column(String(10), nullable=False)
    reference_value: Mapped[str] = mapped_column(String(100), nullable=False)

    khewat: Mapped["PropertyKhewat"] = relationship(back_populates="references")


class TaxFeeRule(Base):
    """Configurable, source-traceable tax or fee rule; unverified by default."""

    __tablename__ = "tax_fee_rules"
    __table_args__ = (
        CheckConstraint(
            "calculation_method IN ('percentage', 'fixed_amount', 'per_unit', "
            "'fixed_or_percentage')",
            name="ck_tax_fee_calculation_method",
        ),
        CheckConstraint(
            "verification_status IN ('unverified', 'verified')",
            name="ck_tax_fee_verification_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_tax_fee_effective_dates",
        ),
        CheckConstraint(
            "minimum_amount IS NULL OR maximum_amount IS NULL "
            "OR maximum_amount >= minimum_amount",
            name="ck_tax_fee_min_max_order",
        ),
        CheckConstraint(
            "rate_value IS NULL OR rate_value >= 0",
            name="ck_tax_fee_rate_non_negative",
        ),
        CheckConstraint(
            "fixed_amount IS NULL OR fixed_amount >= 0",
            name="ck_tax_fee_fixed_non_negative",
        ),
        CheckConstraint(
            "minimum_amount IS NULL OR minimum_amount >= 0",
            name="ck_tax_fee_min_non_negative",
        ),
        CheckConstraint(
            "maximum_amount IS NULL OR maximum_amount >= 0",
            name="ck_tax_fee_max_non_negative",
        ),
        CheckConstraint(
            "percentage_threshold IS NULL OR percentage_threshold >= 0",
            name="ck_tax_fee_threshold_non_negative",
        ),
        Index(
            "ix_tax_fee_rule_lookup", "jurisdiction", "category",
            "effective_from",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    category: Mapped[str] = mapped_column(
        String(80), nullable=False, index=True
    )
    jurisdiction: Mapped[str] = mapped_column(
        String(160), nullable=False, index=True
    )
    calculation_method: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    rate_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 8))
    fixed_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    # Only used by the "fixed_or_percentage" method: when the calculation
    # base is lower than this value the fixed amount applies, otherwise the
    # percentage does. Kept nullable so the other methods never need it.
    percentage_threshold: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(18, 2)
    )
    rate_unit: Mapped[Optional[str]] = mapped_column(String(32))
    minimum_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    maximum_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    currency_code: Mapped[str] = mapped_column(
        String(3), default="PKR", nullable=False
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, index=True)
    eligibility_conditions_json: Mapped[Optional[str]] = mapped_column(Text)
    source_reference: Mapped[Optional[str]] = mapped_column(Text)
    source_date: Mapped[Optional[date]] = mapped_column(Date)
    verification_status: Mapped[str] = mapped_column(
        String(20), default="unverified", nullable=False, index=True
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    verified_by: Mapped[Optional[str]] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )


class RegistryFeeFormula(Base):
    """Persisted user-defined registry fee formula; unverified by default."""

    __tablename__ = "registry_fee_formulas"
    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('unverified', 'verified')",
            name="ck_registry_formula_verification_status",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="ck_registry_formula_effective_dates",
        ),
        Index("ix_registry_formula_category", "category", "effective_from"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    jurisdiction: Mapped[str] = mapped_column(
        String(160), default="Punjab", nullable=False, index=True
    )
    formula_expression: Mapped[str] = mapped_column(Text, nullable=False)
    payer: Mapped[Optional[str]] = mapped_column(String(80))
    currency_code: Mapped[str] = mapped_column(
        String(3), default="PKR", nullable=False
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    effective_to: Mapped[Optional[date]] = mapped_column(Date, index=True)
    eligibility_conditions_json: Mapped[Optional[str]] = mapped_column(Text)
    source_reference: Mapped[Optional[str]] = mapped_column(Text)
    source_date: Mapped[Optional[date]] = mapped_column(Date)
    verification_status: Mapped[str] = mapped_column(
        String(20), default="unverified", nullable=False, index=True
    )
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[Optional[str]] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class RegistryFeeCustomField(Base):
    """User-defined numeric input that saved fee formulas may reference."""

    __tablename__ = "registry_fee_custom_fields"
    __table_args__ = (
        UniqueConstraint("field_key", name="uq_registry_fee_custom_field_key"),
        CheckConstraint(
            "field_key GLOB '[a-z_]*' AND field_key NOT GLOB '*[^a-z0-9_]*'",
            name="ck_registry_fee_custom_field_key_format",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    field_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ValuationEstimate(Base):
    """Persisted estimate inputs and result snapshots for later review.

    Version history: v0.2.26/v0.2.27 had no dedicated task-number, waseeka, or
    naming columns. v0.2.28 adds nullable identity fields and a naming snapshot
    through the additive migration in ``core.database.migrate_valuation_columns``.
    """

    __tablename__ = "valuation_estimates"
    __table_args__ = (
        CheckConstraint(
            "area_value >= 0", name="ck_estimate_area_non_negative"
        ),
        CheckConstraint(
            "share_numerator > 0",
            name="ck_estimate_share_numerator_positive",
        ),
        CheckConstraint(
            "share_denominator > 0",
            name="ck_estimate_share_denominator_positive",
        ),
        CheckConstraint(
            "share_numerator <= share_denominator",
            name="ck_estimate_share_not_over_total",
        ),
        CheckConstraint(
            "declared_consideration IS NULL OR declared_consideration >= 0",
            name="ck_estimate_consideration_non_negative",
        ),
        CheckConstraint(
            "property_value IS NULL OR property_value >= 0",
            name="ck_estimate_property_value_non_negative",
        ),
        CheckConstraint(
            "transferred_value IS NULL OR transferred_value >= 0",
            name="ck_estimate_transferred_value_non_negative",
        ),
        CheckConstraint(
            "total_charges >= 0", name="ck_estimate_total_charges_non_negative"
        ),
        Index("ix_estimate_transaction_date", "transaction_date"),
        # v0.2.28: dedicated estimate identity fields. v0.2.26/v0.2.27 kept
        # the task number only in input_snapshot_json, so it could not be
        # filtered or shown reliably in history. These additive columns are
        # nullable so older rows remain valid without a data rewrite.
        Index("ix_estimate_task_no", "task_no"),
        Index("ix_estimate_name", "estimate_name"),
        Index("ix_estimate_waseeka_name", "waseeka_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("clients.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    location_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("property_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    dc_rate_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("dc_valuation_rates.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    transaction_date: Mapped[date] = mapped_column(
        Date, nullable=False, index=True
    )
    # v0.2.28 identity fields. ``task_no`` is the human-facing reference;
    # ``estimate_name`` is the rendered naming-template result preserved with
    # the calculation so later setting changes cannot rename old estimates.
    task_no: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    estimate_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    waseeka_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    registry_area: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    property_type: Mapped[str] = mapped_column(String(100), nullable=False)
    classification: Mapped[Optional[str]] = mapped_column(String(120))
    area_value: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    area_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    share_numerator: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    share_denominator: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    declared_consideration: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    property_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    transferred_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    total_charges: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("0.00"), nullable=False
    )
    currency_code: Mapped[str] = mapped_column(
        String(3), default="PKR", nullable=False
    )
    input_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    client_snapshot_json: Mapped[Optional[str]] = mapped_column(Text)
    location_snapshot_json: Mapped[Optional[str]] = mapped_column(Text)
    rate_snapshot_json: Mapped[Optional[str]] = mapped_column(Text)
    result_snapshot_json: Mapped[Optional[str]] = mapped_column(Text)
    warnings_json: Mapped[Optional[str]] = mapped_column(Text)
    # Snapshot of the naming policy used for this save (v0.2.28). Historical
    # estimates stay explainable even after the user changes the template.
    naming_snapshot_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    client: Mapped[Optional[Client]] = relationship(
        back_populates="valuation_estimates"
    )
    location: Mapped[Optional[PropertyLocation]] = relationship(
        back_populates="valuation_estimates"
    )
    dc_rate: Mapped[Optional[DCValuationRate]] = relationship(
        back_populates="estimates"
    )
    charges: Mapped[list["ValuationEstimateCharge"]] = relationship(
        back_populates="estimate", cascade="all, delete-orphan"
    )


class ValuationEstimateCharge(Base):
    """One calculated charge with enough rule data to explain old estimates."""

    __tablename__ = "valuation_estimate_charges"
    __table_args__ = (
        CheckConstraint(
            "amount >= 0", name="ck_estimate_charge_amount_non_negative"
        ),
        Index("ix_estimate_charge_estimate", "estimate_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    estimate_id: Mapped[int] = mapped_column(
        ForeignKey("valuation_estimates.id", ondelete="CASCADE"), nullable=False
    )
    tax_fee_rule_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tax_fee_rules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    payer: Mapped[Optional[str]] = mapped_column(String(80))
    calculation_method: Mapped[str] = mapped_column(String(30), nullable=False)
    calculation_base: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2))
    applied_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency_code: Mapped[str] = mapped_column(
        String(3), default="PKR", nullable=False
    )
    rule_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    estimate: Mapped[ValuationEstimate] = relationship(back_populates="charges")


class AppSetting(Base):
    """A small persistent key/value store for user preferences.

    Values are stored as JSON text so future preferences can be added without
    another schema change. Keys are namespaced (for example
    ``dc_rates.cadastral_storage``) to keep page/tab preferences separate.
    """

    __tablename__ = "app_settings"
    __table_args__ = (
        UniqueConstraint("setting_key", name="uq_app_setting_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    setting_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class NaqshaRecord(Base):
    """A saved Naqsha khewat: land rows and owner rows under one location.

    One record groups the imported Land Details (Dataset A) and Owner
    Details (Dataset B) of a single Khewat number inside a District ->
    Tehsil -> Qanoongoi -> Mauza hierarchy (Naqsha module, step 1).
    """

    __tablename__ = "naqsha_records"
    __table_args__ = (
        UniqueConstraint(
            "district", "tehsil", "qanoongoi", "mauza", "khewat_no",
            name="uq_naqsha_khewat_location",
        ),
        Index("ix_naqsha_mauza_khewat", "mauza", "district", "tehsil"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The location hierarchy is saved as a snapshot: a Naqsha record stays
    # addressable even when schedule rows describing the same mauza change.
    province: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    district: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    tehsil: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    qanoongoi: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    mauza: Mapped[str] = mapped_column(String(200), nullable=False)
    # Khewat/Khatoni numbers are identifiers, not quantities; keep them as
    # text so values like 30/2/1 are preserved.
    khewat_no: Mapped[str] = mapped_column(String(100), nullable=False)
    khatoni_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    source_note: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    # Rounding context applied when this khewat was saved (v0.2.49). Keeping it
    # on the record preserves the original display/checkage/storage rule after
    # the user changes the preference; older records keep an empty '{}'.
    rounding_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    land_rows: Mapped[list["NaqshaLandRow"]] = relationship(
        back_populates="record", cascade="all, delete-orphan", passive_deletes=True
    )
    owner_rows: Mapped[list["NaqshaOwnerRow"]] = relationship(
        back_populates="record", cascade="all, delete-orphan", passive_deletes=True
    )
    alif_document: Mapped[Optional["NaqshaAlifDocument"]] = relationship(
        back_populates="record", uselist=False,
        cascade="all, delete-orphan", passive_deletes=True,
    )
    # v0.2.62 (NAQ-6/9A): Bay possessions/snapshot and Jeem plan/snapshot are
    # separate from the Alif rows so an explicit Bay/Jeem refresh never
    # rewrites the land/owner data or an existing Alif snapshot.
    bay_possessions: Mapped[list["NaqshaBayPossession"]] = relationship(
        back_populates="record", cascade="all, delete-orphan",
        passive_deletes=True,
    )
    bay_snapshot: Mapped[Optional["NaqshaBaySnapshot"]] = relationship(
        back_populates="record", uselist=False,
        cascade="all, delete-orphan", passive_deletes=True,
    )
    jeem_plan: Mapped[Optional["NaqshaJeemPlan"]] = relationship(
        back_populates="record", uselist=False,
        cascade="all, delete-orphan", passive_deletes=True,
    )
    jeem_snapshot: Mapped[Optional["NaqshaJeemSnapshot"]] = relationship(
        back_populates="record", uselist=False,
        cascade="all, delete-orphan", passive_deletes=True,
    )


class NaqshaLandRow(Base):
    """One land entry (Square/Killa with its Qism-e-Arazi and area)."""

    __tablename__ = "naqsha_land_rows"
    __table_args__ = (
        UniqueConstraint(
            "record_id", "square_no", "killa_no", "land_type",
            name="uq_naqsha_land_row",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Row texts are snapshots of the imported table (khewat/khatoni repeat
    # per row in portal copies; the record groups them).
    khewat_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    khatoni_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    square_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    killa_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    land_type: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    area_text: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    # Normalized area in exact decimal marla (smallest shared unit for the
    # checkage and share math; the raw text stays untouched above).
    area_marla: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    # User-defined Naqsha mapping fields are snapshots too: each key/value is
    # stored as JSON so later custom-field edits never rewrite saved rows.
    custom_values_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )

    record: Mapped["NaqshaRecord"] = relationship(back_populates="land_rows")


class NaqshaOwnerRow(Base):
    """One owner entry: name/parentage, caste, share, and area by share."""

    __tablename__ = "naqsha_owner_rows"
    __table_args__ = (
        UniqueConstraint(
            "record_id", "owner_name", "parent_name", "caste", "share_text",
            "area_text",
            name="uq_naqsha_owner_row",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_name: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    relation: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    parent_name: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    caste: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    share_text: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    area_text: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    area_marla: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    # Share normalization (Hissa correction): recomputed from the owner's
    # area against the khewat's total area, stored as an exact fraction.
    share_numerator: Mapped[Optional[int]] = mapped_column(Integer)
    share_denominator: Mapped[Optional[int]] = mapped_column(Integer)
    share_text_corrected: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    # Unit/source snapshot for the corrected share (v0.2.48). Keeping it on
    # the row preserves the original calculation context after controls or
    # conventions change; legacy rows keep an empty '{}' snapshot.
    share_calculation_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    # Mirrors NaqshaLandRow.custom_values_json; owner custom fields are saved
    # beside the built-in Hissa/Area snapshot values.
    custom_values_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )

    record: Mapped["NaqshaRecord"] = relationship(back_populates="owner_rows")


class NaqshaAlifDocument(Base):
    """A saved Alif snapshot generated from one Naqsha khewat (NAQ-3).

    The snapshot is deliberately separate from the imported land/owner rows:
    editing or re-saving the khewat does not rewrite an existing Alif
    document. The user can explicitly refresh it from the current khewat.
    The snapshot stores only data already present on the saved khewat; no
    official government fields, rates, or legal rules are added.
    """

    __tablename__ = "naqsha_alif_documents"
    __table_args__ = (
        UniqueConstraint("record_id", name="uq_naqsha_alif_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Location and khewat identifiers are copied into the snapshot row so a
    # saved Alif document remains searchable/printable even when the parent
    # khewat is displayed through a different query.
    district: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    tehsil: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    qanoongoi: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    mauza: Mapped[str] = mapped_column(String(200), nullable=False)
    khewat_no: Mapped[str] = mapped_column(String(100), nullable=False)
    # Full rendered document snapshot (JSON). The source rows are never
    # rewritten when this snapshot is created or refreshed.
    snapshot_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    record: Mapped["NaqshaRecord"] = relationship(back_populates="alif_document")


class NaqshaBayPossession(Base):
    """Manual possession entered for one saved Naqsha owner row (NAQ-9A).

    Bay compares each owner's ownership area with the area the owner is
    actually in possession of. Possession is *not* inferred from land rows; a
    Patwari enters it explicitly. The normalized marla value is stored beside
    the raw text so later calculations never re-parse a rounded display value.
    ``custom_values_json`` holds manually entered values for global Bay custom
    columns whose source is ``manual``.
    """

    __tablename__ = "naqsha_bay_possessions"
    __table_args__ = (
        UniqueConstraint(
            "owner_row_id", name="uq_naqsha_bay_possession_owner",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_row_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_owner_rows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    possession_text: Mapped[str] = mapped_column(
        String(60), default="", server_default="", nullable=False
    )
    possession_marla: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(14, 4)
    )
    custom_values_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    record: Mapped["NaqshaRecord"] = relationship(
        back_populates="bay_possessions"
    )
    owner_row: Mapped["NaqshaOwnerRow"] = relationship()


class NaqshaBayCustomColumn(Base):
    """A user-defined Bay column (global configuration, NAQ-9A).

    The source decides how a cell is filled: an owner field/custom field, the
    manual possession value, ownership, difference, kami/beshi, or a safe
    arithmetic formula. ``include_in_checkage`` and ``checkage_side`` let the
    office decide whether the column contributes to the ownership or
    possession side of the Bay checkage comparison.
    """

    __tablename__ = "naqsha_bay_custom_columns"
    __table_args__ = (
        UniqueConstraint(
            "column_key", name="uq_naqsha_bay_custom_column_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    column_key: Mapped[str] = mapped_column(String(80), nullable=False)
    label_en: Mapped[str] = mapped_column(String(120), nullable=False)
    label_ur: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(30), default="formula", server_default="formula",
        nullable=False,
    )
    source_field: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    formula: Mapped[str] = mapped_column(
        String(300), default="", server_default="", nullable=False
    )
    include_in_checkage: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    checkage_side: Mapped[str] = mapped_column(
        String(20), default="possession", server_default="possession",
        nullable=False,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )


class NaqshaBaySnapshot(Base):
    """A frozen Bay document built from one saved khewat (NAQ-9A).

    Mirrors :class:`NaqshaAlifDocument`: editing the khewat or its possession
    values does not rewrite an existing Bay snapshot until the user explicitly
    refreshes it.
    """

    __tablename__ = "naqsha_bay_snapshots"
    __table_args__ = (
        UniqueConstraint("record_id", name="uq_naqsha_bay_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    district: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    tehsil: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    qanoongoi: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    mauza: Mapped[str] = mapped_column(String(200), nullable=False)
    khewat_no: Mapped[str] = mapped_column(String(100), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    record: Mapped["NaqshaRecord"] = relationship(
        back_populates="bay_snapshot"
    )


class NaqshaJeemPlan(Base):
    """The editable partition plan for one saved khewat (NAQ-9A).

    A plan owns two or more Wandas. It is a working draft; the frozen output
    is stored separately in :class:`NaqshaJeemSnapshot`.
    """

    __tablename__ = "naqsha_jeem_plans"
    __table_args__ = (
        UniqueConstraint("record_id", name="uq_naqsha_jeem_plan_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    record: Mapped["NaqshaRecord"] = relationship(
        back_populates="jeem_plan"
    )
    wandas: Mapped[list["NaqshaJeemWanda"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan",
        passive_deletes=True, order_by="NaqshaJeemWanda.sort_order",
    )


class NaqshaJeemWanda(Base):
    """One Wanda/partition inside a Jeem plan (NAQ-9A)."""

    __tablename__ = "naqsha_jeem_wandas"
    __table_args__ = (
        UniqueConstraint(
            "plan_id", "wanda_no", name="uq_naqsha_jeem_wanda_no",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_jeem_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    wanda_no: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    plan: Mapped["NaqshaJeemPlan"] = relationship(back_populates="wandas")
    owners: Mapped[list["NaqshaJeemWandaOwner"]] = relationship(
        back_populates="wanda", cascade="all, delete-orphan",
        passive_deletes=True, order_by="NaqshaJeemWandaOwner.sort_order",
    )
    land_parts: Mapped[list["NaqshaJeemWandaLandPart"]] = relationship(
        back_populates="wanda", cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="NaqshaJeemWandaLandPart.sort_order",
    )


class NaqshaJeemWandaOwner(Base):
    """An owner's ownership share inside one Wanda (NAQ-9A)."""

    __tablename__ = "naqsha_jeem_wanda_owners"
    __table_args__ = (
        UniqueConstraint(
            "wanda_id", "owner_row_id",
            name="uq_naqsha_jeem_wanda_owner",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wanda_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_jeem_wandas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_row_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_owner_rows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_name: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    ownership_text: Mapped[str] = mapped_column(
        String(60), default="", server_default="", nullable=False
    )
    ownership_marla: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(14, 4)
    )
    share_text: Mapped[str] = mapped_column(
        String(60), default="", server_default="", nullable=False
    )
    # v0.2.65: the user may deliberately allow this owner row to exceed the
    # owner's remaining Alif ownership for this Wanda. Defaults to no override.
    allow_exceed_ownership: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    wanda: Mapped["NaqshaJeemWanda"] = relationship(back_populates="owners")
    owner_row: Mapped["NaqshaOwnerRow"] = relationship()


class NaqshaJeemWandaLandPart(Base):
    """A land parcel (possibly a split part) assigned to one Wanda (NAQ-9A).

    ``part_label`` holds the Patwari's new part number such as ``1/2``. When it
    is blank the source Killa number is used unchanged. The snapshotted
    square/killa/type keep the plan readable even if the parent land row is
    later corrected.
    """

    __tablename__ = "naqsha_jeem_wanda_land_parts"
    __table_args__ = (
        UniqueConstraint(
            "wanda_id", "land_row_id", "part_label",
            name="uq_naqsha_jeem_wanda_land_part",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wanda_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_jeem_wandas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    land_row_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_land_rows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    square_no: Mapped[str] = mapped_column(
        String(100), default="", server_default="", nullable=False
    )
    killa_no: Mapped[str] = mapped_column(
        String(100), default="", server_default="", nullable=False
    )
    land_type: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    part_label: Mapped[str] = mapped_column(
        String(50), default="", server_default="", nullable=False
    )
    area_text: Mapped[str] = mapped_column(
        String(60), default="", server_default="", nullable=False
    )
    area_marla: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    wanda: Mapped["NaqshaJeemWanda"] = relationship(
        back_populates="land_parts"
    )
    land_row: Mapped["NaqshaLandRow"] = relationship()


class NaqshaJeemSnapshot(Base):
    """A frozen Jeem document built from one saved Khewat plan (NAQ-9A)."""

    __tablename__ = "naqsha_jeem_snapshots"
    __table_args__ = (
        UniqueConstraint("record_id", name="uq_naqsha_jeem_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[int] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    district: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    tehsil: Mapped[str] = mapped_column(
        String(120), default="", server_default="", nullable=False
    )
    qanoongoi: Mapped[str] = mapped_column(
        String(200), default="", server_default="", nullable=False
    )
    mauza: Mapped[str] = mapped_column(String(200), nullable=False)
    khewat_no: Mapped[str] = mapped_column(String(100), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
        nullable=False,
    )

    record: Mapped["NaqshaRecord"] = relationship(
        back_populates="jeem_snapshot"
    )


class NaqshaRecordHistory(Base):
    """One saved-state audit entry for a Naqsha khewat (NAQ-5).

    History is additive and read-only: every explicit save records a snapshot
    of the khewat after rows are merged, and deleting a khewat records the
    final snapshot before removal. The snapshot copies the location/khewat
    fields so it stays readable even though ``record_id`` is set to NULL when
    the parent khewat is deleted.
    """

    __tablename__ = "naqsha_record_history"
    __table_args__ = (
        Index("ix_naqsha_history_record", "record_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("naqsha_records.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # "created", "updated", or "deleted".
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    district: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    tehsil: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    qanoongoi: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    mauza: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    khewat_no: Mapped[str] = mapped_column(String(100), default="", server_default="", nullable=False)
    snapshot_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
