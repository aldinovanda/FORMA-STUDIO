"""Unit tests for canonical schemas, deterministic Vision QC, and offline AI adapter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import ValidationError

from engines.ai.llama_adapter.adapter import (
    build_offline_llama_argv,
    parse_and_validate_assistant_plan,
)
from engines.vision.quality.qc import analyze_photo, evaluate_reference_qa, split_multiview_sheet
from forma.schemas.models import ParametricSpec, ReconstructionRequest

pytestmark = pytest.mark.unit


def test_canonical_json_schema_is_valid_json() -> None:
    schema_path = Path("packages/contracts/jsonschema/forma-contracts.schema.json")
    data = json.loads(schema_path.read_text(encoding="utf-8"))
    assert "$defs" in data
    assert "ParametricSpec" in data["$defs"]
    assert "ReconstructionRequest" in data["$defs"]


def test_pydantic_forbids_extra_fields_and_invalid_bounds() -> None:
    with pytest.raises(ValidationError):
        ParametricSpec.model_validate({"preset": "bottle", "unknown_field": 123})

    with pytest.raises(ValidationError):
        ReconstructionRequest.model_validate(
            {
                "mode": "parametric",
                "scale_anchor": {"dimension": "height", "value_mm": -10},
                "idempotency_key": "k1",
            }
        )


def test_offline_llama_argv_has_no_network_flags() -> None:
    argv = build_offline_llama_argv("/opt/llama-server", "/models/qwen.gguf", "/models/mmproj.gguf", 17861)
    assert "--host" in argv and "127.0.0.1" in argv
    assert "-hf" not in argv
    assert "--hf-repo" not in argv


def test_assistant_plan_parser_rejects_malformed_or_unapproved_tools() -> None:
    good = json.dumps({"steps": [{"tool": "blender.inspect_scene", "args": {"session_id": "s1"}}]})
    plan, plan_hash = parse_and_validate_assistant_plan(good, expected_revision_id="rev-1")
    assert len(plan["steps"]) == 1
    assert len(plan_hash) == 64

    bad_tool = json.dumps({"steps": [{"tool": "blender.execute_python", "args": {"code": "import os"}}]})
    with pytest.raises((ValueError, ValidationError)):
        parse_and_validate_assistant_plan(bad_tool, expected_revision_id="rev-1")


def test_vision_qc_generates_mask_and_metrics(tmp_path: Path) -> None:
    img_path = tmp_path / "bottle_front.png"
    mask_path = tmp_path / "mask.png"

    img = Image.new("RGB", (240, 360), (242, 243, 245))
    draw = ImageDraw.Draw(img)
    draw.rectangle([85, 60, 155, 310], fill=(35, 60, 110))
    draw.rectangle([105, 30, 135, 60], fill=(20, 20, 25))
    img.save(img_path)

    qc = analyze_photo(img_path, mask_output_path=mask_path)
    assert mask_path.is_file()
    assert qc["width"] == 240
    assert qc["height"] == 360
    assert qc["category_hint"] == "unknown"
    assert qc["mask"] == "ok"
    assert qc["mask_sha256"] is not None


def test_multiview_sheet_splitter_and_reference_qa(tmp_path: Path) -> None:
    # Create a 2-view sheet (front + side object on neutral background)
    sheet = Image.new("RGB", (600, 300), (240, 240, 240))
    draw = ImageDraw.Draw(sheet)
    draw.ellipse([40, 50, 220, 250], fill=(40, 90, 160))
    draw.rectangle([380, 60, 520, 240], fill=(160, 60, 50))
    sheet_path = tmp_path / "sheet.png"
    sheet.save(sheet_path)

    splits = split_multiview_sheet(sheet_path, tmp_path / "splits")
    assert len(splits) >= 2
    assert all(split["role"] == "unknown" for split in splits)

    # Reference QA against identical image should PASS with high IoU & color match
    qa = evaluate_reference_qa(Path(splits[0]["path"]), Path(splits[0]["path"]))
    assert qa["available"] is True
    assert qa["verdict"] == "PASS"
    assert qa["silhouette_iou"] >= 0.90
    assert qa["color_match"] >= 0.95
