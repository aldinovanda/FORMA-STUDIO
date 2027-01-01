"""FORMA Studio — Canonical Pydantic v2 Contracts (spec.md §2–§11)."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


ErrorCode = Literal[
    "INVALID_INPUT",
    "INVALID_PLAN",
    "PATH_SCOPE_DENIED",
    "REVISION_CONFLICT",
    "MCP_SECURITY_BLOCKED",
    "MCP_SCHEMA_DRIFT",
    "MCP_DISCONNECTED",
    "MODEL_INTEGRITY_FAILED",
    "ENGINE_UNAVAILABLE",
    "RESOURCE_LIMIT",
    "PHOTO_QC_FAILED",
    "PSD_VALIDATION_FAILED",
    "NATIVE_FIDELITY_UNSUPPORTED",
    "HOST_NOT_READY",
    "JOB_CANCELED",
    "ARTIFACT_INVALID",
]

EngineAvailability = Literal[
    "not_started",
    "starting",
    "ready",
    "busy",
    "degraded",
    "unavailable",
    "incompatible",
    "blocked_security",
    "disconnected",
]

JobState = Literal[
    "queued",
    "running",
    "blocked",
    "succeeded",
    "partial_success",
    "failed",
    "cancel_requested",
    "canceled",
]

PresetKind = Literal["box", "can", "bottle", "jar", "tube", "custom", "photo_fit"]
ViewRole = Literal["front", "back", "left", "right", "top", "detail", "unknown"]
ScaleSource = Literal["user_measurement", "estimated", "relative"]
ReconMode = Literal[
    "auto",
    "parametric",
    "hybrid",
    "blender_mcp",
    "photogrammetry",
    "single_image_ai",
    "multi_view_ai",
    "orthographic_hull",
]
FidelityMode = Literal["layered_psd", "native_smart_object", "flat_png"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorEnvelope(StrictModel):
    code: ErrorCode
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
    job_id: str | None = None


class EngineDescriptor(StrictModel):
    id: str
    provider: str
    version: str
    capabilities: list[str]
    platforms: list[str]
    runtime_hash: str | None = None
    model_hashes: list[str] = Field(default_factory=list)
    license_status: str
    availability: EngineAvailability
    reason_code: str | None = None
    reason_message: str | None = None
    alternatives: list[str] = Field(default_factory=list)


class ProjectCreate(StrictModel):
    title: str = Field(min_length=1, max_length=160)
    kind: Literal["packaging", "product", "scan"] = "packaging"


class ProjectPatch(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    archived: bool | None = None


class DimensionsMM(StrictModel):
    height_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    width_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    depth_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    diameter_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    top_diameter_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    bottom_diameter_mm: float | None = Field(default=None, gt=5.0, le=1000.0)
    bevel_mm: float | None = Field(default=None, ge=0.0, le=50.0)
    cap_height_ratio: float | None = Field(default=None, ge=0.0, le=0.35)


class MaterialSpec(StrictModel):
    base_color_srgb: list[float] = Field(default_factory=lambda: [0.88, 0.89, 0.91, 1.0], min_length=3, max_length=4)
    cap_color_srgb: list[float] = Field(default_factory=lambda: [0.14, 0.15, 0.17, 1.0], min_length=3, max_length=4)
    roughness: float = Field(default=0.32, ge=0.0, le=1.0)
    metallic: float = Field(default=0.0, ge=0.0, le=1.0)
    transmission: float = Field(default=0.0, ge=0.0, le=1.0)
    ior: float = Field(default=1.45, ge=1.0, le=2.5)


class ParametricSpec(StrictModel):
    schema_version: Literal[1] = 1
    preset: PresetKind = "bottle"
    custom_shape: Literal["lathe", "box"] = "lathe"
    include_cap: bool = True
    depth_scale: float = Field(default=0.35, ge=0.12, le=1.0)
    subsurf_level: int = Field(default=2, ge=0, le=3)
    topology_mode: Literal["clean_quad", "raw_subsurf"] = "clean_quad"
    dimensions_mm: DimensionsMM = Field(default_factory=DimensionsMM)
    scale_source: ScaleSource = "estimated"
    material: MaterialSpec = Field(default_factory=MaterialSpec)
    artwork_asset_id: str | None = None


class ScaleAnchor(StrictModel):
    dimension: Literal["height", "width", "depth", "diameter"]
    value_mm: float = Field(gt=5.0, le=1000.0)


class AnalysisRequest(StrictModel):
    photo_asset_ids: list[str] = Field(min_length=1, max_length=12)
    roles: dict[str, ViewRole] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=128)


class ReconstructionRequest(StrictModel):
    mode: ReconMode = "parametric"
    photo_asset_ids: list[str] = Field(default_factory=list, max_length=12)
    orthographic_views: dict[Literal["front", "right", "top"], str] = Field(default_factory=dict)
    object_category: Literal["box", "can", "bottle", "jar", "tube", "custom", "photo_fit", "unknown"] = "bottle"
    scale_anchor: ScaleAnchor | None = None
    parametric: ParametricSpec | None = None
    quality: Literal["fast", "balanced", "high"] = "balanced"
    outputs: list[Literal["blend", "glb"]] = Field(default_factory=lambda: ["blend", "glb"])
    idempotency_key: str = Field(min_length=1, max_length=128)


class ModelRevisionCreate(StrictModel):
    expected_revision_id: str
    parametric: ParametricSpec
    idempotency_key: str = Field(min_length=1, max_length=128)


class SceneCreate(StrictModel):
    model_revision_id: str
    preset: Literal["white_seamless", "studio_softbox", "premium_pedestal", "dramatic_rim", "transparent"] = (
        "studio_softbox"
    )
    camera_angle: Literal["front", "side", "three_quarter", "top"] = "three_quarter"
    resolution: list[int] = Field(default_factory=lambda: [768, 768], min_length=2, max_length=2)
    idempotency_key: str = Field(min_length=1, max_length=128)


class RenderRequest(StrictModel):
    camera_angle: Literal["front", "side", "three_quarter", "top"] = "three_quarter"
    resolution: list[int] = Field(default_factory=lambda: [768, 768], min_length=2, max_length=2)
    idempotency_key: str = Field(min_length=1, max_length=128)


class MockupRequest(StrictModel):
    render_asset_id: str
    artwork_asset_id: str | None = None
    fidelity_requested: FidelityMode = "layered_psd"
    idempotency_key: str = Field(min_length=1, max_length=128)


class AssistantMessageRequest(StrictModel):
    text: str = Field(min_length=1, max_length=4000)
    asset_ids: list[str] = Field(default_factory=list, max_length=12)


class PlanApproveRequest(StrictModel):
    expected_revision_id: str | None = None
    plan_hash: str = Field(min_length=16, max_length=128)


class BlenderSessionCreate(StrictModel):
    base_revision_id: str


class BlenderToolCall(StrictModel):
    tool: Literal[
        "blender.inspect_scene",
        "blender.inspect_object",
        "blender.create_product",
        "blender.import_reconstruction",
        "blender.edit_geometry",
        "blender.apply_artwork",
        "blender.set_material",
        "blender.set_studio",
        "blender.preview",
        "blender.commit_revision",
        "blender.render_final",
    ]
    args: dict[str, Any] = Field(default_factory=dict)


class BlenderPlanCreate(StrictModel):
    expected_revision_id: str
    steps: list[BlenderToolCall] = Field(min_length=1, max_length=8)


class EngineSettingsPatch(StrictModel):
    blender_bin: str | None = Field(default=None, max_length=512)
    llama_server_bin: str | None = Field(default=None, max_length=512)
    vlm_model_path: str | None = Field(default=None, max_length=512)
    vlm_mmproj_path: str | None = Field(default=None, max_length=512)
    llama_compute_mode: Literal["auto", "cpu_only"] | None = None
    colmap_bin: str | None = Field(default=None, max_length=512)
    mcp_port: int | None = Field(default=None, ge=1024, le=65535)


class AsyncJobAccepted(StrictModel):
    job_id: str
    state: JobState
    events_url: str
