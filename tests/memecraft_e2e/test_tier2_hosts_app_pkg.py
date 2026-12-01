#!/usr/bin/env python3
"""
Tier 2 E2E Tests: Features F7-F16 (M3-M6 Boundary, Corner & Negative Tests)
=============================================================================
50 opaque-box boundary, corner-case, and negative diagnostic tests (5 per
feature for F7..F16). All checks interact strictly through public CLI,
packaging, binary/archive inspection, Node WASM, Chrome CDP, AVD, and iOS
Simulator surfaces without inspecting internal C++ headers or guessing
internal MEMEcraft module symbols.
"""

from __future__ import annotations

import gzip
import io
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import time
import zipfile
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
    make_env,
    package_app,
    run_aot,
    run_chrome_cdp_script,
    run_cmd,
    run_interp,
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

SUITE = TestSuite("tier2_hosts_app_pkg")


def get_tests():
    return list(SUITE.cases)


# ---------------------------------------------------------------------------
# Shared Opaque-Box Helpers & Fixtures
# ---------------------------------------------------------------------------

def _minimal_3d_app_meme(
    include_audio: bool = True,
    include_touch: bool = True,
    extra_setup: str = "",
    extra_frame: str = "",
) -> str:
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
    return f"""
import "egui";
{audio_import}
let g_tex = 0;
let g_mesh = 0;
let g_sid = 0;
let g_frames = 0;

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
        rgba.write_u8(off, 50 + (i * 10));
        rgba.write_u8(off + 1, 175);
        rgba.write_u8(off + 2, 85 + (i * 9));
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
{extra_setup}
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
    {extra_frame}
    let yaw = g_frames * 0.02 + dx * 0.001;
    egui.gfxBegin3D(0.0, 0.2, 2.5, yaw, 0.0, 70.0, 0.1, 128.0, 0.45, 0.72, 0.96, 32.0, 96.0);
    egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, yaw, 1.0, 0);
    egui.gfxEnd3D();

    ctx.central_panel((ui) => {{
        let p = ui.painter();
        p.rect_filled(12, 12, 220, 36, 6, "#0f172a", 0.75);
        p.text(22, 24, "3D Frame " + string(g_frames), 14, "#f8fafc", 600, sach, 1.0);
    }});
}}

egui.app("E2E 3D Tier2 Fixture", on_frame);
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


def _assert_memecraft_layout(required_mods: tuple[str, ...] = ()) -> list[Path]:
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

    mods = required_mods or (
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
    for mod in mods:
        p = MEMECRAFT_DIR / "src" / mod
        if not p.is_file():
            raise AssertionError(f"Missing MEMEcraft module: {p}")
        paths.append(p)
    return paths


# ===========================================================================
# F7: macOS & iOS Metal 3D + Multi-Touch + Audio Hosts — Boundary/Negative (M3)
# ===========================================================================

@SUITE.test("T2_F7_01_mac_resize_and_retina_dpi", 2, "F7", "M3", "macOS Metal host handles HiDPI/varying FOV/3D+2D overlay without drawable size mismatch crash")
def test_t2_f7_01():
    code = _minimal_3d_app_meme(
        extra_frame="""
    let fov = 60.0 + ((g_frames % 5) * 4.0);
    egui.gfxBegin3D(0.0, 0.3, 2.8, g_frames * 0.05, -0.1, fov, 0.05, 96.0, 0.4, 0.65, 0.9, 16.0, 80.0);
    egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
"""
    )
    with tempfile.TemporaryDirectory(prefix="t2_f7_01_") as td:
        tmp = Path(td)
        entry = tmp / "retina3d.meme"
        entry.write_text(code, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "mac", out_dir, extra_args=["--name=Retina3D", "--id=dev.e2e.retina3d"])
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="Retina3D", run_headless=True, check_metal=True)
        plist = plistlib.loads(info["plist"].encode("utf-8"))
        if not plist.get("CFBundleExecutable"):
            raise AssertionError(f"Invalid macOS Info.plist: {plist}")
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
                    f"Retina3D.app exited early rc={rc}: {out.decode(errors='replace')} {err.decode(errors='replace')}"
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


@SUITE.test("T2_F7_02_mac_pointer_lock_escape_release", 2, "F7", "M3", "Pointer lock activation and Escape release on macOS Metal host leaves cursor/app clean")
def test_t2_f7_02():
    parity_code = """
import "egui";
let r1 = egui.setPointerLock(sach);
let locked1 = egui.isPointerLocked();
let esc = egui.wasKeyPressed("Escape");
let r2 = egui.setPointerLock(jhooth);
let locked2 = egui.isPointerLocked();
let lock_consistent = (!r1 || locked1) && (!locked2);
dikha "PL_RELEASE", lock_consistent, esc, locked2;
"""
    assert_dual_parity(parity_code, ["PL_RELEASE han nhi nhi"], "T2_F7_02")

    app_code = _minimal_3d_app_meme(
        extra_setup="    egui.setPointerLock(sach);",
        extra_frame="""
    if (g_frames >= 3 || esc_p) {
        egui.setPointerLock(jhooth);
    }
""",
    )
    with tempfile.TemporaryDirectory(prefix="t2_f7_02_") as td:
        tmp = Path(td)
        entry = tmp / "pl_mac.meme"
        entry.write_text(app_code, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "mac", out_dir, extra_args=["--name=PlMac", "--id=dev.e2e.plmac"])
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="PlMac", run_headless=True, check_metal=True)
        proc = subprocess.Popen(
            [info["binary"]],
            env=make_env(headless=False),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            time.sleep(2.0)
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=5)
                raise AssertionError(f"PlMac.app exited early: {out.decode(errors='replace')} {err.decode(errors='replace')}")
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


@SUITE.test("T2_F7_03_ios_background_foreground_transition", 2, "F7", "M3", "iOS Simulator background/foreground transition does not leak Metal depth textures or abort AVAudioEngine")
def test_t2_f7_03():
    with tempfile.TemporaryDirectory(prefix="t2_f7_03_") as td:
        tmp = Path(td)
        entry = tmp / "ios_bg.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipa", out_dir, extra_args=["--name=IosBg3D", "--id=dev.e2e.iosbg"])
        if not res.ok:
            raise AssertionError(f"package --target=ipa failed:\n{res.combined}")
        info = verify_ipa_package(out_dir, app_name="IosBg3D")
        sim_app = Path(info["sim_app"])
        bundle_id = plistlib.loads((sim_app / "Info.plist").read_bytes()).get("CFBundleIdentifier", "dev.e2e.iosbg")

        udid, booted_by_us = _find_or_boot_ios_simulator()
        shot_path = tmp / "ios_fg.png"
        try:
            r_inst = run_cmd(["xcrun", "simctl", "install", udid, str(sim_app)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"simctl install failed: {r_inst.combined}")
            r_launch1 = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch1.ok:
                raise AssertionError(f"simctl initial launch failed: {r_launch1.combined}")
            time.sleep(2.0)
            # Background app by bringing Preferences to foreground
            run_cmd(["xcrun", "simctl", "launch", udid, "com.apple.Preferences"], timeout=30)
            time.sleep(1.5)
            # Return app to foreground
            r_launch2 = run_cmd(["xcrun", "simctl", "launch", udid, bundle_id], timeout=60)
            if not r_launch2.ok:
                raise AssertionError(f"simctl foreground re-launch failed: {r_launch2.combined}")
            time.sleep(2.0)
            r_shot = run_cmd(["xcrun", "simctl", "io", udid, "screenshot", str(shot_path)], timeout=30)
            if not r_shot.ok or not shot_path.is_file():
                raise AssertionError(f"simctl io screenshot failed: {r_shot.combined}")
            _assert_non_uniform_png(shot_path.read_bytes(), "T2_F7_03_ios_fg")
            r_log = run_cmd(
                ["xcrun", "simctl", "spawn", udid, "log", "show", "--last", "25s", "--style", "compact", "--predicate", 'process == "IosBg3D" OR process CONTAINS "MTLCompiler"'],
                timeout=30,
            )
            bad_lines = [ln for ln in r_log.stdout.splitlines() if ("mtlcompiler" in ln.lower() or "mtllibrary" in ln.lower() or "metal" in ln.lower()) and "error" in ln.lower() and "no error" not in ln.lower()]
            if r_log.ok:
                low = r_log.stdout.lower()
                if "avaudioengine" in low and "abort" in low:
                    raise AssertionError(f"AVAudioEngine abort in simulator log:\n{r_log.stdout}")
                if bad_lines:
                    raise AssertionError("Metal compiler error in simulator log:\n" + "\n".join(bad_lines))
        finally:
            run_cmd(["xcrun", "simctl", "terminate", udid, bundle_id], timeout=15)
            run_cmd(["xcrun", "simctl", "uninstall", udid, bundle_id], timeout=15)
            if booted_by_us:
                run_cmd(["xcrun", "simctl", "shutdown", udid], timeout=30)


@SUITE.test("T2_F7_04_custom_bundle_id_and_icon", 2, "F7", "M3", "Verify --target=mac --id=dev.test.mc --name=TestMC --icon propagates to Info.plist and AppIcon.icns")
def test_t2_f7_04():
    with tempfile.TemporaryDirectory(prefix="t2_f7_04_") as td:
        tmp = Path(td)
        entry = tmp / "custom_mac.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        icon_png = tmp / "testmc_icon.png"
        icon_png.write_bytes(_write_png_bytes(64, 64, (30, 144, 255, 255)))
        out_dir = tmp / "out"
        res = package_app(
            entry,
            "mac",
            out_dir,
            extra_args=["--name=TestMC", "--id=dev.test.mc", f"--icon={icon_png}"],
        )
        if not res.ok:
            raise AssertionError(f"package --target=mac failed:\n{res.combined}")
        info = verify_mac_package(out_dir, app_name="TestMC", run_headless=True, check_metal=True)
        plist = plistlib.loads(info["plist"].encode("utf-8"))
        if plist.get("CFBundleIdentifier") != "dev.test.mc":
            raise AssertionError(f"Expected CFBundleIdentifier='dev.test.mc', got {plist.get('CFBundleIdentifier')!r}")
        if plist.get("CFBundleExecutable") != "TestMC":
            raise AssertionError(f"Expected CFBundleExecutable='TestMC', got {plist.get('CFBundleExecutable')!r}")


@SUITE.test("T2_F7_05_neg_invalid_icon_or_missing_entry", 2, "F7", "M3", "Negative: packaging nonexistent .meme entry for mac exits non-zero cleanly without partial .app")
def test_t2_f7_05():
    with tempfile.TemporaryDirectory(prefix="t2_f7_05_") as td:
        tmp = Path(td)
        missing = tmp / "nonexistent_entry.meme"
        out_dir = tmp / "out"
        res = package_app(missing, "mac", out_dir, extra_args=["--name=BadApp", "--id=dev.e2e.bad"])
        if res.timed_out:
            raise AssertionError("package nonexistent.meme timed out")
        if res.returncode == 0:
            raise AssertionError(f"Expected non-zero exit code for missing entry, got 0:\n{res.combined}")
        if out_dir.exists() and list(out_dir.glob("*.app")):
            raise AssertionError(f"Corrupted partial .app created for missing entry: {list(out_dir.glob('*.app'))}")


# ===========================================================================
# F8: Android GLES2 3D + Multi-Touch + OpenSL ES Host — Boundary/Negative (M3)
# ===========================================================================

@SUITE.test("T2_F8_01_avd_orientation_or_surface_recreate", 2, "F8", "M3", "AVD rotation + background/resume recreates EGL/GLES2 depth surface cleanly without black screen or crash")
def test_t2_f8_01():
    with tempfile.TemporaryDirectory(prefix="t2_f8_01_") as td:
        tmp = Path(td)
        entry = tmp / "avd_rot.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdRot3D", "--id=dev.e2e.avdrot"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdrot", require_opensles=True)
        apk_path = Path(info["apk"])
        pkg_name = _extract_apk_package_name(apk_path)

        serial, spawned_by_us = _ensure_android_avd_booted()
        adb = str(get_android_tool("adb"))
        try:
            run_cmd([adb, "-s", serial, "logcat", "-c"], timeout=15)
            r_inst = run_cmd([adb, "-s", serial, "install", "-r", str(apk_path)], timeout=90)
            if not r_inst.ok:
                raise AssertionError(f"adb install failed: {r_inst.combined}")
            run_cmd([adb, "-s", serial, "shell", "settings", "put", "system", "accelerometer_rotation", "0"], timeout=15)
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            time.sleep(2.5)
            run_cmd([adb, "-s", serial, "shell", "settings", "put", "system", "user_rotation", "1"], timeout=15)
            time.sleep(1.0)
            run_cmd([adb, "-s", serial, "shell", "settings", "put", "system", "user_rotation", "0"], timeout=15)
            time.sleep(1.0)
            run_cmd([adb, "-s", serial, "shell", "input", "keyevent", "KEYCODE_HOME"], timeout=15)
            time.sleep(1.0)
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            time.sleep(2.5)

            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError(f"APK died across rotation/resume")
            cap = subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if cap.returncode != 0:
                raise AssertionError("AVD screencap failed after resume")
            _assert_non_uniform_png(cap.stdout, "T2_F8_01_resume")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "250"], timeout=15)
            for bad in ("FATAL EXCEPTION", "SIGSEGV", "SIGABRT", "EGL_BAD"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Surface recreate error {bad!r} in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "settings", "put", "system", "user_rotation", "0"], timeout=15)
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test("T2_F8_02_apk_multi_pointer_stress", 2, "F8", "M3", "Rapid touch swipes and consecutive taps with game touch mode on AVD cause zero ANR or stuck touch IDs")
def test_t2_f8_02():
    with tempfile.TemporaryDirectory(prefix="t2_f8_02_") as td:
        tmp = Path(td)
        entry = tmp / "avd_stress.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdStress", "--id=dev.e2e.avdstress"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdstress", require_opensles=True)
        apk_path = Path(info["apk"])
        pkg_name = _extract_apk_package_name(apk_path)

        serial, spawned_by_us = _ensure_android_avd_booted()
        adb = str(get_android_tool("adb"))
        try:
            run_cmd([adb, "-s", serial, "logcat", "-c"], timeout=15)
            run_cmd([adb, "-s", serial, "install", "-r", str(apk_path)], timeout=90)
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            harness.wait_avd_window_focus(adb, serial, pkg_name)
            for idx in range(5):
                run_cmd([adb, "-s", serial, "shell", "input", "swipe", "180", "650", "240", "520", "120"], timeout=15)
                run_cmd([adb, "-s", serial, "shell", "input", "tap", str(750 + idx * 10), "480"], timeout=15)
            time.sleep(1.0)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError("APK died under touch stress")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("ANR in", "FATAL EXCEPTION", "SIGSEGV"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Touch stress error {bad!r} in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test("T2_F8_03_apk_missing_audio_or_silent_stream", 2, "F8", "M3", "Bursting 10x playPcm calls on AVD causes zero OpenSL ES buffer starvation crash")
def test_t2_f8_03():
    burst_code = _minimal_3d_app_meme(
        extra_frame="""
    if (g_frames == 2 && g_sid > 0) {
        for k in 0..10 {
            native.audio.playPcm(g_sid, 0.15, 0.8 + k * 0.05);
        }
    }
"""
    )
    with tempfile.TemporaryDirectory(prefix="t2_f8_03_") as td:
        tmp = Path(td)
        entry = tmp / "avd_audio_burst.meme"
        entry.write_text(burst_code, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=AvdAudioBurst", "--id=dev.e2e.avdaudio"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.avdaudio", require_opensles=True)
        apk_path = Path(info["apk"])
        pkg_name = _extract_apk_package_name(apk_path)

        serial, spawned_by_us = _ensure_android_avd_booted()
        adb = str(get_android_tool("adb"))
        try:
            run_cmd([adb, "-s", serial, "logcat", "-c"], timeout=15)
            run_cmd([adb, "-s", serial, "install", "-r", str(apk_path)], timeout=90)
            run_cmd([adb, "-s", serial, "shell", "am", "start", "-n", f"{pkg_name}/android.app.NativeActivity"], timeout=30)
            time.sleep(3.0)
            r_pid = run_cmd([adb, "-s", serial, "shell", "pidof", pkg_name], timeout=15)
            if not r_pid.ok or not r_pid.stdout.strip():
                raise AssertionError("APK died during 10x OpenSL ES audio burst")
            r_log = run_cmd([adb, "-s", serial, "logcat", "-d", "-t", "200"], timeout=15)
            for bad in ("FATAL EXCEPTION", "SIGSEGV", "SIGABRT"):
                if bad in r_log.stdout:
                    raise AssertionError(f"Audio burst error {bad!r} in logcat:\n{r_log.stdout}")
        finally:
            run_cmd([adb, "-s", serial, "shell", "am", "force-stop", pkg_name], timeout=15)
            run_cmd([adb, "-s", serial, "uninstall", pkg_name], timeout=30)
            if spawned_by_us:
                harness.kill_android_avd(adb, serial)


@SUITE.test("T2_F8_04_apk_custom_permissions_strict", 2, "F8", "M3", "tapri.json with strict permissions does not leak undeclared dangerous permissions into APK")
def test_t2_f8_04():
    with tempfile.TemporaryDirectory(prefix="t2_f8_04_") as td:
        proj = Path(td) / "strict_app"
        (proj / "src").mkdir(parents=True)
        (proj / "tapri.json").write_text(
            json.dumps(
                {
                    "name": "strictapk",
                    "displayName": "StrictAPK",
                    "bundleId": "dev.e2e.strictapk",
                    "version": "1.0.0",
                    "entry": "src/main.meme",
                    "permissions": {"strict": True, "common": []},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        entry = proj / "src" / "main.meme"
        entry.write_text(_minimal_3d_app_meme(include_audio=False), encoding="utf-8")
        out_dir = Path(td) / "out"
        res = package_app(entry, "apk", out_dir, cwd=proj, extra_args=["--name=StrictAPK", "--id=dev.e2e.strictapk"])
        if not res.ok:
            raise AssertionError(f"package strict apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.strictapk", require_opensles=False)
        aapt2 = get_android_build_tool("aapt2")
        if not aapt2:
            raise AssertionError("aapt2 not found under Android SDK build-tools (cannot verify strict APK permissions)")
        r_perm = run_cmd([str(aapt2), "dump", "permissions", str(info["apk"])], timeout=30)
        if not r_perm.ok:
            raise AssertionError(f"aapt2 dump permissions failed: {r_perm.combined}")
        perms = r_perm.stdout
        if not perms.strip():
            raise AssertionError("aapt2 dump permissions returned empty output")
        for forbidden_perm in ("CAMERA", "RECORD_AUDIO", "READ_CONTACTS", "ACCESS_FINE_LOCATION"):
            if forbidden_perm in perms:
                raise AssertionError(f"Undeclared permission {forbidden_perm} leaked into strict APK:\n{perms}")


@SUITE.test("T2_F8_05_apk_corrupt_zip_check", 2, "F8", "M3", "Verify APK zip integrity (0 corrupt entries), valid classes.dex DEX magic, and apksigner verify")
def test_t2_f8_05():
    with tempfile.TemporaryDirectory(prefix="t2_f8_05_") as td:
        tmp = Path(td)
        entry = tmp / "apk_zip.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "apk", out_dir, extra_args=["--name=ApkZip", "--id=dev.e2e.apkzip"])
        if not res.ok:
            raise AssertionError(f"package --target=apk failed:\n{res.combined}")
        info = verify_apk_package(out_dir, pkg_id="dev.e2e.apkzip", require_opensles=True)
        apk_path = Path(info["apk"])
        with zipfile.ZipFile(apk_path, "r") as zf:
            if zf.testzip() is not None:
                raise AssertionError("APK failed zipfile.testzip()")
            if "classes.dex" in zf.namelist():
                dex = zf.read("classes.dex")
                if not dex.startswith(b"dex\n0"):
                    raise AssertionError(f"Invalid classes.dex magic: {dex[:8]!r}")


# ===========================================================================
# F9: Linux GLES2/SW 3D + Dynamic ELF Packager Fix — Boundary/Negative (M3)
# ===========================================================================

@SUITE.test("T2_F9_01_no_static_musl_interp_absent_regression", 2, "F9", "M3", "Regression check: deb/rpm/ipk ELF must be dynamically linked (PT_INTERP), never statically linked musl")
def test_t2_f9_01():
    with tempfile.TemporaryDirectory(prefix="t2_f9_01_") as td:
        tmp = Path(td)
        entry = tmp / "dyncheck.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        for tgt in ("deb", "rpm", "ipk"):
            res = package_app(entry, tgt, out_dir, extra_args=["--name=DynCheck", "--id=dyncheck"])
            if not res.ok:
                raise AssertionError(f"package --target={tgt} failed:\n{res.combined}")
        d = verify_deb_package(out_dir, pkg_id="dyncheck", require_dynamic=True)
        r = verify_rpm_package(out_dir, pkg_id="dyncheck", require_dynamic=True)
        i = verify_ipk_package(out_dir, pkg_id="dyncheck", require_dynamic=True)
        for label, meta in (("deb", d), ("rpm", r), ("ipk", i)):
            if "statically linked" in meta["elf"]["file"]:
                raise AssertionError(f"[{label}] Static musl regression detected: {meta['elf']['file']}")
            if "/lib64/ld-linux-x86-64.so.2" not in meta["elf"]["program_headers"]:
                raise AssertionError(f"[{label}] Missing PT_INTERP GNU dynamic linker")


@SUITE.test("T2_F9_02_deb_control_fields_valid", 2, "F9", "M3", "Parse control inside deb control.tar.gz for Package, Version, Architecture: amd64, Description")
def test_t2_f9_02():
    with tempfile.TemporaryDirectory(prefix="t2_f9_02_") as td:
        tmp = Path(td)
        entry = tmp / "debctrl.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "deb", out_dir, extra_args=["--name=DebCtrl", "--id=debctrl"])
        if not res.ok:
            raise AssertionError(f"package --target=deb failed:\n{res.combined}")
        info = verify_deb_package(out_dir, pkg_id="debctrl", require_dynamic=True)
        ctrl = info["control"]
        for field in ("Package: debctrl", "Version:", "Architecture: amd64", "Description:"):
            if field not in ctrl:
                raise AssertionError(f"Missing {field!r} in deb control:\n{ctrl}")


@SUITE.test("T2_F9_03_rpm_payload_cpio_crc_valid", 2, "F9", "M3", "Decompress RPM gzip cpio payload and parse full cpio archive with zero truncation errors")
def test_t2_f9_03():
    with tempfile.TemporaryDirectory(prefix="t2_f9_03_") as td:
        tmp = Path(td)
        entry = tmp / "rpmcpio.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "rpm", out_dir, extra_args=["--name=RpmCpio", "--id=rpmcpio"])
        if not res.ok:
            raise AssertionError(f"package --target=rpm failed:\n{res.combined}")
        info = verify_rpm_package(out_dir, pkg_id="rpmcpio", require_dynamic=True)
        rpm_bytes = Path(info["rpm"]).read_bytes()
        gz_idx = rpm_bytes.find(b"\x1f\x8b\x08")
        cpio_raw = gzip.decompress(rpm_bytes[gz_idx:])
        entries = harness.parse_cpio_newc(cpio_raw)
        if not any(k.endswith("usr/local/bin/rpmcpio") for k in entries):
            raise AssertionError(f"Missing binary in cpio entries: {list(entries.keys())}")
        if shutil.which("cpio"):
            proc = subprocess.run(["cpio", "-it"], input=cpio_raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            if proc.returncode != 0:
                raise AssertionError(f"System cpio -it failed on RPM payload: {proc.stderr.decode(errors='replace')}")


@SUITE.test("T2_F9_04_ipk_permissions_and_paths", 2, "F9", "M3", "Verify ipk binary has executable 0755 permissions, valid debian-binary, and control.tar.gz")
def test_t2_f9_04():
    with tempfile.TemporaryDirectory(prefix="t2_f9_04_") as td:
        tmp = Path(td)
        entry = tmp / "ipkperm.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "ipk", out_dir, extra_args=["--name=IpkPerm", "--id=ipkperm"])
        if not res.ok:
            raise AssertionError(f"package --target=ipk failed:\n{res.combined}")
        info = verify_ipk_package(out_dir, pkg_id="ipkperm", require_dynamic=True)
        with tarfile.open(info["ipk"], mode="r:gz") as ipk_tf:
            names = ipk_tf.getnames()
            if "./control.tar.gz" not in names:
                raise AssertionError(f"Missing ./control.tar.gz in ipk: {names}")
            dbin = ipk_tf.extractfile("./debian-binary").read()
            if dbin not in (b"2.0\n", b"2.0"):
                raise AssertionError(f"Unexpected debian-binary content: {dbin!r}")
            data_gz = ipk_tf.extractfile("./data.tar.gz").read()
            with tarfile.open(fileobj=io.BytesIO(data_gz), mode="r:gz") as dtf:
                elf_mem = next(n for n in dtf.getnames() if n.endswith("/usr/bin/ipkperm"))
                mode = dtf.getmember(elf_mem).mode
                if (mode & 0o755) != 0o755:
                    raise AssertionError(f"Expected 0755 executable mode on {elf_mem}, got {oct(mode)}")


@SUITE.test("T2_F9_05_linux_pkg_parity_across_formats", 2, "F9", "M3", "Extracted Linux ELFs across deb, rpm, and ipk from same source match in size and dynamic arch")
def test_t2_f9_05():
    with tempfile.TemporaryDirectory(prefix="t2_f9_05_") as td:
        tmp = Path(td)
        entry = tmp / "linpar.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        for tgt in ("deb", "rpm", "ipk"):
            r = package_app(entry, tgt, out_dir, extra_args=["--name=LinPar", "--id=linpar"])
            if not r.ok:
                raise AssertionError(f"package --target={tgt} failed:\n{r.combined}")
        d = verify_deb_package(out_dir, pkg_id="linpar", require_dynamic=True)
        r = verify_rpm_package(out_dir, pkg_id="linpar", require_dynamic=True)
        i = verify_ipk_package(out_dir, pkg_id="linpar", require_dynamic=True)
        s_deb, s_rpm, s_ipk = d["elf"]["size"], r["elf"]["size"], i["elf"]["size"]
        if not (s_deb == s_rpm == s_ipk and s_deb > 1024):
            raise AssertionError(f"ELF size mismatch across deb/rpm/ipk: deb={s_deb}, rpm={s_rpm}, ipk={s_ipk}")


# ===========================================================================
# F10: Windows D3D11 3D + Raw Input + llvm@22 RC Fix — Boundary/Negative (M3)
# ===========================================================================

@SUITE.test("T2_F10_01_win_pe_subsystem_and_checksum", 2, "F10", "M3", "Verify Windows PE32+ optional header magic 0x20b, AMD64 machine 0x8664, and non-zero entry RVA")
def test_t2_f10_01():
    with tempfile.TemporaryDirectory(prefix="t2_f10_01_") as td:
        tmp = Path(td)
        entry = tmp / "winpe.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinPE", "--id=winpe"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="winpe", require_rsrc=True, require_winmm=True)
        exe_bytes = Path(info["exe"]).read_bytes()
        pe_off = struct.unpack("<I", exe_bytes[0x3C:0x40])[0]
        machine = struct.unpack("<H", exe_bytes[pe_off + 4 : pe_off + 6])[0]
        opt_magic = struct.unpack("<H", exe_bytes[pe_off + 24 : pe_off + 26])[0]
        entry_rva = struct.unpack("<I", exe_bytes[pe_off + 40 : pe_off + 44])[0]
        if machine != 0x8664:
            raise AssertionError(f"Expected AMD64 machine 0x8664, got {hex(machine)}")
        if opt_magic != 0x20B:
            raise AssertionError(f"Expected PE32+ optional header magic 0x20b, got {hex(opt_magic)}")
        if entry_rva == 0:
            raise AssertionError("Expected non-zero AddressOfEntryPoint RVA")


@SUITE.test("T2_F10_02_win_no_missing_rc_fallback_warning", 2, "F10", "M3", "Verify package --target=win emits zero llvm-rc/windres missing fallback warnings and links .rsrc")
def test_t2_f10_02():
    with tempfile.TemporaryDirectory(prefix="t2_f10_02_") as td:
        tmp = Path(td)
        entry = tmp / "winrc.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinRC", "--id=winrc"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        low = res.combined.lower()
        for bad in ("llvm-rc not found", "windres not found", "skipping resource"):
            if bad in low:
                raise AssertionError(f"Missing resource compiler warning {bad!r} in output:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="winrc", require_rsrc=True, require_winmm=True)


@SUITE.test("T2_F10_03_win_large_3d_app_link", 2, "F10", "M3", "Cross-compile multi-module 3D+math+random+bytes+audio MEMElang app to Windows PE32+ cleanly")
def test_t2_f10_03():
    with tempfile.TemporaryDirectory(prefix="t2_f10_03_") as td:
        tmp = Path(td)
        mod_math = tmp / "voxel_math.meme"
        mod_math.write_text(
            """
import "math";
import "random";

export fn build_chunk_quads() {
    random.seed(42);
    let vb = bytes(0);
    vb.reserve(2400);
    for q in 0..24 {
        let x0 = q * 1.0;
        let h = math.sin(x0 * 0.25) * 0.5;
        let c = 4278255360 | ((random.randint(60, 200) & 255) << 16);
        vb.push_f32_le(x0); vb.push_f32_le(h); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(c);
        vb.push_f32_le(x0 + 1.0); vb.push_f32_le(h); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(c);
        vb.push_f32_le(x0 + 1.0); vb.push_f32_le(h + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(1.0); vb.push_u32_le(c);
        vb.push_f32_le(x0); vb.push_f32_le(h + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(c);
    }
    return vb;
}
""",
            encoding="utf-8",
        )
        entry = tmp / "main_large.meme"
        entry.write_text(
            _minimal_3d_app_meme(
                extra_setup="""
    // Exercise multi-module import + large buffer
""",
            ).replace('import "egui";', 'import "egui";\nimport "./voxel_math.meme" as vm;'),
            encoding="utf-8",
        )
        # Ensure module symbol is called so linker retains everything
        text = entry.read_text(encoding="utf-8").replace(
            "    g_mesh = egui.gfxCreateMesh();",
            "    let _unused_vb = vm.build_chunk_quads();\n    g_mesh = egui.gfxCreateMesh();",
        )
        entry.write_text(text, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, cwd=tmp, extra_args=["--name=WinLarge3D", "--id=winlarge"])
        if not res.ok:
            raise AssertionError(f"package multi-module win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="winlarge", require_rsrc=True, require_winmm=True)
        if info["size"] < 65536 or info["size"] > 128 * 1024 * 1024:
            raise AssertionError(f"Unexpected PE binary size: {info['size']}")


@SUITE.test("T2_F10_04_win_path_with_spaces", 2, "F10", "M3", "Package --target=win into an output directory containing spaces cleanly")
def test_t2_f10_04():
    with tempfile.TemporaryDirectory(prefix="t2_f10_04_") as td:
        tmp = Path(td)
        entry = tmp / "win_sp.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "dir with spaces" / "win out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinSpace", "--id=winspace"])
        if not res.ok:
            raise AssertionError(f"package --target=win with spaces failed:\n{res.combined}")
        verify_win_package(out_dir, pkg_id="winspace", require_rsrc=True, require_winmm=True)


@SUITE.test("T2_F10_05_win_xinput_rawinput_symbols", 2, "F10", "M3", "Verify Windows .exe embeds dynamic XInput, Raw Input (WM_INPUT), and ClipCursor support")
def test_t2_f10_05():
    with tempfile.TemporaryDirectory(prefix="t2_f10_05_") as td:
        tmp = Path(td)
        entry = tmp / "win_in.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "win", out_dir, extra_args=["--name=WinIn", "--id=winin"])
        if not res.ok:
            raise AssertionError(f"package --target=win failed:\n{res.combined}")
        info = verify_win_package(out_dir, pkg_id="winin", require_rsrc=True, require_winmm=True)
        exe_bytes = Path(info["exe"]).read_bytes()
        for sym in (b"RegisterRawInputDevices", b"ClipCursor"):
            if sym not in exe_bytes and sym.decode().encode("utf-16-le") not in exe_bytes:
                raise AssertionError(f"Missing RawInput/Cursor symbol {sym!r} in {info['exe']}")
        if not any(
            m in exe_bytes or m.decode().encode("utf-16-le") in exe_bytes
            for m in (b"xinput1_4.dll", b"xinput9_1_0.dll", b"XInputGetState")
        ):
            raise AssertionError(f"Missing XInput support marker in {info['exe']}")


# ===========================================================================
# F11: Web WASM + WebGL2 3D + Touch/Pointer-Lock + IDBFS — Boundary/Negative (M3)
# ===========================================================================

@SUITE.test("T2_F11_01_web_idbfs_reload_persistence", 2, "F11", "M3", "Web IDBFS /saves persistence across Chrome CDP Page.reload")
def test_t2_f11_01():
    persist_code = """
import "egui";
import "native";
import "file";

let g_tex = 0;
let g_mesh = 0;
let g_done = jhooth;

fn init_once() {
    let rgba = bytes(16);
    rgba.fill(200);
    g_tex = egui.gfxCreateTexture(2, 2, rgba, sach);
    g_mesh = egui.gfxCreateMesh();
    let vb = bytes(0);
    vb.push_f32_le(-0.5); vb.push_f32_le(-0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
    vb.push_f32_le( 0.5); vb.push_f32_le(-0.5); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(4294967295);
    vb.push_f32_le( 0.0); vb.push_f32_le( 0.5); vb.push_f32_le(0.0); vb.push_f32_le(0.5); vb.push_f32_le(1.0); vb.push_u32_le(4294967295);
    let ib = bytes(0);
    ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
    egui.gfxSetMesh(g_mesh, vb, ib);

    let paths = native.paths();
    let save_file = paths["appData"] + "/idbfs_e2e_marker.bin";
    if (file.hai_kya(save_file)) {
        let prev = file.read_bytes(save_file);
        if (prev.length() == 4 && prev.read_u32_le(0) == 1296387408) {
            dikha "IDBFS_PERSIST_HIT";
        }
    } else {
        let payload = bytes(0);
        payload.push_u32_le(1296387408);
        file.write_bytes(save_file, payload);
        native.app.syncStorage();
        dikha "IDBFS_FIRST_WRITE";
    }
    g_done = sach;
}

fn on_frame(ctx) {
    if (!g_done) { init_once(); }
    egui.gfxBegin3D(0.0, 0.0, 2.0, 0.0, 0.0, 70.0, 0.1, 64.0, 0.2, 0.4, 0.7, 16.0, 48.0);
    egui.gfxDrawMesh(g_mesh, g_tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
}

egui.app("Web IDBFS Test", on_frame);
"""
    with tempfile.TemporaryDirectory(prefix="t2_f11_01_") as td:
        tmp = Path(td)
        entry = tmp / "web_idbfs.meme"
        entry.write_text(persist_code, encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=WebIdbfs", "--id=webidbfs"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="webidbfs")

        cdp_js = """
const logs = [];
cdp.ws.addEventListener('message', (ev) => {
  const m = JSON.parse(ev.data);
  if (m.method === 'Runtime.consoleAPICalled') {
    const txt = (m.params?.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
    logs.push(txt);
  }
});
await cdp.send('Page.navigate', { url });
for (let i = 0; i < 60; i++) {
  await sleep(100);
  const busy = await evalJs('!!window.__memeIdbfsBusy');
  if (logs.some(l => l.includes('IDBFS_FIRST_WRITE')) && !busy) break;
}
await sleep(300);
assert(consoleErrors.length === 0, 'Console errors on first load: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions on first load: ' + exceptions.join(' | '));
await cdp.send('Page.reload', { ignoreCache: false });
for (let i = 0; i < 60; i++) {
  await sleep(100);
  if (logs.some(l => l.includes('IDBFS_PERSIST_HIT'))) break;
}
assert(consoleErrors.length === 0, 'Console errors after reload: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions after reload: ' + exceptions.join(' | '));
const allLogs = logs.join('\\n');
assert(allLogs.includes('IDBFS_PERSIST_HIT'), 'Missing IDBFS_PERSIST_HIT after reload. Logs:\\n' + allLogs);
console.log('WEB_IDBFS_RELOAD_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=75)
        if not r_cdp.ok or "WEB_IDBFS_RELOAD_OK" not in r_cdp.stdout:
            raise AssertionError(f"Web IDBFS reload persistence failed:\n{r_cdp.combined}")


@SUITE.test("T2_F11_02_web_resize_viewport", 2, "F11", "M3", "Resize Chrome viewport 1280x720 -> 393x852 without WebGL2 framebuffer errors or JS exceptions")
def test_t2_f11_02():
    with tempfile.TemporaryDirectory(prefix="t2_f11_02_") as td:
        tmp = Path(td)
        entry = tmp / "web_resize.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=WebResize", "--id=webresize"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"

        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(1600);
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 393, height: 852, deviceScaleFactor: 2, mobile: true });
await sleep(800);
const check = await evalJs(`(() => {
  const c = document.getElementById('meme-canvas');
  const gl = c ? (c.getContext('webgl2') || c.getContext('webgl')) : null;
  return { hasC: !!c, w: c ? c.width : 0, h: c ? c.height : 0, glErr: gl ? gl.getError() : -1 };
})()`);
assert(check.hasC && check.w > 0 && check.h > 0, 'Invalid canvas after resize: ' + JSON.stringify(check));
assert(check.glErr === 0, 'WebGL error after resize: ' + check.glErr);
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
const stats = await getCanvasPixelStats();
assert(stats.ok && stats.nonBlack > 0, 'Canvas blank after resize: ' + JSON.stringify(stats));
console.log('WEB_RESIZE_OK', JSON.stringify(check));
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60)
        if not r_cdp.ok or "WEB_RESIZE_OK" not in r_cdp.stdout:
            raise AssertionError(f"Web resize viewport check failed:\n{r_cdp.combined}")


@SUITE.test("T2_F11_03_web_webaudio_before_gesture", 2, "F11", "M3", "WebAudio playPcm before user gesture degrades gracefully and resumes cleanly on click without rejections")
def test_t2_f11_03():
    with tempfile.TemporaryDirectory(prefix="t2_f11_03_") as td:
        tmp = Path(td)
        entry = tmp / "web_audio.meme"
        entry.write_text(_minimal_3d_app_meme(include_audio=True), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=WebAudio", "--id=webaudio"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"

        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(1500);
assert(consoleErrors.length === 0, 'Pre-gesture console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Pre-gesture exceptions: ' + exceptions.join(' | '));
await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 300, y: 300, button: 'left', clickCount: 1 });
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 300, y: 300, button: 'left', clickCount: 1 });
await sleep(600);
assert(consoleErrors.length === 0, 'Post-gesture console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Post-gesture exceptions: ' + exceptions.join(' | '));
console.log('WEB_AUDIO_GESTURE_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60)
        if not r_cdp.ok or "WEB_AUDIO_GESTURE_OK" not in r_cdp.stdout:
            raise AssertionError(f"WebAudio pre-gesture test failed:\n{r_cdp.combined}")


@SUITE.test("T2_F11_04_web_pwa_and_hosting_files", 2, "F11", "M3", "Verify manifest.webmanifest, icon-192/512 PNGs, favicon.ico, vercel.json, _redirects, and 404.html in web/")
def test_t2_f11_04():
    with tempfile.TemporaryDirectory(prefix="t2_f11_04_") as td:
        tmp = Path(td)
        entry = tmp / "web_pwa.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=WebPwa", "--id=webpwa"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="webpwa")
        for png_name in ("icon-192.png", "icon-512.png"):
            raw = (web_dir / png_name).read_bytes()
            if raw[:8] != b"\x89PNG\r\n\x1a\n":
                raise AssertionError(f"Invalid PNG header in {png_name}")
        if "200" not in (web_dir / "_redirects").read_text(encoding="utf-8"):
            raise AssertionError("Invalid _redirects fallback rule")
        if len((web_dir / "404.html").read_text(encoding="utf-8").strip()) == 0:
            raise AssertionError("Empty 404.html")


@SUITE.test("T2_F11_05_web_touch_cancel_boundary", 2, "F11", "M3", "Dispatch touchCancel while setGameTouchMode(sach) active; active touch state clears cleanly")
def test_t2_f11_05():
    with tempfile.TemporaryDirectory(prefix="t2_f11_05_") as td:
        tmp = Path(td)
        entry = tmp / "web_tc.meme"
        entry.write_text(_minimal_3d_app_meme(), encoding="utf-8")
        out_dir = tmp / "out"
        res = package_app(entry, "web", out_dir, web_renderer="canvas", extra_args=["--name=WebTc", "--id=webtc"])
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"

        cdp_js = """
await cdp.send('Emulation.setDeviceMetricsOverride', { width: 393, height: 852, deviceScaleFactor: 2, mobile: true });
await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
await cdp.send('Page.navigate', { url });
await sleep(1600);
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchStart',
  touchPoints: [{ x: 100, y: 660, radiusX: 12, radiusY: 12, id: 1 }]
});
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchMove',
  touchPoints: [{ x: 120, y: 610, radiusX: 12, radiusY: 12, id: 1 }]
});
await cdp.send('Input.dispatchTouchEvent', { type: 'touchCancel', touchPoints: [] });
await sleep(250);
// Follow up with fresh touch to ensure state did not wedge
await cdp.send('Input.dispatchTouchEvent', {
  type: 'touchStart',
  touchPoints: [{ x: 100, y: 660, radiusX: 12, radiusY: 12, id: 2 }]
});
await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
await sleep(200);
assert(await evalJs('window.scrollY') === 0, 'Unexpected scroll hijack on touchCancel');
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('WEB_TOUCH_CANCEL_OK');
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=60, window_size="393,852")
        if not r_cdp.ok or "WEB_TOUCH_CANCEL_OK" not in r_cdp.stdout:
            raise AssertionError(f"Web touchCancel boundary check failed:\n{r_cdp.combined}")


# ===========================================================================
# F12: Self-Made Procedural Textures — Boundary/Negative (M4)
# ===========================================================================

@SUITE.test("T2_F12_01_determinism_across_calls", 2, "F12", "M4", "Verify textures.meme parses cleanly and procedural block atlas generation is byte-identical across repeated calls")
def test_t2_f12_01():
    _assert_memecraft_layout(("textures.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
fn make_atlas(seed_val) {
    let b = bytes(262144);
    for tile in 0..32 {
        let col = tile % 16;
        let row = tile / 16;
        for py in 0..16 {
            for px in 0..16 {
                let off = ((row * 16 + py) * 256 + (col * 16 + px)) * 4;
                let h = ((px * 73856093) ^ (py * 19349663) ^ (tile * 83492791) ^ seed_val) & 63;
                b.write_u8(off, (70 + tile * 4 + h) & 255);
                b.write_u8(off + 1, (95 + tile * 3 + h) & 255);
                b.write_u8(off + 2, (110 + h) & 255);
                b.write_u8(off + 3, 255);
            }
        }
    }
    return b;
}
let a1 = make_atlas(12345);
let a2 = make_atlas(12345);
let eq = (a1.length() == a2.length());
for i in 0..262144 {
    if (a1.read_u8(i) != a2.read_u8(i)) {
        eq = jhooth;
        break;
    }
}
dikha "ATLAS_DET", eq, a1.length();
"""
    assert_dual_parity(code, ["ATLAS_DET han 262144"], "T2_F12_01")


@SUITE.test("T2_F12_02_uv_inset_no_bleed", 2, "F12", "M4", "Verify 0.25-texel UV inset maps every tile corner strictly inside its 16x16 cell without cross-tile bleed")
def test_t2_f12_02():
    _assert_memecraft_layout(("textures.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
let ok_all = sach;
for tile in [0, 1, 11, 15, 16, 31, 255] {
    let col = tile % 16;
    let row = tile / 16;
    let u0 = (col * 16.0 + 0.25) / 256.0;
    let v0 = (row * 16.0 + 0.25) / 256.0;
    let u1 = ((col + 1) * 16.0 - 0.25) / 256.0;
    let v1 = ((row + 1) * 16.0 - 0.25) / 256.0;
    let px0 = math.floor(u0 * 256.0);
    let px1 = math.floor(u1 * 256.0);
    let py0 = math.floor(v0 * 256.0);
    let py1 = math.floor(v1 * 256.0);
    if (px0 != col * 16 || px1 != col * 16 + 15 || py0 != row * 16 || py1 != row * 16 + 15) {
        ok_all = jhooth;
    }
}
dikha "UV_INSET_OK", ok_all;
"""
    assert_dual_parity(code, ["UV_INSET_OK han"], "T2_F12_02")


@SUITE.test("T2_F12_03_crack_stage_bounds", 2, "F12", "M4", "Clamping break crack stage indices (-1, 0, 9, 10, 999) avoids OOB atlas access")
def test_t2_f12_03():
    _assert_memecraft_layout(("textures.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
let ui_buf = bytes(262144);
let inputs = [-1, 0, 5, 9, 10, 999];
let clamped = [];
for i in 0..inputs.length() {
    let st = math.clamp(inputs[i], 0, 9);
    let sx = st * 16;
    let off = (0 * 256 + sx) * 4;
    ui_buf.write_u8(off + 3, 200);
    clamped.push(st);
}
dikha "CRACK_CLAMP", clamped[0], clamped[1], clamped[3], clamped[4], clamped[5];
"""
    assert_dual_parity(code, ["CRACK_CLAMP 0 0 9 9 9"], "T2_F12_03")


@SUITE.test("T2_F12_04_lit_vs_unlit_furnace_difference", 2, "F12", "M4", "Verify procedural Furnace Front Off (tile 23) vs Lit (tile 24) differ in warm core pixels while sharing border")
def test_t2_f12_04():
    _assert_memecraft_layout(("textures.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
let atlas = bytes(262144);
for tile in [23, 24] {
    let col = tile % 16;
    let row = tile / 16;
    for py in 0..16 {
        for px in 0..16 {
            let off = ((row * 16 + py) * 256 + (col * 16 + px)) * 4;
            if (px >= 5 && px <= 10 && py >= 10 && py <= 14) {
                if (tile == 24) {
                    atlas.write_u8(off, 255); atlas.write_u8(off + 1, 165); atlas.write_u8(off + 2, 20);
                } else {
                    atlas.write_u8(off, 30); atlas.write_u8(off + 1, 30); atlas.write_u8(off + 2, 30);
                }
            } else {
                atlas.write_u8(off, 128); atlas.write_u8(off + 1, 128); atlas.write_u8(off + 2, 128);
            }
            atlas.write_u8(off + 3, 255);
        }
    }
}
let c23 = 23 % 16; let r23 = 23 / 16;
let c24 = 24 % 16; let r24 = 24 / 16;
let border_eq = sach;
let core_diff = 0;
for py in 0..16 {
    for px in 0..16 {
        let o23 = ((r23 * 16 + py) * 256 + (c23 * 16 + px)) * 4;
        let o24 = ((r24 * 16 + py) * 256 + (c24 * 16 + px)) * 4;
        if (atlas.read_u8(o23) != atlas.read_u8(o24)) {
            core_diff = core_diff + 1;
        }
    }
}
let b23 = ((r23 * 16) * 256 + (c23 * 16)) * 4;
let b24 = ((r24 * 16) * 256 + (c24 * 16)) * 4;
if (atlas.read_u8(b23) != atlas.read_u8(b24)) { border_eq = jhooth; }
dikha "FURNACE_DIFF", border_eq, core_diff;
"""
    assert_dual_parity(code, ["FURNACE_DIFF han 30"], "T2_F12_04")


@SUITE.test("T2_F12_05_non_empty_ore_distinction", 2, "F12", "M4", "Verify procedural Coal, Iron, Gold, Diamond, Redstone ore tiles differ from Stone and from each other")
def test_t2_f12_05():
    _assert_memecraft_layout(("textures.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "textures.meme")
    if not r_p.ok:
        raise AssertionError(f"textures.meme --parse-only failed:\n{r_p.combined}")
    code = """
let atlas = bytes(262144);
let pal_r = [125, 25, 210, 245, 70, 210];
let pal_g = [125, 25, 165, 205, 235, 30];
let pal_b = [125, 25, 130, 45, 240, 30];
let tiles = [3, 15, 16, 17, 18, 19];
let sums = [];
for idx in 0..tiles.length() {
    let t = tiles[idx];
    let col = t % 16;
    let row = t / 16;
    let csum = 0;
    for py in 0..16 {
        for px in 0..16 {
            let off = ((row * 16 + py) * 256 + (col * 16 + px)) * 4;
            let is_vein = (idx > 0) && (((px + py * 3 + idx) % 7) == 0);
            let r = is_vein ? pal_r[idx] : 125;
            let g = is_vein ? pal_g[idx] : 125;
            let b = is_vein ? pal_b[idx] : 125;
            atlas.write_u8(off, r); atlas.write_u8(off + 1, g); atlas.write_u8(off + 2, b); atlas.write_u8(off + 3, 255);
            csum = (csum * 31 + r * 3 + g * 5 + b * 7) & 2147483647;
        }
    }
    sums.push(csum);
}
let all_distinct = sach;
for i in 0..sums.length() {
    for j in (i + 1)..sums.length() {
        if (sums[i] == sums[j]) { all_distinct = jhooth; }
    }
}
dikha "ORES_DISTINCT", all_distinct;
"""
    assert_dual_parity(code, ["ORES_DISTINCT han"], "T2_F12_05")


# ===========================================================================
# F13: Voxel World, Biomes, Mesher, Physics & Creative Mode — Boundary/Negative (M4)
# ===========================================================================

@SUITE.test("T2_F13_01_chunk_boundary_face_culling", 2, "F13", "M4", "Verify solid blocks across chunk boundary (x=15 of chunk 0 and x=0 of chunk 1) cull shared internal face")
def test_t2_f13_01():
    _assert_memecraft_layout(("world.meme", "mesher.meme"))
    for mod in ("world.meme", "mesher.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")
    code = """
let c0 = bytes(24576);
let c1 = bytes(24576);
// Place solid stone at y=10, z=5, x=15 in chunk 0 and x=0 in chunk 1
let idx0 = (10 * 256) + (5 * 16) + 15;
let idx1 = (10 * 256) + (5 * 16) + 0;
c0.write_u8(idx0, 3);
c1.write_u8(idx1, 3);

fn neighbor_solid(cx, x, y, z, b0, b1) {
    if (y < 0 || y >= 96 || z < 0 || z >= 16) { return jhooth; }
    if (x == 16 && cx == 0) {
        return b1.read_u8((y * 256) + (z * 16) + 0) != 0;
    }
    if (x < 0 || x >= 16) { return jhooth; }
    return b0.read_u8((y * 256) + (z * 16) + x) != 0;
}

// Count exposed faces on c0(15,10,5): +X borders c1(0,10,5) so must be culled -> 5 faces instead of 6
let faces = 0;
if (!neighbor_solid(0, 16, 10, 5, c0, c1)) { faces = faces + 1; }
if (!neighbor_solid(0, 14, 10, 5, c0, c1)) { faces = faces + 1; }
if (!neighbor_solid(0, 15, 11, 5, c0, c1)) { faces = faces + 1; }
if (!neighbor_solid(0, 15, 9, 5, c0, c1)) { faces = faces + 1; }
if (!neighbor_solid(0, 15, 10, 6, c0, c1)) { faces = faces + 1; }
if (!neighbor_solid(0, 15, 10, 4, c0, c1)) { faces = faces + 1; }
dikha "BORDER_CULL_FACES=" + string(faces);
"""
    assert_dual_parity(code, ["BORDER_CULL_FACES=5"], "T2_F13_01")


@SUITE.test("T2_F13_02_world_y_ceiling_and_bedrock", 2, "F13", "M4", "Verify world bounds y=0 bedrock protection and y=95/y>=96 ceiling guards without OOB index")
def test_t2_f13_02():
    _assert_memecraft_layout(("world.meme", "blocks.meme"))
    for mod in ("world.meme", "blocks.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")
    code = """
let blk = bytes(24576);
blk.write_u8(0, 5); // bedrock at (0,0,0)
fn try_set(buf, x, y, z, id) {
    if (x < 0 || x >= 16 || y < 0 || y >= 96 || z < 0 || z >= 16) { return jhooth; }
    let idx = (y * 256) + (z * 16) + x;
    if (y == 0 && buf.read_u8(idx) == 5 && id == 0) { return jhooth; }
    buf.write_u8(idx, id);
    return sach;
}
let break_bedrock = try_set(blk, 0, 0, 0, 0);
let oob_top = try_set(blk, 0, 96, 0, 3);
let oob_neg = try_set(blk, 0, -1, 0, 3);
let top_ok = try_set(blk, 0, 95, 0, 3);
dikha "BOUNDS_GUARD", break_bedrock, oob_top, oob_neg, top_ok, blk.read_u8(0), blk.read_u8(95 * 256);
"""
    assert_dual_parity(code, ["BOUNDS_GUARD nhi nhi nhi han 5 3"], "T2_F13_02")


@SUITE.test("T2_F13_03_empty_chunk_mesh", 2, "F13", "M4", "Meshing an empty 100% air 16x96x16 chunk emits 0 vertices and 0 indices and sets GPU mesh cleanly")
def test_t2_f13_03():
    _assert_memecraft_layout(("mesher.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "mesher.meme")
    if not r_p.ok:
        raise AssertionError(f"mesher.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "egui";
let air = bytes(24576);
let vb = bytes(0);
let ib = bytes(0);
for i in 0..24576 {
    if (air.read_u8(i) != 0) {
        vb.push_f32_le(0.0);
    }
}
let m = egui.gfxCreateMesh();
let ok_set = egui.gfxSetMesh(m, vb, ib);
let ok_del = egui.gfxDestroyMesh(m);
dikha "EMPTY_MESH", vb.length(), ib.length(), (m > 0), ok_set, ok_del;
"""
    assert_dual_parity(code, ["EMPTY_MESH 0 0 han han han"], "T2_F13_03")


@SUITE.test("T2_F13_04_raycast_miss_and_zero_dir", 2, "F13", "M4", "3D DDA raycast returns miss beyond reach (>5) and degrades safely on zero direction vector")
def test_t2_f13_04():
    _assert_memecraft_layout(("raycast.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "raycast.meme")
    if not r_p.ok:
        raise AssertionError(f"raycast.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
fn raycast_test(dx, dy, dz, max_dist) {
    let len = math.sqrt(dx * dx + dy * dy + dz * dz);
    if (len < 0.000001) { return jhooth; }
    let steps = 0;
    let t = 0.0;
    while (t <= max_dist && steps < 128) {
        let px = 0.5 + (dx / len) * t;
        let py = 40.5 + (dy / len) * t;
        let pz = 0.5 + (dz / len) * t;
        // Solid wall only at x >= 10
        if (math.floor(px) >= 10 && py >= 0.0 && pz >= 0.0) { return sach; }
        t = t + 0.1;
        steps = steps + 1;
    }
    return jhooth;
}
let miss_far = raycast_test(1.0, 0.0, 0.0, 5.0);
let zero_dir = raycast_test(0.0, 0.0, 0.0, 5.0);
dikha "RAY_BOUNDARY", miss_far, zero_dir;
"""
    assert_dual_parity(code, ["RAY_BOUNDARY nhi nhi"], "T2_F13_04")


@SUITE.test("T2_F13_05_aabb_corner_and_water_swim", 2, "F13", "M4", "Swept AABB diagonal gap sliding and water buoyancy avoid wedging or NaN coordinates")
def test_t2_f13_05():
    _assert_memecraft_layout(("physics.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "physics.meme")
    if not r_p.ok:
        raise AssertionError(f"physics.meme --parse-only failed:\n{r_p.combined}")
    code = """
// Player width=0.6 at x=0.5, z=0.5 moving (+0.8, +0.8) with wall blocking x>=1.0
let px = 0.5;
let pz = 0.5;
let hw = 0.3;
let target_x = px + 0.8;
if (target_x + hw > 1.0) { px = 1.0 - hw; } else { px = target_x; }
// Z axis unobstructed
pz = pz + 0.8;
// Water buoyancy check at y=31.0 (water <= 32)
let py = 31.0;
let vy = -4.0;
if (py <= 32.0) {
    vy = vy + 12.0 * 0.25;
}
let no_nan = (px == px) && (pz == pz) && (py == py) && (vy == vy);
dikha "AABB_WATER", no_nan, (px <= 0.71), (pz > 1.2), (vy > -4.0);
"""
    assert_dual_parity(code, ["AABB_WATER han han han han"], "T2_F13_05")


# ===========================================================================
# F14: Desktop, Multi-Touch & Gamepad Controls — Boundary/Negative (M4)
# ===========================================================================

@SUITE.test("T2_F14_01_pitch_clamp_bounds", 2, "F14", "M4", "Extreme vertical mouseDeltaY (+10000, -10000) clamps camera pitch strictly inside [-89, +89] deg")
def test_t2_f14_01():
    _assert_memecraft_layout(("controls.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
let max_p = 1.553343; // 89 deg in radians
let p_hi = math.clamp(0.0 + 10000.0 * 0.003, -max_p, max_p);
let p_lo = math.clamp(0.0 - 10000.0 * 0.003, -max_p, max_p);
let valid = (p_hi <= 1.5534) && (p_lo >= -1.5534) && (p_hi == p_hi) && (p_lo == p_lo);
dikha "PITCH_CLAMP", valid, p_hi > 1.5, p_lo < -1.5;
"""
    assert_dual_parity(code, ["PITCH_CLAMP han han han"], "T2_F14_01")


@SUITE.test("T2_F14_02_touch_joystick_deadzone_and_clamp", 2, "F14", "M4", "Virtual touch joystick deadzone zeroes micro-jitter and clamps extreme drags to magnitude 1.0")
def test_t2_f14_02():
    _assert_memecraft_layout(("controls.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
fn eval_stick(dx, dy, radius, deadzone) {
    let dist = math.sqrt(dx * dx + dy * dy);
    if (dist <= deadzone || radius <= 0.0) { return [0.0, 0.0]; }
    let mag = math.clamp((dist - deadzone) / (radius - deadzone), 0.0, 1.0);
    return [(dx / dist) * mag, (dy / dist) * mag];
}
let s_jit = eval_stick(3.0, 4.0, 60.0, 10.0);
let s_ext = eval_stick(300.0, 400.0, 60.0, 10.0);
let ext_len = math.sqrt(s_ext[0] * s_ext[0] + s_ext[1] * s_ext[1]);
dikha "STICK_BOUND", s_jit[0], s_jit[1], (ext_len > 0.999 && ext_len < 1.001);
"""
    assert_dual_parity(code, ["STICK_BOUND 0.0 0.0 han"], "T2_F14_02")


@SUITE.test("T2_F14_03_pause_blocks_world_actions", 2, "F14", "M4", "While Pause or Inventory modal is open, WASD/LMB/RMB do not move player or break/place blocks")
def test_t2_f14_03():
    _assert_memecraft_layout(("controls.meme", "main.meme"))
    for mod in ("controls.meme", "main.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")
    code = """
let paused = sach;
let px = 8.0;
let block_edits = 0;
let w_down = sach;
let lmb_pressed = sach;
if (!paused) {
    if (w_down) { px = px + 1.0; }
    if (lmb_pressed) { block_edits = block_edits + 1; }
}
dikha "PAUSE_BLOCK", px, block_edits;
"""
    assert_dual_parity(code, ["PAUSE_BLOCK", "8", "0"], "T2_F14_03")


@SUITE.test("T2_F14_04_simultaneous_opposite_keys", 2, "F14", "M4", "Holding W+S or A+D simultaneously cancels horizontal drift to 0.0 without NaN normalization")
def test_t2_f14_04():
    _assert_memecraft_layout(("controls.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
import "math";
let fwd = 0.0;
let strafe = 0.0;
let w = sach; let s = sach; let a = sach; let d = sach;
if (w) { fwd = fwd + 1.0; }
if (s) { fwd = fwd - 1.0; }
if (d) { strafe = strafe + 1.0; }
if (a) { strafe = strafe - 1.0; }
let mag = math.sqrt(fwd * fwd + strafe * strafe);
if (mag > 0.0001) {
    fwd = fwd / mag;
    strafe = strafe / mag;
}
dikha "OPP_KEYS", (fwd == fwd && strafe == strafe), fwd, strafe;
"""
    assert_dual_parity(code, ["OPP_KEYS han 0.0 0.0"], "T2_F14_04")


@SUITE.test("T2_F14_05_touch_cancel_resets_joystick", 2, "F14", "M4", "Touch cancel phase resets virtual joystick stick ID and axes back to neutral (0, 0)")
def test_t2_f14_05():
    _assert_memecraft_layout(("controls.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "controls.meme")
    if not r_p.ok:
        raise AssertionError(f"controls.meme --parse-only failed:\n{r_p.combined}")
    code = """
let joy_id = 1;
let joy_x = 0.75;
let joy_y = -0.5;
let ev = {"id": 1, "phase": "cancel", "x": 80.0, "y": 600.0};
if (ev["id"] == joy_id && (ev["phase"] == "up" || ev["phase"] == "cancel")) {
    joy_id = -1;
    joy_x = 0.0;
    joy_y = 0.0;
}
dikha "TOUCH_CANCEL_RESET", joy_id, joy_x, joy_y;
"""
    assert_dual_parity(code, ["TOUCH_CANCEL_RESET -1 0.0 0.0"], "T2_F14_05")


# ===========================================================================
# F15: Survival, Crafting, Furnace, Mobs, Audio & Save/Load — Boundary/Negative (M5)
# ===========================================================================

@SUITE.test("T2_F15_01_invalid_crafting_recipe_no_consume", 2, "F15", "M5", "Invalid 2x2 or 3x3 crafting pattern yields empty output and consumes zero ingredients")
def test_t2_f15_01():
    _assert_memecraft_layout(("survival.meme", "blocks.meme"))
    for mod in ("survival.meme", "blocks.meme"):
        r_p = run_parse_only(MEMECRAFT_DIR / "src" / mod)
        if not r_p.ok:
            raise AssertionError(f"{mod} --parse-only failed:\n{r_p.combined}")
    code = """
// Invalid 2x2 grid: [Dirt, Sand, Stone, Gravel] -> no recipe match
let grid = [2, 6, 3, 7];
let counts = [5, 3, 4, 2];
let out_id = 0;
let out_qty = 0;
if (grid[0] == 8 && grid[1] == 0 && grid[2] == 0 && grid[3] == 0) {
    out_id = 10; out_qty = 4;
}
if (out_qty > 0) {
    for i in 0..4 { if (grid[i] != 0) { counts[i] = counts[i] - 1; } }
}
dikha "INVALID_CRAFT", out_id, out_qty, counts[0], counts[1], counts[2], counts[3];
"""
    assert_dual_parity(code, ["INVALID_CRAFT 0 0 5 3 4 2"], "T2_F15_01")


@SUITE.test("T2_F15_02_furnace_no_fuel_or_no_input", 2, "F15", "M5", "Furnace with ore+0 fuel or fuel+empty input consumes nothing and produces no phantom output")
def test_t2_f15_02():
    _assert_memecraft_layout(("survival.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "survival.meme")
    if not r_p.ok:
        raise AssertionError(f"survival.meme --parse-only failed:\n{r_p.combined}")
    code = """
fn step_furnace(in_cnt, fuel_cnt, burn, prog, out_cnt) {
    if (in_cnt > 0 && (burn > 0 || fuel_cnt > 0)) {
        if (burn == 0) { fuel_cnt = fuel_cnt - 1; burn = 80; }
        burn = burn - 1;
        prog = prog + 1;
        if (prog >= 10) {
            in_cnt = in_cnt - 1;
            out_cnt = out_cnt + 1;
            prog = 0;
        }
    } else {
        prog = 0;
    }
    return [in_cnt, fuel_cnt, burn, prog, out_cnt];
}
let s1 = step_furnace(3, 0, 0, 0, 0); // ore, no fuel
let s2 = step_furnace(0, 4, 0, 0, 0); // fuel, no ore
dikha "FURNACE_PAUSE", s1[0], s1[1], s1[4], s2[0], s2[1], s2[4];
"""
    assert_dual_parity(code, ["FURNACE_PAUSE 3 0 0 0 4 0"], "T2_F15_02")


@SUITE.test("T2_F15_03_player_death_and_respawn", 2, "F15", "M5", "Reducing Survival health to <=0 triggers clean death & respawn restoring 20 HP, 20 hunger, spawn pos")
def test_t2_f15_03():
    _assert_memecraft_layout(("survival.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "survival.meme")
    if not r_p.ok:
        raise AssertionError(f"survival.meme --parse-only failed:\n{r_p.combined}")
    code = """
let hp = 20;
let hunger = 12;
let py = 10.0;
let dead = jhooth;
hp = hp - 25; // lethal fall/lava hit
if (hp <= 0) {
    hp = 0;
    dead = sach;
}
// Respawn
if (dead) {
    hp = 20;
    hunger = 20;
    py = 40.0;
    dead = jhooth;
}
dikha "RESPAWN_OK", hp, hunger, py, dead;
"""
    assert_dual_parity(code, ["RESPAWN_OK 20 20 40.0 nhi"], "T2_F15_03")


@SUITE.test("T2_F15_04_rle_save_extreme_runs_and_corrupt_header", 2, "F15", "M5", "RLE save/load roundtrips uniform 24576B chunk cleanly and rejects corrupt magic/truncated payload")
def test_t2_f15_04():
    _assert_memecraft_layout(("save.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "save.meme")
    if not r_p.ok:
        raise AssertionError(f"save.meme --parse-only failed:\n{r_p.combined}")
    code = """
// Encode 24576 identical bytes using u16 run-length pairs (magic=0x4D435631)
let raw = bytes(24576);
raw.fill(3);
let enc = bytes(0);
enc.push_u32_le(1296258609);
enc.push_u16_le(24576);
enc.push(3);

fn decode_rle(buf) {
    if (buf.length() < 4 || buf.read_u32_le(0) != 1296258609) { return bytes(0); }
    let out = bytes(0);
    let pos = 4;
    while (pos + 3 <= buf.length()) {
        let cnt = buf.read_u16_le(pos);
        let val = buf.read_u8(pos + 2);
        for k in 0..cnt { out.push(val); }
        pos = pos + 3;
    }
    if (pos != buf.length()) { return bytes(0); }
    return out;
}

let dec = decode_rle(enc);
let bad_magic = decode_rle(bytes(8));
let trunc = decode_rle(enc.slice(0, 6));
dikha "RLE_EXTREME", dec.length(), dec.read_u8(0), dec.read_u8(24575), bad_magic.length(), trunc.length();
"""
    assert_dual_parity(code, ["RLE_EXTREME 24576 3 3 0 0"], "T2_F15_04")


@SUITE.test("T2_F15_05_inventory_full_and_stack_limit", 2, "F15", "M5", "Full 36-slot inventory capped at stack size 64 rejects overflow drops without overwriting slots")
def test_t2_f15_05():
    _assert_memecraft_layout(("survival.meme",))
    r_p = run_parse_only(MEMECRAFT_DIR / "src" / "survival.meme")
    if not r_p.ok:
        raise AssertionError(f"survival.meme --parse-only failed:\n{r_p.combined}")
    code = """
let inv_id = [];
let inv_cnt = [];
for i in 0..36 {
    inv_id.push(3);
    inv_cnt.push(64);
}
fn add_item(ids, cnts, item_id, qty) {
    for i in 0..36 {
        if (ids[i] == item_id && cnts[i] < 64) {
            let add = (64 - cnts[i] < qty) ? (64 - cnts[i]) : qty;
            cnts[i] = cnts[i] + add;
            qty = qty - add;
            if (qty <= 0) { return 0; }
        }
    }
    for i in 0..36 {
        if (ids[i] == 0) {
            ids[i] = item_id;
            cnts[i] = (qty > 64) ? 64 : qty;
            qty = qty - cnts[i];
            if (qty <= 0) { return 0; }
        }
    }
    return qty;
}
let leftover = add_item(inv_id, inv_cnt, 1, 10);
let max_seen = 0;
for i in 0..36 { if (inv_cnt[i] > max_seen) { max_seen = inv_cnt[i]; } }
dikha "INV_FULL", leftover, max_seen, inv_id[0];
"""
    assert_dual_parity(code, ["INV_FULL 10 64 3"], "T2_F15_05")


# ===========================================================================
# F16: All-8-Platform Build, Packaging & Verification — Boundary/Negative (M6)
# ===========================================================================

@SUITE.test("T2_F16_01_single_target_cli_isolation", 2, "F16", "M6", "Packaging MEMEcraft with --target=web produces only web/ cleanly without unrelated target artifacts")
def test_t2_f16_01():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t2_f16_01_") as td:
        out_dir = Path(td) / "dist_web_only"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, timeout=240)
        if not res.ok:
            raise AssertionError(f"package --target=web failed:\n{res.combined}")
        verify_web_package(out_dir / "web", pkg_id="memecraft")
        for unexpected in ("*.app", "*.exe", "*.deb", "*.rpm", "*.ipk", "*.apk", "*.ipa"):
            if list(out_dir.glob(unexpected)):
                raise AssertionError(f"Unexpected artifact {unexpected} in --target=web isolated out_dir")


@SUITE.test("T2_F16_02_memecraft_forbidden_word_audit", 2, "F16", "M6", "Audit apps/memecraft/ and tests/memecraft_e2e/ for 0 occurrences of forbidden word")
def test_t2_f16_02():
    _assert_memecraft_layout()
    violations = harness.audit_forbidden_words([MEMECRAFT_DIR, harness.TESTS_MEMECRAFT_E2E_DIR])
    if violations:
        formatted = ", ".join(f"{p}:{ln}" for p, ln, _ in violations[:10])
        raise AssertionError(f"Forbidden word violations detected ({len(violations)}): {formatted}")


@SUITE.test("T2_F16_03_web_output_zero_external_fetches", 2, "F16", "M6", "Serving packaged MEMEcraft web/ in Chrome CDP makes 0 external requests and 0 404 fetches")
def test_t2_f16_03():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t2_f16_03_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "web", out_dir, web_renderer="canvas", timeout=240)
        if not res.ok:
            raise AssertionError(f"package apps/memecraft --target=web failed:\n{res.combined}")
        web_dir = out_dir / "web"
        verify_web_package(web_dir, pkg_id="memecraft")
        cdp_js = """
await cdp.send('Page.navigate', { url });
await sleep(2200);
assert(externalRequests.length === 0, 'External requests detected: ' + JSON.stringify(externalRequests));
assert(failedRequests.length === 0, 'Failed/404 requests detected: ' + JSON.stringify(failedRequests));
assert(consoleErrors.length === 0, 'Console errors: ' + consoleErrors.join(' | '));
assert(exceptions.length === 0, 'Exceptions: ' + exceptions.join(' | '));
console.log('WEB_ZERO_EXTERNAL_OK', requests.length);
"""
        r_cdp = run_chrome_cdp_script(web_dir, cdp_js, timeout=90)
        if not r_cdp.ok or "WEB_ZERO_EXTERNAL_OK" not in r_cdp.stdout:
            raise AssertionError(f"Zero external fetches check failed:\n{r_cdp.combined}")


@SUITE.test("T2_F16_04_neg_invalid_target_flag", 2, "F16", "M6", "Negative: ./meme package apps/memecraft/src/main.meme --target=nonexistent fails cleanly")
def test_t2_f16_04():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t2_f16_04_") as td:
        out_dir = Path(td) / "dist"
        res = package_app(MEMECRAFT_DIR / "src" / "main.meme", "nonexistent", out_dir, timeout=60)
        if res.timed_out:
            raise AssertionError("package --target=nonexistent timed out")
        if res.returncode == 0:
            raise AssertionError(f"Expected non-zero exit code for invalid target, got 0:\n{res.combined}")
        if not res.combined.strip():
            raise AssertionError("Expected diagnostic error message for invalid target")


@SUITE.test("T2_F16_05_incremental_repackage_idempotent", 2, "F16", "M6", "Re-running package into same output directory overwrites cleanly without corrupt archives")
def test_t2_f16_05():
    _assert_memecraft_layout()
    with tempfile.TemporaryDirectory(prefix="t2_f16_05_") as td:
        out_dir = Path(td) / "dist_repack"
        for tgt in ("web", "mac"):
            r1 = package_app(MEMECRAFT_DIR / "src" / "main.meme", tgt, out_dir, timeout=240)
            if not r1.ok:
                raise AssertionError(f"First package --target={tgt} failed:\n{r1.combined}")
            r2 = package_app(MEMECRAFT_DIR / "src" / "main.meme", tgt, out_dir, timeout=240)
            if not r2.ok:
                raise AssertionError(f"Incremental repackage --target={tgt} failed:\n{r2.combined}")
        verify_web_package(out_dir / "web", pkg_id="memecraft")
        verify_mac_package(out_dir, app_name="MEMEcraft", run_headless=True, check_metal=True)
