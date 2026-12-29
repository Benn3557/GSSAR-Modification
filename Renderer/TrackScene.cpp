#include "Backend/TrackScene.hpp"

#include "Backend/Surfaces.hpp"
#include "BridgeCapture.hpp"
#include "Backend/Ps3Edge.hpp"

#include "SeEditor/Forest/ForestTypes.hpp"
#include "SeEditor/LogicLoader.hpp"
#include "SeEditor/NavigationLoader.hpp"
#include "SeEditor/SifParser.hpp"
#include "SeEditor/XpacUnpacker.hpp"
#include "SlLib/Filesystem/SsrPackFile.hpp"
#include "SlLib/Math/Vector.hpp"
#include "SlLib/Resources/Database/SlPlatform.hpp"
#include "SlLib/Serialization/ResourceLoadContext.hpp"
#include "SlLib/Utilities/DdsUtil.hpp"
#include "SlLib/Utilities/SlUtil.hpp"

#include <algorithm>
#include <set>
#include <cstdlib>
#include <fstream>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <span>
#include <map>
#include <unordered_map>

namespace GSSAR::Backend {

namespace {

using SeEditor::SifChunkInfo;
using SlLib::Math::Matrix4x4;
using SlLib::Math::Vector4;

constexpr std::uint32_t MakeTypeCode(char a, char b, char c, char d)
{
    return static_cast<std::uint32_t>(static_cast<unsigned char>(a)) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(b)) << 8) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(c)) << 16) |
           (static_cast<std::uint32_t>(static_cast<unsigned char>(d)) << 24);
}

std::string EntryPath(std::string const& trackFile, char const* ext)
{
    // a bare name is a track under Resource/Tracks/; anything with a folder is a full entry path (racers etc.)
    return (trackFile.find('/') == std::string::npos ? "Resource/Tracks/" + trackFile : trackFile) + ext;
}

float HalfToFloat(std::uint16_t h)
{
    std::uint32_t sign = (h >> 15) & 1u;
    std::uint32_t exp = (h >> 10) & 0x1Fu;
    std::uint32_t man = h & 0x3FFu;
    float v;
    if (exp == 0)
        v = std::ldexp(static_cast<float>(man), -24);
    else if (exp == 31)
        v = man ? NAN : INFINITY;
    else
        v = std::ldexp(static_cast<float>(man | 0x400u), static_cast<int>(exp) - 25);
    return sign ? -v : v;
}

struct ForestVertex
{
    Vec3 Pos{};
    Vec3 Normal{0.0f, 1.0f, 0.0f};
    float U = 0.0f, V = 0.0f, U2 = 0.0f, V2 = 0.0f;
    std::array<int, 4> Bones{0, 0, 0, 0};
    std::array<float, 4> Weights{1.0f, 0.0f, 0.0f, 0.0f};
    bool HasWeights = false;
    bool HasBones = false;
};

std::vector<ForestVertex> DecodeVertices(SeEditor::Forest::SuRenderVertexStream const& stream)
{
    using SeEditor::Forest::D3DDeclType;
    using SeEditor::Forest::D3DDeclUsage;
    std::vector<ForestVertex> verts;
    if (stream.VertexCount <= 0 || stream.VertexStride <= 0 || stream.Stream.empty())
        return verts;

    auto const& d = stream.Stream;
    auto f32 = [&](std::size_t o) {
        float v = 0.0f;
        if (o + 4 <= d.size()) std::memcpy(&v, d.data() + o, 4);
        return v;
    };
    auto u16 = [&](std::size_t o) -> std::uint16_t {
        return o + 2 <= d.size() ? static_cast<std::uint16_t>(d[o] | (d[o + 1] << 8)) : 0;
    };
    auto s16 = [&](std::size_t o) { return static_cast<std::int16_t>(u16(o)); };

    verts.resize(static_cast<std::size_t>(stream.VertexCount));
    for (int i = 0; i < stream.VertexCount; ++i)
    {
        std::size_t base = static_cast<std::size_t>(i) * static_cast<std::size_t>(stream.VertexStride);
        ForestVertex v;
        for (auto const& attr : stream.AttributeStreamsInfo)
        {
            // Stream 1: positions kept apart from the rest (faces - anything with morph targets). ExtraStream holds per
            // vertex the position followed by one float3 per morph target (NumExtraStreams).
            if (attr.Stream == 1 && attr.Usage == D3DDeclUsage::Position && attr.Type == D3DDeclType::Float3)
            {
                std::size_t blocks = static_cast<std::size_t>(std::max(0, stream.NumExtraStreams)) + 1; // per vertex: position, then one per morph target
                std::size_t p = static_cast<std::size_t>(i) * 12u * blocks + static_cast<std::size_t>(attr.Offset);
                auto const& x = stream.ExtraStream;
                if (p + 12 <= x.size())
                {
                    float xyz[3];
                    std::memcpy(xyz, x.data() + p, 12);
                    v.Pos = {xyz[0], xyz[1], xyz[2]};
                }
                continue;
            }
            if (attr.Stream != 0)
                continue;
            std::size_t off = base + static_cast<std::size_t>(attr.Offset);
            if (attr.Usage == D3DDeclUsage::Position)
            {
                std::size_t p = off + (stream.StreamBias != 0 ? static_cast<std::size_t>(stream.StreamBias) : 0u);
                if (attr.Type == D3DDeclType::Float3 || attr.Type == D3DDeclType::Float4)
                    v.Pos = {f32(p), f32(p + 4), f32(p + 8)};
            }
            else if (attr.Usage == D3DDeclUsage::Normal)
            {
                if (attr.Type == D3DDeclType::Float3)
                    v.Normal = {f32(off), f32(off + 4), f32(off + 8)};
                else if (attr.Type == D3DDeclType::Float16x4)
                    v.Normal = {HalfToFloat(u16(off)), HalfToFloat(u16(off + 2)), HalfToFloat(u16(off + 4))};
                else if (attr.Type == D3DDeclType::Short4N)
                    v.Normal = {s16(off) / 32767.0f, s16(off + 2) / 32767.0f, s16(off + 4) / 32767.0f};
            }
            else if (attr.Usage == D3DDeclUsage::BlendWeight)
            {
                v.HasWeights = true;
                if (attr.Type == D3DDeclType::Float4) v.Weights = {f32(off), f32(off + 4), f32(off + 8), f32(off + 12)};
                else if (attr.Type == D3DDeclType::Float3) { v.Weights = {f32(off), f32(off + 4), f32(off + 8), 0.0f}; v.Weights[3] = std::max(0.0f, 1.0f - v.Weights[0] - v.Weights[1] - v.Weights[2]); }
                else if (attr.Type == D3DDeclType::Float2) v.Weights = {f32(off), f32(off + 4), 0.0f, 0.0f};
                else if (attr.Type == D3DDeclType::Float1) v.Weights = {f32(off), 0.0f, 0.0f, 0.0f};
                else if (attr.Type == D3DDeclType::UByte4N || attr.Type == D3DDeclType::D3DColor)
                    v.Weights = {d[off] / 255.0f, d[off + 1] / 255.0f, d[off + 2] / 255.0f, d[off + 3] / 255.0f};
                else if (attr.Type == D3DDeclType::Short4N) v.Weights = {s16(off) / 32767.0f, s16(off + 2) / 32767.0f, s16(off + 4) / 32767.0f, s16(off + 6) / 32767.0f};
                else v.HasWeights = false;
            }
            else if (attr.Usage == D3DDeclUsage::BlendIndices)
            {
                v.HasBones = true;
                if (off + 4 <= d.size() && (attr.Type == D3DDeclType::UByte4 || attr.Type == D3DDeclType::UByte4N || attr.Type == D3DDeclType::D3DColor))
                    v.Bones = {d[off], d[off + 1], d[off + 2], d[off + 3]};
                else if (attr.Type == D3DDeclType::Short4) v.Bones = {s16(off), s16(off + 2), s16(off + 4), s16(off + 6)};
                else if (attr.Type == D3DDeclType::Short2) v.Bones = {s16(off), s16(off + 2), 0, 0};
                else if (attr.Type == D3DDeclType::Float4) v.Bones = {static_cast<int>(f32(off)), static_cast<int>(f32(off + 4)), static_cast<int>(f32(off + 8)), static_cast<int>(f32(off + 12))};
                else v.HasBones = false;
            }
            else if (attr.Usage == D3DDeclUsage::TexCoord && attr.UsageIndex == 0)
            {
                if (attr.Type == D3DDeclType::Float2 || attr.Type == D3DDeclType::Float4 || attr.Type == D3DDeclType::Float3) { v.U = f32(off); v.V = f32(off + 4); }
                else if (attr.Type == D3DDeclType::Float16x2 || attr.Type == D3DDeclType::Float16x4) { v.U = HalfToFloat(u16(off)); v.V = HalfToFloat(u16(off + 2)); }
                else if (attr.Type == D3DDeclType::Short2N) { v.U = s16(off) / 32767.0f; v.V = s16(off + 2) / 32767.0f; }
                if (attr.Type == D3DDeclType::Float16x4) { v.U2 = HalfToFloat(u16(off+4)); v.V2 = HalfToFloat(u16(off+6)); }
                if (attr.Type == D3DDeclType::Float4) { v.U2=f32(off+8); v.V2=f32(off+12); }
            }
        }
        verts[static_cast<std::size_t>(i)] = v;
    }
    return verts;
}

// Same index-format detection / strip handling as the CppSLib forest exporter.
std::vector<std::uint32_t> BuildTriangleIndices(SeEditor::Forest::SuRenderPrimitive const& prim, std::size_t vertexLimit)
{
    std::size_t available = prim.IndexData.size() / 2;
    std::size_t indexCount = available;
    if (prim.NumIndices > 0)
        indexCount = std::min<std::size_t>(static_cast<std::size_t>(prim.NumIndices), available);
    if (indexCount == 0)
        return {};

    struct Mode { bool Use32 = false, Swap = false; std::size_t Count = 0, Droppable = 0; };
    auto read16 = [&](std::size_t i, bool swap) -> std::uint32_t {
        std::uint16_t a = prim.IndexData[i * 2], b = prim.IndexData[i * 2 + 1];
        return swap ? static_cast<std::uint16_t>((a << 8) | b) : static_cast<std::uint16_t>(a | (b << 8));
    };
    auto read32 = [&](std::size_t i, bool swap) -> std::uint32_t {
        std::size_t o = i * 4;
        std::uint32_t v = prim.IndexData[o] | (prim.IndexData[o + 1] << 8) | (prim.IndexData[o + 2] << 16) |
                          (static_cast<std::uint32_t>(prim.IndexData[o + 3]) << 24);
        if (swap)
            v = ((v & 0xFFu) << 24) | ((v & 0xFF00u) << 8) | ((v & 0xFF0000u) >> 8) | ((v & 0xFF000000u) >> 24);
        return v;
    };
    auto eval = [&](bool use32, bool swap) {
        Mode m;
        m.Use32 = use32;
        m.Swap = swap;
        if (!use32)
            m.Count = indexCount;
        else
        {
            if (prim.IndexData.size() % 4 != 0)
                return m;
            m.Count = prim.IndexData.size() / 4;
            if (prim.NumIndices > 0)
                m.Count = std::min<std::size_t>(m.Count, static_cast<std::size_t>(prim.NumIndices));
        }
        std::uint32_t restart = use32 ? 0xFFFFFFFFu : 0xFFFFu;
        for (std::size_t i = 0; i < m.Count; ++i)
        {
            std::uint32_t idx = use32 ? read32(i, swap) : read16(i, swap);
            if (idx != restart && idx >= vertexLimit)
                ++m.Droppable;
        }
        return m;
    };
    Mode best = eval(false, false);
    for (Mode const& m : {eval(false, true), eval(true, false), eval(true, true)})
        if (m.Count > 0 && m.Droppable < best.Droppable)
            best = m;

    std::uint32_t restart = best.Use32 ? 0xFFFFFFFFu : 0xFFFFu;
    std::vector<std::uint32_t> raw;
    raw.reserve(best.Count);
    std::size_t restarts = 0;
    for (std::size_t i = 0; i < best.Count; ++i)
    {
        std::uint32_t idx = best.Use32 ? read32(i, best.Swap) : read16(i, best.Swap);
        if (idx == restart)
        {
            ++restarts;
            raw.push_back(idx);
        }
        else if (idx < vertexLimit)
            raw.push_back(idx);
    }

    int type = prim.Unknown_0x9c;
    bool strip = type == 5 || (type != 4 && restarts > 0);
    std::vector<std::uint32_t> out;
    out.reserve(raw.size());
    if (!strip)
    {
        for (std::uint32_t idx : raw)
            if (idx != restart)
                out.push_back(idx);
        out.resize(out.size() / 3 * 3);
        return out;
    }
    bool have0 = false, have1 = false, flip = false;
    std::uint32_t i0 = 0, i1 = 0;
    for (std::uint32_t idx : raw)
    {
        if (idx == restart) { have0 = have1 = flip = false; continue; }
        if (!have0) { i0 = idx; have0 = true; continue; }
        if (!have1) { i1 = idx; have1 = true; continue; }
        if (i0 != i1 && i1 != idx && i0 != idx)
        {
            if (flip) { out.push_back(i1); out.push_back(i0); out.push_back(idx); }
            else { out.push_back(i0); out.push_back(i1); out.push_back(idx); }
        }
        i0 = i1;
        i1 = idx;
        flip = !flip;
    }
    return out;
}

Matrix4x4 BuildLocalMatrix(Vector4 t, Vector4 r, Vector4 s)
{
    auto safe = [](float v, float fb) { return std::isfinite(v) ? v : fb; };
    auto nz = [](float v) { return std::abs(v) < 1e-4f ? 1.0f : v; };
    t = {safe(t.X, 0), safe(t.Y, 0), safe(t.Z, 0), 0};
    s = {safe(nz(s.X), 1), safe(nz(s.Y), 1), safe(nz(s.Z), 1), 1};
    SlLib::Math::Quaternion q{r.X, r.Y, r.Z, r.W};
    float len = std::sqrt(q.X * q.X + q.Y * q.Y + q.Z * q.Z + q.W * q.W);
    if (!std::isfinite(len) || len < 1e-6f)
        q = {0, 0, 0, 1};
    else
        q = q * (1.0f / len);
    Matrix4x4 rot = SlLib::Math::CreateFromQuaternion(q);
    Matrix4x4 scale{};
    scale(0, 0) = s.X;
    scale(1, 1) = s.Y;
    scale(2, 2) = s.Z;
    scale(3, 3) = 1.0f;
    Matrix4x4 local = SlLib::Math::Multiply(rot, scale);
    local(0, 3) = t.X;
    local(1, 3) = t.Y;
    local(2, 3) = t.Z;
    local(3, 3) = 1.0f;
    return local;
}

bool IsDegenerate(Vec3 const& a, Vec3 const& b, Vec3 const& c)
{
    float ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
    float vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
    float cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
    return cx * cx + cy * cy + cz * cz < 1e-12f;
}

bool ParseCollision(SifChunkInfo const& chunk, TrackScene& scene, std::string& error)
{
    auto const& data = chunk.Data;
    bool be = chunk.BigEndian;
    auto r32 = [&](std::size_t o) -> std::uint32_t {
        if (o + 4 > data.size()) return 0;
        return be ? (static_cast<std::uint32_t>(data[o]) << 24) | (data[o + 1] << 16) | (data[o + 2] << 8) | data[o + 3]
                  : static_cast<std::uint32_t>(data[o]) | (data[o + 1] << 8) | (data[o + 2] << 16) |
                        (static_cast<std::uint32_t>(data[o + 3]) << 24);
    };
    auto r16 = [&](std::size_t o) -> std::uint16_t {
        if (o + 2 > data.size()) return 0;
        return be ? static_cast<std::uint16_t>((data[o] << 8) | data[o + 1])
                  : static_cast<std::uint16_t>(data[o] | (data[o + 1] << 8));
    };
    auto rf = [&](std::size_t o) { std::uint32_t b = r32(o); float v; std::memcpy(&v, &b, 4); return v; };
    if (data.size() < 0x48) { error = "COLI chunk too small"; return false; }
    std::uint32_t nv = r32(0x8), nt = r32(0xC), vp = r32(0x30), tp = r32(0x34);
    if (!vp || !tp || vp + nv * 0x10ull > data.size() || tp + nt * 0x0Cull > data.size())
    {
        error = "COLI pointers outside chunk";
        return false;
    }
    std::vector<Vec3> verts(nv);
    for (std::size_t i = 0; i < nv; ++i)
        verts[i] = {rf(vp + i * 0x10), rf(vp + i * 0x10 + 4), rf(vp + i * 0x10 + 8)};
    scene.Collision.reserve(static_cast<std::size_t>(nt) * 9);
    for (std::size_t i = 0; i < nt; ++i)
    {
        std::uint16_t a = r16(tp + i * 0xC), b = r16(tp + i * 0xC + 2), c = r16(tp + i * 0xC + 4);
        std::uint32_t surface = r32(tp + i * 0xC + 8);
        if (a >= nv || b >= nv || c >= nv || IsDegenerate(verts[a], verts[b], verts[c]))
            continue;
        scene.CollisionSurface.push_back(surface);
        ++scene.SurfaceCategoryCounts[static_cast<std::size_t>(CategoryOf(surface))];
        for (auto const* v : {&verts[a], &verts[b], &verts[c]})
        {
            scene.Collision.insert(scene.Collision.end(), v->begin(), v->end());
            scene.IncludeBounds(*v);
        }
    }
    return true;
}

// Type 4 (PC) sampler - format worked out from the SS Easy data (2026-09-29), see notes/STATE_2026-09-29_gssar_anim.md:
//   masks: 4 bits per bone (1 = translation, 2 = rotation, 4 = scale, 8 = visibility), then 4 per UV bone, 1 per float stream
//   streams: per channel [end frame, key count, key frame 1..n]
//   floats per channel: start value (T/S 3, R 4) followed per key by [tangent out, tangent in, value] -> cubic Hermite from the
//   previous key frame (first segment starts at frame 0). Visibility has keys but no floats: it toggles at every key frame.
// Types 6..10 (racers, characters) are type 4 with quantized values - worked out from SonicCar (2026-09-29):
//   record: header (type, frames, bones, uv bones, float streams), param data pointer, masks (as type 4), then the key
//   streams per channel [end frame, key count, key frame 1..n] (u16; u8 for types 7 / 10)
//   param data per channel (visibility has none): float min, float delta, then the channel's type 4 values quantized
//   (u16 for 6 / 7, u8 for 9 / 10, f32 for 8) as min + q / qmax * delta, padded to 4 bytes.
// Fills Masks / Streams / Floats like the type 4 loader does, dequantized; false when the layout does not add up.
bool ReadQuantizedAnim(AnimClip& clip, std::uint8_t const* data, std::size_t size, std::size_t rec, std::uint8_t const* param,
                       std::size_t paramSize, int rotDim, std::string& note, size_t& used)
{
    auto u32 = [&](std::uint8_t const* p) { return static_cast<std::uint32_t>(p[0]) | (p[1] << 8) | (p[2] << 16) | (static_cast<std::uint32_t>(p[3]) << 24); };
    auto f32 = [&](std::uint8_t const* p) { std::uint32_t b = u32(p); float v; std::memcpy(&v, &b, 4); return v; };
    int keySize = clip.Type == 7 || clip.Type == 10 ? 1 : 2;
    int valueSize = clip.Type == 8 ? 4 : clip.Type == 9 || clip.Type == 10 ? 1 : 2;
    std::size_t bits = static_cast<std::size_t>(clip.Bones + clip.UvBones) * 4 + static_cast<std::size_t>(clip.FloatStreams);
    std::size_t maskWords = (bits + 31) / 32;
    std::size_t at = rec + 0x18;
    if (!data || at + maskWords * 4 > size || !param)
    {
        note = "record outside the chunk";
        return false;
    }
    clip.Masks.clear();
    clip.Streams.clear();
    clip.Floats.clear();
    for (std::size_t i = 0; i < maskWords; ++i)
        clip.Masks.push_back(u32(data + at + i * 4));
    at += maskWords * 4;
    auto key = [&](std::size_t& o) -> int {
        if (o + static_cast<std::size_t>(keySize) > size) return -1;
        int v = keySize == 1 ? data[o] : static_cast<int>(data[o] | (data[o + 1] << 8));
        o += static_cast<std::size_t>(keySize);
        return v;
    };
    std::size_t po = 0;
    for (int b = 0; b < clip.Bones; ++b)
    {
        std::uint32_t nibble = (clip.Masks[static_cast<std::size_t>(b) / 8] >> ((b % 8) * 4)) & 0xF;
        for (int ch = 0; ch < 4; ++ch)
        {
            if (!(nibble & (1u << ch)))
                continue;
            int end = key(at), count = key(at);
            if (end < 0 || count < 0 || count > 4096)
            {
                note = "key streams end early";
                return false;
            }
            clip.Streams.push_back(static_cast<std::int16_t>(end));
            clip.Streams.push_back(static_cast<std::int16_t>(count));
            for (int i = 0; i < count; ++i)
                clip.Streams.push_back(static_cast<std::int16_t>(key(at)));
            if (ch == 3)
                continue;
            int dim = ch == 1 ? rotDim : 3;
            std::size_t values = static_cast<std::size_t>(dim) * (1 + 3 * static_cast<std::size_t>(count));
            if (po + 8 + values * static_cast<std::size_t>(valueSize) > paramSize)
            {
                note = "param data ends early";
                return false;
            }
            float lo = f32(param + po), delta = f32(param + po + 4);
            if (!std::isfinite(lo) || !std::isfinite(delta) || delta < 0.0f || std::abs(lo) > 1e6f || delta > 1e6f ||
                (ch == 1 && (lo < -64.0f || lo + delta > 64.0f))) // rotation values and their tangents
            {
                note = "implausible quantization range (bone " + std::to_string(b) + " channel " + std::to_string(ch) + ": " + std::to_string(lo) + " / " + std::to_string(delta) + " at " + std::to_string(po) + ")";
                return false;
            }
            po += 8;
            for (std::size_t i = 0; i < values; ++i)
            {
                std::uint8_t const* p = param + po + i * static_cast<std::size_t>(valueSize);
                float v = valueSize == 4 ? f32(p) : valueSize == 2 ? lo + static_cast<float>(p[0] | (p[1] << 8)) / 65535.0f * delta
                                                                    : lo + static_cast<float>(p[0]) / 255.0f * delta;
                clip.Floats.push_back(v);
            }
            po += values * static_cast<std::size_t>(valueSize);
            po = (po + 3) & ~static_cast<std::size_t>(3);
        }
    }
    used=po;
    return true;
}

// rotDim: floats per rotation value - 4 (xyzw) for type 4, 3 (xyz, w rebuilt) where a quantized clip stores only xyz.
// PC type 1 stores a cubic coefficient vector per component and key interval.
bool DecodeCubicCurves(AnimClip& a)
{
    if(a.Bones<=0 || a.Bones>256 || a.Frames<=0 || a.Frames>20000 ||
       a.BindTrs.size()<10ull*a.Bones || a.Masks.size()*8<a.Bones) return false;
    size_t si=0, vi=0, stride=10ull*a.Bones;
    a.Samples.resize(stride*a.Frames);
    for(int f=0;f<a.Frames;++f) std::copy_n(a.BindTrs.begin(),stride,a.Samples.begin()+stride*f);
    for(int b=0;b<a.Bones;++b){
        unsigned mask=(a.Masks[b/8]>>(4*(b%8)))&15;
        if(mask&8)return false;
        for(int ch=0;ch<3;++ch){
            if(!(mask&(1u<<ch)))continue;
            if(si+2>a.Streams.size())return false;
            int count=a.Streams[si+1],dim=ch==1?4:3;
            si+=2;
            if(count<=0 || si+count>a.Streams.size() || vi+4ull*count*dim>a.Vectors.size())return false;
            int k=0;
            for(int f=0;f<a.Frames;++f){
                while(k+1<count && f>a.Streams[si+k])++k;
                int start=k?a.Streams[si+k-1]:0,end=a.Streams[si+k];
                if(end<start)return false;
                float t=std::clamp(float(f-start)/std::max(1,end-start),0.f,1.f);
                auto dst=&a.Samples[f*stride+b*10+(ch==0?0:ch==1?3:7)];
                float norm=0;
                for(int c=0;c<dim;++c){
                    auto p=&a.Vectors[vi+4*(k*dim+c)];
                    dst[c]=((p[0]*t+p[1])*t+p[2])*t+p[3];
                    if(!std::isfinite(dst[c]))return false;
                    norm+=dst[c]*dst[c];
                }
                if(ch==1){
                    if(norm<1e-8f)return false;
                    for(int c=0;c<4;++c)dst[c]/=std::sqrt(norm);
                }
            }
            si+=count;vi+=4ull*count*dim;
        }
    }
    return vi>0;
}

bool DecodeType4(AnimClip& clip, std::string& note, int rotDim = 4)
{
    int bones = clip.Bones;
    std::size_t nb = static_cast<std::size_t>(bones);
    clip.Samples.assign(static_cast<std::size_t>(clip.Frames) * nb * 10, 0.0f);
    clip.Visible.assign(static_cast<std::size_t>(clip.Frames) * nb, 1);
    for (int f = 0; f < clip.Frames; ++f)
        for (std::size_t b = 0; b < nb; ++b)
            for (std::size_t k = 0; k < 10; ++k)
                clip.Samples[(static_cast<std::size_t>(f) * nb + b) * 10 + k] = (b * 10 + k < clip.BindTrs.size()) ? clip.BindTrs[b * 10 + k] : (k == 6 || k >= 7 ? 1.0f : 0.0f);

    std::size_t si = 0, fi = 0, mi = 0;
    std::uint32_t mask = mi < clip.Masks.size() ? clip.Masks[mi++] : 0u;
    int remaining = 8;
    auto hermite = [](float p0, float m0, float m1, float p1, float t) {
        float t2 = t * t, t3 = t2 * t;
        return (2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0 + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1;
    };
    for (int b = 0; b < bones; ++b)
    {
        for (int ch = 0; ch < 4; ++ch)
        {
            if (!(mask & (1u << ch)))
                continue;
            if (si + 2 > clip.Streams.size())
            {
                note = "key headers end early";
                return false;
            }
            int count = clip.Streams[si + 1];
            std::vector<int> keys;
            for (int i = 0; i < count && si + 2 + static_cast<std::size_t>(i) < clip.Streams.size(); ++i)
                keys.push_back(clip.Streams[si + 2 + static_cast<std::size_t>(i)]);
            si += 2 + static_cast<std::size_t>(count);
            if (ch == 3)
            {
                bool vis = true;
                std::size_t k = 0;
                for (int f = 0; f < clip.Frames; ++f)
                {
                    while (k < keys.size() && keys[k] <= f) { vis = !vis; ++k; }
                    clip.Visible[static_cast<std::size_t>(f) * nb + static_cast<std::size_t>(b)] = vis ? 1 : 0;
                }
                continue;
            }
            int dim = ch == 1 ? rotDim : 3;
            std::size_t need = static_cast<std::size_t>(dim) * (1 + 3 * static_cast<std::size_t>(count));
            if (fi + need > clip.Floats.size())
            {
                note = "key data ends early";
                return false;
            }
            float const* d = &clip.Floats[fi];
            fi += need;
            int slot = ch == 0 ? 0 : ch == 1 ? 3 : 7;
            for (int f = 0; f < clip.Frames; ++f)
            {
                int seg = 0;
                while (seg < count && keys[static_cast<std::size_t>(seg)] < f) ++seg;
                float out[4];
                if (seg >= count || count == 0)
                    for (int c = 0; c < dim; ++c) out[c] = count == 0 ? d[c] : d[dim + (count - 1) * dim * 3 + dim * 2 + c];
                else
                {
                    int f0 = seg == 0 ? 0 : keys[static_cast<std::size_t>(seg - 1)];
                    int f1 = keys[static_cast<std::size_t>(seg)];
                    float t = f1 > f0 ? static_cast<float>(f - f0) / static_cast<float>(f1 - f0) : 1.0f;
                    float const* p0 = seg == 0 ? d : d + dim + (seg - 1) * dim * 3 + dim * 2;
                    float const* key = d + dim + seg * dim * 3;
                    for (int c = 0; c < dim; ++c)
                        out[c] = hermite(p0[c], key[c], key[dim + c], key[dim * 2 + c], t);
                }
                int outDim = dim;
                if (ch == 1 && dim == 3)
                {
                    out[3] = std::sqrt(std::max(0.0f, 1.0f - out[0] * out[0] - out[1] * out[1] - out[2] * out[2]));
                    outDim = 4;
                }
                if (outDim == 4)
                {
                    float l = std::sqrt(out[0] * out[0] + out[1] * out[1] + out[2] * out[2] + out[3] * out[3]);
                    if (l > 1e-6f) for (float& v : out) v /= l;
                }
                float* dst = &clip.Samples[(static_cast<std::size_t>(f) * nb + static_cast<std::size_t>(b)) * 10 + static_cast<std::size_t>(slot)];
                for (int c = 0; c < outDim; ++c) dst[c] = out[c];
            }
        }
        mask >>= 4;
        if (--remaining == 0)
        {
            mask = mi < clip.Masks.size() ? clip.Masks[mi++] : 0u;
            remaining = 8;
        }
    }
    if (fi != clip.Floats.size() && clip.UvBones == 0 && clip.FloatStreams == 0)
        note = "decoded, but " + std::to_string(clip.Floats.size() - fi) + " floats left over";
    return true;
}

// PS3 skinned primitives: the bone indices in the vertex data are relative to the segment. Like Sony EDGE, every segment gets two
// ranges of the mesh's matrix palette (64 byte matrices), stored in the segment's slot table:
//   +0x50: byte size of the first range   +0x54: its byte offset in the palette
//   +0x5C: byte offset of the second range (it directly follows the first in the segment's matrix buffer)
// A local index l below the first range's matrix count n0 is palette entry o0 + l, any higher one is o1 + l - n0.
void ResolvePs3SkinPalette(std::span<const std::uint8_t> chunkData, std::vector<Ps3Segment> const& segments, std::vector<ForestVertex>& verts,
                           SeEditor::Forest::SuRenderMesh const& mesh, LogFn const& log)
{
    long M = static_cast<long>(mesh.BoneMatrixIndices.size());
    auto w32 = [&](std::size_t o) -> std::uint32_t {
        return o + 4 <= chunkData.size() ? (std::uint32_t(chunkData[o]) << 24) | (std::uint32_t(chunkData[o + 1]) << 16) | (std::uint32_t(chunkData[o + 2]) << 8) | chunkData[o + 3] : 0u;
    };
    for (auto const& seg : segments)
    {
        std::uint32_t size0 = w32(seg.Table + 0x50), off0 = w32(seg.Table + 0x54), off1 = w32(seg.Table + 0x5C);
        if ((size0 | off0 | off1) % 64 != 0)
        {
            if (std::getenv("GSSAR_SKINDBG"))
                log("[SkinPalette] segment at vertex " + std::to_string(seg.FirstVertex) + ": palette words not multiples of a matrix (" + std::to_string(size0) + " " + std::to_string(off0) + " " + std::to_string(off1) + ")");
            continue;
        }
        long n0 = size0 / 64, o0 = off0 / 64, o1 = off1 / 64;
        if (std::getenv("GSSAR_SKINDBG"))
            log("[SkinPalette] segment at vertex " + std::to_string(seg.FirstVertex) + ": first range " + std::to_string(n0) + " matrices from " + std::to_string(o0) + ", then from " + std::to_string(o1));
        for (std::uint32_t i = 0; i < seg.Vertices; ++i)
        {
            auto& v = verts[seg.FirstVertex + i];
            if (!v.HasWeights) continue;
            for (std::size_t k = 0; k < 4; ++k)
            {
                if (v.Weights[k] <= 0.0f) continue;
                long l = v.Bones[k];
                long e = l < n0 ? o0 + l : o1 + l - n0;
                v.Bones[k] = static_cast<int>(e >= 0 && e < M ? e : -1);
            }
        }
    }
}

void LoadForests(SifChunkInfo const& chunk, std::span<const std::uint8_t> gpu, TrackScene& scene, LogFn const& log)
{
    if (chunk.BigEndian)
        scene.Ps3 = true;
    std::vector<SlLib::Resources::Database::SlResourceRelocation> relocs;
    relocs.reserve(chunk.Relocations.size());
    for (auto o : chunk.Relocations)
        relocs.push_back({static_cast<int>(o), 0});
    SlLib::Serialization::ResourceLoadContext ctx(std::span<const std::uint8_t>(chunk.Data.data(), chunk.Data.size()),
                                                  gpu, std::move(relocs));
    SlLib::Resources::Database::SlPlatform win32("win32", false, false, 0);
    SlLib::Resources::Database::SlPlatform ps3("ps3", true, false, 0);
    ctx.Platform = chunk.BigEndian ? &ps3 : &win32;

    SeEditor::Forest::ForestLibrary library;
    std::uint32_t ps3Base = 0xFFFFFFFFu; // PS3: chunk offset the stream pointers are relative to (found from the first decodable primitive)
    int ps3SearchFails = 0;                // primitives tried while the base was still unknown
    try
    {
        library.Load(ctx);
    }
    catch (std::exception const& e)
    {
        log(std::string("[Scene] Forest chunk failed to load: ") + e.what());
        return;
    }

    for (auto const& entry : library.Forests)
    {
        if (!entry.Forest)
            continue;
        ForestGroup group;
        // PS3: stream pointers are relative to the start of this forest inside the chunk (same base the old exporter used)
        ps3Base = entry.DataOffset > 0 ? static_cast<std::uint32_t>(entry.DataOffset) : 0xFFFFFFFFu;
        ps3SearchFails = 0;
        std::uint32_t ps3GpuStart = entry.GpuOffset > 0 ? static_cast<std::uint32_t>(entry.GpuOffset) : 0u;
        int ps3GpuOk = 0, ps3GpuMiss = 0;
        int droppedNoVerts = 0, droppedNoIndices = 0, droppedNoStream = 0;
        group.Name = entry.Name.empty() ? "Forest" : entry.Name;
        group.Hash = entry.Hash;
        for (auto const& t : entry.Forest->Trees)
            group.TreeHashes.push_back(t ? t->Hash : 0);
        for (auto const& t : entry.Forest->Trees)
        {
            std::string n;
            if (t) for (auto const& b : t->Branches) if (b && b->Parent < 0) { n = b->Name; break; }
            group.TreeNameHashes.push_back(n.empty() ? 0 : SlLib::Utilities::sumoHash(n));
        }
        group.Mesh.Name = group.Name;
        group.Skeletons.resize(entry.Forest->Trees.size());
        group.SkinBinds.resize(entry.Forest->Trees.size());
        group.Lights.resize(entry.Forest->Trees.size());
        group.Cameras.resize(entry.Forest->Trees.size());

        int treeIndex = -1;
        for (auto const& tree : entry.Forest->Trees)
        {
            ++treeIndex;
            if (!tree)
                continue;
            ++group.Trees;
            {
                auto& sk = group.Skeletons[static_cast<std::size_t>(treeIndex)];
                for (std::size_t bi = 0; bi < tree->Branches.size(); ++bi)
                {
                    auto const& b = tree->Branches[bi];
                    sk.Parent.push_back(b ? b->Parent : -1);
                    sk.Name.push_back(b ? b->Name : std::string());
                    sk.Flags.push_back(b ? b->Flags : 0);
                    Vector4 t{}, r{0, 0, 0, 1}, s{1, 1, 1, 1};
                    if (bi < tree->Translations.size()) t = tree->Translations[bi];
                    if (bi < tree->Rotations.size()) r = tree->Rotations[bi];
                    if (bi < tree->Scales.size()) s = tree->Scales[bi];
                    sk.Trs.insert(sk.Trs.end(), {t.X, t.Y, t.Z, r.X, r.Y, r.Z, r.W, s.X, s.Y, s.Z});
                }
                for (auto const& l : tree->Lights)
                    if (l)
                    {
                        LightRecord lr;
                        lr.Branch = l->BranchIndex; lr.Type = l->Type; lr.Falloff = l->Falloff; lr.InnerCone = l->InnerConeAngle; lr.OuterCone = l->OuterConeAngle;
                        lr.Shadow = l->IsShadowLight; lr.ShadowColor = {l->ShadowColor.X, l->ShadowColor.Y, l->ShadowColor.Z, l->ShadowColor.W};
                        group.Lights[static_cast<std::size_t>(treeIndex)].push_back(lr);
                    }
                for (auto const& c : tree->Cameras)
                    if (c)
                        group.Cameras[static_cast<std::size_t>(treeIndex)].push_back({c->Branch, c->Type, c->Fov});
            }
            std::uint32_t treeIndexStart = static_cast<std::uint32_t>(group.Mesh.Indices.size());
            int treeBranchesWithGeometry = 0;
            int currentBranch = -1;
            {
                int animIndex = -1;
                for (auto const& anim : tree->AnimationEntries)
                {
                    ++animIndex;
                    ++group.Animations;
                    char hashText[16];
                    std::snprintf(hashText, sizeof(hashText), "0x%08X", static_cast<unsigned>(anim.Hash));
                    AnimClip clip;
                    clip.Forest = static_cast<int>(scene.Forests.size());
                    clip.Tree = treeIndex;
                    clip.Index = animIndex;
                    clip.Name = anim.AnimName.empty() ? std::string(hashText) : anim.AnimName;
                    for (auto const& b : tree->Branches)
                        if (b && b->Parent < 0 && !b->Name.empty()) { clip.TreeName = b->Name; break; }
                    if (clip.TreeName.empty())
                        clip.TreeName = "tree " + std::to_string(treeIndex);
                    clip.Parents.reserve(tree->Branches.size());
                    for (auto const& b : tree->Branches)
                        clip.Parents.push_back(b ? b->Parent : -1);
                    for (std::size_t bi = 0; bi < tree->Branches.size(); ++bi)
                    {
                        Vector4 t{}, r{0, 0, 0, 1}, s{1, 1, 1, 1};
                        if (bi < tree->Translations.size()) t = tree->Translations[bi];
                        if (bi < tree->Rotations.size()) r = tree->Rotations[bi];
                        if (bi < tree->Scales.size()) s = tree->Scales[bi];
                        clip.BindTrs.insert(clip.BindTrs.end(), {t.X, t.Y, t.Z, r.X, r.Y, r.Z, r.W, s.X, s.Y, s.Z});
                    }
                    if (!anim.Animation)
                        clip.Note = "no animation data";
                    else
                    {
                        auto& a = *anim.Animation;
                        clip.Type = a.Type;
                        clip.Frames = a.NumFrames;
                        clip.Bones = a.NumBones;
                        clip.UvBones = a.NumUvBones;
                        clip.FloatStreams = a.NumFloatStreams;
                        for (int m : a.ChannelMasks) clip.Masks.push_back(static_cast<std::uint32_t>(m));
                        clip.Streams = a.AnimStreams;
                        clip.Floats = a.FloatFrameData;
                        for (auto const& v : a.VectorFrameData) clip.Vectors.insert(clip.Vectors.end(), {v.X, v.Y, v.Z, v.W});
                        clip.VectorOffsets = a.VectorOffsets;
                        if (a.Type == 4)
                        {
                            std::string note;
                            clip.Decoded = DecodeType4(clip, note);
                            clip.Note = note;
                            if (clip.Decoded)
                                for (int bn = 0; bn < clip.Bones; ++bn)
                                {
                                    bool moves = false;
                                    for (int f = 1; f < clip.Frames && !moves; ++f)
                                    {
                                        if (clip.Visible[static_cast<std::size_t>(f) * clip.Bones + bn] != clip.Visible[static_cast<std::size_t>(bn)])
                                            moves = true;
                                        for (int k = 0; k < 10 && !moves; ++k)
                                            if (std::abs(clip.Samples[(static_cast<std::size_t>(f) * clip.Bones + bn) * 10 + k] -
                                                         clip.Samples[static_cast<std::size_t>(bn) * 10 + k]) > 1e-4f)
                                                moves = true;
                                    }
                                    if (moves) ++clip.MovingBones;
                                }
                        }
                        else if (a.Type==1 && DecodeCubicCurves(clip))
                        {
                            clip.Decoded=true;
                            for(int b=0;b<clip.Bones;++b)
                                if((clip.Masks[b/8]>>(4*(b%8)))&7) ++clip.MovingBones;
                        }
                        else if (a.Type == 1)
                        {
                            bool boneChannels = false;
                            std::uint32_t m = clip.Masks.empty() ? 0u : clip.Masks[0];
                            for (int bn = 0; bn < clip.Bones && bn < 8; ++bn)
                                if ((m >> (bn * 4)) & 0xF) boneChannels = true;
                            clip.Note = boneChannels ? "type 1 channel layout could not be decoded"
                                      : clip.UvBones > 0 && !clip.Streams.empty() ? "texture (UV) animation only - not visible in the untextured viewport"
                                                                                  : "empty - this animation has no channels";
                        }
                        else if (a.Type < 6 || a.Type > 10)
                            clip.Note = "type " + std::to_string(a.Type) + " has no decoder";
                        else
                        {
                            if (char const* want = std::getenv("GSSAR_ANIMDUMP"); want && (clip.TreeName + "/" + clip.Name) == want)
                            {
                                // research dump of a type 6..10 clip: the clip record and its parameter data
                                std::size_t start = a.Type6Anchor >= 0x18 ? a.Type6Anchor - 0x18 : 0;
                                auto dump = [&](char const* file, std::uint8_t const* base, std::size_t size, std::size_t from, std::size_t len) {
                                    std::ofstream o(file, std::ios::binary);
                                    if (base && from < size)
                                        o.write(reinterpret_cast<char const*>(base + from), static_cast<std::streamsize>(std::min(len, size - from)));
                                };
                                dump("animdump_rec.bin", a.Type6DataPtr, a.Type6DataSize, start, 0x4000);
                                if (a.Type6ParamDataIsGpu)
                                    dump("animdump_param.bin", a.Type6GpuDataPtr, a.Type6GpuDataSize, static_cast<std::size_t>(a.Type6ParamDataOffset), 0x10000);
                                else
                                    dump("animdump_param.bin", a.Type6DataPtr, a.Type6DataSize, static_cast<std::size_t>(a.Type6ParamDataOffset), 0x10000);
                                log("[AnimDump] " + std::string(want) + " record at " + std::to_string(start) + ", param " + (a.Type6ParamDataIsGpu ? "gpu " : "cpu ") +
                                    std::to_string(a.Type6ParamDataOffset) + ", block " + std::to_string(a.Type6BlockStart) + ".." + std::to_string(a.Type6BlockEnd) +
                                    (a.Type6BigEndian ? " BE" : " LE"));
                            }
                            // quantized type 4 (see ReadQuantizedAnim); whether rotations keep w is decided by which layout adds up
                            std::size_t rec = a.Type6Anchor >= 0x18 ? a.Type6Anchor - 0x18 : 0;
                            std::uint8_t const* pbase = a.Type6ParamDataIsGpu ? a.Type6GpuDataPtr : a.Type6DataPtr;
                            std::size_t psize = a.Type6ParamDataIsGpu ? a.Type6GpuDataSize : a.Type6DataSize;
                            std::size_t poff = static_cast<std::size_t>(std::max(0, a.Type6ParamDataOffset));
                            bool ok = false;
                            std::string note;
                            for (int rotDim : {4, 3})
                            {
                                AnimClip trial = clip;
                                std::string n;
                                size_t used=0;
                                if (pbase && poff < psize && ReadQuantizedAnim(trial, a.Type6DataPtr, a.Type6DataSize, rec, pbase + poff, psize - poff, rotDim, n,used) &&
                                    DecodeType4(trial, n, rotDim))
                                {
                                    if(Bridge::active && used<=psize-poff)
                                        Bridge::active->curves[int(scene.Animations.size())]={rotDim,Bridge::Bytes(pbase+poff,pbase+poff+used)};
                                    clip = std::move(trial);
                                    clip.Note = n;
                                    ok = true;
                                    break;
                                }
                                if (note.empty()) note = n;
                            }
                            if (ok)
                            {
                                clip.Decoded = true;
                                for (int bn = 0; bn < a.NumBones; ++bn)
                                {
                                    bool moves = false;
                                    for (int f = 1; f < a.NumFrames && !moves; ++f)
                                    {
                                        if (clip.Visible[static_cast<std::size_t>(f) * a.NumBones + bn] != clip.Visible[static_cast<std::size_t>(bn)])
                                            moves = true;
                                        for (int k = 0; k < 10 && !moves; ++k)
                                        {
                                            float x0 = clip.Samples[static_cast<std::size_t>(bn) * 10 + k];
                                            float x1 = clip.Samples[(static_cast<std::size_t>(f) * a.NumBones + bn) * 10 + k];
                                            if (std::abs(x1 - x0) > 1e-4f) moves = true;
                                        }
                                    }
                                    if (moves) ++clip.MovingBones;
                                }
                            }
                            else
                                clip.Note = note.empty() ? "decoder could not decode this animation" : note;
                        }
                    }
                    log("[Anim] " + group.Name + " / " + clip.TreeName + " / " + clip.Name + ": type " + std::to_string(clip.Type) + ", " +
                        std::to_string(clip.Frames) + " frames, " + std::to_string(clip.Bones) + " bones (tree has " +
                        std::to_string(tree->Branches.size()) + " branches), " +
                        (clip.Decoded ? std::to_string(clip.MovingBones) + " bones move" : clip.Note));
                    scene.Animations.push_back(std::move(clip));
                }
            }
            std::size_t bc = tree->Branches.size();
            std::vector<Matrix4x4> world(bc);
            std::vector<char> state(bc, 0); // 0 = todo, 1 = visiting, 2 = done
            std::function<Matrix4x4(int)> computeWorld = [&](int idx) -> Matrix4x4 {
                if (idx < 0 || static_cast<std::size_t>(idx) >= bc)
                    return Matrix4x4{};
                auto i = static_cast<std::size_t>(idx);
                if (state[i] == 2) return world[i];
                if (state[i] == 1) return Matrix4x4{};
                state[i] = 1;
                Vector4 t{}, r{}, s{1, 1, 1, 1};
                if (i < tree->Translations.size()) t = tree->Translations[i];
                if (i < tree->Rotations.size()) r = tree->Rotations[i];
                if (i < tree->Scales.size()) s = tree->Scales[i];
                Matrix4x4 local = BuildLocalMatrix(t, r, s);
                int parent = tree->Branches[i] ? tree->Branches[i]->Parent : -1;
                world[i] = (parent >= 0 && static_cast<std::size_t>(parent) < bc)
                               ? SlLib::Math::Multiply(computeWorld(parent), local)
                               : local;
                state[i] = 2;
                return world[i];
            };

            Matrix4x4 identity{};
            for (std::size_t d = 0; d < 4; ++d) identity(d, d) = 1.0f;
            auto appendMesh = [&](std::shared_ptr<SeEditor::Forest::SuRenderMesh> const& mesh, Matrix4x4 const& m) {
                if (!mesh)
                    return;
                if (!mesh->BoneInverseMatrices.empty() && treeIndex >= 0 && static_cast<std::size_t>(treeIndex) < group.SkinBinds.size())
                {
                    auto& binds = group.SkinBinds[static_cast<std::size_t>(treeIndex)];
                    for (std::size_t bi = 0; bi < mesh->BoneMatrixIndices.size() && bi < mesh->BoneInverseMatrices.size(); ++bi)
                    {
                        int br = mesh->BoneMatrixIndices[bi];
                        bool have = false;
                        for (auto const& sb : binds) if (sb.Branch == br) { have = true; break; }
                        if (have) continue;
                        SkinBind sb;
                        sb.Branch = br;
                        for (std::size_t r = 0; r < 4; ++r) for (std::size_t c2 = 0; c2 < 4; ++c2) sb.Inverse[r * 4 + c2] = mesh->BoneInverseMatrices[bi](r, c2);
                        binds.push_back(sb);
                    }
                }
                for (auto const& prim : mesh->Primitives)
                {
                    std::vector<ForestVertex> verts;
                    std::vector<std::uint32_t> ps3Indices;
                    bool fromPs3 = false;
                    static int ps3DbgCount = 0;
                    if (prim && chunk.BigEndian && (ps3Base != 0xFFFFFFFFu || ps3SearchFails < 80))
                    {
                        // PS3: positions in the packed block, EDGE compressed indices (see Ps3Edge.hpp)
                        Ps3Primitive pp;
                        std::uint32_t vcHint = 0;
                        if (ps3Base != 0xFFFFFFFFu && prim->RawVertexStreamPtr98 != 0)
                        {
                            std::size_t vsAt = static_cast<std::size_t>(prim->RawVertexStreamPtr98) + ps3Base;
                            auto be = [&](std::size_t o) -> std::uint32_t {
                                return o + 4 <= chunk.Data.size() ? (std::uint32_t(chunk.Data[o]) << 24) | (std::uint32_t(chunk.Data[o + 1]) << 16) | (std::uint32_t(chunk.Data[o + 2]) << 8) | chunk.Data[o + 3] : 0u;
                            };
                            if (std::getenv("GSSAR_VSHEX") && group.Name == "item.Forest" && treeIndex == 4)
                            {
                                std::string m = "[VsHex] tbl " + std::to_string(prim->IndexPointerRaw) + " vs@" + std::to_string(vsAt) + ":";
                                char h[8];
                                for (std::size_t q = 0; q < 0xC0; ++q) { std::snprintf(h, sizeof h, "%02x ", vsAt + q < chunk.Data.size() ? chunk.Data[vsAt + q] : 0); if (q % 16 == 0) m += " | "; m += h; }
                                log(m);
                            }
                            std::uint32_t vsStride = be(vsAt + 4), vsBytes = be(vsAt + 8);
                            if (vsStride != 0 && vsBytes % vsStride == 0 && vsBytes / vsStride < 0x100000)
                                vcHint = vsBytes / vsStride;
                        }
                        if (DecodePs3Primitive(std::span<const std::uint8_t>(chunk.Data.data(), chunk.Data.size()), prim->IndexPointerRaw, ps3Base, pp, vcHint))
                        {
                            verts.resize(pp.Positions.size() / 3);
                            for (std::size_t i = 0; i < verts.size(); ++i)
                                verts[i].Pos = {pp.Positions[i * 3], pp.Positions[i * 3 + 1], pp.Positions[i * 3 + 2]};
                            // no normals in the stream: smooth normals from the faces
                            std::vector<Vec3> acc(verts.size(), Vec3{0, 0, 0});
                            for (std::size_t t = 0; t + 2 < pp.Indices.size(); t += 3)
                            {
                                Vec3 const& a = verts[pp.Indices[t]].Pos;
                                Vec3 const& b = verts[pp.Indices[t + 1]].Pos;
                                Vec3 const& c = verts[pp.Indices[t + 2]].Pos;
                                float ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2], vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
                                Vec3 n{uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx};
                                for (std::size_t k = 0; k < 3; ++k)
                                    for (std::size_t j = 0; j < 3; ++j)
                                        acc[pp.Indices[t + k]][j] += n[j];
                            }
                            for (std::size_t i = 0; i < verts.size(); ++i)
                            {
                                float l = std::sqrt(acc[i][0] * acc[i][0] + acc[i][1] * acc[i][1] + acc[i][2] * acc[i][2]);
                                verts[i].Normal = l > 1e-12f ? Vec3{acc[i][0] / l, acc[i][1] / l, acc[i][2] / l} : Vec3{0, 1, 0};
                            }
                            // normals + UVs live in the gpu data: table+0xEC = offset of the per-vertex records (relative to the forest's gpu start),
                            // record size = vertex stride - 14, [normal X11Y11Z10 BE] first and [UV half2 BE] in the last 4 bytes
                            if (prim->RawVertexStreamPtr98 != 0 && !gpu.empty())
                            {
                                auto be32 = [&](std::size_t o) -> std::uint32_t {
                                    return o + 4 <= chunk.Data.size() ? (std::uint32_t(chunk.Data[o]) << 24) | (std::uint32_t(chunk.Data[o + 1]) << 16) | (std::uint32_t(chunk.Data[o + 2]) << 8) | chunk.Data[o + 3] : 0u;
                                };
                                for (auto const& seg : pp.Segments)
                                {
                                std::size_t tbl = seg.Table;
                                std::uint32_t stride = be32(static_cast<std::size_t>(prim->RawVertexStreamPtr98) + ps3Base + 4);
                                std::uint64_t rel = be32(tbl + 0xEC);
                                // wide (skinned / tangent) layouts keep only the UV in the gpu data
                                std::uint64_t rec = stride >= 40 ? 4 : stride > 14 ? stride - 14 : 0;
                                std::uint64_t at = static_cast<std::uint64_t>(ps3GpuStart) + rel;
                                if (rec >= 4 && rec <= 64 && (rec & 3) == 0 && rel != 0 && at + rec * seg.Vertices <= gpu.size())
                                {
                                    auto half = [](std::uint16_t h) {
                                        int e = (h >> 10) & 31, m = h & 1023;
                                        float f = e == 0 ? std::ldexp(static_cast<float>(m), -24) : e == 31 ? 65504.0f : std::ldexp(static_cast<float>(m + 1024), e - 25);
                                        return (h & 0x8000) ? -f : f;
                                    };
                                    auto snorm = [](std::uint32_t v, int bits) {
                                        int sv = static_cast<int>(v);
                                        if (sv & (1 << (bits - 1))) sv -= 1 << bits;
                                        return std::max(-1.0f, static_cast<float>(sv) / static_cast<float>((1 << (bits - 1)) - 1));
                                    };
                                    for (std::size_t si = 0; si < seg.Vertices; ++si)
                                    {
                                        std::size_t i = seg.FirstVertex + si;
                                        std::uint8_t const* r = gpu.data() + at + si * rec;
                                        if (rec >= 8)
                                        {
                                            std::uint32_t nw = (std::uint32_t(r[0]) << 24) | (std::uint32_t(r[1]) << 16) | (std::uint32_t(r[2]) << 8) | r[3];
                                            Vec3 n{snorm(nw & 0x7FF, 11), snorm((nw >> 11) & 0x7FF, 11), snorm(nw >> 22, 10)};
                                            float l = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                                            if (l > 1e-4f) verts[i].Normal = {n[0] / l, n[1] / l, n[2] / l};
                                        }
                                        std::uint8_t const* t = r + rec - 4;
                                        verts[i].U = half(static_cast<std::uint16_t>((t[0] << 8) | t[1]));
                                        verts[i].V = half(static_cast<std::uint16_t>((t[2] << 8) | t[3]));
                                    }
                                    ++ps3GpuOk;
                                }
                                else
                                {
                                    ++ps3GpuMiss;
                                    if (std::getenv("GSSAR_PS3DBG") && prim->VertexStream)
                                    {
                                        auto const& vs = *prim->VertexStream;
                                        std::string a = "[Ps3Dbg] gpu miss: " + group.Name + " gpuStart " + std::to_string(ps3GpuStart) + " gpu " + std::to_string(gpu.size()) + " stride " + std::to_string(stride) + " vc " + std::to_string(verts.size()) + " rel " + std::to_string(rel) + " attrs:";
                                        for (auto const& at : vs.AttributeStreamsInfo)
                                            a += " [s" + std::to_string(at.Stream) + " o" + std::to_string(at.Offset) + " u" + std::to_string(static_cast<int>(at.Usage)) + "." + std::to_string(at.UsageIndex) + " t" + std::to_string(static_cast<int>(at.Type)) + "]";
                                        log(a);
                                    }
                                }
                                }
                            }
                            if (pp.Skin.size() == verts.size() * 8)
                                for (std::size_t i = 0; i < verts.size(); ++i)
                                {
                                    auto& v = verts[i];
                                    v.HasWeights = v.HasBones = true;
                                    for (std::size_t k = 0; k < 4; ++k)
                                    {
                                        static int lay = std::getenv("GSSAR_SKINLAYOUT") ? std::atoi(std::getenv("GSSAR_SKINLAYOUT")) : 0;
                                        std::size_t wi = i * 8 + k * 2, bi = i * 8 + k * 2 + 1;
                                        if (lay == 1) { wi = i * 8 + k * 2 + 1; bi = i * 8 + k * 2; }
                                        else if (lay == 2) { wi = i * 8 + k; bi = i * 8 + 4 + k; }
                                        else if (lay == 3) { wi = i * 8 + 4 + k; bi = i * 8 + k; }
                                        v.Weights[k] = pp.Skin[wi] / 255.0f;
                                        v.Bones[k] = pp.Skin[bi];
                                    }
                                }
                            if (pp.PackedNormals.size() == verts.size())
                            {
                                auto snorm = [](std::uint32_t v, int bits) {
                                    int sv = static_cast<int>(v);
                                    if (sv & (1 << (bits - 1))) sv -= 1 << bits;
                                    return std::max(-1.0f, static_cast<float>(sv) / static_cast<float>((1 << (bits - 1)) - 1));
                                };
                                for (std::size_t i = 0; i < verts.size(); ++i)
                                {
                                    std::uint32_t w = pp.PackedNormals[i];
                                    Vec3 n{snorm(w & 0x7FF, 11), snorm((w >> 11) & 0x7FF, 11), snorm(w >> 22, 10)};
                                    float l = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                                    if (l > 1e-4f) verts[i].Normal = {n[0] / l, n[1] / l, n[2] / l};
                                }
                            }
                            if (mesh && !mesh->BoneInverseMatrices.empty() && !std::getenv("GSSAR_NOSKINPALETTE"))
                                ResolvePs3SkinPalette(std::span<const std::uint8_t>(chunk.Data.data(), chunk.Data.size()), pp.Segments, verts, *mesh, log);
                            ps3Indices = std::move(pp.Indices);
                            if (std::getenv("GSSAR_VCCHECK") && vcHint != verts.size())
                                log("[VcCheck] " + group.Name + " tree " + std::to_string(treeIndex) + " tbl " + std::to_string(prim->IndexPointerRaw) + " decoded " + std::to_string(verts.size()) + " vs stream " + std::to_string(vcHint));
                            fromPs3 = true;
                        }
                        else if (ps3Base != 0xFFFFFFFFu && std::getenv("GSSAR_PS3DBG") && ps3DbgCount < 10 && static_cast<std::size_t>(prim->IndexPointerRaw) + ps3Base + 0x100 <= chunk.Data.size() && group.Name == "track.Forest")
                        {
                            ++ps3DbgCount;
                            std::size_t t = static_cast<std::size_t>(prim->IndexPointerRaw) + ps3Base;
                            std::string s = "[Ps3Dbg] table @" + std::to_string(prim->IndexPointerRaw) + ":";
                            for (int slot = 0; slot < 16; ++slot)
                            {
                                auto w = [&](std::size_t o) { return (static_cast<std::uint32_t>(chunk.Data[t + o]) << 24) | (chunk.Data[t + o + 1] << 16) | (chunk.Data[t + o + 2] << 8) | chunk.Data[t + o + 3]; };
                                char buf[40];
                                std::snprintf(buf, sizeof(buf), " %02d[%X,%X]", slot, w(slot * 8), w(slot * 8 + 4));
                                s += buf;
                            }
                            log(s);
                        }
                    }
                    if (!fromPs3 && chunk.BigEndian && prim && prim->VertexStream && std::getenv("GSSAR_PS3DBG"))
                    {
                        static int shown = 0;
                        auto const& vs = *prim->VertexStream;
                        if (vs.VertexStride > 0 && shown++ < 8)
                        {
                            std::string hex;
                            char b[4];
                            for (std::size_t k = 0; k < 48 && k < vs.Stream.size(); ++k) { std::snprintf(b, sizeof(b), "%02X ", vs.Stream[k]); hex += b; }
                            log("[Ps3Dbg] plain vertex stream: stride " + std::to_string(vs.VertexStride) + " count " + std::to_string(vs.VertexCount) + " bytes " + std::to_string(vs.Stream.size()) +
                                " extra " + std::to_string(vs.ExtraStream.size()) + " attrs " + std::to_string(vs.AttributeStreamsInfo.size()) + " | " + hex);
                        }
                    }
                    if (char const* lp = std::getenv("GSSAR_PRIMLIST"); lp && prim && chunk.BigEndian)
                    {
                        // research: every primitive (also the ones that could not be decoded) with its vertex stream size
                        auto be32 = [&](std::size_t o) { return o + 4 <= chunk.Data.size() ? (static_cast<std::uint32_t>(chunk.Data[o]) << 24) | (chunk.Data[o + 1] << 16) | (chunk.Data[o + 2] << 8) | chunk.Data[o + 3] : 0u; };
                        std::size_t vsAt = static_cast<std::size_t>(prim->RawVertexStreamPtr98) + (ps3Base == 0xFFFFFFFFu ? 0u : ps3Base);
                        std::size_t tbl = static_cast<std::size_t>(prim->IndexPointerRaw) + (ps3Base == 0xFFFFFFFFu ? 0u : ps3Base);
                        char line[300];
                        std::snprintf(line, sizeof(line), "%s tree %d branch %d tbl %08X vsStride %u vsBytes %u s14 %u/%08X s12 %u s08 %u ok %d\n", group.Name.c_str(), treeIndex, currentBranch,
                                      static_cast<unsigned>(prim->IndexPointerRaw), be32(vsAt + 4), be32(vsAt + 8), be32(tbl + 0x70), be32(tbl + 0x74), be32(tbl + 0x60), be32(tbl + 0x40), fromPs3 ? 1 : 0);
                        std::ofstream lf(lp, std::ios::app);
                        lf << line;
                    }
                    if (!fromPs3)
                    {
                        if (!prim || !prim->VertexStream)
                        { ++droppedNoStream; continue; }
                        // Flat PC water planes can fool the position bias heuristic.
                        // Both Seaside water declarations start with float3 at byte 0.
                        auto& waterStream=*prim->VertexStream;
                        if (!chunk.BigEndian && waterStream.StreamBias && prim->Material &&
                            !prim->Material->Textures.empty()) {
                            auto const& tex=prim->Material->Textures.front();
                            if(tex && tex->TextureResource &&
                               ((waterStream.VertexStride==40 && tex->TextureResource->Name=="SSH_REEF_SEA.TGA") ||
                                (waterStream.VertexStride==36 && prim->Material->Name=="Pool" &&
                                 tex->TextureResource->Name=="WATER_NORMAL2.TGA")))
                                waterStream.StreamBias=0;
                        }
                        verts = DecodeVertices(*prim->VertexStream);
                    }
                    if (verts.empty())
                    { ++droppedNoVerts; continue; }
                    if (std::getenv("GSSAR_VTXDUMP"))
                    {
                        bool zero = true;
                        for (auto const& v : verts) if (v.Pos[0] != 0.0f || v.Pos[1] != 0.0f || v.Pos[2] != 0.0f) { zero = false; break; }
                        if (zero)
                        {
                            auto const& vs = *prim->VertexStream;
                            std::string a = "[VtxDump] " + group.Name + " prim with all-zero positions: count " + std::to_string(vs.VertexCount) + " stride " +
                                            std::to_string(vs.VertexStride) + " bias " + std::to_string(vs.StreamBias) + " bytes " + std::to_string(vs.Stream.size()) + " attrs:";
                            for (auto const& at : vs.AttributeStreamsInfo)
                                a += " [s" + std::to_string(at.Stream) + " o" + std::to_string(at.Offset) + " u" + std::to_string(static_cast<int>(at.Usage)) + "." +
                                     std::to_string(at.UsageIndex) + " t" + std::to_string(static_cast<int>(at.Type)) + "]";
                            char hex[3 * 48 + 1] = {};
                            for (std::size_t k = 0; k < 48 && k < vs.Stream.size(); ++k) std::snprintf(hex + k * 3, 4, "%02X ", vs.Stream[k]);
                            log(a + " first bytes " + hex);
                        }
                    }
                    if (char const* dumpPath = std::getenv("GSSAR_PRIMDUMP"))
                    {
                        // research: local vertices (pos3 nrm3 uv2) of every decoded primitive, for comparing the PS3 and PC versions of a scene
                        std::ofstream df(dumpPath, std::ios::binary | std::ios::app);
                        std::uint32_t head[4] = {0x50444D50u, static_cast<std::uint32_t>(verts.size()), fromPs3 ? 1u : 0u, prim ? prim->IndexPointerRaw : 0u};
                        df.write(reinterpret_cast<char const*>(head), sizeof(head));
                        for (auto const& v : verts)
                        {
                            float rec[8] = {v.Pos[0], v.Pos[1], v.Pos[2], v.Normal[0], v.Normal[1], v.Normal[2], v.U, v.V};
                            df.write(reinterpret_cast<char const*>(rec), sizeof(rec));
                        }
                    }
                    if (char const* sp = std::getenv("GSSAR_PS3STREAMS"); sp && fromPs3 && prim->VertexStream)
                    {
                        auto const& vs = *prim->VertexStream;
                        std::ofstream sf(sp, std::ios::binary | std::ios::app);
                        std::uint32_t head[8] = {0x50533353u, static_cast<std::uint32_t>(verts.size()), prim->IndexPointerRaw, static_cast<std::uint32_t>(vs.VertexStride),
                                                 static_cast<std::uint32_t>(vs.VertexCount), static_cast<std::uint32_t>(vs.Stream.size()), static_cast<std::uint32_t>(vs.ExtraStream.size()),
                                                 static_cast<std::uint32_t>(vs.NumExtraStreams)};
                        sf.write(reinterpret_cast<char const*>(head), sizeof(head));
                        sf.write(reinterpret_cast<char const*>(vs.Stream.data()), static_cast<std::streamsize>(vs.Stream.size()));
                        sf.write(reinterpret_cast<char const*>(vs.ExtraStream.data()), static_cast<std::streamsize>(vs.ExtraStream.size()));
                    }
                    auto indices = fromPs3 ? std::move(ps3Indices) : BuildTriangleIndices(*prim, verts.size());
                    if (char const* idxPath = std::getenv("GSSAR_IDXDUMP"))
                    {
                        std::ofstream xf(idxPath, std::ios::binary | std::ios::app);
                        std::uint32_t n = static_cast<std::uint32_t>(indices.size());
                        xf.write(reinterpret_cast<char const*>(&n), 4);
                        xf.write(reinterpret_cast<char const*>(indices.data()), static_cast<std::streamsize>(n) * 4);
                    }
                    if (indices.empty())
                    { ++droppedNoIndices; continue; }
                    ++group.Primitives;
                    PrimRange range;
                    range.Tree = treeIndex;
                    range.Branch = currentBranch;
                    range.IndexStart = static_cast<std::uint32_t>(group.Mesh.Indices.size());
                    range.IndexCount = static_cast<std::uint32_t>(indices.size());
                    if (chunk.BigEndian && std::getenv("GSSAR_MATDBG"))
                    {
                        static int matDbg = 0;
                        if (matDbg++ < 12)
                        {
                            std::string m = "[MatDbg] " + group.Name + " raw84 " + std::to_string(prim->RawMaterialPtr84) + (prim->Material ? " material '" + prim->Material->Name + "' textures " + std::to_string(prim->Material->Textures.size()) : std::string(" NO material"));
                            if (prim->Material) for (auto const& t : prim->Material->Textures) m += std::string(" [") + (t ? (t->TextureResource ? t->TextureResource->Name : std::string("<no resource>")) : std::string("<null>")) + " f" + (t ? std::to_string(t->Flags) : std::string("-")) + "]";
                            log(m);
                        }
                    }
                    if (prim->Material)
                    {
                        auto const& mat = *prim->Material;
                        range.Material = mat.Name;
                        
                        range.MaterialHash = mat.Hash;
                        range.PixelShaderFlags = mat.PixelShaderFlags;
                        range.MaterialFloats = mat.FloatList;
                        for (std::size_t li = 0; li < 6; ++li) range.MaterialLayers[li] = mat.Layers[li];
                        for (auto const& mt : mat.Textures)
                            if (mt && mt->TextureResource)
                                range.MaterialTextures.push_back({mt->TextureResource->Name, mt->Flags});
                        range.Blend = mat.Unknown_0x64;
                        // Pick the colour texture: flag 0xA5 marks the main colour map where present; otherwise the first
                        // plain colour texture (0x85 / 0x95) that is not a mask. Normal (0x185), spec (0x205), env (0x80) never.
                        auto upper = [](std::string s) { for (char& c : s) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c))); return s; };
                        std::vector<std::pair<std::string, int>> texs;
                        for (auto const& t : mat.Textures)
                            if (t && t->TextureResource)
                                texs.push_back({t->TextureResource->Name, t->Flags});
                        auto isMask = [&](std::string const& n) { auto u = upper(n); return u.find("MASK") != std::string::npos || u.find("ALPHA") != std::string::npos; };
                        // PS3 texture flags carry the slot in bits 16..23: 0x02 colour, 0x06 normal map, 0x16 environment
                        bool ps3Flags = chunk.BigEndian;
                        auto isColour = [ps3Flags](int f) { return ps3Flags ? ((f >> 16) & 0xFF) == 0x02 : (f == 0xA5 || f == 0x85 || f == 0x95); };
                        for (auto const& [n, f] : texs)
                            if (f == 0xA5) { range.Texture = n; break; }
                        if (range.Texture.empty())
                            for (auto const& [n, f] : texs)
                                if (isColour(f) && !isMask(n)) { range.Texture = n; break; }
                        if (range.Texture.empty() && !texs.empty() && !ps3Flags)
                            range.Texture = texs[0].first;
                        auto specular = [](std::string const& u) {
                            return u.ends_with("_S.TGA") || u.find("SPEC") != std::string::npos;
                        };
                        if (!ps3Flags && specular(upper(range.Texture)))
                        {
                            // The PC terrain shader often places specular before diffuse.
                            for (auto const& [n, flags] : texs) {
                                auto u = upper(n);
                                if ((flags & 0xFF00) || isMask(n) || specular(u) || u.ends_with("_N.TGA") ||
                                    u.find("NORMAL") != std::string::npos || u.find("_NRM") != std::string::npos ||
                                    u.find("_NM") != std::string::npos || u.find("RIGHT") != std::string::npos) continue;
                                range.Texture = n;
                                break;
                            }
                        }
                        if(range.Texture=="AIAI_FACE.TGA" && range.Material=="FACE")
                            range.Texture2="AIAI_EYE_ALL.TGA";
                        // two colour textures + a mask in the first layer: terrain-style blend (snow / rock, ice / rock)
                        if (mat.Layers[0].size() == 3)
                        {
                            std::string second, mask;
                            for (auto const& [n, f] : texs)
                            {
                                if (!isColour(f)) continue;
                                if (isMask(n)) { if (mask.empty()) mask = n; }
                                else if (n != range.Texture && second.empty() && (ps3Flags || !specular(upper(n)))) second = n;
                            }
                            if (!second.empty() && !mask.empty())
                            {
                                range.Texture2 = second;
                                range.Mask = mask;
                            }
                        }
                    }
                    // Skinned meshes carry per-vertex bone influences and are stored in the tree's model space (bind pose),
                    // so they are not moved by the owning branch (same as the CppSLib renderer: model = identity).
                    bool skinned = !mesh->BoneMatrixIndices.empty() && !verts.empty() && verts[0].HasBones;
                    auto base = static_cast<std::uint32_t>(group.Mesh.Vertices.size() / 6);
                    range.VertexStart = base;
                    range.VertexCount = static_cast<std::uint32_t>(verts.size());
                    if (skinned)
                    {
                        if (chunk.BigEndian && std::getenv("GSSAR_SKINDBG"))
                        {
                            int maxPal = -1, outOfRange = 0; std::map<int,int> hist;
                            for (auto const& v : verts) for (int k = 0; k < 4; ++k) if (v.HasWeights && v.Weights[static_cast<std::size_t>(k)] > 0.0f) { int pal = v.Bones[static_cast<std::size_t>(k)]; maxPal = std::max(maxPal, pal); if (pal < 0 || static_cast<std::size_t>(pal) >= mesh->BoneMatrixIndices.size()) ++outOfRange; ++hist[pal]; }
                            std::string m = "[SkinDbg] " + group.Name + " tree " + std::to_string(treeIndex) + " verts " + std::to_string(verts.size()) + " palette " + std::to_string(mesh->BoneMatrixIndices.size()) + " maxIdx " + std::to_string(maxPal) + " outOfRange " + std::to_string(outOfRange) + " map[";
                            for (auto b : mesh->BoneMatrixIndices) m += std::to_string(b) + " ";
                            m += "] used:";
                            for (auto const& [k, c] : hist) m += " " + std::to_string(k) + "x" + std::to_string(c);
                            log(m);
                            if (std::getenv("GSSAR_INVDBG"))
                                for (std::size_t q = 0; q < mesh->BoneInverseMatrices.size(); ++q)
                                {
                                    auto const& im = mesh->BoneInverseMatrices[q];
                                    log("[InvDbg] tree " + std::to_string(treeIndex) + " entry " + std::to_string(q) + " -> branch " + std::to_string(q < mesh->BoneMatrixIndices.size() ? mesh->BoneMatrixIndices[q] : -1) + " inv row3 " + std::to_string(im(3,0)) + " " + std::to_string(im(3,1)) + " " + std::to_string(im(3,2)) + " col3 " + std::to_string(im(0,3)) + " " + std::to_string(im(1,3)) + " " + std::to_string(im(2,3)));
                                }
                        }
                        range.SkinOffset = static_cast<std::int64_t>(group.Skin.size());
                        ++group.SkinnedPrims;
                        for (auto const& v : verts)
                        {
                            SkinVertex s;
                            float sum = 0.0f;
                            for (int k = 0; k < 4; ++k)
                            {
                                float w = v.HasWeights ? v.Weights[static_cast<std::size_t>(k)] : (k == 0 ? 1.0f : 0.0f);
                                int pal = v.Bones[static_cast<std::size_t>(k)];
                                int branch = (pal >= 0 && static_cast<std::size_t>(pal) < mesh->BoneMatrixIndices.size()) ? mesh->BoneMatrixIndices[static_cast<std::size_t>(pal)] : -1;
                                if (chunk.BigEndian) { static int mode = std::getenv("GSSAR_SKINMODE") ? std::atoi(std::getenv("GSSAR_SKINMODE")) : 0;
                                    if (mode == 1) branch = pal;
                                    else if (mode == 2) branch = (pal >= 0 && static_cast<std::size_t>(pal) < mesh->BoneMatrixIndices.size()) ? mesh->BoneMatrixIndices[mesh->BoneMatrixIndices.size() - 1 - static_cast<std::size_t>(pal)] : -1;
                                    else if (mode == 3) branch = pal - 1;
                                    else if (mode == 4) { branch = -1; for (std::size_t q = 0; q < mesh->BoneMatrixIndices.size(); ++q) if (mesh->BoneMatrixIndices[q] == pal) branch = static_cast<int>(q); } }
                                if (w <= 0.0f || branch < 0) continue;
                                s.Branch[static_cast<std::size_t>(k)] = static_cast<std::int16_t>(branch);
                                s.Weight[static_cast<std::size_t>(k)] = w;
                                sum += w;
                            }
                            if (sum > 1e-6f)
                                for (float& w : s.Weight) w /= sum;
                            if (char const* dp = std::getenv("GSSAR_SKINDUMP"); dp && group.Name == "item.Forest")
                            {
                                std::string rootName;
                                for (auto const& bb : tree->Branches) if (bb && bb->Parent < 0) { rootName = bb->Name; break; }
                                if (rootName == std::getenv("GSSAR_SKINDUMP_TREE"))
                                {
                                    std::ofstream df(dp, std::ios::app);
                                    char buf[256];
                                    std::snprintf(buf, sizeof buf, "%.5f %.5f %.5f %.4f %.4f %.4f %.4f %.4f |", v.Pos[0], v.Pos[1], v.Pos[2], v.Normal[0], v.Normal[1], v.Normal[2], v.U, v.V);
                                    df << buf;
                                    for (int k = 0; k < 4; ++k) if (s.Weight[static_cast<std::size_t>(k)] > 0.0f && s.Branch[static_cast<std::size_t>(k)] >= 0) { auto const& bb = tree->Branches[static_cast<std::size_t>(s.Branch[static_cast<std::size_t>(k)])]; std::snprintf(buf, sizeof buf, " %s %.3f", bb ? bb->Name.c_str() : "?", s.Weight[static_cast<std::size_t>(k)]); df << buf; }
                                    df << "\n";
                                }
                            }
                            group.Skin.push_back(s);
                        }
                    }
                    if (std::getenv("GSSAR_MATLIST"))
                    {
                        static std::set<std::string> seen;
                        std::string flagsAll;
                        if (prim->Material) for (auto const& t : prim->Material->Textures) if (t && t->TextureResource) flagsAll += " " + t->TextureResource->Name + "@0x" + [&]{ char h[16]; std::snprintf(h, sizeof h, "%X", t->Flags); return std::string(h); }();
                        std::string line = group.Name + " | " + range.Material + " | blend " + std::to_string(range.Blend) + " | tex " + range.Texture + " | tex2 " + range.Texture2 + " | mask " + range.Mask + " | all:" + flagsAll;
                        if (prim->Material) { line += " | floats"; for (float f : prim->Material->FloatList) line += " " + std::to_string(f); line += " | psflags " + std::to_string(prim->Material->PixelShaderFlags); }
                        if (seen.insert(line).second) log("[MatList] " + line);
                    }
                    if (chunk.BigEndian && range.Texture.empty() && prim->Material && prim->Material->FloatList.size() >= 5 && prim->Material->FloatList[1] == 0.0f)
                    {
                        // PS3 material parameter list: [kind, 0, diffuse r g b, ...]
                        auto const& fl = prim->Material->FloatList;
                        range.BaseColor = {std::clamp(fl[2], 0.0f, 1.0f), std::clamp(fl[3], 0.0f, 1.0f), std::clamp(fl[4], 0.0f, 1.0f)};
                    }
                    if(Bridge::TintCapture::current && !chunk.BigEndian && range.Material.starts_with("Tint_") && prim->VertexStream){
                        auto const& vs=*prim->VertexStream;
                        if(vs.VertexStride==28 && vs.Stream.size()/28>=verts.size()){
                            auto& rgb=Bridge::TintCapture::current->forests[int(scene.Forests.size())];
                            rgb.resize(base+verts.size(),{255,255,255});
                            for(size_t j=0;j<verts.size();++j){
                                auto c=vs.Stream.data()+28*j+20;
                                rgb[base+j]={c[2],c[1],c[0]};
                            }
                        }
                    }
                    group.Prims.push_back(std::move(range));
                    Matrix4x4 const& xf = skinned ? identity : m;
                    if(Bridge::active && prim->VertexStream && !chunk.BigEndian){
                        using namespace SeEditor::Forest;
                        auto& l=Bridge::active->meshes[{int(scene.Forests.size()),int(group.Prims.size()-1)}];
                        auto& vs=*prim->VertexStream;
                        l.stream=vs.Stream;l.extra=vs.ExtraStream;l.stride=vs.VertexStride;
                        l.indices=prim->IndexData;l.primitive=prim->Unknown_0x9c;
                        l.primitiveAddress=prim->SourceOffset;
                        l.palette.assign(mesh->BoneMatrixIndices.begin(),mesh->BoneMatrixIndices.end());
                        for(auto& d:vs.AttributeStreamsInfo){
                            if(d.Stream==0 && !d.UsageIndex){
                                if(d.Usage==D3DDeclUsage::Normal){l.normal=d.Offset;l.nfmt=int(d.Type);}
                                if(d.Usage==D3DDeclUsage::BlendWeight){l.weights=d.Offset;l.wfmt=int(d.Type);}
                                if(d.Usage==D3DDeclUsage::BlendIndices){l.bones=d.Offset;l.bfmt=int(d.Type);}
                            }
                            if(d.Usage==D3DDeclUsage::Position && (d.Type==D3DDeclType::Float3 || d.Type==D3DDeclType::Float4)){
                                if(d.Stream==0){l.position=d.Offset+vs.StreamBias;l.step=l.stride;}
                                if(d.Stream==1){l.position=d.Offset;l.step=12*(1+vs.NumExtraStreams);l.stride=-vs.VertexStride;}
                            }
                            if(d.Stream==0 && d.Usage==D3DDeclUsage::TexCoord && !d.UsageIndex){
                                l.uv=d.Offset;l.uvType=int(d.Type);
                            }
                        }
                        auto inv=SlLib::Math::Invert(xf);
                        for(int r=0;r<4;++r)for(int c=0;c<4;++c)l.inverse[r*4+c]=inv(r,c);
                    }
                    for (auto const& v : verts)
                    {
                        group.Mesh.Uvs.push_back(v.U);
                        group.Mesh.Uvs.push_back(group.Prims.back().Texture.starts_with("SKY_") ? 1.0f - v.V : v.V);
                        group.Mesh.Uvs.push_back(v.U2);
                        group.Mesh.Uvs.push_back(v.V2);
                        Vector4 p = SlLib::Math::Transform(xf, Vector4{v.Pos[0], v.Pos[1], v.Pos[2], 1.0f});
                        Vector4 n = SlLib::Math::Transform(xf, Vector4{v.Normal[0], v.Normal[1], v.Normal[2], 0.0f});
                        float nl = std::sqrt(n.X * n.X + n.Y * n.Y + n.Z * n.Z);
                        if (nl > 1e-6f) { n.X /= nl; n.Y /= nl; n.Z /= nl; } else { n = {0, 1, 0, 0}; }
                        group.Mesh.Vertices.insert(group.Mesh.Vertices.end(), {p.X, p.Y, p.Z, n.X, n.Y, n.Z});
                    }
                    for (auto idx : indices)
                        group.Mesh.Indices.push_back(base + idx);
                    group.Triangles += static_cast<int>(indices.size() / 3);
                }
            };

            for (std::size_t bi = 0; bi < bc; ++bi)
            {
                auto const& branch = tree->Branches[bi];
                if (!branch)
                    continue;
                ++group.Branches;
                currentBranch = static_cast<int>(bi);
                std::uint32_t branchIndexStart = static_cast<std::uint32_t>(group.Mesh.Indices.size());
                Matrix4x4 w = computeWorld(static_cast<int>(bi));
                appendMesh(branch->Mesh, w);
                // Only the first (highest detail) LOD level is shown; the others would draw on top of it.
                if (!branch->Mesh && branch->Lod && !branch->Lod->Thresholds.empty())
                {
                    auto const& th = branch->Lod->Thresholds.front();
                    if (th && th->Mesh)
                    {
                        int cb = (th->ChildBranch >= 0 && static_cast<std::size_t>(th->ChildBranch) < bc) ? th->ChildBranch
                                                                                                          : static_cast<int>(bi);
                        currentBranch = cb; // geometry follows the branch whose transform it uses
                        appendMesh(th->Mesh, computeWorld(cb));
                        currentBranch = static_cast<int>(bi);
                    }
                }
                auto count = static_cast<std::uint32_t>(group.Mesh.Indices.size()) - branchIndexStart;
                if (count > 0)
                {
                    ++treeBranchesWithGeometry;
                    SceneObject obj;
                    obj.Name = branch->Name.empty() ? "branch " + std::to_string(bi) : branch->Name;
                    obj.Tree = treeIndex;
                    obj.Branch = static_cast<int>(bi);
                    int depth = 0;
                    for (int p = branch->Parent; p >= 0 && static_cast<std::size_t>(p) < bc && depth < 32; p = tree->Branches[static_cast<std::size_t>(p)] ? tree->Branches[static_cast<std::size_t>(p)]->Parent : -1)
                        ++depth;
                    obj.Depth = depth;
                    obj.IndexStart = branchIndexStart;
                    obj.IndexCount = count;
                    obj.Triangles = static_cast<int>(count / 3);
                    group.BranchObjects.push_back(std::move(obj));
                }
            }

            {
                SceneObject obj;
                for (auto const& b : tree->Branches)
                    if (b && b->Parent < 0 && !b->Name.empty()) { obj.Name = b->Name; break; }
                if (obj.Name.empty())
                    obj.Name = "tree " + std::to_string(treeIndex);
                obj.Tree = treeIndex;
                obj.IndexStart = treeIndexStart;
                obj.IndexCount = static_cast<std::uint32_t>(group.Mesh.Indices.size()) - treeIndexStart;
                obj.Triangles = static_cast<int>(obj.IndexCount / 3);
                obj.Branches = treeBranchesWithGeometry;
                group.TreeObjects.push_back(std::move(obj));
            }
        }

        for (auto const& res : entry.Forest->TextureResources)
        {
            if (!res || res->ImageData.empty())
                continue;
            SceneTexture tex;
            tex.Forest = group.Name;
            tex.Name = res->Name.empty() ? "texture " + std::to_string(scene.Textures.size()) : res->Name;
            tex.Dds = res->ImageData;
            SlLib::Utilities::DdsInfo info;
            std::string ddsError;
            if (SlLib::Utilities::DdsUtil::Parse(std::span<const std::uint8_t>(tex.Dds.data(), tex.Dds.size()), info, ddsError))
            {
                tex.Width = static_cast<int>(info.Width);
                tex.Height = static_cast<int>(info.Height);
                tex.Mips = static_cast<int>(info.MipLevels);
                tex.Cubemap = info.IsCubemap;
                tex.Format = info.Format == SlLib::Utilities::DdsFormat::BC1 ? "DXT1"
                           : info.Format == SlLib::Utilities::DdsFormat::BC2 ? "DXT3"
                           : info.Format == SlLib::Utilities::DdsFormat::BC3 ? "DXT5" : "RGBA8";
            }
            else
                tex.Format = "unsupported";
            scene.Textures.push_back(std::move(tex));
        }
        {
            std::unordered_map<std::string, int> byName;
            for (std::size_t ti = 0; ti < scene.Textures.size(); ++ti)
                if (scene.Textures[ti].Forest == group.Name)
                    byName.emplace(scene.Textures[ti].Name, static_cast<int>(ti));
            for (auto& p : group.Prims)
            {
                auto hasSlot = [&](std::string const& name) {
                    return byName.count(name) && std::any_of(p.MaterialTextures.begin(),p.MaterialTextures.end(),
                        [&](auto const& slot){return slot.first==name;});
                };
                // Jet Set Radio prefixes all three sea textures with the track name.
                for (auto const& slot : p.MaterialTextures) {
                    constexpr char reef[] = "SSH_REEF_SEA.TGA";
                    if (!slot.first.ends_with(reef) || !byName.count(slot.first)) continue;
                    auto prefix = slot.first.substr(0, slot.first.size() - (sizeof(reef)-1));
                    if (!hasSlot(prefix+"WATER_NORMAL.TGA") || !hasSlot(prefix+"WATER_NORMAL2.TGA")) continue;
                    p.Texture = slot.first;
                    p.Texture2 = prefix+"WATER_NORMAL.TGA";
                    p.Mask = prefix+"WATER_NORMAL2.TGA";
                    break;
                }
                if(p.Texture=="SEA_SPARKLES.TGA" && hasSlot("SEA_SPARKLES_MASK.TGA"))
                    p.Texture2="SEA_SPARKLES_MASK.TGA";
                if (auto it = byName.find(p.Texture); it != byName.end())
                    p.TextureIndex = it->second;
                if (auto it = byName.find(p.Texture2); it != byName.end()) p.Texture2Index = it->second;
                if (auto it = byName.find(p.Mask); it != byName.end()) p.MaskIndex = it->second;
            }
        }
        if (chunk.BigEndian && std::getenv("GSSAR_PS3DBG"))
        {
            auto& s = Ps3Stats();
            log("[Ps3Dbg] " + group.Name + " failures so far: table out of range " + std::to_string(s.TableOutOfRange) + ", empty slots " + std::to_string(s.EmptySlots) + ", bad sizes " + std::to_string(s.BadSizes) + ", pointer out of range " + std::to_string(s.PointerOutOfRange) + ", edge mismatch " + std::to_string(s.EdgeMismatch));
        }
        if (ps3GpuOk || ps3GpuMiss)
            log("[Scene] " + group.Name + ": PS3 normals/UVs from gpu data for " + std::to_string(ps3GpuOk) + " primitives (" + std::to_string(ps3GpuMiss) + " without)");
        if (droppedNoVerts || droppedNoIndices || droppedNoStream)
            log("[Scene] " + group.Name + ": dropped primitives - " + std::to_string(droppedNoStream) + " without vertex stream, " + std::to_string(droppedNoVerts) + " without decodable vertices, " + std::to_string(droppedNoIndices) + " without indices");
        if (group.SkinnedPrims)
            log("[Scene] " + group.Name + ": " + std::to_string(group.SkinnedPrims) + " skinned primitives");
        group.Vertices = static_cast<int>(group.Mesh.Vertices.size() / 6);
        group.Textures = static_cast<int>(std::max(entry.Forest->Textures.size(), entry.Forest->TextureResources.size()));
        if (group.Trees > 0)
            scene.Forests.push_back(std::move(group));
    }
}

} // namespace

void TrackScene::IncludeBounds(Vec3 const& p)
{
    if (!std::isfinite(p[0]) || !std::isfinite(p[1]) || !std::isfinite(p[2]))
        return;
    if (!HasBounds)
    {
        BoundsMin = BoundsMax = p;
        HasBounds = true;
        return;
    }
    for (int i = 0; i < 3; ++i)
    {
        BoundsMin[i] = std::min(BoundsMin[i], p[i]);
        BoundsMax[i] = std::max(BoundsMax[i], p[i]);
    }
}

bool TrackExistsInPack(std::filesystem::path const& tracksPack, std::string const& trackFile)
{
    try
    {
        SlLib::Filesystem::SsrPackFile pack(tracksPack);
        return pack.DoesFileExist(EntryPath(trackFile, ".zif"));
    }
    catch (...)
    {
        return false;
    }
}

// The scene of an already decoded sif (chunk container) + gpu data pair. `source` is shown as the scene's origin.
std::unique_ptr<TrackScene> LoadTrackSceneFromBuffers(std::vector<std::uint8_t> const& sif, std::vector<std::uint8_t> const& gpu,
                                                      std::string const& trackFile, std::string const& source, LogFn const& log,
                                                      std::string& error)
{
    using Clock = std::chrono::steady_clock;
    auto t0 = Clock::now();
    auto since = [&](Clock::time_point from) {
        return std::to_string(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - from).count()) + " ms";
    };
    auto parsed = SeEditor::ParseSifFile(std::span<const std::uint8_t>(sif.data(), sif.size()), error);
    if (!parsed)
        return nullptr;

    if (std::getenv("GSSAR_CHUNKS"))
        for (auto const& c : parsed->Chunks)
        {
            char t[5] = {static_cast<char>(c.TypeValue & 0xFF), static_cast<char>((c.TypeValue >> 8) & 0xFF), static_cast<char>((c.TypeValue >> 16) & 0xFF), static_cast<char>((c.TypeValue >> 24) & 0xFF), 0};
            log(std::string("[Chunk] ") + t + " '" + c.Name + "' data " + std::to_string(c.DataSize) + " chunk " + std::to_string(c.ChunkSize) + " relocs " + std::to_string(c.Relocations.size()) + " relocRaw " + std::to_string(c.RelocRaw.size()) + (c.BigEndian ? " BE" : " LE"));
        }
    auto scene = std::make_unique<TrackScene>();
    scene->Name = trackFile;
    scene->Source = source;

    for (auto const& chunk : parsed->Chunks)
    {
        if (chunk.TypeValue != MakeTypeCode('C', 'O', 'L', 'I'))
            continue;
        std::string err;
        if (!ParseCollision(chunk, *scene, err))
            log("[Scene] Collision: " + err);
        break;
    }
    log("[Scene] Collision: " + std::to_string(scene->CollisionTriangles()) + " triangles (" + since(t0) + ")");

    for (auto const& chunk : parsed->Chunks)
        if (chunk.TypeValue == MakeTypeCode('F', 'O', 'R', 'E'))
            LoadForests(chunk, std::span<const std::uint8_t>(gpu.data(), gpu.size()), *scene, log);
    for (auto const& f : scene->Forests)
        log("[Scene] " + f.Name + ": " + std::to_string(f.Trees) + " trees, " + std::to_string(f.Branches) + " branches, " +
            std::to_string(f.Primitives) + " primitives, " + std::to_string(f.Triangles) + " triangles");
    log("[Scene] Forests done (" + since(t0) + ")");
    if (!scene->HasBounds)
        for (auto const& f : scene->Forests) // no collision (racers, props): frame the visual meshes instead
            for (std::size_t v = 0; v + 2 < f.Mesh.Vertices.size(); v += 6)
                scene->IncludeBounds({f.Mesh.Vertices[v], f.Mesh.Vertices[v + 1], f.Mesh.Vertices[v + 2]});

    {
        SlLib::SumoTool::Siff::Navigation nav;
        SeEditor::NavigationProbeInfo info;
        std::string err;
        if (SeEditor::LoadNavigationFromSifChunks(parsed->Chunks, nav, info, err))
        {
            // Navigation::Load attaches links to waypoints but leaves Links empty.
            // PC v8 stores links inline on the starting waypoint.
            if (nav.Links.empty())
                for (auto const& wp : nav.Waypoints)
                    if (wp)
                        for (auto const& link : wp->FromLinks)
                            if (link) nav.Links.push_back(link);
            for (auto const& wp : nav.Waypoints)
                if (wp)
                {
                    scene->Waypoints.push_back({wp->Pos.X, wp->Pos.Y, wp->Pos.Z});
                    scene->IncludeBounds(scene->Waypoints.back());
                }
            for (auto const& line : nav.RacingLines)
            {
                if (!line)
                    continue;
                NavLine out;
                out.Looping = line->Looping;
                out.Length = line->TotalLength;
                for (auto const& seg : line->Segments)
                    if (seg)
                        out.Points.push_back({seg->RacingLine.X, seg->RacingLine.Y, seg->RacingLine.Z});
                if (!out.Points.empty())
                    scene->RacingLines.push_back(std::move(out));
            }
            {
                NavRecord& rec = scene->Nav;
                rec.Present = true;
                rec.TotalTrackDist = nav.TotalTrackDist; rec.LowestPoint = nav.LowestPoint; rec.HighestPoint = nav.HighestPoint;
                std::map<void const*, int> wpIndex, linkIndex, markerIndex;
                for (std::size_t i = 0; i < nav.Waypoints.size(); ++i) wpIndex[nav.Waypoints[i].get()] = static_cast<int>(i);
                for (std::size_t i = 0; i < nav.Links.size(); ++i) linkIndex[nav.Links[i].get()] = static_cast<int>(i);
                for (std::size_t i = 0; i < nav.TrackMarkers.size(); ++i) markerIndex[nav.TrackMarkers[i].get()] = static_cast<int>(i);
                auto v3 = [](SlLib::Math::Vector3 const& v) { return Vec3{v.X, v.Y, v.Z}; };
                for (auto const& w : nav.Waypoints)
                {
                    NavWaypointRec r;
                    if (w) { r.Pos = v3(w->Pos); r.Dir = v3(w->Dir); r.Up = v3(w->Up); r.Name = w->Name; r.TrackDist = w->TrackDist; r.TargetSpeed = w->TargetSpeed; r.SnowLevel = w->SnowLevel; r.Flags = w->Flags; r.Permissions = w->Permissions; }
                    rec.Waypoints.push_back(std::move(r));
                }
                for (auto const& l : nav.Links)
                {
                    NavLinkRec r;
                    if (l)
                    {
                        r.Right = v3(l->Right); r.Left = v3(l->Left); r.FromToNormal = v3(l->FromToNormal); r.Length = l->Length; r.Width = l->Width;
                        // SlLib names these pointers in reverse of PC v8 racing-line order.
                        if (auto it = wpIndex.find(nav.Version == 8 ? l->To : l->From); it != wpIndex.end()) r.From = it->second;
                        if (auto it = wpIndex.find(nav.Version == 8 ? l->From : l->To); it != wpIndex.end()) r.To = it->second;
                    }
                    rec.Links.push_back(r);
                }
                for (auto const& line : nav.RacingLines)
                {
                    NavRacingLineRec r;
                    if (line)
                    {
                        r.Looping = line->Looping; r.Permissions = line->Permissions; r.TotalLength = line->TotalLength; r.TotalBaseTime = line->TotalBaseTime;
                        for (auto const& sg : line->Segments)
                        {
                            NavSegRec s;
                            if (sg)
                            {
                                s.Line = v3(sg->RacingLine); s.SafeLine = v3(sg->SafeRacingLine); s.Scalar = sg->RacingLineScalar; s.SafeScalar = sg->SafeRacingLineScalar;
                                s.Length = sg->RacingLineLength; s.TurnType = sg->TurnType; s.SmoothLeft = sg->SmoothSideLeft; s.SmoothRight = sg->SmoothSideRight;
                                if (auto it = linkIndex.find(sg->Link.get()); it != linkIndex.end()) s.Link = it->second;
                            }
                            r.Segments.push_back(s);
                        }
                    }
                    rec.RacingLines.push_back(std::move(r));
                }
                for (auto const& m : nav.TrackMarkers)
                {
                    NavMarkerRec r;
                    if (m)
                    {
                        r.Pos = v3(m->Pos); r.Dir = v3(m->Dir); r.Up = v3(m->Up); r.Type = m->Type; r.Radius = m->Radius; r.Value = m->Value; r.TrackDist = m->TrackDist;
                        r.JumpSpeed = m->JumpSpeedPercentage; r.Flags = m->Flags; r.Text = m->Text;
                        if (auto it = wpIndex.find(m->Waypoint.get()); it != wpIndex.end()) r.Waypoint = it->second;
                        if (auto it = markerIndex.find(m->LinkedTrackMarker.get()); it != markerIndex.end()) r.Linked = it->second;
                    }
                    rec.Markers.push_back(std::move(r));
                }
                for (auto const& st : nav.NavStarts)
                {
                    NavStartRec r;
                    if (st)
                    {
                        r.DriveMode = st->DriveMode;
                        if (auto it = markerIndex.find(st->TrackMarker.get()); it != markerIndex.end()) r.Marker = it->second;
                    }
                    rec.Starts.push_back(r);
                }
            }
            scene->NavLinks = static_cast<int>(nav.Links.size());
            scene->NavStarts = static_cast<int>(nav.NavStarts.size());
            log("[Scene] Navigation: " + std::to_string(scene->Waypoints.size()) + " waypoints, " +
                std::to_string(scene->RacingLines.size()) + " racing lines, " + std::to_string(scene->NavLinks) + " links");
        }
        else
            log("[Scene] Navigation: " + err);
    }

    {
        SlLib::SumoTool::Siff::LogicData logic;
        SeEditor::LogicProbeInfo info;
        std::string err;
        if (SeEditor::LoadLogicFromSifChunks(parsed->Chunks, logic, info, err))
        {
            for (auto const& t : logic.Triggers)
                if (t)
                {
                    scene->Triggers.push_back({t->Position.X, t->Position.Y, t->Position.Z});
                    TriggerRecord tr;
                    tr.NameHash = t->NameHash; tr.Flags = t->Flags;
                    tr.Position = {t->Position.X, t->Position.Y, t->Position.Z, t->Position.W};
                    tr.Normal = {t->Normal.X, t->Normal.Y, t->Normal.Z, t->Normal.W};
                    SlLib::Math::Vector4 const* vs[4] = {&t->Vertex0, &t->Vertex1, &t->Vertex2, &t->Vertex3};
                    for (int k = 0; k < 4; ++k) tr.Vertices[static_cast<std::size_t>(k)] = {vs[k]->X, vs[k]->Y, vs[k]->Z, vs[k]->W};
                    for (int k = 0; k < t->NumAttributes; ++k)
                    {
                        std::size_t ai = static_cast<std::size_t>(t->AttributeStartIndex + k);
                        if (ai < logic.Attributes.size() && logic.Attributes[ai])
                            tr.Attributes.push_back({logic.Attributes[ai]->NameHash, logic.Attributes[ai]->PackedValue});
                    }
                    scene->TriggerRecords.push_back(std::move(tr));
                }
            for (auto const& l : logic.Locators)
                if (l)
                {
                    scene->Locators.push_back({l->PositionAsFloats.X, l->PositionAsFloats.Y, l->PositionAsFloats.Z});
                    LocatorRecord r;
                    r.GroupHash = l->GroupNameHash; r.LocatorHash = l->LocatorNameHash; r.ForestHash = l->MeshForestNameHash; r.TreeHash = l->MeshTreeNameHash;
                    r.SetupHash = l->SetupObjectNameHash; r.AnimInstanceHash = l->AnimatedInstanceNameHash; r.SubDataHash = l->SubDataHash;
                    r.Flags = l->Flags; r.Health = l->Health;
                    r.SequenceStart = l->SequenceStartFrameMultiplier; r.SequenceInterSpawn = l->SequencerInterSpawnMultiplier; r.PlaybackSpeed = l->AnimatedInstancePlaybackSpeed;
                    r.Position = {l->PositionAsFloats.X, l->PositionAsFloats.Y, l->PositionAsFloats.Z, l->PositionAsFloats.W};
                    r.Rotation = {l->RotationAsFloats.X, l->RotationAsFloats.Y, l->RotationAsFloats.Z, l->RotationAsFloats.W};
                    scene->LocatorRecords.push_back(r);
                }
            // Locators that reference a forest tree place an instance of it (items, props).
            int withTree = 0, matched = 0;
            std::map<std::string, int> perTree;
            for (auto const& l : logic.Locators)
            {
                if (!l)
                    continue;
                if (l->MeshTreeNameHash == 0)
                {
                    scene->LooseLocators.push_back({l->PositionAsFloats.X, l->PositionAsFloats.Y, l->PositionAsFloats.Z});
                    continue;
                }
                ++withTree;
                // The tree hash identifies the model; the "forest" hash of the locator is not the forest's name hash
                // (Billy Hatcher: every locator tree is in item.Forest, none of the forest hashes match) - so a forest
                // with a matching hash is preferred, otherwise any forest holding that tree.
                bool found = false;
                for (int pass = 0; pass < 2 && !found; ++pass)
                    for (std::size_t fi = 0; fi < scene->Forests.size() && !found; ++fi)
                    {
                        auto const& f = scene->Forests[fi];
                        bool forestMatch = l->MeshForestNameHash == f.Hash || l->MeshForestNameHash == SlLib::Utilities::sumoHash(f.Name);
                        if (pass == 0 && !forestMatch)
                            continue;
                        for (std::size_t ti = 0; ti < f.TreeHashes.size(); ++ti)
                            if (f.TreeHashes[ti] == l->MeshTreeNameHash || f.TreeNameHashes[ti] == l->MeshTreeNameHash)
                            {
                                TreeInstance inst;
                                inst.Forest = static_cast<int>(fi);
                                inst.Tree = static_cast<int>(ti);
                                inst.Position = {l->PositionAsFloats.X, l->PositionAsFloats.Y, l->PositionAsFloats.Z};
                                inst.Rotation = {l->RotationAsFloats.X, l->RotationAsFloats.Y, l->RotationAsFloats.Z, l->RotationAsFloats.W};
                                scene->Instances.push_back(inst);
                                ++matched;
                                std::string tn;
                                for (auto const& t : f.TreeObjects) if (t.Tree == static_cast<int>(ti)) tn = t.Name;
                                ++perTree[f.Name + "/" + tn];
                                found = true;
                                break;
                            }
                    }
                if (!found)
                    scene->LooseLocators.push_back({l->PositionAsFloats.X, l->PositionAsFloats.Y, l->PositionAsFloats.Z});
            }
            std::string summary;
            for (auto const& [n, c] : perTree) summary += " " + n + " x" + std::to_string(c);
            log("[Scene] Locators referencing a tree: " + std::to_string(withTree) + ", matched " + std::to_string(matched) + ":" + summary);
            log("[Scene] Logic: " + std::to_string(scene->Triggers.size()) + " triggers, " +
                std::to_string(scene->Locators.size()) + " locators");
        }
        else
            log("[Scene] Logic: " + err);
    }

    log("[Scene] Loaded " + trackFile + " in " + since(t0));
    return scene;
}

std::unique_ptr<TrackScene> LoadTrackScene(std::filesystem::path const& tracksPack, std::string const& trackFile,
                                           LogFn const& log, std::string& error)
{
    using Clock = std::chrono::steady_clock;
    auto t0 = Clock::now();
    auto since = [&](Clock::time_point from) {
        return std::to_string(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - from).count()) + " ms";
    };

    std::vector<std::uint8_t> zif, zig;
    try
    {
        SlLib::Filesystem::SsrPackFile pack(tracksPack);
        std::string zifPath = EntryPath(trackFile, ".zif"), zigPath = EntryPath(trackFile, ".zig");
        if (!pack.DoesFileExist(zifPath))
        {
            error = "Track '" + trackFile + "' is not in " + tracksPack.filename().string();
            return nullptr;
        }
        zif = pack.GetFile(zifPath);
        if (pack.DoesFileExist(zigPath))
            zig = pack.GetFile(zigPath);
    }
    catch (std::exception const& e)
    {
        error = std::string("Cannot read pack: ") + e.what();
        return nullptr;
    }
    log("[Scene] Read " + trackFile + ": zif " + std::to_string(zif.size() / 1024) + " KB, zig " +
        std::to_string(zig.size() / 1024) + " KB (" + since(t0) + ")");

    std::vector<std::uint8_t> sif, gpu;
    if (!SeEditor::Xpac::DecodeZifZig(zif, sif, error))
        return nullptr;
    if (!zig.empty() && !SeEditor::Xpac::DecodeZifZig(zig, gpu, error))
        return nullptr;
    log("[Scene] Decoded: sif " + std::to_string(sif.size() / 1024) + " KB, gpu " + std::to_string(gpu.size() / 1024) +
        " KB (" + since(t0) + ")");

    return LoadTrackSceneFromBuffers(sif, gpu, trackFile, tracksPack.filename().string() + "::" + EntryPath(trackFile, ".zif"), log, error);
}

namespace {

// How noisy the top mip of a DDS is: mean colour step between neighbouring blocks (DXT: the first endpoint colour) or pixels.
// Real images stay below ~13, mis-located data (noise) lands above ~19.
float DdsNoise(std::vector<std::uint8_t> const& dds)
{
    if (dds.size() < 128 + 16)
        return 0.0f;
    auto rd = [&](std::size_t o) { return static_cast<std::uint32_t>(dds[o]) | (static_cast<std::uint32_t>(dds[o + 1]) << 8) | (static_cast<std::uint32_t>(dds[o + 2]) << 16) | (static_cast<std::uint32_t>(dds[o + 3]) << 24); };
    std::uint32_t h = rd(12), w = rd(16), fourcc = rd(84);
    auto const* d = dds.data() + 128;
    std::size_t avail = dds.size() - 128;
    bool dxt1 = fourcc == 0x31545844u, dxt3 = fourcc == 0x33545844u, dxt5 = fourcc == 0x35545844u;
    if (dxt1 || dxt3 || dxt5)
    {
        std::size_t bs = dxt1 ? 8 : 16, off = dxt1 ? 0 : 8, bw = std::max<std::size_t>(1, w / 4), bh = std::max<std::size_t>(1, h / 4);
        if (bw < 2 || bw * bh * bs > avail)
            return 0.0f;
        auto col = [&](std::size_t bx, std::size_t by, float* rgb) {
            std::uint8_t const* p = d + (by * bw + bx) * bs + off;
            unsigned c = p[0] | (p[1] << 8);
            rgb[0] = static_cast<float>((c >> 11) & 31) * 8.0f; rgb[1] = static_cast<float>((c >> 5) & 63) * 4.0f; rgb[2] = static_cast<float>(c & 31) * 8.0f;
        };
        double sum = 0; std::size_t n = 0;
        for (std::size_t y = 0; y < bh; ++y)
            for (std::size_t x = 0; x + 1 < bw; ++x)
            {
                float a[3], b[3];
                col(x, y, a); col(x + 1, y, b);
                sum += std::fabs(a[0] - b[0]) + std::fabs(a[1] - b[1]) + std::fabs(a[2] - b[2]); n += 3;
            }
        return n ? static_cast<float>(sum / static_cast<double>(n)) : 0.0f;
    }
    if (w < 2 || static_cast<std::size_t>(w) * h * 4 > avail)
        return 0.0f;
    double sum = 0; std::size_t n = 0;
    for (std::size_t y = 0; y < h; y += 2)
        for (std::size_t x = 0; x + 1 < w; ++x)
        {
            std::uint8_t const* p = d + (y * w + x) * 4;
            sum += std::abs(int(p[0]) - int(p[4])) + std::abs(int(p[1]) - int(p[5])) + std::abs(int(p[2]) - int(p[6])); n += 3;
        }
    return n ? static_cast<float>(sum / static_cast<double>(n)) : 0.0f;
}

// 16x16 grid of average colours of the top mip (DXT: mean of the two endpoint colours per block), for comparing two versions of a texture
bool DdsThumb(std::vector<std::uint8_t> const& dds, float* out)
{
    if (dds.size() < 128 + 16)
        return false;
    auto rd = [&](std::size_t o) { return static_cast<std::uint32_t>(dds[o]) | (static_cast<std::uint32_t>(dds[o + 1]) << 8) | (static_cast<std::uint32_t>(dds[o + 2]) << 16) | (static_cast<std::uint32_t>(dds[o + 3]) << 24); };
    std::size_t h = rd(12), w = rd(16);
    std::uint32_t fourcc = rd(84);
    auto const* d = dds.data() + 128;
    std::size_t avail = dds.size() - 128;
    bool dxt1 = fourcc == 0x31545844u, dxt3 = fourcc == 0x33545844u, dxt5 = fourcc == 0x35545844u;
    std::size_t gw, gh;
    std::vector<float> cell;
    if (dxt1 || dxt3 || dxt5)
    {
        std::size_t bs = dxt1 ? 8 : 16, off = dxt1 ? 0 : 8;
        gw = std::max<std::size_t>(1, w / 4); gh = std::max<std::size_t>(1, h / 4);
        if (gw * gh * bs > avail) return false;
        cell.resize(gw * gh * 3);
        for (std::size_t i = 0; i < gw * gh; ++i)
        {
            std::uint8_t const* p = d + i * bs + off;
            unsigned c0 = p[0] | (p[1] << 8), c1 = p[2] | (p[3] << 8);
            float r = (static_cast<float>((c0 >> 11) & 31) + static_cast<float>((c1 >> 11) & 31)) * 4.0f;
            float g = (static_cast<float>((c0 >> 5) & 63) + static_cast<float>((c1 >> 5) & 63)) * 2.0f;
            float b = (static_cast<float>(c0 & 31) + static_cast<float>(c1 & 31)) * 4.0f;
            cell[i * 3] = r; cell[i * 3 + 1] = g; cell[i * 3 + 2] = b;
        }
    }
    else
    {
        gw = w; gh = h;
        if (gw * gh * 4 > avail) return false;
        cell.resize(gw * gh * 3);
        for (std::size_t i = 0; i < gw * gh; ++i)
        { cell[i * 3] = d[i * 4 + 2]; cell[i * 3 + 1] = d[i * 4 + 1]; cell[i * 3 + 2] = d[i * 4]; }
    }
    for (int ty = 0; ty < 16; ++ty)
        for (int tx = 0; tx < 16; ++tx)
        {
            std::size_t x0 = tx * gw / 16, x1 = std::max(x0 + 1, (tx + 1) * gw / 16), y0 = ty * gh / 16, y1 = std::max(y0 + 1, (ty + 1) * gh / 16);
            double acc[3] = {0, 0, 0}; std::size_t n = 0;
            for (std::size_t y = y0; y < y1 && y < gh; ++y)
                for (std::size_t x = x0; x < x1 && x < gw; ++x)
                { for (int k = 0; k < 3; ++k) acc[k] += cell[(y * gw + x) * 3 + k]; ++n; }
            for (int k = 0; k < 3; ++k) out[(ty * 16 + tx) * 3 + k] = n ? static_cast<float>(acc[k] / static_cast<double>(n)) : 0.0f;
        }
    return true;
}

std::vector<std::uint8_t> FlatDds(std::uint8_t r, std::uint8_t g, std::uint8_t b)
{
    std::vector<std::uint8_t> out(128 + 4 * 4 * 4, 0);
    auto put = [&](std::size_t o, std::uint32_t v) { for (int i = 0; i < 4; ++i) out[o + i] = static_cast<std::uint8_t>(v >> (8 * i)); };
    put(0, 0x20534444u); put(4, 124); put(8, 0x1007u | 0x8u); put(12, 4); put(16, 4); put(20, 16); put(28, 1);
    put(76, 32); put(80, 0x41); put(88, 32); put(92, 0x00FF0000u); put(96, 0x0000FF00u); put(100, 0x000000FFu); put(104, 0xFF000000u); put(108, 0x1000u);
    for (int i = 0; i < 16; ++i) { out[128 + i * 4] = b; out[128 + i * 4 + 1] = g; out[128 + i * 4 + 2] = r; out[128 + i * 4 + 3] = 255; }
    return out;
}

void RepairPs3Textures(TrackScene& scene, std::string const& trackName, std::filesystem::path const& referencePack, LogFn const& log)
{
    std::map<std::string, SceneTexture const*> byName;
    std::unique_ptr<TrackScene> ref;
    if (!referencePack.empty() && std::filesystem::exists(referencePack) && TrackExistsInPack(referencePack, trackName))
    {
        std::string err;
        ref = LoadTrackScene(referencePack, trackName, [](std::string const&) {}, err);
        if (ref)
            for (auto const& t : ref->Textures)
                byName.emplace(t.Name, &t);
    }
    int fromRef = 0, flat = 0;
    std::vector<std::string> notes;
    for (std::size_t i = 0; i < scene.Textures.size(); ++i)
    {
        auto& t = scene.Textures[i];
        if (t.Cubemap)
            continue;
        float noise = DdsNoise(t.Dds);
        auto it = byName.find(t.Name);
        bool differs = false;
        if (it != byName.end())
        {
            float a[768], b[768];
            if (DdsThumb(t.Dds, a) && DdsThumb(it->second->Dds, b))
            {
                double diff = 0;
                for (int k = 0; k < 768; ++k) diff += std::fabs(a[k] - b[k]);
                diff /= 768.0;
                differs = diff > 28.0;
                if (std::getenv("GSSAR_TEXDIFF")) log("[TexDiff] " + t.Name + " diff " + std::to_string(diff) + " noise " + std::to_string(noise));
            }
        }
        if (it != byName.end() && (differs || noise > 18.0f))
        {
            auto const& r = *it->second;
            t.Dds = r.Dds; t.Width = r.Width; t.Height = r.Height; t.Mips = r.Mips; t.Format = r.Format; t.Cubemap = r.Cubemap;
            ++fromRef;
            continue;
        }
        if (noise < 27.0f)
            continue; // borderline and no reference: keep what was decoded
        std::string up = t.Name;
        for (char& c : up) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
        bool normal = up.find("_N.") != std::string::npos;
        t.Dds = normal ? FlatDds(128, 128, 255) : FlatDds(128, 128, 128);
        t.Width = t.Height = 4; t.Mips = 1; t.Format = "RGBA8";
        ++flat;
    }
    if (fromRef || flat)
        log("[Scene] PS3 textures that do not decode to an image: " + std::to_string(fromRef) + " replaced by the PC track's textures, " + std::to_string(flat) + " flat");
}

} // namespace

std::unique_ptr<TrackScene> LoadTrackSceneFromFiles(std::filesystem::path const& sifFile, LogFn const& log, std::string& error,
                                                    std::filesystem::path const& referencePack)
{
    namespace fs = std::filesystem;
    auto lower = [](std::string s) { for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c))); return s; };
    std::string ext = lower(sifFile.extension().string());
    bool packed = ext == ".zif";
    fs::path gpuFile = sifFile;
    gpuFile.replace_extension(packed ? ".zig" : ".sig");
    auto readFile = [&](fs::path const& p, std::vector<std::uint8_t>& out) {
        std::ifstream in(p, std::ios::binary);
        if (!in) return false;
        out.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        return true;
    };
    std::vector<std::uint8_t> sifRaw, gpuRaw;
    if (!readFile(sifFile, sifRaw))
    {
        error = "cannot read " + sifFile.string();
        return nullptr;
    }
    bool haveGpu = readFile(gpuFile, gpuRaw);
    log("[Scene] Read " + sifFile.filename().string() + ": " + std::to_string(sifRaw.size() / 1024) + " KB, " +
        (haveGpu ? gpuFile.filename().string() + " " + std::to_string(gpuRaw.size() / 1024) + " KB" : std::string("no gpu file next to it")));
    std::vector<std::uint8_t> sif, gpu;
    if (packed)
    {
        if (!SeEditor::Xpac::DecodeZifZig(sifRaw, sif, error))
            return nullptr;
        if (haveGpu && !SeEditor::Xpac::DecodeZifZig(gpuRaw, gpu, error))
            return nullptr;
    }
    else
    {
        sif = std::move(sifRaw);
        gpu = std::move(gpuRaw);
    }
    auto scene = LoadTrackSceneFromBuffers(sif, gpu, sifFile.stem().string(), sifFile.string(), log, error);
    if (scene && scene->Ps3)
        RepairPs3Textures(*scene, sifFile.stem().string(), referencePack, log);
    return scene;
}


} // namespace GSSAR::Backend

namespace GSSAR::Backend {

static Matrix4x4 Ident()
{
    Matrix4x4 m{};
    for (std::size_t i = 0; i < 4; ++i) m(i, i) = 1.0f;
    return m;
}

static std::vector<std::array<float, 16>> PoseMatrices(AnimClip const& clip, int frame, bool skin)
{
    std::vector<std::array<float, 16>> out;
    if (!clip.Decoded || clip.Frames <= 0 || clip.Bones <= 0)
        return out;
    frame = std::max(0, std::min(frame, clip.Frames - 1));
    std::size_t n = clip.Parents.size();
    auto trs = [](float const* p) {
        return BuildLocalMatrix(Vector4{p[0], p[1], p[2], 0}, Vector4{p[3], p[4], p[5], p[6]}, Vector4{p[7], p[8], p[9], 1});
    };
    std::vector<Matrix4x4> bindLocal(n), animLocal(n);
    for (std::size_t i = 0; i < n; ++i)
    {
        bindLocal[i] = (i * 10 + 9 < clip.BindTrs.size()) ? trs(&clip.BindTrs[i * 10]) : Ident();
        if (static_cast<int>(i) < clip.Bones)
            animLocal[i] = trs(&clip.Samples[(static_cast<std::size_t>(frame) * clip.Bones + i) * 10]);
        else
            animLocal[i] = bindLocal[i];
    }
    auto worldOf = [&](std::vector<Matrix4x4> const& local) {
        std::vector<Matrix4x4> world(n);
        std::vector<char> st(n, 0);
        std::function<Matrix4x4(int)> get = [&](int i) -> Matrix4x4 {
            if (i < 0 || static_cast<std::size_t>(i) >= n) return Ident();
            auto u = static_cast<std::size_t>(i);
            if (st[u] == 2) return world[u];
            if (st[u] == 1) return local[u];
            st[u] = 1;
            int p = clip.Parents[u];
            world[u] = (p >= 0 && static_cast<std::size_t>(p) < n) ? SlLib::Math::Multiply(get(p), local[u]) : local[u];
            st[u] = 2;
            return world[u];
        };
        for (std::size_t i = 0; i < n; ++i) get(static_cast<int>(i));
        return world;
    };
    auto bindWorld = worldOf(bindLocal);
    auto animWorld = worldOf(animLocal);
    out.resize(n);
    for (std::size_t i = 0; i < n; ++i)
    {
        Matrix4x4 m = skin ? SlLib::Math::Multiply(animWorld[i], SlLib::Math::Invert(bindWorld[i])) : animWorld[i];
        for (int r = 0; r < 4; ++r)
            for (int c = 0; c < 4; ++c)
            {
                float v = m(static_cast<std::size_t>(r), static_cast<std::size_t>(c));
                out[i][static_cast<std::size_t>(r * 4 + c)] = std::isfinite(v) ? v : (r == c ? 1.0f : 0.0f);
            }
    }
    return out;
}

std::vector<std::array<float,16>> AnimationPalette(AnimClip const& clip, int frame) {
    return PoseMatrices(clip,frame,true);
}
std::vector<std::array<float,16>> AnimationWorld(AnimClip const& clip, int frame) {
    return PoseMatrices(clip,frame,false);
}

} // namespace GSSAR::Backend

namespace GSSAR::Backend {

// Developer dump (gssar_probe tree): LOD structure, vertex declarations, materials and texture transforms of one tree.
static std::map<int, int> g_primTypes;
static int g_primOdd = 0;
static std::map<int, int> g_posTypes;
static int g_bias = 0, g_extra = 0;
static std::map<int, int> g_idxRatio;

void DumpForestTree(std::filesystem::path const& pack, std::string const& track, std::string const& treeFilter, LogFn const& log)
{
    std::string error;
    SlLib::Filesystem::SsrPackFile p(pack);
    auto zif = p.GetFile("Resource/Tracks/" + track + ".zif");
    auto zig = p.GetFile("Resource/Tracks/" + track + ".zig");
    std::vector<std::uint8_t> sif, gpu;
    SeEditor::Xpac::DecodeZifZig(zif, sif, error);
    SeEditor::Xpac::DecodeZifZig(zig, gpu, error);
    auto parsed = SeEditor::ParseSifFile(std::span<const std::uint8_t>(sif.data(), sif.size()), error);
    if (!parsed) { log("parse failed: " + error); return; }
    int lodBranches = 0, lodWithMesh = 0, multiThreshold = 0;
    for (auto const& chunk : parsed->Chunks)
    {
        if (chunk.TypeValue != MakeTypeCode('F', 'O', 'R', 'E'))
            continue;
        std::vector<SlLib::Resources::Database::SlResourceRelocation> relocs;
        for (auto o : chunk.Relocations) relocs.push_back({static_cast<int>(o), 0});
        SlLib::Serialization::ResourceLoadContext ctx(std::span<const std::uint8_t>(chunk.Data.data(), chunk.Data.size()),
                                                      std::span<const std::uint8_t>(gpu.data(), gpu.size()), std::move(relocs));
        SlLib::Resources::Database::SlPlatform win32("win32", false, false, 0);
        ctx.Platform = &win32;
        SeEditor::Forest::ForestLibrary lib;
        lib.Load(ctx);
        for (auto const& e : lib.Forests)
        {
            if (!e.Forest) continue;
            int ti = -1;
            for (auto const& tree : e.Forest->Trees)
            {
                ++ti;
                if (!tree) continue;
                std::string tname;
                for (auto const& b : tree->Branches) if (b && b->Parent < 0) { tname = b->Name; break; }
                for (auto const& b : tree->Branches)
                    if (b && b->Mesh)
                        for (auto const& pr : b->Mesh->Primitives)
                        {
                            if (pr && pr->NumIndices > 0) ++g_idxRatio[static_cast<int>(pr->IndexData.size() * 10 / static_cast<std::size_t>(pr->NumIndices))];
                            if (pr) { ++g_primTypes[pr->Unknown_0x9c]; if (pr->NumIndices % 3) ++g_primOdd; if (pr->VertexStream) { for (auto const& a : pr->VertexStream->AttributeStreamsInfo) if (a.Usage == SeEditor::Forest::D3DDeclUsage::Position) ++g_posTypes[a.Stream * 100 + static_cast<int>(a.Type)]; if (pr->VertexStream->StreamBias) { ++g_bias; auto const& vs = *pr->VertexStream; auto rd = [&](std::size_t o) { float f = 0; if (o + 4 <= vs.Stream.size()) std::memcpy(&f, vs.Stream.data() + o, 4); return f; }; float a0 = 1e30f, a1 = -1e30f, b0 = 1e30f, b1 = -1e30f; for (int vi = 0; vi < vs.VertexCount; ++vi) { std::size_t base = static_cast<std::size_t>(vi) * vs.VertexStride; float xa = rd(base), xb = rd(base + static_cast<std::size_t>(vs.StreamBias)); a0 = std::min(a0, xa); a1 = std::max(a1, xa); b0 = std::min(b0, xb); b1 = std::max(b1, xb); } if (g_bias <= 6) log("  bias " + std::to_string(vs.StreamBias) + " stride " + std::to_string(vs.VertexStride) + " verts " + std::to_string(vs.VertexCount) + " streamBytes " + std::to_string(vs.Stream.size()) + " x-range no-bias [" + std::to_string(a0) + ".." + std::to_string(a1) + "] with-bias [" + std::to_string(b0) + ".." + std::to_string(b1) + "]"); } if (!pr->VertexStream->ExtraStream.empty()) ++g_extra; } }
                        }
                for (auto const& b : tree->Branches)
                    if (b && b->Lod)
                    {
                        ++lodBranches;
                        if (b->Mesh) ++lodWithMesh;
                        if (b->Lod->Thresholds.size() > 1) ++multiThreshold;
                    }
                if (treeFilter.empty() || tname.find(treeFilter) == std::string::npos)
                    continue;
                log("== " + e.Name + " tree " + std::to_string(ti) + " " + tname + " branches " + std::to_string(tree->Branches.size()) +
                    " texTransforms " + std::to_string(tree->DefaultTextureTransforms.size()));
                for (auto const& tt : tree->DefaultTextureTransforms)
                    log("  texTransform pos " + std::to_string(tt.PosU) + "," + std::to_string(tt.PosV) + " angle " + std::to_string(tt.Angle) +
                        " scale " + std::to_string(tt.ScaleU) + "," + std::to_string(tt.ScaleV));
                for (std::size_t bi = 0; bi < tree->Branches.size(); ++bi)
                {
                    auto const& b = tree->Branches[bi];
                    if (!b) continue;
                    std::string line = "  b" + std::to_string(bi) + " " + b->Name + " parent " + std::to_string(b->Parent) +
                                       (b->Mesh ? " mesh(" + std::to_string(b->Mesh->Primitives.size()) + " prims, bones " +
                                                      std::to_string(b->Mesh->BoneMatrixIndices.size()) + ")" : std::string());
                    if (b->Lod)
                    {
                        line += " lod:";
                        for (auto const& th : b->Lod->Thresholds)
                            if (th) line += " [d " + std::to_string(th->ThresholdDistance) + " child " + std::to_string(th->ChildBranch) +
                                            (th->Mesh ? " prims " + std::to_string(th->Mesh->Primitives.size()) : std::string(" nomesh")) + "]";
                    }
                    log(line);
                    auto dumpMesh = [&](std::shared_ptr<SeEditor::Forest::SuRenderMesh> const& m) {
                        if (!m) return;
                        for (auto const& pr : m->Primitives)
                        {
                            if (!pr) continue;
                            std::string pl = "    prim idx " + std::to_string(pr->NumIndices) + " type " + std::to_string(pr->Unknown_0x9c);
                            if (pr->VertexStream)
                            {
                                pl += " verts " + std::to_string(pr->VertexStream->VertexCount) + " stride " + std::to_string(pr->VertexStream->VertexStride) + " decl:";
                                for (auto const& a : pr->VertexStream->AttributeStreamsInfo)
                                    pl += " [s" + std::to_string(a.Stream) + " o" + std::to_string(a.Offset) + " t" + std::to_string(static_cast<int>(a.Type)) +
                                          " u" + std::to_string(static_cast<int>(a.Usage)) + "." + std::to_string(a.UsageIndex) + "]";
                            }
                            if (pr->Material)
                            {
                                pl += " mat " + pr->Material->Name + " tex:";
                                for (auto const& t : pr->Material->Textures)
                                    pl += " " + (t && t->TextureResource ? t->TextureResource->Name : std::string("-"));
                            }
                            if (pr->VertexStream)
                            {
                                auto vs = DecodeVertices(*pr->VertexStream);
                                float u0 = 1e9f, u1 = -1e9f, v0 = 1e9f, v1 = -1e9f;
                                for (auto const& vv : vs) { u0 = std::min(u0, vv.U); u1 = std::max(u1, vv.U); v0 = std::min(v0, vv.V); v1 = std::max(v1, vv.V); }
                                pl += " uv [" + std::to_string(u0) + ".." + std::to_string(u1) + "] x [" + std::to_string(v0) + ".." + std::to_string(v1) + "]";
                                if (vs.size() > 2) pl += " v0uv " + std::to_string(vs[0].U) + "," + std::to_string(vs[0].V) + " v1uv " + std::to_string(vs[1].U) + "," + std::to_string(vs[1].V);
                            }
                            pl += " uvmap:";
                            for (auto const& u : pr->TextureUvMaps)
                                if (u.In != 0xFF) pl += " (" + std::to_string(u.In) + "->" + std::to_string(u.Out) + " m" + std::to_string(u.Mat) + ")";
                            log(pl);
                        }
                    };
                    dumpMesh(b->Mesh);
                    if (b->Lod) for (auto const& th : b->Lod->Thresholds) if (th) dumpMesh(th->Mesh);
                }
            }
        }
    }
    log("prim types: " + [&] { std::string s; for (auto const& [t, n] : g_primTypes) s += " " + std::to_string(t) + ":" + std::to_string(n); return s; }() + "  | indices not multiple of 3: " + std::to_string(g_primOdd) + " | position stream*100+type:" + [&] { std::string s; for (auto const& [t, n] : g_posTypes) s += " " + std::to_string(t) + ":" + std::to_string(n); return s; }() + " | indexbytes*10/numIndices:" + [&] { std::string s; for (auto const& [t, n] : g_idxRatio) s += " " + std::to_string(t) + ":" + std::to_string(n); return s; }() + " | streamBias " + std::to_string(g_bias) + " extraStream " + std::to_string(g_extra));
    log("LOD branches " + std::to_string(lodBranches) + ", with own mesh too " + std::to_string(lodWithMesh) + ", with >1 threshold " + std::to_string(multiThreshold));
}

} // namespace GSSAR::Backend

namespace GSSAR::Backend {

void DumpChunks(std::filesystem::path const& pack, std::string const& track, LogFn const& log)
{
    std::string error;
    SlLib::Filesystem::SsrPackFile p(pack);
    for (char const* ext : {".zif", ".zig"})
    {
        auto raw = p.GetFile("Resource/Tracks/" + track + ext);
        std::vector<std::uint8_t> data;
        SeEditor::Xpac::DecodeZifZig(raw, data, error);
        auto parsed = SeEditor::ParseSifFile(std::span<const std::uint8_t>(data.data(), data.size()), error);
        if (!parsed) { log(std::string(ext) + ": not a SIF (" + error + "), " + std::to_string(data.size()) + " bytes"); continue; }
        for (auto const& c : parsed->Chunks)
        {
            char t[5] = {static_cast<char>(c.TypeValue & 0xFF), static_cast<char>((c.TypeValue >> 8) & 0xFF), static_cast<char>((c.TypeValue >> 16) & 0xFF), static_cast<char>((c.TypeValue >> 24) & 0xFF), 0};
            log(std::string(ext) + " " + t + " '" + c.Name + "' data " + std::to_string(c.Data.size()) + " relocs " + std::to_string(c.Relocations.size()));
        }
    }
}

} // namespace GSSAR::Backend

namespace GSSAR::Backend {

void DumpMaterials(std::filesystem::path const& pack, std::string const& track, LogFn const& log)
{
    std::string error;
    SlLib::Filesystem::SsrPackFile p(pack);
    std::string base = track.find('/') != std::string::npos ? track : "Resource/Tracks/" + track;
    auto zif = p.GetFile(base + ".zif");
    auto zig = p.GetFile(base + ".zig");
    std::vector<std::uint8_t> sif, gpu;
    SeEditor::Xpac::DecodeZifZig(zif, sif, error);
    SeEditor::Xpac::DecodeZifZig(zig, gpu, error);
    auto parsed = SeEditor::ParseSifFile(std::span<const std::uint8_t>(sif.data(), sif.size()), error);
    if (!parsed) return;
    for (auto const& chunk : parsed->Chunks)
    {
        if (chunk.TypeValue != MakeTypeCode('F', 'O', 'R', 'E'))
            continue;
        std::vector<SlLib::Resources::Database::SlResourceRelocation> relocs;
        for (auto o : chunk.Relocations) relocs.push_back({static_cast<int>(o), 0});
        SlLib::Serialization::ResourceLoadContext ctx(std::span<const std::uint8_t>(chunk.Data.data(), chunk.Data.size()),
                                                      std::span<const std::uint8_t>(gpu.data(), gpu.size()), std::move(relocs));
        SlLib::Resources::Database::SlPlatform win32("win32", false, false, 0);
        ctx.Platform = &win32;
        SeEditor::Forest::ForestLibrary lib;
        lib.Load(ctx);
        std::map<std::string, std::string> seen;
        for (auto const& e : lib.Forests)
        {
            if (!e.Forest || (!std::getenv("GSSAR_MATFOREST") && e.Name != "track.Forest") || (std::getenv("GSSAR_MATFOREST") && e.Name != std::getenv("GSSAR_MATFOREST"))) continue;
            for (auto const& tree : e.Forest->Trees)
                if (tree)
                    for (auto const& b : tree->Branches)
                        if (b && b->Mesh)
                            for (auto const& pr : b->Mesh->Primitives)
                            {
                                if (!pr || !pr->Material) continue;
                                auto const& m = *pr->Material;
                                if (seen.count(m.Name)) continue;
                                char buf[512];
                                std::string texs;
                                for (auto const& t : m.Textures)
                                {
                                    if (!t || !t->TextureResource) { texs += " -"; continue; }
                                    auto const& d = t->TextureResource->ImageData;
                                    std::uint32_t four = d.size() > 0x58 ? (d[0x54] | (d[0x55] << 8) | (d[0x56] << 16) | (static_cast<std::uint32_t>(d[0x57]) << 24)) : 0;
                                    char fc[5] = {static_cast<char>(four & 0xFF), static_cast<char>((four >> 8) & 0xFF), static_cast<char>((four >> 16) & 0xFF), static_cast<char>(four >> 24), 0};
                                    texs += " " + t->TextureResource->Name + "(" + (four ? fc : "raw") + " f" + std::to_string(t->Flags) + ")";
                                }
                                std::snprintf(buf, sizeof(buf), "psf %08X layers %zu/%zu/%zu/%zu/%zu/%zu 44 %08X 48 %08X 4c %08X 51 %02X 54 %08X 64 %08X 68 %02X%02X%02X%02X floats %zu",
                                              static_cast<unsigned>(m.PixelShaderFlags), m.Layers[0].size(), m.Layers[1].size(), m.Layers[2].size(), m.Layers[3].size(), m.Layers[4].size(), m.Layers[5].size(),
                                              static_cast<unsigned>(m.Unknown_0x44), static_cast<unsigned>(m.Unknown_0x48), static_cast<unsigned>(m.Unknown_0x4c), m.Unknown_0x51,
                                              static_cast<unsigned>(m.Unknown_0x54), static_cast<unsigned>(m.Unknown_0x64), m.Unknown_0x68, m.Unknown_0x69, m.Unknown_0x6a, m.Unknown_0x6b, m.FloatList.size());
                                seen[m.Name] = buf;
                                std::string lay;
                                for (int li = 0; li < 6; ++li) { lay += " L" + std::to_string(li) + "["; for (int v : m.Layers[static_cast<std::size_t>(li)]) { char h[16]; std::snprintf(h, sizeof(h), "%X,", static_cast<unsigned>(v)); lay += h; } lay += "]"; }
                                std::string fl = " F["; for (float f : m.FloatList) fl += std::to_string(f).substr(0, 6) + ","; fl += "]";
                                log("   " + lay + fl);
                                log(m.Name + " | " + buf + " |" + texs);
                            }
        }
    }
}

} // namespace GSSAR::Backend





