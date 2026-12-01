#!/usr/bin/env python3
"""
MEMEcraft & MEMElang E2E Test Suite Runner
==========================================
Discovers and runs the opaque-box 4-tier E2E test suite across:
  - test_tier1_lang_runtime
  - test_tier2_lang_runtime
  - test_tier1_hosts_app_pkg
  - test_tier2_hosts_app_pkg
  - test_tier3_cross_feature
  - test_tier4_scenarios

Exit Code Semantics:
  0 iff failed == 0 and (not strict or staged == 0)
  (When --milestone is omitted, staged == 0 always.)
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any

# Ensure tests/memecraft_e2e is importable regardless of invocation CWD
THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import harness  # noqa: E402
from harness import (  # noqa: E402
    DEFAULT_REGISTRY,
    MEMECRAFT_DIR,
    MILESTONE_ORDER,
    PROJECT_ROOT,
    TESTS_MEMECRAFT_E2E_DIR,
    TestCase,
    TestSuite,
    audit_forbidden_words,
    get_meme_bin,
    milestone_rank,
    set_meme_bin,
)

TEST_MODULES = (
    "test_tier1_lang_runtime",
    "test_tier2_lang_runtime",
    "test_tier1_hosts_app_pkg",
    "test_tier2_hosts_app_pkg",
    "test_tier3_cross_feature",
    "test_tier4_scenarios",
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


def load_test_cases(allow_missing_modules: bool = False) -> tuple[list[TestCase], list[str]]:
    cases: list[TestCase] = []
    seen_ids: set[str] = set()
    missing_modules: list[str] = []

    def _add_case(tc: TestCase) -> None:
        if tc.test_id not in seen_ids:
            seen_ids.add(tc.test_id)
            cases.append(tc)

    prev_default_count = len(DEFAULT_REGISTRY.cases)

    for mod_name in TEST_MODULES:
        try:
            mod = importlib.import_module(mod_name)
        except ModuleNotFoundError as exc:
            # Distinguish missing top-level test module from missing transitive import inside an existing module
            if exc.name == mod_name:
                if allow_missing_modules:
                    missing_modules.append(mod_name)
                    continue
                raise ModuleNotFoundError(
                    f"Required E2E test module '{mod_name}' not found under {THIS_DIR}. "
                    f"Pass --allow-missing-modules only during partial scaffolding."
                ) from exc
            raise

        mod_cases: list[TestCase] = []
        if hasattr(mod, "get_tests") and callable(mod.get_tests):
            mod_cases.extend(mod.get_tests())
        elif hasattr(mod, "SUITE") and isinstance(mod.SUITE, TestSuite):
            mod_cases.extend(mod.SUITE.cases)
        elif hasattr(mod, "TESTS"):
            mod_cases.extend(mod.TESTS)

        # Also collect any cases registered via @register_test into DEFAULT_REGISTRY
        if len(DEFAULT_REGISTRY.cases) > prev_default_count:
            mod_cases.extend(DEFAULT_REGISTRY.cases[prev_default_count:])
            prev_default_count = len(DEFAULT_REGISTRY.cases)

        for tc in mod_cases:
            _add_case(tc)

    return cases, missing_modules


def _parse_features(feature_arg: str | None) -> set[str] | None:
    if not feature_arg:
        return None
    feats = {f.strip().upper() for f in feature_arg.split(",") if f.strip()}
    return feats or None


def _matches_feature(tc_feature: str, wanted: set[str]) -> bool:
    if tc_feature in wanted:
        return True
    parts = {p.strip().upper() for p in tc_feature.replace("/", ",").split(",") if p.strip()}
    return bool(parts & wanted)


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
        key = f"tier_{tier_num}"
        summary[key] = {"total": 0, "passed": 0, "failed": 0, "staged": 0}
    for r in results:
        key = f"tier_{r['tier']}"
        if key not in summary:
            summary[key] = {"total": 0, "passed": 0, "failed": 0, "staged": 0}
        summary[key]["total"] += 1
        status = r["status"]
        if status == "PASS":
            summary[key]["passed"] += 1
        elif status == "FAIL":
            summary[key]["failed"] += 1
        elif status == "STAGED":
            summary[key]["staged"] += 1
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MEMEcraft & MEMElang Opaque-Box E2E Test Runner",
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
        help="Optional milestone gate (M1..M6). Without --strict, tests for later milestones are marked [STAGED].",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Run all selected tests and require 0 failures and 0 staged tests.",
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
        "--json",
        action="store_true",
        help="Print structured JSON summary cleanly to stdout",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Write structured JSON summary to the specified file path",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List matching cataloged tests without executing",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show detailed failure tracebacks and diagnostic output",
    )
    parser.add_argument(
        "--skip-forbidden-check",
        action="store_true",
        help="Skip the pre-execution forbidden-word audit",
    )
    parser.add_argument(
        "--allow-missing-modules",
        action="store_true",
        help="Allow missing test modules instead of failing (for early scaffolding only)",
    )
    parser.add_argument(
        "--meme",
        default=None,
        help=f"Path to meme binary (default: {PROJECT_ROOT / 'meme'})",
    )
    args = parser.parse_args(argv)

    if args.meme:
        set_meme_bin(args.meme)

    emit_human = not args.json

    if emit_human:
        print(_c(CYAN + BOLD, "================================================================"))
        print(_c(CYAN + BOLD, "MEMEcraft & MEMElang Opaque-Box E2E Test Suite Runner"))
        print(_c(CYAN + BOLD, "================================================================"))
        print(f"MEME Binary:     {get_meme_bin()}")
        print(f"Suite Dir:       {TESTS_MEMECRAFT_E2E_DIR}")
        print(f"Tier:            {args.tier}")
        print(f"Milestone Gate:  {args.milestone or 'ALL (none)'}")
        print(f"Strict Mode:     {'ON' if args.strict else 'OFF'}")
        if args.feature:
            print(f"Feature Filter:  {args.feature}")
        if args.filter_substr:
            print(f"Text Filter:     {args.filter_substr}")
        print()

    # 1. Forbidden-word audit
    audit_violations: list[dict[str, Any]] = []
    if not args.skip_forbidden_check:
        audit_dirs = [TESTS_MEMECRAFT_E2E_DIR]
        if MEMECRAFT_DIR.exists():
            audit_dirs.append(MEMECRAFT_DIR)
        raw_violations = audit_forbidden_words(audit_dirs)
        for fp, ln, word in raw_violations:
            audit_violations.append({"file": str(fp), "line": ln, "token": word})
        if audit_violations:
            if emit_human:
                print(_c(RED + BOLD, "CRITICAL: Forbidden word detected!"))
                for v in audit_violations:
                    print(f"  {v['file']}:{v['line']} -> {v['token']!r}")
            payload = {
                "ok": False,
                "error": "Forbidden word violation detected",
                "audit_violations": audit_violations,
            }
            if args.json_out:
                out_p = Path(args.json_out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            if args.json:
                print(json.dumps(payload, indent=2))
            return 1
        if emit_human:
            print(_c(GREEN, "[PASS] Forbidden-word audit: 0 violations"))
            print()

    # 2. Load test cases
    try:
        all_cases, missing_modules = load_test_cases(allow_missing_modules=args.allow_missing_modules)
    except Exception as exc:
        if emit_human:
            print(_c(RED + BOLD, f"ERROR loading test modules: {exc}"))
        payload = {"ok": False, "error": str(exc)}
        if args.json_out:
            out_p = Path(args.json_out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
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
        if args.json_out:
            out_p = Path(args.json_out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps({"tests": listed, "total": len(listed)}, indent=2) + "\n", encoding="utf-8")
        if args.json:
            print(json.dumps({"tests": listed, "total": len(listed)}, indent=2))
        else:
            for item in listed:
                print(
                    f"[T{item['tier']}][{item['feature']}][{item['milestone']}] "
                    f"{item['test_id']}: {item['description']}"
                )
            print(f"\nTotal cataloged tests matching filter: {len(listed)}")
            if missing_modules:
                print(f"Missing optional modules (--allow-missing-modules): {', '.join(missing_modules)}")
        return 0

    # 4. Execute tests
    gate_rank = MILESTONE_ORDER[args.milestone] if (args.milestone and not args.strict) else None
    results: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    staged = 0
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
    ok = (failed == 0) and (not args.strict or (staged == 0 and len(results) > 0))

    payload = {
        "ok": ok,
        "strict": args.strict,
        "milestone_gate": args.milestone,
        "tier": args.tier,
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "staged": staged,
        "elapsed": round(total_elapsed, 4),
        "missing_modules": missing_modules,
        "tiers": tier_summary,
        "results": results,
    }
    if args.strict and len(results) == 0:
        payload["error"] = "--strict mode matched 0 tests"

    if args.json_out:
        out_p = Path(args.json_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print()
        print(_c(BOLD, "----------------------------------------------------------------"))
        print(f"{'Tier':<10} {'Total':>7} {'Passed':>8} {'Failed':>8} {'Staged':>8}")
        print("----------------------------------------------------------------")
        for tier_num in (1, 2, 3, 4):
            ts = tier_summary[f"tier_{tier_num}"]
            if ts["total"] == 0 and args.tier != "all" and str(tier_num) != args.tier:
                continue
            print(
                f"{'Tier ' + str(tier_num):<10} {ts['total']:>7} {ts['passed']:>8} {ts['failed']:>8} {ts['staged']:>8}"
            )
        print("----------------------------------------------------------------")
        print(
            f"{'TOTAL':<10} {len(results):>7} {passed:>8} {failed:>8} {staged:>8}   ({total_elapsed:.2f}s)"
        )
        if missing_modules:
            print(_c(YELLOW, f"Note: skipped missing optional modules: {', '.join(missing_modules)}"))
        if args.strict and len(results) == 0:
            print(_c(RED, "ERROR: --strict mode matched 0 tests"))
        verdict = _c(GREEN + BOLD, "RESULT: PASS") if ok else _c(RED + BOLD, "RESULT: FAIL")
        print(verdict)

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
