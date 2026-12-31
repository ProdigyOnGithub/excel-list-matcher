"""PostgreSQL implementation of DatabaseInterface using SQLAlchemy, bcrypt, and Fernet."""

import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
import uuid

import bcrypt
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, func, or_, text
from sqlalchemy.orm import Session, sessionmaker

from config import get_config
from workflow.database.interface import DatabaseInterface
from workflow.database.orm_models import (
    AuthOtpModel,
    Base,
    CatalogRunModel,
    CatalogVersionModel,
    GeneratedSKUImageModel,
    JobLogModel,
    MappingProfileModel,
    MarketplaceAccountModel,
    MarketplaceCredentialModel,
    MarketplaceListingModel,
    MarketplaceTemplateModel,
    MarketplaceUploadModel,
    MediaAssetModel,
    ProcessedFileModel,
    ProductModel,
    ProductVariantModel,
    RawFileModel,
    ReportExportModel,
    StagedImageBatchModel,
    TemplateModel,
    UserModel,
    WorkspaceActivityModel,
    WorkspaceMemberModel,
    WorkspaceModel,
    _utc_now,
)
from workflow.schemas import (
    ALLOWED_CATALOG_STATUSES,
    GeneratedSKUImageRecord,
    JobLogRecord,
    MappingProfileRecord,
    MappingSpec,
    MarketplaceAccountRecord,
    MarketplaceUploadRecord,
    ProcessedFileLineageRecord,
    ProcessedFileRecord,
    RawFileRecord,
    SKUImageGenerationResult,
    StagedAngleImages,
    TemplateRecord,
    TemplateSchema,
    UserRecord,
    WORKSPACE_MANAGER_ROLES,
    WORKSPACE_MARKETPLACE_KEYS,
    WORKSPACE_REVIEW_ROLES,
    WORKSPACE_TEAM_ROLES,
    WorkspaceError,
)


class PostgresDatabase(DatabaseInterface):
    """PostgreSQL persistence implementation for the Excel-Matcher workflow."""

    POSTGRES_PREFIXES = ("postgresql://", "postgresql+", "postgres://")

    def __init__(
        self,
        database_url: Optional[str] = None,
        encryption_key: Optional[str] = None,
        bcrypt_rounds: Optional[int] = None,
        pool_pre_ping: bool = True,
        engine: Optional[Any] = None,
        session_factory: Optional[Callable[[], Session]] = None,
    ) -> None:
        cfg = get_config(env_file=None)
        raw_url = (
            database_url if database_url is not None else cfg.resolved_database_url
        ).strip()
        if engine is None and session_factory is None:
            if not raw_url:
                raise ValueError(
                    "Missing PostgreSQL connection URL. Pass `database_url` or set DATABASE_URL."
                )
            normalized_url = self._normalize_postgres_url(raw_url)
            self.engine = create_engine(
                normalized_url,
                echo=False,
                future=True,
                pool_pre_ping=pool_pre_ping,
            )
            self.SessionLocal = sessionmaker(
                autocommit=False,
                autoflush=False,
                expire_on_commit=False,
                bind=self.engine,
            )
        else:
            if raw_url:
                self._normalize_postgres_url(raw_url)
            self.engine = engine
            self.SessionLocal = session_factory or sessionmaker(
                autocommit=False,
                autoflush=False,
                expire_on_commit=False,
                bind=self.engine,
            )

        resolved_enc_key = (
            encryption_key
            if encryption_key is not None
            else cfg.credentials_encryption_key
        ).strip()
        if not resolved_enc_key:
            raise ValueError(
                "Missing encryption key for marketplace credentials. Pass `encryption_key` or set CREDENTIALS_ENCRYPTION_KEY."
            )

        self._fernet = Fernet(resolved_enc_key.encode("utf-8"))
        self.bcrypt_rounds = (
            bcrypt_rounds if bcrypt_rounds is not None else cfg.bcrypt_rounds
        )

    @classmethod
    def _normalize_postgres_url(cls, url: str) -> str:
        """Validate that the DSN targets PostgreSQL and normalize legacy `postgres://`."""
        lower = url.lower()
        if not lower.startswith(cls.POSTGRES_PREFIXES):
            raise ValueError(
                "PostgresDatabase only supports PostgreSQL URLs (e.g. postgresql://user:pass@host:5432/db)."
            )
        if lower.startswith("postgres://"):
            return "postgresql+psycopg2://" + url[len("postgres://") :]
        return url

    @contextmanager
    def _session_scope(self) -> Iterator[Session]:
        """Provide a transactional SQLAlchemy session scope."""
        session: Session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _hash_password(self, password: str) -> str:
        if not password:
            raise ValueError("Password must not be empty.")
        salt = bcrypt.gensalt(rounds=self.bcrypt_rounds)
        return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

    @staticmethod
    def _verify_password(password: str, password_hash: str) -> bool:
        if not password or not password_hash:
            return False
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))

    def _encrypt_credentials(self, credentials: Dict[str, Any]) -> str:
        payload = json.dumps(credentials, sort_keys=True).encode("utf-8")
        return self._fernet.encrypt(payload).decode("utf-8")

    def _decrypt_credentials(self, token: str) -> Dict[str, Any]:
        decrypted = self._fernet.decrypt(token.encode("utf-8")).decode("utf-8")
        return json.loads(decrypted)

    # --- Ownership Helpers ---
    @staticmethod
    def _require_owned(
        db: Session,
        model: Any,
        record_id: int,
        user_id: int,
        label: str,
        check_deleted: bool = False,
    ) -> Any:
        query = db.query(model).filter(
            model.id == record_id, model.user_id == user_id
        )
        if check_deleted and hasattr(model, "is_deleted"):
            query = query.filter(model.is_deleted.is_(False))
        row = query.first()
        if row is None:
            raise ValueError(f"{label} {record_id} not found for user {user_id}.")
        return row

    # --- Record Mappers ---
    @staticmethod
    def _to_user_record(row: UserModel) -> UserRecord:
        return UserRecord(
            id=row.id,
            email=row.email,
            full_name=row.full_name,
            is_active=row.is_active,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_template_record(row: TemplateModel) -> TemplateRecord:
        return TemplateRecord(
            id=row.id,
            user_id=row.user_id,
            name=row.name,
            schema=TemplateSchema(
                template_id=str(row.id),
                sheet_name=row.sheet_name,
                header_row_index=row.header_row_index,
                category_headers=list(row.category_headers_json or []),
                target_columns=list(row.target_columns_json or []),
                template_file_path=row.file_path,
            ),
            file_hash=row.file_hash or "",
            file_size_bytes=row.file_size_bytes or 0,
            is_deleted=bool(row.is_deleted),
            created_at=row.created_at,
        )

    @staticmethod
    def _to_mapping_profile_record(row: MappingProfileModel) -> MappingProfileRecord:
        spec = MappingSpec.from_json(
            {
                "name": row.name,
                "template_id": str(row.template_id),
                "version": row.version,
                "rules": list(row.rules_json or []),
                "defaults": dict(row.defaults_json or {}),
            }
        )
        return MappingProfileRecord(
            id=row.id,
            user_id=row.user_id,
            template_id=row.template_id,
            name=row.name,
            version=row.version,
            is_active=row.is_active,
            spec=spec,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_raw_file_record(row: RawFileModel) -> RawFileRecord:
        return RawFileRecord(
            id=row.id,
            user_id=row.user_id,
            filename=row.filename,
            file_path=row.file_path,
            columns=list(row.columns_json or []),
            row_count=row.row_count,
            file_hash=row.file_hash or "",
            file_size_bytes=row.file_size_bytes or 0,
            is_deleted=bool(row.is_deleted),
            uploaded_at=row.uploaded_at,
        )

    @staticmethod
    def _to_processed_file_record(row: ProcessedFileModel) -> ProcessedFileRecord:
        return ProcessedFileRecord(
            id=row.id,
            user_id=row.user_id,
            raw_file_id=row.raw_file_id,
            template_id=row.template_id,
            mapping_profile_id=row.mapping_profile_id,
            filename=row.filename,
            output_path=row.output_path,
            row_count=row.row_count,
            file_hash=row.file_hash or "",
            file_size_bytes=row.file_size_bytes or 0,
            is_deleted=bool(row.is_deleted),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_job_log_record(row: JobLogModel) -> JobLogRecord:
        return JobLogRecord(
            id=row.id,
            user_id=row.user_id,
            raw_file_id=row.raw_file_id,
            mapping_profile_id=row.mapping_profile_id,
            processed_file_id=row.processed_file_id,
            job_type=row.job_type or "excel_mapping",
            status=row.status,
            message=row.message,
            created_at=row.created_at,
            completed_at=row.completed_at,
        )

    @staticmethod
    def _to_marketplace_account_record(
        row: MarketplaceCredentialModel,
    ) -> MarketplaceAccountRecord:
        return MarketplaceAccountRecord(
            id=row.id,
            user_id=row.user_id,
            marketplace=row.marketplace,
            account_label=row.account_label,
            is_active=row.is_active,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_marketplace_upload_record(
        row: MarketplaceUploadModel,
    ) -> MarketplaceUploadRecord:
        return MarketplaceUploadRecord(
            id=row.id,
            user_id=row.user_id,
            processed_file_id=row.processed_file_id,
            credential_id=row.credential_id,
            marketplace=row.marketplace,
            external_feed_id=row.external_feed_id,
            status=row.status,
            message=row.message,
            raw_response=dict(row.raw_response_json or {}),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _to_staged_image_batch(row: StagedImageBatchModel) -> StagedAngleImages:
        return StagedAngleImages(
            batch_id=row.batch_id,
            sku_id=row.sku_id,
            base_image_column=row.base_image_column,
            base_image_url=row.base_image_url,
            processed_file_path=row.processed_file_path,
            processed_file_id=row.processed_file_id,
            requested_angles=list(row.requested_angles_json or []),
            preview_paths=dict(row.preview_paths_json or {}),
            status=row.status,
            approved_angles=list(row.approved_angles_json or []),
            approved=(row.status == "approved"),
            created_at=row.created_at,
            expires_at=row.expires_at,
        )

    @staticmethod
    def _to_generated_sku_image_record(
        row: GeneratedSKUImageModel,
    ) -> GeneratedSKUImageRecord:
        return GeneratedSKUImageRecord(
            id=row.id,
            user_id=row.user_id,
            raw_file_id=row.raw_file_id,
            processed_file_id=row.processed_file_id,
            staged_batch_id=row.staged_batch_id,
            sku_id=row.sku_id,
            base_image_column=row.base_image_column,
            base_image_url=row.base_image_url,
            approved_angles=list(row.approved_angles_json or []),
            hosted_urls=dict(row.hosted_urls_json or {}),
            updated_template_path=row.updated_template_path or "",
            created_at=row.created_at,
        )

    # --- Lifecycle ---
    def _ensure_database_exists(self) -> None:
        """Create the target PostgreSQL database automatically if it does not exist yet."""
        url = getattr(self.engine, "url", None)
        if url is None or not str(getattr(url, "drivername", "")).startswith("postgresql"):
            return
        target_db = (url.database or "").strip()
        if not target_db or target_db == "postgres":
            return

        admin_url = url.set(database="postgres")
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
        try:
            with admin_engine.connect() as conn:
                exists = conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                    {"db_name": target_db},
                ).scalar()
                if not exists:
                    quoted = admin_engine.dialect.identifier_preparer.quote(target_db)
                    conn.execute(text(f"CREATE DATABASE {quoted}"))
        finally:
            admin_engine.dispose()

    def init_schema(self) -> None:
        if self.engine is None:
            raise RuntimeError("Cannot create schema without an engine.")
        self._ensure_database_exists()
        Base.metadata.create_all(bind=self.engine)
        additive_columns = (
            "ALTER TABLE templates ADD COLUMN IF NOT EXISTS file_hash VARCHAR(64) NOT NULL DEFAULT ''",
            "ALTER TABLE templates ADD COLUMN IF NOT EXISTS file_size_bytes BIGINT NOT NULL DEFAULT 0",
            "ALTER TABLE templates ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE templates ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ",
            "ALTER TABLE raw_files ADD COLUMN IF NOT EXISTS file_hash VARCHAR(64) NOT NULL DEFAULT ''",
            "ALTER TABLE raw_files ADD COLUMN IF NOT EXISTS file_size_bytes BIGINT NOT NULL DEFAULT 0",
            "ALTER TABLE raw_files ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE raw_files ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS template_id INTEGER REFERENCES templates(id)",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS file_hash VARCHAR(64) NOT NULL DEFAULT ''",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS file_size_bytes BIGINT NOT NULL DEFAULT 0",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ",
            "ALTER TABLE processed_files ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
            "ALTER TABLE job_logs ADD COLUMN IF NOT EXISTS job_type VARCHAR(60) NOT NULL DEFAULT 'excel_mapping'",
            "ALTER TABLE job_logs ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ",
            "ALTER TABLE generated_sku_images ADD COLUMN IF NOT EXISTS processed_file_id INTEGER REFERENCES processed_files(id)",
            "ALTER TABLE generated_sku_images ADD COLUMN IF NOT EXISTS staged_batch_id VARCHAR(64)",
            "ALTER TABLE generated_sku_images ADD COLUMN IF NOT EXISTS approved_angles_json JSONB NOT NULL DEFAULT '[]'::jsonb",
            "ALTER TABLE generated_sku_images ADD COLUMN IF NOT EXISTS updated_template_path VARCHAR(512) NOT NULL DEFAULT ''",
        )
        with self._session_scope() as db:
            for stmt in additive_columns:
                db.execute(text(stmt))
            dialect = getattr(getattr(self.engine, "dialect", None), "name", "")
            if dialect == "postgresql":
                db.execute(
                    text("ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL")
                )
                db.execute(text("DROP INDEX IF EXISTS workspace_members_user_id_uq"))
                db.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS workspace_members_workspace_user_uq "
                        "ON workspace_members (workspace_id, user_id) "
                        "WHERE user_id IS NOT NULL"
                    )
                )

    def health_check(self) -> bool:
        with self._session_scope() as db:
            db.execute(text("SELECT 1"))
            return True

    # --- Users ---
    def create_user(
        self, email: str, password: str, full_name: Optional[str] = None
    ) -> UserRecord:
        clean_email = str(email).strip().lower()
        if not clean_email:
            raise ValueError("Email must not be empty.")
        pw_hash = self._hash_password(password)

        with self._session_scope() as db:
            existing = (
                db.query(UserModel).filter(UserModel.email == clean_email).first()
            )
            if existing is not None:
                raise ValueError(f"User with email '{clean_email}' already exists.")

            user = UserModel(
                email=clean_email,
                full_name=full_name.strip() if full_name else None,
                password_hash=pw_hash,
                is_active=True,
            )
            db.add(user)
            db.flush()
            db.refresh(user)
            return self._to_user_record(user)

    def authenticate_user(self, email: str, password: str) -> Optional[UserRecord]:
        clean_email = str(email).strip().lower()
        with self._session_scope() as db:
            user = db.query(UserModel).filter(UserModel.email == clean_email).first()
            if user is None or not user.is_active or not user.password_hash:
                return None
            if not self._verify_password(password, user.password_hash):
                return None
            return self._to_user_record(user)

    def get_user_by_id(self, user_id: int) -> Optional[UserRecord]:
        with self._session_scope() as db:
            user = db.query(UserModel).filter(UserModel.id == user_id).first()
            return self._to_user_record(user) if user else None

    def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        clean_email = str(email).strip().lower()
        with self._session_scope() as db:
            user = db.query(UserModel).filter(UserModel.email == clean_email).first()
            return self._to_user_record(user) if user else None

    # --- Variable Templates ---
    def save_template(
        self,
        user_id: int,
        name: str,
        schema: TemplateSchema,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> TemplateRecord:
        with self._session_scope() as db:
            row = TemplateModel(
                user_id=user_id,
                name=name.strip(),
                file_path=schema.template_file_path,
                sheet_name=schema.sheet_name,
                header_row_index=schema.header_row_index,
                category_headers_json=list(schema.category_headers),
                target_columns_json=list(schema.target_columns),
                file_hash=file_hash,
                file_size_bytes=file_size_bytes,
                is_deleted=False,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_template_record(row)

    def get_template(
        self, template_id: int, user_id: int
    ) -> Optional[TemplateRecord]:
        with self._session_scope() as db:
            row = (
                db.query(TemplateModel)
                .filter(
                    TemplateModel.id == template_id,
                    TemplateModel.user_id == user_id,
                    TemplateModel.is_deleted.is_(False),
                )
                .first()
            )
            return self._to_template_record(row) if row else None

    def list_templates(self, user_id: int) -> List[TemplateRecord]:
        with self._session_scope() as db:
            rows = (
                db.query(TemplateModel)
                .filter(
                    TemplateModel.user_id == user_id,
                    TemplateModel.is_deleted.is_(False),
                )
                .order_by(TemplateModel.created_at.desc(), TemplateModel.id.desc())
                .all()
            )
            return [self._to_template_record(r) for r in rows]

    def delete_template(self, template_id: int, user_id: int) -> bool:
        """Soft-delete template to preserve historical mapping_profiles and processed_files FK lineage."""
        with self._session_scope() as db:
            row = (
                db.query(TemplateModel)
                .filter(
                    TemplateModel.id == template_id,
                    TemplateModel.user_id == user_id,
                    TemplateModel.is_deleted.is_(False),
                )
                .first()
            )
            if row is None:
                return False
            row.is_deleted = True
            row.deleted_at = _utc_now()
            return True

    # --- Saved & Versioned Mappings ---
    def save_mapping_profile(
        self, user_id: int, spec: MappingSpec
    ) -> MappingProfileRecord:
        tpl_id = int(spec.template_id)
        serialized = spec.to_json()

        with self._session_scope() as db:
            self._require_owned(
                db, TemplateModel, tpl_id, user_id, "Template", check_deleted=True
            )

            max_ver = (
                db.query(func.max(MappingProfileModel.version))
                .filter(
                    MappingProfileModel.user_id == user_id,
                    MappingProfileModel.template_id == tpl_id,
                    MappingProfileModel.name == spec.name,
                )
                .scalar()
                or 0
            )
            if max_ver > 0:
                db.query(MappingProfileModel).filter(
                    MappingProfileModel.user_id == user_id,
                    MappingProfileModel.template_id == tpl_id,
                    MappingProfileModel.name == spec.name,
                    MappingProfileModel.is_active.is_(True),
                ).update({"is_active": False}, synchronize_session=False)

            row = MappingProfileModel(
                user_id=user_id,
                template_id=tpl_id,
                name=spec.name,
                version=max_ver + 1,
                is_active=True,
                rules_json=serialized["rules"],
                defaults_json=serialized["defaults"],
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_mapping_profile_record(row)

    def update_mapping_profile(
        self, profile_id: int, user_id: int, spec: MappingSpec
    ) -> MappingProfileRecord:
        serialized = spec.to_json()
        with self._session_scope() as db:
            existing = self._require_owned(
                db, MappingProfileModel, profile_id, user_id, "Mapping profile"
            )

            target_name = spec.name or existing.name
            target_tpl_id = existing.template_id

            max_ver = (
                db.query(func.max(MappingProfileModel.version))
                .filter(
                    MappingProfileModel.user_id == user_id,
                    MappingProfileModel.template_id == target_tpl_id,
                    MappingProfileModel.name == target_name,
                )
                .scalar()
                or existing.version
            )

            db.query(MappingProfileModel).filter(
                MappingProfileModel.user_id == user_id,
                MappingProfileModel.template_id == target_tpl_id,
                MappingProfileModel.name == target_name,
                MappingProfileModel.is_active.is_(True),
            ).update({"is_active": False}, synchronize_session=False)

            if target_name != existing.name:
                existing.is_active = False

            new_row = MappingProfileModel(
                user_id=user_id,
                template_id=target_tpl_id,
                name=target_name,
                version=max_ver + 1,
                is_active=True,
                rules_json=serialized["rules"],
                defaults_json=serialized["defaults"],
            )
            db.add(new_row)
            db.flush()
            db.refresh(new_row)
            return self._to_mapping_profile_record(new_row)

    def get_mapping_profile(
        self, profile_id: int, user_id: int
    ) -> Optional[MappingProfileRecord]:
        with self._session_scope() as db:
            row = (
                db.query(MappingProfileModel)
                .filter(
                    MappingProfileModel.id == profile_id,
                    MappingProfileModel.user_id == user_id,
                )
                .first()
            )
            return self._to_mapping_profile_record(row) if row else None

    def list_mapping_profiles(
        self,
        user_id: int,
        template_id: Optional[int] = None,
        active_only: bool = True,
    ) -> List[MappingProfileRecord]:
        with self._session_scope() as db:
            query = db.query(MappingProfileModel).filter(
                MappingProfileModel.user_id == user_id
            )
            if template_id is not None:
                query = query.filter(MappingProfileModel.template_id == template_id)
            if active_only:
                query = query.filter(MappingProfileModel.is_active.is_(True))

            rows = query.order_by(
                MappingProfileModel.template_id.asc(),
                MappingProfileModel.name.asc(),
                MappingProfileModel.version.desc(),
            ).all()
            return [self._to_mapping_profile_record(r) for r in rows]

    # --- Raw & Processed Files + Job Logs ---
    def save_raw_file(
        self,
        user_id: int,
        filename: str,
        file_path: str,
        columns: Optional[List[str]] = None,
        row_count: int = 0,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> RawFileRecord:
        with self._session_scope() as db:
            row = RawFileModel(
                user_id=user_id,
                filename=filename,
                file_path=file_path,
                columns_json=list(columns or []),
                row_count=row_count,
                file_hash=file_hash,
                file_size_bytes=file_size_bytes,
                is_deleted=False,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_raw_file_record(row)

    def get_raw_file(
        self, raw_file_id: int, user_id: int
    ) -> Optional[RawFileRecord]:
        with self._session_scope() as db:
            row = (
                db.query(RawFileModel)
                .filter(
                    RawFileModel.id == raw_file_id,
                    RawFileModel.user_id == user_id,
                    RawFileModel.is_deleted.is_(False),
                )
                .first()
            )
            return self._to_raw_file_record(row) if row else None

    def list_raw_files(self, user_id: int) -> List[RawFileRecord]:
        with self._session_scope() as db:
            rows = (
                db.query(RawFileModel)
                .filter(
                    RawFileModel.user_id == user_id,
                    RawFileModel.is_deleted.is_(False),
                )
                .order_by(RawFileModel.uploaded_at.desc(), RawFileModel.id.desc())
                .all()
            )
            return [self._to_raw_file_record(r) for r in rows]

    def save_processed_file(
        self,
        user_id: int,
        raw_file_id: int,
        filename: str,
        output_path: str,
        template_id: Optional[int] = None,
        mapping_profile_id: Optional[int] = None,
        row_count: int = 0,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> ProcessedFileRecord:
        with self._session_scope() as db:
            self._require_owned(
                db, RawFileModel, raw_file_id, user_id, "Raw file", check_deleted=True
            )
            if template_id is not None:
                self._require_owned(
                    db,
                    TemplateModel,
                    template_id,
                    user_id,
                    "Template",
                    check_deleted=True,
                )
            if mapping_profile_id is not None:
                self._require_owned(
                    db,
                    MappingProfileModel,
                    mapping_profile_id,
                    user_id,
                    "Mapping profile",
                )

            row = ProcessedFileModel(
                user_id=user_id,
                raw_file_id=raw_file_id,
                template_id=template_id,
                mapping_profile_id=mapping_profile_id,
                filename=filename,
                output_path=output_path,
                row_count=row_count,
                file_hash=file_hash,
                file_size_bytes=file_size_bytes,
                is_deleted=False,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_processed_file_record(row)

    def update_processed_file_metadata(
        self,
        file_id: int,
        user_id: int,
        output_path: Optional[str] = None,
        row_count: Optional[int] = None,
        file_hash: Optional[str] = None,
        file_size_bytes: Optional[int] = None,
    ) -> ProcessedFileRecord:
        with self._session_scope() as db:
            row = self._require_owned(
                db,
                ProcessedFileModel,
                file_id,
                user_id,
                "Processed file",
                check_deleted=True,
            )
            if output_path is not None:
                row.output_path = output_path
            if row_count is not None:
                row.row_count = row_count
            if file_hash is not None:
                row.file_hash = file_hash
            if file_size_bytes is not None:
                row.file_size_bytes = file_size_bytes
            row.updated_at = _utc_now()
            db.flush()
            db.refresh(row)
            return self._to_processed_file_record(row)

    def get_processed_file(
        self, file_id: int, user_id: int
    ) -> Optional[ProcessedFileRecord]:
        with self._session_scope() as db:
            row = (
                db.query(ProcessedFileModel)
                .filter(
                    ProcessedFileModel.id == file_id,
                    ProcessedFileModel.user_id == user_id,
                    ProcessedFileModel.is_deleted.is_(False),
                )
                .first()
            )
            return self._to_processed_file_record(row) if row else None

    def list_processed_files(self, user_id: int) -> List[ProcessedFileRecord]:
        with self._session_scope() as db:
            rows = (
                db.query(ProcessedFileModel)
                .filter(
                    ProcessedFileModel.user_id == user_id,
                    ProcessedFileModel.is_deleted.is_(False),
                )
                .order_by(
                    ProcessedFileModel.created_at.desc(),
                    ProcessedFileModel.id.desc(),
                )
                .all()
            )
            return [self._to_processed_file_record(r) for r in rows]

    def get_processed_file_lineage(
        self, file_id: int, user_id: int
    ) -> Optional[ProcessedFileLineageRecord]:
        with self._session_scope() as db:
            proc = (
                db.query(ProcessedFileModel)
                .filter(
                    ProcessedFileModel.id == file_id,
                    ProcessedFileModel.user_id == user_id,
                    ProcessedFileModel.is_deleted.is_(False),
                )
                .first()
            )
            if proc is None:
                return None

            jobs = (
                db.query(JobLogModel)
                .filter(
                    JobLogModel.user_id == user_id,
                    JobLogModel.processed_file_id == file_id,
                )
                .order_by(JobLogModel.created_at.desc(), JobLogModel.id.desc())
                .all()
            )
            images = (
                db.query(GeneratedSKUImageModel)
                .filter(
                    GeneratedSKUImageModel.user_id == user_id,
                    GeneratedSKUImageModel.processed_file_id == file_id,
                )
                .order_by(
                    GeneratedSKUImageModel.created_at.desc(),
                    GeneratedSKUImageModel.id.desc(),
                )
                .all()
            )
            uploads = (
                db.query(MarketplaceUploadModel)
                .filter(
                    MarketplaceUploadModel.user_id == user_id,
                    MarketplaceUploadModel.processed_file_id == file_id,
                )
                .order_by(
                    MarketplaceUploadModel.created_at.desc(),
                    MarketplaceUploadModel.id.desc(),
                )
                .all()
            )
            return ProcessedFileLineageRecord(
                processed_file=self._to_processed_file_record(proc),
                job_logs=[self._to_job_log_record(j) for j in jobs],
                generated_sku_images=[
                    self._to_generated_sku_image_record(img) for img in images
                ],
                marketplace_uploads=[
                    self._to_marketplace_upload_record(up) for up in uploads
                ],
            )

    def log_job(
        self,
        user_id: int,
        raw_file_id: int,
        status: str,
        message: str = "",
        mapping_profile_id: Optional[int] = None,
        processed_file_id: Optional[int] = None,
        job_type: str = "excel_mapping",
    ) -> JobLogRecord:
        with self._session_scope() as db:
            self._require_owned(
                db, RawFileModel, raw_file_id, user_id, "Raw file", check_deleted=True
            )
            if mapping_profile_id is not None:
                self._require_owned(
                    db,
                    MappingProfileModel,
                    mapping_profile_id,
                    user_id,
                    "Mapping profile",
                )
            if processed_file_id is not None:
                self._require_owned(
                    db,
                    ProcessedFileModel,
                    processed_file_id,
                    user_id,
                    "Processed file",
                    check_deleted=True,
                )

            completed_at = (
                _utc_now() if status in ("success", "error") else None
            )
            row = JobLogModel(
                user_id=user_id,
                raw_file_id=raw_file_id,
                mapping_profile_id=mapping_profile_id,
                processed_file_id=processed_file_id,
                job_type=job_type,
                status=status,
                message=message,
                completed_at=completed_at,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_job_log_record(row)

    def update_job_log(
        self,
        job_id: int,
        user_id: int,
        status: str,
        message: Optional[str] = None,
        processed_file_id: Optional[int] = None,
    ) -> JobLogRecord:
        with self._session_scope() as db:
            row = self._require_owned(db, JobLogModel, job_id, user_id, "Job log")
            if processed_file_id is not None:
                self._require_owned(
                    db,
                    ProcessedFileModel,
                    processed_file_id,
                    user_id,
                    "Processed file",
                    check_deleted=True,
                )
                row.processed_file_id = processed_file_id
            row.status = status
            if message is not None:
                row.message = message
            if status in ("success", "error"):
                row.completed_at = _utc_now()
            db.flush()
            db.refresh(row)
            return self._to_job_log_record(row)

    def list_job_logs(
        self, user_id: int, raw_file_id: Optional[int] = None
    ) -> List[JobLogRecord]:
        with self._session_scope() as db:
            query = db.query(JobLogModel).filter(JobLogModel.user_id == user_id)
            if raw_file_id is not None:
                query = query.filter(JobLogModel.raw_file_id == raw_file_id)
            rows = query.order_by(
                JobLogModel.created_at.desc(), JobLogModel.id.desc()
            ).all()
            return [self._to_job_log_record(r) for r in rows]

    # --- Marketplace Credentials & Uploads ---
    def save_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        credentials: Dict[str, Any],
        account_label: str = "default",
    ) -> MarketplaceAccountRecord:
        mp = str(marketplace).strip().lower()
        label = str(account_label or "default").strip()
        if not mp:
            raise ValueError("Marketplace name must not be empty.")
        if not credentials:
            raise ValueError("Credentials dictionary must not be empty.")

        encrypted = self._encrypt_credentials(credentials)

        with self._session_scope() as db:
            existing = (
                db.query(MarketplaceCredentialModel)
                .filter(
                    MarketplaceCredentialModel.user_id == user_id,
                    MarketplaceCredentialModel.marketplace == mp,
                    MarketplaceCredentialModel.account_label == label,
                )
                .first()
            )
            if existing is not None:
                existing.encrypted_credentials = encrypted
                existing.is_active = True
                db.flush()
                db.refresh(existing)
                return self._to_marketplace_account_record(existing)

            row = MarketplaceCredentialModel(
                user_id=user_id,
                marketplace=mp,
                account_label=label,
                encrypted_credentials=encrypted,
                is_active=True,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_marketplace_account_record(row)

    def get_marketplace_credential_bundle(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> Optional[Tuple[int, Dict[str, Any]]]:
        mp = str(marketplace).strip().lower()
        label = str(account_label or "default").strip()
        with self._session_scope() as db:
            row = (
                db.query(MarketplaceCredentialModel)
                .filter(
                    MarketplaceCredentialModel.user_id == user_id,
                    MarketplaceCredentialModel.marketplace == mp,
                    MarketplaceCredentialModel.account_label == label,
                    MarketplaceCredentialModel.is_active.is_(True),
                )
                .first()
            )
            if row is None:
                return None
            return row.id, self._decrypt_credentials(row.encrypted_credentials)

    def get_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> Optional[Dict[str, Any]]:
        bundle = self.get_marketplace_credential_bundle(
            user_id=user_id,
            marketplace=marketplace,
            account_label=account_label,
        )
        return bundle[1] if bundle is not None else None

    def list_marketplace_accounts(
        self, user_id: int, marketplace: Optional[str] = None
    ) -> List[MarketplaceAccountRecord]:
        with self._session_scope() as db:
            query = db.query(MarketplaceCredentialModel).filter(
                MarketplaceCredentialModel.user_id == user_id,
                MarketplaceCredentialModel.is_active.is_(True),
            )
            if marketplace is not None:
                query = query.filter(
                    MarketplaceCredentialModel.marketplace
                    == str(marketplace).strip().lower()
                )
            rows = query.order_by(
                MarketplaceCredentialModel.marketplace.asc(),
                MarketplaceCredentialModel.account_label.asc(),
            ).all()
            return [self._to_marketplace_account_record(r) for r in rows]

    def delete_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> bool:
        mp = str(marketplace).strip().lower()
        label = str(account_label or "default").strip()
        with self._session_scope() as db:
            row = (
                db.query(MarketplaceCredentialModel)
                .filter(
                    MarketplaceCredentialModel.user_id == user_id,
                    MarketplaceCredentialModel.marketplace == mp,
                    MarketplaceCredentialModel.account_label == label,
                )
                .first()
            )
            if row is None:
                return False
            db.delete(row)
            return True

    def create_marketplace_upload(
        self,
        user_id: int,
        processed_file_id: int,
        marketplace: str,
        status: str = "pending",
        credential_id: Optional[int] = None,
        external_feed_id: Optional[str] = None,
        message: str = "",
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> MarketplaceUploadRecord:
        mp = str(marketplace).strip().lower()
        with self._session_scope() as db:
            self._require_owned(
                db,
                ProcessedFileModel,
                processed_file_id,
                user_id,
                "Processed file",
                check_deleted=True,
            )
            if credential_id is not None:
                self._require_owned(
                    db,
                    MarketplaceCredentialModel,
                    credential_id,
                    user_id,
                    "Marketplace credential",
                )

            row = MarketplaceUploadModel(
                user_id=user_id,
                processed_file_id=processed_file_id,
                credential_id=credential_id,
                marketplace=mp,
                external_feed_id=external_feed_id,
                status=status,
                message=message,
                raw_response_json=dict(raw_response or {}),
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_marketplace_upload_record(row)

    def get_marketplace_upload(
        self, upload_id: int, user_id: int
    ) -> Optional[MarketplaceUploadRecord]:
        with self._session_scope() as db:
            row = (
                db.query(MarketplaceUploadModel)
                .filter(
                    MarketplaceUploadModel.id == upload_id,
                    MarketplaceUploadModel.user_id == user_id,
                )
                .first()
            )
            return self._to_marketplace_upload_record(row) if row else None

    def update_marketplace_upload(
        self,
        upload_id: int,
        user_id: int,
        status: str,
        external_feed_id: Optional[str] = None,
        message: Optional[str] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> MarketplaceUploadRecord:
        with self._session_scope() as db:
            row = self._require_owned(
                db, MarketplaceUploadModel, upload_id, user_id, "Marketplace upload"
            )
            row.status = status
            if external_feed_id is not None:
                row.external_feed_id = external_feed_id
            if message is not None:
                row.message = message
            if raw_response is not None:
                row.raw_response_json = dict(raw_response)
            db.flush()
            db.refresh(row)
            return self._to_marketplace_upload_record(row)

    def list_marketplace_uploads(
        self, user_id: int, processed_file_id: Optional[int] = None
    ) -> List[MarketplaceUploadRecord]:
        with self._session_scope() as db:
            query = db.query(MarketplaceUploadModel).filter(
                MarketplaceUploadModel.user_id == user_id
            )
            if processed_file_id is not None:
                query = query.filter(
                    MarketplaceUploadModel.processed_file_id == processed_file_id
                )
            rows = query.order_by(
                MarketplaceUploadModel.created_at.desc(),
                MarketplaceUploadModel.id.desc(),
            ).all()
            return [self._to_marketplace_upload_record(r) for r in rows]

    # --- Staged & Published AI SKU Images ---
    def create_staged_image_batch(
        self,
        user_id: int,
        staged: StagedAngleImages,
    ) -> StagedAngleImages:
        with self._session_scope() as db:
            if staged.processed_file_id is not None:
                self._require_owned(
                    db,
                    ProcessedFileModel,
                    staged.processed_file_id,
                    user_id,
                    "Processed file",
                    check_deleted=True,
                )

            row = StagedImageBatchModel(
                batch_id=staged.batch_id,
                user_id=user_id,
                processed_file_id=staged.processed_file_id,
                processed_file_path=staged.processed_file_path,
                sku_id=staged.sku_id,
                base_image_column=staged.base_image_column,
                base_image_url=staged.base_image_url,
                requested_angles_json=list(staged.requested_angles),
                preview_paths_json=dict(staged.preview_paths),
                approved_angles_json=list(staged.approved_angles),
                status=staged.status or "pending_approval",
                expires_at=staged.expires_at,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_staged_image_batch(row)

    def get_staged_image_batch(
        self, batch_id: str, user_id: int
    ) -> Optional[StagedAngleImages]:
        with self._session_scope() as db:
            row = (
                db.query(StagedImageBatchModel)
                .filter(
                    StagedImageBatchModel.batch_id == batch_id,
                    StagedImageBatchModel.user_id == user_id,
                )
                .first()
            )
            return self._to_staged_image_batch(row) if row else None

    def update_staged_image_batch_status(
        self,
        batch_id: str,
        user_id: int,
        status: str,
        approved_angles: Optional[List[str]] = None,
    ) -> StagedAngleImages:
        with self._session_scope() as db:
            row = (
                db.query(StagedImageBatchModel)
                .filter(
                    StagedImageBatchModel.batch_id == batch_id,
                    StagedImageBatchModel.user_id == user_id,
                )
                .first()
            )
            if row is None:
                raise ValueError(
                    f"Staged image batch '{batch_id}' not found for user {user_id}."
                )
            row.status = status
            if approved_angles is not None:
                row.approved_angles_json = list(approved_angles)
            db.flush()
            db.refresh(row)
            return self._to_staged_image_batch(row)

    def save_generated_sku_images(
        self,
        user_id: int,
        result: SKUImageGenerationResult,
        raw_file_id: Optional[int] = None,
    ) -> GeneratedSKUImageRecord:
        with self._session_scope() as db:
            if raw_file_id is not None:
                self._require_owned(
                    db, RawFileModel, raw_file_id, user_id, "Raw file", check_deleted=True
                )
            if result.processed_file_id is not None:
                self._require_owned(
                    db,
                    ProcessedFileModel,
                    result.processed_file_id,
                    user_id,
                    "Processed file",
                    check_deleted=True,
                )

            row = GeneratedSKUImageModel(
                user_id=user_id,
                raw_file_id=raw_file_id,
                processed_file_id=result.processed_file_id,
                staged_batch_id=result.staged_batch_id,
                sku_id=result.sku_id,
                base_image_column=result.base_image_column,
                base_image_url=result.base_image_url,
                approved_angles_json=list(result.approved_angles),
                hosted_urls_json=dict(result.generated_urls),
                updated_template_path=result.updated_template_path,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_generated_sku_image_record(row)

    def get_generated_sku_images(
        self,
        user_id: int,
        sku_id: str,
        base_image_url: Optional[str] = None,
    ) -> Optional[GeneratedSKUImageRecord]:
        with self._session_scope() as db:
            query = db.query(GeneratedSKUImageModel).filter(
                GeneratedSKUImageModel.user_id == user_id,
                GeneratedSKUImageModel.sku_id == str(sku_id).strip(),
            )
            if base_image_url is not None:
                query = query.filter(
                    GeneratedSKUImageModel.base_image_url == base_image_url.strip()
                )
            row = query.order_by(
                GeneratedSKUImageModel.created_at.desc(),
                GeneratedSKUImageModel.id.desc(),
            ).first()
            return self._to_generated_sku_image_record(row) if row else None

    def list_generated_sku_images(
        self,
        user_id: int,
        processed_file_id: Optional[int] = None,
        sku_id: Optional[str] = None,
    ) -> List[GeneratedSKUImageRecord]:
        with self._session_scope() as db:
            query = db.query(GeneratedSKUImageModel).filter(
                GeneratedSKUImageModel.user_id == user_id
            )
            if processed_file_id is not None:
                query = query.filter(
                    GeneratedSKUImageModel.processed_file_id == processed_file_id
                )
            if sku_id is not None:
                query = query.filter(
                    GeneratedSKUImageModel.sku_id == str(sku_id).strip()
                )
            rows = query.order_by(
                GeneratedSKUImageModel.created_at.desc(),
                GeneratedSKUImageModel.id.desc(),
            ).all()
            return [self._to_generated_sku_image_record(r) for r in rows]

    # --- Catazo Workspace Serialization & Helpers ---
    @staticmethod
    def _iso(dt: Optional[datetime]) -> Optional[str]:
        return dt.isoformat() if dt else None

    @staticmethod
    def _valid_uuid(value: Optional[str]) -> Optional[str]:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            return str(uuid.UUID(raw))
        except ValueError:
            return None

    @staticmethod
    def _normalize_marketplace_keys(keys: Optional[List[str]]) -> List[str]:
        if not keys:
            return []
        allowed = set(WORKSPACE_MARKETPLACE_KEYS)
        cleaned: List[str] = []
        for k in keys:
            s = str(k or "").strip().lower()
            if s and (s in allowed or s == "custom") and s not in cleaned:
                cleaned.append(s)
        return cleaned

    @staticmethod
    def _safe_float(val: Any) -> float:
        if val is None or val == "":
            return 0.0
        if isinstance(val, Decimal):
            return float(val)
        try:
            cleaned = str(val).replace(",", "").strip()
            return float(cleaned) if cleaned else 0.0
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _safe_int(val: Any) -> int:
        if val is None or val == "":
            return 0
        try:
            return int(float(str(val).replace(",", "").strip()))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _parse_date_range(
        date_from: Optional[str], date_to: Optional[str]
    ) -> Tuple[Optional[datetime], Optional[datetime]]:
        start_dt = None
        end_dt = None
        if date_from:
            try:
                start_dt = datetime.fromisoformat(date_from[:10]).replace(tzinfo=timezone.utc)
            except ValueError:
                start_dt = None
        if date_to:
            try:
                end_dt = datetime.fromisoformat(date_to[:10]).replace(tzinfo=timezone.utc) + timedelta(
                    days=1
                )
            except ValueError:
                end_dt = None
        return start_dt, end_dt

    def _to_workspace_dict(
        self, ws: WorkspaceModel, member: Optional[WorkspaceMemberModel] = None
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "id": str(ws.id),
            "workspace_key": ws.workspace_key,
            "name": ws.name,
            "owner_email": ws.owner_email,
            "created_at": self._iso(ws.created_at),
            "updated_at": self._iso(ws.updated_at),
        }
        if member is not None:
            payload["member"] = self._to_member_dict(member)
        return payload

    def _to_member_dict(self, m: WorkspaceMemberModel) -> Dict[str, Any]:
        return {
            "id": str(m.id),
            "workspace_id": str(m.workspace_id),
            "user_id": m.user_id,
            "email": m.email,
            "name": m.full_name or m.email,
            "full_name": m.full_name or m.email,
            "role": m.role,
            "marketplace_keys": list(m.marketplace_keys or []),
            "status": m.status,
            "invited_by": m.invited_by,
            "created_at": self._iso(m.created_at),
            "updated_at": self._iso(m.updated_at),
        }

    def _to_activity_dict(self, row: WorkspaceActivityModel) -> Dict[str, Any]:
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "actor_user_id": row.actor_user_id,
            "actor_email": row.actor_email,
            "actor_name": row.actor_name,
            "action": row.action,
            "target_type": row.target_type,
            "target_id": row.target_id,
            "details": dict(row.details or {}),
            "created_at": self._iso(row.created_at),
        }

    @staticmethod
    def _marketplace_label(key: Optional[str]) -> str:
        labels = {
            "myntra": "Myntra",
            "amazon": "Amazon",
            "flipkart": "Flipkart",
            "ajio": "AJIO",
            "nykaa": "Nykaa",
            "custom": "Custom",
        }
        k = str(key or "custom").strip().lower()
        return labels.get(k, k.title() or "Custom")

    def _to_ws_template_dict(self, row: MarketplaceTemplateModel) -> Dict[str, Any]:
        cfg = dict(row.config or {})
        default_start = max(2, int(row.header_row or 1) + 1)
        data_start = int(cfg.get("data_start_row") or default_start)
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "name": row.name,
            "template_name": row.name,
            "marketplace": row.marketplace,
            "marketplace_key": row.marketplace,
            "marketplace_label": self._marketplace_label(row.marketplace),
            "category": row.category,
            "sheet_name": row.sheet_name,
            "header_row": row.header_row,
            "data_start_row": data_start,
            "file_name": row.file_name,
            "file_size": row.file_size,
            "file_bytes": row.file_size,
            "active": True,
            "config": cfg,
            "created_at": self._iso(row.created_at),
            "updated_at": self._iso(row.updated_at),
        }

    def _to_run_dict(self, row: CatalogRunModel) -> Dict[str, Any]:
        summary = dict(row.summary or {})
        state_data = dict(row.state or {})
        indexed_count = summary.get("indexed_product_count")
        if indexed_count is None:
            indexed_count = (
                row.mapped_count
                if state_data.get("input_type") == "marketplace_ready"
                else 0
            )
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "title": row.title,
            "catalog_name": row.title,
            "marketplace": row.marketplace,
            "marketplace_key": row.marketplace,
            "marketplace_keys": state_data.get("marketplace_keys") or [row.marketplace],
            "template_id": str(row.template_id) if row.template_id else None,
            "template_ids": state_data.get("template_ids")
            or ([str(row.template_id)] if row.template_id else []),
            "source_file_name": row.source_file_name,
            "source_filename": row.source_file_name,
            "source_bytes": int(state_data.get("source_bytes") or 0),
            "source_sheet": state_data.get("source_sheet") or "",
            "source_headers": state_data.get("source_headers") or [],
            "source_row_count": row.source_row_count,
            "source_rows": row.source_row_count,
            "mapped_count": row.mapped_count,
            "indexed_product_count": int(indexed_count or 0),
            "ready_count": summary.get("ready_count", row.mapped_count),
            "review_count": summary.get("review_count", 0),
            "error_count": summary.get("error_count", 0),
            "catalog_status": summary.get("catalog_status", row.status),
            "destination_status": summary.get("destination_status", {}),
            "output_manifest": state_data.get("output_manifest", []),
            "input_type": state_data.get("input_type", "raw_catalog"),
            "status": row.status,
            "summary": summary,
            "state": state_data,
            "created_by": row.created_by,
            "created_at": self._iso(row.created_at),
            "updated_at": self._iso(row.updated_at),
        }

    def _to_version_dict(self, row: CatalogVersionModel) -> Dict[str, Any]:
        summary = dict(row.summary or {})
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "run_id": str(row.run_id) if row.run_id else None,
            "version_number": row.version_number,
            "marketplace": row.marketplace,
            "marketplace_key": row.marketplace,
            "template_id": str(row.template_id) if row.template_id else None,
            "file_name": row.file_name,
            "file_size": row.file_size,
            "file_bytes": row.file_size,
            "summary": summary,
            "version_note": summary.get("version_note", ""),
            "created_by": row.created_by,
            "created_at": self._iso(row.created_at),
        }

    def _to_media_dict(self, row: MediaAssetModel) -> Dict[str, Any]:
        asset_type = "ai_generated" if row.source == "ai_generated" else "original"
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "product_id": str(row.product_id) if row.product_id else None,
            "variant_id": str(row.product_id) if row.product_id else None,
            "sku": row.sku or "",
            "role": row.role or "main",
            "view_key": row.role or "main",
            "source": row.source or "upload",
            "asset_type": asset_type,
            "source_url": row.source_url or "",
            "asset_url": f"/api/media/files/{row.id}",
            "mime_type": row.mime_type or "image/jpeg",
            "bytes_size": row.bytes_size or 0,
            "status": row.status,
            "review_status": row.status,
            "created_at": self._iso(row.created_at),
        }

    def _to_report_dict(self, row: ReportExportModel) -> Dict[str, Any]:
        expires_dt = (row.created_at + timedelta(days=30)) if row.created_at else None
        meta = dict(row.metadata_json or {})
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "catalog_run_id": str(row.run_id) if row.run_id else None,
            "run_id": str(row.run_id) if row.run_id else None,
            "kind": row.kind,
            "marketplace": row.marketplace,
            "marketplace_key": row.marketplace,
            "title": row.title or row.file_name,
            "catalog_name": row.title or row.file_name,
            "file_name": row.file_name,
            "mime_type": row.mime_type,
            "file_size": row.file_size,
            "file_bytes": row.file_size,
            "metadata": meta,
            "created_by": row.created_by,
            "created_at": self._iso(row.created_at),
            "expires_at": self._iso(expires_dt),
        }

    @staticmethod
    def _connection_status_label(raw_status: Optional[str]) -> str:
        s = str(raw_status or "").strip().lower()
        if s == "connected":
            return "Connected"
        if s in ("", "pending_authorization", "not_connected", "setup_required"):
            return "Not connected"
        if "error" in s or "fail" in s:
            return "Connection error"
        return s.replace("_", " ").title()

    def _to_ws_account_dict(self, row: MarketplaceAccountModel) -> Dict[str, Any]:
        meta = dict(row.metadata_json or {})
        return {
            "id": str(row.id),
            "workspace_id": str(row.workspace_id),
            "marketplace": row.marketplace,
            "marketplace_key": row.marketplace,
            "account_name": row.account_name,
            "seller_id": row.seller_id,
            "seller_identifier": row.seller_id,
            "status": row.status,
            "connection_status": self._connection_status_label(row.status),
            "metadata": meta,
            "created_at": self._iso(row.created_at),
            "updated_at": self._iso(row.updated_at),
        }

    def _activate_pending_invites(
        self, db: Session, user: UserRecord
    ) -> List[WorkspaceMemberModel]:
        clean_email = (user.email or "").strip().lower()
        if not clean_email:
            return []
        pending = (
            db.query(WorkspaceMemberModel)
            .filter(
                WorkspaceMemberModel.email == clean_email,
                WorkspaceMemberModel.status.in_(("pending", "invited")),
            )
            .all()
        )
        activated: List[WorkspaceMemberModel] = []
        for member in pending:
            already = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.workspace_id == member.workspace_id,
                    WorkspaceMemberModel.user_id == user.id,
                )
                .first()
            )
            if already and already.id != member.id:
                continue
            member.user_id = user.id
            member.status = "active"
            if user.full_name and not member.full_name:
                member.full_name = user.full_name
            db.add(
                WorkspaceActivityModel(
                    workspace_id=member.workspace_id,
                    actor_user_id=user.id,
                    actor_email=user.email,
                    actor_name=user.full_name or user.email,
                    action="teammate_joined",
                    target_type="member",
                    target_id=str(member.id),
                    details={"email": user.email, "role": member.role},
                )
            )
            activated.append(member)
        if activated:
            db.flush()
        return activated

    def _resolve_workspace_member(
        self,
        db: Session,
        user: UserRecord,
        workspace_id: Optional[str] = None,
    ) -> Tuple[WorkspaceModel, WorkspaceMemberModel]:
        self._activate_pending_invites(db, user)

        if workspace_id is not None:
            valid_ws = self._valid_uuid(workspace_id)
            if not valid_ws:
                raise WorkspaceError(400, "Invalid workspace ID format.")
            row = (
                db.query(WorkspaceModel, WorkspaceMemberModel)
                .join(
                    WorkspaceMemberModel,
                    WorkspaceMemberModel.workspace_id == WorkspaceModel.id,
                )
                .filter(
                    WorkspaceModel.id == valid_ws,
                    WorkspaceMemberModel.user_id == user.id,
                    WorkspaceMemberModel.status == "active",
                )
                .first()
            )
            if not row:
                raise WorkspaceError(403, "You do not have access to this workspace.")
            return row[0], row[1]

        row = (
            db.query(WorkspaceModel, WorkspaceMemberModel)
            .join(
                WorkspaceMemberModel,
                WorkspaceMemberModel.workspace_id == WorkspaceModel.id,
            )
            .filter(
                WorkspaceMemberModel.user_id == user.id,
                WorkspaceMemberModel.status == "active",
            )
            .order_by(WorkspaceMemberModel.created_at.asc())
            .first()
        )
        if not row:
            raise WorkspaceError(404, "No workspace found. Complete workspace onboarding first.")
        return row[0], row[1]

    @staticmethod
    def _require_role(member: WorkspaceMemberModel, allowed_roles: Tuple[str, ...]) -> None:
        if member.role not in allowed_roles:
            raise WorkspaceError(
                403,
                f"Role '{member.role}' does not have permission for this action.",
            )

    @staticmethod
    def _require_marketplace_access(
        member: WorkspaceMemberModel, marketplace: str
    ) -> None:
        if member.role in ("owner", "admin"):
            return
        keys = set(member.marketplace_keys or [])
        if marketplace not in keys:
            raise WorkspaceError(
                403,
                f"You do not have permission for marketplace '{marketplace}'.",
            )

    def _log_activity_tx(
        self,
        db: Session,
        workspace_id: str,
        user: UserRecord,
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> WorkspaceActivityModel:
        row = WorkspaceActivityModel(
            workspace_id=workspace_id,
            actor_user_id=user.id,
            actor_email=user.email,
            actor_name=user.full_name or user.email,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=dict(details or {}),
        )
        db.add(row)
        db.flush()
        return row

    # --- Catazo Multi-Workspace, Team & Activity ---
    def list_user_workspaces(self, user: UserRecord) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            self._activate_pending_invites(db, user)
            rows = (
                db.query(WorkspaceModel, WorkspaceMemberModel)
                .join(
                    WorkspaceMemberModel,
                    WorkspaceMemberModel.workspace_id == WorkspaceModel.id,
                )
                .filter(
                    WorkspaceMemberModel.user_id == user.id,
                    WorkspaceMemberModel.status == "active",
                )
                .order_by(WorkspaceMemberModel.created_at.asc())
                .all()
            )
            return [self._to_workspace_dict(ws, member) for ws, member in rows]

    def create_workspace(
        self, user: UserRecord, full_name: str, workspace_name: str
    ) -> Dict[str, Any]:
        clean_ws = str(workspace_name or "").strip()
        if not clean_ws:
            raise WorkspaceError(400, "Workspace name is required.")
        clean_name = str(full_name or "").strip() or (user.full_name or user.email)

        with self._session_scope() as db:
            if full_name and full_name.strip():
                u_row = db.query(UserModel).filter(UserModel.id == user.id).first()
                if u_row:
                    u_row.full_name = full_name.strip()

            ws = WorkspaceModel(
                workspace_key=f"ws-{uuid.uuid4()}",
                name=clean_ws[:120],
                owner_email=(user.email or "").lower(),
            )
            db.add(ws)
            db.flush()

            member = WorkspaceMemberModel(
                workspace_id=ws.id,
                user_id=user.id,
                email=(user.email or "").lower(),
                full_name=clean_name,
                role="owner",
                marketplace_keys=list(WORKSPACE_MARKETPLACE_KEYS),
                status="active",
                invited_by=user.email,
            )
            db.add(member)
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "workspace_created",
                "workspace",
                str(ws.id),
                {"name": ws.name},
            )
            db.refresh(ws)
            db.refresh(member)
            return self._to_workspace_dict(ws, member)

    def get_workspace_context(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            return {
                "workspace": self._to_workspace_dict(ws),
                "member": self._to_member_dict(member),
            }

    def list_workspace_team(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            ws, me = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(me, ("owner", "admin"))
            rows = (
                db.query(WorkspaceMemberModel)
                .filter(WorkspaceMemberModel.workspace_id == ws.id)
                .order_by(WorkspaceMemberModel.created_at.asc())
                .all()
            )
            return {
                "members": [self._to_member_dict(r) for r in rows],
                "current_member": self._to_member_dict(me),
            }

    def invite_workspace_member(
        self,
        user: UserRecord,
        email: str,
        full_name: str = "",
        role: str = "marketplace_manager",
        marketplace_keys: Optional[List[str]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_email = str(email or "").strip().lower()
        if not clean_email or "@" not in clean_email:
            raise WorkspaceError(400, "Valid email address is required.")
        clean_role = str(role or "marketplace_manager").strip().lower()
        if clean_role not in WORKSPACE_TEAM_ROLES or clean_role == "owner":
            raise WorkspaceError(
                400,
                "Invited role must be admin, marketplace_manager, reviewer, editor, or viewer.",
            )

        if clean_role == "admin":
            cleaned_markets = list(WORKSPACE_MARKETPLACE_KEYS)
        else:
            cleaned_markets = self._normalize_marketplace_keys(marketplace_keys)
            if not cleaned_markets:
                raise WorkspaceError(
                    400, "Select at least one configured marketplace for this role."
                )

        with self._session_scope() as db:
            ws, actor = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(actor, ("owner", "admin"))
            existing = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.workspace_id == ws.id,
                    WorkspaceMemberModel.email == clean_email,
                )
                .first()
            )
            if existing and existing.status == "active":
                raise WorkspaceError(409, f"{clean_email} is already in this workspace.")

            existing_user = (
                db.query(UserModel).filter(UserModel.email == clean_email).first()
            )
            resolved_name = (
                full_name.strip()
                if full_name and full_name.strip()
                else ((existing_user.full_name if existing_user else "") or clean_email.split("@")[0])
            )
            target_status = "active" if (existing_user and existing_user.is_active) else "pending"

            if existing is not None:
                existing.user_id = existing_user.id if existing_user else None
                existing.full_name = resolved_name
                existing.role = clean_role
                existing.marketplace_keys = cleaned_markets
                existing.status = target_status
                existing.invited_by = user.email
                member = existing
            else:
                member = WorkspaceMemberModel(
                    workspace_id=ws.id,
                    user_id=existing_user.id if existing_user else None,
                    email=clean_email,
                    full_name=resolved_name,
                    role=clean_role,
                    marketplace_keys=cleaned_markets,
                    status=target_status,
                    invited_by=user.email,
                )
                db.add(member)

            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "teammate_invited",
                "member",
                str(member.id),
                {"email": clean_email, "role": clean_role, "marketplace_keys": cleaned_markets},
            )
            db.refresh(member)
            return self._to_member_dict(member)

    def update_workspace_member(
        self,
        user: UserRecord,
        member_id: str,
        role: Optional[str] = None,
        marketplace_keys: Optional[List[str]] = None,
        status: Optional[str] = None,
        full_name: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(member_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid member ID.")

        with self._session_scope() as db:
            ws, actor = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(actor, ("owner", "admin"))
            target = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.id == valid_id,
                    WorkspaceMemberModel.workspace_id == ws.id,
                )
                .first()
            )
            if not target:
                raise WorkspaceError(404, "Team member not found.")
            if target.role == "owner" and role and role != "owner":
                raise WorkspaceError(400, "Owner role cannot be downgraded.")

            if role is not None:
                clean_role = role.strip().lower()
                if clean_role not in WORKSPACE_TEAM_ROLES:
                    raise WorkspaceError(400, f"Invalid role '{role}'.")
                if clean_role == "owner" and target.role != "owner":
                    raise WorkspaceError(400, "Cannot promote member to owner.")
                target.role = clean_role
            if target.role == "admin":
                target.marketplace_keys = list(WORKSPACE_MARKETPLACE_KEYS)
            elif marketplace_keys is not None:
                cleaned_markets = self._normalize_marketplace_keys(marketplace_keys)
                if not cleaned_markets and target.role != "owner":
                    raise WorkspaceError(
                        400, "Select at least one configured marketplace for this role."
                    )
                target.marketplace_keys = cleaned_markets
            if status is not None:
                target.status = status.strip().lower()
            if full_name is not None:
                target.full_name = full_name.strip()

            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "teammate_permissions_updated",
                "member",
                str(target.id),
                {"email": target.email, "role": target.role, "status": target.status, "marketplace_keys": list(target.marketplace_keys or [])},
            )
            db.refresh(target)
            return self._to_member_dict(target)

    def remove_workspace_member(
        self, user: UserRecord, member_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(member_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid member ID.")

        with self._session_scope() as db:
            ws, actor = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(actor, ("owner", "admin"))
            target = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.id == valid_id,
                    WorkspaceMemberModel.workspace_id == ws.id,
                )
                .first()
            )
            if not target:
                raise WorkspaceError(404, "Team member not found.")
            if target.role == "owner":
                raise WorkspaceError(400, "Workspace owner cannot be removed.")

            removed_email = target.email
            if target.status in ("pending", "invited"):
                db.delete(target)
                action_name = "teammate_invite_cancelled"
            else:
                target.status = "suspended"
                action_name = "teammate_deactivated"
                db.flush()

            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                action_name,
                "member",
                valid_id,
                {"email": removed_email},
            )
            return {"ok": True, "removed_id": valid_id, "status": "deleted" if action_name == "teammate_invite_cancelled" else "suspended"}

    def list_workspace_activity(
        self,
        user: UserRecord,
        limit: int = 80,
        action_filter: Optional[str] = None,
        q: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_dt, end_dt = self._parse_date_range(date_from, date_to)
        with self._session_scope() as db:
            ws, actor = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(actor, ("owner", "admin"))
            query = db.query(WorkspaceActivityModel).filter(
                WorkspaceActivityModel.workspace_id == ws.id
            )
            if action_filter and action_filter.strip():
                query = query.filter(
                    WorkspaceActivityModel.action.ilike(f"%{action_filter.strip()}%")
                )
            if q and q.strip():
                pat = f"%{q.strip()}%"
                query = query.filter(
                    or_(
                        WorkspaceActivityModel.action.ilike(pat),
                        WorkspaceActivityModel.actor_email.ilike(pat),
                        WorkspaceActivityModel.actor_name.ilike(pat),
                    )
                )
            if start_dt:
                query = query.filter(WorkspaceActivityModel.created_at >= start_dt)
            if end_dt:
                query = query.filter(WorkspaceActivityModel.created_at < end_dt)

            total = query.count()
            safe_size = max(1, min(int(page_size or limit or 25), 100))
            pages = max(1, (total + safe_size - 1) // safe_size)
            safe_page = max(1, min(int(page or 1), pages))
            rows = (
                query.order_by(WorkspaceActivityModel.created_at.desc())
                .offset((safe_page - 1) * safe_size)
                .limit(safe_size)
                .all()
            )
            serialized = [self._to_activity_dict(r) for r in rows]
            return {
                "activities": serialized,
                "activity": serialized,
                "events": serialized,
                "total": total,
                "page": safe_page,
                "pages": pages,
                "plan_name": "Freemium",
                "history_days": 30,
            }

    def record_workspace_activity(
        self,
        user: UserRecord,
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            row = self._log_activity_tx(
                db,
                str(ws.id),
                user,
                str(action or "activity").strip()[:120],
                target_type,
                target_id,
                details,
            )
            db.refresh(row)
            return self._to_activity_dict(row)

    # --- Catazo Workspace Templates ---
    def list_workspace_templates(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            rows = (
                db.query(MarketplaceTemplateModel)
                .filter(MarketplaceTemplateModel.workspace_id == ws.id)
                .order_by(MarketplaceTemplateModel.updated_at.desc())
                .all()
            )
            return [self._to_ws_template_dict(r) for r in rows]

    def save_workspace_template(
        self,
        user: UserRecord,
        name: str,
        marketplace: str,
        category: str,
        sheet_name: str,
        header_row: int,
        file_name: str,
        file_data: bytes,
        config_dict: Optional[Dict[str, Any]] = None,
        template_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_mp = str(marketplace or "custom").strip().lower()
        clean_name = str(name or "").strip()
        if not clean_name:
            raise WorkspaceError(400, "Template name is required.")
        if not file_data:
            raise WorkspaceError(400, "Template file is empty.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            self._require_marketplace_access(member, clean_mp)

            cfg = get_config(env_file=None)
            tpl_dir = cfg.upload_dir / "workspace_templates" / str(ws.id)
            tpl_dir.mkdir(parents=True, exist_ok=True)
            safe_file = f"{uuid.uuid4().hex}_{Path(file_name or 'template.xlsx').name}"
            disk_path = tpl_dir / safe_file
            disk_path.write_bytes(file_data)

            row = None
            if template_id:
                valid_id = self._valid_uuid(template_id)
                if valid_id:
                    row = (
                        db.query(MarketplaceTemplateModel)
                        .filter(
                            MarketplaceTemplateModel.id == valid_id,
                            MarketplaceTemplateModel.workspace_id == ws.id,
                        )
                        .first()
                    )

            if row is None:
                row = MarketplaceTemplateModel(
                    workspace_id=ws.id,
                    name=clean_name,
                    marketplace=clean_mp,
                    category=str(category or "Apparel").strip(),
                    sheet_name=str(sheet_name or "Sheet1").strip(),
                    header_row=max(1, int(header_row or 1)),
                    file_name=Path(file_name or "template.xlsx").name,
                    file_size=len(file_data),
                    file_data=file_data,
                    file_path=str(disk_path),
                    config=dict(config_dict or {}),
                )
                db.add(row)
                action_name = "template_uploaded"
            else:
                row.name = clean_name
                row.marketplace = clean_mp
                row.category = str(category or row.category).strip()
                row.sheet_name = str(sheet_name or row.sheet_name).strip()
                row.header_row = max(1, int(header_row or row.header_row))
                row.file_name = Path(file_name or row.file_name).name
                row.file_size = len(file_data)
                row.file_data = file_data
                row.file_path = str(disk_path)
                if config_dict is not None:
                    row.config = dict(config_dict)
                action_name = "template_updated"

            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                action_name,
                "template",
                str(row.id),
                {"name": row.name, "marketplace": row.marketplace, "category": row.category},
            )
            db.refresh(row)
            return self._to_ws_template_dict(row)

    def get_workspace_template_file(
        self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None
    ) -> Tuple[str, bytes]:
        valid_id = self._valid_uuid(template_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid template ID.")
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            row = (
                db.query(MarketplaceTemplateModel)
                .filter(
                    MarketplaceTemplateModel.id == valid_id,
                    MarketplaceTemplateModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Template not found.")
            data = bytes(row.file_data or b"")
            if not data and row.file_path and Path(row.file_path).is_file():
                data = Path(row.file_path).read_bytes()
            return row.file_name or "template.xlsx", data

    def update_workspace_template(
        self,
        user: UserRecord,
        template_id: str,
        config_dict: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        category: Optional[str] = None,
        sheet_name: Optional[str] = None,
        header_row: Optional[int] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(template_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid template ID.")
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            row = (
                db.query(MarketplaceTemplateModel)
                .filter(
                    MarketplaceTemplateModel.id == valid_id,
                    MarketplaceTemplateModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Template not found.")
            self._require_marketplace_access(member, row.marketplace)

            if name is not None and name.strip():
                row.name = name.strip()
            if category is not None and category.strip():
                row.category = category.strip()
            if sheet_name is not None and sheet_name.strip():
                row.sheet_name = sheet_name.strip()
            if header_row is not None:
                row.header_row = max(1, int(header_row))
            if config_dict is not None:
                merged = dict(row.config or {})
                merged.update(config_dict)
                row.config = merged

            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "template_updated",
                "template",
                str(row.id),
                {"name": row.name},
            )
            db.refresh(row)
            return self._to_ws_template_dict(row)

    def delete_workspace_template(
        self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(template_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid template ID.")
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            row = (
                db.query(MarketplaceTemplateModel)
                .filter(
                    MarketplaceTemplateModel.id == valid_id,
                    MarketplaceTemplateModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Template not found.")
            self._require_marketplace_access(member, row.marketplace)
            tpl_name = row.name
            db.delete(row)
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "template_deleted",
                "template",
                valid_id,
                {"name": tpl_name},
            )
            return {"ok": True, "deleted_id": valid_id}

    # --- Catazo Catalog Runs & Versions ---
    def list_catalog_runs(
        self,
        user: UserRecord,
        summary_only: bool = False,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 50,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_dt, end_dt = self._parse_date_range(date_from, date_to)
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            query = db.query(CatalogRunModel).filter(CatalogRunModel.workspace_id == ws.id)
            if start_dt:
                query = query.filter(CatalogRunModel.created_at >= start_dt)
            if end_dt:
                query = query.filter(CatalogRunModel.created_at < end_dt)

            rows = (
                query.order_by(CatalogRunModel.created_at.desc())
                .limit(max(1, min(int(limit or 50), 300)))
                .all()
            )
            serialized = [self._to_run_dict(r) for r in rows]

            if not summary_only:
                return {"runs": serialized}

            by_market: Dict[str, Dict[str, Any]] = {}
            by_day: Dict[str, int] = {}
            total_products = 0
            ready_products = 0
            attention_products = 0
            for r in rows:
                summary = dict(r.summary or {})
                mp = r.marketplace or "custom"
                row_products = int(r.mapped_count or r.source_row_count or 0)
                total_products += row_products
                ready_products += int(summary.get("ready_count", row_products) or 0)
                attention_products += int(summary.get("error_count", 0) or 0) + int(
                    summary.get("review_count", 0) or 0
                )
                entry = by_market.setdefault(
                    mp, {"marketplace_key": mp, "catalog_count": 0, "product_count": 0}
                )
                entry["catalog_count"] += 1
                entry["product_count"] += row_products
                if r.created_at:
                    day_key = r.created_at.date().isoformat()
                    by_day[day_key] = by_day.get(day_key, 0) + 1

            timeline = [
                {"date": d, "label": d[5:], "catalog_count": c}
                for d, c in sorted(by_day.items())
            ]
            return {
                "summary": {
                    "total_catalogs": len(rows),
                    "total_products": total_products,
                    "ready_products": ready_products,
                    "attention_products": attention_products,
                },
                "marketplaces": list(by_market.values()),
                "timeline": timeline,
            }

    def create_catalog_run(
        self,
        user: UserRecord,
        title: str,
        marketplace: str,
        template_id: Optional[str] = None,
        source_file_name: str = "",
        source_row_count: int = 0,
        summary: Optional[Dict[str, Any]] = None,
        state: Optional[Dict[str, Any]] = None,
        source_file_bytes: Optional[bytes] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_mp = str(marketplace or "custom").strip().lower()
        clean_tpl_id = self._valid_uuid(template_id)

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            self._require_marketplace_access(member, clean_mp)

            state_dict = dict(state or {})
            if source_file_bytes:
                state_dict.setdefault("source_bytes", len(source_file_bytes))

            row = CatalogRunModel(
                workspace_id=ws.id,
                title=(title or source_file_name or "Catalog Run").strip()[:255],
                marketplace=clean_mp,
                template_id=clean_tpl_id,
                source_file_name=Path(source_file_name or "").name if source_file_name else "",
                source_row_count=max(0, int(source_row_count or 0)),
                mapped_count=max(0, int(source_row_count or 0)),
                status="draft",
                summary=dict(summary or {}),
                state=state_dict,
                created_by=user.email,
            )
            db.add(row)
            db.flush()

            if source_file_bytes:
                ver = CatalogVersionModel(
                    workspace_id=ws.id,
                    run_id=row.id,
                    version_number=1,
                    marketplace=clean_mp,
                    template_id=clean_tpl_id,
                    file_name=row.source_file_name or "catalog.xlsx",
                    file_size=len(source_file_bytes),
                    file_data=source_file_bytes,
                    summary={"version_note": "Initial catalog workbook"},
                    created_by=user.email,
                )
                db.add(ver)

            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "catalog_run_created",
                "catalog_run",
                str(row.id),
                {"title": row.title, "marketplace": row.marketplace, "rows": row.source_row_count},
            )
            db.refresh(row)
            return self._to_run_dict(row)

    def get_catalog_run(
        self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(run_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid run ID.")
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            row = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == valid_id,
                    CatalogRunModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Catalog run not found.")
            return self._to_run_dict(row)

    def update_catalog_run(
        self,
        user: UserRecord,
        run_id: str,
        payload: Dict[str, Any],
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(run_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid run ID.")
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            row = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == valid_id,
                    CatalogRunModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Catalog run not found.")
            self._require_marketplace_access(member, row.marketplace)

            summary = dict(row.summary or {})
            state_data = dict(row.state or {})

            if "status" in payload and payload["status"]:
                row.status = str(payload["status"]).strip()[:50]
            if "title" in payload and payload["title"]:
                row.title = str(payload["title"]).strip()[:255]
            if "mapped_count" in payload and payload["mapped_count"] is not None:
                row.mapped_count = int(payload["mapped_count"])
            for k in ("ready_count", "review_count", "error_count", "catalog_status", "destination_status"):
                if k in payload and payload[k] is not None:
                    summary[k] = payload[k]
            if isinstance(payload.get("summary"), dict):
                summary.update(payload["summary"])
            if "output_manifest" in payload and payload["output_manifest"] is not None:
                state_data["output_manifest"] = payload["output_manifest"]
            if isinstance(payload.get("state"), dict):
                state_data.update(payload["state"])

            row.summary = summary
            row.state = state_data
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "catalog_run_updated",
                "catalog_run",
                str(row.id),
                {"status": row.status, "title": row.title},
            )
            db.refresh(row)
            return self._to_run_dict(row)

    def list_catalog_versions(
        self,
        user: UserRecord,
        run_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            query = db.query(CatalogVersionModel).filter(
                CatalogVersionModel.workspace_id == ws.id
            )
            if run_id:
                valid_run = self._valid_uuid(run_id)
                if not valid_run:
                    raise WorkspaceError(400, "Invalid run ID.")
                query = query.filter(CatalogVersionModel.run_id == valid_run)
            rows = query.order_by(
                CatalogVersionModel.version_number.desc(),
                CatalogVersionModel.created_at.desc(),
            ).all()
            return [self._to_version_dict(r) for r in rows]

    def create_catalog_version(
        self,
        user: UserRecord,
        run_id: str,
        file_name: str,
        file_data: bytes,
        marketplace: str = "",
        template_id: Optional[str] = None,
        summary: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        valid_run = self._valid_uuid(run_id)
        if not valid_run:
            raise WorkspaceError(400, "Invalid run ID.")
        if not file_data:
            raise WorkspaceError(400, "Catalog version file cannot be empty.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            run_row = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == valid_run,
                    CatalogRunModel.workspace_id == ws.id,
                )
                .first()
            )
            if not run_row:
                raise WorkspaceError(404, "Catalog run not found.")

            clean_mp = (marketplace or run_row.marketplace or "custom").strip().lower()
            self._require_marketplace_access(member, clean_mp)

            max_ver = (
                db.query(func.max(CatalogVersionModel.version_number))
                .filter(
                    CatalogVersionModel.workspace_id == ws.id,
                    CatalogVersionModel.run_id == run_row.id,
                )
                .scalar()
                or 0
            )
            cfg = get_config(env_file=None)
            ver_dir = cfg.output_dir / "catalog_versions" / str(ws.id)
            ver_dir.mkdir(parents=True, exist_ok=True)
            safe_name = Path(file_name or f"catalog_v{max_ver + 1}.xlsx").name
            disk_path = ver_dir / f"{uuid.uuid4().hex}_{safe_name}"
            disk_path.write_bytes(file_data)

            ver = CatalogVersionModel(
                workspace_id=ws.id,
                run_id=run_row.id,
                version_number=int(max_ver) + 1,
                marketplace=clean_mp,
                template_id=self._valid_uuid(template_id) or run_row.template_id,
                file_name=safe_name,
                file_size=len(file_data),
                file_data=file_data,
                file_path=str(disk_path),
                summary=dict(summary or {}),
                created_by=user.email,
            )
            db.add(ver)
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "catalog_version_saved",
                "catalog_version",
                str(ver.id),
                {"run_id": str(run_row.id), "version_number": ver.version_number, "file_name": safe_name},
            )
            db.refresh(ver)
            return self._to_version_dict(ver)

    def get_latest_catalog_version_file(
        self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_run = self._valid_uuid(run_id)
        if not valid_run:
            raise WorkspaceError(400, "Invalid run ID.")
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            ver = (
                db.query(CatalogVersionModel)
                .filter(
                    CatalogVersionModel.workspace_id == ws.id,
                    CatalogVersionModel.run_id == valid_run,
                )
                .order_by(
                    CatalogVersionModel.version_number.desc(),
                    CatalogVersionModel.created_at.desc(),
                )
                .first()
            )
            if not ver:
                raise WorkspaceError(404, "No workbook version saved for this catalog run yet.")
            data = bytes(ver.file_data or b"")
            if not data and ver.file_path and Path(ver.file_path).is_file():
                data = Path(ver.file_path).read_bytes()
            return {
                "id": str(ver.id),
                "version_number": ver.version_number,
                "file_name": ver.file_name,
                "base64": base64.b64encode(data).decode("ascii"),
            }

    # --- Catazo Workspace Products ---
    def list_workspace_products(
        self,
        user: UserRecord,
        run_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        search: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            query = db.query(ProductModel).filter(ProductModel.workspace_id == ws.id)
            if run_id:
                valid_run = self._valid_uuid(run_id)
                if not valid_run:
                    raise WorkspaceError(400, "Invalid run ID.")
                prod_ids = [
                    r[0]
                    for r in db.query(MarketplaceListingModel.product_id)
                    .filter(
                        MarketplaceListingModel.workspace_id == ws.id,
                        MarketplaceListingModel.last_run_id == valid_run,
                    )
                    .distinct()
                    .all()
                ]
                if not prod_ids:
                    return []
                query = query.filter(ProductModel.id.in_(prod_ids))
            if status_filter and status_filter.strip():
                query = query.filter(ProductModel.status == status_filter.strip().lower())
            if search and search.strip():
                pat = f"%{search.strip()}%"
                query = query.filter(
                    or_(
                        ProductModel.sku.ilike(pat),
                        ProductModel.title.ilike(pat),
                        ProductModel.brand.ilike(pat),
                        ProductModel.style_group_id.ilike(pat),
                    )
                )

            products = query.order_by(ProductModel.updated_at.desc()).limit(500).all()
            if not products:
                return []
            p_ids = [p.id for p in products]

            variants_by_pid: Dict[str, List[Dict[str, Any]]] = {}
            for v in (
                db.query(ProductVariantModel)
                .filter(ProductVariantModel.product_id.in_(p_ids))
                .all()
            ):
                variants_by_pid.setdefault(str(v.product_id), []).append(
                    {
                        "id": str(v.id),
                        "variant_sku": v.variant_sku,
                        "size": v.size,
                        "color": v.color,
                        "mrp": float(v.mrp or 0),
                        "selling_price": float(v.selling_price or 0),
                        "stock_qty": v.stock_qty,
                        "barcode": v.barcode,
                    }
                )

            listings_by_pid: Dict[str, List[Dict[str, Any]]] = {}
            for l_row in (
                db.query(MarketplaceListingModel)
                .filter(MarketplaceListingModel.product_id.in_(p_ids))
                .all()
            ):
                listings_by_pid.setdefault(str(l_row.product_id), []).append(
                    {
                        "id": str(l_row.id),
                        "marketplace": l_row.marketplace,
                        "marketplace_key": l_row.marketplace,
                        "listing_id": l_row.listing_id,
                        "status": l_row.status,
                        "validation_errors": list(l_row.validation_errors or []),
                        "last_run_id": str(l_row.last_run_id) if l_row.last_run_id else None,
                    }
                )

            media_counts: Dict[str, Dict[str, int]] = {}
            for asset in (
                db.query(MediaAssetModel)
                .filter(MediaAssetModel.product_id.in_(p_ids))
                .all()
            ):
                pid_key = str(asset.product_id)
                c = media_counts.setdefault(
                    pid_key, {"total": 0, "approved": 0, "pending": 0}
                )
                c["total"] += 1
                if asset.status == "approved":
                    c["approved"] += 1
                elif asset.status == "pending_review":
                    c["pending"] += 1

            accounts_by_mp: Dict[str, str] = {}
            for acct in (
                db.query(MarketplaceAccountModel)
                .filter(MarketplaceAccountModel.workspace_id == ws.id)
                .all()
            ):
                accounts_by_mp.setdefault(acct.marketplace, acct.account_name)

            results: List[Dict[str, Any]] = []
            for p in products:
                attrs = dict(p.attributes or {})
                p_variants = variants_by_pid.get(str(p.id), [])
                p_listings = listings_by_pid.get(str(p.id), [])
                first_listing = p_listings[0] if p_listings else {}
                skus = [v["variant_sku"] for v in p_variants if v.get("variant_sku")] or [p.sku]
                m_counts = media_counts.get(str(p.id), {"total": 0, "approved": 0, "pending": 0})
                results.append(
                    {
                        "id": str(p.id),
                        "product_id": str(p.id),
                        "listing_id": first_listing.get("id") or str(p.id),
                        "workspace_id": str(p.workspace_id),
                        "sku": p.sku,
                        "sku_list": ", ".join(skus),
                        "sku_count": len(skus),
                        "product_key": p.style_group_id or p.sku,
                        "style_group_id": p.style_group_id,
                        "title": p.title,
                        "brand": p.brand,
                        "category": p.category,
                        "template_category": p.category,
                        "marketplace_primary": p.marketplace_primary,
                        "marketplace_key": p.marketplace_primary,
                        "marketplace_label": self._marketplace_label(p.marketplace_primary),
                        "seller_account_label": accounts_by_mp.get(p.marketplace_primary, "Not connected"),
                        "primary_image_url": p.primary_image_url,
                        "status": p.status,
                        "listing_status": first_listing.get("status") or p.status or "In Catazo",
                        "image_count": m_counts["total"],
                        "approved_image_count": m_counts["approved"],
                        "pending_image_count": m_counts["pending"],
                        "attributes": attrs,
                        "source_run_id": attrs.get("source_run_id"),
                        "template_id": attrs.get("template_id"),
                        "variants": p_variants,
                        "listings": p_listings,
                        "created_at": self._iso(p.created_at),
                        "updated_at": self._iso(p.updated_at),
                    }
                )
            return results

    def import_workspace_products(
        self,
        user: UserRecord,
        rows: List[Dict[str, Any]],
        run_id: Optional[str] = None,
        template_ids: Optional[List[str]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not rows:
            return {"imported_rows": 0, "products": []}
        valid_run = self._valid_uuid(run_id)

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)

            run_row = None
            if valid_run:
                run_row = (
                    db.query(CatalogRunModel)
                    .filter(
                        CatalogRunModel.id == valid_run,
                        CatalogRunModel.workspace_id == ws.id,
                    )
                    .first()
                )

            tpl_id = self._valid_uuid(template_ids[0]) if template_ids else (
                str(run_row.template_id) if run_row and run_row.template_id else None
            )
            default_mp = run_row.marketplace if run_row else "myntra"
            self._require_marketplace_access(member, default_mp)

            imported = 0
            for item in rows:
                sku = str(item.get("sku") or item.get("SKU") or "").strip()
                if not sku:
                    continue
                style_group = str(
                    item.get("product_key")
                    or item.get("style_group_id")
                    or item.get("styleId")
                    or sku
                ).strip()
                title = str(item.get("title") or item.get("name") or sku).strip()[:500]
                brand = str(item.get("brand") or "").strip()[:255]
                category = str(item.get("category") or "").strip()[:255]
                image_urls = item.get("image_urls") or []
                primary_img = str(
                    item.get("primary_image_url")
                    or (image_urls[0] if isinstance(image_urls, list) and image_urls else "")
                ).strip()

                raw_status = str(item.get("status") or "ready").strip().lower()
                if raw_status not in ALLOWED_CATALOG_STATUSES:
                    raw_status = "ready"

                attrs = {
                    "description": item.get("description", ""),
                    "source_data": item.get("source_data") or {},
                    "variant_data": item.get("variant_data") or {},
                    "image_urls": image_urls if isinstance(image_urls, list) else [],
                    "source_run_id": valid_run,
                    "template_id": tpl_id,
                    "catalog_name": run_row.title if run_row else "",
                }

                prod = (
                    db.query(ProductModel)
                    .filter(
                        ProductModel.workspace_id == ws.id,
                        ProductModel.sku == sku,
                    )
                    .first()
                )
                if prod is None:
                    prod = ProductModel(
                        workspace_id=ws.id,
                        sku=sku,
                        style_group_id=style_group,
                        title=title,
                        brand=brand,
                        category=category,
                        marketplace_primary=default_mp,
                        primary_image_url=primary_img,
                        status=raw_status,
                        attributes=attrs,
                    )
                    db.add(prod)
                    db.flush()
                else:
                    prod.style_group_id = style_group or prod.style_group_id
                    prod.title = title or prod.title
                    prod.brand = brand or prod.brand
                    prod.category = category or prod.category
                    prod.marketplace_primary = default_mp or prod.marketplace_primary
                    if primary_img:
                        prod.primary_image_url = primary_img
                    merged_attrs = dict(prod.attributes or {})
                    merged_attrs.update(attrs)
                    prod.attributes = merged_attrs
                    prod.status = raw_status

                src_data = item.get("source_data") or {}
                variant = (
                    db.query(ProductVariantModel)
                    .filter(
                        ProductVariantModel.workspace_id == ws.id,
                        ProductVariantModel.variant_sku == sku,
                    )
                    .first()
                )
                size_val = str(item.get("size") or src_data.get("size") or src_data.get("Size") or "")[:100]
                color_val = str(item.get("color") or src_data.get("color") or src_data.get("Color") or src_data.get("Colour") or "")[:100]
                mrp_val = self._safe_float(item.get("mrp") or src_data.get("mrp") or src_data.get("MRP"))
                sp_val = self._safe_float(item.get("selling_price") or src_data.get("selling_price") or src_data.get("Price") or mrp_val)
                stock_val = self._safe_int(item.get("stock_qty") or src_data.get("stock") or src_data.get("Inventory"))

                if variant is None:
                    db.add(
                        ProductVariantModel(
                            workspace_id=ws.id,
                            product_id=prod.id,
                            variant_sku=sku,
                            size=size_val,
                            color=color_val,
                            mrp=mrp_val,
                            selling_price=sp_val,
                            stock_qty=stock_val,
                            barcode=str(src_data.get("barcode") or src_data.get("EAN") or "")[:255],
                        )
                    )
                else:
                    variant.size = size_val or variant.size
                    variant.color = color_val or variant.color
                    variant.mrp = mrp_val or variant.mrp
                    variant.selling_price = sp_val or variant.selling_price
                    variant.stock_qty = stock_val

                listing = (
                    db.query(MarketplaceListingModel)
                    .filter(
                        MarketplaceListingModel.workspace_id == ws.id,
                        MarketplaceListingModel.product_id == prod.id,
                        MarketplaceListingModel.marketplace == default_mp,
                    )
                    .first()
                )
                if listing is None:
                    db.add(
                        MarketplaceListingModel(
                            workspace_id=ws.id,
                            product_id=prod.id,
                            marketplace=default_mp,
                            status=raw_status,
                            last_run_id=valid_run,
                        )
                    )
                else:
                    listing.status = raw_status
                    if valid_run:
                        listing.last_run_id = valid_run

                imported += 1

            if run_row:
                run_row.mapped_count = max(int(run_row.mapped_count or 0), imported)
                run_summary = dict(run_row.summary or {})
                prev_indexed = int(run_summary.get("indexed_product_count") or 0)
                run_summary["indexed_product_count"] = max(prev_indexed, imported)
                run_row.summary = run_summary

            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "products_imported",
                "catalog_run",
                valid_run,
                {"imported_rows": imported},
            )
            return {"imported_rows": imported}

    # --- Catazo Report Archive ---
    def list_report_exports(
        self, user: UserRecord, limit: int = 50, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            rows = (
                db.query(ReportExportModel)
                .filter(ReportExportModel.workspace_id == ws.id)
                .order_by(ReportExportModel.created_at.desc())
                .limit(max(1, min(int(limit or 50), 200)))
                .all()
            )
            return [self._to_report_dict(r) for r in rows]

    def create_report_export(
        self,
        user: UserRecord,
        file_name: str,
        file_data: bytes,
        mime_type: str = "application/zip",
        kind: str = "export_zip",
        marketplace: str = "",
        title: str = "",
        run_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not file_data:
            raise WorkspaceError(400, "Report file is empty.")
        valid_run = self._valid_uuid(run_id)
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)

            cfg = get_config(env_file=None)
            rep_dir = cfg.output_dir / "reports" / str(ws.id)
            rep_dir.mkdir(parents=True, exist_ok=True)
            safe_name = Path(file_name or "catazo_report.zip").name
            disk_path = rep_dir / f"{uuid.uuid4().hex}_{safe_name}"
            disk_path.write_bytes(file_data)

            row = ReportExportModel(
                workspace_id=ws.id,
                run_id=valid_run,
                kind=(kind or "export_zip")[:60],
                marketplace=(marketplace or "")[:100],
                title=(title or safe_name)[:255],
                file_name=safe_name,
                mime_type=(mime_type or "application/zip")[:150],
                file_size=len(file_data),
                file_data=file_data,
                file_path=str(disk_path),
                metadata_json=dict(metadata or {}),
                created_by=user.email,
            )
            db.add(row)
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "report_archived",
                "report",
                str(row.id),
                {"file_name": safe_name, "file_size": len(file_data)},
            )
            db.refresh(row)
            return self._to_report_dict(row)

    def get_report_export(
        self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(report_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid report ID.")
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            row = (
                db.query(ReportExportModel)
                .filter(
                    ReportExportModel.id == valid_id,
                    ReportExportModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Archived report not found.")
            data = bytes(row.file_data or b"")
            if not data and row.file_path and Path(row.file_path).is_file():
                data = Path(row.file_path).read_bytes()
            payload = self._to_report_dict(row)
            payload["file_data"] = data
            return payload

    def delete_report_export(
        self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(report_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid report ID.")
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            row = (
                db.query(ReportExportModel)
                .filter(
                    ReportExportModel.id == valid_id,
                    ReportExportModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Archived report not found.")
            fname = row.file_name
            if row.file_path and Path(row.file_path).is_file():
                try:
                    Path(row.file_path).unlink()
                except OSError:
                    pass
            db.delete(row)
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "report_deleted",
                "report",
                valid_id,
                {"file_name": fname},
            )
            return {"ok": True, "deleted_id": valid_id}

    # --- Catazo Workspace Media Studio ---
    def get_media_summary(
        self,
        user: UserRecord,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_dt, end_dt = self._parse_date_range(date_from, date_to)
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            query = db.query(MediaAssetModel, ProductModel.marketplace_primary).outerjoin(
                ProductModel, MediaAssetModel.product_id == ProductModel.id
            ).filter(MediaAssetModel.workspace_id == ws.id)
            if start_dt:
                query = query.filter(MediaAssetModel.created_at >= start_dt)
            if end_dt:
                query = query.filter(MediaAssetModel.created_at < end_dt)

            rows = query.all()
            total = len(rows)
            approved = 0
            pending = 0
            generated = 0
            by_market: Dict[str, Dict[str, Any]] = {}
            by_day: Dict[str, int] = {}

            for asset, mp_primary in rows:
                if asset.status == "approved":
                    approved += 1
                elif asset.status == "pending_review":
                    pending += 1
                is_gen = asset.source == "ai_generated"
                if is_gen:
                    generated += 1
                mp = mp_primary or "myntra"
                m_entry = by_market.setdefault(
                    mp, {"marketplace_key": mp, "total": 0, "generated": 0}
                )
                m_entry["total"] += 1
                if is_gen:
                    m_entry["generated"] += 1
                if is_gen and asset.created_at:
                    day = asset.created_at.date().isoformat()
                    by_day[day] = by_day.get(day, 0) + 1

            return {
                "stats": {
                    "total": total,
                    "approved": approved,
                    "pending": pending,
                    "generated": generated,
                },
                "marketplaces": list(by_market.values()),
                "timeline": [
                    {"date": d, "label": d[5:], "generated": c}
                    for d, c in sorted(by_day.items())
                ],
            }

    def list_media_assets(
        self,
        user: UserRecord,
        product_id: Optional[str] = None,
        run_id: Optional[str] = None,
        unassigned: bool = False,
        status_filter: Optional[str] = None,
        limit: int = 120,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            query = db.query(MediaAssetModel).filter(
                MediaAssetModel.workspace_id == ws.id
            )
            if unassigned:
                query = query.filter(MediaAssetModel.product_id.is_(None))
            elif product_id:
                valid_pid = self._valid_uuid(product_id)
                if not valid_pid:
                    raise WorkspaceError(400, "Invalid product ID.")
                query = query.filter(MediaAssetModel.product_id == valid_pid)
            elif run_id:
                valid_run = self._valid_uuid(run_id)
                if not valid_run:
                    raise WorkspaceError(400, "Invalid run ID.")
                prod_ids = [
                    r[0]
                    for r in db.query(MarketplaceListingModel.product_id)
                    .filter(
                        MarketplaceListingModel.workspace_id == ws.id,
                        MarketplaceListingModel.last_run_id == valid_run,
                    )
                    .distinct()
                    .all()
                ]
                if not prod_ids:
                    return []
                query = query.filter(MediaAssetModel.product_id.in_(prod_ids))
            if status_filter and status_filter.strip():
                query = query.filter(MediaAssetModel.status == status_filter.strip().lower())

            rows = (
                query.order_by(MediaAssetModel.created_at.desc())
                .limit(max(1, min(int(limit or 120), 400)))
                .all()
            )
            return [self._to_media_dict(r) for r in rows]

    def lookup_media_targets(
        self,
        user: UserRecord,
        query: str,
        marketplace_key: Optional[str] = None,
        run_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        q = str(query or "").strip()
        if not q:
            return []
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            pat = f"%{q}%"
            stmt = db.query(ProductModel).filter(
                ProductModel.workspace_id == ws.id,
                or_(
                    ProductModel.sku.ilike(pat),
                    ProductModel.title.ilike(pat),
                    ProductModel.style_group_id.ilike(pat),
                ),
            )
            if marketplace_key and marketplace_key.strip():
                stmt = stmt.filter(
                    ProductModel.marketplace_primary == marketplace_key.strip().lower()
                )
            rows = stmt.order_by(ProductModel.updated_at.desc()).limit(30).all()
            matches: List[Dict[str, Any]] = []
            valid_run = self._valid_uuid(run_id)
            for p in rows:
                attrs = dict(p.attributes or {})
                src_run = attrs.get("source_run_id")
                if valid_run and src_run and str(src_run) != valid_run:
                    continue
                img_urls = attrs.get("image_urls")
                fallback_img = (
                    str(img_urls[0]).strip()
                    if isinstance(img_urls, list) and img_urls and img_urls[0]
                    else ""
                )
                source_image_url = (p.primary_image_url or "").strip() or fallback_img
                matches.append(
                    {
                        "product_id": str(p.id),
                        "variant_id": str(p.id),
                        "sku": p.sku,
                        "product_key": p.style_group_id or p.sku,
                        "title": p.title,
                        "category": p.category,
                        "marketplace_key": p.marketplace_primary,
                        "catalog_name": attrs.get("catalog_name") or "Catalog",
                        "source_image_url": source_image_url,
                        "source_run_id": src_run,
                        "run_id": src_run,
                        "template_id": attrs.get("template_id"),
                    }
                )
            return matches

    def resolve_media_pull_target(
        self,
        user: UserRecord,
        product_id: Optional[str] = None,
        variant_id: Optional[str] = None,
        marketplace_key: Optional[str] = None,
        explicit_url: str = "",
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)

            resolved_pid = self._valid_uuid(product_id) or self._valid_uuid(variant_id)
            prod = None
            if resolved_pid:
                prod = (
                    db.query(ProductModel)
                    .filter(
                        ProductModel.id == resolved_pid,
                        ProductModel.workspace_id == ws.id,
                    )
                    .first()
                )
                if not prod:
                    raise WorkspaceError(404, "Target product SKU not found.")
                self._require_marketplace_access(
                    member, marketplace_key or prod.marketplace_primary
                )
            elif marketplace_key:
                self._require_marketplace_access(
                    member, str(marketplace_key).strip().lower()
                )

            source_url = str(explicit_url or "").strip()
            if not source_url and prod is not None:
                attrs = dict(prod.attributes or {})
                img_urls = attrs.get("image_urls")
                fallback_img = (
                    str(img_urls[0]).strip()
                    if isinstance(img_urls, list) and img_urls and img_urls[0]
                    else ""
                )
                source_url = (prod.primary_image_url or "").strip() or fallback_img

            if not source_url:
                raise WorkspaceError(400, "Image URL is required.")

            existing_query = db.query(MediaAssetModel).filter(
                MediaAssetModel.workspace_id == ws.id,
                MediaAssetModel.source_url == source_url,
                MediaAssetModel.source.in_(("url_pull", "upload")),
            )
            if prod is not None:
                existing_query = existing_query.filter(
                    MediaAssetModel.product_id == prod.id
                )
            existing = existing_query.order_by(MediaAssetModel.created_at.desc()).first()

            return {
                "product_id": str(prod.id) if prod else None,
                "variant_id": str(prod.id) if prod else None,
                "sku": prod.sku if prod else "",
                "source_url": source_url,
                "existing_asset": self._to_media_dict(existing) if existing else None,
            }

    def create_media_asset(
        self,
        user: UserRecord,
        file_name: str,
        mime_type: str,
        image_data: bytes,
        sku: str = "",
        product_id: Optional[str] = None,
        variant_id: Optional[str] = None,
        role: str = "main",
        source: str = "upload",
        source_url: str = "",
        status: str = "pending_review",
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not image_data:
            raise WorkspaceError(400, "Image payload cannot be empty.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)

            resolved_pid = self._valid_uuid(product_id) or self._valid_uuid(variant_id)
            resolved_sku = str(sku or "").strip()
            linked_prod = None
            if resolved_pid:
                linked_prod = (
                    db.query(ProductModel)
                    .filter(
                        ProductModel.id == resolved_pid,
                        ProductModel.workspace_id == ws.id,
                    )
                    .first()
                )
                if linked_prod and not resolved_sku:
                    resolved_sku = linked_prod.sku
            elif resolved_sku:
                linked_prod = (
                    db.query(ProductModel)
                    .filter(
                        ProductModel.workspace_id == ws.id,
                        ProductModel.sku == resolved_sku,
                    )
                    .first()
                )
                if linked_prod:
                    resolved_pid = str(linked_prod.id)
            if linked_prod is not None:
                self._require_marketplace_access(member, linked_prod.marketplace_primary)

            cfg = get_config(env_file=None)
            media_dir = cfg.upload_dir / "media_studio" / str(ws.id)
            media_dir.mkdir(parents=True, exist_ok=True)
            safe_name = Path(file_name or "asset.jpg").name
            disk_path = media_dir / f"{uuid.uuid4().hex}_{safe_name}"
            disk_path.write_bytes(image_data)

            row = MediaAssetModel(
                workspace_id=ws.id,
                product_id=resolved_pid,
                sku=resolved_sku,
                role=(role or "main")[:50],
                source=(source or "upload")[:50],
                source_url=str(source_url or ""),
                file_path=str(disk_path),
                mime_type=(mime_type or "image/jpeg")[:120],
                bytes_size=len(image_data),
                status=(status or "pending_review")[:50],
                image_data=image_data,
            )
            db.add(row)
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "media_asset_added",
                "media_asset",
                str(row.id),
                {"sku": resolved_sku, "role": row.role, "source": row.source},
            )
            db.refresh(row)
            return self._to_media_dict(row)

    def get_media_asset(
        self, user: UserRecord, asset_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(asset_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid media asset ID.")
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            row = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.id == valid_id,
                    MediaAssetModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Media asset not found.")
            data = bytes(row.image_data or b"")
            if not data and row.file_path and Path(row.file_path).is_file():
                data = Path(row.file_path).read_bytes()
            payload = self._to_media_dict(row)
            payload["image_data"] = data
            return payload

    def review_media_assets(
        self,
        user: UserRecord,
        asset_ids: List[str],
        review_status: str,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clean_status = str(review_status or "").strip().lower()
        if clean_status not in ("approved", "rejected", "pending_review"):
            raise WorkspaceError(400, "review_status must be approved, rejected, or pending_review.")
        valid_ids = [v for v in (self._valid_uuid(i) for i in asset_ids) if v]
        if not valid_ids:
            raise WorkspaceError(400, "Provide at least one valid asset ID.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_REVIEW_ROLES)
            rows = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == ws.id,
                    MediaAssetModel.id.in_(valid_ids),
                )
                .all()
            )
            linked_pids = [r.product_id for r in rows if r.product_id]
            if linked_pids:
                prods = (
                    db.query(ProductModel)
                    .filter(ProductModel.id.in_(linked_pids))
                    .all()
                )
                for p in prods:
                    self._require_marketplace_access(member, p.marketplace_primary)
            for row in rows:
                row.status = clean_status
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "media_assets_reviewed",
                "media_asset",
                valid_ids[0],
                {"count": len(rows), "review_status": clean_status},
            )
            return [self._to_media_dict(r) for r in rows]

    def assign_media_assets(
        self,
        user: UserRecord,
        asset_ids: List[str],
        product_id: str,
        variant_id: Optional[str] = None,
        marketplace_key: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        valid_pid = self._valid_uuid(product_id) or self._valid_uuid(variant_id)
        if not valid_pid:
            raise WorkspaceError(400, "Valid product_id is required.")
        valid_ids = [v for v in (self._valid_uuid(i) for i in asset_ids) if v]
        if not valid_ids:
            raise WorkspaceError(400, "Select at least one media asset.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            prod = (
                db.query(ProductModel)
                .filter(
                    ProductModel.id == valid_pid,
                    ProductModel.workspace_id == ws.id,
                )
                .first()
            )
            if not prod:
                raise WorkspaceError(404, "Target product SKU not found.")
            self._require_marketplace_access(
                member, marketplace_key or prod.marketplace_primary
            )

            rows = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == ws.id,
                    MediaAssetModel.id.in_(valid_ids),
                )
                .all()
            )
            for row in rows:
                row.product_id = prod.id
                row.sku = prod.sku
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "media_assets_assigned",
                "product",
                str(prod.id),
                {"sku": prod.sku, "count": len(rows), "marketplace_key": marketplace_key or prod.marketplace_primary},
            )
            return [self._to_media_dict(r) for r in rows]

    # --- Catazo Workspace Seller Accounts ---
    def list_workspace_marketplace_accounts(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            ws, _ = self._resolve_workspace_member(db, user, workspace_id)
            rows = (
                db.query(MarketplaceAccountModel)
                .filter(MarketplaceAccountModel.workspace_id == ws.id)
                .order_by(MarketplaceAccountModel.created_at.desc())
                .all()
            )
            return [self._to_ws_account_dict(r) for r in rows]

    def save_workspace_marketplace_account(
        self,
        user: UserRecord,
        marketplace: str,
        account_name: str,
        seller_id: str = "",
        credentials: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_mp = str(marketplace or "").strip().lower()
        clean_name = str(account_name or "").strip()
        if not clean_mp or not clean_name:
            raise WorkspaceError(400, "Marketplace and account name are required.")

        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            self._require_marketplace_access(member, clean_mp)

            enc = self._encrypt_credentials(credentials) if credentials else ""
            row = MarketplaceAccountModel(
                workspace_id=ws.id,
                marketplace=clean_mp,
                account_name=clean_name,
                seller_id=str(seller_id or "").strip(),
                encrypted_credentials=enc,
                metadata_json=dict(metadata or {}),
                status="pending_authorization" if not credentials else "connected",
            )
            db.add(row)
            db.flush()
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "marketplace_account_added",
                "marketplace_account",
                str(row.id),
                {"marketplace": clean_mp, "account_name": clean_name},
            )
            db.refresh(row)
            return self._to_ws_account_dict(row)

    def delete_workspace_marketplace_account(
        self, user: UserRecord, account_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        valid_id = self._valid_uuid(account_id)
        if not valid_id:
            raise WorkspaceError(400, "Invalid account ID.")
        with self._session_scope() as db:
            ws, member = self._resolve_workspace_member(db, user, workspace_id)
            self._require_role(member, WORKSPACE_MANAGER_ROLES)
            row = (
                db.query(MarketplaceAccountModel)
                .filter(
                    MarketplaceAccountModel.id == valid_id,
                    MarketplaceAccountModel.workspace_id == ws.id,
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Marketplace account not found.")
            self._require_marketplace_access(member, row.marketplace)
            name = row.account_name
            db.delete(row)
            self._log_activity_tx(
                db,
                str(ws.id),
                user,
                "marketplace_account_removed",
                "marketplace_account",
                valid_id,
                {"account_name": name},
            )
            return {"ok": True, "deleted_id": valid_id}

    # --- Email OTP Authentication ---
    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

    def create_auth_otp(
        self,
        email: str,
        code_hash: str,
        expires_at: datetime,
        max_attempts: int = 5,
        cooldown_seconds: int = 60,
        purpose: str = "login",
    ) -> None:
        clean_email = str(email or "").strip().lower()
        if not clean_email or "@" not in clean_email:
            raise WorkspaceError(400, "Enter a valid email address.")
        now = _utc_now()

        with self._session_scope() as db:
            latest = (
                db.query(AuthOtpModel)
                .filter(
                    AuthOtpModel.email == clean_email,
                    AuthOtpModel.purpose == purpose,
                    AuthOtpModel.consumed_at.is_(None),
                )
                .order_by(AuthOtpModel.created_at.desc())
                .first()
            )
            if latest and cooldown_seconds > 0:
                created_at = self._ensure_utc(latest.created_at)
                elapsed = (now - created_at).total_seconds()
                if elapsed < cooldown_seconds:
                    remaining = max(1, int(cooldown_seconds - elapsed))
                    raise WorkspaceError(
                        429,
                        f"Please wait {remaining}s before requesting a new verification code.",
                    )

            active_rows = (
                db.query(AuthOtpModel)
                .filter(
                    AuthOtpModel.email == clean_email,
                    AuthOtpModel.purpose == purpose,
                    AuthOtpModel.consumed_at.is_(None),
                )
                .all()
            )
            for stale in active_rows:
                stale.consumed_at = now

            db.add(
                AuthOtpModel(
                    email=clean_email,
                    purpose=purpose,
                    code_hash=code_hash,
                    attempts=0,
                    max_attempts=max(1, int(max_attempts)),
                    expires_at=self._ensure_utc(expires_at),
                )
            )
            db.flush()

    def verify_and_consume_auth_otp(
        self,
        email: str,
        code: str,
        verify_fn: Callable[[str, str], bool],
        purpose: str = "login",
    ) -> None:
        clean_email = str(email or "").strip().lower()
        clean_code = str(code or "").strip()
        if not clean_email or not clean_code:
            raise WorkspaceError(400, "Email and verification code are required.")
        now = _utc_now()

        err_status: Optional[int] = None
        err_msg: str = ""
        with self._session_scope() as db:
            row = (
                db.query(AuthOtpModel)
                .filter(
                    AuthOtpModel.email == clean_email,
                    AuthOtpModel.purpose == purpose,
                    AuthOtpModel.consumed_at.is_(None),
                )
                .order_by(AuthOtpModel.created_at.desc())
                .first()
            )
            if not row:
                err_status, err_msg = 400, "No active verification code found. Request a new code."
            elif self._ensure_utc(row.expires_at) <= now:
                row.consumed_at = now
                err_status, err_msg = 400, "This verification code has expired. Request a new one."
            elif row.attempts >= row.max_attempts:
                row.consumed_at = now
                err_status, err_msg = 429, "Too many failed attempts. Request a new verification code."
            elif not verify_fn(clean_code, row.code_hash):
                row.attempts += 1
                if row.attempts >= row.max_attempts:
                    row.consumed_at = now
                    err_status, err_msg = 429, "Too many failed attempts. Request a new verification code."
                else:
                    err_status, err_msg = 400, "Incorrect verification code. Please check and try again."
            else:
                row.consumed_at = now

        if err_status is not None:
            raise WorkspaceError(err_status, err_msg)

    def get_or_create_email_user(
        self, email: str, full_name: Optional[str] = None
    ) -> UserRecord:
        clean_email = str(email or "").strip().lower()
        if not clean_email or "@" not in clean_email:
            raise WorkspaceError(400, "Valid email address is required.")

        with self._session_scope() as db:
            row = db.query(UserModel).filter(UserModel.email == clean_email).first()
            if row is not None:
                if not row.is_active:
                    raise WorkspaceError(403, "This user account is inactive.")
                if full_name and full_name.strip() and not row.full_name:
                    row.full_name = full_name.strip()
                    db.flush()
                    db.refresh(row)
                return self._to_user_record(row)

            row = UserModel(
                email=clean_email,
                full_name=full_name.strip() if full_name and full_name.strip() else None,
                password_hash=None,
                is_active=True,
            )
            db.add(row)
            db.flush()
            db.refresh(row)
            return self._to_user_record(row)
