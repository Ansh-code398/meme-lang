#pragma once

#include "../../ui/MemeUiTypes.h"
#include "../../ui/MemeUiTessellator.h"
#include "../../ui/MemeUiRuntime.h"
#include "../../platform/MemeNativeApis.h"
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

#ifdef __EMSCRIPTEN__
#include <emscripten/emscripten.h>
#define MEME_WEB_EXPORT EMSCRIPTEN_KEEPALIVE
#else
#define MEME_WEB_EXPORT
#endif

namespace MemeWebHost {

inline MemeUI::UiSession *g_activeSession = nullptr;
inline std::function<void()> g_rerenderFn = nullptr;
inline std::function<bool(const std::string &)> g_setRouteFn = nullptr;
inline std::string g_lastBatchesJson = "[]";
inline std::string g_lastCommandsJson = "[]";
inline std::string g_lastHitsJson = "[]";
inline std::string g_lastAgentJson = "{}";
inline std::string g_clipboardBuf = "";
inline std::vector<uint8_t> g_atlasRgba;
inline uint64_t g_atlasVersion = 0;

inline void bindSession(MemeUI::UiSession *sess, std::function<void()> rerender = nullptr) {
    g_activeSession = sess;
    g_rerenderFn = std::move(rerender);
    if (sess) {
        sess->clipboardReadFn = []() -> std::string { return MemeNative::clipboardGet(); };
        sess->clipboardWriteFn = [](const std::string &s) { g_clipboardBuf = s; MemeNative::clipboardSet(s); };
#if defined(__EMSCRIPTEN__)
        MemeNative::detail::ensureIdbfsMounted();
        sess->setPointerLockHook = [](bool locked) -> bool {
            EM_ASM({ if (typeof window !== "undefined" && window.__MEME_REQ_PTR_LOCK__) window.__MEME_REQ_PTR_LOCK__($0 !== 0); }, locked ? 1 : 0);
            return true;
        };
#endif
        auto &nh = MemeNative::hooks();
        nh.requestRerender = []() {
            if (g_activeSession) g_activeSession->needsRender = true;
            if (g_rerenderFn) g_rerenderFn();
        };
        nh.getScreenInfo = []() -> MemeNative::ScreenInfo {
            MemeNative::ScreenInfo s;
            if (g_activeSession) {
                s.width = g_activeSession->input.viewportW;
                s.height = g_activeSession->input.viewportH;
                s.scale = g_activeSession->input.dpiScale > 0 ? g_activeSession->input.dpiScale : 1.0f;
            }
            return s;
        };
    }
}

inline std::string buildBatchesJson(const MemeUI::UiMesh &mesh) {
    std::string out = "[";
    for (size_t i = 0; i < mesh.batches.size(); ++i) {
        if (i > 0) out += ",";
        const auto &b = mesh.batches[i];
        out += "{\"x\":" + std::to_string(b.clipRect.x) +
               ",\"y\":" + std::to_string(b.clipRect.y) +
               ",\"width\":" + std::to_string(b.clipRect.width) +
               ",\"height\":" + std::to_string(b.clipRect.height) +
               ",\"offset\":" + std::to_string(b.indexOffset) +
               ",\"count\":" + std::to_string(b.indexCount) + "}";
    }
    out += "]";
    return out;
}

inline std::string generateZeroDomHtmlShell(const std::string &jsFileName, const std::string &title = "MEME-UI Web Native", const std::string &themeColor = "#020617", bool includePwaMeta = false, const std::string &permissionsPolicy = "") {
    std::string pwaHead;
    if (includePwaMeta) {
        pwaHead =
            "<link rel=\"manifest\" href=\"manifest.webmanifest\" />\n"
            "<link rel=\"icon\" href=\"favicon.ico\" />\n"
            "<link rel=\"apple-touch-icon\" href=\"apple-touch-icon.png\" />\n"
            "<meta name=\"theme-color\" content=\"" + themeColor + "\" />\n"
            "<meta name=\"mobile-web-app-capable\" content=\"yes\" />\n"
            "<meta name=\"apple-mobile-web-app-status-bar-style\" content=\"black-translucent\" />\n";
    }
    if (!permissionsPolicy.empty()) {
        pwaHead += "<meta http-equiv=\"Permissions-Policy\" content=\"" + permissionsPolicy + "\" />\n";
    }
    std::string verQuery;
  {
      size_t qp = jsFileName.find('?');
      if (qp != std::string::npos) verQuery = jsFileName.substr(qp);
  }
  return std::string(R"HTML(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<base href="/" />
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover" />
)HTML") + pwaHead + R"HTML(<title>)HTML" + title + R"HTML(</title>
<style>
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; overscroll-behavior: none; touch-action: none; background: )HTML" + themeColor + R"HTML(; }
  canvas#meme-canvas { display: block; width: 100vw; height: 100vh; outline: none; touch-action: none; }
  #meme-splash { position: fixed; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; background: )HTML" + themeColor + R"HTML(; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; z-index: 9999; pointer-events: none; }
  #meme-splash .meme-spin { width: 34px; height: 34px; border-radius: 9999px; border: 3px solid #1e293b; border-top-color: #6366f1; animation: memeSpin 0.8s linear infinite; }
  @keyframes memeSpin { to { transform: rotate(360deg); } }
</style>
</head>
<body>
<div id="meme-splash"><div class="meme-spin"></div><div>)HTML" + title + R"HTML(</div></div>
<canvas id="meme-canvas" tabindex="0"></canvas>
<script>
(async () => {
  const canvas = document.getElementById("meme-canvas");
  let Mod = null;
  window.__memeUnlockAudio = () => {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return null;
      if (!window.__memeAudioCtx) window.__memeAudioCtx = new Ctx();
      const ctx = window.__memeAudioCtx;
      const flushQueued = () => {
        try {
          if (ctx.state === "running" && !window.__memeAudioPrimed) {
            window.__memeAudioPrimed = true;
            const b = ctx.createBuffer(1, 1, ctx.sampleRate || 22050);
            const s = ctx.createBufferSource();
            s.buffer = b;
            s.connect(ctx.destination);
            s.start(0);
          }
          if (ctx.state === "running" && window.__memeAudioQueue && window.__memeAudioQueue.length > 0) {
            const q = window.__memeAudioQueue;
            window.__memeAudioQueue = [];
            while (q.length > 0) { try { q.shift()(); } catch (_) {} }
          }
        } catch (_) {}
      };
      if (ctx && ctx.state === "suspended" && ctx.resume) {
        const p = ctx.resume();
        if (p && typeof p.then === "function") p.then(flushQueued).catch(() => {});
      } else {
        flushQueued();
      }
      return ctx;
    } catch (_) { return null; }
  };
  window.addEventListener("pointerdown", () => { if (window.__memeUnlockAudio) window.__memeUnlockAudio(); }, true);
  window.addEventListener("keydown", () => { if (window.__memeUnlockAudio) window.__memeUnlockAudio(); }, true);
  let gl = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
  let ctx2d = gl ? null : canvas.getContext("2d");
  let glProg = null, atlasTex = null, vbo = null, ibo = null, lastAtlasVer = 0;
  let uVp = null, uAtl = null, aPos = -1, aUv = -1, aCol = -1;
  let gl3dProg = null, whiteTex3d = null;
  let u3Mvp = null, u3Model = null, u3Cam = null, u3Tex = null, u3FogCol = null, u3FogS = null, u3FogE = null, u3Cut = null;
  let a3Pos = -1, a3Uv = -1, a3Col = -1;
  const tex3dCache = new Map();
  const mesh3dCache = new Map();
  const tmpMvp3d = new Float32Array(16);
  const tmpMod3d = new Float32Array(16);
  const tmpView3d = new Float32Array(16);
  const tmpProj3d = new Float32Array(16);
  const tmpVp3d = new Float32Array(16);

  function mulM4Into(out, a, b) {
    for (let c = 0; c < 4; c++) {
      const c4 = c * 4, b0 = b[c4], b1 = b[c4 + 1], b2 = b[c4 + 2], b3 = b[c4 + 3];
      out[c4]     = a[0]*b0 + a[4]*b1 + a[8]*b2  + a[12]*b3;
      out[c4 + 1] = a[1]*b0 + a[5]*b1 + a[9]*b2  + a[13]*b3;
      out[c4 + 2] = a[2]*b0 + a[6]*b1 + a[10]*b2 + a[14]*b3;
      out[c4 + 3] = a[3]*b0 + a[7]*b1 + a[11]*b2 + a[15]*b3;
    }
    return out;
  }
  function perspM4(fovDeg, aspect, nz, fz) {
    const f = 1.0 / Math.tan(Math.max(10, Math.min(170, fovDeg)) * Math.PI / 360.0);
    const n = Math.max(0.01, nz), fa = Math.max(n + 0.1, fz);
    const p = tmpProj3d;
    p.fill(0);
    p[0] = f / Math.max(0.01, aspect); p[5] = f;
    p[10] = -(fa + n) / (fa - n); p[11] = -1;
    p[14] = -(2 * fa * n) / (fa - n);
    return p;
  }
  function viewM4(cx, cy, cz, yaw, pitch) {
    const cp = Math.cos(pitch), sp = Math.sin(pitch), cyaw = Math.cos(yaw), syaw = Math.sin(yaw);
    const fx = syaw * cp, fy = sp, fz = -cyaw * cp;
    const rx = cyaw, ry = 0, rz = syaw;
    const ux = ry * fz - rz * fy, uy = rz * fx - rx * fz, uz = rx * fy - ry * fx;
    const v = tmpView3d;
    v[0]=rx; v[4]=ry; v[8]=rz; v[12]=-(rx*cx+ry*cy+rz*cz);
    v[1]=ux; v[5]=uy; v[9]=uz; v[13]=-(ux*cx+uy*cy+uz*cz);
    v[2]=-fx; v[6]=-fy; v[10]=-fz; v[14]=(fx*cx+fy*cy+fz*cz);
    v[3]=0; v[7]=0; v[11]=0; v[15]=1;
    return v;
  }
  function modelM4(mx, my, mz, ry, sc, rx, rz) {
    const m = tmpMod3d;
    rx = rx || 0;
    rz = rz || 0;
    if (ry === 0 && sc === 1 && rx === 0 && rz === 0) {
      m[0]=1; m[1]=0; m[2]=0; m[3]=0; m[4]=0; m[5]=1; m[6]=0; m[7]=0;
      m[8]=0; m[9]=0; m[10]=1; m[11]=0; m[12]=mx; m[13]=my; m[14]=mz; m[15]=1;
      return m;
    }
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const cz = Math.cos(rz), sz = Math.sin(rz);
    m[0]=(cy*cz+sy*sx*sz)*sc; m[1]=(cx*sz)*sc; m[2]=(-sy*cz+cy*sx*sz)*sc; m[3]=0;
    m[4]=(-cy*sz+sy*sx*cz)*sc; m[5]=(cx*cz)*sc; m[6]=(sy*sz+cy*sx*cz)*sc; m[7]=0;
    m[8]=(sy*cx)*sc; m[9]=(-sx)*sc; m[10]=(cy*cx)*sc; m[11]=0;
    m[12]=mx; m[13]=my; m[14]=mz; m[15]=1;
    return m;
  }

  function initGl() {
    if (!gl) return false;
    const vsSrc = `#version 300 es
      in vec2 aPos; in vec2 aUv; in vec4 aCol;
      uniform vec2 uVp;
      out vec2 vUv; out vec4 vCol;
      void main() {
        gl_Position = vec4((aPos.x / max(1.0, uVp.x)) * 2.0 - 1.0, 1.0 - (aPos.y / max(1.0, uVp.y)) * 2.0, 0.0, 1.0);
        vUv = aUv; vCol = aCol;
      }`;
    const fsSrc = `#version 300 es
      precision mediump float;
      uniform sampler2D uAtl;
      in vec2 vUv; in vec4 vCol;
      out vec4 fragColor;
      void main() {
        vec4 tex = texture(uAtl, vUv);
        fragColor = vec4(vCol.rgb * tex.rgb, vCol.a * tex.a);
      }`;
    const vs3dSrc = `#version 300 es
      in vec3 aPos; in vec2 aUv; in vec4 aCol;
      uniform mat4 uMvp; uniform mat4 uModel; uniform vec3 uCam;
      out vec2 vUv; out vec4 vCol; out float vDist;
      void main() {
        vec4 wp = uModel * vec4(aPos, 1.0);
        gl_Position = uMvp * vec4(aPos, 1.0);
        vUv = aUv; vCol = aCol; vDist = length(wp.xyz - uCam);
      }`;
    const fs3dSrc = `#version 300 es
      precision mediump float;
      uniform sampler2D uTex; uniform vec3 uFogCol; uniform float uFogS; uniform float uFogE; uniform float uCut;
      in vec2 vUv; in vec4 vCol; in float vDist;
      out vec4 fragColor;
      void main() {
        vec4 t = texture(uTex, vUv);
        float a = t.a * vCol.a;
        if (uCut > 0.5 && a < 0.5) discard;
        float fogT = clamp((vDist - uFogS) / max(0.001, uFogE - uFogS), 0.0, 1.0);
        fragColor = vec4(mix(t.rgb * vCol.rgb, uFogCol, fogT), a);
      }`;
    const comp = (t, s) => { const sh = gl.createShader(t); gl.shaderSource(sh, s); gl.compileShader(sh); return sh; };
    glProg = gl.createProgram();
    gl.attachShader(glProg, comp(gl.VERTEX_SHADER, vsSrc));
    gl.attachShader(glProg, comp(gl.FRAGMENT_SHADER, fsSrc));
    gl.linkProgram(glProg);
    aPos = gl.getAttribLocation(glProg, "aPos");
    aUv = gl.getAttribLocation(glProg, "aUv");
    aCol = gl.getAttribLocation(glProg, "aCol");
    uVp = gl.getUniformLocation(glProg, "uVp");
    uAtl = gl.getUniformLocation(glProg, "uAtl");
    vbo = gl.createBuffer();
    ibo = gl.createBuffer();

    gl3dProg = gl.createProgram();
    gl.attachShader(gl3dProg, comp(gl.VERTEX_SHADER, vs3dSrc));
    gl.attachShader(gl3dProg, comp(gl.FRAGMENT_SHADER, fs3dSrc));
    gl.linkProgram(gl3dProg);
    a3Pos = gl.getAttribLocation(gl3dProg, "aPos");
    a3Uv = gl.getAttribLocation(gl3dProg, "aUv");
    a3Col = gl.getAttribLocation(gl3dProg, "aCol");
    u3Mvp = gl.getUniformLocation(gl3dProg, "uMvp");
    u3Model = gl.getUniformLocation(gl3dProg, "uModel");
    u3Cam = gl.getUniformLocation(gl3dProg, "uCam");
    u3Tex = gl.getUniformLocation(gl3dProg, "uTex");
    u3FogCol = gl.getUniformLocation(gl3dProg, "uFogCol");
    u3FogS = gl.getUniformLocation(gl3dProg, "uFogS");
    u3FogE = gl.getUniformLocation(gl3dProg, "uFogE");
    u3Cut = gl.getUniformLocation(gl3dProg, "uCut");

    whiteTex3d = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, whiteTex3d);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255,255,255,255]));
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);

    const aw = Mod._meme_web_get_atlas_width ? Mod._meme_web_get_atlas_width() : 512;
    const ah = Mod._meme_web_get_atlas_height ? Mod._meme_web_get_atlas_height() : 512;
    const atlasPtr = Mod._meme_web_get_atlas_rgba();
    const atlasBytes = Mod.HEAPU8.subarray(atlasPtr, atlasPtr + aw * ah * 4);
    atlasTex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, atlasTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, aw, ah, 0, gl.RGBA, gl.UNSIGNED_BYTE, atlasBytes);
    lastAtlasVer = Mod._meme_web_get_atlas_version ? Mod._meme_web_get_atlas_version() : 1;
    return true;
  }

  function renderFrame() {
    if (!Mod) return;
    const dpr = window.devicePixelRatio || 1;
    const vw = canvas.clientWidth || window.innerWidth || 960;
    const vh = canvas.clientHeight || window.innerHeight || 720;
    if (vw <= 0 || vh <= 0) return;
    if (canvas.width !== Math.floor(vw * dpr) || canvas.height !== Math.floor(vh * dpr)) {
      canvas.width = Math.floor(vw * dpr);
      canvas.height = Math.floor(vh * dpr);
    }
    Mod._meme_web_render(vw, vh);

    if (gl && glProg) {
      gl.viewport(0, 0, canvas.width, canvas.height);
      const useBin3d = !!(Mod._meme_web_get_3d_pass_count && Mod.HEAPF32 && Mod.HEAP32);
      const passCount = useBin3d ? Mod._meme_web_get_3d_pass_count() : 0;
      const legacyPasses = (!useBin3d && Mod._meme_web_get_3d_passes_json)
        ? JSON.parse(Mod.UTF8ToString(Mod._meme_web_get_3d_passes_json()))
        : null;
      const totalPasses = useBin3d ? passCount : (legacyPasses ? legacyPasses.length : 0);

      if (totalPasses > 0 && gl3dProg) {
        let skyR = 0.48, skyG = 0.68, skyB = 0.96;
        if (useBin3d) {
          const pf0 = Mod._meme_web_get_3d_pass_floats_ptr(0) >> 2;
          skyR = Mod.HEAPF32[pf0]; skyG = Mod.HEAPF32[pf0 + 1]; skyB = Mod.HEAPF32[pf0 + 2];
        } else {
          skyR = legacyPasses[0].skyR; skyG = legacyPasses[0].skyG; skyB = legacyPasses[0].skyB;
        }
        gl.disable(gl.SCISSOR_TEST);
        gl.clearColor(skyR, skyG, skyB, 1.0);
        gl.clearDepth(1.0);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.enable(gl.DEPTH_TEST);
        gl.useProgram(gl3dProg);
        gl.uniform1i(u3Tex, 0);
        gl.activeTexture(gl.TEXTURE0);
        const aspect = canvas.width / Math.max(1, canvas.height);

        const drawOne3dCmd = (vp, meshId, texId, mx, my, mz, ry, sc, rx, rz, state) => {
          const mVer = Mod._meme_web_get_3d_mesh_version(meshId);
          if (mVer <= 0) return;
          let mc = mesh3dCache.get(meshId);
          if (!mc || mc.version !== mVer) {
            const vPtr = Mod._meme_web_get_3d_vertex_ptr(meshId);
            const vBytes = Mod._meme_web_get_3d_vertex_bytes(meshId);
            const iPtr = Mod._meme_web_get_3d_index_ptr(meshId);
            const iBytes = Mod._meme_web_get_3d_index_bytes(meshId);
            if (!mc) {
              mc = { vbo: gl.createBuffer(), ibo: gl.createBuffer(), vao: gl.createVertexArray ? gl.createVertexArray() : null, iCount: 0, version: 0 };
              mesh3dCache.set(meshId, mc);
            }
            if (vPtr && vBytes > 0 && iPtr && iBytes > 0) {
              if (mc.vao) gl.bindVertexArray(mc.vao);
              gl.bindBuffer(gl.ARRAY_BUFFER, mc.vbo);
              gl.bufferData(gl.ARRAY_BUFFER, Mod.HEAPU8.subarray(vPtr, vPtr + vBytes), gl.STATIC_DRAW);
              gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mc.ibo);
              gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, Mod.HEAPU32.subarray(iPtr >> 2, (iPtr >> 2) + (iBytes >> 2)), gl.STATIC_DRAW);
              if (mc.vao) {
                gl.enableVertexAttribArray(a3Pos);
                gl.vertexAttribPointer(a3Pos, 3, gl.FLOAT, false, 24, 0);
                gl.enableVertexAttribArray(a3Uv);
                gl.vertexAttribPointer(a3Uv, 2, gl.FLOAT, false, 24, 12);
                gl.enableVertexAttribArray(a3Col);
                gl.vertexAttribPointer(a3Col, 4, gl.UNSIGNED_BYTE, true, 24, 20);
                gl.bindVertexArray(null);
              }
              mc.iCount = iBytes >> 2;
            } else mc.iCount = 0;
            mc.version = mVer;
          }
          if (!mc || mc.iCount <= 0) return;

          let glTex = whiteTex3d;
          if (texId > 0) {
            const tVer = Mod._meme_web_get_3d_tex_version(texId);
            if (tVer > 0) {
              let tc = tex3dCache.get(texId);
              if (!tc || tc.version !== tVer) {
                const tw = Mod._meme_web_get_3d_tex_width(texId), th = Mod._meme_web_get_3d_tex_height(texId);
                const tPtr = Mod._meme_web_get_3d_tex_rgba(texId), near = Mod._meme_web_get_3d_tex_nearest(texId);
                if (!tc) { tc = { tex: gl.createTexture(), version: 0 }; tex3dCache.set(texId, tc); }
                gl.bindTexture(gl.TEXTURE_2D, tc.tex);
                const filt = near ? gl.NEAREST : gl.LINEAR;
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filt);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filt);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
                gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, tw, th, 0, gl.RGBA, gl.UNSIGNED_BYTE, Mod.HEAPU8.subarray(tPtr, tPtr + tw * th * 4));
                tc.version = tVer;
                state.lastTex = tc.tex;
              }
              if (tc) glTex = tc.tex;
            }
          }
          if (state.lastTex !== glTex) {
            gl.bindTexture(gl.TEXTURE_2D, glTex);
            state.lastTex = glTex;
          }
          const modM = modelM4(mx, my, mz, ry, sc, rx, rz);
          mulM4Into(tmpMvp3d, vp, modM);
          gl.uniformMatrix4fv(u3Mvp, false, tmpMvp3d);
          gl.uniformMatrix4fv(u3Model, false, modM);
          if (mc.vao) {
            gl.bindVertexArray(mc.vao);
          } else {
            gl.bindBuffer(gl.ARRAY_BUFFER, mc.vbo);
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mc.ibo);
            gl.enableVertexAttribArray(a3Pos);
            gl.vertexAttribPointer(a3Pos, 3, gl.FLOAT, false, 24, 0);
            gl.enableVertexAttribArray(a3Uv);
            gl.vertexAttribPointer(a3Uv, 2, gl.FLOAT, false, 24, 12);
            gl.enableVertexAttribArray(a3Col);
            gl.vertexAttribPointer(a3Col, 4, gl.UNSIGNED_BYTE, true, 24, 20);
          }
          gl.drawElements(gl.TRIANGLES, mc.iCount, gl.UNSIGNED_INT, 0);
        };

        const state3d = { lastTex: null };
        for (let pi = 0; pi < totalPasses; pi++) {
          let pSkyR, pSkyG, pSkyB, pCamX, pCamY, pCamZ, pYaw, pPitch, pFov, pNear, pFar, pFogS, pFogE;
          let cmdN = 0, ciOff = 0, cfOff = 0, pLegacy = null;
          if (useBin3d) {
            const pf = Mod._meme_web_get_3d_pass_floats_ptr(pi) >> 2;
            const F = Mod.HEAPF32;
            pSkyR = F[pf]; pSkyG = F[pf+1]; pSkyB = F[pf+2];
            pCamX = F[pf+3]; pCamY = F[pf+4]; pCamZ = F[pf+5];
            pYaw = F[pf+6]; pPitch = F[pf+7]; pFov = F[pf+8];
            pNear = F[pf+9]; pFar = F[pf+10]; pFogS = F[pf+11]; pFogE = F[pf+12];
            cmdN = Mod._meme_web_get_3d_cmd_count(pi);
            ciOff = Mod._meme_web_get_3d_cmd_ints_ptr(pi) >> 2;
            cfOff = Mod._meme_web_get_3d_cmd_floats_ptr(pi) >> 2;
          } else {
            pLegacy = legacyPasses[pi];
            pSkyR = pLegacy.skyR; pSkyG = pLegacy.skyG; pSkyB = pLegacy.skyB;
            pCamX = pLegacy.camX; pCamY = pLegacy.camY; pCamZ = pLegacy.camZ;
            pYaw = pLegacy.yaw; pPitch = pLegacy.pitch; pFov = pLegacy.fovDeg;
            pNear = pLegacy.nearZ; pFar = pLegacy.farZ; pFogS = pLegacy.fogStart; pFogE = pLegacy.fogEnd;
            cmdN = pLegacy.cmds.length;
          }
          const vp = mulM4Into(tmpVp3d, perspM4(pFov, aspect, pNear, pFar), viewM4(pCamX, pCamY, pCamZ, pYaw, pPitch));
          gl.uniform3f(u3Cam, pCamX, pCamY, pCamZ);
          gl.uniform3f(u3FogCol, pSkyR, pSkyG, pSkyB);
          gl.uniform1f(u3FogS, pFogS);
          gl.uniform1f(u3FogE, pFogE);
          for (let mode = 0; mode <= 2; mode++) {
            if (mode === 2) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); }
            else { gl.disable(gl.BLEND); gl.depthMask(true); }
            gl.uniform1f(u3Cut, mode === 1 ? 1.0 : 0.0);
            if (useBin3d) {
              const I32 = Mod.HEAP32, F32 = Mod.HEAPF32;
              for (let j = 0; j < cmdN; j++) {
                const iBase = ciOff + j * 3;
                if (I32[iBase + 2] !== mode) continue;
                const fBase = cfOff + j * 7;
                drawOne3dCmd(vp, I32[iBase], I32[iBase + 1], F32[fBase], F32[fBase + 1], F32[fBase + 2], F32[fBase + 3], F32[fBase + 4], F32[fBase + 5], F32[fBase + 6], state3d);
              }
            } else {
              for (const dc of pLegacy.cmds) {
                if (dc.mode !== mode) continue;
                drawOne3dCmd(vp, dc.mesh, dc.tex, dc.mx, dc.my, dc.mz, dc.ry, dc.sc, dc.rx || 0, dc.rz || 0, state3d);
              }
            }
          }
        }
        if (gl.bindVertexArray) gl.bindVertexArray(null);
        gl.depthMask(true);
        gl.disable(gl.DEPTH_TEST);
      } else {
        gl.clearColor(0.008, 0.024, 0.09, 1.0);
        gl.clear(gl.COLOR_BUFFER_BIT);
      }
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.enable(gl.SCISSOR_TEST);

      const vCount = Mod._meme_web_get_mesh_vertex_count();
      const iCount = Mod._meme_web_get_mesh_index_count();
      if (vCount > 0 && iCount > 0) {
        const vPtr = Mod._meme_web_get_mesh_vertices();
        const iPtr = Mod._meme_web_get_mesh_indices();
        const batches = JSON.parse(Mod.UTF8ToString(Mod._meme_web_get_batches_json()));
        gl.useProgram(glProg);
        gl.uniform2f(uVp, vw, vh);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, atlasTex);
        const curVer = Mod._meme_web_get_atlas_version ? Mod._meme_web_get_atlas_version() : lastAtlasVer;
        if (curVer !== lastAtlasVer) {
          const aw = Mod._meme_web_get_atlas_width ? Mod._meme_web_get_atlas_width() : 1024;
          const ah = Mod._meme_web_get_atlas_height ? Mod._meme_web_get_atlas_height() : 1024;
          const atlasPtr = Mod._meme_web_get_atlas_rgba();
          const atlasBytes = Mod.HEAPU8.subarray(atlasPtr, atlasPtr + aw * ah * 4);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, aw, ah, 0, gl.RGBA, gl.UNSIGNED_BYTE, atlasBytes);
          lastAtlasVer = curVer;
        }
        gl.uniform1i(uAtl, 0);

        gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
        gl.bufferData(gl.ARRAY_BUFFER, Mod.HEAPU8.subarray(vPtr, vPtr + vCount * 20), gl.STREAM_DRAW);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, Mod.HEAPU32.subarray(iPtr >> 2, (iPtr >> 2) + iCount), gl.STREAM_DRAW);

        gl.enableVertexAttribArray(aPos);
        gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 20, 0);
        gl.enableVertexAttribArray(aUv);
        gl.vertexAttribPointer(aUv, 2, gl.FLOAT, false, 20, 8);
        gl.enableVertexAttribArray(aCol);
        gl.vertexAttribPointer(aCol, 4, gl.UNSIGNED_BYTE, true, 20, 16);

        for (const b of batches) {
          if (b.count <= 0) continue;
          const sx = Math.max(0, Math.floor(b.x * dpr));
          const ex = Math.min(canvas.width, Math.ceil((b.x + b.width) * dpr));
          const sy = Math.max(0, Math.floor(b.y * dpr));
          const ey = Math.min(canvas.height, Math.ceil((b.y + b.height) * dpr));
          if (ex <= sx || ey <= sy) continue;
          gl.scissor(sx, canvas.height - ey, ex - sx, ey - sy);
          gl.drawElements(gl.TRIANGLES, b.count, gl.UNSIGNED_INT, b.offset * 4);
        }
      }
      gl.disable(gl.SCISSOR_TEST);
    } else if (ctx2d) {
      ctx2d.save();
      ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx2d.fillStyle = "#020617";
      ctx2d.fillRect(0, 0, vw, vh);
      const cmds = JSON.parse(Mod.UTF8ToString(Mod._meme_web_get_commands_json()));
      for (const c of cmds) {
        if (c.type === "PUSH_CLIP") { ctx2d.save(); ctx2d.beginPath(); ctx2d.rect(c.x, c.y, c.width, c.height); ctx2d.clip(); }
        else if (c.type === "POP_CLIP") { ctx2d.restore(); }
        else if (c.type === "FILL_ROUND_RECT" || c.type === "DRAW_SELECTION_RECT" || c.type === "DRAW_CARET") {
          ctx2d.globalAlpha = c.alpha ?? 1; ctx2d.fillStyle = c.color;
          ctx2d.beginPath(); ctx2d.roundRect(c.x, c.y, Math.max(0, c.width), Math.max(0, c.height), c.radius || 0); ctx2d.fill();
        } else if (c.type === "STROKE_ROUND_RECT") {
          ctx2d.globalAlpha = c.alpha ?? 1; ctx2d.strokeStyle = c.color; ctx2d.lineWidth = c.lineWidth || 1;
          ctx2d.beginPath(); ctx2d.roundRect(c.x, c.y, Math.max(0, c.width), Math.max(0, c.height), c.radius || 0); ctx2d.stroke();
        } else if (c.type === "DRAW_TEXT" && c.text) {
          ctx2d.globalAlpha = c.alpha ?? 1; ctx2d.fillStyle = c.color;
          ctx2d.font = `${c.fontWeight || 400} ${c.fontSize || 14}px ${c.isMono ? "monospace" : "system-ui,sans-serif"}`;
          ctx2d.fillText(c.text, c.x, c.y);
        } else if (c.type === "DRAW_LINE") {
          ctx2d.globalAlpha = c.alpha ?? 1; ctx2d.strokeStyle = c.color; ctx2d.lineWidth = c.lineWidth || 1;
          ctx2d.beginPath(); ctx2d.moveTo(c.x, c.y); ctx2d.lineTo(c.x + c.width, c.y + c.height); ctx2d.stroke();
        } else if (c.type === "DRAW_CIRCLE" || c.type === "STROKE_CIRCLE") {
          ctx2d.globalAlpha = c.alpha ?? 1;
          ctx2d.beginPath(); ctx2d.arc(c.x + c.width / 2, c.y + c.height / 2, c.radius || c.width / 2, 0, Math.PI * 2);
          if (c.type === "DRAW_CIRCLE") { ctx2d.fillStyle = c.color; ctx2d.fill(); } else { ctx2d.strokeStyle = c.color; ctx2d.stroke(); }
        }
      }
      ctx2d.restore();
    }
  }

  const getBrowserRoute = () => {
    const h = window.location.hash || "";
    if (h.startsWith("#/")) return h.slice(1);
    const p = (window.location.pathname || "/") + (window.location.search || "");
    if (!p || p.endsWith(".html")) return "/";
    return p;
  };
  window.__MEME_PUSH_ROUTE__ = (target) => {
    try {
      const nextRoute = target && target.startsWith("/") ? target : ("/" + String(target || ""));
      if (window.location.protocol === "file:") {
        if (window.location.hash !== "#" + nextRoute) window.location.hash = "#" + nextRoute;
      } else {
        const cur = (window.location.pathname || "/") + (window.location.search || "");
        if (cur !== nextRoute) window.history.pushState(null, "", nextRoute);
      }
    } catch (_) {}
  };
  window.addEventListener("popstate", () => {
    if (Mod && Mod._meme_web_set_route) {
      Mod.ccall("meme_web_set_route", "number", ["string"], [getBrowserRoute()]);
      renderFrame();
    }
  });
  window.addEventListener("hashchange", () => {
    if (Mod && Mod._meme_web_set_route) {
      Mod.ccall("meme_web_set_route", "number", ["string"], [getBrowserRoute()]);
      renderFrame();
    }
  });

  window.__MEME_AGENT__ = {
    snapshot: () => Mod ? JSON.parse(Mod.UTF8ToString(Mod._meme_web_get_agent_snapshot())) : null,
    act: (target, action, val = "") => {
      if (!Mod) return 0;
      const res = Mod.ccall("meme_web_agent_act", "number", ["string", "string", "string"], [String(target), action, String(val)]);
      if (Mod._meme_web_tick) Mod._meme_web_tick(0);
      renderFrame();
      return res;
    },
    tick: (ms) => {
      if (!Mod) return 0;
      const dirty = Mod._meme_web_tick(ms);
      if (dirty) renderFrame();
      return dirty;
    }
  };

  window.Module = {
    locateFile(path) {
      return path + ((path.endsWith(".wasm") || path.endsWith(".data")) ? ")HTML" + verQuery + R"HTML(" : "");
    },
    onRuntimeInitialized() {
      Mod = window.Module;
      const splash = document.getElementById("meme-splash");
      if (splash) splash.remove();
      initGl();
      const startWasmApp = () => {
        if (Mod._meme_web_set_route) Mod.ccall("meme_web_set_route", "number", ["string"], [getBrowserRoute()]);
        if (Mod._meme_web_start) Mod._meme_web_start();
        if (Mod._meme_web_set_route) Mod.ccall("meme_web_set_route", "number", ["string"], [getBrowserRoute()]);
        renderFrame();
        let lastRaf = performance.now();
        const loop = (now) => {
          const curNow = now || performance.now();
          const tFps = (Mod && Mod._meme_web_get_target_fps) ? Mod._meme_web_get_target_fps() : 0;
          if (tFps > 0) {
            const minFrameMs = (1000.0 / tFps) - 1.5;
            if ((curNow - lastRaf) < minFrameMs) {
              requestAnimationFrame(loop);
              return;
            }
          }
          const dt = Math.min(50.0, Math.max(1.0, curNow - lastRaf));
          lastRaf = curNow;
          if (navigator.getGamepads && Mod._meme_web_gamepad_update) {
            const gps = navigator.getGamepads();
            const g0 = gps && gps[0];
            if (g0 && g0.connected) {
              let mask = 0;
              for (let i = 0; i < Math.min(16, g0.buttons.length); i++) if (g0.buttons[i] && g0.buttons[i].pressed) mask |= (1 << i);
              const ax = (i) => (g0.axes && i < g0.axes.length) ? g0.axes[i] : 0.0;
              Mod._meme_web_gamepad_update(0, 1, ax(0), ax(1), ax(2), ax(3), ax(4), ax(5), mask);
            } else {
              Mod._meme_web_gamepad_update(0, 0, 0, 0, 0, 0, 0, 0, 0);
            }
          }
          if (Mod._meme_web_tick(dt)) renderFrame();
          requestAnimationFrame(loop);
        };
        requestAnimationFrame(loop);
      };
      if (Mod.FS && Mod.IDBFS) {
        try { Mod.FS.mkdir("/saves"); } catch (_) {}
        try { Mod.FS.mkdir("/memefs"); } catch (_) {}
        try {
          Mod.FS.mount(Mod.IDBFS, {}, "/saves");
          window.__memeIdbfsBusy = true;
          Mod.FS.syncfs(true, () => {
            try { Mod.FS.mkdir("/saves/data"); } catch (_) {}
            try { Mod.FS.mkdir("/saves/cache"); } catch (_) {}
            try { Mod.FS.mkdir("/saves/docs"); } catch (_) {}
            window.__memeIdbfsBusy = false;
            startWasmApp();
          });
          return;
        } catch (_) { window.__memeIdbfsBusy = false; }
      }
      startWasmApp();
    }
  };

  const s = document.createElement("script");
  s.src = ")HTML" + jsFileName + R"HTML(";
  document.body.appendChild(s);

  const pt = (e) => {
    const r = canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  const touchDrag = { active: false, id: -1, startX: 0, startY: 0, lastX: 0, lastY: 0, scrolled: false, vx: 0, vy: 0, raf: 0 };
  const stopInertia = () => {
    if (touchDrag.raf) { cancelAnimationFrame(touchDrag.raf); touchDrag.raf = 0; }
    touchDrag.vx = 0; touchDrag.vy = 0;
  };
  const stepInertia = () => {
    touchDrag.raf = 0;
    if (!Mod || touchDrag.active) return;
    if (Math.abs(touchDrag.vx) <= 0.25 && Math.abs(touchDrag.vy) <= 0.25) return;
    if (Mod._meme_web_scroll(touchDrag.lastX, touchDrag.lastY, touchDrag.vx / 28.0, touchDrag.vy / 28.0)) {
      renderFrame();
      touchDrag.vx *= 0.92;
      touchDrag.vy *= 0.92;
      touchDrag.raf = requestAnimationFrame(stepInertia);
    } else {
      touchDrag.vx = 0; touchDrag.vy = 0;
    }
  };
  canvas.addEventListener("pointermove", (e) => {
    if (!Mod) return;
    if (Mod._meme_web_pointer_delta && (e.movementX || e.movementY)) {
      Mod._meme_web_pointer_delta(e.movementX || 0, e.movementY || 0);
    }
    const [px, py] = pt(e);
    const inGameTouch = Mod._meme_web_is_game_touch_mode && Mod._meme_web_is_game_touch_mode();
    if (touchDrag.active && e.pointerId === touchDrag.id) {
      const dx = px - touchDrag.lastX;
      const dy = py - touchDrag.lastY;
      touchDrag.lastX = px;
      touchDrag.lastY = py;
      if (!inGameTouch && Math.hypot(px - touchDrag.startX, py - touchDrag.startY) > 6) {
        if (Mod._meme_web_scroll(px, py, dx / 28.0, dy / 28.0)) {
          touchDrag.scrolled = true;
          touchDrag.vx = touchDrag.vx * 0.55 + dx * 0.45;
          touchDrag.vy = touchDrag.vy * 0.55 + dy * 0.45;
          renderFrame();
          return;
        }
      }
      if (touchDrag.scrolled) return;
    }
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    if (Mod._meme_web_pointer_move(px, py) && !isImm) renderFrame();
  });
  const pushTouches = (e, phaseCode) => {
    if (!Mod || !Mod._meme_web_touch_event) return;
    if (Mod._meme_web_is_game_touch_mode && Mod._meme_web_is_game_touch_mode() && e.cancelable) e.preventDefault();
    const r = canvas.getBoundingClientRect();
    for (let i = 0; i < e.changedTouches.length; i++) {
      const t = e.changedTouches[i];
      Mod._meme_web_touch_event(t.identifier | 0, t.clientX - r.left, t.clientY - r.top, phaseCode);
    }
    if (!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode())) renderFrame();
  };
  canvas.addEventListener("touchstart", (e) => {
    if (window.__memeUnlockAudio) window.__memeUnlockAudio();
    pushTouches(e, 0);
  }, { passive: false });
  canvas.addEventListener("touchmove", (e) => pushTouches(e, 1), { passive: false });
  canvas.addEventListener("touchend", (e) => pushTouches(e, 2), { passive: false });
  canvas.addEventListener("touchcancel", (e) => pushTouches(e, 3), { passive: false });
  let wantPtrLock = false;
  document.addEventListener("pointerlockchange", () => {
    const isLocked = (document.pointerLockElement === canvas);
    if (!isLocked && document.pointerLockElement === null) {
      wantPtrLock = false;
    }
    if (Mod && Mod._meme_web_set_pointer_locked) {
      Mod._meme_web_set_pointer_locked(isLocked ? 1 : 0);
    }
  });
  document.addEventListener("pointerlockerror", () => {
    if (Mod && Mod._meme_web_set_pointer_locked) {
      Mod._meme_web_set_pointer_locked(0);
    }
  });
  const tryReqPtrLock = () => {
    try {
      if (canvas.requestPointerLock) {
        const res = canvas.requestPointerLock();
        if (res && typeof res.catch === "function") {
          res.catch(() => {
            if (Mod && Mod._meme_web_set_pointer_locked) Mod._meme_web_set_pointer_locked(0);
          });
        }
      }
    } catch (_) {}
  };
  window.__MEME_REQ_PTR_LOCK__ = (on) => {
    wantPtrLock = !!on;
    try {
      if (on) {
        tryReqPtrLock();
      } else if (document.exitPointerLock) {
        document.exitPointerLock();
      }
    } catch (_) {}
  };
  canvas.addEventListener("pointerdown", (e) => {
    if (window.__memeUnlockAudio) window.__memeUnlockAudio();
    if (!Mod) return;
    stopInertia();
    canvas.focus();
    const [px, py] = pt(e);
    if (e.pointerType !== "mouse") {
      if (canvas.setPointerCapture) { try { canvas.setPointerCapture(e.pointerId); } catch (_) {} }
      touchDrag.active = true;
      touchDrag.id = e.pointerId;
      touchDrag.startX = touchDrag.lastX = px;
      touchDrag.startY = touchDrag.lastY = py;
      touchDrag.scrolled = false;
    }
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    const locked = !!(Mod._meme_web_is_pointer_locked && Mod._meme_web_is_pointer_locked());
    Mod._meme_web_pointer_down(px, py, e.button, e.detail || 1);
    if (!isImm || !locked) renderFrame();
  });
  canvas.addEventListener("click", () => {
    if (window.__memeUnlockAudio) window.__memeUnlockAudio();
    if (wantPtrLock && document.pointerLockElement !== canvas) {
      tryReqPtrLock();
    }
  });
  canvas.addEventListener("pointerup", (e) => {
    if (!Mod) return;
    if (canvas.releasePointerCapture) { try { canvas.releasePointerCapture(e.pointerId); } catch (_) {} }
    const [px, py] = pt(e);
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    const locked = !!(Mod._meme_web_is_pointer_locked && Mod._meme_web_is_pointer_locked());
    if (touchDrag.active && e.pointerId === touchDrag.id) {
      touchDrag.active = false;
      if (touchDrag.scrolled) {
        Mod._meme_web_pointer_up(-9999, -9999, e.button);
        touchDrag.scrolled = false;
        if (!isImm) renderFrame();
        if (Math.hypot(touchDrag.vx, touchDrag.vy) > 1.2) {
          touchDrag.raf = requestAnimationFrame(stepInertia);
        }
        return;
      }
    }
    Mod._meme_web_pointer_up(px, py, e.button);
    if (!isImm || !locked) renderFrame();
  });
  canvas.addEventListener("pointercancel", (e) => {
    if (!Mod) return;
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    if (touchDrag.active && e.pointerId === touchDrag.id) {
      touchDrag.active = false;
      touchDrag.scrolled = false;
      stopInertia();
      Mod._meme_web_pointer_up(-9999, -9999, e.button);
      if (!isImm) renderFrame();
      return;
    }
    const [px, py] = pt(e);
    Mod._meme_web_pointer_up(px, py, e.button);
    if (!isImm) renderFrame();
  });
  canvas.addEventListener("contextmenu", (e) => {
    e.preventDefault();
  });
  canvas.addEventListener("wheel", (e) => {
    if (!Mod) return;
    e.preventDefault();
    stopInertia();
    const [px, py] = pt(e);
    const unitScale = e.deltaMode === 1 ? 28.0 : (e.deltaMode === 2 ? Math.max(120, canvas.clientHeight) : 1.0);
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    if (Mod._meme_web_scroll(px, py, (-e.deltaX * unitScale) / 28.0, (-e.deltaY * unitScale) / 28.0) && !isImm) renderFrame();
  }, { passive: false });
  canvas.addEventListener("keydown", async (e) => {
    if (window.__memeUnlockAudio) window.__memeUnlockAudio();
    if (!Mod) return;
    if (e.key === "F11") {
      e.preventDefault();
      window.__memeF11HandledAt = performance.now();
      try {
        if (!document.fullscreenElement) {
          if (document.documentElement.requestFullscreen) {
            const p = document.documentElement.requestFullscreen();
            if (p && typeof p.catch === "function") p.catch(() => {});
          }
        } else if (document.exitFullscreen) {
          const p = document.exitFullscreen();
          if (p && typeof p.catch === "function") p.catch(() => {});
        }
      } catch (_) {}
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v" && navigator.clipboard) {
      try {
        const clip = await navigator.clipboard.readText();
        Mod.ccall("meme_web_set_clipboard", null, ["string"], [clip]);
      } catch (_) {}
    }
    const text = (e.key.length === 1 && !e.ctrlKey && !e.metaKey) ? e.key : "";
    if (e.key === "Tab" || e.key === "Backspace" || e.key === " " || e.key === "Enter" || e.key === "ArrowUp" || e.key === "ArrowDown") e.preventDefault();
    const isImm = !!(Mod._meme_web_is_immediate_mode && Mod._meme_web_is_immediate_mode());
    if (Mod.ccall("meme_web_key_event", "number", ["string", "string", "number", "number", "number", "number"],
        [e.key, text, e.shiftKey ? 1 : 0, e.ctrlKey ? 1 : 0, e.altKey ? 1 : 0, e.metaKey ? 1 : 0]) && !isImm) {
      renderFrame();
    }
    if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "c" || e.key.toLowerCase() === "x") && navigator.clipboard) {
      try {
        const out = Mod.UTF8ToString(Mod._meme_web_get_clipboard());
        if (out) await navigator.clipboard.writeText(out);
      } catch (_) {}
    }
  });
  canvas.addEventListener("keyup", (e) => {
    if (!Mod || !Mod._meme_web_key_up_str) return;
    Mod.ccall("meme_web_key_up_str", null, ["string"], [e.key]);
  });
  window.addEventListener("resize", renderFrame);
})();
</script>
</body>
</html>
)HTML";
}

} // namespace MemeWebHost

extern "C" {

MEME_WEB_EXPORT inline void meme_web_render(float vw, float vh) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return;
    s->input.viewportW = vw;
    s->input.viewportH = vh;
    if (MemeWebHost::g_rerenderFn && !s->isImmediateMode) {
        MemeWebHost::g_rerenderFn();
    } else {
        s->renderFrame(vw, vh);
    }
}

MEME_WEB_EXPORT inline const void *meme_web_get_mesh_vertices() {
    auto *s = MemeWebHost::g_activeSession;
    return (s && !s->lastMesh.vertices.empty()) ? static_cast<const void *>(s->lastMesh.vertices.data()) : nullptr;
}

MEME_WEB_EXPORT inline int meme_web_get_mesh_vertex_count() {
    auto *s = MemeWebHost::g_activeSession;
    return s ? static_cast<int>(s->lastMesh.vertices.size()) : 0;
}

MEME_WEB_EXPORT inline const uint32_t *meme_web_get_mesh_indices() {
    auto *s = MemeWebHost::g_activeSession;
    return (s && !s->lastMesh.indices.empty()) ? s->lastMesh.indices.data() : nullptr;
}

MEME_WEB_EXPORT inline int meme_web_get_mesh_index_count() {
    auto *s = MemeWebHost::g_activeSession;
    return s ? static_cast<int>(s->lastMesh.indices.size()) : 0;
}

MEME_WEB_EXPORT inline const char *meme_web_get_batches_json() {
    auto *s = MemeWebHost::g_activeSession;
    MemeWebHost::g_lastBatchesJson = s ? MemeWebHost::buildBatchesJson(s->lastMesh) : "[]";
    return MemeWebHost::g_lastBatchesJson.c_str();
}

MEME_WEB_EXPORT inline const uint8_t *meme_web_get_atlas_rgba() {
    uint64_t ver = MemeUI::FontAtlas::getAtlasVersion();
    if (MemeWebHost::g_atlasRgba.empty() || MemeWebHost::g_atlasVersion != ver) {
        MemeWebHost::g_atlasRgba = MemeUI::FontAtlas::getRgbaAtlas();
        MemeWebHost::g_atlasVersion = ver;
    }
    return MemeWebHost::g_atlasRgba.data();
}

MEME_WEB_EXPORT inline int meme_web_get_atlas_version() {
    return static_cast<int>(MemeUI::FontAtlas::getAtlasVersion() & 0x7fffffffULL);
}

MEME_WEB_EXPORT inline int meme_web_get_atlas_width() {
    return MemeUI::FontAtlas::ATLAS_W;
}

MEME_WEB_EXPORT inline int meme_web_get_atlas_height() {
    return MemeUI::FontAtlas::ATLAS_H;
}

MEME_WEB_EXPORT inline const char *meme_web_get_commands_json() {
    auto *s = MemeWebHost::g_activeSession;
    MemeWebHost::g_lastCommandsJson = s ? MemeUI::gpuDrawCmdsToJson(s->lastCmds) : "[]";
    return MemeWebHost::g_lastCommandsJson.c_str();
}

MEME_WEB_EXPORT inline const char *meme_web_get_hit_regions_json() {
    auto *s = MemeWebHost::g_activeSession;
    MemeWebHost::g_lastHitsJson = s ? MemeUI::hitRegionsToJsonStr(s->lastHits) : "[]";
    return MemeWebHost::g_lastHitsJson.c_str();
}

MEME_WEB_EXPORT inline const char *meme_web_get_agent_snapshot() {
    auto *s = MemeWebHost::g_activeSession;
    MemeWebHost::g_lastAgentJson = s ? s->agentSnapshotJson() : "{}";
    return MemeWebHost::g_lastAgentJson.c_str();
}

MEME_WEB_EXPORT inline int meme_web_pointer_move(float x, float y) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    bool ch = s->handlePointerMove(x, y);
    if (ch && !s->isImmediateMode && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ch ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_pointer_down(float x, float y, int btn, int clicks) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    bool ch = s->handlePointerDown(x, y, btn, clicks);
    if (!s->isImmediateMode && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ch ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_pointer_up(float x, float y, int btn) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    bool ch = s->handlePointerUp(x, y, btn);
    if (!s->isImmediateMode && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ch ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_scroll(float x, float y, float dx, float dy) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    bool ch = s->handleScroll(x, y, dx, dy);
    if (ch && !s->isImmediateMode && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ch ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_key_event(const char *key, const char *text, int shift, int ctrl, int alt, int meta) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    MemeUI::UiKeyEvent kev;
    kev.key = key ? key : "";
    kev.text = text ? text : "";
    kev.shift = shift != 0;
    kev.ctrl = ctrl != 0;
    kev.alt = alt != 0;
    kev.meta = meta != 0;
    s->input.recordKeyDown(kev.key);
    bool ch = s->handleKeyEvent(kev) || s->isImmediateMode;
    if (ch && !s->isImmediateMode && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ch ? 1 : 0;
}

MEME_WEB_EXPORT inline void meme_web_key_up_str(const char *key) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s || !key) return;
    s->input.recordKeyUp(key);
    s->needsRender = true;
}

MEME_WEB_EXPORT inline void meme_web_pointer_delta(double dx, double dy) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return;
    s->input.mouseDeltaX += dx;
    s->input.mouseDeltaY += dy;
}

MEME_WEB_EXPORT inline void meme_web_set_pointer_locked(int locked) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return;
    s->input.pointerLocked = (locked != 0);
}

MEME_WEB_EXPORT inline int meme_web_is_pointer_locked() {
    auto *s = MemeWebHost::g_activeSession;
    return (s && s->input.pointerLocked) ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_is_game_touch_mode() {
    auto *s = MemeWebHost::g_activeSession;
    return (s && s->input.gameTouchMode) ? 1 : 0;
}

MEME_WEB_EXPORT inline void meme_web_touch_event(int id, double x, double y, int phaseCode) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return;
    const char *ph = phaseCode == 0 ? "down" : (phaseCode == 1 ? "move" : (phaseCode == 2 ? "up" : "cancel"));
    bool found = false;
    for (auto &tp : s->input.touches) {
        if (tp.id == static_cast<int64_t>(id)) {
            tp.dx += (x - tp.x); tp.dy += (y - tp.y);
            tp.x = x; tp.y = y; tp.phase = ph;
            found = true; break;
        }
    }
    if (!found) {
        MemeUI::UiInputState::TouchPoint nt;
        nt.id = static_cast<int64_t>(id); nt.x = x; nt.y = y; nt.phase = ph;
        s->input.touches.push_back(std::move(nt));
    }
    s->needsRender = true;
}

MEME_WEB_EXPORT inline void meme_web_gamepad_update(int id, int connected, double a0, double a1, double a2, double a3, double a4, double a5, int btnMask) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return;
    if (!connected) { s->input.gamepads.clear(); return; }
    if (s->input.gamepads.empty()) s->input.gamepads.resize(1);
    auto &gp = s->input.gamepads[0];
    gp.id = id; gp.connected = true;
    gp.axes = {a0, a1, a2, a3, a4, a5};
    gp.buttons.resize(16);
    for (int i = 0; i < 16; ++i) gp.buttons[static_cast<size_t>(i)] = ((btnMask >> i) & 1) != 0;
}

MEME_WEB_EXPORT inline const char *meme_web_get_3d_passes_json() {
    static std::string s_json;
    auto *s = MemeWebHost::g_activeSession;
    if (!s || s->gfxPasses.empty()) { s_json = "[]"; return s_json.c_str(); }
    std::ostringstream oss;
    oss << "[";
    for (size_t i = 0; i < s->gfxPasses.size(); ++i) {
        const auto &p = s->gfxPasses[i];
        if (i > 0) oss << ",";
        oss << "{\"skyR\":" << p.skyR << ",\"skyG\":" << p.skyG << ",\"skyB\":" << p.skyB
            << ",\"camX\":" << p.camX << ",\"camY\":" << p.camY << ",\"camZ\":" << p.camZ
            << ",\"yaw\":" << p.yaw << ",\"pitch\":" << p.pitch << ",\"fovDeg\":" << p.fovDeg
            << ",\"nearZ\":" << p.nearZ << ",\"farZ\":" << p.farZ
            << ",\"fogStart\":" << p.fogStart << ",\"fogEnd\":" << p.fogEnd << ",\"cmds\":[";
        for (size_t j = 0; j < p.drawCmds.size(); ++j) {
            const auto &c = p.drawCmds[j];
            if (j > 0) oss << ",";
            oss << "{\"mesh\":" << c.meshId << ",\"tex\":" << c.texId
                << ",\"mx\":" << c.modelX << ",\"my\":" << c.modelY << ",\"mz\":" << c.modelZ
                << ",\"ry\":" << c.rotY << ",\"sc\":" << c.scale
                << ",\"rx\":" << c.rotX << ",\"rz\":" << c.rotZ
                << ",\"mode\":" << c.passMode << "}";
        }
        oss << "]}";
    }
    oss << "]";
    s_json = oss.str();
    return s_json.c_str();
}

MEME_WEB_EXPORT inline int meme_web_get_3d_tex_version(int texId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    auto it = s->gfxTextures.find(texId);
    return it == s->gfxTextures.end() ? 0 : static_cast<int>(it->second.version);
}
MEME_WEB_EXPORT inline int meme_web_get_3d_tex_width(int texId) {
    auto *s = MemeWebHost::g_activeSession;
    auto it = s ? s->gfxTextures.find(texId) : decltype(s->gfxTextures.end()){};
    return (!s || it == s->gfxTextures.end()) ? 0 : it->second.width;
}
MEME_WEB_EXPORT inline int meme_web_get_3d_tex_height(int texId) {
    auto *s = MemeWebHost::g_activeSession;
    auto it = s ? s->gfxTextures.find(texId) : decltype(s->gfxTextures.end()){};
    return (!s || it == s->gfxTextures.end()) ? 0 : it->second.height;
}
MEME_WEB_EXPORT inline int meme_web_get_3d_tex_nearest(int texId) {
    auto *s = MemeWebHost::g_activeSession;
    auto it = s ? s->gfxTextures.find(texId) : decltype(s->gfxTextures.end()){};
    return (!s || it == s->gfxTextures.end() || it->second.nearestFilter) ? 1 : 0;
}
MEME_WEB_EXPORT inline const uint8_t *meme_web_get_3d_tex_rgba(int texId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return nullptr;
    auto it = s->gfxTextures.find(texId);
    return (it == s->gfxTextures.end() || it->second.rgba.empty()) ? nullptr : it->second.rgba.data();
}
MEME_WEB_EXPORT inline int meme_web_get_3d_mesh_version(int meshId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    auto it = s->gfxMeshes.find(meshId);
    return it == s->gfxMeshes.end() ? 0 : static_cast<int>(it->second.version);
}
MEME_WEB_EXPORT inline const void *meme_web_get_3d_vertex_ptr(int meshId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return nullptr;
    auto it = s->gfxMeshes.find(meshId);
    return (it == s->gfxMeshes.end() || it->second.vertexBytes.empty()) ? nullptr : it->second.vertexBytes.data();
}
MEME_WEB_EXPORT inline int meme_web_get_3d_vertex_bytes(int meshId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    auto it = s->gfxMeshes.find(meshId);
    return it == s->gfxMeshes.end() ? 0 : static_cast<int>(it->second.vertexBytes.size());
}
MEME_WEB_EXPORT inline const void *meme_web_get_3d_index_ptr(int meshId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return nullptr;
    auto it = s->gfxMeshes.find(meshId);
    return (it == s->gfxMeshes.end() || it->second.indexBytes.empty()) ? nullptr : it->second.indexBytes.data();
}
MEME_WEB_EXPORT inline int meme_web_get_3d_index_bytes(int meshId) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    auto it = s->gfxMeshes.find(meshId);
    return it == s->gfxMeshes.end() ? 0 : static_cast<int>(it->second.indexBytes.size());
}

MEME_WEB_EXPORT inline int meme_web_is_immediate_mode() {
    auto *s = MemeWebHost::g_activeSession;
    return (s && s->isImmediateMode) ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_get_3d_pass_count() {
    auto *s = MemeWebHost::g_activeSession;
    return s ? static_cast<int>(s->gfxPasses.size()) : 0;
}

MEME_WEB_EXPORT inline const float *meme_web_get_3d_pass_floats_ptr(int passIdx) {
    static float s_pf[13];
    auto *s = MemeWebHost::g_activeSession;
    if (!s || passIdx < 0 || static_cast<size_t>(passIdx) >= s->gfxPasses.size()) {
        std::memset(s_pf, 0, sizeof(s_pf));
        return s_pf;
    }
    const auto &p = s->gfxPasses[static_cast<size_t>(passIdx)];
    s_pf[0] = p.skyR; s_pf[1] = p.skyG; s_pf[2] = p.skyB;
    s_pf[3] = p.camX; s_pf[4] = p.camY; s_pf[5] = p.camZ;
    s_pf[6] = p.yaw;  s_pf[7] = p.pitch; s_pf[8] = p.fovDeg;
    s_pf[9] = p.nearZ; s_pf[10] = p.farZ; s_pf[11] = p.fogStart; s_pf[12] = p.fogEnd;
    return s_pf;
}

MEME_WEB_EXPORT inline int meme_web_get_3d_cmd_count(int passIdx) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s || passIdx < 0 || static_cast<size_t>(passIdx) >= s->gfxPasses.size()) return 0;
    return static_cast<int>(s->gfxPasses[static_cast<size_t>(passIdx)].drawCmds.size());
}

MEME_WEB_EXPORT inline const int32_t *meme_web_get_3d_cmd_ints_ptr(int passIdx) {
    static std::vector<int32_t> s_ci;
    s_ci.clear();
    auto *s = MemeWebHost::g_activeSession;
    if (!s || passIdx < 0 || static_cast<size_t>(passIdx) >= s->gfxPasses.size()) return nullptr;
    const auto &cmds = s->gfxPasses[static_cast<size_t>(passIdx)].drawCmds;
    s_ci.reserve(cmds.size() * 3);
    for (const auto &c : cmds) {
        s_ci.push_back(static_cast<int32_t>(c.meshId));
        s_ci.push_back(static_cast<int32_t>(c.texId));
        s_ci.push_back(static_cast<int32_t>(c.passMode));
    }
    return s_ci.empty() ? nullptr : s_ci.data();
}

MEME_WEB_EXPORT inline const float *meme_web_get_3d_cmd_floats_ptr(int passIdx) {
    static std::vector<float> s_cf;
    s_cf.clear();
    auto *s = MemeWebHost::g_activeSession;
    if (!s || passIdx < 0 || static_cast<size_t>(passIdx) >= s->gfxPasses.size()) return nullptr;
    const auto &cmds = s->gfxPasses[static_cast<size_t>(passIdx)].drawCmds;
    s_cf.reserve(cmds.size() * 7);
    for (const auto &c : cmds) {
        s_cf.push_back(c.modelX);
        s_cf.push_back(c.modelY);
        s_cf.push_back(c.modelZ);
        s_cf.push_back(c.rotY);
        s_cf.push_back(c.scale);
        s_cf.push_back(c.rotX);
        s_cf.push_back(c.rotZ);
    }
    return s_cf.empty() ? nullptr : s_cf.data();
}

MEME_WEB_EXPORT inline int meme_web_tick(double deltaMs) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s) return 0;
    return (s->tick(deltaMs) || s->isImmediateMode || s->needsRender) ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_get_target_fps() {
    auto *s = MemeWebHost::g_activeSession;
    return s ? s->targetFps : 0;
}

MEME_WEB_EXPORT inline void meme_web_set_clipboard(const char *txt) {
    MemeWebHost::g_clipboardBuf = txt ? txt : "";
}

MEME_WEB_EXPORT inline const char *meme_web_get_clipboard() {
    return MemeWebHost::g_clipboardBuf.c_str();
}

MEME_WEB_EXPORT inline int meme_web_agent_act(const char *target, const char *action, const char *val) {
    auto *s = MemeWebHost::g_activeSession;
    if (!s || !action) return 0;
    std::string tgt = target ? target : "";
    std::string act = action;
    std::string v = val ? val : "";
    int tid = 0; std::string tkey;
    try { tid = std::stoi(tgt); } catch (...) {}
    if (tid <= 0) {
        for (const auto &hr : s->lastHits) {
            if (hr.nodeKey == tgt || hr.testId == tgt || hr.accessibleName == tgt) { tid = hr.id; tkey = hr.nodeKey; break; }
        }
    } else if (const auto *hr = s->findRegionById(tid)) {
        tkey = hr->nodeKey;
    }
    bool ok = false;
    if (act == "focus") {
        s->interaction.focusedId = tid; s->interaction.focusedKey = tkey; s->interaction.focusVisible = true;
        ok = !tkey.empty();
    } else if (act == "type") {
        if (!tkey.empty()) { s->interaction.focusedId = tid; s->interaction.focusedKey = tkey; }
        for (char c : v) { MemeUI::UiKeyEvent kev; kev.text = kev.key = std::string(1, c); ok = s->handleKeyEvent(kev) || ok; }
    } else if (act == "keydown" || act == "key") {
        if (!tkey.empty()) { s->interaction.focusedId = tid; s->interaction.focusedKey = tkey; }
        MemeUI::UiKeyEvent kev; kev.key = v; if (v.size() == 1) kev.text = v;
        ok = s->handleKeyEvent(kev);
    } else if (tid > 0) {
        double nv = 0.0; try { nv = std::stod(v); } catch (...) {}
        ok = s->dispatchEventOnNode(tid, act, v, nv);
    }
    if (MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
    return ok ? 1 : 0;
}

MEME_WEB_EXPORT inline int meme_web_set_route(const char *path) {
    std::string route = path ? path : "/";
    if (MemeWebHost::g_setRouteFn) {
        bool changed = MemeWebHost::g_setRouteFn(route);
        if (changed && MemeWebHost::g_rerenderFn) MemeWebHost::g_rerenderFn();
        return changed ? 1 : 0;
    }
    return 0;
}

} // extern "C"
