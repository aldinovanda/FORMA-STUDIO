"""FORMA Studio — Independent PSD Validator & Layered Mockup Assembler (P0).

Uses Node ag-psd writer to produce a layered PSD + mockup_recipe.json + preview.png,
then independently parses the generated PSD with psd-tools to verify dimensions,
layer hierarchy, composite integrity, and visual SSIM against the beauty render.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
from psd_tools import PSDImage

REPO_ROOT = Path(__file__).resolve().parents[3]
PSD_WRITER_SCRIPT = REPO_ROOT / "engines" / "psd" / "writer" / "write_psd.mjs"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_ssim_rgb(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """Global luminance/RGB structural similarity index (0..1) without heavy deps."""
    a = img_a.astype(np.float64)
    b = img_b.astype(np.float64)
    if a.shape != b.shape:
        raise ValueError(f"Shape mismatch: {a.shape} vs {b.shape}")
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_a = a.mean()
    mu_b = b.mean()
    var_a = a.var()
    var_b = b.var()
    cov = ((a - mu_a) * (b - mu_b)).mean()
    num = (2 * mu_a * mu_b + c1) * (2 * cov + c2)
    den = (mu_a**2 + mu_b**2 + c1) * (var_a + var_b + c2)
    return float(max(0.0, min(1.0, num / den)))


def validate_psd(
    psd_path: Path,
    expected_width: int,
    expected_height: int,
    reference_png_path: Path | None = None,
) -> dict[str, Any]:
    """Independently parse PSD with psd-tools and verify structure & composite."""
    psd = PSDImage.open(psd_path)
    layer_names: list[str] = []

    def walk(node: Any) -> None:
        for child in node:
            layer_names.append(child.name)
            if child.is_group():
                walk(child)

    walk(psd)

    composite_img = psd.composite()
    if composite_img is None:
        raise ValueError("PSD_VALIDATION_FAILED: composite image missing")

    w_ok = psd.width == expected_width
    h_ok = psd.height == expected_height
    required_layers = {"10_BACKGROUND", "40_CONTACT_SHADOW", "60_PRODUCT", "YOUR_DESIGN_HERE"}
    missing = sorted(required_layers - set(layer_names))

    ssim_score: float | None = None
    if reference_png_path and reference_png_path.is_file():
        ref = Image.open(reference_png_path).convert("RGB").resize((psd.width, psd.height))
        comp_rgb = composite_img.convert("RGB")
        ssim_score = round(compute_ssim_rgb(np.array(ref), np.array(comp_rgb)), 5)

    valid = w_ok and h_ok and not missing
    return {
        "valid": valid,
        "width": psd.width,
        "height": psd.height,
        "layer_names": layer_names,
        "missing_required_layers": missing,
        "composite_present": True,
        "ssim_vs_reference": ssim_score,
        "psd_sha256": sha256_file(psd_path),
    }


def build_layered_psd_mockup(
    beauty_png_path: Path,
    output_dir: Path,
    project_id: str,
    artwork_png_path: Path | None = None,
    fidelity_requested: str = "layered_psd",
) -> dict[str, Any]:
    """Assemble a P0 layered PSD + preview.png + mockup_recipe.json and validate it."""
    if fidelity_requested == "native_smart_object":
        raise ValueError(
            "NATIVE_FIDELITY_UNSUPPORTED: Native Smart Object PSD requires verified Photoshop UXP host round-trip (P1)."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    beauty = Image.open(beauty_png_path).convert("RGBA")
    width, height = beauty.size

    psd_path = output_dir / "mockup.psd"
    preview_path = output_dir / "preview.png"
    recipe_path = output_dir / "recipe.json"

    with tempfile.TemporaryDirectory(prefix="forma_psd_") as tmp:
        tmp_dir = Path(tmp)

        beauty_raw = tmp_dir / "beauty.rgba"
        beauty_raw.write_bytes(beauty.tobytes())

        # Contact shadow layer (subtle grounded elliptical shadow)
        shadow_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(shadow_img)
        draw.ellipse(
            [int(width * 0.28), int(height * 0.78), int(width * 0.72), int(height * 0.88)],
            fill=(15, 18, 24, 52),
        )
        shadow_raw = tmp_dir / "shadow.rgba"
        shadow_raw.write_bytes(shadow_img.tobytes())

        # Artwork / YOUR_DESIGN_HERE layer
        if artwork_png_path and artwork_png_path.is_file():
            art = Image.open(artwork_png_path).convert("RGBA")
            art_w, art_h = int(width * 0.44), int(height * 0.36)
            art_resized = art.resize((art_w, art_h), Image.Resampling.LANCZOS)
            art_canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            art_canvas.paste(art_resized, (int(width * 0.28), int(height * 0.34)), art_resized)
        else:
            art_canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        art_raw = tmp_dir / "artwork.rgba"
        art_raw.write_bytes(art_canvas.tobytes())

        # Spec: layers bottom-to-top for ag-psd
        writer_spec = {
            "width": width,
            "height": height,
            "output_psd_path": str(psd_path),
            "composite_raw_rgba_path": str(beauty_raw),
            "layers_bottom_to_top": [
                {"name": "10_BACKGROUND", "solid_rgba": [240, 242, 246, 255]},
                {"name": "40_CONTACT_SHADOW", "raw_rgba_path": str(shadow_raw), "blendMode": "multiply", "opacity": 0.65},
                {
                    "name": "60_PRODUCT",
                    "children": [
                        {"name": "Product base", "raw_rgba_path": str(beauty_raw)},
                        {"name": "YOUR_DESIGN_HERE", "raw_rgba_path": str(art_raw)},
                    ],
                },
                {"name": "80_HIGHLIGHTS_REFLECTIONS", "solid_rgba": [255, 255, 255, 10], "blendMode": "screen", "opacity": 0.25},
            ],
        }
        spec_file = tmp_dir / "psd_spec.json"
        spec_file.write_text(json.dumps(writer_spec), encoding="utf-8")

        proc = subprocess.run(
            ["node", str(PSD_WRITER_SCRIPT), "--spec", str(spec_file)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"PSD writer failed (exit {proc.returncode}): {proc.stderr.strip()}")

    # Independent validation via psd-tools
    validation = validate_psd(psd_path, width, height, reference_png_path=beauty_png_path)
    if not validation["valid"]:
        raise RuntimeError(f"PSD_VALIDATION_FAILED: {validation}")

    # Save preview PNG from validated composite
    PSDImage.open(psd_path).composite().convert("RGBA").save(preview_path)

    recipe = {
        "schema_version": 1,
        "project_id": project_id,
        "source_type": "render",
        "canvas": {"width": width, "height": height, "color_profile": "sRGB"},
        "fidelity_requested": fidelity_requested,
        "fidelity_actual": "layered_psd",
        "rerender_required": True,
        "warnings": [
            "Layered PSD baseline (P0): YOUR_DESIGN_HERE is a raster layer, not a native Photoshop Smart Object. Replace artwork in FORMA to re-render lighting and reflections."
        ],
        "source_hashes": {
            "beauty_png": sha256_file(beauty_png_path),
            "artwork_png": sha256_file(artwork_png_path) if artwork_png_path and artwork_png_path.is_file() else None,
        },
        "validation": validation,
        "outputs": {
            "mockup_psd": str(psd_path),
            "preview_png": str(preview_path),
            "recipe_json": str(recipe_path),
        },
    }
    recipe_path.write_text(json.dumps(recipe, indent=2), encoding="utf-8")
    return recipe
