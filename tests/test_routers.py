"""End-to-end unit tests for all FastAPI routers, DB lineage, and processed-file SKU image flow."""

import base64
from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import patch
import uuid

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
from workflow.mail import MailProvider
from workflow.routers import (
    get_db_service,
    get_email_sender,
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
    WORKSPACE_MARKETPLACE_KEYS,
    WorkspaceError,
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
        self.workspaces: Dict[str, Dict[str, Any]] = {}
        self.ws_members: Dict[str, Dict[str, Any]] = {}
        self.ws_activity: List[Dict[str, Any]] = []
        self.ws_templates: Dict[str, Dict[str, Any]] = {}
        self.ws_runs: Dict[str, Dict[str, Any]] = {}
        self.ws_versions: Dict[str, Dict[str, Any]] = {}
        self.ws_products: Dict[str, Dict[str, Any]] = {}
        self.ws_media: Dict[str, Dict[str, Any]] = {}
        self.ws_reports: Dict[str, Dict[str, Any]] = {}
        self.ws_accounts: Dict[str, Dict[str, Any]] = {}
        self.otp_rows: List[Dict[str, Any]] = []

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

    # --- Catazo In-Memory Workspace Methods ---
    def _ws_ctx(self, user: UserRecord, workspace_id: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        for m in self.ws_members.values():
            if m["email"] == user.email.lower() and m["status"] == "invited":
                m["user_id"] = user.id
                m["status"] = "active"
        if workspace_id:
            ws = self.workspaces.get(workspace_id)
            for m in self.ws_members.values():
                if m["workspace_id"] == workspace_id and m["user_id"] == user.id and m["status"] == "active":
                    return ws, m
            raise WorkspaceError(403, "You do not have access to this workspace.")
        for m in self.ws_members.values():
            if m["user_id"] == user.id and m["status"] == "active":
                return self.workspaces[m["workspace_id"]], m
        raise WorkspaceError(404, "No workspace found. Complete workspace onboarding first.")

    def list_user_workspaces(self, user: UserRecord) -> List[Dict[str, Any]]:
        out = []
        for m in self.ws_members.values():
            if m["email"] == user.email.lower() and m["status"] == "invited":
                m["user_id"] = user.id
                m["status"] = "active"
            if m["user_id"] == user.id and m["status"] == "active":
                ws = dict(self.workspaces[m["workspace_id"]])
                ws["member"] = dict(m)
                out.append(ws)
        return out

    def create_workspace(self, user: UserRecord, full_name: str, workspace_name: str) -> Dict[str, Any]:
        ws_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        ws = {"id": ws_id, "name": workspace_name, "owner_email": user.email, "created_at": now, "updated_at": now}
        mid = str(uuid.uuid4())
        member = {"id": mid, "workspace_id": ws_id, "user_id": user.id, "email": user.email, "name": full_name or user.email, "full_name": full_name or user.email, "role": "owner", "marketplace_keys": list(WORKSPACE_MARKETPLACE_KEYS), "status": "active", "created_at": now}
        self.workspaces[ws_id] = ws
        self.ws_members[mid] = member
        return {**ws, "member": member}

    def get_workspace_context(self, user: UserRecord, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, m = self._ws_ctx(user, workspace_id)
        return {"workspace": dict(ws), "member": dict(m)}

    def list_workspace_team(self, user: UserRecord, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, me = self._ws_ctx(user, workspace_id)
        return {"members": [m for m in self.ws_members.values() if m["workspace_id"] == ws["id"]], "current_member": me}

    def invite_workspace_member(self, user: UserRecord, email: str, full_name: str = "", role: str = "marketplace_manager", marketplace_keys: Optional[List[str]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, actor = self._ws_ctx(user, workspace_id)
        if actor["role"] not in ("owner", "admin"):
            raise WorkspaceError(403, "Forbidden")
        mid = str(uuid.uuid4())
        m = {"id": mid, "workspace_id": ws["id"], "user_id": None, "email": email.lower(), "name": full_name or email, "full_name": full_name or email, "role": role, "marketplace_keys": list(marketplace_keys or WORKSPACE_MARKETPLACE_KEYS), "status": "pending", "created_at": datetime.now(timezone.utc).isoformat()}
        self.ws_members[mid] = m
        return m

    def update_workspace_member(self, user: UserRecord, member_id: str, role: Optional[str] = None, marketplace_keys: Optional[List[str]] = None, status: Optional[str] = None, full_name: Optional[str] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        m = self.ws_members[member_id]
        if role:
            m["role"] = role
        if marketplace_keys is not None:
            m["marketplace_keys"] = list(marketplace_keys)
        if status:
            m["status"] = status
        return m

    def remove_workspace_member(self, user: UserRecord, member_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        m = self.ws_members[member_id]
        if m["status"] == "pending":
            del self.ws_members[member_id]
            return {"ok": True, "removed_id": member_id, "status": "deleted"}
        m["status"] = "suspended"
        return {"ok": True, "removed_id": member_id, "status": "suspended"}

    def list_workspace_activity(self, user: UserRecord, limit: int = 80, action_filter: Optional[str] = None, q: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None, page: int = 1, page_size: int = 25, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        items = [a for a in self.ws_activity if a["workspace_id"] == ws["id"]]
        if q:
            items = [a for a in items if q.lower() in (a.get("action", "") + " " + a.get("actor_email", "")).lower()]
        return {"activities": items[:page_size], "activity": items[:page_size], "events": items[:page_size], "total": len(items), "page": page, "pages": 1, "plan_name": "Freemium", "history_days": 30}

    def record_workspace_activity(self, user: UserRecord, action: str, target_type: Optional[str] = None, target_id: Optional[str] = None, details: Optional[Dict[str, Any]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        ev = {"id": str(uuid.uuid4()), "workspace_id": ws["id"], "actor_email": user.email, "action": action, "target_type": target_type, "target_id": target_id, "details": details or {}, "created_at": datetime.now(timezone.utc).isoformat()}
        self.ws_activity.append(ev)
        return ev

    def list_workspace_templates(self, user: UserRecord, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [{k: v for k, v in t.items() if k != "file_data"} for t in self.ws_templates.values() if t["workspace_id"] == ws["id"]]

    def save_workspace_template(self, user: UserRecord, name: str, marketplace: str, category: str, sheet_name: str, header_row: int, file_name: str, file_data: bytes, config_dict: Optional[Dict[str, Any]] = None, template_id: Optional[str] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        tid = template_id or str(uuid.uuid4())
        rec = {"id": tid, "workspace_id": ws["id"], "name": name, "template_name": name, "marketplace": marketplace, "marketplace_key": marketplace, "category": category, "sheet_name": sheet_name, "header_row": header_row, "file_name": file_name, "file_size": len(file_data), "file_data": file_data, "config": dict(config_dict or {}), "created_at": datetime.now(timezone.utc).isoformat()}
        self.ws_templates[tid] = rec
        return {k: v for k, v in rec.items() if k != "file_data"}

    def get_workspace_template_file(self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None) -> Tuple[str, bytes]:
        self._ws_ctx(user, workspace_id)
        t = self.ws_templates[template_id]
        return t["file_name"], t["file_data"]

    def update_workspace_template(self, user: UserRecord, template_id: str, config_dict: Optional[Dict[str, Any]] = None, name: Optional[str] = None, category: Optional[str] = None, sheet_name: Optional[str] = None, header_row: Optional[int] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        t = self.ws_templates[template_id]
        if name:
            t["name"] = t["template_name"] = name
        if config_dict:
            t["config"].update(config_dict)
        return {k: v for k, v in t.items() if k != "file_data"}

    def delete_workspace_template(self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        del self.ws_templates[template_id]
        return {"ok": True}

    def list_catalog_runs(self, user: UserRecord, summary_only: bool = False, date_from: Optional[str] = None, date_to: Optional[str] = None, limit: int = 50, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        runs = [r for r in self.ws_runs.values() if r["workspace_id"] == ws["id"]]
        if not summary_only:
            return {"runs": runs}
        return {"summary": {"total_catalogs": len(runs), "total_products": sum(r.get("source_row_count", 0) for r in runs), "ready_products": 0, "attention_products": 0}, "marketplaces": [], "timeline": []}

    def create_catalog_run(self, user: UserRecord, title: str, marketplace: str, template_id: Optional[str] = None, source_file_name: str = "", source_row_count: int = 0, summary: Optional[Dict[str, Any]] = None, state: Optional[Dict[str, Any]] = None, source_file_bytes: Optional[bytes] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        rid = str(uuid.uuid4())
        run = {"id": rid, "workspace_id": ws["id"], "title": title, "marketplace": marketplace, "marketplace_key": marketplace, "template_id": template_id, "source_file_name": source_file_name, "source_row_count": source_row_count, "source_rows": source_row_count, "mapped_count": source_row_count, "status": "draft", "summary": summary or {}, "state": state or {}, "created_at": datetime.now(timezone.utc).isoformat()}
        self.ws_runs[rid] = run
        if source_file_bytes:
            self.create_catalog_version(user, rid, source_file_name or "catalog.xlsx", source_file_bytes, marketplace, template_id, workspace_id=ws["id"])
        return run

    def get_catalog_run(self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        return self.ws_runs[run_id]

    def update_catalog_run(self, user: UserRecord, run_id: str, payload: Dict[str, Any], workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        self.ws_runs[run_id].update({k: v for k, v in payload.items() if v is not None})
        return self.ws_runs[run_id]

    def list_catalog_versions(self, user: UserRecord, run_id: Optional[str] = None, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [{k: v for k, v in x.items() if k != "file_data"} for x in self.ws_versions.values() if x["workspace_id"] == ws["id"] and (not run_id or x["run_id"] == run_id)]

    def create_catalog_version(self, user: UserRecord, run_id: str, file_name: str, file_data: bytes, marketplace: str = "", template_id: Optional[str] = None, summary: Optional[Dict[str, Any]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        vid = str(uuid.uuid4())
        num = len([v for v in self.ws_versions.values() if v["run_id"] == run_id]) + 1
        rec = {"id": vid, "workspace_id": ws["id"], "run_id": run_id, "version_number": num, "file_name": file_name, "file_data": file_data, "marketplace": marketplace, "summary": summary or {}}
        self.ws_versions[vid] = rec
        return {k: v for k, v in rec.items() if k != "file_data"}

    def get_latest_catalog_version_file(self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        vers = [v for v in self.ws_versions.values() if v["run_id"] == run_id]
        latest = vers[-1]
        return {"id": latest["id"], "version_number": latest["version_number"], "file_name": latest["file_name"], "base64": base64.b64encode(latest["file_data"]).decode("ascii")}

    def list_workspace_products(self, user: UserRecord, run_id: Optional[str] = None, status_filter: Optional[str] = None, search: Optional[str] = None, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [p for p in self.ws_products.values() if p["workspace_id"] == ws["id"] and (not run_id or p.get("source_run_id") == run_id)]

    def import_workspace_products(self, user: UserRecord, rows: List[Dict[str, Any]], run_id: Optional[str] = None, template_ids: Optional[List[str]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        for item in rows:
            pid = str(uuid.uuid4())
            self.ws_products[pid] = {"id": pid, "workspace_id": ws["id"], "sku": item["sku"], "title": item.get("title") or item["sku"], "primary_image_url": item.get("primary_image_url") or "", "attributes": {"image_urls": item.get("image_urls") or []}, "source_run_id": run_id, "marketplace_key": "myntra", "template_id": template_ids[0] if template_ids else None}
        return {"imported_rows": len(rows)}

    def list_report_exports(self, user: UserRecord, limit: int = 50, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [{k: v for k, v in r.items() if k != "file_data"} for r in self.ws_reports.values() if r["workspace_id"] == ws["id"]]

    def create_report_export(self, user: UserRecord, file_name: str, file_data: bytes, mime_type: str = "application/zip", kind: str = "export_zip", marketplace: str = "", title: str = "", run_id: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        rid = str(uuid.uuid4())
        resolved_title = title or file_name
        rec = {"id": rid, "workspace_id": ws["id"], "title": resolved_title, "catalog_name": resolved_title, "file_name": file_name, "file_size": len(file_data), "file_bytes": len(file_data), "file_data": file_data, "mime_type": mime_type, "expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()}
        self.ws_reports[rid] = rec
        return {k: v for k, v in rec.items() if k != "file_data"}

    def get_report_export(self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        return self.ws_reports[report_id]

    def delete_report_export(self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        del self.ws_reports[report_id]
        return {"ok": True}

    def get_media_summary(self, user: UserRecord, date_from: Optional[str] = None, date_to: Optional[str] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        assets = [a for a in self.ws_media.values() if a["workspace_id"] == ws["id"]]
        return {"stats": {"total": len(assets), "approved": len([a for a in assets if a["review_status"] == "approved"]), "pending": len([a for a in assets if a["review_status"] == "pending_review"]), "generated": len([a for a in assets if a["asset_type"] == "ai_generated"])}, "marketplaces": [], "timeline": []}

    def list_media_assets(self, user: UserRecord, product_id: Optional[str] = None, run_id: Optional[str] = None, unassigned: bool = False, status_filter: Optional[str] = None, limit: int = 120, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        run_pids = {p["id"] for p in self.ws_products.values() if run_id and p.get("source_run_id") == run_id}
        return [{k: v for k, v in a.items() if k != "image_data"} for a in self.ws_media.values() if a["workspace_id"] == ws["id"] and (not product_id or a.get("product_id") == product_id) and (not run_id or a.get("product_id") in run_pids)]

    def lookup_media_targets(self, user: UserRecord, query: str, marketplace_key: Optional[str] = None, run_id: Optional[str] = None, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [{"product_id": p["id"], "variant_id": p["id"], "sku": p["sku"], "title": p["title"], "marketplace_key": p.get("marketplace_key", "myntra"), "source_run_id": p.get("source_run_id"), "run_id": p.get("source_run_id"), "template_id": p.get("template_id"), "source_image_url": p.get("primary_image_url", "")} for p in self.ws_products.values() if p["workspace_id"] == ws["id"] and query.lower() in p["sku"].lower()]

    def resolve_media_pull_target(self, user: UserRecord, product_id: Optional[str] = None, variant_id: Optional[str] = None, marketplace_key: Optional[str] = None, explicit_url: str = "", workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        pid = product_id or variant_id
        prod = self.ws_products.get(pid) if pid else None
        if pid and (prod is None or prod["workspace_id"] != ws["id"]):
            raise WorkspaceError(404, "Target product SKU not found.")
        source_url = str(explicit_url or "").strip()
        if not source_url and prod is not None:
            imgs = (prod.get("attributes") or {}).get("image_urls") or []
            source_url = (prod.get("primary_image_url") or "").strip() or (str(imgs[0]).strip() if imgs else "")
        if not source_url:
            raise WorkspaceError(400, "Image URL is required.")
        existing = None
        for asset in self.ws_media.values():
            if asset["workspace_id"] == ws["id"] and asset.get("source_url") == source_url and asset.get("source") in ("url_pull", "upload") and (prod is None or asset.get("product_id") == prod["id"]):
                existing = {k: v for k, v in asset.items() if k != "image_data"}
                break
        return {"product_id": prod["id"] if prod else None, "variant_id": prod["id"] if prod else None, "sku": prod["sku"] if prod else "", "source_url": source_url, "existing_asset": existing}

    def create_media_asset(self, user: UserRecord, file_name: str, mime_type: str, image_data: bytes, sku: str = "", product_id: Optional[str] = None, variant_id: Optional[str] = None, role: str = "main", source: str = "upload", source_url: str = "", status: str = "pending_review", workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        aid = str(uuid.uuid4())
        rec = {"id": aid, "workspace_id": ws["id"], "product_id": product_id or variant_id, "variant_id": product_id or variant_id, "sku": sku, "role": role, "view_key": role, "source": source, "source_url": source_url, "asset_type": "ai_generated" if source == "ai_generated" else "original", "asset_url": f"/api/media/files/{aid}", "review_status": status, "status": status, "mime_type": mime_type, "image_data": image_data}
        self.ws_media[aid] = rec
        return {k: v for k, v in rec.items() if k != "image_data"}

    def get_media_asset(self, user: UserRecord, asset_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        return self.ws_media[asset_id]

    def review_media_assets(self, user: UserRecord, asset_ids: List[str], review_status: str, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._ws_ctx(user, workspace_id)
        out = []
        for aid in asset_ids:
            self.ws_media[aid]["status"] = self.ws_media[aid]["review_status"] = review_status
            out.append({k: v for k, v in self.ws_media[aid].items() if k != "image_data"})
        return out

    def assign_media_assets(self, user: UserRecord, asset_ids: List[str], product_id: str, variant_id: Optional[str] = None, marketplace_key: Optional[str] = None, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        self._ws_ctx(user, workspace_id)
        out = []
        for aid in asset_ids:
            self.ws_media[aid]["product_id"] = self.ws_media[aid]["variant_id"] = product_id
            out.append({k: v for k, v in self.ws_media[aid].items() if k != "image_data"})
        return out

    def list_workspace_marketplace_accounts(self, user: UserRecord, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        ws, _ = self._ws_ctx(user, workspace_id)
        return [a for a in self.ws_accounts.values() if a["workspace_id"] == ws["id"]]

    def save_workspace_marketplace_account(self, user: UserRecord, marketplace: str, account_name: str, seller_id: str = "", credentials: Optional[Dict[str, Any]] = None, metadata: Optional[Dict[str, Any]] = None, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        ws, _ = self._ws_ctx(user, workspace_id)
        aid = str(uuid.uuid4())
        raw_status = "connected" if credentials else "pending_authorization"
        rec = {"id": aid, "workspace_id": ws["id"], "marketplace": marketplace, "marketplace_key": marketplace, "account_name": account_name, "seller_id": seller_id, "seller_identifier": seller_id, "status": raw_status, "connection_status": "Connected" if raw_status == "connected" else "Not connected"}
        self.ws_accounts[aid] = rec
        return rec

    def delete_workspace_marketplace_account(self, user: UserRecord, account_id: str, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        self._ws_ctx(user, workspace_id)
        del self.ws_accounts[account_id]
        return {"ok": True}

    def create_auth_otp(self, email: str, code_hash: str, expires_at: datetime, max_attempts: int = 5, cooldown_seconds: int = 60, purpose: str = "login") -> None:
        clean_email = email.strip().lower()
        now = datetime.now(timezone.utc)
        for row in reversed(self.otp_rows):
            if row["email"] == clean_email and row["purpose"] == purpose and row["consumed_at"] is None:
                elapsed = (now - row["created_at"]).total_seconds()
                if cooldown_seconds > 0 and elapsed < cooldown_seconds:
                    raise WorkspaceError(429, f"Please wait {int(cooldown_seconds - elapsed)}s before requesting a new verification code.")
                break
        for row in self.otp_rows:
            if row["email"] == clean_email and row["purpose"] == purpose and row["consumed_at"] is None:
                row["consumed_at"] = now
        self.otp_rows.append({"email": clean_email, "purpose": purpose, "code_hash": code_hash, "attempts": 0, "max_attempts": max_attempts, "expires_at": expires_at, "consumed_at": None, "created_at": now})

    def verify_and_consume_auth_otp(self, email: str, code: str, verify_fn, purpose: str = "login") -> None:
        clean_email = email.strip().lower()
        now = datetime.now(timezone.utc)
        target = None
        for row in reversed(self.otp_rows):
            if row["email"] == clean_email and row["purpose"] == purpose and row["consumed_at"] is None:
                target = row
                break
        if target is None:
            raise WorkspaceError(400, "No active verification code found. Request a new code.")
        if target["expires_at"] <= now:
            target["consumed_at"] = now
            raise WorkspaceError(400, "This verification code has expired. Request a new one.")
        if target["attempts"] >= target["max_attempts"]:
            target["consumed_at"] = now
            raise WorkspaceError(429, "Too many failed attempts. Request a new verification code.")
        if not verify_fn(code.strip(), target["code_hash"]):
            target["attempts"] += 1
            if target["attempts"] >= target["max_attempts"]:
                target["consumed_at"] = now
                raise WorkspaceError(429, "Too many failed attempts. Request a new verification code.")
            raise WorkspaceError(400, "Incorrect verification code. Please check and try again.")
        target["consumed_at"] = now

    def get_or_create_email_user(self, email: str, full_name: Optional[str] = None) -> UserRecord:
        clean_email = email.strip().lower()
        for entry in self.users.values():
            if entry["record"].email == clean_email:
                return entry["record"]
        return self.create_user(email=clean_email, password="", full_name=full_name)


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


class _FakeMailer(MailProvider):
    def __init__(self) -> None:
        self.sent_otps: List[Tuple[str, str]] = []
        self.sent_invites: List[Tuple[str, str]] = []

    def is_configured(self) -> bool:
        return True

    def send_email(self, to_email: str, subject: str, text_body: str, html_body: str) -> str:
        return "resend_smtp"

    def send_otp(self, to_email: str, code: str, expire_minutes: int = 10) -> str:
        self.sent_otps.append((to_email, code))
        return "resend_smtp"

    def send_invite(self, to_email: str, workspace_name: str, inviter_email: str, login_url: str) -> bool:
        self.sent_invites.append((to_email, workspace_name))
        return True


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
    monkeypatch.setattr("workflow.routers.auth.config", test_cfg)
    monkeypatch.setattr("workflow.routers.auth.get_config", lambda env_file=None: test_cfg)
    monkeypatch.setattr("workflow.routers.matching.config", test_cfg)
    monkeypatch.setattr("workflow.routers.image_generation.config", test_cfg)
    monkeypatch.setattr("api.config", test_cfg)

    fake_db = InMemoryDatabase()
    fake_mailer = _FakeMailer()
    fake_host = _FakeHost()
    img_service = SKUImageGenerationService(
        pipeline=ImageGenerationPipeline(generator=_FakeGenerator(), host=fake_host)
    )
    engine = MappingEngine(registry=create_default_registry(), writer=ExcelWriter())
    parser = TemplateParser()
    suggester = MappingSuggester(packs=[MyntraKnowledgePack(), AmazonKnowledgePack()])

    test_app = api.create_app()
    test_app.dependency_overrides[get_db_service] = lambda: fake_db
    test_app.dependency_overrides[get_email_sender] = lambda: fake_mailer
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


def test_catazo_v2_workspace_and_catalog_end_to_end(router_client, tmp_path):
    client, _, _, _ = router_client

    # Static UI pages & onboarding serve cleanly without 500s
    assert client.get("/login").status_code == 200
    assert client.get("/onboarding.html").status_code == 200

    # Register & create workspace via onboarding API
    reg = client.post(
        "/auth/register",
        json={"email": "studio@catazo.com", "password": "pw123456", "full_name": "Studio Owner"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/account/workspaces", headers=headers).json()["workspaces"] == []

    ws_create = client.post(
        "/api/account/workspaces/create",
        headers=headers,
        json={"full_name": "Studio Owner", "workspace_name": "Main Studio"},
    )
    assert ws_create.status_code == 201
    ws_id = ws_create.json()["workspace"]["id"]
    ws_headers = {**headers, "X-Workspace-Id": ws_id}

    assert client.get("/api/account/me", headers=ws_headers).json()["workspace"]["id"] == ws_id
    assert client.get("/api/platform/admin/me", headers=ws_headers).json()["is_platform_admin"] is False
    billing = client.get("/api/billing", headers=ws_headers).json()
    assert billing["plan"]["code"] == "free"
    assert billing["primary_admin"]["email"] == "studio@catazo.com"
    assert billing["primary_admin"]["full_name"] == "Studio Owner"
    assert billing["plans"][0]["monthly_price_paise"] == 0
    assert "not yet enabled" in billing["plans"][0]["description"].lower()
    assert billing["entitlements"]["workspaces"] is None
    assert client.get("/api/invoices", headers=ws_headers).json()["invoices"] == []

    # Team invite (using frontend marketplace_manager role) & enhanced activity payload
    inv = client.post(
        "/api/team",
        headers=ws_headers,
        json={"email": "manager@catazo.com", "full_name": "Mgr", "role": "marketplace_manager", "marketplace_keys": ["myntra"]},
    )
    assert inv.status_code == 201
    assert inv.json()["member"]["status"] == "pending"
    assert len(client.get("/api/team", headers=ws_headers).json()["members"]) == 2
    act = client.get("/api/activity?page=1&page_size=25", headers=ws_headers).json()
    assert isinstance(act["activities"], list)
    assert act["plan_name"] == "Freemium"
    assert act["history_days"] == 30
    assert "total" in act and "pages" in act

    # Upload workspace template with explicit header_row -> verifies TemplateParser.parse(header_row=...)
    tpl_bytes = _excel_bytes(pd.DataFrame([{"SKU": "", "Title": "", "Image 1": "", "Image 2": ""}]))
    tpl_resp = client.post(
        "/api/templates",
        headers=ws_headers,
        data={"marketplace_key": "myntra", "category": "Apparel", "template_name": "Myntra Apparel", "header_row": "1"},
        files={"file": ("ws_tpl.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert tpl_resp.status_code == 201
    tpl_json = tpl_resp.json()["template"]
    assert tpl_json["config"]["headers"] == ["SKU", "Title", "Image 1", "Image 2"]
    tpl_id = tpl_json["id"]
    assert client.get(f"/api/templates/{tpl_id}", headers=ws_headers).status_code == 200

    run_resp = client.post(
        "/api/runs",
        headers=ws_headers,
        data={"catalog_name": "Spring Drop", "marketplace_keys": '["myntra"]', "template_ids": f'["{tpl_id}"]', "source_rows": "1"},
        files={"source_file": ("spring.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert run_resp.status_code == 201
    run_id = run_resp.json()["run"]["id"]

    imp = client.post(
        "/api/products/import",
        headers=ws_headers,
        json={"run_id": run_id, "template_ids": [tpl_id], "rows": [{"sku": "SKU-900", "title": "Green Runner"}]},
    )
    assert imp.status_code == 200
    assert imp.json()["imported_rows"] == 1
    assert client.get("/api/runs?summary=1", headers=ws_headers).json()["summary"]["total_catalogs"] == 1
    assert client.get(f"/api/catalog-versions?run_id={run_id}&download=1", headers=ws_headers).status_code == 200

    # Report archive create / get / download / delete
    rep_post = client.post(
        "/api/reports",
        headers=ws_headers,
        data={"catalog_run_id": run_id},
        files={"file": ("Catazo_Catalog.zip", b"PK\x03\x04dummyzip", "application/zip")},
    )
    assert rep_post.status_code == 201
    rep_id = rep_post.json()["report"]["id"]
    assert rep_post.json()["report"]["file_bytes"] == len(b"PK\x03\x04dummyzip")
    assert rep_post.json()["report"]["catalog_name"] == "Catazo_Catalog.zip"
    rep_meta = client.get(f"/api/reports/{rep_id}", headers=ws_headers).json()
    assert rep_meta["url"] == f"/api/reports/{rep_id}/download"
    assert client.get(rep_meta["url"], headers=ws_headers).content == b"PK\x03\x04dummyzip"

    # Media Studio upload, generate AI angle draft, review, serve bytes
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(0, 200, 120)).save(buf, format="PNG")
    lookup = client.get("/api/media/lookup?q=SKU-900", headers=ws_headers).json()["matches"]
    pid = lookup[0]["product_id"]
    up_media = client.post(
        "/api/media/upload",
        headers=ws_headers,
        data={"product_id": pid, "variant_id": pid},
        files={"files": ("front.png", buf.getvalue(), "image/png")},
    )
    assert up_media.status_code == 201
    src_asset_id = up_media.json()["asset"]["id"]

    gen_media = client.post(
        "/api/media/generate",
        headers=ws_headers,
        json={"asset_id": src_asset_id, "view_key": "side"},
    )
    assert gen_media.status_code == 201
    ai_asset_id = gen_media.json()["asset"]["id"]
    assert client.post("/api/media/review", headers=ws_headers, json={"asset_ids": [ai_asset_id], "review_status": "approved"}).status_code == 200
    assert client.get(f"/api/media/files/{ai_asset_id}", headers=ws_headers).status_code == 200

    # Workspace marketplace seller account create & delete
    acct_resp = client.post(
        "/api/marketplace-accounts",
        headers=ws_headers,
        json={"marketplace_key": "myntra", "account_name": "Myntra Store", "seller_identifier": "SEL-1"},
    )
    assert acct_resp.status_code == 201
    acct_id = acct_resp.json()["account"]["id"]
    assert acct_resp.json()["account"]["connection_status"] == "Not connected"
    assert len(client.get("/api/marketplace-accounts", headers=ws_headers).json()["accounts"]) == 1
    assert client.delete(f"/api/marketplace-accounts?id={acct_id}", headers=ws_headers).status_code == 200


def test_media_pull_by_product_reuse_and_upload_limits(router_client, monkeypatch):
    client, _, _, _ = router_client

    reg = client.post(
        "/auth/register",
        json={"email": "pull@catazo.com", "password": "pw123456", "full_name": "Pull Owner"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    ws_id = client.post(
        "/api/account/workspaces/create",
        headers=headers,
        json={"full_name": "Pull Owner", "workspace_name": "Pull Studio"},
    ).json()["workspace"]["id"]
    ws_headers = {**headers, "X-Workspace-Id": ws_id}

    client.post(
        "/api/products/import",
        headers=ws_headers,
        json={
            "rows": [
                {
                    "sku": "SKU-PULL-1",
                    "title": "Mint Sneaker",
                    "primary_image_url": "https://cdn.example.com/mint.png",
                }
            ]
        },
    )
    pid = client.get("/api/media/lookup?q=SKU-PULL-1", headers=ws_headers).json()["matches"][0]["product_id"]

    buf = io.BytesIO()
    Image.new("RGB", (6, 6), color=(10, 180, 140)).save(buf, format="PNG")
    img_bytes = buf.getvalue()

    with patch(
        "workflow.routers.image_generation.download_public_https_image",
        return_value=(img_bytes, "image/png", ".png"),
    ) as mock_dl:
        first = client.post(
            "/api/media/pull",
            headers=ws_headers,
            json={"product_id": pid, "variant_id": pid, "marketplace_key": "myntra"},
        )
        assert first.status_code == 201
        assert first.json()["reused"] is False
        assert first.json()["asset"]["sku"] == "SKU-PULL-1"
        assert mock_dl.call_count == 1

        second = client.post(
            "/api/media/pull",
            headers=ws_headers,
            json={"product_id": pid, "variant_id": pid, "marketplace_key": "myntra"},
        )
        assert second.status_code == 201
        assert second.json()["reused"] is True
        assert second.json()["asset"]["id"] == first.json()["asset"]["id"]
        assert mock_dl.call_count == 1

    # Exercise enforcement on /api/templates, /api/runs (ready vs raw), and /api/media/upload (>max count)
    from dataclasses import replace
    from config import config as live_cfg
    import workflow.routers.matching as matching_mod

    assert live_cfg.max_template_upload_mb == 20
    assert live_cfg.max_source_upload_mb == 25
    assert live_cfg.max_ready_catalog_upload_mb == 12
    assert live_cfg.max_media_upload_mb == 8
    assert live_cfg.max_media_upload_count == 8

    small_cfg = replace(
        matching_mod.config,
        max_template_upload_mb=1,
        max_ready_catalog_upload_mb=1,
        max_source_upload_mb=2,
        max_media_upload_count=2,
    )
    monkeypatch.setattr("workflow.routers.matching.config", small_cfg)
    monkeypatch.setattr("workflow.routers.image_generation.config", small_cfg)

    over_tpl = client.post(
        "/api/templates",
        headers=ws_headers,
        data={"marketplace_key": "myntra", "category": "Shoes", "template_name": "Big Tpl"},
        files={"file": ("big.xlsx", b"x" * (1024 * 1024 + 10), "application/octet-stream")},
    )
    assert over_tpl.status_code == 400
    assert "1 MB" in over_tpl.json()["detail"]

    over_ready = client.post(
        "/api/runs",
        headers=ws_headers,
        data={"catalog_name": "Ready Big", "input_type": "marketplace_ready", "marketplace_keys": '["myntra"]'},
        files={"source_file": ("ready.xlsx", b"x" * (1024 * 1024 + 10), "application/octet-stream")},
    )
    assert over_ready.status_code == 400
    assert "1 MB" in over_ready.json()["detail"]

    under_source = client.post(
        "/api/runs",
        headers=ws_headers,
        data={"catalog_name": "Raw OK", "input_type": "raw_catalog", "marketplace_keys": '["myntra"]'},
        files={"source_file": ("raw.xlsx", b"x" * (1024 * 1024 + 10), "application/octet-stream")},
    )
    assert under_source.status_code == 201

    over_imgs = client.post(
        "/api/media/upload",
        headers=ws_headers,
        files=[
            ("files", ("a.png", img_bytes, "image/png")),
            ("files", ("b.png", img_bytes, "image/png")),
            ("files", ("c.png", img_bytes, "image/png")),
        ],
    )
    assert over_imgs.status_code == 400
    assert "up to 2 images" in over_imgs.json()["detail"]


def test_email_otp_authentication_flow_and_rate_limits(router_client):
    client, fake_db, _, _ = router_client

    # Request 6-digit OTP via email
    req_resp = client.post("/auth/otp/request", json={"email": "otpuser@catazo.com"})
    assert req_resp.status_code == 200
    body = req_resp.json()
    assert body["ok"] is True
    assert body["delivery"] == "resend_smtp"
    assert len(fake_db.otp_rows) == 1

    # Retrieve code captured by backend mailer stub (never leaked in HTTP response)
    code_used = None
    # Verify cooldown rejects immediate resend
    resend_resp = client.post("/auth/otp/request", json={"email": "otpuser@catazo.com"})
    assert resend_resp.status_code == 429

    # Wrong OTP fails and increments attempts
    bad_verify = client.post("/auth/otp/verify", json={"email": "otpuser@catazo.com", "code": "000000"})
    # Guard against 1-in-1M collision with "000000"
    if bad_verify.status_code != 200:
        assert bad_verify.status_code == 400
        assert fake_db.otp_rows[-1]["attempts"] == 1
        # Extract code directly from test app override mailer
        mailer_fn = client.app.dependency_overrides[get_email_sender]
        code_used = mailer_fn().sent_otps[-1][1]
        ok_verify = client.post(
            "/auth/otp/verify",
            json={"email": "otpuser@catazo.com", "code": code_used, "full_name": "OTP User"},
        )
        assert ok_verify.status_code == 200
    else:
        ok_verify = bad_verify

    data = ok_verify.json()
    assert data["user"]["email"] == "otpuser@catazo.com"
    assert "access_token" in data
    assert "catazo_token" in client.cookies

    # Re-using consumed OTP fails
    if code_used:
        replay = client.post("/auth/otp/verify", json={"email": "otpuser@catazo.com", "code": code_used})
        assert replay.status_code == 400

    # Authenticated /auth/me works via cookie or Bearer header
    me_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "otpuser@catazo.com"
