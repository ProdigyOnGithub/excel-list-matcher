"""Router for variable templates, raw files, mapping profiles, Excel processing, and audit lineage."""

import hashlib
import json
from pathlib import Path
import shutil
from typing import List, Optional, Tuple
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
import pandas as pd

from config import config
from workflow.database import DatabaseInterface
from workflow.engine import MappingEngine
from workflow.routers.dependencies import (
    get_current_user,
    get_db_service,
    get_mapping_engine,
    get_mapping_suggester,
    get_template_parser,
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
    validate_mapping_spec,
)
from workflow.suggester import MappingSuggester
from workflow.templates import TemplateParser

router = APIRouter(tags=["Templates & Matching"])


def _file_digest_and_size(path: Path) -> Tuple[str, int]:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest(), path.stat().st_size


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
    safe_name, dest_path = _unique_path(
        config.upload_dir / "templates", user.id, template_file.filename or "template.xlsx"
    )

    with open(dest_path, "wb") as buffer:
        shutil.copyfileobj(template_file.file, buffer)

    file_hash, file_size = _file_digest_and_size(dest_path)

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

    safe_name, upload_path = _unique_path(
        config.upload_dir, user.id, raw_file.filename or "sample_raw.xlsx"
    )
    with open(upload_path, "wb") as buffer:
        shutil.copyfileobj(raw_file.file, buffer)

    file_hash, file_size = _file_digest_and_size(upload_path)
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

    safe_name, upload_path = _unique_path(
        config.upload_dir, user.id, raw_file.filename or "raw.xlsx"
    )
    with open(upload_path, "wb") as buffer:
        shutil.copyfileobj(raw_file.file, buffer)

    raw_hash, raw_size = _file_digest_and_size(upload_path)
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

    out_hash, out_size = _file_digest_and_size(output_path)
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
