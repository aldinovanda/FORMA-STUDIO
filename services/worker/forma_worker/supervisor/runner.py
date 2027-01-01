"""FORMA Studio — Durable Job Supervisor & Atomic Artifact Publisher (spec.md §6)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any

from engines.psd.validator.validate_psd import build_layered_psd_mockup
from engines.reconstruction.generative.triposr_adapter import run_triposr_image_to_mesh, probe_triposr
from engines.reconstruction.auto_router import choose_route
from engines.reconstruction.reference_profile import consensus_sides
from engines.reconstruction.generative.sf3d_adapter import probe_sf3d, run_sf3d
from engines.ai.llama_adapter.reference_vision import analyze_references_local
from engines.vision.quality.qc import analyze_photo, evaluate_reference_qa, extract_photo_silhouette_profile
from engines.reconstruction.visual_hull import build_visual_hull
from forma.auth.security import safe_resolve_within
from forma.db.database import Database, utc_now
from forma_worker.registry.capabilities import find_blender_binary

REPO_ROOT = Path(__file__).resolve().parents[4]
BLENDER_JOB_SCRIPT = REPO_ROOT / "engines" / "blender" / "scripts" / "run_job.py"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class JobSupervisor:
    """Single-heavy-worker-at-a-time durable job executor with process-group cancellation."""

    def __init__(self, db: Database, workspace_root: Path) -> None:
        self.db = db
        self.workspace_root = workspace_root.resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._active_procs: dict[str, subprocess.Popen[str]] = {}
        self._cancel_flags: set[str] = set()

    def emit_event(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        now = utc_now()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO job_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (job_id, event_type, json.dumps(payload), now),
            )

    def _update_job(
        self,
        job_id: str,
        state: str,
        progress: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now()
        with self.db.transaction() as conn:
            if progress is not None and error is not None:
                conn.execute(
                    "UPDATE jobs SET state=?, progress_json=?, error_json=?, heartbeat=?, updated_at=? WHERE id=?",
                    (state, json.dumps(progress), json.dumps(error), now, now, job_id),
                )
            elif progress is not None:
                conn.execute(
                    "UPDATE jobs SET state=?, progress_json=?, heartbeat=?, updated_at=? WHERE id=?",
                    (state, json.dumps(progress), now, now, job_id),
                )
            elif error is not None:
                conn.execute(
                    "UPDATE jobs SET state=?, error_json=?, heartbeat=?, updated_at=? WHERE id=?",
                    (state, json.dumps(error), now, now, job_id),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET state=?, heartbeat=?, updated_at=? WHERE id=?",
                    (state, now, now, job_id),
                )
        self.emit_event(job_id, "job.state", {"job_id": job_id, "state": state})

    def request_cancel(self, job_id: str) -> str:
        self._cancel_flags.add(job_id)
        proc = self._active_procs.get(job_id)
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return "not_found"
            cur = row["state"]
            if cur in ("succeeded", "failed", "canceled", "partial_success"):
                return cur
            new_state = "canceled" if cur in ("queued", "blocked") else "cancel_requested"
            conn.execute("UPDATE jobs SET state=?, updated_at=? WHERE id=?", (new_state, utc_now(), job_id))
            return new_state

    def submit_async(self, job_id: str) -> None:
        t = threading.Thread(target=self.execute_job, args=(job_id,), daemon=True)
        t.start()

    def _register_asset(
        self,
        project_id: str,
        kind: str,
        relpath: str,
        src_path: Path,
        mime: str,
        provenance: dict[str, Any],
        width: int | None = None,
        height: int | None = None,
        job_id: str | None = None,
        role: str | None = None,
    ) -> str:
        """Atomically move staged file into immutable project path and record in SQLite."""
        dest = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{relpath}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Same-volume atomic rename when possible, fallback to staged copy + replace
        tmp_dest = dest.parent / f".tmp-{uuid.uuid4().hex}"
        shutil.copy2(src_path, tmp_dest)
        os.replace(tmp_dest, dest)

        digest = sha256_file(dest)
        size_bytes = dest.stat().st_size
        asset_id = str(uuid.uuid4())
        now = utc_now()

        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO assets
                   (id, project_id, kind, relpath, sha256, mime, bytes, width, height, provenance_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (asset_id, project_id, kind, relpath, digest, mime, size_bytes, width, height, json.dumps(provenance), now),
            )
            if job_id and role:
                conn.execute(
                    """INSERT INTO artifacts (id, job_id, asset_id, role, checksum, status, created_at)
                       VALUES (?, ?, ?, ?, ?, 'published', ?)""",
                    (str(uuid.uuid4()), job_id, asset_id, role, digest, now),
                )
        return asset_id

    def execute_job(self, job_id: str) -> None:
        with self._lock:
            with self.db.transaction() as conn:
                row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row or row["state"] in ("canceled", "succeeded", "failed"):
                return

            project_id = row["project_id"]
            job_type = row["type"]
            payload = json.loads(row["input_json"])

            self._update_job(job_id, "running", progress={"stage": "starting", "message": f"Starting {job_type}"})

            try:
                if job_id in self._cancel_flags:
                    raise InterruptedError("JOB_CANCELED")

                if job_type == "analysis":
                    self._run_analysis(job_id, project_id, payload)
                elif job_type in ("reconstruction", "model_revision"):
                    self._run_parametric_blender(job_id, project_id, payload)
                elif job_type == "render":
                    self._run_render(job_id, project_id, payload)
                elif job_type == "mockup":
                    self._run_mockup(job_id, project_id, payload)
                else:
                    raise ValueError(f"Unsupported job type: {job_type}")

                if job_id in self._cancel_flags:
                    self._update_job(
                        job_id,
                        "canceled",
                        error={"code": "JOB_CANCELED", "message": "Job canceled by user.", "retryable": True, "details": {}, "job_id": job_id},
                    )
                else:
                    self._update_job(job_id, "succeeded", progress={"stage": "complete", "message": "Completed and validated"})
            except InterruptedError:
                self._update_job(
                    job_id,
                    "canceled",
                    error={"code": "JOB_CANCELED", "message": "Job canceled by user.", "retryable": True, "details": {}, "job_id": job_id},
                )
            except Exception as exc:
                msg = str(exc)
                code = "ENGINE_UNAVAILABLE" if "not found" in msg.lower() else "ARTIFACT_INVALID"
                if "NATIVE_FIDELITY_UNSUPPORTED" in msg:
                    code = "NATIVE_FIDELITY_UNSUPPORTED"
                elif "PSD_VALIDATION_FAILED" in msg:
                    code = "PSD_VALIDATION_FAILED"
                elif "REVISION_CONFLICT" in msg:
                    code = "REVISION_CONFLICT"
                elif "INVALID_INPUT" in msg:
                    code = "INVALID_INPUT"
                elif "PHOTO_QC_FAILED" in msg:
                    code = "PHOTO_QC_FAILED"
                elif "ENGINE_UNAVAILABLE" in msg:
                    code = "ENGINE_UNAVAILABLE"
                self._update_job(
                    job_id,
                    "failed",
                    error={"code": code, "message": msg, "retryable": False, "details": {}, "job_id": job_id},
                )
                self.emit_event(job_id, "job.error", {"job_id": job_id, "code": code, "message": msg})
            finally:
                self._active_procs.pop(job_id, None)
                self._cancel_flags.discard(job_id)

    def _run_analysis(self, job_id: str, project_id: str, payload: dict[str, Any]) -> None:
        photo_ids: list[str] = payload["photo_asset_ids"]
        roles: dict[str, str] = payload.get("roles", {})
        staging = self.workspace_root / "projects" / project_id / ".jobs" / job_id / "staging"
        staging.mkdir(parents=True, exist_ok=True)

        views_out: list[dict[str, Any]] = []
        hints: list[str] = []

        for idx, asset_id in enumerate(photo_ids):
            if job_id in self._cancel_flags:
                raise InterruptedError("JOB_CANCELED")

            with self.db.transaction() as conn:
                asset = conn.execute(
                    "SELECT * FROM assets WHERE id = ? AND project_id = ?", (asset_id, project_id)
                ).fetchone()
            if not asset:
                raise ValueError(f"Asset {asset_id} not found in project {project_id}")

            img_path = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{asset['relpath']}")
            mask_tmp = staging / f"{asset_id}_mask.png"
            qc = analyze_photo(img_path, mask_output_path=mask_tmp)
            hints.append(qc["category_hint"])

            mask_asset_id = self._register_asset(
                project_id=project_id,
                kind="mask",
                relpath=f"analysis/masks/{asset_id}-{job_id[:8]}.png",
                src_path=mask_tmp,
                mime="image/png",
                provenance={"source_asset_id": asset_id, "engine": "vision.deterministic_qc"},
                width=qc["width"],
                height=qc["height"],
                job_id=job_id,
                role="mask",
            )

            role = roles.get(asset_id, "unknown")
            now = utc_now()
            with self.db.transaction() as conn:
                existing = conn.execute(
                    "SELECT id FROM photo_views WHERE project_id=? AND asset_id=?", (project_id, asset_id)
                ).fetchone()
                if existing:
                    conn.execute(
                        "UPDATE photo_views SET role=?, mask_asset_id=?, qc_json=?, updated_at=? WHERE id=?",
                        (role, mask_asset_id, json.dumps(qc), now, existing["id"]),
                    )
                else:
                    conn.execute(
                        """INSERT INTO photo_views
                           (id, project_id, asset_id, role, mask_asset_id, qc_json, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), project_id, asset_id, role, mask_asset_id, json.dumps(qc), now, now),
                    )
            views_out.append({"asset_id": asset_id, "role": role, "quality": qc, "mask_asset_id": mask_asset_id})
            self.emit_event(
                job_id,
                "job.progress",
                {"job_id": job_id, "stage": "photo_qc", "completed_units": idx + 1, "total_units": len(photo_ids)},
            )

        category = "unknown"
        observed_roles = {v["role"] for v in views_out}
        missing_views = [r for r in ("front", "right", "back", "top") if r not in observed_roles]
        summary = {
            "schema_version": 1,
            "category": category,
            "confidence": 0.0,
            "views": views_out,
            "dimensions": {"source": "estimated", "height_mm": None, "width_mm": None},
            "material_hint": "unknown",
            "recommended_mode": "parametric",
            "uncertainties": ["Object category and material are unverified.", "Dimensions are relative until a user scale anchor is entered."],
            "missing_views": missing_views,
            "requires_user_input": True,
        }
        summary_tmp = staging / "analysis.json"
        summary_tmp.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        self._register_asset(
            project_id=project_id,
            kind="analysis",
            relpath=f"analysis/cameras/{job_id}.json",
            src_path=summary_tmp,
            mime="application/json",
            provenance={"engine": "vision.deterministic_qc", "photo_count": len(photo_ids)},
            job_id=job_id,
            role="analysis_json",
        )

    def _run_blender_subprocess(self, job_id: str, spec: dict[str, Any], staging: Path) -> dict[str, Any]:
        blender_bin, _ = find_blender_binary()
        if not blender_bin:
            raise RuntimeError("Blender executable not found on host.")

        spec_path = staging / "spec.json"
        result_path = staging / "result.json"
        spec["output_dir"] = str(staging / "out")
        spec["result_path"] = str(result_path)
        spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

        argv = [
            blender_bin,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            str(BLENDER_JOB_SCRIPT),
            "--",
            "--spec",
            str(spec_path),
        ]
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self._active_procs[job_id] = proc
        try:
            stdout, stderr = proc.communicate(timeout=180)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise RuntimeError("Blender worker timed out and was terminated.") from exc
        if job_id in self._cancel_flags:
            raise InterruptedError("JOB_CANCELED")
        if proc.returncode != 0 or not result_path.is_file():
            tail = (stderr or stdout)[-800:]
            raise RuntimeError(f"Blender worker exited {proc.returncode}: {tail}")
        return json.loads(result_path.read_text(encoding="utf-8"))

    def _resolve_artwork_path(self, project_id: str, artwork_asset_id: str | None) -> str | None:
        if not artwork_asset_id:
            return None
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT relpath FROM assets WHERE id=? AND project_id=?", (artwork_asset_id, project_id)
            ).fetchone()
        if not row:
            raise ValueError(f"Artwork asset {artwork_asset_id} not found in project {project_id}")
        return str(safe_resolve_within(self.workspace_root, f"projects/{project_id}/{row['relpath']}"))

    def _run_parametric_blender(self, job_id: str, project_id: str, payload: dict[str, Any]) -> None:
        staging = self.workspace_root / "projects" / project_id / ".jobs" / job_id / "staging"
        staging.mkdir(parents=True, exist_ok=True)

        parametric = payload.get("parametric") or {
            "schema_version": 1,
            "preset": payload.get("object_category", "bottle")
            if payload.get("object_category") in ("box", "can", "bottle", "jar", "tube", "custom", "photo_fit")
            else "bottle",
            "custom_shape": "lathe",
            "include_cap": True,
            "depth_scale": 0.35,
            "dimensions_mm": {},
            "scale_source": "user_measurement" if payload.get("scale_anchor") else "estimated",
            "material": {},
        }
        anchor = payload.get("scale_anchor")
        if anchor:
            dim_key = f"{anchor['dimension']}_mm"
            parametric.setdefault("dimensions_mm", {})[dim_key] = anchor["value_mm"]
            parametric["scale_source"] = "user_measurement"

        artwork_path = self._resolve_artwork_path(project_id, parametric.get("artwork_asset_id"))

        reference_ids_used: list[str] = []
        reconstruction_notes: list[str] = []
        mode = payload.get("mode", "parametric")
        auto_report = None
        raw_glb = None
        if mode == "auto":
            refs = []
            excluded = []
            selected_ids = list(dict.fromkeys(payload.get("photo_asset_ids") or []))
            with self.db.transaction() as conn:
                rows = [dict(row) for row in conn.execute(
                    "SELECT id, relpath, provenance_json FROM assets WHERE project_id=? AND kind='photo'",
                    (project_id,),
                ).fetchall()]
            lookup = {row["id"]: row for row in rows}
            if not selected_ids or any(asset_id not in lookup for asset_id in selected_ids):
                raise ValueError("INVALID_INPUT: references must be photos in this project.")
            confirmed = payload.get("orthographic_views") or {}
            # Candidate crops replace the whole sheet only if they are included in
            # this request. Manual mode can still use the immutable original.
            split_parents = {
                json.loads(lookup[aid]["provenance_json"] or "{}").get("split_from_asset_id")
                for aid in selected_ids
            }
            for idx, asset_id in enumerate(selected_ids):
                if job_id in self._cancel_flags:
                    raise InterruptedError("JOB_CANCELED")
                if asset_id in split_parents and asset_id not in confirmed.values():
                    excluded.append({"asset_id": asset_id, "reason": "Candidate contact sheet; split views evaluated instead."})
                    continue
                path = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{lookup[asset_id]['relpath']}")
                photo_qc = analyze_photo(path)
                refs.append({"asset_id": asset_id, "path": path, "qc": photo_qc})
                self._update_job(job_id, "running", progress={"stage": "reference_analysis", "message": f"Analyzing reference {idx+1}/{len(selected_ids)}", "completed_units": idx+1, "total_units": len(selected_ids)})
            self._update_job(job_id, "running", progress={"stage": "local_vision", "message": "Evaluating reference views with the local vision model (if available)"})
            vision = analyze_references_local([(r["asset_id"], r["path"]) for r in refs], lambda: job_id in self._cancel_flags) if refs and not confirmed else {"status": "skipped", "reason": "Using user-confirmed orthographic views."}
            if job_id in self._cancel_flags:
                raise InterruptedError("JOB_CANCELED")
            route = choose_route(refs, confirmed, probe_triposr()["availability"] == "ready", vision,
                                 sf3d_ready=probe_sf3d()["availability"] == "ready", quality=payload.get("quality", "balanced"))
            mode = route["mode"]
            payload["photo_asset_ids"] = route["geometry_ids"]
            sides = consensus_sides([{"asset_id": r["asset_id"], **r["qc"]["side_observation"]} for r in refs if r["qc"].get("side_observation")])
            auto_report = {"route": route, "vision": vision, "references": [{"asset_id": r["asset_id"], "qc": r["qc"]} for r in refs], "excluded": excluded, "side_consensus": sides}
            self._update_job(job_id, "running", progress={"stage": "route_selected", "message": route["reason"]})
        if mode == "orthographic_hull":
            views = payload.get("orthographic_views") or {}
            if set(views) != {"front", "right", "top"} or len(set(views.values())) != 3:
                raise ValueError("INVALID_INPUT: select three distinct orthographic front, right and top views.")
            view_paths = {}
            for role, asset_id in views.items():
                with self.db.transaction() as conn:
                    row = conn.execute(
                        "SELECT relpath FROM assets WHERE id=? AND project_id=? AND kind='photo'",
                        (asset_id, project_id),
                    ).fetchone()
                if not row:
                    raise ValueError("INVALID_INPUT: orthographic reference not found in this project.")
                view_paths[role] = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{row['relpath']}")
            self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "visual_hull", "message": "Intersecting three orthographic silhouettes"})
            hull = build_visual_hull(view_paths, staging / "hull.json", quality=payload.get("quality", "balanced"))
            reference_ids_used = [views[role] for role in ("front", "right", "top")]
            reconstruction_notes = hull["limitations"]
            parametric["scale_source"] = "user_measurement" if anchor else "relative"
            blender_spec = {
                "action": "import_hull_and_render",
                "hull_path": str(staging / "hull.json"),
                "scale_anchor": anchor,
                "material": parametric.get("material", {}),
                "topology_mode": "raw_subsurf",
                "subsurf_level": 0,
                "studio": {"preset": "studio_softbox", "camera_angle": "three_quarter", "resolution": [512, 512]},
            }
            res = self._run_blender_subprocess(job_id, blender_spec, staging)
            res["hull_metrics"] = {k: v for k, v in hull.items() if k != "limitations"}
            engine_used = "reconstruction.orthographic_hull"
        elif mode == "single_image_ai":
            photo_ids = payload.get("photo_asset_ids") or []
            if not photo_ids:
                with self.db.transaction() as conn:
                    prow = conn.execute(
                        "SELECT id FROM assets WHERE project_id=? AND kind='photo' ORDER BY created_at DESC LIMIT 1",
                        (project_id,),
                    ).fetchone()
                    if prow:
                        photo_ids = [prow["id"]]
            if not photo_ids:
                raise ValueError("INVALID_INPUT: upload at least one product photo before running TripoSR AI 3D.")
            primary_id = photo_ids[0]
            with self.db.transaction() as conn:
                prow = conn.execute(
                    "SELECT relpath FROM assets WHERE id=? AND project_id=? AND kind='photo'", (primary_id, project_id)
                ).fetchone()
            if not prow:
                raise ValueError("INVALID_INPUT: photo asset not found in project.")
            reference_ids_used = [primary_id]
            reconstruction_notes = ["Single-image inference; other uploaded views are not fused. Unseen geometry is inferred."]
            parametric["scale_source"] = "user_measurement" if anchor else "relative"
            photo_fp = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{prow['relpath']}")

            self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "triposr_ai_3d", "message": "Running local offline TripoSR neural 3D reconstruction"})
            neural_engine = auto_report["route"].get("neural_engine", "triposr") if auto_report else "triposr"
            cancel = lambda: job_id in self._cancel_flags
            if neural_engine == "sf3d":
                self._update_job(job_id, "running", progress={"stage": "sf3d", "message": "Generating mesh and UV material with local Stable Fast 3D"})
                try:
                    raw_glb = run_sf3d(photo_fp, staging / "sf3d", payload.get("quality","balanced"), cancel)
                except InterruptedError:
                    raise
                except Exception as exc:
                    if probe_triposr()["availability"] != "ready":
                        raise
                    reconstruction_notes.append("Stable Fast 3D failed locally; used installed TripoSR instead: " + str(exc)[-300:])
                    neural_engine = "triposr"
            if neural_engine == "triposr":
                self._update_job(job_id, "running", progress={"stage": "triposr_ai_3d", "message": "Generating actual geometry with offline TripoSR"})
                raw_glb = run_triposr_image_to_mesh(photo_fp, staging / "triposr", quality=payload.get("quality", "balanced"), canceled=cancel)
            if auto_report:
                auto_report["actual_neural_engine"] = neural_engine
            if job_id in self._cancel_flags:
                raise InterruptedError("JOB_CANCELED")

            self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "blender_normalize", "message": "Importing TripoSR mesh into Blender & rendering preview"})
            blender_spec = {
                "action": "import_glb_and_render",
                "import_glb_path": str(raw_glb),
                "adaptive_refinement": auto_report is not None,
                "radial_reference_evidence": auto_report["references"] if auto_report else [],
                "reference_side_consensus": auto_report.get("side_consensus") if auto_report else None,
                "quality": payload.get("quality", "balanced"),
                "subsurf_level": parametric.get("subsurf_level", 2),
                "topology_mode": parametric.get("topology_mode", "clean_quad"),
                "scale_anchor": anchor,
                "material": parametric.get("material", {}),
                "studio": {"preset": "studio_softbox", "camera_angle": "three_quarter", "resolution": [512, 512]},
            }
            self._update_job(job_id, "running", progress={"stage": "blender_refinement", "message": "Inspecting and refining mesh, exporting BLEND and GLB"})
            res = self._run_blender_subprocess(job_id, blender_spec, staging)
            engine_used = "ai.image_to_3d." + neural_engine
            radial = res.get("radial_reconstruction", {})
            if radial.get("status") == "accepted":
                engine_used = "reconstruction.radial_profile_from_" + neural_engine
                if radial.get("reference_fit"):
                    engine_used = "reconstruction.reference_constrained_radial"
                    reference_ids_used = list(dict.fromkeys(reference_ids_used + radial["reference_fit"]["asset_ids"]))
                    reconstruction_notes.append("Two matching side references constrain height and outer envelope. Hidden central and underside geometry remains inferred.")
                else:
                    reconstruction_notes.append("A new rotational mesh was fitted to both sides of the original neural surface. This is an inferred geometry candidate, not a calibrated match to all photographs.")
                reconstruction_notes.append("A uniform editable material was estimated from the reference; original appearance and geometry remain in source GLB.")
            elif auto_report is not None:
                reconstruction_notes.append("Rotational rebuilding not applied: " + radial.get("reason", "not supported"))
        else:
            # If photo_fit mode is selected, extract real silhouette contour & front texture from the uploaded photo
            photo_fit_extra: dict[str, Any] = {}
            if parametric.get("preset") == "photo_fit":
                photo_ids = payload.get("photo_asset_ids") or []
                if not photo_ids:
                    with self.db.transaction() as conn:
                        prow = conn.execute(
                            "SELECT id FROM assets WHERE project_id=? AND kind='photo' ORDER BY created_at DESC LIMIT 1",
                            (project_id,),
                        ).fetchone()
                        if prow:
                            photo_ids = [prow["id"]]
                if photo_ids:
                    with self.db.transaction() as conn:
                        prow = conn.execute(
                            "SELECT relpath FROM assets WHERE id=? AND project_id=? AND kind='photo'", (photo_ids[0], project_id)
                        ).fetchone()
                    if prow:
                        photo_fp = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{prow['relpath']}")
                        reference_ids_used = [photo_ids[0]]
                        reconstruction_notes = ["Single silhouette extrusion/lathe approximation; unseen geometry is inferred."]
                        extracted = extract_photo_silhouette_profile(photo_fp, cropped_texture_out=staging / "cropped_front.png")
                        photo_fit_extra = {
                            "profile_rz_norm": extracted["profile_rz_norm"],
                            "aspect_ratio_hw": extracted["aspect_ratio_hw"],
                            "depth_scale": parametric.get("depth_scale", 0.35),
                            "photo_texture_path": extracted["cropped_texture_path"],
                        }
                        parametric.setdefault("material", {})["base_color_srgb"] = extracted["dominant_color_srgb"]
                        parametric["_extracted_profile"] = extracted["profile_rz_norm"]
                        parametric["_aspect_ratio_hw"] = extracted["aspect_ratio_hw"]

            self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "blender_parametric", "message": "Generating 3D mesh & GLB"})
            blender_spec = {
                "action": "build_and_render",
                "preset": parametric.get("preset", "bottle"),
                "custom_shape": parametric.get("custom_shape", "lathe"),
                "include_cap": parametric.get("include_cap", True),
                "dimensions_mm": parametric.get("dimensions_mm", {}),
                "material": parametric.get("material", {}),
                "artwork_path": artwork_path,
                **photo_fit_extra,
                "studio": {"preset": "studio_softbox", "camera_angle": "three_quarter", "resolution": [512, 512]},
            }
            res = self._run_blender_subprocess(job_id, blender_spec, staging)
            engine_used = "blender.headless"
        if job_id in self._cancel_flags:
            raise InterruptedError("JOB_CANCELED")
        if auto_report is not None:
            res["automatic_analysis"] = auto_report
            reconstruction_notes.append(auto_report["route"]["reason"])
            if auto_report["vision"]["status"] == "unavailable":
                reconstruction_notes.append("Local vision unavailable; used deterministic photo QC.")
        res["reference_asset_ids_used"] = reference_ids_used
        res["reconstruction_notes"] = reconstruction_notes
        res["scale_source"] = parametric.get("scale_source", "estimated")
        metrics = res["geometry_metrics"]
        if metrics.get("has_nan") or metrics.get("vertex_count", 0) <= 0 or metrics.get("face_count", 0) <= 0:
            raise ValueError("ARTIFACT_INVALID: invalid geometry metrics from Blender")

        rev_id = str(uuid.uuid4())
        rev_prefix = f"models/rev-{rev_id[:8]}"
        if raw_glb is not None:
            res["source_glb_asset_id"] = self._register_asset(
                project_id=project_id, kind="glb", relpath=f"{rev_prefix}/source.glb",
                src_path=raw_glb, mime="model/gltf-binary",
                provenance={"engine": engine_used, "stage": "unrefined"},
                job_id=job_id, role="source_glb",
            )
        blend_asset_id = self._register_asset(
            project_id=project_id,
            kind="blend",
            relpath=f"{rev_prefix}/model.blend",
            src_path=Path(res["artifacts"]["blend"]),
            mime="application/octet-stream",
            provenance={"engine": "blender.headless", "blender_version": res["blender_version"], "scale_source": parametric.get("scale_source", "estimated")},
            job_id=job_id,
            role="model_blend",
        )
        glb_asset_id = self._register_asset(
            project_id=project_id,
            kind="glb",
            relpath=f"{rev_prefix}/preview.glb",
            src_path=Path(res["artifacts"]["glb"]),
            mime="model/gltf-binary",
            provenance={"engine": "blender.headless", "blender_version": res["blender_version"]},
            job_id=job_id,
            role="preview_glb",
        )
        self._update_job(job_id, "running", progress={"stage": "quality_review", "message": "Checking geometry and preview"})
        if "beauty_png" in res["artifacts"]:
            self._register_asset(
                project_id=project_id,
                kind="render",
                relpath=f"{rev_prefix}/preview.png",
                src_path=Path(res["artifacts"]["beauty_png"]),
                mime="image/png",
                provenance={"engine": engine_used, "camera": "three_quarter"},
                width=512,
                height=512,
                job_id=job_id,
                role="preview_png",
            )
            # Run honest Visual Reference QA against primary uploaded photo if present
            ref_ids = reference_ids_used or payload.get("photo_asset_ids") or []
            if ref_ids:
                with self.db.transaction() as conn:
                    rrow = conn.execute(
                        "SELECT relpath FROM assets WHERE id=? AND project_id=?", (ref_ids[0], project_id)
                    ).fetchone()
                if rrow:
                    ref_fp = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{rrow['relpath']}")
                    qa = evaluate_reference_qa(ref_fp, Path(res["artifacts"]["beauty_png"]))
                    qa["camera_aligned"] = False
                    if qa.get("available"):
                        qa["verdict"] = "NEEDS_REVIEW"
                        qa["summary"] = "Unaligned reference comparison only; inspect matched views in Blender."
                    res["reference_qa"] = qa

        now = utc_now()
        parent_id = payload.get("expected_revision_id")
        with self.db.transaction() as conn:
            if parent_id:
                proj = conn.execute("SELECT active_model_revision_id FROM projects WHERE id=?", (project_id,)).fetchone()
                if proj and proj["active_model_revision_id"] and proj["active_model_revision_id"] != parent_id:
                    raise ValueError("REVISION_CONFLICT: active revision changed before commit")
            conn.execute(
                """INSERT INTO model_revisions
                   (id, project_id, parent_id, engine_id, spec_json, blend_asset_id, glb_asset_id, qc_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (rev_id, project_id, parent_id, engine_used, json.dumps(parametric), blend_asset_id, glb_asset_id, json.dumps(res), now),
            )
            conn.execute(
                "UPDATE projects SET active_model_revision_id=?, updated_at=? WHERE id=?",
                (rev_id, now, project_id),
            )
        self.emit_event(job_id, "job.artifact", {"job_id": job_id, "revision_id": rev_id, "glb_asset_id": glb_asset_id, "blend_asset_id": blend_asset_id})

    def _run_render(self, job_id: str, project_id: str, payload: dict[str, Any]) -> None:
        staging = self.workspace_root / "projects" / project_id / ".jobs" / job_id / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        scene_id = payload["scene_id"]
        with self.db.transaction() as conn:
            scene_row = conn.execute("SELECT * FROM scenes WHERE id=? AND project_id=?", (scene_id, project_id)).fetchone()
            if not scene_row:
                raise ValueError(f"Scene {scene_id} not found")
            rev_row = conn.execute("SELECT * FROM model_revisions WHERE id=?", (scene_row["model_revision_id"],)).fetchone()
        scene_spec = json.loads(scene_row["spec_json"])
        parametric = json.loads(rev_row["spec_json"])
        artwork_path = self._resolve_artwork_path(project_id, parametric.get("artwork_asset_id"))

        camera_angle = payload.get("camera_angle", scene_spec.get("camera_angle", "three_quarter"))
        resolution = payload.get("resolution", scene_spec.get("resolution", [768, 768]))

        self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "render", "message": f"Rendering {camera_angle} at {resolution[0]}x{resolution[1]}"})
        blender_spec = {
            "action": "build_and_render",
            "preset": parametric.get("preset", "bottle"),
            "custom_shape": parametric.get("custom_shape", "lathe"),
            "include_cap": parametric.get("include_cap", True),
            "dimensions_mm": parametric.get("dimensions_mm", {}),
            "material": parametric.get("material", {}),
            "artwork_path": artwork_path,
            "studio": {
                "preset": scene_spec.get("preset", "studio_softbox"),
                "camera_angle": camera_angle,
                "resolution": resolution,
            },
        }
        res = self._run_blender_subprocess(job_id, blender_spec, staging)
        render_id = str(uuid.uuid4())
        beauty_asset_id = self._register_asset(
            project_id=project_id,
            kind="render",
            relpath=f"renders/{render_id[:8]}/{camera_angle}/beauty.png",
            src_path=Path(res["artifacts"]["beauty_png"]),
            mime="image/png",
            provenance={"engine": "blender.headless", "scene_id": scene_id, "camera": camera_angle},
            width=int(resolution[0]),
            height=int(resolution[1]),
            job_id=job_id,
            role="beauty_png",
        )
        manifest_tmp = staging / "manifest.json"
        manifest_data = {
            "schema_version": 1,
            "scene_id": scene_id,
            "camera_angle": camera_angle,
            "resolution": resolution,
            "color_management": "sRGB",
            "beauty_asset_id": beauty_asset_id,
            "blender_version": res["blender_version"],
        }
        manifest_tmp.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")
        manifest_asset_id = self._register_asset(
            project_id=project_id,
            kind="render_manifest",
            relpath=f"renders/{render_id[:8]}/{camera_angle}/manifest.json",
            src_path=manifest_tmp,
            mime="application/json",
            provenance={"engine": "blender.headless"},
            job_id=job_id,
            role="render_manifest",
        )
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO render_sets
                   (id, project_id, scene_id, camera_id, settings_json, beauty_asset_id, manifest_asset_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (render_id, project_id, scene_id, camera_angle, json.dumps(manifest_data), beauty_asset_id, manifest_asset_id, utc_now()),
            )
        self.emit_event(job_id, "job.artifact", {"job_id": job_id, "render_set_id": render_id, "beauty_asset_id": beauty_asset_id})

    def _run_mockup(self, job_id: str, project_id: str, payload: dict[str, Any]) -> None:
        staging = self.workspace_root / "projects" / project_id / ".jobs" / job_id / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        render_asset_id = payload["render_asset_id"]
        artwork_asset_id = payload.get("artwork_asset_id")
        fidelity = payload.get("fidelity_requested", "layered_psd")

        with self.db.transaction() as conn:
            render_row = conn.execute(
                "SELECT relpath FROM assets WHERE id=? AND project_id=?", (render_asset_id, project_id)
            ).fetchone()
        if not render_row:
            raise ValueError(f"Render asset {render_asset_id} not found in project {project_id}")

        beauty_path = safe_resolve_within(self.workspace_root, f"projects/{project_id}/{render_row['relpath']}")
        artwork_path_str = self._resolve_artwork_path(project_id, artwork_asset_id)
        artwork_path = Path(artwork_path_str) if artwork_path_str else None

        self.emit_event(job_id, "job.progress", {"job_id": job_id, "stage": "psd_build", "message": "Building and validating layered PSD"})
        recipe = build_layered_psd_mockup(
            beauty_png_path=beauty_path,
            output_dir=staging / "psd",
            project_id=project_id,
            artwork_png_path=artwork_path,
            fidelity_requested=fidelity,
        )

        recipe_id = str(uuid.uuid4())
        prefix = f"mockups/{recipe_id[:8]}"
        psd_asset_id = self._register_asset(
            project_id=project_id,
            kind="psd",
            relpath=f"{prefix}/mockup.psd",
            src_path=Path(recipe["outputs"]["mockup_psd"]),
            mime="image/vnd.adobe.photoshop",
            provenance={"engine": "psd.layered", "fidelity_actual": recipe["fidelity_actual"]},
            width=recipe["canvas"]["width"],
            height=recipe["canvas"]["height"],
            job_id=job_id,
            role="mockup_psd",
        )
        preview_asset_id = self._register_asset(
            project_id=project_id,
            kind="mockup_preview",
            relpath=f"{prefix}/preview.png",
            src_path=Path(recipe["outputs"]["preview_png"]),
            mime="image/png",
            provenance={"engine": "psd.layered"},
            width=recipe["canvas"]["width"],
            height=recipe["canvas"]["height"],
            job_id=job_id,
            role="mockup_preview",
        )
        recipe_asset_id = self._register_asset(
            project_id=project_id,
            kind="mockup_recipe",
            relpath=f"{prefix}/recipe.json",
            src_path=Path(recipe["outputs"]["recipe_json"]),
            mime="application/json",
            provenance={"engine": "psd.layered"},
            job_id=job_id,
            role="mockup_recipe",
        )

        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO mockup_recipes
                   (id, project_id, psd_asset_id, preview_asset_id, slot_json, recipe_asset_id, fidelity_actual, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (recipe_id, project_id, psd_asset_id, preview_asset_id, json.dumps(recipe["validation"]), recipe_asset_id, recipe["fidelity_actual"], utc_now()),
            )
        self.emit_event(job_id, "job.artifact", {"job_id": job_id, "mockup_id": recipe_id, "psd_asset_id": psd_asset_id, "preview_asset_id": preview_asset_id})
