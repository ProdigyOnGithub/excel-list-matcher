"""Unit tests for workflow.database (PostgreSQL DDL, PostgresDatabase security, versioning, and CRUD)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from cryptography.fernet import Fernet
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from workflow.database import (
    Base,
    DatabaseInterface,
    GeneratedSKUImageModel,
    JobLogModel,
    MappingProfileModel,
    MarketplaceCredentialModel,
    MarketplaceUploadModel,
    PostgresDatabase,
    ProcessedFileModel,
    RawFileModel,
    TemplateModel,
    UserModel,
)
from workflow.schemas import (
    ColumnRule,
    MappingSpec,
    SKUImageGenerationResult,
    TemplateSchema,
    TransformType,
)


def _make_fake_db(monkeypatch_session=None):
    key = Fernet.generate_key().decode("utf-8")
    session_factory = MagicMock(return_value=monkeypatch_session) if monkeypatch_session else MagicMock()
    db = PostgresDatabase(
        database_url="postgresql+psycopg2://user:pass@localhost:5432/excel_matcher",
        encryption_key=key,
        bcrypt_rounds=4,  # Fast rounds for unit tests
        engine=MagicMock(),
        session_factory=session_factory,
    )
    return db


def test_postgres_database_implements_interface_and_rejects_non_postgres():
    key = Fernet.generate_key().decode("utf-8")
    assert issubclass(PostgresDatabase, DatabaseInterface)

    with pytest.raises(ValueError, match="only supports PostgreSQL"):
        PostgresDatabase(
            database_url="sqlite:///./local.db",
            encryption_key=key,
        )

    assert (
        PostgresDatabase._normalize_postgres_url("postgres://u:p@host:5432/db")
        == "postgresql+psycopg2://u:p@host:5432/db"
    )


def test_all_nine_orm_tables_compile_valid_postgresql_ddl():
    pg_dialect = postgresql.dialect()
    expected_tables = {
        "users",
        "templates",
        "mapping_profiles",
        "raw_files",
        "processed_files",
        "job_logs",
        "marketplace_credentials",
        "marketplace_uploads",
        "generated_sku_images",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables

    for table in Base.metadata.tables.values():
        ddl = str(CreateTable(table).compile(dialect=pg_dialect))
        assert f"CREATE TABLE {table.name}" in ddl


def test_mapping_spec_json_roundtrip():
    spec = MappingSpec(
        name="Myntra Sweaters",
        template_id="12",
        version=1,
        defaults={"brand": "StyleCast", "HSN": "61101120"},
        rules=[
            ColumnRule(
                target_column="vendorSkuCode",
                transform_type=TransformType.CONCAT,
                source_columns=["Check", "Color", "Size"],
                params={"separator": "-"},
                required=True,
                confidence=0.99,
                suggested_by="myntra_pack",
            )
        ],
    )

    payload = spec.to_json()
    restored = MappingSpec.from_json(payload)
    assert restored == spec


def test_bcrypt_password_hashing_and_fernet_credential_encryption():
    db = _make_fake_db()

    pw_hash = db._hash_password("S3cur3P@ss!")
    assert pw_hash.startswith("$2")
    assert pw_hash != "S3cur3P@ss!"
    assert db._verify_password("S3cur3P@ss!", pw_hash) is True
    assert db._verify_password("wrong-pass", pw_hash) is False

    secrets = {"lwa_client_secret": "secret-xyz", "refresh_token": "Atzr|abc"}
    encrypted = db._encrypt_credentials(secrets)
    assert "secret-xyz" not in encrypted
    assert "Atzr|abc" not in encrypted
    assert db._decrypt_credentials(encrypted) == secrets


def test_create_and_authenticate_user_with_mock_session():
    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)

    # Mock query chain: first email lookup returns None (available)
    query_mock = MagicMock()
    query_mock.filter.return_value.first.return_value = None
    session.query.return_value = query_mock

    def fake_refresh(obj):
        obj.id = 42
        obj.created_at = now
        obj.updated_at = now

    session.refresh.side_effect = fake_refresh

    created = db.create_user("Arihant@Example.com", "my-password", full_name="Arihant")
    assert created.id == 42
    assert created.email == "arihant@example.com"
    assert created.full_name == "Arihant"
    session.commit.assert_called_once()

    # Verify authenticate_user checks bcrypt hash against stored UserModel
    added_user_model = session.add.call_args.args[0]
    assert isinstance(added_user_model, UserModel)
    query_mock.filter.return_value.first.return_value = added_user_model

    authed = db.authenticate_user("arihant@example.com", "my-password")
    assert authed is not None and authed.id == 42
    assert db.authenticate_user("arihant@example.com", "wrong-password") is None


def test_update_mapping_profile_creates_new_version_row():
    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)

    existing_row = MappingProfileModel(
        id=10,
        user_id=1,
        template_id=5,
        name="Myntra Profile",
        version=1,
        is_active=True,
        rules_json=[],
        defaults_json={"brand": "StyleCast"},
        created_at=now,
        updated_at=now,
    )

    # Sequence of db.query(...) calls inside update_mapping_profile:
    # 1. fetch existing MappingProfileModel -> .filter().first()
    # 2. query max(version) -> .filter().scalar()
    # 3. deactivate prior versions -> .filter().update(...)
    q_existing = MagicMock()
    q_existing.filter.return_value.first.return_value = existing_row
    q_max = MagicMock()
    q_max.filter.return_value.scalar.return_value = 1
    q_deactivate = MagicMock()
    q_deactivate.filter.return_value.update.return_value = 1

    session.query.side_effect = [q_existing, q_max, q_deactivate]

    def fake_refresh(obj):
        obj.id = 11
        obj.created_at = now
        obj.updated_at = now

    session.refresh.side_effect = fake_refresh

    updated_spec = MappingSpec(
        name="Myntra Profile",
        template_id="5",
        defaults={"brand": "UpdatedBrand"},
        rules=[
            ColumnRule(
                target_column="brand",
                transform_type=TransformType.CONSTANT,
                default_value="UpdatedBrand",
            )
        ],
    )

    new_record = db.update_mapping_profile(profile_id=10, user_id=1, spec=updated_spec)

    assert new_record.id == 11
    assert new_record.version == 2
    assert new_record.is_active is True
    assert new_record.spec.defaults == {"brand": "UpdatedBrand"}
    added_row = session.add.call_args.args[0]
    assert isinstance(added_row, MappingProfileModel)
    assert added_row.version == 2
    q_deactivate.filter.return_value.update.assert_called_once_with(
        {"is_active": False}, synchronize_session=False
    )


def test_save_template_processed_file_credentials_and_sku_images():
    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)

    def assign_id(obj):
        obj.id = 7
        if hasattr(obj, "created_at"):
            obj.created_at = now
        if hasattr(obj, "updated_at"):
            obj.updated_at = now

    session.refresh.side_effect = assign_id

    tpl_rec = db.save_template(
        user_id=1,
        name="Custom Template",
        schema=TemplateSchema(
            template_id="",
            sheet_name="Sheet1",
            header_row_index=0,
            target_columns=["SKU", "Title"],
            template_file_path="uploads/tpl.xlsx",
        ),
    )
    assert tpl_rec.schema.template_file_path == "uploads/tpl.xlsx"
    assert isinstance(session.add.call_args.args[0], TemplateModel)

    proc_rec = db.save_processed_file(
        user_id=1,
        raw_file_id=3,
        filename="out.xlsx",
        output_path="outputs/out.xlsx",
        mapping_profile_id=11,
        row_count=50,
    )
    assert proc_rec.output_path == "outputs/out.xlsx"
    assert isinstance(session.add.call_args.args[0], ProcessedFileModel)

    # Save marketplace credentials (upsert when none exists)
    q_cred = MagicMock()
    q_cred.filter.return_value.first.return_value = None
    session.query.return_value = q_cred

    acct = db.save_marketplace_credentials(
        user_id=1,
        marketplace="Myntra",
        credentials={"merchant_id": "m1", "client_secret": "s1", "store_code": "st1"},
    )
    assert acct.marketplace == "myntra"
    saved_cred_row = session.add.call_args.args[0]
    assert isinstance(saved_cred_row, MarketplaceCredentialModel)
    assert "s1" not in saved_cred_row.encrypted_credentials

    # Decrypt via get_marketplace_credentials
    q_cred.filter.return_value.first.return_value = saved_cred_row
    decrypted = db.get_marketplace_credentials(user_id=1, marketplace="myntra")
    assert decrypted == {"merchant_id": "m1", "client_secret": "s1", "store_code": "st1"}

    # Save AI SKU image result
    sku_rec = db.save_generated_sku_images(
        user_id=1,
        result=SKUImageGenerationResult(
            sku_id="SKU-1",
            base_image_column="img1",
            base_image_url="https://cdn.example.com/front.jpg",
            generated_urls={"side": "https://i.ibb.co/1/side.png"},
        ),
        raw_file_id=3,
    )
    assert sku_rec.hosted_urls == {"side": "https://i.ibb.co/1/side.png"}
    assert isinstance(session.add.call_args.args[0], GeneratedSKUImageModel)
