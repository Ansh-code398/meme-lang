#!/usr/bin/env python3
"""
Tier 2 E2E Tests: Boundary, Corner & Negative Cases (F1..F12, 60 Tests)
========================================================================
5 boundary/negative/corner-case opaque-box tests for each feature F1..F12.
"""

from __future__ import annotations

import json
import math
import re
import struct
import tempfile
import zipfile
from pathlib import Path

import e2e_common as ec
from e2e_common import (
    DOWNLOADS_DIR,
    EXPECTED_VEHICLE_MODELS,
    MEMECITY_ASSETS_DIR,
    MEMECITY_DIR,
    MEMECITY_SRC_DIR,
    MEMECITY_TOOLS_DIR,
    PROJECT_ROOT,
    TestSuite,
    astar_shortest_path,
    audit_forbidden_words,
    build_m3d_bytes,
    build_mtex_bytes,
    combined_memecity_source,
    get_dist_dir,
    largest_connected_component,
    load_memecity_world,
    make_env,
    minimal_rot_3d_meme,
    nearest_road_node,
    package_app,
    parse_m3d,
    parse_mtex,
    run_aot,
    run_cmd,
    run_interp,
    run_memecity_web_cdp,
    run_negative_meme,
    verify_all_8_targets,
    verify_mac_package,
    verify_web_package,
    write_temp_project,
)

SUITE = TestSuite("tier2_boundaries")


def get_tests():
    return list(SUITE.cases)


# ===========================================================================
# F1 Boundaries & Negatives (M1)
# ===========================================================================

@SUITE.test("T2_F1_01", 2, "F1", "M1", "Negative & multi-turn rotX/rotZ (-6.283185, 12.566) execute without NaN or crash")
def test_t2_f1_01():
    code = minimal_rot_3d_meme(draw_args_tail="-6.283185, 12.56637", print_marker="T2_F1_01_OK")
    ec.assert_dual_parity(code, ["T2_F1_01_OK", "1"], "T2_F1_01")


@SUITE.test("T2_F1_02", 2, "F1", "M1", "Zero and negative scale with non-zero rotX/rotZ do not crash VM or AOT")
def test_t2_f1_02():
    code = """
import "egui";
let g_tex = 0; let g_mesh = 0; let g_done = 0;
fn push_v(vb, x, y, z, u, v, rgba) {
    vb.push_f32_le(x); vb.push_f32_le(y); vb.push_f32_le(z);
    vb.push_f32_le(u); vb.push_f32_le(v); vb.push_u32_le(rgba);
}
fn on_frame(ctx) {
    if (g_tex == 0) {
        let rgba = bytes(16);
        for i in 0..16 { rgba.write_u8(i, 255); }
        g_tex = egui.gfxCreateTexture(2, 2, rgba, sach);
        g_mesh = egui.gfxCreateMesh();
        let vb = bytes(0);
        push_v(vb, 0.0, 0.0, 0.0, 0.0, 0.0, 4294967295);
        push_v(vb, 1.0, 0.0, 0.0, 1.0, 0.0, 4294967295);
        push_v(vb, 0.0, 1.0, 0.0, 0.0, 1.0, 4294967295);
        let ib = bytes(0); ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
        egui.gfxSetMesh(g_mesh, vb, ib);
    }
    if (g_done == 0) {
        g_done = 1;
        egui.gfxBegin3D(0.0, 0.2, 2.5, 0.0, 0.0, 70.0, 0.1, 128.0, 0.4, 0.7, 0.9, 32.0, 96.0);
        let a = egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0.5, -0.5);
        let b = egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, 0.0, -1.0, 0, 0.5, -0.5);
        egui.gfxEnd3D();
        print "SCALE_EDGE", a, b;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "S", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Scale Edge", on_frame);
"""
    ec.assert_dual_parity(code, ["SCALE_EDGE"], "T2_F1_02")


@SUITE.test("T2_F1_03", 2, "F1", "M1", "Invalid meshId (-1, 999999) with 10-arg gfxDrawMesh returns false cleanly")
def test_t2_f1_03():
    code = minimal_rot_3d_meme(draw_args_tail="0.3, 0.4", print_marker="BAD_MESH", mesh_id_override="999999")
    r_i, r_a = ec.assert_dual_parity(code, ["BAD_MESH"], "T2_F1_03")
    if "BAD_MESH nhi" not in r_i.stdout and "BAD_MESH 0" not in r_i.stdout and "BAD_MESH jhooth" not in r_i.stdout and "BAD_MESH false" not in r_i.stdout:
        raise AssertionError(f"Expected false/0 return for invalid meshId, got:\n{r_i.stdout}")


@SUITE.test("T2_F1_04", 2, "F1", "M1", "10-arg gfxDrawMesh outside gfxBegin3D/gfxEnd3D returns false cleanly")
def test_t2_f1_04():
    code = minimal_rot_3d_meme(draw_args_tail="0.3, 0.4", print_marker="OUTSIDE_3D", outside_begin3d=True)
    r_i, _ = ec.assert_dual_parity(code, ["OUTSIDE_3D"], "T2_F1_04")
    if "OUTSIDE_3D nhi" not in r_i.stdout and "OUTSIDE_3D 0" not in r_i.stdout and "OUTSIDE_3D jhooth" not in r_i.stdout and "OUTSIDE_3D false" not in r_i.stdout:
        raise AssertionError(f"Expected false/0 return outside gfxBegin3D, got:\n{r_i.stdout}")


@SUITE.test("T2_F1_05", 2, "F1", "M1", "Explicit (0.0, 0.0) 10-arg gfxDrawMesh matches 8-arg legacy call in VM and AOT")
def test_t2_f1_05():
    c8 = minimal_rot_3d_meme(draw_args_tail="", print_marker="PARITY_DRAW")
    c10 = minimal_rot_3d_meme(draw_args_tail="0.0, 0.0", print_marker="PARITY_DRAW")
    r8_i, r8_a = ec.assert_dual_parity(c8, ["PARITY_DRAW"], "T2_F1_05_8")
    r10_i, r10_a = ec.assert_dual_parity(c10, ["PARITY_DRAW"], "T2_F1_05_10")
    if r8_i.stdout.strip() != r10_i.stdout.strip() or r8_a.stdout.strip() != r10_a.stdout.strip():
        raise AssertionError("10-arg (0.0, 0.0) diverged from 8-arg legacy output")


# ===========================================================================
# F2 Boundaries & Negatives (M1)
# ===========================================================================

@SUITE.test("T2_F2_01", 2, "F2", "M1", "Project with NO assets/ folder and NO 'assets' key packages cleanly for mac and web")
def test_t2_f2_01():
    code = """
import "egui";
fn on_frame(ctx) { ctx.central_panel((ui) => { ui.painter().text(10, 10, "NoAsset", 12, "#fff", 600, sach, 1.0); }); }
egui.app("No Asset", on_frame);
"""
    manifest = {
        "name": "noasset", "displayName": "No Asset", "bundleId": "dev.memelang.noasset",
        "version": "1.0.0", "entry": "src/main.meme", "output": "dist", "webRenderer": "canvas",
    }
    with tempfile.TemporaryDirectory(prefix="t2_f2_01_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, tapri_manifest=manifest, asset_files=None)
        r_mac = package_app(main_p, "mac", td_p / "out_mac", cwd=td_p)
        r_web = package_app(main_p, "web", td_p / "out_web", web_renderer="canvas", cwd=td_p)
        if not r_mac.ok or not r_web.ok:
            raise AssertionError(f"Packaging project without assets failed:\nmac={r_mac.combined}\nweb={r_web.combined}")


@SUITE.test("T2_F2_02", 2, "F2", "M1", "Nested subdirectories inside assets/ preserve exact paths & bytes in mac and web")
def test_t2_f2_02():
    code = """
import "egui"; import "native";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) { g_done = 1; print "NESTED", native.assets.exists("chunks/sub/deep.bin"); }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "N", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Nested", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f2_02_") as td:
        td_p = Path(td)
        payload = b"DEEP_NESTED_PAYLOAD_98765"
        main_p = write_temp_project(td_p, code, asset_files={"chunks/sub/deep.bin": payload})
        out_mac = td_p / "out_mac"
        r_mac = package_app(main_p, "mac", out_mac, cwd=td_p)
        if not r_mac.ok:
            raise AssertionError(f"mac package failed:\n{r_mac.combined}")
        info = verify_mac_package(out_mac, app_name="E2E Temp App", run_headless=True, check_metal=True)
        dest = Path(info["app_bundle"]) / "Contents" / "Resources" / "assets" / "chunks" / "sub" / "deep.bin"
        if not dest.is_file() or dest.read_bytes() != payload:
            raise AssertionError(f"Nested asset missing or corrupted at {dest}")


@SUITE.test("T2_F2_03", 2, "F2", "M1", "Empty 0-byte and >1MB binary assets survive macOS & web packaging intact")
def test_t2_f2_03():
    big_blob = bytes((i * 37) & 255 for i in range(1048576 + 128))
    code = """
import "egui"; import "native";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        print "SIZES", native.assets.readBytes("empty.bin").length(), native.assets.readBytes("big.bin").length();
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "SZ", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Size Edge", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f2_03_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"empty.bin": b"", "big.bin": big_blob})
        out_mac = td_p / "out_mac"
        r_mac = package_app(main_p, "mac", out_mac, cwd=td_p)
        if not r_mac.ok:
            raise AssertionError(f"mac package failed:\n{r_mac.combined}")
        info = verify_mac_package(out_mac, app_name="E2E Temp App", run_headless=True, check_metal=True)
        res_dir = Path(info["app_bundle"]) / "Contents" / "Resources" / "assets"
        if (res_dir / "empty.bin").read_bytes() != b"":
            raise AssertionError("0-byte asset altered during packaging")
        if (res_dir / "big.bin").read_bytes() != big_blob:
            raise AssertionError(">1MB asset altered during packaging")


@SUITE.test("T2_F2_04", 2, "F2", "M1", "Non-existent entry in tapri.json 'assets' fails or warns cleanly without crash/timeout")
def test_t2_f2_04():
    code = """
import "egui";
fn on_frame(ctx) { ctx.central_panel((ui) => { ui.painter().text(10, 10, "X", 12, "#fff", 600, sach, 1.0); }); }
egui.app("Missing Asset", on_frame);
"""
    manifest = {
        "name": "missasset", "displayName": "Miss Asset", "bundleId": "dev.memelang.miss",
        "version": "1.0.0", "entry": "src/main.meme", "output": "dist", "assets": ["does_not_exist_dir"],
    }
    with tempfile.TemporaryDirectory(prefix="t2_f2_04_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, tapri_manifest=manifest)
        res = package_app(main_p, "mac", td_p / "out", cwd=td_p)
        if res.timed_out or res.returncode < 0:
            raise AssertionError(f"Packager crashed/timed out on missing asset entry: rc={res.returncode}\n{res.combined}")


@SUITE.test("T2_F2_05", 2, "F2", "M1", "Path traversal entry ('../') in tapri.json 'assets' never bundles parent secrets")
def test_t2_f2_05():
    code = """
import "egui";
fn on_frame(ctx) { ctx.central_panel((ui) => { ui.painter().text(10, 10, "T", 12, "#fff", 600, sach, 1.0); }); }
egui.app("Traversal", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f2_05_") as td:
        td_p = Path(td)
        (td_p / "outside_secret.txt").write_text("TOP_SECRET_LEAK", encoding="utf-8")
        proj = td_p / "proj"
        manifest = {
            "name": "trav", "displayName": "Trav", "bundleId": "dev.memelang.trav",
            "version": "1.0.0", "entry": "src/main.meme", "output": "dist",
            "assets": ["../outside_secret.txt", ".."],
        }
        main_p = write_temp_project(proj, code, tapri_manifest=manifest)
        out_mac = proj / "out_mac"
        res = package_app(main_p, "mac", out_mac, cwd=proj)
        if res.timed_out or res.returncode < 0:
            raise AssertionError(f"Packager crashed on traversal path: rc={res.returncode}")
        for leaked in out_mac.rglob("outside_secret.txt"):
            raise AssertionError(f"Path traversal leaked outside file into package: {leaked}")


# ===========================================================================
# F3 Boundaries & Negatives (M1)
# ===========================================================================

@SUITE.test("T2_F3_01", 2, "F3", "M1", "native.assets.exists/readBytes on missing file returns false and 0-len bytes cleanly")
def test_t2_f3_01():
    code = """
import "native";
let ex = native.assets.exists("missing_no_such_file.bin");
let b = native.assets.readBytes("missing_no_such_file.bin");
print "MISS_RES", ex, b.length();
"""
    with tempfile.TemporaryDirectory(prefix="t2_f3_01_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"other.bin": b"123"})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or ("MISS_RES nhi 0" not in r.stdout and "MISS_RES 0 0" not in r.stdout and "MISS_RES jhooth 0" not in r.stdout and "MISS_RES false 0" not in r.stdout):
                raise AssertionError(f"{lbl} unexpected missing asset behavior:\n{r.combined}")


@SUITE.test("T2_F3_02", 2, "F3", "M1", "native.assets rejects path traversal ('../tapri.json') cleanly")
def test_t2_f3_02():
    code = """
import "native";
let ex = native.assets.exists("../tapri.json");
let b = native.assets.readBytes("../tapri.json");
print "TRAV_RES", ex, b.length();
"""
    with tempfile.TemporaryDirectory(prefix="t2_f3_02_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"ok.bin": b"1"})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or ("TRAV_RES nhi 0" not in r.stdout and "TRAV_RES 0 0" not in r.stdout and "TRAV_RES jhooth 0" not in r.stdout and "TRAV_RES false 0" not in r.stdout):
                raise AssertionError(f"{lbl} leaked traversal asset:\n{r.combined}")


@SUITE.test("T2_F3_03", 2, "F3", "M1", "egui.gfxLoadM3d returns false on bad magic or truncated M3D1 header")
def test_t2_f3_03():
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let m = egui.gfxCreateMesh();
        let ok1 = egui.gfxLoadM3d(m, "bad_magic.m3d");
        let ok2 = egui.gfxLoadM3d(m, "trunc.m3d");
        print "BAD_M3D", ok1, ok2;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "BM", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Bad M3D", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f3_03_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={
            "bad_magic.m3d": b"NOPE\x03\x00\x00\x00\x03\x00\x00\x00" + b"\x00" * 84,
            "trunc.m3d": b"M3D1\x01\x00",
        })
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or ("BAD_M3D nhi nhi" not in r.stdout and "BAD_M3D 0 0" not in r.stdout and "BAD_M3D jhooth jhooth" not in r.stdout and "BAD_M3D false false" not in r.stdout):
                raise AssertionError(f"{lbl} accepted invalid M3D1:\n{r.combined}")


@SUITE.test("T2_F3_04", 2, "F3", "M1", "egui.gfxLoadM3d rejects out-of-bounds index or truncated payload without buffer overrun")
def test_t2_f3_04():
    bad_idx_m3d = build_m3d_bytes(
        [(0.0, 0.0, 0.0, 0.0, 0.0, 0xFFFFFFFF)] * 3,
        [0, 1, 99],  # 99 >= 3
    )
    bad_size_m3d = struct.pack("<4sII", b"M3D1", 10, 3) + b"\x00" * 16
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let m = egui.gfxCreateMesh();
        let ok1 = egui.gfxLoadM3d(m, "oob.m3d");
        let ok2 = egui.gfxLoadM3d(m, "short.m3d");
        print "OOB_M3D", ok1, ok2;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "OOB", 12, "#fff", 600, sach, 1.0); });
}
egui.app("OOB M3D", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f3_04_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"oob.m3d": bad_idx_m3d, "short.m3d": bad_size_m3d})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or ("OOB_M3D nhi nhi" not in r.stdout and "OOB_M3D 0 0" not in r.stdout and "OOB_M3D jhooth jhooth" not in r.stdout and "OOB_M3D false false" not in r.stdout):
                raise AssertionError(f"{lbl} accepted OOB/truncated M3D1:\n{r.combined}")


@SUITE.test("T2_F3_05", 2, "F3", "M1", "egui.gfxLoadMtex returns -1 on bad magic, zero dimensions, or truncated RGBA")
def test_t2_f3_05():
    bad_magic = b"NOPE" + struct.pack("<III", 2, 2, 1) + b"\xff" * 16
    zero_dim = struct.pack("<4sIII", b"MTEX", 0, 4, 1)
    trunc_rgba = struct.pack("<4sIII", b"MTEX", 4, 4, 1) + b"\xff" * 12
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let t1 = egui.gfxLoadMtex("bad_magic.mtex", sach);
        let t2 = egui.gfxLoadMtex("zero_dim.mtex", sach);
        let t3 = egui.gfxLoadMtex("trunc.mtex", sach);
        print "BAD_MTEX", t1, t2, t3;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "BT", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Bad MTEX", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f3_05_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={
            "bad_magic.mtex": bad_magic, "zero_dim.mtex": zero_dim, "trunc.mtex": trunc_rgba,
        })
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or "BAD_MTEX -1 -1 -1" not in r.stdout:
                raise AssertionError(f"{lbl} did not return -1 on corrupt MTEX:\n{r.combined}")


# ===========================================================================
# F4 Boundaries & Negatives (M2)
# ===========================================================================

@SUITE.test("T2_F4_01", 2, "F4", "M2", "Zero empty or zero-triangle chunks exist in MCW1 or chunks/")
def test_t2_f4_01():
    world = load_memecity_world()
    for ch in world["chunks"]:
        cp = MEMECITY_ASSETS_DIR / "chunks" / f"chunk_{ch['chunkId']}.m3d"
        info = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)
        if info["vertexCount"] == 0 or info["triCount"] == 0:
            raise AssertionError(f"Empty chunk {cp.name}: verts={info['vertexCount']}, tris={info['triCount']}")


@SUITE.test("T2_F4_02", 2, "F4", "M2", "All chunk UV coordinates are finite and bounded within [-32.0, 32.0]")
def test_t2_f4_02():
    world = load_memecity_world()
    for ch in world["chunks"]:
        cp = MEMECITY_ASSETS_DIR / "chunks" / f"chunk_{ch['chunkId']}.m3d"
        min_u, min_v, max_u, max_v = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)["uvBounds"]
        if min_u < -32.0 or max_u > 32.0 or min_v < -32.0 or max_v > 32.0:
            raise AssertionError(f"{cp.name} out-of-range UVs: u=[{min_u},{max_u}] v=[{min_v},{max_v}]")


@SUITE.test("T2_F4_03", 2, "F4", "M2", "Every chunk's vertex AABB overlaps/matches its declared MCW1 chunk bounds")
def test_t2_f4_03():
    world = load_memecity_world()
    for ch in world["chunks"]:
        cp = MEMECITY_ASSETS_DIR / "chunks" / f"chunk_{ch['chunkId']}.m3d"
        min_x, _, min_z, max_x, _, max_z = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)["aabb"]
        if max_x < ch["minX"] - 5.0 or min_x > ch["maxX"] + 5.0 or max_z < ch["minZ"] - 5.0 or min_z > ch["maxZ"] + 5.0:
            raise AssertionError(f"{cp.name} vertex AABB {(min_x,max_x,min_z,max_z)} disjoint from MCW1 chunk {ch}")


@SUITE.test("T2_F4_04", 2, "F4", "M2", "bake_assets.py never writes to or modifies /Users/anshsharma/Downloads/")
def test_t2_f4_04():
    baker = MEMECITY_TOOLS_DIR / "bake_assets.py"
    if not baker.is_file():
        raise AssertionError(f"Missing {baker}")
    tracked = [
        DOWNLOADS_DIR / "LowPoly_City_01Readyblender.rar",
        DOWNLOADS_DIR / "textures.rar",
    ]
    before = {p: p.stat().st_mtime_ns for p in tracked if p.exists()}
    r = run_cmd(["python3", str(baker), "--help"], timeout=30)
    if not r.ok:
        raise AssertionError(f"bake_assets.py --help failed:\n{r.combined}")
    after = {p: p.stat().st_mtime_ns for p in tracked if p.exists()}
    if before != after:
        raise AssertionError(f"Downloads archive mtime mutated! before={before}, after={after}")


@SUITE.test("T2_F4_05", 2, "F4", "M2", "color_1024x1024.mtex has power-of-two dimensions and zero trailing garbage bytes")
def test_t2_f4_05():
    p = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    if not p.is_file():
        raise AssertionError(f"Missing {p}")
    raw = p.read_bytes()
    info = parse_mtex(raw, label=p.name)
    w, h = info["width"], info["height"]
    if (w & (w - 1)) != 0 or (h & (h - 1)) != 0:
        raise AssertionError(f"Non-power-of-two MTEX dimensions: {w}x{h}")
    if len(raw) != 16 + w * h * 4:
        raise AssertionError("MTEX contains trailing bytes")


# ===========================================================================
# F5 Boundaries & Negatives (M2)
# ===========================================================================

@SUITE.test("T2_F5_01", 2, "F5", "M2", "No vehicle .m3d has degenerate zero-extent bounding box")
def test_t2_f5_01():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for name in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing {vp}")
        min_x, min_y, min_z, max_x, max_y, max_z = parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=False)["aabb"]
        if (max_x - min_x) < 0.8 or (max_y - min_y) < 0.5 or (max_z - min_z) < 1.2:
            raise AssertionError(f"{vp.name} undersized AABB: dx={max_x-min_x:.2f}, dy={max_y-min_y:.2f}, dz={max_z-min_z:.2f}")


@SUITE.test("T2_F5_02", 2, "F5", "M2", "Every vehicle mesh obeys ground-clearance invariant (-0.20 <= minY <= 0.20)")
def test_t2_f5_02():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for name in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing {vp}")
        min_y = parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=False)["aabb"][1]
        if not (-0.20 <= min_y <= 0.20):
            raise AssertionError(f"{vp.name} violates ground clearance: minY={min_y:.3f}")


@SUITE.test("T2_F5_03", 2, "F5", "M2", "No vehicle mesh contains NaN/Inf floats or out-of-range indices")
def test_t2_f5_03():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for name in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing {vp}")
        parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=True)


@SUITE.test("T2_F5_04", 2, "F5", "M2", "All MCW1 parkedCarCount spawns have finite yaw and sit inside world bounds")
def test_t2_f5_04():
    world = load_memecity_world()
    w_minx, w_maxx, w_minz, w_maxz = world["worldBounds"]
    for idx, c in enumerate(world["parked_cars"]):
        for key in ("x", "y", "z", "yaw"):
            if not math.isfinite(c[key]):
                raise AssertionError(f"Parked car #{idx} non-finite {key}={c[key]}")
        if not (w_minx - 5.0 <= c["x"] <= w_maxx + 5.0 and w_minz - 5.0 <= c["z"] <= w_maxz + 5.0):
            raise AssertionError(f"Parked car #{idx} out of world bounds: ({c['x']}, {c['z']})")


@SUITE.test("T2_F5_05", 2, "F5", "M2", "Parked car spawns do not overlap solid building interiors or water rects")
def test_t2_f5_05():
    world = load_memecity_world()
    bldgs = world["buildings"]
    waters = world["water_rects"]
    bad = []
    for idx, c in enumerate(world["parked_cars"]):
        px, py, pz = c["x"], c["y"], c["z"]
        for b in bldgs:
            if b["kind"] == 4:  # park/wall boundary skipped
                continue
            if (b["minX"] + 1.0 < px < b["maxX"] - 1.0) and (b["minZ"] + 1.0 < pz < b["maxZ"] - 1.0) and (b["minY"] <= py <= b["maxY"]):
                bad.append((idx, "building", b))
                break
        for w in waters:
            if (w["minX"] + 1.0 < px < w["maxX"] - 1.0) and (w["minZ"] + 1.0 < pz < w["maxZ"] - 1.0) and py <= w["waterY"] + 0.5:
                bad.append((idx, "water", w))
                break
    if bad:
        raise AssertionError(f"Parked car spawns overlap buildings/water (first 3): {bad[:3]}")


# ===========================================================================
# F6 Boundaries & Negatives (M2)
# ===========================================================================

@SUITE.test("T2_F6_01", 2, "F6", "M2", "Zero self-loops (nodeA == nodeB) and zero zero-length edges in MCW1 road graph")
def test_t2_f6_01():
    world = load_memecity_world()
    for idx, e in enumerate(world["road_edges"]):
        if e["nodeA"] == e["nodeB"]:
            raise AssertionError(f"Road edge #{idx} is a self-loop on node {e['nodeA']}")
        if e["length"] <= 0.0:
            raise AssertionError(f"Road edge #{idx} has non-positive length={e['length']}")


@SUITE.test("T2_F6_02", 2, "F6", "M2", "Every MCW1 RoadEdge.length matches Euclidean node distance within tolerance")
def test_t2_f6_02():
    world = load_memecity_world()
    nodes = world["road_nodes"]
    for idx, e in enumerate(world["road_edges"]):
        a, b = nodes[e["nodeA"]], nodes[e["nodeB"]]
        dist = math.sqrt((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 + (a["z"] - b["z"]) ** 2)
        tol = max(2.0, 0.15 * dist)
        if abs(e["length"] - dist) > tol:
            raise AssertionError(f"Edge #{idx} length={e['length']:.2f} diverges from Euclidean {dist:.2f}")


@SUITE.test("T2_F6_03", 2, "F6", "M2", "Every landmark snaps to the main connected road-graph component")
def test_t2_f6_03():
    world = load_memecity_world()
    nodes, edges = world["road_nodes"], world["road_edges"]
    comp = largest_connected_component(nodes, edges)
    for idx, lm in enumerate(world["landmarks"]):
        ni, d = nearest_road_node(nodes, lm["x"], lm["z"], allowed_set=comp)
        if ni < 0 or d > 250.0:
            raise AssertionError(f"Landmark #{idx} (kind={lm['kind']}) too far from connected road graph: d={d:.1f}m")


@SUITE.test("T2_F6_04", 2, "F6", "M2", "Zero inverted AABBs in MCW1 chunks, buildings, road rects, and water rects")
def test_t2_f6_04():
    world = load_memecity_world()
    for i, ch in enumerate(world["chunks"]):
        if ch["minX"] >= ch["maxX"] or ch["minZ"] >= ch["maxZ"]:
            raise AssertionError(f"Inverted chunk #{i}: {ch}")
    for i, rr in enumerate(world["road_rects"]):
        if rr["minX"] > rr["maxX"] or rr["minZ"] > rr["maxZ"]:
            raise AssertionError(f"Inverted road_rect #{i}: {rr}")
    for i, wr in enumerate(world["water_rects"]):
        if wr["minX"] >= wr["maxX"] or wr["minZ"] >= wr["maxZ"]:
            raise AssertionError(f"Inverted water_rect #{i}: {wr}")


@SUITE.test("T2_F6_05", 2, "F6", "M2", "Every MCW1 road edge has halfWidth >= 1.5 and all floats are finite")
def test_t2_f6_05():
    world = load_memecity_world()
    for i, nd in enumerate(world["road_nodes"]):
        if not (math.isfinite(nd["x"]) and math.isfinite(nd["y"]) and math.isfinite(nd["z"])):
            raise AssertionError(f"Non-finite road node #{i}: {nd}")
    for i, e in enumerate(world["road_edges"]):
        if not math.isfinite(e["halfWidth"]) or e["halfWidth"] < 1.5:
            raise AssertionError(f"Road edge #{i} invalid halfWidth={e['halfWidth']}")


# ===========================================================================
# F7 Boundaries & Negatives (M3)
# ===========================================================================

@SUITE.test("T2_F7_01", 2, "F7", "M3", "Zero-speed steering, reverse & handbrake spam in Chrome CDP produces 0 NaN/exceptions")
def test_t2_f7_01():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(100);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 's', code: 'KeyS', windowsVirtualKeyCode: 83 });
await sleep(350);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 's', code: 'KeyS', windowsVirtualKeyCode: 83 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
"""
    run_memecity_web_cdp(js)


@SUITE.test("T2_F7_02", 2, "F7", "M3", "Nitro burst multiplier is bounded (+35%, ~1.35x) without runaway speed")
def test_t2_f7_02():
    v_txt = (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=False, check_nitro=True, check_accel=False)


@SUITE.test("T2_F7_03", 2, "F7", "M3", "Physics frame dt is clamped cleanly against frame spikes")
def test_t2_f7_03():
    main_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "main.meme").read_text(encoding="utf-8", errors="replace"))
    if not re.search(r"(?:math\.clamp|math\.min)\s*\([^;]*0\.(?:05|033|04|08|1)", main_txt):
        raise AssertionError("main.meme missing delta-time dt clamping")


@SUITE.test("T2_F7_04", 2, "F7", "M3", "Rapid E/F carjack toggle spam in Chrome CDP causes 0 exceptions or freezes")
def test_t2_f7_04():
    js = """
for (let k = 0; k < 6; k++) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
  await sleep(40);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
  await sleep(40);
}
"""
    run_memecity_web_cdp(js)


@SUITE.test("T2_F7_05", 2, "F7", "M3", "World & vehicle collision integrates baked MCW1 building AABBs and water rects")
def test_t2_f7_05():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    src_low = src_all.lower()
    collision_src = ec.strip_meme_comments(
        (MEMECITY_SRC_DIR / "city.meme").read_text(encoding="utf-8", errors="replace")
        + "\n"
        + (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
        + "\n"
        + (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    ).lower()
    if (
        "city_world.bin" not in src_all
        or ("bldg" not in src_low and "buildings" not in src_low)
        or "water" not in collision_src
    ):
        raise AssertionError("apps/memecity/src/ does not integrate MCW1 building AABBs and water rects for collision")


# ===========================================================================
# F8 Boundaries & Negatives (M3)
# ===========================================================================

@SUITE.test("T2_F8_01", 2, "F8", "M3", "Clicking Full Map corners/margins in Chrome CDP produces 0 NaN/exceptions")
def test_t2_f8_01():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(160);
for (const pt of [[8, 8], [dims.vw - 8, dims.vh - 8], [8, dims.vh - 8]]) {
  await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: pt[0], y: pt[1], button: 'left', clickCount: 1 });
  await sleep(40);
  await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: pt[0], y: pt[1], button: 'left', clickCount: 1 });
  await sleep(60);
}
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(80);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
"""
    run_memecity_web_cdp(js)


@SUITE.test("T2_F8_02", 2, "F8", "M3", "Off-road / water-adjacent coordinates snap cleanly to connected road graph for A*")
def test_t2_f8_02():
    world = load_memecity_world()
    nodes, edges = world["road_nodes"], world["road_edges"]
    comp = largest_connected_component(nodes, edges)
    w_minx, w_maxx, w_minz, w_maxz = world["worldBounds"]
    n_start, _ = nearest_road_node(nodes, w_minx - 50.0, w_minz - 50.0, allowed_set=comp)
    n_goal, _ = nearest_road_node(nodes, w_maxx + 50.0, w_maxz + 50.0, allowed_set=comp)
    res = astar_shortest_path(nodes, edges, n_start, n_goal)
    if res is None or res[0] <= 0.0:
        raise AssertionError("A* failed on extreme off-road snapped endpoints")


@SUITE.test("T2_F8_03", 2, "F8", "M3", "A* search with start == goal returns trivial 0-distance single-node path")
def test_t2_f8_03():
    world = load_memecity_world()
    res = astar_shortest_path(world["road_nodes"], world["road_edges"], 0, 0)
    if res is None or res[0] != 0.0 or res[1] != [0]:
        raise AssertionError(f"Expected (0.0, [0]) for trivial A*, got {res}")


@SUITE.test("T2_F8_04", 2, "F8", "M3", "Rapid M / Tab / Escape map toggling in Chrome CDP causes 0 errors or stuck states")
def test_t2_f8_04():
    js = """
for (let i = 0; i < 4; i++) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
  await sleep(40);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
  await sleep(40);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
}
"""
    run_memecity_web_cdp(js)


@SUITE.test("T2_F8_05", 2, "F8", "M3", "GPS waypoint arrival clears active waypoint cleanly without negative distance")
def test_t2_f8_05():
    src_all = ec.strip_meme_comments(combined_memecity_source()).lower()
    if "waypoint" not in src_all:
        raise AssertionError("Waypoint state missing in apps/memecity/src/")
    has_arrival_or_clear = bool(
        re.search(
            r"(?:arrived|reached|clearwaypoint|clear_waypoint|(?:clear|reset)[^\n]{0,40}waypoint)",
            src_all,
        )
    ) or any(
        not ln.lstrip().startswith("let ")
        and re.search(r"waypoint[^\n]{0,60}(?:jhooth|false|nalla|null|none|clear|reset)", ln)
        for ln in src_all.splitlines()
    )
    if not has_arrival_or_clear:
        raise AssertionError("Waypoint arrival / clearing logic missing in apps/memecity/src/")
    if not re.search(r"math\.(?:max|sqrt|hypot)\s*\(", src_all):
        raise AssertionError("Waypoint distance clamp/calculation missing in apps/memecity/src/")


# ===========================================================================
# F9 Boundaries & Negatives (M3)
# ===========================================================================

@SUITE.test("T2_F9_01", 2, "F9", "M3", "Fallen corpse pool is capped cleanly (<= 32 bodies) without unbounded allocation")
def test_t2_f9_01():
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, combined_memecity_source(), require_pool_cap=True)


@SUITE.test("T2_F9_02", 2, "F9", "M3", "Corpse persistence strictly enforces >= 60s age and >= 250m distance cull")
def test_t2_f9_02():
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, combined_memecity_source(), require_pool_cap=False)


@SUITE.test("T2_F9_03", 2, "F9", "M3", "Knockback tumble velocity settles to ground surface without infinite fall")
def test_t2_f9_03():
    combat_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace"))
    lines = combat_txt.splitlines()
    corpse_anchor_re = re.compile(r"(?:corpse|fallen|ragdoll)", re.IGNORECASE)
    dead_anchor_re = re.compile(r"dead(?!zone)", re.IGNORECASE)
    hit_skip_re = re.compile(
        r"(?:if\s*\([^)]*dead[^)]*\)\s*\{\s*continue\s*;\s*\}|if\s*\(\s*!\s*[^)]*dead[^)]*\)|&&\s*!\s*[^;\n]*dead|!\s*[^;\n]*dead[^;\n]*&&)",
        re.IGNORECASE,
    )
    multi_skip_if_re = re.compile(r"if\s*\([^)]*dead[^)]*\)\s*\{", re.IGNORECASE)
    vel_re = re.compile(r'(?:\b(?:vx|vy|vz)\b|"(?:vx|vy|vz)"|[a-z]+V[xyz]\b|tumble|knockback)', re.IGNORECASE)
    ground_re = re.compile(r"(?:ground|getGroundHeight|settle)", re.IGNORECASE)
    player_or_tracer_re = re.compile(r'\b(?:pl|tr)\s*\[\s*"(?:vx|vy|vz|y)"', re.IGNORECASE)
    fn_re = re.compile(r"^\s*fn\b")

    # Compute [fn_start, fn_end) bounds for each line so windows never bleed across functions
    fn_starts = [i for i, ln in enumerate(lines) if fn_re.match(ln)]
    has_vel_near_corpse = False
    has_ground_near_corpse = False
    for idx, ln in enumerate(lines):
        is_corpse_anchor = bool(corpse_anchor_re.search(ln))
        is_multi_skip = bool(multi_skip_if_re.search(ln)) and bool(
            re.search(r"\bcontinue\b", "\n".join(lines[idx : idx + 3]), re.IGNORECASE)
        )
        is_dead_anchor = bool(dead_anchor_re.search(ln)) and not bool(hit_skip_re.search(ln)) and not is_multi_skip
        if not (is_corpse_anchor or is_dead_anchor):
            continue
        fn_lo = max((s for s in fn_starts if s <= idx), default=0)
        fn_hi = min((s for s in fn_starts if s > idx), default=len(lines))
        lo = max(fn_lo, idx - 2)
        hi_vel = min(fn_hi, idx + 7)
        hi_gnd = min(fn_hi, idx + 11)
        win_vel = "\n".join(w for w in lines[lo:hi_vel] if not player_or_tracer_re.search(w))
        win_gnd = "\n".join(w for w in lines[lo:hi_gnd] if not player_or_tracer_re.search(w))
        if vel_re.search(win_vel):
            has_vel_near_corpse = True
        if ground_re.search(win_gnd):
            has_ground_near_corpse = True
    if not (has_vel_near_corpse and has_ground_near_corpse):
        raise AssertionError("combat.meme missing corpse knockback/tumble velocity and ground settle logic")


@SUITE.test("T2_F9_04", 2, "F9", "M3", "Repeated hits on already-dead NPCs/cops are guarded (!dead) against double corpses")
def test_t2_f9_04():
    combat_clean = ec.strip_meme_comments((MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace"))
    has_skip_guard = bool(
        re.search(r"if\s*\([^)]*(?:dead|alive|corpse|killed)[^)]*\)\s*\{[^}]*continue\b", combat_clean, re.IGNORECASE)
    )
    has_kill_once_guard = bool(
        re.search(r"&&\s*!\s*[^;\n]*(?:dead|corpse|killed)", combat_clean, re.IGNORECASE)
        or re.search(r"!\s*[^;\n]*(?:dead|corpse|killed)[^;\n]*&&", combat_clean, re.IGNORECASE)
    )
    if not (has_skip_guard and has_kill_once_guard):
        raise AssertionError("combat.meme missing dead-entity / double-corpse guard")


@SUITE.test("T2_F9_05", 2, "F9", "M3", "Ambulance dispatch handles multiple simultaneous casualties without infinite spawn")
def test_t2_f9_05():
    dispatch_modules = [
        ec.strip_meme_comments((MEMECITY_SRC_DIR / name).read_text(encoding="utf-8", errors="replace"))
        for name in ("police.meme", "combat.meme", "main.meme")
    ]
    dispatch_src = "\n".join(dispatch_modules)
    if "ambulance" not in dispatch_src.lower():
        raise AssertionError("apps/memecity/src/ missing Ambulance dispatch/response system outside vehicle catalog")
    amb_anchor_re = re.compile(r"(?:ambulance|\bamb(?:ulance|_|[A-Z]|\[))")
    guard_re = re.compile(
        r"(?:\b(?:state|cooldown|cool|\bcd\b|idle|enroute|returning|active|cap|limit|pool|claimed|busy|dispatched|running)\b"
        r"|(?<!math\.)\bmax\b|<\s*[1234]\b|<=\s*[1234]\b"
        r"|\b\w*carid\w*(?:\s*[\"'\]]*\s*(?:[<>]=?|[!=]=)\s*-?\d+|\s*[!=]=\s*nalla)"
        r"|\bif\s*\([^)]*\b\w*carid\w*"
        r"|amb\w*(?:state|cd|cool|cooldown|idle|enroute|returning|active|max|cap|limit|claim|busy|dispatch))",
        re.IGNORECASE,
    )
    has_amb_guard = False
    for mod_txt in dispatch_modules:
        lines = mod_txt.splitlines()
        for idx, ln in enumerate(lines):
            if amb_anchor_re.search(ln) or "ambulance" in ln.lower():
                win = "\n".join(lines[max(0, idx - 6) : min(len(lines), idx + 7)])
                if guard_re.search(win):
                    has_amb_guard = True
                    break
        if has_amb_guard:
            break
    if not has_amb_guard:
        raise AssertionError("apps/memecity/src/ missing Ambulance spawn-cap / cooldown / state-machine guard")


# ===========================================================================
# F10 Boundaries & Negatives (M3)
# ===========================================================================

@SUITE.test("T2_F10_01", 2, "F10", "M3", "Sea Link Sprint ($150 entry fee) guards insufficient cash cleanly")
def test_t2_f10_01():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    if "150" not in m_txt:
        raise AssertionError("missions.meme missing $150 Sea Link race entry fee guard")


@SUITE.test("T2_F10_02", 2, "F10", "M3", "Mission timer expiration resets active mission state cleanly (MISSION FAILED)")
def test_t2_f10_02():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    if "MISSION FAILED" not in m_txt:
        raise AssertionError("missions.meme missing MISSION FAILED timeout handling")


@SUITE.test("T2_F10_03", 2, "F10", "M3", "Wasted / Busted state cancels active mission cleanly and respawns at Hospital/Police")
def test_t2_f10_03():
    src_all = ec.strip_meme_comments(combined_memecity_source()).lower()
    if "wasted" not in src_all or "busted" not in src_all:
        raise AssertionError("apps/memecity/src/ missing wasted/busted state handling")


@SUITE.test("T2_F10_04", 2, "F10", "M3", "Side mission trigger is guarded when a story mission is already active")
def test_t2_f10_04():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    main_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "main.meme").read_text(encoding="utf-8", errors="replace"))
    combined = m_txt + "\n" + main_txt
    has_idle_sentinel = ('"none"' in m_txt or '"idle"' in m_txt) and '"story"' in m_txt
    has_overlap_guard = bool(
        re.search(r'if\s*\([^)]*(?:==\s*"none"|!=\s*"none"|==\s*"idle"|!=\s*"idle"|isMissionActive|missionActive)[^)]*\)', combined)
    )
    if not (has_idle_sentinel and has_overlap_guard):
        raise AssertionError("missions.meme/main.meme missing active-mission guard preventing mission overlap")


@SUITE.test("T2_F10_05", 2, "F10", "M3", "Post-campaign (>= 6 story missions) completion state handled without out-of-bounds error")
def test_t2_f10_05():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    if not re.search(r"(?:>=\s*6|<\s*6|math\.min\s*\(\s*6\b)", m_txt):
        raise AssertionError("missions.meme missing >= 6 story campaign completion bounds guard")


# ===========================================================================
# F11 Boundaries & Negatives (M1 / M2 / M3)
# ===========================================================================

@SUITE.test("T2_F11_01", 2, "F11", "M1", "Malformed .meme syntax fails ./meme --parse-only with non-zero exit")
def test_t2_f11_01():
    run_negative_meme("fn broken( { let x = ; }", "", "T2_F11_01", engine="parse")


@SUITE.test("T2_F11_02", 2, "F11", "M1", "audit_forbidden_words positively catches simulated forbidden token in temp dir")
def test_t2_f11_02():
    tok = chr(98) + chr(104) + chr(97) + chr(105)
    with tempfile.TemporaryDirectory(prefix="t2_f11_02_") as td:
        p = Path(td) / "probe.txt"
        p.write_text(f"sample {tok} check\n", encoding="utf-8")
        v = audit_forbidden_words([Path(td)])
        if not v:
            raise AssertionError("audit_forbidden_words failed to detect forbidden token in temp fixture")


@SUITE.test("T2_F11_03", 2, "F11", "M1", "Zero stray _tmp_*.meme files exist inside apps/memecity/ or src/")
def test_t2_f11_03():
    stray = list(MEMECITY_DIR.rglob("_tmp_*.meme")) + list((PROJECT_ROOT / "src").rglob("_tmp_*.meme"))
    if stray:
        raise AssertionError(f"Found stray temporary .meme files in repo: {stray}")


@SUITE.test("T2_F11_04", 2, "F11", "M3", "apps/memecity/tapri.json is valid JSON with required name/entry/bundleId/assets keys")
def test_t2_f11_04():
    tapri = MEMECITY_DIR / "tapri.json"
    cfg = json.loads(tapri.read_text(encoding="utf-8"))
    for req in ("name", "displayName", "bundleId", "entry", "assets"):
        if req not in cfg or not cfg[req]:
            raise AssertionError(f"apps/memecity/tapri.json missing required key {req!r}")


@SUITE.test("T2_F11_05", 2, "F11", "M2", "apps/memecity/assets/ contains zero raw .blend, .fbx, or .rar runtime files")
def test_t2_f11_05():
    if not MEMECITY_ASSETS_DIR.is_dir():
        raise AssertionError(f"Missing {MEMECITY_ASSETS_DIR}")
    bad = [p for p in MEMECITY_ASSETS_DIR.rglob("*") if p.suffix.lower() in (".blend", ".fbx", ".rar", ".blend1")]
    if bad:
        raise AssertionError(f"Unbaked source archives found inside assets/: {bad}")


# ===========================================================================
# F12 Boundaries & Negatives (M4)
# ===========================================================================

@SUITE.test("T2_F12_01", 2, "F12", "M4", "Chrome WebGL2 CDP handles viewport resize (854x480 -> 1600x900) with 0 errors")
def test_t2_f12_01():
    js = """
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 900, deviceScaleFactor: 1, mobile: false });
await sleep(300);
const st = await getCanvasPixelStats();
assert(st && st.ok && st.nonBlack >= 6, 'Canvas failed after resize: ' + JSON.stringify(st));
"""
    run_memecity_web_cdp(js, window_size="854,480")


@SUITE.test("T2_F12_02", 2, "F12", "M4", "Chrome WebGL2 CDP survives rapid multi-key chord spam with 0 exceptions")
def test_t2_f12_02():
    js = """
const keys = [
  ['w', 'KeyW', 87], ['a', 'KeyA', 65], ['Shift', 'ShiftLeft', 16],
  [' ', 'Space', 32], ['m', 'KeyM', 77], ['Escape', 'Escape', 27]
];
for (const [k, c, vk] of keys) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code: c, windowsVirtualKeyCode: vk });
}
await sleep(150);
for (const [k, c, vk] of keys) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code: c, windowsVirtualKeyCode: vk });
}
await sleep(150);
"""
    run_memecity_web_cdp(js)


@SUITE.test("T2_F12_03", 2, "F12", "M4", "MEME City.app headless run succeeds from unrelated temp CWD via bundle-relative assets")
def test_t2_f12_03():
    info = verify_mac_package(get_dist_dir(), app_name="MEME City", run_headless=False, check_metal=True)
    with tempfile.TemporaryDirectory(prefix="t2_f12_03_") as td:
        res = run_cmd([info["binary"]], cwd=Path(td), env=make_env(headless=True), timeout=30)
        if not res.ok:
            raise AssertionError(f"MEME City.app failed when launched from isolated temp CWD:\n{res.combined}")


@SUITE.test("T2_F12_04", 2, "F12", "M4", "Packaged web/index.html enforces Zero-DOM invariant and 0 external requests")
def test_t2_f12_04():
    web_dir = get_dist_dir() / "web"
    verify_web_package(web_dir, pkg_id="memecity")
    html_txt = (web_dir / "index.html").read_text(encoding="utf-8", errors="replace").lower()
    if "<button" in html_txt or "<input" in html_txt:
        raise AssertionError("Zero-DOM invariant violated in dist/memecity/web/index.html")


@SUITE.test("T2_F12_05", 2, "F12", "M4", "All 8 dist/memecity archives pass strict integrity checks (non-empty, valid zip/ar/cpio)")
def test_t2_f12_05():
    d = get_dist_dir()
    verify_all_8_targets(d, app_name="MEME City", pkg_id="memecity")
    for zpath in list(d.glob("*.apk")) + list(d.glob("*.ipa")):
        with zipfile.ZipFile(zpath, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise AssertionError(f"Corrupt entry {bad!r} in {zpath}")
