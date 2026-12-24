"""Abstract interface for hosting generated product images."""

from abc import ABC, abstractmethod
from typing import Optional

from workflow.schemas import ImageInput


class ImageHost(ABC):
    """Contract for hosting generated images and returning public URLs."""

    @abstractmethod
    def upload_image(
        self,
        image: ImageInput,
        filename: Optional[str] = None,
    ) -> str:
        """Upload an image and return its public HTTP/HTTPS URL."""
