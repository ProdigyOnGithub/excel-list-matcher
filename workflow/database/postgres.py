"""PostgreSQL implementation of DatabaseInterface using SQLAlchemy, bcrypt, and Fernet."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import bcrypt
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, func, text
from sqlalchemy.orm import Session, sessionmaker

from config import get_config
from workflow.database.interface import DatabaseInterface
from workflow.database.orm_models import (
    Base,
    GeneratedSKUImageModel,
    JobLogModel,
    MappingProfileModel,
    MarketplaceCredentialModel,
    MarketplaceUploadModel,
    ProcessedFileModel,
    RawFileModel,
    StagedImageBatchModel,
    TemplateModel,
    UserModel,
)
from workflow.schemas import (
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
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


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
            if user is None or not user.is_active:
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
