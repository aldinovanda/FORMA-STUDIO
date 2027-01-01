"""FORMA Studio — TripoSR Single-Image AI 3D Adapter (MIT, 100% Offline once weights are cached).

Upstream repository: https://github.com/VAST-AI-Research/TripoSR (MIT License)
Cloned locally into: engines/reconstruction/generative/triposr/
Isolated venv:       engines/reconstruction/generative/triposr/.venv-triposr
Offline weights:     FormaWorkspace/packs/triposr/{model.ckpt, config.yaml}
"""

from __future__ import annotations

import subprocess
import os
import signal
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageOps

from engines.vision.quality.qc import remove_background_ai

REPO_ROOT = Path(__file__).resolve().parents[3]
TRIPOSR_DIR = REPO_ROOT / "engines" / "reconstruction" / "generative" / "triposr"
TRIPOSR_PYTHON = TRIPOSR_DIR / ".venv-triposr" / "bin" / "python"
TRIPOSR_WEIGHTS_DIR = REPO_ROOT / "FormaWorkspace" / "packs" / "triposr"


def probe_triposr() -> dict[str, Any]:
    repo_present = (TRIPOSR_DIR / "run.py").is_file()
    venv_present = TRIPOSR_PYTHON.is_file()
    weights_present = (TRIPOSR_WEIGHTS_DIR / "model.ckpt").is_file() and (
        TRIPOSR_WEIGHTS_DIR / "config.yaml"
    ).is_file()

    if repo_present and venv_present and weights_present:
        return {
            "availability": "ready",
            "repo_path": str(TRIPOSR_DIR),
            "python_path": str(TRIPOSR_PYTHON),
            "weights_path": str(TRIPOSR_WEIGHTS_DIR),
            "reason_code": None,
            "reason_message": None,
        }

    missing = []
    if not repo_present:
        missing.append("TripoSR repo")
    if not venv_present:
        missing.append(".venv-triposr runtime")
    if not weights_present:
        missing.append("local model.ckpt + config.yaml")

    return {
        "availability": "unavailable",
        "repo_path": str(TRIPOSR_DIR) if repo_present else None,
        "python_path": str(TRIPOSR_PYTHON) if venv_present else None,
        "weights_path": str(TRIPOSR_WEIGHTS_DIR) if weights_present else None,
        "reason_code": "TRIPOSR_NOT_READY",
        "reason_message": f"Missing {', '.join(missing)}. Run ./scripts/dev/install-triposr to enable offline neural 3D.",
    }


def _prepare_triposr_input(image_path: Path, out_png: Path) -> Path:
    """Use offline neural AI background removal (u2net) and center onto 512x512 neutral gray square."""
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        # Limit max input size before neural matting for fast, crisp cutout
        w, h = img.size
        if max(w, h) > 1024:
            s = 1024.0 / max(w, h)
            img = img.resize((int(w * s), int(h * s)), Image.Resampling.LANCZOS)

    cutout = remove_background_ai(img).convert("RGBA")
    alpha = np.asarray(cutout.split()[-1], dtype=np.uint8)
    ys, xs = np.where(alpha > 40)
    if len(xs) > 10 and len(ys) > 10:
        crop_box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        fg_rgba = cutout.crop(crop_box)
    else:
        fg_rgba = cutout

    # Composite centered at 85% of 512x512 neutral gray (127,127,127)
    canvas = Image.new("RGB", (512, 512), (127, 127, 127))
    target = int(512 * 0.85)
    fg_w, fg_h = fg_rgba.size
    ratio = target / max(fg_w, fg_h)
    new_size = (max(1, int(fg_w * ratio)), max(1, int(fg_h * ratio)))
    fg_resized = fg_rgba.resize(new_size, Image.Resampling.LANCZOS)
    offset = ((512 - new_size[0]) // 2, (512 - new_size[1]) // 2)
    canvas.paste(fg_resized.convert("RGB"), offset, fg_resized.split()[-1])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, format="PNG")
    return out_png


def run_triposr_image_to_mesh(image_path: Path, output_dir: Path, quality: str = "balanced", canceled: Callable[[], bool] = lambda: False) -> Path:
    """Run TripoSR completely offline (tries Apple Silicon MPS first, falls back to CPU)."""
    status = probe_triposr()
    if status["availability"] != "ready":
        raise RuntimeError(status["reason_message"] or "TripoSR not ready")

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "0").mkdir(parents=True, exist_ok=True)
    prepared = _prepare_triposr_input(image_path, output_dir / "triposr_input.png")

    last_err = ""
    for device in ("mps", "cpu"):
        argv = [
            str(TRIPOSR_PYTHON),
            str(TRIPOSR_DIR / "run.py"),
            str(prepared),
            "--device",
            device,
            "--pretrained-model-name-or-path",
            str(TRIPOSR_WEIGHTS_DIR),
            "--no-remove-bg",
            "--mc-resolution",
            str({"fast": 128, "balanced": 256, "high": 320}.get(quality, 256)),
            "--output-dir",
            str(output_dir),
            "--model-save-format",
            "glb",
        ]
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}
        glb = output_dir / "0" / "mesh.glb"
        glb.unlink(missing_ok=True)
        if canceled():
            raise InterruptedError("JOB_CANCELED")
        with (output_dir / f"{device}.log").open("w+") as log:
            proc = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, text=True, env=env, start_new_session=True)
            deadline = time.monotonic() + 300
            try:
                while proc.poll() is None:
                    if canceled():
                        raise InterruptedError("JOB_CANCELED")
                    if time.monotonic() >= deadline:
                        last_err = f"{device} inference timed out"
                        break
                    time.sleep(0.25)
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
            if proc.returncode == 0 and glb.is_file():
                return glb
            log.seek(0, os.SEEK_END)
            log.seek(max(0, log.tell() - 1000))
            last_err = log.read()[-600:] or last_err
    raise RuntimeError(f"TripoSR failed: {last_err}")
