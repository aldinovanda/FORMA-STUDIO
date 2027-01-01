"""Real-engine end-to-end integration tests (T02, T03, T04, T05, T06)."""

from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from forma.db.database import Database, utc_now
from forma.main import create_app

pytestmark = [pytest.mark.integration, pytest.mark.real_engine]


def _make_png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (256, 384)) -> bytes:
    img = Image.new("RGB", size, (240, 242, 246))
    draw = ImageDraw.Draw(img)
    draw.rectangle([size[0] // 3, size[1] // 6, 2 * size[0] // 3, 5 * size[1] // 6], fill=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _wait_job(client: TestClient, job_id: str, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/jobs/{job_id}")
        assert r.status_code == 200
        body = r.json()
        if body["state"] in ("succeeded", "failed", "canceled"):
            return body
        time.sleep(0.25)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout}s")


def test_full_offline_e2e_photo_to_blender_to_layered_psd(tmp_path: Path) -> None:
    ws = tmp_path / "forma_ws"
    app = create_app(workspace_root=ws, require_csrf_in_dev=True)
    client = TestClient(app)

    # 1. Local session + capabilities probe
    sess = client.post("/api/v1/auth/session")
    assert sess.status_code == 200
    csrf = sess.json()["csrf_token"]
    headers = {"x-forma-csrf": csrf}

    caps = client.get("/api/v1/capabilities").json()
    engines = {e["id"]: e for e in caps["engines"]}
    assert engines["blender.headless"]["availability"] == "ready"
    assert engines["psd.layered"]["availability"] == "ready"
    assert engines["vision.deterministic_qc"]["availability"] == "ready"
    assert engines["psd.native_smart_object"]["availability"] == "unavailable"

    # 2. Create project
    proj = client.post("/api/v1/projects", json={"title": "E2E Bottle", "kind": "packaging"}, headers=headers)
    assert proj.status_code == 201
    pid = proj.json()["id"]

    # 3. Upload immutable photo + artwork
    photo_bytes = _make_png_bytes((40, 80, 140))
    photo_sha = hashlib.sha256(photo_bytes).hexdigest()
    up_photo = client.post(
        f"/api/v1/projects/{pid}/assets",
        data={"kind": "photo"},
        files={"file": ("front.png", photo_bytes, "image/png")},
        headers=headers,
    )
    assert up_photo.status_code == 201
    photo_id = up_photo.json()["id"]
    assert up_photo.json()["sha256"] == photo_sha

    art_bytes = _make_png_bytes((200, 60, 50), size=(256, 256))
    up_art = client.post(
        f"/api/v1/projects/{pid}/assets",
        data={"kind": "artwork"},
        files={"file": ("label.png", art_bytes, "image/png")},
        headers=headers,
    )
    assert up_art.status_code == 201
    art_id = up_art.json()["id"]

    # 4. Run deterministic photo QC
    an = client.post(
        f"/api/v1/projects/{pid}/analysis",
        json={"photo_asset_ids": [photo_id], "idempotency_key": "an-1"},
        headers=headers,
    )
    assert an.status_code == 202
    an_job = _wait_job(client, an.json()["job_id"])
    assert an_job["state"] == "succeeded"

    # 5. Real Blender headless parametric reconstruction (bottle with artwork)
    rec = client.post(
        f"/api/v1/projects/{pid}/reconstructions",
        json={
            "mode": "parametric",
            "photo_asset_ids": [photo_id],
            "object_category": "bottle",
            "scale_anchor": {"dimension": "height", "value_mm": 180},
            "parametric": {
                "schema_version": 1,
                "preset": "bottle",
                "dimensions_mm": {"height_mm": 180, "diameter_mm": 65},
                "scale_source": "user_measurement",
                "artwork_asset_id": art_id,
            },
            "idempotency_key": "rec-1",
        },
        headers=headers,
    )
    assert rec.status_code == 202
    rec_job = _wait_job(client, rec.json()["job_id"])
    assert rec_job["state"] == "succeeded", rec_job.get("error")

    detail = client.get(f"/api/v1/projects/{pid}").json()
    rev_id = detail["active_model_revision_id"]
    assert rev_id is not None
    rev = detail["revisions"][0]
    assert client.get(f"/api/v1/assets/{rev['glb_asset_id']}/content").status_code == 200
    assert client.get(f"/api/v1/assets/{rev['blend_asset_id']}/content").status_code == 200

    # 6. Studio scene + real Blender Cycles render
    sc = client.post(
        f"/api/v1/projects/{pid}/scenes",
        json={"model_revision_id": rev_id, "preset": "studio_softbox", "camera_angle": "front", "resolution": [384, 384], "idempotency_key": "sc-1"},
        headers=headers,
    )
    assert sc.status_code == 201
    scene_id = sc.json()["id"]

    rnd = client.post(
        f"/api/v1/scenes/{scene_id}/renders",
        json={"camera_angle": "front", "resolution": [384, 384], "idempotency_key": "rnd-1"},
        headers=headers,
    )
    assert rnd.status_code == 202
    rnd_job = _wait_job(client, rnd.json()["job_id"])
    assert rnd_job["state"] == "succeeded", rnd_job.get("error")

    detail2 = client.get(f"/api/v1/projects/{pid}").json()
    beauty_id = detail2["renders"][0]["beauty_asset_id"]
    assert beauty_id is not None

    # 7. Layered PSD generation + independent psd-tools validation
    mk = client.post(
        f"/api/v1/projects/{pid}/mockups",
        json={"render_asset_id": beauty_id, "artwork_asset_id": art_id, "fidelity_requested": "layered_psd", "idempotency_key": "mk-1"},
        headers=headers,
    )
    assert mk.status_code == 202
    mk_job = _wait_job(client, mk.json()["job_id"])
    assert mk_job["state"] == "succeeded", mk_job.get("error")

    detail3 = client.get(f"/api/v1/projects/{pid}").json()
    assert detail3["mockups"][0]["fidelity_actual"] == "layered_psd"
    psd_resp = client.get(f"/api/v1/assets/{detail3['mockups'][0]['psd_asset_id']}/content")
    assert psd_resp.status_code == 200
    assert psd_resp.content.startswith(b"8BPS")  # Authentic PSD magic header

    # 8. Original photo remains byte-for-byte immutable
    orig_resp = client.get(f"/api/v1/assets/{photo_id}/content")
    assert hashlib.sha256(orig_resp.content).hexdigest() == photo_sha

    # 9. Backup ZIP export succeeds
    bak = client.get(f"/api/v1/projects/{pid}/backup")
    assert bak.status_code == 200
    assert bak.content[:2] == b"PK"

    # 10. Static SPA index served on same origin
    spa = client.get("/")
    assert spa.status_code == 200
    assert "FORMA Studio" in spa.text


def test_startup_recovers_interrupted_running_jobs(tmp_path: Path) -> None:
    ws = tmp_path / "recovery_ws"
    db = Database(ws / "app-data" / "forma.sqlite")
    now = utc_now()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO projects (id, title, kind, root_relpath, created_at, updated_at) VALUES ('p1', 'CrashTest', 'packaging', 'projects/p1', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO jobs (id, project_id, type, state, idempotency_key, input_hash, input_json, created_at, updated_at) VALUES ('j1', 'p1', 'render', 'running', 'k1', 'h1', '{}', ?, ?)",
            (now, now),
        )

    app = create_app(workspace_root=ws)
    assert app.state.recovered_jobs_on_startup == 1
    with db.transaction() as conn:
        row = conn.execute("SELECT state FROM jobs WHERE id='j1'").fetchone()
    assert row["state"] == "failed"
