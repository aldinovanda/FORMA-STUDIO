"""Optional Stable Fast 3D pack, with no runtime installer or remote model lookup."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps

from engines.vision.quality.qc import remove_background_ai

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "FormaWorkspace" / "packs" / "sf3d"
UPSTREAM = PACK / "source"
PYTHON = PACK / ".venv" / "bin" / "python"
WEIGHTS = PACK / "weights"
WORKER = Path(__file__).with_name("sf3d_worker.py")


def probe_sf3d() -> dict[str, Any]:
    required = [PYTHON, UPSTREAM/"sf3d"/"system.py", WEIGHTS/"config.yaml", WEIGHTS/"model.safetensors"]
    missing = [p.name for p in required if not p.is_file()]
    return {"availability": "unavailable" if missing else "ready",
            "reason_code": "MISSING_LOCAL_AI_PACK" if missing else None,
            "reason_message": "Optional local SF3D pack missing: " + ", ".join(missing) if missing else "Files present; runtime compatibility not verified."}


def run_sf3d(image: Path, output: Path, quality: str, canceled: Callable[[],bool]) -> Path:
    if probe_sf3d()["availability"] != "ready":
        raise RuntimeError("ENGINE_UNAVAILABLE: SF3D pack missing")
    output.mkdir(parents=True,exist_ok=True)
    with Image.open(image) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGBA")
        im.thumbnail((1024,1024),Image.Resampling.LANCZOS)
    if im.getchannel("A").getextrema()[0] == 255:
        im = remove_background_ai(im.convert("RGB")).convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 64 else 0).getbbox()
    if box is None:
        raise ValueError("PHOTO_QC_FAILED: empty foreground")
    im = im.crop(box)
    im.thumbnail((435,435),Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA",(512,512),(0,0,0,0))
    canvas.paste(im,((512-im.width)//2,(512-im.height)//2))
    prepared = output/"input.png"
    canvas.save(prepared)
    result = output/"mesh.glb"
    result.unlink(missing_ok=True)
    env = {**os.environ,"HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1","HF_DATASETS_OFFLINE":"1",
           "SF3D_USE_CPU":"1","PYTORCH_ENABLE_MPS_FALLBACK":"1","PYTHONNOUSERSITE":"1"}
    args = [str(PYTHON),str(WORKER),str(UPSTREAM),str(WEIGHTS),str(prepared),str(result),str(1024 if quality=="high" else 512)]
    if canceled():
        raise InterruptedError("JOB_CANCELED")
    with (output/"sf3d.log").open("w+") as log:
        proc = subprocess.Popen(args,cwd=UPSTREAM,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        deadline = time.monotonic()+900
        try:
            while proc.poll() is None:
                if canceled():
                    raise InterruptedError("JOB_CANCELED")
                if time.monotonic() >= deadline:
                    raise RuntimeError("SF3D CPU inference exceeded local budget")
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        if proc.returncode != 0 or not result.is_file() or result.stat().st_size < 32:
            log.seek(0,os.SEEK_END)
            log.seek(max(0,log.tell()-1500))
            raise RuntimeError("Local SF3D failed: "+log.read()[-1000:])
    return result
