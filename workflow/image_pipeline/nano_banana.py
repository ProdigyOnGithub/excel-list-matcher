"""
Nano Banana implementation of the workflow ImageGenerator interface.

Requires:
    pip install google-genai pillow

Set your API key before running:
    GEMINI_API_KEY="your-api-key"
"""

import io
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Union
import urllib.request

from config import get_config
from workflow.image_pipeline.generator_interface import ImageGenerator
from workflow.schemas import ImageInput

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage


class NanoBananaAngleGenerator(ImageGenerator):
    """Generates consistent multi-angle product images from a single reference image."""

    MODEL_ALIASES: Dict[str, str] = {
        "nano-banana-pro": "gemini-3-pro-image",
        "nano-banana-2": "gemini-3.1-flash-image",
        "nano-banana-2.1": "gemini-nano-banana-2.1",
        "nano-banana-3": "gemini-nano-banana-3",
        "nano-banana-2-lite": "gemini-3.1-flash-lite-image",
        "nano-banana": "gemini-2.5-flash-image",
    }

    ANGLE_PRESETS: Dict[str, str] = {
        "side": (
            "a direct 90-degree side profile view of the exact same product, "
            "keeping identical silhouette, fabric texture, colors, stitching, and clean studio lighting"
        ),
        "back": (
            "a straight rear/back view (180-degree rotation) of the exact same product, "
            "maintaining consistent proportions, material texture, color shade, and studio background"
        ),
        "three_quarter": (
            "a 45-degree three-quarter studio angle of the exact same product, "
            "preserving all design details, logos, hardware, and material finish"
        ),
        "detail": (
            "a close-up macro detail shot focusing on the fabric weave, stitching, collar/seams, "
            "or surface hardware of the exact same product"
        ),
        "look_shot": (
            "a full-frame editorial catalog look shot of the exact same product "
            "with balanced studio lighting and natural styling"
        ),
        "top_down": (
            "an overhead top-down flat-lay view of the exact same product on a clean neutral studio surface"
        ),
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        client: Optional[Any] = None,
    ) -> None:
        cfg = get_config(env_file=None)
        selected_model = model or cfg.nano_banana_model
        self.model = self.MODEL_ALIASES.get(selected_model, selected_model)

        if client is not None:
            self._custom_client = True
            self.client = client
            return

        self._custom_client = False
        resolved_key = (api_key if api_key is not None else cfg.gemini_api_key).strip()
        if not resolved_key:
            raise ValueError(
                "Missing API key. Pass `api_key` or set the GEMINI_API_KEY environment variable."
            )

        try:
            from google import genai
        except ImportError as exc:
            raise ImportError(
                "google-genai is required for NanoBananaAngleGenerator. Install with: pip install google-genai"
            ) from exc

        self.client = genai.Client(api_key=resolved_key)

    @staticmethod
    def _load_image(source: ImageInput) -> "PILImage":
        """Load a reference image from a local path, URL, raw bytes, or PIL Image."""
        from PIL import Image

        if isinstance(source, Image.Image):
            return source.convert("RGB")
        if isinstance(source, bytes):
            return Image.open(io.BytesIO(source)).convert("RGB")

        source_str = str(source).strip()
        if source_str.startswith(("http://", "https://")):
            req = urllib.request.Request(
                source_str,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            return Image.open(io.BytesIO(data)).convert("RGB")

        path = Path(source_str)
        if not path.is_file():
            raise FileNotFoundError(f"Source image not found: {source_str}")
        return Image.open(path).convert("RGB")

    def _build_prompt(self, angle: str, product_context: Optional[str] = None) -> str:
        """Build an identity-preserving camera-angle prompt for Nano Banana."""
        angle_key = angle.strip().lower().replace(" ", "_").replace("-", "_")
        angle_description = self.ANGLE_PRESETS.get(
            angle_key,
            f"a {angle.strip()} camera view of the exact same product",
        )

        context_line = f" Product description: {product_context.strip()}." if product_context else ""
        return (
            f"Using the attached product image as the exact visual reference, generate {angle_description}. "
            "Preserve the exact product identity: identical colors, patterns, logos, prints, trims, "
            f"material texture, and proportions without adding extra elements.{context_line} "
            "Output a crisp, high-resolution e-commerce catalog photograph."
        )

    @staticmethod
    def _extract_image_from_response(response: Any) -> "PILImage":
        """Extract the generated PIL Image from a Gemini response."""
        from PIL import Image

        parts = getattr(response, "parts", None)
        if not parts and getattr(response, "candidates", None):
            parts = response.candidates[0].content.parts

        for part in parts or []:
            if getattr(part, "inline_data", None) is not None:
                return Image.open(io.BytesIO(part.inline_data.data))

        raise RuntimeError("Nano Banana did not return an image in the response.")

    def _build_generation_config(self, aspect_ratio: Optional[str]) -> Any:
        """Build Gemini GenerateContentConfig, supporting injected test clients."""
        try:
            from google.genai import types

            config_kwargs: Dict[str, Any] = {"response_modalities": ["IMAGE"]}
            if aspect_ratio:
                config_kwargs["image_config"] = types.ImageConfig(aspect_ratio=aspect_ratio)
            return types.GenerateContentConfig(**config_kwargs)
        except ImportError as exc:
            if self._custom_client:
                cfg: Dict[str, Any] = {"response_modalities": ["IMAGE"]}
                if aspect_ratio:
                    cfg["image_config"] = {"aspect_ratio": aspect_ratio}
                return cfg
            raise ImportError(
                "google-genai is required for NanoBananaAngleGenerator. Install with: pip install google-genai"
            ) from exc

    def generate_angle(
        self,
        source_image: ImageInput,
        angle: str,
        product_context: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        output_path: Optional[Union[str, Path]] = None,
    ) -> "PILImage":
        """Generate a single camera angle image from one reference image."""
        ref_image = self._load_image(source_image)
        prompt = self._build_prompt(angle=angle, product_context=product_context)
        config = self._build_generation_config(aspect_ratio=aspect_ratio)

        response = self.client.models.generate_content(
            model=self.model,
            contents=[prompt, ref_image],
            config=config,
        )

        generated_image = self._extract_image_from_response(response)

        if output_path:
            dest = Path(output_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            generated_image.save(dest)

        return generated_image

    def generate_multiple_angles(
        self,
        source_image: ImageInput,
        angles: List[str],
        product_context: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        output_dir: Optional[Union[str, Path]] = None,
        filename_prefix: str = "product",
    ) -> Dict[str, Union["PILImage", str]]:
        """
        Generate the exact requested camera angles (up to 4) from a single product image.

        Returns `{angle: PILImage}` when `output_dir` is omitted, or `{angle: saved_path}`
        when `output_dir` is provided.
        """
        target_angles = [str(a).strip() for a in (angles or []) if str(a).strip()]
        if not target_angles:
            raise ValueError("At least one angle must be specified (maximum 4).")
        if len(target_angles) > 4:
            raise ValueError("Cannot generate more than 4 angles per product.")

        ref_image = self._load_image(source_image)
        results: Dict[str, Union["PILImage", str]] = {}

        out_folder = Path(output_dir) if output_dir else None
        if out_folder:
            out_folder.mkdir(parents=True, exist_ok=True)

        for angle in target_angles:
            safe_angle = re.sub(r"[^a-zA-Z0-9_-]+", "_", angle.strip().lower()).strip("_") or "angle"
            save_path = out_folder / f"{filename_prefix}_{safe_angle}.png" if out_folder else None

            img = self.generate_angle(
                source_image=ref_image,
                angle=angle,
                product_context=product_context,
                aspect_ratio=aspect_ratio,
                output_path=save_path,
            )
            results[angle] = str(save_path) if save_path else img

        return results


def generate_product_angles(
    source_image: ImageInput,
    angles: List[str],
    output_dir: Optional[Union[str, Path]] = "generated_angles",
    filename_prefix: str = "product",
    product_context: Optional[str] = None,
    aspect_ratio: Optional[str] = "3:4",
    model: Optional[str] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Union["PILImage", str]]:
    """Convenience helper wrapping NanoBananaAngleGenerator."""
    generator = NanoBananaAngleGenerator(api_key=api_key, model=model)
    return generator.generate_multiple_angles(
        source_image=source_image,
        angles=angles,
        product_context=product_context,
        aspect_ratio=aspect_ratio,
        output_dir=output_dir,
        filename_prefix=filename_prefix,
    )
