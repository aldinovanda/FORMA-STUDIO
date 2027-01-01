"""Bounded, offline visual hull from three explicitly oriented silhouettes.

Coordinates: X right, Y away from front camera, Z up. Front image faces -Y,
right faces +X, top faces +Z with front edge at image bottom. Tight foreground
boxes must represent the same object, not perspective or cropped views.
The result is an approximate outer envelope; it cannot infer hidden concavity.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps

from engines.vision.quality.qc import remove_background_ai


def silhouette(path: Path) -> np.ndarray:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        alpha = np.asarray(image.getchannel("A"))
        if not np.any(alpha < 128):
            alpha = np.asarray(remove_background_ai(image.convert("RGB")).getchannel("A"))
    mask = alpha > 128
    ys, xs = np.where(mask)
    if len(xs) < 25 or mask.mean() > 0.9:
        raise ValueError("PHOTO_QC_FAILED: silhouette is missing or covers nearly the entire image.")
    if xs.min() == 0 or ys.min() == 0 or xs.max() == mask.shape[1] - 1 or ys.max() == mask.shape[0] - 1:
        raise ValueError("PHOTO_QC_FAILED: foreground touches image border; provide an uncropped view with margin.")
    return mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _projection(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    image = Image.fromarray(mask.astype(np.uint8) * 255).resize((width, height), Image.Resampling.NEAREST)
    return (np.asarray(image) > 127)[::-1, :].T


def intersect_silhouettes(front: np.ndarray, right: np.ndarray, top: np.ndarray, resolution: int = 72) -> tuple[np.ndarray, np.ndarray]:
    """Return occupancy in XYZ and relative extents. Reject mismatched aspect ratios."""
    if not 24 <= resolution <= 96:
        raise ValueError("INVALID_INPUT: hull resolution outside bounded range.")
    ratios = np.array([front.shape[1] / front.shape[0], right.shape[1] / right.shape[0], top.shape[1] / top.shape[0]])
    log_ratio = np.log(ratios)
    # Solve log(W/H), log(D/H), log(W/D) jointly with H=1.
    a = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, -1.0]])
    fit = np.linalg.lstsq(a, log_ratio, rcond=None)[0]
    if np.max(np.abs(a @ fit - log_ratio)) > np.log(1.20):
        raise ValueError("PHOTO_QC_FAILED: incompatible view aspect ratios; check orthographic orientation and cropping.")
    extents = np.array([np.exp(fit[0]), np.exp(fit[1]), 1.0])
    extents /= max(extents)
    counts = np.maximum(2, np.rint(extents * resolution).astype(int))
    nx, ny, nz = map(int, counts)
    f = _projection(front, nx, nz)
    r = _projection(right, ny, nz)
    t = _projection(top, nx, ny)
    occupied = f[:, None, :] & r[None, :, :] & t[:, :, None]
    if not np.any(occupied):
        raise ValueError("PHOTO_QC_FAILED: silhouettes have no common volume.")
    return occupied, extents


def surface_mesh(occupied: np.ndarray, extents: np.ndarray) -> tuple[list[list[float]], list[list[int]]]:
    """Emit shared-vertex outward boundary quads, with a bounded vertex budget."""
    # The relative workspace's longest dimension is 180 mm, not a measured scale.
    steps = extents * 0.18 / np.array(occupied.shape)
    origin = np.array([-extents[0] * 0.09, -extents[1] * 0.09, 0.0])
    verts: list[list[float]] = []
    faces: list[list[int]] = []
    index: dict[tuple[int, int, int], int] = {}
    sides = [
        ((-1,0,0), ((0,0,0),(0,0,1),(0,1,1),(0,1,0))),
        ((1,0,0), ((1,0,0),(1,1,0),(1,1,1),(1,0,1))),
        ((0,-1,0), ((0,0,0),(1,0,0),(1,0,1),(0,0,1))),
        ((0,1,0), ((0,1,0),(0,1,1),(1,1,1),(1,1,0))),
        ((0,0,-1), ((0,0,0),(0,1,0),(1,1,0),(1,0,0))),
        ((0,0,1), ((0,0,1),(1,0,1),(1,1,1),(0,1,1))),
    ]
    pad = np.pad(occupied, 1, constant_values=False)
    nx, ny, nz = occupied.shape
    for (dx, dy, dz), corners in sides:
        neighbor = pad[1+dx:1+dx+nx, 1+dy:1+dy+ny, 1+dz:1+dz+nz]
        for x, y, z in np.argwhere(occupied & ~neighbor):
            face = []
            for ox, oy, oz in corners:
                key = (int(x)+ox, int(y)+oy, int(z)+oz)
                if key not in index:
                    index[key] = len(verts)
                    verts.append((origin + np.array(key) * steps).tolist())
                face.append(index[key])
            faces.append(face)
            if len(faces) > 200_000:
                raise ValueError("PHOTO_QC_FAILED: hull exceeds surface budget; use lower quality or cleaner masks.")
    return verts, faces


def build_visual_hull(views: dict[str, Path], output: Path, quality: str = "balanced") -> dict[str, Any]:
    resolution = {"fast": 48, "balanced": 72, "high": 96}.get(quality, 72)
    occupied, extents = intersect_silhouettes(*(silhouette(views[role]) for role in ("front", "right", "top")), resolution=resolution)
    vertices, faces = surface_mesh(occupied, extents)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"vertices": vertices, "faces": faces}, separators=(",", ":")), encoding="utf-8")
    return {
        "resolution": resolution, "occupied_voxels": int(occupied.sum()),
        "vertices": len(vertices), "faces": len(faces),
        "relative_extents": extents.tolist(),
        "limitations": ["Three-view orthographic visual hull, not calibrated photogrammetry or neural multi-view.", "Hidden concavities, interior surfaces and unseen details cannot be recovered. Check mask quality and view orientation.", "No measured scale unless a scale anchor is supplied; neutral material and no UV texture reconstruction."],
    }
