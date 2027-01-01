# ADR-009: Experimental v2 reconstruction and studio workspace

Status: implemented on an isolated development branch; native runtime verification pending.

## Rationale

The original single-image path only consumed the first reference. Aspect ratio was incorrectly used as semantic classification and a fixed height was applied even to thin objects. The new workflow explicitly selects source views, distinguishes relative and measured scale, and reports measured mesh properties rather than claiming a clean mesh from a preset.

## New API contract

POST /api/v1/projects/{project_id}/reconstructions accepts mode orthographic_hull and an orthographic_views map with front, right and top photo IDs. Each must be distinct and belong to the current project. Users must confirm orthographic camera orientation. Quality fast/balanced/high sets the longest grid dimension to 48/72/96. The mode intersects three normalized silhouettes, exports bounded shared-vertex surface quads, and hands the mesh to Blender headless. This is **not** photogrammetry, calibrated camera recovery, neural multi-view, or CAD. No UV or texture recovery is claimed. A visual hull cannot recover hidden concavity or interior surfaces. Source masks, proportions and view orientation require review. The new UI selects a single explicit photo for TripoSR.

Relative workspace scale normalizes the longest dimension to approximately 180 mm. A measured scale anchor can use width, height, depth or horizontal maximum diameter. The latter is only appropriate for an object with a circular horizontal profile. A relative model is not physically measured. Base-mesh geometry counts do not represent the final evaluated subdivision mesh. Reference QA compares unaligned images and must not be interpreted as verified accuracy.

## Local test instructions

From the existing repository with local runtime/model folders preserved:

1. Stop the dev server, save local changes and back up FormaWorkspace.
2. git fetch origin
3. git switch --track origin/upgrade/forma-v2 (first time only); later git pull --ff-only
4. npm --prefix apps/web ci --prefer-offline (only if dependencies are not already present)
5. npm --prefix apps/web run build
6. If SciPy is missing, install the declared Python dependencies using the existing environment/package cache: uv pip install --python .venv/bin/python -e . --offline. Without a complete cache this developer step needs an explicit network setup. This does not create a full offline distribution.
7. ./scripts/verify/unit
8. ./scripts/verify/security
9. ./scripts/verify/integration
10. ./scripts/dev/start and open http://127.0.0.1:17860.

Test TripoSR on a standalone reference, then on a selected crop from a contact sheet. Compare the mesh in Blender against the original using front/right/top views. For hull testing, use three uncropped, correctly oriented orthographic silhouettes of the same object with clear background and margin; top view front edge at bottom. Inspect geometry, non-manifold edges, dimensions, materials and render preview. Use Generate 3D & Open in Blender from Capture or Reconstruction to run the durable reconstruction job and automatically open the exact generated revision. Open references only is explicitly manual and never generates geometry. If GUI launch fails, the generated revision stays available in the Model tab. Each launch uses a unique editable copy.

The Blender process now generates preview PNG for imported mesh actions, has bounded cleanup after timeouts, and reports actual UV/bake status. Browser uses on-demand rendering and disposes GPU resources when switching models. Full build, end-to-end Blender, inference, screenshots, performance benchmarks and Photoshop validation must be run on the target host. Rust migration, live MCP execution, neural multi-view and native Smart Object are not completed by this ADR.
