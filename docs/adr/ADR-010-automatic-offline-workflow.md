# ADR-010 — Automatic local reconstruction vertical slice

Status: implemented; target-host integration tests pending. This is an incremental change, not completion of the FORMA V2 master specification.

## Workflow

Capture → upload one or several images → quality → Generate 3D (optionally open Blender automatically). Automatic is default. The existing advanced reconstruction modes remain available. The job evaluates up to 12 selected references, omits detected sheet originals when candidate crops are included, and reports exclusion. Candidate splitting can be wrong for disconnected objects: use the original in manual single-image mode when necessary.

A local llama-server, when configured with matching GGUF and mmproj, receives a bounded numbered image sheet on loopback only. Its uncalibrated semantic analysis and preferred reference are advisory; deterministic QC prevents selection of a poor mask over a usable one. The dedicated vision process exits before TripoSR. If unavailable, deterministic QC selects the reference and reports the limitation. This path does not invent calibrated camera poses, use cloud services, or silently substitute a template. Confirmed front/right/top images are fused using the existing experimental visual hull (no interior reconstruction). Otherwise the current TripoSR engine consumes one selected image and other references affect analysis only. Genuine arbitrary-view neural fusion remains unavailable.

Draft/Standard/High change TripoSR marching-cubes resolution and local refinement pass count; hull quality changes voxel density. Higher density is not proof of accuracy. Automatic mode preserves imported topology/materials, protects sharp edges and open boundaries during bounded smoothing, rejects bounds drift or degenerate-face regression, and retains the original GLB as a separate project asset. It does not perform reference-calibrated iterative geometry fitting. Manual modes remain available. Preview render comparison remains unaligned and is labeled needs review.

TripoSR cancellation is checked during the child process; no cloud fallback. Local VLM HTTP inference has a bounded timeout rather than immediate cancellation. Local runtime/weights are required. Rust migration, production MCP security and execution, semantic component fitting, full multi-view camera/depth fusion, Photoshop improvements and self-contained offline installer remain incomplete. Do not claim full V2 acceptance.

## Test locally

Run npm --prefix apps/web run build, ./scripts/verify/unit and integration tests from the existing checkout. Test a single image, a contact sheet, three confirmed views, missing local vision pack, missing TripoSR, cancellation and exact revision opening in Blender. Compare original source GLB against refined GLB in Blender; inspect cavities, sharp features, materials and thin walls. Test with multiple object classes, not just plates. Verify offline with external network disabled after local model packs are installed.
