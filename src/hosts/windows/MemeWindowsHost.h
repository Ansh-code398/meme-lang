#pragma once

#if defined(_WIN32)

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>
#include <windowsx.h>
#ifdef RELATIVE
#undef RELATIVE
#endif
#ifdef ABSOLUTE
#undef ABSOLUTE
#endif
#ifdef DrawText
#undef DrawText
#endif
#define byte _win_rpc_byte
#include <d2d1.h>
#include <dwrite.h>
#include <d3d11.h>
#include <dxgi.h>
#include <d3dcompiler.h>
#include <commdlg.h>
#include <mmsystem.h>
#undef byte
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

#include "../../ui/MemeUiTypes.h"
#include "../../ui/MemeUiTessellator.h"
#include "../../ui/MemeUiRuntime.h"
#include "../../platform/MemeNativeApis.h"

namespace MemeUI {

namespace WinHostDetail {

inline std::wstring utf8ToWide(const std::string &str) {
    if (str.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, str.c_str(), static_cast<int>(str.size()), nullptr, 0);
    if (n <= 0) return L"";
    std::wstring w(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, str.c_str(), static_cast<int>(str.size()), &w[0], n);
    return w;
}

inline std::string wideToUtf8(const std::wstring &w) {
    if (w.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return "";
    std::string s(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), &s[0], n, nullptr, nullptr);
    return s;
}

inline D2D1_COLOR_F d2dColor(const std::string &hexStr, float alpha) {
    ColorRgba c = hexToRgba(hexStr, alpha);
    return D2D1_COLOR_F{c.r, c.g, c.b, c.a};
}

struct WinMat4 { float m[16]; };

inline WinMat4 mulWinMat4(const WinMat4 &a, const WinMat4 &b) {
    WinMat4 r{};
    for (int col = 0; col < 4; ++col)
        for (int row = 0; row < 4; ++row)
            r.m[col * 4 + row] = a.m[0 * 4 + row] * b.m[col * 4 + 0] + a.m[1 * 4 + row] * b.m[col * 4 + 1] +
                                 a.m[2 * 4 + row] * b.m[col * 4 + 2] + a.m[3 * 4 + row] * b.m[col * 4 + 3];
    return r;
}
inline WinMat4 buildWinPersp(float fovDeg, float aspect, float nz, float fz) {
    float f = 1.0f / std::tan(std::clamp(fovDeg, 10.0f, 170.0f) * (3.1415926535f / 360.0f));
    nz = std::max(0.01f, nz); fz = std::max(nz + 0.1f, fz);
    WinMat4 p{}; p.m[0] = f / std::max(0.01f, aspect); p.m[5] = f;
    p.m[10] = -fz / (fz - nz); p.m[11] = -1.0f; p.m[14] = -(fz * nz) / (fz - nz);
    return p;
}
inline WinMat4 buildWinView(float cx, float cy, float cz, float yaw, float pitch) {
    float cp = std::cos(pitch), sp = std::sin(pitch), cyaw = std::cos(yaw), syaw = std::sin(yaw);
    float fx = syaw * cp, fy = sp, fz = -cyaw * cp;
    float rx = cyaw, ry = 0.0f, rz = syaw;
    float ux = ry * fz - rz * fy, uy = rz * fx - rx * fz, uz = rx * fy - ry * fx;
    WinMat4 v{};
    v.m[0] = rx; v.m[4] = ry; v.m[8] = rz; v.m[12] = -(rx * cx + ry * cy + rz * cz);
    v.m[1] = ux; v.m[5] = uy; v.m[9] = uz; v.m[13] = -(ux * cx + uy * cy + uz * cz);
    v.m[2] = -fx; v.m[6] = -fy; v.m[10] = -fz; v.m[14] = (fx * cx + fy * cy + fz * cz);
    v.m[15] = 1.0f;
    return v;
}
inline WinMat4 buildWinModel(float mx, float my, float mz, float rotY, float scale, float rotX = 0.0f, float rotZ = 0.0f) {
    float cx = std::cos(rotX), sx = std::sin(rotX);
    float cy = std::cos(rotY), sy = std::sin(rotY);
    float cz = std::cos(rotZ), sz = std::sin(rotZ);
    WinMat4 m{};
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

struct WinAudioVoice {
    std::vector<int16_t> samples;
    int sampleRate = 22050;
    double pos = 0.0, step = 1.0, volume = 1.0;
};

struct WinAudioMixer {
    static constexpr int kOutRate = 44100;
    static constexpr int kBufFrames = 1024;
    HWAVEOUT hWaveOut = nullptr;
    WAVEHDR hdrs[3]{};
    int16_t bufs[3][kBufFrames]{};
    std::mutex mu;
    std::vector<WinAudioVoice> voices;
    bool started = false;
    bool closing = false;

    static WinAudioMixer &shared() {
        static WinAudioMixer inst;
        return inst;
    }

    void fillBuffer(int idx) {
        if (!hWaveOut || closing) return;
        std::vector<int32_t> acc(kBufFrames, 0);
        {
            std::lock_guard<std::mutex> lk(mu);
            for (size_t vi = 0; vi < voices.size();) {
                auto &v = voices[vi];
                if (v.samples.empty() || v.pos >= static_cast<double>(v.samples.size())) {
                    voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                    continue;
                }
                for (int i = 0; i < kBufFrames && v.pos < static_cast<double>(v.samples.size()); ++i) {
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
        for (int i = 0; i < kBufFrames; ++i) {
            bufs[idx][i] = static_cast<int16_t>(std::clamp(acc[static_cast<size_t>(i)], -32767, 32767));
        }
        waveOutWrite(hWaveOut, &hdrs[idx], sizeof(WAVEHDR));
    }

    static void CALLBACK waveProc(HWAVEOUT, UINT msg, DWORD_PTR instPtr, DWORD_PTR dwParam1, DWORD_PTR) {
        if (msg != WOM_DONE) return;
        auto *self = reinterpret_cast<WinAudioMixer *>(instPtr);
        auto *hdr = reinterpret_cast<WAVEHDR *>(dwParam1);
        if (!self || !hdr || self->closing) return;
        int idx = static_cast<int>(hdr->dwUser);
        self->fillBuffer(idx);
    }

    void ensureStarted() {
        std::lock_guard<std::mutex> lk(mu);
        if (started) return;
        WAVEFORMATEX wfx{};
        wfx.wFormatTag = WAVE_FORMAT_PCM;
        wfx.nChannels = 1;
        wfx.nSamplesPerSec = kOutRate;
        wfx.wBitsPerSample = 16;
        wfx.nBlockAlign = sizeof(int16_t);
        wfx.nAvgBytesPerSec = kOutRate * sizeof(int16_t);
        timeBeginPeriod(1);
        if (waveOutOpen(&hWaveOut, WAVE_MAPPER, &wfx, reinterpret_cast<DWORD_PTR>(waveProc), reinterpret_cast<DWORD_PTR>(this), CALLBACK_FUNCTION) != MMSYSERR_NOERROR) {
            hWaveOut = nullptr;
            return;
        }
        started = true;
        for (int i = 0; i < 3; ++i) {
            hdrs[i].lpData = reinterpret_cast<LPSTR>(bufs[i]);
            hdrs[i].dwBufferLength = kBufFrames * sizeof(int16_t);
            hdrs[i].dwUser = static_cast<DWORD_PTR>(i);
            waveOutPrepareHeader(hWaveOut, &hdrs[i], sizeof(WAVEHDR));
            waveOutWrite(hWaveOut, &hdrs[i], sizeof(WAVEHDR));
        }
    }

    bool enqueueVoice(int soundId, double volume, double pitch) {
        MemeNative::RuntimeState::PcmBuffer copy;
        {
            std::lock_guard<std::mutex> slk(MemeNative::state().mu);
            auto it = MemeNative::state().pcmBuffers.find(soundId);
            if (it == MemeNative::state().pcmBuffers.end()) return false;
            copy = it->second;
        }
        ensureStarted();
        if (!started) return false;
        WinAudioVoice v;
        v.samples = std::move(copy.samples);
        v.sampleRate = copy.sampleRate;
        v.step = std::clamp(pitch, 0.1, 4.0) * (static_cast<double>(std::max(1000, copy.sampleRate)) / kOutRate);
        v.volume = std::clamp(volume, 0.0, 1.0);
        std::lock_guard<std::mutex> lk(mu);
        if (voices.size() < 24) voices.push_back(std::move(v));
        return true;
    }

    void stop() {
        closing = true;
        if (hWaveOut) {
            waveOutReset(hWaveOut);
            for (int i = 0; i < 3; ++i) waveOutUnprepareHeader(hWaveOut, &hdrs[i], sizeof(WAVEHDR));
            waveOutClose(hWaveOut);
            hWaveOut = nullptr;
        }
        timeEndPeriod(1);
    }
};

struct Win3dTex { uint64_t version = 0; bool nearest = true; ID3D11Texture2D *tex = nullptr; ID3D11ShaderResourceView *srv = nullptr; };
struct Win3dMesh { uint64_t version = 0; ID3D11Buffer *vb = nullptr; ID3D11Buffer *ib = nullptr; UINT indexCount = 0; };

struct WinD3D11State {
    HMODULE d3d11Mod = nullptr, d3dcMod = nullptr, dxgiMod = nullptr;
    ID3D11Device *dev = nullptr;
    ID3D11DeviceContext *ctx = nullptr;
    IDXGISwapChain *swapChain = nullptr;
    ID3D11RenderTargetView *rtv = nullptr;
    ID3D11Texture2D *depthTex = nullptr;
    ID3D11DepthStencilView *dsv = nullptr;
    ID3D11VertexShader *vs = nullptr;
    ID3D11PixelShader *ps = nullptr;
    ID3D11InputLayout *layout = nullptr;
    ID3D11Buffer *cbuf = nullptr;
    ID3D11SamplerState *sampNearest = nullptr;
    ID3D11SamplerState *sampLinear = nullptr;
    ID3D11DepthStencilState *dsOn = nullptr;
    ID3D11DepthStencilState *dsOff = nullptr;
    ID3D11BlendState *blendOn = nullptr;
    ID3D11BlendState *blendOff = nullptr;
    ID3D11RasterizerState *rsNoCull = nullptr;
    ID3D11ShaderResourceView *whiteSrv = nullptr;
    std::unordered_map<int, Win3dTex> texCache;
    std::unordered_map<int, Win3dMesh> meshCache;
    UINT width = 0, height = 0;
    bool ready = false;

    void resizeTargets(UINT w, UINT h) {
        if (!dev || !swapChain) return;
        width = std::max<UINT>(1, w);
        height = std::max<UINT>(1, h);
        if (rtv) { rtv->Release(); rtv = nullptr; }
        if (dsv) { dsv->Release(); dsv = nullptr; }
        if (depthTex) { depthTex->Release(); depthTex = nullptr; }
        swapChain->ResizeBuffers(0, width, height, DXGI_FORMAT_UNKNOWN, 0);
        ID3D11Texture2D *bb = nullptr;
        if (SUCCEEDED(swapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void **>(&bb))) && bb) {
            dev->CreateRenderTargetView(bb, nullptr, &rtv);
            bb->Release();
        }
        D3D11_TEXTURE2D_DESC dd{};
        dd.Width = width; dd.Height = height; dd.MipLevels = 1; dd.ArraySize = 1;
        dd.Format = DXGI_FORMAT_D24_UNORM_S8_UINT;
        dd.SampleDesc.Count = 1;
        dd.Usage = D3D11_USAGE_DEFAULT;
        dd.BindFlags = D3D11_BIND_DEPTH_STENCIL;
        if (SUCCEEDED(dev->CreateTexture2D(&dd, nullptr, &depthTex)) && depthTex) {
            dev->CreateDepthStencilView(depthTex, nullptr, &dsv);
        }
    }

    bool init(HWND hwnd, UINT w, UINT h) {
        d3d11Mod = LoadLibraryA("d3d11.dll");
        d3dcMod = LoadLibraryA("d3dcompiler_47.dll");
        dxgiMod = LoadLibraryA("dxgi.dll");
        if (!d3d11Mod || !d3dcMod) return false;
        using CreateDevSwapFn = HRESULT(WINAPI *)(IDXGIAdapter *, D3D_DRIVER_TYPE, HMODULE, UINT, const D3D_FEATURE_LEVEL *, UINT, UINT, const DXGI_SWAP_CHAIN_DESC *, IDXGISwapChain **, ID3D11Device **, D3D_FEATURE_LEVEL *, ID3D11DeviceContext **);
        using D3DCompileFn = HRESULT(WINAPI *)(LPCVOID, SIZE_T, LPCSTR, const D3D_SHADER_MACRO *, ID3DInclude *, LPCSTR, LPCSTR, UINT, UINT, ID3DBlob **, ID3DBlob **);
        (void)GetProcAddress(d3d11Mod, "D3D11CreateDevice");
        auto pCreate = reinterpret_cast<CreateDevSwapFn>(GetProcAddress(d3d11Mod, "D3D11CreateDeviceAndSwapChain"));
        auto pCompile = reinterpret_cast<D3DCompileFn>(GetProcAddress(d3dcMod, "D3DCompile"));
        if (!pCreate || !pCompile) return false;

        DXGI_SWAP_CHAIN_DESC scd{};
        scd.BufferCount = 1;
        scd.BufferDesc.Width = std::max<UINT>(1, w);
        scd.BufferDesc.Height = std::max<UINT>(1, h);
        scd.BufferDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        scd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        scd.OutputWindow = hwnd;
        scd.SampleDesc.Count = 1;
        scd.Windowed = TRUE;
        D3D_FEATURE_LEVEL fl = D3D_FEATURE_LEVEL_11_0;
        if (FAILED(pCreate(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT, &fl, 1, D3D11_SDK_VERSION, &scd, &swapChain, &dev, nullptr, &ctx))) {
            if (FAILED(pCreate(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT, &fl, 1, D3D11_SDK_VERSION, &scd, &swapChain, &dev, nullptr, &ctx))) {
                return false;
            }
        }
        static const char *kHlsl =
            "cbuffer CB : register(b0) { float4x4 mvp; float4x4 model; float3 camPos; float fogStart; float3 fogColor; float fogEnd; float alphaCutout; float3 pad; };\n"
            "struct VIn { float3 pos : POSITION; float2 uv : TEXCOORD0; float4 col : COLOR0; };\n"
            "struct PIn { float4 pos : SV_POSITION; float2 uv : TEXCOORD0; float4 col : COLOR0; float dist : TEXCOORD1; };\n"
            "PIn VSMain(VIn i) { PIn o; o.pos = mul(mvp, float4(i.pos, 1.0)); float4 wp = mul(model, float4(i.pos, 1.0)); o.uv = i.uv; o.col = i.col; o.dist = length(wp.xyz - camPos); return o; }\n"
            "Texture2D tex0 : register(t0); SamplerState samp0 : register(s0);\n"
            "float4 PSMain(PIn i) : SV_Target { float4 t = tex0.Sample(samp0, i.uv); float a = t.a * i.col.a; if (alphaCutout > 0.5 && a < 0.5) discard; float3 c = lerp(t.rgb * i.col.rgb, fogColor, saturate((i.dist - fogStart) / max(0.001, fogEnd - fogStart))); return float4(c, a); }\n";
        ID3DBlob *vsb = nullptr, *psb = nullptr;
        if (FAILED(pCompile(kHlsl, strlen(kHlsl), nullptr, nullptr, nullptr, "VSMain", "vs_4_0", 0, 0, &vsb, nullptr)) || !vsb) return false;
        if (FAILED(pCompile(kHlsl, strlen(kHlsl), nullptr, nullptr, nullptr, "PSMain", "ps_4_0", 0, 0, &psb, nullptr)) || !psb) { vsb->Release(); return false; }
        dev->CreateVertexShader(vsb->GetBufferPointer(), vsb->GetBufferSize(), nullptr, &vs);
        dev->CreatePixelShader(psb->GetBufferPointer(), psb->GetBufferSize(), nullptr, &ps);
        D3D11_INPUT_ELEMENT_DESC ied[3] = {
            {"POSITION", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
            {"TEXCOORD", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 12, D3D11_INPUT_PER_VERTEX_DATA, 0},
            {"COLOR", 0, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 20, D3D11_INPUT_PER_VERTEX_DATA, 0},
        };
        dev->CreateInputLayout(ied, 3, vsb->GetBufferPointer(), vsb->GetBufferSize(), &layout);
        vsb->Release(); psb->Release();

        D3D11_BUFFER_DESC cbd{}; cbd.ByteWidth = 176; cbd.Usage = D3D11_USAGE_DEFAULT; cbd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        dev->CreateBuffer(&cbd, nullptr, &cbuf);

        D3D11_SAMPLER_DESC sd{}; sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_WRAP; sd.MaxLOD = D3D11_FLOAT32_MAX;
        sd.Filter = D3D11_FILTER_MIN_MAG_MIP_POINT; dev->CreateSamplerState(&sd, &sampNearest);
        sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR; dev->CreateSamplerState(&sd, &sampLinear);

        D3D11_DEPTH_STENCIL_DESC dsd{}; dsd.DepthEnable = TRUE; dsd.DepthFunc = D3D11_COMPARISON_LESS;
        dsd.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ALL; dev->CreateDepthStencilState(&dsd, &dsOn);
        dsd.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ZERO; dev->CreateDepthStencilState(&dsd, &dsOff);

        D3D11_BLEND_DESC bld{}; bld.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
        dev->CreateBlendState(&bld, &blendOff);
        bld.RenderTarget[0].BlendEnable = TRUE;
        bld.RenderTarget[0].SrcBlend = D3D11_BLEND_SRC_ALPHA; bld.RenderTarget[0].DestBlend = D3D11_BLEND_INV_SRC_ALPHA; bld.RenderTarget[0].BlendOp = D3D11_BLEND_OP_ADD;
        bld.RenderTarget[0].SrcBlendAlpha = D3D11_BLEND_ONE; bld.RenderTarget[0].DestBlendAlpha = D3D11_BLEND_INV_SRC_ALPHA; bld.RenderTarget[0].BlendOpAlpha = D3D11_BLEND_OP_ADD;
        dev->CreateBlendState(&bld, &blendOn);

        D3D11_RASTERIZER_DESC rsd{}; rsd.FillMode = D3D11_FILL_SOLID; rsd.CullMode = D3D11_CULL_NONE; rsd.DepthClipEnable = TRUE;
        dev->CreateRasterizerState(&rsd, &rsNoCull);

        D3D11_TEXTURE2D_DESC wtd{}; wtd.Width = wtd.Height = 1; wtd.MipLevels = 1; wtd.ArraySize = 1; wtd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        wtd.SampleDesc.Count = 1; wtd.Usage = D3D11_USAGE_IMMUTABLE; wtd.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        uint8_t wp[4] = {255, 255, 255, 255}; D3D11_SUBRESOURCE_DATA wsrd{wp, 4, 0};
        ID3D11Texture2D *wt = nullptr;
        if (SUCCEEDED(dev->CreateTexture2D(&wtd, &wsrd, &wt)) && wt) { dev->CreateShaderResourceView(wt, nullptr, &whiteSrv); wt->Release(); }
        resizeTargets(w, h);
        ready = (rtv != nullptr && dsv != nullptr);
        return ready;
    }

    void render3d(const UiSession &session) {
        if (!ready || !rtv || !dsv || session.gfxPasses.empty()) return;
        for (const auto &kv : session.gfxTextures) {
            auto &e = texCache[kv.first];
            if (e.version != kv.second.version || !e.srv) {
                if (e.srv) { e.srv->Release(); e.srv = nullptr; }
                if (e.tex) { e.tex->Release(); e.tex = nullptr; }
                D3D11_TEXTURE2D_DESC td{}; td.Width = kv.second.width; td.Height = kv.second.height; td.MipLevels = 1; td.ArraySize = 1;
                td.Format = DXGI_FORMAT_R8G8B8A8_UNORM; td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_IMMUTABLE; td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
                D3D11_SUBRESOURCE_DATA srd{kv.second.rgba.data(), static_cast<UINT>(kv.second.width * 4), 0};
                if (SUCCEEDED(dev->CreateTexture2D(&td, &srd, &e.tex)) && e.tex) {
                    dev->CreateShaderResourceView(e.tex, nullptr, &e.srv);
                }
                e.version = kv.second.version; e.nearest = kv.second.nearestFilter;
            }
        }
        for (const auto &kv : session.gfxMeshes) {
            auto &e = meshCache[kv.first];
            if (e.version != kv.second.version) {
                if (e.vb) { e.vb->Release(); e.vb = nullptr; }
                if (e.ib) { e.ib->Release(); e.ib = nullptr; }
                e.indexCount = 0;
                if (!kv.second.vertexBytes.empty() && !kv.second.indexBytes.empty()) {
                    D3D11_BUFFER_DESC vbd{}; vbd.ByteWidth = static_cast<UINT>(kv.second.vertexBytes.size()); vbd.Usage = D3D11_USAGE_IMMUTABLE; vbd.BindFlags = D3D11_BIND_VERTEX_BUFFER;
                    D3D11_SUBRESOURCE_DATA vsd{kv.second.vertexBytes.data(), 0, 0};
                    dev->CreateBuffer(&vbd, &vsd, &e.vb);
                    D3D11_BUFFER_DESC ibd{}; ibd.ByteWidth = static_cast<UINT>(kv.second.indexBytes.size()); ibd.Usage = D3D11_USAGE_IMMUTABLE; ibd.BindFlags = D3D11_BIND_INDEX_BUFFER;
                    D3D11_SUBRESOURCE_DATA isd{kv.second.indexBytes.data(), 0, 0};
                    dev->CreateBuffer(&ibd, &isd, &e.ib);
                    e.indexCount = static_cast<UINT>(kv.second.indexBytes.size() / sizeof(uint32_t));
                }
                e.version = kv.second.version;
            }
        }
        const auto &fp = session.gfxPasses.front();
        float clr[4] = {fp.skyR, fp.skyG, fp.skyB, 1.0f};
        ctx->OMSetRenderTargets(1, &rtv, dsv);
        D3D11_VIEWPORT vp{0, 0, static_cast<float>(width), static_cast<float>(height), 0.0f, 1.0f};
        ctx->RSSetViewports(1, &vp);
        ctx->RSSetState(rsNoCull);
        ctx->ClearRenderTargetView(rtv, clr);
        ctx->ClearDepthStencilView(dsv, D3D11_CLEAR_DEPTH, 1.0f, 0);
        ctx->IASetInputLayout(layout);
        ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->VSSetShader(vs, nullptr, 0);
        ctx->PSSetShader(ps, nullptr, 0);
        ctx->VSSetConstantBuffers(0, 1, &cbuf);
        ctx->PSSetConstantBuffers(0, 1, &cbuf);

        float aspect = static_cast<float>(width) / std::max(1.0f, static_cast<float>(height));
        for (const auto &p : session.gfxPasses) {
            WinMat4 vpMat = mulWinMat4(buildWinPersp(p.fovDeg, aspect, p.nearZ, p.farZ), buildWinView(p.camX, p.camY, p.camZ, p.yaw, p.pitch));
            for (int mode = 0; mode <= 2; ++mode) {
                ctx->OMSetDepthStencilState(mode == 2 ? dsOff : dsOn, 0);
                float bf[4] = {0, 0, 0, 0};
                ctx->OMSetBlendState(mode == 2 ? blendOn : blendOff, bf, 0xFFFFFFFF);
                for (const auto &dc : p.drawCmds) {
                    if (dc.passMode != mode) continue;
                    auto mit = meshCache.find(dc.meshId);
                    if (mit == meshCache.end() || !mit->second.vb || !mit->second.ib || mit->second.indexCount == 0) continue;
                    WinMat4 model = buildWinModel(dc.modelX, dc.modelY, dc.modelZ, dc.rotY, dc.scale, dc.rotX, dc.rotZ);
                    WinMat4 mvp = mulWinMat4(vpMat, model);
                    struct { float mvp[16]; float model[16]; float cam[3]; float fogS; float fogC[3]; float fogE; float cut; float pad[3]; } cb{};
                    std::memcpy(cb.mvp, mvp.m, sizeof(cb.mvp));
                    std::memcpy(cb.model, model.m, sizeof(cb.model));
                    cb.cam[0] = p.camX; cb.cam[1] = p.camY; cb.cam[2] = p.camZ;
                    cb.fogS = p.fogStart; cb.fogC[0] = p.skyR; cb.fogC[1] = p.skyG; cb.fogC[2] = p.skyB; cb.fogE = p.fogEnd;
                    cb.cut = (mode == 1) ? 1.0f : 0.0f;
                    ctx->UpdateSubresource(cbuf, 0, nullptr, &cb, 0, 0);
                    ID3D11ShaderResourceView *srv = whiteSrv;
                    ID3D11SamplerState *samp = sampNearest;
                    auto tit = texCache.find(dc.texId);
                    if (tit != texCache.end() && tit->second.srv) { srv = tit->second.srv; samp = tit->second.nearest ? sampNearest : sampLinear; }
                    ctx->PSSetShaderResources(0, 1, &srv);
                    ctx->PSSetSamplers(0, 1, &samp);
                    UINT stride = sizeof(Gfx3dVertex), offset = 0;
                    ctx->IASetVertexBuffers(0, 1, &mit->second.vb, &stride, &offset);
                    ctx->IASetIndexBuffer(mit->second.ib, DXGI_FORMAT_R32_UINT, 0);
                    ctx->DrawIndexed(mit->second.indexCount, 0, 0);
                }
            }
        }
        ID3D11RenderTargetView *nullRtv = nullptr;
        ctx->OMSetRenderTargets(1, &nullRtv, nullptr);
    }
};

struct WinHostContext {
    UiSession *session = nullptr;
    std::function<void()> onNeedRender = nullptr;
    ID2D1Factory *d2dFactory = nullptr;
    IDWriteFactory *dwFactory = nullptr;
    ID2D1HwndRenderTarget *rt = nullptr;
    ID2D1RenderTarget *dxgiRt = nullptr;
    WinD3D11State d3d;
    float dpiScale = 1.0f;
    bool open = true;
    int lastMouseX = 0, lastMouseY = 0;
    bool hasLastMouse = false;
    bool ignoreWarp = false;
    bool cursorHidden = false;
    bool isFullscreen = false;
    DWORD savedStyle = WS_OVERLAPPEDWINDOW | WS_VISIBLE;
    RECT savedRect{};
    ULONGLONG lastMainLoopMs = 0;
};

inline void recreateRenderTarget(WinHostContext *ctx, HWND hwnd) {
    if (!ctx || !ctx->d2dFactory) return;
    if (ctx->rt) { ctx->rt->Release(); ctx->rt = nullptr; }
    if (ctx->dxgiRt) { ctx->dxgiRt->Release(); ctx->dxgiRt = nullptr; }
    RECT rc{};
    GetClientRect(hwnd, &rc);
    UINT w = static_cast<UINT>(std::max<LONG>(1, rc.right - rc.left));
    UINT h = static_cast<UINT>(std::max<LONG>(1, rc.bottom - rc.top));
    if (ctx->d3d.ready) {
        ctx->d3d.resizeTargets(w, h);
        IDXGISurface *surf = nullptr;
        if (SUCCEEDED(ctx->d3d.swapChain->GetBuffer(0, __uuidof(IDXGISurface), reinterpret_cast<void **>(&surf))) && surf) {
            D2D1_RENDER_TARGET_PROPERTIES props{};
            props.type = D2D1_RENDER_TARGET_TYPE_DEFAULT;
            props.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM;
            props.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
            props.dpiX = 96.0f * ctx->dpiScale;
            props.dpiY = 96.0f * ctx->dpiScale;
            ctx->d2dFactory->CreateDxgiSurfaceRenderTarget(surf, &props, &ctx->dxgiRt);
            surf->Release();
            if (ctx->dxgiRt) return;
        }
    }
    D2D1_SIZE_U sz = D2D1_SIZE_U{w, h};
    D2D1_RENDER_TARGET_PROPERTIES rtProps{};
    rtProps.type = D2D1_RENDER_TARGET_TYPE_DEFAULT;
    rtProps.pixelFormat.format = DXGI_FORMAT_UNKNOWN;
    rtProps.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
    rtProps.dpiX = 96.0f * ctx->dpiScale;
    rtProps.dpiY = 96.0f * ctx->dpiScale;
    D2D1_HWND_RENDER_TARGET_PROPERTIES hwndProps{};
    hwndProps.hwnd = hwnd;
    hwndProps.pixelSize = sz;
    hwndProps.presentOptions = D2D1_PRESENT_OPTIONS_NONE;
    ctx->d2dFactory->CreateHwndRenderTarget(&rtProps, &hwndProps, &ctx->rt);
}

inline void paintDirect2D(WinHostContext *ctx, HWND hwnd) {
    if (!ctx || !ctx->session) return;
    if (!ctx->dxgiRt && !ctx->rt) recreateRenderTarget(ctx, hwnd);
    ID2D1RenderTarget *target = ctx->dxgiRt ? ctx->dxgiRt : static_cast<ID2D1RenderTarget *>(ctx->rt);
    if (!target) return;

    RECT rc{};
    GetClientRect(hwnd, &rc);
    float vw = std::max(1.0f, static_cast<float>(rc.right - rc.left) / ctx->dpiScale);
    float vh = std::max(1.0f, static_cast<float>(rc.bottom - rc.top) / ctx->dpiScale);
    if (ctx->session->needsRender || ctx->session->lastCmds.empty() || ctx->session->isImmediateMode) {
        if (ctx->onNeedRender) ctx->onNeedRender();
        else ctx->session->renderFrame(vw, vh);
    }

    bool had3d = ctx->d3d.ready && !ctx->session->gfxPasses.empty();
    if (had3d) {
        ctx->d3d.render3d(*ctx->session);
    }

    target->BeginDraw();
    if (!had3d) {
        target->Clear(D2D1_COLOR_F{0.008f, 0.024f, 0.09f, 1.0f});
    }

    ID2D1SolidColorBrush *brush = nullptr;
    target->CreateSolidColorBrush(D2D1_COLOR_F{1, 1, 1, 1}, &brush);

    int clipDepth = 0;
    for (const auto &c : ctx->session->lastCmds) {
        if (!brush) break;
        if (c.type == "PUSH_CLIP") {
            target->PushAxisAlignedClip(D2D1_RECT_F{c.x, c.y, c.x + c.width, c.y + c.height}, D2D1_ANTIALIAS_MODE_PER_PRIMITIVE);
            clipDepth++;
        } else if (c.type == "POP_CLIP") {
            if (clipDepth > 0) {
                target->PopAxisAlignedClip();
                clipDepth--;
            }
        } else if (c.type == "FILL_ROUND_RECT" || c.type == "SHADOW_ROUND_RECT" || c.type == "DRAW_SELECTION_RECT" || c.type == "DRAW_CARET") {
            float a = (c.type == "SHADOW_ROUND_RECT") ? c.alpha * 0.2f : c.alpha;
            brush->SetColor(d2dColor(c.color, a));
            D2D1_ROUNDED_RECT rr{D2D1_RECT_F{c.x, c.y, c.x + std::max(0.0f, c.width), c.y + std::max(0.0f, c.height)}, c.radius, c.radius};
            target->FillRoundedRectangle(&rr, brush);
        } else if (c.type == "FILL_GRADIENT_RECT") {
            D2D1_GRADIENT_STOP stops[2] = {
                {0.0f, d2dColor(c.color, c.alpha)},
                {1.0f, d2dColor(c.color2.empty() ? c.color : c.color2, c.alpha2)}
            };
            ID2D1GradientStopCollection *gsc = nullptr;
            if (SUCCEEDED(target->CreateGradientStopCollection(stops, 2, D2D1_GAMMA_2_2, D2D1_EXTEND_MODE_CLAMP, &gsc)) && gsc) {
                ID2D1LinearGradientBrush *lgb = nullptr;
                D2D1_LINEAR_GRADIENT_BRUSH_PROPERTIES lgp{D2D1_POINT_2F{c.x, c.y}, D2D1_POINT_2F{c.x + c.width, c.y + c.height}};
                D2D1_BRUSH_PROPERTIES bp{};
                bp.opacity = 1.0f;
                bp.transform._11 = 1.0f; bp.transform._22 = 1.0f;
                if (SUCCEEDED(target->CreateLinearGradientBrush(&lgp, &bp, gsc, &lgb)) && lgb) {
                    D2D1_ROUNDED_RECT rr{D2D1_RECT_F{c.x, c.y, c.x + std::max(0.0f, c.width), c.y + std::max(0.0f, c.height)}, c.radius, c.radius};
                    target->FillRoundedRectangle(&rr, lgb);
                    lgb->Release();
                }
                gsc->Release();
            }
        } else if (c.type == "STROKE_ROUND_RECT") {
            brush->SetColor(d2dColor(c.color, c.alpha));
            D2D1_ROUNDED_RECT rr{D2D1_RECT_F{c.x, c.y, c.x + std::max(0.0f, c.width), c.y + std::max(0.0f, c.height)}, c.radius, c.radius};
            target->DrawRoundedRectangle(&rr, brush, std::max(0.5f, c.lineWidth));
        } else if (c.type == "DRAW_LINE") {
            brush->SetColor(d2dColor(c.color, c.alpha));
            target->DrawLine(D2D1_POINT_2F{c.x, c.y}, D2D1_POINT_2F{c.x + c.width, c.y + c.height}, brush, std::max(0.5f, c.lineWidth));
        } else if (c.type == "DRAW_CIRCLE" || c.type == "STROKE_CIRCLE") {
            float cx = c.x + c.width * 0.5f, cy = c.y + c.height * 0.5f;
            float rx = c.width * 0.5f, ry = c.height * 0.5f;
            D2D1_ELLIPSE el{D2D1_POINT_2F{cx, cy}, rx, ry};
            brush->SetColor(d2dColor(c.color, c.alpha));
            if (c.type == "DRAW_CIRCLE" && c.filled) target->FillEllipse(&el, brush);
            else target->DrawEllipse(&el, brush, std::max(0.5f, c.lineWidth));
        } else if ((c.type == "DRAW_POLYLINE" || c.type == "FILL_POLYGON") && c.points.size() >= 2) {
            ID2D1PathGeometry *pg = nullptr;
            if (SUCCEEDED(ctx->d2dFactory->CreatePathGeometry(&pg)) && pg) {
                ID2D1GeometrySink *sink = nullptr;
                if (SUCCEEDED(pg->Open(&sink)) && sink) {
                    bool closed = (c.type == "FILL_POLYGON");
                    sink->BeginFigure(D2D1_POINT_2F{c.points[0].x, c.points[0].y}, closed ? D2D1_FIGURE_BEGIN_FILLED : D2D1_FIGURE_BEGIN_HOLLOW);
                    for (size_t i = 1; i < c.points.size(); ++i) sink->AddLine(D2D1_POINT_2F{c.points[i].x, c.points[i].y});
                    sink->EndFigure(closed ? D2D1_FIGURE_END_CLOSED : D2D1_FIGURE_END_OPEN);
                    sink->Close();
                    sink->Release();
                    brush->SetColor(d2dColor(c.color, c.alpha));
                    if (closed) target->FillGeometry(pg, brush);
                    else target->DrawGeometry(pg, brush, std::max(0.5f, c.lineWidth));
                }
                pg->Release();
            }
        } else if (c.type == "DRAW_TEXT" && !c.text.empty() && ctx->dwFactory) {
            std::wstring wtxt = utf8ToWide(c.text);
            IDWriteTextFormat *fmt = nullptr;
            const wchar_t *fam = c.isMono ? L"Consolas" : L"Segoe UI";
            DWRITE_FONT_WEIGHT fw = c.fontWeight >= 600 ? DWRITE_FONT_WEIGHT_BOLD : DWRITE_FONT_WEIGHT_NORMAL;
            if (SUCCEEDED(ctx->dwFactory->CreateTextFormat(fam, nullptr, fw, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, std::max(6.0f, c.fontSize), L"en-us", &fmt)) && fmt) {
                brush->SetColor(d2dColor(c.color, c.alpha));
                float top = c.y - c.fontSize * 0.9f;
                target->DrawText(wtxt.c_str(), static_cast<UINT32>(wtxt.size()), fmt,
                                 D2D1_RECT_F{c.x, top, c.x + 10000.0f, top + c.fontSize * 2.0f}, brush);
                fmt->Release();
            }
        }
    }
    while (clipDepth-- > 0) target->PopAxisAlignedClip();
    if (brush) brush->Release();

    HRESULT hr = target->EndDraw();
    if (ctx->dxgiRt && ctx->d3d.swapChain) {
        UINT syncInterval = (ctx->session->targetFps > 60) ? 0u : 1u;
        ctx->d3d.swapChain->Present(syncInterval, 0);
    }
    if (hr == D2DERR_RECREATE_TARGET) {
        if (ctx->dxgiRt) { ctx->dxgiRt->Release(); ctx->dxgiRt = nullptr; }
        if (ctx->rt) { ctx->rt->Release(); ctx->rt = nullptr; }
    }
}

inline std::string mapVirtualKey(WPARAM vk) {
    switch (vk) {
        case VK_LEFT:   return "Left";
        case VK_RIGHT:  return "Right";
        case VK_UP:     return "Up";
        case VK_DOWN:   return "Down";
        case VK_BACK:   return "Backspace";
        case VK_DELETE: return "Delete";
        case VK_RETURN: return "Enter";
        case VK_TAB:    return "Tab";
        case VK_ESCAPE: return "Escape";
        case VK_SHIFT:  return "Shift";
        case VK_CONTROL:return "Control";
        case VK_MENU:   return "Alt";
        case VK_LWIN:
        case VK_RWIN:   return "Meta";
        case VK_HOME:   return "Home";
        case VK_END:    return "End";
        case VK_PRIOR:  return "PageUp";
        case VK_NEXT:   return "PageDown";
        case VK_SPACE:  return "Space";
        default: break;
    }
    if (vk >= VK_F1 && vk <= VK_F12) return "F" + std::to_string(1 + static_cast<int>(vk - VK_F1));
    if (vk >= 'A' && vk <= 'Z') return std::string(1, static_cast<char>(vk));
    if (vk >= '0' && vk <= '9') return std::string(1, static_cast<char>(vk));
    return "";
}

inline LRESULT CALLBACK memeWndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    auto *ctx = reinterpret_cast<WinHostContext *>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    switch (msg) {
        case WM_CREATE: {
            auto *cs = reinterpret_cast<CREATESTRUCTW *>(lp);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
            SetTimer(hwnd, 1, 16, nullptr);
            return 0;
        }
        case WM_GETMINMAXINFO: {
            auto *mmi = reinterpret_cast<MINMAXINFO *>(lp);
            if (mmi) {
                float sc = ctx ? ctx->dpiScale : 1.0f;
                RECT mr{0, 0, static_cast<LONG>(480 * sc), static_cast<LONG>(320 * sc)};
                DWORD st = static_cast<DWORD>(GetWindowLongW(hwnd, GWL_STYLE));
                if (st == 0) st = WS_OVERLAPPEDWINDOW;
                AdjustWindowRect(&mr, st, FALSE);
                mmi->ptMinTrackSize.x = mr.right - mr.left;
                mmi->ptMinTrackSize.y = mr.bottom - mr.top;
            }
            return 0;
        }
        case WM_SIZE:
            if (ctx && ctx->session) {
                UINT w = LOWORD(lp), h = HIWORD(lp);
                if (w > 0 && h > 0) {
                    if (ctx->dxgiRt) { ctx->dxgiRt->Release(); ctx->dxgiRt = nullptr; }
                    if (ctx->d3d.ready) recreateRenderTarget(ctx, hwnd);
                    else if (ctx->rt) ctx->rt->Resize(D2D1_SIZE_U{std::max<UINT>(1, w), std::max<UINT>(1, h)});
                    ctx->session->input.viewportW = static_cast<float>(w) / ctx->dpiScale;
                    ctx->session->input.viewportH = static_cast<float>(h) / ctx->dpiScale;
                    ctx->session->needsRender = true;
                    if (ctx->onNeedRender) ctx->onNeedRender();
                    InvalidateRect(hwnd, nullptr, FALSE);
                }
            }
            return 0;
        case WM_PAINT: {
            PAINTSTRUCT ps{};
            BeginPaint(hwnd, &ps);
            paintDirect2D(ctx, hwnd);
            EndPaint(hwnd, &ps);
            return 0;
        }
        case WM_INPUT:
            if (ctx && ctx->session && ctx->session->input.pointerLocked) {
                UINT dwSize = 0;
                GetRawInputData(reinterpret_cast<HRAWINPUT>(lp), RID_INPUT, nullptr, &dwSize, sizeof(RAWINPUTHEADER));
                if (dwSize > 0 && dwSize <= 256) {
                    uint8_t rawBuf[256];
                    if (GetRawInputData(reinterpret_cast<HRAWINPUT>(lp), RID_INPUT, rawBuf, &dwSize, sizeof(RAWINPUTHEADER)) == dwSize) {
                        auto *ri = reinterpret_cast<const RAWINPUT *>(rawBuf);
                        if (ri->header.dwType == RIM_TYPEMOUSE && (ri->data.mouse.usFlags & MOUSE_MOVE_ABSOLUTE) == 0) {
                            ctx->session->input.mouseDeltaX += static_cast<double>(ri->data.mouse.lLastX);
                            ctx->session->input.mouseDeltaY += static_cast<double>(ri->data.mouse.lLastY);
                        }
                    }
                }
            }
            return DefWindowProcW(hwnd, msg, wp, lp);
        case WM_MOUSEMOVE:
            if (ctx && ctx->session) {
                int rawX = GET_X_LPARAM(lp), rawY = GET_Y_LPARAM(lp);
                if (ctx->session->input.pointerLocked) {
                    RECT rc{}; GetClientRect(hwnd, &rc);
                    int cx = (rc.right - rc.left) / 2, cy = (rc.bottom - rc.top) / 2;
                    if (ctx->ignoreWarp && rawX == cx && rawY == cy) {
                        ctx->ignoreWarp = false;
                    } else {
                        ctx->session->input.mouseDeltaX += static_cast<double>(rawX - cx);
                        ctx->session->input.mouseDeltaY += static_cast<double>(rawY - cy);
                        POINT cPt{cx, cy}; ClientToScreen(hwnd, &cPt);
                        ctx->ignoreWarp = true;
                        SetCursorPos(cPt.x, cPt.y);
                    }
                } else {
                    if (ctx->hasLastMouse) {
                        ctx->session->input.mouseDeltaX += static_cast<double>(rawX - ctx->lastMouseX);
                        ctx->session->input.mouseDeltaY += static_cast<double>(rawY - ctx->lastMouseY);
                    }
                    ctx->lastMouseX = rawX; ctx->lastMouseY = rawY; ctx->hasLastMouse = true;
                }
                float px = static_cast<float>(rawX) / ctx->dpiScale;
                float py = static_cast<float>(rawY) / ctx->dpiScale;
                if (ctx->session->handlePointerMove(px, py)) {
                    if (ctx->onNeedRender) ctx->onNeedRender();
                    InvalidateRect(hwnd, nullptr, FALSE);
                }
            }
            return 0;
        case WM_LBUTTONDOWN:
        case WM_LBUTTONDBLCLK:
        case WM_RBUTTONDOWN:
            if (ctx && ctx->session) {
                SetCapture(hwnd);
                float px = static_cast<float>(GET_X_LPARAM(lp)) / ctx->dpiScale;
                float py = static_cast<float>(GET_Y_LPARAM(lp)) / ctx->dpiScale;
                int btn = (msg == WM_RBUTTONDOWN) ? 2 : 0;
                int clicks = (msg == WM_LBUTTONDBLCLK) ? 2 : 1;
                ctx->session->handlePointerDown(px, py, btn, clicks);
                if (ctx->onNeedRender) ctx->onNeedRender();
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            return 0;
        case WM_LBUTTONUP:
        case WM_RBUTTONUP:
            if (ctx && ctx->session) {
                ReleaseCapture();
                float px = static_cast<float>(GET_X_LPARAM(lp)) / ctx->dpiScale;
                float py = static_cast<float>(GET_Y_LPARAM(lp)) / ctx->dpiScale;
                int btn = (msg == WM_RBUTTONUP) ? 2 : 0;
                ctx->session->handlePointerUp(px, py, btn);
                if (ctx->onNeedRender) ctx->onNeedRender();
                InvalidateRect(hwnd, nullptr, FALSE);
            }
            return 0;
        case WM_MOUSEWHEEL:
            if (ctx && ctx->session) {
                POINT pt{GET_X_LPARAM(lp), GET_Y_LPARAM(lp)};
                ScreenToClient(hwnd, &pt);
                float dy = static_cast<float>(GET_WHEEL_DELTA_WPARAM(wp)) / 40.0f;
                if (ctx->session->handleScroll(static_cast<float>(pt.x) / ctx->dpiScale, static_cast<float>(pt.y) / ctx->dpiScale, 0.0f, dy)) {
                    if (ctx->onNeedRender) ctx->onNeedRender();
                    InvalidateRect(hwnd, nullptr, FALSE);
                }
            }
            return 0;
        case WM_KEYDOWN:
        case WM_SYSKEYDOWN:
            if (ctx && ctx->session) {
                std::string k = mapVirtualKey(wp);
                if (!k.empty()) ctx->session->input.recordKeyDown(k);
                UiKeyEvent kev;
                kev.shift = (GetKeyState(VK_SHIFT) & 0x8000) != 0;
                kev.ctrl = (GetKeyState(VK_CONTROL) & 0x8000) != 0;
                kev.alt = (GetKeyState(VK_MENU) & 0x8000) != 0;
                kev.key = k;
                if (!kev.key.empty() && (ctx->session->handleKeyEvent(kev) || ctx->session->isImmediateMode)) {
                    if (ctx->onNeedRender) ctx->onNeedRender();
                    InvalidateRect(hwnd, nullptr, FALSE);
                }
            }
            return 0;
        case WM_KEYUP:
        case WM_SYSKEYUP:
            if (ctx && ctx->session) {
                std::string k = mapVirtualKey(wp);
                if (!k.empty()) ctx->session->input.recordKeyUp(k);
                ctx->session->needsRender = true;
            }
            return 0;
        case WM_CHAR:
            if (ctx && ctx->session && wp >= 32 && wp != 127) {
                if ((GetKeyState(VK_CONTROL) & 0x8000) == 0) {
                    wchar_t wch = static_cast<wchar_t>(wp);
                    std::wstring ws(1, wch);
                    UiKeyEvent kev;
                    kev.text = wideToUtf8(ws);
                    kev.key = kev.text;
                    if (ctx->session->handleKeyEvent(kev)) {
                        if (ctx->onNeedRender) ctx->onNeedRender();
                        InvalidateRect(hwnd, nullptr, FALSE);
                    }
                }
            }
            return 0;
        case WM_TIMER:
            if (ctx && ctx->session) {
                struct WinXInputState { DWORD dwPacketNumber; WORD wButtons; BYTE bLT; BYTE bRT; SHORT sLX; SHORT sLY; SHORT sRX; SHORT sRY; };
                typedef DWORD(WINAPI *XInputGetStateFn)(DWORD, WinXInputState *);
                static XInputGetStateFn pXInput = []() -> XInputGetStateFn {
                    HMODULE xm = LoadLibraryA("xinput1_4.dll");
                    if (!xm) xm = LoadLibraryA("xinput9_1_0.dll");
                    return xm ? reinterpret_cast<XInputGetStateFn>(GetProcAddress(xm, "XInputGetState")) : nullptr;
                }();
                if (pXInput) {
                    ctx->session->input.gamepads.clear();
                    for (DWORD gi = 0; gi < 4; ++gi) {
                        WinXInputState xs{};
                        if (pXInput(gi, &xs) == 0) {
                            UiInputState::GamepadState gp;
                            gp.id = gi; gp.connected = true;
                            gp.axes = {xs.sLX / 32767.0, -xs.sLY / 32767.0, xs.sRX / 32767.0, -xs.sRY / 32767.0, xs.bLT / 255.0, xs.bRT / 255.0};
                            gp.buttons = {
                                (xs.wButtons & 0x1000) != 0, (xs.wButtons & 0x2000) != 0,
                                (xs.wButtons & 0x4000) != 0, (xs.wButtons & 0x8000) != 0,
                                (xs.wButtons & 0x0100) != 0, (xs.wButtons & 0x0200) != 0,
                                (xs.wButtons & 0x0001) != 0, (xs.wButtons & 0x0002) != 0,
                                (xs.wButtons & 0x0004) != 0, (xs.wButtons & 0x0008) != 0
                            };
                            ctx->session->input.gamepads.push_back(std::move(gp));
                        }
                    }
                }
                ULONGLONG nowMs = GetTickCount64();
                if (nowMs - ctx->lastMainLoopMs >= 20) {
                    if (ctx->session->tick(16.0) || ctx->session->isImmediateMode || ctx->session->needsRender) {
                        if (ctx->onNeedRender) ctx->onNeedRender();
                        InvalidateRect(hwnd, nullptr, FALSE);
                    }
                }
            }
            return 0;
        case WM_DESTROY:
            if (ctx) ctx->open = false;
            KillTimer(hwnd, 1);
            PostQuitMessage(0);
            return 0;
        default:
            return DefWindowProcW(hwnd, msg, wp, lp);
    }
}

} // namespace WinHostDetail

inline int runWindowsNativeApp(const std::string &title, UiSession &session, int width = 1040, int height = 720, std::function<void()> onRender = nullptr) {
    if (std::getenv("MEME_HEADLESS") != nullptr) {
        if (onRender) onRender();
        else session.renderFrame(static_cast<float>(width), static_cast<float>(height));
        return 0;
    }

    SetProcessDPIAware();
    session.clipboardReadFn = []() -> std::string {
        if (!OpenClipboard(nullptr)) return "";
        HANDLE h = GetClipboardData(CF_UNICODETEXT);
        std::string out;
        if (h) {
            const wchar_t *p = static_cast<const wchar_t *>(GlobalLock(h));
            if (p) { out = WinHostDetail::wideToUtf8(p); GlobalUnlock(h); }
        }
        CloseClipboard();
        return out;
    };
    session.clipboardWriteFn = [](const std::string &txt) {
        std::wstring ws = WinHostDetail::utf8ToWide(txt);
        if (!OpenClipboard(nullptr)) return;
        EmptyClipboard();
        HGLOBAL h = GlobalAlloc(GMEM_MOVEABLE, (ws.size() + 1) * sizeof(wchar_t));
        if (h) {
            wchar_t *p = static_cast<wchar_t *>(GlobalLock(h));
            if (p) { memcpy(p, ws.c_str(), (ws.size() + 1) * sizeof(wchar_t)); GlobalUnlock(h); }
            SetClipboardData(CF_UNICODETEXT, h);
        }
        CloseClipboard();
    };

    WinHostDetail::WinHostContext ctx;
    ctx.session = &session;
    ctx.onNeedRender = onRender ? onRender : [&session, width, height]() {
        float vw = session.input.viewportW > 0 ? session.input.viewportW : static_cast<float>(width);
        float vh = session.input.viewportH > 0 ? session.input.viewportH : static_cast<float>(height);
        session.renderFrame(vw, vh);
    };
    D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, &ctx.d2dFactory);
    DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), reinterpret_cast<IUnknown **>(&ctx.dwFactory));

    HDC hdc = GetDC(nullptr);
    if (hdc) { ctx.dpiScale = std::max(1.0f, static_cast<float>(GetDeviceCaps(hdc, LOGPIXELSX)) / 96.0f); ReleaseDC(nullptr, hdc); }

    HINSTANCE hInst = GetModuleHandleW(nullptr);
    const wchar_t *clsName = L"MemeUiWin32Window";
    WNDCLASSW wc{};
    wc.style = CS_HREDRAW | CS_VREDRAW | CS_DBLCLKS;
    wc.lpfnWndProc = WinHostDetail::memeWndProc;
    wc.hInstance = hInst;
    wc.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));
    wc.lpszClassName = clsName;
    RegisterClassW(&wc);

    std::wstring wtitle = WinHostDetail::utf8ToWide(title);
    int physW = static_cast<int>(width * ctx.dpiScale);
    int physH = static_cast<int>(height * ctx.dpiScale);
    HWND hwnd = CreateWindowExW(0, clsName, wtitle.c_str(), WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                                CW_USEDEFAULT, CW_USEDEFAULT, physW, physH, nullptr, nullptr, hInst, &ctx);
    if (!hwnd) return 1;

    // Apply embedded or default squircle window/taskbar icon
    HICON hAppIcon = nullptr;
    {
        std::vector<uint8_t> rgba;
        int iw = 0, ih = 0;
        MemeNative::ensureDefaultAppIconRgba(32, rgba, iw, ih);
        if (!rgba.empty() && iw > 0 && ih > 0) {
            std::vector<uint8_t> bgra(rgba.size(), 0);
            for (size_t i = 0; i + 3 < rgba.size(); i += 4) {
                bgra[i + 0] = rgba[i + 2];
                bgra[i + 1] = rgba[i + 1];
                bgra[i + 2] = rgba[i + 0];
                bgra[i + 3] = rgba[i + 3];
            }
            HBITMAP hColor = CreateBitmap(iw, ih, 1, 32, bgra.data());
            HBITMAP hMask = CreateBitmap(iw, ih, 1, 1, nullptr);
            if (hColor && hMask) {
                ICONINFO ii{};
                ii.fIcon = TRUE;
                ii.hbmMask = hMask;
                ii.hbmColor = hColor;
                hAppIcon = CreateIconIndirect(&ii);
                if (hAppIcon) {
                    SendMessageW(hwnd, WM_SETICON, ICON_BIG, reinterpret_cast<LPARAM>(hAppIcon));
                    SendMessageW(hwnd, WM_SETICON, ICON_SMALL, reinterpret_cast<LPARAM>(hAppIcon));
                }
            }
            if (hColor) DeleteObject(hColor);
            if (hMask) DeleteObject(hMask);
        }
    }

    auto &nh = MemeNative::hooks();
    nh.requestRerender = [hwnd, &session]() {
        session.needsRender = true;
        PostMessageW(hwnd, WM_TIMER, 1, 0);
    };
    nh.clipboardGet = session.clipboardReadFn;
    nh.clipboardSet = [&session](const std::string &t) -> bool {
        if (session.clipboardWriteFn) session.clipboardWriteFn(t);
        return true;
    };
    nh.getScreenInfo = [&session, &ctx]() -> MemeNative::ScreenInfo {
        MemeNative::ScreenInfo s;
        s.width = session.input.viewportW;
        s.height = session.input.viewportH;
        s.scale = ctx.dpiScale;
        return s;
    };
    nh.getDeviceInfo = []() -> MemeNative::DeviceInfo {
        MemeNative::DeviceInfo d;
        d.os = "windows";
        d.arch = MemeNative::defaultArchName();
        d.model = "Windows PC";
        d.isDesktop = true; d.isMobile = false; d.isWeb = false;
        d.isDark = true;
        if (HMODULE adv = LoadLibraryW(L"advapi32.dll")) {
            typedef LONG(WINAPI *RegOpenKeyExWFn)(HKEY, LPCWSTR, DWORD, REGSAM, PHKEY);
            typedef LONG(WINAPI *RegQueryValueExWFn)(HKEY, LPCWSTR, LPDWORD, LPDWORD, LPBYTE, LPDWORD);
            typedef LONG(WINAPI *RegCloseKeyFn)(HKEY);
            auto pOpen = reinterpret_cast<RegOpenKeyExWFn>(GetProcAddress(adv, "RegOpenKeyExW"));
            auto pQuery = reinterpret_cast<RegQueryValueExWFn>(GetProcAddress(adv, "RegQueryValueExW"));
            auto pClose = reinterpret_cast<RegCloseKeyFn>(GetProcAddress(adv, "RegCloseKey"));
            if (pOpen && pQuery && pClose) {
                HKEY hk = nullptr;
                if (pOpen(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize", 0, KEY_READ, &hk) == 0 && hk) {
                    DWORD val = 0, sz = sizeof(val), tp = 0;
                    if (pQuery(hk, L"AppsUseLightTheme", nullptr, &tp, reinterpret_cast<LPBYTE>(&val), &sz) == 0) {
                        d.isDark = (val == 0);
                    }
                    pClose(hk);
                }
            }
        }
        d.theme = d.isDark ? "dark" : "light";
        return d;
    };
    nh.fileDialogAsync = [hwnd](const std::string &mode, const std::string &dlgTitle, const std::string &defName, MemeNative::AsyncCallback cb) {
        MemeNative::AsyncResponse r; r.ok = false; r.accepted = false; r.cancelled = true;
        if (HMODULE cd = LoadLibraryW(L"comdlg32.dll")) {
            typedef BOOL(WINAPI *DlgFn)(LPOPENFILENAMEW);
            auto fn = reinterpret_cast<DlgFn>(GetProcAddress(cd, mode == "save" ? "GetSaveFileNameW" : "GetOpenFileNameW"));
            if (fn) {
                wchar_t buf[2048] = {0};
                if (!defName.empty()) {
                    std::wstring wdef = WinHostDetail::utf8ToWide(defName);
                    wcsncpy(buf, wdef.c_str(), 2040);
                }
                std::wstring wt = WinHostDetail::utf8ToWide(dlgTitle);
                OPENFILENAMEW ofn{};
                ofn.lStructSize = sizeof(ofn);
                ofn.hwndOwner = hwnd;
                ofn.lpstrFile = buf;
                ofn.nMaxFile = 2048;
                ofn.lpstrTitle = wt.empty() ? nullptr : wt.c_str();
                ofn.lpstrFilter = (mode == "photo") ? L"Images\0*.png;*.jpg;*.jpeg;*.bmp;*.webp\0All Files\0*.*\0" : L"All Files\0*.*\0";
                ofn.Flags = OFN_PATHMUSTEXIST | (mode == "save" ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST) | OFN_NOCHANGEDIR;
                if (fn(&ofn)) {
                    r.ok = true; r.accepted = true; r.cancelled = false;
                    r.path = WinHostDetail::wideToUtf8(buf);
                    r.value = r.path;
                    r.paths.push_back(r.path);
                }
            }
        }
        MemeNative::dispatchCallbackOnUiThread(cb, r);
    };
    nh.setWindowTitle = [hwnd](const std::string &t) -> bool {
        return SetWindowTextW(hwnd, WinHostDetail::utf8ToWide(t).c_str()) != 0;
    };
    nh.setWindowSize = [hwnd, &ctx](int w, int hSz) -> bool {
        RECT wr{0, 0,
                static_cast<LONG>(std::max(480, w) * ctx.dpiScale),
                static_cast<LONG>(std::max(320, hSz) * ctx.dpiScale)};
        AdjustWindowRect(&wr, static_cast<DWORD>(GetWindowLongW(hwnd, GWL_STYLE)), FALSE);
        return SetWindowPos(hwnd, nullptr, 0, 0,
                            wr.right - wr.left,
                            wr.bottom - wr.top,
                            SWP_NOMOVE | SWP_NOZORDER) != 0;
    };
    nh.setFullscreen = [hwnd, &ctx](bool on) -> bool {
        if (on == ctx.isFullscreen) return true;
        if (on) {
            ctx.savedStyle = static_cast<DWORD>(GetWindowLongW(hwnd, GWL_STYLE));
            GetWindowRect(hwnd, &ctx.savedRect);
            MONITORINFO mi{};
            mi.cbSize = sizeof(mi);
            if (GetMonitorInfoW(MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), &mi)) {
                SetWindowLongW(hwnd, GWL_STYLE, static_cast<LONG>(ctx.savedStyle & ~WS_OVERLAPPEDWINDOW));
                SetWindowPos(hwnd, HWND_TOP,
                             mi.rcMonitor.left, mi.rcMonitor.top,
                             mi.rcMonitor.right - mi.rcMonitor.left,
                             mi.rcMonitor.bottom - mi.rcMonitor.top,
                             SWP_NOOWNERZORDER | SWP_FRAMECHANGED);
                ctx.isFullscreen = true;
            }
        } else {
            SetWindowLongW(hwnd, GWL_STYLE, static_cast<LONG>(ctx.savedStyle));
            SetWindowPos(hwnd, nullptr,
                         ctx.savedRect.left, ctx.savedRect.top,
                         ctx.savedRect.right - ctx.savedRect.left,
                         ctx.savedRect.bottom - ctx.savedRect.top,
                         SWP_NOZORDER | SWP_NOOWNERZORDER | SWP_FRAMECHANGED);
            ctx.isFullscreen = false;
        }
        return true;
    };
    nh.minimizeWindow = [hwnd]() -> bool { return ShowWindow(hwnd, SW_MINIMIZE) != 0; };
    nh.focusWindow = [hwnd]() -> bool { return SetForegroundWindow(hwnd) != 0; };
    nh.checkPermission = [](const std::string &rawCap) -> MemePermissions::PermissionStatus {
        std::string cap = MemePermissions::normalizeCapability(rawCap);
        MemePermissions::PermissionStatus out;
        out.permission = cap;
        out.platform = "windows";
        std::string subKey = MemePermissions::windowsConsentStoreKeyFor(cap);
        if (!subKey.empty()) {
            if (HMODULE adv = LoadLibraryW(L"advapi32.dll")) {
                typedef LONG(WINAPI *RegOpenKeyExWFn)(HKEY, LPCWSTR, DWORD, REGSAM, PHKEY);
                typedef LONG(WINAPI *RegQueryValueExWFn)(HKEY, LPCWSTR, LPDWORD, LPDWORD, LPBYTE, LPDWORD);
                typedef LONG(WINAPI *RegCloseKeyFn)(HKEY);
                auto pOpen = reinterpret_cast<RegOpenKeyExWFn>(GetProcAddress(adv, "RegOpenKeyExW"));
                auto pQuery = reinterpret_cast<RegQueryValueExWFn>(GetProcAddress(adv, "RegQueryValueExW"));
                auto pClose = reinterpret_cast<RegCloseKeyFn>(GetProcAddress(adv, "RegCloseKey"));
                if (pOpen && pQuery && pClose) {
                    std::wstring regPath = L"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore\\" + WinHostDetail::utf8ToWide(subKey);
                    HKEY hk = nullptr;
                    if (pOpen(HKEY_CURRENT_USER, regPath.c_str(), 0, KEY_READ, &hk) == 0 && hk) {
                        wchar_t valBuf[128] = {0};
                        DWORD sz = sizeof(valBuf), tp = 0;
                        if (pQuery(hk, L"Value", nullptr, &tp, reinterpret_cast<LPBYTE>(valBuf), &sz) == 0) {
                            std::string val = MemePlatform::toLowerTrimmed(WinHostDetail::wideToUtf8(valBuf));
                            if (val == "allow") out.state = "granted";
                            else if (val == "deny") out.state = "denied";
                            else out.state = "prompt";
                        }
                        pClose(hk);
                    }
                }
            }
        } else {
            out.state = MemePermissions::isSupportedOnPlatform(cap, "windows") ? "granted" : "unavailable";
        }
        out.finalizeFlags();
        return out;
    };
    nh.requestPermissionAsync = [hwnd, &nh](const std::string &rawCap, MemeNative::AsyncCallback cb) {
        MemePermissions::PermissionStatus cur = nh.checkPermission(rawCap);
        MemeNative::AsyncResponse r;
        if (cur.state == "granted" || cur.state == "denied") {
            r.permissionState = cur.state; r.ok = (cur.state == "granted"); r.accepted = r.ok;
            r.canAskAgain = false; r.value = cur.state;
            MemeNative::dispatchCallbackOnUiThread(cb, r);
            return;
        }
        std::string msg = MemePermissions::getPermissionDescription(cur.permission, "MEME App") +
                          "\n\nAllow access to '" + cur.permission + "'?";
        int ans = MessageBoxW(hwnd, WinHostDetail::utf8ToWide(msg).c_str(), L"Permission Request", MB_YESNO | MB_ICONQUESTION);
        bool yes = (ans == IDYES);
        r.permissionState = yes ? "granted" : "denied";
        r.ok = yes; r.accepted = yes; r.canAskAgain = !yes; r.value = r.permissionState;
        MemeNative::dispatchCallbackOnUiThread(cb, r);
    };
    nh.openAppSettings = [](const std::string &cap) -> bool {
        if (HMODULE s32 = LoadLibraryW(L"shell32.dll")) {
            typedef HINSTANCE(WINAPI *ShellExecWFn)(HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, INT);
            if (auto fn = reinterpret_cast<ShellExecWFn>(GetProcAddress(s32, "ShellExecuteW"))) {
                std::wstring uri = WinHostDetail::utf8ToWide(MemePermissions::windowsSettingsUriFor(cap));
                return reinterpret_cast<INT_PTR>(fn(nullptr, L"open", uri.c_str(), nullptr, nullptr, SW_SHOWNORMAL)) > 32;
            }
        }
        return false;
    };

    session.input.viewportW = static_cast<float>(width);
    session.input.viewportH = static_cast<float>(height);
    session.input.dpiScale = ctx.dpiScale;
    ctx.d3d.init(hwnd, static_cast<UINT>(physW), static_cast<UINT>(physH));
    RAWINPUTDEVICE rawMouse{0x01, 0x02, 0, hwnd};
    RegisterRawInputDevices(&rawMouse, 1, sizeof(rawMouse));
    nh.playPcm = [](int soundId, double volume, double pitch) -> bool {
        return WinHostDetail::WinAudioMixer::shared().enqueueVoice(soundId, volume, pitch);
    };
    session.setPointerLockHook = [&ctx, hwnd](bool locked) -> bool {
        if (locked) {
            RECT wr{}; GetWindowRect(hwnd, &wr); ClipCursor(&wr);
            if (!ctx.cursorHidden) { ShowCursor(FALSE); ctx.cursorHidden = true; }
        } else {
            ClipCursor(nullptr);
            if (ctx.cursorHidden) { ShowCursor(TRUE); ctx.cursorHidden = false; }
        }
        return true;
    };
    ctx.onNeedRender();

    LARGE_INTEGER qpcFreq{}, lastQpc{};
    QueryPerformanceFrequency(&qpcFreq);
    QueryPerformanceCounter(&lastQpc);
    while (ctx.open) {
        MSG msg{};
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) { ctx.open = false; break; }
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if (!ctx.open) break;
        ctx.lastMainLoopMs = GetTickCount64();
        if (session.isImmediateMode || session.needsRender) {
            int tfps = session.targetFps;
            double targetMs = (tfps > 0) ? (1000.0 / static_cast<double>(std::clamp(tfps, 1, 240))) : 16.0;
            LARGE_INTEGER nowQpc{};
            QueryPerformanceCounter(&nowQpc);
            double elapsedMs = (static_cast<double>(nowQpc.QuadPart - lastQpc.QuadPart) * 1000.0) /
                               static_cast<double>(std::max<LONGLONG>(1, qpcFreq.QuadPart));
            if (tfps > 0 && elapsedMs < targetMs - 1.0) {
                DWORD sleepMs = static_cast<DWORD>(std::max(1.0, std::floor(targetMs - elapsedMs - 0.5)));
                MsgWaitForMultipleObjects(0, nullptr, FALSE, sleepMs, QS_ALLINPUT);
                continue;
            }
            double dtMs = std::clamp(elapsedMs, 1.0, 50.0);
            lastQpc = nowQpc;
            if (session.tick(dtMs) || session.isImmediateMode || session.needsRender) {
                if (ctx.onNeedRender) ctx.onNeedRender();
                WinHostDetail::paintDirect2D(&ctx, hwnd);
            }
        } else {
            WaitMessage();
        }
    }

    WinHostDetail::WinAudioMixer::shared().stop();
    if (ctx.cursorHidden) ShowCursor(TRUE);
    ClipCursor(nullptr);
    if (hAppIcon) DestroyIcon(hAppIcon);
    if (ctx.dxgiRt) ctx.dxgiRt->Release();
    if (ctx.rt) ctx.rt->Release();
    if (ctx.dwFactory) ctx.dwFactory->Release();
    if (ctx.d2dFactory) ctx.d2dFactory->Release();
    return 0;
}

} // namespace MemeUI

#endif // _WIN32
