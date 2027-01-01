"""Reconstruct thin rotational solids from opposing surface observations.

No object-category templates: input is measured ray intersections from a mesh.
Both faces are fitted independently, and a central opening is preserved when
supported. Unsupported, asymmetric or incomplete data returns a rejection.
All coordinates and residuals are expressed in source mesh units.
"""
from __future__ import annotations

import numpy as np


def fit_profile(radii, upper, lower, radius):
    radii = np.asarray(radii, dtype=float)
    upper, lower = np.asarray(upper, dtype=float), np.asarray(lower, dtype=float)
    if radius <= 0 or upper.shape != lower.shape or upper.ndim != 2:
        return {"status": "rejected", "reason": "Invalid samples"}
    if len(radii) != upper.shape[0] or len(radii) < 16 or upper.shape[1] < 16:
        return {"status": "rejected", "reason": "Insufficient samples"}
    valid = np.isfinite(upper) & np.isfinite(lower) & (upper > lower + radius * 1e-5)
    coverage = valid.mean(axis=1)
    supported = np.flatnonzero(coverage >= 0.80)
    if len(supported) < 12:
        return {"status": "rejected", "reason": "Insufficient angular surface coverage"}
    first, last = int(supported[0]), int(supported[-1])
    if last - first + 1 != len(supported) or radii[last] < radius * 0.88:
        return {"status": "rejected", "reason": "Discontinuous radial support or incomplete outer edge"}
    if first > 0 and np.any(coverage[:first] > 0.12):
        return {"status": "rejected", "reason": "Uncertain central opening"}
    u = np.where(valid[first:last+1], upper[first:last+1], np.nan)
    l = np.where(valid[first:last+1], lower[first:last+1], np.nan)
    um, lm = np.nanmedian(u, axis=1), np.nanmedian(l, axis=1)
    residuals = np.concatenate([np.abs(u-um[:, None]).ravel(), np.abs(l-lm[:, None]).ravel()])
    residual = float(np.nanpercentile(residuals, 90) / radius)
    if residual > 0.065:
        return {"status": "rejected", "reason": "Angular variation exceeds rotational tolerance", "angular_residual": residual}
    # Small radial polynomial filter, leaving boundaries intact. No extrapolation
    # across missing geometry, and no arbitrary thickness added.
    def smooth(values):
        out = values.copy()
        if len(values) >= 7:
            out[2:-2] = np.convolve(values, np.array([-3, 12, 17, 12, -3])/35, mode="valid")
        return out
    us, ls = smooth(um), smooth(lm)
    if np.any(us <= ls + radius * 1e-5):
        return {"status": "rejected", "reason": "Fitted surfaces cross"}
    fitted = np.concatenate([np.abs(u-us[:, None]).ravel(), np.abs(l-ls[:, None]).ravel()])
    fit_error = float(np.nanpercentile(fitted, 90) / radius)
    if fit_error > 0.065 or fit_error > residual + 0.008:
        return {"status": "rejected", "reason": "Radial fit deviates from measured surfaces"}
    return {"status": "accepted", "radii": radii[first:last+1].tolist(),
            "upper": us.tolist(), "lower": ls.tolist(), "central_opening": first > 0,
            "angular_residual": residual, "fit_residual": fit_error,
            "outer_radius_fraction": float(radii[last]/radius)}


def revolve_profile(profile, segments=160):
    """Closed outward-wound triangles/quads with single vertices at axis poles."""
    radii = np.asarray(profile["radii"])
    if len(radii) < 2 or segments < 16:
        raise ValueError("Invalid radial profile")
    vertices, faces = [], []
    rings = []
    angles = np.arange(segments) * 2*np.pi/segments
    # Cross section: upper from center to rim; lower from rim back to center.
    for r, z in list(zip(radii, profile["upper"])) + list(zip(radii[::-1], profile["lower"][::-1])):
        if abs(r) < 1e-12:
            rings.append([len(vertices)])
            vertices.append((0.0, 0.0, float(z)))
        else:
            ring = []
            for a in angles:
                ring.append(len(vertices))
                vertices.append((float(r*np.cos(a)), float(r*np.sin(a)), float(z)))
            rings.append(ring)
    for a, b in zip(rings, rings[1:]+rings[:1]):
        if len(a) == len(b) == 1:
            continue
        for i in range(segments):
            j = (i+1) % segments
            if len(a) == 1:
                faces.append((a[0], b[i], b[j]))
            elif len(b) == 1:
                faces.append((a[i], b[0], a[j]))
            else:
                faces.append((a[i], b[i], b[j], a[j]))
    return vertices, faces
