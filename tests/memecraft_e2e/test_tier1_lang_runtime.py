#!/usr/bin/env python3
"""
Tier 1 E2E Tests: Features F1-F6 (M1 Language/Stdlib & M2 3D/Input/Audio Runtime)
================================================================================
30 happy-path opaque-box tests (5 per feature for F1..F6).
All checks execute real MEMElang programs via `./meme` (Interpreter) and
`./meme compile` (AOT C++20) using `harness.py`.
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
from pathlib import Path

from harness import (
    MEMECRAFT_DIR,
    PROJECT_ROOT,
    TestSuite,
    assert_dual_parity,
    run_aot,
    run_interp,
)

SUITE = TestSuite("tier1_lang_runtime")


def get_tests():
    return list(SUITE.cases)


# ===========================================================================
# F1: Bitwise Operators (M1 | Interpreter + AOT)
# ===========================================================================

@SUITE.test("T1_F1_01_bit_and_or_xor", 1, "F1", "M1", "Evaluate &, |, ^ operators with exact parity against band/bor/bxor in Interp + AOT")
def test_t1_f1_01():
    code = """
pakad a = 0b11001010;
pakad b = 0b10101100;
pakad c_and = a & b;
pakad c_or  = a | b;
pakad c_xor = a ^ b;
assert_eq(c_and, band(a, b));
assert_eq(c_or, bor(a, b));
assert_eq(c_xor, bxor(a, b));
assert_eq(c_and, 136);
assert_eq(c_or, 238);
assert_eq(c_xor, 102);
dikha "F1_01_OK", c_and, c_or, c_xor;
"""
    assert_dual_parity(code, ["F1_01_OK 136 238 102"], "T1_F1_01_bit_and_or_xor")


@SUITE.test("T1_F1_02_bit_not_and_shifts", 1, "F1", "M1", "Evaluate ~, <<, >> operators across Interpreter and AOT")
def test_t1_f1_02():
    code = """
pakad n0 = ~0;
pakad nm1 = ~(-1);
pakad s_left = 1 << 10;
pakad s_right = 1024 >> 4;
assert_eq(n0, -1);
assert_eq(nm1, 0);
assert_eq(s_left, 1024);
assert_eq(s_right, 64);
dikha "F1_02_OK", n0, nm1, s_left, s_right;
"""
    assert_dual_parity(code, ["F1_02_OK -1 0 1024 64"], "T1_F1_02_bit_not_and_shifts")


@SUITE.test("T1_F1_03_compound_assigns", 1, "F1", "M1", "Mutate variables sequentially with &=, |=, ^=, <<=, >>= in Interp + AOT")
def test_t1_f1_03():
    code = """
pakad badal x = 0xFF;
x &= 0x3C;
pakad r1 = x;
x |= 0x03;
pakad r2 = x;
x ^= 0x0F;
pakad r3 = x;
x <<= 2;
pakad r4 = x;
x >>= 3;
pakad r5 = x;
assert_eq(r1, 60);
assert_eq(r2, 63);
assert_eq(r3, 48);
assert_eq(r4, 192);
assert_eq(r5, 24);
dikha "F1_03_OK", r1, r2, r3, r4, r5;
"""
    assert_dual_parity(code, ["F1_03_OK 60 63 48 192 24"], "T1_F1_03_compound_assigns")


@SUITE.test("T1_F1_04_context_sensitive_amp_address_of", 1, "F1", "M1", "Combine prefix &x address-of and infix & bitwise AND in the same expression")
def test_t1_f1_04():
    code = """
pakad badal val = 0x12AB;
pakad ptr_v = &val;
pakad low_byte = (*(&val)) & 0xFF;
assert_eq(low_byte, 171);
*ptr_v = 0x34CD;
pakad high_nibble = ((*ptr_v) >> 8) & 0xFF;
assert_eq(high_nibble, 52);
assert_eq(val & 0xFF, 205);
dikha "F1_04_OK", low_byte, high_nibble, (val & 0xFF);
"""
    assert_dual_parity(code, ["F1_04_OK 171 52 205"], "T1_F1_04_context_sensitive_amp_address_of")


@SUITE.test("T1_F1_05_operator_precedence_and_chaining", 1, "F1", "M1", "Verify bitwise precedence (& > ^ > |, additive > shift) and voxel nibble packing")
def test_t1_f1_05():
    code = """
pakad a = 0b1000;
pakad b = 0b0100;
pakad c = 0b0000;
pakad p1 = (a | b) & c;
pakad p2 = a | b & c;
pakad p3 = 1 << 2 + 1;
pakad sky = 13;
pakad blk = 27;
pakad packed = (sky << 4) | (blk & 0x0F);
pakad unpacked_sky = (packed >> 4) & 0x0F;
pakad unpacked_blk = packed & 0x0F;
assert_eq(p1, 0);
assert_eq(p2, 8);
assert_eq(p3, 8);
assert_eq(packed, 219);
assert_eq(unpacked_sky, 13);
assert_eq(unpacked_blk, 11);
dikha "F1_05_OK", p1, p2, p3, packed, unpacked_sky, unpacked_blk;
"""
    assert_dual_parity(code, ["F1_05_OK 0 8 8 219 13 11"], "T1_F1_05_operator_precedence_and_chaining")


# ===========================================================================
# F2: Numeric Precision & MemeBytes Packing (M1 | Interpreter + AOT)
# ===========================================================================

@SUITE.test("T1_F2_01_int32_float32_byte_precision", 1, "F2", "M1", "Preserve int32, float32, and byte types across arithmetic in Interp + AOT")
def test_t1_f2_01():
    code = """
pakad i_sum = int32(10) + int32(20);
pakad f_prod = 1.5f * 2.5f;
pakad b_sum = 10b + 20b;
assert_eq(kya_hai(i_sum), "int32");
assert_eq(kya_hai(f_prod), "float32");
assert_eq(kya_hai(b_sum), "byte");
assert_eq(i_sum, 30);
assert_eq(f_prod, 3.75f);
assert_eq(b_sum, 30);
dikha "F2_01_OK", kya_hai(i_sum), i_sum, kya_hai(f_prod), f_prod, kya_hai(b_sum), b_sum;
"""
    assert_dual_parity(code, ["F2_01_OK int32 30 float32 3.75 byte 30"], "T1_F2_01_int32_float32_byte_precision")


@SUITE.test("T1_F2_02_widening_lattice", 1, "F2", "M1", "Verify numeric widening lattice byte->int32->int and float32->float in Interp + AOT")
def test_t1_f2_02():
    code = """
pakad w1 = 10b + int32(20);
pakad w2 = int32(10) + 20;
pakad w3 = 1.5f + 2.5;
assert_eq(kya_hai(w1), "int32");
assert_eq(kya_hai(w2), "int");
assert_eq(kya_hai(w3), "float");
assert_eq(w1, 30);
assert_eq(w2, 30);
assert_eq(w3, 4.0);
dikha "F2_02_OK", kya_hai(w1), kya_hai(w2), kya_hai(w3), w1, w2;
"""
    assert_dual_parity(code, ["F2_02_OK int32 int float 30 30"], "T1_F2_02_widening_lattice")


@SUITE.test("T1_F2_03_bytes_f32_le_roundtrip", 1, "F2", "M1", "Verify write_f32_le, push_f32_le, read_f32_le, and exact IEEE-754 LE bytes")
def test_t1_f2_03():
    # -12.5f IEEE-754 LE: struct.pack('<f', -12.5) == b'\x00\x00\x48\xc1' -> [0, 0, 72, 193]
    code = """
pakad b = bytes(4);
b.write_f32_le(0, -12.5);
b.push_f32_le(3.25);
assert_eq(b.length(), 8);
assert_eq(b[0], 0);
assert_eq(b[1], 0);
assert_eq(b[2], 72);
assert_eq(b[3], 193);
pakad r0 = b.read_f32_le(0);
pakad r1 = b.read_f32_le(4);
assert_eq(r0, -12.5);
assert_eq(r1, 3.25);
dikha "F2_03_OK", r0, r1, b[0], b[1], b[2], b[3];
"""
    assert_dual_parity(code, ["F2_03_OK -12.5 3.25 0 0 72 193"], "T1_F2_03_bytes_f32_le_roundtrip")


@SUITE.test("T1_F2_04_bytes_push_u32_u16_le_and_reserve", 1, "F2", "M1", "Verify bytes.reserve, push_u16_le, and push_u32_le LE byte order")
def test_t1_f2_04():
    code = """
pakad b = bytes(0);
b.reserve(2400);
b.push_u16_le(0x1234);
b.push_u32_le(0xDEADBEEF);
assert_eq(b.length(), 6);
assert_eq(b[0], 0x34);
assert_eq(b[1], 0x12);
assert_eq(b[2], 0xEF);
assert_eq(b[3], 0xBE);
assert_eq(b[4], 0xAD);
assert_eq(b[5], 0xDE);
assert_eq(b.read_u16_le(0), 0x1234);
assert_eq(b.read_u32_le(2), 0xDEADBEEF);
dikha "F2_04_OK", b.length(), b.read_u16_le(0), b.read_u32_le(2);
"""
    assert_dual_parity(code, ["F2_04_OK 6 4660 3735928559"], "T1_F2_04_bytes_push_u32_u16_le_and_reserve")


@SUITE.test("T1_F2_05_bytes_fill_and_clear", 1, "F2", "M1", "Verify bytes.fill(val) and bytes.clear() reuse across Interp + AOT")
def test_t1_f2_05():
    code = """
pakad b = bytes(16);
b.fill(7);
assert_eq(b.length(), 16);
pakad all_seven = sach;
ghoom i in 0..16 {
    agar (b[i] != 7) {
        all_seven = jhooth;
    }
}
assert_eq(all_seven, sach);
b.clear();
assert_eq(b.length(), 0);
b.push_u32_le(0x01020304);
assert_eq(b.length(), 4);
assert_eq(b.read_u32_le(0), 0x01020304);
dikha "F2_05_OK", all_seven, b.length(), b.read_u32_le(0);
"""
    assert_dual_parity(code, ["F2_05_OK han 4 16909060"], "T1_F2_05_bytes_fill_and_clear")


# ===========================================================================
# F3: AOT RandomModule & Full MathModule / hisab Parity (M1 | Interp + AOT)
# ===========================================================================

@SUITE.test("T1_F3_01_random_seed_parity", 1, "F3", "M1", "Verify deterministic random.seed(1337) sequence parity across Interpreter and AOT")
def test_t1_f3_01():
    code = """
import "random";
random.seed(1337);
ghoom i in 0..10 {
    pakad r = random.random();
    pakad ri = random.randint(1, 100);
    pakad ru = random.uniform(-5.0, 5.0);
    agar (r < 0.0 || r >= 1.0) { chillao "random out of range"; }
    agar (ri < 1 || ri > 100) { chillao "randint out of range"; }
    agar (ru < -5.0 || ru > 5.0) { chillao "uniform out of range"; }
    dikha i, ri;
}
dikha "F3_01_OK";
"""
    assert_dual_parity(code, ["F3_01_OK"], "T1_F3_01_random_seed_parity", exact_stdout_match=True)


@SUITE.test("T1_F3_02_random_collection_ops", 1, "F3", "M1", "Verify random.choice, random.shuffle, and random.sample in Interp + AOT")
def test_t1_f3_02():
    code = """
import "random";
random.seed(4242);
pakad arr = [10, 20, 30, 40, 50];
pakad picked = random.choice(arr);
pakad found_picked = jhooth;
ghoom x mein arr {
    agar (x == picked) { found_picked = sach; }
}
agar (!found_picked) { chillao "choice element missing"; }

pakad shuf = random.shuffle([10, 20, 30, 40, 50]);
agar (shuf.lambai() != 5) { chillao "shuffle wrong length"; }
pakad sum_shuf = 0;
ghoom x mein shuf { sum_shuf = sum_shuf + x; }
assert_eq(sum_shuf, 150);

pakad samp = random.sample(arr, 3);
assert_eq(samp.lambai(), 3);
agar (samp[0] == samp[1] || samp[1] == samp[2] || samp[0] == samp[2]) {
    chillao "sample produced duplicate elements";
}
dikha "F3_02_OK", picked, sum_shuf, samp.lambai();
"""
    assert_dual_parity(code, ["F3_02_OK"], "T1_F3_02_random_collection_ops", exact_stdout_match=True)


@SUITE.test("T1_F3_03_math_trig_inverse_hyperbolic", 1, "F3", "M1", "Verify math.asin/acos/atan/atan2/asinh/acosh/atanh match IEEE values within 1e-9")
def test_t1_f3_03():
    code = """
import "math";
kaam near(a, b, tol) {
    pakad d = a - b;
    agar (d < 0.0) { d = -d; }
    ye_le d <= tol;
}
agar (!near(math.asin(0.5), 0.5235987755982989, 0.000000001)) { chillao "asin mismatch"; }
agar (!near(math.acos(0.5), 1.0471975511965979, 0.000000001)) { chillao "acos mismatch"; }
agar (!near(math.atan(1.0), 0.7853981633974483, 0.000000001)) { chillao "atan mismatch"; }
agar (!near(math.atan2(1.0, -1.0), 2.356194490192345, 0.000000001)) { chillao "atan2 mismatch"; }
agar (!near(math.asinh(1.0), 0.881373587019543, 0.000000001)) { chillao "asinh mismatch"; }
agar (!near(math.acosh(2.0), 1.3169578969248166, 0.000000001)) { chillao "acosh mismatch"; }
agar (!near(math.atanh(0.5), 0.5493061443340548, 0.000000001)) { chillao "atanh mismatch"; }
dikha "F3_03_OK";
"""
    assert_dual_parity(code, ["F3_03_OK"], "T1_F3_03_math_trig_inverse_hyperbolic")


@SUITE.test("T1_F3_04_math_round_clamp_cbrt_hypot_angles", 1, "F3", "M1", "Verify math.cbrt, round, trunc, min, max, clamp, hypot, radians, degrees")
def test_t1_f3_04():
    code = """
import "math";
kaam near(a, b, tol) {
    pakad d = a - b;
    agar (d < 0.0) { d = -d; }
    ye_le d <= tol;
}
agar (!near(math.cbrt(27.0), 3.0, 0.000000001)) { chillao "cbrt mismatch"; }
agar (!near(math.round(2.6), 3.0, 0.000000001)) { chillao "round mismatch"; }
agar (!near(math.trunc(-2.9), -2.0, 0.000000001)) { chillao "trunc mismatch"; }
assert_eq(math.min(3, 7), 3);
assert_eq(math.max(3, 7), 7);
agar (!near(math.clamp(15, 0, 10), 10.0, 0.000000001)) { chillao "clamp mismatch"; }
agar (!near(math.hypot(3, 4), 5.0, 0.000000001)) { chillao "hypot mismatch"; }
agar (!near(math.degrees(math.radians(180.0)), 180.0, 0.000000001)) { chillao "deg/rad mismatch"; }
dikha "F3_04_OK", math.min(3, 7), math.max(3, 7);
"""
    assert_dual_parity(code, ["F3_04_OK 3 7"], "T1_F3_04_math_round_clamp_cbrt_hypot_angles")


@SUITE.test("T1_F3_05_hisab_and_hinglish_aliases", 1, "F3", "M1", "Verify hisab math alias and Hinglish random aliases (beej/tukka_num/chun/phent/namoona)")
def test_t1_f3_05():
    code = """
bula "hisab";
bula "random";
kaam near(a, b, tol) {
    pakad d = a - b;
    agar (d < 0.0) { d = -d; }
    ye_le d <= tol;
}
agar (!near(hisab.sin(0.0), 0.0, 0.000000001)) { chillao "hisab.sin mismatch"; }
agar (!near(hisab.atan2(1.0, 1.0), 0.7853981633974483, 0.000001)) { chillao "hisab.atan2 mismatch"; }
agar (!near(hisab.clamp(15, 0, 10), 10.0, 0.000000001)) { chillao "hisab.clamp mismatch"; }
agar (!near(hisab.round(2.6), 3.0, 0.000000001)) { chillao "hisab.round mismatch"; }

random.beej(42);
pakad n = random.tukka_num(1, 6);
agar (n < 1 || n > 6) { chillao "tukka_num out of range"; }
pakad c = random.chun([10, 20, 30]);
agar (c != 10 && c != 20 && c != 30) { chillao "chun invalid"; }
pakad ph = random.phent([1, 2, 3, 4]);
assert_eq(ph.lambai(), 4);
pakad nm = random.namoona([1, 2, 3, 4, 5], 2);
assert_eq(nm.lambai(), 2);
dikha "F3_05_OK", n, c, ph.lambai(), nm.lambai();
"""
    assert_dual_parity(code, ["F3_05_OK"], "T1_F3_05_hisab_and_hinglish_aliases", exact_stdout_match=True)


# ===========================================================================
# F4: 3D Voxel GPU API (egui.gfx* & Contract 1) (M2 | Interp + AOT)
# ===========================================================================

@SUITE.test("T1_F4_01_texture_lifecycle", 1, "F4", "M2", "Verify egui.gfxCreateTexture, gfxUpdateTexture, and gfxDestroyTexture lifecycle in Interp + AOT")
def test_t1_f4_01():
    code = """
bula "egui";
pakad done = jhooth;
kaam onFrame(ctx) {
    agar (!done) {
        pakad rgba = bytes(16 * 16 * 4);
        rgba.fill(200);
        pakad tex = egui.gfxCreateTexture(16, 16, rgba, sach);
        agar (tex <= 0) { chillao "gfxCreateTexture returned <= 0"; }
        pakad rgba2 = bytes(16 * 16 * 4);
        rgba2.fill(128);
        pakad upd = egui.gfxUpdateTexture(tex, 16, 16, rgba2);
        agar (!upd) { chillao "gfxUpdateTexture failed"; }
        pakad del = egui.gfxDestroyTexture(tex);
        agar (!del) { chillao "gfxDestroyTexture failed"; }
        done = sach;
        dikha "F4_01_OK";
    }
}
egui.app("F4_01_Tex", onFrame);
agar (!done) { chillao "Frame did not run"; }
"""
    assert_dual_parity(code, ["F4_01_OK"], "T1_F4_01_texture_lifecycle", headless=True)


@SUITE.test("T1_F4_02_mesh_lifecycle_24b_vertex", 1, "F4", "M2", "Pack 24-byte Gfx3dVertex quad and verify gfxCreateMesh/SetMesh/DestroyMesh in Interp + AOT")
def test_t1_f4_02():
    code = """
bula "egui";
kaam pushVert(buf, x, y, z, u, v, rgba) {
    buf.push_f32_le(x);
    buf.push_f32_le(y);
    buf.push_f32_le(z);
    buf.push_f32_le(u);
    buf.push_f32_le(v);
    buf.push_u32_le(rgba);
}
pakad done = jhooth;
kaam onFrame(ctx) {
    agar (!done) {
        pakad vb = bytes(0);
        vb.reserve(96);
        pushVert(vb, 0.0, 0.0, 0.0, 0.0, 0.0, 0xFFFFFFFF);
        pushVert(vb, 1.0, 0.0, 0.0, 1.0, 0.0, 0xFFFFFFFF);
        pushVert(vb, 1.0, 1.0, 0.0, 1.0, 1.0, 0xFFFFFFFF);
        pushVert(vb, 0.0, 1.0, 0.0, 0.0, 1.0, 0xFFFFFFFF);
        assert_eq(vb.length(), 96);

        pakad ib = bytes(0);
        ib.reserve(24);
        ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
        ib.push_u32_le(0); ib.push_u32_le(2); ib.push_u32_le(3);
        assert_eq(ib.length(), 24);

        pakad m = egui.gfxCreateMesh();
        agar (m <= 0) { chillao "gfxCreateMesh returned <= 0"; }
        pakad ok_set = egui.gfxSetMesh(m, vb, ib);
        agar (!ok_set) { chillao "gfxSetMesh failed"; }
        pakad ok_del = egui.gfxDestroyMesh(m);
        agar (!ok_del) { chillao "gfxDestroyMesh failed"; }
        done = sach;
        dikha "F4_02_OK", vb.length(), ib.length();
    }
}
egui.app("F4_02_Mesh", onFrame);
agar (!done) { chillao "Frame did not run"; }
"""
    assert_dual_parity(code, ["F4_02_OK 96 24"], "T1_F4_02_mesh_lifecycle_24b_vertex", headless=True)


@SUITE.test("T1_F4_03_begin_draw_end_3d_passes", 1, "F4", "M2", "Submit opaque/cutout/translucent 3D meshes followed by 2D HUD overlay inside egui.app")
def test_t1_f4_03():
    code = """
bula "egui";
kaam makeTri() {
    pakad vb = bytes(0);
    vb.reserve(72);
    vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(0xFFFFFFFF);
    vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(0xFFFFFFFF);
    vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(0xFFFFFFFF);
    pakad ib = bytes(0);
    ib.push_u32_le(0); ib.push_u32_le(1); ib.push_u32_le(2);
    pakad m = egui.gfxCreateMesh();
    egui.gfxSetMesh(m, vb, ib);
    ye_le m;
}
pakad done = jhooth;
kaam onFrame(ctx) {
    pakad rgba = bytes(4 * 4 * 4);
    rgba.fill(255);
    pakad tex = egui.gfxCreateTexture(4, 4, rgba, sach);
    pakad m1 = makeTri();
    pakad m2 = makeTri();
    pakad m3 = makeTri();
    egui.gfxBegin3D(0.0, 2.0, -5.0, 0.0, 0.0, 70.0, 0.1, 160.0, 0.5, 0.7, 0.95, 40.0, 120.0);
    egui.gfxDrawMesh(m1, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxDrawMesh(m2, tex, 2.0, 0.0, 0.0, 0.5, 1.0, 1);
    egui.gfxDrawMesh(m3, tex, 4.0, 0.0, 0.0, 0.0, 1.0, 2);
    egui.gfxEnd3D();
    ctx.central_panel((ui) => {
        pakad p = ui.painter();
        p.rect_filled(10, 10, 120, 30, 4, "#0f172a", 0.8);
    });
    egui.gfxDestroyMesh(m1);
    egui.gfxDestroyMesh(m2);
    egui.gfxDestroyMesh(m3);
    egui.gfxDestroyTexture(tex);
    done = sach;
    dikha "F4_03_OK";
}
egui.app("F4_03_Passes", onFrame);
agar (!done) { chillao "Frame did not run"; }
"""
    assert_dual_parity(code, ["F4_03_OK"], "T1_F4_03_begin_draw_end_3d_passes", headless=True)


@SUITE.test("T1_F4_04_dynamic_mesh_rebuild_reuse", 1, "F4", "M2", "Rebuild retained mesh across multiple frames with gfxSetMesh without handle leaks")
def test_t1_f4_04():
    code = """
bula "egui";
pakad rgba = bytes(16);
rgba.fill(255);
pakad tex = 0;
pakad mesh = 0;
pakad frameCount = 0;
kaam onFrame(ctx) {
    agar (tex == 0) {
        tex = egui.gfxCreateTexture(2, 2, rgba, sach);
        mesh = egui.gfxCreateMesh();
    }
    pakad vb = bytes(0);
    pakad ib = bytes(0);
    pakad count = frameCount + 1;
    ghoom k in 0..count {
        pakad x0 = k * 1.0;
        vb.push_f32_le(x0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_u32_le(0xFFFFFFFF);
        vb.push_f32_le(x0 + 1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_u32_le(0xFFFFFFFF);
        vb.push_f32_le(x0); vb.push_f32_le(1.0); vb.push_f32_le(0.0); vb.push_f32_le(0.0); vb.push_f32_le(1.0); vb.push_u32_le(0xFFFFFFFF);
        pakad base = k * 3;
        ib.push_u32_le(base); ib.push_u32_le(base + 1); ib.push_u32_le(base + 2);
    }
    agar (!egui.gfxSetMesh(mesh, vb, ib)) { chillao "gfxSetMesh rebuild failed"; }
    egui.gfxBegin3D(0.0, 0.0, -4.0, 0.0, 0.0, 65.0, 0.1, 100.0, 0.4, 0.6, 0.9, 20.0, 80.0);
    egui.gfxDrawMesh(mesh, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
    frameCount = frameCount + 1;
}
egui.frame(onFrame, 640, 480);
egui.frame(onFrame, 640, 480);
egui.frame(onFrame, 640, 480);
assert_eq(frameCount, 3);
agar (!egui.gfxDestroyMesh(mesh)) { chillao "destroy mesh failed"; }
agar (!egui.gfxDestroyTexture(tex)) { chillao "destroy tex failed"; }
dikha "F4_04_OK", frameCount;
"""
    assert_dual_parity(code, ["F4_04_OK 3"], "T1_F4_04_dynamic_mesh_rebuild_reuse", headless=True)


@SUITE.test("T1_F4_05_nearest_vs_linear_and_fog_params", 1, "F4", "M2", "Create nearest and linear filtered textures and vary fov/near/far/fog in gfxBegin3D")
def test_t1_f4_05():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad px = bytes(8 * 8 * 4);
    px.fill(180);
    pakad t_near = egui.gfxCreateTexture(8, 8, px, sach);
    pakad t_lin  = egui.gfxCreateTexture(8, 8, px, jhooth);
    agar (t_near <= 0 || t_lin <= 0) { chillao "texture creation failed"; }
    pakad vb = bytes(72);
    pakad ib = bytes(12);
    ib.write_u32_le(0, 0); ib.write_u32_le(4, 1); ib.write_u32_le(8, 2);
    pakad m = egui.gfxCreateMesh();
    egui.gfxSetMesh(m, vb, ib);
    egui.gfxBegin3D(1.0, 64.0, 1.0, 1.57, -0.25, 90.0, 0.05, 256.0, 0.2, 0.3, 0.5, 32.0, 128.0);
    egui.gfxDrawMesh(m, t_near, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxDrawMesh(m, t_lin, 1.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
    egui.gfxDestroyMesh(m);
    egui.gfxDestroyTexture(t_near);
    egui.gfxDestroyTexture(t_lin);
    ok = sach;
}
egui.app("F4_05_FilterFog", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "F4_05_OK";
"""
    assert_dual_parity(code, ["F4_05_OK"], "T1_F4_05_nearest_vs_linear_and_fog_params", headless=True)


# ===========================================================================
# F5: Unified Input & Gamepad API (egui.* & Contract 2) (M2 | Interp + AOT)
# ===========================================================================

@SUITE.test("T1_F5_01_keyboard_state_api", 1, "F5", "M2", "Query isKeyDown, wasKeyPressed, wasKeyReleased across all canonical key names")
def test_t1_f5_01():
    code = """
bula "egui";
pakad keys = [
    "W", "A", "S", "D", "Space", "Shift", "Control", "Escape", "Tab",
    "E", "Q", "F3", "F5", "M",
    "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "Up", "Down", "Left", "Right"
];
pakad checked = 0;
kaam onFrame(ctx) {
    ghoom k mein keys {
        pakad d = egui.isKeyDown(k);
        pakad p = egui.wasKeyPressed(k);
        pakad r = egui.wasKeyReleased(k);
        agar (kya_hai(d) != "bool" && kya_hai(d) != "sach") { chillao "isKeyDown non-bool"; }
        agar (d || p || r) { chillao "idle key reported active: " + k; }
        checked = checked + 1;
    }
}
egui.app("F5_01_Keys", onFrame);
assert_eq(checked, 27);
dikha "F5_01_OK", checked;
"""
    assert_dual_parity(code, ["F5_01_OK 27"], "T1_F5_01_keyboard_state_api", headless=True)


@SUITE.test("T1_F5_02_pointer_lock_and_mouse_delta", 1, "F5", "M2", "Verify setPointerLock, isPointerLocked, mouseDeltaX, mouseDeltaY in Interp + AOT")
def test_t1_f5_02():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    pakad r_on = egui.setPointerLock(sach);
    pakad st = egui.isPointerLocked();
    pakad dx = egui.mouseDeltaX();
    pakad dy = egui.mouseDeltaY();
    pakad r_off = egui.setPointerLock(jhooth);
    agar (kya_hai(r_on) != "bool" && kya_hai(r_on) != "sach") { chillao "setPointerLock non-bool"; }
    agar (kya_hai(st) != "bool" && kya_hai(st) != "sach") { chillao "isPointerLocked non-bool"; }
    agar (kya_hai(r_off) != "bool" && kya_hai(r_off) != "sach") { chillao "setPointerLock off non-bool"; }
    agar (dx != dx || dy != dy) { chillao "NaN mouse delta"; }
    ok = sach;
}
egui.app("F5_02_PtrLock", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "F5_02_OK";
"""
    assert_dual_parity(code, ["F5_02_OK"], "T1_F5_02_pointer_lock_and_mouse_delta", headless=True)


@SUITE.test("T1_F5_03_touch_mode_and_get_touches", 1, "F5", "M2", "Verify setGameTouchMode(sach) and getTouches() list contract in Interp + AOT")
def test_t1_f5_03():
    code = """
bula "egui";
pakad ok = jhooth;
kaam onFrame(ctx) {
    egui.setGameTouchMode(sach);
    pakad touches = egui.getTouches();
    agar (touches.lambai() != 0) {
        chillao "expected 0 touches at idle headless frame";
    }
    egui.setGameTouchMode(jhooth);
    ok = sach;
}
egui.app("F5_03_Touch", onFrame);
agar (!ok) { chillao "Frame did not run"; }
dikha "F5_03_OK";
"""
    assert_dual_parity(code, ["F5_03_OK"], "T1_F5_03_touch_mode_and_get_touches", headless=True)


@SUITE.test("T1_F5_04_get_gamepads_schema", 1, "F5", "M2", "Verify egui.getGamepads() returns a valid list and validates {id, connected, axes, buttons} schema in Interp + AOT")
def test_t1_f5_04():
    code = """
bula "egui";
pakad ok = jhooth;
pakad count = -1;
kaam onFrame(ctx) {
    pakad gps = egui.getGamepads();
    agar (kya_hai(gps) != "list" && kya_hai(gps) != "suchi") {
        chillao "getGamepads did not return list";
    }
    pakad n = gps.lambai();
    ghoom gp mein gps {
        pakad gid = gp["id"];
        pakad gconn = gp["connected"];
        pakad gaxes = gp["axes"];
        pakad gbtns = gp["buttons"];
        agar (gid < 0) { chillao "negative gamepad id"; }
        agar (kya_hai(gconn) != "bool" && kya_hai(gconn) != "sach") { chillao "connected non-bool"; }
        agar (gaxes.lambai() < 0 || gbtns.lambai() < 0) { chillao "invalid axes/buttons"; }
    }
    count = n;
    ok = sach;
}
egui.app("F5_04_Gamepad", onFrame);
agar (!ok || count < 0) { chillao "Frame or gamepad list check failed"; }
dikha "F5_04_OK", (ok && count >= 0), count;
"""
    assert_dual_parity(code, ["F5_04_OK han"], "T1_F5_04_get_gamepads_schema", headless=True, exact_stdout_match=True)


@SUITE.test("T1_F5_05_multi_touch_simultaneous_tracking", 1, "F5", "M2", "Verify setGameTouchMode(sach), stepped >6px drag & tap interaction, and getTouches() contract in Interp + AOT (multi-touch host delivery in M3)")
def test_t1_f5_05():
    code = """
bula "egui";
pakad seenFrames = 0;
pakad tapped = 0;
pakad bx = 0.0;
pakad by = 0.0;
kaam onFrame(ctx) {
    egui.setGameTouchMode(sach);
    ctx.central_panel((u) => {
        pakad br = u.button("TouchAction");
        bx = br.rect.x + 8.0;
        by = br.rect.y + 8.0;
        agar (br.clicked) {
            tapped = tapped + 1;
        }
    });
    pakad ts = egui.getTouches();
    agar (kya_hai(ts) != "list" && kya_hai(ts) != "suchi") {
        chillao "getTouches did not return list";
    }
    ghoom t mein ts {
        pakad tid = t["id"];
        pakad tx = t["x"];
        pakad ty = t["y"];
        pakad tdx = t["dx"];
        pakad tdy = t["dy"];
        pakad ph = t["phase"];
        agar (tid < 0 || tx != tx || ty != ty || tdx != tdx || tdy != tdy) {
            chillao "invalid touch record";
        }
        agar (ph != "down" && ph != "move" && ph != "up" && ph != "cancel") {
            chillao "invalid touch phase: " + ph;
        }
    }
    pakad dx = egui.mouseDeltaX();
    pakad dy = egui.mouseDeltaY();
    agar (dx != dx || dy != dy) { chillao "NaN mouse delta"; }
    seenFrames = seenFrames + 1;
}
egui.frame(onFrame, 393, 852);
egui.step(16, 80.0, 620.0, sach);
egui.step(16, 115.0, 580.0, sach);
egui.step(16, bx, by, sach);
egui.step(16, 115.0, 580.0, jhooth);
egui.setGameTouchMode(jhooth);
agar (seenFrames < 4) { chillao "expected >=4 stepped frames"; }
agar (tapped < 1) { chillao "expected interactive tap in game touch mode"; }
dikha "F5_05_OK", (seenFrames >= 4 && tapped >= 1), tapped;
"""
    assert_dual_parity(code, ["F5_05_OK han 1"], "T1_F5_05_multi_touch_simultaneous_tracking", headless=True, exact_stdout_match=True)


# ===========================================================================
# F6: Polyphonic PCM Audio, Web IDBFS syncStorage & Interp Headless Parity (M2)
# ===========================================================================

@SUITE.test("T1_F6_01_create_and_play_pcm", 1, "F6", "M2", "Generate 440Hz 16-bit LE PCM and call native.audio.createPcm/playPcm in Interp + AOT")
def test_t1_f6_01():
    code = """
bula "native";
pakad sr = 22050;
pakad samples = 2205;
pakad lut = [0, 6123, 11314, 14782, 16000, 14782, 11314, 6123, 0, -6123, -11314, -14782, -16000, -14782, -11314, -6123];
pakad pcm = bytes(0);
pcm.reserve(samples * 2);
ghoom i in 0..samples {
    pakad idx = ((i * 16) / 50) % 16;
    pakad iv = lut[idx] & 0xFFFF;
    pcm.push_u16_le(iv);
}
pakad sid = native.audio.createPcm(pcm, sr);
agar (sid <= 0) { chillao "createPcm returned <= 0"; }
pakad played = native.audio.playPcm(sid, 0.8, 1.0);
agar (!played) { chillao "playPcm returned false"; }
dikha "F6_01_OK", (sid > 0), played;
"""
    assert_dual_parity(code, ["F6_01_OK han han"], "T1_F6_01_create_and_play_pcm", headless=True)


@SUITE.test("T1_F6_02_polyphonic_pitch_overlap", 1, "F6", "M2", "Create 3 PCM clips and play 6 overlapping voices with varied pitch and volume")
def test_t1_f6_02():
    code = """
bula "native";
kaam makeBeep(step) {
    pakad pcm = bytes(0);
    pcm.reserve(1000);
    ghoom i in 0..500 {
        pakad s = (((i * step) % 32) - 16) * 500;
        pcm.push_u16_le(s & 0xFFFF);
    }
    ye_le native.audio.createPcm(pcm, 22050);
}
pakad s1 = makeBeep(1);
pakad s2 = makeBeep(2);
pakad s3 = makeBeep(3);
agar (s1 <= 0 || s2 <= 0 || s3 <= 0) { chillao "createPcm failed"; }
pakad pitches = [0.75, 1.0, 1.5, 0.85, 1.25, 1.1];
pakad vols    = [0.2, 1.0, 0.5, 0.8, 0.4, 0.9];
pakad ok_count = 0;
ghoom i in 0..6 {
    pakad sid = s1;
    agar (i % 3 == 1) { sid = s2; }
    agar (i % 3 == 2) { sid = s3; }
    agar (native.audio.playPcm(sid, vols[i], pitches[i])) {
        ok_count = ok_count + 1;
    }
}
assert_eq(ok_count, 6);
dikha "F6_02_OK", ok_count;
"""
    assert_dual_parity(code, ["F6_02_OK 6"], "T1_F6_02_polyphonic_pitch_overlap", headless=True)


@SUITE.test("T1_F6_03_sync_storage_native_and_write", 1, "F6", "M2", "Call native.app.syncStorage() and verify binary write/read persistence in isolated per-engine appData files")
def test_t1_f6_03():
    def _build_code(fname: str) -> str:
        return f"""
bula "native";
bula "file";
pakad dir = native.paths().appData;
agar (dir == "") {{ chillao "empty appData path"; }}
pakad fpath = dir + "/{fname}";
pakad payload = bytes([0x4D, 0x43, 0x01, 0x00, 0x2A, 0x7F]);
file.write_bytes(fpath, payload);
pakad synced = native.app.syncStorage();
agar (!synced) {{ chillao "syncStorage returned false"; }}
pakad loaded = file.read_bytes(fpath);
assert_eq(loaded.length(), 6);
assert_eq(loaded.to_hex(), payload.to_hex());
dikha "F6_03_OK", synced, loaded.to_hex();
dikha "PATH=" + fpath;
"""

    created_paths: list[Path] = []
    pid = os.getpid()
    try:
        with tempfile.TemporaryDirectory(prefix="t1_f6_03_") as td:
            tmp_path = Path(td)
            interp_dir = tmp_path / "interp"
            aot_dir = tmp_path / "aot"
            interp_dir.mkdir()
            aot_dir.mkdir()
            interp_script = interp_dir / "test_main.meme"
            aot_script = aot_dir / "test_main.meme"
            interp_script.write_text(_build_code(f"memecraft_t1_f6_03_interp_{pid}.bin"), encoding="utf-8")
            aot_script.write_text(_build_code(f"memecraft_t1_f6_03_aot_{pid}.bin"), encoding="utf-8")

            res_i = run_interp(interp_script, cwd=interp_dir, headless=True)
            res_a = run_aot(aot_script, cwd=aot_dir, headless=True)
            for label, res in (("Interpreter", res_i), ("AOT", res_a)):
                if not res.ok:
                    raise AssertionError(f"[T1_F6_03] {label} failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
                if "F6_03_OK han 4d4301002a7f" not in res.stdout:
                    raise AssertionError(f"[T1_F6_03] {label} missing expected output:\n{res.stdout}")
                path_lines = [ln[5:].strip() for ln in res.stdout.splitlines() if ln.startswith("PATH=")]
                if not path_lines:
                    raise AssertionError(f"[T1_F6_03] {label} missing PATH= output:\n{res.stdout}")
                p = Path(path_lines[-1])
                created_paths.append(p)
                if not p.is_file():
                    raise AssertionError(f"[T1_F6_03] {label} did not persist distinct appData file: {p}")

            if created_paths[0] == created_paths[1]:
                raise AssertionError(f"[T1_F6_03] Expected distinct appData filenames, got {created_paths}")
            norm_i = [ln.rstrip() for ln in res_i.stdout.splitlines() if not ln.startswith("PATH=") and ln.strip()]
            norm_a = [ln.rstrip() for ln in res_a.stdout.splitlines() if not ln.startswith("PATH=") and ln.strip()]
            if norm_i != norm_a:
                raise AssertionError(f"[T1_F6_03] Interpreter vs AOT mismatch: {norm_i} != {norm_a}")
    finally:
        for p in created_paths:
            if p.is_file():
                p.unlink(missing_ok=True)


@SUITE.test("T1_F6_04_interp_headless_ui_parity", 1, "F6", "M2", "Verify Interpreter and AOT execute egui 3D+2D frame callback identically under MEME_HEADLESS=1")
def test_t1_f6_04():
    code = """
bula "egui";
pakad frames = 0;
kaam onFrame(ctx) {
    pakad rgba = bytes(16);
    rgba.fill(255);
    pakad tex = egui.gfxCreateTexture(2, 2, rgba, sach);
    pakad vb = bytes(72);
    pakad ib = bytes(12);
    ib.write_u32_le(0, 0); ib.write_u32_le(4, 1); ib.write_u32_le(8, 2);
    pakad m = egui.gfxCreateMesh();
    egui.gfxSetMesh(m, vb, ib);
    egui.gfxBegin3D(0.0, 1.0, -3.0, 0.0, 0.0, 70.0, 0.1, 100.0, 0.5, 0.7, 0.9, 20.0, 80.0);
    egui.gfxDrawMesh(m, tex, 0.0, 0.0, 0.0, 0.0, 1.0, 0);
    egui.gfxEnd3D();
    ctx.central_panel((ui) => {
        ui.painter().rect_filled(4, 4, 80, 24, 4, "#1e293b", 1.0);
    });
    egui.gfxDestroyMesh(m);
    egui.gfxDestroyTexture(tex);
    frames = frames + 1;
}
egui.app("F6_04_HeadlessParity", onFrame);
dikha "F6_04_OK", frames;
"""
    assert_dual_parity(code, ["F6_04_OK 1"], "T1_F6_04_interp_headless_ui_parity", headless=True, exact_stdout_match=True)


@SUITE.test("T1_F6_05_packaged_app_data_dir_write_read", 1, "F6", "M2", "Write and read byte-exact binary world header in isolated per-engine appData + syncStorage()")
def test_t1_f6_05():
    def _build_code(fname: str) -> str:
        return f"""
bula "native";
bula "file";
pakad hdr = bytes(0);
hdr.reserve(16);
hdr.push_u32_le(0x4D435731);
hdr.push_u16_le(1);
hdr.push_u16_le(16);
hdr.push_f32_le(64.5);
hdr.push_u32_le(12345);
pakad path = native.paths().appData + "/{fname}";
file.write_bytes(path, hdr);
agar (!native.app.syncStorage()) {{ chillao "syncStorage failed"; }}
pakad back = file.read_bytes(path);
assert_eq(back.length(), 16);
assert_eq(back.read_u32_le(0), 0x4D435731);
assert_eq(back.read_u16_le(4), 1);
assert_eq(back.read_u16_le(6), 16);
assert_eq(back.read_f32_le(8), 64.5);
assert_eq(back.read_u32_le(12), 12345);
dikha "F6_05_OK", back.to_hex();
dikha "PATH=" + path;
"""

    created_paths: list[Path] = []
    pid = os.getpid()
    expected_hex = "3157434d010010000000814239300000"
    try:
        with tempfile.TemporaryDirectory(prefix="t1_f6_05_") as td:
            tmp_path = Path(td)
            interp_dir = tmp_path / "interp"
            aot_dir = tmp_path / "aot"
            interp_dir.mkdir()
            aot_dir.mkdir()
            interp_script = interp_dir / "test_main.meme"
            aot_script = aot_dir / "test_main.meme"
            interp_script.write_text(_build_code(f"memecraft_t1_f6_05_interp_{pid}.mcw"), encoding="utf-8")
            aot_script.write_text(_build_code(f"memecraft_t1_f6_05_aot_{pid}.mcw"), encoding="utf-8")

            res_i = run_interp(interp_script, cwd=interp_dir, headless=True)
            res_a = run_aot(aot_script, cwd=aot_dir, headless=True)
            for label, res in (("Interpreter", res_i), ("AOT", res_a)):
                if not res.ok:
                    raise AssertionError(f"[T1_F6_05] {label} failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
                if f"F6_05_OK {expected_hex}" not in res.stdout:
                    raise AssertionError(f"[T1_F6_05] {label} missing expected hex {expected_hex!r}:\n{res.stdout}")
                path_lines = [ln[5:].strip() for ln in res.stdout.splitlines() if ln.startswith("PATH=")]
                if not path_lines:
                    raise AssertionError(f"[T1_F6_05] {label} missing PATH= output:\n{res.stdout}")
                p = Path(path_lines[-1])
                created_paths.append(p)
                if not p.is_file():
                    raise AssertionError(f"[T1_F6_05] {label} did not persist distinct appData file: {p}")

            if created_paths[0] == created_paths[1]:
                raise AssertionError(f"[T1_F6_05] Expected distinct appData filenames, got {created_paths}")
            norm_i = [ln.rstrip() for ln in res_i.stdout.splitlines() if not ln.startswith("PATH=") and ln.strip()]
            norm_a = [ln.rstrip() for ln in res_a.stdout.splitlines() if not ln.startswith("PATH=") and ln.strip()]
            if norm_i != norm_a:
                raise AssertionError(f"[T1_F6_05] Interpreter vs AOT mismatch: {norm_i} != {norm_a}")
    finally:
        for p in created_paths:
            if p.is_file():
                p.unlink(missing_ok=True)
