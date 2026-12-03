#!/usr/bin/env python3
"""
Shared Opaque-Box E2E Test Helpers for MEME City Overhaul
=========================================================
Zero internal coupling to `apps/memecity/src/` private helpers or C++ internals.
Wraps `tests/memecraft_e2e/harness.py` primitives and adds:
  - Feature catalog F1..F12 & Milestone order M1..M4
  - Strict binary parsers/builders for `MTEX`, `M3D1`, and `MCW1` (`city_world.bin`)
  - Independent Python BFS & A* road-graph navigation oracle
  - Isolated `tempfile.TemporaryDirectory()` `.meme` / asset project builders
  - macOS Metal capture (`MEME_CAPTURE_FRAME` / `MEME_CAPTURE_EXIT=1`) & live GUI checks
  - Chrome WebGL2 CDP wrapper & 8-target `dist/memecity` package asset verifiers
"""

from __future__ import annotations

import gzip
import heapq
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any, Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MEMECRAFT_E2E_DIR = PROJECT_ROOT / "tests" / "memecraft_e2e"
if str(MEMECRAFT_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(MEMECRAFT_E2E_DIR))

import harness  # noqa: E402
from harness import (  # noqa: E402
    CmdResult,
    TestCase,
    TestSuite,
    assert_dual_parity,
    audit_forbidden_words,
    get_chrome_bin,
    get_llvm_tool,
    get_meme_bin,
    get_node_bin,
    make_env,
    package_app,
    parse_ar_members,
    parse_cpio_newc,
    run_aot,
    run_chrome_cdp_script,
    run_cmd,
    run_eval,
    run_interp,
    run_negative_meme,
    run_parse_only,
    set_meme_bin,
    verify_apk_package,
    verify_deb_package,
    verify_ipa_package,
    verify_ipk_package,
    verify_mac_package,
    verify_rpm_package,
    verify_web_package,
    verify_win_package,
)

# ---------------------------------------------------------------------------
# Paths, Features, Milestones & Runtime Option Flags
# ---------------------------------------------------------------------------

MEMECITY_DIR = PROJECT_ROOT / "apps" / "memecity"
MEMECITY_SRC_DIR = MEMECITY_DIR / "src"
MEMECITY_ASSETS_DIR = MEMECITY_DIR / "assets"
MEMECITY_TOOLS_DIR = MEMECITY_DIR / "tools"
TESTS_MEMECITY_E2E_DIR = PROJECT_ROOT / "tests" / "memecity_e2e"
DEFAULT_DIST_DIR = PROJECT_ROOT / "dist" / "memecity"
DOWNLOADS_DIR = Path.home() / "Downloads"

ALL_FEATURES: tuple[str, ...] = tuple(f"F{i}" for i in range(1, 13))
FEATURE_DESCRIPTIONS: dict[str, str] = {
    "F1": "Engine gfxDrawMesh(..., rotX?, rotZ?) + VM/AOT/5-host parity",
    "F2": "Packager 'assets' bundling across all 8 targets",
    "F3": "Unified native.assets + gfxLoadM3d/gfxLoadMtex binary loading (< 0.5s)",
    "F4": "Baked City Geometry, color_1024x1024.mtex, & chunks/chunk_*.m3d",
    "F5": "Driveable Vehicle Meshes (20 veh_*.m3d) & Parked Spawns",
    "F6": "city_world.bin (MCW1): Road Graph, AABBs, Landmarks, Water",
    "F7": "Fast Arcade Speeds, Physics, Drift, Nitro +35%, & rotX/rotZ Motion",
    "F8": "Interactive Street-Graph A* GPS Minimap & Full Map (M/Tab)",
    "F9": "Killed NPC & Cop Persistence (>=60s/>=250m, <=32), rotX=1.57 Ragdoll, Ambulance",
    "F10": "Real-Landmark Indian Meme Missions (6 Story + 4 Repeatable Side Missions)",
    "F11": "Repo Invariants (forbidden words=0, --parse-only >=12 modules, Value/Gfx3dVertex)",
    "F12": "Live Platform Targets (Headless VM/AOT, macOS Metal, Chrome CDP, 8 targets)",
}

MILESTONE_ORDER: dict[str, int] = {"M1": 1, "M2": 2, "M3": 3, "M4": 4}

EXPECTED_VEHICLE_MODELS: tuple[str, ...] = (
    "car_a", "car_b", "car_c", "car_d", "car_e",
    "car_f", "car_g", "car_h", "car_i", "car_j",
    "jeep_a", "jeep_b", "jeep_c", "jeep_d", "jeep_e", "jeep_f", "jeep_g",
    "truck", "tractor_a", "tractor_b",
)

LANDMARK_KINDS: dict[int, str] = {
    0: "safehouse",
    1: "bank",
    2: "policestation",
    3: "hospital",
    4: "businesscenter",
    5: "stadium",
    6: "gasstation",
    7: "park",
    8: "spray",
    9: "ammu",
}

_ACTIVE_DIST_DIR: Path = DEFAULT_DIST_DIR
LIVE_MAC_ENABLED: bool = True
WEB_CDP_ENABLED: bool = True
ALL_TARGETS_ENABLED: bool = True
INCLUDE_REPO_SUITES: bool = False


class SkippedTest(Exception):
    """Raised only when user explicitly passes --skip-live-mac / --skip-web-cdp / --skip-all-targets."""


def set_dist_dir(path: Path | str) -> None:
    global _ACTIVE_DIST_DIR
    _ACTIVE_DIST_DIR = Path(path).resolve()


def get_dist_dir() -> Path:
    return _ACTIVE_DIST_DIR


def milestone_rank(milestone: str) -> int:
    parts = [p.strip().upper() for p in re.split(r"[,/]", milestone) if p.strip()]
    if not parts:
        return 1
    return max(MILESTONE_ORDER.get(p, 99) for p in parts)


def require_live_mac(label: str) -> None:
    if not LIVE_MAC_ENABLED:
        raise SkippedTest(f"{label} skipped via --skip-live-mac")


def require_web_cdp(label: str) -> None:
    if not WEB_CDP_ENABLED:
        raise SkippedTest(f"{label} skipped via --skip-web-cdp")


def require_all_targets(label: str) -> None:
    if not ALL_TARGETS_ENABLED:
        raise SkippedTest(f"{label} skipped via --skip-all-targets")


# ---------------------------------------------------------------------------
# Binary Format Builders & Parsers (MTEX, M3D1, MCW1)
# ---------------------------------------------------------------------------

def build_mtex_bytes(
    width: int,
    height: int,
    nearest: bool = True,
    rgba_bytes: Optional[bytes] = None,
) -> bytes:
    flags = 1 if nearest else 0
    if rgba_bytes is None:
        buf = bytearray(width * height * 4)
        for y in range(height):
            for x in range(width):
                off = (y * width + x) * 4
                buf[off] = (x * 47 + y * 13) & 255
                buf[off + 1] = (y * 53 + 64) & 255
                buf[off + 2] = ((x ^ y) * 31 + 100) & 255
                buf[off + 3] = 255
        rgba_bytes = bytes(buf)
    if len(rgba_bytes) != width * height * 4:
        raise ValueError("rgba_bytes length mismatch")
    return struct.pack("<4sIII", b"MTEX", width, height, flags) + rgba_bytes


def parse_mtex(data: bytes, label: str = "mtex") -> dict[str, Any]:
    if len(data) < 16:
        raise AssertionError(f"[{label}] MTEX truncated (<16 bytes): len={len(data)}")
    magic, width, height, flags = struct.unpack("<4sIII", data[:16])
    if magic != b"MTEX":
        raise AssertionError(f"[{label}] Invalid MTEX magic: {magic!r}")
    if width == 0 or height == 0:
        raise AssertionError(f"[{label}] Zero MTEX dimensions: {width}x{height}")
    expected_len = 16 + width * height * 4
    if len(data) != expected_len:
        raise AssertionError(
            f"[{label}] MTEX byte size mismatch: expected {expected_len}, got {len(data)}"
        )
    return {
        "width": width,
        "height": height,
        "flags": flags,
        "nearest": bool(flags & 1),
        "rgba": data[16:],
    }


def build_m3d_bytes(
    vertices: Sequence[tuple[float, float, float, float, float, int]],
    indices: Sequence[int],
) -> bytes:
    header = struct.pack("<4sII", b"M3D1", len(vertices), len(indices))
    vbytes = b"".join(struct.pack("<fffffI", *v) for v in vertices)
    ibytes = b"".join(struct.pack("<I", idx) for idx in indices)
    return header + vbytes + ibytes


def build_sample_triangle_m3d() -> bytes:
    verts = [
        (-0.8, 0.0, -0.8, 0.0, 0.0, 0xFFFFFFFF),
        (0.8, 0.0, -0.8, 1.0, 0.0, 0xFF80FF80),
        (0.0, 1.4, 0.8, 0.5, 1.0, 0xFF8080FF),
    ]
    return build_m3d_bytes(verts, [0, 1, 2])


def parse_m3d(data: bytes, label: str = "m3d", unpack_all: bool = True) -> dict[str, Any]:
    if len(data) < 12:
        raise AssertionError(f"[{label}] M3D1 truncated (<12 bytes): len={len(data)}")
    magic, vcount, icount = struct.unpack("<4sII", data[:12])
    if magic != b"M3D1":
        raise AssertionError(f"[{label}] Invalid M3D1 magic: {magic!r}")
    if icount % 3 != 0:
        raise AssertionError(f"[{label}] M3D1 indexCount={icount} not divisible by 3")
    expected_len = 12 + vcount * 24 + icount * 4
    if len(data) != expected_len:
        raise AssertionError(
            f"[{label}] M3D1 byte size mismatch: expected {expected_len}, got {len(data)}"
        )

    v_end = 12 + vcount * 24
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    min_u = min_v = float("inf")
    max_u = max_v = float("-inf")
    colors: set[int] = set()
    vertices: list[tuple[float, float, float, float, float, int]] = []

    for off in range(12, v_end, 24):
        x, y, z, u, v, rgba = struct.unpack_from("<fffffI", data, off)
        for val_name, val in (("x", x), ("y", y), ("z", z), ("u", u), ("v", v)):
            if not math.isfinite(val):
                raise AssertionError(f"[{label}] Non-finite vertex {val_name}={val}")
        min_x = min(min_x, x)
        max_x = max(max_x, x)
        min_y = min(min_y, y)
        max_y = max(max_y, y)
        min_z = min(min_z, z)
        max_z = max(max_z, z)
        min_u = min(min_u, u)
        max_u = max(max_u, u)
        min_v = min(min_v, v)
        max_v = max(max_v, v)
        if len(colors) < 64:
            colors.add(rgba)
        if unpack_all:
            vertices.append((x, y, z, u, v, rgba))

    indices: list[int] = []
    for off in range(v_end, expected_len, 4):
        (idx,) = struct.unpack_from("<I", data, off)
        if idx >= vcount:
            raise AssertionError(f"[{label}] Index {idx} out of range for vertexCount={vcount}")
        if unpack_all:
            indices.append(idx)

    return {
        "vertexCount": vcount,
        "indexCount": icount,
        "triCount": icount // 3,
        "aabb": (min_x, min_y, min_z, max_x, max_y, max_z),
        "uvBounds": (min_u, min_v, max_u, max_v),
        "uniqueColorsSample": len(colors),
        "vertices": vertices,
        "indices": indices,
    }


def parse_mcw1(data: bytes, label: str = "city_world.bin") -> dict[str, Any]:
    if len(data) < 52:
        raise AssertionError(f"[{label}] MCW1 truncated (<52 bytes): len={len(data)}")
    (
        magic,
        min_x,
        max_x,
        min_z,
        max_z,
        chunk_count,
        road_node_count,
        road_edge_count,
        road_rect_count,
        bldg_count,
        landmark_count,
        parked_car_count,
        water_rect_count,
    ) = struct.unpack("<4sffffIIIIIIII", data[:52])
    if magic != b"MCW1":
        raise AssertionError(f"[{label}] Invalid MCW1 magic: {magic!r}")
    for name, val in (("minX", min_x), ("maxX", max_x), ("minZ", min_z), ("maxZ", max_z)):
        if not math.isfinite(val):
            raise AssertionError(f"[{label}] Non-finite world bound {name}={val}")
    if min_x >= max_x or min_z >= max_z:
        raise AssertionError(f"[{label}] Inverted world bounds: X=({min_x},{max_x}) Z=({min_z},{max_z})")

    expected_len = (
        52
        + 28 * chunk_count
        + 16 * road_node_count
        + 16 * road_edge_count
        + 24 * road_rect_count
        + 28 * bldg_count
        + 20 * landmark_count
        + 24 * parked_car_count
        + 20 * water_rect_count
    )
    if len(data) != expected_len:
        raise AssertionError(
            f"[{label}] MCW1 file size mismatch: expected {expected_len}, got {len(data)}"
        )

    pos = 52
    chunks = []
    for _ in range(chunk_count):
        cid, cx, cz, cminx, cmaxx, cminz, cmaxz = struct.unpack_from("<Iffffff", data, pos)
        pos += 28
        chunks.append({
            "chunkId": cid, "cx": cx, "cz": cz,
            "minX": cminx, "maxX": cmaxx, "minZ": cminz, "maxZ": cmaxz,
        })

    road_nodes = []
    for _ in range(road_node_count):
        x, y, z, flags = struct.unpack_from("<fffI", data, pos)
        pos += 16
        road_nodes.append({"x": x, "y": y, "z": z, "flags": flags})

    road_edges = []
    for _ in range(road_edge_count):
        na, nb, length, half_w = struct.unpack_from("<IIff", data, pos)
        pos += 16
        road_edges.append({"nodeA": na, "nodeB": nb, "length": length, "halfWidth": half_w})

    road_rects = []
    for _ in range(road_rect_count):
        rminx, rminz, rmaxx, rmaxz, ry, rhw = struct.unpack_from("<ffffff", data, pos)
        pos += 24
        road_rects.append({
            "minX": rminx, "minZ": rminz, "maxX": rmaxx, "maxZ": rmaxz,
            "y": ry, "halfWidth": rhw,
        })

    buildings = []
    for _ in range(bldg_count):
        bminx, bminy, bminz, bmaxx, bmaxy, bmaxz, kind = struct.unpack_from("<ffffffI", data, pos)
        pos += 28
        buildings.append({
            "minX": bminx, "minY": bminy, "minZ": bminz,
            "maxX": bmaxx, "maxY": bmaxy, "maxZ": bmaxz,
            "kind": kind,
        })

    landmarks = []
    for _ in range(landmark_count):
        kind, x, y, z, radius = struct.unpack_from("<Iffff", data, pos)
        pos += 20
        landmarks.append({"kind": kind, "x": x, "y": y, "z": z, "radius": radius})

    parked_cars = []
    for _ in range(parked_car_count):
        midx, x, y, z, yaw, flags = struct.unpack_from("<IffffI", data, pos)
        pos += 24
        parked_cars.append({
            "modelIdx": midx, "x": x, "y": y, "z": z, "yaw": yaw, "flags": flags,
        })

    water_rects = []
    for _ in range(water_rect_count):
        wminx, wminz, wmaxx, wmaxz, wy = struct.unpack_from("<fffff", data, pos)
        pos += 20
        water_rects.append({
            "minX": wminx, "minZ": wminz, "maxX": wmaxx, "maxZ": wmaxz, "waterY": wy,
        })

    assert pos == expected_len
    return {
        "worldBounds": (min_x, max_x, min_z, max_z),
        "chunks": chunks,
        "road_nodes": road_nodes,
        "road_edges": road_edges,
        "road_rects": road_rects,
        "buildings": buildings,
        "landmarks": landmarks,
        "parked_cars": parked_cars,
        "water_rects": water_rects,
    }


def load_memecity_world() -> dict[str, Any]:
    world_path = MEMECITY_ASSETS_DIR / "city_world.bin"
    if not world_path.is_file():
        raise AssertionError(f"Missing baked world file: {world_path}")
    return parse_mcw1(world_path.read_bytes(), label="apps/memecity/assets/city_world.bin")


# ---------------------------------------------------------------------------
# Road-Graph BFS / A* & Geometry Oracles
# ---------------------------------------------------------------------------

def build_adjacency(road_nodes: list[dict], road_edges: list[dict]) -> list[list[tuple[int, float]]]:
    n = len(road_nodes)
    adj: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    for e in road_edges:
        a, b = e["nodeA"], e["nodeB"]
        if a >= n or b >= n:
            raise AssertionError(f"Road edge endpoint out of range: ({a}, {b}) vs n={n}")
        w = max(0.001, float(e["length"]))
        adj[a].append((b, w))
        adj[b].append((a, w))
    return adj


def largest_connected_component(road_nodes: list[dict], road_edges: list[dict]) -> set[int]:
    n = len(road_nodes)
    if n == 0:
        return set()
    adj = build_adjacency(road_nodes, road_edges)
    seen = [False] * n
    best: set[int] = set()
    for start in range(n):
        if seen[start]:
            continue
        comp: set[int] = set()
        stack = [start]
        seen[start] = True
        while stack:
            u = stack.pop()
            comp.add(u)
            for v, _ in adj[u]:
                if not seen[v]:
                    seen[v] = True
                    stack.append(v)
        if len(comp) > len(best):
            best = comp
    return best


def astar_shortest_path(
    road_nodes: list[dict],
    road_edges: list[dict],
    start_idx: int,
    goal_idx: int,
) -> Optional[tuple[float, list[int]]]:
    n = len(road_nodes)
    if start_idx < 0 or start_idx >= n or goal_idx < 0 or goal_idx >= n:
        return None
    if start_idx == goal_idx:
        return 0.0, [start_idx]
    adj = build_adjacency(road_nodes, road_edges)
    gx, gz = road_nodes[goal_idx]["x"], road_nodes[goal_idx]["z"]

    def heuristic(idx: int) -> float:
        dx = road_nodes[idx]["x"] - gx
        dz = road_nodes[idx]["z"] - gz
        return math.hypot(dx, dz)

    pq: list[tuple[float, float, int]] = [(heuristic(start_idx), 0.0, start_idx)]
    g_score: dict[int, float] = {start_idx: 0.0}
    parent: dict[int, int] = {}
    closed: set[int] = set()

    while pq:
        _, g, u = heapq.heappop(pq)
        if u in closed:
            continue
        if u == goal_idx:
            path = [u]
            while u in parent:
                u = parent[u]
                path.append(u)
            path.reverse()
            return g, path
        closed.add(u)
        for v, w in adj[u]:
            if v in closed:
                continue
            ng = g + w
            if ng < g_score.get(v, float("inf")):
                g_score[v] = ng
                parent[v] = u
                heapq.heappush(pq, (ng + heuristic(v), ng, v))
    return None


def nearest_road_node(
    road_nodes: list[dict],
    x: float,
    z: float,
    allowed_set: Optional[set[int]] = None,
) -> tuple[int, float]:
    best_i = -1
    best_d = float("inf")
    for i, nd in enumerate(road_nodes):
        if allowed_set is not None and i not in allowed_set:
            continue
        d = math.hypot(nd["x"] - x, nd["z"] - z)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i, best_d


# ---------------------------------------------------------------------------
# Isolated Temp Project & MEMElang Snippet Builders
# ---------------------------------------------------------------------------

def write_temp_project(
    tmp_dir: Path,
    main_code: str,
    tapri_manifest: Optional[dict[str, Any]] = None,
    asset_files: Optional[dict[str, bytes]] = None,
) -> Path:
    src_dir = tmp_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    main_path = src_dir / "main.meme"
    main_path.write_text(main_code, encoding="utf-8")

    manifest = tapri_manifest if tapri_manifest is not None else {
        "name": "e2etemp",
        "displayName": "E2E Temp App",
        "bundleId": "dev.memelang.e2etemp",
        "version": "1.0.0",
        "entry": "src/main.meme",
        "output": "dist",
        "webRenderer": "canvas",
        "assets": ["assets"],
    }
    (tmp_dir / "tapri.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    if asset_files:
        for rel_path, content in asset_files.items():
            dest = tmp_dir / "assets" / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)

    return main_path


def minimal_rot_3d_meme(
    draw_args_tail: str = "",
    print_marker: str = "DRAW_OK",
    mesh_id_override: Optional[str] = None,
    outside_begin3d: bool = False,
) -> str:
    mesh_arg = mesh_id_override if mesh_id_override is not None else "g_mesh"
    tail = f", {draw_args_tail}" if draw_args_tail else ""
    draw_call = f"let ok = egui.gfxDrawMesh({mesh_arg}, g_tex, 0.0, 0.0, 0.0, 0.4, 1.0, 0{tail});"
    if outside_begin3d:
        body = f"""
    egui.gfxBegin3D(0.0, 0.2, 2.5, 0.0, 0.0, 70.0, 0.1, 128.0, 0.45, 0.72, 0.96, 32.0, 96.0);
    egui.gfxEnd3D();
    {draw_call}
"""
    else:
        body = f"""
    egui.gfxBegin3D(0.0, 0.2, 2.5, 0.0, 0.0, 70.0, 0.1, 128.0, 0.45, 0.72, 0.96, 32.0, 96.0);
    {draw_call}
    egui.gfxEnd3D();
"""
    return f"""
import "egui";

let g_tex = 0;
let g_mesh = 0;
let g_done = 0;

fn push_v(vb, x, y, z, u, v, rgba) {{
    vb.push_f32_le(x);
    vb.push_f32_le(y);
    vb.push_f32_le(z);
    vb.push_f32_le(u);
    vb.push_f32_le(v);
    vb.push_u32_le(rgba);
}}

fn init_gfx() {{
    let rgba = bytes(64);
    for i in 0..16 {{
        let off = i * 4;
        rgba.write_u8(off, 40 + (i * 12));
        rgba.write_u8(off + 1, 180);
        rgba.write_u8(off + 2, 90 + (i * 8));
        rgba.write_u8(off + 3, 255);
    }}
    g_tex = egui.gfxCreateTexture(4, 4, rgba, sach);
    g_mesh = egui.gfxCreateMesh();
    let vb = bytes(0);
    vb.reserve(96);
    push_v(vb, -1.8, -1.4, 0.0, 0.0, 0.0, 4294967295);
    push_v(vb,  1.8, -1.4, 0.0, 1.0, 0.0, 4286578687);
    push_v(vb,  1.8,  1.4, 0.0, 1.0, 1.0, 4280328447);
    push_v(vb, -1.8,  1.4, 0.0, 0.0, 1.0, 4294924543);
    let ib = bytes(0);
    ib.reserve(24);
    ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
    ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
    egui.gfxSetMesh(g_mesh, vb, ib);
}}

fn on_frame(ctx) {{
    if (g_tex == 0) {{ init_gfx(); }}
    {body}
    if (g_done == 0) {{
        g_done = 1;
        print "{print_marker}", ok;
    }}
    ctx.central_panel((ui) => {{
        let p = ui.painter();
        p.rect_filled(12, 12, 220, 36, 6, "#0f172a", 0.75);
        p.text(22, 24, "3D Test", 14, "#f8fafc", 600, sach, 1.0);
    }});
}}

egui.app("E2E 3D Rot Test", on_frame);
"""


# ---------------------------------------------------------------------------
# macOS Metal Capture, Live Smoke & PNG Verification
# ---------------------------------------------------------------------------

def assert_non_uniform_png(png_bytes: bytes, label: str) -> tuple[int, int]:
    if len(png_bytes) < 64 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"[{label}] Invalid PNG header (len={len(png_bytes)})")
    pos = 8
    idat = bytearray()
    width = 0
    height = 0
    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        payload = png_bytes[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(payload) >= 8:
            width, height = struct.unpack(">II", payload[:8])
        elif ctype == b"IDAT":
            idat.extend(payload)
        elif ctype == b"IEND":
            break
    if width <= 0 or height <= 0 or not idat:
        raise AssertionError(f"[{label}] Malformed PNG IHDR/IDAT ({width}x{height})")
    raw = zlib.decompress(bytes(idat))
    stride = max(1, len(raw) // max(1, height))
    samples = set()
    step_y = max(1, height // 16)
    for y in range(0, height, step_y):
        off = y * stride + 1
        samples.add(raw[off : off + min(24, max(4, stride - 1))])
    if len(samples) <= 1:
        raise AssertionError(f"[{label}] Captured PNG appears uniform/blank ({width}x{height})")
    return width, height


def run_mac_metal_capture(
    binary_path: Path | str,
    cwd: Optional[Path | str] = None,
    timeout: int = 30,
) -> tuple[int, int]:
    require_live_mac("macOS Metal capture")
    with tempfile.TemporaryDirectory(prefix="mc_metal_cap_") as td:
        out_png = Path(td) / "capture.png"
        env = make_env(headless=False, extra={
            "MEME_CAPTURE_FRAME": str(out_png),
            "MEME_CAPTURE_EXIT": "1",
        })
        run_cwd = Path(cwd) if cwd is not None else Path(binary_path).parent
        res = run_cmd([str(binary_path)], cwd=run_cwd, env=env, timeout=timeout)
        if not res.ok:
            raise AssertionError(
                f"macOS Metal capture exited rc={res.returncode} (timeout={res.timed_out}):\n{res.combined}"
            )
        if not out_png.is_file():
            raise AssertionError(
                f"MEME_CAPTURE_FRAME did not produce PNG at {out_png}.\nOutput:\n{res.combined}"
            )
        return assert_non_uniform_png(out_png.read_bytes(), "macOS Metal capture")


def run_mac_live_smoke(
    binary_path: Path | str,
    cwd: Optional[Path | str] = None,
    hold_sec: float = 3.0,
) -> None:
    require_live_mac("macOS live GUI smoke")
    run_cwd = str(cwd) if cwd is not None else str(Path(binary_path).parent)
    proc = subprocess.Popen(
        [str(binary_path)],
        cwd=run_cwd,
        env=make_env(headless=False),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(hold_sec)
        rc = proc.poll()
        if rc is not None:
            out, err = proc.communicate(timeout=5)
            raise AssertionError(
                f"macOS live app exited prematurely rc={rc}:\n"
                f"{out.decode(errors='replace')}\n{err.decode(errors='replace')}"
            )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()


# ---------------------------------------------------------------------------
# Package Asset Inspection Helpers (8 Targets)
# ---------------------------------------------------------------------------

def _has_asset_rel(paths: Sequence[str], rel_sub: str) -> bool:
    norm_sub = rel_sub.strip("/").replace("\\", "/")
    for p in paths:
        np = p.replace("\\", "/").lstrip("./")
        if np == f"assets/{norm_sub}" or f"/assets/{norm_sub}" in np or np.endswith(f"assets/{norm_sub}"):
            return True
    return False


def assert_mac_bundle_has_assets(app_bundle: Path, expected_rel_files: Sequence[str]) -> None:
    res_assets = app_bundle / "Contents" / "Resources" / "assets"
    if not res_assets.is_dir():
        raise AssertionError(f"[mac] Missing bundled assets directory: {res_assets}")
    for rel in expected_rel_files:
        p = res_assets / rel
        if not p.is_file():
            raise AssertionError(f"[mac] Missing bundled asset file: {p}")


def assert_win_dir_has_assets(pkg_dir: Path, expected_rel_files: Sequence[str]) -> None:
    win_assets = pkg_dir / "assets"
    if not win_assets.is_dir():
        raise AssertionError(f"[win] Missing bundled assets directory: {win_assets}")
    for rel in expected_rel_files:
        p = win_assets / rel
        if not p.is_file():
            raise AssertionError(f"[win] Missing bundled asset file: {p}")


def assert_web_dir_has_assets(web_dir: Path, pkg_id: str, expected_rel_files: Sequence[str]) -> None:
    data_files = list(web_dir.glob("*.data"))
    js_files = list(web_dir.glob("*.js"))
    assets_dir = web_dir / "assets"
    if data_files:
        js_blob = b"".join(f.read_bytes() for f in js_files)
        for rel in expected_rel_files:
            rel_norm = rel.lstrip("/")
            preload_path = f"/assets/{rel_norm}".encode("utf-8")
            if preload_path not in js_blob and not (assets_dir / rel).is_file():
                raise AssertionError(
                    f"[web] Expected asset {rel!r} not referenced in {data_files[0].name}/JS preload metadata or {assets_dir}"
                )
    elif assets_dir.is_dir():
        for rel in expected_rel_files:
            if not (assets_dir / rel).is_file():
                raise AssertionError(f"[web] Missing asset {rel!r} in {assets_dir}")
    else:
        raise AssertionError(f"[web] Neither .data preload archive nor assets/ folder found in {web_dir}")


def assert_deb_has_assets(deb_path: Path, expected_rel_files: Sequence[str]) -> None:
    members = parse_ar_members(deb_path.read_bytes())
    with tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz") as tf:
        names = tf.getnames()
        for rel in expected_rel_files:
            if not _has_asset_rel(names, rel):
                raise AssertionError(f"[deb] Missing bundled asset {rel!r} in {deb_path.name}")


def assert_rpm_has_assets(rpm_path: Path, expected_rel_files: Sequence[str]) -> None:
    rpm_bytes = rpm_path.read_bytes()
    gz_idx = rpm_bytes.find(b"\x1f\x8b\x08")
    if gz_idx < 0:
        raise AssertionError(f"[rpm] Missing gzip cpio payload in {rpm_path}")
    entries = parse_cpio_newc(gzip.decompress(rpm_bytes[gz_idx:]))
    names = list(entries.keys())
    for rel in expected_rel_files:
        if not _has_asset_rel(names, rel):
            raise AssertionError(f"[rpm] Missing bundled asset {rel!r} in {rpm_path.name}")


def assert_ipk_has_assets(ipk_path: Path, expected_rel_files: Sequence[str]) -> None:
    with tarfile.open(ipk_path, mode="r:gz") as ipk_tf:
        data_gz = ipk_tf.extractfile("./data.tar.gz").read()
        with tarfile.open(fileobj=io.BytesIO(data_gz), mode="r:gz") as dtf:
            names = dtf.getnames()
            for rel in expected_rel_files:
                if not _has_asset_rel(names, rel):
                    raise AssertionError(f"[ipk] Missing bundled asset {rel!r} in {ipk_path.name}")


def assert_apk_has_assets(apk_path: Path, expected_rel_files: Sequence[str]) -> None:
    with zipfile.ZipFile(apk_path, "r") as zf:
        znames = zf.namelist()
        for rel in expected_rel_files:
            if not _has_asset_rel(znames, rel):
                raise AssertionError(f"[apk] Missing bundled asset {rel!r} in {apk_path.name}")


def assert_ipa_has_assets(ipa_path: Path, expected_rel_files: Sequence[str]) -> None:
    with zipfile.ZipFile(ipa_path, "r") as zf:
        znames = zf.namelist()
        for rel in expected_rel_files:
            if not _has_asset_rel(znames, rel):
                raise AssertionError(f"[ipa] Missing bundled asset {rel!r} in {ipa_path.name}")


def verify_all_8_targets(
    dist_dir: Path,
    app_name: str = "MEME City",
    pkg_id: str = "memecity",
    expected_assets: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    require_all_targets("8-target verification")
    if not dist_dir.is_dir():
        raise AssertionError(f"Distribution directory does not exist: {dist_dir}")

    mac_info = verify_mac_package(dist_dir, app_name=app_name, run_headless=True, check_metal=True)
    web_dir = dist_dir / "web"
    web_info = verify_web_package(web_dir, pkg_id=pkg_id)
    win_info = verify_win_package(dist_dir, pkg_id=pkg_id)
    deb_info = verify_deb_package(dist_dir, pkg_id=pkg_id)
    rpm_info = verify_rpm_package(dist_dir, pkg_id=pkg_id)
    ipk_info = verify_ipk_package(dist_dir, pkg_id=pkg_id)
    apk_info = verify_apk_package(dist_dir, pkg_id=pkg_id)
    ipa_info = verify_ipa_package(dist_dir, app_name=app_name)

    for sc in (
        dist_dir / "Install Desktop Shortcut.command",
        dist_dir / "Create Desktop Shortcut.vbs",
        dist_dir / "Create Desktop Shortcut.ps1",
        dist_dir / f"{pkg_id}.desktop",
    ):
        if not sc.is_file():
            raise AssertionError(f"Missing desktop shortcut/launcher artifact: {sc}")

    if expected_assets:
        assert_mac_bundle_has_assets(Path(mac_info["app_bundle"]), expected_assets)
        assert_web_dir_has_assets(web_dir, pkg_id, expected_assets)
        assert_win_dir_has_assets(dist_dir, expected_assets)
        assert_deb_has_assets(Path(deb_info["deb"]), expected_assets)
        assert_rpm_has_assets(Path(rpm_info["rpm"]), expected_assets)
        assert_ipk_has_assets(Path(ipk_info["ipk"]), expected_assets)
        assert_apk_has_assets(Path(apk_info["apk"]), expected_assets)
        assert_ipa_has_assets(Path(ipa_info["ipa"]), expected_assets)

    return {
        "mac": mac_info,
        "web": web_info,
        "win": win_info,
        "deb": deb_info,
        "rpm": rpm_info,
        "ipk": ipk_info,
        "apk": apk_info,
        "ipa": ipa_info,
    }


# ---------------------------------------------------------------------------
# Source Spec & Chrome CDP Helpers
# ---------------------------------------------------------------------------

_MEME_COMMENT_OR_STR_RE = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)


def strip_meme_comments(text: str) -> str:
    """Strip // and /* */ comments from MEMElang source without altering string literals."""
    def _repl(m: re.Match[str]) -> str:
        s = m.group(0)
        return s if s.startswith('"') else ""
    return _MEME_COMMENT_OR_STR_RE.sub(_repl, text)


def extract_meme_numbers(text: str, include_ints: bool = False) -> list[float]:
    """Extract numeric literals from comment-stripped MEMElang source."""
    cleaned = strip_meme_comments(text)
    pat = r"\b\d+(?:\.\d+)?\b" if include_ints else r"\b\d+\.\d+\b"
    return [float(m.group(0)) for m in re.finditer(pat, cleaned)]


def _sim_zero_to_100_time(max_spd: float, accel: float) -> float:
    """Simulate vehicles.meme acceleration curve from 0 to 100 km/h (27.778 m/s)."""
    if accel <= 0.0 or max_spd <= 28.0:
        return float("inf")
    v = 0.0
    t = 0.0
    dt = 0.01
    target = 100.0 / 3.6  # 27.7778 m/s
    while t < 10.0 and v < target:
        curve = max(0.32, 1.0 - max(0.0, v) / (max_spd * 1.15))
        v += accel * curve * dt
        t += dt
    return t if v >= target else float("inf")


def _dict_or_context_span(lines: list[str], idx: int, m_start: int) -> tuple[int, int]:
    """Return [lo, hi) line span for the dict/entry surrounding lines[idx] without bleeding across dicts."""
    ln = lines[idx]
    open_pos = ln.find("{")
    close_pos = ln.rfind("}")
    if open_pos != -1 and close_pos != -1 and open_pos <= m_start <= close_pos:
        return idx, idx + 1

    key_re = re.compile(r'(?:maxSpeed|topSpeed|maxSpd|topSpd)["\']?\s*[:=]', re.IGNORECASE)
    lo = idx
    for j in range(idx - 1, max(-1, idx - 5), -1):
        prev = lines[j]
        if key_re.search(prev) or "}" in prev:
            break
        lo = j
        if "{" in prev:
            break

    hi = idx + 1
    for j in range(idx + 1, min(len(lines), idx + 5)):
        nxt = lines[j]
        if key_re.search(nxt) or "{" in nxt:
            break
        hi = j + 1
        if "}" in nxt:
            break
    return lo, hi


def check_vehicle_arcade_specs(v_txt: str, check_tiers: bool = True, check_nitro: bool = True, check_accel: bool = True) -> None:
    """Verify fast arcade vehicle speed tiers, +35% nitro, and ~1.8s 0-100 acceleration (comments stripped)."""
    cleaned = strip_meme_comments(v_txt)
    lines = cleaned.splitlines()

    # Extract speed values from vehicle spec / speed lines (never matching maxHp or unrelated clamp denominators)
    speed_vals: list[float] = []
    tier_pairs: list[tuple[int, int, int, str, float, Optional[float]]] = []
    for idx, ln in enumerate(lines):
        m_spd = re.search(r'(?:maxSpeed|topSpeed|maxSpd|topSpd)["\']?\s*[:=]\s*(\d+(?:\.\d+)?)', ln, re.IGNORECASE)
        if not m_spd:
            m_spd = re.search(
                r'\blet\s+\w*(?:MAX_?SPD|TOP_?SPD|TOP_?SPEED|SPEED|TOP_(?:SUPER|SEDAN|TAXI|SEMI|TRUCK|SPORTS|MUSCLE|CAR|VEH))\w*\s*=\s*(\d+(?:\.\d+)?)',
                ln,
                re.IGNORECASE,
            )
        if m_spd:
            spd = float(m_spd.group(1))
            speed_vals.append(spd)
            span_lo, span_hi = _dict_or_context_span(lines, idx, m_spd.start())
            span_txt = "\n".join(lines[span_lo:span_hi]).lower()
            m_acc = re.search(r'(?:accel|acceleration)["\']?\s*[:=]\s*(\d+(?:\.\d+)?)', span_txt, re.IGNORECASE)
            acc = float(m_acc.group(1)) if m_acc else None
            tier_pairs.append((idx, span_lo, span_hi, span_txt, spd, acc))

    # Fallback if vehicle speeds are defined in separate lines without inline maxSpeed key
    if not speed_vals:
        for ln in lines:
            low = ln.lower()
            if any(k in low for k in ("speed", "spd")) and "maxhp" not in low and "clamp" not in low:
                speed_vals.extend(float(m.group(0)) for m in re.finditer(r"\b\d+(?:\.\d+)?\b", ln))

    if check_tiers:
        if not any(70.0 <= n <= 95.0 for n in speed_vals):
            raise AssertionError("vehicles.meme missing Sports/Supercar top speed in 70..95 m/s")
        if not any(50.0 <= n <= 58.0 for n in speed_vals):
            raise AssertionError("vehicles.meme missing Sedan/Taxi top speed in 50..58 m/s")
        semi_ok = any(
            38.0 <= spd <= 44.0 and (
                not tier_pairs or any(k in span_txt for k in ("semi", "truck", "hauler", "freighter", "vtype_semi", "vtype == 6"))
            )
            for _, _, _, span_txt, spd, _ in tier_pairs
        ) or (not tier_pairs and any(38.0 <= n <= 44.0 for n in speed_vals))
        if not semi_ok:
            raise AssertionError("vehicles.meme missing Semi/Truck top speed in 38..44 m/s")

    if check_nitro:
        nitro_ok = False
        for ln in lines:
            low = ln.lower()
            if any(k in low for k in ("boost", "nitro", "nos")):
                if re.search(r"\b(?:1\.35\d*|0\.35\d*)\b", ln):
                    nitro_ok = True
                    break
        if not nitro_ok:
            raise AssertionError("vehicles.meme missing +35% Nitro burst factor (1.35 / 0.35) on boost/nitro logic")

    if check_accel:
        fast_pairs: list[tuple[float, float]] = [
            (spd, acc)
            for _, _, _, _, spd, acc in tier_pairs
            if 70.0 <= spd <= 95.0 and acc is not None
        ]
        if fast_pairs:
            sim_ok = any(_sim_zero_to_100_time(spd, acc) <= 1.85 for spd, acc in fast_pairs)
            if not sim_ok:
                raise AssertionError(
                    "vehicles.meme Sports/Supercar acceleration does not achieve ~1.8s 0-100 km/h (27.78 m/s)"
                )
        elif any(70.0 <= spd <= 95.0 for _, _, _, _, spd, _ in tier_pairs) and any(
            acc is not None for _, _, _, _, _, acc in tier_pairs
        ):
            # Per-tier spec entries define accel on other tiers (e.g. sedan), but 70..95 tier has none
            raise AssertionError(
                "vehicles.meme Sports/Supercar acceleration does not achieve ~1.8s 0-100 km/h (27.78 m/s)"
            )
        else:
            non_fast_lines = {
                ln_idx
                for _, span_lo, span_hi, _, spd, _ in tier_pairs
                if spd < 70.0
                for ln_idx in range(span_lo, span_hi)
            }
            non_fast_ctx_re = re.compile(r"\b(?:sedan|taxi|semi|truck|hauler|van|bus|cop|police|ambulance|tractor|civic|slow|jeep)\b", re.IGNORECASE)
            fast_ctx_re = re.compile(r"\b(?:super|sport|sports|hyper|race|drift|fast|muscle|gt)\b", re.IGNORECASE)
            acc_vals = [
                float(m.group(1))
                for idx, ln in enumerate(lines)
                if idx not in non_fast_lines
                and not (non_fast_ctx_re.search(ln) and not fast_ctx_re.search(ln))
                and not re.search(r"\b\w*(?:scale|mult|factor|ratio|curve)\w*\b", ln, re.IGNORECASE)
                for m in re.finditer(r'(?:\w*(?:accel|acceleration)\w*|\bacc\b)["\']?\s*[:=]\s*(\d+(?:\.\d+)?)', ln, re.IGNORECASE)
            ]
            if acc_vals:
                top_fast = max((spd for spd in speed_vals if 70.0 <= spd <= 95.0), default=80.0)
                sim_ok = any(_sim_zero_to_100_time(top_fast, a) <= 1.85 for a in acc_vals)
                if not sim_ok:
                    raise AssertionError(
                        "vehicles.meme Sports/Supercar acceleration does not achieve ~1.8s 0-100 km/h (27.78 m/s)"
                    )
            else:
                explicit_18 = any(
                    ("0-100" in ln.lower() or "zero_to_100" in ln.lower())
                    and re.search(r"\b1\.8\d*\b", ln)
                    for ln in lines
                )
                if not explicit_18:
                    raise AssertionError(
                        "vehicles.meme Sports/Supercar acceleration does not achieve ~1.8s 0-100 km/h (27.78 m/s)"
                    )


def check_corpse_persistence_specs(
    combat_txt: str,
    police_txt: str,
    src_all: str,
    require_pool_cap: bool = False,
) -> None:
    """Refactor-safe check for >=60s / >=250m (<=32) corpse persistence without brittle internal symbol names."""
    combat_clean = strip_meme_comments(combat_txt)
    police_clean = strip_meme_comments(police_txt)
    all_clean = strip_meme_comments(src_all)

    # 1. Reject legacy 7s/8s early corpse despawn in any dead/corpse/fallen/ragdoll conditional block
    #    (match without \b boundaries so camelCase identifiers like isDead / deadAge / corpseTtl are caught)
    early_despawn_re = re.compile(r"[<>]=?\s*(?:7|8)(?:\.0+)?\b")
    early_time_ctx_re = re.compile(
        r"(?:dead(?!zone)|corpse|fallen|ragdoll|ttl|age|timer|persist|expire|lifetime|sec|time)",
        re.IGNORECASE,
    )
    early_exclude_re = re.compile(r"\b(?:safety|stars|heat|wanted|hp|maxhp|ammo|clip|weapon|wid|level|lvl)\b", re.IGNORECASE)
    for label, txt in (("combat.meme", combat_clean), ("police.meme", police_clean)):
        lines = txt.splitlines()
        for idx, ln in enumerate(lines):
            if re.search(r"(?:dead(?!zone)|corpse|fallen|ragdoll)", ln, re.IGNORECASE):
                for wln in lines[idx : idx + 5]:
                    if early_despawn_re.search(wln) and not early_exclude_re.search(wln):
                        raise AssertionError(f"{label} still has legacy 7s/8s early corpse despawn near line {idx + 1}")
                # Extended block/sibling window up to +12 (or +16 inside open '{' block) for age/ttl/timer checks (Probe 1D)
                ext_hi = min(len(lines), idx + 12)
                if "{" in ln:
                    depth = ln.count("{") - ln.count("}")
                    if depth > 0:
                        for j in range(idx + 1, min(len(lines), idx + 16)):
                            wln = lines[j]
                            if early_despawn_re.search(wln) and early_time_ctx_re.search(wln) and not early_exclude_re.search(wln):
                                raise AssertionError(f"{label} still has legacy 7s/8s early corpse despawn near line {idx + 1}")
                            depth += wln.count("{") - wln.count("}")
                            if depth <= 0:
                                break
                for wln in lines[idx + 5 : ext_hi]:
                    if early_despawn_re.search(wln) and early_time_ctx_re.search(wln) and not early_exclude_re.search(wln):
                        raise AssertionError(f"{label} still has legacy 7s/8s early corpse despawn near line {idx + 1}")

    # 2. Require >= 60.0s time threshold and >= 250.0m distance threshold strictly scoped
    #    to corpse/dead/fallen/ragdoll persistence windows
    #    (explicitly excluding weapon/ammo/draw/tex/shop/heat/spawn/sentinel lines)
    corpse_anchor_re = re.compile(r"(?:corpse|dead(?!zone)|fallen|ragdoll|casualt)", re.IGNORECASE)
    time_kw_re = re.compile(
        r"(?:ttl|persist|expire|lifetime|(?:corpse|dead(?!zone)|fallen|ragdoll|casualt)\w*(?:sec|time|timer|dur|age|max|limit)|\b(?:age|timer)\b|[\"'](?:age|ttl|deadTimer|corpseTimer|corpseTtl|fallenTimer)[\"'])",
        re.IGNORECASE,
    )
    dist_kw_re = re.compile(
        r"(?:corpse|dead(?!zone)|fallen|ragdoll|casualt|cull|despawn|\bdist(?:ance)?\b|\bd2\b|\bdx\b|\bdz\b|\bfar\b)",
        re.IGNORECASE,
    )
    exclude_line_re = re.compile(
        r'(?:"(?:noise|packAmmo|price|dmg|amount|heat|clip|ammo)"|\bheat\b|\bgetWeaponSpec\b|\bspawnPed\b|\bfindSpawnRoadSpot\b|\b(?:closest|nearest|best)\w*dist|\b(?:ammo|weapon|gun|fire|reload|banner|toast|draw|render|view|cam|camera|lod|fog|sight|shadow|light|tex(?:ture)?|audio|sound|nitro|boost|respawn|pickup|radar|minimap)\w*)',
        re.IGNORECASE,
    )

    has_60 = False
    has_250 = False
    for scan_txt in (combat_clean + "\n" + police_clean, all_clean):
        scan_lines = scan_txt.splitlines()
        for idx, ln in enumerate(scan_lines):
            if exclude_line_re.search(ln):
                continue
            win_lo = max(0, idx - 4)
            win_hi = min(len(scan_lines), idx + 5)
            window_lines = [
                w for w in scan_lines[win_lo:win_hi]
                if not re.search(r"if\s*\([^)]*\)\s*\{\s*continue\s*;\s*\}", w)
            ]
            window_txt = "\n".join(window_lines)
            if not corpse_anchor_re.search(window_txt):
                continue
            nums = extract_meme_numbers(ln, include_ints=True)
            if not nums:
                continue
            if time_kw_re.search(ln) and any(60.0 <= n <= 180.0 for n in nums):
                has_60 = True
            if dist_kw_re.search(ln) and any((250.0 <= n <= 600.0) or (62500.0 <= n <= 360000.0) for n in nums):
                has_250 = True
        if has_60 and has_250:
            break

    if not has_60 or not has_250:
        raise AssertionError("combat.meme/police.meme missing >= 60.0s and >= 250.0m corpse persistence thresholds")

    # 3. Optional <= 32 corpse pool cap check (must be anchored to corpse/dead/fallen/ragdoll/body/casualty, never texPoolMax)
    if require_pool_cap:
        pool_anchor_re = re.compile(r"(?:corpse|dead(?!zone)|fallen|ragdoll|body|bodies|casualt)", re.IGNORECASE)
        pool_excl_re = re.compile(r"\b(?:tex(?:ture)?|vertex|mesh|chunk|sound|audio|ammo|weapon)\w*", re.IGNORECASE)
        all_lines = all_clean.splitlines()
        pool_ok = False
        for idx, ln in enumerate(all_lines):
            if not re.search(r"(?<![.\d])\b32\b(?!\.\d)", ln) or pool_excl_re.search(ln):
                continue
            win = "\n".join(all_lines[max(0, idx - 2) : min(len(all_lines), idx + 3)])
            if pool_anchor_re.search(win):
                pool_ok = True
                break
        if not pool_ok:
            raise AssertionError("apps/memecity/src/ missing <= 32 corpse pool cap constant")


def _extract_gfx_draw_mesh_calls(text: str) -> list[tuple[int, list[str]]]:
    """Return (start_line_idx, args_list) for each gfxDrawMesh(...) call using balanced-paren splitting."""
    calls: list[tuple[int, list[str]]] = []
    for m in re.finditer(r"\bgfxDrawMesh\s*\(", text):
        start_pos = m.end()
        line_idx = text.count("\n", 0, m.start())
        depth = 1
        cur: list[str] = []
        args: list[str] = []
        in_str: Optional[str] = None
        i = start_pos
        n = len(text)
        while i < n and depth > 0:
            ch = text[i]
            if in_str is not None:
                cur.append(ch)
                if ch == "\\" and i + 1 < n:
                    cur.append(text[i + 1])
                    i += 2
                    continue
                if ch == in_str:
                    in_str = None
            else:
                if ch in ('"', "'"):
                    in_str = ch
                    cur.append(ch)
                elif ch == "(":
                    depth += 1
                    cur.append(ch)
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        arg_s = "".join(cur).strip()
                        if arg_s or args:
                            args.append(arg_s)
                        break
                    cur.append(ch)
                elif ch == "," and depth == 1:
                    args.append("".join(cur).strip())
                    cur = []
                else:
                    cur.append(ch)
            i += 1
        if depth == 0:
            calls.append((line_idx, args))
    return calls


def read_memecity_corpse_render_sources(src_dir: Optional[Path] = None) -> dict[str, str]:
    """Read main.meme / combat.meme / police.meme / meshes.meme (excluding vehicles.meme / missions.meme)."""
    base = src_dir if src_dir is not None else MEMECITY_SRC_DIR
    out: dict[str, str] = {}
    for name in ("main.meme", "combat.meme", "police.meme", "meshes.meme"):
        p = base / name
        if p.is_file():
            out[name] = p.read_text(encoding="utf-8", errors="replace")
    if not out:
        raise AssertionError(f"Missing corpse/world rendering modules in {base}")
    return out


def check_fallen_corpse_render_specs(render_sources: dict[str, str] | str) -> None:
    """Verify rotX ~ 1.57 rad AND 9/10-arg gfxDrawMesh occur together inside a corpse/fallen/ragdoll/dead rendering function/block."""
    if isinstance(render_sources, dict):
        pieces = [
            render_sources[k]
            for k in ("main.meme", "combat.meme", "police.meme")
            if k in render_sources
        ]
        if not pieces:
            pieces = [v for k, v in sorted(render_sources.items()) if k != "vehicles.meme"]
        combined = "\n".join(pieces)
    else:
        combined = render_sources

    cleaned = strip_meme_comments(combined)
    lines = cleaned.splitlines()
    fn_re = re.compile(r"^\s*fn\s+([A-Za-z_]\w*)\s*\(")
    fn_bounds: list[tuple[str, int, int]] = []
    fn_starts: list[tuple[str, int]] = []
    for idx, ln in enumerate(lines):
        m_fn = fn_re.match(ln)
        if m_fn:
            fn_starts.append((m_fn.group(1), idx))
    if not fn_starts:
        fn_bounds.append(("<top>", 0, len(lines)))
    else:
        if fn_starts[0][1] > 0:
            fn_bounds.append(("<top>", 0, fn_starts[0][1]))
        for i, (fname, start_idx) in enumerate(fn_starts):
            end_idx = fn_starts[i + 1][1] if i + 1 < len(fn_starts) else len(lines)
            fn_bounds.append((fname, start_idx, end_idx))

    corpse_fn_re = re.compile(r"(?:corpse|fallen|ragdoll|dead(?!zone))", re.IGNORECASE)
    angle_var_re = re.compile(r"\b(?:let\s+)?([A-Za-z_]\w*)\s*=[^;\n]*1\.57\d*")
    veh_draw_re = re.compile(r"\b(?:car|veh|siren|chopper|crx|crz|roofheight)\b", re.IGNORECASE)

    found_corpse_rot = False
    for fname, lo, hi in fn_bounds:
        block_lines = lines[lo:hi]
        block_txt = "\n".join(block_lines)
        calls = [(rl, args) for rl, args in _extract_gfx_draw_mesh_calls(block_txt) if len(args) in (9, 10)]
        if not calls:
            continue
        angle_vars = {m.group(1) for m in angle_var_re.finditer(block_txt)}
        is_corpse_fn = bool(corpse_fn_re.search(fname))
        for rel_line, args in calls:
            call_line = block_lines[rel_line] if 0 <= rel_line < len(block_lines) else ""
            if not is_corpse_fn and veh_draw_re.search(call_line):
                continue
            rot_args = " , ".join(args[8:])
            uses_157 = bool(re.search(r"1\.57\d*", rot_args)) or any(
                re.search(rf"\b{re.escape(v)}\b", rot_args) for v in angle_vars
            )
            if not uses_157:
                continue
            if is_corpse_fn:
                found_corpse_rot = True
                break
            win_lo = max(0, rel_line - 12)
            win_hi = min(len(block_lines), rel_line + 13)
            win_txt = "\n".join(block_lines[win_lo:win_hi])
            if re.search(r"(?:corpse|fallen|ragdoll|\bdead(?!zone)\b)", win_txt, re.IGNORECASE):
                found_corpse_rot = True
                break
        if found_corpse_rot:
            break

    if not found_corpse_rot:
        raise AssertionError(
            "apps/memecity/src/ missing 9/10-arg gfxDrawMesh with rotX ~ 1.57 rad inside a corpse/fallen rendering function"
        )


def check_corpse_blood_decal_specs(render_sources: dict[str, str] | str) -> None:
    """Verify blood/decal rendering & mesh support inside combat/police/main/meshes (not missions dialogue)."""
    if isinstance(render_sources, dict):
        pieces = [
            render_sources[k]
            for k in ("combat.meme", "police.meme", "main.meme", "meshes.meme")
            if k in render_sources
        ]
        if not pieces:
            pieces = [v for k, v in sorted(render_sources.items()) if k != "missions.meme"]
        combined = "\n".join(pieces)
    else:
        combined = render_sources
    cleaned = strip_meme_comments(combined).lower()
    if "decal" not in cleaned and "blood" not in cleaned:
        raise AssertionError("apps/memecity/src/ missing red ground decal beneath fallen bodies")


def check_mission_landmark_integration(missions_txt: str, src_all: str) -> None:
    """Verify city_world.bin landmark integration inside missions.meme beyond legacy helipad/spray/ammu/safehouse."""
    all_clean = strip_meme_comments(src_all).lower()
    if "city_world.bin" not in all_clean:
        raise AssertionError("apps/memecity/src/ does not load MCW1 city_world.bin")
    m_clean = strip_meme_comments(missions_txt)
    m_lines = m_clean.splitlines()
    landmark_anchor_re = re.compile(
        r"(?:landmark|getlandmark|findlandmark|nearestlandmark|\blm\s*\[|\bLM_)",
        re.IGNORECASE,
    )
    kind_patterns = {
        "bank": re.compile(r'(?:\bbank\b|"bank"|lm_bank)', re.IGNORECASE),
        "police": re.compile(r'(?:\bpolice(?:station|hq)?\b|"police[^"]*"|lm_police)', re.IGNORECASE),
        "hospital": re.compile(r'(?:\bhospital\b|"hospital[^"]*"|lm_hospital)', re.IGNORECASE),
        "park": re.compile(r'(?:\bpark(?:_[a-z0-9]+)?\b|"park(?:_[a-z0-9]+)?"|lm_park)', re.IGNORECASE),
        "stadium": re.compile(r'(?:\bstadium\b|"stadium[^"]*"|lm_stadium)', re.IGNORECASE),
        "business": re.compile(r'(?:\bbusiness(?:center)?\b|"business[^"]*"|lm_business)', re.IGNORECASE),
        "gas": re.compile(r'(?:\bgas(?:station)?\b|"gas(?:station|_[a-z0-9]+)?"|lm_gas)', re.IGNORECASE),
    }
    found_kinds: set[str] = set()
    has_lookup = False
    for idx, ln in enumerate(m_lines):
        if not landmark_anchor_re.search(ln):
            continue
        has_lookup = True
        win_lines = m_lines[max(0, idx - 1) : min(len(m_lines), idx + 2)]
        win = "\n".join(re.sub(r"\bpolice\.\w+", "", w) for w in win_lines)
        for kind_name, pat in kind_patterns.items():
            if pat.search(win):
                found_kinds.add(kind_name)
    if not has_lookup or len(found_kinds) < 2:
        raise AssertionError(
            "missions.meme does not query >= 2 real MCW1 landmark kinds beyond legacy helipad "
            f"(found={sorted(found_kinds)})"
        )


def read_all_memecity_sources() -> dict[str, str]:
    if not MEMECITY_SRC_DIR.is_dir():
        raise AssertionError(f"Missing MEME City src dir: {MEMECITY_SRC_DIR}")
    files = sorted(MEMECITY_SRC_DIR.glob("*.meme"))
    if not files:
        raise AssertionError(f"No .meme modules found in {MEMECITY_SRC_DIR}")
    return {p.name: p.read_text(encoding="utf-8", errors="replace") for p in files}


def combined_memecity_source() -> str:
    srcs = read_all_memecity_sources()
    return "\n".join(f"// === {k} ===\n{v}" for k, v in srcs.items())


def run_memecity_web_cdp(js_after_play: str, timeout: int = 90, window_size: str = "1280,820") -> CmdResult:
    require_web_cdp("Chrome WebGL2 CDP test")
    web_dir = get_dist_dir() / "web"
    if not (web_dir / "memecity.wasm").is_file():
        raise AssertionError(f"Missing MEME City web package at {web_dir}")

    js = f"""
await cdp.send('Page.navigate', {{ url }});
for (let i = 0; i < 100; i++) {{
  const rdy = await evalJs('!!(window.Module && window.Module._meme_web_get_target_fps && window.__MEME_AGENT__)');
  if (rdy) break;
  await sleep(100);
}}
await sleep(450);
const fpsInit = await evalJs('window.Module._meme_web_get_target_fps()');
assert(fpsInit === 60, 'Expected targetFps 60, got ' + fpsInit);
const titleStats = await getCanvasPixelStats();
assert(titleStats && titleStats.ok && titleStats.nonBlack >= 12 && titleStats.uniqueColors >= 6, 'Title canvas blank: ' + JSON.stringify(titleStats));
const titleShot = await captureScreenshotPng();

const dims = await evalJs('({{ vw: window.innerWidth, vh: window.innerHeight }})');
const cx = Math.round(dims.vw * 0.5);
const playY = Math.round(dims.vh * 0.36 + 21);
await cdp.send('Input.dispatchMouseEvent', {{ type: 'mousePressed', x: cx, y: playY, button: 'left', clickCount: 1 }});
await sleep(60);
await cdp.send('Input.dispatchMouseEvent', {{ type: 'mouseReleased', x: cx, y: playY, button: 'left', clickCount: 1 }});
await sleep(500);

const audioSt = await evalJs('window.__memeAudioCtx ? window.__memeAudioCtx.state : "none"');
assert(audioSt === 'running', 'AudioContext failed to unlock: ' + audioSt);
const playShot = await captureScreenshotPng();
assert(!titleShot.equals(playShot), 'Canvas did not visually change after clicking Play');

{js_after_play}

assert(consoleErrors.length === 0, 'Console errors: ' + JSON.stringify(consoleErrors));
assert(exceptions.length === 0, 'Exceptions: ' + JSON.stringify(exceptions));
assert(failedRequests.length === 0, 'Failed requests: ' + JSON.stringify(failedRequests));
assert(externalRequests.length === 0, 'External requests: ' + JSON.stringify(externalRequests));
console.log('MEMECITY_CDP_OK');
"""
    res = run_chrome_cdp_script(web_dir, js, timeout=timeout, window_size=window_size)
    if not res.ok or "MEMECITY_CDP_OK" not in res.stdout:
        raise AssertionError(
            f"Chrome WebGL2 CDP check failed (rc={res.returncode}, timeout={res.timed_out}):\n"
            f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res
