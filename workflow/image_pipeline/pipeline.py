"""Pipeline that downloads a source image, generates requested angles (max 4), and hosts only approved ones."""

import io
import re
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple
import urllib.request

from workflow.image_pipeline.generator_interface import ImageGenerator
from workflow.image_pipeline.host_interface import ImageHost
from workflow.schemas import ImageInput

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


class ImageGenerationPipeline:
    """
    Two-stage multi-angle image pipeline:
    1. Generate ONLY the angles the user explicitly requests (1..4, no default fallback).
    2. Host ONLY the generated images the user selects and approves.
    """

    MAX_IMAGES: int = 4

    def __init__(
        self,
        generator: ImageGenerator,
        host: ImageHost,
        timeout: int = 30,
    ) -> None:
        self.generator = generator
        self.host = host
        self.timeout = timeout
        self._cache: Dict[Tuple[str, Tuple[str, ...], Optional[str]], Dict[str, str]] = {}

    @classmethod
    def resolve_target_angles(
        cls,
        angles: List[str],
        num_images: Optional[int] = None,
    ) -> List[str]:
        """Validate and deduplicate explicit user-requested angles, enforcing the cap of 4."""
        deduped: List[str] = []
        for angle in angles or []:
            cleaned = str(angle).strip()
            if cleaned and cleaned not in deduped:
                deduped.append(cleaned)

        if not deduped:
            raise ValueError(
                f"At least one angle must be specified (maximum {cls.MAX_IMAGES})."
            )

        if num_images is not None:
            requested = int(num_images)
            if requested < 1:
                raise ValueError("num_images must be at least 1.")
            if requested > cls.MAX_IMAGES:
                raise ValueError(
                    f"Cannot request more than {cls.MAX_IMAGES} images per product (got {requested})."
                )
            return deduped[:requested]

        if len(deduped) > cls.MAX_IMAGES:
            raise ValueError(
                f"Cannot specify more than {cls.MAX_IMAGES} angles per product (got {len(deduped)})."
            )

        return deduped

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

    def generate_angles(
        self,
        source_image: ImageInput,
        angles: List[str],
        num_images: Optional[int] = None,
        product_context: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, "PILImage"]:
        """
        Stage 1: Generate ONLY the requested angle images in memory without hosting them.
        """
        target_angles = self.resolve_target_angles(angles=angles, num_images=num_images)

        resolved_source: ImageInput = source_image
        if isinstance(source_image, str) and source_image.strip().startswith(("http://", "https://")):
            resolved_source = self.fetch_source_image(source_image.strip())

        return self.generator.generate_multiple_angles(
            source_image=resolved_source,
            angles=target_angles,
            product_context=product_context,
            aspect_ratio=aspect_ratio,
        )

    def publish_approved(
        self,
        generated_images: Dict[str, "PILImage"],
        approved_angles: List[str],
        filename_prefix: str = "product",
        source_url: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Stage 2: Host ONLY the angles selected and approved by the user, returning `{angle: url}`.
        """
        selected: List[str] = []
        for angle in approved_angles or []:
            cleaned = str(angle).strip()
            if cleaned and cleaned not in selected:
                selected.append(cleaned)

        if not selected:
            return {}

        missing = [a for a in selected if a not in generated_images]
        if missing:
            raise ValueError(
                f"Approved angle(s) not present in generated images: {', '.join(missing)}"
            )

        clean_url = str(source_url).strip() if source_url else ""
        if clean_url:
            cache_key = (clean_url, tuple(selected), aspect_ratio)
            if cache_key in self._cache:
                return dict(self._cache[cache_key])

        hosted_urls: Dict[str, str] = {}
        for angle in selected:
            safe_angle = re.sub(r"[^a-zA-Z0-9_-]+", "_", angle.lower()).strip("_") or "angle"
            hosted_urls[angle] = self.host.upload_image(
                generated_images[angle],
                filename=f"{filename_prefix}_{safe_angle}.png",
            )

        if clean_url:
            self._cache[(clean_url, tuple(selected), aspect_ratio)] = dict(hosted_urls)

        return hosted_urls

    def process_image_url(
        self,
        source_url: str,
        angles: List[str],
        num_images: Optional[int] = None,
        product_context: Optional[str] = None,
        filename_prefix: str = "product",
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Convenience one-step method for remote URLs: generates explicit `angles` and hosts all of them.
        """
        clean_url = str(source_url or "").strip()
        if not clean_url:
            return {}
        target_angles = self.resolve_target_angles(angles=angles, num_images=num_images)

        cache_key = (clean_url, tuple(target_angles), aspect_ratio)
        if cache_key in self._cache:
            return dict(self._cache[cache_key])

        generated = self.generate_angles(
            source_image=clean_url,
            angles=target_angles,
            product_context=product_context,
            aspect_ratio=aspect_ratio,
        )
        return self.publish_approved(
            generated_images=generated,
            approved_angles=target_angles,
            filename_prefix=filename_prefix,
            source_url=clean_url,
            aspect_ratio=aspect_ratio,
        )

    def process_image(
        self,
        source_image: ImageInput,
        angles: List[str],
        num_images: Optional[int] = None,
        product_context: Optional[str] = None,
        filename_prefix: str = "product",
        aspect_ratio: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Convenience one-step method for any `ImageInput`: generates explicit `angles` and hosts them.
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

        target_angles = self.resolve_target_angles(angles=angles, num_images=num_images)
        generated = self.generate_angles(
            source_image=source_image,
            angles=target_angles,
            product_context=product_context,
            aspect_ratio=aspect_ratio,
        )
        return self.publish_approved(
            generated_images=generated,
            approved_angles=target_angles,
            filename_prefix=filename_prefix,
            aspect_ratio=aspect_ratio,
        )
