import pytest
from engines.reconstruction.auto_router import choose_route

pytestmark = pytest.mark.unit


def ref(asset_id, mask="ok", blur=50):
    return {"asset_id": asset_id, "qc": {"mask": mask, "exposure": "ok",
            "blur": "ok", "blur_score": blur, "foreground_coverage": 0.4}}


def test_best_reference_is_not_necessarily_first():
    plan = choose_route([ref("a", "needs_review"), ref("b")], {}, True)
    assert plan["geometry_ids"] == ["b"]
    assert plan["mode"] == "single_image_ai"


def test_confirmed_three_views_use_hull_without_triposr():
    views = {"front": "a", "right": "b", "top": "c"}
    plan = choose_route([ref("a"), ref("b"), ref("c")], views, False)
    assert plan["mode"] == "orthographic_hull"
    assert len(plan["geometry_ids"]) == 3


def test_unconfirmed_views_never_invent_camera_pose():
    plan = choose_route([ref("a"), ref("b"), ref("c")], {}, True)
    assert plan["mode"] == "single_image_ai"


def test_vision_is_advisory_and_mask_is_respected():
    refs = [ref("a"), ref("b", "needs_review")]
    assert choose_route(refs, {}, True, {"preferred_asset_id": "b"})["geometry_ids"] == ["a"]


def test_missing_engine_does_not_substitute_template():
    with pytest.raises(RuntimeError, match="ENGINE_UNAVAILABLE"):
        choose_route([ref("a")], {}, False)


def test_invalid_view_mapping_rejected():
    with pytest.raises(ValueError):
        choose_route([ref("a")], {"front": "a", "right": "a", "top": "a"}, True)
