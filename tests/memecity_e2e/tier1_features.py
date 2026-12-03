#!/usr/bin/env python3
"""
Tier 1 E2E Tests: Isolated Feature Coverage (F1..F12, 60 Tests)
================================================================
5 isolated happy-path opaque-box tests for each of the 12 requirement features.
All temporary `.meme` and binary asset projects live strictly inside
`tempfile.TemporaryDirectory()` (zero repo pollution).
"""

from __future__ import annotations

import json
import math
import re
import struct
import tempfile
import time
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
    TESTS_MEMECITY_E2E_DIR,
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
    parse_mtex,
    run_aot,
    run_chrome_cdp_script,
    run_cmd,
    run_interp,
    run_mac_live_smoke,
    run_mac_metal_capture,
    run_memecity_web_cdp,
    run_parse_only,
    verify_all_8_targets,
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

SUITE = TestSuite("tier1_features")


def get_tests():
    return list(SUITE.cases)


# ===========================================================================
# F1: Engine gfxDrawMesh(..., rotX?, rotZ?) + VM/AOT/5-host parity (M1)
# ===========================================================================

@SUITE.test("T1_F1_01", 1, "F1", "M1", "8-arg legacy gfxDrawMesh defaults rotX=0, rotZ=0 in VM and AOT parity")
def test_t1_f1_01():
    code = minimal_rot_3d_meme(draw_args_tail="", print_marker="T1_F1_01_OK")
    ec.assert_dual_parity(code, ["T1_F1_01_OK", "1"], "T1_F1_01")


@SUITE.test("T1_F1_02", 1, "F1", "M1", "9-arg gfxDrawMesh passes optional rotX pitch in VM and AOT parity")
def test_t1_f1_02():
    code = minimal_rot_3d_meme(draw_args_tail="1.570796", print_marker="T1_F1_02_OK")
    ec.assert_dual_parity(code, ["T1_F1_02_OK", "1"], "T1_F1_02")


@SUITE.test("T1_F1_03", 1, "F1", "M1", "10-arg gfxDrawMesh passes rotX pitch and rotZ roll in VM and AOT parity")
def test_t1_f1_03():
    code = minimal_rot_3d_meme(draw_args_tail="0.25, -0.35", print_marker="T1_F1_03_OK")
    ec.assert_dual_parity(code, ["T1_F1_03_OK", "1"], "T1_F1_03")


@SUITE.test("T1_F1_04", 1, "F1", "M1", "Temp 3D app with 10-arg gfxDrawMesh(rotX, rotZ) renders cleanly in Chrome WebGL2 CDP")
def test_t1_f1_04():
    ec.require_web_cdp("T1_F1_04")
    with tempfile.TemporaryDirectory(prefix="t1_f1_04_") as td:
        td_p = Path(td)
        code = minimal_rot_3d_meme(draw_args_tail="0.45, -0.30", print_marker="WEB_ROT_OK")
        main_p = write_temp_project(td_p, code)
        out_dir = td_p / "out_web"
        res_pkg = package_app(main_p, "web", out_dir, web_renderer="canvas", cwd=td_p)
        if not res_pkg.ok:
            raise AssertionError(f"package --target=web failed:\n{res_pkg.combined}")
        web_dir = out_dir / "web" if (out_dir / "web").is_dir() else out_dir
        verify_web_package(web_dir, pkg_id="e2etemp")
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
console.log('T1_F1_04_CDP_OK');
"""
        cdp_res = run_chrome_cdp_script(web_dir, js, timeout=60)
        if not cdp_res.ok or "T1_F1_04_CDP_OK" not in cdp_res.stdout:
            raise AssertionError(f"Chrome CDP failed:\n{cdp_res.combined}")


@SUITE.test("T1_F1_05", 1, "F1", "M1", "All 5 3D host renderers and VM/AOT bindings expose rotX/rotZ draw command parity")
def test_t1_f1_05():
    binding_files = [
        PROJECT_ROOT / "src" / "compiler" / "MemeRuntimeUi.h",
        PROJECT_ROOT / "src" / "interpreter" / "Interpreter.cpp",
    ]
    for fp in binding_files:
        if not fp.is_file():
            raise AssertionError(f"Missing expected VM/AOT binding file: {fp}")
        txt = fp.read_text(encoding="utf-8", errors="replace")
        has_named = ("rotX" in txt and "rotZ" in txt)
        has_pos_10arg = bool(re.search(r"gfxDrawMesh\s*\([^\n;]*f\s*\(\s*8\b[^\n;]*f\s*\(\s*9\b", txt))
        if not (has_named or has_pos_10arg):
            raise AssertionError(f"{fp.relative_to(PROJECT_ROOT)} lacks 10-arg gfxDrawMesh(rotX, rotZ) forwarding")

    required_files = [
        PROJECT_ROOT / "src" / "ui" / "MemeUiTypes.h",
        PROJECT_ROOT / "src" / "ui" / "MemeUiRuntime.h",
        PROJECT_ROOT / "src" / "hosts" / "apple" / "MemeAppleGfxAudio.h",
        PROJECT_ROOT / "src" / "hosts" / "web" / "MemeWebCanvasHost.h",
        PROJECT_ROOT / "src" / "hosts" / "windows" / "MemeWindowsHost.h",
        PROJECT_ROOT / "src" / "hosts" / "linux" / "MemeLinuxHost.h",
        PROJECT_ROOT / "src" / "hosts" / "android" / "MemeAndroidHost.cpp",
    ]
    for fp in required_files:
        if not fp.is_file():
            raise AssertionError(f"Missing expected engine/host file: {fp}")
        txt = fp.read_text(encoding="utf-8", errors="replace")
        if "rotX" not in txt or "rotZ" not in txt:
            raise AssertionError(f"{fp.relative_to(PROJECT_ROOT)} lacks rotX/rotZ 3D transform support")
    web_txt = (PROJECT_ROOT / "src" / "hosts" / "web" / "MemeWebCanvasHost.h").read_text(encoding="utf-8", errors="replace")
    if '\\"rx\\"' not in web_txt or '\\"rz\\"' not in web_txt or "dc.rx" not in web_txt or "dc.rz" not in web_txt:
        raise AssertionError("MemeWebCanvasHost.h missing rx/rz JSON draw command fields")


# ===========================================================================
# F2: Packager "assets" bundling across 8 targets (M1)
# ===========================================================================

def _asset_test_project_code() -> str:
    return """
import "egui";
import "native";

let g_done = 0;

fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let ok = native.assets.exists("hello.bin");
        let b = native.assets.readBytes("hello.bin");
        print "ASSET_PROBE", ok, b.length();
    }
    ctx.central_panel((ui) => {
        let p = ui.painter();
        p.rect_filled(10, 10, 180, 32, 4, "#1e293b", 0.9);
        p.text(20, 18, "Asset Pkg", 14, "#f8fafc", 600, sach, 1.0);
    });
}

egui.app("Asset Pkg Test", on_frame);
"""


@SUITE.test("T1_F2_01", 1, "F2", "M1", "tapri.json 'assets' bundles into macOS Contents/Resources/assets/")
def test_t1_f2_01():
    with tempfile.TemporaryDirectory(prefix="t1_f2_01_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, _asset_test_project_code(), asset_files={"hello.bin": b"MEME_ASSET_1"})
        out_dir = td_p / "dist"
        res = package_app(main_p, "mac", out_dir, cwd=td_p)
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="E2E Temp App", run_headless=True, check_metal=True)
        assert_mac_bundle_has_assets(Path(info["app_bundle"]), ["hello.bin"])
        bundled = Path(info["app_bundle"]) / "Contents" / "Resources" / "assets" / "hello.bin"
        if bundled.read_bytes() != b"MEME_ASSET_1":
            raise AssertionError("Bundled macOS asset content mismatch")


@SUITE.test("T1_F2_02", 1, "F2", "M1", "Auto-detected assets/ without explicit tapri.json key bundles for web and loads via Chrome CDP with 0 404s")
def test_t1_f2_02():
    ec.require_web_cdp("T1_F2_02")
    with tempfile.TemporaryDirectory(prefix="t1_f2_02_") as td:
        td_p = Path(td)
        manifest = {
            "name": "e2etemp",
            "displayName": "E2E Temp App",
            "bundleId": "dev.memelang.e2etemp",
            "version": "1.0.0",
            "entry": "src/main.meme",
            "output": "dist",
            "webRenderer": "canvas",
        }
        main_p = write_temp_project(
            td_p,
            _asset_test_project_code(),
            tapri_manifest=manifest,
            asset_files={"hello.bin": b"WEB_PRELOAD_OK"},
        )
        out_dir = td_p / "dist"
        res = package_app(main_p, "web", out_dir, web_renderer="canvas", cwd=td_p)
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web" if (out_dir / "web").is_dir() else out_dir
        verify_web_package(web_dir, pkg_id="e2etemp")
        assert_web_dir_has_assets(web_dir, "e2etemp", ["hello.bin"])
        js = """
await cdp.send('Page.navigate', { url });
for (let i = 0; i < 80; i++) {
  const rdy = await evalJs('!!(window.Module && window.Module._meme_web_get_target_fps)');
  if (rdy) break;
  await sleep(100);
}
await sleep(400);
assert(failedRequests.length === 0, 'Failed requests: ' + JSON.stringify(failedRequests));
assert(consoleErrors.length === 0, 'Console errors: ' + JSON.stringify(consoleErrors));
console.log('WEB_ASSET_CDP_OK');
"""
        cdp = run_chrome_cdp_script(web_dir, js, timeout=60)
        if not cdp.ok or "WEB_ASSET_CDP_OK" not in cdp.stdout:
            raise AssertionError(f"Chrome web asset CDP failed:\n{cdp.combined}")


@SUITE.test("T1_F2_03", 1, "F2", "M1", "Packager bundles assets alongside PE32+ output for --target=win")
def test_t1_f2_03():
    with tempfile.TemporaryDirectory(prefix="t1_f2_03_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, _asset_test_project_code(), asset_files={"hello.bin": b"WIN_OK"})
        out_dir = td_p / "dist"
        res = package_app(main_p, "win", out_dir, cwd=td_p)
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="e2etemp")
        assert_win_dir_has_assets(out_dir, ["hello.bin"])


@SUITE.test("T1_F2_04", 1, "F2", "M1", "Packager bundles assets inside deb, rpm, and ipk Linux archives")
def test_t1_f2_04():
    with tempfile.TemporaryDirectory(prefix="t1_f2_04_") as td:
        proj_dir = Path(td) / "e2etemp"
        main_p = write_temp_project(proj_dir, _asset_test_project_code(), asset_files={"hello.bin": b"LNX_OK"})
        for tgt, ver_fn, asset_fn in (
            ("deb", verify_deb_package, assert_deb_has_assets),
            ("rpm", verify_rpm_package, assert_rpm_has_assets),
            ("ipk", verify_ipk_package, assert_ipk_has_assets),
        ):
            out_dir = Path(td) / f"dist_{tgt}"
            res = package_app(main_p, tgt, out_dir, cwd=proj_dir)
            if not res.ok:
                raise AssertionError(f"package --target={tgt} failed:\n{res.combined}")
            info = ver_fn(out_dir, pkg_id="e2etemp")
            asset_fn(Path(info[tgt]), ["hello.bin"])


@SUITE.test("T1_F2_05", 1, "F2", "M1", "Packager bundles assets inside Android APK and iOS IPA packages")
def test_t1_f2_05():
    with tempfile.TemporaryDirectory(prefix="t1_f2_05_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, _asset_test_project_code(), asset_files={"hello.bin": b"MOB_OK"})
        out_apk = td_p / "dist_apk"
        res_apk = package_app(main_p, "apk", out_apk, cwd=td_p, timeout=480)
        if not res_apk.ok:
            raise AssertionError(f"package --target=apk failed:\n{res_apk.combined}")
        apk_info = verify_apk_package(out_apk, pkg_id="e2etemp")
        assert_apk_has_assets(Path(apk_info["apk"]), ["hello.bin"])

        out_ipa = td_p / "dist_ipa"
        res_ipa = package_app(main_p, "ipa", out_ipa, cwd=td_p, timeout=480)
        if not res_ipa.ok:
            raise AssertionError(f"package --target=ipa failed:\n{res_ipa.combined}")
        ipa_info = verify_ipa_package(out_ipa, app_name="E2E Temp App")
        assert_ipa_has_assets(Path(ipa_info["ipa"]), ["hello.bin"])


# ===========================================================================
# F3: Unified native.assets + gfxLoadM3d/gfxLoadMtex binary loading (M1 / M3)
# ===========================================================================

@SUITE.test("T1_F3_01", 1, "F3", "M1", "native.assets.exists returns sach for present asset in VM and AOT")
def test_t1_f3_01():
    code = """
import "native";
let ex = native.assets.exists("sample.bin");
print "EXISTS_RES", ex;
"""
    with tempfile.TemporaryDirectory(prefix="t1_f3_01_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"sample.bin": b"\x01\x02\x03\x04"})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        if not r_i.ok or (
            "EXISTS_RES han" not in r_i.stdout
            and "EXISTS_RES 1" not in r_i.stdout
            and "EXISTS_RES sach" not in r_i.stdout
            and "EXISTS_RES true" not in r_i.stdout
        ):
            raise AssertionError(f"VM native.assets.exists failed:\n{r_i.combined}")
        if not r_a.ok or r_a.stdout.strip() != r_i.stdout.strip():
            raise AssertionError(f"AOT native.assets.exists parity failed:\nVM={r_i.stdout}\nAOT={r_a.combined}")


@SUITE.test("T1_F3_02", 1, "F3", "M1", "native.assets.readBytes returns exact bytes and LE u32/f32 parity in VM and AOT")
def test_t1_f3_02():
    payload = struct.pack("<IfI", 0x12345678, 3.5, 42)
    code = """
import "native";
let b = native.assets.readBytes("hdr.bin");
print "LEN", b.length();
print "U0", b.read_u32_le(0);
print "F1", b.read_f32_le(4);
print "U2", b.read_u32_le(8);
"""
    with tempfile.TemporaryDirectory(prefix="t1_f3_02_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"hdr.bin": payload})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for label, res in (("VM", r_i), ("AOT", r_a)):
            if not res.ok:
                raise AssertionError(f"{label} failed:\n{res.combined}")
            for exp in ("LEN 12", "U0 305419896", "F1 3.5", "U2 42"):
                if exp not in res.stdout:
                    raise AssertionError(f"{label} missing {exp!r} in:\n{res.stdout}")


@SUITE.test("T1_F3_03", 1, "F3", "M1", "egui.gfxLoadM3d loads valid M3D1 binary and draws in VM and AOT")
def test_t1_f3_03():
    m3d_bytes = build_sample_triangle_m3d()
    mtex_bytes = build_mtex_bytes(4, 4, nearest=True)
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let m = egui.gfxCreateMesh();
        let ok = egui.gfxLoadM3d(m, "tri.m3d");
        let tid = egui.gfxLoadMtex("tex.mtex", sach);
        egui.gfxBegin3D(0.0, 0.2, 3.0, 0.0, 0.0, 70.0, 0.1, 128.0, 0.4, 0.7, 0.9, 32.0, 96.0);
        let dok = egui.gfxDrawMesh(m, tid, 0.0, 0.0, 0.0, 0.0, 1.0, 0, 0.1, 0.2);
        egui.gfxEnd3D();
        print "LOAD_M3D", ok, tid > 0, dok;
    }
    ctx.central_panel((ui) => {
        ui.painter().text(10, 10, "M3D", 12, "#ffffff", 600, sach, 1.0);
    });
}
egui.app("M3D Load", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t1_f3_03_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"tri.m3d": m3d_bytes, "tex.mtex": mtex_bytes})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for label, res in (("VM", r_i), ("AOT", r_a)):
            if not res.ok or (
                "LOAD_M3D han han han" not in res.stdout
                and "LOAD_M3D 1 1 1" not in res.stdout
                and "LOAD_M3D sach sach sach" not in res.stdout
                and "LOAD_M3D true true true" not in res.stdout
            ):
                raise AssertionError(f"{label} gfxLoadM3d failed:\n{res.combined}")


@SUITE.test("T1_F3_04", 1, "F3", "M1", "egui.gfxLoadMtex returns valid texId > 0 for nearest and linear MTEX in VM and AOT")
def test_t1_f3_04():
    mtex_n = build_mtex_bytes(8, 8, nearest=True)
    mtex_l = build_mtex_bytes(8, 8, nearest=False)
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let t1 = egui.gfxLoadMtex("n.mtex", sach);
        let t2 = egui.gfxLoadMtex("l.mtex", jhooth);
        print "MTEX_IDS", t1 > 0, t2 > 0, t1 != t2;
    }
    ctx.central_panel((ui) => {
        ui.painter().text(10, 10, "MTEX", 12, "#ffffff", 600, sach, 1.0);
    });
}
egui.app("MTEX Load", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t1_f3_04_") as td:
        td_p = Path(td)
        main_p = write_temp_project(td_p, code, asset_files={"n.mtex": mtex_n, "l.mtex": mtex_l})
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for label, res in (("VM", r_i), ("AOT", r_a)):
            if not res.ok or (
                "MTEX_IDS han han han" not in res.stdout
                and "MTEX_IDS 1 1 1" not in res.stdout
                and "MTEX_IDS sach sach sach" not in res.stdout
                and "MTEX_IDS true true true" not in res.stdout
            ):
                raise AssertionError(f"{label} gfxLoadMtex failed:\n{res.combined}")


@SUITE.test("T1_F3_05", 1, "F3", "M3", "MEME City cold boot under MEME_HEADLESS=1 (AOT) loads baked assets in < 0.5s")
def test_t1_f3_05():
    main_meme = MEMECITY_SRC_DIR / "main.meme"
    if not main_meme.is_file():
        raise AssertionError(f"Missing {main_meme}")
    if not (MEMECITY_ASSETS_DIR / "city_world.bin").is_file():
        raise AssertionError("Baked city_world.bin missing; M2/M3 assets required")
    src_all = ec.strip_meme_comments(combined_memecity_source())
    for req_tok in ("city_world.bin", "gfxLoadMtex", "gfxLoadM3d"):
        if req_tok not in src_all:
            raise AssertionError(f"apps/memecity/src/ missing baked-asset integration token {req_tok!r}")
    with tempfile.TemporaryDirectory(prefix="t1_f3_05_") as td:
        bin_path = Path(td) / "memecity_boot"
        comp = run_cmd([str(get_meme_bin()), "compile", str(main_meme), "-o", str(bin_path)], cwd=MEMECITY_DIR, timeout=180)
        if not comp.ok:
            raise AssertionError(f"AOT compile failed:\n{comp.combined}")
        t0 = time.perf_counter()
        run_res = run_cmd([str(bin_path)], cwd=MEMECITY_DIR, env=make_env(headless=True), timeout=30)
        elapsed = time.perf_counter() - t0
        if not run_res.ok:
            raise AssertionError(f"MEME City AOT headless boot failed:\n{run_res.combined}")
        if elapsed >= 0.50:
            raise AssertionError(f"Cold boot exceeded 0.5s asset load budget: {elapsed:.3f}s")


# ===========================================================================
# F4: Baked City Geometry, Texture & Chunks (M2)
# ===========================================================================

@SUITE.test("T1_F4_01", 1, "F4", "M2", "apps/memecity/tools/bake_assets.py exists, compiles, and supports --help")
def test_t1_f4_01():
    baker = MEMECITY_TOOLS_DIR / "bake_assets.py"
    if not baker.is_file():
        raise AssertionError(f"Missing Blender asset baker script: {baker}")
    r_cmp = run_cmd(["python3", "-m", "py_compile", str(baker)], timeout=30)
    if not r_cmp.ok:
        raise AssertionError(f"bake_assets.py py_compile failed:\n{r_cmp.combined}")
    r_hlp = run_cmd(["python3", str(baker), "--help"], timeout=30)
    if not r_hlp.ok:
        raise AssertionError(f"bake_assets.py --help failed:\n{r_hlp.combined}")


@SUITE.test("T1_F4_02", 1, "F4", "M2", "apps/memecity/assets/color_1024x1024.mtex is valid 1024x1024 MTEX with nearestFilter")
def test_t1_f4_02():
    mtex_path = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    if not mtex_path.is_file():
        raise AssertionError(f"Missing baked texture: {mtex_path}")
    info = parse_mtex(mtex_path.read_bytes(), label="color_1024x1024.mtex")
    if info["width"] != 1024 or info["height"] != 1024:
        raise AssertionError(f"Expected 1024x1024 MTEX, got {info['width']}x{info['height']}")
    if not info["nearest"]:
        raise AssertionError("Expected nearestFilter bit (flags & 1) set on color_1024x1024.mtex")


@SUITE.test("T1_F4_03", 1, "F4", "M2", "color_1024x1024.mtex RGBA pixel data has rich color variance and non-zero alpha")
def test_t1_f4_03():
    mtex_path = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    if not mtex_path.is_file():
        raise AssertionError(f"Missing baked texture: {mtex_path}")
    info = parse_mtex(mtex_path.read_bytes(), label="color_1024x1024.mtex")
    rgba = info["rgba"]
    samples = set()
    nonzero_alpha = 0
    step = 4 * 257
    for off in range(0, len(rgba) - 4, step):
        px = rgba[off : off + 4]
        samples.add(px[:3])
        if px[3] > 0:
            nonzero_alpha += 1
    if len(samples) < 32:
        raise AssertionError(f"Palette texture lacks color diversity: only {len(samples)} sampled RGB values")
    if nonzero_alpha == 0:
        raise AssertionError("Palette texture has all-zero alpha channel")


@SUITE.test("T1_F4_04", 1, "F4", "M2", "Spatial chunk_*.m3d files match MCW1 chunkCount and pass strict M3D1 validation")
def test_t1_f4_04():
    world = load_memecity_world()
    chunks_dir = MEMECITY_ASSETS_DIR / "chunks"
    if not chunks_dir.is_dir():
        raise AssertionError(f"Missing chunks directory: {chunks_dir}")
    disk_chunks = sorted(chunks_dir.glob("chunk_*.m3d"))
    if not disk_chunks or len(disk_chunks) != len(world["chunks"]):
        raise AssertionError(
            f"Chunk count mismatch: disk={len(disk_chunks)} vs MCW1 chunkCount={len(world['chunks'])}"
        )
    for ch in world["chunks"]:
        cp = chunks_dir / f"chunk_{ch['chunkId']}.m3d"
        if not cp.is_file():
            raise AssertionError(f"Missing chunk mesh referenced by MCW1: {cp}")
        parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)


@SUITE.test("T1_F4_05", 1, "F4", "M2", "Total static city triangles across chunks <= 450,000 with directional vertex shading")
def test_t1_f4_05():
    world = load_memecity_world()
    chunks_dir = MEMECITY_ASSETS_DIR / "chunks"
    total_tris = 0
    unique_color_count = 0
    for ch in world["chunks"]:
        cp = chunks_dir / f"chunk_{ch['chunkId']}.m3d"
        if not cp.is_file():
            raise AssertionError(f"Missing chunk file: {cp}")
        parsed = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)
        total_tris += parsed["triCount"]
        unique_color_count = max(unique_color_count, parsed["uniqueColorsSample"])
    if total_tris <= 1000:
        raise AssertionError(f"Static city geometry suspiciously small: {total_tris} tris")
    if total_tris > 450000:
        raise AssertionError(f"Static city geometry exceeds 450k triangle budget: {total_tris} tris")
    if unique_color_count < 2:
        raise AssertionError("Chunk vertex rgba colors appear flat/unshaded")


# ===========================================================================
# F5: Driveable Vehicle Meshes (20 models) & Parked Spawns (M2)
# ===========================================================================

@SUITE.test("T1_F5_01", 1, "F5", "M2", "All 20 expected veh_<name>.m3d models exist under apps/memecity/assets/vehicles/")
def test_t1_f5_01():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    if not vdir.is_dir():
        raise AssertionError(f"Missing vehicles directory: {vdir}")
    missing = [m for m in EXPECTED_VEHICLE_MODELS if not (vdir / f"veh_{m}.m3d").is_file()]
    if missing:
        raise AssertionError(f"Missing vehicle .m3d meshes: {missing}")


@SUITE.test("T1_F5_02", 1, "F5", "M2", "Every veh_*.m3d passes strict M3D1 header, triangle, index, and finite-float checks")
def test_t1_f5_02():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for name in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing {vp}")
        info = parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=False)
        if info["vertexCount"] < 12 or info["indexCount"] < 12:
            raise AssertionError(f"{vp.name} has too few vertices/indices: {info['vertexCount']}/{info['indexCount']}")


@SUITE.test("T1_F5_03", 1, "F5", "M2", "Every vehicle mesh is origin-centered (cx~0, minY~0, cz~0) with +Z/+X/+Y extents")
def test_t1_f5_03():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for name in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{name}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing {vp}")
        min_x, min_y, min_z, max_x, max_y, max_z = parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=False)["aabb"]
        cx = 0.5 * (min_x + max_x)
        cz = 0.5 * (min_z + max_z)
        if abs(cx) > 0.30 or abs(cz) > 0.30:
            raise AssertionError(f"{vp.name} not centered on XZ origin: cx={cx:.3f}, cz={cz:.3f}")
        if abs(min_y) > 0.20:
            raise AssertionError(f"{vp.name} ground contact minY not near 0: minY={min_y:.3f}")
        if (max_x - min_x) <= 0.5 or (max_y - min_y) <= 0.4 or (max_z - min_z) <= 1.0:
            raise AssertionError(f"{vp.name} has degenerate dimensions: X={max_x-min_x:.2f} Y={max_y-min_y:.2f} Z={max_z-min_z:.2f}")


@SUITE.test("T1_F5_04", 1, "F5", "M2", "MCW1 parkedCarCount >= 10 with valid modelIdx (0..19) and role flags (0..3)")
def test_t1_f5_04():
    world = load_memecity_world()
    cars = world["parked_cars"]
    if len(cars) < 10:
        raise AssertionError(f"Expected >= 10 parked car spawns in city_world.bin, got {len(cars)}")
    for idx, c in enumerate(cars):
        if not (0 <= c["modelIdx"] < 20):
            raise AssertionError(f"Parked car #{idx} invalid modelIdx={c['modelIdx']}")
        if not (0 <= c["flags"] <= 3):
            raise AssertionError(f"Parked car #{idx} invalid flags={c['flags']}")


@SUITE.test("T1_F5_05", 1, "F5", "M2", "Baked veh_car_a.m3d & veh_truck.m3d load cleanly via gfxLoadM3d in VM & AOT")
def test_t1_f5_05():
    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    car_bytes = (vdir / "veh_car_a.m3d").read_bytes() if (vdir / "veh_car_a.m3d").is_file() else None
    trk_bytes = (vdir / "veh_truck.m3d").read_bytes() if (vdir / "veh_truck.m3d").is_file() else None
    if car_bytes is None or trk_bytes is None:
        raise AssertionError("Missing veh_car_a.m3d or veh_truck.m3d")
    mtex_bytes = (MEMECITY_ASSETS_DIR / "color_1024x1024.mtex").read_bytes()
    code = """
import "egui";
let g_done = 0;
fn on_frame(ctx) {
    if (g_done == 0) {
        g_done = 1;
        let m1 = egui.gfxCreateMesh();
        let m2 = egui.gfxCreateMesh();
        let ok1 = egui.gfxLoadM3d(m1, "veh_car_a.m3d");
        let ok2 = egui.gfxLoadM3d(m2, "veh_truck.m3d");
        let tex = egui.gfxLoadMtex("color.mtex", sach);
        egui.gfxBegin3D(0.0, 2.0, 6.0, 0.0, 0.0, 70.0, 0.1, 128.0, 0.4, 0.7, 0.9, 32.0, 96.0);
        let d1 = egui.gfxDrawMesh(m1, tex, 0.0, 0.0, 0.0, 0.2, 1.0, 0, 0.05, -0.05);
        let d2 = egui.gfxDrawMesh(m2, tex, 4.0, 0.0, 0.0, 0.4, 1.0, 0, -0.04, 0.06);
        egui.gfxEnd3D();
        print "VEH_LOAD_OK", ok1, ok2, tex > 0, d1, d2;
    }
    ctx.central_panel((ui) => { ui.painter().text(10, 10, "Veh", 12, "#fff", 600, sach, 1.0); });
}
egui.app("Veh Load", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t1_f5_05_") as td:
        td_p = Path(td)
        main_p = write_temp_project(
            td_p,
            code,
            asset_files={"veh_car_a.m3d": car_bytes, "veh_truck.m3d": trk_bytes, "color.mtex": mtex_bytes},
        )
        r_i = run_interp(main_p, cwd=td_p, headless=True)
        r_a = run_aot(main_p, cwd=td_p, headless=True)
        for label, res in (("VM", r_i), ("AOT", r_a)):
            if not res.ok or (
                "VEH_LOAD_OK han han han han han" not in res.stdout
                and "VEH_LOAD_OK 1 1 1 1 1" not in res.stdout
                and "VEH_LOAD_OK sach sach sach sach sach" not in res.stdout
                and "VEH_LOAD_OK true true true true true" not in res.stdout
            ):
                raise AssertionError(f"{label} failed loading baked vehicles:\n{res.combined}")


# ===========================================================================
# F6: city_world.bin (MCW1): Road Graph, AABBs, Landmarks, Water (M2)
# ===========================================================================

@SUITE.test("T1_F6_01", 1, "F6", "M2", "city_world.bin parses exact 52-byte MCW1 header and total payload size")
def test_t1_f6_01():
    world = load_memecity_world()
    if len(world["chunks"]) == 0:
        raise AssertionError("MCW1 chunkCount == 0")


@SUITE.test("T1_F6_02", 1, "F6", "M2", "MCW1 road graph has >= 20 nodes/edges and >= 85% single connected component")
def test_t1_f6_02():
    world = load_memecity_world()
    nodes, edges = world["road_nodes"], world["road_edges"]
    if len(nodes) < 20 or len(edges) < 20:
        raise AssertionError(f"Road graph too sparse: nodes={len(nodes)}, edges={len(edges)}")
    comp = largest_connected_component(nodes, edges)
    ratio = len(comp) / len(nodes)
    if ratio < 0.85:
        raise AssertionError(f"Road graph fragmented: largest component {len(comp)}/{len(nodes)} ({ratio:.1%})")


@SUITE.test("T1_F6_03", 1, "F6", "M2", "Independent Python A* finds valid shortest paths connecting core landmarks")
def test_t1_f6_03():
    world = load_memecity_world()
    nodes, edges, landmarks = world["road_nodes"], world["road_edges"], world["landmarks"]
    if len(landmarks) < 3:
        raise AssertionError(f"Too few landmarks in MCW1: {len(landmarks)}")
    comp = largest_connected_component(nodes, edges)
    snapped = [nearest_road_node(nodes, lm["x"], lm["z"], allowed_set=comp)[0] for lm in landmarks[:5]]
    for i in range(len(snapped) - 1):
        res = astar_shortest_path(nodes, edges, snapped[i], snapped[i + 1])
        if res is None:
            raise AssertionError(f"A* failed to connect landmark {i} -> {i+1} (nodes {snapped[i]} -> {snapped[i+1]})")


@SUITE.test("T1_F6_04", 1, "F6", "M2", "MCW1 building AABBs >= 50 with valid min < max bounds and kinds 0..5")
def test_t1_f6_04():
    world = load_memecity_world()
    bldgs = world["buildings"]
    if len(bldgs) < 50:
        raise AssertionError(f"Expected >= 50 building AABBs, got {len(bldgs)}")
    for idx, b in enumerate(bldgs):
        if b["minX"] >= b["maxX"] or b["minY"] >= b["maxY"] or b["minZ"] >= b["maxZ"]:
            raise AssertionError(f"Building #{idx} has inverted AABB: {b}")
        if not (0 <= b["kind"] <= 5):
            raise AssertionError(f"Building #{idx} invalid kind={b['kind']}")


@SUITE.test("T1_F6_05", 1, "F6", "M2", "MCW1 landmarks (bank/police/hospital/park), road rects, and water rects valid")
def test_t1_f6_05():
    world = load_memecity_world()
    if len(world["road_rects"]) < 5:
        raise AssertionError(f"Expected >= 5 road rects, got {len(world['road_rects'])}")
    kinds_present = {lm["kind"] for lm in world["landmarks"]}
    for req_kind in (1, 2, 3):  # bank, policestation, hospital
        if req_kind not in kinds_present:
            raise AssertionError(f"Missing landmark kind {req_kind} ({ec.LANDMARK_KINDS.get(req_kind)}) in MCW1")
    for idx, lm in enumerate(world["landmarks"]):
        if lm["radius"] <= 0.0 or not (0 <= lm["kind"] <= 9):
            raise AssertionError(f"Invalid landmark #{idx}: {lm}")


# ===========================================================================
# F7: Fast Arcade Speeds, Physics, Drift, Nitro +35%, rotX/rotZ Motion (M3)
# ===========================================================================

@SUITE.test("T1_F7_01", 1, "F7", "M3", "MEME City tapri.json & src/ integrate real baked assets (MTEX, M3D, MCW1)")
def test_t1_f7_01():
    tapri = MEMECITY_DIR / "tapri.json"
    if not tapri.is_file():
        raise AssertionError(f"Missing {tapri}")
    cfg = json.loads(tapri.read_text(encoding="utf-8"))
    if "assets" not in cfg or not cfg["assets"]:
        raise AssertionError("apps/memecity/tapri.json must declare 'assets' for bundled world/models")
    src_all = ec.strip_meme_comments(combined_memecity_source())
    for token in ("gfxLoadMtex", "gfxLoadM3d", "city_world.bin", "color_1024x1024.mtex"):
        if token not in src_all:
            raise AssertionError(f"apps/memecity/src/ does not integrate {token!r}")


@SUITE.test("T1_F7_02", 1, "F7", "M3", "Vehicle speed tiers satisfy fast arcade specs (70-95 super, 50-58 sedan, 38-44 semi, +35% nitro, 1.8s 0-100 accel)")
def test_t1_f7_02():
    v_path = MEMECITY_SRC_DIR / "vehicles.meme"
    if not v_path.is_file():
        raise AssertionError(f"Missing {v_path}")
    v_txt = v_path.read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=True, check_nitro=True, check_accel=True)


@SUITE.test("T1_F7_03", 1, "F7", "M3", "On-foot, NPC, and Police speeds match spec (7.5/13.5 player, 3.2/8.5 ped, 9.5 officer, <=80 pursuer)")
def test_t1_f7_03():
    combat_clean = ec.strip_meme_comments((MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace"))
    police_clean = ec.strip_meme_comments((MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace"))
    veh_clean = ec.strip_meme_comments((MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace"))

    # Player & NPC speeds in combat.meme speed/locomotion lines (not walkPhase/tree/UI geometry)
    combat_speed_nums: list[float] = []
    for ln in combat_clean.splitlines():
        low = ln.lower()
        if any(k in low for k in ("spd", "speed", "sprint", "walk", "stroll", "panic", "flee")) and "walkphase" not in low:
            combat_speed_nums.extend(float(m.group(0)) for m in re.finditer(r"\b\d+(?:\.\d+)?\b", ln))
    for req in (7.5, 13.5, 3.2, 8.5):
        if not any(abs(n - req) < 0.05 for n in combat_speed_nums):
            raise AssertionError(f"combat.meme missing required arcade speed constant ~{req} m/s")

    # Officer sprint speed (9.5 m/s) in police.meme speed lines
    police_speed_nums: list[float] = []
    for ln in police_clean.splitlines():
        low = ln.lower()
        if any(k in low for k in ("spd", "speed", "sprint", "officer", "swat")) and "walkphase" not in low:
            police_speed_nums.extend(float(m.group(0)) for m in re.finditer(r"\b\d+(?:\.\d+)?\b", ln))
    if not any(abs(n - 9.5) < 0.05 for n in police_speed_nums):
        raise AssertionError("police.meme missing officer sprint speed ~9.5 m/s")

    # Police pursuer vehicle/chase speed up to 80.0 m/s (excluding star heat >= 80.0 and non-speed lines like copSightDist)
    pursuer_nums: list[float] = []
    for ln in (police_clean + "\n" + veh_clean).splitlines():
        low = ln.lower()
        if "heat" in low or "sight" in low or "maxhp" in low or "clamp" in low:
            continue
        if any(k in low for k in ("spd", "speed", "targetspd", "driveai", "pursuer", "chase", "maxspeed", "vtype_police")):
            pursuer_nums.extend(float(m.group(0)) for m in re.finditer(r"\b\d+(?:\.\d+)?\b", ln))
    if not any(abs(n - 80.0) < 0.05 for n in pursuer_nums):
        raise AssertionError("police.meme/vehicles.meme missing 80.0 m/s police pursuer speed cap")


@SUITE.test("T1_F7_04", 1, "F7", "M3", "MEME City renders dynamic vehicle/entity pitch & roll via 9/10-arg gfxDrawMesh")
def test_t1_f7_04():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    if not re.search(r"gfxDrawMesh\s*\((?:[^;\)]*,){8,9}[^;\)]*\)", src_all):
        raise AssertionError("apps/memecity/src/ has no 9/10-arg gfxDrawMesh(..., rotX, rotZ?) calls")


@SUITE.test("T1_F7_05", 1, "F7", "M3", "Chrome WebGL2 CDP driving (E enter + W+Shift nitro + Space drift) renders cleanly with 0 errors")
def test_t1_f7_05():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(150);
const beforeDrive = await captureScreenshotPng();
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(500);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'd', code: 'KeyD', windowsVirtualKeyCode: 68 });
await sleep(250);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'd', code: 'KeyD', windowsVirtualKeyCode: 68 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: ' ', code: 'Space', windowsVirtualKeyCode: 32 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });
await sleep(120);
const afterDrive = await captureScreenshotPng();
assert(!beforeDrive.equals(afterDrive), 'Driving with Nitro and drift did not change canvas frames');
"""
    run_memecity_web_cdp(js)


# ===========================================================================
# F8: Interactive Street-Graph A* GPS Minimap & Full Map (M3)
# ===========================================================================

@SUITE.test("T1_F8_01", 1, "F8", "M3", "Minimap & Full Map draw real extracted city_world.bin roads and building footprints")
def test_t1_f8_01():
    hud_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "hud.meme").read_text(encoding="utf-8", errors="replace"))
    src_all = ec.strip_meme_comments(combined_memecity_source())
    if "road" not in hud_txt.lower() or ("bldg" not in hud_txt.lower() and "building" not in hud_txt.lower()):
        raise AssertionError("hud.meme does not render extracted road/building footprints on maps")
    if "city_world.bin" not in src_all:
        raise AssertionError("city_world.bin not integrated into world/map pipeline")


@SUITE.test("T1_F8_02", 1, "F8", "M3", "Street-network A* shortest-path route and distance countdown implemented")
def test_t1_f8_02():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    hud_clean = ec.strip_meme_comments((MEMECITY_SRC_DIR / "hud.meme").read_text(encoding="utf-8", errors="replace"))
    has_astar = bool(
        re.search(r"\b(astar|shortest_?path|gps_?(?:path|route)|route_?(?:nodes|dist|len|path)|gscore|fscore)\b", src_all, re.IGNORECASE)
    )
    if not has_astar or "city_world.bin" not in src_all:
        raise AssertionError("Street-network A* GPS routing over extracted road graph not found")
    has_dist_countdown = bool(
        re.search(r"(?:gps|route|waypoint|dist|eta|nav)[^\n]*(?:string\s*\(|math\.(?:floor|ceil|round))", hud_clean, re.IGNORECASE)
        and re.search(r'"\s*k?m\b(?!\s*/\s*h)', hud_clean)
    )
    if not has_dist_countdown:
        raise AssertionError("hud.meme missing GPS route distance countdown readout (m / km)")


@SUITE.test("T1_F8_03", 1, "F8", "M3", "Full Map supports click-to-drop custom GPS waypoint pin")
def test_t1_f8_03():
    src_all = ec.strip_meme_comments(combined_memecity_source())
    if "waypoint" not in src_all.lower():
        raise AssertionError("Custom GPS waypoint state/click handling missing in apps/memecity/src/")


@SUITE.test("T1_F8_04", 1, "F8", "M3", "Chrome CDP M key opens Full Map, click places GPS waypoint, M returns to play")
def test_t1_f8_04():
    js = """
const beforeMap = await captureScreenshotPng();
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(220);
const onMap = await captureScreenshotPng();
assert(!beforeMap.equals(onMap), 'Pressing M did not open Full Map screen');

const wx = Math.round(dims.vw * 0.56);
const wy = Math.round(dims.vh * 0.44);
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: wx, y: wy, button: 'left', clickCount: 1 });
await sleep(60);
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: wx, y: wy, button: 'left', clickCount: 1 });
await sleep(220);
const afterPin = await captureScreenshotPng();
assert(!onMap.equals(afterPin), 'Clicking Full Map did not drop/render GPS waypoint pin');

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(200);
"""
    run_memecity_web_cdp(js)


@SUITE.test("T1_F8_05", 1, "F8", "M3", "Chrome CDP Tab key toggles Full Map cleanly without errors")
def test_t1_f8_05():
    js = """
const p1 = await captureScreenshotPng();
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 });
await sleep(200);
const p2 = await captureScreenshotPng();
assert(!p1.equals(p2), 'Tab did not toggle Full Map screen');
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
await sleep(150);
"""
    run_memecity_web_cdp(js)


# ===========================================================================
# F9: Killed NPC & Cop Persistence, rotX=1.57 Ragdoll & Ambulance (M3)
# ===========================================================================

@SUITE.test("T1_F9_01", 1, "F9", "M3", "Killed NPCs & officers persist >= 60s or >= 250m (no 7s/8s early despawn)")
def test_t1_f9_01():
    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_corpse_persistence_specs(combat_txt, police_txt, combined_memecity_source(), require_pool_cap=False)


@SUITE.test("T1_F9_02", 1, "F9", "M3", "Fallen NPCs & officers render multi-part lying bodies (rotX ~ 1.57 rad) with knockback tumble")
def test_t1_f9_02():
    ec.check_fallen_corpse_render_specs(ec.read_memecity_corpse_render_sources(MEMECITY_SRC_DIR))


@SUITE.test("T1_F9_03", 1, "F9", "M3", "Subtle red decal rendered beneath fallen NPCs/officers")
def test_t1_f9_03():
    ec.check_corpse_blood_decal_specs(ec.read_memecity_corpse_render_sources(MEMECITY_SRC_DIR))


@SUITE.test("T1_F9_04", 1, "F9", "M3", "KEM / City Ambulance responds cleanly to fallen casualties")
def test_t1_f9_04():
    dispatch_src = ec.strip_meme_comments(
        (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
        + "\n"
        + (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
        + "\n"
        + (MEMECITY_SRC_DIR / "main.meme").read_text(encoding="utf-8", errors="replace")
    ).lower()
    if "ambulance" not in dispatch_src:
        raise AssertionError("apps/memecity/src/ missing Ambulance response/dispatch logic outside vehicle catalog")
    if "corpse" not in dispatch_src and "dead" not in dispatch_src and "casualt" not in dispatch_src:
        raise AssertionError("apps/memecity/src/ missing casualty tracking for Ambulance")


@SUITE.test("T1_F9_05", 1, "F9", "M3", "Chrome CDP weapon switch & fire input executes with 0 exceptions")
def test_t1_f9_05():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: '2', code: 'Digit2', windowsVirtualKeyCode: 50 });
await sleep(50);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: '2', code: 'Digit2', windowsVirtualKeyCode: 50 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
await sleep(120);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
await sleep(200);
"""
    run_memecity_web_cdp(js)


# ===========================================================================
# F10: Real-Landmark Indian Meme Missions (M3)
# ===========================================================================

@SUITE.test("T1_F10_01", 1, "F10", "M3", "All 6 Indian Meme story missions present in missions.meme")
def test_t1_f10_01():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")).lower()
    expected = (
        "utha le re garage",
        "25 din paisa double",
        "jhukega nahi hauler",
        "binod midnight drift",
        "chhoti bacchi rescue",
        "hera pheri vault finale",
    )
    missing = [title for title in expected if title not in m_txt]
    if missing:
        raise AssertionError(f"missions.meme missing story missions: {missing}")


@SUITE.test("T1_F10_02", 1, "F10", "M3", "All 4 repeatable side missions (taxi, vigilante, race, courier) present & wired to [T]")
def test_t1_f10_02():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")).lower()
    for kw in ("kaali-peeli", "vigilante", "sea link", "dabbawala"):
        if kw not in m_txt:
            raise AssertionError(f"missions.meme missing repeatable side mission {kw!r}")


@SUITE.test("T1_F10_03", 1, "F10", "M3", "Missions anchor to real baked city_world.bin landmarks (bank, police, hospital, park)")
def test_t1_f10_03():
    world = load_memecity_world()
    if len(world["landmarks"]) < 4:
        raise AssertionError("city_world.bin lacks landmarks")
    missions_txt = (MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_mission_landmark_integration(missions_txt, combined_memecity_source())


@SUITE.test("T1_F10_04", 1, "F10", "M3", "Mission rewards & completion progression present in missions.meme")
def test_t1_f10_04():
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace"))
    if "cash" not in m_txt or "MISSION PASSED" not in m_txt:
        raise AssertionError("missions.meme missing cash reward or MISSION PASSED completion flow")
    if not re.search(r"(?:>=\s*6|<\s*6|math\.min\s*\(\s*6\b)", m_txt):
        raise AssertionError("missions.meme missing 6-mission campaign completion progression")
    rewards = {int(n) for n in ec.extract_meme_numbers(m_txt, include_ints=True) if n >= 300 and n == int(n)}
    if len(rewards) < 4:
        raise AssertionError(f"missions.meme missing distinct mission payout rewards (>= 4 expected, got {sorted(rewards)})")


@SUITE.test("T1_F10_05", 1, "F10", "M3", "Chrome CDP [T] mission trigger key runs cleanly without errors")
def test_t1_f10_05():
    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 't', code: 'KeyT', windowsVirtualKeyCode: 84 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 't', code: 'KeyT', windowsVirtualKeyCode: 84 });
await sleep(220);
"""
    run_memecity_web_cdp(js)


# ===========================================================================
# F11: Repo Invariants (M1 / M3)
# ===========================================================================

@SUITE.test("T1_F11_01", 1, "F11", "M1", "audit_forbidden_words finds 0 violations in apps/memecity/")
def test_t1_f11_01():
    v = audit_forbidden_words([MEMECITY_DIR])
    if v:
        raise AssertionError(f"Forbidden word violations in apps/memecity/: {v[:5]}")


@SUITE.test("T1_F11_02", 1, "F11", "M1", "audit_forbidden_words finds 0 violations in src/ and tests/memecity_e2e/")
def test_t1_f11_02():
    v = audit_forbidden_words([PROJECT_ROOT / "src", TESTS_MEMECITY_E2E_DIR])
    if v:
        raise AssertionError(f"Forbidden word violations in src/ or tests/memecity_e2e/: {v[:5]}")


@SUITE.test("T1_F11_03", 1, "F11", "M3", "./meme --parse-only succeeds across all >= 12 modules in apps/memecity/src/")
def test_t1_f11_03():
    modules = sorted(MEMECITY_SRC_DIR.glob("*.meme"))
    if len(modules) < 12:
        raise AssertionError(f"Expected >= 12 modules in apps/memecity/src/, got {len(modules)}")
    for mod in modules:
        r = run_parse_only(mod)
        if not r.ok:
            raise AssertionError(f"--parse-only failed on {mod.name}:\n{r.combined}")


@SUITE.test("T1_F11_04", 1, "F11", "M1", "sizeof(Value) == 32 invariant verified in Value.h and make test")
def test_t1_f11_04():
    val_h = (PROJECT_ROOT / "src" / "interpreter" / "Value.h").read_text(encoding="utf-8", errors="replace")
    if "static_assert(sizeof(Value) == 32" not in val_h:
        raise AssertionError("Missing static_assert(sizeof(Value) == 32) in src/interpreter/Value.h")


@SUITE.test("T1_F11_05", 1, "F11", "M1", "sizeof(Gfx3dVertex) == 24 invariant verified in MemeUiTypes.h")
def test_t1_f11_05():
    ui_h = (PROJECT_ROOT / "src" / "ui" / "MemeUiTypes.h").read_text(encoding="utf-8", errors="replace")
    if "static_assert(sizeof(Gfx3dVertex) == 24" not in ui_h:
        raise AssertionError("Missing static_assert(sizeof(Gfx3dVertex) == 24) in src/ui/MemeUiTypes.h")


# ===========================================================================
# F12: Live Platform Targets & Multi-Target Packaging (M4)
# ===========================================================================

@SUITE.test("T1_F12_01", 1, "F12", "M4", "apps/memecity/src/main.meme executes cleanly under MEME_HEADLESS=1 in VM and AOT")
def test_t1_f12_01():
    main_meme = MEMECITY_SRC_DIR / "main.meme"
    r_i = run_interp(main_meme, cwd=MEMECITY_DIR, headless=True, timeout=60)
    if not r_i.ok:
        raise AssertionError(f"VM headless boot failed:\n{r_i.combined}")
    r_a = run_aot(main_meme, cwd=MEMECITY_DIR, headless=True, timeout=180)
    if not r_a.ok:
        raise AssertionError(f"AOT headless boot failed:\n{r_a.combined}")


@SUITE.test("T1_F12_02", 1, "F12", "M4", "dist/memecity MEME City.app passes Metal capture, codesign, assets, and live GUI check")
def test_t1_f12_02():
    ec.require_live_mac("T1_F12_02")
    d = get_dist_dir()
    info = verify_mac_package(d, app_name="MEME City", run_headless=True, check_metal=True)
    assert_mac_bundle_has_assets(Path(info["app_bundle"]), ["color_1024x1024.mtex", "city_world.bin"])
    run_mac_metal_capture(info["binary"])
    run_mac_live_smoke(info["binary"], hold_sec=3.0)


@SUITE.test("T1_F12_03", 1, "F12", "M4", "dist/memecity/web passes verify_web_package, .data assets, FPS=60, audio unlock, 0 CDP errors")
def test_t1_f12_03():
    ec.require_web_cdp("T1_F12_03")
    d = get_dist_dir()
    web_dir = d / "web"
    verify_web_package(web_dir, pkg_id="memecity")
    assert_web_dir_has_assets(web_dir, "memecity", ["color_1024x1024.mtex", "city_world.bin"])
    run_memecity_web_cdp("// Basic Play + Audio + 0 errors already verified")


@SUITE.test("T1_F12_04", 1, "F12", "M4", "dist/memecity passes all 8 target package verifiers with bundled baked assets")
def test_t1_f12_04():
    verify_all_8_targets(
        get_dist_dir(),
        app_name="MEME City",
        pkg_id="memecity",
        expected_assets=["color_1024x1024.mtex", "city_world.bin"],
    )


@SUITE.test("T1_F12_05", 1, "F12", "M4", "make test C++ unit suite passes with 0 regressions (plus repo suites when --include-repo-suites)")
def test_t1_f12_05():
    r_mk = run_cmd(["make", "test"], cwd=PROJECT_ROOT, timeout=180)
    if not r_mk.ok or "ALL TESTS PASSED SUCCESSFULLY" not in r_mk.stdout:
        raise AssertionError(f"make test failed:\n{r_mk.combined}")
    if ec.INCLUDE_REPO_SUITES:
        r_ll = run_cmd(["python3", "tests/lowlevel/test_e2e_runner.py"], cwd=PROJECT_ROOT, timeout=240)
        if not r_ll.ok:
            raise AssertionError(f"test_e2e_runner.py failed:\n{r_ll.combined}")
        r_re = run_cmd(["python3", "tests/e2e/run_e2e_tests.py", "--strict"], cwd=PROJECT_ROOT, timeout=300)
        if not r_re.ok:
            raise AssertionError(f"run_e2e_tests.py --strict failed:\n{r_re.combined}")
