"""Router for variable templates, raw files, mapping profiles, Excel processing, and audit lineage."""

import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import uuid

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
import pandas as pd

from config import config
from workflow.database import DatabaseInterface
from workflow.engine import MappingEngine
from workflow.routers.dependencies import (
    file_digest_and_size,
    get_current_user,
    get_db_service,
    get_mapping_engine,
    get_mapping_suggester,
    get_optional_workspace_id,
    get_template_parser,
    raise_workspace_http_error,
    read_file_obj_with_limit,
    read_upload_with_limit,
)
from workflow.routers.schemas import (
    GeneratedSKUImageResponse,
    JobLogResponse,
    MappingProfileResponse,
    MappingSaveRequest,
    MarketplaceUploadResponse,
    ProcessedFileLineageResponse,
    ProcessedFileResponse,
    RawFileResponse,
    TemplateResponse,
)
from workflow.schemas import (
    MappingProfileRecord,
    MappingSpec,
    ProcessedFileRecord,
    RawFileRecord,
    TemplateRecord,
    UserRecord,
    WorkspaceError,
    validate_mapping_spec,
)
from workflow.suggester import MappingSuggester
from workflow.templates import TemplateParser

router = APIRouter(tags=["Templates & Matching"])


def _unique_path(directory: Path, user_id: int, filename: str, prefix: str = "") -> Tuple[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename or "file.xlsx").name
    token = uuid.uuid4().hex[:8]
    unique_name = f"{prefix}user_{user_id}_{token}_{safe_name}"
    return safe_name, directory / unique_name


def _to_template_response(record: TemplateRecord) -> TemplateResponse:
    return TemplateResponse(
        id=record.id,
        name=record.name,
        sheet_name=record.schema.sheet_name,
        header_row_index=record.schema.header_row_index,
        category_headers=list(record.schema.category_headers),
        target_columns=list(record.schema.target_columns),
        image_columns=list(record.schema.image_columns),
        file_path=record.schema.template_file_path,
        file_hash=record.file_hash,
        file_size_bytes=record.file_size_bytes,
        created_at=record.created_at,
    )


def _to_raw_file_response(record: RawFileRecord) -> RawFileResponse:
    return RawFileResponse(
        id=record.id,
        filename=record.filename,
        file_path=record.file_path,
        columns=list(record.columns),
        row_count=record.row_count,
        file_hash=record.file_hash,
        file_size_bytes=record.file_size_bytes,
        uploaded_at=record.uploaded_at,
    )


def _to_mapping_response(record: MappingProfileRecord) -> MappingProfileResponse:
    return MappingProfileResponse(
        id=record.id,
        template_id=record.template_id,
        name=record.name,
        version=record.version,
        is_active=record.is_active,
        spec=record.spec.to_json(),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_processed_file_response(record: ProcessedFileRecord) -> ProcessedFileResponse:
    return ProcessedFileResponse(
        id=record.id,
        raw_file_id=record.raw_file_id,
        template_id=record.template_id,
        mapping_profile_id=record.mapping_profile_id,
        filename=record.filename,
        output_path=record.output_path,
        row_count=record.row_count,
        file_hash=record.file_hash,
        file_size_bytes=record.file_size_bytes,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post(
    "/templates",
    response_model=TemplateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and register a variable Excel template",
)
def upload_template(
    template_file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    parser: TemplateParser = Depends(get_template_parser),
) -> TemplateResponse:
    raw_bytes = read_file_obj_with_limit(
        template_file.file, config.max_template_upload_mb, "Template file"
    )
    safe_name, dest_path = _unique_path(
        config.upload_dir / "templates", user.id, template_file.filename or "template.xlsx"
    )
    dest_path.write_bytes(raw_bytes)

    file_hash, file_size = file_digest_and_size(dest_path)

    try:
        schema = parser.parse(str(dest_path), header_row=header_row)
    except NotImplementedError as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid template file: {exc}") from exc

    tpl_name = (name or Path(safe_name).stem).strip()
    saved = db.save_template(
        user_id=user.id,
        name=tpl_name,
        schema=schema,
        file_hash=file_hash,
        file_size_bytes=file_size,
    )
    return _to_template_response(saved)


@router.get("/templates", response_model=List[TemplateResponse], summary="List user templates")
def list_templates(
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[TemplateResponse]:
    return [_to_template_response(t) for t in db.list_templates(user_id=user.id)]


@router.get("/templates/{template_id}", response_model=TemplateResponse, summary="Get template details")
def get_template(
    template_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> TemplateResponse:
    record = db.get_template(template_id=template_id, user_id=user.id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    return _to_template_response(record)


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Soft-delete a template")
def delete_template(
    template_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> None:
    deleted = db.delete_template(template_id=template_id, user_id=user.id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")


@router.get("/raw-files", response_model=List[RawFileResponse], summary="List uploaded raw Excel files")
def list_raw_files(
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[RawFileResponse]:
    return [_to_raw_file_response(r) for r in db.list_raw_files(user_id=user.id)]


@router.get("/raw-files/{raw_file_id}", response_model=RawFileResponse, summary="Get raw Excel file metadata")
def get_raw_file(
    raw_file_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> RawFileResponse:
    rec = db.get_raw_file(raw_file_id=raw_file_id, user_id=user.id)
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Raw file not found")
    return _to_raw_file_response(rec)


@router.post("/mappings/suggest", summary="Store sample raw file and generate an initial suggested mapping")
def suggest_mapping(
    template_id: int = Form(...),
    raw_file: UploadFile = File(...),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    suggester: MappingSuggester = Depends(get_mapping_suggester),
):
    tpl = db.get_template(template_id=template_id, user_id=user.id)
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    raw_bytes = read_file_obj_with_limit(
        raw_file.file, config.max_source_upload_mb, "Raw file"
    )
    safe_name, upload_path = _unique_path(
        config.upload_dir, user.id, raw_file.filename or "sample_raw.xlsx"
    )
    upload_path.write_bytes(raw_bytes)

    file_hash, file_size = file_digest_and_size(upload_path)
    try:
        raw_df = pd.read_excel(upload_path)
    except Exception as exc:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid raw Excel file: {exc}",
        ) from exc
    raw_columns = [str(c).strip() for c in raw_df.columns]
    raw_record = db.save_raw_file(
        user_id=user.id,
        filename=safe_name,
        file_path=str(upload_path),
        columns=raw_columns,
        row_count=len(raw_df),
        file_hash=file_hash,
        file_size_bytes=file_size,
    )

    try:
        spec = suggester.suggest(raw_df, tpl.schema)
        if not spec.template_id:
            spec.template_id = str(tpl.id)
    except NotImplementedError as exc:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "template_id": template_id,
        "raw_file_id": raw_record.id,
        "raw_columns": raw_columns,
        "suggested_spec": spec.to_json(),
    }


@router.post(
    "/mappings",
    response_model=MappingProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a customized 1-to-1 / UUID mapping profile",
)
def save_mapping(
    payload: MappingSaveRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MappingProfileResponse:
    try:
        spec = MappingSpec.from_json(payload.spec)
        tpl_id = int(spec.template_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    tpl = db.get_template(template_id=tpl_id, user_id=user.id)
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    try:
        validate_mapping_spec(spec, tpl.schema)
        saved = db.save_mapping_profile(user_id=user.id, spec=spec)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_mapping_response(saved)


@router.put(
    "/mappings/{profile_id}",
    response_model=MappingProfileResponse,
    summary="Save edits to an existing mapping profile as a new version row",
)
def update_mapping(
    profile_id: int,
    payload: MappingSaveRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MappingProfileResponse:
    existing = db.get_mapping_profile(profile_id=profile_id, user_id=user.id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mapping profile not found",
        )

    try:
        spec = MappingSpec.from_json(payload.spec)
        if spec.template_id and str(spec.template_id) != str(existing.template_id):
            raise ValueError(
                f"Mapping profile {profile_id} belongs to template {existing.template_id}, "
                f"not template {spec.template_id}."
            )
        spec.template_id = str(existing.template_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    tpl = db.get_template(template_id=existing.template_id, user_id=user.id)
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    try:
        validate_mapping_spec(spec, tpl.schema)
        updated = db.update_mapping_profile(
            profile_id=profile_id, user_id=user.id, spec=spec
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_mapping_response(updated)


@router.get("/mappings", response_model=List[MappingProfileResponse], summary="List saved mapping profiles")
def list_mappings(
    template_id: Optional[int] = None,
    active_only: bool = True,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[MappingProfileResponse]:
    profiles = db.list_mapping_profiles(
        user_id=user.id, template_id=template_id, active_only=active_only
    )
    return [_to_mapping_response(p) for p in profiles]


@router.get("/mappings/{profile_id}", response_model=MappingProfileResponse, summary="Get a mapping profile")
def get_mapping(
    profile_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MappingProfileResponse:
    profile = db.get_mapping_profile(profile_id=profile_id, user_id=user.id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping profile not found")
    return _to_mapping_response(profile)


@router.post("/process", summary="Upload raw Excel and run saved mapping profile")
def process_excel(
    raw_file: UploadFile = File(...),
    mapping_profile_id: int = Form(...),
    info: str = Form("{}"),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    engine: MappingEngine = Depends(get_mapping_engine),
) -> FileResponse:
    try:
        info_data = json.loads(info)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="info must be valid JSON") from exc
    if not isinstance(info_data, dict):
        raise HTTPException(status_code=422, detail="info must be a JSON object")

    profile = db.get_mapping_profile(profile_id=mapping_profile_id, user_id=user.id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping profile not found")

    tpl = db.get_template(template_id=profile.template_id, user_id=user.id)
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    raw_bytes = read_file_obj_with_limit(
        raw_file.file, config.max_source_upload_mb, "Raw file"
    )
    safe_name, upload_path = _unique_path(
        config.upload_dir, user.id, raw_file.filename or "raw.xlsx"
    )
    upload_path.write_bytes(raw_bytes)

    raw_hash, raw_size = file_digest_and_size(upload_path)
    try:
        raw_df = pd.read_excel(upload_path)
    except Exception as exc:
        upload_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid raw Excel file: {exc}",
        ) from exc
    raw_record = db.save_raw_file(
        user_id=user.id,
        filename=safe_name,
        file_path=str(upload_path),
        columns=[str(c).strip() for c in raw_df.columns],
        row_count=len(raw_df),
        file_hash=raw_hash,
        file_size_bytes=raw_size,
    )
    job = db.log_job(
        user_id=user.id,
        raw_file_id=raw_record.id,
        mapping_profile_id=profile.id,
        status="pending",
        message="Job started",
        job_type="excel_mapping",
    )

    out_filename, output_path = _unique_path(
        config.output_dir, user.id, safe_name, prefix="processed_"
    )

    try:
        engine.run(
            raw_path=str(upload_path),
            output_path=str(output_path),
            schema=tpl.schema,
            spec=profile.spec,
            info=info_data,
        )
    except NotImplementedError as exc:
        db.update_job_log(job_id=job.id, user_id=user.id, status="error", message=str(exc))
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc
    except ValueError as exc:
        db.update_job_log(job_id=job.id, user_id=user.id, status="error", message=str(exc))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        db.update_job_log(job_id=job.id, user_id=user.id, status="error", message=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error",
        ) from exc

    out_hash, out_size = file_digest_and_size(output_path)
    processed_record = db.save_processed_file(
        user_id=user.id,
        raw_file_id=raw_record.id,
        template_id=tpl.id,
        mapping_profile_id=profile.id,
        filename=f"processed_{out_filename}",
        output_path=str(output_path),
        row_count=len(raw_df),
        file_hash=out_hash,
        file_size_bytes=out_size,
    )
    db.update_job_log(
        job_id=job.id,
        user_id=user.id,
        status="success",
        message="Processing completed",
        processed_file_id=processed_record.id,
    )

    return FileResponse(
        str(output_path),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=processed_record.filename,
        headers={"X-Processed-File-Id": str(processed_record.id)},
    )


@router.get("/processed-files", response_model=List[ProcessedFileResponse], summary="List generated output files")
def list_processed_files(
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[ProcessedFileResponse]:
    return [_to_processed_file_response(f) for f in db.list_processed_files(user_id=user.id)]


@router.get("/processed-files/{file_id}/lineage", response_model=ProcessedFileLineageResponse, summary="Get full audit lineage for a processed file")
def get_processed_file_lineage(
    file_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> ProcessedFileLineageResponse:
    lineage = db.get_processed_file_lineage(file_id=file_id, user_id=user.id)
    if lineage is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Processed file not found")

    return ProcessedFileLineageResponse(
        processed_file=_to_processed_file_response(lineage.processed_file),
        job_logs=[
            JobLogResponse(
                id=j.id,
                raw_file_id=j.raw_file_id,
                mapping_profile_id=j.mapping_profile_id,
                processed_file_id=j.processed_file_id,
                job_type=j.job_type,
                status=j.status,
                message=j.message,
                created_at=j.created_at,
                completed_at=j.completed_at,
            )
            for j in lineage.job_logs
        ],
        generated_sku_images=[
            GeneratedSKUImageResponse(
                id=img.id,
                processed_file_id=img.processed_file_id,
                staged_batch_id=img.staged_batch_id,
                sku_id=img.sku_id,
                base_image_column=img.base_image_column,
                base_image_url=img.base_image_url,
                approved_angles=img.approved_angles,
                hosted_urls=img.hosted_urls,
                updated_template_path=img.updated_template_path,
                created_at=img.created_at,
            )
            for img in lineage.generated_sku_images
        ],
        marketplace_uploads=[
            MarketplaceUploadResponse(
                id=u.id,
                processed_file_id=u.processed_file_id,
                marketplace=u.marketplace,
                status=u.status,
                external_feed_id=u.external_feed_id,
                message=u.message,
                raw_response=u.raw_response,
                created_at=u.created_at,
                updated_at=u.updated_at,
            )
            for u in lineage.marketplace_uploads
        ],
    )


@router.get("/processed-files/{file_id}/download", summary="Download a stored final processed Excel file")
def download_processed_file(
    file_id: int,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> FileResponse:
    record = db.get_processed_file(file_id=file_id, user_id=user.id)
    if record is None or not Path(record.output_path).is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Processed file not found")

    return FileResponse(
        record.output_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=record.filename,
    )


# --- Catazo Workspace Catalog, Templates, Runs, Versions, Products & Reports (/api/*) ---


def _json_or_default(raw: Optional[str], default: Any) -> Any:
    if raw is None or not str(raw).strip():
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _inspect_uploaded_template(
    file_data: bytes,
    file_name: str,
    sheet_name: Optional[str],
    header_row: Optional[int],
    parser: TemplateParser,
) -> Tuple[str, int, List[str]]:
    tmp_dir = config.upload_dir / "_inspect"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{uuid.uuid4().hex}_{Path(file_name or 'tpl.xlsx').name}"
    try:
        tmp_path.write_bytes(file_data)
        suffix = tmp_path.suffix.lower()
        if suffix == ".csv":
            df = pd.read_csv(io.BytesIO(file_data), nrows=5, dtype=str)
            cols = [str(c).strip() for c in df.columns]
            return "CSV", max(1, int(header_row or 1)), cols
        parsed = parser.parse(
            str(tmp_path),
            sheet_name=sheet_name.strip() if sheet_name and sheet_name.strip() else None,
            header_row=(int(header_row) - 1) if header_row and int(header_row) > 0 else None,
        )
        return (
            parsed.sheet_name or "Sheet1",
            max(1, int(header_row or (parsed.header_row_index + 1))),
            list(parsed.target_columns or []),
        )
    except Exception:
        return (sheet_name or "Sheet1", max(1, int(header_row or 1)), [])
    finally:
        if tmp_path.is_file():
            try:
                tmp_path.unlink()
            except OSError:
                pass


@router.get("/api/templates", summary="List workspace marketplace templates")
def list_ws_templates(
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {"templates": db.list_workspace_templates(user, workspace_id=workspace_id)}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.post(
    "/api/templates",
    status_code=status.HTTP_201_CREATED,
    summary="Upload and register a marketplace Excel/CSV template in the workspace library",
)
async def upload_ws_template(
    file: Optional[UploadFile] = File(default=None),
    template_file: Optional[UploadFile] = File(default=None),
    marketplace_key: Optional[str] = Form(default=None),
    marketplace: Optional[str] = Form(default=None),
    category: str = Form("Apparel"),
    template_name: Optional[str] = Form(default=None),
    name: Optional[str] = Form(default=None),
    sheet_name: Optional[str] = Form(default=None),
    header_row: Optional[int] = Form(default=None),
    data_start_row: Optional[int] = Form(default=None),
    config_raw: Optional[str] = Form(default=None, alias="config"),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
    parser: TemplateParser = Depends(get_template_parser),
):
    upload = file or template_file
    if upload is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Template file is required."
        )
    data = await read_upload_with_limit(
        upload, config.max_template_upload_mb, "Template file"
    )

    detected_sheet, detected_header, detected_cols = _inspect_uploaded_template(
        data, upload.filename or "template.xlsx", sheet_name, header_row, parser
    )
    cfg_dict = _json_or_default(config_raw, {})
    if not isinstance(cfg_dict, dict):
        cfg_dict = {}
    if detected_cols and "headers" not in cfg_dict:
        cfg_dict["headers"] = detected_cols
    cfg_dict.setdefault(
        "data_start_row", max(detected_header + 1, int(data_start_row or (detected_header + 1)))
    )

    chosen_name = str(template_name or name or Path(upload.filename or "Template").stem).strip()
    chosen_mp = str(marketplace_key or marketplace or "custom").strip().lower()
    try:
        tpl = db.save_workspace_template(
            user=user,
            name=chosen_name,
            marketplace=chosen_mp,
            category=category,
            sheet_name=detected_sheet,
            header_row=detected_header,
            file_name=upload.filename or "template.xlsx",
            file_data=data,
            config_dict=cfg_dict,
            workspace_id=workspace_id,
        )
        return {"template": tpl}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/templates/{template_id}", summary="Download binary bytes of a workspace template")
def download_ws_template(
    template_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        fname, data = db.get_workspace_template_file(
            user=user, template_id=template_id, workspace_id=workspace_id
        )
        media = (
            "text/csv"
            if fname.lower().endswith(".csv")
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        return Response(
            content=data,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.put("/api/templates/{template_id}", summary="Update workspace template settings or column mappings")
def update_ws_template(
    template_id: str,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    cfg_patch = payload.get("config_patch") or payload.get("config")
    if isinstance(cfg_patch, str):
        cfg_patch = _json_or_default(cfg_patch, {})
    if cfg_patch is None:
        cfg_patch = {}
    if not isinstance(cfg_patch, dict):
        cfg_patch = {}
    if payload.get("data_start_row") is not None:
        cfg_patch["data_start_row"] = int(payload["data_start_row"])

    raw_hr = payload.get("header_row")
    parsed_hr = int(raw_hr) if raw_hr not in (None, "") else None
    try:
        tpl = db.update_workspace_template(
            user=user,
            template_id=template_id,
            config_dict=cfg_patch or None,
            name=payload.get("template_name") or payload.get("name"),
            category=payload.get("category"),
            sheet_name=payload.get("sheet_name"),
            header_row=parsed_hr,
            workspace_id=workspace_id,
        )
        return {"template": tpl}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.delete("/api/templates/{template_id}", summary="Delete a workspace template")
def delete_ws_template(
    template_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.delete_workspace_template(
            user=user, template_id=template_id, workspace_id=workspace_id
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/runs", summary="List workspace catalog runs or aggregate overview metrics")
def list_ws_runs(
    summary: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(50, ge=1, le=300),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.list_catalog_runs(
            user=user,
            summary_only=(summary == "1"),
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            workspace_id=workspace_id,
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.post("/api/runs", status_code=status.HTTP_201_CREATED, summary="Create a workspace catalog run")
async def create_ws_run(
    source_file: Optional[UploadFile] = File(default=None),
    file: Optional[UploadFile] = File(default=None),
    catalog_name: Optional[str] = Form(default=None),
    title: Optional[str] = Form(default=None),
    marketplace: Optional[str] = Form(default=None),
    marketplace_key: Optional[str] = Form(default=None),
    marketplace_keys: Optional[str] = Form(default=None),
    template_id: Optional[str] = Form(default=None),
    template_ids: Optional[str] = Form(default=None),
    source_headers: Optional[str] = Form(default=None),
    source_rows: Optional[int] = Form(default=0),
    source_sheet: Optional[str] = Form(default=""),
    source_filename: Optional[str] = Form(default=""),
    input_type: Optional[str] = Form(default="raw_catalog"),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    up = source_file or file
    normalized_input_type = (input_type or "raw_catalog").strip().lower()
    run_max_mb = (
        config.max_ready_catalog_upload_mb
        if normalized_input_type == "marketplace_ready"
        else config.max_source_upload_mb
    )
    file_bytes = (
        await read_upload_with_limit(
            up,
            run_max_mb,
            "Marketplace-ready workbook"
            if normalized_input_type == "marketplace_ready"
            else "Source file",
        )
        if up
        else None
    )
    fname = (up.filename if up and up.filename else source_filename) or ""

    mp_list = _json_or_default(marketplace_keys, [])
    if not isinstance(mp_list, list):
        mp_list = []
    chosen_mp = str(
        marketplace_key or marketplace or (mp_list[0] if mp_list else "myntra")
    ).strip().lower()

    tpl_list = _json_or_default(template_ids, [])
    if not isinstance(tpl_list, list):
        tpl_list = []
    chosen_tpl = template_id or (tpl_list[0] if tpl_list else None)
    headers_list = _json_or_default(source_headers, [])
    if not isinstance(headers_list, list):
        headers_list = []

    run_state = {
        "marketplace_keys": mp_list or [chosen_mp],
        "template_ids": tpl_list or ([chosen_tpl] if chosen_tpl else []),
        "source_headers": headers_list,
        "source_sheet": source_sheet or "",
        "input_type": input_type or "raw_catalog",
    }
    try:
        run = db.create_catalog_run(
            user=user,
            title=str(catalog_name or title or fname or "Catalog Run"),
            marketplace=chosen_mp,
            template_id=chosen_tpl,
            source_file_name=fname,
            source_row_count=int(source_rows or 0),
            summary={},
            state=run_state,
            source_file_bytes=file_bytes,
            workspace_id=workspace_id,
        )
        return {"run": run}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/runs/{run_id}", summary="Get single catalog run details")
def get_ws_run(
    run_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {"run": db.get_catalog_run(user=user, run_id=run_id, workspace_id=workspace_id)}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.put("/api/runs/{run_id}", summary="Update status, counts, or output manifest of a catalog run")
def update_ws_run(
    run_id: str,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {
            "run": db.update_catalog_run(
                user=user, run_id=run_id, payload=payload, workspace_id=workspace_id
            )
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/catalog-versions", summary="List workbook versions or download latest base64 workbook")
def list_or_download_catalog_versions(
    run_id: Optional[str] = Query(default=None),
    download: Optional[str] = Query(default=None),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        if download == "1":
            if not run_id:
                raise WorkspaceError(400, "run_id is required when download=1.")
            return db.get_latest_catalog_version_file(
                user=user, run_id=run_id, workspace_id=workspace_id
            )
        return {
            "versions": db.list_catalog_versions(
                user=user, run_id=run_id, workspace_id=workspace_id
            )
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.post(
    "/api/catalog-versions",
    status_code=status.HTTP_201_CREATED,
    summary="Save a new numbered workbook version for a catalog run",
)
async def create_catalog_version_endpoint(
    file: UploadFile = File(...),
    run_id: str = Form(...),
    marketplace: str = Form(""),
    template_id: Optional[str] = Form(default=None),
    source_rows: Optional[int] = Form(default=None),
    version_note: Optional[str] = Form(default=""),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    data = await read_upload_with_limit(
        file, config.max_source_upload_mb, "Catalog version file"
    )
    summary = {"version_note": version_note or "", "source_rows": source_rows or 0}
    try:
        ver = db.create_catalog_version(
            user=user,
            run_id=run_id,
            file_name=file.filename or "catalog.xlsx",
            file_data=data,
            marketplace=marketplace,
            template_id=template_id,
            summary=summary,
            workspace_id=workspace_id,
        )
        return {"version": ver}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/products", summary="List workspace products and SKU variants")
def list_ws_products(
    run_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {
            "products": db.list_workspace_products(
                user=user,
                run_id=run_id,
                status_filter=status_filter,
                search=q,
                workspace_id=workspace_id,
            )
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.post("/api/products/import", summary="Import/upsert normalized product rows into workspace")
def import_ws_products(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.import_workspace_products(
            user=user,
            rows=list(payload.get("rows") or []),
            run_id=payload.get("run_id"),
            template_ids=list(payload.get("template_ids") or []),
            workspace_id=workspace_id,
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/reports", summary="List archived workspace report packages")
def list_ws_reports(
    limit: int = Query(50, ge=1, le=200),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {
            "reports": db.list_report_exports(
                user=user, limit=limit, workspace_id=workspace_id
            )
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.post(
    "/api/reports",
    status_code=status.HTTP_201_CREATED,
    summary="Archive a generated export ZIP or report file in the workspace",
)
async def create_ws_report(
    file: UploadFile = File(...),
    catalog_run_id: Optional[str] = Form(default=None),
    run_id: Optional[str] = Form(default=None),
    kind: str = Form("export_zip"),
    marketplace: str = Form(""),
    title: str = Form(""),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    data = await read_upload_with_limit(
        file, config.max_source_upload_mb, "Catalog version file"
    )
    try:
        report = db.create_report_export(
            user=user,
            file_name=file.filename or "Catazo_Catalog.zip",
            file_data=data,
            mime_type=file.content_type or "application/zip",
            kind=kind,
            marketplace=marketplace,
            title=title or (file.filename or "Catalog Export"),
            run_id=catalog_run_id or run_id,
            workspace_id=workspace_id,
        )
        return {"report": report}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/reports/{report_id}", summary="Get archived report metadata and download URL")
def get_ws_report(
    report_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        rep = db.get_report_export(user=user, report_id=report_id, workspace_id=workspace_id)
        meta = {k: v for k, v in rep.items() if k != "file_data"}
        return {
            "report": meta,
            "url": f"/api/reports/{report_id}/download",
            "file_name": meta["file_name"],
            "expires_in_seconds": 120,
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.get("/api/reports/{report_id}/download", summary="Download archived report bytes")
def download_ws_report(
    report_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        rep = db.get_report_export(user=user, report_id=report_id, workspace_id=workspace_id)
        return Response(
            content=rep["file_data"],
            media_type=rep.get("mime_type") or "application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{rep["file_name"]}"',
            },
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@router.delete("/api/reports/{report_id}", summary="Delete an archived report export")
def delete_ws_report(
    report_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return db.delete_report_export(
            user=user, report_id=report_id, workspace_id=workspace_id
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)
