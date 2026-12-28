"""End-to-end tests for the FastAPI-connected Catazo frontend and `/api/*` workspace routes."""

import io
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pandas as pd
from PIL import Image
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

import api
from config import Config
from workflow.database.workspace_models import WorkspaceBase
from workflow.image_pipeline import NanoBananaAngleGenerator
from workflow.routers.dependencies import get_db_service, get_workspace_service
from workflow.workspace_service import WorkspaceService
from tests.test_routers import InMemoryDatabase


def _excel_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    return buf.getvalue()


def _png_bytes(color=(10, 140, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_workspace_orm_compiles_valid_postgresql_jsonb_ddl():
    pg_dialect = postgresql.dialect()
    expected = {
        "workspaces",
        "workspace_members",
        "workspace_activity",
        "marketplace_templates",
        "catalog_runs",
        "catalog_versions",
        "products",
        "product_variants",
        "marketplace_listings",
        "media_assets",
        "marketplace_accounts",
    }
    assert set(WorkspaceBase.metadata.tables.keys()) == expected
    for table in WorkspaceBase.metadata.tables.values():
        ddl = str(CreateTable(table).compile(dialect=pg_dialect))
        assert f"CREATE TABLE {table.name}" in ddl


def test_catazo_frontend_and_full_workspace_api_without_hatchable(tmp_path, monkeypatch):
    test_cfg = Config(
        app_env="test",
        upload_dir=tmp_path / "uploads",
        output_dir=tmp_path / "outputs",
        jwt_secret="workspace-integration-secret",
        jwt_algorithm="HS256",
        jwt_expire_minutes=60,
    )
    monkeypatch.setattr("config.config", test_cfg)
    monkeypatch.setattr("workflow.routers.dependencies.config", test_cfg)
    monkeypatch.setattr("workflow.routers.auth.config", test_cfg)
    monkeypatch.setattr("workflow.workspace_service.config", test_cfg)
    monkeypatch.setattr("api.config", test_cfg)

    fake_user_db = InMemoryDatabase()
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
    ws_service = WorkspaceService(
        engine=engine,
        session_factory=SessionLocal,
        storage_root=tmp_path / "workspace_store",
    )
    ws_service.init_schema()

    # Patch NanoBananaAngleGenerator default instantiation in generate_media_view with fake Gemini client
    out_png = _png_bytes((220, 40, 80))

    class _FakeModels:
        def generate_content(self, model, contents, config):
            part = SimpleNamespace(inline_data=SimpleNamespace(data=out_png))
            return SimpleNamespace(parts=[part])

    fake_gen = NanoBananaAngleGenerator(model="nano-banana-pro", client=SimpleNamespace(models=_FakeModels()))
    monkeypatch.setattr("workflow.workspace_service.NanoBananaAngleGenerator", lambda *a, **kw: fake_gen)

    test_app = api.create_app()
    test_app.dependency_overrides[get_db_service] = lambda: fake_user_db
    test_app.dependency_overrides[get_workspace_service] = lambda: ws_service

    with TestClient(test_app) as client:
        # 1. Static frontend pages serve directly from FastAPI with zero Hatchable SDK references
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "Catazo" in root_resp.text
        assert "hatchable" not in root_resp.text.lower()

        login_resp = client.get("/login")
        assert login_resp.status_code == 200
        assert "/auth/login" in login_resp.text
        assert "hatchable" not in login_resp.text.lower()

        app_js = client.get("/app.js")
        assert app_js.status_code == 200
        assert "hatchable" not in app_js.text.lower()

        # 2. Register sets HttpOnly session cookie AND Bearer token
        reg = client.post(
            "/auth/register",
            json={"email": "owner@emailfashion.com", "password": "pw123456", "full_name": "Arihant"},
        )
        assert reg.status_code == 201
        assert "catazo_token" in client.cookies
        assert client.get("/auth/me").status_code == 200

        # 3. Bootstrap workspace & inspect account
        boot = client.post("/api/account/bootstrap")
        assert boot.status_code == 200
        assert boot.json()["ready"] is True

        me = client.get("/api/account/me")
        assert me.status_code == 200
        assert me.json()["member"]["role"] == "owner"

        # 4. Upload, list, download & update marketplace template
        tpl_bytes = _excel_bytes(pd.DataFrame({"vendorSkuCode": [], "Front Image": [], "Side Image": []}))
        tpl_up = client.post(
            "/api/templates",
            files={"file": ("myntra_tpl.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={
                "marketplace_key": "myntra",
                "marketplace_label": "Myntra",
                "category": "Sweaters",
                "template_name": "Myntra Sweaters",
                "header_row": "1",
                "data_start_row": "2",
            },
        )
        assert tpl_up.status_code == 201
        tpl_id = tpl_up.json()["template"]["id"]

        assert len(client.get("/api/templates").json()["templates"]) == 1
        assert client.get(f"/api/templates/{tpl_id}").content == tpl_bytes
        tpl_upd = client.put(
            f"/api/templates/{tpl_id}",
            json={"config": {"mapping_rules": {"Front Image": "img1"}}},
        )
        assert tpl_upd.status_code == 200
        assert tpl_upd.json()["template"]["config"] == {"mapping_rules": {"Front Image": "img1"}}

        # 5. Create catalog run, upload new version, import products
        raw_bytes = _excel_bytes(pd.DataFrame({"Product Name": ["Red Knit"], "img1": ["https://cdn.example.com/1.jpg"]}))
        run_resp = client.post(
            "/api/runs",
            files={"source_file": ("catalog.xlsx", raw_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={
                "catalog_name": "Winter Drop",
                "input_type": "raw_catalog",
                "marketplace_keys": '["myntra"]',
                "template_ids": f'["{tpl_id}"]',
                "source_headers": '["Product Name", "img1"]',
                "source_rows": "1",
            },
        )
        assert run_resp.status_code == 201
        run_id = run_resp.json()["run"]["id"]

        ver_up = client.post(
            "/api/catalog-versions",
            files={"file": ("v1.xlsx", raw_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"run_id": run_id, "source_rows": "1", "version_note": "Initial converted sheet"},
        )
        assert ver_up.status_code == 201
        assert client.get(f"/api/catalog-versions?run_id={run_id}&download=1").json()["file_name"] == "v1.xlsx"

        imp = client.post(
            "/api/products/import",
            json={
                "run_id": run_id,
                "template_ids": [tpl_id],
                "rows": [
                    {
                        "product_key": "PROD-1",
                        "sku": "SKU-UUID-1",
                        "title": "Red Knit",
                        "image_urls": ["https://cdn.example.com/1.jpg"],
                    }
                ],
            },
        )
        assert imp.status_code == 201
        prods = client.get(f"/api/products?run_id={run_id}").json()["products"]
        assert len(prods) == 1
        assert prods[0]["sku_list"] == "SKU-UUID-1"

        # 6. Media upload + Nano Banana generation + image serving + review + unassigned attach
        media_up = client.post(
            "/api/media/upload",
            files=[("files", ("front.png", _png_bytes((20, 40, 200)), "image/png"))],
            data={"marketplace_key": "myntra", "asset_name": "Knit Front"},
        )
        assert media_up.status_code == 201
        orig_asset_id = media_up.json()["assets"][0]["id"]
        assert client.get(f"/api/media/files/{orig_asset_id}").status_code == 200

        gen_resp = client.post(
            "/api/media/generate",
            json={"asset_id": orig_asset_id, "view_key": "side"},
        )
        assert gen_resp.status_code == 201
        gen_asset_id = gen_resp.json()["asset"]["id"]
        assert gen_resp.json()["asset"]["review_status"] == "pending_review"

        rev = client.post(
            "/api/media/review",
            json={"asset_ids": [gen_asset_id], "review_status": "approved"},
        )
        assert rev.status_code == 200
        assert rev.json()["updated"] == 1

        # Lookup SKU & attach approved asset
        lookup = client.get("/api/media/lookup?q=SKU-UUID&marketplace_key=myntra").json()["matches"]
        assert len(lookup) == 1
        attach = client.post(
            "/api/media/assign",
            json={
                "asset_ids": [gen_asset_id],
                "product_id": lookup[0]["product_id"],
                "variant_id": lookup[0]["variant_id"],
                "marketplace_key": "myntra",
            },
        )
        assert attach.status_code == 200
        assert attach.json()["attached"] == 1

        # 7. Overview summaries, marketplace accounts, team invite, activity feed, and logout
        assert client.get("/api/runs?summary=1").json()["summary"]["total_catalogs"] == 1
        assert client.get("/api/media?summary=1").json()["stats"]["generated"] == 1

        acc = client.post(
            "/api/marketplace-accounts",
            json={"marketplace_key": "myntra", "account_name": "Myntra Main", "seller_identifier": "M123"},
        )
        assert acc.status_code == 201
        acc_id = acc.json()["account"]["id"]
        assert client.delete(f"/api/marketplace-accounts?id={acc_id}").json()["removed"] is True

        inv = client.post(
            "/api/team",
            json={"email": "manager@emailfashion.com", "full_name": "Manager", "role": "marketplace_manager", "marketplace_keys": ["myntra"]},
        )
        assert inv.status_code == 201
        assert len(client.get("/api/team").json()["members"]) == 2
        assert len(client.get("/api/activity").json()["activities"]) >= 5

        out = client.post("/auth/logout")
        assert out.status_code == 200
        assert client.get("/auth/me").status_code == 401
