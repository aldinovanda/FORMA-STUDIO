# ADR-012 — Reference side constraints and optional offline Stable Fast 3D

Status: experimental; target-host validation required. No code in this change downloads weights at generation time.

## Reference fitting

Contact-sheet threshold and crop padding are improved for low-contrast studio photos. Re-upload the original sheet in a new project: existing crops are immutable and do not update. Automatic mode measures possible side silhouettes from the original images/crops, and requires two distinct assets with closely matching symmetric thin profiles plus the existing circular-reference and neural-mesh symmetry gates. It fits the total height and projected upper/lower envelope; candidate interior geometry is inferred from a globally regularized neural cross-section. It normalizes the fitted rotational axis to world Z. This is not calibrated camera recovery, and the apparent side views may include shadows or perspective. A hidden foot ring is NOT reconstructed just because the object looks like a plate. Multi-view depth/texture fusion and explicit bottom feature fitting remain pending. Measured-scale, asymmetric, non-plain, tall, complex or unsupported objects retain the existing path. Reports distinguish two side assets used for constraints from analysis-only views. Original GLB remains saved.

## Optional SF3D local pack

Upstream: https://github.com/Stability-AI/stable-fast-3d . Read and accept applicable model license and review source before preparing a pack. CPU recommended for <32GB unified memory by upstream; CPU support still requires native dependency builds. The pack is optional, NOT bundled or verified in this commit. Provision once (on a connected development machine or copy a previously prepared pack for the same OS/architecture):
- Place a reviewed/pinned upstream checkout including its required native extensions and load/tets assets in FormaWorkspace/packs/sf3d/source.
- Prepare an isolated compatible Python environment in FormaWorkspace/packs/sf3d/.venv using upstream installation instructions, including texture baker and other required native libraries.
- Place licensed local config.yaml and model.safetensors in FormaWorkspace/packs/sf3d/weights. No model ID or remote URL is used by the worker.
- Verify the upstream runtime on the target Mac before enabling production use. The files-present probe does not guarantee native imports work.
- Automatic High chooses SF3D if files are present. Draft/Standard retain TripoSR unless SF3D is the only installed neural engine. Local failure falls back to installed TripoSR with reason recorded. No cloud fallback. CPU worker blocks normal Python outbound socket connections, which is not an OS sandbox. Test the full app with external network disabled.

Depth Anything V2/V3, Open3D, Hunyuan3D-2mv, SPAR3D and TRELLIS ports have not been integrated. The existing TripoSR and Blender workflow remains usable without provisioning SF3D. The full offline distribution, Rust and live MCP remain separate work.

## Test

Run unit tests and full frontend build. Generate a NEW Automatic High revision from freshly uploaded original references, inspect Geometry rebuilding and compare Clay original/refined. Test offline with existing TripoSR pack and optional SF3D pack separately; test missing-pack behavior, side fit rejection, nonrotational references, cancellation and Blender opening. Actual runtime and visual accuracy remain unverified.
