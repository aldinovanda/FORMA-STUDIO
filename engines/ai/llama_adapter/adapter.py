"""FORMA Studio — Embedded llama.cpp Vision/Assistant Adapter (spec.md §7.1).

Strictly offline:
  - Never passes `-hf` or remote download flags to `llama-server`.
  - Never falls back silently to cloud APIs.
  - Validates all proposed plans against canonical strict schemas; untrusted model output
    never executes raw Python, shell commands, or arbitrary filesystem operations.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from forma.schemas.models import BlenderPlanCreate, BlenderToolCall

PROMPT_VERSION = "forma-assistant-v1.0"

_LLAMA_LOCK = threading.Lock()
_LLAMA_PROC: subprocess.Popen[str] | None = None
_LLAMA_PORT: int | None = None


def _pick_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def ensure_llama_server_running(runtime: dict[str, Any]) -> str:
    """Start private loopback llama-server on demand (Metal first, CPU fallback, strictly offline)."""
    global _LLAMA_PROC, _LLAMA_PORT
    with _LLAMA_LOCK:
        if _LLAMA_PROC is not None and _LLAMA_PROC.poll() is None and _LLAMA_PORT is not None:
            return f"http://127.0.0.1:{_LLAMA_PORT}"

        compute_mode = os.environ.get("FORMA_LLAMA_COMPUTE_MODE", "auto")
        profiles = (
            [["--gpu-layers", "0", "--no-mmproj-offload", "--device", "none", "-t", "6"]]
            if compute_mode == "cpu_only"
            else [
                [],  # Default Metal/GPU offload
                ["--gpu-layers", "0", "--no-mmproj-offload", "--device", "none", "-t", "6"],  # Local CPU fallback
            ]
        )
        last_err = "unknown error"
        with httpx.Client(trust_env=False) as client:
            for extra_flags in profiles:
                port = _pick_free_loopback_port()
                argv = build_offline_llama_argv(
                    binary=runtime["binary"],
                    model_path=runtime["model_path"],
                    mmproj_path=runtime["mmproj_path"],
                    port=port,
                    ctx_size=2048,
                ) + extra_flags
                proc = subprocess.Popen(
                    argv,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    start_new_session=True,
                )
                base_url = f"http://127.0.0.1:{port}"
                timeout_s = 12.0 if not extra_flags else 18.0
                deadline = time.monotonic() + timeout_s
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        last_err = f"llama-server exited early with code {proc.returncode}"
                        break
                    try:
                        r = client.get(f"{base_url}/health", timeout=1.5)
                        if r.status_code == 200:
                            _LLAMA_PROC = proc
                            _LLAMA_PORT = port
                            return base_url
                    except Exception:
                        pass
                    time.sleep(0.4)
                else:
                    proc.terminate()
                    last_err = f"llama-server did not become ready within {int(timeout_s)}s"
        raise RuntimeError(last_err)


def locate_llama_runtime() -> dict[str, Any]:
    """Probe local filesystem for bundled llama-server binary and Qwen3-VL GGUF + mmproj."""
    binary = (
        os.environ.get("FORMA_LLAMA_SERVER")
        or shutil.which("llama-server")
        or ("/opt/homebrew/bin/llama-server" if Path("/opt/homebrew/bin/llama-server").is_file() else None)
    )
    repo_root = Path(__file__).resolve().parents[3]
    default_pack = repo_root / "FormaWorkspace" / "packs" / "assistant"
    model_path = os.environ.get("FORMA_VLM_MODEL_PATH") or (
        str(default_pack / "model.gguf") if (default_pack / "model.gguf").is_file() else None
    )
    mmproj_path = os.environ.get("FORMA_VLM_MMPROJ_PATH") or (
        str(default_pack / "mmproj.gguf") if (default_pack / "mmproj.gguf").is_file() else None
    )

    binary_ok = bool(binary and Path(binary).is_file())
    model_ok = bool(model_path and Path(model_path).is_file())
    mmproj_ok = bool(mmproj_path and Path(mmproj_path).is_file())

    if binary_ok and model_ok and mmproj_ok:
        return {
            "availability": "ready",
            "binary": str(Path(binary).resolve()),
            "model_path": str(Path(model_path).resolve()),
            "mmproj_path": str(Path(mmproj_path).resolve()),
            "reason_code": None,
            "reason_message": None,
        }

    missing = []
    if not binary_ok:
        missing.append("llama-server")
    if not model_ok:
        missing.append("Qwen3-VL GGUF")
    if not mmproj_ok:
        missing.append("mmproj")

    return {
        "availability": "unavailable",
        "binary": binary,
        "model_path": model_path,
        "mmproj_path": mmproj_path,
        "reason_code": "MISSING_LOCAL_AI_PACK",
        "reason_message": (
            f"llama-server ready; add local {', '.join(missing)} weights to FormaWorkspace/packs/assistant/."
            if binary_ok
            else f"Missing local {', '.join(missing)}. Offline policy disables cloud fallback."
        ),
    }


def build_offline_llama_argv(
    binary: str,
    model_path: str,
    mmproj_path: str,
    port: int,
    ctx_size: int = 4096,
) -> list[str]:
    """Build safe argv for private loopback llama-server without any remote download flags."""
    return [
        binary,
        "--model",
        model_path,
        "--mmproj",
        mmproj_path,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--ctx-size",
        str(ctx_size),
    ]


def run_llama_cli_fallback(runtime: dict[str, Any], user_text: str) -> str:
    """Zero-socket subprocess fallback via llama-completion when loopback TCP is sandboxed."""
    cli_bin = shutil.which("llama-completion") or "/opt/homebrew/bin/llama-completion"
    if not Path(cli_bin).is_file():
        raise RuntimeError("llama-completion binary not found")
    prompt = (
        "<|im_start|>system\n"
        "You are FORMA Studio's local offline packaging & 3D creative assistant. "
        "Reply concisely in the user's language (Indonesian or English).<|im_end|>\n"
        f"<|im_start|>user\n{user_text}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )
    argv = [
        cli_bin,
        "--model",
        runtime["model_path"],
        "--prompt",
        prompt,
        "--n-predict",
        "128",
        "--ctx-size",
        "1024",
        "--gpu-layers",
        "0",
        "--device",
        "none",
        "-t",
        "6",
        "--no-display-prompt",
        "--single-turn",
        "--log-disable",
    ]
    proc = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"llama-completion exited {proc.returncode}")
    out = proc.stdout.strip()
    for stop in ("<|im_end|>", "<|endoftext|>", "[end of text]"):
        if stop in out:
            out = out.split(stop, 1)[0].strip()
    return out or "Local Qwen3-VL ready."


def canonical_plan_hash(plan_dict: dict[str, Any]) -> str:
    canonical = json.dumps(plan_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def parse_and_validate_assistant_plan(
    raw_text: str,
    expected_revision_id: str,
) -> tuple[dict[str, Any], str]:
    """Validate structured JSON plan strictly; reject unknown tools or raw code execution."""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"INVALID_PLAN: malformed JSON ({exc})") from exc

    if not isinstance(parsed, dict) or "steps" not in parsed:
        raise ValueError("INVALID_PLAN: plan must be an object containing 'steps'")

    plan = BlenderPlanCreate(
        expected_revision_id=expected_revision_id,
        steps=[BlenderToolCall.model_validate(s) for s in parsed["steps"]],
    )
    plan_dict = plan.model_dump()
    return plan_dict, canonical_plan_hash(plan_dict)


def propose_deterministic_assistant_reply(
    user_text: str,
    project_id: str,
    active_revision_id: str | None,
) -> dict[str, Any]:
    """Honest offline fallback when llama-server weights are not bundled yet.

    Clearly states local VLM status and proposes a validated typed parametric/studio
    suggestion without fabricating AI inference or calling any remote API.
    """
    runtime = locate_llama_runtime()
    lower = user_text.lower()

    suggested_preset = None
    for candidate in ("bottle", "box", "can", "jar", "tube"):
        if candidate in lower:
            suggested_preset = candidate
            break

    proposed_plan: dict[str, Any] | None = None
    plan_hash: str | None = None

    if active_revision_id and ("matte" in lower or "rough" in lower):
        plan_obj = BlenderPlanCreate(
            expected_revision_id=active_revision_id,
            steps=[
                BlenderToolCall(
                    tool="blender.set_material",
                    args={"slot_id": "body", "preset": "matte_plastic", "roughness": 0.68},
                )
            ],
        )
        proposed_plan = plan_obj.model_dump()
        plan_hash = canonical_plan_hash(proposed_plan)
    elif active_revision_id and ("cap" in lower or "tutup" in lower):
        plan_obj = BlenderPlanCreate(
            expected_revision_id=active_revision_id,
            steps=[
                BlenderToolCall(
                    tool="blender.edit_geometry",
                    args={"object_id": "cap", "allowed_operation": "scale_height", "factor": 0.85},
                )
            ],
        )
        proposed_plan = plan_obj.model_dump()
        plan_hash = canonical_plan_hash(proposed_plan)

    if runtime["availability"] != "ready":
        reply_text = (
            f"[Local VLM unavailable: {runtime['reason_message']}] "
            "Deterministic assistant helper active — no cloud API was called. "
        )
        if suggested_preset:
            reply_text += f"Detected packaging keyword '{suggested_preset}'; you can generate it directly in Reconstruct."
        elif proposed_plan:
            reply_text += "Prepared a typed edit plan for your approval (requires active revision and verified Blender gateway)."
        else:
            reply_text += "Use Reconstruct, Model, Studio, or Mockup controls, or bundle the local Qwen3-VL pack for full multimodal chat."
    else:
        try:
            base_url = ensure_llama_server_running(runtime)
            sys_prompt = (
                "You are FORMA Studio's local offline packaging & 3D creative assistant. "
                "Answer concisely in the user's language (Indonesian or English). "
                "Never claim CAD accuracy or invent unverified measurements."
            )
            with httpx.Client(trust_env=False) as client:
                resp = client.post(
                    f"{base_url}/v1/chat/completions",
                    json={
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_text},
                        ],
                        "max_tokens": 256,
                        "temperature": 0.3,
                    },
                    timeout=60.0,
                )
            resp.raise_for_status()
            data = resp.json()
            reply_text = data["choices"][0]["message"]["content"].strip()
        except Exception as exc:
            try:
                reply_text = run_llama_cli_fallback(runtime, user_text)
            except Exception as cli_exc:
                reply_text = f"[Local llama runtime note: {exc}; CLI: {cli_exc}] Deterministic fallback active — no cloud API was called."

    return {
        "prompt_version": PROMPT_VERSION,
        "runtime_availability": runtime["availability"],
        "message": reply_text,
        "proposed_plan": proposed_plan,
        "plan_hash": plan_hash,
        "requires_approval": proposed_plan is not None,
    }
