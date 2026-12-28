"""Unit tests for 1-to-1 Excel mapping logic, UUID SKU generation, and image column coverage."""

import openpyxl
import pandas as pd
import pytest

from workflow.engine import MappingEngine
from workflow.schemas import (
    ColumnRule,
    MappingSpec,
    TemplateSchema,
    TransformType,
    detect_image_columns,
    validate_mapping_spec,
)
from workflow.suggester import AmazonKnowledgePack, MappingSuggester, MyntraKnowledgePack
from workflow.templates import ExcelWriter, TemplateParser
from workflow.transforms import create_default_registry


def test_transform_types_are_simplified_to_direct_uuid_and_constant():
    assert [t.value for t in TransformType] == ["direct", "uuid", "constant"]


def test_detect_image_columns_avoids_false_positives():
    cols = [
        "vendorSkuCode",
        "Dimensions",
        "Brand Name",
        "Front Image",
        "Side Image",
        "Back Image",
        "Detail Angle",
        "Look Shot Image",
        "main_image_url",
        "other_image_url1",
    ]
    assert detect_image_columns(cols) == [
        "Front Image",
        "Side Image",
        "Back Image",
        "Detail Angle",
        "Look Shot Image",
        "main_image_url",
        "other_image_url1",
    ]


def test_direct_mapping_rejects_multi_column_sum_or_concat():
    schema = TemplateSchema(
        template_id="1",
        sheet_name="Sheet1",
        header_row_index=0,
        target_columns=["Title"],
    )
    bad_spec = MappingSpec(
        name="Multi Column Attempt",
        template_id="1",
        rules=[
            ColumnRule(
                target_column="Title",
                transform_type=TransformType.DIRECT,
                source_columns=["Brand", "Product Name"],
            )
        ],
    )
    with pytest.raises(ValueError, match="exactly 1 source column"):
        validate_mapping_spec(bad_spec, schema)


def test_template_with_multiple_image_columns_requires_at_least_one_mapped():
    schema = TemplateSchema(
        template_id="1",
        sheet_name="Sheet1",
        header_row_index=0,
        target_columns=[
            "vendorSkuCode",
            "Title",
            "Front Image",
            "Side Image",
            "Back Image",
            "Detail Angle",
            "Look Shot Image",
        ],
    )
    assert len(schema.image_columns) == 5

    # Fails if ALL 5 image columns are left unmapped
    no_img_spec = MappingSpec(
        name="No Image",
        template_id="1",
        rules=[
            ColumnRule(target_column="vendorSkuCode", transform_type=TransformType.UUID),
            ColumnRule(
                target_column="Title",
                transform_type=TransformType.DIRECT,
                source_columns=["Product Name"],
            ),
        ],
    )
    with pytest.raises(ValueError, match="at least one image column"):
        validate_mapping_spec(no_img_spec, schema)

    # Passes when at least 1 of the 5 image columns is mapped 1-to-1
    one_img_spec = MappingSpec(
        name="One Image Mapped",
        template_id="1",
        rules=[
            ColumnRule(target_column="vendorSkuCode", transform_type=TransformType.UUID),
            ColumnRule(
                target_column="Title",
                transform_type=TransformType.DIRECT,
                source_columns=["Product Name"],
            ),
            ColumnRule(
                target_column="Front Image",
                transform_type=TransformType.DIRECT,
                source_columns=["Photo"],
                required=True,
            ),
        ],
    )
    validate_mapping_spec(one_img_spec, schema)


def test_engine_generates_unique_uuid_skus_clones_multi_row_template_and_maps_one_to_one(tmp_path):
    tpl_path = tmp_path / "myntra_template.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Catalog"
    ws.append(["", "Mandatory Info", "", "Media", "", "", "", ""])
    headers = [
        "vendorSkuCode",
        "vendorArticleName",
        "Brand",
        "Front Image",
        "Side Image",
        "Back Image",
        "Detail Angle",
        "Look Shot Image",
    ]
    ws.append(headers)
    # Include a sample row inside template that ExcelWriter must replace
    ws.append(["SAMPLE-SKU", "Sample Item", "Sample", "https://sample/1.jpg", "", "", "", ""])
    wb.save(tpl_path)
    wb.close()

    parser = TemplateParser()
    schema = parser.parse(str(tpl_path))
    assert schema.header_row_index == 1
    assert schema.category_headers == ["Mandatory Info", "Media"]
    assert schema.target_columns == headers
    assert len(schema.image_columns) == 5

    raw_path = tmp_path / "raw_products.xlsx"
    pd.DataFrame(
        {
            "Product Name": ["Ribbed Top", "Pleated Skirt", "Denim Jacket"],
            "Brand Label": ["Vero", "Kazo", "Levis"],
            "Pic": [
                "https://cdn.example.com/top.jpg",
                "https://cdn.example.com/skirt.jpg",
                "https://cdn.example.com/jacket.jpg",
            ],
        }
    ).to_excel(raw_path, index=False)

    suggester = MappingSuggester(packs=[MyntraKnowledgePack(), AmazonKnowledgePack()])
    suggested = suggester.suggest(pd.read_excel(raw_path), schema)

    rules_by_target = {r.target_column: r for r in suggested.rules}
    assert rules_by_target["vendorSkuCode"].transform_type == TransformType.UUID
    assert rules_by_target["vendorArticleName"].transform_type == TransformType.DIRECT
    assert rules_by_target["vendorArticleName"].source_columns == ["Product Name"]
    assert rules_by_target["Front Image"].transform_type == TransformType.DIRECT
    assert rules_by_target["Front Image"].source_columns == ["Pic"]
    assert rules_by_target["Side Image"].transform_type == TransformType.CONSTANT

    # User customizes Brand -> Brand Label directly (1-to-1)
    rules_by_target["Brand"] = ColumnRule(
        target_column="Brand",
        transform_type=TransformType.DIRECT,
        source_columns=["Brand Label"],
        required=True,
    )
    suggested.rules = [rules_by_target[col] for col in schema.target_columns]

    out_path = tmp_path / "processed_out.xlsx"
    engine = MappingEngine(registry=create_default_registry(), writer=ExcelWriter())
    engine.run(str(raw_path), str(out_path), schema=schema, spec=suggested)

    out_wb = openpyxl.load_workbook(out_path)
    out_ws = out_wb["Catalog"]
    # Banner row 1 & header row 2 preserved, old SAMPLE-SKU cleared, 3 data rows populated
    assert out_ws.cell(row=1, column=2).value == "Mandatory Info"
    assert out_ws.max_row == 5
    skus = [out_ws.cell(row=r, column=1).value for r in range(3, 6)]
    assert len(set(skus)) == 3
    assert all(str(s).startswith("SKU-") for s in skus)
    assert out_ws.cell(row=3, column=2).value == "Ribbed Top"
    assert out_ws.cell(row=3, column=3).value == "Vero"
    assert out_ws.cell(row=3, column=4).value == "https://cdn.example.com/top.jpg"
    assert out_ws.cell(row=3, column=5).value in ("", None)
    out_wb.close()


def test_engine_handles_nullable_int64_and_nat_dates_cleanly(tmp_path):
    schema = TemplateSchema(
        template_id="9",
        sheet_name="Sheet1",
        header_row_index=0,
        target_columns=["vendorSkuCode", "Quantity", "LaunchDate", "Front Image"],
    )
    raw_df = pd.DataFrame(
        {
            "qty": pd.Series([5, pd.NA], dtype="Int64"),
            "launch": pd.Series([pd.Timestamp("2026-01-15"), pd.NaT]),
            "img": ["https://cdn.example.com/a.jpg", "https://cdn.example.com/b.jpg"],
        }
    )
    spec = MappingSpec(
        name="Nullable Test",
        template_id="9",
        rules=[
            ColumnRule(target_column="vendorSkuCode", transform_type=TransformType.UUID),
            ColumnRule(target_column="Quantity", transform_type=TransformType.DIRECT, source_columns=["qty"]),
            ColumnRule(target_column="LaunchDate", transform_type=TransformType.DIRECT, source_columns=["launch"]),
            ColumnRule(target_column="Front Image", transform_type=TransformType.DIRECT, source_columns=["img"], required=True),
        ],
    )
    engine = MappingEngine(registry=create_default_registry(), writer=ExcelWriter())
    preview_df = engine.preview(raw_df, schema=schema, spec=spec)
    assert preview_df.loc[0, "Quantity"] == 5
    assert preview_df.loc[1, "Quantity"] == ""
    assert preview_df.loc[1, "LaunchDate"] == ""

    out_path = tmp_path / "nullable_out.xlsx"
    engine.writer.write(preview_df, str(out_path), schema)
    assert out_path.is_file()


def test_suggester_prefers_image_column_containing_real_urls():
    schema = TemplateSchema(
        template_id="10",
        sheet_name="Sheet1",
        header_row_index=0,
        target_columns=["vendorSkuCode", "CustomPhotoSlot", "Side Image"],
    )
    raw_df = pd.DataFrame(
        {
            "Size image": ["0.3", "0.4"],
            "Thumb": ["https://cdn.example.com/real1.jpg", "https://cdn.example.com/real2.jpg"],
        }
    )
    suggester = MappingSuggester()
    spec = suggester.suggest(raw_df, schema)
    rules = {r.target_column: r for r in spec.rules}
    assert rules["CustomPhotoSlot"].transform_type == TransformType.DIRECT
    assert rules["CustomPhotoSlot"].source_columns == ["Thumb"]
