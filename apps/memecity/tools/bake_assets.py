#!/usr/bin/env python3
"""
MEME City Offline Blender Asset Baker
=====================================
Extracts LowPoly_City_01Readyblender.rar and textures.rar via bsdtar into a
temporary directory (always cleaned up in try/finally), invokes Blender CLI
in background mode, and generates apps/memecity/assets/:
  - color_1024x1024.mtex   ("MTEX" top-row-first RGBA8888 texture)
  - vehicles/veh_<name>.m3d (20 centered +Z-forward decimated vehicle meshes)
  - chunks/chunk_<id>.m3d  (chunk_0 terrain/water + 100m spatial city chunks)
  - city_world.bin         ("MCW1" chunks, road graph, AABBs, landmarks, spawns, water)

Usage:
  python3 apps/memecity/tools/bake_assets.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_BLEND_RAR = Path("/Users/anshsharma/Downloads/LowPoly_City_01Readyblender.rar")
DEFAULT_TEX_RAR = Path("/Users/anshsharma/Downloads/textures.rar")
DEFAULT_BLENDER = Path("/Applications/Blender.app/Contents/MacOS/Blender")
SCRIPT_PATH = Path(__file__).resolve()
DEFAULT_OUT_DIR = SCRIPT_PATH.parent.parent / "assets"


def find_bsdtar() -> str:
    for candidate in (
        shutil.which("bsdtar"),
        "/opt/anaconda3/bin/bsdtar",
        "/usr/bin/bsdtar",
        "/opt/homebrew/bin/bsdtar",
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise FileNotFoundError("bsdtar executable not found on system")


def run_outer(args: argparse.Namespace) -> int:
    blend_rar = Path(args.blend_rar)
    tex_rar = Path(args.tex_rar)
    out_dir = Path(args.out_dir)
    blender = Path(args.blender)

    if not blend_rar.is_file():
        raise FileNotFoundError(f"Missing blend archive: {blend_rar}")
    if not tex_rar.is_file():
        raise FileNotFoundError(f"Missing texture archive: {tex_rar}")
    if not blender.is_file():
        raise FileNotFoundError(f"Missing Blender executable: {blender}")

    bsdtar = find_bsdtar()
    tmpdir = Path(tempfile.mkdtemp(prefix="memecity_bake_"))
    try:
        print(f"[bake] Extracting {blend_rar.name} and {tex_rar.name}...")
        subprocess.run([bsdtar, "-xf", str(blend_rar), "-C", str(tmpdir)], check=True)
        subprocess.run([bsdtar, "-xf", str(tex_rar), "-C", str(tmpdir)], check=True)

        blend_candidates = sorted(tmpdir.rglob("LowPoly_City_01Ready.blend"))
        if not blend_candidates:
            blend_candidates = sorted(tmpdir.rglob("*.blend"))
        if not blend_candidates:
            raise FileNotFoundError("No .blend file found inside extracted archive")
        blend_path = blend_candidates[0]

        tex_candidates = sorted(tmpdir.rglob("color_1024x1024.jpg"))
        if not tex_candidates:
            raise FileNotFoundError("color_1024x1024.jpg not found inside textures archive")
        tex_path = tex_candidates[0]

        cmd = [
            str(blender),
            "--background",
            str(blend_path),
            "--python",
            str(SCRIPT_PATH),
            "--",
            "--inside-blender",
            "--tex-path",
            str(tex_path),
            "--out-dir",
            str(out_dir),
        ]
        print(f"[bake] Running Blender baker -> {out_dir}")
        subprocess.run(cmd, check=True)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return 0


# ---------------------------------------------------------------------------
# Blender-side asset baking implementation
# ---------------------------------------------------------------------------

def run_inside_blender(args: argparse.Namespace) -> int:
    import math
    import struct
    from collections import deque
    import bmesh
    import bpy
    import numpy as np
    from mathutils import Vector

    tex_path = Path(args.tex_path)
    out_dir = Path(args.out_dir)
    veh_dir = out_dir / "vehicles"
    chunk_dir = out_dir / "chunks"

    out_dir.mkdir(parents=True, exist_ok=True)
    veh_dir.mkdir(parents=True, exist_ok=True)
    chunk_dir.mkdir(parents=True, exist_ok=True)

    # Clear stale .m3d files so output directory reflects exact current bake
    for p in veh_dir.glob("veh_*.m3d"):
        p.unlink()
    for p in chunk_dir.glob("chunk_*.m3d"):
        p.unlink()

    def to_meme(v: Vector) -> Vector:
        return Vector((v.x, v.z, -v.y))

    # 1. Bake color_1024x1024.mtex ("MTEX")
    def bake_texture() -> None:
        img = bpy.data.images.load(str(tex_path), check_existing=True)
        w, h = int(img.size[0]), int(img.size[1])
        if w != 1024 or h != 1024:
            raise RuntimeError(f"Expected 1024x1024 texture, got {w}x{h}")
        px = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
        rgba = np.clip(px[::-1, :, :] * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        mtex_path = out_dir / "color_1024x1024.mtex"
        with open(mtex_path, "wb") as f:
            f.write(b"MTEX")
            f.write(struct.pack("<III", w, h, 1))
            f.write(rgba.tobytes())
        print(f"[bake] Wrote {mtex_path} ({mtex_path.stat().st_size} bytes)")

    # Sun direction in MEME coordinates for directional vertex shading
    sun_obj = bpy.data.objects.get("Sun")
    if sun_obj is None or sun_obj.type != "LIGHT":
        sun_obj = next(
            (o for o in bpy.data.objects if o.type == "LIGHT" and o.data.type == "SUN"),
            None,
        )
    if sun_obj is not None:
        to_sun_b = (sun_obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    else:
        to_sun_b = Vector((0.3873, 0.3251, 0.8627)).normalized()
    to_sun_m = Vector((to_sun_b.x, to_sun_b.z, -to_sun_b.y)).normalized()

    def pack_shade(n_m: Vector) -> int:
        t = 0.5 + 0.5 * n_m.dot(to_sun_m)
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
        shade = int(round(180.0 + 75.0 * t))
        if shade < 180:
            shade = 180
        elif shade > 255:
            shade = 255
        return 0xFF000000 | (shade << 16) | (shade << 8) | shade

    def write_m3d(path: Path, tris: list[tuple[tuple[float, float, float, float, float], ...]]) -> tuple[int, int]:
        """Deduplicates vertices by (x_q, y_q, z_q, u_q, v_q, rgba) and writes M3D1."""
        verts: list[tuple[float, float, float, float, float, int]] = []
        indices: list[int] = []
        vmap: dict[tuple[int, int, int, int, int, int], int] = {}

        for p0, p1, p2, uv0, uv1, uv2 in tris:
            ax, ay, az = p0
            bx, by, bz = p1
            cx, cy, cz = p2
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nlen > 1e-9:
                n_m = Vector((nx / nlen, ny / nlen, nz / nlen))
            else:
                n_m = Vector((0.0, 1.0, 0.0))
            rgba = pack_shade(n_m)

            for pos, uv in ((p0, uv0), (p1, uv1), (p2, uv2)):
                px_, py_, pz_ = pos
                u_, v_ = uv
                key = (
                    int(round(px_ * 10000.0)),
                    int(round(py_ * 10000.0)),
                    int(round(pz_ * 10000.0)),
                    int(round(u_ * 10000.0)),
                    int(round(v_ * 10000.0)),
                    rgba,
                )
                idx = vmap.get(key)
                if idx is None:
                    idx = len(verts)
                    vmap[key] = idx
                    verts.append((px_, py_, pz_, u_, v_, rgba))
                indices.append(idx)

        with open(path, "wb") as f:
            f.write(b"M3D1")
            f.write(struct.pack("<II", len(verts), len(indices)))
            pack_v = struct.Struct("<fffffI").pack
            for v in verts:
                f.write(pack_v(*v))
            if indices:
                f.write(struct.pack(f"<{len(indices)}I", *indices))
        return len(verts), len(indices) // 3

    def decimate_mesh_copy(src_mesh, ratio: float, apply_nodes_from=None):
        """Returns a new Blender Mesh datablock with COLLAPSE decimation applied."""
        # If apply_nodes_from has non-AutoSmooth modifiers, evaluate first; here all NODES are Auto Smooth
        tmp_mesh = src_mesh.copy()
        if ratio < 0.999:
            tmp_obj = bpy.data.objects.new("__bake_tmp__", tmp_mesh)
            bpy.context.scene.collection.objects.link(tmp_obj)
            mod = tmp_obj.modifiers.new(name="Decimate", type="DECIMATE")
            mod.decimate_type = "COLLAPSE"
            mod.ratio = max(0.005, min(1.0, ratio))
            mod.delimit = {"UV"}
            mod.use_collapse_triangulate = True
            depsgraph = bpy.context.evaluated_depsgraph_get()
            eval_obj = tmp_obj.evaluated_get(depsgraph)
            dec_mesh = bpy.data.meshes.new_from_object(eval_obj)
            bpy.context.scene.collection.objects.unlink(tmp_obj)
            bpy.data.objects.remove(tmp_obj)
            bpy.data.meshes.remove(tmp_mesh)
            return dec_mesh
        return tmp_mesh

    def extract_mesh_tris_local(mesh_data) -> list:
        mesh_data.calc_loop_triangles()
        uv_layer = mesh_data.uv_layers.get("UVMap") or mesh_data.uv_layers.active
        uv_data = uv_layer.data if uv_layer is not None else None
        verts = mesh_data.vertices
        loops = mesh_data.loops
        out = []
        for lt in mesh_data.loop_triangles:
            l0, l1, l2 = lt.loops[0], lt.loops[1], lt.loops[2]
            v0 = verts[loops[l0].vertex_index].co
            v1 = verts[loops[l1].vertex_index].co
            v2 = verts[loops[l2].vertex_index].co
            if uv_data is not None:
                u0, w0 = uv_data[l0].uv.x, 1.0 - uv_data[l0].uv.y
                u1, w1 = uv_data[l1].uv.x, 1.0 - uv_data[l1].uv.y
                u2, w2 = uv_data[l2].uv.x, 1.0 - uv_data[l2].uv.y
            else:
                u0 = w0 = u1 = w1 = u2 = w2 = 0.0
            out.append(((v0.x, v0.y, v0.z), (v1.x, v1.y, v1.z), (v2.x, v2.y, v2.z), (u0, w0), (u1, w1), (u2, w2)))
        return out

    # 2. Bake 20 canonical vehicle meshes + extract 443 parked car spawns
    def pick_canonical_vehicle(objs: list) -> object:
        def score(o):
            xs = [v.co.x for v in o.data.vertices]
            zs = [v.co.z for v in o.data.vertices]
            dx = max(xs) - min(xs)
            dz = max(zs) - min(zs)
            z_aligned = 0 if dx <= dz * 1.1 else 1
            det_ok = 0 if o.matrix_world.to_3x3().determinant() > 0.0 else 1
            unit_scale = 0 if all(abs(s - 1.0) < 1e-3 for s in o.scale) else 1
            uv_layer = o.data.uv_layers.get("UVMap") or o.data.uv_layers.active
            uv_bad = 0
            if uv_layer is not None:
                for l in uv_layer.data:
                    if l.uv.x < -1e-4 or l.uv.x > 1.0 + 1e-4 or l.uv.y < -1e-4 or l.uv.y > 1.0 + 1e-4:
                        uv_bad = 1
                        break
            no_mods = 0 if len(o.modifiers) == 0 else 1
            return (z_aligned, det_ok, unit_scale, uv_bad, no_mods, o.name)

        return min(objs, key=score)

    def bake_vehicles_and_spawns() -> list[tuple[int, float, float, float, float, int]]:
        tcol = bpy.data.collections["transport"]
        by_base: dict[str, list] = {}
        for o in tcol.objects:
            if o.type != "MESH":
                continue
            base = o.name.split(".")[0]
            by_base.setdefault(base, []).append(o)

        canonical_order = (
            "car_a", "car_b", "car_c", "car_d", "car_e",
            "car_f", "car_g", "car_h", "car_i", "car_j",
            "jeep_a", "jeep_b", "jeep_c", "jeep_d", "jeep_e", "jeep_f", "jeep_g",
            "truck", "tractor_a", "tractor_b",
        )
        if set(by_base.keys()) != set(canonical_order):
            raise RuntimeError(
                f"Expected vehicle models {canonical_order}, got {sorted(by_base.keys())}"
            )
        model_names = list(canonical_order)
        model_to_idx = {name: i for i, name in enumerate(model_names)}

        for base in model_names:
            canon = pick_canonical_vehicle(by_base[base])
            orig_tris = sum(max(0, len(p.vertices) - 2) for p in canon.data.polygons)
            target = 2100 if orig_tris > 8000 else 1900
            ratio = max(0.15, min(1.0, target / max(1, orig_tris)))
            dec_mesh = decimate_mesh_copy(canon.data, ratio)
            try:
                raw_tris = extract_mesh_tris_local(dec_mesh)
            finally:
                bpy.data.meshes.remove(dec_mesh)

            # Center X and Z around 0, shift minY to 0 (canonical local coords are already +X width, +Y up, +Z fwd)
            all_pts = [p for t in raw_tris for p in (t[0], t[1], t[2])]
            min_x = min(p[0] for p in all_pts)
            max_x = max(p[0] for p in all_pts)
            min_y = min(p[1] for p in all_pts)
            min_z = min(p[2] for p in all_pts)
            max_z = max(p[2] for p in all_pts)
            cx = 0.5 * (min_x + max_x)
            cz = 0.5 * (min_z + max_z)

            centered_tris = []
            for p0, p1, p2, uv0, uv1, uv2 in raw_tris:
                centered_tris.append((
                    (p0[0] - cx, p0[1] - min_y, p0[2] - cz),
                    (p1[0] - cx, p1[1] - min_y, p1[2] - cz),
                    (p2[0] - cx, p2[1] - min_y, p2[2] - cz),
                    uv0,
                    uv1,
                    uv2,
                ))

            out_m3d = veh_dir / f"veh_{base}.m3d"
            nv, nt = write_m3d(out_m3d, centered_tris)
            print(f"[bake] Vehicle {model_to_idx[base]:2d} {base:10s} (from {canon.name}): {nv} verts, {nt} tris")

        # Landmark sites for vehicle flags
        police_sites = [
            to_meme(o.matrix_world.translation)
            for o in bpy.data.collections["buildings"].objects
            if o.name.startswith("policestation")
        ]
        hospital_sites = [
            to_meme(o.matrix_world.translation)
            for o in bpy.data.collections["buildings"].objects
            if o.name.startswith("hospital_a")
        ]

        spawns: list[tuple[int, float, float, float, float, int]] = []
        for o in sorted(tcol.objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            base = o.name.split(".")[0]
            midx = model_to_idx[base]

            # World position in MEME coords
            mw = o.matrix_world
            wpts = [to_meme(mw @ v.co) for v in o.data.vertices]
            min_x = min(p.x for p in wpts)
            max_x = max(p.x for p in wpts)
            min_y = min(p.y for p in wpts)
            min_z = min(p.z for p in wpts)
            max_z = max(p.z for p in wpts)
            cx_m = 0.5 * (min_x + max_x)
            cz_m = 0.5 * (min_z + max_z)

            # Local forward: truck.010/012 are X-aligned with cab at -X
            lxs = [v.co.x for v in o.data.vertices]
            lzs = [v.co.z for v in o.data.vertices]
            if (max(lxs) - min(lxs)) > (max(lzs) - min(lzs)) * 1.1:
                fwd_local = Vector((-1.0, 0.0, 0.0))
            else:
                fwd_local = Vector((0.0, 0.0, 1.0))

            fw_b = mw.to_3x3() @ fwd_local
            fx_m = fw_b.x
            fz_m = -fw_b.y
            yaw = math.atan2(fx_m, fz_m)

            near_police = any(math.hypot(cx_m - ps.x, cz_m - ps.z) <= 25.0 for ps in police_sites)
            near_hosp = any(math.hypot(cx_m - hs.x, cz_m - hs.z) <= 25.0 for hs in hospital_sites)

            if near_police or base == "car_g":
                flags = 1  # police
            elif base in ("jeep_f", "jeep_g") and near_hosp:
                flags = 2  # ambulance
            elif base in ("car_d", "car_e", "car_f"):
                flags = 3  # sport/super
            else:
                flags = 0  # civ

            spawns.append((midx, cx_m, min_y, cz_m, yaw, flags))

        print(f"[bake] Extracted {len(spawns)} parked car spawns")
        return spawns

    # 3. Bake static city spatial chunks (chunk_0 terrain/water + 100m x 100m grid cells)
    COLL_RATIOS = {
        "roads": 0.58,
        "buildings": 0.14,
        "parks": 0.022,
        "houses": 0.075,
        "trees": 0.085,
        "shops": 0.095,
        "farm": 0.055,
        "sports": 0.22,
        "street_signs": 0.055,
        "skyscrapers": 0.14,
        "gasstation": 0.40,
        "factory": 0.45,
        "stadium": 0.08,
        "factorystructures": 0.15,
        "parkingareas": 0.85,
        "supermarkets": 0.50,
        "landscape": 1.0,
    }

    def bake_static_chunks() -> tuple[list[tuple[int, float, float, float, float, float, float]], tuple[float, float, float, float]]:
        dec_cache: dict[tuple[str, float], list] = {}
        chunk0_tris: list = []
        grid_tris: dict[tuple[int, int], list] = {}

        world_min_x = float("inf")
        world_max_x = float("-inf")
        world_min_z = float("inf")
        world_max_z = float("-inf")

        total_static_tris = 0

        for col in bpy.data.collections:
            cname = col.name
            if cname == "transport":
                continue
            base_ratio = COLL_RATIOS.get(cname, 0.25)

            for o in col.objects:
                if o.type != "MESH":
                    continue

                is_base_chunk = (
                    cname == "landscape"
                    or o.name.startswith("water_")
                    or (cname == "trees" and o.name.startswith("landscape"))
                )

                orig_tris = sum(max(0, len(p.vertices) - 2) for p in o.data.polygons)
                if orig_tris == 0:
                    continue

                if is_base_chunk:
                    eff_ratio = 1.0
                elif orig_tris <= 40:
                    eff_ratio = 1.0
                else:
                    eff_ratio = base_ratio
                    if o.name.startswith(("bridge_a", "road_c_02")):
                        eff_ratio = max(eff_ratio, 0.65)
                    else:
                        cap = 6000 if cname in ("skyscrapers", "stadium") else 3200
                        if orig_tris * eff_ratio > cap:
                            eff_ratio = max(0.005, cap / orig_tris)

                # Quantize ratio key slightly so identical mesh+ratio shares decimation
                ratio_key = round(eff_ratio, 5)
                cache_key = (o.data.name, ratio_key)
                local_tris = dec_cache.get(cache_key)
                if local_tris is None:
                    dec_mesh = decimate_mesh_copy(o.data, eff_ratio)
                    try:
                        local_tris = extract_mesh_tris_local(dec_mesh)
                    finally:
                        bpy.data.meshes.remove(dec_mesh)
                    dec_cache[cache_key] = local_tris

                mw = o.matrix_world
                flip_winding = mw.to_3x3().determinant() < 0.0

                for lp0, lp1, lp2, uv0, uv1, uv2 in local_tris:
                    wp0 = to_meme(mw @ Vector(lp0))
                    wp1 = to_meme(mw @ Vector(lp1))
                    wp2 = to_meme(mw @ Vector(lp2))

                    for wp in (wp0, wp1, wp2):
                        if wp.x < world_min_x:
                            world_min_x = wp.x
                        if wp.x > world_max_x:
                            world_max_x = wp.x
                        if wp.z < world_min_z:
                            world_min_z = wp.z
                        if wp.z > world_max_z:
                            world_max_z = wp.z

                    p0 = (wp0.x, wp0.y, wp0.z)
                    p1 = (wp1.x, wp1.y, wp1.z)
                    p2 = (wp2.x, wp2.y, wp2.z)
                    if flip_winding:
                        tri = (p0, p2, p1, uv0, uv2, uv1)
                    else:
                        tri = (p0, p1, p2, uv0, uv1, uv2)

                    if is_base_chunk:
                        chunk0_tris.append(tri)
                    else:
                        cx_m = (p0[0] + p1[0] + p2[0]) / 3.0
                        cz_m = (p0[2] + p1[2] + p2[2]) / 3.0
                        cell = (math.floor(cx_m / 100.0), math.floor(cz_m / 100.0))
                        grid_tris.setdefault(cell, []).append(tri)

                    total_static_tris += 1

        # Clean up any temporary meshes left unlinked
        chunks_meta: list[tuple[int, float, float, float, float, float, float]] = []

        # Chunk 0: base terrain/water with full-map AABB so distToAABB == 0 everywhere
        c0_path = chunk_dir / "chunk_0.m3d"
        v0, t0 = write_m3d(c0_path, chunk0_tris)
        chunks_meta.append((
            0,
            0.5 * (world_min_x + world_max_x),
            0.5 * (world_min_z + world_max_z),
            world_min_x,
            world_max_x,
            world_min_z,
            world_max_z,
        ))
        print(f"[bake] chunk_0 (terrain/water): {v0} verts, {t0} tris")

        cid = 1
        for gx, gz in sorted(grid_tris.keys()):
            tris = grid_tris[(gx, gz)]
            if not tris:
                continue
            c_path = chunk_dir / f"chunk_{cid}.m3d"
            nv, nt = write_m3d(c_path, tris)
            c_min_x = min(min(t[0][0], t[1][0], t[2][0]) for t in tris)
            c_max_x = max(max(t[0][0], t[1][0], t[2][0]) for t in tris)
            c_min_z = min(min(t[0][2], t[1][2], t[2][2]) for t in tris)
            c_max_z = max(max(t[0][2], t[1][2], t[2][2]) for t in tris)
            chunks_meta.append((
                cid,
                0.5 * (c_min_x + c_max_x),
                0.5 * (c_min_z + c_max_z),
                c_min_x,
                c_max_x,
                c_min_z,
                c_max_z,
            ))
            cid += 1

        print(f"[bake] Static city total: {len(chunks_meta)} chunks, {total_static_tris} tris")
        return chunks_meta, (world_min_x, world_max_x, world_min_z, world_max_z)

    # 4. Extract road graph, road rects, building AABBs, landmarks, and water rects
    def extract_road_network():
        roads = [
            o
            for o in sorted(bpy.data.collections["roads"].objects, key=lambda x: x.name)
            if o.type == "MESH"
            and not o.name.startswith("water_")
            and o.name not in ("road_c_04.005", "road_c_04.006")
        ]

        tiles = []
        for idx, o in enumerate(roads):
            me = o.data
            uv_layer = me.uv_layers.get("UVMap") or me.uv_layers.active
            uv_data = uv_layer.data
            m3 = o.matrix_world.to_3x3()
            pts = [to_meme(o.matrix_world @ v.co) for v in me.vertices]

            asph_verts = set()
            asph_ys = []
            for p in me.polygons:
                n = to_meme((m3 @ p.normal).normalized())
                if n.y <= 0.5:
                    continue
                us = [uv_data[li].uv.x for li in p.loop_indices]
                vs = [uv_data[li].uv.y for li in p.loop_indices]
                if sum(us) / len(us) < 0.25 and sum(vs) / len(vs) < 0.25:
                    for vi in p.vertices:
                        asph_verts.add(vi)
                        asph_ys.append(pts[vi].y)

            apts = [pts[vi] for vi in asph_verts]
            amin_x = min(p.x for p in apts)
            amax_x = max(p.x for p in apts)
            amin_z = min(p.z for p in apts)
            amax_z = max(p.z for p in apts)

            side_pts = {"-X": [], "+X": [], "-Z": [], "+Z": []}
            for pt in apts:
                if abs(pt.x - amin_x) < 0.15:
                    side_pts["-X"].append(pt)
                if abs(pt.x - amax_x) < 0.15:
                    side_pts["+X"].append(pt)
                if abs(pt.z - amin_z) < 0.15:
                    side_pts["-Z"].append(pt)
                if abs(pt.z - amax_z) < 0.15:
                    side_pts["+Z"].append(pt)

            ports = {}
            for side, arr in side_pts.items():
                if len(arr) < 2:
                    continue
                if side in ("-X", "+X"):
                    smin = min(a.z for a in arr)
                    smax = max(a.z for a in arr)
                    coord = amin_x if side == "-X" else amax_x
                else:
                    smin = min(a.x for a in arr)
                    smax = max(a.x for a in arr)
                    coord = amin_z if side == "-Z" else amax_z
                span = smax - smin
                if span >= 1.0:
                    avg_y = sum(a.y for a in arr) / len(arr)
                    ports[side] = (coord, smin, smax, avg_y, span)

            deck_y = sum(asph_ys) / len(asph_ys) if asph_ys else 0.11

            all_xs = [p.x for p in pts]
            all_zs = [p.z for p in pts]
            min_x, max_x = min(all_xs), max(all_xs)
            min_z, max_z = min(all_zs), max(all_zs)

            tiles.append({
                "idx": idx,
                "name": o.name,
                "cx": 0.5 * (min_x + max_x),
                "cy": deck_y,
                "cz": 0.5 * (min_z + max_z),
                "minx": min_x,
                "maxx": max_x,
                "minz": min_z,
                "maxz": max_z,
                "half_width": 3.9,
                "ports": ports,
            })

        opp = {"-X": "+X", "+X": "-X", "-Z": "+Z", "+Z": "-Z"}
        edge_set: set[tuple[int, int]] = set()
        connected_spans: list[list[float]] = [[] for _ in range(len(tiles))]
        for i in range(len(tiles)):
            ti = tiles[i]
            for si, pi in ti["ports"].items():
                sj = opp[si]
                for j in range(i + 1, len(tiles)):
                    tj = tiles[j]
                    pj = tj["ports"].get(sj)
                    if pj is None:
                        continue
                    gap = abs(pi[0] - pj[0])
                    ov = min(pi[2], pj[2]) - max(pi[1], pj[1])
                    dy = abs(pi[3] - pj[3])
                    if gap <= 1.2 and ov >= 2.0 and dy <= 1.0:
                        edge_set.add((i, j))
                        connected_spans[i].append(pi[4])
                        connected_spans[j].append(pj[4])

        # Add the 3 dual-carriageway elevated highway median crossovers
        name_to_idx = {t["name"]: t["idx"] for t in tiles}
        for a_name, b_name in (
            ("road_c_01.002", "road_c_01.003"),
            ("road_c_03.019", "road_c_03.020"),
            ("road_c_03.012", "road_c_03.025"),
        ):
            ia = name_to_idx[a_name]
            ib = name_to_idx[b_name]
            edge_set.add((min(ia, ib), max(ia, ib)))

        for i, t in enumerate(tiles):
            spans = connected_spans[i] or [p[4] for p in t["ports"].values()]
            t["half_width"] = 8.4 if (spans and max(spans) > 12.0) else 3.9

        adj: list[list[int]] = [[] for _ in range(len(tiles))]
        for a, b in edge_set:
            adj[a].append(b)
            adj[b].append(a)

        # Verify single connected component
        seen = {0}
        q = deque([0])
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        if len(seen) != len(tiles):
            raise RuntimeError(f"Road graph not connected: {len(seen)}/{len(tiles)}")

        road_nodes = []
        road_rects = []
        for t in tiles:
            deg = len(adj[t["idx"]])
            flags = 0
            if deg >= 3:
                flags |= 1
            if t["name"].startswith(("road_c_01", "road_c_02", "road_c_03", "road_c_04", "bridge_a")):
                flags |= 2
            if t["half_width"] >= 7.5:
                flags |= 4
            road_nodes.append((t["cx"], t["cy"], t["cz"], flags))
            road_rects.append((t["minx"], t["minz"], t["maxx"], t["maxz"], t["cy"], t["half_width"]))

        road_edges = []
        for a, b in sorted(edge_set):
            ta, tb = tiles[a], tiles[b]
            length = math.sqrt((tb["cx"] - ta["cx"]) ** 2 + (tb["cy"] - ta["cy"]) ** 2 + (tb["cz"] - ta["cz"]) ** 2)
            hw = min(ta["half_width"], tb["half_width"])
            road_edges.append((a, b, length, hw))

        print(f"[bake] Road graph: {len(road_nodes)} nodes, {len(road_edges)} edges, 1 component")
        return road_nodes, road_edges, road_rects

    def aabb_from_pts(pts: list[Vector]) -> tuple[float, float, float, float, float, float]:
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        zs = [p.z for p in pts]
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))

    def extract_factory_wall_slabs(wall_obj) -> list[tuple[float, float, float, float, float, float, int]]:
        """Splits factory/wall perimeter fence into 5 slabs preserving South gate opening."""
        pts = [to_meme(wall_obj.matrix_world @ v.co) for v in wall_obj.data.vertices]
        min_x, min_y, min_z, max_x, max_y, max_z = aabb_from_pts(pts)

        # Estimate wall thickness from X/Z clusters near west and north faces
        west_xs = sorted({round(p.x, 2) for p in pts if p.x < min_x + 2.0})
        east_xs = sorted({round(p.x, 2) for p in pts if p.x > max_x - 2.0})
        north_zs = sorted({round(p.z, 2) for p in pts if p.z < min_z + 2.0})
        south_zs = sorted({round(p.z, 2) for p in pts if p.z > max_z - 2.0})

        w_max_x = max(west_xs) if len(west_xs) >= 2 else min_x + 0.41
        e_min_x = min(east_xs) if len(east_xs) >= 2 else max_x - 0.41
        n_max_z = max(north_zs) if len(north_zs) >= 2 else min_z + 0.41
        s_min_z = min(south_zs) if len(south_zs) >= 2 else max_z - 0.40

        # South gate gap from interior X vertices on south face
        south_mid_xs = sorted({p.x for p in pts if p.z > max_z - 1.0 and min_x + 2.0 < p.x < max_x - 2.0})
        if len(south_mid_xs) >= 2:
            gate_min_x = min(south_mid_xs)
            gate_max_x = max(south_mid_xs)
        else:
            gate_min_x, gate_max_x = 385.02, 409.17

        return [
            (e_min_x, min_y, min_z, max_x, max_y, max_z, 4),      # East wall
            (min_x, min_y, min_z, w_max_x, max_y, max_z, 4),      # West wall
            (min_x, min_y, min_z, max_x, max_y, n_max_z, 4),      # North wall
            (min_x, min_y, s_min_z, gate_min_x, max_y, max_z, 4), # South-West wall
            (gate_max_x, min_y, s_min_z, max_x, max_y, max_z, 4), # South-East wall
        ]

    def extract_solid_face_components(
        o,
        min_face_max_y: float = 0.45,
        max_comp_min_y: float = 3.0,
        min_span: float = 1.0,
        merge_pad: float = 0.35,
        min_comp_max_y: float = 0.0,
    ) -> list[tuple[float, float, float, float, float, float]]:
        """Extracts ground-anchored solid wall components from a mesh by excluding flat
        ground aprons (polygons with maxY < min_face_max_y), filtering overhangs/bollards,
        merging touching XZ boxes, and propagating directly-above upper-story heights."""
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        wco = [to_meme(o.matrix_world @ v.co) for v in bm.verts]
        valid_faces = {
            f.index for f in bm.faces
            if max(wco[v.index].y for v in f.verts) >= min_face_max_y
        }
        vert_to_faces: dict[int, list[int]] = {}
        for fi in valid_faces:
            for v in bm.faces[fi].verts:
                vert_to_faces.setdefault(v.index, []).append(fi)
        seen: set[int] = set()
        low_boxes: list[tuple[float, float, float, float, float, float]] = []
        hi_boxes: list[tuple[float, float, float, float, float, float]] = []
        for fi in sorted(valid_faces):
            if fi in seen:
                continue
            stack = [fi]
            seen.add(fi)
            pts: list[Vector] = []
            while stack:
                u = stack.pop()
                for v in bm.faces[u].verts:
                    pts.append(wco[v.index])
                    for nf in vert_to_faces.get(v.index, ()):
                        if nf not in seen:
                            seen.add(nf)
                            stack.append(nf)
            bx = aabb_from_pts(pts)
            dx, dy, dz = bx[3] - bx[0], bx[4] - bx[1], bx[5] - bx[2]
            if bx[1] >= max_comp_min_y:
                hi_boxes.append(bx)
                continue
            if dy < 0.45 or bx[4] < min_comp_max_y:
                continue
            if max(dx, dz) < min_span:
                continue
            low_boxes.append(bx)
        bm.free()

        merged = list(low_boxes)
        changed = True
        while changed:
            changed = False
            out: list[tuple[float, float, float, float, float, float]] = []
            used = [False] * len(merged)
            for i in range(len(merged)):
                if used[i]:
                    continue
                cur = list(merged[i])
                used[i] = True
                again = True
                while again:
                    again = False
                    for j in range(len(merged)):
                        if used[j]:
                            continue
                        b = merged[j]
                        if (
                            cur[0] - merge_pad <= b[3]
                            and b[0] - merge_pad <= cur[3]
                            and cur[2] - merge_pad <= b[5]
                            and b[2] - merge_pad <= cur[5]
                        ):
                            cur = [
                                min(cur[0], b[0]),
                                min(cur[1], b[1]),
                                min(cur[2], b[2]),
                                max(cur[3], b[3]),
                                max(cur[4], b[4]),
                                max(cur[5], b[5]),
                            ]
                            used[j] = True
                            again = True
                            changed = True
                out.append((cur[0], cur[1], cur[2], cur[3], cur[4], cur[5]))
            merged = out

        final: list[tuple[float, float, float, float, float, float]] = []
        for cur in merged:
            max_y = cur[4]
            for hb in hi_boxes:
                hcx = 0.5 * (hb[0] + hb[3])
                hcz = 0.5 * (hb[2] + hb[5])
                if cur[0] <= hcx <= cur[3] and cur[2] <= hcz <= cur[5]:
                    max_y = max(max_y, hb[4])
            final.append((cur[0], cur[1], cur[2], cur[3], max_y, cur[5]))
        return final

    def extract_buildings() -> list[tuple[float, float, float, float, float, float, int]]:
        civic_prefixes = ("bank", "policestation", "hospital_a", "businesscenter", "government_a", "school_a", "postoffice")
        aabbs: list[tuple[float, float, float, float, float, float, int]] = []

        # houses (skip flat lawns dy < 0.5)
        for o in sorted(bpy.data.collections["houses"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            bx = aabb_from_pts([to_meme(o.matrix_world @ v.co) for v in o.data.vertices])
            if bx[4] - bx[1] < 0.5:
                continue
            aabbs.append((*bx, 0))

        # buildings (exclude ground parking aprons y < 0.45 and split disconnected wings/posts)
        for o in sorted(bpy.data.collections["buildings"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            if o.name.startswith(civic_prefixes):
                kind = 3
            elif o.name.startswith("highlivingbuilding_"):
                kind = 1
            else:
                kind = 2
            for bx in extract_solid_face_components(o):
                aabbs.append((*bx, kind))

        # skyscrapers (exclude ground aprons & separate plaza planters/booths from tower)
        for o in sorted(bpy.data.collections["skyscrapers"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            for bx in extract_solid_face_components(o):
                aabbs.append((*bx, 1))

        # stadium (separate stadium bowl from outer parking booths/planters)
        for o in sorted(bpy.data.collections["stadium"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            for bx in extract_solid_face_components(o):
                aabbs.append((*bx, 5))

        # shops
        for o in sorted(bpy.data.collections["shops"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            bx = aabb_from_pts([to_meme(o.matrix_world @ v.co) for v in o.data.vertices])
            aabbs.append((*bx, 2))

        # supermarkets (use y >= 0.35 to exclude ground apron overhang)
        for o in sorted(bpy.data.collections["supermarkets"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            pts = [to_meme(o.matrix_world @ v.co) for v in o.data.vertices]
            hi = [p for p in pts if p.y >= 0.35] or pts
            bx = aabb_from_pts(hi)
            aabbs.append((*bx, 2))

        # gasstation (ground-level connected components y >= 0.30, minY < 3.0, dx >= 1.0 or dz >= 1.0)
        for o in sorted(bpy.data.collections["gasstation"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bm.verts.ensure_lookup_table()
            wco = [to_meme(o.matrix_world @ v.co) for v in bm.verts]
            valid = {i for i, p in enumerate(wco) if p.y >= 0.30}
            seen: set[int] = set()
            for i in sorted(valid):
                if i in seen:
                    continue
                stack = [i]
                seen.add(i)
                comp = []
                while stack:
                    u = stack.pop()
                    comp.append(wco[u])
                    for e in bm.verts[u].link_edges:
                        v = e.other_vert(bm.verts[u]).index
                        if v in valid and v not in seen:
                            seen.add(v)
                            stack.append(v)
                bx = aabb_from_pts(comp)
                if bx[1] < 3.0 and (bx[3] - bx[0] >= 1.0 or bx[5] - bx[2] >= 1.0):
                    aabbs.append((*bx, 2))
            bm.free()

        # factory (skip flat pads dy < 0.5, split wall into 5 slabs)
        for o in sorted(bpy.data.collections["factory"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            if o.name == "wall":
                aabbs.extend(extract_factory_wall_slabs(o))
                continue
            bx = aabb_from_pts([to_meme(o.matrix_world @ v.co) for v in o.data.vertices])
            if bx[4] - bx[1] < 0.5:
                continue
            aabbs.append((*bx, 5))

        # factorystructures
        for o in sorted(bpy.data.collections["factorystructures"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            bx = aabb_from_pts([to_meme(o.matrix_world @ v.co) for v in o.data.vertices])
            aabbs.append((*bx, 4))

        # parks (omit open lawn/ground pads; emit only real solid structures/gazebos/fences)
        for o in sorted(bpy.data.collections["parks"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            for bx in extract_solid_face_components(o, min_comp_max_y=1.0):
                aabbs.append((*bx, 4))

        # farm structures
        for o in sorted(bpy.data.collections["farm"].objects, key=lambda x: x.name):
            if o.type != "MESH":
                continue
            if not o.name.startswith(("farmbuilding_", "house_15", "farmstractures_")):
                continue
            bx = aabb_from_pts([to_meme(o.matrix_world @ v.co) for v in o.data.vertices])
            aabbs.append((*bx, 0))

        print(f"[bake] Extracted {len(aabbs)} building AABBs")
        return aabbs

    def obj_center_xz(obj_name: str) -> tuple[float, float]:
        o = bpy.data.objects[obj_name]
        pts = [to_meme(o.matrix_world @ v.co) for v in o.data.vertices]
        cx = 0.5 * (min(p.x for p in pts) + max(p.x for p in pts))
        cz = 0.5 * (min(p.z for p in pts) + max(p.z for p in pts))
        return cx, cz

    def extract_landmarks(
        road_rects: list[tuple[float, float, float, float, float, float]],
        bldg_aabbs: list[tuple[float, float, float, float, float, float, int]],
    ) -> list[tuple[int, float, float, float, float]]:
        def pt_in_bldg(x: float, z: float, pad: float = 0.0) -> bool:
            return any(
                b[0] - pad <= x <= b[3] + pad and b[2] - pad <= z <= b[5] + pad
                for b in bldg_aabbs
            )

        def road_front_point(obj_name: str, clearance: float, min_wall_dist: float = 2.0) -> tuple[float, float]:
            o = bpy.data.objects[obj_name]
            solid_boxes = extract_solid_face_components(o)
            if not solid_boxes:
                pts = [to_meme(o.matrix_world @ v.co) for v in o.data.vertices]
                solid_boxes = [aabb_from_pts(pts)]
            main_bx = max(solid_boxes, key=lambda b: (b[3] - b[0]) * (b[5] - b[2]))
            ocx = 0.5 * (main_bx[0] + main_bx[3])
            ocz = 0.5 * (main_bx[2] + main_bx[5])

            best_d = float("inf")
            best_pt = (ocx, ocz)
            for r in road_rects:
                if r[4] > 1.0:
                    continue
                px = max(r[0], min(ocx, r[2]))
                pz = max(r[1], min(ocz, r[3]))
                d = math.hypot(px - ocx, pz - ocz)
                if d < best_d:
                    best_d = d
                    best_pt = (px, pz)

            ex = max(main_bx[0], min(best_pt[0], main_bx[3]))
            ez = max(main_bx[2], min(best_pt[1], main_bx[5]))
            dx = best_pt[0] - ex
            dz = best_pt[1] - ez
            dist = math.hypot(dx, dz)
            if dist > 1e-4:
                step = min(dist, max(clearance, min_wall_dist))
                lx = ex + (dx / dist) * step
                lz = ez + (dz / dist) * step
                # Ensure strictly outside all bldg_aabbs along the road-facing ray
                while pt_in_bldg(lx, lz, pad=0.05) and step < dist - 1e-3:
                    step = min(dist, step + 0.5)
                    lx = ex + (dx / dist) * step
                    lz = ez + (dz / dist) * step
            else:
                lx, lz = best_pt
            return lx, lz

        landmarks: list[tuple[int, float, float, float, float]] = []

        # 0 = safehouse (parking_area_d open bay directly off road_a_02.148)
        sh_x, sh_z = obj_center_xz("parking_area_d")
        landmarks.append((0, sh_x, 0.10, sh_z, 7.0))

        # 1 = bank (road-front entrance outside solid wall)
        bx, bz = road_front_point("bank", 2.5)
        landmarks.append((1, bx, 0.10, bz, 9.0))

        # 2 = policestation (x3, road-front entrance outside solid wall)
        for name in ("policestation.002", "policestation", "policestation.001"):
            px, pz = road_front_point(name, 2.0)
            landmarks.append((2, px, 0.10, pz, 9.0))

        # 3 = hospital (x2, ambulance entrance bay outside solid wall)
        for name in ("hospital_a", "hospital_a.001"):
            hx, hz = road_front_point(name, 4.0)
            landmarks.append((3, hx, 0.10, hz, 14.0))

        # 4 = businesscenter (x3, road-front entrance outside solid wall)
        for name in ("businesscenter", "businesscenter.001", "businesscenter.002"):
            cx, cz = road_front_point(name, 2.0)
            landmarks.append((4, cx, 0.10, cz, 9.0))

        # 5 = stadium (open south entrance plaza between stadium steps and ticket booths)
        st_obj = bpy.data.objects["nationalstadium"]
        st_full = aabb_from_pts([to_meme(st_obj.matrix_world @ v.co) for v in st_obj.data.vertices])
        st_comps = extract_solid_face_components(st_obj)
        st_main = max(st_comps, key=lambda b: (b[3] - b[0]) * (b[5] - b[2]))
        if st_full[5] - st_main[5] > 15.0:
            sx = 0.5 * (st_main[0] + st_main[3])
            sz = 0.5 * (st_main[5] + st_full[5])
        else:
            sx, sz = road_front_point("nationalstadium", 8.0)
        landmarks.append((5, sx, 0.10, sz, 36.0))

        # 6 = gasstation (x3, open forecourt outside pump islands)
        for name in ("gasstation_a", "gasstation_a.001", "gasstation_b.002"):
            gx, gz = obj_center_xz(name)
            if pt_in_bldg(gx, gz, pad=0.5):
                best = min(
                    (r for r in road_rects if r[4] <= 1.0),
                    key=lambda r: math.hypot(max(r[0], min(gx, r[2])) - gx, max(r[1], min(gz, r[3])) - gz),
                )
                rx = max(best[0], min(gx, best[2]))
                rz = max(best[1], min(gz, best[3]))
                dx, dz = gx - rx, gz - rz
                d = math.hypot(dx, dz)
                if d > 1e-4:
                    gx, gz = rx + (dx / d) * 2.5, rz + (dz / d) * 2.5
                else:
                    gx, gz = rx, rz
            landmarks.append((6, gx, 0.10, gz, 12.0))

        # 7 = park (x3 park_a open park interior)
        for name in ("park_a.002", "park_a.004", "park_a.001"):
            kx, kz = obj_center_xz(name)
            landmarks.append((7, kx, 0.10, kz, 14.0))

        # 8 = spray (covered parking_area_c bays)
        for name in ("parking_area_c", "parking_area_c.001"):
            rx, rz = obj_center_xz(name)
            landmarks.append((8, rx, 0.10, rz, 7.5))

        # 9 = ammu (road-front bays next to sport.001 and boutique.002)
        ax1, az1 = obj_center_xz("sport.001")
        ax2, az2 = road_front_point("boutique.002", 2.5)
        landmarks.append((9, ax1 + 3.86, 0.10, az1, 6.0))
        landmarks.append((9, ax2, 0.10, az2, 6.0))

        # Verify all landmarks are strictly outside solid building AABBs with >=50% accessible trigger circle
        for li, (kind, lx, ly, lz, rad) in enumerate(landmarks):
            if pt_in_bldg(lx, lz):
                raise RuntimeError(f"Landmark #{li} (kind={kind}) center ({lx:.2f},{lz:.2f}) inside bldgAABB")
            ring_out = sum(
                1 for k in range(16)
                if not pt_in_bldg(lx + rad * math.cos(2.0 * math.pi * k / 16.0), lz + rad * math.sin(2.0 * math.pi * k / 16.0))
            )
            if ring_out < 8:
                raise RuntimeError(f"Landmark #{li} (kind={kind}) only {ring_out}/16 ring points outside bldgAABBs")

        print(f"[bake] Extracted {len(landmarks)} landmarks (kinds 0..9)")
        return landmarks

    def extract_water_rects() -> list[tuple[float, float, float, float, float]]:
        """Decomposes the city's river, bays, and canals at waterY = -1.00 into exact non-overlapping rects."""
        # Derive exact coastline & canal bounds directly from water_a/water_b polygons at y ~ -1.0
        water_objs = [o for o in bpy.data.collections["roads"].objects if o.name.startswith("water_")]
        w_min_x = min(min((o.matrix_world @ v.co).x for v in o.data.vertices) for o in water_objs)
        w_max_x = max(max((o.matrix_world @ v.co).x for v in o.data.vertices) for o in water_objs)
        w5 = bpy.data.objects["water_a.005"]
        w5_pts = [to_meme(w5.matrix_world @ v.co) for v in w5.data.vertices]
        bay_min_z = min(p.z for p in w5_pts)

        # River (water_a.001 surface vertices at y ~ -1.0)
        w1 = bpy.data.objects["water_a.001"]
        w1_pts = [
            to_meme(w1.matrix_world @ v.co)
            for v in w1.data.vertices
            if abs(to_meme(w1.matrix_world @ v.co).y - (-1.0)) < 0.1
        ]
        riv_min_x = min(p.x for p in w1_pts)
        riv_max_x = max(p.x for p in w1_pts)
        riv_max_z = max(p.z for p in w1_pts)

        # West vs East bay southern edges from water_a.005 surface quads (y ~ -1.0)
        west_bay_z = max(
            to_meme(w5.matrix_world @ w5.data.vertices[vi].co).z
            for p in w5.data.polygons
            if all(abs(to_meme(w5.matrix_world @ w5.data.vertices[vi].co).y - (-1.0)) < 0.1 for vi in p.vertices)
            for vi in p.vertices
            if to_meme(w5.matrix_world @ w5.data.vertices[vi].co).x < -200.0
        )
        east_bay_z = max(
            to_meme(w5.matrix_world @ w5.data.vertices[vi].co).z
            for p in w5.data.polygons
            if all(abs(to_meme(w5.matrix_world @ w5.data.vertices[vi].co).y - (-1.0)) < 0.1 for vi in p.vertices)
            for vi in p.vertices
            if to_meme(w5.matrix_world @ w5.data.vertices[vi].co).x > 400.0
        )

        # Horizontal east canal (water_a.002/003/004/006 + water_b.001)
        h_objs = [bpy.data.objects[n] for n in ("water_a.002", "water_a.003", "water_a.004", "water_a.006", "water_b.001")]
        h_pts = [
            to_meme(o.matrix_world @ v.co)
            for o in h_objs
            for v in o.data.vertices
            if abs(to_meme(o.matrix_world @ v.co).y - (-1.0)) < 0.1
        ]
        # Vertical east canal (water_a.007/008 straight channel; water_b.001 turns west below z=-4.64)
        v_objs = [bpy.data.objects[n] for n in ("water_a.007", "water_a.008")]
        v_pts = [
            to_meme(o.matrix_world @ v.co)
            for o in v_objs
            for v in o.data.vertices
            if abs(to_meme(o.matrix_world @ v.co).y - (-1.0)) < 0.1
        ]

        h_min_x = min(p.x for p in h_pts)
        h_max_x = max(p.x for p in v_pts)
        # water_b.001's north arm extends above z=-4.64 into the vertical channel; clamp h_min_z to water_a.002/003/004/006
        h_straight_pts = [
            to_meme(bpy.data.objects[n].matrix_world @ v.co)
            for n in ("water_a.002", "water_a.003", "water_a.004", "water_a.006")
            for v in bpy.data.objects[n].data.vertices
            if abs(to_meme(bpy.data.objects[n].matrix_world @ v.co).y - (-1.0)) < 0.1
        ]
        h_min_z = min(p.z for p in h_straight_pts)
        h_max_z = max(p.z for p in h_pts)

        v_min_x = min(p.x for p in v_pts)
        v_max_x = max(p.x for p in v_pts)

        # Split Horizontal East Canal around dry ground-level canal bridges (road_c_04.002/003/004)
        bridge_spans: list[tuple[float, float]] = []
        for o in bpy.data.collections["roads"].objects:
            if o.type != "MESH":
                continue
            if not o.name.startswith("road_c_04.") or o.name in ("road_c_04.005", "road_c_04.006"):
                continue
            bpts = [to_meme(o.matrix_world @ v.co) for v in o.data.vertices]
            bmin_x = min(p.x for p in bpts)
            bmax_x = max(p.x for p in bpts)
            bmin_z = min(p.z for p in bpts)
            bmax_z = max(p.z for p in bpts)
            if min(bmax_x, h_max_x) - max(bmin_x, h_min_x) > 0.5 and min(bmax_z, h_max_z) - max(bmin_z, h_min_z) > 0.5:
                bridge_spans.append((bmin_x, bmax_x))
        bridge_spans.sort()

        water_y = -1.00
        rects = [
            (w_min_x, bay_min_z, riv_min_x, west_bay_z, water_y),  # West Northern Bay
            (riv_min_x, bay_min_z, w_max_x, east_bay_z, water_y),  # East Northern Bay
            (riv_min_x, east_bay_z, riv_max_x, riv_max_z, water_y),  # Central N-S River
        ]
        cur_x = h_min_x
        for bx0, bx1 in bridge_spans:
            if bx0 > cur_x + 0.5:
                rects.append((cur_x, h_min_z, min(bx0, h_max_x), h_max_z, water_y))
            cur_x = max(cur_x, bx1)
        if h_max_x > cur_x + 0.5:
            rects.append((cur_x, h_min_z, h_max_x, h_max_z, water_y))
        rects.append((v_min_x, east_bay_z, v_max_x, h_min_z, water_y))  # East Canal Vertical
        print(f"[bake] Extracted {len(rects)} water rects at y={water_y}")
        return rects

    bake_texture()
    parked_cars = bake_vehicles_and_spawns()
    chunks_meta, world_bounds = bake_static_chunks()
    road_nodes, road_edges, road_rects = extract_road_network()
    bldg_aabbs = extract_buildings()
    landmarks = extract_landmarks(road_rects, bldg_aabbs)
    water_rects = extract_water_rects()

    # 5. Write city_world.bin ("MCW1")
    world_bin_path = out_dir / "city_world.bin"
    with open(world_bin_path, "wb") as f:
        f.write(b"MCW1")
        f.write(struct.pack(
            "<ffffIIIIIIII",
            world_bounds[0],
            world_bounds[1],
            world_bounds[2],
            world_bounds[3],
            len(chunks_meta),
            len(road_nodes),
            len(road_edges),
            len(road_rects),
            len(bldg_aabbs),
            len(landmarks),
            len(parked_cars),
            len(water_rects),
        ))
        for c in chunks_meta:
            f.write(struct.pack("<Iffffff", *c))
        for rn in road_nodes:
            f.write(struct.pack("<fffI", *rn))
        for re_ in road_edges:
            f.write(struct.pack("<IIff", *re_))
        for rr in road_rects:
            f.write(struct.pack("<ffffff", *rr))
        for bb in bldg_aabbs:
            f.write(struct.pack("<ffffffI", *bb))
        for lm in landmarks:
            f.write(struct.pack("<Iffff", *lm))
        for pc in parked_cars:
            f.write(struct.pack("<IffffI", *pc))
        for wr in water_rects:
            f.write(struct.pack("<fffff", *wr))

    print(f"[bake] Wrote {world_bin_path} ({world_bin_path.stat().st_size} bytes)")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bake LowPoly City Blender assets into MEME City binary pack")
    parser.add_argument("--inside-blender", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--blend-rar", default=str(DEFAULT_BLEND_RAR))
    parser.add_argument("--tex-rar", default=str(DEFAULT_TEX_RAR))
    parser.add_argument("--tex-path", default="")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--blender", default=str(DEFAULT_BLENDER))
    return parser.parse_args(argv)


def main() -> int:
    if "--" in sys.argv:
        idx = sys.argv.index("--")
        argv = sys.argv[idx + 1:]
    else:
        argv = sys.argv[1:]
    args = parse_args(argv)
    if args.inside_blender:
        return run_inside_blender(args)
    return run_outer(args)


if __name__ == "__main__":
    raise SystemExit(main())
