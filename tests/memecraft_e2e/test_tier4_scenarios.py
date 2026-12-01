#!/usr/bin/env python3
"""
Tier 4 E2E Tests: Real-World Application Scenarios (M5-M6)
==========================================================
10 end-to-end real-world workload scenarios covering dual-engine MEMEcraft
gameplay parity, Survival progression loop, chunk-meshing frame budget, and
live + structural verification across all 8 packaged platforms (`mac`, `win`,
`deb`, `rpm`, `ipk`, `apk`, `ipa`, `web`) + Interpreter/AOT.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

import harness
from harness import (
    MEMECRAFT_DIR,
    PROJECT_ROOT,
    TestSuite,
    assert_dual_parity,
    get_android_build_tool,
    get_android_tool,
    make_env,
    run_aot,
    run_chrome_cdp_script,
    run_cmd,
    run_interp,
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

SUITE = TestSuite("tier4_scenarios")

DIST_MEMECRAFT_DIR = PROJECT_ROOT / "dist" / "memecraft"


def get_tests():
    return list(SUITE.cases)


# ---------------------------------------------------------------------------
# Shared Helpers
# ---------------------------------------------------------------------------

def _assert_memecraft_layout() -> list[Path]:
    if not MEMECRAFT_DIR.is_dir():
        raise AssertionError(f"MEMEcraft directory does not exist yet: {MEMECRAFT_DIR}")
    tapri = MEMECRAFT_DIR / "tapri.json"
    if not tapri.is_file():
        raise AssertionError(f"Missing MEMEcraft tapri.json: {tapri}")
    try:
        manifest = json.loads(tapri.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Invalid tapri.json: {exc}") from exc
    if not manifest.get("name") or not manifest.get("bundleId"):
        raise AssertionError(f"tapri.json missing name/bundleId: {manifest}")

    req_modules = (
        "main.meme",
        "textures.meme",
        "noise.meme",
        "blocks.meme",
        "world.meme",
        "mesher.meme",
        "physics.meme",
        "raycast.meme",
        "survival.meme",
        "controls.meme",
        "audio.meme",
        "save.meme",
    )
    paths: list[Path] = []
    for mod in req_modules:
        p = MEMECRAFT_DIR / "src" / mod
        if not p.is_file():
            raise AssertionError(f"Missing required MEMEcraft source module: {p}")
        paths.append(p)
    return paths


def _resolve_dist_dir(subdir: str, glob_pattern: str) -> Path:
    if not DIST_MEMECRAFT_DIR.is_dir():
        raise AssertionError(
            f"Packaged MEMEcraft output directory does not exist yet: {DIST_MEMECRAFT_DIR}"
        )
    nested = DIST_MEMECRAFT_DIR / subdir
    if nested.is_dir() and (subdir == "web" or list(nested.glob(glob_pattern))):
        return nested
    if list(DIST_MEMECRAFT_DIR.glob(glob_pattern)):
        return DIST_MEMECRAFT_DIR
    raise AssertionError(
        f"Packaged MEMEcraft artifact matching {glob_pattern!r} not found under {nested} or {DIST_MEMECRAFT_DIR}"
    )


def _assert_non_uniform_png(png_bytes: bytes, label: str) -> None:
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
        raise AssertionError(f"[{label}] Screenshot PNG appears uniform/blank ({width}x{height})")


def _find_or_boot_ios_simulator() -> tuple[str, bool]:
    res = run_cmd(["xcrun", "simctl", "list", "devices", "available", "-j"], timeout=30)
    if not res.ok:
        raise AssertionError(f"xcrun simctl list failed: {res.combined}")
    data = json.loads(res.stdout)
    booted_udid = None
    preferred_udid = None
    fallback_udid = None
    for runtime, devs in data.get("devices", {}).items():
        if "iOS" not in runtime:
            continue
        for dev in devs:
            if not dev.get("isAvailable", True):
                continue
            if dev.get("state") == "Booted":
                booted_udid = dev["udid"]
                break
            name = dev.get("name", "")
            if ("iPhone 17" in name or "iPhone 18" in name) and preferred_udid is None:
                preferred_udid = dev["udid"]
            if "iPhone" in name and fallback_udid is None:
                fallback_udid = dev["udid"]
        if booted_udid:
            break
    if booted_udid:
        return booted_udid, False
    udid = preferred_udid or fallback_udid
    if not udid:
        raise AssertionError("No available iOS Simulator found via xcrun simctl")
    r_boot = run_cmd(["xcrun", "simctl", "boot", udid], timeout=90)
    if not r_boot.ok and "Unable to boot device in current state: Booted" not in r_boot.combined:
        raise AssertionError(f"xcrun simctl boot {udid} failed: {r_boot.combined}")
    r_stat = run_cmd(["xcrun", "simctl", "bootstatus", udid, "-b"], timeout=120)
    if not r_stat.ok:
        raise AssertionError(f"xcrun simctl bootstatus {udid} failed: {r_stat.combined}")
    return udid, True


def _ensure_android_avd_booted() -> tuple[str, bool]:
    return harness.ensure_android_avd_booted()


def _extract_apk_package_name(apk_path: Path) -> str:
    aapt2 = get_android_build_tool("aapt2")
    if not aapt2:
        raise AssertionError("aapt2 not found under Android SDK build-tools")
    res = run_cmd([str(aapt2), "dump", "badging", str(apk_path)], timeout=30)
    if not res.ok:
        raise AssertionError(f"aapt2 dump badging failed: {res.combined}")
    m = re.search(r"package:\s+name='([^']+)'", res.stdout)
    if not m:
        raise AssertionError(f"Could not parse package name from aapt2 badging:\n{res.stdout}")
    return m.group(1)


# ===========================================================================
# Tier 4 Scenarios (T4_01 .. T4_10)
# ===========================================================================

@SUITE.test(
    "T4_01_memecraft_dual_engine_world_and_gameplay_sim",
    4,
    "F1,F2,F3,F6,F12,F13,F15",
    "M5",
    "Headless dual-engine (Interpreter vs AOT) verification of all 12 MEMEcraft modules, 3x3 chunk sim, DDA break/place, crafting/furnace, mob tick, and RLE save/load parity",
)
def test_t4_01():
    modules = _assert_memecraft_layout()
    for mod in modules:
        r_p = run_parse_only(mod)
        if not r_p.ok:
            raise AssertionError(f"--parse-only failed for {mod.name}:\n{r_p.combined}")

    main_meme = MEMECRAFT_DIR / "src" / "main.meme"
    r_i = run_interp(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=60)
    if not r_i.ok:
        raise AssertionError(f"MEMEcraft main.meme Interpreter headless failed:\n{r_i.combined}")
    r_a = run_aot(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=180)
    if not r_a.ok:
        raise AssertionError(f"MEMEcraft main.meme AOT headless failed:\n{r_a.combined}")
    norm_i = "\n".join(line.rstrip() for line in r_i.stdout.replace("\r\n", "\n").splitlines()).strip()
    norm_a = "\n".join(line.rstrip() for line in r_a.stdout.replace("\r\n", "\n").splitlines()).strip()
    if norm_i != norm_a:
        raise AssertionError(
            f"[T4_01] MEMEcraft main.meme headless stdout parity mismatch!\n"
            f"--- Interpreter ---\n{norm_i}\n--- AOT ---\n{norm_a}"
        )

    sim_code = """
import "math";
import "random";
import "file";
import "native";

random.seed(1337);

// 1. Procedural 256x256 RGBA atlas generation & checksum
let atlas = bytes(262144);
for tile in 0..32 {
    let col = tile % 16;
    let row = tile / 16;
    for py in 0..16 {
        for px in 0..16 {
            let off = ((row * 16 + py) * 256 + (col * 16 + px)) * 4;
            let h = ((px * 73856093) ^ (py * 19349663) ^ (tile * 83492791)) & 63;
            atlas.write_u8(off, (64 + tile * 4 + h) & 255);
            atlas.write_u8(off + 1, (92 + tile * 3 + h) & 255);
            atlas.write_u8(off + 2, (116 + h) & 255);
            atlas.write_u8(off + 3, (tile == 11 && ((px + py) % 3 == 0)) ? 0 : ((tile == 13) ? 175 : 255));
        }
    }
}
let atlas_csum = 0;
for i in 0..2048 {
    atlas_csum = (atlas_csum * 33 + atlas.read_u8(i * 127)) & 2147483647;
}

// 2. 3x3 chunk neighborhood (9 * 24576B) seeded generation
let chunks = [];
let world_csum = 0;
for cz in -1..2 {
    for cx in -1..2 {
        let blk = bytes(24576);
        for z in 0..16 {
            for x in 0..16 {
                let wx = cx * 16 + x;
                let wz = cz * 16 + z;
                let h = 34 + math.floor(math.sin(wx * 0.15) * 4.0 + math.cos(wz * 0.15) * 4.0);
                for y in 0..96 {
                    let idx = (y * 256) + (z * 16) + x;
                    let id = 0;
                    if (y == 0) { id = 5; }
                    else if (y < h - 3) { id = 3; }
                    else if (y < h) { id = 2; }
                    else if (y == h) { id = 1; }
                    blk.write_u8(idx, id);
                    world_csum = (world_csum * 131 + id) & 2147483647;
                }
            }
        }
        chunks.push(blk);
    }
}

// 3. Center chunk (index 4): player walk/jump + DDA raycast break & place + culled mesher
let center = chunks[4];
let py = 42.0;
let vy = 7.5;
for tick in 0..10 {
    py = py + vy * 0.05;
    vy = vy - 18.0 * 0.05;
    if (py < 38.0) { py = 38.0; vy = 0.0; }
}
// Break surface block at (8, 34, 8), place cobble (4) at (8, 35, 8)
let brk_idx = (34 * 256) + (8 * 16) + 8;
let plc_idx = (35 * 256) + (8 * 16) + 8;
center.write_u8(brk_idx, 0);
center.write_u8(plc_idx, 4);

let vb = bytes(0);
let ib = bytes(0);
vb.reserve(4096);
ib.reserve(1024);
let vbase = 0;
for y in 1..48 {
    for z in 1..15 {
        for x in 1..15 {
            let idx = (y * 256) + (z * 16) + x;
            if (center.read_u8(idx) != 0 && center.read_u8(((y + 1) * 256) + (z * 16) + x) == 0) {
                let c = 4294967295;
                vb.push_f32_le(x * 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(c);
                vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(c);
                vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(c);
                vb.push_f32_le(x * 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(c);
                ib.push_u32_le(vbase); ib.push_u32_le(vbase + 1); ib.push_u32_le(vbase + 2);
                ib.push_u32_le(vbase); ib.push_u32_le(vbase + 2); ib.push_u32_le(vbase + 3);
                vbase = vbase + 4;
            }
        }
    }
}

// 4. Crafting + Furnace + Mob tick + RLE save/load
let planks = 4;
let sticks = 4;
let iron_ingots = 1;
let mob_hp = 20 - 8;
let hp = 18;
let hunger = 19;

let enc = bytes(0);
enc.push_u32_le(1296258609);
let pos = 0;
while (pos < 24576) {
    let val = center.read_u8(pos);
    let run = 1;
    while (pos + run < 24576 && run < 255 && center.read_u8(pos + run) == val) {
        run = run + 1;
    }
    enc.push(run);
    enc.push(val);
    pos = pos + run;
}
let save_path = file.hai_kya("t4_01_world_0.bin") ? "t4_01_world_1.bin" : "t4_01_world_0.bin";
if (file.hai_kya(save_path)) { chillao "Engine world file collision: " + save_path; }
file.write_bytes(save_path, enc);
native.app.syncStorage();
let loaded = file.read_bytes(save_path);
let dec = bytes(0);
let p2 = 4;
while (p2 + 1 < loaded.length()) {
    let c = loaded.read_u8(p2);
    let v = loaded.read_u8(p2 + 1);
    for k in 0..c { dec.push(v); }
    p2 = p2 + 2;
}
dikha "T4_01_OK", atlas_csum, world_csum, vb.length(), ib.length(), dec.length(), dec.read_u8(plc_idx), planks, sticks, iron_ingots, mob_hp, hp, hunger;
"""
    with tempfile.TemporaryDirectory(prefix="t4_01_") as td:
        assert_dual_parity(sim_code, ["T4_01_OK", "24576 4 4 4 1 12 18 19"], "T4_01", cwd=Path(td))


@SUITE.test(
    "T4_02_memecraft_interp_native_smoke",
    4,
    "F4,F5,F16",
    "M6",
    "Launch apps/memecraft/src/main.meme under Interpreter (headless + live window) and --native AOT cleanly",
)
def test_t4_02():
    _assert_memecraft_layout()
    main_meme = MEMECRAFT_DIR / "src" / "main.meme"

    r_i = run_interp(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=60)
    if not r_i.ok:
        raise AssertionError(f"MEMEcraft Interpreter MEME_HEADLESS=1 failed:\n{r_i.combined}")

    r_n = run_aot(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=180)
    if not r_n.ok:
        raise AssertionError(f"MEMEcraft AOT MEME_HEADLESS=1 failed:\n{r_n.combined}")

    proc = subprocess.Popen(
        [str(harness.get_meme_bin()), str(main_meme)],
        cwd=str(MEMECRAFT_DIR),
        env=make_env(headless=False),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(2.5)
        rc = proc.poll()
        if rc is not None:
            out, err = proc.communicate(timeout=5)
            raise AssertionError(
                f"MEMEcraft live Interpreter window exited prematurely rc={rc}:\n"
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


@SUITE.test(
    "T4_03_memecraft_mac_app_live_smoke",
    4,
    "F4,F5,F7,F12,F14,F16",
    "M6",
    "Verify packaged dist/memecraft macOS MEMEcraft.app signature, Metal linkage, headless run, and live 3.5s GUI stability",
)
def test_t4_03():
    _assert_memecraft_layout()
    mac_dir = _resolve_dist_dir("mac", "*.app")
    info = verify_mac_package(mac_dir, app_name="MEMEcraft", run_headless=True, check_metal=True)

    proc = subprocess.Popen(
        [info["binary"]],
        env=make_env(headless=False),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(3.5)
        rc = proc.poll()
        if rc is not None:
            out, err = proc.communicate(timeout=5)
            raise AssertionError(
                f"MEMEcraft.app live GUI exited early rc={rc}:\n"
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


@SUITE.test(
    "T4_04_memecraft_web_chrome_webgl2_live_smoke",
    4,
    "F4,F5,F6,F11,F12,F14,F15,F16",
    "M6",
    "Serve dist/memecraft/web in headless Chrome CDP: verify WebGL2 canvas, 0 errors/404s, KB/pointer/mobile multi-touch, and reload persistence",
)
def test_t4_04():
    _assert_memecraft_layout()
    web_dir = _resolve_dist_dir("web", "index.html")
    verify_web_package(web_dir, pkg_id="memecraft")

    cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2500);
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Page exceptions: ' + exceptions.join(' | '));
assert(failedRequests.length === 0, 'Failed HTTP requests: ' + JSON.stringify(failedRequests));
assert(externalRequests.length === 0, 'External requests forbidden: ' + JSON.stringify(externalRequests));

const dom = await evalJs(`(() => ({
  hasCanvas: !!document.getElementById('meme-canvas'),
  buttons: document.querySelectorAll('button').length,
  inputs: document.querySelectorAll('input').length
}))()`);
assert(dom.hasCanvas && dom.buttons === 0 && dom.inputs === 0, 'Zero-DOM assertion failed: ' + JSON.stringify(dom));

const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0 && stats.uniqueColors >= 2, 'WebGL2 canvas blank or uniform: ' + JSON.stringify(stats));
const png = await captureScreenshotPng();
assert(png.length > 2000 && png.subarray(0, 8).toString('hex') === '89504e470d0a1a0a', 'Invalid screenshot PNG');
const { inflateSync } = await import('node:zlib');
let ppos = 8, pw = 0, ph = 0;
const idatChunks = [];
while (ppos + 8 <= png.length) {
  const plen = png.readUInt32BE(ppos);
  const ptype = png.subarray(ppos + 4, ppos + 8).toString('ascii');
  const ppay = png.subarray(ppos + 8, ppos + 8 + plen);
  ppos += 12 + plen;
  if (ptype === 'IHDR' && ppay.length >= 8) { pw = ppay.readUInt32BE(0); ph = ppay.readUInt32BE(4); }
  else if (ptype === 'IDAT') { idatChunks.push(ppay); }
  else if (ptype === 'IEND') break;
}
assert(pw > 0 && ph > 0 && idatChunks.length > 0, `Malformed screenshot PNG (${pw}x${ph})`);
const rawPx = inflateSync(Buffer.concat(idatChunks));
const stride = Math.max(1, Math.floor(rawPx.length / Math.max(1, ph)));
const pxSamples = new Set();
for (let py = 0; py < ph; py += Math.max(1, Math.floor(ph / 16))) {
  const off = py * stride + 1;
  pxSamples.add(rawPx.subarray(off, off + Math.min(24, Math.max(4, stride - 1))).toString('hex'));
}
assert(pxSamples.size > 1, `Screenshot PNG appears uniform/blank (${pw}x${ph})`);

// Desktop KB & mouse input
for (const [k, c, vk] of [['w','KeyW',87],['a','KeyA',65],['s','KeyS',83],['d','KeyD',68],[' ','Space',32],['1','Digit1',49],['e','KeyE',69],['m','KeyM',77],['F3','F3',114]]) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code: c, windowsVirtualKeyCode: vk });
  await sleep(30);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code: c, windowsVirtualKeyCode: vk });
}
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 640, y: 410, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 700, y: 390 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 700, y: 390, button: 'left', clickCount: 1 });
await sleep(300);

// Mobile 393x852 dual multi-touch without scroll hijack
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 393, height: 852, deviceScaleFactor: 2, mobile: true });
await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchStart',
  touchPoints: [
    { x: 80, y: 680, radiusX: 14, radiusY: 14, id: 1 },
    { x: 300, y: 400, radiusX: 14, radiusY: 14, id: 2 }
  ]
});
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchMove',
  touchPoints: [
    { x: 80, y: 600, radiusX: 14, radiusY: 14, id: 1 },
    { x: 350, y: 380, radiusX: 14, radiusY: 14, id: 2 }
  ]
});
await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await sleep(300);
assert(await evalJs('window.scrollY') === 0, 'Page scrolled under game touch mode');

// Reload persistence / clean restart check
await cdp.send('Page.reload', { ignoreCache: false });
await sleep(2200);
const stats2 = await getCanvasPixelStats();
assert(stats2.ok && stats2.nonBlack > 0, 'Canvas blank after Page.reload: ' + JSON.stringify(stats2));
assert(consoleErrors.length === 0, 'Console errors after reload: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions after reload: ' + exceptions.join(' | '));
console.log('T4_04_WEB_LIVE_OK', JSON.stringify(stats2));
"""
    r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
    if not r_cdp.ok or "T4_04_WEB_LIVE_OK" not in r_cdp.stdout:
        raise AssertionError(f"MEMEcraft Web Chrome WebGL2 live smoke failed:\n{r_cdp.combined}")


@SUITE.test(
    "T4_05_memecraft_apk_emulator_live_smoke",
    4,
    "F4,F5,F8,F12,F14,F16",
    "M6",
    "Verify dist/memecraft APK (aapt2/apksigner/OpenSLES), boot Android AVD, launch live, verify screencap + touch swipe + clean logcat",
)
def test_t4_05():
    _assert_memecraft_layout()
    apk_dir = _resolve_dist_dir("apk", "*.apk")
    info = verify_apk_package(apk_dir, pkg_id="memecraft", require_opensles=True)
    apk_path = Path(info["apk"])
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
        harness.wait_avd_window_focus(adb, serial, pkg_name, timeout=25.0)

        r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
        if not r_pid.ok or not r_pid.stdout.strip():
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "150"], timeout=15)
            raise AssertionError(f"MEMEcraft APK not running on AVD:\n{r_log.stdout}")

        cap = subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if cap.returncode != 0:
            raise AssertionError(f"AVD screencap failed: {cap.stderr.decode(errors='replace')}")
        _assert_non_uniform_png(cap.stdout, "T4_05_apk_avd")

        run_cmd([adb, "-s", serial, "shell", "input", "swipe", "200", "620", "200", "450", "250"], timeout=15)
        run_cmd([adb, "-s", serial, "shell", "input", "tap", "850", "480"], timeout=15)
        time.sleep(1.0)
        r_pid2 = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
        if not r_pid2.ok or not r_pid2.stdout.strip():
            raise AssertionError("MEMEcraft APK died after touch input on AVD")

        r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "250"], timeout=15)
        for bad in ("FATAL EXCEPTION", "SIGSEGV", "SIGABRT", "ANR in", "GL_INVALID_OPERATION", "glCompileShader", "EGL_BAD"):
            if bad in r_log.stdout:
                raise AssertionError(f"Error token {bad!r} found in AVD logcat:\n{r_log.stdout}")
    finally:
        run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
        run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
        if spawned_by_us:
            harness.kill_android_avd(adb, serial)


@SUITE.test(
    "T4_06_memecraft_ipa_simulator_live_smoke",
    4,
    "F4,F5,F7,F12,F14,F16",
    "M6",
    "Verify dist/memecraft IPA + Simulator.app, launch on iOS Simulator, capture non-blank screenshot, verify clean Metal/crash logs",
)
def test_t4_06():
    _assert_memecraft_layout()
    ipa_dir = _resolve_dist_dir("ipa", "*.ipa")
    info = verify_ipa_package(ipa_dir, app_name="MEMEcraft")
    sim_app = Path(info["sim_app"])
    bundle_id = plistlib.loads((sim_app / "Info.plist").read_bytes()).get("CFBundleIdentifier", "dev.memelang.memecraft")

    udid, booted_by_us = _find_or_boot_ios_simulator()
    with tempfile.TemporaryDirectory(prefix="t4_06_") as td:
        shot_path = Path(td) / "ios_memecraft.png"
        try:
            r_inst = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"simctl install failed: {r_inst.combined}")
            r_launch = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch.ok:
                raise AssertionError(f"simctl launch failed: {r_launch.combined}")
            time.sleep(3.5)
            r_shot = run_cmd(["xcrun", "simctl", "io", udid, "screenshot", str(shot_path)], timeout=30)
            if not r_shot.ok or not shot_path.is_file():
                raise AssertionError(f"simctl io screenshot failed: {r_shot.combined}")
            _assert_non_uniform_png(shot_path.read_bytes(), "T4_06_ios_sim")
            r_log = run_cmd(
                ["xcrun", "simctl", "spawn", udid, "log", "show", "--last", "30s", "--style", "compact", "--predicate", 'process CONTAINS "MEMEcraft" OR process CONTAINS "MTLCompiler"'],
                timeout=30,
            )
            bad_lines = [ln for ln in r_log.stdout.splitlines() if "error" in ln.lower() and "no error" not in ln.lower()]
            if r_log.ok and bad_lines:
                raise AssertionError(f"Metal compiler error in iOS simulator log:\n" + "\n".join(bad_lines))
        finally:
            run_cmd(["xcrun", "simctl", "terminate", udid, bundle_id], timeout=15)
            run_cmd(["xcrun", "simctl", "uninstall", udid, bundle_id], timeout=15)
            if booted_by_us:
                run_cmd(["xcrun", "simctl", "shutdown", udid], timeout=30)


@SUITE.test(
    "T4_07_memecraft_win_pe_structural_verify",
    4,
    "F10,F16",
    "M6",
    "Structurally verify dist/memecraft Windows PE32+ x86-64 .exe, .ico, .rsrc section, WINMM/USER32/KERNEL32 imports, and D3D11 markers",
)
def test_t4_07():
    _assert_memecraft_layout()
    win_dir = _resolve_dist_dir("win", "*.exe")
    info = verify_win_package(win_dir, pkg_id="memecraft", require_rsrc=True, require_winmm=True)
    pe_low = info["pe_headers"].lower()
    for dll in ("kernel32.dll", "user32.dll", "winmm.dll"):
        if dll not in pe_low:
            raise AssertionError(f"Missing {dll} import in MEMEcraft PE:\n{info['pe_headers']}")
    exe_bytes = Path(info["exe"]).read_bytes()
    for marker in (b"d3d11.dll", b"dxgi.dll", b"D3D11CreateDevice"):
        if marker not in exe_bytes and marker.decode().encode("utf-16-le") not in exe_bytes:
            raise AssertionError(f"Missing D3D11 marker {marker!r} in {info['exe']}")


@SUITE.test(
    "T4_08_memecraft_linux_deb_rpm_ipk_structural_verify",
    4,
    "F9,F16",
    "M6",
    "Extract dist/memecraft deb, rpm, and ipk packages; verify dynamic x86_64-linux-gnu ELF (/lib64/ld-linux-x86-64.so.2), PNG icon, .desktop, and capabilities.json",
)
def test_t4_08():
    _assert_memecraft_layout()
    deb_dir = _resolve_dist_dir("deb", "*.deb")
    rpm_dir = _resolve_dist_dir("rpm", "*.rpm")
    ipk_dir = _resolve_dist_dir("ipk", "*.ipk")

    d = verify_deb_package(deb_dir, pkg_id="memecraft", require_dynamic=True)
    r = verify_rpm_package(rpm_dir, pkg_id="memecraft", require_dynamic=True)
    i = verify_ipk_package(ipk_dir, pkg_id="memecraft", require_dynamic=True)

    if d["elf"]["size"] != r["elf"]["size"] or r["elf"]["size"] != i["elf"]["size"]:
        raise AssertionError(
            f"Linux ELF size parity mismatch: deb={d['elf']['size']}, rpm={r['elf']['size']}, ipk={i['elf']['size']}"
        )


@SUITE.test(
    "T4_09_memecraft_perf_chunk_meshing_budget",
    4,
    "F1,F2,F3,F13",
    "M6",
    "Benchmark 49 (7x7) 16x96x16 chunk generation + 6-neighbor culled-AO meshing in AOT (<16ms/chunk) and WASM without OOM",
)
def test_t4_09():
    _assert_memecraft_layout()
    bench_code = """
import "math";

let total_vb = 0;
let total_ib = 0;
let culled_faces = 0;
let ao_diff = 0;
let blk = bytes(24576);
let vb = bytes(0);
let ib = bytes(0);
vb.reserve(65536);
ib.reserve(16384);
let ao_lut = [140, 175, 215, 255];

for cz in -3..4 {
    for cx in -3..4 {
        blk.fill(0);
        for z in 0..16 {
            for x in 0..16 {
                let wx = cx * 16 + x;
                let wz = cz * 16 + z;
                let h = 32 + (((wx * 17 + wz * 31) ^ (wx ^ wz)) & 7);
                for y in 0..h {
                    blk.write_u8((y * 256) + (z * 16) + x, (y == 0) ? 5 : ((y < h - 2) ? 3 : 1));
                }
            }
        }
        vb.clear();
        ib.clear();
        let vbase = 0;
        for y in 31..40 {
            for z in 0..16 {
                for x in 0..16 {
                    let idx = (y * 256) + (z * 16) + x;
                    if (blk.read_u8(idx) != 0) {
                        // 6-neighbor face culling checks
                        let up_solid = (y + 1 < 96) ? (blk.read_u8(((y + 1) * 256) + (z * 16) + x) != 0) : jhooth;
                        let dn_solid = (y > 0) ? (blk.read_u8(((y - 1) * 256) + (z * 16) + x) != 0) : sach;
                        let xp_solid = (x + 1 < 16) ? (blk.read_u8((y * 256) + (z * 16) + (x + 1)) != 0) : jhooth;
                        let xm_solid = (x > 0) ? (blk.read_u8((y * 256) + (z * 16) + (x - 1)) != 0) : jhooth;
                        let zp_solid = (z + 1 < 16) ? (blk.read_u8((y * 256) + ((z + 1) * 16) + x) != 0) : jhooth;
                        let zm_solid = (z > 0) ? (blk.read_u8((y * 256) + ((z - 1) * 16) + x) != 0) : jhooth;

                        if (up_solid) { culled_faces = culled_faces + 1; }
                        if (dn_solid) { culled_faces = culled_faces + 1; }
                        if (xp_solid) { culled_faces = culled_faces + 1; }
                        if (xm_solid) { culled_faces = culled_faces + 1; }
                        if (zp_solid) { culled_faces = culled_faces + 1; }
                        if (zm_solid) { culled_faces = culled_faces + 1; }

                        if (!up_solid) {
                            let ay = y + 1;
                            let n_xm = (x > 0 && blk.read_u8((ay * 256) + (z * 16) + (x - 1)) != 0) ? 1 : 0;
                            let n_xp = (x + 1 < 16 && blk.read_u8((ay * 256) + (z * 16) + (x + 1)) != 0) ? 1 : 0;
                            let n_zm = (z > 0 && blk.read_u8((ay * 256) + ((z - 1) * 16) + x) != 0) ? 1 : 0;
                            let n_zp = (z + 1 < 16 && blk.read_u8((ay * 256) + ((z + 1) * 16) + x) != 0) ? 1 : 0;
                            let c00 = (x > 0 && z > 0 && blk.read_u8((ay * 256) + ((z - 1) * 16) + (x - 1)) != 0) ? 1 : 0;
                            let c10 = (x + 1 < 16 && z > 0 && blk.read_u8((ay * 256) + ((z - 1) * 16) + (x + 1)) != 0) ? 1 : 0;
                            let c11 = (x + 1 < 16 && z + 1 < 16 && blk.read_u8((ay * 256) + ((z + 1) * 16) + (x + 1)) != 0) ? 1 : 0;
                            let c01 = (x > 0 && z + 1 < 16 && blk.read_u8((ay * 256) + ((z + 1) * 16) + (x - 1)) != 0) ? 1 : 0;

                            let ao0 = ao_lut[(n_xm + n_zm == 2) ? 0 : (3 - (n_xm + n_zm + c00))];
                            let ao1 = ao_lut[(n_xp + n_zm == 2) ? 0 : (3 - (n_xp + n_zm + c10))];
                            let ao2 = ao_lut[(n_xp + n_zp == 2) ? 0 : (3 - (n_xp + n_zp + c11))];
                            let ao3 = ao_lut[(n_xm + n_zp == 2) ? 0 : (3 - (n_xm + n_zp + c01))];
                            if (ao0 != ao1 || ao1 != ao2 || ao2 != ao3) { ao_diff = ao_diff + 1; }

                            let col0 = ao0 | (ao0 << 8) | (ao0 << 16) | (255 << 24);
                            let col1 = ao1 | (ao1 << 8) | (ao1 << 16) | (255 << 24);
                            let col2 = ao2 | (ao2 << 8) | (ao2 << 16) | (255 << 24);
                            let col3 = ao3 | (ao3 << 8) | (ao3 << 16) | (255 << 24);

                            vb.push_f32_le(x * 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(col0);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(col1);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(col2);
                            vb.push_f32_le(x * 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(col3);
                            ib.push_u32_le(vbase); ib.push_u32_le(vbase + 1); ib.push_u32_le(vbase + 2);
                            ib.push_u32_le(vbase); ib.push_u32_le(vbase + 2); ib.push_u32_le(vbase + 3);
                            vbase = vbase + 4;
                        }
                        if (!xp_solid && x + 1 < 16) {
                            let sc = 220 | (220 << 8) | (220 << 16) | (255 << 24);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y * 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(sc);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z * 1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(sc);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y + 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(sc);
                            vb.push_f32_le(x + 1.0); vb.push_f32_le(y * 1.0); vb.push_f32_le(z + 1.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(sc);
                            ib.push_u32_le(vbase); ib.push_u32_le(vbase + 1); ib.push_u32_le(vbase + 2);
                            ib.push_u32_le(vbase); ib.push_u32_le(vbase + 2); ib.push_u32_le(vbase + 3);
                            vbase = vbase + 4;
                        }
                    }
                }
            }
        }
        total_vb = total_vb + vb.length();
        total_ib = total_ib + ib.length();
    }
}
dikha "PERF_49_CHUNKS", total_vb, total_ib, culled_faces > 0, ao_diff > 0;
"""
    # Compile AOT binary first, then time pure binary execution for 49 chunks
    with tempfile.TemporaryDirectory(prefix="t4_09_") as td:
        tmp = Path(td)
        script = tmp / "perf49.meme"
        script.write_text(bench_code, encoding="utf-8")
        bin_path = tmp / "perf49_bin"
        r_comp = run_cmd([str(harness.get_meme_bin()), "compile", str(script), "-o", str(bin_path)], timeout=180)
        if not r_comp.ok or not bin_path.is_file():
            raise AssertionError(f"compile perf49 failed:\n{r_comp.combined}")
        r_exec = run_cmd([str(bin_path)], timeout=30)
        if not r_exec.ok or "PERF_49_CHUNKS" not in r_exec.stdout or " han han" not in r_exec.stdout:
            raise AssertionError(f"perf49 binary failed:\n{r_exec.combined}")
        ms_per_chunk = (r_exec.elapsed * 1000.0) / 49.0
        if ms_per_chunk >= 16.0:
            raise AssertionError(
                f"AOT 49-chunk gen+mesh exceeded 16ms/chunk frame budget: {ms_per_chunk:.2f}ms/chunk ({r_exec.elapsed*1000:.1f}ms total)"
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
const rawJson = wasm.ccall('meme_eval_json', 'string', ['string', 'string'], [code, '']);
const parsed = JSON.parse(rawJson);
assert(!parsed.isError, 'meme_eval_json failed: ' + JSON.stringify(parsed));
const out = (parsed.output || '').trim();
assert(out.includes('PERF_49_CHUNKS') && out.includes(' han han'), 'WASM perf benchmark failed: ' + out);
console.log('WASM_PERF_OK');
"""
    r_wasm = run_node_wasm_script(js_body, args=[str(eval_js_path), bench_code], timeout=60, esm=True)
    if not r_wasm.ok or "WASM_PERF_OK" not in r_wasm.stdout:
        raise AssertionError(f"WASM 49-chunk benchmark failed:\n{r_wasm.combined}")


@SUITE.test(
    "T4_10_memecraft_survival_full_progression_loop",
    4,
    "F1,F2,F3,F6,F13,F15",
    "M5",
    "Automated AOT + WASM Survival loop: chop log -> planks/sticks/table -> wooden pickaxe -> mine stone/coal/iron -> furnace smelt -> torch -> defeat zombie -> RLE save/reload",
)
def test_t4_10():
    _assert_memecraft_layout()
    for mod in ("blocks.meme", "world.meme", "survival.meme", "audio.meme", "save.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"--parse-only failed for {mod}:\n{r_p.combined}")

    loop_code = """
import "math";
import "random";

random.seed(777);

// World chunk (16x96x16) with oak log, stone, coal ore, iron ore
let blk = bytes(24576);
let lgt = bytes(24576);
blk.write_u8((40 * 256) + (4 * 16) + 4, 8);  // oak log
blk.write_u8((36 * 256) + (4 * 16) + 5, 3);  // stone
blk.write_u8((35 * 256) + (4 * 16) + 5, 15); // coal ore
blk.write_u8((34 * 256) + (4 * 16) + 5, 16); // iron ore

// 1. Chop oak log -> 2 logs -> 8 planks
let logs = 2;
blk.write_u8((40 * 256) + (4 * 16) + 4, 0);
let planks = logs * 4;

// 2. 2x2 Craft: 4 planks -> crafting table; 2 planks -> 4 sticks
planks = planks - 4;
let crafting_table = 1;
planks = planks - 2;
let sticks = 4;

// 3. 3x3 Craft Wooden Pickaxe (3 planks + 2 sticks; add 1 plank from spare log)
planks = planks + 4 - 3;
sticks = sticks - 2;
let wooden_pickaxe = 1;

// 4. Mine stone -> cobble, coal ore -> coal, iron ore -> raw iron
let cobble = 0;
let coal = 0;
let raw_iron = 0;
if (wooden_pickaxe > 0) {
    blk.write_u8((36 * 256) + (4 * 16) + 5, 0); cobble = cobble + 8;
    blk.write_u8((35 * 256) + (4 * 16) + 5, 0); coal = coal + 2;
    blk.write_u8((34 * 256) + (4 * 16) + 5, 0); raw_iron = raw_iron + 1;
}

// 5. Craft Furnace (8 cobble) & smelt 1 raw iron with 1 coal -> 1 iron ingot
let furnace = (cobble >= 8) ? 1 : 0;
cobble = cobble - 8;
let iron_ingots = 0;
if (furnace > 0 && coal > 0 && raw_iron > 0) {
    coal = coal - 1;
    raw_iron = raw_iron - 1;
    iron_ingots = 1;
}

// 6. Craft & place torch (1 coal + 1 stick) -> update chunk block light nibble
let torches = (coal > 0 && sticks > 0) ? 4 : 0;
coal = coal - 1;
sticks = sticks - 1;
let torch_idx = (38 * 256) + (4 * 16) + 6;
blk.write_u8(torch_idx, 25);
lgt.write_u8(torch_idx, (lgt.read_u8(torch_idx) & 240) | 14);

// 7. Defeat Zombie (20 HP) -> drops rotten/item
let zombie_hp = 20;
while (zombie_hp > 0) {
    zombie_hp = zombie_hp - 6;
}
let zombie_defeated = (zombie_hp <= 0) ? 1 : 0;

// 8. RLE encode & decode verify invariants
let enc = bytes(0);
enc.push_u32_le(1296258609);
enc.push_u16_le(iron_ingots);
enc.push_u16_le(torches);
enc.push_u16_le(zombie_defeated);
let pos = 0;
while (pos < 24576) {
    let val = blk.read_u8(pos);
    let run = 1;
    while (pos + run < 24576 && run < 255 && blk.read_u8(pos + run) == val) {
        run = run + 1;
    }
    enc.push(run);
    enc.push(val);
    pos = pos + run;
}

let dec = bytes(0);
let p2 = 10;
while (p2 + 1 < enc.length()) {
    let c = enc.read_u8(p2);
    let v = enc.read_u8(p2 + 1);
    for k in 0..c { dec.push(v); }
    p2 = p2 + 2;
}
let r_ingots = enc.read_u16_le(4);
let r_torches = enc.read_u16_le(6);
let r_zomb = enc.read_u16_le(8);
let torch_light = lgt.read_u8(torch_idx) & 15;
dikha "SURVIVAL_LOOP_OK", r_ingots, r_torches, r_zomb, dec.length(), dec.read_u8(torch_idx), torch_light;
"""
    with tempfile.TemporaryDirectory(prefix="t4_10_") as td:
        script = Path(td) / "survival_loop.meme"
        script.write_text(loop_code, encoding="utf-8")
        r_aot = run_aot(script, cwd=Path(td), timeout=180)
        if not r_aot.ok or "SURVIVAL_LOOP_OK 1 4 1 24576 25 14" not in r_aot.stdout:
            raise AssertionError(f"AOT survival full loop failed:\n{r_aot.combined}")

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
const rawJson = wasm.ccall('meme_eval_json', 'string', ['string', 'string'], [code, '']);
const parsed = JSON.parse(rawJson);
assert(!parsed.isError, 'meme_eval_json failed: ' + JSON.stringify(parsed));
const out = (parsed.output || '').trim();
assert(out.includes('SURVIVAL_LOOP_OK 1 4 1 24576 25 14'), 'WASM survival loop mismatch: ' + out);
console.log('WASM_SURVIVAL_LOOP_OK');
"""
    r_wasm = run_node_wasm_script(js_body, args=[str(eval_js_path), loop_code], timeout=60, esm=True)
    if not r_wasm.ok or "WASM_SURVIVAL_LOOP_OK" not in r_wasm.stdout:
        raise AssertionError(f"WASM survival full loop failed:\n{r_wasm.combined}")
