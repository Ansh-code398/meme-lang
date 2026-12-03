#pragma once

#if defined(__linux__) && !defined(__ANDROID__)

#include <dlfcn.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <unistd.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "../../ui/MemeUiTypes.h"
#include "../../ui/MemeUiTessellator.h"
#include "../../ui/MemeUiRuntime.h"
#include "../../platform/MemeNativeApis.h"

namespace MemeUI {

namespace LinuxHostDetail {

// Minimal X11 ABI types (binary-compatible with Xlib64)
using XDisplay = void;
using XWindow = unsigned long;
using XVisualID = unsigned long;
using XColormap = unsigned long;
using XAtom = unsigned long;
using XGC = void *;

struct XSetWindowAttrs {
    unsigned long background_pixmap;
    unsigned long background_pixel;
    unsigned long border_pixmap;
    unsigned long border_pixel;
    int bit_gravity;
    int win_gravity;
    int backing_store;
    unsigned long backing_planes;
    unsigned long backing_pixel;
    int save_under;
    long event_mask;
    long do_not_propagate_mask;
    int override_redirect;
    XColormap colormap;
    unsigned long cursor;
};

struct XWinAttributes {
    int x, y, width, height, border_width, depth;
    void *visual;
    XWindow root;
    int c_class;
    int bit_gravity, win_gravity, backing_store;
    unsigned long backing_planes, backing_pixel;
    int save_under;
    XColormap colormap;
    int map_installed, map_state;
    long all_event_masks, your_event_mask, do_not_propagate_mask;
    int override_redirect;
    void *screen;
};

struct XImageRaw {
    int width, height, xoffset, format;
    char *data;
    int byte_order, bitmap_unit, bitmap_bit_order, bitmap_pad;
    int depth, bytes_per_line, bits_per_pixel;
    unsigned long red_mask, green_mask, blue_mask;
    void *obdata;
};

struct XKeyEv {
    int type;
    unsigned long serial;
    int send_event;
    XDisplay *display;
    XWindow window, root, subwindow;
    unsigned long time;
    int x, y, x_root, y_root;
    unsigned int state, keycode, same_screen;
};

struct XButtonEv {
    int type;
    unsigned long serial;
    int send_event;
    XDisplay *display;
    XWindow window, root, subwindow;
    unsigned long time;
    int x, y, x_root, y_root;
    unsigned int state, button, same_screen;
};

struct XMotionEv {
    int type;
    unsigned long serial;
    int send_event;
    XDisplay *display;
    XWindow window, root, subwindow;
    unsigned long time;
    int x, y, x_root, y_root;
    unsigned int state;
    char is_hint;
    int same_screen;
};

struct XConfigureEv {
    int type;
    unsigned long serial;
    int send_event;
    XDisplay *display;
    XWindow event, window;
    int x, y, width, height, border_width;
    XWindow above;
    int override_redirect;
};

struct XClientMsgEv {
    int type;
    unsigned long serial;
    int send_event;
    XDisplay *display;
    XWindow window;
    XAtom message_type;
    int format;
    union {
        char b[20];
        short s[10];
        long l[5];
    } data;
};

union XEvUnion {
    int type;
    XKeyEv xkey;
    XButtonEv xbutton;
    XMotionEv xmotion;
    XConfigureEv xconfigure;
    XClientMsgEv xclient;
    long pad[24];
};

struct LinuxMat4 { float m[16]; };

inline LinuxMat4 mulLinMat4(const LinuxMat4 &a, const LinuxMat4 &b) {
    LinuxMat4 r{};
    for (int col = 0; col < 4; ++col)
        for (int row = 0; row < 4; ++row)
            r.m[col * 4 + row] = a.m[0 * 4 + row] * b.m[col * 4 + 0] + a.m[1 * 4 + row] * b.m[col * 4 + 1] +
                                 a.m[2 * 4 + row] * b.m[col * 4 + 2] + a.m[3 * 4 + row] * b.m[col * 4 + 3];
    return r;
}
inline LinuxMat4 buildLinPersp(float fovDeg, float aspect, float nz, float fz) {
    float f = 1.0f / std::tan(std::clamp(fovDeg, 10.0f, 170.0f) * (3.1415926535f / 360.0f));
    nz = std::max(0.01f, nz); fz = std::max(nz + 0.1f, fz);
    LinuxMat4 p{}; p.m[0] = f / std::max(0.01f, aspect); p.m[5] = f;
    p.m[10] = -(fz + nz) / (fz - nz); p.m[11] = -1.0f; p.m[14] = -(2.0f * fz * nz) / (fz - nz);
    return p;
}
inline LinuxMat4 buildLinView(float cx, float cy, float cz, float yaw, float pitch) {
    float cp = std::cos(pitch), sp = std::sin(pitch), cyaw = std::cos(yaw), syaw = std::sin(yaw);
    float fx = syaw * cp, fy = sp, fz = -cyaw * cp;
    float rx = cyaw, ry = 0.0f, rz = syaw;
    float ux = ry * fz - rz * fy, uy = rz * fx - rx * fz, uz = rx * fy - ry * fx;
    LinuxMat4 v{};
    v.m[0] = rx; v.m[4] = ry; v.m[8] = rz; v.m[12] = -(rx * cx + ry * cy + rz * cz);
    v.m[1] = ux; v.m[5] = uy; v.m[9] = uz; v.m[13] = -(ux * cx + uy * cy + uz * cz);
    v.m[2] = -fx; v.m[6] = -fy; v.m[10] = -fz; v.m[14] = (fx * cx + fy * cy + fz * cz);
    v.m[15] = 1.0f;
    return v;
}
inline LinuxMat4 buildLinModel(float mx, float my, float mz, float rotY, float scale, float rotX = 0.0f, float rotZ = 0.0f) {
    float cx = std::cos(rotX), sx = std::sin(rotX);
    float cy = std::cos(rotY), sy = std::sin(rotY);
    float cz = std::cos(rotZ), sz = std::sin(rotZ);
    LinuxMat4 m{};
    m.m[0]  = (cy * cz + sy * sx * sz) * scale;
    m.m[1]  = (cx * sz) * scale;
    m.m[2]  = (-sy * cz + cy * sx * sz) * scale;
    m.m[4]  = (-cy * sz + sy * sx * cz) * scale;
    m.m[5]  = (cx * cz) * scale;
    m.m[6]  = (sy * sz + cy * sx * cz) * scale;
    m.m[8]  = (sy * cx) * scale;
    m.m[9]  = (-sx) * scale;
    m.m[10] = (cy * cx) * scale;
    m.m[12] = mx; m.m[13] = my; m.m[14] = mz; m.m[15] = 1.0f;
    return m;
}

struct LinCachedTex { uint64_t version = 0; unsigned int glId = 0; };
struct LinCachedMesh { uint64_t version = 0; unsigned int vbo = 0; unsigned int ibo = 0; int indexCount = 0; };

struct LinAudioVoice {
    std::vector<int16_t> samples;
    int sampleRate = 22050;
    double pos = 0.0, step = 1.0, volume = 1.0;
};

struct LinuxAudioMixer {
    std::mutex mu;
    std::vector<LinAudioVoice> voices;
    bool running = false;
    bool threadStarted = false;
    std::thread th;

    static LinuxAudioMixer &shared() {
        static LinuxAudioMixer inst;
        return inst;
    }

    void startIfNeeded() {
        std::lock_guard<std::mutex> lk(mu);
        if (threadStarted) return;
        threadStarted = true;
        running = true;
        th = std::thread([this]() {
            struct PaSpec { uint32_t format; uint32_t rate; uint8_t channels; };
            void *paLib = dlopen("libpulse-simple.so.0", RTLD_LAZY);
            void *paConn = nullptr;
            int (*pPaWrite)(void *, const void *, size_t, int *) = nullptr;
            void (*pPaFree)(void *) = nullptr;
            if (paLib) {
                using PaNewFn = void *(*)(const char *, const char *, int, const char *, const char *, const PaSpec *, const void *, const void *, int *);
                auto pNew = reinterpret_cast<PaNewFn>(dlsym(paLib, "pa_simple_new"));
                pPaWrite = reinterpret_cast<int (*)(void *, const void *, size_t, int *)>(dlsym(paLib, "pa_simple_write"));
                pPaFree = reinterpret_cast<void (*)(void *)>(dlsym(paLib, "pa_simple_free"));
                if (pNew && pPaWrite) {
                    PaSpec ss{3 /*PA_SAMPLE_S16LE*/, 44100, 1};
                    int err = 0;
                    paConn = pNew(nullptr, "MEMElang", 1 /*PLAYBACK*/, nullptr, "audio", &ss, nullptr, nullptr, &err);
                }
            }
            void *alsaLib = (!paConn) ? dlopen("libasound.so.2", RTLD_LAZY) : nullptr;
            void *pcm = nullptr;
            long (*pAlsaWrite)(void *, const void *, unsigned long) = nullptr;
            int (*pAlsaRecover)(void *, int, int) = nullptr;
            int (*pAlsaClose)(void *) = nullptr;
            if (alsaLib) {
                auto pOpen = reinterpret_cast<int (*)(void **, const char *, int, int)>(dlsym(alsaLib, "snd_pcm_open"));
                auto pParams = reinterpret_cast<int (*)(void *, int, int, unsigned int, unsigned int, int, unsigned int)>(dlsym(alsaLib, "snd_pcm_set_params"));
                pAlsaWrite = reinterpret_cast<long (*)(void *, const void *, unsigned long)>(dlsym(alsaLib, "snd_pcm_writei"));
                pAlsaRecover = reinterpret_cast<int (*)(void *, int, int)>(dlsym(alsaLib, "snd_pcm_recover"));
                pAlsaClose = reinterpret_cast<int (*)(void *)>(dlsym(alsaLib, "snd_pcm_close"));
                if (pOpen && pParams && pAlsaWrite && pOpen(&pcm, "default", 0, 0) == 0 && pcm) {
                    pParams(pcm, 2 /*S16_LE*/, 3 /*RW_INTERLEAVED*/, 1, 44100, 1, 50000);
                } else {
                    pcm = nullptr;
                }
            }
            constexpr int kFrames = 1024;
            int16_t out[kFrames];
            std::vector<int32_t> acc(kFrames, 0);
            while (running) {
                bool hasVoices = false;
                std::fill(acc.begin(), acc.end(), 0);
                {
                    std::lock_guard<std::mutex> vlk(mu);
                    hasVoices = !voices.empty();
                    for (size_t vi = 0; vi < voices.size();) {
                        auto &v = voices[vi];
                        if (v.samples.empty() || v.pos >= static_cast<double>(v.samples.size())) {
                            voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                            continue;
                        }
                        for (int i = 0; i < kFrames && v.pos < static_cast<double>(v.samples.size()); ++i) {
                            size_t idx0 = static_cast<size_t>(v.pos);
                            size_t idx1 = (idx0 + 1 < v.samples.size()) ? (idx0 + 1) : idx0;
                            double frac = v.pos - static_cast<double>(idx0);
                            double sample = static_cast<double>(v.samples[idx0]) * (1.0 - frac) +
                                            static_cast<double>(v.samples[idx1]) * frac;
                            acc[static_cast<size_t>(i)] += static_cast<int32_t>(sample * v.volume * 1.35);
                            v.pos += v.step;
                        }
                        if (v.pos >= static_cast<double>(v.samples.size())) voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                        else ++vi;
                    }
                }
                if (!hasVoices) {
                    usleep(12000);
                    continue;
                }
                for (int i = 0; i < kFrames; ++i) out[i] = static_cast<int16_t>(std::clamp(acc[static_cast<size_t>(i)], -32767, 32767));
                if (paConn && pPaWrite) {
                    int err = 0;
                    pPaWrite(paConn, out, sizeof(out), &err);
                } else if (pcm && pAlsaWrite) {
                    long r = pAlsaWrite(pcm, out, kFrames);
                    if (r < 0 && pAlsaRecover) pAlsaRecover(pcm, static_cast<int>(r), 1);
                } else {
                    usleep(20000);
                }
            }
            if (paConn && pPaFree) pPaFree(paConn);
            if (paLib) dlclose(paLib);
            if (pcm && pAlsaClose) pAlsaClose(pcm);
            if (alsaLib) dlclose(alsaLib);
        });
    }

    bool enqueueVoice(int soundId, double volume, double pitch) {
        MemeNative::RuntimeState::PcmBuffer copy;
        {
            std::lock_guard<std::mutex> slk(MemeNative::state().mu);
            auto it = MemeNative::state().pcmBuffers.find(soundId);
            if (it == MemeNative::state().pcmBuffers.end()) return false;
            copy = it->second;
        }
        startIfNeeded();
        LinAudioVoice v;
        v.samples = std::move(copy.samples);
        v.sampleRate = copy.sampleRate;
        v.step = std::clamp(pitch, 0.1, 4.0) * (static_cast<double>(std::max(1000, copy.sampleRate)) / 44100.0);
        v.volume = std::clamp(volume, 0.0, 1.0);
        std::lock_guard<std::mutex> lk(mu);
        if (voices.size() < 24) voices.push_back(std::move(v));
        return true;
    }

    void stop() {
        { std::lock_guard<std::mutex> lk(mu); running = false; }
        if (th.joinable()) th.join();
    }
};

inline void rasterize3dSoftware(const std::vector<Gfx3dCameraPass> &passes,
                                const std::unordered_map<int, Gfx3dTextureData> &textures,
                                const std::unordered_map<int, Gfx3dMeshData> &meshes,
                                int width, int height, std::vector<uint32_t> &fb) {
    if (width <= 0 || height <= 0) return;
    const auto &fp = passes.front();
    uint32_t skyCol = (0xFFu << 24) |
                      (static_cast<uint32_t>(std::clamp(fp.skyR, 0.0f, 1.0f) * 255.0f) << 16) |
                      (static_cast<uint32_t>(std::clamp(fp.skyG, 0.0f, 1.0f) * 255.0f) << 8) |
                      static_cast<uint32_t>(std::clamp(fp.skyB, 0.0f, 1.0f) * 255.0f);
    fb.assign(static_cast<size_t>(width) * static_cast<size_t>(height), skyCol);
    std::vector<float> zBuf(static_cast<size_t>(width) * static_cast<size_t>(height), 1.0f);

    float aspect = static_cast<float>(width) / std::max(1.0f, static_cast<float>(height));
    for (const auto &p : passes) {
        LinuxMat4 vp = mulLinMat4(buildLinPersp(p.fovDeg, aspect, p.nearZ, p.farZ), buildLinView(p.camX, p.camY, p.camZ, p.yaw, p.pitch));
        for (int mode = 0; mode <= 2; ++mode) {
            for (const auto &dc : p.drawCmds) {
                if (dc.passMode != mode) continue;
                auto mit = meshes.find(dc.meshId);
                if (mit == meshes.end() || mit->second.vertexBytes.empty() || mit->second.indexBytes.empty()) continue;
                size_t vc = mit->second.vertexBytes.size() / sizeof(Gfx3dVertex);
                size_t ic = mit->second.indexBytes.size() / sizeof(uint32_t);
                const auto *verts = reinterpret_cast<const Gfx3dVertex *>(mit->second.vertexBytes.data());
                const auto *inds = reinterpret_cast<const uint32_t *>(mit->second.indexBytes.data());
                auto tit = textures.find(dc.texId);
                const Gfx3dTextureData *tex = (tit != textures.end() && tit->second.width > 0 && tit->second.height > 0) ? &tit->second : nullptr;
                LinuxMat4 mvp = mulLinMat4(vp, buildLinModel(dc.modelX, dc.modelY, dc.modelZ, dc.rotY, dc.scale, dc.rotX, dc.rotZ));

                for (size_t i = 0; i + 2 < ic; i += 3) {
                    if (inds[i] >= vc || inds[i + 1] >= vc || inds[i + 2] >= vc) continue;
                    const Gfx3dVertex &v0 = verts[inds[i]], &v1 = verts[inds[i + 1]], &v2 = verts[inds[i + 2]];
                    auto xform = [&](const Gfx3dVertex &v, float &sx, float &sy, float &sz) -> bool {
                        float cx = mvp.m[0]*v.x + mvp.m[4]*v.y + mvp.m[8]*v.z + mvp.m[12];
                        float cy = mvp.m[1]*v.x + mvp.m[5]*v.y + mvp.m[9]*v.z + mvp.m[13];
                        float cz = mvp.m[2]*v.x + mvp.m[6]*v.y + mvp.m[10]*v.z + mvp.m[14];
                        float cw = mvp.m[3]*v.x + mvp.m[7]*v.y + mvp.m[11]*v.z + mvp.m[15];
                        if (cw <= 0.01f) return false;
                        float invW = 1.0f / cw;
                        sx = (cx * invW * 0.5f + 0.5f) * width;
                        sy = (0.5f - cy * invW * 0.5f) * height;
                        sz = cz * invW * 0.5f + 0.5f;
                        return true;
                    };
                    float sx0, sy0, sz0, sx1, sy1, sz1, sx2, sy2, sz2;
                    if (!xform(v0, sx0, sy0, sz0) || !xform(v1, sx1, sy1, sz1) || !xform(v2, sx2, sy2, sz2)) continue;
                    float area = (sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0);
                    if (std::abs(area) < 0.01f) continue;
                    float invArea = 1.0f / area;
                    int x0 = std::max(0, static_cast<int>(std::floor(std::min({sx0, sx1, sx2}))));
                    int x1 = std::min(width - 1, static_cast<int>(std::ceil(std::max({sx0, sx1, sx2}))));
                    int y0 = std::max(0, static_cast<int>(std::floor(std::min({sy0, sy1, sy2}))));
                    int y1 = std::min(height - 1, static_cast<int>(std::ceil(std::max({sy0, sy1, sy2}))));
                    for (int py = y0; py <= y1; ++py) {
                        for (int px = x0; px <= x1; ++px) {
                            float fx = px + 0.5f, fy = py + 0.5f;
                            float w0 = ((sx1 - fx) * (sy2 - fy) - (sy1 - fy) * (sx2 - fx)) * invArea;
                            float w1 = ((sx2 - fx) * (sy0 - fy) - (sy2 - fy) * (sx0 - fx)) * invArea;
                            float w2 = 1.0f - w0 - w1;
                            if (w0 < 0 || w1 < 0 || w2 < 0) continue;
                            float pz = w0 * sz0 + w1 * sz1 + w2 * sz2;
                            size_t pidx = static_cast<size_t>(py) * width + px;
                            if (pz >= zBuf[pidx] || pz < 0.0f || pz > 1.0f) continue;
                            float u = w0 * v0.u + w1 * v1.u + w2 * v2.u;
                            float v = w0 * v0.v + w1 * v1.v + w2 * v2.v;
                            uint8_t tr = 255, tg = 255, tb = 255, ta = 255;
                            if (tex) {
                                int tx = std::clamp(static_cast<int>(u * tex->width) % tex->width, 0, tex->width - 1);
                                int ty = std::clamp(static_cast<int>(v * tex->height) % tex->height, 0, tex->height - 1);
                                size_t toff = (static_cast<size_t>(ty) * tex->width + tx) * 4;
                                tr = tex->rgba[toff]; tg = tex->rgba[toff + 1]; tb = tex->rgba[toff + 2]; ta = tex->rgba[toff + 3];
                            }
                            if (mode == 1 && ta < 128) continue;
                            if (mode != 2) zBuf[pidx] = pz;
                            uint8_t cr = static_cast<uint8_t>(std::clamp((w0*(v0.rgba&255) + w1*(v1.rgba&255) + w2*(v2.rgba&255)) * tr / 255.0f, 0.0f, 255.0f));
                            uint8_t cg = static_cast<uint8_t>(std::clamp((w0*((v0.rgba>>8)&255) + w1*((v1.rgba>>8)&255) + w2*((v2.rgba>>8)&255)) * tg / 255.0f, 0.0f, 255.0f));
                            uint8_t cb = static_cast<uint8_t>(std::clamp((w0*((v0.rgba>>16)&255) + w1*((v1.rgba>>16)&255) + w2*((v2.rgba>>16)&255)) * tb / 255.0f, 0.0f, 255.0f));
                            fb[pidx] = (0xFFu << 24) | (static_cast<uint32_t>(cr) << 16) | (static_cast<uint32_t>(cg) << 8) | cb;
                        }
                    }
                }
            }
        }
    }
}

inline std::string mapLinuxKeySym(unsigned long ksym, const char *buf, int len) {
    if (ksym == 0xFF51) return "Left";
    if (ksym == 0xFF52) return "Up";
    if (ksym == 0xFF53) return "Right";
    if (ksym == 0xFF54) return "Down";
    if (ksym == 0xFF08) return "Backspace";
    if (ksym == 0xFFFF) return "Delete";
    if (ksym == 0xFF0D) return "Enter";
    if (ksym == 0xFF09) return "Tab";
    if (ksym == 0xFF1B) return "Escape";
    if (ksym == 0xFFE1 || ksym == 0xFFE2) return "Shift";
    if (ksym == 0xFFE3 || ksym == 0xFFE4) return "Control";
    if (ksym == 0xFFE9 || ksym == 0xFFEA) return "Alt";
    if (ksym == 0xFFEB || ksym == 0xFFEC) return "Meta";
    if (ksym >= 0xFFBE && ksym <= 0xFFC9) return "F" + std::to_string(1 + static_cast<int>(ksym - 0xFFBE));
    if (ksym == 0x0020) return "Space";
    if (ksym >= 'a' && ksym <= 'z') return std::string(1, static_cast<char>(ksym - 'a' + 'A'));
    if (ksym >= 'A' && ksym <= 'Z') return std::string(1, static_cast<char>(ksym));
    if (ksym >= '0' && ksym <= '9') return std::string(1, static_cast<char>(ksym));
    if (len > 0 && buf) return std::string(buf, static_cast<size_t>(len));
    return "";
}

inline void rasterizeMeshSoftware(
    const UiMesh &mesh, int width, int height, std::vector<uint32_t> &fb, bool clearBg = true)
{
    if (clearBg) fb.assign(static_cast<size_t>(width) * static_cast<size_t>(height), 0xFF170602u); // #020617 in BGRA
    if (mesh.vertices.empty() || mesh.indices.empty()) return;
    const auto &atlas = FontAtlas::getAlphaAtlas();

    for (const auto &batch : mesh.batches) {
        int cX0 = std::max(0, static_cast<int>(std::floor(batch.clipRect.x)));
        int cY0 = std::max(0, static_cast<int>(std::floor(batch.clipRect.y)));
        int cX1 = std::min(width, static_cast<int>(std::ceil(batch.clipRect.x + batch.clipRect.width)));
        int cY1 = std::min(height, static_cast<int>(std::ceil(batch.clipRect.y + batch.clipRect.height)));
        if (cX1 <= cX0 || cY1 <= cY0) continue;

        for (uint32_t ii = batch.indexOffset; ii + 2 < batch.indexOffset + batch.indexCount; ii += 3) {
            const auto &v0 = mesh.vertices[mesh.indices[ii + 0]];
            const auto &v1 = mesh.vertices[mesh.indices[ii + 1]];
            const auto &v2 = mesh.vertices[mesh.indices[ii + 2]];

            float area = (v1.x - v0.x) * (v2.y - v0.y) - (v2.x - v0.x) * (v1.y - v0.y);
            if (std::abs(area) < 1e-4f) continue;

            int minX = std::max(cX0, static_cast<int>(std::floor(std::min({v0.x, v1.x, v2.x}))));
            int maxX = std::min(cX1 - 1, static_cast<int>(std::ceil(std::max({v0.x, v1.x, v2.x}))));
            int minY = std::max(cY0, static_cast<int>(std::floor(std::min({v0.y, v1.y, v2.y}))));
            int maxY = std::min(cY1 - 1, static_cast<int>(std::ceil(std::max({v0.y, v1.y, v2.y}))));

            for (int py = minY; py <= maxY; ++py) {
                for (int px = minX; px <= maxX; ++px) {
                    float fx = static_cast<float>(px) + 0.5f;
                    float fy = static_cast<float>(py) + 0.5f;
                    float w0 = ((v1.x - fx) * (v2.y - fy) - (v2.x - fx) * (v1.y - fy)) / area;
                    float w1 = ((v2.x - fx) * (v0.y - fy) - (v0.x - fx) * (v2.y - fy)) / area;
                    float w2 = 1.0f - w0 - w1;
                    if (w0 < -0.001f || w1 < -0.001f || w2 < -0.001f) continue;

                    float u = w0 * v0.u + w1 * v1.u + w2 * v2.u;
                    float v = w0 * v0.v + w1 * v1.v + w2 * v2.v;
                    float sxu = std::clamp(u * FontAtlas::ATLAS_W - 0.5f, 0.0f, static_cast<float>(FontAtlas::ATLAS_W - 1));
                    float syv = std::clamp(v * FontAtlas::ATLAS_H - 0.5f, 0.0f, static_cast<float>(FontAtlas::ATLAS_H - 1));
                    int ax0 = static_cast<int>(sxu);
                    int ay0 = static_cast<int>(syv);
                    int ax1 = std::min(FontAtlas::ATLAS_W - 1, ax0 + 1);
                    int ay1 = std::min(FontAtlas::ATLAS_H - 1, ay0 + 1);
                    float fxA = sxu - ax0, fyA = syv - ay0;
                    float a00 = static_cast<float>(atlas[static_cast<size_t>(ay0) * FontAtlas::ATLAS_W + ax0]);
                    float a10 = static_cast<float>(atlas[static_cast<size_t>(ay0) * FontAtlas::ATLAS_W + ax1]);
                    float a01 = static_cast<float>(atlas[static_cast<size_t>(ay1) * FontAtlas::ATLAS_W + ax0]);
                    float a11 = static_cast<float>(atlas[static_cast<size_t>(ay1) * FontAtlas::ATLAS_W + ax1]);
                    float ta = ((a00 * (1.0f - fxA) + a10 * fxA) * (1.0f - fyA) + (a01 * (1.0f - fxA) + a11 * fxA) * fyA) / 255.0f;
                    if (ta <= 0.001f) continue;

                    auto unpack = [](uint32_t c, float ch[4]) {
                        ch[0] = static_cast<float>(c & 0xFF) / 255.0f;
                        ch[1] = static_cast<float>((c >> 8) & 0xFF) / 255.0f;
                        ch[2] = static_cast<float>((c >> 16) & 0xFF) / 255.0f;
                        ch[3] = static_cast<float>((c >> 24) & 0xFF) / 255.0f;
                    };
                    float c0[4], c1[4], c2[4];
                    unpack(v0.rgba, c0); unpack(v1.rgba, c1); unpack(v2.rgba, c2);
                    float sr = w0 * c0[0] + w1 * c1[0] + w2 * c2[0];
                    float sg = w0 * c0[1] + w1 * c1[1] + w2 * c2[1];
                    float sb = w0 * c0[2] + w1 * c1[2] + w2 * c2[2];
                    float sa = (w0 * c0[3] + w1 * c1[3] + w2 * c2[3]) * ta;
                    if (sa <= 0.004f) continue;

                    uint32_t &dst = fb[static_cast<size_t>(py) * width + px];
                    float db = static_cast<float>(dst & 0xFF) / 255.0f;
                    float dg = static_cast<float>((dst >> 8) & 0xFF) / 255.0f;
                    float dr = static_cast<float>((dst >> 16) & 0xFF) / 255.0f;
                    float inv = 1.0f - sa;
                    uint8_t ob = static_cast<uint8_t>(std::clamp((sb * sa + db * inv) * 255.0f, 0.0f, 255.0f));
                    uint8_t og = static_cast<uint8_t>(std::clamp((sg * sa + dg * inv) * 255.0f, 0.0f, 255.0f));
                    uint8_t orr = static_cast<uint8_t>(std::clamp((sr * sa + dr * inv) * 255.0f, 0.0f, 255.0f));
                    dst = (0xFFu << 24) | (static_cast<uint32_t>(orr) << 16) | (static_cast<uint32_t>(og) << 8) | ob;
                }
            }
        }
    }
}

} // namespace LinuxHostDetail

inline int runLinuxNativeApp(const std::string &title, UiSession &session, int width = 1040, int height = 720, std::function<void()> onRender = nullptr) {
    if (std::getenv("MEME_HEADLESS") != nullptr || std::getenv("DISPLAY") == nullptr) {
        if (onRender) onRender();
        else session.renderFrame(static_cast<float>(width), static_cast<float>(height));
        return 0;
    }

    void *x11 = dlopen("libX11.so.6", RTLD_LAZY);
    if (!x11) {
        if (onRender) onRender();
        else session.renderFrame(static_cast<float>(width), static_cast<float>(height));
        return 0;
    }

    using namespace LinuxHostDetail;
    auto pXOpenDisplay = reinterpret_cast<XDisplay *(*)(const char *)>(dlsym(x11, "XOpenDisplay"));
    auto pXCloseDisplay = reinterpret_cast<int (*)(XDisplay *)>(dlsym(x11, "XCloseDisplay"));
    auto pXDefaultScreen = reinterpret_cast<int (*)(XDisplay *)>(dlsym(x11, "XDefaultScreen"));
    auto pXRootWindow = reinterpret_cast<XWindow (*)(XDisplay *, int)>(dlsym(x11, "XRootWindow"));
    auto pXCreateSimpleWindow = reinterpret_cast<XWindow (*)(XDisplay *, XWindow, int, int, unsigned int, unsigned int, unsigned int, unsigned long, unsigned long)>(dlsym(x11, "XCreateSimpleWindow"));
    auto pXStoreName = reinterpret_cast<int (*)(XDisplay *, XWindow, const char *)>(dlsym(x11, "XStoreName"));
    auto pXSelectInput = reinterpret_cast<int (*)(XDisplay *, XWindow, long)>(dlsym(x11, "XSelectInput"));
    auto pXMapWindow = reinterpret_cast<int (*)(XDisplay *, XWindow)>(dlsym(x11, "XMapWindow"));
    auto pXInternAtom = reinterpret_cast<XAtom (*)(XDisplay *, const char *, int)>(dlsym(x11, "XInternAtom"));
    auto pXSetWMProtocols = reinterpret_cast<int (*)(XDisplay *, XWindow, XAtom *, int)>(dlsym(x11, "XSetWMProtocols"));
    auto pXPending = reinterpret_cast<int (*)(XDisplay *)>(dlsym(x11, "XPending"));
    auto pXNextEvent = reinterpret_cast<int (*)(XDisplay *, XEvUnion *)>(dlsym(x11, "XNextEvent"));
    auto pXDefaultGC = reinterpret_cast<XGC (*)(XDisplay *, int)>(dlsym(x11, "XDefaultGC"));
    auto pXDefaultVisual = reinterpret_cast<void *(*)(XDisplay *, int)>(dlsym(x11, "XDefaultVisual"));
    auto pXDefaultDepth = reinterpret_cast<int (*)(XDisplay *, int)>(dlsym(x11, "XDefaultDepth"));
    auto pXCreateImage = reinterpret_cast<XImageRaw *(*)(XDisplay *, void *, unsigned int, int, int, char *, unsigned int, unsigned int, int, int)>(dlsym(x11, "XCreateImage"));
    auto pXDestroyImage = reinterpret_cast<int (*)(XImageRaw *)>(dlsym(x11, "XDestroyImage"));
    auto pXPutImage = reinterpret_cast<int (*)(XDisplay *, XWindow, XGC, XImageRaw *, int, int, int, int, unsigned int, unsigned int)>(dlsym(x11, "XPutImage"));
    auto pXLookupString = reinterpret_cast<int (*)(XKeyEv *, char *, int, unsigned long *, void *)>(dlsym(x11, "XLookupString"));
    auto pXFlush = reinterpret_cast<int (*)(XDisplay *)>(dlsym(x11, "XFlush"));
    auto pXChangeProperty = reinterpret_cast<int (*)(XDisplay *, XWindow, XAtom, XAtom, int, int, const unsigned char *, int)>(dlsym(x11, "XChangeProperty"));
    auto pXResizeWindow = reinterpret_cast<int (*)(XDisplay *, XWindow, unsigned int, unsigned int)>(dlsym(x11, "XResizeWindow"));
    auto pXIconifyWindow = reinterpret_cast<int (*)(XDisplay *, XWindow, int)>(dlsym(x11, "XIconifyWindow"));
    auto pXRaiseWindow = reinterpret_cast<int (*)(XDisplay *, XWindow)>(dlsym(x11, "XRaiseWindow"));
    auto pXSendEvent = reinterpret_cast<int (*)(XDisplay *, XWindow, int, long, XEvUnion *)>(dlsym(x11, "XSendEvent"));
    struct XSizeHintsRaw {
        long flags;
        int x, y;
        int width, height;
        int min_width, min_height;
        int max_width, max_height;
        int width_inc, height_inc;
        struct { int x; int y; } min_aspect, max_aspect;
        int base_width, base_height;
        int win_gravity;
    };
    auto pXAllocSizeHints = reinterpret_cast<XSizeHintsRaw *(*)()>(dlsym(x11, "XAllocSizeHints"));
    auto pXSetWMNormalHints = reinterpret_cast<void (*)(XDisplay *, XWindow, XSizeHintsRaw *)>(dlsym(x11, "XSetWMNormalHints"));
    auto pXFree = reinterpret_cast<int (*)(void *)>(dlsym(x11, "XFree"));

    // Dynamic EGL + GLESv2 probe (Wayland/X11 GPU path with automatic XPutImage software fallback)
    void *eglLib = dlopen("libEGL.so.1", RTLD_LAZY);
    void *glLib = dlopen("libGLESv2.so.2", RTLD_LAZY);
    void *eglDpy = nullptr, *eglSurf = nullptr, *eglCtx = nullptr;
    unsigned int glProg = 0, glTex = 0, glVbo = 0, glIbo = 0;
    uint64_t linuxAtlasVer = 0;
    int locPos = -1, locUv = -1, locCol = -1, locVp = -1, locAtl = -1;
    unsigned int gl3dProg = 0, glWhiteTex = 0;
    int l3Pos = -1, l3Uv = -1, l3Col = -1, l3Mvp = -1, l3Model = -1, l3Cam = -1, l3Tex = -1, l3FogCol = -1, l3FogStart = -1, l3FogEnd = -1, l3Cut = -1;
    std::unordered_map<int, LinCachedTex> tex3dCache;
    std::unordered_map<int, LinCachedMesh> mesh3dCache;
    bool hasGles = false;

    using EglGetDisplayFn = void *(*)(void *);
    using EglInitFn = int (*)(void *, int *, int *);
    using EglChooseCfgFn = int (*)(void *, const int *, void **, int, int *);
    using EglCreateSurfFn = void *(*)(void *, void *, XWindow, const int *);
    using EglCreateCtxFn = void *(*)(void *, void *, void *, const int *);
    using EglMakeCurFn = int (*)(void *, void *, void *, void *);
    using EglSwapFn = int (*)(void *, void *);
    using GlUintVoidFn = unsigned int (*)(unsigned int);
    using GlShaderSrcFn = void (*)(unsigned int, int, const char **, const int *);
    using GlVoidUintFn = void (*)(unsigned int);
    using GlLinkFn = unsigned int (*)();
    using GlAttachFn = void (*)(unsigned int, unsigned int);
    using GlLocFn = int (*)(unsigned int, const char *);
    using GlGenFn = void (*)(int, unsigned int *);
    using GlBindFn = void (*)(unsigned int, unsigned int);
    using GlTexImgFn = void (*)(unsigned int, int, int, int, int, int, unsigned int, unsigned int, const void *);
    using GlTexParamFn = void (*)(unsigned int, unsigned int, int);
    using GlBufDataFn = void (*)(unsigned int, ptrdiff_t, const void *, unsigned int);
    using GlVpFn = void (*)(int, int, int, int);
    using GlClearColFn = void (*)(float, float, float, float);
    using GlClearFn = void (*)(unsigned int);
    using GlEnableFn = void (*)(unsigned int);
    using GlBlendFn = void (*)(unsigned int, unsigned int);
    using GlUnif2fFn = void (*)(int, float, float);
    using GlUnif3fFn = void (*)(int, float, float, float);
    using GlUnif1fFn = void (*)(int, float);
    using GlUnifMat4Fn = void (*)(int, int, unsigned char, const float *);
    using GlDepthMaskFn = void (*)(unsigned char);
    using GlUnif1iFn = void (*)(int, int);
    using GlActiveTexFn = void (*)(unsigned int);
    using GlAttribPtrFn = void (*)(unsigned int, int, unsigned int, unsigned char, int, const void *);
    using GlDrawElemFn = void (*)(unsigned int, int, unsigned int, const void *);

    auto pEglSwap = eglLib ? reinterpret_cast<EglSwapFn>(dlsym(eglLib, "eglSwapBuffers")) : nullptr;
    auto pGlVp = glLib ? reinterpret_cast<GlVpFn>(dlsym(glLib, "glViewport")) : nullptr;
    auto pGlClearCol = glLib ? reinterpret_cast<GlClearColFn>(dlsym(glLib, "glClearColor")) : nullptr;
    auto pGlClear = glLib ? reinterpret_cast<GlClearFn>(dlsym(glLib, "glClear")) : nullptr;
    auto pGlEnable = glLib ? reinterpret_cast<GlEnableFn>(dlsym(glLib, "glEnable")) : nullptr;
    auto pGlDisable = glLib ? reinterpret_cast<GlEnableFn>(dlsym(glLib, "glDisable")) : nullptr;
    auto pGlBlend = glLib ? reinterpret_cast<GlBlendFn>(dlsym(glLib, "glBlendFunc")) : nullptr;
    auto pGlDepthMask = glLib ? reinterpret_cast<GlDepthMaskFn>(dlsym(glLib, "glDepthMask")) : nullptr;
    auto pGlUseProg = glLib ? reinterpret_cast<GlVoidUintFn>(dlsym(glLib, "glUseProgram")) : nullptr;
    auto pGlBindBuf = glLib ? reinterpret_cast<GlBindFn>(dlsym(glLib, "glBindBuffer")) : nullptr;
    auto pGlBufData = glLib ? reinterpret_cast<GlBufDataFn>(dlsym(glLib, "glBufferData")) : nullptr;
    auto pGlTexImg = glLib ? reinterpret_cast<GlTexImgFn>(dlsym(glLib, "glTexImage2D")) : nullptr;
    auto pGlBindTex = glLib ? reinterpret_cast<GlBindFn>(dlsym(glLib, "glBindTexture")) : nullptr;
    auto pGlActiveTex = glLib ? reinterpret_cast<GlActiveTexFn>(dlsym(glLib, "glActiveTexture")) : nullptr;
    auto pGlUnif2f = glLib ? reinterpret_cast<GlUnif2fFn>(dlsym(glLib, "glUniform2f")) : nullptr;
    auto pGlUnif3f = glLib ? reinterpret_cast<GlUnif3fFn>(dlsym(glLib, "glUniform3f")) : nullptr;
    auto pGlUnif1f = glLib ? reinterpret_cast<GlUnif1fFn>(dlsym(glLib, "glUniform1f")) : nullptr;
    auto pGlUnifMat4 = glLib ? reinterpret_cast<GlUnifMat4Fn>(dlsym(glLib, "glUniformMatrix4fv")) : nullptr;
    auto pGlUnif1i = glLib ? reinterpret_cast<GlUnif1iFn>(dlsym(glLib, "glUniform1i")) : nullptr;
    auto pGlEnableAttrib = glLib ? reinterpret_cast<GlVoidUintFn>(dlsym(glLib, "glEnableVertexAttribArray")) : nullptr;
    auto pGlAttribPtr = glLib ? reinterpret_cast<GlAttribPtrFn>(dlsym(glLib, "glVertexAttribPointer")) : nullptr;
    auto pGlScissor = glLib ? reinterpret_cast<GlVpFn>(dlsym(glLib, "glScissor")) : nullptr;
    auto pGlDrawElem = glLib ? reinterpret_cast<GlDrawElemFn>(dlsym(glLib, "glDrawElements")) : nullptr;
    auto pXWarpPointer = reinterpret_cast<int (*)(XDisplay *, XWindow, XWindow, int, int, unsigned int, unsigned int, int, int)>(dlsym(x11, "XWarpPointer"));
    auto pXGrabPointer = reinterpret_cast<int (*)(XDisplay *, XWindow, int, unsigned int, int, int, XWindow, unsigned long, unsigned long)>(dlsym(x11, "XGrabPointer"));
    auto pXUngrabPointer = reinterpret_cast<int (*)(XDisplay *, unsigned long)>(dlsym(x11, "XUngrabPointer"));
    auto pGenTex = glLib ? reinterpret_cast<GlGenFn>(dlsym(glLib, "glGenTextures")) : nullptr;
    auto pTexParam = glLib ? reinterpret_cast<GlTexParamFn>(dlsym(glLib, "glTexParameteri")) : nullptr;
    auto pGenBuf = glLib ? reinterpret_cast<GlGenFn>(dlsym(glLib, "glGenBuffers")) : nullptr;

    if (!pXOpenDisplay || !pXCreateSimpleWindow) { dlclose(x11); return 0; }
    XDisplay *dpy = pXOpenDisplay(nullptr);
    if (!dpy) { dlclose(x11); return 0; }

    int scr = pXDefaultScreen(dpy);
    XWindow root = pXRootWindow(dpy, scr);
    XWindow win = pXCreateSimpleWindow(dpy, root, 80, 80, static_cast<unsigned int>(width), static_cast<unsigned int>(height), 1, 0, 0x020617);
    if (pXStoreName) pXStoreName(dpy, win, title.c_str());

    long mask = (1L<<0) | (1L<<1) | (1L<<2) | (1L<<3) | (1L<<6) | (1L<<15) | (1L<<17);
    if (pXSelectInput) pXSelectInput(dpy, win, mask);
    XAtom wmDel = pXInternAtom ? pXInternAtom(dpy, "WM_DELETE_WINDOW", 0) : 0;
    if (wmDel && pXSetWMProtocols) pXSetWMProtocols(dpy, win, &wmDel, 1);

    if (pXSetWMNormalHints) {
        XSizeHintsRaw *hints = pXAllocSizeHints ? pXAllocSizeHints() : nullptr;
        XSizeHintsRaw stackHints{};
        XSizeHintsRaw *hp = hints ? hints : &stackHints;
        hp->flags = (1L << 4); // PMinSize
        hp->min_width = 480;
        hp->min_height = 320;
        pXSetWMNormalHints(dpy, win, hp);
        if (hints && pXFree) pXFree(hints);
    }

    // Apply _NET_WM_ICON (w, h, ARGB unsigned long pixels)
    if (pXInternAtom && pXChangeProperty) {
        XAtom netWmIcon = pXInternAtom(dpy, "_NET_WM_ICON", 0);
        std::vector<uint8_t> rgba;
        int iw = 0, ih = 0;
        MemeNative::ensureDefaultAppIconRgba(64, rgba, iw, ih);
        if (netWmIcon && !rgba.empty() && iw > 0 && ih > 0) {
            std::vector<unsigned long> data;
            data.reserve(2 + static_cast<size_t>(iw) * static_cast<size_t>(ih));
            data.push_back(static_cast<unsigned long>(iw));
            data.push_back(static_cast<unsigned long>(ih));
            for (size_t i = 0; i + 3 < rgba.size(); i += 4) {
                unsigned long px = (static_cast<unsigned long>(rgba[i + 3]) << 24) |
                                   (static_cast<unsigned long>(rgba[i + 0]) << 16) |
                                   (static_cast<unsigned long>(rgba[i + 1]) << 8) |
                                   static_cast<unsigned long>(rgba[i + 2]);
                data.push_back(px);
            }
            pXChangeProperty(dpy, win, netWmIcon, 6 /*XA_CARDINAL*/, 32, 0 /*PropModeReplace*/,
                             reinterpret_cast<const unsigned char *>(data.data()), static_cast<int>(data.size()));
        }
    }

    int curW = width, curH = height;
    int lastMouseX = width / 2, lastMouseY = height / 2;
    bool hasLastMouse = false;
    bool ignoreNextWarp = false;
    int jsFd = open("/dev/input/js0", O_RDONLY | O_NONBLOCK);
    auto &nh = MemeNative::hooks();
    nh.playPcm = [](int soundId, double volume, double pitch) -> bool {
        return LinuxAudioMixer::shared().enqueueVoice(soundId, volume, pitch);
    };
    session.setPointerLockHook = [&](bool locked) -> bool {
        if (locked) {
            if (pXGrabPointer) pXGrabPointer(dpy, win, 1, (1L<<2)|(1L<<3)|(1L<<6), 1, 1, win, 0, 0);
            if (pXWarpPointer) {
                ignoreNextWarp = true;
                pXWarpPointer(dpy, 0, win, 0, 0, 0, 0, curW / 2, curH / 2);
            }
        } else if (pXUngrabPointer) {
            pXUngrabPointer(dpy, 0);
        }
        return true;
    };
    nh.requestRerender = [&session]() { session.needsRender = true; };
    nh.getScreenInfo = [&curW, &curH]() -> MemeNative::ScreenInfo {
        MemeNative::ScreenInfo s;
        s.width = static_cast<float>(curW);
        s.height = static_cast<float>(curH);
        s.scale = 1.0f;
        return s;
    };
    nh.setWindowTitle = [pXStoreName, pXFlush, dpy, win](const std::string &t) -> bool {
        if (!pXStoreName) return false;
        pXStoreName(dpy, win, t.c_str());
        if (pXFlush) pXFlush(dpy);
        return true;
    };
    nh.setWindowSize = [pXResizeWindow, pXFlush, dpy, win](int w, int hSz) -> bool {
        if (!pXResizeWindow) return false;
        pXResizeWindow(dpy, win, static_cast<unsigned int>(std::max(480, w)), static_cast<unsigned int>(std::max(320, hSz)));
        if (pXFlush) pXFlush(dpy);
        return true;
    };
    XAtom netWmState = pXInternAtom ? pXInternAtom(dpy, "_NET_WM_STATE", 0) : 0;
    XAtom netWmStateFs = pXInternAtom ? pXInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", 0) : 0;
    nh.setFullscreen = [dpy, root, win, netWmState, netWmStateFs, pXSendEvent, pXFlush](bool on) -> bool {
        if (!dpy || !pXSendEvent || !netWmState || !netWmStateFs) return false;
        XEvUnion xev{};
        xev.type = 33; // ClientMessage
        xev.xclient.serial = 0;
        xev.xclient.send_event = 1;
        xev.xclient.display = dpy;
        xev.xclient.window = win;
        xev.xclient.message_type = netWmState;
        xev.xclient.format = 32;
        xev.xclient.data.l[0] = on ? 1 : 0; // _NET_WM_STATE_ADD : _NET_WM_STATE_REMOVE
        xev.xclient.data.l[1] = static_cast<long>(netWmStateFs);
        xev.xclient.data.l[2] = 0;
        xev.xclient.data.l[3] = 1;
        xev.xclient.data.l[4] = 0;
        pXSendEvent(dpy, root, 0, (1L << 20) | (1L << 19), &xev);
        if (pXFlush) pXFlush(dpy);
        return true;
    };
    nh.minimizeWindow = [pXIconifyWindow, pXFlush, dpy, win, scr]() -> bool {
        if (!pXIconifyWindow) return false;
        pXIconifyWindow(dpy, win, scr);
        if (pXFlush) pXFlush(dpy);
        return true;
    };
    nh.focusWindow = [pXRaiseWindow, pXFlush, dpy, win]() -> bool {
        if (!pXRaiseWindow) return false;
        pXRaiseWindow(dpy, win);
        if (pXFlush) pXFlush(dpy);
        return true;
    };
    nh.checkPermission = [](const std::string &rawCap) -> MemePermissions::PermissionStatus {
        std::string cap = MemePermissions::normalizeCapability(rawCap);
        MemePermissions::PermissionStatus out;
        out.permission = cap;
        out.platform = "linux";
        if (cap == "clipboard" || cap == "storage" || cap == "notifications" || cap == "sensors") {
            out.state = "granted";
        } else {
            out.state = MemePermissions::isSupportedOnPlatform(cap, "linux") ? "prompt" : "unavailable";
        }
        out.finalizeFlags();
        return out;
    };
    nh.requestPermissionAsync = [](const std::string &rawCap, MemeNative::AsyncCallback cb) {
        std::string cap = MemePermissions::normalizeCapability(rawCap);
        MemeNative::AsyncResponse r;
        int code = 1;
        std::string msg = MemePermissions::getPermissionDescription(cap, "MEME App") + " Allow '" + cap + "'?";
        if (std::getenv("DISPLAY") || std::getenv("WAYLAND_DISPLAY")) {
            MemeNative::detail::execArgv({"zenity", "--question", "--title=Permission Request", "--text=" + msg}, nullptr, nullptr, &code);
            r.ok = (code == 0);
        } else {
            r.ok = MemePermissions::isSupportedOnPlatform(cap, "linux");
        }
        r.accepted = r.ok;
        r.permissionState = r.ok ? "granted" : "denied";
        r.value = r.permissionState;
        MemeNative::dispatchCallbackOnUiThread(cb, r);
    };
    nh.openAppSettings = [](const std::string &) -> bool {
        return MemeNative::detail::execArgv({"gnome-control-center", "privacy"}, nullptr, nullptr, nullptr, true) ||
               MemeNative::detail::execArgv({"xdg-open", "settings://privacy"}, nullptr, nullptr, nullptr, true);
    };

    if (pXMapWindow) pXMapWindow(dpy, win);

    if (eglLib && glLib && pEglSwap && pGlVp && pGlClear && pGlDrawElem) {
        auto pEglGetDpy = reinterpret_cast<EglGetDisplayFn>(dlsym(eglLib, "eglGetDisplay"));
        auto pEglInit = reinterpret_cast<EglInitFn>(dlsym(eglLib, "eglInitialize"));
        auto pEglChoose = reinterpret_cast<EglChooseCfgFn>(dlsym(eglLib, "eglChooseConfig"));
        auto pEglSurf = reinterpret_cast<EglCreateSurfFn>(dlsym(eglLib, "eglCreateWindowSurface"));
        auto pEglCtx = reinterpret_cast<EglCreateCtxFn>(dlsym(eglLib, "eglCreateContext"));
        auto pEglMake = reinterpret_cast<EglMakeCurFn>(dlsym(eglLib, "eglMakeCurrent"));
        if (pEglGetDpy && pEglInit && pEglChoose && pEglSurf && pEglCtx && pEglMake) {
            eglDpy = pEglGetDpy(dpy);
            if (eglDpy && pEglInit(eglDpy, nullptr, nullptr)) {
                const int att24[] = {0x3040, 4 /*GLES2*/, 0x3033, 4 /*WINDOW*/, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3025, 24 /*EGL_DEPTH_SIZE*/, 0x3038};
                const int att16[] = {0x3040, 4, 0x3033, 4, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3025, 16, 0x3038};
                const int att0[] = {0x3040, 4, 0x3033, 4, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3038};
                void *cfg = nullptr; int n = 0;
                const int catt[] = {0x3098, 2, 0x3038};
                bool gotCfg = (pEglChoose(eglDpy, att24, &cfg, 1, &n) && n > 0) ||
                              (pEglChoose(eglDpy, att16, &cfg, 1, &n) && n > 0) ||
                              (pEglChoose(eglDpy, att0, &cfg, 1, &n) && n > 0);
                if (gotCfg) {
                    eglSurf = pEglSurf(eglDpy, cfg, win, nullptr);
                    eglCtx = pEglCtx(eglDpy, cfg, nullptr, catt);
                    if (eglSurf && eglCtx && pEglMake(eglDpy, eglSurf, eglSurf, eglCtx)) {
                        auto pCreateShader = reinterpret_cast<GlUintVoidFn>(dlsym(glLib, "glCreateShader"));
                        auto pShaderSrc = reinterpret_cast<GlShaderSrcFn>(dlsym(glLib, "glShaderSource"));
                        auto pCompile = reinterpret_cast<GlVoidUintFn>(dlsym(glLib, "glCompileShader"));
                        auto pCreateProg = reinterpret_cast<GlLinkFn>(dlsym(glLib, "glCreateProgram"));
                        auto pAttach = reinterpret_cast<GlAttachFn>(dlsym(glLib, "glAttachShader"));
                        auto pLink = reinterpret_cast<GlVoidUintFn>(dlsym(glLib, "glLinkProgram"));
                        auto pAttribLoc = reinterpret_cast<GlLocFn>(dlsym(glLib, "glGetAttribLocation"));
                        auto pUnifLoc = reinterpret_cast<GlLocFn>(dlsym(glLib, "glGetUniformLocation"));
                        pGenTex = reinterpret_cast<GlGenFn>(dlsym(glLib, "glGenTextures"));
                        pTexParam = reinterpret_cast<GlTexParamFn>(dlsym(glLib, "glTexParameteri"));
                        auto pTexImg = reinterpret_cast<GlTexImgFn>(dlsym(glLib, "glTexImage2D"));
                        pGenBuf = reinterpret_cast<GlGenFn>(dlsym(glLib, "glGenBuffers"));
                        if (pCreateShader && pCreateProg && pGenTex && pGenBuf) {
                            const char *vs = "attribute vec2 aPos; attribute vec2 aUv; attribute vec4 aCol; uniform vec2 uVp; varying vec2 vUv; varying vec4 vCol; void main(){ gl_Position=vec4((aPos.x/max(1.0,uVp.x))*2.0-1.0, 1.0-(aPos.y/max(1.0,uVp.y))*2.0, 0.0, 1.0); vUv=aUv; vCol=aCol; }";
                            const char *fs = "precision mediump float; uniform sampler2D uAtl; varying vec2 vUv; varying vec4 vCol; void main(){ vec4 t=texture2D(uAtl,vUv); gl_FragColor=vec4(vCol.rgb*t.rgb, vCol.a*t.a); }";
                            unsigned int v = pCreateShader(0x8B31), f = pCreateShader(0x8B30);
                            pShaderSrc(v, 1, &vs, nullptr); pCompile(v);
                            pShaderSrc(f, 1, &fs, nullptr); pCompile(f);
                            glProg = pCreateProg(); pAttach(glProg, v); pAttach(glProg, f); pLink(glProg);
                            locPos = pAttribLoc(glProg, "aPos"); locUv = pAttribLoc(glProg, "aUv"); locCol = pAttribLoc(glProg, "aCol");
                            locVp = pUnifLoc(glProg, "uVp"); locAtl = pUnifLoc(glProg, "uAtl");
                            pGenTex(1, &glTex); pGlBindTex(0x0DE1, glTex);
                            pTexParam(0x0DE1, 0x2801, 0x2601); pTexParam(0x0DE1, 0x2800, 0x2601);
                            auto rgba = FontAtlas::getRgbaAtlas();
                            pTexImg(0x0DE1, 0, 0x1908, FontAtlas::ATLAS_W, FontAtlas::ATLAS_H, 0, 0x1908, 0x1401, rgba.data());
                            pGenBuf(1, &glVbo); pGenBuf(1, &glIbo);

                            const char *vs3 = "attribute vec3 aPos; attribute vec2 aUv; attribute vec4 aCol; uniform mat4 uMvp; uniform mat4 uModel; uniform vec3 uCam; varying vec2 vUv; varying vec4 vCol; varying float vDist; void main(){ vec4 wp=uModel*vec4(aPos,1.0); gl_Position=uMvp*vec4(aPos,1.0); vUv=aUv; vCol=aCol; vDist=length(wp.xyz-uCam); }";
                            const char *fs3 = "precision mediump float; uniform sampler2D uTex; uniform vec3 uFogCol; uniform float uFogS; uniform float uFogE; uniform float uCut; varying vec2 vUv; varying vec4 vCol; varying float vDist; void main(){ vec4 t=texture2D(uTex,vUv); float a=t.a*vCol.a; if(uCut>0.5&&a<0.5)discard; vec3 c=mix(t.rgb*vCol.rgb,uFogCol,clamp((vDist-uFogS)/max(0.001,uFogE-uFogS),0.0,1.0)); gl_FragColor=vec4(c,a); }";
                            unsigned int v3 = pCreateShader(0x8B31), f3 = pCreateShader(0x8B30);
                            pShaderSrc(v3, 1, &vs3, nullptr); pCompile(v3);
                            pShaderSrc(f3, 1, &fs3, nullptr); pCompile(f3);
                            gl3dProg = pCreateProg(); pAttach(gl3dProg, v3); pAttach(gl3dProg, f3); pLink(gl3dProg);
                            l3Pos = pAttribLoc(gl3dProg, "aPos"); l3Uv = pAttribLoc(gl3dProg, "aUv"); l3Col = pAttribLoc(gl3dProg, "aCol");
                            l3Mvp = pUnifLoc(gl3dProg, "uMvp"); l3Model = pUnifLoc(gl3dProg, "uModel"); l3Cam = pUnifLoc(gl3dProg, "uCam");
                            l3Tex = pUnifLoc(gl3dProg, "uTex"); l3FogCol = pUnifLoc(gl3dProg, "uFogCol");
                            l3FogStart = pUnifLoc(gl3dProg, "uFogS"); l3FogEnd = pUnifLoc(gl3dProg, "uFogE"); l3Cut = pUnifLoc(gl3dProg, "uCut");
                            pGenTex(1, &glWhiteTex); pGlBindTex(0x0DE1, glWhiteTex);
                            uint8_t wp[4] = {255, 255, 255, 255};
                            pTexImg(0x0DE1, 0, 0x1908, 1, 1, 0, 0x1908, 0x1401, wp);
                            pTexParam(0x0DE1, 0x2801, 0x2600); pTexParam(0x0DE1, 0x2800, 0x2600);
                            hasGles = true;
                        }
                    }
                }
            }
        }
    }

    session.input.viewportW = static_cast<float>(width);
    session.input.viewportH = static_cast<float>(height);
    if (onRender) onRender();
    else session.renderFrame(static_cast<float>(width), static_cast<float>(height));

    std::vector<uint32_t> fb;
    bool open = true;
    auto lastFrameTime = std::chrono::steady_clock::now();
    while (open) {
        auto frameStartTime = std::chrono::steady_clock::now();
        while (pXPending && pXPending(dpy) > 0) {
            XEvUnion ev{};
            pXNextEvent(dpy, &ev);
            if (ev.type == 33 && static_cast<XAtom>(ev.xclient.data.l[0]) == wmDel) {
                open = false;
            } else if (ev.type == 22) { // ConfigureNotify
                if (ev.xconfigure.width > 1 && ev.xconfigure.height > 1) {
                    bool changed = (curW != ev.xconfigure.width || curH != ev.xconfigure.height);
                    curW = ev.xconfigure.width; curH = ev.xconfigure.height;
                    session.input.viewportW = static_cast<float>(curW);
                    session.input.viewportH = static_cast<float>(curH);
                    session.needsRender = true;
                    if (changed && onRender) onRender();
                }
            } else if (ev.type == 6) { // MotionNotify
                int mx = ev.xmotion.x, my = ev.xmotion.y;
                if (session.input.pointerLocked) {
                    if (ignoreNextWarp && mx == curW / 2 && my == curH / 2) {
                        ignoreNextWarp = false;
                    } else {
                        session.input.mouseDeltaX += static_cast<double>(mx - (curW / 2));
                        session.input.mouseDeltaY += static_cast<double>(my - (curH / 2));
                        if (pXWarpPointer && (mx != curW / 2 || my != curH / 2)) {
                            ignoreNextWarp = true;
                            pXWarpPointer(dpy, 0, win, 0, 0, 0, 0, curW / 2, curH / 2);
                        }
                    }
                } else {
                    if (hasLastMouse) {
                        session.input.mouseDeltaX += static_cast<double>(mx - lastMouseX);
                        session.input.mouseDeltaY += static_cast<double>(my - lastMouseY);
                    }
                    lastMouseX = mx; lastMouseY = my; hasLastMouse = true;
                }
                if (session.handlePointerMove(static_cast<float>(mx), static_cast<float>(my))) {
                    if (onRender) onRender();
                }
            } else if (ev.type == 4) { // ButtonPress
                float px = static_cast<float>(ev.xbutton.x), py = static_cast<float>(ev.xbutton.y);
                if (ev.xbutton.button == 4) session.handleScroll(px, py, 0.0f, 3.0f);
                else if (ev.xbutton.button == 5) session.handleScroll(px, py, 0.0f, -3.0f);
                else if (ev.xbutton.button == 6) session.handleScroll(px, py, 3.0f, 0.0f);
                else if (ev.xbutton.button == 7) session.handleScroll(px, py, -3.0f, 0.0f);
                else session.handlePointerDown(px, py, ev.xbutton.button == 3 ? 2 : 0, 1);
                if (onRender) onRender();
            } else if (ev.type == 5) { // ButtonRelease
                if (ev.xbutton.button <= 3) {
                    session.handlePointerUp(static_cast<float>(ev.xbutton.x), static_cast<float>(ev.xbutton.y), ev.xbutton.button == 3 ? 2 : 0);
                    if (onRender) onRender();
                }
            } else if (ev.type == 2 || ev.type == 3) { // KeyPress / KeyRelease
                char buf[16] = {0};
                unsigned long ksym = 0;
                int len = pXLookupString ? pXLookupString(&ev.xkey, buf, sizeof(buf) - 1, &ksym, nullptr) : 0;
                std::string mappedKey = mapLinuxKeySym(ksym, buf, len);
                if (ev.type == 3) {
                    if (!mappedKey.empty()) session.input.recordKeyUp(mappedKey);
                } else {
                    if (!mappedKey.empty()) session.input.recordKeyDown(mappedKey);
                    UiKeyEvent kev;
                    kev.shift = (ev.xkey.state & 1u) != 0;
                    kev.ctrl = (ev.xkey.state & 4u) != 0;
                    kev.alt = (ev.xkey.state & 8u) != 0;
                    if (ksym == 0xFF51) kev.key = "ArrowLeft";
                    else if (ksym == 0xFF52) kev.key = "ArrowUp";
                    else if (ksym == 0xFF53) kev.key = "ArrowRight";
                    else if (ksym == 0xFF54) kev.key = "ArrowDown";
                    else if (ksym == 0xFF08) kev.key = "Backspace";
                    else if (ksym == 0xFFFF) kev.key = "Delete";
                    else if (ksym == 0xFF0D) kev.key = "Enter";
                    else if (ksym == 0xFF09) kev.key = "Tab";
                    else if (ksym == 0xFF1B) kev.key = "Escape";
                    else if (ksym == 0xFF50) kev.key = "Home";
                    else if (ksym == 0xFF57) kev.key = "End";
                    else if (len > 0) {
                        kev.key = std::string(buf, static_cast<size_t>(len));
                        if (!kev.ctrl && static_cast<unsigned char>(buf[0]) >= 32) kev.text = kev.key;
                    }
                    if (!kev.key.empty() && session.handleKeyEvent(kev)) {
                        if (onRender) onRender();
                    }
                }
            }
        }

        if (jsFd >= 0) {
            struct JsEv { uint32_t time; int16_t val; uint8_t type; uint8_t num; } jev{};
            if (session.input.gamepads.empty()) {
                UiInputState::GamepadState gp; gp.id = 0; gp.connected = true; gp.axes.assign(8, 0.0); gp.buttons.assign(16, false);
                session.input.gamepads.push_back(gp);
            }
            while (read(jsFd, &jev, sizeof(jev)) == static_cast<ssize_t>(sizeof(jev))) {
                uint8_t t = jev.type & ~0x80u;
                if (t == 1 && jev.num < session.input.gamepads[0].buttons.size()) {
                    session.input.gamepads[0].buttons[jev.num] = (jev.val != 0);
                } else if (t == 2 && jev.num < session.input.gamepads[0].axes.size()) {
                    session.input.gamepads[0].axes[jev.num] = std::clamp(static_cast<double>(jev.val) / 32767.0, -1.0, 1.0);
                }
            }
        }

        auto nowTime = std::chrono::steady_clock::now();
        double dtMs = std::clamp(std::chrono::duration<double, std::milli>(nowTime - lastFrameTime).count(), 1.0, 50.0);
        lastFrameTime = nowTime;
        if (session.tick(dtMs) || session.isImmediateMode || session.needsRender) {
            if (onRender) onRender();
            else session.renderFrame(static_cast<float>(curW), static_cast<float>(curH));
        }

        if (hasGles) {
            pGlVp(0, 0, curW, curH);
            pGlDisable(0x0C11u);
            if (!session.gfxPasses.empty() && gl3dProg && pGlUnifMat4 && pGlUnif3f && pGlUnif1f) {
                const auto &fp = session.gfxPasses.front();
                pGlClearCol(fp.skyR, fp.skyG, fp.skyB, 1.0f);
                pGlClear(0x4100u /*GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT*/);
                for (const auto &kv : session.gfxTextures) {
                    auto &entry = tex3dCache[kv.first];
                    if (entry.version != kv.second.version || !entry.glId) {
                        if (!entry.glId && pGenTex) pGenTex(1, &entry.glId);
                        pGlBindTex(0x0DE1u, entry.glId);
                        int filt = kv.second.nearestFilter ? 0x2600 : 0x2601;
                        if (pTexParam) { pTexParam(0x0DE1u, 0x2801u, filt); pTexParam(0x0DE1u, 0x2800u, filt); }
                        if (pGlTexImg) pGlTexImg(0x0DE1u, 0, 0x1908, kv.second.width, kv.second.height, 0, 0x1908, 0x1401, kv.second.rgba.data());
                        entry.version = kv.second.version;
                    }
                }
                for (const auto &kv : session.gfxMeshes) {
                    auto &entry = mesh3dCache[kv.first];
                    if (entry.version != kv.second.version) {
                        if (!kv.second.vertexBytes.empty() && !kv.second.indexBytes.empty()) {
                            if (!entry.vbo && pGenBuf) pGenBuf(1, &entry.vbo);
                            if (!entry.ibo && pGenBuf) pGenBuf(1, &entry.ibo);
                            pGlBindBuf(0x8892u, entry.vbo);
                            pGlBufData(0x8892u, static_cast<ptrdiff_t>(kv.second.vertexBytes.size()), kv.second.vertexBytes.data(), 0x88E4u);
                            pGlBindBuf(0x8893u, entry.ibo);
                            pGlBufData(0x8893u, static_cast<ptrdiff_t>(kv.second.indexBytes.size()), kv.second.indexBytes.data(), 0x88E4u);
                            entry.indexCount = static_cast<int>(kv.second.indexBytes.size() / sizeof(uint32_t));
                        } else entry.indexCount = 0;
                        entry.version = kv.second.version;
                    }
                }
                pGlEnable(0x0B71u /*GL_DEPTH_TEST*/);
                pGlUseProg(gl3dProg);
                float aspect = static_cast<float>(curW) / std::max(1.0f, static_cast<float>(curH));
                for (const auto &p : session.gfxPasses) {
                    LinuxMat4 vp = mulLinMat4(buildLinPersp(p.fovDeg, aspect, p.nearZ, p.farZ), buildLinView(p.camX, p.camY, p.camZ, p.yaw, p.pitch));
                    pGlUnif3f(l3Cam, p.camX, p.camY, p.camZ);
                    pGlUnif3f(l3FogCol, p.skyR, p.skyG, p.skyB);
                    pGlUnif1f(l3FogStart, p.fogStart);
                    pGlUnif1f(l3FogEnd, p.fogEnd);
                    pGlUnif1i(l3Tex, 0);
                    for (int mode = 0; mode <= 2; ++mode) {
                        if (mode == 2) { pGlEnable(0x0BE2u); pGlBlend(0x0302u, 0x0303u); if (pGlDepthMask) pGlDepthMask(0); }
                        else { pGlDisable(0x0BE2u); if (pGlDepthMask) pGlDepthMask(1); }
                        pGlUnif1f(l3Cut, mode == 1 ? 1.0f : 0.0f);
                        for (const auto &dc : p.drawCmds) {
                            if (dc.passMode != mode) continue;
                            auto mit = mesh3dCache.find(dc.meshId);
                            if (mit == mesh3dCache.end() || !mit->second.vbo || !mit->second.ibo || mit->second.indexCount == 0) continue;
                            LinuxMat4 model = buildLinModel(dc.modelX, dc.modelY, dc.modelZ, dc.rotY, dc.scale, dc.rotX, dc.rotZ);
                            LinuxMat4 mvp = mulLinMat4(vp, model);
                            pGlUnifMat4(l3Mvp, 1, 0, mvp.m);
                            pGlUnifMat4(l3Model, 1, 0, model.m);
                            unsigned int tid = glWhiteTex;
                            auto tit = tex3dCache.find(dc.texId);
                            if (tit != tex3dCache.end() && tit->second.glId) tid = tit->second.glId;
                            if (pGlActiveTex) pGlActiveTex(0x84C0u);
                            pGlBindTex(0x0DE1u, tid);
                            pGlBindBuf(0x8892u, mit->second.vbo);
                            pGlBindBuf(0x8893u, mit->second.ibo);
                            constexpr int s3 = sizeof(Gfx3dVertex);
                            pGlEnableAttrib(static_cast<unsigned int>(l3Pos));
                            pGlAttribPtr(static_cast<unsigned int>(l3Pos), 3, 0x1406u, 0, s3, reinterpret_cast<const void *>(0));
                            pGlEnableAttrib(static_cast<unsigned int>(l3Uv));
                            pGlAttribPtr(static_cast<unsigned int>(l3Uv), 2, 0x1406u, 0, s3, reinterpret_cast<const void *>(12));
                            pGlEnableAttrib(static_cast<unsigned int>(l3Col));
                            pGlAttribPtr(static_cast<unsigned int>(l3Col), 4, 0x1401u, 1, s3, reinterpret_cast<const void *>(20));
                            pGlDrawElem(4u, mit->second.indexCount, 0x1405u, nullptr);
                        }
                    }
                }
                if (pGlDepthMask) pGlDepthMask(1);
                pGlDisable(0x0B71u);
            } else {
                pGlClearCol(0.008f, 0.024f, 0.09f, 1.0f);
                pGlClear(0x4000u);
            }
            pGlEnable(0x0BE2u);
            pGlBlend(0x0302u, 0x0303u);
            pGlEnable(0x0C11u);
            const auto &mesh = session.lastMesh;
            if (!mesh.vertices.empty() && !mesh.indices.empty()) {
                pGlUseProg(glProg);
                pGlUnif2f(locVp, static_cast<float>(curW), static_cast<float>(curH));
                pGlBindTex(0x0DE1u, glTex);
                uint64_t curAtlasVer = FontAtlas::getAtlasVersion();
                if (pGlTexImg && curAtlasVer != linuxAtlasVer) {
                    auto rgba = FontAtlas::getRgbaAtlas();
                    pGlTexImg(0x0DE1u, 0, 0x1908, FontAtlas::ATLAS_W, FontAtlas::ATLAS_H, 0, 0x1908, 0x1401, rgba.data());
                    linuxAtlasVer = curAtlasVer;
                }
                pGlUnif1i(locAtl, 0);
                pGlBindBuf(0x8892u, glVbo);
                pGlBufData(0x8892u, static_cast<ptrdiff_t>(mesh.vertices.size() * sizeof(UiVertex)), mesh.vertices.data(), 0x88E0u);
                pGlBindBuf(0x8893u, glIbo);
                pGlBufData(0x8893u, static_cast<ptrdiff_t>(mesh.indices.size() * sizeof(uint32_t)), mesh.indices.data(), 0x88E0u);
                constexpr int st = sizeof(UiVertex);
                pGlEnableAttrib(static_cast<unsigned int>(locPos));
                pGlAttribPtr(static_cast<unsigned int>(locPos), 2, 0x1406u, 0, st, reinterpret_cast<const void *>(0));
                pGlEnableAttrib(static_cast<unsigned int>(locUv));
                pGlAttribPtr(static_cast<unsigned int>(locUv), 2, 0x1406u, 0, st, reinterpret_cast<const void *>(8));
                pGlEnableAttrib(static_cast<unsigned int>(locCol));
                pGlAttribPtr(static_cast<unsigned int>(locCol), 4, 0x1401u, 1, st, reinterpret_cast<const void *>(16));
                for (const auto &b : mesh.batches) {
                    if (b.indexCount == 0) continue;
                    int sx = std::clamp(static_cast<int>(b.clipRect.x), 0, curW);
                    int ex = std::clamp(static_cast<int>(b.clipRect.x + b.clipRect.width), 0, curW);
                    int sy = std::clamp(static_cast<int>(b.clipRect.y), 0, curH);
                    int ey = std::clamp(static_cast<int>(b.clipRect.y + b.clipRect.height), 0, curH);
                    if (ex <= sx || ey <= sy) continue;
                    pGlScissor(sx, curH - ey, ex - sx, ey - sy);
                    pGlDrawElem(4u, static_cast<int>(b.indexCount), 0x1405u, reinterpret_cast<const void *>(static_cast<uintptr_t>(b.indexOffset * sizeof(uint32_t))));
                }
            }
            pGlDisable(0x0C11u);
            pEglSwap(eglDpy, eglSurf);
        } else if (pXCreateImage && pXPutImage && pXDefaultVisual && pXDefaultGC && pXDefaultDepth) {
            bool had3d = !session.gfxPasses.empty();
            if (had3d) rasterize3dSoftware(session.gfxPasses, session.gfxTextures, session.gfxMeshes, curW, curH, fb);
            rasterizeMeshSoftware(session.lastMesh, curW, curH, fb, !had3d);
            XImageRaw *img = pXCreateImage(dpy, pXDefaultVisual(dpy, scr), static_cast<unsigned int>(pXDefaultDepth(dpy, scr)),
                                           2 /*ZPixmap*/, 0, reinterpret_cast<char *>(fb.data()),
                                           static_cast<unsigned int>(curW), static_cast<unsigned int>(curH), 32, 0);
            if (img) {
                pXPutImage(dpy, win, pXDefaultGC(dpy, scr), img, 0, 0, 0, 0, static_cast<unsigned int>(curW), static_cast<unsigned int>(curH));
                img->data = nullptr;
                if (pXDestroyImage) pXDestroyImage(img);
                else free(img);
            }
            if (pXFlush) pXFlush(dpy);
        }
        int tfps = session.targetFps;
        double targetMs = (tfps > 0) ? (1000.0 / static_cast<double>(std::clamp(tfps, 1, 240))) : 16.0;
        double frameElapsedMs = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - frameStartTime).count();
        if (frameElapsedMs < targetMs) {
            long remUs = static_cast<long>((targetMs - frameElapsedMs) * 1000.0);
            if (remUs > 500) usleep(static_cast<useconds_t>(remUs));
        }
    }

    if (jsFd >= 0) close(jsFd);
    LinuxAudioMixer::shared().stop();

    if (glLib) dlclose(glLib);
    if (eglLib) dlclose(eglLib);
    pXCloseDisplay(dpy);
    dlclose(x11);
    return 0;
}

} // namespace MemeUI

#endif // __linux__ && !__ANDROID__
