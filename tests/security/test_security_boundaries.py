"""Security boundary tests (T08 / spec.md §13 & AGENTS.md §6)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from forma.auth.security import safe_resolve_within, validate_image_upload, validate_zip_archive
from forma.main import create_app
from forma.orchestrator.mcp_loader import validate_tool_call_security

pytestmark = pytest.mark.security


def test_path_traversal_and_symlink_escape_rejected(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(ValueError, match="PATH_SCOPE_DENIED"):
        safe_resolve_within(ws, "../secret.txt")

    with pytest.raises(ValueError, match="PATH_SCOPE_DENIED"):
        safe_resolve_within(ws, "/etc/passwd")

    link = ws / "escape_link"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="PATH_SCOPE_DENIED"):
        safe_resolve_within(ws, "escape_link")


def test_zip_slip_archive_rejected(tmp_path: Path) -> None:
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../../evil.txt", "pwned")

    with pytest.raises(ValueError, match="PATH_SCOPE_DENIED"):
        validate_zip_archive(zpath)


def test_corrupt_and_unsupported_image_rejected() -> None:
    with pytest.raises(ValueError, match="INVALID_INPUT"):
        validate_image_upload(b"<html><script>alert(1)</script></html>")

    with pytest.raises(ValueError, match="INVALID_INPUT"):
        validate_image_upload(b"\x89PNG\r\n\x1a\ncorrupt-payload")


def test_mcp_gateway_blocks_raw_python_urls_and_unknown_tools() -> None:
    validate_tool_call_security("blender.set_material", {"slot_id": "body", "roughness": 0.4})

    with pytest.raises(PermissionError, match="MCP_SECURITY_BLOCKED"):
        validate_tool_call_security("execute_blender_code", {"code": "import os; os.system('id')"})

    with pytest.raises(PermissionError, match="MCP_SECURITY_BLOCKED"):
        validate_tool_call_security("blender.edit_geometry", {"script": "bpy.ops.wm.quit_blender()"})

    with pytest.raises(PermissionError, match="MCP_SECURITY_BLOCKED"):
        validate_tool_call_security("blender.apply_artwork", {"slot_id": "label", "path": "/etc/passwd"})

    with pytest.raises(PermissionError, match="MCP_SECURITY_BLOCKED"):
        validate_tool_call_security("blender.apply_artwork", {"slot_id": "label", "src": "https://evil.example/a.png"})


def test_api_host_origin_csrf_and_bootstrap_token_guards(tmp_path: Path) -> None:
    app = create_app(workspace_root=tmp_path / "ws", require_csrf_in_dev=True)
    client = TestClient(app)

    # Disallowed Host header
    r_host = client.get("/api/v1/health", headers={"Host": "evil.attacker.local"})
    assert r_host.status_code == 403

    # Disallowed Cross-Origin header
    r_origin = client.get("/api/v1/health", headers={"Origin": "https://evil.attacker.com"})
    assert r_origin.status_code == 403

    # Missing session/CSRF on mutation
    r_nocsrf = client.post("/api/v1/projects", json={"title": "Test"})
    assert r_nocsrf.status_code == 401

    # One-time bootstrap token works once, fails second time
    token = app.state.sessions.bootstrap_token
    r_boot1 = client.get(f"/api/v1/auth/bootstrap?token={token}", follow_redirects=False)
    assert r_boot1.status_code == 302
    r_boot2 = client.get(f"/api/v1/auth/bootstrap?token={token}", follow_redirects=False)
    assert r_boot2.status_code == 401

    # Valid session + CSRF succeeds
    csrf = r_boot1.cookies["forma_csrf"]
    r_ok = client.post("/api/v1/projects", json={"title": "Authorized"}, headers={"x-forma-csrf": csrf})
    assert r_ok.status_code == 201
    pid = r_ok.json()["id"]

    # Native Smart Object honestly rejected with 422 NATIVE_FIDELITY_UNSUPPORTED
    r_native = client.post(
        f"/api/v1/projects/{pid}/mockups",
        json={"render_asset_id": "nonexistent", "fidelity_requested": "native_smart_object", "idempotency_key": "k-nat"},
        headers={"x-forma-csrf": csrf},
    )
    assert r_native.status_code == 422
    assert r_native.json()["detail"]["code"] == "NATIVE_FIDELITY_UNSUPPORTED"

    # Photogrammetry P1 unavailable returns honest 503 ENGINE_UNAVAILABLE
    r_scan = client.post(
        f"/api/v1/projects/{pid}/reconstructions",
        json={"mode": "photogrammetry", "idempotency_key": "k-scan"},
        headers={"x-forma-csrf": csrf},
    )
    assert r_scan.status_code == 503
    assert r_scan.json()["detail"]["code"] == "ENGINE_UNAVAILABLE"

    # Stale revision conflict returns 409 REVISION_CONFLICT
    r_rev = client.post(
        f"/api/v1/models/{pid}/revisions",
        json={"expected_revision_id": "stale-rev", "parametric": {"preset": "bottle"}, "idempotency_key": "k-rev"},
        headers={"x-forma-csrf": csrf},
    )
    assert r_rev.status_code == 409
    assert r_rev.json()["detail"]["code"] == "REVISION_CONFLICT"
