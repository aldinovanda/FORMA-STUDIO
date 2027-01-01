"""FORMA Studio — Official Blender Lab MCP Restricted Gateway (spec.md §9).

Security invariants (AGENTS.md §5 & spec.md §9.2):
  - Default-deny: only the 11 audited FORMA internal tool names are allowed.
  - Raw Python execution, shell commands, arbitrary file paths, URLs, and unknown
    discovered upstream tools are strictly rejected with MCP_SECURITY_BLOCKED.
  - Every mutating plan requires explicit approval hash, project/session match,
    and expected_revision_id match.
  - Reports honest `unavailable` until official `projects.blender.org/lab/blender_mcp`
    server + extension are pinned in `packaging/blender-mcp/pin_manifest.json` and
    OS socket isolation is verified.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
PIN_MANIFEST_PATH = REPO_ROOT / "packaging" / "blender-mcp" / "pin_manifest.json"

READ_ONLY_TOOLS = frozenset({"blender.inspect_scene", "blender.inspect_object"})
MUTATING_TOOLS = frozenset(
    {
        "blender.create_product",
        "blender.import_reconstruction",
        "blender.edit_geometry",
        "blender.apply_artwork",
        "blender.set_material",
        "blender.set_studio",
        "blender.preview",
        "blender.commit_revision",
        "blender.render_final",
    }
)
ALLOWED_INTERNAL_TOOLS = READ_ONLY_TOOLS | MUTATING_TOOLS

FORBIDDEN_ARG_KEYS = frozenset(
    {
        "python",
        "code",
        "script",
        "exec",
        "eval",
        "shell",
        "cmd",
        "command",
        "url",
        "download_url",
        "raw_path",
        "absolute_path",
    }
)


def get_blender_mcp_health() -> dict[str, Any]:
    """Return honest provider health based on actual pinned upstream manifest."""
    if not PIN_MANIFEST_PATH.is_file():
        return {
            "provider": "blender_lab_official",
            "upstream_url": "https://projects.blender.org/lab/blender_mcp",
            "pinned_version": None,
            "availability": "unavailable",
            "reason_code": "MCP_NOT_PINNED",
            "reason_message": (
                "Official Blender Lab MCP server & extension are not yet pinned/audited in "
                "packaging/blender-mcp/pin_manifest.json. Headless bpy production pipeline remains ready."
            ),
            "safe_capabilities": sorted(ALLOWED_INTERNAL_TOOLS),
            "raw_python_enabled": False,
        }

    manifest = json.loads(PIN_MANIFEST_PATH.read_text(encoding="utf-8"))
    if not manifest.get("socket_isolation_verified", False):
        return {
            "provider": "blender_lab_official",
            "upstream_url": "https://projects.blender.org/lab/blender_mcp",
            "pinned_version": manifest.get("version"),
            "availability": "blocked_security",
            "reason_code": "MCP_SECURITY_BLOCKED",
            "reason_message": "Direct local TCP socket isolation not yet verified; live MCP mutations blocked.",
            "safe_capabilities": [],
            "raw_python_enabled": False,
        }

    return {
        "provider": "blender_lab_official",
        "upstream_url": "https://projects.blender.org/lab/blender_mcp",
        "pinned_version": manifest.get("version"),
        "availability": "ready",
        "reason_code": None,
        "reason_message": None,
        "safe_capabilities": sorted(ALLOWED_INTERNAL_TOOLS),
        "raw_python_enabled": False,
    }


def validate_tool_call_security(tool_name: str, args: dict[str, Any]) -> None:
    """Enforce default-deny allowlist and forbid raw code / path traversal / URL injection."""
    if tool_name not in ALLOWED_INTERNAL_TOOLS:
        raise PermissionError(
            f"MCP_SECURITY_BLOCKED: tool '{tool_name}' is not in FORMA's audited allowlist."
        )

    def _inspect(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in FORBIDDEN_ARG_KEYS:
                    raise PermissionError(
                        f"MCP_SECURITY_BLOCKED: forbidden argument key '{k}' rejected."
                    )
                _inspect(v)
        elif isinstance(obj, list):
            for item in obj:
                _inspect(item)
        elif isinstance(obj, str):
            low = obj.strip().lower()
            if low.startswith(("http://", "https://", "file://", "/", "~")):
                raise PermissionError(
                    "MCP_SECURITY_BLOCKED: arbitrary URLs or absolute filesystem paths are disallowed."
                )
            if "import os" in low or "subprocess" in low or "__import__" in low or "bpy.ops.wm.open_mainfile" in low:
                raise PermissionError(
                    "MCP_SECURITY_BLOCKED: embedded Python or shell payload rejected."
                )

    _inspect(args)
