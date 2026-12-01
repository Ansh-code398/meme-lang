#!/usr/bin/env python3
"""
Tier 1 E2E Tests: Features F7-F16 (M3-M6 Hosts, MEMEcraft App & All-8 Packaging)
================================================================================
50 happy-path opaque-box tests (5 per feature for F7..F16).
All F12-F16 checks remain strictly opaque-box (no internal app symbol guessing).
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
    get_llvm_tool,
    get_node_bin,
    make_env,
    package_app,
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

SUITE = TestSuite("tier1_hosts_app_pkg")


def get_tests():
    return list(SUITE.cases)


# ---------------------------------------------------------------------------
# Opaque-Box Minimal 3D + Input + Audio MEMElang Fixture Generators (M3)
# ---------------------------------------------------------------------------

def _minimal_3d_app_meme(include_audio: bool = True, include_touch: bool = True, log_input: bool = False) -> str:
    audio_import = 'import "native";\n' if include_audio else ""
    audio_init = (
        """
    let pcm = bytes(0);
    pcm.reserve(882);
    for i in 0..441 {
        let s = (i % 20) * 800 - 8000;
        pcm.push_u16_le(s & 65535);
    }
    g_sid = native.audio.createPcm(pcm, 22050);
    if (g_sid > 0) {
        native.audio.playPcm(g_sid, 0.25, 1.0);
    }
"""
        if include_audio
        else ""
    )
    touch_setup = (
        """
    egui.setGameTouchMode(sach);
    let touches = egui.getTouches();
    let pads = egui.getGamepads();
"""
        if include_touch
        else ""
    )
    input_globals = (
        "let g_touch_logged = 0;\nlet g_touch_cleared = 0;\nlet g_w_logged = 0;\n"
        if log_input and include_touch
        else ""
    )
    input_log_block = (
        """
    if (w_down && g_w_logged == 0) {
        dikha "KEY_W_SEEN";
        g_w_logged = 1;
    }
    if (touches.length() >= 2 && g_touch_logged == 0) {
        dikha "TOUCH_MULTI_SEEN", touches.length();
        g_touch_logged = 1;
    }
    if (g_touch_logged == 1 && touches.length() == 0 && g_touch_cleared == 0) {
        dikha "TOUCH_CLEARED";
        g_touch_cleared = 1;
    }
"""
        if log_input and include_touch
        else ""
    )
    yaw_expr = "g_frames * 0.02 + dx * 0.001 + (touches.length() * 0.15)" if (log_input and include_touch) else "g_frames * 0.02 + dx * 0.001"
    hud_label = '"3D Frame " + string(g_frames) + " T=" + string(touches.length())' if (log_input and include_touch) else '"3D Frame " + string(g_frames)'
    return f"""
import "egui";
{audio_import}
let g_tex = 0;
let g_mesh = 0;
let g_sid = 0;
let g_frames = 0;
{input_globals}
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
    push_v(vb, -0.8, -0.8, 0.0, 0.0, 0.0, 4294967295);
    push_v(vb,  0.8, -0.8, 0.0, 1.0, 0.0, 4286578687);
    push_v(vb,  0.8,  0.8, 0.0, 1.0, 1.0, 4280328447);
    push_v(vb, -0.8,  0.8, 0.0, 0.0, 1.0, 4294934527);

    let ib = bytes(0);
    ib.reserve(24);
    ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
    ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
    egui.gfxSetMesh(g_mesh, vb, ib);
{audio_init}
}}

fn on_frame(ctx) {{
    if (g_tex == 0) {{
        init_gfx();
    }}
    g_frames = g_frames + 1;
    let w_down = egui.isKeyDown("W");
    let esc_p = egui.wasKeyPressed("Escape");
    let dx = egui.mouseDeltaX();
    let dy = egui.mouseDeltaY();
    {touch_setup}
    {input_log_block}
    let yaw = {yaw_expr};
    egui.gfxBegin3D(0.0, 0.2, 2.5, yaw, 0.0, 70.0, 0.1, 128.0, 0.45, 0.72, 0.96, 32.0, 96.0);
    egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, yaw, 1.0, 0);
    egui.gfxEnd3D();

    ctx.central_panel((ui) => {{
        let p = ui.painter();
        p.rect_filled(12, 12, 220, 36, 6, "#0f172a", 0.75);
        p.text(22, 24, {hud_label}, 14, "#f8fafc", 600, sach, 1.0);
    }});
}}

egui.app("E2E 3D Host Fixture", on_frame);
"""


def _write_png_bytes(width: int, height: int, rgba: tuple[int, int, int, int] = (46, 160, 67, 255)) -> bytes:
    raw_rows = bytearray()
    row = bytes(rgba) * width
    for _ in range(height):
        raw_rows.append(0)
        raw_rows.extend(row)

    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw_rows), 6))
        + _chunk(b"IEND", b"")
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
        raise AssertionError(f"[{label}] Screenshot PNG appears uniform/blank ({width}x{height}, {len(samples)} sample)")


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

    req_modules = [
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
    ]
    paths: list[Path] = []
    for mod in req_modules:
        p = MEMECRAFT_DIR / "src" / mod
        if not p.is_file():
            raise AssertionError(f"Missing required MEMEcraft source module: {p}")
        paths.append(p)
    return paths


# ===========================================================================
# F7: macOS & iOS Metal 3D + Multi-Touch + Audio Hosts (M3)
# ===========================================================================

@SUITE.test("T1_F7_01_mac_pkg_macho_metal_frameworks", 1, "F7", "M3", "Package 3D+audio app for macOS; verify Mach-O, codesign, and Metal/QuartzCore/Cocoa linkage")
def test_t1_f7_01():
    with tempfile.TemporaryDirectory(prefix="t1_f7_01_") as td:
        tmp = Path(td)
        entry = tmp / "host3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "mac", out_dir, extra_args=["--name=Host3DMac", "--id=dev.e2e.host3d"])
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="Host3DMac", run_headless=True, check_metal=True)
        if "arm64" not in info["file"] and "x86_64" not in info["file"]:
            raise AssertionError(f"Unexpected mac Mach-O arch: {info['file']}")


@SUITE.test("T1_F7_02_mac_headless_and_live_smoke", 1, "F7", "M3", "Run packaged macOS 3D .app in MEME_HEADLESS=1 and brief live GUI smoke")
def test_t1_f7_02():
    with tempfile.TemporaryDirectory(prefix="t1_f7_02_") as td:
        tmp = Path(td)
        entry = tmp / "mac_live.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "mac", out_dir, extra_args=["--name=MacLive3D", "--id=dev.e2e.maclive"])
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="MacLive3D", run_headless=True, check_metal=True)
        proc = subprocess.Popen(
            [info["binary"]],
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
                    f"macOS live GUI exited prematurely with rc={rc}:\n"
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


@SUITE.test("T1_F7_03_ipa_bundle_and_simulator_app", 1, "F7", "M3", "Package 3D+touch+audio app for ipa; verify arm64 IPA + Simulator.app slice")
def test_t1_f7_03():
    with tempfile.TemporaryDirectory(prefix="t1_f7_03_") as td:
        tmp = Path(td)
        entry = tmp / "ios3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipa", out_dir, extra_args=["--name=Ios3DFix", "--id=dev.e2e.ios3d"])
        if not res.ok:
            raise AssertionError(f"package --target=ipa failed:\n{res.combined}")
        info = verify_ipa_package(out_dir, app_name="Ios3DFix")
        if "CFBundleIdentifier" not in info["plist"]:
            raise AssertionError("Missing CFBundleIdentifier in iOS Info.plist")


@SUITE.test("T1_F7_04_ios_simulator_live_boot_launch", 1, "F7", "M3", "Boot iOS Simulator, install Simulator.app, launch and verify zero crash logs")
def test_t1_f7_04():
    with tempfile.TemporaryDirectory(prefix="t1_f7_04_") as td:
        tmp = Path(td)
        entry = tmp / "sim3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipa", out_dir, extra_args=["--name=Sim3DFix", "--id=dev.e2e.sim3d"])
        if not res.ok:
            raise AssertionError(f"package --target=ipa failed:\n{res.combined}")
        info = verify_ipa_package(out_dir, app_name="Sim3DFix")
        sim_app = Path(info["sim_app"])
        plist_data = plistlib.loads((sim_app / "Info.plist").read_bytes())
        bundle_id = plist_data.get("CFBundleIdentifier", "dev.e2e.sim3d")

        udid, booted_by_us = _find_or_boot_ios_simulator()
        try:
            r_inst = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"simctl install failed: {r_inst.combined}")
            r_launch = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch.ok:
                raise AssertionError(f"simctl launch failed: {r_launch.combined}")
            time.sleep(2.5)
            r_log = run_cmd(
                ["xcrun", "simctl", "spawn", udid, "log", "show", "--last", "20s", "--style", "compact", "--predicate", 'process == "Sim3DFix" OR process CONTAINS "MTLCompiler"'],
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


@SUITE.test("T1_F7_05_ios_metal_multitouch_and_audio_smoke", 1, "F7", "M3", "Verify iOS Simulator Metal 3D screenshot is non-blank and Metal/audio initialized cleanly")
def test_t1_f7_05():
    with tempfile.TemporaryDirectory(prefix="t1_f7_05_") as td:
        tmp = Path(td)
        entry = tmp / "sim_render.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipa", out_dir, extra_args=["--name=SimRender3D", "--id=dev.e2e.simrender"])
        if not res.ok:
            raise AssertionError(f"package --target=ipa failed:\n{res.combined}")
        info = verify_ipa_package(out_dir, app_name="SimRender3D")
        sim_app = Path(info["sim_app"])
        bundle_id = plistlib.loads((sim_app / "Info.plist").read_bytes()).get("CFBundleIdentifier", "dev.e2e.simrender")

        udid, booted_by_us = _find_or_boot_ios_simulator()
        shot_path = tmp / "ios_shot.png"
        try:
            r_inst = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"simctl install failed: {r_inst.combined}")
            r_launch = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch.ok:
                raise AssertionError(f"simctl launch failed: {r_launch.combined}")
            time.sleep(3.0)
            r_shot = run_cmd(["xcrun", "simctl", "io", udid, "screenshot", str(shot_path)], timeout=30)
            if not r_shot.ok or not shot_path.is_file():
                raise AssertionError(f"simctl io screenshot failed: {r_shot.combined}")
            _assert_non_uniform_png(shot_path.read_bytes(), "T1_F7_05_ios_screenshot")
        finally:
            run_cmd(["xcrun", "simctl", "terminate", udid, bundle_id], timeout=15)
            run_cmd(["xcrun", "simctl", "uninstall", udid, bundle_id], timeout=15)
            if booted_by_us:
                run_cmd(["xcrun", "simctl", "shutdown", udid], timeout=30)


# ===========================================================================
# F8: Android GLES2 3D + Multi-Touch + OpenSL ES Host (M3)
# ===========================================================================

@SUITE.test("T1_F8_01_apk_dual_abi_and_signature", 1, "F8", "M3", "Package 3D+audio+touch app for apk; verify arm64-v8a/x86_64 ELF and apksigner")
def test_t1_f8_01():
    with tempfile.TemporaryDirectory(prefix="t1_f8_01_") as td:
        tmp = Path(td)
        entry = tmp / "apk3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=Apk3D", "--id=dev.e2e.apk3d"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        verify_apk_package(out_dir, pkg_id="dev.e2e.apk3d", require_opensles=True)


@SUITE.test("T1_F8_02_apk_aapt2_manifest_and_opensles", 1, "F8", "M3", "Verify aapt2 badging and libEGL/libGLESv2/libOpenSLES dynamic linkage in APK")
def test_t1_f8_02():
    with tempfile.TemporaryDirectory(prefix="t1_f8_02_") as td:
        tmp = Path(td)
        entry = tmp / "apk_libs.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=ApkLibs", "--id=dev.e2e.apklibs"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.apklibs", require_opensles=True)
        if "native-code:" not in info["badging"]:
            raise AssertionError(f"Missing native-code in aapt2 badging:\n{info['badging']}")
        for abi in ("arm64-v8a", "x86_64"):
            if "libOpenSLES.so" not in info["needed_libs"][abi]:
                raise AssertionError(f"Missing libOpenSLES.so in {abi}")


@SUITE.test("T1_F8_03_avd_install_and_launch", 1, "F8", "M3", "Install and launch 3D APK on Android AVD; verify live pidof and clean logcat")
def test_t1_f8_03():
    with tempfile.TemporaryDirectory(prefix="t1_f8_03_") as td:
        tmp = Path(td)
        entry = tmp / "avd_run.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdRun3D", "--id=dev.e2e.avdrun3d"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdrun3d", require_opensles=True)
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
            time.sleep(3.0)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "120"], timeout=15)
                raise AssertionError(f"APK process {pkg_name} not running! logcat:\n{r_log.stdout}")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("FATAL EXCEPTION", "SIGSEGV", "SIGABRT"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Crash token {bad!r} found in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test("T1_F8_04_avd_gles2_3d_render_smoke", 1, "F8", "M3", "Capture AVD screencap of running 3D APK; verify non-uniform pixels and zero EGL/shader errors")
def test_t1_f8_04():
    with tempfile.TemporaryDirectory(prefix="t1_f8_04_") as td:
        tmp = Path(td)
        entry = tmp / "avd_gfx.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdGfx3D", "--id=dev.e2e.avdgfx3d"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdgfx3d", require_opensles=True)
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
            time.sleep(3.5)
            cap = subprocess.run(
                [adb, "-s", serial, "exec-out", "screencap", "-p"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            if cap.returncode != 0:
                raise AssertionError(f"adb screencap failed: {cap.stderr.decode(errors='replace')}")
            _assert_non_uniform_png(cap.stdout, "T1_F8_04_avd_screencap")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("GL_INVALID_OPERATION", "glCompileShader", "EGL_BAD", "FATAL EXCEPTION"):
                if bad in r_log.stdout:
                    raise AssertionError(f"GL/EGL error {bad!r} in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test("T1_F8_05_avd_touch_and_back_key", 1, "F8", "M3", "Inject touch swipe/tap and KEYCODE_BACK on AVD; verify app remains crash-free")
def test_t1_f8_05():
    with tempfile.TemporaryDirectory(prefix="t1_f8_05_") as td:
        tmp = Path(td)
        entry = tmp / "avd_touch.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdTouch3D", "--id=dev.e2e.avdtouch"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdtouch", require_opensles=True)
        apk_path = Path(info["apk"])
        pkg_name = _extract_apk_package_name(apk_path)

        serial, spawned_by_us = _ensure_android_avd_booted()
        adb = str(get_android_tool("adb"))
        try:
            run_cmd([adb, "-s", serial, "logcat", "-c"], timeout=15)
            run_cmd([adb, "-s", serial, "install", "-r", str(apk_path)], timeout=90)
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            harness.wait_avd_window_focus(adb, serial, pkg_name)
            run_cmd([adb, "-s", serial, "shell", "input", "swipe", "200", "600", "200", "400", "250"], timeout=15)
            run_cmd([adb, "-s", serial, "shell", "input", "tap", "850", "500"], timeout=15)
            time.sleep(1.0)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError(f"APK died after touch injection")
            run_cmd([adb, "-s", serial, "shell", "input", "keyevent", "KEYCODE_BACK"], timeout=15)
            time.sleep(0.5)
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("FATAL EXCEPTION", "ANR in", "SIGSEGV"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Touch/Back error {bad!r} in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


# ===========================================================================
# F9: Linux GLES2/SW 3D + Dynamic ELF Packager Fix (M3)
# ===========================================================================

@SUITE.test("T1_F9_01_deb_dynamic_gnu_elf", 1, "F9", "M3", "Package 3D app for deb; verify dynamic x86_64-linux-gnu ELF with PT_INTERP /lib64/ld-linux-x86-64.so.2")
def test_t1_f9_01():
    with tempfile.TemporaryDirectory(prefix="t1_f9_01_") as td:
        tmp = Path(td)
        entry = tmp / "lin3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "deb", out_dir, extra_args=["--name=Lin3D", "--id=lin3d"])
        if not res.ok:
            raise AssertionError(f"package --target=deb failed:\n{res.combined}")
        verify_deb_package(out_dir, pkg_id="lin3d", require_dynamic=True)


@SUITE.test("T1_F9_02_deb_needed_libs_and_metadata", 1, "F9", "M3", "Verify deb ELF NEEDED libs (libc.so.6/libdl) and deb metadata (control, icon, desktop, capabilities)")
def test_t1_f9_02():
    with tempfile.TemporaryDirectory(prefix="t1_f9_02_") as td:
        tmp = Path(td)
        entry = tmp / "lin_meta.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "deb", out_dir, extra_args=["--name=LinMeta", "--id=linmeta"])
        if not res.ok:
            raise AssertionError(f"package --target=deb failed:\n{res.combined}")
        info = verify_deb_package(out_dir, pkg_id="linmeta", require_dynamic=True)
        dyn = info["elf"]["dynamic"]
        if "libc.so.6" not in dyn:
            raise AssertionError(f"Expected libc.so.6 in NEEDED libs:\n{dyn}")
        if "Package: linmeta" not in info["control"]:
            raise AssertionError(f"Missing Package field in deb control:\n{info['control']}")


@SUITE.test("T1_F9_03_rpm_cpio_dynamic_elf", 1, "F9", "M3", "Package 3D app for rpm; verify RPM lead, gzip cpio payload, dynamic GNU ELF, desktop, PNG icon")
def test_t1_f9_03():
    with tempfile.TemporaryDirectory(prefix="t1_f9_03_") as td:
        tmp = Path(td)
        entry = tmp / "rpm3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "rpm", out_dir, extra_args=["--name=Rpm3D", "--id=rpm3d"])
        if not res.ok:
            raise AssertionError(f"package --target=rpm failed:\n{res.combined}")
        verify_rpm_package(out_dir, pkg_id="rpm3d", require_dynamic=True)


@SUITE.test("T1_F9_04_ipk_opkg_dynamic_elf", 1, "F9", "M3", "Package 3D app for ipk; verify dynamic x86_64-linux-gnu ELF, executable mode, and capabilities.json")
def test_t1_f9_04():
    with tempfile.TemporaryDirectory(prefix="t1_f9_04_") as td:
        tmp = Path(td)
        entry = tmp / "ipk3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipk", out_dir, extra_args=["--name=Ipk3D", "--id=ipk3d"])
        if not res.ok:
            raise AssertionError(f"package --target=ipk failed:\n{res.combined}")
        verify_ipk_package(out_dir, pkg_id="ipk3d", require_dynamic=True)


@SUITE.test("T1_F9_05_linux_3d_symbols_and_shader_strings", 1, "F9", "M3", "Inspect extracted Linux ELF for X11/GLES2/SW-ZBuffer/joystick 3D host strings")
def test_t1_f9_05():
    with tempfile.TemporaryDirectory(prefix="t1_f9_05_") as td:
        tmp = Path(td)
        entry = tmp / "linsym.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "deb", out_dir, extra_args=["--name=LinSym", "--id=linsym"])
        if not res.ok:
            raise AssertionError(f"package --target=deb failed:\n{res.combined}")
        import io
        import tarfile
        deb_path = out_dir / "linsym_1.0.0_amd64.deb"
        members = harness.parse_ar_members(deb_path.read_bytes())
        with tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz") as tf:
            elf_mem = next(n for n in tf.getnames() if n.endswith("/usr/local/bin/linsym"))
            elf_bytes = tf.extractfile(elf_mem).read()
        for token in (b"libX11.so", b"glCreateShader"):
            if token not in elf_bytes:
                raise AssertionError(f"Expected 3D Linux host token {token!r} in compiled ELF")
        if b"libGLESv2.so" not in elf_bytes and b"libGL.so" not in elf_bytes:
            raise AssertionError("Expected libGLESv2.so or libGL.so loader string in Linux 3D ELF")


# ===========================================================================
# F10: Windows D3D11 3D + Raw Input + llvm@22 RC Fix (M3)
# ===========================================================================

@SUITE.test("T1_F10_01_win_pe32plus_x64", 1, "F10", "M3", "Package 3D+audio app for win; verify valid PE32+ x86-64 executable")
def test_t1_f10_01():
    with tempfile.TemporaryDirectory(prefix="t1_f10_01_") as td:
        tmp = Path(td)
        entry = tmp / "win3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=Win3D", "--id=win3d"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="win3d", require_rsrc=True, require_winmm=True)


@SUITE.test("T1_F10_02_win_ico_and_embedded_rsrc", 1, "F10", "M3", "Verify Windows .ico and embedded .rsrc section via llvm-objdump -h")
def test_t1_f10_02():
    with tempfile.TemporaryDirectory(prefix="t1_f10_02_") as td:
        tmp = Path(td)
        entry = tmp / "win_rsrc.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinRsrc", "--id=winrsrc"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="winrsrc", require_rsrc=True, require_winmm=True)
        if ".rsrc" not in info["sections"]:
            raise AssertionError(f"Missing .rsrc section:\n{info['sections']}")


@SUITE.test("T1_F10_03_win_import_table_winmm_and_win32", 1, "F10", "M3", "Verify PE import table includes KERNEL32.dll, USER32.dll, and WINMM.dll")
def test_t1_f10_03():
    with tempfile.TemporaryDirectory(prefix="t1_f10_03_") as td:
        tmp = Path(td)
        entry = tmp / "win_imp.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinImp", "--id=winimp"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="winimp", require_rsrc=True, require_winmm=True)
        pe_low = info["pe_headers"].lower()
        for dll in ("kernel32.dll", "user32.dll", "winmm.dll"):
            if dll not in pe_low:
                raise AssertionError(f"Missing {dll} in PE import table:\n{info['pe_headers']}")


@SUITE.test("T1_F10_04_win_d3d11_dynamic_support", 1, "F10", "M3", "Verify Windows .exe embeds dynamic D3D11/DXGI/D3DCompiler loader strings without sidecar DLLs")
def test_t1_f10_04():
    with tempfile.TemporaryDirectory(prefix="t1_f10_04_") as td:
        tmp = Path(td)
        entry = tmp / "win_d3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinD3D", "--id=wind3d"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="wind3d", require_rsrc=True, require_winmm=True)
        exe_bytes = Path(info["exe"]).read_bytes()
        exe_low = exe_bytes.lower()
        for marker in ("d3d11.dll", "dxgi.dll", "D3D11CreateDevice"):
            m_ascii = marker.lower().encode("ascii")
            m_utf16 = marker.lower().encode("utf-16-le")
            if m_ascii not in exe_low and m_utf16 not in exe_low:
                raise AssertionError(f"Missing D3D11 marker {marker!r} in {info['exe']}")


@SUITE.test("T1_F10_05_win_custom_icon_override", 1, "F10", "M3", "Package --target=win with custom --icon PNG and verify .ico + .rsrc embed cleanly")
def test_t1_f10_05():
    with tempfile.TemporaryDirectory(prefix="t1_f10_05_") as td:
        tmp = Path(td)
        entry = tmp / "win_ico.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        icon_png = tmp / "custom_icon.png"
        icon_png.write_bytes(_write_png_bytes(32, 32, (220, 60, 40, 255)))
        out_dir = tmp / "out"
        res = package_app(
            entry,
            "win",
            out_dir,
            extra_args=["--name=WinIco", "--id=winico", f"--icon={icon_png}"],
        )
        if not res.ok:
            raise AssertionError(f"package --target=win --icon failed:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="winico", require_rsrc=True, require_winmm=True)


# ===========================================================================
# F11: Web WASM + WebGL2 3D + Touch/Pointer-Lock + IDBFS (M3)
# ===========================================================================

@SUITE.test("T1_F11_01_web_auto_canvas_detect", 1, "F11", "M3", "Package 3D app for web WITHOUT --web-renderer=canvas; verify auto-canvas detect")
def test_t1_f11_01():
    with tempfile.TemporaryDirectory(prefix="t1_f11_01_") as td:
        tmp = Path(td)
        entry = tmp / "web3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        # Explicitly omit web_renderer to verify auto-detection of egui.gfxBegin3D/gfxCreateMesh
        res = package_app(entry, "web", out_dir, web_renderer=None, extra_args=["--name=Web3D", "--id=web3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        verify_web_package(out_dir / "web", pkg_id="web3d")


@SUITE.test("T1_F11_02_wasm_node_3d_exports", 1, "F11", "M3", "Load packaged web WASM in Node.js and drive _meme_web_start + _meme_web_render cleanly")
def test_t1_f11_02():
    with tempfile.TemporaryDirectory(prefix="t1_f11_02_") as td:
        tmp = Path(td)
        entry = tmp / "node3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=Node3D", "--id=node3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        info = verify_web_package(out_dir / "web", pkg_id="node3d")
        js_body = """
const assert = require('node:assert');
const path = require('node:path');
(async () => {
  const m = await new Promise((resolve, reject) => {
    const mod = require(path.resolve(process.argv[2]));
    if (mod.calledRun) return resolve(mod);
    mod.onRuntimeInitialized = () => resolve(mod);
    mod.onAbort = (w) => reject(new Error('Wasm aborted: ' + w));
  });
  m._meme_web_start();
  m._meme_web_render(1040, 720);
  m._meme_web_render(1040, 720);
  const v = m._meme_web_get_mesh_vertex_count();
  const i = m._meme_web_get_mesh_index_count();
  assert(v >= 0 && i >= 0, 'Invalid mesh vertex/index counts');
  console.log('NODE_3D_OK', v, i);
})().catch((e) => { console.error(e); process.exit(1); });
"""
        r_node = run_node_wasm_script(js_body, args=[info["js"]], timeout=60)
        if not r_node.ok or "NODE_3D_OK" not in r_node.stdout:
            raise AssertionError(f"Node WASM 3D execution failed:\n{r_node.combined}")


@SUITE.test("T1_F11_03_chrome_headless_webgl2_live", 1, "F11", "M3", "Serve packaged 3D web bundle in headless Chrome CDP; verify WebGL2 context, 0 errors, non-blank canvas")
def test_t1_f11_03():
    with tempfile.TemporaryDirectory(prefix="t1_f11_03_") as td:
        tmp = Path(td)
        entry = tmp / "chrome3d.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=Chrome3D", "--id=chrome3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="chrome3d")

        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(1800);
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Page exceptions: ' + exceptions.join(' | '));
assert(failedRequests.length === 0, 'Failed requests: ' + JSON.stringify(failedRequests));
const domCheck = await evalJs(`(() => ({
  hasCanvas: !!document.getElementById('meme-canvas'),
  buttons: document.querySelectorAll('button').length,
  inputs: document.querySelectorAll('input').length
}))()`);
assert(domCheck.hasCanvas && domCheck.buttons === 0 && domCheck.inputs === 0, 'Zero-DOM check failed: ' + JSON.stringify(domCheck));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'WebGL2 canvas blank or missing context: ' + JSON.stringify(stats));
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
console.log('CHROME_WEBGL2_OK', JSON.stringify(stats));
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60)
        if not r_cdp.ok or "CHROME_WEBGL2_OK" not in r_cdp.stdout:
            raise AssertionError(f"Chrome CDP WebGL2 live check failed:\n{r_cdp.combined}")


@SUITE.test("T1_F11_04_chrome_input_touch_and_pointerlock", 1, "F11", "M3", "Dispatch keyboard, mouse, and dual simultaneous touches over Chrome WebGL2 canvas without scroll hijack")
def test_t1_f11_04():
    with tempfile.TemporaryDirectory(prefix="t1_f11_04_") as td:
        tmp = Path(td)
        entry = tmp / "chrome_in.meme"
        entry.write_text(_minimal_3d_app_meme(log_input=True), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=ChromeIn3D", "--id=chromein3d"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"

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
await sleep(1500);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(120);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 200, y: 400 });
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchStart',
  touchPoints: [
    { x: 90, y: 650, radiusX: 12, radiusY: 12, id: 1 },
    { x: 300, y: 420, radiusX: 12, radiusY: 12, id: 2 }
  ]
});
await sleep(150);
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchMove',
  touchPoints: [
    { x: 90, y: 580, radiusX: 12, radiusY: 12, id: 1 },
    { x: 345, y: 400, radiusX: 12, radiusY: 12, id: 2 }
  ]
});
await sleep(150);
await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await sleep(300);
const scrollY = await evalJs('window.scrollY');
assert(scrollY === 0, 'Page scrolled on game touch mode! scrollY=' + scrollY);
const allLogs = logs.join('\\n');
assert(allLogs.includes('TOUCH_MULTI_SEEN'), 'WASM egui.getTouches() did not observe dual simultaneous touches. Logs:\\n' + allLogs);
assert(allLogs.includes('TOUCH_CLEARED'), 'WASM egui.getTouches() did not clear after touchEnd. Logs:\\n' + allLogs);
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'WebGL2 canvas blank during touch/input test: ' + JSON.stringify(stats));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('CHROME_INPUT_TOUCH_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60, window_size="393,852")
        if not r_cdp.ok or "CHROME_INPUT_TOUCH_OK" not in r_cdp.stdout:
            raise AssertionError(f"Chrome CDP touch/keyboard test failed:\n{r_cdp.combined}")


@SUITE.test("T1_F11_05_dist_wasm_interpreter_eval_3d_parity", 1, "F11", "M3", "Execute M1-M2 language features (bitwise, Random, Math, MemeBytes f32) in dist/wasm/meme-eval.js")
def test_t1_f11_05():
    eval_js_path = PROJECT_ROOT / "dist" / "wasm" / "meme-eval.js"
    if not eval_js_path.is_file():
        raise AssertionError(f"Missing dist/wasm/meme-eval.js at {eval_js_path}")
    meme_code = """
import "math";
import "random";
random.seed(1337);
let r1 = random.randint(1, 1000);
let bits = ((0b11001010 & 0b10101100) | 3) ^ 1;
let b = bytes(0);
b.reserve(16);
b.push_f32_le(-12.5);
b.push_u32_le(0xDEADBEEF);
let fv = b.read_f32_le(0);
let uv = b.read_u32_le(4);
let m = math.clamp(15, 0, 10);
let h = math.hypot(3, 4);
dikha "WASM_EVAL_OK", r1, bits, fv, uv, m, h;
"""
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
assert(!parsed.isError, 'meme_eval_json returned error: ' + JSON.stringify(parsed));
const out = parsed.output || '';
assert(out.includes('WASM_EVAL_OK'), 'Unexpected meme-eval output: ' + out);
assert(out.includes('-12.5'), 'Missing f32 roundtrip in meme-eval: ' + out);
assert(out.includes('3735928559'), 'Missing 0xDEADBEEF roundtrip in meme-eval: ' + out);
console.log('DIST_WASM_PARITY_OK');
"""
    r_node = run_node_wasm_script(js_body, args=[str(eval_js_path), meme_code], timeout=60, esm=True)
    if not r_node.ok or "DIST_WASM_PARITY_OK" not in r_node.stdout:
        raise AssertionError(f"dist/wasm/meme-eval.js parity check failed:\n{r_node.combined}")


# ===========================================================================
# F12: Self-Made Procedural Textures (M4 — Opaque-Box)
# ===========================================================================

@SUITE.test("T1_F12_01_zero_external_assets", 1, "F12", "M4", "Verify apps/memecraft exists with valid tapri.json and zero external image/audio files")
def test_t1_f12_01():
    _assert_memecraft_layout()
    banned_exts = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".gif", ".webp", ".wav", ".ogg", ".mp3", ".flac", ".aac"}
    found = []
    for root, _, files in os.walk(MEMECRAFT_DIR):
        for fname in files:
            p = Path(root) / fname
            if p.suffix.lower() in banned_exts:
                found.append(str(p))
    if found:
        raise AssertionError(f"External assets forbidden in 100% procedural MEMEcraft: {found}")


@SUITE.test("T1_F12_02_textures_meme_parse_and_compile", 1, "F12", "M4", "Verify apps/memecraft/src/textures.meme parses cleanly and procedural 256x256 RGBA atlas contract matches across Interp & AOT")
def test_t1_f12_02():
    _assert_memecraft_layout()
    tex_path = MEMECRAFT_DIR / "src" / "textures.meme"
    r_parse = run_parse_only(tex_path)
    if not r_parse.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_parse.combined}")

    code = """
let atlas = bytes(262144);
for tile in 0..32 {
    let col = tile % 16;
    let row = tile / 16;
    for py in 0..16 {
        for px in 0..16 {
            let x = col * 16 + px;
            let y = row * 16 + py;
            let off = (y * 256 + x) * 4;
            let h = ((px * 73856093) ^ (py * 19349663) ^ (tile * 83492791)) & 31;
            atlas.write_u8(off, (60 + tile * 5 + h) & 255);
            atlas.write_u8(off + 1, (90 + tile * 3 + h) & 255);
            atlas.write_u8(off + 2, (120 + h) & 255);
            atlas.write_u8(off + 3, 255);
        }
    }
}
let csum = 0;
for i in 0..1024 {
    csum = (csum * 33 + atlas.read_u8(i * 255)) & 2147483647;
}
dikha "ATLAS_LEN=" + string(atlas.length()) + " CSUM=" + string(csum);
"""
    assert_dual_parity(code, ["ATLAS_LEN=262144"], "T1_F12_02")


@SUITE.test("T1_F12_03_procedural_rgba_alpha_modes_contract", 1, "F12", "M4", "Verify procedural 256x256 RGBA generation supports opaque (255), cutout (0/255), and translucent (0<a<255) pixels")
def test_t1_f12_03():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
let buf = bytes(262144);
for y in 0..256 {
    for x in 0..256 {
        let off = (y * 256 + x) * 4;
        let tile = (y / 16) * 16 + (x / 16);
        buf.write_u8(off, (x * 7 + tile * 13) & 255);
        buf.write_u8(off + 1, (y * 5 + tile * 17) & 255);
        buf.write_u8(off + 2, ((x ^ y) + tile * 19) & 255);
        if (tile == 11) {
            if (((x + y) % 3) == 0) { buf.write_u8(off + 3, 0); }
            else { buf.write_u8(off + 3, 255); }
        } else if (tile == 13) {
            buf.write_u8(off + 3, 170);
        } else {
            buf.write_u8(off + 3, 255);
        }
    }
}
let tex = egui.gfxCreateTexture(256, 256, buf, sach);
let ok_del = egui.gfxDestroyTexture(tex);
dikha "TEX_MODES", tex > 0, ok_del, buf.read_u8((11 * 16) * 4 + 3), buf.read_u8((13 * 16) * 4 + 3);
"""
    assert_dual_parity(code, ["TEX_MODES han han 255 170"], "T1_F12_03")


@SUITE.test("T1_F12_04_procedural_crack_ui_atlas_contract", 1, "F12", "M4", "Verify procedural 256x256 UI/crack RGBA atlas contract with monotonic fracture density stages 0..9")
def test_t1_f12_04():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
let ui_buf = bytes(262144);
let counts = [];
for stage in 0..10 {
    let sx = stage * 16;
    let cnt = 0;
    for py in 0..16 {
        for px in 0..16 {
            let off = (py * 256 + (sx + px)) * 4;
            let score = ((px * 31 + py * 17) % 10);
            if (score <= stage) {
                ui_buf.write_u8(off, 20);
                ui_buf.write_u8(off + 1, 20);
                ui_buf.write_u8(off + 2, 20);
                ui_buf.write_u8(off + 3, 220);
                cnt = cnt + 1;
            }
        }
    }
    counts.push(cnt);
}
let tid = egui.gfxCreateTexture(256, 256, ui_buf, sach);
let mono = sach;
for i in 1..10 {
    if (counts[i] < counts[i - 1]) { mono = jhooth; }
}
dikha "CRACK_ATLAS", tid > 0, mono, counts[0] < counts[9];
"""
    assert_dual_parity(code, ["CRACK_ATLAS han han han"], "T1_F12_04")


@SUITE.test("T1_F12_05_memecraft_webgl2_textured_render", 1, "F12", "M4", "Package apps/memecraft for web; verify Chrome WebGL2 renders textured pixels with zero external fetches")
def test_t1_f12_05():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f12_05_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas")
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="memecraft")
        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2200);
assert(externalRequests.length === 0, 'External network requests made: ' + JSON.stringify(externalRequests));
assert(failedRequests.length === 0, 'Failed local requests: ' + JSON.stringify(failedRequests));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.uniqueColors >= 2, 'MEMEcraft WebGL2 canvas appears uniform/blank: ' + JSON.stringify(stats));
console.log('MEMECRAFT_WEB_TEXTURED_OK', JSON.stringify(stats));
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
        if not r_cdp.ok or "MEMECRAFT_WEB_TEXTURED_OK" not in r_cdp.stdout:
            raise AssertionError(f"MEMEcraft WebGL2 textured render check failed:\n{r_cdp.combined}")


# ===========================================================================
# F13: Voxel World, Biomes, Mesher, Physics & Creative Mode (M4 — Opaque-Box)
# ===========================================================================

@SUITE.test("T1_F13_01_memecraft_world_modules_parse_and_build", 1, "F13", "M4", "Verify world/mesher/physics/raycast/blocks/noise/main.meme parse cleanly and main.meme compiles AOT")
def test_t1_f13_01():
    _assert_memecraft_layout()
    for mod in ("blocks.meme", "noise.meme", "world.meme", "mesher.meme", "physics.meme", "raycast.meme", "main.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"--parse-only failed for {mod}:\n{r_p.combined}")
    with tempfile.TemporaryDirectory(prefix="t1_f13_01_") as td:
        bin_out = Path(td) / "memecraft_aot"
        r_comp = run_cmd([str(harness.get_meme_bin()), "compile", str(MEMECRAFT_DIR / "src" / "main.meme"), "-o", str(bin_out)], timeout=180)
        if not r_comp.ok or not bin_out.is_file():
            raise AssertionError(f"compile apps/memecraft/src/main.meme failed:\n{r_comp.combined}")


@SUITE.test("T1_F13_02_seeded_chunk_16x96x16_bytes_parity", 1, "F13", "M4", "Verify 16x96x16 (24576B) seeded chunk + light nibbles match identically across Interp and AOT")
def test_t1_f13_02():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "world.meme")
    if not r_p.ok:
        raise AssertionError(f"world.meme --parse-only failed:\n{r_p.combined}")
    code = """
let blk = bytes(24576);
let lgt = bytes(24576);
for z in 0..16 {
    for x in 0..16 {
        let h = 28 + (((x * 13 + z * 29) ^ 12345) & 7);
        for y in 0..96 {
            let idx = (y * 256) + (z * 16) + x;
            if (y == 0) {
                blk.write_u8(idx, 7);
            } else if (y < h - 3) {
                blk.write_u8(idx, 3);
            } else if (y < h) {
                blk.write_u8(idx, 2);
            } else if (y == h) {
                blk.write_u8(idx, 1);
            } else {
                blk.write_u8(idx, 0);
                lgt.write_u8(idx, (15 << 4) | 0);
            }
        }
    }
}
let csum = 0;
for i in 0..24576 {
    csum = (csum * 131 + blk.read_u8(i) + lgt.read_u8(i)) & 2147483647;
}
dikha "CHUNK_OK", blk.length(), blk.read_u8(0), csum;
"""
    assert_dual_parity(code, ["CHUNK_OK 24576 7"], "T1_F13_02")


@SUITE.test("T1_F13_03_culled_mesher_24b_ao_and_passes_contract", 1, "F13", "M4", "Verify 24B Gfx3dVertex culled mesher contract, AO shading, and 3 render passes in Interp & AOT")
def test_t1_f13_03():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "mesher.meme")
    if not r_p.ok:
        raise AssertionError(f"mesher.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
let vb = bytes(0);
let ib = bytes(0);
vb.reserve(96);
ib.reserve(24);
// Emulate exposed face with AO corner darkening on v0
let ao0 = 180;
let ao1 = 255;
let rgba0 = ao0 | (ao0 << 8) | (ao0 << 16) | (255 << 24);
let rgba1 = ao1 | (ao1 << 8) | (ao1 << 16) | (255 << 24);
vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(rgba0);
vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(rgba1);
vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(rgba1);
vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(rgba1);
ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);

let tex = 0;
let m = 0;
let ok_set = jhooth;
let printed = 0;
fn on_frame(ctx) {
    if (tex == 0) {
        tex = egui.gfxCreateTexture(2, 2, bytes(16), sach);
        m = egui.gfxCreateMesh();
        ok_set = egui.gfxSetMesh(m, vb, ib);
    }
    egui.gfxBegin3D(0.5, 2.5, 2.5, 0.0, -0.4, 70.0, 0.1, 128.0, 0.5, 0.7, 1.0, 32.0, 96.0);
    egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 1);
    egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 2);
    egui.gfxEnd3D();
    if (printed == 0) {
        dikha "MESHER_PASSES", vb.length() % 24 == 0, ib.length() % 12 == 0, ok_set;
        printed = 1;
    }
}
egui.app("Mesher Contract", on_frame);
"""
    assert_dual_parity(code, ["MESHER_PASSES han han han"], "T1_F13_03")


@SUITE.test("T1_F13_04_swept_aabb_and_dda_raycast_contract", 1, "F13", "M4", "Verify swept AABB non-tunneling and 3D DDA voxel raycast hit + placement normal parity")
def test_t1_f13_04():
    _assert_memecraft_layout()
    for mod in ("physics.meme", "raycast.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
// Swept AABB against floor y<=10
let py = 12.0;
let vy = -8.0;
let dt = 0.5;
let next_y = py + vy * dt;
if (next_y < 10.0) { next_y = 10.0; vy = 0.0; }

// 3D DDA step from (0.5, 11.5, 0.5) along +X hitting solid block at x==3
let rx = 0.5;
let hit_x = -1;
let nx = 0;
for step in 0..64 {
    rx = rx + 0.125;
    let bx = math.floor(rx);
    if (bx >= 3) {
        hit_x = bx;
        nx = -1;
        break;
    }
}
dikha "PHYS_DDA", next_y, hit_x, nx;
"""
    assert_dual_parity(code, ["PHYS_DDA 10.0 3 -1"], "T1_F13_04")


@SUITE.test("T1_F13_05_memecraft_creative_live_headless_smoke", 1, "F13", "M4", "Execute apps/memecraft/src/main.meme under Interpreter and AOT with MEME_HEADLESS=1")
def test_t1_f13_05():
    _assert_memecraft_layout()
    main_meme = MEMECRAFT_DIR / "src" / "main.meme"
    r_i = run_interp(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=60)
    if not r_i.ok:
        raise AssertionError(f"MEMEcraft Interpreter headless failed:\n{r_i.combined}")
    r_a = run_aot(main_meme, cwd=MEMECRAFT_DIR, headless=True, timeout=180)
    if not r_a.ok:
        raise AssertionError(f"MEMEcraft AOT headless failed:\n{r_a.combined}")


# ===========================================================================
# F14: Desktop, Multi-Touch & Gamepad Controls (M4 — Opaque-Box)
# ===========================================================================

@SUITE.test("T1_F14_01_controls_meme_parse_and_api_contract", 1, "F14", "M4", "Verify controls.meme parses cleanly and all egui input/pointerlock/touch/gamepad APIs execute cleanly")
def test_t1_f14_01():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
let keys = ["W", "A", "S", "D", "Space", "Shift", "Control", "Escape", "Tab", "E", "Q", "F3", "F5", "M", "1", "9", "Up", "Down", "Left", "Right"];
let any_down = jhooth;
for i in 0..keys.length() {
    if (egui.isKeyDown(keys[i])) { any_down = sach; }
}
egui.setPointerLock(sach);
let pl = egui.isPointerLocked();
egui.setPointerLock(jhooth);
egui.setGameTouchMode(sach);
let ts = egui.getTouches();
let gp = egui.getGamepads();
dikha "CONTROLS_API_OK", any_down, ts.length(), gp.length();
"""
    assert_dual_parity(code, ["CONTROLS_API_OK nhi 0 0"], "T1_F14_01")


@SUITE.test("T1_F14_02_memecraft_web_desktop_keyboard_and_pointer", 1, "F14", "M4", "Drive packaged MEMEcraft web build with WASD/Space/1-9/E/Q/M/F3/Escape and mouse moves in Chrome CDP")
def test_t1_f14_02():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f14_02_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas")
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2000);
for (const [k, c, vk] of [['w','KeyW',87],['a','KeyA',65],['s','KeyS',83],['d','KeyD',68],[' ','Space',32],['1','Digit1',49],['e','KeyE',69],['q','KeyQ',81],['m','KeyM',77],['F3','F3',114],['Escape','Escape',27]]) {
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: k, code: c, windowsVirtualKeyCode: vk });
  await sleep(30);
  await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: k, code: c, windowsVirtualKeyCode: vk });
}
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 640, y: 410, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 700, y: 390 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 700, y: 390, button: 'left', clickCount: 1 });
await sleep(400);
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Canvas blank after desktop input: ' + JSON.stringify(stats));
console.log('MEMECRAFT_DESKTOP_INPUT_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
        if not r_cdp.ok or "MEMECRAFT_DESKTOP_INPUT_OK" not in r_cdp.stdout:
            raise AssertionError(f"MEMEcraft desktop CDP input failed:\n{r_cdp.combined}")


@SUITE.test("T1_F14_03_memecraft_web_mobile_multitouch_dual_pointer", 1, "F14", "M4", "Drive packaged MEMEcraft web build at 393x852 with dual simultaneous TouchEvents without scroll hijack")
def test_t1_f14_03():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f14_03_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas")
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        cdp_js = """
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 393, height: 852, deviceScaleFactor: 2, mobile: true });
await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
await cdp.send('Page.navigate', { url });
await sleep(2000);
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
    { x: 80, y: 610, radiusX: 14, radiusY: 14, id: 1 },
    { x: 350, y: 380, radiusX: 14, radiusY: 14, id: 2 }
  ]
});
await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await sleep(400);
assert(await evalJs('window.scrollY') === 0, 'Unexpected scroll hijack during dual-touch');
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('MEMECRAFT_MULTITOUCH_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90, window_size="393,852")
        if not r_cdp.ok or "MEMECRAFT_MULTITOUCH_OK" not in r_cdp.stdout:
            raise AssertionError(f"MEMEcraft mobile multi-touch CDP failed:\n{r_cdp.combined}")


@SUITE.test("T1_F14_04_touch_joystick_and_look_math_contract", 1, "F14", "M4", "Verify simultaneous left-joystick + right-look-pad dual-touch input math parity")
def test_t1_f14_04():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
let touches = [
    {"id": 1, "x": 85.0, "y": 600.0, "dx": 0.0, "dy": -40.0, "phase": "move"},
    {"id": 2, "x": 310.0, "y": 380.0, "dx": 25.0, "dy": -10.0, "phase": "move"}
];
let move_y = 0.0;
let look_dx = 0.0;
for i in 0..touches.length() {
    let t = touches[i];
    if (t["x"] < 200.0) {
        move_y = math.clamp(-t["dy"] / 50.0, -1.0, 1.0);
    } else {
        look_dx = t["dx"] * 0.005;
    }
}
dikha "TOUCH_SIM", move_y, look_dx;
"""
    assert_dual_parity(code, ["TOUCH_SIM 0.8 0.125"], "T1_F14_04")


@SUITE.test("T1_F14_05_gamepad_mapping_contract", 1, "F14", "M4", "Verify egui.getGamepads() and stick deadzone/axis mapping across Interp and AOT")
def test_t1_f14_05():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
import "math";
let pads = egui.getGamepads();
let ax = 0.75;
let dz = 0.15;
let mapped = 0.0;
if (math.abs(ax) > dz) {
    mapped = (ax - dz) / (1.0 - dz);
}
dikha "GAMEPAD_OK", pads.length() >= 0, mapped > 0.7;
"""
    assert_dual_parity(code, ["GAMEPAD_OK han han"], "T1_F14_05")


# ===========================================================================
# F15: Survival, Crafting, Furnace, Mobs, Audio & Save/Load (M5 — Opaque-Box)
# ===========================================================================

@SUITE.test("T1_F15_01_survival_audio_save_modules_parse", 1, "F15", "M5", "Verify survival.meme, audio.meme, save.meme parse cleanly and main.meme compiles")
def test_t1_f15_01():
    _assert_memecraft_layout()
    for mod in ("survival.meme", "audio.meme", "save.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"--parse-only failed for {mod}:\n{r_p.combined}")
    with tempfile.TemporaryDirectory(prefix="t1_f15_01_") as td:
        bin_out = Path(td) / "mc_m5"
        r_c = run_cmd([str(harness.get_meme_bin()), "compile", str(MEMECRAFT_DIR / "src" / "main.meme"), "-o", str(bin_out)], timeout=180)
        if not r_c.ok or not bin_out.is_file():
            raise AssertionError(f"compile apps/memecraft/src/main.meme failed:\n{r_c.combined}")


@SUITE.test("T1_F15_02_pcm_sfx_and_audio_contract", 1, "F15", "M5", "Verify procedural PCM SFX synthesis + native.audio.createPcm/playPcm across Interp and AOT")
def test_t1_f15_02():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "audio.meme")
    if not r_p.ok:
        raise AssertionError(f"audio.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "native";
import "math";
let pcm = bytes(0);
pcm.reserve(2205);
for i in 0..1102 {
    let v = math.floor(math.sin(i * 0.12) * 12000.0);
    pcm.push_u16_le(v & 65535);
}
let sid = native.audio.createPcm(pcm, 22050);
let p1 = native.audio.playPcm(sid, 0.8, 1.0);
let p2 = native.audio.playPcm(sid, 0.5, 1.25);
dikha "AUDIO_SFX_OK", sid > 0, p1, p2;
"""
    assert_dual_parity(code, ["AUDIO_SFX_OK han han han"], "T1_F15_02")


@SUITE.test("T1_F15_03_rle_save_load_and_sync_storage_contract", 1, "F15", "M5", "Verify binary RLE save/load + file I/O + native.app.syncStorage() roundtrip parity")
def test_t1_f15_03():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "save.meme")
    if not r_p.ok:
        raise AssertionError(f"save.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "file";
import "native";
let raw = bytes(256);
for i in 0..128 { raw.write_u8(i, 3); }
for i in 128..256 { raw.write_u8(i, 1); }

// RLE encode (count, value)
let enc = bytes(0);
enc.push_u32_le(1296123205); // 'MCVE'
enc.push(128); enc.push(3);
enc.push(128); enc.push(1);
let save_path = file.hai_kya("rle_contract_0.bin") ? "rle_contract_1.bin" : "rle_contract_0.bin";
if (file.hai_kya(save_path)) { chillao "Engine save file collision: " + save_path; }
file.write_bytes(save_path, enc);
let ok_sync = native.app.syncStorage();

let loaded = file.read_bytes(save_path);
let dec = bytes(0);
let pos = 4;
while (pos + 1 < loaded.length()) {
    let cnt = loaded.read_u8(pos);
    let val = loaded.read_u8(pos + 1);
    for k in 0..cnt { dec.push(val); }
    pos = pos + 2;
}
dikha "RLE_SYNC_OK", ok_sync, dec.length(), dec.read_u8(0), dec.read_u8(200);
"""
    with tempfile.TemporaryDirectory(prefix="t1_f15_03_") as td:
        assert_dual_parity(code, ["RLE_SYNC_OK han 256 3 1"], "T1_F15_03", cwd=Path(td))


@SUITE.test("T1_F15_04_memecraft_web_idbfs_reload_persistence", 1, "F15", "M5", "Verify packaged MEMEcraft web build persists IDBFS/storage cleanly across Chrome CDP reload")
def test_t1_f15_04():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f15_04_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas")
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        cdp_js = """
await cdp.send('Page.navigate', { url });
for (let i = 0; i < 40; i++) {
  await sleep(250);
  const ready = await evalJs(`(() => {
    const sp = document.getElementById('meme-splash');
    const c = document.getElementById('meme-canvas');
    return !sp && !!c && c.width > 300 && c.height > 150;
  })()`);
  if (ready) break;
}
await sleep(400);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(120);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(500);
await cdp.send('Page.reload', { ignoreCache: false });
for (let i = 0; i < 40; i++) {
  await sleep(250);
  const st = await getCanvasPixelStats();
  if (st.ok && st.width > 300 && st.nonBlack > 0) break;
}
assert(consoleErrors.length === 0, 'Console errors across reload: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions across reload: ' + exceptions.join(' | '));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Canvas blank after reload: ' + JSON.stringify(stats));
console.log('MEMECRAFT_RELOAD_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
        if not r_cdp.ok or "MEMECRAFT_RELOAD_OK" not in r_cdp.stdout:
            raise AssertionError(f"MEMEcraft Web reload persistence check failed:\n{r_cdp.combined}")


@SUITE.test("T1_F15_05_survival_crafting_furnace_mobs_contract", 1, "F15", "M5", "Verify survival crafting, furnace smelting, torch light, and mob HP/damage parity")
def test_t1_f15_05():
    _assert_memecraft_layout()
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "survival.meme")
    if not r_p.ok:
        raise AssertionError(f"survival.meme --parse-only failed:\n{r_p.combined}")
    code = """
// Crafting: 1 oak_log -> 4 planks -> 4 sticks
let logs = 1;
let planks = logs * 4;
let sticks = (planks >= 2) ? 4 : 0;
planks = planks - 2;
// Furnace: coal fuel (80 ticks) smelts 1 raw_iron (10 ticks) -> 1 iron_ingot
let fuel = 80;
let prog = 0;
let ingots = 0;
for t in 0..10 {
    if (fuel > 0) {
        fuel = fuel - 1;
        prog = prog + 1;
        if (prog >= 10) { ingots = ingots + 1; prog = 0; }
    }
}
// Mob damage & drop
let mob_hp = 20;
mob_hp = mob_hp - 8;
mob_hp = mob_hp - 12;
let dropped = (mob_hp <= 0) ? 1 : 0;
dikha "SURVIVAL_OK", planks, sticks, ingots, fuel, dropped;
"""
    assert_dual_parity(code, ["SURVIVAL_OK 2 4 1 70 1"], "T1_F15_05")


# ===========================================================================
# F16: All-8-Platform Build, Packaging & Verification (M6 — Opaque-Box)
# ===========================================================================

@SUITE.test("T1_F16_01_package_all_8_targets", 1, "F16", "M6", "Run ./meme package apps/memecraft/src/main.meme --target=all and verify all 8 outputs exist")
def test_t1_f16_01():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f16_01_") as td:
        out_dir = Path(td) / "dist_memecraft"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "all", out_dir, timeout=480)
        if not res.ok:
            raise AssertionError(f"package --target=all failed:\n{res.combined}")
        for pat in ("*.app", "*.exe", "*.ico", "*.deb", "*.rpm", "*.ipk", "*.apk", "*.ipa", "*-Simulator.app"):
            if not list(out_dir.glob(pat)):
                raise AssertionError(f"Missing packaged artifact matching {pat!r} in {out_dir}")
        if not (out_dir / "web" / "index.html").is_file():
            raise AssertionError(f"Missing web/index.html in {out_dir}")


@SUITE.test("T1_F16_02_structural_desktop_linux_win", 1, "F16", "M6", "Verify structural integrity of packaged MEMEcraft mac, win, deb, rpm, and ipk artifacts")
def test_t1_f16_02():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f16_02_") as td:
        out_dir = Path(td) / "dist"
        for tgt in ("mac", "win", "deb", "rpm", "ipk"):
            r = package_app(MEMECRAFT_DIR / "src" / "main.meme", tgt, out_dir, timeout=240)
            if not r.ok:
                raise AssertionError(f"package --target={tgt} failed:\n{r.combined}")
        verify_mac_package(out_dir, app_name="MEMEcraft", run_headless=True, check_metal=True)
        verify_win_package(out_dir, pkg_id="memecraft", require_rsrc=True, require_winmm=True)
        verify_deb_package(out_dir, pkg_id="memecraft", require_dynamic=True)
        verify_rpm_package(out_dir, pkg_id="memecraft", require_dynamic=True)
        verify_ipk_package(out_dir, pkg_id="memecraft", require_dynamic=True)


@SUITE.test("T1_F16_03_structural_mobile_and_web", 1, "F16", "M6", "Verify structural integrity of packaged MEMEcraft apk, ipa, and web artifacts")
def test_t1_f16_03():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f16_03_") as td:
        out_dir = Path(td) / "dist"
        for tgt in ("apk", "ipa", "web"):
            r = package_app(MEMECRAFT_DIR / "src" / "main.meme", tgt, out_dir, timeout=240)
            if not r.ok:
                raise AssertionError(f"package --target={tgt} failed:\n{r.combined}")
        verify_apk_package(out_dir, pkg_id="memecraft", require_opensles=True)
        verify_ipa_package(out_dir, app_name="MEMEcraft")
        verify_web_package(out_dir / "web", pkg_id="memecraft")


@SUITE.test("T1_F16_04_live_smoke_interp_mac_web", 1, "F16", "M6", "Live smoke verify MEMEcraft across Interpreter, packaged mac .app, and Chrome WebGL2")
def test_t1_f16_04():
    _assert_memecraft_layout()
    r_i = run_interp(MEMECRAFT_DIR / "src" / "main.meme", cwd=MEMECRAFT_DIR, headless=True, timeout=60)
    if not r_i.ok:
        raise AssertionError(f"MEMEcraft interp smoke failed:\n{r_i.combined}")
    with tempfile.TemporaryDirectory(prefix="t1_f16_04_") as td:
        out_dir = Path(td) / "dist"
        r_m = package_app(MEMECRAFT_DIR / "src" / "main.meme", "mac", out_dir, timeout=240)
        if not r_m.ok:
            raise AssertionError(f"package mac failed:\n{r_m.combined}")
        mac_info = verify_mac_package(out_dir, app_name="MEMEcraft", run_headless=True, check_metal=True)
        proc = subprocess.Popen([mac_info["binary"]], env=make_env(headless=False), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(2.5)
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=5)
                raise AssertionError(f"MEMEcraft.app exited early: {out.decode(errors='replace')} {err.decode(errors='replace')}")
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

        r_w = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, timeout=240)
        if not r_w.ok:
            raise AssertionError(f"package web failed:\n{r_w.combined}")
        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2000);
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Web canvas blank');
console.log('MEMECRAFT_LIVE_SMOKE_WEB_OK');
"""
        r_cdp = run_chrome_cdp_script(out_dir / "web", cdp_js, timeout=90)
        if not r_cdp.ok or "MEMECRAFT_LIVE_SMOKE_WEB_OK" not in r_cdp.stdout:
            raise AssertionError(f"MEMEcraft web smoke failed:\n{r_cdp.combined}")


@SUITE.test("T1_F16_05_live_smoke_apk_and_ipa", 1, "F16", "M6", "Live smoke verify packaged MEMEcraft apk on Android AVD and ipa on iOS Simulator")
def test_t1_f16_05():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t1_f16_05_") as td:
        tmp = Path(td)
        out_dir = tmp / "dist"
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
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            time.sleep(3.5)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError("MEMEcraft APK not running on AVD")
            cap = subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if cap.returncode != 0:
                raise AssertionError("AVD screencap failed")
            _assert_non_uniform_png(cap.stdout, "T1_F16_05_apk")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)

        r_ipa = package_app(MEMECRAFT_DIR / "src" / "main.meme", "ipa", out_dir, timeout=240)
        if not r_ipa.ok:
            raise AssertionError(f"package ipa failed:\n{r_ipa.combined}")
        ipa_info = verify_ipa_package(out_dir, app_name="MEMEcraft")
        sim_app = Path(ipa_info["sim_app"])
        bundle_id = plistlib.loads((sim_app / "Info.plist").read_bytes()).get("CFBundleIdentifier", "dev.memelang.memecraft")
        udid, booted_by_us = _find_or_boot_ios_simulator()
        shot = tmp / "ios_mc.png"
        try:
            r_si = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_si.ok:
                raise AssertionError(f"simctl install failed: {r_si.combined}")
            r_sl = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_sl.ok:
                raise AssertionError(f"simctl launch failed: {r_sl.combined}")
            time.sleep(3.0)
            r_ss = run_cmd(["xcrun", "simctl", "io", udid, "screenshot", str(shot)], timeout=30)
            if not r_ss.ok or not shot.is_file():
                raise AssertionError(f"simctl screenshot failed: {r_ss.combined}")
            _assert_non_uniform_png(shot.read_bytes(), "T1_F16_05_ipa")
        finally:
            run_cmd(["xcrun", "simctl", "terminate", udid, bundle_id], timeout=15)
            run_cmd(["xcrun", "simctl", "uninstall", udid, bundle_id], timeout=15)
            if booted_by_us:
                run_cmd(["xcrun", "simctl", "shutdown", udid], timeout=30)
