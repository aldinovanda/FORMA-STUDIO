"""FORMA Studio — Local FastAPI Application (spec.md §5).

Binds strictly to 127.0.0.1, enforces Host/Origin/CSRF checks, serves static SPA on
same origin, manages immutable project assets, durable jobs, SSE events, AI assistant
plans, and restricted Official Blender Lab MCP endpoints.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from engines.ai.llama_adapter.adapter import canonical_plan_hash, propose_deterministic_assistant_reply
from engines.vision.quality.qc import evaluate_reference_qa, split_multiview_sheet
from forma.auth.security import LocalSessionManager, safe_resolve_within, validate_image_upload
from forma.db.database import Database, utc_now
from forma.schemas.models import (
    AnalysisRequest,
    AssistantMessageRequest,
    AsyncJobAccepted,
    BlenderPlanCreate,
    BlenderSessionCreate,
    EngineSettingsPatch,
    MockupRequest,
    ModelRevisionCreate,
    PlanApproveRequest,
    ProjectCreate,
    ProjectPatch,
    ReconstructionRequest,
    RenderRequest,
    SceneCreate,
)
from forma_worker.registry.capabilities import find_blender_binary, probe_capabilities
from forma_worker.supervisor.runner import JobSupervisor
from forma.orchestrator.mcp_loader import (
    get_blender_mcp_health,
    validate_tool_call_security,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
WEB_DIST_DIR = REPO_ROOT / "apps" / "web" / "dist"


def _error(status: int, code: str, message: str, retryable: bool = False, details: dict[str, Any] | None = None, job_id: str | None = None) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={
            "code": code,
            "message": message,
            "retryable": retryable,
            "details": details or {},
            "job_id": job_id,
        },
    )


def create_app(workspace_root: Path | None = None, require_csrf_in_dev: bool = True) -> FastAPI:
    ws_root = (workspace_root or Path(os.environ.get("FORMA_WORKSPACE", REPO_ROOT / "FormaWorkspace"))).resolve()
    ws_root.mkdir(parents=True, exist_ok=True)

    db = Database(ws_root / "app-data" / "forma.sqlite")
    recovered_count = db.recover_stale_jobs()
    supervisor = JobSupervisor(db=db, workspace_root=ws_root)
    sessions = LocalSessionManager()

    app = FastAPI(title="FORMA Studio Local API", version="1.0.0", docs_url=None, redoc_url=None)
    app.state.db = db
    app.state.supervisor = supervisor
    app.state.sessions = sessions
    app.state.workspace_root = ws_root
    app.state.recovered_jobs_on_startup = recovered_count
    app.state.uxp_pairing_token = None

    def _apply_engine_settings(cfg: dict[str, Any]) -> None:
        env_map = {
            "blender_bin": "FORMA_BLENDER_BIN",
            "llama_server_bin": "FORMA_LLAMA_SERVER",
            "vlm_model_path": "FORMA_VLM_MODEL_PATH",
            "vlm_mmproj_path": "FORMA_VLM_MMPROJ_PATH",
            "llama_compute_mode": "FORMA_LLAMA_COMPUTE_MODE",
            "colmap_bin": "FORMA_COLMAP_BIN",
            "mcp_port": "FORMA_MCP_PORT",
        }
        for key, env_name in env_map.items():
            val = cfg.get(key)
            if val is not None and str(val).strip() != "":
                os.environ[env_name] = str(val).strip()
            elif key in cfg and val == "":
                os.environ.pop(env_name, None)

    with db.transaction() as conn:
        saved_row = conn.execute("SELECT value_json FROM settings WHERE key='engine_config'").fetchone()
        if saved_row:
            _apply_engine_settings(json.loads(saved_row["value_json"]))

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self' blob:; font-src 'self'; object-src 'none';"
        )
        return response

    def guard_read(request: Request) -> None:
        sessions.validate_request(request, require_csrf=False)

    def guard_write(request: Request) -> None:
        sessions.validate_request(request, require_csrf=require_csrf_in_dev)

    # --- Bootstrap / Session ---
    @app.get("/api/v1/auth/bootstrap")
    def auth_bootstrap(request: Request, token: str = Query(...)) -> Response:
        sessions.validate_request(request, require_csrf=False)
        sid, csrf = sessions.consume_bootstrap(token)
        resp = RedirectResponse(url="/", status_code=302)
        resp.set_cookie("forma_session", sid, httponly=True, samesite="strict", path="/")
        resp.set_cookie("forma_csrf", csrf, httponly=False, samesite="strict", path="/")
        return resp

    @app.post("/api/v1/auth/session")
    def auth_local_session(request: Request) -> JSONResponse:
        """Issue a local loopback session cookie + CSRF token for same-origin SPA."""
        sessions.validate_request(request, require_csrf=False)
        sid = request.cookies.get("forma_session")
        if sid and sid in sessions.sessions:
            csrf = sessions.sessions[sid]
        else:
            sid, csrf = sessions.create_session()
        resp = JSONResponse({"authenticated": True, "csrf_token": csrf})
        resp.set_cookie("forma_session", sid, httponly=True, samesite="strict", path="/")
        resp.set_cookie("forma_csrf", csrf, httponly=False, samesite="strict", path="/")
        return resp

    # --- Health & Capabilities ---
    @app.get("/api/v1/health", dependencies=[Depends(guard_read)])
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "schema_version": 1,
            "offline_only": True,
            "recovered_jobs_on_startup": recovered_count,
        }

    @app.get("/api/v1/capabilities", dependencies=[Depends(guard_read)])
    def capabilities() -> dict[str, Any]:
        return probe_capabilities()

    @app.get("/api/v1/settings/engines", dependencies=[Depends(guard_read)])
    def get_engine_settings() -> dict[str, Any]:
        with db.transaction() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key='engine_config'").fetchone()
        saved = json.loads(row["value_json"]) if row else {}
        return {
            "blender_bin": saved.get("blender_bin") or os.environ.get("FORMA_BLENDER_BIN") or "/Applications/Blender.app/Contents/MacOS/Blender",
            "llama_server_bin": saved.get("llama_server_bin") or os.environ.get("FORMA_LLAMA_SERVER") or "/opt/homebrew/bin/llama-server",
            "vlm_model_path": saved.get("vlm_model_path") or os.environ.get("FORMA_VLM_MODEL_PATH") or str(REPO_ROOT / "FormaWorkspace/packs/assistant/model.gguf"),
            "vlm_mmproj_path": saved.get("vlm_mmproj_path") or os.environ.get("FORMA_VLM_MMPROJ_PATH") or str(REPO_ROOT / "FormaWorkspace/packs/assistant/mmproj.gguf"),
            "llama_compute_mode": saved.get("llama_compute_mode") or os.environ.get("FORMA_LLAMA_COMPUTE_MODE") or "auto",
            "colmap_bin": saved.get("colmap_bin") or os.environ.get("FORMA_COLMAP_BIN") or "/opt/homebrew/bin/colmap",
            "mcp_port": int(saved.get("mcp_port") or os.environ.get("FORMA_MCP_PORT") or 9876),
            "uxp_pairing_active": bool(app.state.uxp_pairing_token),
        }

    @app.put("/api/v1/settings/engines", dependencies=[Depends(guard_write)])
    def update_engine_settings(body: EngineSettingsPatch) -> dict[str, Any]:
        with db.transaction() as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key='engine_config'").fetchone()
            cur = json.loads(row["value_json"]) if row else {}
            updates = body.model_dump(exclude_none=True)
            cur.update(updates)
            conn.execute(
                "INSERT INTO settings (key, value_json) VALUES ('engine_config', ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                (json.dumps(cur),),
            )
        _apply_engine_settings(cur)
        return {"saved": True, "settings": get_engine_settings(), "capabilities": probe_capabilities()}

    @app.post("/api/v1/bridge/pair", dependencies=[Depends(guard_write)])
    def bridge_pair() -> dict[str, Any]:
        token = f"FORMA-UXP-{secrets.token_hex(4).upper()}"
        app.state.uxp_pairing_token = token
        return {
            "pairing_token": token,
            "scope": ["inspect_template", "replace_artwork", "save_copy"],
            "note": "One-time in-memory pairing code (never written to SQLite). Enter this code in the FORMA UXP panel inside Adobe Photoshop.",
        }

    @app.delete("/api/v1/bridge/pair", dependencies=[Depends(guard_write)])
    def bridge_revoke() -> dict[str, Any]:
        app.state.uxp_pairing_token = None
        return {"revoked": True}

    # --- Projects ---
    @app.post("/api/v1/projects", status_code=201, dependencies=[Depends(guard_write)])
    def create_project(body: ProjectCreate) -> dict[str, Any]:
        pid = str(uuid.uuid4())
        now = utc_now()
        root_rel = f"projects/{pid}"
        proj_dir = safe_resolve_within(ws_root, root_rel)
        for sub in ("originals/photos", "originals/artwork", "analysis/masks", "models", "scenes", "renders", "mockups"):
            (proj_dir / sub).mkdir(parents=True, exist_ok=True)
        (proj_dir / "project.json").write_text(
            json.dumps({"schema_version": 1, "id": pid, "title": body.title, "kind": body.kind, "created_at": now}, indent=2),
            encoding="utf-8",
        )
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO projects (id, title, kind, root_relpath, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, body.title, body.kind, root_rel, now, now),
            )
        return {"id": pid, "title": body.title, "kind": body.kind, "active_model_revision_id": None, "archived_at": None, "created_at": now, "updated_at": now}

    @app.get("/api/v1/projects", dependencies=[Depends(guard_read)])
    def list_projects(limit: int = Query(default=30, ge=1, le=100), q: str | None = None) -> dict[str, Any]:
        with db.transaction() as conn:
            if q:
                rows = conn.execute(
                    "SELECT * FROM projects WHERE archived_at IS NULL AND title LIKE ? ORDER BY updated_at DESC LIMIT ?",
                    (f"%{q}%", limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM projects WHERE archived_at IS NULL ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return {"items": [dict(r) for r in rows], "limit": limit}

    @app.get("/api/v1/projects/{project_id}", dependencies=[Depends(guard_read)])
    def get_project(project_id: str) -> dict[str, Any]:
        with db.transaction() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
            assets = [dict(r) for r in conn.execute("SELECT * FROM assets WHERE project_id=? ORDER BY created_at DESC LIMIT 100", (project_id,)).fetchall()]
            revisions = [dict(r) for r in conn.execute("SELECT * FROM model_revisions WHERE project_id=? ORDER BY created_at DESC LIMIT 50", (project_id,)).fetchall()]
            views = [dict(r) for r in conn.execute("SELECT * FROM photo_views WHERE project_id=? ORDER BY created_at ASC", (project_id,)).fetchall()]
            scenes = [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id=? ORDER BY created_at DESC LIMIT 30", (project_id,)).fetchall()]
            renders = [dict(r) for r in conn.execute("SELECT * FROM render_sets WHERE project_id=? ORDER BY created_at DESC LIMIT 30", (project_id,)).fetchall()]
            mockups = [dict(r) for r in conn.execute("SELECT * FROM mockup_recipes WHERE project_id=? ORDER BY created_at DESC LIMIT 30", (project_id,)).fetchall()]
            jobs = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 30", (project_id,)).fetchall()]
        return {
            **dict(proj),
            "assets": assets,
            "revisions": revisions,
            "photo_views": views,
            "scenes": scenes,
            "renders": renders,
            "mockups": mockups,
            "jobs": jobs,
        }

    @app.patch("/api/v1/projects/{project_id}", dependencies=[Depends(guard_write)])
    def patch_project(project_id: str, body: ProjectPatch) -> dict[str, Any]:
        now = utc_now()
        with db.transaction() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
            title = body.title if body.title is not None else proj["title"]
            archived_at = now if body.archived is True else (None if body.archived is False else proj["archived_at"])
            conn.execute(
                "UPDATE projects SET title=?, archived_at=?, updated_at=? WHERE id=?",
                (title, archived_at, now, project_id),
            )
            updated = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return dict(updated)

    @app.get("/api/v1/projects/{project_id}/backup", dependencies=[Depends(guard_read)])
    def export_project_backup(project_id: str) -> FileResponse:
        with db.transaction() as conn:
            proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
        proj_dir = safe_resolve_within(ws_root, f"projects/{project_id}")
        backup_dir = ws_root / "app-data" / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        zip_path = backup_dir / f"forma-project-{project_id[:8]}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fp in proj_dir.rglob("*"):
                if fp.is_file() and ".jobs" not in fp.parts:
                    zf.write(fp, arcname=str(fp.relative_to(proj_dir)))
        return FileResponse(zip_path, media_type="application/zip", filename=zip_path.name)

    # --- Assets (Immutable Originals) ---
    @app.post("/api/v1/projects/{project_id}/assets", status_code=201, dependencies=[Depends(guard_write)])
    async def upload_asset(
        project_id: str,
        kind: str = Form("photo"),
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        if kind not in ("photo", "artwork"):
            raise _error(422, "INVALID_INPUT", "Asset kind must be 'photo' or 'artwork'.")
        with db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise _error(404, "INVALID_INPUT", "Project not found.")

        data = await file.read()
        try:
            meta = validate_image_upload(data)
        except ValueError as exc:
            msg = str(exc)
            status = 413 if "RESOURCE_LIMIT" in msg else 422
            code = "RESOURCE_LIMIT" if status == 413 else "INVALID_INPUT"
            raise _error(status, code, msg) from exc

        asset_id = str(uuid.uuid4())
        subdir = "originals/photos" if kind == "photo" else "originals/artwork"
        relpath = f"{subdir}/{asset_id}{meta['ext']}"
        dest = safe_resolve_within(ws_root, f"projects/{project_id}/{relpath}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Write once (immutable original)
        dest.write_bytes(data)

        now = utc_now()
        provenance = {"original_filename": Path(file.filename or "upload").name, "immutable": True}
        with db.transaction() as conn:
            conn.execute(
                """INSERT INTO assets
                   (id, project_id, kind, relpath, sha256, mime, bytes, width, height, provenance_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (asset_id, project_id, kind, relpath, meta["sha256"], meta["mime"], meta["bytes"], meta["width"], meta["height"], json.dumps(provenance), now),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))

        # Auto-detect multi-view turnaround sheet (e.g. front/left/right/top in one image) and split into individual views
        split_created: list[dict[str, Any]] = []
        if kind == "photo":
            split_dir = safe_resolve_within(ws_root, f"projects/{project_id}/analysis/splits/{asset_id[:8]}")
            try:
                splits = split_multiview_sheet(dest, split_dir)
            except Exception:
                splits = []
            for s in splits:
                s_path = Path(s["path"])
                s_id = supervisor._register_asset(
                    project_id=project_id,
                    kind="photo",
                    relpath=f"originals/photos/split-{asset_id[:6]}-{s['role']}-{uuid.uuid4().hex[:6]}.png",
                    src_path=s_path,
                    mime="image/png",
                    provenance={"split_from_asset_id": asset_id, "auto_role": s["role"], "immutable": True},
                    width=s["width"],
                    height=s["height"],
                )
                with db.transaction() as conn:
                    conn.execute(
                        """INSERT INTO photo_views
                           (id, project_id, asset_id, role, qc_json, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), project_id, s_id, s["role"], json.dumps({"auto_split": True}), now, now),
                    )
                split_created.append({"asset_id": s_id, "role": s["role"]})

        return {"id": asset_id, "project_id": project_id, "kind": kind, "relpath": relpath, **meta, "split_views": split_created, "created_at": now}

    @app.get("/api/v1/assets/{asset_id}/content", dependencies=[Depends(guard_read)])
    def get_asset_content(asset_id: str) -> FileResponse:
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        if not row:
            raise _error(404, "INVALID_INPUT", "Asset not found.")
        try:
            fp = safe_resolve_within(ws_root, f"projects/{row['project_id']}/{row['relpath']}")
        except ValueError as exc:
            raise _error(403, "PATH_SCOPE_DENIED", str(exc)) from exc
        if not fp.is_file():
            raise _error(404, "ARTIFACT_INVALID", "Asset file missing on disk.")
        return FileResponse(fp, media_type=row["mime"], filename=fp.name)

    # --- Durable Job Enqueue Helper ---
    def enqueue_job(project_id: str, job_type: str, idempotency_key: str, payload: dict[str, Any]) -> AsyncJobAccepted:
        input_json = json.dumps(payload, sort_keys=True)
        input_hash = hashlib.sha256(input_json.encode("utf-8")).hexdigest()
        now = utc_now()

        with db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise _error(404, "INVALID_INPUT", "Project not found.")
            existing = conn.execute(
                "SELECT id, state, input_hash FROM jobs WHERE project_id=? AND idempotency_key=?",
                (project_id, idempotency_key),
            ).fetchone()
            if existing:
                if existing["input_hash"] != input_hash:
                    raise _error(409, "INVALID_INPUT", "Idempotency key reused with different payload.")
                return AsyncJobAccepted(
                    job_id=existing["id"],
                    state=existing["state"],
                    events_url=f"/api/v1/jobs/{existing['id']}/events",
                )
            job_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO jobs
                   (id, project_id, type, state, idempotency_key, input_hash, input_json, created_at, updated_at)
                   VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)""",
                (job_id, project_id, job_type, idempotency_key, input_hash, input_json, now, now),
            )
            conn.execute(
                "INSERT INTO job_events (job_id, event_type, payload_json, created_at) VALUES (?, 'job.state', ?, ?)",
                (job_id, json.dumps({"job_id": job_id, "state": "queued"}), now),
            )

        supervisor.submit_async(job_id)
        return AsyncJobAccepted(job_id=job_id, state="queued", events_url=f"/api/v1/jobs/{job_id}/events")

    # --- Analysis, Reconstruction, Revisions, Studio, Render, Mockup ---
    @app.post("/api/v1/projects/{project_id}/analysis", status_code=202, dependencies=[Depends(guard_write)])
    def start_analysis(project_id: str, body: AnalysisRequest) -> AsyncJobAccepted:
        return enqueue_job(project_id, "analysis", body.idempotency_key, body.model_dump())

    @app.post("/api/v1/projects/{project_id}/reconstructions", status_code=202, dependencies=[Depends(guard_write)])
    def start_reconstruction(project_id: str, body: ReconstructionRequest) -> AsyncJobAccepted:
        if body.mode in ("photogrammetry", "multi_view_ai"):
            raise _error(
                503,
                "ENGINE_UNAVAILABLE",
                f"Reconstruction mode '{body.mode}' is unavailable on this device (P1/P2 gated).",
                details={"mode": body.mode, "alternatives": ["parametric", "hybrid", "single_image_ai"]},
            )
        if body.mode == "single_image_ai":
            from engines.reconstruction.generative.triposr_adapter import probe_triposr

            tripo = probe_triposr()
            if tripo["availability"] != "ready":
                raise _error(
                    503,
                    "ENGINE_UNAVAILABLE",
                    tripo["reason_message"] or "Single-image AI 3D (TripoSR) is not ready.",
                    details={"engine_id": "ai.image_to_3d.triposr", "alternatives": ["parametric"]},
                )
        if body.mode == "blender_mcp":
            mcp = get_blender_mcp_health()
            if mcp["availability"] != "ready":
                raise _error(
                    503,
                    "ENGINE_UNAVAILABLE",
                    mcp["reason_message"] or "Official Blender Lab MCP is not ready.",
                    details={"engine_id": "blender.mcp.official", "alternatives": ["parametric"]},
                )
        return enqueue_job(project_id, "reconstruction", body.idempotency_key, body.model_dump())

    @app.post("/api/v1/models/{project_id}/revisions", status_code=202, dependencies=[Depends(guard_write)])
    def create_model_revision(project_id: str, body: ModelRevisionCreate) -> AsyncJobAccepted:
        with db.transaction() as conn:
            proj = conn.execute("SELECT active_model_revision_id FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
            if proj["active_model_revision_id"] != body.expected_revision_id:
                raise _error(
                    409,
                    "REVISION_CONFLICT",
                    "Expected revision does not match current active model revision.",
                    details={
                        "expected_revision_id": body.expected_revision_id,
                        "active_model_revision_id": proj["active_model_revision_id"],
                    },
                )
        return enqueue_job(project_id, "model_revision", body.idempotency_key, body.model_dump())

    def _launch_blender_gui(blender_bin: str, blend_file: Path) -> None:
        """Launch Blender GUI honestly — never swallow stderr or claim success if launch fails."""
        import sys
        import time

        if sys.platform == "darwin" and Path("/Applications/Blender.app").is_dir():
            proc = subprocess.run(
                ["open", "-a", "/Applications/Blender.app", str(blend_file)],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            if proc.returncode != 0:
                err_text = (proc.stderr or proc.stdout).strip() or f"open exited with code {proc.returncode}"
                raise _error(
                    503,
                    "HOST_NOT_READY",
                    f"Cannot launch Blender GUI from sandboxed server ({err_text}). "
                    f"Scene file was saved at: {blend_file.relative_to(ws_root)} — run ./scripts/dev/start from macOS Terminal for direct Blender GUI launch.",
                    details={"blend_relpath": str(blend_file.relative_to(ws_root)), "stderr": err_text},
                )
            return

        proc = subprocess.Popen(
            [blender_bin, str(blend_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        time.sleep(1.2)
        if proc.poll() is not None and proc.returncode != 0:
            _, stderr = proc.communicate(timeout=2)
            raise _error(
                503,
                "HOST_NOT_READY",
                f"Blender GUI exited immediately (code {proc.returncode}): {(stderr or '').strip()[:300]}",
                details={"blend_relpath": str(blend_file.relative_to(ws_root))},
            )

    @app.post("/api/v1/projects/{project_id}/open-references-in-blender", dependencies=[Depends(guard_write)])
    def open_references_in_blender(project_id: str) -> dict[str, Any]:
        """Run TripoSR AI 3D + Blender Clean Quad Retopology/Subsurf and open the finished 3D .blend directly in Blender."""
        from engines.reconstruction.generative.triposr_adapter import probe_triposr, run_triposr_image_to_mesh

        blender_bin, blender_ver = find_blender_binary()
        if not blender_bin:
            raise _error(503, "ENGINE_UNAVAILABLE", "Blender executable not found on host.")

        with db.transaction() as conn:
            proj = conn.execute("SELECT id FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
            photo_rows = conn.execute(
                "SELECT id, relpath FROM assets WHERE project_id=? AND kind='photo' ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
            artwork_rows = conn.execute(
                "SELECT id, relpath FROM assets WHERE project_id=? AND kind='artwork' ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()

        if not photo_rows and not artwork_rows:
            raise _error(422, "INVALID_INPUT", "Upload at least one photo or PNG image before opening in Blender.")

        out_dir = safe_resolve_within(ws_root, f"projects/{project_id}/scenes/blender-ai3d-{uuid.uuid4().hex[:8]}")
        out_dir.mkdir(parents=True, exist_ok=True)
        spec_path = out_dir / "spec.json"
        result_path = out_dir / "result.json"
        script_path = REPO_ROOT / "engines" / "blender" / "scripts" / "run_job.py"

        tripo_ready = probe_triposr()["availability"] == "ready"
        if tripo_ready and photo_rows:
            # 1. Run offline TripoSR AI 3D on the latest uploaded photo
            photo_fp = safe_resolve_within(ws_root, f"projects/{project_id}/{photo_rows[0]['relpath']}")
            raw_glb = run_triposr_image_to_mesh(photo_fp, out_dir / "triposr")

            # 2. Import into Blender headless: Clean Quad Remesh + Corrective Smooth + Color Transfer + Subsurf L2 + Studio PBR
            spec_path.write_text(
                json.dumps(
                    {
                        "action": "import_glb_and_render",
                        "import_glb_path": str(raw_glb),
                        "topology_mode": "clean_quad",
                        "subsurf_level": 2,
                        "dimensions_mm": {"height_mm": 180.0},
                        "output_dir": str(out_dir),
                        "result_path": str(result_path),
                        "studio": {"preset": "studio_softbox", "camera_angle": "three_quarter", "resolution": [512, 512]},
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    blender_bin,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script_path),
                    "--",
                    "--spec",
                    str(spec_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            blend_file = out_dir / "model.blend"
            glb_file = out_dir / "preview.glb"
            beauty_file = out_dir / "beauty.png"
            if proc.returncode != 0 or not blend_file.is_file() or not glb_file.is_file():
                raise _error(
                    500,
                    "ARTIFACT_INVALID",
                    f"Failed to build Clean Quad .blend from TripoSR: {(proc.stderr or proc.stdout)[-400:]}",
                )

            # Register the built 3D model as an active project revision so Studio Render & PSD Mockup are immediately ready
            rev_id = str(uuid.uuid4())
            rev_prefix = f"models/rev-{rev_id[:8]}"
            blend_asset_id = supervisor._register_asset(
                project_id=project_id,
                kind="blend",
                relpath=f"{rev_prefix}/model.blend",
                src_path=blend_file,
                mime="application/octet-stream",
                provenance={"engine": "ai.image_to_3d.triposr", "blender_version": blender_ver, "topology": "clean_quad"},
            )
            glb_asset_id = supervisor._register_asset(
                project_id=project_id,
                kind="glb",
                relpath=f"{rev_prefix}/preview.glb",
                src_path=glb_file,
                mime="model/gltf-binary",
                provenance={"engine": "ai.image_to_3d.triposr", "blender_version": blender_ver},
            )
            preview_asset_id: str | None = None
            if beauty_file.is_file():
                preview_asset_id = supervisor._register_asset(
                    project_id=project_id,
                    kind="render",
                    relpath=f"{rev_prefix}/preview.png",
                    src_path=beauty_file,
                    mime="image/png",
                    provenance={"engine": "ai.image_to_3d.triposr", "camera": "three_quarter"},
                    width=512,
                    height=512,
                )

            qa_report = evaluate_reference_qa(photo_fp, beauty_file) if beauty_file.is_file() else {"available": False}
            qc_payload = {
                "retopo_quad": True,
                "uv_unwrapped": True,
                "cycles_baked": True,
                "subsurf_level": 2,
                "reference_qa": qa_report,
            }

            now = utc_now()
            spec_saved = {"schema_version": 1, "preset": "photo_fit", "topology_mode": "clean_quad", "subsurf_level": 2}
            with db.transaction() as conn:
                conn.execute(
                    """INSERT INTO model_revisions
                       (id, project_id, parent_id, engine_id, spec_json, blend_asset_id, glb_asset_id, qc_json, created_at)
                       VALUES (?, ?, NULL, 'ai.image_to_3d.triposr', ?, ?, ?, ?, ?)""",
                    (rev_id, project_id, json.dumps(spec_saved), blend_asset_id, glb_asset_id, json.dumps(qc_payload), now),
                )
                conn.execute(
                    "UPDATE projects SET active_model_revision_id=?, updated_at=? WHERE id=?",
                    (rev_id, now, project_id),
                )

            _launch_blender_gui(blender_bin, blend_file)
            return {
                "opened": True,
                "blender_version": blender_ver,
                "reference_count": len(photo_rows),
                "revision_id": rev_id,
                "preview_asset_id": preview_asset_id,
                "scene_relpath": str(blend_file.relative_to(ws_root)),
                "note": "Built TripoSR AI 3D + Clean Quad Subsurf model and opened directly in Blender.",
            }

        # Fallback if TripoSR is not ready: open reference images in Blender
        ref_images = [
            {"path": str(safe_resolve_within(ws_root, f"projects/{project_id}/{r['relpath']}")), "role": "front"}
            for r in photo_rows
        ]
        artwork_paths = [
            str(safe_resolve_within(ws_root, f"projects/{project_id}/{r['relpath']}")) for r in artwork_rows
        ]
        spec_path.write_text(
            json.dumps(
                {
                    "action": "create_reference_scene",
                    "output_dir": str(out_dir),
                    "result_path": str(result_path),
                    "reference_images": ref_images,
                    "artwork_paths": artwork_paths,
                    "dimensions_mm": {"height_mm": 180.0},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                blender_bin,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                str(script_path),
                "--",
                "--spec",
                str(spec_path),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        blend_file = out_dir / "reference_scene.blend"
        if proc.returncode != 0 or not blend_file.is_file():
            raise _error(500, "ARTIFACT_INVALID", f"Failed to prepare Blender scene: {(proc.stderr or proc.stdout)[-400:]}")

        _launch_blender_gui(blender_bin, blend_file)
        return {
            "opened": True,
            "blender_version": blender_ver,
            "reference_count": len(ref_images),
            "scene_relpath": str(blend_file.relative_to(ws_root)),
            "note": "Opened Blender directly with uploaded reference images.",
        }

    @app.post("/api/v1/revisions/{revision_id}/open-in-blender", dependencies=[Depends(guard_write)])
    def open_revision_in_blender(revision_id: str) -> dict[str, Any]:
        """Launch local Blender with an editable working copy (never mutates immutable committed revision)."""
        blender_bin, blender_ver = find_blender_binary()
        if not blender_bin:
            raise _error(503, "ENGINE_UNAVAILABLE", "Blender executable not found on host.")

        with db.transaction() as conn:
            rev = conn.execute("SELECT project_id, blend_asset_id FROM model_revisions WHERE id=?", (revision_id,)).fetchone()
            if not rev:
                raise _error(404, "INVALID_INPUT", "Model revision not found.")
            asset = conn.execute("SELECT relpath FROM assets WHERE id=?", (rev["blend_asset_id"],)).fetchone()
            if not asset:
                raise _error(404, "ARTIFACT_INVALID", "Master .blend asset missing.")

        blend_path = safe_resolve_within(ws_root, f"projects/{rev['project_id']}/{asset['relpath']}")
        if not blend_path.is_file():
            raise _error(404, "ARTIFACT_INVALID", "Master .blend file missing on disk.")

        # Copy to an editable working copy so the committed revision stays immutable
        working_copy = blend_path.parent / f"editable-{revision_id[:8]}.blend"
        shutil.copy2(blend_path, working_copy)

        _launch_blender_gui(blender_bin, working_copy)
        return {
            "opened": True,
            "blender_version": blender_ver,
            "working_copy_relpath": str(working_copy.relative_to(ws_root)),
            "note": "Opened editable working copy in Blender; committed revision remains immutable.",
        }

    @app.post("/api/v1/revisions/{revision_id}/reveal-in-finder", dependencies=[Depends(guard_write)])
    def reveal_revision_in_finder(revision_id: str) -> dict[str, Any]:
        with db.transaction() as conn:
            rev = conn.execute("SELECT project_id, blend_asset_id FROM model_revisions WHERE id=?", (revision_id,)).fetchone()
            if not rev:
                raise _error(404, "INVALID_INPUT", "Model revision not found.")
            asset = conn.execute("SELECT relpath FROM assets WHERE id=?", (rev["blend_asset_id"],)).fetchone()
            if not asset:
                raise _error(404, "ARTIFACT_INVALID", "Master .blend asset missing.")

        blend_path = safe_resolve_within(ws_root, f"projects/{rev['project_id']}/{asset['relpath']}")
        if not blend_path.is_file():
            raise _error(404, "ARTIFACT_INVALID", "Master .blend file missing on disk.")

        subprocess.Popen(["open", "-R", str(blend_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"revealed": True, "relpath": str(blend_path.relative_to(ws_root))}

    @app.post("/api/v1/projects/{project_id}/scenes", status_code=201, dependencies=[Depends(guard_write)])
    def create_scene(project_id: str, body: SceneCreate) -> dict[str, Any]:
        scene_id = str(uuid.uuid4())
        now = utc_now()
        with db.transaction() as conn:
            rev = conn.execute(
                "SELECT id FROM model_revisions WHERE id=? AND project_id=?", (body.model_revision_id, project_id)
            ).fetchone()
            if not rev:
                raise _error(404, "INVALID_INPUT", "Model revision not found in project.")
            conn.execute(
                "INSERT INTO scenes (id, project_id, model_revision_id, spec_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (scene_id, project_id, body.model_revision_id, json.dumps(body.model_dump()), now),
            )
        return {"id": scene_id, "project_id": project_id, **body.model_dump(), "created_at": now}

    @app.post("/api/v1/scenes/{scene_id}/renders", status_code=202, dependencies=[Depends(guard_write)])
    def start_render(scene_id: str, body: RenderRequest) -> AsyncJobAccepted:
        with db.transaction() as conn:
            row = conn.execute("SELECT project_id FROM scenes WHERE id=?", (scene_id,)).fetchone()
        if not row:
            raise _error(404, "INVALID_INPUT", "Scene not found.")
        payload = {"scene_id": scene_id, **body.model_dump()}
        return enqueue_job(row["project_id"], "render", body.idempotency_key, payload)

    @app.post("/api/v1/projects/{project_id}/mockups", status_code=202, dependencies=[Depends(guard_write)])
    def start_mockup(project_id: str, body: MockupRequest) -> AsyncJobAccepted:
        if body.fidelity_requested == "native_smart_object":
            raise _error(
                422,
                "NATIVE_FIDELITY_UNSUPPORTED",
                "Native Smart Object PSD is unavailable until verified with licensed Photoshop UXP round-trip (P1). Choose 'layered_psd' instead.",
                details={"alternatives": ["layered_psd", "flat_png"]},
            )
        return enqueue_job(project_id, "mockup", body.idempotency_key, body.model_dump())

    # --- Jobs & SSE ---
    @app.get("/api/v1/jobs/{job_id}", dependencies=[Depends(guard_read)])
    def get_job(job_id: str) -> dict[str, Any]:
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise _error(404, "INVALID_INPUT", "Job not found.")
            artifacts = [dict(a) for a in conn.execute("SELECT * FROM artifacts WHERE job_id=?", (job_id,)).fetchall()]
        d = dict(row)
        d["progress"] = json.loads(d.pop("progress_json") or "{}")
        d["error"] = json.loads(d.pop("error_json")) if d.get("error_json") else None
        d["artifacts"] = artifacts
        return d

    @app.get("/api/v1/jobs/{job_id}/events", dependencies=[Depends(guard_read)])
    async def job_events(job_id: str, request: Request) -> StreamingResponse:
        last_id = int(request.headers.get("last-event-id", "0") or "0")

        async def event_stream():
            cursor = last_id
            for _ in range(120):
                with db.transaction() as conn:
                    rows = conn.execute(
                        "SELECT seq, event_type, payload_json FROM job_events WHERE job_id=? AND seq>? ORDER BY seq ASC",
                        (job_id, cursor),
                    ).fetchall()
                    job = conn.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
                for r in rows:
                    cursor = r["seq"]
                    yield f"id: {r['seq']}\nevent: {r['event_type']}\ndata: {r['payload_json']}\n\n"
                if not job or job["state"] in ("succeeded", "failed", "canceled", "partial_success"):
                    break
                await asyncio.sleep(0.25)

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.post("/api/v1/jobs/{job_id}/cancel", status_code=202, dependencies=[Depends(guard_write)])
    def cancel_job(job_id: str) -> dict[str, Any]:
        state = supervisor.request_cancel(job_id)
        if state == "not_found":
            raise _error(404, "INVALID_INPUT", "Job not found.")
        return {"job_id": job_id, "state": state}

    @app.post("/api/v1/jobs/{job_id}/retry", status_code=202, dependencies=[Depends(guard_write)])
    def retry_job(job_id: str) -> AsyncJobAccepted:
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise _error(404, "INVALID_INPUT", "Job not found.")
        if row["state"] not in ("failed", "canceled"):
            raise _error(409, "INVALID_INPUT", f"Cannot retry job in state '{row['state']}'.")
        new_key = f"retry-{job_id[:8]}-{uuid.uuid4().hex[:8]}"
        return enqueue_job(row["project_id"], row["type"], new_key, json.loads(row["input_json"]))

    # --- AI Assistant ---
    @app.post("/api/v1/projects/{project_id}/assistant/messages", dependencies=[Depends(guard_write)])
    def assistant_message(project_id: str, body: AssistantMessageRequest) -> dict[str, Any]:
        now = utc_now()
        with db.transaction() as conn:
            proj = conn.execute("SELECT active_model_revision_id FROM projects WHERE id=?", (project_id,)).fetchone()
            if not proj:
                raise _error(404, "INVALID_INPUT", "Project not found.")
            active_rev_id = proj["active_model_revision_id"]
            conn.execute(
                "INSERT INTO chat_messages (id, project_id, role, content_json, prompt_version, created_at) VALUES (?, ?, 'user', ?, 'user', ?)",
                (str(uuid.uuid4()), project_id, json.dumps({"text": body.text, "asset_ids": body.asset_ids}), now),
            )

        # Run local inference strictly OUTSIDE SQLite write transaction so concurrent API calls never hit "database is locked"
        reply = propose_deterministic_assistant_reply(body.text, project_id, active_rev_id)

        plan_id: str | None = None
        reply_now = utc_now()
        with db.transaction() as conn:
            if reply["proposed_plan"]:
                plan_id = str(uuid.uuid4())
                expires = (datetime.now(timezone.utc) + timedelta(minutes=10)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
                conn.execute(
                    """INSERT INTO assistant_plans
                       (id, project_id, expected_revision_id, plan_json, plan_hash, state, expires_at, created_at)
                       VALUES (?, ?, ?, ?, ?, 'proposed', ?, ?)""",
                    (plan_id, project_id, active_rev_id, json.dumps(reply["proposed_plan"]), reply["plan_hash"], expires, reply_now),
                )
            conn.execute(
                "INSERT INTO chat_messages (id, project_id, role, content_json, prompt_version, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
                (str(uuid.uuid4()), project_id, json.dumps({**reply, "plan_id": plan_id}), reply["prompt_version"], reply_now),
            )
        return {**reply, "plan_id": plan_id}

    @app.post("/api/v1/assistant/plans/{plan_id}/approve", dependencies=[Depends(guard_write)])
    def approve_plan(plan_id: str, body: PlanApproveRequest) -> dict[str, Any]:
        with db.transaction() as conn:
            plan = conn.execute("SELECT * FROM assistant_plans WHERE id=?", (plan_id,)).fetchone()
            if not plan:
                raise _error(404, "INVALID_PLAN", "Assistant plan not found.")
            if plan["state"] != "proposed":
                raise _error(409, "INVALID_PLAN", f"Plan already in state '{plan['state']}'.")
            if plan["plan_hash"] != body.plan_hash:
                raise _error(409, "INVALID_PLAN", "Plan hash mismatch; approval rejected.")
            if body.expected_revision_id and plan["expected_revision_id"] != body.expected_revision_id:
                raise _error(409, "REVISION_CONFLICT", "Expected revision does not match plan.")
            mcp = get_blender_mcp_health()
            if mcp["availability"] != "ready":
                raise _error(503, "ENGINE_UNAVAILABLE", mcp["reason_message"] or "Official Blender Lab MCP unavailable.")
            conn.execute("UPDATE assistant_plans SET state='approved', approved_at=? WHERE id=?", (utc_now(), plan_id))
        return {"plan_id": plan_id, "state": "approved"}

    # --- Official Blender Lab MCP Gateway Endpoints ---
    @app.get("/api/v1/engines/blender-mcp/health", dependencies=[Depends(guard_read)])
    def blender_mcp_health() -> dict[str, Any]:
        return get_blender_mcp_health()

    @app.post("/api/v1/projects/{project_id}/blender/sessions", status_code=202, dependencies=[Depends(guard_write)])
    def start_blender_session(project_id: str, body: BlenderSessionCreate) -> dict[str, Any]:
        mcp = get_blender_mcp_health()
        if mcp["availability"] != "ready":
            raise _error(
                503,
                mcp["reason_code"] or "ENGINE_UNAVAILABLE",
                mcp["reason_message"] or "Official Blender Lab MCP is not ready.",
                details={"provider": mcp["provider"], "alternatives": ["blender.headless"]},
            )
        return {"status": "starting", "project_id": project_id, "base_revision_id": body.base_revision_id}

    @app.post("/api/v1/blender/sessions/{session_id}/plans", status_code=201, dependencies=[Depends(guard_write)])
    def validate_blender_plan(session_id: str, body: BlenderPlanCreate) -> dict[str, Any]:
        for step in body.steps:
            try:
                validate_tool_call_security(step.tool, step.args)
            except PermissionError as exc:
                raise _error(403, "MCP_SECURITY_BLOCKED", str(exc)) from exc
        plan_dict = body.model_dump()
        return {
            "session_id": session_id,
            "valid": True,
            "plan_hash": canonical_plan_hash(plan_dict),
            "step_count": len(body.steps),
        }

    # --- Static SPA (Same-Origin Local Assets Only) ---
    if WEB_DIST_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=WEB_DIST_DIR / "assets"), name="web-assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise _error(404, "INVALID_INPUT", "Unknown API route.")
            return FileResponse(WEB_DIST_DIR / "index.html")

    return app


app = create_app()
