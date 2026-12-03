#pragma once

#if defined(__APPLE__) && defined(__OBJC__)

#import <Metal/Metal.h>
#import <AudioToolbox/AudioToolbox.h>
#import <GameController/GameController.h>
#include "../../ui/MemeUiTypes.h"
#include "../../platform/MemeNativeApis.h"
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <mutex>
#include <unordered_map>
#include <vector>

#if __has_feature(objc_arc)
#define MEME_APPLE_RELEASE(x) ((void)0)
#else
#define MEME_APPLE_RELEASE(x) do { if (x) [(x) release]; } while (0)
#endif

namespace MemeAppleHost {

static NSString *const kMemeMetal3dShaderSource = @R"(
#include <metal_stdlib>
using namespace metal;

struct Meme3dRawVert {
    float x;
    float y;
    float z;
    float u;
    float v;
    uint rgba;
};

struct Meme3dUniforms {
    float4x4 mvp;
    float4x4 model;
    float4 camPosFogStart;
    float4 fogColorEnd;
    float alphaCutout;
    float pad0;
    float pad1;
    float pad2;
};

struct Meme3dFragIn {
    float4 position [[position]];
    float2 uv;
    float4 color;
    float dist;
};

vertex Meme3dFragIn meme_3d_vertex(
    uint vid [[vertex_id]],
    const device Meme3dRawVert *verts [[buffer(0)]],
    constant Meme3dUniforms &uni [[buffer(1)]])
{
    Meme3dRawVert v = verts[vid];
    float4 localPos = float4(v.x, v.y, v.z, 1.0f);
    float4 worldPos = uni.model * localPos;
    Meme3dFragIn out;
    out.position = uni.mvp * localPos;
    out.uv = float2(v.u, v.v);
    float r = float(v.rgba & 0xFFu) / 255.0f;
    float g = float((v.rgba >> 8) & 0xFFu) / 255.0f;
    float b = float((v.rgba >> 16) & 0xFFu) / 255.0f;
    float a = float((v.rgba >> 24) & 0xFFu) / 255.0f;
    out.color = float4(r, g, b, a);
    out.dist = length(worldPos.xyz - uni.camPosFogStart.xyz);
    return out;
}

fragment float4 meme_3d_fragment(
    Meme3dFragIn in [[stage_in]],
    texture2d<float> tex [[texture(0)]],
    sampler samp [[sampler(0)]],
    constant Meme3dUniforms &uni [[buffer(1)]])
{
    float4 t = tex.sample(samp, in.uv);
    float alpha = t.a * in.color.a;
    if (uni.alphaCutout > 0.5f && alpha < 0.5f) {
        discard_fragment();
    }
    float3 lit = t.rgb * in.color.rgb;
    float denom = max(0.001f, uni.fogColorEnd.w - uni.camPosFogStart.w);
    float fogT = clamp((in.dist - uni.camPosFogStart.w) / denom, 0.0f, 1.0f);
    float3 col = mix(lit, uni.fogColorEnd.rgb, fogT);
    return float4(col, alpha);
}
)";

struct Mat4Col {
    float m[16];
};

inline Mat4Col mulMat4(const Mat4Col &a, const Mat4Col &b) {
    Mat4Col r{};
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

inline Mat4Col buildMetalPerspective(float fovDeg, float aspect, float nearZ, float farZ) {
    float fovRad = std::clamp(fovDeg, 10.0f, 170.0f) * (3.1415926535f / 180.0f);
    float f = 1.0f / std::tan(fovRad * 0.5f);
    float nz = std::max(0.01f, nearZ);
    float fz = std::max(nz + 0.1f, farZ);
    Mat4Col p{};
    p.m[0] = f / std::max(0.01f, aspect);
    p.m[5] = f;
    p.m[10] = -fz / (fz - nz);
    p.m[11] = -1.0f;
    p.m[14] = -(fz * nz) / (fz - nz);
    return p;
}

inline Mat4Col buildViewMatrix(float cx, float cy, float cz, float yaw, float pitch) {
    float cp = std::cos(pitch);
    float sp = std::sin(pitch);
    float cyaw = std::cos(yaw);
    float syaw = std::sin(yaw);
    // Forward looking along -Z when yaw=0, pitch=0
    float fx = syaw * cp;
    float fy = sp;
    float fz = -cyaw * cp;
    // Right = normalize(cross(fwd, (0,1,0))) = (cyaw, 0, syaw)
    float rx = cyaw;
    float ry = 0.0f;
    float rz = syaw;
    // Up = cross(right, fwd)
    float ux = ry * fz - rz * fy;
    float uy = rz * fx - rx * fz;
    float uz = rx * fy - ry * fx;

    Mat4Col v{};
    v.m[0] = rx;  v.m[4] = ry;  v.m[8]  = rz;  v.m[12] = -(rx * cx + ry * cy + rz * cz);
    v.m[1] = ux;  v.m[5] = uy;  v.m[9]  = uz;  v.m[13] = -(ux * cx + uy * cy + uz * cz);
    v.m[2] = -fx; v.m[6] = -fy; v.m[10] = -fz; v.m[14] = (fx * cx + fy * cy + fz * cz);
    v.m[15] = 1.0f;
    return v;
}

inline Mat4Col buildModelMatrix(float mx, float my, float mz, float rotY, float scale, float rotX = 0.0f, float rotZ = 0.0f) {
    float cx = std::cos(rotX), sx = std::sin(rotX);
    float cy = std::cos(rotY), sy = std::sin(rotY);
    float cz = std::cos(rotZ), sz = std::sin(rotZ);
    Mat4Col m{};
    m.m[0]  = (cy * cz + sy * sx * sz) * scale;
    m.m[1]  = (cx * sz) * scale;
    m.m[2]  = (-sy * cz + cy * sx * sz) * scale;
    m.m[4]  = (-cy * sz + sy * sx * cz) * scale;
    m.m[5]  = (cx * cz) * scale;
    m.m[6]  = (sy * sz + cy * sx * cz) * scale;
    m.m[8]  = (sy * cx) * scale;
    m.m[9]  = (-sx) * scale;
    m.m[10] = (cy * cx) * scale;
    m.m[12] = mx;
    m.m[13] = my;
    m.m[14] = mz;
    m.m[15] = 1.0f;
    return m;
}

struct CachedGpuTex {
    uint64_t version = 0;
    bool nearest = true;
    id<MTLTexture> tex = nil;
};

struct CachedGpuMesh {
    uint64_t version = 0;
    id<MTLBuffer> vbuf = nil;
    id<MTLBuffer> ibuf = nil;
    NSUInteger indexCount = 0;
};

struct Metal3dUniforms {
    float mvp[16];
    float model[16];
    float camPosFogStart[4];
    float fogColorEnd[4];
    float alphaCutout;
    float pad[3];
};

class MemeApple3DRenderer {
public:
    id<MTLDevice> device = nil;
    id<MTLRenderPipelineState> pipeOpaque = nil;
    id<MTLRenderPipelineState> pipeBlend = nil;
    id<MTLDepthStencilState> depthWriteOn = nil;
    id<MTLDepthStencilState> depthWriteOff = nil;
    id<MTLSamplerState> sampNearest = nil;
    id<MTLSamplerState> sampLinear = nil;
    id<MTLTexture> depthTex = nil;
    id<MTLTexture> fallbackWhiteTex = nil;
    NSUInteger depthW = 0;
    NSUInteger depthH = 0;
    std::unordered_map<int, CachedGpuTex> texCache;
    std::unordered_map<int, CachedGpuMesh> meshCache;

    bool init(id<MTLDevice> dev) {
        device = dev;
        if (!dev) return false;
        NSError *err = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:kMemeMetal3dShaderSource options:nil error:&err];
        if (!lib || err) return false;

        id<MTLFunction> vfn = [lib newFunctionWithName:@"meme_3d_vertex"];
        id<MTLFunction> ffn = [lib newFunctionWithName:@"meme_3d_fragment"];

        MTLRenderPipelineDescriptor *dOpaque = [[MTLRenderPipelineDescriptor alloc] init];
        dOpaque.vertexFunction = vfn;
        dOpaque.fragmentFunction = ffn;
        dOpaque.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
        dOpaque.colorAttachments[0].blendingEnabled = NO;
        dOpaque.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
        pipeOpaque = [dev newRenderPipelineStateWithDescriptor:dOpaque error:&err];
        MEME_APPLE_RELEASE(dOpaque);
        if (!pipeOpaque || err) {
            MEME_APPLE_RELEASE(vfn);
            MEME_APPLE_RELEASE(ffn);
            MEME_APPLE_RELEASE(lib);
            return false;
        }

        MTLRenderPipelineDescriptor *dBlend = [[MTLRenderPipelineDescriptor alloc] init];
        dBlend.vertexFunction = vfn;
        dBlend.fragmentFunction = ffn;
        dBlend.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA8Unorm;
        dBlend.colorAttachments[0].blendingEnabled = YES;
        dBlend.colorAttachments[0].rgbBlendOperation = MTLBlendOperationAdd;
        dBlend.colorAttachments[0].alphaBlendOperation = MTLBlendOperationAdd;
        dBlend.colorAttachments[0].sourceRGBBlendFactor = MTLBlendFactorSourceAlpha;
        dBlend.colorAttachments[0].destinationRGBBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        dBlend.colorAttachments[0].sourceAlphaBlendFactor = MTLBlendFactorOne;
        dBlend.colorAttachments[0].destinationAlphaBlendFactor = MTLBlendFactorOneMinusSourceAlpha;
        dBlend.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
        pipeBlend = [dev newRenderPipelineStateWithDescriptor:dBlend error:&err];
        MEME_APPLE_RELEASE(dBlend);
        MEME_APPLE_RELEASE(vfn);
        MEME_APPLE_RELEASE(ffn);
        MEME_APPLE_RELEASE(lib);
        if (!pipeBlend || err) return false;

        MTLDepthStencilDescriptor *dsOn = [[MTLDepthStencilDescriptor alloc] init];
        dsOn.depthCompareFunction = MTLCompareFunctionLess;
        dsOn.depthWriteEnabled = YES;
        depthWriteOn = [dev newDepthStencilStateWithDescriptor:dsOn];
        MEME_APPLE_RELEASE(dsOn);

        MTLDepthStencilDescriptor *dsOff = [[MTLDepthStencilDescriptor alloc] init];
        dsOff.depthCompareFunction = MTLCompareFunctionLessEqual;
        dsOff.depthWriteEnabled = NO;
        depthWriteOff = [dev newDepthStencilStateWithDescriptor:dsOff];
        MEME_APPLE_RELEASE(dsOff);

        MTLSamplerDescriptor *sdN = [[MTLSamplerDescriptor alloc] init];
        sdN.minFilter = MTLSamplerMinMagFilterNearest;
        sdN.magFilter = MTLSamplerMinMagFilterNearest;
        sdN.sAddressMode = MTLSamplerAddressModeRepeat;
        sdN.tAddressMode = MTLSamplerAddressModeRepeat;
        sampNearest = [dev newSamplerStateWithDescriptor:sdN];
        MEME_APPLE_RELEASE(sdN);

        MTLSamplerDescriptor *sdL = [[MTLSamplerDescriptor alloc] init];
        sdL.minFilter = MTLSamplerMinMagFilterLinear;
        sdL.magFilter = MTLSamplerMinMagFilterLinear;
        sdL.sAddressMode = MTLSamplerAddressModeRepeat;
        sdL.tAddressMode = MTLSamplerAddressModeRepeat;
        sampLinear = [dev newSamplerStateWithDescriptor:sdL];
        MEME_APPLE_RELEASE(sdL);

        MTLTextureDescriptor *wtd = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:1 height:1 mipmapped:NO];
        fallbackWhiteTex = [dev newTextureWithDescriptor:wtd];
        uint8_t white[4] = {255, 255, 255, 255};
        [fallbackWhiteTex replaceRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:0 withBytes:white bytesPerRow:4];
        return true;
    }

    void ensureDepthTexture(NSUInteger w, NSUInteger h) {
        if (!device || w == 0 || h == 0) return;
        if (depthTex && depthW == w && depthH == h) return;
        MEME_APPLE_RELEASE(depthTex);
        MTLTextureDescriptor *dd = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float
                                                                                      width:w
                                                                                     height:h
                                                                                  mipmapped:NO];
        dd.storageMode = MTLStorageModePrivate;
        dd.usage = MTLTextureUsageRenderTarget;
        depthTex = [device newTextureWithDescriptor:dd];
        depthW = w;
        depthH = h;
    }

    void syncResources(const std::unordered_map<int, MemeUI::Gfx3dTextureData> &textures,
                       const std::unordered_map<int, MemeUI::Gfx3dMeshData> &meshes) {
        for (auto it = texCache.begin(); it != texCache.end();) {
            if (textures.find(it->first) == textures.end()) {
                MEME_APPLE_RELEASE(it->second.tex);
                it = texCache.erase(it);
            } else ++it;
        }
        for (const auto &kv : textures) {
            auto &entry = texCache[kv.first];
            if (entry.version != kv.second.version || !entry.tex) {
                MEME_APPLE_RELEASE(entry.tex);
                entry.tex = nil;
                if (kv.second.width > 0 && kv.second.height > 0 &&
                    kv.second.rgba.size() >= static_cast<size_t>(kv.second.width) * static_cast<size_t>(kv.second.height) * 4ULL) {
                    MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                                  width:static_cast<NSUInteger>(kv.second.width)
                                                                                                 height:static_cast<NSUInteger>(kv.second.height)
                                                                                              mipmapped:NO];
                    entry.tex = [device newTextureWithDescriptor:td];
                    [entry.tex replaceRegion:MTLRegionMake2D(0, 0, static_cast<NSUInteger>(kv.second.width), static_cast<NSUInteger>(kv.second.height))
                                 mipmapLevel:0
                                   withBytes:kv.second.rgba.data()
                                 bytesPerRow:static_cast<NSUInteger>(kv.second.width * 4)];
                }
                entry.version = kv.second.version;
                entry.nearest = kv.second.nearestFilter;
            }
        }

        for (auto it = meshCache.begin(); it != meshCache.end();) {
            if (meshes.find(it->first) == meshes.end()) {
                MEME_APPLE_RELEASE(it->second.vbuf);
                MEME_APPLE_RELEASE(it->second.ibuf);
                it = meshCache.erase(it);
            } else ++it;
        }
        for (const auto &kv : meshes) {
            auto &entry = meshCache[kv.first];
            if (entry.version != kv.second.version) {
                MEME_APPLE_RELEASE(entry.vbuf);
                MEME_APPLE_RELEASE(entry.ibuf);
                entry.vbuf = nil;
                entry.ibuf = nil;
                entry.indexCount = 0;
                if (!kv.second.vertexBytes.empty() && !kv.second.indexBytes.empty()) {
                    entry.vbuf = [device newBufferWithBytes:kv.second.vertexBytes.data()
                                                     length:kv.second.vertexBytes.size()
                                                    options:MTLResourceStorageModeShared];
                    entry.ibuf = [device newBufferWithBytes:kv.second.indexBytes.data()
                                                     length:kv.second.indexBytes.size()
                                                    options:MTLResourceStorageModeShared];
                    entry.indexCount = static_cast<NSUInteger>(kv.second.indexBytes.size() / sizeof(uint32_t));
                }
                entry.version = kv.second.version;
            }
        }
    }

    void renderPasses(id<MTLCommandBuffer> cmdBuf,
                      id<MTLTexture> colorTarget,
                      const std::vector<MemeUI::Gfx3dCameraPass> &passes) {
        if (!pipeOpaque || !pipeBlend || passes.empty() || !colorTarget) return;
        NSUInteger dw = colorTarget.width;
        NSUInteger dh = colorTarget.height;
        ensureDepthTexture(dw, dh);
        if (!depthTex) return;

        float aspect = static_cast<float>(dw) / std::max(1.0f, static_cast<float>(dh));
        const auto &firstPass = passes.front();

        MTLRenderPassDescriptor *rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture = colorTarget;
        rp.colorAttachments[0].loadAction = MTLLoadActionClear;
        rp.colorAttachments[0].clearColor = MTLClearColorMake(firstPass.skyR, firstPass.skyG, firstPass.skyB, 1.0);
        rp.colorAttachments[0].storeAction = MTLStoreActionStore;
        rp.depthAttachment.texture = depthTex;
        rp.depthAttachment.loadAction = MTLLoadActionClear;
        rp.depthAttachment.clearDepth = 1.0;
        rp.depthAttachment.storeAction = MTLStoreActionDontCare;

        id<MTLRenderCommandEncoder> enc = [cmdBuf renderCommandEncoderWithDescriptor:rp];
        [enc setCullMode:MTLCullModeNone];
        [enc setViewport:MTLViewport{0, 0, static_cast<double>(dw), static_cast<double>(dh), 0.0, 1.0}];

        for (const auto &p : passes) {
            Mat4Col proj = buildMetalPerspective(p.fovDeg, aspect, p.nearZ, p.farZ);
            Mat4Col view = buildViewMatrix(p.camX, p.camY, p.camZ, p.yaw, p.pitch);
            Mat4Col vp = mulMat4(proj, view);

            for (int targetMode = 0; targetMode <= 2; ++targetMode) {
                if (targetMode == 2) {
                    [enc setRenderPipelineState:pipeBlend];
                    [enc setDepthStencilState:depthWriteOff];
                } else {
                    [enc setRenderPipelineState:pipeOpaque];
                    [enc setDepthStencilState:depthWriteOn];
                }
                for (const auto &dc : p.drawCmds) {
                    if (dc.passMode != targetMode) continue;
                    auto mit = meshCache.find(dc.meshId);
                    if (mit == meshCache.end() || !mit->second.vbuf || !mit->second.ibuf || mit->second.indexCount == 0) continue;

                    Mat4Col model = buildModelMatrix(dc.modelX, dc.modelY, dc.modelZ, dc.rotY, dc.scale, dc.rotX, dc.rotZ);
                    Mat4Col mvp = mulMat4(vp, model);
                    Metal3dUniforms u{};
                    std::memcpy(u.mvp, mvp.m, sizeof(u.mvp));
                    std::memcpy(u.model, model.m, sizeof(u.model));
                    u.camPosFogStart[0] = p.camX; u.camPosFogStart[1] = p.camY; u.camPosFogStart[2] = p.camZ; u.camPosFogStart[3] = p.fogStart;
                    u.fogColorEnd[0] = p.skyR; u.fogColorEnd[1] = p.skyG; u.fogColorEnd[2] = p.skyB; u.fogColorEnd[3] = p.fogEnd;
                    u.alphaCutout = (targetMode == 1) ? 1.0f : 0.0f;

                    id<MTLTexture> texObj = fallbackWhiteTex;
                    id<MTLSamplerState> samp = sampNearest;
                    auto tit = texCache.find(dc.texId);
                    if (tit != texCache.end() && tit->second.tex) {
                        texObj = tit->second.tex;
                        samp = tit->second.nearest ? sampNearest : sampLinear;
                    }
                    [enc setVertexBuffer:mit->second.vbuf offset:0 atIndex:0];
                    [enc setVertexBytes:&u length:sizeof(u) atIndex:1];
                    [enc setFragmentTexture:texObj atIndex:0];
                    [enc setFragmentSamplerState:samp atIndex:0];
                    [enc setFragmentBytes:&u length:sizeof(u) atIndex:1];
                    [enc drawIndexedPrimitives:MTLPrimitiveTypeTriangle
                                    indexCount:mit->second.indexCount
                                     indexType:MTLIndexTypeUInt32
                                   indexBuffer:mit->second.ibuf
                             indexBufferOffset:0];
                }
            }
        }
        [enc endEncoding];
    }

    void destroy() {
        for (auto &kv : texCache) MEME_APPLE_RELEASE(kv.second.tex);
        for (auto &kv : meshCache) {
            MEME_APPLE_RELEASE(kv.second.vbuf);
            MEME_APPLE_RELEASE(kv.second.ibuf);
        }
        texCache.clear();
        meshCache.clear();
        MEME_APPLE_RELEASE(depthTex);
        MEME_APPLE_RELEASE(fallbackWhiteTex);
        MEME_APPLE_RELEASE(sampNearest);
        MEME_APPLE_RELEASE(sampLinear);
        MEME_APPLE_RELEASE(depthWriteOn);
        MEME_APPLE_RELEASE(depthWriteOff);
        MEME_APPLE_RELEASE(pipeOpaque);
        MEME_APPLE_RELEASE(pipeBlend);
        depthTex = nil; fallbackWhiteTex = nil; sampNearest = nil; sampLinear = nil;
        depthWriteOn = nil; depthWriteOff = nil; pipeOpaque = nil; pipeBlend = nil;
    }
};

struct AppleActiveVoice {
    std::vector<int16_t> samples;
    int sampleRate = 22050;
    double pos = 0.0;
    double step = 1.0;
    double volume = 1.0;
};

class AppleAudioMixer {
public:
    static AppleAudioMixer &shared() {
        static AppleAudioMixer inst;
        return inst;
    }

    static constexpr int kOutRate = 44100;
    static constexpr int kBufFrames = 1024;
    AudioComponentInstance audioUnit = nullptr;
    AudioQueueRef queue = nullptr;
    AudioQueueBufferRef bufs[3] = {nullptr, nullptr, nullptr};
    std::mutex mu;
    std::mutex initMu;
    std::vector<AppleActiveVoice> voices;
    std::atomic<bool> started{false};
    std::atomic<bool> usingAudioUnit{false};

    void mixFloatBlock(float *outL, float *outR, int frames) {
        std::memset(outL, 0, static_cast<size_t>(frames) * sizeof(float));
        if (outR) std::memset(outR, 0, static_cast<size_t>(frames) * sizeof(float));
        {
            std::lock_guard<std::mutex> lk(mu);
            for (size_t vi = 0; vi < voices.size();) {
                auto &v = voices[vi];
                size_t len = v.samples.size();
                if (len == 0 || v.pos >= static_cast<double>(len)) {
                    voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                    continue;
                }
                const double fadeIn = std::min(64.0, len * 0.15);
                const double fadeOut = std::min(96.0, len * 0.25);
                for (int i = 0; i < frames && v.pos < static_cast<double>(len); ++i) {
                    size_t idx0 = static_cast<size_t>(v.pos);
                    size_t idx1 = (idx0 + 1 < len) ? (idx0 + 1) : idx0;
                    double frac = v.pos - static_cast<double>(idx0);
                    double raw = static_cast<double>(v.samples[idx0]) * (1.0 - frac) +
                                 static_cast<double>(v.samples[idx1]) * frac;
                    double env = 1.0;
                    if (v.pos < fadeIn && fadeIn > 1.0) env = v.pos / fadeIn;
                    double rem = static_cast<double>(len) - 1.0 - v.pos;
                    if (rem < fadeOut && fadeOut > 1.0) env = std::min(env, std::max(0.0, rem / fadeOut));
                    float s = static_cast<float>((raw / 32768.0) * v.volume * env);
                    outL[i] += s;
                    if (outR) outR[i] += s;
                    v.pos += v.step;
                }
                if (v.pos >= static_cast<double>(len)) {
                    voices.erase(voices.begin() + static_cast<ptrdiff_t>(vi));
                } else {
                    ++vi;
                }
            }
        }
        // Soft limiter prevents digital clipping distortion across overlapping SFX & music
        for (int i = 0; i < frames; ++i) {
            outL[i] = std::tanh(outL[i] * 0.95f);
            if (outR) outR[i] = std::tanh(outR[i] * 0.95f);
        }
    }

    static OSStatus auRenderCallback(void *inRefCon,
                                     AudioUnitRenderActionFlags *ioActionFlags,
                                     const AudioTimeStamp *inTimeStamp,
                                     UInt32 inBusNumber,
                                     UInt32 inNumberFrames,
                                     AudioBufferList *ioData) {
        (void)ioActionFlags;
        (void)inTimeStamp;
        (void)inBusNumber;
        auto *self = static_cast<AppleAudioMixer *>(inRefCon);
        if (!self || !ioData || ioData->mNumberBuffers == 0) return noErr;
        float *bufL = static_cast<float *>(ioData->mBuffers[0].mData);
        float *bufR = (ioData->mNumberBuffers > 1) ? static_cast<float *>(ioData->mBuffers[1].mData) : nullptr;
        if (!bufL) return noErr;
        if (ioData->mBuffers[0].mNumberChannels == 2 && !bufR) {
            // Interleaved stereo fallback if host expects 1 buffer x 2ch
            std::vector<float> tmp(inNumberFrames, 0.0f);
            self->mixFloatBlock(tmp.data(), nullptr, static_cast<int>(inNumberFrames));
            for (UInt32 i = 0; i < inNumberFrames; ++i) {
                bufL[i * 2] = tmp[i];
                bufL[i * 2 + 1] = tmp[i];
            }
        } else {
            self->mixFloatBlock(bufL, bufR, static_cast<int>(inNumberFrames));
        }
        return noErr;
    }

    static void aqCallback(void *userData, AudioQueueRef aq, AudioQueueBufferRef buf) {
        auto *self = static_cast<AppleAudioMixer *>(userData);
        if (!self || !buf) return;
        int16_t *out = static_cast<int16_t *>(buf->mAudioData);
        float tmp[kBufFrames];
        self->mixFloatBlock(tmp, nullptr, kBufFrames);
        for (int i = 0; i < kBufFrames; ++i) {
            out[i] = static_cast<int16_t>(std::clamp(tmp[i] * 32000.0f, -32767.0f, 32767.0f));
        }
        buf->mAudioDataByteSize = static_cast<UInt32>(kBufFrames * sizeof(int16_t));
        AudioQueueEnqueueBuffer(aq, buf, 0, nullptr);
    }

    void ensureStarted() {
        if (started.load(std::memory_order_acquire)) {
            if (!usingAudioUnit.load(std::memory_order_relaxed) && queue) {
                UInt32 isRunning = 0;
                UInt32 propSz = sizeof(isRunning);
                if (AudioQueueGetProperty(queue, kAudioQueueProperty_IsRunning, &isRunning, &propSz) == noErr && !isRunning) {
                    AudioQueueSetParameter(queue, kAudioQueueParam_Volume, 1.0f);
                    AudioQueueStart(queue, nullptr);
                }
            }
            return;
        }
        std::lock_guard<std::mutex> ilk(initMu);
        if (started.load(std::memory_order_relaxed)) return;

        // Primary low-latency CoreAudio AudioUnit output (zero CFRunLoop dependency)
        AudioComponentDescription desc{};
        desc.componentType = kAudioUnitType_Output;
#if defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE
        desc.componentSubType = kAudioUnitSubType_RemoteIO;
#else
        desc.componentSubType = kAudioUnitSubType_DefaultOutput;
#endif
        desc.componentManufacturer = kAudioUnitManufacturer_Apple;
        AudioComponent comp = AudioComponentFindNext(nullptr, &desc);
        if (comp && AudioComponentInstanceNew(comp, &audioUnit) == noErr && audioUnit) {
            AudioStreamBasicDescription auFmt{};
            auFmt.mSampleRate = static_cast<Float64>(kOutRate);
            auFmt.mFormatID = kAudioFormatLinearPCM;
            auFmt.mFormatFlags = kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagIsNonInterleaved;
            auFmt.mBytesPerPacket = sizeof(float);
            auFmt.mFramesPerPacket = 1;
            auFmt.mBytesPerFrame = sizeof(float);
            auFmt.mChannelsPerFrame = 2;
            auFmt.mBitsPerChannel = 32;
            AudioUnitSetProperty(audioUnit, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &auFmt, sizeof(auFmt));
            AURenderCallbackStruct cb{};
            cb.inputProc = auRenderCallback;
            cb.inputProcRefCon = this;
            AudioUnitSetProperty(audioUnit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &cb, sizeof(cb));
            if (AudioUnitInitialize(audioUnit) == noErr && AudioOutputUnitStart(audioUnit) == noErr) {
                usingAudioUnit.store(true, std::memory_order_release);
                started.store(true, std::memory_order_release);
                return;
            }
            AudioComponentInstanceDispose(audioUnit);
            audioUnit = nullptr;
        }

        // Fallback to AudioQueue if AudioUnit unavailable
        AudioStreamBasicDescription fmt{};
        fmt.mSampleRate = static_cast<Float64>(kOutRate);
        fmt.mFormatID = kAudioFormatLinearPCM;
        fmt.mFormatFlags = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked;
        fmt.mBytesPerPacket = sizeof(int16_t);
        fmt.mFramesPerPacket = 1;
        fmt.mBytesPerFrame = sizeof(int16_t);
        fmt.mChannelsPerFrame = 1;
        fmt.mBitsPerChannel = 16;
        if (AudioQueueNewOutput(&fmt, aqCallback, this, nullptr, nullptr, 0, &queue) != noErr || !queue) {
            return;
        }
        for (int i = 0; i < 3; ++i) {
            AudioQueueAllocateBuffer(queue, kBufFrames * sizeof(int16_t), &bufs[i]);
            aqCallback(this, queue, bufs[i]);
        }
        AudioQueueSetParameter(queue, kAudioQueueParam_Volume, 1.0f);
        AudioQueueStart(queue, nullptr);
        started.store(true, std::memory_order_release);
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
        if (!started.load(std::memory_order_acquire)) return false;
        AppleActiveVoice v;
        v.samples = std::move(copy.samples);
        v.sampleRate = copy.sampleRate;
        v.pos = 0.0;
        v.step = std::clamp(pitch, 0.1, 4.0) * (static_cast<double>(std::max(1000, copy.sampleRate)) / static_cast<double>(kOutRate));
        v.volume = std::clamp(volume, 0.0, 2.0);
        std::lock_guard<std::mutex> lk(mu);
        if (voices.size() >= 32) {
            voices.erase(voices.begin());
        }
        voices.push_back(std::move(v));
        return true;
    }
};

inline void installAudioHook() {
    if (!MemeNative::hooks().playPcm) {
        MemeNative::hooks().playPcm = [](int soundId, double volume, double pitch) -> bool {
            return AppleAudioMixer::shared().enqueueVoice(soundId, volume, pitch);
        };
    }
}

inline void pollGamepads(MemeUI::UiSession &session) {
    NSArray<GCController *> *ctrls = [GCController controllers];
    if (!ctrls || ctrls.count == 0) {
        session.input.gamepads.clear();
        return;
    }
    session.input.gamepads.clear();
    int64_t idx = 0;
    for (GCController *c in ctrls) {
        MemeUI::UiInputState::GamepadState gp;
        gp.id = idx++;
        gp.connected = true;
        GCExtendedGamepad *eg = c.extendedGamepad;
        if (eg) {
            gp.axes = {
                static_cast<double>(eg.leftThumbstick.xAxis.value),
                static_cast<double>(-eg.leftThumbstick.yAxis.value),
                static_cast<double>(eg.rightThumbstick.xAxis.value),
                static_cast<double>(-eg.rightThumbstick.yAxis.value),
                static_cast<double>(eg.leftTrigger.value),
                static_cast<double>(eg.rightTrigger.value)
            };
            gp.buttons = {
                eg.buttonA.pressed ? true : false,
                eg.buttonB.pressed ? true : false,
                eg.buttonX.pressed ? true : false,
                eg.buttonY.pressed ? true : false,
                eg.leftShoulder.pressed ? true : false,
                eg.rightShoulder.pressed ? true : false,
                eg.dpad.up.pressed ? true : false,
                eg.dpad.down.pressed ? true : false,
                eg.dpad.left.pressed ? true : false,
                eg.dpad.right.pressed ? true : false
            };
        }
        session.input.gamepads.push_back(std::move(gp));
    }
}

} // namespace MemeAppleHost

#endif
