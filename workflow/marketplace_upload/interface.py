"""Abstract interface for marketplace catalog/feed uploaders."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from workflow.schemas import CredentialField, UploadResult


class MarketplaceUploader(ABC):
    """Abstract product interface for marketplace catalog/feed uploaders."""

    @property
    @abstractmethod
    def marketplace_name(self) -> str:
        """Canonical lowercase identifier of the marketplace."""

    @classmethod
    @abstractmethod
    def credential_schema(cls) -> List[CredentialField]:
        """Return the credential fields required to upload to this marketplace."""

    def validate_credentials(self, credentials: Dict[str, Any]) -> None:
        """Verify that all required credential fields for this marketplace are provided."""
        missing = [
            f.key
            for f in self.credential_schema()
            if f.required and not str(credentials.get(f.key) or "").strip()
        ]
        if missing:
            raise ValueError(
                f"Missing required {self.marketplace_name} credentials: {', '.join(missing)}"
            )

    @abstractmethod
    def authenticate(self, credentials: Dict[str, Any]) -> str:
        """Exchange user credentials for an active marketplace access token."""

    @abstractmethod
    def upload_file(
        self,
        file_path: str,
        credentials: Dict[str, Any],
        options: Optional[Dict[str, Any]] = None,
    ) -> UploadResult:
        """Upload the stored output template file to the marketplace."""

    @abstractmethod
    def get_upload_status(
        self,
        feed_id: str,
        credentials: Dict[str, Any],
    ) -> UploadResult:
        """Query the processing status of a previously submitted upload/feed."""
