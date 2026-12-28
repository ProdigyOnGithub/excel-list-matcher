"""End-to-end unit tests for all FastAPI routers, DB lineage, and processed-file SKU image flow."""

from datetime import datetime, timezone
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd
from PIL import Image
import pytest

import api
from config import Config
from workflow.database import DatabaseInterface
from workflow.engine import MappingEngine
from workflow.image_pipeline import (
    ImageGenerationPipeline,
    ImageGenerator,
    ImageHost,
    SKUImageGenerationService,
)
from workflow.marketplace_upload import MarketplaceUploader, MarketplaceUploaderFactory
from workflow.routers import (
    get_db_service,
    get_image_service,
    get_mapping_engine,
    get_mapping_suggester,
    get_template_parser,
)
from workflow.schemas import (
    ColumnRule,
    CredentialField,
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
    TransformType,
    UploadResult,
    UserRecord,
)
from workflow.suggester import AmazonKnowledgePack, MappingSuggester, MyntraKnowledgePack
from workflow.templates import ExcelWriter, TemplateParser
from workflow.transforms import create_default_registry


class InMemoryDatabase(DatabaseInterface):
    """In-memory DatabaseInterface implementing all new intermediate persistence methods."""

    def __init__(self) -> None:
        self._seq = 0
        self.users: Dict[int, Dict[str, Any]] = {}
        self.templates: Dict[int, TemplateRecord] = {}
        self.profiles: Dict[int, MappingProfileRecord] = {}
        self.raw_files: Dict[int, RawFileRecord] = {}
        self.processed_files: Dict[int, ProcessedFileRecord] = {}
        self.job_logs: Dict[int, JobLogRecord] = {}
        self.mp_creds: Dict[tuple, Dict[str, Any]] = {}
        self.mp_uploads: Dict[int, MarketplaceUploadRecord] = {}
        self.staged_batches: Dict[str, Tuple[int, StagedAngleImages]] = {}
        self.sku_images: List[GeneratedSKUImageRecord] = []

    def _next_id(self) -> int:
        self._seq += 1
        return self._seq

    def init_schema(self) -> None:
        return None

    def health_check(self) -> bool:
        return True

    def create_user(self, email: str, password: str, full_name: Optional[str] = None) -> UserRecord:
        clean = email.strip().lower()
        for u in self.users.values():
            if u["record"].email == clean:
                raise ValueError(f"User '{clean}' already exists.")
        uid = self._next_id()
        rec = UserRecord(
            id=uid,
            email=clean,
            full_name=full_name,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        self.users[uid] = {"record": rec, "password": password}
        return rec

    def authenticate_user(self, email: str, password: str) -> Optional[UserRecord]:
        clean = email.strip().lower()
        for u in self.users.values():
            if u["record"].email == clean and u["password"] == password:
                return u["record"]
        return None

    def get_user_by_id(self, user_id: int) -> Optional[UserRecord]:
        entry = self.users.get(user_id)
        return entry["record"] if entry else None

    def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        clean = email.strip().lower()
        for u in self.users.values():
            if u["record"].email == clean:
                return u["record"]
        return None

    def save_template(
        self,
        user_id: int,
        name: str,
        schema: TemplateSchema,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> TemplateRecord:
        tid = self._next_id()
        stored_schema = TemplateSchema(
            template_id=str(tid),
            sheet_name=schema.sheet_name,
            header_row_index=schema.header_row_index,
            category_headers=list(schema.category_headers),
            target_columns=list(schema.target_columns),
            template_file_path=schema.template_file_path,
        )
        rec = TemplateRecord(
            id=tid,
            user_id=user_id,
            name=name,
            schema=stored_schema,
            file_hash=file_hash,
            file_size_bytes=file_size_bytes,
            is_deleted=False,
            created_at=datetime.now(timezone.utc),
        )
        self.templates[tid] = rec
        return rec

    def get_template(self, template_id: int, user_id: int) -> Optional[TemplateRecord]:
        rec = self.templates.get(template_id)
        return rec if rec and rec.user_id == user_id and not rec.is_deleted else None

    def list_templates(self, user_id: int) -> List[TemplateRecord]:
        return [
            t for t in self.templates.values() if t.user_id == user_id and not t.is_deleted
        ]

    def delete_template(self, template_id: int, user_id: int) -> bool:
        rec = self.get_template(template_id, user_id)
        if not rec:
            return False
        rec.is_deleted = True
        return True

    def save_mapping_profile(self, user_id: int, spec: MappingSpec) -> MappingProfileRecord:
        if self.get_template(int(spec.template_id), user_id) is None:
            raise ValueError("Template not found")
        pid = self._next_id()
        rec = MappingProfileRecord(
            id=pid,
            user_id=user_id,
            template_id=int(spec.template_id),
            name=spec.name,
            version=1,
            is_active=True,
            spec=spec,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.profiles[pid] = rec
        return rec

    def update_mapping_profile(self, profile_id: int, user_id: int, spec: MappingSpec) -> MappingProfileRecord:
        old = self.get_mapping_profile(profile_id, user_id)
        if old is None:
            raise ValueError("Mapping profile not found")
        old.is_active = False
        pid = self._next_id()
        rec = MappingProfileRecord(
            id=pid,
            user_id=user_id,
            template_id=old.template_id,
            name=spec.name or old.name,
            version=old.version + 1,
            is_active=True,
            spec=spec,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.profiles[pid] = rec
        return rec

    def get_mapping_profile(self, profile_id: int, user_id: int) -> Optional[MappingProfileRecord]:
        rec = self.profiles.get(profile_id)
        return rec if rec and rec.user_id == user_id else None

    def list_mapping_profiles(self, user_id: int, template_id: Optional[int] = None, active_only: bool = True) -> List[MappingProfileRecord]:
        return [
            p
            for p in self.profiles.values()
            if p.user_id == user_id
            and (template_id is None or p.template_id == template_id)
            and (not active_only or p.is_active)
        ]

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
        rid = self._next_id()
        rec = RawFileRecord(
            id=rid,
            user_id=user_id,
            filename=filename,
            file_path=file_path,
            columns=list(columns or []),
            row_count=row_count,
            file_hash=file_hash,
            file_size_bytes=file_size_bytes,
            is_deleted=False,
            uploaded_at=datetime.now(timezone.utc),
        )
        self.raw_files[rid] = rec
        return rec

    def get_raw_file(self, raw_file_id: int, user_id: int) -> Optional[RawFileRecord]:
        rec = self.raw_files.get(raw_file_id)
        return rec if rec and rec.user_id == user_id and not rec.is_deleted else None

    def list_raw_files(self, user_id: int) -> List[RawFileRecord]:
        return [
            r for r in self.raw_files.values() if r.user_id == user_id and not r.is_deleted
        ]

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
        fid = self._next_id()
        rec = ProcessedFileRecord(
            id=fid,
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
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.processed_files[fid] = rec
        return rec

    def update_processed_file_metadata(
        self,
        file_id: int,
        user_id: int,
        output_path: Optional[str] = None,
        row_count: Optional[int] = None,
        file_hash: Optional[str] = None,
        file_size_bytes: Optional[int] = None,
    ) -> ProcessedFileRecord:
        rec = self.get_processed_file(file_id, user_id)
        if rec is None:
            raise ValueError("Processed file not found")
        if output_path is not None:
            rec.output_path = output_path
        if row_count is not None:
            rec.row_count = row_count
        if file_hash is not None:
            rec.file_hash = file_hash
        if file_size_bytes is not None:
            rec.file_size_bytes = file_size_bytes
        rec.updated_at = datetime.now(timezone.utc)
        return rec

    def get_processed_file(self, file_id: int, user_id: int) -> Optional[ProcessedFileRecord]:
        rec = self.processed_files.get(file_id)
        return rec if rec and rec.user_id == user_id and not rec.is_deleted else None

    def list_processed_files(self, user_id: int) -> List[ProcessedFileRecord]:
        return [
            f
            for f in self.processed_files.values()
            if f.user_id == user_id and not f.is_deleted
        ]

    def get_processed_file_lineage(self, file_id: int, user_id: int) -> Optional[ProcessedFileLineageRecord]:
        proc = self.get_processed_file(file_id, user_id)
        if proc is None:
            return None
        return ProcessedFileLineageRecord(
            processed_file=proc,
            job_logs=[
                j for j in self.job_logs.values() if j.user_id == user_id and j.processed_file_id == file_id
            ],
            generated_sku_images=self.list_generated_sku_images(user_id=user_id, processed_file_id=file_id),
            marketplace_uploads=self.list_marketplace_uploads(user_id=user_id, processed_file_id=file_id),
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
        jid = self._next_id()
        rec = JobLogRecord(
            id=jid,
            user_id=user_id,
            raw_file_id=raw_file_id,
            mapping_profile_id=mapping_profile_id,
            processed_file_id=processed_file_id,
            job_type=job_type,
            status=status,
            message=message,
            created_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc) if status in ("success", "error") else None,
        )
        self.job_logs[jid] = rec
        return rec

    def update_job_log(
        self,
        job_id: int,
        user_id: int,
        status: str,
        message: Optional[str] = None,
        processed_file_id: Optional[int] = None,
    ) -> JobLogRecord:
        rec = self.job_logs[job_id]
        rec.status = status
        if message is not None:
            rec.message = message
        if processed_file_id is not None:
            rec.processed_file_id = processed_file_id
        if status in ("success", "error"):
            rec.completed_at = datetime.now(timezone.utc)
        return rec

    def list_job_logs(self, user_id: int, raw_file_id: Optional[int] = None) -> List[JobLogRecord]:
        return [
            j
            for j in self.job_logs.values()
            if j.user_id == user_id and (raw_file_id is None or j.raw_file_id == raw_file_id)
        ]

    def save_marketplace_credentials(self, user_id: int, marketplace: str, credentials: Dict[str, Any], account_label: str = "default") -> MarketplaceAccountRecord:
        key = (user_id, marketplace.lower(), account_label)
        cid = self._next_id()
        acct = MarketplaceAccountRecord(
            id=cid,
            user_id=user_id,
            marketplace=marketplace.lower(),
            account_label=account_label,
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        self.mp_creds[key] = {"record": acct, "credentials": dict(credentials)}
        return acct

    def get_marketplace_credential_bundle(self, user_id: int, marketplace: str, account_label: str = "default") -> Optional[Tuple[int, Dict[str, Any]]]:
        entry = self.mp_creds.get((user_id, marketplace.lower(), account_label))
        if entry is None:
            return None
        return entry["record"].id, dict(entry["credentials"])

    def get_marketplace_credentials(self, user_id: int, marketplace: str, account_label: str = "default") -> Optional[Dict[str, Any]]:
        bundle = self.get_marketplace_credential_bundle(user_id, marketplace, account_label)
        return bundle[1] if bundle else None

    def list_marketplace_accounts(self, user_id: int, marketplace: Optional[str] = None) -> List[MarketplaceAccountRecord]:
        return [
            v["record"]
            for (uid, mp, _), v in self.mp_creds.items()
            if uid == user_id and (marketplace is None or mp == marketplace.lower())
        ]

    def delete_marketplace_credentials(self, user_id: int, marketplace: str, account_label: str = "default") -> bool:
        key = (user_id, marketplace.lower(), account_label)
        if key not in self.mp_creds:
            return False
        del self.mp_creds[key]
        return True

    def create_marketplace_upload(self, user_id: int, processed_file_id: int, marketplace: str, status: str = "pending", credential_id: Optional[int] = None, external_feed_id: Optional[str] = None, message: str = "", raw_response: Optional[Dict[str, Any]] = None) -> MarketplaceUploadRecord:
        uid = self._next_id()
        rec = MarketplaceUploadRecord(
            id=uid,
            user_id=user_id,
            processed_file_id=processed_file_id,
            credential_id=credential_id,
            marketplace=marketplace.lower(),
            external_feed_id=external_feed_id,
            status=status,
            message=message,
            raw_response=dict(raw_response or {}),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self.mp_uploads[uid] = rec
        return rec

    def get_marketplace_upload(self, upload_id: int, user_id: int) -> Optional[MarketplaceUploadRecord]:
        rec = self.mp_uploads.get(upload_id)
        return rec if rec and rec.user_id == user_id else None

    def update_marketplace_upload(self, upload_id: int, user_id: int, status: str, external_feed_id: Optional[str] = None, message: Optional[str] = None, raw_response: Optional[Dict[str, Any]] = None) -> MarketplaceUploadRecord:
        rec = self.mp_uploads[upload_id]
        rec.status = status
        if external_feed_id is not None:
            rec.external_feed_id = external_feed_id
        if message is not None:
            rec.message = message
        if raw_response is not None:
            rec.raw_response = dict(raw_response)
        return rec

    def list_marketplace_uploads(self, user_id: int, processed_file_id: Optional[int] = None) -> List[MarketplaceUploadRecord]:
        return [
            u
            for u in self.mp_uploads.values()
            if u.user_id == user_id and (processed_file_id is None or u.processed_file_id == processed_file_id)
        ]

    def create_staged_image_batch(self, user_id: int, staged: StagedAngleImages) -> StagedAngleImages:
        stored = StagedAngleImages(
            batch_id=staged.batch_id,
            sku_id=staged.sku_id,
            base_image_column=staged.base_image_column,
            base_image_url=staged.base_image_url,
            processed_file_path=staged.processed_file_path,
            processed_file_id=staged.processed_file_id,
            requested_angles=list(staged.requested_angles),
            preview_paths=dict(staged.preview_paths),
            status=staged.status,
            approved_angles=list(staged.approved_angles),
            approved=staged.approved,
            created_at=staged.created_at,
            expires_at=staged.expires_at,
        )
        self.staged_batches[staged.batch_id] = (user_id, stored)
        return stored

    def get_staged_image_batch(self, batch_id: str, user_id: int) -> Optional[StagedAngleImages]:
        entry = self.staged_batches.get(batch_id)
        if not entry or entry[0] != user_id:
            return None
        return entry[1]

    def update_staged_image_batch_status(self, batch_id: str, user_id: int, status: str, approved_angles: Optional[List[str]] = None) -> StagedAngleImages:
        batch = self.get_staged_image_batch(batch_id, user_id)
        if batch is None:
            raise ValueError("Staged batch not found")
        batch.status = status
        batch.approved = (status == "approved")
        if approved_angles is not None:
            batch.approved_angles = list(approved_angles)
        return batch

    def save_generated_sku_images(self, user_id: int, result: SKUImageGenerationResult, raw_file_id: Optional[int] = None) -> GeneratedSKUImageRecord:
        rec = GeneratedSKUImageRecord(
            id=self._next_id(),
            user_id=user_id,
            raw_file_id=raw_file_id,
            processed_file_id=result.processed_file_id,
            staged_batch_id=result.staged_batch_id,
            sku_id=result.sku_id,
            base_image_column=result.base_image_column,
            base_image_url=result.base_image_url,
            approved_angles=list(result.approved_angles),
            hosted_urls=dict(result.generated_urls),
            updated_template_path=result.updated_template_path,
            created_at=datetime.now(timezone.utc),
        )
        self.sku_images.append(rec)
        return rec

    def get_generated_sku_images(self, user_id: int, sku_id: str, base_image_url: Optional[str] = None) -> Optional[GeneratedSKUImageRecord]:
        for rec in reversed(self.sku_images):
            if rec.user_id == user_id and rec.sku_id == sku_id:
                return rec
        return None

    def list_generated_sku_images(self, user_id: int, processed_file_id: Optional[int] = None, sku_id: Optional[str] = None) -> List[GeneratedSKUImageRecord]:
        return [
            r
            for r in self.sku_images
            if r.user_id == user_id
            and (processed_file_id is None or r.processed_file_id == processed_file_id)
            and (sku_id is None or r.sku_id == sku_id)
        ]


class _FakeGenerator(ImageGenerator):
    def generate_angle(self, source_image, angle, product_context=None, aspect_ratio=None):
        return Image.new("RGB", (12, 12), color=(0, 120, 255))

    def generate_multiple_angles(self, source_image, angles, product_context=None, aspect_ratio=None):
        return {a: Image.new("RGB", (12, 12), color=(0, 120, 255)) for a in angles}


class _FakeHost(ImageHost):
    def __init__(self) -> None:
        self.uploads: List[str] = []

    def upload_image(self, image, filename=None) -> str:
        self.uploads.append(filename or "img.png")
        return f"https://imgbb.example/{filename}"


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _StubMockUploader(MarketplaceUploader):
    @property
    def marketplace_name(self) -> str:
        return "mockmarket"

    @classmethod
    def credential_schema(cls) -> List[CredentialField]:
        return [CredentialField(key="api_token", label="API Token", secret=True, required=True)]

    def authenticate(self, credentials: Dict[str, Any]) -> str:
        self.validate_credentials(credentials)
        return "tok"

    def upload_file(self, file_path: str, credentials: Dict[str, Any], options: Optional[Dict[str, Any]] = None) -> UploadResult:
        self.validate_credentials(credentials)
        return UploadResult(
            marketplace="mockmarket",
            feed_id="FEED-999",
            status="submitted",
            message=f"Uploaded {Path(file_path).name}",
            raw_response={"accepted": True},
        )

    def get_upload_status(self, feed_id: str, credentials: Dict[str, Any]) -> UploadResult:
        return UploadResult(
            marketplace="mockmarket",
            feed_id=feed_id,
            status="completed",
            message="Live",
        )


def _excel_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


@pytest.fixture
def router_client(tmp_path, monkeypatch):
    test_cfg = Config(
        app_env="test",
        upload_dir=tmp_path / "uploads",
        output_dir=tmp_path / "outputs",
        jwt_secret="router-test-secret",
        jwt_algorithm="HS256",
        jwt_expire_minutes=60,
    )
    monkeypatch.setattr("config.config", test_cfg)
    monkeypatch.setattr("workflow.routers.dependencies.config", test_cfg)
    monkeypatch.setattr("workflow.routers.matching.config", test_cfg)
    monkeypatch.setattr("workflow.routers.image_generation.config", test_cfg)
    monkeypatch.setattr("api.config", test_cfg)

    fake_db = InMemoryDatabase()
    fake_host = _FakeHost()
    img_service = SKUImageGenerationService(
        pipeline=ImageGenerationPipeline(generator=_FakeGenerator(), host=fake_host)
    )
    engine = MappingEngine(registry=create_default_registry(), writer=ExcelWriter())
    parser = TemplateParser()
    suggester = MappingSuggester(packs=[MyntraKnowledgePack(), AmazonKnowledgePack()])

    test_app = api.create_app()
    test_app.dependency_overrides[get_db_service] = lambda: fake_db
    test_app.dependency_overrides[get_template_parser] = lambda: parser
    test_app.dependency_overrides[get_mapping_suggester] = lambda: suggester
    test_app.dependency_overrides[get_mapping_engine] = lambda: engine
    test_app.dependency_overrides[get_image_service] = lambda: img_service

    MarketplaceUploaderFactory.register("mockmarket", _StubMockUploader)
    try:
        with TestClient(test_app) as client:
            yield client, fake_db, fake_host, img_service
    finally:
        MarketplaceUploaderFactory._registry.pop("mockmarket", None)


def test_full_router_flow_auth_matching_images_lineage_and_marketplace(router_client):
    client, fake_db, fake_host, img_service = router_client

    # 1. Protected routes reject missing token
    assert client.get("/auth/me").status_code == 401
    assert client.get("/templates").status_code == 401

    # 2. Register & authenticate
    reg_resp = client.post(
        "/auth/register",
        json={"email": "seller@example.com", "password": "pw123456", "full_name": "Seller"},
    )
    assert reg_resp.status_code == 201
    token = reg_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 3. Upload variable template with 4 image columns (records SHA-256 hash & image_columns)
    tpl_bytes = _excel_bytes(
        pd.DataFrame(
            {
                "vendorSkuCode": [],
                "vendorArticleName": [],
                "Front Image": [],
                "Side Image": [],
                "Back Image": [],
                "Detail Angle": [],
            }
        )
    )
    tpl_resp = client.post(
        "/templates",
        headers=headers,
        files={"template_file": ("myntra_tpl.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"name": "Custom Myntra"},
    )
    assert tpl_resp.status_code == 201
    tpl_id = tpl_resp.json()["id"]
    assert len(tpl_resp.json()["file_hash"]) == 64
    assert tpl_resp.json()["image_columns"] == [
        "Front Image",
        "Side Image",
        "Back Image",
        "Detail Angle",
    ]

    # Suggest mapping persists sample raw file and auto-suggests UUID SKU + 1-to-1 column + primary image
    sample_raw = _excel_bytes(
        pd.DataFrame(
            {
                "Product Name": ["Red Knit", "Blue Knit"],
                "img1": [
                    "https://cdn.example.com/front.jpg",
                    "https://cdn.example.com/blue.jpg",
                ],
            }
        )
    )
    sugg_resp = client.post(
        "/mappings/suggest",
        headers=headers,
        files={"raw_file": ("sample.xlsx", sample_raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"template_id": str(tpl_id)},
    )
    assert sugg_resp.status_code == 200
    assert sugg_resp.json()["raw_file_id"] > 0
    assert len(client.get("/raw-files", headers=headers).json()) == 1

    suggested_rules = {r["target_column"]: r for r in sugg_resp.json()["suggested_spec"]["rules"]}
    assert suggested_rules["vendorSkuCode"]["transform_type"] == "uuid"
    assert suggested_rules["vendorArticleName"]["transform_type"] == "direct"
    assert suggested_rules["vendorArticleName"]["source_columns"] == ["Product Name"]
    assert suggested_rules["Front Image"]["transform_type"] == "direct"
    assert suggested_rules["Front Image"]["source_columns"] == ["img1"]

    # Validation guard: reject saving a mapping with NO image column mapped when template needs images
    no_img_spec = MappingSpec(
        name="Missing Images",
        template_id=str(tpl_id),
        rules=[
            ColumnRule(target_column="vendorSkuCode", transform_type=TransformType.UUID),
            ColumnRule(
                target_column="vendorArticleName",
                transform_type=TransformType.DIRECT,
                source_columns=["Product Name"],
            ),
        ],
    ).to_json()
    bad_resp = client.post("/mappings", headers=headers, json={"spec": no_img_spec})
    assert bad_resp.status_code == 400
    assert "at least one image column" in bad_resp.json()["detail"].lower()

    # Save v1 & update v2 mapping profile (UUID SKU + 1-to-1 name + at least 1 image column mapped)
    spec_v1 = MappingSpec(
        name="Profile A",
        template_id=str(tpl_id),
        rules=[
            ColumnRule(
                target_column="vendorSkuCode",
                transform_type=TransformType.UUID,
                params={"prefix": "SKU-"},
            ),
            ColumnRule(
                target_column="vendorArticleName",
                transform_type=TransformType.DIRECT,
                source_columns=["Product Name"],
                required=True,
            ),
            ColumnRule(
                target_column="Front Image",
                transform_type=TransformType.DIRECT,
                source_columns=["img1"],
                required=True,
            ),
        ],
    ).to_json()

    v1_id = client.post("/mappings", headers=headers, json={"spec": spec_v1}).json()["id"]
    v2_resp = client.put(f"/mappings/{v1_id}", headers=headers, json={"spec": spec_v1})
    assert v2_resp.status_code == 200
    v2_id = v2_resp.json()["id"]
    assert v2_resp.json()["version"] == 2

    # 4. Run /process -> unique UUID SKUs per row, single updated JobLog row, hash/size stored
    proc_resp = client.post(
        "/process",
        headers=headers,
        files={"raw_file": ("raw.xlsx", sample_raw, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"mapping_profile_id": str(v2_id), "info": "{}"},
    )
    assert proc_resp.status_code == 200
    processed_file_id = int(proc_resp.headers["X-Processed-File-Id"])
    orig_proc_hash = fake_db.processed_files[processed_file_id].file_hash
    assert len(orig_proc_hash) == 64

    processed_df = pd.read_excel(fake_db.processed_files[processed_file_id].output_path)
    sku_ids = processed_df["vendorSkuCode"].tolist()
    assert len(sku_ids) == 2
    assert len(set(sku_ids)) == 2
    assert all(str(s).startswith("SKU-") for s in sku_ids)
    first_uuid_sku = str(sku_ids[0])

    # 5. Image inspection & generation uses PROCESSED FILE ONLY with generated UUID SKU ID
    sku_imgs = client.get(
        f"/images/sku/{first_uuid_sku}",
        headers=headers,
        params={"processed_file_id": processed_file_id},
    )
    assert sku_imgs.status_code == 200
    assert sku_imgs.json() == [
        {"index": 0, "column_name": "Front Image", "url": "https://cdn.example.com/front.jpg"}
    ]

    png_buf = io.BytesIO()
    Image.new("RGB", (10, 10), color=(255, 0, 0)).save(png_buf, format="PNG")
    with patch("urllib.request.urlopen", return_value=_FakeResponse(png_buf.getvalue())):
        gen_resp = client.post(
            "/images/generate",
            headers=headers,
            json={
                "sku_id": first_uuid_sku,
                "base_image": "Front Image",
                "angles": ["side", "detail"],
                "processed_file_id": processed_file_id,
            },
        )
    assert gen_resp.status_code == 200
    batch_id = gen_resp.json()["batch_id"]
    assert gen_resp.json()["processed_file_id"] == processed_file_id
    assert fake_host.uploads == []

    # Simulate worker restart: clear in-memory _pending_batches so DB + disk preview fallback is exercised!
    img_service._pending_batches.clear()

    prev_resp = client.get(f"/images/batches/{batch_id}/previews/side", headers=headers)
    assert prev_resp.status_code == 200

    # Approve ONLY ["side"] -> hosted & written directly into the processed file
    app_resp = client.post(
        "/images/approve",
        headers=headers,
        json={"batch_id": batch_id, "approved_angles": ["side"]},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["approved_angles"] == ["side"]
    assert app_resp.json()["processed_file_id"] == processed_file_id
    assert fake_host.uploads == [f"{first_uuid_sku}_side.png"]

    # Processed file hash updated after AI image enrichment!
    assert fake_db.processed_files[processed_file_id].file_hash != orig_proc_hash

    final_df = pd.read_excel(app_resp.json()["updated_template_path"])
    assert final_df.loc[0, "Side Image"] == f"https://imgbb.example/{first_uuid_sku}_side.png"

    # 6. Marketplace upload using bundle lookup + 7. Full end-to-end lineage check
    client.post(
        "/marketplaces/credentials",
        headers=headers,
        json={"marketplace": "mockmarket", "credentials": {"api_token": "tok-123"}},
    )
    up_resp = client.post(
        "/marketplaces/upload",
        headers=headers,
        json={"processed_file_id": processed_file_id, "marketplace": "mockmarket"},
    )
    assert up_resp.status_code == 200
    upload_id = up_resp.json()["id"]

    stat_resp = client.get(f"/marketplaces/uploads/{upload_id}/status", headers=headers)
    assert stat_resp.status_code == 200
    assert stat_resp.json()["status"] == "completed"

    lineage_resp = client.get(
        f"/processed-files/{processed_file_id}/lineage", headers=headers
    )
    assert lineage_resp.status_code == 200
    lineage = lineage_resp.json()
    assert lineage["processed_file"]["id"] == processed_file_id
    assert len(lineage["job_logs"]) == 2  # excel_mapping + ai_image_enrichment
    assert len(lineage["generated_sku_images"]) == 1
    assert len(lineage["marketplace_uploads"]) == 1

    # Soft delete template succeeds cleanly without FK conflict
    assert client.delete(f"/templates/{tpl_id}", headers=headers).status_code == 204
    assert client.get("/templates", headers=headers).json() == []


def test_router_error_handling_for_invalid_files_and_missing_mapping_profile(router_client):
    client, _, _, _ = router_client

    reg = client.post(
        "/auth/register",
        json={"email": "errtest@example.com", "password": "pw123456"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Invalid / non-Excel upload returns 400 (never 500)
    bad_tpl = client.post(
        "/templates",
        headers=headers,
        files={"template_file": ("not_excel.xlsx", b"plain text bytes", "application/octet-stream")},
    )
    assert bad_tpl.status_code == 400

    # Updating nonexistent mapping profile returns 404
    missing_put = client.put(
        "/mappings/99999",
        headers=headers,
        json={"spec": {"name": "X", "template_id": "1", "rules": []}},
    )
    assert missing_put.status_code == 404
