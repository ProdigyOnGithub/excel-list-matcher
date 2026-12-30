"""Pydantic request and response schemas for FastAPI routers."""

from datetime import datetime
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


# --- Authentication ---
class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=6)
    full_name: Optional[str] = None


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class OtpRequestPayload(BaseModel):
    email: str = Field(..., min_length=3)


class OtpRequestResponse(BaseModel):
    ok: bool = True
    email: str
    expires_in_seconds: int
    cooldown_seconds: int
    delivery: str


class OtpVerifyPayload(BaseModel):
    email: str = Field(..., min_length=3)
    code: str = Field(..., min_length=4, max_length=12)
    full_name: Optional[str] = None


# --- Templates, Raw Files & Mappings ---
class TemplateResponse(BaseModel):
    id: int
    name: str
    sheet_name: str
    header_row_index: int
    category_headers: List[str] = Field(default_factory=list)
    target_columns: List[str] = Field(default_factory=list)
    image_columns: List[str] = Field(default_factory=list)
    file_path: str = ""
    file_hash: str = ""
    file_size_bytes: int = 0
    created_at: Optional[datetime] = None


class RawFileResponse(BaseModel):
    id: int
    filename: str
    file_path: str
    columns: List[str] = Field(default_factory=list)
    row_count: int = 0
    file_hash: str = ""
    file_size_bytes: int = 0
    uploaded_at: Optional[datetime] = None


class MappingSaveRequest(BaseModel):
    spec: Dict[str, Any]


class MappingProfileResponse(BaseModel):
    id: int
    template_id: int
    name: str
    version: int
    is_active: bool
    spec: Dict[str, Any]
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ProcessedFileResponse(BaseModel):
    id: int
    raw_file_id: int
    template_id: Optional[int] = None
    mapping_profile_id: Optional[int] = None
    filename: str
    output_path: str
    row_count: int = 0
    file_hash: str = ""
    file_size_bytes: int = 0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class JobLogResponse(BaseModel):
    id: int
    raw_file_id: int
    mapping_profile_id: Optional[int] = None
    processed_file_id: Optional[int] = None
    job_type: str
    status: str
    message: str = ""
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


# --- Image Generation (Processed-File Two-Stage SKU Flow) ---
class SKUImageOptionResponse(BaseModel):
    index: int
    column_name: str
    url: str


class GenerateSKUImagesRequest(BaseModel):
    sku_id: str = Field(..., min_length=1)
    base_image: Union[int, str]
    angles: List[str] = Field(..., min_length=1, max_length=4)
    processed_file_id: Optional[int] = None
    processed_file_path: Optional[str] = None
    sku_column: Optional[str] = None
    image_columns: Optional[List[str]] = None
    product_context: Optional[str] = None
    context_column: Optional[str] = None
    aspect_ratio: Optional[str] = None
    sheet_name: Optional[str] = None


class StagedSKUImagesResponse(BaseModel):
    batch_id: str
    sku_id: str
    processed_file_id: Optional[int] = None
    base_image_column: str
    base_image_url: str
    requested_angles: List[str]
    preview_urls: Dict[str, str] = Field(default_factory=dict)
    status: str = "pending_approval"
    approved: bool = False


class ApproveSKUImagesRequest(BaseModel):
    batch_id: str = Field(..., min_length=1)
    approved_angles: List[str] = Field(default_factory=list)
    angle_column_mapping: Optional[Dict[str, str]] = None
    sku_column: Optional[str] = None
    sheet_name: Optional[str] = None


class ApproveSKUImagesResponse(BaseModel):
    sku_id: str
    processed_file_id: Optional[int] = None
    staged_batch_id: Optional[str] = None
    base_image_column: str
    base_image_url: str
    approved_angles: List[str]
    generated_urls: Dict[str, str]
    updated_template_path: str = ""


class GeneratedSKUImageResponse(BaseModel):
    id: int
    processed_file_id: Optional[int] = None
    staged_batch_id: Optional[str] = None
    sku_id: str
    base_image_column: str
    base_image_url: str
    approved_angles: List[str] = Field(default_factory=list)
    hosted_urls: Dict[str, str] = Field(default_factory=dict)
    updated_template_path: str = ""
    created_at: Optional[datetime] = None


# --- Marketplace Credentials & Uploads ---
class CredentialFieldResponse(BaseModel):
    key: str
    label: str
    secret: bool
    required: bool
    description: str = ""
    default: Optional[str] = None


class MarketplaceInfoResponse(BaseModel):
    marketplace: str
    credential_fields: List[CredentialFieldResponse]


class SaveMarketplaceCredentialsRequest(BaseModel):
    marketplace: str = Field(..., min_length=1)
    credentials: Dict[str, Any]
    account_label: str = "default"


class MarketplaceAccountResponse(BaseModel):
    id: int
    marketplace: str
    account_label: str
    is_active: bool
    created_at: Optional[datetime] = None


class MarketplaceUploadRequest(BaseModel):
    processed_file_id: int
    marketplace: str = Field(..., min_length=1)
    account_label: str = "default"
    credentials: Optional[Dict[str, Any]] = None
    options: Optional[Dict[str, Any]] = None


class MarketplaceUploadResponse(BaseModel):
    id: int
    processed_file_id: int
    marketplace: str
    status: str
    external_feed_id: Optional[str] = None
    message: str = ""
    raw_response: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ProcessedFileLineageResponse(BaseModel):
    processed_file: ProcessedFileResponse
    job_logs: List[JobLogResponse] = Field(default_factory=list)
    generated_sku_images: List[GeneratedSKUImageResponse] = Field(default_factory=list)
    marketplace_uploads: List[MarketplaceUploadResponse] = Field(default_factory=list)
