"""Router for two-stage SKU image inspection, AI generation, Workspace Media Studio, and image proxy."""

import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse

from config import config
from workflow.database import DatabaseInterface
from workflow.image_pipeline import SKUImageGenerationService
from workflow.image_pipeline.pipeline import download_public_https_image
from workflow.routers.dependencies import (
    file_digest_and_size,
    get_current_user,
    get_db_service,
    get_image_service,
    get_optional_workspace_id,
    raise_workspace_http_error,
    read_upload_with_limit,
)
from workflow.routers.schemas import (
    ApproveSKUImagesRequest,
    ApproveSKUImagesResponse,
    GenerateSKUImagesRequest,
    SKUImageOptionResponse,
    StagedSKUImagesResponse,
)
from workflow.schemas import ProcessedFileRecord, UserRecord, WorkspaceError

router = APIRouter(tags=["Image Generation & Media Studio"])
images_router = APIRouter(prefix="/images")
studio_router = APIRouter(prefix="/api")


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


@images_router.get(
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


@images_router.post(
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


@images_router.get(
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


@images_router.post(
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
                new_hash, new_size = file_digest_and_size(out_path)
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


# --- Workspace Media Studio & Image Proxy (/api/media*, /api/image-proxy) ---


@studio_router.get("/media", summary="List Media Studio assets or return aggregated media summary")
def list_or_summarize_media(
    summary: Optional[str] = Query(default=None),
    product_id: Optional[str] = Query(default=None),
    run_id: Optional[str] = Query(default=None),
    unassigned: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(120, ge=1, le=400),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        if summary == "1":
            return db.get_media_summary(
                user, date_from=date_from, date_to=date_to, workspace_id=workspace_id
            )
        assets = db.list_media_assets(
            user=user,
            product_id=product_id,
            run_id=run_id,
            unassigned=(unassigned == "1"),
            status_filter=status_filter,
            limit=limit,
            workspace_id=workspace_id,
        )
        return {"assets": assets}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.get("/media/lookup", summary="Search SKU listings inside workspace for Media Studio")
def lookup_media_sku(
    q: str = Query(""),
    marketplace_key: Optional[str] = Query(default=None),
    run_id: Optional[str] = Query(default=None),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        return {
            "matches": db.lookup_media_targets(
                user=user,
                query=q,
                marketplace_key=marketplace_key,
                run_id=run_id,
                workspace_id=workspace_id,
            )
        }
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.post(
    "/media/pull",
    status_code=status.HTTP_201_CREATED,
    summary="Pull a SKU's stored or provided public image URL into workspace Media Studio storage",
)
def pull_media_from_url(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    explicit_url = str(payload.get("url") or "").strip()
    try:
        target = db.resolve_media_pull_target(
            user=user,
            product_id=payload.get("product_id"),
            variant_id=payload.get("variant_id"),
            marketplace_key=payload.get("marketplace_key"),
            explicit_url=explicit_url,
            workspace_id=workspace_id,
        )
        existing = target.get("existing_asset")
        if existing is not None:
            return {"asset": existing, "assets": [existing], "reused": True}

        url = target["source_url"]
        max_bytes = max(1, int(config.max_media_upload_mb)) * 1024 * 1024
        data, content_type, ext = download_public_https_image(url, max_bytes=max_bytes)
        sku = str(payload.get("sku") or target.get("sku") or "").strip()
        role = str(payload.get("view_key") or payload.get("role") or "main").strip()
        asset = db.create_media_asset(
            user=user,
            file_name=f"{sku or 'pulled'}_{role}{ext}",
            mime_type=content_type,
            image_data=data,
            sku=sku,
            product_id=target.get("product_id") or payload.get("product_id"),
            variant_id=target.get("variant_id") or payload.get("variant_id"),
            role=role,
            source="url_pull",
            source_url=url,
            status="approved",
            workspace_id=workspace_id,
        )
        return {"asset": asset, "assets": [asset], "reused": False}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.post(
    "/media/upload",
    status_code=status.HTTP_201_CREATED,
    summary="Upload one or more source images to Media Studio",
)
async def upload_media_assets(
    files: Optional[List[UploadFile]] = File(default=None),
    file: Optional[UploadFile] = File(default=None),
    product_id: Optional[str] = Form(default=None),
    variant_id: Optional[str] = Form(default=None),
    sku: Optional[str] = Form(default=""),
    role: Optional[str] = Form(default="main"),
    view_key: Optional[str] = Form(default=None),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    uploads = list(files or [])
    if file is not None:
        uploads.append(file)
    if not uploads:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Upload at least one image file.",
        )

    max_count = max(1, int(config.max_media_upload_count))
    if len(uploads) > max_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can upload up to {max_count} images at a time.",
        )

    created = []
    chosen_role = str(view_key or role or "main").strip()
    try:
        for up in uploads:
            raw = await read_upload_with_limit(
                up,
                config.max_media_upload_mb,
                up.filename or "Image",
            )
            asset = db.create_media_asset(
                user=user,
                file_name=up.filename or "upload.jpg",
                mime_type=up.content_type or "image/jpeg",
                image_data=raw,
                sku=str(sku or ""),
                product_id=product_id,
                variant_id=variant_id,
                role=chosen_role,
                source="upload",
                status="approved",
                workspace_id=workspace_id,
            )
            created.append(asset)
        return {"assets": created, "asset": created[0] if created else None}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.post(
    "/media/generate",
    status_code=status.HTTP_201_CREATED,
    summary="Generate an AI camera-angle draft from a Media Studio asset",
)
def generate_media_studio_angle(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
    service: SKUImageGenerationService = Depends(get_image_service),
):
    asset_id = str(payload.get("asset_id") or "").strip()
    view_key = str(payload.get("view_key") or payload.get("angle") or "side").strip()
    if not asset_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="asset_id is required.")

    try:
        src = db.get_media_asset(user=user, asset_id=asset_id, workspace_id=workspace_id)
        pil_img = service.pipeline.generator.generate_angle(
            source_image=src["image_data"],
            angle=view_key,
            product_context=payload.get("product_context"),
            aspect_ratio=payload.get("aspect_ratio"),
        )
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        created = db.create_media_asset(
            user=user,
            file_name=f"{src.get('sku') or 'ai'}_{view_key}.png",
            mime_type="image/png",
            image_data=buf.getvalue(),
            sku=str(src.get("sku") or payload.get("sku") or ""),
            product_id=src.get("product_id") or payload.get("product_id"),
            variant_id=src.get("variant_id") or payload.get("variant_id"),
            role=view_key,
            source="ai_generated",
            source_url=src.get("asset_url") or "",
            status="pending_review",
            workspace_id=workspace_id,
        )
        return {"asset": created}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI image generation failed: {exc}",
        ) from exc


@studio_router.post("/media/review", summary="Approve or reject Media Studio assets")
def review_media_studio_assets(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        updated = db.review_media_assets(
            user=user,
            asset_ids=list(payload.get("asset_ids") or []),
            review_status=str(payload.get("review_status") or "approved"),
            workspace_id=workspace_id,
        )
        return {"updated": len(updated), "assets": updated}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.post("/media/assign", summary="Attach approved Media Studio assets to a SKU product")
def assign_media_studio_assets(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        attached = db.assign_media_assets(
            user=user,
            asset_ids=list(payload.get("asset_ids") or []),
            product_id=str(payload.get("product_id") or payload.get("variant_id") or ""),
            variant_id=payload.get("variant_id"),
            marketplace_key=payload.get("marketplace_key"),
            workspace_id=workspace_id,
        )
        return {"attached": len(attached), "assets": attached}
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.get("/media/files/{asset_id}", summary="Serve Media Studio asset bytes for workspace member")
def get_media_studio_file(
    asset_id: str,
    user: UserRecord = Depends(get_current_user),
    workspace_id: Optional[str] = Depends(get_optional_workspace_id),
    db: DatabaseInterface = Depends(get_db_service),
):
    try:
        asset = db.get_media_asset(user=user, asset_id=asset_id, workspace_id=workspace_id)
        return Response(
            content=asset["image_data"],
            media_type=asset.get("mime_type") or "image/jpeg",
            headers={"Cache-Control": "private, max-age=300"},
        )
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


@studio_router.get("/image-proxy", summary="Safely proxy a public HTTPS image URL for browser ZIP export")
def proxy_public_image(
    url: str = Query(...),
    _: UserRecord = Depends(get_current_user),
):
    try:
        data, content_type, _ = download_public_https_image(url)
        return Response(content=data, media_type=content_type)
    except WorkspaceError as exc:
        raise_workspace_http_error(exc)


router.include_router(images_router)
router.include_router(studio_router)
