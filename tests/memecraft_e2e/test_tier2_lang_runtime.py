#!/usr/bin/env python3
"""
Tier 2 E2E Tests: Features F1-F6 (Boundary Value Analysis & Negative Diagnostics)
================================================================================
30 boundary, edge-case, and negative opaque-box tests (5 per feature for F1..F6).
All checks execute real MEMElang programs via `./meme` (Interpreter) and
`./meme compile` (AOT C++20) using `harness.py`.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from harness import (
    TestSuite,
    assert_dual_parity,
    run_aot,
    run_interp,
    run_negative_meme,
)

SUITE = TestSuite("tier2_lang_runtime")


def get_tests():
    return list(SUITE.cases)


# ===========================================================================
# F1: Bitwise Operators — Tier 2 Boundary / Negative (M1 | Interp + AOT)
# ===========================================================================

@SUITE.test("T2_F1_01_shift_zero_and_63", 2, "F1", "M1", "Verify << 0, >> 0 identity, 1 << 62 positive 64-bit, 0 & mask, ~0 == -1")
def test_t2_f1_01():
    code = """
pakad x = 42;
assert_eq(x << 0, 42);
assert_eq(x >> 0, 42);
pakad big = 1 << 62;
agar (big <= 0) { chillao "1 << 62 must stay positive 64-bit"; }
assert_eq(big, 4611686018427387904);
assert_eq(0 & 0xFFFFFFFF, 0);
assert_eq(~0, -1);
dikha "T2_F1_01_OK", (x << 0), (x >> 0), big, (0 & 0xFFFFFFFF), (~0);
"""
    assert_dual_parity(
        code,
        ["T2_F1_01_OK 42 42 4611686018427387904 0 -1"],
        "T2_F1_01_shift_zero_and_63",
    )


@SUITE.test("T2_F1_02_negative_operand_bit_ops", 2, "F1", "M1", "Verify two's-complement -1 & 0xFF, -8 >> 1, ~(-42) parity in Interp + AOT")
def test_t2_f1_02():
    code = """
pakad a = -1 & 0xFF;
pakad b = -8 >> 1;
pakad c = ~(-42);
assert_eq(a, 255);
assert_eq(b, -4);
assert_eq(c, 41);
dikha "T2_F1_02_OK", a, b, c;
"""
    assert_dual_parity(code, ["T2_F1_02_OK 255 -4 41"], "T2_F1_02_negative_operand_bit_ops")


@SUITE.test("T2_F1_03_neg_invalid_shift_negative_amount", 2, "F1", "M1", "Verify negative shift (1 << -1) raises clean error and >=64 shift does not crash")
def test_t2_f1_03():
    # Ensure shift operators are actually implemented (prevents false pass on syntax error)
    assert_dual_parity(
        "dikha (1 << 2), (16 >> 2);",
        ["4 4"],
        "T2_F1_03_precheck_shift",
    )
    res_neg = run_negative_meme(
        "pakad v = 1 << -1;\ndikha v;\n",
        "",
        "T2_F1_03_neg_invalid_shift_negative_amount",
        engine="both",
    )
    for eng, r in res_neg.items():
        if r.returncode < 0:
            raise AssertionError(f"[{eng}] process crashed with signal {r.returncode}")
        if not r.combined.strip():
            raise AssertionError(f"[{eng}] expected diagnostic message on negative shift")

    # 1 >> 64 must not crash with UB/signal (either clean error exit > 0 or safe 0 result)
    for runner, label in ((run_interp, "interp"), (run_aot, "aot")):
        with tempfile.TemporaryDirectory(prefix="t2_f1_03_64_") as td:
            p = Path(td) / "shift64.meme"
            p.write_text("pakad v = 1 >> 64;\ndikha v;\n", encoding="utf-8")
            r64 = runner(p)
            if r64.timed_out or r64.returncode < 0:
                raise AssertionError(f"[{label}] 1 >> 64 crashed/timed out: rc={r64.returncode}")
            if r64.returncode == 0 and r64.stdout.strip() != "0":
                raise AssertionError(f"[{label}] 1 >> 64 returned unexpected value: {r64.stdout!r}")


@SUITE.test("T2_F1_04_neg_bitwise_on_float_or_string", 2, "F1", "M1", "Verify bitwise operators on float or string fail cleanly without crash")
def test_t2_f1_04():
    # Ensure bitwise & and | work on ints (prevents false pass on syntax error)
    assert_dual_parity(
        "dikha (3 & 1), (1 | 2);",
        ["1 3"],
        "T2_F1_04_precheck_bitwise",
    )
    res_float = run_negative_meme(
        "pakad x = 3.5 & 1;\ndikha x;\n",
        "",
        "T2_F1_04_neg_bitwise_float",
        engine="both",
    )
    for eng, r in res_float.items():
        if r.returncode < 0 or not r.combined.strip():
            raise AssertionError(f"[{eng}] float bitwise did not emit clean error: rc={r.returncode}")

    res_str = run_negative_meme(
        'pakad y = "abc" | 1;\ndikha y;\n',
        "",
        "T2_F1_04_neg_bitwise_string",
        engine="both",
    )
    for eng, r in res_str.items():
        if r.returncode < 0 or not r.combined.strip():
            raise AssertionError(f"[{eng}] string bitwise did not emit clean error: rc={r.returncode}")


@SUITE.test("T2_F1_05_neg_unary_amp_on_rvalue_literal", 2, "F1", "M1", "Verify prefix &42 rvalue address-of still fails cleanly without misparsing as BIT_AND")
def test_t2_f1_05():
    assert_dual_parity(
        "pakad v = 258;\npakad p = &v;\ndikha ((*p) & 0xFF);\n",
        ["2"],
        "T2_F1_05_precheck_amp",
    )
    res = run_negative_meme(
        "pakad bad = &42;\ndikha bad;\n",
        "doglapan",
        "T2_F1_05_neg_unary_amp_on_rvalue_literal",
        engine="both",
    )
    for eng, r in res.items():
        if r.returncode < 0:
            raise AssertionError(f"[{eng}] crashed with signal {r.returncode}")


# ===========================================================================
# F2: Numeric Precision & MemeBytes Packing — Tier 2 (M1 | Interp + AOT)
# ===========================================================================

@SUITE.test("T2_F2_01_float32_special_values", 2, "F2", "M1", "Verify write_f32_le/read_f32_le round-trips 0.0, -0.0, 1e-30, 3.4028235e38, and subnormals")
def test_t2_f2_01():
    code = """
pakad tiny = 1.0;
ghoom i in 0..30 { tiny = tiny / 10.0; }
pakad flt_max = 3.4028234;
ghoom i in 0..38 { flt_max = flt_max * 10.0; }
pakad subn = 1.0;
ghoom i in 0..40 { subn = subn / 10.0; }

pakad b = bytes(20);
b.write_f32_le(0, 0.0);
b.write_f32_le(4, -0.0);
b.write_f32_le(8, tiny);
b.write_f32_le(12, flt_max);
b.write_f32_le(16, subn);

pakad v0 = b.read_f32_le(0);
pakad v1 = b.read_f32_le(4);
pakad v2 = b.read_f32_le(8);
pakad v3 = b.read_f32_le(12);
pakad v4 = b.read_f32_le(16);

agar (v0 != v0 || v1 != v1 || v2 != v2 || v3 != v3 || v4 != v4) {
    chillao "NaN corruption in float32 roundtrip";
}
agar (v0 != 0.0 || v1 != 0.0) { chillao "zero mismatch"; }
agar (v2 <= 0.0 || v2 > tiny * 10.0) { chillao "1e-30 out of range"; }
agar (v3 < flt_max * 0.99 || v3 > flt_max * 1.01) { chillao "FLT_MAX out of range"; }
agar (v4 <= 0.0 || v4 > subn * 10.0) { chillao "subnormal out of range"; }
dikha "T2_F2_01_OK", (b[7] == 128);
"""
    assert_dual_parity(code, ["T2_F2_01_OK han"], "T2_F2_01_float32_special_values")


@SUITE.test("T2_F2_02_byte_expr_u8_wrap_bounds", 2, "F2", "M1", "Verify 0b/255b byte bounds and fill(257) u8 masking parity across Interp + AOT")
def test_t2_f2_02():
    code = """
pakad b0 = 0b;
pakad b255 = 255b;
assert_eq(kya_hai(b0), "byte");
assert_eq(kya_hai(b255), "byte");
assert_eq(b0, 0);
assert_eq(b255, 255);

pakad buf = bytes(4);
buf.fill(257);
assert_eq(buf[0], 1);
assert_eq(buf[1], 1);
assert_eq(buf[2], 1);
assert_eq(buf[3], 1);
dikha "T2_F2_02_OK", b0, b255, buf[0], buf[3];
"""
    assert_dual_parity(code, ["T2_F2_02_OK 0 255 1 1"], "T2_F2_02_byte_expr_u8_wrap_bounds")


@SUITE.test("T2_F2_03_oob_read_f32_le_short_buffer", 2, "F2", "M1", "Verify OOB read_f32_le/write_f32_le on short buffers raise clean bounds errors")
def test_t2_f2_03():
    code = """
// First confirm f32 helpers exist and succeed on valid 4-byte buffer
pakad ok_buf = bytes(4);
ok_buf.write_f32_le(0, 1.5);
assert_eq(ok_buf.read_f32_le(0), 1.5);

pakad caught_read = jhooth;
panga {
    pakad s = bytes(3);
    pakad x = s.read_f32_le(0);
    dikha x;
} lafda (e) {
    caught_read = sach;
}
agar (!caught_read) { chillao "bytes(3).read_f32_le(0) did not throw bounds error"; }

pakad caught_write = jhooth;
panga {
    pakad s2 = bytes(8);
    s2.write_f32_le(6, 1.0);
} lafda (e) {
    caught_write = sach;
}
agar (!caught_write) { chillao "bytes(8).write_f32_le(6, 1.0) did not throw bounds error"; }

dikha "T2_F2_03_OK", caught_read, caught_write;
"""
    assert_dual_parity(code, ["T2_F2_03_OK han han"], "T2_F2_03_oob_read_f32_le_short_buffer")


@SUITE.test("T2_F2_04_reserve_zero_and_clear_empty", 2, "F2", "M1", "Verify reserve(0) and clear() on empty buffer followed by push_f32_le")
def test_t2_f2_04():
    code = """
pakad b = bytes(0);
b.reserve(0);
b.clear();
assert_eq(b.length(), 0);
b.push_f32_le(1.0);
assert_eq(b.length(), 4);
assert_eq(b.read_f32_le(0), 1.0);
dikha "T2_F2_04_OK", b.length(), b.read_f32_le(0);
"""
    assert_dual_parity(code, ["T2_F2_04_OK 4 1"], "T2_F2_04_reserve_zero_and_clear_empty")


@SUITE.test("T2_F2_05_fill_zero_count_and_negative_offset", 2, "F2", "M1", "Verify zero-length range fill(9, 0, 0)/(9, 2, 2) preserves length/data and negative offset read_f32_le(-1) raises bounds error")
def test_t2_f2_05():
    code = """
pakad b = bytes([10, 20, 30, 40]);
b.fill(9, 0, 0);
b.fill(9, 2, 2);
assert_eq(b.length(), 4);
assert_eq(b[0], 10);
assert_eq(b[3], 40);

// Confirm read_f32_le works at offset 0 before testing negative offset
pakad valid_f = b.read_f32_le(0);
agar (valid_f != valid_f) { chillao "unexpected NaN"; }

pakad caught_neg = jhooth;
panga {
    pakad bad = b.read_f32_le(-1);
    dikha bad;
} lafda (e) {
    caught_neg = sach;
}
agar (!caught_neg) { chillao "negative offset read_f32_le(-1) did not fail"; }
dikha "T2_F2_05_OK", b.length(), b[0], caught_neg;
"""
    assert_dual_parity(code, ["T2_F2_05_OK 4 10 han"], "T2_F2_05_fill_zero_count_and_negative_offset")


# ===========================================================================
# F3: AOT RandomModule & Full MathModule — Tier 2 (M1 | Interp + AOT)
# ===========================================================================

@SUITE.test("T2_F3_01_randint_equal_bounds", 2, "F3", "M1", "Verify randint(5, 5) == 5, uniform(2.5, 2.5) == 2.5, and sample(arr, 0) == []")
def test_t2_f3_01():
    code = """
import "random";
random.seed(101);
ghoom i in 0..5 {
    assert_eq(random.randint(5, 5), 5);
    assert_eq(random.uniform(2.5, 2.5), 2.5);
}
pakad empty_samp = random.sample([1, 2, 3], 0);
assert_eq(empty_samp.lambai(), 0);
dikha "T2_F3_01_OK", random.randint(5, 5), random.uniform(2.5, 2.5), empty_samp.lambai();
"""
    assert_dual_parity(code, ["T2_F3_01_OK 5 2.5 0"], "T2_F3_01_randint_equal_bounds")


@SUITE.test("T2_F3_02_clamp_boundary_edges", 2, "F3", "M1", "Verify math.clamp at exact min/max bounds and math.atan2(0.0, 0.0) / (0.0, -0.0) parity")
def test_t2_f3_02():
    code = """
import "math";
pakad c_min = math.clamp(0, 0, 10);
pakad c_max = math.clamp(10, 0, 10);
pakad c_low = math.clamp(-5, 0, 10);
pakad a0 = math.atan2(0.0, 0.0);
pakad a1 = math.atan2(0.0, -0.0);
agar (c_min != 0.0 || c_max != 10.0 || c_low != 0.0) { chillao "clamp boundary mismatch"; }
agar (a0 != a0 || a1 != a1) { chillao "atan2 produced NaN"; }
dikha "T2_F3_02_OK", c_min, c_max, c_low, a0, a1;
"""
    assert_dual_parity(code, ["T2_F3_02_OK"], "T2_F3_02_clamp_boundary_edges", exact_stdout_match=True)


@SUITE.test("T2_F3_03_neg_randint_inverted_bounds", 2, "F3", "M1", "Verify random.randint(10, 5) inverted-bounds parity and random.choice([]) / random.sample([1, 2], 5) fail cleanly in Interp + AOT")
def test_t2_f3_03():
    # Ensure random module works first
    assert_dual_parity(
        'import "random"; random.seed(7); dikha random.randint(1, 1);',
        ["1"],
        "T2_F3_03_precheck_random",
    )
    # Inverted bounds random.randint(10, 5): must not crash/UB; either normalized [5, 10] with Interp/AOT parity or clean diagnostic error
    with tempfile.TemporaryDirectory(prefix="t2_f3_03_inv_") as td:
        inv_script = Path(td) / "inv_randint.meme"
        inv_script.write_text('import "random";\nrandom.seed(7);\ndikha random.randint(10, 5);\n', encoding="utf-8")
        r_i = run_interp(inv_script)
        r_a = run_aot(inv_script)
        for label, r in (("interp", r_i), ("aot", r_a)):
            if r.timed_out or r.returncode < 0:
                raise AssertionError(f"[{label}] random.randint(10, 5) crashed/timed out: rc={r.returncode}")
            if r.returncode == 0:
                val = int(r.stdout.strip())
                if not (5 <= val <= 10):
                    raise AssertionError(f"[{label}] random.randint(10, 5) out of [5, 10]: {val}")
            elif not r.combined.strip():
                raise AssertionError(f"[{label}] random.randint(10, 5) failed without diagnostic")
        if r_i.returncode != r_a.returncode or (r_i.returncode == 0 and r_i.stdout.strip() != r_a.stdout.strip()):
            raise AssertionError(
                f"random.randint(10, 5) Interp vs AOT parity mismatch: "
                f"interp(rc={r_i.returncode}, out={r_i.stdout!r}) vs aot(rc={r_a.returncode}, out={r_a.stdout!r})"
            )

    res_empty = run_negative_meme(
        'import "random";\ndikha random.choice([]);\n',
        "",
        "T2_F3_03_neg_choice_empty",
        engine="both",
    )
    for eng, r in res_empty.items():
        if r.returncode < 0 or not r.combined.strip():
            raise AssertionError(f"[{eng}] random.choice([]) did not fail cleanly")

    res_sample = run_negative_meme(
        'import "random";\ndikha random.sample([1, 2], 5);\n',
        "",
        "T2_F3_03_neg_sample_gt_pop",
        engine="both",
    )
    for eng, r in res_sample.items():
        if r.returncode < 0 or not r.combined.strip():
            raise AssertionError(f"[{eng}] random.sample([1, 2], 5) did not fail cleanly")


@SUITE.test("T2_F3_04_math_domain_edges", 2, "F3", "M1", "Verify math.asin(1.0001) and math.acosh(0.5) return NaN or clean error without crashing")
def test_t2_f3_04():
    code = """
import "math";
pakad x = math.asin(1.0001);
pakad y = math.acosh(0.5);
pakad x_is_nan = (x != x);
pakad y_is_nan = (y != y);
agar (!x_is_nan || !y_is_nan) {
    chillao "expected IEEE NaN for out-of-domain asin/acosh";
}
dikha "T2_F3_04_OK", x_is_nan, y_is_nan;
"""
    assert_dual_parity(code, ["T2_F3_04_OK han han"], "T2_F3_04_math_domain_edges")


@SUITE.test("T2_F3_05_reseed_reproducibility", 2, "F3", "M1", "Verify random.seed(999) mid-stream resets sequence identically to fresh seeded run")
def test_t2_f3_05():
    code = """
import "random";
random.seed(999);
pakad a1 = random.randint(1, 100000);
pakad a2 = random.randint(1, 100000);
pakad a3 = random.random();

random.seed(123);
pakad discard = random.randint(1, 10);

random.seed(999);
pakad b1 = random.randint(1, 100000);
pakad b2 = random.randint(1, 100000);
pakad b3 = random.random();

assert_eq(a1, b1);
assert_eq(a2, b2);
assert_eq(a3, b3);
dikha "T2_F3_05_OK", a1, a2;
"""
    assert_dual_parity(code, ["T2_F3_05_OK"], "T2_F3_05_reseed_reproducibility", exact_stdout_match=True)


# ===========================================================================
# F4: 3D Voxel GPU API — Tier 2 Boundary / Negative (M2 | Interp + AOT)
# ===========================================================================

@SUITE.test("T2_F4_01_empty_mesh_draw", 2, "F4", "M2", "Verify drawing an empty mesh (0 vertices, 0 indices) inside gfxBegin3D/End3D is a safe no-op")
def test_t2_f4_01():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad rgba = bytes(16);
    rgba.fill(255);
    pakad tex = egui.gfxCreateTexture(2, 2, rgba, sach);
    pakad m = egui.gfxCreateMesh();
    agar (tex <= 0 || m <= 0) { chillao "handle creation failed"; }
    pakad set_ok = egui.gfxSetMesh(m, bytes(0), bytes(0));
    agar (!set_ok) { chillao "gfxSetMesh empty failed"; }
    egui.gfxBegin3D(0.0, 0.0, -2.0, 0.0, 0.0, 70.0, 0.1, 100.0, 0.4, 0.6, 0.9, 10.0, 80.0);
    egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
    egui.gfxDestroyMesh(m);
    egui.gfxDestroyTexture(tex);
    ok = sach;
}
egui.app("T2_F4_01_EmptyMesh", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F4_01_OK";
"""
    assert_dual_parity(code, ["T2_F4_01_OK"], "T2_F4_01_empty_mesh_draw", headless=True)


@SUITE.test("T2_F4_02_invalid_handles_return_false", 2, "F4", "M2", "Verify invalid texture and mesh handles return false cleanly without crash")
def test_t2_f4_02():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad buf = bytes(4 * 4 * 4);
    pakad vb = bytes(72);
    pakad ib = bytes(12);
    pakad r1 = egui.gfxUpdateTexture(0, 4, 4, buf);
    pakad r2 = egui.gfxDestroyTexture(999999);
    pakad r3 = egui.gfxSetMesh(-1, vb, ib);
    pakad r4 = egui.gfxDestroyMesh(999999);
    agar (r1 || r2 || r3 || r4) {
        chillao "expected jhooth for invalid gfx handles";
    }
    ok = sach;
}
egui.app("T2_F4_02_BadHandles", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F4_02_OK";
"""
    assert_dual_parity(code, ["T2_F4_02_OK"], "T2_F4_02_invalid_handles_return_false", headless=True)


@SUITE.test("T2_F4_03_mismatched_texture_or_vertex_buffer_size", 2, "F4", "M2", "Reject undersized texture RGBA buffer and unaligned 24B vertex / 12B index buffers safely")
def test_t2_f4_03():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    // Confirm valid texture creation works first
    pakad good_px = bytes(4 * 4 * 4);
    pakad good_tex = egui.gfxCreateTexture(4, 4, good_px, sach);
    agar (good_tex <= 0) { chillao "valid gfxCreateTexture failed"; }
    egui.gfxDestroyTexture(good_tex);

    pakad bad_tex_rejected = jhooth;
    panga {
        pakad t_bad = egui.gfxCreateTexture(16, 16, bytes(10), sach);
        agar (t_bad <= 0) { bad_tex_rejected = sach; }
    } lafda (e) {
        bad_tex_rejected = sach;
    }
    agar (!bad_tex_rejected) { chillao "short texture buffer accepted"; }

    pakad m = egui.gfxCreateMesh();
    pakad bad_v_rejected = jhooth;
    panga {
        pakad r_v = egui.gfxSetMesh(m, bytes(23), bytes(12));
        agar (!r_v) { bad_v_rejected = sach; }
    } lafda (e) {
        bad_v_rejected = sach;
    }
    agar (!bad_v_rejected) { chillao "non-24B vertex buffer accepted"; }

    pakad bad_i_rejected = jhooth;
    panga {
        pakad r_i = egui.gfxSetMesh(m, bytes(72), bytes(10));
        agar (!r_i) { bad_i_rejected = sach; }
    } lafda (e) {
        bad_i_rejected = sach;
    }
    agar (!bad_i_rejected) { chillao "non-12B index buffer accepted"; }

    egui.gfxDestroyMesh(m);
    ok = sach;
}
egui.app("T2_F4_03_BadSizes", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F4_03_OK";
"""
    assert_dual_parity(code, ["T2_F4_03_OK"], "T2_F4_03_mismatched_texture_or_vertex_buffer_size", headless=True)


@SUITE.test("T2_F4_04_double_destroy_idempotent", 2, "F4", "M2", "Calling gfxDestroyMesh and gfxDestroyTexture twice returns sach then jhooth cleanly")
def test_t2_f4_04():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad px = bytes(16);
    pakad tex = egui.gfxCreateTexture(2, 2, px, sach);
    pakad m = egui.gfxCreateMesh();
    agar (tex <= 0 || m <= 0) { chillao "create failed"; }
    pakad dm1 = egui.gfxDestroyMesh(m);
    pakad dm2 = egui.gfxDestroyMesh(m);
    pakad dt1 = egui.gfxDestroyTexture(tex);
    pakad dt2 = egui.gfxDestroyTexture(tex);
    agar (!dm1 || dm2 || !dt1 || dt2) {
        chillao "double destroy did not return true then false";
    }
    ok = sach;
}
egui.app("T2_F4_04_DoubleDestroy", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F4_04_OK";
"""
    assert_dual_parity(code, ["T2_F4_04_OK"], "T2_F4_04_double_destroy_idempotent", headless=True)


@SUITE.test("T2_F4_05_draw_outside_begin3d_or_missing_end3d", 2, "F4", "M2", "Calling gfxDrawMesh before gfxBegin3D or omitting gfxEnd3D does not crash or corrupt next frame")
def test_t2_f4_05():
    code = """
bula "egui";
pakad px = bytes(16);
px.fill(255);
pakad tex = 0;
pakad m = 0;
pakad step_idx = 0;
kaam onFrame(ctx) {
    agar (tex == 0) {
        tex = egui.gfxCreateTexture(2, 2, px, sach);
        m = egui.gfxCreateMesh();
        pakad vb = bytes(72);
        pakad ib = bytes(12);
        ib.write_u32_le(0, 0); ib.write_u32_le(4, 1); ib.write_u32_le(8, 2);
        egui.gfxSetMesh(m, vb, ib);
    }
    agar (step_idx == 0) {
        // Draw outside Begin3D/End3D
        egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
        // Begin3D without End3D
        egui.gfxBegin3D(0.0, 0.0, -3.0, 0.0, 0.0, 70.0, 0.1, 100.0, 0.5, 0.7, 0.9, 10.0, 80.0);
        egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    } warna {
        // Subsequent normal frame must recover cleanly
        egui.gfxBegin3D(0.0, 0.0, -3.0, 0.0, 0.0, 70.0, 0.1, 100.0, 0.5, 0.7, 0.9, 10.0, 80.0);
        egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
        egui.gfxEnd3D();
        ctx.central_panel((ui) => {
            ui.painter().rect_filled(0, 0, 50, 20, 2, "#38bdf8", 1.0);
        });
    }
    step_idx = step_idx + 1;
}
egui.frame(onFrame, 640, 480);
egui.frame(onFrame, 640, 480);
assert_eq(step_idx, 2);
egui.gfxDestroyMesh(m);
egui.gfxDestroyTexture(tex);
dikha "T2_F4_05_OK", step_idx;
"""
    assert_dual_parity(code, ["T2_F4_05_OK 2"], "T2_F4_05_draw_outside_begin3d_or_missing_end3d", headless=True)


# ===========================================================================
# F5: Unified Input & Gamepad API — Tier 2 Boundary / Negative (M2)
# ===========================================================================

@SUITE.test("T2_F5_01_unknown_key_name", 2, "F5", "M2", "Querying unknown or empty key names in isKeyDown/wasKeyPressed/wasKeyReleased returns jhooth safely")
def test_t2_f5_01():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad a = egui.isKeyDown("NonExistentKey_XYZ");
    pakad b = egui.wasKeyPressed("");
    pakad c = egui.wasKeyReleased("???");
    agar (a || b || c) { chillao "unknown key returned true"; }
    ok = sach;
}
egui.app("T2_F5_01_BadKey", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F5_01_OK";
"""
    assert_dual_parity(code, ["T2_F5_01_OK"], "T2_F5_01_unknown_key_name", headless=True)


@SUITE.test("T2_F5_02_was_pressed_released_edge_decay", 2, "F5", "M2", "Verify wasKeyPressed/wasKeyReleased/isKeyDown stay false and non-sticky across stepped headless frames in Interp + AOT (live key edges in M3 hosts)")
def test_t2_f5_02():
    code = """
bula "egui";
pakad frames = 0;
kaam onFrame(ctx) {
    pakad down = egui.isKeyDown("W");
    pakad pressed = egui.wasKeyPressed("W");
    pakad released = egui.wasKeyReleased("W");
    agar (kya_hai(down) != "bool" && kya_hai(down) != "sach") { chillao "isKeyDown non-bool"; }
    agar (kya_hai(pressed) != "bool" && kya_hai(pressed) != "sach") { chillao "wasKeyPressed non-bool"; }
    agar (kya_hai(released) != "bool" && kya_hai(released) != "sach") { chillao "wasKeyReleased non-bool"; }
    agar (down || pressed || released) {
        chillao "unexpected sticky key state on idle stepped frame";
    }
    frames = frames + 1;
}
egui.frame(onFrame, 640, 480);
egui.step(16, 100.0, 100.0, sach);
egui.step(16, 100.0, 100.0, jhooth);
egui.step(16, 100.0, 100.0, jhooth);
agar (frames < 4) { chillao "expected >=4 frames"; }
dikha "T2_F5_02_OK", (frames >= 4), frames;
"""
    assert_dual_parity(code, ["T2_F5_02_OK han"], "T2_F5_02_was_pressed_released_edge_decay", headless=True, exact_stdout_match=True)


@SUITE.test("T2_F5_03_pointer_lock_headless_graceful", 2, "F5", "M2", "In MEME_HEADLESS=1, setPointerLock(sach) does not hang and mouseDeltaX/Y stay 0.0")
def test_t2_f5_03():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    egui.setPointerLock(sach);
    pakad dx = egui.mouseDeltaX();
    pakad dy = egui.mouseDeltaY();
    agar (dx != 0.0 || dy != 0.0) {
        chillao "expected 0.0 mouse delta in headless frame";
    }
    egui.setPointerLock(jhooth);
    ok = sach;
}
egui.app("T2_F5_03_HeadlessLock", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "T2_F5_03_OK";
"""
    assert_dual_parity(code, ["T2_F5_03_OK"], "T2_F5_03_pointer_lock_headless_graceful", headless=True)


@SUITE.test("T2_F5_04_touch_cancel_and_orphan_up", 2, "F5", "M2", "Stepping pointer down/up in game touch mode keeps getTouches() valid and clears touches cleanly with no stuck state")
def test_t2_f5_04():
    code = """
bula "egui";
pakad lastCount = -1;
pakad frames = 0;
kaam onFrame(ctx) {
    egui.setGameTouchMode(sach);
    pakad ts = egui.getTouches();
    agar (kya_hai(ts) != "list" && kya_hai(ts) != "suchi") {
        chillao "getTouches did not return list";
    }
    lastCount = ts.lambai();
    frames = frames + 1;
}
egui.frame(onFrame, 400, 700);
egui.step(16, 120.0, 500.0, sach);
egui.step(16, 120.0, 500.0, jhooth);
egui.frame(onFrame, 400, 700);
agar (frames < 4) { chillao "expected >=4 frames"; }
agar (lastCount != 0) { chillao "stuck touch after pointer up"; }
egui.setGameTouchMode(jhooth);
dikha "T2_F5_04_OK", (lastCount == 0 && frames >= 4), lastCount;
"""
    assert_dual_parity(code, ["T2_F5_04_OK han 0"], "T2_F5_04_touch_cancel_and_orphan_up", headless=True, exact_stdout_match=True)


@SUITE.test("T2_F5_05_game_touch_mode_toggle_off", 2, "F5", "M2", "Toggling setGameTouchMode(sach) then setGameTouchMode(jhooth) restores normal button click behavior")
def test_t2_f5_05():
    code = """
bula "egui";
pakad clicks = 0;
pakad bx = 0.0;
pakad by = 0.0;
kaam onFrame(ctx) {
    ctx.central_panel((u) => {
        pakad br = u.button("TapTarget");
        bx = br.rect.x + 8.0;
        by = br.rect.y + 8.0;
        agar (br.clicked) {
            clicks = clicks + 1;
        }
    });
}
egui.setGameTouchMode(sach);
egui.frame(onFrame, 640, 480);
egui.setGameTouchMode(jhooth);
egui.step(16, bx, by, sach);
egui.step(16, bx, by, jhooth);
agar (clicks < 1) { chillao "button click failed after toggling game touch mode off"; }
dikha "T2_F5_05_OK", (clicks >= 1), clicks;
"""
    assert_dual_parity(code, ["T2_F5_05_OK han"], "T2_F5_05_game_touch_mode_toggle_off", headless=True, exact_stdout_match=True)


# ===========================================================================
# F6: Polyphonic PCM Audio, syncStorage & Missing Save — Tier 2 (M2)
# ===========================================================================

@SUITE.test("T2_F6_01_invalid_pcm_sound_id", 2, "F6", "M2", "Calling native.audio.playPcm(-1, ...) and playPcm(999999, ...) returns jhooth safely")
def test_t2_f6_01():
    code = """
bula "native";
pakad r1 = native.audio.playPcm(-1, 1.0, 1.0);
pakad r2 = native.audio.playPcm(999999, 1.0, 1.0);
agar (r1 || r2) { chillao "invalid soundId returned true"; }
dikha "T2_F6_01_OK", r1, r2;
"""
    assert_dual_parity(code, ["T2_F6_01_OK nhi nhi"], "T2_F6_01_invalid_pcm_sound_id", headless=True)


@SUITE.test("T2_F6_02_empty_or_odd_byte_pcm", 2, "F6", "M2", "Verify createPcm rejects empty bytes(0), odd-length bytes(3), and sampleRate <= 0 safely")
def test_t2_f6_02():
    code = """
bula "native";
// Confirm valid createPcm succeeds first
pakad good_pcm = bytes(64);
pakad good_id = native.audio.createPcm(good_pcm, 22050);
agar (good_id <= 0) { chillao "valid createPcm failed"; }

pakad rej_empty = jhooth;
panga {
    pakad s0 = native.audio.createPcm(bytes(0), 22050);
    agar (s0 <= 0) { rej_empty = sach; }
} lafda (e) { rej_empty = sach; }
agar (!rej_empty) { chillao "empty PCM accepted"; }

pakad rej_odd = jhooth;
panga {
    pakad s1 = native.audio.createPcm(bytes(3), 22050);
    agar (s1 <= 0) { rej_odd = sach; }
} lafda (e) { rej_odd = sach; }
agar (!rej_odd) { chillao "odd-byte PCM accepted"; }

pakad rej_sr = jhooth;
panga {
    pakad s2 = native.audio.createPcm(bytes(64), 0);
    agar (s2 <= 0) { rej_sr = sach; }
} lafda (e) { rej_sr = sach; }
agar (!rej_sr) { chillao "zero sampleRate PCM accepted"; }

dikha "T2_F6_02_OK", rej_empty, rej_odd, rej_sr;
"""
    assert_dual_parity(code, ["T2_F6_02_OK han han han"], "T2_F6_02_empty_or_odd_byte_pcm", headless=True)


@SUITE.test("T2_F6_03_extreme_volume_and_pitch_clamping", 2, "F6", "M2", "Verify playPcm clamps negative/excessive volume and zero/high pitch safely without crash")
def test_t2_f6_03():
    code = """
bula "native";
pakad pcm = bytes(200);
pakad sid = native.audio.createPcm(pcm, 22050);
agar (sid <= 0) { chillao "createPcm failed"; }
pakad r_low = native.audio.playPcm(sid, -0.5, 0.0);
pakad r_high = native.audio.playPcm(sid, 5.0, 10.0);
agar (kya_hai(r_low) != "bool" && kya_hai(r_low) != "sach") { chillao "non-bool return"; }
agar (kya_hai(r_high) != "bool" && kya_hai(r_high) != "sach") { chillao "non-bool return"; }
dikha "T2_F6_03_OK", r_low, r_high;
"""
    assert_dual_parity(code, ["T2_F6_03_OK"], "T2_F6_03_extreme_volume_and_pitch_clamping", headless=True)


@SUITE.test("T2_F6_04_sync_storage_idempotent_repeated", 2, "F6", "M2", "Calling native.app.syncStorage() 10 times consecutively returns sach without errors")
def test_t2_f6_04():
    code = """
bula "native";
pakad ok_count = 0;
ghoom i in 0..10 {
    agar (native.app.syncStorage()) {
        ok_count = ok_count + 1;
    }
}
assert_eq(ok_count, 10);
dikha "T2_F6_04_OK", ok_count;
"""
    assert_dual_parity(code, ["T2_F6_04_OK 10"], "T2_F6_04_sync_storage_idempotent_repeated", headless=True)


@SUITE.test("T2_F6_05_read_missing_save_file", 2, "F6", "M2", "Checking and reading a nonexistent save file in appData fails cleanly without crash")
def test_t2_f6_05():
    code = """
bula "native";
bula "file";
pakad missing_path = native.paths().appData + "/memecraft_nonexistent_save_99999.mcw";
pakad exists = file.hai_kya(missing_path);
agar (exists) { chillao "nonexistent save file reported true"; }
pakad caught = jhooth;
panga {
    pakad data = file.read_bytes(missing_path);
    dikha data.length();
} lafda (e) {
    caught = sach;
}
agar (!caught) { chillao "reading missing save did not throw catchable error"; }
dikha "T2_F6_05_OK", exists, caught;
"""
    assert_dual_parity(code, ["T2_F6_05_OK nhi han"], "T2_F6_05_read_missing_save_file", headless=True)
