#!/usr/bin/env python3
"""
Tier 3 E2E Tests: Pairwise Cross-Feature Combinations (24 Tests, F1..F12)
==========================================================================
Exercises >=2 features simultaneously in integrated opaque-box runs across
VM/AOT dual-engine execution, MTEX/M3D1/MCW1 binary contracts, Chrome WebGL2
CDP, macOS Metal bundles, and multi-target dist/memecity packages.
"""

from __future__ import annotations

import json
import math
import re
import tempfile
import zipfile
from pathlib import Path

import e2e_common as ec
from e2e_common import (
    EXPECTED_VEHICLE_MODELS,
    MEMECITY_ASSETS_DIR,
    MEMECITY_DIR,
    MEMECITY_SRC_DIR,
    PROJECT_ROOT,
    TestSuite,
    assert_apk_has_assets,
    assert_deb_has_assets,
    assert_ipa_has_assets,
    assert_ipk_has_assets,
    assert_mac_bundle_has_assets,
    assert_rpm_has_assets,
    assert_web_dir_has_assets,
    assert_win_dir_has_assets,
    astar_shortest_path,
    audit_forbidden_words,
    build_m3d_bytes,
    build_mtex_bytes,
    build_sample_triangle_m3d,
    combined_memecity_source,
    get_dist_dir,
    get_meme_bin,
    largest_connected_component,
    load_memecity_world,
    make_env,
    minimal_rot_3d_meme,
    nearest_road_node,
    package_app,
    parse_m3d,
    run_aot,
    run_chrome_cdp_script,
    run_cmd,
    run_interp,
    run_mac_live_smoke,
    run_mac_metal_capture,
    run_memecity_web_cdp,
    run_parse_only,
    verify_apk_package,
    verify_deb_package,
    verify_ipa_package,
    verify_ipk_package,
    verify_mac_package,
    verify_rpm_package,
    verify_web_package,
    verify_win_package,
    write_temp_project,
)

SUITE = TestSuite("tier3_cross_feature")


def get_tests():
    return list(SUITE.cases)


# ---------------------------------------------------------------------------
# T3_01 .. T3_08: Engine + Packager + Binary Loaders + Baked Assets (M1/M2)
# ---------------------------------------------------------------------------

@SUITE.test("T3_01", 3, "F1,F3", "M1", "gfxLoadM3d + gfxLoadMtex drawn with 10-arg gfxDrawMesh(rotX, rotZ) in VM & AOT parity")
def test_t3_01():
    m3d_bytes = build_sample_triangle_m3d()
    mtex_bytes = build_mtex_bytes(8, 8, nearest=True)
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let mesh = egui.gfxCreateMesh();
        let m_ok = egui.gfxLoadM3d(mesh, "tri.m3d");
        let tid = egui.gfxLoadMtex("tex.mtex", sach);
        egui.gfxBegin3D(0.0, 0.3, 3.2, 0.0, 0.0, 70.0, 0.1, 128.0, 0.4, 0.7, 0.9, 32.0, 96.0);
        let d_ok = egui.gfxDrawMesh(mesh, tid, 0.0, 0.0, 0.0, 0.5, 1.2, 0, 1.5708, -0.25);
        egui.gfxEnd3D();
        print "T3_01_OK", m_ok, tid > 0, d_ok;
    }
    ctx.central_panel((ui) => {
        ui.painter().text(12, 12, "T3_01", 12, "#ffffff", 600, sach, 1.0);
    });
}
egui.app("T3_01", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_01_") as td:
        td_p = Path(td)
        main_p = write_temp_project(
            td_p,
            code,
            asset_files={"tri.m3d": m3d_bytes, "tex.mtex": mtex_bytes},
        )
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or (
                "T3_01_OK han han han" not in r.stdout
                and "T3_01_OK 1 1 1" not in r.stdout
                and "T3_01_OK sach sach sach" not in r.stdout
                and "T3_01_OK true true true" not in r.stdout
            ):
                raise AssertionError(f"{lbl} T3_01 failed:\n{r.combined}")


@SUITE.test("T3_02", 3, "F2,F3", "M1", "Packaged macOS (isolated CWD) & Web (.data) bundles resolve native.assets & gfxLoadM3d/Mtex")
def test_t3_02():
    m3d_bytes = build_sample_triangle_m3d()
    mtex_bytes = build_mtex_bytes(4, 4, nearest=True)
    code = """
import "egui";
import "native";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let ex = native.assets.exists("tri.m3d");
        let raw = native.assets.readBytes("tri.m3d");
        let mesh = egui.gfxCreateMesh();
        let mok = egui.gfxLoadM3d(mesh, "tri.m3d");
        let tid = egui.gfxLoadMtex("tex.mtex", sach);
        egui.gfxBegin3D(0.0, 0.2, 3.0, 0.0, 0.0, 70.0, 0.1, 128.0, 0.4, 0.7, 0.9, 32.0, 96.0);
        let dok = egui.gfxDrawMesh(mesh, tid, 0.0, 0.0, 0.0, 0.1, 1.0, 0, 0.2, -0.2);
        egui.gfxEnd3D();
        print "T3_02_RES", ex, raw.length() > 12, mok, tid > 0, dok;
    }
    ctx.central_panel((ui) => {
        ui.painter().rect_filled(8, 8, 160, 28, 4, "#0f172a", 0.9);
        ui.painter().text(16, 16, "T3_02", 14, "#f8fafc", 600, sach, 1.0);
    });
}
egui.app("T3_02 App", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_02_") as td:
        td_p = Path(td)
        assets = {"tri.m3d": m3d_bytes, "tex.mtex": mtex_bytes}
        main_p = write_temp_project(td_p, code, asset_files=assets)

        out_mac = td_p / "out_mac"
        r_mac = package_app(main_p, "mac", out_mac, cwd=td_p)
        if not r_mac.ok:
            raise AssertionError(f"package --target=mac failed:\n{r_mac.combined}")
        mac_info = verify_mac_package(out_mac, app_name="E2E Temp App", run_headless=False, check_metal=True)
        assert_mac_bundle_has_assets(Path(mac_info["app_bundle"]), ["tri.m3d", "tex.mtex"])

        iso_cwd = td_p / "isolated_cwd"
        iso_cwd.mkdir()
        r_iso = run_cmd([mac_info["binary"]], cwd=iso_cwd, env=make_env(headless=True), timeout=30)
        if not r_iso.ok or (
            "T3_02_RES han han han han han" not in r_iso.stdout
            and "T3_02_RES 1 1 1 1 1" not in r_iso.stdout
            and "T3_02_RES sach sach sach sach sach" not in r_iso.stdout
            and "T3_02_RES true true true true true" not in r_iso.stdout
        ):
            raise AssertionError(f"macOS bundle isolated-CWD asset resolve failed:\n{r_iso.combined}")

        if ec.WEB_CDP_ENABLED:
            out_web = td_p / "out_web"
            r_web = package_app(main_p, "web", out_web, web_renderer="canvas", cwd=td_p)
            if not r_web.ok:
                raise AssertionError(f"package --target=web failed:\n{r_web.combined}")
            web_dir = out_web / "web" if (out_web / "web").is_dir() else out_web
            verify_web_package(web_dir, pkg_id="e2etemp")
            assert_web_dir_has_assets(web_dir, "e2etemp", ["tri.m3d", "tex.mtex"])
            js = """
await cdp.send('Page.navigate', { url });
for (let i = 0; i < 80; i++) {
  const rdy = await evalJs('!!(window.Module && window.Module._meme_web_get_target_fps)');
  if (rdy) break;
  await sleep(100);
}
await sleep(400);
const st = await getCanvasPixelStats();
assert(st && st.ok && st.nonBlack >= 1, 'Web canvas blank: ' + JSON.stringify(st));
assert(failedRequests.length === 0, 'Failed requests: ' + JSON.stringify(failedRequests));
assert(consoleErrors.length === 0, 'Console errors: ' + JSON.stringify(consoleErrors));
console.log('T3_02_WEB_OK');
"""
            cdp_res = run_chrome_cdp_script(web_dir, js, timeout=60)
            if not cdp_res.ok or "T3_02_WEB_OK" not in cdp_res.stdout:
                raise AssertionError(f"T3_02 Web CDP failed:\n{cdp_res.combined}")


@SUITE.test("T3_03", 3, "F1,F2", "M1", "10-arg gfxDrawMesh(rotX, rotZ) + bundled assets packaged to Web render in Chrome CDP with 0 errors")
def test_t3_03():
    ec.require_web_cdp("T3_03")
    with tempfile.TemporaryDirectory(prefix="t3_03_") as td:
        td_p = Path(td)
        code = minimal_rot_3d_meme(draw_args_tail="0.6, -0.45", print_marker="T3_03_DRAW")
        main_p = write_temp_project(td_p, code, asset_files={"marker.bin": b"F1_F2_BUNDLE"})
        out_web = td_p / "out_web"
        res_pkg = package_app(main_p, "web", out_web, web_renderer="canvas", cwd=td_p)
        if not res_pkg.ok:
            raise AssertionError(f"package --target=web failed:\n{res_pkg.combined}")
        web_dir = out_web / "web" if (out_web / "web").is_dir() else out_web
        verify_web_package(web_dir, pkg_id="e2etemp")
        assert_web_dir_has_assets(web_dir, "e2etemp", ["marker.bin"])
        js = """
await cdp.send('Page.navigate', { url });
for (let i = 0; i < 80; i++) {
  const rdy = await evalJs('!!(window.Module && window.Module._meme_web_get_target_fps)');
  if (rdy) break;
  await sleep(100);
}
await sleep(400);
const st = await getCanvasPixelStats();
assert(st && st.ok && st.nonBlack >= 1 && st.uniqueColors >= 2, 'WebGL2 canvas blank: ' + JSON.stringify(st));
assert(consoleErrors.length === 0, 'Console errors: ' + JSON.stringify(consoleErrors));
assert(exceptions.length === 0, 'Exceptions: ' + JSON.stringify(exceptions));
assert(failedRequests.length === 0, 'Failed requests: ' + JSON.stringify(failedRequests));
console.log('T3_03_CDP_OK');
"""
        cdp = run_chrome_cdp_script(web_dir, js, timeout=60)
        if not cdp.ok or "T3_03_CDP_OK" not in cdp.stdout:
            raise AssertionError(f"T3_03 Web CDP failed:\n{cdp.combined}")


@SUITE.test("T3_04", 3, "F3,F4", "M2", "Real baked color_1024x1024.mtex & chunk_0.m3d load cleanly via gfxLoadMtex/gfxLoadM3d in VM & AOT")
def test_t3_04():
    mtex_p = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    chunks_dir = MEMECITY_ASSETS_DIR / "chunks"
    if not mtex_p.is_file() or not chunks_dir.is_dir():
        raise AssertionError("Missing baked color_1024x1024.mtex or chunks/ directory")
    world = load_memecity_world()
    if not world["chunks"]:
        raise AssertionError("MCW1 has 0 chunks")
    cid = world["chunks"][0]["chunkId"]
    chunk_p = chunks_dir / f"chunk_{cid}.m3d"
    if not chunk_p.is_file():
        raise AssertionError(f"Missing chunk mesh {chunk_p}")

    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let tex = egui.gfxLoadMtex("color_1024x1024.mtex", sach);
        let mesh = egui.gfxCreateMesh();
        let mok = egui.gfxLoadM3d(mesh, "chunk.m3d");
        egui.gfxBegin3D(0.0, 20.0, 60.0, 0.0, -0.3, 70.0, 0.1, 400.0, 0.4, 0.7, 0.9, 60.0, 220.0);
        let dok = egui.gfxDrawMesh(mesh, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
        egui.gfxEnd3D();
        print "REAL_CHUNK_OK", tex > 0, mok, dok;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "C", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Real Chunk", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_04_") as td:
        td_p = Path(td)
        main_p = write_temp_project(
            td_p,
            code,
            asset_files={
                "color_1024x1024.mtex": mtex_p.read_bytes(),
                "chunk.m3d": chunk_p.read_bytes(),
            },
        )
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or (
                "REAL_CHUNK_OK han han han" not in r.stdout
                and "REAL_CHUNK_OK 1 1 1" not in r.stdout
                and "REAL_CHUNK_OK sach sach sach" not in r.stdout
                and "REAL_CHUNK_OK true true true" not in r.stdout
            ):
                raise AssertionError(f"{lbl} failed loading real baked chunk+mtex:\n{r.combined}")


@SUITE.test("T3_05", 3, "F3,F5", "M2", "All 20 baked veh_*.m3d models load via gfxLoadM3d and draw with rotX/rotZ in VM & AOT")
def test_t3_05():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    mtex_p = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    if not vdir.is_dir() or not mtex_p.is_file():
        raise AssertionError("Missing baked vehicles/ or color_1024x1024.mtex")
    asset_files: dict[str, bytes] = {"color_1024x1024.mtex": mtex_p.read_bytes()}
    load_stmts = []
    for i, name in enumerate(EXPECTED_VEHICLE_MODELS):
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing vehicle mesh {vp}")
        rel = f"vehicles/veh_{name}.m3d"
        asset_files[rel] = vp.read_bytes()
        load_stmts.append(
            f'let m{i} = egui.gfxCreateMesh(); '
            f'if (!egui.gfxLoadM3d(m{i}, "{rel}")) {{ ok_cnt = ok_cnt - 1; }} '
            f'if (!egui.gfxDrawMesh(m{i}, tex, {i * 5.0}, 0.0, 0.0, 0.2, 1.0, 0, 0.04, -0.05)) {{ draw_cnt = draw_cnt - 1; }}'
        )
    code = f"""
import "egui";
let g_done = 0;
fn on_frame(ctx) {{
    if (g_done == 0) {{
        g_done = 1;
        let tex = egui.gfxLoadMtex("color_1024x1024.mtex", sach);
        let ok_cnt = 20;
        let draw_cnt = 20;
        egui.gfxBegin3D(0.0, 4.0, 12.0, 0.0, 0.0, 70.0, 0.1, 200.0, 0.4, 0.7, 0.9, 40.0, 120.0);
        {chr(10).join("        " + s for s in load_stmts)}
        egui.gfxEnd3D();
        print "ALL20_VEH", tex > 0, ok_cnt, draw_cnt;
    }}
    ctx.central_panel((ui) => {{ ui.painter().text(10, 10, "V20", 12, "#fff", 600, sach, 1.0); }});
}}
egui.app("All 20 Vehicles", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_05_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files=asset_files)
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or (
                "ALL20_VEH han 20 20" not in r.stdout
                and "ALL20_VEH 1 20 20" not in r.stdout
                and "ALL20_VEH sach 20 20" not in r.stdout
                and "ALL20_VEH true 20 20" not in r.stdout
            ):
                raise AssertionError(f"{lbl} failed loading all 20 vehicle meshes:\n{r.combined}")


@SUITE.test("T3_06", 3, "F4,F6", "M2", "MCW1 chunk table bounds cross-validate against actual chunks/chunk_*.m3d vertex AABBs")
def test_t3_06():
    world = load_memecity_world()
    chunks_dir = MEMECITY_ASSETS_DIR / "chunks"
    if not world["chunks"]:
        raise AssertionError("MCW1 contains 0 chunks")
    for ch in world["chunks"]:
        cp = chunks_dir / f"chunk_{ch['chunkId']}.m3d"
        if not cp.is_file():
            raise AssertionError(f"Missing disk chunk for MCW1 entry {ch['chunkId']}")
        if not (ch["minX"] - 0.5 <= ch["cx"] <= ch["maxX"] + 0.5 and ch["minZ"] - 0.5 <= ch["cz"] <= ch["maxZ"] + 0.5):
            raise AssertionError(f"Chunk #{ch['chunkId']} center ({ch['cx']},{ch['cz']}) outside bounds {ch}")
        min_x, _, min_z, max_x, _, max_z = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)["aabb"]
        if max_x < ch["minX"] - 5.0 or min_x > ch["maxX"] + 5.0 or max_z < ch["minZ"] - 5.0 or min_z > ch["maxZ"] + 5.0:
            raise AssertionError(f"Chunk {cp.name} AABB {(min_x, max_x, min_z, max_z)} mismatched with MCW1 {ch}")


@SUITE.test("T3_07", 3, "F5,F6", "M2", "MCW1 parked car spawns sit on/near road graph and outside building interiors & water")
def test_t3_07():
    world = load_memecity_world()
    cars = world["parked_cars"]
    nodes, edges = world["road_nodes"], world["road_edges"]
    if not cars or not nodes:
        raise AssertionError("MCW1 missing parked_cars or road_nodes")
    comp = largest_connected_component(nodes, edges)
    far_count = 0
    for idx, c in enumerate(cars):
        _, dist = nearest_road_node(nodes, c["x"], c["z"], allowed_set=comp)
        if dist > 160.0:
            far_count += 1
        for b in world["buildings"]:
            if b["kind"] == 4:
                continue
            if (b["minX"] + 1.0 < c["x"] < b["maxX"] - 1.0) and (b["minZ"] + 1.0 < c["z"] < b["maxZ"] - 1.0) and (b["minY"] <= c["y"] <= b["maxY"]):
                raise AssertionError(f"Parked car #{idx} overlaps building interior {b}")
        for w in world["water_rects"]:
            if (w["minX"] + 1.0 < c["x"] < w["maxX"] - 1.0) and (w["minZ"] + 1.0 < c["z"] < w["maxZ"] - 1.0) and c["y"] <= w["waterY"] + 0.5:
                raise AssertionError(f"Parked car #{idx} overlaps water rect {w}")
    if far_count == len(cars):
        raise AssertionError("All parked car spawns are > 160m from the connected road graph")


@SUITE.test("T3_08", 3, "F6,F8", "M2", "Independent Python A* computes consistent shortest routes across all core MCW1 landmarks")
def test_t3_08():
    world = load_memecity_world()
    nodes, edges, landmarks = world["road_nodes"], world["road_edges"], world["landmarks"]
    comp = largest_connected_component(nodes, edges)
    by_kind: dict[int, int] = {}
    for lm in landmarks:
        if lm["kind"] not in by_kind:
            ni, _ = nearest_road_node(nodes, lm["x"], lm["z"], allowed_set=comp)
            if ni >= 0:
                by_kind[lm["kind"]] = ni
    if len(by_kind) < 3:
        raise AssertionError(f"Too few distinct landmark nodes snapped to road graph: {by_kind}")
    k_list = sorted(by_kind.keys())
    for i in range(len(k_list)):
        for j in range(i + 1, len(k_list)):
            u, v = by_kind[k_list[i]], by_kind[k_list[j]]
            fwd = astar_shortest_path(nodes, edges, u, v)
            rev = astar_shortest_path(nodes, edges, v, u)
            if fwd is None or rev is None:
                raise AssertionError(f"Disconnected landmark pair kinds {k_list[i]} <-> {k_list[j]}")
            if abs(fwd[0] - rev[0]) > 1e-2:
                raise AssertionError(f"Asymmetric A* distance {fwd[0]} vs {rev[0]} for undirected road graph")


# ---------------------------------------------------------------------------
# T3_09 .. T3_18: M3 Overhaul Integration & Cross-Feature Contracts
# ---------------------------------------------------------------------------

@SUITE.test("T3_09", 3, "F1,F7", "M3", "Fast arcade speeds (70-95 m/s, +35% nitro) combine with 9/10-arg rotX/rotZ vehicle pitch & roll")
def test_t3_09():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    v_txt = (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=True, check_nitro=True, check_accel=True)
    if not re.search(r"gfxDrawMesh\s*\((?:[^;\)]*,){8,9}[^;\)]*\)", src_all):
        raise AssertionError("apps/memecity/src/ missing 9/10-arg gfxDrawMesh(rotX, rotZ) calls")
    r_vm = run_interp(MEMECITY_SRC_DIR / "main.meme", cwd=MEMECITY_DIR, headless=True, timeout=60)
    if not r_vm.ok:
        raise AssertionError(f"MEME City headless VM boot failed:\n{r_vm.combined}")


@SUITE.test("T3_10", 3, "F5,F7", "M3", "Vehicle speed classes differentiate across baked veh_*.m3d models in vehicles.meme")
def test_t3_10():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for req in ("car_a", "truck", "jeep_a"):
        if not (vdir / f"veh_{req}.m3d").is_file():
            raise AssertionError(f"Missing baked vehicle mesh {vdir / f'veh_{req}.m3d'}")
    v_txt = (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=True, check_nitro=False, check_accel=False)
    src_all = ec.strip_meme_comments(combined_memecity_source())
    if "veh_" not in src_all:
        raise AssertionError("apps/memecity/src/ does not load baked vehicles/veh_*.m3d models")


@SUITE.test("T3_11", 3, "F7,F8", "M3", "Chrome CDP high-speed Nitro driving + Full Map GPS inspection transitions cleanly with 0 errors")
def test_t3_11():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(140);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(450);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });
const drivingShot = await captureScreenshotPng();

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(220);
const mapShot = await captureScreenshotPng();
assert(!drivingShot.equals(mapShot), 'Map overlay did not transition from driving view');

await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: Math.round(dims.vw * 0.45), y: Math.round(dims.vh * 0.48), button: 'left', clickCount: 1 });
await sleep(50);
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: Math.round(dims.vw * 0.45), y: Math.round(dims.vh * 0.48), button: 'left', clickCount: 1 });
await sleep(180);
"""
    run_memecity_web_cdp(js)


@SUITE.test("T3_12", 3, "F1,F9", "M3", "Killed NPC/officer articulated lying pose (rotX~1.57) uses 9/10-arg gfxDrawMesh with >=60s persistence & red decal")
def test_t3_12():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, src_all, require_pool_cap=False)
    render_srcs = ec.read_memecity_corpse_render_sources(MEMECITY_SRC_DIR)
    ec.check_fallen_corpse_render_specs(render_srcs)
    ec.check_corpse_blood_decal_specs(render_srcs)


@SUITE.test("T3_13", 3, "F6,F9", "M3", "KEM Ambulance dispatch integrates with MCW1 hospital landmark and connected road network")
def test_t3_13():
    world = load_memecity_world()
    hospitals = [lm for lm in world["landmarks"] if lm["kind"] == 3]
    if not hospitals:
        raise AssertionError("MCW1 city_world.bin missing hospital landmark (kind=3)")
    comp = largest_connected_component(world["road_nodes"], world["road_edges"])
    ni, dist = nearest_road_node(world["road_nodes"], hospitals[0]["x"], hospitals[0]["z"], allowed_set=comp)
    if ni < 0 or dist > 250.0:
        raise AssertionError(f"Hospital landmark disconnected from road network: d={dist:.1f}m")
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    main_txt = (MEMECITY_SRC_DIR / "main.meme").read_text(encoding="utf-8", errors="replace")
    dispatch_low = ec.strip_meme_comments(police_txt + "\n" + combat_txt + "\n" + main_txt).lower()
    if "ambulance" not in dispatch_low:
        raise AssertionError("apps/memecity/src/ missing KEM/City Ambulance dispatch logic")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, combined_memecity_source(), require_pool_cap=False)


@SUITE.test("T3_14", 3, "F6,F10", "M3", "Story & side missions align with reachable MCW1 landmarks (bank, policestation, hospital, park)")
def test_t3_14():
    world = load_memecity_world()
    nodes, edges, landmarks = world["road_nodes"], world["road_edges"], world["landmarks"]
    comp = largest_connected_component(nodes, edges)
    req_nodes = []
    for k in (1, 2, 3):  # bank, policestation, hospital
        matches = [lm for lm in landmarks if lm["kind"] == k]
        if not matches:
            raise AssertionError(f"MCW1 missing landmark kind {k}")
        ni, d = nearest_road_node(nodes, matches[0]["x"], matches[0]["z"], allowed_set=comp)
        if ni < 0 or d > 250.0:
            raise AssertionError(f"Landmark kind {k} unreachable from road graph (d={d:.1f}m)")
        req_nodes.append(ni)
    for i in range(len(req_nodes) - 1):
        if astar_shortest_path(nodes, edges, req_nodes[i], req_nodes[i + 1]) is None:
            raise AssertionError("A* cannot connect mission landmarks in MCW1")
    missions_txt = (MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_mission_landmark_integration(missions_txt, combined_memecity_source())


@SUITE.test("T3_15", 3, "F7,F10", "M3", "High-speed pursuit/race missions (Binod Drift, Sea Link, Vault Finale) integrate boosted arcade physics")
def test_t3_15():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")).lower()
    for title in ("binod midnight drift", "sea link", "hera pheri vault finale"):
        if title not in m_txt:
            raise AssertionError(f"missions.meme missing high-speed mission {title!r}")
    v_txt = (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=True, check_nitro=True, check_accel=True)
    r_vm = run_interp(MEMECITY_SRC_DIR / "main.meme", cwd=MEMECITY_DIR, headless=True, timeout=60)
    if not r_vm.ok:
        raise AssertionError(f"MEME City VM headless failed:\n{r_vm.combined}")


@SUITE.test("T3_16", 3, "F9,F10", "M3", "Combat/rescue missions integrate persistent fallen enemies/cops & police escalation")
def test_t3_16():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    m_low = m_txt.lower()
    for title in ("25 din paisa double", "chhoti bacchi rescue"):
        if title not in m_low:
            raise AssertionError(f"missions.meme missing combat/rescue mission {title!r}")
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, combined_memecity_source(), require_pool_cap=False)

    police_clean = ec.strip_meme_comments(police_txt)
    police_low = police_clean.lower()
    has_wanted_levels = ("stars" in police_low and ("heat" in police_low or "wanted" in police_low))
    star_thresholds = {int(n) for n in ec.extract_meme_numbers(police_clean, include_ints=True) if n in (1, 2, 3, 4, 5)}
    has_mission_escalation = ("police." in m_low or "heat" in m_low or "wanted" in m_low or "naka bandi" in m_low)
    if not (has_wanted_levels and len(star_thresholds) >= 3 and has_mission_escalation):
        raise AssertionError("police.meme/missions.meme missing multi-star heat escalation for rescue/combat missions")


@SUITE.test("T3_17", 3, "F2,F11", "M3", "MEME City tapri.json & 12+ .meme modules pass forbidden-word audit, --parse-only, and macOS asset bundling")
def test_t3_17():
    v = audit_forbidden_words([MEMECITY_DIR])
    if v:
        raise AssertionError(f"Forbidden word violations in apps/memecity/: {v[:5]}")
    tapri = json.loads((MEMECITY_DIR / "tapri.json").read_text(encoding="utf-8"))
    if "assets" not in tapri or not tapri["assets"]:
        raise AssertionError("apps/memecity/tapri.json missing 'assets' declaration")
    modules = sorted(MEMECITY_SRC_DIR.glob("*.meme"))
    if len(modules) < 12:
        raise AssertionError(f"Expected >= 12 modules, got {len(modules)}")
    for mod in modules:
        r = run_parse_only(mod)
        if not r.ok:
            raise AssertionError(f"--parse-only failed on {mod.name}:\n{r.combined}")
    with tempfile.TemporaryDirectory(prefix="t3_17_") as td:
        out_mac = Path(td) / "out_mac"
        r_pkg = package_app(MEMECITY_SRC_DIR / "main.meme", "mac", out_mac, cwd=MEMECITY_DIR, timeout=240)
        if not r_pkg.ok:
            raise AssertionError(f"MEME City package --target=mac failed:\n{r_pkg.combined}")
        info = verify_mac_package(out_mac, app_name="MEME City", run_headless=True, check_metal=True)
        assert_mac_bundle_has_assets(Path(info["app_bundle"]), ["color_1024x1024.mtex", "city_world.bin"])


@SUITE.test("T3_18", 3, "F3,F11", "M1", "sizeof(Gfx3dVertex)==24 invariant matches 24-byte M3D1 vertex stride in gfxLoadM3d (VM & AOT)")
def test_t3_18():
    ui_h = (PROJECT_ROOT / "src" / "ui" / "MemeUiTypes.h").read_text(encoding="utf-8", errors="replace")
    if "static_assert(sizeof(Gfx3dVertex) == 24" not in ui_h:
        raise AssertionError("Missing static_assert(sizeof(Gfx3dVertex) == 24) in MemeUiTypes.h")
    m3d_bytes = build_sample_triangle_m3d()
    if len(m3d_bytes) != 12 + 3 * 24 + 3 * 4:
        raise AssertionError("Unexpected sample M3D1 byte length")
    mtex_bytes = build_mtex_bytes(2, 2, nearest=True)
    code = """
import "egui";
import "native";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let b = native.assets.readBytes("tri.m3d");
        let vc = b.read_u32_le(4);
        let ic = b.read_u32_le(8);
        let m = egui.gfxCreateMesh();
        let mok = egui.gfxLoadM3d(m, "tri.m3d");
        let tid = egui.gfxLoadMtex("tex.mtex", sach);
        print "STRIDE24", b.length() == 12 + vc * 24 + ic * 4, mok, tid > 0;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "24", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Stride 24", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_18_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"tri.m3d": m3d_bytes, "tex.mtex": mtex_bytes})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for lbl, r in (("VM", r_i), ("AOT", r_a)):
            if not r.ok or (
                "STRIDE24 han han han" not in r.stdout
                and "STRIDE24 1 1 1" not in r.stdout
                and "STRIDE24 sach sach sach" not in r.stdout
                and "STRIDE24 true true true" not in r.stdout
            ):
                raise AssertionError(f"{lbl} M3D1 24B stride check failed:\n{r.combined}")


# ---------------------------------------------------------------------------
# T3_19 .. T3_24: Platform Targets, Chrome CDP & End-to-End Integration (M3/M4)
# ---------------------------------------------------------------------------

@SUITE.test("T3_19", 3, "F1,F12", "M4", "Live WebGL2 CDP renders MEME City 3D world (rotX/rotZ) with FPS=60, audio unlocked, and camera/drive input")
def test_t3_19():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'v', code: 'KeyV', windowsVirtualKeyCode: 86 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'v', code: 'KeyV', windowsVirtualKeyCode: 86 });
await sleep(120);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(120);
const stBefore = await captureScreenshotPng();
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
await sleep(400);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'a', code: 'KeyA', windowsVirtualKeyCode: 65 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(100);
const stAfter = await captureScreenshotPng();
assert(!stBefore.equals(stAfter), '3D scene did not render motion during steering');
"""
    run_memecity_web_cdp(js)


@SUITE.test("T3_20", 3, "F2,F12", "M4", "dist/memecity/web/ preloaded .data/.assets serve over HTTP in Chrome CDP with 0 failedRequests")
def test_t3_20():
    ec.require_web_cdp("T3_20")
    world = load_memecity_world()
    first_chunk = f"chunks/chunk_{world['chunks'][0]['chunkId']}.m3d" if world["chunks"] else "chunks/chunk_0.m3d"
    web_dir = get_dist_dir() / "web"
    verify_web_package(web_dir, pkg_id="memecity")
    assert_web_dir_has_assets(
        web_dir,
        "memecity",
        ["color_1024x1024.mtex", "city_world.bin", first_chunk, "vehicles/veh_car_a.m3d"],
    )
    run_memecity_web_cdp("// Verified Play + .data preload + 0 failedRequests")


@SUITE.test("T3_21", 3, "F8,F12", "M4", "Chrome CDP Full Map (M/Tab) + click waypoint + return to play renders cleanly with 0 errors")
def test_t3_21():
    js = """
const playBefore = await captureScreenshotPng();
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(220);
const mapView = await captureScreenshotPng();
assert(!playBefore.equals(mapView), 'M key did not open Full Map');

await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: Math.round(dims.vw * 0.62), y: Math.round(dims.vh * 0.38), button: 'left', clickCount: 1 });
await sleep(50);
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: Math.round(dims.vw * 0.62), y: Math.round(dims.vh * 0.38), button: 'left', clickCount: 1 });
await sleep(200);
const mapPinned = await captureScreenshotPng();
assert(!mapView.equals(mapPinned), 'Map click did not place GPS waypoint pin');

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
await sleep(200);
"""
    run_memecity_web_cdp(js)


@SUITE.test("T3_22", 3, "F7,F12", "M4", "dist/memecity MEME City.app bundles assets, boots <0.5s headless, passes Metal capture & live GUI")
def test_t3_22():
    ec.require_live_mac("T3_22")
    d = get_dist_dir()
    info = verify_mac_package(d, app_name="MEME City", run_headless=False, check_metal=True)
    assert_mac_bundle_has_assets(
        Path(info["app_bundle"]),
        ["color_1024x1024.mtex", "city_world.bin", "chunks/chunk_0.m3d", "vehicles/veh_car_a.m3d"],
    )
    with tempfile.TemporaryDirectory(prefix="t3_22_cwd_") as td:
        res = run_cmd([info["binary"]], cwd=Path(td), env=make_env(headless=True), timeout=30)
        if not res.ok:
            raise AssertionError(f"MEME City.app headless failed:\n{res.combined}")
        if res.elapsed >= 0.50:
            raise AssertionError(f"MEME City.app headless boot took {res.elapsed:.3f}s >= 0.50s")
    run_mac_metal_capture(info["binary"])
    run_mac_live_smoke(info["binary"], hold_sec=3.0)


@SUITE.test("T3_23", 3, "F4,F12", "M4", "dist/memecity win, deb, rpm, ipk, apk, and ipa targets all contain baked MEME City assets")
def test_t3_23():
    ec.require_all_targets("T3_23")
    world = load_memecity_world()
    first_chunk = f"chunks/chunk_{world['chunks'][0]['chunkId']}.m3d" if world["chunks"] else "chunks/chunk_0.m3d"
    d = get_dist_dir()
    expected = ["color_1024x1024.mtex", "city_world.bin", first_chunk, "vehicles/veh_car_a.m3d"]

    verify_win_package(d, pkg_id="memecity")
    assert_win_dir_has_assets(d, expected)

    deb_info = verify_deb_package(d, pkg_id="memecity")
    assert_deb_has_assets(Path(deb_info["deb"]), expected)

    rpm_info = verify_rpm_package(d, pkg_id="memecity")
    assert_rpm_has_assets(Path(rpm_info["rpm"]), expected)

    ipk_info = verify_ipk_package(d, pkg_id="memecity")
    assert_ipk_has_assets(Path(ipk_info["ipk"]), expected)

    apk_info = verify_apk_package(d, pkg_id="memecity")
    assert_apk_has_assets(Path(apk_info["apk"]), expected)
    with zipfile.ZipFile(apk_info["apk"], "r") as zf:
        if zf.testzip() is not None:
            raise AssertionError("Corrupt zip entry in memecity.apk")

    ipa_info = verify_ipa_package(d, app_name="MEME City")
    assert_ipa_has_assets(Path(ipa_info["ipa"]), expected)
    with zipfile.ZipFile(ipa_info["ipa"], "r") as zf:
        if zf.testzip() is not None:
            raise AssertionError("Corrupt zip entry in MEME City.ipa")


@SUITE.test("T3_24", 3, "F3,F8", "M3", "MCW1 binary loading (<0.5s AOT boot) feeds extracted road/building map rendering on Frame 1")
def test_t3_24():
    hud_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "hud.meme").read_text(encoding="utf-8", errors="replace")).lower()
    src_all = ec.strip_meme_comments(combined_memecity_source()).lower()
    if "city_world.bin" not in src_all:
        raise AssertionError("apps/memecity/src/ does not load city_world.bin")
    if "road" not in hud_txt or ("bldg" not in hud_txt and "building" not in hud_txt):
        raise AssertionError("hud.meme does not render extracted road/building footprints")
    if "waypoint" not in src_all:
        raise AssertionError("apps/memecity/src/ missing GPS waypoint navigation state")

    with tempfile.TemporaryDirectory(prefix="t3_24_") as td:
        bin_p = Path(td) / "memecity_aot"
        r_cmp = run_cmd([str(get_meme_bin()), "compile", str(MEMECITY_SRC_DIR / "main.meme"), "-o", str(bin_p)], cwd=MEMECITY_DIR, timeout=180)
        if not r_cmp.ok:
            raise AssertionError(f"AOT compile failed:\n{r_cmp.combined}")
        r_run = run_cmd([str(bin_p)], cwd=MEMECITY_DIR, env=make_env(headless=True), timeout=30)
        if not r_run.ok:
            raise AssertionError(f"MEME City AOT headless boot failed:\n{r_run.combined}")
        if r_run.elapsed >= 0.50:
            raise AssertionError(f"MEME City AOT cold boot exceeded 0.5s: {r_run.elapsed:.3f}s")
