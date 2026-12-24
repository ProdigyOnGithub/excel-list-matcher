"""Amazon Selling Partner API (SP-API) uploader implementation."""

from typing import Any, Dict, List, Optional

from workflow.marketplace_upload.interface import MarketplaceUploader
from workflow.schemas import CredentialField, UploadResult


class AmazonMarketplaceUploader(MarketplaceUploader):
    """Concrete uploader for Amazon Selling Partner API (SP-API Feeds)."""

    @property
    def marketplace_name(self) -> str:
        return "amazon"

    @classmethod
    def credential_schema(cls) -> List[CredentialField]:
        return [
            CredentialField(
                key="lwa_app_id",
                label="LWA Client ID",
                secret=False,
                required=True,
                description="Login with Amazon application client ID.",
            ),
            CredentialField(
                key="lwa_client_secret",
                label="LWA Client Secret",
                secret=True,
                required=True,
            ),
            CredentialField(
                key="refresh_token",
                label="LWA Refresh Token",
                secret=True,
                required=True,
            ),
            CredentialField(
                key="aws_access_key",
                label="AWS Access Key ID",
                secret=False,
                required=True,
            ),
            CredentialField(
                key="aws_secret_key",
                label="AWS Secret Access Key",
                secret=True,
                required=True,
            ),
            CredentialField(
                key="marketplace_id",
                label="Amazon Marketplace ID",
                secret=False,
                required=True,
                default="A21TJRUUN4KGV",
                description="e.g., A21TJRUUN4KGV (IN) or ATVPDKIKX0DER (US).",
            ),
            CredentialField(
                key="role_arn",
                label="AWS IAM Role ARN",
                secret=False,
                required=False,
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
