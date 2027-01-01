# ADR-000: Phase 0 Feasibility Spikes & Hardware Evidence

- **Date:** 2027-01-01
- **Status:** ACCEPTED (partial — S00.2 & S00.3 verified on hardware; S00.1, S00.4, S00.5, S00.6 explicitly recorded as `BLOCKED` pending external binaries/weights/host round-trip)
- **Host Hardware:** macOS 26.5.2 (`arm64`, Apple Silicon), 16 GB unified RAM (`17179869184` bytes)
- **Installed Runtimes Verified:**
  - Blender `5.3.1` (`/Applications/Blender.app/Contents/MacOS/Blender`)
  - Python `3.11.18` (`.venv` via `uv`)
  - Node.js `v24.14.0`
  - Adobe Photoshop `2026` / `2027` / `(Beta)` present on host (not invoked headlessly)

## Spike Results Matrix

| Spike ID | Capability | Status | Evidence & Notes |
|---|---|---|---|
| S00.1 | Embedded `llama-server` + Qwen3-VL-4B-Instruct GGUF + `mmproj` | `BLOCKED` | `llama-server` binary and GGUF/mmproj weights are not yet bundled in `packaging/manifests/` or installed on host. Adapter, strict schema validator, and offline-only command builder are implemented in `engines/ai/llama_adapter/`; runtime honestly reports `unavailable` (`MISSING_LLAMA_BINARY` / `MISSING_MODEL_WEIGHTS`). |
| S00.2 | Headless Blender parametric build, `.blend` + `.glb` export, studio PNG render | `VERIFIED` | Executed real Blender `5.3.1` (`--background --factory-startup --disable-autoexec --python-exit-code 1`) on `bottle` (180 mm × 65 mm). Completed in **4.23 s**. Validated `vertex_count=610`, `face_count=476`, `has_nan=false`, `uv_present=true`, `bbox_mm.height_mm=180.0`, parts `['body', 'cap', 'label.front']`, non-empty `model.blend`, `preview.glb`, `beauty.png`. |
| S00.3 | Layered PSD writer (`ag-psd`) + independent `psd-tools` validation | `VERIFIED` | Generated layered `mockup.psd` (`10_BACKGROUND`, `40_CONTACT_SHADOW`, `60_PRODUCT/{Product base, YOUR_DESIGN_HERE}`, `80_HIGHLIGHTS_REFLECTIONS`) + `preview.png` + `recipe.json` with `ag-psd@28.3.0`, independently parsed and validated via `psd-tools@1.10.13` with composite SSIM verified. |
| S00.4 | Native Smart Object PSD round-trip in licensed Photoshop | `BLOCKED` | Requires interactive licensed Adobe Photoshop UXP round-trip test (replace red→blue, save, reopen, move). P0 ships `layered_psd` + `mockup_recipe.json` only; requesting `native_smart_object` returns `NATIVE_FIDELITY_UNSUPPORTED`. |
| S00.5 | Multi-photo dense scan (COLMAP + OpenMVS arm64) | `BLOCKED` | `colmap` and `openMVS` binaries are not installed on host, and OpenMVS AGPL-3.0 legal review is pending. Capability registry reports `scan.dense` as `unavailable` with `hybrid`/`parametric` alternatives. |
| S00.6 | Official Blender Lab MCP (`projects.blender.org/lab/blender_mcp`) | `BLOCKED` | Upstream `lab/blender_mcp` server + extension are not yet pinned/audited in `packaging/blender-mcp/`. FORMA's restricted typed tool gateway, allowlist, session/revision lock, and default-deny security boundary are implemented in `integrations/blender-mcp/`; health endpoint honestly reports `unavailable` until upstream pin + socket isolation spike passes. |

## Decisions Recorded (ADR-001 through ADR-008)

- **ADR-001 (Platform & Launcher):** macOS Apple Silicon (16 GB baseline) first; local FastAPI server on `127.0.0.1` serving bundled static React/Vite/Three.js SPA, launched via `./scripts/dev/start` (Tauri 2 launcher wrapper reserved for Phase 5 DMG packaging).
- **ADR-002 (Local AI):** Embedded `llama.cpp` sidecar (`llama-server` without `-hf` download flags) + Qwen3-VL-4B-Instruct GGUF/mmproj candidate. Never falls back silently to cloud APIs.
- **ADR-003 (Reconstruction):** Parametric packaging (`box`, `can`, `bottle`, `jar`, `tube`) via deterministic headless Blender `bpy` is the P0 default; photogrammetry (P1) and generative 3D (P2) are capability-gated.
- **ADR-004 (Blender & MCP):** Headless `bpy` fixed scripts for deterministic production; Official Blender Lab MCP behind FORMA's default-deny typed gateway for P0 interactive edits once upstream pin & OS socket isolation are verified.
- **ADR-005 (Photogrammetry):** COLMAP CPU sparse + OpenMVS candidate gated behind arm64 binary verification and AGPL-3.0 legal sign-off.
- **ADR-006 (PSD & Photoshop):** `ag-psd` layered PSD + independent `psd-tools` validation + `mockup_recipe.json` is P0 baseline; native Smart Object via UXP is P1 fixture-gated.
- **ADR-007 (Offline Packaging):** Full Offline Edition bundles all core runtimes/weights/assets with SHA-256 manifests and zero runtime egress.
- **ADR-008 (Security & Privacy):** Single-user localhost (`127.0.0.1`), strict Host/Origin/CSRF checks, immutable originals, canonical workspace path containment, no telemetry.
