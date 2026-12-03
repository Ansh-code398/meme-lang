#!/usr/bin/env python3
"""
Tier 4 E2E Tests: Real-World Application & Release Gate Scenarios (6 Tests)
===========================================================================
Comprehensive end-to-end scenarios covering the asset baking pipeline,
cold boot (<0.5s), Chrome WebGL2 CDP driving/GPS/combat/missions, macOS Metal
bundle isolation + capture + live GUI, and the full 8-target release gate.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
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
    TESTS_MEMECITY_E2E_DIR,
    TestSuite,
    assert_mac_bundle_has_assets,
    assert_web_dir_has_assets,
    astar_shortest_path,
    audit_forbidden_words,
    combined_memecity_source,
    get_dist_dir,
    get_meme_bin,
    largest_connected_component,
    load_memecity_world,
    make_env,
    nearest_road_node,
    parse_m3d,
    parse_mtex,
    run_cmd,
    run_interp,
    run_mac_live_smoke,
    run_mac_metal_capture,
    run_memecity_web_cdp,
    run_parse_only,
    verify_all_8_targets,
    verify_mac_package,
    verify_web_package,
)

SUITE = TestSuite("tier4_scenarios")


def get_tests():
    return list(SUITE.cases)


@SUITE.test(
    "T4_01_cold_boot_and_asset_pipeline_e2e",
    4,
    "F2,F3,F4,F5,F6,F11",
    "M3",
    "Full asset pipeline (bake_assets.py, MTEX, chunks, 20 vehicles, MCW1) & VM/AOT < 0.5s cold boot",
)
def test_t4_01_cold_boot_and_asset_pipeline_e2e():
    # 1. Baker script & Downloads archive immutability
    baker = MEMECITY_TOOLS_DIR / "bake_assets.py"
    if not baker.is_file():
        raise AssertionError(f"Missing Blender asset baker: {baker}")
    tracked = [
        DOWNLOADS_DIR / "LowPoly_City_01Readyblender.rar",
        DOWNLOADS_DIR / "textures.rar",
    ]
    before = {p: p.stat().st_mtime_ns for p in tracked if p.exists()}
    r_cmp = run_cmd(["python3", "-m", "py_compile", str(baker)], timeout=30)
    if not r_cmp.ok:
        raise AssertionError(f"bake_assets.py py_compile failed:\n{r_cmp.combined}")
    r_hlp = run_cmd(["python3", str(baker), "--help"], timeout=30)
    if not r_hlp.ok:
        raise AssertionError(f"bake_assets.py --help failed:\n{r_hlp.combined}")
    after = {p: p.stat().st_mtime_ns for p in tracked if p.exists()}
    if before != after:
        raise AssertionError("bake_assets.py mutated Downloads archives")

    # 2. Baked asset pack verification (MTEX, MCW1, chunks, 20 vehicles)
    mtex_p = MEMECITY_ASSETS_DIR / "color_1024x1024.mtex"
    if not mtex_p.is_file():
        raise AssertionError(f"Missing {mtex_p}")
    mtex_info = parse_mtex(mtex_p.read_bytes(), label="color_1024x1024.mtex")
    if mtex_info["width"] != 1024 or mtex_info["height"] != 1024 or not mtex_info["nearest"]:
        raise AssertionError(f"Unexpected color_1024x1024.mtex metadata: {mtex_info}")

    world = load_memecity_world()
    chunks_dir = MEMECITY_ASSETS_DIR / "chunks"
    total_tris = 0
    for ch in world["chunks"]:
        cp = chunks_dir / f"chunk_{ch['chunkId']}.m3d"
        if not cp.is_file():
            raise AssertionError(f"Missing chunk file referenced by MCW1: {cp}")
        cinfo = parse_m3d(cp.read_bytes(), label=cp.name, unpack_all=False)
        total_tris += cinfo["triCount"]
    if total_tris <= 1000 or total_tris > 450000:
        raise AssertionError(f"Static city tri budget out of range (1000..450000): {total_tris}")

    vdir = MEMECITY_ASSETS_DIR / "vehicles"
    for vname in EXPECTED_VEHICLE_MODELS:
        vp = vdir / f"veh_{vname}.m3d"
        if not vp.is_file():
            raise AssertionError(f"Missing vehicle mesh: {vp}")
        vinfo = parse_m3d(vp.read_bytes(), label=vp.name, unpack_all=False)
        min_x, min_y, min_z, max_x, max_y, max_z = vinfo["aabb"]
        if abs(0.5 * (min_x + max_x)) > 0.30 or abs(0.5 * (min_z + max_z)) > 0.30 or abs(min_y) > 0.20:
            raise AssertionError(f"Vehicle {vp.name} off-center or bad ground minY: {vinfo['aabb']}")

    comp = largest_connected_component(world["road_nodes"], world["road_edges"])
    if len(world["road_nodes"]) < 20 or len(comp) / len(world["road_nodes"]) < 0.85:
        raise AssertionError("MCW1 road graph missing or fragmented")

    # 3. Repo hygiene, tapri.json & --parse-only
    if audit_forbidden_words([MEMECITY_DIR]):
        raise AssertionError("Forbidden word found in apps/memecity/")
    tapri = json.loads((MEMECITY_DIR / "tapri.json").read_text(encoding="utf-8"))
    if "assets" not in tapri or not tapri["assets"]:
        raise AssertionError("apps/memecity/tapri.json missing 'assets'")
    modules = sorted(MEMECITY_SRC_DIR.glob("*.meme"))
    if len(modules) < 12:
        raise AssertionError(f"Expected >= 12 modules, got {len(modules)}")
    for mod in modules:
        r_p = run_parse_only(mod)
        if not r_p.ok:
            raise AssertionError(f"--parse-only failed on {mod.name}:\n{r_p.combined}")

    # 4. Headless VM & <0.5s AOT cold boot
    main_meme = MEMECITY_SRC_DIR / "main.meme"
    r_vm = run_interp(main_meme, cwd=MEMECITY_DIR, headless=True, timeout=60)
    if not r_vm.ok:
        raise AssertionError(f"MEME City VM headless boot failed:\n{r_vm.combined}")
    with tempfile.TemporaryDirectory(prefix="t4_01_aot_") as td:
        bin_p = Path(td) / "memecity_cold"
        r_cmp = run_cmd([str(get_meme_bin()), "compile", str(main_meme), "-o", str(bin_p)], cwd=MEMECITY_DIR, timeout=180)
        if not r_cmp.ok:
            raise AssertionError(f"MEME City AOT compile failed:\n{r_cmp.combined}")
        t0 = time.perf_counter()
        r_aot = run_cmd([str(bin_p)], cwd=MEMECITY_DIR, env=make_env(headless=True), timeout=30)
        elapsed = time.perf_counter() - t0
        if not r_aot.ok:
            raise AssertionError(f"MEME City AOT cold boot failed:\n{r_aot.combined}")
        if elapsed >= 0.50:
            raise AssertionError(f"Cold boot exceeded 0.5s asset load budget: {elapsed:.3f}s")


@SUITE.test(
    "T4_02_arcade_driving_stunt_and_gps_navigation_cdp",
    4,
    "F1,F7,F8,F12",
    "M4",
    "WebGL2 CDP driving with Nitro (W+Shift), drift (Space), rotX/rotZ, and Full Map click-to-waypoint GPS",
)
def test_t4_02_arcade_driving_stunt_and_gps_navigation_cdp():
    ec.require_web_cdp("T4_02")
    v_txt = (MEMECITY_SRC_DIR / "vehicles.meme").read_text(encoding="utf-8", errors="replace")
    ec.check_vehicle_arcade_specs(v_txt, check_tiers=True, check_nitro=True, check_accel=True)

    src_all = ec.strip_meme_comments(combined_memecity_source())
    if not re.search(r"gfxDrawMesh\s*\((?:[^;\)]*,){8,9}[^;\)]*\)", src_all):
        raise AssertionError("apps/memecity/src/ missing 9/10-arg gfxDrawMesh(rotX, rotZ) calls")
    if "waypoint" not in src_all.lower() or "city_world.bin" not in src_all:
        raise AssertionError("apps/memecity/src/ missing GPS waypoint / city_world.bin integration")

    web_dir = get_dist_dir() / "web"
    verify_web_package(web_dir, pkg_id="memecity")
    assert_web_dir_has_assets(web_dir, "memecity", ["color_1024x1024.mtex", "city_world.bin"])

    js = """
// Enter nearby vehicle, drive with Nitro + Drift, cycle camera, open Full Map, click GPS waypoint
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'e', code: 'KeyE', windowsVirtualKeyCode: 69 });
await sleep(160);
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
assert(!beforeDrive.equals(afterDrive), 'Driving + Nitro + drift produced no visual canvas progression');

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(240);
const onMap = await captureScreenshotPng();
assert(!afterDrive.equals(onMap), 'M key did not open Full Map screen');

await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: Math.round(dims.vw * 0.55), y: Math.round(dims.vh * 0.42), button: 'left', clickCount: 1 });
await sleep(60);
await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: Math.round(dims.vw * 0.55), y: Math.round(dims.vh * 0.42), button: 'left', clickCount: 1 });
await sleep(220);
const pinnedMap = await captureScreenshotPng();
assert(!onMap.equals(pinnedMap), 'Clicking Full Map did not drop GPS waypoint pin');

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'm', code: 'KeyM', windowsVirtualKeyCode: 77 });
await sleep(180);
"""
    run_memecity_web_cdp(js, timeout=90)


@SUITE.test(
    "T4_03_combat_corpse_persistence_ambulance_and_police_chase",
    4,
    "F1,F6,F9,F12",
    "M4",
    "Combat firing, police chase escalation, >=60s/250m (<=32) rotX=1.57 corpse persistence, red decal & Ambulance",
)
def test_t4_03_combat_corpse_persistence_ambulance_and_police_chase():
    ec.require_web_cdp("T4_03")
    world = load_memecity_world()
    hospitals = [lm for lm in world["landmarks"] if lm["kind"] == 3]
    if not hospitals:
        raise AssertionError("MCW1 missing hospital landmark for Ambulance dispatch")

    combat_txt = (MEMECITY_SRC_DIR / "combat.meme").read_text(encoding="utf-8", errors="replace")
    police_txt = (MEMECITY_SRC_DIR / "police.meme").read_text(encoding="utf-8", errors="replace")
    main_txt = (MEMECITY_SRC_DIR / "main.meme").read_text(encoding="utf-8", errors="replace")
    src_all = ec.strip_meme_comments(combined_memecity_source())

    ec.check_corpse_persistence_specs(combat_txt, police_txt, src_all, require_pool_cap=True)
    render_srcs = ec.read_memecity_corpse_render_sources(MEMECITY_SRC_DIR)
    ec.check_fallen_corpse_render_specs(render_srcs)
    ec.check_corpse_blood_decal_specs(render_srcs)
    dispatch_low = ec.strip_meme_comments(police_txt + "\n" + combat_txt + "\n" + main_txt).lower()
    if "ambulance" not in dispatch_low:
        raise AssertionError("Missing KEM / City Ambulance response logic")

    js = """
// Switch weapon, fire burst, sprint, sound horn/siren, toggle pause cleanly
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: '2', code: 'Digit2', windowsVirtualKeyCode: 50 });
await sleep(50);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: '2', code: 'Digit2', windowsVirtualKeyCode: 50 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });
await sleep(220);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 });

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await sleep(300);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87 });
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Shift', code: 'ShiftLeft', windowsVirtualKeyCode: 16 });

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'h', code: 'KeyH', windowsVirtualKeyCode: 72 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'h', code: 'KeyH', windowsVirtualKeyCode: 72 });

await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
await sleep(60);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
await sleep(200);
"""
    run_memecity_web_cdp(js, timeout=90)


@SUITE.test(
    "T4_04_indian_meme_campaign_and_landmark_missions",
    4,
    "F6,F8,F10,F12",
    "M4",
    "6 story & 4 repeatable side missions anchored to reachable MCW1 landmarks + save persistence + CDP mission flow",
)
def test_t4_04_indian_meme_campaign_and_landmark_missions():
    ec.require_web_cdp("T4_04")
    m_txt = ec.strip_meme_comments((MEMECITY_SRC_DIR / "missions.meme").read_text(encoding="utf-8", errors="replace")).lower()
    for story in (
        "utha le re garage",
        "25 din paisa double",
        "jhukega nahi hauler",
        "binod midnight drift",
        "chhoti bacchi rescue",
        "hera pheri vault finale",
    ):
        if story not in m_txt:
            raise AssertionError(f"missions.meme missing story mission {story!r}")
    for side in ("kaali-peeli", "vigilante", "sea link", "dabbawala"):
        if side not in m_txt:
            raise AssertionError(f"missions.meme missing side mission {side!r}")

    save_txt = (MEMECITY_SRC_DIR / "save.meme").read_text(encoding="utf-8", errors="replace").lower()
    if "slot" not in save_txt and "save" not in save_txt:
        raise AssertionError("save.meme missing save-slot persistence")

    world = load_memecity_world()
    nodes, edges, landmarks = world["road_nodes"], world["road_edges"], world["landmarks"]
    comp = largest_connected_component(nodes, edges)
    lm_nodes = []
    for k in (0, 1, 2, 3, 7):
        matches = [lm for lm in landmarks if lm["kind"] == k]
        if matches:
            ni, dist = nearest_road_node(nodes, matches[0]["x"], matches[0]["z"], allowed_set=comp)
            if ni < 0 or dist > 250.0:
                raise AssertionError(f"Landmark kind {k} disconnected from road graph")
            lm_nodes.append(ni)
    if len(lm_nodes) < 3:
        raise AssertionError("Insufficient connected landmark kinds in MCW1")
    for i in range(len(lm_nodes) - 1):
        res = astar_shortest_path(nodes, edges, lm_nodes[i], lm_nodes[i + 1])
        if res is None:
            raise AssertionError("A* failed connecting campaign landmarks")

    js = """
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 't', code: 'KeyT', windowsVirtualKeyCode: 84 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 't', code: 'KeyT', windowsVirtualKeyCode: 84 });
await sleep(250);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'r', code: 'KeyR', windowsVirtualKeyCode: 82 });
await sleep(70);
await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'r', code: 'KeyR', windowsVirtualKeyCode: 82 });
await sleep(180);
"""
    run_memecity_web_cdp(js, timeout=90)


@SUITE.test(
    "T4_05_macos_metal_live_and_bundle_isolation",
    4,
    "F1,F2,F3,F7,F12",
    "M4",
    "macOS MEME City.app Mach-O, codesign, Metal linkage, bundle assets, isolated-CWD <0.5s boot, capture & live GUI",
)
def test_t4_05_macos_metal_live_and_bundle_isolation():
    ec.require_live_mac("T4_05")
    d = get_dist_dir()
    info = verify_mac_package(d, app_name="MEME City", run_headless=False, check_metal=True)
    world = load_memecity_world()
    first_chunk = f"chunks/chunk_{world['chunks'][0]['chunkId']}.m3d" if world["chunks"] else "chunks/chunk_0.m3d"
    assert_mac_bundle_has_assets(
        Path(info["app_bundle"]),
        ["color_1024x1024.mtex", "city_world.bin", first_chunk, "vehicles/veh_car_a.m3d"],
    )
    with tempfile.TemporaryDirectory(prefix="t4_05_iso_") as td:
        r_iso = run_cmd([info["binary"]], cwd=Path(td), env=make_env(headless=True), timeout=30)
        if not r_iso.ok:
            raise AssertionError(f"MEME City.app failed in isolated CWD:\n{r_iso.combined}")
        if r_iso.elapsed >= 0.50:
            raise AssertionError(f"MEME City.app bundle cold boot exceeded 0.5s: {r_iso.elapsed:.3f}s")
    run_mac_metal_capture(info["binary"])
    run_mac_live_smoke(info["binary"], hold_sec=3.0)


@SUITE.test(
    "T4_06_full_8_target_release_and_repo_regression_gate",
    4,
    "F2,F4,F5,F11,F12",
    "M4",
    "Full 8-target dist/memecity verification, invariants (forbidden words, Value=32, Gfx3dVertex=24), and make test",
)
def test_t4_06_full_8_target_release_and_repo_regression_gate():
    world = load_memecity_world()
    first_chunk = f"chunks/chunk_{world['chunks'][0]['chunkId']}.m3d" if world["chunks"] else "chunks/chunk_0.m3d"
    d = get_dist_dir()
    verify_all_8_targets(
        d,
        app_name="MEME City",
        pkg_id="memecity",
        expected_assets=["color_1024x1024.mtex", "city_world.bin", first_chunk, "vehicles/veh_car_a.m3d"],
    )
    for zpath in list(d.glob("*.apk")) + list(d.glob("*.ipa")):
        with zipfile.ZipFile(zpath, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise AssertionError(f"Corrupt archive entry {bad!r} in {zpath}")

    violations = audit_forbidden_words([PROJECT_ROOT / "src", MEMECITY_DIR, TESTS_MEMECITY_E2E_DIR])
    if violations:
        raise AssertionError(f"Forbidden word violations detected: {violations[:5]}")

    val_h = (PROJECT_ROOT / "src" / "interpreter" / "Value.h").read_text(encoding="utf-8", errors="replace")
    if "static_assert(sizeof(Value) == 32" not in val_h:
        raise AssertionError("Missing static_assert(sizeof(Value) == 32) in src/interpreter/Value.h")
    ui_h = (PROJECT_ROOT / "src" / "ui" / "MemeUiTypes.h").read_text(encoding="utf-8", errors="replace")
    if "static_assert(sizeof(Gfx3dVertex) == 24" not in ui_h:
        raise AssertionError("Missing static_assert(sizeof(Gfx3dVertex) == 24) in src/ui/MemeUiTypes.h")

    r_mk = run_cmd(["make", "test"], cwd=PROJECT_ROOT, timeout=180)
    if not r_mk.ok or "ALL TESTS PASSED SUCCESSFULLY" not in r_mk.stdout:
        raise AssertionError(f"make test failed:\n{r_mk.combined}")

    if ec.INCLUDE_REPO_SUITES:
        r_ll = run_cmd(["python3", "tests/lowlevel/test_e2e_runner.py"], cwd=PROJECT_ROOT, timeout=240)
        if not r_ll.ok:
            raise AssertionError(f"tests/lowlevel/test_e2e_runner.py failed:\n{r_ll.combined}")
        r_re = run_cmd(["python3", "tests/e2e/run_e2e_tests.py", "--strict"], cwd=PROJECT_ROOT, timeout=300)
        if not r_re.ok:
            raise AssertionError(f"tests/e2e/run_e2e_tests.py --strict failed:\n{r_re.combined}")
