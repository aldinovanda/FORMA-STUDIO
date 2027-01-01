"""Regression tests for real three-view occupancy and bounded surface extraction."""
import numpy as np
import pytest

from engines.reconstruction.visual_hull import intersect_silhouettes, surface_mesh

pytestmark = pytest.mark.unit


def test_three_views_change_volume_and_mesh() -> None:
    front = np.ones((32, 32), dtype=bool)
    right = front.copy()
    top = front.copy()
    full, ext = intersect_silhouettes(front, right, top, 32)
    top[8:24, 8:24] = False
    carved, _ = intersect_silhouettes(front, right, top, 32)
    assert 0 < carved.sum() < full.sum()
    vertices, faces = surface_mesh(carved, ext)
    assert vertices and faces
    assert all(len(face) == 4 and max(face) < len(vertices) for face in faces)


def test_incompatible_projections_fail() -> None:
    front = np.ones((32, 32), dtype=bool)
    right = front.copy()
    top = np.ones((32, 120), dtype=bool)
    with pytest.raises(ValueError, match="incompatible"):
        intersect_silhouettes(front, right, top, 32)


def test_single_voxel_has_shared_vertices_and_six_faces() -> None:
    vertices, faces = surface_mesh(np.ones((1, 1, 1), dtype=bool), np.ones(3))
    assert len(vertices) == 8
    assert len(faces) == 6
