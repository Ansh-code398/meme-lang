#!/usr/bin/env python3
"""
Opaque-Box E2E Test Harness for MEMElang & MEMEcraft
====================================================
Zero internal coupling to compiler/runtime C++ headers.
All verification operates strictly through:
  - `./meme` CLI (interpreter, `--parse-only`, `compile`, `build`, `package`)
  - Compiled AOT binaries and packaged artifacts across all 8 targets
  - Node.js WebAssembly execution & Headless Chrome CDP WebGL2 automation
  - Android SDK (`adb`/`emulator`/`aapt2`/`apksigner`) & Apple (`xcrun`/`codesign`/`otool`)
"""

from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

# ---------------------------------------------------------------------------
# Constants & Verified Host Tool Paths
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MEME_BIN = PROJECT_ROOT / "meme"
MEMECRAFT_DIR = PROJECT_ROOT / "apps" / "memecraft"
TESTS_MEMECRAFT_E2E_DIR = PROJECT_ROOT / "tests" / "memecraft_e2e"

LLVM_BIN = Path("/opt/homebrew/opt/llvm@22/bin")
ANDROID_SDK = Path.home() / "Library" / "Android" / "sdk"
CHROME_BIN = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
EMSDK_EMSCRIPTEN_DIR = PROJECT_ROOT / "tools" / "emsdk" / "upstream" / "emscripten"

# Dynamically constructed forbidden 4-letter token (never embedded literally)
FORBIDDEN_WORD = chr(98) + chr(104) + chr(97) + chr(105)
FORBIDDEN_PATTERN = re.compile(r"\b" + FORBIDDEN_WORD + r"\b", re.IGNORECASE)

_ACTIVE_MEME_BIN: Optional[Path] = None


def set_meme_bin(path: Path | str) -> None:
    global _ACTIVE_MEME_BIN
    _ACTIVE_MEME_BIN = Path(path).resolve()


def get_meme_bin() -> Path:
    return _ACTIVE_MEME_BIN if _ACTIVE_MEME_BIN is not None else MEME_BIN


def get_llvm_tool(name: str) -> Path:
    candidate = LLVM_BIN / name
    if candidate.is_file():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    raise FileNotFoundError(f"LLVM tool '{name}' not found at {candidate} or on PATH")


def get_android_tool(name: str) -> Optional[Path]:
    for sub in ("platform-tools", "emulator", "cmdline-tools/latest/bin"):
        p = ANDROID_SDK / sub / name
        if p.is_file():
            return p
    found = shutil.which(name)
    return Path(found) if found else None


def get_android_build_tool(name: str) -> Optional[Path]:
    bt_root = ANDROID_SDK / "build-tools"
    if bt_root.is_dir():
        versions = sorted(
            (d for d in bt_root.iterdir() if d.is_dir()),
            key=lambda d: [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-_]", d.name)],
        )
        for d in reversed(versions):
            cand = d / name
            if cand.is_file():
                return cand
    found = shutil.which(name)
    return Path(found) if found else None


def get_node_bin() -> Path:
    env_node = os.environ.get("NODE_BIN")
    if env_node and Path(env_node).is_file():
        return Path(env_node)
    found = shutil.which("node")
    if found:
        return Path(found)
    nvm_versions = Path.home() / ".nvm" / "versions" / "node"
    if nvm_versions.is_dir():
        candidates = sorted(
            (d / "bin" / "node" for d in nvm_versions.iterdir() if (d / "bin" / "node").is_file()),
            key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[^0-9]+", p.parent.parent.name)],
            reverse=True,
        )
        if candidates:
            return candidates[0]
    raise FileNotFoundError("Node.js binary not found on PATH or under ~/.nvm/versions/node")


NODE_BIN: Optional[Path]
try:
    NODE_BIN = get_node_bin()
except FileNotFoundError:
    NODE_BIN = None


def get_chrome_bin() -> Path:
    env_chrome = os.environ.get("CHROME_BIN")
    if env_chrome and Path(env_chrome).is_file():
        return Path(env_chrome)
    if CHROME_BIN.is_file():
        return CHROME_BIN
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise FileNotFoundError(f"Google Chrome binary not found at {CHROME_BIN} or on PATH")


def get_emcc_bin() -> Optional[Path]:
    cand = EMSDK_EMSCRIPTEN_DIR / "emcc"
    if cand.is_file():
        return cand
    found = shutil.which("emcc")
    return Path(found) if found else None


# ---------------------------------------------------------------------------
# Subprocess Execution
# ---------------------------------------------------------------------------

@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str
    elapsed: float
    timed_out: bool = False

    @property
    def combined(self) -> str:
        if self.stdout and self.stderr:
            return f"{self.stdout}\n{self.stderr}"
        return self.stdout or self.stderr

    @property
    def ok(self) -> bool:
        return (not self.timed_out) and self.returncode == 0


def make_env(headless: bool = True, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    env = os.environ.copy()
    if headless:
        env["MEME_HEADLESS"] = "1"
    else:
        env.pop("MEME_HEADLESS", None)
    if extra:
        env.update(extra)
    return env


def run_cmd(
    cmd: Sequence[str | Path],
    cwd: Path | str = PROJECT_ROOT,
    env: Optional[dict[str, str]] = None,
    timeout: int = 60,
    input_text: Optional[str] = None,
) -> CmdResult:
    cmd_strs = [str(c) for c in cmd]
    t0 = time.perf_counter()
    try:
        run_kwargs: dict = {
            "cwd": str(cwd),
            "env": env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "timeout": timeout,
        }
        if input_text is None:
            run_kwargs["stdin"] = subprocess.DEVNULL
        else:
            run_kwargs["input"] = input_text
        proc = subprocess.run(cmd_strs, **run_kwargs)
        elapsed = time.perf_counter() - t0
        return CmdResult(
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            elapsed=elapsed,
            timed_out=False,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.perf_counter() - t0
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return CmdResult(
            returncode=124,
            stdout=out,
            stderr=f"{err}\n[TIMEOUT after {timeout}s for command: {' '.join(cmd_strs)}]".strip(),
            elapsed=elapsed,
            timed_out=True,
        )


# ---------------------------------------------------------------------------
# MEMElang Execution & Dual-Engine Parity Helpers
# ---------------------------------------------------------------------------

def run_interp(
    script_path: Path | str,
    args: Sequence[str] = (),
    cwd: Path | str = PROJECT_ROOT,
    headless: bool = True,
    env: Optional[dict[str, str]] = None,
    timeout: int = 60,
    meme_bin: Optional[Path] = None,
) -> CmdResult:
    binary = meme_bin or get_meme_bin()
    run_env = make_env(headless=headless, extra=env)
    return run_cmd([str(binary), str(script_path), *args], cwd=cwd, env=run_env, timeout=timeout)


def run_eval(
    code_str: str,
    args: Sequence[str] = (),
    cwd: Path | str = PROJECT_ROOT,
    headless: bool = True,
    env: Optional[dict[str, str]] = None,
    timeout: int = 60,
    meme_bin: Optional[Path] = None,
) -> CmdResult:
    binary = meme_bin or get_meme_bin()
    run_env = make_env(headless=headless, extra=env)
    return run_cmd([str(binary), "-e", code_str, *args], cwd=cwd, env=run_env, timeout=timeout)


def run_parse_only(
    script_path: Path | str,
    cwd: Path | str = PROJECT_ROOT,
    timeout: int = 30,
    meme_bin: Optional[Path] = None,
) -> CmdResult:
    binary = meme_bin or get_meme_bin()
    return run_cmd([str(binary), "--parse-only", str(script_path)], cwd=cwd, timeout=timeout)


def run_aot(
    script_path: Path | str,
    args: Sequence[str] = (),
    cwd: Path | str = PROJECT_ROOT,
    headless: bool = True,
    env: Optional[dict[str, str]] = None,
    no_pch: bool = False,
    timeout: int = 180,
    meme_bin: Optional[Path] = None,
) -> CmdResult:
    binary = meme_bin or get_meme_bin()
    run_env = make_env(headless=headless, extra=env)
    with tempfile.TemporaryDirectory(prefix="meme_aot_") as tmp_dir:
        tmp_bin = Path(tmp_dir) / "aot_test_bin"
        compile_cmd = [str(binary), "compile", str(script_path), "-o", str(tmp_bin)]
        if no_pch:
            compile_cmd.append("--no-pch")
        comp = run_cmd(compile_cmd, cwd=cwd, env=run_env, timeout=timeout)
        if not comp.ok or not tmp_bin.is_file():
            return comp
        exec_res = run_cmd([str(tmp_bin), *args], cwd=cwd, env=run_env, timeout=timeout)
        return CmdResult(
            returncode=exec_res.returncode,
            stdout=exec_res.stdout,
            stderr=exec_res.stderr,
            elapsed=comp.elapsed + exec_res.elapsed,
            timed_out=exec_res.timed_out,
        )


def _write_temp_meme_bundle(
    tmp_dir: Path,
    code_str: str,
    extra_files: Optional[dict[str, str]] = None,
    main_name: str = "test_main.meme",
) -> Path:
    main_path = tmp_dir / main_name
    main_path.write_text(code_str, encoding="utf-8")
    if extra_files:
        for rel_path, content in extra_files.items():
            dest = tmp_dir / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
    return main_path


def assert_dual_parity(
    code_str: str,
    expected_lines: Sequence[str] | str,
    test_id: str,
    extra_files: Optional[dict[str, str]] = None,
    headless: bool = True,
    no_pch: bool = False,
    exact_stdout_match: bool = True,
    cwd: Optional[Path] = None,
    interp_timeout: int = 60,
    aot_timeout: int = 120,
    meme_bin: Optional[Path] = None,
) -> tuple[CmdResult, CmdResult]:
    """
    Execute `code_str` in both Interpreter and AOT (`compile` + run) and assert:
      1. Both exit 0 without timeout.
      2. All expected lines/substrings appear in both stdouts.
      3. When `exact_stdout_match` is True, normalized stdout matches identically.
    """
    expected_list = [expected_lines] if isinstance(expected_lines, str) else list(expected_lines)
    with tempfile.TemporaryDirectory(prefix=f"{test_id}_") as td:
        tmp_path = Path(td)
        if cwd is None:
            interp_dir = tmp_path / "interp"
            aot_dir = tmp_path / "aot"
            interp_dir.mkdir(parents=True, exist_ok=True)
            aot_dir.mkdir(parents=True, exist_ok=True)
            interp_main = _write_temp_meme_bundle(interp_dir, code_str, extra_files=extra_files)
            aot_main = _write_temp_meme_bundle(aot_dir, code_str, extra_files=extra_files)
            interp_cwd = interp_dir
            aot_cwd = aot_dir
        else:
            main_path = _write_temp_meme_bundle(tmp_path, code_str, extra_files=extra_files)
            interp_main = main_path
            aot_main = main_path
            interp_cwd = cwd
            aot_cwd = cwd

        res_interp = run_interp(
            interp_main, cwd=interp_cwd, headless=headless, timeout=interp_timeout, meme_bin=meme_bin
        )
        res_aot = run_aot(
            aot_main, cwd=aot_cwd, headless=headless, no_pch=no_pch, timeout=aot_timeout, meme_bin=meme_bin
        )

        if not res_interp.ok:
            raise AssertionError(
                f"[{test_id}] Interpreter failed (rc={res_interp.returncode}, timeout={res_interp.timed_out}):\n"
                f"STDOUT:\n{res_interp.stdout}\nSTDERR:\n{res_interp.stderr}"
            )
        if not res_aot.ok:
            raise AssertionError(
                f"[{test_id}] AOT failed (rc={res_aot.returncode}, timeout={res_aot.timed_out}):\n"
                f"STDOUT:\n{res_aot.stdout}\nSTDERR:\n{res_aot.stderr}"
            )

        for label, res in (("Interpreter", res_interp), ("AOT", res_aot)):
            for exp in expected_list:
                if exp not in res.stdout:
                    raise AssertionError(
                        f"[{test_id}] {label} missing expected output {exp!r}.\n"
                        f"Actual STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
                    )

        if exact_stdout_match:
            norm_i = "\n".join(line.rstrip() for line in res_interp.stdout.replace("\r\n", "\n").splitlines()).strip()
            norm_a = "\n".join(line.rstrip() for line in res_aot.stdout.replace("\r\n", "\n").splitlines()).strip()
            if norm_i != norm_a:
                raise AssertionError(
                    f"[{test_id}] Interpreter vs AOT stdout parity mismatch!\n"
                    f"--- Interpreter ---\n{norm_i}\n--- AOT ---\n{norm_a}"
                )

        return res_interp, res_aot


def run_negative_meme(
    code_str: str,
    expected_err_substr: str,
    test_id: str,
    engine: str = "both",
    headless: bool = True,
    extra_files: Optional[dict[str, str]] = None,
    cwd: Optional[Path] = None,
    timeout: int = 60,
    meme_bin: Optional[Path] = None,
) -> dict[str, CmdResult]:
    """
    Execute invalid/negative `.meme` code and assert clean non-zero failure
    plus expected diagnostic substring.
    `engine`: "interp" | "aot" | "parse" | "both"
    """
    valid_engines = {"interp", "aot", "parse", "both"}
    if engine not in valid_engines:
        raise ValueError(f"Invalid engine {engine!r}; expected one of {sorted(valid_engines)}")

    engines = ["interp", "aot"] if engine == "both" else [engine]
    results: dict[str, CmdResult] = {}

    with tempfile.TemporaryDirectory(prefix=f"{test_id}_neg_") as td:
        tmp_path = Path(td)
        main_path = _write_temp_meme_bundle(tmp_path, code_str, extra_files=extra_files, main_name="neg_test.meme")
        run_cwd = cwd if cwd is not None else (tmp_path if extra_files else PROJECT_ROOT)

        for eng in engines:
            if eng == "interp":
                res = run_interp(main_path, cwd=run_cwd, headless=headless, timeout=timeout, meme_bin=meme_bin)
            elif eng == "aot":
                res = run_aot(main_path, cwd=run_cwd, headless=headless, timeout=max(timeout, 120), meme_bin=meme_bin)
            else:
                res = run_parse_only(main_path, cwd=run_cwd, timeout=timeout, meme_bin=meme_bin)

            results[eng] = res
            if res.timed_out:
                raise AssertionError(f"[{test_id}] ({eng}) timed out instead of failing cleanly: {res.stderr}")
            if res.returncode == 0:
                raise AssertionError(
                    f"[{test_id}] ({eng}) expected non-zero exit code, got 0.\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
                )
            if expected_err_substr:
                if expected_err_substr.lower() not in res.combined.lower():
                    raise AssertionError(
                        f"[{test_id}] ({eng}) error output did not contain {expected_err_substr!r}.\n"
                        f"Actual output:\n{res.combined}"
                    )

    return results


# ---------------------------------------------------------------------------
# Packaging & Binary / Archive Structural Verifiers
# ---------------------------------------------------------------------------

def package_app(
    entry_path: Path | str,
    target: str,
    out_dir: Path | str,
    web_renderer: Optional[str] = None,
    extra_args: Sequence[str] = (),
    cwd: Path | str = PROJECT_ROOT,
    timeout: int = 240,
    meme_bin: Optional[Path] = None,
) -> CmdResult:
    binary = meme_bin or get_meme_bin()
    cmd = [
        str(binary),
        "package",
        str(entry_path),
        f"--target={target}",
        "-o",
        str(out_dir),
    ]
    if web_renderer is not None:
        cmd.append(f"--web-renderer={web_renderer}")
    cmd.extend(str(a) for a in extra_args)
    return run_cmd(cmd, cwd=cwd, timeout=timeout)


def check_elf_arch(data: bytes, expected_e_machine: int, label: str) -> None:
    if len(data) < 20 or data[:4] != b"\x7fELF":
        raise AssertionError(f"[{label}] Missing ELF magic header")
    e_class = data[4]
    e_machine = struct.unpack("<H", data[18:20])[0]
    if e_class != 2:
        raise AssertionError(f"[{label}] Expected 64-bit ELF (EI_CLASS=2), got {e_class}")
    if e_machine != expected_e_machine:
        raise AssertionError(
            f"[{label}] Expected ELF e_machine={hex(expected_e_machine)}, got {hex(e_machine)}"
        )


def parse_ar_members(ar_bytes: bytes) -> dict[str, bytes]:
    if ar_bytes[:8] != b"!<arch>\n":
        raise AssertionError(f"Invalid ar magic header: {ar_bytes[:16]!r}")
    pos = 8
    members: dict[str, bytes] = {}
    while pos + 60 <= len(ar_bytes):
        hdr = ar_bytes[pos : pos + 60]
        name = hdr[:16].decode("ascii", errors="ignore").strip().rstrip("/")
        size_str = hdr[48:58].decode("ascii", errors="ignore").strip()
        if not size_str.isdigit():
            raise AssertionError(f"Malformed ar header size {size_str!r} for member {name!r}")
        size = int(size_str)
        pos += 60
        members[name] = ar_bytes[pos : pos + size]
        pos += size
        if pos % 2 == 1:
            pos += 1
    return members


def parse_cpio_newc(cpio_bytes: bytes) -> dict[str, tuple[int, bytes]]:
    """Pure-Python SVR4 newc (`070701`) / CRC (`070702`) cpio archive parser."""
    pos = 0
    entries: dict[str, tuple[int, bytes]] = {}
    n = len(cpio_bytes)
    while pos + 110 <= n:
        magic = cpio_bytes[pos : pos + 6]
        if magic not in (b"070701", b"070702"):
            raise AssertionError(f"Invalid cpio magic at offset {pos}: {magic!r}")
        hdr = cpio_bytes[pos : pos + 110].decode("ascii")
        mode = int(hdr[14:22], 16)
        filesize = int(hdr[54:62], 16)
        namesize = int(hdr[94:102], 16)
        pos += 110
        if pos + namesize > n:
            raise AssertionError("Truncated cpio entry name")
        name = cpio_bytes[pos : pos + namesize].rstrip(b"\x00").decode("utf-8", errors="replace")
        pos += namesize
        pos = (pos + 3) & ~3
        if pos + filesize > n:
            raise AssertionError(f"Truncated cpio payload for {name}")
        data = cpio_bytes[pos : pos + filesize]
        pos += filesize
        pos = (pos + 3) & ~3
        if name == "TRAILER!!!":
            break
        entries[name] = (mode, data)
    return entries


def _find_artifact(directory: Path, preferred: str, pattern: str) -> Path:
    exact = directory / preferred
    if exact.exists():
        return exact
    matches = sorted(directory.glob(pattern))
    if matches:
        return matches[0]
    raise AssertionError(f"Artifact {preferred!r} (or {pattern!r}) not found in {directory}")


def _verify_linux_elf_bytes(elf_bytes: bytes, label: str, require_dynamic: bool = True) -> dict:
    check_elf_arch(elf_bytes, 0x3E, label)
    with tempfile.TemporaryDirectory(prefix="elf_inspect_") as td:
        elf_path = Path(td) / "bin_elf"
        elf_path.write_bytes(elf_bytes)
        r_file = run_cmd(["file", str(elf_path)])
        if not r_file.ok:
            raise AssertionError(f"[{label}] `file` failed: {r_file.stderr}")
        if "ELF 64-bit" not in r_file.stdout or "x86-64" not in r_file.stdout:
            raise AssertionError(f"[{label}] Unexpected `file` output: {r_file.stdout}")
        if require_dynamic:
            if "statically linked" in r_file.stdout:
                raise AssertionError(f"[{label}] Regression: ELF is statically linked! {r_file.stdout}")
            if "dynamically linked" not in r_file.stdout:
                raise AssertionError(f"[{label}] Expected dynamically linked ELF, got: {r_file.stdout}")

        readelf = get_llvm_tool("llvm-readelf")
        r_ph = run_cmd([str(readelf), "-l", str(elf_path)])
        if not r_ph.ok:
            raise AssertionError(f"[{label}] llvm-readelf -l failed: {r_ph.stderr}")
        if require_dynamic and "/lib64/ld-linux-x86-64.so.2" not in r_ph.stdout:
            raise AssertionError(
                f"[{label}] Missing PT_INTERP /lib64/ld-linux-x86-64.so.2 in llvm-readelf -l:\n{r_ph.stdout}"
            )
        r_dyn = run_cmd([str(readelf), "-d", str(elf_path)])
        if not r_dyn.ok:
            raise AssertionError(f"[{label}] llvm-readelf -d failed: {r_dyn.stderr}")
        return {
            "file": r_file.stdout.strip(),
            "program_headers": r_ph.stdout,
            "dynamic": r_dyn.stdout,
            "size": len(elf_bytes),
        }


def verify_mac_package(
    pkg_dir: Path,
    app_name: str = "MEMEcraft",
    run_headless: bool = True,
    check_metal: bool = True,
) -> dict:
    app_bundle = _find_artifact(pkg_dir, f"{app_name}.app", "*.app")
    bin_name = app_bundle.stem
    mac_bin = app_bundle / "Contents" / "MacOS" / bin_name
    if not mac_bin.is_file():
        raise AssertionError(f"[mac] Missing Mach-O executable at {mac_bin}")

    r_file = run_cmd(["file", str(mac_bin)])
    if not r_file.ok or "Mach-O" not in r_file.stdout or "executable" not in r_file.stdout:
        raise AssertionError(f"[mac] Invalid Mach-O `file` output: {r_file.combined}")

    r_cs = run_cmd(["codesign", "--verify", "--strict", str(app_bundle)])
    if not r_cs.ok:
        raise AssertionError(f"[mac] codesign --verify --strict failed: {r_cs.combined}")

    r_otool = run_cmd(["otool", "-L", str(mac_bin)])
    if not r_otool.ok:
        raise AssertionError(f"[mac] otool -L failed: {r_otool.combined}")
    if check_metal:
        for fw in ("Metal.framework", "QuartzCore.framework", "Cocoa.framework"):
            if fw not in r_otool.stdout:
                raise AssertionError(f"[mac] Expected {fw} in otool -L output:\n{r_otool.stdout}")

    icns = app_bundle / "Contents" / "Resources" / "AppIcon.icns"
    if not icns.is_file() or icns.read_bytes()[:4] != b"icns":
        raise AssertionError(f"[mac] Missing or invalid AppIcon.icns at {icns}")

    plist_path = app_bundle / "Contents" / "Info.plist"
    if not plist_path.is_file():
        raise AssertionError(f"[mac] Missing Info.plist at {plist_path}")
    plist_txt = plist_path.read_text(encoding="utf-8", errors="replace")

    headless_res = None
    if run_headless:
        headless_res = run_cmd([str(mac_bin)], env=make_env(headless=True), timeout=30)
        if not headless_res.ok:
            raise AssertionError(f"[mac] Headless execution failed: {headless_res.combined}")

    return {
        "app_bundle": str(app_bundle),
        "binary": str(mac_bin),
        "file": r_file.stdout.strip(),
        "otool": r_otool.stdout,
        "plist": plist_txt,
        "headless_returncode": headless_res.returncode if headless_res else None,
    }


def verify_win_package(
    pkg_dir: Path,
    pkg_id: str = "memecraft",
    require_rsrc: bool = True,
    require_winmm: bool = True,
) -> dict:
    exe_path = _find_artifact(pkg_dir, f"{pkg_id}.exe", "*.exe")
    exe_bytes = exe_path.read_bytes()
    if len(exe_bytes) < 64 or exe_bytes[:2] != b"MZ":
        raise AssertionError(f"[win] Missing MZ header in {exe_path}")
    pe_off = struct.unpack("<I", exe_bytes[0x3C:0x40])[0]
    if pe_off + 4 > len(exe_bytes) or exe_bytes[pe_off : pe_off + 4] != b"PE\x00\x00":
        raise AssertionError(f"[win] Missing PE\\0\\0 signature at offset {pe_off} in {exe_path}")

    r_file = run_cmd(["file", str(exe_path)])
    if not r_file.ok or "PE32+" not in r_file.stdout or "x86-64" not in r_file.stdout:
        raise AssertionError(f"[win] Unexpected `file` output for {exe_path}: {r_file.combined}")

    ico_path = _find_artifact(pkg_dir, f"{pkg_id}.ico", "*.ico")
    ico_bytes = ico_path.read_bytes()
    if ico_bytes[:4] != b"\x00\x00\x01\x00":
        raise AssertionError(f"[win] Invalid ICO header in {ico_path}: {ico_bytes[:8]!r}")

    objdump = get_llvm_tool("llvm-objdump")
    r_sec = run_cmd([str(objdump), "-h", str(exe_path)])
    if not r_sec.ok:
        raise AssertionError(f"[win] llvm-objdump -h failed: {r_sec.combined}")
    if require_rsrc and ".rsrc" not in r_sec.stdout:
        raise AssertionError(f"[win] Missing .rsrc section in {exe_path} (llvm-rc embed check):\n{r_sec.stdout}")

    r_pe = run_cmd([str(objdump), "-p", str(exe_path)])
    if not r_pe.ok:
        raise AssertionError(f"[win] llvm-objdump -p failed: {r_pe.combined}")
    if require_winmm and "WINMM.dll" not in r_pe.stdout and "winmm.dll" not in r_pe.stdout.lower():
        raise AssertionError(f"[win] Missing WINMM.dll import in {exe_path}:\n{r_pe.stdout}")

    return {
        "exe": str(exe_path),
        "ico": str(ico_path),
        "file": r_file.stdout.strip(),
        "sections": r_sec.stdout,
        "pe_headers": r_pe.stdout,
        "size": len(exe_bytes),
    }


def verify_deb_package(
    pkg_dir: Path,
    pkg_id: str = "memecraft",
    require_dynamic: bool = True,
) -> dict:
    deb_path = _find_artifact(pkg_dir, f"{pkg_id}_1.0.0_amd64.deb", "*.deb")
    members = parse_ar_members(deb_path.read_bytes())
    for req in ("debian-binary", "control.tar.gz", "data.tar.gz"):
        if req not in members:
            raise AssertionError(f"[deb] Missing ar member {req!r} in {deb_path}")
    if members["debian-binary"].strip() != b"2.0":
        raise AssertionError(f"[deb] Expected debian-binary == 2.0, got {members['debian-binary']!r}")

    control_txt = ""
    with tarfile.open(fileobj=io.BytesIO(members["control.tar.gz"]), mode="r:gz") as ctf:
        ctrl_mem = next((n for n in ctf.getnames() if n.endswith("/control") or n == "control"), None)
        if not ctrl_mem:
            raise AssertionError(f"[deb] Missing control file in control.tar.gz: {ctf.getnames()}")
        control_txt = ctf.extractfile(ctrl_mem).read().decode("utf-8", errors="replace")

    with tarfile.open(fileobj=io.BytesIO(members["data.tar.gz"]), mode="r:gz") as tf:
        names = tf.getnames()
        elf_mem = next((n for n in names if f"/usr/local/bin/{pkg_id}" in n or n == f"usr/local/bin/{pkg_id}"), None)
        if not elf_mem:
            raise AssertionError(f"[deb] Missing /usr/local/bin/{pkg_id} in data.tar.gz: {names}")
        elf_info = _verify_linux_elf_bytes(tf.extractfile(elf_mem).read(), "deb", require_dynamic=require_dynamic)

        png_mem = next((n for n in names if n.endswith(f"/{pkg_id}.png")), None)
        if not png_mem or tf.extractfile(png_mem).read()[:4] != b"\x89PNG":
            raise AssertionError(f"[deb] Missing/invalid PNG icon in data.tar.gz: {names}")

        cap_mem = next((n for n in names if n.endswith(f"/usr/share/{pkg_id}/capabilities.json")), None)
        if not cap_mem:
            raise AssertionError(f"[deb] Missing capabilities.json in data.tar.gz: {names}")

        desktop_mem = next((n for n in names if n.endswith(".desktop")), None)
        if not desktop_mem:
            raise AssertionError(f"[deb] Missing .desktop entry in data.tar.gz: {names}")

    return {"deb": str(deb_path), "control": control_txt, "elf": elf_info}


def verify_rpm_package(
    pkg_dir: Path,
    pkg_id: str = "memecraft",
    require_dynamic: bool = True,
) -> dict:
    rpm_path = _find_artifact(pkg_dir, f"{pkg_id}-1.0.0-1.x86_64.rpm", "*.rpm")
    rpm_bytes = rpm_path.read_bytes()
    if rpm_bytes[:4] != b"\xed\xab\xee\xdb":
        raise AssertionError(f"[rpm] Invalid RPM lead magic in {rpm_path}: {rpm_bytes[:8]!r}")
    gz_idx = rpm_bytes.find(b"\x1f\x8b\x08")
    if gz_idx < 0:
        raise AssertionError(f"[rpm] Missing gzip cpio payload in {rpm_path}")
    cpio_raw = gzip.decompress(rpm_bytes[gz_idx:])
    entries = parse_cpio_newc(cpio_raw)

    elf_key = next((k for k in entries if k.endswith(f"usr/local/bin/{pkg_id}")), None)
    if not elf_key:
        raise AssertionError(f"[rpm] Missing usr/local/bin/{pkg_id} in cpio entries: {list(entries.keys())}")
    elf_info = _verify_linux_elf_bytes(entries[elf_key][1], "rpm", require_dynamic=require_dynamic)

    if not any(k.endswith(f"{pkg_id}.png") and entries[k][1][:4] == b"\x89PNG" for k in entries):
        raise AssertionError(f"[rpm] Missing valid PNG icon in cpio entries: {list(entries.keys())}")
    if not any(k.endswith(".desktop") for k in entries):
        raise AssertionError(f"[rpm] Missing .desktop in cpio entries: {list(entries.keys())}")
    if not any(k.endswith(f"usr/share/{pkg_id}/capabilities.json") for k in entries):
        raise AssertionError(f"[rpm] Missing capabilities.json in cpio entries: {list(entries.keys())}")

    return {"rpm": str(rpm_path), "entries": list(entries.keys()), "elf": elf_info}


def verify_ipk_package(
    pkg_dir: Path,
    pkg_id: str = "memecraft",
    require_dynamic: bool = True,
) -> dict:
    ipk_path = _find_artifact(pkg_dir, f"{pkg_id}_1.0.0_x86_64.ipk", "*.ipk")
    with tarfile.open(ipk_path, mode="r:gz") as ipk_tf:
        names = ipk_tf.getnames()
        if "./debian-binary" not in names or "./data.tar.gz" not in names:
            raise AssertionError(f"[ipk] Missing expected members in {ipk_path}: {names}")
        dbin = ipk_tf.extractfile("./debian-binary").read()
        if dbin.strip() != b"2.0":
            raise AssertionError(f"[ipk] Expected debian-binary == 2.0, got {dbin!r}")
        data_gz = ipk_tf.extractfile("./data.tar.gz").read()
        with tarfile.open(fileobj=io.BytesIO(data_gz), mode="r:gz") as dtf:
            dnames = dtf.getnames()
            elf_mem = next((n for n in dnames if n.endswith(f"/usr/bin/{pkg_id}")), None)
            if not elf_mem:
                raise AssertionError(f"[ipk] Missing /usr/bin/{pkg_id} in data.tar.gz: {dnames}")
            ti = dtf.getmember(elf_mem)
            if (ti.mode & 0o111) == 0:
                raise AssertionError(f"[ipk] ELF binary {elf_mem} is not executable (mode={oct(ti.mode)})")
            elf_info = _verify_linux_elf_bytes(dtf.extractfile(elf_mem).read(), "ipk", require_dynamic=require_dynamic)
            if not any(n.endswith(f"/usr/share/{pkg_id}/capabilities.json") for n in dnames):
                raise AssertionError(f"[ipk] Missing capabilities.json in data.tar.gz: {dnames}")
    return {"ipk": str(ipk_path), "elf": elf_info}


def verify_apk_package(
    pkg_dir: Path,
    pkg_id: str = "memecraft",
    require_opensles: bool = True,
) -> dict:
    apk_path = _find_artifact(pkg_dir, f"{pkg_id}.apk", "*.apk")
    needed_libs: dict[str, str] = {}
    with zipfile.ZipFile(apk_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise AssertionError(f"[apk] Corrupt zip entry {bad!r} in {apk_path}")
        znames = zf.namelist()
        for abi, mach in (("arm64-v8a", 0xB7), ("x86_64", 0x3E)):
            so_rel = f"lib/{abi}/libmemeapp.so"
            if so_rel not in znames:
                raise AssertionError(f"[apk] Missing {so_rel} in {apk_path}: {znames}")
            so_bytes = zf.read(so_rel)
            check_elf_arch(so_bytes, mach, f"apk_{abi}")

            readelf = get_llvm_tool("llvm-readelf")
            with tempfile.TemporaryDirectory(prefix="apk_so_") as td:
                so_path = Path(td) / "libmemeapp.so"
                so_path.write_bytes(so_bytes)
                r_dyn = run_cmd([str(readelf), "-d", str(so_path)])
                if not r_dyn.ok:
                    raise AssertionError(f"[apk] llvm-readelf -d failed for {so_rel}: {r_dyn.combined}")
                needed_libs[abi] = r_dyn.stdout
                for req_lib in ("libEGL.so", "libGLESv2.so"):
                    if req_lib not in r_dyn.stdout:
                        raise AssertionError(f"[apk] Missing {req_lib} in {so_rel}:\n{r_dyn.stdout}")
                if require_opensles and "libOpenSLES.so" not in r_dyn.stdout:
                    raise AssertionError(f"[apk] Missing libOpenSLES.so in {so_rel}:\n{r_dyn.stdout}")

        if not any("ic_launcher" in zn and zn.endswith(".png") for zn in znames):
            raise AssertionError(f"[apk] Missing ic_launcher PNGs in {apk_path}")

    aapt2 = get_android_build_tool("aapt2")
    if not aapt2:
        raise AssertionError("[apk] aapt2 tool not found in Android SDK build-tools or PATH; cannot verify APK manifest/permissions")
    r_badg = run_cmd([str(aapt2), "dump", "badging", str(apk_path)])
    if not r_badg.ok or "native-code:" not in r_badg.stdout:
        raise AssertionError(f"[apk] aapt2 dump badging failed: {r_badg.combined}")
    badging_out = r_badg.stdout
    r_perm = run_cmd([str(aapt2), "dump", "permissions", str(apk_path)])
    if not r_perm.ok:
        raise AssertionError(f"[apk] aapt2 dump permissions failed: {r_perm.combined}")
    perms_out = r_perm.stdout

    apksigner = get_android_build_tool("apksigner")
    if apksigner:
        r_sig = run_cmd([str(apksigner), "verify", str(apk_path)])
        if not r_sig.ok:
            raise AssertionError(f"[apk] apksigner verify failed: {r_sig.combined}")

    return {
        "apk": str(apk_path),
        "badging": badging_out,
        "permissions": perms_out,
        "permissions_checked": True,
        "needed_libs": needed_libs,
    }


def verify_ipa_package(pkg_dir: Path, app_name: str = "MEMEcraft") -> dict:
    ipa_path = _find_artifact(pkg_dir, f"{app_name}.ipa", "*.ipa")
    with zipfile.ZipFile(ipa_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise AssertionError(f"[ipa] Corrupt zip entry {bad!r} in {ipa_path}")
        znames = zf.namelist()
        app_entry = next((n for n in znames if n.startswith("Payload/") and n.endswith(".app/Info.plist")), None)
        if not app_entry:
            raise AssertionError(f"[ipa] Missing Payload/*.app/Info.plist in {ipa_path}: {znames}")
        app_folder = app_entry[: -len("Info.plist")]
        bundle_stem = Path(app_folder.rstrip("/")).stem
        app_bin_rel = f"{app_folder}{bundle_stem}"
        icon_rel = f"{app_folder}AppIcon60x60@2x.png"
        for req in (app_bin_rel, app_entry, icon_rel):
            if req not in znames:
                raise AssertionError(f"[ipa] Missing {req!r} in {ipa_path}: {znames}")
        plist_txt = zf.read(app_entry).decode("utf-8", errors="replace")
        macho = zf.read(app_bin_rel)
        if macho[:4] not in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe"):
            raise AssertionError(f"[ipa] Invalid Mach-O magic in {app_bin_rel}: {macho[:4]!r}")

    sim_app = _find_artifact(pkg_dir, f"{app_name}-Simulator.app", "*-Simulator.app")
    sim_bin = sim_app / sim_app.stem.replace("-Simulator", "")
    if not sim_bin.is_file():
        # Fallback if binary matches full stem
        cand = next((p for p in sim_app.iterdir() if p.is_file() and os.access(p, os.X_OK)), None)
        if cand is None:
            raise AssertionError(f"[ipa] Missing Simulator executable inside {sim_app}")
        sim_bin = cand
    r_sim = run_cmd(["file", str(sim_bin)])
    if not r_sim.ok or "Mach-O" not in r_sim.stdout:
        raise AssertionError(f"[ipa] Invalid Simulator Mach-O binary {sim_bin}: {r_sim.combined}")

    return {
        "ipa": str(ipa_path),
        "sim_app": str(sim_app),
        "sim_bin": str(sim_bin),
        "plist": plist_txt,
        "sim_file": r_sim.stdout.strip(),
    }


def verify_web_package(web_dir: Path, pkg_id: str = "memecraft") -> dict:
    if not web_dir.is_dir():
        raise AssertionError(f"[web] Missing web output directory: {web_dir}")

    html_path = web_dir / "index.html"
    js_path = _find_artifact(web_dir, f"{pkg_id}.js", "*.js")
    wasm_path = _find_artifact(web_dir, f"{pkg_id}.wasm", "*.wasm")

    required_files = [
        html_path,
        js_path,
        wasm_path,
        web_dir / "favicon.ico",
        web_dir / "icon-192.png",
        web_dir / "icon-512.png",
        web_dir / "manifest.webmanifest",
        web_dir / "vercel.json",
        web_dir / "_redirects",
        web_dir / "404.html",
    ]
    for p in required_files:
        if not p.is_file():
            raise AssertionError(f"[web] Missing required web artifact: {p}")

    html_txt = html_path.read_text(encoding="utf-8", errors="replace")
    if '<canvas id="meme-canvas"' not in html_txt:
        raise AssertionError("[web] Missing <canvas id='meme-canvas'> in index.html")
    if "<button" in html_txt.lower() or "<input" in html_txt.lower():
        raise AssertionError("[web] Zero-DOM violation: found <button> or <input> in index.html")

    wasm_bytes = wasm_path.read_bytes()
    if wasm_bytes[:4] != b"\x00asm":
        raise AssertionError(f"[web] Invalid WASM magic in {wasm_path}: {wasm_bytes[:8]!r}")

    vercel_cfg = json.loads((web_dir / "vercel.json").read_text(encoding="utf-8"))
    if not vercel_cfg.get("rewrites"):
        raise AssertionError("[web] Invalid vercel.json: missing rewrites")

    manifest = json.loads((web_dir / "manifest.webmanifest").read_text(encoding="utf-8"))
    if not manifest.get("icons"):
        raise AssertionError("[web] Invalid manifest.webmanifest: missing icons")

    return {
        "web_dir": str(web_dir),
        "html": str(html_path),
        "js": str(js_path),
        "wasm": str(wasm_path),
        "wasm_size": len(wasm_bytes),
    }


# ---------------------------------------------------------------------------
# Node.js WASM & Headless Google Chrome CDP Drivers
# ---------------------------------------------------------------------------

def run_node_wasm_script(
    js_body: str,
    args: Sequence[str] = (),
    cwd: Path | str = PROJECT_ROOT,
    timeout: int = 60,
    esm: bool = False,
) -> CmdResult:
    node = get_node_bin()
    ext = ".mjs" if esm else ".cjs"
    with tempfile.TemporaryDirectory(prefix="meme_node_") as td:
        script_path = Path(td) / f"driver{ext}"
        script_path.write_text(js_body, encoding="utf-8")
        return run_cmd([str(node), str(script_path), *args], cwd=cwd, timeout=timeout)


def run_chrome_cdp_script(
    web_dir: Path | str,
    js_driver_body: str,
    timeout: int = 60,
    window_size: str = "1280,820",
) -> CmdResult:
    """
    Starts a local HTTP server for `web_dir` on 127.0.0.1:0, launches headless
    Google Chrome with SwiftShader WebGL2 + remote debugging port, connects via
    Node.js native WebSocket CDP client, executes `js_driver_body`, and tears
    down Chrome + server cleanly in `finally`.

    Inside `js_driver_body` (async context), the following bindings are available:
      - `cdp`: CdpClient (`await cdp.send(method, params)`, `cdp.events`)
      - `url`: `http://127.0.0.1:<port>/`
      - `port`: HTTP server port number
      - `consoleErrors`: array of console/log error strings
      - `exceptions`: array of Runtime.exceptionThrown descriptions
      - `requests`: array of requested HTTP paths on local server
      - `failedRequests`: array of `{url, status}` for 4xx/5xx or network failures
      - `externalRequests`: array of non-127.0.0.1/localhost URLs requested
      - `sleep(ms)`: Promise delay
      - `assert(cond, msg)`: throws Error if `!cond`
      - `evalJs(expr)`: evaluates `expr` in page via `Runtime.evaluate` (`awaitPromise: true, returnByValue: true`)
      - `captureScreenshotPng()`: returns Node `Buffer` of PNG screenshot
      - `getCanvasPixelStats()`: reads WebGL/2D canvas sample pixels & variance via page evaluation
    """
    node = get_node_bin()
    chrome = get_chrome_bin()
    web_path = Path(web_dir).resolve()
    if not web_path.is_dir():
        raise FileNotFoundError(f"web_dir does not exist: {web_path}")

    with tempfile.TemporaryDirectory(prefix="meme_cdp_", ignore_cleanup_errors=True) as td:
        tmp_path = Path(td)
        user_data_dir = tmp_path / "chrome_profile"
        user_data_dir.mkdir(parents=True, exist_ok=True)
        driver_path = tmp_path / "cdp_driver.mjs"

        driver_code = f"""
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {{ spawn }} from 'node:child_process';

const WEB_DIR = {json.dumps(str(web_path))};
const CHROME_BIN = {json.dumps(str(chrome))};
const USER_DATA_DIR = {json.dumps(str(user_data_dir))};
const WINDOW_SIZE = {json.dumps(window_size)};

const MIME = {{
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.wasm': 'application/wasm',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.svg': 'image/svg+xml',
  '.txt': 'text/plain; charset=utf-8',
}};

const requests = [];
const failedRequests = [];
const externalRequests = [];
const consoleErrors = [];
const exceptions = [];

function assert(cond, msg) {{
  if (!cond) throw new Error('Assertion failed: ' + (msg || 'condition was false'));
}}

function sleep(ms) {{
  return new Promise((r) => setTimeout(r, ms));
}}

function startStaticServer() {{
  return new Promise((resolve) => {{
    const server = http.createServer((req, res) => {{
      const reqPath = decodeURIComponent((req.url || '/').split('?')[0]);
      requests.push(reqPath);
      const rel = reqPath === '/' ? 'index.html' : reqPath.replace(/^\\/+/, '');
      const filePath = path.resolve(WEB_DIR, rel);
      if (!filePath.startsWith(WEB_DIR)) {{
        res.writeHead(403);
        res.end('Forbidden');
        return;
      }}
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {{
        res.writeHead(404, {{ 'Content-Type': 'text/plain' }});
        res.end('Not Found: ' + reqPath);
        return;
      }}
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, {{ 'Content-Type': MIME[ext] || 'application/octet-stream' }});
      fs.createReadStream(filePath).pipe(res);
    }});
    server.listen(0, '127.0.0.1', () => {{
      resolve({{ server, port: server.address().port }});
    }});
  }});
}}

class CdpClient {{
  constructor(wsUrl) {{
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.events = [];
  }}
  async connect() {{
    await new Promise((resolve, reject) => {{
      this.ws.addEventListener('open', resolve, {{ once: true }});
      this.ws.addEventListener('error', (e) => reject(new Error('WebSocket error: ' + (e.message || e))), {{ once: true }});
    }});
    this.ws.addEventListener('message', (ev) => {{
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {{
        const {{ resolve, reject }} = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      }} else if (msg.method) {{
        this.events.push(msg);
        if (msg.method === 'Runtime.consoleAPICalled' && msg.params?.type === 'error') {{
          const txt = (msg.params.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
          consoleErrors.push(txt);
        }} else if (msg.method === 'Log.entryAdded' && msg.params?.entry?.level === 'error') {{
          consoleErrors.push(msg.params.entry.text || 'Log error');
        }} else if (msg.method === 'Runtime.exceptionThrown') {{
          const det = msg.params?.exceptionDetails;
          exceptions.push(det?.exception?.description || det?.text || JSON.stringify(det));
        }} else if (msg.method === 'Network.requestWillBeSent') {{
          const reqUrl = msg.params?.request?.url || '';
          if (reqUrl.startsWith('http://') || reqUrl.startsWith('https://')) {{
            try {{
              const host = new URL(reqUrl).hostname;
              if (host !== '127.0.0.1' && host !== 'localhost') {{
                externalRequests.push(reqUrl);
              }}
            }} catch (_) {{}}
          }}
        }} else if (msg.method === 'Network.responseReceived') {{
          const status = msg.params?.response?.status ?? 0;
          const respUrl = msg.params?.response?.url || '';
          if (status >= 400 && !respUrl.endsWith('/favicon.ico')) {{
            failedRequests.push({{ url: respUrl, status }});
          }}
        }} else if (msg.method === 'Network.loadingFailed') {{
          failedRequests.push({{ url: msg.params?.requestId || 'unknown', status: 0, error: msg.params?.errorText }});
        }}
      }}
    }});
  }}
  send(method, params = {{}}) {{
    const id = this.nextId++;
    return new Promise((resolve, reject) => {{
      this.pending.set(id, {{ resolve, reject }});
      this.ws.send(JSON.stringify({{ id, method, params }}));
    }});
  }}
  close() {{
    try {{ this.ws.close(); }} catch (_) {{}}
  }}
}}

async function main() {{
  const {{ server, port }} = await startStaticServer();
  const url = `http://127.0.0.1:${{port}}/`;
  const chromeProc = spawn(CHROME_BIN, [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu-sandbox',
    '--use-gl=angle',
    '--use-angle=swiftshader',
    '--enable-webgl',
    '--remote-debugging-port=0',
    `--user-data-dir=${{USER_DATA_DIR}}`,
    `--window-size=${{WINDOW_SIZE}}`,
    'about:blank',
  ], {{ stdio: ['ignore', 'pipe', 'pipe'] }});

  let cdp = null;
  try {{
    let stderrTail = '';
    const devPort = await new Promise((resolve, reject) => {{
      const timer = setTimeout(() => reject(new Error('Timed out waiting for Chrome DevTools port. stderr: ' + stderrTail)), 15000);
      chromeProc.stderr.on('data', (chunk) => {{
        stderrTail += chunk.toString();
        const m = stderrTail.match(/DevTools listening on ws:\\/\\/127\\.0\\.0\\.1:(\\d+)\\//);
        if (m) {{
          clearTimeout(timer);
          resolve(Number(m[1]));
        }}
      }});
      chromeProc.on('exit', (code) => {{
        clearTimeout(timer);
        reject(new Error(`Chrome exited early with code ${{code}}: ${{stderrTail}}`));
      }});
    }});

    const targetsRes = await fetch(`http://127.0.0.1:${{devPort}}/json`);
    const targets = await targetsRes.json();
    const pageTarget = targets.find((t) => t.type === 'page' && t.webSocketDebuggerUrl) || targets[0];
    assert(pageTarget && pageTarget.webSocketDebuggerUrl, 'No DevTools page target found');

    cdp = new CdpClient(pageTarget.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Log.enable');
    await cdp.send('Network.enable');

    async function evalJs(expression) {{
      const res = await cdp.send('Runtime.evaluate', {{
        expression,
        awaitPromise: true,
        returnByValue: true,
      }});
      if (res.exceptionDetails) {{
        throw new Error('Page eval exception: ' + (res.exceptionDetails.exception?.description || JSON.stringify(res.exceptionDetails)));
      }}
      return res.result?.value;
    }}

    async function captureScreenshotPng() {{
      const shot = await cdp.send('Page.captureScreenshot', {{ format: 'png' }});
      return Buffer.from(shot.data, 'base64');
    }}

    async function getCanvasPixelStats() {{
      return await evalJs(`(async () => {{
        const c = document.getElementById('meme-canvas');
        if (!c) return {{ ok: false, reason: 'no canvas' }};
        const gl = c.getContext('webgl2') || c.getContext('webgl');
        if (!gl) return {{ ok: false, reason: 'no webgl context', width: c.width, height: c.height }};
        const w = c.width, h = c.height;
        if (w <= 0 || h <= 0) return {{ ok: false, reason: 'zero-sized canvas', width: w, height: h }};
        const samplePixels = () => {{
          const px = new Uint8Array(4);
          const samples = [];
          for (let gy = 0.2; gy <= 0.8; gy += 0.2) {{
            for (let gx = 0.2; gx <= 0.8; gx += 0.2) {{
              const x = Math.min(w - 1, Math.max(0, Math.floor(w * gx)));
              const y = Math.min(h - 1, Math.max(0, Math.floor(h * gy)));
              gl.readPixels(x, y, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
              samples.push([px[0], px[1], px[2], px[3]]);
            }}
          }}
          const uniq = new Set(samples.map((s) => s.join(',')));
          const nonBlack = samples.filter((s) => s[0] > 0 || s[1] > 0 || s[2] > 0).length;
          return {{ ok: true, width: w, height: h, uniqueColors: uniq.size, nonBlack, sampleCount: samples.length, first: samples[0] }};
        }};
        let stats = samplePixels();
        const isAllZero = stats.nonBlack === 0 && stats.uniqueColors === 1 && stats.first && stats.first[3] === 0;
        if (isAllZero || stats.nonBlack === 0) {{
          for (let attempt = 0; attempt < 2; attempt++) {{
            stats = await new Promise((res) => requestAnimationFrame(() => res(samplePixels())));
            if (stats.nonBlack > 0 || stats.uniqueColors > 1) break;
          }}
        }}
        return stats;
      }})()`);
    }}

    {js_driver_body}
  }} finally {{
    if (cdp) cdp.close();
    try {{ chromeProc.kill('SIGTERM'); }} catch (_) {{}}
    await new Promise((resolve) => {{
      if (chromeProc.exitCode !== null || chromeProc.signalCode !== null) return resolve();
      const t = setTimeout(() => {{
        try {{ chromeProc.kill('SIGKILL'); }} catch (_) {{}}
        setTimeout(resolve, 200);
      }}, 1500);
      chromeProc.once('exit', () => {{ clearTimeout(t); resolve(); }});
    }});
    await new Promise((r) => server.close(r));
  }}
}}

main().catch((err) => {{
  console.error(err?.stack || String(err));
  process.exit(1);
}});
"""
        driver_path.write_text(driver_code, encoding="utf-8")
        return run_cmd([str(node), str(driver_path)], cwd=PROJECT_ROOT, timeout=timeout)


# ---------------------------------------------------------------------------
# Test Registry Model
# ---------------------------------------------------------------------------

MILESTONE_ORDER = {"M1": 1, "M2": 2, "M3": 3, "M4": 4, "M5": 5, "M6": 6}


def milestone_rank(milestone: str) -> int:
    parts = [p.strip().upper() for p in re.split(r"[,/]", milestone) if p.strip()]
    if not parts:
        return 1
    return max(MILESTONE_ORDER.get(p, 99) for p in parts)


@dataclass
class TestCase:
    test_id: str
    tier: int
    feature: str
    milestone: str
    description: str
    fn: Callable[[], None]

    def __post_init__(self) -> None:
        self.feature = self.feature.upper()
        self.milestone = self.milestone.upper()


class TestSuite:
    def __init__(self, name: str = "memecraft_e2e") -> None:
        self.name = name
        self.cases: list[TestCase] = []
        self._seen_ids: set[str] = set()

    def register(
        self,
        test_id: str,
        tier: int,
        feature: str,
        milestone: str,
        description: str,
        fn: Callable[[], None],
    ) -> TestCase:
        if test_id in self._seen_ids:
            raise ValueError(f"Duplicate test_id registered: {test_id}")
        self._seen_ids.add(test_id)
        tc = TestCase(
            test_id=test_id,
            tier=tier,
            feature=feature,
            milestone=milestone,
            description=description,
            fn=fn,
        )
        self.cases.append(tc)
        return tc

    def test(
        self,
        test_id: str,
        tier: int,
        feature: str,
        milestone: str,
        description: str,
    ) -> Callable[[Callable[[], None]], Callable[[], None]]:
        def decorator(fn: Callable[[], None]) -> Callable[[], None]:
            self.register(test_id, tier, feature, milestone, description, fn)
            return fn

        return decorator


DEFAULT_REGISTRY = TestSuite("default")


def register_test(
    test_id: str,
    tier: int,
    feature: str,
    milestone: str,
    description: str,
    suite: Optional[TestSuite] = None,
) -> Callable[[Callable[[], None]], Callable[[], None]]:
    target_suite = suite if suite is not None else DEFAULT_REGISTRY
    return target_suite.test(test_id, tier, feature, milestone, description)


# ---------------------------------------------------------------------------
# Forbidden-Word Audit
# ---------------------------------------------------------------------------

AUDIT_EXTENSIONS = {".meme", ".cpp", ".h", ".hpp", ".c", ".mm", ".m", ".py", ".sh", ".md", ".json", ".txt", ".js", ".mjs", ".cjs"}
SKIP_AUDIT_DIRS = {".git", ".agents", "node_modules", "emsdk", "tools", ".gemini", "build", ".cache", "__pycache__"}


def audit_forbidden_words(
    dirs: Sequence[Path | str],
    allowed_files: Optional[set[Path]] = None,
) -> list[tuple[Path, int, str]]:
    """
    Walk `dirs` and return a list of `(file_path, line_no, match)` for any
    occurrence of `FORBIDDEN_WORD` (constructed via `chr(98)+chr(104)+chr(97)+chr(105)`).
    """
    violations: list[tuple[Path, int, str]] = []
    allowed = {Path(p).resolve() for p in (allowed_files or ())}

    for d in dirs:
        root_path = Path(d)
        if not root_path.exists():
            continue
        if root_path.is_file():
            files_iter: Iterable[Path] = [root_path]
        else:
            def _walk() -> Iterable[Path]:
                for r, subdirs, files in os.walk(root_path):
                    subdirs[:] = [sd for sd in subdirs if sd not in SKIP_AUDIT_DIRS]
                    for fname in files:
                        yield Path(r) / fname
            files_iter = _walk()

        for file_path in files_iter:
            if file_path.resolve() in allowed:
                continue
            if file_path.suffix.lower() not in AUDIT_EXTENSIONS:
                continue
            try:
                content = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError as exc:
                violations.append((file_path, 0, f"Read error: {exc}"))
                continue
            for m in FORBIDDEN_PATTERN.finditer(content):
                line_no = content[: m.start()].count("\n") + 1
                violations.append((file_path, line_no, m.group()))

    return violations


def ensure_android_avd_booted() -> tuple[str, bool]:
    """Return a ready Android emulator/device serial and whether we spawned it."""
    adb = get_android_tool("adb")
    if not adb:
        raise AssertionError("adb not found under Android SDK")

    settle_deadline = time.time() + 15.0
    while time.time() < settle_deadline:
        r_dev = run_cmd([str(adb), "devices"], timeout=20)
        has_transient = False
        if r_dev.ok:
            for line in r_dev.stdout.splitlines()[1:]:
                parts = line.strip().split()
                if len(parts) < 2:
                    continue
                serial, state = parts[0], parts[1]
                if state == "device":
                    r_boot = run_cmd([str(adb), "-s", serial, "shell", "getprop", "sys.boot_completed"], timeout=10)
                    if r_boot.ok and r_boot.stdout.strip() == "1":
                        return serial, False
                    has_transient = True
                elif state == "offline":
                    has_transient = True
        if not has_transient:
            break
        time.sleep(0.5)

    emulator = get_android_tool("emulator")
    if not emulator:
        raise AssertionError("No Android device attached and emulator binary not found")
    r_avds = run_cmd([str(emulator), "-list-avds"], timeout=20)
    avds = [l.strip() for l in r_avds.stdout.splitlines() if l.strip()]
    if not avds:
        raise AssertionError(f"No Android AVDs found: {r_avds.combined}")
    avd = next((a for a in ("Pixel_10a", "Pixel_7") if a in avds), avds[0])

    emu_proc = subprocess.Popen(
        [str(emulator), "-avd", avd, "-no-snapshot-save", "-no-audio", "-no-window", "-gpu", "swiftshader_indirect"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        r_wait = run_cmd([str(adb), "wait-for-device"], timeout=120)
        if not r_wait.ok:
            raise AssertionError(f"adb wait-for-device failed: {r_wait.combined}")

        deadline = time.time() + 120
        while time.time() < deadline:
            r_boot = run_cmd([str(adb), "shell", "getprop", "sys.boot_completed"], timeout=15)
            r_dev_boot = run_cmd([str(adb), "shell", "getprop", "dev.bootcomplete"], timeout=15)
            if r_boot.ok and r_boot.stdout.strip() == "1" and r_dev_boot.ok and r_dev_boot.stdout.strip() == "1":
                r_dev2 = run_cmd([str(adb), "devices"], timeout=15)
                for line in r_dev2.stdout.splitlines()[1:]:
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[1] == "device":
                        return parts[0], True
            time.sleep(2.0)
        raise AssertionError(f"Android AVD {avd} timed out waiting for sys.boot_completed=1")
    except Exception:
        emu_proc.terminate()
        try:
            emu_proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            emu_proc.kill()
        raise


def kill_android_avd(adb: str, serial: str, timeout: float = 20.0) -> None:
    """Stop an emulator and wait until adb no longer lists it so subsequent tests do not race shutdown."""
    run_cmd([adb, "-s", serial, "emu", "kill"], timeout=20)
    deadline = time.time() + timeout
    while time.time() < deadline:
        r_dev = run_cmd([adb, "devices"], timeout=10)
        if r_dev.ok:
            present = any(
                len(line.strip().split()) >= 1 and line.strip().split()[0] == serial
                for line in r_dev.stdout.splitlines()[1:]
            )
            if not present:
                return
        time.sleep(0.4)


def wait_avd_window_focus(adb: str, serial: str, pkg_name: str, timeout: float = 20.0) -> None:
    """Wait until Android WindowManager reports mCurrentFocus for `pkg_name` before injecting input."""
    run_cmd([adb, "-s", serial, "shell", "wm", "dismiss-keyguard"], timeout=10)
    deadline = time.time() + timeout
    last_focus = ""
    while time.time() < deadline:
        r = run_cmd([adb, "-s", serial, "shell", "dumpsys", "window", "displays"], timeout=10)
        if r.ok:
            focus_lines = [l.strip() for l in r.stdout.splitlines() if "mCurrentFocus" in l]
            last_focus = " | ".join(focus_lines)
            if any(pkg_name in l and "mCurrentFocus=null" not in l for l in focus_lines):
                return
        time.sleep(0.4)
    raise AssertionError(f"AVD window focus for {pkg_name} not acquired within {timeout}s (last={last_focus!r})")
