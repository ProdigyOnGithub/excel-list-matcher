"""Myntra Partner / Seller Catalog uploader implementation."""

from typing import Any, Dict, List, Optional

from workflow.marketplace_upload.interface import MarketplaceUploader
from workflow.schemas import CredentialField, UploadResult


class MyntraMarketplaceUploader(MarketplaceUploader):
    """Concrete uploader for Myntra Partner / Seller Catalog APIs."""

    @property
    def marketplace_name(self) -> str:
        return "myntra"

    @classmethod
    def credential_schema(cls) -> List[CredentialField]:
        return [
            CredentialField(
                key="merchant_id",
                label="Myntra Merchant ID",
                secret=False,
                required=True,
            ),
            CredentialField(
                key="client_secret",
                label="Partner API Key / Client Secret",
                secret=True,
                required=True,
            ),
            CredentialField(
                key="store_code",
                label="Partner Store Code",
                secret=False,
                required=True,
            ),
        ]

    def authenticate(self, credentials: Dict[str, Any]) -> str:
        self.validate_credentials(credentials)
        raise NotImplementedError

    def upload_file(
        self,
        file_path: str,
        credentials: Dict[str, Any],
        options: Optional[Dict[str, Any]] = None,
    ) -> UploadResult:
        self.validate_credentials(credentials)
        raise NotImplementedError

    def get_upload_status(
        self,
        feed_id: str,
        credentials: Dict[str, Any],
    ) -> UploadResult:
        self.validate_credentials(credentials)
        raise NotImplementedError
