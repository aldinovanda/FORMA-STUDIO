"""FORMA Studio — Deterministic Photo Intake QC & Silhouette Masking (F03 / spec.md §7.2)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps
from scipy.ndimage import binary_closing, binary_fill_holes, binary_opening, gaussian_filter1d, label

REPO_ROOT = Path(__file__).resolve().parents[3]
REMBG_MODELS_DIR = REPO_ROOT / "FormaWorkspace" / "packs" / "rembg"
_REMBG_SESSION: Any = None


def remove_background_ai(pil_img: Image.Image) -> Image.Image:
    """Offline neural AI background removal using cached u2net.onnx (zero network at runtime)."""
    global _REMBG_SESSION
    model_file = REMBG_MODELS_DIR / "u2net.onnx"
    if model_file.is_file():
        try:
            os.environ["U2NET_HOME"] = str(REMBG_MODELS_DIR)
            from rembg import new_session, remove

            if _REMBG_SESSION is None:
                _REMBG_SESSION = new_session("u2net")
            out = remove(pil_img.convert("RGB"), session=_REMBG_SESSION)
            if isinstance(out, Image.Image):
                return out.convert("RGBA")
        except Exception:
            pass

    # Fallback if u2net.onnx is unavailable
    rgb = pil_img.convert("RGB")
    w, h = rgb.size
    scale = min(1.0, 512.0 / max(w, h))
    small = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.BILINEAR)
    mask_bool = segment_foreground_mask(np.asarray(small, dtype=np.float32))
    alpha = Image.fromarray((mask_bool.astype(np.uint8) * 255)).resize((w, h), Image.Resampling.BILINEAR)
    rgba = rgb.convert("RGBA")
    rgba.putalpha(alpha)
    return rgba


def segment_foreground_mask(arr: np.ndarray) -> np.ndarray:
    """Clean, deterministic foreground segmentation: adaptive border distance + morphology + largest central object."""
    h, w = arr.shape[:2]
    border_pixels = np.concatenate(
        [arr[0, :, :], arr[-1, :, :], arr[:, 0, :], arr[:, -1, :]],
        axis=0,
    )
    bg_color = np.median(border_pixels, axis=0)
    dist = np.linalg.norm(arr - bg_color[None, None, :], axis=2)

    border_dist = np.linalg.norm(border_pixels - bg_color[None, :], axis=1)
    thresh = max(38.0, float(np.percentile(border_dist, 95)) * 1.45)
    raw_mask = dist > thresh

    # Detach thin stands/watermarks and remove background speckles
    opened = binary_opening(raw_mask, iterations=2)
    labeled, num_features = label(opened)
    if num_features > 0:
        cy, cx = h / 2.0, w / 2.0
        best_id = 0
        best_score = -1.0
        for comp_id in range(1, num_features + 1):
            comp = labeled == comp_id
            area = int(np.sum(comp))
            if area < 40:
                continue
            ys, xs = np.where(comp)
            dist_center = np.hypot(float(np.mean(ys)) - cy, float(np.mean(xs)) - cx) / max(h, w)
            # Prefer large central foreground object over edge noise or bottom watermarks
            score = area * (1.2 - min(1.0, dist_center))
            if score > best_score:
                best_score = score
                best_id = comp_id
        if best_id > 0:
            clean = binary_fill_holes(binary_closing(labeled == best_id, iterations=2))
            return clean.astype(bool)

    return binary_fill_holes(raw_mask).astype(bool)


def reference_side_observation(image_path: Path) -> dict[str, Any] | None:
    """Use a low-contrast foreground silhouette on clean studio backgrounds."""
    from engines.reconstruction.reference_profile import side_observation
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGBA")
        img.thumbnail((768,768), Image.Resampling.LANCZOS)
    a = np.asarray(img)
    if np.any(a[:,:,3] < 128):
        return side_observation(a[:,:,3] > 128)
    rgb = a[:,:,:3].astype(np.float32)
    border = np.concatenate([rgb[0],rgb[-1],rgb[:,0],rgb[:,-1]])
    bg = np.median(border,axis=0)
    noise = float(np.percentile(np.linalg.norm(border-bg,axis=1),75))
    if noise > 18:
        return None
    fg = binary_closing(np.linalg.norm(rgb-bg,axis=2) > max(10.0,noise*1.8),iterations=1)
    labs,n = label(fg)
    if n == 0:
        return None
    counts = np.bincount(labs.ravel())
    counts[0] = 0
    mask = binary_fill_holes(labs == int(np.argmax(counts)))
    return side_observation(mask)


def analyze_photo(image_path: Path, mask_output_path: Path | None = None) -> dict[str, Any]:
    """Run deterministic image QC: EXIF normalize, blur (Laplacian variance), exposure, foreground mask."""
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        width, height = img.size

        # Downscale derivative for fast deterministic QC (original stays immutable)
        max_side = 512
        scale = min(1.0, max_side / max(width, height))
        small = img.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.BILINEAR)
        arr = np.asarray(small, dtype=np.float32)

    gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    # Discrete 2D Laplacian variance for sharpness/blur estimate
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    blur_score = float(np.var(lap))
    blur_status = "ok" if blur_score >= 45.0 else "blurry"

    mean_luma = float(np.mean(gray))
    if mean_luma < 35.0:
        exposure_status = "underexposed"
    elif mean_luma > 235.0:
        exposure_status = "overexposed"
    else:
        exposure_status = "ok"

    # Clean neural AI background removal (produces crisp transparent RGBA cutout)
    cutout_rgba = remove_background_ai(small)
    alpha_arr = np.asarray(cutout_rgba.split()[-1], dtype=np.uint8)
    mask_bool = alpha_arr > 128
    coverage = float(np.mean(mask_bool))

    mask_status = "ok" if 0.05 <= coverage <= 0.85 else "needs_review"

    ys, xs = np.where(mask_bool)
    if len(xs) > 10 and len(ys) > 10:
        bbox_w = int(xs.max() - xs.min() + 1)
        bbox_h = int(ys.max() - ys.min() + 1)
        aspect = bbox_h / max(bbox_w, 1)
    else:
        aspect = height / max(width, 1)

    # A round projected silhouette is evidence, not proof of 3D symmetry.
    # Filled mask is used only for footprint measurement, never to close geometry.
    circular_footprint = 0.0
    chroma = 1.0
    high_frequency = 1.0
    color_hint = None
    if len(xs) > 100 and len(ys) > 100:
        cropped = mask_bool[ys.min():ys.max()+1, xs.min():xs.max()+1]
        ch, cw = cropped.shape
        yy, xx = np.ogrid[:ch, :cw]
        disk = ((xx-(cw-1)/2)/max(cw/2, 1))**2 + ((yy-(ch-1)/2)/max(ch/2, 1))**2 <= 1
        filled = binary_fill_holes(cropped)
        circular_footprint = float(np.count_nonzero(disk & filled) / max(np.count_nonzero(disk | filled), 1))
        colors = arr[mask_bool] / 255.0
        chroma = float(np.percentile(np.ptp(colors, axis=1), 90))
        interior = mask_bool.copy()
        interior[1:-1, 1:-1] &= mask_bool[:-2, 1:-1] & mask_bool[2:, 1:-1] & mask_bool[1:-1, :-2] & mask_bool[1:-1, 2:]
        values = np.abs(lap[interior[1:-1, 1:-1]])
        high_frequency = float(np.mean(values > 22)) if len(values) else 1.0
        color_hint = np.percentile(colors, 65, axis=0).tolist()
    category_hint = "unknown"

    mask_sha256: str | None = None
    if mask_output_path is not None:
        mask_output_path.parent.mkdir(parents=True, exist_ok=True)
        # Save clean AI background-removed RGBA cutout preview (replaces noisy B/W silhouette mask)
        cutout_rgba.save(mask_output_path, format="PNG")
        mask_sha256 = hashlib.sha256(mask_output_path.read_bytes()).hexdigest()

    warnings: list[str] = []
    if blur_status != "ok":
        warnings.append("Photo appears blurry; consider retaking or excluding this view.")
    if exposure_status != "ok":
        warnings.append(f"Photo exposure is {exposure_status}.")
    if mask_status != "ok":
        warnings.append("Automatic background mask needs manual review.")

    return {
        "width": width,
        "height": height,
        "blur_score": round(blur_score, 2),
        "blur": blur_status,
        "mean_luma": round(mean_luma, 1),
        "exposure": exposure_status,
        "foreground_coverage": round(coverage, 3),
        "mask": mask_status,
        "aspect_ratio_hw": round(aspect, 3),
        "circular_footprint_iou": round(circular_footprint, 4),
        "foreground_chroma_p90": round(chroma, 4),
        "foreground_high_frequency_fraction": round(high_frequency, 4),
        "foreground_color_srgb": color_hint,
        "side_observation": reference_side_observation(image_path),
        "category_hint": category_hint,
        "mask_sha256": mask_sha256,
        "warnings": warnings,
    }


def extract_photo_silhouette_profile(
    image_path: Path,
    cropped_texture_out: Path | None = None,
    slices: int = 28,
) -> dict[str, Any]:
    """Extract real foreground silhouette contour, aspect ratio, dominant RGB, and cropped front texture."""
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        orig_w, orig_h = img.size
        max_side = 512
        scale = min(1.0, max_side / max(orig_w, orig_h))
        small = img.resize((max(1, int(orig_w * scale)), max(1, int(orig_h * scale))), Image.Resampling.BILINEAR)
        arr = np.asarray(small, dtype=np.float32)

    mask = segment_foreground_mask(arr)
    ys, xs = np.where(mask)
    if len(xs) < 25 or len(ys) < 25:
        # Fallback to central ellipse if background contrast is very low
        return {
            "aspect_ratio_hw": round(orig_h / max(orig_w, 1), 3),
            "dominant_color_srgb": [0.88, 0.89, 0.91, 1.0],
            "profile_rz_norm": [[0.5 * float(np.sin(np.pi * i / (slices - 1))), i / (slices - 1)] for i in range(slices)],
            "cropped_texture_path": None,
        }

    # Robust bounding box (trim extreme 1% outlier pixels like tiny stand legs or watermarks)
    y_min = int(np.percentile(ys, 1.5))
    y_max = int(np.percentile(ys, 98.5))
    x_min = int(np.percentile(xs, 1.5))
    x_max = int(np.percentile(xs, 98.5))
    box_w = max(4, x_max - x_min + 1)
    box_h = max(4, y_max - y_min + 1)

    fg_pixels = arr[mask]
    dom = np.median(fg_pixels, axis=0) / 255.0
    dominant_color = [round(float(dom[0]), 3), round(float(dom[1]), 3), round(float(dom[2]), 3), 1.0]

    # Sample horizontal silhouette width along vertical slices (bottom -> top)
    raw_radii: list[float] = []
    zs: list[float] = []
    for i in range(slices):
        t = i / max(slices - 1, 1)  # 0 = bottom, 1 = top
        row_y = int(round(y_max - t * (box_h - 1)))
        row_y = max(y_min, min(y_max, row_y))
        row_xs = np.where(mask[row_y, x_min : x_max + 1])[0]
        if len(row_xs) >= 2:
            span = (int(row_xs[-1]) - int(row_xs[0]) + 1) / float(box_w)
            raw_radii.append(max(0.04, min(0.5, span * 0.5)))
        else:
            raw_radii.append(0.04)
        zs.append(round(t, 4))

    # Smooth Gaussian profile for clean rim without horizontal ribbing
    smooth_r = gaussian_filter1d(np.array(raw_radii, dtype=np.float64), sigma=1.6, mode="nearest")
    smoothed: list[list[float]] = [
        [round(float(max(0.03, min(0.5, smooth_r[i]))), 4), zs[i]] for i in range(slices)
    ]

    cropped_path_str: str | None = None
    if cropped_texture_out is not None:
        cropped_texture_out.parent.mkdir(parents=True, exist_ok=True)
        inv = 1.0 / max(scale, 1e-6)
        crop_box = (
            max(0, int(x_min * inv)),
            max(0, int(y_min * inv)),
            min(orig_w, int((x_max + 1) * inv)),
            min(orig_h, int((y_max + 1) * inv)),
        )
        with Image.open(image_path) as raw2:
            cropped = ImageOps.exif_transpose(raw2).convert("RGB").crop(crop_box)
            cropped.save(cropped_texture_out, format="PNG")
        cropped_path_str = str(cropped_texture_out)

    return {
        "aspect_ratio_hw": round(box_h / float(box_w), 3),
        "dominant_color_srgb": dominant_color,
        "profile_rz_norm": smoothed,
        "cropped_texture_path": cropped_path_str,
    }


def split_multiview_sheet(image_path: Path, out_dir: Path) -> list[dict[str, Any]]:
    """Detect if a single uploaded image contains multiple separated object views (e.g. front/side/back/top)
    and automatically crop each view into its own standalone PNG."""
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        orig_w, orig_h = img.size
        scale = min(1.0, 640.0 / max(orig_w, orig_h))
        small = img.resize((max(1, int(orig_w * scale)), max(1, int(orig_h * scale))), Image.Resampling.BILINEAR)

    # Preserve multiple foreground components in a contact sheet. The ordinary
    # single-object fallback intentionally retains only the largest component.
    arr = np.asarray(small, dtype=np.float32)
    border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    noise = float(np.percentile(np.linalg.norm(border - bg, axis=1), 95))
    # Bright, uniform backgrounds can hide thin white objects. Lower the
    # contrast threshold only on low-noise sheets.
    threshold = max(10.0 if noise < 8.0 else 25.0, noise * 1.45)
    fg = binary_opening(np.linalg.norm(arr - bg, axis=2) > threshold, iterations=2)

    labeled, num = label(fg)
    if num < 2:
        return []

    total_area = float(fg.shape[0] * fg.shape[1])
    components: list[tuple[int, int, int, int, int]] = []  # (y0, x0, y1, x1, area)
    for cid in range(1, num + 1):
        comp = labeled == cid
        area = int(np.sum(comp))
        if area / total_area < 0.012:
            continue
        ys, xs = np.where(comp)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        components.append((y0, x0, y1, x1, area))

    if len(components) < 2:
        return []

    # Sort reading order (top-to-bottom rows, left-to-right columns) and cap to 8 views
    components.sort(key=lambda c: (c[0] // max(1, fg.shape[0] // 3), c[1]))
    components = components[:8]

    # Reading order cannot establish camera pose. Require explicit view confirmation.
    default_roles = ["unknown"] * 8
    out_dir.mkdir(parents=True, exist_ok=True)
    inv = 1.0 / max(scale, 1e-6)
    # Large padding can capture neighboring text labels or another view.
    pad = max(2, int(max(orig_w, orig_h) * 0.005))
    results: list[dict[str, Any]] = []

    with Image.open(image_path) as raw2:
        full_rgb = ImageOps.exif_transpose(raw2).convert("RGB")
        for idx, (y0, x0, y1, x1, _area) in enumerate(components):
            cx0 = max(0, int(x0 * inv) - pad)
            cy0 = max(0, int(y0 * inv) - pad)
            cx1 = min(orig_w, int(x1 * inv) + pad)
            cy1 = min(orig_h, int(y1 * inv) + pad)
            crop = full_rgb.crop((cx0, cy0, cx1, cy1))
            crop_path = out_dir / f"split_view_{idx + 1}.png"
            crop.save(crop_path, format="PNG")
            results.append(
                {
                    "path": str(crop_path),
                    "role": default_roles[idx],
                    "width": crop.size[0],
                    "height": crop.size[1],
                    "bbox_px": [cx0, cy0, cx1, cy1],
                }
            )
    return results


def evaluate_reference_qa(reference_img_path: Path, render_img_path: Path) -> dict[str, Any]:
    """Compare reconstructed 3D render against user's reference photo using foreground Silhouette IoU, SSIM, and Color Match."""
    if not reference_img_path.is_file() or not render_img_path.is_file():
        return {"available": False, "verdict": "UNAVAILABLE", "message": "Missing reference or render image."}

    def _fg_crop_and_mask(p: Path) -> tuple[np.ndarray, np.ndarray]:
        with Image.open(p) as raw:
            im = ImageOps.exif_transpose(raw).convert("RGB")
            im.thumbnail((512, 512), Image.Resampling.BILINEAR)
        rgba = remove_background_ai(im).convert("RGBA")
        alpha = np.asarray(rgba.split()[-1], dtype=np.uint8)
        ys, xs = np.where(alpha > 64)
        if len(xs) > 10 and len(ys) > 10:
            box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
            cropped = rgba.crop(box)
        else:
            cropped = rgba
        # Normalize centered into 256x256 square for fair silhouette & visual comparison
        canvas = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        cw, ch = cropped.size
        s = 220.0 / max(cw, ch, 1)
        nw, nh = max(1, int(cw * s)), max(1, int(ch * s))
        res = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(res, ((256 - nw) // 2, (256 - nh) // 2), res)
        arr = np.asarray(canvas, dtype=np.float32)
        mask = arr[:, :, 3] > 64.0
        return arr[:, :, :3], mask

    ref_rgb, ref_mask = _fg_crop_and_mask(reference_img_path)
    rnd_rgb, rnd_mask = _fg_crop_and_mask(render_img_path)

    # 1. Silhouette IoU
    inter = float(np.sum(ref_mask & rnd_mask))
    union = float(np.sum(ref_mask | rnd_mask))
    iou = inter / max(union, 1.0)

    # 2. Global luminance SSIM on foreground-masked region
    a = (0.299 * ref_rgb[:, :, 0] + 0.587 * ref_rgb[:, :, 1] + 0.114 * ref_rgb[:, :, 2]) * ref_mask
    b = (0.299 * rnd_rgb[:, :, 0] + 0.587 * rnd_rgb[:, :, 1] + 0.114 * rnd_rgb[:, :, 2]) * rnd_mask
    c1, c2 = (0.01 * 255.0) ** 2, (0.03 * 255.0) ** 2
    mu_a, mu_b = float(a.mean()), float(b.mean())
    var_a, var_b = float(a.var()), float(b.var())
    cov = float(((a - mu_a) * (b - mu_b)).mean())
    ssim = max(0.0, min(1.0, ((2 * mu_a * mu_b + c1) * (2 * cov + c2)) / ((mu_a**2 + mu_b**2 + c1) * (var_a + var_b + c2))))

    # 3. Dominant Foreground Color Match
    if np.any(ref_mask) and np.any(rnd_mask):
        ref_col = np.median(ref_rgb[ref_mask], axis=0)
        rnd_col = np.median(rnd_rgb[rnd_mask], axis=0)
        color_dist = float(np.linalg.norm(ref_col - rnd_col)) / 441.67
        color_match = max(0.0, min(1.0, 1.0 - color_dist))
    else:
        color_match = 0.0

    # Honest verdict (never fake PASS)
    if iou >= 0.78 and color_match >= 0.75:
        verdict = "PASS"
        summary = "3D silhouette and color closely match the uploaded reference photo."
    elif iou >= 0.58:
        verdict = "NEEDS_REVIEW"
        summary = "3D model partially matches reference; inspect proportions or adjust angle/lighting."
    else:
        verdict = "LOW_MATCH"
        summary = "Significant silhouette difference from reference; consider retaking photo or editing in Blender."

    return {
        "available": True,
        "verdict": verdict,
        "silhouette_iou": round(iou, 3),
        "ssim": round(ssim, 3),
        "color_match": round(color_match, 3),
        "summary": summary,
    }
