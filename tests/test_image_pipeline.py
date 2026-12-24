"""Unit tests for the decoupled image pipeline, SKU image service, and marketplace factory."""

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import patch
import urllib.parse

import pandas as pd
from PIL import Image
import pytest

from workflow.image_pipeline import (
    ImageGenerationPipeline,
    ImageGenerator,
    ImageHost,
    ImgBBImageHost,
    LocalDiskImageHost,
    NanoBananaAngleGenerator,
    SKUImageGenerationService,
)
from workflow.marketplace_upload import (
    AmazonMarketplaceUploader,
    MarketplaceUploaderFactory,
    MyntraMarketplaceUploader,
)
from workflow.schemas import TransformType


def _make_png_bytes(color=(255, 0, 0)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buf, format="PNG")
    return buf.getvalue()


class FakeImageGenerator(ImageGenerator):
    def __init__(self) -> None:
        self.calls = []

    def generate_angle(self, source_image, angle, product_context=None, aspect_ratio=None):
        self.calls.append((angle, product_context, aspect_ratio))
        return Image.new("RGB", (16, 16), color=(0, 128, 255))

    def generate_multiple_angles(
        self, source_image, angles, product_context=None, aspect_ratio=None
    ):
        self.calls.append((tuple(angles), product_context, aspect_ratio))
        return {angle: Image.new("RGB", (16, 16), color=(0, 128, 255)) for angle in angles}


class FakeImageHost(ImageHost):
    def __init__(self) -> None:
        self.uploads = []

    def upload_image(self, image, filename=None) -> str:
        self.uploads.append(filename)
        return f"https://imgbb.example/{filename}"


class _FakeHTTPResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_ai_generation_decoupled_from_transform_types():
    assert not hasattr(TransformType, "AI_IMAGE_ANGLE")


def test_imgbb_host_requires_api_key(monkeypatch):
    monkeypatch.delenv("IMGBB_API_KEY", raising=False)
    with pytest.raises(ValueError, match="IMGBB_API_KEY"):
        ImgBBImageHost()


def test_imgbb_host_uploads_pil_image():
    captured = {}

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["body"] = urllib.parse.parse_qs(req.data.decode("utf-8"))
        resp_json = json.dumps(
            {"success": True, "data": {"url": "https://i.ibb.co/abc123/side.png"}}
        ).encode("utf-8")
        return _FakeHTTPResponse(resp_json)

    host = ImgBBImageHost(api_key="test-key")
    img = Image.new("RGB", (8, 8), color=(10, 20, 30))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        url = host.upload_image(img, filename="prod_side.png")

    assert url == "https://i.ibb.co/abc123/side.png"
    assert captured["url"] == ImgBBImageHost.DEFAULT_ENDPOINT
    assert captured["body"]["key"] == ["test-key"]
    assert captured["body"]["name"] == ["prod_side"]
    decoded = base64.b64decode(captured["body"]["image"][0])
    assert len(decoded) > 0


def test_nano_banana_implements_image_generator_in_memory():
    png_bytes = _make_png_bytes((50, 100, 150))

    class FakeModels:
        def generate_content(self, model, contents, config):
            part = SimpleNamespace(inline_data=SimpleNamespace(data=png_bytes))
            return SimpleNamespace(parts=[part])

    fake_client = SimpleNamespace(models=FakeModels())
    gen = NanoBananaAngleGenerator(model="nano-banana-pro", client=fake_client)

    assert isinstance(gen, ImageGenerator)
    result = gen.generate_multiple_angles(
        source_image=png_bytes,
        angles=["side", "back"],
        product_context="Red sweater",
        aspect_ratio="3:4",
    )
    assert list(result.keys()) == ["side", "back"]
    assert all(isinstance(img, Image.Image) for img in result.values())


def test_pipeline_caps_at_4_and_caches_same_url():
    source_png = _make_png_bytes((200, 50, 50))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    pipeline = ImageGenerationPipeline(generator=generator, host=host)

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse(source_png),
    ) as mock_open:
        urls_first = pipeline.process_image_url(
            source_url="https://cdn.example.com/front.jpg",
            angles=["side", "back", "detail", "look_shot", "top_down", "three_quarter"],
            num_images=6,
            filename_prefix="sku1",
        )
        urls_second = pipeline.process_image_url(
            source_url="https://cdn.example.com/front.jpg",
            angles=["side", "back", "detail", "look_shot", "top_down", "three_quarter"],
            num_images=6,
            filename_prefix="sku1",
        )

    assert list(urls_first.keys()) == ["side", "back", "detail", "look_shot"]
    assert urls_first == urls_second
    assert mock_open.call_count == 1
    assert len(generator.calls) == 1
    assert len(host.uploads) == 4


def test_sku_service_lists_raw_images_and_generates_from_user_choice():
    source_png = _make_png_bytes((0, 200, 0))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    pipeline = ImageGenerationPipeline(generator=generator, host=host)
    service = SKUImageGenerationService(pipeline=pipeline)

    raw_df = pd.DataFrame(
        {
            "SKU": ["BYB-RED-S", "BYB-BLUE-M"],
            "Product name": ["Cozy Red Cardigan", "Cozy Blue Cardigan"],
            "img1": [
                "https://cdn.example.com/red_front.jpg",
                "https://cdn.example.com/blue_front.jpg",
            ],
            "img2": ["https://cdn.example.com/red_side.jpg", ""],
            "Thumb": ["https://cdn.example.com/red_thumb.jpg", ""],
        }
    )

    options = service.list_images_for_sku(raw_df, sku_id="BYB-RED-S")
    assert [(o.index, o.column_name, o.url) for o in options] == [
        (0, "img1", "https://cdn.example.com/red_front.jpg"),
        (1, "img2", "https://cdn.example.com/red_side.jpg"),
        (2, "Thumb", "https://cdn.example.com/red_thumb.jpg"),
    ]

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(source_png)) as mock_open:
        res = service.generate_from_sku(
            raw_data=raw_df,
            sku_id="BYB-RED-S",
            base_image="img2",
            num_images=2,
            context_column="Product name",
            aspect_ratio="3:4",
        )

    assert mock_open.call_args.args[0].full_url == "https://cdn.example.com/red_side.jpg"
    assert res.sku_id == "BYB-RED-S"
    assert res.base_image_column == "img2"
    assert res.base_image_url == "https://cdn.example.com/red_side.jpg"
    assert res.generated_urls == {
        "side": "https://imgbb.example/BYB-RED-S_side.png",
        "back": "https://imgbb.example/BYB-RED-S_back.png",
    }
    assert generator.calls[0] == (("side", "back"), "Cozy Red Cardigan", "3:4")


def test_sku_service_selects_by_index_and_validates_errors():
    source_png = _make_png_bytes((120, 120, 0))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    service = SKUImageGenerationService(
        pipeline=ImageGenerationPipeline(generator=generator, host=host)
    )

    raw_df = pd.DataFrame(
        {
            "Style ID": ["31108633", "31108634"],
            "Image Link": ["https://cdn.example.com/dress.jpg", ""],
        }
    )

    with pytest.raises(ValueError, match="not found"):
        service.list_images_for_sku(raw_df, sku_id="MISSING-SKU")

    with pytest.raises(ValueError, match="does not match"):
        service.generate_from_sku(raw_df, sku_id="31108633", base_image="img9")

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(source_png)):
        res = service.generate_from_sku(
            raw_data=raw_df,
            sku_id="31108633",
            base_image=0,
            num_images=6,
        )

    assert list(res.generated_urls.keys()) == ["side", "back", "detail", "look_shot"]


def test_marketplace_uploader_factory_and_schemas():
    assert MarketplaceUploaderFactory.list_marketplaces() == ["amazon", "myntra"]
    amazon = MarketplaceUploaderFactory.create("amazon")
    myntra = MarketplaceUploaderFactory.create("myntra")
    assert isinstance(amazon, AmazonMarketplaceUploader)
    assert isinstance(myntra, MyntraMarketplaceUploader)

    with pytest.raises(ValueError, match="Unsupported marketplace"):
        MarketplaceUploaderFactory.create("unknown")

    with pytest.raises(ValueError, match="Missing required myntra credentials"):
        myntra.validate_credentials({"merchant_id": "m1"})


def test_local_disk_host_and_process_image(tmp_path):
    source_path = tmp_path / "shoe.png"
    Image.new("RGB", (16, 16), color=(0, 255, 180)).save(source_path)

    generator = FakeImageGenerator()
    host = LocalDiskImageHost(output_dir=tmp_path / "out")
    pipeline = ImageGenerationPipeline(generator=generator, host=host)

    results = pipeline.process_image(
        source_image=source_path,
        angles=["three_quarter", "top_down"],
        num_images=2,
        filename_prefix="shoe",
    )

    assert set(results.keys()) == {"three_quarter", "top_down"}
    for saved_path in results.values():
        assert (tmp_path / "out" / saved_path.split("\\")[-1].split("/")[-1]).is_file()
