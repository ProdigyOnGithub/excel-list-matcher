"""PostgreSQL-backed service implementing all Catazo workspace operations without Hatchable."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import socket
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
import urllib.parse
import urllib.request
import uuid

from PIL import Image
from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from config import config
from workflow.database.workspace_models import (
    CatalogRunModel,
    CatalogVersionModel,
    MarketplaceAccountSetupModel,
    MarketplaceListingModel,
    MediaAssetModel,
    WorkspaceActivityModel,
    WorkspaceBase,
    WorkspaceMemberModel,
    WorkspaceModel,
    WorkspaceProductModel,
    WorkspaceTemplateModel,
    WorkspaceVariantModel,
)
from workflow.image_pipeline import ImgBBImageHost, NanoBananaAngleGenerator
from workflow.schemas import UserRecord

MARKETPLACE_KEYS = ("myntra", "amazon", "flipkart", "nykaa", "ajio", "meesho")
TEAM_ROLES = ("owner", "admin", "marketplace_manager", "reviewer")
ALLOWED_CATALOG_STATUSES = {
    "Draft",
    "Processing",
    "Needs Attention",
    "Ready to Publish",
    "In Catazo",
    "Publishing",
    "Submitted",
    "Published",
    "Partially Published",
}


class WorkspaceError(Exception):
    """Domain error carrying an HTTP status code."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def is_blocked_external_url(raw_url: str) -> Tuple[bool, str]:
    """Allow only public HTTPS URLs and reject loopback/private/metadata targets."""
    try:
        parsed = urllib.parse.urlparse(str(raw_url or "").strip())
    except Exception:
        return True, "Invalid URL."

    if parsed.scheme.lower() != "https" or parsed.username or parsed.password:
        return True, "Only public HTTPS URLs are supported."
    if parsed.port not in (None, 443):
        return True, "Only default HTTPS port 443 is allowed."

    host = (parsed.hostname or "").strip().lower()
    if (
        not host
        or "." not in host
        or host == "localhost"
        or host.endswith((".local", ".internal", ".test"))
        or host == "metadata.google.internal"
    ):
        return True, "Private or local hosts are blocked."

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True, "Private IP addresses are blocked."
    except ValueError:
        try:
            for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
                addr = info[4][0]
                ip = ipaddress.ip_address(addr)
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    return True, "Resolved host IP is private or loopback."
        except OSError:
            pass

    return False, ""


class WorkspaceService:
    """Encapsulates workspace authorization, storage, Excel run metadata, and Media Studio AI."""

    def __init__(
        self,
        engine: Any,
        session_factory: Callable[[], Session],
        storage_root: Optional[Path] = None,
    ) -> None:
        self.engine = engine
        self.SessionLocal = session_factory
        self.storage_root = storage_root or (config.output_dir / "workspace_store")
        self.storage_root.mkdir(parents=True, exist_ok=True)

    def init_schema(self) -> None:
        if self.engine is not None:
            WorkspaceBase.metadata.create_all(bind=self.engine)

    @contextmanager
    def _session_scope(self) -> Iterator[Session]:
        session: Session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # --- Permissions ---
    @staticmethod
    def has_full_marketplace_access(member: Dict[str, Any]) -> bool:
        return bool(member) and member.get("role") in ("owner", "admin")

    @classmethod
    def can_access_marketplace(cls, member: Dict[str, Any], key: str) -> bool:
        clean = str(key or "").strip().lower()
        if not member or clean not in MARKETPLACE_KEYS:
            return False
        if cls.has_full_marketplace_access(member):
            return True
        return clean in (member.get("marketplace_keys") or [])

    @staticmethod
    def can_process_catalogs(member: Dict[str, Any]) -> bool:
        return bool(member) and member.get("role") in (
            "owner",
            "admin",
            "marketplace_manager",
        )

    @staticmethod
    def can_review_media(member: Dict[str, Any]) -> bool:
        return bool(member) and member.get("role") in (
            "owner",
            "admin",
            "marketplace_manager",
            "reviewer",
        )

    @staticmethod
    def can_manage_team(member: Dict[str, Any]) -> bool:
        return bool(member) and member.get("role") in ("owner", "admin")

    @staticmethod
    def clean_marketplace_keys(value: Any) -> List[str]:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception:
                value = []
        if not isinstance(value, list):
            return []
        out: List[str] = []
        for item in value:
            k = str(item or "").strip().lower()
            if k in MARKETPLACE_KEYS and k not in out:
                out.append(k)
        return out

    # --- Disk Storage Helpers ---
    def _save_bytes(self, rel_key: str, content: bytes) -> str:
        target = (self.storage_root / rel_key).resolve()
        root_resolved = self.storage_root.resolve()
        if not target.is_relative_to(root_resolved):
            raise WorkspaceError(400, "Invalid storage path.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target)

    @staticmethod
    def _read_bytes(path_str: str) -> bytes:
        p = Path(path_str)
        if not p.is_file():
            raise WorkspaceError(404, "Stored file is no longer available on disk.")
        return p.read_bytes()

    @staticmethod
    def _log_activity(
        db: Session,
        workspace_id: str,
        user: UserRecord,
        action: str,
        entity_type: str = "workspace",
        entity_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        db.add(
            WorkspaceActivityModel(
                workspace_id=workspace_id,
                actor_user_id=user.id,
                actor_email=user.email,
                actor_name=user.full_name or user.email,
                action=action,
                entity_type=entity_type,
                entity_id=str(entity_id) if entity_id else None,
                details=details or {},
            )
        )

    @staticmethod
    def _member_dict(
        row: WorkspaceMemberModel, ws: WorkspaceModel, user: UserRecord
    ) -> Dict[str, Any]:
        return {
            "id": row.id,
            "workspace_id": row.workspace_id,
            "workspace_name": ws.name,
            "owner_email": ws.owner_email,
            "user_id": row.user_id,
            "email": row.email,
            "name": row.full_name or user.full_name or row.email,
            "full_name": row.full_name,
            "role": row.role,
            "marketplace_keys": list(row.marketplace_keys or []),
            "status": row.status,
        }

    def _resolve_member_in_db(
        self, db: Session, user: UserRecord
    ) -> Optional[Dict[str, Any]]:
        clean_email = user.email.strip().lower()
        active = (
            db.query(WorkspaceMemberModel, WorkspaceModel)
            .join(WorkspaceModel, WorkspaceModel.id == WorkspaceMemberModel.workspace_id)
            .filter(
                WorkspaceMemberModel.user_id == user.id,
                WorkspaceMemberModel.status == "active",
            )
            .first()
        )
        if active:
            return self._member_dict(active[0], active[1], user)

        pending = (
            db.query(WorkspaceMemberModel, WorkspaceModel)
            .join(WorkspaceModel, WorkspaceModel.id == WorkspaceMemberModel.workspace_id)
            .filter(
                func.lower(WorkspaceMemberModel.email) == clean_email,
                WorkspaceMemberModel.status == "pending",
                WorkspaceMemberModel.user_id.is_(None),
            )
            .first()
        )
        if pending:
            member_row, ws_row = pending
            member_row.user_id = user.id
            member_row.status = "active"
            member_row.joined_at = member_row.joined_at or _utc_now()
            self._log_activity(
                db,
                ws_row.id,
                user,
                "teammate_joined",
                "teammate",
                member_row.id,
                {"role": member_row.role},
            )
            db.flush()
            return self._member_dict(member_row, ws_row, user)
        return None

    def _require_member(self, db: Session, user: UserRecord) -> Dict[str, Any]:
        member = self._resolve_member_in_db(db, user)
        if member is None:
            raise WorkspaceError(
                403,
                "This email does not have access to the Email Fashion workspace. Ask the workspace owner to invite you.",
            )
        return member

    # --- Account & Bootstrap ---
    def bootstrap_workspace(self, user: UserRecord) -> Dict[str, Any]:
        with self._session_scope() as db:
            ws = (
                db.query(WorkspaceModel)
                .filter(WorkspaceModel.workspace_key == "primary")
                .first()
            )
            if ws is not None:
                # If no active members exist yet, ensure current user gets access
                if not db.query(WorkspaceMemberModel).filter(
                    WorkspaceMemberModel.workspace_id == ws.id
                ).first():
                    db.add(
                        WorkspaceMemberModel(
                            workspace_id=ws.id,
                            user_id=user.id,
                            email=user.email.strip().lower(),
                            full_name=user.full_name or user.email.split("@")[0],
                            role="owner",
                            marketplace_keys=list(MARKETPLACE_KEYS),
                            status="active",
                            joined_at=_utc_now(),
                        )
                    )
                return {"ready": True}

            clean_email = user.email.strip().lower()
            ws = WorkspaceModel(
                workspace_key="primary",
                name="Email Fashion",
                owner_email=clean_email,
            )
            db.add(ws)
            db.flush()

            db.add(
                WorkspaceMemberModel(
                    workspace_id=ws.id,
                    user_id=user.id,
                    email=clean_email,
                    full_name=user.full_name or clean_email.split("@")[0],
                    role="owner",
                    marketplace_keys=list(MARKETPLACE_KEYS),
                    status="active",
                    joined_at=_utc_now(),
                )
            )
            self._log_activity(
                db,
                ws.id,
                user,
                "workspace_initialized",
                "workspace",
                ws.id,
                {"workspace": ws.name},
            )
            return {
                "ready": True,
                "setup_required": True,
                "workspace": {
                    "id": ws.id,
                    "name": ws.name,
                    "owner_email": ws.owner_email,
                },
            }

    def get_account_me(self, user: UserRecord) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            return {
                "workspace": {
                    "id": member["workspace_id"],
                    "name": member["workspace_name"],
                },
                "member": {
                    "id": member["id"],
                    "email": member["email"],
                    "name": member["name"],
                    "role": member["role"],
                    "marketplace_keys": member["marketplace_keys"],
                    "status": member["status"],
                },
            }

    # --- Marketplace Templates ---
    @staticmethod
    def _tpl_dict(row: WorkspaceTemplateModel) -> Dict[str, Any]:
        return {
            "id": row.id,
            "marketplace_key": row.marketplace_key,
            "marketplace_label": row.marketplace_label,
            "category": row.category,
            "template_name": row.template_name,
            "file_name": row.file_name,
            "file_bytes": row.file_bytes,
            "header_row": row.header_row,
            "data_start_row": row.data_start_row,
            "sheet_name": row.sheet_name,
            "config": dict(row.config or {}),
            "active": bool(row.active),
            "created_at": _iso(row.created_at),
        }

    def list_templates(self, user: UserRecord) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            query = db.query(WorkspaceTemplateModel).filter(
                WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                WorkspaceTemplateModel.active.is_(True),
            )
            if not self.has_full_marketplace_access(member):
                query = query.filter(
                    WorkspaceTemplateModel.marketplace_key.in_(member["marketplace_keys"] or [""])
                )
            rows = query.order_by(
                WorkspaceTemplateModel.marketplace_label.asc(),
                WorkspaceTemplateModel.category.asc(),
                WorkspaceTemplateModel.created_at.desc(),
            ).all()
            return [self._tpl_dict(r) for r in rows]

    def create_template(
        self,
        user: UserRecord,
        filename: str,
        content: bytes,
        marketplace_key: str,
        marketplace_label: str,
        category: str,
        template_name: str,
        header_row: int,
        data_start_row: int,
        sheet_name: Optional[str],
    ) -> Dict[str, Any]:
        if not content:
            raise WorkspaceError(400, "The uploaded template is empty.")
        if len(content) > 12 * 1024 * 1024:
            raise WorkspaceError(413, "Template is larger than the 12 MB limit.")

        ext = Path(filename or "template.xlsx").suffix.lower().lstrip(".")
        if ext not in ("xlsx", "xlsm", "csv"):
            raise WorkspaceError(415, "Supported formats are .xlsx, .xlsm and .csv.")

        mk = re.sub(r"[^a-z0-9_-]", "", str(marketplace_key or "").strip().lower())
        if not mk:
            raise WorkspaceError(400, "Marketplace is required.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot add marketplace templates.")
            if not self.can_access_marketplace(member, mk):
                raise WorkspaceError(403, "Your account is not assigned to this marketplace.")

            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(filename or "template.xlsx").name)[:160]
            mime = (
                "text/csv"
                if ext == "csv"
                else (
                    "application/vnd.ms-excel.sheet.macroEnabled.12"
                    if ext == "xlsm"
                    else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            )
            rel_key = f"templates/{mk}/{uuid.uuid4()}/{safe_name}"
            stored_path = self._save_bytes(rel_key, content)

            h_row = max(1, min(100, int(header_row or 1)))
            d_row = max(h_row + 1, min(200, int(data_start_row or (h_row + 1))))
            label = (marketplace_label or mk.title()).strip()[:120]
            cat = (category or "General").strip()[:120]
            t_name = (template_name or f"{label} {cat}").strip()[:180]

            row = WorkspaceTemplateModel(
                workspace_id=member["workspace_id"],
                marketplace_key=mk,
                marketplace_label=label,
                category=cat,
                template_name=t_name,
                file_name=safe_name,
                storage_path=stored_path,
                content_type=mime,
                file_bytes=len(content),
                header_row=h_row,
                data_start_row=d_row,
                sheet_name=(sheet_name or "").strip()[:120] or None,
                config={},
                active=True,
                created_by=user.id,
            )
            db.add(row)
            db.flush()
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_template_added",
                "marketplace_template",
                row.id,
                {"marketplace_key": mk, "category": cat, "template_name": t_name},
            )
            return self._tpl_dict(row)

    def download_template(self, user: UserRecord, template_id: str) -> Tuple[bytes, str, str]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            row = (
                db.query(WorkspaceTemplateModel)
                .filter(
                    WorkspaceTemplateModel.id == template_id,
                    WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                    WorkspaceTemplateModel.active.is_(True),
                )
                .first()
            )
            if not row or not self.can_access_marketplace(member, row.marketplace_key):
                raise WorkspaceError(404, "Template not found.")

            data = self._read_bytes(row.storage_path)
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_template_downloaded",
                "marketplace_template",
                row.id,
                {"marketplace_key": row.marketplace_key, "template_name": row.template_name},
            )
            return data, row.content_type, row.file_name

    def update_template(
        self, user: UserRecord, template_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot change marketplace templates.")
            row = (
                db.query(WorkspaceTemplateModel)
                .filter(
                    WorkspaceTemplateModel.id == template_id,
                    WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                    WorkspaceTemplateModel.active.is_(True),
                )
                .first()
            )
            if not row or not self.can_access_marketplace(member, row.marketplace_key):
                raise WorkspaceError(404, "Template not found.")

            if "config" in payload and isinstance(payload["config"], dict):
                row.config = dict(payload["config"])
            if payload.get("header_row") is not None:
                row.header_row = max(1, min(100, int(payload["header_row"])))
            if payload.get("data_start_row") is not None:
                row.data_start_row = max(row.header_row + 1, min(200, int(payload["data_start_row"])))
            if "sheet_name" in payload:
                row.sheet_name = str(payload.get("sheet_name") or "")[:120] or None
            if "category" in payload:
                row.category = str(payload.get("category") or "General")[:120]
            if "template_name" in payload:
                row.template_name = str(payload.get("template_name") or row.template_name)[:180]

            db.flush()
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_template_updated",
                "marketplace_template",
                row.id,
                {"marketplace_key": row.marketplace_key, "template_name": row.template_name},
            )
            return self._tpl_dict(row)

    def delete_template(self, user: UserRecord, template_id: str) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot change marketplace templates.")
            row = (
                db.query(WorkspaceTemplateModel)
                .filter(
                    WorkspaceTemplateModel.id == template_id,
                    WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                    WorkspaceTemplateModel.active.is_(True),
                )
                .first()
            )
            if not row or not self.can_access_marketplace(member, row.marketplace_key):
                raise WorkspaceError(404, "Template not found.")

            row.active = False
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_template_removed",
                "marketplace_template",
                row.id,
                {"marketplace_key": row.marketplace_key, "template_name": row.template_name},
            )
            return {"deleted": True, "id": row.id}

    # --- Catalog Runs & Versions ---
    @staticmethod
    def _run_dict(row: CatalogRunModel, indexed_count: int = 0) -> Dict[str, Any]:
        return {
            "id": row.id,
            "catalog_name": row.catalog_name,
            "input_type": row.input_type,
            "catalog_status": row.catalog_status,
            "destination_status": dict(row.destination_status or {}),
            "source_filename": row.source_filename,
            "source_bytes": row.source_bytes,
            "source_sheet": row.source_sheet,
            "source_headers": list(row.source_headers or []),
            "marketplace_keys": list(row.marketplace_keys or []),
            "source_rows": row.source_rows,
            "status": row.status,
            "ready_count": row.ready_count,
            "review_count": row.review_count,
            "error_count": row.error_count,
            "output_manifest": list(row.output_manifest or []),
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
            "indexed_product_count": indexed_count,
        }

    def _run_visible_to_member(self, member: Dict[str, Any], run: CatalogRunModel) -> bool:
        if self.has_full_marketplace_access(member):
            return True
        allowed = set(member.get("marketplace_keys") or [])
        run_markets = set(run.marketplace_keys or [])
        return bool(run_markets) and run_markets.issubset(allowed)

    def list_runs(self, user: UserRecord) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            runs = (
                db.query(CatalogRunModel)
                .filter(CatalogRunModel.workspace_id == member["workspace_id"])
                .order_by(CatalogRunModel.created_at.desc())
                .limit(100)
                .all()
            )
            visible_runs = [r for r in runs if self._run_visible_to_member(member, r)]
            counts = dict(
                db.query(WorkspaceProductModel.source_run_id, func.count(WorkspaceProductModel.id))
                .filter(WorkspaceProductModel.workspace_id == member["workspace_id"])
                .group_by(WorkspaceProductModel.source_run_id)
                .all()
            )
            return [self._run_dict(r, int(counts.get(r.id, 0))) for r in visible_runs]

    def get_runs_summary(
        self, user: UserRecord, date_from: Optional[str], date_to: Optional[str]
    ) -> Dict[str, Any]:
        d_from = date_from or "2000-01-01"
        d_to = date_to or datetime.now(timezone.utc).date().isoformat()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d_from) or not re.match(r"^\d{4}-\d{2}-\d{2}$", d_to) or d_from > d_to:
            raise WorkspaceError(400, "Choose a valid overview date range.")

        start_dt = datetime.fromisoformat(f"{d_from}T00:00:00+00:00")
        end_dt = datetime.fromisoformat(f"{d_to}T00:00:00+00:00") + timedelta(days=1)
        span_days = max(1, (end_dt - start_dt).days)
        bucket = "day" if span_days <= 45 else ("week" if span_days <= 180 else "month")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            runs = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.workspace_id == member["workspace_id"],
                    CatalogRunModel.created_at >= start_dt,
                    CatalogRunModel.created_at < end_dt,
                )
                .all()
            )
            counts = dict(
                db.query(WorkspaceProductModel.source_run_id, func.count(WorkspaceProductModel.id))
                .filter(WorkspaceProductModel.workspace_id == member["workspace_id"])
                .group_by(WorkspaceProductModel.source_run_id)
                .all()
            )
            filtered = [
                (r, int(counts.get(r.id, 0)))
                for r in runs
                if self._run_visible_to_member(member, r)
                and (r.input_type == "marketplace_ready" or int(counts.get(r.id, 0)) > 0)
            ]

            total_catalogs = len(filtered)
            total_products = sum(pc for _, pc in filtered)
            mp_agg: Dict[str, Dict[str, Any]] = {}
            tl_agg: Dict[Tuple[str, str], Dict[str, Any]] = {}
            allowed = set(member.get("marketplace_keys") or [])
            full = self.has_full_marketplace_access(member)

            for r, pc in filtered:
                dt_local = (r.created_at or _utc_now()).astimezone(timezone(timedelta(hours=5, minutes=30)))
                if bucket == "day":
                    period = dt_local.date().isoformat()
                elif bucket == "week":
                    period = (dt_local.date() - timedelta(days=dt_local.weekday())).isoformat()
                else:
                    period = dt_local.strftime("%Y-%m-01")

                for mk in (r.marketplace_keys or []):
                    if not full and mk not in allowed:
                        continue
                    mp_entry = mp_agg.setdefault(mk, {"marketplace_key": mk, "catalog_count": 0, "product_count": 0})
                    mp_entry["catalog_count"] += 1
                    mp_entry["product_count"] += pc

                    tl_entry = tl_agg.setdefault(
                        (period, mk),
                        {"period": period, "marketplace_key": mk, "catalog_count": 0, "product_count": 0},
                    )
                    tl_entry["catalog_count"] += 1
                    tl_entry["product_count"] += pc

            marketplaces = sorted(
                mp_agg.values(),
                key=lambda x: (-x["catalog_count"], -x["product_count"]),
            )
            timeline = [tl_agg[k] for k in sorted(tl_agg.keys())]
            return {
                "summary": {"total_catalogs": total_catalogs, "total_products": total_products},
                "marketplaces": marketplaces,
                "timeline": timeline,
                "bucket": bucket,
                "date_from": d_from,
                "date_to": d_to,
            }

    def create_run(
        self,
        user: UserRecord,
        filename: str,
        content: bytes,
        catalog_name: str,
        input_type: str,
        source_headers: List[Any],
        marketplace_keys: List[Any],
        template_ids: Optional[List[str]],
        source_rows: int,
        source_sheet: str,
    ) -> Dict[str, Any]:
        if not content:
            raise WorkspaceError(400, "The source file is empty.")
        if len(content) > 12 * 1024 * 1024:
            raise WorkspaceError(413, "Source file is larger than the 12 MB limit.")
        ext = Path(filename or "catalog.xlsx").suffix.lower().lstrip(".")
        if ext not in ("xlsx", "xlsm", "xls", "csv"):
            raise WorkspaceError(415, "Supported source formats: .xlsx, .xlsm, .xls and .csv.")

        markets = self.clean_marketplace_keys(marketplace_keys)
        if not markets or len(markets) != len(marketplace_keys or []):
            raise WorkspaceError(400, "Choose at least one valid marketplace.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role is read-only for catalog processing.")
            if any(not self.can_access_marketplace(member, k) for k in markets):
                raise WorkspaceError(403, "Your account is not assigned to every selected marketplace.")

            if template_ids:
                clean_tids = list(dict.fromkeys(str(x).strip() for x in template_ids if str(x).strip()))
                matched_tpls = (
                    db.query(WorkspaceTemplateModel)
                    .filter(
                        WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                        WorkspaceTemplateModel.active.is_(True),
                        WorkspaceTemplateModel.id.in_(clean_tids),
                    )
                    .all()
                )
                if len(matched_tpls) != len(clean_tids):
                    raise WorkspaceError(
                        400,
                        "One or more selected marketplace templates are no longer available.",
                    )
                configured = {t.marketplace_key for t in matched_tpls}
                if any(k not in configured for k in markets):
                    raise WorkspaceError(
                        400,
                        "Every selected marketplace must have a configured category template.",
                    )

            clean_name = (catalog_name or Path(filename or "catalog.xlsx").stem).strip()[:160]
            in_type = (input_type or "raw_catalog").strip()
            if in_type not in ("raw_catalog", "marketplace_ready"):
                raise WorkspaceError(400, "Choose a valid catalog file type.")

            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(filename or "catalog.xlsx").name)[:160]
            mime = (
                "text/csv"
                if ext == "csv"
                else (
                    "application/vnd.ms-excel"
                    if ext == "xls"
                    else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            )
            rel_key = f"sources/{uuid.uuid4()}/{safe_name}"
            stored_path = self._save_bytes(rel_key, content)
            rows_num = max(0, min(1_000_000, int(source_rows or 0)))
            dest_status = {k: {"status": "Processing"} for k in markets}

            run = CatalogRunModel(
                workspace_id=member["workspace_id"],
                catalog_name=clean_name,
                input_type=in_type,
                catalog_status="Processing",
                destination_status=dest_status,
                source_filename=safe_name,
                source_storage_path=stored_path,
                source_bytes=len(content),
                source_sheet=(source_sheet or "")[:120] or None,
                source_headers=list(source_headers or []),
                marketplace_keys=markets,
                source_rows=rows_num,
                created_by=user.id,
            )
            db.add(run)
            db.flush()

            if in_type == "marketplace_ready":
                db.add(
                    CatalogVersionModel(
                        workspace_id=member["workspace_id"],
                        catalog_run_id=run.id,
                        version_number=1,
                        file_name=safe_name,
                        storage_path=stored_path,
                        content_type=mime,
                        file_bytes=len(content),
                        source_rows=rows_num,
                        version_note="Initial marketplace-ready catalog upload",
                        created_by=user.id,
                    )
                )

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "catalog_uploaded",
                "catalog_run",
                run.id,
                {
                    "catalog_name": clean_name,
                    "source_filename": safe_name,
                    "source_rows": rows_num,
                    "marketplace_keys": markets,
                    "input_type": in_type,
                },
            )
            return self._run_dict(run, 0)

    def get_run(self, user: UserRecord, run_id: str) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            row = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not row or not self._run_visible_to_member(member, row):
                raise WorkspaceError(404, "Run not found.")
            return self._run_dict(row)

    def update_run(self, user: UserRecord, run_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot update catalog runs.")
            row = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not row or not self._run_visible_to_member(member, row):
                raise WorkspaceError(404, "Run not found.")

            status_val = str(payload.get("status") or "processed")[:32]
            ready = max(0, int(payload.get("ready_count") or 0))
            review = max(0, int(payload.get("review_count") or 0))
            errors = max(0, int(payload.get("error_count") or 0))
            manifest = payload.get("output_manifest")
            if not isinstance(manifest, list):
                manifest = []

            catalog_status = payload.get("catalog_status", row.catalog_status)
            if catalog_status not in ALLOWED_CATALOG_STATUSES:
                raise WorkspaceError(400, "Invalid catalog status.")

            dest_status = payload.get("destination_status", row.destination_status)
            if not isinstance(dest_status, dict):
                raise WorkspaceError(400, "Destination status must be an object keyed by marketplace.")

            row.status = status_val
            row.ready_count = ready
            row.review_count = review
            row.error_count = errors
            row.output_manifest = manifest
            row.catalog_status = catalog_status
            row.destination_status = dest_status
            db.flush()

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "catalog_export_completed" if status_val == "completed" else "catalog_run_updated",
                "catalog_run",
                row.id,
                {
                    "catalog_name": row.catalog_name,
                    "source_filename": row.source_filename,
                    "status": status_val,
                    "catalog_status": catalog_status,
                    "ready_count": ready,
                    "error_count": errors,
                },
            )
            return self._run_dict(row)

    def get_catalog_versions(
        self, user: UserRecord, run_id: str, download: bool = False
    ) -> Dict[str, Any]:
        if not run_id:
            raise WorkspaceError(400, "Catalog ID is required.")
        with self._session_scope() as db:
            member = self._require_member(db, user)
            run = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not run or not self._run_visible_to_member(member, run):
                raise WorkspaceError(404, "Catalog not found.")

            versions = (
                db.query(CatalogVersionModel)
                .filter(
                    CatalogVersionModel.workspace_id == member["workspace_id"],
                    CatalogVersionModel.catalog_run_id == run_id,
                )
                .order_by(CatalogVersionModel.version_number.desc())
                .all()
            )
            if download:
                import base64

                latest = versions[0] if versions else None
                path_str = latest.storage_path if latest else run.source_storage_path
                raw = self._read_bytes(path_str)
                return {
                    "file_name": latest.file_name if latest else run.source_filename,
                    "content_type": (
                        latest.content_type
                        if latest
                        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    ),
                    "file_bytes": latest.file_bytes if latest else run.source_bytes,
                    "base64": base64.b64encode(raw).decode("ascii"),
                }

            return {
                "versions": [
                    {
                        "id": v.id,
                        "version_number": v.version_number,
                        "file_name": v.file_name,
                        "file_bytes": v.file_bytes,
                        "source_rows": v.source_rows,
                        "version_note": v.version_note,
                        "created_by": v.created_by,
                        "created_at": _iso(v.created_at),
                    }
                    for v in versions
                ]
            }

    def add_catalog_version(
        self,
        user: UserRecord,
        run_id: str,
        filename: str,
        content: bytes,
        content_type: str,
        source_rows: int,
        version_note: str,
    ) -> Dict[str, Any]:
        if not run_id or not content:
            raise WorkspaceError(400, "Choose a catalog and an updated workbook.")
        if len(content) > 12 * 1024 * 1024:
            raise WorkspaceError(413, "Updated workbook is larger than 12 MB.")

        ext = Path(filename or "catalog-update.xlsx").suffix.lower().lstrip(".")
        if ext not in ("xlsx", "xlsm", "xls", "csv"):
            raise WorkspaceError(415, "Supported formats: XLSX, XLSM, XLS or CSV.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot update catalogs.")
            run = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not run:
                raise WorkspaceError(404, "Catalog not found.")
            if not self._run_visible_to_member(member, run):
                raise WorkspaceError(
                    403, "Your account is not assigned to every marketplace in this catalog."
                )

            curr_ver = (
                db.query(func.max(CatalogVersionModel.version_number))
                .filter(
                    CatalogVersionModel.workspace_id == member["workspace_id"],
                    CatalogVersionModel.catalog_run_id == run_id,
                )
                .scalar()
                or 0
            )
            next_ver = int(curr_ver) + 1
            safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(filename or "catalog.xlsx").name)[:160]
            mime = content_type or (
                "text/csv"
                if ext == "csv"
                else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            rel_key = f"catalog-versions/{member['workspace_id']}/{run_id}/{next_ver}-{uuid.uuid4()}-{safe_name}"
            stored_path = self._save_bytes(rel_key, content)

            ver = CatalogVersionModel(
                workspace_id=member["workspace_id"],
                catalog_run_id=run_id,
                version_number=next_ver,
                file_name=safe_name,
                storage_path=stored_path,
                content_type=mime,
                file_bytes=len(content),
                source_rows=max(0, int(source_rows or 0)),
                version_note=(version_note or "Catalog product update")[:240],
                created_by=user.id,
            )
            db.add(ver)
            db.flush()
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "catalog_version_uploaded",
                "catalog_run",
                run_id,
                {"version_number": next_ver, "file_name": safe_name},
            )
            return {
                "id": ver.id,
                "version_number": ver.version_number,
                "file_name": ver.file_name,
                "file_bytes": ver.file_bytes,
                "source_rows": ver.source_rows,
                "version_note": ver.version_note,
                "created_at": _iso(ver.created_at),
            }

    # --- Products & Listing Status ---
    def _recompute_listing_statuses(
        self, db: Session, workspace_id: str, product_ids: List[str]
    ) -> None:
        if not product_ids:
            return
        listings = (
            db.query(MarketplaceListingModel, WorkspaceTemplateModel)
            .join(
                WorkspaceTemplateModel,
                WorkspaceTemplateModel.id == MarketplaceListingModel.template_id,
            )
            .filter(
                MarketplaceListingModel.workspace_id == workspace_id,
                MarketplaceListingModel.product_id.in_(product_ids),
            )
            .all()
        )
        for ml, mt in listings:
            variants = (
                db.query(WorkspaceVariantModel)
                .filter(
                    WorkspaceVariantModel.workspace_id == workspace_id,
                    WorkspaceVariantModel.product_id == ml.product_id,
                )
                .all()
            )
            v_ids = [v.id for v in variants]
            assets = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == workspace_id,
                    MediaAssetModel.variant_id.in_(v_ids or [""]),
                )
                .all()
            )
            if any(a.review_status == "pending_review" for a in assets):
                ml.listing_status = "Image Review"
                continue

            reqs = (mt.config or {}).get("media_requirements")
            if not isinstance(reqs, list) or len(reqs) == 0:
                reqs = [{"key": "main", "required": True, "column": "__default__"}]
            else:
                if any(
                    bool(req.get("required", True))
                    and not str(req.get("column") or "").strip()
                    for req in reqs
                ):
                    ml.listing_status = "Needs Attention"
                    continue

            required_keys = [
                str(req.get("key") or "main")
                for req in reqs
                if bool(req.get("required", True))
            ]
            has_rejected_missing = False
            has_missing = False
            for v in variants:
                v_assets = [a for a in assets if a.variant_id == v.id]
                for req_key in required_keys:
                    has_approved = any(
                        a.view_key == req_key and a.review_status == "approved"
                        for a in v_assets
                    )
                    if not has_approved:
                        has_missing = True
                        if any(
                            a.view_key == req_key and a.review_status == "rejected"
                            for a in v_assets
                        ):
                            has_rejected_missing = True
            if has_rejected_missing:
                ml.listing_status = "Needs Attention"
            elif has_missing:
                ml.listing_status = "Needs Images"
            else:
                ml.listing_status = "Ready to Submit"

    def list_products(self, user: UserRecord, run_id: str = "") -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            query = (
                db.query(
                    MarketplaceListingModel,
                    WorkspaceProductModel,
                    WorkspaceTemplateModel,
                )
                .join(
                    WorkspaceProductModel,
                    WorkspaceProductModel.id == MarketplaceListingModel.product_id,
                )
                .join(
                    WorkspaceTemplateModel,
                    WorkspaceTemplateModel.id == MarketplaceListingModel.template_id,
                )
                .filter(MarketplaceListingModel.workspace_id == member["workspace_id"])
            )
            if not self.has_full_marketplace_access(member):
                query = query.filter(
                    MarketplaceListingModel.marketplace_key.in_(member["marketplace_keys"] or [""])
                )
            if run_id:
                query = query.filter(WorkspaceProductModel.source_run_id == run_id)

            rows = query.order_by(
                WorkspaceProductModel.created_at.desc(),
                WorkspaceProductModel.title.asc(),
            ).limit(1000).all()

            product_ids = list({p.id for _, p, _ in rows})
            variants = (
                db.query(WorkspaceVariantModel)
                .filter(
                    WorkspaceVariantModel.workspace_id == member["workspace_id"],
                    WorkspaceVariantModel.product_id.in_(product_ids or [""]),
                )
                .all()
            )
            by_product_skus: Dict[str, List[str]] = {}
            by_product_vids: Dict[str, List[str]] = {}
            for v in variants:
                by_product_skus.setdefault(v.product_id, []).append(v.sku)
                by_product_vids.setdefault(v.product_id, []).append(v.id)

            all_vids = [v.id for v in variants]
            assets = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == member["workspace_id"],
                    MediaAssetModel.variant_id.in_(all_vids or [""]),
                )
                .all()
            )
            assets_by_vid: Dict[str, List[MediaAssetModel]] = {}
            for a in assets:
                if a.variant_id:
                    assets_by_vid.setdefault(a.variant_id, []).append(a)

            out: List[Dict[str, Any]] = []
            for ml, p, mt in rows:
                skus = sorted(set(by_product_skus.get(p.id, [])))
                vids = by_product_vids.get(p.id, [])
                p_assets = [a for vid in vids for a in assets_by_vid.get(vid, [])]
                out.append(
                    {
                        "listing_id": ml.id,
                        "product_id": p.id,
                        "product_key": p.product_key,
                        "title": p.title,
                        "brand": p.brand,
                        "category": p.category,
                        "source_run_id": p.source_run_id,
                        "marketplace_key": ml.marketplace_key,
                        "marketplace_label": mt.marketplace_label,
                        "template_category": mt.category,
                        "template_name": mt.template_name,
                        "template_id": mt.id,
                        "listing_status": ml.listing_status,
                        "seller_account_label": ml.seller_account_label,
                        "sku_count": len(skus),
                        "sku_list": ", ".join(skus),
                        "image_count": len(p_assets),
                        "approved_image_count": sum(1 for a in p_assets if a.review_status == "approved"),
                        "pending_image_count": sum(1 for a in p_assets if a.review_status == "pending_review"),
                        "created_at": _iso(p.created_at),
                        "updated_at": _iso(ml.updated_at),
                    }
                )
            return out

    def import_products(
        self,
        user: UserRecord,
        run_id: str,
        rows_raw: List[Dict[str, Any]],
        template_ids: List[str],
    ) -> Dict[str, Any]:
        if not run_id or not rows_raw or len(rows_raw) > 200:
            raise WorkspaceError(400, "Import between 1 and 200 product rows per request.")
        clean_tids = list(dict.fromkeys(str(x).strip() for x in template_ids if str(x).strip()))
        if not clean_tids:
            raise WorkspaceError(400, "Select at least one configured marketplace template.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot import products.")

            run = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not run:
                raise WorkspaceError(404, "Catalog batch not found.")

            tpls = (
                db.query(WorkspaceTemplateModel)
                .filter(
                    WorkspaceTemplateModel.workspace_id == member["workspace_id"],
                    WorkspaceTemplateModel.active.is_(True),
                    WorkspaceTemplateModel.id.in_(clean_tids),
                )
                .all()
            )
            if len(tpls) != len(clean_tids):
                raise WorkspaceError(400, "One or more selected templates are unavailable.")
            if any(not self.can_access_marketplace(member, t.marketplace_key) for t in tpls):
                raise WorkspaceError(403, "Your account is not assigned to every selected marketplace.")

            touched_products: Dict[str, WorkspaceProductModel] = {}
            variant_count = 0
            for idx, r in enumerate(rows_raw):
                pkey = str(r.get("product_key") or r.get("sku") or f"product-{idx + 1}").strip()[:160]
                sku = str(r.get("sku") or pkey or f"sku-{idx + 1}").strip()[:160]
                title = str(r.get("title") or "").strip()[:500] or pkey
                brand = str(r.get("brand") or "").strip()[:180] or None
                category = str(r.get("category") or "").strip()[:180] or None
                desc = str(r.get("description") or "").strip()[:3000] or None
                row_idx = max(0, int(r.get("source_row_index") or idx))
                s_data = r.get("source_data") if isinstance(r.get("source_data"), dict) else {}
                v_data = r.get("variant_data") if isinstance(r.get("variant_data"), dict) else {}
                img_urls = [
                    u for u in (r.get("image_urls") or []) if isinstance(u, str) and u.lower().startswith("https://")
                ][:8]

                prod = (
                    db.query(WorkspaceProductModel)
                    .filter(
                        WorkspaceProductModel.workspace_id == member["workspace_id"],
                        WorkspaceProductModel.source_run_id == run_id,
                        WorkspaceProductModel.product_key == pkey,
                    )
                    .first()
                )
                if prod is None:
                    prod = WorkspaceProductModel(
                        workspace_id=member["workspace_id"],
                        source_run_id=run_id,
                        product_key=pkey,
                        title=title,
                        brand=brand,
                        category=category,
                        description=desc,
                        source_data=dict(s_data),
                        created_by=user.id,
                    )
                    db.add(prod)
                    db.flush()
                else:
                    prod.title = title
                    prod.brand = brand
                    prod.category = category
                    prod.description = desc
                    prod.source_data = {**(prod.source_data or {}), **s_data}

                touched_products[prod.id] = prod

                var = (
                    db.query(WorkspaceVariantModel)
                    .filter(
                        WorkspaceVariantModel.workspace_id == member["workspace_id"],
                        WorkspaceVariantModel.product_id == prod.id,
                        WorkspaceVariantModel.sku == sku,
                    )
                    .first()
                )
                if var is None:
                    var = WorkspaceVariantModel(
                        workspace_id=member["workspace_id"],
                        product_id=prod.id,
                        sku=sku,
                        source_row_index=row_idx,
                        variant_data=dict(v_data),
                    )
                    db.add(var)
                    db.flush()
                else:
                    var.source_row_index = row_idx
                    var.variant_data = {**(var.variant_data or {}), **v_data}
                variant_count += 1

                for ord_idx, url in enumerate(img_urls, start=1):
                    vkey = "main" if ord_idx == 1 else f"alternate_{ord_idx - 1}"
                    exists = (
                        db.query(MediaAssetModel.id)
                        .filter(
                            MediaAssetModel.workspace_id == member["workspace_id"],
                            MediaAssetModel.variant_id == var.id,
                            MediaAssetModel.view_key == vkey,
                            MediaAssetModel.source_url == url,
                        )
                        .first()
                    )
                    if not exists:
                        db.add(
                            MediaAssetModel(
                                workspace_id=member["workspace_id"],
                                product_id=prod.id,
                                variant_id=var.id,
                                source_run_id=run_id,
                                source_url=url,
                                view_key=vkey,
                                asset_type="original",
                                review_status="pending_review",
                            )
                        )

            for prod_id in touched_products:
                for t in tpls:
                    exists_ml = (
                        db.query(MarketplaceListingModel.id)
                        .filter(
                            MarketplaceListingModel.workspace_id == member["workspace_id"],
                            MarketplaceListingModel.product_id == prod_id,
                            MarketplaceListingModel.template_id == t.id,
                        )
                        .first()
                    )
                    if not exists_ml:
                        db.add(
                            MarketplaceListingModel(
                                workspace_id=member["workspace_id"],
                                product_id=prod_id,
                                marketplace_key=t.marketplace_key,
                                template_id=t.id,
                            )
                        )

            db.flush()
            self._recompute_listing_statuses(db, member["workspace_id"], list(touched_products.keys()))

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "products_imported",
                "catalog_run",
                run_id,
                {
                    "imported_rows": len(rows_raw),
                    "created_or_updated_products": len(touched_products),
                    "variants": variant_count,
                    "templates": len(tpls),
                },
            )
            return {
                "imported_rows": len(rows_raw),
                "products_created_or_updated": len(touched_products),
                "variants_created_or_updated": variant_count,
            }

    # --- Media Studio (with Nano Banana & ImgBB Integration) ---
    @staticmethod
    def _asset_url(row: MediaAssetModel) -> str:
        if row.source_url and row.source_url.startswith(("https://", "http://")) and not row.storage_path:
            return row.source_url
        if row.storage_path:
            # If hosted externally (e.g. ImgBB) after approval, source_url stores the HTTPS URL.
            if row.source_url and row.source_url.startswith("https://i.ibb.co/"):
                return row.source_url
            return f"/api/media/files/{row.id}"
        return row.source_url or ""

    def _asset_dict(
        self,
        row: MediaAssetModel,
        prod: Optional[WorkspaceProductModel] = None,
        var: Optional[WorkspaceVariantModel] = None,
        run: Optional[CatalogRunModel] = None,
    ) -> Dict[str, Any]:
        return {
            "id": row.id,
            "product_id": row.product_id,
            "variant_id": row.variant_id,
            "source_run_id": row.source_run_id,
            "parent_asset_id": row.parent_asset_id,
            "source_url": row.source_url,
            "storage_key": row.storage_path,
            "view_key": row.view_key,
            "asset_type": row.asset_type,
            "review_status": row.review_status,
            "generation_prompt": row.generation_prompt,
            "mime_type": row.mime_type,
            "review_note": row.review_note,
            "approved_at": _iso(row.approved_at),
            "asset_name": row.asset_name,
            "marketplace_key": row.marketplace_key,
            "created_at": _iso(row.created_at),
            "product_key": prod.product_key if prod else None,
            "title": prod.title if prod else None,
            "sku": var.sku if var else None,
            "catalog_name": run.catalog_name if run else None,
            "asset_url": self._asset_url(row),
        }

    def list_media(
        self,
        user: UserRecord,
        run_id: str = "",
        product_id: str = "",
        unassigned: bool = False,
    ) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            query = (
                db.query(MediaAssetModel, WorkspaceProductModel, WorkspaceVariantModel, CatalogRunModel)
                .outerjoin(WorkspaceProductModel, WorkspaceProductModel.id == MediaAssetModel.product_id)
                .outerjoin(WorkspaceVariantModel, WorkspaceVariantModel.id == MediaAssetModel.variant_id)
                .outerjoin(CatalogRunModel, CatalogRunModel.id == MediaAssetModel.source_run_id)
                .filter(MediaAssetModel.workspace_id == member["workspace_id"])
            )
            if run_id:
                query = query.filter(MediaAssetModel.source_run_id == run_id)
            if product_id:
                query = query.filter(MediaAssetModel.product_id == product_id)
            if unassigned:
                query = query.filter(MediaAssetModel.product_id.is_(None))

            allowed = set(member.get("marketplace_keys") or [])
            full = self.has_full_marketplace_access(member)
            rows = query.order_by(MediaAssetModel.created_at.desc()).limit(1500).all()

            out = []
            for a, p, v, r in rows:
                if not full and a.marketplace_key and a.marketplace_key not in allowed:
                    continue
                out.append(self._asset_dict(a, p, v, r))
            return out

    def get_media_summary(
        self, user: UserRecord, date_from: Optional[str], date_to: Optional[str]
    ) -> Dict[str, Any]:
        d_from = date_from or "2000-01-01"
        d_to = date_to or datetime.now(timezone.utc).date().isoformat()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d_from) or not re.match(r"^\d{4}-\d{2}-\d{2}$", d_to) or d_from > d_to:
            raise WorkspaceError(400, "Choose a valid overview date range.")

        start_dt = datetime.fromisoformat(f"{d_from}T00:00:00+00:00")
        end_dt = datetime.fromisoformat(f"{d_to}T00:00:00+00:00") + timedelta(days=1)
        span_days = max(1, (end_dt - start_dt).days)
        bucket = "day" if span_days <= 45 else ("week" if span_days <= 180 else "month")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            rows = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == member["workspace_id"],
                    MediaAssetModel.asset_type == "ai_generated",
                    MediaAssetModel.created_at >= start_dt,
                    MediaAssetModel.created_at < end_dt,
                )
                .all()
            )
            full = self.has_full_marketplace_access(member)
            allowed = set(member.get("marketplace_keys") or [])
            mp_agg: Dict[str, Dict[str, Any]] = {}
            tl_agg: Dict[Tuple[str, str], Dict[str, Any]] = {}
            total_gen = 0

            for a in rows:
                mk = a.marketplace_key or "unassigned"
                if not full and a.marketplace_key and a.marketplace_key not in allowed:
                    continue
                total_gen += 1
                mp_agg.setdefault(mk, {"marketplace_key": mk, "generated": 0})["generated"] += 1
                dt_local = (a.created_at or _utc_now()).astimezone(timezone(timedelta(hours=5, minutes=30)))
                period = (
                    dt_local.date().isoformat()
                    if bucket == "day"
                    else (
                        (dt_local.date() - timedelta(days=dt_local.weekday())).isoformat()
                        if bucket == "week"
                        else dt_local.strftime("%Y-%m-01")
                    )
                )
                tl_entry = tl_agg.setdefault(
                    (period, mk), {"period": period, "marketplace_key": mk, "generated": 0}
                )
                tl_entry["generated"] += 1

            return {
                "stats": {"generated": total_gen},
                "marketplaces": sorted(mp_agg.values(), key=lambda x: -x["generated"]),
                "timeline": [tl_agg[k] for k in sorted(tl_agg.keys())],
                "bucket": bucket,
                "date_from": d_from,
                "date_to": d_to,
            }

    @staticmethod
    def _extract_variant_source_url(v: WorkspaceVariantModel, assets: List[MediaAssetModel]) -> str:
        candidates: List[Tuple[int, str]] = []
        for k, val in (v.variant_data or {}).items():
            if not isinstance(val, str) or not val.lower().startswith("https://"):
                continue
            kl = k.lower()
            if any(tok in kl for tok in ("image", "photo", "picture", "img", "media")):
                prio = 0 if any(p in kl for p in ("main", "primary", "front")) else 1
                candidates.append((prio, val.strip()))
        if candidates:
            candidates.sort(key=lambda x: x[0])
            return candidates[0][1]
        for a in sorted(assets, key=lambda x: x.created_at or _utc_now(), reverse=True):
            if a.source_url and a.source_url.lower().startswith("https://"):
                return a.source_url.strip()
        return ""

    def lookup_media(
        self, user: UserRecord, q: str, marketplace_key: str = "", run_id: str = ""
    ) -> List[Dict[str, Any]]:
        clean_q = (q or "").strip()[:100]
        if len(clean_q) < 2:
            raise WorkspaceError(400, "Enter at least two characters to search for a SKU.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            pattern = f"%{clean_q.lower()}%"
            rows = (
                db.query(
                    WorkspaceVariantModel,
                    WorkspaceProductModel,
                    CatalogRunModel,
                    MarketplaceListingModel,
                    WorkspaceTemplateModel,
                )
                .join(WorkspaceProductModel, WorkspaceProductModel.id == WorkspaceVariantModel.product_id)
                .join(CatalogRunModel, CatalogRunModel.id == WorkspaceProductModel.source_run_id)
                .join(MarketplaceListingModel, MarketplaceListingModel.product_id == WorkspaceProductModel.id)
                .join(WorkspaceTemplateModel, WorkspaceTemplateModel.id == MarketplaceListingModel.template_id)
                .filter(
                    WorkspaceVariantModel.workspace_id == member["workspace_id"],
                    (
                        func.lower(WorkspaceVariantModel.sku).like(pattern)
                        | func.lower(WorkspaceProductModel.title).like(pattern)
                        | func.lower(WorkspaceProductModel.product_key).like(pattern)
                    ),
                )
                .order_by(CatalogRunModel.created_at.desc())
                .limit(80)
                .all()
            )
            full = self.has_full_marketplace_access(member)
            allowed = set(member.get("marketplace_keys") or [])
            seen = set()
            matches: List[Dict[str, Any]] = []
            for v, p, r, ml, mt in rows:
                if marketplace_key and ml.marketplace_key != marketplace_key:
                    continue
                if run_id and p.source_run_id != run_id:
                    continue
                if not full and ml.marketplace_key not in allowed:
                    continue
                pair = (v.id, ml.marketplace_key)
                if pair in seen:
                    continue
                seen.add(pair)
                v_assets = (
                    db.query(MediaAssetModel)
                    .filter(MediaAssetModel.variant_id == v.id)
                    .all()
                )
                matches.append(
                    {
                        "product_id": p.id,
                        "source_run_id": p.source_run_id,
                        "product_key": p.product_key,
                        "title": p.title,
                        "variant_id": v.id,
                        "sku": v.sku,
                        "catalog_name": r.catalog_name,
                        "listing_id": ml.id,
                        "marketplace_key": ml.marketplace_key,
                        "marketplace_label": mt.marketplace_label,
                        "category": mt.category,
                        "template_id": mt.id,
                        "source_image_url": self._extract_variant_source_url(v, v_assets),
                    }
                )
            return matches

    def _download_https_image(self, url: str) -> Tuple[bytes, str, str]:
        blocked, reason = is_blocked_external_url(url)
        if blocked:
            raise WorkspaceError(400, reason)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                if getattr(resp, "status", 200) >= 300:
                    raise WorkspaceError(422, "The listing image URL could not be fetched.")
                mime = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                ext_map = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
                if mime not in ext_map:
                    raise WorkspaceError(415, "The URL did not return a JPG, PNG or WebP image.")
                data = resp.read()
                if not data or len(data) > 8 * 1024 * 1024:
                    raise WorkspaceError(413, "Image must be non-empty and smaller than 8 MB.")
                return data, mime, ext_map[mime]
        except WorkspaceError:
            raise
        except Exception as exc:
            raise WorkspaceError(422, f"Could not fetch image: {exc}") from exc

    def pull_media(
        self, user: UserRecord, product_id: str, variant_id: str, marketplace_key: str
    ) -> Dict[str, Any]:
        mk = (marketplace_key or "").strip().lower()
        if not product_id or not variant_id or not mk:
            raise WorkspaceError(400, "Choose a marketplace listing and SKU first.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot import listing images.")
            if not self.can_access_marketplace(member, mk):
                raise WorkspaceError(403, "Your account is not assigned to this marketplace.")

            hit = (
                db.query(WorkspaceProductModel, WorkspaceVariantModel)
                .join(WorkspaceVariantModel, WorkspaceVariantModel.product_id == WorkspaceProductModel.id)
                .join(MarketplaceListingModel, MarketplaceListingModel.product_id == WorkspaceProductModel.id)
                .filter(
                    WorkspaceProductModel.id == product_id,
                    WorkspaceVariantModel.id == variant_id,
                    WorkspaceProductModel.workspace_id == member["workspace_id"],
                    MarketplaceListingModel.marketplace_key == mk,
                )
                .first()
            )
            if not hit:
                raise WorkspaceError(404, "The SKU is not available in the selected marketplace listing.")
            prod, var = hit
            v_assets = db.query(MediaAssetModel).filter(MediaAssetModel.variant_id == var.id).all()
            source_url = self._extract_variant_source_url(var, v_assets)
            if not source_url:
                raise WorkspaceError(422, "No source image URL is stored against this SKU. Use Upload images instead.")

            existing = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == member["workspace_id"],
                    MediaAssetModel.variant_id == var.id,
                    MediaAssetModel.source_url == source_url,
                    MediaAssetModel.asset_type == "original",
                )
                .first()
            )
            if existing and existing.storage_path:
                return {"asset": self._asset_dict(existing, prod, var), "reused": True}

            data, mime, ext = self._download_https_image(source_url)
            rel_key = f"media-originals/{member['workspace_id']}/{product_id}/{uuid.uuid4()}.{ext}"
            stored_path = self._save_bytes(rel_key, data)

            if existing:
                existing.storage_path = stored_path
                existing.mime_type = mime
                existing.marketplace_key = mk
                existing.asset_name = existing.asset_name or f"{var.sku} · original"
                db.flush()
                row = existing
                reused = True
            else:
                row = MediaAssetModel(
                    workspace_id=member["workspace_id"],
                    product_id=prod.id,
                    variant_id=var.id,
                    source_run_id=prod.source_run_id,
                    source_url=source_url,
                    storage_path=stored_path,
                    view_key="main",
                    asset_type="original",
                    review_status="pending_review",
                    mime_type=mime,
                    marketplace_key=mk,
                    asset_name=f"{var.sku} · original",
                    created_by=user.id,
                )
                db.add(row)
                db.flush()
                reused = False

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "listing_image_pulled",
                "media_asset",
                row.id,
                {"sku": var.sku, "marketplace_key": mk},
            )
            return {"asset": self._asset_dict(row, prod, var), "reused": reused}

    def upload_media(
        self,
        user: UserRecord,
        files_data: List[Tuple[str, str, bytes]],
        product_id: str = "",
        variant_id: str = "",
        marketplace_key: str = "",
        asset_name: str = "",
    ) -> Dict[str, Any]:
        mk = (marketplace_key or "").strip().lower()
        clean_name = (asset_name or "").strip()[:160]
        if bool(product_id) != bool(variant_id):
            raise WorkspaceError(400, "Both product and SKU are required when linking an upload.")
        if not product_id and not mk:
            raise WorkspaceError(400, "Choose a marketplace for this image upload.")
        if not product_id and not clean_name:
            raise WorkspaceError(400, "Enter a name for this image upload.")
        if not files_data:
            raise WorkspaceError(400, "Choose one or more product images.")
        if len(files_data) > 8:
            raise WorkspaceError(400, "Upload up to 8 source images at a time.")

        mime_ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot upload product media.")
            if mk and not self.can_access_marketplace(member, mk):
                raise WorkspaceError(403, "Your account is not assigned to this marketplace.")

            prod = None
            var = None
            if product_id:
                hit = (
                    db.query(WorkspaceProductModel, WorkspaceVariantModel, MarketplaceListingModel)
                    .join(WorkspaceVariantModel, WorkspaceVariantModel.product_id == WorkspaceProductModel.id)
                    .join(MarketplaceListingModel, MarketplaceListingModel.product_id == WorkspaceProductModel.id)
                    .filter(
                        WorkspaceProductModel.id == product_id,
                        WorkspaceVariantModel.id == variant_id,
                        WorkspaceProductModel.workspace_id == member["workspace_id"],
                    )
                    .first()
                )
                if not hit:
                    raise WorkspaceError(404, "The selected SKU is unavailable in this workspace.")
                prod, var, ml = hit
                if not mk:
                    mk = ml.marketplace_key

            created_assets = []
            for idx, (fname, ctype, raw_bytes) in enumerate(files_data, start=1):
                mime = (ctype or "").split(";")[0].strip().lower()
                if mime not in mime_ext:
                    raise WorkspaceError(415, "Use JPG, PNG or WebP source images.")
                if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
                    raise WorkspaceError(413, "Each image must be smaller than 8 MB.")

                rel_key = f"media-originals/{member['workspace_id']}/{product_id or 'unassigned'}/{uuid.uuid4()}.{mime_ext[mime]}"
                stored_path = self._save_bytes(rel_key, raw_bytes)
                base_stem = Path(fname or "Product image").stem[:160]
                label = (
                    f"{clean_name} · {idx}"
                    if clean_name and len(files_data) > 1
                    else (clean_name or base_stem)
                )
                row = MediaAssetModel(
                    workspace_id=member["workspace_id"],
                    product_id=prod.id if prod else None,
                    variant_id=var.id if var else None,
                    source_run_id=prod.source_run_id if prod else None,
                    source_url="",
                    storage_path=stored_path,
                    view_key="main",
                    asset_type="original",
                    review_status="pending_review",
                    mime_type=mime,
                    marketplace_key=mk or None,
                    asset_name=label,
                    created_by=user.id,
                )
                db.add(row)
                db.flush()
                created_assets.append(self._asset_dict(row, prod, var))

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "product_source_images_uploaded",
                "product_variant" if var else "media_asset",
                var.id if var else None,
                {"sku": var.sku if var else None, "marketplace_key": mk, "uploaded_count": len(created_assets), "unassigned": not prod},
            )
            return {"assets": created_assets, "unassigned": not prod}

    def generate_media_view(
        self,
        user: UserRecord,
        asset_id: str,
        view_key: str,
        custom_prompt: str = "",
        generator: Optional[NanoBananaAngleGenerator] = None,
    ) -> Dict[str, Any]:
        allowed_views = {"side", "back", "detail", "lifestyle", "closeup", "alternate_1", "alternate_2", "front"}
        if not asset_id or view_key not in allowed_views:
            raise WorkspaceError(400, "Choose a source image and a supported view.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot generate product images.")

            row = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.id == asset_id,
                    MediaAssetModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Source image not found.")

            prod = db.query(WorkspaceProductModel).filter(WorkspaceProductModel.id == row.product_id).first() if row.product_id else None
            var = db.query(WorkspaceVariantModel).filter(WorkspaceVariantModel.id == row.variant_id).first() if row.variant_id else None

            if row.storage_path and Path(row.storage_path).is_file():
                src_bytes = Path(row.storage_path).read_bytes()
            elif row.source_url:
                src_bytes, _, _ = self._download_https_image(row.source_url)
            else:
                raise WorkspaceError(422, "Source image has no image data or URL.")

            subject = (prod.title if prod else None) or row.asset_name or (var.sku if var else None) or "product"
            try:
                active_gen = generator or NanoBananaAngleGenerator()
                pil_img = active_gen.generate_angle(
                    source_image=src_bytes,
                    angle=view_key,
                    product_context=(custom_prompt.strip()[:1200] or subject),
                    aspect_ratio="1:1",
                )
            except WorkspaceError:
                raise
            except ValueError as exc:
                raise WorkspaceError(424, str(exc)) from exc
            except Exception as exc:
                raise WorkspaceError(502, f"Google AI image generation failed: {exc}") from exc

            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            out_bytes = buf.getvalue()
            rel_key = f"media-generated/{member['workspace_id']}/{row.product_id or 'unassigned'}/{uuid.uuid4()}.png"
            stored_path = self._save_bytes(rel_key, out_bytes)

            prompt_text = custom_prompt.strip()[:1200] or f"Generated {view_key} view for {subject}"
            new_row = MediaAssetModel(
                workspace_id=member["workspace_id"],
                product_id=row.product_id,
                variant_id=row.variant_id,
                source_run_id=row.source_run_id,
                parent_asset_id=row.id,
                source_url=row.source_url or "",
                storage_path=stored_path,
                view_key=view_key,
                asset_type="ai_generated",
                review_status="pending_review",
                generation_prompt=prompt_text,
                mime_type="image/png",
                marketplace_key=row.marketplace_key,
                asset_name=f"{view_key.replace('_', ' ')} image",
                created_by=user.id,
            )
            db.add(new_row)
            db.flush()

            if row.product_id:
                db.query(MarketplaceListingModel).filter(
                    MarketplaceListingModel.workspace_id == member["workspace_id"],
                    MarketplaceListingModel.product_id == row.product_id,
                ).update({"listing_status": "Image Review"}, synchronize_session=False)

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "product_image_generated",
                "media_asset",
                new_row.id,
                {"view_key": view_key, "asset_type": "ai_generated", "unassigned": not row.product_id},
            )
            return {
                "asset": self._asset_dict(new_row, prod, var),
                "note": "Generated image is pending human review and cannot be used until approved.",
            }

    def review_media(
        self,
        user: UserRecord,
        asset_ids: List[str],
        review_status: str,
        review_note: str = "",
        asset_names: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        clean_ids = list(dict.fromkeys(str(x).strip() for x in (asset_ids or []) if str(x).strip()))
        if not clean_ids or len(clean_ids) > 2000:
            raise WorkspaceError(400, "Select between 1 and 2000 images to review.")
        if review_status not in ("approved", "rejected"):
            raise WorkspaceError(400, "Choose approved or rejected.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_review_media(member):
                raise WorkspaceError(403, "Your role cannot approve product images.")

            assets = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == member["workspace_id"],
                    MediaAssetModel.id.in_(clean_ids),
                )
                .all()
            )
            if len(assets) != len(clean_ids):
                raise WorkspaceError(404, "One or more selected images are not accessible in this workspace.")

            names_map = asset_names or {}
            imgbb_host = ImgBBImageHost() if (review_status == "approved" and config.imgbb_api_key) else None
            touched_products = set()

            for a in assets:
                a.review_status = review_status
                a.review_note = review_note.strip()[:500] or None
                a.approved_by = user.id if review_status == "approved" else None
                a.approved_at = _utc_now() if review_status == "approved" else None
                if names_map.get(a.id):
                    a.asset_name = str(names_map[a.id]).strip()[:180]
                if imgbb_host and a.storage_path and Path(a.storage_path).is_file():
                    if not (a.source_url or "").startswith("https://i.ibb.co/"):
                        a.source_url = imgbb_host.upload_image(a.storage_path, filename=Path(a.storage_path).name)
                if a.product_id:
                    touched_products.add(a.product_id)

            db.flush()
            self._recompute_listing_statuses(db, member["workspace_id"], list(touched_products))

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "product_images_approved" if review_status == "approved" else "product_images_rejected",
                "media_asset",
                None,
                {"count": len(assets), "review_note": review_note},
            )
            return {
                "updated": len(assets),
                "assets": [
                    {
                        "id": a.id,
                        "product_id": a.product_id,
                        "variant_id": a.variant_id,
                        "source_run_id": a.source_run_id,
                        "marketplace_key": a.marketplace_key,
                        "asset_name": a.asset_name,
                        "review_status": a.review_status,
                        "view_key": a.view_key,
                        "asset_url": self._asset_url(a),
                    }
                    for a in assets
                ],
            }

    def assign_media(
        self,
        user: UserRecord,
        asset_ids: List[str],
        product_id: str,
        variant_id: str,
        marketplace_key: str,
    ) -> Dict[str, Any]:
        clean_ids = list(dict.fromkeys(str(x).strip() for x in (asset_ids or []) if str(x).strip()))
        mk = (marketplace_key or "").strip().lower()
        if not clean_ids or len(clean_ids) > 100 or not product_id or not variant_id or not mk:
            raise WorkspaceError(400, "Choose approved images and a marketplace SKU.")

        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot attach media to listings.")
            if not self.can_access_marketplace(member, mk):
                raise WorkspaceError(403, "Your account is not assigned to this marketplace.")

            hit = (
                db.query(WorkspaceProductModel, WorkspaceVariantModel)
                .join(WorkspaceVariantModel, WorkspaceVariantModel.product_id == WorkspaceProductModel.id)
                .join(MarketplaceListingModel, MarketplaceListingModel.product_id == WorkspaceProductModel.id)
                .filter(
                    WorkspaceProductModel.id == product_id,
                    WorkspaceVariantModel.id == variant_id,
                    WorkspaceProductModel.workspace_id == member["workspace_id"],
                    MarketplaceListingModel.marketplace_key == mk,
                )
                .first()
            )
            if not hit:
                raise WorkspaceError(404, "The selected SKU is not available in this marketplace.")
            prod, var = hit

            assets = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.workspace_id == member["workspace_id"],
                    MediaAssetModel.id.in_(clean_ids),
                    MediaAssetModel.product_id.is_(None),
                    MediaAssetModel.review_status == "approved",
                )
                .all()
            )
            eligible = [a for a in assets if a.marketplace_key in (None, mk)]
            if len(eligible) != len(clean_ids):
                raise WorkspaceError(
                    409,
                    "Only approved, unassigned images for this marketplace can be attached.",
                )

            for a in eligible:
                a.product_id = prod.id
                a.variant_id = var.id
                a.source_run_id = prod.source_run_id
                a.marketplace_key = mk

            db.flush()
            self._recompute_listing_statuses(db, member["workspace_id"], [prod.id])

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "approved_images_attached",
                "product_variant",
                var.id,
                {"sku": var.sku, "marketplace_key": mk, "count": len(eligible)},
            )
            return {
                "attached": len(eligible),
                "assets": [self._asset_dict(a, prod, var) for a in eligible],
                "target": {
                    "product_id": prod.id,
                    "source_run_id": prod.source_run_id,
                    "product_key": prod.product_key,
                    "title": prod.title,
                    "variant_id": var.id,
                    "sku": var.sku,
                    "marketplace_key": mk,
                },
            }

    def get_media_file(self, user: UserRecord, asset_id: str) -> Tuple[bytes, str]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            row = (
                db.query(MediaAssetModel)
                .filter(
                    MediaAssetModel.id == asset_id,
                    MediaAssetModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not row or not row.storage_path:
                raise WorkspaceError(404, "Image file not found.")
            return self._read_bytes(row.storage_path), (row.mime_type or "image/png")

    # --- Marketplace Accounts, Team & Activity ---
    @staticmethod
    def _account_dict(row: MarketplaceAccountSetupModel) -> Dict[str, Any]:
        return {
            "id": row.id,
            "marketplace_key": row.marketplace_key,
            "account_name": row.account_name,
            "seller_identifier": row.seller_identifier,
            "auth_method": row.auth_method,
            "setup_status": row.setup_status,
            "connection_status": row.connection_status,
            "last_verified_at": _iso(row.last_verified_at),
            "last_error": row.last_error,
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
        }

    def list_marketplace_accounts(self, user: UserRecord) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            query = db.query(MarketplaceAccountSetupModel).filter(
                MarketplaceAccountSetupModel.workspace_id == member["workspace_id"]
            )
            if not self.has_full_marketplace_access(member):
                query = query.filter(
                    MarketplaceAccountSetupModel.marketplace_key.in_(member["marketplace_keys"] or [""])
                )
            rows = query.order_by(
                MarketplaceAccountSetupModel.marketplace_key.asc(),
                MarketplaceAccountSetupModel.account_name.asc(),
            ).all()
            return [self._account_dict(r) for r in rows]

    def upsert_marketplace_account(
        self,
        user: UserRecord,
        marketplace_key: str,
        account_name: str,
        seller_identifier: str = "",
    ) -> Dict[str, Any]:
        mk = (marketplace_key or "").strip().lower()
        name = (account_name or "").strip()[:120]
        if mk not in MARKETPLACE_KEYS:
            raise WorkspaceError(400, "Choose a supported marketplace.")
        if not name:
            raise WorkspaceError(400, "Enter a name for this seller account.")

        auth_method = (
            "amazon_sp_api_oauth"
            if mk == "amazon"
            else (
                "myntra_merchant_credentials"
                if mk == "myntra"
                else ("flipkart_seller_api" if mk == "flipkart" else "marketplace_specific_setup")
            )
        )
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot manage seller account setup.")
            if not self.can_access_marketplace(member, mk):
                raise WorkspaceError(403, "Your account is not assigned to this marketplace.")

            row = (
                db.query(MarketplaceAccountSetupModel)
                .filter(
                    MarketplaceAccountSetupModel.workspace_id == member["workspace_id"],
                    MarketplaceAccountSetupModel.marketplace_key == mk,
                    func.lower(MarketplaceAccountSetupModel.account_name) == name.lower(),
                )
                .first()
            )
            if row is None:
                row = MarketplaceAccountSetupModel(
                    workspace_id=member["workspace_id"],
                    marketplace_key=mk,
                    account_name=name,
                    seller_identifier=seller_identifier.strip()[:180] or None,
                    auth_method=auth_method,
                    setup_status="setup_required",
                    connection_status="Not connected",
                )
                db.add(row)
                db.flush()
            else:
                row.seller_identifier = seller_identifier.strip()[:180] or None
                row.auth_method = auth_method
                row.setup_status = "setup_required"
                row.connection_status = "Not connected"
                row.last_verified_at = None
                row.last_error = None
                db.flush()

            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_account_setup_added",
                "marketplace_account",
                row.id,
                {"marketplace_key": mk, "account_name": name, "setup_status": "setup_required"},
            )
            return {
                "account": self._account_dict(row),
                "message": "Account details saved. API authorization still needs to be completed and verified.",
            }

    def delete_marketplace_account(self, user: UserRecord, account_id: str) -> Dict[str, Any]:
        if not account_id:
            raise WorkspaceError(400, "Choose an account to remove.")
        with self._session_scope() as db:
            member = self._require_member(db, user)
            if not self.can_process_catalogs(member):
                raise WorkspaceError(403, "Your role cannot manage seller account setup.")
            row = (
                db.query(MarketplaceAccountSetupModel)
                .filter(
                    MarketplaceAccountSetupModel.id == account_id,
                    MarketplaceAccountSetupModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not row or not self.can_access_marketplace(member, row.marketplace_key):
                raise WorkspaceError(404, "Seller account setup record not found.")

            mk = row.marketplace_key
            db.delete(row)
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "marketplace_account_setup_removed",
                "marketplace_account",
                account_id,
                {"marketplace_key": mk},
            )
            return {"removed": True}

    def list_team(self, user: UserRecord) -> List[Dict[str, Any]]:
        with self._session_scope() as db:
            actor = self._require_member(db, user)
            if not self.can_manage_team(actor):
                raise WorkspaceError(403, "Only Admin / Owners can manage teammates.")
            rows = (
                db.query(WorkspaceMemberModel)
                .filter(WorkspaceMemberModel.workspace_id == actor["workspace_id"])
                .order_by(WorkspaceMemberModel.status.asc(), WorkspaceMemberModel.email.asc())
                .all()
            )
            return [
                {
                    "id": m.id,
                    "email": m.email,
                    "full_name": m.full_name,
                    "role": m.role,
                    "marketplace_keys": list(m.marketplace_keys or []),
                    "status": m.status,
                    "invited_by": m.invited_by,
                    "created_at": _iso(m.created_at),
                    "joined_at": _iso(m.joined_at),
                }
                for m in rows
            ]

    def invite_teammate(
        self,
        user: UserRecord,
        email: str,
        full_name: str,
        role: str,
        marketplace_keys: Any,
        base_url: str,
    ) -> Dict[str, Any]:
        clean_email = (email or "").strip().lower()[:254]
        clean_name = (full_name or "").strip()[:100]
        clean_keys = self.clean_marketplace_keys(marketplace_keys)
        if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", clean_email):
            raise WorkspaceError(400, "Enter a valid teammate email address.")
        if role not in TEAM_ROLES or role == "owner":
            raise WorkspaceError(403, "You cannot assign that role.")
        if role != "admin" and not clean_keys:
            raise WorkspaceError(400, "Assign at least one marketplace to this role.")

        with self._session_scope() as db:
            actor = self._require_member(db, user)
            if not self.can_manage_team(actor):
                raise WorkspaceError(403, "Only Admin / Owners can manage teammates.")
            existing = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.workspace_id == actor["workspace_id"],
                    func.lower(WorkspaceMemberModel.email) == clean_email,
                )
                .first()
            )
            if existing and existing.status == "active":
                raise WorkspaceError(409, "This email is already an active teammate.")
            if existing is None:
                row = WorkspaceMemberModel(
                    workspace_id=actor["workspace_id"],
                    email=clean_email,
                    full_name=clean_name,
                    role=role,
                    marketplace_keys=clean_keys,
                    status="pending",
                    invited_by=user.email,
                )
                db.add(row)
                db.flush()
            else:
                existing.user_id = None
                existing.full_name = clean_name
                existing.role = role
                existing.marketplace_keys = clean_keys
                existing.status = "pending"
                existing.invited_by = user.email
                db.flush()
                row = existing

            self._log_activity(
                db,
                actor["workspace_id"],
                user,
                "teammate_invited",
                "teammate",
                row.id,
                {"email": clean_email, "role": role, "marketplace_keys": clean_keys},
            )
            return {
                "member": {
                    "id": row.id,
                    "email": row.email,
                    "full_name": row.full_name,
                    "role": row.role,
                    "marketplace_keys": list(row.marketplace_keys or []),
                    "status": row.status,
                    "created_at": _iso(row.created_at),
                    "joined_at": _iso(row.joined_at),
                },
                "email_sent": False,
                "invite_url": f"{base_url.rstrip('/')}/login.html",
                "message": "Invitation created. Share the sign-in link with your teammate.",
            }

    def update_teammate(
        self, user: UserRecord, target_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        with self._session_scope() as db:
            actor = self._require_member(db, user)
            if not self.can_manage_team(actor):
                raise WorkspaceError(403, "Only Admin / Owners can manage teammates.")
            row = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.id == target_id,
                    WorkspaceMemberModel.workspace_id == actor["workspace_id"],
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Teammate not found.")
            if row.role == "owner":
                raise WorkspaceError(403, "The workspace Owner cannot be changed or deactivated.")

            role = str(payload.get("role") or row.role)
            if role not in TEAM_ROLES or role == "owner":
                raise WorkspaceError(403, "You cannot assign that role.")
            keys = (
                self.clean_marketplace_keys(payload["marketplace_keys"])
                if "marketplace_keys" in payload
                else list(row.marketplace_keys or [])
            )
            if role != "admin" and not keys:
                raise WorkspaceError(400, "Assign at least one marketplace to this role.")
            row.role = role
            row.marketplace_keys = keys
            if "full_name" in payload and payload["full_name"] is not None:
                row.full_name = str(payload["full_name"]).strip()[:100]
            db.flush()
            self._log_activity(
                db,
                actor["workspace_id"],
                user,
                "teammate_permissions_updated",
                "teammate",
                row.id,
                {"email": row.email, "role": role, "marketplace_keys": keys},
            )
            return {
                "id": row.id,
                "email": row.email,
                "full_name": row.full_name,
                "role": row.role,
                "marketplace_keys": list(row.marketplace_keys or []),
                "status": row.status,
                "created_at": _iso(row.created_at),
                "joined_at": _iso(row.joined_at),
            }

    def deactivate_teammate(self, user: UserRecord, target_id: str) -> Dict[str, Any]:
        with self._session_scope() as db:
            actor = self._require_member(db, user)
            if not self.can_manage_team(actor):
                raise WorkspaceError(403, "Only Admin / Owners can manage teammates.")
            row = (
                db.query(WorkspaceMemberModel)
                .filter(
                    WorkspaceMemberModel.id == target_id,
                    WorkspaceMemberModel.workspace_id == actor["workspace_id"],
                )
                .first()
            )
            if not row:
                raise WorkspaceError(404, "Teammate not found.")
            if row.role == "owner":
                raise WorkspaceError(403, "The workspace Owner cannot be changed or deactivated.")
            action = (
                "teammate_invite_cancelled" if row.status == "pending" else "teammate_deactivated"
            )
            row.status = "suspended"
            db.flush()
            self._log_activity(
                db,
                actor["workspace_id"],
                user,
                action,
                "teammate",
                row.id,
                {"email": row.email},
            )
            return {
                "id": row.id,
                "email": row.email,
                "full_name": row.full_name,
                "role": row.role,
                "marketplace_keys": list(row.marketplace_keys or []),
                "status": row.status,
                "created_at": _iso(row.created_at),
                "joined_at": _iso(row.joined_at),
            }

    def list_activity(self, user: UserRecord) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            full = self.can_manage_team(member)
            query = db.query(WorkspaceActivityModel).filter(
                WorkspaceActivityModel.workspace_id == member["workspace_id"]
            )
            if not full:
                query = query.filter(WorkspaceActivityModel.actor_user_id == user.id)
            rows = (
                query.order_by(WorkspaceActivityModel.created_at.desc())
                .limit(200 if full else 100)
                .all()
            )
            return {
                "activities": [
                    {
                        "id": r.id,
                        "actor_email": r.actor_email,
                        "actor_name": r.actor_name,
                        "action": r.action,
                        "entity_type": r.entity_type,
                        "entity_id": r.entity_id,
                        "details": dict(r.details or {}),
                        "created_at": _iso(r.created_at),
                    }
                    for r in rows
                ],
                "scope": "workspace" if full else "personal",
            }

    def record_download_activity(self, user: UserRecord, run_id: str) -> Dict[str, Any]:
        with self._session_scope() as db:
            member = self._require_member(db, user)
            run = (
                db.query(CatalogRunModel)
                .filter(
                    CatalogRunModel.id == run_id,
                    CatalogRunModel.workspace_id == member["workspace_id"],
                )
                .first()
            )
            if not run or not self._run_visible_to_member(member, run):
                raise WorkspaceError(404, "Catalog run not found.")
            self._log_activity(
                db,
                member["workspace_id"],
                user,
                "catalog_export_downloaded",
                "catalog_run",
                run.id,
                {"source_filename": run.source_filename, "marketplace_keys": run.marketplace_keys},
            )
            return {"ok": True}
