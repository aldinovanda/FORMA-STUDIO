"""Evidence-aware local router. No semantic templates or cloud fallback."""
from __future__ import annotations

import math
from typing import Any


def reference_rank(qc: dict[str, Any]) -> tuple[int, int, int, float, float]:
    coverage = float(qc.get("foreground_coverage") or 0)
    return (
        int(qc.get("mask") == "ok"),
        int(qc.get("exposure") == "ok"),
        int(qc.get("blur") == "ok"),
        min(math.log1p(max(0, float(qc.get("blur_score") or 0))), 8.0),
        -abs(coverage - 0.35),
    )


def choose_route(
    references: list[dict[str, Any]],
    confirmed_views: dict[str, str],
    triposr_ready: bool,
    vision: dict[str, Any] | None = None,
    sf3d_ready: bool = False,
    quality: str = "balanced",
) -> dict[str, Any]:
    """Select only implemented methods. View labels from a VLM are not calibrated poses."""
    ids = {r["asset_id"] for r in references}
    if not ids:
        raise ValueError("INVALID_INPUT: upload at least one reference.")
    if confirmed_views:
        if (set(confirmed_views) != {"front", "right", "top"}
            or len(set(confirmed_views.values())) != 3
            or not set(confirmed_views.values()) <= ids):
            raise ValueError("INVALID_INPUT: confirm three distinct orthographic references.")
        return {"mode": "orthographic_hull", "geometry_ids": list(confirmed_views.values()),
                "reason": "User-confirmed orthographic views; approximate outer envelope only."}
    if not triposr_ready and not sf3d_ready:
        raise RuntimeError("ENGINE_UNAVAILABLE: no local neural mesh engine is installed. Configure a local engine or confirm orthographic views. No cloud fallback.")
    neural_engine = "sf3d" if sf3d_ready and (quality == "high" or not triposr_ready) else "triposr"
    ranked = sorted(references, key=lambda r: reference_rank(r["qc"]), reverse=True)
    # Prefer an actual complete object view recommended by the local VLM, but do
    # not override a usable foreground mask with a poor one.
    preferred = (vision or {}).get("preferred_asset_id")
    selected = next((r for r in ranked if r["asset_id"] == preferred and r["qc"].get("mask") == "ok"), ranked[0])
    return {"mode": "single_image_ai", "geometry_ids": [selected["asset_id"]],
            "neural_engine": neural_engine,
            "reason": "Selected a usable reference with local vision/QC. " + neural_engine + " generates a single-image candidate; matching side references can constrain supported rotational geometry.",
            "requires_review": selected["qc"].get("mask") != "ok"}
