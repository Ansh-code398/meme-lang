#if defined(__ANDROID__)

#include <android/native_activity.h>
#include <android/native_window.h>
#include <android/input.h>
#include <android/keycodes.h>
#include <android/looper.h>
#include <android/configuration.h>
#include <android/asset_manager.h>
#include <android/sensor.h>
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <SLES/OpenSLES.h>
#include <SLES/OpenSLES_Android.h>
#include <jni.h>
#include <pthread.h>
#include <unistd.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "../../ui/MemeUiTypes.h"
#include "../../ui/MemeUiTessellator.h"
#include "../../ui/MemeUiRuntime.h"
#include "../../platform/MemeNativeApis.h"

extern "C" int meme_user_entrypoint(int argc, char *argv[]);
extern "C" MemeUI::UiSession *meme_host_get_session();
extern "C" void meme_host_rerender();

namespace {

const char *kAndroidVertSrc = R"(
attribute vec2 aPos;
attribute vec2 aUv;
attribute vec4 aCol;
uniform vec2 uViewport;
varying vec2 vUv;
varying vec4 vCol;
void main() {
    float nx = (aPos.x / max(1.0, uViewport.x)) * 2.0 - 1.0;
    float ny = 1.0 - (aPos.y / max(1.0, uViewport.y)) * 2.0;
    gl_Position = vec4(nx, ny, 0.0, 1.0);
    vUv = aUv;
    vCol = aCol;
}
)";

const char *kAndroidFragSrc = R"(
precision mediump float;
uniform sampler2D uAtlas;
varying vec2 vUv;
varying vec4 vCol;
void main() {
    vec4 tex = texture2D(uAtlas, vUv);
    gl_FragColor = vec4(vCol.rgb * tex.rgb, vCol.a * tex.a);
}
)";

const char *kAndroid3dVertSrc = R"(
attribute vec3 aPos;
attribute vec2 aUv;
attribute vec4 aCol;
uniform mat4 uMvp;
uniform mat4 uModel;
uniform vec3 uCamPos;
varying vec2 vUv;
varying vec4 vCol;
varying float vDist;
void main() {
    vec4 worldPos = uModel * vec4(aPos, 1.0);
    gl_Position = uMvp * vec4(aPos, 1.0);
    vUv = aUv;
    vCol = aCol;
    vDist = length(worldPos.xyz - uCamPos);
}
)";

const char *kAndroid3dFragSrc = R"(
precision mediump float;
uniform sampler2D uTex;
uniform vec3 uFogColor;
uniform float uFogStart;
uniform float uFogEnd;
uniform float uAlphaCutout;
varying vec2 vUv;
varying vec4 vCol;
varying float vDist;
void main() {
    vec4 tex = texture2D(uTex, vUv);
    float alpha = tex.a * vCol.a;
    if (uAlphaCutout > 0.5 && alpha < 0.5) discard;
    vec3 lit = tex.rgb * vCol.rgb;
    float fogT = clamp((vDist - uFogStart) / max(0.001, uFogEnd - uFogStart), 0.0, 1.0);
    gl_FragColor = vec4(mix(lit, uFogColor, fogT), alpha);
}
)";

struct GlMat4 {
    float m[16];
};

inline GlMat4 mulGlMat4(const GlMat4 &a, const GlMat4 &b) {
    GlMat4 r{};
    for (int col = 0; col < 4; ++col) {
        for (int row = 0; row < 4; ++row) {
            r.m[col * 4 + row] =
                a.m[0 * 4 + row] * b.m[col * 4 + 0] +
                a.m[1 * 4 + row] * b.m[col * 4 + 1] +
                a.m[2 * 4 + row] * b.m[col * 4 + 2] +
                a.m[3 * 4 + row] * b.m[col * 4 + 3];
        }
    }
    return r;
}

inline GlMat4 buildGlPerspective(float fovDeg, float aspect, float nearZ, float farZ) {
    float rad = std::clamp(fovDeg, 10.0f, 170.0f) * (3.1415926535f / 180.0f);
    float f = 1.0f / std::tan(rad * 0.5f);
    float nz = std::max(0.01f, nearZ);
    float fz = std::max(nz + 0.1f, farZ);
    GlMat4 p{};
    p.m[0] = f / std::max(0.01f, aspect);
    p.m[5] = f;
    p.m[10] = -(fz + nz) / (fz - nz);
    p.m[11] = -1.0f;
    p.m[14] = -(2.0f * fz * nz) / (fz - nz);
    return p;
}

inline GlMat4 buildGlView(float cx, float cy, float cz, float yaw, float pitch) {
    float cp = std::cos(pitch), sp = std::sin(pitch);
    float cyaw = std::cos(yaw), syaw = std::sin(yaw);
    float fx = syaw * cp, fy = sp, fz = -cyaw * cp;
    float rx = cyaw, ry = 0.0f, rz = syaw;
    float ux = ry * fz - rz * fy;
    float uy = rz * fx - rx * fz;
    float uz = rx * fy - ry * fx;
    GlMat4 v{};
    v.m[0] = rx; v.m[4] = ry; v.m[8] = rz; v.m[12] = -(rx * cx + ry * cy + rz * cz);
    v.m[1] = ux; v.m[5] = uy; v.m[9] = uz; v.m[13] = -(ux * cx + uy * cy + uz * cz);
    v.m[2] = -fx; v.m[6] = -fy; v.m[10] = -fz; v.m[14] = (fx * cx + fy * cy + fz * cz);
    v.m[15] = 1.0f;
    return v;
}

inline GlMat4 buildGlModel(float mx, float my, float mz, float rotY, float scale, float rotX = 0.0f, float rotZ = 0.0f) {
    float cx = std::cos(rotX), sx = std::sin(rotX);
    float cy = std::cos(rotY), sy = std::sin(rotY);
    float cz = std::cos(rotZ), sz = std::sin(rotZ);
    GlMat4 m{};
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

struct SlActiveVoice {
    std::vector<int16_t> samples;
    int sampleRate = 22050;
    double pos = 0.0;
    double step = 1.0;
    double volume = 1.0;
};

struct AndroidAudioMixer {
    static constexpr int kOutRate = 44100;
    static constexpr int kBufFrames = 1024;
    SLObjectItf engineObj = nullptr;
    SLEngineItf engineItf = nullptr;
    SLObjectItf outputMixObj = nullptr;
    SLObjectItf playerObj = nullptr;
    SLPlayItf playItf = nullptr;
    SLAndroidSimpleBufferQueueItf bufQueue = nullptr;
    int16_t buffers[2][kBufFrames]{};
    int nextBuf = 0;
    std::mutex mu;
    std::mutex initMu;
    std::vector<SlActiveVoice> voices;
    std::atomic<bool> started{false};

    static AndroidAudioMixer &shared() {
        static AndroidAudioMixer inst;
        return inst;
    }

    void fillAndEnqueue(int bufIdx) {
        int16_t *out = buffers[bufIdx];
        std::memset(out, 0, sizeof(buffers[bufIdx]));
        std::vector<int32_t> acc(kBufFrames, 0);
        {
            std::lock_guard<std::mutex> lk(mu);
            for (size_t vi = 0; vi < voices.size();) {
                auto &v = voices[vi];
                size_t len = v.samples.size();
                if (len == 0 || v.pos >= static_cast<double>(len)) {
                    voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                    continue;
                }
                for (int i = 0; i < kBufFrames && v.pos < static_cast<double>(len); ++i) {
                    acc[static_cast<size_t>(i)] += static_cast<int32_t>(v.samples[static_cast<size_t>(v.pos)] * v.volume);
                    v.pos += v.step;
                }
                if (v.pos >= static_cast<double>(len)) {
                    voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                } else ++vi;
            }
        }
        for (int i = 0; i < kBufFrames; ++i) {
            out[i] = static_cast<int16_t>(std::clamp(acc[static_cast<size_t>(i)], -32767, 32767));
        }
        if (bufQueue) {
            (*bufQueue)->Enqueue(bufQueue, out, kBufFrames * sizeof(int16_t));
        }
    }

    static void slCallback(SLAndroidSimpleBufferQueueItf, void *ctx) {
        auto *self = static_cast<AndroidAudioMixer *>(ctx);
        if (!self) return;
        int idx = self->nextBuf;
        self->nextBuf = (self->nextBuf + 1) & 1;
        self->fillAndEnqueue(idx);
    }

    void ensureStarted() {
        std::lock_guard<std::mutex> lk(initMu);
        if (started.load()) return;
        if (slCreateEngine(&engineObj, 0, nullptr, 0, nullptr, nullptr) != SL_RESULT_SUCCESS || !engineObj) return;
        (*engineObj)->Realize(engineObj, SL_BOOLEAN_FALSE);
        (*engineObj)->GetInterface(engineObj, SL_IID_ENGINE, &engineItf);
        if (!engineItf) return;
        (*engineItf)->CreateOutputMix(engineItf, &outputMixObj, 0, nullptr, nullptr);
        if (outputMixObj) (*outputMixObj)->Realize(outputMixObj, SL_BOOLEAN_FALSE);

        SLDataLocator_AndroidSimpleBufferQueue locBq = {SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE, 2};
        SLDataFormat_PCM fmt = {
            SL_DATAFORMAT_PCM, 1, SL_SAMPLINGRATE_44_1,
            SL_PCMSAMPLEFORMAT_FIXED_16, SL_PCMSAMPLEFORMAT_FIXED_16,
            SL_SPEAKER_FRONT_CENTER, SL_BYTEORDER_LITTLEENDIAN
        };
        SLDataSource audioSrc = {&locBq, &fmt};
        SLDataLocator_OutputMix locMix = {SL_DATALOCATOR_OUTPUTMIX, outputMixObj};
        SLDataSink audioSnk = {&locMix, nullptr};
        const SLInterfaceID ids[1] = {SL_IID_BUFFERQUEUE};
        const SLboolean req[1] = {SL_BOOLEAN_TRUE};
        if ((*engineItf)->CreateAudioPlayer(engineItf, &playerObj, &audioSrc, &audioSnk, 1, ids, req) != SL_RESULT_SUCCESS || !playerObj) {
            return;
        }
        (*playerObj)->Realize(playerObj, SL_BOOLEAN_FALSE);
        (*playerObj)->GetInterface(playerObj, SL_IID_PLAY, &playItf);
        (*playerObj)->GetInterface(playerObj, SL_IID_BUFFERQUEUE, &bufQueue);
        if (bufQueue) {
            (*bufQueue)->RegisterCallback(bufQueue, slCallback, this);
        }
        fillAndEnqueue(0);
        fillAndEnqueue(1);
        if (playItf) {
            (*playItf)->SetPlayState(playItf, SL_PLAYSTATE_PLAYING);
        }
        started.store(true);
    }

    bool enqueueVoice(int soundId, double volume, double pitch) {
        MemeNative::RuntimeState::PcmBuffer copy;
        {
            std::lock_guard<std::mutex> slk(MemeNative::state().mu);
            auto it = MemeNative::state().pcmBuffers.find(soundId);
            if (it == MemeNative::state().pcmBuffers.end()) return false;
            copy = it->second;
        }
        if (!started.load()) ensureStarted();
        if (!started.load()) return false;
        SlActiveVoice v;
        v.samples = std::move(copy.samples);
        v.sampleRate = copy.sampleRate;
        v.pos = 0.0;
        v.step = std::clamp(pitch, 0.1, 4.0) * (static_cast<double>(std::max(1000, copy.sampleRate)) / static_cast<double>(kOutRate));
        v.volume = std::clamp(volume, 0.0, 1.0);
        std::lock_guard<std::mutex> lk(mu);
        if (voices.size() < 24) voices.push_back(std::move(v));
        return true;
    }
};

struct CachedAndTex { uint64_t version = 0; GLuint glId = 0; };
struct CachedAndMesh { uint64_t version = 0; GLuint vbo = 0; GLuint ibo = 0; GLsizei indexCount = 0; };

struct AndroidAppState {
    ANativeActivity *activity = nullptr;
    ANativeWindow *window = nullptr;
    ANativeWindow *pendingWindow = nullptr;
    AInputQueue *inputQueue = nullptr;
    AInputQueue *pendingInputQueue = nullptr;
    pthread_mutex_t mtx = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cond = PTHREAD_COND_INITIALIZER;
    ALooper *looper = nullptr;
    pthread_t thread{};
    std::atomic<bool> running{false};
    std::atomic<bool> initialized{false};
    float densityScale = 2.5f;

    EGLDisplay display = EGL_NO_DISPLAY;
    EGLSurface surface = EGL_NO_SURFACE;
    EGLContext context = EGL_NO_CONTEXT;
    EGLint width = 0;
    EGLint height = 0;

    GLuint program = 0;
    GLuint atlasTex = 0;
    uint64_t atlasVersion = 0;
    GLuint vbo = 0;
    GLuint ibo = 0;
    GLint locPos = -1, locUv = -1, locCol = -1, locVp = -1, locAtlas = -1;

    GLuint prog3d = 0;
    GLuint whiteTex = 0;
    GLint l3Pos = -1, l3Uv = -1, l3Col = -1;
    GLint l3Mvp = -1, l3Model = -1, l3Cam = -1, l3Tex = -1, l3FogCol = -1, l3FogStart = -1, l3FogEnd = -1, l3Cutout = -1;
    std::unordered_map<int, CachedAndTex> tex3dCache;
    std::unordered_map<int, CachedAndMesh> mesh3dCache;
    int primaryPointerId = -1;

    bool touchActive = false;
    bool touchScrolled = false;
    float touchStartX = 0.0f;
    float touchStartY = 0.0f;
    float lastTouchX = 0.0f;
    float lastTouchY = 0.0f;
    float scrollVelX = 0.0f;
    float scrollVelY = 0.0f;
};

GLuint compileShader(GLenum type, const char *src) {
    GLuint s = glCreateShader(type);
    glShaderSource(s, 1, &src, nullptr);
    glCompileShader(s);
    return s;
}

void initGles(AndroidAppState *st) {
    if (!st->window) return;
    st->display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    eglInitialize(st->display, nullptr, nullptr);
    const EGLint attribs24[] = {
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT,
        EGL_BLUE_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_RED_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_DEPTH_SIZE, 24,
        EGL_NONE
    };
    const EGLint attribs16[] = {
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT,
        EGL_BLUE_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_RED_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_DEPTH_SIZE, 16,
        EGL_NONE
    };
    const EGLint attribs0[] = {
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT,
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT,
        EGL_BLUE_SIZE, 8, EGL_GREEN_SIZE, 8, EGL_RED_SIZE, 8, EGL_ALPHA_SIZE, 8,
        EGL_NONE
    };
    EGLConfig cfg;
    EGLint numCfg = 0;
    eglChooseConfig(st->display, attribs24, &cfg, 1, &numCfg);
    if (numCfg == 0) eglChooseConfig(st->display, attribs16, &cfg, 1, &numCfg);
    if (numCfg == 0) eglChooseConfig(st->display, attribs0, &cfg, 1, &numCfg);
    st->surface = eglCreateWindowSurface(st->display, cfg, st->window, nullptr);
    const EGLint ctxAttribs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    st->context = eglCreateContext(st->display, cfg, EGL_NO_CONTEXT, ctxAttribs);
    eglMakeCurrent(st->display, st->surface, st->surface, st->context);
    eglQuerySurface(st->display, st->surface, EGL_WIDTH, &st->width);
    eglQuerySurface(st->display, st->surface, EGL_HEIGHT, &st->height);

    GLuint vs = compileShader(GL_VERTEX_SHADER, kAndroidVertSrc);
    GLuint fs = compileShader(GL_FRAGMENT_SHADER, kAndroidFragSrc);
    st->program = glCreateProgram();
    glAttachShader(st->program, vs);
    glAttachShader(st->program, fs);
    glLinkProgram(st->program);
    glDeleteShader(vs);
    glDeleteShader(fs);

    st->locPos = glGetAttribLocation(st->program, "aPos");
    st->locUv = glGetAttribLocation(st->program, "aUv");
    st->locCol = glGetAttribLocation(st->program, "aCol");
    st->locVp = glGetUniformLocation(st->program, "uViewport");
    st->locAtlas = glGetUniformLocation(st->program, "uAtlas");

    glGenTextures(1, &st->atlasTex);
    glBindTexture(GL_TEXTURE_2D, st->atlasTex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    auto rgba = MemeUI::FontAtlas::getRgbaAtlas();
    st->atlasVersion = MemeUI::FontAtlas::getAtlasVersion();
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, MemeUI::FontAtlas::ATLAS_W, MemeUI::FontAtlas::ATLAS_H, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());

    glGenBuffers(1, &st->vbo);
    glGenBuffers(1, &st->ibo);

    GLuint vs3 = compileShader(GL_VERTEX_SHADER, kAndroid3dVertSrc);
    GLuint fs3 = compileShader(GL_FRAGMENT_SHADER, kAndroid3dFragSrc);
    st->prog3d = glCreateProgram();
    glAttachShader(st->prog3d, vs3);
    glAttachShader(st->prog3d, fs3);
    glLinkProgram(st->prog3d);
    glDeleteShader(vs3);
    glDeleteShader(fs3);
    st->l3Pos = glGetAttribLocation(st->prog3d, "aPos");
    st->l3Uv = glGetAttribLocation(st->prog3d, "aUv");
    st->l3Col = glGetAttribLocation(st->prog3d, "aCol");
    st->l3Mvp = glGetUniformLocation(st->prog3d, "uMvp");
    st->l3Model = glGetUniformLocation(st->prog3d, "uModel");
    st->l3Cam = glGetUniformLocation(st->prog3d, "uCamPos");
    st->l3Tex = glGetUniformLocation(st->prog3d, "uTex");
    st->l3FogCol = glGetUniformLocation(st->prog3d, "uFogColor");
    st->l3FogStart = glGetUniformLocation(st->prog3d, "uFogStart");
    st->l3FogEnd = glGetUniformLocation(st->prog3d, "uFogEnd");
    st->l3Cutout = glGetUniformLocation(st->prog3d, "uAlphaCutout");

    glGenTextures(1, &st->whiteTex);
    glBindTexture(GL_TEXTURE_2D, st->whiteTex);
    uint8_t whitePx[4] = {255, 255, 255, 255};
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, whitePx);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
}

void termGles(AndroidAppState *st) {
    if (st->display != EGL_NO_DISPLAY) {
        eglMakeCurrent(st->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (st->context != EGL_NO_CONTEXT) eglDestroyContext(st->display, st->context);
        if (st->surface != EGL_NO_SURFACE) eglDestroySurface(st->display, st->surface);
        eglTerminate(st->display);
    }
    st->display = EGL_NO_DISPLAY;
    st->context = EGL_NO_CONTEXT;
    st->surface = EGL_NO_SURFACE;
    st->program = 0;
    st->prog3d = 0;
    st->atlasTex = 0;
    st->whiteTex = 0;
    st->vbo = 0;
    st->ibo = 0;
    st->atlasVersion = 0;
    st->tex3dCache.clear();
    st->mesh3dCache.clear();
}

void drawGlesFrame(AndroidAppState *st, MemeUI::UiSession *sess) {
    if (st->display == EGL_NO_DISPLAY || !sess) return;
    eglQuerySurface(st->display, st->surface, EGL_WIDTH, &st->width);
    eglQuerySurface(st->display, st->surface, EGL_HEIGHT, &st->height);
    float scale = std::max(1.0f, st->densityScale);
    float vw = static_cast<float>(st->width) / scale;
    float vh = static_cast<float>(st->height) / scale;
    if (vw <= 1.0f || vh <= 1.0f) return;

    sess->input.dpiScale = scale;
    sess->input.safeTop = 24.0f;
    sess->input.safeBottom = 16.0f;
    if (sess->needsRender || sess->lastMesh.vertices.empty() || sess->isImmediateMode) {
        sess->renderFrame(vw, vh);
    }
    uint64_t curVer = MemeUI::FontAtlas::getAtlasVersion();
    if (st->atlasTex && curVer != st->atlasVersion) {
        glBindTexture(GL_TEXTURE_2D, st->atlasTex);
        auto rgba = MemeUI::FontAtlas::getRgbaAtlas();
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, MemeUI::FontAtlas::ATLAS_W, MemeUI::FontAtlas::ATLAS_H, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());
        st->atlasVersion = curVer;
    }

    glViewport(0, 0, st->width, st->height);
    glDisable(GL_SCISSOR_TEST);
    if (!sess->gfxPasses.empty() && st->prog3d) {
        const auto &fp = sess->gfxPasses.front();
        glClearColor(fp.skyR, fp.skyG, fp.skyB, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);

        for (auto it = st->tex3dCache.begin(); it != st->tex3dCache.end();) {
            if (sess->gfxTextures.find(it->first) == sess->gfxTextures.end()) {
                if (it->second.glId) glDeleteTextures(1, &it->second.glId);
                it = st->tex3dCache.erase(it);
            } else ++it;
        }
        for (const auto &kv : sess->gfxTextures) {
            auto &entry = st->tex3dCache[kv.first];
            if (entry.version != kv.second.version || !entry.glId) {
                if (!entry.glId) glGenTextures(1, &entry.glId);
                glBindTexture(GL_TEXTURE_2D, entry.glId);
                GLint filt = kv.second.nearestFilter ? GL_NEAREST : GL_LINEAR;
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filt);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filt);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
                glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, kv.second.width, kv.second.height, 0, GL_RGBA, GL_UNSIGNED_BYTE, kv.second.rgba.data());
                entry.version = kv.second.version;
            }
        }
        for (auto it = st->mesh3dCache.begin(); it != st->mesh3dCache.end();) {
            if (sess->gfxMeshes.find(it->first) == sess->gfxMeshes.end()) {
                if (it->second.vbo) glDeleteBuffers(1, &it->second.vbo);
                if (it->second.ibo) glDeleteBuffers(1, &it->second.ibo);
                it = st->mesh3dCache.erase(it);
            } else ++it;
        }
        for (const auto &kv : sess->gfxMeshes) {
            auto &entry = st->mesh3dCache[kv.first];
            if (entry.version != kv.second.version) {
                if (!kv.second.vertexBytes.empty() && !kv.second.indexBytes.empty()) {
                    if (!entry.vbo) glGenBuffers(1, &entry.vbo);
                    if (!entry.ibo) glGenBuffers(1, &entry.ibo);
                    glBindBuffer(GL_ARRAY_BUFFER, entry.vbo);
                    glBufferData(GL_ARRAY_BUFFER, static_cast<GLsizeiptr>(kv.second.vertexBytes.size()), kv.second.vertexBytes.data(), GL_STATIC_DRAW);
                    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, entry.ibo);
                    glBufferData(GL_ELEMENT_ARRAY_BUFFER, static_cast<GLsizeiptr>(kv.second.indexBytes.size()), kv.second.indexBytes.data(), GL_STATIC_DRAW);
                    entry.indexCount = static_cast<GLsizei>(kv.second.indexBytes.size() / sizeof(uint32_t));
                } else {
                    entry.indexCount = 0;
                }
                entry.version = kv.second.version;
            }
        }

        glEnable(GL_DEPTH_TEST);
        glUseProgram(st->prog3d);
        float aspect = static_cast<float>(st->width) / std::max(1.0f, static_cast<float>(st->height));
        for (const auto &p : sess->gfxPasses) {
            GlMat4 proj = buildGlPerspective(p.fovDeg, aspect, p.nearZ, p.farZ);
            GlMat4 view = buildGlView(p.camX, p.camY, p.camZ, p.yaw, p.pitch);
            GlMat4 vp = mulGlMat4(proj, view);
            glUniform3f(st->l3Cam, p.camX, p.camY, p.camZ);
            glUniform3f(st->l3FogCol, p.skyR, p.skyG, p.skyB);
            glUniform1f(st->l3FogStart, p.fogStart);
            glUniform1f(st->l3FogEnd, p.fogEnd);
            glUniform1i(st->l3Tex, 0);

            for (int mode = 0; mode <= 2; ++mode) {
                if (mode == 2) {
                    glEnable(GL_BLEND);
                    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
                    glDepthMask(GL_FALSE);
                } else {
                    glDisable(GL_BLEND);
                    glDepthMask(GL_TRUE);
                }
                glUniform1f(st->l3Cutout, (mode == 1) ? 1.0f : 0.0f);
                for (const auto &dc : p.drawCmds) {
                    if (dc.passMode != mode) continue;
                    auto mit = st->mesh3dCache.find(dc.meshId);
                    if (mit == st->mesh3dCache.end() || !mit->second.vbo || !mit->second.ibo || mit->second.indexCount == 0) continue;
                    GlMat4 model = buildGlModel(dc.modelX, dc.modelY, dc.modelZ, dc.rotY, dc.scale, dc.rotX, dc.rotZ);
                    GlMat4 mvp = mulGlMat4(vp, model);
                    glUniformMatrix4fv(st->l3Mvp, 1, GL_FALSE, mvp.m);
                    glUniformMatrix4fv(st->l3Model, 1, GL_FALSE, model.m);

                    GLuint tid = st->whiteTex;
                    auto tit = st->tex3dCache.find(dc.texId);
                    if (tit != st->tex3dCache.end() && tit->second.glId) tid = tit->second.glId;
                    glActiveTexture(GL_TEXTURE0);
                    glBindTexture(GL_TEXTURE_2D, tid);

                    glBindBuffer(GL_ARRAY_BUFFER, mit->second.vbo);
                    glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, mit->second.ibo);
                    constexpr GLsizei s3 = sizeof(MemeUI::Gfx3dVertex);
                    glEnableVertexAttribArray(static_cast<GLuint>(st->l3Pos));
                    glVertexAttribPointer(static_cast<GLuint>(st->l3Pos), 3, GL_FLOAT, GL_FALSE, s3, reinterpret_cast<const void *>(0));
                    glEnableVertexAttribArray(static_cast<GLuint>(st->l3Uv));
                    glVertexAttribPointer(static_cast<GLuint>(st->l3Uv), 2, GL_FLOAT, GL_FALSE, s3, reinterpret_cast<const void *>(12));
                    glEnableVertexAttribArray(static_cast<GLuint>(st->l3Col));
                    glVertexAttribPointer(static_cast<GLuint>(st->l3Col), 4, GL_UNSIGNED_BYTE, GL_TRUE, s3, reinterpret_cast<const void *>(20));
                    glDrawElements(GL_TRIANGLES, mit->second.indexCount, GL_UNSIGNED_INT, nullptr);
                }
            }
        }
        glDepthMask(GL_TRUE);
        glDisable(GL_DEPTH_TEST);
    } else {
        glClearColor(0.008f, 0.024f, 0.09f, 1.0f);
        glClear(GL_COLOR_BUFFER_BIT);
    }
    glEnable(GL_BLEND);
    glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
    glEnable(GL_SCISSOR_TEST);

    const auto &mesh = sess->lastMesh;
    if (!mesh.vertices.empty() && !mesh.indices.empty()) {
        glUseProgram(st->program);
        glUniform2f(st->locVp, vw, vh);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, st->atlasTex);
        glUniform1i(st->locAtlas, 0);

        glBindBuffer(GL_ARRAY_BUFFER, st->vbo);
        glBufferData(GL_ARRAY_BUFFER, static_cast<GLsizeiptr>(mesh.vertices.size() * sizeof(MemeUI::UiVertex)), mesh.vertices.data(), GL_STREAM_DRAW);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, st->ibo);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, static_cast<GLsizeiptr>(mesh.indices.size() * sizeof(uint32_t)), mesh.indices.data(), GL_STREAM_DRAW);

        constexpr GLsizei stride = sizeof(MemeUI::UiVertex);
        glEnableVertexAttribArray(static_cast<GLuint>(st->locPos));
        glVertexAttribPointer(static_cast<GLuint>(st->locPos), 2, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<const void *>(0));
        glEnableVertexAttribArray(static_cast<GLuint>(st->locUv));
        glVertexAttribPointer(static_cast<GLuint>(st->locUv), 2, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<const void *>(8));
        glEnableVertexAttribArray(static_cast<GLuint>(st->locCol));
        glVertexAttribPointer(static_cast<GLuint>(st->locCol), 4, GL_UNSIGNED_BYTE, GL_TRUE, stride, reinterpret_cast<const void *>(16));

        for (const auto &batch : mesh.batches) {
            if (batch.indexCount == 0) continue;
            GLint sx = static_cast<GLint>(std::clamp(batch.clipRect.x * scale, 0.0f, static_cast<float>(st->width)));
            GLint ex = static_cast<GLint>(std::clamp((batch.clipRect.x + batch.clipRect.width) * scale, 0.0f, static_cast<float>(st->width)));
            GLint syTop = static_cast<GLint>(std::clamp(batch.clipRect.y * scale, 0.0f, static_cast<float>(st->height)));
            GLint eyBot = static_cast<GLint>(std::clamp((batch.clipRect.y + batch.clipRect.height) * scale, 0.0f, static_cast<float>(st->height)));
            if (ex <= sx || eyBot <= syTop) continue;
            glScissor(sx, st->height - eyBot, ex - sx, eyBot - syTop);
            glDrawElements(GL_TRIANGLES, static_cast<GLsizei>(batch.indexCount), GL_UNSIGNED_INT,
                           reinterpret_cast<const void *>(static_cast<uintptr_t>(batch.indexOffset * sizeof(uint32_t))));
        }
    }
    glDisable(GL_SCISSOR_TEST);
    eglSwapBuffers(st->display, st->surface);
}

void processAndroidInput(AndroidAppState *st, AInputEvent *ev, MemeUI::UiSession *sess) {
    if (!sess) return;
    int type = AInputEvent_getType(ev);
    float scale = std::max(1.0f, st->densityScale);
    if (type == AINPUT_EVENT_TYPE_MOTION) {
        int src = AInputEvent_getSource(ev);
        if ((src & AINPUT_SOURCE_JOYSTICK) == AINPUT_SOURCE_JOYSTICK ||
            (src & AINPUT_SOURCE_GAMEPAD) == AINPUT_SOURCE_GAMEPAD) {
            if (sess->input.gamepads.empty()) {
                MemeUI::UiInputState::GamepadState gp;
                gp.id = 0; gp.connected = true; gp.axes.assign(6, 0.0); gp.buttons.assign(10, false);
                sess->input.gamepads.push_back(gp);
            }
            auto &gp = sess->input.gamepads[0];
            gp.connected = true;
            if (gp.axes.size() < 6) gp.axes.resize(6, 0.0);
            gp.axes[0] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_X, 0);
            gp.axes[1] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_Y, 0);
            gp.axes[2] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_Z, 0);
            gp.axes[3] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_RZ, 0);
            gp.axes[4] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_LTRIGGER, 0);
            gp.axes[5] = AMotionEvent_getAxisValue(ev, AMOTION_EVENT_AXIS_RTRIGGER, 0);
            return;
        }
        int rawAction = AMotionEvent_getAction(ev);
        int action = rawAction & AMOTION_EVENT_ACTION_MASK;
        int ptrIdx = (rawAction & AMOTION_EVENT_ACTION_POINTER_INDEX_MASK) >> AMOTION_EVENT_ACTION_POINTER_INDEX_SHIFT;
        size_t ptrCount = AMotionEvent_getPointerCount(ev);

        auto upsertTouch = [&](int64_t tid, float x, float y, const char *phase) {
            for (auto &tp : sess->input.touches) {
                if (tp.id == tid) {
                    tp.dx += (x - tp.x);
                    tp.dy += (y - tp.y);
                    tp.x = x; tp.y = y; tp.phase = phase;
                    return;
                }
            }
            MemeUI::UiInputState::TouchPoint nt;
            nt.id = tid; nt.x = x; nt.y = y; nt.dx = 0; nt.dy = 0; nt.phase = phase;
            sess->input.touches.push_back(std::move(nt));
        };

        if (action == AMOTION_EVENT_ACTION_DOWN || action == AMOTION_EVENT_ACTION_POINTER_DOWN) {
            if (ptrIdx < static_cast<int>(ptrCount)) {
                int pid = AMotionEvent_getPointerId(ev, ptrIdx);
                float px = AMotionEvent_getX(ev, ptrIdx) / scale;
                float py = AMotionEvent_getY(ev, ptrIdx) / scale;
                upsertTouch(pid, px, py, "down");
                if (st->primaryPointerId < 0) {
                    st->primaryPointerId = pid;
                    st->touchActive = true;
                    st->touchScrolled = false;
                    st->touchStartX = st->lastTouchX = px;
                    st->touchStartY = st->lastTouchY = py;
                    st->scrollVelX = 0.0f;
                    st->scrollVelY = 0.0f;
                    sess->handlePointerDown(px, py, 0, 1);
                }
                sess->needsRender = true;
            }
        } else if (action == AMOTION_EVENT_ACTION_MOVE) {
            for (size_t i = 0; i < ptrCount; ++i) {
                int pid = AMotionEvent_getPointerId(ev, i);
                float px = AMotionEvent_getX(ev, i) / scale;
                float py = AMotionEvent_getY(ev, i) / scale;
                upsertTouch(pid, px, py, "move");
                if (pid == st->primaryPointerId) {
                    float dx = px - st->lastTouchX;
                    float dy = py - st->lastTouchY;
                    st->lastTouchX = px;
                    st->lastTouchY = py;
                    float totalDist = std::hypot(px - st->touchStartX, py - st->touchStartY);
                    bool scrolled = false;
                    if (!sess->input.gameTouchMode && totalDist > 6.0f && !sess->interaction.draggingSlider) {
                        st->touchScrolled = true;
                        sess->interaction.activeId = 0;
                        sess->interaction.activeKey.clear();
                        for (auto &kv : sess->interaction.textFields) kv.second.dragging = false;
                        if (dx != 0.0f || dy != 0.0f) {
                            scrolled = sess->handleScroll(px, py, dx / 28.0f, dy / 28.0f);
                            if (scrolled) {
                                st->scrollVelX = st->scrollVelX * 0.55f + dx * 0.45f;
                                st->scrollVelY = st->scrollVelY * 0.55f + dy * 0.45f;
                            }
                        }
                    }
                    bool moved = !st->touchScrolled && sess->handlePointerMove(px, py);
                    if (scrolled || moved) sess->needsRender = true;
                }
            }
            if (sess->input.gameTouchMode) sess->needsRender = true;
        } else if (action == AMOTION_EVENT_ACTION_UP || action == AMOTION_EVENT_ACTION_POINTER_UP || action == AMOTION_EVENT_ACTION_CANCEL) {
            const char *ph = (action == AMOTION_EVENT_ACTION_CANCEL) ? "cancel" : "up";
            if (action == AMOTION_EVENT_ACTION_CANCEL) {
                for (size_t i = 0; i < ptrCount; ++i) {
                    upsertTouch(AMotionEvent_getPointerId(ev, i), AMotionEvent_getX(ev, i) / scale, AMotionEvent_getY(ev, i) / scale, "cancel");
                }
                st->primaryPointerId = -1;
                st->touchActive = false;
                sess->handlePointerUp(-9999.0f, -9999.0f, 0);
                st->scrollVelX = st->scrollVelY = 0.0f;
                st->touchScrolled = false;
                sess->needsRender = true;
            } else if (ptrIdx < static_cast<int>(ptrCount)) {
                int pid = AMotionEvent_getPointerId(ev, ptrIdx);
                float px = AMotionEvent_getX(ev, ptrIdx) / scale;
                float py = AMotionEvent_getY(ev, ptrIdx) / scale;
                upsertTouch(pid, px, py, ph);
                if (pid == st->primaryPointerId) {
                    st->primaryPointerId = -1;
                    st->touchActive = false;
                    if (st->touchScrolled && !sess->input.gameTouchMode) {
                        sess->handlePointerUp(-9999.0f, -9999.0f, 0);
                        if (std::hypot(st->scrollVelX, st->scrollVelY) <= 1.2f) {
                            st->scrollVelX = 0.0f; st->scrollVelY = 0.0f;
                        }
                    } else {
                        st->scrollVelX = 0.0f; st->scrollVelY = 0.0f;
                        sess->handlePointerUp(px, py, 0);
                    }
                    st->touchScrolled = false;
                    sess->needsRender = true;
                }
            }
        }
    } else if (type == AINPUT_EVENT_TYPE_KEY) {
        int act = AKeyEvent_getAction(ev);
        int kc = AKeyEvent_getKeyCode(ev);
        int meta = AKeyEvent_getMetaState(ev);
        MemeUI::UiKeyEvent kev;
        kev.shift = (meta & AMETA_SHIFT_ON) != 0;
        kev.ctrl = (meta & AMETA_CTRL_ON) != 0;
        kev.alt = (meta & AMETA_ALT_ON) != 0;
        if (kc == AKEYCODE_DEL) kev.key = "Backspace";
        else if (kc == AKEYCODE_FORWARD_DEL) kev.key = "Delete";
        else if (kc == AKEYCODE_ENTER) kev.key = "Enter";
        else if (kc == AKEYCODE_TAB) kev.key = "Tab";
        else if (kc == AKEYCODE_ESCAPE || kc == AKEYCODE_BACK) kev.key = "Escape";
        else if (kc == AKEYCODE_SHIFT_LEFT || kc == AKEYCODE_SHIFT_RIGHT) kev.key = "Shift";
        else if (kc == AKEYCODE_DPAD_LEFT) kev.key = "ArrowLeft";
        else if (kc == AKEYCODE_DPAD_RIGHT) kev.key = "ArrowRight";
        else if (kc == AKEYCODE_DPAD_UP) kev.key = "ArrowUp";
        else if (kc == AKEYCODE_DPAD_DOWN) kev.key = "ArrowDown";
        else if (kc == AKEYCODE_SPACE) { kev.key = " "; kev.text = " "; }
        else if (kc >= AKEYCODE_A && kc <= AKEYCODE_Z) {
            char c = static_cast<char>((kev.shift ? 'A' : 'a') + (kc - AKEYCODE_A));
            kev.key = std::string(1, c);
            if (!kev.ctrl) kev.text = kev.key;
        } else if (kc >= AKEYCODE_0 && kc <= AKEYCODE_9) {
            char c = static_cast<char>('0' + (kc - AKEYCODE_0));
            kev.key = kev.text = std::string(1, c);
        }
        if (act == AKEY_EVENT_ACTION_DOWN) {
            if (!kev.key.empty()) {
                sess->input.recordKeyDown(kev.key);
                sess->handleKeyEvent(kev);
                sess->needsRender = true;
            }
        } else if (act == AKEY_EVENT_ACTION_UP) {
            if (!kev.key.empty()) {
                sess->input.recordKeyUp(kev.key);
                sess->needsRender = true;
            }
        }
    }
}

void bindAndroidNativeHooks(AndroidAppState *st) {
    if (!st || !st->activity) return;
    static std::mutex sSensorMu;
    static MemeNative::SensorSnapshot sLatestSensors;
    static ASensorManager *sSensorMgr = nullptr;
    static ASensorEventQueue *sSensorQueue = nullptr;
    static const ASensor *sAccel = nullptr;
    static const ASensor *sGyro = nullptr;

    auto withJni = [st](const std::function<void(JNIEnv *, jobject)> &fn) {
        if (!st->activity || !st->activity->vm || !st->activity->clazz) return;
        JNIEnv *env = nullptr;
        bool attached = false;
        jint r = st->activity->vm->GetEnv(reinterpret_cast<void **>(&env), JNI_VERSION_1_6);
        if (r == JNI_EDETACHED) {
            if (st->activity->vm->AttachCurrentThread(&env, nullptr) == JNI_OK) attached = true;
        }
        if (env) {
            fn(env, st->activity->clazz);
            if (env->ExceptionCheck()) env->ExceptionClear();
        }
        if (attached) st->activity->vm->DetachCurrentThread();
    };

    auto &h = MemeNative::hooks();
    static std::mutex s_androidAssetMu;
    h.assetExists = [st](const std::string &relPath) -> bool {
        std::string cleanRel;
        if (!MemeNative::detail::normalizeAssetRelPath(relPath, cleanRel)) return false;
        if (!st || !st->activity || !st->activity->assetManager) return false;
        std::lock_guard<std::mutex> lk(s_androidAssetMu);
        AAsset *a = AAssetManager_open(st->activity->assetManager, cleanRel.c_str(), AASSET_MODE_UNKNOWN);
        if (!a) return false;
        AAsset_close(a);
        return true;
    };
    h.readAssetBytes = [st](const std::string &relPath, std::vector<uint8_t> &out) -> bool {
        out.clear();
        std::string cleanRel;
        if (!MemeNative::detail::normalizeAssetRelPath(relPath, cleanRel)) return false;
        if (!st || !st->activity || !st->activity->assetManager) return false;
        std::lock_guard<std::mutex> lk(s_androidAssetMu);
        AAsset *a = AAssetManager_open(st->activity->assetManager, cleanRel.c_str(), AASSET_MODE_BUFFER);
        if (!a) return false;
        off64_t len = AAsset_getLength64(a);
        if (len < 0 || static_cast<uint64_t>(len) > 512ULL * 1024ULL * 1024ULL) {
            AAsset_close(a);
            return false;
        }
        out.resize(static_cast<size_t>(len));
        size_t pos = 0;
        while (pos < out.size()) {
            int rd = AAsset_read(a, out.data() + pos, out.size() - pos);
            if (rd <= 0) break;
            pos += static_cast<size_t>(rd);
        }
        AAsset_close(a);
        if (pos != out.size()) {
            out.clear();
            return false;
        }
        return true;
    };
    h.requestRerender = []() {
        meme_host_rerender();
        if (auto *s = meme_host_get_session()) s->needsRender = true;
    };
    h.getAppPaths = [st]() -> MemeNative::PathsInfo {
        MemeNative::PathsInfo p;
        if (st->activity->internalDataPath) {
            std::string base = st->activity->internalDataPath;
            p.appData = base + "/data";
            p.cache = base + "/cache";
            p.documents = base + "/docs";
            p.temp = base + "/tmp";
        } else {
            p.appData = "/data/local/tmp/meme";
            p.cache = "/data/local/tmp/meme_cache";
            p.documents = p.appData;
            p.temp = "/data/local/tmp";
        }
        std::error_code ec;
        std::filesystem::create_directories(p.appData, ec);
        std::filesystem::create_directories(p.cache, ec);
        return p;
    };
    h.getDeviceInfo = [st, withJni]() -> MemeNative::DeviceInfo {
        MemeNative::DeviceInfo d;
        d.os = "android";
        d.arch = MemeNative::defaultArchName();
        d.isMobile = true; d.isDesktop = false; d.isWeb = false;
        d.model = "Android Device";
        if (st->activity && st->activity->assetManager) {
            AConfiguration *cfg = AConfiguration_new();
            AConfiguration_fromAssetManager(cfg, st->activity->assetManager);
            char lang[3] = {0, 0, 0}, ctry[3] = {0, 0, 0};
            AConfiguration_getLanguage(cfg, lang);
            AConfiguration_getCountry(cfg, ctry);
            if (lang[0]) {
                d.locale = std::string(lang) + (ctry[0] ? ("-" + std::string(ctry)) : "");
            }
            int night = AConfiguration_getUiModeNight(cfg);
            d.isDark = (night != ACONFIGURATION_UI_MODE_NIGHT_NO);
            d.theme = d.isDark ? "dark" : "light";
            AConfiguration_delete(cfg);
        }
        withJni([&d](JNIEnv *env, jobject) {
            jclass bCls = env->FindClass("android/os/Build");
            if (bCls) {
                jfieldID mf = env->GetStaticFieldID(bCls, "MODEL", "Ljava/lang/String;");
                if (mf) {
                    jstring jm = static_cast<jstring>(env->GetStaticObjectField(bCls, mf));
                    if (jm) {
                        const char *p = env->GetStringUTFChars(jm, nullptr);
                        if (p) { d.model = p; env->ReleaseStringUTFChars(jm, p); }
                        env->DeleteLocalRef(jm);
                    }
                }
                env->DeleteLocalRef(bCls);
            }
            jclass vCls = env->FindClass("android/os/Build$VERSION");
            if (vCls) {
                jfieldID rf = env->GetStaticFieldID(vCls, "RELEASE", "Ljava/lang/String;");
                if (rf) {
                    jstring jv = static_cast<jstring>(env->GetStaticObjectField(vCls, rf));
                    if (jv) {
                        const char *p = env->GetStringUTFChars(jv, nullptr);
                        if (p) { d.osVersion = p; env->ReleaseStringUTFChars(jv, p); }
                        env->DeleteLocalRef(jv);
                    }
                }
                env->DeleteLocalRef(vCls);
            }
        });
        return d;
    };
    h.getScreenInfo = [st]() -> MemeNative::ScreenInfo {
        MemeNative::ScreenInfo s;
        float sc = st->densityScale > 0.0f ? st->densityScale : 1.0f;
        s.scale = sc;
        if (auto *sess = meme_host_get_session()) {
            s.width = sess->input.viewportW;
            s.height = sess->input.viewportH;
            s.safeTop = sess->input.safeTop;
            s.safeBottom = sess->input.safeBottom;
        }
        return s;
    };
    h.hapticVibrate = [withJni](int ms) -> bool {
        bool ok = false;
        withJni([ms, &ok](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID gss = env->GetMethodID(actCls, "getSystemService", "(Ljava/lang/String;)Ljava/lang/Object;");
            jstring svcName = env->NewStringUTF("vibrator");
            jobject vib = env->CallObjectMethod(act, gss, svcName);
            env->DeleteLocalRef(svcName);
            if (vib && !env->ExceptionCheck()) {
                jclass vCls = env->GetObjectClass(vib);
                jmethodID vm = env->GetMethodID(vCls, "vibrate", "(J)V");
                if (vm && !env->ExceptionCheck()) {
                    env->CallVoidMethod(vib, vm, static_cast<jlong>(std::max(1, ms)));
                    ok = !env->ExceptionCheck();
                }
                env->DeleteLocalRef(vCls);
                env->DeleteLocalRef(vib);
            }
            env->DeleteLocalRef(actCls);
        });
        return ok;
    };
    h.hapticImpact = [](const std::string &style) -> bool {
        return MemeNative::hapticVibrate(style == "heavy" ? 35 : (style == "light" ? 12 : 20));
    };
    h.hapticNotify = [](const std::string &type) -> bool {
        return MemeNative::hapticVibrate(type == "error" ? 50 : 25);
    };
    h.hapticSelection = []() -> bool { return MemeNative::hapticVibrate(10); };
    h.playPcm = [](int soundId, double volume, double pitch) -> bool {
        return AndroidAudioMixer::shared().enqueueVoice(soundId, volume, pitch);
    };
    h.getBatteryInfo = [withJni]() -> MemeNative::BatteryInfo {
        MemeNative::BatteryInfo b;
        withJni([&b](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID gss = env->GetMethodID(actCls, "getSystemService", "(Ljava/lang/String;)Ljava/lang/Object;");
            jstring svc = env->NewStringUTF("batterymanager");
            jobject bm = env->CallObjectMethod(act, gss, svc);
            env->DeleteLocalRef(svc);
            if (bm && !env->ExceptionCheck()) {
                jclass bCls = env->GetObjectClass(bm);
                jmethodID gip = env->GetMethodID(bCls, "getIntProperty", "(I)I");
                jmethodID ic = env->GetMethodID(bCls, "isCharging", "()Z");
                if (gip) {
                    int lvl = env->CallIntMethod(bm, gip, 4 /*BATTERY_PROPERTY_CAPACITY*/);
                    if (lvl >= 0 && lvl <= 100) { b.level = lvl; b.supported = true; }
                }
                if (ic && !env->ExceptionCheck()) b.charging = (env->CallBooleanMethod(bm, ic) != JNI_FALSE);
                b.state = b.charging ? "charging" : (b.supported ? "discharging" : "unknown");
                env->DeleteLocalRef(bCls);
                env->DeleteLocalRef(bm);
            }
            env->DeleteLocalRef(actCls);
        });
        return b;
    };
    h.openUrl = [withJni](const std::string &url) -> bool {
        bool ok = false;
        withJni([&url, &ok](JNIEnv *env, jobject act) {
            jclass uriCls = env->FindClass("android/net/Uri");
            jclass intCls = env->FindClass("android/content/Intent");
            jclass actCls = env->GetObjectClass(act);
            if (uriCls && intCls) {
                jmethodID parseFn = env->GetStaticMethodID(uriCls, "parse", "(Ljava/lang/String;)Landroid/net/Uri;");
                jstring jsUrl = env->NewStringUTF(url.c_str());
                jobject uri = env->CallStaticObjectMethod(uriCls, parseFn, jsUrl);
                jstring jsAct = env->NewStringUTF("android.intent.action.VIEW");
                jmethodID ctor = env->GetMethodID(intCls, "<init>", "(Ljava/lang/String;Landroid/net/Uri;)V");
                jobject intent = env->NewObject(intCls, ctor, jsAct, uri);
                jmethodID sa = env->GetMethodID(actCls, "startActivity", "(Landroid/content/Intent;)V");
                if (sa && intent) {
                    env->CallVoidMethod(act, sa, intent);
                    ok = !env->ExceptionCheck();
                }
                env->DeleteLocalRef(jsUrl);
                env->DeleteLocalRef(jsAct);
                if (uri) env->DeleteLocalRef(uri);
                if (intent) env->DeleteLocalRef(intent);
            }
            if (uriCls) env->DeleteLocalRef(uriCls);
            if (intCls) env->DeleteLocalRef(intCls);
            env->DeleteLocalRef(actCls);
        });
        return ok;
    };
    h.getSensorSnapshot = [st]() -> MemeNative::SensorSnapshot {
        std::lock_guard<std::mutex> lock(sSensorMu);
        if (!sSensorMgr) {
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
#endif
            sSensorMgr = ASensorManager_getInstance();
#if defined(__clang__)
#pragma clang diagnostic pop
#endif
            if (sSensorMgr) {
                ALooper *lp = ALooper_forThread();
                if (!lp) lp = ALooper_prepare(ALOOPER_PREPARE_ALLOW_NON_CALLBACKS);
                if (lp) {
                    sSensorQueue = ASensorManager_createEventQueue(sSensorMgr, lp, 2, nullptr, nullptr);
                    sAccel = ASensorManager_getDefaultSensor(sSensorMgr, ASENSOR_TYPE_ACCELEROMETER);
                    sGyro = ASensorManager_getDefaultSensor(sSensorMgr, ASENSOR_TYPE_GYROSCOPE);
                    if (sSensorQueue && sAccel) ASensorEventQueue_enableSensor(sSensorQueue, sAccel);
                    if (sSensorQueue && sGyro) ASensorEventQueue_enableSensor(sSensorQueue, sGyro);
                }
            }
        }
        if (sSensorQueue) {
            ASensorEvent ev{};
            while (ASensorEventQueue_getEvents(sSensorQueue, &ev, 1) > 0) {
                sLatestSensors.available = true;
                if (ev.type == ASENSOR_TYPE_ACCELEROMETER) {
                    sLatestSensors.accelX = ev.acceleration.x;
                    sLatestSensors.accelY = ev.acceleration.y;
                    sLatestSensors.accelZ = ev.acceleration.z;
                } else if (ev.type == ASENSOR_TYPE_GYROSCOPE) {
                    sLatestSensors.gyroX = ev.vector.x;
                    sLatestSensors.gyroY = ev.vector.y;
                    sLatestSensors.gyroZ = ev.vector.z;
                }
            }
        }
        (void)st;
        return sLatestSensors;
    };
    h.hideKeyboard = [withJni]() -> bool {
        bool ok = false;
        withJni([&ok](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID gss = env->GetMethodID(actCls, "getSystemService", "(Ljava/lang/String;)Ljava/lang/Object;");
            jstring svc = env->NewStringUTF("input_method");
            jobject imm = env->CallObjectMethod(act, gss, svc);
            jmethodID gw = env->GetMethodID(actCls, "getWindow", "()Landroid/view/Window;");
            jobject win = env->CallObjectMethod(act, gw);
            if (imm && win && !env->ExceptionCheck()) {
                jclass wCls = env->GetObjectClass(win);
                jmethodID gd = env->GetMethodID(wCls, "getDecorView", "()Landroid/view/View;");
                jobject dv = env->CallObjectMethod(win, gd);
                if (dv) {
                    jclass vCls = env->GetObjectClass(dv);
                    jmethodID gwt = env->GetMethodID(vCls, "getWindowToken", "()Landroid/os/IBinder;");
                    jobject tok = env->CallObjectMethod(dv, gwt);
                    if (tok) {
                        jclass immCls = env->GetObjectClass(imm);
                        jmethodID hk = env->GetMethodID(immCls, "hideSoftInputFromWindow", "(Landroid/os/IBinder;I)Z");
                        if (hk) ok = (env->CallBooleanMethod(imm, hk, tok, 0) != JNI_FALSE);
                        env->DeleteLocalRef(immCls);
                        env->DeleteLocalRef(tok);
                    }
                    env->DeleteLocalRef(vCls);
                    env->DeleteLocalRef(dv);
                }
                env->DeleteLocalRef(wCls);
            }
            env->DeleteLocalRef(svc);
            if (win) env->DeleteLocalRef(win);
            if (imm) env->DeleteLocalRef(imm);
            env->DeleteLocalRef(actCls);
        });
        return ok;
    };
    auto androidPermName = [](const std::string &rawCap, int sdkInt) -> std::string {
        std::string c = MemePermissions::normalizeCapability(rawCap);
        if (c == "notifications") return (sdkInt >= 33) ? "android.permission.POST_NOTIFICATIONS" : "";
        if (c == "camera") return "android.permission.CAMERA";
        if (c == "microphone") return "android.permission.RECORD_AUDIO";
        if (c == "photos" || c == "storage") return (sdkInt >= 33) ? "android.permission.READ_MEDIA_IMAGES" : "android.permission.READ_EXTERNAL_STORAGE";
        if (c == "location") return "android.permission.ACCESS_FINE_LOCATION";
        if (c == "locationAlways") return (sdkInt >= 29) ? "android.permission.ACCESS_BACKGROUND_LOCATION" : "android.permission.ACCESS_FINE_LOCATION";
        if (c == "contacts") return "android.permission.READ_CONTACTS";
        if (c == "calendar") return "android.permission.READ_CALENDAR";
        if (c == "bluetooth") return (sdkInt >= 31) ? "android.permission.BLUETOOTH_SCAN" : "android.permission.BLUETOOTH";
        if (c == "sensors") return (sdkInt >= 29) ? "android.permission.ACTIVITY_RECOGNITION" : "";
        if (c == "biometrics") return (sdkInt >= 28) ? "android.permission.USE_BIOMETRIC" : "";
        return "";
    };
    auto getSdkInt = [withJni]() -> int {
        int sdk = 30;
        withJni([&sdk](JNIEnv *env, jobject) {
            jclass vCls = env->FindClass("android/os/Build$VERSION");
            if (vCls) {
                jfieldID sf = env->GetStaticFieldID(vCls, "SDK_INT", "I");
                if (sf) sdk = static_cast<int>(env->GetStaticIntField(vCls, sf));
                env->DeleteLocalRef(vCls);
            }
        });
        return sdk;
    };
    h.checkPermission = [withJni, androidPermName, getSdkInt](const std::string &rawCap) -> MemePermissions::PermissionStatus {
        std::string cap = MemePermissions::normalizeCapability(rawCap);
        MemePermissions::PermissionStatus out;
        out.permission = cap;
        out.platform = "android";
        int sdk = getSdkInt();
        std::string perm = androidPermName(cap, sdk);
        if (perm.empty()) {
            out.state = MemePermissions::isSupportedOnPlatform(cap, "android") ? "granted" : "unavailable";
            out.finalizeFlags();
            return out;
        }
        withJni([&](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID csp = env->GetMethodID(actCls, "checkSelfPermission", "(Ljava/lang/String;)I");
            jmethodID rationale = env->GetMethodID(actCls, "shouldShowRequestPermissionRationale", "(Ljava/lang/String;)Z");
            jstring jp = env->NewStringUTF(perm.c_str());
            jint gr = csp ? env->CallIntMethod(act, csp, jp) : 0;
            if (gr == 0 /*PERMISSION_GRANTED*/) {
                out.state = "granted";
            } else {
                bool showRat = rationale ? (env->CallBooleanMethod(act, rationale, jp) != JNI_FALSE) : false;
                out.state = showRat ? "prompt-with-rationale" : "prompt";
            }
            env->DeleteLocalRef(jp);
            env->DeleteLocalRef(actCls);
        });
        out.finalizeFlags();
        return out;
    };
    h.requestPermissionAsync = [withJni, androidPermName, getSdkInt](const std::string &rawCap, MemeNative::AsyncCallback cb) {
        std::string cap = MemePermissions::normalizeCapability(rawCap);
        int rid = MemeNative::registerAsyncCallback(std::move(cb));
        int sdk = getSdkInt();
        std::string perm = androidPermName(cap, sdk);
        if (perm.empty() || sdk < 23) {
            MemeNative::AsyncResponse r;
            r.permissionState = "granted";
            r.ok = true; r.accepted = true; r.value = "granted";
            MemeNative::resolveAsyncCallback(rid, r);
            return;
        }
        bool requested = false;
        bool alreadyGranted = false;
        withJni([&](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID csp = env->GetMethodID(actCls, "checkSelfPermission", "(Ljava/lang/String;)I");
            jstring jp = env->NewStringUTF(perm.c_str());
            if (csp && env->CallIntMethod(act, csp, jp) == 0) {
                alreadyGranted = true;
            } else {
                jmethodID rp = env->GetMethodID(actCls, "requestPermissions", "([Ljava/lang/String;I)V");
                jclass strCls = env->FindClass("java/lang/String");
                if (rp && strCls) {
                    jobjectArray arr = env->NewObjectArray(1, strCls, jp);
                    env->CallVoidMethod(act, rp, arr, static_cast<jint>(rid));
                    requested = !env->ExceptionCheck();
                    env->DeleteLocalRef(arr);
                }
                if (strCls) env->DeleteLocalRef(strCls);
            }
            env->DeleteLocalRef(jp);
            env->DeleteLocalRef(actCls);
        });
        if (alreadyGranted) {
            MemeNative::AsyncResponse r;
            r.permissionState = "granted";
            r.ok = true; r.accepted = true; r.canAskAgain = false; r.value = "granted";
            MemeNative::resolveAsyncCallback(rid, r);
            return;
        }
        if (!requested) {
            MemeNative::AsyncResponse r;
            r.permissionState = "prompt";
            r.ok = false; r.accepted = false; r.error = "Unable to invoke Activity.requestPermissions";
            MemeNative::resolveAsyncCallback(rid, r);
        }
    };
    h.openAppSettings = [withJni](const std::string &) -> bool {
        bool ok = false;
        withJni([&ok](JNIEnv *env, jobject act) {
            jclass actCls = env->GetObjectClass(act);
            jmethodID gpn = env->GetMethodID(actCls, "getPackageName", "()Ljava/lang/String;");
            jstring pkg = gpn ? static_cast<jstring>(env->CallObjectMethod(act, gpn)) : nullptr;
            jclass uriCls = env->FindClass("android/net/Uri");
            jclass intCls = env->FindClass("android/content/Intent");
            if (pkg && uriCls && intCls) {
                jmethodID fp = env->GetStaticMethodID(uriCls, "fromParts", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)Landroid/net/Uri;");
                jstring jsScheme = env->NewStringUTF("package");
                jobject uri = fp ? env->CallStaticObjectMethod(uriCls, fp, jsScheme, pkg, nullptr) : nullptr;
                jstring jsAct = env->NewStringUTF("android.settings.APPLICATION_DETAILS_SETTINGS");
                jmethodID ctor = env->GetMethodID(intCls, "<init>", "(Ljava/lang/String;Landroid/net/Uri;)V");
                jobject intent = (uri && ctor) ? env->NewObject(intCls, ctor, jsAct, uri) : nullptr;
                jmethodID sa = env->GetMethodID(actCls, "startActivity", "(Landroid/content/Intent;)V");
                if (sa && intent) {
                    env->CallVoidMethod(act, sa, intent);
                    ok = !env->ExceptionCheck();
                }
                env->DeleteLocalRef(jsScheme);
                env->DeleteLocalRef(jsAct);
                if (uri) env->DeleteLocalRef(uri);
                if (intent) env->DeleteLocalRef(intent);
            }
            if (pkg) env->DeleteLocalRef(pkg);
            if (uriCls) env->DeleteLocalRef(uriCls);
            if (intCls) env->DeleteLocalRef(intCls);
            env->DeleteLocalRef(actCls);
        });
        return ok;
    };
}

} // namespace

extern "C" JNIEXPORT void JNICALL
Java_dev_memelang_host_MemeNativeActivity_nativeOnPermissionResult(
    JNIEnv *, jclass, jint reqId, jboolean granted, jboolean canAskAgain)
{
    MemeNative::AsyncResponse r;
    r.ok = (granted != JNI_FALSE);
    r.accepted = r.ok;
    r.canAskAgain = r.ok ? false : (canAskAgain != JNI_FALSE);
    r.permissionState = r.ok ? "granted" : (r.canAskAgain ? "prompt-with-rationale" : "denied");
    r.value = r.permissionState;
    MemeNative::resolveAsyncCallback(static_cast<int>(reqId), r);
}

namespace {

void *androidMainLoop(void *arg) {
    auto *st = static_cast<AndroidAppState *>(arg);
    ALooper *looper = ALooper_prepare(ALOOPER_PREPARE_ALLOW_NON_CALLBACKS);
    pthread_mutex_lock(&st->mtx);
    st->looper = looper;
    pthread_cond_broadcast(&st->cond);
    pthread_mutex_unlock(&st->mtx);

    bindAndroidNativeHooks(st);
    char arg0[] = "meme_android";
    char *argv[] = {arg0};
    meme_user_entrypoint(1, argv);
    MemeUI::UiSession *sess = meme_host_get_session();

    while (st->running) {
        pthread_mutex_lock(&st->mtx);
        bool stateChanged = false;
        if (st->pendingWindow != st->window) {
            if (st->window) termGles(st);
            st->window = st->pendingWindow;
            if (st->window) initGles(st);
            stateChanged = true;
        }
        if (st->pendingInputQueue != st->inputQueue) {
            if (st->inputQueue) AInputQueue_detachLooper(st->inputQueue);
            st->inputQueue = st->pendingInputQueue;
            if (st->inputQueue) AInputQueue_attachLooper(st->inputQueue, looper, 1, nullptr, nullptr);
            stateChanged = true;
        }
        if (stateChanged) pthread_cond_broadcast(&st->cond);
        pthread_mutex_unlock(&st->mtx);

        ALooper_pollOnce(st->window ? 8 : 16, nullptr, nullptr, nullptr);

        if (st->inputQueue) {
            AInputEvent *ev = nullptr;
            while (AInputQueue_getEvent(st->inputQueue, &ev) >= 0) {
                if (AInputQueue_preDispatchEvent(st->inputQueue, ev)) continue;
                processAndroidInput(st, ev, sess);
                AInputQueue_finishEvent(st->inputQueue, ev, 1);
            }
        }

        if (st->window && sess) {
            bool inertiaMoved = false;
            if (!st->touchActive && (std::abs(st->scrollVelX) > 0.25f || std::abs(st->scrollVelY) > 0.25f)) {
                if (sess->handleScroll(st->lastTouchX, st->lastTouchY, st->scrollVelX / 28.0f, st->scrollVelY / 28.0f)) {
                    st->scrollVelX *= 0.92f;
                    st->scrollVelY *= 0.92f;
                    inertiaMoved = true;
                } else {
                    st->scrollVelX = 0.0f;
                    st->scrollVelY = 0.0f;
                }
            }
            if (inertiaMoved || sess->tick(16.0) || sess->isImmediateMode || sess->needsRender) {
                meme_host_rerender();
            }
            drawGlesFrame(st, sess);
        }
    }
    // Detach AInputQueue before this thread exits and TLS destroys ALooper;
    // otherwise ViewRootImpl.dispatchDetachedFromWindow -> InputQueue.nativeDispose
    // calls detachLooper -> Looper::removeFd on a destroyed mutex (FORTIFY SIGABRT).
    pthread_mutex_lock(&st->mtx);
    if (st->inputQueue) {
        AInputQueue_detachLooper(st->inputQueue);
        st->inputQueue = nullptr;
    }
    if (st->window) {
        termGles(st);
        st->window = nullptr;
    }
    st->looper = nullptr;
    pthread_cond_broadcast(&st->cond);
    pthread_mutex_unlock(&st->mtx);
    return nullptr;
}

void onWinCreated(ANativeActivity *act, ANativeWindow *w) {
    auto *st = static_cast<AndroidAppState *>(act->instance);
    if (!st) return;
    pthread_mutex_lock(&st->mtx);
    st->pendingWindow = w;
    if (st->looper) ALooper_wake(st->looper);
    pthread_mutex_unlock(&st->mtx);
}
void onWinDestroyed(ANativeActivity *act, ANativeWindow *w) {
    auto *st = static_cast<AndroidAppState *>(act->instance);
    if (!st) return;
    pthread_mutex_lock(&st->mtx);
    if (st->pendingWindow == w) st->pendingWindow = nullptr;
    if (st->looper) ALooper_wake(st->looper);
    while (st->running && st->window == w) {
        pthread_cond_wait(&st->cond, &st->mtx);
    }
    pthread_mutex_unlock(&st->mtx);
}
void onQueueCreated(ANativeActivity *act, AInputQueue *q) {
    auto *st = static_cast<AndroidAppState *>(act->instance);
    if (!st) return;
    pthread_mutex_lock(&st->mtx);
    st->pendingInputQueue = q;
    if (st->looper) ALooper_wake(st->looper);
    pthread_mutex_unlock(&st->mtx);
}
void onQueueDestroyed(ANativeActivity *act, AInputQueue *q) {
    auto *st = static_cast<AndroidAppState *>(act->instance);
    if (!st) return;
    pthread_mutex_lock(&st->mtx);
    if (st->pendingInputQueue == q) st->pendingInputQueue = nullptr;
    if (st->looper) ALooper_wake(st->looper);
    while (st->running && st->inputQueue == q) {
        pthread_cond_wait(&st->cond, &st->mtx);
    }
    pthread_mutex_unlock(&st->mtx);
}
void onActDestroy(ANativeActivity *act) {
    auto *st = static_cast<AndroidAppState *>(act->instance);
    if (!st) return;
    pthread_mutex_lock(&st->mtx);
    st->running = false;
    if (st->looper) ALooper_wake(st->looper);
    pthread_mutex_unlock(&st->mtx);
    pthread_join(st->thread, nullptr);
    pthread_cond_destroy(&st->cond);
    pthread_mutex_destroy(&st->mtx);
    delete st;
}

} // namespace

extern "C" __attribute__((visibility("default")))
void ANativeActivity_onCreate(ANativeActivity *activity, void *savedState, size_t savedStateSize) {
    (void)savedState; (void)savedStateSize;
    auto *st = new AndroidAppState();
    st->activity = activity;
    AConfiguration *cfg = AConfiguration_new();
    AConfiguration_fromAssetManager(cfg, activity->assetManager);
    int32_t dpi = AConfiguration_getDensity(cfg);
    AConfiguration_delete(cfg);
    st->densityScale = (dpi > 0 && dpi != ACONFIGURATION_DENSITY_NONE) ? std::max(1.0f, static_cast<float>(dpi) / 160.0f) : 2.5f;

    activity->instance = st;
    activity->callbacks->onNativeWindowCreated = onWinCreated;
    activity->callbacks->onNativeWindowDestroyed = onWinDestroyed;
    activity->callbacks->onInputQueueCreated = onQueueCreated;
    activity->callbacks->onInputQueueDestroyed = onQueueDestroyed;
    activity->callbacks->onDestroy = onActDestroy;

    st->running = true;
    pthread_create(&st->thread, nullptr, androidMainLoop, st);
}

#endif // __ANDROID__
