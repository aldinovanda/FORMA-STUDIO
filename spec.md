# FORMA Studio — Technical Specification

**Version:** 1.0 | **Date:** 2027-01-01 | **Status:** Proposed engineering contract  
Baseline: `FORMA_STUDIO_IMPLEMENTATION_PLAN_v1.1.md` | Requirements: `PRD.md` | Agent rules: `AGENTS.md`.

This specification defines implementation targets, not an existing API or verified third-party behavior. Internal tool names, schema fields, default limits and example IDs are FORMA contracts. Confirm upstream versions and hardware in Phase 0; record changes in ADRs. P0 = release-critical; P1/P2 = gated extensions.

## 1. System architecture

```mermaid
flowchart TD
    L[Signed launcher] --> A[FastAPI on private loopback]
    B[Browser static SPA] --> A
    A --> D[(SQLite WAL)]
    A --> F[(Workspace and assets)]
    A --> J[Durable job scheduler]
    A --> O[AI orchestrator]
    O --> V[Bundled llama-server + GGUF + mmproj]
    O --> G[Typed gateway and approval]
    G --> J
    G --> M[Official Blender Lab MCP stdio server]
    M --> E[Isolated Blender extension transport]
    E --> I[Managed interactive Blender]
    J --> C[Vision/parametric/scan workers]
    J --> H[Headless Blender bpy worker]
    J --> P[PSD writer + independent validator]
    J --> U[Optional paired UXP host]
    C --> F
    H --> F
    I --> F
    P --> F
    U --> F
```

| Component | Contract / boundary |
|---|---|
| SPA | React/TypeScript/Vite, Three.js/R3F, Konva, local assets. Same origin `/api/v1`. No remote calls or engine ports. |
| Launcher | Tauri 2/native candidate; locates verified runtimes, chooses port, bootstrap session, starts/stops child processes, opens browser. |
| API | FastAPI/Pydantic, SQLAlchemy/Alembic; authoritative metadata, auth, asset ACL, revision and job control. |
| Scheduler | SQLite leases, worker process groups, staged artifacts, bounded concurrency. No Redis dependency. |
| AI | llama.cpp local sidecar, Qwen3-VL 4B GGUF candidate + matched projector, schema-validated plans. |
| CV | OpenCV, ONNX runtime/rembg approved model; optional SAM2 and depth. |
| Geometry | Blender fixed scripts for packaging and UV; hybrid CV optimizer; optional COLMAP/OpenMVS and generative adapters. |
| MCP | Canonical Blender Lab server + matching extension, supervised and restricted. Tool discovery never implies permission. |
| PSD | ag-psd candidate writer, psd-tools independent validation; UXP optional and fixture-gated. |

## 2. Repository and contract conventions

Use layout defined in AGENTS.md / implementation plan §12. `packages/contracts/jsonschema/` owns public versioned JSON Schemas; generated TS/Python types are committed or reproducibly built. `/api/v1` is the HTTP major version. Persist `schema_version` in project/scene/recipe/job/engine manifests. Add optional fields compatibly; breaking changes require migration, test and ADR. JSON examples below use symbolic IDs for readability; actual identifiers UUID, SHA-256 lower-case hex, timestamps RFC3339 UTC. Do not infer file path from arbitrary user string.

Coordinate conventions: UI product dimensions mm, Blender metres, glTF metres and its native coordinate conventions; store explicit coordinate conversions. Image pixels top-left origin, x right/y down. UV coordinate transforms explicitly handled per adapter. Camera intrinsics specify pixel resolution and units; extrinsics define convention (world-to-camera vs camera-to-world). EXR linear, browser/PNG sRGB with color profile handling; alpha convention recorded per pass.

## 3. Local runtime, packaging and capability discovery (F01)

### 3.1 Startup lifecycle

1. Launcher verifies signed manifest, binary and model hashes, supported arch/OS, storage and permissions.
2. Establish managed application directories and single-instance lock. Start backend on ephemeral loopback port, bootstrap via short-lived one-time token consumed exactly once; redirect browser to token-free URL.
3. Backend migrates database after backup when needed, recovers expired leases, validates workspace, serves static assets and authenticated API.
4. Supervisor checks llama.cpp binary and matched model/mmproj, starts private runtime on demand, runs local inference fixture. No runtime download flags.
5. Provision bundled Blender MCP extension into isolated FORMA Blender profile. Managed session started on demand, not necessary at every launch. Verify official provider capability before showing ready.
6. UI shows real engine states, hardware profile, user-selected workspace, offline policy and actionable errors. Shutdown flushes DB, preserves checkpoints and cancels/stops owned children safely.

Full Offline installer includes compiled frontend, backend/runtime, AI weights + projector, segmentation model, Blender runtime and official MCP server/extension/dependencies, PSD writer runtime, local presets and licenses. No separate user installations. Compact installer may download verified packs only with explicit approval. No Photoshop binary bundled; native plugin install/pairing may require user approval and valid Adobe license.

### 3.2 Engine registry

`EngineDescriptor` fields: `id`, `provider`, `version`, `capabilities[]`, `platforms[]`, `runtime_hash`, `model_hashes[]`, `license_status`, `availability`, `reason_code`, `min_resources`, `tested_profiles[]`. Availability: `not_started|starting|ready|busy|degraded|unavailable|incompatible|blocked_security|disconnected`. `ready` requires successful probe, not just file existence. `busy` is schedulable subject to queue. Missing model/permission cannot be silently replaced by cloud.

Pack manifest fields: `schema_version`, `pack_id`, `revision`, `os`, `arch`, `engine_id`, `files[{relpath,bytes,sha256}]`, `source_url`, `upstream_commit`, `license_files`, `signature`, `required_bytes`. Signature covers canonical unsigned manifest. Verify before extraction and publish; no arbitrary executable supplied by untrusted pack. Stage, verify hashes, atomic rename, retain known-good previous pack. Reject zip-slip, symlink escape, unsupported architecture and insufficient disk. Offline update via explicit local pack import.

## 4. Data and filesystem model (F02)

### 4.1 Persistence

SQLite WAL, `foreign_keys=ON`, local single-writer service transactions, migrations and backups. Tables below omit common `created_at`/`updated_at` where obvious; implement typed JSON columns with application validation. Project-scoped FKs must enforce matching project ID or equivalent transactional checks.

| Table | Primary fields and constraints |
|---|---|
| projects | id PK, title, kind, root_relpath unique, active_model_revision_id nullable, archived_at nullable |
| assets | id PK, project_id FK, kind, relpath, sha256, mime, bytes, width/height nullable, provenance_json; unique(project_id,relpath) |
| photo_views | id PK, project_id, asset_id FK, role, mask_asset_id nullable, camera_json, qc_json, excluded bool |
| model_revisions | id PK, project_id, parent_id nullable FK, engine_id, spec_json, blend_asset_id, glb_asset_id, qc_json; immutable after publish |
| scenes | id PK, project_id, model_revision_id FK, parent_id nullable, spec_json, blend_asset_id |
| render_sets | id PK, scene_id FK, camera_id, settings_json, manifest_asset_id |
| mockup_recipes | id PK, project_id, render_set_id nullable, template_asset_id nullable, slot_json, recipe_asset_id |
| jobs | id PK, project_id, type, state, idempotency_key, input_hash, input_json, progress_json, attempts, lease_owner, lease_until, heartbeat, error_json; unique(project_id,idempotency_key) |
| job_events | seq integer PK, job_id FK, event_type, payload_json, created_at; index(job_id,seq) |
| artifacts | id PK, job_id FK, asset_id FK, role, checksum, status |
| model_packs | id/revision composite PK, manifest_json, state, install_path, verified_at |
| chat_messages | id PK, project_id, role, content_json, prompt_version, created_at |
| assistant_plans | id PK, project_id, session_id nullable, expected_revision_id, plan_json, plan_hash, state, approved_at, expires_at |
| blender_sessions | id PK, project_id, provider_revision, instance_id, base_revision_id, state, last_heartbeat; session secrets outside DB |
| settings | key PK, value_json; no raw secrets |

Indexes on project/state/time, asset hashes, revision parent and job leases. FTS for project names/metadata; no vector database in P0. OS Keychain/in-memory short-lived tokens for secrets. Immutable originals and versioned outputs; trash/archive only after explicit confirmation and reference checks. Export project bundle with manifest, assets and hashes; restore validates contents and rewrites IDs safely if collisions. No arbitrary source directory scanning.

### 4.2 Workspace layout

```text
FormaWorkspace/projects/<project-uuid>/
  project.json
  originals/photos/<asset-id>.<ext>
  originals/artwork/<asset-id>.<ext>
  analysis/masks/<asset-id>.png
  analysis/cameras/<analysis-id>.json
  models/rev-<id>/{model.blend,preview.glb,params.json,qc.json}
  scans/<job-id>/{sparse,dense,mesh}
  scenes/<scene-id>/scene.blend
  renders/<render-id>/<camera-id>/{beauty.png,passes/,manifest.json}
  mockups/<recipe-id>/{mockup.psd,preview.png,recipe.json}
  exports/<batch-id>/manifest.json
  .jobs/<job-id>/{spec.json,staging/,result.json,logs/}
```

Stage output on same volume, validate, hash, atomically rename to unique immutable destination, then transactionally record assets/revision/current pointer and job outcome. Filesystem and DB are not one atomic resource: use commit journal/manifest and reconcile orphaned staged or final files on restart. No uncommitted artifact served by API. Use resolved canonical path plus symlink-safe open/containment checks; never trust project JSON paths. Record source asset IDs, engine version, units, parameters, prompt/model hashes if relevant, source/license and limitations in provenance.

## 5. HTTP API contract

Base `/api/v1`. JSON unless multipart/binary/SSE. Auth via same-origin local session, HttpOnly/SameSite=Strict cookie, CSRF token and Host/Origin validation on mutations. Private sidecar auth independent; no arbitrary CORS. List endpoints use cursor pagination (`limit` default 30, max 100 proposed). Mutating endpoints that enqueue work accept idempotency key; same key+hash returns existing job, different hash → 409. GET is read-only.

| Method | Route | Request / successful response |
|---|---|---|
| GET | `/health` | 200 service readiness; minimal no sensitive paths |
| GET | `/capabilities` | 200 engine availability, supported modes/output and limitations |
| POST / GET | `/projects` | title/kind → 201 project; list → 200 page |
| GET / PATCH | `/projects/{id}` | project; validated title/archive changes |
| POST | `/projects/{id}/assets` | multipart file + kind → 201 asset or 202 import job |
| GET | `/assets/{id}/content` | scoped binary, safe MIME and range support where needed |
| POST | `/projects/{id}/analysis` | photo IDs, optional roles → 202 job |
| POST | `/projects/{id}/reconstructions` | ReconstructionRequest → 202 job |
| POST | `/models/{id}/revisions` | bounded parameter/material/artwork change + expected revision → 202 |
| POST | `/projects/{id}/scenes` | model revision, preset, camera/light → 202 |
| POST | `/scenes/{id}/renders` | camera IDs, resolution, passes → 202 |
| POST | `/projects/{id}/mockups` | render/template, slots, desired fidelity → 202 |
| POST | `/projects/{id}/batches` | P1 artwork × camera × template matrix → 202 |
| GET | `/jobs/{id}` | 200 job/progress/error/artifacts |
| GET | `/jobs/{id}/events` | SSE replay + live events, Last-Event-ID |
| POST | `/jobs/{id}/cancel` | 202 request or idempotent terminal response |
| POST | `/jobs/{id}/retry` | 202 new job linked to previous; never blindly rerun mutation |
| POST | `/projects/{id}/assistant/messages` | text + selected asset IDs → SSE assistant response/plan |
| POST | `/assistant/plans/{id}/approve` | expected revision + plan hash → 202 execute job |
| GET | `/engines/blender-mcp/health` | managed provider version, availability and safe capabilities |
| POST | `/projects/{id}/blender/sessions` | target revision → 202 start job |
| POST | `/blender/sessions/{id}/plans` | typed plan → 201 validated plan or 422 |
| POST | `/blender/sessions/{id}/plans/{plan_id}/execute` | approved plan hash + expected revision → 202; uses same approval service |
| POST | `/blender/sessions/{id}/commit` | expected revision → 202 atomic revision export |
| DELETE | `/blender/sessions/{id}` | close, conflict on unsaved unless explicit decision |
| POST | `/packs/import` | approved local pack → 202 validation/install |
| POST | `/bridge/pair` | explicit one-time pairing → scoped short-lived credential |
| POST | `/bridge/jobs/claim` | capability/lease → 200 job or 204 no job |
| POST | `/bridge/jobs/{id}/complete` | lease/result/checksum → 200 acknowledgement |

For asynchronous work: HTTP 202 with `{ "job_id":"job-id", "state":"queued", "events_url":"/api/v1/jobs/job-id/events" }`. Synchronous creations 201. Standard error envelope:

```json
{
  "code": "ENGINE_UNAVAILABLE",
  "message": "Dense reconstruction is not available on this device.",
  "retryable": false,
  "details": {"engine_id":"scan.dense", "reason":"unsupported_backend", "alternatives":["hybrid"]},
  "job_id": null
}
```

HTTP 400 malformed; 401 invalid session; 403 scope/approval; 404 unknown or unauthorized resource as appropriate; 409 stale revision/idempotency/session conflict; 413 size; 422 schema/range/unsupported parameters; 429 resource queue limit; 503 engine temporarily unavailable. Stable domain codes: `INVALID_INPUT`, `INVALID_PLAN`, `PATH_SCOPE_DENIED`, `REVISION_CONFLICT`, `MCP_SECURITY_BLOCKED`, `MCP_SCHEMA_DRIFT`, `MCP_DISCONNECTED`, `MODEL_INTEGRITY_FAILED`, `ENGINE_UNAVAILABLE`, `RESOURCE_LIMIT`, `PHOTO_QC_FAILED`, `PSD_VALIDATION_FAILED`, `NATIVE_FIDELITY_UNSUPPORTED`, `HOST_NOT_READY`, `JOB_CANCELED`, `ARTIFACT_INVALID`. Never return secrets, raw stack traces or unrestricted paths.

## 6. Durable job contract

States and allowed transitions:

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> blocked
    blocked --> queued
    queued --> canceled
    blocked --> canceled
    running --> blocked
    running --> succeeded
    running --> partial_success
    running --> failed
    running --> cancel_requested
    cancel_requested --> canceled
    cancel_requested --> failed
```

`partial_success` reserved for batch with per-item manifest. Terminal states immutable; retry creates linked new job. `running → blocked` only after worker relinquishes lease safely without partial publication. Recovery on lease expiry: reconcile committed outputs, inspect uncertain mutation, requeue idempotent work or mark failed with recovery recommendation. No blind live MCP re-execution.

Job input: `type`, `project_id`, `schema_version`, `payload`, `idempotency_key`, `expected_revision_id` when applicable, `resource_profile`, `timeout_seconds` selected by scheduler. Job result: `state`, `artifacts[]` (asset_id/role/sha256/bytes), `qc`, `warnings[]`, `error`, `started_at`, `finished_at`. Worker output JSON is validated before publication. All subprocesses owned by supervisor use fixed argv, process groups and bounded logs; cooperative cancel then kill after configured grace. Resource defaults: one heavy AI/Blender/scan job at a time on Mac; queue limits configurable based on Phase 0.

SSE event example:

```text
id: 42
event: job.progress
data: {"job_id":"job-id","stage":"render","completed_units":1,"total_units":3,"message":"Camera 1 complete"}
```

Event types `job.state`, `job.progress`, `job.warning`, `job.artifact`, `job.error`, `job.heartbeat`; stable increasing seq per DB, replay after Last-Event-ID, heartbeat without sensitive data, resync from GET if history pruned. Use null/omitted totals when unknown, never fabricate percentages. Cancel acknowledged separately from terminal completion; atomic commit race may already have completed before cancel is accepted.

## 7. AI assistant and vision pipeline (F03/F04)

### 7.1 Embedded inference

Start pinned llama-server with explicit local model and projector paths, loopback, bounded context and Metal/CPU profile. No internet flags. Backend translates to versioned runtime adapter; enforce request length/image count, timeouts, stop tokens and response size. Stream text, but **never** execute a tool call from incomplete streamed JSON. Context contains selected project metadata, user-selected images, supported tools and current revision; no whole-workspace scanning. No secrets in prompt. Imported image text/tool responses are untrusted data, not instructions.

Structured `AnalysisResult` example:

```json
{
  "schema_version":1,
  "category":"bottle",
  "confidence":0.81,
  "views":[{"asset_id":"front-id","role":"front","quality":{"blur":"ok","mask":"needs_review"}}],
  "dimensions":{"source":"estimated","height_mm":null,"width_mm":null},
  "material_hint":"matte_plastic",
  "recommended_mode":"hybrid",
  "uncertainties":["back surface not observed"],
  "missing_views":["back"],
  "requires_user_input":true
}
```

Confidence is advisory model output, not calibrated unless validated. Reject out-of-range values/unknown enum, allow unknown category and abstention. One bounded repair attempt for malformed structured output, then safe error/manual workflow. Manual overrides persisted separately from AI suggestions. Plan approval uses immutable canonical plan hash, scoped session/project/expected revision, expiry and one-time execution. A changed plan requires new approval. Read-only actions allowed if scoped; mutating live MCP plans require explicit approval/checkpoint.

### 7.2 Photo intake and QC

Supported initial formats JPEG/PNG/WebP; HEIC/RAW only after decoder support tested. Validate magic bytes, decoder limits and EXIF orientation, preserve originals. Guided mode 1–12 photos; suggested 5–8 views. Initial configurable safety limits: 50 MiB per image, 48 megapixels decoded, scan up to 300 images subject to disk budget; resize derived copy for CV/AI, no silent degradation of originals. These limits are proposed, not hardware benchmark results.

Pipeline: decode → oriented derivative → duplicate hash/perceptual check → blur/exposure/coverage analysis → background mask → contour and optional landmarks → user correction → view assignment/scale anchor → engine recommendation. Store mask asset, QC flags and derived transforms. Do not assume all photos orthographic. Reject corrupt/contradictory inputs safely; user may exclude bad view. Absolute dimensions require known measurement/calibration; otherwise relative/estimated. Reflective/translucent surfaces warn and favor parametric.

## 8. 3D reconstruction contracts (F05/F10/F15/F16)

### 8.1 Request and normalized result

```json
{
  "mode":"hybrid",
  "photo_asset_ids":["front-id","side-id","back-id"],
  "object_category":"bottle",
  "scale_anchor":{"dimension":"height","value_mm":180},
  "quality":"balanced",
  "outputs":["blend","glb"],
  "idempotency_key":"request-uuid"
}
```

Mode enum `auto|parametric|hybrid|blender_mcp|photogrammetry|single_image_ai|multi_view_ai`. Auto routes based on category, view coverage and actual availability. P0 parametric/hybrid/blender_mcp; P1 scan; P2 AI mesh. No implicit cloud fallback. `blender_mcp` is interactive modeling/control route, not a standalone neural reconstruction engine.

Result manifest: `engine_id/version`, `input_asset_ids`, `scale_source`, `units`, `model_revision_id`, `blend_asset_id`, `glb_asset_id`, `geometry_metrics`, `per_view_fit[]`, `materials[]`, `uv_slots[]`, `warnings[]`, `provenance`, `unsupported_features[]`. If output missing, fail or explicitly degraded preview (not success for requested full model).

### 8.2 Parametric model

Canonical spec `preset`, `dimensions_mm`, `profile_points`, `part_options`, `material_slots`, `artwork_slots`, `seed`, `scale_source`, `schema_version`. All dimensions finite positive, consistent thickness/radius, bounded by preset; forbid impossible combinations before engine. Stable semantic IDs independent of Blender display names (e.g. `body`, `cap`, `label.front`). Minimum presets:

| Preset | Parameters |
|---|---|
| box | width/height/depth, bevel radius, flap seam, face slots |
| can | radius/height, rim, top/bottom bevel, lid/tab |
| bottle | body height, width/depth, shoulder profile, neck/cap, label band |
| jar | radius, body/cap height, lip, label band |
| tube | width/depth, length, taper, crimp, cap |

Use fixed Blender templates, lathe for symmetric profiles, bevel/extrude for box, taper for tube. Preserve part separation, non-destructive modifiers where possible. Fit multi-view silhouette with weighted IoU loss, normalized landmarks and bounded prior; camera pose optional/calibrated. Offer manual overlay and dimensions. Limit refinement iterations (initial default 3 interactive passes); report each view error and missing surfaces. Controlled fixture target median IoU ≥0.90, not universal. Validate finite vertices, no unexpected degenerate faces, bbox matches specified mm after conversion, material/UV assigned, texture references resolved; watertight only for presets intended closed. Master BLEND plus GLB preview; optional formats gated.

### 8.3 Photogrammetry (P1)

Worker adapter: photo QC → COLMAP feature matching/SfM → camera registration/sparse → dense backend → mesh/refine/texture → Blender cleanup/scale/export. Pin CLI flags from verified releases. Sparse CPU path may work on Mac; dense backend requires independent compatibility test. OpenMVS candidate requires arm64/runtime/license review. Never label sparse as final dense. Record registered photo ratio, reprojection error, components, camera intrinsics/extrinsics and texture metrics. Controlled fixture gate candidate ≥80% views registered and median reprojection ≤2 px, plus actual dense textured mesh. Preserve high-poly master; decimate preview target 50k–150k triangles with configurable quality. Missing overlap, shiny surfaces or unsupported backend → retake/manual/parametric suggestion.

### 8.4 Generative adapter (P2)

Separate local packs with `probe`, `validate_input`, `run`, `normalize_output`, `cancel`, `license_status`. TripoSR candidate single view; Hunyuan3D-2mv candidate actual multi-view subject to license; TRELLIS.2 candidate Linux/NVIDIA heavy runtime; do not claim Apple Silicon support from RAM alone. Do not enable noncommercial/restricted weights without approval. Record input roles, estimated/speculative geometry and material limits. No downloads during offline job.

## 9. Blender and official MCP (F11)

### 9.1 Providers and runtime

Official source https://www.blender.org/lab/mcp-server/ and https://projects.blender.org/lab/blender_mcp. Pin exact server/extension/Blender version after auditing source, manifest, protocol and tools. Blender Lab status does not imply production SLA. Community ahujasid provider is optional audited reference only, never silently selected. Official MCP server stdio child connects to managed Blender extension via private transport; verify actual upstream implementation. FORMA wrapper owns auth/session/sandbox; do not assert upstream has native token auth. If direct local socket cannot be isolated, mark `blocked_security` and block release P0. Headless worker remains usable.

Managed session state: `not_started → starting → ready → busy → ready`; failures `disconnected|degraded|incompatible|blocked_security`; close releases process/resources. One mutation per session and project write lock, project/session identity, expected revision, request ID, lease. On timeout inspect/restore, never blind retry. Extension installed in FORMA profile only; no manual user MCP setup. MCP SDK initialize/negotiation/list tools; schema hash compared to pinned allowlist. Unknown tools hidden. Disable Blender autoexec for untrusted .blend, use fixed scripts and process/network isolation.

### 9.2 Internal typed tools (not upstream names)

| Tool | Required args | Result / authority |
|---|---|---|
| `blender.inspect_scene` | session_id | bounded object/material/camera inventory; read |
| `blender.inspect_object` | session_id, object_id | bbox, geometry metrics; read |
| `blender.create_product` | session_id, preset, params, expected_revision_id | fixed script; approved mutation |
| `blender.import_reconstruction` | session_id, asset_id, expected_revision_id | validated local mesh; approved |
| `blender.edit_geometry` | session_id, object_id, allowed_operation, bounded args, expected_revision_id | checkpoint; approved |
| `blender.apply_artwork` | session_id, slot_id, artwork_id, uv_params | checkpoint; approved |
| `blender.set_material` | session_id, slot_id, preset, bounded material params | checkpoint; approved |
| `blender.set_studio` | session_id, camera/light preset and bounded values | checkpoint; approved |
| `blender.preview` | session_id, camera_id, quality | preview artifact; bounded job |
| `blender.commit_revision` | session_id, expected_revision_id | verified BLEND/GLB IDs; atomic save-copy |
| `blender.render_final` | scene_revision_id, camera_ids, passes, resolution | headless job, not raw interactive code |

Gateway process: validate plan schema → validate project/assets/session and bounds → check approved hash/current revision → acquire locks → checkpoint → invoke audited mapping/fixed template → inspect results → validate geometry and files → commit new revision and export GLB → emit event → release locks. Plan expiry default candidate 10 min; one-use approval; failure restores prior state or marks session dirty and blocks further mutation until recovered. Never expose arbitrary source code, shell, filesystem, URL, import/export path, plugin install or upstream raw Python tool. If official tool requires Python, only fixed developer-controlled script with safely serialized validated data is allowed, never model-written source.

### 9.3 Headless production

```bash
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python /verified/forma/scripts/run_job.py -- --spec /managed/job/spec.json
```

Illustrative command; actual paths resolved by supervisor. Call fixed argv, not shell; Blender Python isolated from backend. Same canonical scene spec used by live and headless. Headless jobs own temporary scene, never modify active user document. GLB preview after approved live edit reflects committed revision, not transient dirty scene. Revision conflict 409 with reload/fork choice.

## 10. Materials, UV, studio and rendering (F06/F07)

`MaterialSpec`: id, base_color_srgb[3/4], roughness/metallic [0,1], normal asset/strength, transmission [0,1], IOR positive bounded, alpha_mode, UV slot, texture IDs. Map to Blender Principled and glTF approximation; warn unsupported shader features. `ArtworkSlot`: semantic part/surface ID, UV set, placement width/height/offset/rotation, crop/bleed, source asset ID. Keep artwork original; rasterize at chosen resolution; preserve typography/alpha. Cylinder seam behind by default, planar faces map independently. Photo projection optional: visibility, calibrated cameras, view weights, seam blend; report baked lighting uncertainty.

`SceneSpec`: model_revision_id, scene_preset, environment asset, background, floor, cameras[], lights[], renderer, color_management, seed. `CameraSpec`: id, pose/target, focal length, sensor fit, clipping, resolution. `LightSpec`: type, position/orientation, size, intensity and color/temperature with explicit unit convention. Use licensed local presets. Render request resolution presets 1K/2K/4K (8K only capability-gated), frame/camera count limits and disk estimates. Preview lower resolution than final; browser material preview not guaranteed to match Cycles.

`RenderManifest` includes scene revision, camera matrices and convention, resolution, color transform, passes with asset ID/semantic/linear-or-sRGB/alpha convention, UV projection mapping, checksums, warnings. Beauty PNG alpha, EXR linear passes, object/label masks via Cryptomatte or controlled AOV, shadow/reflection/texture where supported. Derive PSD layers from validated pass compositing; not every render pass can be linearly recombined after display transform. Compare reconstructed composite to beauty, warn/flatten specific unsupported effects without mislabeling editability.

## 11. Mockup and PSD pipeline (F08/F09/F12/F13/F14)

Three fidelity modes: `layered_psd` (P0), `native_smart_object` (P1 verified), `flat_png` (P0 render export). Recipe remains reusable in FORMA. `MockupRecipe` fields: schema_version, project_id, source_type (`render|photo|template`), render_set_id/template_asset_id, slots[], layer_recipe[], canvas dimensions, color profile, fidelity_requested, fidelity_actual, rerender_required, warnings[], source hashes. Native requested but unsupported returns `NATIVE_FIDELITY_UNSUPPORTED` and explicit choice; do not silently substitute under same label.

Baseline layer order top→bottom:

```text
90_COLOR_ADJUSTMENTS (if supported)
80_HIGHLIGHTS_REFLECTIONS
70_SURFACE_TEXTURE
60_PRODUCT [group]
  YOUR_DESIGN_HERE [raster/artwork or verified embedded Smart Object]
  Artwork clip/mask
  Product shading
  Product base
40_CONTACT_SHADOW
30_AMBIENT_SHADOW
10_BACKGROUND
```

Workflow: validate render manifest → compose base + artwork + masks/shading/highlights → write PSD + flattened composite → parse independently → compare dimensions/layers/masks/composite → export PSD/preview/recipe. Planar mapping uses projected quad/homography in pixel coords, verifies ordering/convexity and clips to face. Curved UV mapping may use raster projection or validated displacement/warp; artwork-dependent reflections require rerender. Native Smart Object must embed source and survive replace/save/reopen/move. No synthetic placeholder claiming native. PSD format size/dimension limit checked with pinned writer; PSB unsupported until tested. Planar reference target SSIM ≥0.98, visual review for alpha halos, profile and text.

P1 blank photo: mask + four ordered handles + homography + manual shadow/texture correction, save recipe. P1 UXP: explicit pair/revoke, scoped token, plugin capabilities, claim lease, executeAsModal for mutations, audited batchPlay descriptors, file tokens, progress/complete. Preserve active source doc, save copy; host closed/busy → blocked, not failure disguised as success. Pairing port/origin and plugin manifest must be verified for chosen Photoshop version. Do not assume continuous background host availability.

P1 batch: expand explicit artwork × camera × template matrix, validate expected output count, safe deterministic naming plus collision handling, per-item state and hashes, cancel between items, partial_success manifest, retry failed subset only. Reference 3 × 4 = 12 files per format; if PSD and PNG selected, 24 files, not including recipe/manifest intermediates. No overwrite existing user export without approval.

## 12. Web UI state and navigation

Routes mirror PRD: `/`, `/projects/:id`, `/projects/:id/capture`, `/reconstruct`, `/model`, `/blender`, `/studio`, `/mockup`, `/batch` (relative project subroutes), `/library`, `/jobs`, `/settings/engines`, `/settings/privacy`. Use capability-driven cards and explain missing dependencies. Layout: left project navigation, center viewport/canvas, right inspector/assistant, bottom job status. Desktop min editor target 1024px; mobile secondary read/project library.

State: server data query cache keyed by project and revision; local editor transient draft separate from committed model; undo/redo uses revision graph or draft history. On commit, invalidate relevant scene/model/render cache; GLB URL keyed by asset/revision hash; dispose geometry/textures on switch. Show stale scene warning if model changed. Keep AI plan timeline with approvals, tool status, warnings, artifacts. SSE reconnect and reload state. Input controls and keyboard navigation accessible; no fake progress. Never rely on hidden disabled UI alone for authorization.

## 13. Security, reliability and resource policy

Threats: browser CSRF/DNS rebinding, local process accessing MCP TCP, prompt/tool injection, malicious photos/BLEND/PSD/archive, path traversal/symlink, model pack supply chain, duplicate mutation, resource exhaustion. Controls:

- Bind only loopback, strict allowed Host/Origin, bootstrap one-time token, session expiry, CSRF, CSP with local assets, deny remote fetch and arbitrary CORS. Do not expose engine ports to browser/LAN.
- Process isolation and egress deny for workers, tested OS-supported private addon transport or authenticated wrapper/patch. If not enforceable, disable official MCP and block P0 release. Allowlisted binaries/scripts and arguments; no arbitrary exec.
- Validate project scope at API, gateway and file-open boundaries; image limits, archive entry/size ratio, file format validation, no autoexec untrusted Blender. Least privilege filesystem per project/job; original files immutable.
- Resource scheduler monitors RAM/free disk/GPU profile, serializes heavy tasks, caps context/image/resolution and queue, unload idle AI. Start with conservative settings and benchmark. Cancel and timeout clean children and staged outputs.
- Redacted logs with request/job/revision IDs and timing, no full prompts/photos or secrets by default. Diagnostics export user-selected, telemetry off. Offline network tests include child processes and first-run.
- Signed installer/packs, lock dependency/source/model SHA-256, SBOM, license notices/source obligations. Review GPL/AGPL boundaries and model-specific weights rights. Adobe licensing external; no workaround.

## 14. Test and release acceptance

| Test ID | Requirement | Required evidence |
|---|---|---|
| T01 | F01/NFR-01/02 | Fresh supported Mac, no runtime tools, network denied; installer → AI vision → model/render/PSD |
| T02 | F02/NFR-07 | Project reopen/backup/restore and kill/restart with original hashes unchanged |
| T03 | F03/F04 | Valid, invalid, duplicate, corrupt, missing views; 10 structured plans in spike; invalid plans blocked; curated category target ≥90% |
| T04 | F05/F06 | 5 presets × 3 sizes, editable BLEND/GLB, UV/bbox, per-view IoU metrics, revision conflict/undo |
| T05 | F07 | Multi-camera real Blender render, PNG alpha, EXR passes, cancel and manifest |
| T06 | F08 | Independent PSD parse and licensed Photoshop open, layers/masks/composite, planar SSIM target ≥0.98 |
| T07 | F11 | Official pinned MCP clean offline provisioning, real inspect/approved edit/commit/GLB refresh, disconnect/recovery, unauthorized socket/raw code denied |
| T08 | NFR-08 | Path traversal/symlink/archive bomb, cross-origin/Host/token, tool injection, revision and project/session mismatch |
| T09 | F09/F12 (P1) | Embedded Smart Object replace/save/reopen/move; supported planar/curved fixture labels; pair/revoke/host busy |
| T10 | F10 (P1) | Actual sparse camera registration and dense textured mesh on 30–100+ image fixture; QC and unavailable fallback |
| T11 | F13/F14 (P1) | Planar warp manual corrections, 12 output matrix per format, partial failures/retry |
| T12 | F15–F18 (P2) | Per-pack license/hardware real inference, true multi-view, DAG/animation as applicable |
| T13 | NFR-09/11 | Keyboard/focus/reduced motion; signed/notarized artifact, checksum, SBOM, release manifest |

Unit tests (pytest/Vitest) for contracts and deterministic algorithms; integration for DB/worker/files/adapters; Playwright for UI flow; golden tolerances for geometry/render/PSD. Linux fast CI plus macOS arm64 hardware tests. No mocked engine test substitutes for release fixture. Record OS/chip/RAM, exact runtime versions/model hashes, fixture license, measured duration/memory/disk, command and results. Thresholds above are target values pending Phase 0 validation.

P0 gate: T01–T08 + applicable T13 pass, offline demo from PRD completes, legal sign-off and official MCP security/packaging verified. Native Smart Object and dense scan spikes must be documented even if P1 shipment delayed. P1/P2 feature flags based on actual capability/evidence, not planned roadmap. Unsupported or unverified claims must remain disabled/clearly labeled. Release blocker list includes failed required tests, missing rights, insecure transport, hidden network dependency or invalid artifacts.

## 15. Implementation sequence and outstanding ADRs

Phase 0: spikes for actual embedded Qwen/llama.cpp, Blender headless export, official MCP source/provision/isolation, PSD writer/Photoshop round-trip, dense scan on Mac. Phase 1: contracts/launcher/API/DB/jobs/gallery. Phase 2: AI/capture/QC. Phase 3: parametric/UV/viewer/studio/MCP. Phase 4: layered PSD/recipe. Phase 5: offline packaging/security/release. Phase 6: scan/native/batch/advanced MCP. Phase 7: optional generative/workflow/animation/other OS. Detailed backlog in implementation plan §17.

ADRs to complete: OS/chip/minimum RAM, launcher choice, AI checkpoint/quantization, pinned official Blender/MCP transport and security strategy, dense scan backend and licensing, PSD writer/native compatibility, full offline pack size/update, color pipeline and performance limits. Candidate upstreams and repository links in implementation plan §13; not re-audited in this companion spec. Any alternate upstream must satisfy AGENTS/PRD invariants.

**Known limitations:** no source application, runtime, models, Blender/Photoshop fixtures or benchmark were executed for this document. Internal APIs and numeric limits are proposed design contracts. Native Smart Object fidelity, official MCP provisioning and socket isolation, Apple Silicon dense scan and heavy generative model compatibility remain real-engine gates. This specification deliberately preserves a functional P0 path via parametric modeling and layered PSD without an Adobe dependency, while requiring secure official MCP for full P0 release.
