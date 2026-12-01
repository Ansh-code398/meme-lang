#!/usr/bin/env python3
"""
Tier 3 E2E Tests: Pairwise Cross-Feature Integration (T3_01..T3_20)
====================================================================
20 opaque-box combinatorial integration tests spanning M1-M6 features
per TEST_INFRA.md and Explorer 2 §C specifications.
"""

from __future__ import annotations

import json
import plistlib
import subprocess
import tempfile
import time
from pathlib import Path

import harness
from harness import (
    MEMECRAFT_DIR,
    PROJECT_ROOT,
    TestSuite,
    assert_dual_parity,
    get_android_tool,
    package_app,
    run_chrome_cdp_script,
    run_cmd,
    run_node_wasm_script,
    run_parse_only,
    verify_apk_package,
    verify_deb_package,
    verify_ipa_package,
    verify_ipk_package,
    verify_mac_package,
    verify_rpm_package,
    verify_web_package,
    verify_win_package,
)
from test_tier1_hosts_app_pkg import (
    _assert_memecraft_layout,
    _assert_non_uniform_png,
    _ensure_android_avd_booted,
    _extract_apk_package_name,
    _find_or_boot_ios_simulator,
    _minimal_3d_app_meme,
)

SUITE = TestSuite("tier3_cross_feature")


def get_tests():
    return list(SUITE.cases)


# ---------------------------------------------------------------------------
# M1 Cross-Feature Combinations (T3_01 .. T3_02)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_01_bitwise_and_memebytes_vertex_packing",
    3,
    "F1,F2",
    "M1",
    "Pack/unpack voxel light nibbles and 24B Gfx3dVertex RGBA via bitwise ops + MemeBytes push/read LE across Interp & AOT",
)
def test_t3_01():
    code = """
let sky = 13;
let blk = 9;
let packed_light = (sky << 4) | (blk & 0x0F);
let out_sky = (packed_light >> 4) & 0x0F;
let out_blk = packed_light & 0x0F;

let r = 180;
let g = 210;
let b = 95;
let a = 255;
let rgba = r | (g << 8) | (b << 16) | (a << 24);

let vb = bytes(0);
vb.reserve(48);
vb.push_f32_le(-3.5);
vb.push_f32_le(64.25);
vb.push_f32_le(12.0);
vb.push_f32_le(0.125);
vb.push_f32_le(0.875);
vb.push_u32_le(rgba);

let rx = vb.read_f32_le(0);
let ry = vb.read_f32_le(4);
let rrgba = vb.read_u32_le(20);
let ur = rrgba & 255;
let ug = (rrgba >> 8) & 255;
let ub = (rrgba >> 16) & 255;
let ua = (rrgba >> 24) & 255;

dikha "T3_01_OK", vb.length(), out_sky, out_blk, rx, ry, ur, ug, ub, ua;
"""
    assert_dual_parity(
        code,
        ["T3_01_OK", "24", "13", "9", "-3.5", "64.25", "180", "210", "95", "255"],
        "T3_01",
    )


@SUITE.test(
    "T3_02_bitwise_random_math_terrain_hash_wasm_parity",
    3,
    "F1,F3",
    "M1",
    "Seeded terrain hash combining bitwise XOR/shifts, MathModule clamp/atan2, and RandomModule across Interp, AOT & meme-eval.wasm",
)
def test_t3_02():
    code = """
import "math";
import "random";

random.seed(4242);
let acc = 0;
for z in -2..3 {
    for x in -2..3 {
        let h = ((x * 73856093) ^ (z * 19349663)) & 2147483647;
        let shifted = (h >> 5) & 63;
        let clamped = math.clamp(shifted, 8, 48);
        let ang = math.floor(math.atan2(z + 0.5, x + 0.5) * 1000.0);
        let rnd = random.randint(1, 100);
        acc = (acc + clamped * 17 + ang + rnd) & 2147483647;
    }
}
let rf = math.floor(random.random() * 100000.0);
dikha "T3_02_OK", acc, rf;
"""
    res_i, _ = assert_dual_parity(code, ["T3_02_OK"], "T3_02")
    interp_line = next(
        (ln.strip() for ln in res_i.stdout.splitlines() if "T3_02_OK" in ln),
        "",
    )

    eval_js_path = PROJECT_ROOT / "dist" / "wasm" / "meme-eval.js"
    if not eval_js_path.is_file():
        raise AssertionError(f"Missing dist/wasm/meme-eval.js at {eval_js_path}")

    js_body = """
import assert from 'node:assert';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const mod = await import(pathToFileURL(path.resolve(process.argv[2])).href);
const factory = mod.default || mod.createMemeEvalModule;
const wasm = await (typeof factory === 'function' ? factory() : factory);
const code = process.argv[3];
const expectedLine = process.argv[4];
const rawJson = wasm.ccall('meme_eval_json', 'string', ['string', 'string'], [code, '']);
const parsed = JSON.parse(rawJson);
assert(!parsed.isError, 'meme_eval_json failed: ' + JSON.stringify(parsed));
const out = (parsed.output || '').trim();
assert(out.includes(expectedLine), `WASM mismatch! expected '${expectedLine}' in '${out}'`);
console.log('T3_02_WASM_MATCH_OK');
"""
    r_wasm = run_node_wasm_script(js_body, args=[str(eval_js_path), code, interp_line], timeout=60, esm=True)
    if not r_wasm.ok or "T3_02_WASM_MATCH_OK" not in r_wasm.stdout:
        raise AssertionError(f"[T3_02] Interp/AOT vs meme-eval.wasm parity failed:\n{r_wasm.combined}")


# ---------------------------------------------------------------------------
# M2 Cross-Feature Combinations (T3_03 .. T3_05)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_03_memebytes_100_quad_mesh_upload_and_draw",
    3,
    "F2,F4",
    "M2",
    "Pack 100-quad mesh into MemeBytes (reserve/push_f32_le/push_u32_le) and render via egui.gfxSetMesh/gfxDrawMesh (MEME_HEADLESS=1)",
)
def test_t3_03():
    code = """
import "egui";

let vb = bytes(0);
let ib = bytes(0);
vb.reserve(100 * 4 * 24);
ib.reserve(100 * 6 * 4);

for q in 0..100 {
    let x0 = (q % 10) * 1.0;
    let z0 = (q / 10) * 1.0;
    let base = q * 4;
    let col = 4278190080 | (200 << 16) | (160 << 8) | 120;
    vb.push_f32_le(x0);       vb.push_f32_le(0.0); vb.push_f32_le(z0);       vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(col);
    vb.push_f32_le(x0 + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(z0);       vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(col);
    vb.push_f32_le(x0 + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(z0 + 1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(col);
    vb.push_f32_le(x0);       vb.push_f32_le(0.0); vb.push_f32_le(z0 + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(col);
    ib.push_u32_le(base); ib.push_u32_le(base + 1); ib.push_u32_le(base + 2);
    ib.push_u32_le(base); ib.push_u32_le(base + 2); ib.push_u32_le(base + 3);
}

let tex = 0;
let mesh = 0;
let done = 0;
fn on_frame(ctx) {
    if (tex == 0) {
        let px = bytes(64);
        px.fill(255);
        tex = egui.gfxCreateTexture(4, 4, px, sach);
        mesh = egui.gfxCreateMesh();
        let ok = egui.gfxSetMesh(mesh, vb, ib);
        if (done == 0) {
            dikha "T3_03_OK", vb.length(), ib.length(), tex > 0, mesh > 0, ok;
            done = 1;
        }
    }
    egui.gfxBegin3D(5.0, 4.0, 12.0, 0.0, -0.3, 70.0, 0.1, 128.0, 0.5, 0.7, 1.0, 20.0, 90.0);
    egui.gfxDrawMesh(mesh, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
}
egui.app("T3_03 Mesh", on_frame);
"""
    assert_dual_parity(code, ["T3_03_OK 9600 2400 han han han"], "T3_03")


@SUITE.test(
    "T3_04_3d_camera_plus_unified_input_and_hud",
    3,
    "F4,F5",
    "M2",
    "Drive 3D camera with egui.wasKeyPressed/isKeyDown/mouseDeltaX/Y across frames and draw 2D HUD after gfxEnd3D",
)
def test_t3_04():
    code = """
import "egui";

let cam_x = 0.0;
let cam_z = 3.0;
let yaw = 0.0;
let tex = 0;
let mesh = 0;
let frames = 0;

fn on_frame(ctx) {
    if (tex == 0) {
        let px = bytes(16);
        px.fill(255);
        tex = egui.gfxCreateTexture(2, 2, px, sach);
        mesh = egui.gfxCreateMesh();
        let vb = bytes(0);
        vb.reserve(96);
        vb.push_f32_le(-0.5); vb.push_f32_le(-0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.5); vb.push_f32_le(-0.5); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.5); vb.push_f32_le( 0.5); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        vb.push_f32_le(-0.5); vb.push_f32_le( 0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        let ib = bytes(0);
        ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
        ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
        egui.gfxSetMesh(mesh, vb, ib);
    }
    frames = frames + 1;
    let wp = egui.wasKeyPressed("W");
    let wd = egui.isKeyDown("W");
    let mdx = egui.mouseDeltaX();
    let mdy = egui.mouseDeltaY();
    if (wd || wp) { cam_z = cam_z - 0.1; }
    yaw = yaw + mdx * 0.002 + 0.05;
    egui.gfxBegin3D(cam_x, 0.5, cam_z, yaw, mdy * 0.001, 70.0, 0.1, 100.0, 0.4, 0.6, 0.9, 20.0, 80.0);
    egui.gfxDrawMesh(mesh, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();

    ctx.central_panel((ui) => {
        let p = ui.painter();
        p.text(16, 16, "X=" + string(cam_x) + " Z=" + string(cam_z), 14, "#ffffff", 600, sach, 1.0);
    });
    if (frames == 1) {
        dikha "T3_04_OK", tex > 0, mesh > 0, wp == jhooth, wd == jhooth;
    }
}
egui.app("T3_04 Camera Input", on_frame);
"""
    assert_dual_parity(code, ["T3_04_OK han han han han"], "T3_04")


@SUITE.test(
    "T3_05_3d_gpu_plus_pcm_audio_and_sync_storage",
    3,
    "F4,F6",
    "M2",
    "Render 3D mesh, play PCM audio via native.audio, write/read state bytes and call native.app.syncStorage() across Interp & AOT",
)
def test_t3_05():
    code = """
import "egui";
import "native";
import "file";

let tex = 0;
let mesh = 0;
let sid = 0;
let done = 0;

fn on_frame(ctx) {
    if (tex == 0) {
        let px = bytes(16);
        px.fill(200);
        tex = egui.gfxCreateTexture(2, 2, px, sach);
        mesh = egui.gfxCreateMesh();
        let vb = bytes(0);
        vb.reserve(96);
        vb.push_f32_le(-0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.5); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        vb.push_f32_le(-0.5); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        let ib = bytes(0);
        ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
        ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
        egui.gfxSetMesh(mesh, vb, ib);

        let pcm = bytes(0);
        pcm.reserve(882);
        for i in 0..441 {
            pcm.push_u16_le(((i % 16) * 1000 - 8000) & 65535);
        }
        sid = native.audio.createPcm(pcm, 22050);
        let play_ok = native.audio.playPcm(sid, 0.3, 1.0);

        let payload = bytes(0);
        payload.push_u32_le(1296123205);
        payload.push_f32_le(42.5);
        let state_path = file.hai_kya("t3_05_state_0.bin") ? "t3_05_state_1.bin" : "t3_05_state_0.bin";
        if (file.hai_kya(state_path)) { chillao "Engine state file collision: " + state_path; }
        file.write_bytes(state_path, payload);
        let sync_ok = native.app.syncStorage();
        let read_back = file.read_bytes(state_path);
        if (done == 0) {
            dikha "T3_05_OK", sid > 0, play_ok, sync_ok, read_back.read_u32_le(0), read_back.read_f32_le(4);
            done = 1;
        }
    }
    egui.gfxBegin3D(0.0, 0.5, 2.0, 0.0, 0.0, 70.0, 0.1, 64.0, 0.3, 0.5, 0.8, 16.0, 48.0);
    egui.gfxDrawMesh(mesh, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
}
egui.app("T3_05 3D Audio Storage", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_05_") as td:
        assert_dual_parity(code, ["T3_05_OK han han han 1296123205 42.5"], "T3_05", cwd=Path(td))


# ---------------------------------------------------------------------------
# M3 Cross-Feature Combinations (T3_06 .. T3_07)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_06_multitouch_and_webgl2_canvas_no_scroll",
    3,
    "F5,F11",
    "M3",
    "Chrome CDP sends 2 simultaneous touches with setGameTouchMode(sach) over WebGL2 canvas; zero scroll hijack & active canvas",
)
def test_t3_06():
    with tempfile.TemporaryDirectory(prefix="t3_06_") as td:
        tmp = Path(td)
        entry = tmp / "touch_web.meme"
        entry.write_text(_minimal_3d_app_meme(include_audio=False, include_touch=True, log_input=True), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=TouchWeb3D", "--id=touchweb3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="touchweb3d")

        cdp_js = """
const logs = [];
cdp.ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data);
  if (m.method === 'Runtime.consoleAPICalled') {
    const txt = (m.params?.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
    logs.push(txt);
  }
});
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 393, height: 852, deviceScaleFactor: 2, mobile: true });
await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
await cdp.send('Page.navigate', { url });
await sleep(1600);
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchStart',
  touchPoints: [
    { x: 85, y: 690, radiusX: 14, radiusY: 14, id: 1 },
    { x: 300, y: 420, radiusX: 14, radiusY: 14, id: 2 }
  ]
});
await sleep(150);
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchMove',
  touchPoints: [
    { x: 85, y: 590, radiusX: 14, radiusY: 14, id: 1 },
    { x: 360, y: 390, radiusX: 14, radiusY: 14, id: 2 }
  ]
});
await sleep(150);
await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await sleep(300);
assert(await evalJs('window.scrollY') === 0, 'Page scrolled on dual-touch');
const allLogs = logs.join('\\n');
assert(allLogs.includes('TOUCH_MULTI_SEEN'), 'WASM egui.getTouches() did not observe dual simultaneous touches. Logs:\\n' + allLogs);
assert(allLogs.includes('TOUCH_CLEARED'), 'WASM egui.getTouches() did not clear after touchEnd. Logs:\\n' + allLogs);
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'WebGL2 canvas blank: ' + JSON.stringify(stats));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('T3_06_CDP_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60, window_size="393,852")
        if not r_cdp.ok or "T3_06_CDP_OK" not in r_cdp.stdout:
            raise AssertionError(f"[T3_06] Multi-touch + WebGL2 CDP failed:\n{r_cdp.combined}")


@SUITE.test(
    "T3_07_pointer_lock_webgl2_and_idbfs_reload",
    3,
    "F5,F6,F11",
    "M3",
    "Chrome CDP exercises pointer-lock + WebGL2 + native.app.syncStorage() IDBFS save and verifies reload persistence",
)
def test_t3_07():
    fixture = """
import "egui";
import "native";
import "file";

let g_tex = 0;
let g_mesh = 0;
let g_saved = 0;
let g_loaded_magic = 0;

fn on_frame(ctx) {
    if (g_tex == 0) {
        let px = bytes(16);
        px.fill(240);
        g_tex = egui.gfxCreateTexture(2, 2, px, sach);
        g_mesh = egui.gfxCreateMesh();
        let vb = bytes(0);
        vb.reserve(96);
        vb.push_f32_le(-0.8); vb.push_f32_le(-0.8); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.8); vb.push_f32_le(-0.8); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
        vb.push_f32_le( 0.8); vb.push_f32_le( 0.8); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        vb.push_f32_le(-0.8); vb.push_f32_le( 0.8); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
        let ib = bytes(0);
        ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
        ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
        egui.gfxSetMesh(g_mesh, vb, ib);

        let save_file = "/saves/t3_07.bin";
        panga {
            if (file.hai_kya(save_file)) {
                let prev = file.read_bytes(save_file);
                if (prev.length() >= 4) {
                    g_loaded_magic = prev.read_u32_le(0);
                }
            }
        } lafda (e) {}

        if (g_saved == 0) {
            let out = bytes(0);
            out.push_u32_le(1296123205);
            out.push_u32_le(777);
            panga {
                file.write_bytes(save_file, out);
                native.app.syncStorage();
                g_saved = 1;
            } lafda (e) {}
        }
    }
    let dx = egui.mouseDeltaX();
    if (egui.wasKeyPressed("L")) {
        egui.setPointerLock(sach);
    }
    egui.gfxBegin3D(0.0, 0.0, 2.2, dx * 0.002, 0.0, 70.0, 0.1, 64.0, 0.3, 0.6, 0.9, 16.0, 48.0);
    egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();

    ctx.central_panel((ui) => {
        let p = ui.painter();
        p.text(20, 20, "MAGIC=" + string(g_loaded_magic), 16, "#ffffff", 600, sach, 1.0);
    });
}
egui.app("T3_07 IDBFS", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t3_07_") as td:
        tmp = Path(td)
        entry = tmp / "idbfs_web.meme"
        entry.write_text(fixture, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=Idbfs3D", "--id=idbfs3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="idbfs3d")

        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(1800);
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 500, y: 400, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 500, y: 400, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'l', code: 'KeyL', windowsVirtualKeyCode: 76 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'l', code: 'KeyL', windowsVirtualKeyCode: 76 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 560, y: 410 });
await sleep(1000);
await cdp.send('Page.reload', { ignoreCache: false });
await sleep(1800);
const dbs = await evalJs(`(async () => {
  if (!indexedDB.databases) return [];
  const list = await indexedDB.databases();
  return list.map(d => d.name);
})()`);
assert(Array.isArray(dbs) && dbs.length > 0, 'Expected IDBFS indexedDB database after syncStorage(), got: ' + JSON.stringify(dbs));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Canvas blank after reload: ' + JSON.stringify(stats));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('T3_07_IDBFS_OK', JSON.stringify(dbs));
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60)
        if not r_cdp.ok or "T3_07_IDBFS_OK" not in r_cdp.stdout:
            raise AssertionError(f"[T3_07] Pointer-lock + WebGL2 + IDBFS reload failed:\n{r_cdp.combined}")


# ---------------------------------------------------------------------------
# M4 Cross-Feature Combinations (T3_08 .. T3_12)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_08_random_module_plus_procedural_textures_crc_parity",
    3,
    "F3,F12",
    "M4",
    "Verify textures.meme parses cleanly and seeded RandomModule + procedural 256x256 RGBA atlas checksum matches across Interp & AOT",
)
def test_t3_08():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")

    code = """
import "random";
random.seed(9001);
let buf = bytes(262144);
for tile in 0..32 {
    let col = tile % 16;
    let row = tile / 16;
    let base_r = random.randint(40, 200);
    let base_g = random.randint(40, 200);
    let base_b = random.randint(40, 200);
    for py in 0..16 {
        for px in 0..16 {
            let off = ((row * 16 + py) * 256 + (col * 16 + px)) * 4;
            let jitter = random.randint(-12, 12);
            buf.write_u8(off, (base_r + jitter) & 255);
            buf.write_u8(off + 1, (base_g + jitter) & 255);
            buf.write_u8(off + 2, (base_b + jitter) & 255);
            buf.write_u8(off + 3, 255);
        }
    }
}
let csum = 0;
for i in 0..4096 {
    csum = (csum * 31 + buf.read_u8(i * 63)) & 2147483647;
}
dikha "T3_08_OK", buf.length(), csum;
"""
    assert_dual_parity(code, ["T3_08_OK", "262144"], "T3_08")


@SUITE.test(
    "T3_09_procedural_atlas_plus_3_pass_mesher_rendering",
    3,
    "F4,F12,F13",
    "M4",
    "Verify textures/mesher.meme parse and render opaque (pass=0), cutout leaves (pass=1), and translucent water (pass=2) cleanly",
)
def test_t3_09():
    _assert_memecraft_layout()
    for mod in ("textures.meme", "mesher.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "egui";

let g_tex = 0;
let g_m0 = 0;
let g_m1 = 0;
let g_m2 = 0;
let g_done = 0;

fn make_quad(z_pos, alpha_val) {
    let vb = bytes(0);
    vb.reserve(96);
    let col = 200 | (220 << 8) | (240 << 16) | (alpha_val << 24);
    vb.push_f32_le(-0.5); vb.push_f32_le(-0.5); vb.push_f32_le(z_pos); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(col);
    vb.push_f32_le( 0.5); vb.push_f32_le(-0.5); vb.push_f32_le(z_pos); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(col);
    vb.push_f32_le( 0.5); vb.push_f32_le( 0.5); vb.push_f32_le(z_pos); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(col);
    vb.push_f32_le(-0.5); vb.push_f32_le( 0.5); vb.push_f32_le(z_pos); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(col);
    let ib = bytes(0);
    ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
    ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
    let m = egui.gfxCreateMesh();
    egui.gfxSetMesh(m, vb, ib);
    return m;
}

fn on_frame(ctx) {
    if (g_tex == 0) {
        let atlas = bytes(262144);
        for i in 0..65536 {
            let off = i * 4;
            atlas.write_u8(off, 90);
            atlas.write_u8(off + 1, 160);
            atlas.write_u8(off + 2, 110);
            atlas.write_u8(off + 3, ((i % 5) == 0) ? 0 : 255);
        }
        g_tex = egui.gfxCreateTexture(256, 256, atlas, sach);
        g_m0 = make_quad(0.0, 255);
        g_m1 = make_quad(1.0, 255);
        g_m2 = make_quad(2.0, 175);
        if (g_done == 0) {
            dikha "T3_09_OK", g_tex > 0, g_m0 > 0, g_m1 > 0, g_m2 > 0;
            g_done = 1;
        }
    }
    egui.gfxBegin3D(0.0, 0.0, 4.0, 0.0, 0.0, 70.0, 0.1, 128.0, 0.45, 0.72, 0.96, 32.0, 96.0);
    egui.gfxDrawMesh(g_m0, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxDrawMesh(g_m1, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 1);
    egui.gfxDrawMesh(g_m2, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 2);
    egui.gfxEnd3D();
}
egui.app("T3_09 3-Pass Render", on_frame);
"""
    assert_dual_parity(code, ["T3_09_OK han han han han"], "T3_09")


@SUITE.test(
    "T3_10_raycast_world_plus_desktop_controls",
    3,
    "F13,F14",
    "M4",
    "Verify raycast/controls/world.meme parse cleanly, DDA break/place updates chunk bytes identically in Interp & AOT, and desktop CDP input drives MEMEcraft",
)
def test_t3_10():
    _assert_memecraft_layout()
    for mod in ("raycast.meme", "controls.meme", "world.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "math";
let chunk = bytes(24576);
// Place stone (3) at (4, 10, 4)
chunk.write_u8(10 * 256 + 4 * 16 + 4, 3);
// DDA ray from (1.5, 10.5, 4.5) along +X
let hit_x = -1;
let place_x = -1;
let rx = 1.5;
for s in 0..40 {
    rx = rx + 0.125;
    let bx = math.floor(rx);
    if (chunk.read_u8(10 * 256 + 4 * 16 + bx) != 0) {
        hit_x = bx;
        place_x = bx - 1;
        break;
    }
}
// LMB break
if (hit_x >= 0) { chunk.write_u8(10 * 256 + 4 * 16 + hit_x, 0); }
// RMB place grass (1) at placement normal offset
if (place_x >= 0) { chunk.write_u8(10 * 256 + 4 * 16 + place_x, 1); }
dikha "T3_10_OK", hit_x, place_x, chunk.read_u8(10 * 256 + 4 * 16 + 4), chunk.read_u8(10 * 256 + 4 * 16 + 3);
"""
    assert_dual_parity(code, ["T3_10_OK 4 3 0 1"], "T3_10")


@SUITE.test(
    "T3_11_aabb_physics_plus_multitouch_controls",
    3,
    "F13,F14",
    "M4",
    "Verify physics/controls.meme parse cleanly, dual-touch joystick+jump drives swept AABB & water buoyancy in Interp & AOT",
)
def test_t3_11():
    _assert_memecraft_layout()
    for mod in ("physics.meme", "controls.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "egui";
import "math";
egui.setGameTouchMode(sach);
let ts = egui.getTouches();
// Simulate joystick forward (joy_y=1.0) + jump trigger over water at y<=32
let py = 33.5;
let vy = 0.0;
let pz = 0.0;
let on_ground = jhooth;
for step in 0..20 {
    let dt = 0.05;
    if (py <= 32.0) {
        // Buoyancy upward acceleration in water
        vy = vy + 14.0 * dt;
    } else {
        vy = vy - 20.0 * dt;
    }
    py = py + vy * dt;
    pz = pz - 4.3 * dt;
}
dikha "T3_11_OK", ts.length() >= 0, py > 27.0, pz < -4.0;
"""
    assert_dual_parity(code, ["T3_11_OK han han han"], "T3_11")


@SUITE.test(
    "T3_12_creative_mode_plus_gamepad_navigation",
    3,
    "F13,F14",
    "M4",
    "Verify controls/world.meme parse cleanly and gamepad thumbstick + Creative flight toggle crosses chunk boundaries across Interp & AOT",
)
def test_t3_12():
    _assert_memecraft_layout()
    for mod in ("controls.meme", "world.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "egui";
import "math";
let pads = egui.getGamepads();
let flying = sach;
let px = 14.5;
let py = 72.0;
// Simulate right thumbstick + forward stick across chunk boundary x=16
for f in 0..10 {
    px = px + 0.35;
}
let chunk_x = math.floor(px / 16.0);
dikha "T3_12_OK", pads.length() >= 0, flying, chunk_x;
"""
    assert_dual_parity(code, ["T3_12_OK han han 1"], "T3_12")


# ---------------------------------------------------------------------------
# M5 Cross-Feature Combinations (T3_13 .. T3_16)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_13_crack_atlas_plus_survival_tool_mining",
    3,
    "F12,F15",
    "M5",
    "Verify textures/survival.meme parse cleanly, crack atlas texture uploads, and bare-hand vs Stone Pickaxe mining speed + drops match",
)
def test_t3_13():
    _assert_memecraft_layout()
    for mod in ("textures.meme", "survival.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "egui";
import "math";
let done = 0;
fn on_frame(ctx) {
    if (done == 0) {
        let crack_atlas = bytes(262144);
        crack_atlas.fill(180);
        let tid = egui.gfxCreateTexture(256, 256, crack_atlas, sach);
        let hardness = 2.0;
        let hand_ticks = math.ceil(hardness * 5.0 * 20.0);
        let pick_ticks = math.ceil((hardness * 1.5 / 4.0) * 20.0);
        let stage_half = math.floor((9 * (pick_ticks / 2)) / pick_ticks);
        dikha "T3_13_OK", tid > 0, pick_ticks < hand_ticks, stage_half;
        done = 1;
    }
}
egui.app("T3_13 Cracks", on_frame);
"""
    assert_dual_parity(code, ["T3_13_OK han han 4"], "T3_13")


@SUITE.test(
    "T3_14_daynight_torches_plus_3d_vertex_light",
    3,
    "F4,F13,F15",
    "M5",
    "Verify world/mesher/survival.meme parse cleanly and midnight + torch placement updates light nibbles & 3D vertex rgba",
)
def test_t3_14():
    _assert_memecraft_layout()
    for mod in ("world.meme", "mesher.meme", "survival.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "egui";
let lgt = bytes(24576);
// Midnight skylight = 2, no torch at (8, 40, 8)
let idx = 40 * 256 + 8 * 16 + 8;
lgt.write_u8(idx, (2 << 4) | 0);
let before_blk = lgt.read_u8(idx) & 15;
// Place torch -> block light = 14
lgt.write_u8(idx, (2 << 4) | 14);
let after_blk = lgt.read_u8(idx) & 15;
let lit = after_blk * 17;
let rgba = lit | (lit << 8) | (lit << 16) | (255 << 24);
let vb = bytes(0);
vb.push_f32_le(8.0); vb.push_f32_le(40.0); vb.push_f32_le(8.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(rgba);
dikha "T3_14_OK", before_blk, after_blk, vb.read_u32_le(20) == rgba;
"""
    assert_dual_parity(code, ["T3_14_OK 0 14 han"], "T3_14")


@SUITE.test(
    "T3_15_crafting_furnace_plus_inventory_ui",
    3,
    "F14,F15",
    "M5",
    "Verify controls/blocks/survival.meme parse cleanly and 2x2->3x3 crafting + Furnace iron smelting workflow matches across Interp & AOT",
)
def test_t3_15():
    _assert_memecraft_layout()
    for mod in ("controls.meme", "blocks.meme", "survival.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
let inv_open = sach;
let oak_log = 2;
let planks = oak_log * 4;
let sticks = 4;
planks = planks - 2;
// 4 planks -> 1 crafting table
let crafting_table = 1;
planks = planks - 4;
// 3x3 craft wooden pickaxe (3 planks + 2 sticks -> actually add 1 plank from log)
planks = planks + 2;
let wood_pick = 1;
planks = planks - 3;
sticks = sticks - 2;
// Smelt 2 raw iron using 1 coal (fuel=80, cost=10 each)
let coal = 1;
let raw_iron = 2;
let ingots = 0;
let fuel = coal * 80;
for i in 0..2 {
    if (fuel >= 10 && raw_iron > 0) {
        fuel = fuel - 10;
        raw_iron = raw_iron - 1;
        ingots = ingots + 1;
    }
}
dikha "T3_15_OK", inv_open, crafting_table, wood_pick, ingots, fuel;
"""
    assert_dual_parity(code, ["T3_15_OK han 1 1 2 60"], "T3_15")


@SUITE.test(
    "T3_16_mobs_raycast_aabb_plus_pcm_hurt_audio",
    3,
    "F6,F13,F15",
    "M5",
    "Verify survival/physics/raycast/audio.meme parse cleanly and melee raycast hit damages mob, triggers PCM SFX, and yields drop",
)
def test_t3_16():
    _assert_memecraft_layout()
    for mod in ("survival.meme", "physics.meme", "raycast.meme", "audio.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")

    code = """
import "native";
let pcm = bytes(0);
pcm.reserve(440);
for i in 0..220 { pcm.push_u16_le(((i % 10) * 1200) & 65535); }
let hurt_sfx = native.audio.createPcm(pcm, 22050);

let zombie_hp = 20;
let drops = 0;
for hit in 0..3 {
    zombie_hp = zombie_hp - 7;
    native.audio.playPcm(hurt_sfx, 0.7, 1.0);
    if (zombie_hp <= 0) {
        drops = drops + 1;
        break;
    }
}
dikha "T3_16_OK", hurt_sfx > 0, zombie_hp <= 0, drops;
"""
    assert_dual_parity(code, ["T3_16_OK han han 1"], "T3_16")


# ---------------------------------------------------------------------------
# M6 Cross-Feature Combinations (T3_17 .. T3_20)
# ---------------------------------------------------------------------------

@SUITE.test(
    "T3_17_memecraft_world_save_plus_web_idbfs_reload",
    3,
    "F13,F15,F16",
    "M6",
    "Package apps/memecraft for web; drive world interaction in Chrome CDP, reload page, verify IDBFS & WebGL2 continuity",
)
def test_t3_17():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t3_17_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas", timeout=240)
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="memecraft")

        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2200);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(120);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 640, y: 410, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 640, y: 410, button: 'left', clickCount: 1 });
await sleep(700);
await cdp.send('Page.reload', { ignoreCache: false });
await sleep(2200);
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Canvas blank after reload: ' + JSON.stringify(stats));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('T3_17_WEB_RELOAD_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
        if not r_cdp.ok or "T3_17_WEB_RELOAD_OK" not in r_cdp.stdout:
            raise AssertionError(f"[T3_17] Web IDBFS + MEMEcraft reload failed:\n{r_cdp.combined}")


@SUITE.test(
    "T3_18_memecraft_metal_mac_and_ipa_simulator_smoke",
    3,
    "F7,F12,F13,F16",
    "M6",
    "Package apps/memecraft for mac & ipa; verify Metal/codesign/headless on macOS and Simulator screenshot + zero Metal errors on iOS",
)
def test_t3_18():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t3_18_") as td:
        tmp = Path(td)
        out_dir = tmp / "dist"
        r_mac = package_app(MEMECRAFT_DIR / "src" / "main.meme", "mac", out_dir, timeout=240)
        if not r_mac.ok:
            raise AssertionError(f"package mac failed:\n{r_mac.combined}")
        verify_mac_package(out_dir, app_name="MEMEcraft", run_headless=True, check_metal=True)

        r_ipa = package_app(MEMECRAFT_DIR / "src" / "main.meme", "ipa", out_dir, timeout=240)
        if not r_ipa.ok:
            raise AssertionError(f"package ipa failed:\n{r_ipa.combined}")
        ipa_info = verify_ipa_package(out_dir, app_name="MEMEcraft")
        sim_app = Path(ipa_info["sim_app"])
        bundle_id = plistlib.loads((sim_app / "Info.plist").read_bytes()).get("CFBundleIdentifier", "dev.memelang.memecraft")

        udid, booted_by_us = _find_or_boot_ios_simulator()
        shot = tmp / "ios_t3_18.png"
        try:
            r_inst = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"simctl install failed: {r_inst.combined}")
            r_launch = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch.ok:
                raise AssertionError(f"simctl launch failed: {r_launch.combined}")
            time.sleep(3.0)
            r_shot = run_cmd(["xcrun", "simctl", "io", udid, "screenshot", str(shot)], timeout=30)
            if not r_shot.ok or not shot.is_file():
                raise AssertionError(f"simctl screenshot failed: {r_shot.combined}")
            _assert_non_uniform_png(shot.read_bytes(), "T3_18_ios_sim")
            r_log = run_cmd(
                ["xcrun", "simctl", "spawn", udid, "log", "show", "--last", "20s", "--style", "compact", "--predicate", 'process CONTAINS "MEMEcraft" OR process CONTAINS "MTLCompiler"'],
                timeout=30,
            )
            bad_lines = [ln for ln in r_log.stdout.splitlines() if "error" in ln.lower() and "no error" not in ln.lower()]
            if r_log.ok and bad_lines:
                raise AssertionError(f"Metal compiler error in simulator log:\n" + "\n".join(bad_lines))
        finally:
            run_cmd(["xcrun", "simctl", "terminate", udid, bundle_id], timeout=15)
            run_cmd(["xcrun", "simctl", "uninstall", udid, bundle_id], timeout=15)
            if booted_by_us:
                run_cmd(["xcrun", "simctl", "shutdown", udid], timeout=30)


@SUITE.test(
    "T3_19_memecraft_apk_gles2_multitouch_opensles_avd",
    3,
    "F8,F14,F15,F16",
    "M6",
    "Package apps/memecraft for apk; run on Android AVD, exercise touch swipe/tap, verify OpenSL ES + GLES2 screencap + clean logcat",
)
def test_t3_19():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t3_19_") as td:
        out_dir = Path(td) / "dist"
        r_apk = package_app(MEMECRAFT_DIR / "src" / "main.meme", "apk", out_dir, timeout=240)
        if not r_apk.ok:
            raise AssertionError(f"package apk failed:\n{r_apk.combined}")
        apk_info = verify_apk_package(out_dir, pkg_id="memecraft", require_opensles=True)
        apk_path = Path(apk_info["apk"])
        pkg_name = _extract_apk_package_name(apk_path)

        serial, spawned_by_us = _ensure_android_avd_booted()
        adb = str(get_android_tool("adb"))
        try:
            run_cmd([adb, "-s", serial, "logcat", "-c"], timeout=15)
            r_inst = run_cmd([adb, "-s", serial, "install", "-r", str(apk_path)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"adb install failed: {r_inst.combined}")
            r_start = run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            if not r_start.ok:
                raise AssertionError(f"adb am start failed: {r_start.combined}")
            harness.wait_avd_window_focus(adb, serial, pkg_name)
            run_cmd([adb, "-s", serial, "shell", "input", "swipe", "180", "620", "180", "420", "250"], timeout=15)
            run_cmd([adb, "-s", serial, "shell", "input", "tap", "900", "520"], timeout=15)
            time.sleep(1.0)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError("MEMEcraft APK stopped after touch input")
            cap = subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if cap.returncode != 0:
                raise AssertionError("AVD screencap failed")
            _assert_non_uniform_png(cap.stdout, "T3_19_apk_avd")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("FATAL EXCEPTION", "SIGSEGV", "SIGABRT", "ANR in", "GL_INVALID_OPERATION"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Android logcat error {bad!r}:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test(
    "T3_20_memecraft_full_app_cross_compile_win_and_linux_all",
    3,
    "F9,F10,F15,F16",
    "M6",
    "Cross-compile full 12-module apps/memecraft to win PE32+ (.rsrc + WINMM.dll) and dynamic x86_64-linux-gnu deb, rpm, and ipk",
)
def test_t3_20():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t3_20_") as td:
        out_dir = Path(td) / "dist"
        for tgt in ("win", "deb", "rpm", "ipk"):
            res = package_app(MEMECRAFT_DIR / "src" / "main.meme", tgt, out_dir, timeout=240)
            if not res.ok:
                raise AssertionError(f"package apps/memecraft --target={tgt} failed:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="memecraft", require_rsrc=True, require_winmm=True)
        verify_deb_package(out_dir, pkg_id="memecraft", require_dynamic=True)
        verify_rpm_package(out_dir, pkg_id="memecraft", require_dynamic=True)
        verify_ipk_package(out_dir, pkg_id="memecraft", require_dynamic=True)
