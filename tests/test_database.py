"""Unit tests for workflow.database (PostgreSQL DDL, PostgresDatabase security, versioning, staged batches, and CRUD)."""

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
    StagedImageBatchModel,
    TemplateModel,
    UserModel,
)
from workflow.schemas import (
    ColumnRule,
    MappingSpec,
    SKUImageGenerationResult,
    StagedAngleImages,
    TemplateSchema,
    TransformType,
    UserRecord,
)


def _make_fake_db(monkeypatch_session=None):
    key = Fernet.generate_key().decode("utf-8")
    session_factory = (
        MagicMock(return_value=monkeypatch_session)
        if monkeypatch_session
        else MagicMock()
    )
    db = PostgresDatabase(
        database_url="postgresql+psycopg2://user:pass@localhost:5432/excel_matcher",
        encryption_key=key,
        bcrypt_rounds=4,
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


def test_all_ten_orm_tables_compile_valid_postgresql_ddl():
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
        "staged_image_batches",
        "generated_sku_images",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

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
                transform_type=TransformType.UUID,
                source_columns=[],
                params={"prefix": "SKU-"},
                required=False,
                confidence=1.0,
                suggested_by="uuid_sku_generator",
            ),
            ColumnRule(
                target_column="Front Image",
                transform_type=TransformType.DIRECT,
                source_columns=["img1"],
                required=True,
                confidence=0.95,
                suggested_by="myntra_pack",
            ),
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


def test_soft_delete_template_ownership_job_update_and_staged_batches():
    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)

    # 1. Soft delete sets is_deleted=True instead of hard deleting
    tpl_row = TemplateModel(
        id=5,
        user_id=1,
        name="T1",
        file_path="uploads/t1.xlsx",
        sheet_name="Sheet1",
        header_row_index=0,
        category_headers_json=[],
        target_columns_json=["SKU"],
        is_deleted=False,
        created_at=now,
    )
    q_tpl = MagicMock()
    q_tpl.filter.return_value = q_tpl
    q_tpl.first.return_value = tpl_row
    session.query.return_value = q_tpl

    assert db.delete_template(template_id=5, user_id=1) is True
    assert tpl_row.is_deleted is True
    assert tpl_row.deleted_at is not None
    session.delete.assert_not_called()

    # 2. save_processed_file checks parent raw_file ownership
    q_missing_raw = MagicMock()
    q_missing_raw.filter.return_value = q_missing_raw
    q_missing_raw.first.return_value = None
    session.query.return_value = q_missing_raw
    with pytest.raises(ValueError, match="Raw file 999 not found for user 1"):
        db.save_processed_file(
            user_id=1,
            raw_file_id=999,
            filename="out.xlsx",
            output_path="outputs/out.xlsx",
        )

    # 3. update_job_log transitions status and sets completed_at
    job_row = JobLogModel(
        id=21,
        user_id=1,
        raw_file_id=3,
        job_type="excel_mapping",
        status="pending",
        message="Job started",
        created_at=now,
    )
    proc_row = ProcessedFileModel(
        id=8,
        user_id=1,
        raw_file_id=3,
        filename="out.xlsx",
        output_path="outputs/out.xlsx",
        is_deleted=False,
        created_at=now,
        updated_at=now,
    )
    q_job = MagicMock()
    q_job.filter.return_value = q_job
    q_job.first.return_value = job_row
    q_proc = MagicMock()
    q_proc.filter.return_value = q_proc
    q_proc.first.return_value = proc_row
    session.query.side_effect = [q_job, q_proc]

    updated_job = db.update_job_log(
        job_id=21, user_id=1, status="success", message="Done", processed_file_id=8
    )
    assert updated_job.status == "success"
    assert updated_job.processed_file_id == 8
    assert updated_job.completed_at is not None

    # 4. update_marketplace_upload clears message when message=""
    up_row = MarketplaceUploadModel(
        id=30,
        user_id=1,
        processed_file_id=8,
        marketplace="amazon",
        status="failed",
        message="old error",
        raw_response_json={},
        created_at=now,
        updated_at=now,
    )
    session.query.side_effect = None
    q_up = MagicMock()
    q_up.filter.return_value = q_up
    q_up.first.return_value = up_row
    session.query.return_value = q_up

    updated_up = db.update_marketplace_upload(
        upload_id=30, user_id=1, status="submitted", message=""
    )
    assert updated_up.message == ""


def test_save_template_processed_file_credentials_batches_and_sku_images():
    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)

    def assign_id(obj):
        obj.id = 7
        if hasattr(obj, "created_at") and obj.created_at is None:
            obj.created_at = now
        if hasattr(obj, "updated_at") and obj.updated_at is None:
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
        file_hash="abc123",
        file_size_bytes=2048,
    )
    assert tpl_rec.schema.template_file_path == "uploads/tpl.xlsx"
    assert tpl_rec.file_hash == "abc123"
    assert tpl_rec.file_size_bytes == 2048

    # Mock raw_file ownership lookup for save_processed_file
    raw_row = RawFileModel(
        id=3,
        user_id=1,
        filename="raw.xlsx",
        file_path="uploads/raw.xlsx",
        columns_json=["SKU"],
        row_count=50,
        is_deleted=False,
        uploaded_at=now,
    )
    q_raw = MagicMock()
    q_raw.filter.return_value = q_raw
    q_raw.first.return_value = raw_row
    session.query.return_value = q_raw

    proc_rec = db.save_processed_file(
        user_id=1,
        raw_file_id=3,
        filename="out.xlsx",
        output_path="outputs/out.xlsx",
        row_count=50,
        file_hash="def456",
        file_size_bytes=4096,
    )
    assert proc_rec.output_path == "outputs/out.xlsx"
    assert proc_rec.file_hash == "def456"

    # Credential bundle returns (credential_id, decrypted_dict) in one call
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

    q_cred.filter.return_value.first.return_value = saved_cred_row
    cred_id, decrypted = db.get_marketplace_credential_bundle(
        user_id=1, marketplace="myntra"
    )
    assert cred_id == 7
    assert decrypted == {"merchant_id": "m1", "client_secret": "s1", "store_code": "st1"}

    # Staged batch creation & persistence
    proc_row = ProcessedFileModel(
        id=7, user_id=1, raw_file_id=3, filename="out.xlsx", output_path="outputs/out.xlsx", is_deleted=False
    )
    q_proc_check = MagicMock()
    q_proc_check.filter.return_value = q_proc_check
    q_proc_check.first.return_value = proc_row
    session.query.return_value = q_proc_check

    staged = db.create_staged_image_batch(
        user_id=1,
        staged=StagedAngleImages(
            batch_id="batch-xyz",
            sku_id="SKU-1",
            base_image_column="Front Image",
            base_image_url="https://cdn.example.com/front.jpg",
            processed_file_path="outputs/out.xlsx",
            processed_file_id=7,
            requested_angles=["side", "detail"],
            preview_paths={"side": "outputs/previews/side.png"},
        ),
    )
    assert staged.batch_id == "batch-xyz"
    assert isinstance(session.add.call_args.args[0], StagedImageBatchModel)

    # Save AI SKU image result linked to processed_file_id and staged_batch_id
    q_raw_and_proc = MagicMock()
    q_raw_and_proc.filter.return_value = q_raw_and_proc
    q_raw_and_proc.first.side_effect = [raw_row, proc_row]
    session.query.return_value = q_raw_and_proc

    sku_rec = db.save_generated_sku_images(
        user_id=1,
        result=SKUImageGenerationResult(
            sku_id="SKU-1",
            base_image_column="Front Image",
            base_image_url="https://cdn.example.com/front.jpg",
            generated_urls={"side": "https://i.ibb.co/1/side.png"},
            approved_angles=["side"],
            updated_template_path="outputs/out.xlsx",
            processed_file_id=7,
            staged_batch_id="batch-xyz",
        ),
        raw_file_id=3,
    )
    assert sku_rec.hosted_urls == {"side": "https://i.ibb.co/1/side.png"}
    assert sku_rec.processed_file_id == 7
    assert sku_rec.staged_batch_id == "batch-xyz"
    assert isinstance(session.add.call_args.args[0], GeneratedSKUImageModel)


def test_orm_metadata_contains_all_22_tables_and_workspace_methods():
    from workflow.database import Base
    from workflow.database.orm_models import (
        WorkspaceModel,
        WorkspaceMemberModel,
        WorkspaceActivityModel,
    )

    expected_tables = {
        "users",
        "templates",
        "mapping_profiles",
        "raw_files",
        "processed_files",
        "job_logs",
        "marketplace_credentials",
        "marketplace_uploads",
        "staged_image_batches",
        "generated_sku_images",
        "workspaces",
        "workspace_members",
        "workspace_activity",
        "marketplace_templates",
        "catalog_runs",
        "catalog_versions",
        "products",
        "product_variants",
        "marketplace_listings",
        "media_assets",
        "marketplace_accounts",
        "report_exports",
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

    session = MagicMock()
    db = _make_fake_db(monkeypatch_session=session)
    now = datetime.now(timezone.utc)
    user = UserRecord(id=1, email="owner@catazo.com", full_name="Aria", is_active=True, created_at=now)

    def assign_uuid(obj):
        if hasattr(obj, "id") and obj.id is None:
            obj.id = "11111111-1111-1111-1111-111111111111"
        if hasattr(obj, "created_at") and obj.created_at is None:
            obj.created_at = now
        if hasattr(obj, "updated_at") and obj.updated_at is None:
            obj.updated_at = now

    session.refresh.side_effect = assign_uuid
    q_user = MagicMock()
    q_user.filter.return_value.first.return_value = UserModel(
        id=1, email="owner@catazo.com", full_name="Aria", password_hash="x", is_active=True
    )
    session.query.return_value = q_user

    ws = db.create_workspace(user=user, full_name="Aria Sharma", workspace_name="Brand Studio")
    assert ws["name"] == "Brand Studio"
    assert ws["member"]["role"] == "owner"
    added_types = [type(call.args[0]) for call in session.add.call_args_list]
    assert WorkspaceModel in added_types
    assert WorkspaceMemberModel in added_types
    assert WorkspaceActivityModel in added_types
