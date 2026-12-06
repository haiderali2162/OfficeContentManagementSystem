"""Additive valuation-column migrations tested on temporary SQLite files."""

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from core.database import (
    migrate_khewat_schema,
    migrate_naqsha_custom_columns,
    migrate_naqsha_jeem_owner_columns,
    migrate_naqsha_rounding_columns,
    migrate_naqsha_share_metadata_columns,
    migrate_tax_rule_columns,
    migrate_valuation_columns,
)
from core.models import KhewatReference, PropertyKhewat


def test_legacy_tax_rules_table_gets_threshold_column_additively(tmp_path):
    """Old tax_fee_rules tables gain percentage_threshold without data loss."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy_tax.sqlite3').as_posix()}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE tax_fee_rules ("
                "id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, "
                "rate_value NUMERIC(12, 8), fixed_amount NUMERIC(18, 2))"
            )
            connection.exec_driver_sql(
                "INSERT INTO tax_fee_rules (id, name, rate_value, fixed_amount) "
                "VALUES (1, 'Legacy rule', 2.5, NULL)"
            )

        migrate_tax_rule_columns(engine)

        columns = {item["name"] for item in inspect(engine).get_columns("tax_fee_rules")}
        assert "percentage_threshold" in columns
        with engine.connect() as connection:
            # Pre-existing rows keep their values and a NULL threshold,
            # which the tax service treats as "method does not use one".
            row = connection.exec_driver_sql(
                "SELECT name, rate_value, fixed_amount, percentage_threshold "
                "FROM tax_fee_rules WHERE id=1"
            ).first()
            assert row[0] == "Legacy rule" and row[1] is not None
            assert row[3] is None
    finally:
        engine.dispose()


def test_tax_rule_migration_is_a_noop_on_current_tables(tmp_path):
    """A table created from the current model already has the column."""
    from core.database import Base
    from core.models import TaxFeeRule  # noqa: F401 - registers the table

    engine = create_engine(f"sqlite:///{(tmp_path / 'current_tax.sqlite3').as_posix()}")
    try:
        Base.metadata.create_all(
            engine, tables=[TaxFeeRule.__table__]
        )
        # Running twice must be safe: the column exists after the first pass.
        migrate_tax_rule_columns(engine)
        migrate_tax_rule_columns(engine)
        columns = {item["name"] for item in inspect(engine).get_columns("tax_fee_rules")}
        assert "percentage_threshold" in columns
    finally:
        engine.dispose()


def test_legacy_naqsha_rows_get_custom_value_column_additively(tmp_path):
    """Old land/owner rows gain empty JSON snapshots without data loss."""
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_naqsha.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE naqsha_land_rows (
                    id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL,
                    area_text VARCHAR(60) NOT NULL DEFAULT ''
                )
            """)
            connection.exec_driver_sql("""
                CREATE TABLE naqsha_owner_rows (
                    id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL,
                    share_text VARCHAR(60) NOT NULL DEFAULT ''
                )
            """)
            connection.exec_driver_sql(
                "INSERT INTO naqsha_land_rows (id, record_id, area_text) "
                "VALUES (7, 1, '2-0-0')"
            )
            connection.exec_driver_sql(
                "INSERT INTO naqsha_owner_rows (id, record_id, share_text) "
                "VALUES (9, 1, '1/4')"
            )

        migrate_naqsha_custom_columns(engine)
        migrate_naqsha_custom_columns(engine)  # startup runs it every launch

        for table in ("naqsha_land_rows", "naqsha_owner_rows"):
            columns = {
                item["name"] for item in inspect(engine).get_columns(table)
            }
            assert "custom_values_json" in columns
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT area_text, custom_values_json FROM naqsha_land_rows WHERE id=7"
            ).first() == ("2-0-0", "{}")
            assert connection.exec_driver_sql(
                "SELECT share_text, custom_values_json FROM naqsha_owner_rows WHERE id=9"
            ).first() == ("1/4", "{}")
    finally:
        engine.dispose()


def test_naqsha_custom_column_migration_is_a_noop_on_current_tables(tmp_path):
    from core.database import Base
    from core.models import NaqshaLandRow, NaqshaOwnerRow, NaqshaRecord  # noqa: F401

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'current_naqsha.sqlite3').as_posix()}"
    )
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                NaqshaRecord.__table__,
                NaqshaLandRow.__table__,
                NaqshaOwnerRow.__table__,
            ],
        )
        migrate_naqsha_custom_columns(engine)
        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_land_rows")
        }
        assert list(columns).count("custom_values_json") == 1
    finally:
        engine.dispose()


def test_legacy_owner_rows_get_share_snapshot_column_additively(tmp_path):
    """Old owner rows gain share_calculation_json without changing values."""
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_naqsha_share.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE naqsha_owner_rows (
                    id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL,
                    owner_name VARCHAR(200) NOT NULL DEFAULT '',
                    share_text_corrected VARCHAR(60) NOT NULL DEFAULT ''
                )
            """)
            connection.exec_driver_sql(
                "INSERT INTO naqsha_owner_rows "
                "(id, record_id, owner_name, share_text_corrected) "
                "VALUES (9, 1, 'Ali', '20/80')"
            )

        migrate_naqsha_share_metadata_columns(engine)
        migrate_naqsha_share_metadata_columns(engine)

        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_owner_rows")
        }
        assert "share_calculation_json" in columns
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT owner_name, share_text_corrected, "
                "share_calculation_json FROM naqsha_owner_rows WHERE id=9"
            ).first()
            assert row == ("Ali", "20/80", "{}")
    finally:
        engine.dispose()


def test_share_snapshot_migration_is_a_noop_on_current_tables(tmp_path):
    from core.database import Base
    from core.models import NaqshaLandRow, NaqshaOwnerRow, NaqshaRecord  # noqa: F401

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'current_naqsha_share.sqlite3').as_posix()}"
    )
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                NaqshaRecord.__table__,
                NaqshaLandRow.__table__,
                NaqshaOwnerRow.__table__,
            ],
        )
        migrate_naqsha_share_metadata_columns(engine)
        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_owner_rows")
        }
        assert list(columns).count("share_calculation_json") == 1
    finally:
        engine.dispose()


def test_legacy_naqsha_records_get_rounding_context_column_additively(tmp_path):
    """Old khewat records gain rounding_json without changing saved rows."""
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_naqsha_rounding.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE naqsha_records (
                    id INTEGER PRIMARY KEY,
                    mauza VARCHAR(200) NOT NULL DEFAULT '',
                    khewat_no VARCHAR(100) NOT NULL DEFAULT ''
                )
            """)
            connection.exec_driver_sql(
                "INSERT INTO naqsha_records (id, mauza, khewat_no) "
                "VALUES (4, 'Anmba', '12')"
            )

        migrate_naqsha_rounding_columns(engine)
        migrate_naqsha_rounding_columns(engine)  # startup runs every launch

        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_records")
        }
        assert "rounding_json" in columns
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT mauza, khewat_no, rounding_json "
                "FROM naqsha_records WHERE id=4"
            ).first()
            assert row == ("Anmba", "12", "{}")
    finally:
        engine.dispose()


def test_naqsha_rounding_migration_is_a_noop_on_current_tables(tmp_path):
    from core.database import Base
    from core.models import NaqshaLandRow, NaqshaOwnerRow, NaqshaRecord  # noqa: F401

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'current_naqsha_rounding.sqlite3').as_posix()}"
    )
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                NaqshaRecord.__table__,
                NaqshaLandRow.__table__,
                NaqshaOwnerRow.__table__,
            ],
        )
        migrate_naqsha_rounding_columns(engine)
        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_records")
        }
        assert list(columns).count("rounding_json") == 1
    finally:
        engine.dispose()


def test_legacy_location_table_gets_mauza_column_additively(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.sqlite3').as_posix()}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE property_locations (id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO property_locations (id, name) VALUES (1, 'Existing location')"
            )

        migrate_valuation_columns(engine)

        columns = {item["name"] for item in inspect(engine).get_columns("property_locations")}
        assert "mauza" in columns
        with engine.connect() as connection:
            assert connection.exec_driver_sql(
                "SELECT name FROM property_locations WHERE id=1"
            ).scalar_one() == "Existing location"
    finally:
        engine.dispose()


def test_legacy_estimates_get_identity_columns_and_snapshot_backfill(tmp_path):
    """v0.2.26 estimate rows recover task/waseeka/area without rewriting data."""
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_estimates.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE valuation_estimates ("
                "id INTEGER PRIMARY KEY, "
                "input_snapshot_json TEXT NOT NULL, "
                "location_snapshot_json TEXT)"
            )
            connection.exec_driver_sql(
                "INSERT INTO valuation_estimates "
                "(id, input_snapshot_json, location_snapshot_json) VALUES "
                "(1, '{\"task_no\": \"T-9/26\", \"waseeka_name\": \"Old deed\"}', "
                "'{\"property_area\": \"Zone B\"}')"
            )
            connection.exec_driver_sql(
                "INSERT INTO valuation_estimates "
                "(id, input_snapshot_json, location_snapshot_json) VALUES "
                "(2, '{}', NULL)"
            )

        migrate_valuation_columns(engine)
        # Idempotence is required: startup runs this on every launch.
        migrate_valuation_columns(engine)

        columns = {
            item["name"]
            for item in inspect(engine).get_columns("valuation_estimates")
        }
        assert {
            "task_no", "estimate_name", "waseeka_name", "registry_area",
            "naming_snapshot_json",
        } <= columns
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT task_no, waseeka_name, registry_area "
                "FROM valuation_estimates ORDER BY id"
            ).all()
            assert rows[0] == ("T-9/26", "Old deed", "Zone B")
            assert rows[1] == (None, None, None)
        assert "ix_estimate_task_no" in {
            index["name"] for index in inspect(engine).get_indexes("valuation_estimates")
        }
    finally:
        engine.dispose()


def test_legacy_clients_get_cnic_lifetime_column_additively(tmp_path):
    """A legacy clients table gains the lifetime flag without data loss."""
    from core.database import migrate_client_columns

    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_clients.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE clients ("
                "id INTEGER PRIMARY KEY, name VARCHAR(200) NOT NULL, "
                "cnic VARCHAR(20), cnic_expiry_date DATE)"
            )
            connection.exec_driver_sql(
                "INSERT INTO clients (id, name, cnic, cnic_expiry_date) "
                "VALUES (1, 'Legacy', '35201-1234567-1', '2030-01-01')"
            )

        migrate_client_columns(engine)
        # Startup runs this every launch; a second pass must be a safe no-op.
        migrate_client_columns(engine)

        columns = {
            item["name"] for item in inspect(engine).get_columns("clients")
        }
        assert "cnic_lifetime" in columns
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT name, cnic, cnic_expiry_date, cnic_lifetime "
                "FROM clients WHERE id=1"
            ).first()
            assert row == ("Legacy", "35201-1234567-1", "2030-01-01", 0)
    finally:
        engine.dispose()


def test_khewat_rhz_migration_preserves_rows_and_allows_new_year_versions(tmp_path):
    database_path = tmp_path / "legacy_khewats.sqlite3"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE property_khewats (
                    id INTEGER PRIMARY KEY,
                    province VARCHAR(120) NOT NULL DEFAULT '',
                    district VARCHAR(120) NOT NULL DEFAULT '',
                    tehsil VARCHAR(120) NOT NULL DEFAULT '',
                    qanoongoi VARCHAR(200) NOT NULL DEFAULT '',
                    patwar_circle VARCHAR(200) NOT NULL DEFAULT '',
                    mauza_name VARCHAR(200) NOT NULL,
                    hadbast_number VARCHAR(50) NOT NULL DEFAULT '',
                    khewat_number VARCHAR(100) NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    CONSTRAINT uq_property_khewat_mauza_number UNIQUE (
                        province, district, tehsil, qanoongoi, patwar_circle,
                        mauza_name, hadbast_number, khewat_number
                    )
                )
            """)
            connection.exec_driver_sql("""
                CREATE TABLE khewat_references (
                    id INTEGER PRIMARY KEY,
                    khewat_id INTEGER NOT NULL,
                    reference_type VARCHAR(10) NOT NULL,
                    reference_value VARCHAR(100) NOT NULL,
                    CONSTRAINT ck_khewat_reference_type CHECK (reference_type IN ('square', 'kila')),
                    CONSTRAINT uq_khewat_reference_value UNIQUE (
                        khewat_id, reference_type, reference_value
                    ),
                    FOREIGN KEY (khewat_id) REFERENCES property_khewats(id) ON DELETE CASCADE
                )
            """)
            connection.exec_driver_sql("""
                INSERT INTO property_khewats (
                    id, province, district, tehsil, qanoongoi, patwar_circle,
                    mauza_name, hadbast_number, khewat_number, created_at, updated_at
                ) VALUES (9, 'Punjab', 'Test District', 'Test Tehsil', '', '',
                          'Legacy Mauza', '88', '30/2/1', '2020-01-01', '2020-01-01')
            """)
            connection.exec_driver_sql(
                "INSERT INTO khewat_references VALUES (5, 9, 'square', '12')"
            )

        migrate_khewat_schema(engine)

        columns = {column["name"] for column in inspect(engine).get_columns("property_khewats")}
        assert {"rhz_year", "khewat_size"} <= columns
        with engine.connect() as connection:
            unique_indexes = connection.exec_driver_sql("PRAGMA index_list(property_khewats)").all()
            unique_columns = [
                connection.exec_driver_sql(f"PRAGMA index_info('{item[1]}')").all()
                for item in unique_indexes if item[2]
            ]
        assert any(any(column[2] == "rhz_year" for column in columns) for columns in unique_columns)
        with Session(engine) as session:
            legacy = session.get(PropertyKhewat, 9)
            assert legacy.khewat_number == "30/2/1"
            assert legacy.rhz_year is None
            assert session.scalar(select(KhewatReference.reference_value)) == "12"
            session.add_all([
                PropertyKhewat(
                    province="Punjab", district="Test District", tehsil="Test Tehsil",
                    qanoongoi="", patwar_circle="", mauza_name="Legacy Mauza",
                    hadbast_number="88", khewat_number="30/2/1", rhz_year="2019-20",
                ),
                PropertyKhewat(
                    province="Punjab", district="Test District", tehsil="Test Tehsil",
                    qanoongoi="", patwar_circle="", mauza_name="Legacy Mauza",
                    hadbast_number="88", khewat_number="30/2/1", rhz_year="2020-21",
                ),
            ])
            session.commit()

        backups = list(tmp_path.glob("legacy_khewats.pre_khewat_rhz_*.sqlite3"))
        assert len(backups) == 1
        migrate_khewat_schema(engine)
        assert len(list(tmp_path.glob("legacy_khewats.pre_khewat_rhz_*.sqlite3"))) == 1
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    finally:
        engine.dispose()


def test_legacy_jeem_owner_rows_get_override_column_additively(tmp_path):
    """Old Jeem owner rows gain the override flag without changing values."""
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'legacy_jeem_owner.sqlite3').as_posix()}"
    )
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE naqsha_jeem_wanda_owners (
                    id INTEGER PRIMARY KEY,
                    wanda_id INTEGER NOT NULL,
                    owner_row_id INTEGER NOT NULL,
                    owner_name VARCHAR(200) NOT NULL DEFAULT '',
                    ownership_text VARCHAR(60) NOT NULL DEFAULT '',
                    ownership_marla NUMERIC(14, 4),
                    share_text VARCHAR(60) NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0
                )
            """)
            connection.exec_driver_sql(
                "INSERT INTO naqsha_jeem_wanda_owners "
                "(id, wanda_id, owner_row_id, owner_name, ownership_text, "
                "ownership_marla, share_text, sort_order) "
                "VALUES (5, 1, 9, 'Ali', '2-0-0', 40, '1/1', 1)"
            )

        migrate_naqsha_jeem_owner_columns(engine)
        # Startup runs this every launch; a second pass must be a safe no-op.
        migrate_naqsha_jeem_owner_columns(engine)

        columns = {
            item["name"]
            for item in inspect(engine).get_columns("naqsha_jeem_wanda_owners")
        }
        assert "allow_exceed_ownership" in columns
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT owner_name, ownership_text, ownership_marla, "
                "allow_exceed_ownership FROM naqsha_jeem_wanda_owners WHERE id=5"
            ).first()
            assert row == ("Ali", "2-0-0", 40, 0)
    finally:
        engine.dispose()
