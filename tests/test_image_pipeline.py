"""Unit tests for the redesigned image_pipeline operating on processed files with staged approval."""

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import patch
import urllib.parse

import openpyxl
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
from workflow.schemas import StagedAngleImages, TransformType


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

    with pytest.raises(ValueError, match="At least one angle"):
        gen.generate_multiple_angles(source_image=png_bytes, angles=[])


def test_pipeline_requires_explicit_angles_no_fallback_and_max_4():
    assert not hasattr(ImageGenerationPipeline, "DEFAULT_ANGLES")

    with pytest.raises(ValueError, match="At least one angle"):
        ImageGenerationPipeline.resolve_target_angles([])

    with pytest.raises(ValueError, match="Cannot specify more than 4"):
        ImageGenerationPipeline.resolve_target_angles(
            ["side", "back", "detail", "look_shot", "top_down"]
        )

    assert ImageGenerationPipeline.resolve_target_angles(["side", "back"]) == [
        "side",
        "back",
    ]


def test_pipeline_two_stage_generate_then_publish_only_approved():
    source_png = _make_png_bytes((200, 50, 50))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    pipeline = ImageGenerationPipeline(generator=generator, host=host)

    with patch(
        "urllib.request.urlopen",
        return_value=_FakeHTTPResponse(source_png),
    ):
        staged = pipeline.generate_angles(
            source_image="https://cdn.example.com/front.jpg",
            angles=["side", "back", "detail"],
        )

    assert list(staged.keys()) == ["side", "back", "detail"]
    assert host.uploads == []

    hosted = pipeline.publish_approved(
        generated_images=staged,
        approved_angles=["side", "detail"],
        filename_prefix="sku1",
        source_url="https://cdn.example.com/front.jpg",
    )
    assert hosted == {
        "side": "https://imgbb.example/sku1_side.png",
        "detail": "https://imgbb.example/sku1_detail.png",
    }
    assert host.uploads == ["sku1_side.png", "sku1_detail.png"]

    cached = pipeline.publish_approved(
        generated_images=staged,
        approved_angles=["side", "detail"],
        filename_prefix="sku1",
        source_url="https://cdn.example.com/front.jpg",
    )
    assert cached == hosted
    assert len(host.uploads) == 2


def test_sku_service_reads_from_processed_file_stages_and_updates_same_file(tmp_path):
    source_png = _make_png_bytes((0, 200, 0))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    pipeline = ImageGenerationPipeline(generator=generator, host=host)
    service = SKUImageGenerationService(pipeline=pipeline)

    # Final processed Excel file is BOTH the source of SKU/images AND the update target
    processed_path = tmp_path / "processed_myntra.xlsx"
    pd.DataFrame(
        {
            "vendorSkuCode": ["BYB-RED-S", "BYB-BLUE-M"],
            "vendorArticleName": ["Cozy Red Cardigan", "Cozy Blue Cardigan"],
            "Front Image": [
                "https://cdn.example.com/red_front.jpg",
                "https://cdn.example.com/blue_front.jpg",
            ],
            "Side Image": ["https://cdn.example.com/red_side_orig.jpg", ""],
            "Back Image": ["", ""],
            "Detail Angle": ["", ""],
        }
    ).to_excel(processed_path, index=False)

    # 1. Inspect images directly from processed file
    options = service.list_images_for_sku(processed_path, sku_id="BYB-RED-S")
    assert [(o.index, o.column_name, o.url) for o in options] == [
        (0, "Front Image", "https://cdn.example.com/red_front.jpg"),
        (1, "Side Image", "https://cdn.example.com/red_side_orig.jpg"),
    ]

    # 2. Generate ONLY user-specified 3 angles from processed file (nothing hosted yet)
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(source_png)):
        staged = service.generate_for_sku(
            processed_file=processed_path,
            sku_id="BYB-RED-S",
            base_image="Front Image",
            angles=["side", "back", "detail"],
            context_column="vendorArticleName",
            aspect_ratio="3:4",
            preview_dir=tmp_path / "previews",
            processed_file_id=12,
        )

    assert isinstance(staged, StagedAngleImages)
    assert staged.processed_file_path == str(processed_path)
    assert staged.processed_file_id == 12
    assert staged.requested_angles == ["side", "back", "detail"]
    assert staged.approved is False
    assert set(staged.preview_paths.keys()) == {"side", "back", "detail"}
    assert host.uploads == []

    # Simulate multi-worker / server restart where in-memory PIL dict is empty,
    # ensuring approve_and_publish reloads candidate PNGs from preview_paths!
    staged.images = {}

    # 3. Approve ONLY ["back", "detail"] -> host those 2 and write directly into processed_path
    res = service.approve_and_publish(
        staged=staged,
        approved_angles=["back", "detail"],
    )

    assert res.approved_angles == ["back", "detail"]
    assert res.processed_file_id == 12
    assert res.staged_batch_id == staged.batch_id
    assert res.generated_urls == {
        "back": "https://imgbb.example/BYB-RED-S_back.png",
        "detail": "https://imgbb.example/BYB-RED-S_detail.png",
    }
    assert host.uploads == ["BYB-RED-S_back.png", "BYB-RED-S_detail.png"]
    assert res.updated_template_path == str(processed_path)

    wb = openpyxl.load_workbook(processed_path)
    ws = wb.active
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    row_red = {h: ws.cell(row=2, column=i + 1).value for i, h in enumerate(headers)}
    row_blue = {h: ws.cell(row=3, column=i + 1).value for i, h in enumerate(headers)}
    wb.close()

    assert row_red["Front Image"] == "https://cdn.example.com/red_front.jpg"
    assert row_red["Side Image"] == "https://cdn.example.com/red_side_orig.jpg"
    assert row_red["Back Image"] == "https://imgbb.example/BYB-RED-S_back.png"
    assert row_red["Detail Angle"] == "https://imgbb.example/BYB-RED-S_detail.png"
    assert row_blue["Back Image"] in ("", None)


def test_sku_service_supports_custom_variable_processed_file_mapping(tmp_path):
    source_png = _make_png_bytes((120, 120, 0))
    generator = FakeImageGenerator()
    host = FakeImageHost()
    service = SKUImageGenerationService(
        pipeline=ImageGenerationPipeline(generator=generator, host=host)
    )

    processed_custom = tmp_path / "processed_amazon.xlsx"
    pd.DataFrame(
        {
            "product_id": ["31108633"],
            "main_image_url": ["https://cdn.example.com/dress.jpg"],
            "other_image_url1": [""],
        }
    ).to_excel(processed_custom, index=False)

    with patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(source_png)):
        staged = service.generate_for_sku(
            processed_file=processed_custom,
            sku_id="31108633",
            base_image=0,
            angles=["three_quarter"],
        )

    res = service.approve_and_publish(
        staged=staged,
        approved_angles=["three_quarter"],
        sku_column="product_id",
        angle_column_mapping={"three_quarter": "other_image_url1"},
    )

    updated_df = pd.read_excel(res.updated_template_path)
    assert updated_df.loc[0, "other_image_url1"] == "https://imgbb.example/31108633_three_quarter.png"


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
        filename_prefix="shoe",
    )

    assert set(results.keys()) == {"three_quarter", "top_down"}
    for saved_path in results.values():
        assert (tmp_path / "out" / saved_path.split("\\")[-1].split("/")[-1]).is_file()
