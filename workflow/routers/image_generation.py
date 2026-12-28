"""Router for two-stage SKU image inspection, AI generation, approval, and direct processed-file updates."""

import hashlib
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse

from config import config
from workflow.database import DatabaseInterface
from workflow.image_pipeline import SKUImageGenerationService
from workflow.routers.dependencies import (
    get_current_user,
    get_db_service,
    get_image_service,
)
from workflow.routers.schemas import (
    ApproveSKUImagesRequest,
    ApproveSKUImagesResponse,
    GenerateSKUImagesRequest,
    SKUImageOptionResponse,
    StagedSKUImagesResponse,
)
from workflow.schemas import ProcessedFileRecord, UserRecord

router = APIRouter(prefix="/images", tags=["Image Generation"])


def _file_digest_and_size(path: Path) -> Tuple[str, int]:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest(), path.stat().st_size


def _resolve_processed_file(
    user_id: int,
    db: DatabaseInterface,
    processed_file_id: Optional[int],
    processed_file_path: Optional[str],
) -> Tuple[Optional[ProcessedFileRecord], str]:
    if processed_file_id is not None:
        proc_rec = db.get_processed_file(file_id=processed_file_id, user_id=user_id)
        if proc_rec is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Processed file {processed_file_id} not found",
            )
        return proc_rec, proc_rec.output_path

    if processed_file_path and processed_file_path.strip():
        candidate = Path(processed_file_path.strip()).resolve()
        allowed_root = config.output_dir.resolve()
        if not candidate.is_relative_to(allowed_root):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="processed_file_path must reside inside the configured output directory.",
            )
        return None, str(candidate)

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Provide either processed_file_id or processed_file_path.",
    )


@router.get(
    "/sku/{sku_id}",
    response_model=List[SKUImageOptionResponse],
    summary="Inspect image URLs present in the final processed file for a given SKU",
)
def list_sku_images(
    sku_id: str,
    processed_file_id: Optional[int] = Query(None),
    processed_file_path: Optional[str] = Query(None),
    sku_column: Optional[str] = Query(None),
    sheet_name: Optional[str] = Query(None),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    service: SKUImageGenerationService = Depends(get_image_service),
) -> List[SKUImageOptionResponse]:
    _, target_path = _resolve_processed_file(
        user_id=user.id,
        db=db,
        processed_file_id=processed_file_id,
        processed_file_path=processed_file_path,
    )
    try:
        options = service.list_images_for_sku(
            processed_file=target_path,
            sku_id=sku_id,
            sku_column=sku_column,
            sheet_name=sheet_name,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return [
        SKUImageOptionResponse(index=o.index, column_name=o.column_name, url=o.url)
        for o in options
    ]


@router.post(
    "/generate",
    response_model=StagedSKUImagesResponse,
    summary="Generate staged angle images from a processed file (persisted in DB awaiting approval)",
)
def generate_sku_angles(
    payload: GenerateSKUImagesRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    service: SKUImageGenerationService = Depends(get_image_service),
) -> StagedSKUImagesResponse:
    proc_rec, target_path = _resolve_processed_file(
        user_id=user.id,
        db=db,
        processed_file_id=payload.processed_file_id,
        processed_file_path=payload.processed_file_path,
    )
    preview_dir = config.output_dir / "previews" / f"user_{user.id}"

    try:
        staged = service.generate_for_sku(
            processed_file=target_path,
            sku_id=payload.sku_id,
            base_image=payload.base_image,
            angles=payload.angles,
            sku_column=payload.sku_column,
            image_columns=payload.image_columns,
            product_context=payload.product_context,
            context_column=payload.context_column,
            aspect_ratio=payload.aspect_ratio,
            preview_dir=preview_dir,
            processed_file_id=proc_rec.id if proc_rec else None,
            sheet_name=payload.sheet_name,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Image generation failed: {exc}",
        ) from exc

    persisted_batch = db.create_staged_image_batch(user_id=user.id, staged=staged)

    preview_urls = {
        angle: f"/images/batches/{persisted_batch.batch_id}/previews/{quote(angle, safe='')}"
        for angle in persisted_batch.requested_angles
    }
    return StagedSKUImagesResponse(
        batch_id=persisted_batch.batch_id,
        sku_id=persisted_batch.sku_id,
        processed_file_id=persisted_batch.processed_file_id,
        base_image_column=persisted_batch.base_image_column,
        base_image_url=persisted_batch.base_image_url,
        requested_angles=persisted_batch.requested_angles,
        preview_urls=preview_urls,
        status=persisted_batch.status,
        approved=persisted_batch.approved,
    )


@router.get(
    "/batches/{batch_id}/previews/{angle}",
    summary="Fetch a staged preview image owned by the user before approval",
)
def get_staged_preview(
    batch_id: str,
    angle: str,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> FileResponse:
    batch = db.get_staged_image_batch(batch_id=batch_id, user_id=user.id)
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Staged batch '{batch_id}' not found.",
        )

    preview_path = batch.preview_paths.get(angle)
    if not preview_path or not Path(preview_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Preview image for angle '{angle}' not found.",
        )
    return FileResponse(preview_path, media_type="image/png")


@router.post(
    "/approve",
    response_model=ApproveSKUImagesResponse,
    summary="Host ONLY approved angles, update the final processed file directly, and record provenance",
)
def approve_and_publish_sku_images(
    payload: ApproveSKUImagesRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
    service: SKUImageGenerationService = Depends(get_image_service),
) -> ApproveSKUImagesResponse:
    db_batch = db.get_staged_image_batch(batch_id=payload.batch_id, user_id=user.id)
    if db_batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Staged batch '{payload.batch_id}' not found.",
        )

    # Reuse in-memory PIL objects when available on the same worker, otherwise reload via preview_paths.
    try:
        mem_batch = service.get_staged_batch(payload.batch_id)
        db_batch.images = mem_batch.images
    except ValueError:
        pass

    proc_rec = (
        db.get_processed_file(file_id=db_batch.processed_file_id, user_id=user.id)
        if db_batch.processed_file_id is not None
        else None
    )

    try:
        result = service.approve_and_publish(
            staged=db_batch,
            approved_angles=payload.approved_angles,
            angle_column_mapping=payload.angle_column_mapping,
            sku_column=payload.sku_column,
            sheet_name=payload.sheet_name,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Image publishing failed: {exc}",
        ) from exc

    db.update_staged_image_batch_status(
        batch_id=db_batch.batch_id,
        user_id=user.id,
        status=db_batch.status,
        approved_angles=result.approved_angles,
    )

    if result.generated_urls:
        db.save_generated_sku_images(
            user_id=user.id,
            result=result,
            raw_file_id=proc_rec.raw_file_id if proc_rec else None,
        )
        if proc_rec is not None and result.updated_template_path:
            out_path = Path(result.updated_template_path)
            if out_path.is_file():
                new_hash, new_size = _file_digest_and_size(out_path)
                db.update_processed_file_metadata(
                    file_id=proc_rec.id,
                    user_id=user.id,
                    file_hash=new_hash,
                    file_size_bytes=new_size,
                )
            db.log_job(
                user_id=user.id,
                raw_file_id=proc_rec.raw_file_id,
                mapping_profile_id=proc_rec.mapping_profile_id,
                processed_file_id=proc_rec.id,
                status="success",
                job_type="ai_image_enrichment",
                message=f"Added {len(result.approved_angles)} approved AI angle(s) for SKU {result.sku_id}",
            )

    return ApproveSKUImagesResponse(
        sku_id=result.sku_id,
        processed_file_id=result.processed_file_id,
        staged_batch_id=result.staged_batch_id,
        base_image_column=result.base_image_column,
        base_image_url=result.base_image_url,
        approved_angles=result.approved_angles,
        generated_urls=result.generated_urls,
        updated_template_path=result.updated_template_path,
    )
