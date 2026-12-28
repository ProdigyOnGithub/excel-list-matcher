"""FastAPI compatibility router powering all Catazo frontend `/api/*` endpoints."""

import json
from typing import Any, Dict, List, Optional
import urllib.request

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse

from workflow.routers.dependencies import (
    get_current_user,
    get_workspace_service,
)
from workflow.schemas import UserRecord
from workflow.workspace_service import (
    WorkspaceError,
    WorkspaceService,
    is_blocked_external_url,
)

router = APIRouter(prefix="/api", tags=["Workspace UI"])


def _json_list(raw: Any, default: Optional[List[Any]] = None) -> List[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return list(default or [])


def _raise(exc: WorkspaceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


# --- Account & Bootstrap ---
@router.post("/account/bootstrap")
def account_bootstrap(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.bootstrap_workspace(user)
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/account/me")
def account_me(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.get_account_me(user)
    except WorkspaceError as exc:
        raise _raise(exc) from exc


# --- Marketplace Templates ---
@router.get("/templates")
def list_workspace_templates(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"templates": ws.list_templates(user)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/templates", status_code=status.HTTP_201_CREATED)
async def upload_workspace_template(
    file: UploadFile = File(...),
    marketplace_key: str = Form(""),
    marketplace_label: str = Form(""),
    category: str = Form("General"),
    template_name: str = Form(""),
    header_row: int = Form(1),
    data_start_row: int = Form(2),
    sheet_name: Optional[str] = Form(None),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    content = await file.read()
    try:
        tpl = ws.create_template(
            user=user,
            filename=file.filename or "template.xlsx",
            content=content,
            marketplace_key=marketplace_key,
            marketplace_label=marketplace_label,
            category=category,
            template_name=template_name,
            header_row=header_row,
            data_start_row=data_start_row,
            sheet_name=sheet_name,
        )
        return {"template": tpl}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/templates/{template_id}")
def download_workspace_template(
    template_id: str,
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        data, content_type, file_name = ws.download_template(user, template_id)
    except WorkspaceError as exc:
        raise _raise(exc) from exc
    safe_name = file_name.replace('"', "_").replace("\r", "_").replace("\n", "_")
    return Response(
        content=data,
        media_type=content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.put("/templates/{template_id}")
def update_workspace_template(
    template_id: str,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"template": ws.update_template(user, template_id, payload)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.delete("/templates/{template_id}")
def delete_workspace_template(
    template_id: str,
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.delete_template(user, template_id)
    except WorkspaceError as exc:
        raise _raise(exc) from exc


# --- Catalog Runs & Versions ---
@router.get("/runs")
def list_or_summarize_runs(
    summary: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        if summary == "1":
            return ws.get_runs_summary(user, date_from=date_from, date_to=date_to)
        return {"runs": ws.list_runs(user)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/runs", status_code=status.HTTP_201_CREATED)
async def create_catalog_run(
    source_file: UploadFile = File(...),
    catalog_name: str = Form(""),
    input_type: str = Form("raw_catalog"),
    source_headers: str = Form("[]"),
    marketplace_keys: str = Form("[]"),
    template_ids: str = Form("[]"),
    source_rows: int = Form(0),
    source_sheet: str = Form(""),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    content = await source_file.read()
    try:
        run = ws.create_run(
            user=user,
            filename=source_file.filename or "catalog.xlsx",
            content=content,
            catalog_name=catalog_name,
            input_type=input_type,
            source_headers=_json_list(source_headers),
            marketplace_keys=_json_list(marketplace_keys),
            template_ids=_json_list(template_ids),
            source_rows=source_rows,
            source_sheet=source_sheet,
        )
        return {"run": run}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/runs/{run_id}")
def get_catalog_run(
    run_id: str,
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"run": ws.get_run(user, run_id)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.put("/runs/{run_id}")
def update_catalog_run(
    run_id: str,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"run": ws.update_run(user, run_id, payload)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/catalog-versions")
def list_or_download_catalog_versions(
    run_id: str = Query(""),
    download: Optional[str] = Query(None),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.get_catalog_versions(user, run_id=run_id, download=(download == "1"))
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/catalog-versions", status_code=status.HTTP_201_CREATED)
async def upload_catalog_version(
    run_id: str = Form(""),
    file: UploadFile = File(...),
    source_rows: int = Form(0),
    version_note: str = Form("Catalog product update"),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    content = await file.read()
    try:
        ver = ws.add_catalog_version(
            user=user,
            run_id=run_id,
            filename=file.filename or "catalog-update.xlsx",
            content=content,
            content_type=file.content_type or "",
            source_rows=source_rows,
            version_note=version_note,
        )
        return {"version": ver}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


# --- Products & Listings ---
@router.get("/products")
def list_workspace_products(
    run_id: str = Query(""),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"products": ws.list_products(user, run_id=run_id)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/products/import", status_code=status.HTTP_201_CREATED)
def import_workspace_products(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    run_id = str(payload.get("run_id") or "")
    rows = _json_list(payload.get("rows"))
    template_ids = _json_list(payload.get("template_ids"))
    try:
        return ws.import_products(
            user=user,
            run_id=run_id,
            rows_raw=rows,
            template_ids=[str(x) for x in template_ids],
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


# --- Media Studio (backed by NanoBananaAngleGenerator & ImgBB) ---
@router.get("/media")
def list_or_summarize_media(
    summary: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    run_id: str = Query(""),
    product_id: str = Query(""),
    unassigned: Optional[str] = Query(None),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        if summary == "1":
            return ws.get_media_summary(user, date_from=date_from, date_to=date_to)
        return {
            "assets": ws.list_media(
                user,
                run_id=run_id,
                product_id=product_id,
                unassigned=(unassigned == "1"),
            )
        }
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/media/lookup")
def lookup_media_skus(
    q: str = Query(""),
    marketplace_key: str = Query(""),
    run_id: str = Query(""),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {
            "matches": ws.lookup_media(
                user, q=q, marketplace_key=marketplace_key, run_id=run_id
            )
        }
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/media/pull")
def pull_media_from_listing(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        res = ws.pull_media(
            user=user,
            product_id=str(payload.get("product_id") or ""),
            variant_id=str(payload.get("variant_id") or ""),
            marketplace_key=str(payload.get("marketplace_key") or ""),
        )
        code = status.HTTP_200_OK if res.get("reused") else status.HTTP_201_CREATED
        return JSONResponse(status_code=code, content=res)
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/media/upload", status_code=status.HTTP_201_CREATED)
async def upload_media_assets(
    request: Request,
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    form = await request.form()
    files_data = []
    for key in ("files", "file"):
        for item in form.getlist(key):
            if hasattr(item, "read"):
                raw = await item.read()
                files_data.append(
                    (
                        getattr(item, "filename", "image.png") or "image.png",
                        getattr(item, "content_type", "image/png") or "image/png",
                        raw,
                    )
                )
    try:
        return ws.upload_media(
            user=user,
            files_data=files_data,
            product_id=str(form.get("product_id") or ""),
            variant_id=str(form.get("variant_id") or ""),
            marketplace_key=str(form.get("marketplace_key") or ""),
            asset_name=str(form.get("asset_name") or ""),
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/media/generate", status_code=status.HTTP_201_CREATED)
def generate_media_angle(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.generate_media_view(
            user=user,
            asset_id=str(payload.get("asset_id") or ""),
            view_key=str(payload.get("view_key") or ""),
            custom_prompt=str(payload.get("prompt") or ""),
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/media/review")
def review_media_assets(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.review_media(
            user=user,
            asset_ids=_json_list(payload.get("asset_ids")),
            review_status=str(payload.get("review_status") or ""),
            review_note=str(payload.get("review_note") or ""),
            asset_names=payload.get("asset_names")
            if isinstance(payload.get("asset_names"), dict)
            else None,
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/media/assign")
def assign_media_assets(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.assign_media(
            user=user,
            asset_ids=_json_list(payload.get("asset_ids")),
            product_id=str(payload.get("product_id") or ""),
            variant_id=str(payload.get("variant_id") or ""),
            marketplace_key=str(payload.get("marketplace_key") or ""),
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/media/files/{asset_id}")
def serve_media_file(
    asset_id: str,
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        data, mime = ws.get_media_file(user, asset_id)
    except WorkspaceError as exc:
        raise _raise(exc) from exc
    return Response(
        content=data,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/image-proxy")
def image_proxy(
    url: str = Query(""),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    ws.get_account_me(user)
    if not url or len(url) > 2048:
        raise HTTPException(status_code=400, detail="A valid image URL is required.")
    blocked, reason = is_blocked_external_url(url)
    if blocked:
        raise HTTPException(status_code=400, detail=reason)

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            if getattr(resp, "status", 200) >= 300:
                raise HTTPException(status_code=422, detail=f"The image host returned HTTP {resp.status}.")
            ctype = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if not ctype.startswith("image/"):
                raise HTTPException(status_code=415, detail="The supplied URL did not return an image.")
            data = resp.read()
            if not data or len(data) > 8 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Image is empty or larger than 8 MB.")
            return Response(
                content=data,
                media_type=ctype,
                headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not retrieve this image: {exc}") from exc


# --- Marketplace Accounts Setup ---
@router.get("/marketplace-accounts")
def list_marketplace_accounts(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"accounts": ws.list_marketplace_accounts(user)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/marketplace-accounts", status_code=status.HTTP_201_CREATED)
def upsert_marketplace_account(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.upsert_marketplace_account(
            user=user,
            marketplace_key=str(payload.get("marketplace_key") or ""),
            account_name=str(payload.get("account_name") or ""),
            seller_identifier=str(payload.get("seller_identifier") or ""),
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.delete("/marketplace-accounts")
def delete_marketplace_account(
    id: Optional[str] = Query(None),
    payload: Optional[Dict[str, Any]] = Body(default=None),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    account_id = id or (payload or {}).get("id") or ""
    try:
        return ws.delete_marketplace_account(user, str(account_id))
    except WorkspaceError as exc:
        raise _raise(exc) from exc


# --- Team & Activity ---
@router.get("/team")
def list_team_members(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return {"members": ws.list_team(user)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/team", status_code=status.HTTP_201_CREATED)
def invite_team_member(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.invite_teammate(
            user=user,
            email=str(payload.get("email") or ""),
            full_name=str(payload.get("full_name") or ""),
            role=str(payload.get("role") or "marketplace_manager"),
            marketplace_keys=payload.get("marketplace_keys"),
            base_url=str(request.base_url),
        )
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.patch("/team")
def update_team_member(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    target_id = str(payload.get("id") or "")
    if not target_id:
        raise HTTPException(status_code=400, detail="A teammate ID is required.")
    try:
        return {"member": ws.update_teammate(user, target_id, payload)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.delete("/team")
def delete_team_member(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    target_id = str(payload.get("id") or "")
    if not target_id:
        raise HTTPException(status_code=400, detail="A teammate ID is required.")
    try:
        return {"member": ws.deactivate_teammate(user, target_id)}
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.get("/activity")
def list_workspace_activity(
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    try:
        return ws.list_activity(user)
    except WorkspaceError as exc:
        raise _raise(exc) from exc


@router.post("/activity")
def record_workspace_activity(
    payload: Dict[str, Any] = Body(...),
    user: UserRecord = Depends(get_current_user),
    ws: WorkspaceService = Depends(get_workspace_service),
):
    if payload.get("action") != "catalog_export_downloaded" or not payload.get("entity_id"):
        raise HTTPException(status_code=400, detail="Unsupported activity event.")
    try:
        return ws.record_download_activity(user, str(payload["entity_id"]))
    except WorkspaceError as exc:
        raise _raise(exc) from exc
