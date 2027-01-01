import numpy as np
import pytest

from engines.reconstruction.reference_profile import side_observation, consensus_sides, constrain_profile

pytestmark = pytest.mark.unit


def test_two_side_views_constrain_height():
    mask = np.zeros((40, 240), dtype=bool)
    for x in range(10,230):
        r = abs(x-119.5)/110
        mask[7:round(31-15*r**4),x] = True
    a = side_observation(mask)
    assert a
    side = consensus_sides([{"asset_id":"a",**a},{"asset_id":"b",**a}])
    assert side
    r = np.linspace(0,.5,80)
    profile = {"radii":r.tolist(),"upper":(.08+.12*r**2).tolist(),"lower":(-.18+.12*r**2).tolist()}
    fitted = constrain_profile(profile,side)
    assert fitted
    assert fitted["reference_fit"]["fitted_height_ratio"] < .16
    assert np.all(np.array(fitted["upper"]) > np.array(fitted["lower"]))


def test_reject_unmatched_sides():
    base = {"radius":[0,.94],"upper":[.1,.1],"lower":[0,.06],"height_ratio":.1}
    assert consensus_sides([{"asset_id":"a",**base},{"asset_id":"b",**base,"height_ratio":.25}]) is None


def test_reject_non_side_silhouette():
    assert side_observation(np.ones((120,120),dtype=bool)) is None
