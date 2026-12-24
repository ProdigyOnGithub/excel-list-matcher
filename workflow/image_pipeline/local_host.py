"""Local disk fallback implementation of ImageHost."""

import io
from pathlib import Path
from typing import Optional

from config import config
from workflow.image_pipeline.host_interface import ImageHost
from workflow.schemas import ImageInput


class LocalDiskImageHost(ImageHost):
    """Saves generated images to a local output directory and returns file paths."""

    def __init__(self, output_dir: Optional[Path | str] = None) -> None:
        self.output_dir = Path(output_dir) if output_dir else (config.output_dir / "generated_angles")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def upload_image(
        self,
        image: ImageInput,
        filename: Optional[str] = None,
    ) -> str:
        """Write an image to disk inside `output_dir` and return its saved file path."""
        name = Path(filename or "generated.png").name
        dest = self.output_dir / name

        if isinstance(image, bytes):
            dest.write_bytes(image)
            return str(dest)

        if hasattr(image, "save") and hasattr(image, "mode"):
            image.save(dest)
            return str(dest)

        src = Path(str(image))
        if not src.is_file():
            raise FileNotFoundError(f"Image file not found: {src}")
        dest.write_bytes(src.read_bytes())
        return str(dest)
