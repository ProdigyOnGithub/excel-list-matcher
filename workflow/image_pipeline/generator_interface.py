"""Abstract interface for AI multi-angle image generators."""

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Dict, List, Optional

from workflow.schemas import ImageInput

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


class ImageGenerator(ABC):
    """Contract for AI models that synthesize new product angles from one reference image."""

    @abstractmethod
    def generate_angle(
        self,
        source_image: ImageInput,
        angle: str,
        product_context: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> "PILImage":
        """Generate a single camera angle image from one reference image."""

    @abstractmethod
    def generate_multiple_angles(
        self,
        source_image: ImageInput,
        angles: List[str],
        product_context: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, "PILImage"]:
        """Generate multiple requested camera angles from one reference image."""
