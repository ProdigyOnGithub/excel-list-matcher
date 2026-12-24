"""Free image hosting implementation backed by the ImgBB upload API."""

import base64
import io
import json
import os
from pathlib import Path
from typing import Optional
import urllib.error
import urllib.parse
import urllib.request

from config import get_config
from workflow.image_pipeline.host_interface import ImageHost
from workflow.schemas import ImageInput


class ImgBBImageHost(ImageHost):
    """Uploads images to ImgBB and returns public hotlinkable HTTPS URLs."""

    DEFAULT_ENDPOINT = "https://api.imgbb.com/1/upload"

    def __init__(
        self,
        api_key: Optional[str] = None,
        timeout: Optional[int] = None,
        endpoint: str = DEFAULT_ENDPOINT,
    ) -> None:
        cfg = get_config(env_file=None)
        resolved_key = (api_key if api_key is not None else cfg.imgbb_api_key).strip()
        if not resolved_key:
            raise ValueError(
                "Missing ImgBB API key. Pass `api_key` or set the IMGBB_API_KEY environment variable."
            )
        self.api_key = resolved_key
        self.timeout = timeout if timeout is not None else cfg.imgbb_timeout
        self.endpoint = endpoint

    @staticmethod
    def _to_bytes(image: ImageInput) -> bytes:
        """Convert supported image inputs (bytes, PIL Image, or file path) to raw bytes."""
        if isinstance(image, bytes):
            if not image:
                raise ValueError("Cannot upload empty image bytes.")
            return image

        if hasattr(image, "save") and hasattr(image, "mode"):
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            return buf.getvalue()

        path = Path(str(image))
        if not path.is_file():
            raise FileNotFoundError(f"Image file not found for upload: {path}")
        return path.read_bytes()

    def upload_image(
        self,
        image: ImageInput,
        filename: Optional[str] = None,
    ) -> str:
        """Upload an image to ImgBB and return its public HTTPS URL."""
        raw_bytes = self._to_bytes(image)
        payload = {
            "key": self.api_key,
            "image": base64.b64encode(raw_bytes).decode("ascii"),
        }
        if filename:
            payload["name"] = Path(filename).stem

        encoded = urllib.parse.urlencode(payload).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=encoded,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ImgBB upload failed with HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"ImgBB upload network error: {exc.reason}") from exc

        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"ImgBB returned invalid JSON: {body[:200]}") from exc

        if not parsed.get("success") or not parsed.get("data", {}).get("url"):
            raise RuntimeError(f"ImgBB upload unsuccessful: {parsed}")

        return str(parsed["data"]["url"])
