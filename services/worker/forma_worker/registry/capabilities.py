"""FORMA Studio — Honest Capability & Engine Registry (spec.md §3.2)."""

from __future__ import annotations

import glob
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from engines.ai.llama_adapter.adapter import locate_llama_runtime
from engines.reconstruction.generative.triposr_adapter import probe_triposr
from engines.reconstruction.generative.sf3d_adapter import probe_sf3d
from forma.orchestrator.mcp_loader import get_blender_mcp_health

DEFAULT_BLENDER_PATHS = [
    os.environ.get("FORMA_BLENDER_BIN", ""),
    "/Applications/Blender.app/Contents/MacOS/Blender",
    shutil.which("blender") or "",
]


def find_blender_binary() -> tuple[str | None, str | None]:
    for candidate in DEFAULT_BLENDER_PATHS:
        if candidate and Path(candidate).is_file():
            try:
                proc = subprocess.run(
                    [candidate, "--version"],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=10,
                )
                first_line = (proc.stdout.splitlines() or ["unknown"])[0].strip()
                if proc.returncode == 0:
                    return candidate, first_line
            except Exception:
                continue
    return None, None


def find_colmap_binary() -> tuple[str | None, str | None]:
    for candidate in (os.environ.get("FORMA_COLMAP_BIN", ""), shutil.which("colmap"), "/opt/homebrew/bin/colmap"):
        if candidate and Path(candidate).is_file():
            try:
                proc = subprocess.run([candidate, "-h"], capture_output=True, text=True, check=False, timeout=8)
                first_line = ((proc.stdout or proc.stderr).splitlines() or ["COLMAP"])[0].strip()
                return candidate, first_line[:60]
            except Exception:
                return candidate, "COLMAP (installed)"
    return None, None


def detect_photoshop_host() -> str | None:
    matches = sorted(glob.glob("/Applications/Adobe Photoshop*"), reverse=True)
    if matches:
        return Path(matches[0]).name
    return None


def probe_capabilities() -> dict[str, Any]:
    """Probe actual host capabilities honestly — never fake `ready` for missing engines."""
    blender_bin, blender_ver = find_blender_binary()
    node_bin = shutil.which("node")
    colmap_bin, colmap_ver = find_colmap_binary()
    ps_host = detect_photoshop_host()
    ai_status = locate_llama_runtime()
    mcp_health = get_blender_mcp_health()
    triposr_status = probe_triposr()
    sf3d_status = probe_sf3d()

    engines = [
        {
            "id": "blender.headless",
            "display_name": "Blender 3D & Cycles",
            "tier": "P0 Core",
            "provider": "Blender Foundation",
            "version": blender_ver or "not_found",
            "capabilities": ["parametric", "glb_export", "blend_export", "studio_render"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "GPL-3.0-or-later (separate executable)",
            "availability": "ready" if blender_bin else "unavailable",
            "reason_code": None if blender_bin else "BLENDER_NOT_FOUND",
            "reason_message": None if blender_bin else "Blender executable not found on host.",
            "alternatives": [],
        },
        {
            "id": "psd.layered",
            "display_name": "Layered PSD Mockup",
            "tier": "P0 Core",
            "provider": "ag-psd + psd-tools",
            "version": "ag-psd 28.3 · psd-tools 1.10",
            "capabilities": ["layered_psd", "mockup_recipe", "preview_png"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "MIT",
            "availability": "ready" if node_bin else "unavailable",
            "reason_code": None if node_bin else "NODE_NOT_FOUND",
            "reason_message": None if node_bin else "Node runtime required for ag-psd writer.",
            "alternatives": ["flat_png"],
        },
        {
            "id": "vision.deterministic_qc",
            "display_name": "Photo QC & Silhouette",
            "tier": "P0 Core",
            "provider": "FORMA Vision (Pillow + NumPy)",
            "version": "1.0.0",
            "capabilities": ["photo_qc", "blur_check", "exposure_check", "silhouette_mask"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "MIT",
            "availability": "ready",
            "reason_code": None,
            "reason_message": None,
            "alternatives": [],
        },
        {
            "id": "reconstruction.orthographic_hull",
            "display_name": "Three-view silhouette hull (Experimental)",
            "tier": "Experimental",
            "provider": "FORMA NumPy visual hull + Blender",
            "version": "0.1.0",
            "capabilities": ["orthographic_hull", "approximate_outer_envelope"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "FORMA source + local Blender",
            "availability": "ready" if blender_bin else "unavailable",
            "reason_code": None if blender_bin else "BLENDER_NOT_FOUND",
            "reason_message": "Experimental: requires confirmed orthographic views; no hidden geometry or texture recovery." if blender_bin else "Blender executable not found.",
            "alternatives": ["single_image_ai", "parametric"],
        },
        {
            "id": "scan.sparse",
            "display_name": "Photogrammetry SfM (Sparse)",
            "tier": "P1 Extension",
            "provider": "COLMAP CPU SfM",
            "version": colmap_ver or "not_installed",
            "capabilities": ["camera_registration", "sparse_point_cloud"],
            "platforms": ["darwin-arm64", "linux-x64"],
            "license_status": "BSD-3-Clause",
            "availability": "ready" if colmap_bin else "unavailable",
            "reason_code": None if colmap_bin else "MISSING_COLMAP",
            "reason_message": (
                None
                if colmap_bin
                else "COLMAP binary not installed on host. Parametric and silhouette-hull modes are independent."
            ),
            "alternatives": ["parametric", "orthographic_hull"],
        },
        {
            "id": "ai.vision_assistant",
            "display_name": "Local Vision AI (llama.cpp)",
            "tier": "P0 Core",
            "provider": "llama.cpp + Qwen3-VL-4B GGUF",
            "version": "llama-server installed" if ai_status.get("binary") else "unbundled",
            "capabilities": ["image_analysis", "chat", "typed_plan"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "MIT runtime · Apache-2.0 weights",
            "availability": ai_status["availability"],
            "reason_code": ai_status["reason_code"],
            "reason_message": ai_status["reason_message"],
            "alternatives": ["vision.deterministic_qc"],
        },
        {
            "id": "blender.mcp.official",
            "display_name": "Blender Lab MCP (Live)",
            "tier": "P0 Security Gate",
            "provider": "Blender Lab Official MCP",
            "version": f"v{mcp_health['pinned_version']}" if mcp_health.get("pinned_version") else "unpinned",
            "capabilities": ["inspect_scene", "approved_live_edit", "commit_revision"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "GPL-3.0-or-later",
            "availability": mcp_health["availability"],
            "reason_code": mcp_health["reason_code"],
            "reason_message": mcp_health["reason_message"],
            "alternatives": ["blender.headless"],
        },
        {
            "id": "ai.image_to_3d.sf3d",
            "display_name": "Stable Fast 3D (Optional local CPU pack)",
            "tier": "Experimental",
            "provider": "Stability AI",
            "version": "Local upstream pack",
            "capabilities": ["single_image_ai", "uv_material"],
            "platforms": ["darwin-arm64"],
            "license_status": "Review Stability AI Community License before use/distribution",
            "availability": sf3d_status["availability"],
            "reason_code": sf3d_status["reason_code"],
            "reason_message": sf3d_status["reason_message"],
            "alternatives": ["single_image_ai", "orthographic_hull"],
        },
        {
            "id": "ai.image_to_3d.triposr",
            "display_name": "Single-Image AI 3D (TripoSR)",
            "tier": "P2 Generative",
            "provider": "VAST-AI-Research/TripoSR (MIT)",
            "version": "Cloned locally" if triposr_status.get("repo_path") else "not_installed",
            "capabilities": ["single_image_ai", "arbitrary_object_mesh"],
            "platforms": ["darwin-arm64", "linux-x64", "win-x64"],
            "license_status": "MIT",
            "availability": triposr_status["availability"],
            "reason_code": triposr_status["reason_code"],
            "reason_message": triposr_status["reason_message"],
            "alternatives": ["photo_fit", "parametric"],
        },
        {
            "id": "psd.native_smart_object",
            "display_name": "Photoshop Native Smart Object",
            "tier": "P1 Optional Host",
            "provider": ps_host or "Adobe Photoshop UXP Bridge",
            "version": "Host detected (UXP unpaired)" if ps_host else "not_found",
            "capabilities": ["native_smart_object"],
            "platforms": ["darwin-arm64", "win-x64"],
            "license_status": "Proprietary external host (not bundled)",
            "availability": "unavailable",
            "reason_code": "NATIVE_FIDELITY_UNSUPPORTED",
            "reason_message": (
                f"Detected {ps_host}. Pair UXP plugin & pass round-trip verification to enable native Smart Objects."
                if ps_host
                else "Licensed Adobe Photoshop host not found; layered PSD export works offline without Photoshop."
            ),
            "alternatives": ["psd.layered"],
        },
    ]

    return {
        "schema_version": 1,
        "offline_policy": "local_only_no_cloud_fallback",
        "host": {
            "os": platform.system(),
            "release": platform.release(),
            "arch": platform.machine(),
        },
        "engines": engines,
    }
