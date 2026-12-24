"""Pipeline that downloads a source URL, generates up to 4 angle images, and hosts them."""

import io
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple
import urllib.request

from workflow.image_pipeline.generator_interface import ImageGenerator
from workflow.image_pipeline.host_interface import ImageHost
from workflow.schemas import ImageInput


class ImageGenerationPipeline:
    """Orchestrates downloading a source URL, generating up to 4 angles, and hosting them."""

    MAX_IMAGES: int = 4
    DEFAULT_ANGLES: List[str] = ["side", "back", "detail", "look_shot"]

    def __init__(
        self,
        generator: ImageGenerator,
        host: ImageHost,
        default_angles: Optional[List[str]] = None,
        timeout: int = 30,
    ) -> None:
        self.generator = generator
        self.host = host
        self.default_angles = (
            list(default_angles[: self.MAX_IMAGES])
            if default_angles
            else list(self.DEFAULT_ANGLES)
        )
        self.timeout = timeout
        self._cache: Dict[Tuple[str, Tuple[str, ...], Optional[str]], Dict[str, str]] = {}

    @classmethod
    def resolve_target_angles(
        cls,
        angles: Optional[List[str]] = None,
        num_images: Optional[int] = None,
        fallback_angles: Optional[List[str]] = None,
    ) -> List[str]:
        """Resolve requested angle names while enforcing the 4-image-per-product cap."""
        base = list(angles) if angles is not None else list(fallback_angles or cls.DEFAULT_ANGLES)
        deduped: List[str] = []
        for angle in base:
            cleaned = str(angle).strip()
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)

        if num_images is None:
            limit = cls.MAX_IMAGES
        else:
            limit = min(max(int(num_images), 0), cls.MAX_IMAGES)

        return deduped[:limit]

    def fetch_source_image(self, source_url: str) -> bytes:
        """Download and validate raw image bytes from a provided source URL."""
        clean_url = str(source_url).strip()
        if not clean_url.startswith(("http://", "https://")):
            raise ValueError(f"Invalid image URL (must start with http/https): {source_url}")

        req = urllib.request.Request(
            clean_url,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = resp.read()

        if not data:
            raise ValueError(f"Downloaded image from URL is empty: {clean_url}")

        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img.verify()

        return data

    def process_image_url(
        self,
        source_url: str,
        angles: Optional[List[str]] = None,
        num_images: Optional[int] = None,
        product_context: Optional[str] = None,
        filename_prefix: str = "product",
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Download `source_url`, generate up to 4 angles via `ImageGenerator`,
        upload each generated image via `ImageHost`, and return `{angle: hosted_url}`.
        """
        clean_url = str(source_url or "").strip()
        target_angles = self.resolve_target_angles(
            angles=angles,
            num_images=num_images,
            fallback_angles=self.default_angles,
        )
        if not clean_url or not target_angles:
            return {}

        cache_key = (clean_url, tuple(target_angles), aspect_ratio)
        if cache_key in self._cache:
            return dict(self._cache[cache_key])

        source_bytes = self.fetch_source_image(clean_url)
        generated_images = self.generator.generate_multiple_angles(
            source_image=source_bytes,
            angles=target_angles,
            product_context=product_context,
            aspect_ratio=aspect_ratio,
        )

        hosted_urls: Dict[str, str] = {}
        for angle, image_obj in generated_images.items():
            safe_angle = re.sub(r"[^a-zA-Z0-9_-]+", "_", angle.strip().lower()).strip("_") or "angle"
            hosted_urls[angle] = self.host.upload_image(
                image_obj,
                filename=f"{filename_prefix}_{safe_angle}.png",
            )

        self._cache[cache_key] = dict(hosted_urls)
        return hosted_urls

    def process_image(
        self,
        source_image: ImageInput,
        angles: Optional[List[str]] = None,
        num_images: Optional[int] = None,
        product_context: Optional[str] = None,
        filename_prefix: str = "product",
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Generate up to 4 angles from any supported `ImageInput` (URL, local path, bytes, PIL Image),
        host/save each generated image via `ImageHost`, and return `{angle: location}`.
        """
        if isinstance(source_image, str) and source_image.strip().startswith(("http://", "https://")):
            return self.process_image_url(
                source_url=source_image,
                angles=angles,
                num_images=num_images,
                product_context=product_context,
                filename_prefix=filename_prefix,
                aspect_ratio=aspect_ratio,
            )

        target_angles = self.resolve_target_angles(
            angles=angles,
            num_images=num_images,
            fallback_angles=self.default_angles,
        )
        if not target_angles:
            return {}

        generated_images = self.generator.generate_multiple_angles(
            source_image=source_image,
            angles=target_angles,
            product_context=product_context,
            aspect_ratio=aspect_ratio,
        )

        hosted_locations: Dict[str, str] = {}
        for angle, image_obj in generated_images.items():
            safe_angle = re.sub(r"[^a-zA-Z0-9_-]+", "_", angle.strip().lower()).strip("_") or "angle"
            hosted_locations[angle] = self.host.upload_image(
                image_obj,
                filename=f"{filename_prefix}_{safe_angle}.png",
            )
        return hosted_locations
