from collections import Counter

import numpy as np
import pytest

from engines.reconstruction.radial_profile import fit_profile, revolve_profile

pytestmark = pytest.mark.unit


def test_rebuild_measured_two_sided_surface():
    r = np.linspace(0, .985, 80)
    a = np.linspace(0, 2*np.pi, 64, endpoint=False)
    u = .13*r[:, None]**3 + .008*np.sin(a*7)
    l = u - .04 - .03*np.exp(-((r[:, None]-.6)/.04)**2)
    fit = fit_profile(r, u, l, 1.)
    assert fit["status"] == "accepted"
    assert not fit["central_opening"]
    verts, faces = revolve_profile(fit, 64)
    edges = Counter(tuple(sorted((f[i], f[(i+1)%len(f)]))) for f in faces for i in range(len(f)))
    assert verts and faces and set(edges.values()) == {2}
    assert np.all(np.array(fit["upper"]) > np.array(fit["lower"]))


def test_preserve_central_opening():
    r = np.linspace(0, .985, 80)
    u = np.ones((80, 64))*.1
    l = np.zeros_like(u)
    u[:20] = l[:20] = np.nan
    fit = fit_profile(r, u, l, 1.)
    assert fit["status"] == "accepted" and fit["central_opening"]
    verts, faces = revolve_profile(fit, 64)
    assert min(np.hypot(v[0], v[1]) for v in verts) > .2
    edges = Counter(tuple(sorted((f[i], f[(i+1)%len(f)]))) for f in faces for i in range(len(f)))
    assert set(edges.values()) == {2}


def test_reject_asymmetric_surface():
    r = np.linspace(0, .985, 80)
    a = np.linspace(0, 2*np.pi, 64, endpoint=False)
    u = np.ones((80, 1))*.1 + .25*np.cos(a)
    l = u-.06
    assert fit_profile(r, u, l, 1.)["status"] == "rejected"


def test_reject_uncertain_opening():
    r = np.linspace(0, .985, 80)
    u = np.ones((80, 64))*.1
    l = np.zeros_like(u)
    u[20:30, :40] = np.nan
    assert fit_profile(r, u, l, 1.)["status"] == "rejected"
