#!/usr/bin/env python3
"""
MEME City Overhaul Opaque-Box E2E Test Suite Runner
===================================================
Discovers and runs the opaque-box 4-tier E2E test suite across:
  - tier1_features      (60 tests: 5 per F1..F12)
  - tier2_boundaries    (60 tests: 5 per F1..F12)
  - tier3_cross_feature (24 tests: pairwise F1..F12)
  - tier4_scenarios     (6 scenarios: full E2E & 8-target release gate)

Exit Code Semantics:
  0: failed == 0 and matched > 0 (and if --strict: staged == 0 and skipped == 0),
     or --self-check passed cleanly.
  1: any test failure, 0 matched tests, --strict with staged/skipped tests,
     forbidden-word violation, module error, or --self-check failure.
  2: invalid CLI arguments (argparse).
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import py_compile
import sys
import time
import traceback
from pathlib import Path
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import e2e_common as ec  # noqa: E402
from e2e_common import (  # noqa: E402
    ALL_FEATURES,
    DEFAULT_DIST_DIR,
    MEMECITY_DIR,
    MILESTONE_ORDER,
    PROJECT_ROOT,
    TESTS_MEMECITY_E2E_DIR,
    TestCase,
    TestSuite,
    audit_forbidden_words,
    get_dist_dir,
    get_meme_bin,
    milestone_rank,
    set_dist_dir,
    set_meme_bin,
)

TEST_MODULES = (
    "tier1_features",
    "tier2_boundaries",
    "tier3_cross_feature",
    "tier4_scenarios",
)

ALL_SUITE_PY_FILES = (
    "e2e_common.py",
    "tier1_features.py",
    "tier2_boundaries.py",
    "tier3_cross_feature.py",
    "tier4_scenarios.py",
    "run_e2e.py",
)

KNOWN_SCRATCH_TEST_INFRA = Path(
    "/Users/anshsharma/.gemini/antigravity/brain/dd263196-8bb6-4d0e-b28b-6bc714536fed/scratch/.agents/teamwork/TEST_INFRA.md"
)

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _supports_color() -> bool:
    return sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    return f"{code}{text}{RESET}" if _supports_color() else text


def _write_json_out(path_str: str | None, payload: dict[str, Any]) -> None:
    if not path_str:
        return
    out_p = Path(path_str)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _find_test_infra_md() -> Path | None:
    candidates: list[Path] = []
    env_p = os.environ.get("MEMECITY_TEST_INFRA_MD")
    if env_p:
        candidates.append(Path(env_p))
    candidates.extend([
        KNOWN_SCRATCH_TEST_INFRA,
        PROJECT_ROOT / ".agents" / "teamwork" / "TEST_INFRA.md",
        PROJECT_ROOT / "TEST_INFRA.md",
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    brain_root = Path.home() / ".gemini" / "antigravity" / "brain"
    if brain_root.is_dir():
        matches = sorted(
            brain_root.glob("*/scratch/.agents/teamwork/TEST_INFRA.md"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for m in matches:
            if m.is_file():
                return m
    return None


def _extract_feature_tokens(tc_feature: str) -> set[str]:
    return {p.strip().upper() for p in tc_feature.replace("/", ",").split(",") if p.strip()}


def load_test_cases(check_unique: bool = True) -> list[TestCase]:
    cases: list[TestCase] = []
    seen_ids: set[str] = set()

    for mod_name in TEST_MODULES:
        mod = importlib.import_module(mod_name)
        mod_cases: list[TestCase] = []
        if hasattr(mod, "get_tests") and callable(mod.get_tests):
            mod_cases.extend(mod.get_tests())
        elif hasattr(mod, "SUITE") and isinstance(mod.SUITE, TestSuite):
            mod_cases.extend(mod.SUITE.cases)
        elif hasattr(mod, "TESTS"):
            mod_cases.extend(mod.TESTS)
        else:
            raise RuntimeError(f"Module '{mod_name}' exposes no get_tests(), SUITE, or TESTS")

        for tc in mod_cases:
            if tc.test_id in seen_ids:
                if check_unique:
                    raise ValueError(f"Duplicate test_id across modules: {tc.test_id}")
                continue
            seen_ids.add(tc.test_id)
            cases.append(tc)

    return cases


def _parse_features(feature_arg: str | None) -> set[str] | None:
    if not feature_arg:
        return None
    feats = {f.strip().upper() for f in feature_arg.split(",") if f.strip()}
    return feats or None


def _matches_feature(tc_feature: str, wanted: set[str]) -> bool:
    if tc_feature.upper() in wanted:
        return True
    return bool(_extract_feature_tokens(tc_feature) & wanted)


def filter_cases(
    cases: list[TestCase],
    tier: str,
    features: set[str] | None,
    substr: str | None,
) -> list[TestCase]:
    out: list[TestCase] = []
    sub_low = substr.lower() if substr else None
    tier_int = None if tier == "all" else int(tier)
    for tc in cases:
        if tier_int is not None and tc.tier != tier_int:
            continue
        if features is not None and not _matches_feature(tc.feature, features):
            continue
        if sub_low is not None:
            if sub_low not in tc.test_id.lower() and sub_low not in tc.description.lower():
                continue
        out.append(tc)
    return out


def build_tier_summary(results: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for tier_num in (1, 2, 3, 4):
        summary[f"tier_{tier_num}"] = {
            "total": 0,
            "passed": 0,
            "failed": 0,
            "staged": 0,
            "skipped": 0,
        }
    for r in results:
        key = f"tier_{r['tier']}"
        if key not in summary:
            summary[key] = {"total": 0, "passed": 0, "failed": 0, "staged": 0, "skipped": 0}
        summary[key]["total"] += 1
        st = r["status"]
        if st == "PASS":
            summary[key]["passed"] += 1
        elif st == "FAIL":
            summary[key]["failed"] += 1
        elif st == "STAGED":
            summary[key]["staged"] += 1
        elif st == "SKIPPED":
            summary[key]["skipped"] += 1
    return summary


def run_self_check(emit_human: bool, json_out: str | None, emit_json: bool) -> int:
    errors: list[str] = []
    checks: dict[str, Any] = {}

    # 1. Syntax / py_compile across all suite Python modules
    compiled_files: list[str] = []
    for fname in ALL_SUITE_PY_FILES:
        fp = THIS_DIR / fname
        if not fp.is_file():
            errors.append(f"Missing suite file: {fp}")
            continue
        try:
            py_compile.compile(str(fp), doraise=True)
            compiled_files.append(fname)
        except py_compile.PyCompileError as exc:
            errors.append(f"Syntax error in {fname}: {exc}")
    checks["compiled_files"] = compiled_files

    # 2. Import all modules & collect tests (verifying unique test_ids)
    cases: list[TestCase] = []
    try:
        cases = load_test_cases(check_unique=True)
        checks["loaded_total"] = len(cases)
    except Exception as exc:
        errors.append(f"Module import / unique test_id check failed: {exc}")

    # 3. Tier & feature coverage invariants
    t1_counts = {f: 0 for f in ALL_FEATURES}
    t2_counts = {f: 0 for f in ALL_FEATURES}
    t3_features: set[str] = set()
    t4_features: set[str] = set()
    t3_total = 0
    t4_total = 0

    for tc in cases:
        ftoks = _extract_feature_tokens(tc.feature)
        unknown = ftoks - set(ALL_FEATURES)
        if unknown:
            errors.append(f"{tc.test_id} references unknown features: {sorted(unknown)}")
        if tc.tier == 1:
            for f in ftoks:
                if f in t1_counts:
                    t1_counts[f] += 1
        elif tc.tier == 2:
            for f in ftoks:
                if f in t2_counts:
                    t2_counts[f] += 1
        elif tc.tier == 3:
            t3_total += 1
            t3_features |= ftoks
        elif tc.tier == 4:
            t4_total += 1
            t4_features |= ftoks
        else:
            errors.append(f"{tc.test_id} has invalid tier={tc.tier}")

    for f in ALL_FEATURES:
        if t1_counts[f] < 5:
            errors.append(f"Tier 1 feature {f} has {t1_counts[f]} tests (< 5 required)")
        if t2_counts[f] < 5:
            errors.append(f"Tier 2 feature {f} has {t2_counts[f]} tests (< 5 required)")

    if t3_total < 24:
        errors.append(f"Tier 3 has {t3_total} tests (< 24 required)")
    missing_t3 = sorted(set(ALL_FEATURES) - t3_features)
    if missing_t3:
        errors.append(f"Tier 3 does not cover all 12 features; missing: {missing_t3}")

    if t4_total < 6:
        errors.append(f"Tier 4 has {t4_total} scenarios (< 6 required)")
    missing_t4 = sorted(set(ALL_FEATURES) - t4_features)
    if missing_t4:
        errors.append(f"Tier 4 does not cover all 12 features; missing: {missing_t4}")

    checks["tier1_per_feature"] = t1_counts
    checks["tier2_per_feature"] = t2_counts
    checks["tier3_total"] = t3_total
    checks["tier3_features"] = sorted(t3_features)
    checks["tier4_total"] = t4_total
    checks["tier4_features"] = sorted(t4_features)

    # 4. TEST_INFRA.md existence
    infra_md = _find_test_infra_md()
    if infra_md is None:
        errors.append("TEST_INFRA.md not found in scratch/.agents/teamwork/ or repo fallback paths")
        checks["test_infra_md"] = None
    else:
        checks["test_infra_md"] = str(infra_md)

    # 5. Forbidden-word audit across tests/memecity_e2e/ and TEST_INFRA.md
    audit_targets: list[Path] = [TESTS_MEMECITY_E2E_DIR]
    if infra_md is not None:
        audit_targets.append(infra_md)
    violations = audit_forbidden_words(audit_targets)
    checks["forbidden_word_violations"] = [
        {"file": str(fp), "line": ln, "token": tok} for fp, ln, tok in violations
    ]
    if violations:
        errors.append(f"audit_forbidden_words found {len(violations)} violation(s)")

    ok = len(errors) == 0
    payload = {
        "ok": ok,
        "mode": "self-check",
        "checks": checks,
        "errors": errors,
    }
    _write_json_out(json_out, payload)

    if emit_json:
        print(json.dumps(payload, indent=2))
    elif emit_human:
        print(_c(CYAN + BOLD, "MEME City E2E Suite --self-check"))
        print(f"  Compiled files:  {len(compiled_files)}/{len(ALL_SUITE_PY_FILES)}")
        print(f"  Total tests:     {len(cases)} (T1={sum(t1_counts.values())}, T2={sum(t2_counts.values())}, T3={t3_total}, T4={t4_total})")
        print(f"  T3 features:     {len(t3_features)}/12 | T4 features: {len(t4_features)}/12")
        print(f"  TEST_INFRA.md:   {infra_md or 'MISSING'}")
        print(f"  Forbidden words: {len(violations)} violation(s)")
        if errors:
            print(_c(RED + BOLD, "\nSELF-CHECK FAILURES:"))
            for err in errors:
                print(f"  - {err}")
        else:
            print(_c(GREEN + BOLD, "\nSELF-CHECK PASSED!"))

    return 0 if ok else 1


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MEME City Overhaul Opaque-Box E2E Test Runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--tier",
        choices=["1", "2", "3", "4", "all"],
        default="all",
        help="Run a specific tier (1..4) or all tiers (default: all)",
    )
    parser.add_argument(
        "--milestone",
        choices=sorted(MILESTONE_ORDER.keys()),
        default=None,
        help="Optional progressive milestone gate (M1..M4). Without --strict, higher-milestone tests are marked [STAGED].",
    )
    parser.add_argument(
        "--feature",
        default=None,
        help="Comma-separated feature filter, e.g. F1,F2",
    )
    parser.add_argument(
        "--filter",
        dest="filter_substr",
        default=None,
        help="Case-insensitive substring filter on test_id or description",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require 0 failed, 0 staged, and 0 skipped tests (matched > 0).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List matching cataloged tests without executing.",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Validate suite modules, coverage counts, unique test IDs, TEST_INFRA.md, and forbidden words.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output to stdout.",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Write structured JSON report to the specified file path.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed failure tracebacks and diagnostics.",
    )
    parser.add_argument(
        "--meme",
        default=None,
        help=f"Override ./meme binary path (default: {PROJECT_ROOT / 'meme'})",
    )
    parser.add_argument(
        "--dist-dir",
        default=None,
        help=f"Override dist/memecity directory path (default: {DEFAULT_DIST_DIR})",
    )

    mac_grp = parser.add_mutually_exclusive_group()
    mac_grp.add_argument("--live-mac", dest="live_mac", action="store_true", help="Enable live macOS Metal GUI/capture tests (default)")
    mac_grp.add_argument("--skip-live-mac", dest="live_mac", action="store_false", help="Skip live macOS Metal GUI/capture checks")
    parser.set_defaults(live_mac=True)

    cdp_grp = parser.add_mutually_exclusive_group()
    cdp_grp.add_argument("--web-cdp", dest="web_cdp", action="store_true", help="Enable Chrome WebGL2 CDP tests (default)")
    cdp_grp.add_argument("--skip-web-cdp", dest="web_cdp", action="store_false", help="Skip Chrome WebGL2 CDP checks")
    parser.set_defaults(web_cdp=True)

    tgt_grp = parser.add_mutually_exclusive_group()
    tgt_grp.add_argument("--all-targets", dest="all_targets", action="store_true", help="Enable 8-target dist/memecity checks (default)")
    tgt_grp.add_argument("--skip-all-targets", dest="all_targets", action="store_false", help="Skip 8-target dist/memecity checks")
    parser.set_defaults(all_targets=True)

    parser.add_argument(
        "--skip-forbidden-check",
        action="store_true",
        help="Skip the pre-execution forbidden-word audit.",
    )
    parser.add_argument(
        "--include-repo-suites",
        action="store_true",
        help="Also run tests/lowlevel/test_e2e_runner.py and tests/e2e/run_e2e_tests.py --strict inside T1_F12_05 / T4_06.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.meme:
        set_meme_bin(args.meme)
    if args.dist_dir:
        set_dist_dir(args.dist_dir)

    ec.LIVE_MAC_ENABLED = bool(args.live_mac)
    ec.WEB_CDP_ENABLED = bool(args.web_cdp)
    ec.ALL_TARGETS_ENABLED = bool(args.all_targets)
    ec.INCLUDE_REPO_SUITES = bool(args.include_repo_suites)

    emit_human = not args.json

    if args.self_check:
        return run_self_check(emit_human=emit_human, json_out=args.json_out, emit_json=args.json)

    if emit_human and not args.list:
        print(_c(CYAN + BOLD, "================================================================"))
        print(_c(CYAN + BOLD, "MEME City Overhaul Opaque-Box E2E Test Suite Runner"))
        print(_c(CYAN + BOLD, "================================================================"))
        print(f"MEME Binary:     {get_meme_bin()}")
        print(f"Dist Dir:        {get_dist_dir()}")
        print(f"Suite Dir:       {TESTS_MEMECITY_E2E_DIR}")
        print(f"Tier:            {args.tier}")
        print(f"Milestone Gate:  {args.milestone or 'ALL (none)'}")
        print(f"Strict Mode:     {'ON' if args.strict else 'OFF'}")
        print(f"Platforms:       live_mac={ec.LIVE_MAC_ENABLED} web_cdp={ec.WEB_CDP_ENABLED} all_targets={ec.ALL_TARGETS_ENABLED}")
        if args.feature:
            print(f"Feature Filter:  {args.feature}")
        if args.filter_substr:
            print(f"Text Filter:     {args.filter_substr}")
        print()

    # 1. Pre-execution forbidden-word audit
    if not args.skip_forbidden_check and not args.list:
        audit_dirs = [TESTS_MEMECITY_E2E_DIR]
        if MEMECITY_DIR.exists():
            audit_dirs.append(MEMECITY_DIR)
        raw_violations = audit_forbidden_words(audit_dirs)
        if raw_violations:
            audit_violations = [
                {"file": str(fp), "line": ln, "token": word} for fp, ln, word in raw_violations
            ]
            if emit_human:
                print(_c(RED + BOLD, "CRITICAL: Forbidden word detected!"))
                for v in audit_violations:
                    print(f"  {v['file']}:{v['line']} -> {v['token']!r}")
            payload = {
                "ok": False,
                "error": "Forbidden word violation detected",
                "audit_violations": audit_violations,
            }
            _write_json_out(args.json_out, payload)
            if args.json:
                print(json.dumps(payload, indent=2))
            return 1
        if emit_human:
            print(_c(GREEN, "[PASS] Forbidden-word audit: 0 violations"))
            print()

    # 2. Load & filter test cases
    try:
        all_cases = load_test_cases(check_unique=True)
    except Exception as exc:
        if emit_human:
            print(_c(RED + BOLD, f"ERROR loading test modules: {exc}"))
        payload = {"ok": False, "error": str(exc)}
        _write_json_out(args.json_out, payload)
        if args.json:
            print(json.dumps(payload, indent=2))
        return 1

    features = _parse_features(args.feature)
    selected = filter_cases(all_cases, tier=args.tier, features=features, substr=args.filter_substr)

    # 3. --list mode
    if args.list:
        listed = [
            {
                "test_id": tc.test_id,
                "tier": tc.tier,
                "feature": tc.feature,
                "milestone": tc.milestone,
                "description": tc.description,
            }
            for tc in selected
        ]
        list_payload = {"tests": listed, "total": len(listed)}
        _write_json_out(args.json_out, list_payload)
        if args.json:
            print(json.dumps(list_payload, indent=2))
        else:
            for item in listed:
                print(
                    f"[T{item['tier']}][{item['feature']}][{item['milestone']}] "
                    f"{item['test_id']}: {item['description']}"
                )
            print(f"\nTotal cataloged tests matching filter: {len(listed)}")
        return 0

    # 4. Execute tests
    gate_rank = MILESTONE_ORDER[args.milestone] if args.milestone else None
    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    staged = 0
    skipped = 0
    t_suite_start = time.perf_counter()

    for tc in selected:
        tc_rank = milestone_rank(tc.milestone)
        if gate_rank is not None and tc_rank > gate_rank:
            staged += 1
            msg = f"requires {tc.milestone} > active gate {args.milestone}"
            results.append(
                {
                    "test_id": tc.test_id,
                    "tier": tc.tier,
                    "feature": tc.feature,
                    "milestone": tc.milestone,
                    "description": tc.description,
                    "status": "STAGED",
                    "elapsed": 0.0,
                    "reason": msg,
                }
            )
            if emit_human:
                print(f"{_c(YELLOW, '[STAGED]')} {tc.test_id} ({msg})")
            continue

        t0 = time.perf_counter()
        try:
            tc.fn()
            elapsed = time.perf_counter() - t0
            passed += 1
            results.append(
                {
                    "test_id": tc.test_id,
                    "tier": tc.tier,
                    "feature": tc.feature,
                    "milestone": tc.milestone,
                    "description": tc.description,
                    "status": "PASS",
                    "elapsed": round(elapsed, 4),
                    "reason": "",
                }
            )
            if emit_human:
                print(f"{_c(GREEN, '[PASS]')} {tc.test_id} ({elapsed:.2f}s)")
        except ec.SkippedTest as exc:
            elapsed = time.perf_counter() - t0
            skipped += 1
            reason = str(exc).strip() or "skipped"
            results.append(
                {
                    "test_id": tc.test_id,
                    "tier": tc.tier,
                    "feature": tc.feature,
                    "milestone": tc.milestone,
                    "description": tc.description,
                    "status": "SKIPPED",
                    "elapsed": round(elapsed, 4),
                    "reason": reason,
                }
            )
            if emit_human:
                print(f"{_c(YELLOW, '[SKIPPED]')} {tc.test_id} ({reason})")
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            failed += 1
            reason = str(exc).strip() or exc.__class__.__name__
            tb_str = traceback.format_exc()
            results.append(
                {
                    "test_id": tc.test_id,
                    "tier": tc.tier,
                    "feature": tc.feature,
                    "milestone": tc.milestone,
                    "description": tc.description,
                    "status": "FAIL",
                    "elapsed": round(elapsed, 4),
                    "reason": reason,
                }
            )
            if emit_human:
                first_line = reason.splitlines()[0] if reason else "failed"
                print(f"{_c(RED, '[FAIL]')} {tc.test_id}: {first_line}")
                if args.verbose:
                    print(tb_str)
            elif args.verbose:
                print(f"[FAIL] {tc.test_id}: {reason}\n{tb_str}", file=sys.stderr)

    total_elapsed = time.perf_counter() - t_suite_start
    tier_summary = build_tier_summary(results)
    ok = (
        failed == 0
        and len(results) > 0
        and (not args.strict or (staged == 0 and skipped == 0))
    )

    payload = {
        "ok": ok,
        "strict": args.strict,
        "milestone_gate": args.milestone,
        "tier": args.tier,
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "staged": staged,
        "skipped": skipped,
        "elapsed": round(total_elapsed, 4),
        "tiers": tier_summary,
        "results": results,
    }
    if len(results) == 0:
        payload["error"] = "0 matched tests"
    elif args.strict and (staged > 0 or skipped > 0):
        payload["error"] = f"--strict mode failed with staged={staged}, skipped={skipped}"

    _write_json_out(args.json_out, payload)

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print()
        print(_c(BOLD, "------------------------------------------------------------------------"))
        print(f"{'Tier':<10} {'Total':>7} {'Passed':>8} {'Failed':>8} {'Staged':>8} {'Skipped':>8}")
        print("------------------------------------------------------------------------")
        for tier_num in (1, 2, 3, 4):
            ts = tier_summary[f"tier_{tier_num}"]
            if ts["total"] == 0 and args.tier != "all" and str(tier_num) != args.tier:
                continue
            print(
                f"{'Tier ' + str(tier_num):<10} {ts['total']:>7} {ts['passed']:>8} "
                f"{ts['failed']:>8} {ts['staged']:>8} {ts['skipped']:>8}"
            )
        print("------------------------------------------------------------------------")
        print(
            f"{'TOTAL':<10} {len(results):>7} {passed:>8} {failed:>8} "
            f"{staged:>8} {skipped:>8}   ({total_elapsed:.2f}s)"
        )
        if len(results) == 0:
            print(_c(RED, "ERROR: 0 tests matched filter"))
        elif args.strict and (staged > 0 or skipped > 0):
            print(_c(RED, f"ERROR: --strict mode requires 0 staged ({staged}) and 0 skipped ({skipped})"))
        verdict = _c(GREEN + BOLD, "RESULT: PASS") if ok else _c(RED + BOLD, "RESULT: FAIL")
        print(verdict)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
