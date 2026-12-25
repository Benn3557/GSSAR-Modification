#include "Backend/Ps3Edge.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace GSSAR::Backend {

namespace {

Ps3FailStats g_stats;

std::uint32_t Be32(std::span<const std::uint8_t> d, std::size_t o)
{
    if (o + 4 > d.size()) return 0;
    return (static_cast<std::uint32_t>(d[o]) << 24) | (static_cast<std::uint32_t>(d[o + 1]) << 16) | (static_cast<std::uint32_t>(d[o + 2]) << 8) | d[o + 3];
}

std::uint32_t Be16(std::span<const std::uint8_t> d, std::size_t o)
{
    if (o + 2 > d.size()) return 0;
    return (static_cast<std::uint32_t>(d[o]) << 8) | d[o + 1];
}

// MSB first bit reader: `count` bits starting at bit `start` of `d`
std::uint32_t Bits(std::span<const std::uint8_t> d, std::size_t start, unsigned count)
{
    std::uint32_t v = 0;
    for (unsigned i = 0; i < count; ++i)
    {
        std::size_t p = start + i;
        std::uint32_t bit = p / 8 < d.size() ? (d[p / 8] >> (7 - (p & 7))) & 1u : 0u;
        v = (v << 1) | bit;
    }
    return v;
}

// Slot table at chunk offset `table`, stream pointers relative to `base`. Strict: everything has to fit and the EDGE stream has to
// describe exactly the position count. Larger meshes keep their positions in two contiguous blocks (slot 14: the first 0x4000 bytes,
// slot 15: the rest, both rounded down to 16 bytes), so the vertex count is the one that makes the EDGE stream consistent.
bool TryPs3(std::span<const std::uint8_t> chunk, std::size_t table, std::uint32_t base, std::uint32_t vcHint, Ps3Primitive& out)
{
    if (table + 0x80 > chunk.size())
    {
        ++g_stats.TableOutOfRange;
        return false;
    }
    std::uint32_t pos14 = Be32(chunk, table + 0x70), ptr14 = Be32(chunk, table + 0x74);
    std::uint32_t pos15 = Be32(chunk, table + 0x78), ptr15 = Be32(chunk, table + 0x7C);
    std::uint32_t idxBytes = Be32(chunk, table + 0x40), idxPtr = Be32(chunk, table + 0x44);
    if (pos14 == 0 && idxBytes == 0)
    {
        ++g_stats.EmptySlots;
        return false;
    }
    std::uint64_t total = pos14;
    if (pos15 != 0 && ptr15 == ptr14 + pos14)
        total += pos15;
    if (total < 36 || total > 0x200000 || idxBytes < 8 || idxBytes > 0x100000)
    {
        ++g_stats.BadSizes;
        return false;
    }
    std::uint64_t posAt = static_cast<std::uint64_t>(ptr14) + base, idxAt = static_cast<std::uint64_t>(idxPtr) + base;
    if (posAt + total > chunk.size() || idxAt + idxBytes > chunk.size())
    {
        ++g_stats.PointerOutOfRange;
        return false;
    }
    Ps3Primitive tmp;
    bool ok = false;
    std::uint32_t vc = 0;
    // the stream sizes are rounded to 16 bytes (up for a single block, down for a split one), so the count is somewhere around total / 12
    // the vertex stream's own count first, then the candidates around total / 12
    auto tryCount = [&](std::uint64_t cand) {
        return cand >= 3 && DecodeEdgeIndices(chunk.subspan(static_cast<std::size_t>(idxAt), idxBytes), static_cast<std::uint32_t>(cand), tmp.Indices);
    };
    if (vcHint != 0 && tryCount(vcHint))
    {
        ok = true;
        vc = vcHint;
    }
    for (std::uint64_t cand = ok ? 1 : (total >= 15 ? (total - 15) / 12 : 0); cand <= (ok ? 0 : (total + 15) / 12 + 1); ++cand)
    {
        if (cand < 3)
            continue;
        if (DecodeEdgeIndices(chunk.subspan(static_cast<std::size_t>(idxAt), idxBytes), static_cast<std::uint32_t>(cand), tmp.Indices))
        {
            ok = true;
            vc = static_cast<std::uint32_t>(cand);
            break;
        }
    }
    if (!ok || posAt + static_cast<std::uint64_t>(vc) * 12 > chunk.size())
    {
        ++g_stats.EdgeMismatch;
        return false;
    }
    tmp.Positions.resize(static_cast<std::size_t>(vc) * 3);
    for (std::size_t i = 0; i < tmp.Positions.size(); ++i)
    {
        std::uint32_t bits = Be32(chunk, static_cast<std::size_t>(posAt) + i * 4);
        std::memcpy(&tmp.Positions[i], &bits, 4);
        if (!std::isfinite(tmp.Positions[i]) || std::fabs(tmp.Positions[i]) > 1e7f)
        {
            ++g_stats.EdgeMismatch;
            return false;
        }
    }
    // skinning: slot 12, 4 x (weight, palette index) per vertex (weights add up to 255)
    std::uint32_t skinBytes = Be32(chunk, table + 0x60), skinPtr = Be32(chunk, table + 0x64);
    std::uint64_t skinAt = static_cast<std::uint64_t>(skinPtr) + base;
    if (skinBytes + 15 >= static_cast<std::uint64_t>(vc) * 8 && skinBytes <= static_cast<std::uint64_t>(vc) * 8 + 16 && skinAt + static_cast<std::uint64_t>(vc) * 8 <= chunk.size())
        tmp.Skin.assign(chunk.begin() + static_cast<std::ptrdiff_t>(skinAt), chunk.begin() + static_cast<std::ptrdiff_t>(skinAt + static_cast<std::uint64_t>(vc) * 8));
    // slot 17 (+0x88): 12 bytes per vertex, the first word is the packed normal
    std::uint32_t nBytes = Be32(chunk, table + 0x88), nPtr = Be32(chunk, table + 0x8C);
    std::uint64_t nAt = static_cast<std::uint64_t>(nPtr) + base;
    if (nBytes >= static_cast<std::uint64_t>(vc) * 12 && nBytes <= static_cast<std::uint64_t>(vc) * 12 + 16 && nAt + static_cast<std::uint64_t>(vc) * 12 <= chunk.size())
    {
        tmp.PackedNormals.resize(vc);
        for (std::uint32_t i = 0; i < vc; ++i)
            tmp.PackedNormals[i] = Be32(chunk, static_cast<std::size_t>(nAt) + static_cast<std::size_t>(i) * 12);
    }
    out = std::move(tmp);
    return true;
}

} // namespace

Ps3FailStats& Ps3Stats() { return g_stats; }

bool DecodeEdgeIndices(std::span<const std::uint8_t> raw, std::uint32_t vertexCount, std::vector<std::uint32_t>& out)
{
    out.clear();
    if (raw.size() < 8 || vertexCount == 0)
        return false;
    std::uint32_t ooo = Be16(raw, 0), deltaOffset = Be16(raw, 2), control = Be16(raw, 4);
    unsigned bpd = raw[6];
    if (control == 0 || bpd > 16 || (bpd == 0 && ooo != 0) || 8 + control > raw.size())
        return false;
    std::size_t seqBits = static_cast<std::size_t>(control) * 8;
    std::size_t want = static_cast<std::size_t>(vertexCount) + ooo; // sequence entries the triangles must consume
    if (want > seqBits)
        return false;

    // the two bit triangle codes follow the control bytes; find the triangle count that consumes exactly `want` entries
    std::size_t twoOff = 8 + control;
    std::size_t consumed = 0, triangles = 0;
    for (;; ++triangles)
    {
        std::size_t byte = twoOff + triangles / 4;
        if (byte >= raw.size())
            return false;
        unsigned code = (raw[byte] >> (6 - 2 * (triangles & 3))) & 3u;
        consumed += code == 3 ? 3 : 1;
        if (consumed == want)
        {
            ++triangles;
            break;
        }
        if (consumed > want)
            return false;
    }

    std::size_t nOff = twoOff + (triangles * 2 + 7) / 8, nSize = (static_cast<std::size_t>(ooo) * bpd + 7) / 8;
    if (nOff + nSize > raw.size())
        return false;

    // out-of-sequence indices: deltas accumulated per lane (8 lanes)
    std::vector<std::uint32_t> deltas(ooo);
    std::uint32_t acc[8] = {};
    auto nBits = raw.subspan(nOff, nSize);
    for (std::uint32_t i = 0; i < ooo; ++i)
    {
        std::uint32_t v = Bits(nBits, static_cast<std::size_t>(i) * bpd, bpd);
        acc[i & 7] = (v - deltaOffset + acc[i & 7]) & 0xFFFFu;
        deltas[i] = acc[i & 7];
    }
    std::vector<std::uint32_t> seq;
    seq.reserve(want);
    std::uint32_t next = 0, di = 0;
    for (std::size_t b = 0; b < want; ++b)
    {
        if ((raw[8 + b / 8] >> (7 - (b & 7))) & 1u)
        {
            if (di >= ooo)
                return false;
            seq.push_back(deltas[di++]);
        }
        else
            seq.push_back(next++);
    }
    if (next != vertexCount) // every vertex is introduced exactly once, in order
        return false;

    std::size_t si = 0;
    out.reserve(triangles * 3);
    for (std::size_t t = 0; t < triangles; ++t)
    {
        unsigned code = (raw[twoOff + t / 4] >> (6 - 2 * (t & 3))) & 3u;
        if (code == 3)
        {
            out.insert(out.end(), {seq[si], seq[si + 1], seq[si + 2]});
            si += 3;
            continue;
        }
        if (out.size() < 3)
        {
            out.clear();
            return false;
        }
        std::size_t n3 = out.size();
        std::uint32_t a = out[n3 - 3], b = out[n3 - 2], c = out[n3 - 1], v = seq[si++];
        if (code == 2) out.insert(out.end(), {b, a, v});
        else if (code == 1) out.insert(out.end(), {c, b, v});
        else out.insert(out.end(), {a, c, v});
    }
    for (auto i : out)
        if (i >= vertexCount)
        {
            out.clear();
            return false;
        }
    return true;
}

bool DecodePs3Primitive(std::span<const std::uint8_t> chunk, std::uint32_t packedRel, std::uint32_t& base, Ps3Primitive& out, std::uint32_t vcHint)
{
    out = {};
    if (base != 0xFFFFFFFFu)
    {
        // Meshes with more than ~2600 vertices are split into segments: one 0x100 byte slot table each, back to back, every one
        // with its own EDGE stream and positions (indices are local to the segment). Follow them until the vertex stream's count is reached.
        std::uint32_t total = 0;
        for (std::uint32_t seg = 0; seg < 256; ++seg)
        {
            std::size_t table = static_cast<std::size_t>(packedRel) + base + static_cast<std::size_t>(seg) * 0x100;
            Ps3Primitive part;
            std::uint32_t remaining = vcHint > total ? vcHint - total : 0;
            if (!TryPs3(chunk, table, base, remaining, part))
                break;
            std::uint32_t vertsInPart = static_cast<std::uint32_t>(part.Positions.size() / 3);
            out.Segments.push_back({static_cast<std::uint32_t>(table), total, vertsInPart});
            for (auto i : part.Indices)
                out.Indices.push_back(i + total);
            out.Positions.insert(out.Positions.end(), part.Positions.begin(), part.Positions.end());
            if (!part.Skin.empty() && out.Skin.size() == static_cast<std::size_t>(total) * 8)
                out.Skin.insert(out.Skin.end(), part.Skin.begin(), part.Skin.end());
            if (!part.PackedNormals.empty() && out.PackedNormals.size() == total)
                out.PackedNormals.insert(out.PackedNormals.end(), part.PackedNormals.begin(), part.PackedNormals.end());
            total += vertsInPart;
            if (vcHint == 0 || total >= vcHint)
                break;
        }
        // a partly decoded segment list would leave holes: keep it only when it is complete
        if (out.Segments.empty() || (vcHint != 0 && total < vcHint && out.Segments.size() > 1))
        {
            if (out.Segments.size() > 1 && vcHint != 0 && total < vcHint)
                ++g_stats.EdgeMismatch;
        }
        return !out.Segments.empty();
    }
    // Base unknown: the slot table itself sits at packedRel + base as well.
    for (std::uint64_t b = 0; b + packedRel + 0x80 <= chunk.size(); b += 16)
        if (TryPs3(chunk, static_cast<std::size_t>(packedRel + b), static_cast<std::uint32_t>(b), vcHint, out))
        {
            base = static_cast<std::uint32_t>(b);
            out.Segments.push_back({static_cast<std::uint32_t>(packedRel + b), 0, static_cast<std::uint32_t>(out.Positions.size() / 3)});
            return true;
        }
    return false;
}

} // namespace GSSAR::Backend
