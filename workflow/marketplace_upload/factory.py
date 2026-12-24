"""Factory for creating marketplace-specific uploaders."""

from typing import Any, Dict, List, Type

from workflow.marketplace_upload.amazon import AmazonMarketplaceUploader
from workflow.marketplace_upload.interface import MarketplaceUploader
from workflow.marketplace_upload.myntra import MyntraMarketplaceUploader
from workflow.schemas import CredentialField


class MarketplaceUploaderFactory:
    """Factory that instantiates the right MarketplaceUploader for a target platform."""

    _registry: Dict[str, Type[MarketplaceUploader]] = {
        "amazon": AmazonMarketplaceUploader,
        "myntra": MyntraMarketplaceUploader,
    }

    @classmethod
    def register(
        cls,
        marketplace: str,
        uploader_cls: Type[MarketplaceUploader],
    ) -> None:
        """Register a new MarketplaceUploader subclass under a marketplace key."""
        key = str(marketplace).strip().lower()
        if not key:
            raise ValueError("Marketplace name must be non-empty.")
        if not issubclass(uploader_cls, MarketplaceUploader):
            raise TypeError("uploader_cls must inherit from MarketplaceUploader.")
        cls._registry[key] = uploader_cls

    @classmethod
    def create(cls, marketplace: str, **kwargs: Any) -> MarketplaceUploader:
        """Create and return the MarketplaceUploader instance for `marketplace`."""
        key = str(marketplace).strip().lower()
        uploader_cls = cls._registry.get(key)
        if uploader_cls is None:
            supported = ", ".join(sorted(cls._registry.keys()))
            raise ValueError(
                f"Unsupported marketplace '{marketplace}'. Supported marketplaces: {supported}"
            )
        return uploader_cls(**kwargs)

    @classmethod
    def list_marketplaces(cls) -> List[str]:
        """Return sorted names of all registered marketplaces."""
        return sorted(cls._registry.keys())

    @classmethod
    def get_credential_schema(cls, marketplace: str) -> List[CredentialField]:
        """Return the credential fields needed from the user for `marketplace`."""
        key = str(marketplace).strip().lower()
        uploader_cls = cls._registry.get(key)
        if uploader_cls is None:
            supported = ", ".join(sorted(cls._registry.keys()))
            raise ValueError(
                f"Unsupported marketplace '{marketplace}'. Supported marketplaces: {supported}"
            )
        return uploader_cls.credential_schema()
