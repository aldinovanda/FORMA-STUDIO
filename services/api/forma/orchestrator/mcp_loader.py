"""Loader for integrations/blender-mcp/official_adapter/gateway.py (directory uses hyphen per AGENTS.md)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

_GATEWAY_PATH = Path(__file__).resolve().parents[4] / "integrations" / "blender-mcp" / "official_adapter" / "gateway.py"


def _load_gateway() -> Any:
    spec = importlib.util.spec_from_file_location("forma_blender_mcp_gateway", _GATEWAY_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_mod = _load_gateway()
get_blender_mcp_health = _mod.get_blender_mcp_health
validate_tool_call_security = _mod.validate_tool_call_security
ALLOWED_INTERNAL_TOOLS = _mod.ALLOWED_INTERNAL_TOOLS
