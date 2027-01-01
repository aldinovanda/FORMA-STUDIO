"""FORMA Studio — Fixed Headless Blender Worker Script (P0).

Invoked strictly via argv by the FORMA supervisor:
  blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
    --python engines/blender/scripts/run_job.py -- --spec /path/to/spec.json

Units:
  - Input dimensions are in millimetres (mm).
  - Blender world units are in metres (m = mm / 1000.0).
  - Exported bounding box is reported back in millimetres (mm).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# Blender launches this file directly; import pure numerical fitting from repo.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from engines.reconstruction.radial_profile import fit_profile, revolve_profile
from engines.reconstruction.reference_profile import constrain_profile

MM_TO_M = 0.001
M_TO_MM = 1000.0


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="FORMA Studio headless Blender job runner")
    parser.add_argument("--spec", required=True, help="Path to validated JSON job spec")
    return parser.parse_args(argv)


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0


def ensure_collection(name: str) -> bpy.types.Collection:
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def link_object(obj: bpy.types.Object, col: bpy.types.Collection) -> None:
    for existing in list(obj.users_collection):
        existing.objects.unlink(obj)
    col.objects.link(obj)


def create_material(
    name: str,
    base_color: tuple[float, float, float, float] = (0.85, 0.86, 0.88, 1.0),
    roughness: float = 0.35,
    metallic: float = 0.0,
    transmission: float = 0.0,
    ior: float = 1.45,
    artwork_path: str | None = None,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 0)
    bsdf.inputs["Base Color"].default_value = base_color
    bsdf.inputs["Roughness"].default_value = max(0.0, min(1.0, float(roughness)))
    bsdf.inputs["Metallic"].default_value = max(0.0, min(1.0, float(metallic)))
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = max(0.0, min(1.0, float(transmission)))
    elif "Transmission" in bsdf.inputs:
        bsdf.inputs["Transmission"].default_value = max(0.0, min(1.0, float(transmission)))
    if "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = max(1.0, min(2.5, float(ior)))

    if artwork_path and os.path.isfile(artwork_path):
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-250, 100)
        img = bpy.data.images.load(artwork_path, check_existing=True)
        img.pack()
        tex.image = img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def make_lathe_object(
    name: str,
    profile_rz: list[tuple[float, float]],
    segments: int = 48,
    cap_bottom: bool = True,
    cap_top: bool = True,
) -> bpy.types.Object:
    """Build a watertight rotational mesh with clean cylindrical UVs."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    rings: list[list[bmesh.types.BMVert]] = []
    z_min = min(z for _, z in profile_rz)
    z_max = max(z for _, z in profile_rz)
    z_span = max(z_max - z_min, 1e-6)

    for r, z in profile_rz:
        ring = []
        for s in range(segments):
            theta = (2.0 * math.pi * s) / segments
            x = r * math.cos(theta)
            y = r * math.sin(theta)
            ring.append(bm.verts.new((x, y, z)))
        rings.append(ring)

    bm.verts.ensure_lookup_table()

    for i in range(len(rings) - 1):
        v0_norm = (profile_rz[i][1] - z_min) / z_span
        v1_norm = (profile_rz[i + 1][1] - z_min) / z_span
        for s in range(segments):
            s_next = (s + 1) % segments
            u0 = s / segments
            u1 = (s + 1) / segments
            face = bm.faces.new((rings[i][s], rings[i][s_next], rings[i + 1][s_next], rings[i + 1][s]))
            face.smooth = True
            uvs = [(u0, v0_norm), (u1, v0_norm), (u1, v1_norm), (u0, v1_norm)]
            for loop, uv in zip(face.loops, uvs):
                loop[uv_layer].uv = uv

    if cap_bottom and profile_rz[0][0] > 1e-6:
        bottom_face = bm.faces.new(list(reversed(rings[0])))
        for loop in bottom_face.loops:
            loop[uv_layer].uv = (0.5, 0.0)
    if cap_top and profile_rz[-1][0] > 1e-6:
        top_face = bm.faces.new(rings[-1])
        for loop in top_face.loops:
            loop[uv_layer].uv = (0.5, 1.0)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    return obj


def make_label_band(
    name: str,
    radius: float,
    z_bottom: float,
    z_top: float,
    arc_fraction: float = 0.65,
    segments: int = 40,
) -> bpy.types.Object:
    """Create a dedicated curved label surface slightly offset from the body."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    arc = 2.0 * math.pi * max(0.1, min(1.0, arc_fraction))
    # Centered on -Y (front camera faces +Y toward origin from -Y)
    start_angle = -math.pi / 2.0 - arc / 2.0
    r = radius + 0.00035  # 0.35 mm offset to prevent z-fighting

    bottom_row = []
    top_row = []
    for i in range(segments + 1):
        t = i / segments
        theta = start_angle + t * arc
        x = r * math.cos(theta)
        y = r * math.sin(theta)
        bottom_row.append(bm.verts.new((x, y, z_bottom)))
        top_row.append(bm.verts.new((x, y, z_top)))

    for i in range(segments):
        u0 = i / segments
        u1 = (i + 1) / segments
        face = bm.faces.new((bottom_row[i], bottom_row[i + 1], top_row[i + 1], top_row[i]))
        face.smooth = True
        for loop, uv in zip(face.loops, [(u0, 0.0), (u1, 0.0), (u1, 1.0), (u0, 1.0)]):
            loop[uv_layer].uv = uv

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return bpy.data.objects.new(name, mesh)


def make_box_mesh(name: str, w: float, d: float, h: float, bevel_radius: float = 0.002) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= w
        v.co.y *= d
        v.co.z = (v.co.z + 0.5) * h

    if bevel_radius > 0:
        max_bevel = min(w, d, h) * 0.2
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=min(bevel_radius, max_bevel),
            segments=3,
            affect="EDGES",
            clamp_overlap=True,
        )

    uv_layer = bm.loops.layers.uv.new("UVMap")
    for face in bm.faces:
        n = face.normal
        for loop in face.loops:
            co = loop.vert.co
            if abs(n.z) > 0.7:
                u, v = (co.x / max(w, 1e-6)) + 0.5, (co.y / max(d, 1e-6)) + 0.5
            elif abs(n.y) > 0.7:
                u, v = (co.x / max(w, 1e-6)) + 0.5, co.z / max(h, 1e-6)
            else:
                u, v = (co.y / max(d, 1e-6)) + 0.5, co.z / max(h, 1e-6)
            loop[uv_layer].uv = (u, v)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return bpy.data.objects.new(name, mesh)


def make_front_label_plane(name: str, w: float, h: float, y_pos: float, z_center: float) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    hw = w / 2.0
    hh = h / 2.0
    v0 = bm.verts.new((-hw, y_pos, z_center - hh))
    v1 = bm.verts.new((hw, y_pos, z_center - hh))
    v2 = bm.verts.new((hw, y_pos, z_center + hh))
    v3 = bm.verts.new((-hw, y_pos, z_center + hh))
    face = bm.faces.new((v0, v1, v2, v3))
    for loop, uv in zip(face.loops, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]):
        loop[uv_layer].uv = uv
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return bpy.data.objects.new(name, mesh)


def _dim(dims: dict[str, Any], key: str, default: float) -> float:
    val = dims.get(key)
    return float(default if val is None else val)


def build_parametric_product(spec: dict[str, Any]) -> tuple[list[bpy.types.Object], list[str], list[str]]:
    preset = spec.get("preset", "bottle")
    dims = spec.get("dimensions_mm", {})
    mat_spec = spec.get("material", {})
    artwork_path = spec.get("artwork_path")

    col = ensure_collection("FORMA_Product")
    created: list[bpy.types.Object] = []
    uv_slots: list[str] = []

    base_color = tuple(mat_spec.get("base_color_srgb", [0.88, 0.89, 0.91, 1.0]))
    if len(base_color) == 3:
        base_color = (*base_color, 1.0)
    body_mat = create_material(
        "mat_body",
        base_color=base_color,
        roughness=mat_spec.get("roughness", 0.32),
        metallic=mat_spec.get("metallic", 0.0),
        transmission=mat_spec.get("transmission", 0.0),
        ior=mat_spec.get("ior", 1.45),
    )
    cap_mat = create_material(
        "mat_cap",
        base_color=tuple(mat_spec.get("cap_color_srgb", [0.14, 0.15, 0.17, 1.0])),
        roughness=mat_spec.get("cap_roughness", 0.25),
        metallic=mat_spec.get("cap_metallic", 0.05),
    )
    label_mat = create_material(
        "mat_label_front",
        base_color=(0.96, 0.96, 0.95, 1.0),
        roughness=0.4,
        metallic=0.0,
        artwork_path=artwork_path,
    )

    if preset == "box":
        w = _dim(dims, "width_mm", 70.0) * MM_TO_M
        d = _dim(dims, "depth_mm", 50.0) * MM_TO_M
        h = _dim(dims, "height_mm", 140.0) * MM_TO_M
        bevel = _dim(dims, "bevel_mm", 2.0) * MM_TO_M

        body = make_box_mesh("body", w, d, h, bevel_radius=bevel)
        body.data.materials.append(body_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)

        label = make_front_label_plane("label.front", w * 0.84, h * 0.72, -(d / 2.0) - 0.0003, h * 0.52)
        label.data.materials.append(label_mat)
        label["forma_part_id"] = "label.front"
        link_object(label, col)
        created.append(label)
        uv_slots.append("label.front")

    elif preset == "can":
        h = _dim(dims, "height_mm", 150.0) * MM_TO_M
        diameter = _dim(dims, "diameter_mm", 66.0) * MM_TO_M
        r = diameter / 2.0
        profile = [
            (r * 0.84, 0.0),
            (r * 0.96, h * 0.03),
            (r, h * 0.07),
            (r, h * 0.88),
            (r * 0.93, h * 0.94),
            (r * 0.88, h * 0.985),
            (r * 0.86, h),
        ]
        body = make_lathe_object("body", profile)
        body.data.materials.append(body_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)

        lid = make_lathe_object("cap", [(r * 0.86, h * 0.985), (r * 0.89, h), (r * 0.82, h * 0.992)])
        lid.data.materials.append(cap_mat)
        lid["forma_part_id"] = "cap"
        link_object(lid, col)
        created.append(lid)

        label = make_label_band("label.front", r, h * 0.12, h * 0.84, arc_fraction=0.92)
        label.data.materials.append(label_mat)
        label["forma_part_id"] = "label.front"
        link_object(label, col)
        created.append(label)
        uv_slots.append("label.front")

    elif preset == "jar":
        h = _dim(dims, "height_mm", 90.0) * MM_TO_M
        diameter = _dim(dims, "diameter_mm", 76.0) * MM_TO_M
        r = diameter / 2.0
        body_h = h * 0.78
        profile = [
            (r * 0.88, 0.0),
            (r, body_h * 0.06),
            (r, body_h * 0.92),
            (r * 0.92, body_h),
        ]
        body = make_lathe_object("body", profile)
        body.data.materials.append(body_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)

        cap_r = r * 0.98
        cap = make_lathe_object(
            "cap",
            [(cap_r, body_h * 0.96), (cap_r, h * 0.97), (cap_r * 0.94, h)],
        )
        cap.data.materials.append(cap_mat)
        cap["forma_part_id"] = "cap"
        link_object(cap, col)
        created.append(cap)

        label = make_label_band("label.front", r, body_h * 0.15, body_h * 0.82, arc_fraction=0.72)
        label.data.materials.append(label_mat)
        label["forma_part_id"] = "label.front"
        link_object(label, col)
        created.append(label)
        uv_slots.append("label.front")

    elif preset == "tube":
        h = _dim(dims, "height_mm", 160.0) * MM_TO_M
        w = _dim(dims, "width_mm", 48.0) * MM_TO_M
        cap_h = h * 0.16
        r_cap = (w / 2.0) * 0.56
        r_body = w / 2.0

        cap = make_lathe_object("cap", [(r_cap, 0.0), (r_cap, cap_h * 0.95), (r_cap * 0.92, cap_h)])
        cap.data.materials.append(cap_mat)
        cap["forma_part_id"] = "cap"
        link_object(cap, col)
        created.append(cap)

        # Tube body flares from circular shoulder to flattened crimp top
        mesh = bpy.data.meshes.new("body")
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.new("UVMap")
        segments = 40
        levels = 12
        rings = []
        for lv in range(levels + 1):
            t = lv / levels
            z = cap_h + t * (h - cap_h)
            rx = r_cap * (1.0 - t) + r_body * t
            ry = r_cap * (1.0 - t) + (r_body * 0.12) * t
            if t < 0.15:
                st = t / 0.15
                rx = r_cap + (r_body * 0.88 - r_cap) * st
                ry = r_cap + (r_body * 0.72 - r_cap) * st
            ring = []
            for s in range(segments):
                theta = (2.0 * math.pi * s) / segments
                ring.append(bm.verts.new((rx * math.cos(theta), ry * math.sin(theta), z)))
            rings.append(ring)
        for i in range(levels):
            for s in range(segments):
                sn = (s + 1) % segments
                f = bm.faces.new((rings[i][s], rings[i][sn], rings[i + 1][sn], rings[i + 1][s]))
                f.smooth = True
                u0, u1 = s / segments, (s + 1) / segments
                v0, v1 = i / levels, (i + 1) / levels
                for loop, uv in zip(f.loops, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
                    loop[uv_layer].uv = uv
        bm.faces.new(rings[-1])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        body = bpy.data.objects.new("body", mesh)
        body.data.materials.append(body_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)

        label = make_front_label_plane("label.front", w * 0.68, (h - cap_h) * 0.56, -r_body * 0.74, cap_h + (h - cap_h) * 0.48)
        label.data.materials.append(label_mat)
        label["forma_part_id"] = "label.front"
        link_object(label, col)
        created.append(label)
        uv_slots.append("label.front")

    elif preset == "custom":
        custom_shape = spec.get("custom_shape", "lathe")
        include_cap = bool(spec.get("include_cap", True))
        h = _dim(dims, "height_mm", 150.0) * MM_TO_M

        if custom_shape == "box":
            w = _dim(dims, "width_mm", 80.0) * MM_TO_M
            d = _dim(dims, "depth_mm", 60.0) * MM_TO_M
            bevel = _dim(dims, "bevel_mm", 4.0) * MM_TO_M
            body = make_box_mesh("body", w, d, h, bevel_radius=bevel)
            body.data.materials.append(body_mat)
            body["forma_part_id"] = "body"
            link_object(body, col)
            created.append(body)

            label = make_front_label_plane("label.front", w * 0.80, h * 0.68, -(d / 2.0) - 0.00035, h * 0.50)
            label.data.materials.append(label_mat)
            label["forma_part_id"] = "label.front"
            link_object(label, col)
            created.append(label)
            uv_slots.append("label.front")
        else:
            r_bottom = (_dim(dims, "bottom_diameter_mm", _dim(dims, "diameter_mm", 60.0)) / 2.0) * MM_TO_M
            r_mid = (_dim(dims, "diameter_mm", 74.0) / 2.0) * MM_TO_M
            r_top = (_dim(dims, "top_diameter_mm", 44.0) / 2.0) * MM_TO_M
            cap_ratio = _dim(dims, "cap_height_ratio", 0.14) if include_cap else 0.0
            cap_ratio = max(0.0, min(0.35, cap_ratio))
            body_h = h * (1.0 - cap_ratio)

            profile = [
                (r_bottom * 0.90, 0.0),
                (r_bottom, body_h * 0.06),
                (r_mid, body_h * 0.48),
                (r_mid * 0.96, body_h * 0.72),
                (r_top, body_h),
            ]
            body = make_lathe_object("body", profile)
            body.data.materials.append(body_mat)
            body["forma_part_id"] = "body"
            link_object(body, col)
            created.append(body)

            if include_cap and cap_ratio > 0.01:
                cap_r = r_top * 1.08
                cap = make_lathe_object(
                    "cap",
                    [(cap_r, body_h), (cap_r, h * 0.97), (cap_r * 0.93, h)],
                )
                cap.data.materials.append(cap_mat)
                cap["forma_part_id"] = "cap"
                link_object(cap, col)
                created.append(cap)

            label_r = max(r_mid, r_bottom)
            label = make_label_band("label.front", label_r, body_h * 0.18, body_h * 0.74, arc_fraction=0.68)
            label.data.materials.append(label_mat)
            label["forma_part_id"] = "label.front"
            link_object(label, col)
            created.append(label)
            uv_slots.append("label.front")

    elif preset == "photo_fit":
        # Real photo-silhouette 3D reconstruction (contour lathe with optional depth flattening + front photo UV projection)
        h = _dim(dims, "height_mm", 180.0) * MM_TO_M
        aspect_hw = max(0.25, min(4.0, float(spec.get("aspect_ratio_hw", 1.0))))
        w = h / aspect_hw
        depth_scale = max(0.12, min(1.0, float(spec.get("depth_scale", 0.35 if aspect_hw <= 1.2 else 1.0))))
        raw_profile = spec.get("profile_rz_norm") or [[0.5 * math.sin(math.pi * i / 23.0), i / 23.0] for i in range(24)]

        mesh = bpy.data.meshes.new("body")
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.new("UVMap")
        segments = 48
        rings = []
        for r_norm, z_norm in raw_profile:
            rx = max(0.002, float(r_norm) * w)
            ry = max(0.002, rx * depth_scale)
            z = float(z_norm) * h
            ring = []
            for s in range(segments):
                theta = (2.0 * math.pi * s) / segments
                ring.append(bm.verts.new((rx * math.cos(theta), ry * math.sin(theta), z)))
            rings.append(ring)

        for i in range(len(rings) - 1):
            for s in range(segments):
                sn = (s + 1) % segments
                face = bm.faces.new((rings[i][s], rings[i][sn], rings[i + 1][sn], rings[i + 1][s]))
                face.smooth = True
                # Planar front-projection UVs so the uploaded photo aligns directly with the 3D silhouette
                for loop in face.loops:
                    co = loop.vert.co
                    u = max(0.0, min(1.0, (co.x / max(w, 1e-6)) + 0.5))
                    v = max(0.0, min(1.0, co.z / max(h, 1e-6)))
                    loop[uv_layer].uv = (u, v)

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()

        photo_tex = spec.get("photo_texture_path") or artwork_path
        photo_mat = create_material(
            "mat_photo_surface",
            base_color=base_color,
            roughness=mat_spec.get("roughness", 0.25),
            metallic=mat_spec.get("metallic", 0.0),
            transmission=mat_spec.get("transmission", 0.0),
            artwork_path=photo_tex,
        )
        body = bpy.data.objects.new("body", mesh)
        body.data.materials.append(photo_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)
        uv_slots.append("body")

    else:  # default: bottle
        h = _dim(dims, "height_mm", 180.0) * MM_TO_M
        diameter = _dim(dims, "diameter_mm", 65.0) * MM_TO_M
        cap_ratio = _dim(dims, "cap_height_ratio", 0.16)
        cap_ratio = max(0.08, min(0.32, cap_ratio))
        r = diameter / 2.0
        neck_r = r * 0.42
        shoulder_z = h * (0.72 - (cap_ratio - 0.16) * 0.5)
        neck_base_z = h * (1.0 - cap_ratio)

        profile = [
            (r * 0.85, 0.0),
            (r * 0.98, h * 0.025),
            (r, h * 0.06),
            (r, shoulder_z),
            (r * 0.90, shoulder_z + (neck_base_z - shoulder_z) * 0.35),
            (r * 0.62, shoulder_z + (neck_base_z - shoulder_z) * 0.72),
            (neck_r, neck_base_z),
            (neck_r, neck_base_z + h * 0.04),
        ]
        body = make_lathe_object("body", profile)
        body.data.materials.append(body_mat)
        body["forma_part_id"] = "body"
        link_object(body, col)
        created.append(body)

        cap_r = neck_r * 1.16
        cap = make_lathe_object(
            "cap",
            [
                (cap_r, neck_base_z),
                (cap_r, h * 0.98),
                (cap_r * 0.92, h),
            ],
        )
        cap.data.materials.append(cap_mat)
        cap["forma_part_id"] = "cap"
        link_object(cap, col)
        created.append(cap)

        label = make_label_band("label.front", r, h * 0.14, shoulder_z * 0.92, arc_fraction=0.68)
        label.data.materials.append(label_mat)
        label["forma_part_id"] = "label.front"
        link_object(label, col)
        created.append(label)
        uv_slots.append("label.front")

    materials = ["mat_body", "mat_cap", "mat_label_front"]
    return created, materials, uv_slots


def compute_geometry_metrics(objs: list[bpy.types.Object]) -> dict[str, Any]:
    min_v = Vector((float("inf"), float("inf"), float("inf")))
    max_v = Vector((float("-inf"), float("-inf"), float("-inf")))
    total_verts = 0
    total_faces = 0
    has_nan = False
    uv_ok = True
    non_manifold_edges = boundary_edges = degenerate_faces = 0

    for obj in objs:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        total_verts += len(mesh.vertices)
        total_faces += len(mesh.polygons)
        has_nan = has_nan or any(not math.isfinite(c) for vert in mesh.vertices for c in vert.co)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        non_manifold_edges += sum(not edge.is_manifold for edge in bm.edges)
        boundary_edges += sum(edge.is_boundary for edge in bm.edges)
        degenerate_faces += sum(face.calc_area() <= 1e-14 for face in bm.faces)
        bm.free()
        if not mesh.uv_layers:
            uv_ok = False
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            if any(math.isnan(c) or math.isinf(c) for c in wc):
                has_nan = True
            min_v.x = min(min_v.x, wc.x)
            min_v.y = min(min_v.y, wc.y)
            min_v.z = min(min_v.z, wc.z)
            max_v.x = max(max_v.x, wc.x)
            max_v.y = max(max_v.y, wc.y)
            max_v.z = max(max_v.z, wc.z)

    size_m = max_v - min_v
    return {
        "vertex_count": total_verts,
        "face_count": total_faces,
        "has_nan": has_nan,
        "uv_present": uv_ok,
        "non_manifold_edges": non_manifold_edges,
        "boundary_edges": boundary_edges,
        "degenerate_faces": degenerate_faces,
        "bbox_mm": {
            "width_mm": round(size_m.x * M_TO_MM, 3),
            "depth_mm": round(size_m.y * M_TO_MM, 3),
            "height_mm": round(size_m.z * M_TO_MM, 3),
        },
        "center_m": [
            round((min_v.x + max_v.x) / 2.0, 5),
            round((min_v.y + max_v.y) / 2.0, 5),
            round((min_v.z + max_v.z) / 2.0, 5),
        ],
        "radius_m": round(size_m.length / 2.0, 5),
    }


def rebuild_rotational_candidate(obj: bpy.types.Object, evidence: list[dict[str, Any]], quality: str, scale_anchor: dict | None, side_consensus: dict | None = None) -> dict[str, Any]:
    """Fit actual opposed mesh surfaces, not a predefined model. Conservative gate."""
    import numpy as np

    def reject(reason, **extra):
        return {"status": "rejected", "reason": reason, **extra}

    # A colored/decorated reference must not silently lose its appearance.
    # This conservative initial route is restricted to plain, low-chroma objects.
    usable = [r["qc"] for r in evidence if r["qc"].get("mask") == "ok"]
    round_refs = [q for q in usable if q.get("circular_footprint_iou", 0) >= 0.86
                  and 0.82 <= q.get("aspect_ratio_hw", 0) <= 1.22]
    if not round_refs:
        return reject("No clear near-circular reference footprint.")
    if any(q.get("foreground_chroma_p90", 1) > 0.16 or q.get("foreground_high_frequency_fraction", 1) > 0.08 for q in usable):
        return reject("Reference appearance may contain non-uniform detail; preserve source material.")
    if scale_anchor:
        return reject("Measured scale needs separate fitting validation; preserve measured geometry.")
    mesh = obj.data
    if not 100 <= len(mesh.vertices) <= 600_000:
        return reject("Source mesh outside fitting budget.")
    xyz = np.array([v.co[:] for v in mesh.vertices], dtype=np.float64)
    if not np.isfinite(xyz).all():
        return reject("Invalid source coordinates.")
    # Thin-axis PCA is a candidate only. Circularity is independently tested in
    # angular sectors. Long/tall objects use their original reconstruction.
    origin = xyz.mean(axis=0)
    _, axes = np.linalg.eigh(np.cov((xyz-origin).T))
    local = (xyz-origin) @ axes
    lo, hi = np.percentile(local, [0.2, 99.8], axis=0)
    ext = hi-lo
    if ext[1] <= 0 or ext[2] <= 0 or ext[0] / max(ext[1], ext[2]) > 0.48 or min(ext[1:])/max(ext[1:]) < 0.82:
        return reject("Mesh is not a thin, near-circular rotational candidate.")
    center = (lo+hi)/2
    origin = origin + axes @ center
    local -= center
    # right-handed frame: X,Y radial directions, Z axis of revolution
    frame = np.column_stack([axes[:, 1], axes[:, 2], axes[:, 0]])
    if np.linalg.det(frame) < 0:
        frame[:, 1] *= -1
    points = (xyz-origin) @ frame
    angle = (np.arctan2(points[:, 1], points[:, 0]) + 2*np.pi) % (2*np.pi)
    radial = np.hypot(points[:, 0], points[:, 1])
    sector = np.floor(angle/(2*np.pi)*32).astype(int) % 32
    maxima = [np.percentile(radial[sector == i], 98) for i in range(32) if np.count_nonzero(sector == i) >= 5]
    if len(maxima) < 30:
        return reject("Insufficient angular outline coverage.")
    radius = float(np.median(maxima))
    if radius <= 1e-6 or np.percentile(np.abs(np.asarray(maxima)-radius), 90)/radius > 0.075:
        return reject("Angular outline is asymmetric.")
    # Avoid removing legitimate disconnected components.
    bm = bmesh.new()
    bm.from_mesh(mesh)
    seen = set()
    if bm.verts:
        pending = [next(iter(bm.verts))]
        while pending:
            v = pending.pop()
            if v in seen:
                continue
            seen.add(v)
            pending.extend(e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in seen)
    single_component = len(seen) == len(bm.verts)
    bm.free()
    if not single_component:
        return reject("Multiple connected components must be preserved.")
    mesh.calc_loop_triangles()
    tree = BVHTree.FromPolygons([Vector(v) for v in points], [tuple(t.vertices) for t in mesh.loop_triangles], all_triangles=True)
    nr = {"fast": 48, "balanced": 80, "high": 112}.get(quality, 80)
    radii = np.linspace(0.0, radius*0.985, nr)
    angles = np.arange(64)*2*np.pi/64
    upper = np.full((nr, 64), np.nan)
    lower = np.full((nr, 64), np.nan)
    zmax, zmin = float(points[:, 2].max()+radius), float(points[:, 2].min()-radius)
    for i, r in enumerate(radii):
        for j, a in enumerate(angles):
            x, y = float(r*np.cos(a)), float(r*np.sin(a))
            u = tree.ray_cast(Vector((x, y, zmax)), Vector((0, 0, -1)))[0]
            l = tree.ray_cast(Vector((x, y, zmin)), Vector((0, 0, 1)))[0]
            if u is not None and l is not None:
                upper[i, j], lower[i, j] = u.z, l.z
    profile = fit_profile(radii, upper, lower, radius)
    if profile["status"] != "accepted":
        return profile
    # Only use photograph-driven dimension changes when two side views agree.
    reference_fit = None
    if side_consensus:
        constrained = constrain_profile(profile, side_consensus)
        if constrained:
            profile = constrained
            reference_fit = constrained["reference_fit"]
    verts, faces = revolve_profile(profile, segments={"fast": 96, "balanced": 160, "high": 224}.get(quality, 160))
    if reference_fit:
        # Canonical upright orientation is inferred from matching side views.
        mapped = np.asarray(verts)
        mapped[:,2] -= mapped[:,2].min()
    else:
        mapped = np.asarray(verts) @ frame.T + origin
        source_bounds = np.ptp(xyz, axis=0)
        if np.max(np.abs(np.ptp(mapped, axis=0)-source_bounds))/max(source_bounds) > 0.10:
            return reject("Candidate bounding dimensions drift too far.")
    candidate = bpy.data.meshes.new("FORMA_FittedRadialSurface")
    candidate.from_pydata(mapped.tolist(), [], faces)
    candidate.update()
    check = bmesh.new()
    check.from_mesh(candidate)
    bmesh.ops.recalc_face_normals(check, faces=check.faces)
    valid = all(e.is_manifold for e in check.edges) and all(face.calc_area() > 1e-14 for face in check.faces)
    if valid:
        check.to_mesh(candidate)
    check.free()
    if not valid:
        bpy.data.meshes.remove(candidate)
        return reject("Candidate topology validation failed.")
    colors = [q["foreground_color_srgb"] for q in round_refs if q.get("foreground_color_srgb")]
    srgb = np.median(colors, axis=0) if colors else np.array([0.82, 0.82, 0.82])
    linear = np.where(srgb <= 0.04045, srgb/12.92, ((srgb+0.055)/1.055)**2.4)
    candidate.materials.append(create_material("FORMA estimated uniform material", base_color=tuple(linear.tolist()+[1.0]), roughness=0.42))
    for face in candidate.polygons:
        face.use_smooth = True
    obj.data = candidate
    if reference_fit:
        obj.location = (0,0,0)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)
    obj.name = "FORMA_FittedRotationalSurface"
    return {"status": "accepted", "method": "opposed_surface_radial_fit", "reference_count": len(round_refs),
            "angular_residual": profile["angular_residual"], "fit_residual": profile["fit_residual"],
            "central_opening": profile["central_opening"], "outer_radius_fraction": profile["outer_radius_fraction"],
            "vertices": len(candidate.vertices), "faces": len(candidate.polygons),
            "appearance": "estimated uniform material; no texture recovery",
            "reference_fit": reference_fit,
            "reason": "Reference side-envelope constrained and reoriented; hidden surfaces remain inferred." if reference_fit else "Rebuilt from measured opposing neural surfaces and circular reference evidence; not reference-calibrated."}


def constrained_refinement(obj: bpy.types.Object, quality: str) -> dict[str, Any]:
    """Bounded local smoothing; protect open boundaries and sharp dihedral edges.
    Reject candidate if bounds drift or topology degenerates. Not reference-aligned QA.
    """
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    before = [v.co.copy() for v in bm.verts]
    if not before:
        bm.free()
        return {"status": "skipped", "reason": "empty mesh"}
    extent = max((max(v[i] for v in before) - min(v[i] for v in before)) for i in range(3))
    if extent <= 1e-9 or len(before) > 400_000:
        bm.free()
        return {"status": "skipped", "reason": "degenerate extent or vertex budget"}
    protected = set()
    for edge in bm.edges:
        if not edge.is_manifold or edge.calc_face_angle(0.0) > math.radians(40):
            protected.update(edge.verts)
    movable = [v for v in bm.verts if v not in protected and len(v.link_edges) >= 3]
    base_degenerate = sum(face.calc_area() <= 1e-14 for face in bm.faces)
    passes = {"fast": 0, "balanced": 2, "high": 4}.get(quality, 2)
    # Taubin pair limits shrinkage; per-vertex displacement stays bounded.
    for _ in range(passes):
        for factor in (0.35, -0.37):
            changes = []
            for vert in movable:
                neighbors = [edge.other_vert(vert).co for edge in vert.link_edges]
                mean = sum(neighbors, Vector((0, 0, 0))) / len(neighbors)
                delta = (mean - vert.co) * factor
                limit = min(extent * 0.0015, min(edge.calc_length() for edge in vert.link_edges) * 0.18)
                if delta.length > limit > 0:
                    delta *= limit / delta.length
                changes.append((vert, vert.co + delta))
            for vert, position in changes:
                vert.co = position
    after = [v.co.copy() for v in bm.verts]
    bounds_drift = max(abs((max(v[i] for v in after) - min(v[i] for v in after)) - (max(v[i] for v in before) - min(v[i] for v in before))) for i in range(3)) / extent
    new_degenerate = sum(face.calc_area() <= 1e-14 for face in bm.faces)
    accepted = bounds_drift <= 0.005 and new_degenerate <= base_degenerate and all(math.isfinite(c) for p in after for c in p)
    if accepted:
        bm.normal_update()
        bm.to_mesh(mesh)
        mesh.update()
    bm.free()
    return {"status": "accepted" if accepted else "rejected", "passes": passes,
            "protected_vertices": len(protected), "movable_vertices": len(movable),
            "relative_bounds_drift": bounds_drift, "degenerate_before": base_degenerate,
            "degenerate_candidate": new_degenerate}


def setup_studio(
    metrics: dict[str, Any],
    preset: str = "studio_softbox",
    camera_angle: str = "three_quarter",
    resolution: tuple[int, int] = (768, 768),
) -> bpy.types.Object:
    scene = bpy.context.scene
    col = ensure_collection("FORMA_Studio")

    center = Vector(metrics["center_m"])
    radius = max(metrics["radius_m"], 0.05)

    # World background
    world = bpy.data.worlds.new("FORMA_World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        if preset == "dramatic_rim":
            bg.inputs[0].default_value = (0.04, 0.045, 0.055, 1.0)
            bg.inputs[1].default_value = 0.35
        else:
            bg.inputs[0].default_value = (0.92, 0.93, 0.95, 1.0)
            bg.inputs[1].default_value = 0.65

    # Studio floor for grounding
    if preset != "transparent":
        floor_mesh = bpy.data.meshes.new("studio_floor")
        bm = bmesh.new()
        bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=radius * 12.0)
        bm.to_mesh(floor_mesh)
        bm.free()
        floor = bpy.data.objects.new("studio_floor", floor_mesh)
        floor.location = (0.0, 0.0, -0.0002)
        floor_color = (0.07, 0.075, 0.09, 1.0) if preset == "dramatic_rim" else (0.94, 0.945, 0.955, 1.0)
        floor.data.materials.append(create_material("mat_floor", base_color=floor_color, roughness=0.72))
        link_object(floor, col)

    # Three-point softbox lighting
    def add_area_light(name: str, loc: tuple[float, float, float], energy: float, size: float, color=(1.0, 1.0, 1.0)):
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        ldata.color = color
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        lobj.location = loc
        direction = center - Vector(loc)
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        link_object(lobj, col)

    d = radius * 4.0
    add_area_light("KeyLight", (d * 0.9, -d * 0.9, d * 1.1), energy=18.0 * (d**2), size=radius * 2.5, color=(1.0, 0.98, 0.95))
    add_area_light("FillLight", (-d * 1.1, -d * 0.6, d * 0.7), energy=8.5 * (d**2), size=radius * 3.0, color=(0.94, 0.97, 1.0))
    add_area_light("RimLight", (0.0, d * 1.2, d * 1.0), energy=12.0 * (d**2), size=radius * 2.0, color=(1.0, 1.0, 1.0))

    # Camera placement
    cam_data = bpy.data.cameras.new("FORMA_Camera")
    cam_data.lens = 55.0
    cam_obj = bpy.data.objects.new("FORMA_Camera", cam_data)
    dist = radius * 4.6
    if camera_angle == "front":
        cam_loc = (center.x, center.y - dist, center.z)
    elif camera_angle == "side":
        cam_loc = (center.x + dist, center.y, center.z)
    elif camera_angle == "top":
        cam_loc = (center.x, center.y - dist * 0.25, center.z + dist * 1.1)
    else:  # three_quarter
        cam_loc = (center.x + dist * 0.52, center.y - dist * 0.84, center.z + dist * 0.28)

    cam_obj.location = cam_loc
    cam_obj.rotation_euler = (center - Vector(cam_loc)).to_track_quat("-Z", "Y").to_euler()
    link_object(cam_obj, col)
    scene.camera = cam_obj

    # Deterministic renderer selection (Cycles CPU works reliably headless on all macOS arm64)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.resolution_x = int(resolution[0])
    scene.render.resolution_y = int(resolution[1])
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = preset == "transparent"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    return cam_obj


def main() -> int:
    args = parse_args()
    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))

    clear_scene()
    action = spec.get("action", "build_and_render")
    out_dir = Path(spec["output_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if action == "create_reference_scene":
        # Build a clean Blender modeling workspace pre-loaded with the user's uploaded PNG/photos as Reference Image Empties
        ref_col = ensure_collection("FORMA_References")
        ref_images: list[dict[str, Any]] = spec.get("reference_images", [])
        ref_height_m = _dim(spec.get("dimensions_mm", {}), "height_mm", 180.0) * MM_TO_M

        for idx, item in enumerate(ref_images):
            img_path = item.get("path")
            if not img_path or not os.path.isfile(img_path):
                continue
            role = item.get("role", "front" if idx == 0 else f"view_{idx + 1}")
            img = bpy.data.images.load(img_path, check_existing=True)
            img.pack()

            empty = bpy.data.objects.new(f"Ref_{role}_{idx + 1}", None)
            empty.empty_display_type = "IMAGE"
            empty.data = img
            empty.empty_display_size = ref_height_m
            empty.use_empty_image_alpha = True
            empty.color = (1.0, 1.0, 1.0, 0.92)
            # Stand upright facing -Y (front view) by default, offset additional views cleanly
            if idx == 0:
                empty.location = (0.0, 0.0, ref_height_m * 0.5)
                empty.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
            elif idx == 1:
                empty.location = (ref_height_m * 1.1, 0.0, ref_height_m * 0.5)
                empty.rotation_euler = (math.pi / 2.0, 0.0, -math.pi / 2.0)
            else:
                empty.location = (ref_height_m * 1.1 * idx, 0.0, ref_height_m * 0.5)
                empty.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
            link_object(empty, ref_col)

        # Pre-pack any label artwork images for easy material assignment inside Blender
        for art_path in spec.get("artwork_paths", []):
            if art_path and os.path.isfile(art_path):
                aimg = bpy.data.images.load(art_path, check_existing=True)
                aimg.pack()

        dummy_metrics = {
            "center_m": [0.0, 0.0, ref_height_m * 0.5],
            "radius_m": max(ref_height_m * 0.6, 0.08),
        }
        setup_studio(dummy_metrics, preset="studio_softbox", camera_angle="front", resolution=(768, 768))

        blend_path = out_dir / "reference_scene.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

        result = {
            "schema_version": 1,
            "status": "succeeded",
            "blender_version": bpy.app.version_string,
            "reference_count": len(ref_images),
            "artifacts": {"blend": str(blend_path)},
        }
        result_path = Path(spec.get("result_path", out_dir / "result.json")).resolve()
        result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return 0

    if action == "import_hull_and_render":
        hull = json.loads(Path(spec["hull_path"]).read_text(encoding="utf-8"))
        mesh = bpy.data.meshes.new("FORMA_OrthographicHull")
        mesh.from_pydata(hull["vertices"], [], hull["faces"])
        mesh.update()
        obj = bpy.data.objects.new("Orthographic Hull (Approximate)", mesh)
        col = ensure_collection("FORMA_Product")
        link_object(obj, col)
        # Apply an explicit scale anchor, or keep the relative workspace scale.
        anchor = spec.get("scale_anchor")
        if anchor:
            dims = compute_geometry_metrics([obj])["bbox_mm"]
            key = {"height": "height_mm", "width": "width_mm", "depth": "depth_mm"}.get(anchor["dimension"])
            actual = dims[key] if key else max(dims["width_mm"], dims["depth_mm"])
            factor = float(anchor["value_mm"]) / max(actual, 1e-6)
            obj.scale = (factor,) * 3
        bpy.context.view_layer.update()
        # Gentle non-destructive voxel-surface smoothing, not a claim of retopology.
        smooth = obj.modifiers.new("FORMA_HullSmooth", "SMOOTH")
        smooth.factor = 0.35
        smooth.iterations = 2
        for poly in mesh.polygons:
            poly.use_smooth = True
        mat = spec.get("material") or {}
        rgba = list(mat.get("base_color_srgb", [0.88, 0.89, 0.91, 1.0]))
        if len(rgba) == 3:
            rgba.append(1.0)
        obj.data.materials.append(create_material(
            "Hull neutral material", base_color=tuple(rgba),
            roughness=float(mat.get("roughness", 0.5)),
            metallic=float(mat.get("metallic", 0.0)),
            transmission=float(mat.get("transmission", 0.0)),
            ior=float(mat.get("ior", 1.45)),
        ))
        product_objs, materials, uv_slots = [obj], ["Hull neutral material"], []
    elif action == "import_glb_and_render":
        import_glb_path = spec["import_glb_path"]
        bpy.ops.import_scene.gltf(filepath=import_glb_path)
        col = ensure_collection("FORMA_Product")
        product_objs = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
        if not product_objs:
            raise RuntimeError("Imported GLB contained no mesh objects")
        for obj in product_objs:
            link_object(obj, col)

        # Normalize scale to requested height_mm and ground at Z=0
        raw_metrics = compute_geometry_metrics(product_objs)
        dims = raw_metrics["bbox_mm"]
        anchor = spec.get("scale_anchor")
        if anchor:
            key = {"height": "height_mm", "width": "width_mm", "depth": "depth_mm"}.get(anchor["dimension"])
            actual = dims[key] if key else max(dims["width_mm"], dims["depth_mm"])
            scale_factor = float(anchor["value_mm"]) / max(actual, 1e-3)
        else:
            # Relative scale: normalize longest dimension for studio viewing, not physical measurement.
            scale_factor = 180.0 / max(max(dims.values()), 1e-3)
        for obj in product_objs:
            obj.scale = (obj.scale.x * scale_factor, obj.scale.y * scale_factor, obj.scale.z * scale_factor)
        bpy.context.view_layer.update()

        # Recenter X/Y and sit bottom at Z=0
        min_z = min((obj.matrix_world @ Vector(c)).z for obj in product_objs for c in obj.bound_box)
        mid_x = sum((obj.matrix_world @ Vector(c)).x for obj in product_objs for c in obj.bound_box) / (8 * len(product_objs))
        mid_y = sum((obj.matrix_world @ Vector(c)).y for obj in product_objs for c in obj.bound_box) / (8 * len(product_objs))
        subsurf_level = max(0, min(3, int(spec.get("subsurf_level", 2))))
        topology_mode = spec.get("topology_mode", "clean_quad")
        clean_objs: list[bpy.types.Object] = []
        bake_results: list[bool] = []
        refinement_reports = []
        adaptive = bool(spec.get("adaptive_refinement"))
        radial_report = {"status": "skipped", "reason": "Requires automatic mode and a single mesh."}

        for obj in product_objs:
            obj.location.x -= mid_x
            obj.location.y -= mid_y
            obj.location.z -= min_z
            bpy.context.view_layer.update()

            # Apply transforms so voxel size and modifiers work in true metres
            bpy.ops.object.select_all(action="DESELECT")
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

            # Weld vertices & clean normals
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            max_dim = max(obj.dimensions.x, obj.dimensions.y, obj.dimensions.z, 1e-6)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=min(0.0001, max_dim * 0.00015))
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.to_mesh(obj.data)
            bm.free()

            color_attr_name = obj.data.color_attributes[0].name if obj.data.color_attributes else None

            if adaptive:
                if len(product_objs) == 1:
                    radial_report = rebuild_rotational_candidate(obj, spec.get("radial_reference_evidence", []), spec.get("quality", "balanced"), spec.get("scale_anchor"), spec.get("reference_side_consensus"))
                    if radial_report["status"] == "accepted":
                        refinement_reports.append({"object": obj.name, "status": "rebuilt", "reason": radial_report["reason"]})
                        bake_results.append(False)
                        clean_objs.append(obj)
                        continue
                # Preserve imported topology, texture and intentional openings by
                # default. Avoid voxel remesh on uncertain arbitrary geometry.
                report = constrained_refinement(obj, spec.get("quality", "balanced"))
                report["object"] = obj.name
                refinement_reports.append(report)
                bake_results.append(False)
                if not obj.data.materials:
                    obj.data.materials.append(create_material("FORMA neutral", roughness=0.5))
                clean_objs.append(obj)
                continue

            if topology_mode == "clean_quad":
                # Keep original high-res mesh hidden as color/surface transfer source
                src_mesh = obj.data.copy()
                src_obj = bpy.data.objects.new(f"_{obj.name}_color_src", src_mesh)
                src_obj.matrix_world = obj.matrix_world.copy()
                col.objects.link(src_obj)

                # 1. Clean uniform manifold quad-dominant Voxel Remesh (~1.1% of max bbox dim)
                # Bound memory while using a finer sampling for thin objects.
                extent = max(obj.dimensions)
                thin_extent = min(obj.dimensions)
                remesh = obj.modifiers.new(name="FORMA_QuadRemesh", type="REMESH")
                remesh.mode = "VOXEL"
                remesh.voxel_size = max(extent / 240.0, min(extent / 120.0, thin_extent / 12.0))
                remesh.use_smooth_shade = True
                bpy.ops.object.modifier_apply(modifier=remesh.name)

                # 2. Volume-preserving Corrective Smooth (removes voxel stair-stepping without shrinking rims)
                csmooth = obj.modifiers.new(name="FORMA_CorrectiveSmooth", type="CORRECTIVE_SMOOTH")
                csmooth.factor = 0.25
                csmooth.iterations = 3
                csmooth.smooth_type = "LENGTH_WEIGHTED"
                bpy.ops.object.modifier_apply(modifier=csmooth.name)

                # 3. Transfer original TripoSR vertex colors onto the clean quad mesh
                if color_attr_name:
                    if color_attr_name not in obj.data.color_attributes:
                        obj.data.color_attributes.new(name=color_attr_name, type="BYTE_COLOR", domain="CORNER")
                    dt = obj.modifiers.new(name="FORMA_ColorTransfer", type="DATA_TRANSFER")
                    dt.object = src_obj
                    dt.use_loop_data = True
                    dt.data_types_loops = {"COLOR_CORNER"}
                    dt.loop_mapping = "POLYINTERP_NEAREST"
                    bpy.ops.object.modifier_apply(modifier=dt.name)

                # Remove temporary color source object so it doesn't pollute scene/GLB
                bpy.data.objects.remove(src_obj, do_unlink=True)
                bpy.data.meshes.remove(src_mesh, do_unlink=True)

                # 4. Clean Smart UV unwrap on the quad mesh (enables artwork/texture editing & baking)
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.02)
                bpy.ops.object.mode_set(mode="OBJECT")

                # 5. Real Cycles UV Texture Baking (bakes high-res vertex colors onto clean 1024x1024 UV albedo texture)
                baked_img_path = out_dir / f"{obj.name}_baked_albedo.png"
                baked_img = bpy.data.images.new(name=f"FORMA_BakedAlbedo_{obj.name}", width=1024, height=1024, alpha=False)
                baked_img.filepath_raw = str(baked_img_path)
                baked_img.file_format = "PNG"

                # Temporary material for baking from transferred Color Attribute -> UV Image Texture
                bake_mat = bpy.data.materials.new(name=f"_FORMA_BakeMat_{obj.name}")
                bake_mat.use_nodes = True
                bnt = bake_mat.node_tree
                bnt.nodes.clear()
                b_out = bnt.nodes.new("ShaderNodeOutputMaterial")
                b_bsdf = bnt.nodes.new("ShaderNodeBsdfPrincipled")
                if color_attr_name:
                    b_attr = bnt.nodes.new("ShaderNodeAttribute")
                    b_attr.attribute_name = color_attr_name
                    bnt.links.new(b_attr.outputs["Color"], b_bsdf.inputs["Base Color"])
                else:
                    b_bsdf.inputs["Base Color"].default_value = (0.91, 0.92, 0.94, 1.0)
                bnt.links.new(b_bsdf.outputs["BSDF"], b_out.inputs["Surface"])

                # Unlinked target Image Texture node MUST be active/selected for Cycles bake target
                b_tex = bnt.nodes.new("ShaderNodeTexImage")
                b_tex.image = baked_img
                bnt.nodes.active = b_tex
                b_tex.select = True

                obj.data.materials.clear()
                obj.data.materials.append(bake_mat)

                scene = bpy.context.scene
                scene.render.engine = "CYCLES"
                scene.cycles.device = "CPU"
                scene.cycles.samples = 4
                bpy.ops.object.select_all(action="DESELECT")
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                try:
                    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"}, margin=8)
                    baked_img.save()
                    baked_img.pack()
                    has_baked_tex = baked_img_path.is_file()
                except Exception:
                    has_baked_tex = False

                # 6. Non-destructive Catmull-Clark Subdivision Surface for ultra-smooth silhouette
                if subsurf_level > 0:
                    subsurf = obj.modifiers.new(name="FORMA_Subsurf", type="SUBSURF")
                    subsurf.subdivision_type = "CATMULL_CLARK"
                    subsurf.levels = min(subsurf_level, 2)
                    subsurf.render_levels = min(subsurf_level, 2)
            else:
                has_baked_tex = False
                baked_img = None
                if subsurf_level > 0:
                    smooth_mod = obj.modifiers.new(name="FORMA_Smooth", type="SMOOTH")
                    smooth_mod.factor = 0.2
                    smooth_mod.iterations = 2

                    subsurf = obj.modifiers.new(name="FORMA_Subsurf", type="SUBSURF")
                    subsurf.subdivision_type = "CATMULL_CLARK"
                    subsurf.levels = subsurf_level
                    subsurf.render_levels = subsurf_level

            for poly in obj.data.polygons:
                poly.use_smooth = True

            # High-fidelity studio PBR material using Baked UV Texture (or transferred Color Attribute) + clearcoat
            hi_mat = bpy.data.materials.new(name=f"FORMA_StudioPBR_{obj.name}")
            hi_mat.use_nodes = True
            nt = hi_mat.node_tree
            nt.nodes.clear()
            out_n = nt.nodes.new("ShaderNodeOutputMaterial")
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            mat = spec.get("material") or {}
            bsdf.inputs["Roughness"].default_value = float(mat.get("roughness", 0.5))
            bsdf.inputs["Metallic"].default_value = float(mat.get("metallic", 0.0))
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = float(mat.get("transmission", 0.0))
            if "IOR" in bsdf.inputs:
                bsdf.inputs["IOR"].default_value = float(mat.get("ior", 1.45))
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.0
                bsdf.inputs["Coat Roughness"].default_value = 0.10
            if has_baked_tex and baked_img is not None:
                tex_n = nt.nodes.new("ShaderNodeTexImage")
                tex_n.image = baked_img
                nt.links.new(tex_n.outputs["Color"], bsdf.inputs["Base Color"])
            elif color_attr_name:
                attr_n = nt.nodes.new("ShaderNodeAttribute")
                attr_n.attribute_name = color_attr_name
                nt.links.new(attr_n.outputs["Color"], bsdf.inputs["Base Color"])
            else:
                rgba = list(mat.get("base_color_srgb", [0.91, 0.92, 0.94, 1.0]))
                if len(rgba) == 3:
                    rgba.append(1.0)
                bsdf.inputs["Base Color"].default_value = tuple(rgba)
            nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])
            obj.data.materials.clear()
            obj.data.materials.append(hi_mat)
            bake_results.append(has_baked_tex)
            clean_objs.append(obj)

        product_objs = clean_objs
        bpy.context.view_layer.update()

        materials = [m.name for m in bpy.data.materials]
        uv_slots = [obj.name for obj in product_objs]
    else:
        product_objs, materials, uv_slots = build_parametric_product(spec)

    metrics = compute_geometry_metrics(product_objs)

    artifacts: dict[str, str] = {}

    # Export GLB of product objects only (before studio floor/lights)
    glb_path = out_dir / "preview.glb"
    bpy.ops.object.select_all(action="DESELECT")
    for obj in product_objs:
        obj.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_texcoords=True,
        export_normals=True,
        export_materials="EXPORT",
    )
    artifacts["glb"] = str(glb_path)

    # Setup studio scene & save master .blend
    studio_cfg = spec.get("studio", {})
    resolution = tuple(studio_cfg.get("resolution", [768, 768]))
    setup_studio(
        metrics,
        preset=studio_cfg.get("preset", "studio_softbox"),
        camera_angle=studio_cfg.get("camera_angle", "three_quarter"),
        resolution=resolution,
    )

    blend_path = out_dir / "model.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    artifacts["blend"] = str(blend_path)

    if action in ("build_and_render", "render", "import_glb_and_render", "import_hull_and_render"):
        render_path = out_dir / "beauty.png"
        bpy.context.scene.render.filepath = str(render_path)
        bpy.ops.render.render(write_still=True)
        artifacts["beauty_png"] = str(render_path)

    result = {
        "schema_version": 1,
        "status": "succeeded",
        "blender_version": bpy.app.version_string,
        "preset": spec.get("preset", "bottle"),
        "parts": [obj.get("forma_part_id", obj.name) for obj in product_objs],
        "materials": materials,
        "uv_slots": uv_slots,
        "geometry_metrics": metrics,
        "artifacts": artifacts,
        "uv_unwrapped": metrics["uv_present"],
        "cycles_baked": action == "import_glb_and_render" and bool(bake_results) and all(bake_results),
        "adaptive_refinement": refinement_reports if action == "import_glb_and_render" else [],
        "radial_reconstruction": radial_report if action == "import_glb_and_render" else {"status": "skipped", "reason": "Not a neural mesh import."},
    }
    result_path = Path(spec.get("result_path", out_dir / "result.json")).resolve()
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
