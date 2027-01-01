"""Reference-constrained profile fitting for thin rotational objects.

Side silhouettes constrain total height and projected surface envelopes.
A neural profile supplies unobserved interior depth only; no category template.
All side profiles use diameter=1 and bottom=0, with image-up positive.
"""
from __future__ import annotations

import numpy as np


def side_observation(mask):
    """Extract a symmetric, wide side silhouette; reject unsuitable projections."""
    m = np.asarray(mask, dtype=bool)
    if m.ndim != 2:
        return None
    y, x = np.where(m)
    if len(x) < 100:
        return None
    m = m[y.min():y.max()+1, x.min():x.max()+1]
    h, w = m.shape
    if w < 60 or h < 8 or not 0.035 <= h/w <= 0.32:
        return None
    if (m & m[:, ::-1]).sum()/max((m | m[:, ::-1]).sum(), 1) < 0.84:
        return None
    # Sample both halves rather than assuming an exact camera center.
    cols = np.linspace(0.03, 0.97, 95)
    upper, lower = [], []
    for v in cols:
        ys = np.flatnonzero(m[:, round(v*(w-1))])
        if not len(ys):
            return None
        upper.append((h-ys[0])/w)
        lower.append((h-1-ys[-1])/w)
    upper = (np.asarray(upper)+np.asarray(upper)[::-1])/2
    lower = (np.asarray(lower)+np.asarray(lower)[::-1])/2
    radius = np.linspace(0, .94, 48)
    return {"radius": radius.tolist(), "upper": upper[47:].tolist(),
            "lower": lower[47:].tolist(), "height_ratio": h/w}


def consensus_sides(observations):
    """Two independently supplied side observations must agree in shape and scale."""
    best = None
    for i, a in enumerate(observations):
        for b in observations[i+1:]:
            if a["asset_id"] == b["asset_id"]:
                continue
            if abs(a["height_ratio"]-b["height_ratio"]) > .035:
                continue
            err = max(np.mean(np.abs(np.asarray(a[k])-np.asarray(b[k]))) for k in ("upper","lower"))
            if err > .018:
                continue
            if best is None or err < best["agreement_error"]:
                best = {"asset_ids": [a["asset_id"],b["asset_id"]],
                        "radius": a["radius"], "height_ratio": (a["height_ratio"]+b["height_ratio"])/2,
                        "agreement_error": float(err),
                        **{k: ((np.asarray(a[k])+np.asarray(b[k]))/2).tolist() for k in ("upper","lower")}}
    return best


def _smooth(v, degree=5):
    x = np.linspace(-1, 1, len(v))
    return np.polynomial.chebyshev.chebval(x, np.polynomial.chebyshev.chebfit(x, v, min(degree,len(v)-1)))


def constrain_profile(profile, side):
    """Fit a closed profile to two reference side silhouettes.

    Projection of a rotational cross-section is max/min over all radii >= x.
    Choose axis sign by comparing both source hypotheses. Interior remains inferred.
    """
    r = np.asarray(profile["radii"], dtype=float)
    if len(r) < 12 or r[-1] <= 0 or profile.get("central_opening"):
        return None
    d = 2*r[-1]
    x = r/r[-1]
    h = float(side["height_ratio"])*d
    ref_r = np.asarray(side["radius"])
    target_u = np.interp(x, ref_r, np.asarray(side["upper"])*d)
    target_l = np.interp(x, ref_r, np.asarray(side["lower"])*d)
    target_l = np.maximum.accumulate(np.clip(_smooth(target_l, 7),0,h))
    # The visible top envelope cannot reveal a hidden central depression.
    target_u = np.maximum.accumulate(np.clip(_smooth(target_u, 5),0,h)[::-1])[::-1]
    target_u = np.maximum(target_u, target_l+d*.002)
    if h <= 0 or h/d > .32:
        return None
    raw_u, raw_l = np.asarray(profile["upper"]), np.asarray(profile["lower"])
    candidates = []
    for upper, lower, flipped in ((raw_u,raw_l,False),(-raw_l,-raw_u,True)):
        floor, ceiling = lower.min(), upper.max()
        if ceiling-floor <= 1e-8:
            continue
        u = (upper-floor)/(ceiling-floor)*h
        l = (lower-floor)/(ceiling-floor)*h
        u = _smooth(u, 5)
        l = _smooth(l, 5)
        # The top depression is an inference, regularized by the source and
        # bounded by the visible silhouette. The lower envelope is observed.
        low = target_l.copy()
        up = np.clip(u, low+d*.002, target_u)
        # At the outside edge, both observed boundaries must be matched.
        blend = np.clip((x-.80)/.20,0,1)**2
        up = up*(1-blend)+target_u*blend
        up = np.maximum(up,low+d*.002)
        pu = np.maximum.accumulate(up[::-1])[::-1]
        pl = np.minimum.accumulate(low[::-1])[::-1]
        err = float(np.mean(np.abs(pu-target_u)+np.abs(pl-target_l))/d)
        prior_err = float(np.mean(np.abs(u-up)+np.abs(l-low))/d)
        candidates.append((err+0.2*prior_err,err,up,low,flipped))
    if not candidates:
        return None
    _, err, up, low, flipped = min(candidates,key=lambda c:c[0])
    if err > .025 or np.any(up <= low) or not np.isfinite(up).all():
        return None
    return {**profile, "upper": up.tolist(), "lower": low.tolist(),
            "reference_fit": {"asset_ids": side["asset_ids"], "side_agreement": side["agreement_error"],
                              "target_height_ratio": side["height_ratio"], "fitted_height_ratio": float((up.max()-low.min())/d),
                              "projected_envelope_error": err, "axis_sign_flipped": flipped,
                              "limitation": "Side envelope fitted; central surface and hidden underside details remain inferred."}}
