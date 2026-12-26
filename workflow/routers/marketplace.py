"""Router for marketplace credential management and automated catalog uploads."""

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from workflow.database import DatabaseInterface
from workflow.marketplace_upload import MarketplaceUploaderFactory
from workflow.routers.dependencies import get_current_user, get_db_service
from workflow.routers.schemas import (
    CredentialFieldResponse,
    MarketplaceAccountResponse,
    MarketplaceInfoResponse,
    MarketplaceUploadRequest,
    MarketplaceUploadResponse,
    SaveMarketplaceCredentialsRequest,
)
from workflow.schemas import MarketplaceUploadRecord, UserRecord

router = APIRouter(prefix="/marketplaces", tags=["Marketplace Upload"])


def _to_upload_response(record: MarketplaceUploadRecord) -> MarketplaceUploadResponse:
    return MarketplaceUploadResponse(
        id=record.id,
        processed_file_id=record.processed_file_id,
        marketplace=record.marketplace,
        status=record.status,
        external_feed_id=record.external_feed_id,
        message=record.message,
        raw_response=record.raw_response,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get(
    "",
    response_model=List[MarketplaceInfoResponse],
    summary="List supported marketplaces and required credential fields",
)
def list_supported_marketplaces(
    _: UserRecord = Depends(get_current_user),
) -> List[MarketplaceInfoResponse]:
    items: List[MarketplaceInfoResponse] = []
    for mp in MarketplaceUploaderFactory.list_marketplaces():
        fields = [
            CredentialFieldResponse(
                key=f.key,
                label=f.label,
                secret=f.secret,
                required=f.required,
                description=f.description,
                default=f.default,
            )
            for f in MarketplaceUploaderFactory.get_credential_schema(mp)
        ]
        items.append(MarketplaceInfoResponse(marketplace=mp, credential_fields=fields))
    return items


@router.post(
    "/credentials",
    response_model=MarketplaceAccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Validate and save encrypted marketplace credentials for a user",
)
def save_credentials(
    payload: SaveMarketplaceCredentialsRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MarketplaceAccountResponse:
    try:
        uploader = MarketplaceUploaderFactory.create(payload.marketplace)
        uploader.validate_credentials(payload.credentials)
        saved = db.save_marketplace_credentials(
            user_id=user.id,
            marketplace=uploader.marketplace_name,
            credentials=payload.credentials,
            account_label=payload.account_label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return MarketplaceAccountResponse(
        id=saved.id,
        marketplace=saved.marketplace,
        account_label=saved.account_label,
        is_active=saved.is_active,
        created_at=saved.created_at,
    )


@router.get(
    "/credentials",
    response_model=List[MarketplaceAccountResponse],
    summary="List saved marketplace seller accounts (secrets remain encrypted)",
)
def list_credentials(
    marketplace: Optional[str] = Query(None),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[MarketplaceAccountResponse]:
    accounts = db.list_marketplace_accounts(user_id=user.id, marketplace=marketplace)
    return [
        MarketplaceAccountResponse(
            id=a.id,
            marketplace=a.marketplace,
            account_label=a.account_label,
            is_active=a.is_active,
            created_at=a.created_at,
        )
        for a in accounts
    ]


@router.delete(
    "/credentials/{marketplace}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete saved marketplace credentials",
)
def delete_credentials(
    marketplace: str,
    account_label: str = Query("default"),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> None:
    deleted = db.delete_marketplace_credentials(
        user_id=user.id,
        marketplace=marketplace,
        account_label=account_label,
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Marketplace credentials not found",
        )


@router.post(
    "/upload",
    response_model=MarketplaceUploadResponse,
    summary="Upload a stored final processed Excel file to a chosen marketplace",
)
def upload_to_marketplace(
    payload: MarketplaceUploadRequest,
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MarketplaceUploadResponse:
    processed = db.get_processed_file(
        file_id=payload.processed_file_id, user_id=user.id
    )
    if processed is None or not Path(processed.output_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processed file not found",
        )

    try:
        uploader = MarketplaceUploaderFactory.create(payload.marketplace)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    creds = payload.credentials
    credential_id: Optional[int] = None
    if creds is None:
        bundle = db.get_marketplace_credential_bundle(
            user_id=user.id,
            marketplace=uploader.marketplace_name,
            account_label=payload.account_label,
        )
        if bundle is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No credentials provided or saved for '{uploader.marketplace_name}' ({payload.account_label}).",
            )
        credential_id, creds = bundle

    try:
        uploader.validate_credentials(creds)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    upload_record = db.create_marketplace_upload(
        user_id=user.id,
        processed_file_id=processed.id,
        marketplace=uploader.marketplace_name,
        status="pending",
        credential_id=credential_id,
        message="Submitting upload to marketplace",
    )

    try:
        result = uploader.upload_file(
            file_path=processed.output_path,
            credentials=creds,
            options=payload.options,
        )
    except NotImplementedError as exc:
        db.update_marketplace_upload(
            upload_id=upload_record.id,
            user_id=user.id,
            status="failed",
            message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc
    except Exception as exc:
        db.update_marketplace_upload(
            upload_id=upload_record.id,
            user_id=user.id,
            status="failed",
            message=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    updated = db.update_marketplace_upload(
        upload_id=upload_record.id,
        user_id=user.id,
        status=result.status,
        external_feed_id=result.feed_id,
        message=result.message,
        raw_response=result.raw_response,
    )
    return _to_upload_response(updated)


@router.get(
    "/uploads",
    response_model=List[MarketplaceUploadResponse],
    summary="List marketplace upload history",
)
def list_uploads(
    processed_file_id: Optional[int] = Query(None),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> List[MarketplaceUploadResponse]:
    rows = db.list_marketplace_uploads(
        user_id=user.id, processed_file_id=processed_file_id
    )
    return [_to_upload_response(r) for r in rows]


@router.get(
    "/uploads/{upload_id}/status",
    response_model=MarketplaceUploadResponse,
    summary="Refresh and return status of a marketplace upload",
)
def refresh_upload_status(
    upload_id: int,
    account_label: str = Query("default"),
    user: UserRecord = Depends(get_current_user),
    db: DatabaseInterface = Depends(get_db_service),
) -> MarketplaceUploadResponse:
    record = db.get_marketplace_upload(upload_id=upload_id, user_id=user.id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Upload record not found")

    if not record.external_feed_id:
        return _to_upload_response(record)

    creds = db.get_marketplace_credentials(
        user_id=user.id,
        marketplace=record.marketplace,
        account_label=account_label,
    )
    if creds is None:
        return _to_upload_response(record)

    try:
        uploader = MarketplaceUploaderFactory.create(record.marketplace)
        result = uploader.get_upload_status(record.external_feed_id, creds)
    except NotImplementedError as exc:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(exc)) from exc

    updated = db.update_marketplace_upload(
        upload_id=record.id,
        user_id=user.id,
        status=result.status,
        external_feed_id=result.feed_id,
        message=result.message,
        raw_response=result.raw_response,
    )
    return _to_upload_response(updated)
